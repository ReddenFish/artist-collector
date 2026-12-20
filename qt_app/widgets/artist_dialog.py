"""画师详情弹窗（Qt 原生三栏）。

左栏：档案摘要（头像/名称/平台/标签/收藏置顶/文件夹/简介/链接/代表作）+ 固定底部操作；
中栏：完整作品网格（懒加载图片、点击查看大图）；
右栏：爬虫目标（保存并开始抓取 / 访问）、Eagle 文件夹关联。

所有网络请求走后台线程 + 主线程回调；真实数据写操作仅在用户点击后触发。
"""
from __future__ import annotations

import re
import time
from string import Template
from typing import Any, Callable, Optional

from PyQt5.QtCore import QEvent, QObject, QPoint, QRect, QSettings, QSize, Qt, QTimer, pyqtSignal, pyqtSlot
from PyQt5.QtGui import QColor, QFont, QKeySequence
from PyQt5.QtWidgets import (
    QApplication, QBoxLayout, QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QMenu, QMessageBox, QProgressBar, QPushButton, QScrollArea, QSizePolicy,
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
QPushButton#dtCollapseBtn {
    background: $surface2; color: $text; border: 1px solid $border;
    border-radius: 8px; padding: 7px 12px; font-weight: 600; font-size: 12.5px;
}
QPushButton#dtCollapseBtn:hover { background: $card_hover; border-color: #3a414b; }
QPushButton#dtCollapseBtn:pressed { background: $card; }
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
QLabel#dtCrawlProgressText { color: $text2; font-size: 11.5px; background: transparent; }
QProgressBar#dtCrawlProgress {
    background: $surface2; border: 1px solid $border_soft; border-radius: 4px;
    height: 8px; text-align: center; color: transparent;
}
QProgressBar#dtCrawlProgress::chunk { background: $accent; border-radius: 3px; }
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
/* 头部三开关（收藏/置顶/大师评级）：699/640 窄宽下收紧左右内边距，
   三个按钮等宽可显示完整文案，同时把左列最小宽压低 18px，避免 640 横向溢出。 */
QWidget#dtHeaderFlags QPushButton[dtRole="toggle"] { padding: 6px 5px; }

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
/* 头部信息带底部：重抓/移出/删除紧凑同排，699 宽左列 210 内也完整显示。 */
QWidget#dtLeftFooter { background: transparent; border-top: 1px solid $border_soft; }
QWidget#dtLeftFooter QPushButton {
    padding: 4px 2px; font-size: 11.5px; font-weight: 600; min-width: 0;
}
QLabel#dtHeaderFieldLabel { color: $text2; font-size: 11.5px; font-weight: 600; background: transparent; }
QPushButton#dtLinkButton[compact="true"] {
    padding: 2px 4px; font-size: 11px; font-weight: 500;
}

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
QPushButton#dtMidRepairBtn {
    background: $surface2; color: $text; border: 1px solid $border;
    border-radius: 7px; padding: 5px 10px; font-weight: 600; font-size: 12px;
}
QPushButton#dtMidRepairBtn:hover { background: $card_hover; border-color: #3a414b; }
QPushButton#dtMidRepairBtn:disabled { color: $muted; }

/* ---- 分类与二级标签编辑（仅插画师详情的左栏） ---- */
QLabel#dtTaxSectionHint { color: $muted; font-size: 11.5px; background: transparent; }
QLabel#dtHintIcon {
    color: $text2; background: $surface2; border: 1px solid $border;
    border-radius: 9px; font-size: 11px; font-weight: 700;
}
QLabel#dtTaxEmptyLabel { color: $dim; font-size: 11.5px; background: transparent; }
QPushButton#dtTaxPoolToggle {
    background: transparent; color: #8cbcff; border: 1px solid $border; border-radius: 8px;
    padding: 5px 10px; font-size: 11.5px; font-weight: 600; text-align: left;
}
QPushButton#dtTaxPoolToggle:hover { background: $surface2; border-color: $accent_line; color: $text; }
QPushButton#dtTaxPoolToggle:checked { background: $accent_soft; border-color: $accent; color: #d7e7ff; }
QPushButton#dtAlbumBadge {
    background: rgba(12, 14, 18, 0.82); color: #ffffff; border: 1px solid rgba(255, 255, 255, 0.22);
    border-radius: 11px; padding: 2px 8px; font-size: 11px; font-weight: 600;
}
QPushButton#dtAlbumBadge:hover { background: rgba(20, 24, 31, 0.94); border-color: $accent_line; }
QPushButton#dtAlbumBadge:focus { border: 1px solid $accent; }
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


def _plain_label(text: str = "", object_name: str = "", wrap: bool = True,
                 selectable: bool = False, parent: Optional[QWidget] = None) -> QLabel:
    lab = QLabel(str(text or ""), parent)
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


def _clear_layout_quiet(layout) -> None:
    """清空布局时先隐藏再脱离父级，避免离屏/重建期间产生瞬时顶层窗口 Show。"""
    if layout is None:
        return
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            try:
                widget.hide()
            except Exception:
                pass
            widget.setParent(None)
            widget.deleteLater()
        elif item.layout() is not None:
            _clear_layout_quiet(item.layout())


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
def _gallery_thumb_ref(work: Any) -> str:
    """画廊缩略图实际加载的 ref。

    Eagle 画廊的 ``image`` 指向原图、``thumb`` 指向缩略图；网格优先用 thumb，
    避免为每张卡片下载原图。没有 thumb 时回退 image；爬虫本地作品保持原行为
    （image 优先）。任何 HTTP 原图的缩略图也优先用 thumb（若后端提供）。
    """
    if not isinstance(work, dict):
        return ""
    image = str(work.get("image") or "").strip()
    thumb = str(work.get("thumb") or "").strip()
    src = str(work.get("source") or "").strip().lower()
    if thumb and (src == "eagle" or image.startswith("http://") or image.startswith("https://")):
        return thumb
    return image or thumb


def _work_source_label(value: Any) -> str:
    """作品来源展示名；Eagle 图库作品统一显示为首字母大写的 "Eagle"。"""
    raw = str(value or "").strip().lower()
    if raw == "eagle":
        return "Eagle"
    return source_label(value) or ""


_WORK_ASPECT_MIN = 0.2
_WORK_ASPECT_MAX = 6.0


def _work_aspect(work: dict) -> float:
    """作品真实宽高比（宽/高）；缺失尺寸回退 4:3，仅对极端值做防炸布局保护。"""
    w = work.get("width") if isinstance(work, dict) else None
    h = work.get("height") if isinstance(work, dict) else None
    try:
        aw, ah = int(w), int(h)
    except Exception:
        aw, ah = 0, 0
    ratio = (aw / ah) if (aw > 0 and ah > 0) else (4.0 / 3.0)
    return max(_WORK_ASPECT_MIN, min(_WORK_ASPECT_MAX, ratio))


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
        # 按作品真实宽高比决定缩略图高度，不再固定 3:2 裁切。
        ih = max(40, int(round(inner / _work_aspect(self._work))))
        self._ih = ih
        self.thumb = AsyncThumb(self, kind="image", radius=8)
        rw, rh = AsyncThumb.fit_request_size(inner, ih)
        self.thumb.set_placeholder(self._store, inner, ih, "image", res_w=rw, res_h=rh)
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
        ref = _gallery_thumb_ref(self._work)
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
    """中栏作品卡片：图片宽度按真实宽高比由 WorkGrid 计算，标题/来源在下，支持相册徽标。"""

    PAD = 7
    TITLE_H = 21
    FOOTER_H = 18
    CHROME = 7 + 8 + 6 + 21 + 3 + 18 + 8  # 上/下留白、间距、标题、页脚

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
        self._image_ref = _gallery_thumb_ref(self._work)
        self._aspect = _work_aspect(self._work)
        self.setObjectName("dtWorkCard")
        self.setProperty("workIndex", self._index)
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
        self.title_label.setFixedHeight(self.TITLE_H)
        lay.addWidget(self.title_label)
        lay.addSpacing(3)
        footer = QWidget(self)
        footer.setObjectName("dtLeftBlock")
        footer.setFixedHeight(self.FOOTER_H)
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(4)
        src = _work_source_label(self._work.get("source")) or "作品"
        date = short_date(self._work.get("date") or self._work.get("created_at"))
        meta = src + (" · " + date if date else "")
        self.meta_label = _plain_label(meta, "dtWorkMeta", wrap=False, parent=footer)
        self.meta_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        fl.addWidget(self.meta_label, 1)
        likes = self._work.get("likes")
        if likes is None:
            likes = self._work.get("bookmarks")
        like_txt = _fmt_likes(likes)
        self.like_label = _plain_label(like_txt, "dtWorkMeta", wrap=False, parent=footer)
        self.like_label.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        fl.addWidget(self.like_label, 0, Qt.AlignRight)
        # 必须先在父布局中就位再显示：无父 QLabel 先 setVisible(True) 会短暂 Show
        # 成一个无标题顶层小窗（用户看到的闪烁极小窗）。
        self.like_label.setVisible(bool(like_txt))
        lay.addWidget(footer)
        self.setAccessibleName("作品：" + title)
        self._album_key = ""
        self.album_count = 0
        self.album_expanded = False
        self.album_badge = QPushButton(self.thumb)
        self.album_badge.setObjectName("dtAlbumBadge")
        self.album_badge.setCursor(Qt.PointingHandCursor)
        self.album_badge.setFocusPolicy(Qt.StrongFocus)
        self.album_badge.setProperty("albumAction", "expand")
        self.album_badge.hide()
        # 初始请求就采用作品真实宽高比，避免首次加载按 4:3 裁切后又被重载。
        init_h = 152
        init_w = max(96, int(round(self._aspect * init_h)) + 2 * self.PAD)
        self.set_card_size(init_w, init_h)

    def set_album_info(self, count: int = 0, expanded: bool = False, is_first: bool = False) -> None:
        """只在相册首卡显示徽标；非首卡或单页隐藏。"""
        self.album_count = max(0, _to_int(count))
        self.album_expanded = bool(expanded)
        show = bool(is_first and self.album_count > 1)
        if show:
            arrow = "▾" if expanded else "▸"
            self.album_badge.setText("相册 · %d  %s" % (self.album_count, arrow))
            self.album_badge.setProperty("albumAction", "collapse" if expanded else "expand")
            self.album_badge.setToolTip("收起本相册" if expanded else "展开本相册（%d 张）" % self.album_count)
            self.album_badge.setAccessibleName(("收起" if expanded else "展开") + "本相册，共 %d 张" % self.album_count)
            self.album_badge.adjustSize()
            self.album_badge.setFixedHeight(24)
            try:
                self.album_badge.style().unpolish(self.album_badge)
                self.album_badge.style().polish(self.album_badge)
            except Exception:
                pass
            self._position_badge()
        self.album_badge.setVisible(show)
        if show:
            self.album_badge.raise_()

    def _position_badge(self) -> None:
        if not hasattr(self, "album_badge") or not self._thumb_ready:
            return
        inner = max(40, self._w - 2 * self.PAD)
        try:
            bw = int(self.album_badge.width() or self.album_badge.sizeHint().width())
            self.album_badge.move(max(4, inner - bw - 6), 6)
        except Exception:
            pass

    def set_card_size(self, width: int, image_h: int) -> None:
        # 宽度下限只保留可绘制的最小值；旧的下限 96 会把极窄长图（如 9:16
        # 在较矮的一行里）硬拉宽，导致显示比例偏离原图。
        w = max(2 * self.PAD + 12, int(round(width)))
        ih = max(60, int(round(image_h)))
        if self._thumb_ready and w == self._w and ih == self._ih:
            return
        self._w = w
        self._ih = ih
        inner = max(12, w - 2 * self.PAD)
        if not self._thumb_ready:
            self._thumb_ready = True
            rw, rh = AsyncThumb.fit_request_size(inner, ih)
            self.thumb.set_placeholder(self._store, inner, ih, "image", res_w=rw, res_h=rh)
        else:
            self.thumb.resize_display(inner, ih)
        self.setFixedSize(w, ih + self.CHROME)
        self._position_badge()
        self.updateGeometry()

    def set_card_width(self, width: int) -> None:
        """兼容旧调用：按 4:3 展示高度计算，仅设置卡片宽度。"""
        w = max(96, int(width))
        inner = max(40, w - 2 * self.PAD)
        self.set_card_size(w, max(60, int(round(inner * 0.75))))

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
    """Eagle 式等高瀑布流（justified rows）：每行同高，图片按真实宽高比分配宽度。

    - 相册按 ``(source, album_id)`` 折叠：默认只显示首卡 + 「相册 · N」徽标；
      徽标是独立按钮，只切换本相册组内成员可见性，不改写 ``_works`` 原始顺序。
    - ``_cards`` 始终是当前可见的卡片（原 raw index 保存在卡片上），缩放只重排
      不重建卡片/缩略图；``append_works`` 只追加新卡。
    """

    GAP = 12
    TARGET_H = 220
    MIN_H = 72
    MAX_H = 360
    PAD = WorkCard.PAD
    CHROME = WorkCard.CHROME

    def __init__(self, store, works: list[dict], on_open: Callable[[int], None],
                 visible_band: Callable[[], tuple], parent=None):
        super().__init__(parent)
        self._store = store
        self._on_open = on_open
        self._visible_band = visible_band
        self._works: list[dict] = [w if isinstance(w, dict) else {} for w in (works or [])]
        self._all_cards: list[WorkCard] = []
        self._cards: list[WorkCard] = []
        self._expanded_albums: set[str] = set()
        self._content_h = self.TARGET_H + self.CHROME
        self._loading_all = False
        self.setObjectName("dtWorkGrid")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        for i, w in enumerate(self._works):
            self._all_cards.append(self._make_card(i, w))
        self._refresh_visibility()

    @staticmethod
    def _album_key(work: dict) -> str:
        if not isinstance(work, dict):
            return ""
        aid = str(work.get("album_id") or "").strip()
        if not aid:
            return ""
        cnt = _to_int(work.get("album_count"))
        if not (bool(work.get("is_album")) or cnt > 1):
            return ""
        return str(work.get("source") or "").strip() + "::" + aid

    def _group_map(self) -> dict:
        groups: dict[str, dict] = {}
        for i, work in enumerate(self._works):
            gk = self._album_key(work)
            if not gk:
                continue
            g = groups.get(gk)
            if g is None:
                g = groups[gk] = {"first": i, "indices": [], "declared": 0}
            g["indices"].append(i)
            g["declared"] = max(g["declared"], _to_int(work.get("album_count")),
                                _to_int(work.get("album_index")) + 1)
        for gk, g in groups.items():
            g["count"] = max(len(g["indices"]), g["declared"])
        return groups

    def _make_card(self, i: int, work: dict) -> WorkCard:
        card = WorkCard(self._store, work, i, self._on_open, self)
        gk = self._album_key(work)
        card._album_key = gk
        if gk:
            card.album_badge.clicked.connect(lambda _c=False, k=gk: self._toggle_album(k))
        return card

    def _refresh_visibility(self) -> None:
        """按相册折叠状态显示/隐藏卡片；不重建任何卡片对象。"""
        groups = self._group_map()
        visible: list[WorkCard] = []
        for i, card in enumerate(self._all_cards):
            gk = self._album_key(self._works[i]) if i < len(self._works) else ""
            if not gk:
                card.set_album_info(0, False, False)
                card.setVisible(True)
                visible.append(card)
                continue
            g = groups.get(gk) or {"first": i, "indices": [i], "count": 1}
            is_first = (i == g["first"])
            expanded = gk in self._expanded_albums
            if is_first:
                card.set_album_info(g["count"], expanded, True)
            else:
                card.set_album_info(0, False, False)
            shown = bool(is_first or expanded)
            card.setVisible(shown)
            if shown:
                visible.append(card)
        self._cards = visible

    def _toggle_album(self, gk: str) -> None:
        if not gk:
            return
        if gk in self._expanded_albums:
            self._expanded_albums.discard(gk)
        else:
            self._expanded_albums.add(gk)
        self._refresh_visibility()
        self._relayout()
        self.updateGeometry()
        QTimer.singleShot(0, self.load_visible)

    def append_works(self, works: list[dict]) -> None:
        """只追加新作品卡片；保留已有卡片对象、展开状态和缩略图。"""
        added = False
        for w in works:
            i = len(self._works)
            data = w if isinstance(w, dict) else {}
            self._works.append(data)
            card = self._make_card(i, data)
            self._all_cards.append(card)
            added = True
        if added:
            self._refresh_visibility()
            self._relayout()
            self.updateGeometry()
            QTimer.singleShot(0, self.load_visible)
        self._loading_all = False

    def hasHeightForWidth(self) -> bool:
        return True

    def sizeHint(self) -> QSize:
        w = self.width() if self.width() > 10 else 600
        return QSize(w, max(1, self.heightForWidth(w)))

    def minimumSizeHint(self) -> QSize:
        return QSize(10, 10)

    def heightForWidth(self, width: int) -> int:
        try:
            _placements, total = self._compute_placements(int(width))
            return max(1, int(total))
        except Exception:
            return max(1, self.TARGET_H + self.CHROME)

    def _compute_placements(self, width: int):
        """返回 [(card, x, y, w, image_h)], total_height。"""
        cards = list(self._cards)
        if not cards:
            return [], 0
        avail = max(120, int(width) - 1)
        gap, pad, target = self.GAP, self.PAD, self.TARGET_H
        rows: list[tuple[list[tuple[WorkCard, float]], float]] = []
        i, n = 0, len(cards)
        prev_h = float(target)
        while i < n:
            row: list[tuple[WorkCard, float]] = []
            sum_r = 0.0
            natural = 0.0
            while i < n:
                c = cards[i]
                r = max(_WORK_ASPECT_MIN, min(_WORK_ASPECT_MAX, float(getattr(c, "_aspect", 4.0 / 3.0))))
                row.append((c, r))
                sum_r += r
                i += 1
                natural = sum_r * target + gap * (len(row) - 1) + 2 * pad * len(row)
                if natural >= avail or len(row) >= 12:
                    break
            last_unfilled = (i >= n and natural < avail)
            if last_unfilled:
                max_h = (avail - gap * (len(row) - 1) - 2 * pad * len(row)) / max(0.01, sum_r)
                if rows:
                    # 中间/末行保持上一行高度，不突然放大；放不下才缩小。
                    h = min(prev_h, max_h)
                else:
                    # 只有一行且未占满：在 MAX_H 内等比放大到铺满可用宽度，
                    # 避免 2–6 张长图缩在左上半区、右侧留下大片空白。
                    h = min(float(self.MAX_H), max_h)
            else:
                h = (avail - gap * (len(row) - 1) - 2 * pad * len(row)) / max(0.01, sum_r)
                h = max(self.MIN_H, min(self.MAX_H, h))
            h = max(60.0, float(h))
            rows.append((row, h))
            prev_h = h
        placements: list[tuple[WorkCard, int, int, int, int]] = []
        y = 0
        for row, h in rows:
            ih = max(60, int(round(h)))
            x = 0
            # 所有卡片都按真实宽高比决定展示宽度，不填满行尾、不拉伸/压窄。
            # 整取宽度可能让一行累计多出 1–3px（例如 6 张卡各 +0.5px 取整），
            # 此时把该行高度减 1px 重算，保证不越出 WorkGrid 右边界。
            widths: list[int] = []
            while True:
                widths = [max(2 * pad + 12, int(round(r * ih)) + 2 * pad) for _card, r in row]
                if sum(widths) + gap * (len(row) - 1) <= avail or ih <= 60:
                    break
                ih -= 1
            for (card, r), w in zip(row, widths):
                # 每张图都按自己的真实宽高比决定展示宽度；不再让行尾卡片硬填满
                # 剩余宽度（宽高比不同时那会把缩略图横向拉宽/压窄）。当行高被
                # MIN_H/MAX_H 夹紧时，右侧留少量空白即可，绝不改变图片比例。
                placements.append((card, x, y, w, ih))
                x += w + gap
            y += ih + self.CHROME + gap
        total = max(0, y - gap)
        return placements, total

    def _relayout(self) -> None:
        width = self.width()
        if width <= 10 or not self._cards:
            return
        placements, total = self._compute_placements(width)
        for card, x, y, w, ih in placements:
            card.set_card_size(w, ih)
            card.move(int(x), int(y))
        self._content_h = int(total)
        self.updateGeometry()
        self.update()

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
class _LeftColumnRouter:
    """把 ``_render_left`` 的 addWidget/addLayout/addStretch 调用分发到横向头部三列。"""

    def __init__(self, owner):
        self._owner = owner

    def _target(self):
        cols = getattr(self._owner, "_left_cols", None) or {}
        key = getattr(self._owner, "_left_cur_col", "a")
        lay = cols.get(key)
        if lay is None:
            lay = cols.get("a") or cols.get("b") or cols.get("c")
        return lay

    def addWidget(self, widget, *args, **kwargs):
        lay = self._target()
        if lay is not None:
            lay.addWidget(widget, *args, **kwargs)

    def addLayout(self, layout, *args, **kwargs):
        lay = self._target()
        if lay is not None:
            lay.addLayout(layout, *args, **kwargs)

    def addStretch(self, stretch: int = 0):
        lay = self._target()
        if lay is not None:
            lay.addStretch(stretch)


class ArtistDetailDialog(QDialog):
    changed = pyqtSignal()

    MIN_W = 620
    MIN_H = 640
    POLL_MS = 2500
    NARROW_BELOW = 960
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
        # 当前中栏作品来源：eagle（eagle_works 非空时优先）或 crawler。
        self._gallery_source = "crawler"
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
        # 抓取进度（GET /api/crawler/status）与 Eagle 同步跟随状态。
        self._crawl_status: dict = {}
        self._crawl_status_error = ""
        self._eagle_follow = False
        self._eagle_grace = False
        # 增量轮询：记录当前作品网格每个卡片对应的作品身份键，未变化时不重建网格/缩略图。
        self._rendered_work_keys: list[tuple] = []
        self._target_rows: dict[str, dict] = {}
        self._target_errors: dict[str, str] = {}
        self._extra_targets: dict[str, list[str]] = {}
        self._targets_dirty = False
        self._targets_populating = False
        self._pixiv_autofill_done = False
        # 后端从导入资料（社交链接/ID）提取的爬虫目标建议；仅自动填入空目标，
        # 用户编辑/清空过的平台与本会话移出爬虫后不再自动回填。
        self._crawler_suggestions: dict = {}
        self._target_user_touched: set[str] = set()
        self._target_suggestions_suppressed = False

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
        self._header_tax_combo = None
        self.tax_chips_host = None
        self.tax_custom_edit = None
        self.tax_save_btn = None
        self.tax_discard_btn = None
        self.tax_error_label = None
        self.tax_selected_label = None
        self.tax_scope_hint = None
        self.tax_reload_btn = None
        self.tax_pool_btn = None
        self.tax_empty_label = None
        self._tax_pool_open = False
        self._tax_chips_scroll = None
        self._tax_custom_row = None
        self._tax_group_widget = None
        self._mid_reps_grid = None

        self._left_built = False
        self._compact_layout = None
        self._body_arrangement = ""
        self._applying_responsive = False
        # 2026-12-19 m19245：画师信息横向置于顶部（左/中/右三列），作品全宽居中，
        # 爬虫与 Eagle 管理在底部且可折叠。
        self._header_mode = True
        self._header_wrap = None
        self._left_cols = None
        self._left_cur_col = "a"
        self._right_collapsed = False
        self._right_user_toggled = False
        self._right_pref_collapsed = None
        self._right_auto_running = False
        self._right_auto_expanded = False
        self._crawler_collapse_btn = None
        # 全局记忆底部爬虫面板折叠状态（无历史值时按窗口高度自动决定）。
        try:
            _stored = QSettings("ArtistCollector", "QtApp").value("artistDialog/crawlerCollapsed", None)
            if _stored is not None:
                if isinstance(_stored, str):
                    _stored = _stored.strip().lower() in ("1", "true", "yes", "on")
                self._right_collapsed = bool(_stored)
                self._right_user_toggled = True
                self._right_pref_collapsed = bool(_stored)
        except Exception:
            pass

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
        self.body = body
        # 三个横向栏框从上到下垂直排列（头部信息带 / 作品区 / 可折叠爬虫区）。
        # 使用 QVBoxLayout 而非 QGridLayout：头部高度以固定高度参与布局，杜绝
        # 头部内容溢出后与作品区重叠（1440/960/699 均不再出现覆盖或错位）。
        self.body_layout = QVBoxLayout(body)
        self.body_layout.setContentsMargins(18, 16, 18, 18)
        self.body_layout.setSpacing(14)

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
        self.left_root = QVBoxLayout(self.left_content)
        self.left_root.setContentsMargins(14, 14, 8, 16)
        self.left_root.setSpacing(12)
        self.left_body = self.left_root
        self.left_scroll.setWidget(self.left_content)
        self.left_scroll.viewport().setStyleSheet("background: transparent;")
        self.left_layout.addWidget(self.left_scroll, 1)

        self.left_footer = QWidget(self.left_frame)
        self.left_footer.setObjectName("dtLeftFooter")
        lf = QHBoxLayout(self.left_footer)
        lf.setContentsMargins(8, 6, 8, 8)
        lf.setSpacing(4)
        self.refresh_btn = make_button("重抓信息", "", "dtRefreshInfoBtn",
                                       "从关注列表重新抓取该画师的最新资料并刷新此页")
        self.refresh_btn.setAccessibleName("重新抓取画师信息")
        self.refresh_btn.setMinimumHeight(30)
        self.refresh_btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.refresh_btn.clicked.connect(self._refresh_artist_info)
        lf.addWidget(self.refresh_btn, 1)
        self.remove_btn = make_button("移出爬虫", "", "dtRemoveCrawlerBtn",
                                      "清空爬虫目标、删除已抓取作品并移出 Eagle（保留画师档案）")
        self.remove_btn.setAccessibleName("移出爬虫列表")
        self.remove_btn.setMinimumHeight(30)
        self.remove_btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.remove_btn.clicked.connect(self._remove_from_crawler)
        lf.addWidget(self.remove_btn, 1)
        self.delete_btn = make_button("删除画师", "", "dtDeleteArtistBtn",
                                      "永久删除画师档案、作品与相关图片（不可恢复）")
        self.delete_btn.setAccessibleName("删除画师档案")
        self.delete_btn.setMinimumHeight(30)
        self.delete_btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.delete_btn.clicked.connect(self._delete_artist)
        lf.addWidget(self.delete_btn, 1)
        self.left_layout.addWidget(self.left_footer)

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
        # 分栏模式下返回与「收起」同效（通知 shell 收起详情栏）；独立弹窗仍走 reject。
        self.back_btn.clicked.connect(self._collapse_or_return)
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
        self.collapse_btn = QPushButton("收起 ›")
        self.collapse_btn.setObjectName("dtCollapseBtn")
        self.collapse_btn.setCursor(Qt.PointingHandCursor)
        self.collapse_btn.setToolTip("收起画师详情面板")
        self.collapse_btn.setAccessibleName("收起画师详情")
        self.collapse_btn.clicked.connect(self._collapse_or_return)
        tl.addWidget(self.collapse_btn, 0, Qt.AlignVCenter)
        return top

    def _collapse_or_return(self) -> None:
        """收起详情：优先交给分栏宿主；无宿主收起接口时按原逻辑关闭弹窗。"""
        if self._closed:
            return
        collapse = getattr(self.shell, "collapse_artist_panel", None) if self.shell is not None else None
        if callable(collapse):
            try:
                collapse()
                return
            except Exception as exc:
                self._notify("收起画师详情失败：" + _error_text(exc), "error")
                self.reject()
                return
        self.reject()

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
        self.mid_title = title
        row.addWidget(title)
        self.mid_count = QLabel("0 件")
        self.mid_count.setObjectName("dtMidCount")
        self.mid_count.setTextFormat(Qt.PlainText)
        row.addWidget(self.mid_count)
        row.addStretch(1)
        self.mid_repair_btn = make_button(
            "重新下载缺失图", "", "dtMidRepairBtn",
            "检查 Eagle 中缺失/损坏的图片：本地有缓存会自动显示，没有的重新下载（目前支持 Pixiv）",
        )
        self.mid_repair_btn.setVisible(False)
        self.mid_repair_btn.clicked.connect(self._redownload_missing)
        row.addWidget(self.mid_repair_btn)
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
        self.crawler_collapse_btn = QPushButton("收起")
        self.crawler_collapse_btn.setObjectName("dtCrawlerCollapseBtn")
        self.crawler_collapse_btn.setCursor(Qt.PointingHandCursor)
        self.crawler_collapse_btn.setToolTip("折叠或展开爬虫与 Eagle 管理")
        self.crawler_collapse_btn.setAccessibleName("折叠或展开爬虫与图片管理")
        self.crawler_collapse_btn.clicked.connect(self._toggle_right_panel)
        row.addWidget(self.crawler_collapse_btn, 0, Qt.AlignVCenter)
        hv.addLayout(row)
        sub = QLabel("配置抓取来源与 Eagle 归档；保存目标后将立即在后台开始抓取。")
        sub.setObjectName("dtRightSub")
        self.right_sub = sub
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
        self.crawl_progress = QProgressBar(self.right_content)
        self.crawl_progress.setObjectName("dtCrawlProgress")
        self.crawl_progress.setTextVisible(False)
        self.crawl_progress.setFixedHeight(8)
        self.crawl_progress.setAccessibleName("抓取进度")
        self.crawl_progress.setToolTip("后台抓取与 Eagle 同步进度")
        self.crawl_progress.setVisible(False)
        self.right_layout.addWidget(self.crawl_progress)
        self.crawl_progress_text = _plain_label("", "dtCrawlProgressText", wrap=True)
        _tone(self.crawl_progress_text, "muted")
        self.crawl_progress_text.setVisible(False)
        self.right_layout.addWidget(self.crawl_progress_text)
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

    def _left_col_width(self, width: Optional[int] = None) -> int:
        """左栏应使用的固定宽度（与 _apply_responsive_widths 的断点保持一致）。"""
        w = int(self.width() if width is None else width)
        if w < self.NARROW_BELOW:
            if w < 700:
                return 256
            if w < 860:
                return 272
            return 300
        if w >= 1320:
            return 380
        if w < self.COMPACT_BELOW:
            return 276
        return 320

    def _arrange_body(self, arrangement: str) -> None:
        """按「头部信息带 / 作品区 / 可折叠爬虫区」垂直重排三个栏框。"""
        lay = self.body_layout
        for widget in (self.left_frame, self.mid_frame, self.right_frame):
            lay.removeWidget(widget)
        lay.addWidget(self.left_frame, 0)
        lay.addWidget(self.mid_frame, 1)
        lay.addWidget(self.right_frame, 0)
        self._body_arrangement = "header_top"

    def _apply_responsive_widths(self) -> None:
        if not hasattr(self, "left_frame") or not hasattr(self, "body_layout"):
            return
        width = self.width()
        narrow = width < self.NARROW_BELOW
        if narrow:
            tier = "narrow_sm" if width < 700 else ("narrow_md" if width < 860 else "narrow_lg")
        elif width >= 1320:
            tier = "wide"
        elif width >= self.COMPACT_BELOW:
            tier = "medium"
        else:
            tier = "compact"
        self._applying_responsive = True
        try:
            if narrow:
                self.body_layout.setContentsMargins(10, 10, 10, 12)
                self.body_layout.setSpacing(8)
            else:
                self.body_layout.setContentsMargins(18, 14, 18, 16)
                self.body_layout.setSpacing(12)
            arrangement = "header_top"
            if arrangement != self._body_arrangement:
                self._arrange_body(arrangement)
            try:
                # 顶部横向信息栏：宽度跟随整行，高度由内容决定（限制上限，超出时内部滚动）。
                self.left_frame.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
                self.left_frame.setMinimumWidth(0)
                self.left_frame.setMaximumWidth(16777215)
                # 作品区与底部爬虫区横跨整行。
                self.mid_frame.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
                self.mid_frame.setMinimumWidth(0)
                self.mid_frame.setMaximumWidth(16777215)
                self.right_frame.setMinimumWidth(0)
                self.right_frame.setMaximumWidth(16777215)
                if not self._right_user_toggled and not self._crawler_running:
                    want_collapsed = int(self.height()) < 1000
                    if want_collapsed != self._right_collapsed:
                        self._right_collapsed = want_collapsed
                self._apply_right_collapse()
            except Exception:
                pass
            changed = tier != self._compact_layout
            self._compact_layout = tier
            if changed and self._left_built and not self._closed:
                self._render_left()
            QTimer.singleShot(0, self._sync_header_band_height)
        finally:
            self._applying_responsive = False

    def _toggle_right_panel(self) -> None:
        """底部「爬虫与图片管理」折叠/展开，并全局记忆用户选择。"""
        self._right_collapsed = not bool(getattr(self, "_right_collapsed", False))
        self._right_user_toggled = True
        self._right_auto_expanded = False
        self._right_pref_collapsed = bool(self._right_collapsed)
        try:
            settings = QSettings("ArtistCollector", "QtApp")
            settings.setValue("artistDialog/crawlerCollapsed", bool(self._right_collapsed))
            settings.sync()
        except Exception:
            pass
        self._apply_right_collapse()
        QTimer.singleShot(0, self._sync_header_band_height)

    def _apply_right_collapse(self) -> None:
        if not hasattr(self, "right_scroll") or not hasattr(self, "right_frame"):
            return
        collapsed = bool(getattr(self, "_right_collapsed", False))
        try:
            self.right_scroll.setVisible(not collapsed)
            if hasattr(self, "right_sub"):
                self.right_sub.setVisible(not collapsed)
            btn = getattr(self, "crawler_collapse_btn", None)
            if btn is not None:
                btn.setText("展开" if collapsed else "收起")
                btn.setToolTip("展开爬虫与 Eagle 管理" if collapsed else "折叠爬虫与 Eagle 管理")
                btn.setAccessibleName("展开爬虫与图片管理" if collapsed else "折叠爬虫与图片管理")
            self.right_frame.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed if collapsed else QSizePolicy.Expanding)
            self.right_frame.setMinimumHeight(0)
            if collapsed:
                self.right_frame.setMaximumHeight(84)
            else:
                self.right_frame.setMaximumHeight(390)
        except Exception:
            pass
        try:
            if getattr(self, "_header_mode", False) and not getattr(self, "_closed", False):
                QTimer.singleShot(0, self._sync_header_band_height)
        except Exception:
            pass

    def _sync_right_auto_expand(self) -> None:
        """抓取进行中自动展开底部爬虫面板；用户手动收起后尊重手动选择。"""
        running = bool(getattr(self, "_crawler_running", False))
        if running and not getattr(self, "_right_auto_running", False):
            self._right_auto_running = True
            self._right_auto_expanded = True
            self._right_user_toggled = False
            self._right_collapsed = False
            self._apply_right_collapse()
        elif not running and getattr(self, "_right_auto_running", False):
            self._right_auto_running = False
            if getattr(self, "_right_auto_expanded", False):
                pref = getattr(self, "_right_pref_collapsed", None)
                if pref is not None:
                    self._right_collapsed = bool(pref)
                    self._right_user_toggled = True
                else:
                    self._right_collapsed = int(self.height()) < 1000
                    self._right_user_toggled = False
                self._apply_right_collapse()
            self._right_auto_expanded = False

    def _header_band_mode(self) -> str:
        """信息带排布：<720 纵向堆叠；720–899 左 A + 右侧 B/C 上下两列；≥900 三列。

        两列模式需要 A(219) + B/C 最小舒适宽(约 480) + 间距/边距 ≈ 740px；低于 720 时
        左侧内容区只有约 680px，继续两列会被 AlwaysOff 的横向滚动条裁切，因此改为堆叠。
        """
        width = int(self.width() or 0)
        if width < 720:
            return "stack"
        if width < 900:
            return "two"
        return "three"

    def _arrange_header_band(self, mode: str) -> None:
        """把 A（身份/标签/操作）、B（文件夹+分类）、C（简介+链接）动态排布。"""
        wrap = getattr(self, "_header_wrap", None)
        cols = getattr(self, "_header_col_widgets", {}) or {}
        if wrap is None or not cols or wrap.layout() is None:
            return
        a, b, c = cols.get("a"), cols.get("b"), cols.get("c")
        if a is None or b is None or c is None:
            return
        lay = wrap.layout()
        for cw in (a, b, c):
            lay.removeWidget(cw)
        for i in range(3):
            try:
                lay.setRowStretch(i, 0)
                lay.setColumnStretch(i, 0)
            except Exception:
                pass
        if mode == "stack":
            lay.addWidget(a, 0, 0, 1, 1)
            lay.addWidget(b, 1, 0, 1, 1)
            lay.addWidget(c, 2, 0, 1, 1)
            lay.setColumnStretch(0, 1)
            lay.setHorizontalSpacing(0)
            lay.setVerticalSpacing(10)
        elif mode == "two":
            # 699–899：左列固定 219（218 是身份/操作区的最小宽度，210 会横向溢 1px）；
            # 右列 flex，B 在上 C 在下。三个开关用等宽 67px 可容纳（大师评级不带前缀
            # 图标，避免 699 宽时把文字压到 71px 裁切；选中态由金色样式区分）。
            lay.addWidget(a, 0, 0, 2, 1)
            lay.addWidget(b, 0, 1, 1, 1)
            lay.addWidget(c, 1, 1, 1, 1)
            lay.setColumnStretch(0, 0)
            lay.setColumnStretch(1, 1)
            lay.setRowStretch(0, 0)
            lay.setRowStretch(1, 1)
            # 640 宽时左列的最小宽度由 A(219)+B 最小宽(376)+列间距+左右边距决定；
            # 间距 8 + 更窄的 wrap/root 边距把总内容宽压到 615px（viewport 618），
            # 避免第三个开关加入后 640 宽出现 9px 横向溢出。
            lay.setHorizontalSpacing(8)
            lay.setVerticalSpacing(8)
        else:
            lay.addWidget(a, 0, 0, 1, 1)
            lay.addWidget(b, 0, 1, 1, 1)
            lay.addWidget(c, 0, 2, 1, 1)
            lay.setColumnStretch(0, 0)
            lay.setColumnStretch(1, 3)
            lay.setColumnStretch(2, 2)
            lay.setHorizontalSpacing(18)
            lay.setVerticalSpacing(0)

    def _sync_header_band_height(self) -> None:
        """顶部信息带高度=内容实际高度（受最小作品区约束），并固定头部高度，杜绝重叠。"""
        if getattr(self, "_closed", False) or not getattr(self, "_header_mode", False):
            return
        wrap = getattr(self, "_header_wrap", None)
        if wrap is None:
            return
        try:
            width = int(self.width() or 0)
            height_dialog = int(self.height() or 0)
            mode = self._header_band_mode()
            cols = getattr(self, "_header_col_widgets", {}) or {}
            # 先在当前宽度下重排，再定列宽和内边距。
            self._arrange_header_band(mode)
            root_m = (5, 6, 3, 4) if mode == "two" else ((10, 8, 8, 8) if mode == "stack" else (12, 10, 10, 10))
            wrap_m = (2, 4, 2, 4) if mode == "two" else ((6, 8, 6, 8) if mode == "stack" else (10, 6, 10, 6))
            try:
                self.left_root.setContentsMargins(*root_m)
                self.left_root.setSpacing(10 if mode == "stack" else (8 if mode == "two" else 10))
            except Exception:
                pass
            lay = wrap.layout()
            if lay is not None:
                try:
                    lay.setContentsMargins(*wrap_m)
                except Exception:
                    pass
            if mode == "stack":
                for col in cols.values():
                    col.setMinimumWidth(0)
                    col.setMaximumWidth(16777215)
                    col.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            elif mode == "two":
                a = cols.get("a")
                if a is not None:
                    a.setFixedWidth(219)
                    a.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
                for key in ("b", "c"):
                    col = cols.get(key)
                    if col is not None:
                        col.setMinimumWidth(0)
                        col.setMaximumWidth(16777215)
                        col.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            else:
                a = cols.get("a")
                if a is not None:
                    a.setFixedWidth(252)
                    a.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
                for key in ("b", "c"):
                    col = cols.get(key)
                    if col is not None:
                        col.setMinimumWidth(0)
                        col.setMaximumWidth(16777215)
                        col.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            # 当前实际可用宽度（滚动条显示前）；用 heightForWidth 计算实际换行高度。
            try:
                inner_w = max(200, int(self.left_frame.width()) - root_m[0] - root_m[2])
            except Exception:
                inner_w = max(200, width - 20 - root_m[0] - root_m[2])
            lay.invalidate()
            lay.activate()
            try:
                wrap.resize(inner_w, max(10, wrap.sizeHint().height()))
                lay.activate()
            except Exception:
                pass
            hfw = -1
            try:
                hfw = int(wrap.heightForWidth(inner_w))
            except Exception:
                hfw = -1
            content_h = hfw if hfw > 0 else int(wrap.sizeHint().height())
            hint = content_h + root_m[1] + root_m[3]
            # 以 QVBox 当前真实的 body 边距/间距、作品区最小高度和底部区最小高度
            # 反推头部上限，不能用固定估值：960×720 时作品区实际最小 279，若仍按
            # 320/47 估算会把头部多算 24px，QVBox 只能压扁作品区并与其重叠。
            top_h = 62
            try:
                bm = self.body_layout.contentsMargins()
                body_v = max(0, int(bm.top()) + int(bm.bottom()))
                gap = max(0, int(self.body_layout.spacing()))
            except Exception:
                body_v, gap = (22 if width < 960 else 30), (8 if width < 960 else 12)
            try:
                mid_min = int(self.mid_frame.minimumSizeHint().height())
            except Exception:
                mid_min = 0
            if mid_min <= 40:
                mid_min = 200 if height_dialog < 760 else 320
            try:
                right_real = int(self.right_frame.minimumSizeHint().height())
            except Exception:
                right_real = 0
            if right_real <= 0:
                right_real = 47 if bool(getattr(self, "_right_collapsed", True)) else 180
            # 右边框自身 2px 不被 QFrame.minimumSizeHint 计入时补上，留 2px 余量防止取整误差。
            max_h = height_dialog - top_h - body_v - 2 * gap - mid_min - right_real - 2
            max_h = max(190, int(max_h))
            # QScrollArea 的 viewport 比外框少 2px 边框；外框按 hint+2 给足，
            # 避免内容刚好等于外框时冒出 2px 级滚动条/横向重排。
            height = max(190, min(int(hint) + 2, max_h))
            self.left_frame.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            self.left_frame.setMinimumHeight(height)
            self.left_frame.setMaximumHeight(height)
            # 窄高窗口里，"头部内容全露 + 作品区/底部区按自然高度" 超过可用高度时，
            # QVBoxLayout 会把作品区/底部区压到某个下限后仍保留左栏 Fixed 高度，导致
            # left_frame 溢出盖住 mid_frame（960×720、640×800 的 footer/链接被挡）。
            # 此时显式把三段高度都定为可容纳的总和：头部始终拿完整内容高度，剩余
            # 空间由作品区与底部区按比例共享（各自内部滚动），不再依赖 QVBox 的不足分配。
            collapsed = bool(getattr(self, "_right_collapsed", False))
            try:
                # 先还原作品区/底部区的弹性，避免上一次窄高适配留下的 Fixed 高度沿用。
                self.mid_frame.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
                self.mid_frame.setMinimumHeight(0)
                self.mid_frame.setMaximumHeight(16777215)
                self.right_frame.setSizePolicy(
                    QSizePolicy.Expanding,
                    QSizePolicy.Fixed if collapsed else QSizePolicy.Expanding,
                )
                self.right_frame.setMinimumHeight(0)
                self.right_frame.setMaximumHeight(84 if collapsed else 390)
                available = max(0, height_dialog - top_h - body_v - 2 * gap)
                # available 已扣除两段 gap；头部拿满后，剩下的就是 mid + right 的合计高度。
                remaining = available - height
                tight = False
                mid_h = 0
                right_h = 0
                if collapsed:
                    # 底部区折叠时自然分配已足够（mid 弹性占满剩余）；仅在极端矮窗时兜底。
                    if remaining < 250:
                        right_h = 45
                        mid_h = max(120, remaining - right_h)
                        tight = True
                elif remaining < 440:
                    # 展开的底部区与作品区各占一半，最低给底部区 130；头部高度不参与压缩。
                    right_h = max(130, min(230, remaining // 2))
                    mid_h = max(120, remaining - right_h)
                    tight = True
                if tight:
                    self.mid_frame.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
                    self.mid_frame.setMinimumHeight(mid_h)
                    self.mid_frame.setMaximumHeight(mid_h)
                    self.right_frame.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
                    self.right_frame.setMinimumHeight(right_h)
                    self.right_frame.setMaximumHeight(right_h)
                self._body_fit_tight = tight
            except Exception:
                self._body_fit_tight = False
            try:
                self.left_root.activate()
                self.body_layout.invalidate()
                self.body_layout.activate()
            except Exception:
                pass
            self._header_band_height = height
            self._header_band_content_hint = int(hint)
        except Exception:
            pass

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        if getattr(self, "_applying_responsive", False):
            return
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

    def _ensure_header_band(self) -> None:
        """构建顶部信息带的三列容器（身份/标签、文件夹/分类、简介/链接）。

        列由 `_arrange_header_band` 按宽度动态排布（≥900 三列，620–899 两列，<620 堆叠）。
        """
        if self._header_wrap is not None:
            return
        wrap = QWidget(self.left_content)
        wrap.setObjectName("dtHeaderBand")
        wrap.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        row = QGridLayout(wrap)
        row.setContentsMargins(12, 8, 12, 8)
        row.setSpacing(18)
        cols: dict[str, QVBoxLayout] = {}
        self._header_col_widgets = {}
        for key, stretch in (("a", 0), ("b", 3), ("c", 2)):
            colw = QWidget(wrap)
            colw.setObjectName("dtHeaderCol" + key.upper())
            colw.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
            if key == "a":
                colw.setMinimumWidth(240)
                colw.setMaximumWidth(270)
            lay = QVBoxLayout(colw)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(8)
            cols[key] = lay
            self._header_col_widgets[key] = colw
        self.left_root.addWidget(wrap)
        self._header_wrap = wrap
        self._left_cols = cols

    def _detach_left_footer(self) -> None:
        """在清空列布局前把持久底部操作区取出，避免随子控件一起销毁。"""
        footer = getattr(self, "left_footer", None)
        if footer is None:
            return
        layouts = [getattr(self, "left_layout", None)]
        layouts.extend(list((getattr(self, "_left_cols", None) or {}).values()))
        for lay in layouts:
            if lay is None:
                continue
            try:
                lay.removeWidget(footer)
            except Exception:
                pass
        try:
            footer.hide()
        except Exception:
            pass

    def _render_left(self, reset_scroll: bool = False) -> None:
        if not hasattr(self, "left_body"):
            return
        width = self.width()
        compact = width < self.COMPACT_BELOW or bool(getattr(self, "_header_mode", False))
        left_w = self._left_col_width(width)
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
        self.tax_pool_btn = None
        self.tax_empty_label = None
        self._tax_chips_scroll = None
        self._tax_custom_row = None
        self._tax_group_widget = None
        self._tax_chips_layout = None
        self._tax_chip_buttons = {}
        self._tax_chip_meta = {}
        self._detach_left_footer()
        if getattr(self, "_header_mode", False):
            self._ensure_header_band()
            self.left_body = _LeftColumnRouter(self)
            for col in (self._left_cols or {}).values():
                _clear_layout_quiet(col)
        else:
            self.left_body = self.left_root
            _clear_layout_quiet(self.left_root)
        artist = self.artist
        name = str(artist.get("name") or "未命名画师").strip() or "未命名画师"
        platform = str(artist.get("platform") or "").strip()
        avatar_ref = str(artist.get("avatar") or "").strip()
        self._left_cur_col = "a"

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

        # ---- 主标签 / 细分标签（仅旧非头部模式保留）----
        # 头部模式（宽屏）不再重复展示只读 chips：标签信息统一由下方的
        # 「分类与细分标签」编辑区承载，避免同一信息出现两遍、挤占头部高度。
        if not bool(getattr(self, "_header_mode", False)):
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
        flags_host = QWidget(self.left_content)
        flags_host.setObjectName("dtHeaderFlags")
        frow = QHBoxLayout(flags_host)
        frow.setContentsMargins(0, 0, 0, 0)
        frow.setSpacing(8)
        for field, normal_text, active_text, tooltip in (
            ("is_favorite", "☆ 收藏", "★ 已收藏", "收藏或取消收藏该画师"),
            ("is_pinned", "◇ 置顶", "◆ 已置顶", "置顶或取消置顶该画师"),
            ("is_master", "大师评级", "已评大师", "标记或取消该画师的大师评级（与收藏/置顶独立）"),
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
        self.left_body.addWidget(flags_host)

        # ---- 所属文件夹（头部模式下与主分类同行，节省 699 宽纵向空间）----
        self._left_cur_col = "b"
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
        if getattr(self, "_header_mode", False):
            meta = QWidget(self.left_content)
            meta.setObjectName("dtHeaderMetaRow")
            mh = QHBoxLayout(meta)
            mh.setContentsMargins(0, 0, 0, 0)
            mh.setSpacing(6)
            flab = _plain_label("所属文件夹", wrap=False)
            flab.setObjectName("dtHeaderFieldLabel")
            mh.addWidget(flab)
            mh.addWidget(self.folder_combo, 1)
            mlab = _plain_label("主分类", wrap=False)
            mlab.setObjectName("dtHeaderFieldLabel")
            mh.addWidget(mlab)
            hint_icon = QLabel("?", meta)
            hint_icon.setObjectName("dtHintIcon")
            hint_icon.setFixedSize(18, 18)
            hint_icon.setAlignment(Qt.AlignCenter)
            hint_icon.setToolTip(
                "主分类与细分标签独立保存，不会改写 style_tags。"
                "细分标签只显示已标记项；点「＋ 添加细分标签」展开全部可选标签。"
            )
            hint_icon.setAccessibleName("分类说明：细分标签只显示已标记项，点添加细分标签展开全部")
            mh.addWidget(hint_icon, 0, Qt.AlignVCenter)
            combo = ArrowComboBox(meta)
            combo.setObjectName("dtTaxMainCombo")
            combo.setMinimumHeight(34)
            combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            combo.setAccessibleName("主分类")
            combo.setToolTip("修改画师的主分类；点击「保存分类」后写入档案")
            combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(4)
            self._populate_tax_main_combo(combo)
            combo.currentIndexChanged.connect(self._on_tax_main_changed)
            self._header_tax_combo = combo
            self.tax_main_combo = combo
            mh.addWidget(combo, 1)
            self.left_body.addWidget(meta)
            self.left_body.addWidget(self.folder_hint)
        else:
            self.left_body.addWidget(self._left_section_row("所属文件夹"))
            self.left_body.addWidget(self.folder_combo)
            self.left_body.addWidget(self.folder_hint)

        # ---- 主分类 / 二级分类标注（仅改 main_tag / sub_tags，不动 style_tags） ----
        self._render_taxonomy_section()

        # ---- 简介 ----
        self._left_cur_col = "c"
        header_mode = bool(getattr(self, "_header_mode", False))
        bio = " ".join(str(artist.get("bio") or "").split()).strip()
        self._bio_full_text = bio
        bio_head = self._left_section_row("简介")
        bio_limit = 52 if header_mode else 120
        bio_toggle = None
        if bio and len(bio) > bio_limit:
            bio_toggle = QPushButton("收起简介" if self._bio_expanded else "展开全文")
            bio_toggle.setObjectName("dtBioToggle")
            bio_toggle.setCursor(Qt.PointingHandCursor)
            bio_toggle.setAccessibleName("展开或收起画师简介")
            bio_toggle.clicked.connect(self._toggle_bio)
            if header_mode:
                # 头部模式把「展开全文」并入“简介”标题行，省出一整行高度。
                bh_lay = bio_head.layout()
                if bh_lay is not None:
                    bh_lay.addWidget(bio_toggle)
        self.left_body.addWidget(bio_head)
        if bio:
            show_bio = bio if self._bio_expanded or len(bio) <= bio_limit else bio[:bio_limit].rstrip() + "…"
            bio_lab = _plain_label(show_bio, "dtBio", wrap=True, selectable=True)
            bio_lab.setAlignment(Qt.AlignTop | Qt.AlignLeft)
            bio_lab.setAccessibleName("画师简介")
            if header_mode:
                bio_lab.setToolTip(bio)
            self._bio_label = bio_lab
            self.left_body.addWidget(bio_lab)
            if bio_toggle is not None and not header_mode:
                self.left_body.addWidget(bio_toggle)
        else:
            self.left_body.addWidget(_plain_label("暂无简介", "dtEmptyLine", wrap=True))

        # ---- 社交链接 ----
        links = _collect_links(artist)
        if links:
            self.left_body.addWidget(self._left_section_row("社交链接", str(len(links))))
            link_grid = None
            if header_mode:
                # 头部两列模式下社交链接压成两列小字按钮，避免挤占纵向空间。
                link_host = QWidget(self.left_content)
                link_host.setObjectName("dtHeaderLinks")
                link_host.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
                link_grid = QGridLayout(link_host)
                link_grid.setContentsMargins(0, 0, 0, 0)
                link_grid.setHorizontalSpacing(4)
                link_grid.setVerticalSpacing(2)
                link_grid.setColumnStretch(0, 1)
                link_grid.setColumnStretch(1, 1)
                self.left_body.addWidget(link_host)
            for idx, (label, url) in enumerate(links):
                host = _host_of(url)
                text = f"{label} · {host}" if (label and label != host) else host
                text_limit = 20 if header_mode else 46
                if len(text) > text_limit:
                    text = text[:text_limit - 1] + "…"
                b = QPushButton(text)
                b.setObjectName("dtLinkButton")
                if header_mode:
                    b.setProperty("compact", "true")
                    b.setMinimumHeight(24)
                    b.setMaximumHeight(28)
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
                if header_mode and link_grid is not None:
                    link_grid.addWidget(b, idx // 2, idx % 2)
                else:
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
        # 固定操作区（重抓信息 / 移出爬虫 / 删除画师）在头部模式下放在身份列底部。
        if getattr(self, "_header_mode", False) and getattr(self, "_left_cols", None):
            for lay in self._left_cols.values():
                try:
                    lay.removeWidget(self.left_footer)
                except Exception:
                    pass
            a_lay = self._left_cols["a"]
            # A 列自己吃掉剩余高度，避免档案头被 QGridLayout 拉伸后把底部操作区
            # 顶出信息带（699 宽时曾把 footer 挤到 viewport 之外）。
            a_lay.addStretch(1)
            a_lay.addWidget(self.left_footer)
            self.left_footer.show()
        self._populate_folder_combo()
        self._sync_flag_buttons()
        self._sync_left_actions()
        self._sync_taxonomy_controls()
        if old_val:
            QTimer.singleShot(0, lambda v=old_val: self._restore_left_scroll(v))
        QTimer.singleShot(0, self._sync_header_band_height)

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
            "is_master": ("已评大师", "大师评级", "标记或取消该画师的大师评级（与收藏/置顶独立）"),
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
            if field == "is_master":
                btn.setAccessibleName("取消大师评级" if checked else "大师评级画师")
            else:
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
        header_mode = bool(getattr(self, "_header_mode", False))
        section = self._left_section_row("分类与标签")
        if header_mode:
            section.setVisible(False)
        self.left_body.addWidget(section)
        panel = QWidget(self.left_content)
        panel.setObjectName("dtTaxSection")
        panel.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        v = QVBoxLayout(panel)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(5 if header_mode else 7)

        intro = _plain_label(
            "主分类与细分标签独立保存，不会改写现有的 style_tags（风格标签）。"
            "在下方自由选择或添加，点击「保存分类」后写入档案；先手动分类保存，"
            "再试用 DSH 自动分类（仅处理未分类 / 未标注的画师）。",
            "dtTaxSectionHint", wrap=True,
        )
        intro.setVisible(False)
        v.addWidget(intro)

        if header_mode and getattr(self, "_header_tax_combo", None) is not None:
            # 头部模式：主分类下拉已与「所属文件夹」并入同一行。
            self.tax_main_combo = self._header_tax_combo
        else:
            main_row = QHBoxLayout()
            main_row.setContentsMargins(0, 0, 0, 0)
            main_row.setSpacing(8)
            main_lab = _plain_label("主分类", wrap=False)
            main_lab.setObjectName("dtTaxRowLabel")
            main_lab.setMinimumWidth(42)
            main_row.addWidget(main_lab)
            hint_icon = QLabel("?", panel)
            hint_icon.setObjectName("dtHintIcon")
            hint_icon.setFixedSize(18, 18)
            hint_icon.setAlignment(Qt.AlignCenter)
            hint_icon.setToolTip(
                "细分标签只显示已标记项；点「＋ 添加细分标签」展开全部可选标签。"
                "先选择主分类/细分标签并保存；DSH 自动分类只处理未分类/未标注画师，"
                "不会改写 style_tags。"
            )
            hint_icon.setAccessibleName("分类说明：细分标签只显示已标记项，点添加细分标签展开全部")
            main_row.addWidget(hint_icon, 0, Qt.AlignVCenter)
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
        scope.setVisible(False)
        v.addWidget(scope)

        pool_btn = make_button("＋ 添加细分标签", "", "dtTaxPoolToggle", "展开全部可选细分标签")
        pool_btn.setCheckable(True)
        pool_btn.setAccessibleName("添加细分标签（展开全部可选标签）")
        pool_btn.clicked.connect(self._on_tax_pool_toggle)
        self.tax_pool_btn = pool_btn
        if not header_mode:
            v.addWidget(pool_btn, 0, Qt.AlignLeft)

        empty_lab = _plain_label("未标记细分标签", "dtTaxEmptyLabel", wrap=False)
        self.tax_empty_label = empty_lab
        v.addWidget(empty_lab)

        chips_host = QWidget(panel)
        chips_host.setObjectName("dtTaxChipsHost")
        chips_host.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        chips_lay = QVBoxLayout(chips_host)
        chips_lay.setContentsMargins(0, 0, 0, 0)
        chips_lay.setSpacing(9)
        self.tax_chips_host = chips_host
        self._tax_chips_layout = chips_lay
        # 头部模式不再给已选细分再套一层 QScrollArea：内嵌滚动区会先按自身
        # sizeHint 计算 FlowLayout，把 3 个已选标签折成多行并裁切第 3 个；
        # 直接随内容撑开，整条信息带由外层 left_scroll 统一滚动（仅超上限时）。
        v.addWidget(chips_host)
        self._rebuild_tax_chips()

        selected = _plain_label("", "dtTaxSelectedLabel", wrap=True)
        self.tax_selected_label = selected
        if header_mode:
            selected.setVisible(False)
        v.addWidget(selected)

        custom_w = QWidget(panel)
        custom_w.setObjectName("dtTaxCustomRow")
        self._tax_custom_row = custom_w
        custom_row = QHBoxLayout(custom_w)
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
        v.addWidget(custom_w)

        custom_hint = _plain_label(
            "细分标签集合不再分内容题材 / 画风：可自由选择内置标签或添加自定义标签，点击标签即选中/取消；"
            "已选标签可再次点击取消，取消后可随时重新添加。自定义标签只接受普通文字，"
            "单个标签最多 16 字，已选总数最多 10 个。",
            "dtTaxCustomHint", wrap=True,
        )
        custom_hint.setVisible(False)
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
        if header_mode:
            # 两列/三列紧凑头部：把「＋ 添加细分标签」与保存操作并排，省一整行。
            footer.addWidget(pool_btn, 0)
        save_hint = _plain_label("保存后立即写入档案并保留 style_tags。", "dtTaxSaveHint", wrap=True)
        save_hint.setVisible(False)
        footer.addWidget(save_hint)
        footer.addStretch(1)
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
        self._tax_group_widget = gw
        gv = QVBoxLayout(gw)
        gv.setContentsMargins(0, 0, 0, 0)
        gv.setSpacing(5)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(6)
        glab = _plain_label(title, "dtTaxGroupLabel", wrap=False)
        glab.setVisible(False)
        head.addWidget(glab)
        if key in ("subject", "style", "all", "custom", "saved"):
            tip = _plain_label("可多选 · 可自定义", "dtTaxGroupCount", wrap=False)
            tip.setVisible(False)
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
            _clear_layout_quiet(layout)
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
        QTimer.singleShot(0, self._sync_header_band_height)

    def _rebuild_tax_chips_after_deselect(self) -> None:
        if self._closed:
            return
        self._rebuild_tax_chips()
        self._sync_taxonomy_controls()

    def _on_tax_pool_toggle(self) -> None:
        if self._closed:
            return
        self._tax_pool_open = not bool(getattr(self, "_tax_pool_open", False))
        self._sync_taxonomy_controls()
        QTimer.singleShot(0, self._sync_header_band_height)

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
                if draft_count == 0 and not dirty:
                    selected.setText("未标记 · 可点「＋ 添加细分标签」选择")
                else:
                    bits = ["已选 %d / %d 个细分标签" % (draft_count, MAX_SUB_TAGS)]
                    if custom_count:
                        bits.append("其中自定义 %d 个" % custom_count)
                    if dirty:
                        bits.append("有未保存更改")
                    selected.setText(" · ".join(bits))
            except RuntimeError:
                pass

        pool_open = bool(getattr(self, "_tax_pool_open", False))
        for lab, btn in list(self._tax_chip_buttons.items()):
            try:
                key = _tax_key(lab)
                btn.setVisible(bool(pool_open or key in selected_keys))
                if not (pool_open or key in selected_keys):
                    btn.setEnabled(False)
            except RuntimeError:
                continue
        grp = getattr(self, "_tax_group_widget", None)
        if grp is not None:
            try:
                grp.setVisible(bool(pool_open or draft_count))
            except RuntimeError:
                grp = None
        empty = getattr(self, "tax_empty_label", None)
        if empty is not None:
            try:
                empty.setVisible(bool(not pool_open and draft_count == 0))
            except RuntimeError:
                pass
        crow = getattr(self, "_tax_custom_row", None)
        if crow is not None:
            try:
                crow.setVisible(bool(pool_open))
            except RuntimeError:
                pass
        pbtn = getattr(self, "tax_pool_btn", None)
        if pbtn is not None:
            try:
                pbtn.blockSignals(True)
                pbtn.setChecked(bool(pool_open))
                pbtn.blockSignals(False)
                pbtn.setText("收起标签池" if pool_open else "＋ 添加细分标签")
                pbtn.setToolTip("收起可选标签，只显示已标记项" if pool_open else "展开全部可选细分标签")
                pbtn.setAccessibleName("收起细分标签池" if pool_open else "添加细分标签（展开全部可选标签）")
            except RuntimeError:
                pass
        host = getattr(self, "tax_chips_host", None)
        if host is not None and bool(getattr(self, "_header_mode", False)):
            try:
                # 只有展开标签池或已有选择时才保留 chips 区域；空态显示“未标记细分标签”。
                host.setVisible(bool(pool_open or draft_count or self._tax_loading))
                if host.isVisibleTo(self):
                    host.updateGeometry()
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
        if bool(getattr(self, "_header_mode", False)):
            QTimer.singleShot(0, self._sync_header_band_height)

    def _on_tax_discard(self) -> None:
        if self._closed or not self._tax_loaded or self._tax_loading or "taxonomy" in self._busy:
            return
        if not self._tax_is_dirty():
            return
        self._tax_draft_main = self._tax_saved_main
        self._tax_draft_subs = list(self._tax_saved_subs)
        self._tax_pool_open = False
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
                for key, field in (
                    ("is_favorite", "is_favorite"), ("is_pinned", "is_pinned"),
                    ("is_master", "is_master"), ("folder", "folder_id"),
                ):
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
            self._tax_pool_open = False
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
        if field not in ("is_favorite", "is_pinned", "is_master"):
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
            elif field == "is_pinned":
                self._notify("已置顶画师。" if new else "已取消置顶。", "success", 2000)
            else:
                self._notify("已标记为大师评级画师。" if new else "已取消大师评级。", "success", 2000)
            self.changed.emit()

        def err(exc):
            if not self._alive():
                return
            self.artist[field] = old
            self._end_busy(field)
            self._update_controls()
            prefix = {
                "is_favorite": "保存收藏状态失败：",
                "is_pinned": "保存置顶状态失败：",
                "is_master": "保存大师评级失败：",
            }.get(field, "保存状态失败：")
            self._notify(prefix + _error_text(exc), "error", 5000)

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

    @staticmethod
    def _work_key(work: Any) -> tuple:
        """作品卡片展示字段的身份键；任何会影响卡片内容的字段变化都会触发重建。"""
        if not isinstance(work, dict):
            return ()
        return tuple(str(work.get(k) if work.get(k) is not None else "") for k in (
            "id", "work_id", "key", "eagle_item_id", "image", "thumb",
            "url", "page_url", "source", "title",
            "date", "created_at", "likes", "bookmarks", "width", "height",
            "album_id", "album_index", "album_count", "is_album",
        ))

    @staticmethod
    def _abs_media_ref(ref: Any, base_url: str) -> str:
        """把后端相对的 /api/... 媒体 ref 补成绝对 HTTP URL；已绝对的原样返回。"""
        text = str(ref or "").strip()
        if not text:
            return ""
        if text.startswith("http://") or text.startswith("https://"):
            return text
        if text.startswith("/api/") or text.startswith("api/"):
            base = str(base_url or "").rstrip("/")
            if base:
                return base + "/" + text.lstrip("/")
        return text

    def _normalize_eagle_works(self, raw: Any) -> list[dict]:
        """清洗 Eagle 画廊作品：绝对 URL、来源标识、按 work key 去重。"""
        if not isinstance(raw, list):
            return []
        base = str(getattr(self.api, "base_url", "") or "")
        out: list[dict] = []
        seen: set[tuple] = set()
        for item in raw:
            if not isinstance(item, dict):
                continue
            work = dict(item)
            if not str(work.get("source") or "").strip():
                work["source"] = "eagle"
            work["image"] = self._abs_media_ref(work.get("image"), base)
            work["thumb"] = self._abs_media_ref(work.get("thumb"), base)
            key = self._work_key(work)
            if any(key):
                if key in seen:
                    continue
                seen.add(key)
            out.append(work)
        return out

    def _apply_detail_payload(self, res: Any, initial: bool = False,
                              poll: bool = False, keep_running: Optional[bool] = None) -> None:
        res = res if isinstance(res, dict) else {}
        was_running = bool(self._crawler_running)
        old_eagle_folder_id = str(self._eagle_folder_id or "")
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
            if "is_master" in self._busy:
                merged["is_master"] = self.artist.get("is_master")
            if "folder" in self._busy:
                merged["folder_id"] = self.artist.get("folder_id")
        self.artist = merged
        self.detail = res
        raw_suggestions = res.get("crawler_suggestions")
        self._crawler_suggestions = dict(raw_suggestions) if isinstance(raw_suggestions, dict) else {}
        self._rep_works = self._extract_reps(self.artist)
        self._detail_loaded = True
        self._detail_loading = False
        self._detail_error = ""

        raw_works = res.get("crawler_works")
        crawler_works = [w for w in raw_works if isinstance(w, dict)] if isinstance(raw_works, list) else []
        eagle_works = self._normalize_eagle_works(res.get("eagle_works"))
        if eagle_works:
            incoming_works = eagle_works
            gallery_source = "eagle"
        else:
            # eagle_works 缺失/为空/不可用时保持现有 crawler_works（或代表作）行为。
            incoming_works = crawler_works
            gallery_source = "crawler"
        old_works = self._works if isinstance(self._works, list) else []
        old_keys = [self._work_key(w) for w in old_works]
        new_keys = [self._work_key(w) for w in incoming_works]
        incremental = bool(poll and not initial and self._work_grid is not None)
        same_source = getattr(self, "_gallery_source", "crawler") == gallery_source
        same_works = incremental and same_source and new_keys == old_keys
        append_works = (incremental and same_source and len(new_keys) > len(old_keys)
                        and new_keys[:len(old_keys)] == old_keys)
        if same_works:
            # 保持原有作品 dict、卡片与已加载缩略图原样，避免每 2.5 秒整网格重建导致闪烁。
            self._works = old_works
        else:
            self._works = incoming_works
        self._gallery_source = gallery_source
        state = res.get("crawler_state") if isinstance(res.get("crawler_state"), dict) else {}
        self._crawler_state = state
        if keep_running is not None:
            # 全局 /api/crawler/status 是任务是否仍在运行的权威来源。
            self._crawler_running = bool(keep_running)
        elif "running" in state:
            self._crawler_running = bool(state.get("running"))
        else:
            self._crawler_running = False if initial else self._crawler_running
        self._eagle_folder_id = str(self.artist.get("eagle_folder_id") or "").strip()

        # 详情刷新（含爬虫完成后的静默刷新）只在不覆盖用户未保存分类编辑时同步草稿。
        if not poll and "taxonomy" not in self._busy and not self._tax_is_dirty():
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
        if not poll or initial:
            # 轮询时左栏（头像/简介/链接/分类编辑区/代表作）完全不动。
            self._render_left(reset_scroll=bool(initial))
        if append_works:
            self._work_grid.append_works(incoming_works[len(old_works):])
            self._rendered_work_keys = new_keys
            self._update_mid_header()
        elif same_works:
            self._update_mid_header()
        else:
            self._render_middle(reset_scroll=bool(initial))
        if not poll or initial or old_eagle_folder_id != self._eagle_folder_id:
            # Eagle 下拉只在关联文件夹变化时刷新（刷新会重建选择器并关闭已打开的弹层）。
            self._refresh_eagle_ui()
        self._update_controls()
        if initial:
            QTimer.singleShot(0, self._load_visible_works)
        if not poll or was_running != self._crawler_running:
            self.changed.emit()

    def _update_mid_header(self) -> None:
        if not hasattr(self, "mid_count"):
            return
        n = len(self._works)
        platform = platform_label(self.artist.get("platform")) if self.artist.get("platform") else "未知来源"
        eagle_mode = bool(n) and getattr(self, "_gallery_source", "crawler") == "eagle"
        if hasattr(self, "mid_repair_btn"):
            busy = bool(getattr(self, "_redownload_busy", False))
            self.mid_repair_btn.setVisible(eagle_mode and self._detail_loaded)
            self.mid_repair_btn.setEnabled(not busy and self.api is not None)
            self.mid_repair_btn.setText("正在补回…" if busy else "重新下载缺失图")
        if hasattr(self, "mid_title"):
            self.mid_title.setText("Eagle 作品" if eagle_mode else "完整作品")
        reps = self._rep_source()
        if not n and reps:
            self.mid_count.setText("代表作 %d 件" % len(reps))
            self.mid_sub.setText("来自 %s · 暂无完整爬虫作品 · 点击图片查看大图" % platform)
            return
        if eagle_mode:
            self.mid_count.setText("Eagle · %d 件" % n)
            if self._detail_error and not self._detail_loaded:
                self.mid_sub.setText("Eagle 图库 · 暂时无法读取")
            elif self._crawler_running:
                self.mid_sub.setText("Eagle 图库 · 正在后台抓取，完成后会自动刷新")
            elif self._detail_loaded:
                self.mid_sub.setText("来自 Eagle 图库 · 点击图片查看大图")
            else:
                self.mid_sub.setText("来自 Eagle 图库 · 正在载入…")
            return
        self.mid_count.setText("%d 件" % n)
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

    def _redownload_missing(self) -> None:
        """检查 Eagle 画廊中缺失/损坏的图片：本地缓存自动兜底，缺失的重新下载。"""
        if self._closed or self.api is None or getattr(self, "_redownload_busy", False):
            return
        if getattr(self, "_gallery_source", "crawler") != "eagle":
            return
        self._redownload_busy = True
        self._update_mid_header()

        def work():
            return self.api.post("/api/artists/%s/redownload-missing" % self.artist_id, {})

        def ok(res):
            self._redownload_busy = False
            if not self._alive():
                return
            res = res if isinstance(res, dict) else {}
            checked = int(res.get("checked") or 0)
            healthy = int(res.get("healthy") or 0)
            cached = int(res.get("cached") or 0)
            got = int(res.get("redownloaded") or 0)
            renamed = int(res.get("renamed") or 0)
            failed = res.get("failed") or []
            if res.get("ok") is False:
                msg = str(res.get("message") or "读取 Eagle 失败")
                self._notify("补回失败：" + msg, "error", 6000)
            elif not (cached or got or failed or renamed):
                self._notify("Eagle 画廊检查完成：%d 张图片均正常。" % checked, "ok", 4000)
            else:
                parts = []
                if renamed:
                    parts.append("修复 %d 张文件名异常（Eagle 刷新后可见）" % renamed)
                if cached:
                    parts.append("%d 张使用本地缓存恢复" % cached)
                if got:
                    parts.append("重新下载 %d 张" % got)
                if failed:
                    parts.append("%d 张仍需处理" % len(failed))
                text = "已检查 %d 张（正常 %d 张）：%s。" % (checked, healthy, "，".join(parts))
                if failed:
                    first = failed[0]
                    text += " 例：%s（%s）" % (str(first.get("title") or first.get("item_id") or "")[:28], str(first.get("reason") or "")[:60])
                self._notify(text, "ok" if not failed else "info", 6500)
            self._load_detail(quiet=True)

        def err(exc):
            self._redownload_busy = False
            if not self._alive():
                return
            self._update_mid_header()
            self._notify("补回缺失图失败：" + _error_text(exc), "error", 6000)

        self._async(work, ok, err)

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
        self._rendered_work_keys = []
        self._mid_reps_cards = []
        self._mid_reps_grid = None
        _clear_layout_quiet(self.mid_layout)
        # WorkGrid 使用 heightForWidth：内容高度变化会让滚动条出现/消失，宽度随之
        # 变化，进而改变卡片列宽与高度；当内容刚好在视口高度附近时会形成
        # “滚动条出现→变窄→变矮→滚动条消失→变宽→变高”的无限重排（960×700
        # 下仅 2 件作品即可触发）。有作品时固定预留右侧 10px 滚动条槽位，切断反馈。
        self.mid_scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarAlwaysOn if self._works else Qt.ScrollBarAsNeeded)
        self._update_mid_header()
        reps = self._rep_source()
        if self._works:
            grid = WorkGrid(self.images, self._works, self._open_work, self._visible_band, self.mid_content)
            self._work_grid = grid
            self.mid_layout.addWidget(grid)
            self.mid_layout.addStretch(1)
        elif reps:
            # m18620：没有完整作品时，代表作占中间栏（不放在左栏，也不再显示空状态）。
            self.mid_layout.addWidget(self._make_middle_reps())
            self.mid_layout.addStretch(1)
        elif self._detail_loading and not self._detail_loaded:
            self.mid_layout.addWidget(self._make_state_widget(
                "正在加载完整作品…", "正在读取画师档案与爬虫作品，请稍候。"
            ))
        elif self._detail_error and not self._detail_loaded:
            self.mid_layout.addWidget(self._make_state_widget(
                "完整作品加载失败", "加载画师资料失败：" + self._detail_error, retry=True
            ))
        elif self._detail_loaded:
            self.mid_layout.addWidget(self._make_empty_works())
        else:
            self.mid_layout.addWidget(self._make_state_widget(
                "正在加载完整作品…", "正在读取画师档案与爬虫作品，请稍候。"
            ))
        self._rendered_work_keys = [self._work_key(w) for w in self._works if isinstance(w, dict)]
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
        """兼容旧测试保留构建，但 m18620 起代表作显示在中间栏，左栏不再展示。

        `_left_reps_cards` 仍被历史回归用例读取；构建后强制隐藏，用户界面只保留
        中栏 `dtMidReps` 中的代表作。
        """
        if self._closed or self.left_reps_host is None or self.left_reps_layout is None:
            return
        _clear_layout_quiet(self.left_reps_layout)
        cards: list[MiniWorkCard] = []
        self._left_reps_cards = cards
        reps = self._rep_works or self._extract_reps(self.artist)
        try:
            self.left_reps_host.setVisible(False)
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
        left_w = self._left_col_width(width)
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
        try:
            self.left_reps_host.setVisible(False)
        except Exception:
            pass

    def _rep_source(self) -> list[dict]:
        """当前代表作来源：后端 detail 的 rep_works 优先，其次列表/档案自带摘要。"""
        reps = self._rep_works or self._extract_reps(self.artist)
        return [w for w in reps if isinstance(w, dict)]

    def _make_middle_reps(self) -> QWidget:
        """中间栏代表作（无完整作品时）：复用等高瀑布流；1 件不拉伸、同高左对齐。"""
        reps = self._rep_source()
        self._mid_reps_cards = []
        self._mid_reps_grid = None
        w = QWidget(self.mid_content)
        w.setObjectName("dtMidReps")
        w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 6, 0, 8)
        v.setSpacing(10)
        head = QWidget(w)
        hl = QHBoxLayout(head)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(6)
        lab = _plain_label("代表作", "dtSectionHeading", wrap=False)
        hl.addWidget(lab)
        hl.addStretch(1)
        hint = _plain_label("%d 件 · 点击查看大图" % len(reps), wrap=False)
        hint.setProperty("dtRole", "hint")
        hl.addWidget(hint)
        v.addWidget(head)
        if not reps:
            return w
        grid_host = QWidget(w)
        grid_host.setObjectName("dtMidRepsGrid")
        grid_host.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        gl = QVBoxLayout(grid_host)
        gl.setContentsMargins(0, 0, 0, 0)
        gl.setSpacing(0)
        grid = WorkGrid(self.images, reps[:8], self._open_rep, self._visible_band, grid_host)
        gl.addWidget(grid)
        self._mid_reps_grid = grid
        self._mid_reps_cards = list(grid._cards)
        v.addWidget(grid_host)
        QTimer.singleShot(0, grid._relayout)
        QTimer.singleShot(0, grid.load_visible)
        return w

    def _open_rep(self, index: int) -> None:
        index = int(index)
        reps = self._rep_source()
        if index < 0 or index >= len(reps):
            return
        try:
            if self.shell is not None and hasattr(self.shell, "open_viewer") and callable(self.shell.open_viewer):
                self.shell.open_viewer(reps, index)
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
    def _suggested_target_values(self, platform: str, artist: dict) -> list[str]:
        """从后端建议中取该平台的有效目标；用户触碰过/移出爬虫后不再建议。"""
        if self._target_suggestions_suppressed or platform in self._target_user_touched:
            return []
        suggestions = getattr(self, "_crawler_suggestions", None)
        if not isinstance(suggestions, dict):
            suggestions = {}
        if not suggestions and isinstance(artist, dict):
            embedded = artist.get("crawler_suggestions")
            if isinstance(embedded, dict):
                suggestions = embedded
        raw_vals = suggestions.get(platform) if isinstance(suggestions, dict) else None
        vals = raw_vals if isinstance(raw_vals, (list, tuple)) else ([raw_vals] if isinstance(raw_vals, str) else [])
        out: list[str] = []
        for val in vals:
            if not isinstance(val, str):
                continue
            text = val.strip()
            if not text:
                continue
            norm = normalize_target(platform, text) or text
            if norm and not target_error(platform, norm) and norm not in out:
                out.append(norm)
        return out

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
                auto_filled = False
                if not first:
                    # 仅对「抓取目标为空」且用户未编辑/清空过的平台自动填入导入资料建议，
                    # 避免逐平台抓取或清空后又被轮询悄悄填回。
                    suggested = self._suggested_target_values(p, artist)
                    if suggested:
                        first = suggested[0]
                        auto_filled = True
                        for sv in suggested[1:]:
                            if sv and sv != first and sv not in extras:
                                extras.append(sv)
                row["edit"].blockSignals(True)
                row["edit"].setText(first)
                row["edit"].blockSignals(False)
                if extras:
                    self._extra_targets[p] = extras
                if auto_filled:
                    row["edit"].setToolTip(
                        "已根据导入资料自动填入建议的 %s 目标；可修改、清空（清空后不再自动回填），或直接保存抓取。%s" % (
                            PLATFORM_LABELS.get(p, p),
                            ("\n另有 %d 个建议目标，保存时会一并保留。" % len(extras)) if extras else "",
                        )
                    )
                else:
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
        # 用户主动编辑/清空过 Pixiv 目标，或刚把画师移出爬虫：不再用 pixiv_id 回填，
        # 否则“清空后不再回填”的承诺会被这条旧自动填充路径打破。
        if self._target_suggestions_suppressed or "pixiv" in self._target_user_touched:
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
        # Pixiv 的 pixiv_id 可能存的是非数字 handle（如 komachan_ai），而抓取目标需要数字 ID。
        # 只要 artist.id 是 pixiv_<digits>，就优先用这个稳定的数字后缀自动填入空目标；
        # 非数字 handle 不再阻塞自动填充。已有目标已在上面提前返回，不会被覆盖。
        raw_pixiv_id = str(self.artist.get("pixiv_id") or "").strip()
        suffix_match = re.fullmatch(r"pixiv_(\d{1,20})", str(self.artist_id or "").strip(), re.IGNORECASE)
        if suffix_match:
            raw_pixiv_id = suffix_match.group(1)
        if not raw_pixiv_id:
            return
        norm = normalize_target("pixiv", raw_pixiv_id)
        if not norm or target_error("pixiv", norm):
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
        # 用户主动编辑/清空该平台后，轮询与刷新都不再回填建议值。
        self._target_user_touched.add(platform)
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

    _FAILED_RESULT_STATES = ("error", "failed", "failure", "cancelled", "canceled", "stopped")

    def _crawl_own_result(self) -> dict:
        st = self._crawl_status if isinstance(self._crawl_status, dict) else {}
        results = st.get("results") if isinstance(st.get("results"), dict) else {}
        own = results.get(self.artist_id)
        return own if isinstance(own, dict) else {}

    @staticmethod
    def _result_after_start(result: dict, status: dict) -> bool:
        """旧任务的结果（updated_at 早于本次 started_at）不能当作本次进度。"""
        if not isinstance(result, dict) or not result:
            return False
        updated = str(result.get("updated_at") or "").strip()
        started = str(status.get("started_at") or "").strip()
        if not updated:
            return False
        if started:
            return updated >= started
        return True

    def _crawl_failures(self) -> int:
        st = self._crawl_status if isinstance(self._crawl_status, dict) else {}
        results = st.get("results") if isinstance(st.get("results"), dict) else {}
        count = 0
        for entry in results.values():
            if not isinstance(entry, dict):
                continue
            if str(entry.get("status") or "").lower() not in ("error", "failed", "failure"):
                continue
            updated = str(entry.get("updated_at") or "").strip()
            started = str(st.get("started_at") or "").strip()
            if started and updated and updated < started:
                continue
            count += 1
        if not count and st.get("last_error") and not st.get("running"):
            count = 1
        return count

    def _render_crawler_progress(self) -> None:
        """右栏进度条 + 阶段文本；只更新既有控件，不重建任何布局。"""
        bar = getattr(self, "crawl_progress", None)
        txt = getattr(self, "crawl_progress_text", None)
        if bar is None or txt is None:
            return
        running = bool(self._crawler_running)
        st = self._crawl_status if isinstance(self._crawl_status, dict) else {}
        if not running:
            bar.setVisible(False)
            if self._eagle_follow:
                txt.setText("Eagle 同步中：正在把已抓取的作品同步到 Eagle 文件夹…")
                _tone(txt, "accent")
                txt.setVisible(True)
            elif self._eagle_grace:
                txt.setText("抓取已完成，正在等待 Eagle 同步启动…")
                _tone(txt, "muted")
                txt.setVisible(True)
            else:
                txt.setText("")
                txt.setVisible(False)
            return

        cur = st.get("current") if isinstance(st.get("current"), dict) else {}
        cur_id = str(cur.get("artist_id") or "")
        cur_name = str(cur.get("artist_name") or "").strip()
        msg = str(cur.get("message") or "").strip()
        phase = str(cur.get("phase") or "").strip()
        done = _to_int(cur.get("done"))
        total = _to_int(cur.get("total"))
        if total <= 0 and msg:
            m = re.search(r"(\d+)\s*/\s*(\d+)", msg)
            if m:
                done, total = int(m.group(1)), int(m.group(2))
        own = self._crawl_own_result()
        own_current = cur_id == self.artist_id
        own_done = own_current and bool(self._result_after_start(own, st))

        parts: list[str] = []
        pct = -1
        if own_current:
            phase_text = msg or phase or "正在抓取"
            parts.append("阶段：" + phase_text)
            if total > 0:
                parts.append("已处理 %d / %d" % (done, total))
                pct = max(0, min(100, int(round(done * 100.0 / total))))
            else:
                parts.append("已处理 %d · 总数统计中" % done)
        elif cur_id:
            if own_done or (own and own.get("status") in ("ok", "success") and self._result_after_start(own, st)):
                cnt = _to_int(own.get("count"))
                parts.append("本画师抓取已完成%s，正在等待队列收尾" % ("（%d 件）" % cnt if cnt else ""))
            else:
                parts.append("排队等待：后台正在处理其他画师%s" % ("（%s）" % cur_name if cur_name else ""))
        else:
            # 任务已启动但尚未上报 current：先展示可用的阶段信息。
            state = self._crawler_state if isinstance(self._crawler_state, dict) else {}
            state_running = bool(state.get("running")) or str(state.get("status") or "").lower() in ("running", "queued", "pending")
            # 刚点开始、首次 status 轮询尚未返回时，本地 `_crawler_state` 可能还是上一轮
            # 的“已完成”快照；不能把旧文案当成本轮进度。此时给出与所选平台一致的
            # 乐观阶段，下一次 status 返回后由 `current` 的真实阶段覆盖。
            platform = str(self.artist.get("platform") or "").strip()
            platform_name = PLATFORM_LABELS.get(platform, platform or "画师")
            optimistic = "正在抓取 %s 作品…" % platform_name
            fallback = (msg or phase
                        or (str(state.get("message") or "").strip() if state_running else "")
                        or optimistic)
            parts.append("阶段：" + fallback)
            parts.append("已处理 — · 总数统计中")

        parts.append("失败 %d" % self._crawl_failures())
        eagle = st.get("eagle") if isinstance(st.get("eagle"), dict) else {}
        if eagle.get("running"):
            parts.append("Eagle 同步中")
        if self._crawl_status_error:
            parts.append("状态刷新暂时失败，正在自动重试" + ("（显示上次进度）" if st else ""))
        text = " · ".join(parts)
        txt.setText(text)
        _tone(txt, "accent" if st else "muted")
        txt.setVisible(True)
        if pct >= 0:
            bar.setRange(0, 100)
            bar.setValue(pct)
            bar.setAccessibleDescription("%d / %d" % (done, total))
            bar.setVisible(True)
        else:
            bar.setVisible(False)

    def _render_crawler_notice(self) -> None:
        if not hasattr(self, "crawl_status") or self._closed:
            return
        running = bool(self._crawler_running)
        badge = getattr(self, "crawler_running_badge", None)
        if badge is not None:
            badge.setVisible(running)
        self._render_crawler_progress()
        if running:
            state = self._crawler_state if isinstance(self._crawler_state, dict) else {}
            msg = str(state.get("message") or "").strip()
            text = "正在后台抓取完整作品… 完成后会自动刷新作品列表。"
            if msg and ("抓取" in msg or "同步" in msg or "正在" in msg) and len(msg) <= 100:
                text = "正在抓取：" + msg if not msg.startswith("正在") else msg
            if self._crawl_status_error:
                # 状态接口短暂失败时，保留详情里的运行提示，同时把“正在重试”说清楚。
                text += "（状态刷新暂时失败，正在自动重试）"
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

    def _reset_crawl_tracking(self) -> None:
        """新一轮抓取开始（或 409 接管）时清掉上一轮进度/Eagle 跟随状态。"""
        self._crawl_status = {}
        self._crawl_status_error = ""
        self._eagle_follow = False
        self._eagle_grace = False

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
                self._reset_crawl_tracking()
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
            # 启动/保存爬虫目标只更新右栏表单与按钮状态；不要整栏重建左栏，
            # 否则头像/代表作/分类 chips 会在每次点击开始时无谓闪烁。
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
                # 409 表示本次请求被拒绝、任务并未启动：不能把本画师伪装成“正在抓取”，
                # 否则后台补入库/其他任务占用期间会一直显示进行中。只展示真实错误文案。
                self._crawler_running = False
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
                self._reset_crawl_tracking()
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
            # 同逐平台抓取：保持左栏既有控件与已加载缩略图，局部刷新控件即可。
            self._update_top_bar()
            self._update_controls()
            self.changed.emit()

        def err(exc):
            if not self._alive():
                return
            self._end_busy("targets")
            msg = _error_text(exc)
            if isinstance(exc, ApiError) and (exc.code == "crawler_busy" or exc.status == 409):
                # 同上：409 表示未启动，保持非运行状态并显示服务端说明。
                self._crawler_running = False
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
        if self._crawler_running or self._eagle_follow or self._eagle_grace:
            if not timer.isActive():
                timer.start()
        else:
            timer.stop()
        self._sync_right_auto_expand()

    def _apply_eagle_follow(self, was_following: bool, just_completed: bool = False) -> None:
        """抓取完成且服务端已触发 Eagle 同步时继续跟随，避免把同步误报为已完成。"""
        st = self._crawl_status if isinstance(self._crawl_status, dict) else {}
        has_eagle = isinstance(st.get("eagle"), dict)
        eagle = st.get("eagle") if has_eagle else {}
        eagle_running = bool(eagle.get("running"))
        eagle_triggered = bool(eagle.get("triggered"))
        if just_completed:
            if eagle_running:
                self._eagle_follow = True
                self._eagle_grace = False
            elif was_following:
                self._eagle_follow = False
                self._eagle_grace = False
            elif has_eagle and not eagle_triggered:
                # 自动同步是异步启动的：在下一轮状态里确认 running/triggered 后决定是否继续跟随。
                self._eagle_grace = True
            return
        if not st:
            return
        if was_following and not eagle_running:
            self._eagle_follow = False
            self._eagle_grace = False
            self._notify("Eagle 同步已结束，请在 Eagle 同步面板查看结果。", "info", 3600)
        elif eagle_running:
            self._eagle_follow = True
            self._eagle_grace = False
        elif self._eagle_grace:
            if eagle_triggered:
                self._eagle_grace = False
                self._notify("Eagle 同步已结束，请在 Eagle 同步面板查看结果。", "info", 3600)
        # 跟随状态可能刚变化；立即刷新「Eagle 同步中」进度文本，避免完成瞬间被隐藏。
        self._render_crawler_notice()

    def _poll_crawler(self) -> None:
        if self._closed or self._poll_inflight:
            return
        if not (self._crawler_running or self._eagle_follow or self._eagle_grace):
            return
        if any(k in self._busy for k in ("targets", "crawl", "delete", "remove-crawler", "refresh-info")):
            return
        self._poll_inflight = True

        def work():
            # 详情 + 全局抓取状态；状态接口失败不拖垮详情刷新（可自动重试）。
            res = self.api.artist(self.artist_id)
            getter = getattr(self.api, "crawler_status", None) or getattr(self.api, "crawler", None)
            status = None
            status_err: Any = "__unsupported__"
            if callable(getter):
                try:
                    status = getter()
                    status_err = None
                except Exception as exc:  # noqa: BLE001 - 错误在主线程展示
                    status_err = exc
            return {"res": res, "status": status, "status_err": status_err}

        def ok(payload):
            self._poll_inflight = False
            if not self._alive():
                return
            payload = payload if isinstance(payload, dict) else {}
            res = payload.get("res") if isinstance(payload.get("res"), dict) else {}
            raw_status = payload.get("status")
            status_err = payload.get("status_err")
            if isinstance(raw_status, dict) and raw_status.get("ok", True) is not False:
                self._crawl_status = raw_status
                self._crawl_status_error = ""
            elif status_err == "__unsupported__":
                self._crawl_status_error = ""
            else:
                if status_err is None and isinstance(raw_status, dict):
                    status_err = raw_status.get("error") or raw_status.get("message") or "状态接口暂时不可用"
                self._crawl_status_error = _error_text(status_err) if isinstance(status_err, (Exception, ApiError)) else str(status_err or "状态接口暂时不可用")
                if self._crawl_status:
                    self._crawl_status = dict(self._crawl_status)
                    self._crawl_status["running"] = bool(self._crawler_running)

            was_running = bool(self._crawler_running)
            was_following = bool(self._eagle_follow)
            state = res.get("crawler_state") if isinstance(res.get("crawler_state"), dict) else {}
            if was_running:
                if self._crawl_status and not self._crawl_status_error:
                    st_raw = self._crawl_status
                    if st_raw.get("running"):
                        cur = st_raw.get("current") if isinstance(st_raw.get("current"), dict) else {}
                        cur_id = str(cur.get("artist_id") or "")
                        own = self._crawl_own_result()
                        if cur_id == self.artist_id or not cur_id:
                            still = True
                        elif self._result_after_start(own, st_raw) and str(own.get("status") or "").lower() not in ("running", "pending", "queued"):
                            still = False
                        else:
                            still = True
                    else:
                        still = False
                else:
                    still = bool(state.get("running")) if "running" in state else False
            else:
                # 仅跟随 Eagle 同步时，不要被另一个新任务的全局 running 误触发为“本画师又在抓取”。
                still = False

            self._apply_detail_payload(res, initial=False, poll=True, keep_running=bool(still))
            completed = was_running and not self._crawler_running
            if completed:
                own = self._crawl_own_result() if self._crawl_status else {}
                st = str(state.get("status") or "").lower()
                msg = str(state.get("message") or "").strip()
                if self._crawl_status and own and self._result_after_start(own, self._crawl_status):
                    st = str(own.get("status") or "").lower()
                    msg = str(own.get("message") or msg).strip()
                elif self._crawl_status and not msg:
                    st = "error" if self._crawl_status.get("last_error") else "ok"
                    msg = str(self._crawl_status.get("last_error") or "").strip()
                if st in self._FAILED_RESULT_STATES:
                    # 失败/取消的任务不再等待 Eagle 自动同步，结束轮询并给出明确提示。
                    self._eagle_follow = False
                    self._eagle_grace = False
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
                    self._apply_eagle_follow(was_following=was_following, just_completed=True)
                self._sync_poll_timer()
                self._update_controls()
            elif still and not self._crawler_running:
                # 状态尚未反映出刚启动的任务：继续保持轮询
                self._crawler_running = True
                self._sync_poll_timer()
                self._update_controls()
            elif not self._crawler_running:
                # just_completed 分支可能已在上面结束跟随并提示过，这里按当前真实状态避免重复 toast。
                self._apply_eagle_follow(was_following=bool(self._eagle_follow), just_completed=False)
                self._render_crawler_notice()
                self._sync_poll_timer()

        def err(exc):
            self._poll_inflight = False
            if not self._alive():
                return
            if self._crawler_running or self._eagle_follow or self._eagle_grace:
                msg = "抓取仍在进行，状态同步暂时失败（稍后自动重试）：" + _error_text(exc)
                if self._crawler_running:
                    self._crawler_notice = (msg, "warn")
                else:
                    self._crawl_status_error = _error_text(exc)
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
            # 关联变化可能让后端返回/移除 eagle_works；静默重取详情并切换画廊来源。
            self._load_detail(quiet=True)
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
            self._load_detail(quiet=True)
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
            # 移出爬虫后本会话不再自动回填导入资料建议目标；用户仍可手动填写。
            self._target_suggestions_suppressed = True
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
