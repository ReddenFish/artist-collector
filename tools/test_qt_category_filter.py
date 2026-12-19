# -*- coding: utf-8 -*-
"""Offscreen tests for qt_app/widgets/category_filter.py (no network, no real data).

Run from repo root:
    python -X utf8 tools/test_qt_category_filter.py

Covers main tabs + secondary tag filtering (OR within a group, AND across
groups), counts/summary/clear, dynamic artists/categories updates (including
the runtime-rebuild layout regression), and layout/wrapping at 1440/960/700.
"""
from __future__ import annotations

import os
import sys
import time
import traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.path.isdir("C:/Windows/Fonts"):
    os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PyQt5.QtCore import QPoint, Qt  # noqa: E402
from PyQt5.QtTest import QTest  # noqa: E402
from PyQt5.QtWidgets import QApplication, QVBoxLayout, QWidget  # noqa: E402

from qt_app.theme import apply_app_theme  # noqa: E402
from qt_app.widgets.category_filter import CategoryFilter, is_crawled_artist  # noqa: E402

SHOT_DIR = ROOT / "app" / "screenshots" / "qt" / "subcats"

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

PASS = 0
FAIL: list[str] = []


def check(cond, label: str, extra: str = "") -> bool:
    global PASS
    if cond:
        PASS += 1
    else:
        FAIL.append(label + ((" :: " + str(extra)) if extra else ""))
        print("  FAIL", label, extra, flush=True)
    return bool(cond)


def eq(got, want, label: str) -> bool:
    return check(got == want, label, f"got={got!r} want={want!r}")


def make_artist(i, name, main_tag, subs=None, **extra):
    a = {
        "id": f"a{i:02d}",
        "name": name,
        "main_tag": main_tag,
        "sub_tags": list(subs or []),
        "is_favorite": False,
        "is_pinned": False,
        "folder_id": "",
        "platform": "pixiv",
        "tags": [],
    }
    a.update(extra)
    return a


def make_artists():
    return [
        make_artist(0, "Komachan", "插画师", ["人物插画", "日系"], is_favorite=True,
                    crawler_count=18, crawler_active=True),
        # 有抓取目标 / 平台作品数，但没有已抓取作品（crawler_count=0）：不算已爬取。
        make_artist(1, "蕾克Rike", "插画师", ["人物插画", "暗黑/哥特"],
                    crawler_active=True, work_count=504, crawler_targets={"pixiv": "123"}),
        make_artist(2, "rucaco", "插画师", ["日系", "清新/治愈"]),
        make_artist(3, "Aira", "插画师", ["人物插画", "日系"]),
        make_artist(4, "雨沐子", "插画师", ["纯场景", "日系"]),
        make_artist(5, "ぶろさん", "插画师", ["人物插画", "厚涂"]),
        make_artist(6, "矿壳体", "插画师", ["人物插画", "日系", "同人"], is_pinned=True),
        make_artist(7, "虚空领主", "插画师", ["人物插画", "日系"]),
        make_artist(8, "纯场景画师", "插画师", ["纯场景"]),
        make_artist(9, "自定义画师", "插画师", ["自定义题材", "日系"]),
        make_artist(10, "穿搭A", "穿搭", [], crawler_count=7),
        make_artist(11, "穿搭B", "穿搭", []),
        make_artist(12, "CoserA", "Coser", ["人物插画"]),
        make_artist(13, "游戏A", "游戏/资讯", []),
        make_artist(14, "空标签", "", []),
        make_artist(15, "未知标签", "其他", []),
    ]


PAYLOAD = {
    "main_tag_labels": {
        "插画师": "画师",
        "穿搭": "穿搭",
        "Coser": "Coser",
        "游戏/资讯": "游戏/资讯",
        "未分类": "未分类",
    },
    "groups": [
        {"key": "subject", "label": "内容题材", "items": [
            {"name": "人物插画"}, {"name": "纯场景"}, {"name": "人物场景"},
        ]},
        {"key": "style", "label": "画风", "items": [
            {"name": "日系"}, {"name": "暗黑/哥特"}, {"name": "厚涂"},
            {"name": "同人"}, {"name": "清新/治愈"},
        ]},
    ],
    "custom_items": ["自定义题材"],
}

# Fuller tag set for layout/wrapping screenshots (mirrors the real API's
# 11 content + 15 style chips; only the fake artists' tags have nonzero counts).
UI_PAYLOAD = {
    "main_tag_labels": PAYLOAD["main_tag_labels"],
    "groups": [
        {"key": "subject", "label": "内容题材", "items": [
            {"name": "人物插画"}, {"name": "人物场景"}, {"name": "人物立绘"},
            {"name": "纯场景"}, {"name": "概念设计"}, {"name": "同人"},
            {"name": "原创"}, {"name": "Q版/萌系"}, {"name": "机械/科幻"},
            {"name": "奇幻/怪兽"}, {"name": "漫画/分镜"},
        ]},
        {"key": "style", "label": "画风", "items": [
            {"name": "日系"}, {"name": "厚涂"}, {"name": "赛璐璐/平涂"},
            {"name": "水彩/绘本"}, {"name": "极简/线稿"}, {"name": "暗黑/哥特"},
            {"name": "复古/怀旧"}, {"name": "时尚/潮流"}, {"name": "清新/治愈"},
            {"name": "写实"},
        ]},
    ],
    "custom_items": ["自定义题材"],
}


def ids(arts):
    return [a["id"] for a in arts]


def run():
    global PASS
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    apply_app_theme(app)

    artists = make_artists()
    changes = []
    f = CategoryFilter()
    f.categoryChanged.connect(lambda m, s: changes.append((m, list(s))))
    ok = f.update_categories(PAYLOAD, emit=False)
    check(ok, "update_categories payload accepted")
    f.set_artists(artists)
    QTest.qWait(60)

    # ---- initial counts / labels ---------------------------------------
    eq(f.total, 16, "total artists")
    eq(f.selected_main, "", "initial main is all")
    eq(f.selected_subs, [], "initial no subs")
    eq(f.has_active_filters(), False, "initially no active filter")
    eq(f.active_condition_count(), 0, "initially zero active conditions")
    eq(f.summary_text(), "", "initially empty summary")
    eq(f.result_count(), 16, "result_count all")
    eq(f.main_count("插画师"), 10, "illustrator main count")
    eq(f.main_count("穿搭"), 2, "outfit main count")
    eq(f.main_count("Coser"), 1, "coser main count")
    eq(f.main_count("游戏/资讯"), 1, "games main count")
    eq(f.main_count("未分类"), 2, "unclassified (empty+unknown) main count")
    eq(f.main_tab_buttons["插画师"].text(), "画师 10", "main label maps to 画师")
    check(str(f.main_tab_buttons["插画师"].property("catActive")) == "false",
          "all tab not active initially")
    check(not f.main_tab_buttons["插画师"].isHidden(), "main tab not explicitly hidden")
    check(f.heightForWidth(f.width()) >= 44, "initial heightForWidth >= 44",
          f"hfw={f.heightForWidth(f.width())}")
    eq(len(changes), 0, "no signals during initial load")

    # ---- 「已爬取」 quick filter (crawler_count > 0) -------------------
    check(is_crawled_artist({"crawler_count": 18}), "helper: positive int => crawled")
    check(is_crawled_artist({"crawler_count": "7"}), "helper: numeric string => crawled")
    for bad in ({"crawler_count": 0}, {"crawler_count": -2}, {"crawler_count": None},
                {"crawler_count": True}, {"crawler_count": "x"}, {}, None):
        check(not is_crawled_artist(bad), f"helper: not crawled for {bad!r}")
    check(not is_crawled_artist({"crawler_active": True, "work_count": 500}),
          "helper: active/work_count without crawler_count is not crawled")
    eq(f.crawled_only, False, "crawled filter off initially")
    eq(f.crawled_count, 2, "crawled_count = artists with crawler_count > 0 (2)")
    check(f.crawled_btn is not None, "crawled toggle exists")
    check(not f.crawled_btn.isHidden(), "crawled toggle not hidden")
    eq(f.crawled_btn.objectName(), "catCrawledToggle", "crawled toggle objectName")
    eq(str(f.crawled_btn.property("catRole")), "crawled", "crawled toggle role")
    check(str(f.crawled_btn.property("catActive")) == "false", "crawled toggle inactive")
    check(str(f.crawled_btn.property("catZero")) == "false", "crawled toggle nonzero")
    eq(f.crawled_btn.text(), "已爬取 2", "crawled toggle shows real count")
    check("2 位" in f.crawled_btn.accessibleName(), "crawled accessible name mentions count",
          f.crawled_btn.accessibleName())
    check("未选中" in f.crawled_btn.accessibleName(), "crawled accessible name inactive")
    check("crawler_count > 0" in f.crawled_btn.toolTip(), "crawled tooltip explains criterion",
          f.crawled_btn.toolTip())
    eq(f.matches(artists[0]), True, "crawled artist matches default filter")
    eq(f.matches(artists[1]), True, "active-only artist matches default filter")
    eq(f.summary_text(), "", "crawled filter does not change initial summary")
    eq(f.current_filters()["crawled_only"], False, "filters payload crawled_only false")

    # 点击真实按钮 → 只显示 2 位已爬取（a00/a10）
    f.crawled_btn.click()
    QTest.qWait(40)
    eq(f.crawled_only, True, "click crawled toggle turns filter on")
    eq(f.result_count(), 2, "crawled only => 2 results")
    eq(ids(f.filter_artists(artists)), ["a00", "a10"], "crawled only ids")
    eq(f.summary_text(), "已爬取 · 1 项", "crawled summary alone")
    eq(f.active_condition_count(), 1, "crawled counts as one active condition")
    eq(f.has_active_filters(), True, "crawled-only is an active filter")
    eq(f.current_filters()["crawled_only"], True, "filters payload crawled_only true")
    eq(f.filters()["crawled_only"], True, "filters alias payload crawled_only true")
    check(str(f.crawled_btn.property("catActive")) == "true", "crawled toggle active")
    check(str(f.crawled_btn.property("catZero")) == "false", "crawled toggle still nonzero")
    check("已选中" in f.crawled_btn.accessibleName(), "crawled accessible name active")
    check("已选中" in f.crawled_btn.toolTip(), "crawled tooltip active")

    # 叠加主分类：已爬取 ∩ 画师 => a00
    n_crawl = len(changes)
    f.main_tab_buttons["插画师"].click()
    eq(f.crawled_only, True, "main select keeps crawled filter")
    eq(f.selected_main, "插画师", "main select works with crawled filter")
    eq(f.result_count(), 1, "crawled ∩ 插画师 => 1")
    eq(ids(f.filter_artists(artists)), ["a00"], "crawled + main ids")
    eq(f.summary_text(), "画师 · 已爬取 · 2 项", "summary crawled + main")
    eq(f.active_condition_count(), 2, "conditions crawled + main")
    eq(len(changes), n_crawl + 1, "main click emits once with crawled active")
    # 已爬取 ∩ 穿搭 => a10
    f.main_tab_buttons["穿搭"].click()
    eq(f.result_count(), 1, "crawled ∩ 穿搭 => 1")
    eq(ids(f.filter_artists(artists)), ["a10"], "crawled + 穿搭 ids")
    eq(f.summary_text(), "穿搭 · 已爬取 · 2 项", "summary crawled + 穿搭")

    # 叠加二级标签：已爬取 ∩ 画师 ∩ 日系 => a00
    f.main_tab_buttons["插画师"].click()
    f.toggle_subtag("日系")
    eq(f.result_count(), 1, "crawled ∩ 画师 ∩ 日系 => 1")
    eq(f.summary_text(), "画师 · 已爬取 · 日系 · 3 项", "summary crawled + main + sub")
    eq(f.active_condition_count(), 3, "conditions crawled + main + sub")
    eq(f.crawled_only, True, "subtag does not drop crawled")
    # 已爬取 ∩ 画师 ∩ 纯场景（无已爬取画师有该标签）=> 空结果，但仍激活可恢复
    f.toggle_subtag("日系")
    f.toggle_subtag("纯场景")
    eq(f.selected_subs, ["纯场景"], "sub selection changed to 纯场景")
    eq(f.result_count(), 0, "crawled ∩ 画师 ∩ 纯场景 => 0")
    eq(f.has_active_filters(), True, "empty crossed filter stays active")
    eq(f.summary_text(), "画师 · 已爬取 · 纯场景 · 3 项", "summary on empty crossed filter")

    # 关闭已爬取：保留画师/纯场景 → 恢复 2 位（a04/a08）
    f.crawled_btn.click()
    QTest.qWait(40)
    eq(f.crawled_only, False, "second crawled click turns filter off")
    eq(f.result_count(), 2, "turning crawled off restores 2 for 画师 ∩ 纯场景")
    eq(ids(f.filter_artists(artists)), ["a04", "a08"], "restored ids after crawled off")
    eq(f.summary_text(), "画师 · 纯场景 · 2 项", "summary after crawled off")
    eq(f.active_condition_count(), 2, "conditions after crawled off")
    check(str(f.crawled_btn.property("catActive")) == "false", "crawled toggle inactive again")

    # 公共 API 的无用重复操作不 emit
    n_noop = len(changes)
    eq(f.set_crawled_only(False), False, "set_crawled_only same value => False")
    eq(len(changes), n_noop, "no-op set_crawled_only does not emit")
    eq(f.set_crawled_only(True), True, "set_crawled_only(True) => True")
    eq(len(changes), n_noop + 1, "set_crawled_only emits once")
    eq(f.summary_text(), "画师 · 已爬取 · 纯场景 · 3 项", "summary token order main/crawled/subs")
    eq(f.set_crawled_only(True), False, "set_crawled_only same true => False")
    eq(len(changes), n_noop + 1, "no duplicate emit")
    eq(f.toggle_crawled_only(emit=False), True, "toggle_crawled_only(emit=False)")
    eq(len(changes), n_noop + 1, "emit=False toggles without signal")
    eq(f.crawled_only, False, "emit=False toggled off")

    # clear_filters 清掉已爬取
    f.clear_filters()
    eq(f.crawled_only, False, "clear_filters resets crawled_only")
    eq(f.selected_main, "", "clear_filters resets main after crawled")
    eq(f.selected_subs, [], "clear_filters resets subs after crawled")
    eq(f.result_count(), 16, "clear_filters restores all after crawled")
    eq(f.summary_text(), "", "clear_filters clears summary after crawled")

    # set_artists 重算已爬取数量并更新按钮文字/catZero
    f.set_crawled_only(True, emit=False)
    f.set_artists([artists[0]])
    QTest.qWait(30)
    eq(f.crawled_count, 1, "set_artists recomputes crawled_count => 1")
    eq(f.crawled_btn.text(), "已爬取 1", "crawled button text follows subset")
    eq(f.result_count(), 1, "crawled result count for subset => 1")
    f.set_artists([artists[1]])
    QTest.qWait(30)
    eq(f.crawled_count, 0, "set_artists recomputes crawled_count => 0")
    eq(f.crawled_btn.text(), "已爬取 0", "crawled button text zero")
    check(str(f.crawled_btn.property("catZero")) == "true", "crawled catZero true at 0")
    eq(f.result_count(), 0, "crawled result count zero subset => 0")
    f.set_artists(artists)
    QTest.qWait(30)
    eq(f.crawled_count, 2, "restored artists crawled_count => 2")
    eq(f.crawled_btn.text(), "已爬取 2", "restored crawled button text")
    check(str(f.crawled_btn.property("catZero")) == "false", "crawled catZero false restored")
    f.clear_filters()
    changes.clear()

    # ---- main selection via real button click --------------------------
    f.main_tab_buttons["插画师"].click()
    QTest.qWait(80)
    eq(f.selected_main, "插画师", "button click selects illustrator")
    eq(f.selected_main_label, "画师", "selected main label")
    eq(changes[-1], ("插画师", []), "categoryChanged emitted on main click")
    eq(f.result_count(), 10, "illustrator results")
    eq(f.summary_text(), "画师 · 1 项", "summary with main only")
    eq(f.active_condition_count(), 1, "active conditions with main only")
    check(f.sub_chip_buttons[("subject", "人物插画")].property("catCount") == 6,
          "sub count 人物插画=6")
    check(("subject", "同人") not in f.sub_chip_buttons, "同人 not a subject chip in payload")
    check(("style", "同人") in f.sub_chip_buttons, "同人 is in style group")
    eq(f.sub_chip_buttons[("style", "日系")].property("catCount"), 7, "sub count 日系=7")
    eq(f.sub_chip_buttons[("style", "厚涂")].property("catCount"), 1, "sub count 厚涂=1")
    check(str(f.sub_chip_buttons[("subject", "人物场景")].property("catActive")) == "false",
          "unselected chip inactive")

    # alias and no-op semantics
    eq(f.select_main("设计师"), False, "unknown main alias returns False")
    eq(f.select_main("插画师"), False, "selecting same main returns False")
    eq(len(changes), 1, "no signal for no-op main select")

    # ---- secondary filters: OR within group, AND across groups --------
    n0 = len(changes)
    check(f.toggle_subtag("人物插画") is True, "toggle 人物插画 returns True")
    eq(len(changes), n0 + 1, "toggle emits categoryChanged")
    eq(changes[-1], ("插画师", ["人物插画"]), "signal carries selected sub tags")
    eq(f.selected_subs, ["人物插画"], "selected_subs after toggle")
    eq(ids(f.filter_artists(artists)), ["a00", "a01", "a03", "a05", "a06", "a07"],
       "人物插画 matches 6 artists")
    eq(f.result_count(), 6, "result_count after 人物插画")
    eq(f.summary_text(), "画师 · 人物插画 · 2 项", "summary after one sub")
    eq(f.active_condition_count(), 2, "active conditions main+one sub")
    check(str(f.sub_chip_buttons[("subject", "人物插画")].property("catActive")) == "true",
          "selected chip active")

    check(f.toggle_subtag("人物场景") is True, "toggle sibling tag 人物场景 (OR)")
    eq(f.selected_subs, ["人物插画", "人物场景"], "selected_subs ordered by group")
    eq(f.result_count(), 6, "same-group OR keeps union (6)")
    eq(f.summary_text(), "画师 · 人物插画、人物场景 · 3 项", "summary lists OR tags")
    eq(f.active_condition_count(), 3, "each selected sub counts as an active condition")

    check(f.toggle_subtag("日系") is True, "toggle cross-group 日系 (AND)")
    eq(f.result_count(), 4, "AND across groups => 人物插画 ∩ 日系 = 4")
    eq(ids(f.filter_artists(artists)), ["a00", "a03", "a06", "a07"],
       "cross-group AND ids")
    eq(f.summary_text(), "画师 · 人物插画、人物场景 / 日系 · 4 项",
       "summary with both groups")
    eq(f.active_condition_count(), 4, "active conditions main + 3 selected subs")
    # toggle off 人物场景 (currently selected) -> returns True
    check(f.toggle_subtag("人物场景") is True, "toggle selected tag off returns True")
    eq(f.selected_subs, ["人物插画", "日系"], "selected_subs after removing sibling")
    eq(f.result_count(), 4, "union still 4 after removing 人物场景")
    eq(f.selected_main_label, "画师", "main label remains 画师")
    eq(f.toggle_subtag("不存在的标签"), False, "unknown sub tag returns False")
    eq(f.toggle_subtag(""), False, "empty sub tag returns False")
    eq(f.selected_subs, ["人物插画", "日系"], "invalid toggles leave selection")

    # clear subtags keeps main
    n1 = len(changes)
    f.clear_subtags()
    eq(f.selected_subs, [], "clear_subtags empties subs")
    eq(f.selected_main, "插画师", "clear_subtags keeps main")
    eq(len(changes), n1 + 1, "clear_subtags emits once")
    eq(f.result_count(), 10, "after clear_subtags all illustrator arts")
    eq(f.summary_text(), "画师 · 1 项", "summary after clear sub")
    eq(f.active_condition_count(), 1, "active conditions after clear sub")
    f.clear_subtags()  # no-op
    eq(len(changes), n1 + 1, "clear_subtags no-op does not emit")

    # single 纯场景 then + 日系 => only a04
    f.toggle_subtag("纯场景")
    f.toggle_subtag("日系")
    eq(ids(f.filter_artists(artists)), ["a04"], "纯场景 ∩ 日系 => a04")
    eq(f.summary_text(), "画师 · 纯场景 / 日系 · 3 项", "summary for pure scene + style")

    # ---- switching main clears subs ------------------------------------
    f.main_tab_buttons["穿搭"].click()
    eq(f.selected_main, "穿搭", "select 穿搭 by button")
    eq(f.selected_subs, [], "switch main clears subs")
    eq(f.result_count(), 2, "穿搭 results 2")
    eq(f.summary_text(), "穿搭 · 1 项", "summary for non-illustrator main")
    eq(f.toggle_subtag("日系"), False, "sub tags disabled for non-illustrator")
    eq(f.selected_subs, [], "sub tags stay empty on non-illustrator")
    eq(f.has_active_filters(), True, "main-only is active")
    eq(f.active_condition_count(), 1, "condition count main only")

    for key, cnt in (("Coser", 1), ("游戏/资讯", 1)):
        f.main_tab_buttons[key].click()
        eq(f.selected_main, key, f"select {key}")
        eq(f.result_count(), cnt, f"{key} result count")
    f.main_tab_buttons["未分类"].click()
    eq(f.result_count(), 2, "未分类 includes empty + unknown main tags")
    eq(f.summary_text(), "未分类 · 1 项", "未分类 summary")

    # all / aliases
    eq(f.select_main("all"), True, "select_main('all') works")
    eq(f.selected_main, "", "all alias -> empty main")
    eq(f.result_count(), 16, "all results 16")
    eq(f.has_active_filters(), False, "all clears active")
    eq(f.summary_text(), "", "all summary empty")
    eq(f.select_main("全部"), False, "select_main('全部') from all is no-op")

    # ---- multi-tag intersection + empty result + recovery --------------
    f.select_main("插画师")
    f.toggle_subtag("人物插画")
    f.toggle_subtag("人物场景")
    f.toggle_subtag("日系")
    f.toggle_subtag("清新/治愈")
    eq(f.selected_subs, ["人物插画", "人物场景", "日系", "清新/治愈"],
       "four subs selected across groups")
    eq(f.result_count(), 4,
       "OR within subject + OR within style, AND across groups => 4")
    f.clear_subtags()
    f.toggle_subtag("纯场景")
    f.toggle_subtag("暗黑/哥特")
    eq(f.result_count(), 0, "纯场景 ∩ 暗黑/哥特 yields empty result")
    eq(f.has_active_filters(), True, "active remains true on empty")
    f.toggle_subtag("暗黑/哥特")
    eq(f.result_count(), 2, "removing the style tag restores 2 纯场景 artists")

    # clear_filters resets everything
    f.clear_filters()
    eq(f.selected_main, "", "clear_filters resets main")
    eq(f.selected_subs, [], "clear_filters resets subs")
    eq(f.result_count(), 16, "clear_filters restores all")
    eq(f.summary_text(), "", "clear_filters clears summary")

    # ---- dynamic artists updates (rail/search base) --------------------
    f.select_main("插画师")
    f.toggle_subtag("人物插画")
    f.toggle_subtag("日系")
    eq(f.result_count(), 4, "before set_artists: 4")
    base_fav = [a for a in artists if a["is_favorite"]]
    n2 = len(changes)
    f.set_artists(base_fav)
    QTest.qWait(40)
    eq(f.selected_main, "插画师", "set_artists keeps main selection")
    eq(f.selected_subs, ["人物插画", "日系"], "set_artists keeps sub selection")
    eq(f.total, 1, "set_artists total base subset")
    eq(f.main_count("插画师"), 1, "set_artists recomputes main count")
    eq(f.main_count("穿搭"), 0, "set_artists zeroes absent main count")
    eq(f.result_count(), 1, "filter applies to new base")
    eq(ids(f.filter_artists(base_fav)), ["a00"], "base subset match a00")
    eq(len(changes), n2, "set_artists does not emit by default")
    # base with unrelated main -> empty
    f.set_artists([a for a in artists if a["main_tag"] == "穿搭"])
    eq(f.result_count(), 0, "selection over base without match => 0")
    eq(f.main_count("插画师"), 0, "base has zero illustrator count")
    f.set_artists(artists)
    eq(f.result_count(), 4, "restored artists => 4 again")

    # ---- update categories at runtime (labels, custom, prune) ----------
    upd = {
        "main_tag_labels": {
            "插画师": "新画师", "穿搭": "穿搭", "Coser": "Coser",
            "游戏/资讯": "游戏/资讯", "未分类": "未分类",
        },
        "groups": [
            {"key": "subject", "label": "内容题材", "items": [
                {"name": "人物插画"}, {"name": "纯场景"},
            ]},
            {"key": "style", "label": "画风", "items": [
                {"name": "厚涂"}, {"name": "日系"},
            ]},
        ],
        "custom_items": ["自定义题材", "新自定义"],
    }
    n3 = len(changes)
    ok2 = f.update_categories(upd, emit=True)
    check(ok2, "runtime update_categories accepted")
    eq(f.main_tab_buttons["插画师"].text(), "新画师 10", "label updated at runtime")
    eq(f.selected_main, "插画师", "main key still selected after label change")
    eq(f.selected_subs, ["人物插画", "日系"], "selected subs kept when still valid")
    eq(len(changes), n3, "no emit when selection unchanged")
    check(f.selected_main_label == "新画师", "selected main label reflects new label")
    check(("style", "厚涂") in f.sub_chip_buttons, "new group item chip built")
    check(("style", "暗黑/哥特") not in f.sub_chip_buttons, "removed group item gone")
    eq(f.toggle_subtag("新自定义"), True, "new custom item can be toggled")
    eq(f.selected_subs, ["人物插画", "日系", "新自定义"], "selected includes custom")
    eq(f.toggle_subtag("新自定义"), True, "new custom item toggles off")
    # prune: remove 日系 and 自定义题材
    upd2 = {
        "main_tag_labels": upd["main_tag_labels"],
        "groups": [
            {"key": "subject", "label": "内容题材", "items": [{"name": "人物插画"}]},
            {"key": "style", "label": "画风", "items": [{"name": "厚涂"}]},
        ],
        "custom_items": [],
    }
    n4 = len(changes)
    f.update_categories(upd2, emit=True)
    eq(len(changes), n4 + 1, "pruning selected tag emits once")
    eq(changes[-1], ("插画师", ["人物插画"]), "pruned selection signal payload")
    eq(f.selected_subs, ["人物插画"], "removed selected tag pruned")
    eq(f.result_count(), 6, "after prune 人物插画 => 6")
    check(("style", "日系") not in f.sub_chip_buttons, "removed 日系 chip gone")
    eq(f.update_categories(None), False, "invalid payload rejected")
    eq(f.update_categories({"foo": 1}), False, "payload without known keys rejected")
    # restore original categories for layout/screenshots
    f.update_categories(UI_PAYLOAD, emit=False)
    f.clear_filters()
    eq(f.result_count(), 16, "after restore categories all 16")

    # ---- layout: real show, runtime rebuild, wrap, screenshots ---------
    win = QWidget()
    lay = QVBoxLayout(win)
    lay.setContentsMargins(8, 8, 8, 8)
    lay.setSpacing(8)
    f.setParent(win)
    lay.addWidget(f)
    lay.addStretch(1)
    win.resize(1440, 800)
    win.show()
    QTest.qWait(120)
    # emulate artists_page: category widget is shown, data arrives later
    f.update_categories(UI_PAYLOAD, emit=False)
    f.set_artists(artists)
    # keep the crawled toggle active in layout/wrapping screenshots too
    f.set_crawled_only(True, emit=False)
    f.select_main("插画师")
    f.toggle_subtag("人物插画")
    f.toggle_subtag("日系")
    QTest.qWait(160)

    check(f.main_host.height() > 0, "runtime-rebuilt main_host has height",
          f"h={f.main_host.height()}")
    for key, btn in f.main_tab_buttons.items():
        check(btn.isVisible() and btn.height() > 0, f"runtime tab visible: {key}",
              f"visible={btn.isVisible()} h={btn.height()}")
        p = btn.mapTo(f, QPoint(0, 0))
        check(p.x() >= 0 and p.x() + btn.width() <= f.width() + 1,
              f"runtime tab inside filter width: {key}",
              f"x={p.x()} w={btn.width()} fw={f.width()}")
    check(f.height() >= f.heightForWidth(f.width()) - 2,
          "filter height honours heightForWidth at 1440",
          f"h={f.height()} hfw={f.heightForWidth(f.width())}")
    check(f.height() >= 150, "selected filter height >= 150 at 1440", f"h={f.height()}")
    check(abs(f.height() - f.heightForWidth(f.width())) <= 3,
          "height matches heightForWidth within tolerance",
          f"h={f.height()} hfw={f.heightForWidth(f.width())}")
    win.grab().save(str(SHOT_DIR / "widget_1440_selected.png"))

    # 960 width
    win.resize(960, 800)
    QTest.qWait(180)
    check(f.width() >= 900, "filter fills 960-width window", f"w={f.width()}")
    check(f.height() >= f.heightForWidth(f.width()) - 2,
          "height honours heightForWidth at 960", f"h={f.height()}")
    _assert_all_inside(f, "960")
    win.grab().save(str(SHOT_DIR / "widget_960_selected.png"))

    # 700 width (filter ~676px) => chips wrap, height grows, no horizontal overflow
    win.resize(700, 800)
    QTest.qWait(180)
    check(f.height() >= 200, "chips wrap => filter height grows at 700", f"h={f.height()}")
    check(abs(f.height() - f.heightForWidth(f.width())) <= 3,
          "height matches heightForWidth at 700",
          f"h={f.height()} hfw={f.heightForWidth(f.width())}")
    _assert_all_inside(f, "700")
    check(len(f._group_rows) >= 2, "both subject/style group rows exist")
    win.grab().save(str(SHOT_DIR / "widget_700_selected.png"))

    win.close()
    QTest.qWait(80)
    print(f"RESULT pass={PASS} fail={len(FAIL)}", flush=True)
    if FAIL:
        print("FAILED:")
        for item in FAIL:
            print("  -", item)
        return 1
    return 0


def _assert_all_inside(f, tag):
    """Every visible tab/chip/clear button must stay inside the filter card."""
    bad = []
    for key, btn in f.main_tab_buttons.items():
        if not btn.isVisible():
            bad.append((f"main:{key}", "hidden"))
            continue
        p = btn.mapTo(f, QPoint(0, 0))
        if p.x() < 0 or p.x() + btn.width() > f.width() + 1 or p.y() < 0 or p.y() + btn.height() > f.height() + 1:
            bad.append((f"main:{key}", (p.x(), p.y(), btn.width(), btn.height(), f.width(), f.height())))
    for key, btn in f.sub_chip_buttons.items():
        if not btn.isVisible():
            bad.append((f"chip:{key}", "hidden"))
            continue
        p = btn.mapTo(f, QPoint(0, 0))
        if p.x() < 0 or p.x() + btn.width() > f.width() + 1 or p.y() < 0 or p.y() + btn.height() > f.height() + 1:
            bad.append((f"chip:{key}", (p.x(), p.y(), btn.width(), btn.height(), f.width(), f.height())))
    crawl = f.crawled_btn
    if crawl is None or not crawl.isVisible():
        bad.append(("crawled", "hidden"))
    else:
        p = crawl.mapTo(f, QPoint(0, 0))
        if p.x() < 0 or p.x() + crawl.width() > f.width() + 1 or p.y() < 0 or p.y() + crawl.height() > f.height() + 1:
            bad.append(("crawled", (p.x(), p.y(), crawl.width(), crawl.height(), f.width(), f.height())))
    check(not bad, f"all tabs/chips inside filter at {tag}", bad[:6])


if __name__ == "__main__":
    t0 = time.time()
    try:
        rc = run()
    except Exception:
        traceback.print_exc()
        rc = 2
    print(f"elapsed={time.time() - t0:.2f}s rc={rc}", flush=True)
    sys.exit(rc)
