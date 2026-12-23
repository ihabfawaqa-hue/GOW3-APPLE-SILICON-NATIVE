#!/usr/bin/env python3
"""Short attach-only Metal trace with guards on free disk and Instruments' hidden spool.

Never terminates the target app. A final .trace size limit alone is insufficient:
Instruments accumulates instruments*.ktrace in the per-user temporary directory.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET


def spool_sizes():
    result = {}
    for path in Path(tempfile.gettempdir()).glob("instruments*.ktrace"):
        try:
            result[str(path)] = path.stat().st_size
        except FileNotFoundError:
            pass
    return result


def gpu_trace_coverage(trace_path):
    """Return (event span seconds, interval rows) from the saved GPU interval table."""
    xpath = '/trace-toc/run[@number="1"]/data/table[@schema="metal-gpu-intervals"]'
    with tempfile.TemporaryDirectory(prefix="gow3-metal-check-") as temp_dir:
        xml_path = Path(temp_dir) / "gpu-intervals.xml"
        result = subprocess.run(
            ["xcrun", "xctrace", "export", str(trace_path), "--xpath", xpath,
             "--output", str(xml_path)],
            check=False, capture_output=True, text=True, timeout=30,
        )
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or f"xctrace export exited {result.returncode}")
        root = ET.parse(xml_path).getroot()
        rows = root.findall(".//row")
        starts = []
        for row in rows:
            start = row.find("start-time")
            if start is None or start.text is None:
                continue
            try:
                starts.append(int(start.text.strip()))
            except ValueError:
                continue
        if not starts:
            return None, len(rows)
        return (max(starts) - min(starts)) / 1_000_000_000, len(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pid", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--duration-seconds", type=float, default=8)
    parser.add_argument("--startup-timeout-seconds", type=float, default=30,
                        help="Stop if Instruments does not signal that tracing has started")
    parser.add_argument("--min-free-gb", type=float, default=6)
    parser.add_argument("--max-spool-mb", type=float, default=512)
    parser.add_argument("--window-seconds", type=float,
                        help="Keep only this trailing event window in the trace (defaults to duration)")
    args = parser.parse_args()
    if (not 1 <= args.duration_seconds <= 30 or not 5 <= args.startup_timeout_seconds <= 60
            or args.min_free_gb < 2 or args.max_spool_mb < 64):
        parser.error("Duration must be 1–30 s, startup timeout 5–60 s, reserve at least 2 GiB, spool budget at least 64 MiB")
    window_seconds = args.window_seconds if args.window_seconds is not None else args.duration_seconds
    if not 1 <= window_seconds <= args.duration_seconds:
        parser.error("Window must be at least 1 s and no longer than the recording duration")
    output = args.output.expanduser().resolve()
    if output.suffix != ".trace" or output.exists():
        parser.error("Output must be a new .trace path")
    os.kill(args.pid, 0)
    output.parent.mkdir(parents=True, exist_ok=True)
    temp_path = Path(tempfile.gettempdir())
    reserve = args.min_free_gb * 1024**3
    if min(shutil.disk_usage(output.parent).free, shutil.disk_usage(temp_path).free) < reserve:
        parser.error("Insufficient free disk space for the requested reserve")
    before = spool_sizes()
    started = time.monotonic()
    reason = None
    stopped_at = None
    peak_growth = 0
    finalize_guard = None
    capture_started_at = None
    spool_budget = args.max_spool_mb * 1024**2
    finalize_spool_limit = spool_budget + max(64 * 1024**2, spool_budget // 4)
    notify_name = f"com.gow3.record-metal.{args.pid}.{os.getpid()}.{time.time_ns()}"
    notifyutil = shutil.which("notifyutil")
    if not notifyutil:
        parser.error("notifyutil is required to measure the actual xctrace start time")
    command = ["xcrun", "xctrace", "record", "--template", "Metal System Trace",
               "--attach", str(args.pid), "--notify-tracing-started", notify_name,
               "--window", f"{round(window_seconds * 1000)}ms",
               "--output", str(output), "--no-prompt"]
    notifier = subprocess.Popen([notifyutil, "-1", notify_name],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    proc = None
    try:
        with output.with_suffix(".recording.log").open("w") as log:
            proc = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
            try:
                while proc.poll() is None:
                    now = time.monotonic()
                    growth = sum(max(0, size - before.get(path, 0))
                                 for path, size in spool_sizes().items())
                    peak_growth = max(peak_growth, growth)
                    free = min(shutil.disk_usage(output.parent).free,
                               shutil.disk_usage(temp_path).free)
                    if stopped_at is None:
                        if free < reserve:
                            reason = "disk_reserve"
                        elif growth > spool_budget:
                            reason = "spool_budget"
                        elif capture_started_at is None:
                            if notifier.poll() == 0:
                                capture_started_at = now
                            elif now - started > args.startup_timeout_seconds:
                                reason = "startup_watchdog"
                        elif now - capture_started_at >= args.duration_seconds:
                            reason = "time_limit"
                        if reason is not None:
                            proc.send_signal(signal.SIGINT)
                            stopped_at = now
                    else:
                        if free < reserve:
                            finalize_guard = "disk_reserve_during_finalize"
                        elif growth > finalize_spool_limit:
                            finalize_guard = "spool_hard_limit_during_finalize"
                        if finalize_guard:
                            proc.kill()
                            proc.wait(timeout=10)
                            break
                        if now - stopped_at > 25:
                            proc.terminate()
                            try:
                                proc.wait(timeout=5)
                            except subprocess.TimeoutExpired:
                                proc.kill()
                                proc.wait(timeout=5)
                            break
                    time.sleep(0.25)
            except BaseException:
                if proc.poll() is None:
                    proc.send_signal(signal.SIGINT)
                    stopped_at = time.monotonic()
                    while proc.poll() is None:
                        growth = sum(max(0, size - before.get(path, 0))
                                     for path, size in spool_sizes().items())
                        free = min(shutil.disk_usage(output.parent).free,
                                   shutil.disk_usage(temp_path).free)
                        if free < reserve or growth > finalize_spool_limit:
                            proc.kill()
                            break
                        if time.monotonic() - stopped_at > 25:
                            proc.terminate()
                            try:
                                proc.wait(timeout=5)
                            except subprocess.TimeoutExpired:
                                proc.kill()
                            break
                        time.sleep(0.25)
                    if proc.poll() is None:
                        proc.kill()
                    proc.wait()
                raise
    finally:
        if notifier.poll() is None:
            notifier.terminate()
            try:
                notifier.wait(timeout=1)
            except subprocess.TimeoutExpired:
                notifier.kill()
                notifier.wait()
    if proc is None:
        parser.error("xctrace failed to start")
    if reason is None:
        reason = "xctrace_exit_before_start" if capture_started_at is None else "xctrace_exit"
    report = {"target_pid": args.pid, "returncode": proc.returncode, "stop_reason": reason,
              "elapsed_seconds": time.monotonic() - started, "peak_spool_growth_bytes": peak_growth,
              "window_seconds": window_seconds, "duration_seconds": args.duration_seconds,
              "startup_timeout_seconds": args.startup_timeout_seconds,
              "tracing_started_notification_after_seconds": (capture_started_at - started)
                  if capture_started_at is not None else None,
              "max_spool_mb": args.max_spool_mb,
              "finalize_guard": finalize_guard,
              "output": str(output), "spool_directory": str(temp_path),
              "note": "The target app was left running. GPU interval coverage is checked; use xctrace export --toc to inspect other tables."}
    trace_coverage_ok = None
    try:
        report["gpu_interval_event_span_seconds"], report["gpu_interval_row_count"] = gpu_trace_coverage(output)
        span = report["gpu_interval_event_span_seconds"]
        trace_coverage_ok = span is not None and span >= args.duration_seconds * 0.75
        report["trace_coverage_ok"] = trace_coverage_ok
    except (OSError, RuntimeError, subprocess.TimeoutExpired, ET.ParseError) as error:
        report["trace_coverage_error"] = str(error)
    output.with_suffix(".recording.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    return 0 if proc.returncode == 0 and trace_coverage_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
