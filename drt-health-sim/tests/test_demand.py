"""SPEC 13章 必須テスト：test_demand.py"""
import warnings

import numpy as np
import pytest

from drtsim.params import Params
from drtsim.population import build_population
from drtsim.demand import build_desires


@pytest.fixture(scope="module")
def setup():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        P = Params.load(overrides={"region.population_total": 3000})
    agents = build_population(P, np.random.default_rng(0), n_settlements=71)
    return P, agents


def test_same_seed_same_sequence(setup):
    P, agents = setup
    d1 = build_desires(P, agents, np.random.default_rng(42))
    d2 = build_desires(P, agents, np.random.default_rng(42))
    assert d1.equals(d2)


def test_different_seed_different_sequence(setup):
    P, agents = setup
    d1 = build_desires(P, agents, np.random.default_rng(42))
    d2 = build_desires(P, agents, np.random.default_rng(43))
    assert not d1["want"].equals(d2["want"])


def test_shape_and_rules(setup):
    P, agents = setup
    d = build_desires(P, agents, np.random.default_rng(1))
    assert len(d) == len(agents) * P.get("run.n_days")
    w = d[d["want"]]
    assert set(w["dest"]) <= {"center", "local"}
    assert w["t_dep"].between(P.get("demand.dep_time_min"), P.get("demand.dep_time_max")).all()
    assert (w["dwell"] == P.get("demand.dwell_min")).all()
    # 家族の送迎は car == family の人だけ
    fam = agents.set_index("agent_id")["car"].reindex(d["agent_id"]).to_numpy() == "family"
    assert not d["family_ok"].to_numpy()[~fam].any()
    assert d.loc[fam, "family_ok"].mean() == pytest.approx(P.get("demand.q_family"), abs=0.03)
