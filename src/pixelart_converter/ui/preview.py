"""GIF preview widget that upscales with nearest-neighbor filtering."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QPointF, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPalette, QPen, QPixmap, QRegion
from PySide6.QtWidgets import QSizePolicy, QWidget

from pixelart_converter.models import ScaleMode
from pixelart_converter.ui.guides import GuideSpec, guide_rect, is_fitted


# Nearest-neighbor. SmoothTransformation would blur pixel art.
PREVIEW_TRANSFORMATION = Qt.TransformationMode.FastTransformation
DEFAULT_PAD_COLOR = QColor(0, 0, 0)
_DIM_COLOR = QColor(0, 0, 0, 170)
# Darkens what falls outside a guide whose Preview is on.
_FOCUS_DIM_COLOR = QColor(0, 0, 0, 190)
_FRAME_PEN = QColor(255, 255, 255)
# Mid gray reads against both dark and light pad colors.
_IMAGE_OUTLINE_COLOR = QColor(160, 160, 160, 220)
# One device pixel: the thinnest line the display can show.
GUIDE_PEN_WIDTH = 1
# Dash / gap lengths in device pixels for guides that are not fitted.
GUIDE_DASH_PATTERN = (4.0, 3.0)


@dataclass(frozen=True)
class PreviewGuide:
    """A guide to overlay on the preview, in a fixed color."""

    spec: GuideSpec
    color: QColor
    fit: bool = True
    """Largest rectangle of the guide's aspect inside the output (solid line).
    False draws a size guide at its own pixel size (dashed line); ratio
    guides are always fitted."""
    focused: bool = False
    """Preview: darken everything outside this guide."""


@dataclass(frozen=True)
class GifPreviewData:
    """First frame and metadata loaded from an input GIF."""

    pixmap: QPixmap
    width: int
    height: int
    frame_count: int
    durations_ms: tuple[int, ...] = ()
    """Display time of each frame as stored in the GIF (0 when unset)."""

    @property
    def total_duration_seconds(self) -> float:
        """One play-through, or 0.0 when the GIF stores no frame delays."""
        return sum(self.durations_ms) / 1000.0


def _frame_to_pixmap(frame: Image.Image, path: Path | str) -> QPixmap:
    rgba = frame.convert("RGBA")
    width, height = rgba.size
    buffer = rgba.tobytes("raw", "RGBA")
    qimage = QImage(
        buffer,
        width,
        height,
        width * 4,
        QImage.Format.Format_RGBA8888,
    )
    if qimage.isNull():
        raise ValueError(f"Could not convert GIF frame to an image: {path}")
    pixmap = QPixmap.fromImage(qimage.copy())
    if pixmap.isNull():
        raise ValueError(f"Could not convert GIF frame to a pixmap: {path}")
    return pixmap


def load_gif_preview(path: Path | str) -> GifPreviewData:
    """Load the first frame of a GIF plus its size, frame count and delays.

    Raises OSError or PIL errors when the file cannot be decoded. Callers
    must treat failure as preview-only; conversion may still be attempted.
    """
    with Image.open(path) as image:
        width, height = image.size
        frame_count = getattr(image, "n_frames", 1)
        durations: list[int] = []
        for index in range(frame_count):
            image.seek(index)
            durations.append(int(image.info.get("duration", 0) or 0))
        image.seek(0)
        pixmap = _frame_to_pixmap(image, path)
    return GifPreviewData(
        pixmap=pixmap,
        width=width,
        height=height,
        frame_count=frame_count,
        durations_ms=tuple(durations),
    )


class GifFrameReader:
    """Decodes GIF frames on demand (GIFs can be too large to hold every frame)."""

    def __init__(self, path: Path | str, frame_count: int, cache_size: int = 48) -> None:
        self._path = Path(path)
        self._frame_count = max(1, frame_count)
        self._cache: OrderedDict[int, QPixmap] = OrderedDict()
        self._cache_size = cache_size

    @property
    def frame_count(self) -> int:
        return self._frame_count

    def pixmap(self, index: int) -> QPixmap:
        """Frame ``index`` (0-based) as the viewer would show it, disposal applied."""
        index = min(max(0, index), self._frame_count - 1)
        cached = self._cache.get(index)
        if cached is not None:
            self._cache.move_to_end(index)
            return cached
        with Image.open(self._path) as image:
            image.seek(index)
            pixmap = _frame_to_pixmap(image, self._path)
        self._cache[index] = pixmap
        if len(self._cache) > self._cache_size:
            self._cache.popitem(last=False)
        return pixmap


@dataclass(frozen=True)
class PreviewFraming:
    """Where the source and the encoded frame sit on a shared preview stage.

    Fit uses the output canvas as the stage so letterbox/pillarbox is visible.
    Fill uses the source as the stage so the cropped window is visible.
    ``source_*`` is the rectangle of input pixels that will be encoded.
    """

    stage_width: int
    stage_height: int
    image_x: int
    image_y: int
    image_width: int
    image_height: int
    frame_x: int
    frame_y: int
    frame_width: int
    frame_height: int
    source_x: int
    source_y: int
    source_width: int
    source_height: int


def compute_preview_framing(
    source_width: int,
    source_height: int,
    output_width: int | None,
    output_height: int | None,
    scale_mode: ScaleMode,
) -> PreviewFraming:
    """Map source pixels onto the output frame the same way FFmpeg will.

    A single missing dimension means FFmpeg only scales that axis (``-1``),
    so the whole source stays visible and Fit/Fill do not apply. Pad never
    scales: a missing dimension keeps the source size.
    """
    if source_width < 1 or source_height < 1:
        raise ValueError("source size must be at least 1x1")
    if scale_mode is ScaleMode.PAD and (
        output_width is not None or output_height is not None
    ):
        return _pad_framing(source_width, source_height, output_width, output_height)

    identity = PreviewFraming(
        stage_width=source_width,
        stage_height=source_height,
        image_x=0,
        image_y=0,
        image_width=source_width,
        image_height=source_height,
        frame_x=0,
        frame_y=0,
        frame_width=source_width,
        frame_height=source_height,
        source_x=0,
        source_y=0,
        source_width=source_width,
        source_height=source_height,
    )
    if output_width is None or output_height is None:
        return identity

    if scale_mode is ScaleMode.FILL:
        crop_x, crop_y, crop_w, crop_h = _cover_source_rect(
            source_width, source_height, output_width, output_height
        )
        return PreviewFraming(
            stage_width=source_width,
            stage_height=source_height,
            image_x=0,
            image_y=0,
            image_width=source_width,
            image_height=source_height,
            frame_x=crop_x,
            frame_y=crop_y,
            frame_width=crop_w,
            frame_height=crop_h,
            source_x=crop_x,
            source_y=crop_y,
            source_width=crop_w,
            source_height=crop_h,
        )

    dest_x, dest_y, dest_w, dest_h = _contain_dest_rect(
        source_width, source_height, output_width, output_height
    )
    return PreviewFraming(
        stage_width=output_width,
        stage_height=output_height,
        image_x=dest_x,
        image_y=dest_y,
        image_width=dest_w,
        image_height=dest_h,
        frame_x=0,
        frame_y=0,
        frame_width=output_width,
        frame_height=output_height,
        source_x=0,
        source_y=0,
        source_width=source_width,
        source_height=source_height,
    )


def _pad_framing(
    source_width: int,
    source_height: int,
    output_width: int | None,
    output_height: int | None,
) -> PreviewFraming:
    """Source kept at 1:1 pixels, centered; center-cropped where it is larger."""
    stage_w = output_width if output_width is not None else source_width
    stage_h = output_height if output_height is not None else source_height
    crop_w = min(source_width, stage_w)
    crop_h = min(source_height, stage_h)
    crop_x = (source_width - crop_w) // 2
    crop_y = (source_height - crop_h) // 2
    dest_x = (stage_w - crop_w) // 2
    dest_y = (stage_h - crop_h) // 2
    return PreviewFraming(
        stage_width=stage_w,
        stage_height=stage_h,
        image_x=dest_x - crop_x,
        image_y=dest_y - crop_y,
        image_width=source_width,
        image_height=source_height,
        frame_x=0,
        frame_y=0,
        frame_width=stage_w,
        frame_height=stage_h,
        source_x=crop_x,
        source_y=crop_y,
        source_width=crop_w,
        source_height=crop_h,
    )


def _cover_source_rect(
    source_width: int,
    source_height: int,
    output_width: int,
    output_height: int,
) -> tuple[int, int, int, int]:
    """Centered source crop whose aspect matches the output (Fill)."""
    if source_width * output_height > output_width * source_height:
        crop_height = source_height
        crop_width = max(1, (source_height * output_width) // output_height)
        return (source_width - crop_width) // 2, 0, crop_width, crop_height
    crop_width = source_width
    crop_height = max(1, (source_width * output_height) // output_width)
    return 0, (source_height - crop_height) // 2, crop_width, crop_height


def _contain_dest_rect(
    source_width: int,
    source_height: int,
    output_width: int,
    output_height: int,
) -> tuple[int, int, int, int]:
    """Centered dest rect that holds the full source inside the output (Fit)."""
    if source_width * output_height > output_width * source_height:
        dest_width = output_width
        dest_height = max(1, (output_width * source_height) // source_width)
        return 0, (output_height - dest_height) // 2, dest_width, dest_height
    dest_height = output_height
    dest_width = max(1, (output_height * source_width) // source_height)
    return (output_width - dest_width) // 2, 0, dest_width, dest_height


def effective_output_size(
    framing: PreviewFraming,
    output_width: int | None,
    output_height: int | None,
) -> tuple[int, int]:
    """Pixel size of the encoded frame, filling in a missing axis like FFmpeg ``-1``."""
    frame_w = framing.frame_width
    frame_h = framing.frame_height
    if output_width is not None and output_height is not None:
        return output_width, output_height
    if output_width is not None:
        return output_width, max(1, round(output_width * frame_h / frame_w))
    if output_height is not None:
        return max(1, round(output_height * frame_w / frame_h)), output_height
    return frame_w, frame_h


def output_scale_factors(
    source_width: int,
    source_height: int,
    output_width: int | None,
    output_height: int | None,
    scale_mode: ScaleMode,
) -> tuple[float, float]:
    """How many output pixels one source pixel becomes, per axis.

    Pixel art stays crisp only when both factors are whole numbers.
    """
    framing = compute_preview_framing(
        source_width, source_height, output_width, output_height, scale_mode
    )
    out_w, out_h = effective_output_size(framing, output_width, output_height)
    # Source px -> stage units -> output px.
    sx = framing.image_width / source_width * out_w / framing.frame_width
    sy = framing.image_height / source_height * out_h / framing.frame_height
    return sx, sy


def is_whole_scale(factor: float) -> bool:
    return factor >= 1 and abs(factor - round(factor)) < 1e-6


@dataclass(frozen=True)
class _ViewLayout:
    """Where the stage and guides land in the preview pixmap.

    ``view_*`` is the top-left of the view in stage units (negative when a
    guide runs past the output); ``kx``/``ky`` are device px per stage unit.
    """

    framing: PreviewFraming
    size: QSize
    view_x: float
    view_y: float
    kx: float
    ky: float
    guide_rects: tuple[tuple[float, float, float, float], ...]

    def device_rect(self, x0: float, y0: float, x1: float, y1: float) -> QRect:
        """Stage-unit corners -> device-pixel rect (at least 1x1)."""
        left = round((x0 - self.view_x) * self.kx)
        top = round((y0 - self.view_y) * self.ky)
        right = round((x1 - self.view_x) * self.kx)
        bottom = round((y1 - self.view_y) * self.ky)
        return QRect(left, top, max(1, right - left), max(1, bottom - top))


class NearestNeighborPreview(QWidget):
    """Paints a pixmap scaled with :data:`PREVIEW_TRANSFORMATION`.

    In pick mode a left click on the image emits :attr:`colorPicked` with the
    source pixel under the cursor and leaves pick mode.
    """

    colorPicked = Signal(QColor)
    pickModeChanged = Signal(bool)
    emptyClicked = Signal()
    """A click on the empty preview (nothing loaded), e.g. to open a file."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._pixmap = QPixmap()
        self._image = QImage()
        self._pad_color = QColor(DEFAULT_PAD_COLOR)
        self._pick_mode = False
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self._output_width: int | None = None
        self._output_height: int | None = None
        self._scale_mode = ScaleMode.FIT
        self._guides: tuple[PreviewGuide, ...] = ()
        self._placeholder = ""
        self._drop_highlight = False
        self.setMinimumSize(160, 160)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    @property
    def transformation_mode(self) -> Qt.TransformationMode:
        """Scaling algorithm used for display and :meth:`scaled_pixmap`."""
        return PREVIEW_TRANSFORMATION

    def has_preview(self) -> bool:
        return not self._pixmap.isNull()

    def source_pixmap_size(self) -> QSize:
        return self._pixmap.size()

    def set_pixmap(self, pixmap: QPixmap | None) -> None:
        self._pixmap = pixmap if pixmap is not None else QPixmap()
        self._image = (
            QImage() if self._pixmap.isNull() else self._pixmap.toImage()
        )
        if self._pixmap.isNull():
            self.set_pick_mode(False)
        self.update()

    def pad_color(self) -> QColor:
        return QColor(self._pad_color)

    def set_pad_color(self, color: QColor) -> None:
        """Color of the area outside the image (Fit letterbox / Pad border)."""
        self._pad_color = QColor(color.red(), color.green(), color.blue())
        self.update()

    def is_pick_mode(self) -> bool:
        return self._pick_mode

    def set_pick_mode(self, enabled: bool) -> None:
        requested = bool(enabled)
        enabled = requested and not self._pixmap.isNull()
        if enabled == self._pick_mode:
            if requested != enabled:
                # Refused (nothing loaded): tell a checkable trigger to pop back up.
                self.pickModeChanged.emit(False)
            return
        self._pick_mode = enabled
        if enabled:
            self.setCursor(Qt.CursorShape.CrossCursor)
            self.setFocus(Qt.FocusReason.OtherFocusReason)
        else:
            self.unsetCursor()
        self.pickModeChanged.emit(enabled)

    def set_output_frame(
        self,
        width: int | None,
        height: int | None,
        mode: ScaleMode,
    ) -> None:
        """Update the output size and Fit/Fill used to mark the drawn range."""
        self._output_width = width
        self._output_height = height
        self._scale_mode = mode
        self.update()

    def set_placeholder_text(self, text: str) -> None:
        """Hint painted while nothing is loaded."""
        self._placeholder = text
        self.update()

    def placeholder_text(self) -> str:
        return self._placeholder

    def set_drop_highlight(self, on: bool) -> None:
        """Outline the preview while a GIF is dragged over the window."""
        self._drop_highlight = bool(on)
        self.update()

    def set_guides(self, guides: tuple[PreviewGuide, ...] | list[PreviewGuide]) -> None:
        """Replace the guides drawn over the output frame (drawn in order)."""
        self._guides = tuple(guides)
        self.update()

    def guides(self) -> tuple[PreviewGuide, ...]:
        return self._guides

    def clear_preview(self) -> None:
        self.set_pixmap(None)
        self._output_width = None
        self._output_height = None
        self._scale_mode = ScaleMode.FIT

    def framing(self) -> PreviewFraming | None:
        """Current source/output placement, or None when nothing is loaded."""
        if self._pixmap.isNull():
            return None
        size = self._pixmap.size()
        return compute_preview_framing(
            size.width(),
            size.height(),
            self._output_width,
            self._output_height,
            self._scale_mode,
        )

    def scaled_pixmap(self, target: QSize) -> QPixmap:
        """Scale the source with the same nearest-neighbor mode as painting."""
        if self._pixmap.isNull() or not target.isValid():
            return QPixmap()
        return self._pixmap.scaled(
            target,
            Qt.AspectRatioMode.KeepAspectRatio,
            self.transformation_mode,
        )

    def _layout(self, target: QSize) -> _ViewLayout | None:
        """Fit the stage plus every guide (even ones past the output) into target."""
        framing = self.framing()
        if framing is None or not target.isValid():
            return None
        out_w, out_h = effective_output_size(
            framing, self._output_width, self._output_height
        )
        # output px -> stage units
        ux = framing.frame_width / out_w
        uy = framing.frame_height / out_h
        rects: list[tuple[float, float, float, float]] = []
        for guide in self._guides:
            gx, gy, gw, gh = guide_rect(guide.spec, out_w, out_h, fit=guide.fit)
            rects.append(
                (
                    framing.frame_x + gx * ux,
                    framing.frame_y + gy * uy,
                    framing.frame_x + (gx + gw) * ux,
                    framing.frame_y + (gy + gh) * uy,
                )
            )
        view_x0 = min([0.0] + [r[0] for r in rects])
        view_y0 = min([0.0] + [r[1] for r in rects])
        view_x1 = max([float(framing.stage_width)] + [r[2] for r in rects])
        view_y1 = max([float(framing.stage_height)] + [r[3] for r in rects])
        view_w = view_x1 - view_x0
        view_h = view_y1 - view_y0
        tw, th = target.width(), target.height()
        if view_w * th > tw * view_h:
            width, height = tw, max(1, round(tw * view_h / view_w))
        else:
            width, height = max(1, round(th * view_w / view_h)), th
        return _ViewLayout(
            framing=framing,
            size=QSize(width, height),
            view_x=view_x0,
            view_y=view_y0,
            kx=width / view_w,
            ky=height / view_h,
            guide_rects=tuple(rects),
        )

    def framed_pixmap(self, target: QSize) -> QPixmap:
        """Compose the preview into target: stage (Fit pad / Fill crop / Pad
        border), guides, and the dimmed surround of a previewed guide.

        The view grows past the output when a guide does, so every guide is
        fully visible; that extra area is transparent (not part of the output).
        """
        layout = self._layout(target)
        if layout is None:
            return QPixmap()
        framing = layout.framing

        result = QPixmap(layout.size)
        result.fill(Qt.GlobalColor.transparent)
        painter = QPainter(result)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)

        stage_rect = layout.device_rect(0, 0, framing.stage_width, framing.stage_height)
        painter.fillRect(stage_rect, self._pad_color)

        image_rect = layout.device_rect(
            framing.image_x,
            framing.image_y,
            framing.image_x + framing.image_width,
            framing.image_y + framing.image_height,
        )
        scaled = self._pixmap.scaled(
            image_rect.size(),
            Qt.AspectRatioMode.IgnoreAspectRatio,
            self.transformation_mode,
        )
        painter.save()
        painter.setClipRect(stage_rect)
        painter.drawPixmap(image_rect.topLeft(), scaled)
        painter.restore()

        frame_rect = layout.device_rect(
            framing.frame_x,
            framing.frame_y,
            framing.frame_x + framing.frame_width,
            framing.frame_y + framing.frame_height,
        )
        outside = QRegion(stage_rect) - QRegion(frame_rect)
        if not outside.isEmpty():
            painter.save()
            painter.setClipRegion(outside)
            painter.fillRect(stage_rect, _DIM_COLOR)
            painter.restore()
            pen_w = max(1, min(stage_rect.width(), stage_rect.height()) // 64)
            painter.setPen(QPen(_FRAME_PEN, pen_w))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(frame_rect.adjusted(0, 0, -1, -1))

        self._paint_focus_dim(painter, layout)
        self._paint_guides(painter, layout)
        painter.end()
        return result

    def _paint_focus_dim(self, painter: QPainter, layout: _ViewLayout) -> None:
        """Darken everything outside the previewed guide(s)."""
        keep = QRegion()
        for guide, rect in zip(self._guides, layout.guide_rects):
            if guide.focused:
                keep = keep.united(QRegion(layout.device_rect(*rect)))
        if keep.isEmpty():
            return
        full = QRect(0, 0, layout.size.width(), layout.size.height())
        painter.save()
        painter.setClipRegion(QRegion(full) - keep)
        painter.fillRect(full, _FOCUS_DIM_COLOR)
        painter.restore()

    def _paint_guides(self, painter: QPainter, layout: _ViewLayout) -> None:
        painter.save()
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for guide, rect in zip(self._guides, layout.guide_rects):
            pen = QPen(guide.color, GUIDE_PEN_WIDTH)
            pen.setCosmetic(True)
            if not is_fitted(guide.spec, guide.fit):
                pen.setDashPattern(list(GUIDE_DASH_PATTERN))
            painter.setPen(pen)
            # A 1px pen covers right/bottom edge pixels too, so shrink by one.
            painter.drawRect(layout.device_rect(*rect).adjusted(0, 0, -1, -1))
        painter.restore()

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        if self._pixmap.isNull():
            self._paint_placeholder(painter)
            return

        dpr = self._dpr()
        target = self._device_target(dpr)
        framed = self.framed_pixmap(target)
        if framed.isNull():
            return
        framed.setDevicePixelRatio(dpr)
        origin = self._stage_origin(framed.size(), dpr)
        painter.drawPixmap(origin, framed)
        self._paint_image_outline(painter, target, origin, dpr)
        if self._drop_highlight:
            self._paint_drop_outline(painter)

    def _paint_image_outline(
        self, painter: QPainter, target: QSize, origin: QPointF, dpr: float
    ) -> None:
        """Mark the image edge where pad color surrounds it.

        Drawn just outside the image, on screen only (not in
        :meth:`framed_pixmap`), so the image pixels stay untouched.
        """
        layout = self._layout(target)
        if layout is None:
            return
        framing = layout.framing
        stage = layout.device_rect(0, 0, framing.stage_width, framing.stage_height)
        image = layout.device_rect(
            framing.image_x,
            framing.image_y,
            framing.image_x + framing.image_width,
            framing.image_y + framing.image_height,
        ).intersected(stage)
        if image.isEmpty() or image == stage:
            return
        painter.save()
        painter.translate(origin)
        painter.scale(1 / dpr, 1 / dpr)
        pen = QPen(_IMAGE_OUTLINE_COLOR, 1)
        pen.setCosmetic(True)
        pen.setDashPattern([3.0, 3.0])
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(image.adjusted(-1, -1, 0, 0))
        painter.restore()

    def _paint_placeholder(self, painter: QPainter) -> None:
        rect = self.rect().adjusted(8, 8, -8, -8)
        pen = QPen(self.palette().color(self.foregroundRole()), 1)
        pen.setStyle(Qt.PenStyle.DashLine)
        if self._drop_highlight:
            pen = QPen(self.palette().color(QPalette.ColorRole.Highlight), 2)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect, 8, 8)
        if self._placeholder:
            painter.setPen(self.palette().color(QPalette.ColorRole.PlaceholderText))
            painter.drawText(
                rect,
                int(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap),
                self._placeholder,
            )

    def _paint_drop_outline(self, painter: QPainter) -> None:
        painter.save()
        painter.setPen(QPen(self.palette().color(QPalette.ColorRole.Highlight), 3))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(self.rect().adjusted(1, 1, -2, -2))
        painter.restore()

    def _dpr(self) -> float:
        return self.devicePixelRatioF() or 1.0

    def _device_target(self, dpr: float) -> QSize:
        return QSize(
            max(1, int(self.width() * dpr)),
            max(1, int(self.height() * dpr)),
        )

    def _stage_origin(self, stage: QSize, dpr: float) -> QPointF:
        """Top-left (logical px) where the centered stage pixmap is painted."""
        return QPointF(
            (self.width() - stage.width() / dpr) / 2,
            (self.height() - stage.height() / dpr) / 2,
        )

    def source_pixel_at(self, pos: QPointF) -> tuple[int, int] | None:
        """Source pixel under a widget position, or None off the image."""
        dpr = self._dpr()
        layout = self._layout(self._device_target(dpr))
        if layout is None:
            return None
        framing = layout.framing
        origin = self._stage_origin(layout.size, dpr)
        px = (pos.x() - origin.x()) * dpr
        py = (pos.y() - origin.y()) * dpr
        # device px -> stage units -> source pixels
        ux = px / layout.kx + layout.view_x
        uy = py / layout.ky + layout.view_y
        if not (0 <= ux < framing.stage_width and 0 <= uy < framing.stage_height):
            return None
        size = self._pixmap.size()
        sx = int((ux - framing.image_x) * size.width() // framing.image_width)
        sy = int((uy - framing.image_y) * size.height() // framing.image_height)
        if not (0 <= sx < size.width() and 0 <= sy < size.height()):
            return None
        return sx, sy

    def color_at(self, pos: QPointF) -> QColor | None:
        pixel = self.source_pixel_at(pos)
        if pixel is None:
            return None
        return self._image.pixelColor(*pixel)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt override
        if self._pixmap.isNull() and event.button() == Qt.MouseButton.LeftButton:
            self.emptyClicked.emit()
            event.accept()
            return
        if self._pick_mode and event.button() == Qt.MouseButton.LeftButton:
            color = self.color_at(event.position())
            if color is not None:
                self.set_pick_mode(False)
                self.colorPicked.emit(color)
            event.accept()
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt override
        if self._pick_mode and event.key() == Qt.Key.Key_Escape:
            self.set_pick_mode(False)
            event.accept()
            return
        super().keyPressEvent(event)
