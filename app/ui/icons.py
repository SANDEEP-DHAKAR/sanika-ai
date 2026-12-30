"""Icons from the font that ships with Windows 11, so no image files are needed."""

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QIcon, QPainter, QPixmap

from app.ui.theme import color

GLYPHS = {
    "dashboard": 0xE80F, "chat": 0xE8BD, "memory": 0xE8F1, "automation": 0xE945,
    "ai": 0xE99A, "voice": 0xE767, "activity": 0xE81C, "mic": 0xE720, "send": 0xE724,
    "add": 0xE710, "refresh": 0xE72C, "lock": 0xE72E, "copy": 0xE8C8, "more": 0xE712, "stop": 0xE71A,
    "weather": 0xE706,
}
FONTS = ["Segoe Fluent Icons", "Segoe MDL2 Assets"]


def _pixmap(name: str, size: int, tint: QColor) -> QPixmap:
    screen = QGuiApplication.primaryScreen()
    ratio = screen.devicePixelRatio() if screen else 1.0
    pixmap = QPixmap(QSize(round(size * ratio), round(size * ratio)))
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    font = QFont()
    font.setFamilies(FONTS)
    font.setPixelSize(size)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    painter.setFont(font)
    painter.setPen(tint)
    painter.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, chr(GLYPHS[name]))
    painter.end()
    return pixmap


def icon(name: str, size: int = 18, tint: str = "muted", active: str = "cyan") -> QIcon:
    result = QIcon(_pixmap(name, size, color(tint)))
    result.addPixmap(_pixmap(name, size, color(active)), QIcon.Mode.Normal, QIcon.State.On)
    result.addPixmap(_pixmap(name, size, color("muted", 110)), QIcon.Mode.Disabled)
    return result
