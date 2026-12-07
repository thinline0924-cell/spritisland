"""SPEC 13章 必須テスト：test_region.py"""
import warnings

import numpy as np
import pytest

from drtsim.params import Params
from drtsim.region import Region, Loc, CENTER, build_region, distance, distance_matrix, bin_table


@pytest.fixture
def toy() -> Region:
    # 幹線0：集落0（r=1,000）、集落1（r=3,000）／幹線1：集落2（r=2,000）
    return Region(valley=np.array([0, 0, 1]), r=np.array([1000.0, 3000.0, 2000.0]), n_valleys=2)


def test_same_valley(toy):
    # 同じ幹線：|3,000 − 1,000| = 2,000。枝道 100 と 50 を足して 2,150
    a, b = Loc(0, 100.0, 1), Loc(1, 50.0, 2)
    assert distance(toy, a, b) == pytest.approx(100 + 2000 + 50)


def test_different_valley(toy):
    # 違う幹線：1,000 + 2,000 = 3,000。枝道 100 と 200 を足して 3,300
    a, b = Loc(0, 100.0, 1), Loc(2, 200.0, 3)
    assert distance(toy, a, b) == pytest.approx(3300)


def test_center(toy):
    # 中心部と集落1の住居（枝道 70）：3,000 + 70
    assert distance(toy, CENTER, Loc(1, 70.0, 9)) == pytest.approx(3070)
    assert distance(toy, CENTER, CENTER) == 0


def test_same_settlement_and_same_house(toy):
    # 同じ集落の別の住居：枝道どうしの和 100 + 30
    assert distance(toy, Loc(0, 100.0, 1), Loc(0, 30.0, 2)) == pytest.approx(130)
    # 同じ住居：0
    assert distance(toy, Loc(0, 100.0, 1), Loc(0, 100.0, 1)) == 0


def test_matrix_matches_scalar(toy):
    locs = [CENTER, Loc(0, 100.0, 1), Loc(1, 50.0, 2), Loc(2, 200.0, 3), Loc(0, 30.0, 4)]
    D = distance_matrix(toy, np.array([l.settlement for l in locs]),
                         np.array([l.spur for l in locs]), np.array([l.key for l in locs]))
    for i, a in enumerate(locs):
        for j, b in enumerate(locs):
            assert D[i, j] == pytest.approx(distance(toy, a, b))


def test_distance_distribution_matches_bins():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        P = Params.load(overrides={"region.n_settlements": 200_000})
    reg = build_region(P, np.random.default_rng(0))
    tab = bin_table(P, reg)
    # 大きな標本で各区間 ±2ポイント
    assert np.all(np.abs(tab["実現"] - tab["設定（正規化）"]) < 0.02)
    assert reg.r.min() >= 500.0 and reg.r.max() <= 30000.0


def test_settlement_order_within_valley():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        P = Params.load()
    reg = build_region(P, np.random.default_rng(1))
    for v in range(reg.n_valleys):
        idx = np.where(reg.valley == v)[0]
        assert np.all(np.diff(reg.r[idx]) >= 0)
