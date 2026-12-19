"""画师档案页左侧栏：全部/收藏/置顶/未分类 + 收藏夹树。

纯原生 Qt 绘制；支持点击筛选、折叠、重命名/新建回调，以及从画师网格拖入
收藏夹（MIME ``application/x-artist-id``）完成移动。所有计数基于传入的
画师列表在本地计算，避免网络往返。
"""
from __future__ import annotations

from typing import Iterable

from PyQt5.QtCore import QPoint, QRect, QRectF, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PyQt5.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QScrollArea,
    QSizePolicy, QVBoxLayout, QWidget,
)

from ..theme import C, app_font, elide
from .common import fmt_count, hline

MIME_ARTIST = "application/x-artist-id"
ROW_HEIGHT = 33
MAX_FOLDER_DEPTH = 3  # 收藏夹最多 3 级：UI 深度 0/1/2 可新建子文件夹，深度 3 不可再建

# 筛选 key 常量
KIND_ALL = "all"
KIND_FAVORITE = "favorite"
KIND_PINNED = "pinned"
KIND_UNCLASSIFIED = "unclassified"
KIND_FOLDER = "folder"


def _draw_heart(p: QPainter, cx: float, cy: float, color: QColor, filled: bool = True) -> None:
    path = QPainterPath()
    path.moveTo(cx, cy + 4.4)
    path.cubicTo(cx - 7.6, cy - 0.8, cx - 5.4, cy - 6.0, cx - 1.9, cy - 4.2)
    path.cubicTo(cx - 0.8, cy - 3.6, cx - 0.2, cy - 2.6, cx, cy - 1.8)
    path.cubicTo(cx + 0.2, cy - 2.6, cx + 0.8, cy - 3.6, cx + 1.9, cy - 4.2)
    path.cubicTo(cx + 5.4, cy - 6.0, cx + 7.6, cy - 0.8, cx, cy + 4.4)
    p.setPen(QPen(color, 1.25) if not filled else Qt.NoPen)
    p.setBrush(color if filled else Qt.NoBrush)
    p.drawPath(path)


def _draw_pin(p: QPainter, cx: float, cy: float, color: QColor, filled: bool = True) -> None:
    path = QPainterPath()
    path.moveTo(cx - 3.2, cy - 5.6)
    path.lineTo(cx + 3.2, cy - 5.6)
    path.lineTo(cx + 2.0, cy - 1.2)
    path.lineTo(cx + 4.6, cy + 1.1)
    path.lineTo(cx + 1.0, cy + 1.1)
    path.lineTo(cx + 0.5, cy + 5.6)
    path.lineTo(cx - 0.5, cy + 5.6)
    path.lineTo(cx - 1.0, cy + 1.1)
    path.lineTo(cx - 4.6, cy + 1.1)
    path.lineTo(cx - 2.0, cy - 1.2)
    path.closeSubpath()
    p.setPen(QPen(color, 1.2) if not filled else Qt.NoPen)
    p.setBrush(color if filled else Qt.NoBrush)
    p.drawPath(path)


def _draw_filter_icon(p: QPainter, kind: str, r: QRectF, color: QColor) -> None:
    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)
    cx, cy = r.center().x(), r.center().y()
    if kind == KIND_ALL:
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        s = 4.1
        for dx in (-1, 1):
            for dy in (-1, 1):
                p.drawRoundedRect(QRectF(cx + dx * 6 - s / 2 - (0 if dx < 0 else 0), cy + dy * 6 - s / 2 - (0 if dy < 0 else 0), s, s), 1.2, 1.2)
    elif kind == KIND_FAVORITE:
        _draw_heart(p, cx, cy, color, filled=True)
    elif kind == KIND_PINNED:
        _draw_pin(p, cx, cy, color, filled=True)
    elif kind == KIND_UNCLASSIFIED:
        pen = QPen(color, 1.3)
        pen.setStyle(Qt.DashLine)
        pen.setDashPattern([2.2, 2.0])
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QRectF(cx - 5.3, cy - 5.3, 10.6, 10.6))
    else:
        pen = QPen(color, 1.35)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(cx - 6.2, cy - 4.6, 12.4, 9.6), 1.6, 1.6)
        p.drawLine(int(cx - 6), int(cy - 1.8), int(cx + 6), int(cy - 1.8))
        p.setBrush(color)
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(QRectF(cx - 4.4, cy - 5.6, 5.6, 2.4), 1.0, 1.0)
    p.restore()


class FolderRow(QFrame):
    """单行：特殊筛选或收藏夹。自绘，支持悬停/选中/拖入高亮/折叠/右键。"""

    clicked = pyqtSignal(str, str, str)          # kind, folder_id, label
    dropped = pyqtSignal(str, str)               # artist_id, folder_id
    toggleRequested = pyqtSignal(str)             # folder_id
    renameRequested = pyqtSignal(str)             # folder_id
    addChildRequested = pyqtSignal(str)           # parent folder_id

    def __init__(self, kind, label, folder_id="", count=0, depth=0, has_children=False,
                 expanded=True, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.key = (kind, folder_id if kind == KIND_FOLDER else "")
        self.label = label
        self.folder_id = folder_id
        self.count = int(count or 0)
        self.depth = int(depth or 0)
        self.has_children = bool(has_children)
        self.expanded = bool(expanded)
        self._selected = False
        self._hover = False
        self._drop_hover = False
        self.setFixedHeight(ROW_HEIGHT)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setMouseTracking(True)
        self._drop_target = kind in (KIND_FOLDER, KIND_UNCLASSIFIED)
        self.setAcceptDrops(self._drop_target)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.setCursor(Qt.PointingHandCursor)
        self.customContextMenuRequested.connect(self._on_context_menu)
        # 显眼的「＋」按钮：前两级文件夹可继续新建下一级；已到最深第 3 级
        # （UI depth=2，后端 depth=3）不可再建，和后端 MAX_DEPTH=3 保持一致。
        self._can_add_child = bool(kind == KIND_FOLDER and self.depth < MAX_FOLDER_DEPTH - 1)
        self.add_child_btn = None
        if self._can_add_child:
            btn = QPushButton("＋", self)
            btn.setObjectName("railChildAddBtn")
            btn.setProperty("folderId", folder_id)
            btn.setAccessibleName(f"在「{label}」下新建子文件夹")
            btn.setToolTip(f"在「{label}」下新建子文件夹（最多 {MAX_FOLDER_DEPTH} 级）")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFixedSize(22, 22)
            btn.setFocusPolicy(Qt.TabFocus)
            btn.setStyleSheet(
                f"""
                QPushButton#railChildAddBtn {{
                    background: transparent; border: 1px solid transparent; border-radius: 5px;
                    color: #7f8b9c; font-size: 14px; font-weight: 600; padding: 0 0 2px 0;
                }}
                QPushButton#railChildAddBtn:hover {{
                    background: {C['accent_soft']}; color: #dbe9ff; border-color: {C['accent_line']};
                }}
                QPushButton#railChildAddBtn:pressed {{ background: #263e5f; color: #ffffff; }}
                """
            )
            btn.clicked.connect(lambda _checked=False, fid=self.folder_id: self.addChildRequested.emit(fid))
            btn.show()
            self.add_child_btn = btn
            self._add_child_btn = btn
        tip = {"all": "显示全部画师", "favorite": "只看收藏的画师", "pinned": "只看置顶的画师",
               "unclassified": "未归入任何收藏夹的画师（可拖入）"}.get(kind)
        if kind == KIND_FOLDER:
            tip = f"收藏夹：{label}（单击筛选，双击重命名，可拖入画师）"
            if self._can_add_child:
                tip += "；点右侧 ＋ 新建子文件夹"
            else:
                tip += "；已到 3 级上限，不能继续新建子文件夹"
        if tip:
            self.setToolTip(tip)

    # -- child add button ---------------------------------------------------
    def _add_btn_geom(self) -> QRect:
        btn = getattr(self, "add_child_btn", None)
        if btn is None:
            return QRect()
        return QRect(self.width() - 7 - btn.width(), (self.height() - btn.height()) // 2,
                     btn.width(), btn.height())

    def resizeEvent(self, ev):
        self._position_add_button()
        super().resizeEvent(ev)

    def showEvent(self, ev):
        self._position_add_button()
        super().showEvent(ev)

    def _position_add_button(self):
        btn = getattr(self, "add_child_btn", None)
        if btn is None:
            return
        g = self._add_btn_geom()
        if g.isValid():
            btn.move(g.topLeft())
            btn.raise_()

    def _chevron_rect(self) -> QRect:
        x = 8 + self.depth * 15
        return QRect(x, (self.height() - 16) // 2, 16, 16)

    def _icon_rect(self) -> QRectF:
        x = 8 + self.depth * 15 + (16 if self.has_children else 0)
        return QRectF(x + 1, (self.height() - 15) / 2, 15, 15)

    def set_selected(self, value: bool) -> None:
        if self._selected != bool(value):
            self._selected = bool(value)
            self.update()

    def _on_context_menu(self, pos: QPoint):
        if self.kind != KIND_FOLDER:
            return
        menu = QMenu(self)
        act_rename = menu.addAction("重命名")
        act_child = menu.addAction("新建子文件夹")
        act_child.setEnabled(bool(self._can_add_child))
        if not self._can_add_child:
            act_child.setToolTip("收藏夹最多 3 级，当前文件夹不能再新建子文件夹")
        chosen = menu.exec_(self.mapToGlobal(pos))
        if chosen is act_rename:
            self.renameRequested.emit(self.folder_id)
        elif chosen is act_child and self._can_add_child:
            self.addChildRequested.emit(self.folder_id)

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            if self.has_children and self._chevron_rect().contains(ev.pos()):
                self.toggleRequested.emit(self.folder_id)
                ev.accept()
                return
            self.clicked.emit(self.kind, self.folder_id if self.kind == KIND_FOLDER else "", self.label)
            ev.accept()
            return
        super().mouseReleaseEvent(ev)

    def mouseDoubleClickEvent(self, ev):
        if ev.button() == Qt.LeftButton and self.kind == KIND_FOLDER:
            self.renameRequested.emit(self.folder_id)
            ev.accept()
            return
        super().mouseDoubleClickEvent(ev)

    def enterEvent(self, ev):
        self._hover = True
        self.update()
        super().enterEvent(ev)

    def leaveEvent(self, ev):
        self._hover = False
        self.update()
        super().leaveEvent(ev)

    # -- drag & drop (from artist grid) -------------------------------------
    def _mime_artist(self, mime) -> str:
        if mime is None or not mime.hasFormat(MIME_ARTIST):
            return ""
        try:
            return bytes(mime.data(MIME_ARTIST)).decode("utf-8", "replace")
        except Exception:
            return ""

    def dragEnterEvent(self, ev):
        if self._drop_target and self._mime_artist(ev.mimeData()):
            self._drop_hover = True
            self.update()
            ev.acceptProposedAction()
        else:
            ev.ignore()

    def dragMoveEvent(self, ev):
        if self._drop_target and self._mime_artist(ev.mimeData()):
            ev.acceptProposedAction()
        else:
            ev.ignore()

    def dragLeaveEvent(self, ev):
        self._drop_hover = False
        self.update()
        super().dragLeaveEvent(ev)

    def dropEvent(self, ev):
        self._drop_hover = False
        self.update()
        artist_id = self._mime_artist(ev.mimeData())
        if not artist_id or not self._drop_target:
            ev.ignore()
            return
        target_folder = self.folder_id if self.kind == KIND_FOLDER else ""
        self.dropped.emit(artist_id, target_folder)
        ev.acceptProposedAction()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if self._selected:
            bg, border = QColor(C["accent_soft"]), QColor(C["accent_line"])
        elif self._drop_hover:
            bg = QColor(C["accent"]); bg.setAlpha(46)
            border = QColor(C["accent"])
        elif self._hover:
            bg, border = QColor(C["card_hover"]), QColor(C["card_hover"])
        else:
            bg, border = QColor(0, 0, 0, 0), QColor(0, 0, 0, 0)
        p.setPen(QPen(border, 1.0))
        p.setBrush(bg)
        p.drawRoundedRect(r, 8, 8)

        if self.has_children:
            cr = self._chevron_rect()
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(C["muted"] if not self._selected else C["text"]))
            cx, cy = cr.center().x() + 0.5, cr.center().y() + 0.5
            poly = QPolygonF()
            if self.expanded:
                poly.append(QRectF(cx - 4.2, cy - 2.0, 8.4, 4.6).topLeft())
                poly.append(QRectF(cx + 4.2, cy - 2.0, 0.1, 4.6).topLeft())
                poly.append(QRectF(cx, cy + 3.0, 0.1, 0.1).topLeft())
            else:
                poly.append(QRectF(cx - 1.8, cy - 4.4, 4.2, 8.8).topLeft())
                poly.append(QRectF(cx + 3.0, cy, 0.1, 0.1).topLeft())
                poly.append(QRectF(cx - 1.8, cy + 4.4, 4.2, 0.1).topLeft())
            # 更稳定的三角形（避免上面多边形的浮点细节）
            poly = QPolygonF()
            if self.expanded:
                poly << QPoint(int(cx - 4), int(cy - 2)) << QPoint(int(cx + 4), int(cy - 2)) << QPoint(int(cx), int(cy + 3))
            else:
                poly << QPoint(int(cx - 2), int(cy - 4)) << QPoint(int(cx + 3), int(cy)) << QPoint(int(cx - 2), int(cy + 4))
            p.drawPolygon(poly)

        ir = self._icon_rect()
        if self._selected:
            icon_color = QColor("#a8c8ff")
        elif self.kind == KIND_FAVORITE:
            icon_color = QColor(C["red"])
        elif self.kind == KIND_PINNED:
            icon_color = QColor(C["gold"])
        else:
            icon_color = QColor(C["muted"])
        _draw_filter_icon(p, self.kind, ir, icon_color)

        count_text = fmt_count(self.count)
        count_font = app_font(8.6, QFont.Normal)
        p.setFont(count_font)
        fm_c = p.fontMetrics()
        cw = fm_c.horizontalAdvance(count_text)
        add_w = 0
        if getattr(self, "_can_add_child", False) and getattr(self, "add_child_btn", None) is not None:
            add_w = self.add_child_btn.width() + 6
        count_x = self.width() - 10 - add_w - cw
        p.setPen(QColor("#b9c6dd" if self._selected else C["dim"]))
        p.drawText(QRect(count_x, 0, cw + 2, self.height()), Qt.AlignVCenter | Qt.AlignRight, count_text)

        text_x = int(ir.right()) + 8
        text_w = max(10, count_x - 8 - text_x)
        font = app_font(9.5, QFont.DemiBold if self._selected or self.kind == KIND_ALL else QFont.Normal)
        p.setFont(font)
        fm = p.fontMetrics()
        txt = fm.elidedText(self.label, Qt.ElideRight, text_w)
        p.setPen(QColor(C["text"] if self._selected else (C["text2"] if self._hover else C["muted"])))
        p.drawText(QRect(text_x, 0, text_w, self.height()), Qt.AlignVCenter | Qt.AlignLeft, txt)
        p.end()


class FolderRail(QFrame):
    """左栏容器：滚动区 + 行管理。"""

    filterChanged = pyqtSignal(str, str, str)      # kind, folder_id, label
    artistDropped = pyqtSignal(str, str)            # artist_id, folder_id
    renameRequested = pyqtSignal(str)               # folder_id
    addFolderRequested = pyqtSignal(str)            # parent_id ("" = 根)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("folderRail")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedWidth(252)
        self.setStyleSheet(
            f"""
            QFrame#folderRail {{ background:{C['rail']}; border:1px solid {C['border_soft']}; border-radius:12px; }}
            QLabel#railTitle {{ color:{C['text']}; font-size:14px; font-weight:700; background:transparent; }}
            QLabel#railSection {{ color:{C['dim']}; font-size:11px; font-weight:600; background:transparent; }}
            QLabel#railHint {{ color:{C['dim']}; font-size:10px; background:transparent; }}
            QLabel#railWarn {{ color:{C['gold']}; font-size:11px; background:transparent; }}
            QPushButton#railAddBtn {{ background:transparent; border:1px solid {C['border']}; border-radius:7px;
                color:{C['text2']}; font-size:15px; font-weight:600; padding:1px 7px 3px 7px; min-width:0; }}
            QPushButton#railAddBtn:hover {{ background:{C['card_hover']}; color:{C['text']}; border-color:#3a414b; }}
            QPushButton#railAddBtn:pressed {{ background:{C['card']}; }}
            QScrollArea#railScroll {{ background:transparent; border:none; }}
            QScrollArea#railScroll > QWidget > QWidget {{ background:transparent; }}
            """
        )
        self._artists: list[dict] = []
        self._folders_payload: dict | None = None
        self._folders_available = True
        self._folders_warning = ""
        self._selected_kind = KIND_ALL
        self._selected_folder = ""
        self._collapsed: set[str] = set()
        self._rows: list[FolderRow] = []
        self._tree: list[dict] = []
        self._flat: list[dict] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 12, 10, 10)
        root.setSpacing(6)

        head = QHBoxLayout()
        head.setContentsMargins(4, 0, 2, 0)
        head.setSpacing(6)
        self._title = QLabel("浏览")
        self._title.setObjectName("railTitle")
        head.addWidget(self._title)
        head.addStretch(1)
        self._add_btn = QPushButton("＋")
        self._add_btn.setObjectName("railAddBtn")
        self._add_btn.setAccessibleName("新建收藏夹")
        self._add_btn.setToolTip("新建根级收藏夹；子文件夹请点对应文件夹行右侧的 ＋")
        self._add_btn.setCursor(Qt.PointingHandCursor)
        self._add_btn.setFixedHeight(26)
        self._add_btn.clicked.connect(lambda: self.addFolderRequested.emit(""))
        head.addWidget(self._add_btn)
        root.addLayout(head)

        self._scroll = QScrollArea()
        self._scroll.setObjectName("railScroll")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self._scroll.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._host = QWidget()
        self._host.setStyleSheet("background: transparent;")
        self._rows_layout = QVBoxLayout(self._host)
        self._rows_layout.setContentsMargins(0, 0, 0, 0)
        self._rows_layout.setSpacing(2)
        self._scroll.setWidget(self._host)
        root.addWidget(self._scroll, 1)

        self._hint = QLabel("把画师卡片拖入收藏夹即可移动；点文件夹行右侧 ＋ 可新建子文件夹")
        self._hint.setObjectName("railHint")
        self._hint.setWordWrap(True)
        self._hint.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        root.addWidget(self._hint)

        self._rebuild()

    # -- public API ----------------------------------------------------------
    def selected(self) -> tuple[str, str]:
        return self._selected_kind, self._selected_folder

    def folders_available(self) -> bool:
        return self._folders_available

    def set_data(self, artists: Iterable[dict], folders_payload: dict | None,
                 folders_available: bool = True, warning: str = "", selected: tuple[str, str] | None = None) -> None:
        self._artists = list(artists or [])
        self._folders_payload = folders_payload or None
        self._folders_available = bool(folders_available) and folders_payload is not None
        self._folders_warning = str(warning or "")
        if selected is not None:
            self._selected_kind, self._selected_folder = selected[0], selected[1] or ""
        self._tree = list((folders_payload or {}).get("tree") or [])
        self._flat = []
        self._walk_flat(self._tree, 0)
        # 选中的文件夹被删掉时回到全部
        if self._selected_kind == KIND_FOLDER and self._selected_folder not in {f.get("id") for f in self._flat}:
            self._selected_kind, self._selected_folder = KIND_ALL, ""
        self._rebuild()

    def select(self, kind: str, folder_id: str = "", emit: bool = True):
        folder_id = folder_id if kind == KIND_FOLDER else ""
        self._selected_kind, self._selected_folder = kind, folder_id
        for row in self._rows:
            row.set_selected(row.key == (kind, folder_id))
        if emit:
            label = self.label_for(kind, folder_id)
            self.filterChanged.emit(kind, folder_id, label)

    def label_for(self, kind: str, folder_id: str = "") -> str:
        if kind == KIND_FOLDER:
            node = next((f for f in self._flat if f.get("id") == folder_id), None)
            return str((node or {}).get("name") or "收藏夹")
        return {KIND_ALL: "全部画师", KIND_FAVORITE: "收藏", KIND_PINNED: "置顶",
                KIND_UNCLASSIFIED: "未分类"}.get(kind, "全部画师")

    # -- tree helpers --------------------------------------------------------
    def _walk_flat(self, nodes, depth):
        for node in nodes or []:
            if not isinstance(node, dict):
                continue
            item = dict(node)
            item["_depth"] = depth
            self._flat.append(item)
            children = node.get("children") or []
            if children:
                self._walk_flat(children, depth + 1)

    def _subtree_ids(self, node: dict) -> set[str]:
        ids: set[str] = set()
        stack = [node]
        while stack:
            cur = stack.pop()
            if not isinstance(cur, dict):
                continue
            fid = cur.get("id")
            if fid:
                ids.add(str(fid))
            stack.extend(cur.get("children") or [])
        return ids

    def _folder_count(self, node: dict) -> int:
        ids = self._subtree_ids(node)
        return sum(1 for a in self._artists if str(a.get("folder_id") or "") in ids)

    # -- rebuild -------------------------------------------------------------
    def _clear(self):
        while self._rows_layout.count():
            item = self._rows_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self._rows = []

    def _add_row(self, row: FolderRow, selected=None):
        row.clicked.connect(self._on_row_clicked)
        row.dropped.connect(self._on_row_dropped)
        row.toggleRequested.connect(self._on_toggle)
        row.renameRequested.connect(self.renameRequested.emit)
        row.addChildRequested.connect(self.addFolderRequested.emit)
        if selected is not None:
            row.set_selected(row.key == selected)
        self._rows_layout.addWidget(row)
        self._rows.append(row)

    def _add_section(self, text: str):
        lab = QLabel(text)
        lab.setObjectName("railSection")
        lab.setContentsMargins(8, 10, 8, 3)
        self._rows_layout.addWidget(lab)

    def _add_note(self, text: str, object_name="railHint"):
        lab = QLabel(text)
        lab.setObjectName(object_name)
        lab.setWordWrap(True)
        lab.setContentsMargins(8, 6, 8, 6)
        self._rows_layout.addWidget(lab)

    def _rebuild(self):
        self._clear()
        sel = (self._selected_kind, self._selected_folder)
        artists = self._artists
        n_all = len(artists)
        n_fav = sum(1 for a in artists if a.get("is_favorite"))
        n_pin = sum(1 for a in artists if a.get("is_pinned"))
        n_un = sum(1 for a in artists if not str(a.get("folder_id") or "").strip())

        self._add_section("全部")
        self._add_row(FolderRow(KIND_ALL, "全部画师", count=n_all), sel)
        self._add_row(FolderRow(KIND_FAVORITE, "收藏", count=n_fav), sel)
        self._add_row(FolderRow(KIND_PINNED, "置顶", count=n_pin), sel)
        self._add_row(FolderRow(KIND_UNCLASSIFIED, "未分类", count=n_un), sel)

        self._add_section("收藏夹" + (f" · {len(self._flat)}" if self._folders_available else ""))
        if not self._folders_available:
            msg = "收藏夹树暂不可用。"
            if self._folders_warning:
                msg += "\n" + self._folders_warning
            msg += "\n收藏/置顶不受影响；重启软件后可用。"
            self._add_note(msg, "railWarn")
        elif not self._tree:
            self._add_note("还没有收藏夹，点右上角 ＋ 新建。")
        else:
            def walk(nodes, depth):
                for node in nodes or []:
                    if not isinstance(node, dict):
                        continue
                    fid = str(node.get("id") or "")
                    children = node.get("children") or []
                    expanded = fid not in self._collapsed
                    row = FolderRow(KIND_FOLDER, str(node.get("name") or "未命名"), folder_id=fid,
                                    count=self._folder_count(node), depth=depth,
                                    has_children=bool(children), expanded=expanded)
                    self._add_row(row, sel)
                    if children and expanded:
                        walk(children, depth + 1)
            walk(self._tree, 0)
        self._rows_layout.addStretch(1)
        self._hint.setVisible(self._folders_available and bool(self._tree))
        # 让旧行尽快销毁
        for row in self._rows:
            row.show()

    # -- row events ----------------------------------------------------------
    def _on_row_clicked(self, kind: str, folder_id: str, label: str):
        self.select(kind, folder_id, emit=True)

    def _on_row_dropped(self, artist_id: str, folder_id: str):
        self.artistDropped.emit(artist_id, folder_id)

    def _on_toggle(self, folder_id: str):
        if folder_id in self._collapsed:
            self._collapsed.discard(folder_id)
        else:
            self._collapsed.add(folder_id)
        self._rebuild()

    def set_warning(self, warning: str) -> None:
        self._folders_warning = warning
        self._rebuild()


__all__ = ["FolderRail", "FolderRow", "MIME_ARTIST", "KIND_ALL", "KIND_FAVORITE", "KIND_PINNED",
           "KIND_UNCLASSIFIED", "KIND_FOLDER", "MAX_FOLDER_DEPTH"]
