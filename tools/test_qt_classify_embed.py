# -*- coding: utf-8 -*-
"""Task-28 offscreen tests: DSH 分类面板主窗内嵌（open_embedded）生命周期。

No real network / no real data writes: uses the in-memory FakeTaxAPI shell fakes.
Run from repo root:
    python -X utf8 tools/test_qt_classify_embed.py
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

from PyQt5.QtCore import Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from test_qt_artist_dialog import Check, _process_events
from test_qt_taxonomy import FakeTaxAPI, FakeTaxShell, pump

from qt_app.pages.artists_page import ArtistsPage
from qt_app.widgets.classify_dialog import ClassifyDialog

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

SHOT_DIR = ROOT / "app" / "screenshots" / "qt" / "task28"


def _make_app():
    app = QApplication.instance() or QApplication(sys.argv[:1])
    try:
        from qt_app.theme import apply_app_theme
        apply_app_theme(app)
    except Exception:
        pass
    return app


def _fresh_page(shell):
    page = ArtistsPage(shell)
    page.resize(1440, 900)
    page.show()
    page.on_show()
    pump(shell, page, ms=20, rounds=5)
    return page


class FakeEmbedShell(FakeTaxShell):
    """模拟 Lead MainWindow.open_embedded：接收 on_closed，finished 时先回调再出栈。"""

    def __init__(self, api, accept_on_closed=True):
        super().__init__(api)
        self.embed_calls = []
        self.overlays = []
        self.accept_on_closed = accept_on_closed
        self.overlay_active = False

    def open_embedded(self, dialog, fill=True, on_closed=None, refresh_on_close=False):
        if dialog in self.overlays:
            return dialog
        self.embed_calls.append({
            "dialog": dialog, "fill": fill, "on_closed": on_closed,
            "refresh_on_close": refresh_on_close,
        })
        self.overlays.append(dialog)
        self.overlay_active = True

        def _finished(*_args, w=dialog, cb=on_closed):
            if w not in self.overlays:
                return
            self.overlays.remove(w)
            self.overlay_active = bool(self.overlays)
            try:
                w.hide()
            except RuntimeError:
                pass
            if callable(cb):
                cb()

        dialog.finished.connect(_finished)
        dialog.show()
        return dialog


def run_embedded_shell(c: Check) -> None:
    api = FakeTaxAPI()
    shell = FakeEmbedShell(api)
    page = _fresh_page(shell)
    state = {"exec_calls": 0}
    orig_exec = ClassifyDialog.exec_

    def forbidden_exec(self):
        state["exec_calls"] += 1
        raise AssertionError("嵌入式路径不应调用 ClassifyDialog.exec_()")

    ClassifyDialog.exec_ = forbidden_exec
    try:
        c.ok("page loaded", page._loaded and len(page._artists) == 3, len(page._artists))
        c.ok("header DSH button available", page._dsh_btn.isEnabled())
        page._dsh_btn.click()
        pump(shell, page, ms=20, rounds=4)
        dlg = page._dsh_dialog
        calls = shell.embed_calls
        c.eq("open_embedded called once (not exec_)", len(calls), 1)
        c.eq("no top-level exec_ call", state["exec_calls"], 0)
        c.ok("embedded object is ClassifyDialog", isinstance(dlg, ClassifyDialog), type(dlg))
        c.ok("open_embedded got fill=False (centered panel)", calls and calls[0]["fill"] is False, calls[0]["fill"] if calls else None)
        c.ok("open_embedded got callable on_closed", bool(calls and callable(calls[0]["on_closed"])))
        c.ok("overlay is active and dialog visible", shell.overlays == [dlg] and dlg.isVisible())
        c.ok("page holds live _dsh_dialog", page._dsh_dialog is dlg and not dlg._closed)
        c.eq("opening panel never POSTs classify run", len(api.of("post")), 0)

        # 关闭按钮（reject → finished → shell on_closed → page cleanup）
        dlg._close_btn.click()
        pump(shell, page, ms=20, rounds=4)
        c.ok("close button: overlay popped", shell.overlays == [] and not shell.overlay_active)
        c.ok("close button: dialog closed flag", dlg._closed is True)
        c.ok("close button: page ref cleared", page._dsh_dialog is None)
        c.ok("close button: finished emitted once", state["exec_calls"] == 0)
        c.ok("close button: page poll timer restarted", page._dsh_timer.isActive())
        c.ok("close button: no callback errors", not shell.callback_errors, shell.callback_errors[:1])
        c.ok("page still healthy after close", page._dsh_btn.isEnabled())

        # 再次打开：新对象、不阻塞、历史终态不重复触发任务。
        page._dsh_btn.click()
        pump(shell, page, ms=20, rounds=4)
        dlg2 = page._dsh_dialog
        c.eq("reopen calls open_embedded again", len(shell.embed_calls), 2)
        c.ok("reopen creates a new dialog", isinstance(dlg2, ClassifyDialog) and dlg2 is not dlg)
        c.ok("reopen active overlay", shell.overlays == [dlg2] and page._dsh_dialog is dlg2)
        c.eq("reopen does not run classify", len(api.of("post")), 0)

        # Esc 由 dialog.reject() 处理（shell/overlay 路由到 reject）。
        dlg2.reject()
        pump(shell, page, ms=20, rounds=4)
        c.ok("Esc/reject: overlay popped", shell.overlays == [])
        c.ok("Esc/reject: page ref cleared", page._dsh_dialog is None)
        c.ok("Esc/reject: timer active and no callback error", page._dsh_timer.isActive() and not shell.callback_errors)

        # 关闭后静默刷新：running→done 二次轮询只刷新一次、无 _closed 异常。
        started = "2026-12-19T12:00:00+08:00"
        api.classify_snap = {
            "state": "running", "running": True, "processed": 2, "total": 199,
            "failed": 0, "skipped": 0, "started_at": started, "finished_at": "",
            "current": {"artist_id": "mock_a1", "name": "测试画师·墨", "index": 3},
            "message": "", "error": None,
        }
        page._poll_dsh_status()
        pump(shell, page, ms=10, rounds=2)
        artists_before = len(api.of("get", "/api/artists"))
        api.classify_snap = {
            "state": "done", "running": False, "processed": 3, "total": 3,
            "failed": 0, "skipped": 0, "started_at": started,
            "finished_at": "2026-12-19T12:01:00+08:00", "current": "", "message": "完成",
            "error": None,
        }
        page._poll_dsh_status()
        pump(shell, page, ms=20, rounds=4)
        artists_after = len(api.of("get", "/api/artists"))
        c.ok("closed panel: done poll refreshes artists once", artists_after == artists_before + 1,
             (artists_before, artists_after))
        page._poll_dsh_status()
        pump(shell, page, ms=20, rounds=4)
        c.ok("closed panel: second done poll no extra refresh",
             len(api.of("get", "/api/artists")) == artists_after)
        c.ok("no _closed AttributeError / callback errors", not shell.callback_errors, shell.callback_errors[:1])
    finally:
        ClassifyDialog.exec_ = orig_exec
        try:
            page.close()
            _process_events()
        except Exception:
            pass


def run_legacy_exec_fallback(c: Check) -> None:
    """无 open_embedded 的旧 shell 继续走 exec_ 兼容路径。"""
    api = FakeTaxAPI()
    shell = FakeTaxShell(api)
    c.ok("legacy fake shell has no open_embedded", not hasattr(shell, "open_embedded"))
    page = _fresh_page(shell)
    state = {"exec_calls": 0, "dlg": None}
    orig_exec = ClassifyDialog.exec_

    def fake_exec(self):
        state["exec_calls"] += 1
        state["dlg"] = self
        self.reject()
        return 0

    ClassifyDialog.exec_ = fake_exec
    try:
        page._dsh_btn.click()
        pump(shell, page, ms=20, rounds=4)
        c.eq("legacy shell: exec_ called once", state["exec_calls"], 1)
        c.ok("legacy shell: dialog shown & closed", isinstance(state["dlg"], ClassifyDialog) and state["dlg"]._closed)
        c.ok("legacy shell: page ref cleared", page._dsh_dialog is None)
        c.ok("legacy shell: timer restarted", page._dsh_timer.isActive())
        c.ok("legacy shell: no callback errors", not shell.callback_errors)
    finally:
        ClassifyDialog.exec_ = orig_exec
        try:
            page.close()
            _process_events()
        except Exception:
            pass


class LegacyEmbedShell(FakeTaxShell):
    """旧/简化 open_embedded(self, dialog, fill=True)：没有 on_closed 参数。"""

    def __init__(self, api):
        super().__init__(api)
        self.embed_calls = []
        self.overlays = []

    def open_embedded(self, dialog, fill=True):
        self.embed_calls.append((dialog, fill))
        self.overlays.append(dialog)
        dialog.finished.connect(lambda *a, w=dialog: self.overlays.remove(w) if w in self.overlays else None)
        dialog.show()
        return dialog


def run_embed_without_on_closed(c: Check) -> None:
    api = FakeTaxAPI()
    shell = LegacyEmbedShell(api)
    page = _fresh_page(shell)
    orig_exec = ClassifyDialog.exec_
    state = {"exec_calls": 0}
    ClassifyDialog.exec_ = lambda self: state.__setitem__("exec_calls", state["exec_calls"] + 1) or 0
    try:
        page._dsh_btn.click()
        pump(shell, page, ms=20, rounds=4)
        dlg = page._dsh_dialog
        c.eq("legacy embed: accepted without on_closed param", len(shell.embed_calls), 1)
        c.eq("legacy embed: no exec_ fallback", state["exec_calls"], 0)
        c.ok("legacy embed: fill=False and live dlg", bool(shell.embed_calls and shell.embed_calls[0][1] is False and isinstance(dlg, ClassifyDialog)))
        dlg.reject()
        pump(shell, page, ms=20, rounds=4)
        c.ok("legacy embed: finished signal still clears page ref", page._dsh_dialog is None)
        c.ok("legacy embed: no callback errors", not shell.callback_errors)
    finally:
        ClassifyDialog.exec_ = orig_exec
        try:
            page.close()
            _process_events()
        except Exception:
            pass


class FailingEmbedShell(FakeTaxShell):
    def __init__(self, api):
        super().__init__(api)
        self.calls = 0

    def open_embedded(self, dialog, fill=True, on_closed=None, refresh_on_close=False):
        self.calls += 1
        raise RuntimeError("overlay host not initialized")


def run_embed_error(c: Check) -> None:
    api = FakeTaxAPI()
    shell = FailingEmbedShell(api)
    page = _fresh_page(shell)
    try:
        page._dsh_btn.click()
        pump(shell, page, ms=20, rounds=4)
        c.eq("open_embedded exception is caught once", shell.calls, 1)
        c.ok("embed failure: toast error", any("打开 DSH 自动分类面板失败" in t and k == "error" for t, k, _m in shell.toasts),
             shell.toasts[-2:])
        c.ok("embed failure: page ref cleared & healthy", page._dsh_dialog is None and page._dsh_btn.isEnabled())
    finally:
        try:
            page.close()
            _process_events()
        except Exception:
            pass


def main() -> int:
    app = _make_app()
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    c = Check()
    try:
        run_embedded_shell(c)
        print("embedded shell checks:", c.n, flush=True)
        run_legacy_exec_fallback(c)
        print("legacy exec fallback checks:", c.n, flush=True)
        run_embed_without_on_closed(c)
        print("legacy embed-without-on_closed checks:", c.n, flush=True)
        run_embed_error(c)
        print("embed error checks:", c.n, flush=True)
    except AssertionError as exc:
        print("\nTEST FAILURE:", exc)
        traceback.print_exc()
        print("RESULT pass=%d fail=%d" % (c.ok_count if hasattr(c, "ok_count") else c.n, len(c.failures) if hasattr(c, "failures") else 1))
        return 1
    except BaseException:
        traceback.print_exc()
        return 2
    print("RESULT pass=%d fail=%d" % (c.n, 0))
    return 0


if __name__ == "__main__":
    sys.exit(main())
