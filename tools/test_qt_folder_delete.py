# -*- coding: utf-8 -*-
"""Task-45 offscreen tests: right-click delete folder / confirm / DELETE / refresh.

Fake in-memory API only (no network, no real data/Eagle writes). The fake DELETE
mirrors app/server.py delete_folder semantics: recursively remove the node and all
descendants, migrate artists in the removed subtree to the parent folder (or root =
unclassified), preserve favorite/pin, and return removed_ids + parent_id.

Run from repo root:
    QT_QPA_PLATFORM=offscreen QT_QPA_FONTDIR=C:/Windows/Fonts \
        python -X utf8 tools/test_qt_folder_delete.py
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
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QMenu, QMessageBox

from test_qt_artist_dialog import Check, _process_events
from test_qt_folder_tree_new_round import _make_app, _rows_by_name
from test_qt_taxonomy import FakeTaxAPI, FakeTaxShell, pump

from qt_app.api import ApiError
import qt_app.pages.artists_page as artists_page_mod
from qt_app.pages.artists_page import ArtistsPage
from qt_app.widgets.folder_rail import BUILTIN_ROOT_IDS, KIND_ALL, KIND_FOLDER, FolderRail

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

SHOT_DIR = ROOT / "app" / "screenshots" / "qt" / "task45"
MAX_DEPTH = 3


def _node(fid, name, parent="", depth=1, order=0, children=None):
    return {"id": fid, "name": name, "parent_id": parent, "depth": depth,
            "order": order, "children": children or []}


def _tree():
    return [
        _node("f_root_artist", "画师", "", 1, 0),
        _node("f_root_outfit", "穿搭", "", 1, 1),
        _node("f_root_coser", "Coser", "", 1, 2),
        _node("f_root_news", "游戏/资讯", "", 1, 3),
        _node("f_custom_root", "萝莉", "", 1, 4, [
            _node("f_child", "二次元", "f_custom_root", 2, 0, [
                _node("f_grand", "日系厚涂", "f_child", 3, 0),
            ]),
            _node("f_sibling", "Q版", "f_custom_root", 2, 1),
        ]),
    ]


def _artists():
    def a(aid, name, fid, fav=False, pin=False, tag="插画师", count=6):
        return {"id": aid, "name": name, "platform": "pixiv", "main_tag": tag,
                "sub_tags": [], "style_tags": [], "folder_id": fid, "avatar": "",
                "work_count": count, "preview_count": 0, "crawler_active": False,
                "crawler_count": 0, "is_favorite": fav, "is_pinned": pin,
                "stats": {"followers": 100, "works": count}}
    return [
        a("a1", "根画师", "f_custom_root", count=1),
        a("a2", "子夹画师", "f_child", count=2),
        a("a3", "厚涂画师", "f_grand", pin=True, count=3),
        a("a4", "厚涂二号", "f_grand", count=4),
        a("a5", "Q版画师", "f_sibling", count=5),
        a("a6", "人物根", "f_root_artist", count=6),
        a("a7", "未归类", "", count=7),
        a("a8", "子夹收藏", "f_child", fav=True, count=8),
    ]


def _flatten(nodes, out=None):
    out = [] if out is None else out
    for n in nodes or []:
        out.append({k: v for k, v in n.items() if k != "children"})
        _flatten(n.get("children") or [], out)
    return out


class DeleteFakeAPI(FakeTaxAPI):
    """Mutable folder tree + artists; DELETE contract mirrored from app/server.py."""

    def __init__(self, page_size=3):
        super().__init__()
        self.tree = _tree()
        self.artist_list = _artists()
        self.page_size = int(page_size)
        self.delete_calls = []
        self.delete_attempts = []
        self.delete_error = None
        self.artist_get_calls = 0

    # --- reads ---
    def folders(self):
        self._rec("get", "/api/folders")
        return {"ok": True, "folders": _flatten(self.tree), "tree": deepcopy(self.tree),
                "max_depth": MAX_DEPTH}

    def artists(self, **params):
        self._rec("get", "/api/artists", params or None)
        self.artist_get_calls += 1
        offset = int(params.get("offset") or 0)
        limit = int(params.get("limit") or 500)
        chunk = min(limit, self.page_size)
        batch = deepcopy(self.artist_list[offset:offset + chunk])
        return {"ok": True, "artists": batch, "total": len(self.artist_list)}

    # --- tree helpers ---
    @staticmethod
    def _find(nodes, fid):
        for n in nodes or []:
            if n.get("id") == fid:
                return n
            hit = DeleteFakeAPI._find(n.get("children") or [], fid)
            if hit is not None:
                return hit
        return None

    @staticmethod
    def _subtree_ids(node):
        ids = set()
        stack = [node]
        while stack:
            cur = stack.pop()
            ids.add(cur["id"])
            stack.extend(cur.get("children") or [])
        return ids

    def _remove(self, nodes, fid):
        for i, n in enumerate(nodes or []):
            if n.get("id") == fid:
                del nodes[i]
                return True
            if self._remove(n.get("children") or [], fid):
                return True
        return False

    # --- delete: same semantics as backend delete_folder ---
    def delete(self, path):
        self._rec("delete", path, None)
        fid = unquote(path[len("/api/folders/"):]) if path.startswith("/api/folders/") else ""
        self.delete_attempts.append(fid)
        if self.delete_error is not None:
            raise self.delete_error
        self.delete_calls.append(fid)
        node = self._find(self.tree, fid)
        if node is None:
            raise ApiError("文件夹不存在（id：%s）。" % fid, 404, "folder_not_found")
        removed_ids = self._subtree_ids(node)
        parent_id = str(node.get("parent_id") or "")
        self._remove(self.tree, fid)
        moved = 0
        for a in self.artist_list:
            if str(a.get("folder_id") or "") in removed_ids:
                a["folder_id"] = parent_id
                a["main_tag"] = "插画师" if parent_id else "未分类"
                moved += 1
        parent = self._find(self.tree, parent_id) if parent_id else None
        dest = "「%s」" % parent.get("name") if parent else "「未分类」"
        return {"ok": True, "message": "已删除收藏夹「%s」，%d 位画师已迁移到%s。" % (node.get("name"), moved, dest),
                "moved": moved, "removed": len(removed_ids), "removed_ids": list(removed_ids),
                "parent_id": parent_id, "folders": _flatten(self.tree),
                "tree": deepcopy(self.tree), "max_depth": MAX_DEPTH}


def _make_page(api=None, width=1440, height=900):
    # 每个用例独立从默认「包含子文件夹」= ON 开始，避免上一次运行/上一个用例
    # 写入的 QSettings 记忆污染用例（test_qt_folder_tree.py 也做同样的隔离）。
    try:
        _s = QSettings("ArtistCollector", "QtApp")
        _s.remove("artists/includeSubfolders")
        _s.sync()
    except Exception:
        pass
    api = api or DeleteFakeAPI()
    shell = FakeTaxShell(api)
    page = ArtistsPage(shell)
    page.resize(width, height)
    page.show()
    page.on_show()
    pump(shell, page, ms=25, rounds=10)
    return page, shell, api


def _any_row(page, name):
    """Find any rail row by label (folder or special: 全部画师/收藏/置顶/未分类)."""
    return next((r for r in page.rail._rows if r.label == name), None)


class _FakeButton:
    def __init__(self, text, role):
        self.text = text
        self.role = role


class _MsgBoxStub:
    """Collect QMessageBox text/buttons without showing a modal window."""

    Warning = QMessageBox.Warning
    DestructiveRole = QMessageBox.DestructiveRole
    RejectRole = QMessageBox.RejectRole
    last = None
    answer_text = "取消"

    def __init__(self, parent=None):
        self.parent = parent
        self.title = ""
        self.text = ""
        self.informative = ""
        self.icon = None
        self.buttons = []
        self.default_btn = None
        self.exec_called = False
        self.clicked = None

    def setIcon(self, icon):
        self.icon = icon

    def setWindowTitle(self, title):
        self.title = title

    def setText(self, text):
        self.text = text

    def setInformativeText(self, text):
        self.informative = text

    def addButton(self, text, role):
        b = _FakeButton(text, role)
        self.buttons.append(b)
        return b

    def setDefaultButton(self, btn):
        self.default_btn = btn

    def exec_(self):
        self.exec_called = True
        _MsgBoxStub.last = self
        self.clicked = next((b for b in self.buttons if b.text == _MsgBoxStub.answer_text), None)
        return 0

    def clickedButton(self):
        return self.clicked


def _call_real_confirm(page, info, answer="取消"):
    """Run the real _confirm_folder_delete with QMessageBox stubbed out."""
    orig = artists_page_mod.QMessageBox
    artists_page_mod.QMessageBox = _MsgBoxStub
    _MsgBoxStub.last = None
    _MsgBoxStub.answer_text = answer
    try:
        result = page._confirm_folder_delete(info)
    finally:
        artists_page_mod.QMessageBox = orig
    return result, _MsgBoxStub.last


def _open_row_menu(row, pick=None):
    """Call FolderRow._on_context_menu with QMenu.exec_ intercepted.

    Captures the offered actions; disabled actions can never be returned (as with
    a real QMenu, which does not trigger disabled QActions).
    """
    captured = {"actions": []}

    def fake_exec(menu, *args, **kwargs):
        for a in menu.actions():
            if a.isSeparator():
                continue
            captured["actions"].append((a.text(), a.isEnabled(), a.toolTip()))
        for a in menu.actions():
            if a.isSeparator() or not a.isEnabled():
                continue
            if pick is not None and a.text() == pick:
                return a
        return None

    orig = QMenu.exec_
    QMenu.exec_ = fake_exec
    try:
        row._on_context_menu(QPoint(60, max(10, row.height() // 2)))
    finally:
        QMenu.exec_ = orig
    return captured["actions"]


# ==========================================================================
# 1) Context menu per folder kind
# ==========================================================================
def run_menu(c: Check) -> None:
    rail = FolderRail()
    rail.resize(268, 700)
    rail.show()
    QTest.qWait(60)
    rail.set_data(_artists(), {"tree": _tree(), "max_depth": MAX_DEPTH})
    QTest.qWait(70)
    rows = _rows_by_name(rail)
    c.ok("all five roots + children rendered", all(n in rows for n in (
        "画师", "穿搭", "Coser", "游戏/资讯", "萝莉", "二次元", "日系厚涂", "Q版")), sorted(rows))

    # Built-in roots: rename/new-child still offered; delete entry exists but DISABLED.
    for root_name in ("画师", "穿搭", "游戏/资讯"):
        acts = _open_row_menu(rows[root_name], pick=None)
        texts = [t for t, _e, _tip in acts]
        c.ok("%s: rename + child + delete entries present" % root_name,
             "重命名" in texts and "新建子文件夹" in texts and "删除文件夹…" in texts, acts)
        delete = [x for x in acts if x[0] == "删除文件夹…"][0]
        c.ok("%s: delete action disabled (protected root)" % root_name, delete[1] is False, delete)
        c.contains("%s: disabled tooltip explains protection" % root_name, delete[2], "内置根文件夹不可删除")
        c.ok("%s: add-child stays enabled at root" % root_name,
             [x for x in acts if x[0] == "新建子文件夹"][0][1] is True)

    # Custom root: enabled, labelled 删除文件夹….
    acts = _open_row_menu(rows["萝莉"], pick=None)
    del_root = [x for x in acts if x[0].startswith("删除")][0]
    c.eq("custom root: delete enabled", del_root[1], True)
    c.eq("custom root: label is 删除文件夹…", del_root[0], "删除文件夹…")
    c.contains("custom root: tooltip explains subtree + migration", del_root[2], "子文件夹")
    c.contains("custom root: tooltip explains migration", del_root[2], "迁移到父文件夹")

    # Level-2 child: enabled, labelled 删除子文件夹….
    acts = _open_row_menu(rows["二次元"], pick=None)
    del_child = [x for x in acts if x[0].startswith("删除")][0]
    c.eq("child: delete enabled", del_child[1], True)
    c.eq("child: label is 删除子文件夹…", del_child[0], "删除子文件夹…")
    c.eq("child: add-child remains enabled (depth 2 < 3)",
         [x for x in acts if x[0] == "新建子文件夹"][0][1], True)

    # Level-3 grandchild: cannot add a child, but can delete its subtree.
    acts = _open_row_menu(rows["日系厚涂"], pick=None)
    c.eq("grandchild: add-child disabled at max depth",
         [x for x in acts if x[0] == "新建子文件夹"][0][1], False)
    c.eq("grandchild: delete label remains 删除子文件夹…",
         [x for x in acts if x[0].startswith("删除")][0][0], "删除子文件夹…")
    c.eq("grandchild: delete enabled", [x for x in acts if x[0].startswith("删除")][0][1], True)

    # Non-folder rows: no context menu at all.
    special = next(r for r in rail._rows if r.kind == KIND_ALL)
    c.eq("special filter rows have no context menu", _open_row_menu(special, pick=None), [])

    # Choosing delete on a child emits deleteRequested(folder_id) from rail.
    emitted = []
    rail.deleteRequested.connect(lambda fid: emitted.append(fid))
    _open_row_menu(rows["二次元"], pick="删除子文件夹…")
    c.eq("choosing delete emits deleteRequested with folder id", emitted, ["f_child"])
    # Choosing delete on a protected root does nothing (disabled -> never returned).
    _open_row_menu(rows["画师"], pick="删除文件夹…")
    c.eq("protected root cannot emit deleteRequested", emitted, ["f_child"])
    # Existing rename flow remains wired.
    _open_row_menu(rows["Q版"], pick="重命名")
    c.ok("choosing 重命名 still starts inline rename",
         rows["Q版"].rename_edit is not None and rows["Q版"].rename_edit.isVisible())
    QTest.keyClick(rows["Q版"].rename_edit, Qt.Key_Escape)
    QTest.qWait(50)
    rail.close()
    _process_events()


# ==========================================================================
# 2) Confirm dialog wording / destructive button / cancel + built-in guard
# ==========================================================================
def run_confirm(c: Check) -> None:
    page, shell, api = _make_page()
    try:
        info = {"id": "f_child", "name": "二次元", "parent_id": "f_custom_root",
                "parent_name": "萝莉", "child_count": 1, "artist_count": 4}
        result, box = _call_real_confirm(page, info, answer="取消")
        c.ok("dialog shown once", box is not None and box.exec_called)
        c.eq("cancel returns False", result, False)
        c.eq("child dialog title", box.title, "删除子文件夹")
        c.eq("child dialog heading names target", box.text, "确定要删除子文件夹「二次元」吗？")
        c.contains("informative explains recursion", box.informative, "递归删除「二次元」及其全部 1 个子文件夹")
        c.contains("informative says irreversible", box.informative, "不可恢复")
        c.contains("informative explains artist migration", box.informative, "其中的 4 位画师不会被删除")
        c.contains("informative names parent destination", box.informative, "父文件夹「萝莉」")
        c.contains("informative mentions favorite/pin kept", box.informative, "收藏与置顶状态保留")
        c.contains("informative says Eagle untouched", box.informative, "Eagle 中的文件夹或条目")
        c.contains("informative says artists untouched", box.informative, "不会删除画师档案、作品")
        c.eq("buttons: destructive + cancel", [b.text for b in box.buttons], ["删除子文件夹", "取消"])
        c.eq("destructive role on confirm", box.buttons[0].role, QMessageBox.DestructiveRole)
        c.eq("reject role on cancel", box.buttons[1].role, QMessageBox.RejectRole)
        c.eq("safe default is cancel", box.default_btn.text, "取消")

        result, box = _call_real_confirm(page, info, answer="删除子文件夹")
        c.eq("confirming returns True", result, True)

        # Leaf child: no recursion line, states there are no artists.
        info_leaf = {"id": "f_sibling", "name": "Q版", "parent_id": "f_custom_root",
                     "parent_name": "萝莉", "child_count": 0, "artist_count": 0}
        result, box = _call_real_confirm(page, info_leaf, answer="取消")
        c.contains("leaf child: permanent delete wording", box.informative, "将永久删除收藏夹「Q版」")
        c.contains("leaf child: says no artists inside", box.informative, "没有画师档案")
        c.ok("leaf child: no misleading migration count", "位画师不会被删除" not in box.informative, box.informative)
        c.eq("leaf child: title still 删除子文件夹", box.title, "删除子文件夹")

        # Custom root: goes to unclassified (no parent folder).
        info_root = {"id": "f_custom_root", "name": "萝莉", "parent_id": "",
                     "parent_name": "未分类", "child_count": 2, "artist_count": 1}
        result, box = _call_real_confirm(page, info_root, answer="取消")
        c.eq("custom root: title 删除收藏夹", box.title, "删除收藏夹")
        c.eq("custom root: heading", box.text, "确定要删除收藏夹「萝莉」吗？")
        c.contains("custom root: explains descendants count", box.informative, "全部 2 个子文件夹")
        c.contains("custom root: artists migrate to unclassified", box.informative, "迁移到「未分类」")
        c.eq("custom root: button label 删除文件夹", box.buttons[0].text, "删除文件夹")

        # Default real handler must block built-ins before any confirm or request.
        n_confirms = []
        orig = page._confirm_folder_delete
        page._confirm_folder_delete = lambda i: n_confirms.append(i) or True
        try:
            before_toast = len(shell.toasts)
            before_calls = len(api.calls)
            page._delete_folder("f_root_artist")
            QTest.qWait(40)
            c.eq("built-in root delete never asks confirm", n_confirms, [])
            c.eq("built-in root delete sends no API call", len(api.calls), before_calls)
            c.ok("built-in root delete warns in Chinese",
                 any("内置根文件夹不可删除" in t and k == "warn" for t, k, _m in shell.toasts[before_toast:]),
                 shell.toasts[before_toast:])
            c.ok("tree still has built-in root", _any_row(page, "画师") is not None)
        finally:
            page._confirm_folder_delete = orig
        c.ok("no callback errors in confirm test", not shell.callback_errors, shell.callback_errors[:1])
    finally:
        page.close()
        _process_events()


# ==========================================================================
# 3) Selected child deleted -> refresh artists, return to parent, counts
# ==========================================================================
def run_delete_selected_child(c: Check) -> None:
    page, shell, api = _make_page()
    try:
        page.rail.select(KIND_FOLDER, "f_child", emit=True)
        QTest.qWait(40)
        c.eq("before: child ON grid = a2,a3,a4,a8", sorted(a["id"] for a in page.grid.artists()),
             ["a2", "a3", "a4", "a8"])
        c.eq("before: selected child", page.rail.selected(), (KIND_FOLDER, "f_child"))
        c.contains("before: count label includes subfolders", page._count_label.text(),
                   "当前显示 4 位 · 含子文件夹")

        captured = []
        orig_confirm = page._confirm_folder_delete
        page._confirm_folder_delete = lambda info: captured.append(info) or True
        try:
            SHOT_DIR.mkdir(parents=True, exist_ok=True)
            img = page.grab()
            shot = SHOT_DIR / "folder_delete_before_child_1440.png"
            c.ok("before-delete page screenshot saved", img.save(str(shot)) and shot.stat().st_size > 3000,
                 (str(shot), shot.stat().st_size))
            row = _any_row(page, "二次元")
            c.ok("target row is visible before right click", row is not None and row.isVisible())
            _open_row_menu(row, pick="删除子文件夹…")
            QTest.qWait(30)
            c.eq("right-click delete asks confirm exactly once", len(captured), 1)
            if captured:
                info = captured[0]
                c.eq("confirm info id/name", (info.get("id"), info.get("name")), ("f_child", "二次元"))
                c.eq("confirm info parent", (info.get("parent_id"), info.get("parent_name")),
                     ("f_custom_root", "萝莉"))
                c.eq("confirm info child_count", info.get("child_count"), 1)
                c.eq("confirm info artist_count includes descendants", info.get("artist_count"), 4)
                c.eq("confirm info removed_ids includes target+descendant",
                     sorted(info.get("removed_ids") or []), ["f_child", "f_grand"])
            c.eq("confirm is synchronous; DELETE queued asynchronously", api.delete_calls, [])
            c.eq("in-flight marker set while request pending", page._folder_delete_inflight, {"f_child"})
            pump(shell, page, ms=25, rounds=12)
        finally:
            page._confirm_folder_delete = orig_confirm

        c.eq("DELETE sent to encoded folder endpoint", api.delete_calls, ["f_child"])
        delete_idxs = [i for i, x in enumerate(api.calls) if x[0] == "delete" and x[1] == "/api/folders/f_child"]
        first_get_after = next((i for i, x in enumerate(api.calls)
                                if delete_idxs and i > delete_idxs[0] and x[0] == "get" and x[1] == "/api/artists"), None)
        c.ok("after DELETE, artists refetched through paginated GETs", bool(delete_idxs) and first_get_after is not None,
             api.calls)
        c.ok("pagination performed (8 artists / 3 per page => 3 GETs)", api.artist_get_calls >= 4,
             api.artist_get_calls)
        c.eq("in-flight cleared after success", page._folder_delete_inflight, set())

        c.ok("deleted child removed from rail", _any_row(page, "二次元") is None)
        c.ok("deleted grandchild removed from rail", _any_row(page, "日系厚涂") is None)
        c.ok("sibling child remains", _any_row(page, "Q版") is not None)
        c.ok("parent row remains and is expanded", _any_row(page, "萝莉") is not None
             and _any_row(page, "Q版").isVisible())
        c.eq("selection falls back to parent folder", page.rail.selected(), (KIND_FOLDER, "f_custom_root"))
        c.eq("page filter matches selected parent", (page._filter_kind, page._filter_folder, page._filter_label),
             (KIND_FOLDER, "f_custom_root", "萝莉"))
        c.ok("selected parent row highlighted", bool(_any_row(page, "萝莉")._selected))
        c.eq("parent local tree has only sibling left", sorted(
            f["id"] for f in page._folders_flat if f.get("parent_id") == "f_custom_root"), ["f_sibling"])

        by_id = {a["id"]: a for a in page._artists}
        c.eq("migrated folder_id: a2,a3,a4,a8 -> f_custom_root",
             sorted(k for k, a in by_id.items() if a.get("folder_id") == "f_custom_root"),
             ["a1", "a2", "a3", "a4", "a8"])
        c.eq("a5 stays in sibling", by_id["a5"].get("folder_id"), "f_sibling")
        c.eq("favorite preserved after migration", by_id["a8"].get("is_favorite"), True)
        c.eq("pin preserved after migration", by_id["a3"].get("is_pinned"), True)

        c.eq("parent ON grid includes migrated + sibling direct artists", sorted(a["id"] for a in page.grid.artists()),
             ["a1", "a2", "a3", "a4", "a5", "a8"])
        c.contains("count label refreshed with parent scope", page._count_label.text(),
                   "共 8 位 · 当前显示 6 位 · 含子文件夹")
        c.contains("scope hint reflects folder filter", page._scope_hint.text(), "包含子文件夹收藏")
        c.eq("rail counts recomputed from refreshed artists",
             {name: _any_row(page, name).count for name in ("萝莉", "Q版", "画师", "未分类") if _any_row(page, name)},
             {"萝莉": 6, "Q版": 1, "画师": 1, "未分类": 1})
        c.eq("all count unchanged", _any_row(page, "全部画师").count, 8)

        toasts = [(t, k, m) for t, k, m in shell.toasts if "已删除收藏夹" in t]
        c.ok("success toast shown with backend message", bool(toasts) and toasts[-1][1] == "success", shell.toasts[-2:])
        c.contains("success toast includes migrated count", toasts[-1][0] if toasts else "", "4 位画师")
        c.ok("parent remained expanded after rebuild", "f_custom_root" not in page.rail._collapsed)

        # Toggle OFF still consistent after deletion.
        page._include_sub_cb.setChecked(False)
        QTest.qWait(50)
        # 被删子夹的全部画师已迁移为父夹的直属画师，所以 OFF 仍含 a2/a3/a4/a8，只排除 f_sibling 的 a5。
        c.eq("parent OFF excludes sibling folder artist a5 only", sorted(a["id"] for a in page.grid.artists()),
             ["a1", "a2", "a3", "a4", "a8"])
        c.eq("rail count for parent respects OFF", _any_row(page, "萝莉").count, 5)
        c.contains("count label OFF suffix after deletion", page._count_label.text(), "不含子文件夹")
        page._include_sub_cb.setChecked(True)
        QTest.qWait(40)

        after = SHOT_DIR / "folder_delete_after_parent_1440.png"
        img = page.grab()
        c.ok("after-delete page screenshot saved", img.save(str(after)) and after.stat().st_size > 3000,
             (str(after), after.stat().st_size))
        c.ok("no callback errors after child delete", not shell.callback_errors, shell.callback_errors[:1])
    finally:
        page.close()
        _process_events()


# ==========================================================================
# 4) Delete selected deepest grandchild -> selection returns to direct parent
# ==========================================================================
def run_delete_selected_grandchild(c: Check) -> None:
    page, shell, api = _make_page()
    try:
        page.rail.select(KIND_FOLDER, "f_grand", emit=True)
        QTest.qWait(40)
        c.eq("before: grandchild view = a3,a4", sorted(a["id"] for a in page.grid.artists()), ["a3", "a4"])
        orig = page._confirm_folder_delete
        page._confirm_folder_delete = lambda info: True
        try:
            page._delete_folder("f_grand")
            pump(shell, page, ms=25, rounds=12)
        finally:
            page._confirm_folder_delete = orig
        c.eq("grandchild DELETE sent", api.delete_calls, ["f_grand"])
        c.ok("grandchild row gone", _any_row(page, "日系厚涂") is None)
        c.ok("direct parent row remains", _any_row(page, "二次元") is not None)
        c.eq("selection returns to direct parent f_child", page.rail.selected(), (KIND_FOLDER, "f_child"))
        c.eq("page filter/label updated", (page._filter_kind, page._filter_folder, page._filter_label),
             (KIND_FOLDER, "f_child", "二次元"))
        # 被删孙夹的 a3,a4 已迁移为父夹 f_child 的直属画师；父夹视图（含子文件夹）为 a2,a3,a4,a8。
        c.eq("grid shows direct parent's remaining artists (incl. migrated)", sorted(a["id"] for a in page.grid.artists()),
             ["a2", "a3", "a4", "a8"])
        by_id = {a["id"]: a for a in page._artists}
        c.eq("a3,a4 migrated to f_child", (by_id["a3"].get("folder_id"), by_id["a4"].get("folder_id")),
             ("f_child", "f_child"))
        c.eq("no subfolder left under f_child", [f["id"] for f in page._folders_flat if f.get("parent_id") == "f_child"], [])
        c.contains("count label for parent (migrated artists count)", page._count_label.text(), "当前显示 4 位")
        c.eq("parent direct count = 4 (a2,a3,a4,a8)", _any_row(page, "二次元").count, 4)
        c.ok("success toast for grandchild delete", any("已删除收藏夹" in t and k == "success"
                                                        for t, k, _m in shell.toasts), shell.toasts[-2:])
        c.ok("no callback errors after grandchild delete", not shell.callback_errors, shell.callback_errors[:1])
    finally:
        page.close()
        _process_events()


# ==========================================================================
# 5) Delete an unselected sibling: selection must stay
# ==========================================================================
def run_delete_unselected_sibling(c: Check) -> None:
    page, shell, api = _make_page()
    try:
        page.rail.select(KIND_FOLDER, "f_grand", emit=True)
        QTest.qWait(40)
        orig = page._confirm_folder_delete
        page._confirm_folder_delete = lambda info: True
        try:
            page._delete_folder("f_sibling")
            pump(shell, page, ms=25, rounds=12)
        finally:
            page._confirm_folder_delete = orig
        c.eq("DELETE sibling sent", api.delete_calls, ["f_sibling"])
        c.ok("sibling row removed", _any_row(page, "Q版") is None)
        c.eq("selection stays on grandchild", page.rail.selected(), (KIND_FOLDER, "f_grand"))
        c.eq("page filter stays on grandchild", (page._filter_kind, page._filter_folder, page._filter_label),
             (KIND_FOLDER, "f_grand", "日系厚涂"))
        c.eq("grid still shows selected grandchild artists", sorted(a["id"] for a in page.grid.artists()),
             ["a3", "a4"])
        c.eq("a5 migrated to its parent", next(a for a in page._artists if a["id"] == "a5").get("folder_id"),
             "f_custom_root")
        c.contains("count label still describes selected grandchild", page._count_label.text(),
                   "当前显示 2 位 · 含子文件夹")
        c.eq("rail parent count unchanged after sibling migration", _any_row(page, "萝莉").count, 6)
        c.ok("selected row still highlighted", bool(_any_row(page, "日系厚涂")._selected))
        c.ok("no callback errors after sibling delete", not shell.callback_errors, shell.callback_errors[:1])
    finally:
        page.close()
        _process_events()


# ==========================================================================
# 6) Delete selected custom root -> fallback to ALL; artists -> unclassified
# ==========================================================================
def run_delete_custom_root(c: Check) -> None:
    page, shell, api = _make_page()
    try:
        page.rail.select(KIND_FOLDER, "f_child", emit=True)
        QTest.qWait(40)
        orig = page._confirm_folder_delete
        page._confirm_folder_delete = lambda info: True
        try:
            page._delete_folder("f_custom_root")
            pump(shell, page, ms=25, rounds=12)
        finally:
            page._confirm_folder_delete = orig
        c.eq("custom root DELETE sent", api.delete_calls, ["f_custom_root"])
        c.ok("custom root row gone", _any_row(page, "萝莉") is None)
        c.ok("its descendants gone from rail", _any_row(page, "二次元") is None and _any_row(page, "Q版") is None
             and _any_row(page, "日系厚涂") is None)
        c.ok("built-in roots still present", all(_any_row(page, n) is not None for n in ("画师", "穿搭", "Coser", "游戏/资讯")))
        c.eq("selection falls back to ALL", page.rail.selected(), (KIND_ALL, ""))
        c.eq("page filter resets to ALL", (page._filter_kind, page._filter_folder, page._filter_label),
             (KIND_ALL, "", "全部画师"))
        c.ok("all row selected", bool(next(r for r in page.rail._rows if r.kind == KIND_ALL)._selected))
        c.eq("all 8 artists still shown (no artist deleted)", sorted(a["id"] for a in page.grid.artists()),
             ["a1", "a2", "a3", "a4", "a5", "a6", "a7", "a8"])
        by_id = {a["id"]: a for a in page._artists}
        c.eq("custom-root artists migrated to empty folder_id (unclassified)",
             sorted(k for k, a in by_id.items() if not str(a.get("folder_id") or "")),
             ["a1", "a2", "a3", "a4", "a5", "a7", "a8"])
        c.eq("migrated artists main_tag becomes 未分类",
             (by_id["a1"].get("main_tag"), by_id["a2"].get("main_tag"), by_id["a5"].get("main_tag")),
             ("未分类", "未分类", "未分类"))
        c.eq("built-in artist untouched", by_id["a6"].get("folder_id"), "f_root_artist")
        c.eq("favorite and pin still preserved", (by_id["a8"].get("is_favorite"), by_id["a3"].get("is_pinned")),
             (True, True))
        c.contains("count label shows all after root deletion", page._count_label.text(), "共 8 位画师")
        c.eq("rail unclassified count updated", _any_row(page, "未分类").count, 7)
        c.eq("rail built-in root count unchanged", _any_row(page, "画师").count, 1)
        c.ok("success toast for root deletion", any("已删除收藏夹" in t and k == "success"
                                                    for t, k, _m in shell.toasts), shell.toasts[-2:])
        c.ok("no callback errors after root delete", not shell.callback_errors, shell.callback_errors[:1])
    finally:
        page.close()
        _process_events()


# ==========================================================================
# 7) Delete unselected custom root while browsing a built-in root: keep selection
# ==========================================================================
def run_delete_unselected_root(c: Check) -> None:
    page, shell, api = _make_page()
    try:
        page.rail.select(KIND_FOLDER, "f_root_artist", emit=True)
        QTest.qWait(40)
        orig = page._confirm_folder_delete
        page._confirm_folder_delete = lambda info: True
        try:
            page._delete_folder("f_custom_root")
            pump(shell, page, ms=25, rounds=12)
        finally:
            page._confirm_folder_delete = orig
        c.eq("unselected root DELETE sent", api.delete_calls, ["f_custom_root"])
        c.eq("selection stays on built-in root", page.rail.selected(), (KIND_FOLDER, "f_root_artist"))
        c.eq("page filter stays built-in root", (page._filter_kind, page._filter_folder, page._filter_label),
             (KIND_FOLDER, "f_root_artist", "画师"))
        c.eq("grid stays on built-in root's artist a6", sorted(a["id"] for a in page.grid.artists()), ["a6"])
        c.contains("count label still built-in root", page._count_label.text(), "当前显示 1 位 · 含子文件夹")
        c.eq("unclassified rail count reflects migrated root artists", _any_row(page, "未分类").count, 7)
        c.ok("no callback errors after unselected root delete", not shell.callback_errors, shell.callback_errors[:1])
    finally:
        page.close()
        _process_events()


# ==========================================================================
# 8) Cancel / failure / in-flight guard / retry / unknown id / 404
# ==========================================================================
def run_cancel_and_errors(c: Check) -> None:
    page, shell, api = _make_page()
    try:
        page.rail.select(KIND_FOLDER, "f_child", emit=True)
        QTest.qWait(40)
        before_artists = deepcopy(page._artists)
        before_tree = deepcopy(page._folders_payload)
        before_grid = [a["id"] for a in page.grid.artists()]
        before_selected = page.rail.selected()
        before_calls = len(api.calls)
        before_toasts = len(shell.toasts)

        # Cancel: no DELETE, no GET, no toast, no state change.
        seen = []
        orig = page._confirm_folder_delete
        page._confirm_folder_delete = lambda info: seen.append(info) or False
        try:
            page._delete_folder("f_child")
            QTest.qWait(50)
        finally:
            page._confirm_folder_delete = orig
        c.eq("cancel asks confirm once", len(seen), 1)
        c.eq("cancel sends no API call at all", len(api.calls), before_calls)
        c.eq("cancel leaves artists unchanged", page._artists, before_artists)
        c.eq("cancel leaves folder payload unchanged", page._folders_payload, before_tree)
        c.eq("cancel leaves grid unchanged", [a["id"] for a in page.grid.artists()], before_grid)
        c.eq("cancel leaves selection unchanged", page.rail.selected(), before_selected)
        c.eq("cancel emits no toast", len(shell.toasts), before_toasts)
        c.eq("cancel leaves in-flight empty", page._folder_delete_inflight, set())

        # Failure: error toast in Chinese, no optimistic mutation, in-flight released.
        api.delete_error = ApiError("模拟磁盘写入失败。", 500, "internal_error")
        orig = page._confirm_folder_delete
        page._confirm_folder_delete = lambda info: True
        try:
            before_toast = len(shell.toasts)
            page._delete_folder("f_child")
            c.ok("in-flight guard set before async work", "f_child" in page._folder_delete_inflight)
            page._delete_folder("f_child")
            c.ok("re-entrant request not queued (in-flight guard)", "f_child" in page._folder_delete_inflight)
            pump(shell, page, ms=25, rounds=10)
            c.eq("in-flight guard ignores re-entrant request", api.delete_attempts, ["f_child"])
            err_toasts = [x for x in shell.toasts[before_toast:] if "删除文件夹失败" in x[0]]
            c.ok("failure toast is error kind", bool(err_toasts) and err_toasts[-1][1] == "error",
                 shell.toasts[before_toast:])
            c.contains("failure toast includes backend message", err_toasts[-1][0] if err_toasts else "",
                       "模拟磁盘写入失败")
            c.eq("failed DELETE called once (re-entrant was blocked)", api.delete_attempts, ["f_child"])
            c.eq("in-flight released after failure", page._folder_delete_inflight, set())
            c.eq("failed delete leaves artists unchanged", page._artists, before_artists)
            c.eq("failed delete leaves tree unchanged", page._folders_payload, before_tree)
            c.eq("failed delete leaves grid unchanged", [a["id"] for a in page.grid.artists()], before_grid)
            c.eq("failed delete leaves selection unchanged", page.rail.selected(), before_selected)
            c.ok("no callback errors on failure", not shell.callback_errors, shell.callback_errors[:1])
        finally:
            page._confirm_folder_delete = orig

        # Retry after transient failure succeeds.
        api.delete_error = None
        orig = page._confirm_folder_delete
        page._confirm_folder_delete = lambda info: True
        try:
            page._delete_folder("f_child")
            pump(shell, page, ms=25, rounds=12)
        finally:
            page._confirm_folder_delete = orig
        c.eq("retry sends DELETE again", api.delete_attempts, ["f_child", "f_child"])
        c.eq("retry success recorded once", api.delete_calls, ["f_child"])
        c.eq("retry success falls back to parent", page.rail.selected(), (KIND_FOLDER, "f_custom_root"))
        c.eq("retry success removes child", _any_row(page, "二次元"), None)
        c.ok("no callback errors after retry", not shell.callback_errors, shell.callback_errors[:1])

        # Unknown id: local warn, no confirm, no DELETE.
        orig = page._confirm_folder_delete
        seen2 = []
        page._confirm_folder_delete = lambda info: seen2.append(info) or True
        try:
            before_toast = len(shell.toasts)
            n_delete = len(api.delete_calls)
            page._delete_folder("does_not_exist")
            QTest.qWait(40)
            c.eq("unknown id never asks confirm", seen2, [])
            c.eq("unknown id sends no DELETE", len(api.delete_calls), n_delete)
            c.ok("unknown id warns to refresh", any("找不到要删除的收藏夹" in t and k == "warn"
                                                    for t, k, _m in shell.toasts[before_toast:]), shell.toasts[before_toast:])
        finally:
            page._confirm_folder_delete = orig
        c.ok("final callback errors empty", not shell.callback_errors, shell.callback_errors[:1])
    finally:
        page.close()
        _process_events()


def run_404_reload(c: Check) -> None:
    page, shell, api = _make_page()
    try:
        page.rail.select(KIND_FOLDER, "f_child", emit=True)
        QTest.qWait(40)
        api.delete_error = ApiError("文件夹不存在（id：f_child）。", 404, "folder_not_found")
        orig = page._confirm_folder_delete
        page._confirm_folder_delete = lambda info: True
        try:
            page._delete_folder("f_child")
            pump(shell, page, ms=25, rounds=14)
        finally:
            page._confirm_folder_delete = orig
        c.ok("404 shows error toast", any("删除文件夹失败" in t and k == "error" for t, k, _m in shell.toasts),
             shell.toasts[-3:])
        c.ok("404 triggers silent reload (extra artists GET after failed DELETE)", api.artist_get_calls >= 2,
             api.artist_get_calls)
        c.ok("reload restores real remote state (child still present)", _any_row(page, "二次元") is not None)
        c.ok("no callback errors on 404", not shell.callback_errors, shell.callback_errors[:1])
    finally:
        page.close()
        _process_events()


def main() -> int:
    app = _make_app()  # keep a strong reference; QApplication is destroyed if GC'd
    c = Check()
    tests = [
        ("menu", run_menu),
        ("confirm", run_confirm),
        ("delete_selected_child", run_delete_selected_child),
        ("delete_selected_grandchild", run_delete_selected_grandchild),
        ("delete_unselected_sibling", run_delete_unselected_sibling),
        ("delete_custom_root", run_delete_custom_root),
        ("delete_unselected_root", run_delete_unselected_root),
        ("cancel_and_errors", run_cancel_and_errors),
        ("404_reload", run_404_reload),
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
