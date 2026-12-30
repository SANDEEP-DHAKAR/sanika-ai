"""The main window: sidebar, screens, shortcuts and background sync."""

from collections.abc import Callable

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QHBoxLayout, QMainWindow

from app.core import identity
from app.core.context import AppContext
from app.services.sync import SyncResult
from app.services.preferences import VoicePreferences
from app.tools.base import Answer, Question
from app.ui.chat_controller import ChatController
from app.ui.screens.activity import ActivityScreen
from app.ui.screens.ai_settings import AISettingsScreen
from app.ui.screens.automation import AutomationScreen
from app.ui.screens.chat import ChatScreen
from app.ui.screens.dashboard import DashboardScreen
from app.ui.screens.memory import MemoryScreen
from app.ui.screen_grabber import ScreenGrabber
from app.ui.screens.voice_settings import VoiceSettingsScreen
from app.ui.tasks import TaskRunner
from app.ui.theme import COLORS
from app.ui.voice_controller import VoiceController
from app.ui.widgets.background import Background
from app.ui.widgets.fade_stack import FadeStack
from app.ui.widgets.permission_dialog import PermissionDialog
from app.ui.widgets.sidebar import Sidebar
from app.utils.windows_shell import blend_title_bar

SYNC_EVERY_MS = 5 * 60 * 1000  # also catches changes made while offline
SYNC_SOON_MS = 2000  # after a change in a chat; several quick changes go together
COMPACT_BELOW = 1120


class MainWindow(QMainWindow):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self._ctx = ctx
        self.tasks = TaskRunner(self)
        self.chat = ChatController(ctx.ai, ctx.history, self.tasks, self)
        self.voice = VoiceController(ctx.voice, ctx.db, self.chat, self)
        self._syncing = self._sync_again = False
        self.setWindowTitle(identity.NAME)
        self.setMinimumSize(860, 600)
        self.resize(1360, 840)

        self.dashboard = DashboardScreen(ctx, self.tasks, self.chat, self.voice, self.sync)
        self.chat_screen = ChatScreen(self.chat, self.voice)
        self.ai_settings = AISettingsScreen(ctx, self.tasks)
        self.voice_settings = VoiceSettingsScreen(ctx, self.tasks, self.voice)
        self.activity = ActivityScreen(ctx, self.tasks)
        self.memory = MemoryScreen(ctx, self.tasks)
        self.automation = AutomationScreen(ctx, self.tasks)
        self.question: PermissionDialog | None = None
        self.chat.permission_needed.connect(self._ask_permission)
        self.chat.permission_closed.connect(self._close_question)
        self._grabber = ScreenGrabber(self)
        ctx.pc.grab_screen = self._grabber.save
        pages = [
            ("dashboard", "Dashboard", self.dashboard),
            ("chat", "Chat", self.chat_screen),
            ("memory", "Memory", self.memory),
            ("automation", "Automation", self.automation),
            ("ai", "AI settings", self.ai_settings),
            ("voice", "Voice settings", self.voice_settings),
            ("activity", "Activity", self.activity),
        ]
        root = Background()
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.sidebar = Sidebar([(icon, title) for icon, title, _ in pages], settings_from=4)
        self.stack = FadeStack()
        for index, (_, _, page) in enumerate(pages):
            self.stack.addWidget(page)
            QShortcut(QKeySequence(f"Ctrl+{index + 1}"), self,
                      activated=lambda i=index: self.go_to(i))
        layout.addWidget(self.sidebar)
        layout.addWidget(self.stack, 1)
        self.setCentralWidget(root)
        self.sidebar.selected.connect(self.go_to)
        self.sidebar.set_current(0)
        self.voice.recording_changed.connect(self.sidebar.mic_on.setVisible)
        self.voice.consent_needed.connect(self.voice_settings.ask_for_microphone)
        QShortcut(QKeySequence("Esc"), self, activated=self.voice.cancel)
        QShortcut(QKeySequence("Ctrl+N"), self, activated=self.chat.new)
        for changed in (self.ai_settings.secrets_changed, self.ai_settings.ai_changed):
            changed.connect(self.dashboard.system.refresh)
            changed.connect(self.chat.refresh_ready)

        self._timer = QTimer(self)
        self._timer.setInterval(SYNC_EVERY_MS)
        self._timer.timeout.connect(self.sync)
        self._timer.start()
        self._soon = QTimer(self, singleShot=True, interval=SYNC_SOON_MS)
        self._soon.timeout.connect(self.sync)
        self.chat.reply_ended.connect(lambda _stopped: self._sync_soon())
        self.chat.list_changed.connect(self._sync_soon)
        QTimer.singleShot(0, self._started)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        blend_title_bar(int(self.winId()), COLORS["navy"], COLORS["text"])

    def _started(self) -> None:
        self.dashboard.chat_panel.composer.input.setFocus()
        self.dashboard.system.refresh()
        self.chat.refresh_ready()
        self.chat.load_list()
        self.tasks.run(self._ctx.ai.preload, lambda _: None)
        if VoicePreferences.load(self._ctx.db).microphone_allowed:
            self.tasks.run(self._ctx.voice.preload, lambda _: None)

    def _ask_permission(self, question: Question, give: Callable[[Answer], None]) -> None:
        self._close_question()
        dialog = self.question = PermissionDialog(question, self)

        def finished(_result: int) -> None:
            if self.question is dialog:
                self.question = None
            give(dialog.answer)
            dialog.deleteLater()
        dialog.finished.connect(finished)
        if self.isMinimized():
            self.showNormal()
        dialog.open()
        QApplication.alert(self)  # flashes in the taskbar when another app is in front

    def _close_question(self) -> None:
        if self.question is not None:
            self.question.reject()

    def go_to(self, index: int) -> None:
        self.sidebar.set_current(index)
        self.stack.show_page(index)
        if index == 1:
            self.chat_screen.panel.composer.input.setFocus()

    def _sync_soon(self) -> None:
        if self._ctx.sync.enabled:
            self._soon.start()

    def sync(self) -> None:
        if self._syncing:
            self._sync_again = True  # for example, the password changed meanwhile
            return
        self._syncing = True
        self.tasks.run(self._ctx.sync.sync, self._synced, self._sync_failed)

    def _synced(self, result: SyncResult) -> None:
        self._syncing = False
        self.dashboard.system.show_sync(result)
        if result.downloaded:
            self.chat.load_list()
        if self._sync_again:
            self._sync_again = False
            self.sync()

    def _sync_failed(self, _error: Exception) -> None:
        self._synced(SyncResult(False, "Sync failed unexpectedly. See logs/sanika.log."))

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_F8:
            if not event.isAutoRepeat():
                self.voice.start(hold=True)
        else:
            super().keyPressEvent(event)

    def keyReleaseEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_F8:
            if not event.isAutoRepeat() and self.voice.holding:
                self.voice.finish()
        else:
            super().keyReleaseEvent(event)

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        # The key release is not delivered to a window that lost the focus.
        if (event.type() == QEvent.Type.ActivationChange and not self.isActiveWindow()
                and self.voice.holding):
            self.voice.finish()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.sidebar.set_compact(self.width() < COMPACT_BELOW)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._timer.stop()
        self._soon.stop()
        self.hide()
        self.voice.close()
        self.chat.close()
        self.tasks.stop()
        event.accept()
