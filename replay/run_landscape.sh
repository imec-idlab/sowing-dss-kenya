#!/usr/bin/env bash
# Step 4 of the replay: run every APSIM file made by build_landscape.py (Docker image `apsimx-cli`), then collect the
# yield of every sowing day into data/landscape_agera5.csv. Restartable: finished files are skipped.
set -euo pipefail
cd "$(dirname "$0")"
SIMS=${REPLAY_SIMS:-$PWD/sims}
JOBS=${JOBS:-2}; CPUS=${CPUS:-9}
(cd "$SIMS" && ls *.apsimx | xargs -P "$JOBS" -I{} sh -c "[ -s \$(basename {} .apsimx).done ] || (docker run --rm --cpus=$CPUS -v \$PWD:/scenarios apsimx-cli run /scenarios/{} > \$(basename {} .apsimx).log 2>&1; echo ok > \$(basename {} .apsimx).done)")
if grep -l Exception "$SIMS"/*.log; then echo "APSIM errors in the files above" >&2; exit 1; fi
REPLAY_SIMS="$SIMS" ${PYTHON:-python3} common.py collect
