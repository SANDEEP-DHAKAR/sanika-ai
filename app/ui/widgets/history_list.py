"""List of conversations with search, new, rename and delete."""

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QHBoxLayout, QInputDialog, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox,
)

from app.core.conversation import Conversation
from app.ui.chat_controller import ChatController
from app.ui.widgets.basic import Card, icon_button, label


class HistoryList(Card):
    def __init__(self, chat: ChatController) -> None:
        super().__init__()
        self._chat = chat
        self._matches: set[str] | None = None  # None while not searching
        header = QHBoxLayout()
        header.setSpacing(2)
        header.addWidget(label("Conversations", "h2"), 1)
        self.more_button = icon_button("more", "Rename or delete this chat", 32)
        self.more_button.clicked.connect(self._menu_for_current)
        header.addWidget(self.more_button)
        self.new_button = icon_button("add", "New chat (Ctrl+N)", 32)
        self.new_button.clicked.connect(self._new)
        header.addWidget(self.new_button)
        self.body.addLayout(header)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Search chats")
        self.search.setAccessibleName("Search chats")
        self.search.setClearButtonEnabled(True)
        self._delay = QTimer(self, singleShot=True, interval=250)  # wait for typing to pause
        self._delay.timeout.connect(self._search)
        self.search.textChanged.connect(lambda: self._delay.start())
        self.body.addWidget(self.search)

        self.list = QListWidget()
        self.list.setAccessibleName("Conversations")
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu_at)
        self.list.currentItemChanged.connect(self._selected)
        only_here = Qt.ShortcutContext.WidgetShortcut
        for key, action in ((Qt.Key.Key_F2, self.rename), (Qt.Key.Key_Delete, self.delete)):
            QShortcut(QKeySequence(key), self.list, context=only_here,
                      activated=lambda act=action: act(self._chat.conversations.current))
        self.body.addWidget(self.list, 1)
        self.status = label("", "small", wrap=True)
        self.body.addWidget(self.status)
        chat.list_changed.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        conversations = self._chat.conversations
        for conversation in conversations.items:
            if self._matches is not None and conversation.id not in self._matches:
                continue
            item = QListWidgetItem(conversation.title)
            item.setToolTip(f"{conversation.title}\n{conversation.last_at:%d %b %Y, %H:%M}")
            item.setData(Qt.ItemDataRole.UserRole, conversation.id)
            self.list.addItem(item)
            if conversation is conversations.current:
                self.list.setCurrentItem(item)
        self.list.blockSignals(False)
        self.more_button.setEnabled(not conversations.current.is_empty)
        self.status.setText("No chat found" if self._matches is not None and not self.list.count()
                            else "")
        self.status.setVisible(bool(self.status.text()))

    # Search

    def _search(self) -> None:
        words = self.search.text().strip()
        if words:
            self._chat.search(words, lambda ids: self._show_matches(words, ids))
        else:
            self._matches = None
            self.refresh()

    def _show_matches(self, words: str, ids: set[str]) -> None:
        if words == self.search.text().strip():  # ignore answers to older searches
            self._matches = ids
            self.refresh()

    # Actions

    def _new(self) -> None:
        self.search.clear()
        self._matches = None
        self._chat.new()

    def _selected(self, item: QListWidgetItem | None) -> None:
        if item is not None:
            self._chat.select(item.data(Qt.ItemDataRole.UserRole))

    def _menu_at(self, position: QPoint) -> None:
        item = self.list.itemAt(position)
        if item is not None:
            chat = self._chat.conversations.find(item.data(Qt.ItemDataRole.UserRole))
            self._menu(chat, self.list.viewport().mapToGlobal(position))

    def _menu_for_current(self) -> None:
        below = self.more_button.mapToGlobal(self.more_button.rect().bottomLeft())
        self._menu(self._chat.conversations.current, below)

    def _menu(self, conversation: Conversation | None, where: QPoint) -> None:
        if conversation is None or conversation.is_empty:
            return
        menu = QMenu(self)
        rename, delete = menu.addAction("Rename"), menu.addAction("Delete")
        chosen = menu.exec(where)
        menu.deleteLater()
        if chosen is rename:
            self.rename(conversation)
        elif chosen is delete:
            self.delete(conversation)

    def rename(self, conversation: Conversation) -> None:
        if conversation.is_empty:
            return
        title, ok = QInputDialog.getText(self, "Rename chat", "New name", text=conversation.title)
        if ok:
            self._chat.rename(conversation.id, title)

    def delete(self, conversation: Conversation) -> None:
        if conversation.is_empty:
            return
        box = QMessageBox(QMessageBox.Icon.Warning, "Delete chat",
                          f"Delete \"{conversation.title}\"? This cannot be undone.", parent=self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        delete = box.addButton("Delete", QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole))
        box.exec()
        if box.clickedButton() is delete:
            self._chat.delete(conversation.id)
        box.deleteLater()
