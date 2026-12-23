#!/bin/bash
set -euo pipefail
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
test_dir="$(mktemp -d "${TMPDIR:-/tmp}/gow3-audio-dump.XXXXXX")"
trap 'rm -rf "$test_dir"' EXIT
clang -std=c11 -O2 -ffunction-sections -fdata-sections \
  -I"$REPO/runtime/core" "$REPO/tests/test_audio_dump.c" \
  -Wl,-dead_strip -framework AudioToolbox -lpthread -lm -o "$test_dir/audio-dump-test"
"$test_dir/audio-dump-test"
