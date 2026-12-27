"""The last GIF and the guide settings survive a restart (QSettings)."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from pixelart_converter.ui.main_window import MainWindow


def _ensure_app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


class MainWindowSettingsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = _ensure_app()

    def setUp(self) -> None:
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.temp = Path(temp_dir.name)
        self.ini = str(self.temp / "settings.ini")
        self.gif = self.temp / "art.gif"
        Image.new("RGB", (8, 4), "red").save(self.gif, format="GIF")
        self.windows: list[MainWindow] = []

    def tearDown(self) -> None:
        for window in self.windows:
            window.close()

    def _settings(self) -> QSettings:
        return QSettings(self.ini, QSettings.Format.IniFormat)

    def _open(self) -> MainWindow:
        window = MainWindow(settings=self._settings())
        self.windows.append(window)
        return window

    def _restart(self, window: MainWindow) -> MainWindow:
        window._settings.sync()
        window.close()
        return self._open()

    def test_first_run_has_defaults(self) -> None:
        window = self._open()
        self.assertIsNone(window.input_path)
        self.assertEqual([e.text() for e in window.guide_edits], ["", "", ""])
        self.assertTrue(all(c.isChecked() for c in window.guide_visible_checks))
        self.assertTrue(all(c.isChecked() for c in window.guide_fit_checks))

    def test_last_gif_is_reopened(self) -> None:
        window = self._open()
        window.set_input_path(self.gif)

        window = self._restart(window)
        self.assertEqual(window.input_path, str(self.gif))
        self.assertTrue(window.preview_widget.has_preview())
        self.assertEqual(window.output_path_edit.text(), str(self.temp / "art-video.mp4"))

    def test_missing_last_gif_is_not_reopened_but_seeds_the_dialog(self) -> None:
        window = self._open()
        window.set_input_path(self.gif)
        window._settings.sync()
        self.gif.unlink()

        window = self._restart(window)
        self.assertIsNone(window.input_path)
        with patch(
            "pixelart_converter.ui.main_window.QFileDialog.getOpenFileName",
            return_value=("", ""),
        ) as dialog:
            window._on_browse()
        self.assertEqual(dialog.call_args.args[2], str(self.temp))

    def test_guides_are_restored(self) -> None:
        window = self._open()
        window.guide_edits[0].setText("320x240")
        window.guide_fit_checks[0].setChecked(False)
        window.guide_edits[1].setText("16:9")
        window.guide_visible_checks[1].setChecked(False)
        window.guide_edits[2].setText("bad")

        window = self._restart(window)
        self.assertEqual(
            [e.text() for e in window.guide_edits], ["320x240", "16:9", "bad"]
        )
        self.assertEqual(
            [c.isChecked() for c in window.guide_fit_checks], [False, True, True]
        )
        self.assertEqual(
            [c.isChecked() for c in window.guide_visible_checks], [True, False, True]
        )
        self.assertFalse(window.guide_fit_checks[1].isEnabled())  # ratio stays locked
        self.assertNotEqual(window.guide_edits[2].styleSheet(), "")  # still flagged

    def test_restored_guides_draw_on_the_restored_gif(self) -> None:
        window = self._open()
        window.set_input_path(self.gif)
        window.guide_edits[0].setText("1:1")

        window = self._restart(window)
        guides = window.preview_widget.guides()
        self.assertEqual(len(guides), 1)
        self.assertTrue(window.preview_widget.has_preview())

    def test_without_settings_nothing_is_kept(self) -> None:
        window = MainWindow()
        self.windows.append(window)
        window.set_input_path(self.gif)
        window.guide_edits[0].setText("4x4")
        self.assertEqual(self._settings().allKeys(), [])


if __name__ == "__main__":
    unittest.main()
