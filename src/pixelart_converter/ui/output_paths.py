"""Output file naming rules shared by the main window (no Qt, no disk writes)."""

from __future__ import annotations

import re
from pathlib import Path

from pixelart_converter.models import OutputFormat

# Suffix added to the GIF's stem for the suggested sibling output.
DEFAULT_NAME_SUFFIX = {
    OutputFormat.MP4: "-video",
    OutputFormat.JPEG: "-image",
    OutputFormat.PNG: "-image",
    OutputFormat.GIF: "-converted",
}
# First extension is the one we write; the rest are accepted as-is.
EXTENSIONS = {
    OutputFormat.MP4: (".mp4",),
    OutputFormat.JPEG: (".jpg", ".jpeg"),
    OutputFormat.PNG: (".png",),
    OutputFormat.GIF: (".gif",),
}
_KNOWN_EXTENSIONS = {ext for exts in EXTENSIONS.values() for ext in exts}


def default_output_path(input_path: str | Path, fmt: OutputFormat) -> Path:
    """Same folder and stem as the GIF, e.g. ``art-video.mp4`` / ``art-image.png``."""
    path = Path(input_path)
    return path.with_name(f"{path.stem}{DEFAULT_NAME_SUFFIX[fmt]}{EXTENSIONS[fmt][0]}")


def extension_matches(path: str | Path, fmt: OutputFormat) -> bool:
    return Path(path).suffix.lower() in EXTENSIONS[fmt]


def with_format_extension(path: str | Path, fmt: OutputFormat) -> Path:
    """Swap a known output extension (or add one) so the name matches ``fmt``.

    An unknown suffix such as ``.v2`` is treated as part of the name.
    """
    path = Path(path)
    if extension_matches(path, fmt):
        return path
    if path.suffix.lower() in _KNOWN_EXTENSIONS:
        return path.with_suffix(EXTENSIONS[fmt][0])
    return path.with_name(path.name + EXTENSIONS[fmt][0])


def sequence_path(path: str | Path, index: int) -> Path:
    """Name FFmpeg writes for frame ``index`` of a numbered sequence (``_%03d``)."""
    path = Path(path)
    return path.with_name(f"{path.stem}_{index:03d}{path.suffix}")


def existing_outputs(path: str | Path, *, sequence: bool) -> list[Path]:
    """Files a conversion to ``path`` would replace.

    For a sequence every ``stem_NNN.ext`` next to it counts, since FFmpeg
    numbers from 000 and the frame count is not known here.
    """
    path = Path(path)
    if not sequence:
        return [path] if path.exists() else []
    if not path.parent.is_dir():
        return []
    pattern = re.compile(
        rf"^{re.escape(path.stem)}_\d{{3,}}{re.escape(path.suffix)}$",
        re.IGNORECASE,
    )
    return sorted(p for p in path.parent.iterdir() if pattern.match(p.name))
