"""设置页面（Qt 原生界面）。

包含五个卡片（与网页版「设置」对齐，并适配桌面端交互）：
1. 自动同步与抓取：GET/POST ``/api/settings``；合并且仅提交接口允许的 5 个字段
   （enabled / interval_hours / sources / sync_eagle / safe_mode），保留其它键。
2. 登录 Cookie（进阶）：GET/POST ``/api/crawler-auth``；输入框为密码模式、永不回显
   已保存内容；保存传 ``{"platform": key, "cookie": 新值}``，清除传
   ``{"platform": key, "cookie": ""}``；仅保存本机、仅用于本软件抓取。
3. Chrome 登录态采集：GET ``/api/chrome-bridge/status``；展示扩展在线状态、最近心跳、
   已同步登录态站点和重连指引；页面可见时每 2 秒轮询，失败保留上次状态。
4. Chrome 关注采集插件：安装步骤、复制扩展路径、打开关注列表、支持平台与小red书限制、
   离线包说明（固定路径 ``G:\\画师收集器\\extension``）。
5. 关于与服务状态：版本、API 地址、数据统计、登录平台、爬虫能力（health / crawler）。

写操作均带忙碌锁（禁用按钮/输入，防双击），失败弹 error toast 且恢复可操作；
所有后台请求走 ``shell.run_async``，不阻塞 GUI 线程。

关键 objectName（自动化/评审）：
page_settings / settingsTitle / settingsSubtitle / settingsReload / settingsUpdated /
settingsSyncCard / settingsSchedulerPill / settingsEnabled / settingsInterval /
settingsSource_<key> / settingsSyncEagle / settingsSafeMode / settingsSafeHint /
settingsSave / settingsReset / settingsRunInfo / settingsSyncError /
settingsAuthCard / settingsAuthRow_<key> / settingsAuthStatus_<key> /
settingsAuthUpdated_<key> / settingsAuthInput_<key> / settingsAuthSave_<key> /
settingsAuthClear_<key> / settingsAuthError /
settingsChromeBridgeCard / settingsChromeBridgeBadge / settingsChromeBridgeRefresh /
settingsChromeBridgeLastSeen / settingsChromeBridgeCookieSync / settingsChromeBridgeSites /
settingsChromeBridgeGuide / settingsChromeBridgeCopyExtensions / settingsChromeBridgeError /
settingsPluginCard / settingsCopyExtPath / settingsCopyZipPath / settingsOpenFollowing /
settingsExtPath / settingsExtZipPath /
settingsAboutCard / settingsAboutRefresh / settingsAboutVersion / settingsAboutApi /
settingsAboutService / settingsAboutData / settingsAboutAuth / settingsAboutCrawler /
settingsAboutCapabilities / settingsAboutError / settingsErrorBanner。
"""
from __future__ import annotations

import time
from typing import Any

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout,
    QWidget,
)

from .base import BasePage
from ..theme import C
from ..widgets.chrome_bridge_card import ChromeBridgeCard
from ..widgets.common import clear_layout, fmt_count, make_button


# 固定展示路径（与 extension/ 目录、dist/ 离线包保持一致）
EXTENSION_DIR = r"G:\画师收集器\extension"
EXTENSION_ZIP = r"G:\画师收集器\dist\画师收集器-关注采集插件.zip"
EXTENSION_ZIP_ALT = "dist\\artist-collector-extension-1.0.0.zip"

AUTH_PLATFORMS = [
    ("pixiv", "Pixiv"),
    ("twitter", "Twitter/X"),
    ("weibo", "微博"),
]
AUTH_PLACEHOLDERS = {
    "pixiv": "粘贴新的 Pixiv 登录 Cookie（如 PHPSESSID=…；仅保存本机，不回显）",
    "twitter": "粘贴新的 X / Twitter 登录 Cookie（如 auth_token=…; ct0=…；不回显）",
    "weibo": "粘贴新的微博登录 Cookie（可留空；仅保存本机，不回显）",
}
DEFAULT_INTERVAL_OPTIONS = [1, 6, 12, 24, 72]
DEFAULT_SOURCES = [("pixiv", "Pixiv"), ("twitter", "Twitter/X")]

SETTINGS_QSS = f"""
QLabel#settingsTitle {{ color: {C['text']}; font-size: 26px; font-weight: 700; }}
QLabel#settingsSubtitle {{ color: {C['muted']}; font-size: 13px; }}
QLabel#settingsUpdated {{ color: {C['dim']}; font-size: 12px; }}
QPushButton#settingsReload {{
    background: {C['surface']}; border: 1px solid {C['border']}; border-radius: 8px;
    padding: 6px 14px; color: {C['text2']}; font-size: 12px; font-weight: 500;
}}
QPushButton#settingsReload:hover {{ background: {C['card_hover']}; border-color: #3a404a; color: {C['text']}; }}
QPushButton#settingsReload:disabled {{ color: {C['dim']}; background: {C['bg_soft']}; border-color: {C['border_soft']}; }}

QScrollArea#settingsScroll {{ background: transparent; border: none; }}
QWidget#settingsContent, QWidget#settingsHeader {{ background: transparent; }}
QLabel#settingsCardTitle {{ color: {C['text']}; font-size: 15px; font-weight: 700; }}
QLabel#settingsCardDesc {{ color: {C['muted']}; font-size: 12px; }}
QLabel#settingsFieldLabel {{ color: {C['text2']}; font-size: 12px; font-weight: 500; }}
QLabel#settingsInlineHint {{ color: {C['dim']}; font-size: 11px; }}
QComboBox#settingsInterval {{ font-size: 12px; }}
QLabel#settingsRunInfo {{
    background: {C['bg_soft']}; border: 1px solid {C['border_soft']}; border-radius: 8px;
    padding: 7px 10px; color: {C['text2']}; font-size: 12px;
}}
QLabel#settingsSafeHint {{ font-size: 12px; }}
QLabel[errLabel="true"] {{
    background: #2a1f22; border: 1px solid #4b3036; border-radius: 8px; padding: 7px 10px;
    color: #f3b0b0; font-size: 12px;
}}
QLabel#settingsSchedulerPill {{
    font-size: 11px; font-weight: 600; border-radius: 7px; padding: 2px 9px;
}}
QPushButton#settingsReset {{
    background: transparent; border: 1px solid transparent; border-radius: 8px;
    color: #b6becb; padding: 6px 12px; font-size: 12px; font-weight: 500;
}}
QPushButton#settingsReset:hover {{ background: {C['surface2']}; color: {C['text']}; }}
QPushButton#settingsReset:disabled {{ color: #a8b0be; background: transparent; }}
QPushButton#settingsSave {{ border-radius: 8px; padding: 6px 16px; font-size: 12px; }}

QFrame[authRow="true"] {{
    background: {C['bg_soft']}; border: 1px solid {C['border_soft']}; border-radius: 10px;
}}
QLabel#settingsAuthName {{ color: {C['text']}; font-size: 13px; font-weight: 600; }}
QLabel#settingsAuthUpdated {{ color: {C['dim']}; font-size: 11px; }}
QLabel#settingsAuthStatus {{ font-size: 11px; font-weight: 500; border-radius: 6px; padding: 1px 8px; }}
QPushButton[authbtn="true"] {{ border-radius: 8px; padding: 4px 12px; font-size: 12px; }}
QPushButton[authbtn="true"]:disabled {{ color: #a8b0be; background: transparent; border-color: {C['border_soft']}; }}
QPushButton[authClear="true"]:hover {{ color: #ffc0c0; background: #3a2225; }}
QLabel#settingsAuthNote {{
    background: {C['surface']}; border: 1px solid {C['border_soft']}; border-radius: 8px;
    padding: 8px 10px; color: {C['muted']}; font-size: 11px;
}}

QFrame#settingsExtSteps {{
    background: {C['bg_soft']}; border: 1px solid {C['border_soft']}; border-radius: 10px;
}}
QLabel#settingsExtStepNo {{
    color: {C['gold']}; background: {C['gold_soft']}; border: 1px solid #5b4a28; border-radius: 7px;
    font-size: 11px; font-weight: 700;
}}
QLabel#settingsExtStepTitle {{ color: {C['text']}; font-size: 12px; font-weight: 600; }}
QLabel#settingsExtStepBody {{ color: {C['muted']}; font-size: 12px; }}
QFrame#settingsExtPathBox {{
    background: {C['bg_soft']}; border: 1px solid {C['border_soft']}; border-radius: 8px;
}}
QLabel#settingsExtFieldLabel {{ color: {C['muted']}; font-size: 11px; }}
QLabel#settingsExtPath {{
    color: #bcd2ff; font-family: Consolas; font-size: 12px; background: transparent; border: none;
}}
QLabel#settingsExtZipPath {{
    color: #9fb3cf; font-family: Consolas; font-size: 11px; background: transparent; border: none;
}}
QPushButton#settingsCopyZipPath {{
    background: transparent; border: 1px solid transparent; border-radius: 6px;
    color: {C['muted']}; padding: 2px 8px; font-size: 11px;
}}
QPushButton#settingsCopyZipPath:hover {{ background: {C['surface2']}; color: {C['text']}; }}
QLabel#settingsExtSupportLabel {{ color: {C['muted']}; font-size: 12px; }}
QLabel#settingsExtChip {{
    background: {C['surface2']}; color: {C['text2']}; border: 1px solid {C['border']};
    border-radius: 6px; padding: 2px 8px; font-size: 11px;
}}
QLabel#settingsExtChipLimited {{
    background: {C['gold_soft']}; color: {C['gold']}; border: 1px solid #5b4a28;
    border-radius: 6px; padding: 2px 8px; font-size: 11px;
}}
QLabel#settingsExtCoverage {{ color: {C['dim']}; font-size: 11px; }}
QFrame#settingsXhsNote {{
    background: #211f1a; border: 1px solid #463c29; border-radius: 8px;
}}
QLabel#settingsXhsTitle {{ color: {C['gold']}; font-size: 11px; font-weight: 700; }}
QLabel#settingsXhsText {{ color: #e8cf9f; font-size: 12px; }}
QLabel#settingsPluginFoot {{ color: {C['dim']}; font-size: 11px; }}
QPushButton#settingsCopyExtPath {{
    background: {C['surface']}; border: 1px solid {C['border']}; border-radius: 8px;
    color: {C['text2']}; padding: 5px 12px; font-size: 12px; font-weight: 500;
}}
QPushButton#settingsCopyExtPath:hover {{ background: {C['card_hover']}; color: {C['text']}; }}
QPushButton#settingsOpenFollowing {{ border-radius: 8px; padding: 5px 14px; font-size: 12px; }}

QLabel[aboutLabel="true"] {{ color: {C['muted']}; font-size: 12px; }}
QLabel[aboutValue="true"] {{ color: {C['text2']}; font-size: 12px; }}
QLabel[codeChip="true"] {{
    color: #bcd2ff; font-family: Consolas; font-size: 12px; background: {C['surface']};
    border: 1px solid {C['border']}; border-radius: 6px; padding: 2px 8px;
}}
QLabel#settingsAboutService {{ font-size: 11px; font-weight: 600; border-radius: 6px; padding: 1px 8px; }}
QPushButton#settingsAboutRefresh {{
    background: transparent; border: 1px solid {C['border']}; border-radius: 8px;
    color: {C['text2']}; padding: 4px 12px; font-size: 12px; font-weight: 500;
}}
QPushButton#settingsAboutRefresh:hover {{ background: {C['surface2']}; color: {C['text']}; }}
QPushButton#settingsAboutRefresh:disabled {{ color: {C['dim']}; border-color: {C['border_soft']}; }}

QFrame#settingsErrorBanner {{ background: #2a1f22; border: 1px solid #4b3036; border-radius: 10px; }}
QLabel#settingsErrorBannerText {{ color: #f3b0b0; font-size: 12px; }}
QPushButton#settingsBannerRetry {{
    background: transparent; border: 1px solid #5a3237; border-radius: 6px; color: #ffc0c0;
    padding: 3px 10px; font-size: 11px; font-weight: 500;
}}
QPushButton#settingsBannerRetry:hover {{ background: {C['red_soft']}; }}

/* 页面级样式表覆盖了应用级 role 规则时的兜底：主按钮保持高对比可读。 */
QPushButton[role="primary"] {{
    background: {C['accent']}; color: #061529; border: 1px solid {C['accent']}; font-weight: 700;
}}
QPushButton[role="primary"]:hover {{ background: {C['accent_hover']}; border-color: {C['accent_hover']}; color: #061529; }}
QPushButton[role="primary"]:pressed {{ background: {C['accent_press']}; border-color: {C['accent_press']}; color: #061529; }}
QPushButton[role="primary"]:disabled {{ background: #2a3b52; border-color: #3b506b; color: #c6d5ea; }}
QPushButton[role="ghost"]:disabled {{ color: #a8b0be; border-color: {C['border_soft']}; }}
"""


def _err_text(exc: Any) -> str:
    if exc is None:
        return "未知错误"
    msg = getattr(exc, "message", None)
    if msg:
        return str(msg)
    text = str(exc).strip()
    return text or exc.__class__.__name__


def _short(text: Any, limit: int = 160) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= limit else s[: max(0, limit - 1)] + "…"


def _safe_int(value: Any, default: int = 0) -> int:
    if value is None or isinstance(value, bool):
        return default
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _fmt_time(raw: Any, seconds: bool = False) -> str:
    text = str(raw or "").strip().replace("T", " ")
    if not text:
        return ""
    if len(text) >= 16 and text[4] == "-" and text[7] == "-":
        return text[:19] if seconds else text[:16]
    return text


def _fmt_number(value: Any) -> str:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return str(value)
    if f.is_integer():
        return str(int(f))
    return ("%.2f" % f).rstrip("0").rstrip(".")


class SettingsPage(BasePage):
    """设置页：同步配置、登录 Cookie、Chrome 插件、关于与服务状态。"""

    def __init__(self, shell):
        super().__init__(shell)
        self._loaded = False
        self._loading = False
        self._loaded_at = 0.0
        self._load_seq = 0
        self._last_loaded_wall = ""
        self._all_failed_error = ""

        # 同步设置
        self._settings: dict | None = None
        self._settings_error = ""
        self._saving = False
        self._source_boxes: dict[str, QCheckBox] = {}
        self._source_signature: tuple = ()
        self._sync_widgets: list[QWidget] = []

        # 登录 Cookie
        self._auth_platforms: dict[str, dict] = {
            key: {"configured": False, "updated_at": ""} for key, _ in AUTH_PLATFORMS
        }
        self._auth_loaded = False
        self._auth_error = ""
        self._auth_busy: dict[str, str] = {}
        self._auth_widgets: dict[str, dict] = {}
        self._login_platform = ""
        self._login_active = False
        self._login_polling = False
        self._login_poll_errors = 0
        self._login_state: dict = {}
        self._login_timer = QTimer(self)
        self._login_timer.setInterval(1000)
        self._login_timer.timeout.connect(self._poll_login)

        # 关于
        self._health: dict | None = None
        self._crawler: dict | None = None
        self._health_error = ""
        self._crawler_error = ""

        self._build_ui()
        self._update_header()
        self._update_scheduler_pill()
        self._render_about()
        self._update_auth_rows()
        self._update_sync_controls_enabled()

    # ------------------------------------------------------------------
    # 构建
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        self.setObjectName("page_settings")
        self.setStyleSheet(SETTINGS_QSS)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 页头
        header = QWidget(self)
        header.setObjectName("settingsHeader")
        hh = QHBoxLayout(header)
        hh.setContentsMargins(6, 6, 6, 2)
        hh.setSpacing(12)
        titles = QVBoxLayout()
        titles.setContentsMargins(0, 0, 0, 0)
        titles.setSpacing(4)
        title = QLabel("设置", header)
        title.setObjectName("settingsTitle")
        subtitle = QLabel("自动同步、登录 Cookie、Chrome 关注采集插件与服务状态。", header)
        subtitle.setObjectName("settingsSubtitle")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        hh.addLayout(titles, 1)
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(6)
        self.updated_label = QLabel("正在读取…", header)
        self.updated_label.setObjectName("settingsUpdated")
        self.updated_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.reload_btn = make_button("刷新状态", object_name="settingsReload",
                                      tip="重新读取设置、登录 Cookie、服务与爬虫状态")
        self.reload_btn.setFixedHeight(32)
        self.reload_btn.clicked.connect(lambda _=False: self.refresh(force=True))
        right.addWidget(self.updated_label, 0, Qt.AlignRight)
        right.addWidget(self.reload_btn, 0, Qt.AlignRight)
        hh.addLayout(right, 0)
        root.addWidget(header)

        # 滚动容器
        self.scroll = QScrollArea(self)
        self.scroll.setObjectName("settingsScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.content = QWidget()
        self.content.setObjectName("settingsContent")
        self.content.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(6, 8, 10, 12)
        self.content_layout.setSpacing(12)
        self.content_layout.setAlignment(Qt.AlignTop)
        self.scroll.setWidget(self.content)
        root.addWidget(self.scroll, 1)

        # 顶部连接失败提示（所有接口均失败时）
        self.error_banner = QFrame(self.content)
        self.error_banner.setObjectName("settingsErrorBanner")
        self.error_banner.setFrameShape(QFrame.NoFrame)
        self.error_banner.setAttribute(Qt.WA_StyledBackground, True)
        bl = QHBoxLayout(self.error_banner)
        bl.setContentsMargins(12, 8, 10, 8)
        bl.setSpacing(10)
        self.error_banner_text = QLabel("", self.error_banner)
        self.error_banner_text.setObjectName("settingsErrorBannerText")
        self.error_banner_text.setWordWrap(True)
        bl.addWidget(self.error_banner_text, 1)
        self.error_banner_retry = make_button("重试", role="ghost", object_name="settingsBannerRetry")
        self.error_banner_retry.setFixedHeight(26)
        self.error_banner_retry.clicked.connect(lambda _=False: self.refresh(force=True))
        bl.addWidget(self.error_banner_retry, 0, Qt.AlignVCenter)
        self.error_banner.setVisible(False)
        self.content_layout.addWidget(self.error_banner)

        self._build_sync_card()
        self._build_auth_card()
        self._build_chrome_bridge_card()
        self._build_plugin_card()
        self._build_about_card()
        self.content_layout.addStretch(1)

    def _make_card(self, object_name: str, title: str, desc: str):
        card = QFrame(self.content)
        card.setObjectName(object_name)
        card.setProperty("role", "card")
        card.setFrameShape(QFrame.NoFrame)
        card.setAttribute(Qt.WA_StyledBackground, True)
        card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        # 关键：卡片必须加入滚动内容布局，否则页面会只剩页头与 errorBanner。
        self.content_layout.addWidget(card)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(20, 16, 20, 18)
        lay.setSpacing(10)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(10)
        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(3)
        t = QLabel(title, card)
        t.setObjectName("settingsCardTitle")
        d = QLabel(desc, card)
        d.setObjectName("settingsCardDesc")
        d.setWordWrap(True)
        d.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        left.addWidget(t)
        left.addWidget(d)
        head.addLayout(left, 1)
        lay.addLayout(head)
        return card, lay, head

    # ---- 1) 自动同步与抓取 ----------------------------------------------
    def _build_sync_card(self) -> None:
        card, lay, head = self._make_card(
            "settingsSyncCard",
            "自动同步与抓取",
            "按设定间隔自动抓取已配置画师的新作品，并可同步到 Eagle；关闭后只保留手动抓取。",
        )
        self.sync_card = card
        self.scheduler_pill = QLabel("○ 调度器状态未知", card)
        self.scheduler_pill.setObjectName("settingsSchedulerPill")
        self.scheduler_pill.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        head.addWidget(self.scheduler_pill, 0, Qt.AlignTop)

        # 启用开关
        row1 = QHBoxLayout()
        row1.setContentsMargins(0, 0, 0, 0)
        row1.setSpacing(10)
        self.enabled_cb = QCheckBox("启用自动同步", card)
        self.enabled_cb.setObjectName("settingsEnabled")
        self.enabled_cb.setCursor(Qt.PointingHandCursor)
        self.enabled_cb.setToolTip("启用后按同步间隔自动触发同步；关闭后不会自动运行")
        hint = QLabel("开启后按间隔自动运行同步；关闭后不会自动触发。", card)
        hint.setObjectName("settingsInlineHint")
        row1.addWidget(self.enabled_cb)
        row1.addWidget(hint)
        row1.addStretch(1)
        lay.addLayout(row1)

        # 间隔 + 来源
        row2 = QHBoxLayout()
        row2.setContentsMargins(0, 0, 0, 0)
        row2.setSpacing(8)
        interval_label = QLabel("同步间隔", card)
        interval_label.setObjectName("settingsFieldLabel")
        row2.addWidget(interval_label)
        self.interval_combo = QComboBox(card)
        self.interval_combo.setObjectName("settingsInterval")
        self.interval_combo.setFixedWidth(132)
        self.interval_combo.setFixedHeight(32)
        self.interval_combo.setCursor(Qt.PointingHandCursor)
        self.interval_combo.setToolTip("两次自动同步之间的间隔（小时）")
        row2.addWidget(self.interval_combo)
        row2.addSpacing(14)
        sources_label = QLabel("同步来源", card)
        sources_label.setObjectName("settingsFieldLabel")
        row2.addWidget(sources_label)
        self.sources_host = QWidget(card)
        self.sources_host.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        self.sources_layout = QHBoxLayout(self.sources_host)
        self.sources_layout.setContentsMargins(0, 0, 0, 0)
        self.sources_layout.setSpacing(14)
        row2.addWidget(self.sources_host)
        row2.addStretch(1)
        lay.addLayout(row2)

        # 行为开关
        row3 = QHBoxLayout()
        row3.setContentsMargins(0, 2, 0, 0)
        row3.setSpacing(20)
        self.sync_eagle_cb = QCheckBox("同步完成后自动写入 Eagle", card)
        self.sync_eagle_cb.setObjectName("settingsSyncEagle")
        self.sync_eagle_cb.setCursor(Qt.PointingHandCursor)
        self.sync_eagle_cb.setToolTip("同步新作品完成后，自动调用 Eagle 写入流程")
        self.safe_cb = QCheckBox("安全模式（过滤 R18 / 敏感内容）", card)
        self.safe_cb.setObjectName("settingsSafeMode")
        self.safe_cb.setCursor(Qt.PointingHandCursor)
        self.safe_cb.setToolTip("开启后会过滤 R18 / 敏感内容；本界面不会自动替你更改该选项")
        row3.addWidget(self.sync_eagle_cb)
        row3.addWidget(self.safe_cb)
        row3.addStretch(1)
        lay.addLayout(row3)

        self.safe_hint = QLabel("", card)
        self.safe_hint.setObjectName("settingsSafeHint")
        self.safe_hint.setWordWrap(True)
        self.safe_hint.setVisible(False)
        lay.addWidget(self.safe_hint)

        self.run_info = QLabel("上次同步：—　·　下次同步：—", card)
        self.run_info.setObjectName("settingsRunInfo")
        self.run_info.setWordWrap(True)
        lay.addWidget(self.run_info)

        self.sync_error = QLabel("", card)
        self.sync_error.setObjectName("settingsSyncError")
        self.sync_error.setProperty("errLabel", "true")
        self.sync_error.setWordWrap(True)
        self.sync_error.setVisible(False)
        lay.addWidget(self.sync_error)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 2, 0, 0)
        footer.setSpacing(8)
        note = QLabel("以上开关只会在你点击「保存设置」后写入；本界面不会自动修改真实配置。", card)
        note.setObjectName("settingsInlineHint")
        note.setWordWrap(True)
        footer.addWidget(note, 1)
        self.reset_btn = make_button("还原", role="ghost", object_name="settingsReset",
                                     tip="放弃未保存的修改，还原为上次保存的设置")
        self.reset_btn.setFixedHeight(32)
        self.save_btn = make_button("保存设置", role="primary", object_name="settingsSave",
                                    tip="把当前表单合并进设置并保存")
        self.save_btn.setFixedHeight(32)
        self.save_btn.setAutoDefault(False)
        footer.addWidget(self.reset_btn, 0, Qt.AlignVCenter)
        footer.addWidget(self.save_btn, 0, Qt.AlignVCenter)
        lay.addLayout(footer)

        self._sync_widgets = [self.enabled_cb, self.interval_combo, self.sync_eagle_cb, self.safe_cb]
        self.enabled_cb.stateChanged.connect(lambda _=0: self._update_safe_hint())
        self.safe_cb.stateChanged.connect(lambda _=0: self._update_safe_hint())
        self.reset_btn.clicked.connect(lambda _=False: self._reset_sync_form())
        self.save_btn.clicked.connect(lambda _=False: self._on_save_settings())
        self._ensure_source_boxes(DEFAULT_SOURCES)
        self._populate_interval_options(DEFAULT_INTERVAL_OPTIONS, 12)

    def _ensure_source_boxes(self, sources: list[tuple[str, str]]) -> None:
        signature = tuple(sources)
        if signature == self._source_signature and self._source_boxes:
            return
        clear_layout(self.sources_layout)
        self._source_boxes = {}
        for key, label in sources:
            box = QCheckBox(label, self.sources_host)
            box.setObjectName(f"settingsSource_{key}")
            box.setCursor(Qt.PointingHandCursor)
            box.setToolTip(f"自动同步时包含 {label} 来源")
            self.sources_layout.addWidget(box)
            self._source_boxes[key] = box
        self._source_signature = signature
        self._update_sync_controls_enabled()

    def _populate_interval_options(self, options: list, selected: Any) -> None:
        self.interval_combo.blockSignals(True)
        self.interval_combo.clear()
        seen: list = []
        for opt in list(options or []) + [selected] + list(DEFAULT_INTERVAL_OPTIONS):
            try:
                num = float(opt)
            except (TypeError, ValueError):
                continue
            if not (num > 0) or num in seen:
                continue
            seen.append(num)
            value = int(num) if num.is_integer() else round(num, 2)
            self.interval_combo.addItem(f"每 {_fmt_number(value)} 小时", value)
        try:
            target = float(selected)
        except (TypeError, ValueError):
            target = 12.0
        idx = 0
        for i in range(self.interval_combo.count()):
            try:
                if float(self.interval_combo.itemData(i)) == target:
                    idx = i
                    break
            except (TypeError, ValueError):
                continue
        self.interval_combo.setCurrentIndex(idx)
        self.interval_combo.blockSignals(False)

    def _selected_interval(self):
        data = self.interval_combo.currentData()
        try:
            num = float(data)
        except (TypeError, ValueError):
            return 12
        return int(num) if num.is_integer() else round(num, 2)

    def _update_safe_hint(self) -> None:
        if self._settings is None:
            self.safe_hint.setVisible(False)
            return
        if self.safe_cb.isChecked():
            text = "已勾选安全模式：保存后生效，自动同步会过滤 R18 / 敏感内容。"
            color = "#7bdcb1"
        else:
            text = (
                "当前未勾选安全模式：自动同步可能包含 R18 / 敏感内容。"
                "本界面不会自动替你更改该选项，请按需勾选后保存。"
            )
            color = "#e2bd7c"
        self.safe_hint.setText(text)
        self.safe_hint.setStyleSheet(
            f"color: {color}; font-size: 12px; background: transparent;"
        )
        self.safe_hint.setVisible(True)

    def _update_run_info(self, payload: dict) -> None:
        last_run = _fmt_time(payload.get("last_run")) or "尚未运行"
        if payload.get("next_run"):
            next_run = _fmt_time(payload.get("next_run"))
        else:
            next_run = "尚未安排" if payload.get("enabled") else "未启用（自动同步已关闭）"
        text = f"上次同步：{last_run}　·　下次同步：{next_run}"
        warning = str(payload.get("warning") or "").strip()
        if warning:
            text += "\n提示：" + warning
        self.run_info.setText(text)

    def _update_sync_controls_enabled(self) -> None:
        can_edit = self._settings is not None and not self._saving
        for widget in list(getattr(self, "_sync_widgets", [])) + list(self._source_boxes.values()):
            try:
                widget.setEnabled(can_edit)
            except Exception:
                pass
        for name in ("save_btn", "reset_btn"):
            btn = getattr(self, name, None)
            if btn is not None:
                btn.setEnabled(can_edit)
        if hasattr(self, "save_btn"):
            self.save_btn.setText("保存中…" if self._saving else "保存设置")
        if hasattr(self, "safe_hint"):
            self._update_safe_hint()

    def _apply_sync_payload(self, payload: Any) -> None:
        if not isinstance(payload, dict):
            return
        self._settings = dict(payload)
        self._settings_error = ""
        self.sync_error.setVisible(False)
        # 数据来源
        raw_sources = payload.get("sources_available")
        sources: list[tuple[str, str]] = []
        if isinstance(raw_sources, list):
            for item in raw_sources:
                if isinstance(item, dict):
                    key = str(item.get("key") or "").strip()
                    if key:
                        sources.append((key, str(item.get("label") or key)))
                elif isinstance(item, (list, tuple)) and len(item) >= 2:
                    sources.append((str(item[0]), str(item[1])))
                elif isinstance(item, str) and item.strip():
                    sources.append((item.strip(), item.strip()))
        if not sources:
            sources = list(DEFAULT_SOURCES)
        self._ensure_source_boxes(sources)

        # 表单回填
        self.enabled_cb.setChecked(bool(payload.get("enabled")))
        options = payload.get("interval_options")
        if not isinstance(options, list) or not options:
            options = list(DEFAULT_INTERVAL_OPTIONS)
        self._populate_interval_options(options, payload.get("interval_hours", 12))
        selected = payload.get("sources") if isinstance(payload.get("sources"), list) else []
        selected_set = {str(s) for s in selected}
        for key, box in self._source_boxes.items():
            box.setChecked(key in selected_set)
        self.sync_eagle_cb.setChecked(bool(payload.get("sync_eagle")))
        self.safe_cb.setChecked(bool(payload.get("safe_mode")))
        self._update_run_info(payload)
        self._update_scheduler_pill()
        self._update_sync_controls_enabled()

    def _update_scheduler_pill(self) -> None:
        if not hasattr(self, "scheduler_pill"):
            return
        sched = None
        if isinstance(self._settings, dict) and isinstance(self._settings.get("scheduler"), dict):
            sched = self._settings.get("scheduler")
        if sched is None and isinstance(self._health, dict) and isinstance(self._health.get("scheduler"), dict):
            sched = self._health.get("scheduler")
        if sched is None:
            text = "○ 调度器状态未知"
            style = (
                f"color: {C['muted']}; background: transparent; border: 1px solid {C['border']};"
                " border-radius: 7px; padding: 2px 9px; font-size: 11px; font-weight: 600;"
            )
        elif sched.get("alive"):
            text = "● 调度器运行中"
            style = "color: #8fe0bb; background: #1d332b; border: 1px solid #2b5442; border-radius: 7px; padding: 2px 9px; font-size: 11px; font-weight: 600;"
        else:
            text = "○ 调度器未运行"
            style = (
                f"color: {C['muted']}; background: {C['surface2']}; border: 1px solid {C['border']};"
                " border-radius: 7px; padding: 2px 9px; font-size: 11px; font-weight: 600;"
            )
        self.scheduler_pill.setText(text)
        self.scheduler_pill.setStyleSheet(style)

    def _collect_sync_patch(self) -> dict:
        return {
            "enabled": bool(self.enabled_cb.isChecked()),
            "interval_hours": self._selected_interval(),
            "sources": [key for key, box in self._source_boxes.items() if box.isChecked()],
            "sync_eagle": bool(self.sync_eagle_cb.isChecked()),
            "safe_mode": bool(self.safe_cb.isChecked()),
        }

    def _reset_sync_form(self) -> None:
        if self._settings is None or self._saving:
            return
        self._apply_sync_payload(dict(self._settings))
        self._toast("已还原为上次保存的设置。", "info")

    def _on_save_settings(self) -> None:
        if self._saving or self._settings is None:
            return
        patch = self._collect_sync_patch()
        self._saving = True
        self._update_sync_controls_enabled()

        def work():
            return self.shell.api.save_settings(patch)

        def ok(data):
            self._saving = False
            res = data if isinstance(data, dict) else {}
            if res.get("ok") is False:
                self._update_sync_controls_enabled()
                self._toast("保存设置失败：" + _short(str(res.get("message") or res.get("error") or "服务端拒绝"), 140), "error")
                return
            merged = dict(self._settings or {})
            merged.update(patch)
            # 服务端返回的公开视图字段覆盖本地（last_run / next_run / scheduler / warning 等）
            for key, value in res.items():
                if key == "message":
                    continue
                merged[key] = value
            previous = self._settings
            try:
                self._apply_sync_payload(merged)
            except Exception:
                self._settings = previous
                self._update_sync_controls_enabled()
                raise
            self._touch_updated()
            self._toast(str(res.get("message") or "设置已保存"), "success")

        def err(exc):
            self._saving = False
            self._update_sync_controls_enabled()
            self._toast("保存设置失败：" + _short(_err_text(exc), 150), "error")

        self.shell.run_async(work, ok, err, owner=self)

    # ---- 2) 登录 Cookie（进阶） ------------------------------------------
    def _build_auth_card(self) -> None:
        card, lay, head = self._make_card(
            "settingsAuthCard",
            "登录 Cookie（进阶）",
            "部分站点抓取需要登录态。点「浏览器登录」可在内置登录流程里自动获取 Cookie；也可手动粘贴。"
            "Cookie 只保存在本机 data/crawler_auth.json，仅用于本软件的抓取请求；界面不回显已保存内容，请只使用你自己账号的登录态。",
        )
        self.auth_card = card
        rows_host = QWidget(card)
        rows_layout = QVBoxLayout(rows_host)
        rows_layout.setContentsMargins(0, 2, 0, 0)
        rows_layout.setSpacing(8)
        for key, label in AUTH_PLATFORMS:
            rows_layout.addWidget(self._build_auth_row(key, label, rows_host))
        lay.addWidget(rows_host)

        self.auth_error = QLabel("", card)
        self.auth_error.setObjectName("settingsAuthError")
        self.auth_error.setProperty("errLabel", "true")
        self.auth_error.setWordWrap(True)
        self.auth_error.setVisible(False)
        lay.addWidget(self.auth_error)

        note = QLabel(
            "说明：Cookie 明文保存在本机 data/crawler_auth.json，仅用于本软件的抓取 / 同步 / 预览更新请求，"
            "不会上传到其它服务，也不会在界面或日志中回显。保存会覆盖该平台原有 Cookie；"
            "留空不会覆盖已保存的值（要停用请点「清除」），清除后需重新登录获取。",
            card,
        )
        note.setObjectName("settingsAuthNote")
        note.setWordWrap(True)
        lay.addWidget(note)

    def _build_auth_row(self, key: str, label: str, parent: QWidget) -> QFrame:
        row = QFrame(parent)
        row.setObjectName(f"settingsAuthRow_{key}")
        row.setProperty("authRow", "true")
        row.setFrameShape(QFrame.NoFrame)
        row.setAttribute(Qt.WA_StyledBackground, True)
        h = QHBoxLayout(row)
        h.setContentsMargins(12, 10, 12, 10)
        h.setSpacing(10)

        left = QWidget(row)
        left.setFixedWidth(150)
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(3)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(8)
        name = QLabel(label, left)
        name.setObjectName("settingsAuthName")
        name.setStyleSheet(f"color: {C['text']}; font-size: 13px; font-weight: 600; background: transparent;")
        status = QLabel("读取中…", left)
        status.setObjectName(f"settingsAuthStatus_{key}")
        status.setProperty("authStatus", "true")
        status.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        top.addWidget(name, 0, Qt.AlignVCenter)
        top.addWidget(status, 0, Qt.AlignVCenter)
        top.addStretch(1)
        updated = QLabel("读取中…", left)
        updated.setObjectName("settingsAuthUpdated")
        updated.setProperty("authKey", key)
        updated.setStyleSheet(f"color: {C['dim']}; font-size: 11px; background: transparent;")
        lv.addLayout(top)
        lv.addWidget(updated)
        h.addWidget(left, 0, Qt.AlignVCenter)

        edit = QLineEdit(row)
        edit.setObjectName(f"settingsAuthInput_{key}")
        edit.setEchoMode(QLineEdit.Password)
        edit.setPlaceholderText(AUTH_PLACEHOLDERS.get(key, "粘贴新的登录 Cookie（不回显）"))
        edit.setClearButtonEnabled(True)
        edit.setFixedHeight(34)
        edit.setAccessibleName(f"{label} 登录 Cookie")
        edit.setToolTip("密码模式输入；已保存的 Cookie 不会回显。留空保存不会覆盖旧值。")
        edit.returnPressed.connect(lambda k=key: self._on_save_auth(k))
        h.addWidget(edit, 1, Qt.AlignVCenter)

        save = make_button("保存", role="primary", object_name=f"settingsAuthSave_{key}",
                           tip=f"把输入框中的 Cookie 保存为 {label} 的登录态（仅存本机）")
        save.setProperty("authbtn", "true")
        save.setFixedHeight(32)
        save.setAutoDefault(False)
        save.clicked.connect(lambda _=False, k=key: self._on_save_auth(k))
        h.addWidget(save, 0, Qt.AlignVCenter)

        clear_btn = make_button("清除", role="ghost", object_name=f"settingsAuthClear_{key}",
                                tip=f"清除已保存的 {label} 登录 Cookie（需确认）")
        clear_btn.setProperty("authbtn", "true")
        clear_btn.setProperty("authClear", "true")
        clear_btn.setFixedHeight(32)
        clear_btn.setAutoDefault(False)
        clear_btn.clicked.connect(lambda _=False, k=key: self._on_clear_auth(k))
        h.addWidget(clear_btn, 0, Qt.AlignVCenter)

        login_btn = make_button("浏览器登录", role="ghost", object_name=f"settingsAuthLogin_{key}",
                                tip=f"打开浏览器登录 {label}，登录成功后自动把 Cookie 保存到本机（不会回显）")
        login_btn.setProperty("authbtn", "true")
        login_btn.setProperty("authLogin", "true")
        login_btn.setFixedHeight(32)
        login_btn.setAutoDefault(False)
        login_btn.clicked.connect(lambda _=False, k=key: self._on_login_auth(k))
        h.addWidget(login_btn, 0, Qt.AlignVCenter)

        self._auth_widgets[key] = {
            "row": row, "name": name, "status": status, "updated": updated,
            "input": edit, "save": save, "clear": clear_btn, "login": login_btn,
        }
        self._update_auth_row(key)
        return row

    @staticmethod
    def _auth_status_style(configured: bool) -> str:
        if configured:
            return (
                "color: #8fe0bb; background: #1d332b; border: 1px solid #2b5442; border-radius: 6px;"
                " padding: 1px 8px; font-size: 11px; font-weight: 500;"
            )
        return (
            f"color: {C['muted']}; background: {C['surface2']}; border: 1px solid {C['border']};"
            " border-radius: 6px; padding: 1px 8px; font-size: 11px; font-weight: 500;"
        )

    def _update_auth_row(self, key: str) -> None:
        w = getattr(self, "_auth_widgets", {}).get(key)
        if not w:
            return
        info = self._auth_platforms.get(key) if isinstance(self._auth_platforms, dict) else None
        configured = bool((info or {}).get("configured"))
        busy_kind = self._auth_busy.get(key)
        busy = busy_kind is not None
        can = bool(self._auth_loaded and not busy)
        w["status"].setText("已配置" if configured else "未配置")
        w["status"].setStyleSheet(self._auth_status_style(configured))
        updated_raw = str((info or {}).get("updated_at") or "")
        if configured and updated_raw:
            w["updated"].setText("更新于 " + _fmt_time(updated_raw))
        elif self._auth_loaded:
            w["updated"].setText("尚未保存 Cookie" if not configured else "已配置（未记录更新时间）")
        elif self._auth_error:
            w["updated"].setText("读取失败")
        else:
            w["updated"].setText("读取中…")
        w["input"].setEnabled(can)
        w["save"].setEnabled(can)
        w["save"].setText("保存中…" if busy_kind == "save" else "保存")
        w["clear"].setEnabled(can and configured)
        w["clear"].setText("清除中…" if busy_kind == "clear" else "清除")
        login_btn = w.get("login")
        if login_btn is not None:
            if self._login_active and self._login_platform == key:
                cancelling = str(self._login_state.get("status") or "") == "cancelling"
                login_btn.setText("取消中…" if cancelling else "取消登录")
                login_btn.setEnabled(not cancelling)
            else:
                login_btn.setText("浏览器登录")
                login_btn.setEnabled(can and not self._login_active)

    def _update_auth_rows(self) -> None:
        for key in self._auth_widgets:
            self._update_auth_row(key)

    def _apply_auth_payload(self, payload: Any, fallback: tuple[str, bool] | None = None) -> None:
        if not isinstance(payload, dict):
            payload = {}
        plats = payload.get("platforms")
        if not isinstance(plats, dict):
            # 兼容直接返回 {pixiv:{...},twitter:{...}} 的精简 mock
            if any(k in payload and isinstance(payload.get(k), dict) for k, _ in AUTH_PLATFORMS):
                plats = payload
            else:
                plats = None
        if isinstance(plats, dict):
            new: dict[str, dict] = {}
            for key, _ in AUTH_PLATFORMS:
                raw = plats.get(key)
                if not isinstance(raw, dict):
                    raw = self._auth_platforms.get(key) or {}
                new[key] = {
                    "configured": bool(raw.get("configured")),
                    "updated_at": str(raw.get("updated_at") or ""),
                }
            self._auth_platforms = new
            self._auth_loaded = True
            self._auth_error = ""
        elif fallback is not None:
            key, configured = fallback
            info = dict(self._auth_platforms.get(key) or {})
            info["configured"] = bool(configured)
            if configured:
                info["updated_at"] = str(payload.get("updated_at") or info.get("updated_at") or "")
            else:
                info["updated_at"] = ""
            self._auth_platforms[key] = info
            self._auth_loaded = True
            self._auth_error = ""
        if hasattr(self, "auth_error"):
            self.auth_error.setVisible(False)
        self._update_auth_rows()
        if hasattr(self, "about_auth"):
            self._render_about()

    def _on_save_auth(self, key: str) -> None:
        w = self._auth_widgets.get(key)
        label = dict(AUTH_PLATFORMS).get(key, key)
        if not w or key in self._auth_busy or not self._auth_loaded:
            return
        raw = w["input"].text().strip()
        if not raw:
            configured = bool((self._auth_platforms.get(key) or {}).get("configured"))
            if configured:
                self._toast(
                    f"{label} 已配置：留空不会覆盖已保存的 Cookie；要更换请粘贴新的 Cookie，要停用请点「清除」。",
                    "warn",
                )
            else:
                self._toast(f"请先粘贴 {label} 的 Cookie 再保存（本软件不会收集账号密码）。", "warn")
            w["input"].setFocus()
            return
        self._auth_busy[key] = "save"
        self._update_auth_row(key)

        def work():
            return self.shell.api.set_crawler_auth({"platform": key, "cookie": raw})

        def ok(data):
            self._auth_busy.pop(key, None)
            res = data if isinstance(data, dict) else {}
            if res.get("ok") is False:
                self._update_auth_row(key)
                self._toast(
                    f"保存 {label} Cookie 失败：" + _short(str(res.get("message") or res.get("error") or "服务端拒绝"), 140),
                    "error",
                )
                return
            self._apply_auth_payload(res, fallback=(key, True))
            w["input"].clear()
            self._touch_updated()
            self._toast(str(res.get("message") or f"{label} 的登录 Cookie 已保存（仅存本机）。"), "success")

        def err(exc):
            self._auth_busy.pop(key, None)
            self._update_auth_row(key)
            self._toast(f"保存 {label} Cookie 失败：" + _short(_err_text(exc), 140), "error")

        self.shell.run_async(work, ok, err, owner=self)

    def _on_clear_auth(self, key: str) -> None:
        w = self._auth_widgets.get(key)
        label = dict(AUTH_PLATFORMS).get(key, key)
        if not w or key in self._auth_busy or not self._auth_loaded:
            return
        if not bool((self._auth_platforms.get(key) or {}).get("configured")):
            return
        text = (
            f"确定清除 {label} 的登录 Cookie 吗？\n\n"
            "清除后该平台的相关抓取 / 同步可能因未登录而失败；可随时重新粘贴并保存新的 Cookie。"
        )
        if not self._ask_confirm("清除登录 Cookie", text, ok_text="清除", danger=True):
            return
        self._auth_busy[key] = "clear"
        self._update_auth_row(key)

        def work():
            # 清除传空值（契约：{"platform": key, "cookie": ""} 等价于 clear）
            return self.shell.api.set_crawler_auth({"platform": key, "cookie": ""})

        def ok(data):
            self._auth_busy.pop(key, None)
            res = data if isinstance(data, dict) else {}
            if res.get("ok") is False:
                self._update_auth_row(key)
                self._toast(
                    f"清除 {label} Cookie 失败：" + _short(str(res.get("message") or res.get("error") or "服务端拒绝"), 140),
                    "error",
                )
                return
            self._apply_auth_payload(res, fallback=(key, False))
            w["input"].clear()
            self._touch_updated()
            self._toast(str(res.get("message") or f"已清除 {label} 的登录 Cookie。"), "success")

        def err(exc):
            self._auth_busy.pop(key, None)
            self._update_auth_row(key)
            self._toast(f"清除 {label} Cookie 失败：" + _short(_err_text(exc), 140), "error")

        self.shell.run_async(work, ok, err, owner=self)

    # ---- 2b) 浏览器登录（/api/crawler-auth/login） -------------------------
    def _set_auth_notice(self, text: str, kind: str = "info") -> None:
        """在 Cookie 卡片底部显示登录进度/错误（不显示任何 Cookie 内容）。"""
        if not hasattr(self, "auth_error"):
            return
        if not text:
            self.auth_error.setText("")
            self.auth_error.setVisible(False)
            return
        color = "#ffc0c0" if kind == "error" else "#cfe0ff" if kind == "info" else "#e9bd82"
        self.auth_error.setStyleSheet(f"color: {color};")
        self.auth_error.setText(text)
        self.auth_error.setVisible(True)

    def _on_login_auth(self, key: str) -> None:
        w = self._auth_widgets.get(key)
        label = dict(AUTH_PLATFORMS).get(key, key)
        if not w:
            return
        if self._login_active:
            if self._login_platform != key:
                self._toast("已有另一个平台的登录窗口在进行中，请先完成或取消。", "info")
                return
            if str(self._login_state.get("status") or "") == "cancelling":
                return
            self._set_auth_notice(f"正在取消 {label} 登录窗口…", "info")
            self._update_auth_row(key)

            def cancel_work():
                return self.shell.api.cancel_crawler_login()

            def cancel_ok(data):
                res = data if isinstance(data, dict) else {}
                state = res.get("login") if isinstance(res.get("login"), dict) else res
                self._apply_login_state(state)

            def cancel_err(exc):
                self._set_auth_notice(f"取消登录失败：{_short(_err_text(exc), 140)}", "error")

            self.shell.run_async(cancel_work, cancel_ok, cancel_err, owner=self)
            return
        if not self._auth_loaded or key in self._auth_busy:
            return
        self._login_platform = key
        self._login_active = True
        self._login_polling = False
        self._login_poll_errors = 0
        self._login_state = {"status": "starting", "platform": key,
                             "message": f"正在启动 {label} 登录窗口…"}
        self._set_auth_notice(
            f"正在启动 {label} 登录窗口…请在打开的浏览器里完成登录；关闭浏览器或点「取消登录」会中止登录。",
            "info",
        )
        self._update_auth_rows()
        self._login_timer.start()

        def work():
            return self.shell.api.start_crawler_login(key)

        def ok(data):
            res = data if isinstance(data, dict) else {}
            if res.get("ok") is False and not isinstance(res.get("login"), dict):
                self._finish_login(
                    "error",
                    str(res.get("message") or res.get("error") or "登录窗口启动失败"),
                    "",
                )
                return
            state = res.get("login") if isinstance(res.get("login"), dict) else res
            self._apply_login_state(state)

        def err(exc):
            payload = getattr(exc, "payload", None)
            if isinstance(payload, dict) and isinstance(payload.get("login"), dict):
                st = payload["login"]
                if st.get("running"):
                    self._login_platform = str(st.get("platform") or self._login_platform)
                    self._login_active = True
                    self._apply_login_state(st)
                    return
            self._finish_login("error", _err_text(exc), "")

        self.shell.run_async(work, ok, err, owner=self)

    def _poll_login(self) -> None:
        if not self._login_active or self._login_polling:
            return
        self._login_polling = True

        def work():
            return self.shell.api.crawler_login()

        def ok(data):
            self._login_polling = False
            res = data if isinstance(data, dict) else {}
            state = res.get("login") if isinstance(res.get("login"), dict) else res
            self._apply_login_state(state)

        def err(exc):
            self._login_polling = False
            self._login_poll_errors = getattr(self, "_login_poll_errors", 0) + 1
            if self._login_poll_errors >= 3 and self._login_active:
                self._finish_login("error", "查询登录状态失败：" + _short(_err_text(exc), 140), "")

        self.shell.run_async(work, ok, err, owner=self)

    def _apply_login_state(self, state: Any) -> None:
        if not isinstance(state, dict) or not self._login_active:
            return
        self._login_state = dict(state)
        self._login_poll_errors = 0
        status = str(state.get("status") or "")
        self._login_platform = str(state.get("platform") or self._login_platform)
        if status in {"idle", "success", "error", "cancelled", "canceled", "timeout"}:
            if status == "idle":
                self._finish_login("error", "登录会话已结束，未保存新的 Cookie。", "")
                return
            self._finish_login(status, str(state.get("message") or ""), str(state.get("error") or ""))
            return
        label = dict(AUTH_PLATFORMS).get(self._login_platform, self._login_platform or "平台")
        msg = str(state.get("message") or f"正在等待 {label} 登录…")
        if status == "saving":
            msg = "登录成功，正在保存 Cookie…"
        self._set_auth_notice(msg, "info")
        self._update_auth_rows()
        if not self._login_timer.isActive():
            self._login_timer.start()

    def _finish_login(self, status: str, message: str, error: str) -> None:
        platform = self._login_platform
        label = dict(AUTH_PLATFORMS).get(platform, platform or "登录")
        self._login_timer.stop()
        self._login_active = False
        self._login_polling = False
        self._login_platform = ""
        self._login_state = {}
        self._update_auth_rows()
        if status == "success":
            self._set_auth_notice("", "info")
            self._toast(message or f"{label} 登录成功，Cookie 已自动保存（仅存本机，不回显）。", "success")
            self._touch_updated()
            self._reload_auth_after_login()
            return
        if status in {"cancelled", "canceled"}:
            self._set_auth_notice("", "info")
            self._toast(message or f"已取消 {label} 登录，未保存 Cookie。", "info")
            return
        detail = message or error or "登录未完成"
        if error and error not in detail:
            detail = f"{detail}：{error}" if detail else error
        self._set_auth_notice(f"{label} 登录未完成：{_short(detail, 180)}", "error")
        self._toast(f"{label} 登录未完成：" + _short(error or message or "请重试", 120), "error")

    def _reload_auth_after_login(self) -> None:
        def work():
            return self.shell.api.crawler_auth()

        def ok(data):
            try:
                self._apply_auth_payload(data)
                self._touch_updated()
            except Exception:
                pass

        def err(exc):
            pass

        self.shell.run_async(work, ok, err, owner=self)

    def _ask_confirm(self, title: str, text: str, ok_text: str = "确定",
                     cancel_text: str = "取消", danger: bool = False) -> bool:
        """确认对话框；测试可替换本方法而不阻塞。"""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning if danger else QMessageBox.Question)
        box.setWindowTitle(str(title))
        box.setText(str(text))
        box.setStandardButtons(QMessageBox.NoButton)
        ok_btn = box.addButton(str(ok_text), QMessageBox.AcceptRole)
        cancel_btn = box.addButton(str(cancel_text), QMessageBox.RejectRole)
        box.setDefaultButton(cancel_btn)
        box.setEscapeButton(cancel_btn)
        box.exec_()
        return box.clickedButton() is ok_btn

    # ---- 3) Chrome 登录态采集桥 -----------------------------------------
    def _build_chrome_bridge_card(self) -> None:
        """插入「Chrome 登录态采集」状态卡（独立 widget，自带 2 秒轮询）。"""
        self.bridge_card = ChromeBridgeCard(
            self.content,
            api=self.shell.api,
            runner=getattr(self.shell, "run_async", None),
            toast=self._toast,
        )
        self.content_layout.addWidget(self.bridge_card)
        # 页头「刷新状态」同时立即检查采集桥（页面内部刷新不重复触发，避免每次轮询翻倍）。
        self.reload_btn.clicked.connect(lambda _=False: self.bridge_card.refresh())

    # ---- 4) Chrome 关注采集插件 ------------------------------------------
    def _build_plugin_card(self) -> None:
        card, lay, head = self._make_card(
            "settingsPluginCard",
            "Chrome 关注采集插件",
            "在已登录的 Chrome 里打开各站关注页，用插件一键采集关注画师；回到「关注列表」，"
            "挑出喜欢的加入档案，或为已入档的画师更新预览图。",
        )
        self.plugin_card = card
        copy_btn = make_button("复制扩展路径", role="ghost", object_name="settingsCopyExtPath",
                               tip="复制扩展目录：" + EXTENSION_DIR)
        copy_btn.setFixedHeight(32)
        copy_btn.clicked.connect(lambda _=False: self._copy_text(
            EXTENSION_DIR, "已复制扩展目录：" + EXTENSION_DIR
        ))
        open_btn = make_button("打开关注列表", role="primary", object_name="settingsOpenFollowing",
                               tip="前往「关注列表」：刷新列表、加入档案或更新预览图")
        open_btn.setFixedHeight(32)
        open_btn.clicked.connect(lambda _=False: self._open_following())
        head.addWidget(copy_btn, 0, Qt.AlignTop)
        head.addWidget(open_btn, 0, Qt.AlignTop)

        # 4 步安装（2×2 网格）
        steps_panel = QFrame(card)
        steps_panel.setObjectName("settingsExtSteps")
        steps_panel.setFrameShape(QFrame.NoFrame)
        steps_panel.setAttribute(Qt.WA_StyledBackground, True)
        grid = QGridLayout(steps_panel)
        grid.setContentsMargins(14, 12, 14, 12)
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(10)
        steps = [
            ("01", "打开扩展页并启用开发者模式",
             "Chrome 地址栏输入 chrome://extensions，打开页面右上角的「开发者模式」。"),
            ("02", "加载已解压的扩展程序",
             "点击「加载已解压的扩展程序」，选择扩展目录 G:\\画师收集器\\extension（可先点右上方「复制扩展路径」再粘贴）。"),
            ("03", "在关注页获取关注画师",
             "登录 Pixiv / X / Bilibili 等平台并打开你的关注页，点插件里的「获取本页」或「获取全部」，等待采集完成。"),
            ("04", "回关注列表手动整理",
             "回到本软件「关注列表」点「刷新」，再手动「加入档案」或「更新预览」；插件不会自动抓取作品。"),
        ]
        for i, (no, title, body) in enumerate(steps):
            cell = QWidget(steps_panel)
            cell.setStyleSheet("background: transparent;")
            cell.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            ch = QHBoxLayout(cell)
            ch.setContentsMargins(0, 0, 0, 0)
            ch.setSpacing(10)
            num = QLabel(no, cell)
            num.setObjectName("settingsExtStepNo")
            num.setAlignment(Qt.AlignCenter)
            num.setFixedSize(28, 24)
            ch.addWidget(num, 0, Qt.AlignTop)
            col = QVBoxLayout()
            col.setContentsMargins(0, 0, 0, 0)
            col.setSpacing(2)
            tl = QLabel(title, cell)
            tl.setObjectName("settingsExtStepTitle")
            bl = QLabel(body, cell)
            bl.setObjectName("settingsExtStepBody")
            bl.setWordWrap(True)
            bl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            col.addWidget(tl)
            col.addWidget(bl)
            ch.addLayout(col, 1)
            grid.addWidget(cell, i // 2, i % 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        lay.addWidget(steps_panel)

        # 路径盒
        path_box = QFrame(card)
        path_box.setObjectName("settingsExtPathBox")
        path_box.setFrameShape(QFrame.NoFrame)
        path_box.setAttribute(Qt.WA_StyledBackground, True)
        pv = QVBoxLayout(path_box)
        pv.setContentsMargins(12, 8, 12, 8)
        pv.setSpacing(5)
        dir_row = QHBoxLayout()
        dir_row.setContentsMargins(0, 0, 0, 0)
        dir_row.setSpacing(10)
        dl = QLabel("扩展目录", path_box)
        dl.setObjectName("settingsExtFieldLabel")
        dl.setFixedWidth(64)
        self.ext_path_label = QLabel(EXTENSION_DIR, path_box)
        self.ext_path_label.setObjectName("settingsExtPath")
        self.ext_path_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        dir_row.addWidget(dl)
        dir_row.addWidget(self.ext_path_label, 1)
        pv.addLayout(dir_row)
        zip_row = QHBoxLayout()
        zip_row.setContentsMargins(0, 0, 0, 0)
        zip_row.setSpacing(10)
        zl = QLabel("离线压缩包", path_box)
        zl.setObjectName("settingsExtFieldLabel")
        zl.setFixedWidth(64)
        self.zip_path_label = QLabel(
            EXTENSION_ZIP + "（Chrome 不能直接加载 zip，请先解压再选择解压目录）", path_box
        )
        self.zip_path_label.setObjectName("settingsExtZipPath")
        self.zip_path_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.zip_path_label.setToolTip(
            EXTENSION_ZIP + "\n另附同字节 ASCII 副本：" + EXTENSION_ZIP_ALT + "\nChrome 只能加载解压后的目录。"
        )
        zip_copy = make_button("复制 zip 路径", role="ghost", object_name="settingsCopyZipPath",
                               tip="复制离线压缩包路径：" + EXTENSION_ZIP)
        zip_copy.setFixedHeight(24)
        zip_copy.clicked.connect(lambda _=False: self._copy_text(
            EXTENSION_ZIP, "已复制离线压缩包路径：" + EXTENSION_ZIP
        ))
        zip_row.addWidget(zl)
        zip_row.addWidget(self.zip_path_label, 1)
        zip_row.addWidget(zip_copy, 0, Qt.AlignVCenter)
        pv.addLayout(zip_row)
        lay.addWidget(path_box)

        # 支持平台
        support = QWidget(card)
        sv = QVBoxLayout(support)
        sv.setContentsMargins(0, 2, 0, 0)
        sv.setSpacing(5)
        chips_row = QHBoxLayout()
        chips_row.setContentsMargins(0, 0, 0, 0)
        chips_row.setSpacing(6)
        sl = QLabel("支持平台", support)
        sl.setObjectName("settingsExtSupportLabel")
        sl.setFixedWidth(64)
        chips_row.addWidget(sl)
        for label, limited in (
            ("Pixiv", False), ("X / Twitter", False), ("Bilibili", False), ("微博", False),
            ("ArtStation", False), ("米画师", False), ("小红书 · 仅头像", True),
        ):
            chip = QLabel(label, support)
            chip.setObjectName("settingsExtChipLimited" if limited else "settingsExtChip")
            chip.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            chips_row.addWidget(chip)
        chips_row.addStretch(1)
        sv.addLayout(chips_row)
        coverage = QLabel(
            "覆盖软件内置 8 大抓取来源中的 7 个关注采集平台；Gelbooru 没有关注列表，不参与插件采集，"
            "可在「爬虫列表」按标签抓取。",
            support,
        )
        coverage.setObjectName("settingsExtCoverage")
        coverage.setWordWrap(True)
        sv.addWidget(coverage)
        lay.addWidget(support)

        # 小红书限制
        xhs = QFrame(card)
        xhs.setObjectName("settingsXhsNote")
        xhs.setFrameShape(QFrame.NoFrame)
        xhs.setAttribute(Qt.WA_StyledBackground, True)
        xl = QHBoxLayout(xhs)
        xl.setContentsMargins(12, 8, 12, 8)
        xl.setSpacing(10)
        xt = QLabel("小红书限制", xhs)
        xt.setObjectName("settingsXhsTitle")
        xt.setFixedWidth(64)
        xt.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        xb = QLabel(
            "受平台限制，插件只能采集小红书关注记录与头像；加入档案后仅以头像作封面。"
            "关注列表会禁用并跳过小红书的预览更新，批量「更新预览」也会自动排除它——"
            "想展示作品，请改用爬虫或手动添加。",
            xhs,
        )
        xb.setObjectName("settingsXhsText")
        xb.setWordWrap(True)
        xb.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        xl.addWidget(xt, 0, Qt.AlignTop)
        xl.addWidget(xb, 1)
        lay.addWidget(xhs)

        foot = QLabel(
            "安装完成后无需重复加载；插件与本机服务（默认 8788）通信，采集数据只保存在本机。"
            "若浏览器里还没装插件，先按以上步骤加载解压后的扩展目录。",
            card,
        )
        foot.setObjectName("settingsPluginFoot")
        foot.setWordWrap(True)
        lay.addWidget(foot)

    # ---- 5) 关于与服务状态 ----------------------------------------------
    def _build_about_card(self) -> None:
        card, lay, head = self._make_card(
            "settingsAboutCard",
            "关于与服务状态",
            "本机服务、馆藏数据与抓取能力一览；所有写操作仅通过本机接口完成，不会上传云端。",
        )
        self.about_card = card
        self.about_refresh_btn = make_button("刷新状态", role="ghost", object_name="settingsAboutRefresh",
                                              tip="重新读取服务、数据与爬虫状态")
        self.about_refresh_btn.setFixedHeight(28)
        self.about_refresh_btn.setAutoDefault(False)
        self.about_refresh_btn.clicked.connect(lambda _=False: self.refresh(force=True))
        head.addWidget(self.about_refresh_btn, 0, Qt.AlignTop)

        self.about_error = QLabel("", card)
        self.about_error.setObjectName("settingsAboutError")
        self.about_error.setProperty("errLabel", "true")
        self.about_error.setWordWrap(True)
        self.about_error.setVisible(False)
        lay.addWidget(self.about_error)

        host = QWidget(card)
        grid = QGridLayout(host)
        grid.setContentsMargins(0, 2, 0, 0)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(8)
        grid.setColumnMinimumWidth(0, 84)
        grid.setColumnStretch(1, 1)

        def add_row(row: int, label: str, widget: QWidget) -> None:
            lab = QLabel(label, host)
            lab.setProperty("aboutLabel", "true")
            lab.setFixedWidth(84)
            lab.setAlignment(Qt.AlignLeft | Qt.AlignTop)
            lab.setStyleSheet(f"color: {C['muted']}; font-size: 12px; background: transparent;")
            widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            grid.addWidget(lab, row, 0, Qt.AlignTop)
            grid.addWidget(widget, row, 1)

        def value_label(object_name: str, text: str = "—") -> QLabel:
            lab = QLabel(text, host)
            lab.setObjectName(object_name)
            lab.setProperty("aboutValue", "true")
            lab.setWordWrap(True)
            lab.setStyleSheet(f"color: {C['text2']}; font-size: 12px; background: transparent;")
            return lab

        self.about_version = value_label("settingsAboutVersion")
        add_row(0, "版本", self.about_version)

        api_host = QWidget(host)
        api_l = QHBoxLayout(api_host)
        api_l.setContentsMargins(0, 0, 0, 0)
        api_l.setSpacing(8)
        self.about_api = QLabel(str(getattr(self.shell.api, "base_url", "") or "—"), api_host)
        self.about_api.setObjectName("settingsAboutApi")
        self.about_api.setProperty("codeChip", "true")
        self.about_api.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.about_api.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.about_service = QLabel("● 检测中", api_host)
        self.about_service.setObjectName("settingsAboutService")
        self.about_service.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        api_l.addWidget(self.about_api, 0, Qt.AlignVCenter)
        api_l.addWidget(self.about_service, 0, Qt.AlignVCenter)
        api_l.addStretch(1)
        add_row(1, "API 地址", api_host)

        self.about_data = value_label("settingsAboutData")
        add_row(2, "数据统计", self.about_data)
        self.about_auth = value_label("settingsAboutAuth")
        add_row(3, "登录平台", self.about_auth)
        self.about_crawler = value_label("settingsAboutCrawler")
        add_row(4, "爬虫能力", self.about_crawler)
        self.about_capabilities = value_label("settingsAboutCapabilities")
        add_row(5, "运行能力", self.about_capabilities)
        lay.addWidget(host)

    def _render_about(self) -> None:
        if not hasattr(self, "about_version"):
            return
        base_url = str(getattr(self.shell.api, "base_url", "") or "—")
        self.about_api.setText(base_url)
        health = self._health if isinstance(self._health, dict) else None
        health_err = self._health_error
        crawler = self._crawler if isinstance(self._crawler, dict) else None
        crawler_err = self._crawler_error

        # ---- 版本 / 服务 pill ----
        if health:
            ver = str(health.get("version") or "").strip()
            svc = str(health.get("service") or health.get("name") or "").strip()
            if ver and svc:
                self.about_version.setText(f"v{ver} · {svc}")
            elif ver:
                self.about_version.setText(f"v{ver}")
            elif svc:
                self.about_version.setText(svc)
            else:
                self.about_version.setText("服务已连接（未返回版本号）")
            self.about_service.setText("● 服务正常")
            self.about_service.setStyleSheet(
                "color: #8fe0bb; background: #1d332b; border: 1px solid #2b5442; border-radius: 6px;"
                " padding: 1px 8px; font-size: 11px; font-weight: 600;"
            )
            self.about_service.setToolTip("健康检查通过：" + base_url)
        else:
            self.about_version.setText("—（尚未取得服务信息）")
            if health_err:
                self.about_service.setText("● 未连接")
                self.about_service.setStyleSheet(
                    "color: #ffb3b3; background: #3a2225; border: 1px solid #5a3237; border-radius: 6px;"
                    " padding: 1px 8px; font-size: 11px; font-weight: 600;"
                )
                self.about_service.setToolTip("健康检查失败：" + _short(health_err, 180))
            else:
                self.about_service.setText("● 检测中")
                self.about_service.setStyleSheet(
                    f"color: {C['muted']}; background: {C['surface2']}; border: 1px solid {C['border']};"
                    " border-radius: 6px; padding: 1px 8px; font-size: 11px; font-weight: 600;"
                )
                self.about_service.setToolTip("等待健康检查结果")

        # ---- 数据统计 ----
        data = health.get("data") if health else None
        if health:
            if isinstance(data, dict):
                artists = _safe_int(data.get("artists"), 0)
                parts = [f"{fmt_count(artists)} 位画师"]
                works = data.get("works") or data.get("previews")
                if works is not None:
                    parts.append(f"{fmt_count(_safe_int(works, 0))} 个作品")
                generated = _fmt_time(data.get("generated_at") or data.get("updated_at"), seconds=True)
                if generated:
                    parts.append("数据生成于 " + generated)
                warning = str(data.get("warning") or health.get("warning") or "").strip()
                if warning:
                    parts.append("提示：" + warning)
                self.about_data.setText(" · ".join(parts))
            elif health.get("artists") is not None:
                self.about_data.setText(f"{fmt_count(_safe_int(health.get('artists'), 0))} 位画师")
            else:
                self.about_data.setText("—（服务未返回馆藏统计）")
        else:
            self.about_data.setText("—（等待连接本机服务）")

        # ---- 登录平台 ----
        if self._auth_loaded:
            configured = [label for key, label in AUTH_PLATFORMS
                          if bool((self._auth_platforms.get(key) or {}).get("configured"))]
            unconfigured = [label for key, label in AUTH_PLATFORMS
                            if not bool((self._auth_platforms.get(key) or {}).get("configured"))]
            parts = []
            if configured:
                parts.append("已配置：" + "、".join(configured))
            if unconfigured:
                parts.append("未配置：" + "、".join(unconfigured))
            self.about_auth.setText(" · ".join(parts) if parts else "尚未配置任何平台")
            if self._auth_error:
                self.about_auth.setText(self.about_auth.text() + "（刷新登录状态失败：" + _short(self._auth_error, 70) + "）")
        elif self._auth_error:
            self.about_auth.setText("读取失败：" + _short(self._auth_error, 100))
        else:
            self.about_auth.setText("读取中…")

        # ---- 爬虫能力 ----
        if crawler:
            running = bool(crawler.get("running"))
            counts = crawler.get("counts") if isinstance(crawler.get("counts"), dict) else {}
            state = "运行中" if running else "空闲"
            text = (
                f"{state} · 已配置 {fmt_count(_safe_int(counts.get('artists'), 0))} 位画师、"
                f"{fmt_count(_safe_int(counts.get('works'), 0))} 张作品快照"
            )
            current = crawler.get("current")
            if running and isinstance(current, dict) and current.get("name"):
                text += " · 当前：" + _short(str(current.get("name")), 24)
            last_error = str(crawler.get("last_error") or "").strip()
            if last_error:
                text += " · 最近错误：" + _short(last_error, 70)
            self.about_crawler.setText(text)
        elif crawler_err:
            self.about_crawler.setText("读取失败：" + _short(crawler_err, 100))
        else:
            self.about_crawler.setText("读取中…")

        # ---- 运行能力 ----
        if health:
            parts = []
            sync = health.get("sync") if isinstance(health.get("sync"), dict) else None
            eagle = health.get("eagle") if isinstance(health.get("eagle"), dict) else None
            sched = health.get("scheduler") if isinstance(health.get("scheduler"), dict) else None
            if sync is not None:
                parts.append("自动同步脚本可用" if sync.get("script_available") else "自动同步脚本不可用")
            if eagle is not None:
                parts.append("Eagle 写入可用" if eagle.get("script_available") else "Eagle 写入不可用")
            if sched is not None:
                parts.append("调度器运行中" if sched.get("alive") else "调度器未运行")
            self.about_capabilities.setText(" · ".join(parts) if parts else "—（服务未返回能力信息）")
        else:
            self.about_capabilities.setText("—（等待连接本机服务）")

        # ---- 错误提示 ----
        errs = []
        if health_err:
            errs.append("服务状态：" + _short(health_err, 110))
        if crawler_err:
            errs.append("爬虫状态：" + _short(crawler_err, 110))
        if errs:
            self.about_error.setText("读取服务状态失败：" + "；".join(errs))
            self.about_error.setVisible(True)
        else:
            self.about_error.setVisible(False)

    # ---- 复制 / 跳转辅助 --------------------------------------------------
    def _copy_text(self, text: str, ok_message: str) -> None:
        try:
            clipboard = QApplication.clipboard()
            if clipboard is None:
                raise RuntimeError("系统剪贴板不可用")
            clipboard.setText(str(text))
            self._toast(ok_message, "success")
        except Exception as exc:
            self._toast("复制失败：" + _short(_err_text(exc), 80), "error")

    def _open_following(self) -> None:
        try:
            self.shell.goto("following")
        except Exception as exc:
            self._toast("打开关注列表失败：" + _short(_err_text(exc), 120), "error")

    # ------------------------------------------------------------------
    # 数据加载
    # ------------------------------------------------------------------
    def on_show(self) -> None:
        if hasattr(self, "bridge_card"):
            self.bridge_card.start_polling()
        if not self._loaded or (time.monotonic() - self._loaded_at) > 6.0:
            self.refresh(force=False)

    def showEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        super().showEvent(event)
        if hasattr(self, "bridge_card"):
            self.bridge_card.start_polling()

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        if hasattr(self, "bridge_card"):
            self.bridge_card.stop_polling()
        super().hideEvent(event)

    def refresh(self, force: bool = False) -> None:
        if self._loading:
            return
        self._load_seq += 1
        seq = self._load_seq
        self._loading = True
        self._update_header()
        api = self.shell.api

        def work():
            out: dict = {}
            calls = [
                ("settings", getattr(api, "settings", None)),
                ("auth", getattr(api, "crawler_auth", None)),
                ("health", getattr(api, "health", None)),
                ("crawler", getattr(api, "crawler", None)),
            ]
            for name, fn in calls:
                if not callable(fn):
                    out[name] = None
                    out[name + "_err"] = "客户端缺少该接口"
                    continue
                try:
                    out[name] = fn()
                    out[name + "_err"] = ""
                except Exception as exc:  # 单个接口失败不拖垮整页
                    out[name] = None
                    out[name + "_err"] = _err_text(exc)
            return out

        def ok(data):
            self._apply_overview(seq, data if isinstance(data, dict) else {})

        def err(exc):
            msg = _err_text(exc)
            self._apply_overview(seq, {
                "settings": None, "settings_err": msg,
                "auth": None, "auth_err": msg,
                "health": None, "health_err": msg,
                "crawler": None, "crawler_err": msg,
            })

        self.shell.run_async(work, ok, err, owner=self)

    def _apply_overview(self, seq: int, result: dict) -> None:
        if seq != self._load_seq:
            return
        self._loading = False
        self._loaded = True
        self._loaded_at = time.monotonic()
        self._last_loaded_wall = time.strftime("%H:%M:%S")
        self._all_failed_error = ""

        # 1) 同步设置
        settings = result.get("settings")
        settings_err = str(result.get("settings_err") or "")
        if isinstance(settings, dict):
            try:
                self._apply_sync_payload(settings)
            except Exception as exc:
                self._settings_error = _err_text(exc)
                self.sync_error.setText("应用配置失败：" + _short(self._settings_error, 200))
                self.sync_error.setVisible(True)
        else:
            self._settings_error = settings_err or "读取配置失败"
            if isinstance(self._settings, dict):
                self.sync_error.setText(
                    "刷新配置失败：" + _short(self._settings_error, 190)
                    + "　当前显示为上次读取的配置，可点右上角「刷新状态」重试。"
                )
            else:
                self.sync_error.setText(
                    "读取配置失败：" + _short(self._settings_error, 190)
                    + "　当前无法保存，请刷新重试。"
                )
            self.sync_error.setVisible(True)

        # 2) 登录 Cookie
        auth = result.get("auth")
        auth_err = str(result.get("auth_err") or "")
        if isinstance(auth, dict):
            try:
                self._apply_auth_payload(auth)
            except Exception as exc:
                self._auth_error = _err_text(exc)
        else:
            self._auth_error = auth_err or "读取登录状态失败"
        if self._auth_error:
            self.auth_error.setText(
                "读取登录状态失败：" + _short(self._auth_error, 190)
                + "　登录 Cookie 由服务端本机保存；可点右上角「刷新状态」重试。"
            )
            self.auth_error.setVisible(True)
        else:
            self.auth_error.setVisible(False)
        self._update_auth_rows()

        # 3) 健康检查
        health = result.get("health")
        health_err = str(result.get("health_err") or "")
        if isinstance(health, dict):
            self._health = health
            self._health_error = ""
        else:
            self._health = None
            self._health_error = health_err or "读取服务状态失败"

        # 4) 爬虫状态
        crawler = result.get("crawler")
        crawler_err = str(result.get("crawler_err") or "")
        if isinstance(crawler, dict):
            self._crawler = crawler
            self._crawler_error = ""
        else:
            self._crawler = None
            self._crawler_error = crawler_err or "读取爬虫状态失败"

        # 汇总错误 / 全部失败横幅
        all_failed = (
            not isinstance(settings, dict) and not isinstance(auth, dict)
            and not isinstance(health, dict) and not isinstance(crawler, dict)
        )
        if all_failed:
            first = settings_err or auth_err or health_err or crawler_err or "无法连接本地服务"
            self._all_failed_error = first
            base_url = str(getattr(self.shell.api, "base_url", "") or "")
            self.error_banner_text.setText(
                "无法读取设置数据：无法连接本机服务（" + base_url + "）：" + _short(first, 170)
                + "。请确认服务已启动后点「重试」或「刷新状态」。"
            )
            self.error_banner.setVisible(True)
        else:
            self.error_banner.setVisible(False)
            # 部分失败时用 sync_error 再补充整体信息（若 sync 已失败）
            if self._settings_error and not isinstance(settings, dict):
                pass

        self._update_scheduler_pill()
        self._render_about()
        self._update_header()

    def _touch_updated(self) -> None:
        self._last_loaded_wall = time.strftime("%H:%M:%S")
        self._update_header()

    def _update_header(self) -> None:
        if not hasattr(self, "updated_label"):
            return
        if self._loading and not self._loaded:
            text = "正在读取服务状态…"
        elif self._loading:
            text = "正在刷新…"
        elif self._all_failed_error:
            text = "刷新失败 · 无法连接本机服务"
        elif self._last_loaded_wall:
            text = "最后刷新 " + self._last_loaded_wall
        else:
            text = "尚未加载"
        self.updated_label.setText(text)
        busy = bool(self._loading)
        if hasattr(self, "reload_btn"):
            self.reload_btn.setEnabled(not busy)
        if hasattr(self, "about_refresh_btn"):
            self.about_refresh_btn.setEnabled(not busy)

    def _toast(self, text: str, kind: str = "info") -> None:
        try:
            self.shell.toast(str(text), kind)
        except Exception:
            pass

    # 测试/调试便捷访问
    def auth_input(self, key: str) -> QLineEdit | None:
        w = self._auth_widgets.get(key)
        return w["input"] if w else None


__all__ = [
    "SettingsPage", "EXTENSION_DIR", "EXTENSION_ZIP", "AUTH_PLATFORMS",
    "DEFAULT_INTERVAL_OPTIONS",
]
