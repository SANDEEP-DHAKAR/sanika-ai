"""Small building blocks shared by the screens."""

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from app.ui.icons import icon


def label(text: str, name: str = "", wrap: bool = False) -> QLabel:
    result = QLabel(text)
    result.setTextFormat(Qt.TextFormat.PlainText)
    result.setObjectName(name)
    result.setWordWrap(wrap)
    return result


def restyle(widget: QWidget, prop: str, value: object) -> None:
    """Set a property used by the style sheet and apply it at once."""
    if widget.property(prop) != value:
        widget.setProperty(prop, value)
        widget.style().unpolish(widget)
        widget.style().polish(widget)


def icon_button(name: str, tooltip: str, size: int = 36) -> QPushButton:
    button = QPushButton()
    button.setObjectName("icon")
    button.setIcon(icon(name))
    button.setIconSize(QSize(18, 18))
    button.setFixedSize(size, size)
    button.setToolTip(tooltip)
    button.setAccessibleName(tooltip)
    return button


class Card(QFrame):
    def __init__(self, title: str = "", subtitle: str = "") -> None:
        super().__init__()
        self.setObjectName("card")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(22, 18, 22, 20)
        self.body.setSpacing(10)
        if title:
            self.body.addWidget(label(title, "h2"))
        if subtitle:
            self.body.addWidget(label(subtitle, "muted", wrap=True))

    def field(self, name: str, widget: QWidget) -> None:
        caption = label(name, "small")
        caption.setBuddy(widget)
        widget.setAccessibleName(name)
        self.body.addWidget(caption)
        self.body.addWidget(widget)


class Page(QWidget):
    """A screen with a heading and a scrolling body."""

    def __init__(self, title: str, subtitle: str, scroll: bool = True) -> None:
        super().__init__()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(38, 32, 34, 26)
        outer.setSpacing(4)
        outer.addWidget(label(title, "h1"))
        outer.addWidget(label(subtitle, "muted", wrap=True))
        outer.addSpacing(18)
        content = QWidget()
        self.body = QVBoxLayout(content)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(18)
        if scroll:
            area = QScrollArea()
            area.setWidgetResizable(True)
            area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            area.setWidget(content)
            self.body.setContentsMargins(0, 0, 8, 0)
            outer.addWidget(area, 1)
        else:
            outer.addWidget(content, 1)
