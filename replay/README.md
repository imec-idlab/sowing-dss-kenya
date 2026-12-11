# Long-term replay of the sowing triggers (1991–2023) and the 2024–2025 runs

This folder reproduces the sowing experiments of the Sensors article (*An Integrated IoT Sensor Network and Data Fusion Framework for Climate-Resilient Sowing Decisions in the Kenyan Lake Victoria Basin*):

- **Long-term evaluation** (Sections 2.3.2, 2.4.2 and 3.4; Table 9, Figure 9): every rule is played day by day through the decision flow of the DSS over 66 rainy seasons (1991–2023), with 10 realisations of GEFS-style forecasts. The flow is: alert from the forecast, check on observed rain on the sowing day, then a fallback or a new scan. The outcome of every possible sowing day comes from APSIM. The steps are:
  - the threshold search (1,107 rules, leave-one-year-out cross-validation) that gave the recalibrated hybrid envelopes;
  - the crop-failure analysis.
- **Running system, 2024–2025** (Sections 2.4.3 and 3.5; Table 10): the full decision engine in `../dss`, with APSIM and the SMS module, on the same rain record and the archived Open-Meteo forecasts.

## Quick start (no APSIM needed)

The APSIM yield of every sowing day is included (`data/landscape_agera5.csv`), so the evaluation needs only Python 3 with `numpy`, `pandas` and `matplotlib`:

```bash
cd replay
python3 make_weather.py        # 1. rain record: AgERA5 + IMERG correction            -> weather/
python3 make_forecasts.py      # 2. GEFS-style forecasts, 10 realisations (minutes)     -> forecasts/
python3 search_all.py          # 5. all 1,107 rules through the DSS flow (about an hour on 20 cores) -> results/search_all.csv
python3 analyze_search.py      #    ranking and leave-one-year-out cross-validation (Section 2.3.2)
python3 crop_failures.py       # 6. crop failures and their causes per approach (Section 3.4)
python3 outcomes.py            #    Table 9 and Figure 9 (results/article_outcomes.csv, results/fig_crop_outcomes.*)
```

Steps 1 and 2 are deterministic. Expected outputs are in `expected/`.

## Rebuilding the yield landscape (APSIM)

```bash
python3 build_landscape.py     # 3. one APSIM maize run per sowing day, 1991–2025 (70 season files, 7,989 runs) -> sims/
./run_landscape.sh             # 4. runs them in Docker image `apsimx-cli` and rewrites data/landscape_agera5.csv
```

The runs use the DSS template `../dss/apsim_files/maize_base.apsimx`: cultivar Makueni, 4 plants/m², 750 mm rows, 50 mm depth. Sowing ranges are 1 February–31 May and 15 August–30 November. All runs of a season start on 1 January (long rains) or 1 July (short rains). A sowing that is not harvested counts as 0 t/ha.

## The 2024–2025 runs

```bash
./run_dss_2024_2025.sh         # daily threshold, hybrid (published envelopes), hybrid (recalibrated envelopes)
```

Planting windows are 15 March–31 May and 15 September–30 November. Alerts run from 1 February 2024 to 31 December 2025, and the crops are followed to 30 April 2026. The envelope set is chosen with `HYBRID_ENVELOPES` (see `../dss/trigger_engine.py`).

## Definitions (as in the article)

| Term | Definition |
| --- | --- |
| Planting windows | 15 March–31 May (long rains), 15 September–30 November (short rains). If no sowing is confirmed by the end of a window, the farmer sows on its last day. |
| False start | A dry spell of at least 7 days with less than 1 mm a day within 20 days after sowing |
| Crop failure | Grain yield below 1 t/ha, including crops that do not emerge |
| Good sowing | Yield at least 90% of the season's best sowing day, with no false start (the score of the threshold search) |
| Eligible rule | No sowing confirmed by the window end in at most 5% of seasons |
| Farmer practice | Sow on the first day with at least 20 mm of observed rain, from 1 February or 15 August |
| Failure causes, in this order | Sown late (no confirmed sowing); dry spell after sowing (false start, emergence after more than 21 days, or less than half the median 30-day rain of successful crops); mid-season drought |

## Files

| File | Content |
| --- | --- |
| `common.py` | Paths (overridable with `REPLAY_*` environment variables) and loaders. `python3 common.py collect` rebuilds the landscape table from APSIM output. |
| `make_weather.py`, `make_forecasts.py` | Steps 1 and 2 |
| `build_landscape.py`, `run_landscape.sh` | Steps 3 and 4 (APSIM) |
| `search_all.py`, `analyze_search.py` | Threshold search and cross-validation |
| `crop_failures.py`, `outcomes.py` | Crop failures, Table 9, Figure 9 |
| `run_dss_2024_2025.sh` | Running system, Table 10 |
| `data/landscape_agera5.csv` | Yield (t/ha), days to emergence and harvest flag for each of 7,989 sowing days |
| `inputs/siaya_openmeteo_corrected_daily.csv` | Sensor-corrected Open-Meteo archive, 1991-01-01 to 2026-11-30. It supplies every variable except rain. Made with `python weather_pipeline/run_pipeline.py --start 1991-01-01 --end 2026-11-30 --no-forecast --correction dss/data/pipeline_2024_2025/archive_correction.json`. |
| `inputs/dss_2024_2025/` | Inputs of the 2024–2025 runs: the observed record from step 1 in DSS format, and the archived Open-Meteo forecasts (leads 0–4) |
| `v3build/` | Rain correction and forecast generator, copied unchanged from the v3build of the irrigation-agent work, which uses the same weather, with their inputs (see below) |

### `v3build/`

| File | Content |
| --- | --- |
| `tools/imerg_correct.py` | Two-step drizzle correction of AgERA5 rain: monthly wet-day thresholds, then quantile mapping. Fitted 2000–2012 against IMERG Final Run V07 (`inputs/imerg_sidindi.csv`, `inputs/siaya_weather_agera5.csv`). Parameters are in `inputs/rain_correction_imerg.json`. |
| `b07_forecast_generator.py` | Forecast error model fitted on the GEFSv12 control-member reforecasts 2008–2012 (`inputs/gefs/daily_c00.csv`, truth `inputs/weather_sidindi.met`). Correlation with the truth is 0.43 at lead 0 and 0.33 at lead 4; the real reforecast gives 0.45 at lead 0. |
| `inputs/sensor_weather_agera5.csv` | AgERA5 daily weather at the grid cell of the Siaya node (0.0° N, 34.3° E) |

## Data sources

- **AgERA5:** Copernicus Climate Change Service, Climate Data Store, https://doi.org/10.24381/cds.6c68c9bb.
- **IMERG:** NASA GPM IMERG Final Precipitation L3 1 day V07, GES DISC, https://doi.org/10.5067/GPM/IMERGDF/DAY/07.
- **GEFSv12 reforecast:** NOAA (Guan et al. 2022, https://doi.org/10.1175/MWR-D-21-0245.1).
- **Open-Meteo:** historical weather (ERA5/ERA5-Land) and forecast APIs, CC BY 4.0.

Each source's own licence and citation apply.
