"""原生图片查看器：大图浏览、缩放平移、复制与底部鸟瞰图。

``ImageViewerDialog(shell, items, index=0)`` 是一个独立、自包含的模态 QDialog；
也可以用 ``ImageViewerDialog(shell, items, index, embedded=True, parent=host)``（或
构造后调用 ``prepare_embedded(host)``）作为已有窗口里的子控件显示：不创建顶层窗口、
不进入模态循环，由 host 的布局撑满，关闭时仍走 ``reject() -> done() -> _shutdown()`` 并发
``closed`` 信号（与 QDialog 的 ``finished`` 一样只发一次）。

* 本地原图优先（``shell.images.local_path``），缺失时回退 ``shell.images.url_for`` 下载；
* 解码、EXIF 旋转与首次缩放全部在后台线程完成，界面线程只做 QPixmap 转换与绘制；
* 滚轮以鼠标位置为中心缩放，放大后可拖动平移，双击在适应窗口与 1:1 间切换；
* “复制图片”把原始分辨率 QImage（拿不到时用当前缩放结果）写入系统剪贴板；
* 底部“鸟瞰图”使用 ``shell.images.pixmap(..., 80, 80, cb, owner=self)`` 懒加载。
* 舞台左右两侧浮动“上一张 / 下一张”按钮，边界时禁用，与键盘 ←/→ 共用 go_prev/go_next。

本模块不依赖页面/状态结构，只使用 ``shell.images``、``shell.toast``、
``shell.open_url`` 与（若存在）``shell.run_async``。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import traceback
from pathlib import Path
from typing import Any

import requests
from PyQt5.QtCore import (
    QBuffer, QByteArray, QEvent, QIODevice, QObject, QPoint, QPointF, QRectF,
    QRunnable, QSize, Qt, QThreadPool, QTimer, QUrl, pyqtSignal,
)
from PyQt5.QtGui import (
    QColor, QFont, QImage, QImageReader, QMovie, QPainter, QPainterPath, QPen, QPixmap,
)
from PyQt5.QtWidgets import (
    QAbstractButton, QApplication, QDialog, QFrame, QHBoxLayout, QLabel,
    QPushButton, QScrollArea, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget,
)

from ..theme import app_font

try:  # Optional at import time: the static viewer must keep working without QtMultimedia.
    from PyQt5.QtMultimedia import QMediaContent, QMediaPlayer
    from PyQt5.QtMultimediaWidgets import QVideoWidget
    _VIDEO_IMPORT_ERROR = ""
except Exception as _video_exc:  # noqa: BLE001
    QMediaContent = None
    QMediaPlayer = None
    QVideoWidget = None
    _VIDEO_IMPORT_ERROR = str(_video_exc) or _video_exc.__class__.__name__

__all__ = ["ImageViewerDialog"]


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

_MARGIN_X = 28.0
_MARGIN_TOP = 16.0
_MARGIN_BOTTOM = 68.0
_MAX_ACTIVE_LOADS = 2
_MAX_CACHED_FRAMES = 8
_THUMB = 80
_TILE = 88
_TILE_GAP = 8
_VIDEO_EXTS = (".webm", ".mp4")
_FFMPEG_DEFAULT_PATHS = (
    r"D:\UsefulSoftware\ffmpeg-2025-09-01-git-3ea6c2fe25-essentials_build\bin\ffmpeg.exe",
    r"C:\ffmpeg\bin\ffmpeg.exe",
    r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
)
_VIDEO_FALLBACK_FILTER = (
    "fps=15,scale=w='min(960,iw)':h=-2:flags=lanczos,"
    "split[s0][s1];[s0]palettegen=max_colors=160[p];"
    "[s1][p]paletteuse=dither=bayer:bayer_scale=4"
)

_SOURCE_NAMES = {
    "pixiv": "Pixiv",
    "xhs": "小红书",
    "xiaohongshu": "小红书",
    "twitter": "X / Twitter",
    "x": "X / Twitter",
    "bilibili": "哔哩哔哩",
    "weibo": "微博",
    "artstation": "ArtStation",
    "eagle": "Eagle",
}


def _s(work: dict, key: str) -> str:
    value = work.get(key) if isinstance(work, dict) else None
    if value is None:
        return ""
    return str(value).strip()


def _http_url(value: Any) -> str:
    text = str(value or "").strip()
    if text.startswith("http://") or text.startswith("https://"):
        return text
    return ""


def _short_error(exc: BaseException) -> str:
    text = str(exc).strip() or exc.__class__.__name__
    if len(text) > 160:
        text = text[:157] + "…"
    return text


def _counter(index: int, total: int) -> str:
    digits = max(2, len(str(max(1, total))))
    return f"{index + 1:0{digits}d} / {total:0{digits}d}"


def _title_of(work: dict, idx: int) -> str:
    title = _s(work, "title")
    if title:
        return title
    key = _s(work, "key")
    if key:
        return key
    return f"未命名作品 #{idx + 1}"


def _source_of(work: dict) -> str:
    raw = _s(work, "source_label") or _s(work, "source")
    if not raw:
        return "本地"
    return _SOURCE_NAMES.get(raw.lower(), raw)


def _is_video_path(value: Any) -> bool:
    """True for local/remote .webm/.mp4 references (query and fragment ignored)."""
    text = str(value or "").strip()
    if not text:
        return False
    if text.startswith("http://") or text.startswith("https://"):
        try:
            text = QUrl(text).path()
        except Exception:
            pass
    text = text.split("?", 1)[0].split("#", 1)[0].lower()
    return text.endswith(_VIDEO_EXTS)


def _is_video_item(work: Any) -> bool:
    if not isinstance(work, dict):
        return False
    if work.get("is_video") or str(work.get("media_type") or "").lower() == "video":
        return True
    return _is_video_path(work.get("image"))


def _find_ffmpeg() -> str:
    """Locate ffmpeg for the optional animated-GIF fallback (never required)."""
    env = os.environ.get("FFMPEG_BIN", "").strip()
    if env and os.path.isfile(env):
        return env
    for cand in _FFMPEG_DEFAULT_PATHS:
        if os.path.isfile(cand):
            return cand
    return shutil.which("ffmpeg") or ""


def _video_to_gif(src_path: str, out_dir: str) -> dict:
    """Background-safe conversion of a short video to an animated GIF for QMovie."""
    ffmpeg = _find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("未找到备用解码器（ffmpeg）")
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, "anim.gif")
    cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", src_path,
        "-vf", _VIDEO_FALLBACK_FILTER, "-loop", "0", out,
    ]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=45,
            creationflags=flags,
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError("备用解码超时（视频可能过长）")
    if proc.returncode != 0 or not os.path.isfile(out) or os.path.getsize(out) < 64:
        tail = (proc.stderr or b"").decode("utf-8", "replace").strip().splitlines()
        raise RuntimeError(tail[-1] if tail else "视频无法转码")
    return {"gif": out, "dir": out_dir}


def _round_path(rect: QRectF, radius: float) -> QPainterPath:
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    return path


# ---------------------------------------------------------------------------
# async fallback (used only when a shell without run_async is supplied)
# ---------------------------------------------------------------------------

class _FallbackSignals(QObject):
    done = pyqtSignal(object)
    failed = pyqtSignal(object)


class _FallbackTask(QRunnable):
    def __init__(self, fn, signals: _FallbackSignals):
        super().__init__()
        self._fn = fn
        self._signals = signals

    def run(self) -> None:  # noqa: D401 - QRunnable
        try:
            result = self._fn()
        except Exception as exc:  # noqa: BLE001
            self._signals.failed.emit(exc)
        else:
            self._signals.done.emit(result)


def _alive(widget: QWidget | None) -> bool:
    if widget is None:
        return True
    try:
        import sip

        return not sip.isdeleted(widget)
    except Exception:
        try:
            return bool(widget)
        except Exception:
            return False


# ---------------------------------------------------------------------------
# label / spinner / thumbnail widgets
# ---------------------------------------------------------------------------

class _ElidedLabel(QLabel):
    """A single-line label that elides its text without changing the tooltip."""

    def __init__(self, text: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self._full = text or ""
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.setMinimumWidth(60)
        self.setTextFormat(Qt.PlainText)
        self.setFullText(self._full)

    def fullText(self) -> str:
        return self._full

    def setFullText(self, text: str) -> None:
        self._full = text or ""
        self.setAccessibleName(self._full)
        self.setToolTip(self._full)
        self._refresh()

    def _refresh(self) -> None:
        width = max(20, int(self.width()) - 2)
        shown = self.fontMetrics().elidedText(self._full, Qt.ElideRight, width)
        if self.text() != shown:
            self.setText(shown)

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        self._refresh()

    def changeEvent(self, ev) -> None:
        super().changeEvent(ev)
        if ev.type() in (QEvent.FontChange, QEvent.StyleChange, QEvent.Polish):
            self._refresh()


class _Spinner(QWidget):
    """Small blue arc spinner, painted only while visible."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedSize(38, 38)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._angle = 0
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._advance)
        self.hide()

    def _advance(self) -> None:
        self._angle = (self._angle + 7) % 360
        self.update()

    def showEvent(self, ev) -> None:
        super().showEvent(ev)
        self._timer.start()

    def hideEvent(self, ev) -> None:
        self._timer.stop()
        super().hideEvent(ev)

    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.translate(self.width() / 2.0, self.height() / 2.0)
        p.rotate(self._angle)
        box = QRectF(-13, -13, 26, 26)
        track = QPen(QColor("#2a3140"), 3.0)
        track.setCapStyle(Qt.RoundCap)
        p.setPen(track)
        p.drawArc(box, 0, 360 * 16)
        arc = QPen(QColor("#5b9cff"), 3.2)
        arc.setCapStyle(Qt.RoundCap)
        p.setPen(arc)
        p.drawArc(box, 30 * 16, 250 * 16)
        p.end()


class _ThumbTile(QAbstractButton):
    """An 88x88 cover thumbnail with a blue highlight for the active item."""

    def __init__(self, index: int, tooltip: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.index = index
        self._pixmap: QPixmap | None = None
        self._failed = False
        self._active = False
        self._hover = False
        self.setFixedSize(_TILE, _TILE)
        self.setFocusPolicy(Qt.NoFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover, True)
        self.setToolTip(tooltip)
        self.setAccessibleName(f"第 {index + 1} 张缩略图")
        self.setAccessibleDescription(tooltip)

    def set_thumb(self, pixmap: QPixmap | None) -> None:
        if pixmap is None or (hasattr(pixmap, "isNull") and pixmap.isNull()):
            self._pixmap = None
            self._failed = True
        else:
            self._pixmap = pixmap
            self._failed = False
        self.update()

    def set_active(self, active: bool) -> None:
        active = bool(active)
        if active != self._active:
            self._active = active
            self.update()

    def enterEvent(self, ev) -> None:
        self._hover = True
        self.update()
        super().enterEvent(ev)

    def leaveEvent(self, ev) -> None:
        self._hover = False
        self.update()
        super().leaveEvent(ev)

    def _draw_placeholder(self, p: QPainter, rect: QRectF) -> None:
        p.save()
        p.setClipPath(_round_path(rect, 10))
        g = QColor("#1c2026")
        g2 = QColor("#14171b")
        p.fillRect(rect, g)
        p.fillRect(rect.adjusted(0, rect.height() * 0.55, 0, 0), g2)
        pen = QPen(QColor("#3d4654"), 1.6)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        cx = rect.center().x()
        cy = rect.center().y() - (3 if self._failed else 0)
        if self._failed:
            p.setPen(QPen(QColor("#5b6472"), 1.6))
            p.drawRoundedRect(QRectF(cx - 13, cy - 10, 26, 19), 3, 3)
            p.drawLine(QPointF(cx - 8, cy + 5), QPointF(cx + 8, cy - 6))
        else:
            p.drawRoundedRect(QRectF(cx - 13, cy - 10, 26, 19), 3, 3)
            p.drawEllipse(QPointF(cx + 6.5, cy - 4.5), 2.3, 2.3)
            p.drawPolyline(QPointF(cx - 9, cy + 3), QPointF(cx - 2, cy - 2),
                           QPointF(cx + 2, cy + 1), QPointF(cx + 9, cy - 4))
        p.restore()
        if self._failed:
            p.save()
            f = app_font(8.5)
            p.setFont(f)
            p.setPen(QColor("#7d8592"))
            p.drawText(QRectF(rect.x(), rect.y() + rect.height() - 22, rect.width(), 18),
                       Qt.AlignHCenter | Qt.AlignVCenter, "无法预览")
            p.restore()

    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        img_rect = QRectF(4, 4, _THUMB, _THUMB)
        ring_rect = QRectF(1.6, 1.6, self.width() - 3.2, self.height() - 3.2)

        if self._pixmap is not None:
            p.save()
            p.setClipPath(_round_path(img_rect, 10))
            p.drawPixmap(img_rect.toRect(), self._pixmap)
            if self.isDown():
                p.fillRect(img_rect, QColor(0, 0, 0, 58))
            elif self._hover and not self._active:
                p.fillRect(img_rect, QColor(255, 255, 255, 12))
            p.restore()
        else:
            self._draw_placeholder(p, img_rect)
            if self.isDown():
                p.fillRect(img_rect, QColor(0, 0, 0, 45))

        if self._active:
            pen = QPen(QColor("#5b9cff"), 2.2)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(ring_rect, 11.5, 11.5)
        elif self._hover:
            pen = QPen(QColor("#78859a"), 1.4)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(3.7, 3.7, 80.6, 80.6), 9.5, 9.5)
        p.end()

    def sizeHint(self) -> QSize:
        return QSize(_TILE, _TILE)


class _ThumbStrip(QScrollArea):
    """Horizontal bottom strip: wheel scrolls, arrows/keys center the active tile."""

    tileClicked = pyqtSignal(int)
    scrolled = pyqtSignal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("viewerThumbStrip")
        self.setFrameShape(QFrame.NoFrame)
        self.setWidgetResizable(False)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setFocusPolicy(Qt.NoFocus)
        self.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.viewport().setAutoFillBackground(False)

        self._holder = QWidget()
        self._holder.setObjectName("viewerThumbHolder")
        self._holder.setAttribute(Qt.WA_StyledBackground, False)
        self._holder.setAutoFillBackground(False)
        self._holder.setFixedHeight(_TILE)
        self._layout = QHBoxLayout(self._holder)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(_TILE_GAP)
        self._layout.addStretch(1)
        self.setWidget(self._holder)

        self._tiles: list[_ThumbTile] = []
        self.setStyleSheet(
            """
            QScrollArea#viewerThumbStrip { background: transparent; border: none; }
            QScrollArea#viewerThumbStrip > QWidget > QWidget { background: transparent; }
            QWidget#viewerThumbHolder { background: transparent; }
            QScrollBar:horizontal { background: transparent; height: 7px; margin: 3px 0 0 0; }
            QScrollBar::handle:horizontal {
                background: #3a404a; min-width: 38px; border-radius: 2px;
            }
            QScrollBar::handle:horizontal:hover { background: #566172; }
            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
                width: 0; height: 0; background: none; border: none;
            }
            QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
                background: transparent;
            }
            """
        )
        self.horizontalScrollBar().valueChanged.connect(self._value_changed)

    def add_tiles(self, tiles: list[_ThumbTile]) -> None:
        self._tiles = list(tiles)
        for tile in self._tiles:
            self._layout.insertWidget(self._layout.count() - 1, tile)
            tile.clicked.connect(lambda _checked=False, i=tile.index: self.tileClicked.emit(i))
        self._sync_width()

    def tiles(self) -> list[_ThumbTile]:
        return list(self._tiles)

    def _content_width(self) -> int:
        n = len(self._tiles)
        if n <= 0:
            return 0
        return n * _TILE + (n - 1) * _TILE_GAP

    def _sync_width(self) -> None:
        vp = max(1, self.viewport().width())
        self._holder.setFixedWidth(max(vp, self._content_width()))
        try:
            self._layout.activate()
        except Exception:
            pass

    def _value_changed(self, _value) -> None:
        self.scrolled.emit()

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        self._sync_width()
        self.scrolled.emit()

    def scroll_to_index(self, index: int, center: bool = True) -> None:
        """Scroll the strip (never the page) so the active tile is visible."""
        if not self._tiles or index < 0 or index >= len(self._tiles):
            return
        self._sync_width()
        vp = max(1, self.viewport().width())
        content = self._content_width()
        bar = self.horizontalScrollBar()
        max_value = max(0, content - vp)
        try:
            max_value = max(0, min(max_value, bar.maximum() if bar.maximum() > 0 else max_value))
        except Exception:
            pass
        tile_x = index * (_TILE + _TILE_GAP)
        if center:
            target = int(tile_x + _TILE / 2.0 - vp / 2.0)
        else:
            target = int(tile_x - 16)
        target = max(0, min(target, max_value))
        bar.setValue(target)

    def wheelEvent(self, ev) -> None:
        delta = ev.angleDelta().y()
        if delta == 0:
            delta = ev.angleDelta().x()
        if delta:
            bar = self.horizontalScrollBar()
            step = int(-delta / 120.0 * 190)
            if step == 0:
                step = -1 if delta > 0 else 1
            bar.setValue(bar.value() + step)
            ev.accept()
            return
        super().wheelEvent(ev)


# ---------------------------------------------------------------------------
# stage: image canvas, zoom, pan, overlays
# ---------------------------------------------------------------------------

class _StageWidget(QWidget):
    zoomChanged = pyqtSignal(float)
    retryRequested = pyqtSignal()
    detailNeeded = pyqtSignal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("viewerStage")
        self.setMinimumSize(320, 210)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_OpaquePaintEvent, False)

        self._pixmap: QPixmap | None = None
        self._detail_pixmap: QPixmap | None = None
        self._frame_w = 0       # original image dimensions; _scale is relative to these
        self._frame_h = 0
        self._detail_requested = False
        self._state = "empty"          # empty | loading | ready | error
        self._scale = 1.0
        self._fit_scale = 1.0
        self._min_zoom = 0.25
        self._max_zoom = 8.0
        self._pan = QPointF(0.0, 0.0)
        self._mode = "fit"             # fit | fit_width | actual | custom
        self._dragging = False
        self._drag_start = QPointF()
        self._drag_pan = QPointF()
        self._zoom_bar: QWidget | None = None
        self._error_retry = True
        self._error_text = ""

        self._spinner = _Spinner(self)
        self._message = QLabel(self)
        self._message.setObjectName("viewerStageMessage")
        self._message.setAlignment(Qt.AlignCenter)
        self._message.setWordWrap(True)
        self._message.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._message.hide()
        self._retry_btn = QPushButton("重试", self)
        self._retry_btn.setObjectName("viewerRetry")
        self._retry_btn.setCursor(Qt.PointingHandCursor)
        self._retry_btn.setAutoDefault(False)
        self._retry_btn.setDefault(False)
        self._retry_btn.setFixedHeight(34)
        self._retry_btn.setMinimumWidth(82)
        self._retry_btn.setToolTip("重新加载当前图片")
        self._retry_btn.clicked.connect(self.retryRequested.emit)
        self._retry_btn.hide()

    # -- public-ish state -----------------------------------------------------
    @property
    def state(self) -> str:
        return self._state

    @property
    def scale(self) -> float:
        return self._scale

    @property
    def fit_scale(self) -> float:
        return self._fit_scale

    @property
    def min_zoom(self) -> float:
        return self._min_zoom

    @property
    def max_zoom(self) -> float:
        return self._max_zoom

    @property
    def pan(self) -> QPointF:
        return QPointF(self._pan)

    def has_image(self) -> bool:
        return self._pixmap is not None and self._state == "ready"

    def has_detail(self) -> bool:
        return self._detail_pixmap is not None and not self._detail_pixmap.isNull()

    def needs_detail(self) -> bool:
        """True when the cached display frame would be upscaled beyond native pixels."""
        if self._pixmap is None or not self.has_image():
            return False
        fw = max(1, self._frame_w or self._pixmap.width())
        base_w = max(1, self._pixmap.width())
        if fw <= base_w * 1.02:
            return False  # display frame already has full original resolution
        try:
            dpr = float(self.devicePixelRatioF() or 1.0)
        except Exception:
            dpr = 1.0
        return (fw * self._scale * dpr) > base_w * 1.04

    def set_detail_pixmap(self, pixmap: QPixmap | None) -> None:
        if pixmap is not None and not pixmap.isNull():
            self._detail_pixmap = pixmap
            self._detail_requested = True
        else:
            self._detail_pixmap = None
            self._detail_requested = False
        self.update()

    def _emit_detail_needed(self) -> None:
        if self._detail_pixmap is None and self.has_image() and self.needs_detail():
            self.detailNeeded.emit()

    def set_zoom_bar(self, bar: QWidget) -> None:
        self._zoom_bar = bar
        self._place_zoom_bar()

    # -- geometry -------------------------------------------------------------
    def _fit_rect(self) -> QRectF:
        w = max(40.0, self.width() - 2.0 * _MARGIN_X)
        h = max(40.0, self.height() - _MARGIN_TOP - _MARGIN_BOTTOM)
        return QRectF(_MARGIN_X, _MARGIN_TOP, w, h)

    def _center(self) -> QPointF:
        return self._fit_rect().center()

    def _update_limits(self) -> None:
        if self._pixmap is None or self._pixmap.isNull():
            self._fit_scale = 1.0
            self._min_zoom = 0.25
            self._max_zoom = 8.0
            return
        fr = self._fit_rect()
        pw = max(1, self._frame_w or self._pixmap.width())
        ph = max(1, self._frame_h or self._pixmap.height())
        fit = min(fr.width() / pw, fr.height() / ph)
        fit = max(0.01, fit)
        self._fit_scale = min(self._max_zoom, fit)
        self._min_zoom = min(0.25, self._fit_scale)
        self._max_zoom = 8.0

    def _clamp_scale(self, value: float) -> float:
        return max(self._min_zoom, min(self._max_zoom, float(value)))

    def _image_rect(self) -> QRectF:
        if self._pixmap is None:
            return QRectF()
        c = self._center()
        fw = max(1, self._frame_w or self._pixmap.width())
        fh = max(1, self._frame_h or self._pixmap.height())
        sw = fw * self._scale
        sh = fh * self._scale
        return QRectF(c.x() + self._pan.x() - sw / 2.0,
                      c.y() + self._pan.y() - sh / 2.0, sw, sh)

    def _clamp_pan(self) -> None:
        if self._pixmap is None:
            self._pan = QPointF(0.0, 0.0)
            return
        fr = self._fit_rect()
        fw = max(1, self._frame_w or self._pixmap.width())
        fh = max(1, self._frame_h or self._pixmap.height())
        sw = fw * self._scale
        sh = fh * self._scale
        max_x = max(0.0, (sw - fr.width()) / 2.0)
        max_y = max(0.0, (sh - fr.height()) / 2.0)
        self._pan = QPointF(max(-max_x, min(max_x, self._pan.x())),
                            max(-max_y, min(max_y, self._pan.y())))

    def pannable(self) -> bool:
        if not self.has_image():
            return False
        fr = self._fit_rect()
        fw = max(1, self._frame_w or self._pixmap.width())
        fh = max(1, self._frame_h or self._pixmap.height())
        return (fw * self._scale > fr.width() + 1.0 or
                fh * self._scale > fr.height() + 1.0)

    def _update_cursor(self) -> None:
        if self._dragging:
            self.setCursor(Qt.ClosedHandCursor)
        elif self.pannable():
            self.setCursor(Qt.OpenHandCursor)
        else:
            self.setCursor(Qt.ArrowCursor)

    def _place_zoom_bar(self) -> None:
        bar = self._zoom_bar
        if bar is None:
            return
        bar.adjustSize()
        x = max(8, (self.width() - bar.width()) // 2)
        y = max(8, self.height() - bar.height() - 12)
        bar.move(x, y)
        bar.raise_()

    def _reposition_overlays(self) -> None:
        w, h = self.width(), self.height()
        self._place_zoom_bar()
        if self._state == "loading":
            self._spinner.move((w - self._spinner.width()) // 2, max(6, h // 2 - 48))
            mw = min(560, max(180, w - 80))
            self._message.setFixedWidth(mw)
            self._message.adjustSize()
            self._message.move((w - mw) // 2, max(6, h // 2 + 2))
        elif self._state in ("error", "empty"):
            mw = min(600, max(180, w - 80))
            self._message.setFixedWidth(mw)
            self._message.adjustSize()
            mh = max(30, self._message.height())
            total = mh + (46 if self._retry_btn.isVisible() else 0)
            top = max(8, h // 2 - total // 2 - 10)
            self._message.setGeometry((w - mw) // 2, top, mw, mh)
            self._retry_btn.move((w - self._retry_btn.width()) // 2, top + mh + 12)

    def _refresh_overlay(self) -> None:
        loading = self._state == "loading"
        error = self._state == "error"
        empty = self._state == "empty"
        self._spinner.setVisible(loading)
        self._message.setVisible(loading or error or empty)
        self._retry_btn.setVisible(error and self._error_retry)
        self._reposition_overlays()
        self.update()

    # -- states ---------------------------------------------------------------
    def show_loading(self, text: str = "正在加载原图…") -> None:
        self._pixmap = None
        self._detail_pixmap = None
        self._frame_w = self._frame_h = 0
        self._detail_requested = False
        self._state = "loading"
        self._scale = 1.0
        self._pan = QPointF(0.0, 0.0)
        self._mode = "fit"
        self._spinner.show()
        self._spinner.raise_()
        self._message.setText(text)
        self._message.setStyleSheet("")
        self._message.raise_()
        self._refresh_overlay()
        self._update_cursor()

    def show_error(self, message: str, retry: bool = True) -> None:
        self._pixmap = None
        self._detail_pixmap = None
        self._frame_w = self._frame_h = 0
        self._detail_requested = False
        self._state = "error"
        self._error_retry = bool(retry)
        self._error_text = message or "未知错误"
        self._message.setText("原图加载失败\n%s\n\n可点击“重试”，或切换其他图片" % self._error_text)
        self._message.setStyleSheet("color: #c9ced8; font-size: 13px;")
        self._message.raise_()
        self._retry_btn.raise_()
        self._refresh_overlay()
        self._update_cursor()

    def show_empty(self, message: str = "该作品没有可显示的图片") -> None:
        self._pixmap = None
        self._detail_pixmap = None
        self._frame_w = self._frame_h = 0
        self._detail_requested = False
        self._state = "empty"
        self._error_retry = False
        self._message.setText(message)
        self._message.setStyleSheet("color: #9aa1ad; font-size: 14px;")
        self._message.raise_()
        self._refresh_overlay()
        self._update_cursor()

    def set_image(self, pixmap: QPixmap | None, frame_size: tuple[int, int] | None = None,
                  detail_pixmap: QPixmap | None = None) -> None:
        if pixmap is None or pixmap.isNull():
            self.show_empty()
            return
        self._pixmap = pixmap
        self._frame_w = int(frame_size[0]) if frame_size and frame_size[0] else pixmap.width()
        self._frame_h = int(frame_size[1]) if frame_size and frame_size[1] else pixmap.height()
        if detail_pixmap is not None and not detail_pixmap.isNull():
            self._detail_pixmap = detail_pixmap
            self._detail_requested = True
        else:
            self._detail_pixmap = None
            self._detail_requested = False
        self._state = "ready"
        self._update_limits()
        self._mode = "fit"
        self._scale = self._fit_scale
        self._pan = QPointF(0.0, 0.0)
        self._dragging = False
        self._refresh_overlay()
        self._update_cursor()
        self.zoomChanged.emit(self._scale)
        self.update()

    def clear_for_close(self) -> None:
        self._dragging = False
        self._detail_pixmap = None
        self._spinner.hide()
        self._retry_btn.hide()
        self._message.hide()

    # -- zoom / pan -----------------------------------------------------------
    def _set_scale_at(self, cursor: QPointF, new_scale: float) -> None:
        if self._pixmap is None or not self.has_image():
            return
        old = self._scale
        new = self._clamp_scale(new_scale)
        if abs(new - old) < 1e-9:
            return
        c = self._center()
        fw = max(1, self._frame_w or self._pixmap.width())
        fh = max(1, self._frame_h or self._pixmap.height())
        ix = (cursor.x() - (c.x() + self._pan.x() - fw * old / 2.0)) / old
        iy = (cursor.y() - (c.y() + self._pan.y() - fh * old / 2.0)) / old
        self._scale = new
        self._pan = QPointF(
            cursor.x() - c.x() + fw * new / 2.0 - ix * new,
            cursor.y() - c.y() + fh * new / 2.0 - iy * new,
        )
        if abs(new - self._fit_scale) <= 1e-6:
            self._mode = "fit"
        elif abs(new - 1.0) <= 1e-6:
            self._mode = "actual"
        else:
            self._mode = "custom"
        self._clamp_pan()
        if self._detail_pixmap is None:
            self._detail_requested = False
        self._update_cursor()
        self.zoomChanged.emit(self._scale)
        self.update()

    def zoom_by(self, factor: float, cursor: QPointF | None = None) -> None:
        if not self.has_image():
            return
        anchor = QPointF(cursor) if cursor is not None else self._center()
        self._set_scale_at(anchor, self._scale * factor)

    def fit_window(self) -> None:
        if not self.has_image():
            return
        self._update_limits()
        self._mode = "fit"
        self._scale = self._fit_scale
        self._pan = QPointF(0.0, 0.0)
        if self._detail_pixmap is None:
            self._detail_requested = False
        self._update_cursor()
        self.zoomChanged.emit(self._scale)
        self.update()

    def fit_width(self) -> None:
        if not self.has_image():
            return
        self._update_limits()
        fr = self._fit_rect()
        fw = max(1, self._frame_w or self._pixmap.width())
        self._mode = "fit_width"
        self._scale = self._clamp_scale(fr.width() / fw)
        self._pan = QPointF(0.0, 0.0)
        self._clamp_pan()
        if self._detail_pixmap is None:
            self._detail_requested = False
        self._update_cursor()
        self.zoomChanged.emit(self._scale)
        self.update()

    def zoom_actual(self) -> None:
        if not self.has_image():
            return
        self._update_limits()
        self._mode = "actual"
        self._scale = self._clamp_scale(1.0)
        self._pan = QPointF(0.0, 0.0)
        self._clamp_pan()
        if self._detail_pixmap is None:
            self._detail_requested = False
        self._update_cursor()
        self.zoomChanged.emit(self._scale)
        self.update()

    # -- events ---------------------------------------------------------------
    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        self._update_limits()
        if self._pixmap is not None and self.has_image():
            if self._mode == "fit":
                self._scale = self._fit_scale
                self._pan = QPointF(0.0, 0.0)
            elif self._mode == "fit_width":
                fr = self._fit_rect()
                self._scale = self._clamp_scale(fr.width() / max(1, self._frame_w or self._pixmap.width()))
                self._clamp_pan()
            else:
                self._scale = self._clamp_scale(self._scale)
                self._clamp_pan()
            self._update_cursor()
            self.zoomChanged.emit(self._scale)
        self._reposition_overlays()

    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        outer = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = _round_path(outer, 14.0)
        p.fillPath(path, QColor("#0b0c0e"))
        if self.has_image() and self._pixmap is not None:
            render = self._pixmap
            if self.needs_detail():
                if self.has_detail():
                    render = self._detail_pixmap
                elif not self._detail_requested:
                    self._detail_requested = True
                    QTimer.singleShot(0, self._emit_detail_needed)
            target = self._image_rect()
            vis = target.intersected(QRectF(self.rect()))
            if vis.width() > 0.5 and vis.height() > 0.5 and target.width() > 0 and target.height() > 0:
                pw, ph = float(render.width()), float(render.height())
                sx = (vis.x() - target.x()) / target.width() * pw
                sy = (vis.y() - target.y()) / target.height() * ph
                sw = vis.width() / target.width() * pw
                sh = vis.height() / target.height() * ph
                sx = max(0.0, min(pw, sx))
                sy = max(0.0, min(ph, sy))
                sw = max(0.5, min(pw - sx, sw))
                sh = max(0.5, min(ph - sy, sh))
                p.save()
                p.setClipPath(path)
                p.setRenderHint(QPainter.SmoothPixmapTransform, True)
                p.drawPixmap(vis, render, QRectF(sx, sy, sw, sh))
                p.restore()
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor("#22262e"), 1.0))
        p.drawPath(path)
        p.end()

    def wheelEvent(self, ev) -> None:
        if not self.has_image():
            ev.accept()
            return
        delta = ev.angleDelta().y()
        if delta == 0:
            ev.ignore()
            return
        factor = 1.2 ** (delta / 120.0)
        self.zoom_by(factor, QPointF(ev.posF()))
        ev.accept()

    def mousePressEvent(self, ev) -> None:
        if ev.button() == Qt.LeftButton and self.has_image():
            self._dragging = True
            self._drag_start = QPointF(ev.pos())
            self._drag_pan = QPointF(self._pan)
            self.setFocus(Qt.MouseFocusReason)
            self._update_cursor()
            ev.accept()
            return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev) -> None:
        if self._dragging and (ev.buttons() & Qt.LeftButton) and self.has_image():
            delta = QPointF(ev.pos()) - self._drag_start
            self._pan = self._drag_pan + delta
            self._clamp_pan()
            self.update()
            ev.accept()
            return
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev) -> None:
        if ev.button() == Qt.LeftButton and self._dragging:
            self._dragging = False
            self._update_cursor()
            ev.accept()
            return
        super().mouseReleaseEvent(ev)

    def mouseDoubleClickEvent(self, ev) -> None:
        if ev.button() != Qt.LeftButton or not self.has_image():
            super().mouseDoubleClickEvent(ev)
            return
        self._dragging = False
        if abs(self._scale - self._fit_scale) > 1e-4 or self._mode == "fit_width":
            self.fit_window()
        elif abs(self._fit_scale - 1.0) > 1e-4:
            self._set_scale_at(QPointF(ev.pos()), 1.0)
            if abs(self._scale - 1.0) <= 1e-6:
                self._mode = "actual"
        ev.accept()


class _VideoPanel(QWidget):
    """Video stage: native QVideoWidget page, loading/error page and GIF fallback."""

    retryRequested = pyqtSignal()
    openOriginalRequested = pyqtSignal()
    playPauseRequested = pyqtSignal()
    muteToggleRequested = pyqtSignal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("viewerVideoPanel")
        self.setMinimumSize(320, 210)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setFocusPolicy(Qt.StrongFocus)
        self._state = "idle"
        self._has_post = False
        self._video_page: QWidget | None = None
        self._movie: QMovie | None = None
        self._movie_base = QSize(0, 0)
        self._paused = False
        self._fallback_mode = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(10)

        self._screen = QWidget(self)
        self._screen.setObjectName("viewerVideoScreen")
        self._screen.setAttribute(Qt.WA_StyledBackground, True)
        self._screen.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._screen.setMinimumSize(320, 180)
        sl = QVBoxLayout(self._screen)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(0)
        self._stack = QStackedWidget(self._screen)
        self._stack.setObjectName("viewerVideoStack")
        self._stack.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        sl.addWidget(self._stack)

        self._message_page = QWidget(self._screen)
        self._message_page.setObjectName("viewerVideoMessage")
        self._message_page.setAttribute(Qt.WA_StyledBackground, True)
        ml = QVBoxLayout(self._message_page)
        ml.setContentsMargins(44, 36, 44, 36)
        ml.setSpacing(11)
        ml.addStretch(1)
        self._spinner = _Spinner(self._message_page)
        ml.addWidget(self._spinner, 0, Qt.AlignHCenter)
        self._message_label = QLabel("正在加载视频…", self._message_page)
        self._message_label.setObjectName("viewerVideoMessageLabel")
        self._message_label.setAlignment(Qt.AlignCenter)
        self._message_label.setWordWrap(True)
        self._message_label.setMaximumWidth(600)
        self._message_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        message_row = QHBoxLayout()
        message_row.setContentsMargins(0, 0, 0, 0)
        message_row.addStretch(1)
        message_row.addWidget(self._message_label, 2)
        message_row.addStretch(1)
        ml.addLayout(message_row)
        self._hint_label = QLabel("", self._message_page)
        self._hint_label.setObjectName("viewerVideoHint")
        self._hint_label.setAlignment(Qt.AlignCenter)
        self._hint_label.setWordWrap(True)
        self._hint_label.setMaximumWidth(560)
        self._hint_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        hint_row = QHBoxLayout()
        hint_row.setContentsMargins(0, 0, 0, 0)
        hint_row.addStretch(1)
        hint_row.addWidget(self._hint_label, 2)
        hint_row.addStretch(1)
        ml.addLayout(hint_row)
        btns = QHBoxLayout()
        btns.setContentsMargins(0, 6, 0, 0)
        btns.setSpacing(10)
        btns.addStretch(1)
        self._retry_btn = QPushButton("重试", self._message_page)
        self._retry_btn.setObjectName("viewerVideoRetry")
        self._retry_btn.setCursor(Qt.PointingHandCursor)
        self._retry_btn.setFixedHeight(34)
        self._retry_btn.setMinimumWidth(84)
        self._retry_btn.setAutoDefault(False)
        self._retry_btn.setDefault(False)
        self._retry_btn.setToolTip("重新加载当前视频")
        self._post_btn = QPushButton("打开原帖", self._message_page)
        self._post_btn.setObjectName("viewerVideoPost")
        self._post_btn.setCursor(Qt.PointingHandCursor)
        self._post_btn.setFixedHeight(34)
        self._post_btn.setMinimumWidth(92)
        self._post_btn.setAutoDefault(False)
        self._post_btn.setDefault(False)
        self._post_btn.setToolTip("在浏览器中打开原帖观看")
        btns.addWidget(self._retry_btn)
        btns.addWidget(self._post_btn)
        btns.addStretch(1)
        ml.addLayout(btns)
        ml.addStretch(1)
        self._stack.addWidget(self._message_page)

        self._movie_label = QLabel(self._screen)
        self._movie_label.setObjectName("viewerVideoMovie")
        self._movie_label.setAlignment(Qt.AlignCenter)
        self._movie_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._movie_label.setMinimumSize(320, 180)
        self._movie_label.setAttribute(Qt.WA_OpaquePaintEvent, True)
        self._stack.addWidget(self._movie_label)

        self._bar = QFrame(self)
        self._bar.setObjectName("viewerVideoBar")
        bl = QHBoxLayout(self._bar)
        bl.setContentsMargins(12, 6, 12, 6)
        bl.setSpacing(8)
        self._status = QLabel("视频未加载", self._bar)
        self._status.setObjectName("viewerVideoStatus")
        bl.addWidget(self._status, 1)
        self._play_btn = QPushButton("暂停", self._bar)
        self._play_btn.setObjectName("viewerVideoPlay")
        self._play_btn.setCursor(Qt.PointingHandCursor)
        self._play_btn.setFixedHeight(30)
        self._play_btn.setMinimumWidth(64)
        self._play_btn.setAutoDefault(False)
        self._play_btn.setDefault(False)
        self._play_btn.setToolTip("播放 / 暂停视频")
        self._mute_btn = QPushButton("取消静音", self._bar)
        self._mute_btn.setObjectName("viewerVideoMute")
        self._mute_btn.setCursor(Qt.PointingHandCursor)
        self._mute_btn.setFixedHeight(30)
        self._mute_btn.setMinimumWidth(78)
        self._mute_btn.setAutoDefault(False)
        self._mute_btn.setDefault(False)
        self._mute_btn.setToolTip("切换视频静音")
        bl.addWidget(self._play_btn)
        bl.addWidget(self._mute_btn)
        outer.addWidget(self._screen, 1)
        outer.addWidget(self._bar, 0)

        self._retry_btn.clicked.connect(self.retryRequested.emit)
        self._post_btn.clicked.connect(self.openOriginalRequested.emit)
        self._play_btn.clicked.connect(self.playPauseRequested.emit)
        self._mute_btn.clicked.connect(self.muteToggleRequested.emit)
        self.show_idle()

    # -- state ---------------------------------------------------------------
    @property
    def state(self) -> str:
        return self._state

    def set_post_available(self, has_post: bool) -> None:
        self._has_post = bool(has_post)
        self._post_btn.setVisible(self._has_post and self._state == "error")

    def attach_video_widget(self, widget: QWidget) -> None:
        self._video_page = widget
        try:
            widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        except Exception:
            pass
        self._stack.addWidget(widget)

    def show_idle(self) -> None:
        self._state = "idle"
        self._fallback_mode = False
        self._paused = False
        self._stop_movie()
        self._stack.setCurrentWidget(self._message_page)
        self._spinner.hide()
        self._message_label.setText("")
        self._hint_label.setText("")
        self._retry_btn.hide()
        self._post_btn.hide()
        self._play_btn.setEnabled(False)
        self._mute_btn.setEnabled(False)
        self._play_btn.setText("暂停")
        self._mute_btn.setText("取消静音")
        self._status.setText("视频未加载")

    def show_loading(self, text: str = "正在加载视频…") -> None:
        self._state = "loading"
        self._fallback_mode = False
        self._paused = False
        self._stop_movie()
        self._stack.setCurrentWidget(self._message_page)
        self._spinner.show()
        self._spinner.raise_()
        self._message_label.setText(text)
        self._message_label.setStyleSheet("")
        self._hint_label.setText("正在准备视频播放；若系统播放器不可用，将自动尝试备用解码。")
        self._hint_label.setVisible(True)
        self._retry_btn.hide()
        self._post_btn.hide()
        self._play_btn.setEnabled(False)
        self._mute_btn.setEnabled(False)
        self._play_btn.setText("暂停")
        self._mute_btn.setText("取消静音")
        self._status.setText("正在加载视频…")
        self.setFocus()

    def show_error(self, message: str) -> None:
        self._state = "error"
        self._fallback_mode = False
        self._paused = False
        self._stop_movie()
        self._stack.setCurrentWidget(self._message_page)
        self._spinner.hide()
        self._message_label.setText("无法播放这个视频\n%s" % (message or "未知错误"))
        self._message_label.setStyleSheet("color: #d5dae2; font-size: 14px;")
        self._hint_label.setText("可点击“重试”，或打开原帖在浏览器中观看。")
        self._hint_label.setVisible(True)
        self._retry_btn.show()
        self._post_btn.setVisible(self._has_post)
        self._play_btn.setEnabled(False)
        self._mute_btn.setEnabled(False)
        self._status.setText("视频加载失败")

    def show_ready(self, fallback: bool = False, muted: bool = True) -> None:
        self._state = "fallback" if fallback else "playing"
        self._fallback_mode = bool(fallback)
        self._paused = False
        self._spinner.hide()
        if fallback:
            self._stack.setCurrentWidget(self._movie_label)
            self._play_btn.setEnabled(True)
            self._mute_btn.setEnabled(False)
            self._play_btn.setText("暂停")
            self._mute_btn.setText("备用解码无声")
            self._status.setText("备用解码 · 正在播放")
        else:
            if self._video_page is not None:
                self._stack.setCurrentWidget(self._video_page)
            self._play_btn.setEnabled(True)
            self._mute_btn.setEnabled(True)
            self._play_btn.setText("暂停")
            self._mute_btn.setText("取消静音" if muted else "静音")
            self._status.setText("正在播放 · 静音循环" if muted else "正在播放")
        self._play_btn.setToolTip("播放 / 暂停视频（空格）")

    def set_paused(self, paused: bool) -> None:
        self._paused = bool(paused)
        self._play_btn.setText("继续" if paused else "暂停")
        if self._fallback_mode:
            if self._movie is not None:
                self._movie.setPaused(bool(paused))
            self._status.setText("备用解码 · 已暂停" if paused else "备用解码 · 正在播放")
        elif self._state == "playing":
            self._status.setText("已暂停" if paused else "正在播放 · 静音循环")

    def set_muted(self, muted: bool) -> None:
        self._mute_btn.setText("取消静音" if muted else "静音")
        if self._state == "playing":
            self._status.setText("正在播放 · 静音循环" if muted else "正在播放")

    def start_fallback_movie(self, gif_path: str) -> bool:
        """Show an animated GIF through QMovie (used when QMediaPlayer has no decoder)."""
        self._stop_movie()
        movie = QMovie(gif_path, QByteArray(), self._movie_label)
        if not movie.isValid():
            movie.deleteLater()
            return False
        movie.setCacheMode(QMovie.CacheNone)
        movie.setSpeed(100)
        movie.jumpToFrame(0)
        rect = movie.frameRect()
        self._movie_base = rect.size() if rect.isValid() and rect.width() > 0 else QSize(960, 540)
        self._movie = movie
        self._movie_label.setMovie(movie)
        self._fit_movie()
        movie.start()
        return True

    def _fit_movie(self) -> None:
        if self._movie is None or not self._movie.isValid():
            return
        avail = self._stack.size()
        if avail.width() < 40 or avail.height() < 40:
            avail = self._screen.size()
        base = self._movie_base
        if base.width() <= 0 or base.height() <= 0:
            base = QSize(960, 540)
        avail_w = max(80, avail.width() - 24)
        avail_h = max(80, avail.height() - 24)
        # small test clips benefit from a gentle 4x upscale; large clips fit down.
        target_scale = min(avail_w / float(base.width()), avail_h / float(base.height()), 4.0)
        target = QSize(max(1, int(base.width() * target_scale)), max(1, int(base.height() * target_scale)))
        if self._movie.scaledSize() != target:
            self._movie.setScaledSize(target)

    def _stop_movie(self) -> None:
        movie = self._movie
        self._movie = None
        if movie is not None:
            try:
                movie.stop()
            except Exception:
                pass
            # Detach then destroy synchronously: on Windows deleteLater leaves
            # the GIF handle open until the next event-loop turn, which races
            # with temp-dir cleanup during viewer shutdown / image switches.
            try:
                self._movie_label.setMovie(None)
            except Exception:
                pass
            try:
                from PyQt5 import sip as _sip
                _sip.delete(movie)
            except Exception:
                try:
                    movie.deleteLater()
                except Exception:
                    pass
        try:
            self._movie_label.clear()
        except Exception:
            pass
        self._movie_base = QSize(0, 0)

    def clear_for_close(self) -> None:
        self.show_idle()

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        try:
            self._fit_movie()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# worker (pure functions; no QWidget access from background threads)
# ---------------------------------------------------------------------------

def _read_image(images, ref: str) -> tuple[QImage | None, str]:
    local = None
    if images is not None:
        try:
            local = images.local_path(ref)
        except Exception:
            local = None
    errors: list[str] = []
    if local is not None:
        try:
            reader = QImageReader(str(local))
            reader.setAutoTransform(True)
            img = reader.read()
            if not img.isNull():
                return img, ""
            errors.append("本地原图无法解码（%s）" % (reader.errorString() or "格式不受支持"))
        except Exception as exc:  # noqa: BLE001
            errors.append("本地原图读取失败（%s）" % _short_error(exc))

    url = ""
    if images is not None:
        try:
            url = images.url_for(ref) or ""
        except Exception:
            url = ""
    if not url and _http_url(ref):
        url = _http_url(ref)
    if not url:
        return None, errors[0] if errors else "找不到本地原图"
    try:
        resp = requests.get(url, timeout=30, headers={"User-Agent": "ArtistCollector-Qt/2.0"})
        if resp.status_code != 200:
            errors.append("下载原图失败（HTTP %s）" % resp.status_code)
            return None, "；".join(errors)
        data = resp.content
        if not data:
            errors.append("下载原图失败（空响应）")
            return None, "；".join(errors)
    except Exception as exc:  # noqa: BLE001
        errors.append("下载原图失败（%s）" % _short_error(exc))
        return None, "；".join(errors)

    try:
        qbuf = QBuffer()
        qbuf.setData(QByteArray(data))
        qbuf.open(QIODevice.ReadOnly)
        reader = QImageReader(qbuf)
        reader.setAutoTransform(True)
        img = reader.read()
        qbuf.close()
        if img.isNull():
            errors.append("远程图片无法解码（%s）" % (reader.errorString() or "格式不受支持"))
            return None, "；".join(errors)
        return img, ""
    except Exception as exc:  # noqa: BLE001
        errors.append("远程图片解码失败（%s）" % _short_error(exc))
        return None, "；".join(errors)


def _load_worker(images, ref: str, target_edge: int, want_display: bool, want_original: bool) -> dict:
    """Decode + EXIF-rotate + downscale for screen inside a worker thread."""
    try:
        img, error = _read_image(images, ref)
        if img is None or img.isNull():
            return {"error": error or "无法加载原图"}
        width, height = img.width(), img.height()
        display = None
        if want_display:
            edge = max(HEADER_SAFE_EDGE, int(target_edge))
            if max(width, height) > edge:
                display = img.scaled(edge, edge, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            else:
                display = img
        original = img if want_original else None
        return {
            "display": display,
            "original": original,
            "width": width,
            "height": height,
            "error": "",
        }
    except MemoryError:
        return {"error": "原图过大，内存不足"}
    except Exception as exc:  # noqa: BLE001
        return {"error": "加载原图失败：%s" % _short_error(exc)}


HEADER_SAFE_EDGE = 1600


# ---------------------------------------------------------------------------
# dialog
# ---------------------------------------------------------------------------

_DIALOG_QSS = """
QDialog#imageViewerDialog { background: #141518; }
QLabel#viewerTitle { color: #f3f5f8; font-size: 20px; font-weight: 600; background: transparent; }
QLabel#viewerSourceChip {
    background: #21344f; color: #93c0ff; border-radius: 7px;
    padding: 2px 8px; font-size: 11px; font-weight: 600;
}
QLabel#viewerAuthor { color: #9aa1ad; font-size: 12px; background: transparent; }
QLabel#viewerLikes { color: #7f8794; font-size: 12px; background: transparent; }
QLabel#viewerCounter {
    color: #e4e7ec; font-size: 13px; font-weight: 600;
    font-family: "Cascadia Mono", "Consolas", "Segoe UI";
    padding-right: 4px; background: transparent;
}
QLabel#viewerStripTitle { color: #d9dde4; font-size: 12px; font-weight: 600; background: transparent; }
QLabel#viewerStripHint { color: #7d8592; font-size: 11px; background: transparent; }
QPushButton#viewerCopyImage {
    background: #5b9cff; color: #081321; border: none; border-radius: 9px;
    padding: 0 14px; font-size: 13px; font-weight: 600;
}
QPushButton#viewerCopyImage:hover { background: #74aaff; }
QPushButton#viewerCopyImage:pressed { background: #4b88e8; }
QPushButton#viewerCopyImage:disabled { background: #29323f; color: #667588; }
QPushButton#viewerCopyLink, QPushButton#viewerOpenPost {
    background: transparent; color: #c7cbd3; border: 1px solid #303642;
    border-radius: 9px; padding: 0 11px; font-size: 13px;
}
QPushButton#viewerCopyLink:hover, QPushButton#viewerOpenPost:hover {
    background: #1c1f25; border-color: #454d5c; color: #f2f4f7;
}
QPushButton#viewerCopyLink:pressed, QPushButton#viewerOpenPost:pressed {
    background: #23272f; border-color: #4f596a;
}
QPushButton#viewerCopyLink:focus, QPushButton#viewerOpenPost:focus,
QPushButton#viewerClose:focus, QPushButton#viewerCloseLeft:focus {
    border-color: #5b9cff;
}
QPushButton#viewerClose, QPushButton#viewerCloseLeft {
    background: transparent; color: #c7cbd3; border: 1px solid transparent;
    border-radius: 10px; font-size: 22px; font-weight: 400; padding: 0 0 2px 0;
}
QPushButton#viewerClose:hover, QPushButton#viewerCloseLeft:hover { background: #242830; color: #ffffff; }
QPushButton#viewerClose:pressed, QPushButton#viewerCloseLeft:pressed { background: #2f3540; }
QFrame#viewerZoomBar {
    background: rgba(22, 24, 28, 244); border: 1px solid #363c47; border-radius: 17px;
}
QFrame#viewerZoomBar QPushButton {
    background: transparent; color: #cfd4dc; border: none; border-radius: 8px;
    padding: 0 9px; font-size: 13px; font-weight: 500;
}
QFrame#viewerZoomBar QPushButton:hover { background: #2b3039; color: #ffffff; }
QFrame#viewerZoomBar QPushButton:pressed { background: #363d48; }
QFrame#viewerZoomBar QPushButton:disabled { color: #5a626f; }
QFrame#viewerZoomBar QPushButton:focus { background: #2b3039; }
QLabel#viewerZoomLabel {
    color: #eef0f4; font-size: 12px; font-weight: 600; padding: 0 3px;
    font-family: "Cascadia Mono", "Consolas", "Segoe UI"; background: transparent;
}
QLabel#viewerStageMessage { color: #b9bfca; font-size: 13px; background: transparent; }
QPushButton#viewerRetry {
    background: #242a33; color: #eef0f4; border: 1px solid #3b4452;
    border-radius: 9px; padding: 0 18px; font-size: 13px; font-weight: 500;
}
QPushButton#viewerRetry:hover { background: #2c3542; border-color: #5b9cff; color: #ffffff; }
QPushButton#viewerRetry:pressed { background: #1f2732; }
QFrame#viewerDivider { background: #2b3039; border: none; }

QWidget#viewerVideoScreen {
    background: #0b0c0e; border: 1px solid #23262d; border-radius: 14px;
}
QWidget#viewerVideoMessage { background: transparent; }
QLabel#viewerVideoMessageLabel { color: #d5dae2; font-size: 14px; background: transparent; }
QLabel#viewerVideoHint { color: #8b929f; font-size: 12px; background: transparent; }
QLabel#viewerVideoStatus { color: #aab1bd; font-size: 12px; background: transparent; }
QLabel#viewerVideoMovie { background: #060708; color: transparent; }
QFrame#viewerVideoBar {
    background: #17191d; border: 1px solid #2b2f37; border-radius: 12px;
}
QFrame#viewerVideoBar QPushButton {
    background: #23272e; color: #d7dce4; border: 1px solid #353c47;
    border-radius: 8px; padding: 0 12px; font-size: 12px;
}
QFrame#viewerVideoBar QPushButton:hover { background: #2c323b; color: #ffffff; border-color: #4a5566; }
QFrame#viewerVideoBar QPushButton:pressed { background: #1d2127; }
QFrame#viewerVideoBar QPushButton:disabled { color: #5d6673; background: #1b1e23; border-color: #272b31; }
QFrame#viewerVideoBar QPushButton:focus { border-color: #5b9cff; }
QPushButton#viewerVideoRetry, QPushButton#viewerVideoPost {
    background: #242a33; color: #eef0f4; border: 1px solid #3b4452;
    border-radius: 9px; padding: 0 18px; font-size: 13px; font-weight: 500;
}
QPushButton#viewerVideoRetry:hover, QPushButton#viewerVideoPost:hover {
    background: #2c3542; border-color: #5b9cff; color: #ffffff;
}
QPushButton#viewerVideoRetry:pressed, QPushButton#viewerVideoPost:pressed { background: #1f2732; }
QPushButton#viewerVideoRetry:focus, QPushButton#viewerVideoPost:focus { border-color: #5b9cff; }
QPushButton#viewerPrev, QPushButton#viewerNext {
    background: rgba(17, 19, 23, 226); color: #f2f5f9;
    border: 1px solid rgba(255, 255, 255, 38); border-radius: 23px;
    padding: 0 0 4px 0; font-size: 30px; font-weight: 500;
    font-family: "Segoe UI", "Arial", sans-serif;
}
QPushButton#viewerPrev:hover, QPushButton#viewerNext:hover {
    background: rgba(42, 48, 58, 246); border-color: #5b9cff; color: #ffffff;
}
QPushButton#viewerPrev:pressed, QPushButton#viewerNext:pressed {
    background: rgba(26, 30, 36, 250); border-color: #4a5566;
}
QPushButton#viewerPrev:focus, QPushButton#viewerNext:focus {
    border: 2px solid #5b9cff; padding: 0 0 4px 0;
}
QPushButton#viewerPrev:disabled, QPushButton#viewerNext:disabled {
    background: rgba(18, 20, 24, 190); color: #59626f;
    border-color: rgba(255, 255, 255, 18);
}
"""


class _ImageViewerDialogImpl(QDialog):
    """QDialog subclass kept thin so the public class can be introspected easily."""

    #: emitted exactly once when this viewer has fully shut down (close button,
    #: Esc, ``close_viewer()``, ``close()``, embedded host hide, or empty exec_).
    closed = pyqtSignal()


class ImageViewerDialog(_ImageViewerDialogImpl):
    """Full-image viewer with copy, zoom/pan, nav buttons and a lazy thumbnail strip.

    Two display modes are supported:

    * **standalone** (default): a top-level modal QDialog, shown with
      ``exec_()`` (old behavior) or ``show()`` (used by the legacy offscreen probes).
    * **embedded**: pass ``embedded=True`` together with ``parent=host`` (or call
      ``prepare_embedded(host)`` after construction); the dialog is re-flagged as
      a plain child widget and filled by the host layout. No modal loop is allowed.
    """

    def __init__(self, shell, items, index: int = 0, embedded: bool = False, parent=None):
        self._embedded = bool(embedded)
        base_parent = parent if isinstance(parent, QWidget) else None
        if base_parent is None and isinstance(shell, QWidget):
            base_parent = shell
        if self._embedded:
            # QDialog.__init__(..., Qt.Widget) still forces Dialog window flags
            # in Qt5, so re-flag explicitly as a non-window child below.
            super().__init__(base_parent, Qt.Widget)
            self.setWindowFlags(Qt.Widget)
            self.setModal(False)
            self.setWindowModality(Qt.NonModal)
        else:
            super().__init__(base_parent, Qt.Dialog | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
            self.setModal(True)
            self.setWindowModality(Qt.ApplicationModal)
        self._shell = shell
        self._items: list[dict] = [dict(it) if isinstance(it, dict) else {} for it in (items or [])]
        self._closed = False
        self._in_exec = False
        self._empty = False

        # loader state
        self._cache: dict[int, dict] = {}
        self._jobs: dict[int, dict] = {}
        self._queue: list[int] = []
        self._job_seq = 0
        self._active = 0
        self._fallback_tasks: set[Any] = set()
        self._thumb_requested = [False] * len(self._items)
        self._thumb_done = [False] * len(self._items)
        self._thumbs: list[_ThumbTile] = []
        # media playback state (videos are streamed by QtMultimedia; images use the loader above)
        self._video_seq = 0
        self._video_index = -1
        self._video_url = ""
        self._video_player = None
        self._video_widget = None
        self._video_muted = True
        self._video_paused = False
        self._video_fallback_attempted = False
        self._video_fallback_running = False
        self._video_fallback_dir = ""
        self._video_init_error = ""
        self._video_loading = False
        self._video_ready_fallback = False
        self._video_timeout = QTimer(self)
        self._video_timeout.setSingleShot(True)
        self._video_timeout.timeout.connect(self._on_video_timeout)

        try:
            self.setFont(app_font(10.0))
        except Exception:
            pass
        self.setObjectName("imageViewerDialog")
        self.setWindowTitle("图片查看器")
        # Keep the top-level window opaque: labels and ghost buttons with
        # transparent backgrounds render glyphs incorrectly on translucent
        # top-level windows in Qt5 (notably on Windows/offscreen).
        self.setMinimumSize(900, 580)
        self.setStyleSheet(_DIALOG_QSS)

        self._toast_label = QLabel(self)
        self._toast_label.setObjectName("viewerToast")
        self._toast_label.setAlignment(Qt.AlignCenter)
        self._toast_label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._toast_label.hide()
        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(self._toast_label.hide)

        self._build_ui()
        if not self._embedded:
            self._apply_initial_geometry()

        self._empty = len(self._items) == 0 or not any(self._has_ref(i) for i in range(len(self._items)))
        start = int(index) if isinstance(index, (int, float)) else 0
        self._index = max(0, min(len(self._items) - 1, start)) if self._items else 0

        if self._empty:
            self._stage.show_empty("没有可查看的图片")
            self._update_nav_buttons()
            return

        # create (not load) all thumbnail tiles; lazy callbacks start after show
        digits = len(str(len(self._items)))
        for i, work in enumerate(self._items):
            tip = f"{i + 1:0{max(2, digits)}d} · {_title_of(work, i)}"
            tile = _ThumbTile(i, tip)
            self._thumbs.append(tile)
        self._strip.add_tiles(self._thumbs)
        self._strip.tileClicked.connect(self._on_thumb_clicked)
        self._strip.scrolled.connect(self._load_visible_thumbs)

        self.go_to(self._index)

    # ------------------------------------------------------------------ build
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 14)
        root.setSpacing(0)

        # ---- header
        self._header = QWidget(self)
        self._header.setObjectName("viewerHeader")
        self._header.setFixedHeight(62)
        hl = QHBoxLayout(self._header)
        hl.setContentsMargins(2, 0, 0, 0)
        hl.setSpacing(8)

        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(4)
        self._title_label = _ElidedLabel("", self._header)
        self._title_label.setObjectName("viewerTitle")
        self._title_label.setMinimumWidth(100)
        left.addWidget(self._title_label)

        meta = QHBoxLayout()
        meta.setContentsMargins(0, 0, 0, 0)
        meta.setSpacing(8)
        self._source_chip = QLabel("", self._header)
        self._source_chip.setObjectName("viewerSourceChip")
        self._source_chip.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        meta.addWidget(self._source_chip, 0, Qt.AlignVCenter)
        self._author_label = QLabel("", self._header)
        self._author_label.setObjectName("viewerAuthor")
        self._author_label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        meta.addWidget(self._author_label, 0, Qt.AlignVCenter)
        self._likes_label = QLabel("", self._header)
        self._likes_label.setObjectName("viewerLikes")
        meta.addWidget(self._likes_label, 0, Qt.AlignVCenter)
        meta.addStretch(1)
        left.addLayout(meta)
        # Left-hand close button, mirroring the traditional top-right ×.
        # Both close buttons live in the header on the panel's left/right edges.
        self._close_left_btn = QPushButton("×", self._header)
        self._close_left_btn.setObjectName("viewerCloseLeft")
        self._close_left_btn.setFixedSize(36, 36)
        self._close_left_btn.setCursor(Qt.PointingHandCursor)
        self._close_left_btn.setAutoDefault(False)
        self._close_left_btn.setDefault(False)
        self._close_left_btn.setToolTip("关闭 (Esc)")
        self._close_left_btn.setAccessibleName("关闭图片查看器（左上）")
        self._close_left_btn.setAccessibleDescription("关闭 (Esc)")
        hl.addWidget(self._close_left_btn, 0, Qt.AlignVCenter)
        hl.addLayout(left, 1)

        self._counter_label = QLabel("", self._header)
        self._counter_label.setObjectName("viewerCounter")
        self._counter_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self._counter_label.setMinimumWidth(72)
        hl.addWidget(self._counter_label, 0, Qt.AlignVCenter)
        self._divider = QFrame(self._header)
        self._divider.setObjectName("viewerDivider")
        self._divider.setFixedSize(1, 22)
        hl.addWidget(self._divider, 0, Qt.AlignVCenter)

        self._copy_link_btn = self._make_header_btn("复制原图链接", "viewerCopyLink", "复制原图的原始链接")
        self._copy_image_btn = self._make_header_btn("复制图片", "viewerCopyImage", "把当前图片复制到剪贴板")
        self._copy_image_btn.setMinimumWidth(88)
        self._open_post_btn = self._make_header_btn("打开原帖", "viewerOpenPost", "在浏览器中打开原帖")
        self._close_btn = QPushButton("×", self._header)
        self._close_btn.setObjectName("viewerClose")
        self._close_btn.setFixedSize(36, 36)
        self._close_btn.setCursor(Qt.PointingHandCursor)
        self._close_btn.setAutoDefault(False)
        self._close_btn.setDefault(False)
        self._close_btn.setToolTip("关闭 (Esc)")
        self._close_btn.setAccessibleName("关闭图片查看器")
        hl.addWidget(self._copy_link_btn, 0, Qt.AlignVCenter)
        hl.addWidget(self._copy_image_btn, 0, Qt.AlignVCenter)
        hl.addWidget(self._open_post_btn, 0, Qt.AlignVCenter)
        hl.addWidget(self._close_btn, 0, Qt.AlignVCenter)

        self._copy_link_btn.clicked.connect(self.copy_current_link)
        self._copy_image_btn.clicked.connect(self.copy_current_image)
        self._open_post_btn.clicked.connect(self.open_original)
        self._close_left_btn.clicked.connect(self.close_viewer)
        self._close_btn.clicked.connect(self.close_viewer)

        root.addWidget(self._header, 0)
        root.addSpacing(12)

        # ---- stage
        self._stage = _StageWidget(self)
        self._stage.zoomChanged.connect(self._on_zoom_changed)
        self._stage.retryRequested.connect(self._retry_current)
        self._stage.detailNeeded.connect(self._maybe_prepare_detail)
        self.stage = self._stage
        # Media container: the static stage and the video panel share the same
        # geometry; the stage still owns the floating zoom toolbar.
        self._media_stack = QStackedWidget(self)
        self._media_stack.setObjectName("viewerMediaStack")
        self._media_stack.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._video_panel = _VideoPanel(self._media_stack)
        self._video_panel.retryRequested.connect(self._retry_current)
        self._video_panel.openOriginalRequested.connect(self.open_original)
        self._video_panel.playPauseRequested.connect(self.toggle_video_play)
        self._video_panel.muteToggleRequested.connect(self.toggle_video_mute)
        self._media_stack.addWidget(self._stage)
        self._media_stack.addWidget(self._video_panel)
        self._media_stack.setCurrentWidget(self._stage)
        root.addWidget(self._media_stack, 1)
        root.addSpacing(12)

        # floating zoom toolbar (child of the stage, positioned in resize)
        self._zoom_bar = QFrame(self._stage)
        self._zoom_bar.setObjectName("viewerZoomBar")
        zl = QHBoxLayout(self._zoom_bar)
        zl.setContentsMargins(6, 4, 6, 4)
        zl.setSpacing(1)
        self._zoom_out_btn = self._zoom_btn("−", "viewerZoomOut", "缩小 ( - )")
        self._zoom_label = QLabel("100%", self._zoom_bar)
        self._zoom_label.setObjectName("viewerZoomLabel")
        self._zoom_label.setAlignment(Qt.AlignCenter)
        self._zoom_label.setMinimumWidth(46)
        self._zoom_label.setToolTip("当前缩放比例")
        self._zoom_in_btn = self._zoom_btn("+", "viewerZoomIn", "放大 ( + )")
        self._actual_btn = self._zoom_btn("1:1", "viewerZoomActual", "实际大小 1:1 ( 1 )")
        self._fit_btn = self._zoom_btn("适应窗口", "viewerFitWindow", "适应窗口 ( 0 / F )")
        self._fit_width_btn = self._zoom_btn("适应宽度", "viewerFitWidth", "适应宽度")
        for b in (self._zoom_out_btn, self._zoom_in_btn, self._actual_btn,
                  self._fit_btn, self._fit_width_btn):
            b.setMinimumWidth(30)
            b.setFixedHeight(28)
            b.setAutoDefault(False)
            b.setDefault(False)
        self._fit_btn.setMinimumWidth(66)
        self._fit_width_btn.setMinimumWidth(66)
        zl.addWidget(self._zoom_out_btn)
        zl.addWidget(self._zoom_label)
        zl.addWidget(self._zoom_in_btn)
        zl.addSpacing(4)
        zl.addWidget(self._actual_btn)
        zl.addWidget(self._fit_btn)
        zl.addWidget(self._fit_width_btn)
        self._zoom_out_btn.clicked.connect(self.zoom_out)
        self._zoom_in_btn.clicked.connect(self.zoom_in)
        self._actual_btn.clicked.connect(self.zoom_actual)
        self._fit_btn.clicked.connect(self.fit_window)
        self._fit_width_btn.clicked.connect(self.fit_width)
        self._stage.set_zoom_bar(self._zoom_bar)

        # Floating arrows: children of the media area (stage + video share the
        # same geometry) so they sit over the left/right edges at mid-height,
        # stay clear of the header, close buttons and the bottom zoom toolbar,
        # and keep working while a video work is displayed.
        self._prev_btn = self._nav_btn("‹", "viewerPrev", "上一张 (←)", self._media_stack, "上一张")
        self._next_btn = self._nav_btn("›", "viewerNext", "下一张 (→)", self._media_stack, "下一张")
        self._prev_btn.clicked.connect(self._on_prev_clicked)
        self._next_btn.clicked.connect(self._on_next_clicked)
        self._prev_btn.setEnabled(False)
        self._next_btn.setEnabled(False)
        self._media_stack.currentChanged.connect(lambda _i: self._reposition_nav_buttons())

        # ---- bottom thumbnail strip
        self._bottom = QWidget(self)
        self._bottom.setObjectName("viewerBottom")
        bl = QVBoxLayout(self._bottom)
        bl.setContentsMargins(2, 0, 2, 0)
        bl.setSpacing(6)
        cap = QHBoxLayout()
        cap.setContentsMargins(0, 0, 0, 0)
        cap.setSpacing(8)
        self._strip_title = QLabel("鸟瞰图", self._bottom)
        self._strip_title.setObjectName("viewerStripTitle")
        self._strip_hint = QLabel("", self._bottom)
        self._strip_hint.setObjectName("viewerStripHint")
        cap.addWidget(self._strip_title)
        cap.addWidget(self._strip_hint)
        cap.addStretch(1)
        # The caption row only carries "鸟瞰图" + hint now; navigation lives as
        # floating arrows over the stage, so nothing from the old button pair
        # remains (or reserves space) in the bottom area.
        bl.addLayout(cap)
        self._strip = _ThumbStrip(self._bottom)
        self._strip.setFixedHeight(100)
        bl.addWidget(self._strip)
        root.addWidget(self._bottom, 0)

    def _nav_btn(self, text: str, name: str, tip: str, parent, accessible_name: str = "") -> QPushButton:
        b = QPushButton(text, parent)
        b.setObjectName(name)
        b.setFixedSize(46, 46)
        b.setCursor(Qt.PointingHandCursor)
        b.setAutoDefault(False)
        b.setDefault(False)
        b.setToolTip(tip)
        b.setAccessibleName(accessible_name or text)
        b.setAccessibleDescription(tip)
        b.setFocusPolicy(Qt.TabFocus)
        b.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        return b

    def _on_prev_clicked(self) -> None:
        self.go_prev()
        self._keep_focus_inside()

    def _on_next_clicked(self) -> None:
        self.go_next()
        self._keep_focus_inside()

    def _keep_focus_inside(self) -> None:
        # If the clicked button just became disabled at a boundary, Qt may move
        # keyboard focus out of an embedded viewer; pull it back to the stage.
        if self._closed or not self.isVisible():
            return
        try:
            fw = QApplication.focusWidget()
            inside = fw is self or (fw is not None and self.isAncestorOf(fw))
            if not inside:
                if self.is_video_current() and self._video_panel.isVisible():
                    self._video_panel.setFocus(Qt.OtherFocusReason)
                else:
                    self._stage.setFocus(Qt.OtherFocusReason)
        except Exception:
            pass

    def _make_header_btn(self, text: str, name: str, tip: str) -> QPushButton:
        b = QPushButton(text, self._header)
        b.setObjectName(name)
        b.setFixedHeight(34)
        b.setCursor(Qt.PointingHandCursor)
        b.setAutoDefault(False)
        b.setDefault(False)
        b.setToolTip(tip)
        return b

    def _zoom_btn(self, text: str, name: str, tip: str) -> QPushButton:
        b = QPushButton(text, self._zoom_bar)
        b.setObjectName(name)
        b.setCursor(Qt.PointingHandCursor)
        b.setToolTip(tip)
        return b

    def _apply_initial_geometry(self) -> None:
        if self._embedded:
            return
        app = QApplication.instance()
        screen = None
        try:
            if self._shell is not None and isinstance(self._shell, QWidget):
                screen = self._shell.screen()
        except Exception:
            screen = None
        if screen is None and app is not None:
            screen = app.primaryScreen()
        try:
            geo = screen.availableGeometry()
            w = max(900, int(geo.width() * 0.92))
            h = max(580, int(geo.height() * 0.92))
            parent_geo = geo
            if isinstance(self._shell, QWidget) and self._shell.isVisible():
                parent_geo = self._shell.frameGeometry()
                if parent_geo.width() > 0 and parent_geo.height() > 0:
                    w = max(900, int(parent_geo.width() * 0.94))
                    h = max(580, int(parent_geo.height() * 0.94))
            x = parent_geo.center().x() - w // 2
            y = parent_geo.center().y() - h // 2
            x = max(geo.left(), min(x, geo.right() - w + 1))
            y = max(geo.top(), min(y, geo.bottom() - h + 1))
            self.setGeometry(x, y, w, h)
        except Exception:
            self.resize(1280, 820)

    # ------------------------------------------------------------- public API
    def current_index(self) -> int:
        return int(self._index)

    def count(self) -> int:
        return len(self._items)

    def current_work(self) -> dict:
        if 0 <= self._index < len(self._items):
            return self._items[self._index]
        return {}

    def current_title(self) -> str:
        return _title_of(self.current_work(), self._index) if self._items else ""

    def zoom_factor(self) -> float:
        return float(self._stage.scale)

    def is_image_loaded(self) -> bool:
        return self._stage.has_image()

    def is_video_item(self, index: int | None = None) -> bool:
        idx = self._index if index is None else index
        return 0 <= idx < len(self._items) and _is_video_item(self._items[idx])

    def is_video_current(self) -> bool:
        return self.is_video_item(self._index)

    def video_state(self) -> str:
        """idle | loading | playing | fallback | error (meaningful while a video is current)."""
        if not self.is_video_current():
            return "idle"
        return self._video_panel.state

    def video_backend(self) -> str:
        """native | fallback | error | none — what currently backs the video stage."""
        if not self.is_video_current():
            return "none"
        state = self._video_panel.state
        if state == "playing":
            return "native"
        if state == "fallback":
            return "fallback"
        if state == "error":
            return "error"
        return "none"

    def thumbnail_count(self) -> int:
        return len(self._thumbs)

    def loaded_thumbnail_count(self) -> int:
        return sum(1 for done in self._thumb_done if done)

    def go_to(self, index: int, source: str = "api") -> None:
        if self._closed or not self._items:
            return
        try:
            idx = int(index)
        except Exception:
            idx = 0
        idx = max(0, min(len(self._items) - 1, idx))
        self._index = idx
        # only the current item keeps a full-resolution original (memory)
        for k, entry in self._cache.items():
            if k != idx:
                entry["original"] = None
                entry["detail_pixmap"] = None
        # current + neighbours get load priority
        for job in self._jobs.values():
            jidx = job["index"]
            job["priority"] = 0 if jidx == idx else (1 if abs(jidx - idx) == 1 else 3)
        self._queue.sort(key=lambda jid: self._jobs[jid]["priority"])

        self._update_header()
        if self.is_video_item(idx):
            self._enter_video(idx)
            self._prefetch_neighbors()
            self._update_thumb_active()
            self._strip.scroll_to_index(idx, center=True)
            self._load_visible_thumbs()
            if self.isVisible():
                self._reposition_toast()
            return
        self._leave_video()
        entry = self._cache.get(idx)
        if entry is not None and entry.get("pixmap") is not None:
            frame = (entry.get("width") or 0, entry.get("height") or 0)
            self._stage.set_image(
                entry["pixmap"],
                frame_size=frame if frame[0] and frame[1] else None,
                detail_pixmap=entry.get("detail_pixmap"),
            )
            self._copy_image_btn.setEnabled(True)
            if entry.get("original") is None:
                self._request_load(idx, want_display=False, want_original=True, priority=0)
        elif entry is not None and entry.get("error"):
            self._stage.show_error(entry["error"], retry=self._has_ref(idx))
            self._copy_image_btn.setEnabled(False)
        elif not self._has_ref(idx):
            self._stage.show_empty("该作品没有可显示的图片")
            self._copy_image_btn.setEnabled(False)
        else:
            self._stage.show_loading()
            self._copy_image_btn.setEnabled(False)
            self._request_load(idx, want_display=True, want_original=True, priority=0)

        self._prefetch_neighbors()
        self._update_thumb_active()
        self._strip.scroll_to_index(idx, center=True)
        self._load_visible_thumbs()
        if self.isVisible():
            self._reposition_toast()

    def go_next(self) -> None:
        if self._index < len(self._items) - 1:
            self.go_to(self._index + 1, source="keyboard")

    def go_prev(self) -> None:
        if self._index > 0:
            self.go_to(self._index - 1, source="keyboard")

    def _update_nav_buttons(self) -> None:
        """Enable/disable the floating nav buttons with the same bounds as ←/→."""
        if not hasattr(self, "_prev_btn") or not hasattr(self, "_next_btn"):
            return
        try:
            n = len(self._items)
            can_prev = n > 1 and self._index > 0
            can_next = n > 1 and self._index < n - 1
            self._prev_btn.setEnabled(can_prev)
            self._next_btn.setEnabled(can_next)
            self._prev_btn.setToolTip("上一张 (←)" if can_prev else "已经是第一张")
            self._next_btn.setToolTip("下一张 (→)" if can_next else "已经是最后一张")
            self._prev_btn.setAccessibleDescription(self._prev_btn.toolTip())
            self._next_btn.setAccessibleDescription(self._next_btn.toolTip())
        except Exception:
            pass
        self._reposition_nav_buttons()

    def _reposition_nav_buttons(self) -> None:
        """Place floating arrows at left/right mid-height of the media area.

        The buttons are direct children of the media stack (same geometry as
        the image stage / video panel), so they can sit over the picture edges
        without ever entering the header or the bottom thumbnail area. The
        horizontal inset keeps them on top of the rounded stage; vertically
        they are centred and, for pathologically short windows, clamped above
        the floating zoom toolbar.
        """
        if not hasattr(self, "_prev_btn") or not hasattr(self, "_next_btn"):
            return
        try:
            media = self._media_stack
            w, h = media.width(), media.height()
            if w <= 0 or h <= 0:
                return
            bw = self._prev_btn.width() or 46
            bh = self._prev_btn.height() or 46
            inset = 18 if w >= 720 else 10
            y = max(6, (h - bh) // 2)
            zoom = getattr(self, "_zoom_bar", None)
            if zoom is not None and zoom.isVisible() and self._stage.isVisible():
                try:
                    ztop = zoom.mapTo(media, QPoint(0, 0)).y()
                    if y + bh + 8 > ztop:
                        y = max(6, ztop - bh - 10)
                except Exception:
                    pass
            self._prev_btn.move(inset, y)
            self._next_btn.move(max(inset, w - inset - bw), y)
            self._prev_btn.raise_()
            self._next_btn.raise_()
        except Exception:
            pass

    def zoom_in(self) -> None:
        self._stage.zoom_by(1.25)

    def zoom_out(self) -> None:
        self._stage.zoom_by(1.0 / 1.25)

    def zoom_actual(self) -> None:
        self._stage.zoom_actual()

    def fit_window(self) -> None:
        self._stage.fit_window()

    def fit_width(self) -> None:
        self._stage.fit_width()

    # --------------------------------------------------------------- item meta
    def _has_ref(self, idx: int) -> bool:
        return 0 <= idx < len(self._items) and bool(_s(self._items[idx], "image"))

    def _ref_for(self, idx: int) -> str:
        if not self._has_ref(idx):
            return ""
        return _s(self._items[idx], "image")

    def _post_url_for(self, idx: int) -> str:
        if not (0 <= idx < len(self._items)):
            return ""
        return _http_url(self._items[idx].get("url"))

    def _copy_link_for(self, idx: int) -> str:
        if not (0 <= idx < len(self._items)):
            return ""
        work = self._items[idx]
        return _http_url(work.get("original_url")) or _http_url(work.get("url"))

    def _update_header(self) -> None:
        if not self._items:
            return
        idx = self._index
        work = self._items[idx]
        self._title_label.setFullText(_title_of(work, idx))
        self._source_chip.setText(_source_of(work))
        author = _s(work, "author")
        self._author_label.setText(author)
        self._author_label.setVisible(bool(author))
        likes = work.get("likes")
        likes_text = ""
        if isinstance(likes, (int, float)) and likes > 0:
            likes_text = "♥ %s" % f"{int(likes):,}"
        self._likes_label.setText(likes_text)
        self._likes_label.setVisible(bool(likes_text))
        self._counter_label.setText(_counter(idx, len(self._items)))
        self._strip_hint.setText("共 %d 张 · 点击缩略图或 ← → 切换" % len(self._items))
        has_link = bool(self._copy_link_for(idx))
        self._copy_link_btn.setVisible(has_link)
        self._open_post_btn.setVisible(bool(self._post_url_for(idx)))
        self._divider.setVisible(True)
        self._copy_image_btn.setToolTip(
            "把当前图片（优先原始分辨率）复制到剪贴板" if self._cache.get(idx, {}).get("pixmap") is not None
            else "图片加载完成后可复制"
        )
        if self.is_video_item(idx):
            self._copy_image_btn.setEnabled(False)
            self._copy_image_btn.setToolTip("视频作品不支持复制静态图片；可复制原图链接或打开原帖")
        self._update_nav_buttons()

    def _update_thumb_active(self) -> None:
        for i, tile in enumerate(self._thumbs):
            tile.set_active(i == self._index)

    def _on_zoom_changed(self, scale: float) -> None:
        try:
            self._zoom_label.setText("%d%%" % int(round(scale * 100.0)))
            self._zoom_out_btn.setEnabled(scale > self._stage.min_zoom + 1e-5)
            self._zoom_in_btn.setEnabled(scale < self._stage.max_zoom - 1e-5)
            self._zoom_label.setToolTip("当前缩放：%d%%" % int(round(scale * 100.0)))
        except Exception:
            pass

    # ----------------------------------------------------------- async loader
    def _target_edge(self) -> int:
        try:
            dpr = float(self.devicePixelRatioF() or 1.0)
        except Exception:
            dpr = 1.0
        long_edge = max(self._stage.width(), self._stage.height(), 640) * dpr * 1.25
        return max(HEADER_SAFE_EDGE, min(3600, int(long_edge)))

    def _run_async(self, fn, on_ok, on_err) -> None:
        shell = self._shell
        if shell is not None and hasattr(shell, "run_async"):
            try:
                shell.run_async(fn, on_ok=on_ok, on_err=on_err, owner=self)
                return
            except Exception:
                traceback.print_exc()
        signals = _FallbackSignals()
        self._fallback_tasks.add(signals)

        def cleanup(_value=None):
            self._fallback_tasks.discard(signals)

        def ok(value):
            cleanup(value)
            if _alive(self):
                on_ok(value)

        def err(exc):
            cleanup(exc)
            if _alive(self):
                on_err(exc)

        signals.done.connect(ok)
        signals.failed.connect(err)
        QThreadPool.globalInstance().start(_FallbackTask(fn, signals))

    def _request_load(self, idx: int, want_display: bool, want_original: bool, priority: int) -> None:
        if self._closed or not (0 <= idx < len(self._items)):
            return
        ref = self._ref_for(idx)
        if not ref:
            return
        entry = self._cache.get(idx)
        if entry is not None:
            if entry.get("error"):
                return  # an explicit retry clears the error first
            if entry.get("pixmap") is not None:
                want_display = False
            if entry.get("original") is not None:
                want_original = False
        if not want_display and not want_original:
            return

        existing = [j for j in self._jobs.values()
                    if j["index"] == idx and j["state"] in ("queued", "running")]
        covers_display = any(j["want_display"] for j in existing)
        covers_original = any(j["want_original"] for j in existing)
        need_display = want_display and not covers_display
        need_original = want_original and not covers_original
        if not need_display and not need_original:
            return

        # upgrade one queued job for this image, else wait for a running one
        if existing and len(existing) == 1:
            job = existing[0]
            if job["state"] == "queued":
                changed = False
                if need_display and not job["want_display"]:
                    job["want_display"] = True
                    changed = True
                if need_original and not job["want_original"]:
                    job["want_original"] = True
                    changed = True
                if changed:
                    job["target"] = self._target_edge()
                    job["priority"] = min(job["priority"], priority)
                    self._queue.sort(key=lambda jid: self._jobs[jid]["priority"])
                return
            # one job is already running; it cannot be upgraded, so if it does
            # not cover our need, let its completion handler start the other
            # phase (display success handler ensures the full original for the
            # current item). Starting a duplicate decode here would double I/O.
            return
        if existing:
            return

        self._job_seq += 1
        jid = self._job_seq
        job = {
            "id": jid,
            "index": idx,
            "ref": ref,
            "want_display": bool(need_display),
            "want_original": bool(need_original),
            "priority": int(priority),
            "target": self._target_edge(),
            "state": "queued",
        }
        self._jobs[jid] = job
        self._queue.append(jid)
        self._queue.sort(key=lambda x: self._jobs[x]["priority"])
        self._pump()

    def _pump(self) -> None:
        if self._closed:
            return
        while self._active < _MAX_ACTIVE_LOADS and self._queue:
            jid = self._queue.pop(0)
            job = self._jobs.get(jid)
            if job is None or job["state"] != "queued":
                continue
            job["state"] = "running"
            self._active += 1
            self._start_job(job)

    def _start_job(self, job: dict) -> None:
        images = getattr(self._shell, "images", None)
        ref = job["ref"]
        target = job["target"]
        want_display = job["want_display"]
        want_original = job["want_original"]

        def work():
            return _load_worker(images, ref, target, want_display, want_original)

        def ok(result):
            if self._closed:
                self._finish_job(job, pump=False)
                return
            self._finish_job(job, pump=False)
            self._on_loaded(job, result)
            self._pump()

        def err(exc):
            if self._closed:
                self._finish_job(job, pump=False)
                return
            self._finish_job(job, pump=False)
            self._on_loaded(job, {"error": "加载原图失败：%s" % _short_error(exc)})
            self._pump()

        try:
            self._run_async(work, ok, err)
        except Exception as exc:  # noqa: BLE001
            err(exc)

    def _finish_job(self, job: dict, pump: bool = True) -> None:
        removed = self._jobs.pop(job["id"], None)
        if removed is None:
            return
        if job.get("state") == "running":
            self._active = max(0, self._active - 1)
        if pump and not self._closed:
            self._pump()

    def _on_loaded(self, job: dict, result: dict) -> None:
        if self._closed:
            return
        idx = job["index"]
        if not (0 <= idx < len(self._items)):
            return
        is_current = idx == self._index
        error = result.get("error") or ""
        entry = self._cache.get(idx)
        if entry is None:
            entry = {"pixmap": None, "original": None, "width": 0, "height": 0, "error": ""}
            self._cache[idx] = entry

        if error:
            if job["want_display"] and entry.get("pixmap") is None:
                entry["error"] = error
                if is_current:
                    self._stage.show_error(error, retry=self._has_ref(idx))
                    self._copy_image_btn.setEnabled(False)
            # an original-only failure keeps the scaled copy usable
            return

        display_q = result.get("display")
        original_q = result.get("original")
        width = int(result.get("width") or 0)
        height = int(result.get("height") or 0)
        if width and height:
            entry["width"], entry["height"] = width, height

        if job["want_display"] and isinstance(display_q, QImage) and not display_q.isNull():
            if not _alive(self):
                return
            try:
                pixmap = QPixmap.fromImage(display_q)
            except Exception:
                pixmap = QPixmap()
            if not pixmap.isNull():
                entry["pixmap"] = pixmap
                entry["error"] = ""
                entry["display_size"] = (pixmap.width(), pixmap.height())
                if is_current:
                    self._stage.set_image(
                        pixmap,
                        frame_size=(width, height) if width and height else None,
                        detail_pixmap=entry.get("detail_pixmap"),
                    )
                    self._copy_image_btn.setEnabled(True)
                    self._copy_image_btn.setToolTip("把当前图片（优先原始分辨率）复制到剪贴板")

        if job["want_original"] and isinstance(original_q, QImage) and not original_q.isNull():
            if is_current:
                for k, other in self._cache.items():
                    if k != idx:
                        other["original"] = None
                        other["detail_pixmap"] = None
                entry["original"] = original_q
                self._maybe_prepare_detail()
            # non-current originals are intentionally dropped

        if is_current and entry.get("original") is None and entry.get("pixmap") is not None:
            self._request_load(idx, want_display=False, want_original=True, priority=0)

        self._trim_cache()
        if is_current and entry.get("pixmap") is not None:
            self._copy_image_btn.setEnabled(True)

    def _maybe_prepare_detail(self) -> None:
        """Build a full-resolution QPixmap on demand when the user zooms past the preview."""
        if self._closed or not self._items:
            return
        idx = self._index
        entry = self._cache.get(idx)
        if entry is None or entry.get("pixmap") is None:
            return
        if not self._stage.needs_detail():
            return
        original = entry.get("original")
        if not isinstance(original, QImage) or original.isNull():
            return  # original is still loading; _on_loaded() will call us again
        pm = entry.get("detail_pixmap")
        if not isinstance(pm, QPixmap) or pm.isNull():
            try:
                pm = QPixmap.fromImage(original)
            except Exception:
                pm = QPixmap()
            if pm.isNull():
                return
            entry["detail_pixmap"] = pm
        self._stage.set_detail_pixmap(pm)

    def _trim_cache(self) -> None:
        if len(self._cache) <= _MAX_CACHED_FRAMES:
            return
        keep = {self._index, self._index - 1, self._index + 1}
        for key in list(self._cache.keys()):
            if len(self._cache) <= _MAX_CACHED_FRAMES:
                break
            if key in keep:
                continue
            if self._cache[key].get("original") is not None:
                continue
            self._cache.pop(key, None)

    def _prefetch_neighbors(self) -> None:
        for nb in (self._index - 1, self._index + 1):
            if not (0 <= nb < len(self._items)):
                continue
            if self.is_video_item(nb):
                continue  # videos are opened lazily in the media player, not decoded here
            entry = self._cache.get(nb)
            if entry is not None:
                continue
            if self._has_ref(nb):
                self._request_load(nb, want_display=True, want_original=False, priority=1)

    def _retry_current(self) -> None:
        if self._closed or not self._has_ref(self._index):
            return
        idx = self._index
        if self.is_video_item(idx):
            self._enter_video(idx, retry=True)
            return
        entry = self._cache.get(idx)
        if entry is not None and entry.get("pixmap") is not None:
            return
        self._cache.pop(idx, None)
        self._stage.show_loading()
        self._copy_image_btn.setEnabled(False)
        self._request_load(idx, want_display=True, want_original=True, priority=0)

    # ----------------------------------------------------------------- video
    def _video_source_for(self, idx: int) -> str:
        """Local file path when available, otherwise the media URL used by Qt/ffmpeg."""
        if not (0 <= idx < len(self._items)):
            return ""
        ref = _s(self._items[idx], "image")
        if not ref:
            return ""
        images = getattr(self._shell, "images", None)
        if images is not None and hasattr(images, "local_path"):
            try:
                local = images.local_path(ref)
                if local is not None:
                    return str(Path(local).resolve())
            except Exception:
                pass
        if ref.startswith("http://") or ref.startswith("https://"):
            return ref
        if images is not None and hasattr(images, "url_for"):
            try:
                url = images.url_for(ref)
                if url:
                    return str(url)
            except Exception:
                pass
        return ref

    def _video_url_for(self, idx: int) -> str:
        src = self._video_source_for(idx)
        if not src:
            return ""
        if src.startswith("http://") or src.startswith("https://"):
            return src
        try:
            return QUrl.fromLocalFile(src).toString()
        except Exception:
            return ""

    def _video_is_active(self) -> bool:
        return (
            not self._closed
            and self._video_index >= 0
            and self._video_index == self._index
            and self.is_video_item(self._index)
        )

    def _ensure_video_player(self) -> bool:
        if self._video_player is not None:
            return True
        if QMediaPlayer is None or QVideoWidget is None or QMediaContent is None:
            self._video_init_error = "当前环境缺少 QtMultimedia 视频组件（%s）" % (_VIDEO_IMPORT_ERROR or "PyQt5.QtMultimedia")
            return False
        try:
            player = QMediaPlayer(self)
            widget = QVideoWidget(self._video_panel._screen)
            widget.setObjectName("viewerVideoSurface")
            widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            widget.setMinimumSize(1, 1)
            try:
                widget.setAspectRatioMode(Qt.KeepAspectRatio)
            except Exception:
                pass
            self._video_panel.attach_video_widget(widget)
            player.setVideoOutput(widget)
            player.setVolume(0)
            player.setMuted(True)
            player.error.connect(self._on_video_error)
            player.stateChanged.connect(self._on_video_state)
            player.mediaStatusChanged.connect(self._on_video_status)
            self._video_player = player
            self._video_widget = widget
            self._video_init_error = ""
            return True
        except Exception as exc:  # noqa: BLE001
            self._video_init_error = "无法初始化视频播放器：%s" % _short_error(exc)
            return False

    def _stop_video_media(self) -> None:
        """Fully stop and detach the current media; stale callbacks are ignored by seq."""
        self._video_index = -1
        self._video_timeout.stop()
        self._video_seq += 1
        self._video_loading = False
        self._video_ready_fallback = False
        self._video_fallback_attempted = False
        self._video_fallback_running = False
        self._video_paused = False
        player = self._video_player
        if player is not None:
            try:
                player.stop()
            except Exception:
                pass
            try:
                player.setMedia(QMediaContent())
            except Exception:
                pass
        # QMovie keeps the GIF file open on Windows: stop/release the movie
        # BEFORE removing its temp directory, otherwise rmtree fails silently.
        try:
            self._video_panel._stop_movie()
        except Exception:
            pass
        folder = self._video_fallback_dir
        self._video_fallback_dir = ""
        if folder:
            try:
                for _attempt in range(6):
                    if not os.path.isdir(folder):
                        break
                    try:
                        shutil.rmtree(folder, ignore_errors=False)
                    except OSError:
                        try:
                            QApplication.processEvents()
                        except Exception:
                            pass
                        time.sleep(0.05)
            except Exception:
                pass

    def _leave_video(self, force: bool = False) -> None:
        if not force and self._video_index == -1 and self._video_panel.state == "idle":
            return
        self._stop_video_media()
        self._video_url = ""
        self._video_muted = True
        self._video_paused = False
        try:
            self._video_panel.show_idle()
            self._media_stack.setCurrentWidget(self._stage)
        except Exception:
            pass

    def _enter_video(self, idx: int, retry: bool = False) -> None:
        if self._closed:
            return
        self._stop_video_media()
        self._video_index = idx
        self._video_muted = True
        self._video_paused = False
        self._video_fallback_attempted = False
        self._video_fallback_running = False
        self._video_ready_fallback = False
        self._video_loading = True
        try:
            self._stage.show_empty("")
        except Exception:
            pass
        self._copy_image_btn.setEnabled(False)
        self._video_panel.set_post_available(bool(self._post_url_for(idx)))
        self._video_panel.show_loading("正在加载视频…")
        self._media_stack.setCurrentWidget(self._video_panel)
        if self.isVisible():
            self._reposition_toast()

        url = self._video_url_for(idx)
        self._video_url = url
        if not url:
            self._video_loading = False
            self._video_panel.show_error("找不到视频文件或链接")
            return
        if not self._ensure_video_player():
            self._video_loading = False
            self._video_panel.show_error(self._video_init_error or "当前环境无法播放视频")
            return
        player = self._video_player
        try:
            player.stop()
            player.setVolume(0)
            player.setMuted(True)
            player.setMedia(QMediaContent(QUrl(url)))
            player.play()
            self._video_timeout.start(9000)
        except Exception as exc:  # noqa: BLE001
            self._handle_video_failure("无法开始播放：%s" % _short_error(exc))

    def _on_video_error(self, *_args) -> None:
        if not self._video_is_active() or self._video_panel.state in ("fallback", "error"):
            return
        message = ""
        try:
            if self._video_player is not None:
                message = str(self._video_player.errorString() or "")
        except Exception:
            message = ""
        self._handle_video_failure(message or "系统播放器无法解码此视频")

    def _on_video_state(self, state: int) -> None:
        if not self._video_is_active() or self._video_panel.state in ("fallback", "error"):
            return
        try:
            playing = state == QMediaPlayer.PlayingState
            paused = state == QMediaPlayer.PausedState
        except Exception:
            return
        if playing and self._video_panel.state == "loading":
            self._video_loading = False
            self._video_ready_fallback = False
            self._video_timeout.stop()
            self._video_panel.show_ready(fallback=False, muted=self._video_muted)
            self._video_paused = False
        elif paused and self._video_panel.state == "playing":
            self._video_paused = True
            self._video_panel.set_paused(True)

    def _on_video_status(self, status: int) -> None:
        if not self._video_is_active() or self._video_panel.state in ("fallback", "error"):
            return
        try:
            if status == QMediaPlayer.EndOfMedia:
                # Qt5's QMediaPlayer has no setLoops(): loop explicitly.
                player = self._video_player
                if player is not None and self._video_panel.state == "playing":
                    player.setPosition(0)
                    if not self._video_paused:
                        player.play()
        except Exception:
            pass

    def _on_video_timeout(self) -> None:
        if not self._video_is_active() or self._closed:
            return
        state = self._video_panel.state
        if state == "loading":
            if self._video_fallback_attempted and not self._video_fallback_running:
                self._video_panel.show_error("加载超时，请重试")
                return
            if self._video_fallback_running:
                self._video_fallback_running = False
                self._video_timeout.stop()
                self._video_panel.show_error("备用解码超时，请重试")
                return
            self._handle_video_failure("视频加载超时（播放器无响应）")

    def _handle_video_failure(self, message: str) -> None:
        if not self._video_is_active() or self._closed:
            return
        if self._video_panel.state == "fallback":
            return
        error = (message or "系统播放器无法播放此视频").strip()
        if len(error) > 180:
            error = error[:177] + "…"
        self._video_error = error
        if self._video_fallback_attempted:
            if self._video_fallback_running:
                return  # a GIF fallback is already being prepared
            self._video_loading = False
            self._video_timeout.stop()
            self._video_panel.show_error(error)
            return
        self._start_video_fallback(error)

    def _start_video_fallback(self, reason: str) -> None:
        if not self._video_is_active() or self._closed:
            return
        self._video_fallback_attempted = True
        self._video_fallback_running = True
        self._video_loading = True
        src = self._video_source_for(self._index)
        self._video_panel.show_loading("正在使用备用解码器播放…")
        if not src:
            self._video_fallback_running = False
            self._video_loading = False
            self._video_panel.show_error(reason)
            return
        try:
            out_dir = tempfile.mkdtemp(prefix="cviewer_video_")
        except Exception as exc:  # noqa: BLE001
            self._video_fallback_running = False
            self._video_loading = False
            self._video_panel.show_error("备用解码失败：%s" % _short_error(exc))
            return
        self._video_fallback_dir = out_dir
        seq = self._video_seq
        self._video_timeout.start(60000)
        try:
            if self._video_player is not None:
                self._video_player.stop()
                self._video_player.setMedia(QMediaContent())
        except Exception:
            pass

        def work():
            return _video_to_gif(src, out_dir)

        def ok(result):
            self._on_video_fallback_done(seq, result)

        def err(exc):
            self._on_video_fallback_failed(seq, exc)

        try:
            self._run_async(work, ok, err)
        except Exception as exc:  # noqa: BLE001
            self._on_video_fallback_failed(seq, exc)

    def _discard_fallback_result(self, result: Any) -> None:
        folder = ""
        if isinstance(result, dict):
            folder = str(result.get("dir") or "")
        if folder:
            try:
                shutil.rmtree(folder, ignore_errors=True)
            except Exception:
                pass

    def _on_video_fallback_done(self, seq: int, result: Any) -> None:
        if self._closed or seq != self._video_seq or not self._video_is_active():
            self._discard_fallback_result(result)
            return
        self._video_fallback_running = False
        gif = str((result or {}).get("gif") or "") if isinstance(result, dict) else ""
        started = False
        try:
            started = bool(gif) and self._video_panel.start_fallback_movie(gif)
        except Exception:
            traceback.print_exc()
            started = False
        if not started:
            self._on_video_fallback_failed(seq, RuntimeError("备用解码输出无法显示"))
            return
        self._video_loading = False
        self._video_timeout.stop()
        self._video_ready_fallback = True
        self._video_paused = False
        self._video_panel.show_ready(fallback=True, muted=True)
        try:
            self._video_panel._fit_movie()
        except Exception:
            pass

    def _on_video_fallback_failed(self, seq: int, exc: Any) -> None:
        if self._closed or seq != self._video_seq or not self._video_is_active():
            return
        self._video_fallback_running = False
        self._video_loading = False
        self._video_timeout.stop()
        self._video_ready_fallback = False
        folder = self._video_fallback_dir
        self._video_fallback_dir = ""
        if folder:
            try:
                shutil.rmtree(folder, ignore_errors=True)
            except Exception:
                pass
        detail = _short_error(exc)
        if "未找到备用解码器" in detail:
            detail = ("未找到备用解码器（ffmpeg）。请安装 ffmpeg 并加入 PATH，"
                      "或点击“打开原帖”观看。")
        self._video_panel.show_error("备用解码失败：%s" % detail)

    def toggle_video_play(self) -> None:
        if not self._video_is_active():
            return
        state = self._video_panel.state
        if state in ("loading", "error", "idle"):
            return
        if state == "fallback":
            self._video_paused = not self._video_paused
            self._video_panel.set_paused(self._video_paused)
            return
        player = self._video_player
        if player is None:
            return
        try:
            if player.state() == QMediaPlayer.PlayingState:
                player.pause()
                self._video_paused = True
            else:
                if player.mediaStatus() == QMediaPlayer.EndOfMedia:
                    player.setPosition(0)
                player.play()
                self._video_paused = False
            self._video_panel.set_paused(self._video_paused)
        except Exception:
            traceback.print_exc()

    def toggle_video_mute(self) -> None:
        if not self._video_is_active() or self._video_panel.state != "playing":
            return
        self._video_muted = not self._video_muted
        player = self._video_player
        if player is not None:
            try:
                player.setMuted(bool(self._video_muted))
                player.setVolume(0 if self._video_muted else 75)
            except Exception:
                pass
        self._video_panel.set_muted(self._video_muted)

    # ------------------------------------------------------------ thumbnails
    def _on_thumb_clicked(self, index: int) -> None:
        self.go_to(index, source="thumbnail")
        try:
            if self.is_video_current():
                self._video_panel.setFocus(Qt.MouseFocusReason)
            else:
                self._stage.setFocus(Qt.MouseFocusReason)
        except Exception:
            pass

    def _load_visible_thumbs(self) -> None:
        if self._closed or not self._thumbs:
            return
        try:
            vp = max(1, self._strip.viewport().width())
            left = self._strip.horizontalScrollBar().value() - int(vp * 0.6)
            right = self._strip.horizontalScrollBar().value() + int(vp * 1.6)
        except Exception:
            return
        for i, tile in enumerate(self._thumbs):
            if self._thumb_requested[i]:
                continue
            x = i * (_TILE + _TILE_GAP)
            if x + _TILE >= left and x <= right:
                self._thumb_requested[i] = True
                self._request_thumb(i)

    def _request_thumb(self, idx: int) -> None:
        if not (0 <= idx < len(self._items)):
            return
        work = self._items[idx]
        ref = _s(work, "thumb") or _s(work, "image")
        images = getattr(self._shell, "images", None)
        if _is_video_path(ref):
            # QImageReader cannot decode webm/mp4: keep the film-like placeholder and count it as settled.
            self._thumb_done[idx] = True
            if idx < len(self._thumbs):
                self._thumbs[idx].set_thumb(None)
            return
        if not ref or images is None:
            self._thumb_done[idx] = True
            if idx < len(self._thumbs):
                self._thumbs[idx].set_thumb(None)
            return

        def done(pm, i=idx):
            if self._closed:
                return
            self._thumb_done[i] = True
            if 0 <= i < len(self._thumbs):
                self._thumbs[i].set_thumb(pm if isinstance(pm, QPixmap) else None)
                self._thumbs[i].update()

        try:
            images.pixmap(ref, _THUMB, _THUMB, done, owner=self)
        except Exception:
            traceback.print_exc()
            done(None)

    # ----------------------------------------------------------------- toast
    def _notify(self, text: str, kind: str = "info", msec: int = 2600) -> None:
        shell = self._shell
        if shell is not None and hasattr(shell, "toast"):
            try:
                shell.toast(text, kind, msec)
            except Exception:
                traceback.print_exc()
        self._show_local_toast(text, kind, msec)

    def _show_local_toast(self, text: str, kind: str = "info", msec: int = 2600) -> None:
        colors = {
            "info": ("#202329", "#eceef2", "#343a45"),
            "success": ("#1d332b", "#a8efc9", "#2e5444"),
            "warn": ("#3a2f1c", "#ffd996", "#5b4a28"),
            "error": ("#3a2225", "#ffc0c0", "#5a3237"),
        }
        bg, fg, bd = colors.get(kind, colors["info"])
        self._toast_label.setStyleSheet(
            "background: %s; color: %s; border: 1px solid %s; border-radius: 10px;"
            "padding: 8px 18px; font-size: 13px; font-weight: 500;" % (bg, fg, bd)
        )
        self._toast_label.setText(str(text))
        self._toast_label.adjustSize()
        self._toast_label.show()
        self._toast_label.raise_()
        self._reposition_toast()
        self._toast_timer.start(max(600, int(msec)))

    def _reposition_toast(self) -> None:
        if not hasattr(self, "_toast_label") or not self._toast_label.isVisible():
            return
        try:
            self._toast_label.adjustSize()
            w = self._toast_label.width()
            stage_top = self._stage.mapTo(self, QPoint(0, 0)).y()
            stage_bottom = stage_top + self._stage.height()
            y = max(stage_top + 10, stage_bottom - 68 - self._toast_label.height())
            x = max(16, (self.width() - w) // 2)
            self._toast_label.move(x, y)
            self._toast_label.raise_()
        except Exception:
            pass

    # ------------------------------------------------------------------ copy
    def copy_current_image(self) -> bool:
        if self.is_video_current():
            self._notify("视频作品不支持复制静态图片", "warn")
            return False
        entry = self._cache.get(self._index) or {}
        img = entry.get("original")
        if not isinstance(img, QImage) or img.isNull():
            pixmap = entry.get("pixmap")
            if isinstance(pixmap, QPixmap) and not pixmap.isNull():
                img = pixmap.toImage()
            else:
                if entry.get("error"):
                    self._notify("复制失败：图片未加载成功", "error")
                else:
                    self._notify("图片正在加载中，请稍候", "warn")
                return False
        if not isinstance(img, QImage) or img.isNull():
            self._notify("复制失败：当前图片不可用", "error")
            return False
        try:
            clipboard = QApplication.clipboard()
            if clipboard is None:
                raise RuntimeError("无法访问系统剪贴板")
            clipboard.setImage(img)
            QApplication.processEvents()
            self._notify("已复制图片", "success")
            return True
        except Exception:
            traceback.print_exc()
            self._notify("复制图片失败，请重试", "error")
            return False

    def copy_current_link(self) -> bool:
        idx = self._index
        link = self._copy_link_for(idx)
        if not link:
            self._notify("该作品没有可复制的原图链接", "warn")
            return False
        try:
            clipboard = QApplication.clipboard()
            if clipboard is None:
                raise RuntimeError("无法访问系统剪贴板")
            clipboard.setText(link)
            QApplication.processEvents()
            self._notify("已复制原图链接", "success")
            return True
        except Exception:
            traceback.print_exc()
            self._notify("复制链接失败，请重试", "error")
            return False

    def open_original(self) -> bool:
        idx = self._index
        post = self._post_url_for(idx)
        if not post:
            self._notify("该作品没有可打开的帖子链接", "warn")
            return False
        opener = getattr(self._shell, "open_url", None)
        if not callable(opener):
            self._notify("打开原帖失败：当前环境不支持", "error")
            return False
        try:
            opener(post)
            return True
        except Exception:
            traceback.print_exc()
            self._notify("打开原帖失败，请重试", "error")
            return False

    # --------------------------------------------------------------- keyboard
    def _handle_key(self, ev) -> bool:
        if ev.modifiers() & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier):
            return False
        key = ev.key()
        if key == Qt.Key_Escape:
            self.close_viewer()
            return True
        if key == Qt.Key_Left:
            self.go_prev()
            return True
        if key == Qt.Key_Right:
            self.go_next()
            return True
        if key == Qt.Key_Space and self.is_video_current():
            self.toggle_video_play()
            return True
        if key == Qt.Key_M and self.is_video_current():
            self.toggle_video_mute()
            return True
        if key in (Qt.Key_Plus, Qt.Key_Equal):
            self.zoom_in()
            return True
        if key in (Qt.Key_Minus, Qt.Key_Underscore):
            self.zoom_out()
            return True
        if key == Qt.Key_0:
            self.fit_window()
            return True
        if key == Qt.Key_1:
            self.zoom_actual()
            return True
        if key == Qt.Key_F:
            self.fit_window()
            return True
        if key == Qt.Key_Home:
            self.go_to(0, source="keyboard")
            return True
        if key == Qt.Key_End:
            self.go_to(len(self._items) - 1, source="keyboard")
            return True
        return False

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.KeyPress and isinstance(obj, QWidget):
            try:
                mine = obj is self or self.isAncestorOf(obj)
            except Exception:
                mine = False
            if mine and self._handle_key(ev):
                ev.accept()
                return True
        return super().eventFilter(obj, ev)

    # ------------------------------------------------------------- lifecycle
    def is_embedded(self) -> bool:
        """True when this viewer is a child widget inside host.overlay_host()."""
        return bool(getattr(self, "_embedded", False))

    def prepare_embedded(self, parent=None) -> "ImageViewerDialog":
        """Turn a just-constructed dialog into an embedded child widget.

        Equivalent to passing ``embedded=True, parent=host`` to the constructor
        (except that this can be called afterwards, before the first show()).
        Must be called before exec_()/show(); the host is expected to add this
        widget to its overlay layout and call show().
        """
        if self._in_exec or self.isVisible():
            raise RuntimeError("prepare_embedded() must be called before the viewer is shown")
        if isinstance(parent, QWidget):
            self.setParent(parent)
        self._embedded = True
        # QDialog ctor forces Dialog window flags; clear them completely so this
        # becomes a normal child widget that never opens an OS window.
        self.setWindowFlags(Qt.Widget)
        self.setModal(False)
        self.setWindowModality(Qt.NonModal)
        self.setMinimumSize(900, 580)
        return self

    def showEvent(self, ev) -> None:
        # An embedded viewer may be shown again after its parent window was
        # hidden/restored (that hide is not a close); make sure flags are still
        # those of a plain child and restore the app-wide key filter.
        if self._embedded and (self.isWindow() or int(self.windowType()) != 0):
            try:
                self.setWindowFlags(Qt.Widget)
                self.setModal(False)
                self.setWindowModality(Qt.NonModal)
            except Exception:
                pass
        super().showEvent(ev)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
        QTimer.singleShot(0, self._after_show)

    def _after_show(self) -> None:
        if self._closed or not self.isVisible():
            return
        self._strip.scroll_to_index(self._index, center=True)
        self._load_visible_thumbs()
        self._reposition_nav_buttons()
        try:
            if self.is_video_current():
                self._video_panel.setFocus(Qt.OtherFocusReason)
            else:
                self._stage.setFocus(Qt.OtherFocusReason)
        except Exception:
            pass
        self._reposition_toast()

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        try:
            self._reposition_toast()
        except Exception:
            pass
        self._reposition_nav_buttons()

    def close_viewer(self) -> None:
        if self._closed:
            return
        self.reject()

    def _shutdown(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self._toast_timer.stop()
        except Exception:
            pass
        try:
            self._toast_label.hide()
        except Exception:
            pass
        try:
            app = QApplication.instance()
            if app is not None:
                app.removeEventFilter(self)
        except Exception:
            pass
        try:
            self._queue.clear()
            self._stage.clear_for_close()
        except Exception:
            pass
        try:
            self._leave_video(force=True)
        except Exception:
            traceback.print_exc()
        # Tell the shell/embedding host that this viewer is fully shut down.
        # _closed is set before any cleanup, so this signal is emitted once even
        # if done() and closeEvent() both fire for the same close.
        try:
            self.closed.emit()
        except Exception:
            traceback.print_exc()

    def hideEvent(self, ev) -> None:
        # A plain hide() is NOT a close: an overlay host may temporarily hide
        # the viewer while stacking another layer and show it again afterwards.
        # Only the explicit close paths (reject/done/closeEvent/close_viewer)
        # shut down media, jobs and timers, so hide()/show() round-trips keep
        # the loaded image and band positions intact.
        super().hideEvent(ev)

    def done(self, r: int) -> None:
        self._shutdown()
        super().done(r)

    def closeEvent(self, ev) -> None:
        self._shutdown()
        super().closeEvent(ev)

    def exec_(self) -> int:
        if self._embedded:
            raise RuntimeError(
                "ImageViewerDialog(embedded=True) 不能调用 exec_()；请通过 host 布局 show()"
            )
        if self._empty or not self._items:
            self._shutdown()
            shell = self._shell
            if shell is not None and hasattr(shell, "toast"):
                try:
                    shell.toast("该作品没有可显示的图片。", "warn")
                except Exception:
                    pass
            return QDialog.Rejected
        self._in_exec = True
        try:
            return super().exec_()
        finally:
            self._in_exec = False
