#!/usr/bin/env python3
"""Synthetic contract checks for the captured draw input auditor."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import struct


ROOT = Path(__file__).resolve().parents[1]
ANALYZER = ROOT / "scripts/lab/analyze_capture_geometry.py"


def _descriptor(address: int, stride: int, records: int, data_format: int,
                number_format: int, dst: tuple[int, int, int, int]) -> bytes:
    w0 = address & 0xFFFFFFFF
    w1 = ((address >> 32) & 0xFF) | (stride << 16)
    w3 = sum(value << shift for value, shift in zip(dst, (0, 3, 6, 9)))
    w3 |= number_format << 12
    w3 |= data_format << 15
    return struct.pack("<4I", w0, w1, records, w3)


def _packet(opcode: int, payload: tuple[int, ...]) -> tuple[int, ...]:
    header = (3 << 30) | ((len(payload) - 1) << 16) | (opcode << 8)
    return (header, *payload)


def _fixture(capture: Path) -> tuple[dict, dict]:
    capture.mkdir()
    stride, records = 40, 3
    positions = bytearray(stride * records)
    for index, xyz in enumerate(((1.0, 2.0, 3.0), (-1.0, 0.5, 4.0), (0.0, 0.0, 0.0))):
        struct.pack_into("<3f", positions, index * stride, *xyz)
    index_blob = struct.pack("<3H", 0, 1, 2)
    table = bytearray(256)
    specs = [
        (0, 0x1000, 13, 7, (4, 5, 6, 1)),
        (56, 0x101C, 10, 0, (4, 5, 6, 7)),
        (60, 0x1020, 12, 5, (4, 5, 6, 7)),
    ]
    attributes = []
    payloads = {
        "draw_largest_dcb.bin": b"",
        "draw_largest_index.bin": index_blob,
        "draw_largest_vertex.bin": bytes(positions),
        "draw_largest_vertex_descriptors.bin": b"",
        "draw_largest_vs_buffer_slot2.bin": bytes(48),
    }
    for index, (offset_dw, address, data_format, number_format, dst) in enumerate(specs):
        raw = _descriptor(address, stride, records, data_format, number_format, dst)
        table[offset_dw * 4:offset_dw * 4 + 16] = raw
        payloads[f"draw_largest_attribute{index}.bin"] = bytes(positions)
        attributes.append({
            "index": index,
            "descriptor_offset_dwords": offset_dw,
            "address": hex(address),
            "stride": stride,
            "records": records,
            "data_format": data_format,
            "number_format": number_format,
            "requested_bytes": stride * records,
            "saved_bytes": stride * records,
        })
    payloads["draw_largest_vertex_descriptors.bin"] = bytes(table)
    vs_user_data = [0] * 16
    shader_buffer = _descriptor(0x3000, 16, 3, 4, 7, (4, 5, 6, 7))
    shader_words = list(struct.unpack("<4I", shader_buffer))
    vs_user_data[8:12] = shader_words
    context_packet = _packet(0x69, (0x0102, 0))
    index_type_packet = _packet(0x2A, (0,))
    draw_packet = _packet(0x27, (3, 0x2000, 0, 3, 0))
    dcb_words = (*context_packet, *index_type_packet, *draw_packet)
    payloads["draw_largest_dcb.bin"] = struct.pack(f"<{len(dcb_words)}I", *dcb_words)
    for name, data in payloads.items():
        (capture / name).write_bytes(data)
    hashes = {
        "files": [
            {"file": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            for name, data in payloads.items()
        ]
    }
    (capture / "manifest.json").write_text(json.dumps(hashes), encoding="utf-8")
    draw = {
        "replay_status": "NOT_REPLAYED_CAPTURE_ONLY",
        "capture_update": 1,
        "dcb": {"saved_bytes": len(payloads["draw_largest_dcb.bin"]),
                "packet_offset_dwords": len(context_packet) + len(index_type_packet),
                "opcode": 0x27},
        "draw": {"index_type": 0, "index_count": 3, "index_bytes": len(index_blob),
                 "index_address": "0x2000"},
        "draw_packet_words": [3, 0x2000, 0, 3, 0],
        "raster_registers": {"gcn_primitive_type": 4},
        "vertex_buffer": {"address": "0x1000", "stride": stride,
                          "records": records, "data_format": 13, "number_format": 7},
        "vertex_descriptor_table": {"saved_bytes": len(table)},
        "fetch_attributes": attributes,
            "vs_user_data": vs_user_data,
            "vs_buffer_resources": [{
                "slot": 2, "user_data_dword": 8, "address": "0x3000", "stride": 16,
                "records": 3, "data_format": 4, "number_format": 7,
                "requested_bytes": 48, "saved_bytes": 48,
                "file": "draw_largest_vs_buffer_slot2.bin",
                "descriptor_dwords": [f"0x{word:08x}" for word in shader_words],
            }],
    }
    (capture / "draw_largest.json").write_text(json.dumps(draw), encoding="utf-8")
    return draw, hashes


def _refresh_blob_hash(capture: Path, hashes: dict, filename: str) -> None:
    data = (capture / filename).read_bytes()
    for entry in hashes["files"]:
        if entry["file"] == filename:
            entry["bytes"] = len(data)
            entry["sha256"] = hashlib.sha256(data).hexdigest()
            break
    (capture / "manifest.json").write_text(json.dumps(hashes), encoding="utf-8")


def _run(capture: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(ANALYZER), str(capture)],
                          check=False, capture_output=True, text=True)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="gow3-geometry-audit-") as temp:
        root = Path(temp)

        good = root / "good"
        _fixture(good)
        result = _run(good)
        assert result.returncode == 0, result.stdout + result.stderr
        report = json.loads(result.stdout)
        assert report["status"] == "PASS"
        assert report["draw"]["index_max"] == 2
        assert report["draw"]["base_vertex"] == 0
        assert report["draw"]["triangle_list_count"] == 1
        assert report["position_input"]["referenced_vertex_count"] == 3
        assert report["vs_buffer_resource_bytes_complete"]
        assert report["vs_buffer_resources"][0]["guest_address"] == "0x3000"
        assert report["screen_space_geometry"].startswith("NOT_TESTED")

        # The legacy adapter's selected buffer can be independent from the descriptor-table
        # position input. It remains visible as a mismatch but must not veto raw descriptor
        # decoding and index-range validation.
        legacy_hint = root / "legacy-hint-mismatch"
        _fixture(legacy_hint)
        draw_path = legacy_hint / "draw_largest.json"
        draw = json.loads(draw_path.read_text())
        draw["vertex_buffer"].update({"address": "0x9000", "stride": 8, "records": 3})
        draw_path.write_text(json.dumps(draw), encoding="utf-8")
        result = _run(legacy_hint)
        assert result.returncode == 0, result.stdout + result.stderr
        report = json.loads(result.stdout)
        assert not report["legacy_vertex_buffer_hint"]["matches_position_descriptor_capture"]

        bad_index = root / "bad-index"
        _, hashes = _fixture(bad_index)
        (bad_index / "draw_largest_index.bin").write_bytes(struct.pack("<3H", 0, 1, 3))
        _refresh_blob_hash(bad_index, hashes, "draw_largest_index.bin")
        result = _run(bad_index)
        assert result.returncode == 1
        assert "exceed descriptor 0" in json.loads(result.stdout)["issues"][0]

        bad_base = root / "bad-base-vertex"
        _, hashes = _fixture(bad_base)
        dcb_path = bad_base / "draw_largest_dcb.bin"
        dcb = list(struct.unpack("<11I", dcb_path.read_bytes()))
        dcb[2] = 1
        dcb_path.write_bytes(struct.pack("<11I", *dcb))
        _refresh_blob_hash(bad_base, hashes, "draw_largest_dcb.bin")
        result = _run(bad_base)
        assert result.returncode == 1
        assert "after base vertex" in json.loads(result.stdout)["issues"][0]

        bad_descriptor = root / "bad-descriptor"
        _, hashes = _fixture(bad_descriptor)
        table_path = bad_descriptor / "draw_largest_vertex_descriptors.bin"
        table = bytearray(table_path.read_bytes())
        table[0] ^= 1
        table_path.write_bytes(table)
        _refresh_blob_hash(bad_descriptor, hashes, "draw_largest_vertex_descriptors.bin")
        result = _run(bad_descriptor)
        assert result.returncode == 1
        assert "descriptor address" in json.loads(result.stdout)["issues"][0]

        bad_resource = root / "bad-resource-user-data"
        _fixture(bad_resource)
        draw_path = bad_resource / "draw_largest.json"
        draw = json.loads(draw_path.read_text())
        draw["vs_buffer_resources"][0]["descriptor_dwords"][0] = "0x00003001"
        draw_path.write_text(json.dumps(draw), encoding="utf-8")
        result = _run(bad_resource)
        assert result.returncode == 1
        assert "disagrees with captured user data" in json.loads(result.stdout)["issues"][0]

    print("capture-geometry-audit: PASS (descriptor decode, valid ranges, mismatch rejection)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
