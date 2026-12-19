# -*- coding: utf-8 -*-
"""Task-47 offscreen tests: artists-page cover-size slider + cover_works 3×2 covers.

Covers:
  1. QSlider 「封面大小」70–150%: objectName / initial value / percentage label /
     live geometry change (cols, card_w, card_h, cover_h) at 1440 and 2560 /
     no horizontal overflow / scroll anchor preservation while zooming /
     filter stays applied while zooming / view dropdown (compact/standard/large)
     and slider do not reset each other / QSettings persistence / reset.
  2. cover_works: 6, 2, 0-with-reps-fallback, no-crawler fallback, empty; pixel
     assertions of the 3×2 painted cover; refresh after crawler updates covers.
  3. Screenshots under app/screenshots/qt/round30/task47_*.png.

Fake in-memory API + ColorImages only. Never touches real data, Eagle or 8788.

Run from repo root:
    QT_QPA_PLATFORM=offscreen QT_QPA_FONTDIR=C:/Windows/Fonts \
        python -X utf8 tools/test_qt_grid_zoom.py
"""
from __future__ import annotations

import os
import sys
import traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
TOOLS = Path(__file__).resolve().parent
for p in (str(ROOT), str(TOOLS)):
    if p not in sys.path:
        sys.path.insert(0, p)

from PyQt5.QtCore import QPoint, QRect, QSettings, Qt
from PyQt5.QtGui import QColor, QPainter, QPixmap
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import (
    QAbstractItemView, QApplication, QFrame, QLabel, QSlider, QStyle,
    QStyleOptionViewItem, QPushButton,
)

from test_qt_artist_dialog import Check
from test_qt_folder_delete import DeleteFakeAPI
from test_qt_folder_tree_new_round import _make_app
from test_qt_taxonomy import FakeTaxShell, pump

from qt_app.pages.artists_page import (
    ArtistsPage, ZOOM_DEFAULT, ZOOM_MAX, ZOOM_MIN, VIEW_OPTIONS,
)
from qt_app.widgets.artist_grid import ArtistGrid, card_cover_items

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

SHOT_DIR = ROOT / "app" / "screenshots" / "qt" / "round30"
SHOT_DIR.mkdir(parents=True, exist_ok=True)

# QSettings("ArtistCollector", "QtApp") is backed by the Windows registry here
# (Qt's setDefaultFormat does not redirect the two-argument constructor).  The
# real preference store is therefore snapshotted in main() before the test
# clears only the zoom key, and restored verbatim in finally.
def _snapshot_settings() -> dict:
    s = QSettings("ArtistCollector", "QtApp")
    return {k: s.value(k) for k in s.allKeys()}


def _restore_settings(snapshot: dict) -> None:
    s = QSettings("ArtistCollector", "QtApp")
    for key in list(s.allKeys()):
        if key not in snapshot:
            s.remove(key)
    for key, value in snapshot.items():
        s.setValue(key, value)
    s.sync()


COVER_COLORS = ["#e6194b", "#3cb44b", "#ffe119", "#4363d8", "#f58231", "#911eb4"]
REP_COLORS = ["#00ffff", "#ff00ff", "#00ff00", "#ff8800", "#aa00ff", "#00aa88"]
PLACEHOLDER_COLOR = "#20242b"
Z_PALETTES = [
    ["#e6194b", "#3cb44b", "#ffe119", "#4363d8", "#f58231", "#911eb4"],
    ["#46f0f0", "#f032e6", "#bcf60c", "#fabebe", "#008080", "#e6beff"],
    ["#9a6324", "#fffac8", "#800000", "#aaffc3", "#808000", "#ffd8b1"],
    ["#4363d8", "#f58231", "#3cb44b", "#911eb4", "#ffe119", "#e6194b"],
    ["#008080", "#f032e6", "#ffd8b1", "#46f0f0", "#9a6324", "#bcf60c"],
]


def _work(ref: str) -> dict:
    return {"image": ref, "thumb": ref, "url": "https://example.invalid/w/" + ref[1:],
            "title": "fixture"}


def _works(colors) -> list[dict]:
    return [_work(c) for c in colors]


def _base_artist(aid: str, name: str, folder_id: str = "", cover=None,
                 reps=None, omit_cover: bool = False) -> dict:
    a = {
        "id": aid, "name": name, "platform": "pixiv", "main_tag": "插画师",
        "sub_tags": [], "style_tags": [], "folder_id": folder_id, "avatar": "",
        "work_count": 6, "preview_count": 0, "crawler_active": True,
        "crawler_count": 6, "is_favorite": False, "is_pinned": False,
        "stats": {"followers": 100, "works": 6},
        "representative_works": _works(reps or []),
    }
    if not omit_cover:
        a["cover_works"] = _works(cover or [])
    return a


def _cover_artists() -> list[dict]:
    out: list[dict] = []
    out.append(_base_artist("z00", "封面样例 6张", "f_custom_root",
                            cover=COVER_COLORS, reps=REP_COLORS))
    out.append(_base_artist("z01", "封面样例 2张", "f_child",
                            cover=COVER_COLORS[:2], reps=REP_COLORS))
    out.append(_base_artist("z02", "封面样例 无爬虫", "f_grand",
                            cover=[], reps=REP_COLORS))
    out.append(_base_artist("z03", "封面样例 空档案", "f_sibling",
                            cover=[], reps=[]))
    folders = ["f_custom_root", "f_child", "f_grand", "f_sibling", "f_root_artist", ""]
    for i in range(28):
        n = i + 1
        palette = Z_PALETTES[i % len(Z_PALETTES)]
        reps = Z_PALETTES[(i + 1) % len(Z_PALETTES)]
        if i % 5 == 0:
            out.append(_base_artist(f"z{n + 4:02d}", f"缩放画师 {n:02d}", folders[i % len(folders)],
                                    cover=[], reps=reps))
        elif i % 5 == 1:
            out.append(_base_artist(f"z{n + 4:02d}", f"缩放画师 {n:02d}", folders[i % len(folders)],
                                    cover=palette[:2], reps=reps))
        elif i % 5 == 2:
            out.append(_base_artist(f"z{n + 4:02d}", f"缩放画师 {n:02d}", folders[i % len(folders)],
                                    cover=[], reps=[]))
        else:
            out.append(_base_artist(f"z{n + 4:02d}", f"缩放画师 {n:02d}", folders[i % len(folders)],
                                    cover=palette, reps=reps))
    return out


class ZoomFakeAPI(DeleteFakeAPI):
    def __init__(self, page_size: int = 200):
        super().__init__(page_size=page_size)
        self.artist_list = _cover_artists()


class ColorImages:
    """ImageStore stand-in: refs are CSS colors, placeholder is a quiet dark panel."""

    def placeholder(self, w, h, kind=None):
        w, h = max(1, int(w)), max(1, int(h))
        pm = QPixmap(w, h)
        pm.fill(QColor(PLACEHOLDER_COLOR))
        return pm

    def pixmap(self, ref, w, h, callback=None, owner=None):
        text = str(ref or "").strip()
        if not text:
            if callable(callback):
                callback(None)
            return None
        color = QColor(text)
        if not color.isValid():
            if callable(callback):
                callback(None)
            return None
        pm = QPixmap(max(1, int(w)), max(1, int(h)))
        pm.fill(color)
        return pm


class ZoomShell(FakeTaxShell):
    def __init__(self, api):
        super().__init__(api)
        self.images = ColorImages()


def _make_zoom_page(api, width=1440, height=900):
    shell = ZoomShell(api)
    page = ArtistsPage(shell)
    page.resize(width, height)
    page.show()
    page.on_show()
    pump(shell, page, ms=25, rounds=12)
    return page, shell


def _close_page(page):
    try:
        page.close()
    except Exception:
        pass
    QTest.qWait(10)
    app = QApplication.instance()
    if app is not None:
        app.processEvents()


def _cover_centers(grid: ArtistGrid):
    pad, gap = 3, 3
    cell_w = (grid.card_w - 2 * pad - 2 * gap) / 3.0
    cell_h = (grid.cover_h - 2 * pad - gap) / 2.0
    centers = []
    for i in range(6):
        col, rr = i % 3, i // 3
        x = int(round(pad + col * (cell_w + gap) + cell_w / 2.0))
        y = int(round(pad + rr * (cell_h + gap) + cell_h / 2.0))
        centers.append((x, y))
    return centers


def _paint_cover(grid: ArtistGrid, artist: dict):
    grid.set_artists([artist])
    grid._recalc_layout()
    pm = QPixmap(grid.card_w, grid.card_h)
    pm.fill(QColor("#000000"))
    p = QPainter(pm)
    try:
        opt = QStyleOptionViewItem()
        opt.rect = QRect(0, 0, grid.card_w, grid.card_h)
        opt.state = QStyle.State_Enabled
        grid._delegate.paint(p, opt, grid._model.index(0, 0))
    finally:
        p.end()
    return pm


def _sample_grid(grid: ArtistGrid, artist: dict) -> list[str]:
    pm = _paint_cover(grid, artist)
    img = pm.toImage()
    return [img.pixelColor(x, y).name() for x, y in _cover_centers(grid)]


def _metrics(page: ArtistsPage) -> dict:
    g = page.grid
    return {
        "cols": g._cols, "card_w": g.card_w, "card_h": g.card_h, "cover_h": g.cover_h,
        "cell_w": g.cell_w, "cell_h": g.cell_h, "vp_w": g.viewport().width(),
        "vp_h": g.viewport().height(), "card_min": g._card_min, "card_max": g._card_max,
        "rows": (g._model.rowCount() + max(1, g._cols) - 1) // max(1, g._cols),
    }


def _check_no_h_overflow(chk: Check, tag: str, page: ArtistsPage) -> None:
    g = page.grid
    m = _metrics(page)
    chk.ok(f"{tag}: grid has no horizontal scrollbar", not g.horizontalScrollBar().isVisible(),
           "scrollbar visible")
    chk.ok(f"{tag}: columns fit viewport ({m['cols']}x{m['cell_w']} <= {m['vp_w']})",
           m["cols"] * m["cell_w"] <= m["vp_w"] + 1,
           f"cols={m['cols']} cell_w={m['cell_w']} vp_w={m['vp_w']}")
    last_row = max(0, m["rows"] - 1)
    idx = g._model.index(last_row * m["cols"], 0) if g._model.rowCount() else None
    if idx is not None and idx.isValid():
        r = g.visualRect(idx)
        chk.ok(f"{tag}: last-row card stays within viewport width (right={r.right()} <= {m['vp_w']})",
               r.right() <= m["vp_w"] + 1, f"rect={r}")
    # The zoom strip and its controls must stay inside the page.
    bar = page.findChild(QFrame, "artistCoverZoomBar")
    slider = page.findChild(QSlider, "artistCoverZoom")
    if bar is not None:
        chk.ok(f"{tag}: zoom bar visible & fits page width",
               bar.isVisible() and bar.width() <= page.width() - 8,
               f"bar={bar.geometry()} page_w={page.width()}")
    if slider is not None:
        chk.ok(f"{tag}: zoom slider visible & has room ({slider.width()}px)",
               slider.isVisible() and slider.width() >= 180, f"slider={slider.geometry()}")


def main() -> int:
    app = _make_app()
    chk = Check()
    settings = QSettings("ArtistCollector", "QtApp")
    original_settings = _snapshot_settings()
    settings.remove("artists/coverZoom")
    settings.sync()
    pages: list[ArtistsPage] = []

    try:
        # ==================================================================
        # 1. Pure cover_works selection helper
        # ==================================================================
        six = _works(COVER_COLORS)
        reps = _works(REP_COLORS)
        chk.eq("cover_works 6 张 -> 全部采用", [w["image"] for w in card_cover_items({"cover_works": six, "representative_works": reps})], COVER_COLORS)
        chk.eq("cover_works 2 张 -> 只取 2 张，不补齐/不拉伸",
               [w["image"] for w in card_cover_items({"cover_works": six[:2], "representative_works": reps})], COVER_COLORS[:2])
        chk.eq("cover_works 为 [] -> 回退代表作",
               [w["image"] for w in card_cover_items({"cover_works": [], "representative_works": reps})], REP_COLORS)
        chk.eq("无 cover_works 字段 -> 回退代表作",
               [w["image"] for w in card_cover_items({"representative_works": reps})], REP_COLORS)
        chk.eq("cover_works 与代表作都空 -> []",
               card_cover_items({"cover_works": [], "representative_works": []}), [])
        chk.eq("cover_works 超过 6 张 -> 只取前 6",
               len(card_cover_items({"cover_works": _works(COVER_COLORS + REP_COLORS)})), 6)
        chk.eq("兼容字符串封面项", [w["image"] for w in card_cover_items({"cover_works": [" #112233 ", ""]})], ["#112233"])
        chk.eq("thumb 回退封面 image", [w["image"] for w in card_cover_items({"cover_works": [{"thumb": "#445566"}]})], ["#445566"])
        chk.eq("ignore invalid cover entries then fallback", [w["image"] for w in card_cover_items({"cover_works": [{"image": "  "}], "representative_works": reps[:2]})], REP_COLORS[:2])

        # ==================================================================
        # 2. Direct delegate paint: 3×2 covers, 6/2/0/fallback pixels
        # ==================================================================
        grid = ArtistGrid(ColorImages())
        grid.resize(1000, 700)
        grid.set_card_scale(228, 340)
        grid._recalc_layout()
        centers = _cover_centers(grid)
        chk.eq("direct grid: 3×2 cell centers", len(centers), 6)

        c6 = _sample_grid(grid, _base_artist("p6", "6 张爬虫", cover=COVER_COLORS, reps=REP_COLORS))
        chk.eq("6 张 cover_works: 六格全部为新封面且顺序一致", c6, COVER_COLORS)
        chk.ok("6 张 cover_works: 未用代表作图占位", not any(c in REP_COLORS for c in c6), c6)

        c2 = _sample_grid(grid, _base_artist("p2", "2 张爬虫", cover=COVER_COLORS[:2], reps=REP_COLORS))
        chk.eq("2 张 cover_works: 前两格为新封面", c2[:2], COVER_COLORS[:2])
        chk.ok("2 张 cover_works: 后四格为占位、不拉伸重复、不画代表作",
               all(c not in COVER_COLORS and c not in REP_COLORS for c in c2[2:]), c2)
        chk.ok("2 张 cover_works: 后四格均为同一中性占位", len(set(c2[2:])) == 1, c2[2:])

        c0 = _sample_grid(grid, _base_artist("p0", "0 张爬虫", cover=[], reps=REP_COLORS))
        chk.eq("cover_works=[]: 回退代表作六格", c0, REP_COLORS)
        chk.ok("cover_works=[]: 没有用空封面占位覆盖代表作", all(c not in (PLACEHOLDER_COLOR,) for c in c0), c0)

        c_no = _sample_grid(grid, _base_artist("pno", "无字段", cover=[], reps=REP_COLORS[:2], omit_cover=True))
        chk.eq("无 cover_works 字段: 回退代表作前两格", c_no[:2], REP_COLORS[:2])
        chk.ok("无 cover_works 字段: 其余四格为占位", all(c not in REP_COLORS for c in c_no[2:]), c_no)

        c_empty = _sample_grid(grid, _base_artist("pe", "空档案", cover=[], reps=[]))
        chk.ok("无爬虫且无代表作: 六格全部占位", len(set(c_empty)) == 1 and c_empty[0] not in COVER_COLORS + REP_COLORS, c_empty)

        # Refresh: new cover_works arrive after crawler finished -> repaint picks them up.
        c_before = _sample_grid(grid, _base_artist("pr", "刷新前", cover=[], reps=REP_COLORS))
        chk.eq("刷新前: 无爬虫回退代表作", c_before, REP_COLORS)
        new_palette = Z_PALETTES[1]
        c_after = _sample_grid(grid, _base_artist("pr", "刷新前", cover=new_palette, reps=REP_COLORS))
        chk.eq("刷新后: 爬虫新封面立即替换旧代表作", c_after, new_palette)
        c_refreshed = _sample_grid(grid, _base_artist("pr", "刷新前", cover=new_palette[:4], reps=REP_COLORS))
        chk.eq("刷新后 4 张: 前四格新封面", c_refreshed[:4], new_palette[:4])
        chk.ok("刷新后 4 张: 后两格留空占位", all(c not in new_palette + REP_COLORS for c in c_refreshed[4:]), c_refreshed)
        # 刷新后再次为空：回退 3 张代表作；缺格占位为略带高光的底色，不能精确比
        # 较 PLACEHOLDER_COLOR，而是断言后三格不含代表作颜色。
        c_back = _sample_grid(grid, _base_artist("pr", "刷新前", cover=[], reps=REP_COLORS[:3]))
        chk.eq("刷新后再次为空: 前三格回到代表作回退", c_back[:3], REP_COLORS[:3])
        tail = c_back[3:]
        chk.ok("回退 3 张代表作: 后三格非代表作颜色", all(c not in REP_COLORS for c in tail), tail)

        # ==================================================================
        # 3. 1440 page: slider controls / live geometry / view combo / filter
        # ==================================================================
        api = ZoomFakeAPI()
        page, shell = _make_zoom_page(api, 1440, 900)
        pages.append(page)
        page.grab().save(str(SHOT_DIR / "task47_grid_zoom_1440_100.png"))
        slider = page.findChild(QSlider, "artistCoverZoom")
        bar = page.findChild(QFrame, "artistCoverZoomBar")
        value_label = page.findChild(QLabel, "artistCoverZoomValue")
        reset_btn = page.findChild(QPushButton, "artistCoverZoomReset")
        chk.ok("1440: cover zoom bar exists & visible", bar is not None and bar.isVisible())
        chk.ok("1440: QSlider#artistCoverZoom exists & visible", slider is not None and slider.isVisible())
        chk.ok("1440: percentage label + reset button exist",
               value_label is not None and reset_btn is not None and reset_btn.isVisible())
        chk.ok("slider is horizontal", slider.orientation() == Qt.Horizontal)
        chk.eq("slider minimum", slider.minimum(), ZOOM_MIN)
        chk.eq("slider maximum", slider.maximum(), ZOOM_MAX)
        chk.eq("slider initial value", slider.value(), ZOOM_DEFAULT)
        chk.eq("page initial zoom", page._card_zoom, 100)
        chk.eq("value label initial text", value_label.text(), "100%")
        chk.eq("page loaded all fixture artists", len(page._artists), 32)
        chk.eq("grid initial model count", page.grid._model.rowCount(), 32)
        chk.contains("initial count label", page._count_label.text(), "共 32 位画师")
        _check_no_h_overflow(chk, "1440@100%", page)
        m100 = _metrics(page)
        chk.ok("1440@100%: multiple columns", m100["cols"] >= 2, m100)
        chk.ok("1440@100%: standard card height > cover height", m100["card_h"] > m100["cover_h"] > 100, m100)
        pre_scroll = page.grid.indexAt(QPoint(2, 2)).row()
        chk.eq("1440@100%: initial top row", pre_scroll, 0)

        slider.setValue(120)
        pump(shell, page, ms=15, rounds=4)
        m120 = _metrics(page)
        chk.eq("120%: slider value", slider.value(), 120)
        chk.eq("120%: page zoom", page._card_zoom, 120)
        chk.eq("120%: value label", value_label.text(), "120%")
        chk.ok("120%: card width grows", m120["card_w"] > m100["card_w"], (m120, m100))
        chk.ok("120%: cover & card heights grow", m120["cover_h"] > m100["cover_h"] and m120["card_h"] > m100["card_h"], (m120, m100))
        chk.ok("120%: columns do not increase", m120["cols"] <= m100["cols"], (m120, m100))
        chk.eq("120%: model count unchanged (no reload)", page.grid._model.rowCount(), 32)
        chk.eq("120%: artist list unchanged", len(page._artists), 32)
        chk.eq("120%: view mode remains standard", page._view_mode, "standard")
        _check_no_h_overflow(chk, "1440@120%", page)

        # Scroll anchor: go down to row 12 at 120%, then zoom to 150% and 80%;
        # the same artist row must remain the top visible row.
        page.grid.scrollTo(page.grid._model.index(12, 0), QAbstractItemView.PositionAtTop)
        pump(shell, page, ms=15, rounds=3)
        top_before = page.grid.indexAt(QPoint(2, 2)).row()
        chk.eq("scroll anchor set: row 12 at top before zoom", top_before, 12)
        scroll_before = page.grid.verticalScrollBar().value()
        chk.ok("scroll anchor set: scrollbar moved down", scroll_before > 0, scroll_before)
        slider.setValue(150)
        pump(shell, page, ms=15, rounds=4)
        m150 = _metrics(page)
        top_after_150 = page.grid.indexAt(QPoint(2, 2)).row()
        chk.eq("150%: scroll anchor artist row kept in top row", top_after_150, (12 // m150["cols"]) * m150["cols"])
        chk.ok("150%: anchor artist #12 visible in viewport",
               page.grid.visualRect(page.grid._model.index(12, 0)).intersects(page.grid.viewport().rect()))
        chk.ok("150%: scrollbar still down (not reset to top)", page.grid.verticalScrollBar().value() > 0, page.grid.verticalScrollBar().value())
        chk.eq("150%: value label", value_label.text(), "150%")
        chk.ok("150%: card width grows further", m150["card_w"] > m120["card_w"], (m150, m120))
        chk.ok("150%: columns shrink at 1440", m150["cols"] < m120["cols"], (m150, m120))
        chk.ok("150%: card height > cover height", m150["card_h"] > m150["cover_h"], m150)
        _check_no_h_overflow(chk, "1440@150%", page)
        page.grab().save(str(SHOT_DIR / "task47_grid_zoom_1440_150.png"))

        slider.setValue(70)
        pump(shell, page, ms=15, rounds=4)
        m70 = _metrics(page)
        chk.eq("70%: value label", value_label.text(), "70%")
        chk.ok("70%: card width shrinks below 100%", m70["card_w"] < m100["card_w"], (m70, m100))
        chk.ok("70%: columns grow vs 100%", m70["cols"] > m100["cols"], (m70, m100))
        # QListView 以整行滚动：70% 为 5 列时，锚点画师 #12 落在第 3 行（行首 #10），
        # 应保证该行在顶部、锚点画师仍在视口顶部行内，而不是跳回 #0。
        top_70 = page.grid.indexAt(QPoint(2, 2)).row()
        chk.eq("70%: top row starts at 5-column row containing anchor artist #12", top_70, (12 // m70["cols"]) * m70["cols"])
        anchor_rect_70 = page.grid.visualRect(page.grid._model.index(12, 0))
        chk.ok("70%: anchor artist #12 remains visible in viewport",
               anchor_rect_70.intersects(page.grid.viewport().rect()), anchor_rect_70)
        chk.ok("70%: scrollbar still down (not reset to top)", page.grid.verticalScrollBar().value() > 0, page.grid.verticalScrollBar().value())
        _check_no_h_overflow(chk, "1440@70%", page)

        # Reset via the visible button -> 100%, no reload; scroll anchor stays.
        old_top_left_70 = top_70
        reset_btn.click()
        pump(shell, page, ms=15, rounds=4)
        chk.eq("reset button: zoom back to 100", page._card_zoom, 100)
        chk.eq("reset button: slider value 100", slider.value(), 100)
        chk.eq("reset button: label 100%", value_label.text(), "100%")
        chk.eq("reset button: card width back to baseline", _metrics(page)["card_w"], m100["card_w"])
        top_after_reset = page.grid.indexAt(QPoint(2, 2)).row()
        m_reset = _metrics(page)
        chk.ok("reset button: scroll not jumped back to top", top_after_reset > 0, top_after_reset)
        chk.ok("reset button: previous top-left artist (#%d) stays in top row" % old_top_left_70,
               top_after_reset <= old_top_left_70 < top_after_reset + m_reset["cols"],
               (top_after_reset, old_top_left_70, m_reset["cols"]))
        chk.eq("reset button: no reload (artist list count)", len(page._artists), 32)

        # View dropdown and slider compose; neither resets the other.
        slider.setValue(120)
        pump(shell, page, ms=15, rounds=3)
        combo = page._view_combo
        idx_standard = combo.findData("standard")
        combo.setCurrentIndex(combo.findData("compact"))
        pump(shell, page, ms=15, rounds=4)
        chk.eq("view combo: compact emitted", page._view_mode, "compact")
        chk.eq("view combo: does not reset slider value", slider.value(), 120)
        chk.eq("view combo: does not reset _card_zoom", page._card_zoom, 120)
        m_compact_120 = _metrics(page)
        chk.eq("compact@120: min base = round(200*1.2)", m_compact_120["card_min"], 240)
        chk.eq("compact@120: max base = round(270*1.2)", m_compact_120["card_max"], 324)
        chk.ok("compact@120: cards narrower than standard@120", m_compact_120["card_w"] < m120["card_w"], (m_compact_120["card_w"], m120["card_w"]))
        _check_no_h_overflow(chk, "1440 compact@120%", page)
        combo.setCurrentIndex(combo.findData("large"))
        pump(shell, page, ms=15, rounds=4)
        chk.eq("view combo: large emitted", page._view_mode, "large")
        chk.eq("view combo: slider still 120", slider.value(), 120)
        chk.eq("view combo: _card_zoom still 120", page._card_zoom, 120)
        m_large_120 = _metrics(page)
        chk.eq("large@120: min base = 360", m_large_120["card_min"], 360)
        chk.eq("large@120: max base = 480", m_large_120["card_max"], 480)
        chk.ok("large@120: cards wider than standard@120", m_large_120["card_w"] > m120["card_w"], (m_large_120["card_w"], m120["card_w"]))
        _check_no_h_overflow(chk, "1440 large@120%", page)
        slider.setValue(100)
        pump(shell, page, ms=15, rounds=4)
        chk.eq("slider change in large view: zoom 100", page._card_zoom, 100)
        chk.eq("slider change in large view: view remains large", page._view_mode, "large")
        m_large_100 = _metrics(page)
        chk.eq("large@100: min base = 300", m_large_100["card_min"], 300)
        chk.ok("large@100: cards narrower than large@120", m_large_100["card_w"] < m_large_120["card_w"], (m_large_100["card_w"], m_large_120["card_w"]))
        combo.setCurrentIndex(idx_standard)
        pump(shell, page, ms=15, rounds=4)
        chk.eq("back to standard view", page._view_mode, "standard")
        chk.eq("back to standard view: slider stays 100", page._card_zoom, 100)
        chk.eq("back to standard view: card width = baseline", _metrics(page)["card_w"], m100["card_w"])

        # Filter (search) + zoom: zooming must not clear search/filter or reload.
        before_calls = api.artist_get_calls
        page._search.setText("缩放画师 0")
        page._apply_view_now()
        pump(shell, page, ms=15, rounds=3)
        # "0" 会匹配 01–09 以及 10、20，共 11 位（真实搜索按空格分词、子串匹配）。
        chk.eq("search filter active: 11 matching artists", page.grid._model.rowCount(), 11)
        chk.contains("search filter: count label shows 11", page._count_label.text(), "当前显示 11 位")
        page._search.setText("缩放画师 0")
        page._query = "缩放画师 0"
        _c_late_reset = QSettings("ArtistCollector", "QtApp").value("artists/coverZoom")
        slider.setValue(80)
        pump(shell, page, ms=15, rounds=4)
        chk.eq("search + 80%: matching grid count unchanged", page.grid._model.rowCount(), 11)
        chk.eq("search + 80%: _query unchanged", page._query, "缩放画师 0")
        chk.eq("search + 80%: search box text unchanged", page._search.text(), "缩放画师 0")
        chk.eq("search + 80%: value label 80%", value_label.text(), "80%")
        m80 = _metrics(page)
        chk.ok("search + 80%: cards narrower than baseline", m80["card_w"] < m100["card_w"], (m80["card_w"], m100["card_w"]))
        chk.eq("search + 80%: no extra artist reload from zoom", api.artist_get_calls, before_calls)
        _check_no_h_overflow(chk, "1440 search@80%", page)
        page.grab().save(str(SHOT_DIR / "task47_grid_zoom_80_filtered.png"))

        # Clear search and reset zoom for the cover_works showcase screenshot.
        page._search.blockSignals(True)
        page._search.setText("")
        page._search.blockSignals(False)
        page._query = ""
        page._apply_view()
        pump(shell, page, ms=15, rounds=3)
        chk.eq("clear search: all 32 artists restored", page.grid._model.rowCount(), 32)
        reset_btn.click()
        pump(shell, page, ms=15, rounds=3)
        chk.eq("clear search + reset: zoom 100", page._card_zoom, 100)
        page._search.setText("封面样例")
        page._apply_view_now()
        pump(shell, page, ms=15, rounds=3)
        chk.eq("cover showcase filter: 4 sample artists", page.grid._model.rowCount(), 4)
        page.grab().save(str(SHOT_DIR / "task47_cover_works_6_2_0.png"))
        page._search.blockSignals(True)
        page._search.setText("")
        page._search.blockSignals(False)
        page._query = ""
        page._apply_view()
        pump(shell, page, ms=15, rounds=3)

        # Persistence: user drags to 130%, settings saved; a fresh page restores it.
        slider.setValue(130)
        pump(shell, page, ms=15, rounds=3)
        stored = QSettings("ArtistCollector", "QtApp").value("artists/coverZoom")
        chk.eq("130% persisted to QSettings", int(stored), 130)
        m130 = _metrics(page)
        chk.eq("130%: card_min = round(228*1.3) -> max(150,...)", m130["card_min"], 296)
        chk.eq("130%: card_max = round(340*1.3)", m130["card_max"], 442)
        _close_page(page)
        pages.remove(page)
        page2, shell2 = _make_zoom_page(ZoomFakeAPI(), 1440, 900)
        pages.append(page2)
        slider2 = page2.findChild(QSlider, "artistCoverZoom")
        value2 = page2.findChild(QLabel, "artistCoverZoomValue")
        chk.eq("fresh page restores saved zoom _card_zoom", page2._card_zoom, 130)
        chk.eq("fresh page restores slider value", slider2.value(), 130)
        chk.eq("fresh page restores percentage label", value2.text(), "130%")
        chk.eq("fresh page applies restored min scale", page2.grid._card_min, 296)
        chk.ok("fresh page restored cards larger than 100% baseline", page2.grid.card_w > m100["card_w"], (page2.grid.card_w, m100["card_w"]))
        reset2 = page2.findChild(QPushButton, "artistCoverZoomReset")
        reset2.click()
        pump(shell2, page2, ms=15, rounds=3)
        chk.eq("reset writes 100 back to QSettings",
               int(QSettings("ArtistCollector", "QtApp").value("artists/coverZoom")), 100)
        chk.eq("reset clears saved zoom on fresh page", page2.grid._card_min, 228)
        _close_page(page2)
        pages.remove(page2)

        # ==================================================================
        # 4. 2560 page: zoom must stay usable without overflow
        # ==================================================================
        page3, shell3 = _make_zoom_page(ZoomFakeAPI(), 2560, 1440)
        pages.append(page3)
        slider3 = page3.findChild(QSlider, "artistCoverZoom")
        label3 = page3.findChild(QLabel, "artistCoverZoomValue")
        chk.eq("2560: initial zoom 100", slider3.value(), 100)
        n100 = _metrics(page3)
        chk.eq("2560@100%: initial top row 0", page3.grid.indexAt(QPoint(2, 2)).row(), 0)
        _check_no_h_overflow(chk, "2560@100%", page3)
        chk.ok("2560@100%: uses wide multi-column layout", n100["cols"] >= 6, n100)
        page3.grab().save(str(SHOT_DIR / "task47_grid_zoom_2560_100.png"))
        slider3.setValue(150)
        pump(shell3, page3, ms=15, rounds=4)
        n150 = _metrics(page3)
        chk.eq("2560@150%: label 150%", label3.text(), "150%")
        chk.ok("2560@150%: card width grows", n150["card_w"] > n100["card_w"], (n150, n100))
        chk.ok("2560@150%: columns shrink", n150["cols"] < n100["cols"], (n150, n100))
        chk.ok("2560@150%: cover height grows", n150["cover_h"] > n100["cover_h"], (n150, n100))
        _check_no_h_overflow(chk, "2560@150%", page3)
        page3.grab().save(str(SHOT_DIR / "task47_grid_zoom_2560_150.png"))
        slider3.setValue(70)
        pump(shell3, page3, ms=15, rounds=4)
        n70 = _metrics(page3)
        chk.eq("2560@70%: label 70%", label3.text(), "70%")
        chk.ok("2560@70%: card width shrinks below 100%", n70["card_w"] < n100["card_w"], (n70, n100))
        chk.ok("2560@70%: card count unchanged", page3.grid._model.rowCount() == 32)
        # 宽屏 70% 也必须保持可读：不能切成 11 列窄条导致「缩放画师…」省略。
        chk.ok("2560@70%: cards stay readable width (>=210px)", n70["card_w"] >= 210, n70)
        chk.ok("2560@70%: columns capped for readable cards", n70["cols"] <= 10, n70)
        _check_no_h_overflow(chk, "2560@70%", page3)
        page3.grab().save(str(SHOT_DIR / "task47_grid_zoom_2560_70.png"))
        _close_page(page3)
        pages.remove(page3)

        # No callback errors in any fake shell.
        for sh in (shell, shell2, shell3):
            chk.ok("no callback errors in fake shell", not getattr(sh, "callback_errors", []), getattr(sh, "callback_errors", []))

        print("\nRESULT pass=%d fail=0" % chk.n)
        print("screenshots:", ", ".join(sorted(p.name for p in SHOT_DIR.glob("task47_*.png"))))
        return 0
    except BaseException:
        traceback.print_exc()
        print("\nRESULT FAIL after %d checks" % chk.n)
        return 1
    finally:
        for p in list(pages):
            _close_page(p)
        try:
            _restore_settings(original_settings)
        except Exception:
            pass


if __name__ == "__main__":
    sys.exit(main())
