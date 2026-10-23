#!/usr/bin/env python3
"""Validate a bounded draw capture and emit its exact shader inputs for recomp_probe."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys


def fail(message: str) -> None:
    raise ValueError(message)


def address(value: object, field: str) -> int:
    if not isinstance(value, str):
        fail(f"{field} must be a hexadecimal string")
    try:
        parsed = int(value, 0)
    except ValueError:
        fail(f"{field} is not a valid integer address: {value!r}")
    if not 0 <= parsed <= 0xFFFFFFFFFFFFFFFF:
        fail(f"{field} is outside the 64-bit guest address space")
    return parsed


def user_data(manifest: dict, field: str) -> list[int]:
    values = manifest.get(field)
    if not isinstance(values, list) or len(values) != 16:
        fail(f"{field} must contain exactly 16 DWORDs")
    if any(not isinstance(value, int) or not 0 <= value <= 0xFFFFFFFF for value in values):
        fail(f"{field} contains a value outside uint32")
    return values


def verify_blob(capture: Path, blob_manifest: dict[str, dict], filename: str,
                saved_bytes: object) -> None:
    if not isinstance(saved_bytes, int) or saved_bytes < 0:
        fail(f"{filename} has an invalid saved byte count")
    blob = capture / filename
    if not blob.is_file():
        fail(f"capture is missing {filename}")
    actual = blob.stat().st_size
    if actual != saved_bytes:
        fail(f"{filename} size mismatch: manifest={saved_bytes} actual={actual}")
    entry = blob_manifest.get(filename)
    if not entry:
        fail(f"capture hash manifest is missing {filename}")
    if entry.get("bytes") != actual:
        fail(f"{filename} content-manifest byte count mismatch")
    digest = hashlib.sha256(blob.read_bytes()).hexdigest()
    if entry.get("sha256") != digest:
        fail(f"{filename} SHA-256 mismatch")


def generate(capture: Path, output: Path) -> None:
    manifest_path = capture / "draw_largest.json"
    if not manifest_path.is_file():
        fail(f"capture is missing {manifest_path.name}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("replay_status") not in ("NOT_REPLAYED_CAPTURE_ONLY", "NOT_REPLAYED"):
        fail("capture manifest does not describe an unreplayed draw snapshot")

    shaders = manifest.get("shaders")
    fetch = manifest.get("fetch_shader")
    descriptors = manifest.get("vertex_descriptor_table")
    if not all(isinstance(item, dict) for item in (shaders, fetch, descriptors)):
        fail("capture is missing shader/fetch/descriptor objects")

    hash_manifest_path = capture / "manifest.json"
    if not hash_manifest_path.is_file():
        fail("capture is missing manifest.json with content hashes")
    hash_manifest = json.loads(hash_manifest_path.read_text(encoding="utf-8"))
    file_entries = hash_manifest.get("files")
    if not isinstance(file_entries, list):
        fail("manifest.json has no file hash list")
    blob_manifest = {
        item.get("file"): item for item in file_entries
        if isinstance(item, dict) and isinstance(item.get("file"), str)
    }

    values = {
        "vs_code_addr": address(shaders.get("vs_address"), "shaders.vs_address"),
        "ps_code_addr": address(shaders.get("ps_address"), "shaders.ps_address"),
        "fetch_addr": address(fetch.get("address"), "fetch_shader.address"),
        "descriptor_addr": address(descriptors.get("address"), "vertex_descriptor_table.address"),
        "vs_user_data": user_data(manifest, "vs_user_data"),
        "ps_user_data": user_data(manifest, "ps_user_data"),
    }
    verify_blob(capture, blob_manifest, "draw_largest_vs.bin", shaders.get("vs_saved_bytes"))
    verify_blob(capture, blob_manifest, "draw_largest_ps.bin", shaders.get("ps_saved_bytes"))
    verify_blob(capture, blob_manifest, "draw_largest_fetch.bin", fetch.get("saved_bytes"))
    verify_blob(capture, blob_manifest, "draw_largest_vertex_descriptors.bin",
                descriptors.get("saved_bytes"))
    for filename in ("draw_largest_vs.bin", "draw_largest_ps.bin"):
        if (capture / filename).stat().st_size % 4:
            fail(f"{filename} size is not DWORD aligned")

    def array(name: str, data: list[int]) -> str:
        words = ", ".join(f"0x{word:08x}u" for word in data)
        return f"inline constexpr std::array<u32, 16> {name}{{{words}}};"

    text = "\n".join(
        [
            "// Generated from draw_largest.json; do not edit.",
            "#pragma once",
            "#include <array>",
            '#include "common/types.h"',
            "namespace CaptureInputs {",
            f"inline constexpr u64 kVsCodeAddr = 0x{values['vs_code_addr']:x}ULL;",
            f"inline constexpr u64 kPsCodeAddr = 0x{values['ps_code_addr']:x}ULL;",
            f"inline constexpr u64 kFetchAddr = 0x{values['fetch_addr']:x}ULL;",
            f"inline constexpr u64 kDescriptorAddr = 0x{values['descriptor_addr']:x}ULL;",
            array("kVsUserData", values["vs_user_data"]),
            array("kPsUserData", values["ps_user_data"]),
            "} // namespace CaptureInputs",
            "",
        ]
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text, encoding="utf-8")


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("usage: generate_capture_header.py <capture-dir> <output-header>", file=sys.stderr)
        return 2
    try:
        generate(Path(argv[1]), Path(argv[2]))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"[capture-inputs] FAIL: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
