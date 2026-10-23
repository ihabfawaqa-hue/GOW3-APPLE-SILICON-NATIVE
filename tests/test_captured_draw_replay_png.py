#!/usr/bin/env python3
"""Check the dependency-free PNG writer used by the local draw replay tool."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import struct
import tempfile
import zlib


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/lab/replay_captured_draw.py"


def main() -> int:
    spec = importlib.util.spec_from_file_location("captured_draw_replay", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    with tempfile.TemporaryDirectory(prefix="gow3-replay-png-test-") as temporary:
        root = Path(temporary)
        raw = root / "tiny.rgba"
        png = root / "tiny.png"
        rgba = bytes((255, 0, 0, 255, 0, 255, 0, 255,
                      0, 0, 255, 255, 255, 255, 255, 255))
        raw.write_bytes(rgba)
        module.write_png(png, raw, 2, 2)
        encoded = png.read_bytes()
        assert encoded.startswith(b"\x89PNG\r\n\x1a\n")
        assert struct.unpack(">II", encoded[16:24]) == (2, 2)

        offset = 8
        compressed = bytearray()
        while offset < len(encoded):
            length = struct.unpack(">I", encoded[offset:offset + 4])[0]
            kind = encoded[offset + 4:offset + 8]
            payload = encoded[offset + 8:offset + 8 + length]
            crc = struct.unpack(">I", encoded[offset + 8 + length:offset + 12 + length])[0]
            assert crc == zlib.crc32(kind + payload) & 0xFFFFFFFF
            if kind == b"IDAT":
                compressed.extend(payload)
            offset += 12 + length
        decoded = zlib.decompress(compressed)
        assert decoded == b"\x00" + rgba[:8] + b"\x00" + rgba[8:]
        try:
            module.write_png(png, raw, 1, 1)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid readback size was accepted")

    print("captured-draw-replay-png: PASS (dimensions, CRCs, decoded pixels, size rejection)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
