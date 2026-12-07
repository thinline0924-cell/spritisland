"""M10 論文用の図（SPEC 14章）。

すべて matplotlib。日本語フォントを設定し、PNG（300dpi）と PDF で保存する。
色はシナリオの区別にだけ使う（S0 灰、S1 藍、S2 錆朱）。
"""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib import font_manager  # noqa: E402

INK = "#1f1f1f"
MUTED = "#7a7a7a"
RULE = "#c9c9c9"
SCEN_COLOR = {"S0": "#8c8c8c", "S1": "#1f3a5f", "S2": "#b5532f"}
PERSONA_LABEL = {"A": "A 車を運転", "B": "B バス停まで歩ける", "C": "C バス停まで歩けない", "D": "D 家族が送迎"}
COEF_LABEL = {"0.065": "基本 0.065", "0.072": "基本 0.072", "0.0015": "下限 0.0015", "0.0044": "下限 0.0044"}


def setup_style() -> None:
    names = {f.name for f in font_manager.fontManager.ttflist}
    for cand in ("Noto Sans CJK JP", "IPAexGothic", "IPAPGothic", "IPAGothic"):
        if cand in names:
            plt.rcParams["font.family"] = cand
            break
    plt.rcParams.update({
        "font.size": 9, "axes.titlesize": 10, "axes.labelsize": 9,
        "axes.edgecolor": INK, "axes.linewidth": 0.6, "axes.spines.top": False,
        "axes.spines.right": False, "xtick.major.width": 0.6, "ytick.major.width": 0.6,
        "xtick.color": INK, "ytick.color": INK, "axes.labelcolor": INK, "text.color": INK,
        "legend.frameon": False, "figure.dpi": 100, "savefig.bbox": "tight",
        "pdf.fonttype": 42,
    })


def save(fig: plt.Figure, out_dir: Path, name: str) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = [out_dir / f"{name}.png", out_dir / f"{name}.pdf"]
    fig.savefig(paths[0], dpi=300)
    fig.savefig(paths[1])
    plt.close(fig)
    return paths


# ---------------------------------------------------------------- 図1 町の模式図
def fig1_town(settlements: pd.DataFrame, n_valleys: int, out_dir: Path, r_max_m: float) -> list[Path]:
    setup_style()
    fig, ax = plt.subplots(figsize=(5.2, 5.2))
    # 幹線は縦横の軸からずらして放射状に置き、文字（中心部・距離）を幹線の間に置く
    ang = np.pi / 2 - np.pi / n_valleys - 2 * np.pi * np.arange(n_valleys) / n_valleys
    for v in range(n_valleys):
        sub = settlements[settlements["valley"] == v]
        rmax = sub["r_m"].max() if len(sub) else 0.0
        ax.plot([0, rmax / 1000 * np.cos(ang[v])], [0, rmax / 1000 * np.sin(ang[v])], color=INK, lw=0.9, zorder=1)
        lab_r = r_max_m / 1000 * 1.08
        ax.text(lab_r * np.cos(ang[v]), lab_r * np.sin(ang[v]), f"幹線{v + 1}", ha="center", va="center", color=MUTED)
    for rk in (5, 10, 20, r_max_m / 1000):
        ax.add_patch(plt.Circle((0, 0), rk, fill=False, ls=(0, (1, 2)), lw=0.5, color=RULE, zorder=0))
        ax.text(0, rk, f"{rk:g} km", fontsize=7, color=MUTED, ha="center", va="bottom")
    x = settlements["r_m"] / 1000 * np.cos(ang[settlements["valley"]])
    y = settlements["r_m"] / 1000 * np.sin(ang[settlements["valley"]])
    size = settlements.get("n_elderly", pd.Series(40, index=settlements.index))
    ax.scatter(x, y, s=size * 0.55, facecolor="white", edgecolor=INK, lw=0.7, zorder=2)
    ax.scatter([0], [0], s=90, marker="s", color=INK, zorder=3)
    ax.annotate("中心部\n役場・診療所・商店", (0, 0), (9, 0), textcoords="offset points", fontsize=7.5, va="center")
    lim = r_max_m / 1000 * 1.18
    ax.set_xlim(-lim, lim); ax.set_ylim(-lim, lim); ax.set_aspect("equal"); ax.axis("off")
    for n in (50, 100, 150):
        ax.scatter([], [], s=n * 0.55, facecolor="white", edgecolor=INK, lw=0.7, label=f"{n}人")
    ax.legend(title="集落の高齢者数", loc="upper center", bbox_to_anchor=(0.5, 0.02), ncol=3, fontsize=7,
              title_fontsize=7, columnspacing=2.0)
    return save(fig, out_dir, "fig1_town")


# ---------------------------------------------------------------- 図2 キャリブレーション
BIN_LABEL = {"daily": "毎日1回以上", "every_2_3_days": "2〜3日に1回", "weekly": "週1回程度", "rarely": "ほとんどない"}


def fig2_calibration(table: pd.DataFrame, out_dir: Path) -> list[Path]:
    """table: index=区分、列 target, simulated。"""
    setup_style()
    fig, ax = plt.subplots(figsize=(5.0, 2.8))
    x = np.arange(len(table))
    ax.bar(x - 0.19, table["target"] * 100, 0.36, color="white", edgecolor=INK, lw=0.7, label="藤田ら（2004）")
    ax.bar(x + 0.19, table["simulated"] * 100, 0.36, color=SCEN_COLOR["S0"], label="S0 の再現値（seed 1〜5 の平均）")
    for i, (t, s) in enumerate(zip(table["target"], table["simulated"])):
        ax.text(i - 0.19, t * 100 + 1.5, f"{t*100:.1f}", ha="center", fontsize=7)
        ax.text(i + 0.19, s * 100 + 1.5, f"{s*100:.1f}", ha="center", fontsize=7)
    ax.set_xticks(x, [BIN_LABEL[k] for k in table.index])
    ax.set_ylabel("割合（%）"); ax.set_ylim(0, 100)
    ax.legend(loc="upper right", fontsize=7)
    return save(fig, out_dir, "fig2_calibration")


# ---------------------------------------------------------------- 図3 閉じこもりの割合
def _interval(s: pd.Series) -> tuple[float, float, float]:
    return s.mean(), s.quantile(0.025), s.quantile(0.975)


def fig3_closed(summary: pd.DataFrame, out_dir: Path) -> list[Path]:
    """summary: run_summary（行＝シナリオ×seed）。列 closed_all, closed_A..D。"""
    setup_style()
    groups = ["all", "A", "B", "C", "D"]
    labels = ["全体"] + [PERSONA_LABEL[g].replace(" ", "\n", 1) for g in "ABCD"]
    fig, ax = plt.subplots(figsize=(6.0, 3.0))
    for k, sc in enumerate(["S0", "S1", "S2"]):
        sub = summary[summary["scenario"] == sc]
        for i, g in enumerate(groups):
            m, lo, hi = _interval(sub[f"closed_{g}"] * 100)
            xi = i + (k - 1) * 0.22
            ax.plot([xi, xi], [lo, hi], color=SCEN_COLOR[sc], lw=1.2)
            ax.plot(xi, m, "o", color=SCEN_COLOR[sc], ms=4, label=sc if i == 0 else None)
    ax.set_xticks(range(len(groups)), labels, fontsize=8)
    ax.set_ylabel("閉じこもりの人の割合（%）")
    ax.legend(ncol=3, loc="upper left", fontsize=7)
    ax.text(1.0, -0.22, "点は30回の平均、線は2.5〜97.5%点", transform=ax.transAxes, ha="right", fontsize=7, color=MUTED)
    return save(fig, out_dir, "fig3_closed")


# ---------------------------------------------------------------- 図4 抜け出した人数・なった人数
def fig4_transitions(summary: pd.DataFrame, out_dir: Path) -> list[Path]:
    setup_style()
    fig, ax = plt.subplots(figsize=(4.6, 2.8))
    rows = []
    for sc in ("S1", "S2"):
        sub = summary[summary["scenario"] == sc]
        rows.append((sc, _interval(sub["exited_closed"]), _interval(sub["entered_closed"])))
    for i, (sc, ex, en) in enumerate(rows):
        ax.bar(i - 0.18, ex[0], 0.34, color=SCEN_COLOR[sc])
        ax.bar(i + 0.18, en[0], 0.34, color="white", edgecolor=SCEN_COLOR[sc], lw=0.9)
        for xx, v in ((i - 0.18, ex), (i + 0.18, en)):
            ax.plot([xx, xx], [v[1], v[2]], color=INK, lw=0.7)
            ax.text(xx, v[2] + max(1, v[2] * 0.03), f"{v[0]:.0f}", ha="center", fontsize=7)
    ax.set_xticks([0, 1], ["S1 ドア・ツー・ドア", "S2 乗降ポイント"])
    ax.set_ylabel("人数（S0 との比較）")
    ax.bar([], [], color=INK, label="閉じこもりから抜け出した")
    ax.bar([], [], color="white", edgecolor=INK, label="閉じこもりになった")
    ax.legend(fontsize=7, loc="upper right")
    return save(fig, out_dir, "fig4_transitions")


# ---------------------------------------------------------------- 図5 1人あたり医療費抑制額の分布
def fig5_saving_dist(per_agent: pd.DataFrame, out_dir: Path) -> list[Path]:
    """per_agent: 列 scenario, persona, saving_0.065（円/年）。"""
    setup_style()
    fig, axes = plt.subplots(1, 2, figsize=(6.4, 2.8), sharey=True)
    for ax, sc in zip(axes, ("S1", "S2")):
        sub = per_agent[per_agent["scenario"] == sc]
        data = [sub.loc[sub["persona"] == p, "saving_0.065"] / 1000 for p in "ABCD"]
        bp = ax.boxplot(data, widths=0.5, showfliers=False, patch_artist=True,
                        medianprops={"color": INK, "lw": 1.0}, whiskerprops={"lw": 0.6}, capprops={"lw": 0.6})
        for b in bp["boxes"]:
            b.set(facecolor="white", edgecolor=SCEN_COLOR[sc], lw=0.9)
        means = [d.mean() for d in data]
        ax.plot(range(1, 5), means, "D", color=SCEN_COLOR[sc], ms=3.5, label="平均")
        ax.axhline(0, color=RULE, lw=0.6, zorder=0)
        ax.set_xticks(range(1, 5), list("ABCD"))
        ax.set_title(f"{sc}－S0", loc="left")
    axes[0].set_ylabel("1人あたり年間医療費抑制額（千円）")
    axes[1].legend(fontsize=7, loc="upper right")
    fig.text(0.99, -0.02, "係数 0.065円/歩/日。箱は四分位、ひげは1.5IQR。A 車 B 歩ける C 歩けない D 家族送迎",
             ha="right", fontsize=7, color=MUTED)
    return save(fig, out_dir, "fig5_saving_dist")


# ---------------------------------------------------------------- 図6 町全体の医療費抑制額
def fig6_town_saving(summary: pd.DataFrame, out_dir: Path) -> list[Path]:
    setup_style()
    coefs = ["0.065", "0.072", "0.0015", "0.0044"]
    fig, axes = plt.subplots(1, 2, figsize=(6.4, 2.8), gridspec_kw={"width_ratios": [1, 1]})
    for ax, cs in zip(axes, (coefs[:2], coefs[2:])):
        for k, sc in enumerate(("S1", "S2")):
            sub = summary[summary["scenario"] == sc]
            for i, c in enumerate(cs):
                m, lo, hi = _interval(sub[f"town_saving_{c}"] / 1e4)
                xi = i + (k - 0.5) * 0.36
                ax.bar(xi, m, 0.34, color=SCEN_COLOR[sc], label=sc if i == 0 else None)
                ax.plot([xi, xi], [lo, hi], color=INK, lw=0.7)
        ax.axhline(0, color=INK, lw=0.6)
        ax.set_xticks(range(len(cs)), [COEF_LABEL[c] for c in cs])
    axes[0].set_ylabel("町全体の年間医療費抑制額（万円）")
    axes[0].set_title("基本の係数", loc="left"); axes[1].set_title("下限の係数", loc="left")
    axes[1].legend(fontsize=7)
    return save(fig, out_dir, "fig6_town_saving")


# ---------------------------------------------------------------- 図7 台数と成立率・閉じこもり
def fig7_fleet(fleet: pd.DataFrame, out_dir: Path) -> list[Path]:
    """fleet: 列 n_vehicles, scenario, served_rate, closed_all（seed ごと）。"""
    setup_style()
    fig, axes = plt.subplots(1, 2, figsize=(6.4, 2.6))
    for sc in ("S1", "S2"):
        sub = fleet[fleet["scenario"] == sc]
        if sub.empty:
            continue
        g = sub.groupby("n_vehicles")
        for ax, col, f in ((axes[0], "served_rate", 100), (axes[1], "closed_all", 100)):
            m = g[col].mean() * f
            lo, hi = g[col].quantile(0.025) * f, g[col].quantile(0.975) * f
            ax.fill_between(m.index, lo, hi, color=SCEN_COLOR[sc], alpha=0.15, lw=0)
            ax.plot(m.index, m, "o-", color=SCEN_COLOR[sc], ms=3.5, lw=1.0, label=sc)
    if "closed_S0" in fleet:
        axes[1].axhline(fleet["closed_S0"].mean() * 100, color=SCEN_COLOR["S0"], ls="--", lw=0.8, label="S0")
    axes[0].set_ylabel("予約の成立率（%）"); axes[1].set_ylabel("閉じこもりの人の割合（%）")
    for ax in axes:
        ax.set_xlabel("DRT の台数")
    axes[1].legend(fontsize=7)
    return save(fig, out_dir, "fig7_fleet")


# ---------------------------------------------------------------- 図8 トルネード図
def fig8_tornado(sens: pd.DataFrame, base: dict[str, float], out_dir: Path) -> list[Path]:
    """sens: 列 label, level（low/high）, value_label, d_closed_pt, town_saving_0.065。"""
    setup_style()
    metrics = [("d_closed_pt", "閉じこもりの割合の変化（ポイント）", 1.0),
               ("town_saving_0.065", "町全体の年間医療費抑制額（万円）", 1e-4)]
    fig, axes = plt.subplots(1, 2, figsize=(7.6, 0.32 * sens["label"].nunique() + 1.2), sharey=True)
    for ax, (col, title, f) in zip(axes, metrics):
        b = base[col] * f
        spans = []
        for lab, g in sens.groupby("label", sort=False):
            vals = (g.set_index("level")[col] * f).to_dict()
            spans.append((lab, vals, max(abs(v - b) for v in vals.values())))
        spans.sort(key=lambda t: t[2])
        for y, (lab, vals, _) in enumerate(spans):
            for lvl, v in vals.items():
                color = SCEN_COLOR["S1"] if lvl == "low" else SCEN_COLOR["S2"]
                ax.barh(y, v - b, left=b, height=0.6, color=color, alpha=0.85)
        ax.axvline(b, color=INK, lw=0.8)
        ax.set_yticks(range(len(spans)), [s[0] for s in spans], fontsize=7.5)
        ax.set_title(title, loc="left", fontsize=8.5)
    from matplotlib.patches import Patch
    axes[1].legend(handles=[Patch(color=SCEN_COLOR["S1"], alpha=0.85, label="範囲の下限"),
                            Patch(color=SCEN_COLOR["S2"], alpha=0.85, label="範囲の上限")],
                   fontsize=7, loc="lower right", frameon=False)
    fig.text(0.99, -0.01, "S1－S0。縦線は基本値（seed 1〜10 の平均）", ha="right", fontsize=7, color=MUTED)
    return save(fig, out_dir, "fig8_tornado")
