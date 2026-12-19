"""Qt 原生「画师档案」页（首屏）。

布局：左侧 FolderRail（全部/收藏/置顶/未分类 + 收藏夹树），右侧工具栏 + 虚拟化
ArtistGrid。数据全部来自本机后端（GET /api/artists、GET /api/folders）；收藏/置顶/
移动/新建收藏夹/重命名/删除通过既有写 API 完成，并先在本地乐观更新。
"""
from __future__ import annotations

import json
import re
import time
import traceback
from urllib.parse import quote

from PyQt5.QtCore import QPointF, QRectF, QSettings, QTimer, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QKeySequence, QPainter, QPen
from PyQt5.QtWidgets import (
    QCheckBox, QComboBox, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
    QMessageBox, QPushButton, QShortcut, QSizePolicy, QSlider, QStackedWidget,
    QVBoxLayout, QWidget,
)

from ..api import ApiError
from ..theme import C, app_font
from ..widgets.artist_grid import ArtistGrid
from ..widgets.category_filter import CategoryFilter
from ..widgets.common import make_button
from ..widgets.folder_rail import (
    BUILTIN_ROOT_IDS, FOLDER_COLOR_LABELS, FolderRail, KIND_ALL, KIND_FAVORITE, KIND_FOLDER,
    KIND_MASTER, KIND_PINNED, KIND_UNCLASSIFIED, MAX_FOLDER_DEPTH,
)
from .base import BasePage

SORT_OPTIONS = [
    ("smart", "默认（置顶/收藏优先）"),
    ("followers", "粉丝数 ↓"),
    ("work_likes", "作品获赞 ↓"),
    ("works", "作品数 ↓"),
    ("recent", "最近更新 ↓"),
    ("name", "名称 A → Z"),
]

VIEW_OPTIONS = [
    ("compact", "紧凑网格", 200, 270),
    ("standard", "标准网格", 228, 340),
    ("large", "大图网格", 300, 400),
]

# 「封面大小」滑条：按当前网格视图基准尺寸等比缩放（compact/standard/large 均适用）。
ZOOM_MIN = 70
ZOOM_MAX = 150
ZOOM_DEFAULT = 100


class _TickCheckBox(QCheckBox):
    """主题 QSS 只画了强调色方块，这里补一个清晰的白色对勾（选中态）。"""

    def paintEvent(self, ev):
        super().paintEvent(ev)
        if not self.isChecked():
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(QPen(QColor("#ffffff"), 1.9, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        top = (self.height() - 16) / 2.0
        p.drawLine(QPointF(3.8, top + 8.5), QPointF(6.8, top + 11.4))
        p.drawLine(QPointF(6.8, top + 11.4), QPointF(12.1, top + 5.1))


class _ZoomSlider(QSlider):
    """封面大小滑条：额外支持双击滑块快速回到 100%。"""

    def mouseDoubleClickEvent(self, ev):
        self.setValue(ZOOM_DEFAULT)
        ev.accept()


class _RailResizeHandle(QWidget):
    """收藏夹与右侧内容之间的细拖动条：拖动即时调宽，双击恢复默认 252px。"""

    dragStarted = pyqtSignal()
    dragMoved = pyqtSignal(int)
    dragFinished = pyqtSignal()
    resetRequested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("railResizeHandle")
        self.setAccessibleName("调整收藏夹宽度")
        self.setToolTip("拖动调整收藏夹宽度（双击恢复默认 252px）")
        self.setFixedWidth(14)
        self.setMinimumHeight(60)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        self.setCursor(Qt.SplitHCursor)
        self.setMouseTracking(True)
        self._hover = False
        self._drag = False
        self._press_global_x = 0

    def enterEvent(self, ev):
        self._hover = True
        self.update()
        super().enterEvent(ev)

    def leaveEvent(self, ev):
        self._hover = False
        self.update()
        super().leaveEvent(ev)

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self._drag = True
            self._press_global_x = ev.globalPos().x()
            self.update()
            self.dragStarted.emit()
            ev.accept()
            return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        if self._drag:
            self.dragMoved.emit(int(ev.globalPos().x() - self._press_global_x))
            ev.accept()
            return
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev):
        if self._drag and ev.button() == Qt.LeftButton:
            self._drag = False
            self.update()
            self.dragFinished.emit()
            ev.accept()
            return
        super().mouseReleaseEvent(ev)

    def mouseDoubleClickEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self.resetRequested.emit()
            ev.accept()
            return
        super().mouseDoubleClickEvent(ev)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        active = self._hover or self._drag
        if active:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(C["accent"]))
            p.setOpacity(0.10)
            p.drawRoundedRect(QRectF(2.0, 6.0, w - 4.0, h - 12.0), 4.0, 4.0)
            p.setOpacity(1.0)
        # 细竖轨：让左右区域的分界在静止时也能被看见。
        p.setPen(QPen(QColor(C["border"]), 1.0))
        p.drawLine(QPointF(w / 2.0, 14.0), QPointF(w / 2.0, h - 14.0))
        # 中央短握把：hover / 拖动时高亮为克制强调蓝。
        grip = QColor(C["accent"] if active else C["dim"])
        p.setPen(Qt.NoPen)
        p.setBrush(grip)
        p.drawRoundedRect(QRectF(w / 2.0 - 1.5, h / 2.0 - 24.0, 3.0, 48.0), 1.5, 1.5)
        p.end()


class ArtistsPage(BasePage):
    def __init__(self, shell):
        super().__init__(shell)
        self.shell = shell
        self._artists: list[dict] = []
        self._folders_payload: dict | None = None
        self._folders_available = True
        self._folders_warning = ""
        self._folders_flat: list[dict] = []

        self._loaded = False
        self._closed = False
        self._loading = False
        self._load_seq = 0
        self._last_loaded = 0.0
        self._error = ""
        self._filter_kind = KIND_ALL
        self._filter_folder = ""
        self._filter_label = "全部画师"
        self._query = ""
        self._sort = "smart"
        self._view_mode = "standard"
        self._include_sub_settings = QSettings("ArtistCollector", "QtApp")
        self._view_settings = QSettings("ArtistCollector", "QtApp")
        self._rail_settings = QSettings("ArtistCollector", "QtApp")
        self._rail_width = self._load_rail_width()
        self._rail_drag_start_width = self._rail_width
        self._rail_drag_active = False
        self._card_zoom = self._load_card_zoom()
        self._include_memory: dict[str, bool] = self._load_include_memory()
        self._include_subfolders = self._remembered_include(self._include_key_for(KIND_ALL, ""))
        self._folder_move_inflight: set[str] = set()
        self._folder_delete_inflight: set[str] = set()
        self._busy_actions: set[str] = set()
        self._state_mode = ""
        self._state_btn_text = ""

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(220)
        self._search_timer.timeout.connect(self._apply_view)

        self._build_ui()
        self._apply_card_scale()
        self._show_state("正在读取画师档案…", "正在连接本机服务，加载画师与收藏夹…", loading=True)

    # ======================================================================
    # UI construction
    # ======================================================================
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)

        # ---- page header --------------------------------------------------
        head = QHBoxLayout()
        head.setContentsMargins(4, 0, 4, 0)
        head.setSpacing(12)
        title = QLabel("画师档案")
        title.setProperty("role", "title")
        head.addWidget(title)
        sub = QLabel("Eagle 式深色档案库 · 拖拽卡片到收藏夹即可整理")
        sub.setProperty("role", "dim")
        sub.setStyleSheet("padding-top:8px;")
        head.addWidget(sub)
        head.addStretch(1)
        self._count_label = QLabel("")
        self._count_label.setProperty("role", "muted")
        self._count_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        head.addWidget(self._count_label)
        # DSH 自动分类入口（统一由 _install_dsh_entry 区块安装，便于后续与分类筛选整合）。
        self._install_dsh_entry(head)
        root.addLayout(head)

        # ---- body: rail + content -----------------------------------------
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        self.rail = FolderRail(self)
        self.rail.filterChanged.connect(self._on_filter_changed)
        self.rail.artistDropped.connect(self._on_artist_dropped)
        self.rail.artistsDropped.connect(self._on_artists_dropped)
        self.rail.renameRequested.connect(self._rename_folder)
        self.rail.addFolderRequested.connect(self._create_folder)
        self.rail.createFolderRequested.connect(self._submit_create_folder)
        self.rail.renameSubmitted.connect(self._submit_inline_rename)
        self.rail.renameCancelled.connect(self._on_inline_rename_cancelled)
        self.rail.folderMoveRequested.connect(self._move_folder)
        self.rail.deleteRequested.connect(self._delete_folder)
        self.rail.colorRequested.connect(self._set_folder_color)
        body.addWidget(self.rail)
        self._rail_handle = _RailResizeHandle(self)
        self._rail_handle.dragStarted.connect(self._on_rail_drag_started)
        self._rail_handle.dragMoved.connect(self._on_rail_drag_moved)
        self._rail_handle.dragFinished.connect(self._on_rail_drag_finished)
        self._rail_handle.resetRequested.connect(self._reset_rail_width)
        body.addWidget(self._rail_handle)

        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(10)

        # ---- toolbar ------------------------------------------------------
        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(8)

        self._search = QLineEdit()
        self._search.setObjectName("artistSearch")
        self._search.setPlaceholderText("搜索姓名、标签、简介、别名…")
        self._search.setClearButtonEnabled(True)
        self._search.setFixedHeight(36)
        self._search.setMinimumWidth(160)
        self._search.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._search.setStyleSheet(
            f"QLineEdit#artistSearch {{ background:{C['surface']}; border:1px solid {C['border']}; border-radius:9px; "
            f"padding:7px 12px; color:{C['text']}; font-size:12.5px; }}"
            f"QLineEdit#artistSearch:focus {{ border-color:{C['accent_line']}; background:{C['bg_soft']}; }}"
        )
        self._search.textChanged.connect(self._on_search_changed)
        self._search.returnPressed.connect(self._apply_view_now)
        bar.addWidget(self._search, 1)

        self._sort_combo = QComboBox()
        self._sort_combo.setFixedHeight(36)
        self._sort_combo.setMinimumWidth(164)
        for key, label in SORT_OPTIONS:
            self._sort_combo.addItem(label, key)
        self._sort_combo.setToolTip("排序方式（收藏与置顶在「默认」中始终优先）")
        self._sort_combo.currentIndexChanged.connect(self._on_sort_changed)
        bar.addWidget(self._sort_combo)

        self._view_combo = QComboBox()
        self._view_combo.setFixedHeight(36)
        self._view_combo.setMinimumWidth(112)
        for key, label, _mn, _mx in VIEW_OPTIONS:
            self._view_combo.addItem(label, key)
        self._view_combo.setCurrentIndex(1)
        self._view_combo.setToolTip("卡片网格视图")
        self._view_combo.currentIndexChanged.connect(self._on_view_changed)
        bar.addWidget(self._view_combo)

        self._refresh_btn = make_button("刷新", "", "artistRefreshBtn", "重新读取画师与收藏夹（F5 / Ctrl+R）")
        self._refresh_btn.setFixedHeight(36)
        self._refresh_btn.setMinimumWidth(64)
        self._refresh_btn.clicked.connect(lambda: self.refresh(force=True))
        bar.addWidget(self._refresh_btn)
        right.addLayout(bar)

        # ---- 封面大小：水平拖动条，实时缩放封面/卡片（仅重排网格，不重置筛选/滚动） -----
        self._zoom_bar = QFrame(self)
        self._zoom_bar.setObjectName("artistCoverZoomBar")
        self._zoom_bar.setFixedHeight(42)
        self._zoom_bar.setStyleSheet(
            f"QFrame#artistCoverZoomBar {{ background:{C['surface']}; border:1px solid {C['border_soft']}; "
            f"border-radius:10px; }}"
        )
        zoom_row = QHBoxLayout(self._zoom_bar)
        zoom_row.setContentsMargins(12, 0, 10, 0)
        zoom_row.setSpacing(8)
        zoom_title = QLabel("封面大小", self._zoom_bar)
        zoom_title.setObjectName("artistCoverZoomLabel")
        zoom_title.setStyleSheet(
            f"color:{C['text']}; font-size:12px; font-weight:600; background:transparent;"
        )
        zoom_row.addWidget(zoom_title)
        self._zoom_slider = _ZoomSlider(Qt.Horizontal, self._zoom_bar)
        self._zoom_slider.setObjectName("artistCoverZoom")
        self._zoom_slider.setAccessibleName("封面大小")
        self._zoom_slider.setRange(ZOOM_MIN, ZOOM_MAX)
        self._zoom_slider.setSingleStep(5)
        self._zoom_slider.setPageStep(10)
        self._zoom_slider.setTracking(True)
        self._zoom_slider.setFixedWidth(228)
        self._zoom_slider.setFixedHeight(24)
        self._zoom_slider.setCursor(Qt.PointingHandCursor)
        self._zoom_slider.setToolTip(
            "左右拖动即时缩放封面与卡片（70%–150%）；在当前网格视图（紧凑/标准/大图）基础上等比缩放，\n"
            "保留当前筛选与滚动位置。双击滑块或点「重置」回到 100%。"
        )
        self._zoom_slider.setStyleSheet(
            f"QSlider#artistCoverZoom::groove:horizontal {{ height:4px; background:{C['surface2']}; "
            f"border-radius:2px; }}"
            f"QSlider#artistCoverZoom::sub-page:horizontal {{ background:{C['accent']}; border-radius:2px; }}"
            f"QSlider#artistCoverZoom::add-page:horizontal {{ background:{C['surface2']}; border-radius:2px; }}"
            f"QSlider#artistCoverZoom::handle:horizontal {{ width:14px; height:14px; margin:-5px 0; "
            f"border-radius:7px; background:{C['accent_hover']}; border:2px solid {C['bg']}; }}"
            f"QSlider#artistCoverZoom::handle:horizontal:hover {{ background:#cfe2ff; }}"
        )
        self._zoom_slider.setValue(int(self._card_zoom))
        self._zoom_slider.valueChanged.connect(self._on_zoom_changed)
        self._zoom_slider.sliderReleased.connect(self._persist_card_zoom)
        zoom_row.addWidget(self._zoom_slider)
        self._zoom_value_label = QLabel(f"{self._card_zoom}%", self._zoom_bar)
        self._zoom_value_label.setObjectName("artistCoverZoomValue")
        self._zoom_value_label.setAlignment(Qt.AlignCenter)
        self._zoom_value_label.setFixedSize(46, 24)
        self._zoom_value_label.setStyleSheet(
            f"background:{C['accent_soft']}; color:#cfe2ff; border-radius:6px; font-size:11.5px; "
            f"font-weight:600;"
        )
        zoom_row.addWidget(self._zoom_value_label)
        self._zoom_reset_btn = make_button("重置", "ghost", "artistCoverZoomReset", "恢复封面大小到 100%")
        self._zoom_reset_btn.setFixedHeight(26)
        self._zoom_reset_btn.setFixedWidth(46)
        self._zoom_reset_btn.setStyleSheet(
            f"QPushButton#artistCoverZoomReset {{ background:transparent; border:1px solid transparent; "
            f"color:{C['text2']}; padding:2px 6px; font-size:11px; border-radius:6px; }}"
            f"QPushButton#artistCoverZoomReset:hover {{ background:{C['surface2']}; color:{C['text']}; }}"
        )
        self._zoom_reset_btn.clicked.connect(self._reset_card_zoom)
        zoom_row.addWidget(self._zoom_reset_btn)
        zoom_row.addStretch(1)
        self._zoom_hint = QLabel("拖动即时缩放封面与卡片 · 保留滚动位置", self._zoom_bar)
        self._zoom_hint.setObjectName("artistCoverZoomHint")
        # 辅助提示不参与右侧最小宽：窄窗时它本来就会隐藏（<1140），若仍按完整
        # 文本宽计入最小宽，收藏夹拖到 420 后单次跨阈值缩窗会被布局最小宽卡住。
        self._zoom_hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self._zoom_hint.setStyleSheet(
            f"color:{C['dim']}; font-size:10.5px; background:transparent;"
        )
        zoom_row.addWidget(self._zoom_hint)
        right.addWidget(self._zoom_bar)

        # ---- 收藏夹范围选项：是否把子文件夹里的画师一并显示 -----------------
        # 只作用于“收藏夹”筛选；搜索、主/二级分类、已爬取、收藏/置顶、未分类等组合
        # 全部保留。默认 ON = 保持旧行为（父文件夹包含所有后代的画师）。
        scope_row = QHBoxLayout()
        scope_row.setContentsMargins(4, 0, 4, 0)
        scope_row.setSpacing(8)
        self._include_sub_cb = _TickCheckBox("包含子文件夹收藏", self)
        self._include_sub_cb.setObjectName("artistIncludeSubfolders")
        self._include_sub_cb.setAccessibleName("包含子文件夹收藏")
        self._include_sub_cb.setToolTip(
            "开启（默认）：选中父文件夹时，同时显示其所有子文件夹里的画师；\n"
            "关闭：只显示直接属于当前文件夹的画师。仅影响收藏夹筛选，其他筛选/搜索照常生效。"
        )
        self._include_sub_cb.setChecked(True)
        self._include_sub_cb.setCursor(Qt.PointingHandCursor)
        self._include_sub_cb.setStyleSheet(
            f"QCheckBox#artistIncludeSubfolders {{ color:{C['text2']}; font-size:11.5px; spacing:7px; background:transparent; }}"
        )
        self._include_sub_cb.toggled.connect(self._on_include_subfolders_changed)
        self._include_sub_cb.blockSignals(True)
        self._include_sub_cb.setChecked(bool(self._include_subfolders))
        self._include_sub_cb.blockSignals(False)
        scope_row.addWidget(self._include_sub_cb)
        self._scope_hint = QLabel("选中父文件夹时一并显示子菜单收藏中的画师", self)
        self._scope_hint.setObjectName("artistScopeHint")
        self._scope_hint.setStyleSheet(f"color:{C['dim']}; font-size:10.5px; background:transparent;")
        scope_row.addWidget(self._scope_hint)
        scope_row.addStretch(1)
        right.addLayout(scope_row)

        # ---- 主分类 / 二级分类筛选（不替代左侧 FolderRail） -------------------
        self.category_filter = CategoryFilter(self)
        self.category_filter.categoryChanged.connect(self._on_category_changed)
        right.addWidget(self.category_filter)

        # ---- stack: state / grid ------------------------------------------
        self._stack = QStackedWidget()
        self._stack.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._state_widget = self._build_state_widget()
        self._stack.addWidget(self._state_widget)

        self.grid = ArtistGrid(self.shell.images, self)
        self.grid.artistActivated.connect(self._open_artist)
        self.grid.favoriteToggled.connect(self._toggle_favorite)
        self.grid.pinToggled.connect(self._toggle_pin)
        self.grid.moveRequested.connect(self._move_artist)
        self.grid.deleteRequested.connect(self._delete_artist)
        self.grid.profileRequested.connect(self._open_profile)
        self.grid.recrawlRequested.connect(self._recrawl_artist)
        self._stack.addWidget(self.grid)
        right.addWidget(self._stack, 1)
        body.addLayout(right, 1)
        root.addLayout(body, 1)
        # 显式最小宽度覆盖布局自动推导的最小宽：窗口/页面缩窄时先由
        # _rail_max_width() 把收藏夹夹到可用宽度，而不是让页面被 420px+内容撑大。
        self.setMinimumWidth(0)
        self._apply_rail_width()

        # Ctrl+F 聚焦搜索框
        try:
            sc = QShortcut(QKeySequence("Ctrl+F"), self)
            sc.activated.connect(self._focus_search)
            self._search_shortcut = sc
        except Exception:
            pass

    # ======================================================================
    # 收藏夹宽度：可拖动分隔条（220–420px，默认 252px，QSettings 持久化）
    # ======================================================================
    RAIL_WIDTH_DEFAULT = 252
    RAIL_WIDTH_MIN = 220
    RAIL_WIDTH_MAX = 420
    RAIL_HANDLE_WIDTH = 14

    def _load_rail_width(self) -> int:
        try:
            val = self._rail_settings.value("artists/railWidth", self.RAIL_WIDTH_DEFAULT)
            width = int(val)
        except Exception:
            width = self.RAIL_WIDTH_DEFAULT
        return max(self.RAIL_WIDTH_MIN, min(self.RAIL_WIDTH_MAX, width))

    def _right_min_width(self) -> int:
        """右侧内容区保持完整、不横向挤压所需的最小宽度。

        以工具条里最宽的控件（封面缩放条，含滑块/重置/提示）为基线，同时参考
        分类筛选与网格的 minimumSizeHint；这样窄窗口下拖动收藏夹不会把右侧
        控件挤出页面或互相覆盖。
        """
        need = 0
        for name in ("_zoom_bar", "_stack", "category_filter", "_include_sub_cb"):
            widget = getattr(self, name, None)
            if widget is None:
                continue
            try:
                need = max(need, int(widget.minimumSizeHint().width()))
            except Exception:
                pass
        # 顶栏（搜索/排序/视图/刷新）的最小宽度之和；防未来控件变宽时被遗漏。
        try:
            toolbar = 0
            for name in ("_search", "_sort_combo", "_view_combo", "_refresh_btn"):
                widget = getattr(self, name, None)
                if widget is not None:
                    toolbar += int(max(widget.minimumWidth(), widget.minimumSizeHint().width()))
            need = max(need, toolbar + 8 * 3)
        except Exception:
            pass
        return need

    def _rail_max_width(self) -> int:
        """不挤占内容区：≤420px、≤页面宽 35%，并保证右侧最小宽度不被压缩。"""
        try:
            page_w = int(self.width())
        except Exception:
            page_w = 0
        if page_w <= 0:
            return self.RAIL_WIDTH_MAX
        by_ratio = int(page_w * 0.35)
        right_min = self._right_min_width()
        available = page_w - self.RAIL_HANDLE_WIDTH - right_min
        limit = min(self.RAIL_WIDTH_MAX, by_ratio, available)
        # 产品最小窗口 1020 时 available≈275；再窄也保留 220 下限，避免拖到不可用。
        return max(self.RAIL_WIDTH_MIN, limit)

    def _apply_rail_width(self) -> None:
        """把期望宽度夹取到当前窗口允许范围并应用（拖动中不写盘）。"""
        if not hasattr(self, "rail"):
            return
        try:
            width = int(getattr(self, "_rail_width", self.RAIL_WIDTH_DEFAULT))
        except Exception:
            width = self.RAIL_WIDTH_DEFAULT
        effective = max(self.RAIL_WIDTH_MIN, min(self._rail_max_width(), width))
        self._effective_rail_width = effective
        try:
            self.rail.setFixedWidth(effective)
            self.rail.updateGeometry()
            if hasattr(self, "_rail_handle"):
                self._rail_handle.setFixedWidth(14)
            # 布局会在子控件宽度变化时把顶层最小宽重算回 420+右侧宽（1165）。
            # 显式解除最小宽后，窗口可先缩到 1020；resizeEvent 再把 rail 夹到
            # 右侧最小宽允许值（275），随后布局最小宽正好回到 1020。
            self.setMinimumWidth(0)
            # 布局请求是 posted event，会在本轮事件之后再次写回 minimumWidth；
            # 下一轮事件循环再解除一次，保证拖动结束后窗口能真正缩窄。
            QTimer.singleShot(0, self._release_page_min_width)
        except Exception:
            pass

    def _release_page_min_width(self) -> None:
        """布局激活完成后解除其写入的最小宽，让窄窗缩放不被固定 420 的 rail 阻塞。"""
        try:
            if int(self.minimumWidth()) != 0:
                self.setMinimumWidth(0)
        except Exception:
            pass

    def _persist_rail_width(self) -> None:
        try:
            self._rail_settings.setValue("artists/railWidth", int(self._rail_width))
            self._rail_settings.sync()
        except Exception:
            pass

    def _on_rail_drag_started(self) -> None:
        self._rail_drag_active = True
        try:
            self._rail_drag_start_width = max(self.RAIL_WIDTH_MIN, int(self.rail.width()))
        except Exception:
            self._rail_drag_start_width = self._rail_width

    def _on_rail_drag_moved(self, dx: int) -> None:
        start = int(getattr(self, "_rail_drag_start_width", self._rail_width))
        target = max(self.RAIL_WIDTH_MIN, min(self._rail_max_width(), start + int(dx)))
        if target == getattr(self, "_rail_width", None):
            return
        self._rail_width = target
        self._apply_rail_width()

    def _on_rail_drag_finished(self) -> None:
        self._rail_drag_active = False
        self._persist_rail_width()

    def _reset_rail_width(self) -> None:
        self._rail_width = self.RAIL_WIDTH_DEFAULT
        self._apply_rail_width()
        self._persist_rail_width()

    def _build_state_widget(self) -> QWidget:
        w = QWidget()
        w.setObjectName("artistState")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(24, 24, 24, 24)
        lay.setSpacing(4)
        lay.addStretch(2)
        self._state_title = QLabel("")
        self._state_title.setAlignment(Qt.AlignCenter)
        self._state_title.setStyleSheet(f"font-size:17px; font-weight:600; color:{C['text']}; background:transparent;")
        lay.addWidget(self._state_title)
        self._state_detail = QLabel("")
        self._state_detail.setAlignment(Qt.AlignCenter)
        self._state_detail.setWordWrap(True)
        self._state_detail.setStyleSheet(f"font-size:12px; color:{C['muted']}; background:transparent; padding-top:5px;")
        self._state_detail.setMaximumWidth(560)
        lay.addSpacing(2)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self._state_detail)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addSpacing(10)
        self._state_btn = make_button("重新读取", "primary")
        self._state_btn.setCursor(Qt.PointingHandCursor)
        self._state_btn.clicked.connect(self._on_state_button)
        brow = QHBoxLayout()
        brow.addStretch(1)
        brow.addWidget(self._state_btn)
        brow.addStretch(1)
        lay.addLayout(brow)
        lay.addStretch(3)
        return w

    def _show_state(self, title: str, detail: str = "", btn_text: str = "", loading: bool = False,
                    mode: str = "") -> None:
        self._state_title.setText(str(title or ""))
        self._state_detail.setText(str(detail or ""))
        self._state_mode = mode
        self._state_btn_text = btn_text
        self._state_btn.setText(btn_text or "重新读取")
        self._state_btn.setVisible(bool(btn_text) and not loading)
        self._stack.setCurrentWidget(self._state_widget)

    # ======================================================================
    # BasePage lifecycle
    # ======================================================================
    def is_busy(self) -> bool:
        return self._loading

    def on_show(self) -> None:
        if not self._loaded and not self._loading:
            self._load_data(show_state=True)
        elif self._loaded and not self._loading and (time.monotonic() - self._last_loaded > 45):
            self._load_data(silent=True)

    def refresh(self, force: bool = False) -> None:
        if self._loading:
            return
        if force or not self._loaded:
            self._load_data(silent=self._loaded, notify=force and self._loaded)
        else:
            # 详情关闭 / 切回页面：静默同步后端的最新收藏、置顶、文件夹与档案
            self._load_data(silent=True)

    # ======================================================================
    # Data loading
    # ======================================================================
    def _load_data(self, show_state: bool = False, silent: bool = False, notify: bool = False) -> None:
        if self._loading:
            return
        self._loading = True
        self._load_seq += 1
        seq = self._load_seq
        self._error = ""
        if show_state or not self._loaded:
            self._show_state("正在读取画师档案…", "正在连接本机服务，加载画师与收藏夹…", loading=True)
            self._count_label.setText("读取中…")
        else:
            self._count_label.setText("正在刷新…")
        self._set_refresh_busy(True)

        api = self.shell.api

        def work():
            artists: list[dict] = []
            offset = 0
            total = None
            for _page in range(60):
                res = api.artists(limit=500, offset=offset)
                if not isinstance(res, dict):
                    raise ApiError("画师列表返回了无法识别的内容。", 200, "bad_payload")
                batch = res.get("artists") or []
                artists.extend([a for a in batch if isinstance(a, dict)])
                total = res.get("total")
                try:
                    total = int(total) if total is not None else None
                except Exception:
                    total = None
                if not batch:
                    break
                offset += len(batch)
                if total is not None and len(artists) >= total:
                    break
                # 后端分页大小可小于请求的 limit（或按筛选/上限截断）；只要 total
                # 表明还有数据就继续翻页。只有 total 未知时才用短页判断结束。
                if total is None and len(batch) < 500:
                    break
            folders = None
            favail = True
            fwarn = ""
            try:
                fpayload = api.folders()
                if isinstance(fpayload, dict) and isinstance(fpayload.get("folders"), list):
                    folders = fpayload
                else:
                    favail = False
                    fwarn = "文件夹接口返回了无法识别的内容。"
            except ApiError as exc:
                favail = False
                msg = str(getattr(exc, "message", "") or "")
                if int(getattr(exc, "status", 0) or 0) in (404, 405, 501) or getattr(exc, "code", "") == "not_found":
                    fwarn = "当前运行的服务尚未包含收藏夹接口，重启软件后可用。"
                else:
                    fwarn = msg or "收藏夹读取失败。"
            except Exception as exc:  # noqa: BLE001
                favail = False
                fwarn = str(exc) or "收藏夹读取失败。"
            categories = None
            try:
                cpayload = api.categories()
                if isinstance(cpayload, dict):
                    categories = cpayload
            except Exception:  # noqa: BLE001
                # 分类接口不可用时控件仍可用内置默认标签；不阻塞画师列表加载。
                categories = None
            return {"artists": artists, "total": total, "folders": folders,
                    "folders_available": favail, "folders_warning": fwarn,
                    "categories": categories}

        def ok(data):
            if seq != self._load_seq:
                return
            self._loading = False
            self._loaded = True
            self._last_loaded = time.monotonic()
            self._set_refresh_busy(False)
            self._artists = list(data.get("artists") or [])
            self._folders_payload = data.get("folders")
            self._folders_available = bool(data.get("folders_available"))
            self._folders_warning = str(data.get("folders_warning") or "")
            self._folders_flat = self._flatten_folders()
            self.grid.set_folders(self._folders_flat)
            try:
                if data.get("categories") is not None:
                    self.category_filter.update_categories(data.get("categories"), emit=False)
            except Exception:  # noqa: BLE001
                traceback.print_exc()
            self._sync_rail()
            self._apply_view()
            try:
                self.shell.refresh_meta()
            except Exception:
                pass
            if notify:
                self.shell.toast(f"已刷新画师档案（{len(self._artists)} 位）。", "success")

        def err(exc):
            if seq != self._load_seq:
                return
            self._loading = False
            self._set_refresh_busy(False)
            msg = str(getattr(exc, "message", "") or str(exc) or "未知错误")
            traceback.print_exc()
            if self._loaded and silent:
                self._apply_view()
                self.shell.toast("刷新失败：" + msg, "error")
                return
            self._error = msg
            self._count_label.setText("读取失败")
            self._show_state("无法读取画师档案", f"{msg}\n请确认画师收集器本机服务已启动，然后重试。", "重新读取", mode="retry")
            self.shell.toast("读取失败：" + msg, "error")

        self.shell.run_async(work, on_ok=ok, on_err=err, owner=self)

    def _set_refresh_busy(self, busy: bool) -> None:
        try:
            self._refresh_btn.setEnabled(not busy)
            self._refresh_btn.setText("刷新中…" if busy else "刷新")
        except Exception:
            pass

    # ======================================================================
    # Folder helpers
    # ======================================================================
    def _flatten_folders(self) -> list[dict]:
        out: list[dict] = []

        def walk(nodes, depth):
            for node in nodes or []:
                if not isinstance(node, dict):
                    continue
                item = dict(node)
                item["_depth"] = depth
                out.append(item)
                children = node.get("children") or []
                if children:
                    walk(children, depth + 1)

        payload = self._folders_payload or {}
        walk(payload.get("tree") or [], 1)
        if not out:
            for f in payload.get("folders") or []:
                if isinstance(f, dict):
                    item = dict(f)
                    item["_depth"] = int(f.get("depth") or 1)
                    out.append(item)
        return out

    def _folder_scope_ids(self, fid: str) -> set[str]:
        if not fid:
            return set()
        # 关闭「包含子文件夹收藏」：只选直接属于该收藏夹的画师（folder_id == fid），
        # 不再递归收集后代收藏夹。默认 True 保持旧行为。
        if not getattr(self, "_include_subfolders", True):
            return {str(fid)}
        tree = (self._folders_payload or {}).get("tree") or []

        def find(nodes):
            for n in nodes or []:
                if not isinstance(n, dict):
                    continue
                if str(n.get("id")) == str(fid):
                    return n
                got = find(n.get("children") or [])
                if got is not None:
                    return got
            return None

        node = find(tree)
        if node is None:
            return {str(fid)}
        ids: set[str] = set()
        stack = [node]
        while stack:
            cur = stack.pop()
            if isinstance(cur, dict):
                if cur.get("id"):
                    ids.add(str(cur.get("id")))
                stack.extend(cur.get("children") or [])
        return ids

    def _folder_label(self, fid: str) -> str:
        if not fid:
            return "未分类"
        for f in self._folders_flat:
            if str(f.get("id")) == str(fid):
                return str(f.get("name") or "收藏夹")
        return "收藏夹"

    def _folder_node(self, fid: str) -> dict | None:
        """在 payload.tree 中按 id 找回原始节点（含 children/parent_id/depth）。"""
        fid = str(fid or "")
        if not fid:
            return None
        tree = (self._folders_payload or {}).get("tree") or []

        def find(nodes):
            for n in nodes or []:
                if not isinstance(n, dict):
                    continue
                if str(n.get("id") or "") == fid:
                    return n
                got = find(n.get("children") or [])
                if got is not None:
                    return got
            return None

        return find(tree)

    def _folder_parent_id(self, fid: str) -> str:
        node = self._folder_node(fid)
        if node is not None:
            return str(node.get("parent_id") or "")
        for f in self._folders_flat:
            if str(f.get("id")) == str(fid):
                return str(f.get("parent_id") or "")
        return ""

    def _sibling_names(self, parent_id: str, exclude_id: str = "") -> list[str]:
        """同一父级下（不含 exclude_id）的兄弟收藏夹名称（strip + casefold），用于前端防同名。"""
        parent_id = str(parent_id or "")
        exclude_id = str(exclude_id or "")
        if parent_id:
            parent = self._folder_node(parent_id)
            siblings = (parent or {}).get("children") or []
        else:
            siblings = (self._folders_payload or {}).get("tree") or []
        if not siblings and self._folders_flat:
            siblings = [f for f in self._folders_flat if str(f.get("parent_id") or "") == parent_id]
        out: list[str] = []
        for s in siblings:
            if not isinstance(s, dict):
                continue
            if exclude_id and str(s.get("id") or "") == exclude_id:
                continue
            nm = str(s.get("name") or "").strip()
            if nm:
                out.append(nm.casefold())
        return out

    def _apply_folder_payload(self, res) -> None:
        """把 PATCH/POST /api/folders 的返回统一写回 payload/flat（失败/缺字段时保持原值）。"""
        if isinstance(res, dict):
            if isinstance(res.get("folders"), list):
                self._folders_payload = {"folders": res.get("folders") or [],
                                         "tree": res.get("tree") or [],
                                         "max_depth": res.get("max_depth")}
                self._folders_available = True
            elif isinstance(res.get("tree"), list):
                self._folders_payload = {"folders": [], "tree": res.get("tree") or [],
                                         "max_depth": res.get("max_depth")}
                self._folders_available = True
        self._folders_flat = self._flatten_folders()

    def _sync_rail(self) -> None:
        self.rail.set_data(self._artists, self._folders_payload,
                           folders_available=self._folders_available,
                           warning=self._folders_warning,
                           selected=(self._filter_kind, self._filter_folder),
                           include_subfolders=getattr(self, "_include_subfolders", True))
        kind, fid = self.rail.selected()
        if (kind, fid) != (self._filter_kind, self._filter_folder):
            self._filter_kind, self._filter_folder = kind, fid
            self._filter_label = self.rail.label_for(kind, fid)

    # ---- 「包含子文件夹收藏」按当前筛选（每个收藏夹独立）记忆 -----------------
    @staticmethod
    def _include_key_for(kind: str, folder_id: str) -> str:
        if kind == KIND_FOLDER:
            return "folder:" + str(folder_id or "")
        return "kind:" + str(kind or KIND_ALL)

    def _include_key(self) -> str:
        return self._include_key_for(self._filter_kind, self._filter_folder)

    def _load_include_memory(self) -> dict[str, bool]:
        try:
            raw = self._include_sub_settings.value("artists/includeSubfolders", "")
            data = json.loads(str(raw)) if raw else {}
            if isinstance(data, dict):
                return {str(k): bool(v) for k, v in data.items()}
        except Exception:
            pass
        return {}

    def _remembered_include(self, key: str) -> bool:
        return bool(self._include_memory.get(key, True))

    def _persist_include_memory(self) -> None:
        try:
            self._include_memory[self._include_key()] = bool(self._include_subfolders)
            self._include_sub_settings.setValue(
                "artists/includeSubfolders",
                json.dumps(self._include_memory, ensure_ascii=False, sort_keys=True),
            )
            self._include_sub_settings.sync()
        except Exception:
            pass

    def _on_filter_changed(self, kind: str, fid: str, label: str) -> None:
        # 先记住旧筛选（收藏夹/内置分类）的勾选状态，再切到新筛选自己的记忆值。
        self._persist_include_memory()
        self._filter_kind = kind
        self._filter_folder = fid if kind == KIND_FOLDER else ""
        self._filter_label = label or self.rail.label_for(kind, fid)
        remembered = self._remembered_include(self._include_key())
        self._include_subfolders = remembered
        try:
            self._include_sub_cb.blockSignals(True)
            self._include_sub_cb.setChecked(remembered)
            self._include_sub_cb.blockSignals(False)
        except Exception:
            pass
        self._sync_rail()
        self._apply_view(reset_scroll=True)

    def _on_include_subfolders_changed(self, checked: bool) -> None:
        """切换“包含子文件夹收藏”：立即刷新收藏夹筛选、侧栏计数、页头计数与空态。"""
        self._include_subfolders = bool(checked)
        self._persist_include_memory()
        self._sync_rail()
        self._apply_view(reset_scroll=True)

    def _on_category_changed(self, _main: str, _subs: list) -> None:
        """主/二级分类筛选变化（已由 CategoryFilter 内部刷新选中态）。"""
        self._apply_view(reset_scroll=True)

    # ======================================================================
    # View: filter / sort / apply
    # ======================================================================
    def _matches_query(self, artist: dict, terms: list[str]) -> bool:
        if not terms:
            return True
        parts = [artist.get("name"), artist.get("notes_note"), artist.get("bio"), artist.get("main_tag"),
                 artist.get("category"), artist.get("platform_label"), artist.get("platform"),
                 artist.get("pixiv_id"), artist.get("twitter_id"), artist.get("handle"), artist.get("location")]
        for key in ("aliases", "tags", "style_tags", "sub_tags", "categories", "groups"):
            val = artist.get(key)
            if isinstance(val, (list, tuple)):
                parts.extend(val)
            elif val:
                parts.append(val)
        hay = " \n".join(str(x) for x in parts if x is not None).lower()
        return all(t in hay for t in terms)

    def _filtered_sorted(self) -> list[dict]:
        arts = list(self._artists)
        kind = self._filter_kind
        if kind == KIND_FAVORITE:
            arts = [a for a in arts if a.get("is_favorite")]
        elif kind == KIND_PINNED:
            arts = [a for a in arts if a.get("is_pinned")]
        elif kind == KIND_MASTER:
            arts = [a for a in arts if a.get("is_master")]
        elif kind == KIND_UNCLASSIFIED:
            arts = [a for a in arts if not str(a.get("folder_id") or "").strip()]
        elif kind == KIND_FOLDER:
            scope = self._folder_scope_ids(self._filter_folder)
            arts = [a for a in arts if str(a.get("folder_id") or "").strip() in scope]
        terms = [t for t in str(self._query or "").lower().split() if t]
        if terms:
            arts = [a for a in arts if self._matches_query(a, terms)]
        idxed = list(enumerate(arts))
        sort_key = self._sort or "smart"
        if sort_key == "smart":
            idxed.sort(key=lambda it: (0 if it[1].get("is_pinned") else 1,
                                       0 if it[1].get("is_favorite") else 1, it[0]))
        elif sort_key == "followers":
            def f_count(it):
                st = it[1].get("stats") if isinstance(it[1].get("stats"), dict) else {}
                try:
                    return int(st.get("followers") or 0)
                except Exception:
                    return 0
            idxed.sort(key=lambda it: (-f_count(it), it[0]))
        elif sort_key == "work_likes":
            def f_likes(it):
                try:
                    return int(it[1].get("work_likes") or 0)
                except Exception:
                    return 0
            idxed.sort(key=lambda it: (-f_likes(it), it[0]))
        elif sort_key == "works":
            def f_works(it):
                try:
                    return int(it[1].get("work_count") or 0)
                except Exception:
                    return 0
            idxed.sort(key=lambda it: (-f_works(it), it[0]))
        elif sort_key == "name":
            idxed.sort(key=lambda it: (str(it[1].get("name") or "").lower(), it[0]))
        elif sort_key == "recent":
            idxed.sort(key=lambda it: (str(it[1].get("last_updated") or it[1].get("preview_updated_at") or
                                          it[1].get("imported_at") or ""), it[0]), reverse=True)
        return [a for _i, a in idxed]

    def _apply_view(self, reset_scroll: bool = False) -> None:
        if not self._loaded:
            return
        base = self._filtered_sorted()
        self.category_filter.set_artists(base)
        arts = self.category_filter.filter_artists(base)
        self.grid.set_folders(self._folders_flat)
        self.grid.set_artists(arts)
        total = len(self._artists)
        shown = len(arts)
        cat_active = self.category_filter.has_active_filters()
        include_sub = bool(getattr(self, "_include_subfolders", True))
        # 范围提示跟随 toggle 与当前筛选更新：收藏夹筛选时明确写出含/不含子文件夹；
        # 其他筛选下说明该选项只影响收藏夹。
        if hasattr(self, "_scope_hint") and self._scope_hint is not None:
            if self._filter_kind == KIND_FOLDER:
                self._scope_hint.setText(
                    "当前：包含子文件夹收藏（父文件夹 + 所有后代）" if include_sub
                    else "当前：仅当前文件夹（不含子文件夹收藏）"
                )
                self._scope_hint.setStyleSheet(
                    f"color:{C['text2'] if include_sub else C['gold']}; font-size:10.5px; background:transparent;"
                )
            else:
                self._scope_hint.setText("选中父文件夹时一并显示子菜单收藏中的画师")
                self._scope_hint.setStyleSheet(f"color:{C['dim']}; font-size:10.5px; background:transparent;")
        scope_suffix = ""
        if self._filter_kind == KIND_FOLDER:
            scope_suffix = " · 含子文件夹" if include_sub else " · 不含子文件夹"
        if total == shown and self._filter_kind == KIND_ALL and not self._query and not cat_active:
            self._count_label.setText(f"共 {total} 位画师")
        else:
            self._count_label.setText(f"共 {total} 位 · 当前显示 {shown} 位{scope_suffix}")
        if reset_scroll:
            try:
                self.grid.scrollToTop()
            except Exception:
                pass
        if not arts:
            if self._query or self._filter_kind != KIND_ALL or cat_active:
                detail = "没有符合条件的画师。试试调整搜索关键词或切换筛选。"
                if self._query:
                    detail += f"\n当前搜索：“{self._query}”"
                if self._filter_kind != KIND_ALL:
                    detail += f"\n当前筛选：{self._filter_label}"
                    if self._filter_kind == KIND_FOLDER:
                        detail += ("（包含子文件夹收藏）" if include_sub else "（仅当前文件夹，不含子文件夹收藏）")
                if cat_active:
                    detail += f"\n分类筛选：{self.category_filter.summary_text()}"
                self._show_state("没有找到画师", detail, "清除筛选", mode="clear")
            else:
                self._show_state("还没有画师档案", "导入或抓取画师后，这里会自动显示 6 图封面卡片。", "重新读取", mode="retry")
        else:
            self._stack.setCurrentWidget(self.grid)
            self.grid.viewport().update()

    def _on_search_changed(self, text: str) -> None:
        self._query = str(text or "").strip()
        if self._search_timer.isActive():
            self._search_timer.stop()
        self._search_timer.start()

    def _apply_view_now(self) -> None:
        if self._search_timer.isActive():
            self._search_timer.stop()
        self._query = str(self._search.text() or "").strip()
        self._apply_view(reset_scroll=True)

    def _on_sort_changed(self, index: int) -> None:
        key = self._sort_combo.itemData(index) or "smart"
        self._sort = str(key)
        self._apply_view(reset_scroll=True)

    # ---- 「封面大小」缩放：滑条百分比 × 当前视图基准（compact/standard/large） ------
    def _load_card_zoom(self) -> int:
        try:
            raw = self._view_settings.value("artists/coverZoom", ZOOM_DEFAULT)
            val = int(float(raw))
        except Exception:
            val = ZOOM_DEFAULT
        return max(ZOOM_MIN, min(ZOOM_MAX, val))

    def _persist_card_zoom(self) -> None:
        try:
            self._view_settings.setValue("artists/coverZoom", int(self._card_zoom))
            self._view_settings.sync()
        except Exception:
            pass

    def _base_card_scale(self) -> tuple[int, int]:
        """当前视图（compact/standard/large）在 100% 时的基准尺寸。"""
        base_mn, base_mx = 228, 340
        for key, _label, mn, mx in VIEW_OPTIONS:
            if key == self._view_mode:
                base_mn, base_mx = mn, mx
                break
        return base_mn, base_mx

    def _scaled_card_scale(self) -> tuple[int, int]:
        """滑条按百分比缩放当前视图基准；视图下拉切换不重置百分比。"""
        base_mn, base_mx = self._base_card_scale()
        factor = float(self._card_zoom) / 100.0
        return (max(150, int(round(base_mn * factor))),
                max(150, int(round(base_mx * factor))))

    def _apply_card_scale(self) -> None:
        """只重排网格几何（保留筛选/选中/滚动锚点），不重新拉取或替换数据。"""
        base_mn, base_mx = self._base_card_scale()
        try:
            zoom_setter = getattr(self.grid, "set_zoom_scale", None)
            if callable(zoom_setter):
                # 把「视图基准 + 滑条百分比」一起交给网格：100% 与旧布局一致；
                # 非 100% 时按基准实际宽度 × 百分比选列并缩放，120%/80% 也生效。
                zoom_setter(base_mn, base_mx, self._card_zoom)
            else:
                self.grid.set_card_scale(*self._scaled_card_scale())
        except Exception:
            pass
        label = getattr(self, "_zoom_value_label", None)
        if label is not None:
            label.setText(f"{int(self._card_zoom)}%")
        try:
            self._view_combo.setToolTip(
                "卡片网格基准尺寸（紧凑/标准/大图）；「封面大小」滑条会在此基础上等比缩放"
            )
            self._zoom_slider.setToolTip(
                "左右拖动即时缩放封面与卡片（70%–150%）；在当前网格视图（紧凑/标准/大图）基础上等比缩放，\n"
                "保留当前筛选与滚动位置。双击滑块或点「重置」回到 100%。"
            )
        except Exception:
            pass

    def _on_zoom_changed(self, value: int) -> None:
        try:
            val = int(value)
        except Exception:
            val = ZOOM_DEFAULT
        val = max(ZOOM_MIN, min(ZOOM_MAX, val))
        self._card_zoom = val
        self._apply_card_scale()
        # 拖动过程中就地保存，重启后仍保持上次的封面大小。
        self._persist_card_zoom()

    def _reset_card_zoom(self) -> None:
        if self._zoom_slider.value() == ZOOM_DEFAULT:
            self._card_zoom = ZOOM_DEFAULT
            self._apply_card_scale()
            self._persist_card_zoom()
        else:
            self._zoom_slider.setValue(ZOOM_DEFAULT)

    def _on_view_changed(self, index: int) -> None:
        key = self._view_combo.itemData(index) or "standard"
        self._view_mode = str(key)
        # 视图下拉只改变基准尺寸；滑条百分比保持不变（互不覆盖），再刷新视图。
        self._apply_card_scale()
        self._apply_view()

    def _focus_search(self) -> None:
        self._search.setFocus()
        self._search.selectAll()

    def _on_state_button(self) -> None:
        if self._state_mode == "clear":
            try:
                self._search.blockSignals(True)
                self._search.setText("")
                self._search.blockSignals(False)
            except Exception:
                pass
            self._query = ""
            self._filter_kind, self._filter_folder = KIND_ALL, ""
            self._filter_label = "全部画师"
            try:
                self.category_filter.clear_filters(emit=False)
            except Exception:  # noqa: BLE001
                pass
            self.rail.select(KIND_ALL, "", emit=False)
            self._apply_view(reset_scroll=True)
        elif self._state_mode == "retry":
            self._load_data(show_state=True)

    # ======================================================================
    # Artist lookup / local updates
    # ======================================================================
    def _find_artist(self, aid: str) -> dict | None:
        aid = str(aid)
        for a in self._artists:
            if str(a.get("id")) == aid:
                return a
        return None

    def _update_local_artist(self, aid: str, fields: dict) -> dict | None:
        aid = str(aid)
        for i, a in enumerate(self._artists):
            if str(a.get("id")) == aid:
                merged = dict(a)
                merged.update(fields or {})
                self._artists[i] = merged
                return merged
        return None

    def _upsert_artist(self, artist: dict) -> None:
        if not isinstance(artist, dict):
            return
        aid = str(artist.get("id") or "")
        if not aid:
            return
        for i, a in enumerate(self._artists):
            if str(a.get("id")) == aid:
                merged = dict(a)
                merged.update(artist)
                self._artists[i] = merged
                return
        self._artists.append(dict(artist))

    # ======================================================================
    # Actions: favorite / pin / move
    # ======================================================================
    def _patch_artist(self, aid: str, fields: dict, success_msg: str = "") -> None:
        aid = str(aid or "")
        if not aid:
            return
        old = self._find_artist(aid)
        if old is None:
            self.shell.toast("画师档案不存在，可能已被删除；正在刷新列表。", "error")
            self._load_data(silent=True)
            return
        if aid in self._busy_actions:
            return
        originals = {k: old.get(k) for k in fields}
        self._busy_actions.add(aid)
        # 乐观更新：立即反映在卡片、筛选项与集合计数中
        self._update_local_artist(aid, fields)
        self._sync_rail()
        self._apply_view()

        def work():
            return self.shell.api.patch(self.shell.api.artist_url(aid), fields)

        def ok(res):
            self._busy_actions.discard(aid)
            if isinstance(res, dict) and isinstance(res.get("artist"), dict):
                self._upsert_artist(res["artist"])
            self._sync_rail()
            self._apply_view()
            if success_msg:
                self.shell.toast(success_msg, "success")
            try:
                self.shell.refresh_meta()
            except Exception:
                pass

        def err(exc):
            self._busy_actions.discard(aid)
            self._update_local_artist(aid, originals)
            self._sync_rail()
            self._apply_view()
            msg = str(getattr(exc, "message", "") or str(exc) or "未知错误")
            traceback.print_exc()
            self.shell.toast("操作失败：" + msg, "error")

        self.shell.run_async(work, on_ok=ok, on_err=err, owner=self)

    def _toggle_favorite(self, aid: str) -> None:
        artist = self._find_artist(aid)
        if not artist:
            return
        target = not bool(artist.get("is_favorite"))
        self._patch_artist(aid, {"is_favorite": target},
                           "已收藏该画师。" if target else "已取消收藏。")

    def _toggle_pin(self, aid: str) -> None:
        artist = self._find_artist(aid)
        if not artist:
            return
        target = not bool(artist.get("is_pinned"))
        self._patch_artist(aid, {"is_pinned": target},
                           "已置顶该画师。" if target else "已取消置顶。")

    def _move_artist(self, aid: str, target_fid: str) -> None:
        artist = self._find_artist(aid)
        if not artist:
            return
        target_fid = str(target_fid or "")
        current = str(artist.get("folder_id") or "")
        if current == target_fid:
            self.shell.toast("画师已经在这个收藏夹里了。", "info")
            return
        label = self._folder_label(target_fid)
        self._patch_artist(aid, {"folder_id": target_fid}, f"已移动到「{label}」。")

    def _on_artist_dropped(self, artist_id: str, folder_id: str) -> None:
        if not self._folders_available and str(folder_id or ""):
            self.shell.toast("收藏夹树暂不可用，无法移动；重启软件后再试。", "warn")
            return
        self._move_artist(artist_id, folder_id)

    def _on_artists_dropped(self, artist_ids, folder_id: str) -> None:
        ids = [str(a) for a in (artist_ids or []) if str(a)]
        if not ids:
            return
        if not self._folders_available and str(folder_id or ""):
            self.shell.toast("收藏夹树暂不可用，无法移动；重启软件后再试。", "warn")
            return
        if len(ids) == 1:
            self._move_artist(ids[0], folder_id)
            return
        self._move_artists(ids, folder_id)

    def _move_artists(self, artist_ids, target_fid: str) -> None:
        """多选画师一起拖入收藏夹：顺序 PATCH，每个画师仍走同一后端白名单接口。"""
        target_fid = str(target_fid or "")
        ids = [str(a) for a in (artist_ids or []) if str(a)]
        if not ids:
            return
        to_move = []
        for aid in ids:
            artist = self._find_artist(aid)
            if artist is None:
                continue
            if str(artist.get("folder_id") or "") != target_fid:
                to_move.append((aid, artist))
        if not to_move:
            self.shell.toast("所选画师已经在这个收藏夹里了。", "info")
            return
        if len(to_move) == 1:
            self._move_artist(to_move[0][0], target_fid)
            return
        if any(aid in self._busy_actions for aid, _a in to_move):
            self.shell.toast("部分画师正在处理中，请稍后再试。", "warn")
            return
        label = self._folder_label(target_fid)
        originals = {aid: str(a.get("folder_id") or "") for aid, a in to_move}
        for aid, _a in to_move:
            self._busy_actions.add(aid)
        # 乐观更新：先让所有选中卡片移动到目标夹，失败项在回调里恢复。
        for aid, _a in to_move:
            self._update_local_artist(aid, {"folder_id": target_fid})
        self._sync_rail()
        self._apply_view()

        def work():
            succeeded: list[tuple[str, dict]] = []
            failed: list[tuple[str, str]] = []
            for aid, _artist in to_move:
                try:
                    res = self.shell.api.patch(self.shell.api.artist_url(aid), {"folder_id": target_fid})
                    succeeded.append((aid, res if isinstance(res, dict) else {}))
                except Exception as exc:  # noqa: BLE001
                    failed.append((aid, str(getattr(exc, "message", "") or str(exc) or "未知错误")))
            return succeeded, failed

        def ok(res):
            succeeded, failed = res
            for aid, _a in to_move:
                self._busy_actions.discard(aid)
            for aid, payload in succeeded:
                if isinstance(payload.get("artist"), dict):
                    self._upsert_artist(payload["artist"])
            for aid, _msg in failed:
                self._update_local_artist(aid, {"folder_id": originals.get(aid, "")})
            self._sync_rail()
            self._apply_view()
            try:
                self.shell.refresh_meta()
            except Exception:
                pass
            if failed:
                kind = "error" if not succeeded else "warn"
                self.shell.toast(
                    "已移动 %d 位画师到「%s」，%d 位失败：%s" % (len(succeeded), label, len(failed), failed[0][1]),
                    kind,
                )
            else:
                self.shell.toast("已移动 %d 位画师到「%s」。" % (len(succeeded), label), "success")

        def err(exc):
            for aid, _a in to_move:
                self._busy_actions.discard(aid)
                self._update_local_artist(aid, {"folder_id": originals.get(aid, "")})
            self._sync_rail()
            self._apply_view()
            msg = str(getattr(exc, "message", "") or str(exc) or "未知错误")
            traceback.print_exc()
            self.shell.toast("批量移动失败：" + msg, "error")

        self.shell.run_async(work, on_ok=ok, on_err=err, owner=self)

    def _set_folder_color(self, folder_id: str, color: str) -> None:
        """右键目录「指定颜色」：PATCH /api/folders/<id> 的 color，成功后就地刷新目录行。"""
        fid = str(folder_id or "")
        if not fid:
            return
        if not self._folders_available:
            self.shell.toast("收藏夹树暂不可用；重启软件后再试。", "warn")
            return
        token = str(color or "").strip().lower()
        if token and token not in FOLDER_COLOR_LABELS:
            self.shell.toast("不支持的颜色。", "warn")
            return
        node = self._folder_node(fid)
        current = str((node or {}).get("color") or "").strip().lower()
        if token == current:
            return
        inflight = getattr(self, "_folder_color_inflight", None)
        if inflight is None:
            inflight = set()
            self._folder_color_inflight = inflight
        if fid in inflight:
            return
        inflight.add(fid)
        name = self._folder_label(fid)
        api = self.shell.api

        def work():
            return api.patch("/api/folders/" + quote(fid, safe=""), {"color": token})

        def _update_local(target: str, color_key: str):
            """响应缺 folders/tree 时也能就地更新目录颜色（tree + flat 同步）。"""
            def walk(nodes):
                for n in nodes or []:
                    if not isinstance(n, dict):
                        continue
                    if str(n.get("id") or "") == target:
                        n["color"] = color_key
                    walk(n.get("children") or [])
            payload = self._folders_payload if isinstance(self._folders_payload, dict) else {}
            walk(payload.get("tree") or [])
            walk(payload.get("folders") or [])
            for f in self._folders_flat:
                if str(f.get("id") or "") == target:
                    f["color"] = color_key
            self._folders_flat = self._flatten_folders()

        def ok(res):
            inflight.discard(fid)
            applied = False
            if isinstance(res, dict):
                if isinstance(res.get("folders"), list) or isinstance(res.get("tree"), list):
                    self._apply_folder_payload(res)
                    applied = True
                if isinstance(res.get("folder"), dict) and str(res["folder"].get("id") or fid) == fid:
                    _update_local(fid, str(res["folder"].get("color") or "").strip().lower())
                    applied = True
            if not applied:
                _update_local(fid, token)
            self.grid.set_folders(self._folders_flat)
            # set_data 重建行时保留 rail 滚动位置；不调用 _apply_view，网格滚动与筛选保持不动。
            self._sync_rail()
            if token:
                msg = f"已设置文件夹「{name}」颜色：{FOLDER_COLOR_LABELS[token]}。"
            else:
                msg = f"已清除文件夹「{name}」的颜色。"
            self.shell.toast(msg, "success")

        def err(exc):
            inflight.discard(fid)
            msg = str(getattr(exc, "message", "") or str(exc) or "未知错误")
            traceback.print_exc()
            self.shell.toast("设置文件夹颜色失败：" + msg, "error")
            if int(getattr(exc, "status", 0) or 0) == 404:
                self._load_data(silent=True)

        self.shell.run_async(work, on_ok=ok, on_err=err, owner=self)

    @staticmethod
    def _crawl_targets_for(artist: dict) -> dict:
        """右键「重新抓取」的目标：优先已保存的爬虫目标；没有时从 Pixiv/X/B 站 id 自动推断。"""
        platforms = ("pixiv", "twitter", "gelbooru", "artstation", "bilibili", "mihuashi", "weibo", "xiaohongshu")
        raw = artist.get("crawler_targets") if isinstance(artist.get("crawler_targets"), dict) else {}
        targets = {}
        for p in platforms:
            vals = raw.get(p) if isinstance(raw.get(p), list) else []
            clean = [str(v).strip() for v in vals if str(v or "").strip()]
            targets[p] = clean
        if any(targets.values()):
            return targets
        aid = str(artist.get("id") or "")
        profile = str(artist.get("profile_url") or "")
        # Pixiv：pixiv_id / id 前缀 / 主页 URL 任一命中即可。
        pixiv_id = str(artist.get("pixiv_id") or "").strip()
        if not pixiv_id:
            m = re.match(r"^pixiv_(\d+)$", aid)
            if m:
                pixiv_id = m.group(1)
        if not pixiv_id:
            m = re.search(r"pixiv\.net/(?:[a-z]{2}/)?users/(\d+)", profile)
            if m:
                pixiv_id = m.group(1)
        if pixiv_id and pixiv_id.isdigit():
            targets["pixiv"] = [pixiv_id]
            return targets
        # X / Twitter：twitter_id、@handle 或主页 URL。
        tw = str(artist.get("twitter_id") or "").strip().lstrip("@")
        if not tw and str(artist.get("platform") or "").lower() == "twitter":
            tw = str(artist.get("handle") or "").strip().lstrip("@")
        if not tw:
            m = re.search(r"(?:twitter|x)\.com/@?([A-Za-z0-9_]{1,30})(?:/|$)", profile)
            if m:
                tw = m.group(1)
        if tw and re.match(r"^[A-Za-z0-9_]{1,30}$", tw):
            targets["twitter"] = [tw]
            return targets
        # B 站：uid 前缀 / 空间 URL。
        m = re.match(r"^bilibili_(\d+)$", aid) or re.search(r"space\.bilibili\.com/(\d+)", profile)
        if m:
            targets["bilibili"] = [m.group(1)]
        return targets

    def _recrawl_artist(self, aid: str, artist: dict | None = None) -> None:
        """画师卡片右键「重新抓取」：立即按已存目标（或自动推断目标）重新后台抓取。"""
        aid = str(aid or "")
        target = artist if isinstance(artist, dict) else self._find_artist(aid)
        if not aid or target is None:
            return
        targets = self._crawl_targets_for(target)
        if not any(targets.values()):
            self.shell.toast("该画师还没有可用的爬虫目标，请先双击打开详情填写目标。", "warn")
            return
        if aid in self._busy_actions:
            return
        self._busy_actions.add(aid)
        body = {"artist_id": aid, "targets": targets, "sync_eagle": True}

        def work():
            return self.shell.api.post("/api/crawler", body, timeout=30)

        def ok(res):
            self._busy_actions.discard(aid)
            if isinstance(res, dict) and isinstance(res.get("artist"), dict):
                self._upsert_artist(res["artist"])
                self._sync_rail()
                self._apply_view()
            msg = str(res.get("message") or "") if isinstance(res, dict) else ""
            self.shell.toast(msg or "已开始重新抓取，完成后会自动更新封面与 Eagle。", "success")
            try:
                self.shell.refresh_meta()
            except Exception:
                pass

        def err(exc):
            self._busy_actions.discard(aid)
            msg = str(getattr(exc, "message", "") or str(exc) or "未知错误")
            traceback.print_exc()
            self.shell.toast("重新抓取失败：" + msg, "error")

        self.shell.run_async(work, on_ok=ok, on_err=err, owner=self)

    def _open_artist(self, aid: str, artist: dict | None = None) -> None:
        if not aid:
            return
        target = artist if isinstance(artist, dict) else self._find_artist(aid)
        try:
            self.shell.show_artist(str(aid), artist=target)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self.shell.toast("打开画师详情失败：%s" % exc, "error")

    def _open_profile(self, url: str) -> None:
        try:
            self.shell.open_url(str(url or ""))
        except Exception as exc:  # noqa: BLE001
            self.shell.toast("打开链接失败：%s" % exc, "error")

    # ======================================================================
    # Actions: delete artist (confirm first)
    # ======================================================================
    def _delete_artist(self, aid: str, artist: dict | None = None) -> None:
        aid = str(aid or "")
        target = artist if isinstance(artist, dict) else self._find_artist(aid)
        if not aid or target is None:
            return
        if aid in self._busy_actions:
            return
        name = str(target.get("name") or aid)
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("删除画师档案")
        box.setText(f"确定要删除画师「{name}」的本地档案吗？")
        box.setInformativeText(
            "将从本软件的档案库中移除该画师及其作品预览记录（硬删除，不可恢复）。\n"
            "不会删除原平台账号，也不会删除 Eagle 中的文件夹或条目。"
        )
        yes_btn = box.addButton("删除档案", QMessageBox.DestructiveRole)
        cancel_btn = box.addButton("取消", QMessageBox.RejectRole)
        box.setDefaultButton(cancel_btn)
        box.exec_()
        if box.clickedButton() is not yes_btn:
            return
        self._busy_actions.add(aid)

        def work():
            return self.shell.api.delete(self.shell.api.artist_url(aid))

        def ok(res):
            self._busy_actions.discard(aid)
            self._artists = [a for a in self._artists if str(a.get("id")) != aid]
            self._sync_rail()
            self._apply_view()
            self.shell.toast("已删除画师档案。", "success")
            try:
                self.shell.refresh_meta()
            except Exception:
                pass

        def err(exc):
            self._busy_actions.discard(aid)
            msg = str(getattr(exc, "message", "") or str(exc) or "未知错误")
            traceback.print_exc()
            self.shell.toast("删除失败：" + msg, "error")

        self.shell.run_async(work, on_ok=ok, on_err=err, owner=self)

    # ======================================================================
    # Actions: folders create / rename
    # ======================================================================
    def _folders_adjacent(self, parent_id: str) -> list[dict]:
        """可选的父级收藏夹（新建子文件夹用；最多 3 级）。"""
        out = []
        for f in self._folders_flat:
            if len(str(f.get("path") or f.get("name") or "")) > 0:
                out.append(f)
        return out

    def _ask_folder_text(self, *, title: str, label: str, confirm_text: str,
                         on_submit, text: str = "") -> None:
        """向用户索取收藏夹名称：优先用主窗内嵌输入面板，绝不新开顶层窗。

        只有未提供 ``open_embedded`` 的旧 Fake/测试 shell 才回退到
        ``QInputDialog.getText``，以免破坏既有离屏测试。
        """
        opener = getattr(self.shell, "open_embedded", None)
        if callable(opener):
            dialog = None
            try:
                from ..widgets.text_prompt import TextPromptDialog
                dialog = TextPromptDialog(
                    title=title, label=label, text=text,
                    confirm_text=confirm_text, parent=self,
                )

                def _on_closed():
                    if dialog.confirmed():
                        on_submit(dialog.value())

                shown = opener(dialog, fill=False, on_closed=_on_closed)
                if shown is not dialog:
                    raise RuntimeError("覆盖层未接管输入面板")
                QTimer.singleShot(0, dialog.focus_input)
                return
            except Exception:
                traceback.print_exc()
                if dialog is not None:
                    try:
                        dialog.deleteLater()
                    except Exception:
                        pass
                self.shell.toast("无法打开输入面板，请重试。", "error")
                return
        name, ok = QInputDialog.getText(self, title, label, text=text)
        if ok:
            on_submit(name)

    def _create_folder(self, parent_id: str = "") -> None:
        """开始行内新建：在父文件夹行下方（根级在列表末尾）展开小输入行，不弹大窗。"""
        parent = str(parent_id or "")
        if not self._folders_available:
            self.shell.toast("收藏夹树暂不可用；重启软件后再试。", "warn")
            return
        if self.rail.begin_create(parent):
            return
        if parent:
            node = self.rail._find_node(parent)
            if node is not None and self.rail._node_depth(node) >= MAX_FOLDER_DEPTH:
                self.shell.toast(f"收藏夹最多 {MAX_FOLDER_DEPTH} 级；不能在第 {MAX_FOLDER_DEPTH} 级下继续新建子文件夹。", "warn")
                return
        self.shell.toast("未能开始新建收藏夹：所在文件夹可能已折叠或列表已刷新，请重试。", "warn")

    def _submit_create_folder(self, parent: str, raw_name) -> None:
        """输入面板确认后的校验与异步创建（仍走原 /api/folders 流程）。"""
        name = str(raw_name or "").strip()
        if not name:
            self.shell.toast("收藏夹名称不能为空。", "warn")
            QTimer.singleShot(0, self.rail.focus_draft)
            return
        if len(name) > 30:
            self.shell.toast("收藏夹名称最多 30 个字符。", "warn")
            QTimer.singleShot(0, self.rail.focus_draft)
            return
        # 同名兄弟前端预检：同一父级下已存在同名收藏夹时直接提示、不发 POST，
        # 避免误建重复文件夹（后端仍有 409 folder_exists 兜底；大小写/首尾空格不敏感）。
        if name.casefold() in self._sibling_names(parent):
            self.shell.toast(f"同级已存在同名收藏夹「{name}」，请换一个名称。", "warn")
            QTimer.singleShot(0, self.rail.focus_draft)
            return
        api = self.shell.api
        body = {"name": name}
        if parent:
            body["parent_id"] = parent

        def work():
            return api.post("/api/folders", body)

        def apply_payload(res):
            self._apply_folder_payload(res)
            self._folders_available = True
            self._folders_warning = ""
            if parent:
                try:
                    self.rail._collapsed.discard(parent)
                except Exception:
                    pass
            new_id = ""
            if isinstance(res, dict) and isinstance(res.get("folder"), dict):
                new_id = str(res["folder"].get("id") or "")
            if new_id:
                try:
                    self.rail._collapsed.discard(new_id)
                except Exception:
                    pass
            self.grid.set_folders(self._folders_flat)
            self._sync_rail()
            # 创建后自动展开父级（上方 discard）并滚动/聚焦到新行，避免新夹落在折叠区外看不见。
            if new_id:
                self.rail.scroll_to_folder(new_id)
            elif parent:
                self.rail.scroll_to_folder(parent)
            self._apply_view()

        def ok(res):
            # 先关闭对应草稿，再刷新 rail；仅当草稿仍是本次提交的那一条时才关闭。
            try:
                self.rail.close_create(parent, name)
            except Exception:
                pass
            apply_payload(res)
            msg = str(res.get("message") or "") if isinstance(res, dict) else ""
            self.shell.toast(msg or f"已创建收藏夹「{name}」。", "success")

        def err(exc):
            try:
                self.rail.close_create(parent, name)
            except Exception:
                pass
            msg = str(getattr(exc, "message", "") or str(exc) or "未知错误")
            traceback.print_exc()
            self.shell.toast("新建收藏夹失败：" + msg, "error")
            if int(getattr(exc, "status", 0) or 0) == 404:
                self._load_data(silent=True)

        self.shell.run_async(work, on_ok=ok, on_err=err, owner=self)

    def _rename_folder(self, folder_id: str) -> None:
        """开始重命名：不弹新窗口，让侧栏对应行切换为原地 QLineEdit 编辑态。"""
        fid = str(folder_id or "")
        if not fid:
            return
        if not self._folders_available:
            self.shell.toast("收藏夹树暂不可用；重启软件后再试。", "warn")
            return
        if not self.rail.begin_rename(fid):
            self.shell.toast("找不到要重命名的收藏夹（可能已折叠），请展开或刷新后重试。", "warn")

    def _submit_inline_rename(self, folder_id: str, raw_name) -> None:
        """侧栏行内编辑提交（Enter/失焦）：校验并 PATCH /api/folders/<id> 的 name。"""
        fid = str(folder_id or "")
        if not fid:
            return
        if not self._folders_available:
            self.shell.toast("收藏夹树暂不可用；重启软件后再试。", "warn")
            return
        current = self._folder_label(fid)
        name = str(raw_name or "").strip()
        if not name:
            self.shell.toast("收藏夹名称不能为空。", "warn")
            return
        if name == current:
            return
        if len(name) > 30:
            self.shell.toast("收藏夹名称最多 30 个字符。", "warn")
            return
        parent_id = self._folder_parent_id(fid)
        if name.casefold() in self._sibling_names(parent_id, exclude_id=fid):
            self.shell.toast(f"同级已存在同名收藏夹「{name}」，请换一个名称。", "warn")
            return
        api = self.shell.api

        def work():
            return api.patch("/api/folders/" + quote(fid, safe=""), {"name": name})

        def ok(res):
            self._apply_folder_payload(res)
            if self._filter_kind == KIND_FOLDER and str(self._filter_folder) == fid:
                self._filter_label = name
            self.grid.set_folders(self._folders_flat)
            self._sync_rail()
            self._apply_view()
            self.rail.scroll_to_folder(fid)
            msg = str(res.get("message") or "") if isinstance(res, dict) else ""
            self.shell.toast(msg or f"已重命名为「{name}」。", "success")

        def err(exc):
            msg = str(getattr(exc, "message", "") or str(exc) or "未知错误")
            traceback.print_exc()
            self.shell.toast("重命名失败：" + msg, "error")
            if int(getattr(exc, "status", 0) or 0) == 404:
                self._load_data(silent=True)

        self.shell.run_async(work, on_ok=ok, on_err=err, owner=self)

    def _on_inline_rename_cancelled(self, folder_id: str) -> None:
        """Esc 取消：无请求、无 toast；保留原标题，行在退出编辑后自行重绘。"""
        return

    def _move_folder(self, folder_id: str, new_parent_id, order) -> None:
        """拖拽收藏夹后：PATCH parent_id + order（后端按新父级与最终下标移动/重排）。"""
        fid = str(folder_id or "")
        if not fid:
            return
        if not self._folders_available:
            self.shell.toast("收藏夹树暂不可用；重启软件后再试。", "warn")
            return
        if fid in self._folder_move_inflight:
            return
        parent = str(new_parent_id or "")
        if not self.rail.can_move_folder(fid, parent):
            self.shell.toast("无法移动收藏夹：不能移到自身或子文件夹下，且收藏夹最多 3 级。", "warn")
            return
        try:
            spec = self.rail._clamp_move(fid, parent, int(order))
        except Exception:
            spec = None
        if spec is None:
            return
        parent, idx = spec
        self._folder_move_inflight.add(fid)
        api = self.shell.api

        def work():
            return api.patch("/api/folders/" + quote(fid, safe=""),
                             {"parent_id": parent, "order": int(idx)})

        def ok(res):
            self._folder_move_inflight.discard(fid)
            self._apply_folder_payload(res)
            self._folders_available = True
            self._folders_warning = ""
            name = self._folder_label(fid)
            # 目标父级自动展开（根级 discard("") 无副作用）；当前筛选（含选中的收藏夹）保持。
            try:
                self.rail._collapsed.discard(parent)
            except Exception:
                pass
            self.grid.set_folders(self._folders_flat)
            self._sync_rail()
            self._apply_view()
            if self._filter_kind == KIND_FOLDER and str(self._filter_folder) == fid:
                self.rail.scroll_to_folder(fid)
            msg = str(res.get("message") or "") if isinstance(res, dict) else ""
            self.shell.toast(msg or f"已移动收藏夹「{name}」。", "success")

        def err(exc):
            self._folder_move_inflight.discard(fid)
            msg = str(getattr(exc, "message", "") or str(exc) or "未知错误")
            traceback.print_exc()
            self.shell.toast("移动收藏夹失败：" + msg, "error")

        self.shell.run_async(work, on_ok=ok, on_err=err, owner=self)

    # ======================================================================
    # Actions: delete folder (right-click menu -> confirm -> DELETE -> refresh)
    # ======================================================================
    @staticmethod
    def _folder_subtree_ids(node: dict) -> set[str]:
        """返回节点自身与全部后代的 id（用于估算迁移画师数、判断当前选中是否被删）。"""
        ids: set[str] = set()
        stack = [node]
        while stack:
            cur = stack.pop()
            if not isinstance(cur, dict):
                continue
            fid = str(cur.get("id") or "")
            if fid:
                ids.add(fid)
            stack.extend(cur.get("children") or [])
        return ids

    def _expand_rail_ancestors(self, folder_id: str) -> None:
        """把收藏夹及其所有祖先从折叠集合移除，确保删除后回退的父级可见。"""
        cur = str(folder_id or "")
        seen: set[str] = set()
        while cur and cur not in seen:
            seen.add(cur)
            try:
                self.rail._collapsed.discard(cur)
            except Exception:  # noqa: BLE001
                break
            cur = self._folder_parent_id(cur)

    def _confirm_folder_delete(self, info: dict) -> bool:
        """删除前的二次确认（独立 seam：测试可覆写为固定返回值，避免阻塞弹窗）。"""
        name = str(info.get("name") or "未命名")
        parent_id = str(info.get("parent_id") or "")
        parent_name = str(info.get("parent_name") or "未分类")
        child_count = int(info.get("child_count") or 0)
        artist_count = int(info.get("artist_count") or 0)
        is_root = not parent_id

        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("删除收藏夹" if is_root else "删除子文件夹")
        if is_root:
            box.setText(f"确定要删除收藏夹「{name}」吗？")
        else:
            box.setText(f"确定要删除子文件夹「{name}」吗？")
        lines: list[str] = []
        if child_count:
            lines.append(
                f"将递归删除「{name}」及其全部 {child_count} 个子文件夹（不可恢复）。"
            )
        else:
            lines.append(f"将永久删除收藏夹「{name}」（不可恢复）。")
        if artist_count:
            dest = f"父文件夹「{parent_name}」" if parent_id else "「未分类」"
            lines.append(
                f"其中的 {artist_count} 位画师不会被删除，将自动迁移到{dest}，收藏与置顶状态保留。"
            )
        else:
            lines.append("该收藏夹及其子文件夹中没有画师档案。")
        lines.append("不会删除画师档案、作品，也不会删除 Eagle 中的文件夹或条目。")
        box.setInformativeText("\n".join(lines))
        yes_btn = box.addButton(
            "删除文件夹" if is_root else "删除子文件夹", QMessageBox.DestructiveRole
        )
        cancel_btn = box.addButton("取消", QMessageBox.RejectRole)
        box.setDefaultButton(cancel_btn)
        box.exec_()
        return box.clickedButton() is yes_btn

    def _delete_folder(self, folder_id: str) -> None:
        """右键删除文件夹：二次确认后 DELETE，再重新读取画师并刷新树/计数/选中。"""
        fid = str(folder_id or "")
        if not fid:
            return
        if not self._folders_available:
            self.shell.toast("收藏夹树暂不可用；重启软件后再试。", "warn")
            return
        if fid in BUILTIN_ROOT_IDS:
            self.shell.toast("内置根文件夹不可删除。", "warn")
            return
        if fid in self._folder_delete_inflight:
            return
        node = self._folder_node(fid)
        if node is None:
            self.shell.toast("找不到要删除的收藏夹，可能已被删除；请刷新后重试。", "warn")
            return
        name = str(node.get("name") or self._folder_label(fid))
        parent = str(node.get("parent_id") or self._folder_parent_id(fid) or "")
        removed_ids = self._folder_subtree_ids(node)
        child_count = max(len(removed_ids) - 1, 0)
        artist_count = sum(
            1 for a in self._artists
            if str(a.get("folder_id") or "") in removed_ids
        )
        info = {
            "id": fid,
            "name": name,
            "parent_id": parent,
            "parent_name": self._folder_label(parent) if parent else "未分类",
            "removed_ids": sorted(removed_ids),
            "child_count": child_count,
            "artist_count": artist_count,
        }
        if not self._confirm_folder_delete(info):
            return

        self._folder_delete_inflight.add(fid)
        api = self.shell.api

        def work():
            res = api.delete("/api/folders/" + quote(fid, safe=""))
            # DELETE 只迁移画师，不在响应里返回完整画师列表；须重新拉取，
            # 否则本地 _artists 的 folder_id/main_tag 仍指向已删除的子树，计数会错。
            artists: list[dict] = []
            offset = 0
            total = None
            for _page in range(60):
                page = api.artists(limit=500, offset=offset)
                if not isinstance(page, dict):
                    raise ApiError("画师列表返回了无法识别的内容。", 200, "bad_payload")
                batch = page.get("artists") or []
                artists.extend([a for a in batch if isinstance(a, dict)])
                total = page.get("total")
                try:
                    total = int(total) if total is not None else None
                except Exception:  # noqa: BLE001
                    total = None
                if not batch:
                    break
                offset += len(batch)
                if total is not None and len(artists) >= total:
                    break
                # 与首屏加载一致：total 已知时以 total 为准，短页不代表没有下一页。
                if total is None and len(batch) < 500:
                    break
            return {"delete": res, "artists": artists}

        def ok(data):
            self._folder_delete_inflight.discard(fid)
            res = data.get("delete") if isinstance(data, dict) else None
            res = res if isinstance(res, dict) else {}
            artists = data.get("artists") if isinstance(data, dict) else None
            if isinstance(artists, list):
                self._artists = list(artists)
            self._apply_folder_payload(res)
            self._folders_available = True
            self._folders_warning = ""

            # 后端 removed_ids 含目标及全部后代；响应缺失时回退到确认前本地捕获的集合。
            removed = {str(x) for x in (res.get("removed_ids") or [])}
            removed |= removed_ids
            actual_parent = str(res.get("parent_id") if "parent_id" in res else parent or "")
            for rid in removed:
                try:
                    self.rail._collapsed.discard(rid)
                except Exception:  # noqa: BLE001
                    pass

            remaining_ids = {str(f.get("id") or "") for f in self._folders_flat}
            reselected = False
            if self._filter_kind == KIND_FOLDER and str(self._filter_folder) in removed:
                # 当前浏览的正是被删文件夹或其子夹：回到父级；父级不存在（删的是根）则回全部。
                if actual_parent and actual_parent in remaining_ids:
                    self._filter_kind = KIND_FOLDER
                    self._filter_folder = actual_parent
                    self._filter_label = self._folder_label(actual_parent)
                    self._expand_rail_ancestors(actual_parent)
                    reselected = True
                else:
                    self._filter_kind, self._filter_folder = KIND_ALL, ""
                    self._filter_label = "全部画师"
                    reselected = True
            elif self._filter_kind == KIND_FOLDER and self._filter_folder not in remaining_ids:
                # 兜底：当前选中不在新树中（例如拖拽/外部修改），避免留下幽灵筛选。
                self._filter_kind, self._filter_folder = KIND_ALL, ""
                self._filter_label = "全部画师"
                reselected = True
            if self._filter_kind == KIND_FOLDER:
                self._expand_rail_ancestors(self._filter_folder)

            self.grid.set_folders(self._folders_flat)
            self._sync_rail()
            self._apply_view(reset_scroll=reselected)
            if self._filter_kind == KIND_FOLDER and self._filter_folder:
                try:
                    self.rail.scroll_to_folder(self._filter_folder)
                except Exception:  # noqa: BLE001
                    pass
            msg = str(res.get("message") or "") if isinstance(res, dict) else ""
            self.shell.toast(msg or f"已删除收藏夹「{name}」。", "success")
            try:
                self.shell.refresh_meta()
            except Exception:  # noqa: BLE001
                pass

        def err(exc):
            self._folder_delete_inflight.discard(fid)
            msg = str(getattr(exc, "message", "") or str(exc) or "未知错误")
            traceback.print_exc()
            self.shell.toast("删除文件夹失败：" + msg, "error")
            if int(getattr(exc, "status", 0) or 0) == 404:
                self._load_data(silent=True)

        try:
            self.shell.run_async(work, on_ok=ok, on_err=err, owner=self)
        except Exception:
            self._folder_delete_inflight.discard(fid)
            raise

    # 兼容旧调用名（若外部测试/旧代码仍调用 _submit_rename_folder，则走同一套行内提交逻辑）。
    def _submit_rename_folder(self, fid: str, current: str, raw_name) -> None:
        self._submit_inline_rename(fid, raw_name)

    # ======================================================================
    # DSH 自动分类入口（独立区块）
    # ----------------------------------------------------------------------
    # 页面只读 /api/classify/status 与 /api/categories：显示后台任务进度、未分类数量，
    # 并在任务结束后自动刷新画师数据；真正启动/取消/错误提示由 ClassifyDialog 负责。
    # 全部 UI 只在 _install_dsh_entry 中安装，后续如需与主分类/二级筛选整合可整体迁移。
    # ======================================================================
    def _install_dsh_entry(self, head: QHBoxLayout) -> None:
        self._dsh_dialog = None
        self._dsh_snap: dict = {}
        self._dsh_unclassified: int | None = None
        self._dsh_seen_running: set[str] = set()
        self._dsh_notified: set[str] = set()
        self._dsh_refreshed: set[str] = set()
        self._dsh_poll_inflight = False
        self._dsh_poll_seq = 0

        self._dsh_status_label = QLabel("", self)
        self._dsh_status_label.setObjectName("artistDshStatusLabel")
        self._dsh_status_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self._dsh_status_label.setStyleSheet(
            f"color:{C['accent']}; font-size:11.5px; padding:2px 2px; background:transparent;"
        )
        self._dsh_status_label.setAccessibleName("DSH 自动分类运行状态")
        self._dsh_status_label.setVisible(False)
        head.addWidget(self._dsh_status_label)

        self._dsh_btn = make_button(
            "DSH 自动分类", "", "artistDshClassifyBtn",
            "打开 DSH 自动分类面板（只读取状态；开始运行需在面板内手动确认）",
        )
        self._dsh_btn.setFixedHeight(36)
        self._dsh_btn.setMinimumWidth(112)
        self._dsh_btn.clicked.connect(self._open_dsh_classify)
        head.addWidget(self._dsh_btn)

        self._dsh_timer = QTimer(self)
        self._dsh_timer.setInterval(5000)
        self._dsh_timer.timeout.connect(self._poll_dsh_status)

    def _sync_responsive_controls(self) -> None:
        """窄窗（<1140px）隐藏封面缩放条的辅助提示，让右侧最小宽度降到 574，
        收藏夹在 1020 宽仍可拖到 35%（357px）而不挤压控件或撑大窗口。"""
        try:
            hint = getattr(self, "_zoom_hint", None)
            if hint is None:
                return
            wide = int(self.width()) >= 1140
            if wide and hint.isHidden():
                hint.show()
            elif not wide and not hint.isHidden():
                hint.hide()
        except Exception:
            pass

    def resizeEvent(self, ev) -> None:  # noqa: N802 - Qt 命名
        super().resizeEvent(ev)
        # 窗口变窄时隐藏辅助提示，并按右侧最小宽度/35% 夹取；变宽后恢复。
        self._sync_responsive_controls()
        if hasattr(self, "rail") and hasattr(self, "_rail_width"):
            self._apply_rail_width()

    def showEvent(self, ev) -> None:  # noqa: N802 - Qt 命名
        super().showEvent(ev)
        self._start_dsh_poll()

    def hideEvent(self, ev) -> None:  # noqa: N802 - Qt 命名
        try:
            self._dsh_timer.stop()
        except Exception:
            pass
        super().hideEvent(ev)

    def closeEvent(self, ev) -> None:  # noqa: N802 - Qt 命名
        self._closed = True
        try:
            self._dsh_timer.stop()
        except Exception:
            pass
        super().closeEvent(ev)

    def _start_dsh_poll(self) -> None:
        if not hasattr(self, "_dsh_timer"):
            return
        interval = 2000 if self._dsh_snapshot_running() else 5000
        self._dsh_timer.start(interval)
        if not self._dsh_poll_inflight:
            # 让 showEvent 先返回，再异步读取；不阻塞首屏。
            QTimer.singleShot(0, self._poll_dsh_status)

    def _dsh_snapshot_running(self) -> bool:
        snap = self._dsh_snap if isinstance(getattr(self, "_dsh_snap", None), dict) else {}
        state = str(snap.get("state") or "").strip().lower()
        return bool(snap.get("running")) or state in ("running", "starting")

    def _adjust_dsh_timer(self, interval: int) -> None:
        timer = getattr(self, "_dsh_timer", None)
        if timer is None:
            return
        timer.setInterval(max(500, int(interval)))
        if timer.isActive():
            timer.start(timer.interval())

    def _dsh_is_dialog_open(self) -> bool:
        dlg = getattr(self, "_dsh_dialog", None)
        if dlg is None:
            return False
        try:
            return bool(dlg.isVisible())
        except RuntimeError:
            return False

    @staticmethod
    def _dsh_error_text(exc) -> str:
        msg = str(getattr(exc, "message", "") or "").strip()
        if not msg:
            msg = str(exc or "").strip()
        return msg or "未知错误"

    def _set_dsh_status(self, text: str, error: bool = False) -> None:
        try:
            self._dsh_status_label.setText(str(text or ""))
            color = C["red"] if error else C["accent"]
            self._dsh_status_label.setStyleSheet(
                f"color:{color}; font-size:11.5px; padding:2px 2px; background:transparent;"
            )
            self._dsh_status_label.setVisible(bool(text))
        except RuntimeError:
            pass

    def _poll_dsh_status(self) -> None:
        """只读轮询：分类统计 + 后台任务快照；失败仅提示入口，不影响画师列表。"""
        if getattr(self, "_dsh_poll_inflight", False):
            return
        timer = getattr(self, "_dsh_timer", None)
        if timer is None:
            return
        self._dsh_poll_inflight = True
        self._dsh_poll_seq = int(getattr(self, "_dsh_poll_seq", 0)) + 1
        seq = self._dsh_poll_seq
        api = self.shell.api

        def work():
            out = {"status": None, "categories": None, "status_error": "", "cat_error": ""}
            try:
                out["status"] = api.classify_status()
            except Exception as exc:  # noqa: BLE001 - 状态入口不应打断列表
                out["status_error"] = self._dsh_error_text(exc)
            try:
                out["categories"] = api.categories()
            except Exception as exc:  # noqa: BLE001
                out["cat_error"] = self._dsh_error_text(exc)
            return out

        def ok(data):
            if seq != self._dsh_poll_seq:
                return
            self._dsh_poll_inflight = False
            self._apply_dsh_poll(data if isinstance(data, dict) else {})

        def err(exc):
            if seq != self._dsh_poll_seq:
                return
            self._dsh_poll_inflight = False
            self._set_dsh_status("DSH 状态读取失败：" + self._dsh_error_text(exc), error=True)
            self._adjust_dsh_timer(5000)

        try:
            self.shell.run_async(work, on_ok=ok, on_err=err, owner=self)
        except Exception as exc:  # noqa: BLE001
            self._dsh_poll_inflight = False
            self._set_dsh_status("DSH 状态读取失败：" + self._dsh_error_text(exc), error=True)
            self._adjust_dsh_timer(5000)

    def _apply_dsh_poll(self, data: dict) -> None:
        categories = data.get("categories")
        cat_error = str(data.get("cat_error") or "")
        if isinstance(categories, dict) and not cat_error:
            self._apply_dsh_categories(categories)
        status = data.get("status")
        status_error = str(data.get("status_error") or "")
        if isinstance(status, dict) and status:
            self._apply_dsh_snapshot(status)
        else:
            self._set_dsh_status(
                "DSH 状态读取失败：" + (status_error or "状态返回了无法识别的内容。"), error=True
            )
            self._adjust_dsh_timer(5000)

    def _apply_dsh_categories(self, categories: dict) -> None:
        n = None
        try:
            raw = categories.get("unclassified")
            if raw is not None and not isinstance(raw, bool):
                n = max(0, int(raw))
        except Exception:
            n = None
        self._dsh_unclassified = n
        btn = getattr(self, "_dsh_btn", None)
        if btn is None:
            return
        try:
            btn.setText("DSH 自动分类（%d）" % n if n is not None else "DSH 自动分类")
            tip = "打开 DSH 自动分类面板"
            if n is not None:
                tip += "（当前未分类 %d 位；面板内可选择范围并手动启动）" % n
            btn.setToolTip(tip)
        except RuntimeError:
            pass

    def _dsh_refresh_for_run(self, key: str) -> None:
        """每个由本页见证结束的任务只静默刷新一次；若首次到达时列表仍在加载，
        留给下一次轮询重试，避免完成消息被丢弃后永不刷新。"""
        if key in self._dsh_refreshed:
            return
        try:
            if self._loading or not self._loaded or getattr(self, "_closed", False):
                return
        except RuntimeError:
            return
        self._dsh_refreshed.add(key)
        self._load_data(silent=True)

    def _apply_dsh_snapshot(self, snap: dict) -> None:
        state = str(snap.get("state") or "").strip().lower()
        running = bool(snap.get("running")) or state in ("running", "starting")

        def _int(key: str) -> int:
            try:
                return max(0, int(snap.get(key) or 0))
            except Exception:
                return 0

        processed, total, failed, skipped = _int("processed"), _int("total"), _int("failed"), _int("skipped")
        started = str(snap.get("started_at") or "")
        finished = str(snap.get("finished_at") or "")
        prev = self._dsh_snap if isinstance(getattr(self, "_dsh_snap", None), dict) else {}
        prev_state = str(prev.get("state") or "").strip().lower()
        prev_running = bool(prev.get("running")) or prev_state in ("running", "starting")
        prev_started = str(prev.get("started_at") or "")
        self._dsh_snap = snap

        if running:
            if started:
                self._dsh_seen_running.add(started)
            if state == "starting" or (not total and not processed):
                text = "DSH 自动分类中：正在启动…"
            elif total:
                text = "DSH 自动分类中：已处理 %d/%d · 失败 %d" % (processed, total, failed)
            else:
                text = "DSH 自动分类中：已处理 %d · 失败 %d" % (processed, failed)
            self._set_dsh_status(text)
            self._adjust_dsh_timer(2000)
            return

        # 空闲或终态：默认隐藏进度标签；只有本页面亲眼见过的运行结束后才通知/刷新。
        self._set_dsh_status("")
        self._adjust_dsh_timer(5000)
        if state not in ("done", "error", "cancelled"):
            return
        run_started = started or prev_started
        key = "%s|%s|%s" % (run_started or "run", finished, state)
        # 只认“本页面亲眼见过它运行”的任务：首次轮询前处于空闲/新打开的页面直接
        # 收到 done 快照时，第二次轮询 prev 已变成 done，不能仅凭 started_at
        # 与上一帧相同就误判为亲历运行（否则会误报完成并触发一次无意义的静默刷新）。
        tracked = bool(
            (run_started and run_started in self._dsh_seen_running) or prev_running
        )
        if not tracked:
            return
        if key in self._dsh_notified:
            # 之前已通知过（例如完成时列表正在加载）：后续轮询仍尝试补一次刷新。
            self._dsh_refresh_for_run(key)
            return
        self._dsh_notified.add(key)
        try:
            visible = bool(self.isVisible())
        except RuntimeError:
            visible = False
        dialog_open = self._dsh_is_dialog_open()
        # 对话框可见时由它 toast；对话框已关闭时由页面补一条，避免完成时用户看不到反馈。
        if visible and not dialog_open:
            if state == "done":
                text = "DSH 自动分类完成：已处理 %d / %d" % (processed, total)
                if failed:
                    text += "，失败 %d（可在档案中手动修正）" % failed
                if skipped:
                    text += "，跳过 %d" % skipped
                try:
                    self.shell.toast(text + "。", "success" if failed == 0 else "warn", 5200)
                except Exception:
                    pass
            elif state == "cancelled":
                try:
                    self.shell.toast("已停止 DSH 自动分类任务（已处理 %d / %d）。" % (processed, total), "info", 3600)
                except Exception:
                    pass
            else:
                detail = str(snap.get("error") or snap.get("message") or "").strip()
                try:
                    self.shell.toast("DSH 自动分类失败：" + (detail or "未知错误"), "error", 5600)
                except Exception:
                    pass
        # 刷新画师列表与分类计数（每个任务只刷新一次；加载中则交给下次轮询重试）。
        self._dsh_refresh_for_run(key)

    def _on_dsh_dialog_changed(self) -> None:
        # 对话框到达终态后会发 dataChanged：立即轮询一次，统一走刷新/通知逻辑。
        self._poll_dsh_status()

    def _on_dsh_embedded_closed(self, dlg=None, *_args) -> None:
        """内嵌 DSH 面板关闭（Esc/关闭按钮/overlay 关闭）后的清理与状态刷新。"""
        cur = getattr(self, "_dsh_dialog", None)
        if cur is None:
            return
        if dlg is not None and cur is not dlg:
            return
        self._dsh_dialog = None
        target = dlg or cur
        # 先标记面板关闭并停掉内部轮询，避免仍在队列里的异步回调访问已删除对象。
        try:
            shutdown = getattr(target, "_shutdown", None)
            if callable(shutdown):
                shutdown()
            else:
                target._closed = True
        except Exception:
            pass
        try:
            target.deleteLater()
        except Exception:
            pass
        try:
            if self.isVisible():
                self._start_dsh_poll()
        except RuntimeError:
            pass
        try:
            self._poll_dsh_status()
        except RuntimeError:
            pass

    def _open_dsh_classify(self) -> None:
        if self._dsh_is_dialog_open():
            return
        try:
            from ..widgets.classify_dialog import ClassifyDialog
            dlg = ClassifyDialog(self.shell, self)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self.shell.toast("DSH 自动分类面板尚未就绪：%s" % exc, "error")
            return
        try:
            dlg.dataChanged.connect(self._on_dsh_dialog_changed)
        except Exception:
            pass
        self._dsh_dialog = dlg
        embedded = False
        try:
            # 打开前刷新一次入口状态；面板本身只读加载，不启动任务。
            self._poll_dsh_status()
            embed = getattr(self.shell, "open_embedded", None)
            if callable(embed):
                # 主窗内嵌：不阻塞、不 exec_ 新顶层窗；关闭清理交给 finished/closed。
                embedded = True
                def _on_closed(*_args, d=dlg):
                    self._on_dsh_embedded_closed(d)
                try:
                    embed(dlg, fill=False, on_closed=_on_closed)
                except TypeError:
                    # 兼容旧/简化 shell.open_embedded（无 on_closed 参数）：自行接终态信号。
                    for sig_name in ("finished", "closed"):
                        try:
                            sig = getattr(dlg, sig_name, None)
                            if sig is not None and hasattr(sig, "connect"):
                                sig.connect(_on_closed)
                        except Exception:
                            pass
                    try:
                        embed(dlg, fill=False)
                    except TypeError:
                        embed(dlg)
                return
            dlg.exec_()
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self.shell.toast("打开 DSH 自动分类面板失败：%s" % exc, "error")
            if embedded:
                self._on_dsh_embedded_closed(dlg)
        finally:
            if not embedded:
                self._dsh_dialog = None
                try:
                    dlg.deleteLater()
                except Exception:
                    pass
                try:
                    if self.isVisible():
                        self._start_dsh_poll()
                except RuntimeError:
                    pass
                self._poll_dsh_status()


__all__ = ["ArtistsPage"]
