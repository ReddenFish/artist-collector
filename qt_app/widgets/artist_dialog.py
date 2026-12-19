"""画师详情弹窗（Qt 原生三栏）。

左栏：档案摘要（头像/名称/平台/标签/收藏置顶/文件夹/简介/链接/代表作）+ 固定底部操作；
中栏：完整作品网格（懒加载图片、点击查看大图）；
右栏：爬虫目标（保存并开始抓取 / 访问）、Eagle 文件夹关联。

所有网络请求走后台线程 + 主线程回调；真实数据写操作仅在用户点击后触发。
"""
from __future__ import annotations

import time
from string import Template
from typing import Any, Callable, Optional

from PyQt5.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt, QTimer, pyqtSignal, pyqtSlot
from PyQt5.QtGui import QColor, QFont, QKeySequence
from PyQt5.QtWidgets import (
    QApplication, QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QMenu, QMessageBox, QPushButton, QScrollArea, QSizePolicy,
    QVBoxLayout, QWidget, QWidgetItem,
)

from ..api import ApiError
from ..theme import C, app_font
from .common import FlowLayout, clear_layout, fmt_count, hline, make_button, toast as common_toast
from .eagle_folder_picker import EagleFolderPicker, NO_LINK_TEXT
from .detail_parts import (
    ArrowComboBox, AsyncThumb, CRAWLER_PLATFORMS, ElidedLabel, MAIN_TAG_LABELS, PLATFORM_LABELS,
    SOURCE_LABELS, TARGET_HINTS, TARGET_PLACEHOLDERS, main_tag_label,
    normalize_target, platform_label, short_date, source_label, target_error,
    target_url,
)

class _AsyncRelay(QObject):
    """无 shell 时把后台线程结果安全投递回主线程（避免从工作线程启动 QTimer）。"""

    _done = pyqtSignal(object, object)

    def __init__(self, parent, on_ok, on_err):
        super().__init__(parent)
        self._on_ok = on_ok
        self._on_err = on_err
        self._done.connect(self._deliver)

    @pyqtSlot(object, object)
    def _deliver(self, result, exc) -> None:
        try:
            if exc is not None:
                self._on_err(exc)
            else:
                self._on_ok(result)
        finally:
            self.deleteLater()


# ---------------------------------------------------------------------------
# 样式（只影响弹窗及其子控件）
# ---------------------------------------------------------------------------
_STYLE_TMPL = Template("""
QDialog#artistDetailDialog { background: $bg; }
QFrame#dtTopBar { background: $bg_soft; border-bottom: 1px solid $border_soft; }
QPushButton#dtBackBtn {
    background: $surface2; color: $text; border: 1px solid $border;
    border-radius: 8px; padding: 7px 12px; font-weight: 600; font-size: 12.5px;
}
QPushButton#dtBackBtn:hover { background: $card_hover; border-color: #3a414b; }
QPushButton#dtBackBtn:pressed { background: $card; }
QLabel#dtTopName { background: transparent; }
QLabel#dtPlatformChip {
    background: $surface2; color: $text2; border: 1px solid $border;
    border-radius: 10px; padding: 3px 10px; font-size: 11.5px; font-weight: 600;
}
QLabel#dtIdLabel { color: $dim; font-size: 11px; }

QFrame#dtLeftColumn, QFrame#dtMidColumn, QFrame#dtRightColumn {
    background: $surface; border: 1px solid $border_soft; border-radius: 14px;
}
QWidget#dtScrollContent { background: transparent; }
QWidget#dtLeftFooter {
    background: $surface; border-top: 1px solid $border_soft;
    border-bottom-left-radius: 13px; border-bottom-right-radius: 13px;
}
QWidget#dtMidHead, QWidget#dtRightHead, QWidget#dtRightRow, QWidget#dtLeftBlock { background: transparent; }
QWidget#dtWorkGrid { background: transparent; }

QLabel#dtProfileName { color: $text; font-size: 19px; font-weight: 700; background: transparent; }
QLabel#dtBio { color: $text2; font-size: 12.5px; background: transparent; }
QLabel#dtEmptyLine { color: $dim; font-size: 12px; background: transparent; }
QLabel#dtFolderHint, QLabel#dtTargetHint { background: transparent; }
QWidget#dtLeftReps, QWidget#dtLeftRow { background: transparent; }

QLabel[dtRole="section"] { color: $muted; font-size: 11.5px; font-weight: 600; background: transparent; }
QLabel[dtRole="hint"] { color: $muted; font-size: 11.5px; background: transparent; }
QLabel[dtRole="fieldError"] { color: $red; font-size: 11px; background: transparent; }
QLabel[dtRole="fieldLabel"] { color: $text2; font-size: 12px; font-weight: 600; background: transparent; }

QLabel[dtTone="muted"] { color: $muted; }
QLabel[dtTone="dim"] { color: $dim; }
QLabel[dtTone="error"] { color: $red; }
QLabel[dtTone="warn"] { color: $orange; }
QLabel[dtTone="ok"] { color: $green; }
QLabel[dtTone="accent"] { color: $accent; }
QLabel[dtTone="linked"] { color: $gold; font-weight: 600; }

QLabel#dtSectionHeading { color: $text; font-size: 13px; font-weight: 700; background: transparent; }
QLabel#dtMidTitle, QLabel#dtRightTitle { color: $text; font-size: 15px; font-weight: 700; background: transparent; }
QLabel#dtMidSub, QLabel#dtRightSub { color: $muted; font-size: 11.5px; background: transparent; }
QLabel#dtMidCount {
    background: $surface2; color: $text2; border: 1px solid $border_soft;
    border-radius: 9px; padding: 2px 9px; font-size: 11.5px; font-weight: 600;
}

QLabel#dtMainTag {
    background: $gold_soft; color: $gold; border: 1px solid #5b4a28;
    border-radius: 10px; padding: 3px 9px; font-size: 11.5px; font-weight: 600;
}
QLabel#dtSubTag {
    background: $accent_soft; color: #9fc4ff; border: 1px solid $accent_line;
    border-radius: 10px; padding: 3px 9px; font-size: 11.5px; font-weight: 500;
}
QLabel#dtSubTagEmpty { color: $dim; font-size: 11.5px; background: transparent; }
QLabel#dtSubTagLabel { color: $muted; font-size: 11px; background: transparent; }
QLabel#dtCrawlStatus { color: $muted; font-size: 11.5px; background: transparent; }
QLabel#dtRunningBadge {
    background: $accent_soft; color: $accent; border: 1px solid $accent_line;
    border-radius: 9px; padding: 3px 9px; font-size: 11px; font-weight: 600;
}
QLabel#dtEaglePath { color: $muted; font-size: 11.5px; background: transparent; }
QLabel#dtEagleDirtyHint { color: $orange; font-size: 11px; background: transparent; }
QLabel#dtFieldError { color: $red; font-size: 11px; background: transparent; }

QPushButton[dtRole="toggle"] {
    background: $surface2; color: $text2; border: 1px solid $border;
    border-radius: 8px; padding: 6px 8px; font-weight: 500; font-size: 12px;
}
QPushButton[dtRole="toggle"]:hover { background: $card_hover; color: $text; border-color: #3a414b; }
QPushButton[dtRole="toggle"]:checked {
    background: $gold_soft; color: $gold; border: 1px solid #5b4a28; font-weight: 600;
}
QPushButton[dtRole="toggle"]:checked:hover { background: #463a24; }
QPushButton[dtRole="toggle"]:disabled { color: $dim; background: $surface; border-color: $border_soft; }

QPushButton#dtBioToggle {
    background: transparent; border: none; color: #8cbcff; padding: 2px 0; text-align: left;
    font-size: 11.5px; font-weight: 500;
}
QPushButton#dtBioToggle:hover { color: #a8d2ff; }

QPushButton#dtLinkButton {
    background: transparent; color: #8cbcff; border: 1px solid transparent;
    border-radius: 6px; padding: 5px 6px; text-align: left; font-size: 12.5px; font-weight: 500;
}
QPushButton#dtLinkButton:hover { background: $surface2; color: $accent_hover; }

QPushButton#dtRefreshInfoBtn {
    background: $surface2; color: $text; border: 1px solid $border;
    border-radius: 8px; padding: 8px 10px; font-weight: 600; font-size: 12.5px;
}
QPushButton#dtRefreshInfoBtn:hover { background: $card_hover; border-color: #3a414b; }
QPushButton#dtRefreshInfoBtn:disabled { color: $dim; background: $surface; border-color: $border_soft; }
QPushButton#dtRemoveCrawlerBtn {
    background: transparent; color: $orange; border: 1px solid #5a4528;
    border-radius: 8px; padding: 7px 8px; font-weight: 500; font-size: 12px;
}
QPushButton#dtRemoveCrawlerBtn:hover { background: #3a2f1c; border-color: $orange; }
QPushButton#dtRemoveCrawlerBtn:disabled { color: $dim; border-color: $border_soft; background: transparent; }
QPushButton#dtDeleteArtistBtn {
    background: $red_soft; color: #ff9a9a; border: 1px solid #5a3237;
    border-radius: 8px; padding: 7px 8px; font-weight: 600; font-size: 12px;
}
QPushButton#dtDeleteArtistBtn:hover { background: #4a2a2e; color: #ffb8b8; border-color: $red; }
QPushButton#dtDeleteArtistBtn:disabled { background: transparent; color: $dim; border-color: $border_soft; }

QFrame#dtMiniCard { background: $card; border: 1px solid $border_soft; border-radius: 10px; }
QFrame#dtMiniCard:hover { background: $card_hover; border-color: $accent_line; }
QFrame#dtWorkCard { background: $card; border: 1px solid $border_soft; border-radius: 12px; }
QFrame#dtWorkCard:hover { background: $card_hover; border-color: $accent_line; }
QLabel#dtWorkMeta { color: $muted; font-size: 11px; background: transparent; }

QWidget#dtStateWidget, QWidget#dtEmptyWidget { background: transparent; }
QLabel#dtStateTitle, QLabel#dtEmptyTitle { color: $text; font-size: 15px; font-weight: 600; background: transparent; }
QLabel#dtStateText, QLabel#dtEmptyText { color: $muted; font-size: 12.5px; background: transparent; }

QLineEdit#dtTargetEdit {
    background: $bg_soft; color: $text; border: 1px solid $border; border-radius: 8px;
    padding: 6px 9px; font-size: 12px;
}
QLineEdit#dtTargetEdit:hover { border-color: #3a414b; }
QLineEdit#dtTargetEdit:focus { border: 1px solid $accent; background: $card; }
QLineEdit#dtTargetEdit:disabled { background: $surface; color: $dim; border-color: $border_soft; }
QPushButton#dtOpenTargetBtn {
    background: $surface2; color: $text2; border: 1px solid $border;
    border-radius: 8px; padding: 7px 0; font-size: 11.5px; font-weight: 500;
}
QPushButton#dtOpenTargetBtn:hover { background: $card_hover; color: $accent_hover; border-color: $accent_line; }
QPushButton#dtOpenTargetBtn:disabled { color: $dim; background: $surface; border-color: $border_soft; }
QPushButton#dtPlatformCrawlBtn {
    background: $surface2; color: $text2; border: 1px solid $border;
    border-radius: 8px; padding: 0; font-size: 11.5px; font-weight: 600;
}
QPushButton#dtPlatformCrawlBtn:hover { background: $card_hover; color: $accent_hover; border-color: $accent_line; }
QPushButton#dtPlatformCrawlBtn:disabled { color: $dim; background: $surface; border-color: $border_soft; }
QLabel#dtTargetError { color: $red; font-size: 11px; background: transparent; padding-left: 2px; }

QLineEdit#dtEagleSearch {
    background: $bg_soft; color: $text; border: 1px solid $border; border-radius: 8px;
    padding: 6px 8px; font-size: 12px; selection-background-color: $accent_soft;
}
QLineEdit#dtEagleSearch:hover { border-color: #3a414b; }
QLineEdit#dtEagleSearch:focus { border-color: $accent; background: $card; }
QLineEdit#dtEagleSearch:disabled { background: $surface; color: $dim; border-color: $border_soft; }
QToolButton#dtEaglePickerBtn {
    background: $surface2; color: $text2; border: 1px solid $border; border-radius: 8px;
    font-size: 13px; font-weight: 600; padding: 0;
}
QToolButton#dtEaglePickerBtn:hover { background: $card_hover; color: $text; }
QToolButton#dtEaglePickerBtn:disabled { color: $dim; background: $surface; border-color: $border_soft; }
QLabel#dtEaglePickCurrent { color: $muted; font-size: 10.5px; background: transparent; }

QComboBox#dtFolderCombo, QComboBox#dtEagleCombo {
    background: $bg_soft; color: $text; border: 1px solid $border; border-radius: 8px;
    padding: 6px 26px 6px 9px; font-size: 12.5px; min-height: 20px;
}
QComboBox#dtFolderCombo:hover, QComboBox#dtEagleCombo:hover { border-color: #3a414b; }
QComboBox#dtFolderCombo:focus, QComboBox#dtEagleCombo:focus { border-color: $accent; }
QComboBox#dtFolderCombo:disabled, QComboBox#dtEagleCombo:disabled {
    color: $dim; background: $surface; border-color: $border_soft;
}
QComboBox#dtFolderCombo::drop-down, QComboBox#dtEagleCombo::drop-down { border: none; width: 24px; }
QComboBox#dtFolderCombo QAbstractItemView, QComboBox#dtEagleCombo QAbstractItemView {
    background: $card; color: $text; border: 1px solid $border; outline: 0;
    selection-background-color: $accent_soft; selection-color: $text;
}

QPushButton#dtEagleReloadBtn {
    background: $surface2; color: $text2; border: 1px solid $border;
    border-radius: 8px; font-size: 13px; padding: 0;
}
QPushButton#dtEagleReloadBtn:hover { background: $card_hover; color: $text; }
QPushButton#dtEagleReloadBtn:disabled { color: $dim; background: $surface; border-color: $border_soft; }
QPushButton#dtEagleSaveBtn {
    background: $accent; color: #ffffff; border: 1px solid $accent;
    border-radius: 8px; padding: 8px 10px; font-weight: 700; font-size: 12.5px;
}
QPushButton#dtEagleSaveBtn:hover { background: $accent_hover; border-color: $accent_hover; }
QPushButton#dtEagleSaveBtn:disabled {
    background: $surface2; color: $dim; border-color: $border_soft; font-weight: 500;
}
QPushButton#dtEagleUnlinkBtn {
    background: transparent; color: $text2; border: 1px solid $border;
    border-radius: 8px; padding: 8px 10px; font-weight: 500; font-size: 12.5px;
}
QPushButton#dtEagleUnlinkBtn:hover { background: $surface2; color: $text; }
QPushButton#dtEagleUnlinkBtn:disabled { color: $dim; background: transparent; border-color: $border_soft; }

QPushButton#dtStartCrawlBtn {
    background: $accent; color: #ffffff; border: 1px solid $accent;
    border-radius: 9px; padding: 10px 12px; font-weight: 700; font-size: 13px;
}
QPushButton#dtStartCrawlBtn:hover { background: $accent_hover; border-color: $accent_hover; }
QPushButton#dtStartCrawlBtn:pressed { background: #3f8fe8; }
QPushButton#dtStartCrawlBtn:disabled {
    background: $surface2; color: $dim; border-color: $border_soft; font-weight: 500;
}
QPushButton#dtRetryBtn {
    background: $surface2; color: $text; border: 1px solid $border;
    border-radius: 8px; padding: 8px 18px; font-weight: 600; font-size: 12.5px;
}
QPushButton#dtRetryBtn:hover { background: $card_hover; border-color: #3a414b; }

/* ---- 分类与二级标签编辑（仅插画师详情的左栏） ---- */
QLabel#dtTaxSectionHint { color: $muted; font-size: 11.5px; background: transparent; }
QLabel#dtTaxRowLabel { color: $text2; font-size: 12px; font-weight: 600; background: transparent; }
QLabel#dtTaxScopeHint { color: $text2; font-size: 11.5px; background: transparent; }
QLabel#dtTaxScopeHint[kind="warn"] {
    color: $gold; background: $gold_soft; border: 1px solid #5b4a28; border-radius: 8px;
    padding: 7px 9px;
}
QLabel#dtTaxGroupLabel { color: $text2; font-size: 11.5px; font-weight: 600; background: transparent; }
QLabel#dtTaxGroupCount { color: $dim; font-size: 11px; background: transparent; }
QLabel#dtTaxSelectedLabel { color: $muted; font-size: 11.5px; background: transparent; }
QLabel#dtTaxCustomHint { color: $dim; font-size: 11px; background: transparent; }
QLabel#dtTaxErrorLabel {
    color: #ffc0c0; background: $red_soft; border: 1px solid #5a3237;
    border-radius: 8px; padding: 7px 9px; font-size: 11.5px;
}
QLabel#dtTaxSaveHint { color: $dim; font-size: 11px; background: transparent; }
QComboBox#dtTaxMainCombo {
    background: $bg_soft; color: $text; border: 1px solid $border; border-radius: 8px;
    padding: 6px 26px 6px 9px; font-size: 12.5px; min-height: 20px;
}
QComboBox#dtTaxMainCombo:hover { border-color: #3a414b; }
QComboBox#dtTaxMainCombo:focus { border-color: $accent; }
QComboBox#dtTaxMainCombo:disabled { color: $dim; background: $surface; border-color: $border_soft; }
QComboBox#dtTaxMainCombo::drop-down { border: none; width: 24px; }
QComboBox#dtTaxMainCombo QAbstractItemView {
    background: $card; color: $text; border: 1px solid $border; outline: 0;
    selection-background-color: $accent_soft; selection-color: $text;
}
QPushButton#dtTaxChip {
    background: $surface2; color: $text2; border: 1px solid $border;
    border-radius: 13px; padding: 5px 10px; font-size: 11.5px; min-height: 16px;
}
QPushButton#dtTaxChip:hover { border-color: $accent_line; color: $text; }
QPushButton#dtTaxChip:focus { border: 1px solid $accent; }
QPushButton#dtTaxChip:checked {
    background: $accent_soft; color: #d7e7ff; border: 1px solid $accent; font-weight: 600;
}
QPushButton#dtTaxChip:disabled { color: $dim; background: $surface; border-color: $border_soft; }
QLineEdit#dtTaxCustomEdit {
    background: $bg_soft; color: $text; border: 1px solid $border; border-radius: 8px;
    padding: 6px 9px; font-size: 12px; min-height: 18px;
    selection-background-color: $accent_soft; selection-color: $text;
}
QLineEdit#dtTaxCustomEdit:hover { border-color: #3a414b; }
QLineEdit#dtTaxCustomEdit:focus { border-color: $accent; background: $card; }
QLineEdit#dtTaxCustomEdit:disabled { color: $dim; background: $surface; border-color: $border_soft; }
QPushButton#dtTaxAddCustomBtn {
    background: $surface2; color: $text2; border: 1px solid $border; border-radius: 8px;
    padding: 6px 9px; font-size: 11.5px; font-weight: 600;
}
QPushButton#dtTaxAddCustomBtn:hover { background: $card_hover; border-color: #3a414b; color: $text; }
QPushButton#dtTaxAddCustomBtn:disabled { color: $dim; background: $surface; border-color: $border_soft; }
QPushButton#dtTaxSaveBtn {
    background: $accent; color: #ffffff; border: 1px solid $accent;
    border-radius: 8px; padding: 7px 12px; font-weight: 700; font-size: 12px;
}
QPushButton#dtTaxSaveBtn:hover { background: $accent_hover; border-color: $accent_hover; }
QPushButton#dtTaxSaveBtn:disabled {
    background: $surface2; color: $dim; border-color: $border_soft; font-weight: 500;
}
QPushButton#dtTaxDiscardBtn {
    background: transparent; color: $text2; border: 1px solid $border;
    border-radius: 8px; padding: 7px 10px; font-size: 12px; font-weight: 500;
}
QPushButton#dtTaxDiscardBtn:hover { background: $surface2; color: $text; }
QPushButton#dtTaxDiscardBtn:disabled { color: $dim; background: transparent; border-color: $border_soft; }
QPushButton#dtTaxReloadBtn {
    background: transparent; color: #8cbcff; border: none; padding: 2px 0;
    font-size: 11.5px; font-weight: 500; text-align: left;
}
QPushButton#dtTaxReloadBtn:hover { color: #a8d2ff; }
""")


def _qss() -> str:
    return _STYLE_TMPL.substitute(C)


def _plain_label(text: str = "", object_name: str = "", wrap: bool = True, selectable: bool = False) -> QLabel:
    lab = QLabel(str(text or ""))
    if object_name:
        lab.setObjectName(object_name)
    lab.setTextFormat(Qt.PlainText)
    lab.setWordWrap(bool(wrap))
    if wrap:
        lab.setMinimumWidth(0)
        lab.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    else:
        lab.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
    if selectable:
        lab.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
    return lab


def _flow_add(flow: FlowLayout, widget: QWidget) -> None:
    """FlowLayout 只提供 QLayout.addItem；补齐父级设置与 QWidgetItem 包装。"""
    parent = flow.parentWidget()
    if parent is not None and widget.parentWidget() is not parent:
        widget.setParent(parent)
    flow.addItem(QWidgetItem(widget))


def _tone(label: QLabel, tone: str) -> None:
    if label is None:
        return
    label.setProperty("dtTone", str(tone or "muted"))
    st = label.style()
    if st is not None:
        st.unpolish(label)
        st.polish(label)
    label.update()


_TONE_MAP = {
    "success": "ok", "ok": "ok", "error": "error", "danger": "error",
    "warn": "warn", "warning": "warn", "info": "muted", "muted": "muted",
    "accent": "accent", "gold": "linked",
}


def _error_text(exc: BaseException) -> str:
    msg = getattr(exc, "message", "") or str(exc) or "发生未知错误"
    return str(msg).strip()


def _to_int(value: Any) -> int:
    try:
        if isinstance(value, bool):
            return 0
        if value is None or value == "":
            return 0
        return int(float(str(value).replace(",", "")))
    except Exception:
        return 0


def _clean_tags(value: Any) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    if isinstance(value, str):
        items = [value]
    elif isinstance(value, (list, tuple)):
        items = list(value)
    else:
        items = []
    for item in items:
        if not isinstance(item, str):
            continue
        s = " ".join(item.split()).strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


MAX_SUB_TAGS = 10
MAX_CUSTOM_TAG_LEN = 16


def _tax_key(value: Any) -> str:
    return " ".join(str(value or "").split()).strip().casefold()


def _tax_label(value: Any) -> str:
    return " ".join(str(value or "").split()).strip()


def _tax_keys(values: Any) -> list[str]:
    return [_tax_key(v) for v in _clean_tags(values)]


def _tax_main(value: Any) -> str:
    """把主分类规范到后端 canonical key；仅用于显示与 PATCH。"""
    raw = _tax_label(value) or "未分类"
    if raw in MAIN_TAG_LABELS:
        return raw
    key = raw.casefold()
    for canon, label in MAIN_TAG_LABELS.items():
        if key == canon.casefold() or key == str(label).casefold():
            return canon
    return raw


def _collect_links(artist: dict) -> list[tuple[str, str]]:
    links: list[tuple[str, str]] = []
    seen: set[str] = set()

    def add(label: Any, url: Any) -> None:
        u = str(url or "").strip()
        if not u:
            return
        low = u.lower()
        if not (low.startswith("http://") or low.startswith("https://")):
            return
        if len(u) > 2000 or u in seen:
            return
        seen.add(u)
        name = str(label or "").strip() or _host_of(u)
        links.append((name[:60], u))

    socials = artist.get("social_links")
    if isinstance(socials, list):
        for item in socials:
            if isinstance(item, dict):
                add(item.get("label") or item.get("name") or item.get("title"), item.get("url"))
            elif isinstance(item, str):
                add("", item)
    customs = artist.get("custom_links")
    if isinstance(customs, list):
        for item in customs:
            if isinstance(item, dict):
                add(item.get("label") or item.get("name") or item.get("title"), item.get("url"))
            elif isinstance(item, str):
                add("", item)
    if not links:
        add("来源主页", artist.get("profile_url"))
    return links[:12]


def _host_of(url: str) -> str:
    try:
        from urllib.parse import urlsplit
        host = (urlsplit(url).hostname or "").strip()
        return host[4:] if host.startswith("www.") else (host or url)
    except Exception:
        return url


def _fmt_likes(value: Any) -> str:
    n = _to_int(value)
    return "♥ " + fmt_count(n) if n > 0 else ""


# ---------------------------------------------------------------------------
# 作品卡片 / 懒加载网格 / 代表作小卡
# ---------------------------------------------------------------------------
class MiniWorkCard(QFrame):
    """左栏「代表作」小卡：缩略图 + 单行标题，点击查看大图。"""

    def __init__(self, store, work: dict, index: int, on_open: Callable[[int], None],
                 width: int, parent=None):
        super().__init__(parent)
        self._store = store
        self._work = work if isinstance(work, dict) else {}
        self._index = int(index)
        self._on_open = on_open
        self._loaded = False
        self._w = max(104, int(width))
        self.setObjectName("dtMiniCard")
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover, True)

        title = str(self._work.get("title") or "").strip() or "未命名作品"
        self.setToolTip(title)
        self.setAccessibleName("代表作：" + title)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(5, 5, 5, 5)
        lay.setSpacing(4)
        inner = self._w - 10
        ih = max(40, int(round(inner * 0.66)))
        self._ih = ih
        self.thumb = AsyncThumb(self, kind="image", radius=8)
        self.thumb.set_placeholder(self._store, inner, ih, "image", res_w=inner * 2, res_h=ih * 2)
        lay.addWidget(self.thumb)
        self.title_label = ElidedLabel(title, parent=self, color=C["text2"])
        self.title_label.setFont(app_font(9.0))
        self.title_label.setFixedHeight(20)
        lay.addWidget(self.title_label)
        self.setFixedSize(self._w, 5 + ih + 4 + 20 + 5)

    def load_image(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        ref = str(self._work.get("image") or self._work.get("thumb") or "").strip()
        if ref and self._store is not None:
            self.thumb.load(self._store, ref)

    def mouseReleaseEvent(self, ev) -> None:
        if ev.button() == Qt.LeftButton and self.rect().contains(ev.pos()):
            try:
                self._on_open(self._index)
            except Exception:
                pass
        super().mouseReleaseEvent(ev)


class WorkCard(QFrame):
    """中栏作品卡片：固定列宽、图片区域约 4:3、标题单行省略、来源/日期/点赞元信息。"""

    PAD = 7

    def __init__(self, store, work: dict, index: int, on_open: Callable[[int], None], parent=None):
        super().__init__(parent)
        self._store = store
        self._work = work if isinstance(work, dict) else {}
        self._index = int(index)
        self._on_open = on_open
        self._loaded = False
        self._thumb_ready = False
        self._w = 0
        self._ih = 100
        self._image_ref = str(self._work.get("image") or self._work.get("thumb") or "").strip()
        self.setObjectName("dtWorkCard")
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover, True)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

        title = str(self._work.get("title") or "").strip() or "未命名作品"
        self.setToolTip(title)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(self.PAD, self.PAD, self.PAD, self.PAD + 1)
        lay.setSpacing(0)
        self.thumb = AsyncThumb(self, kind="image", radius=10)
        lay.addWidget(self.thumb)
        lay.addSpacing(6)
        self.title_label = ElidedLabel(title, parent=self, color=C["text"])
        self.title_label.setFont(app_font(9.5, QFont.Medium))
        self.title_label.setFixedHeight(21)
        lay.addWidget(self.title_label)
        lay.addSpacing(3)
        footer = QWidget(self)
        footer.setObjectName("dtLeftBlock")
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(4)
        src = source_label(self._work.get("source")) or "作品"
        date = short_date(self._work.get("date") or self._work.get("created_at"))
        meta = src + (" · " + date if date else "")
        self.meta_label = _plain_label(meta, "dtWorkMeta", wrap=False)
        self.meta_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        fl.addWidget(self.meta_label, 1)
        likes = self._work.get("likes")
        if likes is None:
            likes = self._work.get("bookmarks")
        like_txt = _fmt_likes(likes)
        self.like_label = _plain_label(like_txt, "dtWorkMeta", wrap=False)
        self.like_label.setVisible(bool(like_txt))
        self.like_label.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        fl.addWidget(self.like_label, 0, Qt.AlignRight)
        lay.addWidget(footer)
        self.setAccessibleName("作品：" + title)
        self.set_card_width(200)

    def set_card_width(self, width: int) -> None:
        w = max(120, int(width))
        inner = max(60, w - 2 * self.PAD)
        ih = max(54, int(round(inner * 0.76)))
        if self._thumb_ready and w == self._w and ih == self._ih:
            return
        self._w = w
        self._ih = ih
        if not self._thumb_ready:
            self._thumb_ready = True
            rw = 360
            rh = max(1, int(round(rw * 0.76)))
            self.thumb.set_placeholder(self._store, inner, ih, "image", res_w=rw, res_h=rh)
        else:
            self.thumb.resize_display(inner, ih)
        self.setFixedWidth(w)
        self.updateGeometry()

    def load_image(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        if self._image_ref and self._store is not None:
            self.thumb.load(self._store, self._image_ref)

    def mouseReleaseEvent(self, ev) -> None:
        if ev.button() == Qt.LeftButton and self.rect().contains(ev.pos()):
            try:
                self._on_open(self._index)
            except Exception:
                pass
        super().mouseReleaseEvent(ev)


class WorkGrid(QWidget):
    """FlowLayout 包装的作品网格；按宽度算列宽，并只加载视口附近的图片。"""

    GAP = 12
    MIN_W = 176
    MAX_COLS = 5

    def __init__(self, store, works: list[dict], on_open: Callable[[int], None],
                 visible_band: Callable[[], tuple], parent=None):
        super().__init__(parent)
        self._store = store
        self._on_open = on_open
        self._visible_band = visible_band
        self.setObjectName("dtWorkGrid")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self._flow = FlowLayout(self, margin=0, hspacing=self.GAP, vspacing=self.GAP)
        self._cards: list[WorkCard] = []
        for i, w in enumerate(works):
            card = WorkCard(store, w if isinstance(w, dict) else {}, i, on_open, self)
            self._cards.append(card)
            self._flow.addItem(QWidgetItem(card))
        self._loading_all = False

    def hasHeightForWidth(self) -> bool:
        return True

    def sizeHint(self) -> QSize:
        w = self.width() if self.width() > 10 else 600
        return QSize(w, max(1, self._flow.heightForWidth(w)))

    def minimumSizeHint(self) -> QSize:
        return QSize(10, 10)

    def _cols_for(self, width: int) -> int:
        return max(1, min(self.MAX_COLS, (width + self.GAP) // (self.MIN_W + self.GAP)))

    def _relayout(self) -> None:
        width = self.width()
        if width <= 10 or not self._cards:
            return
        # FlowLayout 以 QRect.right()（width-1）判断换行，按精确宽度算列宽会在
        # 刚好占满一行时因 1px 误差提前换行；这里预留 1px。
        avail = max(1, width - 1)
        cols = self._cols_for(avail)
        cw = max(120, (avail - self.GAP * (cols - 1)) // cols)
        for card in self._cards:
            card.set_card_width(cw)
        self._flow.invalidate()
        self._flow.setGeometry(self.rect())
        self.updateGeometry()

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        self._relayout()
        QTimer.singleShot(0, self.load_visible)

    def showEvent(self, ev) -> None:
        super().showEvent(ev)
        self._relayout()
        QTimer.singleShot(0, self.load_visible)

    def load_visible(self) -> None:
        if not self._cards:
            return
        try:
            top, height = self._visible_band()
        except Exception:
            top, height = 0, 800
        try:
            top = int(top or 0)
            height = int(height or 0) or 800
        except Exception:
            top, height = 0, 800
        y0 = self.y()
        margin = 360
        for card in self._cards:
            y = y0 + card.y()
            if y + card.height() >= top - margin and y <= top + height + margin:
                card.load_image()

    def load_all(self) -> None:
        self._loading_all = True
        for card in self._cards:
            card.load_image()


# ---------------------------------------------------------------------------
# 画师详情弹窗
# ---------------------------------------------------------------------------
class ArtistDetailDialog(QDialog):
    changed = pyqtSignal()

    MIN_W = 960
    MIN_H = 640
    POLL_MS = 2500
    COMPACT_BELOW = 1180

    def __init__(self, api_or_shell, artist_id: str = "", artist: Optional[dict] = None,
                 shell=None, images=None, data_dir=None, parent=None):
        super().__init__(parent)
        first = api_or_shell
        # MainWindow.show_artist 以 ArtistDetailDialog(self, artist_id, artist=artist) 构造：
        # 第一个参数是主窗口（含 .api/.run_async/.images/.data_dir），不是 ApiClient。
        if (first is not None and not hasattr(first, "artist")
                and hasattr(first, "api") and hasattr(first, "run_async")):
            if shell is None:
                shell = first
            api = getattr(first, "api", None)
            if images is None:
                images = getattr(first, "images", None)
            if data_dir is None:
                data_dir = getattr(first, "data_dir", None)
        else:
            api = first
            if api is None and shell is not None:
                api = getattr(shell, "api", None)
        self.api = api
        self.artist_id = str(artist_id or "").strip()
        self.shell = shell
        self.images = images
        if self.images is None and self.api is not None:
            try:
                from ..images import ImageStore
                self.images = ImageStore(self.api, data_dir, parent=self)
            except Exception:
                self.images = None
        self.data_dir = data_dir
        self.artist: dict = dict(artist) if isinstance(artist, dict) else {}
        if not self.artist:
            self.artist = {"id": self.artist_id, "name": "画师详情"}

        # ---- 运行状态 ----
        self._closed = False
        self._busy: set[str] = set()
        self._detail_loading = False
        self._detail_loaded = False
        self._detail_error = ""
        self._detail_seq = 0
        self._works: list[dict] = []
        self.detail: dict = {}
        self._bio_expanded = False
        self._bio_label = None
        self._bio_full_text = ""
        self._mini_cards: list[MiniWorkCard] = []
        self._rep_works: list[dict] = self._extract_reps(self.artist)
        self._left_reps_cards: list[MiniWorkCard] = []
        self._work_grid: Optional[WorkGrid] = None
        self._flag_buttons: dict[str, QPushButton] = {}

        self._folders: list[dict] = []
        self._folders_loading = True
        self._folders_error = ""
        self._folders_loaded = False
        self._folders_populating = False

        self._eagle_folders: list[dict] = []
        self._eagle_state = "loading"  # loading | ready | error
        self._eagle_error = ""
        self._eagle_folder_id = str(self.artist.get("eagle_folder_id") or "").strip()
        self._eagle_dirty = False
        self._eagle_populating = False
        self._eagle_unlink_pending = False
        self._eagle_seq = 0

        self._crawler_state: dict = {}
        self._crawler_running = False
        self._platform_busy: set[str] = set()
        self._crawler_notice: Optional[tuple[str, str]] = None
        self._poll_inflight = False
        self._target_rows: dict[str, dict] = {}
        self._target_errors: dict[str, str] = {}
        self._extra_targets: dict[str, list[str]] = {}
        self._targets_dirty = False
        self._targets_populating = False
        self._pixiv_autofill_done = False

        # ---- 主分类 / 二级分类编辑（独立于 style_tags 与服务端 categories） ----
        self._tax_groups: list[dict] = []
        self._tax_counts: dict = {}
        self._tax_custom_items: list[str] = []
        self._tax_main_labels: dict = dict(MAIN_TAG_LABELS)
        self._tax_loaded = False
        self._tax_loading = True
        self._tax_error = ""
        self._tax_seq = 0
        self._tax_populating = False
        self._tax_chip_buttons: dict[str, QPushButton] = {}
        self._tax_chip_meta: dict[str, dict] = {}
        self._tax_saved_main = _tax_main(self.artist.get("main_tag"))
        self._tax_saved_subs = _clean_tags(self.artist.get("sub_tags"))
        self._tax_draft_main = self._tax_saved_main
        self._tax_draft_subs = list(self._tax_saved_subs)
        self.tax_main_combo = None
        self.tax_chips_host = None
        self.tax_custom_edit = None
        self.tax_save_btn = None
        self.tax_discard_btn = None
        self.tax_error_label = None
        self.tax_selected_label = None
        self.tax_scope_hint = None
        self.tax_reload_btn = None

        self._left_built = False
        self._compact_layout = None

        self._build_ui()
        self._apply_responsive_widths()

        self._crawler_poll_timer = QTimer(self)
        self._crawler_poll_timer.setInterval(self.POLL_MS)
        self._crawler_poll_timer.timeout.connect(self._poll_crawler)

        self._update_top_bar()
        self._render_left(reset_scroll=True)
        self._left_built = True
        self._render_middle(reset_scroll=True)
        self._update_controls()
        self._refresh_eagle_ui()

        self._load_folders()
        self._load_eagle_folders()
        self._load_detail()
        self._load_taxonomy_categories()

    # ------------------------------------------------------------------ utils
    @staticmethod
    def _extract_reps(artist: dict) -> list[dict]:
        raw = artist.get("representative_works") if isinstance(artist, dict) else None
        return [w for w in raw if isinstance(w, dict)] if isinstance(raw, list) else []

    def _alive(self) -> bool:
        return not self._closed

    def _notify(self, text: str, kind: str = "info", msec: int = 3200) -> None:
        text = str(text or "").strip()
        if not text:
            return
        try:
            if self.shell is not None and hasattr(self.shell, "toast") and callable(self.shell.toast):
                try:
                    self.shell.toast(text, kind, msec)
                except TypeError:
                    self.shell.toast(text, kind)
            else:
                common_toast(self, text, kind, msec)
        except Exception:
            pass

    def _async(self, work: Callable[[], Any], on_ok: Callable[[Any], None],
               on_err: Callable[[BaseException], None]) -> bool:
        if self._closed:
            return False
        try:
            if self.shell is not None and hasattr(self.shell, "run_async") and callable(self.shell.run_async):
                self.shell.run_async(work, on_ok, on_err, owner=self)
                return True
        except Exception:
            pass
        # 回退：shell 尚未提供 run_async 时用线程池执行
        try:
            import threading

            relay = _AsyncRelay(self, on_ok, on_err)

            def runner():
                try:
                    result = work()
                except BaseException as exc:  # noqa: BLE001
                    relay._done.emit(None, exc)
                    return
                relay._done.emit(result, None)

            threading.Thread(target=runner, daemon=True).start()
            return True
        except Exception:
            return False

    def _begin_busy(self, key: str) -> bool:
        if self._closed:
            return False
        if key in self._busy:
            return False
        self._busy.add(key)
        self._update_controls()
        return True

    def _end_busy(self, key: str) -> None:
        self._busy.discard(key)
        if not self._closed:
            self._update_controls()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        self.setObjectName("artistDetailDialog")
        self.setWindowTitle("画师详情")
        self.setStyleSheet(_qss())
        self.setMinimumSize(self.MIN_W, self.MIN_H)
        app = QApplication.instance()
        w, h = 1360, 900
        try:
            screen = app.primaryScreen() if app is not None else None
            if screen is not None:
                avail = screen.availableGeometry()
                w = max(self.MIN_W, min(1720, int(avail.width() * 0.93)))
                h = max(self.MIN_H, min(1000, int(avail.height() * 0.92)))
        except Exception:
            pass
        self.resize(w, h)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_top_bar())

        body = QWidget(self)
        body.setObjectName("dtBody")
        bl = QHBoxLayout(body)
        bl.setContentsMargins(18, 16, 18, 18)
        bl.setSpacing(14)

        # ---- 左栏 ----
        self.left_frame = QFrame(body)
        self.left_frame.setObjectName("dtLeftColumn")
        self.left_frame.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        self.left_layout = QVBoxLayout(self.left_frame)
        self.left_layout.setContentsMargins(0, 0, 0, 0)
        self.left_layout.setSpacing(0)
        self.left_scroll = QScrollArea(self.left_frame)
        self.left_scroll.setObjectName("dtLeftScroll")
        self.left_scroll.setWidgetResizable(True)
        self.left_scroll.setFrameShape(QFrame.NoFrame)
        self.left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.left_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.left_content = QWidget()
        self.left_content.setObjectName("dtScrollContent")
        self.left_body = QVBoxLayout(self.left_content)
        self.left_body.setContentsMargins(14, 14, 8, 16)
        self.left_body.setSpacing(12)
        self.left_scroll.setWidget(self.left_content)
        self.left_scroll.viewport().setStyleSheet("background: transparent;")
        self.left_layout.addWidget(self.left_scroll, 1)

        self.left_footer = QWidget(self.left_frame)
        self.left_footer.setObjectName("dtLeftFooter")
        lf = QVBoxLayout(self.left_footer)
        lf.setContentsMargins(14, 10, 10, 12)
        lf.setSpacing(8)
        self.refresh_btn = make_button("重抓信息", "", "dtRefreshInfoBtn",
                                       "从关注列表重新抓取该画师的最新资料并刷新此页")
        self.refresh_btn.setAccessibleName("重新抓取画师信息")
        self.refresh_btn.clicked.connect(self._refresh_artist_info)
        lf.addWidget(self.refresh_btn)
        frow = QHBoxLayout()
        frow.setSpacing(8)
        self.remove_btn = make_button("移出爬虫", "", "dtRemoveCrawlerBtn",
                                      "清空爬虫目标、删除已抓取作品并移出 Eagle（保留画师档案）")
        self.remove_btn.setAccessibleName("移出爬虫列表")
        self.remove_btn.clicked.connect(self._remove_from_crawler)
        frow.addWidget(self.remove_btn, 1)
        self.delete_btn = make_button("删除画师", "", "dtDeleteArtistBtn",
                                      "永久删除画师档案、作品与相关图片（不可恢复）")
        self.delete_btn.setAccessibleName("删除画师档案")
        self.delete_btn.clicked.connect(self._delete_artist)
        frow.addWidget(self.delete_btn, 1)
        lf.addLayout(frow)
        self.left_layout.addWidget(self.left_footer)
        bl.addWidget(self.left_frame)

        # ---- 中栏 ----
        self.mid_frame = QFrame(body)
        self.mid_frame.setObjectName("dtMidColumn")
        self.mid_frame.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.mid_outer = QVBoxLayout(self.mid_frame)
        self.mid_outer.setContentsMargins(0, 0, 0, 0)
        self.mid_outer.setSpacing(0)
        self.mid_outer.addWidget(self._build_mid_head())
        self.mid_scroll = QScrollArea(self.mid_frame)
        self.mid_scroll.setObjectName("dtMidScroll")
        self.mid_scroll.setWidgetResizable(True)
        self.mid_scroll.setFrameShape(QFrame.NoFrame)
        self.mid_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.mid_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.mid_content = QWidget()
        self.mid_content.setObjectName("dtScrollContent")
        self.mid_layout = QVBoxLayout(self.mid_content)
        self.mid_layout.setContentsMargins(14, 4, 10, 16)
        self.mid_layout.setSpacing(12)
        self.mid_scroll.setWidget(self.mid_content)
        self.mid_scroll.viewport().setStyleSheet("background: transparent;")
        self.mid_scroll.verticalScrollBar().valueChanged.connect(self._on_mid_scrolled)
        self.mid_outer.addWidget(self.mid_scroll, 1)
        bl.addWidget(self.mid_frame, 1)

        # ---- 右栏 ----
        self.right_frame = QFrame(body)
        self.right_frame.setObjectName("dtRightColumn")
        self.right_frame.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        self.right_outer = QVBoxLayout(self.right_frame)
        self.right_outer.setContentsMargins(0, 0, 0, 0)
        self.right_outer.setSpacing(0)
        self.right_outer.addWidget(self._build_right_head())
        self.right_scroll = QScrollArea(self.right_frame)
        self.right_scroll.setObjectName("dtRightScroll")
        self.right_scroll.setWidgetResizable(True)
        self.right_scroll.setFrameShape(QFrame.NoFrame)
        self.right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.right_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.right_content = QWidget()
        self.right_content.setObjectName("dtScrollContent")
        self.right_layout = QVBoxLayout(self.right_content)
        self.right_layout.setContentsMargins(16, 4, 10, 18)
        self.right_layout.setSpacing(12)
        self.right_scroll.setWidget(self.right_content)
        self.right_scroll.viewport().setStyleSheet("background: transparent;")
        self._build_right_content()
        self.right_outer.addWidget(self.right_scroll, 1)
        bl.addWidget(self.right_frame)

        root.addWidget(body, 1)

    def _build_top_bar(self) -> QFrame:
        top = QFrame(self)
        top.setObjectName("dtTopBar")
        top.setFixedHeight(62)
        tl = QHBoxLayout(top)
        tl.setContentsMargins(14, 8, 16, 8)
        tl.setSpacing(12)
        self.back_btn = QPushButton("← 返回画师列表")
        self.back_btn.setObjectName("dtBackBtn")
        self.back_btn.setCursor(Qt.PointingHandCursor)
        self.back_btn.setToolTip("关闭详情并返回画师列表（Esc）")
        self.back_btn.setAccessibleName("返回画师列表并关闭详情")
        self.back_btn.clicked.connect(self.reject)
        tl.addWidget(self.back_btn)
        self.top_name = ElidedLabel("", parent=top, color=C["text"])
        self.top_name.setFont(app_font(11.5, QFont.DemiBold))
        self.top_name.setFixedHeight(24)
        tl.addWidget(self.top_name, 1)
        self.top_platform = _plain_label("", "dtPlatformChip", wrap=False)
        self.top_platform.setAlignment(Qt.AlignCenter)
        self.top_platform.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        tl.addWidget(self.top_platform, 0, Qt.AlignVCenter)
        self.top_id = _plain_label("", "dtIdLabel", wrap=False)
        self.top_id.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        tl.addWidget(self.top_id, 0, Qt.AlignVCenter)
        return top

    def _build_mid_head(self) -> QWidget:
        head = QWidget(self.mid_frame)
        head.setObjectName("dtMidHead")
        hv = QVBoxLayout(head)
        hv.setContentsMargins(18, 14, 16, 6)
        hv.setSpacing(4)
        row = QHBoxLayout()
        row.setSpacing(8)
        title = QLabel("完整作品")
        title.setObjectName("dtMidTitle")
        title.setTextFormat(Qt.PlainText)
        row.addWidget(title)
        self.mid_count = QLabel("0 件")
        self.mid_count.setObjectName("dtMidCount")
        self.mid_count.setTextFormat(Qt.PlainText)
        row.addWidget(self.mid_count)
        row.addStretch(1)
        hv.addLayout(row)
        self.mid_sub = QLabel("")
        self.mid_sub.setObjectName("dtMidSub")
        self.mid_sub.setTextFormat(Qt.PlainText)
        self.mid_sub.setWordWrap(True)
        self.mid_sub.setMinimumWidth(0)
        self.mid_sub.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        hv.addWidget(self.mid_sub)
        return head

    def _build_right_head(self) -> QWidget:
        head = QWidget(self.right_frame)
        head.setObjectName("dtRightHead")
        hv = QVBoxLayout(head)
        hv.setContentsMargins(18, 14, 16, 6)
        hv.setSpacing(4)
        row = QHBoxLayout()
        row.setSpacing(8)
        title = QLabel("爬虫与图片管理")
        title.setObjectName("dtRightTitle")
        title.setTextFormat(Qt.PlainText)
        row.addWidget(title)
        row.addStretch(1)
        self.crawler_running_badge = QLabel("● 正在抓取")
        self.crawler_running_badge.setObjectName("dtRunningBadge")
        self.crawler_running_badge.setTextFormat(Qt.PlainText)
        self.crawler_running_badge.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.crawler_running_badge.setVisible(False)
        row.addWidget(self.crawler_running_badge, 0, Qt.AlignVCenter)
        hv.addLayout(row)
        sub = QLabel("配置抓取来源与 Eagle 归档；保存目标后将立即在后台开始抓取。")
        sub.setObjectName("dtRightSub")
        sub.setTextFormat(Qt.PlainText)
        sub.setWordWrap(True)
        sub.setMinimumWidth(0)
        sub.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        hv.addWidget(sub)
        return head

    def _right_section(self, text: str) -> QWidget:
        w = QWidget(self.right_content)
        w.setObjectName("dtRightRow")
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 2, 0, 0)
        h.setSpacing(6)
        lab = _plain_label(text, "dtSectionHeading", wrap=False)
        h.addWidget(lab)
        h.addStretch(1)
        return w

    def _build_right_content(self) -> None:
        # ---- 爬虫目标 ----
        note = _plain_label("留空的平台不会保存目标；可单独点某行「抓取」只抓该平台，或点下方按钮保存所有目标并立即抓取。", wrap=True)
        note.setProperty("dtRole", "hint")
        self.right_layout.addWidget(note)

        for p in CRAWLER_PLATFORMS:
            label = PLATFORM_LABELS.get(p, p)
            roww = QWidget(self.right_content)
            roww.setObjectName("dtRightRow")
            rv = QVBoxLayout(roww)
            rv.setContentsMargins(0, 0, 0, 0)
            rv.setSpacing(4)
            h = QHBoxLayout()
            h.setSpacing(6)
            lab = _plain_label(label, wrap=False)
            lab.setProperty("dtRole", "fieldLabel")
            lab.setFixedWidth(64)
            h.addWidget(lab)
            edit = QLineEdit(roww)
            edit.setObjectName("dtTargetEdit")
            edit.setPlaceholderText(TARGET_PLACEHOLDERS.get(p, "填写目标 ID 或主页链接"))
            edit.setClearButtonEnabled(False)
            edit.setMinimumHeight(34)
            edit.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            edit.setAccessibleName(label + "爬虫目标")
            edit.setToolTip("填写 %s 目标；留空表示该平台不抓取。支持 ID / 用户名 / 标签或完整主页链接。" % label)
            h.addWidget(edit, 1)
            crawl_btn = QPushButton("抓取")
            crawl_btn.setObjectName("dtPlatformCrawlBtn")
            crawl_btn.setProperty("platform", p)
            crawl_btn.setCursor(Qt.PointingHandCursor)
            crawl_btn.setFixedSize(48, 34)
            crawl_btn.setToolTip("只保存并立即抓取 %s 这一个平台；不影响其他平台目标" % label)
            crawl_btn.setAccessibleName("单独抓取" + label)
            crawl_btn.clicked.connect(lambda _checked=False, plat=p: self._start_platform_crawl(plat))
            h.addWidget(crawl_btn)
            open_btn = QPushButton("↗ 访问")
            open_btn.setObjectName("dtOpenTargetBtn")
            open_btn.setCursor(Qt.PointingHandCursor)
            open_btn.setFixedSize(58, 34)
            open_btn.setToolTip("在浏览器打开已填写的 %s 目标" % label)
            open_btn.setAccessibleName("访问" + label + "目标")
            open_btn.clicked.connect(lambda _checked=False, plat=p: self._open_target(plat))
            h.addWidget(open_btn)
            rv.addLayout(h)
            err = _plain_label("", "dtTargetError", wrap=True)
            err.setVisible(False)
            rv.addWidget(err)
            self.right_layout.addWidget(roww)
            self._target_rows[p] = {
                "edit": edit, "open": open_btn, "crawl": crawl_btn,
                "error": err, "label": lab, "row": roww,
            }
            edit.textChanged.connect(lambda text, plat=p: self._on_target_text_changed(plat, text))

        # ---- 抓取状态 ----
        self.right_layout.addSpacing(2)
        self.right_layout.addWidget(self._right_section("抓取状态"))
        status_note = _plain_label("保存后后台会抓取完整作品；页面不会阻塞，完成后自动刷新作品列表。逐平台抓取只启动该平台；提交时会保存所有平台当前已填目标。", wrap=True)
        status_note.setProperty("dtRole", "hint")
        self.right_layout.addWidget(status_note)
        self.crawl_status = _plain_label("", "dtCrawlStatus", wrap=True)
        _tone(self.crawl_status, "muted")
        self.right_layout.addWidget(self.crawl_status)
        self.start_crawl_btn = QPushButton("保存并开始抓取")
        self.start_crawl_btn.setObjectName("dtStartCrawlBtn")
        self.start_crawl_btn.setCursor(Qt.PointingHandCursor)
        self.start_crawl_btn.setMinimumHeight(38)
        self.start_crawl_btn.setToolTip("保存所有非空的平台目标，并立即开始在后台抓取")
        self.start_crawl_btn.setAccessibleName("保存爬虫目标并开始抓取")
        self.start_crawl_btn.clicked.connect(self._start_crawl)
        self.right_layout.addWidget(self.start_crawl_btn)

        # ---- Eagle 关联 ----
        self.right_layout.addSpacing(4)
        self.right_layout.addWidget(hline())
        self.right_layout.addWidget(self._right_section("Eagle 文件夹"))
        eagle_note = _plain_label("把该画师绑定到 Eagle 文件夹；后续抓取与同步会把作品归档到该文件夹。", wrap=True)
        eagle_note.setProperty("dtRole", "hint")
        self.right_layout.addWidget(eagle_note)
        self.eagle_path_label = _plain_label("正在加载 Eagle 文件夹列表…", "dtEaglePath", wrap=True)
        _tone(self.eagle_path_label, "muted")
        self.right_layout.addWidget(self.eagle_path_label)
        erow = QHBoxLayout()
        erow.setSpacing(6)
        elab = _plain_label("文件夹", wrap=False)
        elab.setProperty("dtRole", "fieldLabel")
        elab.setFixedWidth(78)
        erow.addWidget(elab)
        elab.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        elab.setContentsMargins(0, 9, 0, 0)
        # 可搜索选择器：搜索框 + ▾ 展开窗口内嵌 overlay；保留旧 QComboBox 兼容代理。
        self.eagle_combo = EagleFolderPicker(self.right_content)
        self.eagle_combo.setObjectName("dtEagleCombo")
        self.eagle_combo.currentIndexChanged.connect(self._on_eagle_selection_changed)
        erow.addWidget(self.eagle_combo, 1, Qt.AlignTop)
        self.eagle_reload_btn = QPushButton("刷新")
        self.eagle_reload_btn.setObjectName("dtEagleReloadBtn")
        self.eagle_reload_btn.setCursor(Qt.PointingHandCursor)
        self.eagle_reload_btn.setFixedSize(48, 34)
        self.eagle_reload_btn.setToolTip("重新加载 Eagle 文件夹列表")
        self.eagle_reload_btn.setAccessibleName("重新加载 Eagle 文件夹列表")
        self.eagle_reload_btn.clicked.connect(self._load_eagle_folders)
        erow.addWidget(self.eagle_reload_btn, 0, Qt.AlignTop)
        self.right_layout.addLayout(erow)
        self.eagle_dirty_hint = _plain_label("已选择新文件夹，尚未保存。", "dtEagleDirtyHint", wrap=True)
        self.eagle_dirty_hint.setVisible(False)
        self.right_layout.addWidget(self.eagle_dirty_hint)
        brow = QHBoxLayout()
        brow.setSpacing(8)
        self.eagle_save_btn = QPushButton("保存关联")
        self.eagle_save_btn.setObjectName("dtEagleSaveBtn")
        self.eagle_save_btn.setCursor(Qt.PointingHandCursor)
        self.eagle_save_btn.setMinimumHeight(36)
        self.eagle_save_btn.setToolTip("将选中的 Eagle 文件夹绑定到该画师（仅保存选择不会生效）")
        self.eagle_save_btn.setAccessibleName("保存 Eagle 文件夹关联")
        self.eagle_save_btn.clicked.connect(self._save_eagle)
        brow.addWidget(self.eagle_save_btn, 1)
        self.eagle_unlink_btn = QPushButton("解除关联")
        self.eagle_unlink_btn.setObjectName("dtEagleUnlinkBtn")
        self.eagle_unlink_btn.setCursor(Qt.PointingHandCursor)
        self.eagle_unlink_btn.setMinimumHeight(36)
        self.eagle_unlink_btn.setToolTip("解除该画师与 Eagle 文件夹的关联（不删除 Eagle 中的内容）")
        self.eagle_unlink_btn.setAccessibleName("解除 Eagle 文件夹关联")
        self.eagle_unlink_btn.clicked.connect(self._unlink_eagle)
        brow.addWidget(self.eagle_unlink_btn)
        self.right_layout.addLayout(brow)

        self.right_layout.addStretch(1)

    def _apply_responsive_widths(self) -> None:
        if not hasattr(self, "left_frame"):
            return
        width = self.width()
        if width >= 1320:
            tier, lw, rw = "wide", 380, 420
        elif width >= self.COMPACT_BELOW:
            tier, lw, rw = "medium", 320, 360
        else:
            tier, lw, rw = "compact", 276, 326
        try:
            if self.left_frame.width() != lw:
                self.left_frame.setFixedWidth(lw)
            if self.right_frame.width() != rw:
                self.right_frame.setFixedWidth(rw)
        except Exception:
            pass
        changed = tier != self._compact_layout
        self._compact_layout = tier
        if changed and self._left_built and not self._closed:
            self._render_left()

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        self._apply_responsive_widths()

    # ------------------------------------------------------------------ top bar
    def _update_top_bar(self) -> None:
        name = str(self.artist.get("name") or "未命名画师").strip()
        platform = str(self.artist.get("platform") or "").strip()
        pid = str(self.artist.get("pixiv_id") or self.artist_id or "").strip()
        self.top_name.set_full_text(name)
        self.setWindowTitle("画师详情 · " + name)
        if platform:
            self.top_platform.setText(platform_label(platform))
            self.top_platform.setVisible(True)
        else:
            self.top_platform.setVisible(False)
        if pid:
            self.top_id.setText(pid)
            self.top_id.setVisible(True)
        else:
            self.top_id.setVisible(False)

    # ------------------------------------------------------------------ left
    def _left_section_row(self, title: str, trailing: Optional[str] = None) -> QWidget:
        w = QWidget(self.left_content)
        w.setObjectName("dtLeftBlock")
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 2, 0, 0)
        h.setSpacing(6)
        lab = _plain_label(title, wrap=False)
        lab.setProperty("dtRole", "section")
        h.addWidget(lab)
        h.addStretch(1)
        if trailing is not None and str(trailing) != "":
            t = _plain_label(str(trailing), wrap=False)
            t.setProperty("dtRole", "hint")
            h.addWidget(t)
        return w

    def _render_left(self, reset_scroll: bool = False) -> None:
        if not hasattr(self, "left_body"):
            return
        width = self.width()
        compact = width < self.COMPACT_BELOW
        left_w = 380 if width >= 1320 else (276 if compact else 320)
        inner = max(150, left_w - 2 - 10 - 22)  # 边框 + 滚动条 + 左右边距
        try:
            old_val = 0 if reset_scroll else int(self.left_scroll.verticalScrollBar().value())
        except Exception:
            old_val = 0

        self._mini_cards = []
        self._flag_buttons = {}
        self._bio_label = None
        self._bio_full_text = ""
        self.left_reps_host = None
        self.left_reps_layout = None
        self._left_reps_cards = []
        # 旧控件随 clear_layout 销毁：同步清空引用，避免回调误用悬空对象。
        self.tax_main_combo = None
        self.tax_chips_host = None
        self.tax_custom_edit = None
        self.tax_save_btn = None
        self.tax_discard_btn = None
        self.tax_error_label = None
        self.tax_selected_label = None
        self.tax_scope_hint = None
        self.tax_reload_btn = None
        self._tax_chips_layout = None
        self._tax_chip_buttons = {}
        self._tax_chip_meta = {}
        clear_layout(self.left_body)
        artist = self.artist
        name = str(artist.get("name") or "未命名画师").strip() or "未命名画师"
        platform = str(artist.get("platform") or "").strip()
        avatar_ref = str(artist.get("avatar") or "").strip()

        # ---- 档案头 ----
        header = QWidget(self.left_content)
        header.setObjectName("dtLeftBlock")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(12)
        self.avatar = AsyncThumb(header, kind="avatar", radius=16, circular=True)
        self.avatar.set_placeholder(self.images, 84, 84, "avatar", res_w=168, res_h=168)
        if avatar_ref and self.images is not None:
            self.avatar.load(self.images, avatar_ref)
        hl.addWidget(self.avatar, 0, Qt.AlignTop)
        info = QVBoxLayout()
        info.setSpacing(6)
        name_lab = _plain_label(name, "dtProfileName", wrap=True, selectable=False)
        info.addWidget(name_lab)
        # 窄屏（960）左栏仅 276px：平台徽章 + 长 ID 若横排会把左栏撑到 312px，
        # 导致滚动区横向溢出、代表作两列被拉出左栏边界。紧凑态改为上下两行。
        prow = QVBoxLayout() if compact else QHBoxLayout()
        prow.setSpacing(4 if compact else 6)
        if platform:
            chip = _plain_label(platform_label(platform), "dtPlatformChip", wrap=False)
            chip.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
            prow.addWidget(chip)
        pid = str(artist.get("pixiv_id") or self.artist_id or "").strip()
        if pid:
            idlab = _plain_label(pid, "dtIdLabel", wrap=False)
            idlab.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
            prow.addWidget(idlab)
        if not compact:
            prow.addStretch(1)
        info.addLayout(prow)
        info.addStretch(1)
        hl.addLayout(info, 1)
        self.left_body.addWidget(header)

        # ---- 主标签 / 细分标签 ----
        tags = QWidget(self.left_content)
        tags.setObjectName("dtLeftBlock")
        tflow = FlowLayout(tags, margin=0, hspacing=6, vspacing=6)
        main_raw = str(artist.get("main_tag") or "").strip()
        main_lab = _plain_label(main_tag_label(main_raw), "dtMainTag", wrap=False)
        main_lab.setToolTip("主标签：" + main_tag_label(main_raw))
        _flow_add(tflow, main_lab)
        subs = _clean_tags(artist.get("sub_tags"))
        if subs:
            prefix = _plain_label("细分", wrap=False)
            prefix.setObjectName("dtSubTagLabel")
            prefix.setAlignment(Qt.AlignVCenter)
            _flow_add(tflow, prefix)
            for s in subs:
                pill = _plain_label(s, "dtSubTag", wrap=False)
                pill.setToolTip("细分标签：" + s)
                pill.setAccessibleName("细分标签 " + s)
                _flow_add(tflow, pill)
        else:
            empty = _plain_label("暂无细分标签", "dtSubTagEmpty", wrap=False)
            _flow_add(tflow, empty)
        self.left_body.addWidget(tags)

        # ---- 收藏 / 置顶 ----
        frow = QHBoxLayout()
        frow.setSpacing(8)
        for field, normal_text, active_text, tooltip in (
            ("is_favorite", "☆ 收藏", "★ 已收藏", "收藏或取消收藏该画师"),
            ("is_pinned", "◇ 置顶", "◆ 已置顶", "置顶或取消置顶该画师"),
        ):
            btn = QPushButton(normal_text)
            btn.setProperty("dtRole", "toggle")
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setMinimumHeight(34)
            btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            btn.setToolTip(tooltip)
            btn.released.connect(lambda f=field: self._toggle_flag(f))
            frow.addWidget(btn, 1)
            self._flag_buttons[field] = btn
        self.left_body.addLayout(frow)

        # ---- 所属文件夹 ----
        self.left_body.addWidget(self._left_section_row("所属文件夹"))
        self.folder_combo = ArrowComboBox(self.left_content)
        self.folder_combo.setObjectName("dtFolderCombo")
        self.folder_combo.setMinimumHeight(34)
        self.folder_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.folder_combo.setAccessibleName("所属文件夹")
        self.folder_combo.setToolTip("选择后立即保存所属文件夹")
        # 长文件夹路径只在弹出下拉中完整展示；折叠状态下允许随列宽收缩，避免 960 宽度横向裁切。
        self.folder_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.folder_combo.setMinimumContentsLength(4)
        self.folder_combo.currentIndexChanged.connect(self._on_folder_changed)
        self.left_body.addWidget(self.folder_combo)
        self.folder_hint = _plain_label("", "dtFolderHint", wrap=True)
        self.folder_hint.setProperty("dtRole", "hint")
        _tone(self.folder_hint, "muted")
        self.folder_hint.setVisible(False)
        self.left_body.addWidget(self.folder_hint)

        # ---- 主分类 / 二级分类标注（仅改 main_tag / sub_tags，不动 style_tags） ----
        self._render_taxonomy_section()

        # ---- 简介 ----
        bio = " ".join(str(artist.get("bio") or "").split()).strip()
        self._bio_full_text = bio
        bio_head = self._left_section_row("简介")
        self.left_body.addWidget(bio_head)
        if bio:
            show_bio = bio if self._bio_expanded or len(bio) <= 120 else bio[:120].rstrip() + "…"
            bio_lab = _plain_label(show_bio, "dtBio", wrap=True, selectable=True)
            bio_lab.setAlignment(Qt.AlignTop | Qt.AlignLeft)
            bio_lab.setAccessibleName("画师简介")
            self._bio_label = bio_lab
            self.left_body.addWidget(bio_lab)
            if len(bio) > 120:
                tbtn = QPushButton("收起简介" if self._bio_expanded else "展开全文（%d 字）" % len(bio))
                tbtn.setObjectName("dtBioToggle")
                tbtn.setCursor(Qt.PointingHandCursor)
                tbtn.setAccessibleName("展开或收起画师简介")
                tbtn.clicked.connect(self._toggle_bio)
                self.left_body.addWidget(tbtn)
        else:
            self.left_body.addWidget(_plain_label("暂无简介", "dtEmptyLine", wrap=True))

        # ---- 社交链接 ----
        links = _collect_links(artist)
        if links:
            self.left_body.addWidget(self._left_section_row("社交链接", str(len(links))))
            for label, url in links:
                host = _host_of(url)
                text = f"{label} · {host}" if (label and label != host) else host
                if len(text) > 46:
                    text = text[:45] + "…"
                b = QPushButton(text)
                b.setObjectName("dtLinkButton")
                b.setCursor(Qt.PointingHandCursor)
                b.setToolTip(url + "\n（点击在浏览器打开；右键或聚焦后 Ctrl+C 可复制链接）")
                b.setAccessibleName("打开链接：" + label + " " + host)
                # 链接按钮的文字长度不可控（用户可粘贴任意 URL）；横向 Ignored 允许
                # 按钮在窄左栏内收缩，避免把整列最小宽度撑过 960 视口。
                b.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
                b._copy_url = url  # type: ignore[attr-defined]
                b.setContextMenuPolicy(Qt.CustomContextMenu)
                b.customContextMenuRequested.connect(
                    lambda pos, button=b, u=url: self._show_link_menu(button, pos, u)
                )
                b.clicked.connect(lambda _checked=False, u=url: self._open_link(u))
                self.left_body.addWidget(b)

        # ---- 代表作（左栏底部：档案/链接下方，用户 m13590 / README 168-172）----
        self.left_reps_host = QWidget(self.left_content)
        self.left_reps_host.setObjectName("dtLeftReps")
        self.left_reps_layout = QVBoxLayout(self.left_reps_host)
        self.left_reps_layout.setContentsMargins(0, 0, 0, 0)
        self.left_reps_layout.setSpacing(10)
        self.left_reps_host.setVisible(False)
        self.left_body.addWidget(self.left_reps_host)
        self._render_left_reps()

        self.left_body.addStretch(1)
        self._populate_folder_combo()
        self._sync_flag_buttons()
        self._sync_left_actions()
        self._sync_taxonomy_controls()
        if old_val:
            QTimer.singleShot(0, lambda v=old_val: self._restore_left_scroll(v))

    def _restore_left_scroll(self, value: int) -> None:
        if self._closed or not hasattr(self, "left_scroll"):
            return
        try:
            bar = self.left_scroll.verticalScrollBar()
            bar.setValue(min(int(value), bar.maximum()))
        except Exception:
            pass

    def _toggle_bio(self) -> None:
        self._bio_expanded = not self._bio_expanded
        self._render_left()

    def _show_link_menu(self, button: QPushButton, pos: QPoint, url: str) -> None:
        menu = QMenu(button)
        act_copy = menu.addAction("复制链接")
        act_open = menu.addAction("在浏览器打开")
        chosen = menu.exec_(button.mapToGlobal(pos))
        if chosen is act_copy:
            QApplication.clipboard().setText(url)
            self._notify("已复制链接地址。", "info", 2000)
        elif chosen is act_open:
            self._open_link(url)

    def _open_link(self, url: str) -> None:
        url = str(url or "").strip()
        if not (url.lower().startswith("http://") or url.lower().startswith("https://")):
            self._notify("该链接不是有效的 http/https 地址，无法打开。", "error")
            return
        self._open_external(url)

    def _open_external(self, url: str) -> None:
        try:
            if self.shell is not None and hasattr(self.shell, "open_url") and callable(self.shell.open_url):
                self.shell.open_url(url)
                return
        except Exception as exc:
            self._notify("打开链接失败：" + _error_text(exc), "error")
            return
        try:
            from PyQt5.QtGui import QDesktopServices
            from PyQt5.QtCore import QUrl
            if not QDesktopServices.openUrl(QUrl(url)):
                self._notify("系统未能打开浏览器，链接已写入剪贴板。", "warn")
                QApplication.clipboard().setText(url)
        except Exception as exc:
            self._notify("打开链接失败：" + _error_text(exc), "error")

    # ------------------------------------------------------------------ state sync
    def _sync_flag_buttons(self) -> None:
        loaded = self._detail_loaded
        allowed = bool(loaded and not self._busy and not self._closed)
        mapping = {
            "is_favorite": ("★ 已收藏", "☆ 收藏", "收藏或取消收藏该画师"),
            "is_pinned": ("◆ 已置顶", "◇ 置顶", "置顶或取消置顶该画师"),
        }
        for field, btn in list(self._flag_buttons.items()):
            if btn is None:
                continue
            active_text, normal_text, tip = mapping[field]
            checked = bool(self.artist.get(field))
            btn.blockSignals(True)
            btn.setChecked(checked)
            btn.blockSignals(False)
            btn.setText(active_text if checked else normal_text)
            btn.setToolTip(tip if loaded else "正在加载画师资料，请稍候…")
            btn.setAccessibleName(("取消" if checked else "") + ("收藏画师" if field == "is_favorite" else "置顶画师"))
            btn.setEnabled(allowed)

    def _sync_left_actions(self) -> None:
        if not hasattr(self, "refresh_btn"):
            return
        closed = self._closed
        busy = bool(self._busy)
        running = bool(self._crawler_running)
        self.refresh_btn.setEnabled((not closed) and (not busy))
        self.refresh_btn.setText("正在重抓…" if "refresh-info" in self._busy else "重抓信息")
        self.refresh_btn.setToolTip(
            "正在重新抓取画家信息；完成后自动刷新…" if "refresh-info" in self._busy
            else "从关注列表重新抓取该画师的最新资料并刷新此页"
        )
        self.remove_btn.setEnabled(bool(not closed and not busy and not running and self.artist.get("crawler_active")))
        self.remove_btn.setText("移出中…" if "remove-crawler" in self._busy else "移出爬虫")
        self.delete_btn.setEnabled(bool(not closed and not busy and not running))
        self.delete_btn.setText("删除中…" if "delete" in self._busy else "删除画师")
        if hasattr(self, "folder_combo"):
            self.folder_combo.setEnabled(bool(
                not closed and not busy and not self._folders_loading and not self._folders_error
            ))

    def _update_controls(self) -> None:
        if not self._alive():
            return
        self._sync_flag_buttons()
        self._sync_left_actions()
        self._sync_taxonomy_controls()
        self._update_crawler_controls()

    # ------------------------------------------------------------------ 主分类 / 二级分类
    def _sync_taxonomy_from_artist(self) -> None:
        saved_main = _tax_main(self.artist.get("main_tag"))
        saved_subs = _clean_tags(self.artist.get("sub_tags"))
        self._tax_saved_main = saved_main
        self._tax_saved_subs = list(saved_subs)
        self._tax_draft_main = saved_main
        self._tax_draft_subs = list(saved_subs)
        self._tax_error = ""

    def _tax_is_dirty(self) -> bool:
        if self._tax_draft_main != self._tax_saved_main:
            return True
        return _tax_keys(self._tax_draft_subs) != _tax_keys(self._tax_saved_subs)

    def _tax_count_for(self, label: str) -> int:
        counts = self._tax_counts if isinstance(self._tax_counts, dict) else {}
        if label in counts:
            return _to_int(counts.get(label))
        key = _tax_key(label)
        for k, v in counts.items():
            if _tax_key(k) == key:
                return _to_int(v)
        return 0

    def _tax_builtin_map(self) -> dict[str, tuple[str, str]]:
        """key -> (groupKey, canonical label)，仅来自 GET /api/categories。"""
        out: dict[str, tuple[str, str]] = {}
        for g in self._tax_groups:
            if not isinstance(g, dict) or not isinstance(g.get("items"), list):
                continue
            gk = str(g.get("key") or "")
            for item in g.get("items") or []:
                lab = _tax_label(item)
                if lab:
                    out[_tax_key(lab)] = (gk, lab)
        return out

    def _tax_custom_candidates(self) -> list[str]:
        builtin = self._tax_builtin_map()
        out: list[str] = []
        seen: set[str] = set()
        for raw in list(self._tax_custom_items) + list(self._tax_draft_subs):
            lab = _tax_label(raw)
            key = _tax_key(lab)
            if not lab or not key or key in builtin or key in seen:
                continue
            seen.add(key)
            out.append(lab)
        return out

    def _populate_tax_main_combo(self, combo: ArrowComboBox) -> None:
        self._tax_populating = True
        combo.blockSignals(True)
        try:
            combo.clear()
            labels = self._tax_main_labels if isinstance(self._tax_main_labels, dict) and self._tax_main_labels else MAIN_TAG_LABELS
            added: set[str] = set()
            for key in labels.keys():
                canon = _tax_main(key)
                if not canon or canon in added:
                    continue
                added.add(canon)
                label = str(labels.get(key) or main_tag_label(canon) or canon)
                combo.addItem(label, canon)
                idx = combo.count() - 1
                try:
                    combo.setItemData(idx, canon, Qt.ToolTipRole)
                except Exception:
                    pass
            if self._tax_draft_main not in added:
                label = self._tax_main_labels.get(self._tax_draft_main) or main_tag_label(self._tax_draft_main) or self._tax_draft_main
                combo.addItem(str(label), self._tax_draft_main)
            idx = combo.findData(self._tax_draft_main)
            combo.setCurrentIndex(idx if idx >= 0 else 0)
        finally:
            combo.blockSignals(False)
            self._tax_populating = False

    def _render_taxonomy_section(self) -> None:
        """左栏「分类与标签」：主分类下拉 + 单一自由细分的标签集合 + 显式保存。"""
        if not hasattr(self, "left_body"):
            return
        self.left_body.addWidget(self._left_section_row("分类与标签"))
        panel = QWidget(self.left_content)
        panel.setObjectName("dtTaxSection")
        panel.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        v = QVBoxLayout(panel)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(7)

        intro = _plain_label(
            "主分类与细分标签独立保存，不会改写现有的 style_tags（风格标签）。"
            "在下方自由选择或添加，点击「保存分类」后写入档案；先手动分类保存，"
            "再试用 DSH 自动分类（仅处理未分类 / 未标注的画师）。",
            "dtTaxSectionHint", wrap=True,
        )
        v.addWidget(intro)

        main_row = QHBoxLayout()
        main_row.setContentsMargins(0, 0, 0, 0)
        main_row.setSpacing(8)
        main_lab = _plain_label("主分类", wrap=False)
        main_lab.setObjectName("dtTaxRowLabel")
        main_lab.setMinimumWidth(42)
        main_row.addWidget(main_lab)
        combo = ArrowComboBox(panel)
        combo.setObjectName("dtTaxMainCombo")
        combo.setMinimumHeight(34)
        combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        combo.setAccessibleName("主分类")
        combo.setToolTip("修改画师的主分类；点击「保存分类」后写入档案")
        combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(5)
        self._populate_tax_main_combo(combo)
        combo.currentIndexChanged.connect(self._on_tax_main_changed)
        self.tax_main_combo = combo
        main_row.addWidget(combo, 1)
        v.addLayout(main_row)

        scope = _plain_label("", "dtTaxScopeHint", wrap=True)
        self.tax_scope_hint = scope
        v.addWidget(scope)

        chips_host = QWidget(panel)
        chips_host.setObjectName("dtTaxChipsHost")
        chips_host.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        chips_lay = QVBoxLayout(chips_host)
        chips_lay.setContentsMargins(0, 0, 0, 0)
        chips_lay.setSpacing(9)
        self.tax_chips_host = chips_host
        self._tax_chips_layout = chips_lay
        v.addWidget(chips_host)
        self._rebuild_tax_chips()

        selected = _plain_label("", "dtTaxSelectedLabel", wrap=True)
        self.tax_selected_label = selected
        v.addWidget(selected)

        custom_row = QHBoxLayout()
        custom_row.setContentsMargins(0, 0, 0, 0)
        custom_row.setSpacing(6)
        edit = QLineEdit(panel)
        edit.setObjectName("dtTaxCustomEdit")
        edit.setAccessibleName("自定义细分标签")
        edit.setPlaceholderText("添加自定义细分标签（最多 16 字）")
        edit.setMaxLength(MAX_CUSTOM_TAG_LEN)
        edit.setMinimumHeight(32)
        edit.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        edit.setToolTip("输入自定义细分标签后按回车或点「添加」；只能添加普通文字。修改已有自定义标签：先点击取消它，再输入新名称添加。")
        edit.returnPressed.connect(self._on_tax_add_custom)
        self.tax_custom_edit = edit
        custom_row.addWidget(edit, 1)
        add_btn = make_button("添加", "", "dtTaxAddCustomBtn", "把输入的文字作为自定义细分标签加入草稿")
        add_btn.setAccessibleName("添加自定义细分标签")
        add_btn.setMinimumHeight(32)
        add_btn.clicked.connect(self._on_tax_add_custom)
        custom_row.addWidget(add_btn)
        v.addLayout(custom_row)

        custom_hint = _plain_label(
            "细分标签集合不再分内容题材 / 画风：可自由选择内置标签或添加自定义标签，点击标签即选中/取消；"
            "已选标签可再次点击取消，取消后可随时重新添加。自定义标签只接受普通文字，"
            "单个标签最多 16 字，已选总数最多 10 个。",
            "dtTaxCustomHint", wrap=True,
        )
        v.addWidget(custom_hint)

        err = _plain_label("", "dtTaxErrorLabel", wrap=True)
        err.setVisible(False)
        self.tax_error_label = err
        v.addWidget(err)

        reload_btn = make_button("重试读取分类选项", "", "dtTaxReloadBtn", "重新读取主分类与二级分类选项")
        reload_btn.setAccessibleName("重试读取分类选项")
        reload_btn.clicked.connect(lambda: self._load_taxonomy_categories())
        reload_btn.setVisible(False)
        self.tax_reload_btn = reload_btn
        v.addWidget(reload_btn)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 2, 0, 0)
        footer.setSpacing(6)
        save_hint = _plain_label("保存后立即写入档案并保留 style_tags。", "dtTaxSaveHint", wrap=True)
        footer.addWidget(save_hint, 1)
        discard = make_button("放弃更改", "", "dtTaxDiscardBtn", "恢复到已保存的主分类与二级分类")
        discard.setAccessibleName("放弃分类更改")
        discard.clicked.connect(self._on_tax_discard)
        self.tax_discard_btn = discard
        footer.addWidget(discard)
        save = make_button("保存分类", "", "dtTaxSaveBtn", "把主分类与细分标签保存到画师档案")
        save.setAccessibleName("保存画师分类")
        save.clicked.connect(self._on_tax_save)
        self.tax_save_btn = save
        footer.addWidget(save)
        v.addLayout(footer)

        self.left_body.addWidget(panel)
        self._sync_taxonomy_controls()

    def _add_tax_chip_group(self, layout: QVBoxLayout, host: QWidget, group: dict,
                            selected_keys: set[str]) -> None:
        # items 元素可以是纯标签，也可以是 (groupKey, label)；后者用于在单一
        # 标签集合里保留来源元数据（subject / style / custom / saved）。
        items: list[tuple[str, str]] = []
        seen: set[str] = set()
        key = str(group.get("key") or "")
        for raw in group.get("items") or []:
            if isinstance(raw, (tuple, list)) and len(raw) == 2:
                gk, lab = str(raw[0] or key), _tax_label(raw[1])
            else:
                gk, lab = key, _tax_label(raw)
            ck = _tax_key(lab)
            if lab and ck and ck not in seen:
                seen.add(ck)
                items.append((gk, lab))
        if not items:
            return
        title = str(group.get("label") or "").strip()
        if not title:
            title = {"all": "细分标签", "saved": "已标注的细分标签", "custom": "自定义"}.get(key, "细分标签")
        gw = QWidget(host)
        gw.setObjectName("dtTaxGroup")
        gw.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        gv = QVBoxLayout(gw)
        gv.setContentsMargins(0, 0, 0, 0)
        gv.setSpacing(5)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(6)
        glab = _plain_label(title, "dtTaxGroupLabel", wrap=False)
        head.addWidget(glab)
        if key in ("subject", "style", "all", "custom", "saved"):
            tip = _plain_label("可多选 · 可自定义", "dtTaxGroupCount", wrap=False)
            head.addWidget(tip)
        head.addStretch(1)
        gv.addLayout(head)

        flow_host = QWidget(gw)
        flow_host.setObjectName("dtTaxFlow")
        flow_host.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        fl = FlowLayout(flow_host, margin=0, hspacing=6, vspacing=6)
        for gk, lab in items:
            ck = _tax_key(lab)
            cnt = self._tax_count_for(lab)
            checked = ck in selected_keys
            btn = QPushButton("%s  %d" % (lab.replace("&", "&&"), cnt))
            btn.setObjectName("dtTaxChip")
            btn.setCheckable(True)
            btn.setChecked(checked)
            btn.setProperty("taxTag", lab)
            btn.setProperty("taxKey", ck)
            btn.setProperty("taxGroup", gk)
            btn.setProperty("taxSet", "single")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
            btn.setMinimumHeight(26)
            btn.setAccessibleName("%s，%d 位画师，%s" % (lab, cnt, "已选中" if checked else "未选中"))
            btn.setToolTip("%s：%d 位画师；点击%s" % (lab, cnt, "取消选择" if checked else "选择"))
            btn.clicked.connect(lambda _c=False, t=lab: self._on_tax_chip_clicked(t, _c))
            fl.addWidget(btn)
            self._tax_chip_buttons[lab] = btn
            self._tax_chip_meta[ck] = {"label": lab, "group": gk, "count": cnt}
        gv.addWidget(flow_host)
        layout.addWidget(gw)

    def _rebuild_tax_chips(self) -> None:
        host = getattr(self, "tax_chips_host", None)
        layout = getattr(self, "_tax_chips_layout", None)
        if host is None or layout is None or self._closed:
            return
        try:
            clear_layout(layout)
        except Exception:
            pass
        self._tax_chip_buttons = {}
        self._tax_chip_meta = {}
        groups = [g for g in self._tax_groups if isinstance(g, dict) and isinstance(g.get("items"), list)]
        selected_keys = set(_tax_keys(self._tax_draft_subs))
        entries: list[tuple[str, str]] = []
        seen: set[str] = set()
        # 单一标签集合：合并内容题材与画风的内置项，不再按两组分别显示标题。
        for g in groups:
            gk = str(g.get("key") or "")
            for raw in g.get("items") or []:
                lab = _tax_label(raw)
                ck = _tax_key(lab)
                if lab and ck and ck not in seen:
                    seen.add(ck)
                    entries.append((gk, lab))
        for lab in self._tax_custom_candidates():
            ck = _tax_key(lab)
            if ck and ck not in seen:
                seen.add(ck)
                entries.append(("custom", lab))
        # 服务端未返回某组选项时，已保存/草稿中的标签仍必须能看到并取消。
        for raw in list(self._tax_saved_subs) + list(self._tax_draft_subs):
            lab = _tax_label(raw)
            ck = _tax_key(lab)
            if lab and ck and ck not in seen:
                seen.add(ck)
                entries.append(("saved", lab))
        if entries:
            self._add_tax_chip_group(layout, host, {
                "key": "all", "label": "细分标签", "items": entries,
            }, selected_keys)
        elif self._tax_loading:
            layout.addWidget(_plain_label("正在读取分类选项…", "dtTaxGroupLabel", wrap=True))
        elif self._tax_error:
            layout.addWidget(_plain_label("分类选项暂不可用，细分标签暂不能编辑。", "dtTaxGroupLabel", wrap=True))
        else:
            layout.addWidget(_plain_label("暂无可选标签，可在下方添加自定义细分标签。", "dtTaxGroupLabel", wrap=True))
        try:
            layout.invalidate()
            host.adjustSize()
            host.updateGeometry()
        except Exception:
            pass

    def _rebuild_tax_chips_after_deselect(self) -> None:
        if self._closed:
            return
        self._rebuild_tax_chips()
        self._sync_taxonomy_controls()

    def _on_tax_main_changed(self, _index: int = 0) -> None:
        if self._tax_populating or self._closed or not self._tax_loaded or "taxonomy" in self._busy:
            self._sync_taxonomy_controls()
            return
        combo = getattr(self, "tax_main_combo", None)
        if combo is None:
            return
        new = _tax_main(combo.itemData(_index))
        if not new or new == self._tax_draft_main:
            return
        self._tax_draft_main = new
        self._tax_error = ""
        self._sync_taxonomy_controls()

    def _on_tax_chip_clicked(self, tag: str, checked: bool = False) -> None:
        if self._closed:
            return
        if not self._tax_loaded or self._tax_loading or "taxonomy" in self._busy:
            self._sync_taxonomy_controls()
            return
        lab = _tax_label(tag)
        key = _tax_key(lab)
        if not key:
            self._sync_taxonomy_controls()
            return
        current_keys = set(_tax_keys(self._tax_draft_subs))
        if checked:
            if key not in current_keys:
                if len(self._tax_draft_subs) >= MAX_SUB_TAGS:
                    self._tax_error = "最多选择 %d 个细分标签，请先取消一个已选标签。" % MAX_SUB_TAGS
                    self._sync_taxonomy_controls()
                    return
                self._tax_draft_subs.append(lab)
        else:
            self._tax_draft_subs = [t for t in self._tax_draft_subs if _tax_key(t) != key]
        self._tax_error = ""
        self._sync_taxonomy_controls()
        if not checked:
            builtin = self._tax_builtin_map()
            custom_saved = {_tax_key(x) for x in self._tax_custom_items}
            if key not in builtin and key not in custom_saved and key not in set(_tax_keys(self._tax_draft_subs)):
                # 取消的是“只存在于草稿中的自定义标签”：隐藏并回收该 chip；延后避开自身 clicked 回调。
                QTimer.singleShot(0, self._rebuild_tax_chips_after_deselect)

    def _on_tax_add_custom(self) -> None:
        if self._closed or not self._tax_loaded or self._tax_loading or "taxonomy" in self._busy:
            return
        edit = getattr(self, "tax_custom_edit", None)
        raw = edit.text() if edit is not None else ""
        lab = _tax_label(raw)
        if not lab:
            self._tax_error = "请输入自定义标签名称。"
            self._sync_taxonomy_controls()
            return
        if len(lab) > MAX_CUSTOM_TAG_LEN:
            self._tax_error = "自定义标签最多 %d 个字符。" % MAX_CUSTOM_TAG_LEN
            self._sync_taxonomy_controls()
            return
        if any(ch in lab for ch in "<>&\"'") or any(ord(ch) < 32 or ord(ch) == 127 for ch in lab):
            self._tax_error = "自定义标签只接受普通文字，不能包含 < > & 引号或控制字符。"
            self._sync_taxonomy_controls()
            return
        key = _tax_key(lab)
        draft_keys = set(_tax_keys(self._tax_draft_subs))
        builtin = self._tax_builtin_map()
        if key in builtin:
            canon = builtin[key][1]
            if key in draft_keys:
                self._tax_error = "该标签已选中。"
                self._sync_taxonomy_controls()
                return
            self._tax_draft_subs.append(canon)
            if edit is not None:
                edit.clear()
            self._tax_error = ""
            self._sync_taxonomy_controls()
            edit.setFocus() if edit is not None else None
            return
        if key in draft_keys:
            self._tax_error = "该标签已选中。"
            self._sync_taxonomy_controls()
            return
        if len(self._tax_draft_subs) >= MAX_SUB_TAGS:
            self._tax_error = "最多选择 %d 个细分标签，请先取消一个已选标签。" % MAX_SUB_TAGS
            self._sync_taxonomy_controls()
            return
        self._tax_draft_subs.append(lab)
        if edit is not None:
            edit.clear()
            edit.setFocus()
        self._tax_error = ""
        self._rebuild_tax_chips()
        self._sync_taxonomy_controls()

    def _set_tax_error(self, text: str) -> None:
        self._tax_error = str(text or "").strip()
        self._sync_taxonomy_controls()

    def _sync_taxonomy_controls(self) -> None:
        if self._closed:
            return
        loaded = bool(self._tax_loaded and not self._tax_loading)
        taxy_busy = "taxonomy" in self._busy
        allow = bool(loaded and not taxy_busy and not self._closed)
        combo = getattr(self, "tax_main_combo", None)
        self._tax_populating = True
        try:
            if combo is not None:
                try:
                    combo.blockSignals(True)
                    idx = combo.findData(self._tax_draft_main)
                    if idx >= 0 and idx != combo.currentIndex():
                        combo.setCurrentIndex(idx)
                    combo.blockSignals(False)
                except Exception:
                    pass
                combo.setEnabled(bool(allow and loaded))
                combo.setToolTip("修改画师的主分类；点击「保存分类」后写入档案" if allow else
                                 ("正在读取分类选项…" if self._tax_loading else "分类选项暂不可用"))
        finally:
            self._tax_populating = False

        selected_keys = set(_tax_keys(self._tax_draft_subs))
        draft_count = len(self._tax_draft_subs)
        for lab, btn in list(self._tax_chip_buttons.items()):
            try:
                key = _tax_key(lab)
                meta = self._tax_chip_meta.get(key) or {}
                cnt = _to_int(meta.get("count"))
                checked = key in selected_keys
                btn.blockSignals(True)
                btn.setChecked(checked)
                btn.blockSignals(False)
                btn.setEnabled(bool(allow and loaded))
                btn.setAccessibleName("%s，%d 位画师，%s" % (lab, cnt, "已选中" if checked else "未选中"))
                btn.setToolTip("%s：%d 位画师；点击%s" % (lab, cnt, "取消选择" if checked else "选择") if allow
                               else ("正在读取分类选项…" if self._tax_loading else "分类选项暂不可用"))
            except RuntimeError:
                continue

        edit = getattr(self, "tax_custom_edit", None)
        if edit is not None:
            try:
                edit.setEnabled(bool(allow and loaded))
            except RuntimeError:
                edit = None
        add_btn = None
        panel = getattr(self, "tax_save_btn", None)
        if panel is not None:
            # 添加按钮与输入框同生命周期，通过父面板按 objectName 找回，避免额外易失引用。
            parent = panel.parentWidget()
            if parent is not None:
                add_btn = parent.findChild(QPushButton, "dtTaxAddCustomBtn")
                if add_btn is not None:
                    add_btn.setEnabled(bool(allow and loaded))

        dirty = self._tax_is_dirty()
        can_write = bool(allow and dirty)
        save = getattr(self, "tax_save_btn", None)
        discard = getattr(self, "tax_discard_btn", None)
        if save is not None:
            try:
                save.setEnabled(can_write)
                save.setText("保存中…" if taxy_busy else "保存分类")
                save.setToolTip("把主分类与细分标签保存到画师档案" if allow else
                                ("正在保存分类…" if taxy_busy else "分类选项暂不可用"))
            except RuntimeError:
                pass
        if discard is not None:
            try:
                discard.setEnabled(can_write)
            except RuntimeError:
                pass

        selected = getattr(self, "tax_selected_label", None)
        if selected is not None:
            try:
                custom_count = sum(1 for t in self._tax_draft_subs if _tax_key(t) not in self._tax_builtin_map())
                bits = ["已选 %d / %d 个细分标签" % (draft_count, MAX_SUB_TAGS)]
                if custom_count:
                    bits.append("其中自定义 %d 个" % custom_count)
                if dirty:
                    bits.append("有未保存更改")
                selected.setText(" · ".join(bits))
            except RuntimeError:
                pass

        scope = getattr(self, "tax_scope_hint", None)
        if scope is not None:
            try:
                if self._tax_draft_main == "插画师":
                    scope.setText("为「画师」从下方自由选择或添加细分标签，点击标签即选中/取消；先手动分类保存，再试用 DSH 自动分类（仅处理未分类 / 未标注的画师）。")
                    kind = "hint"
                else:
                    label = self._tax_main_labels.get(self._tax_draft_main) or main_tag_label(self._tax_draft_main) or self._tax_draft_main
                    scope.setText("细分标签主要供「画师（插画师）」使用；当前主分类为「%s」，已保存的细分标签仍会保留并显示，不会被强制清空。" % label)
                    kind = "warn"
                scope.setProperty("kind", kind)
                try:
                    scope.style().unpolish(scope)
                    scope.style().polish(scope)
                except Exception:
                    pass
            except RuntimeError:
                pass

        err = getattr(self, "tax_error_label", None)
        if err is not None:
            try:
                err.setText(self._tax_error or "")
                err.setVisible(bool(self._tax_error))
            except RuntimeError:
                pass
        reload_btn = getattr(self, "tax_reload_btn", None)
        if reload_btn is not None:
            try:
                reload_btn.setVisible(bool(self._tax_error and not self._tax_loaded and not self._tax_loading and not taxy_busy))
            except RuntimeError:
                pass

    def _on_tax_discard(self) -> None:
        if self._closed or not self._tax_loaded or self._tax_loading or "taxonomy" in self._busy:
            return
        if not self._tax_is_dirty():
            return
        self._tax_draft_main = self._tax_saved_main
        self._tax_draft_subs = list(self._tax_saved_subs)
        self._tax_error = ""
        self._render_left()
        self._notify("已放弃未保存的分类更改。", "info", 1800)

    def _on_tax_save(self) -> None:
        if self._closed or not self._tax_loaded or self._tax_loading or "taxonomy" in self._busy:
            return
        if not self._tax_is_dirty():
            return
        if self.api is None:
            self._set_tax_error("保存分类失败：无法连接本机服务。")
            return
        body: dict[str, Any] = {}
        if self._tax_draft_main != self._tax_saved_main:
            body["main_tag"] = self._tax_draft_main
        if _tax_keys(self._tax_draft_subs) != _tax_keys(self._tax_saved_subs):
            body["sub_tags"] = list(self._tax_draft_subs)
        if not body:
            return
        if not self._begin_busy("taxonomy"):
            return
        self._tax_error = ""
        draft_main = self._tax_draft_main
        draft_subs = list(self._tax_draft_subs)
        self._sync_taxonomy_controls()

        def work():
            patch_artist = getattr(self.api, "patch_artist", None)
            if callable(patch_artist):
                return patch_artist(self.artist_id, body)
            return self.api.patch("/api/artists/" + self.artist_id, body)

        def ok(res):
            if not self._alive():
                return
            res = res if isinstance(res, dict) else {}
            upd = res.get("artist") if isinstance(res.get("artist"), dict) else None
            if isinstance(upd, dict):
                merged = dict(self.artist)
                merged.update(upd)
                for key, field in (("is_favorite", "is_favorite"), ("is_pinned", "is_pinned"), ("folder", "folder_id")):
                    if key in self._busy:
                        merged[field] = self.artist.get(field)
                self.artist = merged
            if isinstance(upd, dict) and "main_tag" in upd:
                saved_main = _tax_main(upd.get("main_tag"))
            else:
                saved_main = draft_main
            if isinstance(upd, dict) and "sub_tags" in upd:
                saved_subs = _clean_tags(upd.get("sub_tags"))
            else:
                saved_subs = list(draft_subs)
            self.artist["main_tag"] = saved_main
            self.artist["sub_tags"] = list(saved_subs)
            self._tax_saved_main = saved_main
            self._tax_saved_subs = list(saved_subs)
            self._tax_draft_main = saved_main
            self._tax_draft_subs = list(saved_subs)
            self._tax_error = ""
            self._end_busy("taxonomy")
            self._update_top_bar()
            self._render_left()
            self._update_controls()
            self._notify("已保存画师分类。" + ("主分类已更新为「%s」。" % (self._tax_main_labels.get(saved_main) or main_tag_label(saved_main)) if "main_tag" in body else ""), "success", 2400)
            self.changed.emit()
            # 分类计数可能随标注变化：后台静默刷新一次，不打断用户继续编辑。
            self._load_taxonomy_categories(quiet=True)

        def err(exc):
            if not self._alive():
                return
            msg = _error_text(exc)
            # 失败回滚：草稿恢复为已保存的主分类与二级分类，服务端值保持不变。
            self._tax_draft_main = self._tax_saved_main
            self._tax_draft_subs = list(self._tax_saved_subs)
            self._tax_error = "保存分类失败，已恢复为已保存的分类：" + msg
            self._end_busy("taxonomy")
            self._render_left()
            self._notify("保存分类失败：" + msg, "error", 5200)

        started = self._async(work, ok, err)
        if not started and self._alive():
            self._end_busy("taxonomy")
            self._tax_error = "保存分类失败：无法连接本机服务。"
            self._render_left()

    def _load_taxonomy_categories(self, quiet: bool = False) -> None:
        if self._closed or self.api is None:
            return
        if quiet and self._tax_loading:
            return
        if quiet and not self._tax_loaded:
            quiet = False
        if not quiet:
            self._tax_loading = True
            self._tax_error = ""
            if hasattr(self, "left_body"):
                self._render_left()
        self._tax_seq += 1
        seq = self._tax_seq

        def work():
            return self.api.categories()

        def ok(res):
            if not self._alive() or seq != self._tax_seq:
                return
            self._tax_loading = False
            if not isinstance(res, dict) or not isinstance(res.get("groups"), list):
                if quiet and self._tax_loaded:
                    return
                self._tax_loaded = False
                self._tax_error = "读取分类选项失败：服务返回了无法识别的数据。"
                if hasattr(self, "left_body"):
                    self._render_left()
                return
            self._tax_loaded = True
            self._tax_error = ""
            self._tax_groups = [g for g in res.get("groups") if isinstance(g, dict) and isinstance(g.get("items"), list)]
            self._tax_counts = res.get("counts") if isinstance(res.get("counts"), dict) else {}
            self._tax_custom_items = _clean_tags(res.get("custom_items") or [])
            labels = res.get("main_tag_labels")
            if isinstance(labels, dict) and labels:
                clean = {str(k): str(v) for k, v in labels.items() if str(k).strip()}
                if clean:
                    self._tax_main_labels = clean
            if hasattr(self, "left_body"):
                self._render_left()

        def err(exc):
            if not self._alive() or seq != self._tax_seq:
                return
            self._tax_loading = False
            if quiet and self._tax_loaded:
                return
            self._tax_loaded = False
            self._tax_error = "读取分类选项失败：" + _error_text(exc)
            if hasattr(self, "left_body"):
                self._render_left()

        started = self._async(work, ok, err)
        if not started and self._alive() and not quiet:
            self._tax_loading = False
            self._tax_loaded = False
            self._tax_error = "读取分类选项失败：无法连接本机服务。"
            if hasattr(self, "left_body"):
                self._render_left()

    # ------------------------------------------------------------------ folders
    def _load_folders(self) -> None:
        self._folders_loading = True
        self._folders_error = ""
        self._populate_folder_combo()
        self._sync_left_actions()

        def work():
            return self.api.folders()

        def ok(res):
            if not self._alive():
                return
            self._folders_loading = False
            self._folders_error = ""
            self._folders_loaded = True
            raw = res.get("folders") if isinstance(res, dict) else res
            self._folders = [f for f in raw if isinstance(f, dict)] if isinstance(raw, list) else []
            self._populate_folder_combo()
            self._sync_left_actions()

        def err(exc):
            if not self._alive():
                return
            self._folders_loading = False
            self._folders_error = _error_text(exc)
            self._folders_loaded = False
            self._populate_folder_combo()
            self._sync_left_actions()

        self._async(work, ok, err)

    def _populate_folder_combo(self) -> None:
        combo = getattr(self, "folder_combo", None)
        if combo is None:
            return
        hint = getattr(self, "folder_hint", None)
        self._folders_populating = True
        combo.blockSignals(True)
        try:
            combo.clear()
            if self._folders_loading:
                combo.addItem("正在加载文件夹…", "")
                combo.setEnabled(False)
                if hint is not None:
                    hint.setText("正在加载文件夹列表…")
                    _tone(hint, "muted")
                    hint.setVisible(True)
            elif self._folders_error:
                combo.addItem("文件夹不可用", "")
                combo.setEnabled(False)
                if hint is not None:
                    unavailable = isinstance(self._folders_error, str) and ("不存在" in self._folders_error or "404" in self._folders_error or "不支持" in self._folders_error)
                    hint.setText("文件夹功能不可用：" + self._folders_error if unavailable else "文件夹加载失败：" + self._folders_error)
                    _tone(hint, "warn")
                    hint.setVisible(True)
            else:
                combo.addItem("未分类（不加入文件夹）", "")
                seen: set[str] = set()
                for f in self._folders:
                    fid = str(f.get("id") or f.get("folder_id") or "").strip()
                    if not fid or fid in seen:
                        continue
                    seen.add(fid)
                    name = str(f.get("name") or "").strip()
                    path = str(f.get("path") or f.get("full_path") or "").strip()
                    display = name or path or fid
                    combo.addItem(display, fid)
                    try:
                        idx = combo.count() - 1
                        combo.setItemData(idx, path or display, Qt.ToolTipRole)
                    except Exception:
                        pass
                current = str(self.artist.get("folder_id") or "").strip()
                if current and current not in seen:
                    combo.addItem("未知文件夹（%s）" % current, current)
                idx = combo.findData(current)
                combo.setCurrentIndex(idx if idx >= 0 else 0)
                combo.setEnabled(bool(not self._busy and not self._closed))
                if hint is not None:
                    hint.setText("")
                    hint.setVisible(False)
        finally:
            combo.blockSignals(False)
            self._folders_populating = False

    def _on_folder_changed(self, _index: int = 0) -> None:
        if self._folders_populating or self._closed or self._folders_loading or self._folders_error:
            return
        combo = self.folder_combo
        new = str(combo.currentData() or "").strip()
        old = str(self.artist.get("folder_id") or "").strip()
        if new == old:
            return
        if self._busy or not self._begin_busy("folder"):
            self._populate_folder_combo()
            return
        prev_active = bool(self.artist.get("crawler_active"))
        self.artist["folder_id"] = new or None

        def work():
            return self.api.patch("/api/artists/" + self.artist_id, {"folder_id": new or None})

        def ok(res):
            if not self._alive():
                return
            self._end_busy("folder")
            upd = res.get("artist") if isinstance(res, dict) else None
            if isinstance(upd, dict):
                self.artist.update(upd)
            self.artist["folder_id"] = new or None
            self._populate_folder_combo()
            self._update_top_bar()
            self._notify("已移动到所选文件夹。" if new else "已设为未分类。", "success", 2200)
            self.changed.emit()

        def err(exc):
            if not self._alive():
                return
            self.artist["folder_id"] = old or None
            self._end_busy("folder")
            self._populate_folder_combo()
            self._notify("保存文件夹失败：" + _error_text(exc), "error", 5000)

        self._async(work, ok, err)

    # ------------------------------------------------------------------ favorite / pinned
    def _toggle_flag(self, field: str) -> None:
        if field not in ("is_favorite", "is_pinned"):
            return
        if self._closed or self._busy or not self._detail_loaded:
            self._sync_flag_buttons()
            return
        old = bool(self.artist.get(field))
        new = not old
        if not self._begin_busy(field):
            return
        # 乐观更新：立即给出视觉反馈；失败回滚
        self.artist[field] = new
        self._update_controls()

        def work():
            return self.api.patch("/api/artists/" + self.artist_id, {field: new})

        def ok(res):
            if not self._alive():
                return
            self._end_busy(field)
            upd = res.get("artist") if isinstance(res, dict) else None
            if isinstance(upd, dict):
                merged = dict(self.artist)
                merged.update(upd)
                if "folder" in self._busy:
                    merged["folder_id"] = self.artist.get("folder_id")
                self.artist = merged
            self.artist[field] = new
            self._update_controls()
            self._render_crawler_notice()
            if field == "is_favorite":
                self._notify("已收藏画师。" if new else "已取消收藏。", "success", 2000)
            else:
                self._notify("已置顶画师。" if new else "已取消置顶。", "success", 2000)
            self.changed.emit()

        def err(exc):
            if not self._alive():
                return
            self.artist[field] = old
            self._end_busy(field)
            self._update_controls()
            self._notify(("保存收藏状态失败：" if field == "is_favorite" else "保存置顶状态失败：") + _error_text(exc), "error", 5000)

        self._async(work, ok, err)

    # ------------------------------------------------------------------ detail / middle
    def _visible_band(self) -> tuple[int, int]:
        try:
            bar = self.mid_scroll.verticalScrollBar()
            return int(bar.value()), int(self.mid_scroll.viewport().height())
        except Exception:
            return 0, 800

    def _on_mid_scrolled(self, _value: int = 0) -> None:
        if self._work_grid is not None:
            self._work_grid.load_visible()

    def _load_visible_works(self) -> None:
        if self._closed or self._work_grid is None:
            return
        self._work_grid.load_visible()

    def _load_detail(self, quiet: bool = False) -> None:
        if self._closed:
            return
        self._detail_seq += 1
        seq = self._detail_seq
        if not quiet:
            self._detail_loading = True
            self._detail_error = ""
            self._render_middle(reset_scroll=True)
            self._update_controls()

        def work():
            return self.api.artist(self.artist_id)

        def ok(res):
            if not self._alive() or seq != self._detail_seq:
                return
            was_loaded = self._detail_loaded
            self._apply_detail_payload(res, initial=not was_loaded)

        def err(exc):
            if not self._alive() or seq != self._detail_seq:
                return
            self._detail_loading = False
            msg = _error_text(exc)
            self._detail_error = msg
            had = self._detail_loaded and bool(self.detail)
            if had:
                self._render_middle()
                self._notify("刷新画师资料失败：" + msg, "error", 5000)
            else:
                self._render_middle()
                self._render_left()
                self._render_crawler_notice()
            self._update_controls()

        self._async(work, ok, err)

    def _retry_detail(self) -> None:
        if self._closed or self._detail_loading:
            return
        self._load_detail()

    def _apply_detail_payload(self, res: Any, initial: bool = False) -> None:
        res = res if isinstance(res, dict) else {}
        incoming = res.get("artist") if isinstance(res.get("artist"), dict) else (
            res if res.get("id") else {}
        )
        if incoming:
            merged = dict(self.artist)
            merged.update(incoming)
            # 合并期间仍在进行中的乐观字段不被旧数据覆盖
            if "is_favorite" in self._busy:
                merged["is_favorite"] = self.artist.get("is_favorite")
            if "is_pinned" in self._busy:
                merged["is_pinned"] = self.artist.get("is_pinned")
            if "folder" in self._busy:
                merged["folder_id"] = self.artist.get("folder_id")
        self.artist = merged
        self.detail = res
        self._rep_works = self._extract_reps(self.artist)
        self._detail_loaded = True
        self._detail_loading = False
        self._detail_error = ""

        raw_works = res.get("crawler_works")
        self._works = [w for w in raw_works if isinstance(w, dict)] if isinstance(raw_works, list) else []
        state = res.get("crawler_state") if isinstance(res.get("crawler_state"), dict) else {}
        self._crawler_state = state
        if "running" in state:
            self._crawler_running = bool(state.get("running"))
        else:
            self._crawler_running = False if initial else self._crawler_running
        self._eagle_folder_id = str(self.artist.get("eagle_folder_id") or "").strip()

        # 详情刷新（含爬虫完成后的静默刷新）只在不覆盖用户未保存分类编辑时同步草稿。
        if "taxonomy" not in self._busy and not self._tax_is_dirty():
            self._sync_taxonomy_from_artist()
            self._tax_error = ""

        if initial:
            self._crawler_notice = None
        if (not self._targets_dirty or initial) and not self._platform_busy:
            self._populate_target_inputs(self.artist)
        if not self._platform_busy:
            self._maybe_autofill_pixiv_target()

        self._update_top_bar()
        self._sync_poll_timer()
        self._render_left(reset_scroll=bool(initial))
        self._render_middle(reset_scroll=bool(initial))
        self._refresh_eagle_ui()
        self._update_controls()
        if initial:
            QTimer.singleShot(0, self._load_visible_works)
        self.changed.emit()

    def _update_mid_header(self) -> None:
        if not hasattr(self, "mid_count"):
            return
        n = len(self._works)
        self.mid_count.setText("%d 件" % n)
        platform = platform_label(self.artist.get("platform")) if self.artist.get("platform") else "未知来源"
        if self._detail_error and not self._detail_loaded:
            self.mid_sub.setText("爬虫作品 · 暂时无法读取")
        elif self._crawler_running:
            self.mid_sub.setText("爬虫作品 · 正在后台抓取，完成后会自动刷新")
        elif self._detail_loaded:
            self.mid_sub.setText("爬虫作品 · 来自 %s · %s" % (
                platform, "点击图片查看大图" if n else "暂无已抓取的作品"
            ))
        else:
            self.mid_sub.setText("爬虫作品 · 来自 %s · 正在载入…" % platform)

    def _make_state_widget(self, title: str, subtitle: str = "", retry: bool = False) -> QWidget:
        w = QWidget(self.mid_content)
        w.setObjectName("dtStateWidget")
        w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        v = QVBoxLayout(w)
        v.setContentsMargins(24, 40, 24, 40)
        v.setSpacing(10)
        v.addStretch(1)
        t = _plain_label(title, "dtStateTitle", wrap=True)
        t.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        t.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        v.addWidget(t)
        if subtitle:
            s = _plain_label(subtitle, "dtStateText", wrap=True)
            s.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
            s.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            v.addWidget(s)
        if retry:
            brow = QHBoxLayout()
            brow.addStretch(1)
            rb = make_button("重试", role="", object_name="dtRetryBtn", tip="重新加载画师资料")
            rb.setAccessibleName("重试加载画师资料")
            rb.clicked.connect(self._retry_detail)
            brow.addWidget(rb)
            brow.addStretch(1)
            v.addSpacing(2)
            v.addLayout(brow)
        v.addStretch(1)
        return w

    def _make_empty_works(self) -> QWidget:
        w = QWidget(self.mid_content)
        w.setObjectName("dtEmptyWidget")
        w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        v = QVBoxLayout(w)
        v.setContentsMargins(24, 40, 24, 40)
        v.setSpacing(10)
        v.addStretch(1)
        t = _plain_label("暂无完整作品", "dtEmptyTitle", wrap=True)
        t.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        t.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        v.addWidget(t)
        text = ("尚未抓取到该画师的作品。可在右侧填写爬虫目标并点击「保存并开始抓取」。"
                if not self._crawler_running else
                "抓取正在进行中，完成后作品会自动显示在这里。")
        s = _plain_label(text, "dtEmptyText", wrap=True)
        s.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        s.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        v.addWidget(s)
        v.addStretch(1)
        return w

    def _render_middle(self, reset_scroll: bool = False) -> None:
        if not hasattr(self, "mid_layout"):
            return
        try:
            old_val = 0 if reset_scroll else int(self.mid_scroll.verticalScrollBar().value())
        except Exception:
            old_val = 0
        self._work_grid = None
        clear_layout(self.mid_layout)
        self._update_mid_header()
        if self._detail_loading and not self._detail_loaded:
            self.mid_layout.addWidget(self._make_state_widget(
                "正在加载完整作品…", "正在读取画师档案与爬虫作品，请稍候。"
            ))
        elif self._detail_error and not self._detail_loaded:
            self.mid_layout.addWidget(self._make_state_widget(
                "完整作品加载失败", "加载画师资料失败：" + self._detail_error, retry=True
            ))
        elif self._works:
            grid = WorkGrid(self.images, self._works, self._open_work, self._visible_band, self.mid_content)
            self._work_grid = grid
            self.mid_layout.addWidget(grid)
            self.mid_layout.addStretch(1)
        elif self._detail_loaded:
            self.mid_layout.addWidget(self._make_empty_works())
        else:
            self.mid_layout.addWidget(self._make_state_widget(
                "正在加载完整作品…", "正在读取画师档案与爬虫作品，请稍候。"
            ))
        QTimer.singleShot(0, lambda v=old_val: self._restore_mid_scroll(v))

    def _restore_mid_scroll(self, value: int) -> None:
        if self._closed or not hasattr(self, "mid_scroll"):
            return
        try:
            bar = self.mid_scroll.verticalScrollBar()
            bar.setValue(min(int(value), bar.maximum()))
        except Exception:
            pass
        self._load_visible_works()

    def _render_left_reps(self) -> None:
        """左栏底部「代表作」（档案/链接下方，m13590）：缩略图网格，点击查看代表作品。"""
        if self._closed or self.left_reps_host is None or self.left_reps_layout is None:
            return
        clear_layout(self.left_reps_layout)
        cards: list[MiniWorkCard] = []
        self._left_reps_cards = cards
        reps = self._rep_works or self._extract_reps(self.artist)
        try:
            self.left_reps_host.setVisible(bool(reps))
        except Exception:
            pass
        if not reps:
            return
        head = QWidget(self.left_reps_host)
        head.setObjectName("dtLeftRow")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(0, 2, 0, 0)
        hl.setSpacing(6)
        lab = _plain_label("代表作", "dtSectionHeading", wrap=False)
        hl.addWidget(lab)
        hl.addStretch(1)
        hint = _plain_label("%d 件 · 点击查看大图" % len(reps), wrap=False)
        hint.setProperty("dtRole", "hint")
        hl.addWidget(hint)
        self.left_reps_layout.addWidget(head)

        width = self.width()
        left_w = 380 if width >= 1320 else (276 if width < self.COMPACT_BELOW else 320)
        inner = max(150, left_w - 2 - 10 - 22)  # 边框 + 滚动条 + 左右边距
        mini_w = max(104, min(184, (inner - 8) // 2))
        rw = QWidget(self.left_reps_host)
        rw.setObjectName("dtLeftRow")
        grid = QGridLayout(rw)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)
        for i, work in enumerate(reps[:6]):
            card = MiniWorkCard(self.images, work, i, self._open_rep, mini_w, rw)
            grid.addWidget(card, i // 2, i % 2, Qt.AlignLeft | Qt.AlignTop)
            cards.append(card)
        grid.setColumnStretch(0, 0)
        grid.setColumnStretch(1, 0)
        self.left_reps_layout.addWidget(rw)
        for card in cards:
            card.load_image()

    def _open_rep(self, index: int) -> None:
        index = int(index)
        if index < 0 or index >= len(self._rep_works):
            return
        try:
            if self.shell is not None and hasattr(self.shell, "open_viewer") and callable(self.shell.open_viewer):
                self.shell.open_viewer(self._rep_works, index)
                return
            self._notify("图片查看器不可用。", "info")
        except Exception as exc:
            self._notify("打开图片查看器失败：" + _error_text(exc), "error")

    def _open_work(self, index: int) -> None:
        index = int(index)
        if index < 0 or index >= len(self._works):
            return
        try:
            if self.shell is not None and hasattr(self.shell, "open_viewer") and callable(self.shell.open_viewer):
                self.shell.open_viewer(self._works, index)
                return
            self._notify("图片查看器不可用。", "info")
        except Exception as exc:
            self._notify("打开图片查看器失败：" + _error_text(exc), "error")

    # ------------------------------------------------------------------ crawler targets
    def _populate_target_inputs(self, artist: dict) -> None:
        self._targets_populating = True
        self._extra_targets = {}
        targets = artist.get("crawler_targets") if isinstance(artist.get("crawler_targets"), dict) else {}
        try:
            for p in CRAWLER_PLATFORMS:
                row = self._target_rows.get(p)
                if row is None:
                    continue
                raw_vals = targets.get(p)
                vals = raw_vals if isinstance(raw_vals, (list, tuple)) else ([raw_vals] if isinstance(raw_vals, str) else [])
                clean: list[str] = []
                for v in vals:
                    if not isinstance(v, str):
                        continue
                    s = v.strip()
                    if s:
                        clean.append(s)
                first = clean[0] if clean else ""
                extras: list[str] = []
                for ex in clean[1:]:
                    norm = normalize_target(p, ex) or ex
                    if norm and norm != first and norm not in extras:
                        extras.append(norm)
                row["edit"].blockSignals(True)
                row["edit"].setText(first)
                row["edit"].blockSignals(False)
                if extras:
                    self._extra_targets[p] = extras
                row["edit"].setToolTip(
                    "填写 %s 目标；留空表示该平台不抓取。%s" % (
                        PLATFORM_LABELS.get(p, p),
                        ("\n另有已保存的 %d 个目标，保存时会一并保留。" % len(extras)) if extras else ""
                    )
                )
        finally:
            self._targets_populating = False
        self._targets_dirty = False
        for p in CRAWLER_PLATFORMS:
            row = self._target_rows.get(p)
            if row is not None:
                self._validate_target_row(p, row["edit"].text())

    def _maybe_autofill_pixiv_target(self) -> None:
        """Pixiv 画师：当抓取目标为空时自动把 pixiv_id 填入 Pixiv 行（只填一次，不标脏）。"""
        if self._pixiv_autofill_done or self._closed or self._targets_populating:
            return
        if self._platform_busy or ("targets" in self._busy) or ("crawl" in self._busy):
            return
        platform = str(self.artist.get("platform") or "").strip().lower()
        if platform != "pixiv":
            return
        row = self._target_rows.get("pixiv")
        if row is None:
            return
        if row["edit"].text().strip() or self._extra_targets.get("pixiv"):
            # 已有用户/已保存目标：不覆盖。
            self._pixiv_autofill_done = True
            return
        pixiv_id = str(self.artist.get("pixiv_id") or "").strip()
        if not pixiv_id and str(self.artist_id).lower().startswith("pixiv_"):
            pixiv_id = str(self.artist_id).split("_", 1)[1].strip()
        if not pixiv_id:
            return
        if target_error("pixiv", pixiv_id):
            return
        norm = normalize_target("pixiv", pixiv_id)
        if not norm:
            return
        row["edit"].blockSignals(True)
        row["edit"].setText(norm)
        row["edit"].blockSignals(False)
        self._pixiv_autofill_done = True
        row["edit"].setToolTip("已根据 Pixiv ID 自动填入；可直接点本行「抓取」，或点「保存并开始抓取」。")
        self._validate_target_row("pixiv", norm)

    def _on_target_text_changed(self, platform: str, text: str) -> None:
        if self._targets_populating or self._closed:
            return
        self._targets_dirty = True
        self._validate_target_row(platform, text)

    def _validate_target_row(self, platform: str, text: str) -> None:
        row = self._target_rows.get(platform)
        if row is None:
            return
        raw = str(text or "").strip()
        err = target_error(platform, raw) if raw else ""
        normalized = normalize_target(platform, raw) if raw and not err else ""
        self._target_errors[platform] = err
        row["error"].setText(err)
        row["error"].setVisible(bool(err))
        pbusy = platform in self._platform_busy
        other_busy = bool(self._busy) and not self._platform_busy
        can_open = (bool(normalized) and bool(self._detail_loaded) and (not self._crawler_running)
                    and (not other_busy) and (not pbusy) and not self._closed)
        row["open"].setEnabled(can_open)
        if normalized:
            row["open"].setToolTip("在浏览器打开 %s 目标：%s" % (PLATFORM_LABELS.get(platform, platform), target_url(platform, normalized)))
        else:
            row["open"].setToolTip("填写有效的 %s 目标后可访问" % PLATFORM_LABELS.get(platform, platform))

    def _open_target(self, platform: str) -> None:
        row = self._target_rows.get(platform)
        if row is None:
            return
        raw = row["edit"].text().strip()
        err = target_error(platform, raw) if raw else ""
        if err or not raw:
            self._validate_target_row(platform, raw)
            if err:
                self._notify(err, "error", 4200)
            else:
                self._notify("请先填写 %s 目标。" % PLATFORM_LABELS.get(platform, platform), "info")
            return
        url = target_url(platform, normalize_target(platform, raw))
        if not url:
            self._notify("%s 目标无法生成可访问链接。" % PLATFORM_LABELS.get(platform, platform), "error")
            return
        self._open_external(url)

    def _gather_targets(self) -> tuple[dict[str, list[str]], list[str], Optional[tuple[str, QLineEdit]]]:
        targets: dict[str, list[str]] = {}
        errors: list[str] = []
        first_bad: Optional[tuple[str, QLineEdit]] = None
        self._target_errors = {}
        for p in CRAWLER_PLATFORMS:
            row = self._target_rows.get(p)
            if row is None:
                continue
            edit = row["edit"]
            raw = edit.text().strip()
            self._validate_target_row(p, raw)
            vals: list[str] = []
            if raw:
                err = target_error(p, raw)
                if err:
                    errors.append(err)
                    if first_bad is None:
                        first_bad = (p, edit)
                    continue
                norm = normalize_target(p, raw)
                if norm:
                    vals.append(norm)
            for ex in self._extra_targets.get(p, []):
                exn = normalize_target(p, ex) or str(ex).strip()
                if exn and exn not in vals:
                    vals.append(exn)
            if len(vals) > 10:
                msg = "%s 目标最多 10 个（当前 %d 个），请删减后重试。" % (PLATFORM_LABELS.get(p, p), len(vals))
                errors.append(msg)
                if first_bad is None:
                    first_bad = (p, edit)
                continue
            if vals:
                targets[p] = vals
        return targets, errors, first_bad

    def _set_crawler_notice(self, text: Optional[str], kind: str = "muted") -> None:
        self._crawler_notice = (str(text or ""), kind) if text else None
        self._render_crawler_notice()

    def _render_crawler_notice(self) -> None:
        if not hasattr(self, "crawl_status") or self._closed:
            return
        running = bool(self._crawler_running)
        badge = getattr(self, "crawler_running_badge", None)
        if badge is not None:
            badge.setVisible(running)
        if running:
            state = self._crawler_state if isinstance(self._crawler_state, dict) else {}
            msg = str(state.get("message") or "").strip()
            text = "正在后台抓取完整作品… 完成后会自动刷新作品列表。"
            if msg and ("抓取" in msg or "同步" in msg or "正在" in msg) and len(msg) <= 100:
                text = "正在抓取：" + msg if not msg.startswith("正在") else msg
            self.crawl_status.setText(text)
            _tone(self.crawl_status, "accent")
            return
        if self._crawler_notice:
            text, kind = self._crawler_notice
            self.crawl_status.setText(text)
            _tone(self.crawl_status, _TONE_MAP.get(kind, "muted"))
            return
        state = self._crawler_state if isinstance(self._crawler_state, dict) else {}
        msg = str(state.get("message") or "").strip()
        if not self._detail_loaded:
            if self._detail_error:
                self.crawl_status.setText("资料加载失败，暂时无法编辑或保存爬虫目标。")
                _tone(self.crawl_status, "error")
            else:
                self.crawl_status.setText("正在加载画师资料…")
                _tone(self.crawl_status, "muted")
        elif msg:
            self.crawl_status.setText(msg)
            _tone(self.crawl_status, "muted")
        elif self.artist.get("crawler_active"):
            self.crawl_status.setText("已加入爬虫列表；修改目标后可重新抓取。")
            _tone(self.crawl_status, "muted")
        else:
            self.crawl_status.setText("填写至少一个平台的目标后，点击「保存并开始抓取」。")
            _tone(self.crawl_status, "muted")

    def _update_crawler_controls(self) -> None:
        if not hasattr(self, "start_crawl_btn"):
            return
        running = bool(self._crawler_running)
        loaded = bool(self._detail_loaded)
        closed = bool(self._closed)
        start_busy = ("targets" in self._busy) or ("crawl" in self._busy)
        # 逐平台抓取进行中时，只禁用该平台行；其他平台仍可编辑（旧的全局忙状态仍全禁用）。
        global_busy = bool(self._busy) and not self._platform_busy
        any_platform_busy = bool(self._platform_busy)
        for p in CRAWLER_PLATFORMS:
            row = self._target_rows.get(p)
            if row is None:
                continue
            pbusy = p in self._platform_busy
            editable = bool(loaded and not running and not global_busy and not pbusy and not closed)
            row["edit"].setEnabled(editable)
            if not editable:
                row["open"].setEnabled(False)
            else:
                self._validate_target_row(p, row["edit"].text())
            crawl_btn = row.get("crawl")
            if crawl_btn is not None:
                crawl_btn.setEnabled(bool(loaded and not running and not global_busy and not pbusy and not closed))
                crawl_btn.setText("抓取中" if pbusy else "抓取")
                crawl_btn.setToolTip(
                    "正在单独抓取 %s…" % PLATFORM_LABELS.get(p, p) if pbusy else
                    "只保存并立即抓取 %s 这一个平台；不影响其他平台目标" % PLATFORM_LABELS.get(p, p)
                )
        btn = self.start_crawl_btn
        btn.setEnabled(bool(loaded and not running and not self._busy and not closed))
        if start_busy:
            btn.setText("正在启动…")
        elif running:
            btn.setText("抓取中…")
        else:
            btn.setText("保存并开始抓取")
        if running:
            btn.setToolTip("爬虫正在后台抓取；完成前不能重复提交目标。")
        elif not loaded:
            btn.setToolTip("画师资料尚未加载完成，暂时无法保存目标。")
        else:
            btn.setToolTip("保存所有非空的平台目标，并立即开始在后台抓取")
        self._render_crawler_notice()

    def _recompute_targets_dirty(self, exclude_platform: Optional[str] = None) -> bool:
        """平台保存后，只按未被本次保存覆盖的其它平台输入重算 targets_dirty。"""
        saved = self.artist.get("crawler_targets") if isinstance(self.artist.get("crawler_targets"), dict) else {}
        for p in CRAWLER_PLATFORMS:
            if p == exclude_platform:
                continue
            row = self._target_rows.get(p)
            if row is None:
                continue
            raw = row["edit"].text().strip()
            vals = saved.get(p) if isinstance(saved.get(p), (list, tuple)) else (
                [saved.get(p)] if isinstance(saved.get(p), str) else []
            )
            first = ""
            for v in vals:
                if isinstance(v, str) and v.strip():
                    first = v.strip()
                    break
            if raw != first:
                self._targets_dirty = True
                return True
        self._targets_dirty = False
        return False

    def _start_platform_crawl(self, platform: str) -> None:
        """逐平台抓取：严格校验所选平台；提交时携带所有平台当前已填目标，只启动所选平台。"""
        if self._closed or self._crawler_running:
            return
        key = "platform:%s" % platform
        if key in self._busy:
            return
        if not self._detail_loaded:
            self._notify("画师资料尚未加载完成，请稍后再试。", "warn")
            return
        row = self._target_rows.get(platform)
        if row is None:
            return
        label = PLATFORM_LABELS.get(platform, platform)
        raw = row["edit"].text().strip()
        self._validate_target_row(platform, raw)
        vals: list[str] = []
        if raw:
            err = target_error(platform, raw)
            if err:
                row["edit"].setFocus()
                self._set_crawler_notice(err, "error")
                self._notify(err, "error", 5200)
                return
            norm = normalize_target(platform, raw)
            if norm:
                vals.append(norm)
        for ex in self._extra_targets.get(platform, []):
            exn = normalize_target(platform, ex) or str(ex).strip()
            if exn and exn not in vals:
                vals.append(exn)
        if len(vals) > 10:
            msg = "%s 目标最多 10 个（当前 %d 个），请删减后重试。" % (label, len(vals))
            self._set_crawler_notice(msg, "error")
            self._notify(msg, "error", 5200)
            return
        if not vals:
            msg = "请先填写 %s 目标，再点本行「抓取」。" % label
            row["edit"].setFocus()
            self._set_crawler_notice(msg, "error")
            self._notify(msg, "error", 5200)
            return
        self._platform_busy.add(platform)
        if not self._begin_busy(key):
            self._platform_busy.discard(platform)
            return
        self._set_crawler_notice("正在单独保存并抓取 %s…" % label, "accent")
        # 后端 POST /api/crawler 会用 targets 整体替换三家目标，因此逐平台抓取
        # 也必须携带其它平台当前已填的目标，避免把其它平台的已保存目标清空；
        # 只把 platform 传给后端，让后台任务仅启动这一个平台的抓取。
        targets_payload: dict[str, list[str]] = {}
        saved_map = self.artist.get("crawler_targets")
        saved_map = saved_map if isinstance(saved_map, dict) else {}
        for other in CRAWLER_PLATFORMS:
            if other == platform:
                pvals = list(vals)
            else:
                rowp = self._target_rows.get(other)
                rawp = rowp["edit"].text().strip() if rowp is not None else ""
                pvals = []
                if rawp and not target_error(other, rawp):
                    n = normalize_target(other, rawp)
                    if n:
                        pvals.append(n)
                elif rawp:
                    # 其它平台输入了无效文字：不阻断本次逐平台抓取，也不清空其旧目标。
                    sv = saved_map.get(other)
                    if isinstance(sv, list):
                        for item in sv:
                            if isinstance(item, str) and item.strip():
                                sn = normalize_target(other, item.strip()) or item.strip()
                                if sn and sn not in pvals:
                                    pvals.append(sn)
                for ex in self._extra_targets.get(other, []):
                    exn = normalize_target(other, ex) or str(ex).strip()
                    if exn and exn not in pvals:
                        pvals.append(exn)
                pvals = pvals[:10]
            if pvals:
                targets_payload[other] = pvals
        payload = {
            "artist_id": self.artist_id,
            "targets": targets_payload,
            "sync_eagle": True,
            "platform": platform,
        }

        def refresh_saved_platform(res: dict, upd: Optional[dict]) -> None:
            """只刷新该平台输入，保留其它平台尚未保存的编辑。"""
            saved_map = None
            if isinstance(upd, dict) and isinstance(upd.get("crawler_targets"), dict):
                saved_map = upd.get("crawler_targets")
            raw_list = saved_map.get(platform) if isinstance(saved_map, dict) else None
            server_vals: list[str] = []
            if isinstance(raw_list, (list, tuple)):
                server_vals = [str(v).strip() for v in raw_list if isinstance(v, str) and str(v).strip()]
            elif isinstance(raw_list, str) and raw_list.strip():
                server_vals = [raw_list.strip()]
            if not server_vals:
                server_vals = list(vals)
            first = server_vals[0] if server_vals else ""
            extras: list[str] = []
            for ex in server_vals[1:]:
                exn = normalize_target(platform, ex) or ex
                if exn and exn != first and exn not in extras:
                    extras.append(exn)
            row["edit"].blockSignals(True)
            row["edit"].setText(first)
            row["edit"].blockSignals(False)
            if extras:
                self._extra_targets[platform] = extras
            else:
                self._extra_targets.pop(platform, None)
            base = "填写 %s 目标；留空表示该平台不抓取。" % label
            if extras:
                base += "\n另有已保存的 %d 个目标，保存时会一并保留。" % len(extras)
            row["edit"].setToolTip(base)

        def work():
            return self.api.post("/api/crawler", payload)

        def ok(res):
            self._platform_busy.discard(platform)
            if not self._alive():
                return
            self._end_busy(key)
            res = res if isinstance(res, dict) else {}
            upd = res.get("artist") if isinstance(res.get("artist"), dict) else None
            if isinstance(upd, dict):
                merged = dict(self.artist)
                merged.update(upd)
                self.artist = merged
            else:
                cur_targets = self.artist.get("crawler_targets")
                cur_targets = dict(cur_targets) if isinstance(cur_targets, dict) else {}
                cur_targets[platform] = vals
                self.artist["crawler_targets"] = cur_targets
                self.artist["crawler_active"] = True
            # 只刷新该平台；其它平台编辑不被服务端完整 targets 覆盖。
            refresh_saved_platform(res, upd)
            self._recompute_targets_dirty(exclude_platform=platform)
            started = bool(res.get("started", True))
            msg = str(res.get("message") or "").strip()
            self._crawler_running = started
            if started:
                if not msg:
                    msg = "已保存 %s 目标，正在后台抓取。" % label
                self._set_crawler_notice(msg, "accent")
                self._notify(msg, "success", 3600)
                self._sync_poll_timer()
            else:
                if not msg:
                    msg = "已保存 %s 目标。" % label
                self._set_crawler_notice(msg, "ok")
                self._notify(msg, "success", 3200)
            self._render_left()
            self._update_top_bar()
            self._update_controls()
            self.changed.emit()

        def err(exc):
            self._platform_busy.discard(platform)
            if not self._alive():
                return
            self._end_busy(key)
            msg = _error_text(exc)
            if isinstance(exc, ApiError) and (exc.code == "crawler_busy" or exc.status == 409):
                self._crawler_running = True
                self._sync_poll_timer()
            self._set_crawler_notice("保存/抓取失败：" + msg, "error")
            self._notify("保存/抓取失败：" + msg, "error", 5600)
            self._update_controls()

        self._async(work, ok, err)

    def _start_crawl(self) -> None:
        if self._closed or self._crawler_running or self._busy:
            return
        if not self._detail_loaded:
            self._notify("画师资料尚未加载完成，请稍后再试。", "warn")
            return
        targets, errors, first_bad = self._gather_targets()
        if errors:
            if first_bad is not None:
                first_bad[1].setFocus()
            msg = "爬虫目标格式不正确，请修正标红的平台后再保存。"
            self._set_crawler_notice(msg, "error")
            self._notify(msg + " " + errors[0], "error", 5200)
            return
        if not targets:
            msg = "请至少填写一个平台的目标（Pixiv / Twitter/X / Gelbooru / ArtStation / Bilibili / 米画师 / 微博 / 小红书）。"
            self._set_crawler_notice(msg, "error")
            self._notify(msg, "error", 5200)
            for p in CRAWLER_PLATFORMS:
                row = self._target_rows.get(p)
                if row is not None and row["edit"].isEnabled():
                    row["edit"].setFocus()
                    break
            return
        if not self._begin_busy("targets"):
            return
        self._set_crawler_notice("正在保存爬虫目标并启动抓取…", "accent")
        payload = {"artist_id": self.artist_id, "targets": targets, "sync_eagle": True}

        def work():
            return self.api.post("/api/crawler", payload)

        def ok(res):
            if not self._alive():
                return
            self._end_busy("targets")
            res = res if isinstance(res, dict) else {}
            upd = res.get("artist") if isinstance(res.get("artist"), dict) else None
            if isinstance(upd, dict):
                merged = dict(self.artist)
                merged.update(upd)
                self.artist = merged
            else:
                self.artist["crawler_active"] = True
            if isinstance(upd, dict) and isinstance(upd.get("crawler_targets"), dict):
                self._populate_target_inputs(self.artist)
            else:
                self._targets_dirty = False
            started = bool(res.get("started", True))
            msg = str(res.get("message") or "").strip()
            self._crawler_running = started
            if started:
                if not msg:
                    msg = "已保存爬虫目标，正在后台抓取完整作品。"
                self._set_crawler_notice(msg, "accent")
                self._notify(msg, "success", 3600)
                self._sync_poll_timer()
            else:
                if not msg:
                    msg = "已保存爬虫目标。"
                self._set_crawler_notice(msg, "ok")
                self._notify(msg, "success", 3200)
            self._render_left()
            self._update_top_bar()
            self._update_controls()
            self.changed.emit()

        def err(exc):
            if not self._alive():
                return
            self._end_busy("targets")
            msg = _error_text(exc)
            if isinstance(exc, ApiError) and (exc.code == "crawler_busy" or exc.status == 409):
                self._crawler_running = True
                self._sync_poll_timer()
            self._set_crawler_notice("保存/抓取失败：" + msg, "error")
            self._notify("保存/抓取失败：" + msg, "error", 5600)
            self._update_controls()

        self._async(work, ok, err)

    def _sync_poll_timer(self) -> None:
        timer = getattr(self, "_crawler_poll_timer", None)
        if timer is None:
            return
        if self._closed:
            timer.stop()
            return
        if self._crawler_running:
            if not timer.isActive():
                timer.start()
        else:
            timer.stop()

    def _poll_crawler(self) -> None:
        if self._closed or self._poll_inflight or not self._crawler_running:
            return
        if any(k in self._busy for k in ("targets", "crawl", "delete", "remove-crawler", "refresh-info")):
            return
        self._poll_inflight = True

        def work():
            return self.api.artist(self.artist_id)

        def ok(res):
            self._poll_inflight = False
            if not self._alive():
                return
            was_running = bool(self._crawler_running)
            res = res if isinstance(res, dict) else {}
            state = res.get("crawler_state") if isinstance(res.get("crawler_state"), dict) else {}
            still = bool(state.get("running")) if "running" in state else False
            self._apply_detail_payload(res, initial=False)
            if was_running and not self._crawler_running:
                st = str(state.get("status") or "").lower()
                msg = str(state.get("message") or "").strip()
                if st in ("error", "failed", "failure", "cancelled", "canceled", "stopped"):
                    if st in ("cancelled", "canceled", "stopped"):
                        text = msg or "抓取任务已停止，作品列表已刷新。"
                        self._set_crawler_notice(text, "warn")
                        self._notify(text, "warn", 4200)
                    else:
                        text = "抓取失败：" + (msg or "爬虫任务结束但出现错误，请稍后重试。")
                        self._set_crawler_notice(text, "error")
                        self._notify(text, "error", 5600)
                else:
                    text = msg or "抓取已完成，作品已更新。"
                    self._set_crawler_notice(text, "ok")
                    self._notify(text, "success", 3600)
                self._update_controls()
            elif still and not self._crawler_running:
                # 状态尚未反映出刚启动的任务：继续保持轮询
                self._crawler_running = True
                self._sync_poll_timer()
                self._update_controls()

        def err(exc):
            self._poll_inflight = False
            if not self._alive():
                return
            if self._crawler_running:
                msg = "抓取仍在进行，状态同步暂时失败（稍后自动重试）：" + _error_text(exc)
                self._crawler_notice = (msg, "warn")
                self._render_crawler_notice()

        self._async(work, ok, err)

    # ------------------------------------------------------------------ eagle
    def _load_eagle_folders(self) -> None:
        if self._closed:
            return
        self._eagle_seq += 1
        seq = self._eagle_seq
        self._eagle_state = "loading"
        self._eagle_error = ""
        self._refresh_eagle_ui()

        def work():
            return self.api.eagle_folders()

        def ok(res):
            if not self._alive() or seq != self._eagle_seq:
                return
            raw = res.get("folders") if isinstance(res, dict) else res
            folders: list[dict] = []
            if isinstance(raw, list):
                for f in raw:
                    if not isinstance(f, dict):
                        continue
                    fid = str(f.get("id") or f.get("folder_id") or f.get("folderId") or "").strip()
                    if not fid:
                        continue
                    # /api/eagle/folders 返回的是「按作者分类」根目录下的整棵文件夹树，
                    # 绝大多数节点 in_root=False（属于更深层子目录），不能据此过滤。
                    if f.get("is_root") is True or f.get("root") is True:
                        continue
                    folders.append(f)
            self._eagle_folders = folders
            self._eagle_state = "ready"
            self._eagle_error = ""
            self._refresh_eagle_ui()

        def err(exc):
            if not self._alive() or seq != self._eagle_seq:
                return
            self._eagle_folders = []
            self._eagle_error = _error_text(exc)
            self._eagle_state = "error"
            self._refresh_eagle_ui()

        self._async(work, ok, err)

    def _folder_display(self, folder: dict) -> str:
        name = str(folder.get("name") or folder.get("folder_name") or "").strip()
        path = str(folder.get("path") or folder.get("full_path") or "").strip()
        if path:
            return path
        if name:
            return name
        return str(folder.get("id") or folder.get("folder_id") or "").strip()

    def _find_eagle_folder(self, fid: str) -> Optional[dict]:
        fid = str(fid or "").strip()
        if not fid:
            return None
        for f in self._eagle_folders:
            if str(f.get("id") or f.get("folder_id") or f.get("folderId") or "").strip() == fid:
                return f
        return None

    def _refresh_eagle_ui(self) -> None:
        if not hasattr(self, "eagle_combo"):
            return
        combo = self.eagle_combo
        self._eagle_populating = True
        try:
            current = str(self._eagle_folder_id or "").strip()
            if self._eagle_state == "loading":
                combo.set_placeholder("正在加载 Eagle 文件夹…")
                combo.setEnabled(False)
                self.eagle_path_label.setText("正在加载 Eagle 文件夹列表…")
                _tone(self.eagle_path_label, "muted")
            elif self._eagle_state == "error":
                combo.set_placeholder("Eagle 文件夹不可用")
                combo.setEnabled(False)
                self.eagle_path_label.setText("Eagle 文件夹加载失败：" + (self._eagle_error or "请稍后重试"))
                _tone(self.eagle_path_label, "error")
            else:
                items: list[dict] = [{
                    "fid": "",
                    "text": NO_LINK_TEXT,
                    "tooltip": "解除当前 Eagle 文件夹关联（保存关联后生效）",
                }]
                seen: set[str] = set()
                for f in self._eagle_folders:
                    fid = str(f.get("id") or f.get("folder_id") or f.get("folderId") or "").strip()
                    if not fid or fid in seen:
                        continue
                    seen.add(fid)
                    display = self._folder_display(f)
                    path = str(f.get("path") or f.get("full_path") or "").strip()
                    items.append({"fid": fid, "text": display, "tooltip": path or display or fid})
                if current and current not in seen:
                    items.append({
                        "fid": current,
                        "text": "当前绑定的文件夹（列表未找到）",
                        "tooltip": "当前绑定的文件夹 ID：%s（Eagle 列表未找到）" % current,
                    })
                # 用 set_options 而非 setCurrentIndex：不触发 currentIndexChanged（旧逻辑由信号处理 dirty）。
                combo.set_options(items, current)
                if current:
                    folder = self._find_eagle_folder(current)
                    if folder is not None:
                        path = str(folder.get("path") or folder.get("full_path") or "").strip()
                        self.eagle_path_label.setText("当前关联：" + (path or self._folder_display(folder)))
                        _tone(self.eagle_path_label, "linked")
                    else:
                        self.eagle_path_label.setText("当前关联：%s（文件夹列表未找到）" % current)
                        _tone(self.eagle_path_label, "warn")
                else:
                    self.eagle_path_label.setText("当前未关联 Eagle 文件夹。")
                    _tone(self.eagle_path_label, "muted")
                combo.setEnabled(True)
        finally:
            self._eagle_populating = False
        self._update_eagle_controls()

    def _update_eagle_controls(self) -> None:
        if not hasattr(self, "eagle_save_btn"):
            return
        state = self._eagle_state
        ready = state == "ready"
        busy = "eagle-save" in self._busy
        closed = self._closed
        selected = ""
        if ready and hasattr(self, "eagle_combo"):
            try:
                selected = str(self.eagle_combo.currentData() or "").strip()
            except Exception:
                selected = ""
        if ready:
            self._eagle_dirty = selected != str(self._eagle_folder_id or "").strip()
        else:
            self._eagle_dirty = False
        combo_enabled = bool(ready and not busy and not closed)
        self.eagle_combo.setEnabled(combo_enabled)
        self.eagle_reload_btn.setEnabled(bool(not busy and not closed and state != "loading"))
        self.eagle_reload_btn.setText("…" if state == "loading" else "刷新")
        self.eagle_save_btn.setEnabled(bool(ready and self._eagle_dirty and not busy and not closed))
        self.eagle_save_btn.setText("保存中…" if (busy and "eagle-unlink" not in self._busy) else "保存关联")
        unlink_busy = "eagle-save" in self._busy and bool(self._eagle_unlink_pending)
        self.eagle_unlink_btn.setEnabled(bool(ready and self._eagle_folder_id and not busy and not closed))
        self.eagle_unlink_btn.setText("解除中…" if unlink_busy else "解除关联")
        self.eagle_dirty_hint.setVisible(bool(ready and self._eagle_dirty and not busy))
        if ready and busy and selected:
            pass

    def _on_eagle_selection_changed(self, _index: int = 0) -> None:
        if self._eagle_populating or self._closed:
            return
        if self._eagle_state != "ready":
            return
        self._update_eagle_controls()

    def _save_eagle(self) -> None:
        if self._closed or self._eagle_state != "ready" or self._busy:
            return
        selected = str(self.eagle_combo.currentData() or "").strip()
        if selected == str(self._eagle_folder_id or "").strip():
            return
        if not self._begin_busy("eagle-save"):
            return
        self._eagle_unlink_pending = False
        self._update_eagle_controls()

        def work():
            return self.api.post("/api/artists/%s/eagle-folder" % self.artist_id, {"folder_id": selected or None})

        def ok(res):
            if not self._alive():
                return
            self._end_busy("eagle-save")
            res = res if isinstance(res, dict) else {}
            upd = res.get("artist") if isinstance(res.get("artist"), dict) else None
            if isinstance(upd, dict):
                merged = dict(self.artist)
                merged.update(upd)
                self.artist = merged
            new_id = ""
            if isinstance(upd, dict) and "eagle_folder_id" in upd:
                new_id = str(upd.get("eagle_folder_id") or "").strip()
            elif isinstance(res.get("binding"), dict) and "folder_id" in res.get("binding"):
                new_id = str(res["binding"].get("folder_id") or "").strip()
            elif selected:
                new_id = selected
            self.artist["eagle_folder_id"] = new_id or None
            self._eagle_folder_id = new_id
            # 服务端可能返回最新 folders 列表
            returned = res.get("folders")
            if isinstance(returned, list):
                folders = []
                for f in returned:
                    if not isinstance(f, dict):
                        continue
                    fid = str(f.get("id") or f.get("folder_id") or "").strip()
                    if not fid:
                        continue
                    if f.get("is_root") is True or f.get("root") is True:
                        continue
                    folders.append(f)
                if folders:
                    self._eagle_folders = folders
            self._eagle_state = "ready"
            self._eagle_error = ""
            self._refresh_eagle_ui()
            self._render_left()
            self._notify("Eagle 文件夹关联已保存。" if new_id else "已解除 Eagle 文件夹关联。", "success", 3000)
            self.changed.emit()

        def err(exc):
            if not self._alive():
                return
            self._end_busy("eagle-save")
            self._refresh_eagle_ui()
            self._notify("保存 Eagle 关联失败：" + _error_text(exc), "error", 5600)

        self._async(work, ok, err)

    def _unlink_eagle(self) -> None:
        if self._closed or self._eagle_state != "ready" or self._busy:
            return
        current = str(self._eagle_folder_id or "").strip()
        if not current:
            return
        if not self._begin_busy("eagle-save"):
            return
        self._eagle_unlink_pending = True
        self._update_eagle_controls()

        def work():
            return self.api.post("/api/artists/%s/eagle-folder" % self.artist_id, {"folder_id": None})

        def ok(res):
            if not self._alive():
                return
            self._end_busy("eagle-save")
            res = res if isinstance(res, dict) else {}
            upd = res.get("artist") if isinstance(res.get("artist"), dict) else None
            if isinstance(upd, dict):
                merged = dict(self.artist)
                merged.update(upd)
                self.artist = merged
            self.artist["eagle_folder_id"] = None
            self._eagle_folder_id = ""
            self._eagle_state = "ready"
            self._eagle_error = ""
            self._refresh_eagle_ui()
            self._render_left()
            self._notify("已解除 Eagle 文件夹关联。", "success", 2600)
            self.changed.emit()

        def err(exc):
            if not self._alive():
                return
            self._end_busy("eagle-save")
            self._refresh_eagle_ui()
            self._notify("解除 Eagle 关联失败：" + _error_text(exc), "error", 5600)

        self._async(work, ok, err)

    # ------------------------------------------------------------------ refresh / remove / delete
    def _refresh_artist_info(self) -> None:
        if self._closed or self._busy:
            return
        if not self._begin_busy("refresh-info"):
            return

        def work():
            follow_res = None
            matched = False
            follow_err = ""
            try:
                fol = self.api.following()
                entries = fol.get("entries") if isinstance(fol, dict) else None
                if isinstance(entries, list):
                    target = None
                    for ent in entries:
                        if not isinstance(ent, dict):
                            continue
                        aid = str(ent.get("artist_id") or "").strip()
                        eid = str(ent.get("id") or "").strip()
                        if aid == self.artist_id or (not aid and eid == self.artist_id):
                            target = ent
                            break
                    if target is not None:
                        matched = True
                        entry_id = str(target.get("id") or "").strip()
                        if entry_id:
                            follow_res = self.api.post(
                                "/api/following/refresh", {"ids": [entry_id]}, timeout=180
                            )
            except ApiError as exc:
                if exc.status in (404, 405):
                    follow_err = _error_text(exc)
                else:
                    raise
            detail = self.api.artist(self.artist_id)
            return {"detail": detail, "matched": matched, "follow": follow_res, "follow_err": follow_err}

        def ok(res):
            if not self._alive():
                return
            self._end_busy("refresh-info")
            res = res if isinstance(res, dict) else {}
            detail = res.get("detail")
            if isinstance(detail, dict):
                self._apply_detail_payload(detail, initial=False)
            if res.get("matched"):
                f = res.get("follow") if isinstance(res.get("follow"), dict) else {}
                updated = _to_int(f.get("updated"))
                errors = _to_int(f.get("errors"))
                skipped = _to_int(f.get("skipped"))
                msg = str(f.get("message") or "").strip()
                if errors and not updated and not skipped:
                    self._notify("重抓信息失败：" + (msg or "远程站点未返回更新。"), "error", 5200)
                elif msg:
                    self._notify("重抓信息完成：" + msg, "success" if not errors else "warn", 4200)
                else:
                    self._notify("已重抓并刷新画师信息。", "success", 3000)
            else:
                self._notify("已刷新本地画师信息；关注列表中没有可重抓的来源。", "info", 3600)

        def err(exc):
            if not self._alive():
                return
            self._end_busy("refresh-info")
            self._notify("重抓信息失败：" + _error_text(exc), "error", 5600)

        self._async(work, ok, err)

    def _confirm(self, title: str, text: str, confirm_label: str, destructive: bool = True) -> bool:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning if destructive else QMessageBox.Question)
        box.setWindowTitle(title)
        box.setTextFormat(Qt.PlainText)
        box.setText(text)
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        box.setDefaultButton(QMessageBox.No)
        try:
            box.button(QMessageBox.Yes).setText(confirm_label)
            box.button(QMessageBox.No).setText("取消")
        except Exception:
            pass
        try:
            box.setStyleSheet(
                "QMessageBox { background: %s; } QMessageBox QLabel { color: %s; font-size: 13px; }"
                % (C["surface"], C["text"])
            )
        except Exception:
            pass
        return box.exec_() == QMessageBox.Yes

    def _remove_from_crawler(self) -> None:
        if self._closed or self._busy or self._crawler_running:
            return
        if not self.artist.get("crawler_active"):
            self._notify("该画师当前不在爬虫列表中。", "info")
            return
        name = str(self.artist.get("name") or self.artist_id)
        if not self._confirm(
            "移出爬虫",
            "确定将「%s」移出爬虫列表吗？\n\n"
            "· 清空该画师的爬虫目标\n"
            "· 删除已抓取的作品记录与本地图片\n"
            "· 移出 Eagle 对应条目\n"
            "· 画师档案、标签、收藏等仍会保留，之后可重新添加目标再抓取" % name,
            "移出爬虫",
        ):
            return
        if self._closed or self._crawler_running or not self._begin_busy("remove-crawler"):
            return

        def work():
            return self.api.delete("/api/crawler/" + self.artist_id)

        def ok(res):
            if not self._alive():
                return
            self._end_busy("remove-crawler")
            res = res if isinstance(res, dict) else {}
            upd = res.get("artist") if isinstance(res.get("artist"), dict) else None
            if isinstance(upd, dict):
                merged = dict(self.artist)
                merged.update(upd)
                self.artist = merged
            self.artist["crawler_active"] = False
            self._works = []
            self._crawler_running = False
            self._crawler_state = {}
            self._crawler_notice = None
            if isinstance(self.artist.get("crawler_targets"), dict):
                self.artist["crawler_targets"] = {}
            self._populate_target_inputs(self.artist)
            self._sync_poll_timer()
            self._render_middle(reset_scroll=True)
            self._render_left()
            self._refresh_eagle_ui()
            self._update_controls()
            msg = str(res.get("message") or "已移出爬虫列表，画师档案已保留。")
            self._set_crawler_notice(msg, "ok")
            self._notify(msg, "success", 3600)
            self.changed.emit()
            self._load_detail(quiet=True)

        def err(exc):
            if not self._alive():
                return
            self._end_busy("remove-crawler")
            msg = "移出爬虫失败：" + _error_text(exc)
            self._notify(msg, "error", 5600)
            self._set_crawler_notice(msg, "error")
            self._update_controls()

        self._async(work, ok, err)

    def _delete_artist(self) -> None:
        if self._closed or self._busy or self._crawler_running:
            return
        name = str(self.artist.get("name") or self.artist_id)
        if not self._confirm(
            "删除画师",
            "确定永久删除画师「%s」吗？\n\n"
            "将删除画师档案、关注列表导入记录、本地图片、已抓取的完整作品，以及相关的 Eagle 条目。\n"
            "此操作不可撤销，也无法通过「重抓信息」恢复。" % name,
            "永久删除",
        ):
            return
        if self._closed or self._crawler_running or not self._begin_busy("delete"):
            return

        def work():
            return self.api.delete("/api/artists/" + self.artist_id)

        def ok(res):
            if not self._alive():
                return
            res = res if isinstance(res, dict) else {}
            msg = str(res.get("message") or "画师已删除。")
            warnings = res.get("warnings")
            warn_lines = [str(x) for x in warnings if str(x).strip()] if isinstance(warnings, list) else []
            self._busy.discard("delete")
            self.changed.emit()
            self._closed = True
            try:
                self._crawler_poll_timer.stop()
            except Exception:
                pass
            self._notify(msg, "success", 3600)
            if warn_lines:
                self._notify("删除完成，但有注意事项：" + "；".join(warn_lines[:3]), "warn", 5200)
            self.accept()

        def err(exc):
            if not self._alive():
                return
            self._end_busy("delete")
            self._notify("删除画师失败：" + _error_text(exc), "error", 5600)

        self._async(work, ok, err)

    # ------------------------------------------------------------------ window events
    def keyPressEvent(self, ev) -> None:
        if ev.key() == Qt.Key_Escape:
            ev.accept()
            self.reject()
            return
        if ev.matches(QKeySequence.Copy):
            w = QApplication.focusWidget()
            if w is not None and w is getattr(self, "_bio_label", None):
                try:
                    selected = w.selectedText().replace("\u2029", "\n").strip()
                except Exception:
                    selected = ""
                text = selected or self._bio_full_text
                if text:
                    QApplication.clipboard().setText(text)
                    self._notify("已复制简介文字。", "info", 1800)
                    ev.accept()
                    return
            url = getattr(w, "_copy_url", "") if w is not None else ""
            if url:
                QApplication.clipboard().setText(str(url))
                self._notify("已复制链接地址。", "info", 1800)
                ev.accept()
                return
        super().keyPressEvent(ev)

    def _shutdown_eagle_picker(self) -> None:
        try:
            picker = getattr(self, "eagle_combo", None)
            if picker is not None and hasattr(picker, "shutdown"):
                picker.shutdown()
        except Exception:
            pass

    def closeEvent(self, ev) -> None:
        self._closed = True
        try:
            self._crawler_poll_timer.stop()
        except Exception:
            pass
        self._shutdown_eagle_picker()
        self._detail_seq += 1
        self._eagle_seq += 1
        super().closeEvent(ev)

    def reject(self) -> None:
        self._closed = True
        try:
            self._crawler_poll_timer.stop()
        except Exception:
            pass
        self._shutdown_eagle_picker()
        self._detail_seq += 1
        self._eagle_seq += 1
        super().reject()

    def done(self, r: int) -> None:
        self._closed = True
        try:
            self._crawler_poll_timer.stop()
        except Exception:
            pass
        self._shutdown_eagle_picker()
        super().done(r)


__all__ = ["ArtistDetailDialog"]
