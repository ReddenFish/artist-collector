# -*- coding: utf-8 -*-
"""Offscreen regression for artists_page DSH completion polling (no network/data writes).

Run from repo root:
    python -X utf8 tools/test_qt_dsh_page_poll.py

Covers:
  * fresh page receiving terminal `done` snapshots (two/more frames): no completion
    toast and no silent artist reload (G2 false completion);
  * page that really observed `running` -> `done`: exactly one toast + one silent
    refresh, then repeated terminal polls neither toast nor refresh again;
  * closeEvent lifecycle: `_closed` set and late refresh becomes a no-op; no errors.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.path.isdir("C:/Windows/Fonts"):
    os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from PyQt5.QtWidgets import QApplication  # noqa: E402

import test_qt_taxonomy as tax  # noqa: E402
from qt_app.pages.artists_page import ArtistsPage  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv[:1])
    try:
        from qt_app.theme import apply_app_theme
        apply_app_theme(app)
    except Exception:
        pass

    # --- A) fresh page, terminal done already exists; page never saw running. ---
    api = tax.FakeTaxAPI()
    shell = tax.FakeTaxShell(api)
    page = ArtistsPage(shell)
    api.classify_snap = tax.done_snap(
        started="2026-12-19T09:00:00+08:00", finished="2026-12-19T09:05:00+08:00"
    )
    page.resize(1440, 900)
    page.show()
    page.on_show()
    tax.pump(shell, page, ms=20, rounds=4)

    assert page._loaded and page._closed is False, (page._loaded, page._closed)
    assert not page._dsh_seen_running, page._dsh_seen_running
    reads0 = len(api.of("get", "/api/artists"))
    toast0 = len(shell.toasts)
    count0 = page._count_label.text()
    assert reads0 == 1, ("initial page load read count", reads0)
    assert count0 == "共 3 位画师", count0

    # Two/more terminal frames (first done -> prev becomes done -> next polls).
    for _ in range(3):
        page._poll_dsh_status()
        tax.drain(shell, page)
        tax.pump(shell, page, ms=20, rounds=3)
    reads1 = len(api.of("get", "/api/artists"))
    extra = [x for x in shell.toasts[toast0:] if "DSH 自动分类完成" in x[0]]
    assert reads1 == 1, ("fresh page silently refreshed", reads0, reads1)
    assert not extra, ("fresh page false completion toast", extra)
    assert not page._dsh_notified, page._dsh_notified
    assert not page._dsh_refreshed, page._dsh_refreshed
    assert page._count_label.text() == count0, (count0, page._count_label.text())
    assert not shell.callback_errors, shell.callback_errors
    print("PASS fresh terminal frames: artists_reads=%d toasts_added=%d notified=%s"
          % (reads1, len(extra), sorted(page._dsh_notified)))

    # --- B) page really sees running -> done: one toast, one refresh, no repeats. ---
    started = "2026-12-19T10:40:00+08:00"
    api.classify_snap = tax.running_snap(2, started=started)
    page._poll_dsh_status()
    tax.drain(shell, page)
    tax._process_events()
    assert started in page._dsh_seen_running, page._dsh_seen_running

    api.classify_snap = tax.done_snap(
        started=started, finished="2026-12-19T10:44:00+08:00"
    )
    api.categories_payload.update({"unclassified": 0, "missing_subtags": 0, "classified": 462})
    before = len(api.of("get", "/api/artists"))
    since = len(shell.toasts)
    page._poll_dsh_status()
    tax.drain(shell, page)
    tax.pump(shell, page, ms=20, rounds=4)
    after1 = len(api.of("get", "/api/artists"))
    toasts1 = [x for x in shell.toasts[since:] if "DSH 自动分类完成" in x[0]]
    assert after1 == before + 1, (before, after1)
    assert len(toasts1) == 1, (toasts1, shell.toasts[since:])
    assert page._dsh_btn.text() == "DSH 自动分类（0）", page._dsh_btn.text()

    for _ in range(2):
        page._poll_dsh_status()
        tax.drain(shell, page)
        tax.pump(shell, page, ms=10, rounds=3)
    after2 = len(api.of("get", "/api/artists"))
    toasts2 = [x for x in shell.toasts[since:] if "DSH 自动分类完成" in x[0]]
    assert after2 == after1, ("duplicate terminal poll refreshed again", after1, after2)
    assert len(toasts2) == 1, ("duplicate terminal poll toasted again", len(toasts2))
    assert not shell.callback_errors, shell.callback_errors
    print("PASS running->done: artists_reads=%d->%d->%d toasts=%d callback_errors=%s"
          % (before, after1, after2, len(toasts1), shell.callback_errors))

    # --- C) close lifecycle: _closed true; late refresh keys become no-ops. ---
    page.close()
    tax._process_events()
    assert page._closed is True
    reads_closed = len(api.of("get", "/api/artists"))
    page._dsh_refresh_for_run("late-after-close")
    tax.pump(shell, page, ms=10, rounds=2)
    assert len(api.of("get", "/api/artists")) == reads_closed
    assert "late-after-close" not in page._dsh_refreshed
    assert not shell.callback_errors, shell.callback_errors
    print("PASS close lifecycle: _closed=True late refresh skipped")

    print("DSH PAGE POLL REGRESSION: PASS (151 category checks live in tools/test_qt_category_filter.py)")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        import traceback
        traceback.print_exc()
        print("DSH PAGE POLL REGRESSION: FAIL")
        sys.exit(1)
