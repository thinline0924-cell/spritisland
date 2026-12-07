"""V4：Daganzo（1984）との照合（SPEC 13章）。

検証用の町：一辺 L の正方形、住居は一様、直線距離、時間枠なし、全員が中心の車庫（中心部）へ行く。
挿入法（drt/insertion.py と同じ関数）で作った経路の1人あたり走行距離を、Daganzo の近似式（式10）
    L/N ≈ 2ρ̄/C + 0.57 δ^(-1/2)
と比べ、差（%）を表にする。目安は ±30% 以内。式10の適用条件は C > 6 かつ N > 4C²。

比べる4通り：
  最大乗車時間（MRT）  なし／あり（本番と同じ 1.3 × 直行 + 10分、速度は drt_speed_kmh）
  入れる順             id（本番と同じ：希望時刻が同じなので住民IDの順＝無作為の順）／angle（参考：車庫から見た角度の順）
MRT がないと、満員の車が車庫で1人だけ降ろし、残りを乗せたまま次の集落へ向かう経路も「実行可能」になり、
Daganzo の想定（区画ごとに回って車庫で全員を降ろす）と離れる。

実行：uv run python tests/validation/daganzo_check.py
"""
from __future__ import annotations

import time
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

from drtsim.drt.insertion import Fleet, insert_request
from drtsim.drt.requests import Request
from drtsim.drt.schedule import DayContext, evaluate
from drtsim.params import Params

BIG = 1e9


def one_case(P: Params, side_m: float, n: int, cap: int, seed: int, order: str, mrt_on: bool) -> dict:
    rng = np.random.default_rng(seed)
    pts = np.vstack([[0.0, 0.0], rng.uniform(-side_m / 2, side_m / 2, size=(n, 2))])
    D = np.sqrt(((pts[:, None] - pts[None]) ** 2).sum(-1))
    speed = P.get("drt.drt_speed_kmh")
    ctx = DayContext(D=D, speed=speed, depot=0, shift_start=0.0, shift_end=BIG, capacity=cap,
                     stop_fixed=0.0, board=0.0, alight=0.0)
    reqs = []
    for k in range(1, n + 1):
        direct = D[k, 0] / speed
        mrt = P.get("drt.mrt_a") * direct + P.get("drt.mrt_b") if mrt_on else BIG
        reqs.append(Request(rid=k, agent_id=k, leg="out", pickup=k, drop=0, ept=0.0, lpt=BIG, edt=0.0,
                            ldt=BIG, mrt=mrt, direct=direct, t_desired=0.0))
    if order == "angle":
        reqs = [reqs[k] for k in np.argsort(np.arctan2(pts[1:, 1], pts[1:, 0]))]
    fleet = Fleet(1, ctx)
    t0 = time.perf_counter()
    for r in reqs:
        assert insert_request(fleet, r) is not None
    feas, dist, _ = evaluate(fleet.routes[0], ctx)
    assert feas
    rho = D[0, 1:].mean()
    pred = 2 * rho / cap + 0.57 * (n / side_m ** 2) ** -0.5
    return {"mrt": "あり" if mrt_on else "なし", "order": order, "seed": seed, "L_km": side_m / 1000, "N": n,
            "C": cap, "rho_bar_m": rho, "insertion_m_per_point": dist / n, "daganzo_m_per_point": pred,
            "diff_pct": (dist / n - pred) / pred * 100, "seconds": time.perf_counter() - t0}


def main() -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        P = Params.load()
    cases = P.get("validation.daganzo_cases")
    tol = P.get("validation.daganzo_tolerance")
    reps = range(1, int(P.get("validation.daganzo_repeats")) + 1)
    rows = [one_case(P, c["side_km"] * 1000, c["n_points"], c["capacity"], s, o, m)
            for m in (False, True) for o in ("id", "angle") for c in cases for s in reps]
    df = pd.DataFrame(rows)
    agg = df.groupby(["mrt", "order", "L_km", "N", "C"], sort=False)[
        ["insertion_m_per_point", "daganzo_m_per_point", "diff_pct", "seconds"]].mean()
    agg["within_tol"] = agg["diff_pct"].abs() <= tol * 100
    out = Path(__file__).resolve().parents[2] / "outputs" / "validation"
    out.mkdir(parents=True, exist_ok=True)
    df.to_csv(out / "daganzo_check.csv", index=False)
    agg.to_csv(out / "daganzo_check_summary.csv")
    print(agg.round(2).to_string())
    print(f"目安 ±{tol*100:.0f}%。出力 {out}")


if __name__ == "__main__":
    main()
