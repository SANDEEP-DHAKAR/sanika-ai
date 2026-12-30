"""A card that stores one password or API key."""

from collections.abc import Callable

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QPushButton

from app.core.errors import SanikaError
from app.ui.widgets.basic import Card, label, restyle


class SecretCard(Card):
    """Stores one secret. The saved value is never shown again."""

    changed = Signal()

    def __init__(self, ctx, tasks, name: str, title: str, subtitle: str, field_name: str,
                 after_change: Callable[[], object] = lambda: None,
                 get_url: str = "") -> None:
        super().__init__(title, subtitle)
        self._ctx, self._tasks, self._name, self._after = ctx, tasks, name, after_change
        self.input = QLineEdit()
        self.input.setEchoMode(QLineEdit.EchoMode.Password)
        self.input.setPlaceholderText("Paste it here")
        self.field(field_name, self.input)
        row = QHBoxLayout()
        self.result = label("Checking", "small", wrap=True)
        self.remove = QPushButton("Remove")
        self.save = QPushButton("Save")
        self.save.setObjectName("primary")
        row.addWidget(self.result, 1)
        if get_url:
            self.get = QPushButton("Get a key")
            self.get.setToolTip(get_url)
            self.get.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(get_url)))
            row.addWidget(self.get)
        row.addWidget(self.remove)
        row.addWidget(self.save)
        self.body.addLayout(row)
        self.input.textChanged.connect(lambda text: self.save.setEnabled(bool(text.strip())))
        self.input.returnPressed.connect(self.save.click)
        self.save.clicked.connect(self._save)
        self.remove.clicked.connect(self._remove)
        self.save.setEnabled(False)
        self.remove.setEnabled(False)
        self._load()

    def _load(self) -> None:
        self._tasks.run(lambda: self._ctx.secrets.get(self._name) is not None,
                        self._show, self._failed)

    def _show(self, stored: bool) -> None:
        self.result.setText("Saved in Windows Credential Manager" if stored else "Not set")
        restyle(self.result, "tone", "ok" if stored else "info")
        self.remove.setEnabled(stored)

    def _run(self, work: Callable[[], object]) -> None:
        self.save.setEnabled(False)
        self.remove.setEnabled(False)

        def change_and_apply() -> bool:
            work()
            self._after()
            return self._ctx.secrets.get(self._name) is not None

        self._tasks.run(change_and_apply, self._done, self._failed)

    def _save(self) -> None:
        value = self.input.text()
        if not value.strip():
            return
        self.input.clear()
        self._run(lambda: self._ctx.secrets.set(self._name, value))

    def _remove(self) -> None:
        self._run(lambda: self._ctx.secrets.delete(self._name))

    def _done(self, stored: bool) -> None:
        self._show(stored)
        self.changed.emit()

    def _failed(self, error: Exception) -> None:
        self.result.setText(str(error) if isinstance(error, SanikaError) else "It could not be saved.")
        restyle(self.result, "tone", "fail")
        self.remove.setEnabled(True)
