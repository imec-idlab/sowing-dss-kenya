"""Outcome of every season, 1991-2023, for farmer practice, the daily threshold and the hybrid trigger: categories for the
article figure and table. Uses crop_failures_seasons.csv (DSS approaches) and recomputes farmer practice."""
import numpy as np, pandas as pd
from datetime import date
import search_all as S, common as ev
import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt

D = pd.read_csv(f"{ev.RESULTS}/crop_failures_seasons.csv")
land = ev.load_landscape()
E = np.full(S.NDAY, np.nan)
for d, r in land.iterrows():
    i = S.day(d.date())
    if 0 <= i < S.NDAY: E[i] = r["emerge"]
csum = np.concatenate([[0], np.cumsum(S.OBS)])
rain = lambda i, a, b: csum[min(i + b, S.NDAY)] - csum[min(i + a, S.NDAY)]
rows = []
for s, y, i0, i1, best in S.SEAS:
    j0 = S.day(date(y, 2, 1) if s == "LR" else date(y, 8, 15))
    sow, a, c, forced = S.play("C", [S.Dd(1, 20)], -1, j0, i1)
    for r in range(S.R):
        rows.append({"approach": "Farmer practice", "r": r, "season": s, "year": y, "sow": sow, "doy_in_window": sow - i0, "forced": forced,
                     "yield": S.Y[sow], "emerge_days": E[sow], "false_start": S.FS[sow], "rain_0_30": rain(sow, 0, 30),
                     "rain_30_90": rain(sow, 30, 90), "season_best": best, "early": sow < i0})
F = pd.DataFrame(rows)
F["failed"] = F["yield"] < 1
D = D[D.approach.str.startswith(("Daily", "Hybrid"))].copy(); D["early"] = False
A = pd.concat([F, D], ignore_index=True)
ref30 = A[~A.failed].rain_0_30.median(); ref90 = A[~A.failed].rain_30_90.median()

def cat(x):
    if not x.failed:
        return "Harvest, dry spell after sowing" if x.false_start else "Harvest, no dry spell"
    if x.forced: return "Failed: sown late, end of window"
    if x.false_start or x.emerge_days > 21 or x.rain_0_30 < 0.5 * ref30: return "Failed: dry spell after sowing"
    return "Failed: mid-season drought"
A["outcome"] = A.apply(cat, axis=1)
name = {"Farmer practice": "Farmer practice", "Daily threshold (18 mm x 2 d or 10 mm x 3 d)": "Daily threshold",
        "Hybrid trigger (published envelopes)": "Hybrid, published envelopes", "Hybrid trigger (recalibrated envelopes)": "Hybrid, recalibrated envelopes"}
A["approach"] = A.approach.map(name)
order = list(name.values())
cats = ["Harvest, no dry spell", "Harvest, dry spell after sowing", "Failed: dry spell after sowing", "Failed: mid-season drought", "Failed: sown late, end of window"]
T = (A.groupby("approach").outcome.value_counts(normalize=True).unstack(fill_value=0)[cats].loc[order] * 100)
T.to_csv(f"{ev.RESULTS}/article_outcomes.csv")
pd.set_option("display.width", 250)
print(T.round(1).to_string())
summ = A.groupby("approach").agg(false_start=("false_start", "mean"), failed=("failed", "mean"), yld=("yield", "mean"),
                                 loss=("season_best", "mean"), early=("early", "mean"), forced=("forced", "mean")).loc[order]
summ["loss"] = A.groupby("approach").apply(lambda g: (g.season_best - g["yield"]).mean()).loc[order]
summ["failed_per_33y"] = summ.failed * 66
summ[["false_start", "failed", "early", "forced"]] *= 100
print(summ.round(2).to_string())
print("failed crops: mean emergence days / rain first 30 d / days into window")
print(A[A.failed].groupby("approach")[["emerge_days", "rain_0_30", "doy_in_window"]].mean().round(1).to_string())
print("farmer: sowings before window", F.early.mean() * 100, "false starts among early sowings", F[F.early].false_start.mean() * 100,
      "among in-window", F[~F.early].false_start.mean() * 100)

# figure
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.edgecolor": "#52514e", "axes.linewidth": 0.6, "xtick.color": "#52514e", "ytick.color": "#52514e"})
col = ["#4a7c59", "#a9cba4", "#c8553d", "#e0a458", "#7d4e57"]
fig, ax = plt.subplots(figsize=(7.0, 2.9))
y = np.arange(len(order))[::-1]
left = np.zeros(len(order))
for k, c in enumerate(cats):
    v = T[c].values
    ax.barh(y, v, left=left, color=col[k], edgecolor="white", linewidth=0.6, height=0.62, label=c)
    for yi, l, vi in zip(y, left, v):
        if vi >= 4: ax.text(l + vi / 2, yi, f"{vi:.0f}", ha="center", va="center", color="white" if k in (0, 2, 4) else "#222", fontsize=8)
    left += v
ax.set_yticks(y); ax.set_yticklabels(order)
ax.set_xlim(0, 100); ax.set_xlabel("Share of seasons, 1991–2023 (%)")
ax.legend(ncol=2, frameon=False, fontsize=7.5, loc="upper center", bbox_to_anchor=(0.42, -0.24))
fig.tight_layout()
for ext in ("png", "pdf"):
    fig.savefig(f"{ev.RESULTS}/fig_crop_outcomes.{ext}", dpi=300, bbox_inches="tight", facecolor="white")
