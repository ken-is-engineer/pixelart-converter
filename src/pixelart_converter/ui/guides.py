"""Preview guide overlays: parse ``WxH`` / ``W:H`` and place them in the output frame."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum


class GuideKind(str, Enum):
    SIZE = "size"
    RATIO = "ratio"


@dataclass(frozen=True)
class GuideSpec:
    """A guide rectangle: an exact size in output pixels, or an aspect ratio.

    Both kinds are centered in the output frame. A ratio guide is the largest
    rectangle of that aspect that fits inside the frame.
    """

    kind: GuideKind
    width: float
    height: float

    def __post_init__(self) -> None:
        if self.width <= 0 or self.height <= 0:
            raise ValueError("guide width and height must be positive")


_SIZE = re.compile(r"^(\d+)\s*[xX×*]\s*(\d+)$")
_NUMBER = r"(\d+(?:\.\d+)?|\.\d+)"
_RATIO = re.compile(rf"^{_NUMBER}\s*:\s*{_NUMBER}$")


def parse_guide(text: str) -> GuideSpec | None:
    """Parse ``320x240`` (size) or ``16:9`` / ``2.39:1`` (ratio).

    Returns None for blank text. Raises ValueError for anything else.
    """
    token = text.strip()
    if not token:
        return None
    size = _SIZE.fullmatch(token)
    if size is not None:
        return GuideSpec(GuideKind.SIZE, int(size.group(1)), int(size.group(2)))
    ratio = _RATIO.fullmatch(token)
    if ratio is not None:
        return GuideSpec(GuideKind.RATIO, float(ratio.group(1)), float(ratio.group(2)))
    raise ValueError(f"invalid guide: {text!r}")


def is_fitted(spec: GuideSpec, fit: bool) -> bool:
    """Whether the guide is fitted. A ratio has no size of its own, so it always is."""
    return fit or spec.kind is GuideKind.RATIO


def guide_rect(
    spec: GuideSpec, output_width: int, output_height: int, *, fit: bool = True
) -> tuple[int, int, int, int]:
    """Centered guide rectangle ``(x, y, w, h)`` in output pixels.

    Fitted (the default, and always for ratio guides): the largest rectangle
    of the guide's aspect that fits inside the output. Not fitted (size guides
    only): the literal pixel size, which may run past the output; the caller
    clips anything past the stage when drawing.
    """
    if output_width < 1 or output_height < 1:
        raise ValueError("output size must be at least 1x1")
    if not is_fitted(spec, fit):
        width = int(spec.width)
        height = int(spec.height)
    elif output_width * spec.height > output_height * spec.width:
        height = output_height
        width = max(1, min(output_width, round(output_height * spec.width / spec.height)))
    else:
        width = output_width
        height = max(1, min(output_height, round(output_width * spec.height / spec.width)))
    return (output_width - width) // 2, (output_height - height) // 2, width, height
