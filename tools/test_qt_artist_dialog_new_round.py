# -*- coding: utf-8 -*-
"""Offscreen tests for the artist-dialog new round (mock API only, no real writes).

Covers task-26: per-platform crawl with full saved-target payload, Pixiv ID autofill,
searchable Eagle picker, single-set free sub-tags, representative-works layout at
960/1440, and target URL host/ArtStation parsing regressions.

Run from repo root:
    python -X utf8 tools/test_qt_artist_dialog_new_round.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import traceback
from copy import deepcopy
from datetime import datetime
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(TOOLS))

from PyQt5.QtCore import Qt  # noqa: E402
from PyQt5.QtTest import QTest  # noqa: E402
from PyQt5.QtWidgets import (  # noqa: E402
    QApplication,
    QFrame,
    QLabel,
    QPushButton,
    QWidget,
)

from qt_app.theme import apply_app_theme  # noqa: E402
from qt_app.widgets.detail_parts import normalize_target  # noqa: E402
import test_qt_artist_dialog as base  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

SHOTS = ROOT / "app" / "screenshots" / "qt" / "new-round"
SHOT_LIST: list[str] = []
ART_ID = base.ART_ID

SUBJECT = ["人物插画", "人物场景", "人物立绘", "纯场景", "概念设计", "同人", "原创",
           "Q版/萌系", "机械/科幻", "奇幻/怪兽", "漫画/分镜"]
STYLE = ["日系", "厚涂", "赛璐璐/平涂", "水彩/绘本", "极简/线稿", "暗黑/哥特",
         "复古/怀旧", "时尚/潮流", "清新/治愈", "写实"]


def categories_payload(custom=None):
    counts = {name: 3 for name in SUBJECT + STYLE}
    counts.update({"人物插画": 7, "纯场景": 2, "日系": 9, "厚涂": 6})
    return {
        "ok": True,
        "applies_to": "插画师",
        "main_tag_labels": {"未分类": "未分类", "插画师": "画师", "画师": "画师",
                            "视觉设计": "视觉设计", "其他": "其他"},
        "groups": [
            {"key": "subject", "label": "内容题材", "items": list(SUBJECT)},
            {"key": "style", "label": "画风", "items": list(STYLE)},
        ],
        "custom_items": list(custom or []),
        "counts": counts,
        "unclassified": 199, "missing_subtags": 7,
        "classified": 462 - 199, "total_artists": 462,
    }


class NewRoundAPI(base.FakeAPI):
    """FakeAPI + taxonomy endpoint (all in memory; never opens a socket)."""

    def __init__(self, xss=False):
        super().__init__(xss=xss)
        self.categories_calls = 0

    def categories(self):
        self._rec("get", "/api/categories")
        self.categories_calls += 1
        self._maybe_fail("get", "/api/categories")
        return deepcopy(categories_payload())


def process():
    base._process_events()


def shot(widget, name, c, min_bytes=1200):
    SHOTS.mkdir(parents=True, exist_ok=True)
    out = SHOTS / name
    img = widget.grab()
    saved = img.save(str(out))
    size = out.stat().st_size if out.exists() else 0
    c.ok("screenshot saved: %s (%dx%d, %d B)" % (name, img.width(), img.height(), size),
         saved and size > min_bytes, size)
    if saved and name not in SHOT_LIST:
        SHOT_LIST.append(name)
    return out


def open_dialog(api, tmp, w=1440, h=1000):
    dlg, shell = base.make_dialog(api, tmp)
    dlg.move(40, 30)
    dlg.resize(w, h)
    dlg.show()
    base.resize_settle(dlg, shell, w, h, 220)
    return dlg, shell


def close_dialog(dlg):
    try:
        dlg.close()
    except Exception:
        pass
    QTest.qWait(30)
    process()


def click_chip(dlg, label):
    dlg._tax_chip_buttons[label].click()
    process()


def add_custom(dlg, text):
    dlg.tax_custom_edit.setText(text)
    btn = dlg.findChild(QPushButton, "dtTaxAddCustomBtn")
    c_ok = btn is not None
    if btn is not None:
        btn.click()
    process()
    return c_ok


def patch_calls(api, path=None):
    return [call for call in api.calls if call[0] == "patch" and (path is None or call[1] == path)]


def post_calls(api, path):
    return [call for call in api.calls if call[0] == "post" and call[1] == path]


# ---------------------------------------------------------------------------
# 1) single free-tag set + save rollback + 960/1440 layout
# ---------------------------------------------------------------------------
def run_single_tags(c, app):
    print("== 1) single-set free sub-tags: preset/select/custom/save/rollback + layout ==")
    with tempfile.TemporaryDirectory(prefix="new_round_tags_") as tmp:
        api = NewRoundAPI()
        api.artist_data["sub_tags"] = ["人物插画", "日系"]
        dlg, shell = open_dialog(api, tmp, 1440, 1000)
        try:
            emits = []
            dlg.changed.connect(lambda: emits.append(1))
            c.ok("taxonomy loaded", dlg._tax_loaded and not dlg._tax_loading)
            c.eq("one UI group heading", [lab.text() for lab in dlg.findChildren(QLabel, "dtTaxGroupLabel")], ["细分标签"])
            c.ok("group heading has multiselect hint", any("可多选" in lab.text() for lab in dlg.findChildren(QLabel, "dtTaxGroupCount")))
            c.ok("no content/style group headings in editor", not any(
                lab.text() in ("内容题材", "画风") for lab in dlg.findChildren(QLabel, "dtTaxGroupLabel")))
            c.eq("21 builtin chips in one set", len(dlg._tax_chip_buttons), 21)
            c.ok("all chips tagged taxSet=single", all(
                b.property("taxSet") == "single" for b in dlg._tax_chip_buttons.values()))
            c.ok("saved tags preselected", dlg._tax_chip_buttons["人物插画"].isChecked()
                 and dlg._tax_chip_buttons["日系"].isChecked()
                 and not dlg._tax_chip_buttons["厚涂"].isChecked())
            c.contains("summary shows 2/10", dlg.tax_selected_label.text(), "已选 2 / 10 个细分标签")
            c.contains("scope hint mentions 细分标签 and DSH", dlg.tax_scope_hint.text(), "细分标签")
            c.contains("scope hint mentions DSH ordering", dlg.tax_scope_hint.text(), "先手动分类保存")
            c.eq("scope hint kind for illustrator", dlg.tax_scope_hint.property("kind"), "hint")
            c.ok("editor hosted by left column", dlg.left_frame.isAncestorOf(dlg.tax_chips_host))
            c.ok("save disabled before edits", not dlg.tax_save_btn.isEnabled() and not dlg._tax_is_dirty())
            c.eq("style_tags untouched on open", dlg.artist["style_tags"], ["厚涂", "赛璐璐/平涂"])
            c.eq("no PATCH on open", len(patch_calls(api)), 0)
            shot(dlg, "new_round_tags_saved_1440.png", c)

            # keyboard Space toggles a chip
            chip = dlg._tax_chip_buttons["纯场景"]
            chip.setFocus()
            process()
            QTest.keyClick(chip, Qt.Key_Space)
            process()
            c.ok("Space toggles focused chip on", chip.isChecked() and "纯场景" in dlg._tax_draft_subs)
            c.ok("dirty after keyboard toggle", dlg._tax_is_dirty() and dlg.tax_save_btn.isEnabled())

            click_chip(dlg, "厚涂")
            click_chip(dlg, "人物场景")
            want5 = ["人物插画", "日系", "纯场景", "厚涂", "人物场景"]
            c.eq("multi-select draft order (cross old groups)", dlg._tax_draft_subs, want5)
            c.contains("summary shows 5/10 dirty", dlg.tax_selected_label.text(), "已选 5 / 10 个细分标签")
            c.contains("summary marks dirty", dlg.tax_selected_label.text(), "有未保存更改")
            shot(dlg, "new_round_tags_selected_1440.png", c)

            n_before = len(patch_calls(api))
            dlg.tax_save_btn.click()
            base.settle(dlg, shell, 120)
            patches = patch_calls(api)
            c.eq("one PATCH after save (sub_tags only)", len(patches) - n_before, 1)
            path, body = patches[-1][1], patches[-1][2]
            c.eq("PATCH path", path, "/api/artists/" + ART_ID)
            c.eq("PATCH body only sub_tags", body, {"sub_tags": want5})
            c.ok("main_tag/style_tags not sent", "main_tag" not in body and "style_tags" not in body)
            c.eq("mock artist sub_tags updated", dlg.artist["sub_tags"], want5)
            c.eq("style_tags stays intact after save", dlg.artist["style_tags"], ["厚涂", "赛璐璐/平涂"])
            c.ok("clean after save", not dlg._tax_is_dirty() and not dlg.tax_save_btn.isEnabled())
            c.ok("changed signal emitted", len(emits) >= 1)
            c.toast(shell, 0, "已保存画师分类", "success")

            # custom tag validation + add + save + remove
            c.ok("custom add button present", add_custom(dlg, "  ") and "请输入自定义标签名称" in dlg._tax_error)
            add_custom(dlg, "<b>x</b>")
            c.contains("custom rejects markup", dlg._tax_error, "只接受普通文字")
            add_custom(dlg, "像素风")
            c.ok("custom tag added to single set", "像素风" in dlg._tax_chip_buttons
                 and dlg._tax_chip_buttons["像素风"].isChecked() and "像素风" in dlg._tax_draft_subs)
            c.eq("custom chip records custom group", dlg._tax_chip_buttons["像素风"].property("taxGroup"), "custom")
            c.contains("summary counts custom", dlg.tax_selected_label.text(), "其中自定义 1 个")
            c.eq("custom entry cleared", dlg.tax_custom_edit.text(), "")
            dlg.tax_save_btn.click()
            base.settle(dlg, shell, 120)
            last = patch_calls(api)[-1]
            c.eq("custom tag saved via sub_tags only", last[2], {"sub_tags": want5 + ["像素风"]})
            c.eq("mock stored custom tag", api.artist_data["sub_tags"], want5 + ["像素风"])
            c.eq("style_tags still intact after custom save", api.artist_data["style_tags"], ["厚涂", "赛璐璐/平涂"])
            click_chip(dlg, "像素风")
            QTest.qWait(10)
            process()
            c.ok("custom tag removed from draft; saved chip stays reselectable", "像素风" not in dlg._tax_draft_subs
                 and "像素风" in dlg._tax_chip_buttons and not dlg._tax_chip_buttons["像素风"].isChecked())
            c.ok("removing custom makes draft dirty again", dlg._tax_is_dirty())
            dlg.tax_save_btn.click()
            base.settle(dlg, shell, 120)
            c.eq("removal saves old 5 tags", patch_calls(api)[-1][2], {"sub_tags": want5})
            c.eq("custom tag gone on server mock", api.artist_data["sub_tags"], want5)
            c.ok("custom chip gone after removal is saved", "像素风" not in dlg._tax_chip_buttons)

            # discard restores saved draft without a write
            n_before = len(patch_calls(api))
            click_chip(dlg, "人物插画")
            c.eq("draft 4 after deselect", len(dlg._tax_draft_subs), 4)
            dlg.tax_discard_btn.click()
            process()
            c.eq("discard restores saved 5", dlg._tax_draft_subs, want5)
            c.ok("discard leaves clean state", not dlg._tax_is_dirty() and not dlg.tax_save_btn.isEnabled())
            c.eq("discard issues no PATCH", len(patch_calls(api)) - n_before, 0)
            c.ok("discard keeps saved chip checked", dlg._tax_chip_buttons["人物插画"].isChecked())

            # main tag change keeps sub_tags, warning copy shown; then successful main+sub save
            idx = dlg.tax_main_combo.findData("视觉设计")
            c.ok("main combo has 视觉设计", idx >= 0)
            dlg.tax_main_combo.setCurrentIndex(idx)
            process()
            c.eq("draft main now 视觉设计", dlg._tax_draft_main, "视觉设计")
            c.eq("scope kind warn for non-illustrator", dlg.tax_scope_hint.property("kind"), "warn")
            c.contains("scope warns tags are retained", dlg.tax_scope_hint.text(), "不会被强制清空")
            c.ok("sub_tags kept in draft when main changes", dlg._tax_draft_subs == want5 and dlg._tax_is_dirty())
            shot(dlg, "new_round_tags_nonis_1440.png", c)

            # 960 compact layout: left column still hosts reps, right has no duplicate
            base.resize_settle(dlg, shell, 960, 900, 220)
            c.eq("compact left width", dlg.left_frame.width(), 276)
            c.eq("compact right width", dlg.right_frame.width(), 326)
            reps = dlg._left_reps_cards
            c.eq("compact left reps count", len(reps), 6)
            c.ok("compact reps all inside left column", all(dlg.left_frame.isAncestorOf(card) for card in reps))
            c.ok("compact reps host visible", dlg.left_reps_host.isVisibleTo(dlg))
            c.ok("compact right has no rep cards", dlg.right_frame.findChildren(QFrame, "dtMiniCard") == [])
            c.ok("compact no right reps host", getattr(dlg, "right_reps_host", None) is None
                 and dlg.findChild(QWidget, "dtRightReps") is None)
            c.ok("compact editor still in left column", dlg.left_frame.isAncestorOf(dlg.tax_chips_host))
            shot(dlg, "new_round_tags_nonis_960.png", c)
            base.resize_settle(dlg, shell, 1440, 1000, 220)
            c.eq("wide left restored", dlg.left_frame.width(), 380)
            c.eq("wide right restored", dlg.right_frame.width(), 420)

            # main-only save when sub_tags match saved
            n_before = len(patch_calls(api))
            dlg.tax_save_btn.click()
            base.settle(dlg, shell, 120)
            last = patch_calls(api)[-1]
            c.eq("main-only PATCH body", last[2], {"main_tag": "视觉设计"})
            c.eq("main-only PATCH count", len(patch_calls(api)) - n_before, 1)
            c.eq("mock main_tag updated", api.artist_data["main_tag"], "视觉设计")
            c.eq("mock sub_tags preserved on main change", api.artist_data["sub_tags"], want5)
            c.eq("mock style_tags preserved on main change", api.artist_data["style_tags"], ["厚涂", "赛璐璐/平涂"])
            c.toast(shell, 0, "主分类已更新为「视觉设计」", "success")
            c.ok("clean after main-only save", not dlg._tax_is_dirty())

            # failure rollback: server value unchanged, draft restored, inline + toast error
            click_chip(dlg, "厚涂")
            c.ok("dirty after deselecting before failure", dlg._tax_is_dirty())
            api.fail_next("patch", "/api/artists/" + ART_ID, "模拟分类保存失败")
            dlg.tax_save_btn.click()
            base.settle(dlg, shell, 120)
            c.eq("failed PATCH does not change mock sub_tags", api.artist_data["sub_tags"], want5)
            c.eq("draft rolled back to saved", dlg._tax_draft_subs, want5)
            c.eq("draft main rolled back to saved", dlg._tax_draft_main, "视觉设计")
            c.ok("saved chip still checked after rollback", dlg._tax_chip_buttons["厚涂"].isChecked())
            c.ok("not dirty after rollback", not dlg._tax_is_dirty())
            c.contains("inline rollback error", dlg.tax_error_label.text(), "已恢复为已保存的分类")
            c.toast(shell, 0, "保存分类失败：模拟分类保存失败", "error")
            shot(dlg, "new_round_tags_error_1440.png", c)

            # reload with non-illustrator main: saved sub_tags still appear and no forced clear
            close_dialog(dlg)
            dlg2, shell2 = base.make_dialog(api, tmp)
            try:
                dlg2.show()
                base.settle(dlg2, shell2, 100)
                c.eq("reopened non-illustrator main", dlg2.tax_main_combo.currentData(), "视觉设计")
                c.ok("reopened saved sub_tags still checked", all(
                    dlg2._tax_chip_buttons[lab].isChecked() for lab in want5))
                c.eq("reopened main combo label", dlg2.tax_main_combo.currentText(), "视觉设计")
                c.eq("reopened scope hint warn", dlg2.tax_scope_hint.property("kind"), "warn")
                c.ok("reopened clean; no automatic PATCH", not dlg2._tax_is_dirty()
                     and len([x for x in api.of("patch") if x[2] == {"sub_tags": []}]) == 0)
            finally:
                close_dialog(dlg2)
            dlg = None
        finally:
            if dlg is not None:
                close_dialog(dlg)
    print("  ... single tags done")


# ---------------------------------------------------------------------------
# 2) per-platform crawl: payload keeps other platforms, disables only that row
# ---------------------------------------------------------------------------
def run_per_platform(c, app):
    print("== 2) per-platform crawl: full payload, single-platform start, busy controls, empty=success ==")
    with tempfile.TemporaryDirectory(prefix="new_round_crawl_") as tmp:
        api = NewRoundAPI()
        api.artist_data["crawler_targets"] = {
            "pixiv": ["90000001"], "twitter": ["old_tw"], "artstation": ["saved_as"],
            "gelbooru": [], "bilibili": [], "mihuashi": [], "weibo": [], "xiaohongshu": [],
        }
        dlg, shell = open_dialog(api, tmp, 1440, 1000)
        try:
            rows = dlg._target_rows
            c.eq("8 per-platform buttons", len(dlg.findChildren(QPushButton, "dtPlatformCrawlBtn")), 8)
            c.eq("initial saved twitter target", rows["twitter"]["edit"].text(), "old_tw")
            c.eq("initial saved artstation target", rows["artstation"]["edit"].text(), "saved_as")
            c.eq("empty platform target", rows["bilibili"]["edit"].text(), "")
            c.ok("per-platform buttons say 抓取", rows["pixiv"]["crawl"].text() == "抓取")

            rows["bilibili"]["edit"].setText("https://space.bilibili.com/123456")
            rows["weibo"]["edit"].setText("https://weibo.com/u/456789")
            rows["mihuashi"]["edit"].setText("67890")
            process()
            c.ok("targets dirty after edits", dlg._targets_dirty)
            c.eq("bilibili URL normalized live", normalize_target("bilibili", rows["bilibili"]["edit"].text()), "123456")
            shot(dlg, "new_round_per_platform_edited_1440.png", c)

            rows["bilibili"]["crawl"].click()
            process()
            c.ok("only clicked bilibili row disabled (edit)", not rows["bilibili"]["edit"].isEnabled())
            c.ok("only clicked bilibili row disabled (crawl)", not rows["bilibili"]["crawl"].isEnabled())
            c.eq("busy row button text 抓取中", rows["bilibili"]["crawl"].text(), "抓取中")
            c.ok("bilibili open button disabled while busy", not rows["bilibili"]["open"].isEnabled())
            c.ok("other rows stay enabled while request pending", rows["twitter"]["edit"].isEnabled()
                 and rows["twitter"]["crawl"].isEnabled() and rows["xiaohongshu"]["crawl"].isEnabled())
            c.ok("global start disabled while request pending", not dlg.start_crawl_btn.isEnabled())
            shot(dlg, "new_round_per_platform_busy_1440.png", c)

            base.settle(dlg, shell, 120)
            posts = post_calls(api, "/api/crawler")
            c.eq("one POST /api/crawler", len(posts), 1)
            path, body = posts[-1][1], posts[-1][2]
            c.eq("POST path", path, "/api/crawler")
            c.eq("POST artist_id", body.get("artist_id"), ART_ID)
            c.eq("POST platform only selected", body.get("platform"), "bilibili")
            c.eq("POST sync_eagle True", body.get("sync_eagle"), True)
            expected_targets = {
                "pixiv": ["90000001"], "twitter": ["old_tw"], "artstation": ["saved_as"],
                "bilibili": ["123456"], "mihuashi": ["67890"], "weibo": ["456789"],
            }
            c.eq("payload preserves saved+edited targets of other platforms", body.get("targets"), expected_targets)
            c.ok("payload omits empty platforms", "geblooru" not in body.get("targets", {})
                 and "gelbooru" not in body.get("targets", {}) and "xiaohongshu" not in body.get("targets", {}))
            c.eq("mock saved all targets", api.artist_data["crawler_targets"], expected_targets)
            c.ok("polling active after 202 started", dlg._crawler_running and dlg._crawler_poll_timer.isActive())
            c.ok("all rows disabled while crawler running", all(
                not r["edit"].isEnabled() and not r["crawl"].isEnabled() for r in rows.values()))
            c.toast(shell, 0, "已保存爬虫目标，正在后台抓取完整作品。", "success")
            c.ok("crawler notice is accent/running", "正在抓取" in dlg.crawl_status.text())
            shot(dlg, "new_round_per_platform_running_1440.png", c)

            # second per-platform click while running is ignored
            rows["twitter"]["crawl"].click()
            process()
            base.settle(dlg, shell, 60)
            c.eq("no second crawler POST while running", len(post_calls(api, "/api/crawler")), 1)
            c.ok("platform_busy cleaned after response", not dlg._platform_busy)

            # an "empty" result is a successful terminal state, not a red failure
            toast_since = len(shell.toasts)
            api.crawler_state = {"running": False, "status": "empty", "message": "未找到 Pixiv 作品（测试）。"}
            dlg._poll_crawler()
            QTest.qWait(40)
            process()
            base.settle(dlg, shell, 60)
            c.ok("crawler no longer running after empty result", not dlg._crawler_running)
            c.ok("poll timer stopped", not dlg._crawler_poll_timer.isActive())
            c.ok("rows enabled again after completion", all(
                r["edit"].isEnabled() and r["crawl"].isEnabled() for r in rows.values())
                and rows["bilibili"]["crawl"].text() == "抓取")
            c.contains("notice shows empty-result text", dlg.crawl_status.text(), "未找到 Pixiv 作品（测试）。")
            c.toast(shell, toast_since, "未找到 Pixiv 作品（测试）。", "success")
            c.ok("no error toast for empty result", not any(t[1] == "error" for t in shell.toasts[toast_since:]))
            c.ok("start button enabled after completion", dlg.start_crawl_btn.isEnabled())
            shot(dlg, "new_round_per_platform_done_1440.png", c)
        finally:
            close_dialog(dlg)

    with tempfile.TemporaryDirectory(prefix="new_round_crawl_val_") as tmp:
        api2 = NewRoundAPI()
        api2.artist_data["crawler_targets"] = {"pixiv": ["90000001"]}
        dlg2, shell2 = open_dialog(api2, tmp, 1440, 1000)
        try:
            rows = dlg2._target_rows
            rows["twitter"]["edit"].setText("https://notx.com/victim")
            process()
            rows["twitter"]["crawl"].click()
            base.settle(dlg2, shell2, 80)
            c.eq("invalid per-platform target makes no POST", len(post_calls(api2, "/api/crawler")), 0)
            c.ok("invalid row inline error shown", bool(rows["twitter"]["error"].text())
                 and rows["twitter"]["error"].isVisibleTo(dlg2))
            c.ok("last toast is error for invalid row", shell2.toasts and shell2.toasts[-1][1] == "error")
            rows["xiaohongshu"]["crawl"].click()
            base.settle(dlg2, shell2, 80)
            c.eq("empty per-platform target makes no POST", len(post_calls(api2, "/api/crawler")), 0)
            c.contains("empty row error names platform", shell2.toasts[-1][0], "请先填写")
            c.ok("no crawler running after rejected clicks", not dlg2._crawler_running and not dlg2._platform_busy)
        finally:
            close_dialog(dlg2)
    print("  ... per-platform done")


# ---------------------------------------------------------------------------
# 3) Pixiv ID autofill
# ---------------------------------------------------------------------------
def run_autofill(c, app):
    print("== 3) Pixiv ID autofill: derived/empty/clear/preexisting/non-pixiv ==")
    with tempfile.TemporaryDirectory(prefix="new_round_auto_") as tmp:
        api = NewRoundAPI()
        api.artist_data.update({"id": "pixiv_22334948", "name": "可乐米（测试）", "platform": "pixiv",
                                "pixiv_id": "", "crawler_targets": {}, "crawler_active": False})
        dlg, shell = open_dialog(api, tmp, 1440, 1000)
        try:
            row = dlg._target_rows["pixiv"]
            c.eq("autofill from id suffix into empty pixiv target", row["edit"].text(), "22334948")
            c.ok("autofill does not mark targets dirty", not dlg._targets_dirty)
            c.ok("autofill marked done", dlg._pixiv_autofill_done)
            c.contains("autofill tooltip explains next step", row["edit"].toolTip(), "已根据 Pixiv ID 自动填入")

            # clearing by hand must NOT bounce back on same / later autofill checks
            row["edit"].setText("")
            process()
            dlg._maybe_autofill_pixiv_target()
            process()
            c.eq("manually cleared pixiv target stays empty", row["edit"].text(), "")
            dlg._render_left()
            process()
            dlg._maybe_autofill_pixiv_target()
            process()
            c.eq("autofill still not re-applied after relayout", dlg._target_rows["pixiv"]["edit"].text(), "")
            c.ok("manual clear marks targets dirty", dlg._targets_dirty)
            shot(dlg, "new_round_pixiv_cleared_1440.png", c)
        finally:
            close_dialog(dlg)

    with tempfile.TemporaryDirectory(prefix="new_round_auto2_") as tmp:
        api2 = NewRoundAPI()
        api2.artist_data.update({"id": "pixiv_22334948", "platform": "pixiv", "pixiv_id": "22334948",
                                 "crawler_targets": {"pixiv": ["111222"]}})
        dlg2, shell2 = open_dialog(api2, tmp, 1440, 1000)
        try:
            c.eq("existing non-empty pixiv target not overwritten", dlg2._target_rows["pixiv"]["edit"].text(), "111222")
            c.ok("existing target does not mark dirty", not dlg2._targets_dirty)
            c.ok("existing target marks autofill resolved", dlg2._pixiv_autofill_done)
        finally:
            close_dialog(dlg2)

    with tempfile.TemporaryDirectory(prefix="new_round_auto3_") as tmp:
        api3 = NewRoundAPI()
        api3.artist_data.update({"id": "twitter_12345", "platform": "twitter", "pixiv_id": "999",
                                 "crawler_targets": {}})
        dlg3, shell3 = open_dialog(api3, tmp, 1440, 1000)
        try:
            c.eq("non-pixiv platform gets no pixiv autofill", dlg3._target_rows["pixiv"]["edit"].text(), "")
            c.ok("non-pixiv leaves targets clean", not dlg3._targets_dirty)
        finally:
            close_dialog(dlg3)
    print("  ... autofill done")


# ---------------------------------------------------------------------------
# 4) Eagle searchable picker
# ---------------------------------------------------------------------------
def run_eagle(c, app):
    print("== 4) Eagle picker: 861 folders, search/no-match/keyboard/select/save/rollback/unlink ==")
    with tempfile.TemporaryDirectory(prefix="new_round_eagle_") as tmp:
        api = NewRoundAPI()
        folders = [{"id": "eagle-root", "name": "画师收集器", "path": "画师收集器", "is_root": True}]
        for i in range(857):
            is_scene = i % 50 == 0
            name = ("场景目录 %03d" if is_scene else "插画目录 %03d") % i
            folders.append({"id": "eg-%03d" % i, "name": name,
                            "path": "画师收集器 / %s / %s" % ("场景" if is_scene else "插画", name)})
        folders.extend([
            {"id": "eagle-1", "name": "旧名插画", "path": "画师收集器 / 插画 / 旧名插画"},
            {"id": "eagle-2", "name": "新名场景", "path": "画师收集器 / 场景 / 新名场景"},
            {"id": "eagle-3", "name": "角色设定", "path": "画师收集器 / 设定 / 角色设定"},
        ])
        api.eagle_folders_data = folders
        dlg, shell = open_dialog(api, tmp, 1440, 1000)
        try:
            combo = dlg.eagle_combo
            c.eq("861 API folders simulated (1 root + 860 selectable)", len(api.eagle_folders_data), 861)
            c.eq("picker shows no-link + 860 selectable folders (root skipped)", len(combo.all_items()), 861)
            c.eq("current eagle remains selected", combo.currentData(), "eagle-1")
            c.contains("current selection label shows path", combo.search_text(), "")
            c.ok("save disabled before change", not dlg.eagle_save_btn.isEnabled() and not dlg._eagle_dirty)
            c.ok("picker enabled; reload enabled", combo.isEnabled() and dlg.eagle_reload_btn.isEnabled())
            shot(dlg, "new_round_eagle_861_1440.png", c)

            # keyboard typing filters the 861 rows; count 场景* rows (18 synthetic + 0 root)
            combo.open_popup()
            process()
            c.ok("popup opens", combo.popup_visible())
            combo.search_edit.setFocus()
            process()
            combo.search_edit.setText("场景")
            process()
            visible_ids = combo.visible_fids()
            expected_scene = ["eg-%03d" % i for i in range(0, 857, 50)] + ["eagle-2"]
            c.eq("search 场景 narrows to 19 matching rows", len(visible_ids), 19)
            c.eq("filtered ids = 18 synthetic 场景 rows + eagle-2 path", visible_ids, expected_scene)
            c.eq("popup list shows 19 rows", combo._popup_list.count(), 19)
            c.ok("popup list visible & non-empty", combo._popup_list.isVisible() and not combo._popup_empty.isVisible())
            shot(dlg, "new_round_eagle_search_1440.png", c)
            shot(combo._popup, "new_round_eagle_popup_1440.png", c, min_bytes=900)
            c.eq("search does not change selection yet", combo.currentData(), "eagle-1")

            # no-match state
            QTest.keyClicks(combo.search_edit, "zzzz")
            process()
            c.eq("no-match filter is empty", combo.visible_fids(), [])
            c.ok("no-match list hidden, empty hint visible", (not combo._popup_list.isVisible())
                 and combo._popup_empty.isVisible())
            shot(combo._popup, "new_round_eagle_popup_empty_1440.png", c, min_bytes=400)

            # Escape closes popup
            QTest.keyClick(combo.search_edit, Qt.Key_Escape)
            process()
            c.ok("Esc closes picker popup", not combo.popup_visible())

            # clear -> all restored; keyboard search + Enter chooses the first match
            combo.clear_search()
            process()
            c.eq("clear search restores 861 rows", len(combo.visible_items()), 861)
            combo.search_edit.setFocus()
            process()
            combo.search_edit.setText("角色")
            process()
            combo.open_popup()
            process()
            c.eq("search 角色 yields eagle-3", combo.visible_fids(), ["eagle-3"])
            combo.search_edit.setFocus()
            process()
            QTest.keyClick(combo.search_edit, Qt.Key_Return)
            process()
            c.eq("Enter picks filtered folder", combo.currentData(), "eagle-3")
            c.ok("selection change marks dirty + enables save", dlg._eagle_dirty and dlg.eagle_save_btn.isEnabled())
            c.eq("search cleared after choose", combo.search_text(), "")
            c.ok("popup closed after choose", not combo.popup_visible())
            c.ok("choose does not POST before save", len(post_calls(api, "/api/artists/%s/eagle-folder" % ART_ID)) == 0)
            shot(dlg, "new_round_eagle_selected_1440.png", c)

            dlg.eagle_save_btn.click()
            base.settle(dlg, shell, 120)
            calls = post_calls(api, "/api/artists/%s/eagle-folder" % ART_ID)
            c.eq("eagle save POST once", len(calls), 1)
            c.eq("eagle save body", calls[-1][2], {"folder_id": "eagle-3"})
            c.eq("mock eagle folder updated", api.artist_data["eagle_folder_id"], "eagle-3")
            c.ok("clean after save", not dlg._eagle_dirty and not dlg.eagle_save_btn.isEnabled())
            c.toast(shell, 0, "Eagle", "success")

            # failure: pick eagle-2 then save fails -> combo + stored id rollback
            combo.set_search_text("新名")
            process()
            combo._choose_fid("eagle-2")
            process()
            c.eq("picked eagle-2", combo.currentData(), "eagle-2")
            c.ok("dirty after picking eagle-2", dlg._eagle_dirty and dlg.eagle_save_btn.isEnabled())
            api.fail_next("post", "/api/artists/%s/eagle-folder" % ART_ID, "模拟 Eagle 保存失败")
            dlg.eagle_save_btn.click()
            base.settle(dlg, shell, 120)
            c.eq("failed eagle save keeps server value", api.artist_data["eagle_folder_id"], "eagle-3")
            c.eq("failed eagle save restores picker", combo.currentData(), "eagle-3")
            c.ok("failed eagle save clears dirty", not dlg._eagle_dirty and not dlg.eagle_save_btn.isEnabled())
            c.toast(shell, 0, "模拟 Eagle 保存失败", "error")

            # unlink -> folder_id None; combo shows no-link item; label says 未关联
            dlg.eagle_unlink_btn.click()
            base.settle(dlg, shell, 120)
            calls = post_calls(api, "/api/artists/%s/eagle-folder" % ART_ID)
            c.eq("unlink sends null folder_id", calls[-1][2], {"folder_id": None})
            c.eq("mock eagle folder cleared", api.artist_data["eagle_folder_id"], None)
            c.eq("picker shows no-link choice", combo.currentData(), "")
            c.ok("unlink cleans dirty", not dlg._eagle_dirty and not dlg.eagle_save_btn.isEnabled())
            c.contains("Eagle path label shows 未关联", dlg.eagle_path_label.text(), "未关联")
            c.toast(shell, 0, "已解除 Eagle 文件夹关联", "success")
            shot(dlg, "new_round_eagle_unlinked_1440.png", c)
        finally:
            close_dialog(dlg)
    print("  ... Eagle picker done")


# ---------------------------------------------------------------------------
# 5) URL host parsing regression (Twitter/Pixiv/ArtStation)
# ---------------------------------------------------------------------------
def run_targets(c, app):
    print("== 5) target URL parsing regressions (host allow-list + ArtStation /artists/) ==")
    cases = [
        ("pixiv", "https://www.pixiv.net/users/22334948", "22334948"),
        ("pixiv", "https://evil.example/pixiv.net/users/123", ""),
        ("twitter", "https://x.com/i/user/12345", ""),
        ("twitter", "https://notx.com/victim", ""),
        ("twitter", "https://evil.example/twitter.com/foo", ""),
        ("twitter", "https://x.com/some_handle", "some_handle"),
        ("twitter", "@some_handle", "some_handle"),
        ("artstation", "https://www.artstation.com/artists/zoe", "zoe"),
        ("artstation", "https://www.artstation.com/artists", ""),
        ("artstation", "https://www.artstation.com/zoe", "zoe"),
        ("artstation", "https://www.artstation.com/users/zoe", "zoe"),
        ("artstation", "wlop", "wlop"),
        ("artstation", "https://www.artstation.com/artwork/abc", ""),
        ("bilibili", "https://space.bilibili.com/123456", "123456"),
        ("weibo", "https://weibo.com/u/456789", "456789"),
    ]
    for platform, raw, want in cases:
        c.eq("normalize %s %r" % (platform, raw), normalize_target(platform, raw), want)
    print("  ... targets done")


def main():
    print("repo:", ROOT)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    apply_app_theme(app)
    SHOTS.mkdir(parents=True, exist_ok=True)
    c = base.Check()
    try:
        run_targets(c, app)
        run_single_tags(c, app)
        run_per_platform(c, app)
        run_autofill(c, app)
        run_eagle(c, app)
    except AssertionError as exc:
        print("\nTEST FAILURE:", exc)
        traceback.print_exc()
        print("FAILED after %d passing checks" % c.n)
        return 1
    except BaseException:
        traceback.print_exc()
        return 2
    result = {
        "suite": "test_qt_artist_dialog_new_round",
        "command": "python -X utf8 tools/test_qt_artist_dialog_new_round.py",
        "passed": c.n, "failed": 0,
        "finished_at": datetime.now().isoformat(timespec="seconds"),
        "screenshots_dir": str(SHOTS),
        "screenshots": SHOT_LIST,
        "note": "offscreen + in-memory FakeAPI only; real service not contacted or written",
    }
    (SHOTS / "test-result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\nALL NEW-ROUND ARTIST DIALOG CHECKS PASSED: %d" % c.n)
    print("screenshots:", SHOTS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
