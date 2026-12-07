"""SPEC 13章 必須テスト：test_params.py"""
import warnings

import pytest
import yaml

from drtsim.params import Params, ParamError, ParamWarning, clock_to_min, to_internal, DEFAULT_PATH


def _raw(**group):
    return {"region": group}


def _p(value, unit="m", source="出典", status="adopted", range=None):
    return {"value": value, "unit": unit, "source": source, "status": status, "range": range}


def test_real_params_load():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        P = Params.load(DEFAULT_PATH)
    assert P.get("run.n_days") == 28
    assert "region.r_max_km" in P.under_investigation()


def test_source_empty_is_error():
    with pytest.raises(ParamError):
        Params(_raw(x=_p(1, source="")))


def test_assumed_without_range_warns():
    P = Params(_raw(x=_p(1, status="assumed", range=None)))
    assert any("region.x" in w for w in P.load_warnings)
    P2 = Params(_raw(x=_p(1, status="assumed", range=[0, 2])))
    assert P2.load_warnings == []


def test_tbd_null_is_error_on_use():
    P = Params(_raw(x=_p(None, status="tbd")))  # 読み込みはできる
    with pytest.raises(ParamError):
        P.get("region.x")


def test_tbd_with_value_warns_on_use():
    P = Params(_raw(x=_p(3, status="tbd")))
    with pytest.warns(ParamWarning):
        assert P.get("region.x") == 3


def test_unit_conversion():
    # 30 km/h = 30,000 m / 60 分 = 500 m/分
    assert to_internal("v", 30, "km/h") == pytest.approx(500.0)
    # 1.03 m/s × 60 = 61.8 m/分
    assert to_internal("v", 1.03, "m/s") == pytest.approx(61.8)
    # 30 秒 = 0.5 分、3.17 秒/人 = 0.052833 分/人
    assert to_internal("v", 30, "s") == pytest.approx(0.5)
    assert to_internal("v", 3.17, "s/person") == pytest.approx(3.17 / 60)
    # 30 km = 30,000 m
    assert to_internal("v", 30, "km") == pytest.approx(30000.0)
    # "08:00" = 480 分、"17:30" = 1050 分
    assert clock_to_min("08:00") == 480.0
    assert to_internal("v", "17:30", "clock") == 1050.0
    # 年齢別の辞書も変換される
    assert to_internal("v", {"a": 0.5}, "m/s") == {"a": pytest.approx(30.0)}
    # 区間の表は境界だけ m に
    bins = to_internal("dist_to_center_bins_km", [{"low": 0, "high": 5, "share": 0.3}], "km")
    assert bins == [{"low": 0.0, "high": 5000.0, "share": 0.3}]


def test_overrides_and_range_reference():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        P = Params.load(DEFAULT_PATH, overrides={"drt.vehicle_capacity": 4,
                                                 "population.car_shares": "@range.national"})
    assert P.get("drt.vehicle_capacity") == 4
    assert P.get("population.car_shares")["age_65_69"]["self_drive"] == 0.667
    assert P.overrides["drt.vehicle_capacity"] == 4
    with pytest.raises(ParamError):
        P.with_overrides({"no.such": 1})


def test_params_used_contains_warnings(tmp_path):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        P = Params.load(DEFAULT_PATH, overrides={"demand.q_family": 0.0})
    out = tmp_path / "params_used.yaml"
    P.write_used(out)
    d = yaml.safe_load(out.read_text(encoding="utf-8"))
    assert d["overrides"] == {"demand.q_family": 0.0}
    assert any("dep_time_min" in w for w in d["warnings"])
