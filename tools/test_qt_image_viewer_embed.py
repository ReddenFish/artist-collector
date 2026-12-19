#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""task-44: centred-panel-ready ImageViewer + floating arrows + dual close buttons regression.

Runs fully offscreen against the REAL viewer widget and real local crawler image
files (data/crawler/works/pixiv_22334948.json, read-only). The shell is a small
fake QWidget with the same overlay-host contract as qt_app.shell.MainWindow
(host widget, hide old overlay, push viewer, restore old overlay on close).

Evidence:
  tools/_probe/qt_viewer/embed/results.json
  app/screenshots/qt/viewer_panel_1440.png   (1440x900, index 2, floating arrows on)
  app/screenshots/qt/viewer_panel_1920.png   (1920x1080, index 1, floating arrows on)
  app/screenshots/qt/viewer_embedded_960.png (960x700, index 0, disabled left arrow visible)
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
from PyQt5.QtWidgets import QApplication, QDialog, QLabel, QPushButton, QVBoxLayout, QWidget  # noqa: E402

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


def layout_metrics(dlg):
    """Dialog-relative rectangles (x, y, w, h) used by the layout assertions."""
    def _r(widget):
        r = rect_in(widget, dlg)
        return [r.x(), r.y(), r.width(), r.height()]

    return {
        "dialog": [dlg.width(), dlg.height()],
        "header": _r(dlg._header),
        "stage": _r(dlg._stage),
        "media_stack": _r(dlg._media_stack),
        "prev": _r(dlg._prev_btn),
        "next": _r(dlg._next_btn),
        "close_left": _r(dlg._close_left_btn),
        "close_right": _r(dlg._close_btn),
        "zoom_bar": _r(dlg._zoom_bar),
        "title": _r(dlg._title_label),
        "bottom": _r(dlg._bottom),
        "strip": _r(dlg._strip),
    }


def check_floating_layout(tag, dlg, both_enabled=True):
    """Assert the task-44 layout contract for one panel size; returns metrics."""
    m = layout_metrics(dlg)
    r = {k: QRect(*v) for k, v in m.items() if isinstance(v, list) and len(v) == 4}
    p, n = r["prev"], r["next"]
    stage, header = r["stage"], r["header"]
    cl, cr = r["close_left"], r["close_right"]
    title, zoom = r["title"], r["zoom_bar"]
    bottom, strip = r["bottom"], r["strip"]

    check(tag + ": floating prev/next are 46x46 circle arrows inside stage side edges, vertically centred",
          dlg._prev_btn.isVisible() and dlg._next_btn.isVisible()
          and p.width() == 46 and p.height() == 46 and n.width() == 46 and n.height() == 46
          and stage.left() < p.left() and p.right() < stage.left() + 80
          and stage.right() - 80 < n.left() and n.right() < stage.right()
          and abs(p.center().y() - stage.center().y()) <= 2
          and abs(n.center().y() - stage.center().y()) <= 2,
          m)
    check(tag + ": arrows do not overlap header, zoom toolbar, both close buttons or bottom thumbnail strip",
          not intersects(p, header) and not intersects(n, header)
          and not intersects(p, zoom) and not intersects(n, zoom)
          and not intersects(p, cl) and not intersects(p, cr)
          and not intersects(n, cl) and not intersects(n, cr)
          and not intersects(p, bottom) and not intersects(n, bottom)
          and not intersects(p, strip) and not intersects(n, strip),
          {"prev": m["prev"], "next": m["next"], "header": m["header"], "zoom": m["zoom_bar"],
           "close_left": m["close_left"], "close_right": m["close_right"],
           "bottom": m["bottom"], "strip": m["strip"]})
    check(tag + ": both × close buttons visible in header at far left / far right, same height, clear of title",
          cl.width() == 36 and cl.height() == 36 and cr.width() == 36 and cr.height() == 36
          and header.contains(cl.topLeft()) and header.contains(cl.bottomRight())
          and header.contains(cr.topLeft()) and header.contains(cr.bottomRight())
          and cl.center().x() < dlg.width() * 0.2 and cr.center().x() > dlg.width() * 0.8
          and abs(cl.center().y() - cr.center().y()) <= 2
          and not intersects(cl, title) and not intersects(cr, title),
          {"close_left": m["close_left"], "close_right": m["close_right"], "header": m["header"],
           "title": m["title"], "dialog": m["dialog"]})
    if both_enabled:
        check(tag + ": both arrows enabled at an interior item; both remain visible",
              dlg._prev_btn.isEnabled() and dlg._next_btn.isEnabled())
    return m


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

    section("task-44 layout at 1440x900: dual close buttons + floating arrows")
    prev_b, next_b = dlg._prev_btn, dlg._next_btn
    close_l, close_r = dlg._close_left_btn, dlg._close_btn
    check("buttons exist: objectName viewerPrev/viewerNext, glyphs ‹ / ›, accessible names/tooltips preserved",
          prev_b.objectName() == "viewerPrev" and next_b.objectName() == "viewerNext"
          and prev_b.text() == "‹" and next_b.text() == "›"
          and "上一张" in prev_b.accessibleName() and "下一张" in next_b.accessibleName()
          # at index 0 prev is disabled and its tooltip explains the boundary;
          # its ← keyboard hint must return once it becomes enabled (checked at idx 2).
          and ((prev_b.isEnabled() and "←" in prev_b.toolTip())
               or ((not prev_b.isEnabled()) and prev_b.toolTip() == "已经是第一张"))
          and "→" in next_b.toolTip() and next_b.isEnabled(),
          {"prev": (prev_b.text(), prev_b.accessibleName(), prev_b.toolTip()),
           "next": (next_b.text(), next_b.accessibleName(), next_b.toolTip())})
    check("dual close buttons: viewerCloseLeft + viewerClose both ×, tooltip/accessible names, both visible",
          close_l.objectName() == "viewerCloseLeft" and close_r.objectName() == "viewerClose"
          and close_l.text() == "×" and close_r.text() == "×"
          and close_l.toolTip() == "关闭 (Esc)" and close_r.toolTip() == "关闭 (Esc)"
          and "关闭" in close_l.accessibleName() and "关闭" in close_r.accessibleName()
          and close_l.isVisible() and close_r.isVisible()
          and close_l is not close_r,
          {"left": (close_l.objectName(), close_l.text(), close_l.toolTip(), close_l.accessibleName()),
           "right": (close_r.objectName(), close_r.text(), close_r.toolTip(), close_r.accessibleName())})
    check("floating arrows are children of the media stack (over stage), not bottom caption row",
          prev_b.parent() is dlg._media_stack and next_b.parent() is dlg._media_stack
          and not dlg._bottom.isAncestorOf(prev_b) and not dlg._bottom.isAncestorOf(next_b),
          {"prev_parent": prev_b.parent().objectName(), "next_parent": next_b.parent().objectName()})
    bottom_qpush = [b for b in dlg._bottom.findChildren(QPushButton)]
    check("bottom caption row has no legacy prev/next text buttons, no leftover button placeholder",
          bottom_qpush == [] and prev_b.text() == "‹" and next_b.text() == "›"
          and dlg._strip_title.text() == "鸟瞰图" and dlg._strip.isVisible(),
          {"bottom_qpushbuttons": [b.objectName() for b in bottom_qpush]})
    check("1440 index 0: prev disabled but visible, next enabled; boundary semantics preserved",
          prev_b.isVisible() and next_b.isVisible() and (not prev_b.isEnabled()) and next_b.isEnabled())
    geo = {"1440": check_floating_layout("1440", dlg, both_enabled=False)}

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

    section("1440 screenshot evidence (index 2, both floating arrows enabled, dual close buttons)")
    dlg.go_to(2)
    wait_until(app, lambda: dlg.current_index() == 2 and dlg.is_image_loaded(), 20, "idx2 loaded for 1440 shot")
    wait_until(app, lambda: dlg.loaded_thumbnail_count() >= 4, 15, "thumbs for 1440 shot")
    pump(app, 0.45)
    check("idx2: both floating arrows enabled with ←/→ tooltips restored",
          prev_b.isEnabled() and next_b.isEnabled() and "←" in prev_b.toolTip() and "→" in next_b.toolTip(),
          {"prev_tip": prev_b.toolTip(), "next_tip": next_b.toolTip()})
    m1440 = check_floating_layout("1440 screenshot state", dlg, both_enabled=True)
    geo["1440_shot"] = m1440
    # FakeShell fills the whole 1440x900 host (panel-only viewer test). Keep
    # these synthetic-host screenshots in the probe directory: the public
    # viewer_panel_*.png / viewer_embedded_*.png files now belong to the real
    # MainWindow suite (tools/test_qt_image_viewer_shell.py).
    shot1440 = OUT / "viewer_panel_1440_fakehost.png"
    pm1440 = shell1440.grab()
    ok1440 = pm1440.save(str(shot1440))
    ok1440_alias = pm1440.save(str(OUT / "viewer_embedded_1440_fakehost.png"))
    check("fake-host 1440x900 screenshot saved (viewer_panel_1440_fakehost.png; real-shell screenshots live in shell suite)",
          ok1440 and ok1440_alias and shot1440.exists() and pm1440.width() == 1440 and pm1440.height() == 900
          and (OUT / "viewer_embedded_1440_fakehost.png").exists(),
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

    section("960x700 embedded: floating arrows over stage sides, dual close buttons, boundary state")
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
    geo960 = layout_metrics(dlg960)
    check("960: embedded fills host 960x700, viewer visible, image + strip loaded",
          dlg960.geometry() == shell960.overlay_host().rect() and dlg960.size() == QSize(960, 700)
          and dlg960.isVisible() and dlg960.is_image_loaded() and dlg960._strip.isVisible(), geo960)
    check_floating_layout("960", dlg960, both_enabled=False)
    check("960 index 0: prev disabled but visible, next enabled; both circular arrows over stage edges",
          p960.isVisible() and n960.isVisible() and p960.isEnabled() is False and n960.isEnabled()
          and p960.width() == 46 and n960.width() == 46 and dlg960._bottom.isVisible(), geo960)
    shot960 = OUT / "viewer_embedded_960_fakehost.png"
    pm960 = shell960.grab()
    ok960 = pm960.save(str(shot960))
    check("fake-host 960x700 screenshot saved (viewer_embedded_960_fakehost.png)", ok960 and shot960.exists()
          and pm960.width() == 960 and pm960.height() == 700,
          {"path": str(shot960), "size": [pm960.width(), pm960.height()], "bytes": shot960.stat().st_size if shot960.exists() else 0})

    section("responsive panel widths: 960x600 / 1008x700 / 1440x900 / 1792x1000 / 1920x1080")
    dlg960.go_to(1)
    wait_until(app, lambda: dlg960.current_index() == 1 and dlg960.is_image_loaded(), 20, "matrix idx1 loaded")
    pump(app, 0.3)
    geo_matrix = {}
    for w, h in [(1008, 700), (1440, 900), (1792, 1000), (1920, 1080), (960, 600)]:
        shell960.resize(w, h)
        pump(app, 0.35)
        wait_until(app, lambda w=w, h=h: dlg960.width() == w and dlg960.height() == h, 6,
                   "dialog follows host %dx%d" % (w, h))
        if w >= 1440:
            wait_until(app, lambda: dlg960.loaded_thumbnail_count() >= min(len(items), 10), 25,
                       "wide thumbnails loaded for %d" % w)
        pump(app, 0.35)
        tag = "%dx%d" % (w, h)
        geo_matrix[tag] = check_floating_layout(tag, dlg960, both_enabled=True)
        layout_shot = OUT / ("layout_%s.png" % tag)
        pm_layout = shell960.grab()
        ok_layout = pm_layout.save(str(layout_shot))
        check(tag + ": layout screenshot saved at expected pixel size",
              ok_layout and layout_shot.exists() and pm_layout.width() == w and pm_layout.height() == h
              and (w, h) == (dlg960.width(), dlg960.height()),
              {"path": str(layout_shot), "pixels": [pm_layout.width(), pm_layout.height()]})
        if (w, h) == (1920, 1080):
            shot1920 = OUT / "viewer_panel_1920_fakehost.png"
            ok1920 = pm_layout.save(str(shot1920))
            check("fake-host 1920x1080 screenshot saved (viewer_panel_1920_fakehost.png; index 1, both arrows enabled)",
                  ok1920 and shot1920.exists() and pm_layout.width() == 1920 and pm_layout.height() == 1080,
                  {"path": str(shot1920), "size": [pm_layout.width(), pm_layout.height()],
                   "bytes": shot1920.stat().st_size if shot1920.exists() else 0})
    geo["matrix"] = geo_matrix
    shell960.resize(960, 700)
    pump(app, 0.4)
    wait_until(app, lambda: dlg960.width() == 960 and dlg960.height() == 700, 6, "restore 960x700")
    check("width matrix restores 960x700 cleanly with viewer still embedded, loaded, no top-level window",
          dlg960.isVisible() and dlg960.size() == QSize(960, 700) and dlg960.current_index() == 1
          and dlg960.is_image_loaded() and (not dlg960.isWindow()) and dlg960.windowHandle() is None)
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
    dlg960._close_left_btn.click()
    wait_until(app, lambda: (not dlg960.isVisible()) and len(closed960) == 1, 8, "960 left close button")
    pump(app, 0.25)
    check("960 left close button (×, viewerCloseLeft): closed=1, finished=1, hidden, old underlay visible again",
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
    geo_fb = check_floating_layout("prepare_embedded fallback", dlgFb, both_enabled=True)
    check("prepare_embedded: visible, no windowHandle, fills host; floating arrows over stage, both enabled at idx1",
          dlgFb.isVisible() and dlgFb.windowHandle() is None and dlgFb.geometry() == shellFb.overlay_host().rect()
          and fb_prev.isVisible() and fb_next.isVisible() and fb_next.isEnabled() and fb_prev.isEnabled(),
          geo_fb)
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
    dlgLp._close_btn.click()
    wait_until(app, lambda: len(closedLp) == 1 and not dlgLp.isVisible(), 8, "loop viewer right close button")
    pump(app, 0.25)
    check("loop viewer then right close button (×, viewerClose): closes once, underlay restored", len(closedLp) == 1 and len(finishedLp) == 1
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
        "suite": "task-44 embedded ImageViewer: dual close + floating circular nav arrows",
        "platform": os.environ.get("QT_QPA_PLATFORM", ""),
        "passed": passed, "total": total, "errors": errors,
        "screenshots": {"1440_fakehost": str(OUT / "viewer_panel_1440_fakehost.png"),
                        "1920_fakehost": str(OUT / "viewer_panel_1920_fakehost.png"),
                        "960_fakehost": str(OUT / "viewer_embedded_960_fakehost.png"),
                        "legacy_alias_1440_fakehost": str(OUT / "viewer_embedded_1440_fakehost.png"),
                        "real_shell_1440": str(SHOTS / "viewer_shell_1440.png")},
        "geometry": {"1440": geo, "960": geo960, "width_matrix": geo.get("matrix", {})},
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
