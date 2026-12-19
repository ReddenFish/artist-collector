#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""task-27: embedded/shown ImageViewer + visible prev/next buttons regression.

Runs fully offscreen against the REAL viewer widget and real local crawler image
files (data/crawler/works/pixiv_22334948.json, read-only). The shell is a small
fake QWidget with the same overlay-host contract as qt_app.shell.MainWindow
(host widget, hide old overlay, push viewer, restore old overlay on close).

Evidence:
  tools/_probe/qt_viewer/embed/results.json
  app/screenshots/qt/viewer_embedded_1440.png   (1440x900, index 2, both buttons on)
  app/screenshots/qt/viewer_embedded_960.png    (960x700, index 0, prev disabled/visible)
No real data / Eagle / DB / running service is touched.
"""
from __future__ import annotations

import inspect
import json
import os
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_LOGGING_RULES", "*.debug=false;qt.qpa.fonts.warning=false")

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "tools" / "_probe" / "qt_viewer" / "embed"
SHOTS = ROOT / "app" / "screenshots" / "qt"
OUT.mkdir(parents=True, exist_ok=True)
SHOTS.mkdir(parents=True, exist_ok=True)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PyQt5.QtCore import QPoint, QRect, QSize, QTimer, Qt  # noqa: E402
from PyQt5.QtGui import QColor, QFont, QPainter  # noqa: E402
from PyQt5.QtTest import QTest  # noqa: E402
from PyQt5.QtWidgets import QApplication, QDialog, QLabel, QVBoxLayout, QWidget  # noqa: E402

from qt_app.api import ApiClient  # noqa: E402
from qt_app.images import ImageStore  # noqa: E402
from qt_app.shell import MainWindow  # noqa: E402
from qt_app.theme import apply_app_theme  # noqa: E402
from qt_app.widgets.image_viewer import ImageViewerDialog  # noqa: E402

checks = []
errors = []
SAMPLES = 12
DATA_FILE = ROOT / "data" / "crawler" / "works" / "pixiv_22334948.json"


def check(name, ok, detail=None):
    checks.append({"name": name, "ok": bool(ok), "detail": detail})
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else " => " + repr(detail)[:1200]), flush=True)


def section(title):
    print("\n== " + title + " ==", flush=True)


def pump(app, seconds=0.15):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.008)


def wait_until(app, cond, timeout=20.0, label=""):
    t0 = time.time()
    while time.time() - t0 < timeout:
        app.processEvents()
        try:
            if cond():
                return True
        except Exception:
            pass
        time.sleep(0.02)
    print("TIMEOUT wait:", label, flush=True)
    return False


def rect_in(widget, ancestor):
    try:
        tl = widget.mapTo(ancestor, QPoint(0, 0))
        return QRect(tl, widget.size())
    except Exception:
        return QRect()


def intersects(a, b):
    return a.isValid() and b.isValid() and a.intersects(b)


def focus_snapshot(dlg):
    fw = QApplication.focusWidget()
    inside = fw is dlg or (fw is not None and dlg.isAncestorOf(fw))
    return {
        "class": (fw.__class__.__name__ if fw is not None else None),
        "objectName": (fw.objectName() if fw is not None else None),
        "inside": bool(inside),
    }


class FakeShell(QWidget):
    """Small stand-in for MainWindow's overlay host contract (fake/offscreen only)."""

    def __init__(self, width, height):
        super().__init__()
        self.setObjectName("fakeShell")
        self.resize(width, height)
        self.api = ApiClient("http://127.0.0.1:9", timeout=0.2)
        self.images = ImageStore(self.api, ROOT / "data", parent=self)
        self.toasts = []
        self.opened = []
        self._tasks = set()
        self._overlay_stack = []
        self._overlay_meta = {}
        self._overlay_host = QWidget(self)
        self._overlay_host.setObjectName("fakeOverlayHost")
        self._overlay_host.setStyleSheet("background: #141518;")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self._overlay_host)
        self._old_overlay = QLabel("旧详情：可返回（fake underlay）", self._overlay_host)
        self._old_overlay.setAlignment(Qt.AlignCenter)
        self._old_overlay.setStyleSheet(
            "background: #191c21; color: #9fb0c8; font-size: 18px; border: 1px solid #2b323c;"
        )
        self._old_overlay.setGeometry(0, 0, width, height)
        self._old_overlay.show()
        self._toast_label = QLabel("", self)

    # -- same surface viewer uses -------------------------------------------
    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._layout_overlays()
        if not self._overlay_stack:
            self._old_overlay.setGeometry(0, 0, self._overlay_host.width(), self._overlay_host.height())

    def overlay_host(self):
        return self._overlay_host

    def run_async(self, fn, on_ok=None, on_err=None, owner=None):
        return MainWindow.run_async(self, fn, on_ok, on_err, owner)

    def toast(self, text, kind="info", msec=2800):
        self.toasts.append((text, kind, msec))

    def open_url(self, url):
        self.opened.append(url)

    # -- mirrors qt_app.shell.MainWindow.open_embedded/_layout_overlays ------
    def _layout_overlays(self):
        for widget in list(self._overlay_stack):
            widget.setGeometry(0, 0, self._overlay_host.width(), self._overlay_host.height())

    def open_embedded(self, dialog, fill=True):
        if dialog in self._overlay_stack:
            dialog.show()
            dialog.raise_()
            return dialog
        dialog.setParent(self._overlay_host)
        dialog.setWindowFlags(Qt.Widget)
        try:
            dialog.setModal(False)
            dialog.setWindowModality(Qt.NonModal)
        except Exception:
            pass
        self._overlay_stack.append(dialog)

        def _closed(*_args, w=dialog):
            self._on_overlay_closed(w)

        try:
            dialog.finished.connect(_closed)
        except Exception:
            pass
        try:
            dialog.closed.connect(_closed)
        except Exception:
            pass
        if len(self._overlay_stack) > 1:
            try:
                self._overlay_stack[-2].hide()
            except Exception:
                pass
        self._old_overlay.hide()
        self._layout_overlays()
        self._overlay_host.show()
        dialog.show()
        dialog.raise_()
        return dialog

    def _on_overlay_closed(self, widget):
        if widget not in self._overlay_stack:
            return
        was_top = self._overlay_stack[-1] is widget
        self._overlay_stack.remove(widget)
        try:
            widget.hide()
            widget.deleteLater()
        except Exception:
            pass
        if was_top and self._overlay_stack:
            prev = self._overlay_stack[-1]
            prev.show()
            prev.raise_()
            self._old_overlay.hide()
            self._layout_overlays()
        elif was_top:
            self._old_overlay.setGeometry(0, 0, self._overlay_host.width(), self._overlay_host.height())
            self._old_overlay.show()
            self._old_overlay.raise_()


def load_items(n=SAMPLES):
    data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    works = data.get("works") or []
    return [dict(w) for w in works[:n]]


def new_dialog(shell, items, index=0, embedded=True):
    closed, finished = [], []
    dlg = ImageViewerDialog(shell, items, index, embedded=embedded, parent=(shell.overlay_host() if embedded else None))
    dlg.closed.connect(lambda: closed.append(1))
    dlg.finished.connect(lambda r: finished.append(int(r)))
    return dlg, closed, finished


def main():
    app = QApplication.instance() or QApplication(sys.argv)
    apply_app_theme(app)
    items = load_items(SAMPLES)
    print("data file:", DATA_FILE, "items:", len(items), flush=True)

    section("API / signature / constructor contract")
    sig = inspect.signature(ImageViewerDialog.__init__)
    params = list(sig.parameters)
    check("signature ImageViewerDialog(shell, items, index=0, embedded=False, parent=None)",
          params == ["self", "shell", "items", "index", "embedded", "parent"]
          and sig.parameters["embedded"].default is False and sig.parameters["parent"].default is None
          and sig.parameters["index"].default == 0, str(sig))
    for attr in ("prepare_embedded", "is_embedded", "closed", "close_viewer", "go_prev", "go_next", "exec_"):
        check("api has " + attr, hasattr(ImageViewerDialog, attr))
    check("real shell.open_viewer passes embedded=True,parent=host",
          "embedded=True, parent=host" in (ROOT / "qt_app" / "shell.py").read_text(encoding="utf-8"))

    shell1440 = FakeShell(1440, 900)
    shell1440.show()
    pump(app, 0.25)
    check("fake host window shown at 1440x900", shell1440.isVisible() and shell1440.size() == QSize(1440, 900),
          (shell1440.size().width(), shell1440.size().height()))

    section("embedded ctor -> host layout, no top-level window, real image load")
    dlg, closed, finished = new_dialog(shell1440, items, 0, embedded=True)
    check("embedded=True: is_embedded(), parent is host", dlg.is_embedded() and dlg.parent() is shell1440.overlay_host())
    check("embedded=True: isWindow()==False, windowType Qt.Widget(0)",
          (not dlg.isWindow()) and int(dlg.windowType()) == 0,
          {"isWindow": dlg.isWindow(), "windowType": int(dlg.windowType()), "flags": int(dlg.windowFlags())})
    check("embedded=True: modal/windowModality cleared",
          (not dlg.isModal()) and int(dlg.windowModality()) == int(Qt.NonModal),
          {"modal": dlg.isModal(), "modality": int(dlg.windowModality())})
    d_top = ImageViewerDialog(shell1440, items[:2], 0)
    check("embedded=False branch keeps top-level Dialog defaults", d_top.isWindow() is True)
    d_top.deleteLater()
    try:
        dlg.exec_()
        exec_guard = False
    except RuntimeError as exc:
        exec_guard = "exec_()" in str(exc)
    except Exception:
        exec_guard = False
        traceback.print_exc()
    check("embedded=True: exec_() raises RuntimeError, no nested loop", exec_guard and not dlg.isVisible())

    shell1440.open_embedded(dlg)
    wait_until(app, lambda: dlg.isVisible() and dlg.is_image_loaded(), 25, "embedded idx0 loaded")
    pump(app, 0.35)
    check("embedded show(): visible, no own native windowHandle, top-level only fake host",
          dlg.isVisible() and dlg.windowHandle() is None and dlg.window() is shell1440,
          {"visible": dlg.isVisible(), "handle": dlg.windowHandle(), "top": dlg.window().__class__.__name__})
    check("embedded fills host: geometry == host rect", dlg.geometry() == shell1440.overlay_host().rect(),
          {"dlg": (dlg.geometry().x(), dlg.geometry().y(), dlg.geometry().width(), dlg.geometry().height()),
           "host": (shell1440.overlay_host().width(), shell1440.overlay_host().height())})
    check("embedded show(): old underlay hidden, stage shows real image 1 loaded",
          (not shell1440._old_overlay.isVisible()) and dlg.is_image_loaded() and dlg.current_index() == 0,
          {"loaded": dlg.is_image_loaded(), "index": dlg.current_index()})
    check("all 12 thumbnail tiles created; visible ones lazy-load",
          dlg.thumbnail_count() == len(items)
          and wait_until(app, lambda: dlg.loaded_thumbnail_count() >= 4, 20, "thumbs >= 4"),
          {"thumbs": dlg.thumbnail_count(), "loaded": dlg.loaded_thumbnail_count()})
    check("bottom strip is visible above the dialog bottom", dlg._strip.isVisible() and dlg._strip.height() > 40,
          {"strip_y": rect_in(dlg._strip, dlg).y(), "strip_h": dlg._strip.height()})

    section("visible prev/next buttons at 1440x900 (no overlap)")
    prev_b, next_b = dlg._prev_btn, dlg._next_btn
    check("buttons exist: objectName viewerPrev/viewerNext, accessible names 上一张/下一张",
          prev_b.objectName() == "viewerPrev" and next_b.objectName() == "viewerNext"
          and "上一张" in prev_b.accessibleName() and "下一张" in next_b.accessibleName(),
          {"prev": prev_b.accessibleName(), "next": next_b.accessibleName()})
    check("1440: both buttons visible & enabled at index 0? prev disabled, next enabled follow index",
          prev_b.isVisible() and next_b.isVisible() and (not prev_b.isEnabled()) and next_b.isEnabled()
          and prev_b.text() == "‹ 上一张" and next_b.text() == "下一张 ›")
    geo = {}
    for tag, shell, d in (("1440", shell1440, dlg),):
        r_prev = rect_in(d._prev_btn, d)
        r_next = rect_in(d._next_btn, d)
        r_close = rect_in(d._close_btn, d)
        r_stage = rect_in(d._stage, d)
        r_media = rect_in(d._media_stack, d)
        r_strip = rect_in(d._strip, d)
        geo[tag] = {
            "prev": [r_prev.x(), r_prev.y(), r_prev.width(), r_prev.height()],
            "next": [r_next.x(), r_next.y(), r_next.width(), r_next.height()],
            "stage": [r_stage.x(), r_stage.y(), r_stage.width(), r_stage.height()],
            "media_stack": [r_media.x(), r_media.y(), r_media.width(), r_media.height()],
            "close": [r_close.x(), r_close.y(), r_close.width(), r_close.height()],
            "strip": [r_strip.x(), r_strip.y(), r_strip.width(), r_strip.height()],
            "dialog": [d.width(), d.height()],
        }
        check("1440: prev/next do NOT overlap media stage / image viewport",
              (not intersects(r_prev, r_stage)) and (not intersects(r_next, r_stage))
              and (not intersects(r_prev, r_media)) and (not intersects(r_next, r_media)),
              geo[tag])
        check("1440: prev/next do NOT overlap close button; all fully inside dialog",
              (not intersects(r_prev, r_close)) and (not intersects(r_next, r_close))
              and d.rect().contains(r_prev) and d.rect().contains(r_next),
              geo[tag])
        check("1440: prev/next do NOT overlap thumbnail strip; both stay >= 32px tall & inside bottom row",
              (not intersects(r_prev, r_strip)) and (not intersects(r_next, r_strip))
              and r_prev.height() >= 32 and r_next.height() >= 32
              and r_prev.bottom() <= r_strip.top() and r_next.bottom() <= r_strip.top(),
              geo[tag])
        check("1440: prev/next are in bottom caption row (parent is _bottom), close button unaffected",
              d._prev_btn.parent() is d._bottom and d._next_btn.parent() is d._bottom and r_close.width() == 36,
              geo[tag])

    section("button click / keyboard / boundary state / focus")
    check("index 0: prev disabled, next enabled", (not prev_b.isEnabled()) and next_b.isEnabled())
    prev_b.click()
    pump(app, 0.2)
    check("click disabled prev at index 0: stays index 0", dlg.current_index() == 0, dlg.current_index())
    next_b.click()
    wait_until(app, lambda: dlg.current_index() == 1 and dlg.is_image_loaded(), 15, "idx1 after next click")
    pump(app, 0.25)
    check("click next -> index 1, both enabled, counter 02 / 12, focus inside viewer",
          dlg.current_index() == 1 and prev_b.isEnabled() and next_b.isEnabled()
          and dlg._counter_label.text().replace(" ", "") == "02/12" and focus_snapshot(dlg)["inside"],
          {"state": dlg.get_state() if hasattr(dlg, "get_state") else dlg.current_index(),
           "counter": dlg._counter_label.text(), "focus": focus_snapshot(dlg)})
    prev_b.click()
    wait_until(app, lambda: dlg.current_index() == 0 and dlg.is_image_loaded(), 15, "idx0 after prev click")
    pump(app, 0.2)
    check("click prev -> index 0, prev disabled again, next enabled", dlg.current_index() == 0
          and (not prev_b.isEnabled()) and next_b.isEnabled())
    # keyboard shared with buttons
    QTest.keyClick(dlg, Qt.Key_Right)
    wait_until(app, lambda: dlg.current_index() == 1 and dlg.is_image_loaded(), 15, "idx1 after ArrowRight")
    pump(app, 0.15)
    check("ArrowRight -> index 1; buttons enabled; focus still inside",
          dlg.current_index() == 1 and prev_b.isEnabled() and next_b.isEnabled() and focus_snapshot(dlg)["inside"])
    QTest.keyClick(dlg, Qt.Key_Left)
    wait_until(app, lambda: dlg.current_index() == 0 and dlg.is_image_loaded(), 15, "idx0 after ArrowLeft")
    pump(app, 0.15)
    check("ArrowLeft -> index 0; prev disabled but still visible; focus inside",
          dlg.current_index() == 0 and prev_b.isVisible() and (not prev_b.isEnabled()) and focus_snapshot(dlg)["inside"])
    # jump to last via thumbnail (click tile 11 in a visible range)
    dlg.go_to(len(items) - 1)
    wait_until(app, lambda: dlg.current_index() == len(items) - 1 and dlg.is_image_loaded(), 20, "last loaded")
    pump(app, 0.35)
    check("last index: next disabled + visible + tooltip, prev enabled; counter 12 / 12",
          dlg.current_index() == len(items) - 1 and next_b.isVisible() and (not next_b.isEnabled())
          and prev_b.isEnabled() and "最后一张" in next_b.toolTip()
          and dlg._counter_label.text().replace(" ", "") == "12/12",
          {"counter": dlg._counter_label.text(), "nextTip": next_b.toolTip(), "focus": focus_snapshot(dlg)})
    next_b.click()
    pump(app, 0.2)
    check("click disabled next at last: stays last; keyboard ArrowRight stays last (no wrap)",
          dlg.current_index() == len(items) - 1)
    QTest.keyClick(dlg, Qt.Key_Right)
    pump(app, 0.25)
    check("ArrowRight at last: stays last", dlg.current_index() == len(items) - 1)
    prev_b.click()
    wait_until(app, lambda: dlg.current_index() == len(items) - 2 and dlg.is_image_loaded(), 15, "prev from last")
    pump(app, 0.2)
    check("click prev from last -> index 10; both enabled", dlg.current_index() == len(items) - 2
          and prev_b.isEnabled() and next_b.isEnabled())
    # active thumbnail and counter follow buttons, keyboard clicks equivalent
    active_tiles = [t for t in dlg._thumbs if getattr(t, "_active", False)]
    check("active thumbnail highlight follows index 10 (exactly one active tile)",
          len(active_tiles) == 1 and active_tiles[0] is dlg._thumbs[dlg.current_index()],
          {"active_tiles": len(active_tiles), "index": dlg.current_index()})

    section("hide()/show() round-trip keeps viewer + old underlay safe")
    keep_idx = dlg.current_index()
    was_loaded = dlg.is_image_loaded()
    dlg.hide()
    pump(app, 0.3)
    check("hide(): hidden but NOT closed; no closed/finished signal emitted yet",
          (not dlg.isVisible()) and (not dlg._closed) and closed == [] and finished == [],
          {"closed": closed, "finished": finished, "closed_attr": dlg._closed})
    check("hidden viewer keeps index and loaded image (resources not destroyed)",
          dlg.current_index() == keep_idx and dlg.is_image_loaded() == was_loaded)
    shell1440._old_overlay.show()
    pump(app, 0.15)
    shell1440._old_overlay.hide()
    dlg.show()
    wait_until(app, lambda: dlg.isVisible() and dlg.is_image_loaded(), 10, "reshow viewer")
    pump(app, 0.3)
    check("show() again: visible, same index/image, same preview, buttons still enabled correctly, no duplicate close",
          dlg.isVisible() and dlg.current_index() == keep_idx and dlg.is_image_loaded()
          and prev_b.isEnabled() and next_b.isEnabled() and closed == [] and finished == [],
          {"closed": closed, "finished": finished, "geom": (dlg.width(), dlg.height())})

    section("1440 screenshot evidence (index 2, both nav buttons enabled)")
    dlg.go_to(2)
    wait_until(app, lambda: dlg.current_index() == 2 and dlg.is_image_loaded(), 20, "idx2 loaded for 1440 shot")
    wait_until(app, lambda: dlg.loaded_thumbnail_count() >= 4, 15, "thumbs for 1440 shot")
    pump(app, 0.45)
    # Re-assert no overlap in the screenshot state as well.
    r_prev = rect_in(prev_b, dlg); r_next = rect_in(next_b, dlg)
    r_stage = rect_in(dlg._stage, dlg); r_close = rect_in(dlg._close_btn, dlg)
    check("1440 screenshot state: buttons visible, enabled, no overlap stage/close",
          prev_b.isVisible() and next_b.isVisible() and prev_b.isEnabled() and next_b.isEnabled()
          and not intersects(r_prev, r_stage) and not intersects(r_next, r_stage)
          and not intersects(r_prev, r_close) and not intersects(r_next, r_close),
          {"prev": [r_prev.x(), r_prev.y(), r_prev.width(), r_prev.height()],
           "next": [r_next.x(), r_next.y(), r_next.width(), r_next.height()]})
    shot1440 = SHOTS / "viewer_embedded_1440.png"
    pm1440 = shell1440.grab()
    ok1440 = pm1440.save(str(shot1440))
    check("viewer_embedded_1440.png saved at 1440x900",
          ok1440 and shot1440.exists() and pm1440.width() == 1440 and pm1440.height() == 900,
          {"path": str(shot1440), "size": [pm1440.width(), pm1440.height()], "bytes": shot1440.stat().st_size if shot1440.exists() else 0})

    section("Esc while embedded: closes once, releases filter/resources, restores old underlay")
    closed_before = len(closed); finished_before = len(finished)
    QTest.keyClick(dlg, Qt.Key_Escape)
    ok = wait_until(app, lambda: (not dlg.isVisible()) and len(closed) == closed_before + 1, 8, "Esc closes embedded")
    pump(app, 0.3)
    check("Esc closes embedded viewer (closed=1, finished=1, hidden, _closed=True)",
          ok and len(closed) == closed_before + 1 and len(finished) == finished_before + 1
          and dlg._closed and (not dlg.isVisible()),
          {"closed": len(closed), "finished": len(finished), "closed_attr": dlg._closed,
           "finished_result": finished[-1:]})
    check("after Esc: old underlay visible again; viewer removed from host stack; host stays visible",
          shell1440._old_overlay.isVisible() and dlg not in shell1440._overlay_stack and shell1440.isVisible(),
          {"old": shell1440._old_overlay.isVisible(), "stack": len(shell1440._overlay_stack), "hostvis": shell1440.isVisible()})
    pump(app, 0.35)
    check("closed emitted exactly once even after event loop settles", len(closed) == closed_before + 1 and len(finished) == finished_before + 1)

    section("960x700 embedded: buttons visible, not covering image/close, boundary state")
    shell960 = FakeShell(960, 700)
    shell960.show()
    pump(app, 0.25)
    items960 = LoadItems = items
    dlg960, closed960, finished960 = new_dialog(shell960, items960, 0, embedded=True)
    shell960.open_embedded(dlg960)
    wait_until(app, lambda: dlg960.isVisible() and dlg960.is_image_loaded(), 25, "960 idx0 loaded")
    wait_until(app, lambda: dlg960.loaded_thumbnail_count() >= 3, 15, "960 thumbs")
    pump(app, 0.45)
    p960, n960 = dlg960._prev_btn, dlg960._next_btn
    r_prev = rect_in(p960, dlg960); r_next = rect_in(n960, dlg960)
    r_stage = rect_in(dlg960._stage, dlg960); r_close = rect_in(dlg960._close_btn, dlg960)
    r_strip = rect_in(dlg960._strip, dlg960)
    geo960 = {"dialog": [dlg960.width(), dlg960.height()],
              "prev": [r_prev.x(), r_prev.y(), r_prev.width(), r_prev.height()],
              "next": [r_next.x(), r_next.y(), r_next.width(), r_next.height()],
              "stage": [r_stage.x(), r_stage.y(), r_stage.width(), r_stage.height()],
              "close": [r_close.x(), r_close.y(), r_close.width(), r_close.height()],
              "strip": [r_strip.x(), r_strip.y(), r_strip.width(), r_strip.height()]}
    check("960: embedded fills host 960x700, viewer visible, image + strip loaded",
          dlg960.geometry() == shell960.overlay_host().rect() and dlg960.size() == QSize(960, 700)
          and dlg960.isVisible() and dlg960.is_image_loaded() and dlg960._strip.isVisible(), geo960)
    check("960: prev/next visible (prev disabled at first, next enabled) without overlapping stage/media/close",
          p960.isVisible() and n960.isVisible() and p960.isEnabled() is False and n960.isEnabled()
          and (not intersects(r_prev, r_stage)) and (not intersects(r_next, r_stage))
          and (not intersects(r_prev, r_close)) and (not intersects(r_next, r_close)),
          geo960)
    check("960: buttons fully inside dialog and not covering thumbnail strip; >= 32px tall",
          dlg960.rect().contains(r_prev) and dlg960.rect().contains(r_next)
          and (not intersects(r_prev, r_strip)) and (not intersects(r_next, r_strip))
          and r_prev.height() >= 32 and r_next.height() >= 32 and dlg960._bottom.isVisible(), geo960)
    shot960 = SHOTS / "viewer_embedded_960.png"
    pm960 = shell960.grab()
    ok960 = pm960.save(str(shot960))
    check("viewer_embedded_960.png saved at 960x700", ok960 and shot960.exists()
          and pm960.width() == 960 and pm960.height() == 700,
          {"path": str(shot960), "size": [pm960.width(), pm960.height()], "bytes": shot960.stat().st_size if shot960.exists() else 0})
    # resize in embedded mode -> resizeEvent/layout still valid, no top-level flash
    shell960.resize(1100, 760)
    pump(app, 0.35)
    check("embedded resizeEvent: host resize to 1100x760 followed (dialog fills, still child, no top-level window)",
          dlg960.isVisible() and (not dlg960.isWindow()) and dlg960.windowHandle() is None
          and dlg960.width() == shell960.overlay_host().width()
          and dlg960.height() == shell960.overlay_host().height(),
          {"dialog": [dlg960.width(), dlg960.height()], "host": [shell960.overlay_host().width(), shell960.overlay_host().height()]})
    QTest.keyClick(dlg960, Qt.Key_End)
    wait_until(app, lambda: dlg960.current_index() == len(items960) - 1 and dlg960.is_image_loaded(), 20, "960 End")
    pump(app, 0.25)
    check("960 End: last index, next disabled visible, prev enabled", dlg960.current_index() == len(items960) - 1
          and n960.isVisible() and (not n960.isEnabled()) and p960.isEnabled())

    section("close button / close_viewer() / reject paths -> exactly once, underlay restored")
    p960.click()
    wait_until(app, lambda: dlg960.current_index() == len(items960) - 2 and dlg960.is_image_loaded(), 15, "960 prev click")
    pump(app, 0.2)
    check("960 prev button click -> index 10; both enabled; focus inside", dlg960.current_index() == len(items960) - 2
          and p960.isEnabled() and n960.isEnabled() and focus_snapshot(dlg960)["inside"], focus_snapshot(dlg960))
    dlg960._close_btn.click()
    wait_until(app, lambda: (not dlg960.isVisible()) and len(closed960) == 1, 8, "960 close button")
    pump(app, 0.25)
    check("960 close button (×): closed=1, finished=1, hidden, old underlay visible again",
          len(closed960) == 1 and len(finished960) == 1 and dlg960._closed and shell960._old_overlay.isVisible(),
          {"closed": len(closed960), "finished": len(finished960), "old": shell960._old_overlay.isVisible()})
    shell960.close()

    section("prepare_embedded(host) fallback works for shell TypeError path")
    shellFb = FakeShell(1100, 760)
    shellFb.show()
    pump(app, 0.2)
    dlgFb, closedFb, finishedFb = new_dialog(shellFb, items, 1, embedded=False)
    check("prepare_embedded(): old-style construct before show is top-level, then becomes child",
          dlgFb.isWindow() and dlgFb.prepare_embedded(shellFb.overlay_host()) is dlgFb
          and (not dlgFb.isWindow()) and int(dlgFb.windowType()) == 0 and dlgFb.parent() is shellFb.overlay_host(),
          {"isWindow": dlgFb.isWindow(), "type": int(dlgFb.windowType())})
    shellFb.open_embedded(dlgFb)
    wait_until(app, lambda: dlgFb.isVisible() and dlgFb.is_image_loaded(), 20, "fallback render loaded")
    pump(app, 0.3)
    fb_prev = dlgFb._prev_btn; fb_next = dlgFb._next_btn
    r_p = rect_in(fb_prev, dlgFb); r_n = rect_in(fb_next, dlgFb); r_s = rect_in(dlgFb._stage, dlgFb)
    check("prepare_embedded: visible, no windowHandle, fills host, nav buttons visible & non-overlapping, next enabled at idx1",
          dlgFb.isVisible() and dlgFb.windowHandle() is None and dlgFb.geometry() == shellFb.overlay_host().rect()
          and fb_prev.isVisible() and fb_next.isVisible() and fb_next.isEnabled() and fb_prev.isEnabled()
          and not intersects(r_p, r_s) and not intersects(r_n, r_s))
    dlgFb.close_viewer()
    wait_until(app, lambda: len(closedFb) == 1 and not dlgFb.isVisible(), 8, "fallback close_viewer")
    pump(app, 0.3)
    check("prepare_embedded path: close_viewer()->closed=1, finished=1, underlay restored",
          len(closedFb) == 1 and len(finishedFb) == 1 and shellFb._old_overlay.isVisible() and dlgFb._closed)
    shellFb.close()

    section("hide/show while another overlay sits on top (host contract) does not destroy viewer")
    shellLp = FakeShell(1200, 780)
    shellLp.show()
    pump(app, 0.2)
    dlgLp, closedLp, finishedLp = new_dialog(shellLp, items, 2, embedded=True)
    shellLp.open_embedded(dlgLp)
    wait_until(app, lambda: dlgLp.isVisible() and dlgLp.is_image_loaded(), 20, "loop viewer loaded")
    pump(app, 0.3)
    cover = QLabel("临时上层", shellLp.overlay_host())
    cover.setAlignment(Qt.AlignCenter)
    cover.setStyleSheet("background: #252a32; color: #fff; font-size: 20px;")
    cover.setGeometry(0, 0, 1200, 780)
    dlgLp.hide()
    cover.show()
    pump(app, 0.4)
    check("another overlay on top: viewer hidden but not closed/destroyed", (not dlgLp.isVisible())
          and (not dlgLp._closed) and closedLp == [] and dlgLp.current_index() == 2 and dlgLp.is_image_loaded() == True)
    cover.hide()
    dlgLp.show()
    wait_until(app, lambda: dlgLp.isVisible() and dlgLp.is_image_loaded(), 10, "loop viewer reshown")
    pump(app, 0.3)
    check("top overlay removed + viewer shown again: same index/image, still interactive, no close signals",
          dlgLp.isVisible() and dlgLp.current_index() == 2 and dlgLp.is_image_loaded()
          and closedLp == [] and finishedLp == [] and dlgLp._prev_btn.isEnabled() and dlgLp._next_btn.isEnabled())
    QTest.keyClick(dlgLp, Qt.Key_Escape)
    wait_until(app, lambda: len(closedLp) == 1 and not dlgLp.isVisible(), 8, "loop viewer Esc")
    pump(app, 0.25)
    check("loop viewer then Esc: closes once, underlay restored", len(closedLp) == 1 and len(finishedLp) == 1
          and shellLp._old_overlay.isVisible())
    shellLp.close()

    section("default non-embedded show()/exec_() path still compatible")
    d2, closed2, finished2 = new_dialog(shell1440, items[:3], 1, embedded=False)
    state2 = {}

    def _reject_inside():
        state2["is_window"] = d2.isWindow()
        state2["has_dialog_flag"] = bool(int(d2.windowFlags()) & int(Qt.Dialog))
        state2["visible"] = d2.isVisible()
        d2.reject()

    QTimer.singleShot(450, _reject_inside)
    rc = d2.exec_()
    pump(app, 0.2)
    check("default exec_(): returns Rejected(0), was top-level QDialog while running, closed=1/finished=1",
          rc == int(QDialog.Rejected) and state2.get("is_window") is True and state2.get("has_dialog_flag") is True
          and state2.get("visible") is True and len(closed2) == 1 and len(finished2) == 1 and d2._closed
          and (not d2._in_exec),
          {"rc": rc, "inside": state2, "closed": len(closed2), "finished": len(finished2)})
    d3 = ImageViewerDialog(shell1440, items[:2], 0)
    d3.show()
    pump(app, 0.15)
    check("default show(): legacy top-level window (isWindow True) still works",
          d3.isWindow() is True and d3.isVisible() and d3.windowHandle() is not None)
    d3.reject()
    pump(app, 0.2)

    total = len(checks)
    passed = sum(1 for c in checks if c["ok"])
    result = {
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "suite": "task-27 embedded ImageViewer + nav buttons",
        "platform": os.environ.get("QT_QPA_PLATFORM", ""),
        "passed": passed, "total": total, "errors": errors,
        "screenshots": {"1440": str(SHOTS / "viewer_embedded_1440.png"),
                        "960": str(SHOTS / "viewer_embedded_960.png")},
        "geometry": {"1440": geo, "960": geo960},
        "checks": checks,
    }
    (OUT / "results.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\nSUMMARY passed=%d/%d errors=%d" % (passed, total, len(errors)), flush=True)
    print("RESULTS:", OUT / "results.json", flush=True)
    return 0 if passed == total and not errors else 1


if __name__ == "__main__":
    try:
        rc = main()
    except Exception:
        traceback.print_exc()
        rc = 2
    sys.exit(rc)
