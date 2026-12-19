"""画师档案页左侧栏：全部/收藏/置顶/未分类 + 收藏夹树。

纯原生 Qt 绘制；支持点击筛选、折叠、重命名/新建回调，以及从画师网格拖入
收藏夹（MIME ``application/x-artist-id``）完成移动。所有计数基于传入的
画师列表在本地计算，避免网络往返。
"""
from __future__ import annotations

import json
import math
from typing import Iterable

from PyQt5.QtCore import QEvent, QMimeData, QPoint, QPointF, QRect, QRectF, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import (
    QColor, QDrag, QFont, QFontMetrics, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF,
)
from PyQt5.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton, QScrollArea,
    QSizePolicy, QVBoxLayout, QWidget,
)

from ..theme import C, app_font, elide
from .common import fmt_count, hline

MIME_ARTIST = "application/x-artist-id"
MIME_ARTISTS = "application/x-artist-ids"  # 多选拖动：JSON 字符串数组（画师 id）
MIME_FOLDER = "application/x-folder-id"
ROW_HEIGHT = 33
ROW_INDENT = 18  # 每一级收藏夹的横向缩进（像素）；1/2/3 级逐级递增，配合竖向导引线
MAX_FOLDER_DEPTH = 3  # 收藏夹最多 3 级：UI 深度 0/1/2 可新建子文件夹，深度 3 不可再建

# 筛选 key 常量
KIND_ALL = "all"
KIND_FAVORITE = "favorite"
KIND_PINNED = "pinned"
KIND_MASTER = "master"
KIND_UNCLASSIFIED = "unclassified"
KIND_FOLDER = "folder"

# 内置根文件夹由软件初始化，禁止在界面删除；自定义根与子文件夹可以删除
# （后端删除子文件夹时会把其中的画师迁移到父文件夹；删除自定义根则归入未分类）。
BUILTIN_ROOT_IDS = frozenset({
    "f_root_artist",
    "f_root_outfit",
    "f_root_coser",
    "f_root_news",
})

# 目录颜色（task-54）：键名/色值与后端 folders color 白名单一致。
FOLDER_COLOR_OPTIONS = [
    ("red", "红色", "#ef6b6b"),
    ("orange", "橙色", "#f59e5b"),
    ("yellow", "黄色", "#f2c94c"),
    ("green", "绿色", "#5fd39a"),
    ("blue", "蓝色", "#5aa9ff"),
    ("purple", "紫色", "#b18cff"),
    ("pink", "粉色", "#f28cc4"),
    ("gray", "灰色", "#9aa4b2"),
]
FOLDER_COLOR_MAP = {key: (label, hexv) for key, label, hexv in FOLDER_COLOR_OPTIONS}
FOLDER_COLOR_LABELS = {key: label for key, label, _hexv in FOLDER_COLOR_OPTIONS}


def _folder_color_icon(hexv: str, size: int = 14, checked: bool = False) -> QIcon:
    """右键调色板里的彩色圆点；当前色带一圈亮边，文字仍有 ✓ 作为冗余标识。"""
    pm = QPixmap(size + 4, size + 4)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    if checked:
        p.setPen(QPen(QColor("#dbe9ff"), 1.4))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QRectF(0.9, 0.9, size + 2.2, size + 2.2))
    p.setPen(QPen(QColor(255, 255, 255, 70), 1.0))
    p.setBrush(QColor(hexv))
    p.drawEllipse(QRectF(2.5, 2.5, size - 1, size - 1))
    p.end()
    return QIcon(pm)


def _norm_name(value) -> str:
    return str(value or "").strip().casefold()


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
    elif kind == KIND_MASTER:
        # 「大师评级」：实心五角星，与收藏（心）/置顶（图钉）同一视觉重量。
        pts = []
        for i in range(10):
            ang = -math.pi / 2 + i * math.pi / 5
            rad = 5.9 if i % 2 == 0 else 2.55
            pts.append(QPointF(cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawPolygon(QPolygonF(pts))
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


class InlineRenameEdit(QLineEdit):
    """收藏夹行内重命名输入框：Enter/失焦提交，Esc 取消，不弹新窗口。"""

    committed = pyqtSignal(str)
    cancelled = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._finished = True
        self.setObjectName("railRenameEdit")
        self.setAccessibleName("重命名收藏夹")
        self.setMaxLength(30)
        self.setFrame(False)
        self.setClearButtonEnabled(False)
        self.setStyleSheet(
            f"""
            QLineEdit#railRenameEdit {{
                background: #1b2028; border: 1px solid {C['accent_line']}; border-radius: 6px;
                color: {C['text']}; font-size: 13px; padding: 1px 6px;
                selection-background-color: {C['accent']}; selection-color: #ffffff;
            }}
            """
        )
        self.hide()

    def begin(self, text: str) -> None:
        self._finished = False
        self.setText(str(text or ""))
        self.show()
        self.raise_()
        self.setFocus(Qt.MouseFocusReason)
        self.selectAll()

    def is_active(self) -> bool:
        return not self._finished

    def _finish(self, accept: bool) -> None:
        if self._finished:
            return
        self._finished = True
        text = self.text()
        self.hide()
        if accept:
            self.committed.emit(text)
        else:
            self.cancelled.emit()

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key_Escape:
            self._finish(False)
            ev.accept()
            return
        if ev.key() in (Qt.Key_Return, Qt.Key_Enter):
            self._finish(True)
            ev.accept()
            return
        super().keyPressEvent(ev)

    def focusOutEvent(self, ev):
        super().focusOutEvent(ev)
        if not self._finished:
            self._finish(True)


class InlineCreateRow(QFrame):
    """行内新建文件夹：父文件夹行下方的小输入行（不弹 QInputDialog / 大覆盖层）。

    Enter 提交；Esc 取消；失焦时有内容则提交、空内容静默取消。
    """

    submitted = pyqtSignal(str)
    cancelled = pyqtSignal()

    def __init__(self, parent_folder_id: str = "", depth: int = 0, parent=None):
        super().__init__(parent)
        self.parent_folder_id = str(parent_folder_id or "")
        self.depth = int(depth or 0)
        self._enter_sent = False
        self.setObjectName("railCreateRow")
        self.setAccessibleName("新建收藏夹")
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedHeight(ROW_HEIGHT)
        self.edit = QLineEdit(self)
        self.edit.setObjectName("railCreateEdit")
        self.edit.setAccessibleName("新建收藏夹名称")
        self.edit.setPlaceholderText("收藏夹名称…")
        self.edit.setMaxLength(30)
        self.edit.setClearButtonEnabled(False)
        self.edit.setFrame(False)
        self.edit.setStyleSheet(
            f"""
            QLineEdit#railCreateEdit {{
                background: #1b2028; border: 1px solid {C['accent_line']}; border-radius: 6px;
                color: {C['text']}; font-size: 12.5px; padding: 1px 6px;
                selection-background-color: {C['accent']}; selection-color: #ffffff;
            }}
            """
        )
        self.edit.setToolTip("输入名称后按 Enter 创建；Esc 取消；点击别处自动提交")
        # textChanged also covers programmatic setText (tests / automation);
        # real typing and paste both end up here too.
        self.edit.textChanged.connect(self._on_text_edited)
        self.edit.returnPressed.connect(self._submit)
        self.edit.installEventFilter(self)
        self._place_edit()
        self.hide()

    def _icon_rect(self) -> QRectF:
        x = 8 + self.depth * ROW_INDENT + 16
        return QRectF(x + 1, (self.height() - 15) / 2, 15, 15)

    def _edit_geometry(self) -> QRect:
        ir = self._icon_rect()
        text_x = int(ir.right()) + 8
        left = max(4, text_x - 4)
        right = max(left + 70, self.width() - 42)
        return QRect(left, (self.height() - 24) // 2, max(60, right - left), 24)

    def _place_edit(self) -> None:
        g = self._edit_geometry()
        self.edit.setGeometry(g)
        self.edit.raise_()

    def resizeEvent(self, ev):
        self._place_edit()
        super().resizeEvent(ev)

    def showEvent(self, ev):
        self._place_edit()
        super().showEvent(ev)

    def begin(self, text: str = "") -> None:
        self._enter_sent = False
        self.edit.setText(str(text or ""))
        self.show()
        self.raise_()
        self._place_edit()
        self.focus_edit()

    def focus_edit(self) -> None:
        self.edit.setFocus(Qt.MouseFocusReason)
        self.edit.selectAll()

    def text(self) -> str:
        return self.edit.text()

    def setText(self, text: str) -> None:
        self.edit.setText(str(text or ""))
        self._enter_sent = False

    def _on_text_edited(self, _text: str) -> None:
        self._enter_sent = False

    def _submit(self) -> None:
        # 防止 Enter 后紧接的失焦再次提交同一个名称。
        if self._enter_sent:
            return
        self._enter_sent = True
        self.submitted.emit(self.edit.text())

    def eventFilter(self, obj, ev):
        if obj is self.edit and self.isVisible():
            if ev.type() == QEvent.KeyPress:
                key = ev.key()
                if key == Qt.Key_Escape:
                    ev.accept()
                    self.cancelled.emit()
                    return True
                if key in (Qt.Key_Return, Qt.Key_Enter):
                    ev.accept()
                    self._submit()
                    return True
            elif ev.type() == QEvent.FocusOut and not self._enter_sent:
                if self.edit.text().strip():
                    self._enter_sent = True
                    self.submitted.emit(self.edit.text())
                else:
                    self.cancelled.emit()
        return super().eventFilter(obj, ev)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setBrush(QColor(C["accent_soft"]))
        p.setPen(QPen(QColor(C["accent_line"]), 1.0, Qt.DashLine))
        p.drawRoundedRect(r, 8, 8)
        if self.depth > 0:
            guide = QColor(C["accent_line"])
            guide.setAlpha(150)
            p.setPen(QPen(guide, 1.0))
            for lvl in range(self.depth):
                gx = 8 + lvl * ROW_INDENT + ROW_INDENT // 2
                p.drawLine(gx, 0, gx, self.height())
        _draw_filter_icon(p, KIND_FOLDER, self._icon_rect(), QColor(C["accent"]))
        p.setFont(app_font(8.2, QFont.Normal))
        p.setPen(QColor(C["dim"]))
        p.drawText(QRect(self.width() - 40, 0, 32, self.height()), Qt.AlignVCenter | Qt.AlignRight, "Enter")
        p.end()


class FolderRow(QFrame):
    """单行：特殊筛选或收藏夹。自绘，支持悬停/选中/拖入高亮/折叠/右键。"""

    clicked = pyqtSignal(str, str, str)          # kind, folder_id, label
    dropped = pyqtSignal(str, str)               # artist_id, folder_id
    artistsDropped = pyqtSignal(list, str)       # [artist_id...], folder_id（多选一起拖入）
    toggleRequested = pyqtSignal(str)             # folder_id
    renameRequested = pyqtSignal(str)             # folder_id
    addChildRequested = pyqtSignal(str)           # parent folder_id
    renameSubmitted = pyqtSignal(str, str)        # folder_id, new name（行内编辑提交）
    renameCancelled = pyqtSignal(str)             # folder_id
    folderDropRequested = pyqtSignal(str, str, int)  # dragged_folder_id, new_parent_id, order
    deleteRequested = pyqtSignal(str)             # folder_id（右键菜单「删除文件夹/删除子文件夹」，由页面二次确认）
    colorRequested = pyqtSignal(str, str)         # folder_id, color_key（""=清除目录颜色）

    def __init__(self, kind, label, folder_id="", count=0, depth=0, has_children=False,
                 expanded=True, parent=None, color=""):
        super().__init__(parent)
        self.kind = kind
        self.key = (kind, folder_id if kind == KIND_FOLDER else "")
        self.label = label
        self.folder_id = folder_id
        self.count = int(count or 0)
        self.depth = int(depth or 0)
        self.color_key = str(color or "").strip().lower()
        if self.color_key not in FOLDER_COLOR_MAP:
            self.color_key = ""
        self.has_children = bool(has_children)
        self.expanded = bool(expanded)
        self._selected = False
        self._hover = False
        self._drop_hover = False
        self._folder_drop_zone = None        # None / "before" / "inside" / "after"
        self._folder_drop_drag = ""
        self._press_pos = None
        self._rail = None
        self.editing = False
        self.setFixedHeight(ROW_HEIGHT)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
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
        # 原地重命名输入框：默认隐藏，双击或右键“重命名”时显示在行内文字位置。
        self.rename_edit = InlineRenameEdit(self)
        self.rename_edit.committed.connect(self._on_rename_committed)
        self.rename_edit.cancelled.connect(self._on_rename_cancelled)
        self._editor = self.rename_edit
        tip = {"all": "显示全部画师", "favorite": "只看收藏的画师", "pinned": "只看置顶的画师",
               "master": "只看大师评级的画师",
               "unclassified": "未归入任何收藏夹的画师（可拖入）"}.get(kind)
        if kind == KIND_FOLDER:
            tip = f"收藏夹：{label}（单击筛选，双击原地重命名，可拖入画师或收藏夹）"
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
        self._place_editor()
        super().resizeEvent(ev)

    def showEvent(self, ev):
        self._position_add_button()
        self._place_editor()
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
        x = 8 + self.depth * ROW_INDENT
        return QRect(x, (self.height() - 16) // 2, 16, 16)

    def _icon_rect(self) -> QRectF:
        # 同级对齐：所有行（无论是否有子文件夹）都预留同样的 ▸ 列，
        # 这样同深度父夹与叶子夹的图标/文字起点在一条竖线上（用户 m18793）。
        x = 8 + self.depth * ROW_INDENT + 16
        return QRectF(x + 1, (self.height() - 15) / 2, 15, 15)

    # -- inline rename -------------------------------------------------------
    def _editor_geometry(self) -> QRect:
        ir = self._icon_rect()
        text_x = int(ir.right()) + 8
        count_text = fmt_count(self.count)
        fm_c = QFontMetrics(app_font(8.6, QFont.Normal))
        cw = fm_c.horizontalAdvance(count_text)
        add_w = 0
        if getattr(self, "_can_add_child", False) and getattr(self, "add_child_btn", None) is not None:
            add_w = self.add_child_btn.width() + 6
        count_x = self.width() - 10 - add_w - cw
        left = max(4, text_x - 4)
        right = max(left + 70, count_x - 6)
        w = min(max(70, right - left), max(40, self.width() - left - 6))
        return QRect(left, (self.height() - 24) // 2, w, 24)

    def _place_editor(self) -> None:
        ed = getattr(self, "rename_edit", None)
        if ed is None:
            return
        g = self._editor_geometry()
        ed.setGeometry(g)
        if ed.isVisible():
            ed.raise_()

    def begin_rename(self) -> bool:
        if self.kind != KIND_FOLDER:
            return False
        if self.editing:
            return True
        self.editing = True
        self._folder_drop_zone = None
        self._place_editor()
        self.rename_edit.begin(self.label)
        self.update()
        # 兼容旧信号：通知外部“开始重命名”；page 收到后只会再次调用 begin_rename（幂等）。
        self.renameRequested.emit(self.folder_id)
        return True

    def _on_rename_committed(self, text: str) -> None:
        self.editing = False
        self.update()
        self.renameSubmitted.emit(self.folder_id, str(text or ""))

    def _on_rename_cancelled(self) -> None:
        self.editing = False
        self.update()
        self.renameCancelled.emit(self.folder_id)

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
        # 目录颜色：与画师卡无关，直接作用于本文件夹行。彩色圆点 + 当前色 ✓ + 清除。
        color_menu = menu.addMenu("指定颜色")
        color_menu.setObjectName("railColorMenu")
        current_color = self.color_key
        color_actions = {}
        for key, label, hexv in FOLDER_COLOR_OPTIONS:
            is_current = bool(current_color and key == current_color)
            act = color_menu.addAction(_folder_color_icon(hexv, 14, checked=is_current),
                                       label + ("  ✓" if is_current else ""))
            act.setObjectName("railColorAction_" + key)
            act.setData(key)
            act.setCheckable(True)
            act.setChecked(is_current)
            color_actions[act] = key
        color_menu.addSeparator()
        act_clear = color_menu.addAction("清除颜色")
        act_clear.setObjectName("railColorClearAction")
        act_clear.setData("")
        act_clear.setEnabled(bool(current_color))
        if not current_color:
            act_clear.setToolTip("当前目录没有指定颜色")
        color_actions[act_clear] = ""
        menu.addSeparator()
        protected = self.folder_id in BUILTIN_ROOT_IDS
        if protected:
            act_delete = menu.addAction("删除文件夹…")
            act_delete.setObjectName("railDeleteAction")
            act_delete.setEnabled(False)
            act_delete.setToolTip("内置根文件夹不可删除")
        else:
            act_delete = menu.addAction("删除子文件夹…" if self.depth > 0 else "删除文件夹…")
            act_delete.setObjectName("railDeleteAction")
            act_delete.setToolTip("删除这个文件夹及其所有子文件夹；其中的画师会保留并迁移到父文件夹")
        chosen = menu.exec_(self.mapToGlobal(pos))
        if chosen is act_rename:
            self.begin_rename()
        elif chosen is act_child and self._can_add_child:
            self.addChildRequested.emit(self.folder_id)
        elif chosen in color_actions:
            self.colorRequested.emit(self.folder_id, color_actions[chosen])
        elif chosen is act_delete and not protected:
            self.deleteRequested.emit(self.folder_id)

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton and self.kind == KIND_FOLDER and not self.editing:
            self._press_pos = QPoint(ev.pos())
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        if (ev.buttons() & Qt.LeftButton) and self.kind == KIND_FOLDER and not self.editing \
                and self._press_pos is not None:
            if (ev.pos() - self._press_pos).manhattanLength() >= QApplication.startDragDistance():
                self._press_pos = None
                self._start_folder_drag()
                ev.accept()
                return
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev):
        self._press_pos = None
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
            if self._chevron_rect().contains(ev.pos()):
                super().mouseDoubleClickEvent(ev)
                return
            self.begin_rename()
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

    # -- folder drag source / drop target (in-tree move + reorder) -----------
    def _start_folder_drag(self):
        """拖动收藏夹行：MIME_FOLDER 携带 folder id，交给 FolderRow/FolderRail 的 drop 逻辑处理。"""
        rail = self._rail
        mime = QMimeData()
        mime.setData(MIME_FOLDER, str(self.folder_id).encode("utf-8"))
        mime.setText(str(self.label))
        drag = QDrag(self)
        drag.setMimeData(mime)
        pix = self.grab()
        if not pix.isNull():
            scaled = pix.scaled(max(90, pix.width() * 3 // 4), max(22, pix.height() * 3 // 4),
                                Qt.KeepAspectRatio, Qt.SmoothTransformation)
            drag.setPixmap(scaled)
            drag.setHotSpot(QPoint(18, scaled.height() // 2))
        if rail is not None:
            rail._folder_drag_active = True
        drag.exec_(Qt.MoveAction)
        # 拖动结束（无论成功/取消）：延迟清理，避免 drop 回调触发重建后访问已销毁的行。
        if rail is not None:
            QTimer.singleShot(0, rail._clear_folder_drop_state_after_drag)

    def _mime_folder(self, mime) -> str:
        if mime is None or not mime.hasFormat(MIME_FOLDER):
            return ""
        try:
            return bytes(mime.data(MIME_FOLDER)).decode("utf-8", "replace").strip()
        except Exception:
            return ""

    def drop_zone_for_y(self, y: int) -> str:
        """把落到行上的 y 坐标映射为 before/inside/after 三区：上 28% 之前、下 28% 之后、中间成为子夹。"""
        h = max(1, self.height())
        if y < h * 0.28:
            return "before"
        if y > h * 0.72:
            return "after"
        return "inside"

    def _folder_drop_spec(self, ev):
        drag_id = self._mime_folder(ev.mimeData())
        if not drag_id or self.kind != KIND_FOLDER or self._rail is None:
            return None
        zone = self.drop_zone_for_y(ev.pos().y())
        spec = self._rail.resolve_folder_drop(drag_id, self, zone)
        if spec is None:
            return None
        return drag_id, spec[0], spec[1], zone

    def _clear_folder_drop_visual(self) -> None:
        if self._folder_drop_zone is not None:
            self._folder_drop_zone = None
            self.update()

    def _update_folder_drop(self, ev) -> bool:
        spec = self._folder_drop_spec(ev)
        if spec is None:
            self._clear_folder_drop_visual()
            # 显式消费掉非法的文件夹拖放（自身/后代/超深/同名等），显示“禁止”动作但不 emit。
            # 如果这里 ev.ignore()，Qt 会把拖放事件向父级 viewport 传播，根区就会误接住它，
            # 把本应被拒绝的文件夹移到根级末尾（task-40 动态测试发现的真实回归）。
            try:
                ev.setDropAction(Qt.IgnoreAction)
            except Exception:
                pass
            ev.accept()
            return False
        _drag_id, _parent, _order, zone = spec
        if self._folder_drop_zone != zone:
            self._folder_drop_zone = zone
            self.update()
        ev.setDropAction(Qt.MoveAction)
        ev.accept()
        return True

    # -- drag & drop (from artist grid) -------------------------------------
    def _mime_artists(self, mime) -> list[str]:
        """解析拖入的画师 id：优先多选 JSON MIME，回退单值 MIME。"""
        if mime is None:
            return []
        ids: list[str] = []
        if mime.hasFormat(MIME_ARTISTS):
            try:
                raw = json.loads(bytes(mime.data(MIME_ARTISTS)).decode("utf-8", "replace"))
                if isinstance(raw, list):
                    ids = [str(x).strip() for x in raw if isinstance(x, str) and str(x).strip()]
            except Exception:
                ids = []
        if not ids and mime.hasFormat(MIME_ARTIST):
            try:
                one = bytes(mime.data(MIME_ARTIST)).decode("utf-8", "replace").strip()
                if one:
                    ids = [one]
            except Exception:
                ids = []
        return list(dict.fromkeys(ids))

    def _mime_artist(self, mime) -> str:
        ids = self._mime_artists(mime)
        return ids[0] if ids else ""

    def dragEnterEvent(self, ev):
        if self._mime_folder(ev.mimeData()):
            self._update_folder_drop(ev)
            return
        if self._drop_target and self._mime_artists(ev.mimeData()):
            self._drop_hover = True
            self.update()
            ev.acceptProposedAction()
        else:
            ev.ignore()

    def dragMoveEvent(self, ev):
        if self._mime_folder(ev.mimeData()):
            self._update_folder_drop(ev)
            return
        if self._drop_target and self._mime_artists(ev.mimeData()):
            ev.acceptProposedAction()
        else:
            ev.ignore()

    def dragLeaveEvent(self, ev):
        self._drop_hover = False
        self._clear_folder_drop_visual()
        self.update()
        super().dragLeaveEvent(ev)

    def dropEvent(self, ev):
        folder_id = self._mime_folder(ev.mimeData())
        if folder_id:
            spec = self._folder_drop_spec(ev)
            self._clear_folder_drop_visual()
            if spec is None:
                # 同样必须消费掉非法 drop，不能让它冒泡给根区/其他落点。
                try:
                    ev.setDropAction(Qt.IgnoreAction)
                except Exception:
                    pass
                ev.accept()
                return
            drag_id, parent_id, order, _zone = spec
            self.folderDropRequested.emit(drag_id, parent_id, int(order))
            ev.setDropAction(Qt.MoveAction)
            ev.accept()
            return
        self._drop_hover = False
        self.update()
        artist_ids = self._mime_artists(ev.mimeData())
        if not artist_ids or not self._drop_target:
            ev.ignore()
            return
        target_folder = self.folder_id if self.kind == KIND_FOLDER else ""
        if len(artist_ids) == 1:
            self.dropped.emit(artist_ids[0], target_folder)
        else:
            self.artistsDropped.emit(artist_ids, target_folder)
        ev.acceptProposedAction()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        # 目录颜色只作用于收藏夹树中的文件夹行；「全部/收藏/置顶/未分类」不参与。
        color = None
        if self.kind == KIND_FOLDER and self.color_key in FOLDER_COLOR_MAP:
            color = QColor(FOLDER_COLOR_MAP[self.color_key][1])
        if self._selected:
            bg, border = QColor(C["accent_soft"]), QColor(C["accent_line"])
        elif self._folder_drop_zone == "inside":
            bg = QColor(C["accent"]); bg.setAlpha(58)
            border = QColor(C["accent"])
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
        if color is not None and self._folder_drop_zone != "inside" and not self._drop_hover:
            # 目录着色：淡色整行底 + 左侧 3px 色条；选中/悬停也保留颜色，只是更亮一点。
            overlay = QColor(color)
            overlay.setAlpha(60 if self._selected else (46 if self._hover else 28))
            p.setPen(Qt.NoPen)
            p.setBrush(overlay)
            p.drawRoundedRect(r, 8, 8)
            p.setBrush(QColor(color))
            p.drawRoundedRect(QRectF(3.0, 7.0, 3.2, max(6.0, self.height() - 14.0)), 1.6, 1.6)
        # 1/2/3 级缩进导引线：每行按祖先层级画细竖线（例如 1 级 1 条、2 级 2 条），
        # 让层级在深色底上不只依赖 18px 位移，也有清楚的纵向结构。放在背景之上、图标文字之下。
        if self.kind == KIND_FOLDER and self.depth > 0:
            guide = QColor(C["accent_line"] if self._selected else C["border"])
            guide.setAlpha(150 if self._selected else 200)
            p.setPen(QPen(guide, 1.0))
            for lvl in range(self.depth):
                gx = 8 + lvl * ROW_INDENT + ROW_INDENT // 2
                p.drawLine(gx, 0, gx, self.height())
        if self.hasFocus() and not self.editing:
            focus_col = QColor(C["accent_line"])
            focus_col.setAlpha(180)
            p.setPen(QPen(focus_col, 1.0, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r.adjusted(1, 1, -1, -1), 7, 7)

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
        if self.kind == KIND_FOLDER and color is not None:
            icon_color = QColor(color.lighter(124) if self._selected else color)
        elif self._selected:
            icon_color = QColor("#a8c8ff")
        elif self.kind == KIND_FAVORITE:
            icon_color = QColor(C["red"])
        elif self.kind == KIND_PINNED:
            icon_color = QColor(C["gold"])
        elif self.kind == KIND_MASTER:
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
        count_col = QColor("#b9c6dd" if self._selected else C["dim"])
        if color is not None and not self._selected:
            count_col = color.lighter(136)
            count_col.setAlpha(230)
        p.setPen(count_col)
        p.drawText(QRect(count_x, 0, cw + 2, self.height()), Qt.AlignVCenter | Qt.AlignRight, count_text)

        if not self.editing:
            text_x = int(ir.right()) + 8
            text_w = max(10, count_x - 8 - text_x)
            font = app_font(9.5, QFont.DemiBold if self._selected or self.kind == KIND_ALL else QFont.Normal)
            p.setFont(font)
            fm = p.fontMetrics()
            txt = fm.elidedText(self.label, Qt.ElideRight, text_w)
            if self.kind == KIND_FOLDER and color is not None:
                # 名称也用同一色系的提亮版，保证在深底上可读（黄色/灰色尤其注意对比度）。
                p.setPen(QColor("#f2f6fc") if self._selected else QColor(color.lighter(132)))
            else:
                p.setPen(QColor(C["text"] if self._selected else (C["text2"] if self._hover else C["muted"])))
            p.drawText(QRect(text_x, 0, text_w, self.height()), Qt.AlignVCenter | Qt.AlignLeft, txt)
        # 拖放落点指示：before/after 画贯穿行宽的强调色插入线，inside 用圆角高亮（在上方背景已处理）。
        if self._folder_drop_zone in ("before", "after"):
            line_col = QColor(C["accent"])
            y = 1 if self._folder_drop_zone == "before" else self.height() - 2
            p.setPen(QPen(line_col, 2.2, Qt.SolidLine, Qt.RoundCap))
            x1 = 8 + max(0, self.depth) * ROW_INDENT
            p.drawLine(x1, y, self.width() - 9, y)
            p.setPen(Qt.NoPen)
            p.setBrush(line_col)
            p.drawEllipse(QPoint(x1, y), 3, 3)
            p.drawEllipse(QPoint(self.width() - 10, y), 3, 3)
        p.end()


class FolderRail(QFrame):
    """左栏容器：滚动区 + 行管理。"""

    filterChanged = pyqtSignal(str, str, str)      # kind, folder_id, label
    artistDropped = pyqtSignal(str, str)            # artist_id, folder_id
    artistsDropped = pyqtSignal(list, str)          # [artist_id...], folder_id
    renameRequested = pyqtSignal(str)               # folder_id
    addFolderRequested = pyqtSignal(str)            # parent_id ("" = 根)
    createFolderRequested = pyqtSignal(str, str)    # parent_id, 行内新建输入的名称（未校验）
    folderMoveRequested = pyqtSignal(str, str, int)  # folder_id, new_parent_id, new_order(最终兄弟序列下标)
    renameSubmitted = pyqtSignal(str, str)           # folder_id, 行内编辑提交的新名称（未校验）
    renameCancelled = pyqtSignal(str)                # folder_id
    deleteRequested = pyqtSignal(str)                # folder_id（来自文件夹行右键菜单）
    colorRequested = pyqtSignal(str, str)            # folder_id, color_key（""=清除目录颜色）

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
            QPushButton#railAddBtn {{ background:{C['surface']}; border:1px solid {C['border']}; border-radius:7px;
                color:{C['text']}; font-size:11.5px; font-weight:600; padding:2px 9px 2px 8px; min-width:0; }}
            QPushButton#railAddBtn:hover {{ background:{C['card_hover']}; color:{C['text']}; border-color:#3a414b; }}
            QPushButton#railAddBtn:pressed {{ background:{C['card']}; }}
            QPushButton#railRootAddBtn {{ background:transparent; border:1px dashed {C['border']}; border-radius:8px;
                color:{C['text2']}; font-size:11.5px; font-weight:600; padding:2px 8px; text-align:center; }}
            QPushButton#railRootAddBtn:hover {{ background:{C['accent_soft']}; color:#dbe9ff; border:1px solid {C['accent_line']}; }}
            QPushButton#railRootAddBtn:pressed {{ background:#263e5f; color:#ffffff; }}
            QLabel#railDropHint {{ color:#a8c8ff; background:{C['accent_soft']}; border:1px solid {C['accent_line']};
                border-radius:7px; font-size:11px; padding:5px 8px; }}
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
        self._include_subfolders = True
        self._folder_drag_active = False
        self._root_drop_hover = False
        self._draft_row: InlineCreateRow | None = None
        self._draft_parent = ""
        self._draft_last_submit: str | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 12, 10, 10)
        root.setSpacing(6)

        head = QHBoxLayout()
        head.setContentsMargins(4, 0, 2, 0)
        head.setSpacing(6)
        self._title = QLabel("收藏夹")
        self._title.setObjectName("railTitle")
        head.addWidget(self._title)
        head.addStretch(1)
        self._add_btn = QPushButton("＋ 新建")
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
        self._host.setAcceptDrops(True)
        self._host.installEventFilter(self)
        self._rows_layout = QVBoxLayout(self._host)
        self._rows_layout.setContentsMargins(0, 0, 0, 0)
        self._rows_layout.setSpacing(2)
        self._scroll.setWidget(self._host)
        self._scroll.viewport().setAcceptDrops(True)
        self._scroll.viewport().installEventFilter(self)
        root.addWidget(self._scroll, 1)

        # 根区显眼的新建入口：不依赖用户发现右上角的小 ＋；在收藏夹区域底部始终给出
        # 一个全宽的「＋ 新建顶级收藏夹」按钮（只建根级，子夹仍用行内 ＋）。
        self._root_add_btn = QPushButton("＋ 新建顶级收藏夹", self)
        self._root_add_btn.setObjectName("railRootAddBtn")
        self._root_add_btn.setAccessibleName("新建顶级收藏夹")
        self._root_add_btn.setToolTip("在收藏夹根层级新建一个收藏夹（收藏夹最多 3 级）")
        self._root_add_btn.setCursor(Qt.PointingHandCursor)
        self._root_add_btn.setFocusPolicy(Qt.TabFocus)
        self._root_add_btn.setFixedHeight(28)
        self._root_add_btn.clicked.connect(lambda: self.addFolderRequested.emit(""))
        root.addWidget(self._root_add_btn)

        # 拖到列表空白（根区）时出现的小提示；随后松手 = 移到根级末尾。
        self._drop_hint = QLabel("松开：移到收藏夹顶层末尾", self)
        self._drop_hint.setObjectName("railDropHint")
        self._drop_hint.setAlignment(Qt.AlignCenter)
        self._drop_hint.setFixedHeight(26)
        self._drop_hint.hide()
        root.addWidget(self._drop_hint)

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
                 folders_available: bool = True, warning: str = "", selected: tuple[str, str] | None = None,
                 include_subfolders: bool = True) -> None:
        self._artists = list(artists or [])
        self._folders_payload = folders_payload or None
        self._folders_available = bool(folders_available) and folders_payload is not None
        self._folders_warning = str(warning or "")
        self._include_subfolders = bool(include_subfolders)
        self._root_drop_hover = False
        self._drop_hint.hide()
        if selected is not None:
            self._selected_kind, self._selected_folder = selected[0], selected[1] or ""
        self._tree = list((folders_payload or {}).get("tree") or [])
        self._flat = []
        self._walk_flat(self._tree, 0)
        # 选中的文件夹被删掉时回到全部
        if self._selected_kind == KIND_FOLDER and self._selected_folder not in {f.get("id") for f in self._flat}:
            self._selected_kind, self._selected_folder = KIND_ALL, ""
        if getattr(self, "_draft_row", None) is not None:
            dp = getattr(self, "_draft_parent", "")
            if (not self._folders_available) or (dp and not self._node_exists(dp)):
                self.close_create()
        self._rebuild()

    # -- inline create (Round 31, task-52) ----------------------------------
    @property
    def draft_edit(self):
        """当前行内新建输入框（无草稿时为 None）；供测试与键盘交互定位。"""
        row = getattr(self, "_draft_row", None)
        return row.edit if row is not None else None

    @property
    def draft_parent(self) -> str:
        return str(getattr(self, "_draft_parent", "") or "")

    def is_creating(self) -> bool:
        return getattr(self, "_draft_row", None) is not None

    def focus_draft(self) -> bool:
        row = getattr(self, "_draft_row", None)
        if row is None or not row.isVisible():
            return False
        row.focus_edit()
        return True

    def begin_create(self, parent_id: str = "") -> bool:
        """在指定文件夹行下方（根则末尾）打开行内新建输入行。

        不改变选中项；若父级折叠会先展开并尽量保持滚动位置；同父级再次点击复用当前草稿。
        """
        parent = str(parent_id or "")
        if not self._folders_available:
            return False
        if parent:
            node = self._find_node(parent)
            if node is None:
                return False
            # _node_depth is 1-based (top-level folder = 1); a draft row's visual
            # depth equals the parent folder's depth. Level-3 folders can't add children.
            if self._node_depth(node) >= MAX_FOLDER_DEPTH:
                return False
        existing = getattr(self, "_draft_row", None)
        if existing is not None:
            if self._draft_parent == parent:
                existing.focus_edit()
                return True
            self.close_create()
        scroll_value = self._scroll.verticalScrollBar().value()
        expanded_now = False
        if parent and parent in self._collapsed:
            self._collapsed.discard(parent)
            self._rebuild()
            expanded_now = True
        depth = self._node_depth(self._find_node(parent)) if parent else 0
        row = InlineCreateRow(parent, depth, self._host)
        row.submitted.connect(self._on_draft_submitted)
        row.cancelled.connect(self._on_draft_cancelled)
        row.edit.textChanged.connect(self._on_draft_text_changed)
        self._draft_row = row
        self._draft_parent = parent
        self._draft_last_submit = None
        self._place_draft_widget()
        row.begin("")
        if expanded_now:
            self._scroll.verticalScrollBar().setValue(scroll_value)
        QTimer.singleShot(0, lambda r=row: self._ensure_draft_visible(r))
        return True

    def _place_draft_widget(self) -> None:
        row = getattr(self, "_draft_row", None)
        if row is None:
            return
        if self._rows_layout.indexOf(row) >= 0:
            return
        if self._draft_parent:
            parent_row = next((r for r in self._rows if r.folder_id == self._draft_parent), None)
            idx = self._rows_layout.indexOf(parent_row) + 1 if parent_row is not None else -1
            if idx > 0:
                self._rows_layout.insertWidget(idx, row)
                row.show()
                return
        # 根级：放到收藏夹区域末尾（stretch 之前）。
        insert_at = max(0, self._rows_layout.count() - 1)
        self._rows_layout.insertWidget(insert_at, row)
        row.show()

    def _ensure_draft_visible(self, row=None) -> None:
        row = row if row is not None else getattr(self, "_draft_row", None)
        if row is None or row is not getattr(self, "_draft_row", None):
            return
        try:
            self._scroll.ensureWidgetVisible(row, 0, 26)
        except Exception:
            pass
        try:
            QTimer.singleShot(0, lambda r=row: self._scroll.ensureWidgetVisible(r, 0, 26) if r is self._draft_row else None)
        except Exception:
            pass

    def _on_draft_submitted(self, raw_text: str) -> None:
        row = getattr(self, "_draft_row", None)
        if row is None:
            return
        text = str(raw_text or "")
        # 同一草稿同一文本连续 Enter/失焦不重复 POST；文字变化后会重置。
        if self._draft_last_submit is not None and _norm_name(text) == _norm_name(self._draft_last_submit):
            return
        self._draft_last_submit = text
        self.createFolderRequested.emit(self._draft_parent, text)

    def _on_draft_text_changed(self, _text: str = "") -> None:
        row = getattr(self, "_draft_row", None)
        if row is None:
            return
        if self._draft_last_submit is not None and _norm_name(row.text()) != _norm_name(self._draft_last_submit):
            # 文本改过了：允许对新的名称重新提交（修正重名/空名后可再次 Enter）。
            self._draft_last_submit = None

    def _on_draft_cancelled(self) -> None:
        self.close_create()

    def close_create(self, parent_id: str | None = None, name: str | None = None) -> bool:
        """关闭当前新建草稿；传入 parent/name 时仅在仍匹配时关闭（避免误关新草稿）。"""
        row = getattr(self, "_draft_row", None)
        if row is None:
            return False
        if parent_id is not None and str(parent_id) != self._draft_parent:
            return False
        if name is not None and _norm_name(name) != _norm_name(row.text()):
            return False
        self._draft_row = None
        self._draft_parent = ""
        self._draft_last_submit = None
        try:
            row.hide()
            self._rows_layout.removeWidget(row)
            row.setParent(None)
            row.deleteLater()
        except Exception:
            pass
        return True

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
                KIND_MASTER: "大师评级",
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
        if not self._include_subfolders:
            # 关闭「包含子文件夹收藏」时侧栏计数也只看直接归属当前文件夹的画师，与网格一致。
            fid = str(node.get("id") or "")
            return sum(1 for a in self._artists if str(a.get("folder_id") or "") == fid)
        ids = self._subtree_ids(node)
        return sum(1 for a in self._artists if str(a.get("folder_id") or "") in ids)

    # -- rebuild -------------------------------------------------------------
    def _clear(self):
        while self._rows_layout.count():
            item = self._rows_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                if w is getattr(self, "_draft_row", None):
                    # 新建草稿跨 _rebuild 保留（外部刷新/展开时不让用户输入消失）；
                    # 稍后由 _place_draft_widget 重新插回正确位置。
                    w.hide()
                    continue
                w.setParent(None)
                w.deleteLater()
        self._rows = []

    def _add_row(self, row: FolderRow, selected=None):
        row._rail = self
        row.clicked.connect(self._on_row_clicked)
        row.dropped.connect(self._on_row_dropped)
        row.artistsDropped.connect(self._on_row_artists_dropped)
        row.toggleRequested.connect(self._on_toggle)
        row.renameRequested.connect(self.renameRequested.emit)
        row.renameSubmitted.connect(self.renameSubmitted.emit)
        row.renameCancelled.connect(self.renameCancelled.emit)
        row.folderDropRequested.connect(self._on_row_folder_drop)
        row.addChildRequested.connect(self.addFolderRequested.emit)
        row.deleteRequested.connect(self.deleteRequested.emit)
        row.colorRequested.connect(self.colorRequested.emit)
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
        self._root_drop_hover = False
        self._drop_hint.hide()
        self._root_add_btn.setVisible(self._folders_available)
        sel = (self._selected_kind, self._selected_folder)
        artists = self._artists
        n_all = len(artists)
        n_fav = sum(1 for a in artists if a.get("is_favorite"))
        n_pin = sum(1 for a in artists if a.get("is_pinned"))
        n_master = sum(1 for a in artists if a.get("is_master"))
        n_un = sum(1 for a in artists if not str(a.get("folder_id") or "").strip())

        self._add_section("全部")
        self._add_row(FolderRow(KIND_ALL, "全部画师", count=n_all), sel)
        self._add_row(FolderRow(KIND_FAVORITE, "收藏", count=n_fav), sel)
        self._add_row(FolderRow(KIND_PINNED, "置顶", count=n_pin), sel)
        self._add_row(FolderRow(KIND_MASTER, "大师评级", count=n_master), sel)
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
                                    has_children=bool(children), expanded=expanded,
                                    color=str(node.get("color") or ""))
                    self._add_row(row, sel)
                    if children and expanded:
                        walk(children, depth + 1)
            walk(self._tree, 0)
        self._rows_layout.addStretch(1)
        self._hint.setVisible(self._folders_available and bool(self._tree))
        # 让旧行尽快销毁
        for row in self._rows:
            row.show()
        draft = getattr(self, "_draft_row", None)
        if draft is not None:
            self._place_draft_widget()
            draft.show()
            draft.raise_()

    # -- row events ----------------------------------------------------------
    def _on_row_clicked(self, kind: str, folder_id: str, label: str):
        self.select(kind, folder_id, emit=True)

    def _on_row_dropped(self, artist_id: str, folder_id: str):
        self.artistDropped.emit(artist_id, folder_id)

    def _on_row_artists_dropped(self, artist_ids: list, folder_id: str):
        ids = [str(a) for a in (artist_ids or []) if str(a)]
        if len(ids) == 1:
            self.artistDropped.emit(ids[0], folder_id)
        elif ids:
            self.artistsDropped.emit(ids, folder_id)

    def _on_row_folder_drop(self, drag_id: str, parent_id: str, order: int):
        self._folder_drag_active = False
        self._root_drop_hover = False
        self._drop_hint.hide()
        # 行已在 drop 前用 resolve_folder_drop 校验；这里再兜底一次，随后把最终目标交给页面 PATCH。
        if parent_id and parent_id == drag_id:
            return
        if not self._node_exists(drag_id):
            return
        spec = self._clamp_move(drag_id, str(parent_id or ""), int(order))
        if spec is None:
            return
        self.folderMoveRequested.emit(drag_id, spec[0], int(spec[1]))

    def _on_toggle(self, folder_id: str):
        if folder_id not in self._collapsed and folder_id == getattr(self, "_draft_parent", ""):
            # 折叠正在新建子文件夹的父级：放弃草稿，避免输入框漂浮在折叠后的荒谬位置。
            self.close_create()
        if folder_id in self._collapsed:
            self._collapsed.discard(folder_id)
        else:
            self._collapsed.add(folder_id)
        self._rebuild()

    # -- folder move helpers -------------------------------------------------
    def _node_exists(self, folder_id: str) -> bool:
        return any(str(n.get("id") or "") == str(folder_id) for n in self._flat)

    def _find_node(self, folder_id: str) -> dict | None:
        for n in self._flat:
            if str(n.get("id") or "") == str(folder_id):
                return n
        return None

    def _children_of(self, parent_id: str) -> list[dict]:
        parent_id = str(parent_id or "")
        if not parent_id:
            return [n for n in self._tree if isinstance(n, dict)]
        node = self._find_node(parent_id)
        if node is None:
            return []
        return [n for n in (node.get("children") or []) if isinstance(n, dict)]

    def _rel_height(self, node: dict) -> int:
        """节点子树相对自身的高度：叶子 0，有直接子夹 1（最深后代层数）。"""
        children = [c for c in (node.get("children") or []) if isinstance(c, dict)]
        if not children:
            return 0
        return 1 + max(self._rel_height(c) for c in children)

    def _node_depth(self, node: dict | None) -> int:
        if not node:
            return 0
        try:
            return int(node.get("depth"))
        except Exception:
            # 兼容 payload 暂未带 depth 的情况：按 tree 层级推导（根=1）。
            return int(node.get("_depth") or 1) + 1

    def _descendant_ids(self, node: dict) -> set[str]:
        ids: set[str] = set()
        stack = list(node.get("children") or [])
        while stack:
            cur = stack.pop()
            if not isinstance(cur, dict):
                continue
            fid = str(cur.get("id") or "")
            if fid:
                ids.add(fid)
            stack.extend(cur.get("children") or [])
        return ids

    def can_move_folder(self, drag_id: str, parent_id: str) -> bool:
        drag = self._find_node(drag_id)
        if drag is None:
            return False
        parent_id = str(parent_id or "")
        if parent_id:
            if parent_id == str(drag_id) or parent_id in self._descendant_ids(drag):
                return False
            if not self._node_exists(parent_id):
                return False
        parent_depth = self._node_depth(self._find_node(parent_id)) if parent_id else 0
        if parent_depth + 1 + self._rel_height(drag) > MAX_FOLDER_DEPTH:
            return False
        return True

    def _clamp_move(self, drag_id: str, parent_id: str, order: int) -> tuple[str, int] | None:
        if not self.can_move_folder(drag_id, parent_id):
            return None
        siblings = [s for s in self._children_of(parent_id) if str(s.get("id") or "") != str(drag_id)]
        order = max(0, min(int(order), len(siblings)))
        return str(parent_id or ""), order

    def resolve_folder_drop(self, drag_id: str, target_row: "FolderRow", zone: str) -> tuple[str, int] | None:
        """计算把 drag_id 拖到目标行的 before/inside/after 后，应发给后端的 parent_id/order。

        order 语义：目标父级兄弟序列中**移除被拖节点之后**的 0-based 最终插入下标，
        与 PATCH /api/folders/<id> 的 order 契约一致（同父重排时即最终位置）。
        """
        if target_row is None or target_row.kind != KIND_FOLDER or not drag_id:
            return None
        drag_id = str(drag_id)
        drag = self._find_node(drag_id)
        target = self._find_node(target_row.folder_id)
        if drag is None or target is None or drag_id == str(target_row.folder_id):
            return None
        if zone == "inside":
            parent_id = str(target_row.folder_id)
        else:
            parent_id = str(target.get("parent_id") or "")
        if not self.can_move_folder(drag_id, parent_id):
            return None
        siblings = [s for s in self._children_of(parent_id) if str(s.get("id") or "") != drag_id]
        if zone == "inside":
            return parent_id, len(siblings)
        # before/after 定位目标行在“移除被拖节点后”的同级序列中的位置；若目标就是自己，上面已拒绝。
        idx = next((i for i, s in enumerate(siblings) if str(s.get("id") or "") == str(target_row.folder_id)), len(siblings))
        if zone == "after":
            idx += 1
        return parent_id, max(0, min(idx, len(siblings)))

    def resolve_root_drop(self, drag_id: str) -> tuple[str, int] | None:
        """拖到列表空白根区：追加到收藏夹根级末尾（移除被拖节点后的下标）。"""
        drag_id = str(drag_id)
        if not self._node_exists(drag_id) or not self.can_move_folder(drag_id, ""):
            return None
        roots = [s for s in self._children_of("") if str(s.get("id") or "") != drag_id]
        return "", len(roots)

    def _clear_folder_drop_state_after_drag(self) -> None:
        self._folder_drag_active = False
        self._root_drop_hover = False
        try:
            self._drop_hint.hide()
        except Exception:
            pass
        for row in list(getattr(self, "_rows", []) or []):
            try:
                row._clear_folder_drop_visual()
            except Exception:
                pass

    # -- root drop area (host/viewport blank area) ---------------------------
    def eventFilter(self, obj, ev):
        et = ev.type()
        # DragLeave 不携带 MIME（QDragLeaveEvent 没有 mimeData），必须在取 MIME 之前处理，
        # 否则从滚动区拖出到窗口外后「松开：移到收藏夹顶层末尾」提示会一直残留。
        if et == QEvent.DragLeave:
            if self._root_drop_hover or self._drop_hint.isVisible():
                self._root_drop_hover = False
                self._drop_hint.hide()
            return super().eventFilter(obj, ev)
        if et in (QEvent.DragEnter, QEvent.DragMove, QEvent.DragLeave, QEvent.Drop):
            try:
                mime = ev.mimeData()
            except Exception:
                mime = None
            fid = self._mime_folder_id(mime)
            if fid:
                if et in (QEvent.DragEnter, QEvent.DragMove):
                    if self.resolve_root_drop(fid) is None:
                        ev.ignore()
                        return True
                    if not self._root_drop_hover:
                        self._root_drop_hover = True
                        self._drop_hint.show()
                    ev.setDropAction(Qt.MoveAction)
                    ev.accept()
                    return True
                if et == QEvent.DragLeave:
                    self._root_drop_hover = False
                    self._drop_hint.hide()
                    return False
                if et == QEvent.Drop:
                    spec = self.resolve_root_drop(fid)
                    self._root_drop_hover = False
                    self._drop_hint.hide()
                    if spec is not None:
                        self.folderMoveRequested.emit(fid, spec[0], int(spec[1]))
                        ev.setDropAction(Qt.MoveAction)
                        ev.accept()
                    else:
                        ev.ignore()
                    return True
        return super().eventFilter(obj, ev)

    @staticmethod
    def _mime_folder_id(mime) -> str:
        if mime is None or not mime.hasFormat(MIME_FOLDER):
            return ""
        try:
            return bytes(mime.data(MIME_FOLDER)).decode("utf-8", "replace").strip()
        except Exception:
            return ""

    # -- public helpers ------------------------------------------------------
    def begin_rename(self, folder_id: str) -> bool:
        for row in self._rows:
            if row.kind == KIND_FOLDER and row.folder_id == str(folder_id):
                return row.begin_rename()
        return False

    def scroll_to_folder(self, folder_id: str) -> bool:
        row = next((r for r in self._rows if r.kind == KIND_FOLDER and r.folder_id == str(folder_id)), None)
        if row is None:
            return False
        try:
            self._scroll.ensureWidgetVisible(row, 0, 24)
        except Exception:
            pass
        try:
            self._host.adjustSize()
            self._scroll.ensureWidgetVisible(row, 0, 24)
        except Exception:
            pass
        row.setFocus(Qt.OtherFocusReason)
        return True

    def set_warning(self, warning: str) -> None:
        self._folders_warning = warning
        self._rebuild()


__all__ = ["FolderRail", "FolderRow", "InlineRenameEdit", "MIME_ARTIST", "MIME_ARTISTS", "MIME_FOLDER", "ROW_INDENT",
           "KIND_ALL", "KIND_FAVORITE", "KIND_PINNED", "KIND_UNCLASSIFIED", "KIND_FOLDER", "MAX_FOLDER_DEPTH"]
