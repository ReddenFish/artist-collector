# -*- coding: utf-8 -*-
"""Round30 FollowingPage「待采集（未入档）」快捷视图 / 批量更新 FakeApi 测试（offscreen）。

不访问网络、不读写真实 data/Eagle、不启动或关闭任何服务：
- FakeApi 继承 ApiClient，仅覆盖 request()，在内存里模拟 /api/following、import、refresh、remove；
- FakeShell 提供 run_async / toast / refresh_meta / _pages["artists"].refresh / show_artist；
- 直接实例化 FollowingPage，不创建 MainWindow、不读取真实头像文件。

运行：
    python -X utf8 tools/test_qt_following_new_round.py

截图输出：app/screenshots/qt/round30/round30_*.png（只覆盖本测试自己的 round30_ 前缀文件）。
"""
import copy
import os
import sys
import time
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from PyQt5.QtCore import QObject, QRunnable, QThreadPool, pyqtSignal  # noqa: E402
from PyQt5.QtWidgets import QApplication, QFrame, QLabel, QPushButton  # noqa: E402

from qt_app.api import ApiClient, ApiError  # noqa: E402
from qt_app.pages.following_page import (  # noqa: E402
    FollowingPage,
    PENDING_BATCH_LABEL,
    QUICK_OPTIONS,
    STATUS_OPTIONS,
)
from qt_app.theme import apply_app_theme  # noqa: E402
from qt_app.widgets.following_row import XHS_NOTE  # noqa: E402

SHOT_DIR = os.path.join(ROOT, "app", "screenshots", "qt", "round30")
ROUND31_DIR = os.path.join(ROOT, "app", "screenshots", "qt", "round31")
os.makedirs(SHOT_DIR, exist_ok=True)
os.makedirs(ROUND31_DIR, exist_ok=True)

app = QApplication.instance() or QApplication(sys.argv)
apply_app_theme(app)

results = []
screenshot_paths = []


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
def check(label, cond, detail=""):
    ok = bool(cond)
    results.append({"label": label, "ok": ok, "detail": str(detail)})
    print(("[PASS] " if ok else "[FAIL] ") + label + ("" if ok or not detail else "  :: " + str(detail)[:500]))
    return ok


def pump(ms=100):
    end = time.time() + ms / 1000.0
    while time.time() < end:
        app.processEvents()
        time.sleep(0.015)


def wait(cond, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        app.processEvents()
        try:
            if cond():
                return True
        except Exception:
            pass
        time.sleep(0.025)
    return False


def settle(pg, timeout=10.0):
    pump(60)
    ok = wait(
        lambda: not getattr(pg, "_loading", False)
        and not getattr(pg, "_batch", None)
        and not getattr(pg, "_busy_ids", None),
        timeout,
    )
    pump(140)
    return ok


def summary_text(pg):
    lab = pg.filter_summary
    return lab.full_text() if hasattr(lab, "full_text") else lab.text()


def stat_values(pg):
    return [pg._stat_value_labels[k].text() for k in ("total", "new_count", "archived_count", "failed_count")]


def row_ids(pg):
    return list(pg._rows_by_id.keys())


def quick_text(pg, key):
    return pg._quick_buttons[key].text()


def quick_active(pg, key):
    return str(pg._quick_buttons[key].property("active")) == "true"


def quick_click(pg, key, ms=110):
    pg._quick_buttons[key].click()
    pump(ms)


def tab_click(pg, key, ms=110):
    pg._tab_buttons[key].click()
    pump(ms)


def shot(pg, name):
    pump(180)
    path = os.path.join(SHOT_DIR, name)
    ok = pg.grab().save(path)
    size = os.path.getsize(path) if os.path.exists(path) else 0
    if ok and size > 0:
        screenshot_paths.append((name, size))
    return ok and size > 0


def shot31(pg, name):
    """Round31：1440 宽的滚动/筛选保留与空态证据，输出到 round31/。"""
    pump(240)
    path = os.path.join(ROUND31_DIR, name)
    ok = pg.grab().save(path)
    size = os.path.getsize(path) if os.path.exists(path) else 0
    if ok and size > 0:
        screenshot_paths.append(("round31/" + name, size))
    return ok and size > 0


def last_toast(shell):
    return shell.toasts[-1] if shell.toasts else {}


def toast_texts(shell):
    return [t["text"] for t in shell.toasts]


# ---------------------------------------------------------------------------
# FakeShell：只用 FollowingPage 依赖的最小壳
# ---------------------------------------------------------------------------
class _AsyncBridge(QObject):
    ok = pyqtSignal(object)
    err = pyqtSignal(object)


class _AsyncTask(QRunnable):
    def __init__(self, fn, bridge):
        super().__init__()
        self.fn = fn
        self.bridge = bridge
        self.setAutoDelete(True)

    def run(self):
        try:
            result = self.fn()
        except Exception as exc:  # noqa: BLE001 - mirror shell worker failure path
            try:
                self.bridge.err.emit(exc)
            except RuntimeError:
                pass
        else:
            try:
                self.bridge.ok.emit(result)
            except RuntimeError:
                pass


class _ArtistsStub:
    def __init__(self):
        self.refresh_count = 0

    def refresh(self, force=False):
        self.refresh_count += 1
        return True


class FakeShell:
    def __init__(self, api):
        self.api = api
        self.images = None
        self.toasts = []
        self.meta_refresh_count = 0
        self.shown_artists = []
        self.unknown = []
        self._pages = {"artists": _ArtistsStub()}
        self._bridges = []
        self._tasks = []

    def run_async(self, fn, on_ok=None, on_err=None, owner=None):
        bridge = _AsyncBridge()
        self._bridges.append(bridge)

        def done(value):
            if bridge in self._bridges:
                self._bridges.remove(bridge)
            try:
                if on_ok is not None:
                    on_ok(value)
            except Exception:  # noqa: BLE001
                traceback.print_exc()

        def failed(exc):
            if bridge in self._bridges:
                self._bridges.remove(bridge)
            try:
                if on_err is not None:
                    on_err(exc)
            except Exception:  # noqa: BLE001
                traceback.print_exc()

        bridge.ok.connect(done)
        bridge.err.connect(failed)
        task = _AsyncTask(fn, bridge)
        self._tasks.append(task)
        QThreadPool.globalInstance().start(task)

    def toast(self, text, kind="info", msec=2800):
        self.toasts.append({"text": str(text), "kind": str(kind), "msec": int(msec)})

    def refresh_meta(self):
        self.meta_refresh_count += 1
        return True

    def show_artist(self, artist_id, artist=None):
        self.shown_artists.append(str(artist_id))

    def goto(self, key):
        self.unknown.append(("goto", key))


# ---------------------------------------------------------------------------
# FakeApi：内存数据，请求日志，可控延迟 / 单条失败 / HTTP 失败
# ---------------------------------------------------------------------------
PLATFORM_LABELS = {"pixiv": "Pixiv", "twitter": "Twitter/X", "xiaohongshu": "小红书"}
PLATFORM_LABELS.update({k: k for k in ("bilibili", "weibo", "artstation", "mihuashi")})
NOW = "2026-12-19 18:55:00"
PENDING_SUPPORTED = [f"pixiv_new_{i:02d}" for i in range(1, 9)] + ["twitter_new_01", "twitter_new_02"]
PENDING_IDS = PENDING_SUPPORTED + ["xiaohongshu_new_01"]
ARCHIVED_IDS = ["pixiv_arch_01", "twitter_arch_01", "pixiv_failed_01"]


def build_entries():
    entries = []

    def add(eid, platform, name, handle, in_archive=False, **extra):
        e = {
            "id": eid,
            "platform": platform,
            "platform_label": PLATFORM_LABELS.get(platform, platform),
            "user_id": eid.replace("_", ""),
            "handle": handle,
            "name": name,
            "profile_url": f"https://example.invalid/{platform}/{eid}",
            "avatar": "",
            "avatar_url": "",
            "bio": f"{name} 的简介，用于 Round30 关注页 fake 验证。",
            "collected_at": "2026-12-19 18:40:00",
            "updated_at": "2026-12-19 18:40:00",
            "source_page": "",
            "in_archive": bool(in_archive),
            "artist_id": eid if in_archive else "",
            "artist_name": name if in_archive else "",
            "preview_count": 6 if in_archive else 0,
            "has_preview": bool(in_archive),
            "preview_supported": platform != "xiaohongshu",
            "preview_note": XHS_NOTE if platform == "xiaohongshu" else "",
            "preview_error": "",
            "last_preview_update": "2026-12-19 18:41:00" if in_archive else "",
            "imported_at": "2026-12-19 18:42:00" if in_archive else "",
            "owners": "",
            "raw": {},
        }
        e.update(extra)
        entries.append(e)

    for i in range(1, 9):
        add(f"pixiv_new_{i:02d}", "pixiv", f"Pixiv待采集画师 {i:02d}", f"@pixiv_new_{i:02d}")
    add("twitter_new_01", "twitter", "Twitter待采集画师 T1", "@twitter_new_t1")
    add("twitter_new_02", "twitter", "Twitter待采集画师 T2", "@twitter_new_t2")
    add(
        "xiaohongshu_new_01", "xiaohongshu", "红书头像画师", "@xhs_new_avatar",
        bio="小红书插画师，仅采集头像作为封面（Round30 mock）。",
    )
    add(
        "pixiv_arch_01", "pixiv", "Pixiv已入档画师 A", "@pixiv_arch_01",
        in_archive=True, preview_count=6,
    )
    add(
        "twitter_arch_01", "twitter", "Twitter已入档画师 B", "@twitter_arch_01",
        in_archive=True, preview_count=6,
    )
    add(
        "pixiv_failed_01", "pixiv", "Pixiv抓取失败画师 C", "@pixiv_failed_01",
        in_archive=True, preview_count=0, preview_error="模拟上游超时",
    )
    return entries


class FakeApi(ApiClient):
    def __init__(self, entries):
        super().__init__("http://127.0.0.1:8788", timeout=3.0)
        self.entries = copy.deepcopy(entries)
        self.calls = []
        self.delays = {}          # path or (method, path) -> seconds
        self.http_fail = {}       # path or (method, path) -> message
        self.refresh_fail_ids = {}  # id -> error message
        self.refresh_calls = []   # ids, appended at request entry (before delay)
        self.refresh_requests = []  # ids, appended once the fake backend handles it
        self.import_calls = []
        self.remove_calls = []
        self.unknown = []

    def _platforms(self):
        out = []
        for key in ("pixiv", "twitter", "xianghongshu", "xiaohongshu"):
            if key == "xianghongshu":
                continue
            items = [e for e in self.entries if e["platform"] == key]
            if key != "xiaohongshu" and key not in {e["platform"] for e in self.entries}:
                continue
            out.append({
                "key": key,
                "label": PLATFORM_LABELS.get(key, key),
                "count": len(items),
                "new_count": sum(1 for e in items if not e["in_archive"]),
                "failed_count": sum(1 for e in items if e.get("preview_error")),
                "preview_supported": key != "xiaohongshu",
                "preview_note": XHS_NOTE if key == "xiaohongshu" else "",
            })
        return out

    def _following_payload(self):
        return {
            "ok": True,
            "updated_at": NOW,
            "total": len(self.entries),
            "new_count": sum(1 for e in self.entries if not e["in_archive"]),
            "archived_count": sum(1 for e in self.entries if e["in_archive"]),
            "failed_count": sum(1 for e in self.entries if e.get("preview_error")),
            "platforms": self._platforms(),
            "entries": copy.deepcopy(self.entries),
        }

    def _find(self, cid):
        return next((e for e in self.entries if e["id"] == cid), None)

    def _do_import(self, body):
        ids = [str(x) for x in ((body or {}).get("ids") or [])]
        self.import_calls.append(ids)
        res, imp, ex, errs = [], 0, 0, 0
        for cid in ids:
            e = self._find(cid)
            if e is None:
                errs += 1
                res.append({"id": cid, "status": "error", "message": "记录不存在（mock）"})
            elif e["in_archive"]:
                ex += 1
                res.append({
                    "id": cid, "status": "exists", "artist_id": e.get("artist_id") or "",
                    "message": "已在档案中",
                })
            else:
                e["in_archive"] = True
                e["artist_id"] = e.get("artist_id") or e["id"]
                e["artist_name"] = e["name"]
                e["imported_at"] = NOW
                imp += 1
                res.append({
                    "id": cid, "status": "imported", "artist_id": e["artist_id"],
                    "message": "已加入档案（仅头像与基本资料，mock）",
                })
        return {"ok": True, "imported": imp, "exists": ex, "errors": errs, "results": res}

    def _do_refresh(self, body):
        ids = [str(x) for x in ((body or {}).get("ids") or [])]
        self.refresh_requests.append(ids)
        res, upd, iu, skipped, errs = [], 0, 0, 0, 0
        for cid in ids:
            e = self._find(cid)
            if e is None:
                errs += 1
                res.append({"id": cid, "status": "error", "message": "记录不存在（mock）"})
            elif not e.get("preview_supported"):
                skipped += 1
                res.append({
                    "id": cid, "status": "skipped",
                    "message": e.get("preview_note") or "不支持自动预览",
                })
            elif cid in self.refresh_fail_ids:
                e["preview_error"] = str(self.refresh_fail_ids[cid])
                errs += 1
                res.append({"id": cid, "status": "error", "message": e["preview_error"]})
            else:
                was = bool(e["in_archive"])
                if not was:
                    e["in_archive"] = True
                    e["artist_id"] = e.get("artist_id") or e["id"]
                    e["artist_name"] = e["name"]
                    e["imported_at"] = NOW
                e["preview_error"] = ""
                e["preview_note"] = ""
                e["last_preview_update"] = NOW
                e["preview_count"] = 6
                e["has_preview"] = True
                if was:
                    upd += 1
                    status = "updated"
                else:
                    iu += 1
                    status = "imported_updated"
                res.append({
                    "id": cid, "status": status, "preview_count": 6,
                    "message": "已更新 6 张预览图（mock）",
                })
        return {
            "ok": True, "updated": upd, "imported_updated": iu, "skipped": skipped,
            "errors": errs, "results": res,
        }

    def _do_remove(self, body):
        ids = [str(x) for x in ((body or {}).get("ids") or [])]
        self.remove_calls.append(ids)
        res, n = [], 0
        for cid in ids:
            e = self._find(cid)
            if e is not None:
                self.entries.remove(e)
                n += 1
                res.append({"id": cid, "status": "removed"})
            else:
                res.append({"id": cid, "status": "not_found"})
        return {"ok": True, "removed": n, "results": res}

    def request(self, method, path, body=None, timeout=None, params=None):
        method = str(method or "GET").upper()
        path_only = str(path or "").split("?", 1)[0]
        self.calls.append({
            "method": method, "path": path_only, "body": copy.deepcopy(body),
            "t": time.monotonic(),
        })
        if method == "POST" and path_only == "/api/following/refresh":
            self.refresh_calls.append([str(x) for x in ((body or {}).get("ids") or [])])
        delay = self.delays.get((method, path_only)) or self.delays.get(path_only)
        if delay:
            time.sleep(float(delay))
        fail = self.http_fail.get((method, path_only)) or self.http_fail.get(path_only)
        if fail:
            raise ApiError(str(fail), 503, "mock_failure")
        if method == "GET":
            if path_only == "/api/following":
                return self._following_payload()
            self.unknown.append((method, path_only))
            return {"ok": True}
        if method == "POST":
            if path_only == "/api/following/import":
                return self._do_import(body)
            if path_only == "/api/following/refresh":
                return self._do_refresh(body)
            if path_only == "/api/following/remove":
                return self._do_remove(body)
            self.unknown.append((method, path_only))
            return {"ok": True}
        self.unknown.append((method, path_only))
        return {"ok": True}


# ---------------------------------------------------------------------------
# Harness：独立 FollowingPage + FakeApi + FakeShell
# ---------------------------------------------------------------------------
class Harness:
    def __init__(self, entries=None, size=(1360, 900)):
        self.api = FakeApi(entries if entries is not None else build_entries())
        self.shell = FakeShell(self.api)
        self.pg = FollowingPage(self.shell)
        self.pg.resize(*size)
        self.pg.move(0, 0)
        self.pg.show()
        pump(120)
        self.pg.refresh(force=True)
        self.settle_ok = settle(self.pg, 10.0)
        pump(100)

    def settle(self, timeout=10.0):
        return settle(self.pg, timeout)

    def close(self):
        try:
            settle(self.pg, 4.0)
            QThreadPool.globalInstance().waitForDone(4000)
            pump(80)
        except Exception:  # noqa: BLE001
            pass
        try:
            self.pg.close()
            self.pg.deleteLater()
            pump(80)
        except Exception:  # noqa: BLE001
            pass


def _find_button(parent, object_name):
    for b in parent.findChildren(QPushButton):
        if b.objectName() == object_name:
            return b
    return None


def _find_frame(parent, object_name):
    for f in parent.findChildren(QFrame):
        if f.objectName() == object_name:
            return f
    return None


def _find_label(parent, object_name):
    for lab in parent.findChildren(QLabel):
        if lab.objectName() == object_name:
            return lab
    return None


# ===========================================================================
# 场景 A：快捷分段 / 待采集视图 / 平台 + 搜索叠加 / 筛选空态 / 与旧筛选兼容
# ===========================================================================
def scenario_a_filters_and_empty():
    print("\n=== A. 快捷分段 / 待采集列表 / 平台+搜索叠加 / 空态 / 旧选择器兼容 ===")
    h = Harness()
    try:
        api, shell, pg = h.api, h.shell, h.pg
        check("A01 初始加载完成 14 条", h.settle_ok and pg._loaded and len(pg._entries) == 14,
              f"loaded={pg._loaded} entries={len(pg._entries)}")
        check("A02 初始统计卡 total/new/archived/failed = 14/11/3/1",
              stat_values(pg) == ["14", "11", "3", "1"], stat_values(pg))
        check("A03 快捷分段标签含计数",
              [quick_text(pg, k) for k, _, _ in QUICK_OPTIONS]
              == ["全部 14", "待采集 · 未入档 11", "已入档 3", "抓取失败 1"],
              [quick_text(pg, k) for k, _, _ in QUICK_OPTIONS])
        check("A04 初始快捷分段 active=全部，旧组合框仍为 all",
              quick_active(pg, "all") and not quick_active(pg, "new")
              and pg.status_combo.currentData() == "all")
        check("A05 全部视图：旧批量按钮 更新预览/加入档案 可见，待采集专用按钮隐藏",
              not pg.refresh_all_btn.isHidden() and not pg.import_all_btn.isHidden()
              and pg.refresh_all_btn.isEnabled() and pg.refresh_new_btn.isHidden())
        check("A06 全部视图不显示待采集横幅", pg.pending_banner.isHidden())
        check("A07 旧筛选摘要格式未变：筛选出 14 位 · 未入档 11 位",
              summary_text(pg) == "筛选出 14 位 · 未入档 11 位", summary_text(pg))
        check("A08 旧选择器 STATUS_OPTIONS 保持 all/new/archived/failed",
              [k for k, _ in STATUS_OPTIONS] == ["all", "new", "archived", "failed"])
        check("A09 截图 round30_01_all_overview.png", shot(pg, "round30_01_all_overview.png"))

        # --- 点击「待采集 · 未入档」 ---
        quick_click(pg, "new")
        check("A10 点击待采集：只列 in_archive=false 的 11 条",
              row_ids(pg) == PENDING_IDS and all(not pg._entry_map[i]["in_archive"] for i in row_ids(pg)),
              row_ids(pg))
        check("A11 待采集激活：快捷 new active、旧组合框同步 new",
              quick_active(pg, "new") and not quick_active(pg, "all")
              and pg.status_combo.currentData() == "new", pg.status_combo.currentData())
        check("A12 待采集视图突出显示「更新预览与信息」按钮并隐藏旧「更新预览」",
              not pg.refresh_new_btn.isHidden() and pg.refresh_all_btn.isHidden()
              and pg.refresh_new_btn.isEnabled() and pg.refresh_all_btn.isHidden()
              and pg.refresh_new_btn.text() == PENDING_BATCH_LABEL,
              f"new_text={pg.refresh_new_btn.text()} new_hidden={pg.refresh_new_btn.isHidden()} "
              f"all_hidden={pg.refresh_all_btn.isHidden()}")
        check("A13 待采集按钮 tooltip 说明当前 10 位可预览（另有小红书 1 位仅头像）、每批 4 位、自动入档",
              all(s in pg.refresh_new_btn.toolTip() for s in ("10 位", "每批 4 位", "自动加入档案", "小红书 1 位")),
              pg.refresh_new_btn.toolTip())
        check("A14 待采集横幅显示命中/总数与标题",
              not pg.pending_banner.isHidden() and pg.pending_title.text() == "待采集 · 未入档"
              and pg.pending_count.text() == "当前筛选命中 11 位 · 全部待采集 11 位",
              pg.pending_count.text())
        check("A15 待采集摘要：筛选出 11 位 · 未入档 11 位",
              summary_text(pg) == "筛选出 11 位 · 未入档 11 位", summary_text(pg))
        check("A16 单行按钮保持：未入档显示 加入档案 + 更新预览图；小红书 不支持预览",
              not pg._rows_by_id["pixiv_new_01"].join_btn.isHidden()
              and pg._rows_by_id["pixiv_new_01"].join_btn.text() == "加入档案"
              and pg._rows_by_id["pixiv_new_01"].refresh_btn.text() == "更新预览图"
              and pg._rows_by_id["pixiv_new_01"].refresh_btn.isEnabled()
              and pg._rows_by_id["xiaohongshu_new_01"].refresh_btn.text() == "不支持预览"
              and not pg._rows_by_id["xiaohongshu_new_01"].refresh_btn.isEnabled()
              and pg._rows_by_id["xiaohongshu_new_01"].join_btn.isEnabled())
        check("A17 待采集不出现已入档条目（已入档 3 条不在列表）",
              all(i not in pg._rows_by_id for i in ARCHIVED_IDS))
        check("A18 截图 round30_02_pending_view.png", shot(pg, "round30_02_pending_view.png"))

        # --- 平台叠加 ---
        tab_click(pg, "pixiv")
        check("A19 待采集 + Pixiv tab：只显示 8 条未入档 Pixiv",
              row_ids(pg) == [f"pixiv_new_{i:02d}" for i in range(1, 9)]
              and pg._platform == "pixiv" and quick_active(pg, "new"),
              row_ids(pg))
        check("A20 平台叠加后横幅仍统计全部待采集 11 位",
              pg.pending_count.text() == "当前筛选命中 8 位 · 全部待采集 11 位", pg.pending_count.text())
        check("A21 平台叠加后按钮 tooltip 为当前 8 位，摘要同步",
              "8 位" in pg.refresh_new_btn.toolTip() and pg.refresh_new_btn.isEnabled()
              and summary_text(pg) == "筛选出 8 位 · 未入档 8 位",
              f"{pg.refresh_new_btn.toolTip()} | {summary_text(pg)}")

        tab_click(pg, "xiaohongshu")
        check("A22 待采集 + 小红书 tab：只剩 1 条仅头像待采集，按钮禁用并提示",
              row_ids(pg) == ["xiaohongshu_new_01"] and not pg.refresh_new_btn.isEnabled()
              and "1 位小红书" in pg.refresh_new_btn.toolTip()
              and "1 位小红书/仅头像" in pg.pending_hint.text(),
              f"{pg.refresh_new_btn.toolTip()} | {pg.pending_hint.text()}")
        check("A23 平台叠加不改变快捷分段计数",
              quick_text(pg, "new") == "待采集 · 未入档 11" and quick_text(pg, "all") == "全部 14")
        check("A24 截图 round30_03_pending_xhs_filter.png", shot(pg, "round30_03_pending_xhs_filter.png"))

        # --- 搜索叠加 ---
        tab_click(pg, "all")
        pg.search_edit.setText("pixiv_new")
        pump(110)
        check("A25 待采集 + 搜索 pixiv_new：只显示 8 条未入档 Pixiv",
              row_ids(pg) == [f"pixiv_new_{i:02d}" for i in range(1, 9)]
              and quick_active(pg, "new") and pg.refresh_new_btn.isEnabled(),
              row_ids(pg))
        check("A26 待采集 + 搜索后计数/摘要同步",
              pg.pending_count.text() == "当前筛选命中 8 位 · 全部待采集 11 位"
              and summary_text(pg) == "筛选出 8 位 · 未入档 8 位",
              f"{pg.pending_count.text()} | {summary_text(pg)}")
        check("A27 截图 round30_04_pending_search.png", shot(pg, "round30_04_pending_search.png"))

        # --- 待采集筛选空态（全部待采集仍有 11 位） ---
        tab_click(pg, "twitter")
        pg.search_edit.setText("pixiv")
        pump(120)
        empty_frame = _find_frame(pg, "followingPendingEmpty")
        title_lab = _find_label(pg, "followingEmptyTitle")
        clear_btn = _find_button(pg, "followingPendingClearFilters")
        check("A28 待采集 + Twitter + 搜索 pixiv：0 行且显示待采集筛选空态",
              row_ids(pg) == [] and empty_frame is not None and not empty_frame.isHidden()
              and title_lab is not None and title_lab.text() == "当前筛选下没有待采集画师",
              f"rows={row_ids(pg)} title={title_lab.text() if title_lab else None}")
        check("A29 空态显示 0/11 计数与清除筛选按钮，批量按钮禁用",
              pg.pending_count.text() == "当前筛选命中 0 位 · 全部待采集 11 位"
              and clear_btn is not None and not clear_btn.isHidden()
              and not pg.refresh_new_btn.isEnabled()
              and pg.pending_banner.isHidden() is False,
              f"{pg.pending_count.text()} clear={clear_btn is not None} enabled={pg.refresh_new_btn.isEnabled()}")
        check("A30 快捷分段仍在且 new 保持 active，计数不变",
              quick_active(pg, "new") and quick_text(pg, "new") == "待采集 · 未入档 11")
        check("A31 截图 round30_05_pending_filtered_empty.png", shot(pg, "round30_05_pending_filtered_empty.png"))

        clear_btn.click()
        pump(130)
        check("A32 清除筛选只清平台/搜索，仍留在待采集并恢复 11 行",
              pg._status == "new" and pg._platform == "all" and pg.search_edit.text() == ""
              and row_ids(pg) == PENDING_IDS and quick_active(pg, "new")
              and pg.refresh_new_btn.isEnabled() and summary_text(pg) == "筛选出 11 位 · 未入档 11 位",
              f"status={pg._status} platform={pg._platform} query={pg.search_edit.text()!r} rows={len(row_ids(pg))}")

        # --- 与全部 / 已入档 / 抓取失败 / 旧状态筛选兼容 ---
        quick_click(pg, "all")
        check("A33 待采集返回全部：14 行、旧批量按钮恢复、专用按钮隐藏、旧筛选摘要不变",
              row_ids(pg) == PENDING_IDS + ARCHIVED_IDS and quick_active(pg, "all")
              and pg.status_combo.currentData() == "all"
              and not pg.refresh_all_btn.isHidden() and pg.refresh_all_btn.isEnabled()
              and pg.refresh_new_btn.isHidden() and pg.pending_banner.isHidden()
              and summary_text(pg) == "筛选出 14 位 · 未入档 11 位",
              f"rows={len(row_ids(pg))} summary={summary_text(pg)}")
        check("A34 截图 round30_06_all_after_quick.png", shot(pg, "round30_06_all_after_quick.png"))

        quick_click(pg, "archived")
        check("A35 快捷「已入档」：只显示 in_archive=true 的 3 条，旧组合框/摘要同步",
              row_ids(pg) == ARCHIVED_IDS and all(pg._entry_map[i]["in_archive"] for i in row_ids(pg))
              and quick_active(pg, "archived") and pg.status_combo.currentData() == "archived"
              and summary_text(pg) == "筛选出 3 位 · 未入档 0 位"
              and pg.refresh_new_btn.isHidden() and not pg.refresh_all_btn.isHidden(),
              f"{row_ids(pg)} | {summary_text(pg)}")
        check("A36 已入档行：加入档案隐藏、打开档案可见",
              pg._rows_by_id["pixiv_arch_01"].join_btn.isHidden()
              and not pg._rows_by_id["pixiv_arch_01"].open_btn.isHidden()
              and pg._rows_by_id["pixiv_arch_01"].open_btn.text() == "打开档案")
        check("A37 截图 round30_07_archived_view.png", shot(pg, "round30_07_archived_view.png"))

        quick_click(pg, "failed")
        check("A38 快捷「抓取失败」：只显示 1 条失败条目，摘要/组合框同步",
              row_ids(pg) == ["pixiv_failed_01"] and quick_active(pg, "failed")
              and pg.status_combo.currentData() == "failed"
              and pg._rows_by_id["pixiv_failed_01"].refresh_btn.text() == "重试抓取"
              and summary_text(pg) == "筛选出 1 位 · 未入档 0 位"
              and pg.refresh_new_btn.isHidden(),
              f"{row_ids(pg)} | {summary_text(pg)}")
        check("A39 截图 round30_08_failed_view.png", shot(pg, "round30_08_failed_view.png"))

        # 旧状态筛选组合框反向驱动快捷分段
        pg.status_combo.setCurrentIndex(pg.status_combo.findData("all"))
        pump(120)
        check("A40 旧组合框切到 all：全部 14 行并同步快捷 all active",
              row_ids(pg) == PENDING_IDS + ARCHIVED_IDS and quick_active(pg, "all")
              and pg.refresh_new_btn.isHidden() and not pg.refresh_all_btn.isHidden())
        pg.status_combo.setCurrentIndex(pg.status_combo.findData("new"))
        pump(120)
        check("A41 旧组合框切到 new：进入待采集视图，11 行 + 专用按钮 + 横幅",
              row_ids(pg) == PENDING_IDS and quick_active(pg, "new")
              and not pg.refresh_new_btn.isHidden() and pg.refresh_all_btn.isHidden()
              and not pg.pending_banner.isHidden())

        # 快捷切换时保留平台 + 搜索叠加
        tab_click(pg, "twitter")
        pg.search_edit.setText("Twitter")
        pump(120)
        check("A42 待采集 + Twitter + 搜索 Twitter：2 行，计数/摘要叠加",
              row_ids(pg) == ["twitter_new_01", "twitter_new_02"] and pg._platform == "twitter"
              and pg.search_edit.text() == "Twitter"
              and pg.pending_count.text() == "当前筛选命中 2 位 · 全部待采集 11 位"
              and summary_text(pg) == "筛选出 2 位 · 未入档 2 位",
              f"{row_ids(pg)} | {pg.pending_count.text()}")
        quick_click(pg, "archived")
        check("A43 切到已入档时平台/搜索条件保持：仅 Twitter 已入档 1 条",
              row_ids(pg) == ["twitter_arch_01"] and pg._platform == "twitter"
              and pg.search_edit.text() == "Twitter" and pg._tab_buttons["twitter"].property("active")
              and quick_active(pg, "archived") and pg.refresh_new_btn.isHidden(),
              f"{row_ids(pg)} platform={pg._platform} query={pg.search_edit.text()!r}")
        check("A44 截图 round30_09_archived_with_search.png", shot(pg, "round30_09_archived_with_search.png"))
        quick_click(pg, "failed")
        regular_empty_title = _find_label(pg, "followingEmptyTitle")
        check("A45 非待采集视图空态仍用旧样式与旧清除按钮",
              row_ids(pg) == [] and regular_empty_title is not None
              and regular_empty_title.text() == "没有符合当前筛选的画师"
              and _find_button(pg, "followingClearFilters") is not None
              and _find_button(pg, "followingPendingClearFilters") is None
              and pg.refresh_new_btn.isHidden(),
              regular_empty_title.text() if regular_empty_title else None)
        quick_click(pg, "new")
        check("A46 再切回待采集：平台/搜索条件保持，显示 2 行",
              row_ids(pg) == ["twitter_new_01", "twitter_new_02"] and pg._platform == "twitter"
              and pg.search_edit.text() == "Twitter" and quick_active(pg, "new")
              and pg.refresh_new_btn.isEnabled())
        check("A47 全流程无未知 API 请求", api.unknown == [], api.unknown)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        check("A99 场景 A 无异常", False, traceback.format_exc())
    finally:
        h.close()


# ===========================================================================
# 场景 B：批量更新与信息（分批 4 位 / 取消 / 继续完成 / 仅剩小红书 / 空态）
# ===========================================================================
def scenario_b_batch_cancel_and_complete():
    print("\n=== B. 待采集批量更新：分批 4 位 / 取消 / 自动移出 / 仅剩小红书 / 空态 ===")
    h = Harness()
    try:
        api, shell, pg = h.api, h.shell, h.pg
        check("B01 初始加载 14 条", h.settle_ok and len(pg._entries) == 14, len(pg._entries))
        quick_click(pg, "new")
        api.delays["/api/following/refresh"] = 0.38
        shell.toasts.clear()

        pg.refresh_new_btn.click()
        got_first = wait(lambda: len(api.refresh_calls) >= 1 and pg._batch is not None, 5.0)
        pump(30)
        first_call = api.refresh_calls[0] if api.refresh_calls else []
        check("B02 点击「更新预览与信息」立即发起第 1 批请求",
              got_first and pg._batch is not None and pg._batch.get("kind") == "refresh",
              f"got_first={got_first} batch={bool(pg._batch)} calls={api.refresh_calls}")
        check("B03 第 1 批 ids 仅为待采集且可预览的前 4 位（pixiv_new_01..04）",
              first_call == ["pixiv_new_01", "pixiv_new_02", "pixiv_new_03", "pixiv_new_04"],
              first_call)
        check("B04 进行中进度：更新预览与信息 0/10（进度条 + 按钮同步）",
              pg.progress_label.text() == "更新预览与信息 0/10"
              and pg.refresh_new_btn.text() == "更新预览与信息 0/10"
              and not pg.progress_frame.isHidden()
              and pg.refresh_new_btn.isHidden() is False,
              f"label={pg.progress_label.text()!r} btn={pg.refresh_new_btn.text()!r}")
        check("B05 进行中取消按钮可用；行按钮显示 更新中… 并禁用，加入档案亦禁用",
              not pg.cancel_btn.isHidden() and pg.cancel_btn.isEnabled()
              and not pg._rows_by_id["pixiv_new_01"].join_btn.isEnabled()
              and not pg._rows_by_id["pixiv_new_01"].refresh_btn.isEnabled()
              and pg._rows_by_id["pixiv_new_01"].refresh_btn.text() == "更新中…")
        check("B06 截图 round30_10_batch_inflight.png", shot(pg, "round30_10_batch_inflight.png"))

        pg.cancel_btn.click()
        pump(45)
        check("B07 点击取消：按钮禁用、提示正在取消、info toast 说明当前批次后停止",
              not pg.cancel_btn.isEnabled() and "正在取消…" in pg.progress_label.text()
              and any("当前批次" in t and "已完成的结果会保留" in t for t in toast_texts(shell)),
              f"label={pg.progress_label.text()!r} toasts={toast_texts(shell)[-2:]}")
        ok_cancel = h.settle()
        check("B08 取消后批次结束且只发出 1 批请求（当前批次结果保留）",
              ok_cancel and pg._batch is None and api.refresh_calls == [first_call]
              and api.refresh_requests == [first_call],
              f"batch={pg._batch} calls={api.refresh_calls}")
        check("B09 取消摘要：已取消：更新预览与信息 4/10，详情含新建档 4",
              (pg._last_summary or {}).get("label") == "已取消：更新预览与信息 4/10"
              and "已处理 4/10" in str((pg._last_summary or {}).get("detail"))
              and "新建档 4" in str((pg._last_summary or {}).get("detail"))
              and pg.progress_label.text() == "已取消：更新预览与信息 4/10",
              f"{pg._last_summary} | label={pg.progress_label.text()!r}")
        lt = last_toast(shell)
        check("B10 取消 toast：info 且含 已取消更新预览与信息 / 结果已保留",
              lt.get("kind") == "info" and "已取消更新预览与信息" in lt.get("text", "")
              and "结果已保留" in lt.get("text", ""), lt)
        pending_after_cancel = ["pixiv_new_05", "pixiv_new_06", "pixiv_new_07", "pixiv_new_08",
                                "twitter_new_01", "twitter_new_02", "xiaohongshu_new_01"]
        check("B11 已入档的 4 位自动移出待采集，剩 7 行且均为未入档",
              row_ids(pg) == pending_after_cancel
              and all(not pg._entry_map[i]["in_archive"] for i in row_ids(pg)),
              row_ids(pg))
        check("B12 取消后统计/快捷计数/横幅即时刷新：14/7/7/1",
              stat_values(pg) == ["14", "7", "7", "1"]
              and quick_text(pg, "new") == "待采集 · 未入档 7"
              and quick_text(pg, "archived") == "已入档 7"
              and pg.pending_count.text() == "当前筛选命中 7 位 · 全部待采集 7 位",
              f"{stat_values(pg)} | {quick_text(pg, 'new')} | {pg.pending_count.text()}")
        check("B13 取消后 UI 恢复：取消按钮隐藏、批量按钮恢复可点、进度保留摘要",
              pg.cancel_btn.isHidden() and pg.refresh_new_btn.isEnabled()
              and pg.refresh_new_btn.text() == PENDING_BATCH_LABEL
              and not pg.progress_frame.isHidden(), pg.refresh_new_btn.text())
        check("B14 截图 round30_11_after_cancel.png", shot(pg, "round30_11_after_cancel.png"))

        # --- 再次批量：仅剩 6 位可预览未入档 → 4 + 2 ---
        api.delays["/api/following/refresh"] = 0.22
        shell.toasts.clear()
        pg.refresh_new_btn.click()
        got_second = wait(lambda: len(api.refresh_calls) >= 2 and pg._batch is not None, 5.0)
        pump(25)
        check("B15 第二次批量从剩余 6 位开始，进度 0/6 且第 2 批仍只含未入档",
              got_second and len(api.refresh_calls) == 2
              and api.refresh_calls[1] == ["pixiv_new_05", "pixiv_new_06", "pixiv_new_07", "pixiv_new_08"]
              and pg.progress_label.text() == "更新预览与信息 0/6"
              and pg.refresh_new_btn.text() == "更新预览与信息 0/6",
              f"calls={api.refresh_calls} label={pg.progress_label.text()!r}")
        check("B16 进行中行按钮：第 2 批更新中…，未参与本轮的行保持可点",
              pg._rows_by_id["pixiv_new_05"].refresh_btn.text() == "更新中…"
              and not pg._rows_by_id["pixiv_new_05"].refresh_btn.isEnabled()
              and pg._rows_by_id["twitter_new_01"].refresh_btn.text() == "更新预览图"
              and not pg._rows_by_id["xiaohongshu_new_01"].refresh_btn.isEnabled())
        check("B17 截图 round30_12_batch_second_wave.png", shot(pg, "round30_12_batch_second_wave.png"))
        ok_done = h.settle(12.0)
        expected_calls = [
            ["pixiv_new_01", "pixiv_new_02", "pixiv_new_03", "pixiv_new_04"],
            ["pixiv_new_05", "pixiv_new_06", "pixiv_new_07", "pixiv_new_08"],
            ["twitter_new_01", "twitter_new_02"],
        ]
        check("B18 两轮共 3 批：4/4/2，ids 只含未入档且可预览（无小红书/无已入档）",
              ok_done and api.refresh_calls == expected_calls
              and all(len(c) <= 4 for c in api.refresh_calls)
              and set(sum(api.refresh_calls, [])) == set(PENDING_SUPPORTED)
              and "xiaohongshu_new_01" not in sum(api.refresh_calls, [])
              and all(i not in ARCHIVED_IDS for i in sum(api.refresh_calls, [])),
              api.refresh_calls)
        check("B19 批量完成摘要：更新预览与信息完成 + 已更新 6 位（其中新建档 6 位）",
              (pg._last_summary or {}).get("label") == "更新预览与信息完成"
              and "已更新 6 位（其中新建档 6 位）" in str((pg._last_summary or {}).get("detail"))
              and pg.progress_label.text() == "更新预览与信息完成"
              and "已更新 6 位（其中新建档 6 位）" in pg.progress_detail.text()
              and "失败 0 位" in pg.progress_detail.text(),
              f"{pg._last_summary} | detail={pg.progress_detail.text()!r}")
        lt = last_toast(shell)
        check("B20 批量完成 toast：success，含 已更新 6 位 / 其中新建档 6 位",
              lt.get("kind") == "success" and "已更新 6 位" in lt.get("text", "")
              and "其中新建档 6 位" in lt.get("text", ""), lt)
        check("B21 完成后待采集只剩小红书 1 位；专属按钮禁用并提示仅头像",
              row_ids(pg) == ["xiaohongshu_new_01"] and not pg.refresh_new_btn.isEnabled()
              and "1 位小红书" in pg.refresh_new_btn.toolTip()
              and pg._rows_by_id["xiaohongshu_new_01"].join_btn.isEnabled()
              and pg._rows_by_id["xiaohongshu_new_01"].refresh_btn.text() == "不支持预览",
              f"{row_ids(pg)} | {pg.refresh_new_btn.toolTip()}")
        check("B22 完成后统计/快捷计数/横幅/摘要全部同步：14/1/13/1",
              stat_values(pg) == ["14", "1", "13", "1"]
              and quick_text(pg, "new") == "待采集 · 未入档 1"
              and quick_text(pg, "archived") == "已入档 13"
              and pg.pending_count.text() == "当前筛选命中 1 位 · 全部待采集 1 位"
              and "1 位小红书/仅头像" in pg.pending_hint.text()
              and summary_text(pg) == "筛选出 1 位 · 未入档 1 位",
              f"{stat_values(pg)} | {quick_text(pg, 'new')} | {pg.pending_count.text()}")
        check("B23 截图 round30_13_pending_only_xhs.png", shot(pg, "round30_13_pending_only_xhs.png"))

        # 仅剩小红书时程序化触发：只提示、不发请求
        shell.toasts.clear()
        pg._on_refresh_pending()
        pump(100)
        lt = last_toast(shell)
        check("B24 仅剩小红书时触发批量：不调用 refresh，info 提示仅保留头像",
              len(api.refresh_calls) == 3 and lt.get("kind") == "info"
              and "小红书" in lt.get("text", "") and "仅保留头像" in lt.get("text", ""), lt)

        # 单行「加入档案」把最后一位移出待采集 → 待采集全局空态
        shell.toasts.clear()
        api.delays["/api/following/import"] = 0.3
        pg._rows_by_id["xiaohongshu_new_01"].join_btn.click()
        pump(25)
        check("B25 单行加入档案进行中：按钮 加入中… 且禁用",
              pg._rows_by_id["xiaohongshu_new_01"].join_btn.text() == "加入中…"
              and not pg._rows_by_id["xiaohongshu_new_01"].join_btn.isEnabled())
        ok_last = h.settle()
        check("B26 最后一位加入档案后：待采集 0 行，旧「加入档案」请求只含该 id",
              ok_last and api.import_calls == [["xiaohongshu_new_01"]] and row_ids(pg) == [],
              f"calls={api.import_calls} rows={row_ids(pg)}")
        empty_frame = _find_frame(pg, "followingPendingEmpty")
        title_lab = _find_label(pg, "followingEmptyTitle")
        view_all_btn = _find_button(pg, "followingPendingViewAll")
        check("B27 待采集全局空态：标题/0:0 计数/查看全部/刷新按钮，且无清除筛选按钮",
              empty_frame is not None and not empty_frame.isHidden()
              and title_lab is not None and title_lab.text() == "待采集 · 暂无未入档画师"
              and pg.pending_count.text() == "当前筛选命中 0 位 · 全部待采集 0 位"
              and view_all_btn is not None and not view_all_btn.isHidden()
              and _find_button(pg, "followingEmptyRefresh") is not None
              and _find_button(pg, "followingPendingClearFilters") is None
              and _find_button(pg, "followingPendingViewAll") is not None,
              f"title={title_lab.text() if title_lab else None} count={pg.pending_count.text()}")
        check("B28 空态计数/统计/快捷计数：14/0/14/1，全部 14 / 已入档 14",
              stat_values(pg) == ["14", "0", "14", "1"]
              and quick_text(pg, "new") == "待采集 · 未入档 0"
              and quick_text(pg, "all") == "全部 14"
              and quick_text(pg, "archived") == "已入档 14"
              and quick_text(pg, "failed") == "抓取失败 1"
              and not pg.refresh_new_btn.isEnabled(),
              f"{stat_values(pg)} | {[quick_text(pg, k) for k, _, _ in QUICK_OPTIONS]}")
        check("B29 截图 round30_14_pending_empty.png", shot(pg, "round30_14_pending_empty.png"))

        shell.toasts.clear()
        view_all_btn.click()
        pump(140)
        check("B30 空态点「查看全部」：切到全部 14 行，快捷/旧组合框/按钮同步",
              row_ids(pg) == PENDING_IDS + ARCHIVED_IDS and quick_active(pg, "all")
              and pg.status_combo.currentData() == "all"
              and not pg.refresh_all_btn.isHidden() and pg.refresh_new_btn.isHidden()
              and pg.refresh_all_btn.isEnabled()
              and pg._rows_by_id["pixiv_new_01"].join_btn.isHidden()
              and pg._rows_by_id["pixiv_new_01"].open_btn.text() == "打开档案"
              and summary_text(pg) == "筛选出 14 位 · 未入档 0 位",
              f"rows={len(row_ids(pg))} summary={summary_text(pg)}")
        check("B31 截图 round30_15_all_after_pending_empty.png", shot(pg, "round30_15_all_after_pending_empty.png"))
        check("B32 全流程无未知 API 请求", api.unknown == [], api.unknown)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        check("B99 场景 B 无异常", False, traceback.format_exc())
    finally:
        h.close()


# ===========================================================================
# 场景 C：待采集视图内单行「更新预览图」/「加入档案」保持可用并自动移出
# ===========================================================================
def scenario_c_single_row_in_pending():
    print("\n=== C. 待采集视图单行操作：更新预览图 / 加入档案 自动移出并更新计数 ===")
    h = Harness()
    try:
        api, shell, pg = h.api, h.shell, h.pg
        quick_click(pg, "new")
        check("C01 进入待采集 11 行", row_ids(pg) == PENDING_IDS, row_ids(pg))
        check("C02 单行原始按钮保持：p1 加入档案 + 更新预览图，xhs 不支持预览",
              not pg._rows_by_id["pixiv_new_01"].join_btn.isHidden()
              and pg._rows_by_id["pixiv_new_01"].join_btn.text() == "加入档案"
              and pg._rows_by_id["pixiv_new_01"].refresh_btn.text() == "更新预览图"
              and pg._rows_by_id["pixiv_new_01"].refresh_btn.isEnabled()
              and pg._rows_by_id["xiaohongshu_new_01"].refresh_btn.text() == "不支持预览")

        # --- 单行更新预览（未入档 → 后端先自动建档） ---
        shell.toasts.clear()
        api.delays["/api/following/refresh"] = 0.3
        pg._rows_by_id["pixiv_new_01"].refresh_btn.click()
        pump(25)
        check("C03 单行更新进行中：按钮 更新中…、加入按钮禁用、批量按钮禁用",
              pg._rows_by_id["pixiv_new_01"].refresh_btn.text() == "更新中…"
              and not pg._rows_by_id["pixiv_new_01"].refresh_btn.isEnabled()
              and not pg._rows_by_id["pixiv_new_01"].join_btn.isEnabled()
              and not pg.refresh_new_btn.isEnabled(), pg._rows_by_id["pixiv_new_01"].refresh_btn.text())
        ok1 = h.settle()
        check("C04 单行更新只调用 refresh [pixiv_new_01]（未发 import 批量）",
              ok1 and api.refresh_calls == [["pixiv_new_01"]] and api.refresh_requests == [["pixiv_new_01"]]
              and api.import_calls == [], f"refresh={api.refresh_calls} import={api.import_calls}")
        lt = last_toast(shell)
        check("C05 单行更新成功：已入档并更新预览的 success toast",
              lt.get("kind") == "success" and "已加入档案并更新预览" in lt.get("text", "")
              and "Pixiv待采集画师 01" in lt.get("text", "")
              and "已更新 6 张预览图" in lt.get("text", ""), lt)
        check("C06 单行更新后自动移出待采集：剩 10 行，计数 14/10/4/1，横幅与摘要刷新",
              row_ids(pg) == PENDING_IDS[1:] and stat_values(pg) == ["14", "10", "4", "1"]
              and quick_text(pg, "new") == "待采集 · 未入档 10"
              and pg.pending_count.text() == "当前筛选命中 10 位 · 全部待采集 10 位"
              and summary_text(pg) == "筛选出 10 位 · 未入档 10 位"
              and pg.refresh_new_btn.isEnabled() and pg.refresh_new_btn.text() == PENDING_BATCH_LABEL
              and shell.meta_refresh_count >= 1 and shell._pages["artists"].refresh_count >= 1,
              f"rows={row_ids(pg)} stats={stat_values(pg)} meta={shell.meta_refresh_count} artists={shell._pages['artists'].refresh_count}")
        check("C07 截图 round30_16_pending_after_single_refresh.png",
              shot(pg, "round30_16_pending_after_single_refresh.png"))

        # --- 单行加入档案 ---
        shell.toasts.clear()
        api.delays["/api/following/import"] = 0.3
        pg._rows_by_id["twitter_new_01"].join_btn.click()
        pump(25)
        check("C08 单行加入档案进行中：按钮 加入中…、单行更新禁用",
              pg._rows_by_id["twitter_new_01"].join_btn.text() == "加入中…"
              and not pg._rows_by_id["twitter_new_01"].join_btn.isEnabled()
              and not pg._rows_by_id["twitter_new_01"].refresh_btn.isEnabled()
              and not pg.refresh_new_btn.isEnabled())
        ok2 = h.settle()
        check("C09 单行加入档案只调用 import [twitter_new_01]",
              ok2 and api.import_calls == [["twitter_new_01"]] and len(api.refresh_calls) == 1,
              f"import={api.import_calls} refresh={api.refresh_calls}")
        lt = last_toast(shell)
        check("C10 单行加入成功 toast：kind=success 且含 已加入档案 / 画师名",
              lt.get("kind") == "success" and "已加入档案" in lt.get("text", "")
              and "Twitter待采集画师 T1" in lt.get("text", ""), lt)
        check("C11 单行加入后自动移出待采集：剩 9 行，计数 14/9/5/1，横幅与快捷计数更新",
              row_ids(pg) == [i for i in PENDING_IDS[1:] if i != "twitter_new_01"]
              and stat_values(pg) == ["14", "9", "5", "1"]
              and quick_text(pg, "new") == "待采集 · 未入档 9"
              and quick_text(pg, "archived") == "已入档 5"
              and pg.pending_count.text() == "当前筛选命中 9 位 · 全部待采集 9 位"
              and pg.refresh_new_btn.isEnabled(),
              f"rows={row_ids(pg)} stats={stat_values(pg)} banner={pg.pending_count.text()}")
        check("C12 截图 round30_17_pending_after_single_import.png",
              shot(pg, "round30_17_pending_after_single_import.png"))

        # 已移出的条目在全部视图以已入档形态出现
        quick_click(pg, "all")
        r_p1 = pg._rows_by_id.get("pixiv_new_01")
        r_t1 = pg._rows_by_id.get("twitter_new_01")
        check("C13 全部视图：单行处理过的 p1/t1 以已入档形态出现（打开档案可见、加入档案隐藏）",
              row_ids(pg) == PENDING_IDS + ARCHIVED_IDS and r_p1 is not None and r_t1 is not None
              and r_p1.join_btn.isHidden() and not r_p1.open_btn.isHidden()
              and r_p1.open_btn.text() == "打开档案"
              and r_t1.join_btn.isHidden() and not r_t1.open_btn.isHidden()
              and r_p1.refresh_btn.text() == "更新预览图" and r_p1.refresh_btn.isEnabled()
              and summary_text(pg) == "筛选出 14 位 · 未入档 9 位",
              f"rows={len(row_ids(pg))} summary={summary_text(pg)}")
        check("C14 全流程无未知 API 请求", api.unknown == [], api.unknown)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        check("C99 场景 C 无异常", False, traceback.format_exc())
    finally:
        h.close()


# ===========================================================================
# 场景 D：部分失败（单条 refresh 报错）→ 停在待采集并可单行重试；全部成功后空态
# ===========================================================================
def scenario_d_partial_failure_and_retry():
    print("\n=== D. 批量更新部分失败：失败条目留在待采集（重试抓取），重试成功后空态 ===")
    h = Harness()
    try:
        api, shell, pg = h.api, h.shell, h.pg
        quick_click(pg, "new")
        # 先把唯一的小红书仅头像条目单行加入档案，让待采集只剩 10 位可预览条目，
        # 这样部分失败后仅剩失败条目，重试成功即可验证待采集全局空态。
        shell.toasts.clear()
        pg._rows_by_id["xiaohongshu_new_01"].join_btn.click()
        ok_x = h.settle()
        check("D00 先单行加入小红书仅头像条目，待采集剩 10 位可预览",
              ok_x and api.import_calls == [["xiaohongshu_new_01"]]
              and row_ids(pg) == PENDING_SUPPORTED
              and stat_values(pg) == ["14", "10", "4", "1"],
              f"import={api.import_calls} rows={row_ids(pg)} stats={stat_values(pg)}")
        api.refresh_fail_ids["pixiv_new_02"] = "模拟上游超时"
        shell.toasts.clear()
        pg.refresh_new_btn.click()
        ok = h.settle(12.0)
        expected_calls = [
            ["pixiv_new_01", "pixiv_new_02", "pixiv_new_03", "pixiv_new_04"],
            ["pixiv_new_05", "pixiv_new_06", "pixiv_new_07", "pixiv_new_08"],
            ["twitter_new_01", "twitter_new_02"],
        ]
        check("D01 批量共 3 批（4/4/2），失败条目仍在批次中而非被跳过",
              ok and api.refresh_calls == expected_calls, api.refresh_calls)
        check("D02 部分失败摘要：更新预览与信息完成，已更新 9 位 / 失败 1 位",
              (pg._last_summary or {}).get("label") == "更新预览与信息完成"
              and "已更新 9 位" in str((pg._last_summary or {}).get("detail"))
              and "失败 1 位" in str((pg._last_summary or {}).get("detail"))
              and "失败 1" in pg.progress_detail.text(),
              f"{pg._last_summary} | {pg.progress_detail.text()}")
        lt = last_toast(shell)
        check("D03 部分失败 toast：warn，含 已更新 9 位 / 失败 1 位 / 模拟上游超时",
              lt.get("kind") == "warn" and all(s in lt.get("text", "") for s in ("已更新 9 位", "失败 1 位", "模拟上游超时")), lt)
        r = pg._rows_by_id.get("pixiv_new_02")
        check("D04 失败条目未入档，仍留在待采集，单行按钮显示「重试抓取」且可用",
              row_ids(pg) == ["pixiv_new_02"] and r is not None and not r.entry["in_archive"]
              and r.entry.get("preview_error") == "模拟上游超时"
              and r.refresh_btn.text() == "重试抓取" and r.refresh_btn.isEnabled()
              and r.join_btn.text() == "加入档案",
              f"rows={row_ids(pg)} refresh={r.refresh_btn.text() if r else None}")
        check("D05 失败后统计/计数：total 14, new 1, archived 13, failed 2（含 1 条失败待采集）",
              stat_values(pg) == ["14", "1", "13", "2"]
              and quick_text(pg, "new") == "待采集 · 未入档 1"
              and quick_text(pg, "failed") == "抓取失败 2"
              and pg.pending_count.text() == "当前筛选命中 1 位 · 全部待采集 1 位"
              and pg.refresh_new_btn.isEnabled(),
              f"{stat_values(pg)} | {quick_text(pg, 'new')} | {quick_text(pg, 'failed')} | {pg.pending_count.text()}")
        check("D06 截图 round30_18_pending_partial_failure.png", shot(pg, "round30_18_pending_partial_failure.png"))

        # 待采集视图内单行重试
        shell.toasts.clear()
        api.refresh_fail_ids.clear()
        r.refresh_btn.click()
        ok_retry = h.settle()
        lt = last_toast(shell)
        check("D07 单行重试只 refresh [pixiv_new_02]，成功并自动移出待采集",
              ok_retry and api.refresh_calls[-1] == ["pixiv_new_02"] and len(api.refresh_calls) == 4
              and row_ids(pg) == [] and pg._entry_map["pixiv_new_02"]["in_archive"]
              and pg._entry_map["pixiv_new_02"].get("preview_error") == "",
              f"calls={api.refresh_calls[-1:]} rows={row_ids(pg)}")
        check("D08 重试成功 toast：success，含 已加入档案并更新预览 / 已更新 6 张预览图",
              lt.get("kind") == "success" and "已加入档案并更新预览" in lt.get("text", "")
              and "Pixiv待采集画师 02" in lt.get("text", "") and "已更新 6 张预览图" in lt.get("text", ""), lt)
        empty_title = _find_label(pg, "followingEmptyTitle")
        check("D09 重试后全局待采集空态：统计 14/0/14/1、failed 回到 1、快捷计数同步",
              stat_values(pg) == ["14", "0", "14", "1"]
              and quick_text(pg, "new") == "待采集 · 未入档 0"
              and quick_text(pg, "failed") == "抓取失败 1"
              and empty_title is not None and empty_title.text() == "待采集 · 暂无未入档画师"
              and not pg.refresh_new_btn.isEnabled(),
              f"{stat_values(pg)} | title={empty_title.text() if empty_title else None}")
        check("D10 截图 round30_19_pending_empty_after_retry.png",
              shot(pg, "round30_19_pending_empty_after_retry.png"))
        check("D11 全流程无未知 API 请求", api.unknown == [], api.unknown)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        check("D99 场景 D 无异常", False, traceback.format_exc())
    finally:
        h.close()


# ===========================================================================
# 场景 E：批量请求 HTTP 失败 → 中断并保留原状，错误清除后可重试成功
# ===========================================================================
def scenario_e_http_error_and_recovery():
    print("\n=== E. 批量更新 HTTP 失败：中断/错误提示/待采集原状保留；清除故障后可重试 ===")
    h = Harness()
    try:
        api, shell, pg = h.api, h.shell, h.pg
        quick_click(pg, "new")
        api.http_fail["/api/following/refresh"] = "服务暂时不可用（mock 503）"
        shell.toasts.clear()
        pg.refresh_new_btn.click()
        ok = h.settle()
        check("E01 HTTP 失败后批次结束，只尝试了第 1 批（4 位待采集）",
              ok and pg._batch is None
              and api.refresh_calls == [["pixiv_new_01", "pixiv_new_02", "pixiv_new_03", "pixiv_new_04"]],
              api.refresh_calls)
        check("E02 中断摘要：更新预览与信息中断 4/10，详情含原因、已更新 0、失败 4",
              (pg._last_summary or {}).get("label") == "更新预览与信息中断 4/10"
              and "已更新 0" in str((pg._last_summary or {}).get("detail"))
              and "失败 4" in str((pg._last_summary or {}).get("detail"))
              and "服务暂时不可用" in str((pg._last_summary or {}).get("detail"))
              and pg.progress_label.text() == "更新预览与信息中断 4/10",
              f"{pg._last_summary} | {pg.progress_label.text()!r}")
        lt = last_toast(shell)
        check("E03 错误 toast：error，含 更新预览与信息中断 / 服务暂时不可用 / 已处理 4/10 / 结果已保留",
              lt.get("kind") == "error"
              and all(s in lt.get("text", "") for s in ("更新预览与信息中断", "服务暂时不可用", "已处理 4/10", "结果已保留")), lt)
        check("E04 失败后待采集原状保留：11 行、统计 14/11/3/1、横幅计数不变",
              row_ids(pg) == PENDING_IDS and stat_values(pg) == ["14", "11", "3", "1"]
              and quick_text(pg, "new") == "待采集 · 未入档 11"
              and pg.pending_count.text() == "当前筛选命中 11 位 · 全部待采集 11 位",
              f"rows={len(row_ids(pg))} stats={stat_values(pg)} banner={pg.pending_count.text()}")
        check("E05 失败后 UI 恢复可重试：取消按钮隐藏、专属按钮可点且文字恢复、行按钮恢复",
              pg.cancel_btn.isHidden() and pg.refresh_new_btn.isEnabled()
              and pg.refresh_new_btn.text() == PENDING_BATCH_LABEL
              and not pg.progress_frame.isHidden()
              and pg._rows_by_id["pixiv_new_01"].refresh_btn.text() == "更新预览图"
              and pg._rows_by_id["pixiv_new_01"].refresh_btn.isEnabled(),
              f"btn={pg.refresh_new_btn.text()!r} row={pg._rows_by_id['pixiv_new_01'].refresh_btn.text()!r}")
        check("E06 截图 round30_20_pending_batch_error.png", shot(pg, "round30_20_pending_batch_error.png"))

        # 清除故障后重试
        api.http_fail.clear()
        api.delays["/api/following/refresh"] = 0.06
        shell.toasts.clear()
        pg.refresh_new_btn.click()
        ok2 = h.settle(12.0)
        check("E07 故障恢复后重试：成功完成剩余 10 位（3 批），待采集只剩小红书",
              ok2 and len(api.refresh_calls) == 4
              and api.refresh_calls[1:]
              == [["pixiv_new_01", "pixiv_new_02", "pixiv_new_03", "pixiv_new_04"],
                  ["pixiv_new_05", "pixiv_new_06", "pixiv_new_07", "pixiv_new_08"],
                  ["twitter_new_01", "twitter_new_02"]]
              and row_ids(pg) == ["xiaohongshu_new_01"],
              f"calls={len(api.refresh_calls)} rows={row_ids(pg)}")
        lt = last_toast(shell)
        check("E08 重试成功：摘要 更新预览与信息完成，统计 14/1/13/1，success toast",
              (pg._last_summary or {}).get("label") == "更新预览与信息完成"
              and stat_values(pg) == ["14", "1", "13", "1"]
              and lt.get("kind") == "success" and "已更新 10 位（其中新建档 10 位）" in lt.get("text", ""),
              f"{pg._last_summary} | {stat_values(pg)} | {lt}")
        check("E09 截图 round30_21_pending_recovered_after_error.png",
              shot(pg, "round30_21_pending_recovered_after_error.png"))
        check("E10 全流程无未知 API 请求", api.unknown == [], api.unknown)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        check("E99 场景 E 无异常", False, traceback.format_exc())
    finally:
        h.close()


def scenario_f_scroll_and_filters_preserved_1440():
    """Round31：1440 宽、多页待采集，下钻到 平台+搜索+待采集 后批量刷新/取消，
    校验筛选条件与滚动位置保留、归档后计数/空态更新，以及 ids 严格只含当前筛选的未入档条目。"""
    print("\n=== F. Round31：1440 宽分页待采集 / 批量刷新保留筛选与滚动 / 空态与计数 ===")
    base = build_entries()
    proto = base[0]
    entries = []
    bulk_ids = []
    for i in range(1, 87):
        e = copy.deepcopy(proto)
        eid = f"pixiv_bulk_{i:03d}"
        e.update({
            "id": eid,
            "user_id": f"bulk{i:03d}",
            "name": f"批量滚动画师 {i:03d}",
            "handle": f"@bulk_{i:03d}",
            "bio": f"Round31 分页滚动验证 {i:03d}",
            "profile_url": f"https://example.invalid/pixiv/{eid}",
        })
        entries.append(e)
        bulk_ids.append(eid)
    keep_ids = []
    for j in range(1, 5):
        e = copy.deepcopy(proto)
        eid = f"pixiv_keep_{j:02d}"
        e.update({
            "id": eid,
            "user_id": f"keep{j:02d}",
            "name": f"保留未匹配画师 {j:02d}",
            "handle": f"@keep_{j:02d}",
            "bio": "不被搜索命中的待采集画师",
            "profile_url": f"https://example.invalid/pixiv/{eid}",
        })
        entries.append(e)
        keep_ids.append(eid)
    entries.extend([
        copy.deepcopy(base[10]),  # 小红书待采集（仅头像，不参与预览更新）
        copy.deepcopy(base[11]),  # pixiv 已入档
        copy.deepcopy(base[12]),  # twitter 已入档
        copy.deepcopy(base[13]),  # pixiv 抓取失败（已入档）
    ])
    h = Harness(entries=entries, size=(1440, 900))
    try:
        pg = h.pg
        api = h.api
        check("F01 1440 宽加载 94 条：待采集 91 / 已入档 3 / 失败 1，快捷计数同步",
              94 == len(pg._entries) and stat_values(pg) == ["94", "91", "3", "1"]
              and quick_text(pg, "new") == "待采集 · 未入档 91"
              and pg.size().width() == 1440,
              f"entries={len(pg._entries)} stats={stat_values(pg)} quick={quick_text(pg, 'new')} width={pg.size().width()}")

        quick_click(pg, "new", 150)
        tab_click(pg, "pixiv", 150)
        pg.search_edit.setText("批量滚动")
        pump(380)
        check("F02 待采集 + 平台 Pixiv + 搜索「批量滚动」：命中 86 位、仅未入档、横幅/按钮就绪",
              pg._status == "new" and pg._platform == "pixiv" and pg._query == "批量滚动"
              and len(row_ids(pg)) == 40 and len(pg._filtered_entries()) == 86
              and summary_text(pg) == "筛选出 86 位 · 未入档 86 位"
              and quick_active(pg, "new") and quick_text(pg, "new") == "待采集 · 未入档 91"
              and pg.pending_banner.isVisible()
              and pg.pending_count.text() == "当前筛选命中 86 位 · 全部待采集 91 位"
              and pg.refresh_new_btn.isVisible() and pg.refresh_new_btn.isEnabled()
              and pg.refresh_new_btn.text() == PENDING_BATCH_LABEL
              and not pg.refresh_all_btn.isVisible(),
              f"status={pg._status} platform={pg._platform} query={pg._query!r} rows={len(row_ids(pg))} "
              f"summary={summary_text(pg)} banner={pg.pending_count.text()} btn={pg.refresh_new_btn.text()!r}")

        bar = pg.scroll.verticalScrollBar()
        bar.setValue(800)
        pump(220)
        before_scroll = bar.value()
        check("F03 86 位待采集可分页滚动，滚到 800 后批量前位置保持",
              before_scroll == 800 and bar.maximum() > 1600 and pg._page == 1,
              f"scroll={before_scroll} max={bar.maximum()} page={pg._page}")
        ok_before = shot31(pg, "round31_01_pending_filtered_scroll_1440.png")

        api.delays["/api/following/refresh"] = 0.03
        pg.refresh_new_btn.click()
        pump(110)
        inflight_text = pg.refresh_new_btn.text()
        inflight_scroll = bar.value()
        busy_rows = [eid for eid in pg._busy_ids if eid in pg._rows_by_id]
        check("F04 点击「更新预览与信息」：按钮/进度显示分批进度，行内忙碌态出现且滚动不跳",
              inflight_text.startswith("更新预览与信息 ") and "/86" in inflight_text
              and pg.progress_frame.isVisible() and pg.cancel_btn.isEnabled()
              and inflight_scroll == before_scroll
              and len(busy_rows) in (4, 8)
              and all(pg._rows_by_id[eid].button("refresh").text() == "更新中…" for eid in busy_rows),
              f"btn={inflight_text!r} scroll={inflight_scroll} busy={busy_rows}")

        wait(lambda: len(api.refresh_requests) >= 2, 8.0)
        pg.cancel_btn.click()
        t0 = time.time()
        settled_cancel = wait(lambda: pg._batch is None and not pg._loading and not pg._busy_ids, 20.0)
        pump(420)
        completed = sum(1 for e in api.entries if e["id"] in bulk_ids and e["in_archive"])
        calls = [list(c) for c in api.refresh_calls]
        flat = [cid for c in calls for cid in c]
        after_cancel_scroll = bar.value()
        check("F05 取消后批次在途请求收尾并停止：只归档了 1~3 个批次（4 的倍数），已取消摘要正确",
              settled_cancel and 8 <= completed <= 16 and completed % 4 == 0
              and pg.progress_label.text() == f"已取消：更新预览与信息 {completed}/86"
              and "已取消" in pg.progress_label.text()
              and (pg._last_summary or {}).get("label") == f"已取消：更新预览与信息 {completed}/86",
              f"settled={settled_cancel} completed={completed} calls={calls} label={pg.progress_label.text()!r} dt={time.time()-t0:.2f}s")
        check("F06 取消后滚动位置保留在批量前的 800（不回顶），首行已跳过已归档批次",
              abs(after_cancel_scroll - before_scroll) <= 4 and bar.maximum() > before_scroll
              and row_ids(pg)[0] == f"pixiv_bulk_{completed + 1:03d}",
              f"before={before_scroll} after={after_cancel_scroll} max={bar.maximum()} first={row_ids(pg)[:1]}")
        check("F07 批量 refresh 的 ids 仅来自当前筛选命中的未入档 supported 条目，每批 4 位且顺序确定",
              calls and calls[0] == bulk_ids[:4] and (len(calls) < 2 or calls[1] == bulk_ids[4:8])
              and all(len(c) == 4 for c in calls) and len(flat) == len(set(flat)) == completed
              and set(flat) <= set(bulk_ids)
              and not (set(flat) & (set(keep_ids) | {"xiaohongshu_new_01", "pixiv_arch_01", "twitter_arch_01", "pixiv_failed_01"})),
              f"calls={calls} keep={keep_ids}")
        check("F08 取消重载后平台/搜索/待采集筛选与快捷激活态全部保留，计数与摘要更新",
              pg._status == "new" and pg._platform == "pixiv" and pg._query == "批量滚动"
              and pg.search_edit.text() == "批量滚动"
              and str(pg._tab_buttons["pixiv"].property("active")) == "true"
              and quick_active(pg, "new")
              and quick_text(pg, "new") == f"待采集 · 未入档 {91 - completed}"
              and summary_text(pg) == f"筛选出 {86 - completed} 位 · 未入档 {86 - completed} 位"
              and pg.refresh_new_btn.isVisible() and pg.refresh_new_btn.isEnabled()
              and pg.refresh_new_btn.text() == PENDING_BATCH_LABEL
              and len(row_ids(pg)) == 40,
              f"status={pg._status} platform={pg._platform} query={pg._query!r} quick={quick_text(pg, 'new')!r} summary={summary_text(pg)} rows={len(row_ids(pg))}")
        ok_cancel = shot31(pg, "round31_02_pending_cancel_scroll_kept_1440.png")

        # 继续把当前筛选命中的剩余未入档条目全部更新；保留未匹配的 4 位 pixiv + 1 位小红书待采集。
        api.delays["/api/following/refresh"] = 0.004
        pg.refresh_new_btn.click()
        settled_full = wait(lambda: pg._batch is None and not pg._loading and not pg._busy_ids, 40.0)
        pump(460)
        calls_full = [list(c) for c in api.refresh_calls]
        flat_full = [cid for c in calls_full for cid in c]
        check("F09 继续批量完成：全部 86 位命中 supported 未入档更新完，且无越界 id（保留/xhs/已归档均未发出）",
              settled_full and set(flat_full) == set(bulk_ids) and len(flat_full) == 86
              and all(len(c) <= 4 and c for c in calls_full)
              and pg.progress_label.text() == "更新预览与信息完成"
              and f"已更新 {86 - completed} 位" in pg.progress_detail.text()
              and f"新建档 {86 - completed}" in pg.progress_detail.text()
              and "失败 0 位" in pg.progress_detail.text(),
              f"settled={settled_full} flat={len(flat_full)} batches={len(calls_full)} label={pg.progress_label.text()!r} detail={pg.progress_detail.text()!r}")
        check("F10 全量完成后仍停留在待采集+平台 Pixiv+搜索；筛选空态正确、计数归零/归档增加，按钮禁用",
              pg._status == "new" and pg._platform == "pixiv" and pg._query == "批量滚动"
              and pg.search_edit.text() == "批量滚动"
              and quick_active(pg, "new") and quick_text(pg, "new") == "待采集 · 未入档 5"
              and quick_text(pg, "archived") == "已入档 89" and quick_text(pg, "failed") == "抓取失败 1"
              and stat_values(pg) == ["94", "5", "89", "1"]
              and summary_text(pg) == "筛选出 0 位 · 未入档 0 位"
              and pg.pending_count.text() == "当前筛选命中 0 位 · 全部待采集 5 位"
              and _find_frame(pg, "followingPendingEmpty") is not None
              and "当前筛选下没有待采集画师" in _find_label(pg, "followingEmptyTitle").text()
              and not pg.refresh_new_btn.isEnabled()
              and bar.value() == 0 and row_ids(pg) == [],
              f"status={pg._status} platform={pg._platform} query={pg._query!r} stats={stat_values(pg)} "
              f"quick={quick_text(pg, 'new')!r}/{quick_text(pg, 'archived')!r} summary={summary_text(pg)} label={pg.progress_label.text()!r} bar={bar.value()}")
        ok_empty = shot31(pg, "round31_03_pending_empty_filtered_preserved_1440.png")

        # 保持待采集快捷分段，切回全部平台并清空搜索：应看到未被匹配的 4 位 pixiv + 1 位小红书。
        tab_click(pg, "all", 150)
        pg.search_edit.setText("")
        pump(380)
        remaining = set(row_ids(pg))
        check("F11 留在待采集视图，切回全部平台并清空搜索：显示剩余 5 位（4 位保留 Pixiv + 1 位仅头像小红书）",
              pg._status == "new" and pg._platform == "all" and pg._query == ""
              and quick_active(pg, "new") and len(row_ids(pg)) == 5
              and remaining == set(keep_ids) | {"xiaohongshu_new_01"}
              and summary_text(pg) == "筛选出 5 位 · 未入档 5 位"
              and pg.pending_count.text() == "当前筛选命中 5 位 · 全部待采集 5 位"
              and pg.refresh_new_btn.isEnabled() and pg.refresh_new_btn.isVisible()
              and pg.progress_label.text() == "更新预览与信息完成"
              and bar.value() == 0,
              f"rows={sorted(remaining)} summary={summary_text(pg)} banner={pg.pending_count.text()}")
        ok_remain = shot31(pg, "round31_04_pending_remaining_1440.png")
        check("F12 Round31 四张 1440 截图全部生成",
              all([ok_before, ok_cancel, ok_empty, ok_remain]),
              f"before={ok_before} cancel={ok_cancel} empty={ok_empty} remain={ok_remain}")
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        check("F99 场景 F 无异常", False, traceback.format_exc())
    finally:
        h.close()


def main():
    pass_count = 0
    fail_count = 0
    scenario_a_filters_and_empty()
    scenario_b_batch_cancel_and_complete()
    scenario_c_single_row_in_pending()
    scenario_d_partial_failure_and_retry()
    scenario_e_http_error_and_recovery()
    scenario_f_scroll_and_filters_preserved_1440()

    pass_count = sum(1 for r in results if r["ok"])
    fail_count = len(results) - pass_count
    print("\n" + "=" * 72)
    print(f"Round30 FollowingPage fake test: {pass_count}/{len(results)} passed, {fail_count} failed")
    print(f"Screenshots ({len(screenshot_paths)}): {SHOT_DIR}")
    for name, size in screenshot_paths:
        print(f"  - {name} ({size} bytes)")
    failed = [r for r in results if not r["ok"]]
    if failed:
        print("\nFailed checks:")
        for r in failed:
            print("  [FAIL] " + r["label"] + (" :: " + r["detail"][:300] if r["detail"] else ""))
    print("=" * 72)
    return 0 if fail_count == 0 else 1


if __name__ == "__main__":
    try:
        code = main()
    finally:
        try:
            QThreadPool.globalInstance().waitForDone(3000)
        except Exception:  # noqa: BLE001
            pass
    sys.exit(code)
