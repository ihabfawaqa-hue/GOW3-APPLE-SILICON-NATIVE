"""Summarize per-flip timing from bench_<tag>.csv files.

By default, selects flips above 1500 draws. Use ``--draws N`` to change that
threshold or ``--draw-range MIN:MAX`` to compare a bounded workload. Tags with
a trailing _N round suffix are pooled by the config name before it.
"""
import csv, re, statistics, sys
from pathlib import Path

S = Path(__file__).resolve().parent
args = sys.argv[1:]
threshold = 1500
draw_range = None
if args[:1] == ["--draw-range"]:
    try:
        low, high = (int(value) for value in args[1].split(":"))
    except (IndexError, ValueError):
        sys.exit("usage: heavy_summary.py [--draw-range MIN:MAX | --draws N] tag [tag ...]")
    if low < 0 or high < low:
        sys.exit("draw range must be nonnegative and MIN <= MAX")
    draw_range = (low, high)
    args = args[2:]
elif args[:1] == ["--draws"]:
    threshold = int(args[1]); args = args[2:]
if not args:
    sys.exit("usage: heavy_summary.py [--draw-range MIN:MAX | --draws N] tag [tag ...]")
pools = {}
for tag in args:
    path = S / f"bench_{tag}.csv"
    if not path.exists():
        print(f"{tag}: no csv"); continue
    rows = list(csv.DictReader(open(path)))
    cfg = re.sub(r"_\d+$", "", tag)
    flips = []
    for p, c in zip(rows, rows[1:]):
        d = int(c["draws"]) - int(p["draws"])
        selected = low <= d <= high if draw_range else d > threshold
        if selected:
            flips.append(((int(c["time_ns"]) - int(p["time_ns"])) / 1e6, d,
                          (int(c["regmem_wait_ns"]) - int(p["regmem_wait_ns"])) / 1e6,
                          (int(c["submit_lock_ns"]) - int(p["submit_lock_ns"])) / 1e6))
    per_run = f"{len(flips)} heavy flips"
    if flips:
        ms = sorted(f[0] for f in flips)
        per_run += f", mean {sum(ms)/len(ms):.1f} ms = {1000*len(ms)/sum(ms):.1f} FPS"
    print(f"  {tag:10s} {per_run}")
    pools.setdefault(cfg, []).extend(flips)
print()
selection = (f"draws {low}–{high}/flip" if draw_range else f"> {threshold} draws/flip")
print(f"{selection}, pooled per configuration")
print(f"{'config':8s} {'flips':>6s} {'mean ms':>8s} {'FPS':>6s} {'median':>7s} {'p95':>6s} {'regmem ms':>10s} {'submit-lock ms':>15s} {'draws':>6s}")
for cfg, flips in pools.items():
    if not flips:
        print(f"{cfg:8s} no heavy flips"); continue
    ms = sorted(f[0] for f in flips); n = len(ms)
    print(f"{cfg:8s} {n:6d} {sum(ms)/n:8.1f} {1000*n/sum(ms):6.1f} {ms[n//2]:7.1f} {ms[min(n-1,int(.95*n))]:6.1f} "
          f"{sum(f[2] for f in flips)/n:10.2f} {sum(f[3] for f in flips)/n:15.2f} {sum(f[1] for f in flips)/n:6.0f}")
