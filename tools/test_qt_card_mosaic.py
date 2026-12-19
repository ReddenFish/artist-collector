# -*- coding: utf-8 -*-
"""Task-47 follow-up / user 21:09: natural-ratio justified mosaic covers.

Verifies:
  1. Pure layout ``cover_mosaic_layout``: mixed real Pixiv ratios, six 4:3,
     six wide, six tall, 2/1/3 images, extreme ratios, missing/invalid
     dimensions fallback (None), empty list, containment/non-overlap/aspect.
  2. Delegate paint: 6 mixed / wide / tall tiles keep full aspect and order;
     no placeholder pixels for 1/2/6 mosaic covers; 0 works still shows the
     legacy 6-cell placeholder + 暂无代表作; legacy 3×2 is preserved when
     width/height are absent; cover_works wins over reps; reps with real dims
     also get the natural mosaic; refresh after new cover_works replaces the
     picture; gap pixels / rounded corner clipping / selected & hover state.
  3. ArtistsPage at 1440 and 2560: no horizontal overflow, mosaic renders,
     search/zoom still work; screenshots under app/screenshots/qt/round31-appui/.
Fake in-memory API + ColorImages only. Never touches real data, Eagle or 8788.

Run from repo root:
    QT_QPA_PLATFORM=offscreen QT_QPA_FONTDIR=C:/Windows/Fonts \
        python -X utf8 tools/test_qt_card_mosaic.py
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

from PyQt5.QtCore import QPoint, QRect, QRectF, QSettings, Qt
from PyQt5.QtGui import QColor, QPainter, QPixmap
from PyQt5.QtWidgets import QApplication, QStyle, QStyleOptionViewItem

from test_qt_artist_dialog import Check
from test_qt_folder_delete import DeleteFakeAPI
from test_qt_folder_tree_new_round import _make_app
from test_qt_grid_zoom import (
    ColorImages, ZoomShell, _restore_settings, _snapshot_settings,
)
from test_qt_taxonomy import pump

from qt_app.pages.artists_page import ArtistsPage
from qt_app.theme import C
from qt_app.widgets.artist_grid import (
    ArtistGrid, COVER_GAP, COVER_PAD, card_cover_items,
    cover_mosaic_layout,
)

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

SHOT_DIR = ROOT / "app" / "screenshots" / "qt" / "round31-appui"
SHOT_DIR.mkdir(parents=True, exist_ok=True)

# Real proportions from GET /api/artists (read-only probe): one ultra-wide,
# two portrait, two 3:4, one landscape.
MIXED_SPECS = [(9888, 4458), (3974, 6538), (3048, 5928), (6000, 8000), (6000, 8000), (8000, 5536)]
MIXED_COLORS = ["#e6194b", "#3cb44b", "#ffe119", "#4363d8", "#f58231", "#911eb4"]
WIDE_COLORS = ["#46f0f0", "#f032e6", "#bcf60c", "#fabebe", "#008080", "#e6beff"]
TALL_COLORS = ["#9a6324", "#fffac8", "#800000", "#aaffc3", "#808000", "#ffd8b1"]
REP_COLORS = ["#00ffff", "#ff00ff", "#00ff00", "#ff8800", "#aa00ff", "#00aa88"]
PLACEHOLDER_COLOR = "#20242b"
COVER_BG = "#191b1f"


def _works(colors, specs=None) -> list[dict]:
    out = []
    for i, color in enumerate(colors):
        item = {"image": color, "thumb": color, "url": f"https://example.invalid/w/{i}", "title": f"fixture {i}"}
        if specs is not None:
            w, h = specs[i]
            item["width"] = w
            item["height"] = h
        out.append(item)
    return out


def _artist(aid: str, name: str, cover_colors=None, cover_specs=None,
            rep_colors=None, rep_specs=None, cover=None, reps=None) -> dict:
    a = {
        "id": aid, "name": name, "platform": "pixiv", "main_tag": "插画师",
        "sub_tags": [], "style_tags": [], "folder_id": "", "avatar": "",
        "work_count": 6, "preview_count": 0, "crawler_active": True,
        "crawler_count": 6, "is_favorite": False, "is_pinned": False,
        "stats": {"followers": 100, "works": 6},
        "representative_works": reps if reps is not None else _works(rep_colors or [], rep_specs),
        "cover_works": cover if cover is not None else _works(cover_colors or [], cover_specs),
    }
    return a


def _rects_overlap(a: QRectF, b: QRectF) -> bool:
    """True if two rects overlap by more than a tiny epsilon."""
    ea = a.adjusted(0.05, 0.05, -0.05, -0.05)
    eb = b.adjusted(0.05, 0.05, -0.05, -0.05)
    return ea.intersects(eb)


def _validate_layout(chk: Check, tag: str, layout, specs, width: int, height: int,
                     gap: int = COVER_GAP, pad: int = COVER_PAD) -> None:
    chk.ok(f"{tag}: layout not None", layout is not None, "None")
    if not layout:
        return
    chk.eq(f"{tag}: one rect per provided image", sorted(i for i, _ in layout), list(range(len(specs))))
    W, H = width - 2 * pad, height - 2 * pad
    for idx, r in layout:
        a = specs[idx][0] / float(specs[idx][1])
        chk.ok(f"{tag}[{idx}]: aspect exact ({a:.3f} vs {r.width() / r.height():.3f})",
               abs(r.width() / r.height() - a) < 1e-3)
        chk.ok(f"{tag}[{idx}]: inside cover frame",
               r.left() >= pad - 1e-6 and r.top() >= pad - 1e-6
               and r.right() <= width - pad + 1e-6 and r.bottom() <= height - pad + 1e-6,
               f"rect=({r.left():.2f},{r.top():.2f},{r.right():.2f},{r.bottom():.2f})")
        chk.ok(f"{tag}[{idx}]: strictly inside inner box W×H",
               r.left() >= pad - 1e-6 and r.right() <= pad + W + 1e-6
               and r.top() >= pad - 1e-6 and r.bottom() <= pad + H + 1e-6,
               f"inner=({W},{H}) rect={r}")
        chk.ok(f"{tag}[{idx}]: positive size", r.width() > 1 and r.height() > 1, r)
    overlap = False
    for i in range(len(layout)):
        for j in range(i + 1, len(layout)):
            if _rects_overlap(layout[i][1], layout[j][1]):
                overlap = True
                break
        if overlap:
            break
    chk.ok(f"{tag}: tiles do not overlap", not overlap, "overlap detected")


def _rows(layout) -> list[float]:
    return sorted(set(round(r.top(), 1) for _, r in layout)) if layout else []


def _legacy_centers(grid: ArtistGrid) -> list[tuple[int, int]]:
    pad, gap = COVER_PAD, COVER_GAP
    cell_w = (grid.card_w - 2 * pad - 2 * gap) / 3.0
    cell_h = (grid.cover_h - 2 * pad - gap) / 2.0
    out = []
    for i in range(6):
        col, rr = i % 3, i // 3
        x = int(round(pad + col * (cell_w + gap) + cell_w / 2.0))
        y = int(round(pad + rr * (cell_h + gap) + cell_h / 2.0))
        out.append((x, y))
    return out


def _mosaic_centers(grid: ArtistGrid, items) -> list[tuple[int, int]]:
    layout = cover_mosaic_layout(items, grid.card_w, grid.cover_h)
    if not layout:
        return []
    return [(int(round(r.center().x())), int(round(r.center().y()))) for _, r in layout]


def _paint(grid: ArtistGrid, artist: dict, state=QStyle.State_Enabled):
    grid.set_artists([artist])
    grid._recalc_layout()
    pm = QPixmap(grid.card_w, grid.card_h)
    pm.fill(QColor("#000000"))
    p = QPainter(pm)
    try:
        opt = QStyleOptionViewItem()
        opt.rect = QRect(0, 0, grid.card_w, grid.card_h)
        opt.state = state
        grid._delegate.paint(p, opt, grid._model.index(0, 0))
    finally:
        p.end()
    return pm


def _sample(pm: QPixmap, points) -> list[str]:
    img = pm.toImage()
    return [img.pixelColor(x, y).name() for x, y in points]


def _count_color(pm: QPixmap, color_hex: str) -> int:
    img = pm.toImage()
    target = QColor(color_hex).name()
    n = 0
    for y in range(img.height()):
        for x in range(img.width()):
            if img.pixelColor(x, y).name() == target:
                n += 1
    return n


def _is_placeholderish(color: QColor) -> bool:
    """Empty placeholder cells are #20242b plus the delegate's +7 alpha wash (#262a31).

    Card background (#202329) and cover background (#191b1f) are outside this
    small radius, so only empty grid cells match.
    """
    # Exact solid fill: every empty cell is tens of thousands of pixels of this
    # one color; anti-aliased edges/other palettes never produce it en masse.
    return color.name() == "#262a31"


def _count_placeholderish(pm: QPixmap, limit_y: int | None = None) -> int:
    img = pm.toImage()
    max_y = img.height() if limit_y is None else min(img.height(), int(limit_y))
    n = 0
    for y in range(max_y):
        for x in range(img.width()):
            if _is_placeholderish(img.pixelColor(x, y)):
                n += 1
    return n


def _page_artists() -> list[dict]:
    specs4 = [(4000, 3000)] * 6
    specs_wide = [(2400, 1000), (2000, 1000), (3000, 1100), (1800, 1000), (2200, 1000), (2600, 900)]
    specs_tall = [(1000, 2000), (1200, 2000), (1100, 1900), (1400, 2000), (950, 1950), (1300, 2000)]
    out = [
        _artist("m00", "混合比例 · 宽窄交错", MIXED_COLORS, MIXED_SPECS),
        _artist("m01", "混合样例 · 四比三两行", MIXED_COLORS, specs4),
        _artist("m02", "超宽横幅 · 六张", WIDE_COLORS, specs_wide),
        _artist("m03", "超窄竖幅 · 六张", TALL_COLORS, specs_tall),
        _artist("m04", "两张 · 宽与窄", MIXED_COLORS[:2], [(2400, 1000), (900, 1800)]),
        _artist("m05", "单张 · 竖图", MIXED_COLORS[:1], [(1200, 2000)]),
        _artist("m06", "空档案 · 暂无代表作", [], []),
        _artist("m07", "旧数据 · 无尺寸回退", MIXED_COLORS, None),
        _artist("m08", "代表作回退 · 有尺寸", [], [], MIXED_COLORS, specs4),
        _artist("m09", "混合样例 · 宽窄交错 02", MIXED_COLORS, MIXED_SPECS),
        _artist("m10", "混合样例 · 四比三 02", MIXED_COLORS, specs4),
        _artist("m11", "混合样例 · 两张 02", MIXED_COLORS[:2], [(1000, 1000), (1600, 1000)]),
    ]
    return out


class MosaicFakeAPI(DeleteFakeAPI):
    def __init__(self):
        super().__init__(page_size=200)
        self.artist_list = _page_artists()


def _close_page(page):
    try:
        page.close()
    except Exception:
        pass
    app = QApplication.instance()
    if app is not None:
        app.processEvents()


def run_layout_tests(chk: Check) -> None:
    # -------- mixed real ratios -------------------------------------------------
    items = _works(MIXED_COLORS, MIXED_SPECS)
    layout = cover_mosaic_layout(items, 340, 224)
    _validate_layout(chk, "mixed6@340x224", layout, MIXED_SPECS, 340, 224)
    chk.eq("mixed6: two rows", len(_rows(layout)), 2)
    by_idx = {i: r for i, r in layout}
    chk.ok("mixed6: ultra-wide tile is wide (w>h)", by_idx[0].width() > by_idx[0].height() * 1.8,
           (by_idx[0].width(), by_idx[0].height()))
    chk.ok("mixed6: portrait tiles are tall (h>w)", by_idx[1].height() > by_idx[1].width()
           and by_idx[2].height() > by_idx[2].width(), (by_idx[1], by_idx[2]))
    chk.ok("mixed6: ultra-wide is much wider than ultra-tall", by_idx[0].width() > by_idx[2].width() * 3,
           (by_idx[0].width(), by_idx[2].width()))
    chk.ok("mixed6: real ratios produce different tile widths/heights (not 3×2 equal cells)",
           len({round(r.width(), 2) for _, r in layout}) >= 4)
    area = sum(r.width() * r.height() for _, r in layout)
    chk.ok("mixed6: covers >70% of inner area", area / (334.0 * 218.0) > 0.70, area / (334.0 * 218.0))
    top = min(r.top() for _, r in layout)
    bottom = 224 - max(r.bottom() for _, r in layout)
    chk.ok("mixed6: vertically centered (top≈bottom padding)", abs(top - bottom) < 0.6, (top, bottom))

    # geometry at other actual card widths
    for w, h in [(216, 143), (420, 276), (510, 336)]:
        l2 = cover_mosaic_layout(items, w, h)
        _validate_layout(chk, f"mixed6@{w}x{h}", l2, MIXED_SPECS, w, h)
        chk.ok(f"mixed6@{w}x{h}: still 2 rows", len(_rows(l2)) == 2, _rows(l2))

    # -------- six equal ratios: row strategy -----------------------------------
    s43 = [(4000, 3000)] * 6
    l43 = cover_mosaic_layout(_works(MIXED_COLORS, s43), 340, 224)
    _validate_layout(chk, "6×4:3", l43, s43, 340, 224)
    chk.eq("6×4:3 -> 2 rows × 3 tiles", [sum(1 for _, r in l43 if abs(r.top() - y) < 0.2) for y in _rows(l43)], [3, 3])
    chk.ok("6×4:3: each row horizontally centered with padding",
           abs(min(r.left() for _, r in l43) - (340 - max(r.right() for _, r in l43))) < 0.5)

    sw = [(2200, 1000)] * 6
    lw = cover_mosaic_layout(_works(MIXED_COLORS, sw), 340, 224)
    _validate_layout(chk, "6×2.2 超宽", lw, sw, 340, 224)
    chk.eq("6 wide -> 3 rows × 2 tiles", [sum(1 for _, r in lw if abs(r.top() - y) < 0.2) for y in _rows(lw)], [2, 2, 2])
    chk.ok("6 wide: every tile w>h", all(r.width() > r.height() for _, r in lw))

    st = [(600, 1000)] * 6
    lt = cover_mosaic_layout(_works(MIXED_COLORS, st), 340, 224)
    _validate_layout(chk, "6×0.6 超窄", lt, st, 340, 224)
    chk.eq("6 tall -> 2 rows × 3 tiles", [sum(1 for _, r in lt if abs(r.top() - y) < 0.2) for y in _rows(lt)], [3, 3])
    chk.ok("6 tall: every tile h>w", all(r.height() > r.width() for _, r in lt))
    chk.ok("6 tall: every tile keeps full 0.6 aspect (no stretch)", all(abs(r.width() / r.height() - 0.6) < 1e-3 for _, r in lt))

    # -------- 2 / 1 / 3 images --------------------------------------------------
    for tag, specs in [("2×4:3", [(4000, 3000)] * 2), ("2×2.5 宽图", [(2500, 1000)] * 2), ("2×0.6 竖图", [(600, 1000)] * 2)]:
        n = len(specs)
        l = cover_mosaic_layout(_works(MIXED_COLORS[:n], specs), 340, 224)
        _validate_layout(chk, tag, l, specs, 340, 224)
        chk.eq(f"{tag}: all {n} images laid out", len(l), n)
    l2 = cover_mosaic_layout(_works(MIXED_COLORS[:2], [(4000, 3000)] * 2), 340, 224)
    chk.eq("2×4:3 -> one centered row", len(_rows(l2)), 1)
    lw2 = cover_mosaic_layout(_works(MIXED_COLORS[:2], [(2500, 1000)] * 2), 340, 224)
    chk.eq("2 wide -> stacked in 2 rows (each wide)", len(_rows(lw2)), 2)
    l1 = cover_mosaic_layout(_works(MIXED_COLORS[:1], [(1200, 2000)]), 340, 224)
    _validate_layout(chk, "1×0.6", l1, [(1200, 2000)], 340, 224)
    chk.eq("1 image -> single rect", len(l1), 1)
    r1 = l1[0][1]
    chk.ok("1 image: contained (does not fill width or stretch)", r1.width() < 170 and r1.height() > 210, r1)
    chk.ok("1 image: centered horizontally", abs(r1.center().x() - 170) < 0.6, r1.center().x())
    l3 = cover_mosaic_layout(_works(MIXED_COLORS[:3], [(1600, 900)] * 3), 340, 224)
    _validate_layout(chk, "3×16:9", l3, [(1600, 900)] * 3, 340, 224)
    chk.eq("3 wide -> 2 rows [2,1] (wide tiles stay wide)", [sum(1 for _, r in l3 if abs(r.top() - y) < 0.2) for y in _rows(l3)], [2, 1])

    # -------- extreme ratios (still contained, no overlap) ---------------------
    for tag, a in [("6×20 超宽极端", 20.0), ("6×0.2 超窄极端", 0.2), ("6×1:1", 1.0), ("6×1.5", 1.5)]:
        specs = [(int(1000 * a), 1000) for _ in range(6)]
        l = cover_mosaic_layout(_works(MIXED_COLORS, specs), 340, 224)
        _validate_layout(chk, tag, l, specs, 340, 224)
    # extreme HDR-ish / tiny card
    small = cover_mosaic_layout(items, 42, 28)
    chk.ok("tiny 42×28 card: layout stays contained", small is not None and all(
        3 - 1e-6 <= r.left() and r.right() <= 39 + 1e-6 and 3 - 1e-6 <= r.top() and r.bottom() <= 25 + 1e-6 for _, r in small), small)

    # -------- fallbacks / invalid dimensions -----------------------------------
    chk.eq("empty items -> []", cover_mosaic_layout([], 340, 224), [])
    chk.eq("None items -> []", cover_mosaic_layout(None, 340, 224), [])
    chk.eq("缺失尺寸 -> None (legacy fallback)", cover_mosaic_layout(_works(MIXED_COLORS), 340, 224), None)
    one_missing = _works(MIXED_COLORS, MIXED_SPECS)
    one_missing[2].pop("width")
    chk.eq("mixed: one item lacking width -> None (whole group legacy)", cover_mosaic_layout(one_missing, 340, 224), None)
    one_missing2 = _works(MIXED_COLORS, MIXED_SPECS)
    one_missing2[0]["height"] = 0
    chk.eq("mixed: one item with height=0 -> None", cover_mosaic_layout(one_missing2, 340, 224), None)
    bads = [("width=0", {"width": 0, "height": 1000}), ("height<0", {"width": 1000, "height": -1}),
            ("width str", {"width": "wide", "height": 1000}), ("NaN", {"width": float("nan"), "height": 1000}),
            ("inf", {"width": float("inf"), "height": 1000})]
    for tag, d in bads:
        item = dict(d)
        item["image"] = "#ff0000"
        chk.eq(f"bad dims ({tag}) -> None", cover_mosaic_layout([item], 340, 224), None)
    chk.eq("non-dict item -> None", cover_mosaic_layout(["#ff0000"], 340, 224), None)


def run_paint_tests(chk: Check) -> None:
    grid = ArtistGrid(ColorImages())
    grid.resize(1000, 700)
    grid.set_card_scale(228, 340)
    grid._recalc_layout()
    gw, gh, ch_h = grid.card_w, grid.card_h, grid.cover_h
    chk.ok("direct grid geometry ready", gw >= 280 and gh > ch_h > 120, (gw, gh, ch_h))

    # 1) mixed 6 -> all six real proportions, no placeholder pixel, cover bg in gap
    a_mix = _artist("mix", "混合 6 图", MIXED_COLORS, MIXED_SPECS)
    pm = _paint(grid, a_mix)
    pts = _mosaic_centers(grid, card_cover_items(a_mix, 6))
    chk.eq("paint mixed6: centers show six cover_works colors in order", _sample(pm, pts), MIXED_COLORS)
    chk.eq("paint mixed6: zero placeholder pixels", _count_placeholderish(pm, ch_h), 0)
    chk.eq("paint mixed6: zero representative colors", sum(_count_color(pm, c) for c in REP_COLORS), 0)
    # gap pixel between first two same-row tiles is the cover background
    lay = cover_mosaic_layout(card_cover_items(a_mix, 6), gw, ch_h)
    r0, r1 = lay[0][1], lay[1][1]
    gx, gy = int(round((r0.right() + r1.left()) / 2.0)), int(round(r0.center().y()))
    img = pm.toImage()
    chk.eq("paint mixed6: gap pixel shows cover bg (not stretched/overlapping)", img.pixelColor(gx, gy).name(), COVER_BG)
    chk.ok("paint mixed6: cover background fill present", _count_color(pm, COVER_BG) > 0)
    chk.eq("paint mixed6: rounded card corner clipped (0,0 stays black bg)", img.pixelColor(0, 0).name(), "#000000")
    bottom_info = [(gw // 2, img.height() - 20), (gw // 3, ch_h + 24), (gw // 2, ch_h + 8)]
    chk.ok("paint mixed6: no cover color bleeds into card info area",
           all(img.pixelColor(x, y).name() not in MIXED_COLORS for x, y in bottom_info),
           [img.pixelColor(x, y).name() for x, y in bottom_info])

    # selected + hover states still paint all tiles, border/corner preserved
    pm_sel = _paint(grid, a_mix, QStyle.State_Enabled | QStyle.State_Selected)
    chk.eq("selected mixed6: tiles still visible / order kept", _sample(pm_sel, pts), MIXED_COLORS)
    chk.eq("selected mixed6: corner still clipped", pm_sel.toImage().pixelColor(0, 0).name(), "#000000")
    grid.hover_row = 0
    grid.hover_button = ""
    pm_hov = _paint(grid, a_mix)
    chk.eq("hover mixed6: tiles still visible / order kept", _sample(pm_hov, pts), MIXED_COLORS)
    grid.hover_row = -1

    # 2) six wide -> 3 rows; six tall -> 2 rows; all colors visible / exact
    a_wide = _artist("wide", "超宽 6 图", WIDE_COLORS, [(2200, 1000)] * 6)
    pmw = _paint(grid, a_wide)
    ptsw = _mosaic_centers(grid, card_cover_items(a_wide, 6))
    chk.eq("paint six wide: centers show six colors", _sample(pmw, ptsw), WIDE_COLORS)
    chk.eq("paint six wide: zero placeholder", _count_placeholderish(pmw, ch_h), 0)
    chk.eq("paint six wide: layout rows=2 per row", [sum(1 for i, r in cover_mosaic_layout(card_cover_items(a_wide, 6), gw, ch_h) if round(r.top(), 1) == y) for y in _rows(cover_mosaic_layout(card_cover_items(a_wide, 6), gw, ch_h))], [2, 2, 2])

    a_tall = _artist("tall", "超窄 6 图", TALL_COLORS, [(600, 1000)] * 6)
    pmt = _paint(grid, a_tall)
    ptst = _mosaic_centers(grid, card_cover_items(a_tall, 6))
    chk.eq("paint six tall: centers show six colors", _sample(pmt, ptst), TALL_COLORS)
    chk.eq("paint six tall: zero placeholder", _count_placeholderish(pmt, ch_h), 0)

    # 3) two images with real dims -> 2 tiles only, no placeholder / no reps / no stretch
    a2 = _artist("two", "2 张", MIXED_COLORS[:2], [(2400, 1000), (900, 1800)], REP_COLORS, [(4000, 3000)] * 6)
    pm2 = _paint(grid, a2)
    pts2 = _mosaic_centers(grid, card_cover_items(a2, 6))
    chk.eq("paint 2 images: both centers show their color", _sample(pm2, pts2), MIXED_COLORS[:2])
    chk.eq("paint 2 images: zero placeholder pixels (no empty grid cells)", _count_placeholderish(pm2, ch_h), 0)
    chk.eq("paint 2 images: reps never drawn when cover_works present", sum(_count_color(pm2, c) for c in REP_COLORS), 0)
    legacy_pts = _legacy_centers(grid)
    leg = _sample(pm2, legacy_pts)
    chk.ok("paint 2 images: old 3×2 cell centers are not placeholder cells",
           all(not _is_placeholderish(QColor(c)) for c in leg), leg)

    # 4) one image -> contained, no placeholder pixels, not stretched
    a1 = _artist("one", "1 张", MIXED_COLORS[:1], [(1200, 2000)])
    pm1 = _paint(grid, a1)
    chk.eq("paint 1 image: center shows its color", _sample(pm1, _mosaic_centers(grid, card_cover_items(a1, 6))), MIXED_COLORS[:1])
    chk.eq("paint 1 image: zero placeholder pixels", _count_placeholderish(pm1, ch_h), 0)
    l1 = cover_mosaic_layout(card_cover_items(a1, 6), gw, ch_h)
    chk.ok("paint 1 image: tile narrower than half cover, keeps portrait ratio",
           l1[0][1].width() < gw * 0.5 and l1[0][1].height() > l1[0][1].width() * 1.5, l1[0][1])

    # 5) empty -> legacy 6 placeholders + 暂无代表作
    a0 = _artist("empty", "空档案", [], [])
    zero_centers = _mosaic_centers(grid, card_cover_items(a0, 6))
    chk.eq("empty cover: mosaic centers empty", zero_centers, [])
    pm0 = _paint(grid, a0)
    chk.ok("empty cover: legacy placeholder cells drawn", _count_placeholderish(pm0, ch_h) > 1000,
           _count_placeholderish(pm0, ch_h))
    chk.eq("empty cover: no stray cover colors", sum(_count_color(pm0, c) for c in MIXED_COLORS), 0)
    img0 = pm0.toImage()
    band = set()
    for yy in range(ch_h // 2 - 14, ch_h // 2 + 14, 2):
        for xx in range(gw // 3, gw * 2 // 3, 2):
            hot = img0.pixelColor(xx, yy)
            if not _is_placeholderish(hot) and hot.name() != COVER_BG:
                band.add(hot.name())
    chk.ok("empty cover: 暂无代表作 text pixels drawn over the dark placeholders", len(band) >= 2, band)

    # 6) no dims (legacy data) -> old 3×2 exact; same for 2 images + placeholders
    a_leg = _artist("legacy", "旧数据 6 张", MIXED_COLORS, None)
    chk.eq("legacy no-dims: layout None", cover_mosaic_layout(card_cover_items(a_leg, 6), gw, ch_h), None)
    pm_leg = _paint(grid, a_leg)
    chk.eq("legacy no-dims 6 images: old 3×2 centers keep all six colors", _sample(pm_leg, _legacy_centers(grid)), MIXED_COLORS)
    chk.eq("legacy no-dims 6 images: no placeholder needed", _count_placeholderish(pm_leg, ch_h), 0)

    a_leg2 = _artist("legacy2", "旧数据 2 张", MIXED_COLORS[:2], None)
    pm_leg2 = _paint(grid, a_leg2)
    chk.eq("legacy no-dims 2 images: first 2 legacy cells colored", _sample(pm_leg2, _legacy_centers(grid))[:2], MIXED_COLORS[:2])
    chk.ok("legacy no-dims 2 images: remaining 4 cells placeholder", _count_placeholderish(pm_leg2, ch_h) > 1000,
           _count_placeholderish(pm_leg2, ch_h))

    # mixed dims: one missing -> whole group falls back legacy, never half-mosaic
    mixed_missing = _works(MIXED_COLORS, MIXED_SPECS)
    mixed_missing[4].pop("height")
    a_mix_missing = _artist("mixedbad", "混合缺尺寸", cover=mixed_missing)
    chk.eq("mixed missing one height: layout None", cover_mosaic_layout(card_cover_items(a_mix_missing, 6), gw, ch_h), None)
    pm_mm = _paint(grid, a_mix_missing)
    chk.eq("mixed missing one height: legacy 3×2 six colors still complete", _sample(pm_mm, _legacy_centers(grid)), MIXED_COLORS)
    chk.eq("mixed missing one height: zero placeholder pixels (6 legacy cells filled)", _count_placeholderish(pm_mm, ch_h), 0)

    # 7) cover_works empty -> reps with real dims get the mosaic too
    specs4 = [(4000, 3000)] * 6
    a_rep = _artist("rep", "代表作回退", [], [], REP_COLORS, specs4)
    pm_rep = _paint(grid, a_rep)
    centers_rep = _mosaic_centers(grid, card_cover_items(a_rep, 6))
    chk.eq("cover=[] reps dims: mosaic uses representative_works in order", _sample(pm_rep, centers_rep), REP_COLORS)
    chk.eq("cover=[] reps dims: zero placeholder pixels", _count_placeholderish(pm_rep, ch_h), 0)
    chk.eq("cover=[] reps dims: 6×4:3 legacy centers would be same colors (sanity)", _sample(pm_rep, _legacy_centers(grid)), REP_COLORS)

    # 8) cover_works priority + refresh after crawler appends new cover_works
    a_refresh = _artist("refresh", "刷新封面", [], [], REP_COLORS, specs4)
    pm_before = _paint(grid, a_refresh)
    centers_before = _mosaic_centers(grid, card_cover_items(a_refresh, 6))
    chk.eq("refresh: before cover_works arrives -> reps mosaic", _sample(pm_before, centers_before), REP_COLORS)
    a_refresh = dict(a_refresh)
    a_refresh["cover_works"] = _works(MIXED_COLORS, MIXED_SPECS)
    pm_after = _paint(grid, a_refresh)
    centers_after = _mosaic_centers(grid, card_cover_items(a_refresh, 6))
    chk.eq("refresh: new cover_works replaces reps with mixed mosaic", _sample(pm_after, centers_after), MIXED_COLORS)
    chk.eq("refresh: old reps colors gone after new cover_works", sum(_count_color(pm_after, c) for c in REP_COLORS), 0)

    a_prio = _artist("prio", "优先爬虫", MIXED_COLORS, MIXED_SPECS, REP_COLORS, specs4)
    pm_prio = _paint(grid, a_prio)
    chk.eq("cover_works priority: cover colors drawn", _sample(pm_prio, _mosaic_centers(grid, card_cover_items(a_prio, 6))), MIXED_COLORS)
    chk.eq("cover_works priority: representative colors not drawn", sum(_count_color(pm_prio, c) for c in REP_COLORS), 0)


def run_page_tests(chk: Check, app) -> None:
    api = MosaicFakeAPI()
    shell = ZoomShell(api)
    page = ArtistsPage(shell)
    try:
        page.resize(1440, 900)
        page.show()
        page.on_show()
        pump(shell, page, ms=25, rounds=14)
        chk.eq("page 1440: all 12 artists loaded", page.grid._model.rowCount(), 12)
        g = page.grid
        chk.ok("page 1440: no horizontal scrollbar", not g.horizontalScrollBar().isVisible())
        last = g.visualRect(g._model.index(11, 0))
        chk.ok("page 1440: last card within viewport", last.right() <= g.viewport().width() + 1, (last.right(), g.viewport().width()))
        chk.ok("page 1440: grid has room for mosaic covers", g.card_w >= 260 and g.cover_h >= 150, (g.card_w, g.cover_h))
        # page-level model carries cover width/height (task-46 contract)
        m0 = g._model.artists()[0]
        chk.eq("page 1440: model artist 0 has 6 cover_works with real dims",
               [(w.get("width"), w.get("height")) for w in m0.get("cover_works", [])], MIXED_SPECS)
        # Real QListView paint at non-zero option.rect: sample page pixels at
        # each mosaic tile center (catches missing card.x()/card.y() offsets).
        page_img = page.grab().toImage()
        vp_origin = g.viewport().mapTo(page, QPoint(0, 0))
        page_hits: list[str] = []
        for row_idx in (0, 1, 2, 4):
            model_artist = g._model.artists()[row_idx]
            vr = g.visualRect(g._model.index(row_idx, 0))
            layout = cover_mosaic_layout(card_cover_items(model_artist, 6), g.card_w, g.cover_h)
            cols = []
            for _i, rel in layout or []:
                px = vp_origin.x() + vr.x() + int(round(rel.center().x()))
                py = vp_origin.y() + vr.y() + int(round(rel.center().y()))
                cols.append(page_img.pixelColor(px, py).name())
            page_hits.append((row_idx, cols))
        chk.eq("page 1440 paint: row0 mixed tile centers = expected colors", page_hits[0][1], MIXED_COLORS)
        chk.eq("page 1440 paint: row1 4:3 mosaic tile centers = expected colors", page_hits[1][1], MIXED_COLORS)
        chk.eq("page 1440 paint: row2 six-wide tile centers = expected colors", page_hits[2][1], WIDE_COLORS)
        chk.eq("page 1440 paint: row4 two-tile centers = expected colors", page_hits[3][1], MIXED_COLORS[:2])
        # search/zoom interop still clean
        page._search.setText("混合")
        page._apply_view_now()
        pump(shell, page, ms=20, rounds=4)
        expect = sum(1 for a in api.artist_list if "混合" in a["name"])
        chk.eq(f"page 1440: search 混合 -> {expect} artists", g._model.rowCount(), expect)
        chk.contains("page 1440: count label reflects search", page._count_label.text(), f"当前显示 {expect} 位")
        page._search.setText("")
        page._apply_view_now()
        pump(shell, page, ms=20, rounds=4)
        chk.eq("page 1440: search cleared -> 12 artists again", g._model.rowCount(), 12)
        # Slider zoom with mosaic covers: 80% and 150% still fit
        from PyQt5.QtWidgets import QSlider
        slider = page.findChild(QSlider, "artistCoverZoom")
        chk.ok("page 1440: zoom slider found", slider is not None)
        if slider is not None:
            for z in (80, 150, 100):
                slider.setValue(z)
                pump(shell, page, ms=25, rounds=6)
                chk.ok(f"page 1440 zoom {z}%: no horizontal scrollbar", not g.horizontalScrollBar().isVisible())
                chk.ok(f"page 1440 zoom {z}%: card_w > 0 and last card fits",
                       g.card_w > 50 and g.visualRect(g._model.index(g._model.rowCount() - 1, 0)).right() <= g.viewport().width() + 1,
                       (g.card_w, g.viewport().width()))
            chk.eq("page 1440: zoom restored to 100", slider.value(), 100)
        page.grab().save(str(SHOT_DIR / "mosaic_covers_1440.png"))
        chk.ok("page 1440 screenshot saved", (SHOT_DIR / "mosaic_covers_1440.png").exists())

        # 2560 × 1440 full-page screenshot
        page.resize(2560, 1440)
        pump(shell, page, ms=30, rounds=12)
        chk.eq("page 2560: width", page.width(), 2560)
        chk.ok("page 2560: no horizontal scrollbar", not g.horizontalScrollBar().isVisible())
        g = page.grid
        last = g.visualRect(g._model.index(11, 0))
        chk.ok("page 2560: last card within viewport width",
               last.right() <= g.viewport().width() + 1, (last.right(), g.viewport().width()))
        chk.ok("page 2560: grid has room for mosaic covers", g.card_w >= 260 and g.cover_h >= 150, (g.card_w, g.cover_h))
        page.grab().save(str(SHOT_DIR / "mosaic_covers_2560.png"))
        chk.ok("page 2560 screenshot saved", (SHOT_DIR / "mosaic_covers_2560.png").exists())
    finally:
        _close_page(page)


def main() -> int:
    app = _make_app()
    chk = Check()
    original = _snapshot_settings()
    try:
        s = QSettings("ArtistCollector", "QtApp")
        s.remove("artists/coverZoom")
        s.sync()
        run_layout_tests(chk)
        run_paint_tests(chk)
        run_page_tests(chk, app)
        print(f"\nRESULT pass={chk.n} fail=0")
        print("screenshots: mosaic_covers_1440.png, mosaic_covers_2560.png")
        return 0
    except BaseException:
        traceback.print_exc()
        print(f"\nRESULT FAIL after {chk.n} checks")
        return 1
    finally:
        _restore_settings(original)
        try:
            p = ROOT / "tools" / "_tmp_mosaic_patch.py"
            if p.exists():
                p.unlink()
        except Exception:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
