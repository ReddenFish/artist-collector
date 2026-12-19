# -*- coding: utf-8 -*-
"""task-58：设置页「Chrome 登录态采集」卡片 UI 自动化测试。

覆盖：
  * 辅助函数（本地时间 / 平台中文名 / 错误文案）
  * 未连接 → 已连接 → 队列与最近心跳渲染
  * 失败保留上次状态 + 错误提示；空 dict / None / {ok:false} / 404 / 无 API
  * 2 秒轮询（测试用 80ms）：显示启动、隐藏停止、重新显示恢复、重复 start 幂等
  * 卡片「立即检查」/ 复制 chrome://extensions
  * SettingsPage 集成：卡片顺序、on_show 启动轮询、顶部刷新按钮同时刷新桥
  * 1440 / 2560 / 1020 无横向溢出、卡片完整可见、关键子控件不重叠
  * 截图落盘 app/screenshots/qt/round32-chrome/

运行：
  QT_QPA_PLATFORM=offscreen QT_QPA_FONTDIR=C:/Windows/Fonts python -X utf8 tools/test_qt_chrome_bridge_ui.py
"""
from __future__ import annotations

import copy
import os
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for _p in (ROOT, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import QEventLoop, QPoint, QRect, QTimer, Qt  # noqa: E402
from PyQt5.QtWidgets import QApplication, QFrame  # noqa: E402

from test_qt_artist_dialog import Check  # noqa: E402
from test_qt_folder_tree_new_round import _make_app  # noqa: E402

from qt_app.pages.settings_page import SettingsPage  # noqa: E402
from qt_app.widgets.chrome_bridge_card import (  # noqa: E402
    BRIDGE_STATUS_PATH,
    ChromeBridgeCard,
    bridge_error_text,
    fmt_local_clock,
    fmt_relative_time,
    site_labels,
)

SCREEN_DIR = os.path.join(ROOT, "app", "screenshots", "qt", "round32-chrome")
SW, SH = 1440, 900


def pump(ms: int = 20) -> None:
    """在 offscreen 下等待定时器/布局事件。"""
    loop = QEventLoop()
    QTimer.singleShot(max(0, int(ms)), loop.quit)
    loop.exec_()
    for _ in range(3):
        QApplication.processEvents()


def make_status(connected: bool, **overrides) -> dict:
    """后端 GET /api/chrome-bridge/status 的扁平返回示例。"""
    payload = {
        "ok": True,
        "connected": bool(connected),
        "last_seen": "",
        "worker_id": "",
        "version": "",
        "pending": 0,
        "inflight": None,
        "cookie_platforms": [],
        "cookie_sync_at": "",
    }
    payload.update(overrides)
    return payload


CONNECTED_PAYLOAD = make_status(
    True,
    last_seen="2026-12-19T12:34:56+08:00",
    worker_id="worker-test-001",
    version="1.2.3",
    pending=2,
    inflight="job-abc",
    cookie_platforms=[
        "pixiv", "twitter", "bilibili", "weibo",
        "xiaohongshu", "artstation", "mihuashi", "gelbooru",
    ],
    cookie_sync_at="2026-12-19T12:30:01+08:00",
)

# 让心跳 tooltip 的相对时间稳定在约 42 秒前；同步时间保持在 5 分钟前。
_IMPORT_NOW = datetime.now().astimezone()
CONNECTED_PAYLOAD["last_seen"] = (_IMPORT_NOW - timedelta(seconds=42)).isoformat(timespec="seconds")
CONNECTED_PAYLOAD["cookie_sync_at"] = (_IMPORT_NOW - timedelta(minutes=5)).isoformat(timespec="seconds")

SETTINGS_PAYLOAD = {
    "ok": True,
    "enabled": True,
    "interval_hours": 12,
    "interval_options": [1, 6, 12, 24, 72],
    "sources": ["pixiv", "twitter"],
    "sources_available": [
        {"key": "pixiv", "label": "Pixiv"},
        {"key": "twitter", "label": "Twitter/X"},
    ],
    "sync_eagle": False,
    "safe_mode": False,
    "last_run": "2026-12-19 12:00:00",
    "next_run": "",
    "scheduler": {"alive": True},
}

AUTH_PAYLOAD = {
    "ok": True,
    "platforms": {
        "pixiv": {"configured": True, "updated_at": "2026-12-19 12:00:00"},
        "twitter": {"configured": False, "updated_at": ""},
        "weibo": {"configured": False, "updated_at": ""},
    },
}

HEALTH_PAYLOAD = {
    "ok": True,
    "version": "test",
    "service": "画师收集器",
    "scheduler": {"alive": True},
    "data": {"artists": 227, "works": 1234, "generated_at": "2026-12-19 12:00:00"},
}

CRAWLER_PAYLOAD = {
    "ok": True,
    "running": False,
    "counts": {"artists": 3, "works": 40},
}


class _StatusError(Exception):
    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = status


class BridgeAPI:
    """Fake ApiClient：/api/chrome-bridge/status + SettingsPage 概览接口。"""

    def __init__(self):
        self.base_url = "http://127.0.0.1:8801"
        self.bridge = make_status(False)
        self.bridge_error: Exception | None = None
        self.bridge_calls = 0
        self.bridge_paths: list[str] = []
        self.setting_calls = 0

    def get(self, path, **_kwargs):
        if path != BRIDGE_STATUS_PATH:
            raise RuntimeError("unexpected bridge GET %r" % (path,))
        self.bridge_calls += 1
        self.bridge_paths.append(path)
        if self.bridge_error is not None:
            raise self.bridge_error
        return copy.deepcopy(self.bridge)

    # ---- SettingsPage.refresh() 依赖 ----
    def settings(self):
        self.setting_calls += 1
        return copy.deepcopy(SETTINGS_PAYLOAD)

    def crawler_auth(self):
        return copy.deepcopy(AUTH_PAYLOAD)

    def health(self):
        return copy.deepcopy(HEALTH_PAYLOAD)

    def crawler(self):
        return copy.deepcopy(CRAWLER_PAYLOAD)


class FakeShell:
    """同步执行 run_async 的轻量 shell（与真实 Shell 同签名）。"""

    def __init__(self, api: BridgeAPI):
        self.api = api
        self.toasts: list[tuple[str, str]] = []
        self.gotos: list[str] = []
        self.run_calls = 0

    def run_async(self, fn, on_ok=None, on_err=None, owner=None):
        self.run_calls += 1
        try:
            result = fn()
        except Exception as exc:  # noqa: BLE001 - 与真实 shell 一致回调
            if callable(on_err):
                on_err(exc)
            return
        if callable(on_ok):
            on_ok(result)

    def toast(self, text: str, kind: str = "info") -> None:
        self.toasts.append((str(text), str(kind)))

    def goto(self, key: str, **_kwargs) -> None:
        self.gotos.append(key)


def _rel_rect(widget, ancestor) -> QRect:
    """widget 的几何矩形（以 ancestor 为坐标原点）。"""
    pos = widget.mapTo(ancestor, QPoint(0, 0))
    return QRect(pos, widget.size())


def _expect_fits(card: ChromeBridgeCard, label: str, card_check: Check) -> None:
    """关键子控件横向不越界、不相互重叠（布局退化保护）。"""
    cw = card.width()
    widgets = [
        ("title", card.title_label),
        ("badge", card.badge),
        ("refresh_btn", card.refresh_btn),
        ("last_seen", card.last_seen_value),
        ("cookie_sync", card.cookie_sync_value),
        ("sites", card.sites_label),
    ]
    if card.meta_label.isVisible():
        widgets.append(("meta", card.meta_label))
    if card.connected_hint.isVisible():
        widgets.append(("connected_hint", card.connected_hint))
    if card.error_label.isVisible():
        widgets.append(("error", card.error_label))
    if card.guide_panel.isVisible():
        widgets.append(("guide", card.guide_panel))
    for name, w in widgets:
        r = _rel_rect(w, card)
        card_check.ok(
            "%s: %s 在卡片内 (x=%d w=%d cardw=%d)" % (label, name, r.x(), r.width(), cw),
            r.x() >= -1 and r.x() + r.width() <= cw + 1,
        )
    # 头部右侧两个控件不重叠，且都在卡片内
    br = _rel_rect(card.refresh_btn, card)
    bd = _rel_rect(card.badge, card)
    card_check.ok(
        "%s: badge 与立即检查按钮不重叠" % label,
        not br.intersects(bd),
        "badge=%r btn=%r" % (bd, br),
    )


def _check_page_geometry(page: SettingsPage, label: str, ck: Check) -> None:
    page.scroll.ensureWidgetVisible(page.bridge_card, 0, 24)
    pump(40)
    viewport = page.scroll.viewport()
    card = page.bridge_card
    pos = card.mapTo(viewport, QPoint(0, 0))
    ck.ok(
        "%s: 卡片横向完整在视口内 (x=%d w=%d vw=%d)"
        % (label, pos.x(), card.width(), viewport.width()),
        pos.x() >= -1 and pos.x() + card.width() <= viewport.width() + 1,
    )
    ck.ok(
        "%s: 卡片纵向完整在视口内 (y=%d h=%d vh=%d)"
        % (label, pos.y(), card.height(), viewport.height()),
        pos.y() >= -1 and pos.y() + card.height() <= viewport.height() + 1,
    )
    ck.eq("%s: 无横向滚动条" % label, page.scroll.horizontalScrollBar().maximum(), 0)
    content = page.scroll.widget()
    ck.ok(
        "%s: 内容宽度未超出视口 (content=%d vw=%d)"
        % (label, content.width(), viewport.width()),
        content.width() <= viewport.width() + 1,
    )
    ck.ok(
        "%s: 页面尺寸保持请求值 (page=%d×%d)" % (label, page.width(), page.height()),
        page.width() in (1020, 1440, 2560) and page.height() in (760, 900, 1440),
    )
    # 卡片内关键控件
    _expect_fits(card, label, ck)
    # 描述/说明长文本需换行而不是横向撑破
    for name, lab in (
        ("desc", card.desc_label),
        ("guide_text", card.guide_text),
        ("explain", card.explain_label),
        ("note", card.note_label),
    ):
        if not lab.isVisible():
            continue
        ck.ok(
            "%s: %s 已换行 (h=%d w=%d)" % (label, name, lab.height(), lab.width()),
            # 小号字体单行高度约 12px；关键在 wordWrap 已启用且未被压成 0
            lab.height() >= 10 and lab.wordWrap(),
        )
        ck.ok(
            "%s: %s 未横向溢出 (x=%d w=%d parentw=%d)"
            % (label, name, lab.x(), lab.width(), lab.parentWidget().width()),
            lab.x() + lab.width() <= lab.parentWidget().width() + 2,
        )
    # tooltip 中不允许出现 cookie 原文（只含 worker/任务摘要）
    ck.ok("%s: tooltip 不含 cookie" % label, "PHPSESSID" not in card.meta_label.toolTip())


def _save_shot(widget, name: str) -> tuple[str, int, int]:
    os.makedirs(SCREEN_DIR, exist_ok=True)
    path = os.path.join(SCREEN_DIR, name)
    pm = widget.grab()
    ok = pm.save(path, "PNG")
    if not ok:
        raise RuntimeError("截图保存失败：" + path)
    return path, pm.width(), pm.height()


def section_helpers(ck: Check) -> None:
    print("\n[1] helpers")
    raw = "2026-12-19T12:34:56+08:00"
    expected = datetime.fromisoformat(raw).astimezone().strftime("%H:%M:%S")
    ck.eq("ISO 带时区 → 本地 HH:MM:SS", fmt_local_clock(raw), expected)
    ck.eq("空值 → 破折号", fmt_local_clock(""), "—")
    ck.eq("非法输入 → 破折号", fmt_local_clock("not-a-time"), "—")
    ck.eq("None → 破折号", fmt_local_clock(None), "—")
    ck.eq("HH:MM:SS 直通", fmt_local_clock("08:09:10"), "08:09:10")
    epoch = 1766118896
    exp_epoch = datetime.fromtimestamp(epoch).strftime("%H:%M:%S")
    ck.eq("epoch 秒", fmt_local_clock(epoch), exp_epoch)
    ck.eq("epoch 毫秒", fmt_local_clock(epoch * 1000), exp_epoch)
    z_raw = "2026-12-19T04:34:56Z"
    exp_z = datetime.fromisoformat(z_raw.replace("Z", "+00:00")).astimezone().strftime("%H:%M:%S")
    ck.eq("UTC Z 后缀 → 本地 HH:MM:SS", fmt_local_clock(z_raw), exp_z)

    # 相对时间（最近心跳）
    ref = datetime(2026, 12, 19, 12, 40, 0, tzinfo=timezone(timedelta(hours=8)))
    ck.eq("相对：5 秒前 → 刚刚", fmt_relative_time((ref - timedelta(seconds=5)).isoformat(), ref), "刚刚")
    ck.eq("相对：42 秒前", fmt_relative_time((ref - timedelta(seconds=42)).isoformat(), ref), "42 秒前")
    ck.eq("相对：7 分钟前", fmt_relative_time((ref - timedelta(minutes=7)).isoformat(), ref), "7 分钟前")
    ck.eq("相对：3 小时前", fmt_relative_time((ref - timedelta(hours=3)).isoformat(), ref), "3 小时前")
    ck.eq("相对：2 天前", fmt_relative_time((ref - timedelta(days=2)).isoformat(), ref), "2 天前")
    ck.eq("相对：未来时间按刚刚", fmt_relative_time((ref + timedelta(seconds=30)).isoformat(), ref), "刚刚")
    ck.eq("相对：epoch 秒", fmt_relative_time(int((ref - timedelta(seconds=30)).timestamp()), ref), "30 秒前")
    ck.eq("相对：空值 → 破折号", fmt_relative_time("", ref), "—")
    ck.eq("相对：仅 HH:MM:SS 无日期 → 破折号", fmt_relative_time("12:34:56", ref), "—")

    labels = site_labels([
        "pixiv", "twitter", "bilibili", "weibo", "xiaohongshu",
        "artstation", "mihuashi", "gelbooru",
    ])
    ck.eq(
        "8 个站点键 → 中文显示名",
        labels,
        ["Pixiv", "X/Twitter", "B站", "微博", "小红书", "ArtStation", "米画师", "Gelbooru"],
    )
    ck.eq("site_labels 去重保序", site_labels(["pixiv", "pixiv", "twitter"]), ["Pixiv", "X/Twitter"])
    ck.eq("site_labels 未知键大写保留", site_labels(["threads"]), ["THREADS"])
    ck.eq("site_labels 容错", site_labels(None), [])
    ck.eq("site_labels 跳过空值", site_labels(["", None, "pixiv"]), ["Pixiv"])

    err404 = bridge_error_text(_StatusError("HTTP 404", 404))
    ck.contains("404 提示重启软件后可用", err404, "重启软件后可用")
    ck.contains("404 说明接口缺失", err404, "暂未提供该接口")
    msg = "无法连接本机服务：Connection refused"
    ck.eq("已有前缀不重复拼接", bridge_error_text(RuntimeError(msg)), msg)
    err_plain = bridge_error_text(RuntimeError("timed out"))
    ck.contains("普通异常加无法连接前缀", err_plain, "无法连接本机服务")
    ck.contains("普通异常保留原因", err_plain, "timed out")


def section_card_states(ck: Check) -> None:
    print("\n[2] card states: disconnected → connected → failure retain → recovery")
    api = BridgeAPI()
    toasts: list[tuple[str, str]] = []
    card = ChromeBridgeCard(
        api=api, toast=lambda text, kind="info": toasts.append((str(text), str(kind))),
        interval_ms=60000,
    )
    card.refresh()
    pump(10)

    ck.ok("未连接：已得到状态副本", isinstance(card.status_payload(), dict))
    ck.eq("未连接：badge 文案", card.badge.text(), "● 未连接")
    ck.eq("未连接：badge 动态属性", card.badge.property("bridgeState"), "disconnected")
    ck.eq("未连接：最近心跳占位", card.last_seen_value.text(), "—")
    ck.eq("未连接：登录态同步占位", card.cookie_sync_value.text(), "—")
    ck.eq("未连接：站点尚未同步", card.sites_label.text(), "尚未同步")
    ck.ok("未连接：显示重连指引", not card.guide_panel.isHidden())
    ck.ok("未连接：不显示已连接提示", card.connected_hint.isHidden())
    ck.ok("未连接：错误提示隐藏", card.error_label.isHidden())
    ck.eq("未连接：meta 显示待处理 0（后端短响应含 pending=0）", card.meta_label.text(), "待处理 0")
    ck.eq("未连接：按钮文案", card.refresh_btn.text(), "立即检查")
    ck.ok("未连接：按钮可用", card.refresh_btn.isEnabled())
    ck.ok("未连接：未启动轮询定时器", not card.is_polling())
    ck.contains("指引包含 chrome://extensions", card.guide_text.text(), "chrome://extensions")
    ck.contains("说明介绍登录态采集", card.explain_label.text(), "登录态")
    ck.contains("说明提示不要填写账号密码", card.note_label.text(), "不要填写账号密码")

    # ---- 已连接（完整 8 平台 + 版本 + 队列） ----
    api.bridge = copy.deepcopy(CONNECTED_PAYLOAD)
    before = api.bridge_calls
    card.refresh()
    pump(10)
    ck.eq("已连接：刷新请求一次", api.bridge_calls, before + 1)
    ck.eq("已连接：badge 文案", card.badge.text(), "● 已连接")
    ck.eq("已连接：badge 动态属性", card.badge.property("bridgeState"), "connected")
    exp_seen = datetime.fromisoformat(CONNECTED_PAYLOAD["last_seen"]).astimezone().strftime("%H:%M:%S")
    exp_sync = datetime.fromisoformat(CONNECTED_PAYLOAD["cookie_sync_at"]).astimezone().strftime("%H:%M:%S")
    seen_text = card.last_seen_value.text()
    ck.eq("已连接：最近心跳为本地 HH:MM:SS", seen_text, exp_seen)
    ck.contains("已连接：心跳 tooltip 含本地时钟", card.last_seen_value.toolTip(), exp_seen)
    ck.contains("已连接：心跳 tooltip 附相对时间", card.last_seen_value.toolTip(), "秒前）")
    ck.eq("已连接：同步时间为本地时间", card.cookie_sync_value.text(), exp_sync)
    ck.eq(
        "已连接：8 个站点中文名用 · 拼接",
        card.sites_label.text(),
        "Pixiv · X/Twitter · B站 · 微博 · 小红书 · ArtStation · 米画师 · Gelbooru",
    )
    ck.eq("已连接：队列/版本摘要", card.meta_label.text(), "扩展 v1.2.3 · 待处理 2 · 进行中 1")
    ck.ok("已连接：meta 显示", not card.meta_label.isHidden())
    ck.contains("已连接：meta tooltip 含 worker", card.meta_label.toolTip(), "worker-test-001")
    ck.contains("已连接：meta tooltip 含任务", card.meta_label.toolTip(), "job-abc")
    ck.ok("已连接：隐藏重连指引", card.guide_panel.isHidden())
    ck.ok("已连接：显示在线提示", not card.connected_hint.isHidden())
    ck.ok("已连接：无错误提示", card.error_label.isHidden())
    ck.ok("已连接：站点文本可选择", bool(card.sites_label.textInteractionFlags() & Qt.TextSelectableByMouse))

    # ---- {ok:true,data:{...}} 包裹也兼容 ----
    api.bridge = {"ok": True, "data": copy.deepcopy(CONNECTED_PAYLOAD)}
    card.refresh()
    pump(10)
    ck.eq("data 包裹：仍识别为已连接", card.badge.property("bridgeState"), "connected")
    ck.eq("data 包裹：站点仍渲染", card.sites_label.text(), "Pixiv · X/Twitter · B站 · 微博 · 小红书 · ArtStation · 米画师 · Gelbooru")

    # ---- 失败保留上次状态 ----
    old = card.status_payload()
    old_seen_text = card.last_seen_value.text()
    api.bridge_error = RuntimeError("Connection refused")
    card.refresh()
    pump(10)
    ck.ok("失败：保留上次成功状态副本", card.status_payload() == old)
    ck.ok("失败：显示错误文案", not card.error_label.isHidden())
    ck.contains("失败：错误带无法连接本机服务", card.error_label.text(), "无法连接本机服务")
    ck.contains("失败：错误说明显示上次状态并重试", card.error_label.text(), "当前显示上次状态，稍后会自动重试")
    ck.eq("失败：badge 保留已连接", card.badge.text(), "● 已连接")
    ck.eq("失败：心跳保留旧相对值", card.last_seen_value.text(), old_seen_text)
    ck.ok("失败：有错误时隐藏在线提示", card.connected_hint.isHidden())
    ck.ok("失败：不显示重连指引（仍有旧状态）", card.guide_panel.isHidden())

    # ---- 恢复为未连接短响应（后端未启用时返回短 dict） ----
    api.bridge_error = None
    api.bridge = make_status(False)
    card.refresh()
    pump(10)
    ck.eq("恢复：状态替换为未连接", card.status_payload(), make_status(False))
    ck.eq("恢复：badge 未连接", card.badge.text(), "● 未连接")
    ck.eq("恢复：badge 属性未连接", card.badge.property("bridgeState"), "disconnected")
    ck.ok("恢复：清除错误提示", card.error_label.isHidden())
    ck.ok("恢复：重新显示指引", not card.guide_panel.isHidden())
    ck.ok("恢复：隐藏在线提示", card.connected_hint.isHidden())
    ck.eq("恢复：心跳占位", card.last_seen_value.text(), "—")
    ck.eq("恢复：站点占位", card.sites_label.text(), "尚未同步")

    # ---- 空 dict 仍视为合法未连接短响应 ----
    api.bridge = {}
    card.refresh()
    pump(10)
    ck.eq("空 dict：接受为未连接状态", card.status_payload(), {})
    ck.eq("空 dict：badge 未连接", card.badge.property("bridgeState"), "disconnected")
    ck.ok("空 dict：meta 隐藏", card.meta_label.isHidden())
    ck.ok("空 dict：显示重连指引", not card.guide_panel.isHidden())

    # ---- None / 非 dict 保留上次状态并提示格式异常 ----
    api.bridge = None
    card.refresh()
    pump(10)
    ck.ok("None 响应：保留上次状态", card.status_payload() == {})
    ck.contains("None 响应：格式异常提示", card.error_label.text(), "数据格式异常")
    ck.contains("None 响应：同时说明显示上次状态", card.error_label.text(), "当前显示上次状态")
    ck.eq("None 响应：badge 仍未连接", card.badge.property("bridgeState"), "disconnected")

    # ---- {ok:false} → 错误且不写状态 ----
    api.bridge = {"ok": False, "message": "bridge worker unavailable"}
    card.refresh()
    pump(10)
    ck.contains("{ok:false}：错误显示 message", card.error_label.text(), "bridge worker unavailable")
    ck.ok("{ok:false}：仍保留上次状态", card.status_payload() == {})
    ck.ok("无 toast 噪音", not toasts)
    card.deleteLater()
    pump(10)


def section_card_errors(ck: Check) -> None:
    print("\n[3] card errors: 404 / no API / ok:false fresh")
    api = BridgeAPI()
    api.bridge_error = _StatusError("HTTP 404: Not Found", 404)
    card = ChromeBridgeCard(api=api, interval_ms=60000)
    card.refresh()
    pump(10)
    ck.ok("404：没有状态副本", card.status_payload() is None)
    ck.ok("404：显示错误", not card.error_label.isHidden())
    ck.contains("404：提示重启软件后可用", card.error_label.text(), "重启软件后可用")
    ck.contains("404：提示暂未提供接口", card.error_label.text(), "暂未提供该接口")
    ck.eq("404：badge 未连接", card.badge.property("bridgeState"), "disconnected")
    ck.ok("404：保留重连指引", not card.guide_panel.isHidden())
    ck.eq("404：按钮恢复可用", card.refresh_btn.isEnabled(), True)
    ck.eq("404：按钮恢复文案", card.refresh_btn.text(), "立即检查")
    card.deleteLater()

    api2 = BridgeAPI()
    api2.bridge = {"ok": False, "message": "bridge unavailable"}
    card2 = ChromeBridgeCard(api=api2, interval_ms=60000)
    card2.refresh()
    pump(10)
    ck.ok("ok:false 初次：没有状态副本", card2.status_payload() is None)
    ck.contains("ok:false 初次：显示服务返回原因", card2.error_label.text(), "bridge unavailable")
    ck.contains("ok:false 初次：带无法连接前缀", card2.error_label.text(), "无法连接本机服务")
    ck.eq("ok:false 初次：badge 未连接", card2.badge.property("bridgeState"), "disconnected")
    card2.deleteLater()

    card3 = ChromeBridgeCard(api=None, interval_ms=60000)
    card3.refresh()
    pump(10)
    ck.ok("无 API：不崩溃且显示错误", not card3.error_label.isHidden())
    ck.contains("无 API：错误说明连接失败", card3.error_label.text(), "无法连接本机服务")
    card3.start_polling()
    ck.ok("无 API：不启动轮询", not card3.is_polling())
    card3.deleteLater()
    pump(10)


def section_polling_and_actions(ck: Check) -> None:
    print("\n[4] polling / immediate check / copy extensions")
    api = BridgeAPI()
    card = ChromeBridgeCard(api=api, interval_ms=80)
    card.resize(960, 420)
    card.show()
    pump(30)
    ck.ok("显示后轮询启动", card.is_polling())
    ck.ok("显示后立即请求一次", api.bridge_calls >= 1)
    first = api.bridge_calls
    pump(280)
    ck.ok("80ms 轮询持续请求（%d → %d）" % (first, api.bridge_calls), api.bridge_calls >= first + 2)

    before_dup = api.bridge_calls
    card.start_polling()
    card.start_polling()
    pump(15)
    ck.eq("重复 start_polling 不叠加立即请求", api.bridge_calls, before_dup)

    card.hide()
    pump(30)
    ck.ok("隐藏后停止轮询", not card.is_polling())
    hidden_calls = api.bridge_calls
    pump(240)
    ck.eq("隐藏期间不再请求", api.bridge_calls, hidden_calls)

    card.show()
    pump(240)
    ck.ok("重新显示恢复轮询", card.is_polling())
    ck.ok("重新显示后请求增加（%d → %d）" % (hidden_calls, api.bridge_calls), api.bridge_calls > hidden_calls)
    card.stop_polling()
    ck.ok("stop_polling 停表", not card.is_polling())
    stopped = api.bridge_calls
    pump(200)
    ck.eq("手动 stop 后不再请求", api.bridge_calls, stopped)
    card.close()
    card.deleteLater()
    pump(10)

    # 立即检查 + 复制扩展地址（60 秒轮询避免干扰）
    print("  -- immediate check / copy")
    api2 = BridgeAPI()
    toasts: list[tuple[str, str]] = []
    card2 = ChromeBridgeCard(
        api=api2, interval_ms=60000,
        toast=lambda text, kind="info": toasts.append((str(text), str(kind))),
    )
    card2.resize(960, 420)
    card2.show()
    pump(30)
    ck.eq("显示时请求一次", api2.bridge_calls, 1)
    api2.bridge = copy.deepcopy(CONNECTED_PAYLOAD)
    card2.refresh_btn.click()
    pump(30)
    ck.eq("点击「立即检查」刷新一次", api2.bridge_calls, 2)
    ck.eq("点击后状态已连接", card2.badge.property("bridgeState"), "connected")
    ck.eq("点击后按钮恢复文案", card2.refresh_btn.text(), "立即检查")
    ck.ok("点击后按钮可用", card2.refresh_btn.isEnabled())

    old_clip = ""
    try:
        old_clip = QApplication.clipboard().text()
    except Exception:
        pass
    card2.copy_ext_btn.click()
    pump(20)
    try:
        clip = QApplication.clipboard().text()
        ck.eq("复制 chrome://extensions 到剪贴板", clip, "chrome://extensions")
        ok_toast = any("已复制 chrome://extensions" in t for t, _ in toasts)
        ck.ok("复制成功的 toast", ok_toast, repr(toasts))
    except Exception as exc:  # noqa: BLE001 - offscreen 无剪贴板时不误报核心
        ck.ok("剪贴板不可用环境不崩溃", False, repr(exc))
    try:
        if old_clip:
            QApplication.clipboard().setText(old_clip)
    except Exception:
        pass
    card2.close()
    card2.deleteLater()
    pump(10)


def section_settings_page(ck: Check) -> None:
    print("\n[5] SettingsPage integration + screenshots 1440 / 2560 / 1020")
    api = BridgeAPI()
    shell = FakeShell(api)
    page = SettingsPage(shell)
    page.resize(SW, SH)
    page.show()
    pump(30)
    page.on_show()
    pump(110)

    card = page.bridge_card
    ck.ok("设置页持有 ChromeBridgeCard", isinstance(card, ChromeBridgeCard))
    layout = page.content_layout
    i_auth = layout.indexOf(page.auth_card)
    i_bridge = layout.indexOf(card)
    i_plugin = layout.indexOf(page.plugin_card)
    ck.ok("卡片位于登录 Cookie 之后", i_auth >= 0 and i_bridge > i_auth, (i_auth, i_bridge))
    ck.ok("卡片位于 Chrome 关注插件之前", i_plugin > i_bridge, (i_bridge, i_plugin))
    ck.ok("页面加载完成", page._loaded)
    ck.eq("on_show 后桥轮询启动", card.is_polling(), True)
    ck.ok("卡片挂载于设置内容区", card.parent() is page.content)
    ck.ok("页面读取过桥状态", api.bridge_calls >= 1, api.bridge_calls)
    ck.ok("卡片收到未连接状态", isinstance(card.status_payload(), dict))
    ck.eq("初始截图状态未连接", card.badge.property("bridgeState"), "disconnected")
    ck.ok("on_show 不触发重复立即请求", api.bridge_calls == 1, api.bridge_calls)
    ck.ok("初始刷新已加载设置数据", api.setting_calls >= 1)
    ck.ok("同步卡片等原有内容仍在", page.enabled_cb is not None and page.auth_card is not None)

    _check_page_geometry(page, "1440 未连接", ck)
    path, w, h = _save_shot(page, "chrome_bridge_disconnected_1440.png")
    ck.ok("未连接截图生成 1440×900", os.path.isfile(path) and (w, h) == (SW, SH), (w, h))

    # 顶部「刷新状态」：同时刷新设置页和采集桥（+1 次桥请求）
    api.bridge = copy.deepcopy(CONNECTED_PAYLOAD)
    before = api.bridge_calls
    page.reload_btn.click()
    pump(100)
    ck.eq("顶部刷新按钮同时检查采集桥一次", api.bridge_calls, before + 1)
    ck.eq("刷新后卡片为已连接", card.badge.property("bridgeState"), "connected")
    ck.eq("已连接截图前站点渲染", card.sites_label.text(),
          "Pixiv · X/Twitter · B站 · 微博 · 小红书 · ArtStation · 米画师 · Gelbooru")
    ck.ok("顶部刷新后页面仍正常", page._loaded and page.reload_btn.isEnabled())
    _check_page_geometry(page, "1440 已连接", ck)
    path, w, h = _save_shot(page, "chrome_bridge_connected_1440.png")
    ck.ok("已连接截图生成 1440×900", os.path.isfile(path) and (w, h) == (SW, SH), (w, h))

    # 2560
    page.resize(2560, 1440)
    pump(120)
    _check_page_geometry(page, "2560 已连接", ck)
    path, w, h = _save_shot(page, "chrome_bridge_connected_2560.png")
    ck.ok("2560 截图生成 2560×1440", os.path.isfile(path) and (w, h) == (2560, 1440), (w, h))

    # 1020（窄桌面）
    page.resize(1020, 760)
    pump(120)
    _check_page_geometry(page, "1020 已连接", ck)
    path, w, h = _save_shot(page, "chrome_bridge_connected_1020.png")
    ck.ok("1020 截图生成 1020×760", os.path.isfile(path) and (w, h) == (1020, 760), (w, h))

    # 错误态也做一次 1440 截图（可目检错误提示/在线提示隐藏/旧状态保留）
    page.resize(SW, SH)
    pump(100)
    api.bridge_error = RuntimeError("Connection refused")
    card.refresh()
    pump(60)
    ck.ok("页面错误态：显示错误提示", not card.error_label.isHidden())
    ck.ok("页面错误态：保留已连接旧状态", card.badge.property("bridgeState") == "connected")
    _check_page_geometry(page, "1440 错误态", ck)
    path, w, h = _save_shot(page, "chrome_bridge_error_retained_1440.png")
    ck.ok("错误保留态截图生成", os.path.isfile(path))
    api.bridge_error = None

    # 隐藏/再次显示：轮询随页面启停
    page.hide()
    pump(50)
    ck.ok("页面隐藏后轮询停止", not card.is_polling())
    hidden_calls = api.bridge_calls
    pump(180)
    ck.eq("页面隐藏期间桥请求不再增加", api.bridge_calls, hidden_calls)
    page.show()
    page.on_show()
    pump(2250)  # 2 秒轮询周期；重新显示距上次请求不足 0.75s 时由下一次定时触发
    ck.ok("页面再次显示后轮询恢复", card.is_polling())
    ck.ok("页面再次显示后桥请求恢复增加", api.bridge_calls > hidden_calls)

    page.close()
    pump(20)
    page.deleteLater()
    pump(30)


def main() -> int:
    app = _make_app()
    os.makedirs(SCREEN_DIR, exist_ok=True)
    ck = Check()
    try:
        section_helpers(ck)
        section_card_states(ck)
        section_card_errors(ck)
        section_polling_and_actions(ck)
        section_settings_page(ck)
    except AssertionError as exc:
        print("FAIL: %s" % exc)
        return 1
    print("\nRESULT: PASS %d checks" % ck.n)
    print("SCREENSHOTS: %s" % SCREEN_DIR)
    return 0


if __name__ == "__main__":
    sys.exit(main())
