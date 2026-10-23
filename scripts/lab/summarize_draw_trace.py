#!/usr/bin/env python3
"""Summarize the bounded last-draw metadata trace without inferring image correctness."""

from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import sys
from typing import Any


def summarize(path: Path) -> dict[str, Any]:
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines:
        raise ValueError("draw trace is empty")
    header = json.loads(lines[0])
    if header.get("type") != "trace_header" or header.get("version") not in (1, 2):
        raise ValueError("unsupported draw trace header")
    events = [json.loads(line) for line in lines[1:] if line.strip()]
    if any(event.get("type") != "draw_index_2" for event in events):
        raise ValueError("trace contains an unsupported event type")
    retained = header.get("retained")
    if retained != len(events):
        raise ValueError("trace header retained count disagrees with JSONL records")

    shader_pairs = Counter((event.get("vs_address"), event.get("ps_address")) for event in events)
    gcn_statuses = Counter(event.get("gcn_status", "not_recorded") for event in events)
    gcn_fallbacks = Counter(
        (event.get("vs_address"), event.get("ps_address"),
         event.get("gcn_fallback_stage", ""), event.get("gcn_fallback_reason", ""))
        for event in events if event.get("gcn_status") == "fallback"
    )
    targets = [event.get("color_targets", [{}])[0].get("base") for event in events]
    target_changes = sum(left != right for left, right in zip(targets, targets[1:]))
    sequence_numbers = [event.get("sequence") for event in events]
    return {
        "status": "PASS",
        "trace_mode": header.get("mode"),
        "trace_version": header.get("version"),
        "capacity": header.get("capacity"),
        "retained_event_count": len(events),
        "first_sequence": sequence_numbers[0] if sequence_numbers else None,
        "last_sequence": sequence_numbers[-1] if sequence_numbers else None,
        "evicted_event_count": max(0, int(header.get("last_sequence", 0)) - len(events)),
        "pipeline_not_ready_count": sum(not bool(event.get("pipeline_ready")) for event in events),
        "gcn_status_counts": dict(sorted(gcn_statuses.items())),
        "gcn_fallback_count": sum(gcn_fallbacks.values()),
        "common_gcn_fallbacks": [
            {"vs": key[0], "ps": key[1], "stage": key[2], "reason": key[3], "draws": count}
            for key, count in gcn_fallbacks.most_common(12)
        ],
        "unique_vertex_shader_count": len({event.get("vs_address") for event in events}),
        "unique_pixel_shader_count": len({event.get("ps_address") for event in events}),
        "unique_shader_pair_count": len(shader_pairs),
        "common_shader_pairs": [
            {"vs": pair[0], "ps": pair[1], "draws": count}
            for pair, count in shader_pairs.most_common(12)
        ],
        "color_target0_changes": target_changes,
        "unique_color_target0_count": len(set(targets)),
        "total_indices": sum(int(event.get("index_count", 0)) for event in events),
        "scope": "bounded indexed-draw metadata; no resource content or image correctness claim",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path, help="draw_events.jsonl")
    parser.add_argument("--output", type=Path, help="optional JSON report path")
    args = parser.parse_args()
    try:
        result = summarize(args.trace.expanduser())
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "FAIL", "error": str(exc)}))
        return 1
    encoded = json.dumps(result, indent=2) + "\n"
    if args.output:
        args.output.expanduser().write_text(encoded, encoding="utf-8")
    print(encoded, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
