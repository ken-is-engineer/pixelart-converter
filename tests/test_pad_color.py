"""Pad scale mode (no scaling, border only), pad color, and click-to-pick."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from PySide6.QtCore import QPoint, QPointF, QSize, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from pixelart_converter.conversion.command import FFmpegCommandBuilder
from pixelart_converter.models import (
    CommonOptions,
    ConversionJob,
    GIFOutput,
    PNGOutput,
    ScaleMode,
    SingleFrame,
)
from pixelart_converter.ui.main_window import MainWindow
from pixelart_converter.ui.preview import compute_preview_framing

_RED = (255, 0, 0)
_GREEN = (0, 255, 0)
_BLUE = (0, 0, 255)
_WHITE = (255, 255, 255)


def _ensure_app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _rgb(color: QColor) -> tuple[int, int, int]:
    return color.red(), color.green(), color.blue()


class PadColorModelTest(unittest.TestCase):
    def test_default_is_black(self) -> None:
        self.assertEqual(CommonOptions().pad_color, (0, 0, 0))

    def test_rejects_bad_colors(self) -> None:
        for bad in ((256, 0, 0), (-1, 0, 0), (0, 0), [0, 0, 0], (True, 0, 0), (0.5, 0, 0)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                CommonOptions(pad_color=bad)  # type: ignore[arg-type]


class PadCommandTest(unittest.TestCase):
    def setUp(self) -> None:
        resolver = patch(
            "pixelart_converter.conversion.command.resolve_ffmpeg",
            return_value=Path("/bundled/ffmpeg"),
        )
        resolver.start()
        self.addCleanup(resolver.stop)
        self.builder = FFmpegCommandBuilder()

    def _vf(self, common: CommonOptions) -> str:
        job = ConversionJob("in.gif", PNGOutput(SingleFrame(0), "out.png"), common=common)
        argv = self.builder.build(job)
        return argv[argv.index("-vf") + 1]

    def test_pad_mode_never_scales(self) -> None:
        vf = self._vf(
            CommonOptions(
                width=164, height=148, scale_mode=ScaleMode.PAD, pad_color=(255, 0, 0)
            )
        )
        self.assertNotIn("scale=", vf)
        self.assertIn("crop='min(iw,164)':'min(ih,148)'", vf)
        self.assertIn("pad=164:148:(ow-iw)/2:(oh-ih)/2:color=0xFF0000", vf)
        self.assertLess(vf.index("crop="), vf.index("pad="))

    def test_pad_mode_keeps_source_size_on_missing_axis(self) -> None:
        vf = self._vf(CommonOptions(width=100, scale_mode=ScaleMode.PAD))
        self.assertIn("crop='min(iw,100)':'min(ih,ih)'", vf)
        self.assertIn("pad=100:ih:", vf)

    def test_fit_letterbox_uses_pad_color(self) -> None:
        vf = self._vf(CommonOptions(width=32, height=24, pad_color=(0x12, 0xAB, 0x0F)))
        self.assertIn("pad=32:24:(ow-iw)/2:(oh-ih)/2:color=0x12AB0F", vf)

    def test_gif_graph_uses_pad_mode(self) -> None:
        job = ConversionJob(
            "in.gif",
            GIFOutput("out.gif"),
            common=CommonOptions(width=20, height=20, scale_mode=ScaleMode.PAD),
        )
        argv = self.builder.build(job)
        graph = argv[argv.index("-filter_complex") + 1]
        self.assertTrue(graph.startswith("[0:v]crop='min(iw,20)':'min(ih,20)',pad=20:20:"))


class PadFramingTest(unittest.TestCase):
    def test_larger_output_adds_border_at_one_to_one(self) -> None:
        framing = compute_preview_framing(64, 48, 164, 148, ScaleMode.PAD)
        self.assertEqual((framing.stage_width, framing.stage_height), (164, 148))
        self.assertEqual(
            (framing.image_x, framing.image_y, framing.image_width, framing.image_height),
            (50, 50, 64, 48),
        )
        self.assertEqual(
            (framing.source_x, framing.source_y, framing.source_width, framing.source_height),
            (0, 0, 64, 48),
        )

    def test_smaller_output_center_crops(self) -> None:
        framing = compute_preview_framing(64, 48, 40, None, ScaleMode.PAD)
        self.assertEqual((framing.stage_width, framing.stage_height), (40, 48))
        self.assertEqual((framing.image_x, framing.image_width), (-12, 64))
        self.assertEqual((framing.source_x, framing.source_width), (12, 40))


class PadPreviewWindowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = _ensure_app()

    def setUp(self) -> None:
        self.window = MainWindow()
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        # 4x4 source: top-left 2x2 red, top-right green, bottom half blue.
        image = Image.new("RGB", (4, 4), _BLUE)
        for x in range(2):
            for y in range(2):
                image.putpixel((x, y), _RED)
                image.putpixel((x + 2, y), _GREEN)
        self.path = Path(temp_dir.name) / "quad.gif"
        image.save(self.path, format="GIF")

    def tearDown(self) -> None:
        self.window.close()

    def _load_padded(self) -> None:
        self.window.set_input_path(self.path)
        self.window.scale_pad_radio.setChecked(True)
        self.window.output_width_spin.setValue(8)
        self.window.output_height_spin.setValue(8)
        # 8x8 stage in a 160x160 widget -> 20 device px per output px (dpr 1).
        self.window.preview_widget.resize(160, 160)

    def test_pad_mode_is_in_job(self) -> None:
        self._load_padded()
        self.window.set_pad_color(QColor(10, 20, 30))
        common = self.window.build_job().common
        self.assertIs(common.scale_mode, ScaleMode.PAD)
        self.assertEqual(common.pad_color, (10, 20, 30))
        self.assertEqual((common.width, common.height), (8, 8))

    def test_preview_keeps_pixels_and_paints_border_in_pad_color(self) -> None:
        self._load_padded()
        self.window.set_pad_color(QColor(*_WHITE))
        framed = self.window.preview_widget.framed_pixmap(QSize(80, 80)).toImage()
        # 10 device px per output px; the 4x4 source sits at output (2,2).
        self.assertEqual(_rgb(framed.pixelColor(5, 5)), _WHITE)
        self.assertEqual(_rgb(framed.pixelColor(19, 40)), _WHITE)
        self.assertEqual(_rgb(framed.pixelColor(20, 20)), _RED)
        self.assertEqual(_rgb(framed.pixelColor(59, 20)), _GREEN)
        self.assertEqual(_rgb(framed.pixelColor(59, 59)), _BLUE)
        self.assertEqual(_rgb(framed.pixelColor(60, 60)), _WHITE)

    def test_source_pixel_at_maps_widget_positions(self) -> None:
        self._load_padded()
        preview = self.window.preview_widget
        self.assertEqual(preview.source_pixel_at(QPointF(45, 45)), (0, 0))
        self.assertEqual(preview.source_pixel_at(QPointF(115, 45)), (3, 0))
        self.assertEqual(preview.source_pixel_at(QPointF(80, 119)), (2, 3))
        self.assertIsNone(preview.source_pixel_at(QPointF(10, 10)))  # border
        self.assertIsNone(preview.source_pixel_at(QPointF(120, 80)))

    def test_click_picks_color_and_leaves_pick_mode(self) -> None:
        self._load_padded()
        button = self.window.pick_pad_color_button
        self.assertTrue(button.isEnabled())
        button.setChecked(True)
        self.assertTrue(self.window.preview_widget.is_pick_mode())

        # Border click does nothing; pick mode stays on.
        QTest.mouseClick(
            self.window.preview_widget, Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier, QPoint(10, 10),
        )
        self.assertTrue(self.window.preview_widget.is_pick_mode())
        self.assertEqual(_rgb(self.window.pad_color()), (0, 0, 0))

        QTest.mouseClick(
            self.window.preview_widget, Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier, QPoint(100, 50),
        )
        self.assertEqual(_rgb(self.window.pad_color()), _GREEN)
        self.assertEqual(_rgb(self.window.preview_widget.pad_color()), _GREEN)
        self.assertFalse(self.window.preview_widget.is_pick_mode())
        self.assertFalse(button.isChecked())
        self.assertEqual(self.window.build_job().common.pad_color, _GREEN)
        self.assertEqual(self.window.pad_color_button.text(), "#00FF00")

    def test_click_without_pick_mode_does_not_change_color(self) -> None:
        self._load_padded()
        QTest.mouseClick(
            self.window.preview_widget, Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier, QPoint(100, 50),
        )
        self.assertEqual(_rgb(self.window.pad_color()), (0, 0, 0))

    def test_escape_cancels_pick_mode(self) -> None:
        self._load_padded()
        self.window.pick_pad_color_button.setChecked(True)
        QTest.keyClick(self.window.preview_widget, Qt.Key.Key_Escape)
        self.assertFalse(self.window.preview_widget.is_pick_mode())
        self.assertFalse(self.window.pick_pad_color_button.isChecked())

    def test_pick_is_unavailable_without_a_preview(self) -> None:
        button = self.window.pick_pad_color_button
        self.assertFalse(button.isEnabled())
        self.window.preview_widget.set_pick_mode(True)
        self.assertFalse(self.window.preview_widget.is_pick_mode())
        self.assertFalse(button.isChecked())

    def test_failed_preview_turns_pick_mode_off(self) -> None:
        self._load_padded()
        self.window.pick_pad_color_button.setChecked(True)
        broken = self.path.with_name("broken.gif")
        broken.write_bytes(b"not a gif")
        self.window.set_input_path(broken)
        self.assertFalse(self.window.preview_widget.is_pick_mode())
        self.assertFalse(self.window.pick_pad_color_button.isChecked())
        self.assertFalse(self.window.pick_pad_color_button.isEnabled())


if __name__ == "__main__":
    unittest.main()
