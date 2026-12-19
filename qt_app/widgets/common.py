"""通用小部件与绘制辅助：Toast、FlowLayout、格式化等。"""
from __future__ import annotations

from typing import Iterable

from PyQt5.QtCore import QPoint, QRect, QSize, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QPainter, QPixmap
from PyQt5.QtWidgets import (
    QApplication, QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QLayout,
    QPushButton, QSizePolicy, QWidget,
)

from ..theme import C, elide


def fmt_count(n) -> str:
    try:
        n = int(n or 0)
    except Exception:
        return "0"
    if n >= 10000:
        return f"{n / 10000:.1f}万"
    if n >= 1000:
        return f"{n / 1000:.1f}k"
    return str(n)


def fmt_duration(sec) -> str:
    try:
        sec = max(0, int(sec or 0))
    except Exception:
        return "0s"
    if sec >= 3600:
        return f"{sec // 3600}h{(sec % 3600) // 60:02d}m"
    if sec >= 60:
        return f"{sec // 60}m{sec % 60:02d}s"
    return f"{sec}s"


def make_button(text: str, role: str = "", object_name: str = "", tip: str = "") -> QPushButton:
    b = QPushButton(text)
    if role:
        b.setProperty("role", role)
    if object_name:
        b.setObjectName(object_name)
    if tip:
        b.setToolTip(tip)
    b.setCursor(Qt.PointingHandCursor)
    return b


def hline() -> QFrame:
    f = QFrame()
    f.setProperty("role", "sep")
    f.setFixedHeight(1)
    return f


class FlowLayout(QLayout):
    """自动换行的标签/按钮流式布局。"""

    def __init__(self, parent=None, margin: int = 0, hspacing: int = 8, vspacing: int = 8):
        super().__init__(parent)
        self._items = []
        self._h = hspacing
        self._v = vspacing
        self.setContentsMargins(margin, margin, margin, margin)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientations(Qt.Orientation(0))

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _do_layout(self, rect, test_only):
        m = self.contentsMargins()
        x = rect.x() + m.left()
        y = rect.y() + m.top()
        right = rect.right() - m.right()
        line_height = 0
        for item in self._items:
            w = item.sizeHint()
            next_x = x + w.width() + self._h
            if next_x - self._h > right and line_height > 0:
                x = rect.x() + m.left()
                y += line_height + self._v
                next_x = x + w.width() + self._h
                line_height = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), w))
            x = next_x
            line_height = max(line_height, w.height())
        return y + line_height - rect.y() + m.bottom()


class Toast(QWidget):
    """主窗口底部的轻量提示条。"""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self._label = QLabel(self)
        self._label.setTextFormat(Qt.PlainText)
        self._label.setAlignment(Qt.AlignCenter)
        self._label.setWordWrap(True)
        self._label.setMaximumWidth(680)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)
        self._kind = "info"
        self.hide()

    def show_message(self, text: str, kind: str = "info", msec: int = 2800) -> None:
        self._kind = kind or "info"
        self._label.setText(str(text))
        self._style()
        self.adjustSize()
        self._reposition()
        self.show()
        self.raise_()
        self._timer.start(msec)

    def _reposition(self) -> None:
        p = self.parentWidget()
        if not p:
            return
        self.adjustSize()
        w = min(self.width(), max(200, p.width() - 48))
        x = (p.width() - w) // 2
        y = p.height() - self.height() - 26
        self.setGeometry(x, max(12, y), w, self.height())

    def _style(self) -> None:
        colors = {
            "info": (C["surface2"], C["text"], "#39404a"),
            "success": ("#1d332b", "#a8efc9", "#2e5444"),
            "error": ("#3a2225", "#ffc0c0", "#5a3237"),
            "warn": ("#3a2f1c", "#ffd996", "#5b4a28"),
        }
        bg, fg, bd = colors.get(self._kind, colors["info"])
        self.setStyleSheet(
            f"background: transparent;"
        )
        self._label.setStyleSheet(
            f"background: {bg}; color: {fg}; border: 1px solid {bd}; border-radius: 9px;"
            f"padding: 9px 18px; font-size: 13px;"
        )
        self._label.adjustSize()
        self.resize(self._label.size())

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._label.resize(self.size())
        self._reposition()


def toast(parent_window, text: str, kind: str = "info", msec: int = 2800) -> None:
    """对任意窗口/页面调用提示；优先使用 MainWindow.toast。"""
    if parent_window is None:
        return
    if hasattr(parent_window, "toast") and callable(parent_window.toast):
        parent_window.toast(text, kind, msec)
        return
    w = parent_window.window() if hasattr(parent_window, "window") else parent_window
    t = getattr(w, "_toast_widget", None)
    if t is None:
        t = Toast(w)
        setattr(w, "_toast_widget", t)
    t.show_message(text, kind, msec)


def make_chip(text: str, color: str | None = None, bg: str | None = None, object_name: str = "") -> QLabel:
    lab = QLabel(str(text))
    lab.setObjectName(object_name or "chip")
    fg = color or C["text2"]
    back = bg or C["surface2"]
    lab.setStyleSheet(
        f"background:{back}; color:{fg}; border-radius:6px; padding:2px 7px; font-size:11px;"
    )
    lab.setAlignment(Qt.AlignCenter)
    lab.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
    return lab


def clear_layout(layout) -> None:
    if layout is None:
        return
    while layout.count():
        item = layout.takeAt(0)
        w = item.widget()
        if w is not None:
            # 先隐藏再脱离父级：控件加入可见 layout 后的首个 QEvent.Show 可能延迟投递，
            # 若在 Show 到达前就 setParent(None)，Qt 会把待删除控件当作顶层窗口映射出来
            # （原生标题栏显示应用名）造成小窗闪烁。hide() 会取消这一待显示状态。
            try:
                w.hide()
            except RuntimeError:
                # 底层 C++ 对象已被 Qt 销毁，按原逻辑跳过即可。
                continue
            w.setParent(None)
            w.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())


__all__ = [
    "fmt_count", "fmt_duration", "make_button", "hline", "FlowLayout", "Toast",
    "toast", "make_chip", "clear_layout", "elide", "C",
]
