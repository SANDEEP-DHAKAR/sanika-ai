"""Shows an AI reply with Markdown formatting.

AI text is untrusted: HTML is not interpreted, images are never loaded, and only
web links can be opened, and only by a click.
"""

import math

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import (
    QDesktopServices, QFont, QImage, QTextBlock, QTextBlockFormat, QTextCharFormat, QTextCursor, QTextDocument,
    QTextFormat, QTextOption,
)
from PySide6.QtWidgets import QFrame, QTextBrowser

from app.ui.theme import color

FEATURES = (QTextDocument.MarkdownFeature.MarkdownDialectGitHub
            | QTextDocument.MarkdownFeature.MarkdownNoHTML)
FENCE = QTextFormat.Property.BlockCodeFence


class MarkdownView(QTextBrowser):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("markdown")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setOpenLinks(False)
        self.anchorClicked.connect(self._open_link)
        self.highlighted.connect(lambda url: self.setToolTip(url.toString()))
        off = Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        self.setHorizontalScrollBarPolicy(off)
        self.setVerticalScrollBarPolicy(off)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.document().setDocumentMargin(0)
        self._blank = QImage(1, 1, QImage.Format.Format_ARGB32)
        self._blank.fill(Qt.GlobalColor.transparent)

    def loadResource(self, _kind: int, _url: QUrl) -> QImage:
        # A real (empty) image is returned because Qt opens the file itself if it gets nothing.
        return self._blank

    def show_markdown(self, text: str) -> None:
        self.document().setMarkdown(text, FEATURES)
        self._polish()

    def _polish(self) -> None:
        """Spacing, code colours and table headers, which Qt leaves unfinished."""
        block = self.document().begin()
        while block.isValid():
            cursor = QTextCursor(block)
            layout: QTextBlockFormat = block.blockFormat()
            table = cursor.currentTable()
            if layout.hasProperty(FENCE):
                layout.setNonBreakableLines(False)  # wrap long lines instead of cutting them
                layout.setBackground(color("line", 26))
                layout.setTopMargin(0 if block.previous().blockFormat().hasProperty(FENCE) else 8)
                layout.setBottomMargin(0 if block.next().blockFormat().hasProperty(FENCE) else 8)
            elif table is not None:
                layout.setTopMargin(0)
                layout.setBottomMargin(0)
                if table.cellAt(cursor).row() == 0:
                    bold = QTextCharFormat()
                    bold.setFontWeight(QFont.Weight.Bold)
                    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock,
                                        QTextCursor.MoveMode.KeepAnchor)
                    cursor.mergeCharFormat(bold)
            elif block.textList() is not None:
                layout.setTopMargin(2)
                layout.setBottomMargin(2)
            cursor.setBlockFormat(layout)
            self._use_code_font(block)
            block = block.next()

    def _use_code_font(self, block: QTextBlock) -> None:
        mono = QTextCharFormat()
        mono.setFontFamilies(["Consolas"])
        pieces = [i.fragment() for i in block.begin()]
        for piece in [p for p in pieces if p.charFormat().fontFixedPitch()]:
            cursor = QTextCursor(self.document())
            cursor.setPosition(piece.position())
            cursor.setPosition(piece.position() + piece.length(), QTextCursor.MoveMode.KeepAnchor)
            cursor.mergeCharFormat(mono)

    def fit(self, max_width: int) -> None:
        document = self.document()
        document.setTextWidth(max_width)
        width = max(40, min(max_width, math.ceil(document.idealWidth()) + 2))
        document.setTextWidth(width)
        self.setFixedSize(width, math.ceil(document.size().height()) + 2)

    def wheelEvent(self, event) -> None:
        event.ignore()  # the conversation scrolls, not the bubble

    @staticmethod
    def _open_link(url: QUrl) -> None:
        if url.scheme() in ("http", "https"):
            QDesktopServices.openUrl(url)
