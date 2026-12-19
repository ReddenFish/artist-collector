# -*- coding: utf-8 -*-
"""Round33 app-ui: detail dialog fixes (aspect-true gallery, header left, target autofill).

Run (offscreen is safe for the size checks; Windows platform is recommended for CJK text):
    python -X utf8 tools/test_qt_detail_ui_fixes.py
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import traceback
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = Path(__file__).resolve().parent
for p in (str(ROOT), str(TOOLS)):
    if p not in sys.path:
        sys.path.insert(0, p)
os.environ.setdefault("QT_QPA_PLATFORM", "windows")

from PyQt5.QtCore import QPoint, Qt
from PyQt5.QtGui import QColor, QPixmap
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QLabel, QPushButton, QWidget

from test_qt_artist_dialog import (
    ART_ID, Check, FakeAPI, FakeShell, _process_events, drain,
)

from qt_app.widgets import artist_dialog as ad
from qt_app.widgets.artist_dialog import (
    ArtistDetailDialog, WorkCard, WorkGrid, _work_aspect,
)
from qt_app.widgets.detail_parts import normalize_target

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

SHOT_DIR = ROOT / "app" / "screenshots" / "qt" / "round33"
SHOT_DIR.mkdir(parents=True, exist_ok=True)

# puccho 的真实尺寸（取自 data 缓存；不访问网络/真实 data）。
PUCCHO_RAW = [
    (2188, 4096), (2188, 4096), (1346, 2692),
    (1577, 4096), (2253, 4096), (635, 903),
]
COLORS = ["#c25450", "#4f86c6", "#58a06a", "#b68843", "#8d6bb8", "#3c8f96"]


def puccho_works(prefix="puccho"):
    out = []
    for i, (w, h) in enumerate(PUCCHO_RAW):
        out.append({
            "id": "%s-w%d" % (prefix, i + 1),
            "title": "puccho 作品 %d" % (i + 1),
            "image": "%s_work_%d.jpg" % (prefix, i + 1),
            "source": "twitter" if prefix == "puccho" else "eagle",
            "date": "2026-12-0%d" % (i + 2),
            "likes": 1000 + i,
            "width": w,
            "height": h,
            "page_count": 1,
        })
    return out


class ColorImages:
    """In-memory image store: every ref renders a deterministic solid pixmap."""

    def __init__(self):
        self.requests = []

    def _pm(self, ref, w, h):
        w, h = max(1, int(w)), max(1, int(h))
        idx = sum(ord(ch) for ch in str(ref)) % len(COLORS)
        pm = QPixmap(w, h)
        pm.fill(QColor(COLORS[idx]))
        return pm

    def placeholder(self, w, h, kind=None):
        pm = QPixmap(max(1, int(w)), max(1, int(h)))
        pm.fill(QColor("#273746"))
        return pm

    def pixmap(self, ref, w, h, callback=None, owner=None):
        self.requests.append((str(ref), int(w), int(h)))
        pm = self._pm(ref, w, h)
        if callable(callback):
            callback(pm)
        return pm


class DetailAPI(FakeAPI):
    def __init__(self, *, works=None, reps=None, suggestions=None,
                 eagle_works=None, artist_patch=None):
        super().__init__()
        self.suggestions = deepcopy(suggestions or {})
        self.eagle_works_data = deepcopy(eagle_works or [])
        if artist_patch:
            self.artist_data.update(deepcopy(artist_patch))
        if works is not None:
            self.works = deepcopy(works)
        if reps is not None:
            self.artist_data["representative_works"] = deepcopy(reps)
        self.artist_data.pop("cover_works", None)

    def artist(self, artist_id):
        res = super().artist(artist_id)
        res["artist"] = deepcopy(self.artist_data)
        res["crawler_works"] = deepcopy(self.works)
        res["crawler_suggestions"] = deepcopy(self.suggestions)
        if self.eagle_works_data:
            res["eagle_works"] = deepcopy(self.eagle_works_data)
        return res

    def categories(self):
        self._rec("get", "/api/categories")
        return {"ok": True, "groups": [], "counts": {}, "custom_items": [], "main_tag_labels": {}}


def settle(dlg, shell, ms=180):
    QTest.qWait(ms)
    _process_events()
    drain(shell, dlg)
    QTest.qWait(40)
    _process_events()
    drain(shell, dlg)


def make_detail(api, images, tmpdir, width=1440, height=900):
    shell = FakeShell(api, images)
    dlg = ArtistDetailDialog(
        api, api.artist_data["id"], artist=deepcopy(api.artist_data),
        shell=shell, images=images, data_dir=tmpdir,
    )
    drain(shell, dlg)
    settle(dlg, shell, 80)
    dlg.resize(width, height)
    dlg.show()
    settle(dlg, shell, 220)
    return dlg, shell


def _close(dlg):
    try:
        dlg.close()
    except Exception:
        pass
    _process_events()


def save_grab(widget, name, c):
    out = SHOT_DIR / name
    pm = widget.grab()
    ok = pm.save(str(out))
    c.ok("截图 %s 保存" % name, ok and out.exists() and out.stat().st_size > 5000,
         out.stat().st_size if out.exists() else 0)
    return out


def _aspect_checks(c, prefix, cards, width_limit=None):
    """每张卡：显示比例与真实比例误差 <= 取整 1px 的误差；不越界；不拉伸。"""
    for i, card in enumerate(cards):
        r = float(card._aspect)
        w, ih = int(card.width()), int(card._ih)
        inner = w - 2 * WorkCard.PAD
        expected_w = max(2 * WorkCard.PAD + 12, int(round(r * ih)) + 2 * WorkCard.PAD)
        c.ok("%s 卡%d 宽度按真实比例取整（无行尾拉伸）" % (prefix, i),
             w == expected_w, "w=%d expected=%d r=%.4f ih=%d" % (w, expected_w, r, ih))
        err = abs(inner / max(1, ih) - r)
        c.ok("%s 卡%d 显示宽高比=%0.4f 原图=%0.4f 误差<=1px" % (prefix, i, inner / max(1, ih), r),
             err <= (0.5 / max(1, ih)) + 1e-9, "err=%.5f ih=%d" % (err, ih))
        c.ok("%s 卡%d 高度按比例计算" % (prefix, i),
             int(card.height()) == ih + WorkCard.CHROME,
             "h=%d ih=%d chrome=%d" % (card.height(), ih, WorkCard.CHROME))
        c.ok("%s 卡%d 已显示缩略图且显示框=请求框" % (prefix, i),
             card.thumb.width() == inner and card.thumb.height() == ih,
             "%dx%d vs %dx%d" % (card.thumb.width(), card.thumb.height(), inner, ih))
        pm = card.thumb.pixmap()
        c.ok("%s 卡%d 真实图片像素已加载且比例正确" % (prefix, i),
             pm is not None and not pm.isNull() and pm.width() == inner and pm.height() == ih,
             "pm=%sx%s vs %dx%d" % (pm.width() if pm else None, pm.height() if pm else None, inner, ih))
        if width_limit is not None:
            right = card.mapTo(card.parentWidget(), QPoint(card.width(), 0)).x()
            c.ok("%s 卡%d 不越过父容器右边界" % (prefix, i),
                 right <= width_limit, "right=%d limit=%d" % (right, width_limit))


def run_grid_layout(c):
    print("\n== grid justified layout with real puccho ratios ==")
    store = ColorImages()
    grid = WorkGrid(store, puccho_works(), lambda i: None, lambda: (0, 5000))
    grid.resize(1440, 900)
    grid.show()
    _process_events()
    QTest.qWait(80)
    _process_events()
    for width in (600, 680, 760, 900, 1020, 1180, 1300, 1440, 1920):
        grid.resize(width, 900)
        _process_events()
        QTest.qWait(30)
        grid._relayout()
        QTest.qWait(40)
        _process_events()
        placements, total = grid._compute_placements(grid.width())
        c.eq("%d: 6 张全部排布" % width, len(placements), 6)
        cards = [p[0] for p in placements]
        c.eq("%d: 卡片对象与 _cards 一致" % width, cards, list(grid._cards))
        # 行内 y 相同、行间不重叠、x 递增、右边界不越界。
        rows = {}
        for i, (card, x, y, w, ih) in enumerate(placements):
            rows.setdefault((y, ih), []).append((x, w))
            c.ok("%d: 卡%d 位于 WorkGrid 内" % (width, i),
                 x >= 0 and x + w <= grid.width(), "x=%d w=%d grid=%d" % (x, w, grid.width()))
        xs_in_rows_ok = True
        for (y, ih), spans in rows.items():
            spans.sort()
            prev_end = -1
            for x, w in spans:
                if x < prev_end:
                    xs_in_rows_ok = False
                prev_end = x + w
        c.ok("%d: 同行卡片不重叠" % width, xs_in_rows_ok)
        c.ok("%d: 每行高度一致且行数合理" % width, 1 <= len(rows) <= 3, len(rows))
        c.eq("%d: 卡片 _w/_ih 与排布一致" % width,
             [(int(card.width()), int(card._ih)) for card, _x, _y, w, ih in placements],
             [(int(w), int(ih)) for _card, _x, _y, w, ih in placements])
        _aspect_checks(c, "%d" % width, cards, grid.width())
        # 明确回归：最后一张不能被拉成整行剩余宽度（旧 bug 的主要表现）。
        last = placements[-1][0]
        r = float(last._aspect)
        c.ok("%d: 最后一张宽 <= 按比例宽（未拉伸）" % width,
             int(last.width()) <= int(round(r * last._ih)) + 2 * WorkCard.PAD + 1,
             "last_w=%d ratio_w=%.1f" % (last.width(), r * last._ih))
        c.ok("%d: 高度 forWidth 为正" % width, grid.heightForWidth(grid.width()) > 0)
    grid.close()


def run_reps_and_autofill(c, tmpdir):
    print("\n== representative fallback + target suggestions ==")
    api = DetailAPI(
        works=[],
        reps=puccho_works(),
        suggestions={"twitter": ["pucchoillust"], "pixiv": ["22334948"]},
        artist_patch={
            "platform": "twitter", "name": "puccho", "pixiv_id": "",
            "profile_url": "https://x.com/pucchoillust",
            "twitter_id": "pucchoillust",
            "crawler_targets": {}, "crawler_active": False, "crawler_count": 0,
            "social_links": [{"label": "Twitter", "url": "https://x.com/pucchoillust"}],
        },
    )
    api.artist_data.pop("pixiv_id", None)
    images = ColorImages()
    dlg, shell = make_detail(api, images, tmpdir)
    before_patch, before_post = len(api.of("patch")), len(api.of("post"))
    try:
        # 没有完整作品 → 中栏显示代表作；使用等高瀑布流，不固定裁切。
        c.ok("代表作回退：_mid_reps_grid 已构建", dlg._mid_reps_grid is not None)
        c.ok("代表作回退：_work_grid 为空", dlg._work_grid is None)
        cards = list(dlg._mid_reps_grid._cards) if dlg._mid_reps_grid is not None else []
        c.eq("代表作 6 张 puccho 全部展示", len(cards), 6)
        c.ok("代表作卡片均非隐藏", all(card.isVisible() for card in cards))
        for i, card in enumerate(cards):
            card.load_image()
        QTest.qWait(120)
        _process_events()
        settle(dlg, shell, 80)
        _aspect_checks(c, "代表作", cards)
        c.ok("代表作截图保存", save_grab(dlg, "detail_reps_puccho_1440.png", c).exists())
        # 每张真实尺寸都参与排布（宽图更宽、窄图更窄）。
        c.ok("混合/超窄代表作宽度有差异（非等宽裁切）",
             len({card.width() for card in cards}) >= 4,
             sorted(card.width() for card in cards))

        # 自动填充：空目标从 suggestions 带入；不写后端、不标脏。
        twitter = dlg._target_rows["twitter"]["edit"].text()
        pixiv = dlg._target_rows["pixiv"]["edit"].text()
        c.eq("空 twitter 目标自动带入建议", twitter, normalize_target("twitter", "pucchoillust"))
        c.eq("空 pixiv 目标自动带入建议", pixiv, "22334948")
        c.ok("自动填充不标 targets_dirty", dlg._targets_dirty is False)
        c.ok("自动填充不触发 PATCH/POST（不自动保存）",
             len(api.of("patch")) == before_patch and len(api.of("post")) == before_post,
             (api.of("patch"), api.of("post")))
        c.ok("自动填充后目标无错误", not dlg._target_errors.get("twitter") and not dlg._target_errors.get("pixiv"))

        # 用户清空后：刷新/重载/旧 pixiv_id 都不应回填。
        dlg._target_rows["twitter"]["edit"].setText("")
        dlg._target_rows["pixiv"]["edit"].setText("")
        _process_events()
        c.ok("用户清空会标脏", dlg._targets_dirty is True)
        c.ok("用户清空记录 touched", "twitter" in dlg._target_user_touched and "pixiv" in dlg._target_user_touched)
        dlg._targets_dirty = False  # 模拟保存空目标后再次轮询/刷新
        dlg._populate_target_inputs(dlg.artist)
        dlg._maybe_autofill_pixiv_target()
        QTest.qWait(30)
        _process_events()
        c.eq("清空后刷新不回填 twitter", dlg._target_rows["twitter"]["edit"].text(), "")
        c.eq("清空后刷新不回填 pixiv（建议/旧 id）", dlg._target_rows["pixiv"]["edit"].text(), "")
        c.ok("清空后仍不标脏", dlg._targets_dirty is False)
    finally:
        _close(dlg)

    # 已保存目标优先于 suggestions；旧目标不覆盖。
    api2 = DetailAPI(
        works=[], reps=puccho_works(),
        suggestions={"twitter": ["should_not_replace"], "pixiv": ["99999999"]},
        artist_patch={
            "platform": "twitter", "name": "已保存目标", "pixiv_id": "11111111",
            "crawler_targets": {"twitter": ["saved_user"], "pixiv": ["11111111"]},
            "crawler_active": True,
        },
    )
    dlg2, shell2 = make_detail(api2, ColorImages(), tmpdir)
    try:
        c.eq("已保存 twitter 目标不被建议覆盖", dlg2._target_rows["twitter"]["edit"].text(), "saved_user")
        c.eq("已保存 pixiv 目标不被建议/pixiv_id 覆盖", dlg2._target_rows["pixiv"]["edit"].text(), "11111111")
        c.ok("已保存目标加载后不标脏、不自动 POST", dlg2._targets_dirty is False and not api2.of("post"))
    finally:
        _close(dlg2)

    # 移出爬虫：清空目标 + suppress；重新加载后 suggestions 也不能悄悄回填。
    api3 = DetailAPI(
        works=[], reps=puccho_works(),
        suggestions={"pixiv": ["22334948"], "twitter": ["pucchoillust"]},
        artist_patch={
            "id": "pixiv_22334948", "platform": "pixiv", "name": "puccho",
            "pixiv_id": "22334948", "crawler_targets": {},
            "crawler_active": True, "crawler_count": 6,
        },
    )
    dlg3, shell3 = make_detail(api3, ColorImages(), tmpdir)
    try:
        c.eq("移出前建议先带入 pixiv", dlg3._target_rows["pixiv"]["edit"].text(), "22334948")
        c.eq("移出前建议先带入 twitter", dlg3._target_rows["twitter"]["edit"].text(), "pucchoillust")
        dlg3._confirm = lambda *a, **k: True
        dlg3._remove_from_crawler()
        settle(dlg3, shell3, 200)
        c.ok("移出爬虫后 suppress 标记生效", dlg3._target_suggestions_suppressed is True)
        c.eq("移出爬虫后所有目标为空", [dlg3._target_rows[p]["edit"].text() for p in ("pixiv", "twitter")], ["", ""])
        c.ok("移出爬虫会 DELETE", len(api3.of("delete", "/api/crawler/pixiv_22334948")) == 1)
        c.eq("移出爬虫不会自动 POST/PATCH", (len(api3.of("post")), len(api3.of("patch"))), (0, 0))
        c.eq("移出后重新加载详情仍不回填 pixiv", dlg3._target_rows["pixiv"]["edit"].text(), "")
        c.eq("移出后重新加载详情仍不回填 twitter", dlg3._target_rows["twitter"]["edit"].text(), "")
        # 旧 pixiv_id 自动填充路径单独验证：用户清空后即使 _pixiv_autofill_done 重置也不回填。
        dlg3._target_suggestions_suppressed = False
        dlg3._pixiv_autofill_done = False
        dlg3._target_user_touched.add("pixiv")
        dlg3._maybe_autofill_pixiv_target()
        c.eq("用户清空过的 pixiv 不被旧 pixiv_id 回填", dlg3._target_rows["pixiv"]["edit"].text(), "")
    finally:
        _close(dlg3)


def _layout_widgets(layout):
    out = []
    if layout is None:
        return out
    for i in range(layout.count()):
        it = layout.itemAt(i)
        w = it.widget()
        if w is not None:
            out.append(w)
        sub = it.layout()
        if sub is not None:
            out.extend(_layout_widgets(sub))
    return out


def _descendants(widgets):
    out = set()
    for w in widgets:
        out.add(w)
        out.update(w.findChildren(QWidget))
    return out


def run_header_and_eagle(c, tmpdir):
    print("\n== header left column + Eagle gallery ==")
    api = DetailAPI(
        works=[],
        reps=puccho_works("reps"),
        eagle_works=puccho_works("eagle"),
        artist_patch={
            "platform": "pixiv", "name": "puccho 测试", "pixiv_id": "22334948",
            "main_tag": "插画师", "sub_tags": ["人物插画", "日系", "厚涂"],
            "style_tags": ["厚涂", "赛璐璐/平涂"],
            "eagle_folder_id": "eagle-1",
            "crawler_targets": {"pixiv": ["22334948"]},
            "crawler_active": True, "crawler_count": 0,
        },
    )
    images = ColorImages()
    dlg, shell = make_detail(api, images, tmpdir)
    try:
        c.ok("弹窗为 header 宽屏布局", bool(dlg._header_mode))
        cols = dlg._left_cols or {}
        c.ok("_left_cols 包含 a/b/c 三列", set(cols.keys()) >= {"a", "b", "c"}, list(cols.keys()))
        a_set = _descendants(_layout_widgets(cols.get("a")))
        b_set = _descendants(_layout_widgets(cols.get("b")))
        a_labels = [w for w in a_set if isinstance(w, QLabel)]
        c.eq("A 列不再有只读主标签 dtMainTag", len([w for w in a_labels if w.objectName() == "dtMainTag"]), 0)
        c.eq("A 列不再有只读细分标签 dtSubTag", len([w for w in a_labels if w.objectName() == "dtSubTag"]), 0)
        c.eq("A 列不再有只读空标签占位", len([w for w in a_labels if w.objectName() in ("dtSubTagEmpty", "dtSubTagLabel")]), 0)
        full_label_texts = [w.text() for w in _descendants([dlg]).__iter__() if isinstance(w, QLabel)]
        # 这三枚只读行（画师 / 细分 / 人物插画 …）在头部模式不应存在。
        c.ok("A 列只保留姓名/平台/头像/收藏等操作（存在 dtProfileName）",
             any(isinstance(w, QLabel) and w.objectName() == "dtProfileName" for w in a_set))
        chips = [w for w in dlg.findChildren(QPushButton) if w.objectName() == "dtTaxChip"]
        c.ok("可编辑分类 chips 仍保留（>=3）", len(chips) >= 3, len(chips))
        c.ok("分类 chips 全部可见", all(ch.isVisibleTo(dlg) for ch in chips),
             [ch.text() for ch in chips if not ch.isVisibleTo(dlg)])
        c.ok("分类 chips 全部位于 B 列而非 A 列",
             all(ch in b_set and ch not in a_set for ch in chips),
             [(ch.text(), ch in a_set, ch in b_set) for ch in chips])
        # A 列底部第一排控件应是收藏/置顶/大师评级，而不是只读标签。
        a_buttons = [w for w in a_set if isinstance(w, QPushButton)]
        c.ok("A 列含收藏/置顶/大师评级按钮", len(a_buttons) >= 3, [b.text() for b in a_buttons])
        save_grab(dlg, "detail_header_left_1440.png", c)

        # Eagle 画廊：eagle_works 优先进入 WorkGrid；真实比例 + 不越界 + 填充宽度。
        grid = dlg._work_grid
        c.ok("Eagle 模式已构建 WorkGrid", grid is not None)
        if grid is not None:
            c.eq("Eagle 画廊标题", dlg.mid_title.text(), "Eagle 作品")
            cards = list(grid._cards)
            c.eq("Eagle 6 张全部展示", len(cards), 6)
            for card in cards:
                card.load_image()
            QTest.qWait(160)
            _process_events()
            settle(dlg, shell, 120)
            _aspect_checks(c, "Eagle", cards, grid.width())
            used = max(card.x() + card.width() for card in cards)
            c.ok("Eagle 首行大图在 1440 下铺满大部分宽度（非缩在左侧）",
                 used >= int(grid.width() * 0.8), "used=%d grid=%d" % (used, grid.width()))
            c.ok("Eagle 画廊截图保存", save_grab(dlg, "detail_eagle_puccho_1440.png", c).exists())
    finally:
        _close(dlg)

    # 960 窄屏：左列不溢出，chips 仍可见。
    images2 = ColorImages()
    api2 = DetailAPI(works=[], reps=puccho_works("reps"), artist_patch={
        "platform": "pixiv", "name": "puccho 窄屏测试", "pixiv_id": "22334948",
        "main_tag": "插画师", "sub_tags": ["人物插画", "日系", "厚涂"],
        "crawler_targets": {"pixiv": ["22334948"]}, "crawler_active": True,
    })
    dlg2, shell2 = make_detail(api2, images2, tmpdir, width=960, height=760)
    try:
        c.ok("960 弹窗宽度合理（>=900 且 <= 1020）", 900 <= dlg2.width() <= 1020, dlg2.width())
        c.eq("960 代表作仍展示 6 张", len(dlg2._mid_reps_grid._cards) if dlg2._mid_reps_grid else 0, 6)
        save_grab(dlg2, "detail_reps_puccho_960.png", c)
    finally:
        _close(dlg2)


def main():
    app = QApplication.instance() or QApplication(sys.argv)
    c = Check()
    tmpdir = tempfile.mkdtemp(prefix="qt_detail_ui_fixes_")
    tests = [
        ("grid_layout", run_grid_layout),
        ("reps_and_autofill", lambda cc: run_reps_and_autofill(cc, tmpdir)),
        ("header_and_eagle", lambda cc: run_header_and_eagle(cc, tmpdir)),
    ]
    try:
        for name, fn in tests:
            before = c.n
            print("\n== %s ==" % name)
            try:
                fn(c)
                print("-- %s: %d checks passed" % (name, c.n - before))
            except Exception:
                traceback.print_exc()
                print("FAILED in %s after %d checks" % (name, c.n - before))
                return 1
        print("\nRESULT pass=%d fail=0" % c.n)
        return 0
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
