# -*- coding: utf-8 -*-
"""Task-28 offscreen tests: folder_rail visible child-folder 「＋」 entries.

No real network / no real data writes: in-memory fake API with a 3-level tree.
Run from repo root:
    python -X utf8 tools/test_qt_folder_tree_new_round.py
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

from PyQt5.QtCore import QByteArray, QMimeData, QPoint, Qt
from PyQt5.QtGui import QDropEvent
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QInputDialog

from test_qt_artist_dialog import Check, _process_events
from test_qt_taxonomy import FakeTaxAPI, FakeTaxShell, pump

from qt_app.api import ApiError
from qt_app.pages.artists_page import ArtistsPage
from qt_app.widgets.folder_rail import (
    KIND_FOLDER, MAX_FOLDER_DEPTH, MIME_ARTIST, FolderRail,
)

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

SHOT_DIR = ROOT / "app" / "screenshots" / "qt" / "task28"
_APP = None


def _make_app():
    app = QApplication.instance() or QApplication(sys.argv[:1])
    try:
        from qt_app.theme import apply_app_theme
        apply_app_theme(app)
    except Exception:
        pass
    return app


def _tree_three_levels():
    return [{
        "id": "f1", "name": "人物画师", "parent_id": "", "depth": 1,
        "children": [{
            "id": "f2", "name": "插画师", "parent_id": "f1", "depth": 2,
            "children": [{
                "id": "f3", "name": "日系厚涂", "parent_id": "f2", "depth": 3,
                "children": [],
            }],
        }],
    }]


def _flatten(nodes, out=None):
    out = [] if out is None else out
    for n in nodes or []:
        item = {k: v for k, v in n.items() if k != "children"}
        out.append(item)
        _flatten(n.get("children") or [], out)
    return out


class FolderFakeAPI(FakeTaxAPI):
    """Fake API that stores a mutable 3-level folder tree in memory."""

    def __init__(self):
        super().__init__()
        self.tree = _tree_three_levels()
        self.folder_posts = []
        self._next_id = 1

    def folders(self):
        self._rec("get", "/api/folders")
        return {"ok": True, "folders": _flatten(self.tree), "tree": deepcopy(self.tree),
                "max_depth": MAX_FOLDER_DEPTH}

    def post(self, path, body=None, timeout=None):
        if path != "/api/folders":
            return super().post(path, body, timeout)
        self._rec("post", path, body)
        self.folder_posts.append(deepcopy(body or {}))
        body = body or {}
        name = str(body.get("name") or "").strip()
        parent_id = str(body.get("parent_id") or "")
        if not name:
            raise ApiError("收藏夹名称不能为空。", 400, "folder_name_empty", body)

        def find(nodes, fid):
            for n in nodes:
                if n["id"] == fid:
                    return n
                hit = find(n.get("children") or [], fid)
                if hit is not None:
                    return hit
            return None

        parent = find(self.tree, parent_id) if parent_id else None
        if parent_id and parent is None:
            raise ApiError("父收藏夹不存在。", 404, "folder_not_found", body)
        depth = int(parent.get("depth", 0)) + 1 if parent else 1
        if depth > MAX_FOLDER_DEPTH:
            raise ApiError("文件夹最多 3 级；不能在第 3 级下继续创建子文件夹。", 400,
                           "folder_too_deep", body)
        node = {"id": "new_%d" % self._next_id, "name": name,
                "parent_id": parent_id, "depth": depth, "children": []}
        self._next_id += 1
        if parent is not None:
            parent.setdefault("children", []).append(node)
        else:
            self.tree.append(node)
        return {"ok": True, "message": "已创建收藏夹「%s」。" % name,
                "folder": deepcopy(node), "folders": _flatten(self.tree),
                "tree": deepcopy(self.tree), "max_depth": MAX_FOLDER_DEPTH}


def _folder_rows(rail):
    return [r for r in rail._rows if r.kind == KIND_FOLDER]


def _rows_by_name(rail):
    return {r.label: r for r in _folder_rows(rail)}


class FolderSignalSpy:
    def __init__(self):
        self.add_parents = []
        self.renames = []
        self.drops = []
        self.filters = []


def run_rail_unit(c: Check) -> None:
    rail = FolderRail()
    rail.resize(252, 560)
    rail.show()
    QTest.qWait(80)
    spy = FolderSignalSpy()
    rail.addFolderRequested.connect(spy.add_parents.append)
    rail.renameRequested.connect(spy.renames.append)
    rail.artistDropped.connect(lambda a, f: spy.drops.append((a, f)))
    artists = [{"id": "mock_a1", "folder_id": "f2", "is_favorite": False, "is_pinned": False}]
    rail.set_data(artists, {"tree": _tree_three_levels(), "max_depth": MAX_FOLDER_DEPTH})
    QTest.qWait(80)
    rows = _rows_by_name(rail)
    c.eq("three folder rows rendered", sorted(rows.keys()), ["人物画师", "插画师", "日系厚涂"])
    r1, r2, r3 = rows["人物画师"], rows["插画师"], rows["日系厚涂"]
    c.eq("row depths are 0/1/2", (r1.depth, r2.depth, r3.depth), (0, 1, 2))
    c.ok("level 1 row has visible add button", r1.add_child_btn is not None and r1.add_child_btn.objectName() == "railChildAddBtn")
    c.ok("level 2 row has visible add button", r2.add_child_btn is not None)
    c.ok("level 3 row has NO add button (deepest, MAX_DEPTH=3)", r3.add_child_btn is None)
    c.eq("_can_add_child respects backend MAX_DEPTH-1", (r1._can_add_child, r2._can_add_child, r3._can_add_child),
         (True, True, False))
    c.eq("MAX_FOLDER_DEPTH export", MAX_FOLDER_DEPTH, 3)
    c.ok("level1 button accessible name mentions child folder", "新建子文件夹" in r1.add_child_btn.accessibleName(),
         r1.add_child_btn.accessibleName())
    c.ok("level1 folder tooltip mentions ＋ entry", "＋" in r1.toolTip(), r1.toolTip())
    c.ok("deepest folder tooltip explains 3-level limit", "3 级上限" in r3.toolTip() or "上限" in r3.toolTip(),
         r3.toolTip())

    # 按钮几何：在行右侧留白内，不压住右侧箭头，也不超出圆角边界。
    QTest.qWait(40)
    for row in (r1, r2):
        btn = row.add_child_btn
        g = btn.geometry()
        c.ok("%s add button inside row right edge" % row.label,
             btn.isVisible() and g.width() == 22 and g.height() == 22
             and g.x() + g.width() <= row.width() - 5 and g.x() > row.width() // 2,
             (g.x(), g.y(), g.width(), g.height(), row.width()))
    c.ok("add button sits vertically centered", abs(r1.add_child_btn.y() - (r1.height() - 22) // 2) <= 1,
         (r1.add_child_btn.y(), r1.height()))

    # 点击行内 ＋ 发 addFolderRequested(parent_id)；根级 ＋ 发 ""。
    r1.add_child_btn.click()
    QTest.qWait(30)
    c.eq("row ＋ click emits parent folder id", spy.add_parents, ["f1"])
    # 第 3 级没有按钮可点；右键菜单分支也受同一 _can_add_child 限制（见实现）。
    r2.add_child_btn.click()
    QTest.qWait(30)
    c.eq("level2 ＋ click emits its own folder id", spy.add_parents, ["f1", "f2"])
    rail._add_btn.click()
    QTest.qWait(30)
    c.eq("root ＋ click emits empty parent", spy.add_parents, ["f1", "f2", ""])
    c.ok("root ＋ button has clear tooltip", "新建" in rail._add_btn.toolTip() and "收藏夹" in rail._add_btn.toolTip(),
         rail._add_btn.toolTip())
    c.ok("hint mentions row ＋ entry", "＋" in rail._hint.text() and "子文件夹" in rail._hint.text(),
         rail._hint.text())

    # 展开/收起仍工作：折叠 f1 时 f2/f3 行不出现；展开后恢复，深层仍无 ＋。
    rail._collapsed.add("f1")
    rail._rebuild()
    QTest.qWait(40)
    c.eq("collapsing f1 hides descendants", list(_rows_by_name(rail).keys()), ["人物画师"])
    rail._collapsed.discard("f1")
    rail._rebuild()
    QTest.qWait(40)
    rows = _rows_by_name(rail)
    c.ok("expanding f1 restores children", "插画师" in rows and "日系厚涂" in rows)
    c.ok("deepest row still has no add button after rebuild", rows["日系厚涂"].add_child_btn is None)

    # 重命名/拖拽信号仍从行透传到 rail。
    rows["人物画师"].renameRequested.emit("f1")
    rows["插画师"].dropped.emit("mock_a1", "f2")
    QTest.qWait(30)
    c.eq("rename signal still propagates", spy.renames, ["f1"])
    c.eq("artist drop signal still propagates", spy.drops, [("mock_a1", "f2")])
    # DnD event path: drop onto a deep folder still emits artistDropped.
    mime = QMimeData()
    mime.setData(MIME_ARTIST, QByteArray(b"mock_a1"))
    ev = QDropEvent(QPoint(20, 20), Qt.MoveAction, mime, Qt.LeftButton, Qt.NoModifier)
    rows["日系厚涂"].dropEvent(ev)
    QTest.qWait(20)
    c.eq("dropEvent on deep folder still emits artistDropped", spy.drops[-1], ("mock_a1", "f3"))

    # 截图证据：真实 rail 尺寸（252×560）。
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    out = SHOT_DIR / "folder_rail_child_add_buttons.png"
    img = rail.grab()
    saved = img.save(str(out))
    c.ok("folder rail screenshot saved", saved and out.exists() and out.stat().st_size > 2000,
         out.stat().st_size if out.exists() else 0)
    print("  SHOT %s %dx%d %d bytes" % (out, img.width(), img.height(), out.stat().st_size))
    rail.close()
    _process_events()


def run_page_create(c: Check) -> None:
    api = FolderFakeAPI()
    shell = FakeTaxShell(api)
    page = ArtistsPage(shell)
    page.resize(1440, 900)
    page.show()
    page.on_show()
    pump(shell, page, ms=25, rounds=6)
    try:
        c.ok("page loaded with 3 folders", page._loaded and len(_folder_rows(page.rail)) == 3,
             [r.label for r in _folder_rows(page.rail)])
        rows = _rows_by_name(page.rail)
        c.ok("page rail: 3-level tree initial add buttons",
             rows["人物画师"].add_child_btn is not None
             and rows["插画师"].add_child_btn is not None
             and rows["日系厚涂"].add_child_btn is None)
        orig_get_text = QInputDialog.getText

        # 1) 在已折叠的根文件夹下新建：payload 带 parent_id，父级自动展开并显示新子夹。
        page.rail._collapsed.add("f1")
        page.rail._rebuild()
        QTest.qWait(40)
        c.eq("precondition: collapsed f1 hides children", list(_rows_by_name(page.rail).keys()), ["人物画师"])
        QInputDialog.getText = staticmethod(lambda *a, **k: ("新子夹", True))
        rows = _rows_by_name(page.rail)
        rows["人物画师"].add_child_btn.click()
        pump(shell, page, ms=25, rounds=6)
        c.eq("row ＋ → POST /api/folders with name + parent_id",
             api.folder_posts[-1], {"name": "新子夹", "parent_id": "f1"})
        c.ok("parent auto-expanded after create", "f1" not in page.rail._collapsed,
             page.rail._collapsed)
        rows = _rows_by_name(page.rail)
        c.ok("new child row visible under parent", "新子夹" in rows and rows["新子夹"].depth == 1,
             [(r.label, r.depth) for r in rows.values()])
        c.ok("new child has its own add button (level 2)", rows["新子夹"].add_child_btn is not None)
        c.ok("new folder toast", any("已创建收藏夹「新子夹」" in t for t, _k, _m in shell.toasts), shell.toasts[-2:])

        # 2) 根级 ＋：无 parent_id，自动出现在树中。
        QInputDialog.getText = staticmethod(lambda *a, **k: ("根新夹", True))
        page.rail._add_btn.click()
        pump(shell, page, ms=25, rounds=6)
        c.eq("root ＋ → POST /api/folders with name only", api.folder_posts[-1], {"name": "根新夹"})
        rows = _rows_by_name(page.rail)
        c.ok("new root folder visible with add button", "根新夹" in rows and rows["根新夹"].depth == 0
             and rows["根新夹"].add_child_btn is not None)

        # 3) 取消/空名不发 POST；重复名校验由后端返回并 toast，不破坏现有树。
        before = len(api.folder_posts)
        QInputDialog.getText = staticmethod(lambda *a, **k: ("", True))
        page.rail._add_btn.click()
        pump(shell, page, ms=20, rounds=4)
        c.eq("empty name: no POST", len(api.folder_posts), before)
        c.ok("empty name toast warn", any("不能为空" in t for t, k, _m in shell.toasts if k == "warn"), shell.toasts[-2:])
        QInputDialog.getText = staticmethod(lambda *a, **k: ("被取消", False))
        page.rail._add_btn.click()
        pump(shell, page, ms=20, rounds=4)
        c.eq("cancelled dialog: no POST", len(api.folder_posts), before)

        # 4) 新建到最深父级 f3：UI 无按钮，但即使程序调用也被后端拒绝、toast 错误且不假成功。
        QInputDialog.getText = staticmethod(lambda *a, **k: ("第四层", True))
        page._create_folder("f3")
        pump(shell, page, ms=25, rounds=6)
        c.eq("deep parent POST attempted once (backend validates)", len(api.folder_posts), before + 1)
        c.eq("deep parent body carries parent_id=f3", api.folder_posts[-1], {"name": "第四层", "parent_id": "f3"})
        c.ok("deep parent error: no new row / tree unchanged", "第四层" not in _rows_by_name(page.rail))
        c.ok("deep parent error: toast error explains max 3 levels",
             any("新建收藏夹失败" in t and "3 级" in t and k == "error" for t, k, _m in shell.toasts),
             shell.toasts[-3:])
        c.ok("page no callback errors", not shell.callback_errors, shell.callback_errors[:1])

        # 5) 真实截图：1440 整页 + rail。
        SHOT_DIR.mkdir(parents=True, exist_ok=True)
        out = SHOT_DIR / "artists_page_folder_add_1440.png"
        img = page.grab()
        saved = img.save(str(out))
        c.ok("page screenshot saved", saved and out.exists() and out.stat().st_size > 2000,
             out.stat().st_size if out.exists() else 0)
        print("  SHOT %s %dx%d %d bytes" % (out, img.width(), img.height(), out.stat().st_size))
        rail_out = SHOT_DIR / "folder_rail_after_create.png"
        rimg = page.rail.grab()
        rsaved = rimg.save(str(rail_out))
        c.ok("rail after-create screenshot saved", rsaved and rail_out.exists() and rail_out.stat().st_size > 2000,
             rail_out.stat().st_size if rail_out.exists() else 0)
    finally:
        QInputDialog.getText = orig_get_text
        try:
            page.close()
            _process_events()
        except Exception:
            pass


def main() -> int:
    global _APP
    _APP = _make_app()
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    c = Check()
    try:
        run_rail_unit(c)
        print("rail unit checks:", c.n, flush=True)
        run_page_create(c)
        print("page create checks:", c.n, flush=True)
    except AssertionError as exc:
        print("\nTEST FAILURE:", exc)
        traceback.print_exc()
        print("RESULT pass=%d fail=1" % getattr(c, "n", 0))
        return 1
    except BaseException:
        traceback.print_exc()
        return 2
    print("RESULT pass=%d fail=0" % c.n)
    return 0


if __name__ == "__main__":
    sys.exit(main())
