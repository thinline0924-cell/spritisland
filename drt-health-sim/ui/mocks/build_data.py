"""基本実験の出力から UI モック用のデータ（JSON）を作り、テンプレートに流し込む。
使い方: uv run python build_data.py <base 出力フォルダ>
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

out = Path(sys.argv[1])
ROOT = Path(__file__).parent
REPO = Path("/home/user/spritisland/drt-health-sim")
S = pd.read_csv(out / "run_summary.csv")
COEFS = ["0.065", "0.072", "0.0015", "0.0044"]


def q(s):
    s = s.dropna()
    return [float(s.mean()), float(s.quantile(0.025)), float(s.quantile(0.975))] if len(s) else [0, 0, 0]


sc = {}
for name, g in S.groupby("scenario"):
    d = {k: q(g[c]) for k, c in [("closed", "closed_all"), ("weekly", "weekly_out_mean"), ("steps", "steps_mean"),
                                 ("served", "served_rate"), ("wait", "mean_wait"), ("ride", "mean_ride")]}
    for p in "ABCD":
        d["closed_" + p] = q(g["closed_" + p])
    if name != "S0":
        d["served"] = q(g["drt_served_rate"])
        d["d_steps"] = q(g["d_steps_mean"])
        d["exited"] = q(g["exited_closed"])
        d["entered"] = q(g["entered_closed"])
        d["save_pp"] = {c: q(g[f"saving_per_person_{c}"]) for c in COEFS}
        d["town"] = {c: q(g[f"town_saving_{c}"]) for c in COEFS}
        d["save_persona"] = {p: q(g[f"saving_per_person_0.065_{p}"]) for p in "ABCD"}
    sc[name] = d
seedTown = {n: {c: S[S.scenario == n][f"town_saving_{c}"].tolist() for c in COEFS} for n in ("S1", "S2")}

g = S.groupby("scenario")
def fmt(col, f):
    return {n: (f(g.get_group(n)[col].mean()) if col in S and g.get_group(n)[col].notna().any() else "—") for n in ("S0", "S1", "S2")}
transport = [
    {"label": "中心部への公共交通の希望（件/28日）", **fmt("public_requests", lambda v: f"{v:,.0f}")},
    {"label": "そのうち成立した割合", **fmt("served_rate", lambda v: f"{v*100:.1f}%")},
    {"label": "DRT 予約の成立率", **fmt("drt_served_rate", lambda v: f"{v*100:.1f}%")},
    {"label": "平均待ち時間（分）", **fmt("mean_wait", lambda v: f"{v:.1f}")},
    {"label": "平均乗車時間（分）", **fmt("mean_ride", lambda v: f"{v:.1f}")},
    {"label": "総走行距離（km/28日）", **fmt("total_km", lambda v: f"{v:,.0f}")},
    {"label": "座席の埋まり具合", **fmt("seat_occupancy", lambda v: f"{v*100:.1f}%")},
    {"label": "空車で走った距離の割合", **fmt("empty_share", lambda v: f"{v*100:.1f}%")},
]
for r in transport:
    if r["S0"] == "—" and r["label"].startswith(("総走行", "座席", "空車", "DRT")):
        r["S0"] = "固定路線（対象外）"

veh = dict(l.split("=") for l in (out / "vehicles.txt").read_text().split())
fleet = []
if (out / "fleet_sweep.csv").exists():
    F = pd.read_csv(out / "fleet_sweep.csv")
    for (s, n), h in F.groupby(["scenario", "n_vehicles"]):
        fleet.append({"scenario": s, "n": int(n), "served": float(h.served_rate.mean()), "closed": float(h.closed_all.mean()),
                      "base": int(n) == int(veh["n_vehicles"])})
    fleet_seeds = f"{F.master_seed.min()}〜{F.master_seed.max()}"
else:
    fleet_seeds = "—"

P = yaml.safe_load((out / "params_used.yaml").read_text())
def par(sec, key, label, fmtv=lambda v, u: f"{v} {u or ''}".strip()):
    e = P[sec][key]
    return {"label": label, "value": fmtv(e["value"], e.get("unit")), "source": e["source"],
            "status": {"adopted": "採用", "tbd": "未定", "calibrated": "推定", "assumed": "仮定", "provisional": "暫定"}.get(e["status"], e["status"])}
params = []
for sec, key, label in [("health", "steps_out", "外出した日の歩数"), ("health", "steps_nonout", "外出しない日の歩数"),
                        ("health", "med_coef_base", "医療費の係数（基本）"), ("health", "med_coef_lower", "医療費の係数（下限）"),
                        ("population", "theta_mean", "外出したい気持ちの平均 μ"), ("population", "theta_conc", "同じく集中度 κ"),
                        ("fixed_route", "bus_trips_per_day", "バスの便数（1日）"), ("drt", "vehicle_capacity", "DRT の定員")]:
    try:
        params.append(par(sec, key, label, lambda v, u: (", ".join(map(str, v)) if isinstance(v, list) else (f"{v:.3f}" if isinstance(v, float) else str(v))) + (f" {u}" if u else "")))
    except KeyError:
        print("見つからない:", sec, key)

# 地図（master_seed 1）
if (out / "settlements_seed1.csv").exists():
    st = pd.read_csv(out / "settlements_seed1.csv")
else:
    from drtsim.params import Params
    from drtsim.simulate import build_world, settlement_counts
    import warnings; warnings.simplefilter("ignore")
    w = build_world(Params.load(), 1)
    st = pd.DataFrame({"settlement_id": np.arange(w.region.n_settlements), "valley": w.region.valley,
                       "r_m": w.region.r, "n_elderly": settlement_counts(w)})
agents = pd.read_parquet(out / "runs" / "agents_seed1.parquet")[["agent_id", "settlement_id"]]
v_of = st.set_index("settlement_id")["valley"]
per = {}
for n in ("S0", "S1", "S2"):
    o = pd.read_parquet(out / "runs" / f"outings_{n}_seed1.parquet")
    days = o.groupby("agent_id")["success"].sum()
    a = agents.assign(days=agents.agent_id.map(days).fillna(0))
    a["closed"] = a.days < 4
    a["out"] = a.days / 4
    pub = o[o["want"] & (o["dest"] == "center") & ~o["mode"].isin(["car", "family"])].merge(agents, on="agent_id")
    pub["ok"] = pub["mode"].isin(["bus", "drt"])
    per[n] = (a, pub)
print("外出の判定に使った mode の値:", sorted(pd.read_parquet(out / "runs" / "outings_S1_seed1.parquet")["mode"].unique()))

def stats(sel_set, sel_pub):
    r = {}
    for n in ("S0", "S1", "S2"):
        a, pub = per[n]
        aa, pp = a[sel_set(a)], pub[sel_pub(pub)]
        r[n] = {"closed": float(aa.closed.mean()), "out": float(aa.out.mean()), "served": float(pp.ok.mean()) if len(pp) else 0.0}
    return r

sets = []
for _, s in st.iterrows():
    sid = s.settlement_id
    sets.append({"v": int(s.valley), "r": s.r_m / 1000, "n": int(s.n_elderly),
                 **stats(lambda a: a.settlement_id == sid, lambda p: p.settlement_id == sid)})
valleys = []
for v, h in st.groupby("valley"):
    ids = set(h.settlement_id)
    valleys.append({"n_settlements": len(h), "n": int(h.n_elderly.sum()), "rmax": h.r_m.max() / 1000,
                    **stats(lambda a: a.settlement_id.isin(ids), lambda p: p.settlement_id.isin(ids))})
total = {"n_settlements": len(st), "n": int(st.n_elderly.sum()), "rmax": st.r_m.max() / 1000, **stats(lambda a: a.agent_id >= 0, lambda p: p.agent_id >= 0)}

seeds = S.master_seed
DATA = {
    "meta": {"seeds": f"{seeds.min()}〜{seeds.max()}", "n_seeds": int(seeds.nunique()), "n_vehicles": int(veh["n_vehicles"]),
             "R": f"{float(veh['R']):,.0f}", "n_agents": float(S[S.scenario == 'S0'][[f'n_{p}' for p in 'ABCD']].sum(axis=1).mean()),
             "n_settlements": int(P["region"]["n_settlements"]["value"]), "run_dir": "outputs/" + out.name,
             "commit": (out / "git_commit.txt").read_text().strip()[:10], "fleetSeeds": fleet_seeds},
    "sc": sc, "seedTown": seedTown, "transport": transport, "fleet": fleet, "params": params,
    "personaN": {p: float(S[S.scenario == 'S0'][f"n_{p}"].mean()) for p in "ABCD"},
    "fleetNote": f"DRT の台数は 1日の予約件数の見込み R を1台が1日にこなす件数で割って決めた（{veh['n_vehicles']} 台）。台数を変えた結果は計器盤型の表にある。",
    "map": {"n_valleys": int(st.valley.max() + 1), "r_max_km": float(P["region"]["r_max_km"]["value"]),
            "settlements": sets, "valleys": valleys, "total": total},
}
js = json.dumps(DATA, ensure_ascii=False, default=float)
dst = ROOT / "project"
dst.mkdir(exist_ok=True)
for f in (ROOT / "tpl").glob("*.dc.html"):
    (dst / f.name).write_text(f.read_text().replace("__DATA__", js))
(ROOT / "data.json").write_text(json.dumps(DATA, ensure_ascii=False, indent=1, default=float))
print("書き出し", dst, len(js), "文字")
