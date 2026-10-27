#!/bin/bash
# ab_cut.sh [rounds=10] [run_seconds=330] [configs...]: does the draw-recording thread crash at the cut
# that ends the Hades scene (the 727-draw scene, about 4 s, about 300 s into the route)?
#
# Each round runs every configuration once, in the same order, so heat and background load average
# out. A configuration is a mask of runtime toggles to switch off (GOW3_TOGGLE_FILE, gow3_toggles.h):
#   base          0                 nothing switched off
#   nodrawpipe    137438953472      DrawPipeline: draws are recorded on the GPU command thread
#   norecthread   16                ThreadedRecording: commands are recorded where they are issued
# A run counts as a transition when it contained the 727-draw scene; it passed when heavy flips
# (more than 1500 draws) followed it, and crashed when stderr has "FATAL: Signal". The register dump of
# a crash is kept in ab_cut_crash_<tag>.txt. Results append to ab_cut_results.txt.
#
# Run on an idle machine (close Gemini, browsers, anything busy): the route is timing sensitive.
set -u
S="$(cd "$(dirname "$0")" && pwd)"
# The game files live on an external drive (local.env): without it every run is BLOCKED at start.
[ -f "$S/../../../local.env" ] && . "$S/../../../local.env"
GAME="${GOW3_DIR:-$HOME/GOW3/gow3_cusa01623_extracted}"
if [ ! -d "$GAME" ]; then echo "game directory not found: $GAME (connect the drive)" >&2; exit 1; fi
rounds=${1:-10}; secs=${2:-330}; shift 2 2>/dev/null
configs=("$@"); [ ${#configs[@]} -eq 0 ] && configs=(base nodrawpipe norecthread)
mask_of() { case "$1" in base) echo 0;; nodrawpipe) echo 137438953472;; norecthread) echo 16;;
            both) echo 137438953488;; *) echo 0;; esac; }
LIB="PS4_GOW3GPU_LIBRARY=${GOW3_LIB:-/tmp/gow3gpu-arm64-dense-range-build/libgow3gpu.dylib}"
RUNS="$HOME/Library/Application Support/GOW3Lab/runs"
OUT="$S/ab_cut_results.txt"
export GOW3_LAB_MAX_SECONDS=$((secs + 60))
for r in $(seq 1 "$rounds"); do
  for name in "${configs[@]}"; do
    tag="cut_${name}_${r}"
    mask=$(mask_of "$name")
    toggle="/tmp/gow3_toggle_${tag}.txt"; echo "$mask" > "$toggle"
    load=$(uptime | sed 's/.*averages: //')
    (cd "$S" && python3 bench_cfg.py "$tag" "$secs" $((secs - 10)) "$LIB" "GOW3_TOGGLE_FILE=$toggle" >/dev/null 2>&1)
    run=$(ls -t "$RUNS" | head -1)
    err="$RUNS/$run/stderr.log"
    fatal=$(grep -a -c "FATAL: Signal" "$err" 2>/dev/null); fatal=${fatal:-0}
    applied=$(grep -a -c "disabled optimizations mask=$mask" "$RUNS/$run/stdout.log" 2>/dev/null)
    counts=$(python3 - "$S/bench_${tag}.csv" <<'EOF'
import csv, sys
try:
    rows = list(csv.DictReader(open(sys.argv[1])))
    d = [int(b["draws"]) - int(a["draws"]) for a, b in zip(rows, rows[1:])]
    print(sum(700 <= x <= 760 for x in d), sum(x > 1500 for x in d))
except Exception:
    print(0, 0)
EOF
)
    hades=${counts% *}; heavy=${counts#* }
    if grep -q '"BLOCKED"' "$RUNS/$run/verdict.json" 2>/dev/null; then
      echo "$tag blocked: $(grep -o '"first_blocker": "[^"]*"' "$RUNS/$run/verdict.json")" >> "$OUT"
      echo "stopped: run blocked at start" >> "$OUT"
      exit 1
    fi
    verdict=passed
    [ "$fatal" != "0" ] && verdict=CRASHED
    [ "$hades" = "0" ] && verdict=no-transition
    [ "$verdict" = passed ] && [ "$heavy" = "0" ] && verdict=no-heavy-flips
    echo "$tag mask=$mask applied=$applied load=[$load] hades_flips=$hades heavy_flips=$heavy $verdict $run" >> "$OUT"
    if [ "$fatal" != "0" ]; then
      grep -a -A45 "FATAL: Signal" "$err" | head -70 > "$S/ab_cut_crash_${tag}.txt"
    fi
    # The disk is nearly full: keep the logs, drop the 120 MB audio dump and the frame dumps.
    rm -rf "$RUNS/$run/audio-mix.wav" "$RUNS/$run/candidate-dump" "$RUNS/$run/gpu-captures" \
           "$RUNS/$run/frames" "$S/bench_${tag}.png"
    sleep 10
  done
done
echo "done" >> "$OUT"
