"""M1 仮想の町（SPEC 5章）。

中心部（節点0）から n_valleys 本の幹線が延び、集落は幹線の上にある木構造の道路網。
距離関数 `distance` / `distance_matrix` を一か所にまとめ、固定路線と DRT の両方が使う。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import NamedTuple

import numpy as np
import pandas as pd

from .params import Params


@dataclass
class Region:
    valley: np.ndarray  # 集落ごとの幹線番号（int）
    r: np.ndarray       # 集落ごとの中心部からの道路距離（m）
    n_valleys: int

    @property
    def n_settlements(self) -> int:
        return len(self.r)


class Loc(NamedTuple):
    """地点。settlement=-1 は中心部。key が同じなら同じ地点（距離0）。"""
    settlement: int
    spur: float
    key: int


CENTER = Loc(-1, 0.0, -1)


def _bins(P: Params) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """区間の下限・上限（m）と正規化した確率。"""
    bins = P.get("region.dist_to_center_bins_km")
    r_min, r_max = P.get("region.r_min_km"), P.get("region.r_max_km")
    lows = np.array([r_min if i == 0 else b["low"] for i, b in enumerate(bins)], float)
    highs = np.array([r_max if b["high"] is None else b["high"] for b in bins], float)
    share = np.array([b["share"] for b in bins], float)
    return lows, highs, share / share.sum()


def build_region(P: Params, rng: np.random.Generator) -> Region:
    """集落の幹線番号と距離を作る。集落IDは（幹線、r）の順に並べる。"""
    n = int(P.get("region.n_settlements"))
    nv = int(P.get("region.n_valleys"))
    lows, highs, prob = _bins(P)
    k = rng.choice(len(prob), size=n, p=prob)
    r = rng.uniform(lows[k], highs[k])
    valley = rng.integers(0, nv, size=n)
    order = np.lexsort((r, valley))
    return Region(valley=valley[order].astype(int), r=r[order], n_valleys=nv)


def settlement_distance(region: Region, s: np.ndarray, t: np.ndarray) -> np.ndarray:
    """集落どうし（-1 は中心部）の道路距離。"""
    s, t = np.asarray(s), np.asarray(t)
    rs = np.where(s >= 0, region.r[np.maximum(s, 0)], 0.0)
    rt = np.where(t >= 0, region.r[np.maximum(t, 0)], 0.0)
    vs = np.where(s >= 0, region.valley[np.maximum(s, 0)], -1)
    vt = np.where(t >= 0, region.valley[np.maximum(t, 0)], -2)
    same_valley = (vs == vt) & (s >= 0) & (t >= 0)
    return np.where(same_valley, np.abs(rs - rt), rs + rt)


def distance(region: Region, a: Loc, b: Loc) -> float:
    """二つの地点の道路距離（m）＝ spur_a + 集落間距離 + spur_b。同じ地点は0。"""
    if a.key == b.key:
        return 0.0
    if a.settlement == b.settlement:
        return a.spur + b.spur
    return a.spur + float(settlement_distance(region, np.array(a.settlement), np.array(b.settlement))) + b.spur


def distance_matrix(region: Region, settlement: np.ndarray, spur: np.ndarray, key: np.ndarray) -> np.ndarray:
    """地点の列どうしの距離行列（`distance` と同じ規則）。"""
    s = np.asarray(settlement)
    D = settlement_distance(region, s[:, None], s[None, :])
    D = np.where(s[:, None] == s[None, :], 0.0, D) + spur[:, None] + spur[None, :]
    D[key[:, None] == key[None, :]] = 0.0
    return D


def settlements_table(region: Region, n_elderly: np.ndarray | None = None) -> pd.DataFrame:
    df = pd.DataFrame({"settlement_id": np.arange(region.n_settlements),
                       "valley": region.valley, "r_m": region.r})
    if n_elderly is not None:
        df["n_elderly"] = n_elderly
    return df


def bin_table(P: Params, region: Region) -> pd.DataFrame:
    """集落の中心部までの距離の分布（設定の区間確率との比較）。"""
    lows, highs, prob = _bins(P)
    edges = np.append(lows[0], highs)
    counts = np.histogram(region.r, bins=np.append(lows, highs[-1]))[0]
    labels = [f"{lo/1000:g}〜{hi/1000:g} km" for lo, hi in zip(lows, highs)]
    return pd.DataFrame({"区間": labels, "設定（正規化）": prob,
                         "集落数": counts, "実現": counts / counts.sum()})


def main(argv: list[str] | None = None) -> None:
    """段階2の確認：master_seed の町の図（図1）と、距離の分布の表を outputs/town_seed<seed>/ に出す。"""
    import argparse
    import warnings
    from pathlib import Path

    from .figures import fig1_town
    from .simulate import build_world, settlement_counts

    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args(argv)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        P = Params.load()
    w = build_world(P, a.seed)
    out = Path(__file__).resolve().parents[2] / "outputs" / f"town_seed{a.seed}"
    st = settlements_table(w.region, settlement_counts(w))
    out.mkdir(parents=True, exist_ok=True)
    st.to_csv(out / "settlements.csv", index=False)
    tab = bin_table(P, w.region)
    tab.to_csv(out / "distance_bins.csv", index=False)
    fig1_town(st, w.region.n_valleys, out, P.get("region.r_max_km"))
    print(f"master_seed={a.seed} 上書き=なし  集落 {w.region.n_settlements}、幹線 {w.region.n_valleys}")
    print(tab.round(3).to_string(index=False))
    print(st.groupby("valley").agg(集落数=("settlement_id", "size"), 終点km=("r_m", lambda x: x.max() / 1000),
                                   高齢者=("n_elderly", "sum")).round(1).to_string())
    print(f"出力：{out}")


if __name__ == "__main__":
    main()
