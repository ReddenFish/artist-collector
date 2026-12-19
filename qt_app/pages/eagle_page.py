"""Eagle 档案页（只读浏览 + 手动图片修复）。

展示后端 ``GET /api/eagle/folders`` 返回的全部 Eagle 文件夹，支持按路径搜索和
筛选；已关联画师的行可以直接打开画师详情。目录浏览、搜索与刷新均为只读 GET。
「检测并修复图片」先用 ``POST /api/eagle/repair-images {dry_run: true}`` 只读检测；
仅当发现破损且用户在确认框中明确同意后，才发送 ``dry_run: false`` 重新下载修复。
"""
from __future__ import annotations

import time
from typing import Any

from PyQt5.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt, pyqtSignal
from PyQt5.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPen,
    QStandardItem,
    QStandardItemModel,
)
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from ..theme import C, app_font, elide
from ..widgets.common import fmt_count, hline, make_button, make_chip
from .base import BasePage

ROLE_FOLDER = Qt.UserRole + 11
ROW_HEIGHT = 74
FOLDER_ICON_SIZE = 38
BUTTON_WIDTH = 92
BUTTON_HEIGHT = 30
CARD_PAD_X = 4
CARD_PAD_Y = 3
REPAIR_PATH = "/api/eagle/repair-images"
# 只读检测实测可到 113.9s（2056 张档案预览完整解码，优化前）；线程扫描后约 22s，
# 但低配机/磁盘繁忙时仍可能变慢，客户端给只读检测留 ≥300s 余量。服务端超时独立。
REPAIR_DRY_TIMEOUT = 330.0
REPAIR_REAL_TIMEOUT = 900.0


def _int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _folder_is_linked(folder: dict) -> bool:
    return bool(folder.get("linked_artist_id"))


def _row_button_rect(rect: QRect) -> QRect:
    """“打开画师”按钮的命中区域（视图坐标）。"""
    card = rect.adjusted(CARD_PAD_X, CARD_PAD_Y, -CARD_PAD_X, -CARD_PAD_Y)
    return QRect(card.right() - 12 - BUTTON_WIDTH, card.center().y() - BUTTON_HEIGHT // 2,
                 BUTTON_WIDTH, BUTTON_HEIGHT)


def _error_text(exc: BaseException | str) -> str:
    if isinstance(exc, BaseException):
        return str(getattr(exc, "message", "") or exc) or "未知错误"
    return str(exc or "未知错误")


def _repair_error_text(exc: BaseException | str, dry_run: bool = True) -> str:
    """把修复接口的 HTTP/超时/网络错误转成用户可读的中文。"""
    raw = _error_text(exc).strip()
    status = _int(getattr(exc, "status", 0), 0)
    low = raw.casefold()
    if status == 404:
        return "本机服务不支持图片修复接口（HTTP 404）。请确认服务已更新并重启，接口 /api/eagle/repair-images 可用后重试。"
    if status == 503:
        return "图片修复模块暂时不可用（HTTP 503）：%s 请稍后重试；若持续失败，请重启软件或查看服务日志。" % raw
    if status in (408, 504) or (status == 0 and ("timed out" in low or "timeout" in low or "超时" in raw)):
        if dry_run:
            return "检测请求超时：图片扫描耗时较长或服务繁忙。请确认服务仍在运行后重试。"
        return "修复请求超时：服务端可能仍在后台处理。请勿重复提交，稍后点击刷新并重新检测确认结果。"
    if status >= 500:
        return "本机服务暂时无法完成图片%s（HTTP %s）：%s" % ("检测" if dry_run else "修复", status, raw)
    if raw and raw != "未知错误":
        return raw
    return "图片%s请求失败，请稍后重试。" % ("检测" if dry_run else "修复")


class EagleRowDelegate(QStyledItemDelegate):
    """自绘 74px 文件夹行：路径、件数、根内/关联状态与行内按钮。

    849 行仅使用一个 QListView + 标准模型，不为每行创建 QWidget。
    """

    open_artist = pyqtSignal(str)

    def sizeHint(self, option: QStyleOptionViewItem, index) -> QSize:  # noqa: N802
        return QSize(100, ROW_HEIGHT)

    # -- 绘制辅助 ------------------------------------------------------------
    @staticmethod
    def _draw_folder_icon(p: QPainter, center: QPoint, linked: bool, in_root: bool) -> None:
        x = center.x() - FOLDER_ICON_SIZE // 2
        y = center.y() - FOLDER_ICON_SIZE // 2
        p.save()
        p.setRenderHint(QPainter.Antialiasing, True)
        if linked:
            bg, fg = QColor(C["accent_soft"]), QColor(C["accent_hover"])
        elif in_root:
            bg, fg = QColor(C["gold_soft"]), QColor(C["gold"])
        else:
            bg, fg = QColor(C["surface2"]), QColor(C["muted"])
        p.setPen(Qt.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(QRectF(x, y, FOLDER_ICON_SIZE, FOLDER_ICON_SIZE), 10, 10)

        p.setPen(QPen(fg, 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        path = QPainterPath()
        ix, iy = x + 10, y + 9
        path.moveTo(ix, iy + 4)
        path.lineTo(ix + 7, iy + 4)
        path.lineTo(ix + 10, iy + 8)
        path.lineTo(ix + 21, iy + 8)
        path.lineTo(ix + 21, iy + 21)
        path.lineTo(ix, iy + 21)
        path.closeSubpath()
        p.drawPath(path)
        p.restore()

    @staticmethod
    def _draw_chip(p: QPainter, x: int, top: int, text: str, fm: QFontMetrics,
                   fg: QColor, bg: QColor, height: int = 22) -> int:
        width = fm.horizontalAdvance(text) + 16
        rect = QRectF(x, top, width, height)
        p.save()
        p.setPen(Qt.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(rect, 6, 6)
        p.setPen(fg)
        p.drawText(QRectF(x, top, width, height), int(Qt.AlignCenter), text)
        p.restore()
        return x + width + 7

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        folder = index.data(ROLE_FOLDER)
        if not isinstance(folder, dict):
            folder = {}
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.TextAntialiasing, True)

        rect = option.rect
        card = rect.adjusted(CARD_PAD_X, CARD_PAD_Y, -CARD_PAD_X, -CARD_PAD_Y)
        selected = bool(option.state & QStyle.State_Selected)
        hovered = bool(option.state & QStyle.State_MouseOver)

        if selected:
            painter.setBrush(QColor(C["card_active"]))
            painter.setPen(QPen(QColor(C["accent_line"]), 1))
        elif hovered:
            painter.setBrush(QColor(C["card_hover"]))
            painter.setPen(QPen(QColor("#3a414d"), 1))
        else:
            painter.setBrush(QColor(C["surface2"]))
            painter.setPen(QPen(QColor(C["border_soft"]), 1))
        painter.drawRoundedRect(QRectF(card.x() + 0.5, card.y() + 0.5, card.width() - 1, card.height() - 1), 10, 10)

        linked = _folder_is_linked(folder)
        in_root = bool(folder.get("in_root"))
        self._draw_folder_icon(painter, QPoint(card.x() + 14 + FOLDER_ICON_SIZE // 2, card.center().y()),
                               linked, in_root)

        button_rect = _row_button_rect(rect) if linked else QRect()
        text_x = card.x() + 14 + FOLDER_ICON_SIZE + 12
        right_limit = button_rect.x() - 14 if linked else card.right() - 16

        # 主行：完整路径
        path_font = app_font(10.5, QFont.DemiBold)
        painter.setFont(path_font)
        painter.setPen(QColor(C["text"]))
        path_text = str(folder.get("path") or folder.get("name") or "（未命名文件夹）")
        path_fm = QFontMetrics(path_font)
        path_width = max(40, right_limit - text_x)
        path_text = path_fm.elidedText(path_text, Qt.ElideMiddle, path_width)
        painter.drawText(QPoint(text_x, card.top() + 27), path_text)

        # 次行：件数 + 根内 + 关联状态
        meta_font = app_font(9.0, QFont.Normal)
        painter.setFont(meta_font)
        meta_fm = QFontMetrics(meta_font)
        x = text_x
        y = card.top() + 37
        count_text = "%s 件" % fmt_count(folder.get("item_count", 0))
        x = self._draw_chip(painter, x, y, count_text, meta_fm, QColor(C["text2"]), QColor(C["bg_soft"]))
        if in_root:
            x = self._draw_chip(painter, x, y, "根内", meta_fm, QColor(C["accent_hover"]), QColor(C["accent_soft"]))
        if linked:
            who = str(folder.get("linked_artist_name") or folder.get("linked_artist_id") or "")
            who = elide(who, 20)
            link_text = "已关联 · %s" % who if who else "已关联"
            max_link_w = max(80, button_rect.x() - 14 - x - 18)
            if meta_fm.horizontalAdvance(link_text) + 16 > max_link_w:
                link_text = meta_fm.elidedText(link_text, Qt.ElideRight, max_link_w)
            self._draw_chip(painter, x, y, link_text, meta_fm, QColor(C["green"]), QColor(C["green_soft"]))
        else:
            self._draw_chip(painter, x, y, "未关联", meta_fm, QColor(C["muted"]), QColor(C["surface"]))

        # 行内“打开画师”按钮（仅已关联行）
        if linked:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(C["accent"]))
            painter.drawRoundedRect(QRectF(button_rect), 8, 8)
            button_font = app_font(9.5, QFont.DemiBold)
            painter.setFont(button_font)
            painter.setPen(QColor("#061529"))
            painter.drawText(button_rect, int(Qt.AlignCenter), "打开画师")
        painter.restore()

    def editorEvent(self, event, model, option, index):  # noqa: N802
        """处理行内按钮的点击；其余事件交回 QListView 默认选择逻辑。"""
        if event is not None and event.type() == QEvent.MouseButtonRelease:
            if event.button() == Qt.LeftButton:
                folder = index.data(ROLE_FOLDER) or {}
                aid = str(folder.get("linked_artist_id") or "") if isinstance(folder, dict) else ""
                if aid and _row_button_rect(option.rect).contains(event.pos()):
                    self.open_artist.emit(aid)
                    return True
        return super().editorEvent(event, model, option, index)


class EagleFolderView(QListView):
    """轻量 QListView：鼠标移动到行内按钮时显示手型，Enter/双击打开已关联画师。"""

    open_artist_requested = pyqtSignal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("eagleFolderView")
        self.setStyleSheet("QListView { background: transparent; border: none; outline: none; }")
        self.setFrameShape(QFrame.NoFrame)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.viewport().setAttribute(Qt.WA_Hover, True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setUniformItemSizes(True)
        self.setSpacing(0)
        self.setViewportMargins(0, 0, 0, 0)

    def _has_button_at(self, pos: QPoint) -> bool:
        index = self.indexAt(pos)
        if not index.isValid():
            return False
        folder = index.data(ROLE_FOLDER)
        if not isinstance(folder, dict) or not _folder_is_linked(folder):
            return False
        return _row_button_rect(self.visualRect(index)).contains(pos)

    def mouseMoveEvent(self, event):  # noqa: N802
        super().mouseMoveEvent(event)
        self.viewport().setCursor(Qt.PointingHandCursor if self._has_button_at(event.pos()) else Qt.ArrowCursor)

    def leaveEvent(self, event):  # noqa: N802
        super().leaveEvent(event)
        self.viewport().setCursor(Qt.ArrowCursor)

    def mouseReleaseEvent(self, event):  # noqa: N802
        # 按钮点击由 delegate.editorEvent 处理；避免在按钮上抬手后额外改变选中态。
        if event.button() == Qt.LeftButton and self._has_button_at(event.pos()):
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):  # noqa: N802
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            index = self.currentIndex()
            folder = index.data(ROLE_FOLDER) if index.isValid() else None
            if isinstance(folder, dict) and _folder_is_linked(folder):
                self.open_artist_requested.emit(str(folder.get("linked_artist_id") or ""))
                return
        super().keyPressEvent(event)


class EaglePage(BasePage):
    """Eagle 档案页：只读展示全部文件夹 + 搜索/筛选 + 已关联画师入口。"""

    CACHE_TTL = 15.0  # 秒；on_show 时命中缓存不重复 GET，显式 refresh() 总是重读

    def __init__(self, shell):
        super().__init__(shell)
        self._data: dict | None = None
        self._loaded_at: float = 0.0
        self._loading: bool = False
        self._error: str = ""
        self._filter: str = "all"
        self._search: str = ""
        self._filter_buttons: dict[str, QPushButton] = {}
        # 图片修复状态机：checking → healthy / confirm → repairing → repaired | failed
        self._repair_busy: bool = False
        self._repair_btn: QPushButton | None = None
        self._repair_panel: QFrame | None = None
        self._repair_phase: str = "idle"
        self._repair_kind: str = "idle"
        self._repair_result: dict | None = None
        self._pending_repair_would: int = 0
        self._repair_after_refresh: bool = False
        self._build_ui()

    # -- 构建界面 ------------------------------------------------------------
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(4, 2, 4, 2)
        root.setSpacing(14)

        # 标题 / 状态 / 刷新
        header = QHBoxLayout()
        header.setSpacing(12)
        heading = QVBoxLayout()
        heading.setSpacing(5)
        title_row = QHBoxLayout()
        title_row.setSpacing(11)
        title = QLabel("Eagle 档案")
        title.setProperty("role", "title")
        title_row.addWidget(title)
        self._status_pill = QLabel("● 正在连接 Eagle…")
        self._status_pill.setObjectName("eagleStatusPill")
        self._status_pill.setAlignment(Qt.AlignCenter)
        self._status_pill.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        title_row.addWidget(self._status_pill, 0, Qt.AlignVCenter)
        title_row.addStretch(1)
        heading.addLayout(title_row)
        self._subtitle = QLabel("只读查看 Eagle 文件夹，并核对画师关联。")
        self._subtitle.setProperty("role", "muted")
        self._subtitle.setTextInteractionFlags(Qt.TextSelectableByMouse)
        heading.addWidget(self._subtitle)
        header.addLayout(heading, 1)

        self._refresh_btn = make_button("刷新", role="", object_name="eagleRefreshBtn",
                                        tip="重新读取 Eagle 文件夹（只读 GET）")
        self._refresh_btn.setMinimumWidth(76)
        self._refresh_btn.clicked.connect(lambda: self.refresh(force=True))
        header.addWidget(self._refresh_btn, 0, Qt.AlignTop)

        # 破图检测/修复：先只读 dry-run，发现破损并经用户确认后才真正修复。
        self._repair_btn = make_button(
            "检测并修复图片", role="", object_name="eagleRepairBtn",
            tip="先只读检测完整作品图片是否损坏；发现破损并经你确认后才会重新下载修复。",
        )
        self._repair_btn.setMinimumWidth(132)
        self._repair_btn.clicked.connect(self._on_repair_clicked)
        header.addWidget(self._repair_btn, 0, Qt.AlignTop)
        root.addLayout(header)

        # 图片检测/修复结果条（只在用户点击后出现；不自动触发任何修复）
        self._repair_panel = QFrame()
        self._repair_panel.setObjectName("eagleRepairPanel")
        rplay = QHBoxLayout(self._repair_panel)
        rplay.setContentsMargins(14, 10, 14, 10)
        rplay.setSpacing(10)
        self._repair_dot = QLabel("●")
        self._repair_dot.setStyleSheet("background:transparent; font-size:11px;")
        rplay.addWidget(self._repair_dot, 0, Qt.AlignTop)
        rtext = QVBoxLayout()
        rtext.setSpacing(3)
        self._repair_title = QLabel("")
        self._repair_title.setWordWrap(True)
        self._repair_title.setStyleSheet("background:transparent; font-size:13px; font-weight:600;")
        rtext.addWidget(self._repair_title)
        self._repair_detail = QLabel("")
        self._repair_detail.setWordWrap(True)
        self._repair_detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._repair_detail.setStyleSheet("background:transparent; font-size:12px;")
        rtext.addWidget(self._repair_detail)
        rplay.addLayout(rtext, 1)
        self._repair_panel.hide()
        root.addWidget(self._repair_panel)

        # 轻提示（未连接 / 根尚未创建 / 缓存刷新失败）
        self._notice = QFrame()
        self._notice.setObjectName("eagleNotice")
        self._notice.setStyleSheet(
            "QFrame#eagleNotice { background:#3a2f1c; border:1px solid #5b4a28; border-radius:10px; }"
        )
        nlay = QHBoxLayout(self._notice)
        nlay.setContentsMargins(14, 9, 14, 9)
        nlay.setSpacing(8)
        self._notice_label = QLabel("")
        self._notice_label.setWordWrap(True)
        self._notice_label.setStyleSheet("color:#f0c880; font-size:12px; background:transparent;")
        nlay.addWidget(self._notice_label, 1)
        self._notice.hide()
        root.addWidget(self._notice)

        # 统计条
        stats = QHBoxLayout()
        stats.setSpacing(12)
        self._stat_total, card = self._stat_card("文件夹总数", "夹", C["accent_hover"], C["accent_soft"])
        stats.addWidget(card, 1)
        self._stat_linked, card = self._stat_card("已关联画师", "联", C["green"], C["green_soft"])
        stats.addWidget(card, 1)
        self._stat_root, card = self._stat_card("根内文件夹", "根", C["gold"], C["gold_soft"])
        stats.addWidget(card, 1)
        root.addLayout(stats)

        # 主内容：左列表 + 右关联说明
        content = QHBoxLayout()
        content.setSpacing(14)

        panel = QFrame()
        panel.setProperty("role", "panel")
        playout = QVBoxLayout(panel)
        playout.setContentsMargins(14, 14, 10, 10)
        playout.setSpacing(10)

        controls = QHBoxLayout()
        controls.setSpacing(8)
        self._search_edit = QLineEdit()
        self._search_edit.setProperty("role", "search")
        self._search_edit.setPlaceholderText("搜索文件夹路径、名称或关联画师…")
        self._search_edit.setClearButtonEnabled(True)
        self._search_edit.setFixedHeight(36)
        self._search_edit.setMinimumWidth(230)
        self._search_edit.setMaximumWidth(400)
        self._search_edit.textChanged.connect(self._on_search)
        controls.addWidget(self._search_edit, 1, Qt.AlignVCenter)

        filters = QHBoxLayout()
        filters.setSpacing(2)
        for key, label in (("all", "全部"), ("linked", "已关联"), ("unlinked", "未关联"), ("in_root", "根内")):
            btn = make_button(label, role="tab", object_name="eagleFilter_%s" % key)
            btn.setCheckable(False)
            btn.setFocusPolicy(Qt.NoFocus)
            btn.clicked.connect(lambda _checked=False, k=key: self._set_filter(k))
            filters.addWidget(btn)
            self._filter_buttons[key] = btn
        controls.addLayout(filters)
        playout.addLayout(controls)
        self._set_filter("all", rebuild=False)

        # 列表 / 空态 / 错误态 / 首次加载态
        self._stack = QStackedWidget()
        self._stack.setStyleSheet("QStackedWidget { background: transparent; border: none; }")
        self._stack.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        self._model = QStandardItemModel(self)
        self._view = EagleFolderView()
        self._delegate = EagleRowDelegate(self._view)
        self._view.setModel(self._model)
        self._view.setItemDelegate(self._delegate)
        self._delegate.open_artist.connect(self._open_artist)
        self._view.open_artist_requested.connect(self._open_artist)
        self._view.doubleClicked.connect(self._on_double_clicked)
        self._stack.addWidget(self._view)  # index 0

        self._loading_view = self._state_view("正在读取 Eagle 文件夹…", "从本机 Eagle 接口获取目录，只读不会修改任何内容。", True)
        self._stack.addWidget(self._loading_view)  # index 1

        self._empty_view, self._empty_title, self._empty_sub = self._make_state_view("还没有可展示的文件夹", "Eagle 中暂无文件夹记录。")
        self._stack.addWidget(self._empty_view)  # index 2

        self._error_view, self._error_title, self._error_sub = self._make_state_view("读取 Eagle 文件夹失败", "", retry=True)
        self._stack.addWidget(self._error_view)  # index 3
        self._stack.setCurrentIndex(1)
        playout.addWidget(self._stack, 1)

        self._footer = QLabel("目录与关联状态只读；图片修复仅在手动检测并确认后执行。")
        self._footer.setProperty("role", "dim")
        self._footer.setWordWrap(True)
        playout.addWidget(self._footer)
        content.addWidget(panel, 1)

        # 右栏：关联说明
        info = QFrame()
        info.setProperty("role", "card")
        info.setFixedWidth(292)
        info.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        ilay = QVBoxLayout(info)
        ilay.setContentsMargins(18, 16, 18, 16)
        ilay.setSpacing(10)
        irow = QHBoxLayout()
        irow.setSpacing(8)
        ititle = QLabel("关联说明")
        ititle.setProperty("role", "h3")
        irow.addWidget(ititle)
        irow.addStretch(1)
        irow.addWidget(make_chip("目录只读", C["green"], C["green_soft"]))
        ilay.addLayout(irow)
        isub = QLabel("Eagle 档案页只负责展示与导航，绑定和同步都在各自入口完成。")
        isub.setProperty("role", "muted")
        isub.setWordWrap(True)
        ilay.addWidget(isub)
        ilay.addSpacing(2)
        for num, step_title, desc in (
            ("1", "绑定画师", "在「画师档案」的画师详情中，把画师绑定到已有的 Eagle 文件夹。"),
            ("2", "同步复用", "爬虫同步完整作品时优先复用关联文件夹；未绑定时按分类自动创建。"),
            ("3", "手动修复", "图片破损时点击页头“检测并修复图片”；检测只读，必须经你确认后才会重新下载修复。"),
        ):
            ilay.addLayout(self._step_row(num, step_title, desc))
        ilay.addSpacing(2)
        ilay.addWidget(hline())
        ilay.addSpacing(2)
        rcap = QLabel("当前根目录")
        rcap.setProperty("role", "muted")
        ilay.addWidget(rcap)
        self._root_name_label = QLabel("画师收集器")
        self._root_name_label.setProperty("role", "h3")
        self._root_name_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        ilay.addWidget(self._root_name_label)
        self._root_id_label = QLabel("根文件夹 ID：—")
        self._root_id_label.setProperty("role", "dim")
        self._root_id_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._root_id_label.setWordWrap(True)
        ilay.addWidget(self._root_id_label)
        rnote = QLabel("仅「画师收集器」根目录及其子文件夹下的条目归本应用同步管理；根外文件夹只读展示。")
        rnote.setProperty("role", "muted")
        rnote.setWordWrap(True)
        ilay.addWidget(rnote)
        ilay.addStretch(1)
        content.addWidget(info, 0)
        root.addLayout(content, 1)

        self._apply_pill("neutral", "● 正在连接 Eagle…")

    def _stat_card(self, caption: str, glyph: str, fg: str, bg: str) -> tuple[QLabel, QFrame]:
        frame = QFrame()
        frame.setProperty("role", "card")
        frame.setMinimumHeight(84)
        frame.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        lay = QHBoxLayout(frame)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(12)
        icon = QLabel(glyph)
        icon.setAlignment(Qt.AlignCenter)
        icon.setFixedSize(38, 38)
        icon.setStyleSheet(
            "background:%s; color:%s; border-radius:10px; font-size:16px; font-weight:700;" % (bg, fg)
        )
        lay.addWidget(icon)
        v = QVBoxLayout()
        v.setSpacing(1)
        value = QLabel("—")
        value.setStyleSheet("font-size:23px; font-weight:700; color:%s;" % C["text"])
        cap = QLabel(caption)
        cap.setProperty("role", "muted")
        v.addWidget(value)
        v.addWidget(cap)
        lay.addLayout(v, 1)
        return value, frame

    def _step_row(self, num: str, title: str, desc: str) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(10)
        n = QLabel(num)
        n.setAlignment(Qt.AlignCenter)
        n.setFixedSize(24, 24)
        n.setStyleSheet(
            "background:%s; color:%s; border-radius:12px; font-size:11px; font-weight:700;"
            % (C["accent_soft"], C["accent_hover"])
        )
        row.addWidget(n, 0, Qt.AlignTop)
        v = QVBoxLayout()
        v.setSpacing(2)
        t = QLabel(title)
        t.setStyleSheet("font-size:13px; font-weight:600; color:%s;" % C["text"])
        d = QLabel(desc)
        d.setProperty("role", "muted")
        d.setWordWrap(True)
        v.addWidget(t)
        v.addWidget(d)
        row.addLayout(v, 1)
        return row

    def _make_state_view(self, title: str, subtitle: str, retry: bool = False):
        frame = QWidget()
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(20, 24, 20, 24)
        lay.setSpacing(8)
        lay.addStretch(1)
        t = QLabel(title)
        t.setProperty("role", "h2")
        t.setAlignment(Qt.AlignCenter)
        lay.addWidget(t)
        sub = QLabel(subtitle)
        sub.setProperty("role", "muted")
        sub.setAlignment(Qt.AlignCenter)
        sub.setWordWrap(True)
        lay.addWidget(sub)
        if retry:
            btn_row = QHBoxLayout()
            btn_row.addStretch(1)
            btn = make_button("重新读取", role="primary")
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda: self.refresh(force=True))
            btn_row.addWidget(btn)
            btn_row.addStretch(1)
            lay.addSpacing(4)
            lay.addLayout(btn_row)
        lay.addStretch(1)
        return frame, t, sub

    def _state_view(self, title: str, subtitle: str, loading: bool = False):
        frame = QWidget()
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(20, 24, 20, 24)
        lay.setSpacing(10)
        lay.addStretch(1)
        t = QLabel(title)
        t.setProperty("role", "h2")
        t.setAlignment(Qt.AlignCenter)
        lay.addWidget(t)
        sub = QLabel(subtitle)
        sub.setProperty("role", "muted")
        sub.setAlignment(Qt.AlignCenter)
        sub.setWordWrap(True)
        lay.addWidget(sub)
        if loading:
            bar = QProgressBar()
            bar.setRange(0, 0)
            bar.setTextVisible(False)
            bar.setFixedSize(180, 4)
            bar.setStyleSheet(
                "QProgressBar { background:%s; border:none; border-radius:2px; height:4px; }"
                "QProgressBar::chunk { background:%s; border-radius:2px; }" % (C["surface2"], C["accent"])
            )
            wrap = QHBoxLayout()
            wrap.addStretch(1)
            wrap.addWidget(bar)
            wrap.addStretch(1)
            lay.addSpacing(4)
            lay.addLayout(wrap)
        lay.addStretch(1)
        return frame

    # -- 状态与样式 ----------------------------------------------------------
    def _apply_pill(self, kind: str, text: str) -> None:
        styles = {
            "green": ("#1c2a24", "#8fd9b6", "#2b463b"),
            "amber": (C["gold_soft"], C["gold"], "#5b4a28"),
            "red": (C["red_soft"], "#ffc0c0", "#5a3237"),
            "neutral": (C["surface2"], C["muted"], C["border"]),
        }
        bg, fg, border = styles.get(kind, styles["neutral"])
        self._status_pill.setText(text)
        self._status_pill.setStyleSheet(
            "background:%s; color:%s; border:1px solid %s; border-radius:10px; "
            "padding:4px 11px; font-size:11px; font-weight:600;" % (bg, fg, border)
        )

    def _set_filter(self, key: str, rebuild: bool = True) -> None:
        if key not in ("all", "linked", "unlinked", "in_root"):
            key = "all"
        self._filter = key
        for k, btn in self._filter_buttons.items():
            active = k == key
            btn.setProperty("active", "true" if active else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        if rebuild:
            self._apply_filters(scroll_top=True)

    def _on_search(self, text: str) -> None:
        self._search = text or ""
        self._apply_filters(scroll_top=True)

    def _filter_rows(self) -> list[dict]:
        if not isinstance(self._data, dict):
            return []
        folders = self._data.get("folders") or []
        query = self._search.strip().casefold()
        out: list[dict] = []
        for folder in folders:
            if not isinstance(folder, dict):
                continue
            linked = bool(folder.get("linked_artist_id"))
            in_root = bool(folder.get("in_root"))
            if self._filter == "linked" and not linked:
                continue
            if self._filter == "unlinked" and linked:
                continue
            if self._filter == "in_root" and not in_root:
                continue
            if query:
                hay = " ".join(str(folder.get(k) or "") for k in (
                    "path", "name", "id", "linked_artist_id", "linked_artist_name", "parent_id"
                )).casefold()
                if query not in hay:
                    continue
            out.append(folder)
        return out

    def _filter_counts(self, folders: list[dict]) -> dict[str, int]:
        linked_n = sum(1 for f in folders if f.get("linked_artist_id"))
        in_root_n = sum(1 for f in folders if f.get("in_root"))
        return {"all": len(folders), "linked": linked_n, "unlinked": len(folders) - linked_n, "in_root": in_root_n}

    def _update_tabs(self, folders: list[dict]) -> None:
        counts = self._filter_counts(folders)
        labels = {"all": "全部", "linked": "已关联", "unlinked": "未关联", "in_root": "根内"}
        for key, btn in self._filter_buttons.items():
            btn.setText("%s %s" % (labels[key], fmt_count(counts.get(key, 0))))

    def _apply_filters(self, scroll_top: bool = False) -> None:
        if not isinstance(self._data, dict):
            return
        folders = [f for f in (self._data.get("folders") or []) if isinstance(f, dict)]
        rows = self._filter_rows()
        self._model.clear()
        for folder in rows:
            item = QStandardItem()
            item.setData(folder, ROLE_FOLDER)
            item.setEditable(False)
            tip = "%s\nID：%s" % (folder.get("path") or folder.get("name") or "", folder.get("id") or "—")
            if folder.get("linked_artist_id"):
                tip += "\n已关联画师：%s（%s）" % (
                    folder.get("linked_artist_name") or "", folder.get("linked_artist_id") or "")
            item.setToolTip(tip)
            self._model.appendRow(item)
        self._update_tabs(folders)

        if rows:
            self._stack.setCurrentIndex(0)
            self._view.scrollToTop()
            if scroll_top:
                self._view.scrollToTop()
        else:
            if not folders:
                if self._data.get("available") is False:
                    self._empty_title.setText("没有可展示的文件夹")
                    self._empty_sub.setText("Eagle 当前未连接，本地也暂无缓存的文件夹记录。启动 Eagle 后可点击右上角刷新。")
                else:
                    self._empty_title.setText("还没有可展示的文件夹")
                    self._empty_sub.setText("Eagle 中暂无文件夹记录；新建立目录后刷新本页即可看到。")
            else:
                self._empty_title.setText("没有符合条件的文件夹")
                if self._search.strip():
                    self._empty_sub.setText("没有匹配「%s」的路径或画师；试试更短的关键词，或切换到「全部」。" % elide(self._search.strip(), 24))
                else:
                    self._empty_sub.setText("当前筛选下没有文件夹，切换到「全部」可查看完整目录。")
            self._stack.setCurrentIndex(2)

        if len(rows) == len(folders):
            self._footer.setText("共 %s 个文件夹 · 目录与关联状态只读；图片修复需手动检测并确认。" % fmt_count(len(folders)))
        else:
            self._footer.setText("显示 %s / %s 个文件夹 · 目录与关联状态只读；图片修复需手动检测并确认。" % (
                fmt_count(len(rows)), fmt_count(len(folders))))

    def _refresh_notice(self) -> None:
        msgs: list[str] = []
        data = self._data if isinstance(self._data, dict) else None
        if data is not None:
            root_name = str(data.get("root_name") or "画师收集器")
            if data.get("available") is False:
                raw = str(data.get("message") or "").strip()
                msg = "Eagle 当前未连接" + ("：" + elide(raw, 120) if raw else "")
                msg += "。请启动 Eagle 后刷新；以下仅展示上次缓存或本地记录。"
                msgs.append(msg)
            if data.get("root_exists") is False:
                msgs.append("尚未创建「%s」根目录，抓取时会自动创建或绑定已有目录。" % root_name)
            if self._error:
                msgs.append("刷新失败：%s。当前展示上次读取的结果。" % elide(self._error, 140))
        if msgs:
            self._notice_label.setText("\n".join(msgs))
            self._notice.show()
        else:
            self._notice.hide()

    def _update_header(self) -> None:
        data = self._data if isinstance(self._data, dict) else {}
        folders = [f for f in (data.get("folders") or []) if isinstance(f, dict)]
        root_name = str(data.get("root_name") or "画师收集器")
        root_id = str(data.get("root_folder_id") or "")
        available = data.get("available", True)
        root_exists = data.get("root_exists", bool(root_id))

        self._root_name_label.setText(root_name)
        self._root_id_label.setText("根文件夹 ID：%s" % (root_id or "—"))

        if available:
            self._apply_pill("green", "● Eagle 可用")
            sub = "根目录「%s」" % root_name
            if root_id:
                sub += " · ID %s" % root_id
            sub += " · 目录只读；图片修复需手动确认" if root_exists else " · 尚未创建"
            self._subtitle.setText(sub)
            self._subtitle.setToolTip(sub)
        else:
            self._apply_pill("red", "● Eagle 未连接")
            sub = "Eagle 当前未连接 · 仅展示本地缓存或上次同步记录"
            self._subtitle.setText(sub)
            self._subtitle.setToolTip(sub)

        linked_count = data.get("linked_count")
        if linked_count is None:
            linked_count = len({str(f.get("linked_artist_id")) for f in folders if f.get("linked_artist_id")})
        root_count = sum(1 for f in folders if f.get("in_root"))
        self._stat_total.setText(str(len(folders)))
        self._stat_linked.setText(str(_int(linked_count, 0)))
        self._stat_root.setText(str(root_count))
        self._refresh_notice()

    # -- 异步加载 ------------------------------------------------------------
    def _run_async(self, fn, on_ok, on_err) -> None:
        runner = getattr(self.shell, "run_async", None)
        if callable(runner):
            runner(fn, on_ok, on_err, owner=self)
            return
        try:
            on_ok(fn())
        except Exception as exc:  # noqa: BLE001 - 通信失败在页面内可读展示
            on_err(exc)

    def refresh(self, force: bool = False) -> None:
        """读取 `/api/eagle/folders`；只读 GET，不写任何数据。"""
        if self._loading:
            return
        api = getattr(self.shell, "api", None)
        if api is None or not hasattr(api, "eagle_folders"):
            self._on_error(RuntimeError("API 客户端不可用"))
            return
        self._loading = True
        self._refresh_btn.setEnabled(False)
        self._refresh_btn.setText("读取中…")
        first_load = self._data is None
        if first_load:
            self._stack.setCurrentIndex(1)
            self._apply_pill("neutral", "● 正在连接 Eagle…")
            self._subtitle.setText("只读读取 Eagle 文件夹，不会修改任何内容。")
        self._run_async(lambda: api.eagle_folders(), self._on_ok, self._on_error)

    def on_show(self) -> None:
        if self._data is None:
            if not self._loading:
                self.refresh(force=True)
            return
        if time.monotonic() - self._loaded_at > self.CACHE_TTL:
            self.refresh(force=True)

    def _on_ok(self, payload: Any) -> None:
        self._loading = False
        self._refresh_btn.setEnabled(True)
        self._refresh_btn.setText("刷新")
        if not isinstance(payload, dict) or payload.get("ok") is False:
            msg = "接口返回格式异常"
            if isinstance(payload, dict):
                msg = str(payload.get("message") or payload.get("error") or msg)
            self._on_error(RuntimeError(msg))
            return

        folders_raw = payload.get("folders")
        folders = [f for f in folders_raw if isinstance(f, dict)] if isinstance(folders_raw, list) else []
        data = dict(payload)
        data["folders"] = folders
        data.setdefault("root_name", "画师收集器")
        data.setdefault("root_folder_id", "")
        data.setdefault("available", True)
        data.setdefault("root_exists", bool(data.get("root_folder_id")))
        if not isinstance(data.get("available"), bool):
            data["available"] = bool(data["available"])
        if not isinstance(data.get("root_exists"), bool):
            data["root_exists"] = bool(data["root_exists"])
        self._data = data
        self._loaded_at = time.monotonic()
        self._error = ""
        self._update_header()
        self._apply_filters(scroll_top=False)
        self._flush_repair_refresh()

    def _on_error(self, exc: BaseException | str) -> None:
        self._loading = False
        self._refresh_btn.setEnabled(True)
        self._refresh_btn.setText("刷新")
        msg = _error_text(exc)
        self._error = msg
        if self._data is None:
            self._apply_pill("red", "● 读取失败")
            self._subtitle.setText("无法读取 Eagle 文件夹，请确认本地服务与 Eagle 状态后重试。")
            self._error_title.setText("读取 Eagle 文件夹失败")
            self._error_sub.setText(elide(msg, 220))
            self._error_sub.setToolTip(msg)
            self._stack.setCurrentIndex(3)
            self._notice.hide()
        else:
            self._refresh_notice()
        self._flush_repair_refresh()

    # -- 图片检测与修复（检测只读；真实修复必须经用户确认）---------------------
    def _set_repair_busy(self, busy: bool, text: str = "") -> None:
        self._repair_busy = busy
        if self._repair_btn is not None:
            self._repair_btn.setEnabled(not busy)
            self._repair_btn.setText(text if busy and text else "检测并修复图片")

    def _apply_repair_panel(self, kind: str, title: str, detail: str) -> None:
        """显示页头下方的修复提示条；不改动任何数据。"""
        palette = {
            "busy": (C["surface2"], C["text"], C["border"], C["accent"]),
            "ok": (C["green_soft"], "#dff8eb", "#2d4d40", C["green"]),
            "warn": (C["gold_soft"], "#f7dfb3", "#5b4a28", C["gold"]),
            "error": (C["red_soft"], "#ffd9d9", "#5a3237", C["red"]),
        }
        bg, fg, border, dot = palette.get(kind, palette["busy"])
        self._repair_kind = kind
        self._repair_panel.setStyleSheet(
            "QFrame#eagleRepairPanel { background:%s; border:1px solid %s; border-radius:10px; }"
            % (bg, border)
        )
        self._repair_dot.setStyleSheet("background:transparent; color:%s; font-size:11px;" % dot)
        self._repair_title.setStyleSheet(
            "background:transparent; color:%s; font-size:13px; font-weight:600;" % fg
        )
        self._repair_detail.setStyleSheet("background:transparent; color:%s; font-size:12px;" % fg)
        self._repair_title.setText(title)
        self._repair_detail.setText(detail)
        self._repair_panel.show()

    @staticmethod
    def _repair_counts(payload: dict) -> dict[str, int]:
        def count(key: str) -> int:
            return max(0, _int(payload.get(key), 0))

        broken = count("broken")
        would_raw = payload.get("would_repair")
        would = max(0, _int(would_raw, 0)) if would_raw is not None else broken
        return {
            "checked": count("checked"),
            "healthy": count("healthy"),
            "broken": broken,
            "would_repair": would,
            "repaired": count("repaired"),
            "failed": count("failed"),
        }

    def _post_repair(self, dry_run: bool):
        api = getattr(self.shell, "api", None)
        poster = getattr(api, "post", None)
        if not callable(poster):
            raise RuntimeError("API 客户端不支持图片修复接口")
        timeout = REPAIR_DRY_TIMEOUT if dry_run else REPAIR_REAL_TIMEOUT
        return poster(REPAIR_PATH, {"dry_run": bool(dry_run)}, timeout=timeout)

    def _on_repair_clicked(self) -> None:
        """页头入口：先只读检测，绝不直接触发真实修复。"""
        if self._repair_busy:
            return
        api = getattr(self.shell, "api", None)
        if api is None or not callable(getattr(api, "post", None)):
            self._repair_phase = "failed"
            self._apply_repair_panel(
                "error",
                "无法检测图片",
                "API 客户端不支持图片修复接口，无法执行检测；未修改任何文件。",
            )
            return
        self._begin_repair_check()

    def _begin_repair_check(self) -> None:
        self._repair_phase = "checking"
        self._repair_result = None
        self._pending_repair_would = 0
        self._set_repair_busy(True, "正在检测…")
        self._apply_repair_panel(
            "busy",
            "正在检测图片…",
            "正在只读扫描完整作品的本地图片（约需十余秒至数十秒，数据量大或磁盘繁忙时稍久）；不会下载、覆盖或修改任何文件。",
        )
        try:
            self._run_async(
                lambda: self._post_repair(True),
                self._on_repair_dry_ok,
                self._on_repair_dry_err,
            )
        except Exception as exc:  # noqa: BLE001 - 扫描/调用失败在页面内可读展示
            self._on_repair_dry_err(exc)

    def _start_repair_real(self) -> None:
        self._repair_phase = "repairing"
        self._set_repair_busy(True, "正在修复…")
        self._apply_repair_panel(
            "busy",
            "正在重新下载并修复图片…",
            "仅重新下载检测到的破损图片并更新对应 Eagle 条目；耗时取决于图片数量与网络，请保持软件运行。完成后会自动刷新。",
        )
        try:
            self._run_async(
                lambda: self._post_repair(False),
                self._on_repair_real_ok,
                self._on_repair_real_err,
            )
        except Exception as exc:  # noqa: BLE001
            self._on_repair_real_err(exc)

    def _on_repair_dry_ok(self, payload: Any) -> None:
        if not isinstance(payload, dict):
            self._set_repair_busy(False)
            self._repair_phase = "failed"
            self._apply_repair_panel(
                "error",
                "图片检测失败",
                "服务返回了无法识别的检测结果（预期为对象）；未修改任何文件，请重启服务后重试。",
            )
            return
        self._repair_result = dict(payload)
        counts = self._repair_counts(payload)
        checked, healthy = counts["checked"], counts["healthy"]
        broken, would = counts["broken"], counts["would_repair"]
        message = str(payload.get("message") or "").strip()
        if payload.get("ok") is False:
            self._set_repair_busy(False)
            self._repair_phase = "failed"
            detail = message or "图片检测未完成，未修改任何文件；请稍后重试或查看服务日志。"
            self._apply_repair_panel("error", "图片检测失败", detail)
            return
        if broken <= 0 and would <= 0:
            self._set_repair_busy(False)
            self._repair_phase = "healthy"
            if checked:
                title = "图片检测完成：全部健康"
                detail = "共检查 %d 张图片：健康 %d 张，全部健康，无需修复。" % (checked, healthy)
            else:
                title = "图片检测完成"
                detail = "没有可检测的完整作品图片（0 张），无需修复。"
            if message:
                detail += "\n" + message
            self._apply_repair_panel("ok", title, detail)
            return

        damaged = max(broken, would)
        unrepairable = max(0, damaged - would)
        self._pending_repair_would = would
        detail = "共检查 %d 张：健康 %d 张，%d 张可重新下载修复，%d 张暂时无法自动修复。" % (
            checked,
            healthy,
            would,
            unrepairable,
        )
        if message:
            detail += "\n" + message
        self._repair_phase = "confirm"
        self._set_repair_busy(True, "等待确认…")
        self._apply_repair_panel("warn", "发现 %d 张破损图片" % damaged, detail)
        confirm_error = ""
        try:
            accepted = bool(
                self._confirm_repair(checked, healthy, damaged, would, unrepairable)
            )
        except Exception as exc:  # noqa: BLE001 - 对话框异常时安全取消，绝不自动修复
            accepted = False
            confirm_error = _error_text(exc)
        if accepted:
            self._start_repair_real()
            return
        self._repair_phase = "cancelled"
        self._set_repair_busy(False)
        if confirm_error:
            detail += "\n确认窗口未能打开（%s），未执行修复。" % confirm_error
        else:
            detail += "\n已取消修复，未下载或修改任何图片；需要时可重新点击“检测并修复图片”。"
        self._apply_repair_panel("warn", "发现 %d 张破损图片" % damaged, detail)

    def _on_repair_dry_err(self, exc: BaseException | str) -> None:
        self._set_repair_busy(False)
        self._repair_phase = "failed"
        payload = getattr(exc, "payload", None)
        if isinstance(payload, dict):
            self._repair_result = dict(payload)
        detail = _repair_error_text(exc, dry_run=True)
        pmsg = ""
        if isinstance(payload, dict):
            pmsg = str(payload.get("message") or payload.get("error") or "").strip()
        if pmsg and pmsg not in detail:
            detail += "\n" + pmsg
        self._apply_repair_panel("error", "图片检测失败", detail)

    def _on_repair_real_ok(self, payload: Any) -> None:
        if not isinstance(payload, dict):
            self._on_repair_real_err(RuntimeError("服务返回了无法识别的修复结果"))
            return
        self._repair_result = dict(payload)
        counts = self._repair_counts(payload)
        checked, healthy = counts["checked"], counts["healthy"]
        repaired, failed = counts["repaired"], counts["failed"]
        message = str(payload.get("message") or "").strip()
        self._set_repair_busy(False)
        detail = "本次检查 %d 张：健康 %d 张，已修复 %d 张，失败 %d 张。" % (
            checked,
            healthy,
            repaired,
            failed,
        )
        if payload.get("ok") is False or failed > 0:
            self._repair_phase = "partial" if repaired > 0 else "failed"
            if repaired > 0:
                title = "图片修复部分完成（%d 张失败）" % failed
            elif payload.get("ok") is False and checked and failed == 0:
                title = "图片修复未完成"
            else:
                title = "图片修复失败"
            if message:
                detail += "\n" + message
            elif payload.get("ok") is False and failed == 0:
                detail += "\n服务未返回具体失败原因；请稍后重新检测，或查看服务日志。"
            self._apply_repair_panel("error", title, detail)
        elif self._pending_repair_would > 0 and repaired <= 0:
            self._repair_phase = "warning"
            detail += "\n检测到 %d 张可修复图片，但本次返回已修复 0 张；请稍后重新检测或查看服务日志。" % self._pending_repair_would
            if message:
                detail += "\n" + message
            self._apply_repair_panel("warn", "图片修复未生效", detail)
        else:
            self._repair_phase = "repaired"
            if not checked:
                detail = "没有可检测的完整作品图片（0 张），未修改任何文件。"
            if message:
                detail += "\n" + message
            self._apply_repair_panel("ok", "图片修复完成", detail)
        self._schedule_refresh_after_repair()

    def _on_repair_real_err(self, exc: BaseException | str) -> None:
        payload = getattr(exc, "payload", None)
        # ApiClient 对 HTTP 200 + ok=false 会抛带 payload 的 ApiError；若带修复计数，
        # 仍按“部分失败/全部失败”的真实结果展示，而不是笼统报错。
        if isinstance(payload, dict) and any(
            k in payload for k in ("checked", "healthy", "broken", "repaired", "failed")
        ):
            self._on_repair_real_ok(payload)
            return
        self._set_repair_busy(False)
        self._repair_phase = "failed"
        if isinstance(payload, dict):
            self._repair_result = dict(payload)
        detail = _repair_error_text(exc, dry_run=False)
        pmsg = ""
        if isinstance(payload, dict):
            pmsg = str(payload.get("message") or payload.get("error") or "").strip()
        if pmsg and pmsg not in detail:
            detail += "\n" + pmsg
        self._apply_repair_panel("error", "图片修复失败", detail)
        self._schedule_refresh_after_repair()

    def _confirm_repair(
        self,
        checked: int,
        healthy: int,
        broken: int,
        would_repair: int,
        unrepairable: int,
    ) -> bool:
        """真实修复前的显式确认；默认按钮为“暂不修复”。"""
        damaged = max(0, int(broken), int(would_repair))
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("修复破损图片")
        box.setText("发现 %d 张破损图片" % damaged)
        lines = [
            "共检查 %d 张：健康 %d 张，%d 张可重新下载修复，%d 张暂时无法自动修复。"
            % (int(checked), int(healthy), int(would_repair), int(unrepairable))
        ]
        message = ""
        if self._repair_result:
            message = str(self._repair_result.get("message") or "").strip()
        if message:
            lines.append(message)
        lines.append(
            "继续修复会重新下载破损图片、覆盖对应本地文件，并更新受影响的 Eagle 条目。"
            "耗时取决于图片数量与网络，期间请保持软件运行。"
        )
        box.setInformativeText("\n\n".join(lines))
        yes_btn = box.addButton("立即修复", QMessageBox.AcceptRole)
        no_btn = box.addButton("暂不修复", QMessageBox.RejectRole)
        box.setDefaultButton(no_btn)
        box.setEscapeButton(no_btn)
        box.exec_()
        return box.clickedButton() is yes_btn

    def _schedule_refresh_after_repair(self) -> None:
        if self._loading:
            self._repair_after_refresh = True
            return
        self._repair_after_refresh = False
        # 结果提示条独立于列表，刷新不会清掉修复结果；让目录/条目计数保持最新。
        self.refresh(force=True)

    def _flush_repair_refresh(self) -> None:
        if self._repair_after_refresh and not self._loading:
            self._repair_after_refresh = False
            self.refresh(force=True)

    # -- 导航 ----------------------------------------------------------------
    def _open_artist(self, artist_id: str) -> None:
        aid = str(artist_id or "").strip()
        if not aid:
            return
        show = getattr(self.shell, "show_artist", None)
        if callable(show):
            show(aid)
        else:
            try:
                self.shell.toast("画师详情入口不可用。", "error")
            except Exception:  # noqa: BLE001
                pass

    def _on_double_clicked(self, index) -> None:
        folder = index.data(ROLE_FOLDER) if index.isValid() else None
        if isinstance(folder, dict) and _folder_is_linked(folder):
            self._open_artist(str(folder.get("linked_artist_id") or ""))


__all__ = ["EaglePage", "EagleRowDelegate", "EagleFolderView", "ROLE_FOLDER"]
