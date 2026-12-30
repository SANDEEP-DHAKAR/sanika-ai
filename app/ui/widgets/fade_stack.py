"""Page switcher with a short cross-fade.

It fades a picture of the old page, which is cheaper and safer than putting an
opacity effect on pages that contain animations.
"""

from PySide6.QtCore import QEasingCurve, Qt, QVariantAnimation
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import QStackedWidget, QWidget

from app.ui.theme import animations_enabled


class _Overlay(QWidget):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.picture = QPixmap()
        self.opacity = 0.0
        self.hide()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setOpacity(self.opacity)
        p.drawPixmap(0, 0, self.picture)


class FadeStack(QStackedWidget):
    def __init__(self) -> None:
        super().__init__()
        self._overlay = _Overlay(self)
        self._animation = QVariantAnimation(self, startValue=1.0, endValue=0.0, duration=170)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._animation.valueChanged.connect(self._step)
        self._animation.finished.connect(self._overlay.hide)

    def show_page(self, index: int) -> None:
        old = self.currentWidget()
        if index == self.currentIndex():
            return
        if old is None or not self.isVisible() or not animations_enabled():
            self.setCurrentIndex(index)
            return
        picture = QPixmap(old.size() * old.devicePixelRatioF())
        picture.setDevicePixelRatio(old.devicePixelRatioF())
        picture.fill(Qt.GlobalColor.transparent)
        old.render(picture, renderFlags=QWidget.RenderFlag.DrawChildren)
        self._animation.stop()
        self._overlay.picture = picture
        self._overlay.setGeometry(self.rect())
        self.setCurrentIndex(index)
        self._overlay.show()
        self._overlay.raise_()
        self._animation.start()

    def _step(self, value: float) -> None:
        self._overlay.opacity = value
        self._overlay.update()
