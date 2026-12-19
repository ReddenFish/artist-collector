"""异步图片加载与缓存（Qt 原生界面）。

- 本地图片优先直接从 data/<ref> 读取（最快）；找不到时走 /media/<ref>。
- 后台 QThreadPool 读取/缩放/裁剪，主线程只做 QPixmap.fromImage 与回调。
- 所有回调都做了 QObject 存活保护，页面关闭/刷新后不会向已销毁控件绘制。
"""
from __future__ import annotations

import os
import time
import urllib.parse
from collections import OrderedDict
from pathlib import Path

import requests
from PyQt5.QtCore import QObject, QRect, QSize, Qt, QThreadPool, QRunnable, pyqtSignal, QTimer
from PyQt5.QtGui import QColor, QImage, QImageReader, QPainter, QPen, QPixmap

from .theme import C, qc

try:
    import sip  # PyQt5.sip
except Exception:  # pragma: no cover
    sip = None  # type: ignore


def _alive(owner) -> bool:
    if owner is None:
        return True
    try:
        return not sip.isdeleted(owner)
    except Exception:
        return True


def _cover_crop(img: QImage, w: int, h: int) -> QImage:
    if w <= 0 or h <= 0 or img.isNull():
        return img
    w = int(w)
    h = int(h)
    if img.width() == w and img.height() == h:
        return img
    scaled = img.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    left = max(0, (scaled.width() - w) // 2)
    top = max(0, (scaled.height() - h) // 2)
    return scaled.copy(QRect(left, top, w, h))


class _Task(QRunnable):
    def __init__(self, store: "ImageStore", key: str, ref: str, w: int, h: int):
        super().__init__()
        self.store = store
        self.key = key
        self.ref = ref
        self.w = w
        self.h = h

    def run(self) -> None:  # noqa: D401
        img = None
        try:
            img = self.store._fetch(self.ref, self.w, self.h)
        except Exception:
            img = None
        try:
            self.store._done.emit(self.key, img)
        except Exception:
            pass


class ImageStore(QObject):
    _done = pyqtSignal(str, object)

    def __init__(self, api_client, data_dir: str | Path | None = None, parent: QObject | None = None,
                 max_threads: int = 6, cache_size: int = 420):
        super().__init__(parent)
        self.api = api_client
        self.base_url = api_client.base_url.rstrip("/")
        self.data_dir = Path(data_dir) if data_dir else (Path(__file__).resolve().parent.parent / "data")
        self.max_threads = max_threads
        self.cache_size = cache_size
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(max_threads)
        self._cache: "OrderedDict[str, QPixmap]" = OrderedDict()
        self._pending: dict[str, list[tuple[object, object]]] = {}
        self._failed: dict[str, float] = {}
        self._placeholders: "OrderedDict[str, QPixmap]" = OrderedDict()
        self._done.connect(self._on_done)

    # -- public --------------------------------------------------------------
    def local_path(self, ref: str | None) -> Path | None:
        text = str(ref or "").strip()
        if not text:
            return None
        if text.startswith("http://") or text.startswith("https://"):
            return None
        rel = text.lstrip("/")
        candidates = [self.data_dir / rel]
        if rel.startswith("data/"):
            candidates.append(self.data_dir / rel[len("data/"):])
        for cand in candidates:
            try:
                if cand.is_file():
                    return cand
            except OSError:
                pass
        return None

    def url_for(self, ref: str | None) -> str:
        text = str(ref or "").strip()
        if not text:
            return ""
        if text.startswith("http://") or text.startswith("https://"):
            return text
        return self.base_url + "/media/" + urllib.parse.quote(text.lstrip("/"), safe="/")

    def placeholder(self, w: int, h: int, kind: str = "image") -> QPixmap:
        w = max(1, int(w)); h = max(1, int(h))
        key = f"{kind}:{w}x{h}"
        pm = self._placeholders.get(key)
        if pm is not None:
            return pm
        pm = QPixmap(w, h)
        pm.fill(QColor(C["cover"]))
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        # 轻微渐变：左上稍亮
        p.fillRect(QRect(0, 0, w, h // 2), QColor(255, 255, 255, 4))
        col = QColor(C["dim"])
        col.setAlpha(130)
        p.setPen(QPen(col, 1.4))
        # 简洁的图片/头像占位图形
        if kind == "avatar":
            cx, cy, r = w // 2, h // 2, max(4, min(w, h) // 4)
            p.drawEllipse(cx - r, cy - r - 2, 2 * r, 2 * r)
            p.drawArc(cx - r, cy + 2, 2 * r, 2 * r, 0, 180 * 16)
        else:
            iw = max(10, min(w // 2, 42)); ih = max(8, min(h // 2, 32))
            x = (w - iw) // 2; y = (h - ih) // 2
            p.drawRoundedRect(x, y, iw, ih, 4, 4)
            p.drawLine(x + 4, y + ih - 5, x + iw // 3, y + ih // 2)
            p.drawLine(x + iw // 3, y + ih // 2, x + iw // 2, y + ih - 9)
            p.drawLine(x + iw // 2, y + ih - 9, x + iw - 6, y + ih // 3)
            p.drawEllipse(x + iw - 12, y + 5, 4, 4)
        p.end()
        self._placeholders[key] = pm
        if len(self._placeholders) > 30:
            self._placeholders.popitem(last=False)
        return pm

    def pixmap(self, ref: str | None, w: int, h: int, callback=None, owner=None) -> QPixmap | None:
        """异步获取已裁剪为目标尺寸的 QPixmap。

        缓存命中时立即返回并同步调用 callback；未命中返回 None，稍后回调。
        callback 可为 None。owner 传入使用该图片的 QWidget，销毁后自动丢弃回调。
        """
        text = str(ref or "").strip()
        w = max(1, int(w)); h = max(1, int(h))
        if not text:
            return None
        key = f"{text}|{w}x{h}"
        pm = self._cache.get(key)
        if pm is not None:
            self._cache.move_to_end(key)
            if callback is not None:
                _safe_call(callback, pm, owner)
            return pm
        failed_at = self._failed.get(key)
        if failed_at is not None:
            if time.monotonic() - failed_at < 45:
                if callback is not None:
                    _safe_call(callback, None, owner)
                return None
            self._failed.pop(key, None)
        pending = self._pending.get(key)
        if pending is not None:
            if callback is not None:
                pending.append((callback, owner))
            return None
        self._pending[key] = []
        if callback is not None:
            self._pending[key].append((callback, owner))
        self.pool.start(_Task(self, key, text, w, h))
        return None

    def prefetch(self, refs, w: int, h: int) -> None:
        for ref in refs or []:
            if ref:
                self.pixmap(ref, w, h, None, None)

    def invalidate(self, ref: str | None = None) -> None:
        if ref is None:
            self._cache.clear()
            self._failed.clear()
            return
        text = str(ref)
        prefix = text + "|"
        for key in [k for k in self._cache if k.startswith(prefix)]:
            self._cache.pop(key, None)
        for key in [k for k in self._failed if k.startswith(prefix)]:
            self._failed.pop(key, None)

    # -- worker --------------------------------------------------------------
    def _fetch(self, ref: str, w: int, h: int) -> QImage | None:
        path = self.local_path(ref)
        if path is not None:
            reader = QImageReader(str(path))
            reader.setAutoTransform(True)
            img = reader.read()
            if not img.isNull():
                return _cover_crop(img, w, h)
        url = self.url_for(ref)
        if not url:
            return None
        try:
            resp = requests.get(url, timeout=18, headers={"User-Agent": "ArtistCollector-Qt/2.0"})
            if resp.status_code != 200 or not resp.content:
                return None
            img = QImage.fromData(resp.content)
            if img.isNull():
                return None
            return _cover_crop(img, w, h)
        except Exception:
            return None

    def _on_done(self, key: str, img: object) -> None:
        callbacks = self._pending.pop(key, [])
        pm = None
        if isinstance(img, QImage) and not img.isNull():
            pm = QPixmap.fromImage(img)
            self._cache[key] = pm
            self._cache.move_to_end(key)
            while len(self._cache) > self.cache_size:
                self._cache.popitem(last=False)
        else:
            self._failed[key] = time.monotonic()
        for cb, owner in callbacks:
            _safe_call(cb, pm, owner)


def _safe_call(cb, pm, owner) -> None:
    if not _alive(owner):
        return
    try:
        cb(pm)
    except Exception:
        pass


def rounded_pixmap(src: QPixmap, w: int, h: int, radius: int) -> QPixmap:
    """把源图裁成 w×h 圆角（用于头像/封面）。"""
    if src is None or src.isNull():
        return QPixmap()
    scaled = src.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    left = max(0, (scaled.width() - w) // 2)
    top = max(0, (scaled.height() - h) // 2)
    cut = scaled.copy(left, top, w, h)
    out = QPixmap(w, h)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    from PyQt5.QtGui import QPainterPath
    path = QPainterPath()
    path.addRoundedRect(0, 0, w, h, radius, radius)
    p.setClipPath(path)
    p.drawPixmap(0, 0, cut)
    p.end()
    return out


def circle_pixmap(src: QPixmap, size: int) -> QPixmap:
    return rounded_pixmap(src, size, size, size // 2)


__all__ = ["ImageStore", "rounded_pixmap", "circle_pixmap"]
