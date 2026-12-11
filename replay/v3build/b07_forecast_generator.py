"""
*******************************************************************
b07_forecast_generator.py (build step B07): the simulated 5-day rain forecast the agent observes, built from the REAL GEFSv12 forecast errors at Sidindi (research M sec. 3.2), replacing
v1.4's SimulatedRain (truth mixed with a random day: implied correlations 0.98 / 0.95 / 0.88 / 0.77 / 0.63 for leads 0-4, and a new random draw every morning).
FIT YEARS 2008-2012 (user decision 6 Dec 2026): B06/B07 showed that the reforecast drifts at Sidindi: 2000-2007 forecasts 55-86 % of the observed rain with too many dry days, 2008-2012 96-126 %,
the same against IMERG; a model fitted on 2000-2008 failed the hold-out on 2009-2012 (16 of 53 statistics). The recent regime is the one a farmer's forecast resembles; the check years 2013-2019
(reforecast) and 2020-2025 (operational GEFS) test whether it holds.
Data: inputs/gefs/daily_c00.csv (B06: control member, local days, start hour 00 UTC, nearest cell); truth = corrected AgERA5 (inputs/weather_sidindi.met).
Method (M 3.2, conditional marginals + empirical copula of real errors, block-resampled):
  1. For each lead k (0-4) and calendar day (window +-45 days, fit years pooled), the forecast's distribution given the truth is the empirical distribution of the K = 40 real forecasts whose
     truth is closest to the target's, in two numbers: that day's rain and the rain of the day before plus the day after (log scale; weight 0.5 on the second). The second number carries the
     timing errors (rain forecast a day early or late): with the day's rain alone the simulated errors of neighbouring leads were correlated 0.21 against 0.04 in the real forecasts, and the
     correlation with the truth was too low (0.36 against 0.45) with four coarse bins of the day's rain (the first design).
  2. Every real forecast becomes a probability u = F_k(f | its neighbours) (ties, e.g. zeros, spread uniformly over their probability mass).
  3. Forecasts for any target date: the u of a BLOCK of 30 consecutive real forecast dates (a random fit year, the same time of year +-15 days) are turned back into rain with the target's own truth.
     Copying consecutive dates keeps how errors persist for the same day from one morning to the next (0.79-0.84 in B06; 0 in v1.4).
  4. R = 10 realisations (the episode picks one by its seed).
Checks: (a) reproduction on the fit years themselves (the method), (b) hold-out inside the fit years (fit 2008-2010, generate 2011-2012), (c) if inputs/gefs/daily_c00_2013-2019.csv exists
(b05 --years 2013-2019, then b06 --years 2013-2019): the final model against the real 2013-2019 forecasts. PASS = the mean over realisations inside the 90 % year-resampling interval of the real value.
Writes inputs/forecast_sim_c00.npz (F[r, init, lead] in mm; init dates as ordinals; the forecast of local days d..d+4 seen on the morning of d is F[r, index of d-1, 0..4]) and reports/b07_forecast_generator.txt.
Run:  python3 b07_forecast_generator.py        (a few minutes; no APSIM, no internet)
*******************************************************************
"""
import json, os
from datetime import date, timedelta

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
INPUTS, REPORTS = os.path.join(HERE, "inputs"), os.path.join(HERE, "reports")
DAILY = os.path.join(INPUTS, "gefs", "daily_c00.csv")
CHECK = os.path.join(INPUTS, "gefs", "daily_c00_2013-2019.csv")
FCOL = "H00_near"                 # B06: start hour 00 UTC (GRIB header; NOAA's reforecast slides: "Initialized at 00UTC for every day"), nearest cell
FIT_YEARS = (2008, 2012)          # user decision 6 Dec 2026
LEADS, WET = 5, 1.0
WINDOW, K, W_NEIGHBOURS = 45, 40, 0.5   # method settings: calendar window +-45 d (M 3.2); 40 neighbours (about 10 % of a window's pairs); weight of the neighbouring days' rain
BLOCK, SHIFT, R, SEED = 30, 15, 10, 20261206
L = []


def say(s=""):
    print(s, flush=True)
    L.append(s)


def read_met(path):
    out = {}
    for line in open(path):
        p = line.split()
        if p and p[0].isdigit() and len(p) == 8:
            out[date(int(p[0]), 1, 1) + timedelta(days=int(p[1]) - 1)] = float(p[5])
    return out


TRUTH = read_met(os.path.join(INPUTS, "weather_sidindi.met"))


def doy(d):
    return min(d.timetuple().tm_yday, 365)


def circ(a, b):
    x = np.abs(a - b)
    return np.minimum(x, 365 - x)


def neighbours(v):
    return TRUTH.get(v - timedelta(days=1), 0.0) + TRUTH.get(v + timedelta(days=1), 0.0)


class Model:
    """Empirical F_k(f | o, s): the forecasts of the K pairs nearest in (log(1+o), w log(1+s)) within the calendar window."""

    def __init__(self, pairs):
        self.tab = {}
        for k in range(LEADS):
            pk = pairs[pairs["lead"] == k]
            for c in range(1, 366):
                m = circ(pk["doy"].values, c) <= WINDOW
                x = np.c_[np.log1p(pk["o"].values[m]), W_NEIGHBOURS * np.log1p(pk["s"].values[m])]
                self.tab[(k, c)] = (x, pk["f"].values[m])

    def sample(self, k, c, o, s):
        x, f = self.tab[(k, c)]
        d = ((x - np.array([np.log1p(o), W_NEIGHBOURS * np.log1p(s)])) ** 2).sum(1)
        return np.sort(f[np.argpartition(d, K)[:K]])

    def pit(self, k, c, o, s, f, rng):
        b = self.sample(k, c, o, s)
        lo, hi = np.searchsorted(b, f, "left"), np.searchsorted(b, f, "right")
        return (lo + rng.random() * (hi - lo)) / len(b)

    def inv(self, k, c, o, s, u):
        b = self.sample(k, c, o, s)
        return float(b[min(int(u * len(b)), len(b) - 1)])


def load_pairs(path):
    d = pd.read_csv(path, parse_dates=["init_date", "valid"]).dropna(subset=[FCOL, "agera5"])
    d["init"], d["v"] = d["init_date"].dt.date, d["valid"].dt.date
    d["doy"] = [doy(x) for x in d["v"]]
    d["year"] = [x.year for x in d["v"]]
    d["s"] = [neighbours(x) for x in d["v"]]
    return d.rename(columns={FCOL: "f", "agera5": "o"})[["init", "v", "lead", "doy", "year", "f", "o", "s"]]


def pit_table(model, pairs, rng):
    out = {}
    for init, g in pairs.groupby("init"):
        if len(g) == LEADS:
            g = g.sort_values("lead")
            out[init] = np.array([model.pit(int(r.lead), int(r.doy), r.o, r.s, r.f, rng) for r in g.itertuples()])
    return out


def generate(model, U, inits, rng):
    years = sorted({d.year for d in U})
    F = np.full((len(inits), LEADS), np.nan)
    i = 0
    while i < len(inits):
        n = min(BLOCK, len(inits) - i)
        for _ in range(500):
            y = int(rng.choice(years))
            s0 = date(y, inits[i].month, min(inits[i].day, 28)) + timedelta(days=int(rng.integers(-SHIFT, SHIFT + 1)))
            block = [s0 + timedelta(days=j) for j in range(n)]
            if all(b in U for b in block):
                break
        else:
            raise SystemExit("STOP: no complete source block near %s" % inits[i])
        for j in range(n):
            for k in range(LEADS):
                v = inits[i + j] + timedelta(days=1 + k)
                if v in TRUTH:
                    F[i + j, k] = model.inv(k, doy(v), TRUTH[v], neighbours(v), U[block[j]][k])
        i += n
    return F


def frame(inits, F):
    rows = [(t, t + timedelta(days=1 + k), k, (t + timedelta(days=1 + k)).year, F[i, k], TRUTH[t + timedelta(days=1 + k)])
            for i, t in enumerate(inits) for k in range(LEADS) if not np.isnan(F[i, k]) and (t + timedelta(days=1 + k)) in TRUTH]
    return pd.DataFrame(rows, columns=["init", "v", "lead", "year", "f", "o"])


def stats(df):
    out = {}
    for k in range(LEADS):
        s = df[df["lead"] == k]
        f, o = s["f"].values, s["o"].values
        a = np.sum((f >= WET) & (o >= WET)); b = np.sum((f >= WET) & (o < WET)); c = np.sum((f < WET) & (o >= WET)); ar = (a + b) * (a + c) / len(f)
        out.update({("mean", k): f.mean(), ("dry", k): np.mean(f < WET), ("q90", k): np.quantile(f, 0.9), ("q99", k): np.quantile(f, 0.99),
                    ("r", k): np.corrcoef(f, o)[0, 1], ("rho", k): pd.Series(f).rank().corr(pd.Series(o).rank()),
                    ("pod", k): a / (a + c), ("far", k): b / (a + b), ("ets", k): (a - ar) / (a + b + c - ar)})
    e = df.assign(e=df["f"] - df["o"])
    w = e.pivot_table(index="init", columns="lead", values="e")
    bv = e.pivot_table(index="v", columns="lead", values="e")
    for k in range(1, LEADS):
        out[("lead_corr", k)] = w[[k - 1, k]].dropna().corr().iloc[0, 1]
        out[("persist", k)] = bv[[k, k - 1]].dropna().corr().iloc[0, 1]
    return out


def year_ci(df, n=500, seed=1):
    rng = np.random.default_rng(seed)
    years = sorted(df["year"].unique())
    g = {y: df[df["year"] == y] for y in years}
    vals = [stats(pd.concat([g[y] for y in rng.choice(years, len(years))])) for _ in range(n)]
    return {k: (np.nanpercentile([v[k] for v in vals], 5), np.nanpercentile([v[k] for v in vals], 95)) for k in vals[0]}


def compare(title, model, U, real, rng):
    inits = sorted(real["init"].unique())
    sims = [stats(frame(inits, generate(model, U, inits, rng))) for _ in range(R)]
    rs, ci = stats(real), year_ci(real)
    say("")
    say(title)
    say("   statistic     lead   real   [90 %% interval]    simulated (mean of %d)   pass" % R)
    n = 0
    for key in rs:
        sv = np.nanmean([s[key] for s in sims])
        ok = ci[key][0] <= sv <= ci[key][1]
        n += ok
        say("   %-12s  %d    %7.3f  [%7.3f, %7.3f]   %7.3f                  %s" % (key[0], key[1], rs[key], ci[key][0], ci[key][1], sv, "yes" if ok else "NO"))
    say("   %d of %d statistics inside the interval" % (n, len(rs)))
    return n, len(rs)


def main():
    os.makedirs(REPORTS, exist_ok=True)
    rng = np.random.default_rng(SEED)
    allp = load_pairs(DAILY)
    pairs = allp[allp["year"].between(*FIT_YEARS)]
    say("B07 FORECAST GENERATOR (research M 3.2) from GEFSv12 control forecasts at Sidindi; fit years %d-%d (user decision 6 Dec), %d forecast-truth pairs" % (FIT_YEARS + (len(pairs),)))
    say("   settings: window +-%d d; %d nearest pairs in (rain of the day, %.1f x rain of the day before + after), log scale; blocks of %d dates +-%d d; %d realisations; seed %d"
        % (WINDOW, K, W_NEIGHBOURS, BLOCK, SHIFT, R, SEED))
    say("")
    say("0. WHY 2008-2012: the forecast against the truth, lead 0, by year (mean forecast / mean truth / share of dry forecasts / share of dry days):")
    l0 = allp[allp["lead"] == 0]
    for y, g in l0.groupby("year"):
        say("   %d: %.2f / %.2f mm (ratio %.2f); dry %.2f / %.2f" % (y, g["f"].mean(), g["o"].mean(), g["f"].mean() / g["o"].mean(), np.mean(g["f"] < WET), np.mean(g["o"] < WET)))

    m = Model(pairs)
    U = pit_table(m, pairs, rng)
    compare("1. REPRODUCTION ON THE FIT YEARS %d-%d (does the method reproduce the real forecasts it was built from?)" % FIT_YEARS, m, U, pairs, rng)
    fit_h = pairs[pairs["year"] <= 2010]
    m_h = Model(fit_h)
    compare("2. HOLD-OUT INSIDE THE FIT YEARS: fitted on 2008-2010, generated for 2011-2012", m_h, pit_table(m_h, fit_h, rng), pairs[pairs["year"] >= 2011], rng)
    if os.path.exists(CHECK):
        chk = load_pairs(CHECK)
        compare("3. CHECK YEARS 2013-2019 (reforecast; never used to fit): final model against the real forecasts", m, U, chk, rng)
    else:
        say("")
        say("3. CHECK YEARS 2013-2019: not run yet (needs b05 --years 2013-2019 and b06 --years 2013-2019)")
    say("")
    say("   for comparison, v1.4 SimulatedRain: correlation with the truth 0.98 / 0.95 / 0.88 / 0.77 / 0.63 (leads 0-4), persistence 0")

    first, last = min(TRUTH) + timedelta(days=1), max(TRUTH) - timedelta(days=LEADS + 1)
    inits = [first + timedelta(days=i) for i in range((last - first).days + 1)]
    F = np.stack([generate(m, U, inits, rng) for _ in range(R)]).astype(np.float32)
    np.savez_compressed(os.path.join(INPUTS, "forecast_sim_c00.npz"), F=F, init_ordinal=np.array([d.toordinal() for d in inits]),
                        meta=json.dumps({"source": "GEFSv12 reforecast control c00, fit %d-%d, Sidindi nearest cell, start 00 UTC" % FIT_YEARS, "window": WINDOW, "k": K,
                                         "w_neighbours": W_NEIGHBOURS, "block": BLOCK, "shift": SHIFT, "realisations": R, "seed": SEED, "wet": WET,
                                         "use": "morning of local day d: F[r, index(d-1), 0..4] = forecast of days d..d+4"}))
    st = stats(frame(inits, F[0]).query("1980 <= year <= 2012"))
    say("")
    say("4. FINAL: forecasts for %d dates %s to %s, %d realisations -> inputs/forecast_sim_c00.npz; missing %d of %d" % (len(inits), first, last, R, int(np.isnan(F).sum()), F.size))
    say("   realisation 0, training years 1980-2012: r with the truth " + " / ".join("%.3f" % st[("r", k)] for k in range(LEADS)) +
        "; persistence " + " / ".join("%.2f" % st[("persist", k)] for k in range(1, LEADS)))
    open(os.path.join(REPORTS, "b07_forecast_generator.txt"), "w").write("\n".join(L) + "\n")
    print("\nwritten: inputs/forecast_sim_c00.npz, reports/b07_forecast_generator.txt")


if __name__ == "__main__":
    main()
