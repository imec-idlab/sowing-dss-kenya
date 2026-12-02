# Forecast generator

The paper's simulation (2023–2024) did not use issued weather forecasts, because no archive of past
forecasts was available at the time. Instead, forecasts were generated from the observed weather with
controlled errors. These scripts produce them.

All three scripts download the observed weather from the Open-Meteo historical archive for the Siaya farm
(0.0188 N, 34.3238 E), then add forecast errors.

| Script | Period | Forecast scenarios |
| --- | --- | --- |
| `past_weather.py` | 2023 | `realistic` (a statistical rainfall model with forecast error), `conservative` (realistic rainfall × 0.7), `aggressive` (realistic rainfall × 1.3), and `persistence` |
| `past_weather2.py` | 2023–2024 | `aggressive`: on wet days, observed rainfall × a random factor between 1.3 and 1.5; on dry days, a 20% chance of light false rain |
| `past_weather3.py` | 2023–2024 | `ml_informed`: errors learned from 90 days of real Open-Meteo forecasts against observations |

`variants_2023_comparison_stats.csv` compares the four 2023 scenarios.

## Which scenario the paper used

The paper's runs (`dss/data/weather_forecast.csv` and `dss/data/weather_actual.csv`) used the **aggressive
2023–2024 scenario** from `past_weather2.py`. The checksums of both files match that script's output
(`siaya_aggressive_2023_2024_generated_forecasts.csv` and `siaya_aggressive_2023_2024_actual_weather.csv`).
Over 2023–2024 this forecast totals 4,187 mm against 2,816 mm observed. The conservative and realistic
scenarios were generated but not run through the decision engine.

## Reproducibility

The scripts set no random seed, so a new run produces a different forecast. The CSV files in `dss/data/`
are therefore the reference copy of the forecast used in the paper. The observed weather is re-downloaded
from Open-Meteo and may change slightly if the archive is revised.

Run with `python past_weather2.py` (needs `pandas`, `numpy` and `requests`). Outputs are written to a
folder named after the scenario.
