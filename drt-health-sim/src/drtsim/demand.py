"""M3 外出の希望（SPEC 7章）。

住民×日の一様乱数を決まった順（外出したいか、行き先、時刻、家族の送迎）で引いて作る。
どのシナリオでも同じ列になる（共通乱数法）。
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .params import Params


def desire_uniforms(n_agents: int, n_days: int, rng: np.random.Generator) -> np.ndarray:
    """形 (4, 住民, 日) の一様乱数。0:外出、1:行き先、2:出発時刻、3:家族の送迎。"""
    return rng.random((4, n_agents, n_days))


def build_desires(P: Params, agents: pd.DataFrame, rng: np.random.Generator,
                  uniforms: np.ndarray | None = None) -> pd.DataFrame:
    n, days = len(agents), int(P.get("run.n_days"))
    u = desire_uniforms(n, days, rng) if uniforms is None else uniforms
    theta = agents["theta"].to_numpy()[:, None]
    want = u[0] < theta
    center = u[1] < P.get("demand.p_center")
    t0, t1 = P.get("demand.dep_time_min"), P.get("demand.dep_time_max")
    t_dep = t0 + u[2] * (t1 - t0)
    family = (agents["car"].to_numpy() == "family")[:, None]
    family_ok = family & (u[3] < P.get("demand.q_family"))
    dest = np.where(want, np.where(center, "center", "local"), "none")
    return pd.DataFrame({
        "agent_id": np.repeat(agents["agent_id"].to_numpy(), days),
        "day": np.tile(np.arange(days), n),
        "want": want.ravel(),
        "dest": pd.Categorical(dest.ravel(), categories=["center", "local", "none"]),
        "t_dep": t_dep.ravel(),
        "dwell": np.full(n * days, float(P.get("demand.dwell_min"))),
        "family_ok": family_ok.ravel(),
    })
