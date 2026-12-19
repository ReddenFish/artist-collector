"""Chrome 登录态采集桥状态卡（设置页独立区块）。

数据来自 ``GET /api/chrome-bridge/status``（本机服务通过扩展心跳维护状态）：
- 只展示在线状态、心跳/登录态同步时间和已同步站点，绝不请求或展示 Cookie 明文；
- 页面可见时每 2 秒轮询一次（QTimer 随 show/hide 启停，不额外起线程）；
- 失败时保留上次状态并显示错误，不阻塞 UI；后端 404 / 未启动也能给出可读提示；
- 依赖可注入（api / runner / toast），方便 offscreen 测试，不直接耦合 MainWindow。
"""
from __future__ import annotations

import time
from datetime import datetime
from typing import Any, Callable

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget,
)

from ..theme import C
from .common import make_button

BRIDGE_STATUS_PATH = "/api/chrome-bridge/status"
BRIDGE_POLL_INTERVAL_MS = 2000
EXTENSIONS_URL = "chrome://extensions"

SITE_LABELS = {
    "pixiv": "Pixiv",
    "twitter": "X/Twitter",
    "bilibili": "B站",
    "weibo": "微博",
    "xiaohongshu": "小红书",
    "artstation": "ArtStation",
    "mihuashi": "米画师",
    "gelbooru": "Gelbooru",
}

EXPLAIN_TEXT = (
    "X/Pixiv 的关注预览、重抓与完整爬虫会优先在 Chrome 里用你的登录态打开页面采集（低频限速）；"
    "其他站点复用 Chrome 同步的登录态。"
)
NOTE_TEXT = "Chrome 需保持打开且已登录对应网站；不要填写账号密码。"
GUIDE_TEXT = (
    "请在 Chrome 打开扩展「画师收集器 · 关注采集」；若刚更新，请到 chrome://extensions "
    "点本扩展的刷新按钮，然后保持 Chrome 打开。连接后本页约 2 秒内自动更新。"
)

BRIDGE_QSS = f"""
QFrame#settingsChromeBridgeCard {{
    background: {C['card']}; border: 1px solid {C['border_soft']}; border-radius: 12px;
}}
QLabel#settingsChromeBridgeTitle {{ color: {C['text']}; font-size: 15px; font-weight: 700; }}
QLabel#settingsChromeBridgeDesc {{ color: {C['muted']}; font-size: 12px; }}
QLabel#settingsChromeBridgeBadge {{
    font-size: 11px; font-weight: 600; border-radius: 7px; padding: 2px 9px;
}}
QLabel#settingsChromeBridgeBadge[bridgeState="connected"] {{
    color: #8fe0bb; background: {C['green_soft']}; border: 1px solid #2b5442;
}}
QLabel#settingsChromeBridgeBadge[bridgeState="disconnected"] {{
    color: #f0c48a; background: #33291c; border: 1px solid #5a4528;
}}
QPushButton#settingsChromeBridgeRefresh {{
    background: {C['surface']}; border: 1px solid {C['border']}; border-radius: 8px;
    color: {C['text2']}; padding: 5px 12px; font-size: 12px; font-weight: 500;
}}
QPushButton#settingsChromeBridgeRefresh:hover {{
    background: {C['card_hover']}; border-color: #3a404a; color: {C['text']};
}}
QPushButton#settingsChromeBridgeRefresh:disabled {{ color: {C['dim']}; background: {C['bg_soft']}; }}
QFrame#settingsChromeBridgeStatusBar {{
    background: {C['bg_soft']}; border: 1px solid {C['border_soft']}; border-radius: 8px;
}}
QLabel#settingsChromeBridgeStatLabel {{ color: {C['muted']}; font-size: 11px; }}
QLabel#settingsChromeBridgeLastSeen, QLabel#settingsChromeBridgeCookieSync {{
    color: {C['text']}; font-size: 12px; font-weight: 600;
}}
QLabel#settingsChromeBridgeMeta {{ color: {C['dim']}; font-size: 11px; }}
QLabel#settingsChromeBridgeSitesLabel {{ color: {C['muted']}; font-size: 12px; }}
QLabel#settingsChromeBridgeSites {{ color: {C['text2']}; font-size: 12px; }}
QFrame#settingsChromeBridgeExplain {{
    background: {C['surface']}; border: 1px solid {C['border_soft']}; border-radius: 8px;
}}
QLabel#settingsChromeBridgeExplainText {{ color: {C['text2']}; font-size: 12px; }}
QLabel#settingsChromeBridgeNote {{ color: {C['muted']}; font-size: 11px; }}
QFrame#settingsChromeBridgeGuide {{
    background: #211f1a; border: 1px solid #463c29; border-radius: 8px;
}}
QLabel#settingsChromeBridgeGuideTitle {{ color: {C['gold']}; font-size: 12px; font-weight: 700; }}
QLabel#settingsChromeBridgeGuideText {{ color: #e8cf9f; font-size: 12px; }}
QPushButton#settingsChromeBridgeCopyExtensions {{
    background: transparent; border: 1px solid #5b4a28; border-radius: 6px;
    color: #e8cf9f; padding: 3px 9px; font-size: 11px; font-weight: 500;
}}
QPushButton#settingsChromeBridgeCopyExtensions:hover {{ background: #33291c; color: #ffe2a8; }}
QLabel#settingsChromeBridgeConnectedHint {{ color: #8fe0bb; font-size: 11px; }}
QLabel#settingsChromeBridgeError {{
    background: #2a1f22; border: 1px solid #4b3036; border-radius: 8px;
    padding: 7px 10px; color: #f3b0b0; font-size: 12px;
}}
"""


def _short(text: Any, limit: int = 160) -> str:
    compact = " ".join(str(text or "").split())
    if len(compact) <= limit:
        return compact
    return compact[: max(0, limit - 1)] + "…"


def fmt_local_clock(raw: Any) -> str:
    """把 ISO 时间（含时区）或 epoch 秒/毫秒 → 本地 HH:MM:SS；空/无法解析 → '—'。"""
    if raw is None or isinstance(raw, bool):
        return "—"
    if isinstance(raw, (int, float)):
        value = float(raw)
        if value <= 0:
            return "—"
        if value > 1e11:  # 毫秒时间戳
            value /= 1000.0
        try:
            return datetime.fromtimestamp(value).strftime("%H:%M:%S")
        except (OverflowError, OSError, ValueError):
            return "—"
    text = str(raw).strip()
    if not text:
        return "—"
    # 已是 HH:MM:SS 时直接返回（测试 / 兼容旧字段）
    if len(text) == 8 and text[2] == ":" and text[5] == ":" and text.replace(":", "").isdigit():
        return text
    iso = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        dt = datetime.fromisoformat(iso)
    except (ValueError, TypeError):
        return "—"
    try:
        if dt.tzinfo is not None:
            dt = dt.astimezone()
    except (OverflowError, OSError, ValueError):
        return "—"
    return dt.strftime("%H:%M:%S")


def _parse_aware_datetime(raw: Any) -> datetime | None:
    """解析后端心跳时间（ISO 含时区 / epoch 秒或毫秒）为带时区 datetime。"""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        value = float(raw)
        if value <= 0:
            return None
        if value > 1e11:
            value /= 1000.0
        try:
            return datetime.fromtimestamp(value).astimezone()
        except (OverflowError, OSError, ValueError):
            return None
    text = str(raw).strip()
    if not text:
        return None
    iso = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        dt = datetime.fromisoformat(iso)
    except (ValueError, TypeError):
        return None
    try:
        return dt.astimezone()
    except (OverflowError, OSError, ValueError):
        return None


def fmt_relative_time(raw: Any, now: datetime | None = None) -> str:
    """把心跳时间转换为相对时间（刚刚 / N 秒前 / N 分钟前 / N 小时前 / N 天前）。

    仅接受 ISO 日期时间或 epoch 秒/毫秒；空值或无法解析返回 '—'。
    时钟偏差导致的未来时间按“刚刚”显示。
    """
    dt = _parse_aware_datetime(raw)
    if dt is None:
        return "—"
    ref = now if isinstance(now, datetime) else datetime.now().astimezone()
    try:
        if ref.tzinfo is None:
            ref = ref.astimezone()
        seconds = (ref - dt).total_seconds()
    except (OverflowError, OSError, ValueError):
        return "—"
    if seconds < 10:
        return "刚刚"
    if seconds < 60:
        return "%d 秒前" % int(seconds)
    if seconds < 3600:
        return "%d 分钟前" % int(seconds // 60)
    if seconds < 86400:
        return "%d 小时前" % int(seconds // 3600)
    return "%d 天前" % int(seconds // 86400)


def site_labels(raw: Any) -> list[str]:
    """把 cookie_platforms 键映射成中文展示名（稳定去重、保持顺序）。"""
    if isinstance(raw, str):
        values = [raw]
    elif isinstance(raw, (list, tuple, set)):
        values = list(raw)
    else:
        values = []
    out: list[str] = []
    seen: set[str] = set()
    for item in values:
        key = str(item or "").strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(SITE_LABELS.get(key, key.upper() if key.isascii() else key))
    return out


def bridge_error_text(exc: Any) -> str:
    """把异常 / 失败响应转成用户可读的中文提示（含 404 与连接失败）。"""
    status = 0
    try:
        status = int(getattr(exc, "status", 0) or 0)
    except (TypeError, ValueError):
        status = 0
    raw = _short(str(exc) or "未知错误", 180)
    if status == 404:
        return "无法读取 Chrome 登录态状态：本机服务暂未提供该接口（重启软件后可用）。"
    if "无法连接本机服务" in raw:
        return raw
    return "无法连接本机服务：" + raw


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return False


def _as_nonneg_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        num = int(value)
    except (TypeError, ValueError):
        return None
    return num if num >= 0 else None


class ChromeBridgeCard(QFrame):
    """设置页「Chrome 登录态采集」状态卡；可独立挂载，也可由 SettingsPage 创建。"""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        api: Any = None,
        runner: Callable[..., Any] | None = None,
        toast: Callable[[str, str], None] | None = None,
        interval_ms: int = BRIDGE_POLL_INTERVAL_MS,
    ):
        super().__init__(parent)
        self.setObjectName("settingsChromeBridgeCard")
        self.setProperty("role", "card")
        self.setFrameShape(QFrame.NoFrame)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self._api = api
        self._runner = runner
        self._toast = toast
        self._interval_ms = max(20, int(interval_ms or BRIDGE_POLL_INTERVAL_MS))
        self._status: dict | None = None
        self._loading = False
        self._seq = 0
        self._last_error = ""
        self._last_attempt = 0.0
        self._last_success = 0.0
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(self._interval_ms)
        self._poll_timer.timeout.connect(self._on_timer)
        self._build_ui()
        self._render()

    # -- UI ---------------------------------------------------------------
    def _build_ui(self) -> None:
        self.setStyleSheet(BRIDGE_QSS)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 18)
        root.setSpacing(11)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(10)
        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(3)
        self.title_label = QLabel("Chrome 登录态采集", self)
        self.title_label.setObjectName("settingsChromeBridgeTitle")
        self.desc_label = QLabel(
            "使用你在 Chrome 里已经登录的账号状态完成本机抓取；Chrome 扩展在线时会自动同步登录态与任务。",
            self,
        )
        self.desc_label.setObjectName("settingsChromeBridgeDesc")
        self.desc_label.setWordWrap(True)
        self.desc_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        left.addWidget(self.title_label)
        left.addWidget(self.desc_label)
        head.addLayout(left, 1)

        self.badge = QLabel("● 未连接", self)
        self.badge.setObjectName("settingsChromeBridgeBadge")
        self.badge.setProperty("bridgeState", "disconnected")
        self.badge.setAlignment(Qt.AlignCenter)
        self.badge.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.refresh_btn = make_button(
            "立即检查", role="ghost", object_name="settingsChromeBridgeRefresh",
            tip="立即读取 Chrome 登录态采集桥状态（页面可见时每 2 秒自动刷新）",
        )
        self.refresh_btn.setFixedHeight(30)
        self.refresh_btn.setMinimumWidth(92)
        self.refresh_btn.setAutoDefault(False)
        self.refresh_btn.clicked.connect(lambda _=False: self.refresh())
        head.addWidget(self.badge, 0, Qt.AlignVCenter)
        head.addWidget(self.refresh_btn, 0, Qt.AlignVCenter)
        root.addLayout(head)

        # 状态条：最近心跳 / 登录态同步时间 / 扩展队列摘要
        strip = QFrame(self)
        strip.setObjectName("settingsChromeBridgeStatusBar")
        strip.setFrameShape(QFrame.NoFrame)
        strip.setAttribute(Qt.WA_StyledBackground, True)
        sl = QHBoxLayout(strip)
        sl.setContentsMargins(12, 9, 12, 9)
        sl.setSpacing(8)

        def stats_pair(label_text: str, value_name: str) -> QLabel:
            lab = QLabel(label_text, strip)
            lab.setObjectName("settingsChromeBridgeStatLabel")
            val = QLabel("—", strip)
            val.setObjectName(value_name)
            val.setTextInteractionFlags(Qt.TextSelectableByMouse)
            sl.addWidget(lab, 0, Qt.AlignVCenter)
            sl.addSpacing(2)
            sl.addWidget(val, 0, Qt.AlignVCenter)
            return val

        self.last_seen_value = stats_pair("最近心跳", "settingsChromeBridgeLastSeen")
        sl.addSpacing(14)
        self.cookie_sync_value = stats_pair("登录态同步", "settingsChromeBridgeCookieSync")
        sl.addStretch(1)
        self.meta_label = QLabel("", strip)
        self.meta_label.setObjectName("settingsChromeBridgeMeta")
        self.meta_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        sl.addWidget(self.meta_label, 0, Qt.AlignVCenter)
        root.addWidget(strip)

        self.error_label = QLabel("", self)
        self.error_label.setObjectName("settingsChromeBridgeError")
        self.error_label.setWordWrap(True)
        self.error_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.error_label.setVisible(False)
        root.addWidget(self.error_label)

        self.connected_hint = QLabel("Chrome 扩展在线，本页每 2 秒自动更新状态。", self)
        self.connected_hint.setObjectName("settingsChromeBridgeConnectedHint")
        self.connected_hint.setWordWrap(True)
        self.connected_hint.setVisible(False)
        root.addWidget(self.connected_hint)

        # 已同步登录态站点
        sites_row = QHBoxLayout()
        sites_row.setContentsMargins(0, 0, 0, 0)
        sites_row.setSpacing(10)
        sites_lab = QLabel("已同步登录态站点", self)
        sites_lab.setObjectName("settingsChromeBridgeSitesLabel")
        sites_lab.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        self.sites_label = QLabel("尚未同步", self)
        self.sites_label.setObjectName("settingsChromeBridgeSites")
        self.sites_label.setWordWrap(True)
        self.sites_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.sites_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        sites_row.addWidget(sites_lab, 0, Qt.AlignTop)
        sites_row.addWidget(self.sites_label, 1, Qt.AlignTop)
        root.addLayout(sites_row)

        # 说明面板
        explain = QFrame(self)
        explain.setObjectName("settingsChromeBridgeExplain")
        explain.setFrameShape(QFrame.NoFrame)
        explain.setAttribute(Qt.WA_StyledBackground, True)
        ev = QVBoxLayout(explain)
        ev.setContentsMargins(12, 9, 12, 9)
        ev.setSpacing(5)
        self.explain_label = QLabel(EXPLAIN_TEXT, explain)
        self.explain_label.setObjectName("settingsChromeBridgeExplainText")
        self.explain_label.setWordWrap(True)
        self.explain_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.note_label = QLabel(NOTE_TEXT, explain)
        self.note_label.setObjectName("settingsChromeBridgeNote")
        self.note_label.setWordWrap(True)
        self.note_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        ev.addWidget(self.explain_label)
        ev.addWidget(self.note_label)
        root.addWidget(explain)

        # 未连接时的重连指引
        self.guide_panel = QFrame(self)
        self.guide_panel.setObjectName("settingsChromeBridgeGuide")
        self.guide_panel.setFrameShape(QFrame.NoFrame)
        self.guide_panel.setAttribute(Qt.WA_StyledBackground, True)
        gv = QVBoxLayout(self.guide_panel)
        gv.setContentsMargins(12, 10, 12, 10)
        gv.setSpacing(7)
        gh = QHBoxLayout()
        gh.setContentsMargins(0, 0, 0, 0)
        gh.setSpacing(8)
        guide_title = QLabel("等待 Chrome 扩展连接", self.guide_panel)
        guide_title.setObjectName("settingsChromeBridgeGuideTitle")
        gh.addWidget(guide_title, 0, Qt.AlignVCenter)
        gh.addStretch(1)
        self.copy_ext_btn = make_button(
            "复制 chrome://extensions", role="ghost",
            object_name="settingsChromeBridgeCopyExtensions",
            tip="复制扩展管理页地址，在 Chrome 地址栏粘贴打开",
        )
        self.copy_ext_btn.setFixedHeight(26)
        self.copy_ext_btn.setAutoDefault(False)
        self.copy_ext_btn.clicked.connect(lambda _=False: self._copy_extensions_url())
        gh.addWidget(self.copy_ext_btn, 0, Qt.AlignVCenter)
        gv.addLayout(gh)
        self.guide_text = QLabel(GUIDE_TEXT, self.guide_panel)
        self.guide_text.setObjectName("settingsChromeBridgeGuideText")
        self.guide_text.setWordWrap(True)
        self.guide_text.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        gv.addWidget(self.guide_text)
        root.addWidget(self.guide_panel)

    # -- public API -------------------------------------------------------
    def status_payload(self) -> dict | None:
        """最近一次成功读取的状态（副本）；尚未读取或读取失败且无历史时为 None。"""
        return dict(self._status) if isinstance(self._status, dict) else None

    def is_polling(self) -> bool:
        return bool(self._poll_timer.isActive())

    def start_polling(self, immediate: bool = True) -> None:
        """页面可见时调用：启动 2 秒轮询并尽快做一次即时刷新（幂等，不重复请求）。"""
        if self._api is None:
            return
        if not self._poll_timer.isActive():
            self._poll_timer.start()
        now = time.monotonic()
        if immediate and not self._loading and (
            self._last_attempt <= 0.0 or (now - self._last_attempt) >= 0.75
        ):
            self.refresh()

    def stop_polling(self) -> None:
        """页面隐藏/关闭时调用：停止轮询（不清空已有状态）。"""
        self._poll_timer.stop()

    def refresh(self, force: bool = False) -> None:
        """立即读取一次状态；失败保留上次成功状态并显示错误。"""
        if self._loading:
            return
        api = self._api
        self._loading = True
        self._seq += 1
        seq = self._seq
        self._last_attempt = time.monotonic()
        self._set_busy(True)
        if self.isVisible() and not self._poll_timer.isActive():
            self._poll_timer.start()

        def work():
            getter = getattr(api, "get", None)
            if not callable(getter):
                raise RuntimeError("客户端缺少状态接口")
            return getter(BRIDGE_STATUS_PATH)

        def ok(data: Any) -> None:
            if seq != self._seq:
                return
            self._loading = False
            self._set_busy(False)
            self._apply_payload(data, seq)

        def err(exc: Any) -> None:
            if seq != self._seq:
                return
            self._loading = False
            self._set_busy(False)
            self._apply_error(exc, seq)

        try:
            if callable(self._runner):
                self._runner(work, ok, err, owner=self)
            else:
                # 未注入 runner（例如独立预览）：同步读取；SettingsPage 始终传 run_async。
                try:
                    ok(work())
                except Exception as exc:  # noqa: BLE001 - 转成卡片内错误提示
                    err(exc)
        except Exception as exc:  # noqa: BLE001
            if seq == self._seq and self._loading:
                self._loading = False
                self._set_busy(False)
                self._apply_error(exc, seq)

    # -- internal ---------------------------------------------------------
    def _on_timer(self) -> None:
        if not self.isVisible():
            self._poll_timer.stop()
            return
        self.refresh()

    def _set_busy(self, busy: bool) -> None:
        if not hasattr(self, "refresh_btn"):
            return
        self.refresh_btn.setEnabled(not busy)
        self.refresh_btn.setText("检查中…" if busy else "立即检查")

    def _set_badge(self, connected: bool) -> None:
        state = "connected" if connected else "disconnected"
        self.badge.setText("● 已连接" if connected else "● 未连接")
        if self.badge.property("bridgeState") != state:
            self.badge.setProperty("bridgeState", state)
            self.badge.style().unpolish(self.badge)
            self.badge.style().polish(self.badge)
            self.badge.update()

    def _apply_payload(self, data: Any, seq: int) -> None:
        if seq != self._seq:
            return
        payload: Any = data
        if isinstance(payload, dict) and isinstance(payload.get("data"), dict) and "connected" not in payload:
            payload = payload["data"]
        if not isinstance(payload, dict):
            self._apply_error(ValueError("服务返回的数据格式异常"), seq)
            return
        if payload.get("ok") is False:
            self._apply_error(
                RuntimeError(str(payload.get("message") or payload.get("error") or "服务返回失败")),
                seq,
            )
            return
        self._status = dict(payload)
        self._last_error = ""
        self._last_success = time.monotonic()
        self._render()

    def _apply_error(self, exc: Any, seq: int) -> None:
        if seq != self._seq:
            return
        text = bridge_error_text(exc)
        if isinstance(self._status, dict):
            # 用全角分号衔接，避免英文错误末尾直接粘中文（"refused当前显示"）。
            base = text.rstrip("。．.;； ")
            self._last_error = (base + "；" if base else "") + "当前显示上次状态，稍后会自动重试。"
        else:
            self._last_error = text
        self._render()

    def _render(self) -> None:
        st = self._status if isinstance(self._status, dict) else None
        connected = bool(st) and _as_bool(st.get("connected"))
        self._set_badge(connected)

        last_raw = st.get("last_seen") if st else None
        last_clock = fmt_local_clock(last_raw) if st else "—"
        self.last_seen_value.setText(last_clock or "—")
        if last_clock and last_clock != "—":
            rel = fmt_relative_time(last_raw)
            tip = "最近心跳（本地时间）：" + last_clock
            if rel and rel != "—":
                tip += "（" + rel + "）"
            self.last_seen_value.setToolTip(tip)
        else:
            self.last_seen_value.setToolTip("")
        sync_clock = fmt_local_clock(st.get("cookie_sync_at")) if st else "—"
        self.cookie_sync_value.setText(sync_clock or "—")

        names = site_labels(st.get("cookie_platforms")) if st else []
        self.sites_label.setText(" · ".join(names) if names else "尚未同步")
        self.sites_label.setToolTip("、".join(names) if names else "尚未从 Chrome 同步任何站点的登录态")

        # 队列/版本摘要（不含任何 Cookie 或敏感信息）
        if st:
            parts: list[str] = []
            version = str(st.get("version") or "").strip()
            if version:
                # 保留 _short 的省略号：超长版本号应明确显示已截断，而不是悄悄丢字符。
                parts.append("扩展 v" + _short(version, 18))
            pending = _as_nonneg_int(st.get("pending"))
            if pending is not None:
                parts.append(f"待处理 {pending}")
            inflight = st.get("inflight")
            if inflight not in (None, "", False, 0):
                parts.append("进行中 1")
            self.meta_label.setText(" · ".join(parts))
            self.meta_label.setVisible(bool(parts))
            worker = str(st.get("worker_id") or "").strip()
            meta_tip = []
            if worker:
                meta_tip.append("扩展实例：" + worker)
            if isinstance(inflight, str) and inflight:
                meta_tip.append("进行中任务：" + inflight)
            self.meta_label.setToolTip("\n".join(meta_tip))
        else:
            self.meta_label.setText("")
            self.meta_label.setVisible(False)

        self.error_label.setText(self._last_error)
        self.error_label.setVisible(bool(self._last_error))
        self.guide_panel.setVisible(not connected)
        self.connected_hint.setVisible(connected and not self._last_error)

    # -- copy helper ------------------------------------------------------
    def _copy_extensions_url(self) -> None:
        try:
            clipboard = QApplication.clipboard()
            if clipboard is None:
                raise RuntimeError("系统剪贴板不可用")
            clipboard.setText(EXTENSIONS_URL)
            self._notify("已复制 chrome://extensions，请在 Chrome 地址栏粘贴打开。", "success")
        except Exception as exc:  # noqa: BLE001
            self._notify("复制失败：" + _short(str(exc) or "剪贴板不可用", 80), "error")

    def _notify(self, text: str, kind: str = "info") -> None:
        callback = self._toast
        if not callable(callback):
            return
        try:
            callback(str(text), kind)
        except Exception:  # noqa: BLE001 - 通知失败不影响卡片状态
            pass

    # -- Qt events --------------------------------------------------------
    def showEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        super().showEvent(event)
        self.start_polling()

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        self.stop_polling()
        super().hideEvent(event)


__all__ = [
    "ChromeBridgeCard", "SITE_LABELS", "BRIDGE_POLL_INTERVAL_MS",
    "BRIDGE_STATUS_PATH", "GUIDE_TEXT", "EXPLAIN_TEXT", "NOTE_TEXT",
    "fmt_local_clock", "fmt_relative_time", "site_labels", "bridge_error_text",
]
