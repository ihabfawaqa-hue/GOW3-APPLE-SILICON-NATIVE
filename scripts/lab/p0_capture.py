#!/usr/bin/env python3
"""Run a bounded, isolated P0 scene capture and record its exact inputs.

The scene trigger uses recent draw counts as a *candidate* signal. Confirm the
captured framebuffer and pass trace before treating a run as a matched scene.
"""
from __future__ import annotations

import argparse
from collections import deque
import datetime
import hashlib
import json
import os
import platform
from pathlib import Path
import statistics
import subprocess
import sys
import time

REPO = Path(__file__).resolve().parents[2]
ROOT = Path.home() / "Library/Application Support/GOW3Lab/p0"
DEFAULT_LIB = Path("/tmp/gow3gpu-arm64-dense-range-build/libgow3gpu.dylib")
DEFAULT_ICD = Path("/tmp/mesa-kosmickrisp-install312/share/vulkan/icd.d/kosmickrisp_mesa_icd.aarch64.json")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def clock_anchor() -> dict:
    """Sample both clock domains without assuming the offset is zero."""
    if not hasattr(time, "CLOCK_UPTIME_RAW"):
        return {"available": False}
    before = time.clock_gettime(time.CLOCK_MONOTONIC)
    uptime = time.clock_gettime(time.CLOCK_UPTIME_RAW)
    after = time.clock_gettime(time.CLOCK_MONOTONIC)
    return {"available": True, "monotonic": (before + after) / 2, "uptime_raw": uptime,
            "offset_seconds": (before + after) / 2 - uptime,
            "uncertainty_seconds": (after - before) / 2}


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=REPO, text=True, capture_output=True,
                          check=True).stdout.strip()


def qualifies(draws: deque, minimum: int) -> bool:
    return len(draws) == draws.maxlen and sum(d >= minimum for d in draws) >= (len(draws) * 4 + 4) // 5


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mode", choices=("baseline", "passes", "shaders", "census"), default="baseline")
    p.add_argument("--seconds", type=int, default=260, help="Bounded run length (1–300 s)")
    p.add_argument("--library", type=Path, default=DEFAULT_LIB)
    p.add_argument("--icd", type=Path, default=DEFAULT_ICD)
    p.add_argument("--binary", type=Path, default=REPO / "ps4_app")
    p.add_argument("--resolution", help="GOW3_RENDER_RES override, e.g. 1280x720")
    p.add_argument("--minimum-draws", type=int, default=1500)
    p.add_argument("--window", type=int, default=30)
    p.add_argument("--output", type=Path, help="New directory for this run; default is under GOW3Lab/p0")
    args = p.parse_args()
    if not 1 <= args.seconds <= 300 or args.window < 2 or args.minimum_draws < 1:
        p.error("seconds must be 1–300, window >= 2, and minimum draws >= 1")
    for path in (args.library, args.icd, args.binary):
        if not path.is_file():
            p.error(f"required file is missing: {path}")

    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    out = (args.output or ROOT / f"{stamp}_{args.mode}").expanduser().resolve()
    out.mkdir(parents=True, exist_ok=False)
    runs = out / "runs"
    runs.mkdir()
    env = os.environ.copy()
    # The lab creates a new save directory within this run. Never inherit a live save path.
    for key in ("GOW3_LAB_SAVEDATA_DIR", "GOW3_RENDER_RES", "GOW3_GPU_PROFILE",
                "GOW3_METAL_PASS_LABELS", "GOW3_DIAGNOSTIC_PASS_SUBMIT", "GOW3_ATTACH_CENSUS",
                "MESA_KK_GPU_TIMES", "MESA_KK_MSL_DIR", "MESA_KK_CAPTURE_TRIGGER",
                "PS4_PAD_SCRIPT", "PS4_PAD_CTL", "PS4_PAD_CLOCK", "PS4_PAD_AUTOPRESS_UNTIL",
                "PS4_SAVEDATA_DIALOG_AUTO"):
        env.pop(key, None)
    env.update({"GOW3_LAB_RUNS": str(runs), "MTL_HUD_ENABLED": "1",
                "PS4_GOW3GPU_BACKEND": "gow3gpu-vulkan", "PS4_PAD_AUTOPRESS": "4000",
                "PS4_APP_BINARY": str(args.binary.resolve()),
                "PS4_GOW3GPU_LIBRARY": str(args.library.resolve()),
                "VK_DRIVER_FILES": str(args.icd.resolve()), "GOW3_FRAME_STATS": "1",
                "GOW3_BENCHMARK_CSV": str(out / "flips.csv")})
    if args.resolution:
        env["GOW3_RENDER_RES"] = args.resolution
    if args.mode in ("passes", "shaders"):
        env.update({"GOW3_METAL_PASS_LABELS": "1", "GOW3_DIAGNOSTIC_PASS_SUBMIT":
                    "2" if args.mode == "shaders" else "1", "MESA_KK_GPU_TIMES": str(out / "gpu.csv")})
    if args.mode == "census":
        env["GOW3_ATTACH_CENSUS"] = "1"

    diff = subprocess.run(["git", "diff", "--binary"], cwd=REPO, capture_output=True, check=True).stdout
    untracked = git("ls-files", "--others", "--exclude-standard").splitlines()
    untracked_hashes = {name: sha256(REPO / name) for name in untracked
                        if name.startswith("third_party/gow3gpu/") and (REPO / name).is_file()}
    config = {key: env[key] for key in ("MTL_HUD_ENABLED", "PS4_PAD_AUTOPRESS", "GOW3_FRAME_STATS",
              "GOW3_RENDER_RES", "GOW3_METAL_PASS_LABELS", "GOW3_DIAGNOSTIC_PASS_SUBMIT",
              "GOW3_ATTACH_CENSUS", "MESA_KK_GPU_TIMES", "GOW3_COPY_QOS", "PS4_THREAD_QOS",
              "GOW3_PREP_WORKERS", "PS4_VIDEODEC_THREADS", "PS4_AUDIO_PACING", "GOW3_VBLANK_HZ",
              "GOW3_FPS_LIMIT", "GOW3_PIPELINE_CACHE") if key in env}
    icd_data = json.loads(args.icd.read_text())
    driver = Path(icd_data["ICD"]["library_path"]).expanduser()
    if not driver.is_absolute():
        driver = (args.icd.resolve().parent / driver).resolve()
    if not driver.is_file():
        p.error(f"ICD library is missing: {driver}")
    hardware = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string", "hw.memsize"],
                              text=True, capture_output=True, check=False).stdout.splitlines()
    info = {"revision": git("rev-parse", "HEAD"), "branch": git("branch", "--show-current"),
            "status": git("status", "--short"), "tracked_diff_sha256": hashlib.sha256(diff).hexdigest(),
            "untracked_gpu_source_sha256": untracked_hashes, "mode": args.mode, "seconds": args.seconds,
            "resolution": args.resolution, "config": config, "library": str(args.library.resolve()),
            "library_sha256": sha256(args.library), "icd": str(args.icd.resolve()),
            "icd_sha256": sha256(args.icd), "driver": str(driver), "driver_sha256": sha256(driver),
            "app": str(args.binary.resolve()), "app_sha256": sha256(args.binary),
            "capture_script_sha256": sha256(Path(__file__)), "platform": platform.platform(),
            "hardware": hardware, "load_before": os.getloadavg(),
            "clock_before": clock_anchor(), "scene": None}
    (out / "metadata.json").write_text(json.dumps(info, indent=2) + "\n")
    command = [sys.executable, str(REPO / "scripts/lab/iterate.py"), "--mode", "smoke", "--skip-build",
               "--runtime-seconds", str(args.seconds), "--screenshot-every", "240", "--max-log-mb", "64",
               "--max-capture-mb", "768", "--frame-dump-every", "1000000", "--frame-dump-max", "3",
               "--pass-capture-every", "1000000", "--pass-capture-max", "3"]
    print(f"P0 capture: {out} ({args.mode}, max {args.seconds}s; Metal HUD on)", flush=True)
    samples = deque(maxlen=args.window)
    previous = None
    scene = None
    csv_file = None
    try:
        with (out / "runner.log").open("w") as log:
            proc = subprocess.Popen(command, cwd=REPO, env=env, stdout=log, stderr=subprocess.STDOUT)
            while proc.poll() is None:
                if csv_file is None and (out / "flips.csv").exists():
                    csv_file = (out / "flips.csv").open()
                if csv_file:
                    while True:
                        pos = csv_file.tell()
                        line = csv_file.readline()
                        if not line or not line.endswith("\n"):
                            csv_file.seek(pos)
                            break
                        columns = line.rstrip("\n").split(",")
                        if len(columns) < 4 or not columns[0].isdigit():
                            continue
                        flip, ns, draws = int(columns[0]), int(columns[1]), int(columns[3])
                        if previous and ns > previous[1] and draws >= previous[2]:
                            samples.append(draws - previous[2])
                        previous = (flip, ns, draws)
                        if not scene and qualifies(samples, args.minimum_draws):
                            dirs = list(runs.glob("run_*"))
                            if dirs:
                                run_dir = max(dirs, key=lambda x: x.stat().st_mtime_ns)
                                (run_dir / "candidate-pass-trace.trigger").touch()
                                (run_dir / "candidate-frame-dump.trigger").touch()
                                scene = {"flip": flip, "time_ns": ns, "median_draws": statistics.median(samples),
                                         "window": len(samples), "run_dir": str(run_dir)}
                                print(f"P0 candidate scene at flip {flip}, median {scene['median_draws']:.0f} draws; capture triggered", flush=True)
                time.sleep(0.5)
            code = proc.wait()
    except KeyboardInterrupt:
        proc.send_signal(2)
        proc.wait()
        raise
    finally:
        if csv_file:
            csv_file.close()
        info.update({"clock_after": clock_anchor(), "scene": scene,
                     "runner_exit": proc.returncode if 'proc' in locals() else None})
        (out / "metadata.json").write_text(json.dumps(info, indent=2) + "\n")
    print(f"P0 capture finished: exit {code}; candidate scene {'found' if scene else 'not found'}; {out}", flush=True)
    return 0 if code == 0 and scene else 1


if __name__ == "__main__":
    raise SystemExit(main())
