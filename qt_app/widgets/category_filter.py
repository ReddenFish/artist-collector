# -*- coding: utf-8 -*-
"""主分类 / 二级分类筛选导航（Qt 原生，独立可复用控件）。

设计（与 Web 版 ``sub|<tag>`` 语义及后端 ``/api/categories`` 对齐）：
- 主分类：全部 + 插画师（显示「画师」）/穿搭/Coser/游戏资讯/未分类；单选。
  canonical 值（插画师…）通过 ``categoryChanged(selected_main, selected_subs)`` 上报，
  空字符串表示「全部」。
- 二级分类：仅在主分类=插画师时显示，按 ``groups`` 分组（内容题材 / 画风）。
  同一组内多选是 OR，不同组之间是 AND；没有二级标签（或未选细分）的画师在「画师」
  主分类下仍会显示，只有选了细分才会被排除。切换主分类会清空已选细分。
- 计数：由 ``set_artists(base_artists)`` 的基础集合（侧栏/搜索/平台过滤之后、分类
  过滤之前）实时计算；主分类计数按 canonical 主标签分组；二级计数只统计基础集合中
  主分类=插画师且带该二级标签的画师，与结果口径一致。
- 与侧栏收藏夹、搜索、收藏/置顶/未分类、平台等互不干扰：页面只需把基础集合交给
  ``set_artists``，用 ``filter_artists``/``matches`` 得到结果；本控件不修改数据。
- 防注入：所有标签文本均经由 QLabel/QPushButton 的纯文本 API 设置，不使用富文本。

公开 API：
    categoryChanged = pyqtSignal(str, list)
    update_categories(payload, emit=True) / set_categories(...)
    set_artists(base_artists) / update_artists(...)
    set_data(artists, categories=None)
    matches(artist) / filter_artists(artists) / result_count()
    selected_main / selected_subs / selected_subtags / has_active_filters()
    summary_text()
    select_main(key, emit=True) -> bool
    toggle_subtag(tag, emit=True) -> bool
    clear_subtags(emit=True) -> bool
    clear_filters(emit=True) -> bool
    current_filters() / filters()
"""

from __future__ import annotations

import re

from PyQt5.QtCore import QPoint, QRect, QSize, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QPainter
from PyQt5.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
    QVBoxLayout, QWidget, QWidgetItem,
)

from ..theme import C, app_font
from .common import FlowLayout, clear_layout

# 主分类 canonical 值（与 app/categories.py / 后端一致）。空字符串在控件内部表示「全部」。
ALL_MAIN = ""
MAIN_TAGS = ("插画师", "穿搭", "Coser", "游戏/资讯", "未分类")
MAIN_TAG_LABELS = {
    "插画师": "画师",
    "穿搭": "穿搭",
    "Coser": "Coser",
    "游戏/资讯": "游戏/资讯",
    "未分类": "未分类",
}
MAIN_SLUGS = {
    "插画师": "illustrator",
    "穿搭": "outfit",
    "Coser": "coser",
    "游戏/资讯": "games",
    "未分类": "unclassified",
}
MAIN_ALIASES = {
    "插画师": "插画师", "插画": "插画师", "画师": "插画师", "画家": "插画师",
    "插畫師": "插画师", "artist": "插画师", "illustrator": "插画师",
    "穿搭": "穿搭", "时尚": "穿搭", "搭配": "穿搭", "outfit": "穿搭", "fashion": "穿搭",
    "coser": "Coser", "cos": "Coser", "cosplay": "Coser", "角色扮演": "Coser",
    "游戏/资讯": "游戏/资讯", "游戏资讯": "游戏/资讯", "游戏": "游戏/资讯",
    "资讯": "游戏/资讯", "game": "游戏/资讯", "game/news": "游戏/资讯", "game news": "游戏/资讯",
    "未分类": "未分类", "其他": "未分类", "其它": "未分类", "other": "未分类",
    "uncategorized": "未分类",
}
FALLBACK_GROUPS = [
    {"key": "subject", "label": "内容题材", "items": [
        "人物插画", "人物场景", "人物立绘", "纯场景", "概念设计", "同人", "原创",
        "Q版/萌系", "机械/科幻", "奇幻/怪兽", "漫画/分镜",
    ]},
    {"key": "style", "label": "画风", "items": [
        "日系", "厚涂", "赛璐璐/平涂", "水彩/绘本", "极简/线稿", "暗黑/哥特",
        "复古/怀旧", "时尚/潮流", "清新/治愈", "写实",
    ]},
]
MAX_SUB_SELECTED = 10  # 与 app/categories.MAX_SUB_TAGS 保持一致
_WS_RE = re.compile(r"\s+", re.UNICODE)


def _clean_text(value) -> str:
    if value is None:
        return ""
    return _WS_RE.sub(" ", str(value)).strip()


def _canonical_main(value, *, allow_empty_all: bool = False) -> str | None:
    """别名归一。None 表示非法；'' 仅用于筛选控件的「全部」。"""
    text = _clean_text(value)
    if not text:
        return "" if allow_empty_all else "未分类"
    if text.casefold() in ("全部", "all"):
        return "" if allow_empty_all else None
    return MAIN_ALIASES.get(text.casefold())


def _artist_main(artist) -> str:
    if not isinstance(artist, dict):
        return "未分类"
    return MAIN_ALIASES.get(_clean_text(artist.get("main_tag")).casefold()) or "未分类"


def is_crawled_artist(artist) -> bool:
    """「已爬取」口径：后端 /api/artists 的 crawler_count > 0（真实已抓取作品数）。

    注意：crawler_active 只表示配置了抓取目标，不代表已有作品；work_count 是平台
    作品数，也不等于爬虫已抓取数量。因此这里只认真实返回的 crawler_count。
    缺失/非法值按 0 处理（不把没有该字段的旧数据误算成已爬取）。
    """
    if not isinstance(artist, dict):
        return False
    raw = artist.get("crawler_count")
    if raw is None or isinstance(raw, bool):
        return False
    try:
        return int(raw) > 0
    except (TypeError, ValueError):
        return False


def _subtag_list(value) -> list[str]:
    """把 artist.sub_tags 宽松解析为字符串列表（与后端 _iter_artist_subtags 类似）。"""
    if value is None:
        return []
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        # 允许逗号/顿号/分号分隔的旧数据；正常单个标签也可直接得到自身
        pieces = re.split(r"[,，、;；]+", text)
        return [p for p in (_clean_text(x) for x in pieces) if p]
    if isinstance(value, (list, tuple, set)):
        out = []
        for item in value:
            if isinstance(item, str):
                text = _clean_text(item)
                if text:
                    out.append(text)
        return out
    return []


def _polish(widget) -> None:
    try:
        style = widget.style()
        style.unpolish(widget)
        style.polish(widget)
        widget.update()
    except Exception:
        pass


def _add_flow(flow: FlowLayout, widget: QWidget) -> None:
    widget.setParent(flow.parentWidget())
    flow.addItem(QWidgetItem(widget))
    # 运行期重建（update_categories 晚于窗口 show）时，直接加入 FlowLayout 的 QWidgetItem
    # 不会像 QLayout.addWidget 那样自动 show；显式 show 避免新按钮被隐藏、布局高度为 0。
    widget.show()


class _AutoHeightWidget(QWidget):
    """让上层布局在自动换行时按 width 查询本控件高度。"""

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        lay = self.layout()
        if lay is not None:
            try:
                h = lay.heightForWidth(int(width))
                if h > 0:
                    return h
            except Exception:
                pass
        return max(super().heightForWidth(int(width)), 24)

    def sizeHint(self) -> QSize:  # noqa: N802
        lay = self.layout()
        if lay is not None:
            try:
                hint = lay.sizeHint()
                if hint.height() > 0 and hint.width() > 0:
                    return hint
            except Exception:
                pass
        return super().sizeHint()


class ElidedSummaryLabel(QLabel):
    """单行省略的生效摘要：``text()`` 始终返回完整字符串，绘制时按可用宽度省略。"""

    def __init__(self, text: str = "", parent=None):
        super().__init__("", parent)
        self._full = ""
        self.setObjectName("catSummary")
        self.setFont(app_font(9.5, QFont.Medium))
        self.setFixedHeight(22)
        self.setMinimumWidth(40)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setText(text)

    def setText(self, text: str) -> None:  # noqa: N802
        full = "" if text is None else str(text)
        self._full = full
        self.setToolTip(full)
        self.setAccessibleName(full)
        self.updateGeometry()
        self.update()

    def text(self) -> str:
        return self._full

    def full_text(self) -> str:
        return self._full

    def sizeHint(self) -> QSize:  # noqa: N802
        fm = self.fontMetrics()
        return QSize(min(420, fm.horizontalAdvance(self._full) + 6), 22)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(40, 22)

    def paintEvent(self, _ev) -> None:  # noqa: N802
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.TextAntialiasing, True)
            p.setFont(self.font())
            p.setPen(QColor("#dbe4f2"))
            fm = p.fontMetrics()
            avail = max(0, self.width() - 2)
            shown = fm.elidedText(self._full, Qt.ElideRight, avail) if avail > 0 else ""
            p.drawText(self.rect(), int(Qt.AlignLeft | Qt.AlignVCenter), shown)
        finally:
            p.end()


class CategoryFilter(QFrame):
    """画师档案页顶部的分类筛选导航（不替代 FolderRail）。"""

    categoryChanged = pyqtSignal(str, list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("catFilter")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

        self._main_order: list[str] = list(MAIN_TAGS)
        self._main_labels: dict[str, str] = dict(MAIN_TAG_LABELS)
        self._groups: list[dict] = [dict(g, items=list(g["items"])) for g in FALLBACK_GROUPS]
        self._custom_items: list[str] = []

        self._selected_main: str = ALL_MAIN
        self._selected_subs: list[str] = []
        self._crawled_only: bool = False
        self._artists: list[dict] = []
        self._total: int = 0
        self._crawled_count: int = 0
        self._main_counts: dict[str, int] = {k: 0 for k in MAIN_TAGS}
        self._sub_counts: dict[str, int] = {}

        self.main_tab_buttons: dict[str, QPushButton] = {}
        self.crawled_btn: QPushButton | None = None
        self.sub_chip_buttons: dict[tuple[str, str], QPushButton] = {}
        self._group_rows: list[tuple[str, FlowLayout, _AutoHeightWidget]] = []

        self._build_ui()
        self._rebuild_main_buttons()
        self._rebuild_sub_groups()
        self._refresh_state()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 9, 12, 9)
        root.setSpacing(7)

        self.main_host = _AutoHeightWidget(self)
        self.main_host.setObjectName("catMainHost")
        self.main_flow = FlowLayout(self.main_host, margin=0, hspacing=5, vspacing=5)
        root.addWidget(self.main_host)

        self.sub_sep = QFrame(self)
        self.sub_sep.setObjectName("catSubSep")
        self.sub_sep.setFrameShape(QFrame.NoFrame)
        self.sub_sep.setFixedHeight(1)
        self.sub_sep.setAttribute(Qt.WA_StyledBackground, True)
        root.addWidget(self.sub_sep)

        self.sub_panel = _AutoHeightWidget(self)
        self.sub_panel.setObjectName("catSubPanel")
        sub_lay = QVBoxLayout(self.sub_panel)
        sub_lay.setContentsMargins(0, 0, 0, 0)
        sub_lay.setSpacing(6)
        self.groups_host = _AutoHeightWidget(self.sub_panel)
        self.groups_host.setObjectName("catGroupsHost")
        self.groups_layout = QVBoxLayout(self.groups_host)
        self.groups_layout.setContentsMargins(0, 0, 0, 0)
        self.groups_layout.setSpacing(5)
        sub_lay.addWidget(self.groups_host)
        root.addWidget(self.sub_panel)

        self.summary_row = QWidget(self)
        self.summary_row.setObjectName("catSummaryRow")
        self.summary_row.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        srow = QHBoxLayout(self.summary_row)
        srow.setContentsMargins(2, 1, 0, 0)
        srow.setSpacing(6)
        self.summary_label = ElidedSummaryLabel("", self.summary_row)
        self.summary_label.setAccessibleName("当前分类筛选条件")
        srow.addWidget(self.summary_label, 1)
        self.result_label = QLabel("", self.summary_row)
        self.result_label.setObjectName("catResultHint")
        self.result_label.setProperty("catRole", "result")
        self.result_label.setFont(app_font(9))
        self.result_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.result_label.setFixedHeight(22)
        self.result_label.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        srow.addWidget(self.result_label, 0)
        self.clear_sub_btn = QPushButton("清除细分", self.summary_row)
        self.clear_sub_btn.setObjectName("catClearSubs")
        self.clear_sub_btn.setProperty("catRole", "clear")
        self.clear_sub_btn.setFont(app_font(8.5))
        self.clear_sub_btn.setFixedHeight(24)
        self.clear_sub_btn.setCursor(Qt.PointingHandCursor)
        self.clear_sub_btn.setToolTip("只清除二级细分，保留主分类「画师」")
        self.clear_sub_btn.clicked.connect(lambda _checked=False: self.clear_subtags())
        srow.addWidget(self.clear_sub_btn, 0)
        self.clear_all_btn = QPushButton("清空筛选", self.summary_row)
        self.clear_all_btn.setObjectName("catClearAll")
        self.clear_all_btn.setProperty("catRole", "clear")
        self.clear_all_btn.setFont(app_font(8.5))
        self.clear_all_btn.setFixedHeight(24)
        self.clear_all_btn.setCursor(Qt.PointingHandCursor)
        self.clear_all_btn.setToolTip("清除全部分类筛选，回到「全部」")
        self.clear_all_btn.clicked.connect(lambda _checked=False: self.clear_filters())
        srow.addWidget(self.clear_all_btn, 0)
        root.addWidget(self.summary_row)

        self.setStyleSheet(self._stylesheet())

    def _stylesheet(self) -> str:
        c = C
        return f"""
        QFrame#catFilter {{
            background: {c['bg_soft']};
            border: 1px solid #252932;
            border-radius: 10px;
        }}
        QWidget#catMainHost, QWidget#catSubPanel, QWidget#catGroupsHost,
        QWidget#catSubPanel QWidget, QWidget#catMainHost QWidget, QWidget#catSummaryRow {{
            background: transparent;
        }}
        QFrame#catSubSep {{ background: #242830; border: none; }}
        QPushButton[catRole="main"] {{
            background: transparent; border: 1px solid transparent; border-radius: 8px;
            color: #aeb6c4; padding: 0 10px; font-size: 12px; font-weight: 500;
            min-height: 28px; max-height: 28px;
        }}
        QPushButton[catRole="main"]:hover {{ background: {c['surface2']}; color: {c['text']}; }}
        QPushButton[catRole="main"][catActive="true"] {{
            background: {c['accent_soft']}; border: 1px solid {c['accent_line']};
            color: #dbe9ff; font-weight: 600;
        }}
        QPushButton[catRole="main"][catActive="true"]:hover {{
            background: #263e5f; border-color: #416da6; color: #ffffff;
        }}
        QLabel[catRole="groupLabel"] {{
            color: #788393; font-size: 11px; font-weight: 600;
            padding: 0 2px 0 1px; background: transparent;
        }}
        QPushButton[catRole="sub"] {{
            background: transparent; border: 1px solid #2a2f38; border-radius: 11px;
            color: #a9b2c0; padding: 0 9px; font-size: 11.5px; font-weight: 500;
            min-height: 24px; max-height: 24px;
        }}
        QPushButton[catRole="sub"]:hover {{ background: {c['surface2']}; border-color: #3a414b; color: {c['text']}; }}
        QPushButton[catRole="sub"][catZero="true"] {{ color: #5f6875; border-color: #252a32; }}
        QPushButton[catRole="sub"][catZero="true"]:hover {{ color: #9aa4b3; border-color: #3a414b; background: #202329; }}
        QPushButton[catRole="sub"][catActive="true"] {{
            background: #24364e; border: 1px solid #3e6292; color: #d7e6ff; font-weight: 600;
        }}
        QPushButton[catRole="sub"][catActive="true"]:hover {{
            background: #2a405d; border-color: #4f7db6; color: #ffffff;
        }}
        QPushButton[catRole="sub"][catZero="true"][catActive="true"] {{
            background: #24364e; border: 1px solid #3e6292; color: #cfdef4;
        }}
        QLabel#catResultHint {{ color: #cdd4df; background: transparent; font-size: 11.5px; }}
        QLabel#catResultHint[catEmpty="true"] {{ color: {c['red']}; }}
        QPushButton[catRole="clear"] {{
            background: transparent; border: 1px solid transparent; border-radius: 6px;
            color: #9fb9e0; padding: 0 7px; font-size: 11px; min-height: 24px; max-height: 24px;
        }}
        QPushButton[catRole="clear"]:hover {{ background: #1f2b3d; color: #dbe8ff; border-color: #344c6b; }}
        QPushButton[catRole="clear"]:disabled {{ color: #525b68; background: transparent; border-color: transparent; }}
        QPushButton[catRole="crawled"] {{
            background: transparent; border: 1px solid #2c333d; border-radius: 14px;
            color: #97a3b4; font-weight: 600; padding: 0 11px; font-size: 11px;
            min-height: 28px; max-height: 28px;
        }}
        QPushButton[catRole="crawled"]:hover {{ background: {c['surface2']}; color: {c['text']}; border-color: #3a414b; }}
        QPushButton[catRole="crawled"][catActive="true"] {{
            background: {c['accent_soft']}; color: #dbe9ff; border-color: {c['accent_line']};
        }}
        QPushButton[catRole="crawled"][catZero="true"] {{ color: #626c7a; }}
        QPushButton[catRole="crawled"][catZero="true"][catActive="true"] {{ color: #b7c8e6; }}
        QLabel#catEmptyHint {{ color: #788393; font-size: 11.5px; padding: 3px 2px; }}
        """

    # ------------------------------------------------------------- rebuild
    def _display_groups(self) -> list[dict]:
        groups: list[dict] = []
        seen: set[str] = set()
        builtin_keys = set()
        for g in self._groups:
            items = list(g.get("items") or [])
            key = str(g.get("key") or "")
            if key in seen:
                continue
            seen.add(key)
            groups.append({"key": key, "label": str(g.get("label") or key), "items": items})
            for item in items:
                builtin_keys.add(item.casefold())
        extras = [x for x in self._custom_items if x.casefold() not in builtin_keys]
        if extras and "custom" not in seen:
            groups.append({"key": "custom", "label": "自定义", "items": extras})
        return groups

    def _active_groups(self) -> list[dict]:
        return self._display_groups()

    def _lookup_map(self) -> dict[str, str]:
        lookup: dict[str, str] = {}
        for g in self._display_groups():
            for item in g["items"]:
                lookup.setdefault(item.casefold(), item)
        return lookup

    def _canon_subtag(self, tag, lookup: dict[str, str] | None = None) -> str:
        text = _clean_text(tag)
        if not text:
            return ""
        table = lookup if lookup is not None else self._lookup_map()
        return table.get(text.casefold(), "")

    def _rebuild_main_buttons(self) -> None:
        clear_layout(self.main_flow)
        self.main_tab_buttons = {}
        self.crawled_btn = None
        keys = [ALL_MAIN] + list(self._main_order)
        for key in keys:
            label = "全部" if key == ALL_MAIN else self._main_labels.get(key, key)
            btn = QPushButton("", self.main_host)
            btn.setObjectName("catMainTab_" + ("all" if key == ALL_MAIN else MAIN_SLUGS.get(key, "tag")))
            btn.setProperty("catRole", "main")
            btn.setProperty("catKey", key)
            btn.setProperty("catActive", "false")
            btn.setFont(app_font(9.5, QFont.Medium))
            btn.setFixedHeight(28)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFocusPolicy(Qt.TabFocus)
            btn.clicked.connect(lambda _checked=False, k=key: self.select_main(k))
            _add_flow(self.main_flow, btn)
            self.main_tab_buttons[key] = btn
        # 「已爬取」快捷筛选：位于主分类同一行末尾，可与主/二级分类、搜索、侧栏叠加。
        crawl_btn = QPushButton("已爬取 0", self.main_host)
        crawl_btn.setObjectName("catCrawledToggle")
        crawl_btn.setProperty("catRole", "crawled")
        crawl_btn.setProperty("catActive", "false")
        crawl_btn.setProperty("catZero", "false")
        crawl_btn.setFont(app_font(9.2, QFont.DemiBold))
        crawl_btn.setFixedHeight(28)
        crawl_btn.setCursor(Qt.PointingHandCursor)
        crawl_btn.setFocusPolicy(Qt.TabFocus)
        crawl_btn.setAccessibleName("只看已爬取画师")
        crawl_btn.setToolTip("只看爬虫已抓取到作品的画师（crawler_count > 0）；可与其他筛选叠加")
        crawl_btn.clicked.connect(lambda _checked=False: self.toggle_crawled_only())
        _add_flow(self.main_flow, crawl_btn)
        self.crawled_btn = crawl_btn
        self.main_host.updateGeometry()

    def _rebuild_sub_groups(self) -> None:
        clear_layout(self.groups_layout)
        self.sub_chip_buttons = {}
        self._group_rows = []
        groups = self._active_groups()
        for g in groups:
            gkey, label = g["key"], g["label"]
            host = _AutoHeightWidget(self.groups_host)
            host.setObjectName("catGroupRow_" + re.sub(r"[^a-zA-Z0-9_]+", "_", gkey or "group"))
            flow = FlowLayout(host, margin=0, hspacing=4, vspacing=4)
            lab = QLabel(label, host)
            lab.setObjectName("catGroupLabel_" + re.sub(r"[^a-zA-Z0-9_]+", "_", gkey or "group"))
            lab.setProperty("catRole", "groupLabel")
            lab.setFont(app_font(8.3, QFont.DemiBold))
            lab.setFixedHeight(24)
            lab.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            lab.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            lab.setToolTip(f"{label}（同组可多选：任一命中即可）")
            lab.setAccessibleName("二级分类组：" + label)
            _add_flow(flow, lab)
            for idx, item in enumerate(g["items"]):
                btn = QPushButton("", host)
                slug = re.sub(r"[^a-zA-Z0-9_]+", "_", gkey or "group")
                btn.setObjectName(f"catChip_{slug}_{idx}")
                btn.setProperty("catRole", "sub")
                btn.setProperty("catGroupKey", gkey)
                btn.setProperty("catTag", item)
                btn.setProperty("catActive", "false")
                btn.setProperty("catZero", "false")
                btn.setFont(app_font(8.8))
                btn.setFixedHeight(24)
                btn.setCursor(Qt.PointingHandCursor)
                btn.setFocusPolicy(Qt.TabFocus)
                btn.clicked.connect(lambda _checked=False, t=item: self.toggle_subtag(t))
                _add_flow(flow, btn)
                self.sub_chip_buttons[(gkey, item)] = btn
            self.groups_layout.addWidget(host)
            self._group_rows.append((gkey, flow, host))
        if not groups:
            hint = QLabel("暂无二级分类数据", self.groups_host)
            hint.setObjectName("catEmptyHint")
            hint.setFont(app_font(9))
            hint.setFixedHeight(24)
            self.groups_layout.addWidget(hint)
        self.groups_host.updateGeometry()

    # --------------------------------------------------------- data upwards
    def update_categories(self, payload, emit: bool = True) -> bool:
        """接收 GET /api/categories 响应（也接受已解包的 data / categories 列表）。"""
        if not isinstance(payload, dict):
            return False
        raw = payload
        if not any(k in raw for k in ("groups", "main_tag_labels", "custom_items", "categories")):
            if isinstance(raw.get("data"), dict):
                raw = raw["data"]
        parsed_any = False
        groups_provided = False
        custom_provided = False

        labels = raw.get("main_tag_labels")
        if isinstance(labels, dict) and labels:
            order: list[str] = []
            new_labels: dict[str, str] = {}
            for key, value in labels.items():
                canon = MAIN_ALIASES.get(_clean_text(key).casefold())
                if not canon or canon in new_labels:
                    continue
                label = _clean_text(value) or MAIN_TAG_LABELS.get(canon, canon)
                new_labels[canon] = label
                order.append(canon)
            for canon in MAIN_TAGS:  # 缺项补默认，且后端顺序优先
                if canon not in new_labels:
                    new_labels[canon] = MAIN_TAG_LABELS.get(canon, canon)
                    order.append(canon)
            self._main_order = order
            self._main_labels = new_labels
            parsed_any = True

        raw_groups = raw.get("groups")
        if raw_groups is None and isinstance(raw.get("categories"), list):
            raw_groups = raw["categories"]
        if isinstance(raw_groups, list):
            groups_provided = True
            parsed_any = True
            new_groups: list[dict] = []
            seen_keys: set[str] = set()
            for g in raw_groups:
                if not isinstance(g, dict):
                    continue
                key = _clean_text(g.get("key")) or "group"
                if key in seen_keys:
                    continue
                label = _clean_text(g.get("label") or g.get("name")) or key
                items_raw = g.get("items")
                items: list[str] = []
                seen_items: set[str] = set()
                if isinstance(items_raw, list):
                    for x in items_raw:
                        text = _clean_text(x.get("name") if isinstance(x, dict) else x)
                        if text and text.casefold() not in seen_items:
                            seen_items.add(text.casefold())
                            items.append(text)
                seen_keys.add(key)
                new_groups.append({"key": key, "label": label, "items": items})
            self._groups = new_groups

        if isinstance(raw.get("custom_items"), list):
            custom_provided = True
            parsed_any = True
            out_custom: list[str] = []
            seen_c: set[str] = set()
            for x in raw["custom_items"]:
                text = _clean_text(x.get("name") if isinstance(x, dict) else x)
                if text and text.casefold() not in seen_c:
                    seen_c.add(text.casefold())
                    out_custom.append(text)
            self._custom_items = out_custom
        elif groups_provided and "custom_items" not in raw:
            self._custom_items = []
        if not parsed_any:
            return False

        old_main, old_subs = self._selected_main, list(self._selected_subs)
        if self._selected_main and self._selected_main not in self._main_order:
            self._selected_main = ALL_MAIN
            self._selected_subs = []
        if self._selected_main != "插画师":
            self._selected_subs = []
        else:
            lookup = self._lookup_map()
            ordered = self._ordered_subs(lookup)
            self._selected_subs = ordered[:MAX_SUB_SELECTED]

        self._rebuild_main_buttons()
        self._rebuild_sub_groups()
        self._refresh_state()
        if emit and (self._selected_main, self._selected_subs) != (old_main, old_subs):
            self._emit_changed()
        return True

    # ``set_categories`` 是 update_categories 的直观别名。
    def set_categories(self, payload, emit: bool = True) -> bool:
        return self.update_categories(payload, emit=emit)

    def set_artists(self, artists, emit: bool = False) -> "CategoryFilter":
        """更新基础集合（侧栏/搜索/平台过滤后、分类过滤前）；保留当前选择，不重建按钮。"""
        items: list[dict] = []
        if isinstance(artists, (list, tuple)):
            items = [a for a in artists if isinstance(a, dict)]
        self._artists = items
        self._recompute_counts()
        self._refresh_state()
        return self

    def update_artists(self, artists) -> "CategoryFilter":
        return self.set_artists(artists)

    def set_data(self, artists, categories=None) -> "CategoryFilter":
        if categories is not None:
            self.update_categories(categories)
        return self.set_artists(artists)

    def _recompute_counts(self) -> None:
        artists = self._artists
        self._total = len(artists)
        self._crawled_count = sum(1 for a in artists if is_crawled_artist(a))
        main_counts: dict[str, int] = {}
        for canon in self._main_order:
            main_counts[canon] = 0
        for tag in MAIN_TAGS:
            main_counts.setdefault(tag, 0)
        lookup = self._lookup_map()
        sub_counts: dict[str, int] = {item.casefold(): 0 for item in lookup.values()}
        for artist in artists:
            main = _artist_main(artist)
            main_counts[main] = main_counts.get(main, 0) + 1
            if main != "插画师":
                continue
            seen: set[str] = set()
            for raw_tag in _subtag_list(artist.get("sub_tags")):
                canon = self._canon_subtag(raw_tag, lookup)
                if not canon:
                    continue
                key = canon.casefold()
                if key not in seen:
                    seen.add(key)
                    if key in sub_counts:
                        sub_counts[key] += 1
        self._main_counts = main_counts
        self._sub_counts = sub_counts

    # --------------------------------------------------------- selection
    def _ordered_subs(self, lookup: dict[str, str] | None = None) -> list[str]:
        table = lookup if lookup is not None else self._lookup_map()
        chosen = {item.casefold() for item in self._selected_subs}
        ordered: list[str] = []
        for g in self._active_groups():
            for item in g["items"]:
                if item.casefold() in chosen:
                    ordered.append(item)
                    chosen.discard(item.casefold())
        # 理论上不应有残留；保留无法归组的已选项不崩溃（忽略）。
        return ordered

    def _selected_by_group(self) -> dict[str, list[str]]:
        selected = {x.casefold() for x in self._selected_subs}
        out: dict[str, list[str]] = {}
        for g in self._active_groups():
            picked = [item for item in g["items"] if item.casefold() in selected]
            if picked:
                out[g["key"]] = picked
        return out

    def select_main(self, key, emit: bool = True) -> bool:
        canon = _canonical_main(key, allow_empty_all=True)
        if canon is None:
            return False
        new_main = canon
        new_subs = list(self._selected_subs) if new_main == "插画师" else []
        if new_main == self._selected_main and new_subs == self._selected_subs:
            return False
        self._selected_main = new_main
        self._selected_subs = self._ordered_subs() if new_main == "插画师" else []
        self._refresh_state()
        if emit:
            self._emit_changed()
        return True

    def toggle_subtag(self, tag, emit: bool = True) -> bool:
        if self._selected_main != "插画师":
            return False
        lookup = self._lookup_map()
        canon = self._canon_subtag(tag, lookup)
        if not canon:
            return False
        chosen = {x.casefold() for x in self._selected_subs}
        key = canon.casefold()
        if key in chosen:
            chosen.discard(key)
            changed = True
        else:
            if len(self._selected_subs) >= MAX_SUB_SELECTED:
                return False
            chosen.add(key)
            changed = True
        # 按分组顺序稳定重排
        ordered: list[str] = []
        for g in self._active_groups():
            for item in g["items"]:
                if item.casefold() in chosen:
                    ordered.append(item)
        self._selected_subs = ordered
        self._refresh_state()
        if changed and emit:
            self._emit_changed()
        return changed

    def clear_subtags(self, emit: bool = True) -> bool:
        if not self._selected_subs:
            return False
        self._selected_subs = []
        self._refresh_state()
        if emit:
            self._emit_changed()
        return True

    def clear_filters(self, emit: bool = True) -> bool:
        if self._selected_main == ALL_MAIN and not self._selected_subs and not self._crawled_only:
            return False
        self._selected_main = ALL_MAIN
        self._selected_subs = []
        self._crawled_only = False
        self._refresh_state()
        if emit:
            self._emit_changed()
        return True

    def set_crawled_only(self, value, emit: bool = True) -> bool:
        """切换「已爬取」筛选（与主/二级分类、搜索、文件夹等条件叠加）。"""
        new_value = bool(value)
        if new_value == self._crawled_only:
            return False
        self._crawled_only = new_value
        self._refresh_state()
        if emit:
            self._emit_changed()
        return True

    def toggle_crawled_only(self, emit: bool = True) -> bool:
        return self.set_crawled_only(not self._crawled_only, emit=emit)

    def _emit_changed(self) -> None:
        self.categoryChanged.emit(self._selected_main, list(self._selected_subs))

    # ----------------------------------------------------------- public API
    @property
    def selected_main(self) -> str:
        return self._selected_main

    @property
    def selected_main_label(self) -> str:
        if not self._selected_main:
            return ""
        return self._main_labels.get(self._selected_main, self._selected_main)

    @property
    def selected_subs(self) -> list[str]:
        return list(self._selected_subs)

    @property
    def selected_subtags(self) -> list[str]:
        return list(self._selected_subs)

    @property
    def crawled_only(self) -> bool:
        return bool(self._crawled_only)

    @property
    def crawled_count(self) -> int:
        return int(self._crawled_count)

    @property
    def total(self) -> int:
        return self._total

    def main_count(self, key) -> int:
        canon = _canonical_main(key, allow_empty_all=True)
        if canon is None:
            return 0
        if canon == ALL_MAIN:
            return self._total
        return int(self._main_counts.get(canon, 0))

    def subtag_count(self, tag) -> int:
        canon = self._canon_subtag(tag)
        if not canon:
            return 0
        return int(self._sub_counts.get(canon.casefold(), 0))

    def has_active_filters(self) -> bool:
        return bool(self._selected_main) or bool(self._selected_subs) or bool(self._crawled_only)

    def active_condition_count(self) -> int:
        return (1 if self._selected_main else 0) + len(self._selected_subs) + (1 if self._crawled_only else 0)

    def summary_text(self) -> str:
        if not self.has_active_filters():
            return ""
        main_label = self._main_labels.get(self._selected_main, self._selected_main)
        parts: list[str] = []
        by_group = self._selected_by_group()
        for g in self._active_groups():
            picked = by_group.get(g["key"]) or []
            if picked:
                parts.append("、".join(picked))
        conditions = self.active_condition_count()
        tokens: list[str] = []
        if main_label:
            tokens.append(main_label)
        if self._crawled_only:
            tokens.append("已爬取")
        if parts:
            tokens.append(" / ".join(parts))
        tokens.append(f"{conditions} 项")
        return " · ".join(tokens)

    def current_filters(self) -> dict:
        return {"main": self._selected_main, "sub_tags": list(self._selected_subs),
                "crawled_only": bool(self._crawled_only)}

    def filters(self) -> dict:
        return self.current_filters()

    def matches(self, artist: dict) -> bool:
        if not isinstance(artist, dict):
            return not self.has_active_filters()
        if self._crawled_only and not is_crawled_artist(artist):
            return False
        if self._selected_main:
            if _artist_main(artist) != self._selected_main:
                return False
        if self._selected_main == "插画师" and self._selected_subs:
            lookup = self._lookup_map()
            tags = set()
            for raw in _subtag_list(artist.get("sub_tags")):
                canon = self._canon_subtag(raw, lookup)
                if canon:
                    tags.add(canon.casefold())
            by_group = self._selected_by_group()
            if not by_group:
                return False
            for picked in by_group.values():
                if not any(item.casefold() in tags for item in picked):
                    return False
        return True

    def filter_artists(self, artists) -> list[dict]:
        if not self.has_active_filters():
            return [a for a in (artists or []) if isinstance(a, dict)]
        return [a for a in (artists or []) if self.matches(a)]

    def result_count(self) -> int:
        return sum(1 for a in self._artists if self.matches(a))

    # ----------------------------------------------------------- refresh UI
    def _refresh_state(self) -> None:
        # 清理选择中已经失效的标签（update_categories 已处理；这里兜底）
        lookup = self._lookup_map()
        if self._selected_subs:
            valid = {self._canon_subtag(x, lookup).casefold() for x in self._selected_subs}
            valid.discard("")
            before = list(self._selected_subs)
            self._selected_subs = self._ordered_subs(lookup)
            if self._selected_subs != before:
                # 不自动 emit（调用方 update_categories 会比对并 emit）；仅保持 UI 一致。
                pass

        for key, btn in self.main_tab_buttons.items():
            label = "全部" if key == ALL_MAIN else self._main_labels.get(key, key)
            count = self._total if key == ALL_MAIN else int(self._main_counts.get(key, 0))
            active = (key == self._selected_main)
            btn.setText(f"{label} {count}")
            btn.setProperty("catCount", int(count))
            btn.setProperty("catActive", "true" if active else "false")
            btn.setAccessibleName(
                f"主分类：{label}，{count} 位画师，{'已选中' if active else '未选中'}"
            )
            btn.setToolTip(f"主分类：{label}（{count} 位画师）" + (" · 已选中" if active else ""))
            _polish(btn)

        crawl_btn = self.crawled_btn
        if crawl_btn is not None:
            try:
                count = int(self._crawled_count)
                active = bool(self._crawled_only)
                crawl_btn.setText(f"已爬取 {count}")
                crawl_btn.setProperty("catCount", count)
                crawl_btn.setProperty("catActive", "true" if active else "false")
                crawl_btn.setProperty("catZero", "true" if count == 0 else "false")
                crawl_btn.setAccessibleName(
                    f"只看已爬取画师，当前有 {count} 位，{'已选中' if active else '未选中'}"
                )
                crawl_btn.setToolTip(
                    f"只看爬虫已抓取到作品的画师（crawler_count > 0，共 {count} 位）"
                    + (" · 已选中" if active else "")
                )
                _polish(crawl_btn)
            except RuntimeError:
                pass

        chosen = {x.casefold() for x in self._selected_subs}
        for (gkey, item), btn in self.sub_chip_buttons.items():
            count = int(self._sub_counts.get(item.casefold(), 0))
            active = item.casefold() in chosen
            btn.setText(f"{item} {count}")
            btn.setProperty("catCount", int(count))
            btn.setProperty("catActive", "true" if active else "false")
            btn.setProperty("catZero", "true" if count == 0 else "false")
            btn.setAccessibleName(
                f"二级分类：{item}，当前有 {count} 位画师，{'已选中' if active else '未选中'}"
            )
            btn.setToolTip(
                f"二级分类：{item}（{count} 位画师）· 同组可多选（任一命中），跨组需同时满足"
                + (" · 已选中" if active else "")
            )
            _polish(btn)

        is_illus = self._selected_main == "插画师"
        active_filters = self.has_active_filters()
        self.sub_sep.setVisible(is_illus)
        self.sub_panel.setVisible(is_illus)
        self.summary_row.setVisible(active_filters)
        if active_filters:
            n = self.result_count()
            self.summary_label.setText(self.summary_text())
            self.result_label.setText(f"命中 {n} 位")
            self.result_label.setProperty("catEmpty", "true" if n == 0 else "false")
            _polish(self.result_label)
            self.clear_all_btn.setVisible(True)
            self.clear_all_btn.setEnabled(True)
            self.clear_sub_btn.setVisible(is_illus)
            self.clear_sub_btn.setEnabled(bool(self._selected_subs))
        else:
            self.summary_label.setText("")
            self.result_label.setText("")
            self.clear_all_btn.setVisible(False)
            self.clear_all_btn.setEnabled(False)
            self.clear_sub_btn.setVisible(False)
            self.clear_sub_btn.setEnabled(False)

        self._relayout()

    def _relayout(self) -> None:
        for host in [self.main_host, self.groups_host, self.sub_panel]:
            if host is not None:
                host.updateGeometry()
        for _gkey, flow, host in self._group_rows:
            flow.invalidate()
            host.updateGeometry()
        lay = self.layout()
        if lay is not None:
            lay.invalidate()
            lay.activate()
        self.updateGeometry()
        self.update()

    # 让 QVBoxLayout 在空间变化时按 width 重新询问高度（自动换行不截断）。
    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        lay = self.layout()
        if lay is not None:
            try:
                h = lay.heightForWidth(int(width))
                if h > 0:
                    return h
            except Exception:
                pass
        return super().heightForWidth(int(width))


__all__ = [
    "CategoryFilter", "ElidedSummaryLabel",
    "ALL_MAIN", "MAIN_TAGS", "MAIN_TAG_LABELS", "MAIN_SLUGS",
    "is_crawled_artist",
]
