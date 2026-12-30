"""Messages plus text box. Used on both Dashboard and Chat, showing the same conversation."""

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from app.core import identity
from app.ui.chat_controller import ChatController
from app.ui.voice_controller import VoiceController
from app.ui.widgets.basic import label
from app.ui.widgets.chat_view import ChatView
from app.ui.widgets.composer import Composer

# Each one shows something Sanika can really do.
SUGGESTIONS = (
    ("weather", "Aaj ka mausam kaisa rahega?"),
    ("automation", "Mere laptop ka haal batao"),
    ("memory", "Mere baare mein kya yaad hai?"),
    ("chat", "Mujhe aaj ke liye motivate karo"),
)


class ChatPanel(QWidget):
    def __init__(self, chat: ChatController, voice: VoiceController) -> None:
        super().__init__()
        self._chat = chat
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        self.view = ChatView(f"Namaste {identity.OWNER}. Ask anything, or begin with one of these.",
                             SUGGESTIONS)
        self.composer = Composer()
        self.hint = label("", "small", wrap=True)
        self.hint.setProperty("tone", "warn")
        self.hint.hide()
        self._hint_timer = QTimer(self, singleShot=True, interval=10_000)
        self._hint_timer.timeout.connect(self.hint.hide)
        layout.addWidget(self.view, 1)
        layout.addWidget(self.hint)
        self.conversation = QFrame()
        self.conversation.setObjectName("live")
        bar = QHBoxLayout(self.conversation)
        bar.setContentsMargins(16, 7, 8, 7)
        text = label("Conversation is on. Sanika listens again after each reply. Say \"bas\" or press Esc to end it.",
                     "small", wrap=True)
        text.setProperty("tone", "ok")
        self.end = QPushButton("End conversation")
        self.end.clicked.connect(chat.stop)
        self.end.clicked.connect(voice.cancel)
        bar.addWidget(text, 1)
        bar.addWidget(self.end)
        self.conversation.hide()
        layout.addWidget(self.conversation)
        voice.conversation_changed.connect(self.conversation.setVisible)
        voice.conversation_changed.connect(self.composer.set_conversation)
        layout.addWidget(self.composer)
        self.composer.submitted.connect(chat.send)
        self.composer.stopped.connect(chat.stop)
        self.composer.stopped.connect(voice.cancel)
        self.composer.mic_clicked.connect(voice.toggle)
        voice.recording_changed.connect(self.composer.set_recording)
        voice.waiting_changed.connect(self.composer.set_waiting)
        voice.speaking_changed.connect(self.composer.set_speaking)
        voice.message.connect(self._show_hint)
        self.view.retry.connect(chat.retry)
        self.view.suggested.connect(chat.send)
        chat.busy_changed.connect(self.composer.set_busy)
        chat.message_updated.connect(self.view.update_message)
        chat.message_added.connect(self.view.add_message)
        chat.conversation_changed.connect(self._reload)
        self._reload()

    def _show_hint(self, text: str) -> None:
        self.hint.setText(text)
        self.hint.setVisible(bool(text))
        self._hint_timer.start()

    def _reload(self) -> None:
        self.view.show_messages(self._chat.messages)
