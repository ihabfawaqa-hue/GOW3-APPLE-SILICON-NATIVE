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
    resources = manifest.get("vs_buffer_resources", [])
    if not isinstance(resources, list):
        fail("vs_buffer_resources must be an array")
    verify_blob(capture, blob_manifest, "draw_largest_vs.bin", shaders.get("vs_saved_bytes"))
    verify_blob(capture, blob_manifest, "draw_largest_ps.bin", shaders.get("ps_saved_bytes"))
    verify_blob(capture, blob_manifest, "draw_largest_fetch.bin", fetch.get("saved_bytes"))
    verify_blob(capture, blob_manifest, "draw_largest_vertex_descriptors.bin",
                descriptors.get("saved_bytes"))
    for filename in ("draw_largest_vs.bin", "draw_largest_ps.bin"):
        if (capture / filename).stat().st_size % 4:
            fail(f"{filename} size is not DWORD aligned")

    decoded_resources: list[dict[str, int | str]] = []
    seen_slots: set[int] = set()
    for resource in resources:
        if not isinstance(resource, dict):
            fail("vs_buffer_resources entries must be objects")
        slot = resource.get("slot")
        if not isinstance(slot, int) or slot < 0 or slot > 3 or slot in seen_slots:
            fail(f"invalid or duplicate VS resource slot: {slot!r}")
        seen_slots.add(slot)
        if resource.get("user_data_dword") != slot * 4:
            fail(f"VS resource slot {slot} has an inconsistent user-data offset")
        raw_words = resource.get("descriptor_dwords")
        if not isinstance(raw_words, list) or len(raw_words) != 4:
            fail(f"VS resource slot {slot} must preserve four descriptor DWORDs")
        try:
            words = [int(word, 0) if isinstance(word, str) else -1 for word in raw_words]
        except ValueError:
            fail(f"VS resource slot {slot} contains an invalid descriptor DWORD")
        if any(not 0 <= word <= 0xFFFFFFFF for word in words):
            fail(f"VS resource slot {slot} contains a DWORD outside uint32")
        if values["vs_user_data"][slot * 4:slot * 4 + 4] != words:
            fail(f"VS resource slot {slot} descriptor does not match captured user data")

        address_value = ((words[1] & 0xFF) << 32) | words[0]
        stride = (words[1] >> 16) & 0x3FFF
        records = words[2]
        data_format = (words[3] >> 15) & 0xF
        number_format = (words[3] >> 12) & 0x7
        resource_type = (words[3] >> 30) & 0x3
        expected_fields = {
            "address": address_value,
            "stride": stride,
            "records": records,
            "data_format": data_format,
            "number_format": number_format,
        }
        for field, expected in expected_fields.items():
            actual = address(resource.get(field), f"VS resource slot {slot}.{field}") if field == "address" else resource.get(field)
            if actual != expected:
                fail(f"VS resource slot {slot} {field} disagrees with its raw descriptor")
        if resource_type != 0 or stride == 0 or records == 0:
            fail(f"VS resource slot {slot} is not a nonempty buffer descriptor")
        requested_bytes = stride * records
        if resource.get("requested_bytes") != requested_bytes:
            fail(f"VS resource slot {slot} byte range disagrees with stride/count")
        filename = resource.get("file")
        expected_filename = f"draw_largest_vs_buffer_slot{slot}.bin"
        if filename != expected_filename:
            fail(f"VS resource slot {slot} has an unexpected file name")
        saved_bytes = resource.get("saved_bytes")
        verify_blob(capture, blob_manifest, expected_filename, saved_bytes)
        if not isinstance(saved_bytes, int) or saved_bytes > requested_bytes:
            fail(f"VS resource slot {slot} has an invalid captured byte range")
        decoded_resources.append({
            "slot": slot,
            "address": address_value,
            "stride": stride,
            "records": records,
            "data_format": data_format,
            "number_format": number_format,
            "requested_bytes": requested_bytes,
            "saved_bytes": saved_bytes,
        })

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
            "struct VsBufferResource { u32 slot; u64 address; u32 stride; u32 records; u32 data_format; u32 number_format; u64 requested_bytes; u64 saved_bytes; };",
            f"inline constexpr u64 kVsCodeAddr = 0x{values['vs_code_addr']:x}ULL;",
            f"inline constexpr u64 kPsCodeAddr = 0x{values['ps_code_addr']:x}ULL;",
            f"inline constexpr u64 kFetchAddr = 0x{values['fetch_addr']:x}ULL;",
            f"inline constexpr u64 kDescriptorAddr = 0x{values['descriptor_addr']:x}ULL;",
            array("kVsUserData", values["vs_user_data"]),
            array("kPsUserData", values["ps_user_data"]),
            f"inline constexpr std::array<VsBufferResource, {len(decoded_resources)}> kVsBufferResources{{{{",
            *[
                "    {" + ", ".join([
                    f"{resource['slot']}u", f"0x{resource['address']:x}ULL",
                    f"{resource['stride']}u", f"{resource['records']}u",
                    f"{resource['data_format']}u", f"{resource['number_format']}u",
                    f"{resource['requested_bytes']}ULL", f"{resource['saved_bytes']}ULL",
                ]) + "},"
                for resource in decoded_resources
            ],
            "}};",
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
