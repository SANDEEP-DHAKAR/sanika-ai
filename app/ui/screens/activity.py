"""The action log: everything Sanika has done."""

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QHBoxLayout, QHeaderView, QLineEdit, QPushButton, QTableWidget,
    QTableWidgetItem,
)

from app.database.models import ActionLogEntry
from app.ui.theme import color
from app.ui.widgets.basic import Card, Page, label

LIMIT = 200
STATUS_COLOR = {"ok": "ok", "saved": "ok", "failed": "fail", "denied": "warn"}


class ActivityScreen(Page):
    def __init__(self, ctx, tasks) -> None:
        super().__init__("Activity history", f"The last {LIMIT} actions, newest first.", scroll=False)
        self._ctx, self._tasks = ctx, tasks
        tools = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Filter by action, result or detail")
        self.search.setAccessibleName("Filter")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.load)
        tools.addWidget(self.search, 1)
        tools.addWidget(refresh)
        self.body.addLayout(tools)

        card = Card()
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Time", "Action", "Result", "Detail"])
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(38)
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        header = self.table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        for column in range(3):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        card.body.addWidget(self.table)
        self.count = label("", "small")
        card.body.addWidget(self.count)
        self.body.addWidget(card, 1)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.load()

    def load(self) -> None:
        self._tasks.run(lambda: self._ctx.db.recent_actions(LIMIT), self._show,
                        lambda _: self.count.setText("The log could not be read."))

    def _show(self, entries: list[ActionLogEntry]) -> None:
        self.table.setRowCount(len(entries))
        for row, entry in enumerate(entries):
            when = datetime.fromtimestamp(entry.updated_at / 1000)
            for column, text in enumerate(
                    (f"{when:%d %b %Y, %H:%M:%S}", entry.action, entry.status, entry.detail)):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                if column == 2:
                    item.setForeground(color(STATUS_COLOR.get(text, "text")))
                self.table.setItem(row, column, item)
        self._filter()

    def _filter(self) -> None:
        words = self.search.text().casefold().split()
        shown = 0
        for row in range(self.table.rowCount()):
            line = " ".join(self.table.item(row, c).text() for c in range(4)).casefold()
            match = all(word in line for word in words)
            self.table.setRowHidden(row, not match)
            shown += match
        self.count.setText(f"{shown} shown" if shown else "Nothing to show")
