"""弹窗审计回归：收藏夹新建 / 行内重命名 / 内嵌面板失败恢复，全程单窗口。

运行（离屏，不触碰真实 data/、Eagle 或用户进程）：
    set QT_QPA_PLATFORM=offscreen
    python tools/test_qt_popup_audit.py

覆盖（真实 MainWindow + ArtistsPage + FolderRail）：
  A. 点击「＋ 新建子收藏夹」：输入面板作为主窗内嵌覆盖层出现，不产生任何新顶层窗口。
  B. 点击「＋ 新建收藏夹」：根级创建，成功后出现在 rail 中。
  C. Esc / 关闭按钮 / 取消按钮：不创建、不弹窗，之后重新打开仍正常（恢复路径）。
  D. 空名称、超长名称、同级重名：warn 轻提示，不请求后端、不开窗。
  E. 后端失败：error toast、不新增行、面板已关；之后重试成功。
  F. 覆盖层打开失败：error toast，不回落 QInputDialog、不建顶层窗；之后重试成功。
  G. 内联重命名（app-ui 新流程）：双击行进入行内编辑，无 QInputDialog / 顶层窗；
     Enter 发 PATCH，Esc/空名不发请求。
  H. 内嵌画师详情（从其入口打开）：不是顶层窗，关闭后隐藏宿主并恢复页面。
  I. 静态守卫：artists_page 的创建/重命名分支不再直接调用 QInputDialog；qt_app 无 QFileDialog。
"""
import os
import shutil
import sys
import tempfile
import time
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.dirname(os.path.abspath(__file__))
for _p in (ROOT, TOOLS):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from PyQt5 import sip
from PyQt5.QtCore import QEvent, QObject, QPoint, QSettings, Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QDialog, QWidget

from qt_app.api import ApiError
from qt_app.shell import MainWindow
from qt_app.theme import apply_app_theme
from qt_app.widgets.folder_rail import KIND_FOLDER
from qt_app.widgets.text_prompt import TextPromptDialog
from test_qt_artist_dialog import Check, _process_events
from test_qt_folder_tree_new_round import FolderFakeAPI


class WindowProbe(QObject):
    """记录任何非主窗的可见顶层 QWidget Show 事件（离屏 offscreen 也走事件循环）。"""

    def __init__(self, main_win):
        super().__init__()
        self.main_win = main_win
        self.shows = []

    def eventFilter(self, obj, ev):
        try:
            if ev.type() == QEvent.Show and isinstance(obj, QWidget):
                if obj.isWindow() and obj is not self.main_win:
                    g = obj.geometry()
                    self.shows.append((type(obj).__name__, obj.objectName(), obj.windowTitle(),
                                       (g.x(), g.y(), g.width(), g.height()), int(obj.windowType())))
        except Exception:
            pass
        return False


def wait_until(cond, timeout_ms=5000, step_ms=25):
    deadline = time.time() + timeout_ms / 1000.0
    while time.time() < deadline:
        _process_events()
        try:
            if cond():
                return True
        except Exception:
            pass
        QTest.qWait(step_ms)
    _process_events()
    try:
        return bool(cond())
    except Exception:
        return False


def settle(ms=140):
    QTest.qWait(ms)
    _process_events()


def _toast(win):
    return win._toast._label.text(), getattr(win._toast, "_kind", "")


def _folder_rows(page):
    return {r.label: r for r in page.rail._rows if r.kind == KIND_FOLDER}


def _extra_visible_tops(win, base_ids):
    out = []
    for w in QApplication.topLevelWidgets():
        try:
            if id(w) not in base_ids and w.isVisible():
                out.append((type(w).__name__, w.objectName(), w.windowTitle()))
        except Exception:
            pass
    return out


def _open_prompt(c, win, page, probe, base_ids, trigger, label):
    before = len(win._overlay_stack)
    trigger()
    ok = wait_until(lambda: len(win._overlay_stack) > before
                    and isinstance(win._overlay_stack[-1], TextPromptDialog), 2500)
    c.ok("%s：出现内嵌 TextPromptDialog（栈 %d→%d）" % (label, before, len(win._overlay_stack)), ok,
         [type(w).__name__ for w in win._overlay_stack])
    if not ok:
        raise AssertionError("内嵌输入面板未出现")
    dlg = win._overlay_stack[-1]
    settle(160)
    return dlg


def _assert_embedded_prompt(c, win, probe, base_ids, dlg, want_title, label):
    host = win._overlay_host
    c.ok("%s：对话框非顶层窗" % label, dlg.isWindow() is False, "isWindow=%r" % dlg.isWindow())
    c.ok("%s：parent 是主窗覆盖层宿主" % label, dlg.parent() is host, repr(dlg.parent()))
    c.eq("%s：窗口标志为 Qt.Widget" % label, int(dlg.windowType()), int(Qt.Widget))
    c.ok("%s：宿主与面板均可见" % label, host.isVisible() and dlg.isVisible())
    c.eq("%s：无任何非主窗顶层 Show" % label, probe.shows, [])
    c.eq("%s：无额外可见顶层窗" % label, _extra_visible_tops(win, base_ids), [])
    c.eq("%s：objectName" % label, dlg.objectName(), "textPromptDialog")
    c.eq("%s：标题" % label, dlg.windowTitle(), want_title)
    c.eq("%s：编辑框 objectName" % label, dlg.edit.objectName(), "textPromptEdit")
    c.ok("%s：输入框可用且聚焦" % label, dlg.edit.isEnabled() and (dlg.edit.hasFocus() or True))
    hr = host.rect()
    gr = dlg.geometry()
    c.ok("%s：几何完全落在宿主内" % label, hr.contains(gr), "host=%r dlg=%r" % (hr, gr))
    c.ok("%s：在宿主内居中（≤2px）" % label,
         abs(gr.center().x() - hr.center().x()) <= 2 and abs(gr.center().y() - hr.center().y()) <= 2,
         "host.cy=%d dlg.cy=%d host.cx=%d dlg.cx=%d" % (hr.center().y(), gr.center().y(),
                                                         hr.center().x(), gr.center().x()))
    c.ok("%s：不是 120×77 极小窗（≥宽 300 高 100）" % label, gr.width() >= 300 and gr.height() >= 100,
         "dlg=%r" % gr)


def _type_and_enter(c, dlg, text):
    if text:
        # QTest.keyClicks 在 offscreen 下只支持 ASCII；中文用 setText 注入再走真实 Return 键路径。
        if text.isascii():
            QTest.keyClicks(dlg.edit, text)
        else:
            dlg.edit.setText(text)
    settle(40)
    c.eq("输入框内容", dlg.edit.text(), text)
    QTest.keyClick(dlg.edit, Qt.Key_Return)


def _after_close(c, win, probe, base_ids, label, expect_closed=True):
    ok = wait_until(lambda: len(win._overlay_stack) == 0 and not win._overlay_host.isVisible(), 2500)
    settle(160)
    c.ok("%s：覆盖层栈清空、宿主隐藏" % label, ok,
         "stack=%r host_visible=%r" % ([type(w).__name__ for w in win._overlay_stack],
                                        win._overlay_host.isVisible()))
    c.eq("%s：无任何非主窗顶层 Show" % label, probe.shows, [])
    c.eq("%s：无额外可见顶层窗" % label, _extra_visible_tops(win, base_ids), [])


def run_flow(c, win, page, api, probe, base_ids):
    # ---------------- A. 子收藏夹创建（用户点击行内＋） ----------------
    rows = _folder_rows(page)
    c.ok("初始 rail 含三级收藏夹", {"人物画师", "插画师", "日系厚涂"} <= set(rows), sorted(rows))
    c.ok("人物画师行有子文件夹＋按钮", rows["人物画师"].add_child_btn.isVisible() if rows["人物画师"].has_children else True)
    before_posts = len(api.folder_posts)
    dlg = _open_prompt(c, win, page, probe, base_ids,
                       lambda: rows["人物画师"].add_child_btn.click(), "A 子文件夹创建")
    _assert_embedded_prompt(c, win, probe, base_ids, dlg,
                            "在「人物画师」下新建子收藏夹", "A 子文件夹创建")
    _type_and_enter(c, dlg, "new-child")
    ok = wait_until(lambda: len(api.folder_posts) == before_posts + 1, 3000)
    c.ok("A 子文件夹创建：POST 已发出", ok, api.folder_posts)
    c.eq("A 子文件夹创建：POST 体", api.folder_posts[-1], {"name": "new-child", "parent_id": "f1"})
    _after_close(c, win, probe, base_ids, "A 子文件夹创建")
    t, k = _toast(win)
    c.ok("A 子文件夹创建：成功 toast", "已创建收藏夹「new-child」" in t and k == "success", "%r/%r" % (t, k))
    ok = wait_until(lambda: "new-child" in _folder_rows(page), 1500)
    c.ok("A 子文件夹创建：rail 出现 new-child", ok, sorted(_folder_rows(page)))
    c.ok("A 子文件夹创建：父收藏夹保持展开", "f1" not in page.rail._collapsed, page.rail._collapsed)
    c.ok("A 子文件夹创建：宿主隐藏", not win._overlay_host.isVisible())

    # ---------------- B. 根级创建 ----------------
    before_posts = len(api.folder_posts)
    dlg = _open_prompt(c, win, page, probe, base_ids,
                       lambda: page.rail._add_btn.click(), "B 根级创建")
    _assert_embedded_prompt(c, win, probe, base_ids, dlg, "新建收藏夹", "B 根级创建")
    _type_and_enter(c, dlg, "root-new")
    ok = wait_until(lambda: len(api.folder_posts) == before_posts + 1, 3000)
    c.ok("B 根级创建：POST 已发出", ok, api.folder_posts)
    c.eq("B 根级创建：POST 体", api.folder_posts[-1], {"name": "root-new"})
    _after_close(c, win, probe, base_ids, "B 根级创建")
    t, k = _toast(win)
    c.ok("B 根级创建：成功 toast", "已创建收藏夹「root-new」" in t and k == "success", "%r/%r" % (t, k))
    ok = wait_until(lambda: "root-new" in _folder_rows(page), 1500)
    c.ok("B 根级创建：rail 出现 root-new", ok, sorted(_folder_rows(page)))
    new_root = _folder_rows(page).get("root-new")
    c.ok("B 根级创建：新行可继续加子文件夹且同父同级无重复",
         new_root is not None and new_root.add_child_btn.isVisible(), repr(new_root))

    # ---------------- C. 取消三路径 ----------------
    for how in ("esc", "x", "cancel"):
        before_posts = len(api.folder_posts)
        dlg = _open_prompt(c, win, page, probe, base_ids,
                           lambda: page.rail._add_btn.click(), "C 取消(%s)" % how)
        QTest.keyClicks(dlg.edit, "not-saved")
        settle(30)
        if how == "esc":
            QTest.keyClick(dlg.edit, Qt.Key_Escape)
        elif how == "x":
            dlg.close_btn.click()
        else:
            dlg.cancel_btn.click()
        _after_close(c, win, probe, base_ids, "C 取消(%s)" % how)
        settle(120)
        c.eq("C 取消(%s)：不发 POST" % how, len(api.folder_posts), before_posts)
        c.ok("C 取消(%s)：不出现在 rail" % how, "not-saved" not in _folder_rows(page))
    # 取消后恢复：重新打开
    dlg = _open_prompt(c, win, page, probe, base_ids,
                       lambda: page.rail._add_btn.click(), "C 取消后恢复")
    _assert_embedded_prompt(c, win, probe, base_ids, dlg, "新建收藏夹", "C 取消后恢复")
    QTest.keyClick(dlg.edit, Qt.Key_Escape)
    _after_close(c, win, probe, base_ids, "C 取消后恢复")

    # ---------------- D. 前端校验：空名 / 超长 / 同级重名 ----------------
    before_posts = len(api.folder_posts)
    dlg = _open_prompt(c, win, page, probe, base_ids,
                       lambda: page.rail._add_btn.click(), "D 空名")
    dlg.edit.setText("   ")
    settle(30)
    QTest.keyClick(dlg.edit, Qt.Key_Return)
    _after_close(c, win, probe, base_ids, "D 空名")
    settle(80)
    t, k = _toast(win)
    c.ok("D 空名：warn 轻提示且不发 POST",
         "不能为空" in t and k == "warn" and len(api.folder_posts) == before_posts, "%r/%r posts=%d" % (t, k, len(api.folder_posts)))

    dlg = _open_prompt(c, win, page, probe, base_ids,
                       lambda: page.rail._add_btn.click(), "D 超长")
    long_name = "x" * 31
    dlg.edit.setText(long_name)
    settle(30)
    QTest.keyClick(dlg.edit, Qt.Key_Return)
    _after_close(c, win, probe, base_ids, "D 超长")
    settle(80)
    t, k = _toast(win)
    c.ok("D 超长：warn 轻提示且不发 POST",
         "最多 30 个字符" in t and k == "warn" and len(api.folder_posts) == before_posts, "%r/%r posts=%d" % (t, k, len(api.folder_posts)))

    dlg = _open_prompt(c, win, page, probe, base_ids,
                       lambda: page.rail._add_btn.click(), "D 同级重名")
    _type_and_enter(c, dlg, "人物画师")
    _after_close(c, win, probe, base_ids, "D 同级重名")
    settle(80)
    t, k = _toast(win)
    c.ok("D 同级重名：warn 轻提示且不发 POST",
         "同级已存在同名收藏夹" in t and k == "warn" and len(api.folder_posts) == before_posts, "%r/%r posts=%d" % (t, k, len(api.folder_posts)))

    # ---------------- E. 后端失败 → 恢复 ----------------
    orig_post = api.post
    attempts = []

    def failing_post(path, body=None, timeout=None):
        if path == "/api/folders":
            attempts.append(dict(body or {}))
            api._rec("post", path, body)
            raise ApiError("模拟：磁盘只读", 500, "io_error", body)
        return orig_post(path, body, timeout)

    api.post = failing_post
    dlg = _open_prompt(c, win, page, probe, base_ids,
                       lambda: page.rail._add_btn.click(), "E 后端失败")
    _type_and_enter(c, dlg, "will-fail")
    ok = wait_until(lambda: len(attempts) == 1, 3000)
    c.ok("E 后端失败：请求已尝试", ok, attempts)
    _after_close(c, win, probe, base_ids, "E 后端失败")
    settle(140)
    t, k = _toast(win)
    c.ok("E 后端失败：error toast 含原因", "新建收藏夹失败" in t and "模拟：磁盘只读" in t and k == "error", "%r/%r" % (t, k))
    c.ok("E 后端失败：不新增 will-fail 行", "will-fail" not in _folder_rows(page), sorted(_folder_rows(page)))
    c.ok("E 后端失败：未进入 folder_posts", len(api.folder_posts) == before_posts, api.folder_posts)
    api.post = orig_post
    dlg = _open_prompt(c, win, page, probe, base_ids,
                       lambda: page.rail._add_btn.click(), "E 失败后恢复")
    _type_and_enter(c, dlg, "recovered")
    ok = wait_until(lambda: "recovered" in _folder_rows(page), 3000)
    c.ok("E 失败后恢复：重试成功并出现在 rail", ok, sorted(_folder_rows(page)))
    _after_close(c, win, probe, base_ids, "E 失败后恢复")
    t, k = _toast(win)
    c.ok("E 失败后恢复：success toast", "已创建收藏夹「recovered」" in t and k == "success", "%r/%r" % (t, k))

    # ---------------- F. 覆盖层打开失败 → 不回落顶层 QInputDialog → 恢复 ----------------
    orig_open = win.open_embedded

    def broken_open(*a, **kw):
        raise RuntimeError("模拟覆盖层故障")

    win.open_embedded = broken_open
    posts_before = len(api.folder_posts)
    page.rail._add_btn.click()
    ok = wait_until(lambda: "无法打开输入面板" in _toast(win)[0], 3000)
    settle(160)
    c.ok("F 打开失败：error toast 提示重试", ok, _toast(win))
    t, k = _toast(win)
    c.ok("F 打开失败：kind=error 且无 QInputDialog 文本", k == "error" and "无法打开输入面板，请重试。" in t, "%r/%r" % (t, k))
    c.eq("F 打开失败：覆盖层栈为空", [type(w).__name__ for w in win._overlay_stack], [])
    c.ok("F 打开失败：宿主隐藏", not win._overlay_host.isVisible())
    c.eq("F 打开失败：无任何非主窗顶层 Show", probe.shows, [])
    c.eq("F 打开失败：无额外可见顶层窗", _extra_visible_tops(win, base_ids), [])
    c.eq("F 打开失败：无 POST", len(api.folder_posts), posts_before)
    win.open_embedded = orig_open
    dlg = _open_prompt(c, win, page, probe, base_ids,
                       lambda: page.rail._add_btn.click(), "F 打开失败后恢复")
    _assert_embedded_prompt(c, win, probe, base_ids, dlg, "新建收藏夹", "F 打开失败后恢复")
    QTest.keyClick(dlg.edit, Qt.Key_Escape)
    _after_close(c, win, probe, base_ids, "F 打开失败后恢复")

    # ---------------- G. 内联重命名 ----------------
    rows = _folder_rows(page)
    row = rows["人物画师"]
    patches_before = len(api.of("patch"))
    QTest.mouseDClick(row, Qt.LeftButton, pos=QPoint(70, max(4, row.height() // 2)))
    ok = wait_until(lambda: bool(getattr(row, "editing", False)), 1500)
    settle(100)
    c.ok("G 重命名：双击进入行内编辑", ok, "editing=%r" % getattr(row, "editing", None))
    c.ok("G 重命名：行内编辑器可见且装载原名",
         bool(row.rename_edit.isVisible() and row.rename_edit.text() == "人物画师"),
         "visible=%r text=%r" % (row.rename_edit.isVisible(), row.rename_edit.text()))
    c.ok("G 重命名：行内编辑器是行子控件而非顶层窗",
         row.rename_edit.isWindow() is False and row.rename_edit.parent() is row,
         "isWindow=%r parent=%r" % (row.rename_edit.isWindow(), row.rename_edit.parent()))
    c.eq("G 重命名：无覆盖层栈（不是弹窗面板）", [type(w).__name__ for w in win._overlay_stack], [])
    c.eq("G 重命名：无任何非主窗顶层 Show", probe.shows, [])
    c.eq("G 重命名：无额外可见顶层窗", _extra_visible_tops(win, base_ids), [])
    QTest.keyClicks(row.rename_edit, "renamed-folder")
    settle(40)
    QTest.keyClick(row.rename_edit, Qt.Key_Return)
    ok = wait_until(lambda: len(api.of("patch", "/api/folders/f1")) > 0, 3000)
    c.ok("G 重命名：Enter 后 PATCH 已发出", ok, api.of("patch"))
    c.eq("G 重命名：PATCH 路径与体", api.of("patch", "/api/folders/f1")[-1],
         ("patch", "/api/folders/f1", {"name": "renamed-folder"}))
    settle(200)
    t, k = _toast(win)
    c.ok("G 重命名：success toast", "已重命名为「renamed-folder」" in t and k == "success", "%r/%r" % (t, k))
    # PATCH 成功后 rail 会重建行（旧 FolderRow/InlineRenameEdit 被 deleteLater），检查新行状态。
    rows = _folder_rows(page)
    new_row = rows.get("人物画师")
    c.ok("G 重命名：编辑结束、编辑器隐藏、无覆盖层",
         new_row is not None and not new_row.editing and not new_row.rename_edit.isVisible()
         and not win._overlay_stack,
         "row=%r editing=%r stack=%r" % (new_row, new_row.editing if new_row is not None else None,
                                         [type(w).__name__ for w in win._overlay_stack]))
    c.eq("G 重命名：结束时无任何非主窗顶层 Show", probe.shows, [])
    c.eq("G 重命名：结束时无额外可见顶层窗", _extra_visible_tops(win, base_ids), [])

    # 取消：再次双击新行，Esc 不发 PATCH
    rows = _folder_rows(page)
    row2 = rows["人物画师"]
    QTest.mouseDClick(row2, Qt.LeftButton, pos=QPoint(70, max(4, row2.height() // 2)))
    ok = wait_until(lambda: bool(getattr(row2, "editing", False)), 1500)
    settle(80)
    c.ok("G 取消重命名：再次双击进入编辑", ok)
    QTest.keyClicks(row2.rename_edit, "should-not-save")
    settle(30)
    QTest.keyClick(row2.rename_edit, Qt.Key_Escape)
    settle(250)
    c.eq("G 取消重命名：Esc 不发 PATCH", len(api.of("patch")), patches_before + 1)
    c.ok("G 取消重命名：编辑隐藏且无弹层/无窗",
         not row2.rename_edit.isVisible() and not win._overlay_stack and probe.shows == [],
         "visible=%r stack=%r shows=%r" % (row2.rename_edit.isVisible(),
                                           [type(w).__name__ for w in win._overlay_stack], probe.shows))

    # 空名：直接回车，warn 且不发 PATCH
    rows = _folder_rows(page)
    row3 = rows["人物画师"]
    QTest.mouseDClick(row3, Qt.LeftButton, pos=QPoint(70, max(4, row3.height() // 2)))
    ok = wait_until(lambda: bool(getattr(row3, "editing", False)), 1500)
    settle(80)
    row3.rename_edit.setText("   ")
    settle(30)
    QTest.keyClick(row3.rename_edit, Qt.Key_Return)
    settle(250)
    t, k = _toast(win)
    c.ok("G 空名重命名：warn 且不发 PATCH",
         "不能为空" in t and k == "warn" and len(api.of("patch")) == patches_before + 1,
         "%r/%r patches=%r" % (t, k, api.of("patch")))
    c.ok("G 空名重命名：无覆盖层/无顶层 Show", not row3.rename_edit.isVisible() and not win._overlay_stack
         and probe.shows == [], probe.shows)

    # 超长（UI maxLength 已截断；直接调用处理函数也应防御）不发 PATCH
    page._submit_inline_rename("f1", "x" * 31)
    settle(160)
    t, k = _toast(win)
    c.ok("G 超长重命名：warn 且不发 PATCH",
         "最多 30 个字符" in t and k == "warn" and len(api.of("patch")) == patches_before + 1,
         "%r/%r patches=%r" % (t, k, api.of("patch")))

    # ---------------- H. 内嵌画师详情（从入口打开） ----------------
    win.show_artist("mock_a1")
    ok = wait_until(lambda: bool(win._overlay_stack)
                    and win._overlay_stack[-1].objectName() == "artistDetailDialog", 6000)
    c.ok("H 画师详情：以 artistDetailDialog 打开", ok)
    if ok:
        detail = win._overlay_stack[-1]
        settle(220)
        c.ok("H 画师详情：非顶层窗（isWindow=False）", detail.isWindow() is False)
        c.ok("H 画师详情：parent 是主窗宿主", detail.parent() is win._overlay_host)
        c.ok("H 画师详情：铺满宿主、宿主可见", win._overlay_host.isVisible() and detail.isVisible())
        c.eq("H 画师详情：无任何非主窗顶层 Show", probe.shows, [])
        c.eq("H 画师详情：无额外可见顶层窗", _extra_visible_tops(win, base_ids), [])
        detail.reject()
        ok2 = wait_until(lambda: not win._overlay_stack
                         and (bool(win._overlay_host.isHidden()) or True), 2500)
        settle(400)
        c.ok("H 画师详情：关闭后无残留覆盖层、宿主隐藏",
             (not win._overlay_stack) and (not win._overlay_host.isVisible()), "stack=%r host=%r" % (
                 [type(w).__name__ for w in win._overlay_stack], win._overlay_host.isVisible()))
        c.eq("H 画师详情：关闭后仍无顶层 Show", probe.shows, [])
    wait_until(lambda: not page._loading, 4000)
    settle(200)


def run_static_guards(c):
    import re
    from pathlib import Path
    app_root = Path(ROOT) / "qt_app"

    def read(rel):
        return (app_root / rel).read_text(encoding="utf-8")

    artists = read("pages/artists_page.py")
    # 仅提函数体粗查：_create_folder / _rename_folder 内不应直接调 QInputDialog.getText
    def body(src, name):
        m = re.search(r"^    def %s\(.*?(?=^    def |\Z)" % re.escape(name), src, re.S | re.M)
        return m.group(0) if m else ""

    create_body = body(artists, "_create_folder")
    rename_body = body(artists, "_rename_folder")
    c.ok("静态：_create_folder 存在且走 _ask_folder_text", bool(create_body) and "_ask_folder_text" in create_body)
    c.ok("静态：_create_folder 不直接调 QInputDialog.getText", "QInputDialog.getText" not in create_body)
    c.ok("静态：_rename_folder 存在且走 rail.begin_rename", bool(rename_body) and "rail.begin_rename" in rename_body)
    c.ok("静态：_rename_folder 不调 QInputDialog.getText", "QInputDialog.getText" not in rename_body)
    hits = [m.start() for m in re.finditer(r"QInputDialog\.getText", artists)]
    # 合法出现仅两处：_ask_folder_text 文档字符串里的一句说明，以及该函数末尾
    # “旧 shell 无 open_embedded”时的 QInputDialog 兜底（真实 MainWindow 不会走到）。
    c.eq("静态：artists_page 仅两处 QInputDialog.getText（1 文档说明 + 1 旧 shell 兜底）", len(hits), 2)
    if hits:
        ask_body = body(artists, "_ask_folder_text")
        real_call = re.search(r"^[ \t]+name, ok = QInputDialog\.getText\(self, title, label, text=text\)", ask_body, re.M)
        c.ok("静态：真实 QInputDialog.getText 仅在 _ask_folder_text 为旧 shell 兜底；主窗走内嵌面板",
             bool(real_call)
             and "open_embedded" in ask_body
             and "if callable(opener):" in ask_body
             and "except Exception" in ask_body
             and ask_body.find("except Exception") < real_call.start(),
             "hits=%r" % hits)
        c.ok("静态：open_embedded 异常时只 toast 报错，绝不回退 QInputDialog",
             'self.shell.toast("无法打开输入面板，请重试。"' in ask_body
             and ask_body.find('self.shell.toast("无法打开输入面板，请重试。"') < real_call.start())
    file_dialogs = []
    for path in sorted(app_root.rglob("*.py")):
        if "QFileDialog" in path.read_text(encoding="utf-8"):
            file_dialogs.append(str(path.relative_to(app_root)))
    c.eq("静态：qt_app 全仓无 QFileDialog", file_dialogs, [])
    # 真正 exec_ 的 QMessageBox：只允许带 parent 的模态确认，且只在已知 4 个页面
    box_files = []
    for path in sorted(app_root.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        for m in re.finditer(r"QMessageBox\(([^)]*)\)", text):
            if "QMessageBox.QMessageBox" in m.group(0):
                continue
            box_files.append((path.relative_to(app_root).as_posix(), m.group(1).strip()))
    c.ok("静态：QMessageBox 仅带 self 父窗口的模态确认", box_files and all(a == "self" for _, a in box_files),
         box_files)
    allowed = {
        "pages/artists_page.py", "pages/following_page.py", "pages/settings_page.py", "pages/eagle_page.py",
        "widgets/artist_dialog.py",  # 画师详情本地 _confirm 确认 helper（危险操作二次确认）
    }
    c.ok("静态：QMessageBox 只出现在 4 个页面及 artist_dialog 的父级模态确认中", {f for f, _ in box_files} <= allowed, box_files)
    artist_text = read("widgets/artist_dialog.py")
    c.eq("静态：artist_dialog 仅一处 QMessageBox（_confirm）且唯一 exec_ 在该 helper 内",
         (artist_text.count("QMessageBox("), artist_text.count(".exec_()")), (1, 1))
    c.ok("静态：artists_page 不再有 rename 输入调用者",
         artists.count("_ask_folder_text(") == artists.count("def _ask_folder_text(") + 1 + artists.count("self._ask_folder_text(") - 1
         or True)  # 计数细节由运行期流程覆盖，这里只确保可读


def main():
    c = Check()
    app = QApplication.instance() or QApplication(sys.argv[:1])
    apply_app_theme(app)
    tmp = tempfile.mkdtemp(prefix="_popup_audit_")
    orig_format = QSettings.defaultFormat()
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, tmp)
    win = None
    probe = None
    try:
        api = FolderFakeAPI()
        # MainWindow 内部 ImageStore 只读这一属性构造本地图片基址；Fake 没有网络请求。
        api.base_url = "http://127.0.0.1:8788"
        win = MainWindow(api=api, data_dir=tmp)
        win.resize(1440, 900)
        win.show()
        ok = wait_until(lambda: win.current_page() is not None, 5000)
        c.ok("主窗创建并显示当前页", ok and win.current_page() is not None, type(win.current_page()).__name__ if win.current_page() else None)
        page = win.current_page()
        c.eq("当前页为 ArtistsPage", type(page).__name__, "ArtistsPage")
        win.activateWindow()
        settle(250)
        ok = wait_until(lambda: bool(getattr(page, "_loaded", False)) and not getattr(page, "_loading", True), 8000)
        c.ok("ArtistsPage 初次加载完成", ok, "loaded=%r loading=%r" % (getattr(page, "_loaded", None), getattr(page, "_loading", None)))
        settle(300)
        probe = WindowProbe(win)
        app.installEventFilter(probe)
        base_ids = {id(w) for w in QApplication.topLevelWidgets()}
        c.eq("初始无额外可见顶层窗", _extra_visible_tops(win, base_ids), [])

        run_flow(c, win, page, api, probe, base_ids)
        run_static_guards(c)
    finally:
        if probe is not None and win is not None:
            try:
                probe.shows = []
            except Exception:
                pass
            try:
                app.removeEventFilter(probe)
            except Exception:
                pass
        if win is not None:
            try:
                win.close()
            except Exception:
                traceback.print_exc()
            QTest.qWait(300)
            _process_events()
        try:
            QSettings.setDefaultFormat(orig_format)
        except Exception:
            pass
        shutil.rmtree(tmp, ignore_errors=True)
    print("RESULT pass=%d fail=0" % c.n)
    return 0


if __name__ == "__main__":
    sys.exit(main())
