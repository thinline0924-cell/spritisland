"""SPEC 13章 必須テスト：test_population.py"""
import warnings

import numpy as np
import pandas as pd
import pytest

from drtsim.params import Params
from drtsim.population import build_population, assign_persona, AGE_CLASSES


@pytest.fixture(scope="module")
def big():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        P = Params.load(overrides={"region.population_total": 1_000_000})
    agents = build_population(P, np.random.default_rng(3), n_settlements=71)
    return P, agents


def test_n_elderly():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        P = Params.load()
    a = build_population(P, np.random.default_rng(0), n_settlements=71)
    # round(13,185 × 0.397) = round(5,234.4) = 5,234
    assert len(a) == 5234


def test_age_shares(big):
    P, a = big
    target = P.get("population.age_shares")
    tot = sum(target.values())
    share = a["age_class"].value_counts(normalize=True)
    for k in AGE_CLASSES:
        assert share[k] == pytest.approx(target[k] / tot, abs=0.005)


def test_car_shares(big):
    P, a = big
    target = P.get("population.car_shares")
    for k in AGE_CLASSES:
        sub = a[a["age_class"] == k]["car"].value_counts(normalize=True)
        for c in ("self_drive", "family", "none"):
            assert sub.get(c, 0.0) == pytest.approx(target[k][c], abs=0.01)


def test_max_walk_rule(big):
    P, a = big
    p = P.get("population.p_cannot_walk_500m")
    lo, hi = P.get("population.max_walk_lower_m"), P.get("population.max_walk_upper_m")
    assert a["max_walk"].between(lo, hi).all()
    for k in AGE_CLASSES:
        sub = a[a["age_class"] == k]
        assert (sub["max_walk"] < 500).mean() == pytest.approx(p[k], abs=0.01)


def test_spur_and_book(big):
    P, a = big
    assert a["spur"].between(0, P.get("population.spur_max_m")).all()
    assert (~a["can_book"]).mean() == pytest.approx(P.get("population.p_cannot_book"), abs=0.005)


def test_persona_rule():
    df = pd.DataFrame({"car": ["self_drive", "family", "none", "none", "none"],
                       "spur": [900.0, 900.0, 300.0, 600.0, 500.0],
                       "max_walk": [100.0, 100.0, 500.0, 500.0, 500.0]})
    # none かつ spur ≤ max_walk → B（500 ≤ 500 は B）、spur > max_walk → C
    assert list(assign_persona(df)) == ["A", "D", "B", "C", "B"]


def test_theta_beta_mean(big):
    P, a = big
    assert a["theta"].mean() == pytest.approx(P.get("population.theta_mean"), abs=0.01)
    assert a["theta"].between(0, 1).all()
