#!/usr/bin/env python3
"""Run one captured, fully-resourced draw through the translated MSL shaders.

This is a diagnostic Metal execution of one draw, not a replay of the game's complete
Vulkan render state or a correctness oracle. Captured blobs and outputs stay local.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib


ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "scripts/lab/captured_draw_metal_replay.mm"
ANALYZER = ROOT / "scripts/lab/analyze_capture_geometry.py"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_capture_blob(capture: Path, entries: dict[str, dict[str, object]], name: object) -> Path:
    if not isinstance(name, str) or Path(name).name != name:
        raise ValueError(f"invalid capture blob name: {name!r}")
    entry = entries.get(name)
    path = capture / name
    if not isinstance(entry, dict) or not path.is_file():
        raise ValueError(f"capture manifest or blob is missing {name}")
    size = path.stat().st_size
    if size > 8 * 1024 * 1024 or entry.get("bytes") != size:
        raise ValueError(f"capture blob size is invalid for {name}")
    if entry.get("sha256") != sha256(path):
        raise ValueError(f"capture blob SHA-256 mismatch for {name}")
    return path


def png_chunk(kind: bytes, payload: bytes) -> bytes:
    return (struct.pack(">I", len(payload)) + kind + payload +
            struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF))


def write_png(path: Path, rgba_path: Path, width: int, height: int) -> None:
    row_bytes = width * 4
    raw = rgba_path.read_bytes()
    if len(raw) != row_bytes * height:
        raise ValueError("Metal readback size does not match image dimensions")
    scanlines = b"".join(b"\x00" + raw[y * row_bytes:(y + 1) * row_bytes]
                          for y in range(height))
    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    image = (b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", header) +
             png_chunk(b"IDAT", zlib.compress(scanlines, level=6)) +
             png_chunk(b"IEND", b""))
    path.write_bytes(image)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path, help="local gpu-captures directory")
    parser.add_argument("shader_dir", type=Path, help="directory containing verified vs.metal and ps.metal")
    parser.add_argument("output", type=Path, help="local output directory for diagnostic replay artifacts")
    parser.add_argument("--runs", type=int, choices=(1, 2), default=2,
                        help="repeat the identical draw once to check readback determinism (default: 2)")
    args = parser.parse_args()
    capture = args.capture.expanduser().resolve()
    shader_dir = args.shader_dir.expanduser().resolve()
    output = args.output.expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)

    for name in ("draw_largest.json", "draw_largest_inputs.json", "manifest.json",
                 "draw_largest_vertex.bin", "draw_largest_index.bin", "resource-validation.json"):
        if not (capture / name).is_file():
            parser.error(f"capture is missing {name}")
    for name in ("vs.metal", "ps.metal", "vs.spv", "ps.spv"):
        if not (shader_dir / name).is_file():
            parser.error(f"shader directory is missing {name}; run verify_probe.sh first")

    capture_manifest = json.loads((capture / "manifest.json").read_text(encoding="utf-8"))
    manifest_files = capture_manifest.get("files")
    if not isinstance(manifest_files, list):
        parser.error("capture manifest has no bounded file hash list")
    manifest_entries = {
        item.get("file"): item for item in manifest_files
        if isinstance(item, dict) and isinstance(item.get("file"), str)
    }
    draw_manifest = json.loads((capture / "draw_largest.json").read_text(encoding="utf-8"))
    try:
        verify_capture_blob(capture, manifest_entries, "draw_largest.json")
        verify_capture_blob(capture, manifest_entries, "draw_largest_inputs.json")
        verify_capture_blob(capture, manifest_entries, "draw_largest_index.bin")
    except ValueError as exc:
        parser.error(str(exc))

    resource_report = json.loads((capture / "resource-validation.json").read_text(encoding="utf-8"))
    expected_resources = resource_report.get("recompiler_guest_resource_count")
    if (resource_report.get("status") != "PASS" or not isinstance(expected_resources, int) or
            expected_resources < 1 or
            resource_report.get("matched_resolved_buffer_count") != expected_resources):
        parser.error("pinned recompiler must match every guest VS buffer in the captured resolved-buffer set")
    recompiler_resources = resource_report.get("recompiler_resources", [])
    if len(recompiler_resources) != expected_resources:
        parser.error("resource validation report has an incomplete recompiler resource list")
    bindings = set()
    for resource in recompiler_resources:
        binding = resource.get("shader_binding")
        if (not resource.get("resolved_capture_complete") or
                not resource.get("resolved_capture_matches") or
                not isinstance(binding, int) or binding < 0 or binding in bindings):
            parser.error("captured VS resource binding or byte range is incomplete/ambiguous")
        bindings.add(binding)

    inputs = json.loads((capture / "draw_largest_inputs.json").read_text(encoding="utf-8"))
    vertex_inputs = inputs.get("resolved_vertex_inputs", {})
    captured_vertex_inputs = vertex_inputs.get("inputs", [])
    if (inputs.get("capture_update") != draw_manifest.get("capture_update") or
            inputs.get("shader_address") != draw_manifest.get("shaders", {}).get("vs_address") or
            vertex_inputs.get("status") != "CAPTURED" or not captured_vertex_inputs or
            any(not item.get("complete") or not item.get("file") for item in captured_vertex_inputs)):
        parser.error("capture lacks complete, draw-matched resolved V# vertex inputs")
    resolved_buffers = inputs.get("resolved_buffers", [])
    if not isinstance(resolved_buffers, list):
        parser.error("capture resolved-buffer set is malformed")
    try:
        for item in captured_vertex_inputs:
            verify_capture_blob(capture, manifest_entries, item.get("file"))
        for item in resolved_buffers:
            if not item.get("guest_memory") or item.get("file") is None:
                parser.error("replay currently requires every VS buffer to be a captured guest-memory range")
            verify_capture_blob(capture, manifest_entries, item.get("file"))
    except ValueError as exc:
        parser.error(str(exc))

    geometry_report_path = output / "geometry-inputs.json"
    geometry = subprocess.run(
        [sys.executable, str(ANALYZER), str(capture), "--output", str(geometry_report_path)],
        check=False, capture_output=True, text=True,
    )
    if geometry.returncode != 0:
        sys.stderr.write(geometry.stderr or geometry.stdout)
        return geometry.returncode
    geometry_report = json.loads(geometry_report_path.read_text(encoding="utf-8"))
    if (geometry_report.get("status") != "PASS" or
            not geometry_report.get("vs_buffer_resource_bytes_complete") or
            not geometry_report.get("draw", {}).get("triangle_list_count")):
        print("captured-draw-replay: input audit is incomplete", file=sys.stderr)
        return 1

    with tempfile.TemporaryDirectory(prefix="gow3-draw-replay-") as temporary:
        temporary_path = Path(temporary)
        binary = temporary_path / "captured_draw_metal_replay"
        compile_result = subprocess.run(
            ["xcrun", "--sdk", "macosx", "clang++", "-std=c++20", "-fobjc-arc",
             "-arch", "arm64", "-mmacosx-version-min=13.0", "-O2", str(SOURCE),
             "-framework", "Foundation", "-framework", "Metal", "-o", str(binary)],
            check=False,
        )
        if compile_result.returncode != 0:
            return compile_result.returncode
        execution_dirs = [temporary_path / f"execution_{index + 1}" for index in range(args.runs)]
        for execution_dir in execution_dirs:
            execution_dir.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(geometry_report_path, execution_dir / "geometry-inputs.json")
            replay = subprocess.run(
                [str(binary), str(capture), str(shader_dir), str(execution_dir)],
                check=False, timeout=60,
            )
            if replay.returncode != 0:
                return replay.returncode

        run_hashes = [sha256(path / "captured_draw.rgba") for path in execution_dirs]
        result = json.loads((execution_dirs[0] / "replay.json").read_text(encoding="utf-8"))
        shutil.copyfile(execution_dirs[0] / "captured_draw.rgba", output / "captured_draw.rgba")
        shutil.copyfile(execution_dirs[0] / "replay.json", output / "replay.json")

    result_path = output / "replay.json"
    width, height = result["width"], result["height"]
    rgba_path = output / "captured_draw.rgba"
    png_path = output / "captured_draw.png"
    write_png(png_path, rgba_path, width, height)
    shader_archive = output / "shaders"
    shader_archive.mkdir(exist_ok=True)
    for name in ("vs.metal", "ps.metal", "vs.spv", "ps.spv"):
        shutil.copyfile(shader_dir / name, shader_archive / name)
    shutil.copyfile(capture / "resource-validation.json", output / "resource-validation.json")
    draw_path = capture / "draw_largest.json"
    revision = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"],
                              check=True, capture_output=True, text=True).stdout.strip()
    result["artifact_provenance"] = {
        "capture_manifest_sha256": sha256(capture / "manifest.json"),
        "draw_manifest_sha256": sha256(draw_path),
        "vertex_shader_msl_sha256": sha256(shader_dir / "vs.metal"),
        "fragment_shader_msl_sha256": sha256(shader_dir / "ps.metal"),
        "resource_validation_sha256": sha256(capture / "resource-validation.json"),
        "replay_tool_source_sha256": sha256(SOURCE),
        "git_revision": revision,
        "shader_artifacts": {name: sha256(shader_archive / name)
                              for name in ("vs.metal", "ps.metal", "vs.spv", "ps.spv")},
        "rgba_sha256": sha256(rgba_path),
        "png_sha256": sha256(png_path),
    }
    deterministic = len(run_hashes) == 2 and run_hashes[0] == run_hashes[1]
    result["same_input_determinism"] = {
        "status": "PASS" if deterministic else ("NOT_TESTED" if args.runs == 1 else "FAIL"),
        "run_count": args.runs,
        "rgba_sha256": run_hashes,
    }
    result["comparison_status"] = "IDENTICAL_SAME_INPUT_READBACKS" if deterministic else "NOT_ESTABLISHED"
    result["correctness_status"] = "NOT_ESTABLISHED"
    result["replay_build"] = "native arm64 Metal command-line tool"
    result_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"captured-draw-replay: {result['status']}; determinism={result['same_input_determinism']['status']}; "
          f"{result['nonclear_pixel_count']} non-clear pixels; "
          f"comparison={result['comparison_status']}; image={png_path}")
    return 1 if args.runs == 2 and not deterministic else 0


if __name__ == "__main__":
    raise SystemExit(main())
