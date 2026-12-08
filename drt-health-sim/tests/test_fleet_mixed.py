"""車両ごとに定員と勤務の終わりが違う車隊（SPEC 13章 V5：森地ら 2022 は定員8の車5台と定員12の車4台、
終わりの時刻も車ごとに違う）。地点と距離は test_insertion.py と同じ。

    距離：0-1 3,000、0-2 4,000、1-2 1,000、0-3 2,000、1-3 5,000、2-3 6,000（速さ 500 m/分）
"""
import numpy as np
import pytest

from drtsim.drt.insertion import Fleet, brute_force_best, insert_request, vehicle_context
from drtsim.drt.requests import Request
from drtsim.drt.schedule import DayContext, evaluate

D = np.array([[0, 3000, 4000, 2000], [3000, 0, 1000, 5000], [4000, 1000, 0, 6000], [2000, 5000, 6000, 0]], float)


def base():
    return DayContext(D=D, speed=500.0, depot=0, shift_start=420.0, shift_end=1080.0,
                      capacity=7, stop_fixed=0.0, board=0.0, alight=0.0)


def out_req(rid, home, ept):
    direct = D[home, 0] / 500.0
    return Request(rid=rid, agent_id=rid, leg="out", pickup=home, drop=0, ept=ept, lpt=ept + 30,
                   edt=ept + direct, ldt=ept + 100, mrt=100, direct=direct, t_desired=ept)


def test_vehicle_context_shares_matrices():
    c = base()
    v = vehicle_context(c, capacity=12, shift_end=990.0)
    assert v.capacity == 12 and v.shift_end == 990.0 and c.capacity == 7
    assert v.Tm is c.Tm  # 行列は作り直さない


def test_capacity_per_vehicle():
    c = base()
    fleet = Fleet(2, c, [vehicle_context(c, capacity=1), vehicle_context(c, capacity=2)])
    # 予約1（A、480）：空の車は定員が違うので両方を試す。費用はどちらも 6,000 → 番号の小さい車0
    assert insert_request(fleet, out_req(1, 1, 480)) == (0, 0, 0, pytest.approx(6000))
    # 予約2（A、480）：車0は定員1で、2人を同時には乗せられない（(1,1) などは不可）。
    #   車0の (0,0)：[P2, D2, P1, D1]。A 480 乗車 → 中心部 486 → A 492（予約1の枠 [480, 510] の中）→ 中心部 498。
    #     増分 = 車庫→A→中心部→A − 車庫→A = 3,000+3,000+3,000−3,000 = 6,000
    #   車0の (2,2)：予約1を降ろした後にもう一度 A へ。増分 6,000
    #   車1（空）：6,000
    #   すべて 6,000 で並ぶので、車両・i・j の小さい (0, 0, 0)
    got = insert_request(fleet, out_req(2, 1, 480))
    assert got == (0, 0, 0, pytest.approx(6000))
    assert max(evaluate(fleet.routes[0], fleet.vctx[0])[2]["load"]) == 1
    # 総当たりでも同じ答えになる（入れる前の状態で確かめる）
    f2 = Fleet(2, c, [vehicle_context(c, capacity=1), vehicle_context(c, capacity=2)])
    insert_request(f2, out_req(1, 1, 480))
    assert brute_force_best(f2, out_req(2, 1, 480)) == (0, 0, 0, pytest.approx(6000))


def test_shift_end_per_vehicle():
    c = base()
    # 車0は 500 に終わる。予約（B、490）：乗車 490、中心部に 498、車庫も中心部なので 498 ≤ 500 で入る。
    # 予約（B、495）：中心部に着くのは 503 > 500 なので車0には入らず、車1（終わり 1080）に入る
    fleet = Fleet(2, c, [vehicle_context(c, shift_end=500.0), vehicle_context(c)])
    assert insert_request(fleet, out_req(1, 2, 490))[0] == 0
    fleet2 = Fleet(2, c, [vehicle_context(c, shift_end=500.0), vehicle_context(c)])
    assert insert_request(fleet2, out_req(2, 2, 495))[0] == 1
