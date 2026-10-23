#!/usr/bin/env python3
"""Combined run log retains both streams with explicit boundaries."""

from pathlib import Path
import sys
import tempfile

LAB_DIR = Path(__file__).resolve().parents[1] / "scripts" / "lab"
sys.path.insert(0, str(LAB_DIR))
from run_iteration import write_combined_runtime_log  # noqa: E402


def test_combined_runtime_log():
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "runtime.log"
        write_combined_runtime_log(path, "out one\nout two\n", "err one\n")
        assert path.read_text(encoding="utf-8") == (
            "=== stdout.log ===\nout one\nout two\n\n"
            "=== stderr.log ===\nerr one\n"
        )


if __name__ == "__main__":
    test_combined_runtime_log()
    print("PASS: combined runtime log preserves stdout and stderr boundaries")
