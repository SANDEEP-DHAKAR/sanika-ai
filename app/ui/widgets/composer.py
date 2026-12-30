"""Text box with microphone and send buttons."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFocusEvent, QKeyEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QPlainTextEdit

from app.core.conversation import MAX_MESSAGE_CHARS
from app.ui.icons import icon
from app.ui.widgets.basic import icon_button, restyle

MAX_LINES = 6
MIC_OFF = "Speak (or hold F8). The microphone is off."
PLACEHOLDER = "Message Sanika in Hindi, Hinglish or English"


class _Input(QPlainTextEdit):
    submitted = Signal()
    focus_changed = Signal(bool)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        enter = event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
        if enter and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.submitted.emit()
        else:
            super().keyPressEvent(event)

    def focusInEvent(self, event: QFocusEvent) -> None:
        super().focusInEvent(event)
        self.focus_changed.emit(True)

    def focusOutEvent(self, event: QFocusEvent) -> None:
        super().focusOutEvent(event)
        self.focus_changed.emit(False)


class Composer(QFrame):
    submitted = Signal(str)
    stopped = Signal()
    mic_clicked = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("composer")
        self._busy = self._speaking = self._conversation = False
        row = QHBoxLayout(self)
        row.setContentsMargins(20, 8, 9, 8)
        row.setSpacing(8)

        self.input = _Input()
        self.input.setObjectName("input")
        self.input.setPlaceholderText(PLACEHOLDER)
        self.input.setAccessibleName("Message")
        self.input.setTabChangesFocus(True)
        self.input.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.input.submitted.connect(self._submit)
        self.input.textChanged.connect(self._text_changed)
        self.input.focus_changed.connect(lambda on: restyle(self, "focused", on))
        self.input.document().documentLayout().documentSizeChanged.connect(self._fit_height)

        self.mic = icon_button("mic", MIC_OFF, 42)
        self.mic.setObjectName("mic")
        self.mic.setIcon(icon("mic", tint="text"))
        self.mic.clicked.connect(self.mic_clicked)
        self._stop_icon = self._recording = False
        self.send = icon_button("send", "Send (Enter)", 42)
        self.send.setIcon(icon("send", tint="cyan"))
        self.send.clicked.connect(self._button)

        bottom = Qt.AlignmentFlag.AlignBottom
        row.addWidget(self.input, 1, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.mic, 0, bottom)
        row.addWidget(self.send, 0, bottom)
        self._text_changed()
        self._fit_height()

    def _fit_height(self, *_args) -> None:
        # For this widget the document height is counted in lines, not pixels.
        lines = max(1, min(MAX_LINES, int(self.input.document().size().height())))
        margins = 2 * int(self.input.document().documentMargin()) + 2
        self.input.setFixedHeight(lines * self.input.fontMetrics().lineSpacing() + margins)
        scroll = self.input.document().size().height() > MAX_LINES
        policy = Qt.ScrollBarPolicy
        self.input.setVerticalScrollBarPolicy(
            policy.ScrollBarAsNeeded if scroll else policy.ScrollBarAlwaysOff)

    def set_busy(self, busy: bool) -> None:
        """While Sanika replies, the send button becomes a stop button."""
        self._busy = busy
        self._text_changed()

    def set_speaking(self, speaking: bool) -> None:
        self._speaking = speaking
        self._text_changed()

    def set_recording(self, recording: bool) -> None:
        restyle(self.mic, "recording", recording)
        self._recording = recording
        self._mic_tip()
        self.input.setPlaceholderText(
            "Listening. Speak now, Esc cancels." if recording else PLACEHOLDER)

    def set_conversation(self, on: bool) -> None:
        self._conversation = on
        self._mic_tip()

    def _mic_tip(self) -> None:
        if self._recording:
            tip = ("The microphone is ON. Click to end the conversation." if self._conversation
                   else "The microphone is ON. Click to finish, Esc to cancel.")
        else:
            tip = "Interrupt Sanika and speak." if self._conversation else MIC_OFF
        self.mic.setToolTip(tip)
        self.mic.setAccessibleName(tip)

    def set_waiting(self, waiting: bool) -> None:
        self.mic.setEnabled(not waiting)
        self.input.setPlaceholderText("Turning your speech into text" if waiting else PLACEHOLDER)

    def _shows_stop(self) -> bool:
        """While Sanika speaks, typed text can still be sent."""
        return self._busy or (self._speaking and not self.input.toPlainText().strip())

    def _button(self) -> None:
        if self._shows_stop():
            self.stopped.emit()
        else:
            self._submit()

    def _text_changed(self) -> None:
        stop = self._shows_stop()
        if stop != self._stop_icon:
            self._stop_icon = stop
            self.send.setIcon(icon("stop" if stop else "send", tint="cyan"))
        if stop:
            self.send.setEnabled(True)
            self.send.setToolTip("Stop")
            self.send.setAccessibleName("Stop")
            return
        self.send.setAccessibleName("Send")
        length = len(self.input.toPlainText().strip())
        self.send.setEnabled(0 < length <= MAX_MESSAGE_CHARS)
        self.send.setToolTip("Send (Enter)" if length <= MAX_MESSAGE_CHARS
                             else f"Too long. The limit is {MAX_MESSAGE_CHARS:,} characters.")

    def _submit(self) -> None:
        if self.send.isEnabled() and not self._busy:
            text = self.input.toPlainText().strip()
            self.input.clear()
            self.submitted.emit(text)
