#!/usr/bin/env bash
# Running system, 2024-2025 (Sensors article, Sections 2.4.3 and 3.5, Table 10): the full decision engine in ../dss
# with APSIM and the SMS module (simulated), on the AgERA5 + IMERG rain record and the archived Open-Meteo forecasts.
# Three runs in parallel: daily threshold, hybrid with the published envelopes, hybrid with the recalibrated envelopes.
#
#   ./run_dss_2024_2025.sh          # 30-60 minutes; results in dss_runs/, scored with ../dss/evaluate_runs.py
#
# Requirements: Python 3 with pandas, Docker image `apsimx-cli` (APSIM Next Generation).
set -euo pipefail
cd "$(dirname "$0")"
PY=${PYTHON:-python3}
DSS=../dss
IN=$PWD/inputs/dss_2024_2025
OUT=dss_runs
COMMON="SMS_MODE=simulate PLANTING_WINDOWS=03-15:05-31,09-15:11-30 SIM_START_DATE=2024-02-01 SIM_END_DATE=2026-04-30
ALERT_END_DATE=2025-12-31 SOWING_WEATHER_ACTUAL=$IN/weather_actual_agera5.csv SOWING_WEATHER_FORECAST=$IN/weather_forecast_raw.csv"

declare -A EXP=(
  [daily]="TRIGGER_STRATEGY=daily"
  [hybrid_published]="TRIGGER_STRATEGY=hybrid HYBRID_ENVELOPES=published"
  [hybrid_recalibrated]="TRIGGER_STRATEGY=hybrid HYBRID_ENVELOPES=recalibrated"
)
mkdir -p "$OUT"
for name in "${!EXP[@]}"; do
  d="$OUT/$name"
  rm -rf "$d"; mkdir -p "$d"
  cp -a "$DSS"/*.py "$DSS"/apsim_files "$d/"
  { for kv in $COMMON ${EXP[$name]}; do echo "$kv"; done; } > "$d/.env"
  (cd "$d" && $PY main.py --batch > run.out 2>&1) &
  echo "started $name: ${EXP[$name]}"
done
wait
$PY "$DSS"/evaluate_runs.py $(for name in "${!EXP[@]}"; do echo "$OUT/$name"; done | sort)
