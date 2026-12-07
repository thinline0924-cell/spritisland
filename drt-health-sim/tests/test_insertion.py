"""SPEC 13章 必須テスト：test_insertion.py（車1台・予約3件の手計算）

地点：0＝車庫（中心部）、1＝A、2＝B（A と同じ幹線で中心部から 3,000m、4,000m）、3＝C（別の幹線で 2,000m）。
    距離：0-1 3,000、0-2 4,000、1-2 1,000、0-3 2,000、1-3 5,000、2-3 6,000
挿入の費用は総走行距離の増分。同じ費用なら車両番号、乗車位置、降車位置の小さい順（位置の順は本実装の取り決め）。
"""
import itertools

import numpy as np
import pytest

from drtsim.drt.requests import Request, TW, make_pair
from drtsim.drt.schedule import DayContext, evaluate
from drtsim.drt.insertion import Fleet, insert_request, solve_day, brute_force_best

D = np.array([[0, 3000, 4000, 2000], [3000, 0, 1000, 5000], [4000, 1000, 0, 6000], [2000, 5000, 6000, 0]], float)


def ctx(shift_end=1080.0, capacity=7):
    return DayContext(D=D, speed=500.0, depot=0, shift_start=420.0, shift_end=shift_end,
                      capacity=capacity, stop_fixed=0.5, board=0.05, alight=0.05)


def out_req(rid, home, ept):
    direct = D[home, 0] / 500.0
    return Request(rid=rid, agent_id=rid, leg="out", pickup=home, drop=0, ept=ept, lpt=ept + 120,
                   edt=ept + direct, ldt=ept + 100, mrt=100, direct=direct, t_desired=ept)


def test_three_requests_hand_calc():
    c = ctx()
    fleet = Fleet(1, c)
    # 予約1（A、480）：空の経路に入れるだけ。費用 0→A 3,000 + A→0 3,000 = 6,000
    assert insert_request(fleet, out_req(1, 1, 480)) == (0, 0, 0, pytest.approx(6000))
    # 予約2（B、485）：経路 [P1, D1]。候補の費用
    #   乗車を 車庫→A の間（i=0）、降車を A→車庫 の間（j=1）：4,000+1,000−3,000 = 2,000、降車は 0
    #   i=1,j=1（A→B→車庫）：1,000+4,000+0−3,000 = 2,000 など、最小 2,000 が4通りで並ぶ
    #   → 位置の小さい (i, j) = (0, 1)：経路 [P2, P1, D2, D1]
    assert insert_request(fleet, out_req(2, 2, 485)) == (0, 0, 1, pytest.approx(2000))
    assert [(s.rid, s.is_pickup) for s in fleet.routes[0]] == [(2, True), (1, True), (2, False), (1, False)]
    # 予約3（C、490）：別の幹線なので、どこに入れても 0→C→0 の往復 4,000 が増える。最小 4,000 の先頭 (0, 0)
    assert insert_request(fleet, out_req(3, 3, 490)) == (0, 0, 0, pytest.approx(4000))
    feas, dist, _ = evaluate(fleet.routes[0], c)
    # 総距離：6,000 + 2,000 + 4,000 = 12,000
    assert feas and dist == pytest.approx(12000.0)


def test_return_fails_cancels_outbound():
    tw = TW(1.3, 10.0, 10.0)
    # 行き：A を 480 に乗車、帰り：480 + 6 + 179 = 665 に中心部で乗車 → 勤務の終わり 600 を過ぎる
    out, ret = make_pair(tw, 0, 7, home=1, center=0, t_dep=480.0, dwell=179.0, direct=6.0)
    res = solve_day([(out, ret)], 1, ctx(shift_end=600.0))
    assert res.status[7] == "no_return_drt"
    assert res.fleet.routes[0] == []


def test_outbound_fails():
    tw = TW(1.3, 10.0, 10.0)
    # 乗車枠 [400, 410] には、車庫を 420 に出る車は間に合わない → no_drt
    out, ret = make_pair(tw, 0, 8, home=1, center=0, t_dep=400.0, dwell=179.0, direct=6.0)
    res = solve_day([(out, ret)], 1, ctx())
    assert res.status[8] == "no_drt"


def test_success_records():
    tw = TW(1.3, 10.0, 10.0)
    out, ret = make_pair(tw, 0, 9, home=1, center=0, t_dep=480.0, dwell=179.0, direct=6.0)
    res = solve_day([(out, ret)], 1, ctx())
    assert res.status[9] == ""
    rec = res.records[9]
    # 車庫 420 発 → A 426 着、480 まで待って乗車（待ち時間 = 乗車時刻 − 希望時刻 = 0）
    assert rec["wait"] == pytest.approx(0.0)
    # 乗車時間：A→車庫 6分（乗車の出発から降車の開始まで）
    assert rec["ride"] == pytest.approx(6.0)


@pytest.mark.parametrize("seed", range(25))
def test_filtered_insertion_equals_brute_force(seed):
    """速さのための絞り込みが、実行可能な挿入を取りこぼさないこと（総当たりと同じ答え）。"""
    rng = np.random.default_rng(seed)
    n = 7
    pts = rng.uniform(-6000, 6000, size=(n, 2)); pts[0] = 0
    Dm = np.sqrt(((pts[:, None] - pts[None]) ** 2).sum(-1))
    c = DayContext(D=Dm, speed=500.0, depot=0, shift_start=420.0, shift_end=float(rng.uniform(560, 700)),
                   capacity=int(rng.integers(1, 4)), stop_fixed=0.5, board=0.05, alight=0.07)
    fleet = Fleet(2, c)
    for k in range(10):
        home = int(rng.integers(1, n)); to_center = rng.random() < 0.6
        direct = Dm[home, 0] / 500
        ept = float(rng.uniform(420, 560)); w = float(rng.uniform(3, 30)); mrt = 1.3 * direct + 10
        r = Request(rid=k, agent_id=k, leg="out", pickup=home if to_center else 0, drop=0 if to_center else home,
                    ept=ept, lpt=ept + w, edt=ept + direct, ldt=ept + mrt, mrt=mrt, direct=direct, t_desired=ept)
        expect = brute_force_best(fleet, r)
        got = insert_request(fleet, r)
        if expect is None:
            assert got is None
        else:
            assert got is not None
            assert got[:3] == expect[:3] and got[3] == pytest.approx(expect[3])
