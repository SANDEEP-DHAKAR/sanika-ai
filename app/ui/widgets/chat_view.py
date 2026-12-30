"""Scrolling list of message bubbles."""

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from app.core.conversation import Message, Role
from app.ui.icons import icon
from app.ui.widgets.basic import icon_button, label
from app.ui.widgets.logo import Logo
from app.ui.widgets.markdown_view import MarkdownView

SENDER = {Role.USER: "You", Role.ASSISTANT: "Sanika", Role.NOTICE: "App"}
MAX_BUBBLE = 680
UNLIMITED = 16_777_215
PAGE = 40  # messages drawn at once; older ones on request


class Bubble(QWidget):
    retry = Signal()

    def __init__(self, message: Message) -> None:
        super().__init__()
        self.message = message
        frame = QFrame()
        frame.setObjectName(f"bubble_{message.role.value}")
        inner = QVBoxLayout(frame)
        plain = message.role is Role.ASSISTANT  # her words stand free, without a box
        inner.setContentsMargins(*((2, 0, 2, 4) if plain else (16, 10, 16, 12)))
        inner.setSpacing(3)
        header = QHBoxLayout()
        header.setSpacing(8)
        if plain:
            header.addWidget(Logo(16))
            header.addWidget(label(SENDER[message.role], "sender"))
            header.addWidget(label(f"{message.at:%H:%M}", "small"), 1)
        else:
            header.addWidget(label(f"{SENDER[message.role]}  {message.at:%H:%M}", "small"), 1)
        inner.addLayout(header)

        self.text: QLabel | MarkdownView
        if message.role is Role.ASSISTANT:
            self.copy = icon_button("copy", "Copy this reply", 24)
            self.copy.clicked.connect(
                lambda: QGuiApplication.clipboard().setText(self.message.text))
            header.addWidget(self.copy)
            self.text = MarkdownView()
        else:
            self.text = label("", wrap=True)
            self.text.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse
                | Qt.TextInteractionFlag.TextSelectableByKeyboard)
            self.text.setCursor(Qt.CursorShape.IBeamCursor)
        inner.addWidget(self.text)
        if message.can_retry:
            self.retry_button = QPushButton("Try again")
            self.retry_button.clicked.connect(self.retry)
            inner.addSpacing(4)
            inner.addWidget(self.retry_button, 0, Qt.AlignmentFlag.AlignLeft)

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        if message.role is Role.USER:
            row.addStretch(1)
        row.addWidget(frame)
        if message.role is not Role.USER:
            row.addStretch(1)
        self.refresh()

    def refresh(self) -> None:
        if isinstance(self.text, MarkdownView):
            shown = self.message.text
            if self.message.status or not shown:
                shown = f"{shown}\n\n*{self.message.status or 'Thinking'}…*".strip()
            self.text.show_markdown(shown)
            self.copy.setEnabled(bool(self.message.text))
        else:
            self.text.setText(self.message.text)

    def fit(self, available: int) -> None:
        """As wide as the text needs, up to a comfortable reading width."""
        limit = max(40, min(MAX_BUBBLE, int(available * 0.8) - 30))
        self.text.ensurePolished()
        if isinstance(self.text, MarkdownView):
            self.text.fit(limit)
            return
        metrics = self.text.fontMetrics()
        natural = max(metrics.horizontalAdvance(line.replace("\t", " " * 8))
                      for line in self.message.text.split("\n")) + 6
        width = max(40, min(natural, limit))
        # An earlier fixed height would otherwise count as the minimum.
        self.text.setMinimumHeight(0)
        self.text.setMaximumHeight(UNLIMITED)
        self.text.setFixedWidth(width)
        self.text.setFixedHeight(self.text.heightForWidth(width))


class ChatView(QScrollArea):
    retry = Signal()
    suggested = Signal(str)

    def __init__(self, empty_text: str, suggestions: tuple[tuple[str, str], ...] = ()) -> None:
        super().__init__()
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        self._layout = QVBoxLayout(content)
        self._layout.setContentsMargins(4, 4, 10, 4)
        self._layout.setSpacing(18)
        self._empty = QWidget()
        start = QGridLayout(self._empty)
        start.setContentsMargins(0, 6, 0, 0)
        start.setSpacing(12)
        start.addWidget(label(empty_text, "muted", wrap=True), 0, 0, 1, 2)
        self.suggestions: list[QPushButton] = []
        for i, (symbol, text) in enumerate(suggestions):
            button = QPushButton(f"   {text}")
            button.setObjectName("suggestion")
            button.setIcon(icon(symbol, tint="cyan"))
            button.setIconSize(QSize(18, 18))
            button.clicked.connect(lambda _=False, t=text: self.suggested.emit(t))
            start.addWidget(button, 1 + i // 2, i % 2)
            self.suggestions.append(button)
        self._layout.addWidget(self._empty)
        self.earlier = QPushButton("Show earlier messages")
        self.earlier.clicked.connect(self._show_earlier)
        self.earlier.hide()
        self._layout.addWidget(self.earlier, 0, Qt.AlignmentFlag.AlignHCenter)
        self._layout.addStretch(1)
        self.setWidget(content)
        self.bubbles: list[Bubble] = []
        self._messages: list[Message] = []
        self._first = 0  # index of the oldest message drawn
        self._rebuild = False  # another chat was opened while this view was hidden
        self._stale = False  # text changed while this view was hidden
        self._follow = True  # stay at the newest message
        self.verticalScrollBar().valueChanged.connect(self._scrolled)
        self.verticalScrollBar().rangeChanged.connect(self._range_changed)

    def show_messages(self, messages: list[Message]) -> None:
        """Show another chat. A hidden view waits until it is needed."""
        self._messages = messages
        self._first = max(0, len(messages) - PAGE)
        for bubble in self.bubbles:
            self._layout.removeWidget(bubble)
            bubble.hide()
            bubble.deleteLater()
        self.bubbles = []
        self._empty.setVisible(not messages)
        self.earlier.setVisible(self._first > 0)
        self._rebuild = not self.isVisible()
        if not self._rebuild:
            for message in messages[self._first:]:
                self.add_message(message)

    def add_message(self, message: Message) -> None:
        if self._rebuild:
            return
        self._empty.hide()
        self._follow = True
        self._insert(self._layout.count() - 1, message)
        self.bubbles.append(self.bubbles.pop(0))
        QTimer.singleShot(0, self._to_bottom)

    def _insert(self, position: int, message: Message) -> None:
        """Create a bubble and put it first in the list of bubbles."""
        bubble = Bubble(message)
        bubble.retry.connect(self.retry)
        self._layout.insertWidget(position, bubble)
        self.bubbles.insert(0, bubble)
        bubble.fit(self.viewport().width())

    def _show_earlier(self) -> None:
        bar = self.verticalScrollBar()
        from_bottom = bar.maximum() - bar.value()
        start = max(0, self._first - PAGE)
        for message in reversed(self._messages[start:self._first]):
            self._insert(2, message)  # after the empty text and the button
        self._first = start
        self.earlier.setVisible(start > 0)
        self._follow = False
        self.widget().layout().activate()
        self.widget().adjustSize()
        bar.setValue(bar.maximum() - from_bottom)  # keep the same text in view

    def update_message(self, message: Message) -> None:
        """Called many times while a reply streams in."""
        if not self.isVisible():
            self._stale = True
            return
        for bubble in reversed(self.bubbles):
            if bubble.message is message:
                bubble.refresh()
                bubble.fit(self.viewport().width())
                return

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._rebuild:
            self._stale = False
            self.show_messages(self._messages)
        elif self._stale:
            self._stale = False
            for bubble in self.bubbles:
                bubble.refresh()
                bubble.fit(self.viewport().width())

    def _scrolled(self, value: int) -> None:
        # Scrolling up to read stops the automatic following.
        self._follow = value >= self.verticalScrollBar().maximum() - 30

    def _range_changed(self, _low: int, high: int) -> None:
        if self._follow:
            self.verticalScrollBar().setValue(high)

    def _to_bottom(self) -> None:
        self.widget().layout().activate()
        self.verticalScrollBar().setValue(self.verticalScrollBar().maximum())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        for bubble in self.bubbles:
            bubble.fit(self.viewport().width())
