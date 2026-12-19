#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Qt 原生界面全页样式对比度审计（只读）。

检查 5 个主页面 + 画师详情弹窗 + 图片查看器：
  * 保存 1440x900 截图到 app/screenshots/qt/audit/audit_*.png；
  * 对每个可见且已启用的 QPushButton 采样实际渲染像素，估算「文字 vs 背景」对比度；
  * 记录页面加载错误 / 关键交互（真实只读 8788 上打开详情、代表作查看器、爬虫作品查看器）；
  * 输出机器可读的 JSON 报告。

默认仅做 GET / 打开本地图片等只读操作，不点收藏/置顶/文件夹/抓取等写按钮。
写交互（收藏、置顶、文件夹、删除）请在隔离 clone 上另行验证。

用法:
  python -X utf8 tools/qt_ui_audit.py                 # 全套（约 45s）
  python -X utf8 tools/qt_ui_audit.py --pages artists,crawler
  python -X utf8 tools/qt_ui_audit.py --no-modals
  python -X utf8 tools/qt_ui_audit.py --base-url http://127.0.0.1:8819 --json app/screenshots/qt/audit/qt_ui_audit_isolated.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PyQt5.QtCore import QPoint, QRect, QTimer, Qt  # noqa: E402
from PyQt5.QtGui import QImage  # noqa: E402
from PyQt5.QtWidgets import QApplication, QLabel, QPushButton, QScrollArea  # noqa: E402

from qt_app.api import ApiClient  # noqa: E402
from qt_app.shell import MainWindow  # noqa: E402
from qt_app.theme import apply_app_theme  # noqa: E402

AUDIT_SUBDIR = ROOT / "app" / "screenshots" / "qt" / "audit"
DEFAULT_JSON = AUDIT_SUBDIR / "qt_ui_audit.json"
PAGE_KEYS = ["artists", "following", "crawler", "eagle", "settings"]
MIN_BUTTON_CONTRAST = 4.5


# ---------------------------------------------------------------------------
# contrast measurement
# ---------------------------------------------------------------------------
def _linear(channel: int) -> float:
    c = max(0, min(255, int(channel))) / 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _rel_lum(rgb: tuple[int, int, int]) -> float:
    r, g, b = rgb
    return 0.2126 * _linear(r) + 0.7152 * _linear(g) + 0.0722 * _linear(b)


def _contrast(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    la, lb = _rel_lum(a), _rel_lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def _hex(rgb: tuple[int, int, int]) -> str:
    return "#%02x%02x%02x" % rgb


def _image_stats(qimg: QImage) -> dict:
    """Estimate the rendered text colour and background colour of a widget crop.

    Ignores the outer 4-5 px (rounded corners + border), counts the most common
    colour as background, then picks the strongest colour with enough pixels
    (>= 0.6% of the interior) as text.  For gradient/flat fills this is a good
    approximation of the actual QSS colour pair.
    """
    if qimg.isNull() or qimg.width() < 8 or qimg.height() < 8:
        return {}
    crop = qimg.convertToFormat(QImage.Format_RGB32)
    w, h = crop.width(), crop.height()
    ix = min(6, max(1, w // 8))
    iy = min(4, max(1, h // 6))
    counts: dict[tuple[int, int, int], int] = {}
    total = 0
    for y in range(iy, h - iy):
        for x in range(ix, w - ix):
            c = crop.pixel(x, y)
            rgb = ((c >> 16) & 255, (c >> 8) & 255, c & 255)
            counts[rgb] = counts.get(rgb, 0) + 1
            total += 1
    if not counts or total <= 0:
        return {}
    bg, bg_n = max(counts.items(), key=lambda kv: kv[1])
    thr = max(2, int(total * 0.0015))
    best = None
    best_ratio = 0.0
    for rgb, n in counts.items():
        if n < thr:
            continue
        ratio = _contrast(bg, rgb)
        if ratio > best_ratio:
            best_ratio, best = ratio, rgb
    if best is None:
        return {"bg": _hex(bg), "bg_pixels": bg_n, "total": total}
    return {
        "bg": _hex(bg),
        "fg": _hex(best),
        "contrast": round(best_ratio, 2),
        "bg_pixels": bg_n,
        "total": total,
    }


def _button_stats(container, screenshot: QImage) -> list[dict]:
    """Measure every fully visible QPushButton in `container`'s screenshot."""
    out = []
    c_rect = container.rect()
    for b in container.findChildren(QPushButton):
        try:
            if not b.isVisible() or b.width() < 10 or b.height() < 10:
                continue
            region = b.visibleRegion().boundingRect()
            if region.width() < b.width() * 0.85 or region.height() < b.height() * 0.85:
                continue
            tl = b.mapTo(container, QPoint(0, 0))
            rect = QRect(tl, b.size())
            inter = rect.intersected(c_rect)
            if inter.width() < 10 or inter.height() < 10:
                continue
            crop = screenshot.copy(inter)
            stats = _image_stats(crop)
            text = (b.text() or "").replace("\n", " ").strip()
            role = b.property("role") or ""
            entry = {
                "object": b.objectName(),
                "text": text[:28],
                "role": str(role),
                "enabled": bool(b.isEnabled()),
                "width": b.width(),
                "height": b.height(),
                "x": tl.x(),
                "y": tl.y(),
                "clipped": inter != rect,
            }
            entry.update(stats)
            if entry.get("contrast") is not None:
                if not entry["enabled"]:
                    entry["verdict"] = "disabled-exempt"
                elif entry["contrast"] >= MIN_BUTTON_CONTRAST:
                    entry["verdict"] = "ok"
                elif entry["contrast"] >= 3.0:
                    entry["verdict"] = "warn-low"
                else:
                    entry["verdict"] = "fail-low"
            else:
                entry["verdict"] = "unmeasured"
            out.append(entry)
        except Exception as exc:  # noqa: BLE001
            out.append({"object": b.objectName(), "text": (b.text() or "")[:28], "error": repr(exc)})
    return out


def walk_all(obj):
    """Yield every dict nested in a report (for summary counts)."""
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from walk_all(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from walk_all(v)


# ---------------------------------------------------------------------------
# audit runner
# ---------------------------------------------------------------------------
class Audit:
    def __init__(self, base_url: str, out_dir: Path, pages: list[str], with_modals: bool):
        self.base_url = base_url
        self.out_dir = out_dir
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.pages = pages
        self.with_modals = with_modals
        self.errors: list[str] = []
        self.page_logs: list[dict] = []
        self.report: dict = {
            "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "base_url": base_url,
            "platform": os.environ.get("QT_QPA_PLATFORM", ""),
            "threshold": MIN_BUTTON_CONTRAST,
            "pages": [],
            "modals": {},
            "interactions": {},
            "errors": self.errors,
        }
        self.app = QApplication.instance() or QApplication(sys.argv[:1])
        apply_app_theme(self.app)
        self.win = MainWindow(api=ApiClient(base_url), data_dir=ROOT / "data")
        self.win.resize(1440, 900)
        self.win.show()
        self._orig_excepthook = sys.excepthook
        sys.excepthook = self._excepthook

    def _excepthook(self, exc_type, exc, tb):
        msg = "".join(traceback.format_exception(exc_type, exc, tb))
        self.errors.append(msg.strip().splitlines()[-1])
        self._orig_excepthook(exc_type, exc, tb)

    def log(self, *args):
        print(*args, flush=True)

    def wait(self, ms: int):
        from PyQt5.QtCore import QEventLoop

        loop = QEventLoop()
        QTimer.singleShot(int(ms), loop.quit)
        loop.exec_()

    def _save_page(self, key: str, suffix: str = "") -> tuple[str, QImage]:
        name = f"audit_{key}{suffix}.png"
        path = self.out_dir / name
        pix = self.win.grab()
        pix.save(str(path))
        return name, pix.toImage()

    def _page_state(self, key: str, page) -> dict:
        info: dict = {"key": key, "class": type(page).__name__, "title": self.win.windowTitle()}
        for a in ["_error", "_load_error", "_loading", "_status", "_selected_id"]:
            if hasattr(page, a):
                v = getattr(page, a)
                if isinstance(v, (str, int, float, bool, type(None))):
                    info[a.lstrip("_")] = v
        if hasattr(self.win, "status_pill"):
            info["status_pill"] = self.win.status_pill.text()
        return info

    # ---- pages -----------------------------------------------------------
    def audit_pages(self):
        for key in self.pages:
            t0 = time.time()
            self.win.goto(key)
            self.wait(3300)
            page = self.win.current_page()
            name, img = self._save_page(key)
            state = self._page_state(key, page)
            state["wait_s"] = round(time.time() - t0, 2)
            rel = (self.out_dir / name).resolve().relative_to(ROOT).as_posix()
            state["screenshot"] = rel
            state["buttons"] = _button_stats(self.win, img)
            self.report["pages"].append(state)
            low = [b for b in state["buttons"] if b.get("verdict") in ("warn-low", "fail-low")]
            self.log(f"\n== PAGE {key} ({state['class']})  screenshot={rel}  buttons={len(state['buttons'])}  low={len(low)}")
            for b in state["buttons"]:
                self.log(
                    "   %-8s %-22s %-22s %-8s %-4s %4dx%-3d bg=%s fg=%s contrast=%s"
                    % (
                        b.get("verdict", "?"),
                        b.get("object", "")[:22] or "(anon)",
                        repr(b.get("text", ""))[:22],
                        ("role=" + b.get("role", "")) if b.get("role") else "",
                        "on" if b.get("enabled") else "off",
                        b.get("width", 0),
                        b.get("height", 0),
                        b.get("bg", "?"),
                        b.get("fg", "?"),
                        b.get("contrast", "?"),
                    )
                )
            # 额外滚动到页面底部（设置 4 卡、Eagle 列表、关注列表分页等）再采样一次
            if key in ("settings", "eagle", "following"):
                try:
                    areas = [a for a in page.findChildren(QScrollArea)
                             if a.isVisible() and a.verticalScrollBar().maximum() > 0]
                    if areas:
                        area = max(areas, key=lambda a: a.verticalScrollBar().maximum())
                        area.verticalScrollBar().setValue(area.verticalScrollBar().maximum())
                        self.wait(750)
                        bname, bimg = self._save_page(key, "_bottom")
                        brel = (self.out_dir / bname).resolve().relative_to(ROOT).as_posix()
                        bstate = {
                            "screenshot": brel,
                            "scroll_max": area.verticalScrollBar().maximum(),
                            "buttons": _button_stats(self.win, bimg),
                        }
                        state["bottom"] = bstate
                        blow = [b for b in bstate["buttons"] if b.get("verdict") in ("warn-low", "fail-low")]
                        self.log(f"   -- BOTTOM {key}: screenshot={brel} buttons={len(bstate['buttons'])} low={len(blow)}")
                        for b in bstate["buttons"]:
                            self.log("      %-8s %-22s %-20s %-4s contrast=%s bg=%s fg=%s" % (
                                b.get("verdict"), b.get("object") or "(anon)", repr(b.get("text", ""))[:20],
                                "on" if b.get("enabled") else "off", b.get("contrast"), b.get("bg"), b.get("fg")))
                except Exception:
                    self.errors.append(f"bottom scroll {key}: " + traceback.format_exc().splitlines()[-1])

    # ---- modals (real read-only) ---------------------------------------
    def audit_modals(self):
        self.win.goto("artists")
        self.wait(4500)
        self._audit_artist_detail()
        self._audit_crawler_viewer()

    def _audit_artist_detail(self):
        state = {"done": False}
        result = {"screenshots": []}

        def finish_detail():
            if not state["done"]:
                state["done"] = True
                self._detail_finish()

        def open_detail():
            try:
                QTimer.singleShot(2700, _cb(capture_detail))
                self.win.show_artist("pixiv_31874437")
            except Exception:
                self.errors.append("show_artist: " + traceback.format_exc().splitlines()[-1])
            finally:
                state["done"] = True

        def capture_detail():
            d = QApplication.activeModalWidget()
            if d is None or not d.__class__.__name__ == "ArtistDetailDialog":
                self.errors.append("artist detail: activeModalWidget is %r" % type(d).__name__)
                self._detail_finish()
                return
            d.resize(1440, 900)
            self.app.processEvents()
            self.wait(300)
            pix = d.grab()
            path = self.out_dir / "audit_artist_detail_1440.png"
            pix.save(str(path))
            result["screenshot"] = (self.out_dir / "audit_artist_detail_1440.png").resolve().relative_to(ROOT).as_posix()
            result["size"] = [d.size().width(), d.size().height()]
            result["detail_loaded"] = bool(getattr(d, "_detail_loaded", False))
            result["detail_error"] = str(getattr(d, "_detail_error", ""))
            result["rep_works"] = len(getattr(d, "_rep_works", []))
            result["works"] = len(getattr(d, "_works", []))
            result["targets"] = list(getattr(d, "_target_rows", {}).keys())
            result["scroll_max"] = {
                n: getattr(d, n).verticalScrollBar().maximum()
                for n in ("left_scroll", "mid_scroll", "right_scroll")
                if hasattr(d, n)
            }
            result["buttons"] = _button_stats(d, pix.toImage())
            # open the representative viewer through the dialog's own handler
            QTimer.singleShot(1800, _cb(capture_rep_viewer))
            d._open_rep(0)
            QTimer.singleShot(450, _cb(d.reject))

        def capture_rep_viewer():
            v = QApplication.activeModalWidget()
            if v is None or not v.__class__.__name__ == "ImageViewerDialog":
                self.errors.append("rep viewer: activeModalWidget is %r" % type(v).__name__)
                return
            self.wait(700)
            pix = v.grab()
            path = self.out_dir / "audit_image_viewer_rep.png"
            pix.save(str(path))
            info = {
                "screenshot": (self.out_dir / "audit_image_viewer_rep.png").resolve().relative_to(ROOT).as_posix(),
                "size": [v.size().width(), v.size().height()],
                "items": len(getattr(v, "_items", [])),
                "index": getattr(v, "_index", None),
                "thumbs": v.thumbnail_count() if hasattr(v, "thumbnail_count") else None,
                "loaded_thumbs": v.loaded_thumbnail_count() if hasattr(v, "loaded_thumbnail_count") else None,
            }
            if getattr(v, "_title_label", None) is not None:
                info["title"] = v._title_label.text()[:80]
            info["buttons"] = _button_stats(v, pix.toImage())
            self.report["modals"]["image_viewer_rep"] = info
            self.report["interactions"]["artist_detail_rep_viewer"] = "opened"
            self.log("\n== VIEWER(rep) size=%s items=%s index=%s thumbs=%s" % (info["size"], info["items"], info["index"], info["thumbs"]))
            for b in info["buttons"]:
                self.log("   %-8s %-20s %-18s contrast=%s bg=%s fg=%s" % (b.get("verdict"), b.get("object"), repr(b.get("text", ""))[:18], b.get("contrast"), b.get("bg"), b.get("fg")))
            v.reject()

        def _cb(fn):
            def wrapper():
                try:
                    fn()
                except Exception:
                    self.errors.append("callback: " + traceback.format_exc().splitlines()[-1])
                    traceback.print_exc()
            return wrapper

        self.log("\n== ARTIST DETAIL ==")
        QTimer.singleShot(0, _cb(open_detail))
        # 阻塞等待模态弹窗与代表作查看器完整闭合；嵌套事件循环里 timer 照常运行。
        t0 = time.time()
        while not state["done"] and time.time() - t0 < 18:
            self.wait(100)
        self.wait(400)
        self.report["modals"]["artist_detail"] = result
        if result:
            self.log("   detail loaded=%s error=%r reps=%s works=%s targets=%s scroll=%s" % (
                result.get("detail_loaded"), result.get("detail_error"), result.get("rep_works"),
                result.get("works"), result.get("targets"), result.get("scroll_max")))
            for b in result.get("buttons", []):
                self.log("   %-8s %-22s %-22s %-8s %-4s contrast=%s bg=%s fg=%s" % (
                    b.get("verdict"), b.get("object") or "(anon)", repr(b.get("text", ""))[:22],
                    ("role=" + b.get("role", "")) if b.get("role") else "",
                    "on" if b.get("enabled") else "off", b.get("contrast"), b.get("bg"), b.get("fg")))

    def _audit_crawler_viewer(self):
        self.win.goto("crawler")
        self.wait(4300)
        page = self.win.current_page()
        result = {}
        try:
            btn = page.findChild(QPushButton, "crawlerViewWorksBtn")
            self.log("\n== CRAWLER WORKS ==")
            btn.click()
            self.wait(4300)
            name, pix = self._save_page("crawler", "_works")
            result["works_screenshot"] = (self.out_dir / name).resolve().relative_to(ROOT).as_posix()
            result["display_open"] = bool(getattr(page, "_works_display_open", False))
            result["works_loaded"] = not bool(getattr(page, "_works_loading", True))
            result["works_error"] = str(getattr(page, "_works_error", ""))
            result["works_items"] = len(getattr(page, "_works_items", []))
            result["buttons"] = _button_stats(self.win, pix)
            self.report["interactions"]["crawler_works_view"] = "opened"
            self.log("   works display_open=%s loading=%s error=%r items=%s screenshot=%s" % (
                result["display_open"], not result["works_loaded"], result["works_error"], result["works_items"], name))
            for b in result["buttons"]:
                self.log("   %-8s %-22s %-20s %-4s contrast=%s bg=%s fg=%s" % (
                    b.get("verdict"), b.get("object") or "(anon)", repr(b.get("text", ""))[:20], "on" if b.get("enabled") else "off", b.get("contrast"), b.get("bg"), b.get("fg")))
        except Exception:
            self.errors.append("crawler works: " + traceback.format_exc().splitlines()[-1])
            traceback.print_exc()
        self.report["modals"]["crawler_works"] = result
        # open crawler viewer via page's handler (nested modal)
        vres = {}

        def cap_viewer():
            try:
                v = QApplication.activeModalWidget()
                if v is None or v.__class__.__name__ != "ImageViewerDialog":
                    self.errors.append("crawler viewer: activeModalWidget is %r" % type(v).__name__)
                    return
                self.wait(700)
                pix = v.grab()
                path = self.out_dir / "audit_image_viewer_crawler.png"
                pix.save(str(path))
                vres.update({
                    "screenshot": (self.out_dir / "audit_image_viewer_crawler.png").resolve().relative_to(ROOT).as_posix(),
                    "size": [v.size().width(), v.size().height()],
                    "items": len(getattr(v, "_items", [])),
                    "index": getattr(v, "_index", None),
                    "thumbs": v.thumbnail_count() if hasattr(v, "thumbnail_count") else None,
                    "loaded_thumbs": v.loaded_thumbnail_count() if hasattr(v, "loaded_thumbnail_count") else None,
                })
                if getattr(v, "_title_label", None) is not None:
                    vres["title"] = v._title_label.text()[:80]
                vres["buttons"] = _button_stats(v, pix.toImage())
                self.log("   viewer items=%s index=%s thumbs=%s loaded=%s title=%r" % (
                    vres["items"], vres["index"], vres["thumbs"], vres["loaded_thumbs"], vres.get("title")))
                v.reject()
            except Exception:
                self.errors.append("crawler viewer callback: " + traceback.format_exc().splitlines()[-1])
                traceback.print_exc()

        try:
            if result.get("display_open") and result.get("works_items"):
                QTimer.singleShot(2200, cap_viewer)
                page._open_work_at(0)
                self.report["interactions"]["crawler_work_viewer"] = "opened" if vres else "failed"
        except Exception:
            self.errors.append("crawler viewer: " + traceback.format_exc().splitlines()[-1])
            traceback.print_exc()
        self.wait(600)
        if vres:
            self.report["modals"]["image_viewer_crawler"] = vres

    # ---- run -------------------------------------------------------------
    def run(self):
        try:
            QTimer.singleShot(900, self._start)
            QTimer.singleShot(85000, lambda: (self.errors.append("audit timeout"), self.app.quit()))
            self.app.exec_()
        finally:
            sys.excepthook = self._orig_excepthook
        self._finalize()

    def _start(self):
        try:
            self.audit_pages()
            if self.with_modals:
                self.audit_modals()
        except Exception:
            self.errors.append("run: " + traceback.format_exc().splitlines()[-1])
            traceback.print_exc()
        finally:
            self.app.quit()

    def _finalize(self):
        def walk(obj):
            found = []
            if isinstance(obj, dict):
                if obj.get("verdict") in ("warn-low", "fail-low"):
                    found.append(obj)
                for v in obj.values():
                    found.extend(walk(v))
            elif isinstance(obj, list):
                for v in obj:
                    found.extend(walk(v))
            return found

        low = walk(self.report["pages"]) + walk(self.report.get("modals", {}))
        disabled = [b for b in walk_all(self.report) if isinstance(b, dict) and b.get("verdict") == "disabled-exempt"]
        measured = [b for b in walk_all(self.report) if isinstance(b, dict) and b.get("contrast") is not None]
        self.report["summary"] = {
            "pages_audited": len(self.report["pages"]),
            "buttons_measured": len(measured),
            "low_contrast_buttons": len(low),
            "disabled_buttons": len(disabled),
            "errors": len(self.errors),
            "interactions": self.report["interactions"],
        }
        self.report["low_contrast"] = low
        self.log("\n== SUMMARY ==")
        self.log(json.dumps(self.report["summary"], ensure_ascii=False, indent=2))
        if low:
            self.log("LOW CONTRAST BUTTONS:")
            for b in low:
                self.log("   %s" % json.dumps(b, ensure_ascii=False))
        if self.errors:
            self.log("ERRORS:")
            for e in self.errors:
                self.log("   " + e)


def _cb(fn, errors):
    def wrapper():
        try:
            fn()
        except Exception:
            errors.append(traceback.format_exc().splitlines()[-1])
            traceback.print_exc()
    return wrapper


def main(argv=None):
    ap = argparse.ArgumentParser(description="Qt 全页样式对比度审计（只读）")
    ap.add_argument("--base-url", default="http://127.0.0.1:8788")
    ap.add_argument("--pages", default=",".join(PAGE_KEYS), help="逗号分隔: " + ",".join(PAGE_KEYS))
    ap.add_argument("--out-dir", default=str(AUDIT_SUBDIR))
    ap.add_argument("--json", default=str(DEFAULT_JSON))
    ap.add_argument("--no-modals", action="store_true")
    args = ap.parse_args(argv)
    pages = [p.strip() for p in args.pages.split(",") if p.strip() and p.strip() in PAGE_KEYS]
    if not pages:
        ap.error("no valid pages")
    out_dir = Path(args.out_dir)
    audit = Audit(args.base_url, out_dir, pages, not args.no_modals)
    audit.run()
    json_path = Path(args.json)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(audit.report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("REPORT_JSON:", json_path, flush=True)
    return 0 if not audit.errors else 2


if __name__ == "__main__":
    sys.exit(main())
