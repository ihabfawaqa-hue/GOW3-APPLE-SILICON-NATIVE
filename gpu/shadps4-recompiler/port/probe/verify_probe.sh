#!/usr/bin/env bash
# Builds the recompiler probe, translates a captured GoW3 draw, and checks the MSL with Metal.
#
# usage: verify_probe.sh <gpu-captures-dir> <build-dir> [resource-report.json]
#   <gpu-captures-dir>  e.g. runs/<run>/gpu-captures (must hold draw_largest_*.bin)
#   <build-dir>         object files, the probe binary and outputs go here (created if missing)
#   <resource-report>   optional machine-readable VS resource comparison output path
set -euo pipefail

if [ "$#" -lt 2 ] || [ "$#" -gt 3 ]; then
    echo "usage: $0 <gpu-captures-dir> <build-dir> [resource-report.json]" >&2
    exit 2
fi

HERE="$(cd "$(dirname "$0")/../.." && pwd)"   # gpu/shadps4-recompiler
CAPTURE="$(cd "$1" && pwd)"
BUILD="$2"
mkdir -p "$BUILD/obj" "$BUILD/out"
python3 "$(dirname "$0")/generate_capture_header.py" "$CAPTURE" "$BUILD/out/capture_info.h"
if ! command -v spirv-val >/dev/null 2>&1; then
    echo "[verify] spirv-val is required to validate emitted modules" >&2
    exit 1
fi

FLAGS=(-std=c++23 -O1 -Wno-unused-parameter -Wno-unused-variable -Wno-unused-function
       -Wno-sign-compare -Wno-missing-field-initializers -Wno-deprecated-declarations)
INC=(-I"$BUILD/out" -I"$HERE/shims" -I"$HERE" -I"$HERE/src" -I"$HERE/sirit/include" -I"$HERE/sirit/src"
     -I"$HERE/SPIRV-Headers" -I/opt/homebrew/include -I/opt/homebrew/include/spirv_cross)

# Every upstream .cpp the recompiler needs, except the x86-64-only flatten pass (replaced by
# port/flatten_userdata_arm64.cpp), plus sirit, the one amdgpu format unit, and the port files.
cd "$HERE"
SOURCES=$(
    {
        find src/shader_recompiler -name '*.cpp' -not -name 'flatten_extended_userdata_pass.cpp'
        find sirit/src -name '*.cpp'
        echo src/video_core/amdgpu/pixel_format.cpp
        find port -name '*.cpp'
    } | sort
)

compile_unit() {
    local src="$1"
    local obj="$BUILD/obj/$(echo "$src" | tr / _ | sed 's/\.cpp$/.o/')"
    local dep="$obj.d"
    if [ "${COMPILE_FORCE:-0}" = "0" ] && [ -f "$obj" ] && [ -f "$dep" ]; then
        if python3 - "$obj" "$dep" <<'PY'
import shlex
import sys
from pathlib import Path

obj = Path(sys.argv[1])
depfile = Path(sys.argv[2])
try:
    text = depfile.read_text(encoding="utf-8").replace("\\\n", " ")
    _, prerequisites = text.split(":", 1)
    paths = shlex.split(prerequisites)
    obj_mtime = obj.stat().st_mtime_ns
    current = all(Path(path).exists() and Path(path).stat().st_mtime_ns <= obj_mtime
                  for path in paths)
except (OSError, ValueError):
    current = False
sys.exit(0 if current else 1)
PY
        then
            return 0
        fi
    fi
    echo "[verify] compile $src"
    clang++ "${FLAGS[@]}" "${INC[@]}" -MMD -MF "$dep" -c "$HERE/$src" -o "$obj"
}

# Rebuild all units when compiler flags or include paths change. Dependency files handle
# source/header changes between runs, so unchanged probe iterations do not recompile the core.
{
    printf '%s\n' "${FLAGS[@]}" "${INC[@]}"
    clang++ --version | head -n 1
} > "$BUILD/compile.signature.new"
COMPILE_FORCE=0
if ! cmp -s "$BUILD/compile.signature.new" "$BUILD/compile.signature"; then
    COMPILE_FORCE=1
    mv "$BUILD/compile.signature.new" "$BUILD/compile.signature"
else
    rm "$BUILD/compile.signature.new"
fi

JOBS="${GOW3_RECOMP_JOBS:-4}"
if ! [[ "$JOBS" =~ ^[1-8]$ ]]; then
    echo "[verify] GOW3_RECOMP_JOBS must be between 1 and 8" >&2
    exit 2
fi
echo "[verify] checking $(echo "$SOURCES" | wc -l | tr -d ' ') units (incremental, max $JOBS workers)"
pids=()
for src in $SOURCES; do
    while [ "$(jobs -rp | wc -l)" -ge "$JOBS" ]; do
        sleep 0.2
    done
    compile_unit "$src" &
    pids+=("$!")
done
status=0
for pid in "${pids[@]}"; do
    wait "$pid" || status=1
done
if [ "$status" -ne 0 ]; then
    echo "[verify] compile failed" >&2
    exit 1
fi

echo "[verify] linking $BUILD/recomp_probe"
find "$BUILD/obj" -name '*.o' | sort | xargs clang++ -o "$BUILD/recomp_probe" \
    -L/opt/homebrew/lib -lfmt -lspirv-cross-msl -lspirv-cross-core -lspirv-cross-glsl

echo "[verify] translating captured draw from $CAPTURE"
"$BUILD/recomp_probe" "$CAPTURE" "$BUILD/out"

echo "[verify] validating emitted SPIR-V for Vulkan 1.3"
for stage in vs ps; do
    spirv-val --target-env vulkan1.3 "$BUILD/out/$stage.spv"
    echo "[verify] $stage.spv structural Vulkan validation OK"
done

echo "[verify] compiling emitted MSL with the Metal compiler"
for stage in vs ps; do
    xcrun -sdk macosx metal -std=macos-metal2.3 -c "$BUILD/out/$stage.metal" \
        -o "$BUILD/out/$stage.air"
    echo "[verify] $stage.metal -> $stage.air OK"
done

if [ "$#" -eq 3 ]; then
    REPORT="$3"
    mkdir -p "$(dirname "$REPORT")"
    cp "$BUILD/out/resource_validation.json" "$REPORT"
    echo "[verify] VS resource validation report -> $REPORT"
fi
