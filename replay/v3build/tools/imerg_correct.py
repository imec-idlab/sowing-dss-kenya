"""
*******************************************************************
imerg_correct.py: a DRIZZLE CORRECTION of the AgERA5 rain of Sidindi that is FITTED to an independent, gauge-adjusted reference, NASA GPM IMERG Final Run daily (V07, 0.1 degree, from June 2000),
instead of a constant offset. It follows the two-step approach of the drizzle-bias literature (Sangiorgio et al. 2025, EGU25-9859), which corrects the frequency of wet and dry days first and the amounts of the
wet days second:
  STEP 1, frequency: for every calendar month, the threshold t(m) is the AgERA5 rain value above which the share of days equals the share of days with WET mm or more in IMERG; days below t(m) become dry.
  STEP 2, amounts: the amounts of the days that remain wet are mapped onto the distribution of the IMERG wet-day amounts by quantile mapping (above the 99.5th percentile by the ratio of the last quantiles).
HONEST TEST: the correction is first fitted on the years up to --fit-until (default 2012-12-31) and judged on the years AFTER it, which it has not seen; only then is it fitted again on the whole overlap
and saved. It prints the annual rain, the share of wet days, the amounts, the longest dry spell of the year and the monthly totals for IMERG, raw AgERA5 and corrected AgERA5.
Run (from the folder that holds inputs/):
    python3 imerg_correct.py                       reads inputs/imerg_sidindi.csv (the CSV that Giovanni gives) and inputs/siaya_weather_agera5.csv
    options: --imerg FILE   --fit-until 2012-12-31   --wet 1.0
It writes inputs/rain_correction_imerg.json (used by:  python3 build_weather.py --rain-correction inputs/rain_correction_imerg.json) and evaluation/imerg_correction_report.txt.
CAUTIONS: IMERG is a satellite estimate, not truth (the constellation changed in 2014: the test on later years checks that); IMERG days are UTC days and AgERA5 days are Kenyan local days (a 3 h shift), so the
comparison is made on frequencies, amounts and monthly totals and not day by day; the correction assumes that the AgERA5 error before 2000 has the same pattern.
*******************************************************************
"""
import json, os, sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # v2build/
INPUTS, EVAL = os.path.join(HERE, "inputs"), os.path.join(HERE, "reports")
P = np.linspace(0.005, 0.995, 100)                 # the probabilities of the quantile map


def stop(message):
    print("\nSTOP: %s" % message)
    raise SystemExit(1)


def read_imerg(path):
    """The daily IMERG series from a Giovanni time-series CSV (header lines are skipped; the first line whose first field is 'time' or 'date' starts the table) or from a two-column csv."""
    if not os.path.exists(path):
        stop("%s is not there: download the IMERG time series from Giovanni first" % path)
    lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
    start = next((k for k, l in enumerate(lines) if "," in l and l.split(",")[0].strip().lower() in ("time", "date")), None)
    if start is None:
        stop("%s: no line that starts with 'time,' or 'date,' was found; paste me its first 12 lines" % path)
    rows = []
    for l in lines[start + 1:]:
        parts = [p.strip() for p in l.split(",")]
        if len(parts) < 2 or not parts[0]:
            continue
        try:
            rows.append((pd.Timestamp(parts[0][:10]), float(parts[1])))
        except ValueError:
            continue
    s = pd.Series({d: v for d, v in rows}).sort_index()
    s = s[(s > -1e3) & (s < 1e3)]                                        # fill values (-9999) are not data
    s[s < 0] = 0.0
    if len(s) < 1000:
        stop("only %d daily values were read from %s" % (len(s), path))
    return s


def read_agera(path):
    if not os.path.exists(path):
        stop("%s is not there" % path)
    d = pd.read_csv(path)
    d["date"] = pd.to_datetime(d["date"], format="%m/%d/%Y")
    return d.set_index("date")["rain"]


def fit(a, i, wet):
    """Parameters of the two-step correction from AgERA5 rain a and IMERG rain i over the same days."""
    both = pd.concat([a, i], axis=1, keys=["a", "i"]).dropna()
    thr, kept = [], []
    for m in range(1, 13):
        sub = both[both.index.month == m]
        f = float((sub["i"] >= wet).mean())
        t = float("inf") if f <= 0 else (0.0 if f >= 1 else float(np.quantile(sub["a"], 1.0 - f)))
        thr.append(t)
        kept.append(sub["a"][(sub["a"] >= t) & (sub["a"] > 0)])
    aw = pd.concat(kept)
    iw = both["i"][both["i"] >= wet]
    if len(aw) < 200 or len(iw) < 200:
        stop("too few wet days to fit (%d AgERA5, %d IMERG)" % (len(aw), len(iw)))
    return {"wet": wet, "threshold_by_month": thr, "p": P.tolist(), "q_agera": np.quantile(aw, P).tolist(), "q_imerg": np.quantile(iw, P).tolist()}


def apply(rain, params):
    """The corrected rain series (a pandas Series with a date index)."""
    thr = np.array(params["threshold_by_month"], dtype=float)[rain.index.month - 1]
    qa, qi = np.array(params["q_agera"]), np.array(params["q_imerg"])
    x = rain.values.astype(float)
    wet = (x >= thr) & (x > 0)
    mapped = np.interp(x, qa, qi)
    mapped = np.where(x > qa[-1], x * qi[-1] / qa[-1], mapped)         # beyond the last quantile: the ratio of the last quantiles
    mapped = np.where(x < qa[0], x * qi[0] / qa[0], mapped)
    return pd.Series(np.where(wet, np.maximum(mapped, 0.0), 0.0), index=rain.index)


def longest_dry(s, wet):
    out = []
    for _, y in s.groupby(s.index.year):
        run = best = 0
        for v in (y.values < wet):
            run = run + 1 if v else 0
            best = max(best, run)
        out.append(best)
    return float(np.mean(out))


def table(series, reference, wet, title):
    lines = [title, "%-22s %9s %10s %12s %10s %12s %9s %12s" % ("", "mm/year", "days>=1mm", "mean wet day", "95th pct", "dry spell/yr", "daily r", "monthly err")]
    ref_month = reference.groupby([reference.index.year, reference.index.month]).sum()
    for name, s in series.items():
        s = s.reindex(reference.index)
        wetd = s[s >= wet]
        m = s.groupby([s.index.year, s.index.month]).sum()
        err = float(((m - ref_month).abs() / ref_month.clip(lower=1.0)).mean() * 100)
        lines.append("%-22s %9.0f %9.0f %% %12.1f %10.1f %12.1f %9.2f %11.0f %%" % (name, s.sum() / (len(s) / 365.25), 100 * (s >= wet).mean(), wetd.mean(), wetd.quantile(0.95), longest_dry(s, wet),
                                                                                  s.corr(reference), err))
    return lines


def main():
    argv = sys.argv[1:]
    get = lambda flag, default: argv[argv.index(flag) + 1] if flag in argv else default
    imerg = read_imerg(os.path.expanduser(get("--imerg", os.path.join(INPUTS, "imerg_sidindi.csv"))))
    agera = read_agera(os.path.join(INPUTS, "siaya_weather_agera5.csv"))
    wet, cut = float(get("--wet", 1.0)), pd.Timestamp(get("--fit-until", "2012-12-31"))
    days = agera.index.intersection(imerg.index)
    if len(days) < 2000:
        stop("only %d days in common between IMERG and AgERA5" % len(days))
    a, i = agera.loc[days], imerg.loc[days]
    train, test = days[days <= cut], days[days > cut]
    if len(train) < 1500 or len(test) < 1500:
        stop("the fit window has %d days and the test window %d: both need about 4 years or more (use --fit-until)" % (len(train), len(test)))
    lines = ["IMERG against AgERA5 at Sidindi: %d common days, %s to %s; fitted on %d days up to %s, tested on %d days after it; a wet day is %.1f mm or more" % (
        len(days), days.min().date(), days.max().date(), len(train), cut.date(), len(test), wet), ""]
    params = fit(a.loc[train], i.loc[train], wet)
    corrected_test = apply(a.loc[test], params)
    lines += table({"IMERG (reference)": i.loc[test], "AgERA5 raw": a.loc[test], "AgERA5 corrected": corrected_test}, i.loc[test], wet,
                   "TEST WINDOW (years the correction has NOT seen): %s to %s" % (test.min().date(), test.max().date()))
    full = fit(a, i, wet)
    lines += [""] + table({"IMERG (reference)": i, "AgERA5 raw": a, "AgERA5 corrected": apply(a, full)}, i, wet, "WHOLE OVERLAP, refitted on all of it (what is saved)")
    corr_all = apply(agera, full)
    lines += ["", "APPLIED TO THE WHOLE AgERA5 RECORD %s to %s: %.0f -> %.0f mm a year (mean of the complete years), days with %.1f mm or more %.0f %% -> %.0f %%" % (
        agera.index.min().date(), agera.index.max().date(), agera[:"2025"].groupby(agera[:"2025"].index.year).sum().mean(), corr_all[:"2025"].groupby(corr_all[:"2025"].index.year).sum().mean(), wet,
        100 * (agera >= wet).mean(), 100 * (corr_all >= wet).mean())]
    lines += ["", "THE THRESHOLD OF STEP 1 BY MONTH (mm of AgERA5 below which a day becomes dry): " + " ".join("%s %.1f" % (n, t) for n, t in zip("JFMAMJJASOND", full["threshold_by_month"])),
              "READ IT: the correction is credible if, in the test window, the corrected line is close to IMERG in the wet days, the dry spell and the monthly error and clearly closer than the raw line."]
    os.makedirs(EVAL, exist_ok=True)
    # v2.0 (5 Dec 2026): the SAVED correction is the one fitted on the years up to --fit-until ONLY (default 2012), so that no weather of the test years (2013-2025) shapes any input of the
    # training. v1.4 saved the refit on the whole overlap (2000-2025). The whole-overlap refit is still printed above, for comparison only.
    saved = dict(params)
    saved["fitted_on"] = "%s to %s (IMERG and AgERA5 common days up to --fit-until)" % (train.min().date(), train.max().date())
    json.dump(saved, open(os.path.join(INPUTS, "rain_correction_imerg.json"), "w"), indent=1)
    lines += ["", "SAVED: the correction fitted on %s ONLY (v2.0 rule: no test-year weather in any training input)." % saved["fitted_on"]]
    open(os.path.join(EVAL, "imerg_correction_report.txt"), "w").write("\n".join(lines) + "\n")
    print("\n".join(lines))
    print("\nwritten: inputs/rain_correction_imerg.json and evaluation/imerg_correction_report.txt\nNEXT: python3 build_weather.py --wind-2m --rain-correction inputs/rain_correction_imerg.json")


if __name__ == "__main__":
    main()
