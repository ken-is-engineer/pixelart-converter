"""UX behaviour of the main window: naming, overwrite, zoom, frames, results."""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from PySide6.QtCore import QMimeData, QPointF, QSettings, Qt, QUrl
from PySide6.QtGui import QDropEvent
from PySide6.QtWidgets import QApplication

from pixelart_converter.errors import ErrorCode
from pixelart_converter.models import OutputFormat, ScaleMode, SingleFrame
from pixelart_converter.ui.main_window import MainWindow
from pixelart_converter.ui.preview import (
    GifFrameReader,
    is_whole_scale,
    load_gif_preview,
    output_scale_factors,
)
from test_main_window_convert import FakeConversionService


def _ensure_app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _write_gif(path: Path, size=(8, 4), frames: int = 3, duration: int = 100) -> Path:
    images = [Image.new("RGB", size, (60 * i, 0, 255 - 60 * i)) for i in range(frames)]
    images[0].save(
        path,
        format="GIF",
        save_all=True,
        append_images=images[1:],
        duration=duration,
        loop=0,
    )
    return path


class _WindowTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = _ensure_app()

    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name)
        self.service = FakeConversionService(hold=False)
        self.window = MainWindow(service=self.service)
        self.gif = _write_gif(self.temp / "walk.gif")

    def tearDown(self) -> None:
        self._pump_until(lambda: self.window.conversion_worker is None)
        self.window.close()

    def _pump_until(self, predicate, timeout: float = 2.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail("condition not met before timeout")

    def _convert_and_wait(self) -> None:
        self.window.convert_button.click()
        self._pump_until(lambda: not self.window.is_converting)
        self._pump_until(lambda: self.window.conversion_worker is None)


class OutputNamingTest(_WindowTestCase):
    def test_suggested_name_follows_the_format(self) -> None:
        self.window.set_input_path(self.gif)
        self.assertEqual(self.window.output_path_edit.text(), str(self.temp / "walk-video.mp4"))
        self.window.set_output_format(OutputFormat.PNG)
        self.assertEqual(self.window.output_path_edit.text(), str(self.temp / "walk-image.png"))
        self.window.set_output_format(OutputFormat.JPEG)
        self.assertEqual(self.window.output_path_edit.text(), str(self.temp / "walk-image.jpg"))
        self.window.set_output_format(OutputFormat.GIF)
        self.assertEqual(
            self.window.output_path_edit.text(), str(self.temp / "walk-converted.gif")
        )

    def test_typed_name_keeps_its_folder_and_stem(self) -> None:
        self.window.set_input_path(self.gif)
        custom = self.temp / "out" / "hero.mp4"
        self.window.output_path_edit.setText(str(custom))
        self.window.set_output_format(OutputFormat.PNG)
        self.assertEqual(self.window.output_path_edit.text(), str(custom.with_suffix(".png")))

    def test_mismatched_extension_is_refused_before_converting(self) -> None:
        self.window.set_input_path(self.gif)
        self.window.set_output_format(OutputFormat.PNG)
        self.window.output_path_edit.setText(str(self.temp / "frame.mp4"))
        self.window.convert_button.click()
        self.assertFalse(self.service.jobs)
        self.assertEqual(self.window.last_error.code, ErrorCode.OUTPUT_PATH)
        self.assertIn(".png", self.window._error_label.text())

    def test_output_cannot_be_the_input(self) -> None:
        self.window.set_input_path(self.gif)
        self.window.set_output_format(OutputFormat.GIF)
        self.window.output_path_edit.setText(str(self.gif))
        self.window.convert_button.click()
        self.assertFalse(self.service.jobs)
        self.assertEqual(self.window.last_error.code, ErrorCode.OUTPUT_PATH)


class OverwriteTest(_WindowTestCase):
    def test_existing_file_asks_and_declining_does_not_convert(self) -> None:
        self.window.set_input_path(self.gif)
        (self.temp / "walk-video.mp4").write_bytes(b"old")
        with patch.object(MainWindow, "_confirm_overwrite", return_value=False) as ask:
            self.window.convert_button.click()
        ask.assert_called_once()
        self.assertEqual(ask.call_args.args[0], [self.temp / "walk-video.mp4"])
        self.assertFalse(self.window.is_converting)
        self.assertFalse(self.service.jobs)

    def test_accepting_replaces(self) -> None:
        self.window.set_input_path(self.gif)
        (self.temp / "walk-video.mp4").write_bytes(b"old")
        with patch.object(MainWindow, "_confirm_overwrite", return_value=True):
            self._convert_and_wait()
        self.assertEqual(len(self.service.jobs), 1)

    def test_sequence_checks_numbered_files(self) -> None:
        self.window.set_input_path(self.gif)
        self.window.set_output_format(OutputFormat.PNG)
        self.window.frame_all_radio.setChecked(True)
        (self.temp / "walk-image_000.png").write_bytes(b"old")
        with patch.object(MainWindow, "_confirm_overwrite", return_value=False) as ask:
            self.window.convert_button.click()
        self.assertEqual(ask.call_args.args[0], [self.temp / "walk-image_000.png"])

    def test_no_question_when_nothing_exists(self) -> None:
        self.window.set_input_path(self.gif)
        with patch.object(MainWindow, "_confirm_overwrite") as ask:
            self._convert_and_wait()
        ask.assert_not_called()


class ZoomTest(_WindowTestCase):
    def test_scale_factors(self) -> None:
        self.assertEqual(output_scale_factors(32, 24, 64, 64, ScaleMode.FIT), (2.0, 2.0))
        self.assertEqual(output_scale_factors(32, 24, 96, 96, ScaleMode.FILL), (4.0, 4.0))
        self.assertEqual(output_scale_factors(32, 24, 100, 100, ScaleMode.PAD), (1.0, 1.0))
        sx, sy = output_scale_factors(32, 24, 100, None, ScaleMode.FIT)
        self.assertAlmostEqual(sx, 3.125)
        self.assertFalse(is_whole_scale(sx))
        self.assertTrue(is_whole_scale(3.0))
        self.assertFalse(is_whole_scale(0.5))

    def test_preset_multiplies_the_source(self) -> None:
        self.window.set_input_path(self.gif)
        self.window.scale_preset_buttons[3].click()
        self.assertEqual(self.window.output_width_spin.value(), 24)
        self.assertEqual(self.window.output_height_spin.value(), 12)
        self.assertTrue(self.window.scale_preset_buttons[3].isChecked())
        self.assertFalse(self.window.scale_preset_buttons[1].isChecked())
        self.assertIn("3×3", self.window.scale_factor_label.text())

    def test_non_integer_size_warns(self) -> None:
        self.window.set_input_path(self.gif)
        self.window.output_width_spin.setValue(20)
        self.window.output_height_spin.setValue(10)
        self.assertIn("not a whole number", self.window.scale_factor_label.text())
        self.assertFalse(any(b.isChecked() for b in self.window.scale_preset_buttons.values()))

    def test_next_gif_keeps_the_zoom(self) -> None:
        self.window.set_input_path(self.gif)
        self.window.apply_scale_preset(4)
        other = _write_gif(self.temp / "jump.gif", size=(5, 5), frames=1)
        self.window.set_input_path(other)
        self.assertEqual(self.window.output_width_spin.value(), 20)
        self.assertEqual(self.window.output_height_spin.value(), 20)

    def test_custom_size_resets_to_original_on_next_gif(self) -> None:
        self.window.set_input_path(self.gif)
        self.window.output_width_spin.setValue(100)
        other = _write_gif(self.temp / "jump.gif", size=(5, 5), frames=1)
        self.window.set_input_path(other)
        self.assertEqual(self.window.output_width_spin.value(), 5)

    def test_keep_aspect_links_width_and_height(self) -> None:
        self.window.set_input_path(self.gif)  # 8x4
        self.window.aspect_lock_check.setChecked(True)
        self.window.output_width_spin.setValue(40)
        self.assertEqual(self.window.output_height_spin.value(), 20)
        self.window.output_height_spin.setValue(6)
        self.assertEqual(self.window.output_width_spin.value(), 12)

    def test_pad_color_is_disabled_when_unused(self) -> None:
        self.window.set_input_path(self.gif)
        self.assertTrue(self.window.pad_color_button.isEnabled())
        self.window.scale_fill_radio.setChecked(True)
        self.assertFalse(self.window.pad_color_button.isEnabled())
        self.assertFalse(self.window.pick_pad_color_button.isEnabled())
        self.assertFalse(self.window.pad_color_hint.isHidden())
        self.window.scale_pad_radio.setChecked(True)
        self.assertTrue(self.window.pad_color_button.isEnabled())
        self.assertTrue(self.window.pad_color_hint.isHidden())


class FramesTest(_WindowTestCase):
    def test_metadata_and_frames(self) -> None:
        data = load_gif_preview(self.gif)
        self.assertEqual(data.frame_count, 3)
        self.assertEqual(data.durations_ms, (100, 100, 100))
        self.assertAlmostEqual(data.total_duration_seconds, 0.3)
        reader = GifFrameReader(self.gif, 3)
        first = reader.pixmap(0).toImage().pixelColor(0, 0)
        last = reader.pixmap(2).toImage().pixelColor(0, 0)
        self.assertNotEqual(first.rgb(), last.rgb())

    def test_slider_and_single_frame_stay_in_step(self) -> None:
        self.window.set_input_path(self.gif)
        self.assertEqual(self.window.frame_index_spin.maximum(), 2)
        self.assertEqual(self.window.frame_slider.maximum(), 2)
        self.window.frame_slider.setValue(2)
        self.assertEqual(self.window.frame_index_spin.value(), 2)
        self.assertIn("2 / 2", self.window.frame_position_label.text())
        self.window.frame_index_spin.setValue(1)
        self.assertEqual(self.window.frame_slider.value(), 1)
        self.window.set_output_format(OutputFormat.PNG)
        self.assertEqual(self.window.build_job().output.frames, SingleFrame(1))

    def test_preview_shows_the_selected_frame(self) -> None:
        self.window.set_input_path(self.gif)
        before = self.window.preview_widget._image.pixelColor(0, 0).rgb()
        self.window.frame_slider.setValue(2)
        after = self.window.preview_widget._image.pixelColor(0, 0).rgb()
        self.assertNotEqual(before, after)

    def test_frame_list_out_of_range_is_flagged(self) -> None:
        self.window.set_input_path(self.gif)
        self.window.set_output_format(OutputFormat.PNG)
        self.window.frame_list_radio.setChecked(True)
        self.window.frame_list_edit.setText("0,1")
        self.assertEqual(self.window.frame_list_edit.toolTip(), "")
        self.window.frame_list_edit.setText("0,5")
        self.assertIn("0 to 2", self.window.frame_list_edit.toolTip())

    def test_mp4_length_is_explained(self) -> None:
        self.window.set_input_path(self.gif)
        self.window.mp4_loop_spin.setValue(3)
        self.assertIn("0.90 s", self.window.mp4_length_label.text())
        self.assertIn("0.30 s", self.window.source_info_label.text())


class ProgressAndResultTest(_WindowTestCase):
    def test_progress_shows_percentage_when_length_is_known(self) -> None:
        self.service._hold = True
        self.service._progress = 0.15
        self.window.set_input_path(self.gif)
        self.window.mp4_loop_spin.setValue(1)
        self.window.convert_button.click()
        self._pump_until(lambda: "%" in self.window.progress_label.text())
        self.assertIn("50%", self.window.progress_label.text())
        self.assertEqual(self.window.progress_bar.maximum(), 1000)
        self.assertEqual(self.window.progress_bar.value(), 500)
        self.assertFalse(self.window.progress_bar.isHidden())
        self.service.release.set()
        self._pump_until(lambda: not self.window.is_converting)

    def test_success_offers_reveal_and_open(self) -> None:
        self.window.set_input_path(self.gif)
        self.assertTrue(self.window.reveal_button.isHidden())
        self._convert_and_wait()
        self.assertEqual(self.window.progress_label.text(), "Done")
        self.assertTrue(self.window.progress_bar.isHidden())
        self.assertFalse(self.window.reveal_button.isHidden())
        self.assertIn("walk-video.mp4", self.window.result_label.text())
        with patch("pixelart_converter.ui.main_window.reveal_in_file_manager") as reveal:
            self.window.reveal_button.click()
        reveal.assert_called_once_with(self.temp / "walk-video.mp4")

    def test_sequence_result_points_at_the_first_file(self) -> None:
        self.window.set_input_path(self.gif)
        self.window.set_output_format(OutputFormat.PNG)
        self.window.frame_all_radio.setChecked(True)
        self._convert_and_wait()
        with patch("pixelart_converter.ui.main_window.open_file") as opener:
            self.window.open_output_button.click()
        opener.assert_called_once_with(self.temp / "walk-image_000.png")

    def test_new_gif_hides_the_previous_result(self) -> None:
        self.window.set_input_path(self.gif)
        self._convert_and_wait()
        self.window.set_input_path(_write_gif(self.temp / "next.gif"))
        self.assertTrue(self.window.reveal_button.isHidden())

    def test_progress_bar_hidden_when_idle(self) -> None:
        self.assertTrue(self.window.progress_bar.isHidden())


class InputTest(_WindowTestCase):
    def _drop(self, *paths: Path) -> QDropEvent:
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
        event = QDropEvent(
            QPointF(10, 10),
            Qt.DropAction.CopyAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        self.window.dropEvent(event)
        return event

    def test_dropping_a_gif_opens_it(self) -> None:
        self._drop(self.gif)
        self.assertEqual(self.window.input_path, str(self.gif))
        self.assertIn("walk.gif", self.window.windowTitle())

    def test_dropping_other_files_is_ignored(self) -> None:
        other = self.temp / "notes.txt"
        other.write_text("x", encoding="utf-8")
        self._drop(other)
        self._drop(self.gif, self.gif)
        self.assertIsNone(self.window.input_path)

    def test_empty_preview_click_opens_the_picker(self) -> None:
        with patch.object(MainWindow, "_on_browse") as browse:
            window = MainWindow(service=self.service)
            window.preview_widget.emptyClicked.emit()
            window.close()
        browse.assert_called_once()

    def test_shortcuts_follow_the_buttons(self) -> None:
        self.assertFalse(self.window.convert_action.isEnabled())
        self.window.set_input_path(self.gif)
        self.assertTrue(self.window.convert_action.isEnabled())
        self.assertFalse(self.window.cancel_action.isEnabled())

    def test_long_path_is_elided_but_kept(self) -> None:
        self.window.set_input_path(self.gif)
        self.window.path_label.resize(60, 20)
        self.app.processEvents()
        self.assertEqual(self.window.path_label.text(), str(self.gif))
        self.assertEqual(self.window.path_label.toolTip(), str(self.gif))

    def test_cancelled_message_is_not_styled_as_an_error(self) -> None:
        self.service._hold = True
        self.window.set_input_path(self.gif)
        self.window.convert_button.click()
        self.assertTrue(self.service.started.wait(timeout=2))
        self.window.cancel_button.click()
        self._pump_until(lambda: not self.window.is_converting)
        self.assertNotIn("#fdecea", self.window._error_label.styleSheet())


class RememberedOptionsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = _ensure_app()

    def test_options_survive_a_restart(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            ini = str(Path(temp) / "settings.ini")
            gif = _write_gif(Path(temp) / "walk.gif")
            window = MainWindow(settings=QSettings(ini, QSettings.Format.IniFormat))
            window.set_input_path(gif)
            window.set_output_format(OutputFormat.PNG)
            window.frame_all_radio.setChecked(True)
            window.scale_pad_radio.setChecked(True)
            window.apply_scale_preset(2)
            window.strip_metadata_check.setChecked(True)
            window.guides_toggle.setChecked(True)
            window._settings.sync()
            window.close()

            again = MainWindow(settings=QSettings(ini, QSettings.Format.IniFormat))
            self.assertIs(again.current_output_format(), OutputFormat.PNG)
            self.assertTrue(again.frame_all_radio.isChecked())
            self.assertIs(again.current_scale_mode(), ScaleMode.PAD)
            self.assertTrue(again.strip_metadata_check.isChecked())
            self.assertTrue(again.guides_toggle.isChecked())
            self.assertEqual(again.output_width_spin.value(), 16)
            self.assertEqual(again.output_path_edit.text(), str(Path(temp) / "walk-image.png"))
            again.close()


if __name__ == "__main__":
    unittest.main()
