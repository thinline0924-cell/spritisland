"""M9 実験管理と要約（SPEC 12章）。

kind: base        … S0・S1・S2 × master_seed 1〜30。図3〜7。
kind: sensitivity … 一つずつ動かす感度分析（S1 − S0）。図8。
出力：outputs/<YYYYmmdd_HHMMSS>_<実験名>/ に params_used.yaml、git_commit.txt、parquet、run_summary.csv。
"""
from __future__ import annotations

import argparse
import datetime as dt
import subprocess
import time
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from joblib import Parallel, delayed

from . import health
from .calibrate import apply as apply_calibration, calibrate
from .params import Params
from .simulate import build_world, resolve_n_vehicles, run, settlement_counts, transport_summary

ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------- 出力フォルダ
def new_output_dir(name: str) -> Path:
    out = ROOT / "outputs" / f"{dt.datetime.now():%Y%m%d_%H%M%S}_{name}"
    out.mkdir(parents=True, exist_ok=False)
    try:
        commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    except OSError:
        commit, dirty = "", ""
    (out / "git_commit.txt").write_text((commit or "（git の外）") + (" （未コミットの変更あり）" if dirty else "") + "\n",
                                        encoding="utf-8")
    return out


def _seeds(spec) -> list[int]:
    if isinstance(spec, list) and len(spec) == 2:
        return list(range(int(spec[0]), int(spec[1]) + 1))
    return [int(s) for s in spec]


def load_conditions(cfg: dict) -> dict[str, dict]:
    """calibrate.yaml の conditions_from から、再キャリブレーションが必要な条件を読む。"""
    src = cfg.get("conditions_from")
    if not src:
        return {}
    sens = yaml.safe_load((ROOT / src).read_text(encoding="utf-8"))
    out = {}
    for c in sens["conditions"]:
        if c.get("recalibrate"):
            for lvl in ("low", "high"):
                out[f"{c['label']}:{lvl}"] = {c["param"]: c[lvl]}
    return out


# ---------------------------------------------------------------- 1 seed 分の要約
def _ov_str(P: Params) -> str:
    return yaml.safe_dump(P.overrides, allow_unicode=True, default_flow_style=True).strip() if P.overrides else ""


def summarize_seed(P: Params, exp: str, seed: int, runs: dict, agents: pd.DataFrame,
                   keep_agents: bool = False) -> tuple[list[dict], pd.DataFrame | None]:
    """1つの master_seed の S0・S1・S2 から run_summary の行と、住民ごとの差を作る（健康の後処理）。"""
    wbar = health.wbar_steps(P, runs["S0"].outings, agents)
    per = {sc: health.per_agent(P, r.outings, agents, wbar) for sc, r in runs.items()}
    rows, diffs = [], []
    for sc, r in runs.items():
        pa = per[sc]
        row = {"experiment": exp, "scenario": sc, "master_seed": seed, "overrides": _ov_str(P),
               "closed_all": pa["closed"].mean(), "weekly_out_mean": pa["weekly_out"].mean(),
               "steps_mean": pa["steps"].mean(), "wbar_steps": wbar}
        for g in "ABCD":
            m = pa["persona"] == g
            row[f"closed_{g}"] = pa.loc[m, "closed"].mean() if m.any() else np.nan
            row[f"n_{g}"] = int(m.sum())
        if sc != "S0":
            d = health.compare(P, per["S0"], pa)
            row["d_steps_mean"] = d["d_steps"].mean()
            row["exited_closed"] = int(d["exited_closed"].sum())
            row["entered_closed"] = int(d["entered_closed"].sum())
            for k in health.coefficients(P):
                row[f"saving_per_person_{k}"] = d[f"saving_{k}"].mean()
                row[f"town_saving_{k}"] = d[f"saving_{k}"].sum()
            for g in "ABCD":
                row[f"saving_per_person_0.065_{g}"] = d.loc[d["persona"] == g, "saving_0.065"].mean()
            if keep_agents:
                d = d.assign(scenario=sc, master_seed=seed)
                diffs.append(d)
        row.update(transport_summary(r))
        rows.append(row)
    return rows, (pd.concat(diffs) if diffs else None)


def _run_seed(P: Params, exp: str, seed: int, scenarios: list[str], n_veh: int | None,
              out_dir: Path | None, keep_agents: bool) -> tuple[list[dict], pd.DataFrame | None]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        world = build_world(P, seed)
        runs = {sc: run(P, sc, seed, world=world, n_vehicles=None if sc == "S0" else n_veh) for sc in scenarios}
    if out_dir is not None:
        d = out_dir / "runs"
        d.mkdir(exist_ok=True)
        if seed == 1:
            world.agents.to_parquet(d / "agents_seed1.parquet")
            world.desires.to_parquet(d / "desires_seed1.parquet")
        for sc, r in runs.items():
            r.outings.to_parquet(d / f"outings_{sc}_seed{seed}.parquet")
            if len(r.vehicles):
                r.vehicles.to_parquet(d / f"vehicles_{sc}_seed{seed}.parquet")
    return summarize_seed(P, exp, seed, runs, world.agents, keep_agents)


# ---------------------------------------------------------------- 基本実験
def run_base(cfg: dict, P: Params, out: Path, n_jobs: int) -> pd.DataFrame:
    seeds = _seeds(cfg["seeds"])
    scen = cfg.get("scenarios", ["S0", "S1", "S2"])
    n_veh, R = resolve_n_vehicles(P)
    print(f"DRT の台数 n = ceil(R / {P.get('drt.drt_requests_per_vehicle')}) = {n_veh}（R = {R:.1f} 件/日）")
    if (out / "run_summary.csv").exists():  # --resume：本体の実行は済んでいる
        summary = pd.read_csv(out / "run_summary.csv")
        agents_diff = pd.read_parquet(out / "agent_differences.parquet")
        return _finish_base(cfg, P, out, n_jobs, n_veh, summary, agents_diff)
    res = Parallel(n_jobs=n_jobs)(delayed(_run_seed)(P, cfg["name"], s, scen, n_veh,
                                                     out if cfg.get("save_parquet", True) else None, True)
                                  for s in seeds)
    summary = pd.DataFrame([r for rows, _ in res for r in rows])
    agents_diff = pd.concat([d for _, d in res if d is not None])
    summary.to_csv(out / "run_summary.csv", index=False)
    agents_diff.to_parquet(out / "agent_differences.parquet")
    (out / "vehicles.txt").write_text(f"n_vehicles={n_veh}\nR={R}\n", encoding="utf-8")
    return _finish_base(cfg, P, out, n_jobs, n_veh, summary, agents_diff)


def _finish_base(cfg: dict, P: Params, out: Path, n_jobs: int, n_veh: int, summary: pd.DataFrame,
                 agents_diff: pd.DataFrame) -> pd.DataFrame:
    """台数を変えた実行と図（本体の実行のあと）。"""
    fleet = None
    if cfg.get("fleet_sweep"):
        fleet = run_fleet(cfg, P, n_veh, n_jobs)
        fleet.to_csv(out / "fleet_sweep.csv", index=False)
    _base_figures(P, out, summary, agents_diff, fleet)
    _print_base(summary)
    return summary


def _fleet_task(P: Params, seed: int, sc: str, n: int) -> dict:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        w = build_world(P, seed)
        s0 = run(P, "S0", seed, world=w)
        r = run(P, sc, seed, world=w, n_vehicles=n)
    wbar = health.wbar_steps(P, s0.outings, w.agents)
    pa = health.per_agent(P, r.outings, w.agents, wbar)
    p0 = health.per_agent(P, s0.outings, w.agents, wbar)
    t = transport_summary(r)
    return {"scenario": sc, "master_seed": seed, "n_vehicles": n, "served_rate": t["drt_served_rate"],
            "closed_all": pa["closed"].mean(), "closed_S0": p0["closed"].mean()}


def run_fleet(cfg: dict, P: Params, n_auto: int, n_jobs: int) -> pd.DataFrame:
    fs = cfg["fleet_sweep"]
    ns = sorted({max(0, n_auto + int(k)) for k in fs["deltas"]})
    tasks = [(s, sc, n) for s in _seeds(fs["seeds"]) for sc in fs.get("scenarios", ["S1", "S2"]) for n in ns]
    return pd.DataFrame(Parallel(n_jobs=n_jobs)(delayed(_fleet_task)(P, s, sc, n) for s, sc, n in tasks))


def _base_figures(P: Params, out: Path, summary: pd.DataFrame, diffs: pd.DataFrame, fleet: pd.DataFrame | None) -> None:
    from . import figures as F
    w = build_world(P, 1)
    st = pd.DataFrame({"settlement_id": np.arange(w.region.n_settlements), "valley": w.region.valley,
                       "r_m": w.region.r, "n_elderly": settlement_counts(w)})
    st.to_csv(out / "settlements_seed1.csv", index=False)
    F.fig1_town(st, w.region.n_valleys, out, P.get("region.r_max_km"))
    F.fig3_closed(summary, out)
    F.fig4_transitions(summary[summary["scenario"] != "S0"], out)
    F.fig5_saving_dist(diffs, out)
    F.fig6_town_saving(summary[summary["scenario"] != "S0"], out)
    if fleet is not None:
        F.fig7_fleet(fleet, out)


def _q(s: pd.Series) -> str:
    return f"{s.mean():.4g} [{s.quantile(0.025):.4g}, {s.quantile(0.975):.4g}]"


def _print_base(summary: pd.DataFrame) -> None:
    cols = ["closed_all", "closed_A", "closed_B", "closed_C", "closed_D", "weekly_out_mean", "steps_mean",
            "served_rate", "drt_served_rate", "mean_wait", "mean_ride", "total_km", "seat_occupancy",
            "exited_closed", "entered_closed", "town_saving_0.065", "town_saving_0.072",
            "town_saving_0.0015", "town_saving_0.0044"]
    for sc, g in summary.groupby("scenario"):
        print(f"--- {sc}（{len(g)} 回の平均 [2.5%, 97.5%]）")
        for c in cols:
            if c in g and g[c].notna().any():
                print(f"  {c}: {_q(g[c])}")


# ---------------------------------------------------------------- 感度分析
def _sens_task(P: Params, label: str, level: str, seed: int, n_veh: int, health_P: Params | None) -> dict:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        w = build_world(P, seed)
        runs = {"S0": run(P, "S0", seed, world=w), "S1": run(P, "S1", seed, world=w, n_vehicles=n_veh)}
    rows, _ = summarize_seed(health_P or P, "sensitivity", seed, runs, w.agents)
    r1 = rows[1]
    return {"label": label, "level": level, "master_seed": seed, "n_vehicles": n_veh,
            "d_closed_pt": (rows[1]["closed_all"] - rows[0]["closed_all"]) * 100,
            "town_saving_0.065": r1["town_saving_0.065"], "closed_S0": rows[0]["closed_all"],
            "closed_S1": r1["closed_all"], "served_rate": r1["served_rate"], "overrides": r1["overrides"]}


def run_sensitivity(cfg: dict, P: Params, out: Path, n_jobs: int) -> pd.DataFrame:
    seeds = _seeds(cfg["seeds"])
    jobs: list[tuple[Params, str, str, int, int, Params | None]] = []
    calib_rows = []
    n_base, _ = resolve_n_vehicles(P)
    for s in seeds:
        jobs.append((P, "基本", "base", s, n_base, None))
    for c in cfg["conditions"]:
        for lvl in ("low", "high"):
            ov = {c["param"]: c[lvl]}
            if c.get("health_only"):
                # 交通の計算は基本と同じ。歩数・医療費の後処理だけを変える
                for s in seeds:
                    jobs.append((P, c["label"], lvl, s, n_base, P.with_overrides(ov)))
                continue
            Pc = P.with_overrides(ov)
            if c.get("recalibrate"):
                t0 = time.perf_counter()
                cr = calibrate(Pc)
                Pc = apply_calibration(Pc, cr)
                calib_rows.append({"label": c["label"], "level": lvl, "theta_mean": cr.mean, "theta_conc": cr.conc,
                                   "max_diff_pt": cr.max_diff_pt, "seconds": time.perf_counter() - t0})
                print(f"  再キャリブレーション {c['label']}:{lvl} μ={cr.mean:.3f} κ={cr.conc:.2f} 最大差 {cr.max_diff_pt:.1f}pt")
            n, _ = resolve_n_vehicles(Pc)
            for s in seeds:
                jobs.append((Pc, c["label"], lvl, s, n, None))
    pd.DataFrame(calib_rows).to_csv(out / "recalibration.csv", index=False)
    print(f"実行の数：{len(jobs)}")
    res = Parallel(n_jobs=n_jobs, verbose=5)(delayed(_sens_task)(*j) for j in jobs)
    df = pd.DataFrame(res)
    df.to_csv(out / "run_summary.csv", index=False)
    agg = df.groupby(["label", "level"], sort=False)[["d_closed_pt", "town_saving_0.065", "closed_S0",
                                                      "closed_S1", "served_rate", "n_vehicles"]].mean().reset_index()
    agg.to_csv(out / "sensitivity_summary.csv", index=False)
    base = agg[agg["label"] == "基本"].iloc[0]
    from .figures import fig8_tornado
    fig8_tornado(agg[agg["label"] != "基本"], {"d_closed_pt": base["d_closed_pt"],
                                               "town_saving_0.065": base["town_saving_0.065"]}, out)
    print(agg.round(4).to_string())
    return df


# ---------------------------------------------------------------- 入口
def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="実験の実行")
    ap.add_argument("config")
    ap.add_argument("--jobs", type=int, default=-1)
    ap.add_argument("--resume", default=None, help="途中で止まった基本実験の出力フォルダ（本体の実行を省き、台数の実行と図だけ行う）")
    a = ap.parse_args(argv)
    cfg = yaml.safe_load(Path(a.config).read_text(encoding="utf-8"))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        P = Params.load(overrides=cfg.get("overrides"))
    if a.resume:
        out = Path(a.resume)
        now = yaml.safe_dump(P.to_used_dict(), allow_unicode=True, sort_keys=False)
        if now != (out / "params_used.yaml").read_text(encoding="utf-8"):
            raise ValueError("params_used.yaml と今のパラメータが違うため再開できない")
    else:
        out = new_output_dir(cfg["name"])
        P.write_used(out / "params_used.yaml")
        (out / "experiment.yaml").write_text(Path(a.config).read_text(encoding="utf-8"), encoding="utf-8")
    t0 = time.perf_counter()
    kind = cfg.get("kind", "base")
    if kind == "base":
        run_base(cfg, P, out, a.jobs)
    elif kind == "sensitivity":
        run_sensitivity(cfg, P, out, a.jobs)
    else:
        raise ValueError(f"未知の kind: {kind}")
    print(f"出力：{out}（{time.perf_counter() - t0:.0f} 秒）")


if __name__ == "__main__":
    main()
