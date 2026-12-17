"""Unit tests for Fit/Fill preview geometry (no widget painting)."""

from __future__ import annotations

import unittest

from pixelart_converter.models import ScaleMode
from pixelart_converter.ui.preview import compute_preview_framing


class PreviewFramingTest(unittest.TestCase):
    def test_missing_output_size_shows_the_full_source(self) -> None:
        framing = compute_preview_framing(8, 4, None, None, ScaleMode.FIT)
        self.assertEqual(
            (framing.source_x, framing.source_y, framing.source_width, framing.source_height),
            (0, 0, 8, 4),
        )
        self.assertEqual((framing.stage_width, framing.stage_height), (8, 4))

    def test_one_output_dimension_does_not_crop_or_pad(self) -> None:
        framing = compute_preview_framing(8, 4, 16, None, ScaleMode.FILL)
        self.assertEqual(
            (framing.source_x, framing.source_y, framing.source_width, framing.source_height),
            (0, 0, 8, 4),
        )
        self.assertEqual(
            (framing.frame_x, framing.frame_y, framing.frame_width, framing.frame_height),
            (0, 0, 8, 4),
        )

    def test_same_aspect_fit_and_fill_keep_the_full_source(self) -> None:
        fit = compute_preview_framing(8, 4, 16, 8, ScaleMode.FIT)
        fill = compute_preview_framing(8, 4, 16, 8, ScaleMode.FILL)
        self.assertEqual(
            (fit.source_x, fit.source_y, fit.source_width, fit.source_height),
            (0, 0, 8, 4),
        )
        self.assertEqual(
            (fill.source_x, fill.source_y, fill.source_width, fill.source_height),
            (0, 0, 8, 4),
        )

    def test_fit_letterboxes_a_wide_source_into_a_square(self) -> None:
        framing = compute_preview_framing(8, 4, 4, 4, ScaleMode.FIT)
        self.assertEqual((framing.stage_width, framing.stage_height), (4, 4))
        self.assertEqual(
            (framing.image_x, framing.image_y, framing.image_width, framing.image_height),
            (0, 1, 4, 2),
        )
        self.assertEqual(
            (framing.source_x, framing.source_y, framing.source_width, framing.source_height),
            (0, 0, 8, 4),
        )

    def test_fill_crops_the_sides_of_a_wide_source(self) -> None:
        framing = compute_preview_framing(8, 4, 4, 4, ScaleMode.FILL)
        self.assertEqual((framing.stage_width, framing.stage_height), (8, 4))
        self.assertEqual(
            (framing.frame_x, framing.frame_y, framing.frame_width, framing.frame_height),
            (2, 0, 4, 4),
        )
        self.assertEqual(
            (framing.source_x, framing.source_y, framing.source_width, framing.source_height),
            (2, 0, 4, 4),
        )

    def test_fit_pillarboxes_a_tall_source_into_a_square(self) -> None:
        framing = compute_preview_framing(4, 8, 4, 4, ScaleMode.FIT)
        self.assertEqual(
            (framing.image_x, framing.image_y, framing.image_width, framing.image_height),
            (1, 0, 2, 4),
        )

    def test_fill_crops_the_top_and_bottom_of_a_tall_source(self) -> None:
        framing = compute_preview_framing(4, 8, 4, 4, ScaleMode.FILL)
        self.assertEqual(
            (framing.source_x, framing.source_y, framing.source_width, framing.source_height),
            (0, 2, 4, 4),
        )


if __name__ == "__main__":
    unittest.main()
