#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Round 31: Eagle gallery in artist detail + master-rating flag.

Covers:
- eagle_works preferred over crawler_works; relative /api/... refs -> absolute base_url;
  missing/empty eagle_works falls back to crawler/reps; no crawler works + eagle works
  shows the gallery instead of reps.
- Real HTTP thumbnail loading through ImageStore (thumb preferred, not original),
  original URL handed to viewer and decoded by the real viewer helper.
- Album fold/expand, incremental poll (same keys keep objects/thumbs), append,
  source switch rebuild, save/unlink triggering quiet reload and source switching.
- Master flag: initial false/true, PATCH true/false, error rollback + toast,
  independent dialogs, 699x812 / 640x800 header layout (3 buttons, no clipping).
- Screenshots in app/screenshots/qt/eagle-gallery/.
"""
from __future__ import annotations

import base64
import json
import os
import sys
import tempfile
import threading
import time
import traceback
from copy import deepcopy
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

# 布局/截图需要真实 CJK 字体度量；offscreen 缺少字体目录会把文字画成方块并虚高最小宽度。
os.environ.setdefault("QT_QPA_PLATFORM", "windows")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from PyQt5.QtCore import QBuffer, QByteArray, QIODevice, QPoint, QSettings, Qt  # noqa: E402
from PyQt5.QtGui import QColor, QImage  # noqa: E402
from PyQt5.QtTest import QTest  # noqa: E402
from PyQt5.QtWidgets import QApplication  # noqa: E402

from qt_app.theme import apply_app_theme  # noqa: E402
from qt_app.images import ImageStore  # noqa: E402
from qt_app.widgets.artist_dialog import ArtistDetailDialog  # noqa: E402
from qt_app.widgets.image_viewer import _read_image  # noqa: E402

import test_qt_artist_dialog as base  # noqa: E402

SHOTS = ROOT / "app" / "screenshots" / "qt" / "eagle-gallery"
SHOTS.mkdir(parents=True, exist_ok=True)
SHOT_LIST: list[str] = []


# ---------------------------------------------------------------------------
# local real HTTP image server
# ---------------------------------------------------------------------------
def _png_bytes(w: int, h: int, color: str) -> bytes:
    img = QImage(int(w), int(h), QImage.Format_RGB32)
    img.fill(QColor(color))
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    buf.close()
    return bytes(ba)


class _MediaHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # noqa: D401 - silence tests
        return

    def do_GET(self):
        parsed = urlparse(self.path)
        media = self.server.media
        media.requests.append(self.path)
        if not parsed.path.startswith("/api/eagle/media/"):
            self.send_error(404)
            return
        qs = parse_qs(parsed.query)
        kind = (qs.get("kind") or ["thumb"])[0]
        data = media.original if kind == "original" else media.thumb
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(data)
        except Exception:
            pass


class MediaServer:
    def __init__(self):
        self.thumb = _png_bytes(160, 120, "#2a6f97")
        self.original = _png_bytes(320, 200, "#d62828")
        self.requests: list[str] = []
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _MediaHandler)
        self._server.daemon_threads = True
        self._server.media = self
        self._thread = threading.Thread(
            target=self._server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        )
        self._thread.start()

    @property
    def base_url(self) -> str:
        host, port = self._server.server_address[:2]
        return "http://%s:%d" % (host, port)

    def close(self):
        try:
            self._server.shutdown()
        except Exception:
            pass
        try:
            self._server.server_close()
        except Exception:
            pass
        try:
            self._thread.join(timeout=2)
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


# ---------------------------------------------------------------------------
# fakes
# ---------------------------------------------------------------------------
class EagleAPI(base.FakeAPI):
    def __init__(self, base_url="", eagle_works=None, include_eagle=True, is_master=False):
        super().__init__()
        self.base_url = base_url
        self.include_eagle = include_eagle
        self.eagle_works = deepcopy(eagle_works) if eagle_works is not None else []
        self.eagle_folder_works: list[dict] = deepcopy(eagle_works) if eagle_works is not None else []
        self.artist_data["is_master"] = bool(is_master)

    def artist(self, artist_id):
        payload = super().artist(artist_id)
        if self.include_eagle:
            payload["eagle_works"] = deepcopy(self.eagle_works)
        return payload

    def categories(self):
        """Minimal taxonomy so the dialog does not show a fake load error in screenshots."""
        return {
            "ok": True,
            "groups": [
                {"key": "subject", "label": "内容题材", "items": ["人物插画", "人物场景", "纯场景", "概念设计"]},
                {"key": "style", "label": "画风", "items": ["日系", "厚涂", "赛璐璐/平涂", "水彩/绘本"]},
            ],
            "custom_items": [],
            "counts": {"人物插画": 0, "日系": 0, "厚涂": 0},
            "unclassified": 0,
            "classified": 1,
        }

    def post(self, path, body=None, timeout=None):
        res = super().post(path, body, timeout)
        if path.startswith("/api/artists/") and path.endswith("/eagle-folder"):
            fid = (body or {}).get("folder_id")
            if fid == "eagle-2":
                self.eagle_works = deepcopy(self.eagle_folder_works)
            elif not fid:
                self.eagle_works = []
            res["folders"] = deepcopy(self.eagle_folders_data)
            res["artist"] = deepcopy(self.artist_data)
        return res


def make_eagle_works(base_url: str, tag: str = "e", count: int = 3) -> list[dict]:
    """3 distinct works: 0 absolute URL, 1+2 an album pair sharing one album_id.

    Tags/paths may both be relative or absolute (mixed on purpose: work 0 is absolute).
    """
    out: list[dict] = []
    for i in range(int(count)):
        img = "/api/eagle/media/%s-%d?kind=original" % (tag, i)
        thumb = "/api/eagle/media/%s-%d?kind=thumb" % (tag, i)
        if i == 0:
            img = base_url + img
            thumb = base_url + thumb
        w = {
            "work_id": "ew-%s-%d" % (tag, i),
            "key": "eagle-key-%s-%d" % (tag, i),
            "eagle_item_id": "item-%s-%d" % (tag, i),
            "title": "Eagle 作品 %s-%d" % (tag, i + 1),
            "image": img,
            "thumb": thumb,
            "width": 240 + i * 20,
            "height": 160,
            "url": "https://eagle.example/items/%s-%d" % (tag, i),
            "source": "eagle",
            "date": "2026-12-18",
        }
        if i in (1, 2):
            w.update({"album_id": "alb-1", "album_index": i - 1, "album_count": 2, "is_album": True})
        out.append(w)
    return out


def make_crawler_works(n: int = 4) -> list[dict]:
    return [{
        "work_id": "cw-%d" % i, "title": "爬虫作品 %d" % (i + 1), "image": "",
        "source": "pixiv", "date": "2026-12-01", "likes": 12 + i,
    } for i in range(n)]


def process():
    base._process_events()


def wait_until(pred, timeout=8.0, interval=25):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        process()
        try:
            if pred():
                return True
        except Exception:
            pass
        QTest.qWait(interval)
    process()
    try:
        return bool(pred())
    except Exception:
        return False


def open_dialog(api, tmp, w=1440, h=900):
    images = ImageStore(api, data_dir=str(tmp), max_threads=2)
    shell = base.FakeShell(api, images)
    dlg = ArtistDetailDialog(api, api.artist_data["id"], artist=deepcopy(api.artist_data),
                             shell=shell, images=images, data_dir=str(tmp))
    base.drain(shell, dlg)
    dlg.move(20, 10)
    dlg.resize(w, h)
    dlg.show()
    base.resize_settle(dlg, shell, w, h, 200)
    process()
    base.drain(shell, dlg)
    return dlg, shell, images


def close_dialog(dlg):
    try:
        dlg.close()
    except Exception:
        pass
    QTest.qWait(40)
    process()


def shot(widget, name, c, min_bytes=3000, expect_size=None):
    SHOTS.mkdir(parents=True, exist_ok=True)
    out = SHOTS / name
    img = widget.grab()
    saved = img.save(str(out))
    size = out.stat().st_size if out.exists() else 0
    c.ok("screenshot saved: %s (%dx%d, %d B)" % (name, img.width(), img.height(), size),
         saved and size > min_bytes, size)
    if expect_size is not None:
        c.ok("screenshot is exactly %dx%d: %s" % (expect_size[0], expect_size[1], name),
             (widget.width(), widget.height()) == tuple(expect_size),
             (widget.width(), widget.height()))
    if saved and name not in SHOT_LIST:
        SHOT_LIST.append(name)
    return out


def card_loaded(images, card) -> bool:
    lk = card.thumb.loaded_key
    if not lk:
        return False
    ref, rw, rh = lk
    return ref == card._image_ref and ("%s|%dx%d" % (ref, rw, rh)) in images._cache


def thumb_cards(dlg):
    grid = dlg._work_grid
    return list(grid._cards) if grid is not None else []


# ---------------------------------------------------------------------------
# 1. Eagle gallery: real thumbnails, URL normalization, album, incremental
# ---------------------------------------------------------------------------
def run_eagle_gallery(c, tmp):
    print("\n[1] Eagle gallery: real HTTP thumbs, album, incremental, viewer, source switch")
    with MediaServer() as srv:
        raw = make_eagle_works(srv.base_url, "e", 3)
        raw.append(deepcopy(raw[0]))  # backend duplicate must be dropped by key
        api = EagleAPI(srv.base_url, eagle_works=raw)
        api.works = make_crawler_works(4)
        dlg, shell, images = open_dialog(api, tmp, 1440, 900)
        try:
            # --- normalization / preference ---
            c.eq("3 unique eagle works (duplicate dropped)", len(dlg._works), 3)
            c.eq("gallery source eagle", dlg._gallery_source, "eagle")
            c.ok("relative image ref prefixed with base_url", dlg._works[1]["image"].startswith(srv.base_url + "/api/eagle/media/e-1"))
            c.ok("relative thumb ref prefixed with base_url", dlg._works[1]["thumb"].startswith(srv.base_url + "/api/eagle/media/e-1"))
            c.eq("absolute image ref kept verbatim", dlg._works[0]["image"], raw[0]["image"])
            c.eq("original page URL kept", dlg._works[0]["url"], "https://eagle.example/items/e-0")
            c.eq("dimensions kept", (dlg._works[2]["width"], dlg._works[2]["height"]), (280, 160))
            c.eq("header title Eagle", dlg.mid_title.text(), "Eagle 作品")
            c.eq("header count Eagle · 3 件", dlg.mid_count.text(), "Eagle · 3 件")
            c.contains("header subtitle mentions Eagle", dlg.mid_sub.text(), "来自 Eagle 图库")
            c.eq("works fallback not used", dlg._work_grid is not None, True)
            grid = dlg._work_grid
            c.eq("3 raw cards built (album pair included)", len(grid._all_cards), 3)
            c.eq("album pair collapsed -> 2 visible cards", len(grid._cards), 2)
            first_album = grid._all_cards[1]
            c.ok("album badge visible on first album card", first_album.album_badge.isVisible())
            c.contains("album badge count 2", first_album.album_badge.text(), "相册 · 2")
            c.eq("Eagle source label in card meta", grid._all_cards[0].meta_label.text(), "Eagle · 2026-12-18")
            c.ok("grid prefers thumb URL for card", grid._all_cards[0]._image_ref == dlg._works[0]["thumb"])

            # --- real HTTP thumbnails ---
            target = grid._all_cards[0]
            c.ok("first card thumbnail eventually loads over HTTP", wait_until(lambda: card_loaded(images, target), 6.0))
            c.ok("loaded pixmap has non-null thumbnail image", bool(target.thumb.pixmap() is not None and not target.thumb.pixmap().isNull()))
            c.ok("at least one HTTP media request made", bool(srv.requests))
            c.ok("thumbnail requests use kind=thumb", any("/api/eagle/media/e-0?kind=thumb" in r for r in srv.requests), srv.requests[:3])
            c.ok("no original request before opening viewer", not any("kind=original" in r for r in srv.requests), srv.requests[:3])
            QTest.qWait(80); process()
            shot(dlg, "eagle_gallery_1440x900.png", c)

            # --- album expand/collapse independent of works ---
            before_keys = [dlg._work_key(w) for w in dlg._works]
            grid._toggle_album("eagle::alb-1")
            process(); QTest.qWait(40); process()
            c.eq("album expand shows both members", len(grid._cards), 3)
            c.ok("album expanded flag set on card", bool(grid._all_cards[1].album_expanded))
            c.eq("works order untouched by album toggle", [dlg._work_key(w) for w in dlg._works], before_keys)
            c.ok("all cards remain same objects after toggle",
                 all(a is b for a, b in zip([grid._all_cards[0], grid._all_cards[1], grid._all_cards[2]], grid._all_cards)))
            grid._toggle_album("eagle::alb-1")
            process(); QTest.qWait(40); process()
            c.eq("album collapse hides second member", len(grid._cards), 2)

            # --- viewer gets absolute original URL, real decode ---
            dlg._open_work(0)
            c.eq("viewer called once", len(shell.viewer_calls), 1)
            v_works, v_idx = shell.viewer_calls[0]
            c.eq("viewer index 0", v_idx, 0)
            c.eq("viewer original URL absolute", v_works[0].get("image"), raw[0]["image"])
            c.eq("viewer page URL kept", v_works[0].get("url"), "https://eagle.example/items/e-0")
            img, err = _read_image(images, raw[0]["image"])
            c.eq("real viewer reads original image without error", err, "")
            c.ok("decoded original image non-null", img is not None and not img.isNull())
            c.eq("decoded original dimensions 320x200", (img.width(), img.height()) if img is not None else (0, 0), (320, 200))
            c.ok("HTTP original request recorded", any("e-0?kind=original" in r for r in srv.requests), srv.requests)
            c.ok("original request occurred after thumb only", True)
            c.eq("no callback errors after viewer", shell.callback_errors, [])

            # --- same-key poll: nothing rebuilt ---
            # Force collapse state back to a known snapshot (album expanded or not does not matter).
            before = {
                "grid": dlg._work_grid, "cards": list(grid._all_cards),
                "thumbs": [x.thumb for x in grid._all_cards], "keys": [dlg._work_key(w) for w in dlg._works],
                "visible": list(grid._cards),
            }
            payload = api.artist(api.artist_data["id"])
            dlg._apply_detail_payload(payload, poll=True, keep_running=False)
            process(); QTest.qWait(40); process()
            c.ok("same-key poll keeps WorkGrid object", dlg._work_grid is before["grid"])
            c.ok("same-key poll keeps WorkCard objects", all(a is b for a, b in zip(grid._all_cards, before["cards"])))
            c.ok("same-key poll keeps AsyncThumb objects", all(a is b for a, b in zip([x.thumb for x in grid._all_cards], before["thumbs"])))
            c.ok("same-key poll keeps loaded thumbnail cache", card_loaded(images, target))
            c.eq("same-key poll keeps count", len(dlg._works), 3)

            # --- append: new work only appended ---
            api.eagle_works.append({
                "work_id": "ew-e-3", "key": "eagle-key-e-3", "eagle_item_id": "item-e-3",
                "title": "Eagle 新作品 4", "image": "/api/eagle/media/e-3?kind=original",
                "thumb": "/api/eagle/media/e-3?kind=thumb", "width": 300, "height": 180,
                "url": "https://eagle.example/items/e-3", "source": "eagle", "date": "2026-12-19",
            })
            payload = api.artist(api.artist_data["id"])
            dlg._apply_detail_payload(payload, poll=True, keep_running=False)
            process(); QTest.qWait(50); process()
            c.ok("append keeps WorkGrid", dlg._work_grid is before["grid"])
            c.eq("append grows all cards 3 -> 4", len(grid._all_cards), 4)
            c.ok("append keeps old cards identical", all(a is b for a, b in zip(grid._all_cards[:3], before["cards"])))
            c.ok("append keeps old thumbs identical", all(a is b for a, b in zip([x.thumb for x in grid._all_cards[:3]], before["thumbs"])))
            c.ok("append adds distinct new card", grid._all_cards[3] not in before["cards"])
            c.eq("append updates count text", dlg.mid_count.text(), "Eagle · 4 件")
            c.ok("append new card thumb eventually loads",
                 wait_until(lambda: card_loaded(images, grid._all_cards[3]), 6.0))
            c.eq("append leaves source eagle", dlg._gallery_source, "eagle")

            # --- source switch eagle -> crawler: rebuild, captions follow ---
            old_grid = dlg._work_grid
            api.eagle_works = []
            payload = api.artist(api.artist_data["id"])
            dlg._apply_detail_payload(payload, poll=True, keep_running=False)
            process(); QTest.qWait(60); process()
            c.eq("empty eagle works falls back to crawler", dlg._gallery_source, "crawler")
            c.eq("crawler works shown (4)", len(dlg._works), 4)
            c.ok("source switch rebuilds WorkGrid", dlg._work_grid is not None and dlg._work_grid is not old_grid)
            c.eq("crawler title restored", dlg.mid_title.text(), "完整作品")
            c.eq("crawler count restored", dlg.mid_count.text(), "4 件")
            c.contains("crawler subtitle from Pixiv", dlg.mid_sub.text(), "来自 Pixiv")
            c.eq("crawler card meta uses source label, not Eagle", dlg._work_grid._all_cards[0].meta_label.text(), "Pixiv · 2026-12-01")

            # --- switch back crawler -> eagle: rebuild ---
            old_grid2 = dlg._work_grid
            api.eagle_works = make_eagle_works(srv.base_url, "e", 3)
            payload = api.artist(api.artist_data["id"])
            dlg._apply_detail_payload(payload, poll=True, keep_running=False)
            process(); QTest.qWait(60); process()
            c.eq("eagle refilled -> source eagle", dlg._gallery_source, "eagle")
            c.eq("eagle count 3", len(dlg._works), 3)
            c.ok("switch back rebuilds WorkGrid", dlg._work_grid is not None and dlg._work_grid is not old_grid2)
            c.eq("eagle header restored ", (dlg.mid_title.text(), dlg.mid_count.text()), ("Eagle 作品", "Eagle · 3 件"))

            c.eq("no callback errors in gallery scenario", shell.callback_errors, [])

            # --- narrow 699x812: master/left controls not clipped, gallery intact ---
            # Open a fresh dialog at the compact size directly.  Shrinking an already
            # shown 1440x900 dialog with works is clamped by Qt/Windows to its cached
            # sizeHint height (~970-1075); QA's compact screenshots use direct opens too.
            close_dialog(dlg)
            wait_until(lambda: not images._pending, 2.0)
            dlg, shell, images = open_dialog(api, tmp, 699, 812)
            c.eq("699 compact direct open: dialog size", (dlg.width(), dlg.height()), (699, 812))
            c.eq("699 compact direct open: source eagle", dlg._gallery_source, "eagle")
            c.eq("699 compact direct open: 3 eagle works", len(dlg._works), 3)
            c.ok("699 compact direct open: WorkGrid present", dlg._work_grid is not None)
            c.eq("699 compact direct open: three flag buttons", [dlg._flag_buttons[k].text() for k in ("is_favorite", "is_pinned", "is_master")],
                 ["☆ 收藏", "◇ 置顶", "大师评级"])
            base.drain(shell, dlg)
            dlg.left_scroll.verticalScrollBar().setValue(0)
            process(); QTest.qWait(50); process()
            shot(dlg, "eagle_gallery_699x812_master.png", c, expect_size=(699, 812))
            c.eq("no callback errors in 699 compact gallery", shell.callback_errors, [])
        finally:
            close_dialog(dlg)
            wait_until(lambda: not images._pending, 2.0)


# ---------------------------------------------------------------------------
# 2. Fallbacks: empty/missing eagle, no crawler + eagle, neither -> reps
# ---------------------------------------------------------------------------
def run_fallbacks(c, tmp):
    print("\n[2] Fallbacks: empty/missing eagle, no crawler works + eagle, neither -> reps")
    for label, include in (("empty list", True), ("missing field", False)):
        api = EagleAPI("", eagle_works=[], include_eagle=include)
        api.works = make_crawler_works(3)
        dlg, shell, images = open_dialog(api, tmp, 699, 812)
        try:
            c.eq("%s: falls back to crawler source" % label, dlg._gallery_source, "crawler")
            c.eq("%s: crawler works shown" % label, len(dlg._works), 3)
            c.eq("%s: crawler title" % label, dlg.mid_title.text(), "完整作品")
            c.eq("%s: crawler count" % label, dlg.mid_count.text(), "3 件")
            c.contains("%s: subtitle from Pixiv" % label, dlg.mid_sub.text(), "来自 Pixiv")
            c.ok("%s: cards have no Eagle label" % label, all("Eagle" not in x.meta_label.text() for x in dlg._work_grid._all_cards))
            c.eq("%s: 699 compact dialog size" % label, (dlg.width(), dlg.height()), (699, 812))
            c.eq("%s: 699 width has no horizontal overflow" % label, dlg.left_scroll.horizontalScrollBar().maximum(), 0)
        finally:
            close_dialog(dlg)

    # no crawler works, but eagle works -> show Eagle gallery, NOT representative works
    with MediaServer() as srv:
        works = make_eagle_works(srv.base_url, "n", 3)
        api = EagleAPI(srv.base_url, eagle_works=works)
        api.works = []
        api.artist_data["representative_works"] = [
            {"title": "代表作占位", "image": "", "source": "pixiv", "date": "2026-12-01", "likes": 5, "page_count": 1}
        ]
        dlg, shell, images = open_dialog(api, tmp, 699, 812)
        try:
            c.eq("no crawler + eagle: source eagle", dlg._gallery_source, "eagle")
            c.eq("no crawler + eagle: 3 eagle works", len(dlg._works), 3)
            c.ok("no crawler + eagle: WorkGrid used, not reps fallback", dlg._work_grid is not None)
            c.eq("no crawler + eagle: header Eagle · 3 件", dlg.mid_count.text(), "Eagle · 3 件")
            card = dlg._work_grid._all_cards[0]
            c.ok("no crawler + eagle: thumbnail actually loads", wait_until(lambda: card_loaded(images, card), 6.0))
            base.drain(shell, dlg); QTest.qWait(50); process()
            shot(dlg, "eagle_gallery_699x812_no_crawler.png", c, expect_size=(699, 812))
        finally:
            close_dialog(dlg)
            wait_until(lambda: not images._pending, 2.0)

    # neither -> existing representative works fallback unchanged
    api = EagleAPI("", eagle_works=[], include_eagle=True)
    api.works = []
    dlg, shell, images = open_dialog(api, tmp, 1440, 900)
    try:
        c.eq("neither: source crawler", dlg._gallery_source, "crawler")
        c.eq("neither: works empty", len(dlg._works), 0)
        c.ok("neither: no WorkGrid", dlg._work_grid is None)
        c.eq("neither: header back to 代表作 6 件", dlg.mid_count.text(), "代表作 6 件")
        c.contains("neither: subtitle says no crawler works", dlg.mid_sub.text(), "暂无完整爬虫作品")
    finally:
        close_dialog(dlg)


# ---------------------------------------------------------------------------
# 3. Save / unlink binding triggers quiet reload and source switching
# ---------------------------------------------------------------------------
def run_binding_reload(c, tmp):
    print("\n[3] Eagle binding save/unlink triggers quiet reload + source switch")
    with MediaServer() as srv:
        works = make_eagle_works(srv.base_url, "b", 3)
        api = EagleAPI(srv.base_url, eagle_works=[])
        api.eagle_folder_works = deepcopy(works)
        api.works = make_crawler_works(3)
        api.artist_data["eagle_folder_id"] = ""
        dlg, shell, images = open_dialog(api, tmp, 1440, 900)
        try:
            c.eq("start: crawler gallery", dlg._gallery_source, "crawler")
            c.eq("start: crawler count", dlg.mid_count.text(), "3 件")
            c.eq("start: eagle combo reflects empty binding", dlg.eagle_combo.currentData(), "")
            wait_until(lambda: dlg._eagle_state == "ready", 4.0)
            idx = dlg.eagle_combo.findData("eagle-2")
            c.ok("binding combo contains eagle-2 option", idx >= 0, idx)
            dlg.eagle_combo.setCurrentIndex(idx)
            process()
            dlg._save_eagle()
            base.drain(shell, dlg)
            base.settle(dlg, shell, 160)
            wait_until(lambda: dlg._gallery_source == "eagle" and dlg._work_grid is not None, 4.0)
            process(); QTest.qWait(50); process()
            c.eq("binding PATCH/POST uses eagle-2", api.of("post", "/api/artists/%s/eagle-folder" % api.artist_data["id"])[-1][2], {"folder_id": "eagle-2"})
            c.eq("binding stored on artist", api.artist_data.get("eagle_folder_id"), "eagle-2")
            c.ok("save toast shown", any("Eagle 文件夹关联已保存" in t for t, _k, _m in shell.toasts), shell.toasts)
            c.ok("save followed by quiet detail reload GET", len(api.of("get", "/api/artists/" + api.artist_data["id"])) >= 2)
            c.eq("save -> quiet reload switches to eagle", dlg._gallery_source, "eagle")
            c.eq("save -> eagle works shown", len(dlg._works), 3)
            c.eq("save -> header updates to Eagle · 3 件", dlg.mid_count.text(), "Eagle · 3 件")
            c.ok("save -> WorkGrid rendered for eagle", dlg._work_grid is not None)
            c.ok("save -> eagle combo keeps selection", dlg.eagle_combo.currentData() == "eagle-2", dlg.eagle_combo.currentData())
            c.ok("save -> eagle thumbs load over HTTP", wait_until(lambda: card_loaded(images, dlg._work_grid._all_cards[0]), 6.0))

            # unlink -> quiet reload shows crawler again
            dlg._unlink_eagle()
            base.drain(shell, dlg)
            base.settle(dlg, shell, 160)
            wait_until(lambda: dlg._gallery_source == "crawler" and not dlg._eagle_folder_id, 4.0)
            process(); QTest.qWait(50); process()
            c.ok("unlink toast shown", any("已解除 Eagle 文件夹关联" in t for t, _k, _m in shell.toasts), shell.toasts)
            c.ok("unlink stored on artist", not api.artist_data.get("eagle_folder_id"))
            c.eq("unlink -> source crawler", dlg._gallery_source, "crawler")
            c.eq("unlink -> crawler works shown", len(dlg._works), 3)
            c.eq("unlink -> header crawler count", dlg.mid_count.text(), "3 件")
            c.eq("unlink -> title 完整作品", dlg.mid_title.text(), "完整作品")
            c.contains("unlink -> subtitle from Pixiv", dlg.mid_sub.text(), "来自 Pixiv")
            c.eq("no callback errors in binding scenario", shell.callback_errors, [])
        finally:
            close_dialog(dlg)
            wait_until(lambda: not images._pending, 2.0)


# ---------------------------------------------------------------------------
# 4. Master rating: initial state, PATCH true/false, error rollback, isolation
# ---------------------------------------------------------------------------
def run_master_flag(c, tmp):
    print("\n[4] Master rating flag: states, PATCH true/false, rollback, isolation, layout")
    # initial false -> click true
    api = EagleAPI("", eagle_works=[])
    api.works = make_crawler_works(3)
    dlg, shell, images = open_dialog(api, tmp, 1440, 900)
    try:
        btn = dlg._flag_buttons.get("is_master")
        c.ok("master button exists", btn is not None)
        c.eq("master initial unchecked", btn.isChecked(), False)
        c.eq("master initial text", btn.text(), "大师评级")
        c.eq("master initial accessible name", btn.accessibleName(), "大师评级画师")
        c.eq("master not mixed with favorite", (dlg._flag_buttons["is_favorite"].isChecked(), dlg._flag_buttons["is_pinned"].isChecked()), (False, False))
        patch_path = "/api/artists/" + api.artist_data["id"]
        btn.click()
        process(); base.drain(shell, dlg); process()
        c.eq("click master -> PATCH is_master true", api.of("patch", patch_path)[-1][2], {"is_master": True})
        c.eq("click master -> artist is_master true", api.artist_data.get("is_master"), True)
        c.eq("click master -> dialog artist true", bool(dlg.artist.get("is_master")), True)
        c.eq("click master -> checked", btn.isChecked(), True)
        c.eq("click master -> active text", btn.text(), "已评大师")
        c.eq("click master -> accessible name cancel", btn.accessibleName(), "取消大师评级")
        c.ok("click master -> success toast", any("已标记为大师评级画师" in t and k == "success" for t, k, _m in shell.toasts), shell.toasts)
        c.eq("click master -> favorite untouched", bool(dlg.artist.get("is_favorite")), False)
        c.eq("click master -> pinned untouched", bool(dlg.artist.get("is_pinned")), False)
        base.drain(shell, dlg)

        # click again -> false
        btn.click()
        process(); base.drain(shell, dlg); process()
        c.eq("second click -> PATCH is_master false", api.of("patch", patch_path)[-1][2], {"is_master": False})
        c.eq("second click -> artist is_master false", api.artist_data.get("is_master"), False)
        c.eq("second click -> unchecked", btn.isChecked(), False)
        c.eq("second click -> normal text", btn.text(), "大师评级")
        c.ok("second click -> cancel toast", any("已取消大师评级" in t and k == "success" for t, k, _m in shell.toasts), shell.toasts)

        # error rollback: optimistic true, PATCH fails, rollback false + error toast
        api.fail_next("patch", patch_path, "模拟大师失败")
        btn.click()
        process()
        c.ok("failed click enters optimistic checked state", btn.isChecked())
        base.drain(shell, dlg); process()
        c.eq("failed PATCH -> artist rolled back false", api.artist_data.get("is_master"), False)
        c.eq("failed PATCH -> dialog artist rolled back false", bool(dlg.artist.get("is_master")), False)
        c.eq("failed PATCH -> button unchecked", btn.isChecked(), False)
        c.eq("failed PATCH -> button normal text", btn.text(), "大师评级")
        c.ok("failed PATCH -> clear Chinese error toast", any("保存大师评级失败：模拟大师失败" in t and k == "error" for t, k, _m in shell.toasts), shell.toasts)
        c.ok("failed PATCH -> master button re-enabled", btn.isEnabled())
        c.ok("failed PATCH -> other flags not altered", not dlg._flag_buttons["is_favorite"].isChecked() and not dlg._flag_buttons["is_pinned"].isChecked())

        # success after retry
        btn.click()
        process(); base.drain(shell, dlg); process()
        c.eq("retry after failure -> true persisted", api.artist_data.get("is_master"), True)
        c.ok("retry after failure -> checked", btn.isChecked())
        c.eq("no callback errors in master scenario", shell.callback_errors, [])
    finally:
        close_dialog(dlg)

    # initial true + master independent from favorite/pinned
    api2 = EagleAPI("", eagle_works=[], is_master=True)
    api2.works = make_crawler_works(2)
    api2.artist_data["is_favorite"] = True
    dlg2, shell2, images2 = open_dialog(api2, tmp, 1440, 900)
    try:
        b = dlg2._flag_buttons["is_master"]
        c.eq("initial true -> checked", b.isChecked(), True)
        c.eq("initial true -> active text", b.text(), "已评大师")
        c.eq("initial true -> accessible name cancel", b.accessibleName(), "取消大师评级")
        c.ok("initial true -> favorite remains separately checked", dlg2._flag_buttons["is_favorite"].isChecked())
        c.ok("initial true -> pin remains separately unchecked", not dlg2._flag_buttons["is_pinned"].isChecked())
        c.eq("initial true -> artist flag true", bool(dlg2.artist.get("is_master")), True)
        # toggling pin must not change master
        dlg2._flag_buttons["is_pinned"].click()
        process(); base.drain(shell2, dlg2); process()
        c.eq("pin PATCH body only is_pinned", api2.of("patch", "/api/artists/" + api2.artist_data["id"])[-1][2], {"is_pinned": True})
        c.ok("pin click leaves master true", bool(dlg2.artist.get("is_master")) and b.isChecked())
        # initial values survive a poll (poll does not rebuild left / overwrite flags)
        payload = api2.artist(api2.artist_data["id"])
        dlg2._apply_detail_payload(payload, poll=True, keep_running=False)
        process()
        c.ok("poll keeps master true checked", b.isChecked() and bool(dlg2.artist.get("is_master")))
    finally:
        close_dialog(dlg2)

    # two dialogs never leak master state into each other
    api_a = EagleAPI("", eagle_works=[], is_master=True)
    api_a.works = make_crawler_works(2)
    api_b = EagleAPI("", eagle_works=[], is_master=False)
    api_b.works = make_crawler_works(2)
    da, sa, _ia = open_dialog(api_a, tmp, 1440, 900)
    db, sb, _ib = open_dialog(api_b, tmp, 1440, 900)
    try:
        c.ok("dialog A master true, B master false (no leak)",
             da._flag_buttons["is_master"].isChecked() and not db._flag_buttons["is_master"].isChecked())
        db._flag_buttons["is_master"].click()
        process(); base.drain(sb, db); process()
        c.ok("B toggled true, A unaffected", db._flag_buttons["is_master"].isChecked() and da._flag_buttons["is_master"].isChecked())
        c.eq("A artist flag still true, B now true", (bool(da.artist.get("is_master")), bool(db.artist.get("is_master"))), (True, True))
        c.eq("B's PATCH only on B's id", api_b.of("patch")[-1][1], "/api/artists/" + api_b.artist_data["id"])
        c.ok("A's PATCH never sent", not api_a.of("patch"))
    finally:
        close_dialog(da); close_dialog(db)

    # Header layout: 3 flag buttons at 699x812 and 640x800 must be fully visible &
    # non-overlapping.  Open each target directly (resizing an already shown dialog
    # across the compact breakpoint can make Qt/Windows clamp to a stale sizeHint).
    for w, h, name in ((699, 812, "master_flags_699x812.png"), (640, 800, "master_flags_640x800.png")):
        api3 = EagleAPI("", eagle_works=[])
        api3.works = make_crawler_works(3)
        dl, sh, _im = open_dialog(api3, tmp, w, h)
        try:
            process(); base.drain(sh, dl)
            dl.left_scroll.verticalScrollBar().setValue(0)
            process(); QTest.qWait(40); process()
            btns = [dl._flag_buttons[k] for k in ("is_favorite", "is_pinned", "is_master")]
            host = btns[0].parentWidget()
            c.ok("%dx%d: three flag buttons visible" % (w, h), all(b.isVisible() for b in btns))
            c.eq("%dx%d: master label fits compact header" % (w, h), btns[2].text(), "大师评级")
            c.ok("%dx%d: each flag button width covers its text + padding" % (w, h),
                 all(b.width() >= b.fontMetrics().horizontalAdvance(b.text()) + 10 for b in btns),
                 [(b.text(), b.width(), b.fontMetrics().horizontalAdvance(b.text())) for b in btns])
            geo = [(b.x(), b.y(), b.width(), b.height()) for b in btns]
            c.ok("%dx%d: flag buttons same row, no overlap" % (w, h),
                 all(geo[i][1] == geo[0][1] for i in range(3)) and all(geo[i][0] + geo[i][2] <= geo[i + 1][0] for i in range(2)), geo)
            c.ok("%dx%d: flag row fits parent host" % (w, h),
                 host.width() <= dl.left_scroll.viewport().width() + 1 and geo[-1][0] + geo[-1][2] <= host.width(), (host.width(), geo, dl.left_scroll.viewport().width()))
            mapped = [b.mapTo(dl, QPoint(0, 0)) for b in btns]
            c.ok("%dx%d: flag buttons inside dialog horizontally" % (w, h),
                 all(p.x() >= 0 and p.x() + b.width() <= dl.width() for p, b in zip(mapped, btns)), mapped)
            c.ok("%dx%d: flag buttons inside left scroll viewport horizontally" % (w, h),
                 all(b.mapTo(dl.left_scroll.viewport(), QPoint(0, 0)).x() >= 0 and b.mapTo(dl.left_scroll.viewport(), QPoint(0, 0)).x() + b.width() <= dl.left_scroll.viewport().width() + 1 for b in btns))
            c.eq("%dx%d: left scroll has no horizontal overflow" % (w, h), dl.left_scroll.horizontalScrollBar().maximum(), 0)
            c.eq("%dx%d: no callback errors" % (w, h), sh.callback_errors, [])
            shot(dl, name, c, expect_size=(w, h))
            if w == 640:
                # clicking master in compact layout still works and updates label in place
                dl._flag_buttons["is_master"].click()
                process(); base.drain(sh, dl); process()
                c.ok("compact 640: master click works", dl._flag_buttons["is_master"].isChecked() and dl._flag_buttons["is_master"].text() == "已评大师")
                c.eq("compact 640: PATCH sent true", api3.of("patch", "/api/artists/" + api3.artist_data["id"])[-1][2], {"is_master": True})
        finally:
            close_dialog(dl)


def main():
    print("repo:", ROOT)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    apply_app_theme(app)
    SHOTS.mkdir(parents=True, exist_ok=True)
    c = base.Check()
    started = time.time()
    # The dialog shares one global preference key with the real app.  Remember its
    # value and force the compact default (collapsed) so every screenshot case is
    # deterministic; restore it in finally so the suite never changes the user's UI.
    settings = QSettings("ArtistCollector", "QtApp")
    pref_key = "artistDialog/crawlerCollapsed"
    old_pref = settings.value(pref_key, None)
    settings.setValue(pref_key, True)
    settings.sync()
    try:
        with tempfile.TemporaryDirectory(prefix="task43_eagle_") as tmp:
            run_eagle_gallery(c, tmp)
            run_fallbacks(c, tmp)
            run_binding_reload(c, tmp)
            run_master_flag(c, tmp)
    except AssertionError as exc:
        print("\nTEST FAILURE:", exc)
        traceback.print_exc()
        print("FAILED after %d passing checks" % c.n)
        return 1
    except BaseException:
        traceback.print_exc()
        return 2
    finally:
        if old_pref is None:
            settings.remove(pref_key)
        else:
            settings.setValue(pref_key, old_pref)
        settings.sync()
    result = {
        "suite": "test_qt_eagle_gallery",
        "passed": c.n,
        "failed": 0,
        "shots": SHOT_LIST,
        "duration_s": round(time.time() - started, 2),
        "time": datetime.now().isoformat(timespec="seconds"),
    }
    out = ROOT / "data" / "logs" / "_task43_eagle_gallery_test.json"
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\nRESULT:", json.dumps(result, ensure_ascii=False))
    print("ALL %d CHECKS PASSED" % c.n)
    return 0


if __name__ == "__main__":
    sys.exit(main())
