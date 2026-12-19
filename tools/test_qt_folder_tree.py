# -*- coding: utf-8 -*-
"""Task-40 offscreen tests: folder tree rename / reorder / sub-folder scope.

Fake API only (no network, no real data/Eagle writes).  The in-memory PATCH
implementation mirrors the approved /api/folders/<id> contract:
name / parent_id / order, validation codes, 0..n-1 normalisation.

Run from repo root:
    QT_QPA_PLATFORM=offscreen QT_QPA_FONTDIR=C:/Windows/Fonts \
        python -X utf8 tools/test_qt_folder_tree.py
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

from PyQt5.QtCore import QByteArray, QMimeData, QPoint, QSettings, Qt
from PyQt5.QtGui import QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent, QDropEvent
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QInputDialog, QMenu

from test_qt_artist_dialog import Check, _process_events
from test_qt_folder_tree_new_round import FolderFakeAPI, _folder_rows, _make_app, _rows_by_name
from test_qt_taxonomy import FakeTaxShell, pump

from qt_app.api import ApiError
from qt_app.pages.artists_page import ArtistsPage
from qt_app.widgets.folder_rail import KIND_FOLDER, MAX_FOLDER_DEPTH, MIME_FOLDER, FolderRail

# The two-argument QSettings("ArtistCollector", "QtApp") uses the Windows
# registry even after setDefaultFormat(IniFormat), so snapshot the real store
# and restore it in finally instead of relying on a temporary INI path.
def _snapshot_settings() -> dict:
    s = QSettings("ArtistCollector", "QtApp")
    return {k: s.value(k) for k in s.allKeys()}


def _restore_settings(snapshot: dict) -> None:
    s = QSettings("ArtistCollector", "QtApp")
    for key in list(s.allKeys()):
        if key not in snapshot:
            s.remove(key)
    for key, value in snapshot.items():
        s.setValue(key, value)
    s.sync()

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

SHOT_DIR = ROOT / "app" / "screenshots" / "qt" / "task40"
_APP = None
KIND_ALL = "all"
KIND_FAVORITE = "favorite"


def QTest_wait(ms=30):
    QTest.qWait(ms)
    _process_events()


def _tree_task40():
    def node(fid, name, parent="", depth=1, children=None, order=0):
        return {"id": fid, "name": name, "parent_id": parent, "depth": depth,
                "order": order, "children": children or []}
    return [
        node("f1", "人物画师", "", 1, [
            node("f2", "插画师", "f1", 2, [node("f3", "日系厚涂", "f2", 3, [], 0)], 0),
        ], 0),
        node("f4", "场景画师", "", 1, [node("f5", "背景", "f4", 2, [], 0)], 1),
        node("f6", "空收藏", "", 1, [], 2),
    ]


def _flatten(nodes, out=None):
    out = [] if out is None else out
    for n in nodes or []:
        out.append({k: v for k, v in n.items() if k != "children"})
        _flatten(n.get("children") or [], out)
    return out


def _artists_task40():
    def a(aid, name, fid, fav=False, tw=False):
        return {"id": aid, "name": name, "platform": "twitter" if tw else "pixiv",
                "main_tag": "插画师", "sub_tags": [], "style_tags": [],
                "folder_id": fid, "avatar": "", "work_count": 6, "preview_count": 0,
                "crawler_active": False, "crawler_count": 0, "is_favorite": fav,
                "is_pinned": False, "stats": {"followers": 100, "works": 6}}
    return [
        a("a1", "墨白", "f1"), a("a2", "青禾", "f2"), a("a3", "晚风", "f3"),
        a("a4", "远山", "f4"), a("a5", "近景", "f5"), a("a6", "未归类", ""),
        a("a7", "收藏画师", "f2", fav=True, tw=True),
    ]


class Task40FakeAPI(FolderFakeAPI):
    """Mutable folder tree + contract-checked PATCH /api/folders/<id>."""

    def __init__(self):
        super().__init__()
        self.tree = _tree_task40()
        self._paged = _artists_task40()
        self.folder_patches = []
        self.patch_error = None

    def folders(self):
        self._rec("get", "/api/folders")
        return {"ok": True, "folders": _flatten(self.tree), "tree": deepcopy(self.tree),
                "max_depth": MAX_FOLDER_DEPTH}

    def _find(self, nodes, fid, parent_id=""):
        for i, n in enumerate(nodes):
            if n["id"] == fid:
                return nodes, i, n, parent_id
            hit = self._find(n.get("children") or [], fid, n["id"])
            if hit is not None:
                return hit
        return None

    def _siblings(self, parent_id):
        if not parent_id:
            return self.tree
        hit = self._find(self.tree, parent_id)
        if hit is None:
            raise ApiError("父收藏夹不存在。", 400, "parent_not_found")
        return hit[2].setdefault("children", [])

    def _subtree_depth(self, node):
        kids = node.get("children") or []
        return 1 + (max(self._subtree_depth(k) for k in kids) if kids else 0)

    def _renumber_all(self, nodes, parent_id="", depth=1):
        for i, n in enumerate(nodes):
            n["parent_id"] = parent_id
            n["depth"] = depth
            n["order"] = i
            self._renumber_all(n.get("children") or [], n["id"], depth + 1)

    def patch(self, path, body=None, timeout=None):
        if not str(path).startswith("/api/folders/"):
            return super().patch(path, body, timeout)
        self._rec("patch", path, body)
        body = deepcopy(body or {})
        self.folder_patches.append((path, deepcopy(body)))
        if self.patch_error is not None:
            exc, self.patch_error = self.patch_error, None
            raise exc
        fid = str(path).split("/api/folders/", 1)[1].strip("/")
        hit = self._find(self.tree, fid)
        if hit is None:
            raise ApiError("收藏夹不存在。", 404, "folder_not_found")
        old_sibs, old_idx, node, old_parent = hit
        new_parent = old_parent
        if "parent_id" in body:
            new_parent = "" if body.get("parent_id") is None else str(body.get("parent_id"))
        parent_changed = new_parent != old_parent
        if body.get("name") is not None:
            name = str(body.get("name") or "").strip()
            if not name or len(name) > 30:
                raise ApiError("收藏夹名称不合法。", 400, "invalid_folder_name")
            dest_sibs = self._siblings(new_parent) if parent_changed else old_sibs
            if any(s is not node and s.get("name", "").strip().casefold() == name.casefold()
                   for s in dest_sibs):
                raise ApiError("同级已存在同名收藏夹。", 409, "folder_exists")
            node["name"] = name
        if parent_changed:
            if new_parent:
                target = self._find(self.tree, new_parent)
                if target is None:
                    raise ApiError("父收藏夹不存在。", 400, "parent_not_found")
                if new_parent == fid or self._find(node.get("children") or [], new_parent) is not None:
                    raise ApiError("不能移动到自身或子收藏夹下。", 400, "invalid_parent_id")
                target_depth = int(target[2].get("depth", 1)) + 1
            else:
                target_depth = 1
            if target_depth + self._subtree_depth(node) - 1 > MAX_FOLDER_DEPTH:
                raise ApiError("收藏夹最多 3 级。", 400, "folder_too_deep")
            target_sibs = self._siblings(new_parent)
            if any(s.get("name", "").strip().casefold() == node.get("name", "").strip().casefold()
                   for s in target_sibs):
                raise ApiError("同级已存在同名收藏夹。", 409, "folder_exists")
            old_sibs.remove(node)
            if "order" in body:
                order = body.get("order")
                if isinstance(order, bool) or not isinstance(order, int) or order < 0:
                    raise ApiError("排序值不合法。", 400, "invalid_order")
                idx = min(order, len(target_sibs))
            else:
                idx = len(target_sibs)
            target_sibs.insert(idx, node)
        elif "order" in body:
            order = body.get("order")
            if isinstance(order, bool) or not isinstance(order, int) or order < 0:
                raise ApiError("排序值不合法。", 400, "invalid_order")
            old_sibs.pop(old_idx)
            old_sibs.insert(min(order, len(old_sibs)), node)
        self._renumber_all(self.tree)
        out = self._find(self.tree, fid)
        folder = {k: v for k, v in out[2].items() if k != "children"}
        return {"ok": True, "message": "已更新收藏夹「%s」。" % node.get("name", ""),
                "folder": folder, "folders": _flatten(self.tree),
                "tree": deepcopy(self.tree), "max_depth": MAX_FOLDER_DEPTH}


def _make_page(api=None, width=1440, height=900):
    api = api or Task40FakeAPI()
    shell = FakeTaxShell(api)
    page = ArtistsPage(shell)
    page.resize(width, height)
    page.show()
    page.on_show()
    pump(shell, page, ms=25, rounds=8)
    return page, shell, api


def _mime(fid):
    m = QMimeData()
    m.setData(MIME_FOLDER, QByteArray(fid.encode("utf-8")))
    return m


def _drag_events(widget, fid, y, leave=False):
    """Send real Qt drag enter/move/drop events carrying application/x-folder-id."""
    mime = _mime(fid)
    pos = QPoint(40, int(y))
    QApplication.sendEvent(widget, QDragEnterEvent(pos, Qt.MoveAction, mime, Qt.LeftButton, Qt.NoModifier))
    QApplication.sendEvent(widget, QDragMoveEvent(pos, Qt.MoveAction, mime, Qt.LeftButton, Qt.NoModifier))
    QTest_wait(35)
    if leave:
        QApplication.sendEvent(widget, QDragLeaveEvent())
        return None
    ev = QDropEvent(pos, Qt.MoveAction, mime, Qt.LeftButton, Qt.NoModifier)
    QApplication.sendEvent(widget, ev)
    return ev


def _row(page, name):
    return _rows_by_name(page.rail).get(name)


def _begin_inline(page, name, text=None):
    row = _row(page, name)
    if row is None:
        return None
    QTest_wait(30)
    pos = QPoint(130, max(8, row.height() // 2))
    QTest.mouseDClick(row, Qt.LeftButton, Qt.NoModifier, pos)
    QTest_wait(70)
    edit = getattr(row, "rename_edit", None)
    if edit is not None and text is not None:
        edit.setText(text)
        QTest_wait(20)
    return row


def run_rail_unit(c: Check) -> None:
    """Indent geometry / drop-zone resolution / inline editor basics (pure rail)."""
    rail = FolderRail()
    rail.resize(268, 640)
    rail.show()
    QTest_wait(80)
    rail.set_data(_artists_task40(), {"tree": _tree_task40(), "max_depth": MAX_FOLDER_DEPTH})
    QTest_wait(80)
    rows = _rows_by_name(rail)
    c.eq("task40 tree rows", sorted(rows.keys()), ["人物画师", "场景画师", "插画师", "日系厚涂", "空收藏", "背景"])
    r1, r2, r3 = rows["人物画师"], rows["插画师"], rows["日系厚涂"]
    c.eq("row depths 0/1/2", (r1.depth, r2.depth, r3.depth), (0, 1, 2))
    c.eq("chevron x indents at levels 0/1/2 (18px each)", (r1._chevron_rect().x(), r2._chevron_rect().x(), r3._chevron_rect().x()),
         (8, 26, 44))
    c.ok("indent difference is 18px per level", r2._chevron_rect().x() - r1._chevron_rect().x() == 18
         and r3._chevron_rect().x() - r2._chevron_rect().x() == 18)
    c.ok("row content still inside 268px rail", r3._icon_rect().right() < r3.width())
    c.ok("rail bottom root-add button exists and visible", rail._root_add_btn.isVisible()
         and "顶级" in rail._root_add_btn.text(), rail._root_add_btn.text())
    c.eq("add button stays header + 新建", rail._add_btn.text(), "＋ 新建")
    c.eq("drop zone top = before", r1.drop_zone_for_y(2), "before")
    c.eq("drop zone middle = inside", r1.drop_zone_for_y(r1.height() // 2), "inside")
    c.eq("drop zone bottom = after", r1.drop_zone_for_y(r1.height() - 2), "after")
    c.eq("inside f4 -> (f4, order 1)", rail.resolve_folder_drop("f2", rows["场景画师"], "inside"), ("f4", 1))
    c.eq("f6 before f1 -> (root, 0)", rail.resolve_folder_drop("f6", rows["人物画师"], "before"), ("", 0))
    c.eq("f1 before f4 -> (root, 0)", rail.resolve_folder_drop("f1", rows["场景画师"], "before"), ("", 0))
    c.eq("f6 after f4 -> (root, 2)", rail.resolve_folder_drop("f6", rows["场景画师"], "after"), ("", 2))
    c.ok("cannot drop f1 onto itself or f2/f3", rail.resolve_folder_drop("f1", rows["人物画师"], "inside") is None
         and rail.resolve_folder_drop("f1", rows["插画师"], "inside") is None
         and rail.resolve_folder_drop("f1", rows["日系厚涂"], "inside") is None)
    c.ok("cannot drop f1 inside f4 (subtree would reach level 4)",
         rail.resolve_folder_drop("f1", rows["场景画师"], "inside") is None)
    c.ok("can_move_folder respects validation", rail.can_move_folder("f2", "f4")
         and not rail.can_move_folder("f1", "f4") and not rail.can_move_folder("f1", "f2")
         and not rail.can_move_folder("f1", "f1"))
    mime_keep = _mime("f6")
    QApplication.sendEvent(r1, QDragEnterEvent(QPoint(100, 2), Qt.MoveAction, mime_keep, Qt.LeftButton, Qt.NoModifier))
    c.eq("drag enter top sets before indicator", r1._folder_drop_zone, "before")
    QApplication.sendEvent(r1, QDragLeaveEvent())
    QTest_wait(20)
    c.ok("drag leave clears row indicator", not r1._folder_drop_zone, r1._folder_drop_zone)
    mime_keep = _mime("f1")
    QApplication.sendEvent(rows["人物画师"], QDragEnterEvent(
        QPoint(100, 16), Qt.MoveAction, mime_keep, Qt.LeftButton, Qt.NoModifier))
    c.ok("invalid drag (self) leaves no indicator", not rows["人物画师"]._folder_drop_zone, rows["人物画师"]._folder_drop_zone)

    rail._drop_hint.show()
    emitted = []
    rail.folderMoveRequested.connect(lambda a, b, o: emitted.append((a, b, o)))
    vp = rail._scroll.viewport()
    mime_keep = _mime("f4")
    QApplication.sendEvent(vp, QDragEnterEvent(QPoint(80, 200), Qt.MoveAction, mime_keep, Qt.LeftButton, Qt.NoModifier))
    c.ok("root drag enters: root hover + hint visible", rail._root_drop_hover and rail._drop_hint.isVisible())
    c.ok("root hint explains drop target", "顶层末尾" in rail._drop_hint.text(), rail._drop_hint.text())
    QApplication.sendEvent(vp, QDragLeaveEvent())
    QTest_wait(20)
    c.ok("root drag leave clears hint state", not rail._root_drop_hover and not rail._drop_hint.isVisible())
    QApplication.sendEvent(vp, QDragEnterEvent(QPoint(80, 200), Qt.MoveAction, mime_keep, Qt.LeftButton, Qt.NoModifier))
    QApplication.sendEvent(vp, QDropEvent(QPoint(80, 200), Qt.MoveAction, mime_keep, Qt.LeftButton, Qt.NoModifier))
    QTest_wait(30)
    c.eq("root drop emits move to root end", emitted, [("f4", "", 2)])
    c.ok("root drop clears root hover/hint", not rail._root_drop_hover and not rail._drop_hint.isVisible())
    rail.close()
    _process_events()


def run_scope(c: Check) -> None:
    """D) 包含子文件夹 switch: default ON; OFF only direct; toolbar summary/count/empty state."""
    page, shell, api = _make_page()
    try:
        cb = page._include_sub_cb
        c.ok("scope checkbox exists, defaults ON", cb is not None and cb.isChecked())
        c.eq("scope checkbox label", cb.text(), "包含子文件夹收藏")
        c.ok("empty-state/scope hint exists", getattr(page, "_scope_hint", None) is not None)
        c.ok("scope checkbox visible in toolbar area", cb.isVisible())
        grid = page.grid
        page.rail.select(KIND_FOLDER, "f1", emit=True)
        QTest_wait(40)
        c.eq("f1 ON includes descendants: a1,a2,a3,a7", sorted(a["id"] for a in grid.artists()), ["a1", "a2", "a3", "a7"])
        c.ok("ON count label says contains subfolders", "含子文件夹" in page._count_label.text()
             and "当前显示 4 位" in page._count_label.text(), page._count_label.text())
        c.ok("ON scope hint says includes descendants", "包含子文件夹收藏" in page._scope_hint.text(), page._scope_hint.text())
        page.resize(960, 760)
        QTest_wait(120)
        SHOT_DIR.mkdir(parents=True, exist_ok=True)
        out = SHOT_DIR / "rail_tree_indent_scope_on_960.png"
        img = page.grab()
        c.ok("960px page screenshot saved", img.save(str(out)) and out.stat().st_size > 3000, out.stat().st_size)
        print("  SHOT %s %dx%d %d bytes" % (out, img.width(), img.height(), out.stat().st_size))
        c.ok("rail fits inside 960 window (no horizontal overflow)", page.rail.geometry().right() <= page.width()
             and cb.geometry().right() <= page.width(), (page.rail.geometry(), cb.geometry()))
        cb.setChecked(False)
        QTest_wait(50)
        c.eq("f1 OFF only direct artists: a1", sorted(a["id"] for a in grid.artists()), ["a1"])
        c.ok("OFF count label says excludes subfolders", "不含子文件夹" in page._count_label.text()
             and "当前显示 1 位" in page._count_label.text(), page._count_label.text())
        c.ok("OFF scope hint says current folder only", "仅当前文件夹" in page._scope_hint.text(), page._scope_hint.text())
        c.ok("rail remains selected on f1", page.rail.selected() == (KIND_FOLDER, "f1"), page.rail.selected())
        # Per-folder memory (task-45): switching to f2 restores f2's own state
        # (default ON) instead of inheriting f1's OFF toggle.
        page.rail.select(KIND_FOLDER, "f2", emit=True)
        QTest_wait(40)
        c.ok("f2 has independent remembered state (default ON)", cb.isChecked(),
             (cb.isChecked(), page._include_memory))
        c.eq("f2 ON includes f3 child by default", sorted(a["id"] for a in grid.artists()), ["a2", "a3", "a7"])
        cb.setChecked(False)
        QTest_wait(50)
        c.eq("f2 OFF direct artists: a2,a7", sorted(a["id"] for a in grid.artists()), ["a2", "a7"])
        page.rail.select(KIND_FOLDER, "f1", emit=True)
        QTest_wait(40)
        c.ok("f1 remembers OFF when returning from f2", not cb.isChecked(), (cb.isChecked(), page._include_memory))
        c.eq("f1 remembered OFF shows only a1", sorted(a["id"] for a in grid.artists()), ["a1"])
        page.rail.select(KIND_FOLDER, "f2", emit=True)
        QTest_wait(40)
        c.ok("f2 remembers OFF when returning from f1", not cb.isChecked(), (cb.isChecked(), page._include_memory))
        c.eq("f2 remembered OFF shows direct a2,a7", sorted(a["id"] for a in grid.artists()), ["a2", "a7"])
        cb.setChecked(True)
        QTest_wait(50)
        c.eq("f2 ON includes f3 child: a2,a3,a7", sorted(a["id"] for a in grid.artists()), ["a2", "a3", "a7"])
        page.rail.select(KIND_FOLDER, "f4", emit=True)
        QTest_wait(40)
        cb.setChecked(False)
        QTest_wait(50)
        c.eq("f4 OFF only direct: a4", sorted(a["id"] for a in grid.artists()), ["a4"])
        page.rail.select(KIND_FOLDER, "f5", emit=True)
        QTest_wait(40)
        cb.setChecked(False)
        QTest_wait(50)
        c.eq("f5 leaf shows its artist with OFF", sorted(a["id"] for a in grid.artists()), ["a5"])
        page.rail.select(KIND_FOLDER, "f6", emit=True)
        QTest_wait(40)
        cb.setChecked(False)
        QTest_wait(50)
        c.eq("empty leaf f6 OFF shows no artists", len(grid.artists()), 0)
        c.ok("empty count label has OFF suffix & zero", "当前显示 0 位" in page._count_label.text()
             and "不含子文件夹" in page._count_label.text(), page._count_label.text())
        # Also verify empty state text contains the scope explanation (stack current widget labels).
        from PyQt5.QtWidgets import QLabel
        empty_texts = " ".join(lab.text() for lab in page._stack.currentWidget().findChildren(QLabel) if lab.text())
        c.ok("empty state detail explains OFF scope", "仅当前文件夹" in empty_texts and "不含子文件夹" in empty_texts, empty_texts)
        cb.setChecked(True)
        page.rail.select(KIND_FAVORITE, "", emit=True)
        QTest_wait(40)
        c.eq("favourite filter unaffected (a7)", sorted(a["id"] for a in grid.artists()), ["a7"])
        page.rail.select(KIND_ALL, "", emit=True)
        QTest_wait(40)
        c.eq("all filter returns all 7 artists", len(grid.artists()), 7)
        c.ok("ON restores scope hint default when not folder filter", "一并显示子菜单收藏" in page._scope_hint.text(),
             page._scope_hint.text())
        c.ok("page no callback errors in scope test", not shell.callback_errors, shell.callback_errors[:1])
    finally:
        page.close()
        _process_events()


def run_page_rename(c: Check) -> None:
    """B) double-click inline rename: Enter save, Esc cancel, blur save, validation, no new window."""
    page, shell, api = _make_page()
    try:
        row = _begin_inline(page, "人物画师")
        c.ok("double-click starts in-place editor", row is not None and getattr(row, "rename_edit", None) is not None,
             getattr(row, "rename_edit", None))
        edit = row.rename_edit
        c.ok("inline editor has no separate top-level window", edit is not None and edit.isVisible()
             and edit.parent() is not None and edit.window() is page, (edit.window() if edit else None))
        c.ok("inline editor prefilled with current name", edit.text() == "人物画师", edit.text())
        edit.setText("人物画师·改")
        QTest_wait(20)
        c.eq("inline editor objectName for visual QA", edit.objectName(), "railRenameEdit")
        SHOT_DIR.mkdir(parents=True, exist_ok=True)
        out = SHOT_DIR / "rail_inline_rename_editing.png"
        img = row.grab()
        c.ok("inline rename screenshot saved", img.save(str(out)) and out.stat().st_size > 1000, out.stat().st_size)
        QTest.keyClick(edit, Qt.Key_Return)
        pump(shell, page, ms=25, rounds=7)
        c.eq("Enter PATCHes name", api.folder_patches, [("/api/folders/f1", {"name": "人物画师·改"})])
        c.ok("row shows renamed label", _row(page, "人物画师·改") is not None and _row(page, "人物画师") is None)
        c.ok("rename success toast", any("已重命名" in t or "已更新收藏夹" in t or "人物画师·改" in t
                                          for t, _k, _m in shell.toasts), shell.toasts[-2:])

        n = len(api.folder_patches)
        row = _begin_inline(page, "人物画师·改", "不应保存")
        c.ok("second edit opens inline", row is not None and row.rename_edit is not None)
        QTest.keyClick(row.rename_edit, Qt.Key_Escape)
        QTest_wait(80)
        c.eq("Esc sends no PATCH", len(api.folder_patches), n)
        c.ok("Esc closes inline editor", getattr(row, "rename_edit", None) is None or not row.rename_edit.isVisible())
        c.ok("Esc keeps original name", _row(page, "人物画师·改") is not None and _row(page, "不应保存") is None)

        row = _begin_inline(page, "人物画师·改", "焦点保存")
        edit = row.rename_edit
        page._include_sub_cb.setFocus()
        QTest_wait(60)
        pump(shell, page, ms=25, rounds=7)
        c.eq("blur commits name once", api.folder_patches[n:], [("/api/folders/f1", {"name": "焦点保存"})])
        c.ok("after blur row renamed", _row(page, "焦点保存") is not None)

        n = len(api.folder_patches)
        row = _begin_inline(page, "焦点保存", "   ")
        QTest.keyClick(row.rename_edit, Qt.Key_Return)
        pump(shell, page, ms=25, rounds=5)
        c.eq("empty inline rename sends no PATCH", len(api.folder_patches), n)
        c.ok("empty inline rename warns", any("不能为空" in t and k == "warn" for t, k, _m in shell.toasts), shell.toasts[-2:])
        c.ok("empty rename keeps old label", _row(page, "焦点保存") is not None)

        n = len(api.folder_patches)
        row = _begin_inline(page, "插画师", "插画师")
        QTest.keyClick(row.rename_edit, Qt.Key_Return)
        QTest_wait(70)
        c.eq("unchanged name sends no PATCH", len(api.folder_patches), n)
        c.ok("unchanged row remains", _row(page, "插画师") is not None)

        n = len(api.folder_patches)
        row = _begin_inline(page, "焦点保存", "场景画师")
        c.ok("duplicate edit opens inline", row is not None and row.rename_edit is not None)
        QTest.keyClick(row.rename_edit, Qt.Key_Return)
        QTest_wait(70)
        c.eq("duplicate sibling sends no PATCH", len(api.folder_patches), n)
        c.ok("duplicate sibling warns before request", any("同名收藏夹" in t and k == "warn" for t, k, _m in shell.toasts),
             shell.toasts[-2:])
        c.ok("duplicate keeps previous label", _row(page, "焦点保存") is not None and _row(page, "场景画师") is not None)

        n = len(api.folder_patches)
        api.patch_error = ApiError("同级已存在同名收藏夹。", 409, "folder_exists", {})
        row = _begin_inline(page, "焦点保存", "后端冲突")
        QTest.keyClick(row.rename_edit, Qt.Key_Return)
        pump(shell, page, ms=25, rounds=7)
        c.eq("backend rename error still PATCH attempted once", len(api.folder_patches), n + 1)
        c.ok("backend error surfaces error toast", any("重命名失败" in t and k == "error" for t, k, _m in shell.toasts), shell.toasts[-2:])
        c.ok("backend error keeps old label (not optimistic)", _row(page, "焦点保存") is not None and _row(page, "后端冲突") is None)

        orig_exec = QMenu.exec_
        started = []

        def fake_exec(menu, *args, **kwargs):
            for act in menu.actions():
                if act.text() == "重命名":
                    started.append(True)
                    return act
            return None
        QMenu.exec_ = fake_exec
        try:
            target = _row(page, "场景画师")
            target._on_context_menu(QPoint(40, 16))
            QTest_wait(60)
            c.ok("right-click 重命名 starts inline editor", _row(page, "场景画师").rename_edit is not None
                 and _row(page, "场景画师").rename_edit.isVisible())
            QTest.keyClick(_row(page, "场景画师").rename_edit, Qt.Key_Escape)
            QTest_wait(40)
        finally:
            QMenu.exec_ = orig_exec
        c.ok("no callback errors in rename test", not shell.callback_errors, shell.callback_errors[:1])
    finally:
        page.close()
        _process_events()


def run_page_drag(c: Check) -> None:
    """C) drag/drop: move inside, reorder before/after, root drop, invalid targets, indicator, PATCH body."""
    page, shell, api = _make_page(width=1440, height=900)
    try:
        c.ok("all 6 folders loaded", len(_folder_rows(page.rail)) == 6)
        r_f1 = _row(page, "人物画师")
        _drag_events(r_f1, "f6", 2, leave=True)
        QTest_wait(30)
        c.ok("drag leave clears row indicator", not r_f1._folder_drop_zone, r_f1._folder_drop_zone)
        # leave=True sends DragLeave; verify cleared, then send enter + drop without leave for res reorder.
        r_f1 = _row(page, "人物画师")
        mime = _mime("f6")
        pos = QPoint(40, 2)
        QApplication.sendEvent(r_f1, QDragEnterEvent(pos, Qt.MoveAction, mime, Qt.LeftButton, Qt.NoModifier))
        QApplication.sendEvent(r_f1, QDragMoveEvent(pos, Qt.MoveAction, mime, Qt.LeftButton, Qt.NoModifier))
        QTest_wait(30)
        c.eq("hover before target shows before indicator", r_f1._folder_drop_zone, "before")
        QApplication.sendEvent(r_f1, QDropEvent(pos, Qt.MoveAction, mime, Qt.LeftButton, Qt.NoModifier))
        pump(shell, page, ms=25, rounds=8)
        c.eq("reorder root PATCH body", api.folder_patches[-1], ("/api/folders/f6", {"parent_id": "", "order": 0}))
        roots_after = [r.label for r in _folder_rows(page.rail) if r.depth == 0]
        c.eq("空收藏 moved before 人物画师", roots_after, ["空收藏", "人物画师", "场景画师"])
        c.ok("reorder success toast", any("移动收藏夹" in t or "已更新收藏夹" in t for t, _k, _m in shell.toasts), shell.toasts[-2:])

        target = _row(page, "场景画师")
        mime = _mime("f2")
        pos = QPoint(40, target.height() // 2)
        QApplication.sendEvent(target, QDragEnterEvent(pos, Qt.MoveAction, mime, Qt.LeftButton, Qt.NoModifier))
        QApplication.sendEvent(target, QDragMoveEvent(pos, Qt.MoveAction, mime, Qt.LeftButton, Qt.NoModifier))
        QTest_wait(40)
        c.eq("hover inside target shows inside indicator", target._folder_drop_zone, "inside")
        SHOT_DIR.mkdir(parents=True, exist_ok=True)
        out = SHOT_DIR / "rail_drop_inside_indicator.png"
        img = page.grab()
        c.ok("inside-indicator page screenshot saved", img.save(str(out)) and out.stat().st_size > 2000, out.stat().st_size)
        print("  SHOT %s %dx%d %d bytes" % (out, img.width(), img.height(), out.stat().st_size))
        QApplication.sendEvent(target, QDropEvent(pos, Qt.MoveAction, mime, Qt.LeftButton, Qt.NoModifier))
        pump(shell, page, ms=25, rounds=8)
        c.eq("reattach subtree PATCH body", api.folder_patches[-1], ("/api/folders/f2", {"parent_id": "f4", "order": 1}))
        rows = _rows_by_name(page.rail)
        c.ok("插画师 now visible under 场景画师 at depth 1; 日系厚涂 depth 2",
             rows.get("插画师") is not None and rows["插画师"].depth == 1
             and rows.get("日系厚涂") is not None and rows["日系厚涂"].depth == 2,
             [(r.label, r.depth) for r in _folder_rows(page.rail)])
        c.ok("target folder auto-expanded after drop", "f4" not in page.rail._collapsed, page.rail._collapsed)
        c.ok("moved folder not left at old position", [r.label for r in _folder_rows(page.rail)].count("插画师") == 1)

        r_bg = _row(page, "背景")
        r_ic = _row(page, "插画师")
        c.ok("背景 and 插画师 are siblings under 场景画师", r_bg.depth == 1 and r_ic.depth == 1)
        mime = _mime("f5")
        pos = QPoint(40, 2)
        QApplication.sendEvent(r_ic, QDragEnterEvent(pos, Qt.MoveAction, mime, Qt.LeftButton, Qt.NoModifier))
        QApplication.sendEvent(r_ic, QDropEvent(pos, Qt.MoveAction, mime, Qt.LeftButton, Qt.NoModifier))
        pump(shell, page, ms=25, rounds=8)
        c.eq("sibling reorder PATCH body (f5 before 插画师 -> index 0)", api.folder_patches[-1],
             ("/api/folders/f5", {"parent_id": "f4", "order": 0}))

        def fake_children(parent):
            if not parent:
                return [n["name"] for n in api.tree]
            hit = api._find(api.tree, parent)
            return [n["name"] for n in ((hit[2] if hit else {}).get("children") or [])]
        c.eq("f4 children order after sibling reorder", fake_children("f4"), ["背景", "插画师"])
        c.eq("fake subtree depths after reattach/reorder",
             [n["depth"] for n in _flatten(api.tree) if n["id"] in ("f4", "f5", "f2", "f3")],
             [1, 2, 2, 3])

        n = len(api.folder_patches)
        r_f1 = _row(page, "人物画师")
        _drag_events(r_f1, "f4", r_f1.height() // 2, leave=False)
        QTest_wait(50)
        c.eq("too-deep drop sends no PATCH", len(api.folder_patches), n)
        c.ok("too-deep hover has no indicator", not _row(page, "人物画师")._folder_drop_zone, _row(page, "人物画师")._folder_drop_zone)
        c.ok("too-deep blocked by can_move_folder", not page.rail.can_move_folder("f4", "f1"))

        n = len(api.folder_patches)
        target = _row(page, "日系厚涂")
        c.ok("descendant of f2 is visible", target is not None and target.depth == 2)
        _drag_events(target, "f2", target.height() // 2, leave=False)
        QTest_wait(50)
        c.eq("drop into own descendant sends no PATCH", len(api.folder_patches), n)
        c.ok("descendant drop hover has no indicator", not _row(page, "日系厚涂")._folder_drop_zone, _row(page, "日系厚涂")._folder_drop_zone)

        page.rail.select(KIND_FOLDER, "f3", emit=True)
        QTest_wait(50)
        c.eq("preselected deep folder filter", sorted(a["id"] for a in page.grid.artists()), ["a3"])
        vp = page.rail._scroll.viewport()
        mime = _mime("f4")
        pos = QPoint(80, 300)
        QApplication.sendEvent(vp, QDragEnterEvent(pos, Qt.MoveAction, mime, Qt.LeftButton, Qt.NoModifier))
        QTest_wait(40)
        c.ok("root hover hint visible before root drop", page.rail._root_drop_hover and page.rail._drop_hint.isVisible())
        out = SHOT_DIR / "rail_root_drop_hint.png"
        rimg = page.rail.grab()
        c.ok("root drop hint rail screenshot saved", rimg.save(str(out)) and out.stat().st_size > 1000, out.stat().st_size)
        QApplication.sendEvent(vp, QDropEvent(pos, Qt.MoveAction, mime, Qt.LeftButton, Qt.NoModifier))
        pump(shell, page, ms=25, rounds=8)
        c.eq("root drop PATCH body (场景画师 to root end)", api.folder_patches[-1], ("/api/folders/f4", {"parent_id": "", "order": 2}))
        c.eq("root order after root drop", [n["name"] for n in api.tree], ["空收藏", "人物画师", "场景画师"])
        c.ok("hint hidden after root drop", not page.rail._root_drop_hover and not page.rail._drop_hint.isVisible())
        c.ok("selection kept after moving ancestor (selected f3 moved with f4 subtree)",
             page.rail.selected() == (KIND_FOLDER, "f3"), page.rail.selected())
        c.eq("artist filter still shows f3 artist after moving its ancestor", sorted(a["id"] for a in page.grid.artists()), ["a3"])

        api.patch_error = ApiError("目标父级下已存在同名收藏夹。", 409, "folder_exists", {})
        n = len(api.folder_patches)
        target = _row(page, "空收藏")
        _drag_events(target, "f1", target.height() // 2, leave=False)
        pump(shell, page, ms=25, rounds=7)
        c.eq("error move attempted once", len(api.folder_patches), n + 1)
        c.ok("move error toast shown", any("移动收藏夹失败" in t and _k == "error" for t, _k, _m in shell.toasts), shell.toasts[-2:])

        got = []
        page.rail.artistDropped.connect(lambda a, f: got.append((a, f)))
        target = _row(page, "插画师")
        mime = QMimeData()
        mime.setData("application/x-artist-id", QByteArray(b"a1"))
        pos = QPoint(40, target.height() // 2)
        # 真实拖放会先 DragEnter / DragMove 再 Drop；只发 Drop 时 Qt 不会调用 dropEvent。
        QApplication.sendEvent(target, QDragEnterEvent(pos, Qt.MoveAction, mime, Qt.LeftButton, Qt.NoModifier))
        QApplication.sendEvent(target, QDragMoveEvent(pos, Qt.MoveAction, mime, Qt.LeftButton, Qt.NoModifier))
        QTest_wait(25)
        QApplication.sendEvent(target, QDropEvent(pos, Qt.MoveAction, mime, Qt.LeftButton, Qt.NoModifier))
        QTest_wait(40)
        c.eq("artist drop onto folder still emits artistDropped", got, [("a1", "f2")])

        page.rail.select(KIND_ALL, "", emit=True)
        page.resize(1440, 900)
        QTest_wait(120)
        out = SHOT_DIR / "artists_page_task40_1440.png"
        img = page.grab()
        c.ok("task40 1440 screenshot saved", img.save(str(out)) and out.stat().st_size > 3000, out.stat().st_size)
        print("  SHOT %s %dx%d %d bytes" % (out, img.width(), img.height(), out.stat().st_size))
        c.ok("page no callback errors in drag test", not shell.callback_errors, shell.callback_errors[:1])
    finally:
        page.close()
        _process_events()


def run_root_create(c: Check) -> None:
    """A) root ＋ / child ＋ regression plus front-end duplicate sibling precheck."""
    page, shell, api = _make_page()
    orig = QInputDialog.getText
    try:
        c.ok("root add button visible", page.rail._root_add_btn.isVisible() and page.rail._root_add_btn.isEnabled())
        QInputDialog.getText = staticmethod(lambda *a, **k: ("新大类", True))
        page.rail._root_add_btn.click()
        pump(shell, page, ms=25, rounds=8)
        c.eq("root ＋ POSTs name only", api.folder_posts[-1], {"name": "新大类"})
        c.ok("new root appears", _row(page, "新大类") is not None and _row(page, "新大类").depth == 0)
        n = len(api.folder_posts)
        QInputDialog.getText = staticmethod(lambda *a, **k: ("新大类", True))
        page.rail._root_add_btn.click()
        pump(shell, page, ms=25, rounds=6)
        c.eq("duplicate root name blocked immediately (no POST)", len(api.folder_posts), n)
        c.ok("duplicate root warns", any("同名收藏夹" in t and k == "warn" for t, k, _m in shell.toasts), shell.toasts[-2:])
        QInputDialog.getText = staticmethod(lambda *a, **k: ("插画师", True))
        rows = _rows_by_name(page.rail)
        rows["人物画师"].add_child_btn.click()
        pump(shell, page, ms=25, rounds=6)
        c.eq("duplicate child name blocked immediately (no POST)", len(api.folder_posts), n)
        c.ok("duplicate child warns", any("同名收藏夹" in t and k == "warn" for t, k, _m in shell.toasts), shell.toasts[-2:])
        c.ok("no callback errors in root create test", not shell.callback_errors, shell.callback_errors[:1])
    finally:
        QInputDialog.getText = orig
        page.close()
        _process_events()


def main() -> int:
    global _APP
    original_settings = _snapshot_settings()
    settings = QSettings("ArtistCollector", "QtApp")
    settings.remove("artists/includeSubfolders")
    settings.sync()
    _APP = _make_app()
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    c = Check()
    try:
        run_rail_unit(c)
        print("rail unit checks:", c.n, flush=True)
        run_scope(c)
        print("scope checks:", c.n, flush=True)
        run_page_rename(c)
        print("rename checks:", c.n, flush=True)
        run_page_drag(c)
        print("drag checks:", c.n, flush=True)
        run_root_create(c)
        print("root-create checks:", c.n, flush=True)
    except AssertionError as exc:
        print("\nTEST FAILURE:", exc)
        traceback.print_exc()
        print("RESULT pass=%d fail=1" % getattr(c, "n", 0))
        return 1
    except BaseException:
        traceback.print_exc()
        return 2
    finally:
        try:
            _restore_settings(original_settings)
        except Exception:
            pass
    print("RESULT pass=%d fail=0" % c.n)
    return 0


if __name__ == "__main__":
    sys.exit(main())
