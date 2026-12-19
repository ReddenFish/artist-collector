"""画师档案页网格：虚拟化 QListView + 自绘 6 图卡片。

- 模型只保存列表，Qt 仅绘制可见行；图片由 shell.images 异步取回，主线程回调刷新。
- 卡片：6 格代表作封面（缺失格占位）、作者头像仍放在信息区姓名旁、来源平台/主标签/
  风格标签、粉丝与作品数、收藏（♥）/置顶（◆）按钮。
- 交互：单击卡片打开详情（信号 artistActivated，由页面调 shell.show_artist）、点击
  ♥/◆ 切换收藏/置顶、按住拖到左栏收藏夹移动、右键菜单、键盘 Enter 打开。
"""
from __future__ import annotations

import time

from PyQt5.QtCore import (
    QAbstractListModel, QByteArray, QMimeData, QModelIndex, QPersistentModelIndex,
    QPoint, QRect, QRectF, QSize, Qt, pyqtSignal,
)
from PyQt5.QtGui import QColor, QDrag, QFont, QPainter, QPainterPath, QPen, QPixmap
from PyQt5.QtWidgets import (
    QAbstractItemView, QApplication, QFrame, QListView, QMenu, QStyle,
    QStyledItemDelegate,
)

from ..theme import C, app_font, elide
from .common import fmt_count
from .detail_parts import main_tag_label
from .folder_rail import MIME_ARTIST, _draw_heart, _draw_pin

ARTIST_ROLE = Qt.UserRole + 7

INFO_H = 94
INFO_PAD = 10
AVATAR_SIZE = 30
BTN_SIZE = 26
BTN_GAP = 4
COVER_RATIO = 0.66

PLATFORM_LABELS = {
    "pixiv": "Pixiv", "twitter": "X / Twitter", "weibo": "微博", "bilibili": "哔哩哔哩",
    "artstation": "ArtStation", "mihuashi": "米画师", "xiaohongshu": "小红书",
    "gelbooru": "Gelbooru", "fanbox": "Fanbox", "skeb": "Skeb",
}


def card_button_rects(card_x: int, card_y: int, card_w: int, card_h: int) -> tuple[QRect, QRect]:
    """收藏/置顶按钮的命中区域（与绘制严格共用同一几何）。"""
    iy = card_y + card_h - INFO_H + INFO_PAD
    fav = QRect(card_x + card_w - INFO_PAD - BTN_SIZE, iy + 2, BTN_SIZE, BTN_SIZE)
    pin = QRect(fav.x() - BTN_GAP - BTN_SIZE, iy + 2, BTN_SIZE, BTN_SIZE)
    return fav, pin


class ArtistListModel(QAbstractListModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._items: list[dict] = []

    def set_artists(self, items) -> None:
        self.beginResetModel()
        self._items = [a for a in (items or []) if isinstance(a, dict)]
        self.endResetModel()

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._items)

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid() or index.row() < 0 or index.row() >= len(self._items):
            return None
        artist = self._items[index.row()]
        if role in (Qt.DisplayRole, Qt.UserRole, ARTIST_ROLE):
            return artist
        return None

    def artist(self, row: int) -> dict | None:
        if 0 <= row < len(self._items):
            return self._items[row]
        return None

    def artists(self) -> list[dict]:
        return list(self._items)


class ArtistCardDelegate(QStyledItemDelegate):
    def __init__(self, grid: "ArtistGrid"):
        super().__init__(grid)
        self.grid = grid
        self._inflight: set[str] = set()

    # -- async image cache ---------------------------------------------------
    def _get_pixmap(self, ref: str, w: int, h: int, row: int, kind: str) -> QPixmap | None:
        store = self.grid.images
        key = f"{ref}|{int(w)}x{int(h)}"
        failed = getattr(store, "_failed", None)
        if failed is not None and key in failed:
            try:
                if time.monotonic() - failed[key] < 45:
                    return None
            except Exception:
                return None
        pm = store.pixmap(ref, int(w), int(h), None, None)
        if pm is not None:
            return pm
        if key in self._inflight:
            return None
        self._inflight.add(key)

        def done(_pm, k=key):
            self._inflight.discard(k)
            try:
                if not self.grid.isHidden():
                    self.grid.viewport().update()
            except Exception:
                pass

        store.pixmap(ref, int(w), int(h), done, self.grid)
        return None

    # -- geometry ------------------------------------------------------------
    def sizeHint(self, option, index) -> QSize:
        return QSize(self.grid.cell_w, self.grid.cell_h)

    # -- painting ------------------------------------------------------------
    def paint(self, painter: QPainter, option, index: QModelIndex) -> None:
        artist = index.data(ARTIST_ROLE)
        if not isinstance(artist, dict):
            return
        g = self.grid
        gw, gh, cover_h = g.card_w, g.card_h, g.cover_h
        card = QRect(option.rect.x(), option.rect.y(), gw, gh)
        if card.width() <= 0 or card.height() <= 0:
            return
        row = index.row()
        selected = bool(option.state & QStyle.State_Selected)
        hover = g.hover_row == row
        hover_btn = g.hover_button if hover else ""
        p = painter
        p.save()
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)

        radius = 11.0
        cr = QRectF(card).adjusted(0.5, 0.5, -0.5, -0.5)
        if selected:
            bg, border = QColor(C["card_active"]), QColor(C["accent_line"])
        elif hover:
            bg, border = QColor(C["card_hover"]), QColor("#3a414b")
        else:
            bg, border = QColor(C["card"]), QColor(C["border_soft"])
        p.setPen(QPen(border, 1.0))
        p.setBrush(bg)
        p.drawRoundedRect(cr, radius, radius)

        # ---- cover: 3 x 2 代表作 -------------------------------------------------
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(card), radius, radius)
        p.save()
        p.setClipPath(clip)
        p.fillRect(QRect(card.x(), card.y(), gw, cover_h), QColor(C["cover"]))
        reps = artist.get("representative_works") or []
        if not isinstance(reps, list):
            reps = []
        reps = [r for r in reps if isinstance(r, dict) and r.get("image")][:6]
        pad, gap = 3, 3
        cell_w = (gw - 2 * pad - 2 * gap) / 3.0
        cell_h = (cover_h - 2 * pad - gap) / 2.0
        cw, ch = max(8, int(round(cell_w))), max(8, int(round(cell_h)))
        empty = g.images.placeholder(cw, ch)
        for i in range(6):
            col, rr = i % 3, i // 3
            rect = QRectF(card.x() + pad + col * (cell_w + gap), card.y() + pad + rr * (cell_h + gap), cell_w, cell_h)
            ref = str(reps[i].get("image") or "") if i < len(reps) else ""
            pm = self._get_pixmap(ref, cw, ch, row, "cover") if ref else None
            cp = QPainterPath()
            cp.addRoundedRect(rect, 4, 4)
            p.save()
            p.setClipPath(cp)
            if pm is not None and not pm.isNull():
                p.drawPixmap(rect.toRect(), pm, pm.rect())
            else:
                p.drawPixmap(rect.topLeft(), empty)
                if not ref:
                    p.fillRect(rect, QColor(255, 255, 255, 7))
            p.restore()
        if not reps:
            p.setFont(app_font(9.2, QFont.Medium))
            p.setPen(QColor(C["muted"]))
            p.drawText(QRect(card.x() + 10, card.y() + 10, gw - 20, cover_h - 20), Qt.AlignCenter, "暂无代表作")
        p.restore()  # cover clip

        # ---- info: avatar + name + fav/pin + tags + stats -----------------------
        info_top = card.y() + gh - INFO_H
        row1_y = info_top + INFO_PAD
        ax = card.x() + INFO_PAD
        ar = QRectF(ax, row1_y, AVATAR_SIZE, AVATAR_SIZE)
        av_ref = str(artist.get("avatar") or "").strip()
        av_pm = self._get_pixmap(av_ref, AVATAR_SIZE, AVATAR_SIZE, row, "avatar") if av_ref else None
        p.save()
        ac = QPainterPath()
        ac.addEllipse(ar)
        p.setClipPath(ac)
        if av_pm is not None and not av_pm.isNull():
            p.drawPixmap(ar.toRect(), av_pm, av_pm.rect())
        else:
            p.fillRect(ar, QColor(C["surface2"]))
            glyph = (str(artist.get("name") or "?").strip() or "?")[:1]
            p.setFont(app_font(10.2, QFont.DemiBold))
            p.setPen(QColor(C["text2"]))
            p.drawText(ar, Qt.AlignCenter, glyph)
        p.restore()

        fav_rect, pin_rect = card_button_rects(card.x(), card.y(), gw, gh)
        is_fav = bool(artist.get("is_favorite"))
        is_pin = bool(artist.get("is_pinned"))
        # 收藏
        if is_fav or hover_btn == "fav":
            p.setPen(Qt.NoPen)
            c = QColor(C["red"]); c.setAlpha(30 if is_fav else 18)
            p.setBrush(c)
            p.drawRoundedRect(QRectF(fav_rect).adjusted(1, 1, -1, -1), 7, 7)
        _draw_heart(p, fav_rect.center().x() + 0.5, fav_rect.center().y() + 0.5,
                    QColor("#f07b7b" if is_fav else (C["text2"] if hover_btn == "fav" else C["dim"])), True)
        # 置顶
        if is_pin or hover_btn == "pin":
            p.setPen(Qt.NoPen)
            c = QColor(C["gold"]); c.setAlpha(28 if is_pin else 16)
            p.setBrush(c)
            p.drawRoundedRect(QRectF(pin_rect).adjusted(1, 1, -1, -1), 7, 7)
        _draw_pin(p, pin_rect.center().x() + 0.5, pin_rect.center().y() + 0.5,
                  QColor(C["gold"] if is_pin else (C["text2"] if hover_btn == "pin" else C["dim"])), True)

        # 姓名（头像旁，自动省略；不与收藏/置顶重叠）
        name_x = int(ar.right()) + 9
        name_w = max(20, pin_rect.x() - 7 - name_x)
        p.setFont(app_font(10.1, QFont.DemiBold))
        fm_name = p.fontMetrics()
        name = fm_name.elidedText(str(artist.get("name") or "未命名画师"), Qt.ElideRight, name_w)
        p.setPen(QColor(C["text"]))
        p.drawText(QRect(name_x, row1_y, name_w, AVATAR_SIZE), Qt.AlignVCenter | Qt.AlignLeft, name)

        # 第二行：来源平台 + 主标签 + 风格标签
        tags_y = row1_y + AVATAR_SIZE + 7
        x = int(ax)
        right_limit = card.x() + gw - INFO_PAD
        font_chip = app_font(8.1, QFont.Medium)
        p.setFont(font_chip)
        platform = str(artist.get("platform") or "").lower()
        plat_text = str(artist.get("platform_label") or PLATFORM_LABELS.get(platform) or platform or "未知来源")
        x = self._draw_chip(p, x, tags_y, plat_text, C["text2"], C["surface2"], right_limit)
        main_tag = str(artist.get("main_tag") or "").strip()
        if main_tag and right_limit - x > 44:
            # 与详情页一致：内部 canonical 主分类仍用「插画师」，卡片只展示面向用户的短标签「画师」。
            x = self._draw_chip(p, x, tags_y, main_tag_label(main_tag), "#a9c9ff", C["accent_soft"], right_limit)
        style_tags = artist.get("style_tags") or []
        if not isinstance(style_tags, list):
            style_tags = []
        for tag in style_tags[:2]:
            tag = str(tag or "").strip()
            if not tag:
                continue
            fm = p.fontMetrics()
            need = fm.horizontalAdvance(tag) + 14
            if right_limit - x < max(need, 48):
                break
            x = self._draw_chip(p, x, tags_y, tag, C["muted"], "#252a33", right_limit)
        # 标签多到放不下时，给一个小 +N
        total_tags = (1 if main_tag else 0) + len([t for t in style_tags if str(t or "").strip()])
        shown = (1 if main_tag else 0) + len([t for t in style_tags[:2] if str(t or "").strip()])
        # 被截断时不再估算，保持干净

        # 第三行：粉丝 / 作品数
        stats_y = tags_y + 23
        stats = artist.get("stats") if isinstance(artist.get("stats"), dict) else {}
        followers = stats.get("followers") or 0
        works_n = artist.get("work_count")
        if works_n is None:
            works_n = artist.get("works_count")
        if works_n is None:
            works_n = len(artist.get("representative_works") or [])
        p.setFont(app_font(8.4, QFont.Normal))
        p.setPen(QColor(C["muted"]))
        meta = f"粉丝 {fmt_count(followers)}  ·  作品 {fmt_count(works_n)}"
        p.drawText(QRect(int(ax), stats_y - 2, gw - 2 * INFO_PAD, 18), Qt.AlignVCenter | Qt.AlignLeft, meta)

        # 周圈高亮细线（选中）
        if selected:
            p.setPen(QPen(QColor(C["accent_line"]), 1.0))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(cr, radius, radius)
        p.restore()

    def _draw_chip(self, p: QPainter, x: int, y: int, text: str, fg: str, bg: str, right_limit: int) -> int:
        fm = p.fontMetrics()
        text = str(text)
        avail = right_limit - x
        if avail < 24:
            return x
        tw = fm.horizontalAdvance(text)
        max_w = min(avail, 150)
        w = int(tw + 14)
        if w > max_w:
            text = fm.elidedText(text, Qt.ElideRight, max(8, int(max_w - 14)))
            tw = fm.horizontalAdvance(text)
            w = int(tw + 14)
        if w > avail:
            return x
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(bg))
        p.drawRoundedRect(QRectF(x, y, w, 19), 5, 5)
        p.setPen(QColor(fg))
        p.drawText(QRect(x, y, w, 19), Qt.AlignCenter, text)
        return x + w + 5


class ArtistGrid(QListView):
    artistActivated = pyqtSignal(str, dict)       # id, artist
    favoriteToggled = pyqtSignal(str)             # id
    pinToggled = pyqtSignal(str)                  # id
    moveRequested = pyqtSignal(str, str)          # id, target folder_id
    deleteRequested = pyqtSignal(str, dict)       # id, artist
    profileRequested = pyqtSignal(str)            # profile_url

    def __init__(self, images, parent=None):
        super().__init__(parent)
        self.images = images
        self._folders: list[dict] = []
        self._model = ArtistListModel(self)
        self.setModel(self._model)
        self._delegate = ArtistCardDelegate(self)
        self.setItemDelegate(self._delegate)

        self.setViewMode(QListView.IconMode)
        self.setFlow(QListView.LeftToRight)
        self.setWrapping(True)
        self.setResizeMode(QListView.Adjust)
        self.setMovement(QListView.Static)
        self.setUniformItemSizes(True)
        self.setSpacing(0)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setSelectionBehavior(QAbstractItemView.SelectItems)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setFrameShape(QFrame.NoFrame)
        self.setAutoFillBackground(False)
        self.setStyleSheet("QListView { background: transparent; border: none; outline: none; }")
        self.viewport().setAutoFillBackground(False)

        # 228 可在 1280 宽（内容区约 978）仍排 4 列、在 1020 宽排 3 列；
        # 更宽的窗口按 4→5→6→8 列递增。
        self._card_min = 228
        self._card_max = 340
        self._gap = 14
        self.card_w = 270
        self.card_h = 270
        self.cover_h = 178
        self.cell_w = self.card_w + self._gap
        self.cell_h = self.card_h + self._gap
        self._cols = 4

        self.hover_row = -1
        self.hover_button = ""
        self._press_index = QPersistentModelIndex()
        self._press_pos = QPoint()
        self._dragging = False
        self._suppress_click = False
        self._empty_text = ""
        self._recalc_layout()

    # -- model / folders -----------------------------------------------------
    def set_artists(self, items) -> None:
        self._model.set_artists(items or [])
        self.hover_row = -1
        self.hover_button = ""
        self._press_index = QPersistentModelIndex()
        self.viewport().update()

    def artists(self) -> list[dict]:
        return self._model.artists()

    def artist_at(self, row: int) -> dict | None:
        return self._model.artist(row)

    def set_folders(self, folders: list[dict]) -> None:
        self._folders = [dict(f) for f in (folders or []) if isinstance(f, dict)]

    def set_card_scale(self, card_min: int, card_max: int) -> None:
        self._card_min = max(180, int(card_min))
        self._card_max = max(self._card_min, int(card_max))
        self._recalc_layout()

    def set_empty_text(self, text: str) -> None:
        self._empty_text = str(text or "")
        self.viewport().update()

    # -- responsive grid -----------------------------------------------------
    def _recalc_layout(self) -> None:
        try:
            avail = self.viewport().width()
        except Exception:
            avail = 0
        if avail < 80:
            avail = 1080
        gap = self._gap
        # QListView 的实际可用宽度比 viewport 略小（滚动条/内部边距，
        # 实测约 4–6px）；预留 6px 再均分，保证算出的列数确实能排下。
        usable = max(1, avail - 6)
        cols = max(1, int((usable + gap) // (self._card_min + gap)))
        cols = min(cols, 8)
        # QListView 按 gridSize.width()（含行末间距的整格步长）决定列数，
        # 所以把可用宽度均分，卡片宽度 = 格宽 - 间距。
        cell_w = max(1, usable // cols)
        w = cell_w - gap
        w = max(160, min(self._card_max, w))
        self._cols = cols
        self.card_w = w
        self.cover_h = int(round(w * COVER_RATIO))
        self.card_h = self.cover_h + INFO_H
        self.cell_w = cell_w
        self.cell_h = self.card_h + gap
        self.setGridSize(QSize(self.cell_w, self.cell_h))
        try:
            self.scheduleDelayedItemsLayout()
        except Exception:
            pass
        self.viewport().update()

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        self._recalc_layout()

    def showEvent(self, ev) -> None:
        super().showEvent(ev)
        self._recalc_layout()

    # -- hit testing ---------------------------------------------------------
    def _card_rect(self, idx: QModelIndex) -> QRect:
        vr = self.visualRect(idx)
        return QRect(vr.x(), vr.y(), self.card_w, self.card_h)

    def _hit(self, pos: QPoint):
        idx = self.indexAt(pos)
        if not idx.isValid():
            return None, ""
        card = self._card_rect(idx)
        if not card.contains(pos):
            return None, ""
        fav, pin = card_button_rects(card.x(), card.y(), self.card_w, self.card_h)
        if fav.contains(pos):
            return idx, "fav"
        if pin.contains(pos):
            return idx, "pin"
        return idx, "card"

    # -- mouse ---------------------------------------------------------------
    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            idx, kind = self._hit(ev.pos())
            if kind in ("fav", "pin") and idx is not None and idx.isValid():
                artist = self._model.artist(idx.row()) or {}
                self._suppress_click = True
                self._press_index = QPersistentModelIndex()
                self._dragging = False
                if kind == "fav":
                    self.favoriteToggled.emit(str(artist.get("id") or ""))
                else:
                    self.pinToggled.emit(str(artist.get("id") or ""))
                ev.accept()
                return
            if kind == "card" and idx is not None and idx.isValid():
                self.setCurrentIndex(idx)
                self._press_index = QPersistentModelIndex(idx)
                self._press_pos = ev.pos()
                self._dragging = False
                self._suppress_click = False
                self.viewport().update()
                ev.accept()
                return
            self._press_index = QPersistentModelIndex()
            self._suppress_click = False
            ev.accept()
            return
        if ev.button() == Qt.RightButton:
            idx, kind = self._hit(ev.pos())
            if idx is not None and idx.isValid():
                self.setCurrentIndex(idx)
            ev.accept()
            return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        pos = ev.pos()
        if (ev.buttons() & Qt.LeftButton) and self._press_index.isValid() and not self._dragging:
            if (pos - self._press_pos).manhattanLength() >= QApplication.startDragDistance():
                self._dragging = True
                self.startDrag(Qt.MoveAction)
                self._press_index = QPersistentModelIndex()
                self._dragging = False
                self._suppress_click = True
                return
        if not ev.buttons():
            idx, kind = self._hit(pos)
            row = idx.row() if (idx is not None and idx.isValid() and kind) else -1
            btn = kind if kind in ("fav", "pin") else ""
            if row != self.hover_row or btn != self.hover_button:
                self.hover_row = row
                self.hover_button = btn
                self.viewport().update()
            if row >= 0:
                self.setCursor(Qt.PointingHandCursor)
            else:
                self.unsetCursor()
            ev.accept()
            return
        ev.accept()

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            if self._suppress_click:
                self._suppress_click = False
                self._press_index = QPersistentModelIndex()
                ev.accept()
                return
            if self._press_index.isValid() and not self._dragging:
                idx = self.indexAt(ev.pos())
                if idx.isValid() and idx.row() == self._press_index.row():
                    card = self._card_rect(idx)
                    if card.contains(ev.pos()):
                        artist = self._model.artist(idx.row()) or {}
                        self._press_index = QPersistentModelIndex()
                        self.artistActivated.emit(str(artist.get("id") or ""), artist)
                        ev.accept()
                        return
            self._press_index = QPersistentModelIndex()
            ev.accept()
            return
        super().mouseReleaseEvent(ev)

    def mouseDoubleClickEvent(self, ev):
        # 单击已在 release 时打开；双击不重复触发
        ev.accept()

    def leaveEvent(self, ev):
        if self.hover_row != -1 or self.hover_button:
            self.hover_row = -1
            self.hover_button = ""
            self.viewport().update()
        self.unsetCursor()
        super().leaveEvent(ev)

    # -- drag out ------------------------------------------------------------
    def startDrag(self, actions) -> None:
        if not self._press_index.isValid():
            return
        row = self._press_index.row()
        artist = self._model.artist(row)
        if not artist:
            return
        artist_id = str(artist.get("id") or "")
        if not artist_id:
            return
        mime = QMimeData()
        mime.setData(MIME_ARTIST, QByteArray(artist_id.encode("utf-8")))
        mime.setText(artist_id)
        drag = QDrag(self)
        drag.setMimeData(mime)
        try:
            rect = self._card_rect(self._press_index)
            shot = self.viewport().grab(rect)
            if not shot.isNull():
                scaled = shot.scaled(190, int(190 * self.card_h / max(1, self.card_w)), Qt.KeepAspectRatio, Qt.SmoothTransformation)
                drag.setPixmap(scaled)
                drag.setHotSpot(QPoint(28, 28))
        except Exception:
            pass
        drag.exec_(Qt.MoveAction)

    # -- keyboard ------------------------------------------------------------
    def keyPressEvent(self, ev):
        if ev.key() in (Qt.Key_Return, Qt.Key_Enter):
            idx = self.currentIndex()
            if idx.isValid():
                artist = self._model.artist(idx.row()) or {}
                self.artistActivated.emit(str(artist.get("id") or ""), artist)
                ev.accept()
                return
        super().keyPressEvent(ev)

    # -- context menu --------------------------------------------------------
    def contextMenuEvent(self, ev):
        idx = self.indexAt(ev.pos())
        if not idx.isValid():
            return
        artist = self._model.artist(idx.row()) or {}
        artist_id = str(artist.get("id") or "")
        self.setCurrentIndex(idx)
        menu = QMenu(self)
        a_open = menu.addAction("打开画师档案")
        a_fav = menu.addAction("取消收藏" if artist.get("is_favorite") else "收藏")
        a_pin = menu.addAction("取消置顶" if artist.get("is_pinned") else "置顶")
        move_menu = menu.addMenu("移动到收藏夹")
        choices: list[tuple[object, str]] = []
        cur_fid = str(artist.get("folder_id") or "")
        for folder in self._folders:
            fid = str(folder.get("id") or "")
            if not fid or fid == cur_fid:
                continue
            name = str(folder.get("name") or "未命名")
            depth = int(folder.get("depth") or 1)
            act = move_menu.addAction(("　" * max(0, depth - 1)) + name)
            choices.append((act, fid))
        if cur_fid:
            act_unc = move_menu.addAction("未分类")
            choices.append((act_unc, ""))
        if not choices:
            act_none = move_menu.addAction("暂无其他收藏夹")
            act_none.setEnabled(False)
        profile = str(artist.get("profile_url") or "")
        a_profile = None
        if profile.startswith("http://") or profile.startswith("https://"):
            menu.addSeparator()
            a_profile = menu.addAction("打开原平台主页")
        menu.addSeparator()
        a_delete = menu.addAction("删除画师档案…")
        chosen = menu.exec_(ev.globalPos())
        if chosen is None:
            return
        if chosen is a_open:
            self.artistActivated.emit(artist_id, artist)
        elif chosen is a_fav:
            self.favoriteToggled.emit(artist_id)
        elif chosen is a_pin:
            self.pinToggled.emit(artist_id)
        elif a_profile is not None and chosen is a_profile:
            self.profileRequested.emit(profile)
        elif chosen is a_delete:
            self.deleteRequested.emit(artist_id, artist)
        else:
            for act, fid in choices:
                if chosen is act:
                    self.moveRequested.emit(artist_id, fid)
                    return

    # -- empty overlay -------------------------------------------------------
    def paintEvent(self, ev):
        super().paintEvent(ev)
        if self._model.rowCount() == 0 and self._empty_text:
            p = QPainter(self.viewport())
            p.setRenderHint(QPainter.Antialiasing, True)
            p.setFont(app_font(10.5, QFont.Normal))
            p.setPen(QColor(C["muted"]))
            r = self.viewport().rect().adjusted(28, 50, -28, -20)
            p.drawText(r, Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap, self._empty_text)
            p.end()


__all__ = ["ArtistGrid", "ArtistListModel", "ArtistCardDelegate", "ARTIST_ROLE", "card_button_rects"]
