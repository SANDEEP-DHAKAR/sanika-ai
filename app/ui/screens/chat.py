"""Full-size conversation."""

from PySide6.QtWidgets import QHBoxLayout, QWidget

from app.ui.chat_controller import ChatController
from app.ui.voice_controller import VoiceController
from app.ui.widgets.basic import Page
from app.ui.widgets.chat_panel import ChatPanel
from app.ui.widgets.history_list import HistoryList


class ChatScreen(Page):
    def __init__(self, chat: ChatController, voice: VoiceController) -> None:
        super().__init__("Chat", "Enter sends. Shift+Enter starts a new line.", scroll=False)
        row = QHBoxLayout()
        row.setSpacing(22)
        history = HistoryList(chat)
        history.setFixedWidth(240)
        self.panel = ChatPanel(chat, voice)
        row.addWidget(history)
        row.addWidget(self.panel, 1)
        holder = QWidget()
        row.setContentsMargins(0, 0, 0, 0)
        holder.setLayout(row)
        self.body.addWidget(holder, 1)
