"""M4 固定路線の判定（SPEC 9.1）— S0。

各幹線に1本の路線。上りは終点を、下りは中心部を、同じ時刻表（等間隔）で出発する。
停留所＝集落の地点。停車時間は無視する。
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .params import Params
from .region import Region


@dataclass
class Timetable:
    dep_times: np.ndarray    # 各便の出発時刻（分）。上りは終点、下りは中心部を出る
    terminal_r: np.ndarray   # 幹線ごとの終点の距離（m）。集落のない幹線は0
    speed: float             # m/分


def build_timetable(P: Params, region: Region) -> Timetable:
    n = int(P.get("fixed_route.bus_trips_per_day"))
    t0, t1 = P.get("fixed_route.bus_first_dep"), P.get("fixed_route.bus_last_dep")
    dep = np.array([t0]) if n == 1 else np.linspace(t0, t1, n)
    term = np.zeros(region.n_valleys)
    for v in range(region.n_valleys):
        rv = region.r[region.valley == v]
        term[v] = rv.max() if len(rv) else 0.0
    return Timetable(dep_times=dep, terminal_r=term, speed=float(P.get("fixed_route.bus_speed_kmh")))


def _first_after(times: np.ndarray, t: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """各行で t 以降の最初の時刻と、その有無。times: (n, k)、t: (n,)"""
    cand = np.where(times >= t[:, None] - 1e-9, times, np.inf)
    first = cand.min(axis=1)
    return first, np.isfinite(first)


def judge_bus(P: Params, region: Region, tt: Timetable, settlement: np.ndarray, spur: np.ndarray,
              max_walk: np.ndarray, walk_speed: np.ndarray, t_dep: np.ndarray, dwell: np.ndarray) -> dict[str, np.ndarray]:
    """中心部への外出を固定路線で判定する（ベクトル化）。"""
    max_wait = P.get("fixed_route.max_wait_min")
    r = region.r[settlement]
    term = tt.terminal_r[region.valley[settlement]]
    T = tt.dep_times[None, :]

    at_stop = t_dep + spur / walk_speed
    up_pass = T + ((term - r) / tt.speed)[:, None]
    up, has_up = _first_after(up_pass, at_stop)
    wait = up - at_stop
    ride = r / tt.speed
    at_center = up + ride

    down, has_down = _first_after(np.broadcast_to(T, up_pass.shape), at_center + dwell)
    wait_ret = down - (at_center + dwell)

    too_far = spur > max_walk
    no_bus = ~too_far & (~has_up | (wait > max_wait))
    no_return = ~too_far & ~no_bus & (~has_down | (wait_ret > max_wait))
    ok = ~(too_far | no_bus | no_return)
    reason = np.select([too_far, no_bus, no_return], ["too_far", "no_bus", "no_return"], default="")
    nan = np.full(len(r), np.nan)
    return {
        "ok": ok, "reason": reason,
        "walk_m": np.where(ok, 2.0 * spur, 0.0),
        "wait": np.where(ok, wait, nan), "ride": np.where(ok, ride, nan),
        "wait_ret": np.where(ok, wait_ret, nan), "ride_ret": np.where(ok, ride, nan),
    }
