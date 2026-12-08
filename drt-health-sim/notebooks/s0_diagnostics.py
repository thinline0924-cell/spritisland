"""S0 の診断（結果の確認用。論文の数字には使わない）。

基本値ではバスで中心部へ行ける人がほぼいないため、キャリブレーション（V4）が合わない。
どの仮定を変えると S0 が統計に合うかを、仮定の組み合わせごとに調べる。
上書きはすべて params.yaml の range の中の値に限る。

実行：uv run python notebooks/s0_diagnostics.py
"""
from __future__ import annotations

import itertools
import warnings
from pathlib import Path

import pandas as pd

from drtsim.calibrate import calibrate, prepare
from drtsim.params import Params
from drtsim.simulate import build_world, run


def bus_share(P: Params) -> float:
    """公共交通の対象者の中心部への希望のうち、バスで成立した割合（seed 1、全員が毎日希望した場合ではなく実際の希望）。"""
    r = run(P, "S0", 1, world=build_world(P, 1))
    o = r.outings
    pub = o[o["want"] & (o["dest"] == "center") & ~o["mode"].isin(["car", "family"])]
    return float((pub["mode"] == "bus").mean())


def main() -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        P0 = Params.load()
    rows = []
    grid = {"fixed_route.bus_trips_per_day": [4, 6], "fixed_route.max_wait_min": [60, 120],
            "demand.p_center": [0.6, 0.3]}
    for vals in itertools.product(*grid.values()):
        ov = dict(zip(grid, vals))
        P = P0.with_overrides(ov)
        res = calibrate(P, prepare(P))
        rows.append({**{k.split(".")[1]: v for k, v in ov.items()}, "bus_share_seed1": bus_share(P),
                     "theta_mean": res.mean, "theta_conc": res.conc, "max_diff_pt": res.max_diff_pt,
                     **{f"sim_{b}": res.table.loc[b, "simulated"] for b in res.table.index},
                     "daily_out_rate": res.daily_out_rate})
        print(rows[-1])
    df = pd.DataFrame(rows)
    out = Path(__file__).resolve().parents[1] / "outputs" / "diagnostics"
    out.mkdir(parents=True, exist_ok=True)
    df.to_csv(out / "s0_calibration_grid.csv", index=False)
    print(df.round(3).to_string(index=False))


if __name__ == "__main__":
    main()
