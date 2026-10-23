#!/usr/bin/env python3
"""Check that offline shader probes consume the exact captured draw manifest."""

import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
GENERATOR = ROOT / "gpu/shadps4-recompiler/port/probe/generate_capture_header.py"


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="gow3-capture-inputs-") as temp_dir:
        root = Path(temp_dir)
        capture = root / "capture"
        capture.mkdir()
        payloads = {
            "draw_largest_vs.bin": b"\x00\x00\x00\x00\x01\x00\x00\x00",
            "draw_largest_ps.bin": b"\x02\x00\x00\x00",
            "draw_largest_fetch.bin": b"fetch",
            "draw_largest_vertex_descriptors.bin": b"descriptor",
            "draw_largest_vs_buffer_slot2.bin": bytes(range(32)),
        }
        for filename, data in payloads.items():
            (capture / filename).write_bytes(data)
        hash_manifest = {
            "files": [
                {"file": filename, "bytes": len(data),
                 "sha256": hashlib.sha256(data).hexdigest()}
                for filename, data in payloads.items()
            ]
        }
        (capture / "manifest.json").write_text(json.dumps(hash_manifest), encoding="utf-8")
        vs_user_data = list(range(16))
        descriptor = [0x1000, 0x00100000, 2, 10 << 15]
        vs_user_data[8:12] = descriptor
        manifest = {
            "replay_status": "NOT_REPLAYED_CAPTURE_ONLY",
            "shaders": {"vs_address": "0x123400", "ps_address": "0x567800",
                        "vs_saved_bytes": 8, "ps_saved_bytes": 4},
            "fetch_shader": {"address": "0x234500", "saved_bytes": 5},
            "vertex_descriptor_table": {"address": "0x345600", "saved_bytes": 10},
            "vs_user_data": vs_user_data,
            "ps_user_data": list(range(16, 32)),
            "vs_buffer_resources": [{
                "slot": 2, "user_data_dword": 8, "address": "0x1000", "stride": 16,
                "records": 2, "data_format": 10, "number_format": 0,
                "requested_bytes": 32, "saved_bytes": 32,
                "file": "draw_largest_vs_buffer_slot2.bin",
                "descriptor_dwords": [f"0x{word:08x}" for word in descriptor],
            }],
        }
        (capture / "draw_largest.json").write_text(json.dumps(manifest), encoding="utf-8")
        output = root / "capture_info.h"
        result = subprocess.run([sys.executable, str(GENERATOR), str(capture), str(output)],
                                capture_output=True, text=True)
        assert result.returncode == 0, result.stdout + result.stderr
        header = output.read_text(encoding="utf-8")
        assert "kVsCodeAddr = 0x123400ULL" in header
        assert "kPsCodeAddr = 0x567800ULL" in header
        assert "kFetchAddr = 0x234500ULL" in header
        assert "kDescriptorAddr = 0x345600ULL" in header
        assert "0x0000000fu" in header and "0x00000010u" in header
        assert "kVsBufferResources" in header
        assert "0x1000ULL" in header and "16u, 2u, 10u, 0u" in header

        flat_words = vs_user_data + [0x12345678]
        flat_blob = struct.pack(f"<{len(flat_words)}I", *flat_words)
        flat_filename = "draw_largest_vs_flat_userdata_update1.bin"
        (capture / flat_filename).write_bytes(flat_blob)
        payloads[flat_filename] = flat_blob
        hash_manifest["files"] = [
            {"file": filename, "bytes": len(data),
             "sha256": hashlib.sha256(data).hexdigest()}
            for filename, data in payloads.items()
        ]
        (capture / "manifest.json").write_text(json.dumps(hash_manifest), encoding="utf-8")
        manifest["capture_update"] = 1
        (capture / "draw_largest.json").write_text(json.dumps(manifest), encoding="utf-8")
        flat_state = {
            "schema_version": 1,
            "capture_update": 1,
            "shader_address": "0x123400",
            "vs_user_data": vs_user_data,
            "flat_user_data": {
                "status": "CAPTURED", "unresolved": False,
                "word_count": len(flat_words), "saved_bytes": len(flat_blob),
                "file": flat_filename,
                "reads": [{
                    "user_data_low_register": 0, "dword_offset": 0,
                    "flattened_slot": 16, "guest_address": "0x1000",
                    "value": "0x12345678", "mapped": True,
                }],
            },
            "resolved_buffers": [{
                "info_index": 0, "msl_index": 2, "guest_memory": True,
                "guest_address": "0x1000", "requested_bytes": 32,
                "saved_bytes": 32, "file": "draw_largest_vs_buffer_slot2.bin",
            }],
            "fragment_state": {
                "input_count": 1, "input_ena": "0x00000001",
                "input_addr": "0x00000000", "color_export_formats": "0x0000000f",
                "z_export_format": "0x00000000",
                "input_cntl": ["0x00000000"] * 32,
            },
        }
        (capture / "draw_largest_inputs.json").write_text(json.dumps(flat_state), encoding="utf-8")
        result = subprocess.run([sys.executable, str(GENERATOR), str(capture), str(output)],
                                capture_output=True, text=True)
        assert result.returncode == 0, result.stdout + result.stderr
        header = output.read_text(encoding="utf-8")
        assert "kVsFlatUserDataCaptured = true" in header
        assert "0x12345678u" in header
        assert "kResolvedBuffersCaptured = true" in header
        assert "kFragmentStateCaptured = true" in header

        flat_state["capture_update"] = 2
        (capture / "draw_largest_inputs.json").write_text(json.dumps(flat_state), encoding="utf-8")
        result = subprocess.run([sys.executable, str(GENERATOR), str(capture), str(output)],
                                capture_output=True, text=True)
        assert result.returncode == 1
        assert "different capture update" in result.stderr
        flat_state["capture_update"] = 1
        (capture / "draw_largest_inputs.json").write_text(json.dumps(flat_state), encoding="utf-8")

        manifest["vs_buffer_resources"][0]["descriptor_dwords"][0] = "0x00001001"
        (capture / "draw_largest.json").write_text(json.dumps(manifest), encoding="utf-8")
        result = subprocess.run([sys.executable, str(GENERATOR), str(capture), str(output)],
                                capture_output=True, text=True)
        assert result.returncode == 1
        assert "does not match captured user data" in result.stderr
        manifest["vs_buffer_resources"][0]["descriptor_dwords"][0] = "0x00001000"

        manifest["shaders"]["vs_saved_bytes"] = 12
        (capture / "draw_largest.json").write_text(json.dumps(manifest), encoding="utf-8")
        result = subprocess.run([sys.executable, str(GENERATOR), str(capture), str(output)],
                                capture_output=True, text=True)
        assert result.returncode == 1
        assert "size mismatch" in result.stderr

        manifest["shaders"]["vs_saved_bytes"] = 8
        (capture / "draw_largest.json").write_text(json.dumps(manifest), encoding="utf-8")
        (capture / "draw_largest_vs.bin").write_bytes(b"\x03\x00\x00\x00\x01\x00\x00\x00")
        result = subprocess.run([sys.executable, str(GENERATOR), str(capture), str(output)],
                                capture_output=True, text=True)
        assert result.returncode == 1
        assert "SHA-256 mismatch" in result.stderr

    print("captured-shader-inputs: PASS (manifest values, blob sizes, mismatch rejection)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
