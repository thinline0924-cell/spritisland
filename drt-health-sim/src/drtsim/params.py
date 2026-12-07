"""P0 設定の読み込みと検査（SPEC 4章）。

- params.yaml の各項目を `Param`（value・unit・source・status・range）として読む。
- 単位の変換（km→m、km/h→m/分、m/s→m/分、秒→分、"HH:MM"→分）はこのファイルだけで行う。
- 実験ファイルの overrides で値を上書きできる。
"""
from __future__ import annotations

import argparse
import copy
import re
import warnings
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, field_validator

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "configs" / "params.yaml"
GROUPS = ("run", "region", "population", "demand", "fixed_route", "drt", "calibration", "health", "validation")
Status = Literal["adopted", "provisional", "assumed", "calibrated", "tbd"]


class ParamError(ValueError):
    """パラメータの不備（出典なし、未定の値の使用など）。"""


class ParamWarning(UserWarning):
    """パラメータの注意（range のない assumed、仮の値の tbd など）。"""


class Param(BaseModel):
    value: Any
    unit: str
    source: str
    status: Status
    range: Any = None

    @field_validator("source")
    @classmethod
    def _source_not_empty(cls, v: str) -> str:
        if v is None or not str(v).strip():
            raise ValueError("source が空です。出典のない値は使えません（CLAUDE.md 2）")
        return v

    @property
    def under_investigation(self) -> bool:
        return str(self.source).startswith("調査中")


# ---------------------------------------------------------------- 単位の変換
def clock_to_min(s: str) -> float:
    """"HH:MM" を0時からの分にする。"""
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(s).strip())
    if not m:
        raise ParamError(f"時刻の形式が不正です: {s!r}")
    return float(int(m.group(1)) * 60 + int(m.group(2)))


_FACTORS = {
    "km": 1000.0,           # → m
    "km/h": 1000.0 / 60.0,  # → m/分
    "m/s": 60.0,            # → m/分
    "s": 1.0 / 60.0,        # → 分
    "s/person": 1.0 / 60.0, # → 分/人
}


def _convert_leaves(x: Any, f: float) -> Any:
    if isinstance(x, dict):
        return {k: _convert_leaves(v, f) for k, v in x.items()}
    if isinstance(x, list):
        return [_convert_leaves(v, f) for v in x]
    if isinstance(x, (int, float)) and not isinstance(x, bool):
        return float(x) * f
    return x


def to_internal(name: str, value: Any, unit: str) -> Any:
    """設定ファイルの単位から内部単位（分・メートル）へ変換する。"""
    if value is None:
        return None
    if unit == "clock":
        if isinstance(value, list):
            return [clock_to_min(v) for v in value]
        return clock_to_min(value)
    if name == "dist_to_center_bins_km":
        # 区間の境界だけを m にする（share は割合のまま）
        return [
            {"low": None if b["low"] is None else b["low"] * 1000.0,
             "high": None if b["high"] is None else b["high"] * 1000.0,
             "share": float(b["share"])}
            for b in value
        ]
    f = _FACTORS.get(unit)
    if f is None:
        return value
    return _convert_leaves(value, f)


# ---------------------------------------------------------------- 本体
class Params:
    """全パラメータ。`get("group.name")` で内部単位の値を返す。"""

    def __init__(self, raw: dict[str, Any], path: Path | None = None):
        self.raw = raw
        self.path = path
        self.overrides: dict[str, Any] = {}
        self.params: dict[str, Param] = {}
        self.load_warnings: list[str] = []
        for g in GROUPS:
            for name, body in (raw.get(g) or {}).items():
                key = f"{g}.{name}"
                try:
                    p = Param(**body)
                except Exception as e:  # pydantic の検査エラーを分かりやすく
                    raise ParamError(f"{key}: {e}") from e
                self.params[key] = p
                if p.status == "assumed" and p.range is None:
                    self.load_warnings.append(f"{key}: status が assumed なのに range がありません")
        self.runtime_warnings: set[str] = set()

    # ---------------------------------------------- 読み込み
    @classmethod
    def load(cls, path: str | Path | None = None, overrides: dict[str, Any] | None = None) -> "Params":
        path = Path(path) if path else DEFAULT_PATH
        with open(path, encoding="utf-8") as f:
            raw = yaml.safe_load(f)
        p = cls(raw, path)
        for w in p.load_warnings:
            warnings.warn(w, ParamWarning, stacklevel=2)
        if overrides:
            p = p.with_overrides(overrides)
        return p

    def with_overrides(self, overrides: dict[str, Any]) -> "Params":
        """上書きした新しい Params を返す。値に "@range.<名前>" と書くと range の中の値を使う。"""
        new = copy.deepcopy(self)
        for key, val in (overrides or {}).items():
            if key not in new.params:
                raise ParamError(f"上書きの対象がありません: {key}")
            p = new.params[key]
            if isinstance(val, str) and val.startswith("@range."):
                sub = val[len("@range."):]
                if not isinstance(p.range, dict) or sub not in p.range:
                    raise ParamError(f"{key} の range に {sub} がありません")
                val = p.range[sub]
            new.params[key] = p.model_copy(update={"value": val})
            new.overrides[key] = val
        return new

    # ---------------------------------------------- 値の取り出し
    def param(self, key: str) -> Param:
        if key not in self.params:
            raise ParamError(f"パラメータがありません: {key}")
        return self.params[key]

    def get(self, key: str) -> Any:
        """内部単位の値。tbd で値が null ならエラー、仮の値なら警告。"""
        p = self.param(key)
        if p.status == "tbd":
            if p.value is None:
                raise ParamError(f"{key} は未定（tbd）で値がありません")
            msg = f"{key} は未定（tbd）で、仮の値 {p.value!r} を使っています"
            if msg not in self.runtime_warnings:
                self.runtime_warnings.add(msg)
                warnings.warn(msg, ParamWarning, stacklevel=2)
        name = key.split(".", 1)[1]
        return to_internal(name, copy.deepcopy(p.value), p.unit)

    def raw_value(self, key: str) -> Any:
        return copy.deepcopy(self.param(key).value)

    # ---------------------------------------------- 記録
    def under_investigation(self) -> list[str]:
        return [k for k, p in self.params.items() if p.under_investigation]

    def to_used_dict(self) -> dict[str, Any]:
        """params_used.yaml に書く内容（上書き後の全パラメータと警告）。"""
        out: dict[str, Any] = {"meta": self.raw.get("meta", {})}
        for k, p in self.params.items():
            g, n = k.split(".", 1)
            out.setdefault(g, {})[n] = p.model_dump()
        out["overrides"] = self.overrides
        out["warnings"] = sorted(set(self.load_warnings) | self.runtime_warnings)
        return out

    def write_used(self, path: str | Path) -> None:
        with open(path, "w", encoding="utf-8") as f:
            yaml.safe_dump(self.to_used_dict(), f, allow_unicode=True, sort_keys=False)

    def fingerprint(self) -> str:
        """上書きを含む値の指紋（キャッシュのキー）。"""
        import hashlib
        import json
        vals = {k: p.value for k, p in sorted(self.params.items())}
        return hashlib.sha1(json.dumps(vals, sort_keys=True, default=str).encode()).hexdigest()[:12]


def write_back_calibrated(path: str | Path, values: dict[str, float]) -> None:
    """calibrated の値を params.yaml の書式を崩さずに書き戻す（SPEC 10.2）。"""
    path = Path(path)
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    for name, v in values.items():
        start = next(i for i, l in enumerate(lines) if re.match(rf"\s+{name}:\s*$", l))
        for i in range(start + 1, min(start + 8, len(lines))):
            m = re.match(r"(\s+value:\s*)(\S+)(.*)$", lines[i].rstrip("\n"))
            if m:
                lines[i] = f"{m.group(1)}{v}{m.group(3)}\n"
                break
        else:
            raise ParamError(f"{name} の value 行が見つかりません")
    path.write_text("".join(lines), encoding="utf-8")


# ---------------------------------------------------------------- コマンド
def _fmt(v: Any, width: int = 48) -> str:
    s = str(v)
    return s if len(s) <= width else s[: width - 1] + "…"


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="パラメータの一覧")
    ap.add_argument("--list", action="store_true", help="値・単位・状態・出典の一覧")
    ap.add_argument("--path", default=None)
    a = ap.parse_args(argv)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        P = Params.load(a.path)
    print(f"{'パラメータ':<40} {'値':<50} {'単位':<20} {'状態':<12} 出典")
    for k, p in P.params.items():
        print(f"{k:<40} {_fmt(p.value):<50} {p.unit:<20} {p.status:<12} {_fmt(p.source, 60)}")
    print("\n# 出典が「調査中」のパラメータ（論文の限界の節に使う）")
    for k in P.under_investigation():
        print(f"- {k} = {_fmt(P.params[k].value)}  （{P.params[k].status}）")
    print("\n# 読み込み時の警告")
    for w in P.load_warnings:
        print(f"- {w}")


if __name__ == "__main__":
    main()
