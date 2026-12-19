# -*- coding: utf-8 -*-
"""Offscreen fake-API tests for task-39: crawl progress + flicker-free polling + Pixiv autofill.

Run from repo root:
    QT_QPA_PLATFORM=offscreen PYTHONIOENCODING=utf-8 python -X utf8 tools/test_qt_artist_dialog_progress.py

No socket / real service / real data / Eagle is touched: everything goes through the
in-memory FakeAPI from test_qt_artist_dialog.py (extended with GET /api/crawler/status).
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import traceback
from copy import deepcopy
from datetime import datetime
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(TOOLS))

from PyQt5.QtCore import Qt  # noqa: E402
from PyQt5.QtTest import QTest  # noqa: E402
from PyQt5.QtWidgets import QApplication  # noqa: E402

from qt_app.theme import apply_app_theme  # noqa: E402
import test_qt_artist_dialog as base  # noqa: E402
import test_qt_artist_dialog_new_round as nr  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

SHOTS = ROOT / "app" / "screenshots" / "qt" / "task39"
SHOT_LIST: list[str] = []
ART_ID = base.ART_ID
T0 = "2026-12-19 16:00:00"
T_DONE = "2026-12-19 16:00:50"
T_OLD = "2026-12-19 15:50:00"
ART_NAME = "测试画师·墨"
STATUS_PATH = "/api/crawler/status"


def idle_status():
    return {
        "ok": True, "running": False, "current": {}, "results": {},
        "last_error": None, "eagle": {"running": False, "triggered": False, "message": ""},
        "platform": None, "started_at": None, "finished_at": None,
    }


def running_status(done=120, total=597, message="", phase="pixiv", artist_id=ART_ID,
                   artist_name=ART_NAME, results=None, eagle=None, last_error=None,
                   started_at=T0):
    if not message:
        message = "Pixiv：下载图片 %d / %d" % (done, total)
    return {
        "ok": True, "running": True,
        "current": {"artist_id": artist_id, "artist_name": artist_name, "phase": phase,
                    "done": done, "total": total, "message": message},
        "results": deepcopy(results) if results is not None else {},
        "last_error": last_error,
        "eagle": deepcopy(eagle) if eagle is not None else {"running": False, "triggered": False, "message": ""},
        "platform": "pixiv", "started_at": started_at, "finished_at": None,
    }


def done_status(status="ok", count=26, message="抓取完成：Pixiv 更新 26 件，当前共 26 件作品。",
                eagle=None, last_error=None, results=None):
    if results is None:
        results = {ART_ID: {"status": status, "count": count, "message": message, "updated_at": T_DONE}}
    return {
        "ok": True, "running": False, "current": {}, "results": deepcopy(results),
        "last_error": last_error,
        "eagle": deepcopy(eagle) if eagle is not None else {"running": False, "triggered": False, "message": ""},
        "platform": "pixiv", "started_at": T0, "finished_at": T_DONE,
    }


class ProgressAPI(nr.NewRoundAPI):
    """In-memory API: NewRoundAPI (taxonomy) + GET /api/crawler/status."""

    def __init__(self, xss=False):
        super().__init__(xss=xss)
        self.crawler_status_data = idle_status()
        self.status_calls = 0

    def crawler_status(self):
        self._rec("get", STATUS_PATH)
        self.status_calls += 1
        self._maybe_fail("get", STATUS_PATH)
        return deepcopy(self.crawler_status_data)


def process():
    base._process_events()


def poll(dlg, shell, rounds=100):
    """Invoke one poll cycle, then execute queued fake async work + callbacks."""
    dlg._poll_crawler()
    base.drain(shell, dlg, rounds=rounds)
    process()
    QTest.qWait(20)
    process()
    base.drain(shell, dlg, rounds=rounds)
    process()


def open_dialog(api, tmp, w=1440, h=1000):
    dlg, shell = base.make_dialog(api, tmp)
    dlg.move(30, 20)
    dlg.resize(w, h)
    dlg.show()
    base.resize_settle(dlg, shell, w, h, 200)
    process()
    base.drain(shell, dlg)
    return dlg, shell


def close_dialog(dlg):
    try:
        dlg.close()
    except Exception:
        pass
    QTest.qWait(30)
    process()


def shot(widget, name, c, min_bytes=1500):
    SHOTS.mkdir(parents=True, exist_ok=True)
    out = SHOTS / name
    img = widget.grab()
    saved = img.save(str(out))
    size = out.stat().st_size if out.exists() else 0
    c.ok("screenshot saved: %s (%dx%d, %d B)" % (name, img.width(), img.height(), size),
         saved and size > min_bytes, size)
    if saved and name not in SHOT_LIST:
        SHOT_LIST.append(name)
    return out


def status_calls(api):
    return api.of("get", STATUS_PATH)


def ensure_right_top(dlg):
    try:
        dlg.right_scroll.verticalScrollBar().setValue(0)
        process()
    except Exception:
        pass


def progress_snapshot(dlg):
    """Identity snapshot of everything that must survive a running poll without rebuild."""
    grid = dlg._work_grid
    return {
        "grid": grid,
        "cards": list(grid._cards) if grid is not None else [],
        "thumbs": [card.thumb for card in grid._cards] if grid is not None else [],
        "loaded": [bool(card._loaded) for card in grid._cards] if grid is not None else [],
        "reps": list(dlg._left_reps_cards),
        "tax_buttons": dict(dlg._tax_chip_buttons),
        "mid_scroll": dlg.mid_scroll.verticalScrollBar().value(),
        "works": dlg._works,
    }


def assert_same_snapshot(c, tag, before, dlg):
    now = progress_snapshot(dlg)
    c.ok("%s: work grid object kept" % tag, now["grid"] is before["grid"])
    c.ok("%s: WorkCard objects kept" % tag,
         len(now["cards"]) == len(before["cards"]) and all(a is b for a, b in zip(now["cards"], before["cards"])))
    c.ok("%s: AsyncThumb objects kept (no image reload flicker)" % tag,
         all(a is b for a, b in zip(now["thumbs"], before["thumbs"])))
    c.ok("%s: loaded thumbnail flags preserved" % tag,
         now["loaded"] == before["loaded"] and all(now["loaded"]))
    c.ok("%s: representative-work MiniWorkCards kept" % tag,
         len(now["reps"]) == len(before["reps"]) and all(a is b for a, b in zip(now["reps"], before["reps"])))
    c.ok("%s: taxonomy chip buttons kept" % tag,
         len(now["tax_buttons"]) == len(before["tax_buttons"])
         and all(now["tax_buttons"].get(k) is v for k, v in before["tax_buttons"].items()))
    c.eq("%s: middle scroll position unchanged" % tag, now["mid_scroll"], before["mid_scroll"])
    c.ok("%s: works list object kept" % tag, now["works"] is before["works"])


# ---------------------------------------------------------------------------
# 1. running progress, incremental append, completion, Eagle follow
# ---------------------------------------------------------------------------
def run_running_incremental_eagle(c, tmp):
    print("\n[1] running progress -> incremental append -> complete -> Eagle follow")
    api = ProgressAPI()
    api.works = api._make_works(24)
    api.artist_data["crawler_count"] = 24
    api.artist_data["crawler_state"] = {}  # older backend: no running field in detail
    api.crawler_state = {"running": False, "status": "ok", "message": "上次抓取完成。"}
    dlg, shell = open_dialog(api, tmp, 1440, 1000)
    try:
        c.eq("initial: not polling when idle", dlg._crawler_poll_timer.isActive(), False)
        c.eq("initial: 24 fake works rendered", len(dlg._work_grid._cards), 24)
        for card in dlg._work_grid._cards[:6]:
            card.load_image()
        process()
        c.ok("initial: first thumbnails marked loaded before polling", all(card._loaded for card in dlg._work_grid._cards[:6]))

        before = progress_snapshot(dlg)
        c.contains("initial mid header has count", dlg.mid_count.text(), "24")
        changes: list[int] = []
        dlg.changed.connect(lambda: changes.append(1))

        # start via real button path; status endpoint says running with an old stale result present
        api.crawler_status_data = running_status(
            done=0, total=0, message="正在准备抓取 Pixiv…",
            results={ART_ID: {"status": "ok", "count": 6, "message": "上一轮结果", "updated_at": T_OLD},
                     "old_fail": {"status": "error", "message": "上一轮失败", "updated_at": T_OLD}},
        )
        dlg._start_crawl()
        base.drain(shell, dlg)
        process()
        QTest.qWait(20)
        process()
        base.drain(shell, dlg)
        c.eq("start: POST /api/crawler once", len(api.of("post", "/api/crawler")), 1)
        c.ok("start: crawling flag true", dlg._crawler_running)
        c.ok("start: polling timer active", dlg._crawler_poll_timer.isActive())
        c.ok("start: running badge visible", dlg.crawler_running_badge.isVisible())
        c.ok("start: start button disabled", not dlg.start_crawl_btn.isEnabled())
        c.eq("start: start button text", dlg.start_crawl_btn.text(), "抓取中…")
        c.contains("start: immediate stage visible before first poll", dlg.crawl_progress_text.text(), "阶段：正在抓取 Pixiv")
        c.contains("start: immediate processed placeholder", dlg.crawl_progress_text.text(), "已处理 —")
        c.ok("start: progress bar hidden until total known", not dlg.crawl_progress.isVisible())
        c.ok("start: progress text visible", dlg.crawl_progress_text.isVisible())
        c.contains("start: notice explains background crawl", dlg.crawl_status.text(), "正在")
        c.ok("start: one changed emit for initial start", len(changes) == 1, changes)
        changes.clear()

        # in-flight guard: manual re-entry must be a no-op
        status_before = len(status_calls(api))
        dlg._poll_inflight = True
        dlg._poll_crawler()
        c.eq("inflight guard: no extra async queued/call", len(status_calls(api)), status_before)
        c.eq("inflight guard: no queued tasks", len(shell.tasks), 0)
        dlg._poll_inflight = False

        # first poll: 120 / 597 + one failed entry from this run; stale error from last run ignored
        api.crawler_status_data = running_status(
            done=120, total=597,
            message="Pixiv：下载图片 120 / 597",
            results={
                ART_ID: {"status": "ok", "count": 6, "message": "上一轮结果", "updated_at": T_OLD},
                "other_failed": {"status": "error", "message": "解析失败", "updated_at": "2026-12-19 16:00:10"},
            },
        )
        api.crawler_state = {"running": True, "status": "running", "message": "正在抓取 Pixiv 作品…"}
        poll(dlg, shell)
        c.eq("poll1: GET /api/crawler/status recorded", len(status_calls(api)), 1)
        c.eq("poll1: GET /api/artists/<id> recorded", len([x for x in api.of("get", "/api/artists/" + ART_ID)]), 2)
        txt = dlg.crawl_progress_text.text()
        c.contains("poll1: stage text", txt, "阶段：Pixiv：下载图片 120 / 597")
        c.contains("poll1: done/total text", txt, "已处理 120 / 597")
        c.contains("poll1: failures counted for current run only", txt, "失败 1")
        c.ok("poll1: progress text visible", dlg.crawl_progress_text.isVisible())
        c.ok("poll1: progress bar visible", dlg.crawl_progress.isVisible())
        c.eq("poll1: progress bar value 20%", dlg.crawl_progress.value(), 20)
        c.eq("poll1: progress bar accessible description", dlg.crawl_progress.accessibleDescription(), "120 / 597")
        c.contains("poll1: notice remains running", dlg.crawl_status.text(), "正在抓取")
        c.ok("poll1: running badge still visible", dlg.crawler_running_badge.isVisible())
        c.ok("poll1: start button still disabled", not dlg.start_crawl_btn.isEnabled())
        c.ok("poll1: polling timer active", dlg._crawler_poll_timer.isActive())
        c.eq("poll1: no page-level changed emit while still running", changes, [])
        assert_same_snapshot(c, "poll1", before, dlg)
        c.eq("poll1: still 24 cards before new works arrive", len(dlg._work_grid._cards), 24)

        # scroll middle pane down, capture running screenshot at 1440 then compact 960
        dlg.mid_scroll.verticalScrollBar().setValue(130)
        process()
        c.ok("pre-shot: middle list actually scrolled", dlg.mid_scroll.verticalScrollBar().value() > 0,
             dlg.mid_scroll.verticalScrollBar().value())
        before = progress_snapshot(dlg)
        ensure_right_top(dlg)
        QTest.qWait(50)
        process()
        shot(dlg, "task39_progress_running_1440x1000.png", c)
        base.resize_settle(dlg, shell, 960, 700, 180)
        process()
        base.drain(shell, dlg)
        ensure_right_top(dlg)
        shot(dlg, "task39_progress_running_960x700.png", c)
        c.ok("960: progress text still visible", dlg.crawl_progress_text.isVisible())
        c.ok("960: progress text wraps inside right pane", dlg.crawl_progress_text.width() <= dlg.right_content.width(),
             (dlg.crawl_progress_text.width(), dlg.right_content.width()))
        base.resize_settle(dlg, shell, 1440, 1000, 180)
        process()
        base.drain(shell, dlg)
        ensure_right_top(dlg)
        process()
        c.ok("resize: grid still the same object", dlg._work_grid is before["grid"])
        c.ok("resize: cards still the same objects", all(a is b for a, b in zip(dlg._work_grid._cards, before["cards"])))
        c.ok("resize: thumbnails stay loaded (only responsive left column re-rendered)",
             all(bool(card._loaded) for card in dlg._work_grid._cards))
        c.ok("resize: new representative/taxonomy chips exist after tier switch",
             len(dlg._left_reps_cards) == len(before["reps"]) and bool(dlg._tax_chip_buttons))
        # 响应式换档会合法地重建左栏（代表作/分类 chips），这不是轮询重建；
        # 回到 1440 后以当前对象为新基线，随后验证各次轮询/追加都不再重建任何对象。
        before = progress_snapshot(dlg)

        # second poll: progress advances to 240 / 597, still no rebuild
        api.crawler_status_data = running_status(done=240, total=597, message="Pixiv：下载图片 240 / 597")
        poll(dlg, shell)
        c.contains("poll2: done advances", dlg.crawl_progress_text.text(), "已处理 240 / 597")
        c.eq("poll2: progress value 40%", dlg.crawl_progress.value(), 40)
        c.eq("poll2: still no changed emit", changes, [])
        assert_same_snapshot(c, "poll2", before, dlg)

        # third poll: server appended 2 works (24 -> 26); existing cards must survive, only append
        new_works = api._make_works(26)
        c.eq("append: fixture prefix stable", [dlg._work_key(w) for w in new_works[:24]], [dlg._work_key(w) for w in before["works"]])
        api.works = new_works
        api.artist_data["crawler_count"] = 26
        api.crawler_state = {"running": True, "status": "running", "message": "正在抓取 Pixiv 作品…"}
        api.crawler_status_data = running_status(
            done=597, total=597, message="Pixiv：下载图片 597 / 597",
            results={"other_failed": {"status": "error", "message": "解析失败", "updated_at": "2026-12-19 16:00:10"}},
        )
        poll(dlg, shell)
        grid = dlg._work_grid
        c.ok("append: grid object kept", grid is before["grid"])
        c.eq("append: card count 24 -> 26", len(grid._cards), 26)
        c.ok("append: all old WorkCard objects kept in order",
             all(grid._cards[i] is before["cards"][i] for i in range(24)))
        c.ok("append: old AsyncThumb objects kept",
             all(grid._cards[i].thumb is before["thumbs"][i] for i in range(24)))
        c.ok("append: loaded old thumbnails stay loaded",
             all(bool(grid._cards[i]._loaded) for i in range(6)))
        c.ok("append: new cards appended as distinct objects", all(grid._cards[i] not in before["cards"] for i in (24, 25)))
        c.eq("append: works list now 26", len(dlg._works), 26)
        c.contains("append: middle header updates to 26", dlg.mid_count.text(), "26")
        c.contains("append: progress reaches 597 / 597", dlg.crawl_progress_text.text(), "已处理 597 / 597")
        c.eq("append: progress value 100%", dlg.crawl_progress.value(), 100)
        c.eq("append: still no page-level changed emit while running", changes, [])
        c.ok("append: middle scroll not reset (still where user was)", dlg.mid_scroll.verticalScrollBar().value() > 0)
        c.ok("append: polling timer active", dlg._crawler_poll_timer.isActive())

        # completion: detail state false, status result ok, Eagle triggered & running
        api.crawler_state = {"running": False, "status": "ok", "message": "抓取完成：Pixiv 更新 26 件，当前共 26 件作品。"}
        api.crawler_status_data = done_status(
            eagle={"running": True, "triggered": True, "message": "Eagle 正在同步 26 件作品"},
        )
        toast_before = len(shell.toasts)
        poll(dlg, shell)
        c.ok("complete: crawling flag cleared", not dlg._crawler_running)
        c.ok("complete: Eagle follow flag set", dlg._eagle_follow)
        c.ok("complete: grace flag not used when Eagle already running", not dlg._eagle_grace)
        c.ok("complete: timer stays active to follow Eagle", dlg._crawler_poll_timer.isActive())
        c.contains("complete: completion notice with count", dlg.crawl_status.text(), "抓取完成：Pixiv 更新 26 件")
        c.toast(shell, toast_before, "抓取完成：Pixiv 更新 26 件", "success")
        c.eq("complete: exactly one changed emit to refresh lists", len(changes), 1)
        c.ok("complete: badge hidden", not dlg.crawler_running_badge.isVisible())
        c.ok("complete: progress bar hidden (not crawling)", not dlg.crawl_progress.isVisible())
        c.ok("complete: Eagle sync text visible", dlg.crawl_progress_text.isVisible())
        c.contains("complete: Eagle sync text content", dlg.crawl_progress_text.text(), "Eagle 同步中")
        c.ok("complete: start button re-enabled", dlg.start_crawl_btn.isEnabled())
        c.eq("complete: start button text restored", dlg.start_crawl_btn.text(), "保存并开始抓取")
        c.ok("complete: grid object still kept on completion poll", dlg._work_grid is grid)
        c.ok("complete: card objects still kept after Eagle follow poll",
             all(dlg._work_grid._cards[i] is before["cards"][i] for i in range(24)))
        changes.clear()
        ensure_right_top(dlg)
        QTest.qWait(50)
        process()
        shot(dlg, "task39_eagle_sync_following_1440x1000.png", c)

        # Eagle finishes: follow poll stops timer, single info toast, completion notice retained
        api.crawler_status_data = done_status(
            eagle={"running": False, "triggered": True, "message": "Eagle 同步完成：26 件"},
        )
        toast_before = len(shell.toasts)
        poll(dlg, shell)
        c.ok("eagle end: follow flag cleared", not dlg._eagle_follow)
        c.ok("eagle end: grace flag cleared", not dlg._eagle_grace)
        c.ok("eagle end: timer stopped", not dlg._crawler_poll_timer.isActive())
        c.toast(shell, toast_before, "Eagle 同步已结束", "info")
        c.eq("eagle end: exactly one Eagle-end toast (no duplicate from dual follow handling)",
             len([t for t in shell.toasts[toast_before:] if "Eagle 同步已结束" in t[0]]), 1)
        c.contains("eagle end: completion notice retained", dlg.crawl_status.text(), "抓取完成：Pixiv 更新 26 件")
        c.ok("eagle end: progress text hidden", not dlg.crawl_progress_text.isVisible())
        c.ok("eagle end: progress bar hidden", not dlg.crawl_progress.isVisible())
        c.eq("eagle end: no changed emit on follow-only poll", changes, [])
        c.ok("eagle end: grid/cards still untouched", dlg._work_grid is grid and len(grid._cards) == 26)
        ensure_right_top(dlg)
        QTest.qWait(50)
        process()
        shot(dlg, "task39_progress_complete_1440x1000.png", c)

        # further calls are a no-op
        calls_before = len(status_calls(api))
        dlg._poll_crawler()
        c.eq("idle: no extra status call/queued task", len(status_calls(api)), calls_before)
        c.eq("idle: queue empty", len(shell.tasks), 0)
    finally:
        close_dialog(dlg)


# ---------------------------------------------------------------------------
# 2. Eagle grace -> running -> ended
# ---------------------------------------------------------------------------
def run_eagle_grace(c, tmp):
    print("\n[2] completion before Eagle auto-sync reports running (grace) -> follow -> end")
    api = ProgressAPI()
    api.works = api._make_works(10)
    api.artist_data["crawler_count"] = 10
    dlg, shell = open_dialog(api, tmp, 1440, 1000)
    try:
        changes: list[int] = []
        dlg.changed.connect(lambda: changes.append(1))
        api.crawler_status_data = running_status(done=50, total=100, message="Pixiv：下载图片 50 / 100")
        dlg._start_crawl()
        base.drain(shell, dlg)
        process()
        changes.clear()
        api.crawler_state = {"running": False, "status": "ok", "message": "抓取完成：Pixiv 更新 10 件。"}
        api.crawler_status_data = done_status(count=10,
            message="抓取完成：Pixiv 更新 10 件。",
            eagle={"running": False, "triggered": False, "message": ""})
        toast_before = len(shell.toasts)
        poll(dlg, shell)
        c.ok("grace: crawl considered complete", not dlg._crawler_running)
        c.ok("grace: waiting for Eagle auto-sync to start", dlg._eagle_grace and not dlg._eagle_follow)
        c.ok("grace: polling timer kept alive", dlg._crawler_poll_timer.isActive())
        c.ok("grace: Eagle wait text visible", dlg.crawl_progress_text.isVisible())
        c.contains("grace: Eagle wait text", dlg.crawl_progress_text.text(), "正在等待 Eagle 同步启动")
        c.toast(shell, toast_before, "抓取完成：Pixiv 更新 10 件", "success")
        c.eq("grace: one changed emit", len(changes), 1)
        changes.clear()

        # next poll: auto sync has started
        api.crawler_status_data = done_status(count=10,
            message="抓取完成：Pixiv 更新 10 件。",
            eagle={"running": True, "triggered": True, "message": "Eagle 同步中"})
        toast_before = len(shell.toasts)
        poll(dlg, shell)
        c.ok("grace->follow: follow flag set", dlg._eagle_follow)
        c.ok("grace->follow: grace flag cleared", not dlg._eagle_grace)
        c.ok("grace->follow: timer active", dlg._crawler_poll_timer.isActive())
        c.contains("grace->follow: sync text", dlg.crawl_progress_text.text(), "Eagle 同步中：正在把已抓取的作品同步到 Eagle 文件夹…")
        c.eq("grace->follow: no Eagle-end toast yet", len([t for t in shell.toasts[toast_before:] if "Eagle 同步已结束" in t[0]]), 0)
        c.eq("grace->follow: no changed emit", changes, [])

        # Eagle finishes
        api.crawler_status_data = done_status(count=10,
            message="抓取完成：Pixiv 更新 10 件。",
            eagle={"running": False, "triggered": True, "message": "Eagle 同步完成"})
        toast_before = len(shell.toasts)
        poll(dlg, shell)
        c.ok("grace end: follow cleared", not dlg._eagle_follow)
        c.ok("grace end: grace cleared", not dlg._eagle_grace)
        c.ok("grace end: timer stopped", not dlg._crawler_poll_timer.isActive())
        c.eq("grace end: exactly one Eagle-end info toast",
             len([t for t in shell.toasts[toast_before:] if "Eagle 同步已结束" in t[0] and t[1] == "info"]), 1)
        c.ok("grace end: progress text hidden", not dlg.crawl_progress_text.isVisible())
        c.contains("grace end: completion notice retained", dlg.crawl_status.text(), "抓取完成：Pixiv 更新 10 件")
    finally:
        close_dialog(dlg)


# ---------------------------------------------------------------------------
# 3. status endpoint transient failures (first poll + with previous progress)
# ---------------------------------------------------------------------------
def run_status_retry(c, tmp):
    print("\n[3] /api/crawler/status transient failure: retry, retain old progress, recover")
    api = ProgressAPI()
    api.works = api._make_works(12)
    api.artist_data["crawler_count"] = 12
    dlg, shell = open_dialog(api, tmp, 1440, 1000)
    try:
        before = progress_snapshot(dlg)
        changes: list[int] = []
        dlg.changed.connect(lambda: changes.append(1))
        api.crawler_status_data = running_status(done=30, total=120, message="Pixiv：下载图片 30 / 120")
        dlg._start_crawl()
        base.drain(shell, dlg)
        process()
        changes.clear()

        # first poll: status endpoint down -> detail state still says running, keep polling with Chinese retry hint
        api.fail_next("get", STATUS_PATH, "状态接口连接失败")
        poll(dlg, shell)
        c.ok("retry1: still running from detail crawler_state", dlg._crawler_running)
        c.contains("retry1: error recorded", dlg._crawl_status_error, "状态接口连接失败")
        txt = dlg.crawl_progress_text.text()
        c.contains("retry1: stage fallback from detail state", txt, "阶段：正在抓取 Pixiv 作品")
        c.contains("retry1: retry hint shown", txt, "状态刷新暂时失败，正在自动重试")
        c.ok("retry1: no stale progress bar invented", not dlg.crawl_progress.isVisible())
        c.ok("retry1: progress text visible", dlg.crawl_progress_text.isVisible())
        c.contains("retry1: notice carries retry wording", dlg.crawl_status.text(), "状态刷新暂时失败")
        c.ok("retry1: badge visible", dlg.crawler_running_badge.isVisible())
        c.ok("retry1: timer still active", dlg._crawler_poll_timer.isActive())
        c.eq("retry1: no rebuild", dlg._work_grid, before["grid"])
        c.eq("retry1: no changed emit", changes, [])

        # next poll recovers with real progress 30/120
        api.crawler_status_data = running_status(done=30, total=120, message="Pixiv：下载图片 30 / 120")
        poll(dlg, shell)
        c.eq("recover1: error cleared", dlg._crawl_status_error, "")
        c.contains("recover1: real progress shown", dlg.crawl_progress_text.text(), "已处理 30 / 120")
        c.ok("recover1: error hint gone", "状态刷新暂时失败" not in dlg.crawl_progress_text.text())
        c.ok("recover1: progress bar visible", dlg.crawl_progress.isVisible())
        c.eq("recover1: bar value 25%", dlg.crawl_progress.value(), 25)
        c.ok("recover1: timer active", dlg._crawler_poll_timer.isActive())
        assert_same_snapshot(c, "recover1", before, dlg)

        # second failure: keep last progress + bar, clearly marked as stale/retrying
        api.fail_next("get", STATUS_PATH, "读取超时")
        poll(dlg, shell)
        txt = dlg.crawl_progress_text.text()
        c.contains("retry2: previous done retained", txt, "已处理 30 / 120")
        c.contains("retry2: retry hint with stale note", txt, "状态刷新暂时失败，正在自动重试（显示上次进度）")
        c.contains("retry2: error recorded", dlg._crawl_status_error, "读取超时")
        c.ok("retry2: progress bar retained visible", dlg.crawl_progress.isVisible())
        c.eq("retry2: progress bar retained value", dlg.crawl_progress.value(), 25)
        c.ok("retry2: still running", dlg._crawler_running)
        c.ok("retry2: timer active", dlg._crawler_poll_timer.isActive())
        c.eq("retry2: no changed emit", changes, [])
        assert_same_snapshot(c, "retry2", before, dlg)

        # recover again 60/120
        api.crawler_status_data = running_status(done=60, total=120, message="Pixiv：下载图片 60 / 120")
        poll(dlg, shell)
        c.eq("recover2: error cleared", dlg._crawl_status_error, "")
        c.contains("recover2: done advances", dlg.crawl_progress_text.text(), "已处理 60 / 120")
        c.eq("recover2: bar value 50%", dlg.crawl_progress.value(), 50)
        c.ok("recover2: timer active", dlg._crawler_poll_timer.isActive())
        assert_same_snapshot(c, "recover2", before, dlg)

        # XSS-ish server text stays literal plain text in QLabel (no rich text evaluation)
        api.crawler_status_data = running_status(done=61, total=120,
            message="<img src=x onerror=alert(1)>Pixiv：下载图片 <b>61</b> / 120")
        poll(dlg, shell)
        c.eq("xss: progress label is plain text", dlg.crawl_progress_text.textFormat(), Qt.PlainText)
        c.contains("xss: markup rendered literally", dlg.crawl_progress_text.text(), "<img src=x onerror=alert(1)>")
        c.contains("xss: bold markup literal", dlg.crawl_progress_text.text(), "<b>61</b>")
        c.eq("xss: progress value still parsed from message", dlg.crawl_progress.value(), 51)
    finally:
        close_dialog(dlg)


# ---------------------------------------------------------------------------
# 4. completion failure + cancel status
# ---------------------------------------------------------------------------
def run_failure_states(c, tmp):
    print("\n[4] crawl completion failure -> red notice/toast; cancelled -> warning")
    for st_name, want_text, want_kind, toast_kind in (
        ("error", "抓取失败：Pixiv 页面解析失败，请稍后重试。", "error", "error"),
        ("cancelled", "抓取任务已停止，作品列表已刷新。", "warn", "warn"),
    ):
        api = ProgressAPI()
        api.works = api._make_works(8)
        api.artist_data["crawler_count"] = 8
        dlg, shell = open_dialog(api, tmp, 1440, 1000)
        try:
            api.crawler_status_data = running_status(done=10, total=50, message="Pixiv：加载作品 10 / 50")
            dlg._start_crawl()
            base.drain(shell, dlg)
            process()
            api.crawler_state = {"running": False, "status": st_name, "message": want_text.replace("抓取失败：", "")}
            api.crawler_status_data = done_status(status=st_name, count=0, message=want_text.replace("抓取失败：", ""))
            toast_before = len(shell.toasts)
            poll(dlg, shell)
            c.ok("%s: crawling flag cleared" % st_name, not dlg._crawler_running)
            c.ok("%s: timer stopped" % st_name, not dlg._crawler_poll_timer.isActive())
            c.ok("%s: progress bar hidden" % st_name, not dlg.crawl_progress.isVisible())
            c.ok("%s: progress text hidden" % st_name, not dlg.crawl_progress_text.isVisible())
            c.eq("%s: notice text" % st_name, dlg.crawl_status.text(), want_text)
            if st_name == "error":
                c.toast(shell, toast_before, "抓取失败：Pixiv 页面解析失败，请稍后重试。", toast_kind)
            else:
                c.toast(shell, toast_before, "抓取任务已停止，作品列表已刷新。", toast_kind)
            c.ok("%s: start button re-enabled" % st_name, dlg.start_crawl_btn.isEnabled())
        finally:
            close_dialog(dlg)


# ---------------------------------------------------------------------------
# 5. close/reopen while crawl running -> poll restores progress; closing stops timer
# ---------------------------------------------------------------------------
def run_reopen_recovery(c, tmp):
    print("\n[5] reopen while server crawl is running -> timer/status restores progress")
    api = ProgressAPI()
    api.works = api._make_works(18)
    api.artist_data["crawler_count"] = 18
    api.crawler_state = {"running": True, "status": "running", "message": "正在抓取 Pixiv 作品…（重开恢复）"}
    api.artist_data["crawler_state"] = {"running": True, "status": "running", "message": "正在抓取 Pixiv 作品…（重开恢复）"}
    api.crawler_status_data = running_status(done=99, total=240, message="Pixiv：加载作品列表 99 / 240")
    dlg, shell = open_dialog(api, tmp, 960, 700)
    try:
        c.ok("reopen: detail running restored from state", dlg._crawler_running)
        c.ok("reopen: poll timer auto-started", dlg._crawler_poll_timer.isActive())
        c.ok("reopen: running badge visible", dlg.crawler_running_badge.isVisible())
        c.ok("reopen: start button disabled", not dlg.start_crawl_btn.isEnabled())
        c.eq("reopen: button text", dlg.start_crawl_btn.text(), "抓取中…")
        c.ok("reopen: stage placeholder visible before poll", dlg.crawl_progress_text.isVisible())
        c.contains("reopen: fallback stage from detail message", dlg.crawl_progress_text.text(), "阶段：正在抓取 Pixiv 作品…（重开恢复）")
        c.eq("reopen: no status call in init (waits poll interval)", len(status_calls(api)), 0)
        before = progress_snapshot(dlg)
        changes: list[int] = []
        dlg.changed.connect(lambda: changes.append(1))

        poll(dlg, shell)
        c.eq("reopen poll: status fetched", len(status_calls(api)), 1)
        c.contains("reopen poll: stage restored", dlg.crawl_progress_text.text(), "阶段：Pixiv：加载作品列表 99 / 240")
        c.contains("reopen poll: done/total restored", dlg.crawl_progress_text.text(), "已处理 99 / 240")
        c.eq("reopen poll: bar value 41%", dlg.crawl_progress.value(), 41)
        c.ok("reopen poll: bar visible", dlg.crawl_progress.isVisible())
        c.ok("reopen poll: timer still active", dlg._crawler_poll_timer.isActive())
        c.eq("reopen poll: no changed emit while running", changes, [])
        assert_same_snapshot(c, "reopen poll", before, dlg)

        api.crawler_status_data = running_status(done=100, total=240, message="Pixiv：加载作品列表 100 / 240")
        poll(dlg, shell)
        c.contains("reopen poll2: progress advances", dlg.crawl_progress_text.text(), "已处理 100 / 240")
        assert_same_snapshot(c, "reopen poll2", before, dlg)
    finally:
        close_dialog(dlg)
        c.ok("close: polling timer stopped after dialog close", not dlg._crawler_poll_timer.isActive())


# ---------------------------------------------------------------------------
# 6. Pixiv autofill: non-digit handle in pixiv_id must still fill numeric artist.id suffix
# ---------------------------------------------------------------------------
def run_autofill_handles(c, tmp):
    print("\n[6] Pixiv autofill with non-digit handles / numeric priorities / existing target")
    cases = [
        ("non-digit handle", "pixiv_31874437", "komachan_ai", [], "31874437"),
        ("non-digit handle with unicode-ish suffix", "pixiv_126793148", "Po2y_pixiv", {}, "126793148"),
        ("numeric suffix wins over different numeric pixiv_id", "pixiv_12345678", "999", [], "12345678"),
        ("URL-shaped non-digit pixiv_id still uses suffix", "pixiv_777777", "https://www.pixiv.net/users/777", {}, "777777"),
        ("plain numeric pixiv_id still works", "pixiv_90000001", "90000001", [], "90000001"),
        ("existing target is never overwritten", "pixiv_43955344", "heyg8222", ["111222"], "111222"),
    ]
    for label, aid, raw_pixiv_id, targets, want in cases:
        api = ProgressAPI()
        api.artist_data["id"] = aid
        api.artist_data["pixiv_id"] = raw_pixiv_id
        api.artist_data["crawler_targets"] = {"pixiv": list(targets)} if targets else {"pixiv": []}
        api.works = api._make_works(2)
        dlg, shell = open_dialog(api, tmp, 960, 700)
        try:
            row = dlg._target_rows["pixiv"]
            c.eq("%s: target autofilled" % label, row["edit"].text(), want)
            c.eq("%s: no target error" % label, row["error"].text(), "")
            c.eq("%s: error registry empty" % label, dlg._target_errors.get("pixiv", ""), "")
            c.ok("%s: not marked dirty" % label, not dlg._targets_dirty)
            c.ok("%s: autofill marked done" % label, dlg._pixiv_autofill_done)
            c.ok("%s: no PATCH triggered by autofill" % label, not [x for x in api.calls if x[0] in ("patch", "post")])
        finally:
            close_dialog(dlg)


def main():
    print("repo:", ROOT)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    apply_app_theme(app)
    SHOTS.mkdir(parents=True, exist_ok=True)
    c = base.Check()
    try:
        with tempfile.TemporaryDirectory(prefix="task39_progress_") as tmp:
            run_running_incremental_eagle(c, tmp)
            run_eagle_grace(c, tmp)
            run_status_retry(c, tmp)
            run_failure_states(c, tmp)
            run_reopen_recovery(c, tmp)
            run_autofill_handles(c, tmp)
    except AssertionError as exc:
        print("\nTEST FAILURE:", exc)
        traceback.print_exc()
        print("FAILED after %d passing checks" % c.n)
        return 1
    except BaseException:
        traceback.print_exc()
        return 2
    result = {
        "suite": "test_qt_artist_dialog_progress",
        "command": "QT_QPA_PLATFORM=offscreen python -X utf8 tools/test_qt_artist_dialog_progress.py",
        "passed": c.n, "failed": 0,
        "finished_at": datetime.now().isoformat(timespec="seconds"),
        "screenshots_dir": str(SHOTS),
        "screenshots": SHOT_LIST,
        "note": "offscreen + in-memory FakeAPI only; no real service, data, Eagle or sockets touched",
    }
    (SHOTS / "test-result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\nALL TASK-39 PROGRESS/POLLING CHECKS PASSED: %d" % c.n)
    print("screenshots:", SHOTS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
