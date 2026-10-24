#!/usr/bin/env python3
"""Check machine-readable extraction of sampled GPU completion evidence."""

import importlib.util
from pathlib import Path
import sys


SCRIPT = Path(__file__).resolve().parents[1] / "run_iteration.py"
sys.path.insert(0, str(SCRIPT.parent))
SPEC = importlib.util.spec_from_file_location("gow3_run_iteration", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_completion_samples_are_not_inferred_from_draw_counts() -> None:
    metrics = MODULE.parse_log_metrics(
        "",
        "\n".join(
            [
                "[gpu-sync] EVENT_WRITE_EOP completed: source=DCB dst=0x10 data_sel=1 val=0x1 int_sel=2 total=1",
                "[gpu-sync] EVENT_WRITE_EOP completed: source=DCB dst=0x10 data_sel=4 val=0x2 int_sel=0 total=120",
            ]
        ),
    )
    assert metrics["gpu_synchronization_state"] == "EOP_COMPLETION_SAMPLED_NO_REJECTIONS"
    assert metrics["gpu_eop_completion_log_records"] == 2
    assert metrics["gpu_eop_last_reported_completion_total"] == 120
    assert metrics["gpu_eop_rejection_log_records"] == 0


def test_eop_failure_keeps_completion_sample_qualified() -> None:
    metrics = MODULE.parse_log_metrics(
        "",
        "[gpu-sync] EVENT_WRITE_EOP completed: source=DCB dst=0x10 data_sel=1 val=0x1 int_sel=2 total=1\n"
        "[gpu-sync] EOP rejected: reason=GDS memory store is unavailable source=DCB dst=0x20 data_sel=5 int_sel=0 total=1",
    )
    assert metrics["gpu_synchronization_state"] == "EOP_COMPLETION_SAMPLED_WITH_FAILURES"
    assert metrics["gpu_eop_rejection_log_records"] == 1


if __name__ == "__main__":
    test_completion_samples_are_not_inferred_from_draw_counts()
    test_eop_failure_keeps_completion_sample_qualified()
    print("gpu-sync-log-tests: 2 passed")
