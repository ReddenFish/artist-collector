# -*- coding: utf-8 -*-
"""Round 31 real-shell tests for the in-window image viewer overlay.

Run from the repository root (offscreen, no writes to real data / no service
restart; the viewer itself reads local files through the real ImageStore):

    QT_QPA_PLATFORM=offscreen QT_QPA_FONTDIR=C:/Windows/Fonts \\
        PYTHONIOENCODING=utf-8 python -X utf8 tools/test_qt_image_viewer_shell.py

Unlike tools/test_qt_image_viewer_embed.py (which uses a FakeShell to exercise
the viewer widget itself), this suite boots the REAL qt_app.shell.MainWindow
and checks the contract Lead's overlay host added:

  * viewer as a centered 72% x 78% panel inside the shell overlay host
    (1440x900 -> 1037x702, 960x700 -> 900x580, 2560x1400 -> 1843x1092);
  * black backdrop click closes only the top viewer (restores underlay),
    image / header / bottom clicks do not close;
  * both close buttons (viewerCloseLeft / viewerClose) and Esc close once;
  * previous/next are round 46x46 buttons inside the media area at mid-height
    (viewerPrev / viewerNext), not bottom text buttons; disabled at bounds,
    including while a webm fallback animation is playing;
  * screenshots of the real window: viewer_shell_{960,1440,1920,2560}.png plus
    the public viewer_panel_1440.png / viewer_embedded_*.png aliases.
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
os.environ.setdefault("QT_LOGGING_RULES", "*.debug=false;qt.qpa.fonts.warning=false")

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "tools" / "_probe" / "qt_viewer" / "round31"
OUT.mkdir(parents=True, exist_ok=True)
SHOTS = ROOT / "app" / "screenshots" / "qt"
SHOTS.mkdir(parents=True, exist_ok=True)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PyQt5.QtCore import QPoint, QRect, QSize, Qt  # noqa: E402
from PyQt5.QtTest import QTest  # noqa: E402
from PyQt5.QtWidgets import QApplication, QDialog, QLabel, QPushButton, QWidget  # noqa: E402

from qt_app.shell import MainWindow  # noqa: E402
from qt_app.theme import apply_app_theme  # noqa: E402
from qt_app.widgets.image_viewer import ImageViewerDialog  # noqa: E402

DATA_FILE = ROOT / "data" / "crawler" / "works" / "pixiv_22334948.json"
VIDEO_REF = "logs/_probe/qt_viewer/media/sample_animation.webm"
checks = []
errors = []


def check(name, ok, detail=None):
    checks.append({"name": name, "ok": bool(ok), "detail": detail})
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else " => " + repr(detail)[:1400]), flush=True)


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


def r_in(widget, dlg, tol=0):
    """widget's rect in dlg coordinates; None when hidden."""
    if widget is None:
        return None
    try:
        return QRect(widget.mapTo(dlg, QPoint(0, 0)), widget.size())
    except Exception:
        return None


def inside(inner, outer, tol=1):
    if inner is None or outer is None:
        return False
    return (inner.left() >= outer.left() - tol and inner.top() >= outer.top() - tol
            and inner.right() <= outer.right() + tol and inner.bottom() <= outer.bottom() + tol)


def rect_intersects(a, b):
    if a is None or b is None:
        return False
    return a.intersects(b)


def expected_geometry(host_w, host_h):
    """The same formula as MainWindow._layout_overlays for kind=viewer."""
    ww = int(round(host_w * 0.72))
    wh = int(round(host_h * 0.78))
    ww = max(900, min(ww, host_w - 48))
    wh = max(580, min(wh, host_h - 48))
    ww = min(max(1, host_w), max(900, ww))
    wh = min(max(1, host_h), max(580, wh))
    return (host_w - ww) // 2, (host_h - wh) // 2, ww, wh


def load_items(n=12):
    data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    return [dict(w) for w in (data.get("works") or [])[:n]]


def load_errors():
    def hook(exc_type, exc, tb):
        errors.append("".join(traceback.format_exception(exc_type, exc, tb)))
        traceback.print_exception(exc_type, exc, tb)
    sys.excepthook = hook


def geom_record(dlg):
    def q(w):
        r = r_in(w, dlg)
        return list(r.getRect()) if r is not None else None
    stage = dlg._stage
    ir = None
    try:
        if stage.has_image() and stage.isVisible():
            rr = stage._image_rect()
            ir = [round(rr.x(), 1), round(rr.y(), 1), round(rr.width(), 1), round(rr.height(), 1)]
    except Exception:
        ir = None
    bar = dlg._strip.horizontalScrollBar()
    return {
        "dlg": list(dlg.geometry().getRect()),
        "header": q(dlg._header), "media_stack": q(dlg._media_stack),
        "stage": q(dlg._stage), "video": q(dlg._video_panel),
        "bottom": q(dlg._bottom), "strip": q(dlg._strip),
        "zoom_bar": q(dlg._zoom_bar),
        "prev": q(dlg._prev_btn), "next": q(dlg._next_btn),
        "close_left": q(dlg._close_left_btn), "close": q(dlg._close_btn),
        "title": q(dlg._title_label), "counter": q(dlg._counter_label),
        "image_rect_in_stage": ir,
        "strip_scroll": [bar.value(), bar.maximum()],
        "active_index": dlg.current_index(),
        "scale": round(float(dlg.zoom_factor()), 4),
        "loaded": bool(dlg.is_image_loaded()),
        "state": getattr(dlg._video_panel, "state", ""),
    }


def check_static_layout(tag, dlg, host, want_scroll):
    """No overflow + dual close + floating mid-height arrows + bottom strip only."""
    g = geom_record(dlg)
    dlg_r = QRect(0, 0, dlg.width(), dlg.height())
    checks_ok = []
    checks_ok.append(("dialog fills overlay panel but not host", dlg.isVisible() and not dlg.isWindow()
                      and dlg.width() < host.width() and dlg.height() < host.height()))
    checks_ok.append(("header inside dialog", inside(QRect(*g["header"]), dlg_r)))
    checks_ok.append(("media stack inside dialog and below header", inside(QRect(*g["media_stack"]), dlg_r)
                      and g["media_stack"][1] >= g["header"][1] + g["header"][3] - 1))
    checks_ok.append(("stage inside media stack", inside(QRect(*g["stage"]), QRect(*g["media_stack"]))))
    checks_ok.append(("bottom strip area inside dialog and below stage", inside(QRect(*g["bottom"]), dlg_r)
                      and g["bottom"][1] >= g["stage"][1] + g["stage"][3] - 1))
    checks_ok.append(("thumbnail strip inside bottom area", inside(QRect(*g["strip"]), QRect(*g["bottom"]))))
    checks_ok.append(("zoom bar inside stage", inside(QRect(*g["zoom_bar"]), QRect(*g["stage"]))))
    ir = g["image_rect_in_stage"]
    checks_ok.append(("fitted image rect inside stage", ir is not None and ir[0] >= -0.8 and ir[1] >= -0.8
                      and ir[0] + ir[2] <= g["stage"][2] + 0.8 and ir[1] + ir[3] <= g["stage"][3] + 0.8))
    # header children must not be clipped horizontally
    hdr = dlg._header
    hdr_bad = []
    for ch in hdr.children():
        if not isinstance(ch, QWidget) or not ch.isVisible():
            continue
        rr = r_in(ch, dlg)
        if rr is not None and (rr.left() < -1 or rr.right() > dlg.width() + 1):
            hdr_bad.append((ch.objectName() or ch.__class__.__name__, list(rr.getRect())))
    checks_ok.append(("header children inside panel width (no clipped buttons)", not hdr_bad))
    # arrows are inside the media area, vertically centred, near edges
    stack = QRect(*g["media_stack"])
    p, n = QRect(*g["prev"]), QRect(*g["next"])
    checks_ok.append(("prev/next are 46x46 and visible", g["prev"][2:] == [46, 46] and g["next"][2:] == [46, 46]
                      and dlg._prev_btn.isVisible() and dlg._next_btn.isVisible()))
    checks_ok.append(("prev/next are children of media stack", dlg._prev_btn.parent() is dlg._media_stack
                      and dlg._next_btn.parent() is dlg._media_stack))
    checks_ok.append(("arrows at media mid-height (not header/bottom)", abs(p.center().y() - stack.center().y()) <= 2
                      and abs(n.center().y() - stack.center().y()) <= 2
                      and p.top() >= stack.top() and p.bottom() <= stack.bottom()
                      and n.top() >= stack.top() and n.bottom() <= stack.bottom()))
    checks_ok.append(("arrows sit at left/right stage edges (inside)", p.left() >= stack.left()
                      and p.left() - stack.left() <= 32 and stack.right() - n.right() <= 32
                      and n.right() <= stack.right() and p.right() < n.left()))
    checks_ok.append(("arrows clear of zoom toolbar and bottom", not rect_intersects(p, QRect(*g["zoom_bar"]))
                      and not rect_intersects(n, QRect(*g["zoom_bar"]))
                      and not rect_intersects(p, QRect(*g["bottom"])) and not rect_intersects(n, QRect(*g["bottom"]))))
    # bottom no longer holds text nav buttons; only thumbnail tiles
    bottom_buttons = [b for b in dlg._bottom.findChildren(QPushButton) if isinstance(b, QPushButton)]
    text_nav = [b for b in dlg.findChildren(QPushButton) if b.text() in ("上一张", "下一张")]
    checks_ok.append(("bottom strip has no text nav buttons; no old 上一张/下一张 buttons remain",
                      len(bottom_buttons) == 0 and len(text_nav) == 0,
                      {"bottom_buttons": len(bottom_buttons), "text_nav": len(text_nav)}))
    checks_ok.append(("viewerPrev/viewerNext use icon glyphs only", dlg._prev_btn.objectName() == "viewerPrev"
                      and dlg._next_btn.objectName() == "viewerNext"
                      and dlg._prev_btn.text() == "‹" and dlg._next_btn.text() == "›"))
    checks_ok.append(("viewerCloseLeft + viewerClose both visible, 36x36, at top-left/top-right",
                      g["close_left"] is not None and g["close"] is not None
                      and dlg._close_left_btn.objectName() == "viewerCloseLeft"
                      and dlg._close_btn.objectName() == "viewerClose"
                      and dlg._close_left_btn.isVisible() and dlg._close_btn.isVisible()
                      and g["close_left"][2:] == [36, 36] and g["close"][2:] == [36, 36]
                      and g["close_left"][0] <= 32 and g["close"][0] + g["close"][2] >= dlg.width() - 32
                      and g["close_left"][1] >= 0 and g["close_left"][1] < 62))
    checks_ok.append(("close-left sits left of title; title/counter not overlapped",
                      g["close_left"][0] + g["close_left"][2] <= g["title"][0] + 1
                      and g["title"][0] + 10 <= g["title"][0] + g["title"][2] <= g["counter"][0] + 1))
    bar = dlg._strip.horizontalScrollBar()
    checks_ok.append(("thumbnail strip width fits bottom; horizontal overflow only inside strip",
                      dlg._strip.width() <= dlg._bottom.width() + 1
                      and ((bar.maximum() > 0) if want_scroll else (bar.maximum() == 0)),
                      {"strip": g["strip"], "bottom": g["bottom"], "bar": [bar.value(), bar.maximum()]}))
    checks_ok.append(("strip has 12 tiles and >=6 lazy thumbnails loaded",
                      len(dlg._strip.tiles()) == 12 and dlg.loaded_thumbnail_count() >= 6,
                      {"tiles": len(dlg._strip.tiles()), "loaded_thumbs": dlg.loaded_thumbnail_count()}))
    # image fit is centred horizontally/vertically inside the stage
    if ir is not None:
        cx = ir[0] + ir[2] / 2.0
        zoom_top_in_stage = g["zoom_bar"][1] - g["stage"][1]
        # The stage reserves a strip above the floating zoom toolbar: images are
        # centred horizontally, top-anchored with a 16px margin and must end
        # above the zoom bar (not behind it) at every width.
        checks_ok.append(("fit image centred horizontally and clear of the zoom toolbar",
                          abs(cx - g["stage"][2] / 2.0) <= 2.5 and ir[1] >= 4
                          and ir[1] + ir[3] <= zoom_top_in_stage - 4,
                          {"image": ir, "stage": g["stage"], "zoom_top_in_stage": zoom_top_in_stage}))
    failed = [entry[0] for entry in checks_ok if not entry[1]]
    check("%s: layout assertions (no overflow, dual close, floating arrows, bottom strip)" % tag,
          not failed, {"failed": failed, "geom": g})
    return g


def save_shell_shot(shell, name, aliases=()):
    pm = shell.grab()
    path = SHOTS / (name + ".png")
    ok = pm.save(str(path))
    saved = [path]
    for alias in aliases:
        ap = SHOTS / (alias + ".png")
        ok = pm.save(str(ap)) and ok
        saved.append(ap)
    return pm, ok, saved


def main():
    app = QApplication.instance() or QApplication(sys.argv[:1])
    apply_app_theme(app)
    load_errors()
    items = load_items(12)
    video_work = {
        "key": "probe_animation", "title": "测试动画 · webm", "author": "Aimeeリア",
        "source": "pixiv", "source_label": "Pixiv", "url": "https://www.pixiv.net/artworks/1",
        "original_url": "https://www.pixiv.net/artworks/1#original",
        "image": VIDEO_REF, "thumb": VIDEO_REF, "media_type": "video", "is_video": True,
    }
    video_path = ROOT / "data" / VIDEO_REF

    shell = MainWindow()
    shell.resize(1440, 900)
    shell.show()
    pump(app, 0.9)
    host = shell.overlay_host()
    real_min = QSize(shell.minimumWidth(), shell.minimumHeight())
    check("real MainWindow booted at 1440x900; overlay_host is the full-window host",
          shell.width() == 1440 and shell.height() == 900 and host is not None
          and host.width() == 1440 and host.height() == 900 and host.isVisible() is False,
          {"win": [shell.width(), shell.height()],
           "host": [host.width(), host.height()] if host else None})

    # ------------------------------------------------------------------ 1440
    section("real shell.open_viewer at 1440x900: centered panel, not fullscreen")
    shell.open_viewer(items, 0)
    ok = wait_until(app, lambda: bool(shell._overlay_stack)
                    and isinstance(shell._overlay_stack[-1], ImageViewerDialog), 8, "viewer pushed")
    dlg = shell._overlay_stack[-1] if ok else None
    ok2 = wait_until(app, lambda: dlg is not None and dlg.isVisible() and dlg.is_image_loaded()
                     and len(dlg._strip.tiles()) == 12 and dlg.loaded_thumbnail_count() >= 6, 25, "1440 viewer loaded")
    pump(app, 0.45)
    exp = expected_geometry(1440, 900)
    check("shell.open_viewer: embedded viewer on top, visible, index 0, image+thumbs loaded",
          ok and ok2 and dlg.is_embedded() and dlg.isVisible() and dlg.current_index() == 0
          and dlg.parent() is host and dlg.isWindow() is False and dlg.windowHandle() is None
          and len(shell._overlay_stack) == 1 and shell.overlay_active,
          {"ok": ok, "ok2": ok2, "geom": dlg.geometry().getRect() if dlg else None})
    check("1440x900: viewer is 1037x702 centered @(201,99), NOT the full 1440x900 host",
          dlg.geometry().getRect() == exp,
          {"got": dlg.geometry().getRect(), "expected": exp, "host": [host.width(), host.height()]})
    check("1440x900: host overlay is visible with translucent black backdrop style; viewer inside host",
          host.isVisible() and "rgba(6, 8, 12, 196)" in host.styleSheet()
          and host.rect().contains(r_in(dlg, host)),
          {"style": host.styleSheet(), "host_visible": host.isVisible()})
    g1440 = check_static_layout("1440x900", dlg, host, want_scroll=True)
    check("1440 index 0: left arrow disabled (first), right enabled; arrow tooltips",
          dlg._prev_btn.isEnabled() is False and dlg._next_btn.isEnabled() is True
          and "第一张" in dlg._prev_btn.toolTip() and "下一张" in dlg._next_btn.toolTip(),
          {"prev_enabled": dlg._prev_btn.isEnabled(), "next_enabled": dlg._next_btn.isEnabled(),
           "prev_tip": dlg._prev_btn.toolTip(), "next_tip": dlg._next_btn.toolTip()})
    check("1440 index 0: title/counter show 01 / 12 and active thumb is 0",
          dlg._counter_label.text().replace(" ", "") == "01/12"
          and dlg._strip.tiles()[0]._active and not dlg._strip.tiles()[1]._active
          and dlg._prev_btn.objectName() == "viewerPrev",
          {"counter": dlg._counter_label.text(), "title": dlg._title_label.text()})
    pm, ok1440, saved = save_shell_shot(
        shell, "viewer_shell_1440", ("viewer_panel_1440", "viewer_embedded_1440"))
    check("1440x900 real window screenshot saved (viewer_shell_1440 + public aliases)",
          ok1440 and pm.width() == 1440 and pm.height() == 900
          and (SHOTS / "viewer_panel_1440.png").exists()
          and (SHOTS / "viewer_panel_1440.png").stat().st_size > 100000,
          {"paths": [str(p) for p in saved], "pixels": [pm.width(), pm.height()],
           "bytes": (SHOTS / "viewer_shell_1440.png").stat().st_size if (SHOTS / "viewer_shell_1440.png").exists() else 0})

    # --------------------------------------------------------------- 960/1920/2560
    section("responsive real shell: 960x700 / 1920x1080 / 2560x1400 (layout + screenshots)")
    # MainWindow's product minimum is 1020x660; temporarily release it to exercise
    # the requested 960x700 case. The viewer itself keeps its 900x580 minimum.
    shell.setMinimumSize(1, 1)
    shell.resize(960, 700)
    pump(app, 0.45)
    ok960 = wait_until(app, lambda: shell.width() == 960 and dlg.width() == 900 and dlg.height() == 580, 8, "960 layout")
    pump(app, 0.35)
    exp = expected_geometry(960, 700)
    check("960x700 host (test-only min release): viewer 900x580 centered @(30,60), min 900x580 kept",
          ok960 and dlg.geometry().getRect() == exp and dlg.minimumWidth() == 900 and dlg.minimumHeight() == 580,
          {"got": dlg.geometry().getRect(), "expected": exp, "win": [shell.width(), shell.height()]})
    g960 = check_static_layout("960x700", dlg, host, want_scroll=True)
    pm960, ok960shot, saved960 = save_shell_shot(
        shell, "viewer_shell_960", ("viewer_embedded_960",))
    check("960x700 real window screenshot saved (viewer_shell_960 + viewer_embedded_960 alias)",
          ok960shot and pm960.width() == 960 and pm960.height() == 700
          and (SHOTS / "viewer_embedded_960.png").exists(),
          {"paths": [str(p) for p in saved960], "bytes": (SHOTS / "viewer_shell_960.png").stat().st_size
           if (SHOTS / "viewer_shell_960.png").exists() else 0})

    matrix = {"960x700": g960}
    for w, h in [(1920, 1080), (2560, 1400)]:
        shell.resize(w, h)
        pump(app, 0.5)
        okw = wait_until(app, lambda w=w, h=h: shell.width() == w and dlg.width() == expected_geometry(w, h)[2]
                         and dlg.height() == expected_geometry(w, h)[3], 8, "resize %dx%d" % (w, h))
        pump(app, 0.4)
        exp = expected_geometry(w, h)
        tag = "%dx%d" % (w, h)
        check("%s: viewer geometry matches host 72%%x78%% formula %s" % (tag, list(exp)),
              okw and dlg.geometry().getRect() == exp, {"got": dlg.geometry().getRect(), "expected": exp})
        matrix[tag] = check_static_layout(tag, dlg, host, want_scroll=(w < 1800))
        shot_name = "viewer_shell_%d" % w
        aliases = ("viewer_panel_%d" % w,) if w == 1920 else ()
        pmw, okwshot, savedw = save_shell_shot(shell, shot_name, aliases)
        check("%s real window screenshot saved (%s)" % (tag, shot_name),
              okwshot and pmw.width() == w and pmw.height() == h
              and (not aliases or (SHOTS / (aliases[0] + ".png")).exists()),
              {"paths": [str(p) for p in savedw], "pixels": [pmw.width(), pmw.height()],
               "bytes": (SHOTS / (shot_name + ".png")).stat().st_size
               if (SHOTS / (shot_name + ".png")).exists() else 0})
    # restore 1440 and the product minimum
    shell.resize(1440, 900)
    shell.setMinimumSize(real_min)
    pump(app, 0.45)
    wait_until(app, lambda: shell.width() == 1440 and dlg.width() == 1037 and dlg.height() == 702, 8, "back to 1440")
    pump(app, 0.35)
    check("back to 1440x900 with real minimum restored: viewer 1037x702, still embedded & interactive",
          dlg.geometry().getRect() == expected_geometry(1440, 900) and dlg.isVisible() and dlg.is_image_loaded()
          and not dlg.isWindow() and dlg._prev_btn.isEnabled() is False and dlg._next_btn.isEnabled())

    # ------------------------------------------------------- arrows / keys / thumbs
    section("floating arrows / keyboard / thumbnails navigate; bounds stay in sync")
    fit_at_first = dlg.zoom_factor()
    dlg._next_btn.click()
    wait_until(app, lambda: dlg.current_index() == 1 and dlg.is_image_loaded(), 20, "next button -> idx1")
    pump(app, 0.3)
    fit_at_second = dlg._stage.fit_scale
    check("click viewerNext -> index 1 loaded; both arrows enabled, active thumb 1, view reset to fit (not stale zoom)",
          dlg.current_index() == 1 and dlg.is_image_loaded() and dlg._prev_btn.isEnabled()
          and dlg._next_btn.isEnabled() and dlg._strip.tiles()[1]._active
          and abs(dlg.zoom_factor() - fit_at_second) < 0.004 and abs(fit_at_second - fit_at_first) > 0.005
          and dlg._counter_label.text().replace(" ", "") == "02/12",
          {"idx": dlg.current_index(), "scale": dlg.zoom_factor(), "fit_first": fit_at_first,
           "fit_second": fit_at_second, "counter": dlg._counter_label.text()})
    QTest.keyClick(dlg, Qt.Key_Right)
    wait_until(app, lambda: dlg.current_index() == 2 and dlg.is_image_loaded(), 20, "ArrowRight -> idx2")
    pump(app, 0.2)
    check("ArrowRight -> index 2 loaded; counter 03 / 12", dlg.current_index() == 2
          and dlg._counter_label.text().replace(" ", "") == "03/12" and dlg._next_btn.isEnabled())
    QTest.keyClick(dlg, Qt.Key_Left)
    wait_until(app, lambda: dlg.current_index() == 1 and dlg.is_image_loaded(), 20, "ArrowLeft -> idx1")
    pump(app, 0.2)
    check("ArrowLeft -> index 1 loaded; counter 02 / 12", dlg.current_index() == 1
          and dlg._counter_label.text().replace(" ", "") == "02/12")
    dlg._prev_btn.click()
    wait_until(app, lambda: dlg.current_index() == 0 and dlg.is_image_loaded(), 20, "prev button -> idx0")
    pump(app, 0.25)
    check("click viewerPrev -> index 0 loaded; prev disabled again, next enabled",
          dlg.current_index() == 0 and dlg.is_image_loaded() and dlg._prev_btn.isEnabled() is False
          and dlg._next_btn.isEnabled() and "第一张" in dlg._prev_btn.toolTip())
    dlg._prev_btn.click()
    pump(app, 0.25)
    check("clicking disabled prev at index 0 is a no-op (still index 0, still open)",
          dlg.current_index() == 0 and dlg.isVisible() and shell._overlay_stack[-1] is dlg)
    # thumbnail click (tile 5) + auto scroll
    dlg._strip.tiles()[5].click()
    wait_until(app, lambda: dlg.current_index() == 5 and dlg.is_image_loaded(), 25, "thumbnail 5 -> idx5")
    pump(app, 0.5)
    tile5 = dlg._strip.tiles()[5]
    vp = dlg._strip.viewport()
    tpos = tile5.mapTo(vp, QPoint(0, 0))
    trect = QRect(tpos, tile5.size())
    bar = dlg._strip.horizontalScrollBar()
    check("click thumbnail 5 -> index 5 loaded; only tile 5 active; strip scrolls it into view (page does not scroll)",
          dlg.current_index() == 5 and dlg.is_image_loaded() and tile5._active
          and sum(1 for t in dlg._strip.tiles() if t._active) == 1
          and trect.intersects(vp.rect()) and bar.value() > 0 and dlg._counter_label.text().replace(" ", "") == "06/12",
          {"idx": dlg.current_index(), "bar": [bar.value(), bar.maximum()],
           "tile_in_viewport": trect.intersects(vp.rect()), "tile_rect": list(trect.getRect())})
    # last thumbnail -> next disabled
    dlg._strip.tiles()[11].click()
    wait_until(app, lambda: dlg.current_index() == 11 and dlg.is_image_loaded(), 25, "thumbnail 11 -> last")
    pump(app, 0.55)
    tile11 = dlg._strip.tiles()[11]
    trect11 = QRect(tile11.mapTo(vp, QPoint(0, 0)), tile11.size())
    check("click thumbnail 11 (last) -> index 11 loaded; next disabled, prev enabled; last tile visible in viewport",
          dlg.current_index() == 11 and dlg.is_image_loaded() and dlg._next_btn.isEnabled() is False
          and dlg._prev_btn.isEnabled() and "最后" in dlg._next_btn.toolTip()
          and trect11.intersects(vp.rect()) and dlg._counter_label.text().replace(" ", "") == "12/12",
          {"idx": dlg.current_index(), "prev": dlg._prev_btn.isEnabled(), "next": dlg._next_btn.isEnabled(),
           "bar": [bar.value(), bar.maximum()], "tile_in_viewport": trect11.intersects(vp.rect())})
    dlg._next_btn.click()
    QTest.keyClick(dlg, Qt.Key_Right)
    pump(app, 0.25)
    check("disabled next + ArrowRight at last item are no-ops (stay at index 11, still open)",
          dlg.current_index() == 11 and dlg.isVisible())
    # non-close controls / image / header / bottom must not close
    dlg._strip.tiles()[0].click()
    wait_until(app, lambda: dlg.current_index() == 0 and dlg.is_image_loaded(), 20, "back to first via thumb")
    pump(app, 0.3)
    stack_before = list(shell._overlay_stack)
    # zoom-in button (child of zoom bar) then fit
    fit_scale = dlg.zoom_factor()
    dlg._zoom_in_btn.click()
    pump(app, 0.25)
    zoom_scale = dlg.zoom_factor()
    check("click zoom-in toolbar button zooms in and does NOT close viewer", zoom_scale > fit_scale * 1.15
          and dlg.isVisible() and shell._overlay_stack[-1] is dlg,
          {"fit": fit_scale, "zoomed": zoom_scale})
    dlg._fit_btn.click()
    pump(app, 0.25)
    check("click fit-window button returns to fit scale and does NOT close viewer",
          abs(dlg.zoom_factor() - fit_scale) < 0.02 and dlg.isVisible() and shell._overlay_stack[-1] is dlg)
    # title/label and strip caption clicks
    QTest.mouseClick(dlg._title_label, Qt.LeftButton, pos=QPoint(8, dlg._title_label.height() // 2))
    QTest.mouseClick(dlg._strip_title, Qt.LeftButton, pos=QPoint(8, dlg._strip_title.height() // 2))
    pump(app, 0.2)
    check("clicking title label + 鸟瞰图 caption does not close viewer",
          dlg.isVisible() and shell._overlay_stack == stack_before)
    # click the picture itself (stage centre) must not close
    QTest.mouseClick(dlg._stage, Qt.LeftButton, pos=QPoint(dlg._stage.width() // 2, dlg._stage.height() // 2))
    pump(app, 0.25)
    check("clicking the picture itself does NOT close viewer", dlg.isVisible()
          and shell._overlay_stack == stack_before and dlg.current_index() == 0)
    # direct click on host coordinates that are inside the panel (header blank / bottom caption)
    hr = r_in(dlg._header, dlg)
    br = r_in(dlg._bottom, dlg)
    p_header = host.mapFromGlobal(dlg.mapToGlobal(QPoint(dlg.width() - 120, 8)))
    p_bottom = host.mapFromGlobal(dlg.mapToGlobal(QPoint(dlg.width() // 2, dlg.height() - 22)))
    QTest.mouseClick(host, Qt.LeftButton, pos=p_header)
    QTest.mouseClick(host, Qt.LeftButton, pos=p_bottom)
    pump(app, 0.25)
    check("host clicks mapping inside panel header/bottom do NOT trigger backdrop close",
          dlg.isVisible() and shell._overlay_stack == stack_before,
          {"header_click": [p_header.x(), p_header.y()], "bottom_click": [p_bottom.x(), p_bottom.y()],
           "panel": list(r_in(dlg, host).getRect())})
    # original-post + copy-link buttons: must not close viewer (open_url monkeypatched)
    opened = []
    orig_open_url = shell.open_url
    shell.open_url = lambda u: opened.append(str(u))
    try:
        dlg._open_post_btn.click()
        pump(app, 0.2)
        post_ok = dlg.isVisible() and shell._overlay_stack == stack_before and len(opened) == 1
        dlg._copy_link_btn.click()
        pump(app, 0.45)
        link_clip = ""
        try:
            link_clip = QApplication.clipboard().text() or ""
        except Exception:
            pass
        copy_ok = dlg.isVisible() and shell._overlay_stack == stack_before
    finally:
        shell.open_url = orig_open_url
    check("click 原帖 button opens post via shell.open_url and keeps viewer open", post_ok, {"opened": opened})
    check("click 复制原图链接 keeps viewer open and copies a URL to the clipboard",
          copy_ok and ("pixiv" in link_clip.lower() or "http" in link_clip.lower()),
          {"clipboard": link_clip[:120]})
    # copy-image button: stay open (clipboard in offscreen may or may not carry an image)
    dlg._copy_link_btn.click()
    dlg._copy_image_btn.click()
    pump(app, 0.7)
    check("click 复制图片 keeps viewer open (no accidental close, no unhandled error)",
          dlg.isVisible() and shell._overlay_stack == stack_before and not errors,
          {"errors": errors[:2]})

    # ----------------------------------------------------------- close paths
    section("close paths: left ×, Esc, right ×, backdrop -> back to underlay")
    dlg._close_left_btn.click()
    okc = wait_until(app, lambda: not shell._overlay_stack and not dlg.isVisible(), 8, "left close")
    pump(app, 0.35)
    check("click viewerCloseLeft: stack empty, viewer hidden/closed, overlay host hidden again, no error",
          okc and dlg._closed and not shell.overlay_active and not host.isVisible() and not errors,
          {"stack": len(shell._overlay_stack), "host_visible": host.isVisible(), "closed": dlg._closed,
           "errors": errors[:2]})

    # underlay: an old-detail-like QLabel pushed through shell.open_embedded
    under = QLabel("旧详情：可返回（Round31 underlay）", host)
    under.setAlignment(Qt.AlignCenter)
    under.setStyleSheet("background:#191c21; color:#9fb0c8; font-size:18px; border:1px solid #2b323c;")
    shell.open_embedded(under, fill=True)
    pump(app, 0.35)
    check("underlay QLabel pushed via shell.open_embedded: stack [under], host visible",
          shell._overlay_stack == [under] and under.isVisible() and host.isVisible())
    # Esc path
    shell.open_viewer(items, 2)
    ok = wait_until(app, lambda: len(shell._overlay_stack) == 2
                    and isinstance(shell._overlay_stack[-1], ImageViewerDialog), 8, "viewer over underlay")
    v2 = shell._overlay_stack[-1] if ok else None
    okv = wait_until(app, lambda: v2 is not None and v2.isVisible() and v2.is_image_loaded()
                     and v2.current_index() == 2, 25, "underlay view loaded")
    pump(app, 0.4)
    check("open viewer under underlay: stack [under, viewer], old detail hidden, viewer centered & visible",
          ok and okv and len(shell._overlay_stack) == 2 and under.isVisible() is False
          and v2.isVisible() and v2.is_embedded() and v2.geometry().getRect() == expected_geometry(1440, 900)
          and under.parent() is host, {"stack": len(shell._overlay_stack)})
    QTest.keyClick(v2, Qt.Key_Escape)
    oke = wait_until(app, lambda: shell._overlay_stack == [under] and not v2.isVisible(), 8, "Esc closes top only")
    pump(app, 0.4)
    check("Esc closes only the viewer: underlay restored (same object, visible), closed once, no top-level window",
          oke and v2._closed and under.isVisible() and host.isVisible() and under.parent() is host
          and shell.overlay_active is True and "rgba(6, 8, 12, 196)" not in host.styleSheet(),
          {"stack": len(shell._overlay_stack), "under": under.isVisible(), "style": host.styleSheet(),
           "closed": v2._closed})
    # right close button path
    shell.open_viewer(items, 3)
    ok = wait_until(app, lambda: len(shell._overlay_stack) == 2
                    and isinstance(shell._overlay_stack[-1], ImageViewerDialog), 8, "viewer3 over underlay")
    v3 = shell._overlay_stack[-1] if ok else None
    wait_until(app, lambda: v3 is not None and v3.isVisible() and v3.is_image_loaded(), 25, "viewer3 loaded")
    pump(app, 0.5)
    v3._close_btn.click()
    okc = wait_until(app, lambda: shell._overlay_stack == [under] and not v3.isVisible(), 8, "right close top only")
    pump(app, 0.4)
    check("click viewerClose (top-right) closes only viewer; underlay restored, same object alive",
          okc and v3._closed and under.isVisible() and under.parent() is host
          and len(shell._overlay_stack) == 1,
          {"stack": len(shell._overlay_stack), "under_vis": under.isVisible()})
    # backdrop path (click true black area; global target host)
    shell.open_viewer(items, 4)
    ok = wait_until(app, lambda: len(shell._overlay_stack) == 2
                    and isinstance(shell._overlay_stack[-1], ImageViewerDialog), 8, "viewer4 over underlay")
    v4 = shell._overlay_stack[-1] if ok else None
    wait_until(app, lambda: v4 is not None and v4.isVisible() and v4.is_image_loaded(), 25, "viewer4 loaded")
    pump(app, 0.55)
    pnl = r_in(v4, host)
    backdrop_point = QPoint(6, 6) if not pnl.contains(QPoint(6, 6)) else QPoint(host.width() - 6, host.height() - 6)
    QTest.mouseClick(host, Qt.LeftButton, pos=backdrop_point)
    okb = wait_until(app, lambda: shell._overlay_stack == [under] and not v4.isVisible(), 8, "backdrop closes top viewer")
    pump(app, 0.4)
    check("click black backdrop outside panel closes only top viewer, restores underlay, not the shell",
          okb and v4._closed and under.isVisible() and host.isVisible()
          and len(shell._overlay_stack) == 1 and not pnl.contains(backdrop_point),
          {"click": [backdrop_point.x(), backdrop_point.y()], "panel": list(pnl.getRect()),
           "stack": len(shell._overlay_stack), "under_vis": under.isVisible()})
    # clean underlay
    shell._on_overlay_closed(under)
    pump(app, 0.35)
    check("underlay popped: stack empty, overlay host hidden again",
          not shell._overlay_stack and not host.isVisible())

    # ---------------------------------------------------------------- video
    section("webm fallback animation: arrows stay visible/enabled correctly, switching still works")
    if not video_path.is_file():
        check("video fixture exists at data/%s" % VIDEO_REF, False, str(video_path))
    else:
        vid_items = [items[0], dict(video_work), items[1], items[2]]
        shell.open_viewer(vid_items, 1)
        ok = wait_until(app, lambda: bool(shell._overlay_stack)
                        and isinstance(shell._overlay_stack[-1], ImageViewerDialog), 8, "video viewer pushed")
        vd = shell._overlay_stack[-1] if ok else None
        okfallback = wait_until(app, lambda: vd is not None and vd.current_index() == 1
                                and vd._video_panel.state == "fallback" and vd._video_ready_fallback, 30,
                                "video index 1 fallback ready")
        pump(app, 0.45)
        if vd is not None:
            gv = geom_record(vd)
            stack_r = QRect(*gv["media_stack"])
            pv, nv = QRect(*gv["prev"]), QRect(*gv["next"])
            check("video item at index 1: webm fallback playing, media stack shows video panel, copy image disabled",
                  okfallback and vd.is_video_item(1) and vd._media_stack.currentWidget() is vd._video_panel
                  and vd._video_panel.isVisible() and vd._copy_image_btn.isEnabled() is False,
                  {"state": vd._video_panel.state, "media_current": vd._media_stack.currentWidget().__class__.__name__,
                   "error": vd._video_panel._message_label.text() if hasattr(vd._video_panel, "_message_label") else ""})
            check("video mid-list: both round arrows visible+enabled, mid-height inside media area (not header/bottom), clear of TItle",
                  vd._prev_btn.isVisible() and vd._next_btn.isVisible()
                  and vd._prev_btn.isEnabled() and vd._next_btn.isEnabled()
                  and abs(pv.center().y() - stack_r.center().y()) <= 2
                  and abs(nv.center().y() - stack_r.center().y()) <= 2
                  and pv.left() >= stack_r.left() and nv.right() <= stack_r.right()
                  and not rect_intersects(pv, QRect(*gv["close_left"])) and not rect_intersects(nv, QRect(*gv["close"]))
                  and not rect_intersects(pv, QRect(*gv["bottom"])) and not rect_intersects(nv, QRect(*gv["bottom"]))
                  and pv.right() < nv.left(),
                  {"prev": gv["prev"], "next": gv["next"], "stack": gv["media_stack"]})
            check("video mid-list: arrows are icon-only viewerPrev/viewerNext; bottom area has no QPushButton",
                  vd._prev_btn.text() == "‹" and vd._next_btn.text() == "›"
                  and not any(isinstance(b, QPushButton) for b in vd._bottom.findChildren(QPushButton))
                  and "上一张" in vd._prev_btn.toolTip() and "下一张" in vd._next_btn.toolTip())
            # click next while animation plays -> static item 2, viewer still open
            vd._next_btn.click()
            okn = wait_until(app, lambda: vd.current_index() == 2 and vd.is_image_loaded()
                             and vd._media_stack.currentWidget() is vd._stage, 25, "video -> next static")
            pump(app, 0.4)
            check("click next while webm is playing -> static index 2 loaded, stage restored, both arrows enabled",
                  okn and vd.current_index() == 2 and vd._prev_btn.isEnabled() and vd._next_btn.isEnabled()
                  and vd.isVisible(), {"idx": vd.current_index(), "media": vd._media_stack.currentWidget().__class__.__name__,
                                       "prev": vd._prev_btn.isEnabled(), "next": vd._next_btn.isEnabled()})
            # click prev back into video, fallback again; check state
            vd._prev_btn.click()
            okv2 = wait_until(app, lambda: vd.current_index() == 1 and vd._video_panel.state == "fallback"
                              and vd._video_ready_fallback, 30, "back to video fallback")
            pump(app, 0.3)
            check("click prev from static index 2 back to webm index 1: fallback playing again, arrows still enabled",
                  okv2 and vd._prev_btn.isEnabled() and vd._next_btn.isEnabled() and vd.isVisible())
        else:
            check("video viewer object exists", False)
        QTest.keyClick(vd if vd is not None else shell, Qt.Key_Escape)
        wait_until(app, lambda: not shell._overlay_stack, 8, "close video viewer")
        pump(app, 0.4)
        check("Esc closes viewer while webm fallback is playing; host hidden, no error", not shell._overlay_stack
              and not host.isVisible() and not errors, {"errors": errors[:2]})

        # video at the LAST position -> next arrow disabled while playing, prev enabled
        shell.open_viewer([items[0], dict(video_work)], 1)
        ok = wait_until(app, lambda: bool(shell._overlay_stack)
                        and isinstance(shell._overlay_stack[-1], ImageViewerDialog), 8, "boundary video viewer")
        vb = shell._overlay_stack[-1] if ok else None
        okfall = wait_until(app, lambda: vb is not None and vb.current_index() == 1
                            and vb._video_panel.state == "fallback" and vb._video_ready_fallback, 30,
                            "boundary video fallback")
        pump(app, 0.45)
        if vb is not None:
            gb = geom_record(vb)
            pb, nb = QRect(*gb["prev"]), QRect(*gb["next"])
            sr = QRect(*gb["media_stack"])
            check("webm at LAST index: next disabled + visible, prev enabled, both still centered over media area",
                  okfall and vb._prev_btn.isEnabled() and vb._next_btn.isEnabled() is False
                  and vb._prev_btn.isVisible() and vb._next_btn.isVisible()
                  and "最后" in vb._next_btn.toolTip() and "上一张" in vb._prev_btn.toolTip()
                  and abs(pb.center().y() - sr.center().y()) <= 2 and abs(nb.center().y() - sr.center().y()) <= 2
                  and pb.left() >= sr.left() and nb.right() <= sr.right(),
                  {"prev": gb["prev"], "next": gb["next"], "stack": gb["media_stack"],
                   "prev_on": vb._prev_btn.isEnabled(), "next_on": vb._next_btn.isEnabled(),
                   "next_tip": vb._next_btn.toolTip()})
            vb._next_btn.click()
            QTest.keyClick(vb, Qt.Key_Right)
            pump(app, 0.25)
            check("webm at last: disabled viewerNext + ArrowRight are no-ops (still index 1, viewer open)",
                  vb.current_index() == 1 and vb.isVisible() and not errors)
            vb._prev_btn.click()
            okp = wait_until(app, lambda: vb.current_index() == 0 and vb.is_image_loaded()
                             and vb._media_stack.currentWidget() is vb._stage, 20, "last video -> prev static")
            pump(app, 0.35)
            check("webm at last: click viewerPrev -> static index 0, prev disabled, next enabled, both arrows visible",
                  okp and vb._prev_btn.isEnabled() is False and vb._next_btn.isEnabled()
                  and vb._prev_btn.isVisible() and vb._next_btn.isVisible())
            QTest.keyClick(vb, Qt.Key_Escape)
            wait_until(app, lambda: not shell._overlay_stack, 8, "close boundary viewer")
            pump(app, 0.3)
        else:
            check("boundary video viewer object exists", False)

    # ---------------------------------------------------------------- finish
    section("summary")
    shell.setMinimumSize(real_min)
    pump(app, 0.2)
    shell.close()
    pump(app, 0.35)
    total = len(checks)
    passed = sum(1 for c in checks if c["ok"])
    result = {
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "suite": "Round31 real MainWindow overlay + centered viewer + backdrop + floating arrows + webm bounds",
        "platform": os.environ.get("QT_QPA_PLATFORM", ""),
        "passed": passed, "total": total, "errors": errors,
        "screenshots": {
            "1440": str(SHOTS / "viewer_shell_1440.png"),
            "960": str(SHOTS / "viewer_shell_960.png"),
            "1920": str(SHOTS / "viewer_shell_1920.png"),
            "2560": str(SHOTS / "viewer_shell_2560.png"),
            "public_panel_1440": str(SHOTS / "viewer_panel_1440.png"),
            "public_960_alias": str(SHOTS / "viewer_embedded_960.png"),
            "public_1920": str(SHOTS / "viewer_panel_1920.png"),
        },
        "geometry": {"1440": g1440, "960": g960, "matrix": matrix},
        "checks": checks,
    }
    (OUT / "shell_results.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\nSUMMARY passed=%d/%d errors=%d" % (passed, total, len(errors)), flush=True)
    print("RESULTS:", OUT / "shell_results.json", flush=True)
    return 0 if passed == total and not errors else 1


if __name__ == "__main__":
    try:
        rc = main()
    except Exception:
        traceback.print_exc()
        rc = 2
    sys.exit(rc)
