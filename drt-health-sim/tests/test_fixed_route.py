"""SPEC 13章 必須テスト：test_fixed_route.py

手計算の町：幹線1本、集落0（r=2,000m）、集落1（r=6,000m、終点）。
バス 30km/h = 500m/分、1日3便（07:00, 12:00, 17:00 = 420, 720, 1020 分）。
  上り：終点を T に出発 → 集落0 を T + (6,000−2,000)/500 = T+8 分に通過 → 中心部に T+12 分に着く
         → 集落0 通過 428, 728, 1028、中心部着 432, 732, 1032
  下り：中心部を T に出発 → 集落0 に T + 2,000/500 = T+4 分
住民：集落0、枝道100m、歩く速さ 50m/分（2分）、歩ける距離 500m、待ちの上限 60分。
"""
import warnings

import numpy as np
import pytest

from drtsim.params import Params
from drtsim.region import Region
from drtsim.fixed_route import build_timetable, judge_bus


@pytest.fixture
def setup():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        P = Params.load(overrides={"fixed_route.bus_trips_per_day": 3, "fixed_route.bus_speed_kmh": 30,
                                   "fixed_route.bus_first_dep": "07:00", "fixed_route.bus_last_dep": "17:00",
                                   "fixed_route.max_wait_min": 60})
    reg = Region(valley=np.array([0, 0]), r=np.array([2000.0, 6000.0]), n_valleys=1)
    return P, reg, build_timetable(P, reg)


def _judge(P, reg, tt, t_dep, dwell, spur=100.0, max_walk=500.0):
    return judge_bus(P, reg, tt, settlement=np.array([0]), spur=np.array([spur]),
                     max_walk=np.array([max_walk]), walk_speed=np.array([50.0]),
                     t_dep=np.array([t_dep]), dwell=np.array([dwell]))


def test_timetable(setup):
    _, _, tt = setup
    assert list(tt.dep_times) == [420.0, 720.0, 1020.0]


def test_success(setup):
    # 07:00 出発希望 → 停留所 422 → 428 の上り（待ち6分、乗車 2,000/500 = 4分）→ 中心部 432
    # 滞在250分 → 682 以降の下りは 720（待ち38分 ≤ 60）→ 成立、徒歩 2×100 = 200m
    r = _judge(*setup, t_dep=420.0, dwell=250.0)
    assert r["ok"][0] and r["reason"][0] == ""
    assert r["wait"][0] == pytest.approx(6.0)
    assert r["ride"][0] == pytest.approx(4.0)
    assert r["wait_ret"][0] == pytest.approx(38.0)
    assert r["walk_m"][0] == pytest.approx(200.0)


def test_too_far(setup):
    # 枝道 600m > 歩ける距離 500m → too_far
    r = _judge(*setup, t_dep=420.0, dwell=250.0, spur=600.0)
    assert not r["ok"][0] and r["reason"][0] == "too_far"


def test_no_bus(setup):
    # 07:10 出発希望 → 停留所 432 → 次の上りは 728（待ち296分 > 60）→ no_bus
    r = _judge(*setup, t_dep=430.0, dwell=179.0)
    assert r["reason"][0] == "no_bus"
    # 17:10 出発希望 → 上り便がもうない → no_bus
    r = _judge(*setup, t_dep=1030.0, dwell=179.0)
    assert r["reason"][0] == "no_bus"


def test_no_return(setup):
    # 07:00 出発希望、中心部 432 着、滞在179分 → 611 以降の下りは 720（待ち109分 > 60）→ no_return
    r = _judge(*setup, t_dep=420.0, dwell=179.0)
    assert r["reason"][0] == "no_return"
    assert r["walk_m"][0] == 0.0
