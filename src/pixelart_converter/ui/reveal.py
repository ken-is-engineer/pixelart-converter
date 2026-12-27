"""Show a finished output in Finder / Explorer, or open it."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QUrl
from PySide6.QtGui import QDesktopServices


def reveal_label() -> str:
    """Button text naming this platform's file manager."""
    if sys.platform == "darwin":
        return QCoreApplication.translate("reveal", "Show in Finder")
    if sys.platform.startswith("win"):
        return QCoreApplication.translate("reveal", "Show in Explorer")
    return QCoreApplication.translate("reveal", "Open folder")


def reveal_in_file_manager(path: str | Path) -> bool:
    """Select ``path`` in the file manager (or open its folder where that is not possible)."""
    path = Path(path)
    try:
        if sys.platform == "darwin" and path.exists():
            subprocess.Popen(["open", "-R", str(path)])
            return True
        if sys.platform.startswith("win") and path.exists():
            subprocess.Popen(["explorer", f"/select,{path}"])
            return True
    except OSError:
        pass
    folder = path if path.is_dir() else path.parent
    return QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))


def open_file(path: str | Path) -> bool:
    return QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
