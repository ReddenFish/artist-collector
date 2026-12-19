# -*- coding: utf-8 -*-
"""Task-17 offscreen tests: taxonomy editor, DSH dialog/page entry, detail_parts URLs.

No real network / real data writes: all reads and writes use in-memory fakes.
Run from repo root:
    python -X utf8 tools/test_qt_taxonomy.py
"""
from __future__ import annotations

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

from PyQt5.QtCore import QPoint, Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QLabel, QPushButton

from qt_app.api import ApiError
from qt_app.pages.artists_page import ArtistsPage
from qt_app.widgets.artist_dialog import ArtistDetailDialog
from qt_app.widgets.detail_parts import normalize_target
from qt_app.widgets.classify_dialog import ClassifyDialog
from test_qt_artist_dialog import (
    ART_ID, Check, DummyImages, FakeAPI, FakeShell, _process_events, drain, settle,
)

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

SHOT_DIR = ROOT / "app" / "screenshots" / "qt" / "taxonomy"
SUBJECT = ["人物插画", "人物场景", "人物立绘", "纯场景", "概念设计", "同人", "原创",
           "Q版/萌系", "机械/科幻", "奇幻/怪兽", "漫画/分镜"]
STYLE = ["日系", "厚涂", "赛璐璐/平涂", "水彩/绘本", "极简/线稿", "暗黑/哥特",
         "复古/怀旧", "时尚/潮流", "清新/治愈", "写实"]
SUBJ_COUNTS = [7, 4, 3, 2, 2, 5, 6, 2, 1, 1, 1]
STYLE_COUNTS = [9, 6, 3, 2, 1, 1, 1, 1, 2, 1]
DEFAULTS = {"subject": ["人物插画", "日系"], "style": ["厚涂", "赛璐璐/平涂"]}


def categories_payload(unclassified=199, missing=7, custom=None):
    counts = dict(zip(SUBJECT, SUBJ_COUNTS))
    counts.update(dict(zip(STYLE, STYLE_COUNTS)))
    for k, v in zip(STYLE, STYLE_COUNTS):
        counts[k] = v
    # 日系 lives in STYLE but defaults also list it; counts overridden by STYLE_COUNTS.
    return {
        "ok": True, "applies_to": "插画师",
        "main_tag_labels": {"未分类": "未分类", "插画师": "画师", "画师": "画师", "视觉设计": "视觉设计", "其他": "其他"},
        "groups": [
            {"key": "subject", "label": "内容题材", "items": list(SUBJECT)},
            {"key": "style", "label": "画风", "items": list(STYLE)},
        ],
        "custom_items": list(custom or []), "counts": counts,
        "unclassified": unclassified, "missing_subtags": missing,
        "classified": 462 - unclassified, "total_artists": 462,
    }


def running_snap(processed=2, total=199, failed=1, started="2026-12-19T10:00:00+08:00"):
    return {"state": "running", "running": True, "processed": processed, "total": total,
            "failed": failed, "skipped": 0, "started_at": started, "finished_at": "",
            "current": {"artist_id": ART_ID, "name": "测试画师·墨", "index": processed + 1},
            "message": "", "error": None}


def done_snap(started="2026-12-19T10:00:00+08:00", finished="2026-12-19T10:05:00+08:00",
              processed=199, total=199, failed=1, skipped=2):
    return {"state": "done", "running": False, "processed": processed, "total": total,
            "failed": failed, "skipped": skipped, "started_at": started, "finished_at": finished,
            "current": "", "message": "已完成自动分类。", "error": None}


class FakeTaxAPI(FakeAPI):
    def __init__(self, xss=False, artist_overrides=None, custom_items=None):
        super().__init__(xss=xss)
        if artist_overrides:
            self.artist_data.update(deepcopy(artist_overrides))
        self.categories_payload = categories_payload(custom=custom_items)
        self.categories_calls = 0
        self.classify_snap = {"state": "idle", "running": False, "processed": 0, "total": 199,
                              "failed": 0, "skipped": 0, "started_at": "", "finished_at": "",
                              "current": "", "message": "", "error": None}
        self.classify_start_response = None
        self.classify_cancel_response = None
        self.classify_run_error = None
        self.classify_cancel_error = None
        self.classify_run_calls = []
        self.classify_cancel_calls = []
        self.classify_status_calls = 0
        self._paged = [
            {"id": "mock_a1", "name": "测试画师·墨", "platform": "pixiv", "main_tag": "插画师",
             "sub_tags": ["人物插画"], "style_tags": ["厚涂"], "folder_id": "", "avatar": "",
             "work_count": 6, "preview_count": 0, "crawler_active": True, "crawler_count": 6,
             "is_favorite": False, "is_pinned": False, "stats": {"followers": 1200, "works": 6}},
            {"id": "mock_a2", "name": "风景练习者", "platform": "twitter", "main_tag": "插画师",
             "sub_tags": ["纯场景", "水彩/绘本"], "style_tags": ["水彩/绘本"], "folder_id": "",
             "avatar": "", "work_count": 4, "preview_count": 0, "crawler_active": False,
             "is_favorite": True, "is_pinned": False, "stats": {"followers": 520, "works": 4}},
            {"id": "mock_a3", "name": "未分类的新人", "platform": "pixiv", "main_tag": "未分类",
             "sub_tags": [], "style_tags": [], "folder_id": "", "avatar": "",
             "work_count": 1, "preview_count": 0, "crawler_active": False,
             "is_favorite": False, "is_pinned": False, "stats": {"followers": 20, "works": 1}},
        ]

    # --- taxonomy / classify (mock only) ---
    def categories(self):
        self._rec("get", "/api/categories")
        self.categories_calls += 1
        self._maybe_fail("get", "/api/categories")
        return deepcopy(self.categories_payload)

    def classify_status(self):
        self._rec("get", "/api/classify/status")
        self.classify_status_calls += 1
        self._maybe_fail("get", "/api/classify/status")
        return deepcopy(self.classify_snap)

    def classify_run(self, mode="unclassified", **kwargs):
        body = {"mode": str(mode)}
        body.update({k: v for k, v in kwargs.items() if v is not None})
        self._rec("post", "/api/classify/run", body)
        self.classify_run_calls.append((str(mode), deepcopy(kwargs)))
        if self.classify_run_error is not None:
            exc, self.classify_run_error = self.classify_run_error, None
            raise exc
        return deepcopy(self.classify_start_response if self.classify_start_response is not None else self.classify_snap)

    def classify_cancel(self):
        self._rec("post", "/api/classify/cancel", {})
        self.classify_cancel_calls.append(True)
        if self.classify_cancel_error is not None:
            exc, self.classify_cancel_error = self.classify_cancel_error, None
            raise exc
        return deepcopy(self.classify_cancel_response if self.classify_cancel_response is not None else self.classify_snap)

    # --- page read endpoints (only used by page DSH tests; never real network) ---
    def artists(self, **params):
        self._rec("get", "/api/artists", params or None)
        self._maybe_fail("get", "/api/artists")
        return {"ok": True, "artists": deepcopy(self._paged), "total": len(self._paged)}

    def health(self):
        self._rec("get", "/api/health")
        return {"ok": True, "data": {"artists": len(self._paged)}}

    def crawler(self):
        self._rec("get", "/api/crawler")
        return {"ok": True, "counts": {"artists": 1}}


class FakeTaxShell(FakeShell):
    def __init__(self, api):
        super().__init__(api, DummyImages())
        self.refresh_meta_calls = 0
        self.show_calls = []

    def refresh_meta(self):
        self.refresh_meta_calls += 1

    def show_artist(self, aid, artist=None):
        self.show_calls.append((str(aid), artist))


def pump(shell, owner=None, ms=20, rounds=3):
    for _ in range(rounds):
        QTest.qWait(ms)
        _process_events()
        drain(shell, owner)
    _process_events()


def make_detail(api, workdir):
    shell = FakeTaxShell(api)
    dlg = ArtistDetailDialog(api, api.artist_data["id"], artist=deepcopy(api.artist_data),
                             shell=shell, images=shell.images, data_dir=str(workdir))
    # 详情弹窗是真实可见窗口：inline error 的 isVisible() 只有在 show 后才有意义。
    dlg.show()
    drain(shell, dlg)
    pump(shell, dlg)
    return dlg, shell


def make_classify(api, shell, poll_ms=80):
    dlg = ClassifyDialog(shell=shell, api=api, poll_ms=poll_ms)
    dlg.show()
    drain(shell, dlg)
    pump(shell, dlg, ms=5, rounds=1)
    return dlg


def shot(widget, name, checks):
    out = SHOT_DIR / name
    out.parent.mkdir(parents=True, exist_ok=True)
    img = widget.grab()
    saved = img.save(str(out))
    checks.ok("screenshot saved: %s" % name, saved and out.exists() and out.stat().st_size > 5000,
              out.stat().st_size if out.exists() else 0)
    print("  SHOT %s  %dx%d  %d bytes" % (out, img.width(), img.height(), out.stat().st_size))
    return out


def click_chip(dlg, label):
    btn = dlg._tax_chip_buttons[label]
    btn.click()
    _process_events()


# ---------------------------------------------------------------------------
# 1) detail dialog taxonomy editor
# ---------------------------------------------------------------------------
def run_detail(checks, app):
    with tempfile.TemporaryDirectory(prefix="tax_test_") as tmp:
        # FakeAPI 默认 sub_tags 含「厚涂」（旧用例用），本段按“人物插画 + 日系”的
        # 已保存草稿验证预选/取消，因此显式覆盖；style_tags 仍保留旧夹具值。
        api = FakeTaxAPI(artist_overrides={"sub_tags": ["人物插画", "日系"]})
        dlg, shell = make_detail(api, tmp)
        try:
            checks.ok("detail opened with taxonomy loaded", dlg._tax_loaded and not dlg._tax_loading)
            checks.eq("two taxonomy groups", [g["key"] for g in dlg._tax_groups], ["subject", "style"])
            checks.eq("21 chips rendered", len(dlg._tax_chip_buttons), 21)
            checks.ok("chips host present", dlg.tax_chips_host is not None and dlg.tax_chips_host.objectName() == "dtTaxChipsHost")
            for lab, cnt in (("人物插画", 7), ("纯场景", 2), ("日系", 9), ("写实", 1)):
                b = dlg._tax_chip_buttons[lab]
                checks.eq("chip text name+count %s" % lab, b.text(), "%s  %d" % (lab, cnt))
                checks.ok("chip checkable/accessible %s" % lab, b.isCheckable() and lab in b.accessibleName())
            checks.ok("saved sub_tags preselected", dlg._tax_chip_buttons["人物插画"].isChecked()
                      and dlg._tax_chip_buttons["日系"].isChecked())
            checks.ok("unselected chip off", not dlg._tax_chip_buttons["厚涂"].isChecked())
            checks.eq("main combo canonical data", dlg.tax_main_combo.currentData(), "插画师")
            checks.eq("main combo display label", dlg.tax_main_combo.currentText(), "画师")
            checks.ok("scope hint for illustrator", dlg.tax_scope_hint.property("kind") == "hint"
                      and "细分标签" in dlg.tax_scope_hint.text())
            checks.ok("tax section sits in left column", dlg.findChild(QPushButton, "dtTaxSaveBtn") is not None)
            checks.ok("save disabled before edits", not dlg.tax_save_btn.isEnabled())
            checks.ok("style_tags separate untouched", dlg.artist["style_tags"] == ["厚涂", "赛璐璐/平涂"])
            checks.eq("no writes on open", len(api.of("patch")), 0)

            # keyboard reachability: focus a chip and press Space to toggle it on.
            chip = dlg._tax_chip_buttons["纯场景"]
            chip.setFocus()
            _process_events()
            QTest.keyClick(chip, Qt.Key_Space)
            _process_events()
            checks.ok("keyboard Space toggles chip", chip.isChecked() and "纯场景" in dlg._tax_draft_subs)
            checks.ok("dirty state after keyboard select", dlg._tax_is_dirty() and dlg.tax_save_btn.isEnabled())

            # multi-select, same group + cross group, no write until save.
            click_chip(dlg, "厚涂")
            click_chip(dlg, "人物场景")
            checks.eq("multi-select OR draft order", dlg._tax_draft_subs, ["人物插画", "日系", "纯场景", "厚涂", "人物场景"])
            checks.ok("selected summary shows count and dirty", "已选 5 / 10" in dlg.tax_selected_label.text()
                      and "有未保存更改" in dlg.tax_selected_label.text(), dlg.tax_selected_label.text())
            checks.eq("still no PATCH before save", len(api.of("patch")), 0)
            click_chip(dlg, "纯场景")
            checks.ok("deselect removes chip", "纯场景" not in dlg._tax_draft_subs and not dlg._tax_chip_buttons["纯场景"].isChecked())

            # discard restores saved state and reports info toast.
            since = len(shell.toasts)
            dlg.tax_discard_btn.click()
            pump(shell, dlg, ms=10, rounds=1)
            checks.eq("discard restores saved draft", dlg._tax_draft_subs, ["人物插画", "日系"])
            checks.ok("discard re-renders checked chips", dlg._tax_chip_buttons["人事插画" if False else "人物插画"].isChecked()
                      and not dlg._tax_chip_buttons["厚涂"].isChecked())
            checks.ok("discard toast", any("已放弃" in t for t, _k, _m in shell.toasts[since:]))
            checks.eq("discard writes nothing", len(api.of("patch")), 0)

            # custom tag validation + add + deselect cleanup.
            since = len(shell.toasts)
            edit = dlg.tax_custom_edit
            add_btn = dlg.findChild(QPushButton, "dtTaxAddCustomBtn")
            edit.setText("   "); add_btn.click(); _process_events()
            checks.ok("empty custom rejected", dlg.tax_error_label.isVisible() and "请输入" in dlg.tax_error_label.text())
            edit.setText("<b>bad</b>"); add_btn.click(); _process_events()
            checks.ok("custom HTML chars rejected", dlg.tax_error_label.isVisible()
                      and "普通文字" in dlg.tax_error_label.text() and not dlg._tax_is_dirty())
            edit.setText("像素风"); add_btn.click(); _process_events()
            checks.ok("custom tag added as chip", "像素风" in dlg._tax_draft_subs
                      and "像素风" in dlg._tax_chip_buttons and dlg._tax_chip_buttons["像素风"].isChecked())
            checks.ok("custom chip appears in custom group", dlg._tax_chip_buttons["像素风"].property("taxGroup") == "custom")
            checks.ok("custom summary notes custom count", "其中自定义 1 个" in dlg.tax_selected_label.text())
            checks.ok("custom error cleared on success", not dlg.tax_error_label.isVisible())
            click_chip(dlg, "像素风")
            pump(shell, dlg, ms=5, rounds=1)
            checks.ok("draft-only custom chip removed after deselect", "像素风" not in dlg._tax_draft_subs
                      and "像素风" not in dlg._tax_chip_buttons)
            checks.ok("back to no dirty state", not dlg._tax_is_dirty() and not dlg.tax_save_btn.isEnabled())

            # MAX 10 cap: add 8 custom tags on top of saved 2, the 11th must be rejected.
            for i in range(8):
                dlg.tax_custom_edit.setText("自定义%02d" % (i + 1))
                dlg.findChild(QPushButton, "dtTaxAddCustomBtn").click()
                _process_events()
                if i < 7:
                    checks.ok("custom %d added within cap" % (i + 3), "自定义%02d" % (i + 1) in dlg._tax_draft_subs)
            checks.eq("max 10 selected", len(dlg._tax_draft_subs), 10)
            dlg.tax_custom_edit.setText("超限标签")
            dlg.findChild(QPushButton, "dtTaxAddCustomBtn").click()
            pump(shell, dlg, ms=5, rounds=1)
            checks.ok("11th tag rejected at cap", "最多选择 10" in dlg.tax_error_label.text()
                      and "超限标签" not in dlg._tax_draft_subs and len(dlg._tax_draft_subs) == 10)
            dlg.tax_discard_btn.click()
            pump(shell, dlg, ms=5, rounds=1)
            checks.eq("discard after cap restores saved", dlg._tax_draft_subs, ["人物插画", "日系"])

            # 1) PATCH sub_tags only, on success, and preserve style_tags.
            click_chip(dlg, "人物场景")
            click_chip(dlg, "厚涂")
            dlg.tax_custom_edit.setText("像素风"); dlg.findChild(QPushButton, "dtTaxAddCustomBtn").click(); _process_events()
            expected_subs = ["人物插画", "日系", "人物场景", "厚涂", "像素风"]
            checks.eq("draft before save", dlg._tax_draft_subs, expected_subs)
            since = len(shell.toasts)
            changed_before = len(getattr(dlg, "_changed_events", []))
            dlg._changed_events = getattr(dlg, "_changed_events", [])
            try:
                dlg.changed.connect(lambda: dlg._changed_events.append(1))
            except Exception:
                pass
            dlg.tax_save_btn.click()
            pump(shell, dlg, ms=15, rounds=4)
            patches = api.of("patch")
            checks.eq("one PATCH after save", len(patches), 1)
            checks.eq("PATCH body only sub_tags", sorted((patches[-1][2] or {}).keys()), ["sub_tags"])
            checks.eq("PATCH sub_tags value", (patches[-1][2] or {}).get("sub_tags"), expected_subs)
            checks.eq("saved artist sub_tags", dlg.artist.get("sub_tags"), expected_subs)
            checks.eq("style_tags untouched", dlg.artist.get("style_tags"), ["厚涂", "赛璐璐/平涂"])
            checks.ok("changed emitted on save", len(getattr(dlg, "_changed_events", [])) >= 1)
            checks.ok("success toast", any("已保存画师分类" in t and k == "success" for t, k, _m in shell.toasts[since:]), shell.toasts[since:])
            checks.ok("save disabled after success", not dlg._tax_is_dirty() and not dlg.tax_save_btn.isEnabled())
            checks.ok("chips rebuilt checked after save", dlg._tax_chip_buttons["人物场景"].isChecked()
                      and dlg._tax_chip_buttons["像素风"].isChecked() and dlg._tax_chip_buttons["厚涂"].isChecked())
            checks.ok("quiet categories reloaded", api.categories_calls >= 2)
            checks.ok("no error after save", not dlg.tax_error_label.isVisible())

            # 2) Change main tag only: PATCH only main_tag; sub_tags + style_tags are kept.
            before_subs = deepcopy(dlg.artist["sub_tags"])
            idx = dlg.tax_main_combo.findData("视觉设计")
            checks.ok("main combo includes non-illustrator option", idx >= 0)
            dlg.tax_main_combo.setCurrentIndex(idx)
            _process_events()
            checks.eq("main draft updated", dlg._tax_draft_main, "视觉设计")
            checks.ok("scope switches to warning for non-illustrator", dlg.tax_scope_hint.property("kind") == "warn"
                      and "不会被强制清空" in dlg.tax_scope_hint.text(), dlg.tax_scope_hint.text())
            checks.ok("saved sub_tags stay checked under other main tag", dlg._tax_chip_buttons["人物插画"].isChecked()
                      and dlg._tax_chip_buttons["像素风"].isChecked())
            since = len(shell.toasts)
            dlg.tax_save_btn.click()
            pump(shell, dlg, ms=15, rounds=4)
            patches = api.of("patch")
            checks.eq("second PATCH main only", (patches[-1][2] or {}), {"main_tag": "视觉设计"})
            checks.eq("canonical main saved", dlg.artist.get("main_tag"), "视觉设计")
            checks.eq("sub_tags preserved after main change", dlg.artist.get("sub_tags"), before_subs)
            checks.eq("style_tags still untouched", dlg.artist.get("style_tags"), ["厚涂", "赛璐璐/平涂"])
            checks.ok("main-change toast mentions main tag", any("主分类已更新" in t and "视觉设计" in t for t, _k, _m in shell.toasts[since:]))
            checks.ok("warning scope persists after save", dlg.tax_scope_hint.property("kind") == "warn")

            # screenshots: full width and compact.
            dlg.resize(1440, 900); pump(shell, dlg, ms=40, rounds=2)
            checks.ok("dialog 1440 geometry", dlg.width() == 1440 and dlg.height() == 900, dlg.size())
            shot(dlg, "detail_taxonomy_mock_1440.png", checks)
            dlg.resize(960, 640); pump(shell, dlg, ms=80, rounds=2)
            checks.ok("dialog compact geometry", dlg.width() == 960 and dlg.height() == 640, dlg.size())
            shot(dlg, "detail_taxonomy_mock_960.png", checks)
            checks.ok("no horizontal scrollbar on left column at 960", not dlg.left_scroll.horizontalScrollBar().isVisible())
            checks.ok("no callback errors", not shell.callback_errors)
        finally:
            dlg.close(); _process_events()

        # 3) Failure rollback (fresh dialog).
        api2 = FakeTaxAPI(artist_overrides={"sub_tags": ["人物插画", "日系"]})
        dlg2, shell2 = make_detail(api2, tmp)
        try:
            click_chip(dlg2, "厚涂")
            checks.ok("dirty before failure", dlg2._tax_is_dirty())
            api2.failures.append(("patch", "/api/artists/" + ART_ID, ApiError("模拟网络错误", 0, "connection_error")))
            since = len(shell2.toasts)
            dlg2.tax_save_btn.click()
            pump(shell2, dlg2, ms=15, rounds=3)
            checks.eq("one failed PATCH", len(api2.of("patch")), 1)
            checks.ok("failure surfaces inline error", dlg2.tax_error_label.isVisible()
                      and "保存分类失败" in dlg2.tax_error_label.text() and "模拟网络错误" in dlg2.tax_error_label.text(),
                      dlg2.tax_error_label.text())
            checks.ok("failure toast error", any("保存分类失败" in t and k == "error" for t, k, _m in shell2.toasts[since:]), shell2.toasts[since:])
            checks.ok("draft rolled back to saved", not dlg2._tax_is_dirty() and dlg2._tax_chip_buttons["厚涂"].isChecked() is False
                      and dlg2._tax_chip_buttons["人物插画"].isChecked() and dlg2._tax_chip_buttons["日系"].isChecked())
            checks.eq("saved artist data unchanged in fake", api2.artist_data.get("sub_tags"), ["人物插画", "日系"])
            checks.eq("style_tags unchanged after failure", api2.artist_data.get("style_tags"), ["厚涂", "赛璐璐/平涂"])
            checks.ok("save disabled after rollback", not dlg2.tax_save_btn.isEnabled())
            checks.ok("inline error remains visible after rollback", dlg2.tax_error_label.isVisible())
            # retry after failure (error consumed by _maybe_fail on first call).
            click_chip(dlg2, "纯场景")
            checks.ok("chip click clears old error", not dlg2.tax_error_label.isVisible())
            dlg2.tax_save_btn.click()
            pump(shell2, dlg2, ms=15, rounds=4)
            checks.eq("retry PATCH succeeds", (api2.of("patch")[-1][2] or {}).get("sub_tags"), ["人物插画", "日系", "纯场景"])
            checks.eq("retry saved artist sub_tags", dlg2.artist.get("sub_tags"), ["人物插画", "日系", "纯场景"])
            checks.ok("retry error cleared", not dlg2.tax_error_label.isVisible())
        finally:
            dlg2.close(); _process_events()

        # 4) Non-illustrator archive with saved sub_tags: warn, show, keep; save sub_tags only.
        api3 = FakeTaxAPI(artist_overrides={"main_tag": "视觉设计", "sub_tags": ["人物插画", "日系"], "style_tags": ["厚涂"]})
        dlg3, shell3 = make_detail(api3, tmp)
        try:
            checks.eq("non-illustrator main shown", dlg3.tax_main_combo.currentData(), "视觉设计")
            checks.ok("non-illustrator scope warning", dlg3.tax_scope_hint.property("kind") == "warn"
                      and "不会被强制清空" in dlg3.tax_scope_hint.text(), dlg3.tax_scope_hint.text())
            checks.ok("saved sub_tags displayed and checked", dlg3._tax_chip_buttons["人物插画"].isChecked()
                      and dlg3._tax_chip_buttons["日系"].isChecked())
            click_chip(dlg3, "纯场景")
            dlg3.tax_save_btn.click()
            pump(shell3, dlg3, ms=15, rounds=4)
            body = api3.of("patch")[-1][2]
            checks.eq("non-illustrator save body keys", sorted(body.keys()), ["sub_tags"])
            checks.ok("sub_tags kept, main_tag untouched", "视觉设计" == dlg3.artist.get("main_tag")
                      and dlg3.artist.get("sub_tags") == ["人物插画", "日系", "纯场景"])
            checks.eq("style_tags untouched non-illustrator", dlg3.artist.get("style_tags"), ["厚涂"])
            checks.ok("still warning after sub-save", dlg3.tax_scope_hint.property("kind") == "warn")
        finally:
            dlg3.close(); _process_events()

        # 5) Taxonomy load failure + retry, with fallback saved chips readable/disabled.
        api4 = FakeTaxAPI()
        api4.failures.append(("get", "/api/categories", ApiError("模拟分类接口失败", 500, "internal_error")))
        dlg4, shell4 = make_detail(api4, tmp)
        try:
            checks.ok("taxonomy failure flagged", not dlg4._tax_loaded and "读取分类选项失败" in dlg4.tax_error_label.text()
                      and "模拟分类接口失败" in dlg4.tax_error_label.text(), dlg4.tax_error_label.text())
            checks.ok("reload button visible on failure", dlg4.tax_reload_btn.isVisible())
            checks.ok("controls disabled on failure", dlg4.tax_main_combo.isEnabled() is False
                      and dlg4.tax_custom_edit.isEnabled() is False and dlg4.tax_save_btn.isEnabled() is False)
            checks.ok("saved chips fallback visible but disabled", "人物插画" in dlg4._tax_chip_buttons
                      and dlg4._tax_chip_buttons["日系"].isChecked()
                      and dlg4._tax_chip_buttons["日系"].isEnabled() is False)
            dlg4.tax_reload_btn.click(); pump(shell4, dlg4, ms=20, rounds=4)
            checks.ok("reload recovers taxonomy", dlg4._tax_loaded and len(dlg4._tax_chip_buttons) == 21
                      and not dlg4.tax_error_label.isVisible() and dlg4.tax_custom_edit.isEnabled())
            checks.ok("reload clears error and shows saved selections", dlg4._tax_chip_buttons["人物插画"].isChecked())
        finally:
            dlg4.close(); _process_events()

        # 6) XSS: hostile custom_items rendered as literal QPushButton text and sent literally.
        api5 = FakeTaxAPI(custom_items=['<img src=x onerror=alert(1)>'])
        dlg5, shell5 = make_detail(api5, tmp)
        try:
            payload = '<img src=x onerror=alert(1)>'
            checks.ok("hostile custom chip present as literal key", payload in dlg5._tax_chip_buttons)
            b = dlg5._tax_chip_buttons[payload]
            checks.eq("hostile chip text literal", b.text(), payload + "  0")
            checks.ok("tax labels plain text only", dlg5.tax_scope_hint.textFormat() == Qt.PlainText
                      and dlg5.tax_error_label.textFormat() == Qt.PlainText and dlg5.tax_selected_label.textFormat() == Qt.PlainText)
            click_chip(dlg5, payload)
            checks.ok("hostile tag selectable without executing markup", b.isChecked() and payload in dlg5._tax_draft_subs)
            old_error = dlg5.tax_error_label.text()
            edit = dlg5.tax_custom_edit
            # Literal HTML input must be rejected, not rendered.
            edit.setText("<script>x</script>"); dlg5.findChild(QPushButton, "dtTaxAddCustomBtn").click(); _process_events()
            checks.ok("script input rejected as plain validation error", dlg5.tax_error_label.isVisible()
                      and "不能包含" in dlg5.tax_error_label.text() and "普通文字" in dlg5.tax_error_label.text()
                      and "<script>" not in dlg5._tax_draft_subs, dlg5.tax_error_label.text())
            # Save literal custom item from server; PATCH body keeps raw string, no style_tags.
            dlg5.tax_save_btn.click(); pump(shell5, dlg5, ms=15, rounds=4)
            body = api5.of("patch")[-1][2] if api5.of("patch") else {}
            checks.ok("hostile custom tag saved literally in body", payload in (body.get("sub_tags") or [])
                      and set(body.keys()) == {"sub_tags"})
            checks.eq("hostile save leaves style_tags", dlg5.artist.get("style_tags"), ["厚涂", "赛璐璐/平涂"])
            checks.ok("no AutoText/RichText in tax QLabels", all(
                lab.textFormat() in (Qt.PlainText,) for lab in dlg5.findChildren(QLabel)
                if lab.objectName().startswith("dtTax")))
        finally:
            dlg5.close(); _process_events()

    return checks.n


# ---------------------------------------------------------------------------
# 2) DSH classify dialog
# ---------------------------------------------------------------------------
def run_classify(checks, app):
    api = FakeTaxAPI()
    shell = FakeTaxShell(api)
    api.classify_snap = {"state": "idle", "running": False, "processed": 0, "total": 199,
                         "failed": 0, "skipped": 0, "started_at": "", "finished_at": "",
                         "current": "", "message": "", "error": None}
    dlg = make_classify(api, shell)
    try:
        checks.eq("default poll interval constant 1.8s", ClassifyDialog.POLL_MS, 1800)
        checks.eq("custom poll interval honored", dlg._poll_timer.interval(), 80)
        checks.ok("context loaded", dlg._context_loaded and dlg._state == "idle")
        checks.eq("no run on open", len(api.classify_run_calls), 0)
        checks.eq("no cancel on open", len(api.classify_cancel_calls), 0)
        checks.ok("counts label exact", dlg._counts_label.text() ==
                  "待分类：未分类 199 位 · 待补二级分类 7 位 · 已分类 263 / 462 位", dlg._counts_label.text())
        checks.ok("mode radios show counts", "199 位" in dlg._radio_unclassified.text()
                  and "7 位" in dlg._radio_missing.text())
        checks.eq("start button pending count", dlg._start_btn.text(), "开始自动分类（199 位）")
        checks.ok("start enabled; cancel hidden", dlg._start_btn.isEnabled() and not dlg._cancel_btn.isVisible())
        checks.eq("idle badge", dlg._state_badge.text(), "待运行")
        checks.eq("availability ready", dlg._availability_label.text(), "DSH 服务：可用")
        checks.ok("error hidden; retry label", not dlg._error_label.isVisible() and dlg._retry_btn.text() == "刷新状态")
        checks.ok("retry enabled, timer not running", dlg._retry_btn.isEnabled() and not dlg._poll_timer.isActive())
        checks.ok("error label plain text", dlg._error_label.textFormat() == Qt.PlainText)
        shot(dlg, "classify_mock_idle.png", checks)

        # missing-subtag mode selectable and reflected in button (no POST).
        dlg._radio_missing.setChecked(True); _process_events()
        checks.eq("missing mode pending count", dlg._start_btn.text(), "开始自动分类（7 位）")
        dlg._radio_unclassified.setChecked(True); _process_events()
        checks.eq("unclassified mode restored", dlg._start_btn.text(), "开始自动分类（199 位）")

        # start -> running snapshot -> manual poll steps
        api.classify_start_response = running_snap(2)
        api.classify_snap = running_snap(2)
        since = len(shell.toasts)
        dlg._start_btn.click()
        drain(shell, dlg); _process_events()
        checks.eq("POST run exactly once, default mode", api.classify_run_calls, [("unclassified", {})])
        checks.eq("run body only mode", api.of("post", "/api/classify/run")[-1][2], {"mode": "unclassified"})
        checks.ok("state running after start", dlg._state == "running" and dlg._snap.get("processed") == 2)
        checks.eq("running badge", dlg._state_badge.text(), "● 运行中")
        checks.ok("start button disabled/label running", not dlg._start_btn.isEnabled() and dlg._start_btn.text() == "任务运行中…")
        checks.ok("cancel visible+enabled while running", dlg._cancel_btn.isVisible() and dlg._cancel_btn.isEnabled()
                  and dlg._cancel_btn.text() == "停止任务")
        checks.ok("mode radios disabled while running", not dlg._radio_unclassified.isEnabled() and not dlg._radio_missing.isEnabled())
        checks.ok("poll timer scheduled", dlg._poll_timer.isActive())
        checks.ok("progress reflects snapshot", dlg._progress.maximum() == 199 and dlg._progress.value() == 2)
        checks.ok("progress text exact", dlg._progress_text.text() == "正在分类：已处理 2 / 199，失败 1", dlg._progress_text.text())
        checks.ok("current artist text", dlg._current_text.text() == "当前第 3 位：测试画师·墨（%s）" % ART_ID
                  and dlg._current_text.isVisible(), dlg._current_text.text())
        checks.eq("no completion toast yet", len(shell.toasts), since)
        fired_before = len(getattr(dlg, "_emitted_keys", set()))
        try:
            dlg.dataChanged.connect(lambda: setattr(dlg, "_dc_n", getattr(dlg, "_dc_n", 0) + 1))
        except Exception:
            pass
        shot(dlg, "classify_mock_running.png", checks)

        api.classify_snap = running_snap(120)
        dlg._poll_tick(); drain(shell, dlg); _process_events()
        checks.ok("poll updates processed/current", dlg._snap.get("processed") == 120 and dlg._progress.value() == 120
                  and "第 121 位" in dlg._current_text.text(), dlg._current_text.text())
        checks.ok("poll reschedules timer", dlg._poll_timer.isActive())
        checks.ok("status polling used GET", api.of("get", "/api/classify/status") and len(api.of("post", "/api/classify/run")) == 1)
        checks.eq("no toast during running polls", len(shell.toasts), since)

        # closing only stops local timer; does not cancel; reopen recovers running state.
        dlg._close_btn.click(); _process_events()
        checks.ok("close sets closed & stops timer", dlg._closed and not dlg._poll_timer.isActive())
        checks.eq("close does not cancel backend", len(api.classify_cancel_calls), 0)
        dlg2 = make_classify(api, shell)
        dlg2.dataChanged.connect(lambda: setattr(dlg2, "_dc_n", getattr(dlg2, "_dc_n", 0) + 1))
        try:
            checks.ok("reopen recovers running state", dlg2._state == "running" and dlg2._snap.get("processed") == 120)
            checks.ok("recovered controls: disabled start, visible cancel", not dlg2._start_btn.isEnabled()
                      and dlg2._cancel_btn.isVisible() and dlg2._poll_timer.isActive())
            checks.ok("recovered progress/current", dlg2._progress.value() == 120 and "第 121 位" in dlg2._current_text.text())
            checks.eq("reopen does not run again", len(api.classify_run_calls), 1)
            checks.eq("reopen no toast", len(shell.toasts), since)

            # finish: poll done, toast, dataChanged, refresh stats once, timer stops.
            api.classify_snap = done_snap()
            api.categories_payload.update({"unclassified": 0, "missing_subtags": 0, "classified": 462})
            dlg2._poll_tick(); drain(shell, dlg2); pump(shell, dlg2, ms=20, rounds=4)
            checks.eq("state done", dlg2._state, "done")
            checks.eq("done badge", dlg2._state_badge.text(), "已完成")
            checks.ok("progress finalized", dlg2._progress.maximum() == 199 and dlg2._progress.value() == 199)
            checks.ok("done progress text exact", dlg2._progress_text.text() == "分类完成：已处理 199 / 199，失败 1，跳过 2", dlg2._progress_text.text())
            checks.ok("current hidden on done", not dlg2._current_text.isVisible())
            checks.ok("message shown on done", "已完成自动分类" in dlg2._message_text.text() and dlg2._message_text.isVisible())
            checks.ok("poll timer stopped on done", not dlg2._poll_timer.isActive())
            # 快照里未分类/待补均为 0：没有可处理对象，按真实语义禁用开始按钮
            # （与重开终态时的 “start disabled pending 0” 保持一致）。
            checks.ok("cancel hidden; start disabled when pending 0",
                      not dlg2._cancel_btn.isVisible() and dlg2._start_btn.isEnabled() is False)
            checks.eq("start label after pending cleared", dlg2._start_btn.text(), "开始自动分类")
            comp = [t for t, k, _m in shell.toasts[since:] if "DSH 自动分类完成" in t]
            checks.eq("completion toast once", len(comp), 1)
            checks.ok("completion toast text + warn kind", comp and comp[0] == "DSH 自动分类完成：已处理 199 / 199，失败 1（可在档案中手动修正），跳过 2。"
                      and any(k == "warn" for t, k, _m in shell.toasts[since:] if "完成" in t), shell.toasts[since:])
            checks.eq("dataChanged once", getattr(dlg2, "_dc_n", 0), 1)
            checks.ok("context reloaded after done", api.categories_calls >= 3, api.categories_calls)
            shot(dlg2, "classify_mock_done.png", checks)
        finally:
            dlg2.close(); _process_events()

        # reopening a finished run: display terminal snapshot, no duplicate toast/refresh.
        toasts_before = len(shell.toasts)
        cats_before = api.categories_calls
        dlg3 = make_classify(api, shell)
        try:
            checks.ok("terminal run recovered on open", dlg3._state == "done" and dlg3._state_badge.text() == "已完成"
                      and dlg3._progress.value() == 199)
            checks.eq("terminal open emits no toast", len(shell.toasts), toasts_before)
            checks.ok("terminal open does not loop-poll", not dlg3._poll_timer.isActive())
            checks.eq("terminal open only reads context", len(api.of("post", "/api/classify/run")), 1)
            checks.ok("terminal controls: start disabled pending 0", not dlg3._start_btn.isEnabled())
            checks.ok("terminal emits no dataChanged", not getattr(dlg3, "_emitted_keys", set()))
        finally:
            dlg3.close(); _process_events()

        # --- 503 at context open: unavailable, Chinese error, retry works ---
        api_b = FakeTaxAPI()
        shell_b = FakeTaxShell(api_b)
        api_b.failures.append(("get", "/api/classify/status",
                               ApiError("DSH 未配置：缺少 DSH_API_KEY，请先在设置中配置 DSH。", 503, "dsh_unavailable")))
        db = make_classify(api_b, shell_b)
        try:
            checks.ok("503 open: marked unavailable", db._unavailable and db._availability_label.text() == "DSH 服务：不可用")
            checks.ok("503 open: Chinese inline error", db._error_label.isVisible() and "DSH 自动分类暂不可用" in db._error_label.text()
                      and "DSH 未配置" in db._error_label.text(), db._error_label.text())
            checks.ok("503 open: start disabled, retry label", not db._start_btn.isEnabled() and db._retry_btn.text() == "重试")
            checks.ok("503 open: no run request", len(api_b.classify_run_calls) == 0)
            shot(db, "classify_mock_503.png", checks)
            api_b.classify_snap = {"state": "idle", "running": False, "processed": 0, "total": 199,
                                   "failed": 0, "skipped": 0, "started_at": "", "finished_at": "", "current": ""}
            db._retry_btn.click(); drain(shell_b, db); pump(shell_b, db, ms=5, rounds=1)
            checks.ok("503 retry recovers idle", db._state == "idle" and not db._unavailable
                      and not db._error_label.isVisible() and db._availability_label.text() == "DSH 服务：可用"
                      and db._start_btn.isEnabled() and db._retry_btn.text() == "刷新状态")
            # start -> POST 503: error shown, still retryable via button, no state corruption.
            api_b.classify_run_error = ApiError("DSH 调用失败：401 未授权（API Key 无效）", 503, "dsh_unavailable")
            since = len(shell_b.toasts)
            db._start_btn.click(); drain(shell_b, db); _process_events()
            checks.ok("start 503: Chinese inline error", db._error_label.isVisible()
                      and "启动自动分类失败" in db._error_label.text() and "DSH 调用失败" in db._error_label.text(),
                      db._error_label.text())
            checks.ok("start 503: error toast", any("DSH 自动分类启动失败" in t and k == "error" for t, k, _m in shell_b.toasts[since:]))
            checks.ok("start 503: stays idle, retry enabled", db._state == "idle" and db._start_btn.isEnabled()
                      and db._retry_btn.text() == "重试" and not db._poll_timer.isActive())
            checks.eq("start 503: one POST attempted", len(api_b.of("post", "/api/classify/run")), 1)
            api_b.classify_snap = running_snap(1, started="2026-12-19T10:10:00+08:00")
            api_b.classify_start_response = running_snap(1, started="2026-12-19T10:10:00+08:00")
            db._retry_btn.click(); drain(shell_b, db); _process_events()
            checks.ok("start retry after 503 runs", db._state == "running" and db._poll_timer.isActive()
                      and len(api_b.of("post", "/api/classify/run")) == 2)
            checks.eq("503 retry body still only mode", api_b.of("post", "/api/classify/run")[-1][2], {"mode": "unclassified"})
        finally:
            db.close(); _process_events()

        # --- 409 conflict adopts running snapshot; cancel stops with info toast ---
        api_c = FakeTaxAPI()
        shell_c = FakeTaxShell(api_c)
        dc = make_classify(api_c, shell_c)
        dc.dataChanged.connect(lambda: setattr(dc, "_dc_n", getattr(dc, "_dc_n", 0) + 1))
        try:
            conflict_snap = running_snap(7, started="2026-12-19T10:20:00+08:00")
            api_c.classify_run_error = ApiError("已有 DSH 自动分类任务正在进行中。", 409, "classify_conflict", payload=conflict_snap)
            since = len(shell_c.toasts)
            dc._start_btn.click(); drain(shell_c, dc); pump(shell_c, dc, ms=10, rounds=1)
            checks.eq("409 adopts running snapshot", dc._state, "running")
            checks.ok("409 keeps conflict message visible", dc._error_label.isVisible() and "已有" in dc._error_label.text()
                      and "正在进行" in dc._error_label.text(), dc._error_label.text())
            checks.ok("409 toast error", any("已有" in t and k == "error" for t, k, _m in shell_c.toasts[since:]))
            checks.ok("409 poll timer active; start disabled; cancel visible", dc._poll_timer.isActive()
                      and not dc._start_btn.isEnabled() and dc._cancel_btn.isVisible())
            checks.eq("409 only one run attempt", len(api_c.of("post", "/api/classify/run")), 1)
            api_c.classify_cancel_response = {"state": "cancelled", "running": False, "processed": 7, "total": 199,
                                              "failed": 1, "skipped": 0, "started_at": "2026-12-19T10:20:00+08:00",
                                              "finished_at": "2026-12-19T10:21:00+08:00", "current": "",
                                              "message": "已停止：已处理 7/199 位。"}
            # 取消后页面会重新读取一次 status；真实后端此时返回 cancelled 快照，
            # fake 也必须同步，否则会读到开始时的 running/旧 idle 快照。
            api_c.classify_snap = deepcopy(api_c.classify_cancel_response)
            api_c.categories_payload.update({"unclassified": 192, "classified": 270})
            since2 = len(shell_c.toasts)
            dc._cancel_btn.click(); drain(shell_c, dc); pump(shell_c, dc, ms=20, rounds=4)
            checks.eq("cancel POST once", len(api_c.classify_cancel_calls), 1)
            checks.eq("state cancelled", dc._state, "cancelled")
            checks.eq("cancelled badge", dc._state_badge.text(), "已停止")
            checks.ok("cancelled progress text", dc._progress_text.text() == "任务已停止：已处理 7 / 199，失败 1", dc._progress_text.text())
            checks.ok("cancel info toast", any("已停止 DSH 自动分类任务（已处理 7 / 199）" in t and k == "info" for t, k, _m in shell_c.toasts[since2:]), shell_c.toasts[since2:])
            checks.ok("cancel timer stopped; cancel hidden; start re-enabled", not dc._poll_timer.isActive()
                      and not dc._cancel_btn.isVisible() and dc._start_btn.isEnabled() and dc._start_btn.text() == "开始自动分类（192 位）")
            checks.ok("cancel error label cleared after cancelled poll", not dc._error_label.isVisible())
            checks.eq("cancel emitted dataChanged once", getattr(dc, "_dc_n", 0), 1)
        finally:
            dc.close(); _process_events()

        # --- poll failure then terminal backend error state ---
        api_d = FakeTaxAPI()
        shell_d = FakeTaxShell(api_d)
        dd = make_classify(api_d, shell_d)
        try:
            api_d.classify_start_response = running_snap(3, started="2026-12-19T10:30:00+08:00")
            api_d.classify_snap = running_snap(3, started="2026-12-19T10:30:00+08:00")
            dd._start_btn.click(); drain(shell_d, dd); _process_events()
            api_d.failures.append(("get", "/api/classify/status",
                                   ApiError("DSH 状态接口暂不可用：503", 503, "dsh_unavailable")))
            dd._poll_tick(); drain(shell_d, dd); _process_events()
            checks.ok("poll 503 stops timer and shows error", not dd._poll_timer.isActive()
                      and dd._poll_error != "" and dd._error_label.isVisible()
                      and "查询 DSH 状态失败" in dd._error_label.text(), dd._error_label.text())
            checks.ok("poll 503: unavailable label + retry enabled + cancel still visible", dd._availability_label.text() == "DSH 服务：不可用"
                      and dd._retry_btn.isEnabled() and dd._cancel_btn.isVisible())
            # backend error terminal from a later successful poll; fake is running watcher.
            api_d.classify_snap = {"state": "error", "running": False, "processed": 30, "total": 199, "failed": 2,
                                   "skipped": 0, "started_at": "2026-12-19T10:30:00+08:00",
                                   "finished_at": "2026-12-19T10:31:00+08:00", "current": "",
                                   "error": "DSH 返回 500：上游模型服务不可用", "message": "任务失败"}
            api_d.categories_payload.update({"unclassified": 169, "classified": 293})
            since = len(shell_d.toasts)
            dd._retry_btn.click(); drain(shell_d, dd); pump(shell_d, dd, ms=20, rounds=4)
            checks.eq("terminal backend state error", dd._state, "error")
            checks.eq("error badge", dd._state_badge.text(), "失败")
            checks.ok("backend error surfaced inline + message", dd._error_label.isVisible()
                      and "上游模型服务不可用" in dd._error_label.text() and "任务失败：已处理 30 / 199，失败 2" == dd._progress_text.text(),
                      (dd._error_label.text(), dd._progress_text.text()))
            checks.ok("error toast once", any("DSH 自动分类失败" in t and k == "error" for t, k, _m in shell_d.toasts[since:]))
            checks.ok("error state allows retry start", dd._start_btn.isEnabled()
                      and dd._start_btn.text() == "开始自动分类（169 位）" and dd._retry_btn.text() == "重试")
            checks.ok("error state timer stopped / cancel hidden", not dd._poll_timer.isActive() and not dd._cancel_btn.isVisible())
        finally:
            dd.close(); _process_events()

    finally:
        dlg.close(); _process_events()

    return checks.n


# ---------------------------------------------------------------------------
# 3) artists page: header DSH entry, page-level status, refresh, reopen
# ---------------------------------------------------------------------------
def run_page(checks, app, tmp):
    api = FakeTaxAPI()
    shell = FakeTaxShell(api)
    page = ArtistsPage(shell)
    page.resize(1440, 900)
    page.show()
    page.on_show()
    pump(shell, page, ms=20, rounds=4)
    try:
        checks.ok("artists page loaded via fake", page._loaded and len(page._artists) == 3, len(page._artists))
        checks.ok("header entry button exists", page._dsh_btn.objectName() == "artistDshClassifyBtn"
                  and page._dsh_btn.text() == "DSH 自动分类（199）", page._dsh_btn.text())
        checks.ok("header entry status label hidden at idle", page._dsh_status_label.isVisible() is False)
        checks.ok("idle timer 5s; no POST", page._dsh_timer.isActive() and page._dsh_timer.interval() == 5000
                  and len(api.of("post")) == 0)
        checks.ok("page-level initial poll GET only", len(api.of("get", "/api/classify/status")) >= 1
                  and len(api.of("get", "/api/categories")) >= 1)
        # header layout checks at 1440
        p_btn = page._dsh_btn.mapTo(page, QPoint(0, 0))
        p_cnt = page._count_label.mapTo(page, QPoint(0, 0))
        checks.ok("button within page right edge @1440", p_btn.x() + page._dsh_btn.width() <= page.width() - 4,
                  (p_btn.x(), page._dsh_btn.width(), page.width()))
        checks.ok("button placed right of count", p_btn.x() >= p_cnt.x() + page._count_label.width() - 2,
                  (p_btn.x(), p_cnt.x(), page._count_label.width()))
        shot(page, "artists_page_dsh_idle_mock_1440.png", checks)

        # running snapshot observed by visible page: status text + 2s timer.
        started = "2026-12-19T10:40:00+08:00"
        api.classify_snap = running_snap(2, started=started)
        page._poll_dsh_status(); drain(shell, page); _process_events()
        checks.ok("page status label visible/running text", page._dsh_status_label.isVisible()
                  and page._dsh_status_label.text() == "DSH 自动分类中：已处理 2/199 · 失败 1", page._dsh_status_label.text())
        checks.ok("page switches poll timer to 2s", page._dsh_timer.interval() == 2000)
        checks.ok("seen_running recorded", started in page._dsh_seen_running)
        p_st = page._dsh_status_label.mapTo(page, QPoint(0, 0))
        # 状态标签显示后标题行会重新排布（count/status 左移），必须用显示后的几何。
        p_cnt_run = page._count_label.mapTo(page, QPoint(0, 0))
        checks.ok("running status fits between count and button @1440", p_st.x() >= p_cnt_run.x() + page._count_label.width() - 2
                  and p_st.x() + page._dsh_status_label.width() <= p_btn.x() + 2,
                  (p_cnt_run.x(), page._count_label.width(), p_st.x(), page._dsh_status_label.width(), p_btn.x()))
        shot(page, "artists_page_dsh_running_mock_1440.png", checks)
        api.classify_snap = running_snap(140, started=started)
        page._poll_dsh_status(); drain(shell, page); _process_events()
        checks.ok("page progress text updates on poll", page._dsh_status_label.text() == "DSH 自动分类中：已处理 140/199 · 失败 1")
        checks.eq("no completion toast while running", [t for t, _k, _m in shell.toasts if "完成" in t], [])

        # done -> page toast (dialog not open), status hidden, timer back to 5s, silent data refresh + count update.
        artists_before = len(api.of("get", "/api/artists"))
        api.classify_snap = done_snap(started=started, finished="2026-12-19T10:44:00+08:00")
        api.categories_payload.update({"unclassified": 0, "missing_subtags": 0, "classified": 462})
        since = len(shell.toasts)
        page._poll_dsh_status(); drain(shell, page); pump(shell, page, ms=20, rounds=4)
        checks.ok("page done: status hidden, timer 5s", not page._dsh_status_label.isVisible() and page._dsh_timer.interval() == 5000)
        checks.ok("page done toast once (visible, dialog closed)", any("DSH 自动分类完成：已处理 199 / 199" in t and k == "warn"
                  for t, k, _m in shell.toasts[since:]), shell.toasts[since:])
        checks.eq("page done toast count once", len([1 for t, _k, _m in shell.toasts[since:] if "DSH 自动分类完成" in t]), 1)
        checks.ok("page silently reloaded artists", len(api.of("get", "/api/artists")) > artists_before,
                  (artists_before, len(api.of("get", "/api/artists"))))
        checks.ok("page button count refreshed to 0", page._dsh_btn.text() == "DSH 自动分类（0）", page._dsh_btn.text())
        key_done = "2026-12-19T10:40:00+08:00|2026-12-19T10:44:00+08:00|done"
        checks.ok("page refresh bookkeeping", key_done in page._dsh_refreshed and key_done in page._dsh_notified)
        writers = api.of("post")
        checks.eq("page itself never POSTs run/cancel", len(writers), 0)
        shot(page, "artists_page_dsh_done_mock_1440.png", checks)

        # repeat polls of the same terminal run must not duplicate toast/refresh.
        artists_after = len(api.of("get", "/api/artists"))
        page._poll_dsh_status(); drain(shell, page); pump(shell, page, ms=10, rounds=2)
        checks.eq("duplicate terminal poll: no extra toast", len([1 for t, _k, _m in shell.toasts[since:] if "DSH 自动分类完成" in t]), 1)
        checks.eq("duplicate terminal poll: no extra artists read", len(api.of("get", "/api/artists")), artists_after)
        # 第二次连续轮询同一终态：仍不重复刷新，且不得出现 _closed/回调异常
        #（Lead/app-ui 已修 artists_page._closed；这里做页面级回归）。
        page._poll_dsh_status(); drain(shell, page); pump(shell, page, ms=10, rounds=2)
        checks.eq("second duplicate terminal poll: no extra toast",
                  len([1 for t, _k, _m in shell.toasts[since:] if "DSH 自动分类完成" in t]), 1)
        checks.eq("second duplicate terminal poll: no extra artists read", len(api.of("get", "/api/artists")), artists_after)
        checks.ok("page DSH polls: no callback errors / AttributeError", not getattr(shell, "callback_errors", []),
                  getattr(shell, "callback_errors", []))

        # hide stops timer; show restarts.
        page.hide(); _process_events()
        checks.ok("hide stops page timer", not page._dsh_timer.isActive())
        page.show(); pump(shell, page, ms=10, rounds=2)
        checks.ok("show restarts page timer", page._dsh_timer.isActive() and page._dsh_timer.interval() == 5000)

        # open dialog wiring (dialog exec patched to close immediately; no real modal).
        from qt_app.widgets.classify_dialog import ClassifyDialog
        seen = {}
        orig_exec = ClassifyDialog.exec_

        def fake_exec(self):
            seen["dlg"] = self
            self.reject()
            return 0

        ClassifyDialog.exec_ = fake_exec
        try:
            runs_before = len(api.classify_run_calls)
            page._dsh_btn.click()
            pump(shell, page, ms=10, rounds=2)
        finally:
            ClassifyDialog.exec_ = orig_exec
        checks.ok("header button opens ClassifyDialog", isinstance(seen.get("dlg"), ClassifyDialog))
        checks.ok("opened dialog closed & page ref cleared", seen.get("dlg") is not None and seen["dlg"]._closed
                  and page._dsh_dialog is None)
        checks.eq("opening dialog never runs classification", len(api.classify_run_calls), runs_before)
        checks.ok("page still healthy after dialog close", not shell.callback_errors and page._dsh_btn.isEnabled())

        # compact width 1020 with running status must remain inside the page.
        page.resize(1020, 700); pump(shell, page, ms=30, rounds=2)
        api.classify_snap = running_snap(150, started="2026-12-19T10:50:00+08:00")
        page._poll_dsh_status(); drain(shell, page); _process_events()
        p_btn2 = page._dsh_btn.mapTo(page, QPoint(0, 0))
        p_st2 = page._dsh_status_label.mapTo(page, QPoint(0, 0))
        p_cnt2 = page._count_label.mapTo(page, QPoint(0, 0))
        checks.ok("1020: button within page right edge", p_btn2.x() + page._dsh_btn.width() <= page.width() - 2,
                  (p_btn2.x(), page._dsh_btn.width(), page.width()))
        checks.ok("1020: running status label does not overlap button/count", page._dsh_status_label.isVisible()
                  and p_st2.x() >= p_cnt2.x() + page._count_label.width() - 2
                  and p_st2.x() + page._dsh_status_label.width() <= p_btn2.x() + 2,
                  (p_cnt2.x(), page._count_label.width(), p_st2.x(), page._dsh_status_label.width(), p_btn2.x()))
        shot(page, "artists_page_dsh_running_mock_1020.png", checks)
        page._dsh_timer.stop()
    finally:
        page.close(); _process_events()
    return checks.n


# ---------------------------------------------------------------------------
# 4) detail_parts URL hardening regressions (new-features-qa bug report)
# ---------------------------------------------------------------------------
def run_links(checks):
    def parse_twitter_target(raw):
        return normalize_target("twitter", raw)

    def parse_pixiv_target(raw):
        return normalize_target("pixiv", raw)

    bad_tw = [
        "https://x.com/i/user/12345",
        "x.com/i/user/12345",
        "notx.com/victim",
        "https://notx.com/victim",
        "evil.example/twitter.com/foo",
        "https://evil.example/twitter.com/foo",
        "https://twitter.com.evil.example/foo",
        "https://x.com@evil.example/foo",
        "https://evil.example/?u=https://x.com/foo",
        "javascript:alert(1)",
    ]
    for raw in bad_tw:
        checks.ok("reject hostile/invalid Twitter target %r" % raw, parse_twitter_target(raw) == "", parse_twitter_target(raw))
    good_tw = {
        "https://x.com/mock_artist_detail": "mock_artist_detail",
        "https://twitter.com/mock_artist_detail": "mock_artist_detail",
        "https://mobile.twitter.com/mock_artist_detail/": "mock_artist_detail",
        "https://www.x.com/mock_artist_detail": "mock_artist_detail",
        "https://x.com/mock_artist_detail/media": "mock_artist_detail",
        "@mock_artist_detail": "mock_artist_detail",
        "mock_artist_detail": "mock_artist_detail",
    }
    for raw, want in good_tw.items():
        checks.eq("accept valid Twitter target %r" % raw, parse_twitter_target(raw), want)
    bad_px = [
        "https://evil.example/pixiv.net/users/123",
        "evil.example/pixiv.net/users/123",
        "https://pixiv.net.evil.example/users/123",
        "https://evil.example/?next=https://pixiv.net/users/123",
        "https://notpixiv.net/users/123",
        "https://pixiv.net@evil.example/users/123",
    ]
    for raw in bad_px:
        checks.ok("reject hostile Pixiv target %r" % raw, parse_pixiv_target(raw) == "", parse_pixiv_target(raw))
    good_px = {
        "https://www.pixiv.net/users/90000001": "90000001",
        "https://pixiv.net/users/90000001/illustrations": "90000001",
        "https://www.pixiv.net/en/users/90000001": "90000001",
        "https://pixiv.net/users/90000001?tab=artworks": "90000001",
        "90000001": "90000001",
    }
    for raw, want in good_px.items():
        checks.eq("accept valid Pixiv target %r" % raw, parse_pixiv_target(raw), want)
    return checks.n


def main():
    print("repo:", ROOT)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    # use app-level stylesheet but no real ApiClient is ever created.
    try:
        from qt_app.theme import apply_app_theme
        apply_app_theme(app)
    except Exception:
        pass
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    total = 0
    try:
        c = Check(); total += run_links(c); print("links checks:", c.n)
        c = Check(); total += run_detail(c, app); print("detail checks:", c.n)
        c = Check(); total += run_classify(c, app); print("classify checks:", c.n)
        with tempfile.TemporaryDirectory(prefix="tax_page_") as tmp:
            c = Check(); total += run_page(c, app, tmp); print("page checks:", c.n)
    except AssertionError as exc:
        print("\nTEST FAILURE:", exc)
        traceback.print_exc()
        print("FAILED after %d passing checks" % total)
        return 1
    except BaseException:
        traceback.print_exc()
        print("FAILED after %d passing checks" % total)
        return 2
    print("\nALL QT TAXONOMY / DSH CHECKS PASSED: %d" % total)
    print("screenshots:", SHOT_DIR)
    return 0


if __name__ == "__main__":
    sys.exit(main())
