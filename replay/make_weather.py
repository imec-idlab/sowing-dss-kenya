"""Step 1. The long weather record of the replay (Sensors article, Section 2.3.1).

Rain: AgERA5 at the grid cell of the Siaya node (0.0 N 34.3 E) after the two-step IMERG drizzle correction of
v3build (fitted 2000-2012; v3build/tools/imerg_correct.py, parameters in v3build/inputs/rain_correction_imerg.json).
Other variables: the sensor-corrected Open-Meteo archive (inputs/siaya_openmeteo_corrected_daily.csv), made with
    python weather_pipeline/run_pipeline.py --start 1991-01-01 --end 2026-11-30 --no-forecast \
           --correction dss/data/pipeline_2024_2025/archive_correction.json
Writes weather/siaya_weather_daily.csv and weather/siaya_weather.met (APSIM).
"""
import json
import os
import sys

import pandas as pd

import common as C

sys.path.insert(0, os.path.join(C.REPO, "weather_pipeline"))
sys.path.insert(0, os.path.join(C.V3BUILD, "tools"))
import weather_pipeline as wp          # noqa: E402
from imerg_correct import apply       # noqa: E402

w = pd.read_csv(os.path.join(C.INPUTS, "siaya_openmeteo_corrected_daily.csv"), parse_dates=["date"], index_col="date")
a = pd.read_csv(os.path.join(C.V3BUILD, "inputs", "sensor_weather_agera5.csv"))
a["date"] = pd.to_datetime(a["date"], format="%m/%d/%Y")
a = a.set_index("date")["rain"]
rain = apply(a, json.load(open(os.path.join(C.V3BUILD, "inputs", "rain_correction_imerg.json"))))
w = w.loc[:rain.index.max()].copy()
assert len(w.index.difference(rain.index)) == 0
w["rain"] = rain.reindex(w.index).round(2)
w["source"] = "agera5_imerg_rain+" + w["source"]
os.makedirs(C.WEATHER, exist_ok=True)
w.to_csv(C.RAIN_CSV)
corr = wp.Correction.load(os.path.join(C.REPO, "dss", "data", "pipeline_2024_2025", "archive_correction.json"))
corr.notes = "Rain replaced by AgERA5 (sensor cell) with the v3build IMERG drizzle correction; other variables from the corrected Open-Meteo archive."
wp.write_met(w, os.path.join(C.WEATHER, "siaya_weather.met"), wp.Site(), corr)
print(len(w), w.index.min().date(), w.index.max().date(), "annual mean", round(w.rain.loc[:"2025"].resample("YE").sum().mean()), "mm")
