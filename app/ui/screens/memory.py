"""What Sanika remembers: view, add, edit and delete."""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QHBoxLayout, QLineEdit, QMessageBox, QPushButton, QVBoxLayout,
)

from app.core.errors import SanikaError
from app.memory.store import CATEGORIES, MAX_TEXT, Memory
from app.services.preferences import MemoryPreferences
from app.ui.widgets.basic import Card, Page, label, restyle


class EditMemory(QDialog):
    def __init__(self, memory: Memory, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edit memory")
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        self.category = category_box(memory.category)
        self.text = QLineEdit(memory.text)
        self.text.setMaxLength(MAX_TEXT)
        self.text.setAccessibleName("Memory")
        layout.addWidget(self.category)
        layout.addWidget(self.text)
        row = QHBoxLayout()
        cancel, save = QPushButton("Cancel"), QPushButton("Save")
        save.setObjectName("primary")
        save.setDefault(True)
        cancel.clicked.connect(self.reject)
        save.clicked.connect(self.accept)
        row.addStretch(1)
        row.addWidget(cancel)
        row.addWidget(save)
        layout.addLayout(row)


def category_box(current: str = "fact") -> QComboBox:
    box = QComboBox()
    for value, title in CATEGORIES.items():
        box.addItem(title, value)
    box.setCurrentIndex(box.findData(current))
    box.setAccessibleName("Kind")
    return box


class MemoryScreen(Page):
    changed = Signal()

    def __init__(self, ctx, tasks) -> None:
        super().__init__("Memory", "Everything Sanika remembers, under your control.")
        self._ctx, self._tasks = ctx, tasks
        prefs = MemoryPreferences.load(ctx.db)

        rules = Card("How memory works",
                     "Say \"yaad rakhna\" in a chat, or add something below. Memories that fit your question "
                     "are sent to the AI service with it. Passwords, codes, card and ID numbers are refused.")
        self.enabled = QCheckBox("Let Sanika remember things and use them")
        self.enabled.setChecked(prefs.enabled)
        self.ask = QCheckBox("Ask me before saving (sensitive things are always asked)")
        self.ask.setChecked(prefs.ask_first)
        for box in (self.enabled, self.ask):
            box.toggled.connect(self._save_rules)
            rules.body.addWidget(box)
        self.body.addWidget(rules)

        add = Card("Add a memory")
        row = QHBoxLayout()
        self.category = category_box()
        self.text = QLineEdit()
        self.text.setMaxLength(MAX_TEXT)
        self.text.setPlaceholderText("For example: I like short answers in Hinglish")
        self.text.setAccessibleName("New memory")
        self.add = QPushButton("Add")
        self.add.setObjectName("primary")
        self.add.clicked.connect(self._add)
        self.text.returnPressed.connect(self._add)
        row.addWidget(self.category)
        row.addWidget(self.text, 1)
        row.addWidget(self.add)
        add.body.addLayout(row)
        self.result = label("", "small", wrap=True)
        self.result.hide()
        add.body.addWidget(self.result)
        self.body.addWidget(add)

        self.list = Card("Saved")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Filter")
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("Filter memories")
        self.search.textChanged.connect(self._draw)
        self.list.body.addWidget(self.search)
        self.rows = QVBoxLayout()
        self.rows.setSpacing(6)
        self.list.body.addLayout(self.rows)
        self.body.addWidget(self.list)
        self.body.addStretch(1)
        self.items: list[Memory] = []

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.load()

    def load(self) -> None:
        self._tasks.run(self._ctx.memory.all, self._show)

    def _show(self, items: list[Memory]) -> None:
        self.items = items
        self._draw()

    def _draw(self) -> None:
        while self.rows.count():
            widget = self.rows.takeAt(0).widget()
            if widget:
                widget.hide()
                widget.deleteLater()
        words = self.search.text().casefold().split()
        shown = [m for m in self.items
                 if all(w in f"{CATEGORIES.get(m.category, '')} {m.text}".casefold() for w in words)]
        self.search.setVisible(len(self.items) > 5)
        for memory in shown:
            self.rows.addWidget(self._row(memory))
        if not shown:
            self.rows.addWidget(label("Nothing matches." if self.items else "Nothing is remembered yet.",
                                      "muted"))

    def _row(self, memory: Memory) -> Card:
        card = Card()
        card.body.setContentsMargins(14, 9, 10, 10)
        row = QHBoxLayout()
        text = QVBoxLayout()
        text.addWidget(label(memory.text, wrap=True))
        text.addWidget(label(f"{CATEGORIES.get(memory.category, memory.category)}, {memory.at:%d %b %Y}", "small"))
        row.addLayout(text, 1)
        edit, delete = QPushButton("Edit"), QPushButton("Delete")
        edit.clicked.connect(lambda: self._edit(memory))
        delete.clicked.connect(lambda: self._delete(memory))
        row.addWidget(edit)
        row.addWidget(delete)
        card.body.addLayout(row)
        return card

    def _save_rules(self) -> None:
        prefs = MemoryPreferences(enabled=self.enabled.isChecked(), ask_first=self.ask.isChecked())
        self._tasks.run(lambda: prefs.save(self._ctx.db), lambda _: None, self._failed)

    def _change(self, work, message: str) -> None:
        def run() -> list[Memory]:
            work()
            return self._ctx.memory.all()

        def done(items: list[Memory]) -> None:
            self._tell(message, "ok")
            self._show(items)
        self._tasks.run(run, done, self._failed)

    def _add(self) -> None:
        text, category = self.text.text(), self.category.currentData()
        if text.strip():
            self._change(lambda: self._ctx.memory.add(category, text), "Saved")
            self.text.clear()

    def _edit(self, memory: Memory) -> None:
        dialog = EditMemory(memory, self)
        if dialog.exec():
            category, text = dialog.category.currentData(), dialog.text.text()
            self._change(lambda: self._ctx.memory.update(memory.id, category, text), "Changed")

    def _delete(self, memory: Memory) -> None:
        if QMessageBox.question(self, "Delete memory", f"Delete this memory?\n\n{memory.text}"
                                ) == QMessageBox.StandardButton.Yes:
            self._change(lambda: self._ctx.memory.delete(memory.id), "Deleted")

    def _failed(self, error: Exception) -> None:
        self._tell(str(error) if isinstance(error, SanikaError)
                   else "It could not be saved. See logs/sanika.log.", "fail")

    def _tell(self, text: str, tone: str) -> None:
        self.result.setText(text)
        self.result.show()
        restyle(self.result, "tone", tone)
