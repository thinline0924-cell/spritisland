"""SPEC 13章 必須テスト：test_schedule.py（車1台・予約2件の手計算）

地点：0＝車庫（中心部）、1＝住居A、2＝住居B。距離（m）：
    0-1: 3,000   0-2: 4,000   1-2: 1,000
速度 500 m/分 → 移動時間：0-1 6分、0-2 8分、1-2 2分。
停車時間：固定 0.5分 ＋ 乗る人数×0.1分 ＋ 降りる人数×0.2分（手計算しやすい値に置き換える）。
勤務 420〜1080 分。
"""
import numpy as np
import pytest

from drtsim.drt.requests import Request, Stop, pickup_stop, drop_stop
from drtsim.drt.schedule import DayContext, evaluate

D = np.array([[0, 3000, 4000], [3000, 0, 1000], [4000, 1000, 0]], float)


def ctx(capacity=7, shift_end=1080.0):
    return DayContext(D=D, speed=500.0, depot=0, shift_start=420.0, shift_end=shift_end,
                      capacity=capacity, stop_fixed=0.5, board=0.1, alight=0.2)


def req(rid, p, d, e, l, edt, ldt, mrt):
    return Request(rid=rid, agent_id=rid, leg="out", pickup=p, drop=d, ept=e, lpt=l, edt=edt, ldt=ldt,
                   mrt=mrt, direct=0.0, t_desired=e)


# 予約1：住居A→車庫、乗車枠 [480, 490]、降車枠 [486, 500]、MRT 20分
# 予約2：住居B→車庫、乗車枠 [485, 495]、降車枠 [493, 510]、MRT 20分
R1 = req(1, 1, 0, 480, 490, 486, 500, 20)
R2 = req(2, 2, 0, 485, 495, 493, 510, 20)


def route_ok():
    return [pickup_stop(R1), pickup_stop(R2), drop_stop(R1), drop_stop(R2)]


def test_times_and_waits():
    feas, dist, t = evaluate(route_ok(), ctx())
    # 車庫を420に出発 → 住居A 426着、枠の開始480まで54分待つ → 480開始、停車 0.5+0.1=0.6 → 480.6発
    # → 住居B 482.6着、枠の開始485まで待つ → 485開始、0.6 → 485.6発
    # → 車庫 493.6着（B→車庫 8分）。降車2件は同じ地点：1件目 0.5+0.2=0.7、2件目は固定時間なし 0.2
    #   予約1の降車：開始 max(493.6, 486)=493.6 → 494.3発。予約2：開始 494.3 → 494.5発
    # → 車庫に戻る 494.5（同じ地点）
    assert feas
    assert t["arrival"] == pytest.approx([426.0, 482.6, 493.6, 494.3])
    assert t["start"] == pytest.approx([480.0, 485.0, 493.6, 494.3])
    assert t["departure"] == pytest.approx([480.6, 485.6, 494.3, 494.5])
    assert t["end"] == pytest.approx(494.5)
    # 乗車時間：予約1 493.6 − 480.6 = 13.0、予約2 494.3 − 485.6 = 8.7
    assert t["ride"] == pytest.approx({1: 13.0, 2: 8.7})
    # 走行距離：0→1 3,000 + 1→2 1,000 + 2→0 4,000 = 8,000m
    assert dist == pytest.approx(8000.0)


def test_capacity_violation():
    feas, _, _ = evaluate(route_ok(), ctx(capacity=1))  # 2人同時に乗る
    assert not feas


def test_time_window_violation():
    late = req(3, 2, 0, 400, 405, 408, 420, 20)  # 乗車枠の終わり 405 に間に合わない（車庫発420）
    feas, _, _ = evaluate([pickup_stop(late), drop_stop(late)], ctx())
    assert not feas


def test_mrt_violation():
    # 予約1の MRT を 10分にすると、乗車時間 13.0 分で違反
    r1 = req(1, 1, 0, 480, 490, 486, 500, 10)
    feas, _, _ = evaluate([pickup_stop(r1), pickup_stop(R2), drop_stop(r1), drop_stop(R2)], ctx())
    assert not feas


def test_shift_end_violation():
    feas, _, _ = evaluate(route_ok(), ctx(shift_end=494.0))
    assert not feas


def test_drop_before_pickup_is_infeasible():
    feas, _, _ = evaluate([drop_stop(R1), pickup_stop(R1)], ctx())
    assert not feas
