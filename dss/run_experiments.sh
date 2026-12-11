#!/usr/bin/env bash
# Reproduces the hybrid vs daily-threshold comparison reported in the AfricaTEK 2026
# presentation (corrected version). Each experiment runs in its own folder under
# ./experiment_runs/, then all are scored with identical counting rules.
#
#   ./run_experiments.sh            # main comparison (planting windows Mar-May, Oct-Dec)
#   ./run_experiments.sh all        # + sensitivity runs (no window, wide window, overlapping alerts)
#
# The hybrid runs use the PUBLISHED envelopes so they reproduce decision_logs/2024_2025.
# HYBRID_SET=recalibrated ./run_experiments.sh   runs them with the recalibrated envelopes instead.
#
# Requirements: Python 3 with pandas, Docker image `apsimx-cli` (APSIM Next Gen).
# One full run takes 30-60 minutes; runs execute in parallel.
set -euo pipefail
cd "$(dirname "$0")"
PY=${PYTHON:-python3}
OUT=experiment_runs
HS="HYBRID_ENVELOPES=${HYBRID_SET:-published}"

declare -A EXP=(
  [hybrid_window]="TRIGGER_STRATEGY=hybrid $HS PLANTING_WINDOWS=03-01:05-31,10-01:12-31"
  [daily_window]="TRIGGER_STRATEGY=daily PLANTING_WINDOWS=03-01:05-31,10-01:12-31"
)
if [ "${1:-}" = "all" ]; then
  EXP+=(
    [hybrid_nowindow]="TRIGGER_STRATEGY=hybrid $HS"
    [daily_nowindow]="TRIGGER_STRATEGY=daily"
    [hybrid_widewindow]="TRIGGER_STRATEGY=hybrid $HS PLANTING_WINDOWS=02-01:05-15,09-01:12-15"
    [daily_widewindow]="TRIGGER_STRATEGY=daily PLANTING_WINDOWS=02-01:05-15,09-01:12-15"
    [hybrid_overlap]="TRIGGER_STRATEGY=hybrid $HS ONE_ACTIVE_ALERT=0"
    [daily_overlap]="TRIGGER_STRATEGY=daily ONE_ACTIVE_ALERT=0"
  )
fi

mkdir -p "$OUT"
for name in "${!EXP[@]}"; do
  d="$OUT/$name"
  rm -rf "$d"; mkdir -p "$d"
  cp -a ./*.py apsim_files data "$d/"
  { echo "SMS_MODE=simulate"; for kv in ${EXP[$name]}; do echo "$kv"; done; } > "$d/.env"
  (cd "$d" && $PY main.py --batch > run.out 2>&1) &
  echo "started $name: ${EXP[$name]}"
done
wait
$PY evaluate_runs.py $(for name in "${!EXP[@]}"; do echo "$OUT/$name"; done | sort)
