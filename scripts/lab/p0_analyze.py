#!/usr/bin/env python3
"""Summarize Metal commit intervals during selected guest flip intervals.

Results are time-window correlations, not proof that a commit belongs to a
particular guest flip or contains exactly one render pass. Pass-splitting
diagnostics change the workload and require a separate baseline comparison.
"""
from __future__ import annotations

import argparse
from bisect import bisect_right
from collections import Counter
import csv
import json
import math
from pathlib import Path
import statistics


def selected_flips(rows, low, high, last):
    selected = []
    for prev, cur in zip(rows, rows[1:]):
        start, end = int(prev["time_ns"]) / 1e9, int(cur["time_ns"]) / 1e9
        draws = int(cur["draws"]) - int(prev["draws"])
        if end > start and low <= draws <= high:
            selected.append((start, end, draws))
    return selected[-last:] if last else selected


def merge_intervals(intervals):
    result = []
    for start, end in sorted(intervals):
        if end <= start:
            continue
        if result and start <= result[-1][1]:
            result[-1] = (result[-1][0], max(result[-1][1], end))
        else:
            result.append((start, end))
    return result


def intersect_gpu(rows, windows, offset):
    """Clip each GPU interval to selected windows and compute their union."""
    ends = [end for _, end in windows]
    labels, events, clipped = Counter(), Counter(), []
    invalid = 0
    for start, end, label in rows:
        if not math.isfinite(start) or not math.isfinite(end) or start <= 0 or end <= start:
            invalid += 1
            continue
        start += offset
        end += offset
        index = bisect_right(ends, start)
        while index < len(windows) and windows[index][0] < end:
            left, right = max(start, windows[index][0]), min(end, windows[index][1])
            if right > left:
                labels[label or "(unnamed)"] += right - left
                events[label or "(unnamed)"] += 1
                clipped.append((left, right))
            index += 1
    return labels, events, sum(b - a for a, b in merge_intervals(clipped)), invalid


def percentile(values, p):
    values = sorted(values)
    return values[max(0, math.ceil(p * len(values)) - 1)]


def read_gpu(path):
    with path.open() as stream:
        for line in stream:
            parts = line.rstrip("\n").split(",", 2)
            if len(parts) != 3:
                continue
            try:
                yield float(parts[0]), float(parts[1]), parts[2]
            except ValueError:
                continue


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("capture", type=Path, help="P0 output directory containing metadata.json, flips.csv and gpu.csv")
    p.add_argument("--min-draws", type=int, default=1500)
    p.add_argument("--max-draws", type=int, default=2**31 - 1)
    p.add_argument("--last", type=int, default=300, help="Selected flips; 0 means all")
    p.add_argument("--scene-verified", action="store_true", help="Confirm the captured framebuffer is the intended scene")
    args = p.parse_args()
    if not args.scene_verified:
        p.error("inspect the captured framebuffer and pass trace, then pass --scene-verified")
    if args.min_draws < 0 or args.max_draws < args.min_draws or args.last < 0:
        p.error("invalid draw range or flip count")
    info = json.loads((args.capture / "metadata.json").read_text())
    anchors = [info.get("clock_before", {}), info.get("clock_after", {})]
    if not all(a.get("available") for a in anchors):
        p.error("both clock anchors are required to align Metal mach time with flip time")
    offsets = [a["offset_seconds"] for a in anchors]
    if abs(offsets[1] - offsets[0]) > 0.005:
        p.error("clock offset changed by more than 5 ms during the run; cannot align it safely")
    offset = sum(offsets) / 2
    with (args.capture / "flips.csv").open() as stream:
        frames = selected_flips(list(csv.DictReader(stream)), args.min_draws, args.max_draws, args.last)
    if not frames:
        p.error("no flip intervals match the draw range")
    windows = merge_intervals([(a, b) for a, b, _ in frames])
    labels, events, busy, invalid = intersect_gpu(read_gpu(args.capture / "gpu.csv"), windows, offset)
    if not labels:
        p.error("no GPU intervals overlap selected flips; check the clock anchors and capture")
    frame_ms = [(end - start) * 1000 for start, end, _ in frames]
    wall = sum(frame_ms) / 1000
    total = sum(labels.values())
    print(f"{len(frames)} selected flip intervals in {len(windows)} separate windows; "
          f"mean {statistics.mean(frame_ms):.2f} ms, {len(frames)/wall:.2f} FPS; "
          f"median {statistics.median(frame_ms):.2f}, p95 {percentile(frame_ms, .95):.2f}, "
          f"p99 {percentile(frame_ms, .99):.2f} ms")
    print(f"GPU commit overlap union {busy*1000/len(frames):.2f} ms/flip; "
          f"sum {total*1000/len(frames):.2f} ms/flip; invalid intervals {invalid}; "
          f"clock offset {offset:.6f}s")
    print("Time-window overlaps only: commits may span frames, include multiple operations, or overlap. "
          "Diagnostic pass splitting perturbs timings.")
    for label, duration in labels.most_common(10):
        print(f"{duration*1000/len(frames):7.3f} ms/flip  {100*duration/total:5.1f}% of summed intervals  "
              f"{events[label]:5d} overlaps  {label}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
