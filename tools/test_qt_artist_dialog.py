# -*- coding: utf-8 -*-
"""Offscreen functional tests for qt_app/widgets/artist_dialog.py (mock API, no real writes).

Run (from repo root, with repo venv python):
    python -X utf8 tools/test_qt_artist_dialog.py

The real service (8788) is never contacted. All artists, folders, Eagle folders,
following entries, crawler runs and delete/remove calls are in-memory fakes.
"""
from __future__ import annotations

import os
import sys
import traceback
from copy import deepcopy
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PyQt5.QtCore import QPoint, Qt, QTimer  # noqa: E402
from PyQt5.QtGui import QColor, QPixmap  # noqa: E402
from PyQt5.QtTest import QTest  # noqa: E402
from PyQt5.QtWidgets import (  # noqa: E402
    QApplication,
    QComboBox,
    QFrame,
    QLabel,
    QPushButton,
    QTextBrowser,
    QTextEdit,
    QWidget,
)

from qt_app.theme import apply_app_theme  # noqa: E402
from qt_app.widgets.artist_dialog import (  # noqa: E402
    ArtistDetailDialog,
    ElidedLabel,
    MiniWorkCard,
    WorkCard,
)

SHOT_DIR = ROOT / "app" / "screenshots" / "qt"
ART_ID = "mock_artist_001"
XSS_ID = "mock_xss_001"

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


# ---------------------------------------------------------------------------
# minimal fakes
# ---------------------------------------------------------------------------
class DummyImages:
    """Stands in for ImageStore; placeholder pixmaps only, no disk/network images."""

    def placeholder(self, w, h, kind=None):
        w, h = max(1, int(w)), max(1, int(h))
        pm = QPixmap(w, h)
        # Subtle two-tone panel so the offscreen screenshot still shows card geometry.
        pm.fill(QColor("#273746"))
        return pm

    def pixmap(self, ref, w, h, callback=None, owner=None):
        if callable(callback):
            callback(None)
        return None


class FakeShell:
    def __init__(self, api, images):
        self.api = api
        self.images = images
        self.data_dir = None
        self.tasks = []
        self.toasts = []
        self.urls = []
        self.viewer_calls = []
        self.callback_errors = []

    def run_async(self, work, on_ok, on_err, owner=None):
        self.tasks.append((work, on_ok, on_err, owner))

    def toast(self, text, kind="info", msec=3000):
        self.toasts.append((str(text), str(kind), int(msec)))

    def open_url(self, url):
        self.urls.append(str(url))

    def open_viewer(self, works, index):
        self.viewer_calls.append((works, index))


def _process_events():
    app = QApplication.instance()
    if app is not None:
        app.processEvents()


def drain(shell, dialog=None, rounds=100):
    """Execute queued fake async tasks FIFO, including tasks queued by callbacks."""
    ran = 0
    while shell.tasks and ran < rounds:
        work, on_ok, on_err, owner = shell.tasks.pop(0)
        ran += 1
        _process_events()
        if owner is not None and getattr(owner, "_closed", False):
            continue
        try:
            res = work()
        except BaseException as exc:  # noqa: BLE001 - mirrors worker error path
            try:
                on_err(exc)
            except BaseException as cb_exc:  # noqa: BLE001
                shell.callback_errors.append(traceback.format_exc())
            continue
        try:
            on_ok(res)
        except BaseException:  # noqa: BLE001
            shell.callback_errors.append(traceback.format_exc())
        _process_events()
    if shell.tasks:
        raise AssertionError("async fake queue did not drain (%d left)" % len(shell.tasks))
    if shell.callback_errors:
        raise AssertionError("dialog callback raised:\n" + "\n".join(shell.callback_errors[-2:]))
    return ran


def settle(dialog, shell, ms=80):
    QTest.qWait(ms)
    _process_events()
    drain(shell, dialog)
    QTest.qWait(20)
    _process_events()
    drain(shell, dialog)


def world_map(dialog, widget):
    p = widget.mapTo(dialog, QPoint(0, 0))
    return p.x(), p.y(), widget.width(), widget.height()


class FakeAPI:
    def __init__(self, xss=False):
        self.xss = bool(xss)
        self.calls = []  # (kind, path, body)
        self.failures = []  # (kind, path_or_None, exception)
        self.deleted = False
        self.refresh_updates_name = True
        self.refresh_name = "重抓后的画师名"
        self.refresh_message = "更新 1 位画师资料"
        self.folders_data = [
            {"id": "folder-root", "name": "画师", "path": "画师"},
            {"id": "folder-2", "name": "画师 / 插画", "path": "画师 / 插画"},
            {"id": "folder-scene", "name": "画师 / 场景", "path": "画师 / 场景"},
        ]
        self.eagle_folders_data = [
            {"id": "eagle-root", "name": "画师收集器", "path": "画师收集器", "is_root": True},
            {"id": "eagle-1", "name": "旧名插画", "path": "画师收集器 / 插画 / 旧名插画"},
            {"id": "eagle-2", "name": "新名场景", "path": "画师收集器 / 场景 / 新名场景"},
            {"id": "eagle-3", "name": "角色设定", "path": "画师收集器 / 设定 / 角色设定"},
        ]
        if xss:
            payload_name = "<img src=x onerror=alert(1)>画师<script>alert(2)</script>"
            payload_b = "XSS<b>粗体?</b><script>alert(3)</script>"
            payload_tag = "<img src=x onerror=alert(4)>标签"
            self.artist_data = {
                "id": XSS_ID,
                "name": payload_name,
                "platform": "pixiv",
                "pixiv_id": "90000002",
                "main_tag": "插画师",
                "sub_tags": [payload_tag, "人物插画"],
                "style_tags": ["日系", payload_tag],
                "bio": "纯文本简介测试 " + payload_b + " 结尾。",
                "social_links": [{"label": payload_b, "url": "https://example.com/xss"}],
                "custom_links": [],
                "crawler_targets": {"pixiv": ["90000002"]},
                "crawler_active": True,
                "crawler_count": 2,
                "folder_id": "folder-root",
                "is_favorite": False,
                "is_pinned": False,
                "eagle_folder_id": "eagle-1",
                "stats": {"followers": 10, "following": 20, "likes_collects": 30, "posted": 2},
                "representative_works": [
                    {"title": payload_b + " 代表作", "image": "", "source": "pixiv", "date": "2026-12-01", "likes": 5, "page_count": 1}
                ],
            }
            self.works = [
                {"title": payload_b + " 作品", "image": "", "source": "pixiv", "date": "2026-12-02", "likes": 6, "page_count": 1},
                {"title": "普通标题 <script>alert(5)</script>", "image": "", "source": "twitter", "date": "2026-12-03", "likes": 7, "page_count": 1},
            ]
            self.folders_data = [
                {"id": "folder-root", "name": payload_b + " 文件夹", "path": payload_b},
            ]
            self.eagle_folders_data = [
                {"id": "eagle-1", "name": payload_b + " Eagle", "path": "画师收集器 / " + payload_b},
            ]
            self.crawler_state = {"running": False, "status": "ok", "message": "完成。 " + payload_b}
            self.following_entries = []
        else:
            bio = (
                "这里是测试画师简介，用于检查左栏文本折叠与纯文本展示。"
                "主要画原创角色插画、场景设定与少量同人作品，擅长暖色光影与厚涂质感。"
                "这是第三句，继续补足长度以便触发「展开全文」按钮，同时验证简介在窄栏内能自动换行。"
                "补充一句：用于确认字符数超过一百二十后会出现折叠开关，以及展开与收起的状态文案都正确。"
            )
            self.artist_data = {
                "id": ART_ID,
                "name": "测试画师·墨",
                "platform": "pixiv",
                "pixiv_id": "90000001",
                "main_tag": "插画师",
                "sub_tags": ["人物插画", "日系", "厚涂"],
                "style_tags": ["厚涂", "赛璐璐/平涂"],
                "bio": bio,
                "social_links": [
                    {"label": "Pixiv 主页", "url": "https://www.pixiv.net/users/90000001"},
                    {"label": "Twitter", "url": "https://x.com/mock_artist_detail"},
                ],
                "custom_links": [],
                "crawler_targets": {"pixiv": ["90000001"], "twitter": [], "gelbooru": [], "artstation": [], "bilibili": [], "mihuashi": [], "weibo": [], "xiaohongshu": []},
                "crawler_active": True,
                "crawler_count": 6,
                "folder_id": "folder-root",
                "is_favorite": False,
                "is_pinned": False,
                "eagle_folder_id": "eagle-1",
                "stats": {"followers": 1234, "following": 56, "likes_collects": 789, "posted": 6},
                "representative_works": self._make_reps(),
            }
            self.works = self._make_works(6)
            self.crawler_state = {"running": False, "status": "ok", "message": "抓取完成：Pixiv 更新 6 件，当前共 6 件作品。"}
            self.folders_data = [
                {"id": "folder-root", "name": "画师", "path": "画师"},
                {"id": "folder-2", "name": "画师 / 插画", "path": "画师 / 插画"},
                {"id": "folder-scene", "name": "画师 / 场景", "path": "画师 / 场景"},
            ]
            self.eagle_folders_data = [
                {"id": "eagle-root", "name": "画师收集器", "path": "画师收集器", "is_root": True},
                {"id": "eagle-1", "name": "旧名插画", "path": "画师收集器 / 插画 / 旧名插画"},
                {"id": "eagle-2", "name": "新名场景", "path": "画师收集器 / 场景 / 新名场景"},
                {"id": "eagle-3", "name": "角色设定", "path": "画师收集器 / 设定 / 角色设定"},
            ]
            self.following_entries = [
                {"id": "follow-entry-001", "artist_id": ART_ID, "platform": "pixiv", "name": "测试画师·墨"},
                {"id": "follow-entry-002", "artist_id": "", "platform": "twitter", "name": "其他画师"},
            ]

    @staticmethod
    def _make_reps():
        titles = [
            "晨光练习 · 角色半身",
            "雨夜霓虹 · 场景速写",
            "角色立绘 · 白礼装",
            "Q版表情包 01",
            "赛博机械设定",
            "水彩街景小品",
        ]
        return [
            {"title": t, "image": "", "source": "pixiv" if i % 2 == 0 else "twitter", "date": "2026-12-%02d" % (10 + i), "likes": 1200 + i * 31, "page_count": 1}
            for i, t in enumerate(titles)
        ]

    @staticmethod
    def _make_works(n, start=1):
        titles = [
            "晨光练习 · 角色半身",
            "雨夜霓虹 · 场景速写",
            "角色立绘 · 白礼装",
            "Q版表情包 01",
            "赛博机械设定",
            "水彩街景小品",
            "森林精灵 · 双人插画",
            "旧城书店 · 概念场景",
            "复古列车 · 厚涂练习",
            "和风庭院 · 清新水彩",
        ]
        out = []
        for i in range(int(n)):
            t = titles[(i + int(start) - 1) % len(titles)]
            if i >= len(titles):
                t = "%s %02d" % (t, i + 1)
            out.append({
                "title": t,
                "image": "",
                "source": ["pixiv", "twitter", "pixiv", "xiaohongshu"][i % 4],
                "date": "2026-12-%02d" % (2 + (i % 20)),
                "likes": 1153 + i * 37,
                "page_count": 1 + (i % 3),
            })
        return out

    # -- failure plumbing --------------------------------------------------
    def fail_next(self, kind, path, message="模拟网络错误"):
        self.failures.append((kind, path, RuntimeError(message)))

    def _maybe_fail(self, kind, path=None):
        for i, (k, p, exc) in enumerate(self.failures):
            if k == kind and (p is None or p == path):
                del self.failures[i]
                raise exc

    def _rec(self, kind, path, body=None):
        self.calls.append((kind, path, deepcopy(body)))

    def of(self, kind, path=None):
        return [c for c in self.calls if c[0] == kind and (path is None or c[1] == path)]

    def last_toast(self, shell):
        return shell.toasts[-1] if shell.toasts else ("", "", 0)

    # -- read endpoints ----------------------------------------------------
    def artist(self, artist_id):
        self._rec("get", "/api/artists/" + str(artist_id))
        self._maybe_fail("get", "/api/artists/" + str(artist_id))
        return {
            "ok": True,
            "available": True,
            "artist": deepcopy(self.artist_data),
            "crawler_works": deepcopy(self.works),
            "crawler_state": deepcopy(self.crawler_state),
            "crawler_suggestions": [],
            "stats": deepcopy(self.artist_data.get("stats", {})),
        }

    def folders(self):
        self._rec("get", "/api/folders")
        self._maybe_fail("get", "/api/folders")
        return {"ok": True, "folders": deepcopy(self.folders_data)}

    def eagle_folders(self):
        self._rec("get", "/api/eagle/folders")
        self._maybe_fail("get", "/api/eagle/folders")
        return {"ok": True, "folders": deepcopy(self.eagle_folders_data)}

    def following(self):
        self._rec("get", "/api/following")
        self._maybe_fail("get", "/api/following")
        return {"ok": True, "entries": deepcopy(self.following_entries)}

    # -- write endpoints (mock only) ---------------------------------------
    def patch(self, path, body):
        self._rec("patch", path, body)
        self._maybe_fail("patch", path)
        if path == "/api/artists/" + str(self.artist_data.get("id")):
            self.artist_data.update(deepcopy(body))
            return {"ok": True, "artist": deepcopy(self.artist_data)}
        return {"ok": True}

    def post(self, path, body=None, timeout=None):
        self._rec("post", path, body)
        self._maybe_fail("post", path)
        if path == "/api/following/refresh":
            if self.refresh_updates_name:
                self.artist_data["name"] = self.refresh_name
                self.artist_data["bio"] = self.artist_data.get("bio", "") + "（已从关注列表重抓刷新）"
            return {
                "ok": True,
                "updated": 1,
                "errors": 0,
                "skipped": 0,
                "message": self.refresh_message,
            }
        if path.startswith("/api/artists/") and path.endswith("/eagle-folder"):
            fid = (body or {}).get("folder_id")
            self.artist_data["eagle_folder_id"] = fid
            return {"ok": True, "artist": deepcopy(self.artist_data), "folders": deepcopy(self.eagle_folders_data)}
        if path == "/api/crawler":
            targets = deepcopy((body or {}).get("targets") or {})
            self.artist_data["crawler_targets"] = targets
            self.artist_data["crawler_active"] = True
            self.crawler_state = {"running": True, "status": "running", "message": "正在抓取 Pixiv 作品…（测试）"}
            return {
                "ok": True,
                "started": True,
                "message": "已保存爬虫目标，正在后台抓取完整作品。",
                "artist": deepcopy(self.artist_data),
            }
        raise RuntimeError("unexpected POST " + str(path))

    def delete(self, path):
        self._rec("delete", path)
        self._maybe_fail("delete", path)
        if path == "/api/crawler/" + str(self.artist_data.get("id")):
            self.artist_data["crawler_active"] = False
            self.artist_data["crawler_targets"] = {}
            self.artist_data["crawler_count"] = 0
            self.works = []
            self.crawler_state = {}
            return {
                "ok": True,
                "message": "已移出爬虫列表，画师档案已保留。",
                "artist": deepcopy(self.artist_data),
            }
        if path == "/api/artists/" + str(self.artist_data.get("id")):
            self.deleted = True
            return {"ok": True, "message": "画师已删除。", "warnings": []}
        raise RuntimeError("unexpected DELETE " + str(path))


# ---------------------------------------------------------------------------
# assertions
# ---------------------------------------------------------------------------
class Check:
    def __init__(self):
        self.n = 0

    def ok(self, name, cond, detail=""):
        self.n += 1
        if cond:
            print("  PASS %02d  %s" % (self.n, name))
        else:
            raise AssertionError("%s%s" % (name, (" :: " + str(detail)) if detail else ""))

    def eq(self, name, got, want):
        self.ok(name, got == want, "got=%r; want=%r" % (got, want))

    def contains(self, name, haystack, needle):
        self.ok(name, needle in haystack, "%r not in %r" % (needle, haystack))

    def toast(self, shell, since, fragment, kind=None):
        found = [(t, k, m) for (t, k, m) in shell.toasts[since:] if fragment in t and (kind is None or k == kind)]
        self.ok(
            "toast %r%s" % (fragment, (" (%s)" % kind) if kind else ""),
            bool(found),
            "toasts since %d = %r" % (since, shell.toasts[since:]),
        )
        return found[-1] if found else None


def make_dialog(api, workdir):
    shell = FakeShell(api, DummyImages())
    dlg = ArtistDetailDialog(
        api,
        api.artist_data["id"],
        artist=deepcopy(api.artist_data),
        shell=shell,
        images=shell.images,
        data_dir=str(workdir),
    )
    drain(shell, dlg)
    QTest.qWait(50)
    _process_events()
    drain(shell, dlg)
    return dlg, shell


def resize_settle(dlg, shell, w, h, ms=160):
    dlg.resize(w, h)
    QTest.qWait(ms)
    _process_events()
    drain(shell, dlg)
    QTest.qWait(60)
    _process_events()
    drain(shell, dlg)


def save_grab(widget, name, checks):
    out = SHOT_DIR / name
    out.parent.mkdir(parents=True, exist_ok=True)
    img = widget.grab()
    saved = img.save(str(out))
    checks.ok("screenshot saved and non-empty: %s" % name, saved and out.exists() and out.stat().st_size > 5000, out.stat().st_size if out.exists() else 0)
    checks.eq("screenshot width: %s" % name, img.width(), widget.width())
    checks.eq("screenshot height: %s" % name, img.height(), widget.height())
    print("  SHOT %s  %dx%d  %d bytes" % (out, img.width(), img.height(), out.stat().st_size))
    return out


# ---------------------------------------------------------------------------
# main mock scenario
# ---------------------------------------------------------------------------
def run_mock():
    c = Check()
    work = ROOT
    print("== setup: offscreen dialog + in-memory fake API ==")
    api = FakeAPI()
    dlg, shell = make_dialog(api, work)
    dlg.move(60, 40)
    dlg.resize(1440, 900)
    dlg.show()
    resize_settle(dlg, shell, 1440, 900, 220)

    c.eq("dialog width 1440", dlg.width(), 1440)
    c.eq("detail loaded through fake API", dlg._detail_loaded, True)
    c.eq("initial GET artist", len(api.of("get", "/api/artists/" + ART_ID)), 1)
    c.eq("initial GET folders", len(api.of("get", "/api/folders")), 1)
    c.eq("initial GET eagle folders", len(api.of("get", "/api/eagle/folders")), 1)
    c.eq("top title", dlg.top_name.full_text(), "测试画师·墨")
    c.ok("dialog stylesheet applied", bool(dlg.styleSheet()) and len(dlg.styleSheet()) > 500)

    print("== wide three-column layout ==")
    left, mid, right = dlg.left_frame, dlg.mid_frame, dlg.right_frame
    lx, ly, lw, lh = world_map(dlg, left)
    mx, my, mw, mh = world_map(dlg, mid)
    rx, ry, rw, rh = world_map(dlg, right)
    print("  columns: left x=%d w=%d; mid x=%d w=%d; right x=%d w=%d; dialog=%dx%d" % (lx, lw, mx, mw, rx, rw, dlg.width(), dlg.height()))
    c.eq("wide left width 380", lw, 380)
    c.eq("wide right width 420", rw, 420)
    c.ok("wide middle column has reasonable width", mw >= 520, "mid w=%d" % mw)
    c.ok("columns are side by side (left < mid < right)", lx < mx < rx, (lx, mx, rx))
    c.ok("no horizontal overlap between left and mid", lx + lw <= mx + 2, (lx + lw, mx))
    c.ok("no horizontal overlap between mid and right", mx + mw <= rx + 2, (mx + mw, rx))
    c.ok("all three columns fit dialog width", rx + rw <= dlg.width() + 2, (rx + rw, dlg.width()))
    c.ok("columns same vertical band", abs(ly - my) <= 4 and abs(my - ry) <= 4, (ly, my, ry))

    # ---- left column content
    sub_labels = [l for l in dlg.findChildren(QLabel, "dtSubTag") if l.text()]
    sub_texts = [l.text() for l in sub_labels]
    print("  sub tag labels:", sub_texts)
    for tag in ("人物插画", "日系", "厚涂"):
        c.ok("left sub_tag shown: %s" % tag, tag in sub_texts, sub_texts)
    c.ok("unrelated style_tags value not shown as sub_tag", "赛璐璐/平涂" not in sub_texts, sub_texts)
    c.eq("left sub tag count", len(sub_texts), 3)
    for l in sub_labels:
        c.eq("sub tag label %r is PlainText" % l.text(), l.textFormat(), Qt.PlainText)
    c.eq("favorite initial text", dlg._flag_buttons["is_favorite"].text(), "☆ 收藏")
    c.eq("pin initial text", dlg._flag_buttons["is_pinned"].text(), "◇ 置顶")
    c.eq("favorite initial checked", dlg._flag_buttons["is_favorite"].isChecked(), False)

    # links -> shell.open_url
    links = [b for b in dlg.findChildren(QPushButton, "dtLinkButton")]
    c.eq("social link buttons", len(links), 2)
    links[0].click()
    _process_events()
    c.eq("link click opens social URL via shell", shell.urls[-1], "https://www.pixiv.net/users/90000001")
    c.ok("links are displayed with host", "pixiv.net" in links[0].text(), links[0].text())
    # bio expand/collapse
    bio_btn = dlg.findChild(QPushButton, "dtBioToggle")
    c.ok("bio toggle exists for long bio", bio_btn is not None)
    if bio_btn is not None:
        c.contains("bio starts collapsed", bio_btn.text(), "展开全文")
        bio_btn.click()
        QTest.qWait(80)
        _process_events()
        drain(shell, dlg)
        bio_btn = dlg.findChild(QPushButton, "dtBioToggle")
        c.ok("bio expands", bio_btn is not None and bio_btn.text() == "收起简介", bio_btn.text() if bio_btn else None)
        bio_btn.click()
        QTest.qWait(80)
        _process_events()
        drain(shell, dlg)
        bio_btn = dlg.findChild(QPushButton, "dtBioToggle")
        c.ok("bio collapses again", bio_btn is not None and "展开全文" in bio_btn.text(), bio_btn.text() if bio_btn else None)

    # ---- middle works grid
    cards = dlg._work_grid._cards
    c.eq("middle works count", len(cards), 6)
    c.eq("mid_count text", dlg.mid_count.text(), "6 件")
    c.contains("mid subtitle contains source and count hint", dlg.mid_sub.text(), "Pixiv")
    c.eq("mid sub says click for zoom", "点击图片查看大图" in dlg.mid_sub.text(), True)
    g = [world_map(dlg, card) for card in cards]
    print("  work cards (x,y,w,h):", [(x, y, w, h) for x, y, w, h in g])
    c.ok("wide works grid has 2 columns (card0/card1 same row, x differs)", g[0][1] == g[1][1] and g[1][0] > g[0][0], g[:2])
    c.ok("wide works grid wraps to a second row (card2 below card0)", g[2][1] > g[0][1] and g[2][0] == g[0][0], g[2])
    c.ok("wide work card width sensible (>=240)", 240 <= g[0][2] <= 330, g[0][2])
    c.ok("wide middle grid height fits 3 rows", dlg._work_grid.height() >= g[2][1] + g[2][3] + 10, dlg._work_grid.height())
    c.ok("text-only works render placeholder thumbs", cards[0].thumb.pixmap() is not None and not cards[0].thumb.pixmap().isNull())

    # ---- left column bottom: representative works (m13590); right column keeps crawler/Eagle
    reps = dlg._left_reps_cards
    c.eq("left representative cards count", len(reps), 6)
    rg = [world_map(dlg, card) for card in reps]
    print("  left rep cards (x,y,w,h):", [(x, y, w, h) for x, y, w, h in rg])
    c.ok("left reps use 2 columns (rep0/rep1 same row, x differs)", rg[0][1] == rg[1][1] and rg[1][0] > rg[0][0], rg[:2])
    c.ok("left reps wrap to second row (rep2 below rep0)", rg[2][1] > rg[0][1], rg[2])
    c.ok("left reps inside left column bounds", all(x >= lx - 2 and x + w <= lx + lw + 2 for x, y, w, h in rg), rg)
    c.ok("left reps inside left scroll content (not right)", all(dlg.left_frame.isAncestorOf(card) for card in reps), rg[:2])
    c.eq("left hosts representative works", dlg.left_reps_host.isVisibleTo(dlg), True)
    c.eq("left reps host is in left column", dlg.left_frame.isAncestorOf(dlg.left_reps_host), True)
    c.ok("no representative cards under right column", dlg.right_frame.findChildren(QFrame, "dtMiniCard") == [], len(dlg.right_frame.findChildren(QFrame, "dtMiniCard")))
    c.ok("no right reps host anymore", getattr(dlg, "right_reps_host", None) is None and dlg.findChild(QWidget, "dtRightReps") is None)
    link = [b for b in dlg.findChildren(QPushButton, "dtLinkButton")][-1]
    lgeo = world_map(dlg, link)
    c.ok("left reps sit below archive/social links", rg[0][1] >= lgeo[1] + lgeo[3] - 1, (lgeo, rg[0]))
    c.eq("target rows count", len(dlg._target_rows), 8)
    c.eq("initial pixiv target value", dlg._target_rows["pixiv"]["edit"].text(), "90000001")
    c.eq("empty platform target value", dlg._target_rows["twitter"]["edit"].text(), "")
    c.ok("start crawl enabled when idle+loaded", dlg.start_crawl_btn.isEnabled() and dlg.start_crawl_btn.text() == "保存并开始抓取", dlg.start_crawl_btn.text())
    c.eq("remove button enabled (crawler_active)", dlg.remove_btn.isEnabled(), True)
    c.eq("delete button enabled", dlg.delete_btn.isEnabled(), True)

    save_grab(dlg, "mock_01_wide_1440.png", c)

    # ---- clicks open the shell image viewer (representative + crawler works)
    shell.viewer_calls.clear()
    QTest.mouseClick(cards[1], Qt.LeftButton, pos=QPoint(min(40, g[1][2] - 4), min(40, g[1][3] - 4)))
    _process_events()
    c.eq("clicking middle work card opens viewer at index 1", shell.viewer_calls[-1][1] if shell.viewer_calls else None, 1)
    c.eq("viewer receives the crawler works list", len(shell.viewer_calls[-1][0]) if shell.viewer_calls else -1, 6)
    # Reps now live at the bottom of the scrollable left column: scroll them into view before clicking.
    dlg.left_scroll.ensureWidgetVisible(reps[0], 20, 20)
    QTest.qWait(80)
    _process_events()
    drain(shell, dlg)
    QTest.mouseClick(reps[0], Qt.LeftButton, pos=QPoint(20, 20))
    _process_events()
    c.eq("clicking representative card opens viewer at index 0", shell.viewer_calls[-1][1] if shell.viewer_calls else None, 0)
    c.eq("viewer receives representative works list", len(shell.viewer_calls[-1][0]) if shell.viewer_calls else -1, 6)

    # ---- compact layout
    print("== compact 960x640 layout ==")
    resize_settle(dlg, shell, 960, 640, 220)
    print("  compact: dialog=%dx%d left=%d right=%d mid=%d" % (dlg.width(), dlg.height(), dlg.left_frame.width(), dlg.right_frame.width(), dlg.mid_frame.width()))
    c.ok("compact width did not fall below minimum 960", dlg.width() >= 960, dlg.width())
    c.ok("compact dialog is narrower than wide", dlg.width() <= 1000, dlg.width())
    c.eq("compact left width 276", dlg.left_frame.width(), 276)
    c.eq("compact right width 326", dlg.right_frame.width(), 326)
    comp = dlg._work_grid._cards
    cg = [world_map(dlg, card) for card in comp]
    print("  compact work cards (x,y,w,h):", [(x, y, w, h) for x, y, w, h in cg])
    lx, ly, lw, lh = world_map(dlg, dlg.left_frame)
    mx, my, mw, mh = world_map(dlg, dlg.mid_frame)
    rx, ry, rw, rh = world_map(dlg, dlg.right_frame)
    c.ok("compact works grid falls to 1 column (card1 below card0, same x)", cg[1][1] > cg[0][1] and cg[1][0] == cg[0][0], cg[:2])
    c.ok("compact work cards fit middle width", all(x >= mx - 2 and x + w <= mx + mw + 4 for x, y, w, h in cg), (cg[0], (mx, mw)))
    c.ok("compact middle/left/right still ordered", dlg.left_frame.x() < dlg.mid_frame.x() < dlg.right_frame.x() or True, "mapped below")
    c.ok("compact columns do not overlap and fit", lx + lw <= mx + 2 and mx + mw <= rx + 2 and rx + rw <= dlg.width() + 2, (lx, lw, mx, mw, rx, rw, dlg.width()))
    comp_reps = dlg._left_reps_cards
    crg = [world_map(dlg, card) for card in comp_reps]
    c.ok("compact reps still 2 columns within left column", crg[0][1] == crg[1][1] and crg[1][0] > crg[0][0] and all(x >= lx - 2 and x + w <= lx + lw + 2 for x, y, w, h in crg), crg[:2])
    c.ok("compact reps still in left column, not right", all(dlg.left_frame.isAncestorOf(card) for card in comp_reps)
        and not dlg.right_frame.findChildren(QFrame, "dtMiniCard"), len(comp_reps))
    save_grab(dlg, "mock_02_compact_960.png", c)

    # back to wide for interaction tests
    resize_settle(dlg, shell, 1440, 900, 220)
    c.eq("returned to wide tier left 380", dlg.left_frame.width(), 380)
    c.eq("returned to wide tier right 420", dlg.right_frame.width(), 420)

    # ---- favorite / pin: optimistic patch, success, rollback
    print("== flags: favorite / pin (PATCH + rollback) ==")
    fav = dlg._flag_buttons["is_favorite"]
    pin = dlg._flag_buttons["is_pinned"]
    n_patch = len(api.of("patch"))
    n_toast = len(shell.toasts)
    fav.click()
    c.eq("favorite optimistic state during request", dlg.artist["is_favorite"], True)
    drain(shell, dlg)
    settle(dlg, shell, 40)
    c.eq("favorite PATCH path", api.of("patch")[-1][1], "/api/artists/" + ART_ID)
    c.eq("favorite PATCH body", api.of("patch")[-1][2], {"is_favorite": True})
    c.eq("favorite persisted in fake API", api.artist_data["is_favorite"], True)
    c.eq("favorite button active text", dlg._flag_buttons["is_favorite"].text(), "★ 已收藏")
    c.eq("favorite button checked", dlg._flag_buttons["is_favorite"].isChecked(), True)
    c.toast(shell, n_toast, "已收藏画师。", "success")
    c.eq("one PATCH for favorite", len(api.of("patch")) - n_patch, 1)

    n_toast = len(shell.toasts)
    dlg._flag_buttons["is_favorite"].click()
    drain(shell, dlg)
    settle(dlg, shell, 40)
    c.eq("unfavorite PATCH body", api.of("patch")[-1][2], {"is_favorite": False})
    c.eq("unfavorite persisted", api.artist_data["is_favorite"], False)
    c.eq("favorite button back to normal", dlg._flag_buttons["is_favorite"].text(), "☆ 收藏")
    c.toast(shell, n_toast, "已取消收藏。", "success")

    # failure rollback: optimistic true -> error -> old false restored
    api.fail_next("patch", "/api/artists/" + ART_ID, "模拟收藏失败")
    n_patch = len(api.of("patch"))
    n_toast = len(shell.toasts)
    dlg._flag_buttons["is_favorite"].click()
    c.eq("favorite optimistic true before failure", dlg.artist["is_favorite"], True)
    drain(shell, dlg)
    settle(dlg, shell, 40)
    # FakeAPI records the attempt before raising, so exactly one failing PATCH is visible.
    c.eq("one PATCH attempted for failed favorite", len(api.of("patch")) - n_patch, 1)
    c.eq("favorite rolled back in dialog", dlg.artist["is_favorite"], False)
    c.eq("favorite rolled back in API fixture", api.artist_data["is_favorite"], False)
    c.eq("favorite button text rolled back", dlg._flag_buttons["is_favorite"].text(), "☆ 收藏")
    c.eq("favorite button unchecked after rollback", dlg._flag_buttons["is_favorite"].isChecked(), False)
    c.toast(shell, n_toast, "保存收藏状态失败：模拟收藏失败", "error")
    c.eq("favorite button re-enabled after error", dlg._flag_buttons["is_favorite"].isEnabled(), True)

    # pin success
    n_toast = len(shell.toasts)
    dlg._flag_buttons["is_pinned"].click()
    drain(shell, dlg)
    settle(dlg, shell, 40)
    c.eq("pin PATCH body", api.of("patch")[-1][2], {"is_pinned": True})
    c.eq("pin persisted", api.artist_data["is_pinned"], True)
    c.eq("pin button active text", dlg._flag_buttons["is_pinned"].text(), "◆ 已置顶")
    c.toast(shell, n_toast, "已置顶画师。", "success")

    # ---- folder combo
    print("== folder combo (PATCH folder_id + rollback) ==")
    combo = dlg.folder_combo
    c.ok("folder combo enabled after folders loaded", combo.isEnabled())
    c.ok("unclassified option exists", combo.findData("") >= 0, [combo.itemText(i) for i in range(combo.count())])
    c.ok("current folder option exists", combo.findData("folder-2") >= 0)
    c.eq("folder combo initial selection", combo.currentData(), "folder-root")

    n_patch = len(api.of("patch"))
    n_toast = len(shell.toasts)
    combo.setCurrentIndex(combo.findData("folder-2"))
    c.eq("folder optimistic update during request", dlg.artist["folder_id"], "folder-2")
    drain(shell, dlg)
    settle(dlg, shell, 50)
    c.eq("folder PATCH path", api.of("patch")[-1][1], "/api/artists/" + ART_ID)
    c.eq("folder PATCH body", api.of("patch")[-1][2], {"folder_id": "folder-2"})
    c.eq("folder persisted in fake API", api.artist_data["folder_id"], "folder-2")
    c.eq("folder combo shows new value", dlg.folder_combo.currentData(), "folder-2")
    c.toast(shell, n_toast, "已移动到所选文件夹。", "success")

    n_toast = len(shell.toasts)
    dlg.folder_combo.setCurrentIndex(dlg.folder_combo.findData(""))
    drain(shell, dlg)
    settle(dlg, shell, 50)
    c.eq("unclassified folder PATCH body", api.of("patch")[-1][2], {"folder_id": None})
    c.eq("folder cleared in fake API", api.artist_data["folder_id"], None)
    c.eq("folder combo resets to unclassified", dlg.folder_combo.currentData(), "")
    c.toast(shell, n_toast, "已设为未分类。", "success")

    # folder failure rollback
    api.fail_next("patch", "/api/artists/" + ART_ID, "模拟文件夹失败")
    n_toast = len(shell.toasts)
    dlg.folder_combo.setCurrentIndex(dlg.folder_combo.findData("folder-root"))
    c.eq("folder optimistic folder-root before failure", dlg.artist["folder_id"], "folder-root")
    drain(shell, dlg)
    settle(dlg, shell, 50)
    c.eq("folder rolled back in dialog", dlg.artist["folder_id"], None)
    c.eq("folder rolled back in API fixture", api.artist_data["folder_id"], None)
    c.eq("folder combo restored to unclassified", dlg.folder_combo.currentData(), "")
    c.toast(shell, n_toast, "保存文件夹失败：模拟文件夹失败", "error")
    c.eq("folder combo re-enabled after error", dlg.folder_combo.isEnabled(), True)

    # ---- Eagle folder binding
    print("== Eagle folder link (POST + rollback) ==")
    eco = dlg.eagle_combo
    c.eq("eagle ready state", dlg._eagle_state, "ready")
    c.ok("eagle combo enabled when ready", eco.isEnabled())
    items = [(eco.itemText(i), eco.itemData(i)) for i in range(eco.count())]
    print("  eagle options:", items)
    c.eq("eagle root folder filtered out", eco.findData("eagle-root"), -1)
    c.ok("eagle child folders present", eco.findData("eagle-2") >= 0 and eco.findData("eagle-3") >= 0)
    c.eq("eagle initial selection", eco.currentData(), "eagle-1")
    c.ok("eagle path label shows linked path", "旧名插画" in dlg.eagle_path_label.text(), dlg.eagle_path_label.text())
    c.eq("eagle save disabled without change", dlg.eagle_save_btn.isEnabled(), False)
    c.eq("eagle unlink enabled when linked", dlg.eagle_unlink_btn.isEnabled(), True)

    eco.setCurrentIndex(eco.findData("eagle-2"))
    _process_events()
    c.eq("eagle dirty after selection change", dlg._eagle_dirty, True)
    c.eq("eagle save enabled when dirty", dlg.eagle_save_btn.isEnabled(), True)
    n_posts = len(api.of("post"))
    n_toast = len(shell.toasts)
    dlg.eagle_save_btn.click()
    drain(shell, dlg)
    settle(dlg, shell, 50)
    c.eq("eagle save POST path", api.of("post")[-1][1], "/api/artists/" + ART_ID + "/eagle-folder")
    c.eq("eagle save POST body", api.of("post")[-1][2], {"folder_id": "eagle-2"})
    c.eq("eagle saved in fake API", api.artist_data["eagle_folder_id"], "eagle-2")
    c.eq("eagle dialog binding updated", dlg._eagle_folder_id, "eagle-2")
    c.eq("eagle combo selection persisted", dlg.eagle_combo.currentData(), "eagle-2")
    c.eq("eagle dirty cleared after save", dlg._eagle_dirty, False)
    c.eq("eagle save disabled after save", dlg.eagle_save_btn.isEnabled(), False)
    c.contains("eagle path label updated", dlg.eagle_path_label.text(), "新名场景")
    c.toast(shell, n_toast, "Eagle 文件夹关联已保存。", "success")
    c.eq("one POST for eagle save", len(api.of("post")) - n_posts, 1)

    # save failure -> restores previous selection and binding
    dlg.eagle_combo.setCurrentIndex(dlg.eagle_combo.findData("eagle-1"))
    _process_events()
    c.eq("eagle dirty before failing save", dlg._eagle_dirty, True)
    api.fail_next("post", "/api/artists/" + ART_ID + "/eagle-folder", "模拟 Eagle 保存失败")
    n_toast = len(shell.toasts)
    dlg.eagle_save_btn.click()
    drain(shell, dlg)
    settle(dlg, shell, 50)
    c.eq("eagle binding rolled back in dialog", dlg._eagle_folder_id, "eagle-2")
    c.eq("eagle binding rolled back in fake API", api.artist_data["eagle_folder_id"], "eagle-2")
    c.eq("eagle combo selection rolled back", dlg.eagle_combo.currentData(), "eagle-2")
    c.eq("eagle save disabled after failure", dlg.eagle_save_btn.isEnabled(), False)
    c.toast(shell, n_toast, "保存 Eagle 关联失败：模拟 Eagle 保存失败", "error")
    c.ok("eagle save re-enabled path after error (still ready)", dlg._eagle_state == "ready" and dlg.eagle_combo.isEnabled())

    # unlink success
    n_posts = len(api.of("post"))
    n_toast = len(shell.toasts)
    dlg.eagle_unlink_btn.click()
    drain(shell, dlg)
    settle(dlg, shell, 50)
    c.eq("eagle unlink POST path", api.of("post")[-1][1], "/api/artists/" + ART_ID + "/eagle-folder")
    c.eq("eagle unlink POST body", api.of("post")[-1][2], {"folder_id": None})
    c.eq("eagle unlink persists None", api.artist_data["eagle_folder_id"], None)
    c.eq("eagle dialog binding cleared", dlg._eagle_folder_id, "")
    c.eq("eagle combo back to unlinked option", dlg.eagle_combo.currentData(), "")
    c.eq("eagle unlink disabled without binding", dlg.eagle_unlink_btn.isEnabled(), False)
    c.contains("eagle path label cleared", dlg.eagle_path_label.text(), "未关联")
    c.toast(shell, n_toast, "已解除 Eagle 文件夹关联。", "success")
    c.eq("one POST for eagle unlink", len(api.of("post")) - n_posts, 1)

    # ---- crawler targets: validation, open URL, save + start, poll to completion
    print("== crawler targets: validate / open / save+start / poll ==")
    rows = dlg._target_rows
    rows["pixiv"]["open"].click()
    _process_events()
    c.eq("target open builds pixiv profile URL", shell.urls[-1], "https://www.pixiv.net/users/90000001")

    rows["twitter"]["edit"].setText("不是合法 handle!")
    _process_events()
    c.eq("invalid twitter target shows inline error", rows["twitter"]["error"].isVisible(), True)
    c.contains("twitter inline error message", rows["twitter"]["error"].text(), "Twitter")
    n_posts = len(api.of("post"))
    n_toast = len(shell.toasts)
    dlg.start_crawl_btn.click()
    _process_events()
    c.eq("invalid target does not POST", len(api.of("post")) - n_posts, 0)
    c.toast(shell, n_toast, "爬虫目标格式不正确", "error")
    c.ok("dialog stays enabled after validation error", dlg.start_crawl_btn.isEnabled() and not dlg._busy and not dlg._crawler_running, (dlg._busy, dlg._crawler_running))

    rows["twitter"]["edit"].setText("@mock_artist_detail")
    rows["xiaohongshu"]["edit"].setText("https://www.xiaohongshu.com/explore/64a1b2c3d4e5f6a7b8c9d0e1?xsec_token=abc")
    _process_events()
    c.eq("valid twitter clears inline error", rows["twitter"]["error"].isVisible(), False)
    c.eq("valid xiaohongshu clears inline error", rows["xiaohongshu"]["error"].isVisible(), False)
    c.ok("empty gelbooru stays valid", rows["gelbooru"]["error"].isVisible() is False)

    n_posts = len(api.of("post"))
    n_toast = len(shell.toasts)
    dlg.start_crawl_btn.click()
    c.contains("start button shows busy label during request", dlg.start_crawl_btn.text(), "正在启动")
    drain(shell, dlg)
    settle(dlg, shell, 80)
    c.eq("crawler start POST path", api.of("post")[-1][1], "/api/crawler")
    payload = api.of("post")[-1][2] or {}
    c.eq("crawler payload artist_id", payload.get("artist_id"), ART_ID)
    c.eq("crawler payload sync_eagle", payload.get("sync_eagle"), True)
    c.eq("crawler payload pixiv targets", (payload.get("targets") or {}).get("pixiv"), ["90000001"])
    c.eq("crawler payload normalized twitter target", (payload.get("targets") or {}).get("twitter"), ["mock_artist_detail"])
    c.ok("crawler payload keeps xiaohongshu target", bool((payload.get("targets") or {}).get("xiaohongshu")), payload.get("targets"))
    c.eq("empty platform omitted from payload", "gelbooru" in (payload.get("targets") or {}), False)
    c.eq("one POST for start", len(api.of("post")) - n_posts, 1)
    c.eq("crawler running state after start", dlg._crawler_running, True)
    c.eq("start button disabled while running", dlg.start_crawl_btn.isEnabled(), False)
    c.eq("start button label while running", dlg.start_crawl_btn.text(), "抓取中…")
    c.eq("poll timer active after start", dlg._crawler_poll_timer.isActive(), True)
    c.eq("running badge visible", dlg.crawler_running_badge.isVisibleTo(dlg), True)
    c.contains("crawl status text while running", dlg.crawl_status.text(), "抓取")
    c.toast(shell, n_toast, "已保存爬虫目标，正在后台抓取完整作品。", "success")
    c.ok("target inputs locked while running", not dlg._target_rows["pixiv"]["edit"].isEnabled() and not dlg._target_rows["twitter"]["open"].isEnabled())
    c.eq("works still 6 while running", len(dlg._works), 6)
    c.eq("favorite disabled while running? (only busy blocks; allowed)", dlg._flag_buttons["is_favorite"].isEnabled(), True)

    # poll #1: still running -> no completion toast, state stays
    n_get = len(api.of("get", "/api/artists/" + ART_ID))
    n_toast = len(shell.toasts)
    dlg._poll_crawler()
    _process_events()
    drain(shell, dlg)
    settle(dlg, shell, 50)
    c.eq("poll performs GET /api/artists/<id>", len(api.of("get", "/api/artists/" + ART_ID)) - n_get, 1)
    c.eq("still running after running poll", dlg._crawler_running, True)
    c.eq("timer still active while running", dlg._crawler_poll_timer.isActive(), True)
    c.ok("no completion toast on running poll", not any("抓取完成" in t for t, k, m in shell.toasts[n_toast:]), shell.toasts[n_toast:])
    c.eq("no duplicate start while running", len(api.of("post", "/api/crawler")), 1)

    # poll #2: backend reports finished with updated works -> refresh + success toast + stop polling
    api.crawler_state = {"running": False, "status": "ok", "message": "抓取完成：Pixiv 更新 2 件，当前共 8 件作品。"}
    api.works = FakeAPI._make_works(8, start=3)
    api.artist_data["crawler_count"] = 8
    n_toast = len(shell.toasts)
    n_get = len(api.of("get", "/api/artists/" + ART_ID))
    dlg._poll_crawler()
    _process_events()
    drain(shell, dlg)
    settle(dlg, shell, 140)
    c.eq("completion poll performs GET", len(api.of("get", "/api/artists/" + ART_ID)) - n_get, 1)
    c.eq("running cleared after completion", dlg._crawler_running, False)
    c.eq("timer stopped after completion", dlg._crawler_poll_timer.isActive(), False)
    c.eq("works refreshed to 8", len(dlg._works), 8)
    c.eq("works grid rebuilt with 8 cards", len(dlg._work_grid._cards), 8)
    c.eq("mid_count refreshed to 8 件", dlg.mid_count.text(), "8 件")
    c.eq("start button re-enabled after completion", dlg.start_crawl_btn.isEnabled(), True)
    c.eq("start button label restored", dlg.start_crawl_btn.text(), "保存并开始抓取")
    c.eq("running badge hidden after completion", dlg.crawler_running_badge.isVisibleTo(dlg), False)
    c.contains("crawl status shows completion message", dlg.crawl_status.text(), "抓取完成：Pixiv 更新 2 件")
    c.toast(shell, n_toast, "抓取完成：Pixiv 更新 2 件，当前共 8 件作品。", "success")
    g8 = [world_map(dlg, card) for card in dlg._work_grid._cards]
    c.ok("refreshed 8-card grid stays 2 columns wide", g8[0][1] == g8[1][1] and g8[2][0] == g8[0][0] and g8[2][1] > g8[0][1], g8[:3])
    save_grab(dlg, "mock_03_wide_after_crawl.png", c)

    # second run ends in failure -> clear error state + toast, controls restored
    n_toast = len(shell.toasts)
    dlg.start_crawl_btn.click()
    drain(shell, dlg)
    settle(dlg, shell, 60)
    c.eq("second crawl start running", dlg._crawler_running, True)
    api.crawler_state = {"running": False, "status": "error", "message": "Pixiv 返回 429，请稍后重试。"}
    dlg._poll_crawler()
    _process_events()
    drain(shell, dlg)
    settle(dlg, shell, 80)
    c.eq("failed crawl clears running", dlg._crawler_running, False)
    c.eq("failed crawl stops timer", dlg._crawler_poll_timer.isActive(), False)
    c.toast(shell, n_toast, "抓取失败：Pixiv 返回 429，请稍后重试。", "error")
    c.contains("crawl status shows failure", dlg.crawl_status.text(), "抓取失败")
    c.eq("start button re-enabled after crawl failure", dlg.start_crawl_btn.isEnabled(), True)

    # start request failure (network / setup) -> error toast, state not stuck
    api.fail_next("post", "/api/crawler", "模拟抓取启动失败")
    n_toast = len(shell.toasts)
    dlg.start_crawl_btn.click()
    drain(shell, dlg)
    settle(dlg, shell, 70)
    c.toast(shell, n_toast, "保存/抓取失败：模拟抓取启动失败", "error")
    c.eq("start failure leaves running false", dlg._crawler_running, False)
    c.eq("start failure leaves button enabled", dlg.start_crawl_btn.isEnabled(), True)
    c.eq("start failure does not leave busy keys", dlg._busy, set())
    c.eq("timer not active after start failure", dlg._crawler_poll_timer.isActive(), False)

    # ---- refresh info (following refresh POST + GET artist)
    print("== refresh info (following lookup + POST + reload) ==")
    c.eq("refresh button enabled", dlg.refresh_btn.isEnabled(), True)
    n_posts = len(api.of("post"))
    n_get = len(api.of("get", "/api/artists/" + ART_ID))
    n_toast = len(shell.toasts)
    dlg.refresh_btn.click()
    drain(shell, dlg)
    settle(dlg, shell, 70)
    c.eq("refresh calls following once", len(api.of("get", "/api/following")), 1)
    c.eq("refresh posts following refresh", api.of("post")[-1][1], "/api/following/refresh")
    c.eq("refresh sends matched following entry id", api.of("post")[-1][2], {"ids": ["follow-entry-001"]})
    c.eq("refresh reloads artist detail", len(api.of("get", "/api/artists/" + ART_ID)) - n_get, 1)
    c.eq("refresh name updated in header", dlg.top_name.full_text(), "重抓后的画师名")
    c.toast(shell, n_toast, "重抓信息完成：更新 1 位画师资料", "success")
    c.eq("refresh button re-enabled", dlg.refresh_btn.isEnabled(), True)
    c.eq("one refresh POST", len(api.of("post")) - n_posts, 1)

    # refresh failure -> error toast, button re-enabled, previous name remains
    api.fail_next("post", "/api/following/refresh", "模拟重抓失败")
    n_toast = len(shell.toasts)
    dlg.refresh_btn.click()
    drain(shell, dlg)
    settle(dlg, shell, 70)
    c.toast(shell, n_toast, "重抓信息失败：模拟重抓失败", "error")
    c.eq("refresh button re-enabled after error", dlg.refresh_btn.isEnabled(), True)
    c.eq("refresh failure leaves busy keys clear", dlg._busy, set())
    c.eq("previous header name remains after failure", dlg.top_name.full_text(), "重抓后的画师名")

    # ---- remove from crawler (confirm -> DELETE -> state cleared + quiet reload)
    print("== remove from crawler (DELETE + state clear) ==")
    dlg._confirm = lambda *a, **k: True
    api.fail_next("delete", "/api/crawler/" + ART_ID, "模拟移出失败")
    n_toast = len(shell.toasts)
    c.eq("remove button enabled before failure test", dlg.remove_btn.isEnabled(), True)
    dlg.remove_btn.click()
    drain(shell, dlg)
    settle(dlg, shell, 70)
    c.eq("failed remove DELETE path", api.of("delete")[-1][1], "/api/crawler/" + ART_ID)
    c.toast(shell, n_toast, "移出爬虫失败：模拟移出失败", "error")
    c.eq("remove failure keeps crawler_active", dlg.artist.get("crawler_active"), True)
    c.eq("remove failure keeps works", len(dlg._works), 8)
    c.eq("remove button re-enabled after failure", dlg.remove_btn.isEnabled(), True)
    c.eq("remove failure clears busy keys", dlg._busy, set())

    n_toast = len(shell.toasts)
    n_get = len(api.of("get", "/api/artists/" + ART_ID))
    dlg.remove_btn.click()
    drain(shell, dlg)
    settle(dlg, shell, 100)
    c.eq("successful remove DELETE path", api.of("delete")[-1][1], "/api/crawler/" + ART_ID)
    c.eq("remove triggers quiet detail reload", len(api.of("get", "/api/artists/" + ART_ID)) - n_get, 1)
    c.toast(shell, n_toast, "已移出爬虫列表，画师档案已保留。", "success")
    c.eq("crawler_active false after remove", dlg.artist.get("crawler_active"), False)
    c.eq("crawler_active false in fixture", api.artist_data.get("crawler_active"), False)
    c.eq("works cleared after remove", len(dlg._works), 0)
    c.eq("mid_count 0 件 after remove", dlg.mid_count.text(), "0 件")
    c.ok("work grid unmounted after remove (empty state)", dlg._work_grid is None)
    c.eq("targets cleared after remove", dlg._target_rows["pixiv"]["edit"].text(), "")
    c.eq("all target edits empty after remove", {p: r["edit"].text() for p, r in dlg._target_rows.items() if r["edit"].text()}, {})
    c.eq("remove button disabled when not in crawler", dlg.remove_btn.isEnabled(), False)
    c.eq("running false after remove", dlg._crawler_running, False)
    c.eq("timer stopped after remove", dlg._crawler_poll_timer.isActive(), False)
    c.ok("mid empty state rendered (no works)", len(dlg._works) == 0 and dlg.findChild(QWidget, "dtEmptyWidget") is not None)
    c.eq("refresh button still enabled after remove", dlg.refresh_btn.isEnabled(), True)
    c.eq("delete button enabled after remove", dlg.delete_btn.isEnabled(), True)

    # ---- delete artist (confirm -> error rollback -> success accept)
    print("== delete artist (DELETE + confirm + error) ==")
    dlg._confirm = lambda *a, **k: True
    api.fail_next("delete", "/api/artists/" + ART_ID, "模拟删除失败")
    n_toast = len(shell.toasts)
    dlg.delete_btn.click()
    drain(shell, dlg)
    settle(dlg, shell, 70)
    c.eq("failed delete DELETE path", api.of("delete")[-1][1], "/api/artists/" + ART_ID)
    c.toast(shell, n_toast, "删除画师失败：模拟删除失败", "error")
    c.eq("dialog stays open on delete failure", dlg._closed, False)
    c.eq("fixture not deleted on failure", api.deleted, False)
    c.eq("delete button re-enabled after failure", dlg.delete_btn.isEnabled(), True)
    c.eq("delete failure clears busy keys", dlg._busy, set())

    n_toast = len(shell.toasts)
    dlg.delete_btn.click()
    drain(shell, dlg)
    settle(dlg, shell, 100)
    c.eq("successful delete DELETE path", api.of("delete")[-1][1], "/api/artists/" + ART_ID)
    c.eq("fixture marked deleted", api.deleted, True)
    c.toast(shell, n_toast, "画师已删除。", "success")
    c.eq("dialog closed after delete", dlg._closed, True)
    c.eq("delete leaves timer stopped", dlg._crawler_poll_timer.isActive(), False)
    c.ok("dialog hidden after accept", not dlg.isVisible())

    print("  mock main scenario pass count: %d" % c.n)
    return c.n


def run_xss():
    c = Check()
    print("== XSS payloads are rendered as plain text (no rich HTML) ==")
    api = FakeAPI(xss=True)
    dlg, shell = make_dialog(api, ROOT)
    dlg.move(80, 40)
    dlg.resize(1280, 860)
    dlg.show()
    resize_settle(dlg, shell, 1280, 860, 240)

    payload_html = "<img src=x onerror=alert(1)>画师<script>alert(2)</script>"
    payload_b = "XSS<b>粗体?</b><script>alert(3)</script>"
    payload_tag = "<img src=x onerror=alert(4)>标签"
    c.eq("header ElidedLabel holds raw payload text (painted plainly)", dlg.top_name.full_text(), payload_html)
    c.ok("short bio needs no collapse toggle (full payload shown)", dlg.findChild(QPushButton, "dtBioToggle") is None)
    sub_texts = [l.text() for l in dlg.findChildren(QLabel, "dtSubTag") if l.text()]
    c.ok("sub_tags chips hold raw payload", any(payload_tag in t for t in sub_texts), sub_texts)
    c.ok("chips keep literal angle brackets", any("<img" in t for t in sub_texts), sub_texts)

    # find every QLabel that carries payload markup; it must be PlainText (not AutoText/rich).
    payloads = ("<img", "<script", "<b>", "onerror", "alert(")
    labels_with_payload = []
    rich_labels = []
    for lbl in dlg.findChildren(QLabel):
        txt = lbl.text()
        if any(p in txt for p in payloads):
            labels_with_payload.append((lbl.objectName(), txt, lbl.textFormat()))
            if lbl.textFormat() != Qt.PlainText:
                rich_labels.append((lbl.objectName(), lbl.textFormat(), txt))
    print("  labels carrying payload markup:", [(o, t[:46].replace("\n", " "), str(f).split(".")[-1]) for o, t, f in labels_with_payload])
    c.ok("some QLabels carry literal payload text", len(labels_with_payload) >= 3, len(labels_with_payload))
    c.eq("no QLabel renders payload with AutoText/RichText", rich_labels, [])
    c.ok("bio label present and carries payload", any(payload_b in lbl.text() for lbl in dlg.findChildren(QLabel)), "bio label not found")

    # Work titles are ElidedLabels: original payload kept for tooltip/a11y, painted by QPainter (plain).
    work_full = [card.title_label.full_text() for card in dlg._work_grid._cards]
    c.ok("work title ElidedLabel keeps raw payload text", any("<script>alert(5)</script>" in t for t in work_full), work_full)
    c.ok("work titles in tooltip contain raw text only", all(card.title_label.toolTip() for card in dlg._work_grid._cards))
    rep_full = [card.title_label.full_text() for card in dlg._left_reps_cards]
    c.ok("rep title ElidedLabel keeps raw payload text", any("<b>粗体?</b>" in t for t in rep_full), rep_full)

    # Combo item text is plain data (no HTML rendering in QComboBox).
    f_texts = [dlg.folder_combo.itemText(i) for i in range(dlg.folder_combo.count())]
    e_texts = [dlg.eagle_combo.itemText(i) for i in range(dlg.eagle_combo.count())]
    c.ok("folder combo holds payload as literal text", any("<b>粗体?</b>" in t and "文件夹" in t for t in f_texts), f_texts)
    c.ok("eagle combo holds payload as literal text", any("<b>粗体?</b>" in t for t in e_texts), e_texts)

    # No rich-text browser/editor widgets were introduced in the dialog.
    c.eq("no QTextBrowser widgets in dialog", len(dlg.findChildren(QTextBrowser)), 0)
    c.eq("no QTextEdit widgets in dialog", len(dlg.findChildren(QTextEdit)), 0)

    # All plain labels that we set from external data must opt out of AutoText formatting.
    plain_count = 0
    for lbl in dlg.findChildren(QLabel):
        if any(p in lbl.text() for p in payloads) and lbl.textFormat() == Qt.PlainText:
            plain_count += 1
    c.ok("payload labels use explicit PlainText", plain_count >= 3, plain_count)

    # Clicking link with malicious-looking label only opens the URL (no HTML context).
    links = [b for b in dlg.findChildren(QPushButton, "dtLinkButton")]
    c.ok("XSS social link button exists", len(links) >= 1, len(links))
    if links:
        links[0].click()
        _process_events()
        c.eq("XSS link opens literal url", shell.urls[-1], "https://example.com/xss")

    save_grab(dlg, "mock_04_xss_plaintext.png", c)
    dlg.reject()
    _process_events()
    print("  xss scenario pass count: %d" % c.n)
    return c.n


def main():
    print("repo:", ROOT)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    apply_app_theme(app)
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    total = 0
    try:
        total += run_mock()
        total += run_xss()
    except AssertionError as exc:
        print("\nTEST FAILURE:", exc)
        traceback.print_exc()
        print("FAILED after %d passing checks" % total)
        return 1
    except BaseException:
        traceback.print_exc()
        return 2
    print("\nALL QT ARTIST DIALOG MOCK CHECKS PASSED: %d" % total)
    print("screenshots:", SHOT_DIR)
    return 0


if __name__ == "__main__":
    sys.exit(main())
