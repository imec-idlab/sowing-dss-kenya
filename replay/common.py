"""Shared paths and loaders for the long-term replay (Sensors article, Sections 2.4.2 and 3.4).

All paths are relative to this folder and can be overridden with environment variables:
  REPLAY_WEATHER    folder with siaya_weather_daily.csv and siaya_weather.met   (default: ./weather, made by make_weather.py)
  REPLAY_FORECASTS  forecast file made by make_forecasts.py                      (default: ./forecasts/forecast_sim_agera5.npz)
  REPLAY_SIMS       folder with the APSIM .db files of the yield landscape        (only needed to rebuild data/landscape_agera5.csv)
  REPLAY_RESULTS    output folder                                                (default: ./results)
"""
import glob
import os
import sqlite3

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
V3BUILD = os.path.join(HERE, "v3build")
INPUTS = os.path.join(HERE, "inputs")
WEATHER = os.environ.get("REPLAY_WEATHER", os.path.join(HERE, "weather"))
RAIN_CSV = os.path.join(WEATHER, "siaya_weather_daily.csv")
FC_NPZ = os.environ.get("REPLAY_FORECASTS", os.path.join(HERE, "forecasts", "forecast_sim_agera5.npz"))
SIMS = os.environ.get("REPLAY_SIMS", os.path.join(HERE, "sims"))
LANDSCAPE_CSV = os.path.join(HERE, "data", "landscape_agera5.csv")
RESULTS = os.environ.get("REPLAY_RESULTS", os.path.join(HERE, "results"))
os.makedirs(RESULTS, exist_ok=True)

TRAIN = range(1991, 2024)        # 66 seasons of the long-term evaluation
FAIL_T = 1.0                     # crop failure: grain yield below 1 t/ha


def landscape_from_sims(sims=SIMS):
    """One row per sowing day from the APSIM output of build_landscape.py: yield (t/ha), days to emergence, harvested."""
    rows = []
    for db in sorted(glob.glob(f"{sims}/*.db")):
        c = sqlite3.connect(db)
        rows.append(pd.read_sql("select r.*, s.Name sim from Report r join _Simulations s on r.SimulationID = s.ID", c))
        c.close()
    if not rows:
        raise FileNotFoundError(f"no APSIM .db files in {sims}")
    r = pd.concat(rows)
    r["sow"] = pd.to_datetime(r["sim"].str[3:])
    r["season"] = r["sim"].str[:2]
    r["today"] = pd.to_datetime(r["Clock.Today"])
    # harvest row if there is one, otherwise the end-of-simulation row (no harvest = 0 t/ha)
    r["harv"] = r["Stage"] >= 10.9
    r = r.sort_values(["sim", "harv", "today"]).groupby("sim").last().reset_index()
    r["yield_t"] = np.where(r["harv"], r["Yield"] / 1000.0, 0.0)
    r["emerge"] = r["Sowing.Script.EmergeDAS"]
    return r.set_index("sow")[["season", "yield_t", "emerge", "harv"]].sort_index()


def load_landscape():
    """The yield landscape. Read from data/landscape_agera5.csv unless REPLAY_SIMS points to APSIM output."""
    if "REPLAY_SIMS" in os.environ:
        return landscape_from_sims()
    d = pd.read_csv(LANDSCAPE_CSV, parse_dates=["sow"], index_col="sow")
    d["harv"] = d["harv"].astype(bool)
    return d


def load_rain():
    w = pd.read_csv(RAIN_CSV, parse_dates=["date"], index_col="date")
    return w["rain"]


if __name__ == "__main__":
    # python common.py collect   -> rebuild data/landscape_agera5.csv from the APSIM output in REPLAY_SIMS (or ./sims)
    import sys
    if sys.argv[1:] == ["collect"]:
        d = landscape_from_sims()
        os.makedirs(os.path.dirname(LANDSCAPE_CSV), exist_ok=True)
        d.to_csv(LANDSCAPE_CSV)          # full precision, so the replay reproduces exactly
        print(len(d), "sowing days written to", LANDSCAPE_CSV)
    else:
        print(__doc__)
