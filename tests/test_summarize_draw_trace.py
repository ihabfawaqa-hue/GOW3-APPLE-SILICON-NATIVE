#!/usr/bin/env python3
"""Exercise the bounded GPU draw-trace summarizer with a small fixture."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import tempfile


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/lab/summarize_draw_trace.py"


def main() -> int:
    spec = importlib.util.spec_from_file_location("summarize_draw_trace", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with tempfile.TemporaryDirectory(prefix="gow3-draw-trace-test-") as temporary:
        path = Path(temporary) / "draw_events.jsonl"
        events = [
            {"type": "draw_index_2", "sequence": 8, "vs_address": "0x100",
             "ps_address": "0x200", "pipeline_ready": True, "index_count": 30,
             "gcn_status": "translated", "gcn_fallback_stage": "", "gcn_fallback_reason": "",
             "color_targets": [{"base": "0x300"}]},
            {"type": "draw_index_2", "sequence": 9, "vs_address": "0x100",
             "ps_address": "0x201", "pipeline_ready": False, "index_count": 12,
             "gcn_status": "fallback", "gcn_fallback_stage": "fragment",
             "gcn_fallback_reason": "multisampled textures are not translated",
             "color_targets": [{"base": "0x301"}]},
        ]
        header = {"type": "trace_header", "version": 1, "mode": "last_draws_ring",
                  "capacity": 512, "retained": 2, "first_sequence": 8, "last_sequence": 9}
        path.write_text("\n".join(json.dumps(record) for record in [header, *events]) + "\n",
                        encoding="utf-8")
        report = module.summarize(path)
        assert report["retained_event_count"] == 2
        assert report["evicted_event_count"] == 7
        assert report["pipeline_not_ready_count"] == 1
        assert report["unique_pixel_shader_count"] == 2
        assert report["color_target0_changes"] == 1
        assert report["total_indices"] == 42
        assert report["gcn_status_counts"] == {"fallback": 1, "translated": 1}
        assert report["gcn_fallback_count"] == 1
        assert report["common_gcn_fallbacks"][0] == {
            "vs": "0x100", "ps": "0x201", "stage": "fragment",
            "reason": "multisampled textures are not translated", "draws": 1,
        }

        path.write_text("{}\n{}\n", encoding="utf-8")
        try:
            module.summarize(path)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid trace header was accepted")

    print("summarize-draw-trace: PASS (ring metadata, shader/target changes, rejection)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
