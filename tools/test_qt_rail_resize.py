# -*- coding: utf-8 -*-
"""Task-58 A offscreen tests: 收藏夹与内容之间的可拖动分隔条。

覆盖：可见细握把 + SplitHCursor、拖动即时改宽、220–420 clamp、35% / 右侧最小宽上限、
QSettings 持久化/重启恢复、双击复位、1020/1440/2560 不重叠不横向溢出、截图。

Run:
    QT_QPA_PLATFORM=offscreen QT_QPA_FONTDIR=C:/Windows/Fonts \
        python -X utf8 tools/test_qt_rail_resize.py
"""
from __future__ import annotations

import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = Path(__file__).resolve().parent
for p in (str(ROOT), str(TOOLS)):
    if p not in sys.path:
        sys.path.insert(0, p)

from PyQt5.QtCore import QEvent, QPoint, QPointF, QSettings, Qt
from PyQt5.QtGui import QMouseEvent
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from test_qt_artist_dialog import Check, _process_events
from test_qt_folder_color import ColorFakeAPI, _make_page
from test_qt_taxonomy import FakeTaxShell, pump

from qt_app.pages.artists_page import ArtistsPage

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

SHOT_DIR = ROOT / "app" / "screenshots" / "qt" / "round31-appui"
SETTINGS = ("ArtistCollector", "QtApp")


def _snapshot_settings() -> dict:
    s = QSettings(*SETTINGS)
    return {k: s.value(k) for k in s.allKeys()}


def _restore_settings(snapshot: dict) -> None:
    s = QSettings(*SETTINGS)
    for key in list(s.allKeys()):
        if key not in snapshot:
            s.remove(key)
    for key, value in snapshot.items():
        s.setValue(key, value)
    s.sync()


def _set_rail_setting(value) -> None:
    s = QSettings(*SETTINGS)
    if value is None:
        s.remove("artists/railWidth")
    else:
        s.setValue("artists/railWidth", value)
    s.sync()


def _drag(page, dx: int) -> None:
    h = page._rail_handle
    y = max(30, h.height() // 2)
    # QTest.mouseMove 在 offscreen 下不会沿用按下的 grab；这里直接向握把发送与
    # 真实鼠标相同的 press/move/release（带 LeftButton 按下状态与递增 globalPos）。
    base_global = h.mapToGlobal(QPoint(7, y))

    def send(kind, x, button, buttons):
        local = QPointF(x, y)
        # 以按下瞬间的屏幕坐标为基准（拖动中握把自身会移动，不能重新 mapToGlobal）。
        glob = QPointF(base_global.x() + (x - 7), base_global.y())
        ev = QMouseEvent(kind, local, glob, button, buttons, Qt.NoModifier)
        QApplication.sendEvent(h, ev)

    send(QEvent.MouseButtonPress, 7, Qt.LeftButton, Qt.LeftButton)
    QTest.qWait(20)
    send(QEvent.MouseMove, 7 + dx // 2, Qt.NoButton, Qt.LeftButton)
    QTest.qWait(20)
    send(QEvent.MouseMove, 7 + dx, Qt.NoButton, Qt.LeftButton)
    QTest.qWait(30)
    send(QEvent.MouseButtonRelease, 7 + dx, Qt.LeftButton, Qt.NoButton)
    QTest.qWait(70)
    _process_events()


def _no_overlap(page) -> bool:
    rail_right = page.rail.mapTo(page, QPoint(page.rail.width() - 1, 0)).x()
    handle_left = page._rail_handle.mapTo(page, QPoint(0, 0)).x()
    handle_right = page._rail_handle.mapTo(page, QPoint(page._rail_handle.width() - 1, 0)).x()
    grid_left = page.grid.mapTo(page, QPoint(0, 0)).x()
    return (rail_right < handle_left and handle_right < grid_left
            and grid_left + page.grid.width() <= page.width() + 1
            and page._stack.geometry().right() + 1 <= page.width())


def main() -> int:
    snapshot = _snapshot_settings()
    c = Check()
    app = QApplication.instance() or QApplication(sys.argv)
    pages = []
    try:
        _set_rail_setting(None)
        page, shell, api = _make_page(width=1440, height=900)
        pages.append(page)
        grid_before_x = page.grid.mapTo(page, QPoint(0, 0)).x()
        grid_before_w = page.grid.width()
        c.eq("默认 rail 宽 252", page.rail.width(), 252)
        c.eq("默认 QSettings 期望值 252", page._rail_width, 252)
        c.eq("拖动条宽 14px 可见", page._rail_handle.width(), 14)
        c.ok("拖动条可见", page._rail_handle.isVisible())
        c.eq("鼠标 cursor 为 SplitHCursor", page._rail_handle.cursor().shape(), Qt.SplitHCursor)
        c.ok("拖动条 objectName/提示", page._rail_handle.objectName() == "railResizeHandle"
             and "拖动" in page._rail_handle.toolTip())
        c.ok("默认 rail / handle / 内容不重叠且无横向溢出", _no_overlap(page),
             (page.rail.geometry(), page._rail_handle.geometry(), page.grid.geometry()))

        # 向右拖 88px → 340
        _drag(page, 88)
        c.eq("向右拖 88px → rail=340", page.rail.width(), 340)
        c.eq("拖动后 QSettings 持久化 340", int(QSettings(*SETTINGS).value("artists/railWidth", 0)), 340)
        c.eq("网格起点随分隔条右移 88px", page.grid.mapTo(page, QPoint(0, 0)).x(), grid_before_x + 88)
        c.ok("网格变窄但不与 rail 重叠", page.grid.width() < grid_before_w and _no_overlap(page))
        c.ok("拖动后无横向滚动溢出", page.grid.horizontalScrollBar().maximum() == 0,
             page.grid.horizontalScrollBar().maximum())
        c.ok("页面筛选/内容未被破坏", page._loaded and len(page.grid.artists()) > 0)

        # 继续向右超上限 → 420
        _drag(page, 500)
        c.eq("右拖超上限 clamp 到 420", page.rail.width(), 420)
        c.ok("420 宽时仍不重叠不溢出", _no_overlap(page))
        c.eq("420 已持久化", int(QSettings(*SETTINGS).value("artists/railWidth", 0)), 420)

        # 1020 窄窗口：隐藏缩放条辅助提示，右侧最小宽降到 574，rail 按 35% 夹到
        # 357；页面保持 1020（不再被 420+右侧宽撑到 1165），右侧控件不被挤压。
        page.resize(1020, 760)
        pump(shell, page, ms=20, rounds=4)
        c.eq("1020 宽页面保持 1020（不再被 rail 撑大）", page.width(), 1020)
        c.eq("1020 宽 rail 按 35% 夹到 357", page.rail.width(), 357)
        c.ok("1020 窄窗隐藏缩放条辅助提示（减少右侧最小宽）", page._zoom_hint.isHidden())
        c.ok("1020 宽右侧控件不被挤压（≥最小宽 574）",
             page._zoom_bar.width() >= page._zoom_bar.minimumSizeHint().width() - 1
             and page._zoom_bar.minimumSizeHint().width() <= 574,
             (page._zoom_bar.width(), page._zoom_bar.minimumSizeHint().width()))
        c.ok("1020 宽不重叠不溢出", _no_overlap(page), (page.rail.geometry(), page.grid.geometry()))
        c.ok("1020 宽画师网格仍完整可用",
             page.grid.width() >= 520 and page.grid.horizontalScrollBar().maximum() == 0,
             page.grid.width())
        c.eq("窄窗口仍保留期望宽度 420", page._rail_width, 420)

        # 1440 恢复期望宽度
        page.resize(1440, 900)
        pump(shell, page, ms=20, rounds=4)
        c.eq("1440 恢复期望宽度 420", page.rail.width(), 420)

        # 向左拖到下限 220
        _drag(page, -600)
        c.eq("左拖超下限 clamp 到 220", page.rail.width(), 220)
        c.ok("220 宽时仍不重叠", _no_overlap(page))
        c.eq("220 已持久化", int(QSettings(*SETTINGS).value("artists/railWidth", 0)), 220)

        # 拖到 360 并截图
        _drag(page, 140)
        c.eq("拖回 360", page.rail.width(), 360)
        SHOT_DIR.mkdir(parents=True, exist_ok=True)
        page.grab().save(str(SHOT_DIR / "rail_resize_1440_360.png"))
        shot = SHOT_DIR / "rail_resize_1440_360.png"
        c.ok("截图已保存且非空", shot.is_file() and shot.stat().st_size > 20000,
             shot.stat().st_size if shot.is_file() else 0)

        # 双击复位 252
        h = page._rail_handle
        QTest.mouseDClick(h, Qt.LeftButton, Qt.NoModifier, QPoint(7, max(30, h.height() // 2)))
        QTest.qWait(80)
        _process_events()
        c.eq("双击复位 252", page.rail.width(), 252)
        c.eq("复位已持久化", int(QSettings(*SETTINGS).value("artists/railWidth", 0)), 252)
        c.ok("复位后不重叠", _no_overlap(page))

        # 持久化恢复：拖到 380 后重建页面（模拟重启/切页重建）
        _drag(page, 128)
        c.eq("拖到 380", page.rail.width(), 380)
        page.close()
        page.deleteLater()
        _process_events()
        QTest.qWait(50)
        page2, shell2, api2 = _make_page(width=1440, height=900)
        pages.append(page2)
        c.eq("新页面从 QSettings 恢复 rail=380", page2.rail.width(), 380)
        c.ok("恢复后不重叠不溢出", _no_overlap(page2), page2.rail.geometry())

        # 2560 宽：最大仍 420（不是 35% = 896）
        page2.resize(2560, 1440)
        pump(shell2, page2, ms=20, rounds=4)
        c.eq("2560 宽期望 380 → 实际 380", page2.rail.width(), 380)
        c.eq("2560 宽上限仍 420", page2._rail_max_width(), 420)
        c.ok("2560 宽无重叠/无横向溢出", _no_overlap(page2), (page2.rail.geometry(), page2.grid.geometry()))
        c.ok("2560 宽网格仍满列", page2.grid.width() >= 2100, page2.grid.width())
        page2.grab().save(str(SHOT_DIR / "rail_resize_2560_380.png"))

        print("\nRESULT: %d checks PASS" % c.n)
        return 0
    finally:
        for p in pages:
            try:
                p.close()
                p.deleteLater()
            except Exception:
                pass
        _process_events()
        _restore_settings(snapshot)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception:
        traceback.print_exc()
        sys.exit(1)
