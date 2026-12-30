"""Asks before Sanika does something. Shows exactly what will happen."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QSyntaxHighlighter, QTextCharFormat
from PySide6.QtWidgets import QDialog, QHBoxLayout, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from app.tools.base import Answer, Question
from app.ui.theme import color
from app.ui.widgets.basic import label


class _DiffColors(QSyntaxHighlighter):
    def highlightBlock(self, text: str) -> None:
        name = {"+": "ok", "-": "fail", "@": "purple"}.get(text[:1])
        if name:
            style = QTextCharFormat()
            style.setForeground(QColor(color(name)))
            self.setFormat(0, len(text), style)


class PermissionDialog(QDialog):
    def __init__(self, question: Question, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.answer = Answer.NO  # also when it is closed with Esc or X
        self.setWindowTitle("Sanika asks for permission")
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)
        layout.addWidget(label(question.title, "h2", wrap=True))
        self.detail = QPlainTextEdit(question.detail)
        self.detail.setObjectName("detail")
        self.detail.setReadOnly(True)
        self.detail.setAccessibleName("What will happen")
        self.detail.setTabChangesFocus(True)
        lines = question.detail.count("\n") + 1
        if "\n@@ " in question.detail:
            _DiffColors(self.detail.document())
        if lines > 6:
            self.detail.setProperty("code", True)
            self.detail.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
            self.setMinimumWidth(720)
        self.detail.setFixedHeight(min(420, max(70, lines * 21 + 26)))
        layout.addWidget(self.detail)
        if question.warning:
            warning = label(question.warning, "small", wrap=True)
            warning.setProperty("tone", "warn")
            layout.addWidget(warning)
        row = QHBoxLayout()
        self.no = QPushButton("Don't allow")
        self.yes = QPushButton(question.button)
        self.yes.setObjectName("primary")
        self.no.clicked.connect(self.reject)
        self.yes.clicked.connect(lambda: self._choose(Answer.ONCE))
        row.addWidget(self.no)
        row.addStretch(1)
        self.always = None
        if question.always:
            self.always = QPushButton(question.always)
            self.always.clicked.connect(lambda: self._choose(Answer.ALWAYS))
            row.addWidget(self.always)
        row.addWidget(self.yes)
        layout.addLayout(row)
        # Enter on a dialog that just popped up must not allow anything by accident.
        for button in (self.yes, self.always):
            if button:
                button.setAutoDefault(False)
        self.no.setDefault(True)
        self.no.setFocus()
        self.setWindowModality(Qt.WindowModality.WindowModal)

    def _choose(self, answer: Answer) -> None:
        self.answer = answer
        self.accept()
