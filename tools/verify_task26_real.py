# -*- coding: utf-8 -*-
"""Task-26 real read-only smoke for the artist detail dialog (Windows QPA).

Reads the live service on 127.0.0.1:8788 through a GuardedApi whose non-GET
methods raise and are recorded: no PATCH/POST/DELETE can reach the real data.
Screenshots + result.json are written under app/screenshots/qt/task26-real/.

Run from repo root (needs a visible Windows desktop for real fonts):
    python -X utf8 tools/verify_task26_real.py
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "windows")

from PyQt5.QtCore import QEventLoop, QPoint, Qt  # noqa: E402
from PyQt5.QtWidgets import QApplication, QLabel, QPushButton  # noqa: E402

from qt_app.api import ApiClient  # noqa: E402
from qt_app.main import create_app  # noqa: E402
from qt_app.shell import MainWindow  # noqa: E402
from qt_app.theme import apply_app_theme  # noqa: E402

BASE = "http://127.0.0.1:8788"
ARTIST_ID = "pixiv_126793148"  # Po2y: Eagle linked, 18 crawled works, 6 reps, 插画师
OUT = ROOT / "app" / "screenshots" / "qt" / "task26-real"
OUT.mkdir(parents=True, exist_ok=True)


class GuardedApi(ApiClient):
    """ApiClient that records & refuses every mutating HTTP method."""

    def __init__(self, base_url: str):
        super().__init__(base_url)
        self.mutations: list[dict] = []
        self.requests: list[str] = []

    def request(self, method: str, path: str, body=None, timeout=None, **kw):
        verb = str(method or "").upper()
        if verb not in ("GET", "HEAD"):
            self.mutations.append({"method": verb, "path": str(path), "body": body})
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
        self.rows: list[dict] = []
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
    screens: list[str] = []
    notes: list[str] = []
    errors: list[str] = []
    app = create_app([])
    app.setApplicationName("画师收集器")
    apply_app_theme(app)
    api = GuardedApi(BASE)
    win = None
    dlg = None

    def shot(widget, fname: str) -> None:
        path = OUT / fname
        pm = widget.grab()
        saved = pm.save(str(path), "PNG")
        size = path.stat().st_size if path.exists() else 0
        screens.append(fname)
        c.ok("screenshot saved: %s (%dx%d, %d B)" % (fname, pm.width(), pm.height(), size),
             saved and size > 5000, "saved=%r size=%d" % (saved, size))

    def guard(fn):
        try:
            fn()
        except Exception:
            txt = traceback.format_exc()
            errors.append(txt[-1800:])
            print(txt, flush=True)

    try:
        win = MainWindow(api=api, data_dir=str(ROOT / "data"))
        win.move(40, 20)
        win.resize(1440, 1000)
        win.show()
        win.raise_()
        pump(1500)
        c.ok("main window visible 1440x1000", win.isVisible() and win.width() == 1440 and win.height() == 1000,
             "%dx%d" % (win.width(), win.height()))

        real_artist = json.loads(json.dumps(api.get("/api/artists/%s" % ARTIST_ID).get("artist") or {}))
        c.ok("real artist fetched read-only: Po2y / 插画师 / eagle linked",
             real_artist.get("name") == "Po2y" and real_artist.get("main_tag") == "插画师"
             and bool(real_artist.get("eagle_folder_id")), repr(real_artist.get("name")))
        notes.append("artist=%s name=%s eagle_folder_id=%s crawler_count=%s reps=%d" % (
            ARTIST_ID, real_artist.get("name"), real_artist.get("eagle_folder_id"),
            real_artist.get("crawler_count"), len(real_artist.get("representative_works") or [])))

        win.show_artist(ARTIST_ID, artist=real_artist)
        got = wait_until(lambda: bool(win._overlay_stack), timeout=10)
        dlg = win._overlay_stack[-1] if got else None
        c.ok("show_artist embeds ArtistDetailDialog in MainWindow", got and dlg is not None and dlg.isVisible()
             and dlg.parent() is win.overlay_host() and not dlg.isWindow(), type(dlg).__name__ if dlg else "")
        loaded = wait_until(lambda: bool(getattr(dlg, "_detail_loaded", False)), timeout=25)
        tax_ready = wait_until(lambda: (not bool(getattr(dlg, "_tax_loading", True)))
                               and bool(getattr(dlg, "_tax_chip_buttons", None)), timeout=20)
        eagle_ready = wait_until(lambda: getattr(dlg, "_eagle_state", "") == "ready", timeout=25)
        pump(1200)
        c.ok("detail + taxonomy + Eagle loaded from real API", loaded and tax_ready and eagle_ready,
             "detail=%s tax=%s eagle=%s detail_err=%r tax_err=%r eagle_err=%r" % (
                 loaded, tax_ready, eagle_ready, getattr(dlg, "_detail_error", ""),
                 getattr(dlg, "_tax_error", ""), getattr(dlg, "_eagle_error", "")))
        tops = [type(w).__name__ for w in QApplication.topLevelWidgets()
                if w.isVisible() and w is not win and type(w).__name__ not in ("QComboBoxPrivateContainer", "QToolTip")]
        c.ok("visible top-level windows: only MainWindow (embedded, no flash dialog)", not tops, str(tops))

        # --- header / taxonomy single-set editor -------------------------------
        name_w = dlg.findChild(QLabel, "dtProfileName")
        main_w = dlg.findChild(QLabel, "dtMainTag")
        c.ok("real name Po2y visible", name_w is not None and "Po2y" in str(name_w.text()), str(name_w.text()) if name_w else "missing")
        c.ok("main tag shown as 画师 (canonical 插画师)", main_w is not None and "画师" in str(main_w.text()),
             str(main_w.text()) if main_w else "missing")
        chips = dlg._tax_chip_buttons
        saved_subs = list(real_artist.get("sub_tags") or [])
        c.ok("single-set chips populated from real /api/categories (>=20)", len(chips) >= 20, "chips=%d keys=%r" % (len(chips), list(chips)[:8]))
        c.ok("saved sub_tags chips checked: %r" % saved_subs,
             all(k in chips and chips[k].isChecked() for k in saved_subs) and
             sum(1 for b in chips.values() if b.isChecked()) == len(saved_subs),
             "checked=%r" % [k for k, b in chips.items() if b.isChecked()])
        c.ok("chip labels carry counts from API counts map",
             any(chips[k].text().replace(k, "").strip().isdigit() for k in chips),
             "sample=%r" % ([chips[k].text() for k in list(chips)[:4]]))
        c.ok("taxonomy clean on load (save/discard disabled, no dirty)",
             not dlg._tax_is_dirty() and not dlg.tax_save_btn.isEnabled() and not dlg.tax_discard_btn.isEnabled())
        c.ok("categories payload includes single-set groups and counts",
             bool(getattr(dlg, "_tax_groups", None)) and bool(getattr(dlg, "_tax_counts", None)),
             "groups=%d counts=%d" % (len(dlg._tax_groups), len(dlg._tax_counts)))
        c.ok("initial taxonomy edit made zero mutations", not api.mutations)

        # --- draft toggle + discard (never save against real data) -------------
        toggle_key = next((k for k in chips if k not in saved_subs), None)
        c.ok("has an unselected built-in chip to toggle", toggle_key is not None, repr(toggle_key))
        if toggle_key:
            chips[toggle_key].click()
            pump(180)
            c.ok("chip toggle adds to draft + marks dirty + enables save/discard",
                 toggle_key in dlg._tax_draft_subs and dlg._tax_is_dirty()
                 and dlg.tax_save_btn.isEnabled() and dlg.tax_discard_btn.isEnabled(),
                 "draft=%r" % dlg._tax_draft_subs)
        dlg.tax_discard_btn.click()
        pump(180)
        c.ok("discard restores saved sub_tags and clean state",
             list(dlg._tax_draft_subs) == saved_subs and not dlg._tax_is_dirty()
             and not dlg.tax_save_btn.isEnabled() and not dlg.tax_discard_btn.isEnabled(),
             "draft=%r checked=%r" % (dlg._tax_draft_subs, [k for k, b in chips.items() if b.isChecked()]))
        c.ok("no PATCH sent while toggling/discarding", len(api.mutations) == 0, repr(api.mutations[:2]))

        # --- per-platform crawl controls (read-only checks) ---------------------
        rows = getattr(dlg, "_target_rows", {})
        c.ok("8 platform rows built with edit + visit + per-platform 抓取 button",
             len(rows) == 8 and all({"edit", "open", "crawl"} <= set(r) for r in rows.values()),
             "platforms=%r" % list(rows))
        pix = rows.get("pixiv") or {}
        c.ok("pixiv target auto-displays 126793148", pix.get("edit") is not None and pix.get("edit").text() == "126793148",
             repr(pix.get("edit").text()) if pix.get("edit") is not None else "missing")
        c.ok("per-platform row crawl button enabled and labelled 抓取 (ready state)",
             pix.get("crawl") is not None and pix["crawl"].isEnabled() and pix["crawl"].text() == "抓取",
             repr(pix["crawl"].text()) if pix.get("crawl") is not None else "missing")
        c.ok("global start button enabled '保存并开始抓取'",
             dlg.start_crawl_btn.isEnabled() and dlg.start_crawl_btn.text() == "保存并开始抓取",
             repr(dlg.start_crawl_btn.text()))
        c.ok("real crawler target unchanged in dialog memory; dirty flag false",
             (not dlg._targets_dirty), "targets_dirty=%r" % dlg._targets_dirty)

        # --- Eagle searchable picker: 860 selectable + unlink --------------------
        folders = list(getattr(dlg, "_eagle_folders", []))
        combo = dlg.eagle_combo
        items = combo.all_items()
        c.ok("real Eagle folder list loaded (root skipped; >= 800 selectable)",
             getattr(dlg, "_eagle_state", "") == "ready" and len(folders) >= 800, "folders=%d items=%d" % (len(folders), len(items)))
        folder_ids = {str(f.get("id") or f.get("folder_id") or f.get("folderId") or "").strip() for f in folders}
        current_missing = combo.currentData() not in folder_ids
        expected_items = 1 + len(folders) + (1 if current_missing else 0)
        c.ok("picker = no-link item + selectable folders (+ fallback row if saved folder missing)",
             len(items) == expected_items and items[0]["fid"] == "" and items[0]["text"] == "不关联 Eagle 文件夹",
             "items=%d folders=%d current_missing=%r" % (len(items), len(folders), current_missing))
        notes.append("eagle items=%d folders=%d current_missing=%r" % (len(items), len(folders), current_missing))
        c.ok("current selection equals real eagle_folder_id", combo.currentData() == real_artist.get("eagle_folder_id"),
             "current=%r expected=%r" % (combo.currentData(), real_artist.get("eagle_folder_id")))
        c.ok("linked label shows current folder association; save disabled (clean)",
             dlg.eagle_path_label.text().startswith("当前关联：") and ("MXQEVO0194MDQ" in dlg.eagle_path_label.text())
             and not dlg.eagle_save_btn.isEnabled() and not dlg._eagle_dirty,
             "label=%r saveEnabled=%r dirty=%r" % (dlg.eagle_path_label.text(), dlg.eagle_save_btn.isEnabled(), dlg._eagle_dirty))

        # top-of-detail 1440 screenshot
        shot(win, "task26_real_detail_1440.png")

        combo.open_popup()
        pump(260)
        c.ok("Eagle popup opens over embedded dialog", combo.popup_visible(), "popup=%r" % combo.popup_visible())
        term = "场景"
        combo.search_edit.setFocus()
        combo.search_edit.setText(term)
        pump(300)
        vis = combo.visible_fids()
        if not vis:
            term = "插画"
            combo.search_edit.setText(term)
            pump(300)
            vis = combo.visible_fids()
        c.ok("typing %r filters the full Eagle list" % term,
             bool(vis) and len(vis) < len(items) and len(vis) == combo._popup_list.count()
             and len(vis) == sum(1 for it in items if str(it.get("text", "")).find(term) >= 0),
             "matches=%d list=%d items=%d" % (len(vis), combo._popup_list.count(), len(items)))
        c.ok("search does not change current selection before choosing", combo.currentData() == real_artist.get("eagle_folder_id"),
             "current=%r" % combo.currentData())
        shot(win, "task26_real_eagle_search_1440.png")
        shot(combo._popup, "task26_real_eagle_popup_1440.png")
        combo.clear_search()
        pump(200)
        c.ok("clearing search restores every row", len(combo.visible_items()) == len(items), "visible=%d" % len(combo.visible_items()))
        combo.close_popup()
        pump(200)
        c.ok("popup closed, selection untouched, Eagle save still disabled",
             not combo.popup_visible() and combo.currentData() == real_artist.get("eagle_folder_id")
             and not dlg.eagle_save_btn.isEnabled(), "selected=%r" % combo.currentData())

        # --- reps live in the LEFT column below archive/links --------------------
        c.ok("representative-works host exists in left column and is visible",
             getattr(dlg, "left_reps_host", None) is not None and dlg.left_reps_host.isVisible()
             and dlg.left_reps_host.height() > 0 and not hasattr(dlg, "right_reps_host"),
             "left_reps=%s height=%s right_reps_attr=%r" % (
                 dlg.left_reps_host.isVisible() if getattr(dlg, "left_reps_host", None) else None,
                 dlg.left_reps_host.height() if getattr(dlg, "left_reps_host", None) else None,
                 hasattr(dlg, "right_reps_host")))
        c.ok("representative works are descendants of the left column host (no duplicate right host)",
             len(dlg.left_reps_host.findChildren(type(win))) >= 0 and dlg.left_reps_host.isAncestorOf(dlg.left_reps_layout.itemAt(0).widget())
             if dlg.left_reps_layout.count() > 0 else False,
             "reps_layout_count=%d" % dlg.left_reps_layout.count())

        # scroll left column to the bottom: reps screenshot at 1440
        left_scroll = getattr(dlg, "left_scroll", None)
        if left_scroll is not None:
            sb = left_scroll.verticalScrollBar()
            sb.setValue(sb.maximum())
            pump(400)
            geo = dlg.left_reps_host.geometry()
            vp = left_scroll.viewport().rect()
            c.ok("at 1440 reps reachable by left-column scroll and not clipped horizontally",
                 geo.width() <= vp.width() and left_scroll.horizontalScrollBar().maximum() == 0,
                 "reps_geo=%s viewport=%s hmax=%d" % (tuple(geo.getRect()), tuple(vp.getRect()), left_scroll.horizontalScrollBar().maximum()))
            shot(win, "task26_real_reps_1440.png")
            sb.setValue(0)
            pump(200)
        else:
            c.ok("left column scroll area present", False, "no left_scroll attribute")

        # --- 960 compact layout ------------------------------------------------
        # MainWindow enforces a 1020px minimum, so temporarily relax it only for
        # this smoke window to exercise the dialog's compact 960px layout.
        orig_min = win.minimumSize()
        notes.append("MainWindow min size=%dx%d; temporarily relaxed to 960x660 for compact smoke" % (orig_min.width(), orig_min.height()))
        win.setMinimumSize(960, 660)
        win.resize(960, 1000)
        pump(900)
        c.ok("window resized to 960x1000", win.width() == 960 and win.height() == 1000, "%dx%d" % (win.width(), win.height()))
        if left_scroll is not None:
            vp = left_scroll.viewport().rect()
            lc = dlg.left_content
            c.ok("960: left column content fits viewport (no horizontal overflow)",
                 lc.width() <= vp.width() and left_scroll.horizontalScrollBar().maximum() == 0,
                 "left_content=%d viewport=%d hmax=%d" % (lc.width(), vp.width(), left_scroll.horizontalScrollBar().maximum()))
            sb = left_scroll.verticalScrollBar()
            sb.setValue(sb.maximum())
            pump(500)
            geo = dlg.left_reps_host.geometry()
            c.ok("960: reps remain in left column, within content width, visible after scroll",
                 dlg.left_reps_host.isVisible() and geo.width() <= vp.width() and geo.width() > 0,
                 "reps=%s geo=%s vp=%s" % (dlg.left_reps_host.isVisible(), tuple(geo.getRect()), tuple(vp.getRect())))
            shot(win, "task26_real_reps_960.png")
            sb.setValue(0)
            pump(300)
        shot(win, "task26_real_detail_960.png")
        win.setMinimumSize(orig_min)

        # --- final read-only invariants ----------------------------------------
        c.ok("ZERO real mutations attempted through GuardedApi", len(api.mutations) == 0, repr(api.mutations[:3]))
        c.ok("all smoke network traffic was GET (%d reads)" % len(api.requests), len(api.requests) > 0, str(len(api.requests)))
        c.ok("no uncaught Python exceptions in smoke", not errors, "errors=%d" % len(errors))

        # confirm the real artist was not modified by comparing a fresh GET
        after = json.loads(json.dumps(api.get("/api/artists/%s" % ARTIST_ID).get("artist") or {}))
        c.ok("real artist record unchanged after smoke (sub_tags/main_tag/eagle)",
             list(after.get("sub_tags") or []) == list(real_artist.get("sub_tags") or [])
             and after.get("main_tag") == real_artist.get("main_tag")
             and after.get("eagle_folder_id") == real_artist.get("eagle_folder_id")
             and (after.get("crawler_count") or 0) == (real_artist.get("crawler_count") or 0),
             "after=%r" % ((after.get("sub_tags"), after.get("main_tag"), after.get("eagle_folder_id")),))
    except Exception:
        txt = traceback.format_exc()
        errors.append(txt[-2200:])
        print(txt, flush=True)

    finally:
        guard(lambda: win is not None and (dlg.reject() if dlg is not None else None) or None)
        pump(500)
        guard(lambda: win.close() if win is not None else None)
        pump(300)

    total = len(c.rows)
    passed = total - c.failed
    summary = {"suite": "verify_task26_real", "mode": "real-readonly", "base_url": BASE,
               "artist_id": ARTIST_ID, "passed": passed, "failed": c.failed, "total": total,
               "mutations": api.mutations, "http_reads": len(api.requests),
               "screenshots": screens, "screenshots_dir": str(OUT),
               "notes": notes, "errors": errors,
               "finished_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
    (OUT / "result.json").write_text(json.dumps({"summary": summary, "checks": c.rows}, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n=== REAL READ-ONLY SMOKE: %d PASS / %d FAIL (total %d); mutations=%d; reads=%d ===" % (
        passed, c.failed, total, len(api.mutations), len(api.requests)), flush=True)
    return 0 if c.failed == 0 and not errors and not api.mutations else 1


if __name__ == "__main__":
    sys.exit(main())
