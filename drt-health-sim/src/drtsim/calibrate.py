"""M7 S0 のキャリブレーション（SPEC 10.2）。

外出しやすさ theta ~ Beta(μκ, (1−μ)κ) の μ と κ を、S0 の外出頻度4区分が藤田ら（2004）に
合うように決める（master_seed 1〜5 の平均、4区分の二乗誤差の和を最小化）。

速さのため、各 seed で「外出したいと思えば成立するか」を一度だけ判定しておく（S0 の判定は
theta によらない）。theta を変えたときは、同じ一様乱数から want を作り直すだけでよい。
"""
from __future__ import annotations

import argparse
import warnings
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from scipy.optimize import minimize

from . import rng as rngmod
from .demand import build_desires, desire_uniforms
from .params import Params, write_back_calibrated
from .population import set_theta, theta_from_uniform
from .simulate import World, build_world, run

BINS = ("daily", "every_2_3_days", "weekly", "rarely")


@dataclass
class Prepared:
    u_want: list[np.ndarray]      # seed ごとの (住民, 日) の一様乱数
    u_theta: list[np.ndarray]     # seed ごとの住民の一様乱数
    ok_if_want: list[np.ndarray]  # seed ごとの (住民, 日)：外出したいと思えば成立するか


def prepare(P: Params) -> Prepared:
    uw, ut, ok = [], [], []
    days = int(P.get("run.n_days"))
    for s in range(1, int(P.get("run.n_seeds_calibration")) + 1):
        w = build_world(P, s)
        agents1 = w.agents.copy()
        agents1["theta"] = 1.0  # 全員が毎日外出したいとして S0 を判定する
        d1 = build_desires(P, agents1, rngmod.rng(s, "demand"))
        res = run(P, "S0", s, world=World(seed=s, region=w.region, agents=agents1, desires=d1))
        n = len(w.agents)
        ok.append(res.outings["success"].to_numpy().reshape(n, days))
        uw.append(desire_uniforms(n, days, rngmod.rng(s, "demand"))[0])
        ut.append(w.agents["u_theta"].to_numpy())
    return Prepared(uw, ut, ok)


def shares_for(P: Params, prep: Prepared, mean: float, conc: float) -> tuple[np.ndarray, float]:
    """(μ, κ) での4区分の割合（seed 平均）と1日あたりの外出率。"""
    th = P.get("calibration.bin_thresholds_days_in_28")
    sh, rate = [], []
    for uw, ut, ok in zip(prep.u_want, prep.u_theta, prep.ok_if_want):
        theta = theta_from_uniform(ut, mean, conc)
        out = (uw < theta[:, None]) & ok
        n = out.sum(axis=1)
        sh.append([(n >= th["daily"]).mean(), ((n >= th["every_2_3_days"]) & (n < th["daily"])).mean(),
                   ((n >= th["weekly"]) & (n < th["every_2_3_days"])).mean(), (n < th["weekly"]).mean()])
        rate.append(out.mean())
    return np.mean(sh, axis=0), float(np.mean(rate))


def _target(P: Params) -> np.ndarray:
    t = P.get("calibration.target_outing_freq")
    return np.array([t[k] for k in BINS])


@dataclass
class CalibResult:
    mean: float
    conc: float
    sse: float
    table: pd.DataFrame        # index=区分、列 target, simulated, diff_pt
    daily_out_rate: float

    @property
    def max_diff_pt(self) -> float:
        return float(self.table["diff_pt"].abs().max())


def calibrate(P: Params, prep: Prepared | None = None) -> CalibResult:
    prep = prep or prepare(P)
    target = _target(P)
    lo_m, hi_m = P.get("calibration.theta_mean_bounds")
    lo_k, hi_k = P.get("calibration.theta_conc_bounds")

    def sse(m: float, k: float) -> float:
        return float(((shares_for(P, prep, m, k)[0] - target) ** 2).sum())

    # 粗い格子（μ は等間隔、κ は対数で等間隔）→ Nelder–Mead で詰める
    ms = np.linspace(lo_m, hi_m, 24)
    ks = np.geomspace(lo_k, hi_k, 24)
    grid = [(sse(m, k), m, k) for m in ms for k in ks]
    _, m0, k0 = min(grid)

    def f(x: np.ndarray) -> float:
        m, lk = x
        if not (lo_m <= m <= hi_m and np.log(lo_k) <= lk <= np.log(hi_k)):
            return 1e9
        return sse(m, float(np.exp(lk)))

    r = minimize(f, x0=[m0, np.log(k0)], method="Nelder-Mead", options={"xatol": 1e-4, "fatol": 1e-9, "maxiter": 400})
    m, k = float(r.x[0]), float(np.exp(r.x[1]))
    sim, rate = shares_for(P, prep, m, k)
    tab = pd.DataFrame({"target": target, "simulated": sim}, index=list(BINS))
    tab["diff_pt"] = (tab["simulated"] - tab["target"]) * 100
    return CalibResult(mean=m, conc=k, sse=float(((sim - target) ** 2).sum()), table=tab, daily_out_rate=rate)


def apply(P: Params, res: CalibResult) -> Params:
    """キャリブレーションの結果を上書きした Params を返す。"""
    return P.with_overrides({"population.theta_mean": round(res.mean, 4),
                             "population.theta_conc": round(res.conc, 4)})


def result_row(name: str, overrides: dict, res: CalibResult, tol: float) -> dict:
    row = {"condition": name, "overrides": yaml.safe_dump(overrides, allow_unicode=True).strip() if overrides else "",
           "theta_mean": res.mean, "theta_conc": res.conc, "sse": res.sse,
           "daily_out_rate": res.daily_out_rate, "max_diff_pt": res.max_diff_pt, "within_tolerance": res.max_diff_pt <= tol}
    for b in BINS:
        row[f"target_{b}"] = res.table.loc[b, "target"]
        row[f"sim_{b}"] = res.table.loc[b, "simulated"]
    return row


def main(argv: list[str] | None = None) -> None:
    from .experiment import new_output_dir, load_conditions
    from .figures import fig2_calibration
    ap = argparse.ArgumentParser(description="S0 のキャリブレーション")
    ap.add_argument("config")
    a = ap.parse_args(argv)
    cfg = yaml.safe_load(Path(a.config).read_text(encoding="utf-8"))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        P0 = Params.load(overrides=cfg.get("overrides"))
    out = new_output_dir(cfg["name"])
    tol = P0.get("calibration.tolerance_pt")
    rows = []
    base = calibrate(P0)
    rows.append(result_row("base", cfg.get("overrides") or {}, base, tol))
    fig2_calibration(base.table, out)
    P0.write_used(out / "params_used.yaml")
    if cfg.get("write_back"):
        write_back_calibrated(P0.path, {"theta_mean": round(base.mean, 4), "theta_conc": round(base.conc, 4)})
    for name, ov in load_conditions(cfg).items():
        r = calibrate(P0.with_overrides(ov))
        rows.append(result_row(name, ov, r, tol))
        print(f"  {name}: μ={r.mean:.4f} κ={r.conc:.3f} 最大差 {r.max_diff_pt:.2f}pt")
    pd.DataFrame(rows).to_csv(out / "calibration.csv", index=False)
    print(f"出力：{out}")
    print(base.table.round(4).to_string())
    print(f"採用：theta_mean={base.mean:.4f} theta_conc={base.conc:.4f}  最大差 {base.max_diff_pt:.2f}pt"
          f"（許容 {tol}pt）  1日あたり外出率 {base.daily_out_rate:.3f}")


if __name__ == "__main__":
    main()
