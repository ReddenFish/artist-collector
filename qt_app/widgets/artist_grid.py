"""画师档案页网格：虚拟化 QListView + 自绘 6 图卡片。

- 模型只保存列表，Qt 仅绘制可见行；图片由 shell.images 异步取回，主线程回调刷新。
- 卡片：6 格封面（优先已抓取作品 cover_works，缺失时回退 representative_works）、
  作者头像在信息区姓名旁、来源平台/主标签/风格标签、粉丝与作品数、收藏（♥）/置顶（◆）
  按钮。目录颜色属于收藏夹树，画师卡不再提供色彩设置或色条。
- 交互：单击只选中（Ctrl 多选、Shift 连选、Ctrl+A 全选），双击/Enter 打开详情
  （artistActivated，由页面调 shell.show_artist）；点击 ♥/◆ 切换收藏/置顶；
  可拖一位或多位已选画师到左栏收藏夹；右键菜单含打开档案、重新抓取、收藏/置顶、
  移动、打开原平台主页、删除；滚轮经 wheel_guard 转交列表滚动。
"""
from __future__ import annotations

import itertools
import math
import time

import json

from PyQt5.QtCore import (
    QAbstractListModel, QByteArray, QItemSelection, QItemSelectionModel, QMimeData,
    QModelIndex, QPersistentModelIndex, QPoint, QRect, QRectF, QSize, Qt, QTimer, pyqtSignal,
)
from PyQt5.QtGui import QColor, QDrag, QFont, QPainter, QPainterPath, QPen, QPixmap
from PyQt5.QtWidgets import (
    QAbstractItemView, QApplication, QFrame, QListView, QMenu, QStyle,
    QStyledItemDelegate,
)

from ..theme import C, app_font, elide
from .common import fmt_count
from .detail_parts import main_tag_label
from .folder_rail import MIME_ARTIST, MIME_ARTISTS, _draw_heart, _draw_pin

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


def card_cover_items(artist: dict, limit: int = 6) -> list[dict]:
    """卡片 3×2 封面图片源：优先最新爬虫作品 ``cover_works``，否则回退代表作。

    - ``cover_works`` 为后端列表接口附带的「最新 ≤6 个不同爬虫作品首页」摘要，
      每项沿用 representative_works 字段风格（image/thumb/url/title/...）；这里取
      image（缺失退回 thumb）作为封面引用。
    - 也兼容纯图片引用字符串（image URL/路径）与 dict 混排，便于隔离 fake / 旧数据。
    - 非空时完全替代 representative_works；只有 1–5 张时仅前 N 格有图，缺格由
      绘制端正常占位（不拉伸、不重复）。为空/缺失时才回退代表作；两者都空返回 []。
    """
    if not isinstance(artist, dict) or int(limit) <= 0:
        return []
    limit = int(limit)
    covers: list[dict] = []
    raw_covers = artist.get("cover_works")
    if isinstance(raw_covers, (list, tuple)):
        for item in raw_covers:
            if isinstance(item, str):
                ref = item.strip()
                if ref:
                    covers.append({"image": ref})
            elif isinstance(item, dict):
                ref = str(item.get("image") or item.get("thumb") or "").strip()
                if ref:
                    covers.append(dict(item, image=ref))
            if len(covers) >= limit:
                break
    if covers:
        return covers
    raw_reps = artist.get("representative_works") or []
    if not isinstance(raw_reps, (list, tuple)):
        raw_reps = []
    reps: list[dict] = []
    for item in raw_reps:
        if isinstance(item, str):
            ref = item.strip()
            if ref:
                reps.append({"image": ref})
        elif isinstance(item, dict):
            ref = str(item.get("image") or "").strip()
            if ref:
                reps.append(item)
        if len(reps) >= limit:
            break
    return reps


COVER_GAP = 3
COVER_PAD = 3
MOSAIC_MAX_ROWS = 3


def _cover_aspects(items) -> list[float] | None:
    """提取每张封面的真实宽高比；任一项缺 width/height 返回 None（回退旧布局）。"""
    aspects: list[float] = []
    for item in items:
        if not isinstance(item, dict):
            return None
        try:
            w = float(item.get("width") or 0)
            h = float(item.get("height") or 0)
        except (TypeError, ValueError):
            return None
        if not (math.isfinite(w) and math.isfinite(h)) or w <= 0 or h <= 0:
            return None
        aspects.append(w / h)
    return aspects


def cover_mosaic_layout(items, width: int, height: int, gap: int = COVER_GAP,
                        pad: int = COVER_PAD) -> list[tuple[int, "QRectF"]] | None:
    """自然宽高比的 justified rows 封面布局（不裁切单张图，全部收进封面框）。

    - 返回 ``[(原图下标, QRectF), ...]``；所有 rect 位于封面区域内部，
      各图 rect 的宽高比 == 原图 width/height。
    - 缺少 width/height（旧数据 / 小红书等无尺寸摘要）或无法布局时返回 ``None``，
      由绘制端回退旧的 3×2 等格 + 占位布局。
    - 枚举 1..3 行连续分组，对每个分组先按满宽 justified 计算行高；若某行会
      超出可用高度，则把该行压到行高上限并水平居中（宽图宽、竖图窄，仍保持
      各自比例）。在全部能放进封面框的方案中，选“覆盖面积最大”的；因此
      6 张常态会落到 2 行，宽图多时自动 3 行，窄图多时 2 行居中。
    - 空列表返回 ``[]``。极窄/极端数据不会溢出外框；外层 QPainter clip 仍然
      保留，任何舍入溢出都会被封面圆角裁切。
    """
    items = list(items or [])
    if not items:
        return []
    aspects = _cover_aspects(items)
    if aspects is None:
        return None
    W = float(width) - 2.0 * float(pad)
    H = float(height) - 2.0 * float(pad)
    if W <= 2.0 or H <= 2.0:
        return []
    n = len(aspects)
    if n == 1:
        # 单张：完整 contain 居中，不拉伸不裁剪。
        a = aspects[0]
        h = H
        w = h * a
        if w > W:
            w = W
            h = w / a
        return [(0, QRectF(float(pad) + (W - w) / 2.0, float(pad) + (H - h) / 2.0, w, h))]
    best = None
    for rows_n in range(1, min(n, MOSAIC_MAX_ROWS) + 1):
        h_cap = (H - gap * (rows_n - 1)) / float(rows_n)
        if h_cap <= 0.05:
            continue
        for splits in itertools.combinations(range(1, n), rows_n - 1):
            bounds = (0,) + splits + (n,)
            rows = []
            total_h = 0.0
            area = 0.0
            full_rows = 0
            for i in range(rows_n):
                grp = aspects[bounds[i]:bounds[i + 1]]
                s = sum(grp)
                k = len(grp)
                nat_h = (W - gap * (k - 1)) / s
                h = min(max(nat_h, 0.01), h_cap)
                rw = min(W, s * h + gap * (k - 1))
                full = nat_h <= h_cap + 1e-6
                rows.append((bounds[i], bounds[i + 1], h, rw, full))
                total_h += h + (gap if i > 0 else 0)
                area += rw * h
                if full:
                    full_rows += 1
            if total_h > H + 0.01:
                continue
            row_counts = [end - start for start, end, _h, _rw, _full in rows]
            balance = -(max(row_counts) - min(row_counts))
            key = (round(area, 3), full_rows, 1 if rows[0][4] else 0,
                   balance, round(total_h, 3), -rows_n)
            if best is None or key > best[0]:
                best = (key, rows, total_h)
    if best is None:
        return None
    _key, rows, total_h = best
    y = float(pad) + (H - total_h) / 2.0
    out: list[tuple[int, QRectF]] = []
    for start, end, row_h, row_w, _full in rows:
        x = float(pad) + (W - row_w) / 2.0
        for j in range(start, end):
            w = aspects[j] * row_h
            out.append((j, QRectF(x, y, w, row_h)))
            x += w + gap
        y += row_h + gap
    return out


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

        # ---- cover: 自然宽高比瀑布流（justified rows）；无尺寸时回退旧 3×2 ------
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(card), radius, radius)
        p.save()
        p.setClipPath(clip)
        p.fillRect(QRect(card.x(), card.y(), gw, cover_h), QColor(C["cover"]))
        reps = card_cover_items(artist, 6)
        mosaic = cover_mosaic_layout(reps, gw, cover_h, gap=COVER_GAP, pad=COVER_PAD)
        if not mosaic:
            # 旧数据没有 width/height（或没有作品/极端布局）：保留原 3×2 等格占位。
            pad, gap = COVER_PAD, COVER_GAP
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
                    p.drawPixmap(rect, pm, QRectF(pm.rect()))
                else:
                    p.drawPixmap(rect, empty, QRectF(empty.rect()))
                    if not ref:
                        p.fillRect(rect, QColor(255, 255, 255, 7))
                p.restore()
        else:
            # 每张图按“布局宽高 = 源图宽高比”请求缩略图，避免 ImageStore 的
            # KeepAspectRatioByExpanding 中心裁剪破坏构图；整张图完整缩放。
            for idx, rel_rect in mosaic:
                if idx < 0 or idx >= len(reps):
                    continue
                # 布局 rect 相对封面左上角；QListView 中每张卡有自己的 option.rect 偏移。
                rect = rel_rect.translated(card.x(), card.y())
                item = reps[idx]
                ref = str(item.get("image") or "")
                if not ref:
                    continue
                aspect = max(0.01, rect.width() / max(0.01, rect.height()))
                cw = max(4, int(round(rect.width())))
                ch = max(4, int(round(cw / aspect)))
                pm = self._get_pixmap(ref, cw, ch, row, "cover")
                cp = QPainterPath()
                cp.addRoundedRect(rect, 4, 4)
                p.save()
                p.setClipPath(cp)
                if pm is not None and not pm.isNull():
                    p.drawPixmap(rect, pm, QRectF(pm.rect()))
                else:
                    empty = g.images.placeholder(cw, ch)
                    p.drawPixmap(rect, empty, QRectF(empty.rect()))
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
    recrawlRequested = pyqtSignal(str, dict)      # id, artist（右键「重新抓取」）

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
        # 单击仅选中；Ctrl/Shift 可多选并一起拖入收藏夹，双击才打开详情。
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setSelectionBehavior(QAbstractItemView.SelectItems)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        # 垂直滚动条固定预留 10px 槽位（AlwaysOn）：
        # 之前用 ScrollBarAsNeeded，搜索/筛选后列表从“少量结果/空态”切回长列表时，
        # QListView 常常不重新显示滚动条（range 已 >0 却 isVisible=False，用户无法拖动，
        # 也没法确认还有更多画师）；同时滚动条显隐会改变 viewport 宽度 → 列数重排 →
        # 行数变化 → 滚动条再显隐的反馈循环。固定槽位后 viewport 宽度恒定，列数/卡片
        # 宽不会因滚动条显隐而抖动；内容不足以滚动时禁用滚动条并把滑块画成透明。
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        _vsb = self.verticalScrollBar()
        _vsb.setStyleSheet("QScrollBar::handle:vertical:disabled { background: transparent; }")
        _vsb.rangeChanged.connect(self._sync_scrollbar_state)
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
        # 「封面大小」缩放：视图基准尺寸 + 百分比；100% 时布局与旧版完全一致。
        self._zoom_percent = 100
        self._base_card_min = 228
        self._base_card_max = 340
        self._gap = 14
        self.card_w = 270
        self.card_h = 270
        self.cover_h = 178
        self.cell_w = self.card_w + self._gap
        self.cell_h = self.card_h + self._gap
        self._cols = 4
        self._last_scroll_max = -1

        self.hover_row = -1
        self.hover_button = ""
        self._press_index = QPersistentModelIndex()
        self._press_pos = QPoint()
        self._dragging = False
        self._suppress_click = False
        self._preserve_multi_selection = False
        self._pending_collapse_index = QPersistentModelIndex()
        self._empty_text = ""
        self._anchor_row = -1
        self._recalc_layout()

    # -- model / folders -----------------------------------------------------
    def _sync_scrollbar_state(self, _minimum: int = 0, maximum: int | None = None) -> None:
        """固定槽位下按需启用滚动条：无溢出时只剩透明槽位，有溢出时立即可见可拖。

        QAbstractScrollArea 在 AsNeeded 模式下的显隐判断在 model reset + 几何变化后
        并不可靠；AlwaysOn 保证槽位恒定，本方法只负责禁用/透明化空槽位。
        """
        sb = self.verticalScrollBar()
        try:
            mx = int(sb.maximum()) if maximum is None else int(maximum)
        except Exception:
            mx = 0
        self._last_scroll_max = mx
        enabled = mx > 0
        if sb.isEnabled() != enabled:
            sb.setEnabled(enabled)
        sb.setProperty("overflowing", enabled)
        # 内容刚好停在一屏时 scrollToTop 必须真正回到顶部，别留下旧滚动位置。
        if not enabled and sb.value() != 0:
            sb.setValue(0)

    def set_artists(self, items) -> None:
        self._model.set_artists(items or [])
        self.hover_row = -1
        self.hover_button = ""
        self._press_index = QPersistentModelIndex()
        self._anchor_row = -1
        self._preserve_multi_selection = False
        self._pending_collapse_index = QPersistentModelIndex()
        self.viewport().update()
        # 滚动范围可能还没完成新一轮布局：下一轮事件循环再同步一次启用状态。
        QTimer.singleShot(0, self._sync_scrollbar_state)

    def artists(self) -> list[dict]:
        return self._model.artists()

    def artist_at(self, row: int) -> dict | None:
        return self._model.artist(row)

    def set_folders(self, folders: list[dict]) -> None:
        self._folders = [dict(f) for f in (folders or []) if isinstance(f, dict)]

    def set_card_scale(self, card_min: int, card_max: int) -> None:
        """调整卡片/封面基准尺寸（兼容旧调用；同时把缩放百分比重置为 100%）。

        页面滑条使用下方的 set_zoom_scale(base_min, base_max, zoom_percent)，
        以便在 120%/80% 等未跨越旧列数阈值时卡片宽高也能真实缩放。
        """
        new_min = max(150, int(card_min))
        new_max = max(new_min, int(card_max))
        if (new_min == self._card_min and new_max == self._card_max
                and self._zoom_percent == 100
                and self._base_card_min == new_min and self._base_card_max == new_max):
            return
        anchor_row = self._capture_top_row()
        self._base_card_min = new_min
        self._base_card_max = new_max
        self._zoom_percent = 100
        self._card_min = new_min
        self._card_max = new_max
        self._recalc_layout()
        if anchor_row >= 0 and anchor_row < self._model.rowCount():
            self._restore_scroll_anchor(anchor_row)

    def set_zoom_scale(self, card_min: int, card_max: int, zoom_percent: int = 100) -> None:
        """视图基准尺寸 + 封面缩放百分比（70–150%，页面「封面大小」滑条调用）。

        - 100%：与既有布局逐像素一致（列数由 card_min 决定，卡片均分可用宽度）。
        - 非 100%：先求基准尺寸在 100% 下的实际卡片宽度（base_w），以
          ``base_w * zoom / 100`` 作为目标宽度来选择列数；随后卡片均分该列数
          的可用宽度（受缩放后的 card_max 上限约束）。这样 120% 在 1440 宽会
          从 4 列变 3 列、卡片明显变大，80% 从 4 列变 5 列、封面变小，而不是
          在旧列数内等分导致 120% 毫无变化。
        - 只重排几何，不重建模型，不丢选中/懒加载缓存，并保持滚动锚点。
        """
        try:
            z = int(round(float(zoom_percent)))
        except Exception:
            z = 100
        z = max(10, min(300, z))
        base_min = max(150, int(card_min))
        base_max = max(base_min, int(card_max))
        new_min = max(150, int(round(base_min * z / 100.0)))
        new_max = max(new_min, int(round(base_max * z / 100.0)))
        if (base_min == self._base_card_min and base_max == self._base_card_max
                and z == self._zoom_percent
                and new_min == self._card_min and new_max == self._card_max):
            return
        anchor_row = self._capture_top_row()
        self._base_card_min = base_min
        self._base_card_max = base_max
        self._zoom_percent = z
        self._card_min = new_min
        self._card_max = new_max
        self._recalc_layout()
        if anchor_row >= 0 and anchor_row < self._model.rowCount():
            self._restore_scroll_anchor(anchor_row)

    def _capture_top_row(self) -> int:
        if not self.isVisible():
            return -1
        try:
            top = self.indexAt(QPoint(2, 2))
            if top.isValid():
                return top.row()
        except Exception:
            pass
        return -1

    def _restore_scroll_anchor(self, row: int) -> None:
        """把指定画师行滚回视口顶部；缩放前后用于保持阅读位置。"""
        def restore():
            try:
                if 0 <= row < self._model.rowCount():
                    self.scrollTo(self._model.index(row, 0), QAbstractItemView.PositionAtTop)
            except Exception:
                pass
        try:
            self.executeDelayedItemsLayout()
        except Exception:
            pass
        restore()
        QTimer.singleShot(0, restore)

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
        if self._zoom_percent == 100:
            cols = max(1, int((usable + gap) // (self._card_min + gap)))
            cols = min(cols, 8)
            # QListView 按 gridSize.width()（含行末间距的整格步长）决定列数，
            # 所以把可用宽度均分，卡片宽度 = 格宽 - 间距。
            cell_w = max(1, usable // cols)
            w = cell_w - gap
            w = max(160, min(self._card_max, w))
        else:
            # 以基准在 100% 下的实际卡片宽度为标尺，按缩放比例选列数。宽屏
            # 上缩小封面时列数随可用宽增加，但每张卡至少保留 ~216px（可完整
            # 显示「头像/名 + 置顶/收藏图标」与 3 列封面），防止 2560@70% 被切成
            # 11 列窄条后把画师名省略成「缩放画师…」。
            base_cols = max(1, int((usable + gap) // (self._base_card_min + gap)))
            base_cols = min(base_cols, 8)
            base_cell_w = max(1, usable // base_cols)
            base_w = max(160, min(self._base_card_max, max(1, base_cell_w - gap)))
            target_w = max(140, int(round(base_w * self._zoom_percent / 100.0)))
            max_cols = 12 if usable >= 1600 else 8
            max_cols = min(max_cols, max(1, int(usable // 216)))
            cols = max(1, int((usable + gap) // (target_w + gap)))
            cols = min(cols, max_cols)
            cell_w = max(1, usable // cols)
            w = max(150, min(self._card_max, max(1, cell_w - gap)))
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
    def _select_only(self, idx: QModelIndex) -> None:
        # 鼠标按下时保存的是 QPersistentModelIndex；QItemSelectionModel.select()
        # 只接受普通 QModelIndex，传 Persistent 会被 PyQt5 以 TypeError 拒绝。
        if isinstance(idx, QPersistentModelIndex):
            idx = QModelIndex(idx)
        sm = self.selectionModel()
        sm.select(idx, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
        sm.setCurrentIndex(idx, QItemSelectionModel.NoUpdate)
        self._anchor_row = idx.row()

    def _toggle_select(self, idx: QModelIndex) -> None:
        sm = self.selectionModel()
        sm.select(idx, QItemSelectionModel.Toggle | QItemSelectionModel.Rows)
        sm.setCurrentIndex(idx, QItemSelectionModel.NoUpdate)
        self._anchor_row = idx.row()

    def _select_range(self, idx: QModelIndex) -> None:
        anchor = self._anchor_row if 0 <= self._anchor_row < self._model.rowCount() else idx.row()
        lo, hi = sorted((anchor, idx.row()))
        sel = QItemSelection(self._model.index(lo, 0), self._model.index(hi, 0))
        sm = self.selectionModel()
        sm.select(sel, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
        sm.setCurrentIndex(idx, QItemSelectionModel.NoUpdate)

    def selected_ids(self) -> list[str]:
        """当前选中的画师 id（按网格行顺序去重）。"""
        rows = sorted({i.row() for i in self.selectionModel().selectedRows()})
        out: list[str] = []
        for row in rows:
            artist = self._model.artist(row) or {}
            aid = str(artist.get("id") or "")
            if aid and aid not in out:
                out.append(aid)
        return out

    def _row_for_id(self, aid: str) -> int:
        for i, artist in enumerate(self._model.artists()):
            if str((artist or {}).get("id") or "") == str(aid):
                return i
        return -1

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
                mods = ev.modifiers()
                if (mods & Qt.ShiftModifier) and self._anchor_row >= 0:
                    self._select_range(idx)
                elif mods & Qt.ControlModifier:
                    self._toggle_select(idx)
                else:
                    # 多选后直接从某张已选中的封面开始拖：按下时保留整组选择，
                    # 让 mouseMove/startDrag 能把全部选中项带走；若只是单击（没
                    # 有发生拖动），在 release 时再收拢成单选。此前按下即
                    # `_select_only`，因此无论多选多少张，拖出去永远只有一张。
                    selected_now = self.selected_ids()
                    if len(selected_now) > 1 and self.selectionModel().isSelected(idx):
                        self._pending_collapse_index = QPersistentModelIndex(idx)
                        self._preserve_multi_selection = True
                        self.selectionModel().setCurrentIndex(idx, QItemSelectionModel.NoUpdate)
                    else:
                        self._pending_collapse_index = QPersistentModelIndex()
                        self._preserve_multi_selection = False
                        self._select_only(idx)
                self._press_index = QPersistentModelIndex(idx)
                self._press_pos = ev.pos()
                self._dragging = False
                self._suppress_click = False
                self.viewport().update()
                ev.accept()
                return
            if kind == "":
                self.selectionModel().clearSelection()
                self._anchor_row = -1
                self._press_index = QPersistentModelIndex()
                self._pending_collapse_index = QPersistentModelIndex()
                self._preserve_multi_selection = False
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
                # 右键点在未选中项上：先单选它；点在已选中的多选内：保留多选。
                if not self.selectionModel().isSelected(idx):
                    self._select_only(idx)
                else:
                    self.selectionModel().setCurrentIndex(idx, QItemSelectionModel.NoUpdate)
            ev.accept()
            return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        pos = ev.pos()
        if (ev.buttons() & Qt.LeftButton) and self._press_index.isValid() and not self._dragging:
            if (pos - self._press_pos).manhattanLength() >= QApplication.startDragDistance():
                self._dragging = True
                self._preserve_multi_selection = False
                self._pending_collapse_index = QPersistentModelIndex()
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
            # 单击只负责选中；打开详情只由双击 / Enter / 右键菜单触发。
            # 从多选中的某张卡片按下但未拖动：释放时收拢为这一张（与资源管理器一致）。
            if self._preserve_multi_selection and self._pending_collapse_index.isValid():
                collapse_idx = QModelIndex(self._pending_collapse_index)
                if collapse_idx.isValid():
                    self._select_only(collapse_idx)
            self._preserve_multi_selection = False
            self._pending_collapse_index = QPersistentModelIndex()
            self._suppress_click = False
            self._press_index = QPersistentModelIndex()
            ev.accept()
            return
        super().mouseReleaseEvent(ev)

    def mouseDoubleClickEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            idx, kind = self._hit(ev.pos())
            if kind == "card" and idx is not None and idx.isValid():
                self._select_only(idx)
                artist = self._model.artist(idx.row()) or {}
                self.artistActivated.emit(str(artist.get("id") or ""), artist)
                self._press_index = QPersistentModelIndex()
                self._suppress_click = True
                ev.accept()
                return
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
        press_row = self._press_index.row()
        selected = self.selected_ids()
        selected_rows = [self._row_for_id(aid) for aid in selected]
        selected_rows = [r for r in selected_rows if r >= 0]
        if not selected:
            artist = self._model.artist(press_row) or {}
            aid = str(artist.get("id") or "")
            if aid:
                selected = [aid]
                selected_rows = [press_row]
        ids = [str((self._model.artist(r) or {}).get("id") or "") for r in selected_rows]
        ids = [aid for aid in ids if aid]
        if not ids:
            return
        mime = QMimeData()
        if len(ids) == 1:
            mime.setData(MIME_ARTIST, QByteArray(ids[0].encode("utf-8")))
            mime.setText(ids[0])
        else:
            # 多选一起拖动：新 MIME 携带 JSON 数组；不同时写单值 MIME，避免旧逻辑只移动一个。
            mime.setData(MIME_ARTISTS, QByteArray(json.dumps(ids, ensure_ascii=False).encode("utf-8")))
            mime.setText("%d 位画师" % len(ids))
        drag = QDrag(self)
        drag.setMimeData(mime)
        try:
            first_row = selected_rows[0] if selected_rows else press_row
            rect = self._card_rect(self._model.index(first_row, 0))
            shot = self.viewport().grab(rect)
            if not shot.isNull():
                scaled = shot.scaled(190, int(190 * self.card_h / max(1, self.card_w)), Qt.KeepAspectRatio, Qt.SmoothTransformation)
                pix = QPixmap(scaled)
                if len(ids) > 1:
                    dp = QPainter(pix)
                    dp.setRenderHint(QPainter.Antialiasing, True)
                    label = "%d 位" % len(ids)
                    dp.setFont(app_font(9.0, QFont.DemiBold))
                    fm = dp.fontMetrics()
                    bw = fm.horizontalAdvance(label) + 18
                    bh = 24
                    br = QRectF(pix.width() - bw - 6, 6, bw, bh)
                    dp.setPen(Qt.NoPen)
                    dp.setBrush(QColor(C["accent"]))
                    dp.drawRoundedRect(br, 8, 8)
                    dp.setPen(QColor("#ffffff"))
                    dp.drawText(br, Qt.AlignCenter, label)
                    dp.end()
                drag.setPixmap(pix)
                drag.setHotSpot(QPoint(28, 28))
        except Exception:
            pass
        drag.exec_(Qt.MoveAction)

    # -- keyboard ------------------------------------------------------------
    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key_A and (ev.modifiers() & Qt.ControlModifier):
            self.selectAll()
            ev.accept()
            return
        if ev.key() == Qt.Key_Escape:
            self.selectionModel().clearSelection()
            self._anchor_row = -1
            ev.accept()
            return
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
            idx = self.currentIndex()
        if not idx.isValid():
            return
        artist = self._model.artist(idx.row()) or {}
        artist_id = str(artist.get("id") or "")
        if not self.selectionModel().isSelected(idx):
            self._select_only(idx)
        self.selectionModel().setCurrentIndex(idx, QItemSelectionModel.NoUpdate)
        menu = QMenu(self)
        a_open = menu.addAction("打开画师档案")
        a_recrawl = menu.addAction("重新抓取")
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
        elif chosen is a_recrawl:
            self.recrawlRequested.emit(artist_id, artist)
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
