# -*- coding: utf-8 -*-
"""Task-45 follow-up (user m18793): folder rail alignment checks.

Root cause (before): FolderRow._icon_rect added a 16px chevron slot only when
``has_children`` was true, so a parent folder and a leaf folder at the same depth
had different icon/text x positions. Fix: every row reserves the chevron slot
unconditionally (``_icon_rect`` x = 8 + depth * 18 + 16); leaf rows simply don't
paint a triangle there. ``_chevron_rect`` stays at 8 + depth * 18.

Run from repo root:
    QT_QPA_PLATFORM=offscreen QT_QPA_FONTDIR=C:/Windows/Fonts \
        python -X utf8 tools/test_qt_folder_align.py
"""
from __future__ import annotations

import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = Path(__file__).resolve().parent
for p in (str(ROOT), str(TOOLS)):
    if p not in sys.path:
        sys.path.insert(0, p)

from PyQt5.QtTest import QTest

from test_qt_artist_dialog import Check, _process_events
from test_qt_folder_delete import MAX_DEPTH, _artists, _make_app, _make_page, _tree
from qt_app.widgets.folder_rail import FolderRail, ROW_INDENT

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

SHOT_DIR = ROOT / "app" / "screenshots" / "qt" / "task45"

# Qt depth 0/1/2 (folder depth 1/2/3) expected icon left edge and text left edge.
EXPECTED_ICON_X = {0: 25.0, 1: 43.0, 2: 61.0}
EXPECTED_CHEVRON_X = {0: 8, 1: 26, 2: 44}
EXPECTED_TEXT_X = {0: 48, 1: 66, 2: 84}

# (label, depth, has_children) -- mixed built-ins, roots, parents and leaves at each depth.
EXPECTED_ROWS = [
    ("全部画师", 0, False),
    ("收藏", 0, False),
    ("置顶", 0, False),
    ("未分类", 0, False),
    ("画师", 0, False),
    ("穿搭", 0, False),
    ("Coser", 0, False),
    ("游戏/资讯", 0, False),
    ("萝莉", 0, True),
    ("二次元", 1, True),
    ("Q版", 1, False),
    ("日系厚涂", 2, False),
]


def _text_x(row) -> int:
    """Same formula as FolderRow.paintEvent."""
    return int(row._icon_rect().right()) + 8


def _chevron_interior_colors(row) -> list[tuple[str, int]]:
    """Render a row and return colour histogram inside its chevron slot.

    At depth 0 there are no guide lines, so a leaf row's slot interior is a solid
    background (one colour) while a parent row contains the triangle's anti-aliased
    muted colour(s). This proves leaf rows leave the reserved slot empty.
    """
    img = row.grab().toImage()
    cr = row._chevron_rect()
    counts: dict[str, int] = {}
    for y in range(cr.top() + 4, cr.bottom() - 4):
        for x in range(cr.left() + 4, cr.right() - 4):
            col = img.pixelColor(x, y).name()
            counts[col] = counts.get(col, 0) + 1
    return sorted(counts.items(), key=lambda kv: -kv[1])


def _assert_alignment(c: Check, rail: FolderRail, tag: str) -> None:
    rows = {r.label: r for r in rail._rows if r.label in dict((n, d) for n, d, _ in EXPECTED_ROWS)}
    for label, depth, has_children in EXPECTED_ROWS:
        r = rows.get(label)
        c.ok("%s: row %s exists" % (tag, label), r is not None, sorted(rows))
        if r is None:
            continue
        c.eq("%s: %s depth=%d" % (tag, label, depth), getattr(r, "depth", None), depth)
        c.eq("%s: %s has_children=%s" % (tag, label, has_children), bool(r.has_children), has_children)
        ir = r._icon_rect()
        cr = r._chevron_rect()
        c.eq("%s: %s icon x == %.0f" % (tag, label, EXPECTED_ICON_X[depth]), float(ir.x()), EXPECTED_ICON_X[depth])
        c.eq("%s: %s icon width 15" % (tag, label), float(ir.width()), 15.0)
        c.eq("%s: %s chevron slot x == %d" % (tag, label, EXPECTED_CHEVRON_X[depth]), cr.x(), EXPECTED_CHEVRON_X[depth])
        c.eq("%s: %s text x == %d" % (tag, label, EXPECTED_TEXT_X[depth]), _text_x(r), EXPECTED_TEXT_X[depth])

    # The actual bug: sibling rows at the same depth with/without children must line up.
    for parent_name, leaf_name, depth in (("萝莉", "穿搭", 0), ("二次元", "Q版", 1)):
        p, leaf = rows[parent_name], rows[leaf_name]
        c.eq("%s: same-depth pair %s/%s depth" % (tag, parent_name, leaf_name), (p.depth, leaf.depth), (depth, depth))
        c.eq("%s: %s(parent) and %s(leaf) icon x aligned" % (tag, parent_name, leaf_name),
             (float(p._icon_rect().x()), float(leaf._icon_rect().x())), (EXPECTED_ICON_X[depth], EXPECTED_ICON_X[depth]))
        c.eq("%s: %s(parent) and %s(leaf) chevron slots aligned" % (tag, parent_name, leaf_name),
             (p._chevron_rect().x(), leaf._chevron_rect().x()), (EXPECTED_CHEVRON_X[depth], EXPECTED_CHEVRON_X[depth]))
        c.eq("%s: %s(parent) and %s(leaf) text x aligned" % (tag, parent_name, leaf_name),
             (_text_x(p), _text_x(leaf)), (EXPECTED_TEXT_X[depth], EXPECTED_TEXT_X[depth]))
        c.eq("%s: same-depth icon vertical center aligned" % tag,
             round(p._icon_rect().center().y(), 3), round(leaf._icon_rect().center().y(), 3))
        # Leaf leaves the reserved chevron slot untouched; parent paints its triangle.
        leaf_cols = _chevron_interior_colors(leaf)
        c.ok("%s: %s(leaf) paints no triangle in reserved slot (one bg colour)" % (tag, leaf_name),
             len(leaf_cols) == 1, leaf_cols)
        c.ok("%s: %s(parent) paints triangle in same slot" % (tag, parent_name),
             len(_chevron_interior_colors(p)) >= 3, _chevron_interior_colors(p))

    # Indentation step is exactly ROW_INDENT (18px) for icons, slots and text.
    c.eq("%s: ROW_INDENT == 18" % tag, ROW_INDENT, 18)
    c.eq("%s: icon x step 18px (depth 0..2)" % tag,
         [float(rows[n]._icon_rect().x()) for n in ("穿搭", "Q版", "日系厚涂")],
         [25.0, 43.0, 61.0])
    c.eq("%s: text x step 18px (depth 0..2)" % tag,
         [_text_x(rows[n]) for n in ("穿搭", "Q版", "日系厚涂")],
         [48, 66, 84])
    c.eq("%s: chevron slot step 18px (depth 0..2)" % tag,
         [rows[n]._chevron_rect().x() for n in ("穿搭", "Q版", "日系厚涂")],
         [8, 26, 44])

    # Inline rename editor must follow the same aligned text column (-4px padding).
    for name, depth in (("Q版", 1), ("日系厚涂", 2)):
        r = rows[name]
        c.eq("%s: %s inline editor x follows aligned text" % (tag, name),
             r._editor_geometry().x(), max(4, _text_x(r) - 4))
        c.ok("%s: %s inline editor fits inside row" % (tag, name),
             r._editor_geometry().right() <= r.width() - 6, (r._editor_geometry(), r.width()))


def run_rail_geometry(c: Check) -> None:
    app = _make_app()
    rail = FolderRail()
    rail.resize(268, 760)
    rail.show()
    QTest.qWait(60)
    rail.set_data(_artists(), {"tree": _tree(), "max_depth": MAX_DEPTH}, selected=None)
    QTest.qWait(80)
    try:
        _assert_alignment(c, rail, "rail")
        SHOT_DIR.mkdir(parents=True, exist_ok=True)
        shot = SHOT_DIR / "folder_rail_aligned_268.png"
        c.ok("aligned rail screenshot saved", rail.grab().save(str(shot)) and shot.stat().st_size > 3000,
             (str(shot), shot.stat().st_size))
        # Expand/collapse keeps alignment stable (root chevron click collapses children).
        root_row = next(r for r in rail._rows if r.label == "萝莉")
        cr = root_row._chevron_rect()
        QTest.mouseClick(root_row, 1, pos=cr.center())
        QTest.qWait(50)
        c.ok("clicking chevron collapses parent (children hidden)", not any(r.label == "二次元" for r in rail._rows))
        c.eq("collapsed parent stays on aligned icon x", float(next(r for r in rail._rows if r.label == "萝莉")._icon_rect().x()), 25.0)
        QTest.mouseClick(next(r for r in rail._rows if r.label == "萝莉"), 1,
                         pos=next(r for r in rail._rows if r.label == "萝莉")._chevron_rect().center())
        QTest.qWait(50)
        c.ok("clicking chevron expands parent again", any(r.label == "二次元" for r in rail._rows))
        _assert_alignment(c, rail, "rail-after-toggle")
    finally:
        rail.close()
        _process_events()


def run_page_alignment(c: Check) -> None:
    page, shell, _api = _make_page(width=1440, height=900)
    try:
        _assert_alignment(c, page.rail, "page")
        c.ok("rail rows visible in page", all(r.isVisible() for r in page.rail._rows if r.label in (
            "全部画师", "萝莉", "穿搭", "二次元", "Q版", "日系厚涂")))
        SHOT_DIR.mkdir(parents=True, exist_ok=True)
        full = SHOT_DIR / "folder_rail_aligned_1440.png"
        c.ok("aligned 1440 page screenshot saved", page.grab().save(str(full)) and full.stat().st_size > 5000,
             (str(full), full.stat().st_size))
        crop = SHOT_DIR / "folder_rail_aligned_1440_rail.png"
        c.ok("aligned 1440 rail crop saved", page.rail.grab().save(str(crop)) and crop.stat().st_size > 3000,
             (str(crop), crop.stat().st_size))

        # Select a depth-2 row: all selection/indent geometry must remain on aligned columns.
        g = next(r for r in page.rail._rows if r.label == "日系厚涂")
        QTest.mouseClick(g, 1, pos=g.rect().center())
        QTest.qWait(60)
        sel = next(r for r in page.rail._rows if r.label == "日系厚涂")
        c.ok("grandchild row selected", bool(sel._selected))
        c.eq("selected grandchild icon remains aligned", float(sel._icon_rect().x()), 61.0)
        c.eq("selected grandchild text remains aligned", _text_x(sel), 84)
        c.eq("selected grandchild keeps chevron slot reserved", sel._chevron_rect().x(), 44)
        sel_cols = _chevron_interior_colors(sel)
        c.ok("selected leaf still paints no triangle", len(sel_cols) == 1, sel_cols)
        shot = SHOT_DIR / "folder_rail_aligned_selected_1440.png"
        c.ok("selected aligned page screenshot saved", page.grab().save(str(shot)) and shot.stat().st_size > 5000,
             (str(shot), shot.stat().st_size))

        # Narrower window (960) should not overflow the rail.
        page.resize(960, 720)
        QTest.qWait(80)
        c.ok("960 rail fits viewport width", page.rail.width() <= 270, page.rail.width())
        _assert_alignment(c, page.rail, "page-960")
        shot2 = SHOT_DIR / "folder_rail_aligned_960.png"
        c.ok("aligned 960 page screenshot saved", page.grab().save(str(shot2)) and shot2.stat().st_size > 5000,
             (str(shot2), shot2.stat().st_size))
        c.ok("no callback errors after alignment checks", not shell.callback_errors, shell.callback_errors[:1])
    finally:
        page.close()
        _process_events()


def main() -> int:
    app = _make_app()  # keep a strong ref; QApplication is destroyed if GC'd
    c = Check()
    tests = [("rail_geometry", run_rail_geometry), ("page_alignment", run_page_alignment)]
    for name, fn in tests:
        print("\n== %s ==" % name)
        before = c.n
        try:
            fn(c)
            print("-- %s: %d checks passed" % (name, c.n - before))
        except Exception:
            traceback.print_exc()
            print("FAILED in %s after %d checks" % (name, c.n - before))
            return 1
    print("\nRESULT pass=%d fail=0" % c.n)
    return 0


if __name__ == "__main__":
    sys.exit(main())
