"""Every UI string has a Japanese translation, and the translator is used."""

from __future__ import annotations

import ast
import os
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from pixelart_converter.errors import ErrorCode, user_message_for
from pixelart_converter.ui import main_window as main_window_mod
from pixelart_converter.ui.i18n import JA, install_translators, preferred_language

_UI = Path(main_window_mod.__file__).parent
_SOURCES = (_UI / "main_window.py", _UI / "reveal.py")


def _ui_strings() -> set[str]:
    found: set[str] = set()
    for source in _SOURCES:
        tree = ast.parse(source.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            if name == "tr" and node.args and isinstance(node.args[0], ast.Constant):
                found.add(node.args[0].value)
            if (
                name == "translate"
                and len(node.args) > 1
                and isinstance(node.args[1], ast.Constant)
            ):
                found.add(node.args[1].value)
    found.update(main_window_mod._OUTPUT_FILTERS.values())
    found.update(user_message_for(code) for code in ErrorCode)
    return found


class JapaneseCatalogTest(unittest.TestCase):
    def test_every_ui_string_is_translated(self) -> None:
        missing = sorted(_ui_strings() - JA.keys())
        self.assertEqual(missing, [])

    def test_placeholders_match(self) -> None:
        import string

        formatter = string.Formatter()
        for source, translated in JA.items():
            fields = {f for _, f, _, _ in formatter.parse(source) if f is not None}
            got = {f for _, f, _, _ in formatter.parse(translated) if f is not None}
            self.assertEqual(fields, got, source)

    def test_language_can_be_forced(self) -> None:
        os.environ["PIXELART_LANG"] = "ja"
        try:
            self.assertEqual(preferred_language(), "ja")
        finally:
            del os.environ["PIXELART_LANG"]


class TranslatorInstallTest(unittest.TestCase):
    def test_window_uses_japanese_when_installed(self) -> None:
        app = QApplication.instance() or QApplication([])
        translators = install_translators(app, "ja")
        try:
            window = main_window_mod.MainWindow()
            self.assertEqual(window.convert_button.text(), "変換")
            window.close()
        finally:
            for translator in translators:
                app.removeTranslator(translator)
        window = main_window_mod.MainWindow()
        self.assertEqual(window.convert_button.text(), "Convert")
        window.close()

    def test_english_installs_nothing(self) -> None:
        app = QApplication.instance() or QApplication([])
        self.assertEqual(install_translators(app, "en"), [])


if __name__ == "__main__":
    unittest.main()
