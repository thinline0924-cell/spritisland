"""M5b 経路の時刻計算と実行可能性の判定（SPEC 9.2）。

経路は 車庫 → 停車の列 → 車庫。時刻は前から順に計算し、枠の開始より早く着けば待つ。
停車時間 = 固定時間 ＋ 乗る人数×乗車時間 ＋ 降りる人数×降車時間。
同じ地点に続けて停まる場合（例：中心部で複数人が降りる）は一回の停車とみなし、固定時間は最初の1回だけ数える。
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .requests import Stop

EPS = 1e-9


@dataclass
class DayContext:
    D: np.ndarray            # 地点間の距離（m）
    speed: float             # m/分
    depot: int
    shift_start: float
    shift_end: float
    capacity: int
    stop_fixed: float        # 分
    board: float             # 分/人
    alight: float            # 分/人
    Tm: np.ndarray = field(init=False, repr=False)  # 移動時間（分）の行列
    T: list = field(init=False, repr=False)         # 同じ値の Python のリスト（逐次計算の速さのため）
    Dl: list = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self.Tm = self.D / self.speed
        self.Dl = self.D.tolist()
        self.T = self.Tm.tolist()


def service_time(ctx: DayContext, stop: Stop, prev_loc: int) -> float:
    fixed = 0.0 if stop.loc == prev_loc else ctx.stop_fixed
    return fixed + (ctx.board if stop.is_pickup else ctx.alight)


def evaluate(route: list[Stop], ctx: DayContext) -> tuple[bool, float, dict]:
    """経路の時刻を計算し、実行可能か判定する。

    返り値：(実行可能か, 総走行距離 m, 時刻の辞書)。時刻の辞書は arrival・start・departure（停車ごと）、
    end（車庫に戻る時刻）、ride（予約ごとの乗車時間）、load（各停車を出たあとの人数）。
    """
    T, Dl = ctx.T, ctx.Dl
    loc, t = ctx.depot, ctx.shift_start
    dist, load, feasible = 0.0, 0, True
    picked: dict[int, float] = {}
    ride: dict[int, float] = {}
    arr_l, st_l, dep_l, load_l = [], [], [], []
    for s in route:
        a = t + T[loc][s.loc]
        dist += Dl[loc][s.loc]
        start = a if a >= s.e else s.e
        if start > s.l + EPS:
            feasible = False
        dep = start + service_time(ctx, s, loc)
        if s.is_pickup:
            load += 1
            if load > ctx.capacity:
                feasible = False
            picked[s.rid] = dep
        else:
            if s.rid not in picked:
                feasible = False
            else:
                r = start - picked[s.rid]
                ride[s.rid] = r
                if r > s.mrt + EPS:
                    feasible = False
            load -= 1
        arr_l.append(a); st_l.append(start); dep_l.append(dep); load_l.append(load)
        loc, t = s.loc, dep
    end = t + T[loc][ctx.depot]
    dist += Dl[loc][ctx.depot]
    if end > ctx.shift_end + EPS:
        feasible = False
    return feasible, dist, {"arrival": arr_l, "start": st_l, "departure": dep_l, "end": end,
                            "ride": ride, "load": load_l}


def evaluate_fast(route: list[Stop], ctx: DayContext) -> bool:
    """evaluate と同じ判定を、違反が見つかったところで打ち切って返す（挿入法の内側で使う）。"""
    T = ctx.T
    loc, t, load = ctx.depot, ctx.shift_start, 0
    picked: dict[int, float] = {}
    cap, fixed, board, alight = ctx.capacity, ctx.stop_fixed, ctx.board, ctx.alight
    for s in route:
        a = t + T[loc][s.loc]
        start = a if a >= s.e else s.e
        if start > s.l + EPS:
            return False
        if s.is_pickup:
            load += 1
            if load > cap:
                return False
            t = start + (0.0 if s.loc == loc else fixed) + board
            picked[s.rid] = t
        else:
            p = picked.get(s.rid)
            if p is None or start - p > s.mrt + EPS:
                return False
            load -= 1
            t = start + (0.0 if s.loc == loc else fixed) + alight
        loc = s.loc
    return t + T[loc][ctx.depot] <= ctx.shift_end + EPS
