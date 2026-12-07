"""M8 歩数・閉じこもり・医療費（SPEC 11章）。後処理であり、交通の計算はしない。

入力は simulate.py が書き出した外出の記録（outings）と住民表（agents）だけ。
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .params import Params

PUBLIC_MODES = ("bus", "drt")


# ---------------------------------------------------------------- 外出日数・閉じこもり
def outing_days(outings: pd.DataFrame) -> pd.Series:
    """住民ごとの外出日数（成立した日。1日に外出は最大1回）。"""
    return outings.groupby("agent_id")["success"].sum().astype(int)


def is_closed(P: Params, n_days_out: pd.Series) -> pd.Series:
    """閉じこもり：28日の外出日が4日未満（週1回未満）。"""
    return n_days_out < P.get("calibration.bin_thresholds_days_in_28")["weekly"]


def freq_bin(P: Params, n_days_out: pd.Series) -> pd.Series:
    """外出頻度の4区分（SPEC 10.2）。"""
    th = P.get("calibration.bin_thresholds_days_in_28")
    n = np.asarray(n_days_out)
    lab = np.select([n >= th["daily"], n >= th["every_2_3_days"], n >= th["weekly"]],
                    ["daily", "every_2_3_days", "weekly"], default="rarely")
    return pd.Series(lab, index=getattr(n_days_out, "index", None))


def freq_shares(P: Params, n_days_out: pd.Series) -> pd.Series:
    b = freq_bin(P, n_days_out)
    return b.value_counts(normalize=True).reindex(["daily", "every_2_3_days", "weekly", "rarely"], fill_value=0.0)


# ---------------------------------------------------------------- 歩数
def walk_steps(P: Params, walk_m: np.ndarray, walk_speed: np.ndarray) -> np.ndarray:
    """徒歩の歩数 = 徒歩距離 ÷ 歩く速さ（m/分）× 歩数/分。"""
    return walk_m / walk_speed * P.get("health.steps_per_min")


def _speed_of(outings: pd.DataFrame, agents: pd.DataFrame) -> np.ndarray:
    return agents.set_index("agent_id")["walk_speed"].reindex(outings["agent_id"]).to_numpy()


def wbar_steps(P: Params, outings_s0: pd.DataFrame, agents: pd.DataFrame) -> float:
    """W̄_steps：S0 で bus を使って外出した日の徒歩の歩数の平均。access_baseline=zero なら0。"""
    if P.get("health.access_baseline") == "zero":
        return 0.0
    bus = outings_s0[(outings_s0["mode"] == "bus") & outings_s0["success"]]
    if bus.empty:
        return 0.0
    return float(walk_steps(P, bus["walk_m"].to_numpy(), _speed_of(bus, agents)).mean())


def daily_steps(P: Params, outings: pd.DataFrame, agents: pd.DataFrame, wbar_steps: float) -> np.ndarray:
    """住民×日の歩数。公共交通（bus・drt）の日だけ徒歩の差を加減する。"""
    out = P.get("health.steps_out")
    steps = np.where(outings["success"].to_numpy(), float(out), float(P.get("health.steps_nonout")))
    pub = outings["success"].to_numpy() & outings["mode"].isin(PUBLIC_MODES).to_numpy()
    ws = walk_steps(P, outings["walk_m"].to_numpy(), _speed_of(outings, agents))
    return np.where(pub, out + ws - wbar_steps, steps)


def mean_daily_steps(P: Params, outings: pd.DataFrame, agents: pd.DataFrame, wbar: float) -> pd.Series:
    s = pd.Series(daily_steps(P, outings, agents, wbar), index=outings.index)
    return s.groupby(outings["agent_id"]).mean()


# ---------------------------------------------------------------- 医療費
def coefficients(P: Params) -> dict[str, float]:
    """係数4通り（基本 0.065・0.072、下限 0.0015・0.0044）。二つの系統は足し合わせない。"""
    vals = list(P.get("health.med_coef_base")) + list(P.get("health.med_coef_lower"))
    return {f"{v:g}": float(v) for v in vals}


def annual_saving(diff_steps_per_day: np.ndarray, coef: float) -> np.ndarray:
    """1人あたり年間医療費抑制額 = 1日あたり歩数の差 × 係数 × 365。"""
    return np.asarray(diff_steps_per_day) * coef * 365.0


# ---------------------------------------------------------------- 住民ごとの指標とシナリオの差
def per_agent(P: Params, outings: pd.DataFrame, agents: pd.DataFrame, wbar: float) -> pd.DataFrame:
    n = outing_days(outings).reindex(agents["agent_id"], fill_value=0)
    s = mean_daily_steps(P, outings, agents, wbar).reindex(agents["agent_id"])
    return pd.DataFrame({"agent_id": agents["agent_id"].to_numpy(), "persona": agents["persona"].to_numpy(),
                         "age_class": agents["age_class"].to_numpy(), "n_out": n.to_numpy(),
                         "weekly_out": n.to_numpy() / 4.0, "closed": is_closed(P, n).to_numpy(),
                         "steps": s.to_numpy()})


def compare(P: Params, base: pd.DataFrame, alt: pd.DataFrame) -> pd.DataFrame:
    """同じ master_seed の同じ住民どうしで差を取る（alt − base）。"""
    d = alt[["agent_id", "persona", "age_class"]].copy()
    d["d_steps"] = alt["steps"].to_numpy() - base["steps"].to_numpy()
    d["exited_closed"] = base["closed"].to_numpy() & ~alt["closed"].to_numpy()
    d["entered_closed"] = ~base["closed"].to_numpy() & alt["closed"].to_numpy()
    for k, c in coefficients(P).items():
        d[f"saving_{k}"] = annual_saving(d["d_steps"].to_numpy(), c)
    return d
