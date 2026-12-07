"""M6 1シナリオ×全日×全住民の実行（SPEC 10.1）。

1. M1 町、M2 住民、M3 希望を作る（共通乱数：シナリオによらない）。
2. 日ごとに、中心部への希望を8章の規則で判定し、公共交通の対象者を M4（S0）または M5（S1・S2）に渡す。
3. outings（住民×日）と vehicles（車両×日、S1・S2）を返す。歩数・医療費はここでは計算しない。
"""
from __future__ import annotations

import argparse
import math
import re
import time
import warnings
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from . import rng as rngmod
from .demand import build_desires
from .drt.insertion import solve_day
from .drt.requests import make_pair, tw_params
from .drt.schedule import DayContext
from .fixed_route import build_timetable, judge_bus
from .params import Params
from .population import build_population
from .region import Region, build_region, distance_matrix

SCENARIOS = ("S0", "S1", "S2")
OUT_COLS = ["agent_id", "day", "want", "dest", "success", "mode", "reason",
            "walk_m", "wait", "ride", "wait_ret", "ride_ret"]


@dataclass
class World:
    seed: int
    region: Region
    agents: pd.DataFrame
    desires: pd.DataFrame


@dataclass
class RunResult:
    scenario: str
    seed: int
    outings: pd.DataFrame
    vehicles: pd.DataFrame = field(default_factory=pd.DataFrame)
    info: dict = field(default_factory=dict)


# ---------------------------------------------------------------- 町・住民・希望
def build_world(P: Params, seed: int) -> World:
    region = build_region(P, rngmod.rng(seed, "region"))
    agents = build_population(P, rngmod.rng(seed, "population"), region.n_settlements)
    desires = build_desires(P, agents, rngmod.rng(seed, "demand"))
    return World(seed=seed, region=region, agents=agents, desires=desires)


def settlement_counts(world: World) -> np.ndarray:
    return np.bincount(world.agents["settlement_id"], minlength=world.region.n_settlements)


# ---------------------------------------------------------------- 8章の共通規則
def _classify(world: World) -> tuple[pd.DataFrame, np.ndarray]:
    """outings の骨組みと、公共交通で判定する行の位置を返す。"""
    d = world.desires
    a = world.agents.set_index("agent_id")
    car = a["car"].reindex(d["agent_id"]).to_numpy()
    want, center = d["want"].to_numpy(), (d["dest"] == "center").to_numpy()
    n = len(d)
    out = pd.DataFrame({"agent_id": d["agent_id"].to_numpy(), "day": d["day"].to_numpy(),
                        "want": want, "dest": d["dest"].to_numpy()})
    mode = np.full(n, "none", dtype=object)
    success = np.zeros(n, bool)
    local = want & ~center
    by_car = want & center & (car == "self_drive")
    by_family = want & center & (car == "family") & d["family_ok"].to_numpy()
    mode[local], mode[by_car], mode[by_family] = "walk_local", "car", "family"
    success[local | by_car | by_family] = True
    out["success"], out["mode"] = success, mode
    out["reason"] = ""
    for c in ("walk_m", "wait", "ride", "wait_ret", "ride_ret"):
        out[c] = 0.0 if c == "walk_m" else np.nan
    public = want & center & ~by_car & ~by_family
    return out, np.flatnonzero(public)


# ---------------------------------------------------------------- S0
def _run_s0(P: Params, world: World, out: pd.DataFrame, idx: np.ndarray) -> None:
    d, a = world.desires.iloc[idx], world.agents.set_index("agent_id")
    ag = a.loc[d["agent_id"].to_numpy()]
    tt = build_timetable(P, world.region)
    r = judge_bus(P, world.region, tt, ag["settlement_id"].to_numpy(), ag["spur"].to_numpy(),
                  ag["max_walk"].to_numpy(), ag["walk_speed"].to_numpy(),
                  d["t_dep"].to_numpy(), d["dwell"].to_numpy())
    out.loc[idx, "success"] = r["ok"]
    out.loc[idx, "mode"] = np.where(r["ok"], "bus", "none")
    out.loc[idx, "reason"] = r["reason"]
    for c in ("walk_m", "wait", "ride", "wait_ret", "ride_ret"):
        out.loc[idx, c] = r[c]


# ---------------------------------------------------------------- 台数（SPEC 9.2）
def expected_requests(P: Params) -> float:
    """R：DRT 予約の見込み件数（片道、1日あたり）。master_seed 1〜5 の28日間の平均。"""
    return _expected_requests_cached(P.fingerprint(), P)


_R_CACHE: dict[str, float] = {}


def _expected_requests_cached(fp: str, P: Params) -> float:
    if fp in _R_CACHE:
        return _R_CACHE[fp]
    vals = []
    for s in range(1, int(P.get("run.n_seeds_calibration")) + 1):
        w = build_world(P, s)
        car = w.agents.set_index("agent_id")[["car", "can_book"]].reindex(w.desires["agent_id"])
        d = w.desires
        need = ((car["car"].to_numpy() == "none")
                | ((car["car"].to_numpy() == "family") & ~d["family_ok"].to_numpy()))
        cnt = (d["want"].to_numpy() & (d["dest"] == "center").to_numpy() & need & car["can_book"].to_numpy()).sum()
        vals.append(2.0 * cnt / P.get("run.n_days"))
    _R_CACHE[fp] = float(np.mean(vals))
    return _R_CACHE[fp]


def resolve_n_vehicles(P: Params) -> tuple[int, float | None]:
    """n_vehicles の値（"auto"、"auto+2" のような増減、整数）から台数を決める。"""
    v = P.raw_value("drt.n_vehicles")
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return int(v), None
    m = re.fullmatch(r"auto\s*([+-]\s*\d+)?", str(v).strip())
    if not m:
        raise ValueError(f"drt.n_vehicles の値が不正です: {v!r}")
    R = expected_requests(P)
    n = math.ceil(R / P.get("drt.drt_requests_per_vehicle"))
    if m.group(1):
        n += int(m.group(1).replace(" ", ""))
    return max(n, 0), R


# ---------------------------------------------------------------- S1・S2
def _day_context(P: Params, D: np.ndarray, capacity: int) -> DayContext:
    return DayContext(D=D, speed=P.get("drt.drt_speed_kmh"), depot=0,
                      shift_start=P.get("drt.drt_shift_start"), shift_end=P.get("drt.drt_shift_end"),
                      capacity=capacity, stop_fixed=P.get("drt.stop_fixed_sec"),
                      board=P.get("drt.board_sec"), alight=P.get("drt.alight_sec"))


def _run_drt(P: Params, scenario: str, world: World, out: pd.DataFrame, idx: np.ndarray,
             n_vehicles: int) -> pd.DataFrame:
    a = world.agents.set_index("agent_id")
    d = world.desires.iloc[idx]
    ag = a.loc[d["agent_id"].to_numpy()]
    walk = np.zeros(len(idx))
    spur_vehicle = ag["spur"].to_numpy().copy()
    if scenario == "S2":
        pp = rngmod.rng(world.seed, "fixed_route").uniform(0.0, P.get("drt.pp_max_m"), size=len(world.agents))
        walk = np.minimum(ag["spur"].to_numpy(), pp[ag.index.to_numpy()])
        spur_vehicle = ag["spur"].to_numpy() - walk
    too_far = walk > ag["max_walk"].to_numpy()
    cannot = ~ag["can_book"].to_numpy()
    reason = np.where(cannot, "cannot_book", np.where(too_far, "too_far", ""))
    out.loc[idx, "reason"] = reason

    tw = tw_params(P)
    cap = int(P.get("drt.vehicle_capacity"))
    speed = P.get("drt.drt_speed_kmh")
    days = d["day"].to_numpy()
    vehicle_rows = []
    for day in np.unique(days):
        sel = np.flatnonzero((days == day) & (reason == ""))
        if not len(sel):
            continue
        sett = np.concatenate([[-1], ag["settlement_id"].to_numpy()[sel]])
        spur = np.concatenate([[0.0], spur_vehicle[sel]])
        D = distance_matrix(world.region, sett, spur, np.arange(len(sel) + 1))
        pairs = []
        for k, row in enumerate(sel):
            aid = int(d["agent_id"].iat[row])
            pairs.append(make_pair(tw, 2 * k, aid, home=k + 1, center=0, t_dep=float(d["t_dep"].iat[row]),
                                   dwell=float(d["dwell"].iat[row]), direct=float(D[k + 1, 0] / speed)))
        res = solve_day(pairs, n_vehicles, _day_context(P, D, cap))
        for k, row in enumerate(sel):
            aid = int(d["agent_id"].iat[row])
            st = res.status[aid]
            g = idx[row]
            if st:
                out.at[g, "reason"] = st
                continue
            rec = res.records[aid]
            out.at[g, "success"] = True
            out.at[g, "mode"] = "drt"
            out.at[g, "walk_m"] = 2.0 * walk[row]
            for c in ("wait", "ride", "wait_ret", "ride_ret"):
                out.at[g, c] = rec[c]
        for vrow in res.vehicles:
            vrow["day"] = int(day)
            vrow["capacity"] = cap
            vehicle_rows.append(vrow)
    return pd.DataFrame(vehicle_rows)


# ---------------------------------------------------------------- 実行
def run(P: Params, scenario: str, seed: int, world: World | None = None,
        n_vehicles: int | None = None) -> RunResult:
    if scenario not in SCENARIOS:
        raise ValueError(f"未知のシナリオです: {scenario}")
    world = world or build_world(P, seed)
    out, idx = _classify(world)
    info: dict = {"scenario": scenario, "seed": seed}
    vehicles = pd.DataFrame()
    t0 = time.perf_counter()
    if scenario == "S0":
        _run_s0(P, world, out, idx)
    else:
        if n_vehicles is None:
            n_vehicles, R = resolve_n_vehicles(P)
            info["R"] = R
        info["n_vehicles"] = n_vehicles
        vehicles = _run_drt(P, scenario, world, out, idx, n_vehicles)
    info["seconds"] = time.perf_counter() - t0
    out["dest"] = out["dest"].astype("category")
    out["mode"] = out["mode"].astype("category")
    out["reason"] = out["reason"].astype("category")
    return RunResult(scenario=scenario, seed=seed, outings=out[OUT_COLS], vehicles=vehicles, info=info)


def transport_summary(res: RunResult) -> dict:
    """交通側の要約（SPEC 12.4 の DRT の列）。"""
    o = res.outings
    pub = o[o["want"] & (o["dest"] == "center") & ~o["mode"].isin(["car", "family"])]
    s = {"public_requests": int(len(pub)), "public_success": int((pub["mode"].isin(["bus", "drt"])).sum())}
    s["served_rate"] = s["public_success"] / s["public_requests"] if len(pub) else np.nan
    for r, n in pub["reason"].value_counts().items():
        if r:
            s[f"reason_{r}"] = int(n)
    ok = o[o["mode"].isin(["bus", "drt"])]
    s["mean_wait"] = float(ok["wait"].mean()) if len(ok) else np.nan
    s["mean_ride"] = float(ok["ride"].mean()) if len(ok) else np.nan
    v = res.vehicles
    if len(v):
        s["total_km"] = float(v["distance_m"].sum() / 1000)
        s["seat_occupancy"] = float(v["passenger_m"].sum() / (v["capacity"] * v["distance_m"]).sum()) \
            if v["distance_m"].sum() > 0 else np.nan
        s["empty_share"] = float(v["empty_distance_m"].sum() / v["distance_m"].sum()) if v["distance_m"].sum() > 0 else np.nan
        bookable = pub[pub["reason"].isin(["", "no_drt", "no_return_drt"]) | pub["mode"].eq("drt")]
        s["drt_bookings"] = int(len(bookable))
        s["drt_served_rate"] = float(bookable["mode"].eq("drt").mean()) if len(bookable) else np.nan
    s.update({k: v for k, v in res.info.items() if k in ("n_vehicles", "R", "seconds")})
    return s


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="1シナリオ×1 master_seed の実行")
    ap.add_argument("--scenario", default="S0", choices=SCENARIOS)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--out", default=None, help="出力フォルダ（省略時は outputs/run_<シナリオ>_<seed>）")
    a = ap.parse_args(argv)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        P = Params.load()
    res = run(P, a.scenario, a.seed)
    out_dir = Path(a.out or f"outputs/run_{a.scenario}_seed{a.seed}")
    out_dir.mkdir(parents=True, exist_ok=True)
    res.outings.to_parquet(out_dir / "outings.parquet")
    if len(res.vehicles):
        res.vehicles.to_parquet(out_dir / "vehicles.parquet")
    P.write_used(out_dir / "params_used.yaml")
    print(f"master_seed={a.seed} シナリオ={a.scenario} 上書き=なし")
    for k, v in transport_summary(res).items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
