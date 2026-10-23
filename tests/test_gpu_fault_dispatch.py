#!/usr/bin/env python3
"""Build and run the synthetic GPU-first host-fault dispatch contract."""

from pathlib import Path
import shutil
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    compiler = shutil.which("clang")
    if not compiler:
        raise SystemExit("clang is required for the GPU fault dispatch test")

    with tempfile.TemporaryDirectory(prefix="gow3-gpu-fault-") as temp_dir:
        binary = Path(temp_dir) / "gpu-fault-dispatch-test"
        command = [
            compiler,
            "-std=c11",
            "-I" + str(ROOT / "runtime/core"),
            "-I" + str(ROOT / "runtime/kernel/memory"),
            str(ROOT / "runtime/core/recomp_gpu_fault.c"),
            str(ROOT / "tests/gpu_fault_dispatch_test.c"),
            "-o",
            str(binary),
        ]
        built = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
        if built.returncode:
            raise SystemExit(built.stdout + built.stderr)
        run = subprocess.run([str(binary)], cwd=ROOT, capture_output=True, text=True)
        if run.returncode:
            raise SystemExit(run.stdout + run.stderr)
        print(run.stdout, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
