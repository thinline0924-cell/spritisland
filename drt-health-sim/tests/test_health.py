"""SPEC 13章 必須テスト：test_health.py"""
import warnings

import numpy as np
import pandas as pd
import pytest

from drtsim.params import Params
from drtsim import health


@pytest.fixture
def P():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return Params.load()


def _out(rows):
    return pd.DataFrame(rows, columns=["agent_id", "day", "success", "mode", "walk_m"])


def test_steps_formula(P):
    agents = pd.DataFrame({"agent_id": [0], "walk_speed": [50.0]})
    out = _out([(0, 0, True, "bus", 400.0), (0, 1, True, "drt", 0.0), (0, 2, True, "car", 0.0),
                (0, 3, False, "none", 0.0), (0, 4, True, "walk_local", 0.0)])
    s = health.daily_steps(P, out, agents, wbar_steps=600.0)
    # bus：徒歩 400m ÷ 50m/分 = 8分 × 100歩/分 = 800歩 → 7,000 + 800 − 600 = 7,200
    # drt：徒歩 0 → 7,000 + 0 − 600 = 6,400
    # car・walk_local：7,000、外出なし：1,717
    assert list(s) == pytest.approx([7200, 6400, 7000, 1717, 7000])


def test_wbar_mean_and_zero(P):
    agents = pd.DataFrame({"agent_id": [0, 1], "walk_speed": [50.0, 100.0]})
    s0 = _out([(0, 0, True, "bus", 400.0), (1, 0, True, "bus", 400.0), (1, 1, True, "car", 0.0)])
    # 800歩と 400m÷100m/分=4分=400歩 の平均 = 600歩（bus の日だけ）
    assert health.wbar_steps(P, s0, agents) == pytest.approx(600.0)
    Pz = P.with_overrides({"health.access_baseline": "zero"})
    assert health.wbar_steps(Pz, s0, agents) == 0.0


def test_wbar_makes_s0_bus_mean_equal_steps_out(P):
    rng = np.random.default_rng(0)
    agents = pd.DataFrame({"agent_id": np.arange(50), "walk_speed": rng.uniform(30, 60, 50)})
    s0 = _out([(i, 0, True, "bus", float(rng.uniform(0, 1000))) for i in range(50)])
    w = health.wbar_steps(P, s0, agents)
    s = health.daily_steps(P, s0, agents, w)
    # 二重計上を防ぐ：S0 のバス利用日の平均歩数は steps_out に一致する
    assert s.mean() == pytest.approx(P.get("health.steps_out"))


def test_closed_threshold(P):
    # 28日で外出3日 → 閉じこもり、4日 → そうでない
    out = _out([(0, d, d < 3, "car", 0.0) for d in range(28)] + [(1, d, d < 4, "car", 0.0) for d in range(28)])
    n = health.outing_days(out)
    assert list(health.is_closed(P, n)) == [True, False]


def test_freq_bins(P):
    n = pd.Series([22, 21, 8, 7, 4, 3, 0])
    assert list(health.freq_bin(P, n)) == ["daily", "every_2_3_days", "every_2_3_days", "weekly", "weekly", "rarely", "rarely"]


def test_medical_saving_formula(P):
    # 1日あたり 100歩の増加 × 0.065円 × 365日 = 2,372.5円
    assert health.annual_saving(np.array([100.0]), 0.065)[0] == pytest.approx(2372.5)
    coefs = health.coefficients(P)
    assert coefs == {"0.065": 0.065, "0.072": 0.072, "0.0015": 0.0015, "0.0044": 0.0044}
