"""关注列表页面（Qt 原生界面）。

数据流（全部走 ``shell.run_async``，不阻塞 GUI 线程）：
- 进入页面 / 手动刷新：GET ``/api/following``（679 条在本地过滤、分页，每页 40 行）。
- 加入档案：单行 POST ``/api/following/import`` ``{"ids":[id]}``；批量按 40 位/批（契约 ≤ 80）。
- 更新预览图：单行 POST ``/api/following/refresh``；批量 4 位/批（契约 1–8），带进度与取消；
  未入档条目由后端先自动建档再抓预览；小红书（preview_supported=false）禁用并排除。
- 重试失败：对当前筛选内 preview_error 非空的条目逐批 refresh（4 位/批）。
- 待采集（未入档）：快捷分段「待采集 · 未入档」只列出 in_archive=false 的条目，叠加平台/搜索筛选；
  「更新预览与信息」仅对当前筛选出的未入档且支持预览的条目按 4 位/批 refresh（后端先自动
  加入档案再抓预览），完成后重拉列表，已入档条目自动移出待采集视图。
- 移除记录：确认后 POST ``/api/following/remove``（只移除关注记录，不删档案/预览）。
- 任何写操作完成后都重拉 following 并 ``shell.refresh_meta()``，使顶栏角标/档案数据同步。

页面对外关键 objectName（供自动化/评审）：
followingTitle / followingSubtitle / followingReload / followingUpdated /
followingStatTotal / followingStatNew / followingStatArchived / followingStatFailed /
followingQuickTabs / followingQuick_all / followingQuick_new / followingQuick_archived /
followingQuick_failed / followingPendingBanner / followingPendingTitle /
followingPendingCount / followingPendingHint / followingPendingEmpty /
followingRefreshPending / followingPendingViewAll / followingPendingClearFilters /
followingPlatformTabs / followingPlatform_<key> / followingStatusFilter / followingSearch /
followingFilterSummary / followingRetryAll / followingRefreshAll / followingImportAll /
followingProgress / followingProgressLabel / followingProgressDetail / followingProgressBar /
followingCancel / followingErrorBanner / followingScroll / followingList /
followingEmpty / followingErrorState / followingLoadingState / followingPagination /
followingPrevPage / followingNextPage / followingPageInfo / followingFootnote。
"""
from __future__ import annotations

import math
import time
from typing import Any

from PyQt5.QtCore import QSize, Qt, QTimer
from PyQt5.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QProgressBar,
    QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from .base import BasePage
from ..theme import C
from ..progress_hub import progress_hub
from ..widgets.common import clear_layout, fmt_count, make_button
from ..widgets.following_row import (
    ElidedLabel, FollowingRow, XHS_NOTE, fmt_time, normalize_following,
)


PAGE_SIZE = 40
REFRESH_BATCH = 4       # 契约：refresh 每请求 1–8 条；产品要求 4 位/批
IMPORT_BATCH = 40       # 契约：import 每请求 ≤ 80 条；40 位/批留余量
STATUS_OPTIONS = [
    ("all", "全部"),
    ("new", "未入档"),
    ("archived", "已入档"),
    ("failed", "抓取失败"),
]
QUICK_OPTIONS = [
    ("all", "全部", "total"),
    ("new", "待采集 · 未入档", "new_count"),
    ("archived", "已入档", "archived_count"),
    ("failed", "抓取失败", "failed_count"),
]
BATCH_LABELS = {"import": "加入档案", "refresh": "更新预览", "retry": "重试失败"}
PENDING_BATCH_LABEL = "更新预览与信息"

FOLLOWING_QSS = f"""
QLabel#followingTitle {{ color: {C['text']}; font-size: 26px; font-weight: 700; }}
QLabel#followingSubtitle {{ color: {C['muted']}; font-size: 13px; }}
QLabel#followingUpdated {{ color: {C['dim']}; font-size: 12px; }}
QPushButton#followingReload {{
    background: {C['surface']}; border: 1px solid {C['border']}; border-radius: 8px;
    padding: 6px 14px; color: {C['text2']}; font-size: 12px; font-weight: 500;
}}
QPushButton#followingReload:hover {{ background: {C['card_hover']}; border-color: #3a404a; color: {C['text']}; }}
QPushButton#followingReload:pressed {{ background: {C['surface2']}; }}
QPushButton#followingReload:disabled {{ color: {C['dim']}; background: {C['bg_soft']}; border-color: {C['border_soft']}; }}

QFrame#followingStats {{ background: {C['bg_soft']}; border: 1px solid {C['border_soft']}; border-radius: 12px; }}
QFrame[fgsep="true"] {{ background: {C['border_soft']}; border: none; }}
QLabel#followingStatCaption {{ color: {C['muted']}; font-size: 12px; }}
QLabel#followingStatValue {{ font-size: 26px; font-weight: 700; }}
QLabel#followingStatUnit {{ color: {C['dim']}; font-size: 11px; }}

QWidget#followingPlatformTabs {{ background: transparent; }}
QPushButton[ftab="true"] {{
    background: transparent; border: 1px solid transparent; border-radius: 8px;
    color: {C['muted']}; padding: 5px 12px; font-size: 12px; font-weight: 500;
}}
QPushButton[ftab="true"]:hover {{ color: {C['text']}; background: {C['surface2']}; }}
QPushButton[ftab="true"][active="true"] {{
    color: #eaf2ff; background: #2b486f; border: 1px solid #4d79b8; font-weight: 700;
}}
QPushButton[ftab="true"][active="true"]:hover {{ color: #ffffff; background: #34568a; border-color: #5d8bc9; }}

QWidget#followingQuickTabs {{ background: transparent; }}
QLabel#followingQuickHint {{ color: {C['dim']}; font-size: 11px; }}
QPushButton[quick="true"] {{
    background: #1b1e24; border: 1px solid #2c313b; border-radius: 9px;
    color: {C['muted']}; padding: 6px 14px; font-size: 13px; font-weight: 600;
}}
QPushButton[quick="true"]:hover {{ background: #242933; color: {C['text']}; border-color: #3a4150; }}
QPushButton[quick="true"][active="true"] {{
    color: #f2f7ff; background: #27405f; border: 1px solid #4d79b8; font-weight: 700;
}}
QPushButton[quick="true"][active="true"]:hover {{ background: #2f4c73; border-color: #5d8bc9; }}
QPushButton[quick="true"][pendingquick="true"][active="false"] {{
    color: #f0c27a; background: #2a2219; border-color: #5b4a28;
}}
QPushButton#followingQuick_new[active="true"] {{
    color: #ffe3ad; background: #4a3318; border: 1px solid #b58135; font-weight: 700;
}}
QPushButton#followingQuick_new[active="true"]:hover {{ background: #5a3f1e; border-color: #d39a49; }}
QPushButton#followingQuick_archived[active="true"] {{
    color: #c5f5df; background: #1e3a30; border-color: #3f8a6b;
}}
QPushButton#followingQuick_archived[active="true"]:hover {{ background: #24483b; border-color: #4fa07c; }}
QPushButton#followingQuick_failed[active="true"] {{
    color: #ffd0d0; background: #402225; border-color: #a9555a;
}}
QPushButton#followingQuick_failed[active="true"]:hover {{ background: #4b272b; border-color: #c26b70; }}
QPushButton[quick="true"]:disabled {{
    color: {C['dim']}; background: {C['bg_soft']}; border-color: {C['border_soft']};
}}

QLabel#followingToolbarLabel {{ color: {C['muted']}; font-size: 12px; }}
QComboBox#followingStatusFilter {{ font-size: 12px; padding: 5px 24px 5px 10px; }}
QLineEdit#followingSearch {{ font-size: 12px; padding: 5px 10px; }}
QLabel#followingFilterSummary {{ color: {C['dim']}; font-size: 12px; }}

QPushButton[fbatch="true"] {{ border-radius: 8px; padding: 6px 14px; font-size: 12px; font-weight: 600; }}
QPushButton#followingRetryAll {{
    background: transparent; border: 1px solid #4a3b2c; color: #e9bd82; font-weight: 500;
}}
QPushButton#followingRetryAll:hover {{ background: #2a2219; border-color: #6b5438; color: #ffd596; }}
QPushButton#followingRetryAll:disabled {{ background: transparent; border-color: {C['border_soft']}; color: #a8b0be; }}
QPushButton#followingImportAll:disabled {{
    background: {C['surface']}; border-color: {C['border_soft']}; color: #a8b0be;
}}
QPushButton#followingRefreshAll:disabled {{ background: #2a3b52; border-color: #3b506b; color: #c6d5ea; }}
QPushButton#followingRefreshPending {{
    background: #d99a3a; color: #1c1305; border: 1px solid #e8b455; font-weight: 700;
    padding: 6px 16px;
}}
QPushButton#followingRefreshPending:hover {{ background: #e8b455; border-color: #ffd28a; color: #1c1305; }}
QPushButton#followingRefreshPending:pressed {{ background: #c58a30; border-color: #d99a3a; color: #1c1305; }}
QPushButton#followingRefreshPending:disabled {{
    background: #3a3328; border-color: #5b4f3a; color: #cbbd9f;
}}

QFrame#followingPendingBanner {{
    background: #1d1a15; border: 1px solid #4a3b2c; border-radius: 10px;
}}
QLabel#followingPendingTitle {{ color: #ffd28a; font-size: 15px; font-weight: 700; }}
QLabel#followingPendingCount {{
    color: #f0c27a; background: #2f2719; border: 1px solid #5b4a28; border-radius: 7px;
    padding: 2px 9px; font-size: 12px; font-weight: 600;
}}
QLabel#followingPendingHint {{ color: #b9a98f; font-size: 12px; }}
QFrame#followingPendingEmpty {{
    background: #1b1915; border: 1px solid #3e3426; border-radius: 12px;
}}

QFrame#followingErrorBanner {{ background: #2a1f22; border: 1px solid #4b3036; border-radius: 10px; }}
QLabel#followingErrorBannerText {{ color: #f3b0b0; font-size: 12px; }}
QPushButton#followingErrorRetry {{
    background: transparent; border: 1px solid #5a3237; border-radius: 6px; color: #ffc0c0;
    padding: 3px 10px; font-size: 11px; font-weight: 500;
}}
QPushButton#followingErrorRetry:hover {{ background: {C['red_soft']}; }}

QFrame#followingProgress {{ background: #181c24; border: 1px solid #2a3340; border-radius: 10px; }}
QLabel#followingProgressLabel {{ color: #cfe0ff; font-size: 12px; font-weight: 600; }}
QLabel#followingProgressDetail {{ color: {C['muted']}; font-size: 12px; }}
QProgressBar#followingProgressBar {{
    background: {C['surface2']}; border: none; border-radius: 4px; min-height: 8px; max-height: 8px;
}}
QProgressBar#followingProgressBar::chunk {{ background: {C['accent']}; border-radius: 4px; }}
QPushButton#followingCancel {{
    background: transparent; border: 1px solid {C['border']}; border-radius: 6px; color: {C['text2']};
    padding: 4px 12px; font-size: 12px; font-weight: 500;
}}
QPushButton#followingCancel:hover {{ background: {C['surface2']}; color: {C['text']}; }}
QPushButton#followingCancel:disabled {{ color: #a8b0be; border-color: {C['border_soft']}; }}

QScrollArea#followingScroll {{ background: transparent; border: none; }}
QWidget#followingList {{ background: transparent; }}
QFrame#followingRow {{
    background: #1a1c21; border: 1px solid {C['border_soft']}; border-radius: 10px;
}}
QFrame#followingRow:hover {{ background: #1f2228; border-color: #303640; }}
QPushButton[rowbtn="true"] {{ border-radius: 7px; padding: 3px 10px; font-size: 12px; font-weight: 500; }}
QPushButton[rowbtn="true"]:disabled {{
    background: {C['surface']}; border: 1px solid {C['border_soft']}; color: #96a0ae;
}}

/* 页面级样式表会参与并覆盖应用级 role 规则：这里显式补齐高对比度角色样式。 */
QPushButton[role="primary"] {{
    background: {C['accent']}; color: #061529; border: 1px solid {C['accent']}; font-weight: 700;
}}
QPushButton[role="primary"]:hover {{ background: {C['accent_hover']}; border-color: {C['accent_hover']}; color: #061529; }}
QPushButton[role="primary"]:pressed {{ background: {C['accent_press']}; border-color: {C['accent_press']}; color: #061529; }}
QPushButton[role="primary"]:disabled {{ background: #2a3b52; border-color: #3b506b; color: #c6d5ea; }}
QPushButton[role="gold"] {{ background: {C['gold_soft']}; color: {C['gold']}; border: 1px solid #5b4a28; font-weight: 600; }}
QPushButton[role="gold"]:hover {{ background: #493b23; color: #ffd596; border-color: #7a6338; }}
QPushButton[role="gold"]:disabled {{ background: {C['surface']}; border-color: {C['border_soft']}; color: #a8b0be; }}
QPushButton[role="ghost"]:disabled {{ background: transparent; color: #a8b0be; border-color: transparent; }}

QFrame#followingEmpty {{
    background: {C['bg_soft']}; border: 1px solid {C['border_soft']}; border-radius: 12px;
}}
QLabel#followingEmptyTitle {{ color: {C['text']}; font-size: 19px; font-weight: 700; }}
QLabel#followingEmptyDesc {{ color: {C['muted']}; font-size: 13px; }}
QLabel#followingEmptyStepNo {{
    color: {C['gold']}; background: {C['gold_soft']}; border: 1px solid #5b4a28; border-radius: 7px;
    font-size: 11px; font-weight: 700;
}}
QLabel#followingEmptyStepTitle {{ color: {C['text2']}; font-size: 13px; font-weight: 600; }}
QLabel#followingEmptyStepBody {{ color: {C['muted']}; font-size: 12px; }}
QLabel#followingLoadingLabel {{ color: {C['muted']}; font-size: 13px; }}
QLabel#followingErrorTitle {{ color: #ffc0c0; font-size: 18px; font-weight: 700; }}
QLabel#followingErrorDesc {{ color: {C['muted']}; font-size: 13px; }}

QLabel#followingPageInfo {{ color: {C['muted']}; font-size: 12px; }}
QPushButton[pagebtn="true"] {{
    background: {C['surface']}; border: 1px solid {C['border']}; border-radius: 7px;
    padding: 4px 12px; font-size: 12px; color: {C['text2']};
}}
QPushButton[pagebtn="true"]:hover {{ background: {C['card_hover']}; color: {C['text']}; }}
QPushButton[pagebtn="true"]:disabled {{ color: {C['dim']}; background: {C['bg_soft']}; border-color: {C['border_soft']}; }}
QLabel#followingFootnote {{ color: {C['dim']}; font-size: 11px; }}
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


def _repolish(widget: QWidget) -> None:
    try:
        widget.style().unpolish(widget)
        widget.style().polish(widget)
        widget.update()
    except Exception:
        pass


class FollowingPage(BasePage):
    """关注列表：采集收件箱 → 手动加入档案 / 更新预览图。"""

    def __init__(self, shell):
        super().__init__(shell)
        self._entries: list[dict] = []
        self._entry_map: dict[str, dict] = {}
        self._meta: dict = {
            "entries": [], "total": 0, "new_count": 0, "archived_count": 0,
            "failed_count": 0, "platforms": [], "updated_at": "",
        }
        self._platforms: list[dict] = []
        self._loaded = False
        self._loading = False
        self._load_seq = 0
        self._loaded_at = 0.0
        self._load_error = ""
        self._platform = "all"
        self._status = "all"
        self._query = ""
        self._page = 1

        self._rows_by_id: dict[str, FollowingRow] = {}
        self._busy_ids: dict[str, str] = {}
        self._batch: dict | None = None
        self._last_summary: dict | None = None
        self._scroll_top_next = True
        self._scroll_restore_seq = 0
        self._tab_buttons: dict[str, QPushButton] = {}
        self._tabs_signature: tuple | None = None
        self._quick_buttons: dict[str, QPushButton] = {}
        self._stat_value_labels: dict[str, QLabel] = {}

        self._build_ui()
        self._render_all()

    # ------------------------------------------------------------------
    # 构建界面（一次性）；数据变化只做局部更新
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        self.setObjectName("page_following")
        self.setStyleSheet(FOLLOWING_QSS)
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 4)
        root.setSpacing(10)

        # ---- 页头 ----
        header = QWidget(self)
        header.setObjectName("followingHeader")
        hh = QHBoxLayout(header)
        hh.setContentsMargins(0, 0, 0, 0)
        hh.setSpacing(12)
        titles = QVBoxLayout()
        titles.setContentsMargins(0, 0, 0, 0)
        titles.setSpacing(4)
        self.title_label = QLabel("关注列表", header)
        self.title_label.setObjectName("followingTitle")
        self.subtitle_label = QLabel(
            "由 Chrome 插件从各平台关注页采集 · 手动挑选画师、加入档案并更新预览图", header
        )
        self.subtitle_label.setObjectName("followingSubtitle")
        self.subtitle_label.setWordWrap(False)
        titles.addWidget(self.title_label)
        titles.addWidget(self.subtitle_label)
        hh.addLayout(titles, 1)

        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(6)
        self.updated_label = QLabel("尚未加载", header)
        self.updated_label.setObjectName("followingUpdated")
        self.updated_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.reload_btn = make_button("刷新", object_name="followingReload",
                                      tip="重新读取关注列表（Ctrl+R 会刷新当前页面）")
        self.reload_btn.setFixedHeight(32)
        self.reload_btn.clicked.connect(lambda _=False: self.refresh(force=True))
        right.addWidget(self.updated_label, 0, Qt.AlignRight)
        right.addWidget(self.reload_btn, 0, Qt.AlignRight)
        hh.addLayout(right, 0)
        root.addWidget(header)

        # ---- 统计条 ----
        stats = QFrame(self)
        stats.setObjectName("followingStats")
        stats.setFrameShape(QFrame.NoFrame)
        stats.setAttribute(Qt.WA_StyledBackground, True)
        sl = QHBoxLayout(stats)
        sl.setContentsMargins(8, 9, 8, 9)
        sl.setSpacing(0)
        specs = [
            ("total", "总关注", C["text"], C["accent"],
             "全部关注记录数（含未入档与已入档），对应接口 total。"),
            ("new_count", "新采集（待入档）", "#8fbfff", "#5b9cff",
             "尚未加入档案的新采集记录，与顶栏「关注列表」角标同口径，对应接口 new_count。"),
            ("archived_count", "已入档", "#7bdcb1", C["green"],
             "已经加入画师档案的记录数，对应接口 archived_count。"),
            ("failed_count", "抓取失败", "#f39797", C["red"],
             "上次更新预览失败的记录数，对应接口 failed_count；可点「重试失败」。"),
        ]
        for idx, (key, caption, color, dot_color, tip) in enumerate(specs):
            if idx:
                sep = QFrame(stats)
                sep.setProperty("fgsep", "true")
                sep.setFixedWidth(1)
                sep.setFixedHeight(38)
                sl.addWidget(sep, 0, Qt.AlignVCenter)
            cell = QWidget(stats)
            cell.setStyleSheet("background: transparent;")
            cell.setToolTip(tip)
            cell.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            cl = QVBoxLayout(cell)
            cl.setContentsMargins(18, 2, 18, 2)
            cl.setSpacing(2)
            cap_row = QHBoxLayout()
            cap_row.setContentsMargins(0, 0, 0, 0)
            cap_row.setSpacing(7)
            dot = QFrame(cell)
            dot.setFixedSize(6, 6)
            dot.setStyleSheet(f"background: {dot_color}; border: none; border-radius: 3px;")
            cap = QLabel(caption, cell)
            cap.setObjectName("followingStatCaption")
            cap.setToolTip(tip)
            cap_row.addWidget(dot, 0, Qt.AlignVCenter)
            cap_row.addWidget(cap, 0)
            cap_row.addStretch(1)
            cl.addLayout(cap_row)
            val_row = QHBoxLayout()
            val_row.setContentsMargins(0, 0, 0, 0)
            val_row.setSpacing(5)
            val = QLabel("—", cell)
            val.setObjectName("followingStatValue")
            val.setStyleSheet(f"color: {color}; background: transparent;")
            val.setToolTip(tip)
            unit = QLabel("位", cell)
            unit.setObjectName("followingStatUnit")
            val_row.addWidget(val, 0, Qt.AlignBottom)
            val_row.addWidget(unit, 0, Qt.AlignBottom)
            val_row.addStretch(1)
            cl.addLayout(val_row)
            self._stat_value_labels[key] = val
            sl.addWidget(cell, 1)
        root.addWidget(stats)

        # ---- 快捷分段：全部 / 待采集 · 未入档 / 已入档 / 抓取失败 ----
        self.quick_host = QWidget(self)
        self.quick_host.setObjectName("followingQuickTabs")
        ql = QHBoxLayout(self.quick_host)
        ql.setContentsMargins(0, 0, 0, 0)
        ql.setSpacing(6)
        for key, label, _count_key in QUICK_OPTIONS:
            btn = QPushButton(label, self.quick_host)
            btn.setObjectName(f"followingQuick_{key}")
            btn.setProperty("quick", "true")
            btn.setProperty("quickKey", key)
            btn.setProperty("active", "false")
            if key == "new":
                btn.setProperty("pendingquick", "true")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFixedHeight(34)
            btn.setAutoDefault(False)
            btn.setAccessibleName(f"快捷筛选：{label}")
            btn.clicked.connect(lambda _=False, k=key: self._on_quick_status(k))
            ql.addWidget(btn)
            self._quick_buttons[key] = btn
        ql.addStretch(1)
        quick_hint = QLabel("快捷筛选 · 待采集只列出未入档（in_archive=false）条目", self.quick_host)
        quick_hint.setObjectName("followingQuickHint")
        ql.addWidget(quick_hint)
        root.addWidget(self.quick_host)

        # ---- 平台筛选 tabs ----
        self.tabs_host = QWidget(self)
        self.tabs_host.setObjectName("followingPlatformTabs")
        self.tabs_layout = QHBoxLayout(self.tabs_host)
        self.tabs_layout.setContentsMargins(0, 0, 0, 0)
        self.tabs_layout.setSpacing(4)
        root.addWidget(self.tabs_host)

        # ---- 状态筛选 / 搜索 / 批量操作 ----
        toolbar = QWidget(self)
        toolbar.setObjectName("followingToolbar")
        tl = QHBoxLayout(toolbar)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(8)
        state_label = QLabel("状态", toolbar)
        state_label.setObjectName("followingToolbarLabel")
        tl.addWidget(state_label)

        self.status_combo = QComboBox(toolbar)
        self.status_combo.setObjectName("followingStatusFilter")
        for key, label in STATUS_OPTIONS:
            self.status_combo.addItem(label, key)
        self.status_combo.setFixedWidth(106)
        self.status_combo.setFixedHeight(32)
        self.status_combo.setCursor(Qt.PointingHandCursor)
        self.status_combo.setToolTip("按状态筛选：全部 / 未入档 / 已入档 / 抓取失败")
        self.status_combo.currentIndexChanged.connect(self._on_status_changed)
        tl.addWidget(self.status_combo)

        self.search_edit = QLineEdit(toolbar)
        self.search_edit.setObjectName("followingSearch")
        self.search_edit.setPlaceholderText("搜索画师名字 / ID / 简介…")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setFixedWidth(220)
        self.search_edit.setFixedHeight(32)
        self.search_edit.setAccessibleName("搜索关注画师")
        self.search_edit.setToolTip("在当前平台与状态筛选内，按名字、handle、ID、简介搜索")
        self.search_edit.textChanged.connect(self._on_search_changed)
        tl.addWidget(self.search_edit)

        self.filter_summary = ElidedLabel("", color=C["dim"], size_px=12, parent=toolbar)
        self.filter_summary.setObjectName("followingFilterSummary")
        self.filter_summary.setMinimumWidth(40)
        tl.addWidget(self.filter_summary, 1)

        self.retry_btn = make_button("重试失败", role="ghost", object_name="followingRetryAll")
        self.refresh_all_btn = make_button("更新预览", role="primary", object_name="followingRefreshAll")
        self.refresh_new_btn = make_button(PENDING_BATCH_LABEL, role="primary", object_name="followingRefreshPending")
        self.import_all_btn = make_button("加入档案", role="gold", object_name="followingImportAll")
        for btn in (self.retry_btn, self.refresh_all_btn, self.refresh_new_btn, self.import_all_btn):
            btn.setProperty("fbatch", "true")
            btn.setFixedHeight(32)
            btn.setAutoDefault(False)
            tl.addWidget(btn)
        self.refresh_new_btn.setVisible(False)
        self.retry_btn.clicked.connect(lambda _=False: self._on_retry_all())
        self.refresh_all_btn.clicked.connect(lambda _=False: self._on_refresh_all())
        self.refresh_new_btn.clicked.connect(lambda _=False: self._on_refresh_pending())
        self.import_all_btn.clicked.connect(lambda _=False: self._on_import_all())
        root.addWidget(toolbar)

        # ---- 待采集（未入档）说明条：标题 / 数量 / 自动建档与移出说明 ----
        self.pending_banner = QFrame(self)
        self.pending_banner.setObjectName("followingPendingBanner")
        self.pending_banner.setFrameShape(QFrame.NoFrame)
        self.pending_banner.setAttribute(Qt.WA_StyledBackground, True)
        pbl = QHBoxLayout(self.pending_banner)
        pbl.setContentsMargins(14, 9, 14, 9)
        pbl.setSpacing(10)
        pb_left = QVBoxLayout()
        pb_left.setContentsMargins(0, 0, 0, 0)
        pb_left.setSpacing(4)
        pb_head = QHBoxLayout()
        pb_head.setContentsMargins(0, 0, 0, 0)
        pb_head.setSpacing(10)
        self.pending_title = QLabel("待采集 · 未入档", self.pending_banner)
        self.pending_title.setObjectName("followingPendingTitle")
        self.pending_count = QLabel("", self.pending_banner)
        self.pending_count.setObjectName("followingPendingCount")
        pb_head.addWidget(self.pending_title, 0, Qt.AlignVCenter)
        pb_head.addWidget(self.pending_count, 0, Qt.AlignVCenter)
        pb_head.addStretch(1)
        pb_left.addLayout(pb_head)
        self.pending_hint = QLabel("", self.pending_banner)
        self.pending_hint.setObjectName("followingPendingHint")
        self.pending_hint.setWordWrap(True)
        pb_left.addWidget(self.pending_hint)
        pbl.addLayout(pb_left, 1)
        self.pending_banner.setVisible(False)
        root.addWidget(self.pending_banner)

        # ---- 非阻断刷新失败提示（保留上次结果时） ----
        self.error_banner = QFrame(self)
        self.error_banner.setObjectName("followingErrorBanner")
        self.error_banner.setFrameShape(QFrame.NoFrame)
        self.error_banner.setAttribute(Qt.WA_StyledBackground, True)
        ebl = QHBoxLayout(self.error_banner)
        ebl.setContentsMargins(12, 7, 10, 7)
        ebl.setSpacing(10)
        self.error_banner_text = QLabel("", self.error_banner)
        self.error_banner_text.setObjectName("followingErrorBannerText")
        self.error_banner_text.setWordWrap(True)
        ebl.addWidget(self.error_banner_text, 1)
        self.error_banner_retry = make_button("重试", role="ghost", object_name="followingErrorRetry")
        self.error_banner_retry.setFixedHeight(26)
        self.error_banner_retry.clicked.connect(lambda _=False: self.refresh(force=True))
        ebl.addWidget(self.error_banner_retry, 0, Qt.AlignVCenter)
        self.error_banner.setVisible(False)
        root.addWidget(self.error_banner)

        # ---- 批量进度 / 完成摘要 ----
        self.progress_frame = QFrame(self)
        self.progress_frame.setObjectName("followingProgress")
        self.progress_frame.setFrameShape(QFrame.NoFrame)
        self.progress_frame.setAttribute(Qt.WA_StyledBackground, True)
        pl = QHBoxLayout(self.progress_frame)
        pl.setContentsMargins(12, 7, 10, 7)
        pl.setSpacing(10)
        self.progress_label = QLabel("", self.progress_frame)
        self.progress_label.setObjectName("followingProgressLabel")
        self.progress_detail = QLabel("", self.progress_frame)
        self.progress_detail.setObjectName("followingProgressDetail")
        self.progress_bar = QProgressBar(self.progress_frame)
        self.progress_bar.setObjectName("followingProgressBar")
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedWidth(220)
        self.progress_bar.setFixedHeight(8)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.cancel_btn = make_button("取消", role="ghost", object_name="followingCancel")
        self.cancel_btn.setFixedHeight(28)
        self.cancel_btn.setToolTip("在当前批次请求完成后停止；已完成的结果会保留")
        self.cancel_btn.clicked.connect(lambda _=False: self._on_cancel_batch())
        pl.addWidget(self.progress_label, 0)
        pl.addWidget(self.progress_detail, 0)
        pl.addStretch(1)
        pl.addWidget(self.progress_bar, 0, Qt.AlignVCenter)
        pl.addWidget(self.cancel_btn, 0, Qt.AlignVCenter)
        self.progress_frame.setVisible(False)
        root.addWidget(self.progress_frame)

        # ---- 列表（分页 + 滚动） ----
        self.scroll = QScrollArea(self)
        self.scroll.setObjectName("followingScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.list_container = QWidget()
        self.list_container.setObjectName("followingList")
        self.list_container.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self._rows_layout = QVBoxLayout(self.list_container)
        self._rows_layout.setContentsMargins(0, 0, 6, 2)
        self._rows_layout.setSpacing(8)
        self._rows_layout.setAlignment(Qt.AlignTop)
        self.scroll.setWidget(self.list_container)
        root.addWidget(self.scroll, 1)

        # ---- 分页 ----
        self.pagination = QWidget(self)
        self.pagination.setObjectName("followingPagination")
        pg = QHBoxLayout(self.pagination)
        pg.setContentsMargins(4, 0, 4, 0)
        pg.setSpacing(6)
        self.page_info = QLabel("第 1 / 1 页", self.pagination)
        self.page_info.setObjectName("followingPageInfo")
        pg.addWidget(self.page_info)
        pg.addStretch(1)
        self.prev_btn = make_button("上一页", role="ghost", object_name="followingPrevPage",
                                    tip="上一页")
        self.next_btn = make_button("下一页", role="ghost", object_name="followingNextPage",
                                    tip="下一页")
        for btn in (self.prev_btn, self.next_btn):
            btn.setProperty("pagebtn", "true")
            btn.setFixedHeight(28)
            btn.setAutoDefault(False)
            pg.addWidget(btn)
        self.prev_btn.clicked.connect(lambda _=False: self._go_page(-1))
        self.next_btn.clicked.connect(lambda _=False: self._go_page(1))
        root.addWidget(self.pagination)

        # ---- 脚注 ----
        self.footnote = QLabel(
            "关注列表是采集收件箱：「新采集（待入档）」与顶栏关注角标同口径（未入档数），"
            "「抓取失败」为上次更新预览失败的记录数；加入档案只保存头像与基本资料，不抓取作品、不写入 Eagle；"
            "更新预览每批 4 位顺序执行，未入档会先自动建档，失败会保留原有预览。"
            "小红书仅以采集头像作封面，不参与预览更新。",
            self,
        )
        self.footnote.setObjectName("followingFootnote")
        self.footnote.setWordWrap(True)
        root.addWidget(self.footnote)

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------
    def on_show(self) -> None:
        # 每次切回都重新拉取（本地服务很快；返回时能看到插件刚采集的条目）。
        self.refresh(force=False)

    def refresh(self, force: bool = False) -> None:
        """后台拉取 GET /api/following；完成后本地过滤/分页渲染。"""
        if self._batch or self._loading:
            return
        self._load_seq += 1
        seq = self._load_seq
        self._loading = True
        self._load_error = ""
        self._render_header()
        self._render_actions()
        if not self._loaded:
            self._render_list()
        else:
            self._sync_row_states()

        api = self.shell.api

        def work():
            return api.following()

        def ok(data):
            self._on_loaded(seq, data)

        def err(exc):
            self._on_load_failed(seq, exc)

        self.shell.run_async(work, ok, err, owner=self)

    def is_busy(self) -> bool:
        return bool(self._loading or self._batch or self._busy_ids)

    def _on_loaded(self, seq: int, data: Any) -> None:
        if seq != self._load_seq:
            return
        self._loading = False
        normalized = normalize_following(data)
        self._meta = normalized
        self._entries = normalized["entries"]
        self._entry_map = {e["id"]: e for e in self._entries}
        self._platforms = normalized["platforms"]
        # 当前平台被筛选掉时回到全部
        display_keys = {"all"} | {p["key"] for p in self._platforms if p.get("count", 0) > 0}
        if self._platform not in display_keys:
            self._platform = "all"
        if self._status not in {k for k, _ in STATUS_OPTIONS}:
            self._status = "all"
        self._loaded = True
        self._loaded_at = time.monotonic()
        self._load_error = ""
        self._render_all()

    def _on_load_failed(self, seq: int, exc: Any) -> None:
        if seq != self._load_seq:
            return
        self._loading = False
        msg = _err_text(exc)
        self._load_error = msg
        self._render_header()
        if self._loaded:
            # 不阻断：保留上次数据 + 顶部提示条
            self._render_actions()
            self._sync_row_states()
        else:
            self._render_list()
            self._render_actions()
        self._toast("刷新关注列表失败：" + _short(msg, 130), "error")

    # ------------------------------------------------------------------
    # 渲染（局部）
    # ------------------------------------------------------------------
    def _render_all(self) -> None:
        self._render_header()
        self._render_stats()
        self._ensure_tabs()
        self._render_actions()
        self._render_list()

    def _render_header(self) -> None:
        if self._loading and not self._loaded:
            text = "正在读取关注列表…"
        elif self._load_error and self._loaded:
            text = "刷新失败 · 显示上次数据"
        elif self._load_error:
            text = "读取失败"
        elif self._loaded:
            updated = fmt_time(self._meta.get("updated_at"), seconds=True)
            text = ("数据更新于 " + updated) if updated else "已加载"
        else:
            text = "尚未加载"
        self.updated_label.setText(text)
        self.reload_btn.setEnabled(not self._loading and not self._batch)
        # 错误提示条
        show_banner = bool(self._load_error and self._loaded)
        self.error_banner.setVisible(show_banner)
        if show_banner:
            self.error_banner_text.setText(
                "刷新失败：" + _short(self._load_error, 220) + "　以下为上次加载的结果，可点右侧重试。"
            )

    def _render_stats(self) -> None:
        if not self._loaded:
            for val in self._stat_value_labels.values():
                val.setText("—")
            self._render_quick_tabs()
            return
        for key in ("total", "new_count", "archived_count", "failed_count"):
            value = _safe_int(self._meta.get(key), 0)
            self._stat_value_labels[key].setText(fmt_count(value))
        self._render_quick_tabs()

    def _render_quick_tabs(self) -> None:
        counts = {
            "total": _safe_int(self._meta.get("total"), len(self._entries)),
            "new_count": _safe_int(self._meta.get("new_count"), 0),
            "archived_count": _safe_int(self._meta.get("archived_count"), 0),
            "failed_count": _safe_int(self._meta.get("failed_count"), 0),
        }
        for key, label, count_key in QUICK_OPTIONS:
            btn = self._quick_buttons.get(key)
            if btn is None:
                continue
            text = f"{label} {fmt_count(counts[count_key])}" if self._loaded else label
            if btn.text() != text:
                btn.setText(text)
            btn.setEnabled(self._loaded)
        self._update_quick_active()

    def _update_quick_active(self) -> None:
        for key, btn in self._quick_buttons.items():
            active = "true" if key == self._status else "false"
            if btn.property("active") != active:
                btn.setProperty("active", active)
                _repolish(btn)

    def _display_platforms(self) -> list[tuple[str, str, int]]:
        out: list[tuple[str, str, int]] = [
            ("all", "全部", _safe_int(self._meta.get("total"), len(self._entries)))
        ]
        for p in self._platforms:
            count = _safe_int(p.get("count"), 0)
            if count > 0:
                out.append((p["key"], p.get("label") or p["key"], count))
        return out

    def _ensure_tabs(self) -> None:
        display = self._display_platforms()
        signature = tuple((key, label) for key, label, _ in display)
        if signature != self._tabs_signature or len(self._tab_buttons) != len(display):
            clear_layout(self.tabs_layout)
            self._tab_buttons = {}
            for key, label, count in display:
                btn = QPushButton(f"{label} {fmt_count(count)}", self.tabs_host)
                btn.setObjectName(f"followingPlatform_{key}")
                btn.setProperty("ftab", "true")
                btn.setProperty("platform", key)
                btn.setProperty("active", "true" if key == self._platform else "false")
                btn.setCursor(Qt.PointingHandCursor)
                btn.setFixedHeight(30)
                btn.setAutoDefault(False)
                btn.setToolTip(f"只看 {label} 的关注记录")
                btn.clicked.connect(lambda _=False, k=key: self._set_platform(k))
                self.tabs_layout.addWidget(btn)
                self._tab_buttons[key] = btn
            self.tabs_layout.addStretch(1)
            self._tabs_signature = signature
        else:
            for key, _label, count in display:
                btn = self._tab_buttons.get(key)
                if btn is not None:
                    btn.setText(f"{_label} {fmt_count(count)}")
        self._update_tab_active()

    def _update_tab_active(self) -> None:
        for key, btn in self._tab_buttons.items():
            active = "true" if key == self._platform else "false"
            if btn.property("active") != active:
                btn.setProperty("active", active)
                _repolish(btn)

    def _filtered_entries(self) -> list[dict]:
        q = self._query.strip().lower()
        out: list[dict] = []
        for e in self._entries:
            if self._platform != "all" and e.get("platform") != self._platform:
                continue
            if self._status == "new" and e.get("in_archive"):
                continue
            if self._status == "archived" and not e.get("in_archive"):
                continue
            if self._status == "failed" and not e.get("preview_error"):
                continue
            if q:
                hay = " ".join(str(x or "") for x in (
                    e.get("name"), e.get("handle"), e.get("id"), e.get("artist_id"),
                    e.get("user_id"), e.get("bio"),
                )).lower()
                if q not in hay:
                    continue
            out.append(e)
        return out

    def _targets(self) -> dict:
        visible = self._filtered_entries()
        return {
            "visible": visible,
            "import": [e["id"] for e in visible if not e.get("in_archive")],
            "refresh": [e["id"] for e in visible if e.get("preview_supported")],
            "retry": [e["id"] for e in visible if e.get("preview_supported") and e.get("preview_error")],
            "xhs": [e["id"] for e in visible if e.get("platform") == "xiaohongshu" or not e.get("preview_supported")],
        }

    def _render_actions(self) -> None:
        targets = self._targets()
        visible = targets["visible"]
        busy_all = bool(self._batch or self._busy_ids or self._loading)
        loaded = self._loaded
        b = self._batch
        pending_view = self._status == "new"
        if b:
            kind = b["kind"]
            blabel = self._batch_label(b)
            prog = f"{blabel} {b.get('done', 0)}/{b.get('total', 0)}"
            self.retry_btn.setText(prog if kind == "retry" else "重试失败")
            self.refresh_all_btn.setText(
                prog if kind == "refresh" and not pending_view else "更新预览"
            )
            self.refresh_new_btn.setText(
                prog if kind == "refresh" and pending_view else PENDING_BATCH_LABEL
            )
            self.import_all_btn.setText(prog if kind == "import" else "加入档案")
        else:
            self.retry_btn.setText("重试失败")
            self.refresh_all_btn.setText("更新预览")
            self.refresh_new_btn.setText(PENDING_BATCH_LABEL)
            self.import_all_btn.setText("加入档案")

        # 待采集视图：突出专用「更新预览与信息」，隐藏通用的「更新预览」
        self.refresh_all_btn.setVisible(not pending_view)
        self.refresh_new_btn.setVisible(pending_view)

        refresh_enabled = not busy_all and loaded and bool(targets["refresh"])
        self.retry_btn.setEnabled(not busy_all and loaded and bool(targets["retry"]))
        self.refresh_all_btn.setEnabled(refresh_enabled)
        self.refresh_new_btn.setEnabled(refresh_enabled)
        self.import_all_btn.setEnabled(not busy_all and loaded and bool(targets["import"]))
        self.reload_btn.setEnabled(not self._loading and not self._batch)

        # 有信息量的 tooltip（数量随筛选变化）
        n_retry, n_refresh, n_import, n_xhs = (
            len(targets["retry"]), len(targets["refresh"]), len(targets["import"]), len(targets["xhs"])
        )
        if n_retry:
            self.retry_btn.setToolTip(
                f"重试当前筛选内抓取失败的 {n_retry} 位画师 · 每批 {REFRESH_BATCH} 位顺序执行，可在当前批次结束后取消"
            )
        else:
            self.retry_btn.setToolTip("当前筛选内没有抓取失败的画师")
        if n_refresh:
            tip = (
                f"更新当前筛选内 {n_refresh} 位画师的预览图 · 每批 {REFRESH_BATCH} 位顺序执行；"
                "未入档会先自动建档；失败保留原有预览"
            )
            if n_xhs:
                tip += f"；小红书 {n_xhs} 位仅头像，已自动排除"
            self.refresh_all_btn.setToolTip(tip)
        elif n_xhs:
            self.refresh_all_btn.setToolTip("当前筛选只有小红书条目：仅保留头像，不支持自动更新预览")
        else:
            self.refresh_all_btn.setToolTip("当前筛选没有可更新预览的画师")
        if pending_view:
            if n_refresh:
                pend_tip = (
                    f"为当前筛选出的 {n_refresh} 位待采集画师更新预览与信息 · 每批 {REFRESH_BATCH} 位顺序执行；"
                    "后端会先自动加入档案（仅头像与基本资料）再抓取预览；失败保留原有预览；已入档后自动移出待采集"
                )
                if n_xhs:
                    pend_tip += f"；小红书 {n_xhs} 位仅头像，不参与预览更新"
                self.refresh_new_btn.setToolTip(pend_tip)
            elif n_xhs:
                self.refresh_new_btn.setToolTip(
                    f"当前筛选的待采集只有 {n_xhs} 位小红书/仅头像条目：仅保留头像，不支持自动更新预览；"
                    "可单行「加入档案」移出待采集"
                )
            else:
                self.refresh_new_btn.setToolTip("当前筛选没有待采集且可更新预览的画师")
        else:
            self.refresh_new_btn.setToolTip("")
        if n_import:
            self.import_all_btn.setToolTip(
                f"将当前筛选内未入档的 {n_import} 位画师加入档案（仅保存头像与基本资料；每批最多 {IMPORT_BATCH} 位）"
            )
        else:
            self.import_all_btn.setToolTip("当前筛选没有未入档的画师")

        self.filter_summary.setText(
            (f"筛选出 {fmt_count(len(visible))} 位 · 未入档 {fmt_count(n_import)} 位") if loaded else ""
        )
        self.filter_summary.set_tooltip_text(
            (f"当前筛选命中 {fmt_count(len(visible))} 位 · 其中未入档 {fmt_count(n_import)} 位"
             f" · 全部 {fmt_count(_safe_int(self._meta.get('total'), len(self._entries)))} 位"
             f" · 新采集 {fmt_count(_safe_int(self._meta.get('new_count'), 0))} 位") if loaded else ""
        )
        self._render_pending_banner()
        self._render_progress()

    def _batch_label(self, b: dict | None) -> str:
        if not b:
            return ""
        return str(b.get("label") or BATCH_LABELS.get(b.get("kind", ""), b.get("kind", "")))

    def _render_pending_banner(self) -> None:
        pending_view = self._status == "new"
        show = bool(self._loaded and pending_view)
        self.pending_banner.setVisible(show)
        if not show:
            return
        all_pending = [e for e in self._entries if not e.get("in_archive")]
        filtered_pending = [e for e in self._filtered_entries() if not e.get("in_archive")]
        self.pending_count.setText(
            f"当前筛选命中 {fmt_count(len(filtered_pending))} 位 · 全部待采集 {fmt_count(len(all_pending))} 位"
        )
        hint = (
            "待采集只列出尚未入档的画师。点「更新预览与信息」会先自动加入档案（仅头像与基本资料），"
            "再按每批 4 位抓取最新预览；完成后已入档条目会自动移出本视图，失败保留原有预览。"
        )
        unsupported = len([
            e for e in filtered_pending
            if e.get("platform") == "xiaohongshu" or not e.get("preview_supported")
        ])
        if unsupported:
            hint += f"\n当前筛选内有 {unsupported} 位小红书/仅头像条目，不参与预览更新，可单行「加入档案」。"
        self.pending_hint.setText(hint)

    def _render_progress(self) -> None:
        b = self._batch
        if b:
            label = self._batch_label(b)
            done = _safe_int(b.get("done"), 0)
            total = max(1, _safe_int(b.get("total"), 0))
            text = f"{label} {done}/{total}"
            if b.get("cancel"):
                text += " · 正在取消…"
            self.progress_label.setText(text)
            self.progress_detail.setText(self._batch_detail(b))
            self.progress_bar.setRange(0, total)
            self.progress_bar.setValue(min(done, total))
            self.cancel_btn.setVisible(True)
            self.cancel_btn.setEnabled(not b.get("cancel"))
            self.cancel_btn.setText("正在取消…" if b.get("cancel") else "取消")
            self.progress_frame.setVisible(True)
        elif self._last_summary:
            self.progress_label.setText(self._last_summary.get("label") or "")
            self.progress_detail.setText(self._last_summary.get("detail") or "")
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(100)
            self.cancel_btn.setVisible(False)
            self.progress_frame.setVisible(True)
        else:
            self.progress_frame.setVisible(False)

    def _batch_detail(self, b: dict) -> str:
        c = b.get("counts") or {}
        if b.get("kind") == "import":
            return (
                f"新增 {_safe_int(c.get('imported'))} · 已在档案 {_safe_int(c.get('exists'))}"
                f" · 失败 {_safe_int(c.get('errors'))}"
            )
        updated = _safe_int(c.get("updated")) + _safe_int(c.get("imported_updated"))
        text = f"已更新 {updated} · 失败 {_safe_int(c.get('errors'))} · 跳过 {_safe_int(c.get('skipped'))}"
        iu = _safe_int(c.get("imported_updated"))
        if iu:
            text = f"已更新 {updated}（新建档 {iu}） · 失败 {_safe_int(c.get('errors'))} · 跳过 {_safe_int(c.get('skipped'))}"
        return text

    def _render_list(self) -> None:
        self._scroll_restore_seq += 1
        saved_scroll = 0
        if self._loaded and not self._scroll_top_next:
            # 批量刷新/取消/单行归档后重新拉取时会重建列表：保留原滚动位置，
            # 仅在切换筛选、平台、搜索或翻页（_scroll_top_next=True）时回到顶部。
            try:
                saved_scroll = int(self.scroll.verticalScrollBar().value())
            except Exception:
                saved_scroll = 0
        self._clear_rows()
        if not self._loaded:
            if self._loading:
                self._add_loading_state()
            elif self._load_error:
                self._add_error_state(self._load_error)
            else:
                self._add_loading_state("准备读取关注列表…")
            self._rows_layout.addStretch(1)
            self._update_pagination([])
            return

        if not self._entries:
            self._add_onboarding_empty()
            self._rows_layout.addStretch(1)
            self._update_pagination([])
            return

        visible = self._filtered_entries()
        if not visible:
            if self._status == "new":
                self._add_pending_empty()
            else:
                self._add_filter_empty()
            self._rows_layout.addStretch(1)
            self._update_pagination([])
            return

        total_pages = max(1, int(math.ceil(len(visible) / float(PAGE_SIZE))))
        self._page = max(1, min(self._page, total_pages))
        start = (self._page - 1) * PAGE_SIZE
        page_entries = visible[start:start + PAGE_SIZE]
        images = getattr(self.shell, "images", None)
        for entry in page_entries:
            row = FollowingRow(entry, images, self.list_container)
            row.action.connect(self._on_row_action)
            self._rows_layout.addWidget(row)
            self._rows_by_id[entry["id"]] = row
        self._rows_layout.addStretch(1)
        self._update_pagination(visible)
        self._sync_row_states()
        if self._scroll_top_next:
            self._scroll_top_next = False
            QTimer.singleShot(0, self._scroll_to_top)
        elif saved_scroll > 0:
            self._schedule_scroll_restore(saved_scroll)

    def _schedule_scroll_restore(self, value: int) -> None:
        """列表重建后恢复滚动位置；等布局更新完滚动范围后再落点，避免被夹回 0。"""
        self._scroll_restore_seq += 1
        token = self._scroll_restore_seq
        for delay in (0, 20, 60, 120):
            QTimer.singleShot(
                delay,
                lambda v=int(value), t=token: self._restore_scroll(v, t),
            )

    def _restore_scroll(self, value: int, token: int) -> None:
        if token != self._scroll_restore_seq:
            return
        try:
            bar = self.scroll.verticalScrollBar()
            target = min(int(value), int(bar.maximum()))
            if target > 0:
                bar.setValue(target)
        except Exception:
            pass

    def _scroll_to_top(self) -> None:
        try:
            self.scroll.verticalScrollBar().setValue(0)
        except Exception:
            pass

    def _clear_rows(self) -> None:
        self._rows_by_id = {}
        clear_layout(self._rows_layout)

    def _update_pagination(self, visible: list[dict]) -> None:
        total_pages = max(1, int(math.ceil(len(visible) / float(PAGE_SIZE)))) if visible else 1
        self._page = max(1, min(self._page, total_pages))
        page_text = f"第 {self._page} / {total_pages} 页"
        if visible:
            page_text += f" · 每页 {PAGE_SIZE} 位 · 共 {fmt_count(len(visible))} 位"
        self.page_info.setText(page_text)
        self.prev_btn.setEnabled(self._page > 1)
        self.next_btn.setEnabled(self._page < total_pages)
        self.pagination.setVisible(bool(visible))

    def _sync_row_states(self) -> None:
        locked = bool(self._batch or self._busy_ids or self._loading)
        for eid, row in self._rows_by_id.items():
            row.set_state(self._busy_ids.get(eid), locked)

    # ---- 空态 / 加载 / 错误 ------------------------------------------------
    def _empty_frame(self) -> QFrame:
        frame = QFrame(self.list_container)
        frame.setObjectName("followingEmpty")
        frame.setFrameShape(QFrame.NoFrame)
        frame.setAttribute(Qt.WA_StyledBackground, True)
        frame.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        return frame

    def _add_loading_state(self, text: str = "正在读取关注列表…") -> None:
        frame = QFrame(self.list_container)
        frame.setObjectName("followingLoadingState")
        frame.setFrameShape(QFrame.NoFrame)
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(24, 64, 24, 64)
        lay.setSpacing(8)
        lab = QLabel(text, frame)
        lab.setObjectName("followingLoadingLabel")
        lab.setAlignment(Qt.AlignCenter)
        lay.addWidget(lab)
        self._rows_layout.addWidget(frame)

    def _add_error_state(self, msg: str) -> None:
        frame = self._empty_frame()
        frame.setObjectName("followingErrorState")
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(36, 40, 36, 40)
        lay.setSpacing(10)
        title = QLabel("加载关注列表失败", frame)
        title.setObjectName("followingErrorTitle")
        desc = QLabel(_short(msg, 240), frame)
        desc.setObjectName("followingErrorDesc")
        desc.setWordWrap(True)
        hint = QLabel("请确认本地服务正在运行（接口地址 " + str(getattr(self.shell.api, "base_url", "")) + "），然后重试。", frame)
        hint.setObjectName("followingEmptyDesc")
        hint.setWordWrap(True)
        lay.addWidget(title)
        lay.addWidget(desc)
        lay.addWidget(hint)
        row = QHBoxLayout()
        row.setContentsMargins(0, 8, 0, 0)
        row.setSpacing(8)
        retry = make_button("重试", role="primary", object_name="followingRetryLoad")
        retry.setFixedHeight(34)
        retry.clicked.connect(lambda _=False: self.refresh(force=True))
        row.addWidget(retry)
        row.addStretch(1)
        lay.addLayout(row)
        self._rows_layout.addWidget(frame)

    def _add_onboarding_empty(self) -> None:
        frame = self._empty_frame()
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(36, 30, 36, 30)
        lay.setSpacing(8)
        badge = QLabel("关注采集 · 收件箱", frame)
        badge.setStyleSheet(
            f"color: {C['gold']}; background: {C['gold_soft']}; border: 1px solid #5b4a28;"
            " border-radius: 7px; padding: 2px 9px; font-size: 11px; font-weight: 600;"
        )
        badge.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        lay.addWidget(badge, 0, Qt.AlignLeft)
        title = QLabel("关注列表还是空的", frame)
        title.setObjectName("followingEmptyTitle")
        desc = QLabel(
            "在 Chrome 里用「画师收集器 · 关注采集」插件采集各平台关注页后，回到这里刷新即可看到画师。"
            "插件只负责把关注记录送进收件箱，不会自动把画师塞进档案或抓取作品。",
            frame,
        )
        desc.setObjectName("followingEmptyDesc")
        desc.setWordWrap(True)
        lay.addWidget(title)
        lay.addWidget(desc)

        steps_panel = QFrame(frame)
        steps_panel.setObjectName("followingEmptySteps")
        steps_panel.setStyleSheet(
            f"QFrame#followingEmptySteps {{ background: {C['surface']}; border: 1px solid {C['border_soft']}; border-radius: 10px; }}"
        )
        steps_layout = QVBoxLayout(steps_panel)
        steps_layout.setContentsMargins(14, 10, 14, 10)
        steps_layout.setSpacing(9)
        steps = [
            ("01", "安装并加载 Chrome 插件",
             "打开 chrome://extensions 并开启「开发者模式」，点「加载已解压的扩展程序」，选择 G:\\画师收集器\\extension（设置页有复制路径按钮与完整步骤）。"),
            ("02", "在各平台关注页采集",
             "登录 Pixiv / X / Bilibili 等平台，打开你的关注列表页，点插件图标后按「获取本页」或「获取全部」；小红书仅采集关注记录与头像。"),
            ("03", "回到这里刷新并筛选",
             "回到「关注列表」点右上角「刷新」，按平台 tab、状态或名字搜索，找到想收藏的画师。"),
            ("04", "加入档案 / 更新预览",
             "「加入档案」只保存头像与资料；「更新预览图」会为已入档画师补全作品预览，未入档会先自动建档（小红书不参与）。"),
        ]
        for no, head, body in steps:
            srow = QHBoxLayout()
            srow.setContentsMargins(0, 0, 0, 0)
            srow.setSpacing(10)
            num = QLabel(no, steps_panel)
            num.setObjectName("followingEmptyStepNo")
            num.setAlignment(Qt.AlignCenter)
            num.setFixedSize(28, 24)
            srow.addWidget(num, 0, Qt.AlignTop)
            body_col = QVBoxLayout()
            body_col.setContentsMargins(0, 0, 0, 0)
            body_col.setSpacing(2)
            head_lab = QLabel(head, steps_panel)
            head_lab.setObjectName("followingEmptyStepTitle")
            body_lab = QLabel(body, steps_panel)
            body_lab.setObjectName("followingEmptyStepBody")
            body_lab.setWordWrap(True)
            body_col.addWidget(head_lab)
            body_col.addWidget(body_lab)
            srow.addLayout(body_col, 1)
            steps_layout.addLayout(srow)
        lay.addWidget(steps_panel)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 8, 0, 0)
        btn_row.setSpacing(8)
        refresh_btn = make_button("刷新列表", role="primary", object_name="followingEmptyRefresh")
        refresh_btn.setFixedHeight(34)
        refresh_btn.clicked.connect(lambda _=False: self.refresh(force=True))
        settings_btn = make_button("查看插件安装说明", role="ghost", object_name="followingEmptySettings")
        settings_btn.setFixedHeight(34)
        settings_btn.clicked.connect(lambda _=False: self._goto_settings())
        btn_row.addWidget(refresh_btn)
        btn_row.addWidget(settings_btn)
        btn_row.addStretch(1)
        lay.addLayout(btn_row)
        self._rows_layout.addWidget(frame)

    def _goto_settings(self) -> None:
        try:
            if hasattr(self.shell, "goto"):
                self.shell.goto("settings")
        except Exception:
            pass

    def _add_filter_empty(self) -> None:
        frame = self._empty_frame()
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(36, 40, 36, 40)
        lay.setSpacing(10)
        title = QLabel("没有符合当前筛选的画师", frame)
        title.setObjectName("followingEmptyTitle")
        desc = QLabel(self._active_filter_text(), frame)
        desc.setObjectName("followingEmptyDesc")
        desc.setWordWrap(True)
        hint = QLabel("试试切换平台 / 状态，或换个更短的关键词；也可以直接刷新列表。", frame)
        hint.setObjectName("followingEmptyDesc")
        hint.setWordWrap(True)
        lay.addWidget(title)
        lay.addWidget(desc)
        lay.addWidget(hint)
        row = QHBoxLayout()
        row.setContentsMargins(0, 8, 0, 0)
        row.setSpacing(8)
        clear_btn = make_button("清除筛选", role="primary", object_name="followingClearFilters")
        clear_btn.setFixedHeight(34)
        clear_btn.clicked.connect(lambda _=False: self._reset_filters())
        refresh_btn = make_button("刷新列表", role="ghost", object_name="followingEmptyRefresh")
        refresh_btn.setFixedHeight(34)
        refresh_btn.clicked.connect(lambda _=False: self.refresh(force=True))
        row.addWidget(clear_btn)
        row.addWidget(refresh_btn)
        row.addStretch(1)
        lay.addLayout(row)
        self._rows_layout.addWidget(frame)

    def _add_pending_empty(self) -> None:
        all_pending = [e for e in self._entries if not e.get("in_archive")]
        filters_active = self._platform != "all" or bool(self._query.strip())
        frame = QFrame(self.list_container)
        frame.setObjectName("followingPendingEmpty")
        frame.setProperty("pendingempty", "true")
        frame.setFrameShape(QFrame.NoFrame)
        frame.setAttribute(Qt.WA_StyledBackground, True)
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(36, 34, 36, 34)
        lay.setSpacing(10)
        title = QLabel(
            "当前筛选下没有待采集画师" if all_pending else "待采集 · 暂无未入档画师",
            frame,
        )
        title.setObjectName("followingEmptyTitle")
        count = QLabel(
            f"当前筛选命中 0 位 · 全部待采集 {fmt_count(len(all_pending))} 位",
            frame,
        )
        count.setObjectName("followingPendingCount")
        if all_pending:
            desc_text = (
                f"当前筛选命中 0 位 · 全部待采集 {fmt_count(len(all_pending))} 位。"
                "还有未入档画师，但被当前平台或搜索条件排除了；清除平台/搜索筛选即可看到全部待采集。"
            )
            hint_text = "待采集视图只列出 in_archive=false 的未入档条目，并叠加平台与搜索筛选。"
        else:
            desc_text = (
                "当前关注列表里的画师都已加入档案，或还没有新采集的记录。新采集到的未入档画师会自动出现在这里；"
                "也可以刷新列表查看最新状态。"
            )
            hint_text = "「待采集 · 未入档」只显示尚未入档的画师；加入档案或更新预览后会自动移出本视图。"
        desc = QLabel(desc_text, frame)
        desc.setObjectName("followingEmptyDesc")
        desc.setWordWrap(True)
        hint = QLabel(hint_text, frame)
        hint.setObjectName("followingEmptyDesc")
        hint.setWordWrap(True)
        lay.addWidget(title)
        lay.addWidget(count, 0, Qt.AlignLeft)
        lay.addWidget(desc)
        lay.addWidget(hint)
        row = QHBoxLayout()
        row.setContentsMargins(0, 8, 0, 0)
        row.setSpacing(8)
        if filters_active:
            clear_btn = make_button(
                "清除筛选", role="primary", object_name="followingPendingClearFilters"
            )
            clear_btn.setFixedHeight(34)
            clear_btn.setToolTip("清除平台与搜索筛选，继续查看全部待采集画师")
            clear_btn.clicked.connect(lambda _=False: self._clear_pending_filters())
            row.addWidget(clear_btn)
        view_all_btn = make_button(
            "查看全部",
            role="ghost" if filters_active else "primary",
            object_name="followingPendingViewAll",
            tip="切换到「全部」关注记录，查看已入档与待采集画师",
        )
        view_all_btn.setFixedHeight(34)
        view_all_btn.clicked.connect(lambda _=False: self._set_status("all"))
        refresh_btn = make_button("刷新列表", role="ghost", object_name="followingEmptyRefresh")
        refresh_btn.setFixedHeight(34)
        refresh_btn.clicked.connect(lambda _=False: self.refresh(force=True))
        row.addWidget(view_all_btn)
        row.addWidget(refresh_btn)
        row.addStretch(1)
        lay.addLayout(row)
        self._rows_layout.addWidget(frame)

    def _clear_pending_filters(self) -> None:
        """清空平台/搜索筛选但留在待采集视图。"""
        self._platform = "all"
        self._query = ""
        self._page = 1
        self._scroll_top_next = True
        self.search_edit.blockSignals(True)
        self.search_edit.clear()
        self.search_edit.blockSignals(False)
        self._update_tab_active()
        self._render_list()
        self._render_actions()

    def _active_filter_text(self) -> str:
        label_map = dict(STATUS_OPTIONS)
        if self._platform == "all":
            plat = "全部平台"
        else:
            plat = next((p.get("label") for p in self._platforms if p.get("key") == self._platform), self._platform)
        parts = [f"平台：{plat}", f"状态：{label_map.get(self._status, '全部')}"]
        if self._query.strip():
            parts.append(f"搜索：“{_short(self._query, 40)}”")
        return "当前筛选 · " + "　·　".join(parts)

    # ------------------------------------------------------------------
    # 筛选 / 分页事件
    # ------------------------------------------------------------------
    def _on_status_changed(self, index: int) -> None:
        key = self.status_combo.itemData(index) or "all"
        self._set_status(key)

    def _on_quick_status(self, key: str) -> None:
        self._set_status(key)

    def _set_status(self, key: str) -> None:
        if key not in {k for k, _ in STATUS_OPTIONS}:
            key = "all"
        idx = self.status_combo.findData(key)
        if idx >= 0 and self.status_combo.currentIndex() != idx:
            self.status_combo.blockSignals(True)
            self.status_combo.setCurrentIndex(idx)
            self.status_combo.blockSignals(False)
        if key == self._status:
            self._update_quick_active()
            return
        self._status = key
        self._page = 1
        self._scroll_top_next = True
        self._update_quick_active()
        self._render_list()
        self._render_actions()

    def _on_search_changed(self, text: str) -> None:
        value = str(text or "")
        if value == self._query:
            return
        self._query = value
        self._page = 1
        self._scroll_top_next = True
        self._render_list()
        self._render_actions()

    def _set_platform(self, key: str) -> None:
        if key == self._platform:
            return
        self._platform = key
        self._page = 1
        self._scroll_top_next = True
        self._update_tab_active()
        self._render_list()
        self._render_actions()

    def _reset_filters(self) -> None:
        self._platform = "all"
        self._status = "all"
        self._query = ""
        self._page = 1
        self._scroll_top_next = True
        self.status_combo.blockSignals(True)
        self.status_combo.setCurrentIndex(0)
        self.status_combo.blockSignals(False)
        self.search_edit.blockSignals(True)
        self.search_edit.clear()
        self.search_edit.blockSignals(False)
        self._update_tab_active()
        self._update_quick_active()
        self._render_list()
        self._render_actions()

    def _go_page(self, delta: int) -> None:
        visible = self._filtered_entries() if self._loaded else []
        if not visible:
            return
        total_pages = max(1, int(math.ceil(len(visible) / float(PAGE_SIZE))))
        new_page = max(1, min(total_pages, self._page + delta))
        if new_page == self._page:
            return
        self._page = new_page
        self._scroll_top_next = True
        self._render_list()

    # ------------------------------------------------------------------
    # 单行操作
    # ------------------------------------------------------------------
    def _entry_by_id(self, entry_id: str) -> dict | None:
        return self._entry_map.get(entry_id)

    def _toast(self, text: str, kind: str = "info") -> None:
        try:
            self.shell.toast(str(text), kind)
        except Exception:
            pass

    def _invalidate_images(self) -> None:
        try:
            images = getattr(self.shell, "images", None)
            if images is not None:
                images.invalidate()
        except Exception:
            pass

    def _on_row_action(self, entry_id: str, action: str) -> None:
        # 二次防抖：按钮已禁用，这里再挡住程序化/重复触发
        if self._batch or self._busy_ids or self._loading:
            return
        entry = self._entry_by_id(entry_id)
        if entry is None:
            return
        if action == "import":
            self._single_import(entry)
        elif action in ("refresh", "retry"):
            self._single_refresh(entry)
        elif action == "open":
            self._open_artist(entry)
        elif action == "remove":
            self._single_remove(entry)

    # ------------------------------------------------------------------
    # 进度中心（主界面悬浮「更新预览和爬取进度」的数据源）
    # 只上报「更新预览」任务（批量 refresh/retry 与单条刷新）；加入档案/移除不上报。
    # ------------------------------------------------------------------
    def _hub_name(self, entry_id: str) -> str:
        entry = self._entry_map.get(str(entry_id)) or {}
        return str(entry.get("name") or entry_id)

    def _hub_begin_refresh_task(self, ids: list[str]) -> str:
        first = self._hub_name(ids[0]) if ids else ""
        return progress_hub().begin("refresh", "更新预览", len(ids), first)

    def _begin_single(self, entry_id: str, kind: str) -> None:
        self._last_summary = None
        self._busy_ids = {entry_id: kind}
        self._render_actions()
        self._sync_row_states()

    def _end_single(self, entry_id: str) -> None:
        self._busy_ids.pop(entry_id, None)
        self._render_actions()
        self._sync_row_states()

    def _reload_after_mutation(self) -> None:
        """任何写操作后：重拉 following + 刷新 shell 顶栏/角标 + 同步档案页目录。"""
        try:
            self.shell.refresh_meta()
        except Exception:
            pass
        # 档案页（首页）可能已在启动时加载；静默重拉，保证「加入档案」后切回即可看到新画师。
        try:
            pages = getattr(self.shell, "_pages", None) or {}
            artists_page = pages.get("artists") if hasattr(pages, "get") else None
            if artists_page is not None and artists_page is not self and hasattr(artists_page, "refresh"):
                artists_page.refresh(force=False)
        except Exception:
            pass
        if hasattr(self, "refresh"):
            self.refresh(force=True)

    def _api_post(self, path: str, body: dict, timeout: int = 120) -> Any:
        """POST 关注接口；兼容不接受 timeout 关键字参数的假/旧 ApiClient。"""
        api = self.shell.api
        try:
            return api.post(path, body, timeout=timeout)
        except TypeError as exc:
            if "timeout" not in str(exc):
                raise
            return api.post(path, body)

    def _single_import(self, entry: dict) -> None:
        eid = entry["id"]
        name = str(entry.get("name") or eid)
        self._begin_single(eid, "import")

        def work():
            return self._api_post("/api/following/import", {"ids": [eid]}, timeout=120)

        def ok(data):
            self._busy_ids.pop(eid, None)
            res = data if isinstance(data, dict) else {}
            results = res.get("results") if isinstance(res.get("results"), list) else []
            item = next((r for r in results if isinstance(r, dict) and str(r.get("id")) == eid), None)
            if item is not None:
                status = str(item.get("status") or "")
            elif _safe_int(res.get("imported")) > 0:
                status = "imported"
            elif _safe_int(res.get("exists")) > 0:
                status = "exists"
            elif _safe_int(res.get("errors")) > 0:
                status = "error"
            else:
                status = "imported" if res.get("ok") else "error"
            if status == "imported":
                self._toast(f"已加入档案：{name}（仅保存头像与基本资料，不抓取作品）。", "success")
            elif status == "exists":
                self._toast(f"{name} 已在档案中，无需重复加入。", "info")
            else:
                msg = ""
                if isinstance(item, dict):
                    msg = str(item.get("message") or item.get("error") or "")
                msg = msg or str(res.get("message") or res.get("error") or "") or "加入档案失败"
                self._toast(self._compose_failure("加入档案失败", msg), "error")
            self._reload_after_mutation()

        def err(exc):
            self._busy_ids.pop(eid, None)
            self._toast("加入档案失败：" + _short(_err_text(exc), 160), "error")
            self._reload_after_mutation()

        self.shell.run_async(work, ok, err, owner=self)

    def _single_refresh(self, entry: dict) -> None:
        eid = entry["id"]
        name = str(entry.get("name") or eid)
        if not entry.get("preview_supported"):
            note = str(entry.get("preview_note") or XHS_NOTE)
            self._toast(note + " 仍可先「加入档案」；想展示作品请改用爬虫或手动添加。", "info")
            return
        kind = "retry" if entry.get("preview_error") else "refresh"
        self._begin_single(eid, kind)
        hub = progress_hub()
        hub_task_id = hub.begin("refresh", "更新预览", 1, name)

        def hub_finish(summary: str, ok: bool) -> None:
            hub.update(hub_task_id, done=1, detail=name)
            hub.finish(hub_task_id, summary, ok)

        def work():
            return self._api_post("/api/following/refresh", {"ids": [eid]}, timeout=180)

        def ok(data):
            self._busy_ids.pop(eid, None)
            res = data if isinstance(data, dict) else {}
            results = res.get("results") if isinstance(res.get("results"), list) else []
            item = next((r for r in results if isinstance(r, dict) and str(r.get("id")) == eid), None)
            if item is not None:
                status = str(item.get("status") or "")
            else:
                if _safe_int(res.get("updated")) > 0:
                    status = "updated"
                elif _safe_int(res.get("skipped")) > 0:
                    status = "skipped"
                elif _safe_int(res.get("errors")) > 0:
                    status = "error"
                else:
                    status = "updated" if res.get("ok") else "error"
            if status in ("updated", "imported_updated"):
                msg = ""
                if isinstance(item, dict):
                    msg = str(item.get("message") or "").strip()
                cnt = _safe_int((item or {}).get("preview_count"), entry.get("preview_count") or 0)
                if not msg:
                    msg = f"已更新 {cnt} 张预览图。"
                lead = "已加入档案并更新预览" if status == "imported_updated" else "已更新预览"
                hub_finish(f"{lead}：{name} · {msg}", True)
                self._toast(f"{lead}：{name} · {msg}", "success")
                self._invalidate_images()
            elif status == "skipped":
                msg = str((item or {}).get("message") or "") or str(entry.get("preview_note") or XHS_NOTE)
                hub_finish(f"已跳过：{name} · {msg}", True)
                self._toast(msg, "info")
            else:
                msg = ""
                if isinstance(item, dict):
                    msg = str(item.get("message") or item.get("error") or "")
                msg = msg or str(res.get("message") or "") or "更新预览失败"
                hub_finish(f"更新预览失败：{name} · {_short(msg, 120)}", False)
                self._toast(self._compose_failure("更新预览失败", msg), "error")
            self._reload_after_mutation()

        def err(exc):
            self._busy_ids.pop(eid, None)
            hub_finish(f"更新预览失败：{name} · {_short(_err_text(exc), 160)}", False)
            self._toast(self._compose_failure("更新预览失败", _err_text(exc)), "error")
            self._reload_after_mutation()

        self.shell.run_async(work, ok, err, owner=self)

    def _single_remove(self, entry: dict) -> None:
        eid = entry["id"]
        name = str(entry.get("name") or eid)
        text = (
            f"确定从关注列表移除「{_short(name, 40)}」吗？\n\n"
            "只移除这条关注记录（及后续自动预览跟踪）；画师档案与已下载的预览图会保留，不会删除。"
        )
        if not self._ask_confirm("移除关注记录", text, ok_text="移除记录", danger=True):
            return
        self._begin_single(eid, "remove")

        def work():
            return self._api_post("/api/following/remove", {"ids": [eid]}, timeout=60)

        def ok(data):
            self._busy_ids.pop(eid, None)
            res = data if isinstance(data, dict) else {}
            removed = _safe_int(res.get("removed"), 1 if res.get("ok") else 0)
            msg = str(res.get("message") or "")
            if not msg:
                msg = (f"已从关注列表移除「{_short(name, 30)}」（画师档案与预览图保留）。"
                       if removed else "关注列表中没有这条记录（可能已被移除）。")
            self._toast(msg, "success" if removed else "info")
            self._reload_after_mutation()

        def err(exc):
            self._busy_ids.pop(eid, None)
            self._toast("移除关注记录失败：" + _short(_err_text(exc), 160), "error")
            self._reload_after_mutation()

        self.shell.run_async(work, ok, err, owner=self)

    def _open_artist(self, entry: dict) -> None:
        if not entry.get("in_archive"):
            self._toast("尚未加入档案：请先点「加入档案」或「更新预览图」，再打开画师档案。", "info")
            return
        artist_id = str(entry.get("artist_id") or entry["id"] or "").strip()
        if not artist_id:
            self._toast("这条记录缺少 artist_id，无法打开档案。", "error")
            return
        try:
            self.shell.show_artist(artist_id)
        except Exception as exc:
            self._toast("打开画师档案失败：" + _short(_err_text(exc), 160), "error")

    @staticmethod
    def _compose_failure(lead: str, msg: Any) -> str:
        text = " ".join(str(msg or "").split()) or "未知错误"
        if text.startswith(lead):
            return text
        return f"{lead}：{text}"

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

    # ------------------------------------------------------------------
    # 批量操作
    # ------------------------------------------------------------------
    def _on_retry_all(self) -> None:
        if self._batch or self._busy_ids or self._loading:
            return
        targets = self._targets()
        ids = targets["retry"]
        if not ids:
            if self._loaded:
                self._toast("当前筛选内没有抓取失败的画师。", "info")
            return
        self._start_batch("retry", ids)

    def _on_refresh_all(self) -> None:
        if self._batch or self._busy_ids or self._loading:
            return
        targets = self._targets()
        ids = targets["refresh"]
        if not ids:
            if targets["xhs"]:
                self._toast("当前筛选内只有小红书（或仅头像）条目：仅保留头像，不支持自动更新预览。", "info")
            elif self._loaded:
                self._toast("当前筛选内没有可更新预览的画师。", "info")
            return
        self._start_batch("refresh", ids)

    def _on_refresh_pending(self) -> None:
        """待采集专用：只对当前筛选出的未入档且支持预览的条目调用 refresh。"""
        if self._batch or self._busy_ids or self._loading:
            return
        visible = self._filtered_entries()
        ids = [
            e["id"] for e in visible
            if not e.get("in_archive") and e.get("preview_supported")
        ]
        if not ids:
            pending_visible = [e for e in visible if not e.get("in_archive")]
            if pending_visible:
                self._toast(
                    "当前筛选的待采集只有小红书（或仅头像）条目：仅保留头像，不支持自动更新预览；"
                    "可单行「加入档案」移出待采集。",
                    "info",
                )
            elif self._loaded:
                self._toast("当前筛选内没有待采集且可更新预览的画师。", "info")
            return
        self._start_batch("refresh", ids, label=PENDING_BATCH_LABEL)

    def _on_import_all(self) -> None:
        if self._batch or self._busy_ids or self._loading:
            return
        targets = self._targets()
        ids = targets["import"]
        if not ids:
            if self._loaded:
                self._toast("当前筛选内没有未入档的画师。", "info")
            return
        batches = int(math.ceil(len(ids) / float(IMPORT_BATCH)))
        text = (
            f"即将把当前筛选内 {len(ids)} 位未入档画师加入档案。\n\n"
            "· 只保存头像与基本资料，不抓取作品、不写入 Eagle；\n"
            f"· 分 {batches} 批顺序处理，每批最多 {IMPORT_BATCH} 位（接口上限 80 位/批）；\n"
            "· 已在档案中的画师会跳过。\n\n确定继续吗？"
        )
        if not self._ask_confirm("加入档案", text, ok_text=f"加入 {len(ids)} 位", danger=False):
            return
        self._start_batch("import", ids)

    def _start_batch(self, kind: str, ids: list[str], label: str | None = None) -> None:
        if kind not in BATCH_LABELS:
            return
        if self._batch or self._busy_ids or self._loading:
            return
        clean_ids: list[str] = []
        seen: set[str] = set()
        for cid in ids or []:
            s = str(cid or "").strip()
            if s and s not in seen:
                seen.add(s)
                clean_ids.append(s)
        if not clean_ids:
            return
        self._last_summary = None
        self._busy_ids = {}
        self._batch = {
            "kind": kind,
            "label": str(label or "").strip() or BATCH_LABELS.get(kind, kind),
            "ids": clean_ids,
            "index": 0,
            "done": 0,
            "total": len(clean_ids),
            "counts": {
                "updated": 0, "imported_updated": 0, "skipped": 0, "errors": 0,
                "imported": 0, "exists": 0,
            },
            "error_messages": [],
            "cancel": False,
            "in_flight": [],
            "aborted": False,
            "hub_task_id": None,
        }
        if kind in ("refresh", "retry"):
            self._batch["hub_task_id"] = self._hub_begin_refresh_task(clean_ids)
        self._render_actions()
        self._sync_row_states()
        self._run_next_batch()

    def _batch_size(self, kind: str) -> int:
        return IMPORT_BATCH if kind == "import" else REFRESH_BATCH

    def _post_batch(self, kind: str, ids: list[str]) -> Any:
        if kind == "import":
            return self._api_post("/api/following/import", {"ids": list(ids)}, timeout=120)
        return self._api_post("/api/following/refresh", {"ids": list(ids)}, timeout=180)

    def _run_next_batch(self) -> None:
        b = self._batch
        if b is None:
            return
        if b.get("cancel"):
            self._finish_batch(cancelled=True)
            return
        index = _safe_int(b.get("index"), 0)
        ids = b.get("ids") or []
        if index >= len(ids):
            self._finish_batch()
            return
        kind = b["kind"]
        size = self._batch_size(kind)
        batch_ids = ids[index:index + size]
        b["in_flight"] = list(batch_ids)
        hub_task_id = b.get("hub_task_id")
        if hub_task_id and batch_ids:
            progress_hub().update(hub_task_id, detail=self._hub_name(batch_ids[0]))
        for cid in batch_ids:
            self._busy_ids[cid] = kind
        self._render_actions()
        self._sync_row_states()

        def work():
            return self._post_batch(kind, batch_ids)

        def ok(data):
            self._on_batch_response(batch_ids, data)

        def err(exc):
            self._on_batch_error(batch_ids, exc)

        self.shell.run_async(work, ok, err, owner=self)

    def _add_batch_error(self, b: dict, msg: Any) -> None:
        text = " ".join(str(msg or "").split())
        if not text:
            return
        msgs = b.setdefault("error_messages", [])
        if text not in msgs and len(msgs) < 4:
            msgs.append(text)

    def _on_batch_response(self, batch_ids: list[str], data: Any) -> None:
        b = self._batch
        if b is None:
            return
        kind = b["kind"]
        for cid in batch_ids:
            self._busy_ids.pop(cid, None)
        b["in_flight"] = []
        res = data if isinstance(data, dict) else {}
        if kind == "import":
            self._accumulate_import(b, res, batch_ids)
        else:
            self._accumulate_refresh(b, res, batch_ids)
        base_index = _safe_int(b.get("index"), 0)
        hub_task_id = b.get("hub_task_id")
        if hub_task_id:
            hub = progress_hub()
            for offset, cid in enumerate(batch_ids, 1):
                hub.update(hub_task_id, done=base_index + offset, detail=self._hub_name(cid))
        index = base_index
        b["index"] = min(len(b.get("ids") or []), index + len(batch_ids))
        b["done"] = b["index"]
        self._render_actions()
        self._sync_row_states()
        self._run_next_batch()

    def _accumulate_import(self, b: dict, res: dict, batch_ids: list[str]) -> None:
        counts = b["counts"]
        results = res.get("results") if isinstance(res.get("results"), list) else []
        by_id: dict[str, dict] = {}
        for item in results:
            if isinstance(item, dict) and item.get("id") is not None:
                by_id[str(item.get("id"))] = item
        if by_id:
            for cid in batch_ids:
                item = by_id.get(cid)
                status = str((item or {}).get("status") or "")
                if status == "imported":
                    counts["imported"] += 1
                elif status == "exists":
                    counts["exists"] += 1
                else:
                    counts["errors"] += 1
                    msg = ""
                    if isinstance(item, dict):
                        msg = str(item.get("message") or item.get("error") or "")
                    self._add_batch_error(b, msg or f"{cid} 加入档案失败")
        else:
            counts["imported"] += max(0, _safe_int(res.get("imported")))
            counts["exists"] += max(0, _safe_int(res.get("exists")))
            errors = max(0, _safe_int(res.get("errors")))
            counts["errors"] += errors
            if errors:
                self._add_batch_error(b, res.get("message") or ("%d 位画师加入档案失败" % errors))

    def _accumulate_refresh(self, b: dict, res: dict, batch_ids: list[str]) -> None:
        counts = b["counts"]
        results = res.get("results") if isinstance(res.get("results"), list) else []
        by_id: dict[str, dict] = {}
        for item in results:
            if isinstance(item, dict) and item.get("id") is not None:
                by_id[str(item.get("id"))] = item
        if by_id:
            for cid in batch_ids:
                item = by_id.get(cid)
                if not isinstance(item, dict):
                    counts["errors"] += 1
                    self._add_batch_error(b, f"{cid} 未返回更新结果")
                    continue
                status = str(item.get("status") or "")
                if status == "updated":
                    counts["updated"] += 1
                elif status == "imported_updated":
                    counts["imported_updated"] += 1
                elif status == "skipped":
                    counts["skipped"] += 1
                else:
                    counts["errors"] += 1
                    msg = str(item.get("message") or item.get("error") or "")
                    self._add_batch_error(b, msg or f"{cid} 更新预览失败")
        else:
            counts["updated"] += max(0, _safe_int(res.get("updated")))
            counts["imported_updated"] += max(0, _safe_int(res.get("imported_updated")))
            skipped = max(0, _safe_int(res.get("skipped")))
            counts["skipped"] += skipped
            errors = max(0, _safe_int(res.get("errors")))
            counts["errors"] += errors
            if errors:
                self._add_batch_error(b, res.get("message") or ("%d 位画师更新预览失败" % errors))

    def _on_batch_error(self, batch_ids: list[str], exc: Any) -> None:
        b = self._batch
        if b is None:
            return
        for cid in batch_ids:
            self._busy_ids.pop(cid, None)
        b["in_flight"] = []
        msg = _err_text(exc)
        b["counts"]["errors"] += len(batch_ids)
        self._add_batch_error(b, msg)
        base_index = _safe_int(b.get("index"), 0)
        hub_task_id = b.get("hub_task_id")
        if hub_task_id:
            hub = progress_hub()
            for offset, cid in enumerate(batch_ids, 1):
                hub.update(hub_task_id, done=base_index + offset, detail=self._hub_name(cid))
        index = base_index
        b["index"] = min(len(b.get("ids") or []), index + len(batch_ids))
        b["done"] = b["index"]
        b["aborted"] = True
        self._finish_batch(aborted=True)

    def _first_batch_error(self, b: dict) -> str:
        msgs = b.get("error_messages") or []
        if msgs:
            return _short(msgs[0], 90)
        return "未知错误"

    def _finish_batch(self, cancelled: bool = False, aborted: bool = False) -> None:
        b = self._batch
        if b is None:
            return
        kind = b["kind"]
        # 先释放忙碌标记与批状态，让 UI 立即恢复可操作
        for cid in list(self._busy_ids):
            if self._busy_ids.get(cid) == kind:
                self._busy_ids.pop(cid, None)
        self._busy_ids.clear()
        summary_label, summary_detail, toast_kind, toast_text = self._compose_batch_outcome(
            b, cancelled=cancelled, aborted=aborted
        )
        self._last_summary = {"label": summary_label, "detail": summary_detail, "kind": kind}
        self._batch = None
        hub_task_id = b.get("hub_task_id")
        if hub_task_id:
            hub_ok = (
                not cancelled and not aborted
                and _safe_int((b.get("counts") or {}).get("errors")) == 0
            )
            hub_summary = f"{summary_label} · {summary_detail}" if summary_detail else summary_label
            progress_hub().finish(hub_task_id, hub_summary, hub_ok)
        self._render_actions()
        self._sync_row_states()
        self._toast(toast_text, toast_kind)
        c = b["counts"]
        updated_total = _safe_int(c.get("updated")) + _safe_int(c.get("imported_updated"))
        if kind in ("refresh", "retry") and updated_total > 0:
            self._invalidate_images()
        self._reload_after_mutation()

    def _compose_batch_outcome(self, b: dict, cancelled: bool, aborted: bool) -> tuple[str, str, str, str]:
        kind = b["kind"]
        label = self._batch_label(b)
        c = b.get("counts") or {}
        done = _safe_int(b.get("done"), 0)
        total = _safe_int(b.get("total"), 0)
        first = self._first_batch_error(b)
        err = _safe_int(c.get("errors"))
        if kind == "import":
            imported = _safe_int(c.get("imported"))
            exists = _safe_int(c.get("exists"))
            if cancelled:
                summary_label = f"已取消：{label} {done}/{total}"
                summary_detail = (
                    f"已处理 {done}/{total} · 新增 {imported} · 已在档案 {exists} · 失败 {err}"
                    "（已完成的结果已保留）"
                )
                return summary_label, summary_detail, "info", (
                    f"已取消{label}（已处理的 {done}/{total} 位结果已保留）。"
                )
            if aborted:
                summary_label = f"{label}中断 {done}/{total}"
                summary_detail = (
                    f"新增 {imported} · 已在档案 {exists} · 失败 {err} · 原因：{first}"
                    "（已完成的结果已保留）"
                )
                return summary_label, summary_detail, "error", (
                    f"{label}中断：{first}（已处理 {done}/{total} 位，结果已保留）。"
                )
            summary_label = f"{label}完成"
            summary_detail = f"新增 {imported} 位 · 已在档案 {exists} 位 · 失败 {err} 位"
            if err == 0:
                if imported == 0 and exists > 0:
                    return summary_label, summary_detail, "info", (
                        f"{label}完成：所选 {exists} 位均已在档案中。"
                    )
                if imported > 0:
                    tail = f"，{exists} 位已在档案中" if exists else ""
                    return summary_label, summary_detail, "success", (
                        f"{label}完成：新增 {imported} 位{tail}（仅保存头像与资料，不抓取作品）。"
                    )
                return summary_label, summary_detail, "info", f"{label}完成：没有需要加入档案的画师。"
            tail = f" 首个失败原因：{first}" if first else ""
            if imported + exists > 0:
                return summary_label, summary_detail, "warn", (
                    f"{label}完成：新增 {imported} 位 · 已在档案 {exists} 位 · 失败 {err} 位。{tail}"
                )
            more = f"（共 {err} 位失败）" if err > 1 else ""
            return summary_label, summary_detail, "error", f"{label}失败：{first}{more}"

        # refresh / retry
        updated = _safe_int(c.get("updated"))
        iu = _safe_int(c.get("imported_updated"))
        n = updated + iu
        skipped = _safe_int(c.get("skipped"))
        if cancelled:
            summary_label = f"已取消：{label} {done}/{total}"
            summary_detail = (
                f"已处理 {done}/{total} · 已更新 {n}（新建档 {iu}） · 失败 {err} · 跳过 {skipped}"
                "（已完成的结果已保留）"
            )
            return summary_label, summary_detail, "info", (
                f"已取消{label}（已处理 {done}/{total} 位，结果已保留）。"
            )
        if aborted:
            summary_label = f"{label}中断 {done}/{total}"
            summary_detail = (
                f"已更新 {n} · 失败 {err} · 跳过 {skipped} · 原因：{first}（已完成的结果已保留）"
            )
            return summary_label, summary_detail, "error", (
                f"{label}中断：{first}（已处理 {done}/{total} 位，结果已保留）。"
            )
        summary_label = f"{label}完成"
        new_part = f"已更新 {n} 位" + (f"（其中新建档 {iu} 位）" if iu else "")
        summary_detail = f"{new_part} · 失败 {err} 位 · 跳过 {skipped} 位"
        if err == 0:
            if n == 0 and skipped > 0:
                return summary_label, summary_detail, "info", (
                    f"{label}完成：已跳过 {skipped} 位（小红书不支持自动预览，仅保留头像）。"
                )
            if n == 0 and skipped == 0:
                return summary_label, summary_detail, "info", f"{label}完成：没有需要更新的画师。"
            skip_tail = f" · 跳过 {skipped} 位（小红书）" if skipped else ""
            new_tail = f"（其中新建档 {iu} 位）" if iu else ""
            return summary_label, summary_detail, "success", (
                f"{label}完成：已更新 {n} 位{new_tail}{skip_tail}。"
            )
        tail = f" 首个失败原因：{first}" if first else ""
        if n > 0 or skipped > 0:
            skip_tail = f" · 跳过 {skipped} 位" if skipped else ""
            return summary_label, summary_detail, "warn", (
                f"{label}完成：已更新 {n} 位 · 失败 {err} 位{skip_tail}。{tail}"
            )
        more = f"（共 {err} 位失败）" if err > 1 else ""
        skip_tail = f"；跳过 {skipped} 位" if skipped else ""
        return summary_label, summary_detail, "error", f"{label}失败：{first}{more}{skip_tail}"

    def _on_cancel_batch(self) -> None:
        b = self._batch
        if b is None or b.get("cancel"):
            return
        b["cancel"] = True
        self._render_actions()
        self._toast("将在当前批次请求完成后停止（已完成的结果会保留）。", "info")


__all__ = [
    "FollowingPage", "PAGE_SIZE", "REFRESH_BATCH", "IMPORT_BATCH",
    "STATUS_OPTIONS", "QUICK_OPTIONS", "PENDING_BATCH_LABEL",
]
