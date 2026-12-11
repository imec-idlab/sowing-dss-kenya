"""Do crops fail when the sowing is off, how many, and why? Daily threshold vs hybrid trigger, 1991-2023.
Sowings come from the DSS flow on GEFS-style forecasts (search_all.play, 66 seasons x 10 realisations); outcomes from the
APSIM landscape (one maize run per sowing day, AgERA5 + IMERG rain). A crop FAILS if grain yield < 1 t/ha (the DSS
definition of an unsuccessful harvest); establishment is POOR if emergence takes longer than 21 days."""
import numpy as np, pandas as pd
import search_all as S
import common as ev

land = ev.load_landscape()
E = np.full(S.NDAY, np.nan); H = np.zeros(S.NDAY, bool)
for d, r in land.iterrows():
    i = S.day(d.date())
    if 0 <= i < S.NDAY:
        E[i] = r["emerge"]; H[i] = bool(r["harv"])
OBS = S.OBS
csum = np.concatenate([[0], np.cumsum(OBS)])
rain = lambda i, a, b: csum[min(i + b, S.NDAY)] - csum[min(i + a, S.NDAY)]          # rain on days i+a .. i+b-1

APPROACHES = {
    "Daily threshold (18 mm x 2 d or 10 mm x 3 d)": ("P", [S.Dd(2, 18), S.Dd(3, 10), S.Dd(5, 5)]),
    "Hybrid trigger (recalibrated envelopes)": ("H", {"p": [S.W(2, 30, 50), S.W(3, 25, 45)], "f": [S.W(4, 35, 55), S.W(5, 45, 55)]}),
    "Hybrid trigger (published envelopes)": ("H", {"p": [S.W(2, 32, 34), S.W(3, 30, 45)], "f": [S.W(4, 40, 52), S.W(5, 25, 35)]}),
    "Sow on the first 20 mm day (no forecast, no check)": ("C", [S.Dd(1, 20)]),
}
rows = []
for name, (kind, spec) in APPROACHES.items():
    for r in range(S.R):
        for s, y, i0, i1, best in S.SEAS:
            if kind == "C":                      # farmer-style rule on observed rain only: perfect "forecast" = what fell
                sow, a, c, forced = S.play(kind, spec, -1, i0, i1)
            else:
                sow, a, c, forced = S.play(kind, spec, r, i0, i1)
            rows.append({"approach": name, "r": r, "season": s, "year": y, "sow": sow, "doy_in_window": sow - i0,
                         "forced": forced, "yield": S.Y[sow], "emerge_days": E[sow], "harvested": H[sow],
                         "false_start": S.FS[sow], "rain_0_30": rain(sow, 0, 30), "rain_30_90": rain(sow, 30, 90),
                         "season_best": best})
D = pd.DataFrame(rows)
D["failed"] = D["yield"] < 1.0
D["poor_emergence"] = D["emerge_days"] > 21
# reference: what a good crop gets (median over all sowing days in the windows that yielded >= 1 t/ha)
G = D[~D.failed]
ref30, ref90 = G.rain_0_30.median(), G.rain_30_90.median()
D["dry_establishment"] = D.rain_0_30 < 0.5 * ref30
D["dry_midseason"] = D.rain_30_90 < 0.5 * ref90


def cause(x):
    if not x.failed:
        return "-"
    if x.forced:
        return "late sowing at window end (no confirmed alert)"
    if x.false_start or x.poor_emergence or x.dry_establishment:
        return "false start: dry spell after sowing"
    if x.dry_midseason:
        return "mid-season drought"
    return "other (low rain over the season)"


D["cause"] = D.apply(cause, axis=1)
D.to_csv(f"{ev.RESULTS}/crop_failures_seasons.csv", index=False)
pd.set_option("display.width", 250); pd.set_option("display.max_colwidth", 60)
summ = D.groupby("approach").agg(seasons=("yield", "size"), sown_by_alert_pct=("forced", lambda x: 100 * (1 - x.mean())),
                                 false_start_pct=("false_start", lambda x: 100 * x.mean()),
                                 poor_emergence_pct=("poor_emergence", lambda x: 100 * x.mean()),
                                 failed_pct=("failed", lambda x: 100 * x.mean()), no_harvest_pct=("harvested", lambda x: 100 * (1 - x.mean())),
                                 mean_yield=("yield", "mean"), mean_loss_vs_best=("season_best", "mean"))
summ["mean_loss_vs_best"] = D.groupby("approach").apply(lambda g: (g.season_best - g["yield"]).mean())
# failures per 66 seasons (mean over realisations) and their causes
fpr = D[D.failed].groupby(["approach", "cause"]).size().unstack(fill_value=0) / S.R
print("reference good crop: rain in first 30 days %.0f mm, days 30-90 %.0f mm" % (ref30, ref90))
print("\n== outcome per approach, 66 seasons x 10 forecast realisations (%)")
print(summ.round(2).to_string())
print("\n== failed crops (< 1 t/ha) per 66 seasons, by cause (mean over realisations)")
print(fpr.round(1).to_string())
print("\n== failed vs successful crops: means")
print(D.groupby(["approach", "failed"])[["emerge_days", "rain_0_30", "rain_30_90", "doy_in_window", "yield"]].mean().round(1).to_string())
# false start -> what happens to the crop
fs = D[D.false_start]
print("\n== sowings followed by a dry spell (false start): share that fail, emergence days, yield")
print(fs.groupby("approach").agg(n=("yield", "size"), failed_pct=("failed", lambda x: 100 * x.mean()),
                                 emerge_days=("emerge_days", "mean"), yield_=("yield", "mean")).round(2).to_string())
# all sowing days in the landscape: false start vs not
allc = []
for s, y, i0, i1, best in S.SEAS:
    for i in range(i0, i1 + 1):
        allc.append((S.FS[i], S.Y[i] < 1, E[i] > 21, S.Y[i]))
A = pd.DataFrame(allc, columns=["fs", "fail", "slow", "y"])
print("\n== every sowing day 1991-2023 in the windows: false start or not")
print(A.groupby("fs").agg(days=("y", "size"), failed_pct=("fail", lambda x: 100 * x.mean()), slow_emergence_pct=("slow", lambda x: 100 * x.mean()), yield_=("y", "mean")).round(2).to_string())
# years with failures (realisation-independent view: share of realisations)
yrs = D[D.failed].groupby(["approach", "season", "year"]).size().div(S.R).rename("share_of_realisations")
print("\n== seasons with failures (share of the 10 forecast realisations)")
print(yrs.reset_index().pivot_table(index=["season", "year"], columns="approach", values="share_of_realisations", fill_value=0).round(1).to_string())
