# Sowing Decision Support System for Smallholder Farmers in Kenya — version 2

This branch continues the work published in **"Sowing Decision Support System for Smallholder Farmers in
Kenya Integrated in a Simulation Environment"**. The published version is on `main` (tag `v1.1`) and is left
unchanged so that the paper can be reproduced.

Version 2 fixes the decision engine, replaces the synthetic forecast with real archived forecasts, and
corrects the gridded weather against the on-farm sensor node. Over 66 simulated seasons (1991–2023), the hybrid
trigger with the recalibrated envelopes gave 5.8 % false starts, 1.8 % crop failures and 4.8 % of seasons without a
confirmed sowing, against 16.4 %, 8.6 % and 60.2 % for a daily rainfall threshold (see `replay/`).

## What changed since v1

| Area | v1 (paper) | v2 (this branch) |
| --- | --- | --- |
| Forecasts | synthetic, created by inflating observed rainfall | archived Open-Meteo forecasts, by lead time 0–4 days, as issued on each day |
| Observed weather | ERA5-based, uncorrected | Open-Meteo archive bias-corrected against the Siaya node (temperature and humidity additive, rainfall LOCI), checked by blocked cross-validation |
| Decision engine | as published | fixed verification and fallback logic, APSIM outcome simulation and configuration; optional planting windows |
| Evaluation | 2023–2024, hybrid trigger | long-term replay 1991–2023 on AgERA5 rainfall (66 seasons, 10 forecast realisations, `replay/`); February 2024 – December 2025, hybrid trigger and daily threshold on identical inputs, plus runs on uncorrected weather and without planting windows |
| Sensor data | webhook from the Libelium cloud | also pulled from the IRIS360 public API (`iris360/`) |
| Hybrid envelopes | 32-34 mm / 2 d, 30-45 mm / 3 d; fallbacks 40-52 mm / 4 d, 25-35 mm / 5 d | recalibrated (Dec 2026, default): 30-50 mm / 2 d, 25-45 mm / 3 d; fallbacks 35-55 mm / 4 d, 45-55 mm / 5 d. `HYBRID_ENVELOPES=published` restores the published values |

### Hybrid envelopes (December 2026)

The envelopes were searched again on AgERA5 rainfall with an IMERG drizzle correction, with forecasts that
carry real GEFSv12 forecast errors and APSIM maize yields, over 1991-2023 (66 seasons, 10 forecast realisations,
1,107 candidate triggers, leave-one-year-out cross-validation). The published 2-day envelope (32-34 mm) is
2 mm wide and left about 1 season in 10 without a sowing alert; the recalibrated envelopes are 20 mm wide.

| Hybrid envelopes | Seasons with a good sowing day | False starts | Seasons with no sowing alert |
| --- | --- | --- | --- |
| recalibrated (default) | 54.7 % (50.5 % cross-validated) | 5.8 % | 4.8 % |
| published | 54.1 % | 6.8 % | 10.5 % |

A good sowing day yields at least 90 % of the season's best sowing day, with no 7-day dry spell in the 20 days
after sowing. `HYBRID_ENVELOPES` also accepts explicit values, e.g. `2:30-50,3:25-45,4:35-55,5:45-55`.
`dss/run_experiments.sh` keeps the published envelopes so it reproduces `decision_logs/2024_2025`.
The search, the crop-failure analysis and the 2024-2025 runs on the AgERA5 record are in `replay/` (see `replay/README.md`).

## Structure

    dss/                       decision support system v2 (credentials from environment variables)
      data/pipeline_2024_2025/ corrected weather and archived forecasts used in the v2 runs
      run_experiments.sh       runs the six v2 configurations
      evaluate_runs.py         summarises a run
    weather_pipeline/          weather pipeline v2: sensor QC, Open-Meteo archive and forecasts, bias correction
      run_pipeline.py, validate_correction.py, build_dss_inputs.py
    iris360/                   fetcher for the IRIS360 public API (sensor readings into the sensor database)
    decision_logs/2024_2025/   SQLite logs of the six v2 runs
    analysis/                  results_v2.py and its output, results_v2.json
    replay/                    long-term replay 1991-2023 (AgERA5 + IMERG rain, GEFS-style forecasts, APSIM yield of every
                               sowing day), threshold search, crop failures, 2024-2025 runs; Sensors article
    decision_logs/2023_2024/, apsim_project/   unchanged from v1

## Running

1. Build an APSIM Next Generation command-line Docker image named `apsimx-cli`.
2. Weather inputs: `python weather_pipeline/run_pipeline.py` (needs the sensor database, path in `SENSOR_DB`),
   then `python weather_pipeline/build_dss_inputs.py`; or use the inputs already in `dss/data/pipeline_2024_2025/`.
3. Decision engine: set `AT_USERNAME`, `AT_API_KEY` and `AT_PHONE` only if messages should really be sent
   (the evaluation used simulated sending), then `bash dss/run_experiments.sh`.
4. Summary: `python analysis/results_v2.py <output folder>`.

## Data

- ERA5 processed weather for Siaya (2015–2025): [10.5281/zenodo.19376182](https://doi.org/10.5281/zenodo.19376182)
- Raw sensor readings are not included because they carry the node's GPS position; they are available from the
  authors on request.

## License

MIT - see LICENSE.md
