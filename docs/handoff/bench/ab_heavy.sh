#!/bin/bash
# ab_heavy.sh [rounds=2] [cooldown_s=90] [run_seconds=300]: heavy-scene A/B of the flip-pacing changes.
# Alternates the configurations so heat and background load average out, and prints the load before each
# run. Heavy-scene flips (more than 1500 draws) are pooled per configuration by heavy_summary.py.
#
#   ctl    default
#   rel    GOW3_IMMEDIATE_BUFFER_RELEASE=1  (display buffers released as soon as they are copied)
#   lim60  GOW3_FPS_LIMIT=60                (existing immediate-flip mode, capped at 60)
#   qos    PS4_THREAD_QOS=brbDriver=default GOW3_COPY_QOS=initiated
#
# Run on an idle machine (load average under 2, nothing else open).
set -u
S="$(cd "$(dirname "$0")" && pwd)"; REPO="$(cd "$S/../../.." && pwd)"
rounds=${1:-2}; cool=${2:-90}; secs=${3:-300}
cd "$REPO" || exit 1
LIB="PS4_GOW3GPU_LIBRARY=${GOW3_LIB:-/tmp/gow3gpu-arm64-dense-range-build/libgow3gpu.dylib}"
run() {  # tag env...
  tag=$1; shift
  echo "load before $tag: $(uptime | sed 's/.*averages: //')"
  (cd "$S" && python3 bench_cfg.py "$tag" "$secs" 300 "$LIB" GOW3_SPEC_STATS=1 "$@" 2>&1 | sed -n 2p)
  sleep "$cool"
}
tags=()
for r in $(seq 1 "$rounds"); do
  run "ctl_$r";   tags+=("ctl_$r")
  run "rel_$r"  GOW3_IMMEDIATE_BUFFER_RELEASE=1;                tags+=("rel_$r")
  run "lim60_$r" GOW3_FPS_LIMIT=60;                              tags+=("lim60_$r")
  run "qos_$r"  'PS4_THREAD_QOS=brbDriver=default' GOW3_COPY_QOS=initiated; tags+=("qos_$r")
done
echo; python3 "$S/heavy_summary.py" "${tags[@]}"
