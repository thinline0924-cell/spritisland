"""M5a 予約と時間枠（SPEC 9.2、Diana & Dessouky 2004 の定義）。

予約は片道（leg）ごとに Request を一つ作る。行きと帰りで1組。
- MRT = mrt_a × DRT + mrt_b
- 行き：乗車枠 [t_dep, t_dep + 時間枠]、降車枠 [EPT + DRT, EPT + MRT]
- 帰り：t_ret = t_dep + DRT_行き + dwell、乗車枠 [t_ret, t_ret + 時間枠]、降車枠は同じ形
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import NamedTuple

from ..params import Params


@dataclass(frozen=True)
class Request:
    rid: int
    agent_id: int
    leg: str          # "out" または "ret"
    pickup: int       # 地点の番号（その日の地点表）
    drop: int
    ept: float
    lpt: float
    edt: float
    ldt: float
    mrt: float
    direct: float     # 直行の乗車時間 DRT（分）
    t_desired: float  # 希望時刻（待ち時間の基準）


class Stop(NamedTuple):
    rid: int
    is_pickup: bool
    loc: int
    e: float   # 時間枠の開始
    l: float   # 時間枠の終わり
    mrt: float


def pickup_stop(r: Request) -> Stop:
    return Stop(r.rid, True, r.pickup, r.ept, r.lpt, r.mrt)


def drop_stop(r: Request) -> Stop:
    return Stop(r.rid, False, r.drop, r.edt, r.ldt, r.mrt)


class TW(NamedTuple):
    mrt_a: float
    mrt_b: float
    window: float


def tw_params(P: Params) -> TW:
    return TW(P.get("drt.mrt_a"), P.get("drt.mrt_b"), P.get("drt.time_window_min"))


def make_leg(tw: TW, rid: int, agent_id: int, leg: str, pickup: int, drop: int,
             t_pick: float, direct: float) -> Request:
    mrt = tw.mrt_a * direct + tw.mrt_b
    return Request(rid=rid, agent_id=agent_id, leg=leg, pickup=pickup, drop=drop,
                   ept=t_pick, lpt=t_pick + tw.window, edt=t_pick + direct, ldt=t_pick + mrt,
                   mrt=mrt, direct=direct, t_desired=t_pick)


def make_pair(tw: TW, rid0: int, agent_id: int, home: int, center: int, t_dep: float,
              dwell: float, direct: float) -> tuple[Request, Request]:
    """行きと帰りの予約。直行時間は往復で同じ（木構造の距離は対称）。"""
    out = make_leg(tw, rid0, agent_id, "out", home, center, t_dep, direct)
    t_ret = t_dep + direct + dwell
    ret = make_leg(tw, rid0 + 1, agent_id, "ret", center, home, t_ret, direct)
    return out, ret
