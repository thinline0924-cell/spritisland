"""SPEC 13章 V2（共通乱数）と V3（極端な条件）。小さな町（人口 1,500 人、7日間）で確かめる。"""
import warnings

import numpy as np
import pytest

from drtsim.params import Params
from drtsim import simulate as sm

SMALL = {"region.population_total": 1500, "run.n_days": 7}


def _P(extra=None):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return Params.load(overrides={**SMALL, **(extra or {})})


def test_v2_common_random_numbers():
    """同じ master_seed なら S0・S1・S2 の住民と希望が完全に一致する。"""
    P = _P()
    worlds = {sc: sm.build_world(P, 5) for sc in sm.SCENARIOS}
    runs = {sc: sm.run(P, sc, 5, world=worlds[sc], n_vehicles=3) for sc in sm.SCENARIOS}
    for sc in ("S1", "S2"):
        assert worlds[sc].agents.equals(worlds["S0"].agents)
        assert worlds[sc].desires.equals(worlds["S0"].desires)
        # 外出の希望（want, dest）は記録の上でも同じ
        assert runs[sc].outings[["want", "dest"]].equals(runs["S0"].outings[["want", "dest"]])
    # シナリオの判定でバスや DRT が乱数を引いても、町・住民・希望の乱数は変わらない
    assert sm.build_world(P, 5).desires.equals(worlds["S0"].desires)


def test_v3a_unlimited_drt_serves_everyone():
    """台数・定員を十分大きく、時間枠を広くすると、予約できる人の中心部への希望はすべて成立する（S1）。"""
    P = _P({"drt.time_window_min": 600, "drt.vehicle_capacity": 50, "drt.drt_shift_start": "00:00",
            "drt.drt_shift_end": "23:59", "drt.mrt_b": 600})
    res = sm.run(P, "S1", 2, n_vehicles=200)
    o = res.outings
    pub = o[o["want"] & (o["dest"] == "center") & ~o["mode"].isin(["car", "family"])]
    bookable = pub[pub["reason"] != "cannot_book"]
    assert len(bookable) > 0
    assert bookable["mode"].eq("drt").all()


def test_v3b_zero_vehicles():
    P = _P()
    res = sm.run(P, "S1", 2, n_vehicles=0)
    assert not res.outings["mode"].eq("drt").any()


def test_v3c_more_vehicles_not_worse():
    """台数を増やすと成立率は下がらない（5回平均。本番は30回で確かめる）。"""
    P = _P()
    rates = []
    for n in (1, 3, 6):
        r = [sm.transport_summary(sm.run(P, "S1", s, n_vehicles=n))["served_rate"] for s in range(1, 6)]
        rates.append(np.mean(r))
    assert rates[0] <= rates[1] + 1e-9 <= rates[2] + 2e-9


def test_auto_vehicles_rule():
    P = _P()
    n, R = sm.resolve_n_vehicles(P)
    assert n == int(np.ceil(R / P.get("drt.drt_requests_per_vehicle")))
    n2, _ = sm.resolve_n_vehicles(P.with_overrides({"drt.n_vehicles": "auto+2"}))
    assert n2 == n + 2
