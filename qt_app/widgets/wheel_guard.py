"""全局滚轮防护：鼠标经过 QComboBox 时滚动页面，不误改当前选中项。

Qt 的 QComboBox 默认 focusPolicy 包含 WheelFocus；在 QScrollArea 里滚动列表时，
只要鼠标落在下拉框上，滚轮就会修改当前值而不是滚动页面。此处安装应用级事件过滤器：
- 下拉列表未展开时拦截 QComboBox 的 Wheel 事件，将滚动转发给最近的 QAbstractScrollArea
  （或直接忽略，不改变 currentIndex）；
- 下拉列表已展开时保持默认行为（滚轮在弹出列表里可移动高亮）。
"""
from __future__ import annotations

from PyQt5.QtCore import QEvent, QObject
from PyQt5.QtWidgets import QAbstractScrollArea, QApplication, QComboBox


class ComboWheelGuard(QObject):
    """应用级滚轮守卫；每个 QApplication 只安装一次。"""

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt API
        if event.type() != QEvent.Wheel:
            return False
        combo = obj if isinstance(obj, QComboBox) else getattr(obj, "_combo_guard_target", None)
        if combo is None:
            # 某些事件会被 QComboBox 的子控件接收（editText/lineEdit/arrow），
            # 屏幕上悬停的组合框仍是父级对象，向上找一层即可。
            parent = getattr(obj, "parentWidget", lambda: None)()
            if isinstance(parent, QComboBox):
                combo = parent
        if combo is None:
            return False
        try:
            view = combo.view()
            if view is not None and view.isVisible():
                return False
        except Exception:
            pass
        area = combo.parentWidget()
        while area is not None and not isinstance(area, QAbstractScrollArea):
            area = area.parentWidget()
        if area is not None and area.viewport() is not None:
            try:
                QApplication.sendEvent(area.viewport(), event)
            except Exception:
                pass
        # 消耗原始事件：无论是否找到滚动区域，都不让组合框改选中项。
        try:
            event.accept()
        except Exception:
            pass
        return True


def install_wheel_guard(app: QApplication | None = None) -> ComboWheelGuard | None:
    """确保 QApplication 上已安装 ComboWheelGuard；幂等。"""
    app = app or QApplication.instance()
    if app is None:
        return None
    guard = getattr(app, "_combo_wheel_guard", None)
    if guard is None:
        guard = ComboWheelGuard(app)
        app.installEventFilter(guard)
        try:
            app._combo_wheel_guard = guard
        except Exception:
            pass
    return guard
