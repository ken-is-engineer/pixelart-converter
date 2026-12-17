"""Tests for WxH / W:H guide overlays on the preview."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from PySide6.QtCore import QSize
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from pixelart_converter.ui.guides import (
    GuideKind,
    GuideSpec,
    guide_rect,
    is_fitted,
    parse_guide,
)
from pixelart_converter.ui.main_window import GUIDE_COLORS, MainWindow

_GRAY = (128, 128, 128)


def _ensure_app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _rgb(image: QImage, x: int, y: int) -> tuple[int, int, int]:
    color = image.pixelColor(x, y)
    return color.red(), color.green(), color.blue()


def _rgb_of(index: int) -> tuple[int, int, int]:
    color = GUIDE_COLORS[index]
    return color.red(), color.green(), color.blue()


def _column(image: QImage, x: int, ys: range) -> list[tuple[int, int, int]]:
    return [_rgb(image, x, y) for y in ys]


def _row(image: QImage, y: int, xs: range) -> list[tuple[int, int, int]]:
    return [_rgb(image, x, y) for x in xs]


class ParseGuideTest(unittest.TestCase):
    def test_blank_is_no_guide(self) -> None:
        self.assertIsNone(parse_guide(""))
        self.assertIsNone(parse_guide("   "))

    def test_size_forms(self) -> None:
        for text in ("320x240", "320X240", "320 × 240", " 320*240 "):
            with self.subTest(text=text):
                self.assertEqual(
                    parse_guide(text), GuideSpec(GuideKind.SIZE, 320, 240)
                )

    def test_ratio_forms(self) -> None:
        self.assertEqual(parse_guide("16:9"), GuideSpec(GuideKind.RATIO, 16, 9))
        self.assertEqual(parse_guide("2.39 : 1"), GuideSpec(GuideKind.RATIO, 2.39, 1))

    def test_invalid_text_raises(self) -> None:
        for text in ("abc", "0x10", "10x0", "16:0", "1:2:3", "-4x3", "10x"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_guide(text)


class GuideRectTest(unittest.TestCase):
    def test_unfitted_size_guide_is_centered_at_its_own_size(self) -> None:
        self.assertEqual(
            guide_rect(GuideSpec(GuideKind.SIZE, 4, 2), 8, 8, fit=False), (2, 3, 4, 2)
        )

    def test_unfitted_size_guide_may_exceed_output(self) -> None:
        self.assertEqual(
            guide_rect(GuideSpec(GuideKind.SIZE, 12, 8), 8, 8, fit=False),
            (-2, 0, 12, 8),
        )

    def test_ratio_guide_is_largest_fit(self) -> None:
        wide = GuideSpec(GuideKind.RATIO, 16, 9)
        self.assertEqual(guide_rect(wide, 160, 160), (0, 35, 160, 90))
        tall = GuideSpec(GuideKind.RATIO, 1, 2)
        self.assertEqual(guide_rect(tall, 160, 90), (57, 0, 45, 90))

    def test_fitted_size_guide_is_largest_inside(self) -> None:
        self.assertEqual(guide_rect(GuideSpec(GuideKind.SIZE, 4, 2), 8, 8), (0, 2, 8, 4))
        big = GuideSpec(GuideKind.SIZE, 320, 240)
        self.assertEqual(guide_rect(big, 64, 48), (0, 0, 64, 48))
        self.assertEqual(guide_rect(GuideSpec(GuideKind.SIZE, 1, 1), 64, 48), (8, 0, 48, 48))

    def test_ratio_guide_ignores_fit_off(self) -> None:
        wide = GuideSpec(GuideKind.RATIO, 16, 9)
        self.assertEqual(guide_rect(wide, 160, 160, fit=False), (0, 35, 160, 90))
        self.assertTrue(is_fitted(wide, False))
        self.assertFalse(is_fitted(GuideSpec(GuideKind.SIZE, 16, 9), False))


class PreviewGuideOverlayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = _ensure_app()

    def setUp(self) -> None:
        self.window = MainWindow()
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.temp = Path(temp_dir.name)

    def tearDown(self) -> None:
        self.window.close()

    def _load(self, size: tuple[int, int]) -> None:
        path = self.temp / "gray.gif"
        Image.new("RGB", size, _GRAY).save(path, format="GIF")
        self.window.set_input_path(path)

    def _framed(self, target: QSize) -> QImage:
        return self.window.preview_widget.framed_pixmap(target).toImage()

    def test_three_rows_default_visible_fitted_and_empty(self) -> None:
        self.assertEqual(len(self.window.guide_edits), 3)
        self.assertEqual(len(self.window.guide_fit_checks), 3)
        self.assertTrue(all(c.isChecked() for c in self.window.guide_visible_checks))
        self.assertTrue(all(c.isChecked() for c in self.window.guide_fit_checks))
        self.assertTrue(all(c.isEnabled() for c in self.window.guide_fit_checks))
        self.assertEqual(self.window.preview_widget.guides(), ())

    def test_unfitted_size_guide_is_dashed_one_pixel_outline(self) -> None:
        self._load((8, 8))
        self.window.guide_fit_checks[0].setChecked(False)
        self.window.guide_edits[0].setText("4x4")

        image = self._framed(QSize(80, 80))
        # Output (2,2)-(6,6) at 10x -> device pixels 20..59.
        left = _column(image, 20, range(20, 60))
        self.assertIn(_rgb_of(0), left)
        self.assertIn(_GRAY, left)  # gaps: dashed
        self.assertIn(_rgb_of(0), _column(image, 59, range(20, 60)))
        self.assertIn(_rgb_of(0), _row(image, 20, range(20, 60)))
        self.assertIn(_rgb_of(0), _row(image, 59, range(20, 60)))
        # Exactly one pixel wide.
        self.assertEqual(set(_column(image, 19, range(0, 80))), {_GRAY})
        self.assertEqual(set(_column(image, 21, range(22, 58))), {_GRAY})

    def test_fitted_guide_is_solid_and_largest_inside(self) -> None:
        self._load((8, 8))
        self.window.guide_edits[0].setText("40x20")

        # 40x20 fitted into 8x8 -> (0,2,8,4): device y 20..59, x 0..79.
        image = self._framed(QSize(80, 80))
        self.assertEqual(set(_row(image, 20, range(0, 80))), {_rgb_of(0)})
        self.assertEqual(set(_row(image, 59, range(0, 80))), {_rgb_of(0)})
        self.assertEqual(set(_column(image, 0, range(20, 60))), {_rgb_of(0)})
        self.assertEqual(set(_row(image, 21, range(1, 79))), {_GRAY})
        self.assertEqual(set(_row(image, 19, range(0, 80))), {_GRAY})

    def test_preview_grows_so_an_overflowing_guide_is_fully_visible(self) -> None:
        self._load((8, 8))
        self.window.guide_fit_checks[0].setChecked(False)
        self.window.guide_edits[0].setText("16x4")

        # View = stage (0..8) U guide (-4..12, 2..6) -> 16x8 units -> 80x40 px.
        image = self._framed(QSize(80, 80))
        self.assertEqual((image.width(), image.height()), (80, 40))
        for x in (0, 79):  # both short edges are on screen now, dashed
            edge = _column(image, x, range(10, 30))
            self.assertIn(_rgb_of(0), edge)
        self.assertIn(_rgb_of(0), _row(image, 10, range(0, 80)))
        self.assertIn(_rgb_of(0), _row(image, 29, range(0, 80)))
        # Stage is x 20..59; outside it nothing is painted.
        self.assertEqual(_rgb(image, 40, 2), _GRAY)
        self.assertEqual(image.pixelColor(5, 2).alpha(), 0)

    def test_view_is_just_the_stage_when_guides_fit_inside(self) -> None:
        self._load((8, 4))
        self.window.guide_edits[0].setText("1:1")
        image = self._framed(QSize(80, 80))
        self.assertEqual((image.width(), image.height()), (80, 40))

    def test_ratio_locks_fit_on(self) -> None:
        fit = self.window.guide_fit_checks[0]
        fit.setChecked(False)
        self.window.guide_edits[0].setText("16:9")
        self.assertTrue(fit.isChecked())
        self.assertFalse(fit.isEnabled())
        self.assertTrue(self.window.preview_widget.guides()[0].fit)

        self.window.guide_edits[0].setText("16:")
        self.assertTrue(fit.isEnabled())
        self.window.guide_edits[0].setText("16x9")
        self.assertTrue(fit.isEnabled())

    def test_fit_is_toggled_per_guide(self) -> None:
        self._load((8, 8))
        self.window.guide_edits[0].setText("4x2")
        self.window.guide_edits[1].setText("4x2")
        self.window.guide_fit_checks[1].setChecked(False)
        fits = [g.fit for g in self.window.preview_widget.guides()]
        self.assertEqual(fits, [True, False])

        self.window.guide_fit_checks[0].setChecked(False)
        fits = [g.fit for g in self.window.preview_widget.guides()]
        self.assertEqual(fits, [False, False])

    def test_three_guides_use_red_blue_green(self) -> None:
        self._load((8, 8))
        self.window.guide_fit_checks[0].setChecked(False)
        self.window.guide_fit_checks[2].setChecked(False)
        self.window.guide_edits[0].setText("4x4")
        self.window.guide_edits[1].setText("2:1")
        self.window.guide_edits[2].setText("6x6")

        image = self._framed(QSize(80, 80))
        self.assertIn(_rgb_of(0), _column(image, 20, range(25, 55)))
        # 2:1 in 8x8 -> (0,2,8,4): top edge at y=20.
        self.assertIn(_rgb_of(1), _row(image, 20, range(0, 10)))
        # 6x6 -> (1,1,6,6): left edge at x=10.
        self.assertIn(_rgb_of(2), _column(image, 10, range(25, 55)))

    def test_unchecking_hides_and_rechecking_shows(self) -> None:
        self._load((8, 8))
        self.window.guide_edits[0].setText("4x4")
        self.window.guide_visible_checks[0].setChecked(False)
        self.assertEqual(self.window.preview_widget.guides(), ())
        self.assertEqual(set(_row(self._framed(QSize(80, 80)), 0, range(80))), {_GRAY})

        self.window.guide_visible_checks[0].setChecked(True)
        self.assertEqual(
            set(_row(self._framed(QSize(80, 80)), 0, range(80))), {_rgb_of(0)}
        )

    def test_invalid_text_draws_nothing_and_is_flagged(self) -> None:
        self._load((8, 8))
        edit = self.window.guide_edits[1]
        edit.setText("16:")
        self.assertEqual(self.window.preview_widget.guides(), ())
        self.assertNotEqual(edit.styleSheet(), "")

        edit.setText("16:9")
        self.assertEqual(len(self.window.preview_widget.guides()), 1)
        self.assertEqual(edit.styleSheet(), "")

    def test_guides_follow_output_pixels_in_fill_mode(self) -> None:
        self._load((8, 4))
        self.window.output_width_spin.setValue(4)
        self.window.output_height_spin.setValue(4)
        self.window.scale_fill_radio.setChecked(True)
        self.window.guide_fit_checks[0].setChecked(False)
        self.window.guide_edits[0].setText("2x2")

        # Stage is the 8x4 source at 10x; the 4x4 output is source x 2..6.
        # Output (1,1,2,2) -> device x 30..49, y 10..29.
        image = self._framed(QSize(80, 40))
        self.assertIn(_rgb_of(0), _column(image, 30, range(10, 30)))
        self.assertIn(_rgb_of(0), _column(image, 49, range(10, 30)))
        self.assertIn(_rgb_of(0), _row(image, 10, range(30, 50)))
        self.assertEqual(_rgb(image, 40, 20), _GRAY)

        # Fitted 2x2 fills the 4x4 output: its edges are the crop window.
        self.window.guide_fit_checks[0].setChecked(True)
        image = self._framed(QSize(80, 40))
        self.assertEqual(set(_column(image, 20, range(1, 39))), {_rgb_of(0)})
        self.assertEqual(set(_column(image, 59, range(1, 39))), {_rgb_of(0)})

    def test_preview_button_needs_a_drawn_guide(self) -> None:
        self._load((8, 8))
        button = self.window.guide_preview_buttons[0]
        self.assertFalse(button.isEnabled())
        self.window.guide_edits[0].setText("4x4")
        self.assertTrue(button.isEnabled())

        button.setChecked(True)
        self.window.guide_visible_checks[0].setChecked(False)
        self.assertFalse(button.isEnabled())
        self.assertFalse(button.isChecked())

        self.window.guide_visible_checks[0].setChecked(True)
        button.setChecked(True)
        self.window.guide_edits[0].setText("4x")
        self.assertFalse(button.isEnabled())
        self.assertFalse(button.isChecked())

    def test_preview_darkens_outside_the_guide_only(self) -> None:
        self._load((8, 8))
        self.window.guide_fit_checks[0].setChecked(False)
        self.window.guide_edits[0].setText("4x4")
        self.window.guide_preview_buttons[0].setChecked(True)
        self.assertTrue(self.window.preview_widget.guides()[0].focused)

        image = self._framed(QSize(80, 80))
        inside = image.pixelColor(40, 40)
        outside = image.pixelColor(5, 5)
        self.assertEqual((inside.red(), inside.green(), inside.blue()), _GRAY)
        self.assertLess(outside.red(), 60)
        self.assertEqual(outside.red(), outside.blue())
        self.assertIn(_rgb_of(0), _column(image, 20, range(20, 60)))  # line stays bright

        self.window.guide_preview_buttons[0].setChecked(False)
        self.assertEqual(_rgb(self._framed(QSize(80, 80)), 5, 5), _GRAY)

    def test_only_one_guide_is_previewed(self) -> None:
        self._load((8, 8))
        for edit in self.window.guide_edits:
            edit.setText("4x4")
        buttons = self.window.guide_preview_buttons
        buttons[0].setChecked(True)
        buttons[2].setChecked(True)
        self.assertEqual([b.isChecked() for b in buttons], [False, False, True])
        focused = [g.focused for g in self.window.preview_widget.guides()]
        self.assertEqual(focused, [False, False, True])

    def test_preview_also_darkens_view_area_past_the_output(self) -> None:
        self._load((8, 8))
        self.window.guide_fit_checks[0].setChecked(False)
        self.window.guide_edits[0].setText("16x4")
        self.window.guide_edits[1].setText("1:1")
        self.window.guide_preview_buttons[1].setChecked(True)

        image = self._framed(QSize(80, 80))
        # (5, 2) is outside the stage (transparent before) and outside 1:1.
        self.assertGreater(image.pixelColor(5, 2).alpha(), 0)
        self.assertEqual(_rgb(image, 40, 20), _GRAY)  # inside the 1:1 guide

    def test_guides_survive_loading_another_gif(self) -> None:
        self._load((8, 8))
        self.window.guide_edits[0].setText("4x4")
        self._load((16, 16))
        self.assertEqual(len(self.window.preview_widget.guides()), 1)


if __name__ == "__main__":
    unittest.main()
