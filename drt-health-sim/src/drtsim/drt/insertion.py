"""M5c 挿入法（SPEC 9.2）。予約を一件ずつ入れる基本的な挿入法（森地ら 2022 も初期解に使う）。

1. その日の予約を、行きの乗車希望時刻の早い順（同じなら住民IDの小さい順）に並べる。
2. 予約ごとに行きを入れる：すべての車両・乗車位置 i・降車位置 j（j ≥ i）のうち、実行可能で
   総走行距離の増分が最小のもの（同じなら車両番号、i、j の小さい順）。
3. 次に帰りを同じ方法で入れる。帰りが入らなければ行きも取り消す（no_return_drt）。
   行きが入らなければ no_drt。

速さのため、時刻と人数の必要条件で候補を先に絞り、増分の小さい順に完全な判定（evaluate）を
かける。最初に実行可能だった候補が答えになる。絞り込みは必要条件だけを使うので、総当たり
（brute_force_best）と同じ答えになる（tests/test_insertion.py で確かめる）。
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field

import numpy as np

from .requests import Request, Stop, drop_stop, pickup_stop
from .schedule import EPS, DayContext, evaluate, evaluate_fast


def vehicle_context(ctx: DayContext, **changes) -> DayContext:
    """定員・勤務の時刻などだけを変えた車両の条件（距離と時間の行列は共有する）。"""
    v = copy.copy(ctx)
    for k, val in changes.items():
        if k not in ("capacity", "shift_start", "shift_end", "depot"):
            raise ValueError(f"車両ごとに変えられない項目: {k}")
        setattr(v, k, val)
    return v


class Fleet:
    """車両ごとの経路と、絞り込みに使う時刻・人数の表（全車両をつないだ平らな配列でも持つ）。

    vehicle_ctxs を渡すと、車両ごとに定員・勤務の時刻・車庫を変えられる（省略時は全車が ctx）。
    """

    def __init__(self, n_vehicles: int, ctx: DayContext, vehicle_ctxs: list[DayContext] | None = None):
        self.ctx = ctx
        self.vctx = list(vehicle_ctxs) if vehicle_ctxs is not None else [ctx] * n_vehicles
        if len(self.vctx) != n_vehicles:
            raise ValueError("vehicle_ctxs の数が台数と合わない")
        self.routes: list[list[Stop]] = [[] for _ in range(n_vehicles)]
        self.cache: list[dict] = [self._build_cache([], c) for c in self.vctx]
        self._flat: dict | None = None

    def _build_cache(self, route: list[Stop], c: DayContext) -> dict:
        """位置 k（0..L）＝ locs[k] と locs[k+1] の間。dep：locs[k] を出る時刻、load：その後の人数、
        latest_next：locs[k+1] の開始の遅い限度（後ろの時間枠と勤務の終わりから逆算した必要条件）。"""
        _, _, t = evaluate(route, c)
        locs = np.array([c.depot] + [s.loc for s in route] + [c.depot], dtype=int)
        L = len(route)
        latest = np.empty(L + 2)
        latest[L + 1] = c.shift_end
        T = c.T
        for k in range(L, 0, -1):
            s = route[k - 1]
            svc = c.board if s.is_pickup else c.alight
            latest[k] = min(s.l, latest[k + 1] - svc - T[locs[k]][locs[k + 1]])
        return {"cur": locs[:-1], "nxt": locs[1:], "dep": np.array([c.shift_start] + t["departure"]),
                "load": np.array([0] + t["load"], dtype=int), "latest_next": latest[1:],
                "cap": np.full(L + 1, c.capacity, dtype=int)}

    def update(self, v: int) -> None:
        self.cache[v] = self._build_cache(self.routes[v], self.vctx[v])
        self._flat = None

    def remove(self, v: int, rid: int) -> None:
        self.routes[v] = [s for s in self.routes[v] if s.rid != rid]
        self.update(v)

    def flat(self) -> dict:
        if self._flat is None:
            lens = [len(c["cur"]) for c in self.cache]
            f = {k: np.concatenate([c[k] for c in self.cache]) for k in ("cur", "nxt", "dep", "load", "latest_next", "cap")}
            f["veh"] = np.repeat(np.arange(len(self.cache)), lens)
            f["pos"] = np.concatenate([np.arange(n) for n in lens])
            f["offset"] = np.concatenate([[0], np.cumsum(lens)])
            self._flat = f
        return self._flat


def _candidates(fleet: Fleet, r: Request, allowed: np.ndarray) -> list[tuple[float, int, int, int]]:
    """全車両の候補（費用, 車両, i, j）を必要条件で絞って返す。allowed：試す車両の真偽配列。"""
    c, f = fleet.ctx, fleet.flat()
    Tm, Dm = c.Tm, c.D
    cur, nxt, dep, load, latest, cap = f["cur"], f["nxt"], f["dep"], f["load"], f["latest_next"], f["cap"]
    p, d = r.pickup, r.drop
    base = Dm[cur, nxt]
    use = allowed[f["veh"]]

    # 乗車の条件（乗車より前の停車は変わらないので、着く時刻は正確）
    start_p = np.maximum(dep + Tm[cur, p], r.ept)
    ok_p = use & (start_p <= r.lpt + EPS) & (load + 1 <= cap)
    dep_p = start_p + c.board
    # 乗車の直後に降車（j == i）
    start_d_adj = np.maximum(dep_p + Tm[p, d], r.edt)
    ok_adj = ok_p & (start_d_adj <= r.ldt + EPS) & (start_d_adj + c.alight + Tm[d, nxt] <= latest + EPS)
    # 乗車のあと次の停車へ（j > i）
    ok_p_sep = ok_p & (dep_p + Tm[p, nxt] <= latest + EPS)
    # 降車の条件（j > i）。前の停車の出発は、乗車を入れても固定時間分より早くはならない
    start_d = np.maximum(dep - c.stop_fixed + Tm[cur, d], r.edt)
    ok_d = use & (start_d <= r.ldt + EPS) & (start_d + c.alight + Tm[d, nxt] <= latest + EPS)

    out: list[tuple[float, int, int, int]] = []
    ia = np.flatnonzero(ok_adj)
    if len(ia):
        adj = Dm[cur[ia], p] + Dm[p, d] + Dm[d, nxt[ia]] - base[ia]
        out.extend(zip(adj.tolist(), f["veh"][ia].tolist(), f["pos"][ia].tolist(), f["pos"][ia].tolist()))
    i_idx = np.flatnonzero(ok_p_sep)
    j_idx = np.flatnonzero(ok_d)
    if not len(i_idx) or not len(j_idx):
        return out
    veh = f["veh"]
    both = np.intersect1d(veh[i_idx], veh[j_idx])
    if not len(both):
        return out
    dp = Dm[cur, p] + Dm[p, nxt] - base
    dd = Dm[cur, d] + Dm[d, nxt] - base
    for v in both.tolist():
        o0 = f["offset"][v]
        iv = i_idx[veh[i_idx] == v] - o0
        jv = j_idx[veh[j_idx] == v] - o0
        lv = load[o0:f["offset"][v + 1]]
        for i in iv.tolist():
            js = jv[jv > i]
            if not len(js):
                continue
            # 乗車から降車までの間、人数 + 1 が定員以下
            runmax = np.maximum.accumulate(lv[i:js[-1] + 1])
            js = js[runmax[js - i] + 1 <= fleet.vctx[v].capacity]
            if len(js):
                cost = dp[o0 + i] + dd[o0 + js]
                out.extend((cc, v, i, jj) for cc, jj in zip(cost.tolist(), js.tolist()))
    return out


def _insert(route: list[Stop], r: Request, i: int, j: int) -> list[Stop]:
    P, Dp = pickup_stop(r), drop_stop(r)
    if i == j:
        return route[:i] + [P, Dp] + route[i:]
    return route[:i] + [P] + route[i:j] + [Dp] + route[j:]


def _vehicles_to_try(fleet: Fleet) -> np.ndarray:
    """条件の同じ空の車両は互いに同じなので、そのうち番号の最も小さい1台だけを試す。"""
    allowed = np.ones(len(fleet.routes), bool)
    seen: set = set()
    for v, rt in enumerate(fleet.routes):
        if not rt:
            c = fleet.vctx[v]
            key = (c.capacity, c.shift_start, c.shift_end, c.depot)
            allowed[v] = key not in seen
            seen.add(key)
    return allowed


def insert_request(fleet: Fleet, r: Request) -> tuple[int, int, int, float] | None:
    """予約 r を最も安い実行可能な位置に入れる。入れた (車両, i, j, 増分) を返す。入らなければ None。"""
    if not fleet.routes:
        return None
    cands = _candidates(fleet, r, _vehicles_to_try(fleet))
    if not cands:
        return None
    arr = np.array(cands)
    order = np.lexsort((arr[:, 3], arr[:, 2], arr[:, 1], np.round(arr[:, 0], 6)))
    for k in order:
        cost, v, i, j = cands[k]
        new = _insert(fleet.routes[v], r, i, j)
        if evaluate_fast(new, fleet.vctx[v]):
            fleet.routes[v] = new
            fleet.update(v)
            return v, i, j, cost
    return None


def brute_force_best(fleet: Fleet, r: Request) -> tuple[int, int, int, float] | None:
    """検証用：すべての車両・位置を完全に判定して最良の挿入を返す（経路は変えない）。"""
    best = None
    for v, route in enumerate(fleet.routes):
        c = fleet.vctx[v]
        _, base, _ = evaluate(route, c)
        L = len(route)
        for i in range(L + 1):
            for j in range(i, L + 1):
                feas, dist, _ = evaluate(_insert(route, r, i, j), c)
                if feas:
                    key = (round(dist - base, 6), v, i, j)
                    if best is None or key < best:
                        best = key
    if best is None:
        return None
    return best[1], best[2], best[3], best[0]


# ---------------------------------------------------------------- 1日分を解く
@dataclass
class DayResult:
    fleet: Fleet
    status: dict[int, str] = field(default_factory=dict)       # 住民ID → "" / no_drt / no_return_drt
    records: dict[int, dict] = field(default_factory=dict)     # 成立した住民の待ち・乗車時間
    vehicles: list[dict] = field(default_factory=list)


def solve_day(pairs: list[tuple[Request, Request]], n_vehicles: int, ctx: DayContext,
              vehicle_ctxs: list[DayContext] | None = None) -> DayResult:
    fleet = Fleet(n_vehicles, ctx, vehicle_ctxs)
    res = DayResult(fleet=fleet)
    for out, ret in sorted(pairs, key=lambda pr: (pr[0].ept, pr[0].agent_id)):
        if n_vehicles == 0:
            res.status[out.agent_id] = "no_drt"
            continue
        got = insert_request(fleet, out)
        if got is None:
            res.status[out.agent_id] = "no_drt"
            continue
        if insert_request(fleet, ret) is None:
            fleet.remove(got[0], out.rid)
            res.status[out.agent_id] = "no_return_drt"
            continue
        res.status[out.agent_id] = ""
    _record(res, {pr[0].rid: pr[0] for pr in pairs} | {pr[1].rid: pr[1] for pr in pairs})
    return res


def _record(res: DayResult, reqs: dict[int, Request]) -> None:
    """成立した予約ごとの乗車時刻・待ち時間・乗車時間と、車両ごとの集計を記録する。"""
    for v, route in enumerate(res.fleet.routes):
        ctx = res.fleet.vctx[v]
        feas, dist, t = evaluate(route, ctx)
        assert feas, "確定した経路が実行不可能になっている"
        loc, load, empty, pkm = ctx.depot, 0, 0.0, 0.0
        for s, st, ld in zip(route, t["start"], t["load"]):
            leg = ctx.Dl[loc][s.loc]
            empty += leg if load == 0 else 0.0
            pkm += leg * load
            load, loc = ld, s.loc
            if s.is_pickup:
                r = reqs[s.rid]
                key = "wait" if r.leg == "out" else "wait_ret"
                res.records.setdefault(r.agent_id, {})[key] = st - r.t_desired
                res.records[r.agent_id]["vehicle"] = v
        empty += ctx.Dl[loc][ctx.depot]
        for rid, ride in t["ride"].items():
            r = reqs[rid]
            res.records.setdefault(r.agent_id, {})["ride" if r.leg == "out" else "ride_ret"] = ride
        res.vehicles.append({
            "vehicle": v, "distance_m": dist, "empty_distance_m": empty, "passenger_m": pkm,
            "operating_min": (t["end"] - ctx.shift_start) if route else 0.0,
            "boardings": sum(1 for s in route if s.is_pickup), "capacity": ctx.capacity,
        })
