#!/usr/bin/env python3
"""Regression checks for mechanical framebuffer labels."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run_iteration


class FrameAssessmentTests(unittest.TestCase):
    def test_sparse_red_title_card_is_not_classified_as_empty(self):
        # Measured from the Sony title card: its black background covers 99.08%
        # of sampled pixels, but red lettering makes it a real captured frame.
        result = run_iteration.assess_frame(
            sampled_pixels=256 * 144,
            black_ratio=0.990804,
            unique_bins=16,
            dominant_ratio=0.990804,
            luminance_stddev=5.769,
            left_black_ratio=0.990506,
            right_black_ratio=0.991102,
        )
        self.assertEqual(result, "LOW_VARIANCE_FRAME_UNVERIFIED")

    def test_uniform_black_frame_is_classified_as_empty(self):
        result = run_iteration.assess_frame(
            sampled_pixels=256 * 144,
            black_ratio=1.0,
            unique_bins=1,
            dominant_ratio=1.0,
            luminance_stddev=0.0,
            left_black_ratio=1.0,
            right_black_ratio=1.0,
        )
        self.assertEqual(result, "NO_FRAME_OR_BLACK")


if __name__ == "__main__":
    unittest.main()
