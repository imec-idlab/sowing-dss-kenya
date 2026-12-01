# Sowing Decision Support System for Smallholder Farmers in Kenya

This repository contains the code and data described in the paper:
**"Sowing Decision Support System for Smallholder Farmers in Kenya Integrated in a Simulation Environment"**

The `main` branch and the `v1.x` tags hold the version used for that paper. Later work, including bug fixes
and a re-evaluation with sensor-corrected weather and real archived forecasts, is on the
[`v2` branch](../../tree/v2) and does not change what is published here.

## What the paper promises, and where it is

| Item listed in Section 7 of the paper | Location |
| --- | --- |
| Hybrid trigger algorithm implementation | `dss/trigger_engine.py`, used by `dss/decision_engine.py` and `dss/simulation_controller.py` |
| Decision logs from the 2023–2024 simulation season | `decision_logs/2023_2024/` (SQLite databases from the paper run, plus CSV copies of the main tables) |
| APSIM simulation configurations for maize and sorghum | maize: `dss/apsim_files/maize_base.apsimx`; sorghum: `apsim_project/base_files15/` and `apsim_project/scenarios15/` |
| Weather pipeline that generates the APSIM .met files (MasterMetGenerator in the paper) | `weather_pipeline/weather_pipeline.py` (`generate_met_file`, `create_met_files`) |
| Anonymized weather data from the Siaya station | `weather_pipeline/data/sensor_data/` and `weather_pipeline/data/final_integrated_data_*.csv` |
| Weather inputs used by the simulation | `dss/data/weather_actual.csv` and `dss/data/weather_forecast.csv` |

The full ERA5 processed weather dataset for Siaya (2015–2025) is archived on Zenodo:
[10.5281/zenodo.19376182](https://doi.org/10.5281/zenodo.19376182).

Note on the station record: the Siaya sensor node started reporting in September 2025, so the station data
here begin then, not in October 2024 as stated in the paper.

## Repository structure

    sowing-dss-kenya/
    ├── dss/                     # decision support system as run for the paper (commit 7ec8bab of the working repository)
    │   ├── trigger_engine.py    # hybrid sowing trigger: forecast scan, verification, observation-led fallback
    │   ├── decision_engine.py   # alerts, sowing decisions and crop follow-up
    │   ├── simulation_controller.py, main.py
    │   ├── apsim_manager.py     # APSIM Next Generation runs (Docker image apsimx-cli)
    │   ├── sms_manager.py       # Africa's Talking SMS (sandbox)
    │   ├── config.py            # settings; API key and phone number blanked
    │   ├── apsim_files/maize_base.apsimx
    │   └── data/                # weather inputs for 2023–2024
    ├── decision_logs/2023_2024/ # outputs of the paper run
    ├── weather_pipeline/        # weather processing and .met file generation
    ├── apsim_project/           # APSIM scenario generation (sorghum)
    └── LICENSE.md

## Running the paper version

1. Build or pull an APSIM Next Generation command-line Docker image named `apsimx-cli`.
2. In `dss/config.py`, set `BASE_DIR` and the `generated_met_dir` / `base_files_dir` paths to your own
   locations (they are the absolute paths used on the project server), and add your own Africa's Talking
   sandbox credentials if you want messages to be sent.
3. Run `python dss/main.py`. Alerts, messages and crop outcomes are written to SQLite databases in
   `dss/databases/`, with the same structure as the logs in `decision_logs/2023_2024/`.

## Known limitations of this version

This version is kept as published so that the paper can be reproduced. Later analysis found issues that are
corrected on the `v2` branch:

- The evaluation used a synthetic forecast created by inflating observed rainfall, which favoured the hybrid
  trigger over the daily threshold.
- Fixes to verification, the fallback logic, the APSIM outcome simulation and configuration, and optional
  planting windows were added after publication.

With real archived forecasts and sensor-corrected weather (on `v2`), the hybrid trigger showed no advantage
over a daily rainfall threshold.

## License

MIT - see LICENSE.md
