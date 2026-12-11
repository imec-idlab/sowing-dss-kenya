"""Step 2. GEFS-style 5-day rain forecasts for the replay (Sensors article, Section 2.4.2).

Uses the v3build B07 generator unchanged (v3build/b07_forecast_generator.py): its error model is fitted on the real
GEFSv12 control-member reforecasts 2008-2012 (v3build/inputs/gefs/daily_c00.csv), then forecasts are generated with
the AgERA5 + IMERG record of make_weather.py as the truth. 10 realisations, issued 1990-12-01 to 2023-12-31.
Writes forecasts/forecast_sim_agera5.npz: F[r, init, lead] in mm; the forecast for days d..d+4 seen on the morning of
day d is F[r, index of d-1, 0..4]. A few minutes; deterministic (fixed seed).
"""
import os
import sys
from datetime import date, timedelta

import numpy as np
import pandas as pd

import common as C

sys.path.insert(0, C.V3BUILD)
import b07_forecast_generator as g    # noqa: E402

rng = np.random.default_rng(g.SEED)
allp = g.load_pairs(g.DAILY)
pairs = allp[allp["year"].between(*g.FIT_YEARS)]
m = g.Model(pairs)
U = g.pit_table(m, pairs, rng)
w = pd.read_csv(C.RAIN_CSV, parse_dates=["date"])
g.TRUTH = {d.date(): float(r) for d, r in zip(w.date, w.rain)}          # generation uses this record as the truth
inits = [date(1990, 12, 1) + timedelta(days=i) for i in range((date(2023, 12, 31) - date(1990, 12, 1)).days + 1)]
F = np.stack([g.generate(m, U, inits, rng) for _ in range(g.R)]).astype(np.float32)
os.makedirs(os.path.dirname(C.FC_NPZ), exist_ok=True)
np.savez_compressed(C.FC_NPZ, F=F, init_ordinal=np.array([d.toordinal() for d in inits]))
st = g.stats(g.frame(inits, F[0]))
print("pairs", len(pairs), "inits", len(inits), "nan", int(np.isnan(F).sum()))
print("r with truth by lead:", " / ".join("%.2f" % st[("r", k)] for k in range(5)), "; mean fc / truth lead0: %.2f" % st[("mean", 0)])
