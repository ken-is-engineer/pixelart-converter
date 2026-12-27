"""Output naming rules: per-format defaults, extension swap, overwrite detection."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from pixelart_converter.models import OutputFormat
from pixelart_converter.ui.output_paths import (
    default_output_path,
    existing_outputs,
    extension_matches,
    sequence_path,
    with_format_extension,
)


class OutputPathsTest(unittest.TestCase):
    def test_default_names_follow_the_format(self) -> None:
        gif = Path("/art/walk.gif")
        self.assertEqual(default_output_path(gif, OutputFormat.MP4), Path("/art/walk-video.mp4"))
        self.assertEqual(default_output_path(gif, OutputFormat.JPEG), Path("/art/walk-image.jpg"))
        self.assertEqual(default_output_path(gif, OutputFormat.PNG), Path("/art/walk-image.png"))
        self.assertEqual(
            default_output_path(gif, OutputFormat.GIF), Path("/art/walk-converted.gif")
        )

    def test_extension_swap_keeps_the_name(self) -> None:
        self.assertEqual(
            with_format_extension("/out/hero.mp4", OutputFormat.PNG), Path("/out/hero.png")
        )
        self.assertEqual(
            with_format_extension("/out/hero.jpeg", OutputFormat.JPEG), Path("/out/hero.jpeg")
        )
        # An unknown suffix is part of the name, not an extension to replace.
        self.assertEqual(
            with_format_extension("/out/hero.v2", OutputFormat.GIF), Path("/out/hero.v2.gif")
        )

    def test_extension_matches_is_case_insensitive(self) -> None:
        self.assertTrue(extension_matches("A.PNG", OutputFormat.PNG))
        self.assertTrue(extension_matches("a.jpeg", OutputFormat.JPEG))
        self.assertFalse(extension_matches("a.mp4", OutputFormat.PNG))

    def test_existing_outputs_single_and_sequence(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            target = folder / "walk-image.png"
            self.assertEqual(existing_outputs(target, sequence=False), [])
            target.write_bytes(b"x")
            self.assertEqual(existing_outputs(target, sequence=False), [target])

            self.assertEqual(existing_outputs(target, sequence=True), [])
            first = sequence_path(target, 0)
            second = sequence_path(target, 1)
            (folder / "walk-image_note.png").write_bytes(b"x")  # not a sequence name
            first.write_bytes(b"x")
            second.write_bytes(b"x")
            self.assertEqual(first.name, "walk-image_000.png")
            self.assertEqual(existing_outputs(target, sequence=True), [first, second])


if __name__ == "__main__":
    unittest.main()
