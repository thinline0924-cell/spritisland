"""V5：森地ら（2022）との比較（SPEC 13章）。

森地らの石岡市の設定（params.yaml の validation.morichi_2022_conditions）に近い条件で、
本番と同じ挿入法（drt/insertion.py）を動かし、成立件数・座席占有率・希望時刻とのずれを並べる。
道路網と予約の分布は再現できないので、桁と傾向の確認にとどめる。

作り方：
- 予約：仮想の町（master_seed 1〜morichi_repeats）の1日目に、公共交通で中心部へ行きたい人（予約できる人）の
  行きと帰りを片道1件ずつの予約にし（SPEC 16章：予約1件＝片道1回）、運行時間内の希望のものから
  予約件数だけ無作為に選ぶ。行きと帰りは別々の予約として扱う（帰りが入らなくても行きは取り消さない）。
- 車両：定員8の車と定員12の車を台数どおり。勤務の終わりは、終わりの時刻ごとの台数を、
  定員8の車から順に割り当てる（どの車がどの時刻に終わるかは森地らの本文で確かめていない）。
- 時間枠：time_window_min。乗り降りの時間：service_time_min（0）。最大乗車時間：本番と同じ mrt_a・mrt_b
  （森地らの 1.7 と 15分の意味は本文で要確認のため使わない）。
- 本研究の町に車庫は中心部の一つしかないので、二つの営業所はどちらも中心部に置く。休憩（break_min）は入れない。

実行：uv run python tests/validation/morichi_check.py
"""
from __future__ import annotations

import warnings
from pathlib import Path

import numpy as np
import pandas as pd

from drtsim import rng as rngmod
from drtsim.drt.insertion import Fleet, insert_request, vehicle_context
from drtsim.drt.requests import TW, make_leg
from drtsim.drt.schedule import DayContext, evaluate
from drtsim.params import Params, clock_to_min
from drtsim.region import distance_matrix
from drtsim.simulate import _classify, build_world


def legs_of_day(P: Params, seed: int, start: float, end: float) -> pd.DataFrame:
    """1日目の、予約できる人の中心部への行き・帰り（希望の時刻が運行時間内のもの）。"""
    w = build_world(P, seed)
    _, idx = _classify(w)
    d = w.desires.iloc[idx]
    d = d[d["day"] == d["day"].min()]
    a = w.agents.set_index("agent_id").loc[d["agent_id"].to_numpy()]
    keep = a["can_book"].to_numpy()
    d, a = d[keep], a[keep]
    rows = []
    speed = P.get("drt.drt_speed_kmh")
    for (_, r), (_, g) in zip(d.iterrows(), a.iterrows()):
        direct = (g["spur"] + w.region.r[int(g["settlement_id"])]) / speed
        t_ret = r["t_dep"] + direct + r["dwell"]
        rows.append({"agent_id": r["agent_id"], "leg": "out", "t": r["t_dep"], "settlement": g["settlement_id"], "spur": g["spur"]})
        rows.append({"agent_id": r["agent_id"], "leg": "ret", "t": t_ret, "settlement": g["settlement_id"], "spur": g["spur"]})
    legs = pd.DataFrame(rows)
    return legs[(legs["t"] >= start) & (legs["t"] <= end)].reset_index(drop=True), w


def one_seed(P: Params, seed: int) -> dict:
    M = P.get("validation.morichi_2022_conditions")
    start = clock_to_min(M["start"])
    ends = [clock_to_min(t) for t, n in M["end"].items() for _ in range(int(n))]
    caps = [int(v["capacity"]) for v in M["vehicles"].values() for _ in range(int(v["count"]))]
    if len(ends) != len(caps):
        raise ValueError("終わりの時刻の台数と車両の台数が合わない")
    legs, w = legs_of_day(P, seed, start, max(ends))
    n_req = int(M["requests"])
    n_pool = len(legs)
    g = rngmod.rng(seed, "drt")
    pick = np.sort(g.choice(len(legs), size=min(n_req, len(legs)), replace=False))
    legs = legs.iloc[pick].reset_index(drop=True)

    sett = np.concatenate([[-1], legs["settlement"].to_numpy()])
    spur = np.concatenate([[0.0], legs["spur"].to_numpy()])
    D = distance_matrix(w.region, sett, spur, np.arange(len(legs) + 1))
    svc = float(M["service_time_min"])
    ctx = DayContext(D=D, speed=P.get("drt.drt_speed_kmh"), depot=0, shift_start=start, shift_end=max(ends),
                     capacity=max(caps), stop_fixed=svc, board=svc, alight=svc)
    vctx = [vehicle_context(ctx, capacity=c, shift_end=e) for c, e in zip(caps, ends)]
    tw = TW(P.get("drt.mrt_a"), P.get("drt.mrt_b"), float(M["time_window_min"]))
    reqs = []
    for k, r in legs.iterrows():
        home = k + 1
        direct = D[home, 0] / ctx.speed
        p, dr = (home, 0) if r["leg"] == "out" else (0, home)
        reqs.append(make_leg(tw, k, k, r["leg"], p, dr, float(r["t"]), direct))
    fleet = Fleet(len(caps), ctx, vctx)
    served = [r for r in sorted(reqs, key=lambda q: (q.ept, q.rid)) if insert_request(fleet, r) is not None]

    dist = pm = cap_m = 0.0
    dev = []
    by_rid = {r.rid: r for r in reqs}
    for v, route in enumerate(fleet.routes):
        c = fleet.vctx[v]
        feas, d_v, t = evaluate(route, c)
        assert feas
        loc, load = c.depot, 0
        for s, st, ld in zip(route, t["start"], t["load"]):
            pm += c.Dl[loc][s.loc] * load
            load, loc = ld, s.loc
            if s.is_pickup:
                dev.append(st - by_rid[s.rid].t_desired)
        dist += d_v
        cap_m += c.capacity * d_v
    return {"master_seed": seed, "pool_legs": n_pool, "requests": len(reqs),
            "served": len(served), "seat_occupancy": pm / cap_m if cap_m else np.nan,
            "mean_deviation_min": float(np.mean(dev)) if dev else np.nan, "total_km": dist / 1000}


def main() -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        P = Params.load()
    M = P.get("validation.morichi_2022_conditions")
    rows = [one_seed(P, s) for s in range(1, int(P.get("validation.morichi_repeats")) + 1)]
    df = pd.DataFrame(rows)
    cols = ["requests", "served", "seat_occupancy", "mean_deviation_min", "total_km"]
    table = pd.DataFrame({
        "本研究（平均）": df[cols].mean(),
        "本研究（最小）": df[cols].min(),
        "本研究（最大）": df[cols].max(),
        "森地ら（2022）": [M["requests"], M["served"], M["seat_occupancy"], M["mean_deviation_min"], M["total_km"]],
    })
    out = Path(__file__).resolve().parents[2] / "outputs" / "validation"
    out.mkdir(parents=True, exist_ok=True)
    df.to_csv(out / "morichi_check.csv", index=False)
    table.to_csv(out / "morichi_check_summary.csv")
    print(df.round(3).to_string(index=False))
    print()
    print(table.round(3).to_string())
    print(f"master_seed 1〜{len(rows)}、上書き なし。出力 {out}")


if __name__ == "__main__":
    main()
