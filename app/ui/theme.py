"""Colours, fonts and the application style sheet."""

import ctypes
import logging
import sys
from pathlib import Path
from string import Template

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

log = logging.getLogger(__name__)
STYLE_FILE = Path(__file__).parent / "styles" / "theme.qss"

COLORS = {
    "bg": "#060A17",
    "navy": "#0B1532",
    "panel_strong": "#0F1730",
    "field": "rgba(3, 6, 18, 150)",
    "line": "#A5BEFF",
    "border": "rgba(165, 190, 255, 26)",
    "border_strong": "rgba(165, 190, 255, 52)",
    "text": "#EDF2FF",
    "muted": "#98A5C6",
    "cyan": "#22D3EE",
    "blue": "#3B82F6",
    "purple": "#A78BFA",
    "ok": "#34D399",
    "warn": "#FBBF24",
    "fail": "#F87171",
}
TEXT_FONTS = ["Segoe UI Variable Text", "Segoe UI", "Nirmala UI"]
DISPLAY_FONTS = ["Segoe UI Variable Display", "Segoe UI", "Nirmala UI"]
BRAND_FONTS = ["Bahnschrift", "Segoe UI Variable Display", "Segoe UI"]


def color(name: str, alpha: int = 255) -> QColor:
    result = QColor(COLORS[name])
    result.setAlpha(alpha)
    return result


def animations_enabled() -> bool:
    """Follow Windows: Settings > Accessibility > Visual effects > Animation effects."""
    if sys.platform != "win32":
        return True
    enabled = ctypes.c_int(1)
    ok = ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0)
    return bool(enabled.value) if ok else True


def _css_fonts(names: list[str]) -> str:
    return ", ".join(f'"{n}"' for n in names)


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    app.styleHints().setColorScheme(Qt.ColorScheme.Dark)  # also darkens the title bar

    font = QFont()
    font.setFamilies(TEXT_FONTS)
    font.setPixelSize(14)
    app.setFont(font)

    palette = app.palette()
    roles = QPalette.ColorRole
    for role, name in (
        (roles.Window, "bg"), (roles.Base, "panel_strong"), (roles.Text, "text"),
        (roles.WindowText, "text"), (roles.ButtonText, "text"), (roles.Button, "panel_strong"),
        (roles.Highlight, "blue"), (roles.PlaceholderText, "muted"),
        (roles.Link, "cyan"),
    ):
        palette.setColor(role, color(name))
    app.setPalette(palette)

    template = Template(STYLE_FILE.read_text(encoding="utf-8"))
    app.setStyleSheet(template.substitute(
        COLORS, chevron=(STYLE_FILE.parent / "chevron.svg").as_posix(),
        check=(STYLE_FILE.parent / "check.svg").as_posix(),
        text_font=_css_fonts(TEXT_FONTS), display_font=_css_fonts(DISPLAY_FONTS),
        brand_font=_css_fonts(BRAND_FONTS)
    ))
