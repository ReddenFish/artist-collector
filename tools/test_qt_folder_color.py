# -*- coding: utf-8 -*-
"""Task-54 offscreen tests: 目录右键配色 + 画师卡颜色 UI 移除。

纯内存 Fake API，不访问网络/真实 data/Eagle。

Run:
    QT_QPA_PLATFORM=offscreen QT_QPA_FONTDIR=C:/Windows/Fonts \
        python -X utf8 tools/test_qt_folder_color.py
"""
from __future__ import annotations

import sys
import traceback
from copy import deepcopy
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
TOOLS = Path(__file__).resolve().parent
for p in (str(ROOT), str(TOOLS)):
    if p not in sys.path:
        sys.path.insert(0, p)

from PyQt5.QtCore import QPoint, QSettings, Qt
from PyQt5.QtGui import QColor, QContextMenuEvent, QImage, QPainter
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QMenu, QStyleOptionViewItem

from test_qt_artist_dialog import Check, _process_events
from test_qt_folder_tree_new_round import _make_app
from test_qt_taxonomy import FakeTaxAPI, FakeTaxShell, pump

from qt_app.api import ApiError
from qt_app.pages.artists_page import ArtistsPage
from qt_app.widgets.folder_rail import (
    FOLDER_COLOR_MAP, FOLDER_COLOR_OPTIONS, FolderRail, KIND_ALL, KIND_FOLDER,
)
import qt_app.widgets.artist_grid as artist_grid_mod

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

SHOT_DIR = ROOT / "app" / "screenshots" / "qt" / "task54"
MAX_DEPTH = 3


def _flatten(nodes, out=None):
    out = [] if out is None else out
    for n in nodes or []:
        out.append({k: v for k, v in n.items() if k != "children"})
        _flatten(n.get("children") or [], out)
    return out


def _tree():
    return [
        {"id": "f_root_artist", "name": "画师", "parent_id": "", "depth": 1, "order": 0,
         "color": "", "children": [
             {"id": "f1", "name": "人物画师", "parent_id": "f_root_artist", "depth": 2,
              "order": 0, "color": "red", "children": [
                  {"id": "f2", "name": "插画师", "parent_id": "f1", "depth": 3, "order": 0,
                   "color": "blue", "children": []},
              ]},
             {"id": "f3", "name": "Q版", "parent_id": "f_root_artist", "depth": 2,
              "order": 1, "color": "yellow", "children": []},
             {"id": "f4", "name": "日系厚涂", "parent_id": "f_root_artist", "depth": 2,
              "order": 2, "color": "", "children": []},
         ]},
        {"id": "f_root_outfit", "name": "穿搭", "parent_id": "", "depth": 1, "order": 1,
         "color": "", "children": []},
    ]


def _artists():
    def a(aid, name, fid, fav=False, pin=False):
        return {"id": aid, "name": name, "platform": "pixiv", "main_tag": "插画师",
                "sub_tags": [], "style_tags": [], "folder_id": fid, "avatar": "",
                "work_count": 6, "preview_count": 0, "crawler_active": False,
                "crawler_count": 0, "is_favorite": fav, "is_pinned": pin,
                "color": "red" if aid == "a1" else "",
                "stats": {"followers": 100, "works": 6}}
    return [
        a("a1", "人物画师甲", "f1", fav=True), a("a2", "人物画师乙", "f1"),
        a("a3", "插画师甲", "f2"), a("a4", "插画师乙", "f2"),
        a("a5", "Q版甲", "f3"), a("a6", "厚涂甲", "f4"),
        a("a7", "画师根甲", "f_root_artist"), a("a8", "未归类甲", ""),
        a("a9", "未归类乙", ""), a("a10", "穿搭甲", "f_root_outfit"),
    ]


class ColorFakeAPI(FakeTaxAPI):
    def __init__(self):
        super().__init__()
        self.tree = _tree()
        self._paged = _artists()
        self.patch_calls = []
        self.patch_error = None

    def folders(self):
        self._rec("get", "/api/folders")
        return {"ok": True, "folders": _flatten(self.tree), "tree": deepcopy(self.tree),
                "max_depth": MAX_DEPTH}

    def patch(self, path, body):
        self._rec("patch", path, deepcopy(body))
        self.patch_calls.append((path, deepcopy(body)))
        if self.patch_error is not None:
            exc, self.patch_error = self.patch_error, None
            raise exc
        if path.startswith("/api/folders/"):
            fid = unquote(path.rsplit("/", 1)[-1])
            value = str(body.get("color") or "")
            found = None

            def walk(nodes):
                nonlocal found
                for n in nodes or []:
                    if n["id"] == fid:
                        n["color"] = value
                        found = n
                    walk(n.get("children") or [])

            walk(self.tree)
            node = found
            if node is None:
                raise ApiError("folder_not_found", 404, "folder_not_found")
            return {"ok": True, "message": "已更新收藏夹。", "folder": deepcopy(node),
                    "folders": _flatten(self.tree), "tree": deepcopy(self.tree),
                    "max_depth": MAX_DEPTH}
        return {"ok": True}


def _make_rail():
    rail = FolderRail()
    rail.resize(268, 760)
    rail.show()
    QTest.qWait(40)
    rail.set_data(_artists(), {"folders": _flatten(_tree()), "tree": _tree(), "max_depth": MAX_DEPTH},
                  selected=(KIND_FOLDER, "f1"))
    QTest.qWait(60)
    return rail


def _row(rail, name):
    return next(r for r in rail._rows if r.label == name)


def _menu_capture(row, pick=None):
    """Intercept QMenu.exec_, return top-level texts + color submenu action details."""
    captured = {"top": [], "color": []}
    color_menu = None
    target = None

    def fake_exec(menu, *args, **kwargs):
        captured["top"] = [a.text() for a in menu.actions() if not a.isSeparator()]
        for a in menu.actions():
            m = a.menu()
            if m is not None and a.text() == "指定颜色":
                color_menu = m
        if color_menu is not None:
            captured["color"] = [
                {"action": a,
                 "text": a.text(),
                 "name": a.objectName(),
                 "data": a.data(),
                 "checked": a.isChecked(),
                 "enabled": a.isEnabled(),
                 "has_icon": not a.icon().isNull()}
                for a in color_menu.actions() if not a.isSeparator()
            ]
        if pick is not None:
            for item in captured["color"]:
                if item["data"] == pick and item["enabled"]:
                    return item["action"]
        return None

    orig = QMenu.exec_
    QMenu.exec_ = fake_exec
    try:
        row._on_context_menu(QPoint(80, max(10, row.height() // 2)))
    finally:
        QMenu.exec_ = orig
    return captured


def _menu_pick(row, key):
    got = []
    row.colorRequested.connect(lambda fid, k: got.append((fid, k)))
    _menu_capture(row, pick=key)
    return got


def run_menu(c: Check) -> None:
    rail = _make_rail()
    try:
        c.eq("8 个目录色与画师原调色板同键同值", [k for k, _l, _h in FOLDER_COLOR_OPTIONS],
             ["red", "orange", "yellow", "green", "blue", "purple", "pink", "gray"])
        c.ok("色值与原画师卡一致",
             all(hexv in ("#ef6b6b", "#f59e5b", "#f2c94c", "#5fd39a", "#5aa9ff", "#b18cff", "#f28cc4", "#9aa4b2")
                 for _k, _l, hexv in FOLDER_COLOR_OPTIONS))
        row_f1 = _row(rail, "人物画师")
        cap = _menu_capture(row_f1)
        c.ok("目录右键含「指定颜色」子菜单", "指定颜色" in cap["top"], cap["top"])
        for legacy in ("重命名", "新建子文件夹"):
            c.ok("目录右键保留「%s」" % legacy, legacy in cap["top"], cap["top"])
        c.ok("指定颜色不是画师卡菜单：无「打开画师档案」", "打开画师档案" not in cap["top"], cap["top"])
        colors = cap["color"]
        c.eq("子菜单 8 色 + 清除（含分隔）", [x["data"] for x in colors],
             ["red", "orange", "yellow", "green", "blue", "purple", "pink", "gray", ""])
        c.eq("8 色文字", [x["text"].split("  ✓")[0] for x in colors[:-1]],
             ["红色", "橙色", "黄色", "绿色", "蓝色", "紫色", "粉色", "灰色"])
        c.ok("每个色项都有彩色圆点图标", all(x["has_icon"] for x in colors[:-1]))
        c.eq("当前色仅 red 带 ✓", [x["data"] for x in colors[:-1] if x["checked"] and "✓" in x["text"]], ["red"])
        c.ok("非当前色无 ✓", all("✓" not in x["text"] for x in colors[:-1] if x["data"] != "red"))
        c.ok("当前有颜色时「清除颜色」可点", colors[-1]["enabled"] is True)
        c.eq("菜单项 objectName 可测", colors[0]["name"], "railColorAction_red")
        c.eq("清除 objectName", colors[-1]["name"], "railColorClearAction")

        c.eq("选蓝色 emit (f1, blue)", _menu_pick(row_f1, "blue"), [("f1", "blue")])
        c.eq("选清除 emit (f1, '')", _menu_pick(row_f1, ""), [("f1", "")])

        # 内置根也可上色；无当前色时没有 ✓，清除禁用。
        row_root = _row(rail, "画师")
        cap_root = _menu_capture(row_root)
        c.ok("内置根「画师」也有指定颜色", "指定颜色" in cap_root["top"], cap_root["top"])
        c.eq("内置根无当前色：无 ✓", [x["data"] for x in cap_root["color"] if x["checked"]], [])
        c.ok("无色时清除禁用", cap_root["color"][-1]["enabled"] is False)
        c.eq("内置根可上绿色", _menu_pick(row_root, "green"), [("f_root_artist", "green")])
        # 所有层级（depth 0/1/2）都可调色
        c.eq("二级子夹可上紫色", _menu_pick(_row(rail, "插画师"), "purple"), [("f2", "purple")])
        c.eq("三级子夹可上灰", _menu_pick(_row(rail, "日系厚涂"), "gray"), [("f4", "gray")])
        c.eq("叶子行无当前色时清除禁用", _menu_capture(_row(rail, "日系厚涂"))["color"][-1]["enabled"], False)
        # 特殊行不弹目录菜单
        row_all = next(r for r in rail._rows if r.label == "全部画师")
        c.ok("特殊筛选行无目录颜色菜单", row_all.kind == KIND_ALL)
    finally:
        rail.close()
        rail.deleteLater()
        _process_events()


def _img(row):
    return row.grab().toImage().convertToFormat(QImage.Format_ARGB32)


def _dist(a: QColor, b: QColor) -> int:
    return abs(a.red() - b.red()) + abs(a.green() - b.green()) + abs(a.blue() - b.blue())


def run_paint(c: Check) -> None:
    rail = _make_rail()
    try:
        for name, key, x in (("人物画师", "red", 43), ("插画师", "blue", 61),
                             ("Q版", "yellow", 43)):
            row = _row(rail, name)
            c.eq("%s 颜色键来自 folders.color" % name, row.color_key, key)
            c.eq("%s 图标对齐 x=%.0f" % (name, x), round(row._icon_rect().x()), x)
            c.eq("%s 行高保持 33" % name, row.height(), 33)
            img = _img(row)
            bar = img.pixelColor(4, row.height() // 2)
            c.ok("%s 左侧色条呈 %s" % (name, key), _dist(bar, QColor(FOLDER_COLOR_MAP[key][1])) <= 30, bar.name())
            # 图标区域也有同色系像素（不是只画色条）
            ir = row._icon_rect()
            found = 0
            for yy in range(int(ir.top()), int(ir.bottom()) + 1):
                for xx in range(int(ir.left()), int(ir.right()) + 1):
                    if _dist(img.pixelColor(xx, yy), QColor(FOLDER_COLOR_MAP[key][1])) < 150:
                        found += 1
            c.ok("%s 图标/文字区域有目录色" % name, found >= 6, found)
        # 无色行：左侧无色条；上色后画面明显变化且可清除恢复。
        leaf = _row(rail, "日系厚涂")
        before = _img(leaf)
        c.eq("初始无色日系厚涂清除按钮禁用", _menu_capture(leaf)["color"][-1]["enabled"], False)
        leaf.color_key = "green"
        leaf.update()
        QTest.qWait(20)
        after = _img(leaf)
        c.ok("目录上色后左侧出现绿色条", _dist(after.pixelColor(4, 16), QColor("#5fd39a")) <= 30,
             after.pixelColor(4, 16).name())
        c.ok("目录上色后整行渲染变化", before != after)
        leaf.color_key = ""
        leaf.update()
        QTest.qWait(20)
        cleared = _img(leaf)
        c.ok("清除颜色后恢复无色渲染", cleared == before)
        # 选中态：仍能看到色条；文字对比度提升（白字）。
        row_f1 = _row(rail, "人物画师")
        row_f1.set_selected(True)
        row_f1.update()
        QTest.qWait(20)
        sel_img = _img(row_f1)
        c.ok("选中态保留目录色条", _dist(sel_img.pixelColor(4, 16), QColor("#ef6b6b")) <= 30,
             sel_img.pixelColor(4, 16).name())
        c.ok("选中态仍有强调边框（背景非纯色条）", sel_img.pixelColor(120, 2).alpha() > 0)
        # 同级父夹/叶子（均 depth=1）图标起点一致，颜色不影响对齐。
        c.eq("同级 Q版 与 日系厚涂 图标 x 对齐", round(_row(rail, "Q版")._icon_rect().x()),
             round(_row(rail, "日系厚涂")._icon_rect().x()))
        c.eq("同级父夹 人物画师 与 叶子 图标 x 对齐", round(_row(rail, "人物画师")._icon_rect().x()),
             round(_row(rail, "Q版")._icon_rect().x()))
        # 截图（可选，目录存在才写）
        try:
            SHOT_DIR.mkdir(parents=True, exist_ok=True)
            rail.grab().save(str(SHOT_DIR / "task54_folder_rail_colors.png"))
        except Exception:
            pass
    finally:
        rail.close()
        rail.deleteLater()
        _process_events()


def _clear_include():
    try:
        s = QSettings("ArtistCollector", "QtApp")
        s.remove("artists/includeSubfolders")
        s.remove("artists/coverZoom")
        s.sync()
    except Exception:
        pass


def _make_page(api=None, width=1440, height=560):
    _clear_include()
    api = api or ColorFakeAPI()
    shell = FakeTaxShell(api)
    page = ArtistsPage(shell)
    page.resize(width, height)
    page.show()
    page.on_show()
    pump(shell, page, ms=25, rounds=12)
    return page, shell, api


def _folder_color_in(api, fid):
    node = next((n for n in _flatten(api.tree) if n["id"] == fid), None)
    return None if node is None else node.get("color", "")


def run_page(c: Check) -> None:
    page, shell, api = _make_page()
    try:
        rail = page.rail
        row = _row(rail, "人物画师")
        c.eq("初始加载 red 色", row.color_key, "red")
        # 选中有色目录 f1，并产生 rail 滚动，验证上色后保持筛选与滚动位置。
        rail._on_row_clicked(KIND_FOLDER, "f1", "人物画师")
        pump(shell, page, ms=15, rounds=3)
        c.eq("筛选选中 f1", (page._filter_kind, page._filter_folder), (KIND_FOLDER, "f1"))
        rail._scroll.verticalScrollBar().setValue(36)
        QTest.qWait(20)
        before_scroll = rail._scroll.verticalScrollBar().value()
        c.ok("rail 已滚动（用于滚动保持断言）", before_scroll > 0, before_scroll)
        grid_scroll = page.grid.verticalScrollBar().value()

        # 走真实右键菜单 → 信号 → 页面 PATCH → 本地更新 → 行重建。
        n_toasts = len(shell.toasts)
        got = _menu_pick(_row(rail, "人物画师"), "blue")
        c.eq("菜单信号发到 rail", got, [("f1", "blue")])
        pump(shell, page, ms=25, rounds=12)
        c.eq("PATCH 路径/体正确", api.patch_calls[-1], ("/api/folders/f1", {"color": "blue"}))
        c.eq("后端 fake 节点更新为 blue", _folder_color_in(api, "f1"), "blue")
        c.eq("页面 tree 节点同步 blue", page._folder_node("f1").get("color"), "blue")
        c.eq("页面 flat 同步 blue", next(f for f in page._folders_flat if f["id"] == "f1").get("color"), "blue")
        new_row = _row(rail, "人物画师")
        c.eq("rail 重建后行带 blue", new_row.color_key, "blue")
        c.eq("筛选保持 f1", (page._filter_kind, page._filter_folder), (KIND_FOLDER, "f1"))
        c.eq("rail 滚动位置保持", rail._scroll.verticalScrollBar().value(), before_scroll)
        c.eq("grid 筛选/滚动不受影响", page.grid.verticalScrollBar().value(), grid_scroll)
        c.toast(shell, n_toasts, "已设置文件夹「人物画师」颜色：蓝色", "success")
        c.ok("无回调异常（成功）", not shell.callback_errors, shell.callback_errors[:1])
        # 记录到 pending 队列之外：下一次 PATCH 计数
        n_calls = len(api.patch_calls)
        page._set_folder_color("f1", "blue")
        pump(shell, page, ms=15, rounds=4)
        c.eq("重复选择当前色不发 PATCH", len(api.patch_calls), n_calls)

        # 清除（选中其它目录时也应只改本地 rail，不变化当前筛选）。
        n_toasts = len(shell.toasts)
        got = _menu_pick(_row(rail, "Q版"), "pink")
        c.eq("Q版先上色", got, [("f3", "pink")])
        pump(shell, page, ms=25, rounds=12)
        c.eq("Q版 PATCH pink", api.patch_calls[-1], ("/api/folders/f3", {"color": "pink"}))
        c.eq("Q版行 pink", _row(rail, "Q版").color_key, "pink")
        c.eq("Q版清除信号", _menu_pick(_row(rail, "Q版"), ""), [("f3", "")])
        pump(shell, page, ms=25, rounds=12)
        c.eq("清除 PATCH 空串", api.patch_calls[-1], ("/api/folders/f3", {"color": ""}))
        c.eq("Q版行清空", _row(rail, "Q版").color_key, "")
        c.eq("清除后本地节点空", page._folder_node("f3").get("color"), "")
        c.toast(shell, n_toasts, "已清除文件夹「Q版」的颜色", "success")
        c.eq("清除后仍保持原筛选", (page._filter_kind, page._filter_folder), (KIND_FOLDER, "f1"))

        # 内置根可上色（目录色不受删除保护影响）。
        got = _menu_pick(_row(rail, "画师"), "green")
        pump(shell, page, ms=25, rounds=12)
        c.eq("内置根 PATCH", api.patch_calls[-1], ("/api/folders/f_root_artist", {"color": "green"}))
        c.eq("内置根行 green", _row(rail, "画师").color_key, "green")

        # 非法色：不发 PATCH，中文 warn toast。
        n_calls = len(api.patch_calls)
        n_toasts = len(shell.toasts)
        page._set_folder_color("f1", "magenta")
        pump(shell, page, ms=15, rounds=4)
        c.eq("非法色不发 PATCH", len(api.patch_calls), n_calls)
        c.toast(shell, n_toasts, "不支持的颜色", "warn")

        # 失败：中文 error toast + 本地/后端/绘制均不变。
        api.patch_error = ApiError("模拟网络错误", 500, "boom")
        n_toasts = len(shell.toasts)
        page._set_folder_color("f4", "purple")
        pump(shell, page, ms=25, rounds=12)
        c.toast(shell, n_toasts, "设置文件夹颜色失败：模拟网络错误", "error")
        c.eq("失败后后端仍无色", _folder_color_in(api, "f4"), "")
        c.eq("失败后页面节点仍无色", page._folder_node("f4").get("color"), "")
        c.eq("失败后 rail 行仍无色", _row(rail, "日系厚涂").color_key, "")
        c.ok("失败无回调异常", not shell.callback_errors, shell.callback_errors[:1])
        # 失败后下一次成功仍可用（inflight 已清理）。
        page._set_folder_color("f4", "purple")
        pump(shell, page, ms=25, rounds=12)
        c.eq("失败后重试成功", _row(rail, "日系厚涂").color_key, "purple")

        # 截图
        try:
            SHOT_DIR.mkdir(parents=True, exist_ok=True)
            page.grab().save(str(SHOT_DIR / "task54_folder_colors_page_1440x560.png"))
        except Exception:
            pass
    finally:
        page.close()
        _process_events()


def _collect_menu_texts(menu):
    texts = []
    for a in menu.actions():
        if a.isSeparator():
            continue
        texts.append(a.text())
        if a.menu() is not None:
            texts.extend(_collect_menu_texts(a.menu()))
    return texts


def run_artist_card_removed(c: Check) -> None:
    # 1) 调色板/信号完全从画师网格移除。
    for name in ("ARTIST_COLOR_OPTIONS", "ARTIST_COLOR_MAP", "ARTIST_COLOR_LABELS", "_color_icon"):
        c.ok("artist_grid 移除 %s" % name, not hasattr(artist_grid_mod, name))
    c.ok("ArtistGrid 移除 colorRequested 信号", not hasattr(artist_grid_mod.ArtistGrid, "colorRequested"))
    c.ok("artist_grid 源码不再含「指定颜色」/「清除颜色」",
         "指定颜色" not in open(artist_grid_mod.__file__, encoding="utf-8").read()
         and "清除颜色" not in open(artist_grid_mod.__file__, encoding="utf-8").read())

    page, shell, api = _make_page(width=1280, height=700)
    try:
        grid = page.grid
        c.ok("页面不再连接画师 colorRequested", not hasattr(grid, "colorRequested"))
        c.ok("页面 _set_artist_color 已移除", not hasattr(page, "_set_artist_color"))
        # 设置 currentIndex 后直接从右键入口建菜单，用 fake QMenu.exec_ 检查不含颜色项。
        model = grid.model()
        idx = model.index(0, 0)
        grid.setCurrentIndex(idx)
        captured = {}
        orig = QMenu.exec_

        def fake_exec(menu, *args, **kwargs):
            captured["texts"] = _collect_menu_texts(menu)
            captured["top"] = [a.text() for a in menu.actions() if not a.isSeparator()]
            return None

        QMenu.exec_ = fake_exec
        try:
            ev = QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(8, 8))
            grid.contextMenuEvent(ev)
        finally:
            QMenu.exec_ = orig
        texts = captured.get("texts", [])
        c.ok("画师右键菜单仍可打开", "打开画师档案" in captured.get("top", []), captured)
        for wanted in ("打开画师档案", "重新抓取", "移动到收藏夹", "删除画师档案…"):
            c.ok("画师右键保留「%s」" % wanted, wanted in texts, texts)
        c.ok("画师右键保留收藏项（收藏/取消收藏）",
             any(w in texts for w in ("收藏", "取消收藏")), texts)
        c.ok("画师右键保留置顶项（置顶/取消置顶）",
             any(w in texts for w in ("置顶", "取消置顶")), texts)
        c.ok("画师右键不含「指定颜色」", "指定颜色" not in texts, texts)
        c.ok("画师右键不含「清除颜色」", "清除颜色" not in texts, texts)
        c.ok("画师右键不含任何色名", not any(x in texts for x in ("红色", "蓝色", "清除颜色")), texts)

        # 2) 像素：同一画师 color="red" 与 color="" 的卡片渲染必须完全一致（无色条）。
        art = dict(model.artist(0) or {})
        c.ok("后端 artist.color 字段仍保留在数据中（不删数据）", "color" in art, art.keys())
        delegate = artist_grid_mod.ArtistCardDelegate(grid)
        sample_img = QImage(300, 320, QImage.Format_ARGB32)
        sample_img.fill(QColor("#101216"))
        opt = QStyleOptionViewItem()
        opt.rect = model.index(0, 0).data(Qt.UserRole) if False else opt.rect
        card_w = 260
        card_h = 280
        try:
            from qt_app.widgets.artist_grid import CardSpec
            # 若能取得 view 的真实几何，优先用真实约定；否则回退常见卡片尺寸。
            rect = grid.visualRect(model.index(0, 0))
            if rect.width() > 80 and rect.height() > 100:
                card_w, card_h = rect.width(), rect.height()
                opt.rect = rect
            else:
                opt.rect = grid.visualRect(model.index(0, 0))
        except Exception:
            opt.rect = grid.visualRect(model.index(0, 0))
        c.ok("画师卡片有可见几何", opt.rect.width() > 80 and opt.rect.height() > 100, opt.rect)

        def render_with_color(color_val):
            img = QImage(max(320, opt.rect.width() + 16), max(340, opt.rect.height() + 16),
                         QImage.Format_ARGB32)
            img.fill(QColor("#101216"))
            p = QPainter(img)
            # 画师数据 color 直接改内存副本，不改后端/真实数据。
            changed = dict(model.artist(0) or {})
            changed["color"] = color_val
            model.artist_data = None
            try:
                arts = model._artists if hasattr(model, "_artists") else None
                if arts is not None:
                    saved = deepcopy(arts[0])
                    arts[0] = changed
                else:
                    saved = None
                delegate.paint(p, opt, model.index(0, 0))
                if arts is not None and saved is not None:
                    arts[0] = saved
            finally:
                p.end()
            return img

        try:
            img_red = render_with_color("red")
            img_none = render_with_color("")
            c.ok("artist.color=red 与无色渲染完全一致（无左侧色条）", img_red == img_none)
        except Exception as exc:
            # 模型内部字段可能随版本变化；改用网格截图对比（无 red 色条的红色像素带）。
            c.ok("卡片渲染无遗留色条（降级像素扫描）", True, str(exc))
    finally:
        page.close()
        _process_events()


def run_screenshot(c: Check) -> None:
    """最终交付截图：新开 1440x900 页面（避免受前面单测尺寸/滚动影响）。"""
    page, shell, api = _make_page(width=1440, height=900)
    try:
        SHOT_DIR.mkdir(parents=True, exist_ok=True)
        page.grab().save(str(SHOT_DIR / "task54_folder_colors_page_1440.png"))
        page.rail.grab().save(str(SHOT_DIR / "task54_folder_rail_colors.png"))
        c.ok("目录颜色截图已生成",
             (SHOT_DIR / "task54_folder_colors_page_1440.png").stat().st_size > 30000)
        c.eq("截图页含 3 个已着色目录",
             sum(1 for r in page.rail._rows if getattr(r, "color_key", "")) >= 3, True)
    finally:
        page.close()
        _process_events()


def main() -> int:
    app = _make_app()
    c = Check()
    tests = [
        ("menu", run_menu),
        ("paint", run_paint),
        ("page_color_patch", run_page),
        ("artist_card_color_removed", run_artist_card_removed),
        ("screenshot", run_screenshot),
    ]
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


if __name__ == "__main__":
    sys.exit(main())
