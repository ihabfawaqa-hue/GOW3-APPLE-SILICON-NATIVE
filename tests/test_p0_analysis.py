import importlib.util
from collections import deque
from pathlib import Path
import unittest


def load(name):
    path = Path(__file__).resolve().parents[1] / "scripts" / "lab" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


analysis = load("p0_analyze")
capture = load("p0_capture")


class P0AnalysisTests(unittest.TestCase):
    def test_selected_flips_excludes_gaps_and_counter_reset(self):
        rows = [{"time_ns": str(t * 1_000_000_000), "draws": str(d)}
                for t, d in [(0, 0), (1, 1600), (2, 1610), (3, 3200), (4, 5)]]
        self.assertEqual(analysis.selected_flips(rows, 1500, 2000, 0),
                         [(0.0, 1.0, 1600), (2.0, 3.0, 1590)])
        self.assertEqual(analysis.selected_flips(rows, 1500, 2000, 1), [(2.0, 3.0, 1590)])

    def test_gpu_intervals_exclude_unselected_time_and_merge_overlap(self):
        windows = [(1.0, 2.0), (4.0, 5.0)]
        rows = [(1.5, 4.5, "a"), (1.75, 1.9, "b"), (0.0, 0.0, "bad")]
        labels, events, busy, invalid = analysis.intersect_gpu(rows, windows, 0.0)
        self.assertAlmostEqual(labels["a"], 1.0)
        self.assertAlmostEqual(labels["b"], 0.15)
        self.assertEqual(events["a"], 2)
        self.assertAlmostEqual(busy, 1.0)
        self.assertEqual(invalid, 1)

    def test_mach_to_flip_clock_offset_is_applied(self):
        labels, _, busy, _ = analysis.intersect_gpu([(100.0, 101.0, "pass")],
                                                     [(1000.0, 1001.0)], 900.0)
        self.assertAlmostEqual(labels["pass"], 1.0)
        self.assertAlmostEqual(busy, 1.0)

    def test_scene_trigger_requires_a_sustained_draw_window(self):
        self.assertFalse(capture.qualifies(deque([2000] * 29, maxlen=30), 1500))
        self.assertFalse(capture.qualifies(deque([2000] * 23 + [20] * 7, maxlen=30), 1500))
        self.assertTrue(capture.qualifies(deque([2000] * 24 + [20] * 6, maxlen=30), 1500))


if __name__ == "__main__":
    unittest.main()
