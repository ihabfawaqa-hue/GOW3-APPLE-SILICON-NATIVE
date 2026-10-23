#!/usr/bin/env python3
"""Audit one captured indexed draw's guest index and vertex-fetch inputs.

This validates the captured input ranges and a narrow float3 position format. It does not
execute a vertex shader or claim that the draw produces correct screen-space geometry.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import struct
import sys
from typing import Any


ATTRIBUTE_FILES = {
    0: "draw_largest_attribute0.bin",
    1: "draw_largest_attribute1.bin",
    2: "draw_largest_attribute2.bin",
}
REQUIRED_FILES = [
    "draw_largest_dcb.bin",
    "draw_largest_index.bin",
    "draw_largest_vertex.bin",
    "draw_largest_vertex_descriptors.bin",
    *ATTRIBUTE_FILES.values(),
]
FORMAT_NAMES = {
    13: "Format32_32_32",
    10: "Format8_8_8_8",
    12: "Format16_16_16_16",
}
NUMBER_FORMAT_NAMES = {0: "Unorm", 5: "Sint", 7: "Float"}


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _hex_address(value: Any, field: str) -> int:
    _require(isinstance(value, str), f"{field} must be a hex string")
    try:
        result = int(value, 0)
    except ValueError as exc:
        raise ValueError(f"{field} is not a valid address") from exc
    _require(0 <= result <= 0xFFFFFFFFFFFFFFFF, f"{field} is outside uint64")
    return result


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read {path.name}: {exc}") from exc
    _require(isinstance(value, dict), f"{path.name} must contain a JSON object")
    return value


def _verified_blobs(capture: Path, hash_manifest: dict[str, Any]) -> dict[str, bytes]:
    entries = hash_manifest.get("files")
    _require(isinstance(entries, list), "manifest.json has no file hash list")
    by_name = {
        item.get("file"): item
        for item in entries
        if isinstance(item, dict) and isinstance(item.get("file"), str)
    }
    blobs: dict[str, bytes] = {}
    for name in REQUIRED_FILES:
        entry = by_name.get(name)
        _require(isinstance(entry, dict), f"manifest.json has no hash for {name}")
        path = capture / name
        _require(path.is_file(), f"capture is missing {name}")
        size = path.stat().st_size
        _require(size <= 8 * 1024 * 1024, f"{name} exceeds the capture-size bound")
        data = path.read_bytes()
        _require(entry.get("bytes") == size, f"{name} byte count does not match manifest.json")
        digest = hashlib.sha256(data).hexdigest()
        _require(entry.get("sha256") == digest, f"{name} SHA-256 does not match manifest.json")
        blobs[name] = data
    return blobs


def _decode_descriptor(raw: bytes, offset: int, index: int) -> dict[str, Any]:
    _require(offset >= 0 and offset + 16 <= len(raw),
             f"attribute {index} descriptor is outside the captured table")
    w0, w1, w2, w3 = struct.unpack_from("<4I", raw, offset)
    return {
        "address": ((w1 & 0xFF) << 32) | w0,
        "reserved_base_bits": (w1 >> 8) & 0xFF,
        "stride": (w1 >> 16) & 0x3FFF,
        "num_records": w2,
        "dst_select": [(w3 >> shift) & 0x7 for shift in (0, 3, 6, 9)],
        "number_format": (w3 >> 12) & 0x7,
        "data_format": (w3 >> 15) & 0xF,
        "element_size": (w3 >> 19) & 0x3,
        "index_stride": (w3 >> 21) & 0x3,
        "type": (w3 >> 30) & 0x3,
        "raw_data_format": (w3 >> 15) & 0x3F,
    }


def _draw_state_from_dcb(raw: bytes, dcb_info: dict[str, Any], draw_info: dict[str, Any],
                         draw_packet_words: Any) -> dict[str, int]:
    _require(len(raw) % 4 == 0, "captured DCB byte count is not DWORD aligned")
    words = struct.unpack(f"<{len(raw) // 4}I", raw)
    target = dcb_info.get("packet_offset_dwords")
    _require(isinstance(target, int) and 0 <= target < len(words),
             "DCB draw packet offset is outside the captured command buffer")
    expected_opcode = dcb_info.get("opcode")
    _require(expected_opcode == 0x27, "captured packet is not DRAW_INDEX_2")

    base_vertex: int | None = None
    pc = 0
    while pc < len(words):
        header = words[pc]
        packet_type = header >> 30
        if packet_type == 2:
            _require(pc != target, "selected draw offset points to a type-2 packet")
            pc += 1
            continue
        _require(packet_type == 3,
                 f"unsupported PM4 packet type {packet_type} before selected draw")
        opcode = (header >> 8) & 0xFF
        payload_count = ((header >> 16) & 0x3FFF) + 1
        end = pc + 1 + payload_count
        _require(end <= len(words), f"PM4 packet at DWORD {pc} exceeds captured DCB")
        payload = words[pc + 1:end]

        if pc == target:
            _require(opcode == expected_opcode,
                     f"DCB opcode at selected offset is {opcode:#x}, manifest says {expected_opcode:#x}")
            _require(opcode == 0x27 and payload_count >= 5,
                     "selected DRAW_INDEX_2 packet has an incomplete payload")
            _require(payload[3] == draw_info.get("index_count"),
                     "DRAW_INDEX_2 count disagrees with draw manifest")
            address = ((payload[2] & 0xFF) << 32) | (payload[1] & 0xFFFFFFFE)
            _require(address == _hex_address(draw_info.get("index_address"), "draw.index_address"),
                     "DRAW_INDEX_2 address disagrees with draw manifest")
            if isinstance(draw_packet_words, list):
                _require(list(payload) == draw_packet_words,
                         "DRAW_INDEX_2 payload disagrees with draw_packet_words")
            _require(base_vertex is not None,
                     "VGT_INDEX_OFFSET was not written in the captured DCB before this draw")
            return {"base_vertex": base_vertex, "packet_offset_dwords": pc}

        if opcode == 0x69 and payload_count >= 2:  # SET_CONTEXT_REG
            first_register = payload[0] & 0xFFFF
            for register_index, value in enumerate(payload[1:]):
                if first_register + register_index == 0x0102:  # CTX_REG_VGT_INDX_OFFSET
                    base_vertex = struct.unpack("<i", struct.pack("<I", value))[0]
        pc = end

    raise ValueError("selected draw packet offset was not found in captured DCB")


def analyze(capture: Path) -> dict[str, Any]:
    draw = _read_json(capture / "draw_largest.json")
    hashes = _read_json(capture / "manifest.json")
    _require(draw.get("replay_status") in ("NOT_REPLAYED_CAPTURE_ONLY", "NOT_REPLAYED"),
             "draw is not marked as an unreplayed capture")
    blobs = _verified_blobs(capture, hashes)

    draw_info = draw.get("draw")
    vb_info = draw.get("vertex_buffer")
    table_info = draw.get("vertex_descriptor_table")
    dcb_info = draw.get("dcb")
    attributes = draw.get("fetch_attributes")
    shader_resources = draw.get("vs_buffer_resources", [])
    _require(all(isinstance(v, dict) for v in (draw_info, vb_info, table_info, dcb_info)),
             "draw, vertex_buffer, vertex_descriptor_table, or dcb is missing")
    _require(isinstance(attributes, list), "fetch_attributes is missing")
    _require(isinstance(shader_resources, list), "vs_buffer_resources must be an array")

    hash_entries = hashes.get("files", [])
    hash_by_name = {item.get("file"): item for item in hash_entries if isinstance(item, dict)}
    vs_user_data = draw.get("vs_user_data")
    verified_shader_resources: list[dict[str, Any]] = []
    seen_resource_slots: set[int] = set()
    for resource in shader_resources:
        _require(isinstance(resource, dict), "vs_buffer_resources entries must be objects")
        slot = resource.get("slot")
        _require(isinstance(slot, int) and 0 <= slot <= 3 and slot not in seen_resource_slots,
                 f"unexpected or duplicate VS buffer slot {slot!r}")
        seen_resource_slots.add(slot)
        filename = resource.get("file")
        expected_filename = f"draw_largest_vs_buffer_slot{slot}.bin"
        _require(filename == expected_filename, f"VS buffer slot {slot} has an invalid file name")
        _require(isinstance(vs_user_data, list) and len(vs_user_data) == 16,
                 "capture is missing the 16 VS user-data DWORDs")
        descriptor_words = resource.get("descriptor_dwords")
        _require(isinstance(descriptor_words, list) and len(descriptor_words) == 4,
                 f"VS buffer slot {slot} has no four-DWORD descriptor")
        try:
            words = [int(value, 0) if isinstance(value, str) else -1 for value in descriptor_words]
        except ValueError as exc:
            raise ValueError(f"VS buffer slot {slot} has invalid descriptor DWORDs") from exc
        _require(vs_user_data[slot * 4:slot * 4 + 4] == words,
                 f"VS buffer slot {slot} descriptor disagrees with captured user data")
        address = ((words[1] & 0xFF) << 32) | words[0]
        stride = (words[1] >> 16) & 0x3FFF
        records = words[2]
        data_format = (words[3] >> 15) & 0xF
        number_format = (words[3] >> 12) & 0x7
        resource_type = (words[3] >> 30) & 0x3
        _require(resource_type == 0 and stride > 0 and records > 0,
                 f"VS buffer slot {slot} is not a nonempty buffer descriptor")
        requested_bytes = stride * records
        _require(resource.get("address") == f"0x{address:x}" and
                 resource.get("stride") == stride and resource.get("records") == records and
                 resource.get("data_format") == data_format and
                 resource.get("number_format") == number_format and
                 resource.get("requested_bytes") == requested_bytes,
                 f"VS buffer slot {slot} summary disagrees with the raw descriptor")
        saved_bytes = resource.get("saved_bytes")
        _require(isinstance(saved_bytes, int) and 0 <= saved_bytes <= requested_bytes,
                 f"VS buffer slot {slot} has an invalid captured byte range")
        blob = capture / expected_filename
        entry = hash_by_name.get(expected_filename)
        _require(blob.is_file() and entry is not None,
                 f"VS buffer slot {slot} capture or hash entry is missing")
        data = blob.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        _require(len(data) == saved_bytes and entry.get("bytes") == len(data) and
                 entry.get("sha256") == digest,
                 f"VS buffer slot {slot} size/hash does not match its capture manifest")
        blobs[expected_filename] = data
        verified_shader_resources.append({
            "slot": slot,
            "guest_address": f"0x{address:x}",
            "stride": stride,
            "records": records,
            "data_format": data_format,
            "number_format": number_format,
            "requested_bytes": requested_bytes,
            "saved_bytes": saved_bytes,
            "complete": saved_bytes == requested_bytes,
        })
    dcb_blob = blobs["draw_largest_dcb.bin"]
    _require(dcb_info.get("saved_bytes") == len(dcb_blob),
             "DCB saved byte count disagrees with the file")
    draw_state = _draw_state_from_dcb(dcb_blob, dcb_info, draw_info,
                                      draw.get("draw_packet_words"))

    descriptor_file = blobs["draw_largest_vertex_descriptors.bin"]
    table_bytes = table_info.get("saved_bytes")
    _require(isinstance(table_bytes, int) and table_bytes == len(descriptor_file),
             "vertex descriptor table size does not match its capture")

    decoded: list[dict[str, Any]] = []
    seen: set[int] = set()
    for item in attributes:
        _require(isinstance(item, dict), "fetch_attributes entries must be objects")
        index = item.get("index")
        _require(index in ATTRIBUTE_FILES and index not in seen,
                 f"unexpected or duplicate vertex attribute index {index!r}")
        seen.add(index)
        offset_dw = item.get("descriptor_offset_dwords")
        _require(isinstance(offset_dw, int) and offset_dw >= 0,
                 f"attribute {index} has invalid descriptor offset")
        descriptor = _decode_descriptor(descriptor_file, offset_dw * 4, index)
        expected = {
            "address": _hex_address(item.get("address"), f"attribute {index}.address"),
            "stride": item.get("stride"),
            "num_records": item.get("records"),
            "raw_data_format": item.get("data_format"),
            "number_format": item.get("number_format"),
        }
        for field, expected_value in expected.items():
            _require(descriptor[field] == expected_value,
                     f"attribute {index} descriptor {field}={descriptor[field]!r}, "
                     f"manifest says {expected_value!r}")
        _require(descriptor["reserved_base_bits"] == 0,
                 f"attribute {index} has nonzero reserved base bits")
        _require(descriptor["type"] == 0,
                 f"attribute {index} descriptor is not a buffer resource")
        _require(descriptor["element_size"] == 0,
                 f"attribute {index} uses an unhandled element-size override")
        _require(item.get("requested_bytes") == descriptor["stride"] * descriptor["num_records"],
                 f"attribute {index} requested byte range disagrees with stride/count")
        filename = ATTRIBUTE_FILES[index]
        _require(item.get("saved_bytes") == len(blobs[filename]),
                 f"attribute {index} saved byte count disagrees with the file")
        decoded.append({
            "index": index,
            "descriptor_offset_bytes": offset_dw * 4,
            "guest_address": f"0x{descriptor['address']:x}",
            "stride": descriptor["stride"],
            "records": descriptor["num_records"],
            "data_format": FORMAT_NAMES.get(descriptor["data_format"],
                                            f"Unknown({descriptor['data_format']})"),
            "number_format": NUMBER_FORMAT_NAMES.get(descriptor["number_format"],
                                                    f"Unknown({descriptor['number_format']})"),
            "element_size": descriptor["element_size"],
            "dst_select": descriptor["dst_select"],
            "captured_bytes": len(blobs[filename]),
        })
    _require(seen == set(ATTRIBUTE_FILES), "capture does not contain attributes 0, 1, and 2")

    position = next(attr for attr in decoded if attr["index"] == 0)
    # draw_largest_vertex.bin is an older dynamic-buffer hint from the Metal adapter. It is
    # independent of the V# descriptor table decoded above, so disagreement is diagnostic
    # evidence and must not invalidate the descriptor-backed position input audit.
    legacy_vertex_matches_position = (
        vb_info.get("address") == position["guest_address"] and
        vb_info.get("stride") == position["stride"] and
        vb_info.get("records") == position["records"] and
        blobs["draw_largest_vertex.bin"] == blobs[ATTRIBUTE_FILES[0]])

    # AmdGpu::IndexType in the pinned Liverpool definitions: Index16=0, Index32=1.
    # This is captured parser state; the selected DCB need not contain a new INDEX_TYPE packet.
    index_type = draw_info.get("index_type")
    index_width = {0: 2, 1: 4}.get(index_type)
    _require(index_width is not None, f"unsupported PS4 index type {index_type!r}")
    index_blob = blobs["draw_largest_index.bin"]
    index_count = draw_info.get("index_count")
    _require(isinstance(index_count, int) and index_count > 0, "draw index_count is invalid")
    expected_index_bytes = index_count * index_width
    _require(draw_info.get("index_bytes") == expected_index_bytes == len(index_blob),
             "index count/type and captured byte range disagree")
    code = "H" if index_width == 2 else "I"
    indices = struct.unpack(f"<{index_count}{code}", index_blob)
    records = position["records"]
    base_vertex = draw_state["base_vertex"]
    effective_indices = [index + base_vertex for index in indices]
    out_of_range = sum(index < 0 or index >= records for index in effective_indices)
    _require(out_of_range == 0,
             f"{out_of_range} indices after base vertex exceed descriptor 0's {records} records")

    position_info = next(item for item in attributes if item["index"] == 0)
    descriptor0 = _decode_descriptor(descriptor_file,
                                     position_info["descriptor_offset_dwords"] * 4, 0)
    _require(descriptor0["data_format"] == 13 and descriptor0["number_format"] == 7,
             "position decoder supports only Format32_32_32 Float for attribute 0")
    _require(descriptor0["stride"] >= 12, "float3 position exceeds descriptor stride")
    position_blob = blobs[ATTRIBUTE_FILES[0]]
    referenced = sorted(set(indices))
    points: list[tuple[float, float, float]] = []
    for index in referenced:
        xyz = struct.unpack_from("<3f", position_blob, index * descriptor0["stride"])
        _require(all(math.isfinite(value) for value in xyz),
                 f"vertex {index} contains a non-finite float3 position")
        points.append(xyz)
    axes = [
        {"min": min(point[axis] for point in points),
         "max": max(point[axis] for point in points)}
        for axis in range(3)
    ]

    primitive = draw.get("raster_registers", {}).get("gcn_primitive_type")
    return {
        "status": "PASS",
        "capture_scope": "indexed draw input audit; no shader execution or replay",
        "capture_directory": str(capture),
        "capture_update": draw.get("capture_update"),
        "dcb_draw_packet_offset_dwords": draw_state["packet_offset_dwords"],
        "draw": {
            "index_type": "Index16" if index_width == 2 else "Index32",
            "index_count": index_count,
            "index_min": min(indices),
            "index_max": max(indices),
            "index_unique_count": len(set(indices)),
            "base_vertex": base_vertex,
            "base_vertex_source": "VGT_INDEX_OFFSET (context register 0x0102) decoded before DRAW_INDEX_2",
            "effective_index_min": min(effective_indices),
            "effective_index_max": max(effective_indices),
            "index_out_of_range_count": out_of_range,
            "vertex_record_count": records,
            "gcn_primitive_type": primitive,
            "triangle_list_count": index_count // 3 if primitive == 4 and index_count % 3 == 0 else None,
        },
        "attributes": sorted(decoded, key=lambda attr: attr["index"]),
        "legacy_vertex_buffer_hint": {
            "matches_position_descriptor_capture": legacy_vertex_matches_position,
            "address": vb_info.get("address"),
            "stride": vb_info.get("stride"),
            "records": vb_info.get("records"),
            "role": "legacy adapter hint; not the authoritative descriptor-backed input",
        },
        "vs_buffer_resources": verified_shader_resources,
        "vs_buffer_resource_bytes_complete": all(r["complete"] for r in verified_shader_resources),
        "position_input": {
            "format": "Format32_32_32 Float",
            "referenced_vertex_count": len(referenced),
            "all_finite": True,
            "xyz_bounds": dict(zip(("x", "y", "z"), axes)),
        },
        "screen_space_geometry": "NOT_TESTED: vertex shader has not been executed",
        "conclusion": "Captured index and vertex input ranges are internally consistent; this does not establish the draw's transformed geometry or rendered image.",
        "issues": [],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture_dir", type=Path, help="gpu-captures directory from one run")
    parser.add_argument("--output", type=Path, help="write the JSON report to this local path")
    args = parser.parse_args()
    try:
        result = analyze(args.capture_dir)
        exit_code = 0
    except (OSError, ValueError, struct.error, StopIteration, TypeError, KeyError) as exc:
        result = {
            "status": "FAIL",
            "capture_directory": str(args.capture_dir),
            "issues": [str(exc)],
        }
        exit_code = 1
    rendered = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
