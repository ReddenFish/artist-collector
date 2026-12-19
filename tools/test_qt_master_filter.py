# -*- coding: utf-8 -*-
"""大师评级筛选（is_master）offscreen 测试。

覆盖：内置「大师评级」行 / 星标绘制 / 点击筛选 / 与搜索组合 / 空态与清除 /
缺少 is_master 字段的旧接口默认 false 不崩；截图保存到 round31-appui。

Run:
    QT_QPA_PLATFORM=offscreen QT_QPA_FONTDIR=C:/Windows/Fonts \
        python -X utf8 tools/test_qt_master_filter.py
"""
from __future__ import annotations

import sys
import traceback
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = Path(__file__).resolve().parent
for p in (str(ROOT), str(TOOLS)):
    if p not in sys.path:
        sys.path.insert(0, p)

from PyQt5.QtCore import QPoint, QSettings, Qt
from PyQt5.QtGui import QColor, QImage
from PyQt5.QtTest import QTest

from test_qt_artist_dialog import Check, _process_events
from test_qt_folder_color import ColorFakeAPI, _make_page, _row
from test_qt_folder_tree_new_round import _make_app
from test_qt_taxonomy import pump

from qt_app.theme import C
from qt_app.widgets.folder_rail import (
    FolderRow, KIND_ALL, KIND_FAVORITE, KIND_MASTER, KIND_PINNED, KIND_UNCLASSIFIED,
    ROW_HEIGHT,
)

SHOT_DIR = ROOT / "app" / "screenshots" / "qt" / "round31-appui"


class MasterFakeAPI(ColorFakeAPI):
    """在 ColorFakeAPI 的 10 位样例上给 a1/a3/a8 标 is_master=True。"""

    def __init__(self, master_ids=("a1", "a3", "a8"), with_field=True):
        super().__init__()
        self.master_ids = set(master_ids)
        if with_field:
            for a in self._paged:
                a["is_master"] = a["id"] in self.master_ids


def _settings_snapshot():
    s = QSettings("ArtistCollector", "QtApp")
    return s, {k: s.value(k) for k in s.allKeys()}


def _settings_restore(s, snap):
    s.clear()
    for k, v in snap.items():
        s.setValue(k, v)
    s.sync()


def _gold_pixels(row):
    """渲染单行，统计图标区域里的金色像素（C['gold'] == #e8b455）。"""
    row.resize(252, ROW_HEIGHT)
    img = QImage(row.size(), QImage.Format_ARGB32)
    img.fill(QColor(C["bg"]))
    row.render(img)
    ir = row._icon_rect()
    x0, y0 = int(round(ir.x())), int(round(ir.y()))
    x1, y1 = int(round(ir.x() + ir.width())), int(round(ir.y() + ir.height()))
    n = 0
    for x in range(max(0, x0), min(img.width(), x1)):
        for y in range(max(0, y0), min(img.height(), y1)):
            col = QColor.fromRgba(img.pixel(x, y))
            if col.red() > 180 and col.green() > 120 and col.blue() < 140:
                n += 1
    return n


def run_icon(c: Check) -> None:
    master = FolderRow(KIND_MASTER, "大师评级", count=3)
    all_row = FolderRow(KIND_ALL, "全部画师", count=10)
    gold = _gold_pixels(master)
    c.ok("大师行未选中时绘制金色五角星（金色像素>=20）", gold >= 20, "gold=%d" % gold)
    c.eq("全选行未选中时不画金色星（金色像素=0）", _gold_pixels(all_row), 0)
    c.eq("大师行高度与其它内置行一致", master.height(), ROW_HEIGHT)
    c.ok("大师行 tooltip 说明", "大师" in master.toolTip(), master.toolTip())
    c.eq("label_for(KIND_MASTER)", master.label, "大师评级")
    c.eq("KIND_MASTER 常量", KIND_MASTER, "master")


def run_filter(c: Check) -> None:
    page, shell, api = _make_page(MasterFakeAPI())
    rail = page.rail
    try:
        rows = rail._rows
        builtin = [r for r in rows if r.kind != "folder" and r.kind != "filter"]
        labels = [r.label for r in builtin[:5]]
        c.eq("内置行顺序：全部/收藏/置顶/大师评级/未分类", labels,
             ["全部画师", "收藏", "置顶", "大师评级", "未分类"])
        c.eq("大师行 kind", _row(rail, "大师评级").kind, KIND_MASTER)
        c.eq("大师行初始计数（a1/a3/a8）", _row(rail, "大师评级").count, 3)
        c.eq("收藏行计数仍为 1", _row(rail, "收藏").count, 1)
        c.eq("置顶行计数仍为 0", _row(rail, "置顶").count, 0)
        c.eq("未分类行计数仍为 2", _row(rail, "未分类").count, 2)
        c.eq("初始全部画师 10 位", len(page.grid.artists()), 10)

        master_row = _row(rail, "大师评级")
        QTest.mouseClick(master_row, Qt.LeftButton, pos=QPoint(100, 16))
        pump(shell, page, ms=20, rounds=4)
        c.eq("点击大师行后筛选 kind", page._filter_kind, KIND_MASTER)
        c.eq("点击大师行后筛选 label", page._filter_label, "大师评级")
        c.eq("点击大师行后 rail 选中", rail.selected(), (KIND_MASTER, ""))
        c.ok("点击大师行后行处于选中态", bool(master_row._selected))
        ids = [a["id"] for a in page.grid.artists()]
        c.eq("大师筛选只显示 a1/a3/a8", ids, ["a1", "a3", "a8"])
        c.eq("计数文案", page._count_label.text(), "共 10 位 · 当前显示 3 位")

        # 与搜索组合：大师 ∩ 姓名含“人物” = a1
        page._search.setText("人物")
        page._apply_view_now()
        pump(shell, page, ms=15, rounds=2)
        c.eq("大师 + 搜索人物 只剩 a1", [a["id"] for a in page.grid.artists()], ["a1"])
        c.eq("大师 + 搜索 计数文案", page._count_label.text(), "共 10 位 · 当前显示 1 位")
        c.eq("大师 + 搜索 筛选 kind 不变", page._filter_kind, KIND_MASTER)

        # 搜索无结果时仍保留大师筛选，不跳到别的分类
        page._search.setText("不存在的关键词zzz")
        page._apply_view_now()
        pump(shell, page, ms=15, rounds=2)
        c.eq("大师 + 无结果搜索 筛选保持", page._filter_kind, KIND_MASTER)
        c.eq("大师 + 无结果搜索 显示 0", len(page.grid.artists()), 0)
        page._search.clear()
        page._apply_view_now()
        pump(shell, page, ms=15, rounds=2)
        c.eq("清空搜索回大师 3 位", len(page.grid.artists()), 3)

        # 其它内置筛选不受影响
        QTest.mouseClick(_row(rail, "收藏"), Qt.LeftButton, pos=QPoint(100, 16))
        pump(shell, page, ms=15, rounds=3)
        c.eq("收藏筛选仍正常", [a["id"] for a in page.grid.artists()], ["a1"])
        QTest.mouseClick(_row(rail, "大师评级"), Qt.LeftButton, pos=QPoint(100, 16))
        pump(shell, page, ms=15, rounds=3)
        c.eq("切回大师筛选 3 位", [a["id"] for a in page.grid.artists()], ["a1", "a3", "a8"])

        # 空态：后端有数据但无任何 is_master → 切到空态，不自动改成其它筛选
        page._artists = [dict(a, is_master=False) for a in page._artists]
        page._sync_rail()
        page._apply_view(reset_scroll=True)
        pump(shell, page, ms=15, rounds=2)
        c.eq("大师为空时 rail 计数 0", _row(rail, "大师评级").count, 0)
        c.eq("大师为空时仍保持大师筛选", page._filter_kind, KIND_MASTER)
        c.ok("大师为空时显示空态", page._stack.currentWidget() is page._state_widget)
        c.eq("空态标题", page._state_title.text(), "没有找到画师")
        c.contains("空态详情标明当前筛选为大师评级", page._state_detail.text(), "大师评级")
        c.eq("空态按钮为清除筛选", page._state_btn.text(), "清除筛选")
        page._state_btn.click()
        pump(shell, page, ms=15, rounds=3)
        c.eq("清除筛选回到全部", page._filter_kind, KIND_ALL)
        c.eq("清除筛选后 10 位", len(page.grid.artists()), 10)
        c.eq("清除后 rail 选中全部", rail.selected(), (KIND_ALL, ""))
    finally:
        page.close()


def run_old_payload(c: Check) -> None:
    """旧接口没有 is_master 字段：默认为 false，不崩溃，计数 0。"""
    page, shell, api = _make_page(MasterFakeAPI(with_field=False))
    try:
        rail = page.rail
        c.ok("缺少 is_master 字段仍生成大师行", _row(rail, "大师评级") is not None)
        c.eq("缺少字段时大师计数 0", _row(rail, "大师评级").count, 0)
        QTest.mouseClick(_row(rail, "大师评级"), Qt.LeftButton, pos=QPoint(100, 16))
        pump(shell, page, ms=15, rounds=3)
        c.eq("旧数据点击大师仍进入大师筛选", page._filter_kind, KIND_MASTER)
        c.eq("旧数据无大师命中 → 0", len(page.grid.artists()), 0)
        c.ok("旧数据点击大师显示空态", page._stack.currentWidget() is page._state_widget)
        c.contains("旧数据空态含大师评级", page._state_detail.text(), "大师评级")
    finally:
        page.close()


def run_screenshot(c: Check) -> None:
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    page, shell, api = _make_page(MasterFakeAPI())
    try:
        page.resize(1440, 900)
        page._zoom_slider.setValue(100)
        page._reset_rail_width()
        pump(shell, page, ms=20, rounds=3)
        QTest.mouseClick(_row(page.rail, "大师评级"), Qt.LeftButton, pos=QPoint(100, 16))
        pump(shell, page, ms=25, rounds=4)
        page.rail._scroll.verticalScrollBar().setValue(0)
        pump(shell, page, ms=15, rounds=2)
        out = SHOT_DIR / "master_rating_rail_1440.png"
        ok = page.grab().save(str(out))
        c.ok("保存大师评级筛选截图", ok and out.exists(), str(out))
        c.ok("截图非空", out.stat().st_size > 10000, out.stat().st_size if out.exists() else 0)
    finally:
        page.close()


def main() -> int:
    app = _make_app()
    s, snap = _settings_snapshot()
    c = Check()
    tests = [("icon", run_icon), ("filter", run_filter), ("old_payload", run_old_payload),
             ("screenshot", run_screenshot)]
    try:
        for name, fn in tests:
            print("\n== %s ==" % name)
            before = c.n
            try:
                fn(c)
                print("-- %s: %d checks passed" % (name, c.n - before))
            except Exception:
                traceback.print_exc()
                print("FAILED in %s after %d checks" % (name, c.n - before))
                return 1
        print("\nRESULT pass=%d fail=0" % c.n)
        return 0
    finally:
        _settings_restore(s, snap)


if __name__ == "__main__":
    sys.exit(main())
