"""P0 乱数の種の管理（SPEC 4.2）。

SeedSequence(master_seed) から用途ごとの子の種を、決まった順で作る。
region・population・demand の種はシナリオによらない（共通乱数法）。
"""
from __future__ import annotations

import numpy as np

STREAMS = ("region", "population", "demand", "fixed_route", "drt")


def seeds(master_seed: int) -> dict[str, np.random.SeedSequence]:
    children = np.random.SeedSequence(master_seed).spawn(len(STREAMS))
    return dict(zip(STREAMS, children))


def rng(master_seed: int, stream: str) -> np.random.Generator:
    """用途 stream の乱数生成器。同じ master_seed と stream なら常に同じ列を返す。"""
    if stream not in STREAMS:
        raise ValueError(f"未知の用途です: {stream}")
    return np.random.default_rng(seeds(master_seed)[stream])
