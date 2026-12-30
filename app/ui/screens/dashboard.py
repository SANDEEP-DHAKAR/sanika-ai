"""Home: avatar, voice waves, chat, system status and conversations."""

from datetime import datetime

from PySide6.QtCore import QEasingCurve, Qt, QVariantAnimation
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from app.core import identity
from app.core.assistant_state import AssistantState
from app.ui.chat_controller import ChatController
from app.ui.theme import animations_enabled
from app.ui.voice_controller import VoiceController
from app.ui.widgets.avatar import Avatar
from app.ui.widgets.basic import label, restyle
from app.ui.widgets.chat_panel import ChatPanel
from app.ui.widgets.history_list import HistoryList
from app.ui.widgets.system_panel import SystemPanel
from app.ui.widgets.visualizer import Visualizer

SIDE_PANEL_FROM = 900  # width of this screen


def greeting(hour: int) -> str:
    if 5 <= hour < 12:
        return "Good morning"
    if 12 <= hour < 17:
        return "Good afternoon"
    return "Good evening"


class DashboardScreen(QWidget):
    def __init__(self, ctx, tasks, chat: ChatController, voice: VoiceController,
                 request_sync) -> None:
        super().__init__()
        root = QHBoxLayout(self)
        root.setContentsMargins(34, 20, 24, 24)
        root.setSpacing(30)

        centre = QVBoxLayout()
        centre.setSpacing(12)
        hero = QHBoxLayout()
        hero.setSpacing(26)
        self.avatar = Avatar()
        hero.addWidget(self.avatar)
        words = QVBoxLayout()
        words.setSpacing(6)
        words.addStretch(1)
        self._greeting = label("", "hero", wrap=True)
        words.addWidget(self._greeting)
        words.addWidget(label(f"I am {identity.SHORT_NAME}, your personal assistant.", "muted", wrap=True))
        words.addSpacing(6)
        self.status = label("", "pill")
        words.addWidget(self.status, 0, Qt.AlignmentFlag.AlignLeft)
        words.addSpacing(8)
        self.visualizer = Visualizer()
        words.addWidget(self.visualizer)
        words.addStretch(1)
        hero.addLayout(words, 1)
        centre.addLayout(hero)
        self.chat_panel = ChatPanel(chat, voice)
        centre.addWidget(self.chat_panel, 1)
        root.addLayout(centre, 1)

        self.side = QWidget()
        self.side.setFixedWidth(292)
        side = QVBoxLayout(self.side)
        side.setContentsMargins(0, 0, 0, 0)
        side.setSpacing(16)
        self.system = SystemPanel(ctx, tasks, request_sync)
        side.addWidget(self.system)
        side.addWidget(HistoryList(chat), 1)
        root.addWidget(self.side)

        chat.state_changed.connect(self.set_state)
        voice.level.connect(self.visualizer.set_level)
        voice.level.connect(self.avatar.set_level)
        self._chat = chat
        self._growth = QVariantAnimation(self, duration=260)
        self._growth.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._growth.valueChanged.connect(lambda size: self.avatar.setFixedSize(size, size))
        chat.message_added.connect(lambda _: self._fit_avatar())
        chat.conversation_changed.connect(self._fit_avatar)
        self.set_state(chat.state)

    def set_state(self, state: AssistantState) -> None:
        self.avatar.set_state(state)
        self.visualizer.set_state(state)
        self.status.setText(f"●  {state.value}")
        restyle(self.status, "tone", "info" if state is AssistantState.OFFLINE else "ok")

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._greeting.setText(f"{greeting(datetime.now().hour)}, {identity.OWNER}")

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.side.setVisible(self.width() >= SIDE_PANEL_FROM)
        self._fit_avatar(smooth=False)

    def _fit_avatar(self, smooth: bool = True) -> None:
        """Large on an empty chat. Smaller during one, so that the messages get the room."""
        share, low, high = (0.27, 140, 230) if self._chat.messages else (0.5, 170, 430)
        size = max(low, min(high, int(self.height() * share)))
        self._growth.stop()
        if smooth and self.isVisible() and animations_enabled():
            self._growth.setStartValue(self.avatar.width())
            self._growth.setEndValue(size)
            self._growth.start()
        else:
            self.avatar.setFixedSize(size, size)
