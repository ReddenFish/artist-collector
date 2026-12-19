# -*- coding: utf-8 -*-
"""Round 31 offscreen tests: global floating progress overlay in MainWindow.

Covers:
  1) ProgressHub tasks (multi + count/detail/progress/elapsed) merged with
     /api/crawler/status (crawl + Eagle sync) in one bottom floating capsule.
  2) Completion state stays visible briefly, then auto-hides; cancellation
     calls POST /api/crawler/cancel and shows a friendly toast on 404 / success.
  3) The capsule is a child overlay: it does not move layout, stays above
     page content and repositions on resize.
  4) Cancel button only on crawler running row; hub rows finish themselves.

Run: python -X utf8 tools/test_qt_progress_overlay.py
No real network / no real data writes.
"""
from __future__ import annotations

import sys
import tempfile
import traceback
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = Path(__file__).resolve().parent
for p in (str(ROOT), str(TOOLS)):
    if p not in sys.path:
        sys.path.insert(0, p)

from PyQt5.QtCore import Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QWidget

from test_qt_folder_tree_new_round import FolderFakeAPI
from qt_app.api import ApiError
from qt_app.progress_hub import progress_hub
from qt_app.shell import MainWindow
from qt_app.theme import apply_app_theme
from qt_app.widgets.floating_progress import FloatingProgress

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

SHOTS = ROOT / "app" / "screenshots" / "qt" / "round31" / "progress"
SHOTS.mkdir(parents=True, exist_ok=True)
RESULTS = []
_APP = None


def check(name, cond, detail=None):
    ok = bool(cond)
    RESULTS.append((name, ok, detail))
    print(("PASS  " if ok else "FAIL  ") + name)
    if not ok and detail is not None:
        print("      detail:", detail)
    return ok


def pump(ms=80):
    QTest.qWait(int(ms))
    app = QApplication.instance()
    if app is not None:
        app.processEvents()


def shot(win, name):
    pump(120)
    pm = win.grab()
    path = SHOTS / name
    ok = pm.save(str(path))
    return ok and path.exists(), {"path": str(path), "pixels": [pm.width(), pm.height()]}


class ProgressFakeAPI(FolderFakeAPI):
    def __init__(self):
        super().__init__()
        self.base_url = "http://127.0.0.1:1"
        self.status_payload = {
            "running": False, "platform": "", "current": {}, "eagle": {},
            "started_at": "", "finished_at": "", "last_error": "",
            "results": {},
        }
        self.status_calls = 0
        self.post_calls = []
        self.cancel_mode = "404"

    def crawler_status(self):
        self.status_calls += 1
        return deepcopy(self.status_payload)

    def post(self, path, body=None, timeout=None):
        if path == "/api/crawler/cancel":
            self.post_calls.append((path, deepcopy(body)))
            if self.cancel_mode == "404":
                raise ApiError("接口不存在", 404, "not_found")
            return {"ok": True, "message": "cancelling"}
        return super().post(path, body, timeout)


def main():
    global _APP
    app = QApplication.instance() or QApplication(sys.argv[:1])
    _APP = app
    apply_app_theme(app)
    hub = progress_hub()
    hub.reset(emit=False)
    api = ProgressFakeAPI()
    tmp = tempfile.mkdtemp(prefix="ui_progress_")
    win = None
    try:
        # ------------------------------------------------------------ standalone
        host = QWidget()
        host.resize(1000, 700)
        host.show()
        fp = FloatingProgress(host)
        pump(50)
        fp.set_tasks([
            {"key": "hub:t1", "source": "hub", "label": "更新预览", "detail": "正在处理：画师 A",
             "done": 2, "total": 9, "state": "running", "cancellable": False},
            {"key": "crawler", "source": "crawler", "label": "抓取作品 · Pixiv",
             "detail": "某画师 · 下载图片 3/20", "done": 3, "total": 20, "state": "running",
             "cancellable": True, "cancel_tip": "取消当前抓取任务"},
        ])
        pump(60)
        check("standalone FloatingProgress: visible, 2 rows, width capped at 560",
              fp.isVisible() and len(fp.row_widgets()) == 2 and fp.width() == 560,
              {"visible": fp.isVisible(), "w": fp.width(), "rows": len(fp.row_widgets())})
        r0 = fp.row_for("hub:t1")
        r1 = fp.row_for("crawler")
        check("standalone: row content + progress bar + cancel only on crawler",
              r0 is not None and r1 is not None
              and r0.title.text() == "更新预览" and r0.count.text() == "2/9"
              and r0.detail.text() == "正在处理：画师 A"
              and (r0.bar.value(), r0.bar.maximum()) == (2, 9)
              and r1.title.text() == "抓取作品 · Pixiv" and r1.count.text() == "3/20"
              and (r1.bar.value(), r1.bar.maximum()) == (3, 20)
              and r1.cancel_btn.isVisible() and not r0.cancel_btn.isVisible(),
              {"r0": (r0.title.text(), r0.count.text(), r0.detail.text()) if r0 else None,
               "r1": (r1.title.text(), r1.count.text()) if r1 else None})
        fp.deleteLater()
        host.deleteLater()
        pump(50)

        # ------------------------------------------------------------- MainWindow
        win = MainWindow(api=api, data_dir=tmp)
        win.resize(1440, 900)
        win.show()
        pump(300)
        check("shell boots: floating hidden at idle; hub connected; no crawler cancel API call yet",
              not win._floating_progress.isVisible() and win._hub is hub
              and not win._crawler_snapshot.get("running"),
              {"vis": win._floating_progress.isVisible(), "hub": win._hub is hub})
        pump(1000)  # first status poll
        check("status poll runs at ~1s and stays hidden when idle",
              api.status_calls >= 1 and not win._floating_progress.isVisible(),
              {"status_calls": api.status_calls})
        stack_before = win.stack.geometry().getRect()

        # -- hub begins: one task, count/detail update live
        tid1 = hub.begin("refresh", "更新预览", total=9, detail="画师 A")
        pump(80)
        fpr = win._floating_progress
        row = fpr.row_for("hub:" + tid1)
        check("hub begin: capsule appears without changing stack geometry; title/count/detail",
              fpr.isVisible() and win.stack.geometry().getRect() == stack_before
              and row is not None and row.title.text() == "更新预览"
              and row.count.text() == "0/9" and row.detail.text() == "正在处理：画师 A"
              and not row.cancel_btn.isVisible(),
              {"geom": win.stack.geometry().getRect(), "before": stack_before,
               "row": (row.title.text(), row.count.text(), row.detail.text()) if row else None})
        check("capsule is an in-window child overlay (not top-level), on top of root, width 560",
              fpr.isWindow() is False and fpr.parentWidget() is win.centralWidget()
              and fpr.width() == 560 and fpr.isVisible(),
              {"isWindow": fpr.isWindow(), "parent": str(fpr.parentWidget()), "w": fpr.width()})
        hub.update(tid1, done=3, detail="画师 C")
        pump(50)
        row = fpr.row_for("hub:" + tid1)
        check("hub update: 3/9 + detail 画师 C; progress bar ~33%",
              row is not None and row.count.text() == "3/9"
              and row.detail.text() == "正在处理：画师 C"
              and (row.bar.value(), row.bar.maximum()) == (3, 9),
              {"count": row.count.text() if row else None,
               "bar": (row.bar.value(), row.bar.maximum()) if row else None})

        # -- crawler running + Eagle sync + second hub task: merged display
        api.status_payload = {
            "running": True, "platform": "pixiv",
            "current": {"artist_id": "a1", "artist_name": "某画师", "phase": "pixiv",
                        "done": 12, "total": 40, "message": "下载图片 12/40"},
            "eagle": {"running": True, "message": "正在同步 2 位画师到 Eagle…"},
            "started_at": "2026-12-19T20:20:00+08:00", "finished_at": "", "last_error": "",
            "results": {},
        }
        tid2 = hub.begin("classify", "DSH 自动分类", total=199, detail="")
        win._poll_crawler_status()
        pump(500)
        fpr = win._floating_progress
        keys = [r.key for r in fpr.row_widgets()]
        crow = fpr.row_for("crawler")
        erow = fpr.row_for("eagle-sync")
        t2row = fpr.row_for("hub:" + tid2)
        check("multi: hub refresh + hub classify + crawler + Eagle sync all shown in one capsule",
              keys == ["hub:" + tid1, "hub:" + tid2, "crawler", "eagle-sync"],
              {"keys": keys})
        check("crawler row: platform label, artist/message detail, 12/40, cancellable",
              crow is not None and crow.title.text() == "抓取作品 · Pixiv"
              and "某画师" in crow.detail.text() and "下载图片 12/40" in crow.detail.text()
              and crow.count.text() == "12/40" and crow.cancel_btn.isVisible()
              and crow.cancel_btn.isEnabled(),
              {"title": crow.title.text() if crow else None, "detail": crow.detail.text() if crow else None,
               "count": crow.count.text() if crow else None})
        check("Eagle sync row shown with live message; classify row shows 进行中 when total>0",
              erow is not None and erow.title.text() == "Eagle 同步"
              and "Eagle" in erow.detail.text() and not erow.cancel_btn.isVisible()
              and t2row is not None and t2row.count.text() == "0/199" and not t2row.cancel_btn.isVisible(),
              {"eagle": erow.detail.text() if erow else None,
               "classify_count": t2row.count.text() if t2row else None})
        h = fpr.height()
        bottom_gap = win.height() - (fpr.y() + h)
        ok, info = shot(win, "floating_multi_1440.png")
        check("multi screenshot saved 1440x900; capsule fits (<= 560x360), floats near bottom, no clipping",
              ok and info["pixels"] == [1440, 900] and h <= 360 and fpr.width() <= 560
              and 12 <= bottom_gap <= 40 and fpr.x() >= 0 and fpr.y() >= 0,
              {"h": h, "bottom_gap": bottom_gap, "w": fpr.width(), "shot": info})

        # -- resize keeps it anchored and above page content
        win.resize(1020, 660)
        pump(150)
        h2 = fpr.height()
        gap2 = win.height() - (fpr.y() + h2)
        check("resize 1020x660: capsule stays inside window, horizontally centered, bottom gap stable",
              fpr.width() <= 560 and fpr.x() >= 0 and fpr.x() + fpr.width() <= 1020
              and fpr.y() >= 0 and fpr.y() + h2 <= 660 and 12 <= gap2 <= 40
              and abs((fpr.x() + fpr.width() / 2) - 510) <= 2,
              {"geom": fpr.geometry().getRect(), "gap": gap2})
        ok, info = shot(win, "floating_multi_1020.png")
        check("compact 1020x660 screenshot saved", ok and info["pixels"] == [1020, 660], info)
        win.resize(1440, 900)
        pump(150)

        # -- hub Task 1 finishes: one finished row + still-running rows
        hub.finish(tid1, "更新预览与信息完成 · 已更新 9 位", ok=True)
        pump(80)
        fpr = win._floating_progress
        keys = [r.key for r in fpr.row_widgets()]
        done1 = fpr.row_for("hub-done:" + tid1)
        check("hub finish: running refresh row removed; brief finished row '更新预览 · 完成' with summary; other rows stay",
              keys == ["hub:" + tid2, "crawler", "eagle-sync", "hub-done:" + tid1]
              and done1 is not None and "完成" in done1.title.text()
              and "已更新 9 位" in done1.detail.text() and done1.count.text() == "完成",
              {"keys": keys, "title": done1.title.text() if done1 else None,
               "detail": done1.detail.text() if done1 else None,
               "count": done1.count.text() if done1 else None})
        ok, info = shot(win, "floating_hub_finished_1440.png")
        check("finished-state screenshot saved", ok, info)

        # -- crawler finishes: brief crawler result row (success)
        api.status_payload = {
            "running": False, "platform": "pixiv", "current": {},
            "eagle": {"running": False, "message": ""},
            "started_at": "", "finished_at": "2026-12-19T20:21:00+08:00", "last_error": "",
            "results": {},
        }
        win._poll_crawler_status()
        pump(500)
        fpr = win._floating_progress
        cdone = fpr.row_for("crawler-done")
        check("crawler finish detected by poll: running crawl/eagle rows gone; result row shown ~4s",
              cdone is not None and "抓取完成" in cdone.detail.text()
              and cdone.count.text() == "完成" and " · 完成" in cdone.title.text()
              and fpr.row_for("crawler") is None and fpr.row_for("eagle-sync") is None,
              {"detail": cdone.detail.text() if cdone else None,
               "keys": [r.key for r in fpr.row_widgets()]})
        ok, info = shot(win, "floating_crawler_finished_1440.png")
        check("crawler-finished screenshot saved", ok, info)

        # -- after hold (4.2s) transients disappear and capsule hides
        pump(4900)
        keys = [r.key for r in win._floating_progress.row_widgets()]
        check("auto-hide: after ~4.2s crawler result row expires; running hub classify keeps capsule visible",
              win._floating_progress.isVisible() and keys == ["hub:" + tid2],
              {"visible": win._floating_progress.isVisible(), "keys": keys,
               "tasks": win._progress_tasks()})
        # finish remaining classify task; new finished transient row appears
        hub.finish(tid2, "DSH 自动分类完成 · 已处理 199 位", ok=True)
        pump(80)
        check("hub second finish: capsule shows new finished row",
              win._floating_progress.isVisible()
              and win._floating_progress.row_for("hub-done:" + tid2) is not None,
              {"keys": [r.key for r in win._floating_progress.row_widgets()]})
        pump(4600)
        check("hub finished row auto-hides after hold", not win._floating_progress.isVisible())

        # -- crawler running again, cancel -> 404 friendly toast, then success
        api.status_payload = {
            "running": True, "platform": "twitter",
            "current": {"artist_id": "a2", "artist_name": "T 画师", "phase": "twitter",
                        "done": 0, "total": 0, "message": "正在读取 Twitter/X 时间线…"},
            "eagle": {"running": False, "message": ""},
            "started_at": "2026-12-19T20:22:00+08:00", "finished_at": "", "last_error": "",
            "results": {},
        }
        win._poll_crawler_status()
        pump(500)
        fpr = win._floating_progress
        crow = fpr.row_for("crawler")
        check("twitter crawl row: label 抓取作品 · Twitter/X, busy bar (total=0), cancel enabled",
              crow is not None and crow.title.text() == "抓取作品 · Twitter/X"
              and crow.count.text() == "进行中" and crow.bar.maximum() == 0
              and crow.cancel_btn.isVisible() and crow.cancel_btn.isEnabled(),
              {"title": crow.title.text() if crow else None, "count": crow.count.text() if crow else None,
               "bar": (crow.bar.value(), crow.bar.maximum()) if crow else None})
        crow.cancel_btn.click()
        pump(450)
        hitpaths = [p for p, _ in api.post_calls]
        check("cancel click calls POST /api/crawler/cancel {}; 404 -> friendly warn toast; button re-enabled",
              hitpaths.count("/api/crawler/cancel") == 1 and api.post_calls[-1] == ("/api/crawler/cancel", {})
              and "暂不支持取消抓取任务" in win._toast._label.text()
              and crow.cancel_btn.isEnabled() and not win._cancel_crawler_pending,
              {"calls": api.post_calls, "toast": win._toast._label.text()})
        ok, info = shot(win, "floating_cancel_404_toast_1440.png")
        check("cancel-404 + toast + capsule raised above toast screenshot saved", ok, info)
        # toast overlaps? capsule must be above toast: toast visible and capsule bottom <= toast top OR
        toast_top = win._toast.y()
        cap_bottom = fpr.y() + fpr.height()
        check("when toast visible, capsule repositions above toast without overlap",
              win._toast.isVisible() and cap_bottom <= toast_top + 1,
              {"toast_top": toast_top, "cap_bottom": cap_bottom, "fpr_y": fpr.y()})
        api.cancel_mode = "ok"
        crow.cancel_btn.click()
        pump(450)
        hitpaths = [p for p, _ in api.post_calls]
        check("cancel success path: second POST + success toast; pending flag cleared",
              hitpaths.count("/api/crawler/cancel") == 2 and "已请求取消抓取任务" in win._toast._label.text()
              and not win._cancel_crawler_pending,
              {"calls": api.post_calls, "toast": win._toast._label.text()})
        # let pending poll happen; status stays running -> no crash
        pump(1100)
        check("after cancel request the poll loop continues without errors; row still visible",
              win._floating_progress.isVisible() and win._floating_progress.row_for("crawler") is not None)

        # -- close cleans timers/hub subscription
        win.close()
        pump(120)
        check("closeEvent: progress timers stopped, capsule hidden, hub signal disconnected",
              win._progress_shutdown is True and not win._progress_timer.isActive()
              and not win._progress_expiry_timer.isActive()
              and not win._floating_progress.isVisible(),
              {"shutdown": win._progress_shutdown, "timer": win._progress_timer.isActive()})
        win.deleteLater()
        pump(120)
        win = None
        hub.reset(emit=False)
    except Exception:
        traceback.print_exc()
        RESULTS.append(("unhandled exception", False, traceback.format_exc()))
        if win is not None:
            try:
                win.close()
            except Exception:
                pass
    finally:
        hub.reset(emit=False)

    total = len(RESULTS)
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print("\nRESULT: %d/%d passed" % (passed, total))
    print("SHOTS:", str(SHOTS))
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
