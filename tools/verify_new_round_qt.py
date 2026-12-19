# -*- coding: utf-8 -*-
"""新一批 Qt 交互的独立验收脚本（只读真实 8788；写操作仅隔离副本/Fake）。

用法（默认 Windows QPA，界面截图用 win.grab()）：
  python -X utf8 tools/verify_new_round_qt.py --mode real
  python -X utf8 tools/verify_new_round_qt.py --mode isolated --port 8813 --data-dir <copy>
  python -X utf8 tools/verify_new_round_qt.py --mode fakes        # 纯 FakeAPI/FakeShell，无真实写入

截图与 verify.json 输出到 app/screenshots/qt/new-round/。
真实模式仅做只读：不点标签保存、不发起抓取、不点 Eagle 绑定/解绑/新子夹创建。
"""
from __future__ import annotations

import argparse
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

# 不强制 offscreen：offscreen 无字体，grab() 结果不可用作展示证据。
# 如确需逻辑探测可显式设置 QT_QPA_PLATFORM=offscreen。
if not os.environ.get("QT_QPA_PLATFORM"):
    os.environ["QT_QPA_PLATFORM"] = "windows"

from PyQt5.QtCore import QEventLoop, QPoint, QPointF, QRect, QTimer, Qt  # noqa: E402
from PyQt5.QtGui import QColor, QFont, QImage, QPainter  # noqa: E402
from PyQt5.QtTest import QTest  # noqa: E402
from PyQt5.QtWidgets import (  # noqa: E402
    QApplication, QDialog, QLabel, QMainWindow, QPushButton, QWidget,
)

from qt_app.main import create_app  # noqa: E402
from qt_app.theme import apply_app_theme  # noqa: E402
from qt_app.api import ApiClient  # noqa: E402
from qt_app.shell import MainWindow  # noqa: E402

OUT = ROOT / "app" / "screenshots" / "qt" / "new-round"
REAL_BASE = "http://127.0.0.1:8788"
AREA_ORDER = ["N01", "N02", "N03", "N04", "N05", "N06", "N07", "N08", "N09", "N10"]


def qtest_click(w: QWidget | None) -> bool:
    """真实 QTest 鼠标点击（仅派发到目标控件，不移动系统指针）。"""
    if w is None or not w.isVisible() or not w.isEnabled():
        return False
    QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, w.rect().center())
    QApplication.processEvents()
    return True


def widget_text(w: QWidget | None) -> str:
    if w is None:
        return ""
    if isinstance(w, QPushButton):
        return str(w.text())
    if isinstance(w, QLabel):
        return str(w.text())
    t = getattr(w, "text", None)
    try:
        return str(t()) if callable(t) else str(t or "")
    except Exception:
        return ""


def widget_rect_in(w: QWidget | None, anc: QWidget | None) -> list[int]:
    if w is None or anc is None:
        return [0, 0, 0, 0]
    try:
        p = w.mapTo(anc, QPoint(0, 0))
        g = w.geometry()
        return [int(p.x()), int(p.y()), int(g.width()), int(g.height())]
    except Exception:
        return [0, 0, 0, 0]


def visible_top_levels() -> list[dict]:
    out = []
    for w in QApplication.topLevelWidgets():
        try:
            if w.isVisible():
                out.append({"type": type(w).__name__, "name": str(w.objectName()), "title": str(w.windowTitle())})
        except Exception:
            pass
    return out


def non_main_visible_tops() -> list[dict]:
    return [t for t in visible_top_levels() if t["type"] not in ("MainWindow", "QComboBoxPrivateContainer", "QToolTip")]


def find_btn(root: QWidget, texts: tuple[str, ...] = (), object_names: tuple[str, ...] = (), testids: tuple[str, ...] = ()) -> QPushButton | None:
    """在当前嵌入弹窗内找按钮（按文本包含/对象名/testid 等价物）。"""
    from PyQt5.QtWidgets import QAbstractButton
    cands = [b for b in root.findChildren(QAbstractButton) if b.isVisible()]
    for b in cands:
        t = widget_text(b)
        tip = str(b.toolTip() or "")
        an = str(b.accessibleName() or "")
        on = str(b.objectName() or "")
        if object_names and on in object_names:
            return b
        if texts and any(x in t or x in tip or x in an for x in texts):
            return b
    return None


class Audit:
    def __init__(self, args):
        self.args = args
        self.mode = args.mode
        self.base = REAL_BASE if args.mode == "real" else f"http://127.0.0.1:{args.port}"
        self.out = OUT
        OUT.mkdir(parents=True, exist_ok=True)
        self.checks: list[dict] = []
        self.errors: list[dict] = []
        self.screens: list[dict] = []
        self.notes: list[str] = []
        self.monitor_records: list[tuple] = []
        self._orig_hook = sys.excepthook

        self.app = create_app([])
        self.app.setApplicationName("画师收集器")
        apply_app_theme(self.app)
        self.api = ApiClient(self.base)
        self.data_dir = args.data_dir or str(ROOT / "data")
        self.win = MainWindow(api=self.api, data_dir=self.data_dir)
        sys.excepthook = self._hook
        self.monitor = QTimer(self.win)
        self.monitor.setInterval(1)
        self.monitor.timeout.connect(self._sample)
        self.monitor.start()
        self.win.resize(1440, 900)
        self.win.show()
        self.pump(2300)
        self.win.raise_()
        self.pump(120)

    def _hook(self, typ, value, tb):
        txt = "".join(traceback.format_exception(typ, value, tb))
        self.errors.append({"type": getattr(typ, "__name__", str(typ)), "message": str(value), "trace": txt[-1800:]})
        self._orig_hook(typ, value, tb)

    def _sample(self):
        try:
            # 闪窗判定只看真正的窗口（QDialog/QMainWindow）；布局重挂期间
            # QApplication.topLevelWidgets() 可能短暂包含无父 QLabel 等内部控件，
            # 它们不是屏幕上独立的顶层窗口，不计入闪窗。
            for w in QApplication.topLevelWidgets():
                if isinstance(w, (QDialog, QMainWindow)) and not isinstance(w, MainWindow) and w.isVisible():
                    self.monitor_records.append((type(w).__name__, str(w.objectName())))
        except Exception:
            pass

    def pump(self, ms: int = 250):
        end = time.time() + ms / 1000.0
        while time.time() < end:
            QApplication.processEvents(QEventLoop.AllEvents, 50)
            time.sleep(0.01)
        QApplication.processEvents(QEventLoop.AllEvents, 50)

    def wait_until(self, cond, timeout: float = 12.0, step: float = 0.03) -> bool:
        end = time.time() + timeout
        while time.time() < end:
            try:
                if cond():
                    return True
            except Exception:
                pass
            QApplication.processEvents(QEventLoop.AllEvents, 50)
            time.sleep(step)
        QApplication.processEvents(QEventLoop.AllEvents, 50)
        return False

    def check(self, cid: str, desc: str, cond: bool, detail="") -> bool:
        ok = bool(cond)
        self.checks.append({"id": cid, "group": cid.split("-")[0], "desc": desc, "status": "pass" if ok else "fail", "detail": detail})
        print(("[PASS] " if ok else "[FAIL] ") + cid + " " + desc + (f" :: {detail}" if detail != "" else ""), flush=True)
        return ok

    def shot(self, name: str, widget: QWidget | None = None) -> dict:
        w = widget or self.win
        fname = name if name.endswith(".png") else name + ".png"
        p = OUT / fname
        pm = w.grab()
        pm.save(str(p), "PNG")
        im = QImage(str(p))
        rec = {"name": fname, "widget": type(w).__name__, "size": [im.width(), im.height()], "path": str(p), "mtime": datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")}
        self.screens.append(rec)
        self.notes.append(f"screenshot {fname} actual={im.width()}x{im.height()} widget={type(w).__name__}")
        return rec

    def tops_only_main(self) -> bool:
        bad = non_main_visible_tops()
        return not bad

    def stack(self):
        return list(getattr(self.win, "_overlay_stack", []))

    def open_detail(self, artist_id="pixiv_126793148", wait_ms=1900):
        before = len(self.stack())
        self.win.show_artist(artist_id)
        ok = self.wait_until(lambda: len(self.stack()) > before, timeout=8)
        self.pump(wait_ms)
        d = self.stack()[-1] if len(self.stack()) > before else None
        return d, ok

    def open_viewer(self, items, index=0, wait_ms=1800):
        before = len(self.stack())
        self.win.open_viewer(items, index)
        ok = self.wait_until(lambda: len(self.stack()) > before, timeout=8)
        self.pump(wait_ms)
        v = self.stack()[-1] if len(self.stack()) > before else None
        return v, ok

    def close_dialog(self, dlg: QWidget | None, wait_ms=650) -> bool:
        if dlg is None:
            return False
        n = len(self.stack())
        self.win._overlay_stack[-1].reject() if self.stack() and self.stack()[-1] is dlg else dlg.reject()
        ok = self.wait_until(lambda: len(self.stack()) < n, timeout=6)
        self.pump(wait_ms)
        return ok

    # ------------------------------------------------------------------ data
    def get_items(self, detail: dict, n: int = 4) -> list[dict]:
        works = list(detail.get("crawler_works") or [])
        items = []
        for it in works[:n]:
            items.append({
                "image": it.get("image") or it.get("thumb") or "",
                "url": it.get("url") or "", "title": it.get("title") or "作品", "source": it.get("source") or "pixiv",
            })
        return [x for x in items if x.get("image")]

    # ============================================================ N01 / N03
    def test_n01_n03(self):
        print("\n=== N01 / N03 embedded detail+viewer ===", flush=True)
        win = self.win
        self.check("N01-01", "启动后仅见主窗口（无额外可见顶层）", self.tops_only_main(), str(visible_top_levels()))
        wflags = int(win.windowFlags())
        self.check("N01-02", "主窗保留系统标题栏/非无边框（标题 画师收集器）", (not bool(wflags & Qt.FramelessWindowHint)) and (win.windowTitle() == "画师收集器"), f"flags={wflags} title={win.windowTitle()!r}")

        detail = self.api.get("/api/artists/pixiv_126793148")
        works = list(detail.get("crawler_works") or [])
        items = self.get_items(detail, 4)
        self.check("N03-00", "真实/隔离数据：pixiv_126793148 有 ≥4 张 crawler_work 可切图", len(items) >= 4 and len(works) >= 4, f"works={len(works)} items={len(items)} keys={sorted(works[0].keys()) if works else []}")

        # 第一轮：嵌详情 → 嵌查看器 → 关闭查看器回详情 → 关闭详情
        d, ok = self.open_detail()
        self.check("N01-03", "show_artist 嵌入详情可见（不等顶层新窗）", ok and d is not None and d.isVisible(), f"stack={len(self.stack())} type={type(d).__name__ if d else None}")
        if d is not None:
            host = win.overlay_host()
            geo = d.geometry()
            hrect = host.rect()
            self.check("N01-04", "详情为宿主子控件、非顶层窗口(Qt.Widget/非模态)、铺满宿主", d.parent() is host and d.isWindow() is False and (not d.isModal()) and int(d.windowType()) == int(Qt.Widget) and geo == hrect and (not d.testAttribute(Qt.WA_NativeWindow)), f"parent={type(d.parent()).__name__} isWindow={d.isWindow()} modal={d.isModal()} type={int(d.windowType())} geo={tuple(geo.getRect())} host={tuple(hrect.getRect())} native={d.testAttribute(Qt.WA_NativeWindow)}")
            self.check("N01-05", "显示详情后可见顶层窗口仍只有 MainWindow（isVisible 判定）", self.tops_only_main() and len(self.stack()) == 1, f"visible={visible_top_levels()} stack={len(self.stack())}")
            self.shot("n01_detail_embedded_wide_1440", win)
            self.shot("n01_detail_embedded_wide_1440_dialog", d)
            # 明确检查 embed 属性/宿主
            is_embedded = getattr(d, "is_embedded", None)
            self.check("N01-06", "详情内嵌状态/宿主 geometry 与窗口一致（无小窗/无黑边）", geo.width() == win.width() and geo.height() == win.height() and getattr(d, "_is_embedded", True) in (True, None), f"geo={geo.width()}x{geo.height()} win={win.width()}x{win.height()} is_embedded_attr={is_embedded}")

        v = None
        v, vok = self.open_viewer(items, 0)
        self.check("N01-07", "open_viewer 在详情之上嵌入打开（栈顶为 ImageViewerDialog）", vok and v is not None and v.isVisible() and len(self.stack()) == 2, f"stack={[type(x).__name__ for x in self.stack()]}")
        if v is not None:
            host = win.overlay_host()
            self.check("N01-08", "查看器为宿主子控件、非顶层窗口、铺满；下层详情隐藏保留", v.parent() is host and v.isWindow() is False and v.geometry() == host.rect() and d is not None and d.isVisible() is False, f"parent={type(v.parent()).__name__} isWindow={v.isWindow()} geo={tuple(v.geometry().getRect())} host={tuple(host.rect().getRect())} detailVisible={d.isVisible() if d else None}")
            self.check("N01-09", "查看器打开后可见顶层仍仅 MainWindow；无闪窗记录", self.tops_only_main() and not self.monitor_records, f"tops={visible_top_levels()} flash={self.monitor_records}")
            self.shot("n01_viewer_embedded_wide_1440", win)
            self.shot("n01_viewer_embedded_wide_1440_viewer", v)

            # 先测一轮 N03 的左右按钮/键盘
            self.test_n03_on_viewer(v, d, items)
            # 用查看器右上 × 关闭，回到详情
            closed_btn = qtest_click(v._close_btn)
            returned = self.wait_until(lambda: len(self.stack()) == 1 and (not v.isVisible()) and d is not None and d.isVisible(), timeout=6)
            self.pump(900)
            self.check("N01-10", "点击查看器 × 关闭：回到嵌详情（可见顶层仅主窗）", closed_btn and returned and self.tops_only_main(), f"stack={[type(x).__name__ for x in self.stack()]} vVisible={v.isVisible()} dVisible={d.isVisible() if d else None} tops={visible_top_levels()}")
            self.shot("n01_after_viewer_close_detail_1440", win)

            # 第二轮：再次打开查看器并用 Esc 关，再关闭详情，验证重复开合无残留
            v2, vok2 = self.open_viewer(items, 0, wait_ms=1400)
            esc_ok = False
            if v2 is not None:
                QTest.keyClick(v2, Qt.Key_Escape)
                QApplication.processEvents()
                esc_ok = self.wait_until(lambda: len(self.stack()) == 1 and (not v2.isVisible()), timeout=6)
                self.pump(900)
            self.check("N01-11", "第二次打开查看器后 Esc 关闭回详情；重复开合无残留", vok2 and esc_ok and len(self.stack()) == 1 and self.tops_only_main() and d is not None and d.isVisible(), f"stack={[type(x).__name__ for x in self.stack()]} tops={visible_top_levels()}")

        # 关闭详情，栈清空、宿主隐藏，顶层只有 MainWindow
        dcur = self.stack()[-1] if self.stack() else None
        closed = self.close_dialog(dcur)
        self.pump(900)
        self.check("N01-12", "关闭详情：overlay 栈清空、宿主隐藏、主窗可见/仅见主窗", closed and len(self.stack()) == 0 and win.overlay_active is False and (not win.overlay_host().isVisible()) and win.isVisible() and self.tops_only_main(), f"stack={len(self.stack())} overlay_active={win.overlay_active} hostVisible={win.overlay_host().isVisible()} mainVisible={win.isVisible()} tops={visible_top_levels()}")
        self.shot("n01_after_all_closed_main_1440", win)
        self.check("N01-13", "全流程 flash 监控仅记录主窗口（无任何可见顶层弹窗/闪烁）", not self.monitor_records, f"flash={self.monitor_records[:12]}")
        self.note_dialog_errors("N01")

    def note_dialog_errors(self, key: str):
        # 与 sys.excepthook 捕获的异常对应；fail 级在结尾单独断言
        if self.errors:
            print(f"[info] {key} 捕获到 {len(self.errors)} 条 Python 异常（见 verify.json errors）", flush=True)

    def test_n03_on_viewer(self, v, d, items):
        win = self.win
        prev, nxt = v._prev_btn, v._next_btn
        stage_rect = widget_rect_in(v._media_stack, v)
        prev_rect = widget_rect_in(prev, v)
        next_rect = widget_rect_in(nxt, v)
        inside = lambda r: r[0] >= 0 and r[1] >= 0 and r[0] + r[2] <= v.width() and r[1] + r[3] <= v.height()
        rects = lambda r: QRect(r[0], r[1], r[2], r[3])
        self.check("N03-01", "左右切换按钮可见、可点、在查看器边界内、属于底部栏（不遮挡图片）", prev.isVisible() and nxt.isVisible() and prev.isEnabled() is False and nxt.isEnabled() is True and inside(prev_rect) and inside(next_rect) and prev.height() >= 30 and nxt.height() >= 30 and (not rects(prev_rect).intersects(rects(stage_rect))) and (not rects(next_rect).intersects(rects(stage_rect))), f"prev={prev_rect} next={next_rect} stage={stage_rect} texts=({widget_text(prev)!r},{widget_text(nxt)!r}) parent={type(prev.parent()).__name__}/{type(nxt.parent()).__name__}")
        self.check("N03-02", "初始第 1 张：计数 01 / 0N，上一张禁用/下一张可用，tooltip 正确", (v._index == 0) and (widget_text(v._counter_label).strip() == f"01 / {len(items):02d}") and ("已经是第一张" in prev.toolTip()) and ("下一张" in nxt.toolTip() and "最后" not in nxt.toolTip()), f"index={v._index} counter={widget_text(v._counter_label)!r} prevTip={prev.toolTip()!r} nextTip={nxt.toolTip()!r}")
        self.shot("n03_first_slide_1440", v)
        self.shot("n03_first_slide_1440_window", win)

        clicked = qtest_click(nxt)
        moved = self.wait_until(lambda: v._index == 1, timeout=6)
        self.pump(1500)
        self.check("N03-03", "点击「下一张」：切到第 2 张、计数更新、首尾按钮均可用", clicked and moved and v._index == 1 and widget_text(v._counter_label).strip() == f"02 / {len(items):02d}" and prev.isEnabled() and nxt.isEnabled(), f"index={v._index} counter={widget_text(v._counter_label)!r} prev={prev.isEnabled()} next={nxt.isEnabled()}")
        self.shot("n03_second_slide_1440", v)
        self.shot("n03_second_slide_1440_window", win)

        QTest.keyClick(v, Qt.Key_Right)
        QApplication.processEvents()
        kr = self.wait_until(lambda: v._index == 2, timeout=6)
        self.pump(500)
        kleft = False
        QTest.keyClick(v, Qt.Key_Left)
        QApplication.processEvents()
        kleft = self.wait_until(lambda: v._index == 1, timeout=6)
        self.check("N03-04", "键盘 → / ← 切换（应用级事件过滤器在嵌入态生效）", kr and kleft and v._index == 1, f"right→{kr} left→{kleft} index={v._index}")
        QTest.keyClick(v, Qt.Key_End)
        QApplication.processEvents()
        self.wait_until(lambda: v._index == len(items) - 1, timeout=6)
        self.pump(1100)
        end_ok = v._index == len(items) - 1 and widget_text(v._counter_label).strip() == f"{len(items):02d} / {len(items):02d}" and prev.isEnabled() and (not nxt.isEnabled()) and ("已经是最后一张" in nxt.toolTip())
        last_before = v._index
        qtest_click(nxt)
        self.pump(150)
        no_wrap = v._index == last_before
        self.check("N03-05", "最后一张：计数 NN / NN，下一张禁用且末张不越界/不回绕", end_ok and no_wrap, f"index={v._index} counter={widget_text(v._counter_label)!r} prev={prev.isEnabled()} next={nxt.isEnabled()} nextTip={nxt.toolTip()!r}")
        self.shot("n03_last_slide_1440", v)
        QTest.keyClick(v, Qt.Key_Home)
        QApplication.processEvents()
        self.wait_until(lambda: v._index == 0, timeout=6)
        self.pump(900)
        first_before = v._index
        qtest_click(prev)
        self.pump(150)
        no_wrap_first = v._index == first_before == 0 and widget_text(v._counter_label).strip().startswith("01 /")
        self.check("N03-06", "Home 回首张；首张上一张禁用且不越界/不回绕", no_wrap_first and (not prev.isEnabled()) and nxt.isEnabled(), f"index={v._index} counter={widget_text(v._counter_label)!r} prev={prev.isEnabled()} next={nxt.isEnabled()}")
        # 中段下一张→上一张，验证回退
        qtest_click(nxt)
        self.wait_until(lambda: v._index == 1, timeout=5)
        self.pump(250)
        qtest_click(prev)
        back_ok = self.wait_until(lambda: v._index == 0, timeout=5)
        self.check("N03-07", "中段「上一张」点击返回上一张（api/go_prev 可用）", back_ok and v._index == 0, f"index={v._index}")

    # ================================================================ N06
    def test_n06(self, allow_real: bool = True):
        print("\n=== N06 已爬取筛选 ===", flush=True)
        win = self.win
        win.goto("artists")
        self.pump(350)
        page = win.current_page()
        if not getattr(page, "_loaded", False):
            self.wait_until(lambda: getattr(page, "_loaded", False), timeout=20)
        self.pump(500)
        cf = getattr(page, "category_filter", None)
        cb = getattr(cf, "crawled_btn", None) if cf else None
        data = self.api.get("/api/artists")
        artists = list(data.get("artists") or [])
        crawled = [a for a in artists if int(a.get("crawler_count") or 0) > 0]
        self.check("N06-01", "主窗口艺术家页可见；CategoryFilter 含「已爬取 N」按钮（N 与数据 crawler_count>0 一致）", page.isVisible() and cf is not None and cb is not None and cb.isVisible() and widget_text(cb).strip() == f"已爬取 {len(crawled)}" and len(crawled) >= 2, f"button={widget_text(cb)!r} api_total={len(artists)} crawled={[(a.get('id') or a.get('artist_id')) for a in crawled]} visibleTop={visible_top_levels()}")
        total_before = len(page.grid.artists())
        self.check("N06-02", "初始未筛选加载全部艺术家（数量=API）", total_before == len(artists) and len(artists) >= 400, f"grid={total_before} api={len(artists)}")
        self.shot("n06_artists_all_wide_1440")

        if cb is not None and cb.isEnabled():
            clicked = qtest_click(cb)
            ok = self.wait_until(lambda: bool(getattr(cf, "crawled_only", False)) and len(page.grid.artists()) == len(crawled), timeout=8)
            self.pump(500)
            rows = page.grid.artists()
            ids = sorted(str(a.get("id") or a.get("artist_id") or "") for a in rows)
            exp_ids = sorted(str(a.get("id") or a.get("artist_id") or "") for a in crawled)
            count_text = widget_text(getattr(page, "_count_label", None))
            summary = str(cf.summary_text() or "") if hasattr(cf, "summary_text") else ""
            self.check("N06-03", "点击后只显示已爬取画师（2 行），网格/计数/筛选摘要同步", clicked and ok and ids == exp_ids and count_text == f"共 {len(artists)} 位 · 当前显示 {len(crawled)} 位" and ("已爬取" in summary), f"ids={ids} count={count_text!r} summary={summary!r} crawled_only={getattr(cf,'crawled_only',None)}")
            self.shot("n06_crawled_only_wide_1440")
            # 再次点击应取消、恢复全部
            clicked2 = qtest_click(cb)
            ok2 = self.wait_until(lambda: (not bool(cf.crawled_only)) and len(page.grid.artists()) == len(artists), timeout=8)
            self.pump(350)
            self.check("N06-04", "再次点击取消筛选：恢复全部，按钮计数不变（仍 已爬取 2）", clicked2 and ok2 and len(page.grid.artists()) == len(artists) and widget_text(cb).strip() == f"已爬取 {len(crawled)}", f"grid={len(page.grid.artists())} button={widget_text(cb)!r}")

            # 叠加空结果搜索 → 空态 + 清除筛选
            qtest_click(cb)
            self.wait_until(lambda: bool(cf.crawled_only) and len(page.grid.artists()) == len(crawled), timeout=8)
            self.pump(200)
            page._search.setText("zzzz-no-such-artist-nf06")
            state_ok = self.wait_until(lambda: getattr(page, "_state_mode", "") == "clear" and page._state_widget.isVisible(), timeout=8)
            self.pump(400)
            st_title = widget_text(getattr(page, "_state_title", None))
            st_detail = widget_text(getattr(page, "_state_detail", None))
            st_btn = getattr(page, "_state_btn", None)
            self.check("N06-05", "已爬取 + 无结果搜索 → 分类空态（含筛选摘要与清除按钮）", state_ok and page.grid.isVisible() is False and ("没有找到画师" in st_title) and ("已爬取" in st_detail) and st_btn is not None and st_btn.isVisible() and widget_text(st_btn).strip() == "清除筛选" and len(page.grid.artists()) == 0, f"mode={getattr(page,'_state_mode','')!r} title={st_title!r} detail={st_detail!r} btn={widget_text(st_btn)!r} grid_count={len(page.grid.artists())}")
            self.shot("n06_crawled_empty_state_1440")
            cleared = qtest_click(st_btn) if st_btn is not None else False
            restored = self.wait_until(lambda: len(page.grid.artists()) == len(artists) and not bool(cf.crawled_only) and page._search.text() == "" and page.grid.isVisible(), timeout=10)
            self.pump(450)
            self.check("N06-06", "点击空态「清除筛选」→ 恢复全部、取消已爬取、清空搜索", cleared and restored and len(page.grid.artists()) == len(artists) and not bool(cf.crawled_only) and widget_text(cb).strip() == f"已爬取 {len(crawled)}", f"grid={len(page.grid.artists())} crawled_only={cf.crawled_only} search={page._search.text()!r} state={getattr(page,'_state_mode','')!r}")
            self.shot("n06_after_clear_all_1440")

    def finish(self) -> dict:
        self.monitor.stop()
        try:
            self.win.close()
            self.pump(300)
        except Exception:
            pass
        by_area = {}
        for g in AREA_ORDER:
            items = [c for c in self.checks if c["group"] == g]
            if items:
                by_area[g] = {"pass": sum(1 for c in items if c["status"] == "pass"), "fail": sum(1 for c in items if c["status"] == "fail"), "total": len(items)}
        summary = {"total": len(self.checks), "pass": sum(1 for c in self.checks if c["status"] == "pass"), "fail": sum(1 for c in self.checks if c["status"] == "fail"), "by_area": by_area, "errors": len(self.errors), "screens": len(self.screens)}
        report = {"generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "mode": self.mode, "base_url": self.base, "platform": QApplication.platformName(), "summary": summary, "checks": self.checks, "errors": self.errors, "screens": self.screens, "notes": self.notes, "monitor_flash": self.monitor_records}
        outfile = OUT / ("verify.json" if self.mode == "real" else f"verify_{self.mode}.json")
        outfile.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print("\n=== SUMMARY ===", flush=True)
        print(json.dumps(summary, ensure_ascii=False), flush=True)
        return report


def parse_args():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["real", "isolated", "fakes"], default="real")
    ap.add_argument("--port", type=int, default=8813)
    ap.add_argument("--data-dir", default="")
    ap.add_argument("--run", default="core", help="core (N01/N03/N06) or all/extra")
    return ap.parse_args()


def main():
    args = parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    a = Audit(args)
    rc = 0
    try:
        a.test_n01_n03()
        a.test_n06()
        if args.run in ("extra", "all"):
            # 由后续增量模块提供；当前阶段仅核心 N01/N03/N06。
            extra = globals().get("run_extra")
            if callable(extra):
                extra(a, args)
    except Exception:
        traceback.print_exc()
        a.errors.append({"type": "ScriptError", "message": traceback.format_exc()})
        rc = 2
    finally:
        rep = a.finish()
        if rep["summary"]["fail"] or rep["summary"]["errors"]:
            rc = rc or 1
    raise SystemExit(rc)


if __name__ == "__main__":
    main()
