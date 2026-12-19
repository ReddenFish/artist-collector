# -*- coding: utf-8 -*-
"""task-52 offscreen tests: inline folder creation in the left rail.

No real network / no real data writes: in-memory Fake API only.
The old QInputDialog flow is gone; clicking ＋ / 右键新建 opens a small
QLineEdit row directly under the parent folder (or at the end for roots).

Run from repo root:
    QT_QPA_PLATFORM=offscreen QT_QPA_FONTDIR=C:/Windows/Fonts \
        python -X utf8 tools/test_qt_folder_inline_create.py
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

from PyQt5.QtCore import QEvent, QPoint, QSettings, Qt
from PyQt5.QtGui import QKeyEvent
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QInputDialog, QLineEdit
from PyQt5 import sip

from test_qt_artist_dialog import Check, _process_events
from test_qt_folder_tree_new_round import (
    FolderFakeAPI, _folder_rows, _make_app, _rows_by_name, _tree_three_levels,
)
from test_qt_taxonomy import FakeTaxShell, pump

from qt_app.api import ApiError
from qt_app.pages.artists_page import ArtistsPage
from qt_app.widgets.folder_rail import (
    BUILTIN_ROOT_IDS, InlineCreateRow, KIND_ALL, KIND_FOLDER, MAX_FOLDER_DEPTH,
    ROW_INDENT, ROW_HEIGHT, FolderRail,
)

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

SHOT_DIR = ROOT / "app" / "screenshots" / "qt" / "round30"
_APP = None


def _focus_edit(edit):
    """Offscreen Qt needs an explicit focus + active window for key events."""
    win = edit.window()
    try:
        win.activateWindow()
        win.raise_()
    except Exception:
        pass
    edit.setFocus(Qt.MouseFocusReason)
    QTest.qWait(15)
    _process_events()


def _key(edit, key):
    _focus_edit(edit)
    QTest.keyClick(edit, key)
    _process_events()
    QTest.qWait(15)
    _process_events()


def _make_page(width=1440, height=900):
    api = FolderFakeAPI()
    shell = FakeTaxShell(api)
    page = ArtistsPage(shell)
    page.resize(width, height)
    page.show()
    page.on_show()
    pump(shell, page, ms=25, rounds=6)
    return page, shell, api


def _screenshot(widget, name, c):
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    out = SHOT_DIR / name
    img = widget.grab()
    saved = img.save(str(out))
    c.ok("screenshot saved: %s" % name, saved and out.exists() and out.stat().st_size > 2000,
         out.stat().st_size if out.exists() else 0)
    print("  SHOT %s %dx%d %d bytes" % (out, img.width(), img.height(), out.stat().st_size))
    return out


def _draft_layout_index(rail, row_widget):
    return rail._rows_layout.indexOf(row_widget)


def run_rail_unit(c: Check) -> None:
    """Pure rail behavior: root/child placement, Enter/Esc/blur, rebuild, limits."""
    rail = FolderRail()
    rail.resize(252, 620)
    rail.show()
    QTest.qWait(80)
    emitted = []
    add_parents = []
    rail.createFolderRequested.connect(lambda parent, text: emitted.append((parent, text)))
    rail.addFolderRequested.connect(add_parents.append)
    artists = [{"id": "mock_a1", "folder_id": "f2", "is_favorite": False, "is_pinned": False}]
    rail.set_data(artists, {"tree": _tree_three_levels(), "max_depth": MAX_FOLDER_DEPTH})
    QTest.qWait(80)
    rows = _rows_by_name(rail)
    c.eq("rail has 3 folder rows", sorted(rows.keys()), ["人物画师", "插画师", "日系厚涂"])

    # ＋ still emits the legacy addFolderRequested(parent) signal (page opens the inline row).
    rows["人物画师"].add_child_btn.click()
    rail._add_btn.click()
    QTest.qWait(20)
    c.eq("＋ buttons still emit addFolderRequested", add_parents, ["f1", ""])
    c.ok("rail alone does not open a draft on the signal (page decides)", not rail.is_creating())

    # 1) root draft: appended above stretch, not a dialog; objectName / placeholder / height.
    c.ok("begin_create('') returns True", rail.begin_create("") is True)
    c.ok("is_creating after begin_create", rail.is_creating() and rail.draft_parent == "")
    edit = rail.draft_edit
    c.ok("draft edit is a visible QLineEdit", isinstance(edit, QLineEdit) and edit.isVisible(), type(edit))
    c.eq("draft edit objectName", edit.objectName(), "railCreateEdit")
    c.ok("draft edit placeholder in Chinese", "收藏夹名称" in edit.placeholderText(), edit.placeholderText())
    c.eq("draft edit maxLength 30", edit.maxLength(), 30)
    draft = rail._draft_row
    c.ok("draft row is InlineCreateRow", isinstance(draft, InlineCreateRow))
    c.eq("root draft depth", draft.depth, 0)
    c.eq("draft row height keeps row rhythm", draft.height(), ROW_HEIGHT)
    c.ok("root draft sits at the end of rows (above stretch)",
         _draft_layout_index(rail, draft) == max(0, rail._rows_layout.count() - 2),
         (_draft_layout_index(rail, draft), rail._rows_layout.count()))
    c.eq("begin_create is idempotent for same parent (reuses draft)", rail.begin_create("") is True and rail.draft_edit is edit, True)

    # Enter emits exactly once, keeps draft open until page closes it.
    edit.setText("根新夹")
    _key(edit, Qt.Key_Return)
    c.eq("Enter emits createFolderRequested(parent='', text)", emitted, [("", "根新夹")])
    c.ok("draft stays open after emit (awaiting page/API)", rail.is_creating())
    # second Enter without editing is deduped by rail (_enter_sent / last submit).
    _key(edit, Qt.Key_Return)
    c.eq("same Enter twice doesn't double-emit", emitted, [("", "根新夹")])
    # editing text re-arms submit.
    edit.setText("根新夹2")
    _process_events()
    _key(edit, Qt.Key_Return)
    c.eq("changed name re-arms submit", emitted[-1], ("", "根新夹2"))
    c.eq("two submissions total", len(emitted), 2)

    # Esc cancels and removes the row without emitting.
    _key(edit, Qt.Key_Escape)
    c.ok("Esc closes draft", not rail.is_creating() and rail.draft_edit is None)
    c.eq("Esc emits nothing", len(emitted), 2)
    c.ok("draft row removed from layout after Esc", sip.isdeleted(draft) or _draft_layout_index(rail, draft) == -1)

    # 2) child draft: directly below its parent row with correct depth/indent.
    c.ok("begin_create('f1') returns True", rail.begin_create("f1") is True)
    draft = rail._draft_row
    edit = rail.draft_edit
    rows = _rows_by_name(rail)
    parent_idx = rail._rows_layout.indexOf(rows["人物画师"])
    c.eq("child draft inserted immediately after parent row",
         _draft_layout_index(rail, draft), parent_idx + 1)
    c.eq("child draft depth = parent depth + 1", draft.depth, 1)
    c.eq("child draft edit x starts at parent's text column",
         draft.edit.x(), int(draft._icon_rect().right()) + 8 - 4)
    parent_icon = rows["人物画师"]._icon_rect()
    c.ok("child draft icon rect matches child folder icon column",
         abs(draft._icon_rect().x() - (8 + ROW_INDENT + 16 + 1)) < 0.6 and draft._icon_rect().y() >= 0,
         (draft._icon_rect(), parent_icon))
    edit.setText("新子夹")
    _key(edit, Qt.Key_Return)
    c.eq("child Enter emits parent 'f1'", emitted[-1], ("f1", "新子夹"))
    rail.close_create("f1", "新子夹")
    c.ok("close_create matching parent+name closes", not rail.is_creating())

    # 3) Blur with text submits; blur with empty text cancels silently.
    n_before = len(emitted)
    rail.begin_create("f1")
    edit = rail.draft_edit
    edit.setText("失焦提交")
    _focus_edit(edit)
    edit.clearFocus()
    QTest.qWait(30)
    _process_events()
    c.eq("blur with text submits once", emitted[n_before:], [("f1", "失焦提交")])
    rail.close_create("f1", "失焦提交")
    rail.begin_create("f1")
    edit = rail.draft_edit
    _focus_edit(edit)
    edit.clearFocus()
    QTest.qWait(30)
    _process_events()
    c.eq("blur with empty text emits nothing", len(emitted), n_before + 1)
    c.ok("blur with empty text closes draft", not rail.is_creating())

    # 4) Folding the parent while drafting cancels the draft (no floating input).
    rail.begin_create("f1")
    c.ok("draft open under f1", rail.is_creating() and rail.draft_edit is not None)
    rail._on_toggle("f1")
    QTest.qWait(30)
    _process_events()
    c.ok("collapsing parent cancels draft", not rail.is_creating() and rail.draft_edit is None)
    c.ok("parent is collapsed", "f1" in rail._collapsed)
    rail._on_toggle("f1")
    QTest.qWait(30)

    # 5) External rebuild/refresh while drafting keeps the input (and its text) alive.
    rail.begin_create("f1")
    edit = rail.draft_edit
    edit.setText("保留草稿")
    rail._rebuild()
    QTest.qWait(30)
    _process_events()
    c.ok("draft survives _rebuild", rail.is_creating() and rail.draft_edit is edit and edit.isVisible(),
         type(rail.draft_edit))
    c.eq("draft text survives _rebuild", rail.draft_edit.text(), "保留草稿")
    c.ok("draft re-placed directly below parent after rebuild",
         _draft_layout_index(rail, rail._draft_row) == rail._rows_layout.indexOf(_rows_by_name(rail)["人物画师"]) + 1)
    rail.close_create()

    # 6) Depth limit: 3rd level cannot start a child draft; direct rail call returns False.
    c.ok("deepest folder cannot begin a child draft", rail.begin_create("f3") is False and not rail.is_creating())
    c.ok("unknown parent cannot begin draft", rail.begin_create("nope") is False)
    c.eq("MAX depth still 3", MAX_FOLDER_DEPTH, 3)

    # 7) Rename stays inline and is unaffected; add button remains visible beside draft.
    rail.begin_create("f1")
    QTest.qWait(20)
    c.ok("parent add button still visible while drafting", _rows_by_name(rail)["人物画师"].add_child_btn.isVisible())
    rail.close_create()
    ren_row = _rows_by_name(rail)["人物画师"]
    c.ok("begin_rename still opens the row's inline QLineEdit",
         rail.begin_rename("f1") and ren_row.editing and ren_row.rename_edit.isVisible())
    _key(ren_row.rename_edit, Qt.Key_Escape)
    QTest.qWait(30)
    _process_events()
    c.ok("rename Esc cancels and hides inline editor", not ren_row.editing)

    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    # Draft screenshot on the rail itself (child draft with text).
    rail.begin_create("f1")
    rail.draft_edit.setText("新建子收藏夹")
    QTest.qWait(40)
    _screenshot(rail, "task52_inline_create_child_rail.png", c)
    rail.close_create()
    rail.close()
    _process_events()


def run_page_integration(c: Check) -> None:
    """Page integration: no QInputDialog, API body, auto expand/refresh, errors."""
    api = FolderFakeAPI()
    shell = FakeTaxShell(api)
    page = ArtistsPage(shell)
    page.resize(1440, 900)
    page.show()
    page.on_show()
    pump(shell, page, ms=25, rounds=6)
    dialogs_opened = []
    orig_get_text = QInputDialog.getText

    def _forbidden_dialog(*args, **kwargs):
        dialogs_opened.append(args)
        raise AssertionError("QInputDialog must NOT open for inline creation")

    QInputDialog.getText = staticmethod(_forbidden_dialog)
    try:
        c.ok("page loaded with folder rows", page._loaded and len(_folder_rows(page.rail)) == 3,
             [r.label for r in _folder_rows(page.rail)])
        rows = _rows_by_name(page.rail)

        # 1) row ＋ on collapsed parent: draft opens inline (no modal), parent auto-expands.
        page.rail._collapsed.add("f1")
        page.rail._rebuild()
        QTest.qWait(40)
        c.eq("precondition: f1 collapsed", list(_rows_by_name(page.rail).keys()), ["人物画师"])
        rows = _rows_by_name(page.rail)
        rows["人物画师"].add_child_btn.click()
        QTest.qWait(40)
        _process_events()
        c.ok("row ＋ opens inline draft, no QInputDialog", page.rail.is_creating() and page.rail.draft_edit is not None and not dialogs_opened)
        c.ok("parent auto-expanded for drafting", "f1" not in page.rail._collapsed)
        c.eq("draft parent is f1", page.rail.draft_parent, "f1")
        c.ok("no POST before submit", len(api.folder_posts) == 0, api.folder_posts)
        c.ok("no legacy overlay/dialog created", not getattr(page, "_folder_dialog", None) if hasattr(page, "_folder_dialog") else True)
        # Rail visual: draft row + full page at 1440.
        edit = page.rail.draft_edit
        edit.setText("新子夹")
        QTest.qWait(40)
        _screenshot(page, "task52_inline_create_child_1440.png", c)
        _screenshot(page.rail, "task52_inline_create_child_rail.png", c)
        _focus_edit(edit)
        c.ok("draft edit has keyboard focus", edit.hasFocus() or QApplication.focusWidget() is edit,
             (edit.hasFocus(), type(QApplication.focusWidget()).__name__))
        QTest.keyClick(edit, Qt.Key_Return)
        pump(shell, page, ms=25, rounds=6)
        c.eq("Enter POST /api/folders with name + parent_id", api.folder_posts[-1], {"name": "新子夹", "parent_id": "f1"})
        c.ok("draft closes after success", not page.rail.is_creating() and page.rail.draft_edit is None)
        rows = _rows_by_name(page.rail)
        c.ok("new child row visible under parent", "新子夹" in rows and rows["新子夹"].depth == 1,
             [(r.label, r.depth) for r in rows.values()])
        c.ok("new child has its own add button (level 2)", rows["新子夹"].add_child_btn is not None)
        c.ok("success toast", any("已创建收藏夹「新子夹」" in t and k == "success" for t, k, _m in shell.toasts), shell.toasts[-2:])
        c.ok("parent and new folder expanded", "f1" not in page.rail._collapsed and "new_1" not in page.rail._collapsed)
        c.ok("no callback errors", not shell.callback_errors, shell.callback_errors[:1])

        # 2) root ＋ button opens a root draft; Enter creates root with name only.
        page.rail._root_add_btn.click()
        QTest.qWait(30)
        _process_events()
        c.ok("root ＋ opens inline draft (no dialog)", page.rail.is_creating() and page.rail.draft_parent == "")
        edit = page.rail.draft_edit
        edit.setText("根新夹")
        QTest.qWait(30)
        _screenshot(page, "task52_inline_create_root_1440.png", c)
        QTest.keyClick(edit, Qt.Key_Return)
        pump(shell, page, ms=25, rounds=6)
        c.eq("root Enter POSTs name only", api.folder_posts[-1], {"name": "根新夹"})
        rows = _rows_by_name(page.rail)
        c.ok("new root folder visible with add button", "根新夹" in rows and rows["根新夹"].depth == 0
             and rows["根新夹"].add_child_btn is not None)
        c.ok("draft closed after root create", not page.rail.is_creating())

        # 3) 右键激活的 addFolderRequested goes through the same page path.
        before = len(api.folder_posts)
        page._create_folder("f2")
        QTest.qWait(30)
        _process_events()
        c.ok("direct/right-click _create_folder opens inline draft under f2",
             page.rail.is_creating() and page.rail.draft_parent == "f2")
        edit = page.rail.draft_edit
        edit.setText("右键新夹")
        QTest.keyClick(edit, Qt.Key_Escape)
        QTest.qWait(30)
        pump(shell, page, ms=15, rounds=2)
        c.ok("Esc cancels draft, no POST", not page.rail.is_creating() and len(api.folder_posts) == before)

        # 4) Empty name + blurred: rejected with warn toast, no POST, draft stays focused for correction.
        page.rail._root_add_btn.click()
        QTest.qWait(25)
        edit = page.rail.draft_edit
        edit.setText("   ")
        QTest.keyClick(edit, Qt.Key_Return)
        pump(shell, page, ms=20, rounds=3)
        QTest.qWait(30)
        _process_events()
        c.eq("empty name: no POST", len(api.folder_posts), before)
        c.ok("empty name: warn toast", any("不能为空" in t and k == "warn" for t, k, _m in shell.toasts), shell.toasts[-2:])
        c.ok("empty name: draft stays open", page.rail.is_creating())
        c.ok("empty name: focus returns to draft", page.rail.draft_edit is edit and (edit.hasFocus() or QApplication.focusWidget() is edit),
             (edit.hasFocus(), type(QApplication.focusWidget()).__name__))
        edit.setText("根新夹")
        QTest.keyClick(edit, Qt.Key_Return)
        pump(shell, page, ms=20, rounds=3)
        c.eq("duplicate root name blocked immediately (no POST)", len(api.folder_posts), before)
        c.ok("duplicate warns", any("同名收藏夹" in t and k == "warn" for t, k, _m in shell.toasts), shell.toasts[-2:])
        c.ok("duplicate keeps draft open for correction", page.rail.is_creating())
        # blur with empty → cancel
        edit = page.rail.draft_edit
        edit.setText("")
        _focus_edit(edit)
        edit.clearFocus()
        QTest.qWait(30)
        _process_events()
        c.ok("blur empty cancels root draft", not page.rail.is_creating())

        # 5) Deepest folder: no button + programmatic call rejected before network with clear toast.
        n_before = len(api.folder_posts)
        page._create_folder("f3")
        pump(shell, page, ms=20, rounds=3)
        c.eq("deep parent: no POST attempted (pre-checked in UI)", len(api.folder_posts), n_before)
        c.ok("deep parent: no draft opened", not page.rail.is_creating())
        c.ok("deep parent: warn toast explains 3 levels",
             any("3 级" in t and k == "warn" for t, k, _m in shell.toasts), shell.toasts[-2:])

        # 6) Backend failure (500): closes draft, shows Chinese error toast, tree unchanged.
        orig_post = api.post
        api.post = lambda path, body=None, timeout=None: (_ for _ in ()).throw(ApiError("服务器爆炸了", 500, "boom", body or {}))
        rows = _rows_by_name(page.rail)
        rows["人物画师"].add_child_btn.click()
        QTest.qWait(25)
        edit = page.rail.draft_edit
        edit.setText("会失败")
        QTest.keyClick(edit, Qt.Key_Return)
        pump(shell, page, ms=25, rounds=6)
        c.ok("backend 500: error toast with Chinese prefix and server message",
             any("新建收藏夹失败" in t and "服务器爆炸了" in t and k == "error" for t, k, _m in shell.toasts), shell.toasts[-2:])
        c.ok("backend 500: draft closed and no ghost row", not page.rail.is_creating() and "会失败" not in _rows_by_name(page.rail))
        api.post = orig_post
        c.ok("no callback errors after all create flows", not shell.callback_errors, shell.callback_errors[:1])

        # 7) Layout at 960 / 1440 / 2560: draft fits, no horizontal page overflow.
        for w, h in ((960, 760), (1440, 900), (2560, 1440)):
            page.resize(w, h)
            QTest.qWait(80)
            _process_events()
            page.rail._root_add_btn.click()
            QTest.qWait(30)
            _process_events()
            edit = page.rail.draft_edit
            c.ok("draft edit visible at %dx%d" % (w, h), edit is not None and edit.isVisible())
            rail_w = page.rail.width()
            g = edit.geometry()
            c.ok("draft edit stays inside rail at %d" % w,
                 g.x() >= 0 and g.x() + g.width() <= rail_w and rail_w <= 260,
                 (g.x(), g.width(), rail_w))
            c.ok("page width does not exceed window at %d" % w, page.width() <= w, page.width())
            grid_left = page.grid.mapTo(page, QPoint(0, 0)).x()
            c.ok("rail does not overlap right pane at %d" % w,
                 page.rail.geometry().right() < grid_left + 2,
                 (page.rail.geometry().right(), grid_left))
            if w in (960, 2560):
                edit.setText("宽屏新建" if w == 2560 else "小窗新建")
                QTest.qWait(30)
                _screenshot(page, "task52_inline_create_%d.png" % w, c)
            QTest.keyClick(edit, Qt.Key_Escape)
            QTest.qWait(35)
            _process_events()
            c.ok("Esc closes draft at %d" % w, not page.rail.is_creating())
            pump(shell, page, ms=10, rounds=2)

        # 8) After creating, the rest of the sidebar still works: select folder, filter, rename inline.
        page.resize(1440, 900)
        QTest.qWait(80)
        page.rail.select(KIND_FOLDER, "new_1", emit=True)
        QTest.qWait(40)
        _process_events()
        c.ok("new folder is selectable/filterable after creation", page._filter_kind == KIND_FOLDER and page._filter_folder == "new_1",
             (page._filter_kind, page._filter_folder))
        new_row = _rows_by_name(page.rail).get("新子夹")
        c.ok("inline rename still works on the freshly created folder",
             new_row is not None and page.rail.begin_rename("new_1") and new_row.editing
             and new_row.rename_edit.isVisible())
        if new_row is not None:
            _key(new_row.rename_edit, Qt.Key_Escape)
            QTest.qWait(30)
            _process_events()
        # final screenshot: all folders incl. created.
        _screenshot(page, "task52_inline_create_done_1440.png", c)
    finally:
        QInputDialog.getText = orig_get_text
        try:
            page.close()
            _process_events()
        except Exception:
            pass


def main() -> int:
    global _APP
    settings = QSettings("ArtistCollector", "QtApp")
    old_include = settings.value("artists/includeSubfolders")
    settings.remove("artists/includeSubfolders")
    settings.sync()
    _APP = _make_app()
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    c = Check()
    try:
        run_rail_unit(c)
        print("rail inline-create checks:", c.n, flush=True)
        run_page_integration(c)
        print("page inline-create checks:", c.n, flush=True)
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
            if old_include is None:
                settings.remove("artists/includeSubfolders")
            else:
                settings.setValue("artists/includeSubfolders", old_include)
            settings.sync()
        except Exception:
            pass
    print("RESULT pass=%d fail=0" % c.n)
    return 0


if __name__ == "__main__":
    sys.exit(main())
