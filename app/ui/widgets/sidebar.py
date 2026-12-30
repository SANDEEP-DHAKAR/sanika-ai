"""Navigation. Shrinks to icons when the window is narrow."""

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QPushButton, QVBoxLayout

from app import __version__
from app.core import identity
from app.ui.icons import icon
from app.ui.widgets.basic import label, restyle
from app.ui.widgets.logo import Logo

WIDE, NARROW = 224, 72


class Sidebar(QFrame):
    selected = Signal(int)

    def __init__(self, pages: list[tuple[str, str]], settings_from: int = 0) -> None:
        """Pages from number 'settings_from' on are set apart from the ones before."""
        super().__init__()
        self.setObjectName("sidebar")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 22, 14, 18)
        layout.setSpacing(4)
        brand = QHBoxLayout()
        brand.setContentsMargins(5, 0, 0, 20)
        brand.setSpacing(11)
        brand.addWidget(Logo())
        self._brand = label(identity.NAME, "brand")
        font = self._brand.font()
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.6)
        self._brand.setFont(font)
        brand.addWidget(self._brand, 1)
        layout.addLayout(brand)

        self._group = QButtonGroup(self)
        self.buttons: list[QPushButton] = []
        for index, (icon_name, title) in enumerate(pages):
            if index and index == settings_from:
                line = QFrame()
                line.setObjectName("line")
                line.setFixedHeight(1)
                layout.addSpacing(10)
                layout.addWidget(line)
                layout.addSpacing(10)
            button = QPushButton(f"   {title}")
            button.setObjectName("nav")
            button.setCheckable(True)
            button.setIcon(icon(icon_name))
            button.setIconSize(QSize(18, 18))
            button.setAccessibleName(title)
            button.setToolTip(f"{title} (Ctrl+{index + 1})")
            self._group.addButton(button, index)
            self.buttons.append(button)
            layout.addWidget(button)
        self._group.idClicked.connect(self.selected)
        layout.addStretch(1)
        self.mic_on = label("", "mic_on")
        self.mic_on.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.mic_on.hide()
        layout.addWidget(self.mic_on)
        layout.addSpacing(8)
        self._footer = label(f"{identity.MOTTO}\nVersion {__version__}", "small", wrap=True)
        self._footer.setContentsMargins(6, 0, 4, 0)
        layout.addWidget(self._footer)
        self._titles = [title for _, title in pages]
        self.compact: bool | None = None
        self.set_compact(False)

    def set_current(self, index: int) -> None:
        self.buttons[index].setChecked(True)

    def set_compact(self, compact: bool) -> None:
        if compact == self.compact:
            return
        self.compact = compact
        self.setFixedWidth(NARROW if compact else WIDE)
        self._brand.setVisible(not compact)
        self._footer.setVisible(not compact)
        self.mic_on.setText("●" if compact else "●  Microphone on")
        for button, title in zip(self.buttons, self._titles):
            button.setText("" if compact else f"   {title}")
            restyle(button, "compact", compact)
