from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import (
    QCoreApplication,
    QSettings,
    QSignalBlocker,
    Qt,
    QThread,
    QTimer,
    QUrl,
    Slot,
)
from PySide6.QtGui import (
    QAction,
    QCloseEvent,
    QColor,
    QDesktopServices,
    QDragEnterEvent,
    QDropEvent,
    QFont,
    QKeySequence,
)
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QColorDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from pixelart_converter.conversion.service import ConversionService
from pixelart_converter.errors import ConversionError, ErrorCode
from pixelart_converter.licenses import resolve_third_party_licenses_dir
from pixelart_converter.logging_config import get_logger
from pixelart_converter.models import (
    AllFrames,
    CommonOptions,
    ConversionJob,
    FrameRange,
    FrameSelection,
    GIFOutput,
    JPEGOutput,
    MP4Options,
    MP4Output,
    OutputFormat,
    PNGOutput,
    ScaleMode,
    SingleFrame,
)
from pixelart_converter.ui.guides import GuideKind, parse_guide
from pixelart_converter.ui.options import parse_frame_list
from pixelart_converter.ui.output_paths import (
    EXTENSIONS,
    default_output_path,
    existing_outputs,
    extension_matches,
    sequence_path,
    with_format_extension,
)
from pixelart_converter.ui.preview import (
    GifFrameReader,
    GifPreviewData,
    NearestNeighborPreview,
    PreviewGuide,
    is_whole_scale,
    load_gif_preview,
    output_scale_factors,
)
from pixelart_converter.ui.reveal import open_file, reveal_in_file_manager, reveal_label
from pixelart_converter.ui.widgets import ElidedLabel
from pixelart_converter.ui.worker import ConversionWorker

_logger = get_logger("ui")

_UNSET = "—"
_MAX_DIMENSION = 16384
_WINDOW_TITLE = "pixelart-converter"
# Whole-number zoom buttons offered next to Width / Height.
SCALE_PRESETS = (1, 2, 3, 4, 6, 8)
# A GIF delay of 0 plays at about 10 fps in browsers; do the same.
_DEFAULT_FRAME_DELAY_MS = 100
_MIN_FRAME_DELAY_MS = 20
# Guide 1 / 2 / 3 colors: red, blue, green (bright enough to read on black pad).
GUIDE_COLORS = (
    QColor(255, 48, 48),
    QColor(48, 128, 255),
    QColor(48, 220, 72),
)
# QSettings keys (see MainWindow(settings=...)).
_KEY_LAST_INPUT = "input/lastPath"
_KEY_GUIDE = "guides/{index}/{field}"
_KEY_GUIDES_EXPANDED = "guides/expanded"
_KEY_FORMAT = "output/format"
_KEY_MULTIPLIER = "output/multiplier"
_KEY_STRIP = "output/stripMetadata"
_KEY_MP4_MODE = "mp4/mode"
_KEY_MP4_LOOPS = "mp4/loops"
_KEY_MP4_DURATION = "mp4/duration"
_KEY_FRAME_MODE = "frames/mode"
_KEY_SCALE_MODE = "scale/mode"
_KEY_KEEP_ASPECT = "scale/keepAspect"
_KEY_PAD_COLOR = "scale/padColor"

_INVALID_FIELD_STYLE = "QLineEdit { color: #d33; }"
_WARNING_STYLE = "color: #b35c00;"
_OK_STYLE = "color: #2e7d32;"
_ERROR_BANNER_STYLE = (
    "QLabel { background: #fdecea; color: #8a1c1c; border: 1px solid #f5c2c0; "
    "border-radius: 4px; padding: 6px 8px; }"
)
_INFO_BANNER_STYLE = (
    "QLabel { background: palette(alternate-base); border: 1px solid palette(mid); "
    "border-radius: 4px; padding: 6px 8px; }"
)
_OUTPUT_FILTERS = {
    OutputFormat.MP4: "MP4 video (*.mp4)",
    OutputFormat.JPEG: "JPEG images (*.jpg *.jpeg)",
    OutputFormat.PNG: "PNG images (*.png)",
    OutputFormat.GIF: "GIF images (*.gif)",
}


class MainWindow(QMainWindow):
    """Main window: options, convert/cancel, and worker-thread progress (T4-3)."""

    def __init__(
        self,
        service: ConversionService | None = None,
        settings: QSettings | None = None,
    ) -> None:
        """``settings`` remembers the last GIF, the output options and the
        guides between runs; None (tests, smoke runs) keeps nothing."""
        super().__init__()
        self._settings = settings
        # Building the form fires change signals; nothing is saved until the
        # stored state has been read back (see _restore_settings).
        self._restoring = True
        self._loading_input = False
        self._adjusting_size = False
        self.setWindowTitle(_WINDOW_TITLE)
        self.resize(1040, 700)
        self.setAcceptDrops(True)

        self._service = service if service is not None else ConversionService()
        self._last_error: ConversionError | None = None
        self._input_path: str | None = None
        self._preview_data: GifPreviewData | None = None
        self._frames: GifFrameReader | None = None
        self._auto_output_path: str | None = None
        self._multiplier = 1
        self._converting = False
        self._thread: QThread | None = None
        self._worker: ConversionWorker | None = None
        self._job_output: Path | None = None
        self._job_is_sequence = False
        self._expected_seconds: float | None = None

        self._play_timer = QTimer(self)
        self._play_timer.setSingleShot(True)
        self._play_timer.timeout.connect(self._advance_playback)

        self._build_ui()
        self._build_menu_bar()
        self._sync_option_widgets()
        self._sync_preview_framing()
        self._restore_settings()

    # ------------------------------------------------------------------
    # Settings

    def _restore_settings(self) -> None:
        """Bring back options and guides, then reopen the last GIF if it still exists."""
        settings = self._settings
        if settings is None:
            self._restoring = False
            return
        self._restoring = True
        try:
            for index, (check, edit, fit) in enumerate(
                zip(self.guide_visible_checks, self.guide_edits, self.guide_fit_checks)
            ):
                check.setChecked(
                    settings.value(self._guide_key(index, "visible"), True, type=bool)
                )
                fit.setChecked(
                    settings.value(self._guide_key(index, "fit"), True, type=bool)
                )
                edit.setText(
                    settings.value(self._guide_key(index, "text"), "", type=str)
                )
            any_guide = any(edit.text().strip() for edit in self.guide_edits)
            self.guides_toggle.setChecked(
                settings.value(_KEY_GUIDES_EXPANDED, any_guide, type=bool)
            )

            fmt = settings.value(_KEY_FORMAT, OutputFormat.MP4.value, type=str)
            try:
                self.set_output_format(OutputFormat(fmt))
            except ValueError:
                pass
            if settings.value(_KEY_MP4_MODE, "loop", type=str) == "duration":
                self.mp4_duration_radio.setChecked(True)
            self.mp4_loop_spin.setValue(settings.value(_KEY_MP4_LOOPS, 1, type=int))
            self.mp4_duration_spin.setValue(
                settings.value(_KEY_MP4_DURATION, 1.0, type=float)
            )
            frame_mode = settings.value(_KEY_FRAME_MODE, "single", type=str)
            {
                "list": self.frame_list_radio,
                "all": self.frame_all_radio,
            }.get(frame_mode, self.frame_single_radio).setChecked(True)
            scale_mode = settings.value(_KEY_SCALE_MODE, ScaleMode.FIT.value, type=str)
            {
                ScaleMode.FILL.value: self.scale_fill_radio,
                ScaleMode.PAD.value: self.scale_pad_radio,
            }.get(scale_mode, self.scale_fit_radio).setChecked(True)
            self.aspect_lock_check.setChecked(
                settings.value(_KEY_KEEP_ASPECT, False, type=bool)
            )
            color = QColor(settings.value(_KEY_PAD_COLOR, "#000000", type=str))
            if color.isValid():
                self.set_pad_color(color)
            self.strip_metadata_check.setChecked(
                settings.value(_KEY_STRIP, False, type=bool)
            )
            self._multiplier = max(0, settings.value(_KEY_MULTIPLIER, 1, type=int))
        finally:
            self._restoring = False
        last = self._last_input_path()
        if last is not None and last.is_file():
            self.set_input_path(last)

    @staticmethod
    def _guide_key(index: int, field: str) -> str:
        return _KEY_GUIDE.format(index=index + 1, field=field)

    def _last_input_path(self) -> Path | None:
        if self._settings is None:
            return None
        value = self._settings.value(_KEY_LAST_INPUT, "", type=str)
        return Path(value) if value else None

    def _save_guides(self) -> None:
        if self._settings is None or self._restoring:
            return
        for index, (check, edit, fit) in enumerate(
            zip(self.guide_visible_checks, self.guide_edits, self.guide_fit_checks)
        ):
            self._settings.setValue(self._guide_key(index, "text"), edit.text())
            self._settings.setValue(self._guide_key(index, "visible"), check.isChecked())
            self._settings.setValue(self._guide_key(index, "fit"), fit.isChecked())

    def _save_options(self) -> None:
        settings = self._settings
        if settings is None or self._restoring:
            return
        settings.setValue(_KEY_FORMAT, self.current_output_format().value)
        settings.setValue(
            _KEY_MP4_MODE, "loop" if self.mp4_loop_radio.isChecked() else "duration"
        )
        settings.setValue(_KEY_MP4_LOOPS, self.mp4_loop_spin.value())
        settings.setValue(_KEY_MP4_DURATION, self.mp4_duration_spin.value())
        if self.frame_all_radio.isChecked():
            frame_mode = "all"
        elif self.frame_list_radio.isChecked():
            frame_mode = "list"
        else:
            frame_mode = "single"
        settings.setValue(_KEY_FRAME_MODE, frame_mode)
        settings.setValue(_KEY_SCALE_MODE, self.current_scale_mode().value)
        settings.setValue(_KEY_KEEP_ASPECT, self.aspect_lock_check.isChecked())
        settings.setValue(_KEY_PAD_COLOR, self._pad_color.name())
        settings.setValue(_KEY_STRIP, self.strip_metadata_check.isChecked())
        settings.setValue(_KEY_MULTIPLIER, self._multiplier)
        settings.setValue(_KEY_GUIDES_EXPANDED, self.guides_toggle.isChecked())

    # ------------------------------------------------------------------
    # Menus

    def _build_menu_bar(self) -> None:
        file_menu = self.menuBar().addMenu(self.tr("File"))
        self.open_action = QAction(self.tr("Open GIF..."), self)
        self.open_action.setObjectName("openAction")
        self.open_action.setShortcut(QKeySequence.StandardKey.Open)
        self.open_action.triggered.connect(self._on_browse)
        file_menu.addAction(self.open_action)
        file_menu.addSeparator()

        self.convert_action = QAction(self.tr("Convert"), self)
        self.convert_action.setObjectName("convertAction")
        self.convert_action.setShortcuts(
            [QKeySequence("Ctrl+Return"), QKeySequence("Ctrl+Enter")]
        )
        self.convert_action.setEnabled(False)
        self.convert_action.triggered.connect(self._on_convert)
        file_menu.addAction(self.convert_action)

        self.cancel_action = QAction(self.tr("Cancel conversion"), self)
        self.cancel_action.setObjectName("cancelAction")
        # Only enabled while converting, so Esc still leaves color pick mode.
        self.cancel_action.setShortcuts(
            [QKeySequence(Qt.Key.Key_Escape), QKeySequence("Ctrl+.")]
        )
        self.cancel_action.setEnabled(False)
        self.cancel_action.triggered.connect(self._on_cancel)
        file_menu.addAction(self.cancel_action)
        file_menu.addSeparator()

        quit_action = QAction(self.tr("Quit"), self)
        quit_action.setShortcut(QKeySequence.StandardKey.Quit)
        quit_action.setMenuRole(QAction.MenuRole.QuitRole)
        quit_action.triggered.connect(self.close)
        file_menu.addAction(quit_action)

        help_menu = self.menuBar().addMenu(self.tr("Help"))
        self.third_party_licenses_action = QAction(
            self.tr("Third-party licenses"),
            self,
        )
        self.third_party_licenses_action.setObjectName("thirdPartyLicensesAction")
        self.third_party_licenses_action.triggered.connect(
            self._on_show_third_party_licenses
        )
        help_menu.addAction(self.third_party_licenses_action)

    def _on_show_third_party_licenses(self) -> None:
        try:
            licenses_dir = resolve_third_party_licenses_dir()
        except FileNotFoundError:
            QMessageBox.warning(
                self,
                self.tr("Third-party licenses"),
                self.tr("License files are not available in this installation."),
            )
            return

        opened = QDesktopServices.openUrl(QUrl.fromLocalFile(str(licenses_dir)))
        if not opened:
            QMessageBox.information(
                self,
                self.tr("Third-party licenses"),
                self.tr(
                    "License files are located at:\n{0}\n\n"
                    "Open NOTICE.txt in that folder to read the notices."
                ).format(licenses_dir),
            )

    # ------------------------------------------------------------------
    # Layout

    def _build_ui(self) -> None:
        central = QWidget(self)
        root = QVBoxLayout(central)

        body = QHBoxLayout()
        self._input_panel = self._build_input_panel()
        self._options_panel = self._build_options_panel()
        body.addWidget(self._input_panel, stretch=3)
        body.addWidget(self._options_panel, stretch=2)
        root.addLayout(body, stretch=1)
        root.addWidget(self._build_actions_bar())
        self._connect_option_signals()

        self.setCentralWidget(central)

    def _build_input_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)

        picker_row = QHBoxLayout()
        self._browse_button = QPushButton(self.tr("Select GIF..."))
        self._browse_button.setToolTip(self.tr("Open a GIF (you can also drop one here)"))
        self._browse_button.clicked.connect(self._on_browse)
        self.path_label = ElidedLabel(self.tr("No file selected"))
        self.path_label.setObjectName("inputPathLabel")
        picker_row.addWidget(self._browse_button)
        picker_row.addWidget(self.path_label, stretch=1)
        layout.addLayout(picker_row)

        self.preview_widget = NearestNeighborPreview(panel)
        self.preview_widget.setObjectName("gifPreview")
        self.preview_widget.set_placeholder_text(
            self.tr("Drop a GIF here\nor click to choose one")
        )
        self.preview_widget.emptyClicked.connect(self._on_browse)
        layout.addWidget(self.preview_widget, stretch=1)
        layout.addWidget(self._build_frame_bar())

        self.source_info_label = QLabel(_UNSET)
        self.source_info_label.setObjectName("sourceInfoLabel")
        self.source_info_label.hide()
        layout.addWidget(self.source_info_label)

        self.preview_status_label = QLabel("")
        self.preview_status_label.setObjectName("previewStatusLabel")
        self.preview_status_label.setWordWrap(True)
        self.preview_status_label.setStyleSheet(_WARNING_STYLE)
        self.preview_status_label.hide()
        layout.addWidget(self.preview_status_label)

        layout.addWidget(self._build_guides_section())
        return panel

    def _build_frame_bar(self) -> QWidget:
        bar = QWidget()
        bar.setObjectName("frameBar")
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 0, 0, 0)
        self.frame_play_button = QToolButton()
        self.frame_play_button.setObjectName("framePlayButton")
        self.frame_play_button.setCheckable(True)
        self.frame_play_button.setText("▶")
        self.frame_play_button.setToolTip(self.tr("Play / pause the animation"))
        self.frame_play_button.toggled.connect(self._on_play_toggled)
        self.frame_slider = QSlider(Qt.Orientation.Horizontal)
        self.frame_slider.setObjectName("frameSlider")
        self.frame_slider.setRange(0, 0)
        self.frame_slider.setToolTip(
            self.tr("Step through the frames (also sets the JPEG / PNG single frame)")
        )
        self.frame_slider.valueChanged.connect(self._on_frame_slider_changed)
        self.frame_position_label = QLabel("")
        self.frame_position_label.setObjectName("framePositionLabel")
        self.frame_position_label.setMinimumWidth(
            self.frame_position_label.fontMetrics().horizontalAdvance("Frame 0000 / 0000") + 8
        )
        row.addWidget(self.frame_play_button)
        row.addWidget(self.frame_slider, stretch=1)
        row.addWidget(self.frame_position_label)
        self._frame_bar = bar
        bar.hide()
        return bar

    def _build_guides_section(self) -> QWidget:
        section = QWidget()
        layout = QVBoxLayout(section)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        self.guides_toggle = QToolButton()
        self.guides_toggle.setObjectName("guidesToggle")
        self.guides_toggle.setCheckable(True)
        self.guides_toggle.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        )
        self.guides_toggle.setAutoRaise(True)
        self.guides_toggle.setToolTip(
            self.tr("Overlay size or aspect-ratio frames on the preview")
        )
        self.guides_toggle.toggled.connect(self._on_guides_toggled)
        layout.addWidget(self.guides_toggle)
        self.guides_group = self._build_guides_group()
        layout.addWidget(self.guides_group)
        self.guides_toggle.setChecked(False)
        self._on_guides_toggled(False)
        return section

    def _build_guides_group(self) -> QGroupBox:
        group = QGroupBox()
        group.setObjectName("guidesGroup")
        grid = QGridLayout(group)
        self.guide_visible_checks: list[QCheckBox] = []
        self.guide_edits: list[QLineEdit] = []
        self.guide_fit_checks: list[QCheckBox] = []
        self.guide_preview_buttons: list[QPushButton] = []
        names = (self.tr("Red"), self.tr("Blue"), self.tr("Green"))
        for index, (name, color) in enumerate(zip(names, GUIDE_COLORS)):
            check = QCheckBox(name)
            check.setObjectName(f"guideVisibleCheck{index + 1}")
            check.setChecked(True)
            check.setToolTip(self.tr("Show or hide this guide"))
            check.setStyleSheet(f"QCheckBox {{ color: {color.name()}; }}")
            edit = QLineEdit()
            edit.setObjectName(f"guideEdit{index + 1}")
            edit.setPlaceholderText(self.tr("WxH or W:H (e.g. 320x240, 16:9)"))
            edit.setClearButtonEnabled(True)
            fit = QCheckBox(self.tr("Fit"))
            fit.setObjectName(f"guideFitCheck{index + 1}")
            fit.setChecked(True)
            fit.setToolTip(
                self.tr(
                    "On: largest rectangle of this shape inside the image "
                    "(solid line). Off: the exact WxH size, which may run "
                    "past the image (dashed line). Ratios are always fitted."
                )
            )
            preview = QPushButton(self.tr("Preview"))
            preview.setObjectName(f"guidePreviewButton{index + 1}")
            preview.setCheckable(True)
            preview.setEnabled(False)
            preview.setToolTip(
                self.tr("Darken everything outside this guide to see how that size looks")
            )
            check.toggled.connect(self._sync_preview_guides)
            edit.textChanged.connect(self._sync_preview_guides)
            fit.toggled.connect(self._sync_preview_guides)
            preview.toggled.connect(
                lambda checked, i=index: self._on_guide_preview_toggled(i, checked)
            )
            grid.addWidget(check, index, 0)
            grid.addWidget(edit, index, 1)
            grid.addWidget(fit, index, 2)
            grid.addWidget(preview, index, 3)
            self.guide_visible_checks.append(check)
            self.guide_edits.append(edit)
            self.guide_fit_checks.append(fit)
            self.guide_preview_buttons.append(preview)
        grid.setColumnStretch(1, 1)
        return group

    def _build_options_panel(self) -> QWidget:
        box = QGroupBox(self.tr("Output options"))
        layout = QVBoxLayout(box)

        layout.addLayout(self._build_format_row())
        self.mp4_group = self._build_mp4_group()
        self.frame_group = self._build_frame_group()
        layout.addWidget(self.mp4_group)
        layout.addWidget(self.frame_group)
        layout.addWidget(self._build_common_group())
        layout.addStretch()
        return box

    def _connect_option_signals(self) -> None:
        for radio in (
            self.format_mp4_radio,
            self.format_jpeg_radio,
            self.format_png_radio,
            self.format_gif_radio,
        ):
            radio.toggled.connect(self._on_format_toggled)
        self.mp4_loop_radio.toggled.connect(self._sync_mp4_fields)
        self.mp4_duration_radio.toggled.connect(self._sync_mp4_fields)
        self.mp4_loop_spin.valueChanged.connect(self._sync_mp4_fields)
        self.mp4_duration_spin.valueChanged.connect(self._sync_mp4_fields)
        for radio in (
            self.frame_single_radio,
            self.frame_list_radio,
            self.frame_all_radio,
        ):
            radio.toggled.connect(self._sync_frame_fields)
        self.frame_list_edit.textChanged.connect(self._sync_frame_list_validity)
        self.frame_index_spin.valueChanged.connect(self._on_frame_index_changed)
        self.format_mp4_radio.setChecked(True)
        self.mp4_loop_radio.setChecked(True)
        self.frame_single_radio.setChecked(True)
        self.scale_fit_radio.setChecked(True)
        self.output_width_spin.valueChanged.connect(self._on_width_changed)
        self.output_height_spin.valueChanged.connect(self._on_height_changed)
        self.aspect_lock_check.toggled.connect(self._on_aspect_lock_toggled)
        self.scale_fit_radio.toggled.connect(self._sync_preview_framing)
        self.scale_fill_radio.toggled.connect(self._sync_preview_framing)
        self.scale_pad_radio.toggled.connect(self._sync_preview_framing)
        self.strip_metadata_check.toggled.connect(self._save_options)
        self.output_path_edit.textChanged.connect(self._sync_output_sequence_hint)
        self.preview_widget.colorPicked.connect(self.set_pad_color)
        self.preview_widget.pickModeChanged.connect(self.pick_pad_color_button.setChecked)
        self.pick_pad_color_button.toggled.connect(self.preview_widget.set_pick_mode)

    def _build_format_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.addWidget(QLabel(self.tr("Format")))
        self.format_mp4_radio = QRadioButton(self.tr("MP4"))
        self.format_jpeg_radio = QRadioButton(self.tr("JPEG"))
        self.format_png_radio = QRadioButton(self.tr("PNG"))
        self.format_gif_radio = QRadioButton(self.tr("GIF"))
        self.format_mp4_radio.setObjectName("formatMp4Radio")
        self.format_jpeg_radio.setObjectName("formatJpegRadio")
        self.format_png_radio.setObjectName("formatPngRadio")
        self.format_gif_radio.setObjectName("formatGifRadio")

        self._format_buttons = QButtonGroup(self)
        self._format_buttons.setExclusive(True)
        for radio in (
            self.format_mp4_radio,
            self.format_jpeg_radio,
            self.format_png_radio,
            self.format_gif_radio,
        ):
            self._format_buttons.addButton(radio)
            row.addWidget(radio)
        row.addStretch()
        return row

    def _build_mp4_group(self) -> QGroupBox:
        group = QGroupBox(self.tr("MP4 playback"))
        group.setObjectName("mp4Group")
        layout = QFormLayout(group)

        self.mp4_loop_radio = QRadioButton(self.tr("Loop count"))
        self.mp4_duration_radio = QRadioButton(self.tr("Duration (seconds)"))
        self.mp4_loop_radio.setObjectName("mp4LoopRadio")
        self.mp4_duration_radio.setObjectName("mp4DurationRadio")
        self._mp4_mode_buttons = QButtonGroup(group)
        self._mp4_mode_buttons.setExclusive(True)
        self._mp4_mode_buttons.addButton(self.mp4_loop_radio)
        self._mp4_mode_buttons.addButton(self.mp4_duration_radio)

        self.mp4_loop_spin = QSpinBox()
        self.mp4_loop_spin.setObjectName("mp4LoopSpin")
        self.mp4_loop_spin.setRange(1, 9999)
        self.mp4_loop_spin.setValue(1)

        self.mp4_duration_spin = QDoubleSpinBox()
        self.mp4_duration_spin.setObjectName("mp4DurationSpin")
        self.mp4_duration_spin.setDecimals(2)
        self.mp4_duration_spin.setRange(0.01, 86_400.0)
        self.mp4_duration_spin.setSingleStep(0.5)
        self.mp4_duration_spin.setValue(1.0)

        self.mp4_length_label = QLabel("")
        self.mp4_length_label.setObjectName("mp4LengthLabel")
        self.mp4_length_label.setWordWrap(True)
        _make_caption(self.mp4_length_label)
        self.mp4_length_label.hide()

        layout.addRow(self.mp4_loop_radio, self.mp4_loop_spin)
        layout.addRow(self.mp4_duration_radio, self.mp4_duration_spin)
        layout.addRow(self.mp4_length_label)
        return group

    def _build_frame_group(self) -> QGroupBox:
        group = QGroupBox(self.tr("JPEG / PNG frames"))
        group.setObjectName("frameGroup")
        layout = QFormLayout(group)

        self.frame_single_radio = QRadioButton(self.tr("Single frame"))
        self.frame_list_radio = QRadioButton(self.tr("List or range"))
        self.frame_all_radio = QRadioButton(self.tr("All frames"))
        self.frame_single_radio.setObjectName("frameSingleRadio")
        self.frame_list_radio.setObjectName("frameListRadio")
        self.frame_all_radio.setObjectName("frameAllRadio")
        self._frame_mode_buttons = QButtonGroup(group)
        self._frame_mode_buttons.setExclusive(True)
        for radio in (
            self.frame_single_radio,
            self.frame_list_radio,
            self.frame_all_radio,
        ):
            self._frame_mode_buttons.addButton(radio)

        self.frame_index_spin = QSpinBox()
        self.frame_index_spin.setObjectName("frameIndexSpin")
        self.frame_index_spin.setRange(0, 999_999)
        self.frame_index_spin.setValue(0)

        self.frame_list_edit = QLineEdit()
        self.frame_list_edit.setObjectName("frameListEdit")
        self.frame_list_edit.setPlaceholderText("0,2,4-6")

        self.frame_numbering_label = QLabel(
            self.tr("Frames are numbered from 0. Use the slider under the preview to find one.")
        )
        self.frame_numbering_label.setObjectName("frameNumberingLabel")
        self.frame_numbering_label.setWordWrap(True)
        _make_caption(self.frame_numbering_label)

        self._output_sequence_hint = QLabel("")
        self._output_sequence_hint.setObjectName("outputSequenceHint")
        self._output_sequence_hint.setWordWrap(True)
        _make_caption(self._output_sequence_hint)
        self._output_sequence_hint.hide()

        layout.addRow(self.frame_single_radio, self.frame_index_spin)
        layout.addRow(self.frame_list_radio, self.frame_list_edit)
        layout.addRow(self.frame_all_radio)
        layout.addRow(self.frame_numbering_label)
        layout.addRow(self._output_sequence_hint)
        return group

    def _build_common_group(self) -> QGroupBox:
        group = QGroupBox(self.tr("Size"))
        group.setObjectName("commonGroup")
        layout = QFormLayout(group)

        self.output_width_spin = _optional_dimension_spin(self.tr("original"))
        self.output_width_spin.setObjectName("outputWidthSpin")
        self.output_height_spin = _optional_dimension_spin(self.tr("original"))
        self.output_height_spin.setObjectName("outputHeightSpin")
        self.aspect_lock_check = QCheckBox(self.tr("Keep aspect ratio"))
        self.aspect_lock_check.setObjectName("aspectLockCheck")
        self.aspect_lock_check.setToolTip(
            self.tr("Change Height together with Width (and the other way around)")
        )

        preset_row = QHBoxLayout()
        preset_row.setSpacing(4)
        self.scale_preset_buttons: dict[int, QToolButton] = {}
        for factor in SCALE_PRESETS:
            button = QToolButton()
            button.setText(f"×{factor}")
            button.setObjectName(f"scalePreset{factor}")
            button.setCheckable(True)
            button.setEnabled(False)
            button.setToolTip(
                self.tr("Make every pixel {0}×{0} pixels (sharp edges)").format(factor)
            )
            button.clicked.connect(lambda _checked=False, f=factor: self.apply_scale_preset(f))
            preset_row.addWidget(button)
            self.scale_preset_buttons[factor] = button
        preset_row.addStretch()

        self.scale_factor_label = QLabel("")
        self.scale_factor_label.setObjectName("scaleFactorLabel")
        self.scale_factor_label.setWordWrap(True)

        self.scale_fit_radio = QRadioButton(self.tr("Fit: scale to fit, fill the gaps"))
        self.scale_fill_radio = QRadioButton(self.tr("Fill: scale to cover, crop the edges"))
        self.scale_pad_radio = QRadioButton(
            self.tr("Original pixels: no scaling, add a border")
        )
        self.scale_fit_radio.setObjectName("scaleFitRadio")
        self.scale_fill_radio.setObjectName("scaleFillRadio")
        self.scale_pad_radio.setObjectName("scalePadRadio")
        self.scale_fit_radio.setToolTip(
            self.tr("Scale to fit inside Width x Height; fill the rest with the pad color.")
        )
        self.scale_fill_radio.setToolTip(
            self.tr("Scale to cover Width x Height; crop what sticks out.")
        )
        self.scale_pad_radio.setToolTip(
            self.tr(
                "Keep the original pixel size. Add a pad-color border up to "
                "Width x Height (center-crop where it is smaller)."
            )
        )
        self._scale_mode_buttons = QButtonGroup(group)
        self._scale_mode_buttons.setExclusive(True)
        scale_box = QVBoxLayout()
        scale_box.setSpacing(2)
        for radio in (self.scale_fit_radio, self.scale_fill_radio, self.scale_pad_radio):
            self._scale_mode_buttons.addButton(radio)
            scale_box.addWidget(radio)

        self._pad_color = QColor(0, 0, 0)
        self.pad_color_button = QPushButton()
        self.pad_color_button.setObjectName("padColorButton")
        self.pad_color_button.setToolTip(self.tr("Choose the pad color"))
        self.pad_color_button.clicked.connect(self._on_choose_pad_color)
        self.pick_pad_color_button = QPushButton(self.tr("Pick from image"))
        self.pick_pad_color_button.setObjectName("pickPadColorButton")
        self.pick_pad_color_button.setCheckable(True)
        self.pick_pad_color_button.setEnabled(False)
        self.pick_pad_color_button.setToolTip(
            self.tr("Click a pixel in the preview to use its color (Esc cancels)")
        )
        pad_row = QHBoxLayout()
        pad_row.addWidget(self.pad_color_button)
        pad_row.addWidget(self.pick_pad_color_button)
        pad_row.addStretch()
        self._update_pad_color_button()
        self.pad_color_hint = QLabel("")
        self.pad_color_hint.setObjectName("padColorHint")
        self.pad_color_hint.setWordWrap(True)
        _make_caption(self.pad_color_hint)

        self.strip_metadata_check = QCheckBox(self.tr("Strip metadata"))
        self.strip_metadata_check.setObjectName("stripMetadataCheck")

        layout.addRow(self.tr("Width"), self.output_width_spin)
        layout.addRow(self.tr("Height"), self.output_height_spin)
        layout.addRow("", self.aspect_lock_check)
        layout.addRow(self.tr("Zoom"), preset_row)
        layout.addRow("", self.scale_factor_label)
        layout.addRow(self.tr("Placement"), scale_box)
        layout.addRow(self.tr("Pad color"), pad_row)
        layout.addRow("", self.pad_color_hint)
        layout.addRow(self.strip_metadata_check)
        return group

    def _build_actions_bar(self) -> QWidget:
        bar = QWidget()
        outer = QVBoxLayout(bar)
        outer.setContentsMargins(0, 0, 0, 0)

        row = QHBoxLayout()
        row.addWidget(QLabel(self.tr("Output")))
        self.output_path_edit = QLineEdit()
        self.output_path_edit.setObjectName("outputPathEdit")
        self.output_path_edit.setPlaceholderText(
            self.tr("Default from input name")
        )
        row.addWidget(self.output_path_edit, stretch=1)

        self.browse_output_button = QPushButton(self.tr("Browse..."))
        self.browse_output_button.setObjectName("browseOutputButton")
        self.browse_output_button.clicked.connect(self._on_browse_output)
        row.addWidget(self.browse_output_button)

        self.convert_button = QPushButton(self.tr("Convert"))
        self.convert_button.setObjectName("convertButton")
        self.convert_button.setEnabled(False)
        self.convert_button.setDefault(True)
        font = QFont(self.convert_button.font())
        font.setBold(True)
        self.convert_button.setFont(font)
        self.convert_button.setMinimumWidth(110)
        self.convert_button.setToolTip(
            self.tr("Convert ({0})").format(
                QKeySequence("Ctrl+Return").toString(QKeySequence.SequenceFormat.NativeText)
            )
        )
        self.convert_button.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        self.convert_button.clicked.connect(self._on_convert)
        row.addWidget(self.convert_button)

        self.cancel_button = QPushButton(self.tr("Cancel"))
        self.cancel_button.setObjectName("cancelButton")
        self.cancel_button.setEnabled(False)
        self.cancel_button.setToolTip(self.tr("Stop the conversion (Esc)"))
        self.cancel_button.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        self.cancel_button.clicked.connect(self._on_cancel)
        row.addWidget(self.cancel_button)
        outer.addLayout(row)

        status_row = QHBoxLayout()
        self.progress_bar = QProgressBar()
        self.progress_bar.setObjectName("progressBar")
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.hide()
        status_row.addWidget(self.progress_bar, stretch=1)
        self.progress_label = QLabel("")
        self.progress_label.setObjectName("progressLabel")
        status_row.addWidget(self.progress_label)
        self.result_label = ElidedLabel("")
        self.result_label.setObjectName("resultLabel")
        status_row.addWidget(self.result_label, stretch=1)
        self.reveal_button = QPushButton(reveal_label())
        self.reveal_button.setObjectName("revealButton")
        self.reveal_button.clicked.connect(self._on_reveal_output)
        self.open_output_button = QPushButton(self.tr("Open"))
        self.open_output_button.setObjectName("openOutputButton")
        self.open_output_button.clicked.connect(self._on_open_output)
        status_row.addWidget(self.reveal_button)
        status_row.addWidget(self.open_output_button)
        outer.addLayout(status_row)
        self._hide_result()

        self._error_label = QLabel("", bar)
        self._error_label.setObjectName("errorLabel")
        self._error_label.setWordWrap(True)
        self._error_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self._error_label.hide()
        outer.addWidget(self._error_label)
        return bar

    # ------------------------------------------------------------------
    # Option syncing

    def _on_format_toggled(self, checked: bool) -> None:
        if not checked:
            return  # The radio being switched off; its partner does the work.
        self._sync_option_widgets()
        self._sync_output_path_for_format()
        self._save_options()

    def _sync_option_widgets(self) -> None:
        fmt = self.current_output_format()
        is_mp4 = fmt is OutputFormat.MP4
        is_image = fmt in (OutputFormat.JPEG, OutputFormat.PNG)
        self.mp4_group.setVisible(is_mp4)
        self.mp4_group.setEnabled(is_mp4)
        self.frame_group.setVisible(is_image)
        self.frame_group.setEnabled(is_image)
        if is_mp4:
            self._sync_mp4_fields()
        if is_image:
            self._sync_frame_fields()
        self._sync_output_sequence_hint()

    def _sync_mp4_fields(self) -> None:
        use_loop = self.mp4_loop_radio.isChecked()
        self.mp4_loop_spin.setEnabled(use_loop)
        self.mp4_duration_spin.setEnabled(not use_loop)
        total = self._gif_seconds()
        if total is None:
            self.mp4_length_label.hide()
        else:
            if use_loop:
                text = self.tr("One loop is {0:.2f} s, so the video is {1:.2f} s long.").format(
                    total, total * self.mp4_loop_spin.value()
                )
            else:
                text = self.tr("One loop is {0:.2f} s; the GIF repeats {1:.1f} times.").format(
                    total, self.mp4_duration_spin.value() / total
                )
            self.mp4_length_label.setText(text)
            self.mp4_length_label.show()
        self._save_options()

    def _sync_frame_fields(self) -> None:
        self.frame_index_spin.setEnabled(self.frame_single_radio.isChecked())
        self.frame_list_edit.setEnabled(self.frame_list_radio.isChecked())
        self._sync_output_sequence_hint()
        self._sync_frame_list_validity()
        self._save_options()

    def _sync_frame_list_validity(self) -> None:
        text = self.frame_list_edit.text()
        problem = ""
        if text.strip():
            try:
                selection = parse_frame_list(text)
            except ValueError:
                problem = self.tr("Use numbers and ranges, e.g. 0,2,4-6")
            else:
                last = self._frame_count()
                if last is not None and _max_frame(selection) >= last:
                    problem = self.tr("This GIF has frames 0 to {0}.").format(last - 1)
        self.frame_list_edit.setStyleSheet(_INVALID_FIELD_STYLE if problem else "")
        self.frame_list_edit.setToolTip(problem)

    def _sync_output_sequence_hint(self) -> None:
        fmt = self.current_output_format()
        if fmt not in (OutputFormat.JPEG, OutputFormat.PNG):
            self._output_sequence_hint.hide()
            return
        if not (
            self.frame_list_radio.isChecked() or self.frame_all_radio.isChecked()
        ):
            self._output_sequence_hint.hide()
            return
        ext = "png" if fmt is OutputFormat.PNG else "jpg"
        text = self.output_path_edit.text().strip()
        stem = Path(text).stem if text else "name"
        self._output_sequence_hint.setText(
            self.tr(
                "Multiple frames are saved as a numbered sequence "
                "(e.g. {0}_000.{1}, {0}_001.{1}, ...), not a single file."
            ).format(stem, ext)
        )
        self._output_sequence_hint.show()

    def _sync_output_path_for_format(self) -> None:
        """Keep the output name's extension in step with the chosen format."""
        fmt = self.current_output_format()
        text = self.output_path_edit.text().strip()
        if self._input_path and (not text or text == self._auto_output_path):
            self._set_auto_output_path()
            return
        if text:
            fixed = str(with_format_extension(text, fmt))
            if fixed != text:
                self.output_path_edit.setText(fixed)

    def _set_auto_output_path(self) -> None:
        if not self._input_path:
            return
        suggested = str(default_output_path(self._input_path, self.current_output_format()))
        self._auto_output_path = suggested
        self.output_path_edit.setText(suggested)

    def current_output_format(self) -> OutputFormat:
        """Return the format currently selected in the form."""
        if self.format_jpeg_radio.isChecked():
            return OutputFormat.JPEG
        if self.format_png_radio.isChecked():
            return OutputFormat.PNG
        if self.format_gif_radio.isChecked():
            return OutputFormat.GIF
        return OutputFormat.MP4

    def set_output_format(self, fmt: OutputFormat) -> None:
        """Select an output format (used by tests and later convert wiring)."""
        radios = {
            OutputFormat.MP4: self.format_mp4_radio,
            OutputFormat.JPEG: self.format_jpeg_radio,
            OutputFormat.PNG: self.format_png_radio,
            OutputFormat.GIF: self.format_gif_radio,
        }
        radios[fmt].setChecked(True)

    # ------------------------------------------------------------------
    # Job building

    def build_job(self) -> ConversionJob:
        """Collect a ConversionJob from the form without running FFmpeg."""
        if not self._input_path:
            raise ValueError("input path is required")
        output_path = self.output_path_edit.text().strip() or None
        fmt = self.current_output_format()
        if fmt is OutputFormat.MP4:
            output: MP4Output | JPEGOutput | PNGOutput | GIFOutput = MP4Output(
                self._mp4_options(),
                output_path=output_path,
            )
        elif fmt is OutputFormat.JPEG:
            output = JPEGOutput(self._frame_selection(), output_path=output_path)
        elif fmt is OutputFormat.PNG:
            output = PNGOutput(self._frame_selection(), output_path=output_path)
        else:
            output = GIFOutput(output_path=output_path)
        return ConversionJob(
            self._input_path,
            output,
            common=self._common_options(),
        )

    def _mp4_options(self) -> MP4Options:
        if self.mp4_loop_radio.isChecked():
            return MP4Options(loop_count=self.mp4_loop_spin.value())
        return MP4Options(duration_seconds=self.mp4_duration_spin.value())

    def _frame_selection(self) -> FrameSelection:
        if self.frame_all_radio.isChecked():
            return AllFrames()
        if self.frame_list_radio.isChecked():
            return parse_frame_list(self.frame_list_edit.text())
        return SingleFrame(self.frame_index_spin.value())

    def _common_options(self) -> CommonOptions:
        width = self.output_width_spin.value() or None
        height = self.output_height_spin.value() or None
        color = self._pad_color
        return CommonOptions(
            width=width,
            height=height,
            scale_mode=self.current_scale_mode(),
            pad_color=(color.red(), color.green(), color.blue()),
            strip_metadata=self.strip_metadata_check.isChecked(),
        )

    @property
    def last_error(self) -> ConversionError | None:
        """Last error passed to :meth:`show_error` (for tests and smoke)."""
        return self._last_error

    @property
    def is_converting(self) -> bool:
        """True while a worker is running convert (for tests and UI lock)."""
        return self._converting

    @property
    def conversion_worker(self) -> ConversionWorker | None:
        """Active worker object, if a conversion is in flight."""
        return self._worker

    @property
    def input_path(self) -> str | None:
        """Currently selected input path, even if preview failed to load."""
        return self._input_path

    @property
    def preview_transformation_mode(self) -> Qt.TransformationMode:
        """Scaling used by the GIF preview (nearest-neighbor)."""
        return self.preview_widget.transformation_mode

    # ------------------------------------------------------------------
    # Input

    def set_input_path(self, path: str | Path) -> None:
        """Record an input GIF and refresh preview plus metadata labels."""
        self._input_path = str(path)
        if self._settings is not None:
            self._settings.setValue(_KEY_LAST_INPUT, self._input_path)
        self.path_label.setText(self._input_path)
        self.setWindowTitle(f"{Path(self._input_path).name} — {_WINDOW_TITLE}")
        self._set_auto_output_path()
        self._load_preview(self._input_path)
        self._set_convert_enabled(not self._converting)
        if not self._converting:
            self._reset_progress()
            self._hide_result()
            self._clear_error()

    def _on_browse(self) -> None:
        if self._converting:
            return
        start_dir = ""
        last = Path(self._input_path) if self._input_path else self._last_input_path()
        if last is not None:
            start_dir = str(last.parent)
        chosen, _filter = QFileDialog.getOpenFileName(
            self,
            self.tr("Select GIF"),
            start_dir,
            self.tr("GIF images (*.gif)"),
        )
        if chosen:
            self.set_input_path(chosen)

    def _on_browse_output(self) -> None:
        fmt = self.current_output_format()
        start = self.output_path_edit.text().strip()
        if not start and self._input_path:
            start = str(default_output_path(self._input_path, fmt))
        chosen, _filter = QFileDialog.getSaveFileName(
            self,
            self.tr("Output file"),
            start,
            self.tr(_OUTPUT_FILTERS[fmt]),
        )
        if chosen:
            self.output_path_edit.setText(str(with_format_extension(chosen, fmt)))

    # Drag and drop -----------------------------------------------------

    @staticmethod
    def _dropped_gif(event: QDragEnterEvent | QDropEvent) -> str | None:
        mime = event.mimeData()
        if not mime.hasUrls():
            return None
        urls = [url for url in mime.urls() if url.isLocalFile()]
        if len(urls) != 1:
            return None
        path = urls[0].toLocalFile()
        return path if path.lower().endswith(".gif") else None

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if not self._converting and self._dropped_gif(event):
            event.acceptProposedAction()
            self.preview_widget.set_drop_highlight(True)
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:  # noqa: N802
        self.preview_widget.set_drop_highlight(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        self.preview_widget.set_drop_highlight(False)
        path = None if self._converting else self._dropped_gif(event)
        if path is None:
            event.ignore()
            return
        event.acceptProposedAction()
        self.set_input_path(path)

    # ------------------------------------------------------------------
    # Size, zoom and placement

    def current_scale_mode(self) -> ScaleMode:
        if self.scale_fill_radio.isChecked():
            return ScaleMode.FILL
        if self.scale_pad_radio.isChecked():
            return ScaleMode.PAD
        return ScaleMode.FIT

    def _source_size(self) -> tuple[int, int] | None:
        data = self._preview_data
        return (data.width, data.height) if data is not None else None

    def apply_scale_preset(self, factor: int) -> None:
        """Set Width x Height to the source size times ``factor``."""
        source = self._source_size()
        if source is None:
            return
        self._adjusting_size = True
        try:
            self.output_width_spin.setValue(min(_MAX_DIMENSION, source[0] * factor))
            self.output_height_spin.setValue(min(_MAX_DIMENSION, source[1] * factor))
        finally:
            self._adjusting_size = False
        self._sync_preview_framing()

    def _on_width_changed(self, value: int) -> None:
        self._follow_aspect(value, from_width=True)
        self._sync_preview_framing()

    def _on_height_changed(self, value: int) -> None:
        self._follow_aspect(value, from_width=False)
        self._sync_preview_framing()

    def _on_aspect_lock_toggled(self, checked: bool) -> None:
        if checked:
            self._follow_aspect(self.output_width_spin.value(), from_width=True)
        self._sync_preview_framing()

    def _follow_aspect(self, value: int, *, from_width: bool) -> None:
        if self._adjusting_size or not self.aspect_lock_check.isChecked():
            return
        source = self._source_size()
        if source is None:
            return
        src_w, src_h = source
        self._adjusting_size = True
        try:
            if from_width:
                other = round(value * src_h / src_w) if value else 0
                self.output_height_spin.setValue(min(_MAX_DIMENSION, max(0, other)))
            else:
                other = round(value * src_w / src_h) if value else 0
                self.output_width_spin.setValue(min(_MAX_DIMENSION, max(0, other)))
        finally:
            self._adjusting_size = False

    def _sync_preview_framing(self) -> None:
        """Keep the preview stage in sync with Width / Height / Fit / Fill / Pad."""
        if self._adjusting_size:
            return
        self.preview_widget.set_output_frame(
            self.output_width_spin.value() or None,
            self.output_height_spin.value() or None,
            self.current_scale_mode(),
        )
        self._sync_size_feedback()
        self._sync_pad_controls()
        self._save_options()

    def _current_multiplier(self) -> int:
        """N when the output is exactly the source times a whole N, else 0."""
        source = self._source_size()
        if source is None:
            return 0
        width = self.output_width_spin.value() or source[0]
        height = self.output_height_spin.value() or source[1]
        if width % source[0] or height % source[1]:
            return 0
        factor = width // source[0]
        return factor if factor == height // source[1] else 0

    def _sync_size_feedback(self) -> None:
        """Zoom buttons, the scale-factor note, and the remembered multiplier."""
        source = self._source_size()
        multiplier = self._current_multiplier()
        for factor, button in self.scale_preset_buttons.items():
            fits = source is not None and max(source) * factor <= _MAX_DIMENSION
            button.setEnabled(fits)
            button.setChecked(fits and factor == multiplier)
        if source is None:
            self.scale_factor_label.hide()
            return
        if not self._loading_input:
            self._multiplier = multiplier
        sx, sy = output_scale_factors(
            source[0],
            source[1],
            self.output_width_spin.value() or None,
            self.output_height_spin.value() or None,
            self.current_scale_mode(),
        )
        if is_whole_scale(sx) and is_whole_scale(sy):
            if round(sx) == round(sy) == 1:
                text = self.tr("Original size: pixels are copied 1:1.")
            elif round(sx) == round(sy):
                text = self.tr("Each pixel becomes {0}×{0} pixels, so edges stay sharp.").format(
                    round(sx)
                )
            else:
                text = self.tr(
                    "Each pixel becomes {0}×{1} pixels: sharp, but stretched."
                ).format(round(sx), round(sy))
            style = _OK_STYLE
        elif sx < 1 or sy < 1:
            text = self.tr(
                "Smaller than the original (×{0:.2f} × {1:.2f}): some pixels will be dropped."
            ).format(sx, sy)
            style = _WARNING_STYLE
        else:
            text = self.tr(
                "×{0:.2f} × {1:.2f} is not a whole number, so some pixels will be "
                "wider than others. Use a ×N button for sharp pixels."
            ).format(sx, sy)
            style = _WARNING_STYLE
        self.scale_factor_label.setText(text)
        self.scale_factor_label.setStyleSheet(style)
        self.scale_factor_label.show()

    def _pad_color_matters(self) -> bool:
        has_width = bool(self.output_width_spin.value())
        has_height = bool(self.output_height_spin.value())
        mode = self.current_scale_mode()
        if mode is ScaleMode.FIT:
            return has_width and has_height
        if mode is ScaleMode.PAD:
            return has_width or has_height
        return False

    def _sync_pad_controls(self) -> None:
        matters = self._pad_color_matters()
        self.pad_color_button.setEnabled(matters)
        self.pick_pad_color_button.setEnabled(
            matters and self.preview_widget.has_preview()
        )
        if not matters and self.pick_pad_color_button.isChecked():
            self.pick_pad_color_button.setChecked(False)
        if matters:
            self.pad_color_hint.hide()
        else:
            if self.current_scale_mode() is ScaleMode.FILL:
                hint = self.tr("Not used: Fill covers the whole frame.")
            else:
                hint = self.tr("Not used until an output size is set.")
            self.pad_color_hint.setText(hint)
            self.pad_color_hint.show()

    def pad_color(self) -> QColor:
        return QColor(self._pad_color)

    @Slot(QColor)
    def set_pad_color(self, color: QColor) -> None:
        """Color used outside the image (Fit letterbox and Pad border); alpha is dropped."""
        self._pad_color = QColor(color.red(), color.green(), color.blue())
        self._update_pad_color_button()
        self.preview_widget.set_pad_color(self._pad_color)
        self._save_options()

    def _update_pad_color_button(self) -> None:
        name = self._pad_color.name().upper()
        text = "#000" if self._pad_color.lightness() > 140 else "#FFF"
        self.pad_color_button.setText(name)
        self.pad_color_button.setStyleSheet(
            f"QPushButton {{ background-color: {name}; color: {text}; "
            "border: 1px solid #888; padding: 2px 10px; }"
            "QPushButton:disabled { background-color: palette(button); "
            "color: palette(mid); }"
        )

    def _on_choose_pad_color(self) -> None:
        color = QColorDialog.getColor(self._pad_color, self, self.tr("Pad color"))
        if color.isValid():
            self.set_pad_color(color)

    # ------------------------------------------------------------------
    # Guides

    def _on_guides_toggled(self, expanded: bool) -> None:
        self.guides_toggle.setArrowType(
            Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow
        )
        self.guides_group.setVisible(expanded)
        self._sync_guides_title()
        if hasattr(self, "aspect_lock_check"):
            self._save_options()

    def _sync_guides_title(self) -> None:
        active = sum(1 for guide in self.preview_widget.guides())
        title = self.tr("Guides")
        if active:
            title = self.tr("Guides ({0} shown)").format(active)
        self.guides_toggle.setText(title)

    def _sync_preview_guides(self) -> None:
        """Push visible, valid guides to the preview; flag invalid text in red."""
        guides: list[PreviewGuide] = []
        for check, edit, fit, preview, color in zip(
            self.guide_visible_checks,
            self.guide_edits,
            self.guide_fit_checks,
            self.guide_preview_buttons,
            GUIDE_COLORS,
        ):
            try:
                spec = parse_guide(edit.text())
            except ValueError:
                edit.setStyleSheet(_INVALID_FIELD_STYLE)
                edit.setToolTip(self.tr("Enter WxH (e.g. 320x240) or W:H (e.g. 16:9)"))
                self._lock_fit_for_ratio(fit, False)
                spec = None
            else:
                edit.setStyleSheet("")
                edit.setToolTip("")
                self._lock_fit_for_ratio(
                    fit, spec is not None and spec.kind is GuideKind.RATIO
                )
            drawn = spec is not None and check.isChecked()
            # Preview only makes sense for a guide that is on screen.
            preview.setEnabled(drawn)
            if not drawn and preview.isChecked():
                preview.blockSignals(True)
                preview.setChecked(False)
                preview.blockSignals(False)
            if drawn:
                guides.append(
                    PreviewGuide(
                        spec,
                        color,
                        fit=fit.isChecked(),
                        focused=preview.isChecked(),
                    )
                )
        self.preview_widget.set_guides(guides)
        self._sync_guides_title()
        self._save_guides()

    def _on_guide_preview_toggled(self, index: int, checked: bool) -> None:
        """At most one guide is previewed at a time."""
        if checked:
            for other, button in enumerate(self.guide_preview_buttons):
                if other != index and button.isChecked():
                    button.blockSignals(True)
                    button.setChecked(False)
                    button.blockSignals(False)
        self._sync_preview_guides()

    @staticmethod
    def _lock_fit_for_ratio(fit: QCheckBox, is_ratio: bool) -> None:
        """A ratio has no size of its own, so Fit is forced on and disabled."""
        fit.setEnabled(not is_ratio)
        if is_ratio and not fit.isChecked():
            fit.blockSignals(True)
            fit.setChecked(True)
            fit.blockSignals(False)

    # ------------------------------------------------------------------
    # Preview and frames

    def _frame_count(self) -> int | None:
        return self._preview_data.frame_count if self._preview_data is not None else None

    def _gif_seconds(self) -> float | None:
        data = self._preview_data
        if data is None or data.total_duration_seconds <= 0:
            return None
        return data.total_duration_seconds

    def _load_preview(self, path: str) -> None:
        self._stop_playback()
        try:
            data = load_gif_preview(path)
        except Exception as exc:
            _logger.warning("Failed to load GIF preview: %s (%s)", path, exc)
            self._show_preview_unavailable()
            return

        self._preview_data = data
        self._frames = GifFrameReader(path, data.frame_count)
        self.preview_widget.set_pixmap(data.pixmap)
        if data.frame_count == 1:
            info = self.tr("Source: {0} × {1} px · 1 frame").format(data.width, data.height)
        else:
            info = self.tr("Source: {0} × {1} px · {2} frames").format(
                data.width, data.height, data.frame_count
            )
        if data.total_duration_seconds > 0:
            info += self.tr(" · {0:.2f} s").format(data.total_duration_seconds)
        self.source_info_label.setText(info)
        self.source_info_label.show()

        last_frame = max(0, data.frame_count - 1)
        with QSignalBlocker(self.frame_slider):
            self.frame_slider.setRange(0, last_frame)
            self.frame_slider.setValue(0)
        self.frame_index_spin.setRange(0, last_frame)
        self.frame_index_spin.setSuffix(self.tr(" / {0}").format(last_frame))
        self._frame_bar.setVisible(True)
        self._frame_bar.setEnabled(data.frame_count > 1)
        self._update_frame_position(0)

        # Same zoom as before (×N), so a run of GIFs comes out alike.
        factor = self._multiplier if self._multiplier > 0 else 1
        if max(data.width, data.height) * factor > _MAX_DIMENSION:
            factor = 1
        self._loading_input = True
        self._adjusting_size = True
        try:
            self.output_width_spin.setValue(data.width * factor)
            self.output_height_spin.setValue(data.height * factor)
        finally:
            self._adjusting_size = False
            self._loading_input = False
        self._sync_preview_framing()
        self._sync_mp4_fields()
        self._sync_frame_list_validity()
        self.preview_status_label.hide()
        self.preview_status_label.clear()

    def _show_preview_unavailable(self) -> None:
        self._preview_data = None
        self._frames = None
        self.preview_widget.clear_preview()
        self.source_info_label.setText(_UNSET)
        self.source_info_label.hide()
        self._frame_bar.hide()
        self.frame_index_spin.setRange(0, 999_999)
        self.frame_index_spin.setSuffix("")
        self._adjusting_size = True
        try:
            self.output_width_spin.setValue(0)
            self.output_height_spin.setValue(0)
        finally:
            self._adjusting_size = False
        self._sync_preview_framing()
        self._sync_mp4_fields()
        self.preview_status_label.setText(
            self.tr("Preview could not be loaded. You can still convert this file.")
        )
        self.preview_status_label.show()

    def _show_frame(self, index: int) -> None:
        if self._frames is None:
            return
        try:
            pixmap = self._frames.pixmap(index)
        except Exception as exc:  # A damaged later frame: keep the last one shown.
            _logger.warning("Failed to decode frame %d: %s", index, exc)
            return
        self.preview_widget.set_pixmap(pixmap)
        self._update_frame_position(index)

    def _update_frame_position(self, index: int) -> None:
        count = self._frame_count() or 0
        self.frame_position_label.setText(
            self.tr("Frame {0} / {1}").format(index, max(0, count - 1))
        )

    def _on_frame_slider_changed(self, index: int) -> None:
        self._show_frame(index)
        if not self.frame_play_button.isChecked():
            with QSignalBlocker(self.frame_index_spin):
                self.frame_index_spin.setValue(index)

    def _on_frame_index_changed(self, index: int) -> None:
        if self._frames is None:
            return
        self._stop_playback()
        self.frame_slider.setValue(index)

    def _on_play_toggled(self, playing: bool) -> None:
        self.frame_play_button.setText("❚❚" if playing else "▶")
        if playing:
            self._schedule_next_frame()
        else:
            self._play_timer.stop()
            with QSignalBlocker(self.frame_index_spin):
                self.frame_index_spin.setValue(self.frame_slider.value())

    def _stop_playback(self) -> None:
        if self.frame_play_button.isChecked():
            self.frame_play_button.setChecked(False)

    def _schedule_next_frame(self) -> None:
        data = self._preview_data
        if data is None:
            return
        index = self.frame_slider.value()
        delay = data.durations_ms[index] if index < len(data.durations_ms) else 0
        self._play_timer.start(max(_MIN_FRAME_DELAY_MS, delay or _DEFAULT_FRAME_DELAY_MS))

    def _advance_playback(self) -> None:
        count = self._frame_count() or 1
        if not self.frame_play_button.isChecked() or count < 2:
            return
        self.frame_slider.setValue((self.frame_slider.value() + 1) % count)
        self._schedule_next_frame()

    # ------------------------------------------------------------------
    # Errors

    def show_error(self, error: ConversionError, *, show_dialog: bool = False) -> None:
        """Display a classified conversion error under the Convert row and log it.

        ``show_dialog`` additionally raises a modal box (off by default: the
        inline message stays visible without blocking the window).
        """
        self._last_error = error
        _logger.error(error.log_message())

        message = QCoreApplication.translate("errors", error.message)
        cancelled = error.code is ErrorCode.CANCELLED
        self._error_label.setStyleSheet(
            _INFO_BANNER_STYLE if cancelled else _ERROR_BANNER_STYLE
        )
        self._error_label.setText(message)
        self._error_label.show()

        if show_dialog:
            QMessageBox.critical(
                self,
                self.tr("Conversion failed"),
                message,
            )

    def _clear_error(self) -> None:
        self._error_label.hide()
        self._error_label.clear()

    def _input_error(self, message: str) -> None:
        self.show_error(
            ConversionError.from_code(
                ErrorCode.INVALID_INPUT, message=message, detail=message
            )
        )

    # ------------------------------------------------------------------
    # Converting

    def closeEvent(self, event: QCloseEvent) -> None:
        """Cancel an in-flight convert so the worker thread can finish."""
        self._play_timer.stop()
        if self._thread is not None:
            self._service.cancel()
            self._thread.quit()
            if not self._thread.wait(5_000):
                event.ignore()
                return
        super().closeEvent(event)

    def _on_convert(self) -> None:
        if self._converting or self._thread is not None or not self._input_path:
            return
        try:
            job = self.build_job()
        except ValueError as exc:
            if self.frame_list_radio.isChecked() and self.current_output_format() in (
                OutputFormat.JPEG,
                OutputFormat.PNG,
            ):
                self._input_error(
                    self.tr("Check the frame list: use numbers and ranges such as 0,2,4-6.")
                )
            else:
                self._input_error(str(exc))
            return
        output = job.resolved_output_path()
        fmt = job.output_format
        if not extension_matches(output, fmt):
            self.show_error(
                ConversionError.from_code(
                    ErrorCode.OUTPUT_PATH,
                    message=self.tr(
                        "The output name must end in {0} for {1} output."
                    ).format(EXTENSIONS[fmt][0], fmt.name),
                )
            )
            return
        if output.resolve() == Path(self._input_path).resolve():
            self.show_error(
                ConversionError.from_code(
                    ErrorCode.OUTPUT_PATH,
                    message=self.tr("The output file cannot replace the input GIF."),
                )
            )
            return
        sequence = isinstance(job.output, (JPEGOutput, PNGOutput)) and not isinstance(
            job.output.frames, SingleFrame
        )
        existing = existing_outputs(output, sequence=sequence)
        if existing and not self._confirm_overwrite(existing):
            return
        self._job_output = output
        self._job_is_sequence = sequence
        self._expected_seconds = self._expected_output_seconds(job)
        self._start_conversion(job)

    def _confirm_overwrite(self, existing: list[Path]) -> bool:
        """Ask before replacing files; True means go ahead."""
        if len(existing) == 1:
            text = self.tr("“{0}” already exists. Replace it?").format(existing[0].name)
        else:
            text = self.tr(
                "{0} files named like “{1}” already exist in this folder and may be "
                "replaced. Continue?"
            ).format(len(existing), existing[0].name)
        box = QMessageBox(
            QMessageBox.Icon.Warning,
            self.tr("Replace existing files?"),
            text,
            parent=self,
        )
        replace = box.addButton(self.tr("Replace"), QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(cancel)
        box.exec()
        return box.clickedButton() is replace

    def _expected_output_seconds(self, job: ConversionJob) -> float | None:
        """Length of the encoded output, when it can be known up front."""
        output = job.output
        if isinstance(output, MP4Output):
            if output.options.duration_seconds is not None:
                return output.options.duration_seconds
            total = self._gif_seconds()
            return total * (output.options.loop_count or 1) if total else None
        if isinstance(output, GIFOutput):
            return self._gif_seconds()
        return None

    def _on_cancel(self) -> None:
        if not self._converting:
            return
        self._service.cancel()

    def _start_conversion(self, job: ConversionJob) -> None:
        self._last_error = None
        self._clear_error()
        self._hide_result()
        self._stop_playback()
        self._set_converting(True)

        thread = QThread(self)
        worker = ConversionWorker(self._service, job)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(
            self._on_convert_progress,
            Qt.ConnectionType.QueuedConnection,
        )
        worker.succeeded.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.succeeded.connect(
            self._on_convert_succeeded,
            Qt.ConnectionType.QueuedConnection,
        )
        worker.failed.connect(
            self._on_convert_failed,
            Qt.ConnectionType.QueuedConnection,
        )
        thread.finished.connect(self._on_worker_thread_finished)
        self._thread = thread
        self._worker = worker
        thread.start()

    def _set_convert_enabled(self, enabled: bool) -> None:
        self.convert_button.setEnabled(enabled)
        if hasattr(self, "convert_action"):
            self.convert_action.setEnabled(enabled)

    def _set_converting(self, converting: bool) -> None:
        self._converting = converting
        self._input_panel.setEnabled(not converting)
        self._options_panel.setEnabled(not converting)
        self.output_path_edit.setEnabled(not converting)
        self.browse_output_button.setEnabled(not converting)
        self._set_convert_enabled(not converting and self._input_path is not None)
        self.cancel_button.setEnabled(converting)
        self.cancel_action.setEnabled(converting)
        self.open_action.setEnabled(not converting)
        if converting:
            if self._expected_seconds:
                self.progress_bar.setRange(0, 1000)
                self.progress_bar.setValue(0)
            else:
                self.progress_bar.setRange(0, 0)
            self.progress_bar.show()
            self.progress_label.setText(self.tr("Converting…"))
        else:
            self.progress_bar.hide()

    def _reset_progress(self) -> None:
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        self.progress_label.clear()

    @Slot(float)
    def _on_convert_progress(self, seconds: float) -> None:
        expected = self._expected_seconds
        if expected:
            fraction = min(1.0, max(0.0, seconds / expected))
            self.progress_bar.setValue(round(fraction * 1000))
            self.progress_label.setText(
                self.tr("{0:.2f}s / {1:.2f}s ({2:.0f}%)").format(
                    seconds, expected, fraction * 100
                )
            )
        else:
            self.progress_label.setText(self.tr("{0:.2f}s").format(seconds))

    @Slot()
    def _on_convert_succeeded(self) -> None:
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(1)
        self.progress_label.setText(self.tr("Done"))
        self._show_result()

    def _result_target(self) -> Path | None:
        """The file to reveal/open: the output, or the first of a sequence."""
        if self._job_output is None:
            return None
        if self._job_is_sequence:
            return sequence_path(self._job_output, 0)
        return self._job_output

    def _show_result(self) -> None:
        target = self._result_target()
        if target is None:
            return
        if self._job_is_sequence:
            text = self.tr("Saved {0}_000{1}, ... in {2}").format(
                self._job_output.stem, self._job_output.suffix, target.parent
            )
        else:
            text = self.tr("Saved {0}").format(target)
        self.result_label.setText(text)
        self.result_label.show()
        self.reveal_button.show()
        self.open_output_button.setVisible(True)

    def _hide_result(self) -> None:
        self.result_label.setText("")
        self.result_label.hide()
        self.reveal_button.hide()
        self.open_output_button.hide()

    def _on_reveal_output(self) -> None:
        target = self._result_target()
        if target is not None:
            reveal_in_file_manager(target)

    def _on_open_output(self) -> None:
        target = self._result_target()
        if target is not None:
            open_file(target)

    @Slot(object)
    def _on_convert_failed(self, error: object) -> None:
        self._reset_progress()
        if not isinstance(error, ConversionError):
            error = ConversionError.from_code(ErrorCode.UNKNOWN, detail=repr(error))
        self.show_error(error)

    @Slot()
    def _on_worker_thread_finished(self) -> None:
        worker = self._worker
        thread = self._thread
        self._worker = None
        self._thread = None
        if worker is not None:
            worker.deleteLater()
        if thread is not None:
            thread.deleteLater()
        self._set_converting(False)


def _optional_dimension_spin(original_text: str) -> QSpinBox:
    spin = QSpinBox()
    spin.setRange(0, _MAX_DIMENSION)
    spin.setSpecialValueText(original_text)
    spin.setSuffix(" px")
    spin.setValue(0)
    return spin


def _make_caption(label: QLabel) -> None:
    """Secondary text: slightly smaller and muted."""
    font = QFont(label.font())
    if font.pointSizeF() > 0:
        font.setPointSizeF(max(8.0, font.pointSizeF() - 1))
    label.setFont(font)
    label.setStyleSheet("color: palette(placeholder-text);")


def _max_frame(selection) -> int:
    highest = -1
    for item in selection.items:
        if isinstance(item, FrameRange):
            highest = max(highest, item.end)
        else:
            highest = max(highest, int(item))
    return highest
