"""M2 住民（SPEC 6章）。

乱数はすべて一様乱数として決まった順に引き、属性へ変換する。こうすると theta の分布の
形（μ, κ）を変えても、ほかの属性と各人の順位は変わらない（キャリブレーションで使う）。
theta は Beta(μκ, (1−μ)κ) の逆関数で一様乱数から作る（ベータ分布から抜き出すことと同じ）。
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.stats import beta

from .params import Params

AGE_CLASSES = ("age_65_69", "age_70_74", "age_75_79", "age_80_84", "age_85_plus")
CARS = ("self_drive", "family", "none")
N_UNIFORMS = 7  # 年齢、500m、歩ける距離、車、予約、枝道、theta


def n_elderly(P: Params) -> int:
    return int(round(P.get("region.population_total") * P.get("population.elderly_share")))


def theta_from_uniform(u: np.ndarray, mean: float, conc: float) -> np.ndarray:
    return beta.ppf(u, mean * conc, (1.0 - mean) * conc)


def build_population(P: Params, rng: np.random.Generator, n_settlements: int) -> pd.DataFrame:
    n = n_elderly(P)
    settlement = rng.integers(0, n_settlements, size=n)  # 一様に割り当て（集落ごとの人数は多項分布）
    u = rng.random((N_UNIFORMS, n))

    shares = P.get("population.age_shares")
    p_age = np.array([shares[k] for k in AGE_CLASSES], float)
    age_idx = np.searchsorted(np.cumsum(p_age / p_age.sum()), u[0], side="right").clip(0, 4)
    age = np.array(AGE_CLASSES)[age_idx]

    speed = P.get("population.walk_speed_mps")  # 内部単位 m/分
    walk_speed = np.array([speed[k] for k in AGE_CLASSES])[age_idx]

    p_cw = P.get("population.p_cannot_walk_500m")
    cannot = u[1] < np.array([p_cw[k] for k in AGE_CLASSES])[age_idx]
    lo, hi = P.get("population.max_walk_lower_m"), P.get("population.max_walk_upper_m")
    max_walk = np.where(cannot, lo + u[2] * (500.0 - lo), 500.0 + u[2] * (hi - 500.0))

    cs = P.get("population.car_shares")
    cum = np.array([np.cumsum([cs[k][c] for c in CARS]) / sum(cs[k].values()) for k in AGE_CLASSES])
    car_idx = (u[3][:, None] >= cum[age_idx][:, :2]).sum(axis=1)
    car = np.array(CARS)[car_idx]

    can_book = u[4] >= P.get("population.p_cannot_book")
    spur = u[5] * P.get("population.spur_max_m")
    theta = theta_from_uniform(u[6], P.get("population.theta_mean"), P.get("population.theta_conc"))

    df = pd.DataFrame({
        "agent_id": np.arange(n), "settlement_id": settlement, "age_class": age,
        "walk_speed": walk_speed, "max_walk": max_walk, "car": car, "can_book": can_book,
        "spur": spur, "theta": theta, "u_theta": u[6],
    })
    df["persona"] = assign_persona(df)
    return df


def assign_persona(df: pd.DataFrame) -> np.ndarray:
    """住民像（SPEC 6.3）：A 運転、D 家族送迎、B バス停まで歩ける、C 歩けない。"""
    return np.select(
        [df["car"] == "self_drive", df["car"] == "family", df["spur"] <= df["max_walk"]],
        ["A", "D", "B"], default="C")


def set_theta(agents: pd.DataFrame, mean: float, conc: float) -> pd.DataFrame:
    """同じ一様乱数のまま theta の分布だけを変えた住民表を返す。"""
    out = agents.copy()
    out["theta"] = theta_from_uniform(out["u_theta"].to_numpy(), mean, conc)
    return out


def summary_tables(P: Params, agents: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """段階3の表：住民像別の人数、年齢階級別の歩ける距離、車の利用の割合。"""
    persona = agents["persona"].value_counts().reindex(list("ABCD"), fill_value=0)
    t1 = pd.DataFrame({"人数": persona, "割合": persona / len(agents)})
    t2 = agents.groupby("age_class").agg(
        人数=("agent_id", "size"), 歩ける距離_平均m=("max_walk", "mean"),
        歩ける距離_中央値m=("max_walk", "median"),
        m500未満の割合=("max_walk", lambda x: (x < 500).mean())).reindex(AGE_CLASSES)
    t3 = pd.crosstab(agents["age_class"], agents["car"], normalize="index").reindex(AGE_CLASSES)[list(CARS)]
    t3.loc["全体"] = agents["car"].value_counts(normalize=True).reindex(list(CARS)).to_numpy()
    return {"persona": t1, "max_walk_by_age": t2, "car_by_age": t3}


def main(argv: list[str] | None = None) -> None:
    """段階3の確認：住民像別の人数、年齢階級別の歩ける距離、車の利用の割合。"""
    import argparse
    import warnings
    from pathlib import Path

    from .simulate import build_world

    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args(argv)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        P = Params.load()
    w = build_world(P, a.seed)
    out = Path(__file__).resolve().parents[2] / "outputs" / f"population_seed{a.seed}"
    out.mkdir(parents=True, exist_ok=True)
    print(f"master_seed={a.seed} 上書き=なし  高齢者 {len(w.agents)} 人")
    for name, t in summary_tables(P, w.agents).items():
        t.to_csv(out / f"{name}.csv")
        print(f"\n# {name}\n{t.round(3).to_string()}")
    w.agents.to_parquet(out / "agents.parquet")
    w.desires.to_parquet(out / "desires.parquet")
    print(f"出力：{out}")


if __name__ == "__main__":
    main()
