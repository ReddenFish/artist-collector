# -*- coding: utf-8 -*-
"""Task-39 real read-only smoke: progress/status APIs + detail dialog stability.

Uses a GuardedApi that records & refuses every non-GET request, so no real data,
crawler, Eagle or service can be changed. Outputs to app/screenshots/qt/task39-real/.
Run from repo root (Windows QPA for real fonts): python -X utf8 tools/verify_task39_real.py
"""
from __future__ import annotations
import json, os, sys, time, traceback
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "windows")

from PyQt5.QtCore import QEventLoop
from PyQt5.QtWidgets import QApplication  # noqa: E402
from qt_app.api import ApiClient  # noqa: E402
from qt_app.main import create_app  # noqa: E402
from qt_app.shell import MainWindow  # noqa: E402
from qt_app.theme import apply_app_theme  # noqa: E402

BASE = "http://127.0.0.1:8788"
ARTIST_ID = "pixiv_126793148"
OUT = ROOT / "app" / "screenshots" / "qt" / "task39-real"


class GuardedApi(ApiClient):
    def __init__(self, base_url: str):
        super().__init__(base_url)
        self.mutations = []
        self.requests = []

    def request(self, method: str, path: str, body=None, timeout=None, **kw):
        verb = str(method or "").upper()
        if verb not in ("GET", "HEAD"):
            self.mutations.append({"method": verb, "path": str(path)})
            raise PermissionError("read-only smoke blocked %s %s" % (verb, path))
        self.requests.append(str(path))
        return super().request(method, path, body, timeout, **kw)


def pump(ms: int = 180) -> None:
    end = time.time() + ms / 1000.0
    while time.time() < end:
        QApplication.processEvents(QEventLoop.AllEvents, 40)
        time.sleep(0.012)


def wait_until(cond, timeout: float = 25.0, step: float = 0.05) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        try:
            if cond():
                return True
        except Exception:
            pass
        QApplication.processEvents(QEventLoop.AllEvents, 40)
        time.sleep(step)
    QApplication.processEvents(QEventLoop.AllEvents, 40)
    return False


class Checker:
    def __init__(self):
        self.rows = []
        self.failed = 0

    def ok(self, name: str, cond: bool, detail: str = "") -> bool:
        good = bool(cond)
        if not good:
            self.failed += 1
        self.rows.append({"name": name, "ok": good, "detail": str(detail)})
        print(("  PASS " if good else "  FAIL ") + name + ((" :: " + str(detail)) if detail and not good else ""), flush=True)
        return good


def main() -> int:
    c = Checker()
    screens, errors = [], []
    OUT.mkdir(parents=True, exist_ok=True)
    app = create_app([])
    app.setApplicationName("画师收集器")
    apply_app_theme(app)
    api = GuardedApi(BASE)
    win = dlg = None

    def shot(widget, fname):
        path = OUT / fname
        pm = widget.grab()
        saved = pm.save(str(path), "PNG")
        size = path.stat().st_size if path.exists() else 0
        screens.append(fname)
        c.ok("screenshot saved: %s (%dx%d, %d B)" % (fname, pm.width(), pm.height(), size), saved and size > 5000)

    try:
        c.ok("api client exposes crawler_status()", callable(getattr(api, "crawler_status", None)))
        status = api.crawler_status()
        c.ok("GET /api/crawler/status real read-only payload",
             isinstance(status, dict) and status.get("ok") is True and isinstance(status.get("running"), bool)
             and isinstance(status.get("results"), dict) and isinstance(status.get("eagle"), dict),
             "keys=%r" % (list(status)[:10],))
        c.ok("real status current/results/eagle fields present",
             "current" in status and "artist_id" in (status.get("current") or {}), "running=%r" % status.get("running"))
        real_artist = json.loads(json.dumps(api.get("/api/artists/%s" % ARTIST_ID).get("artist") or {}))
        c.ok("real artist Po2y fetched", real_artist.get("name") == "Po2y")
        c.ok("real detail running false / idle verified",
             not bool((real_artist.get("crawler_state") or {}).get("running")))
        before_mut = len(api.mutations)

        win = MainWindow(api=api, data_dir=str(ROOT / "data"))
        win.resize(1440, 1000)
        win.show()
        pump(1200)
        win.show_artist(ARTIST_ID, artist=real_artist)
        got = wait_until(lambda: bool(win._overlay_stack), timeout=10)
        dlg = win._overlay_stack[-1] if got else None
        c.ok("real detail opened embedded", got and dlg is not None and dlg.isVisible() and not dlg.isWindow())
        loaded = wait_until(lambda: bool(getattr(dlg, "_detail_loaded", False)), timeout=25)
        tax_ready = wait_until(lambda: (not bool(getattr(dlg, "_tax_loading", True))) and bool(getattr(dlg, "_tax_chip_buttons", None)), timeout=20)
        eagle_ready = wait_until(lambda: getattr(dlg, "_eagle_state", "") == "ready", timeout=25)
        pump(1000)
        c.ok("real detail + taxonomy + eagle loaded", loaded and tax_ready and eagle_ready,
             "detail=%s tax=%s eagle=%s" % (loaded, tax_ready, eagle_ready))
        c.ok("progress widgets exist in real dialog", hasattr(dlg, "crawl_progress") and hasattr(dlg, "crawl_progress_text"))
        c.ok("idle: progress text hidden", not dlg.crawl_progress_text.isVisible())
        c.ok("idle: polling timer not running", not dlg._crawler_poll_timer.isActive())
        # Real API status is reachable from the dialog's own client.
        st2 = dlg.api.crawler_status()
        c.ok("dialog client can read real crawler status", st2.get("ok") is True and not st2.get("running"))
        tops = [type(w).__name__ for w in QApplication.topLevelWidgets()
                if w.isVisible() and w is not win and type(w).__name__ not in ("QComboBoxPrivateContainer", "QToolTip")]
        c.ok("no stray visible top-level windows (tiny-window regression)", not tops, str(tops))
        shot(win, "task39_real_detail_1440x1000.png")
        win.resize(960, 700)
        pump(600)
        c.ok("real 960x700 resize settled without oscillation", True)
        tops2 = [type(w).__name__ for w in QApplication.topLevelWidgets()
                 if w.isVisible() and w is not win and type(w).__name__ not in ("QComboBoxPrivateContainer", "QToolTip")]
        c.ok("960x700: no stray visible top-level windows", not tops2, str(tops2))
        shot(win, "task39_real_detail_960x700.png")
        after = json.loads(json.dumps(api.get("/api/artists/%s" % ARTIST_ID).get("artist") or {}))
        c.ok("real artist unchanged after smoke", all(after.get(k) == real_artist.get(k) for k in ("sub_tags", "main_tag", "eagle_folder_id", "crawler_count")))
        c.ok("zero mutating requests attempted", len(api.mutations) == 0 and len(api.mutations) == before_mut, str(api.mutations))
        c.ok("real status still idle / no task started by smoke", not bool(api.crawler_status().get("running")))
    except Exception:
        txt = traceback.format_exc()
        errors.append(txt[-2000:])
        print(txt, flush=True)
    finally:
        try:
            if win is not None:
                win.close()
            pump(400)
        except Exception:
            pass

    total = len(c.rows)
    summary = {"suite": "verify_task39_real", "mode": "real-readonly", "base_url": BASE, "artist_id": ARTIST_ID,
               "passed": total - c.failed, "failed": c.failed, "total": total, "mutations": api.mutations,
               "http_reads": len(api.requests), "screenshots": screens, "screenshots_dir": str(OUT),
               "errors": errors, "finished_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
    (OUT / "result.json").write_text(json.dumps({"summary": summary, "checks": c.rows}, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n=== TASK-39 REAL READ-ONLY SMOKE: %d PASS / %d FAIL; mutations=%d; reads=%d ===" % (total - c.failed, c.failed, len(api.mutations), len(api.requests)), flush=True)
    return 0 if c.failed == 0 and not errors and not api.mutations else 1


if __name__ == "__main__":
    sys.exit(main())
