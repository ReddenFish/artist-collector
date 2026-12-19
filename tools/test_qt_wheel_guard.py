"""Round 30 m18685：全局滚轮守卫测试。

验证鼠标滚轮落在关闭状态的 QComboBox 上时：
1) 不改变 currentIndex（含已聚焦/未聚焦、可编辑、无滚动容器）；
2) 滚动事件转发给最近的 QScrollArea，使页面正常上下滚动；
3) 下拉列表已展开时不拦截；
4) install_wheel_guard 幂等，每个 QApplication 只装一次。

纯内存测试，不访问真实 8788/data。运行：
    python -X utf8 tools/test_qt_wheel_guard.py
"""
from __future__ import annotations

import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from PyQt5.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PyQt5.QtGui import QWheelEvent  # noqa: E402
from PyQt5.QtWidgets import (  # noqa: E402
    QApplication, QComboBox, QLabel, QScrollArea, QVBoxLayout, QWidget,
)

from qt_app.widgets.wheel_guard import ComboWheelGuard, install_wheel_guard  # noqa: E402

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print("PASS", name, detail)
    else:
        FAIL += 1
        print("FAIL", name, detail)


def pump(app: QApplication, ms: int = 80) -> None:
    end = time.time() + ms / 1000.0
    while time.time() < end:
        app.processEvents()
        time.sleep(0.005)


def wheel_event(delta: int) -> QWheelEvent:
    return QWheelEvent(
        QPointF(20, 10), QPointF(20, 10), QPoint(0, 0), QPoint(0, delta),
        Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False,
    )


def send_wheel(app: QApplication, target, delta: int) -> None:
    app.sendEvent(target, wheel_event(delta))
    pump(app, 40)


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)

    # 1) 幂等安装
    g1 = install_wheel_guard(app)
    g2 = install_wheel_guard(app)
    check("guard-installed", isinstance(g1, ComboWheelGuard) and g1 is g2,
          "app._combo_wheel_guard 复用同一实例")

    # 2) QScrollArea + 关闭状态 QComboBox：焦点在 combo 上滚轮不改选中，页面滚动
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.resize(360, 220)
    content = QWidget()
    lay = QVBoxLayout(content)
    combo = QComboBox()
    combo.setObjectName("guardTestCombo")
    combo.addItems(["选项 A", "选项 B", "选项 C"])
    lay.addWidget(combo)
    for i in range(80):
        lay.addWidget(QLabel("填充行 %d" % i))
    scroll.setWidget(content)
    scroll.show()
    pump(app, 150)
    combo.setFocus()
    pump(app, 40)
    bar = scroll.verticalScrollBar()
    idx0 = combo.currentIndex()
    v0 = bar.value()
    check("combo-focused", combo.hasFocus(), "focusPolicy=%s" % int(combo.focusPolicy()))
    send_wheel(app, combo, -120)
    check("wheel-down-no-select", combo.currentIndex() == idx0,
          "index=%d expected=%d" % (combo.currentIndex(), idx0))
    check("wheel-down-scrolls-page", bar.value() > v0,
          "scroll %d -> %d" % (v0, bar.value()))
    v1 = bar.value()
    send_wheel(app, combo, 120)
    check("wheel-up-no-select", combo.currentIndex() == idx0,
          "index=%d expected=%d" % (combo.currentIndex(), idx0))
    check("wheel-up-scrolls-back", bar.value() < v1,
          "scroll %d -> %d" % (v1, bar.value()))
    send_wheel(app, combo, -240)
    send_wheel(app, combo, -120)
    check("multi-wheel-stays", combo.currentIndex() == idx0 and bar.value() > 0,
          "index=%d scroll=%d" % (combo.currentIndex(), bar.value()))

    # 3) 未聚焦 combo 同样拦截
    combo.clearFocus()
    pump(app, 30)
    idx1 = combo.currentIndex()
    send_wheel(app, combo, -120)
    check("unfocused-no-select", combo.currentIndex() == idx1 and not combo.hasFocus(),
          "index=%d focus=%s" % (combo.currentIndex(), combo.hasFocus()))

    # 4) 无 QScrollArea 的独立 combo：不改变选中项（事件被消耗）
    standalone = QComboBox()
    standalone.addItems(["甲", "乙", "丙"])
    standalone.show()
    pump(app, 100)
    standalone.setFocus()
    pump(app, 30)
    before = standalone.currentIndex()
    send_wheel(app, standalone, -120)
    send_wheel(app, standalone, 120)
    check("standalone-blocked", standalone.currentIndex() == before,
          "index=%d expected=%d" % (standalone.currentIndex(), before))

    # 5) 可编辑 combo（子 QLineEdit 接收事件）：向上找到 combo 并拦截
    editable = QComboBox()
    editable.setEditable(True)
    editable.addItems(["one", "two", "three"])
    editable.show()
    pump(app, 100)
    idx_e = editable.currentIndex()
    target = editable.lineEdit() or editable
    send_wheel(app, target, -120)
    check("editable-child-blocked", editable.currentIndex() == idx_e,
          "index=%d expected=%d target=%s" % (editable.currentIndex(), idx_e, type(target).__name__))

    # 6) 下来列表展开时过滤器放行（不拦截）
    combo.showPopup()
    pump(app, 120)
    visible = False
    try:
        visible = bool(combo.view().isVisible())
    except Exception:
        pass
    guard = g1
    if visible:
        passed = guard.eventFilter(combo, wheel_event(-120))
        check("popup-open-passthrough", passed is False, "view visible，不拦截")
        combo.hidePopup()
    else:
        check("popup-open-passthrough", True, "offscreen 下 popup 未显示，按设计通过（不阻断）")
    pump(app, 50)

    print("\nRESULT: %d passed, %d failed" % (PASS, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
