# -*- coding: utf-8 -*-
"""爬虫列表页（PyQt5）。

只读数据来源：GET /api/crawler 与 GET /api/artists/<id>（查看作品/来源计数）。
本页的写操作只有一个：用户点击“开始抓取”时 POST /api/crawler/run {}。
页面隐藏/销毁时停止轮询和缩略图加载，不保留后台定时器。
"""
from __future__ import annotations

import json
import time

from PyQt5.QtCore import Qt, QTimer, pyqtSignal
from PyQt5.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .base import BasePage
from ..images import circle_pixmap, rounded_pixmap
from ..theme import C, app_font
from ..widgets.common import FlowLayout, fmt_count, make_button, make_chip


# 与 app/server.py / app/crawler.py 的平台顺序保持一致。
CRAWLER_PLATFORMS = (
    "pixiv",
    "twitter",
    "gelbooru",
    "artstation",
    "bilibili",
    "mihuashi",
    "weibo",
    "xiaohongshu",
)
CRAWLER_LABELS = {
    "pixiv": "Pixiv",
    "twitter": "Twitter/X",
    "gelbooru": "Gelbooru",
    "artstation": "ArtStation",
    "bilibili": "Bilibili",
    "mihuashi": "米画师",
    "weibo": "微博",
    "xiaohongshu": "小红书",
}
_SOURCE_ALIASES = {
    "x": "twitter",
    "twitter/x": "twitter",
    "twitter": "twitter",
    "pixiv": "pixiv",
    "gelbooru": "gelbooru",
    "artstation": "artstation",
    "bilibili": "bilibili",
    "mihuashi": "mihuashi",
    "米画师": "mihuashi",
    "weibo": "weibo",
    "微博": "weibo",
    "xiaohongshu": "xiaohongshu",
    "小红书": "xiaohongshu",
}

_PHASE_LABELS = {
    "preparing": "准备中",
    "starting": "准备中",
    "init": "准备中",
    "discovering": "发现目标",
    "scanning": "扫描作品",
    "listing": "读取作品列表",
    "fetching_list": "读取作品列表",
    "fetching": "获取作品",
    "downloading": "下载作品",
    "download": "下载作品",
    "writing": "写入作品库",
    "saving": "写入作品库",
    "syncing": "同步 Eagle",
    "eagle": "同步 Eagle",
    "done": "收尾",
    "finishing": "收尾",
    "finalizing": "收尾",
}


def _int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _clip(value, limit=40):
    """把任意值压成单行纯文本并截断。"""
    text = " ".join(str(value if value is not None else "").split())
    if limit > 0 and len(text) > limit:
        return text[: max(1, limit - 1)] + "…"
    return text


def _error_text(exc):
    message = getattr(exc, "message", None) or str(exc)
    return _clip(message or "未知错误", 220)


def _now_text():
    return time.strftime("%H:%M:%S")


def _phase_label(phase):
    key = str(phase or "").strip().lower()
    if not key:
        return ""
    return _PHASE_LABELS.get(key, _clip(phase, 20))


def _source_key(raw):
    key = str(raw or "").strip().lower()
    return _SOURCE_ALIASES.get(key, key)


def _platform_label(key, fallback="其他"):
    return CRAWLER_LABELS.get(key) or (_clip(key, 16) or fallback)


def _initial(name):
    text = str(name or "").strip() or "画"
    return text[0].upper()


def _active_targets(targets):
    """返回 [(canonical_key, [values...]), ...]；只保留非空目标。"""
    if not isinstance(targets, dict):
        return []
    found = {}
    for raw_key, raw_val in targets.items():
        key = _source_key(raw_key)
        if not key:
            continue
        if isinstance(raw_val, (list, tuple)):
            values = [
                str(v).strip()
                for v in raw_val
                if v is not None and str(v).strip()
            ]
        elif raw_val:
            values = [str(raw_val).strip()]
        else:
            values = []
        if not values:
            continue
        bucket = found.setdefault(key, [])
        for value in values:
            if value not in bucket:
                bucket.append(value)
    ordered = []
    for key in CRAWLER_PLATFORMS:
        if key in found:
            ordered.append((key, found.pop(key)))
    for key in sorted(found):
        ordered.append((key, found[key]))
    return ordered


def _work_tags_text(work, limit=3):
    raw = work.get("tags")
    tags = []
    if isinstance(raw, (list, tuple)):
        for item in raw:
            if isinstance(item, dict):
                text = item.get("name") or item.get("tag") or ""
            else:
                text = item
            text = _clip(text, 20)
            if text and text not in tags:
                tags.append(text)
    elif isinstance(raw, str):
        for item in raw.replace("，", ",").split(","):
            text = _clip(item, 20)
            if text and text not in tags:
                tags.append(text)
    if not tags:
        return ""
    label = " ".join("#" + tag for tag in tags[:limit])
    if len(tags) > limit:
        label += f" +{len(tags) - limit}"
    return label


def _work_stats_text(work):
    parts = []
    likes = _int(work.get("likes"))
    bookmarks = _int(work.get("bookmarks"))
    if likes > 0:
        parts.append("赞 " + fmt_count(likes))
    if bookmarks > 0:
        parts.append("藏 " + fmt_count(bookmarks))
    return " · ".join(parts)


def _work_source_label(work):
    raw = work.get("source") or work.get("platform") or ""
    key = _source_key(raw)
    if not key:
        return "其他"
    return _platform_label(key)


def _counts_from_works(works):
    counts = {}
    for work in works:
        if not isinstance(work, dict):
            continue
        key = _source_key(work.get("source") or work.get("platform") or "")
        if not key:
            continue
        counts[key] = counts.get(key, 0) + 1
    return counts


def _artist_signature(artist):
    """画师列表中会改变作品集合/计数的字段指纹（不含易变的运行进度）。"""
    if not isinstance(artist, dict):
        return ""
    try:
        payload = {
            key: artist.get(key)
            for key in (
                "id",
                "crawler_count",
                "crawler_last",
                "crawler_state",
                "crawler_targets",
            )
        }
        return json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    except Exception:
        return repr(artist.get("id"))


def _artists_fingerprint(artists):
    return tuple(_artist_signature(a) for a in artists if isinstance(a, dict))


def _section_label(text, object_name="", muted=True):
    label = QLabel(text)
    if object_name:
        label.setObjectName(object_name)
    label.setTextFormat(Qt.PlainText)
    label.setStyleSheet(
        f"font-size:10px; font-weight:700; color:{C['muted'] if muted else C['text2']};"
        " background:transparent; letter-spacing:1px;"
    )
    return label


class _WorkCard(QFrame):
    """完整作品卡片：点击/回车调用 shell.open_viewer。缩略图按可见范围懒加载。"""

    clicked = pyqtSignal(int)

    def __init__(self, work, index, images=None, parent=None):
        super().__init__(parent)
        self.work = work
        self.index = int(index)
        self._images = images
        self._thumb_requested = False
        self._thumb_ref = str(work.get("thumb") or work.get("image") or "").strip()
        self.setObjectName("crawlerWorkCard")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedSize(260, 286)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setStyleSheet(
            f"QFrame#crawlerWorkCard {{ background:{C['surface2']}; border:1px solid {C['border_soft']};"
            " border-radius:12px; }"
            f"QFrame#crawlerWorkCard:hover {{ background:{C['card_hover']}; border-color:{C['accent_line']}; }}"
            f"QFrame#crawlerWorkCard:focus {{ border:1px solid {C['accent_hover']}; }}"
        )

        cover = C.get("cover", C["surface2"])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)

        self._thumb = QLabel()
        self._thumb.setObjectName("crawlerWorkThumb")
        self._thumb.setFixedSize(244, 172)
        self._thumb.setAlignment(Qt.AlignCenter)
        self._thumb.setTextFormat(Qt.PlainText)
        self._thumb.setText("点击查看大图")
        self._thumb.setStyleSheet(
            f"background:{cover}; border:none; border-radius:8px; color:{C['dim']}; font-size:11px;"
            f" font-family:'{app_font().family()}';"
        )
        lay.addWidget(self._thumb, 0, Qt.AlignHCenter)

        title_full = str(work.get("title") or work.get("key") or "未命名作品").strip() or "未命名作品"
        self._title = QLabel(_clip(title_full, 56))
        self._title.setObjectName("crawlerWorkTitle")
        self._title.setTextFormat(Qt.PlainText)
        self._title.setWordWrap(True)
        self._title.setFixedHeight(38)
        self._title.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self._title.setStyleSheet(
            f"font-size:13px; font-weight:600; color:{C['text']}; background:transparent;"
        )
        self._title.setToolTip(title_full)
        lay.addWidget(self._title)

        tags_text = _work_tags_text(work)
        tags_full = ""
        if isinstance(work.get("tags"), (list, tuple)):
            tags_full = " ".join(
                "#" + (str(t.get("name") if isinstance(t, dict) else t) or "").strip()
                for t in work.get("tags")
                if str(t.get("name") if isinstance(t, dict) else t or "").strip()
            )
        elif work.get("tags"):
            tags_full = str(work.get("tags"))
        self._tags = QLabel(tags_text if tags_text else " ")
        self._tags.setObjectName("crawlerWorkTags")
        self._tags.setTextFormat(Qt.PlainText)
        self._tags.setFixedHeight(18)
        self._tags.setStyleSheet(
            f"font-size:11px; color:{C['muted']}; background:transparent;"
        )
        self._tags.setToolTip(tags_full[:500])
        lay.addWidget(self._tags)

        meta = QWidget()
        meta.setStyleSheet("background:transparent;")
        meta_lay = QHBoxLayout(meta)
        meta_lay.setContentsMargins(0, 0, 0, 0)
        meta_lay.setSpacing(6)
        self._source_chip = make_chip(
            _work_source_label(work),
            color=C["accent_hover"],
            bg=C["accent_soft"],
            object_name="crawlerWorkSourceChip",
        )
        self._source_chip.setTextFormat(Qt.PlainText)
        meta_lay.addWidget(self._source_chip, 0, Qt.AlignVCenter)
        meta_lay.addStretch(1)
        self._stats = QLabel(_work_stats_text(work) or " ")
        self._stats.setObjectName("crawlerWorkStats")
        self._stats.setTextFormat(Qt.PlainText)
        self._stats.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self._stats.setStyleSheet(
            f"font-size:11px; color:{C['text2']}; background:transparent;"
        )
        meta_lay.addWidget(self._stats, 0, Qt.AlignVCenter)
        lay.addWidget(meta)

        # 子控件不拦截鼠标事件，整张卡片可点击，悬浮/聚焦状态稳定。
        for widget in (self._thumb, self._title, self._tags, meta, self._source_chip, self._stats):
            widget.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setToolTip(title_full)

    @property
    def thumb_requested(self):
        return self._thumb_requested

    def _apply_thumb(self, pixmap):
        try:
            if pixmap is None or pixmap.isNull():
                self._thumb.setText("封面加载失败")
                return
            self._thumb.setText("")
            self._thumb.setPixmap(rounded_pixmap(pixmap, 244, 172, 8))
            self._thumb.setStyleSheet("background:transparent; border:none;")
        except RuntimeError:
            # 卡片已随页面销毁，忽略迟到的回调。
            pass

    def _on_thumb_ready(self, pixmap, owner=None):
        self._apply_thumb(pixmap)

    def ensure_thumb_loaded(self):
        if self._thumb_requested:
            return
        self._thumb_requested = True
        if not self._thumb_ref:
            self._thumb.setText("暂无封面")
            return
        if self._images is None:
            self._thumb.setText("封面不可用")
            return
        self._thumb.setText("载入封面…")
        try:
            self._images.pixmap(
                self._thumb_ref,
                244,
                172,
                self._on_thumb_ready,
                owner=self._thumb,
            )
        except Exception:
            self._thumb.setText("封面加载失败")

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.pos()):
            self.clicked.emit(self.index)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.clicked.emit(self.index)
            event.accept()
            return
        super().keyPressEvent(event)


class _ArtistCard(QFrame):
    """爬虫列表中的一位画师卡片。数据由 CrawlerPage 异步填充。"""

    def __init__(self, artist, shell, parent=None):
        super().__init__(parent)
        self.artist = artist
        self.shell = shell
        self.artist_id = str(artist.get("id") or "")
        self.setObjectName("crawlerArtistCard")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setStyleSheet(
            f"QFrame#crawlerArtistCard {{ background:{C['surface']}; border:1px solid {C['border_soft']};"
            " border-radius:12px; }"
            f"QFrame#crawlerArtistCard:hover {{ background:{C['card_hover']}; border-color:{C['border']}; }}"
            # 局部样式表会覆盖应用级 QPushButton 规则，因此卡片内的按钮需完整重述。
            f"QPushButton {{ background:{C['surface2']}; color:{C['text2']};"
            f" border:1px solid {C['border']}; border-radius:8px; padding:7px 13px;"
            " font-size:13px; font-weight:500; }"
            f"QPushButton:hover {{ background:{C['card_hover']}; color:{C['text']};"
            " border-color:#39404a; }"
            f"QPushButton:pressed {{ background:{C['card']}; }}"
            f"QPushButton:disabled {{ color:{C['dim']}; background:{C['surface']};"
            f" border-color:{C['border_soft']}; }}"
            f"QPushButton[role=\"primary\"] {{ background:{C['accent']}; color:#061529;"
            f" border:1px solid {C['accent']}; font-weight:700; }}"
            f"QPushButton[role=\"primary\"]:hover {{ background:{C['accent_hover']};"
            f" border-color:{C['accent_hover']}; color:#061529; }}"
            f"QPushButton[role=\"primary\"]:pressed {{ background:{C['accent_press']}; }}"
            "QPushButton[role=\"primary\"]:disabled { background:#34455e;"
            " border-color:#34455e; color:#8fa3bd; }"
        )

        name = str(
            artist.get("name") or artist.get("display_name") or self.artist_id or "未命名画师"
        ).strip()
        full_name = name or "未命名画师"

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 14)
        root.setSpacing(8)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(12)

        self._avatar = QLabel()
        self._avatar.setObjectName("crawlerArtistAvatar")
        self._avatar.setFixedSize(62, 62)
        self._avatar.setAlignment(Qt.AlignCenter)
        self._avatar.setTextFormat(Qt.PlainText)
        self._avatar.setText(_initial(name))
        self._avatar.setStyleSheet(
            f"background:{C['card_hover']}; color:{C['text2']}; border:1px solid {C['border']};"
            f" border-radius:31px; font-size:22px; font-weight:700; font-family:'{app_font().family()}';"
        )
        top.addWidget(self._avatar, 0, Qt.AlignTop)

        info = QVBoxLayout()
        info.setContentsMargins(0, 1, 0, 0)
        info.setSpacing(5)

        name_row = QHBoxLayout()
        name_row.setContentsMargins(0, 0, 0, 0)
        name_row.setSpacing(8)
        self._name = QLabel(_clip(full_name, 26))
        self._name.setObjectName("crawlerArtistName")
        self._name.setTextFormat(Qt.PlainText)
        self._name.setStyleSheet(
            f"font-size:16px; font-weight:700; color:{C['text']}; background:transparent;"
        )
        self._name.setToolTip(full_name)
        name_row.addWidget(self._name, 0, Qt.AlignVCenter)

        works = _int(artist.get("crawler_count"), _int(artist.get("works_count"), 0))
        self._count_chip = make_chip(
            f"共 {fmt_count(works)} 件作品",
            color=C["accent_hover"],
            bg=C["accent_soft"],
            object_name="crawlerArtistCountChip",
        )
        self._count_chip.setTextFormat(Qt.PlainText)
        name_row.addWidget(self._count_chip, 0, Qt.AlignVCenter)
        name_row.addStretch(1)
        info.addLayout(name_row)

        meta_text = f"{self.artist_id} · 画师档案" if self.artist_id else "画师档案"
        last = artist.get("crawler_last")
        if last:
            meta_text += f" · 上次抓取 {_clip(last, 24)}"
        self._meta = QLabel(_clip(meta_text, 72))
        self._meta.setObjectName("crawlerArtistMeta")
        self._meta.setTextFormat(Qt.PlainText)
        self._meta.setStyleSheet(
            f"font-size:11px; color:{C['muted']}; background:transparent;"
        )
        self._meta.setToolTip(meta_text)
        info.addWidget(self._meta)
        top.addLayout(info, 1)

        button_col = QVBoxLayout()
        button_col.setContentsMargins(0, 0, 0, 0)
        button_col.setSpacing(6)
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.setSpacing(6)
        self.open_btn = make_button(
            "打开档案",
            "",
            "crawlerOpenArtistBtn",
            f"在画师档案中打开「{_clip(full_name, 24)}」",
        )
        self.works_btn = make_button(
            "查看作品",
            "primary",
            "crawlerViewWorksBtn",
            f"查看「{_clip(full_name, 24)}」的完整作品",
        )
        buttons.addWidget(self.open_btn)
        buttons.addWidget(self.works_btn)
        button_col.addLayout(buttons)
        button_col.addStretch(1)
        top.addLayout(button_col, 0)
        root.addLayout(top)

        # 来源计数 chips：由作品明细真实统计后填充（初始/加载中占位）。
        counts_row = QHBoxLayout()
        counts_row.setContentsMargins(0, 0, 0, 0)
        counts_row.setSpacing(6)
        self._counts_layout = counts_row
        root.addLayout(counts_row)
        self.set_counts_loading("读取来源计数…")

        # 目标标签：最多三键（pixiv / twitter / gelbooru），压缩成单行 chips。
        targets_row = QHBoxLayout()
        targets_row.setContentsMargins(0, 0, 0, 0)
        targets_row.setSpacing(6)
        tag_label = QLabel("目标")
        tag_label.setObjectName("crawlerTargetsLabel")
        tag_label.setStyleSheet(
            f"font-size:10px; font-weight:700; color:{C['muted']}; background:transparent;"
            " letter-spacing:1px;"
        )
        targets_row.addWidget(tag_label, 0, Qt.AlignVCenter)
        active = _active_targets(artist.get("crawler_targets"))
        if not active:
            empty = QLabel("未设置爬虫目标（请在画师档案中设置）")
            empty.setObjectName("crawlerTargetsEmpty")
            empty.setTextFormat(Qt.PlainText)
            empty.setStyleSheet(
                f"font-size:11px; color:{C['dim']}; background:transparent;"
            )
            targets_row.addWidget(empty, 0, Qt.AlignVCenter)
        else:
            for key, values in active[:4]:
                full = f"{_platform_label(key)} · {'、'.join(values)}"
                chip = make_chip(
                    _clip(full, 24),
                    color=C["gold"],
                    bg=C["gold_soft"],
                    object_name=f"crawlerTargetChip_{key}",
                )
                chip.setTextFormat(Qt.PlainText)
                chip.setToolTip(full[:500])
                targets_row.addWidget(chip, 0, Qt.AlignVCenter)
        targets_row.addStretch(1)
        self._targets_layout = targets_row
        root.addLayout(targets_row)

        # 头像加载（异步；占位首字始终先显示）。
        ref = str(artist.get("avatar") or artist.get("avatar_url") or "").strip()
        images = getattr(shell, "images", None)
        if ref and images is not None:
            try:
                images.pixmap(ref, 62, 62, self._on_avatar_ready, owner=self._avatar)
            except Exception:
                pass

    def _on_avatar_ready(self, pixmap, owner=None):
        try:
            if pixmap is None or pixmap.isNull():
                return
            self._avatar.setText("")
            self._avatar.setPixmap(circle_pixmap(pixmap, 62))
            self._avatar.setStyleSheet("background:transparent; border:none;")
        except RuntimeError:
            pass

    def _clear_counts(self):
        while self._counts_layout.count():
            item = self._counts_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

    def _rows_message(self, object_name, text, dim=False):
        self._clear_counts()
        label = QLabel(text)
        label.setObjectName(object_name)
        label.setTextFormat(Qt.PlainText)
        label.setStyleSheet(
            f"font-size:11px; color:{C['dim'] if dim else C['muted']}; background:transparent;"
        )
        self._counts_layout.addWidget(label, 0, Qt.AlignVCenter)
        self._counts_layout.addStretch(1)

    def set_counts_loading(self, text="读取来源计数…"):
        self._rows_message("crawlerCountsLoading", text)

    def set_counts_error(self, text):
        self._rows_message(
            "crawlerCountsError",
            "来源计数暂不可用" + (f" · {text}" if text else ""),
        )

    def set_counts(self, counts):
        self._clear_counts()
        counts = counts if isinstance(counts, dict) else {}
        keys = list(CRAWLER_PLATFORMS)
        for key in sorted(counts):
            if key not in keys and _int(counts.get(key)) > 0:
                keys.append(key)
        shown = 0
        for key in keys:
            value = _int(counts.get(key), 0)
            if value <= 0:
                continue
            chip = make_chip(
                f"{_platform_label(key)} {fmt_count(value)}",
                color=C["accent_hover"],
                bg=C["accent_soft"],
                object_name=f"crawlerSourceChip_{key}",
            )
            chip.setTextFormat(Qt.PlainText)
            chip.setToolTip(f"{_platform_label(key)} · {fmt_count(value)} 件完整作品")
            self._counts_layout.addWidget(chip, 0, Qt.AlignVCenter)
            shown += 1
        if shown == 0:
            label = QLabel("暂无来源作品")
            label.setObjectName("crawlerCountsEmpty")
            label.setTextFormat(Qt.PlainText)
            label.setStyleSheet(
                f"font-size:11px; color:{C['dim']}; background:transparent;"
            )
            self._counts_layout.addWidget(label, 0, Qt.AlignVCenter)
        self._counts_layout.addStretch(1)

    def set_work_count(self, count):
        self._count_chip.setTextFormat(Qt.PlainText)
        self._count_chip.setText(f"共 {fmt_count(max(0, _int(count)))} 件作品")

    def hideEvent(self, event):
        super().hideEvent(event)


class CrawlerPage(BasePage):
    """爬虫列表 / 完整作品查看页。"""

    # 作品子页 stack 下标
    _WORKS_READY = 0
    _WORKS_LOADING = 1
    _WORKS_ERROR = 2
    _WORKS_EMPTY = 3

    def __init__(self, shell, parent=None):
        super().__init__(shell)
        if parent is not None:
            self.setParent(parent)
        self.setObjectName("crawlerPage")

        self._data = None
        self._loading = False
        self._error = ""
        self._loaded_at = 0.0
        self._page_visible = False

        self._artists_by_id = {}
        self._artist_sigs = {}
        self._artists_fp = None
        self._artist_cards = []
        self._artists_generation = 0
        self._counts_cache = {}
        self._works_cache = {}

        self._notice_text = ""
        self._notice_kind = ""

        # 开始抓取请求的短暂过渡态（POST 成功后到轮询看到 running 之间）。
        self._run_requested = False
        self._run_requested_until = 0.0

        self._consecutive_poll_errors = 0

        self._selected_id = None
        self._works_display_open = False
        self._works_token = 0
        self._works_items = []
        self._works_loading = False
        self._work_cards = []

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(2000)
        self._poll_timer.timeout.connect(self._poll_tick)

        self._start_timer = QTimer(self)
        self._start_timer.setSingleShot(True)
        self._start_timer.timeout.connect(self._start_wait_expired)

        self._visible_thumb_timer = QTimer(self)
        self._visible_thumb_timer.setSingleShot(True)
        self._visible_thumb_timer.timeout.connect(self._load_visible_work_thumbs)

        self._build_ui()
        self._body_stack.setCurrentIndex(2)
        self._update_header()
        self._update_hero()
        self._update_run_button()

    # ------------------------------------------------------------------ UI 构建
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 22)
        root.setSpacing(14)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(12)

        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(5)
        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(10)

        self._title = QLabel("爬虫列表")
        self._title.setObjectName("crawlerTitle")
        self._title.setStyleSheet(
            f"font-size:24px; font-weight:700; color:{C['text']}; background:transparent;"
        )
        title_row.addWidget(self._title, 0, Qt.AlignVCenter)

        self._status_pill = QLabel("○ 读取中")
        self._status_pill.setObjectName("crawlerStatusPill")
        self._status_pill.setTextFormat(Qt.PlainText)
        self._status_pill.setAlignment(Qt.AlignCenter)
        self._status_pill.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        title_row.addWidget(self._status_pill, 0, Qt.AlignVCenter)
        title_row.addStretch(1)
        left.addLayout(title_row)

        self._subtitle = QLabel("完整作品抓取与 Eagle 同步状态。")
        self._subtitle.setObjectName("crawlerSubtitle")
        self._subtitle.setTextFormat(Qt.PlainText)
        self._subtitle.setStyleSheet(
            f"font-size:12px; color:{C['muted']}; background:transparent;"
        )
        left.addWidget(self._subtitle)
        header.addLayout(left, 1)

        self._refresh_btn = make_button(
            "刷新", "", "crawlerRefreshBtn", "重新读取爬虫任务与画师列表（只读 GET）"
        )
        self._refresh_btn.clicked.connect(self._manual_refresh)
        header.addWidget(self._refresh_btn, 0, Qt.AlignTop)
        self._run_btn = make_button(
            "开始抓取",
            "primary",
            "crawlerRunBtn",
            "按爬虫列表内画师的目标抓取完整作品",
        )
        self._run_btn.clicked.connect(self._start_crawl)
        header.addWidget(self._run_btn, 0, Qt.AlignTop)
        root.addLayout(header)

        self._notice = QLabel("")
        self._notice.setObjectName("crawlerNotice")
        self._notice.setTextFormat(Qt.PlainText)
        self._notice.setWordWrap(True)
        self._notice.hide()
        root.addWidget(self._notice)

        self._body_stack = QStackedWidget()
        self._body_stack.setObjectName("crawlerBodyStack")
        self._overview_page = self._build_overview_page()
        self._works_page = self._build_works_page()
        self._loading_page = self._build_loading_page()
        self._error_page = self._build_error_page()
        self._body_stack.addWidget(self._overview_page)
        self._body_stack.addWidget(self._works_page)
        self._body_stack.addWidget(self._loading_page)
        self._body_stack.addWidget(self._error_page)
        root.addWidget(self._body_stack, 1)

    def _build_loading_page(self):
        page = QWidget()
        page.setObjectName("crawlerLoadingPage")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        lay.addStretch(1)
        icon = QLabel("◌")
        icon.setAlignment(Qt.AlignHCenter)
        icon.setStyleSheet(
            f"font-size:36px; color:{C['dim']}; background:transparent;"
        )
        lay.addWidget(icon)
        title = QLabel("正在读取爬虫列表…")
        title.setObjectName("crawlerLoadingTitle")
        title.setAlignment(Qt.AlignHCenter)
        title.setStyleSheet(
            f"font-size:18px; font-weight:600; color:{C['text']}; background:transparent;"
        )
        lay.addWidget(title)
        sub = QLabel("正在连接本地服务，读取抓取状态、画师与完整作品概况。")
        sub.setObjectName("crawlerLoadingHint")
        sub.setAlignment(Qt.AlignHCenter)
        sub.setWordWrap(True)
        sub.setStyleSheet(
            f"font-size:12px; color:{C['muted']}; background:transparent;"
        )
        lay.addWidget(sub)
        lay.addStretch(2)
        return page

    def _build_error_page(self):
        page = QWidget()
        page.setObjectName("crawlerLoadErrorPage")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        lay.addStretch(1)
        title = QLabel("无法读取爬虫列表")
        title.setObjectName("crawlerLoadErrorTitle")
        title.setAlignment(Qt.AlignHCenter)
        title.setStyleSheet(
            f"font-size:18px; font-weight:600; color:{C['text']}; background:transparent;"
        )
        lay.addWidget(title)
        self._load_error_detail = QLabel("")
        self._load_error_detail.setObjectName("crawlerLoadErrorDetail")
        self._load_error_detail.setTextFormat(Qt.PlainText)
        self._load_error_detail.setWordWrap(True)
        self._load_error_detail.setAlignment(Qt.AlignHCenter)
        self._load_error_detail.setStyleSheet(
            f"font-size:12px; color:{C['red']}; background:transparent;"
        )
        lay.addWidget(self._load_error_detail)
        hint = QLabel("请确认应用服务已启动且本机接口可访问，然后重试。")
        hint.setAlignment(Qt.AlignHCenter)
        hint.setWordWrap(True)
        hint.setStyleSheet(
            f"font-size:11px; color:{C['muted']}; background:transparent;"
        )
        lay.addWidget(hint)
        row = QHBoxLayout()
        row.addStretch(1)
        retry = make_button("重新读取", "primary", "crawlerRetryBtn", "重新请求爬虫列表")
        retry.clicked.connect(self._manual_refresh)
        row.addWidget(retry)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addStretch(2)
        return page

    def _build_overview_page(self):
        page = QWidget()
        page.setObjectName("crawlerOverviewPage")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)

        # ---- 抓取任务 hero 卡
        hero = QFrame()
        hero.setObjectName("crawlerHero")
        hero.setProperty("role", "card")
        hero.setAttribute(Qt.WA_StyledBackground, True)
        hero_lay = QHBoxLayout(hero)
        hero_lay.setContentsMargins(20, 16, 20, 16)
        hero_lay.setSpacing(24)

        hero_left = QVBoxLayout()
        hero_left.setContentsMargins(0, 0, 0, 0)
        hero_left.setSpacing(5)
        hero_left.addWidget(_section_label("抓取任务", "crawlerHeroEyebrow"))
        self._hero_title = QLabel("抓取任务尚未开始")
        self._hero_title.setObjectName("crawlerHeroTitle")
        self._hero_title.setTextFormat(Qt.PlainText)
        self._hero_title.setWordWrap(True)
        self._hero_title.setStyleSheet(
            f"font-size:20px; font-weight:700; color:{C['text']}; background:transparent;"
        )
        hero_left.addWidget(self._hero_title)
        self._hero_detail = QLabel("")
        self._hero_detail.setObjectName("crawlerHeroDetail")
        self._hero_detail.setTextFormat(Qt.PlainText)
        self._hero_detail.setWordWrap(True)
        self._hero_detail.setStyleSheet(
            f"font-size:12px; color:{C['text2']}; background:transparent;"
        )
        hero_left.addWidget(self._hero_detail)
        self._hero_eagle_note = QLabel("○ Eagle 同步未触发")
        self._hero_eagle_note.setObjectName("crawlerEagleNote")
        self._hero_eagle_note.setTextFormat(Qt.PlainText)
        self._hero_eagle_note.setStyleSheet(
            f"font-size:11px; font-weight:600; color:{C['muted']}; background:transparent;"
        )
        hero_left.addWidget(self._hero_eagle_note)
        hero_lay.addLayout(hero_left, 1)

        self._progress_box = QWidget()
        self._progress_box.setObjectName("crawlerProgressBox")
        self._progress_box.setFixedWidth(260)
        self._progress_box.setStyleSheet("background:transparent;")
        prog_lay = QVBoxLayout(self._progress_box)
        prog_lay.setContentsMargins(0, 0, 0, 0)
        prog_lay.setSpacing(7)
        self._progress_summary = QLabel("0 / 0 件 · 0%")
        self._progress_summary.setObjectName("crawlerProgressSummary")
        self._progress_summary.setTextFormat(Qt.PlainText)
        self._progress_summary.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self._progress_summary.setStyleSheet(
            f"font-size:11px; font-weight:600; color:{C['text2']}; background:transparent;"
        )
        prog_lay.addWidget(self._progress_summary)
        self._progress_bar = QProgressBar()
        self._progress_bar.setObjectName("crawlerProgressBar")
        self._progress_bar.setFixedHeight(8)
        self._progress_bar.setTextVisible(False)
        self._progress_bar.setFormat("")
        self._progress_bar.setRange(0, 1)
        self._progress_bar.setValue(0)
        prog_lay.addWidget(self._progress_bar)
        self._progress_phase = QLabel("进度实时更新")
        self._progress_phase.setObjectName("crawlerProgressPhase")
        self._progress_phase.setTextFormat(Qt.PlainText)
        self._progress_phase.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self._progress_phase.setWordWrap(True)
        self._progress_phase.setStyleSheet(
            f"font-size:10px; color:{C['muted']}; background:transparent;"
        )
        prog_lay.addWidget(self._progress_phase)
        prog_lay.addStretch(1)
        self._progress_box.hide()
        hero_lay.addWidget(self._progress_box, 0, Qt.AlignVCenter)
        lay.addWidget(hero)

        # ---- 8 站平台计数 chips（只读汇总）
        self._platform_bar = QWidget()
        self._platform_bar.setObjectName("crawlerPlatformBar")
        self._platform_bar.setStyleSheet("background:transparent;")
        bar_lay = QHBoxLayout(self._platform_bar)
        bar_lay.setContentsMargins(4, 0, 4, 0)
        bar_lay.setSpacing(6)
        bar_lay.addWidget(_section_label("平台计数", "crawlerPlatformLabel"), 0, Qt.AlignVCenter)
        self._platform_chips_layout = QHBoxLayout()
        self._platform_chips_layout.setContentsMargins(0, 0, 0, 0)
        self._platform_chips_layout.setSpacing(6)
        bar_lay.addLayout(self._platform_chips_layout, 0)
        bar_lay.addStretch(1)
        lay.addWidget(self._platform_bar)

        # ---- 画师列表 / 空态
        self._overview_host = QWidget()
        self._overview_host.setObjectName("crawlerOverviewHost")
        self._overview_host.setStyleSheet("background:transparent;")
        host_lay = QVBoxLayout(self._overview_host)
        host_lay.setContentsMargins(0, 0, 0, 0)
        host_lay.setSpacing(10)

        self._artists_scroll = QScrollArea()
        self._artists_scroll.setObjectName("crawlerArtistsScroll")
        self._artists_scroll.setWidgetResizable(True)
        self._artists_scroll.setFrameShape(QFrame.NoFrame)
        self._artists_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._artists_scroll.setStyleSheet(
            "QScrollArea { background:transparent; border:none; }"
            "QScrollArea > QWidget > QWidget { background:transparent; }"
        )
        self._artists_scroll.viewport().setStyleSheet("background:transparent;")
        content = QWidget()
        content.setObjectName("crawlerArtistsContent")
        content.setStyleSheet("background:transparent;")
        self._artists_layout = QVBoxLayout(content)
        self._artists_layout.setContentsMargins(0, 0, 6, 6)
        self._artists_layout.setSpacing(12)
        self._artists_scroll.setWidget(content)
        host_lay.addWidget(self._artists_scroll, 1)

        self._empty_overview = QFrame()
        self._empty_overview.setObjectName("crawlerEmptyState")
        self._empty_overview.setProperty("role", "card")
        self._empty_overview.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        empty_lay = QVBoxLayout(self._empty_overview)
        empty_lay.setContentsMargins(32, 30, 32, 30)
        empty_lay.setSpacing(8)
        empty_icon = QLabel("◎")
        empty_icon.setAlignment(Qt.AlignHCenter)
        empty_icon.setStyleSheet(
            f"font-size:30px; color:{C['dim']}; background:transparent;"
        )
        empty_lay.addWidget(empty_icon)
        empty_title = QLabel("爬虫列表为空")
        empty_title.setObjectName("crawlerEmptyTitle")
        empty_title.setAlignment(Qt.AlignHCenter)
        empty_title.setStyleSheet(
            f"font-size:18px; font-weight:700; color:{C['text']}; background:transparent;"
        )
        empty_lay.addWidget(empty_title)
        empty_desc = QLabel(
            "还没有画师加入爬虫列表。请到画师档案的“爬虫目标”中设置至少一个非空目标；"
            "加入后即可在此开始抓取完整作品。"
        )
        empty_desc.setObjectName("crawlerEmptyHint")
        empty_desc.setTextFormat(Qt.PlainText)
        empty_desc.setAlignment(Qt.AlignHCenter)
        empty_desc.setWordWrap(True)
        empty_desc.setStyleSheet(
            f"font-size:12px; color:{C['muted']}; background:transparent;"
        )
        empty_lay.addWidget(empty_desc)
        empty_btn_row = QHBoxLayout()
        empty_btn_row.addStretch(1)
        self._go_artists_btn = make_button(
            "前往画师档案设置目标", "primary", "crawlerGoArtistsBtn", "打开画师档案页"
        )
        self._go_artists_btn.clicked.connect(self._go_artists)
        empty_btn_row.addWidget(self._go_artists_btn)
        empty_btn_row.addStretch(1)
        empty_lay.addLayout(empty_btn_row)
        self._empty_overview.hide()
        host_lay.addWidget(self._empty_overview, 0, Qt.AlignTop)

        lay.addWidget(self._overview_host, 1)
        return page

    def _build_works_page(self):
        page = QWidget()
        page.setObjectName("crawlerWorksPage")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        self._works_back_btn = make_button(
            "← 返回爬虫列表", "", "crawlerWorksBackBtn", "返回爬虫列表"
        )
        self._works_back_btn.clicked.connect(self._back_to_overview)
        head.addWidget(self._works_back_btn)
        head.addSpacing(4)
        self._works_title = QLabel("完整作品")
        self._works_title.setObjectName("crawlerWorksTitle")
        self._works_title.setTextFormat(Qt.PlainText)
        self._works_title.setStyleSheet(
            f"font-size:17px; font-weight:700; color:{C['text']}; background:transparent;"
        )
        head.addWidget(self._works_title, 0, Qt.AlignVCenter)
        self._works_count = QLabel("")
        self._works_count.setObjectName("crawlerWorksCount")
        self._works_count.setTextFormat(Qt.PlainText)
        self._works_count.setStyleSheet(
            f"font-size:11px; color:{C['muted']}; background:transparent;"
        )
        head.addWidget(self._works_count, 0, Qt.AlignVCenter)
        head.addStretch(1)
        hint = QLabel("点击作品查看大图")
        hint.setObjectName("crawlerWorksHint")
        hint.setStyleSheet(
            f"font-size:11px; color:{C['dim']}; background:transparent;"
        )
        head.addWidget(hint, 0, Qt.AlignVCenter)
        self._works_refresh_btn = make_button(
            "刷新作品", "", "crawlerWorksRefreshBtn", "重新读取当前画师的完整作品（只读 GET）"
        )
        self._works_refresh_btn.clicked.connect(self._refresh_works)
        head.addWidget(self._works_refresh_btn)
        lay.addLayout(head)

        self._works_stack = QStackedWidget()
        self._works_stack.setObjectName("crawlerWorksStack")

        self._works_scroll = QScrollArea()
        self._works_scroll.setObjectName("crawlerWorksScroll")
        self._works_scroll.setWidgetResizable(True)
        self._works_scroll.setFrameShape(QFrame.NoFrame)
        self._works_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._works_scroll.setStyleSheet(
            "QScrollArea { background:transparent; border:none; }"
            "QScrollArea > QWidget > QWidget { background:transparent; }"
        )
        self._works_scroll.viewport().setStyleSheet("background:transparent;")
        container = QWidget()
        container.setObjectName("crawlerWorksContainer")
        container.setStyleSheet("background:transparent;")
        self._works_flow = FlowLayout(container, margin=4, hspacing=12, vspacing=12)
        self._works_scroll.setWidget(container)
        self._works_scroll.verticalScrollBar().valueChanged.connect(self._on_works_scrolled)
        self._works_stack.addWidget(self._works_scroll)

        # 1. 加载中
        loading = QWidget()
        loading.setObjectName("crawlerWorksLoadingPage")
        loading_lay = QVBoxLayout(loading)
        loading_lay.addStretch(2)
        loading_title = QLabel("正在读取完整作品…")
        loading_title.setAlignment(Qt.AlignHCenter)
        loading_title.setStyleSheet(
            f"font-size:17px; font-weight:600; color:{C['text2']}; background:transparent;"
        )
        loading_lay.addWidget(loading_title)
        loading_sub = QLabel("只读请求当前画师的已落盘作品，请稍候。")
        loading_sub.setAlignment(Qt.AlignHCenter)
        loading_sub.setStyleSheet(
            f"font-size:11px; color:{C['muted']}; background:transparent;"
        )
        loading_lay.addWidget(loading_sub)
        loading_lay.addStretch(3)
        self._works_stack.addWidget(loading)

        # 2. 读取失败
        error = QWidget()
        error.setObjectName("crawlerWorksErrorPage")
        error_lay = QVBoxLayout(error)
        error_lay.addStretch(2)
        error_title = QLabel("读取完整作品失败")
        error_title.setAlignment(Qt.AlignHCenter)
        error_title.setStyleSheet(
            f"font-size:17px; font-weight:600; color:{C['text']}; background:transparent;"
        )
        error_lay.addWidget(error_title)
        self._works_error_label = QLabel("")
        self._works_error_label.setObjectName("crawlerWorksErrorDetail")
        self._works_error_label.setTextFormat(Qt.PlainText)
        self._works_error_label.setWordWrap(True)
        self._works_error_label.setAlignment(Qt.AlignHCenter)
        self._works_error_label.setStyleSheet(
            f"font-size:12px; color:{C['red']}; background:transparent;"
        )
        error_lay.addWidget(self._works_error_label)
        retry_row = QHBoxLayout()
        retry_row.addStretch(1)
        self._works_retry_btn = make_button(
            "重试读取", "primary", "crawlerWorksRetryBtn", "重新读取当前画师的完整作品"
        )
        self._works_retry_btn.clicked.connect(self._refresh_works)
        retry_row.addWidget(self._works_retry_btn)
        retry_row.addStretch(1)
        error_lay.addLayout(retry_row)
        error_lay.addStretch(3)
        self._works_stack.addWidget(error)

        # 3. 空态
        empty = QWidget()
        empty.setObjectName("crawlerWorksEmptyPage")
        empty_lay = QVBoxLayout(empty)
        empty_lay.addStretch(2)
        empty_title = QLabel("还没有可查看的完整作品")
        empty_title.setAlignment(Qt.AlignHCenter)
        empty_title.setStyleSheet(
            f"font-size:17px; font-weight:600; color:{C['text']}; background:transparent;"
        )
        empty_lay.addWidget(empty_title)
        empty_desc = QLabel(
            "这位画师已加入爬虫列表，但本地尚无完整作品。完成抓取后可在此查看；也可以点击右上角“刷新作品”。"
        )
        empty_desc.setAlignment(Qt.AlignHCenter)
        empty_desc.setWordWrap(True)
        empty_desc.setStyleSheet(
            f"font-size:12px; color:{C['muted']}; background:transparent;"
        )
        empty_lay.addWidget(empty_desc)
        empty_lay.addStretch(3)
        self._works_stack.addWidget(empty)

        self._works_stack.setCurrentIndex(self._WORKS_LOADING)
        lay.addWidget(self._works_stack, 1)
        return page

    # ------------------------------------------------------------------ 生命周期
    def on_show(self):
        self._page_visible = True
        self.refresh()

    def on_hide(self):
        self._page_visible = False
        self._poll_timer.stop()
        self._visible_thumb_timer.stop()
        self._start_timer.stop()
        self._run_requested = False

    def hideEvent(self, event):
        self.on_hide()
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        self._page_visible = True
        if self._start_timer.isActive() is False and self._data is not None and self._data.get("running"):
            if not self._poll_timer.isActive():
                self._poll_timer.start()

    def refresh(self):
        self._fetch_data(silent=self._data is not None, from_poll=False)

    # ------------------------------------------------------------------ 数据读取
    def _manual_refresh(self):
        if self._loading:
            return
        self._clear_notice()
        self._fetch_data(silent=False, from_poll=False)

    def _fetch_data(self, silent=False, from_poll=False):
        if self._loading:
            return
        self._loading = True
        if not silent and self._data is None:
            self._show_loading_page()
        self._update_header()
        self._update_run_button()
        api = getattr(self.shell, "api", None)
        if api is None or not hasattr(api, "crawler"):
            self._on_data_error(RuntimeError("API 客户端不可用"), from_poll)
            return

        def ok(data):
            self._on_data(data, from_poll=from_poll)

        def fail(exc):
            self._on_data_error(exc, from_poll=from_poll)

        try:
            self.shell.run_async(lambda: api.crawler(), ok, fail, owner=self)
        except Exception as exc:
            self._on_data_error(exc, from_poll=from_poll)

    def _poll_tick(self):
        if not self._page_visible or self._loading:
            return
        if not self._data or not self._data.get("running"):
            self._poll_timer.stop()
            return
        self._fetch_data(silent=True, from_poll=True)

    @staticmethod
    def _normalize_data(payload):
        if not isinstance(payload, dict):
            raise ValueError("爬虫接口返回了无法识别的数据格式")
        data = dict(payload)
        artists = data.get("artists")
        if not isinstance(artists, list):
            artists = []
        data["artists"] = [a for a in artists if isinstance(a, dict)]
        return data

    def _on_data(self, payload, from_poll=False):
        self._loading = False
        try:
            data = self._normalize_data(payload)
        except Exception as exc:
            self._on_data_error(exc, from_poll=from_poll)
            return

        was_first = self._data is None
        was_running = bool(self._data.get("running")) if isinstance(self._data, dict) else False
        self._consecutive_poll_errors = 0
        self._error = ""
        if self._notice_kind in ("poll", "fetch"):
            self._clear_notice()

        self._data = data
        self._loaded_at = time.time()
        running = bool(data.get("running"))
        if running and self._notice_kind == "action":
            self._clear_notice()
        artists = data["artists"]
        new_map = {}
        for artist in artists:
            aid = str(artist.get("id") or "")
            if aid:
                new_map[aid] = artist
        new_sigs = {aid: _artist_signature(a) for aid, a in new_map.items()}
        new_fp = _artists_fingerprint(artists)
        artists_changed = new_fp != self._artists_fp

        if artists_changed:
            # crawler_count/目标/更新时间变化时，旧的作品明细与来源计数缓存作废。
            for aid in list(self._counts_cache.keys()):
                if aid not in new_map or self._artist_sigs.get(aid) != new_sigs.get(aid):
                    self._counts_cache.pop(aid, None)
                    self._works_cache.pop(aid, None)
            self._artist_sigs = new_sigs
            self._artists_fp = new_fp
            self._artists_by_id = new_map

            if self._works_display_open and self._selected_id not in new_map:
                self._show_overview(clear_selection=True)
            self._rebuild_artists()
        else:
            # 画师集合没变，但按 id 刷新映射（同 id 的新 dict）。
            self._artists_by_id = new_map
            self._artist_sigs = new_sigs

        if running:
            self._run_requested = False
            self._run_requested_until = 0.0
            self._start_timer.stop()
            if not self._poll_timer.isActive():
                self._poll_timer.start()
        else:
            self._poll_timer.stop()
            if self._run_requested:
                if not self._start_timer.isActive():
                    self._start_timer.start(600)
            elif was_running:
                self._toast("抓取任务已完成，完整作品已写入本地。", "success")

        self._update_header()
        self._update_hero()
        self._update_run_button()
        if self._works_display_open:
            self._update_works_header()

        if was_first and not self._works_display_open:
            self._show_overview(clear_selection=False)
        elif self._body_stack.currentIndex() in (2, 3) and not self._works_display_open:
            self._show_overview(clear_selection=False)

        # 补读各画师完整作品明细，统计每站来源数量（有缓存时零网络请求）。
        self._request_all_counts()

    def _on_data_error(self, exc, from_poll=False):
        self._loading = False
        message = _error_text(exc)
        if from_poll and self._data is not None:
            self._consecutive_poll_errors += 1
            if self._consecutive_poll_errors >= 5:
                self._poll_timer.stop()
                self._set_notice(
                    f"状态刷新已连续失败 {self._consecutive_poll_errors} 次，自动轮询已暂停；"
                    "可点击右上角“刷新”重试。最近错误：" + message,
                    "warning",
                    kind="poll",
                )
            else:
                self._set_notice(
                    f"状态刷新失败（{self._consecutive_poll_errors}/5）：{message}", "warning", kind="poll"
                )
            self._update_header()
            self._update_hero()
            self._update_run_button()
            if self._run_requested and not self._data.get("running"):
                if not self._start_timer.isActive():
                    self._start_timer.start(600)
            return

        self._error = message or "读取爬虫列表失败"
        if self._data is None:
            self._show_error_page()
        else:
            self._set_notice(f"刷新失败：{_clip(self._error, 160)}", "error", kind="fetch")
        self._update_header()
        self._update_hero()
        self._update_run_button()

    # ------------------------------------------------------------------ 画师卡片与计数
    def _rebuild_artists(self):
        self._artists_generation += 1
        generation = self._artists_generation
        self._artist_cards = []
        # 清空旧卡片（延迟删除，避免在信号回调中销毁发送者）。
        while self._artists_layout.count():
            item = self._artists_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()

        artists = [a for a in self._artists_by_id.values()]
        # 按原列表顺序排列：_artists_by_id 保持插入顺序。
        for artist in artists:
            card = _ArtistCard(artist, self.shell)
            aid = card.artist_id
            card.open_btn.clicked.connect(
                lambda checked=False, artist_id=aid: self._open_artist_archive(artist_id)
            )
            card.works_btn.clicked.connect(
                lambda checked=False, artist_id=aid: self._view_works(artist_id)
            )
            self._artist_cards.append(card)
            self._artists_layout.addWidget(card)
        if self._artist_cards:
            self._artists_layout.addStretch(1)

        has_artists = bool(self._artist_cards)
        self._artists_scroll.setVisible(has_artists)
        self._empty_overview.setVisible(not has_artists)
        self._platform_bar.setVisible(has_artists)

        self._rebuild_platform_chips()
        if not has_artists:
            self._counts_cache.clear()
            self._works_cache.clear()
        if self._works_display_open:
            self._update_works_header()
        self._artists_ready_generation = generation

    def _request_all_counts(self):
        if not self._page_visible:
            return
        for card in list(self._artist_cards):
            self._load_artist_counts(card, self._artists_generation)

    def _load_artist_counts(self, card, generation):
        aid = card.artist_id
        if not aid:
            return
        if aid in self._counts_cache:
            card.set_counts(self._counts_cache[aid])
            cached = self._works_cache.get(aid)
            if cached:
                card.set_work_count(len(cached[0]))
            return
        card.set_counts_loading("读取来源计数…")

        def current():
            return (
                generation == self._artists_generation
                and aid in self._artists_by_id
                and card in self._artist_cards
            )

        def ok(detail, generation=generation, aid=aid, card=card):
            if not current():
                return
            works = detail.get("crawler_works") if isinstance(detail, dict) else None
            if not isinstance(works, list):
                works = []
            works = [w for w in works if isinstance(w, dict)]
            counts = _counts_from_works(works)
            self._counts_cache[aid] = counts
            self._works_cache[aid] = (works, time.time())
            card.set_counts(counts)
            card.set_work_count(len(works))

        def fail(exc, generation=generation, aid=aid, card=card):
            if not current():
                return
            card.set_counts_error(_error_text(exc))

        api = getattr(self.shell, "api", None)
        if api is None or not hasattr(api, "artist"):
            fail(RuntimeError("API 客户端不可用"))
            return
        try:
            self.shell.run_async(lambda a=aid: api.artist(a), ok, fail, owner=card)
        except Exception as exc:
            fail(exc)

    def _rebuild_platform_chips(self):
        while self._platform_chips_layout.count():
            item = self._platform_chips_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        data = self._data if isinstance(self._data, dict) else {}
        counts = data.get("counts") if isinstance(data.get("counts"), dict) else {}
        for key in CRAWLER_PLATFORMS:
            value = _int(counts.get(key), 0)
            active = value > 0
            chip = make_chip(
                f"{_platform_label(key)} {fmt_count(value)}",
                color=C["accent_hover"] if active else C["dim"],
                bg=C["accent_soft"] if active else "transparent",
                object_name=f"crawlerSourceChip_{key}",
            )
            chip.setTextFormat(Qt.PlainText)
            chip.setToolTip(f"{_platform_label(key)} · 已落盘完整作品 {fmt_count(value)} 件")
            self._platform_chips_layout.addWidget(chip, 0, Qt.AlignVCenter)

    # ------------------------------------------------------------------ 顶部状态与 hero
    def _update_header(self):
        data = self._data
        loading = self._loading
        if data is None:
            state = "loading" if (loading or not self._error) else "error"
        elif data.get("running"):
            state = "running"
        elif data.get("last_error"):
            state = "failed"
        else:
            state = "idle"

        styles = {
            "loading": ("读取中", C["muted"], C["card_hover"]),
            "error": ("读取失败", C["red"], C["red_soft"]),
            "running": ("抓取中", C["gold"], C["gold_soft"]),
            "failed": ("上次失败", C["red"], C["red_soft"]),
            "idle": ("空闲", C["green"], C["green_soft"]),
        }
        label, fg, bg = styles[state]
        dot = {"loading": "◌", "error": "●", "running": "●", "failed": "●", "idle": "●"}[state]
        self._status_pill.setText(f"{dot} {label}")
        self._status_pill.setStyleSheet(
            f"background:{bg}; color:{fg}; border-radius:11px; padding:4px 10px;"
            f" font-size:11px; font-weight:600; min-height:14px;"
        )

        eagle_state = "Eagle 同步未触发"
        if data is not None and isinstance(data.get("eagle"), dict):
            eagle = data["eagle"]
            if eagle.get("running"):
                eagle_state = "Eagle 同步中"
            elif eagle.get("triggered"):
                eagle_state = "Eagle 同步已触发"
        artists = len(self._artists_by_id) if data is not None else 0
        works = 0
        if data is not None:
            counts = data.get("counts") if isinstance(data.get("counts"), dict) else {}
            works = _int(counts.get("works"), 0)
            if not counts and works == 0:
                works = sum(
                    _int(a.get("crawler_count"), _int(a.get("works_count"), 0))
                    for a in self._artists_by_id.values()
                )
        if data is None:
            if self._loading:
                sub = "正在读取爬虫任务与画师列表…"
            elif self._error:
                sub = "爬虫列表读取失败；请确认本地服务可用后重试。"
            else:
                sub = "完整作品抓取与 Eagle 同步状态。"
        else:
            sub = (
                f"共 {artists} 位画师 · {fmt_count(works)} 件完整作品"
                f"    {eagle_state}"
            )
        self._subtitle.setText(sub)
        self._refresh_btn.setEnabled(not loading)
        self._refresh_btn.setText("刷新中…" if loading else "刷新")

    def _update_hero(self):
        data = self._data
        eagle = data.get("eagle") if isinstance(data, dict) and isinstance(data.get("eagle"), dict) else {}
        eagle_note = "○ Eagle 同步未触发"
        eagle_color = C["muted"]
        eagle_tip = ""
        if eagle:
            msg = _clip(eagle.get("message") or "", 120)
            if eagle.get("running"):
                eagle_note = "● Eagle 同步中"
                eagle_color = C["gold"]
                eagle_tip = msg or "Eagle 正在同步完整作品"
            elif eagle.get("triggered"):
                eagle_note = "● Eagle 同步已触发"
                eagle_color = C["accent_hover"]
                eagle_tip = msg or "抓取完成后已触发 Eagle 同步"
            else:
                eagle_tip = msg or "本次任务尚未触发 Eagle 同步"
        self._hero_eagle_note.setText(eagle_note)
        self._hero_eagle_note.setToolTip(eagle_tip)
        self._hero_eagle_note.setStyleSheet(
            f"font-size:11px; font-weight:600; color:{eagle_color}; background:transparent;"
        )

        current = data.get("current") if isinstance(data, dict) and isinstance(data.get("current"), dict) else {}
        running = bool(data and data.get("running"))
        failed = bool(data and data.get("last_error"))

        if data is None:
            if self._loading:
                title = "正在读取爬虫状态…"
                detail = "正在连接本地服务，读取爬虫任务与完整作品概况。"
            elif self._error:
                title = "无法读取爬虫状态"
                detail = _clip(self._error, 160)
            else:
                title = "抓取任务尚未开始"
                detail = "点击“刷新”读取爬虫任务状态。"
        elif running:
            artist_name = _clip(
                current.get("artist_name")
                or current.get("artist")
                or (
                    f"画师 {current.get('artist_id')}"
                    if current.get("artist_id")
                    else ""
                )
                or "当前画师",
                24,
            )
            title = f"正在抓取「{artist_name}」"
            msg = _clip(current.get("message") or "", 110)
            phase = _phase_label(current.get("phase"))
            if msg and phase and phase not in msg:
                detail = f"{phase} · {msg}"
            elif msg:
                detail = msg
            elif phase:
                detail = f"{phase}，正在处理完整作品。"
            else:
                detail = "任务已开始，正在准备抓取完整作品。"
        elif self._run_requested:
            title = "正在启动抓取任务…"
            detail = "已向本地服务提交抓取请求，正在等待任务进入抓取状态。"
        elif failed:
            title = "上次抓取未完成"
            detail = "错误：" + _clip(data.get("last_error"), 150)
        else:
            finished = data.get("finished_at")
            if finished:
                title = "上次抓取已完成"
                detail = (
                    f"完成时间：{_clip(finished, 40)}。完整作品已写入本地；"
                    "可继续抓取，或查看下方画师列表。"
                )
            else:
                title = "抓取任务尚未开始"
                detail = "点击“开始抓取”，按爬虫列表内画师的目标抓取完整作品。"
        self._hero_title.setText(title)
        self._hero_detail.setText(detail)
        self._hero_title.setToolTip(title)
        self._hero_detail.setToolTip(detail)

        if running:
            self._progress_box.show()
            total = max(0, _int(current.get("total"), 0))
            done_raw = max(0, _int(current.get("done"), 0))
            if total > 0:
                done = min(done_raw, total)
                pct = int(round(done * 100.0 / total))
                self._progress_summary.setText(
                    f"{fmt_count(done)} / {fmt_count(total)} 件 · {pct}%"
                )
                self._progress_bar.setRange(0, total)
                self._progress_bar.setValue(done)
            else:
                self._progress_summary.setText("正在准备任务…")
                self._progress_bar.setRange(0, 0)
            self._progress_phase.setText(
                _phase_label(current.get("phase")) or "进度实时更新"
            )
        else:
            self._progress_box.hide()

    def _update_run_button(self):
        data = self._data
        artists_count = len(self._artists_by_id) if data is not None else 0
        running = bool(data and data.get("running"))
        eagle_running = bool(
            data
            and isinstance(data.get("eagle"), dict)
            and data["eagle"].get("running")
        )
        if self._run_requested:
            can = False
            text = "正在启动…"
            tip = "已提交抓取请求，等待任务开始。"
        elif running:
            can = False
            text = "抓取中…"
            tip = "抓取任务正在进行中，完成后可再次启动。"
        elif data is None or self._error:
            can = False
            text = "开始抓取"
            tip = "请先成功读取爬虫列表。"
        elif artists_count == 0:
            can = False
            text = "开始抓取"
            tip = "爬虫列表为空，请先把画师加入爬虫列表。"
        elif eagle_running:
            can = False
            text = "开始抓取"
            tip = "Eagle 同步进行中，完成后再开始抓取。"
        else:
            can = True
            text = "开始抓取"
            tip = "按爬虫列表内画师的目标抓取完整作品；完成后自动同步 Eagle。"
        self._run_btn.setText(text)
        self._run_btn.setEnabled(can)
        self._run_btn.setToolTip(tip)

    def _set_notice(self, text, level="error", kind="action"):
        if not text:
            self._clear_notice()
            return
        self._notice_text = text
        self._notice_kind = kind
        if level == "warning":
            fg, bg = C["gold"], C["gold_soft"]
        elif level == "info":
            fg, bg = C["accent_hover"], C["accent_soft"]
        else:
            fg, bg = C["red"], C["red_soft"]
        self._notice.setStyleSheet(
            f"background:{bg}; color:{fg}; border-radius:8px; padding:8px 12px;"
            " font-size:11px; font-weight:600;"
        )
        self._notice.setText(text)
        self._notice.setToolTip(text)
        self._notice.show()

    def _clear_notice(self):
        self._notice_text = ""
        self._notice_kind = ""
        self._notice.hide()
        self._notice.setText("")

    def _show_loading_page(self):
        self._body_stack.setCurrentIndex(2)

    def _show_error_page(self):
        self._load_error_detail.setText(self._error or "读取爬虫列表失败")
        self._body_stack.setCurrentIndex(3)

    def _show_overview(self, clear_selection=True):
        if clear_selection:
            self._works_token += 1
            self._selected_id = None
            self._works_items = []
            self._clear_works_cards()
        self._works_display_open = False
        self._works_loading = False
        self._visible_thumb_timer.stop()
        self._body_stack.setCurrentIndex(0)
        self._update_hero()
        self._update_run_button()

    def _go_artists(self):
        goto = getattr(self.shell, "goto", None)
        if callable(goto):
            try:
                goto("artists")
            except Exception as exc:
                self._toast(f"无法打开画师档案：{_error_text(exc)}", "error")

    # ------------------------------------------------------------------ 开始抓取（唯一写路径）
    def _start_crawl(self):
        if self._run_requested or not self._run_btn.isEnabled():
            return
        api = getattr(self.shell, "api", None)
        if api is None:
            self._set_notice("启动抓取失败：API 客户端不可用。", "error", kind="action")
            return
        # 先清除上一轮的错误提示，避免 409/网络错误残留看不清。
        if self._notice_kind in ("action", "fetch", "poll"):
            self._clear_notice()
        self._run_requested = True
        self._run_requested_until = time.monotonic() + 8.0
        self._run_btn.setEnabled(False)
        self._run_btn.setText("正在启动…")
        self._update_hero()
        self._start_timer.start(600)

        def ok(payload):
            if not self._run_requested:
                return
            started = bool(payload.get("started")) if isinstance(payload, dict) else True
            if not started:
                self._run_requested = False
                self._start_timer.stop()
                message = (
                    (payload.get("message") if isinstance(payload, dict) else "")
                    or "服务未启动抓取任务"
                )
                self._set_notice(f"启动抓取失败：{_clip(message, 140)}", "error", kind="action")
                self._toast("启动抓取失败", "error")
                self._update_hero()
                self._update_run_button()
                return
            message = ""
            if isinstance(payload, dict):
                message = payload.get("message") or ""
            self._set_notice(
                "已提交抓取请求。"
                + (f" {_clip(message, 100)}" if message else "正在等待任务进入抓取状态…"),
                "info",
                kind="action",
            )
            self._update_hero()
            # 不等待 2s 的常规定时器，600ms 后立刻读一次 running/current。
            self._start_timer.start(600)

        def fail(exc):
            if not self._run_requested:
                return
            self._run_requested = False
            self._run_requested_until = 0.0
            self._start_timer.stop()
            message = _error_text(exc)
            self._set_notice(f"启动抓取失败：{message}", "error", kind="action")
            self._toast("启动抓取失败", "error")
            self._update_hero()
            self._update_run_button()

        def send():
            # 真实 ApiClient 没有 start_crawler；POST /api/crawler/run {} 即抓全部爬虫列表。
            # 同时保留对只读测试 fake 的 start_crawler 兼容。
            starter = getattr(api, "start_crawler", None)
            if callable(starter):
                return starter()
            post = getattr(api, "post", None)
            if callable(post):
                return post("/api/crawler/run", {}, timeout=20)
            raise RuntimeError("API 客户端不支持 POST 请求")

        try:
            self.shell.run_async(send, ok, fail, owner=self)
        except Exception as exc:
            fail(exc)

    def _start_wait_expired(self):
        if not self._run_requested:
            return
        if self._data is not None and self._data.get("running"):
            self._run_requested = False
            self._run_requested_until = 0.0
            self._update_hero()
            self._update_run_button()
            if not self._poll_timer.isActive():
                self._poll_timer.start()
            return
        if time.monotonic() >= self._run_requested_until:
            self._run_requested = False
            self._run_requested_until = 0.0
            self._set_notice(
                "已收到抓取请求，但任务尚未进入抓取状态；请稍后点击“刷新”查看最新状态。",
                "warning",
                kind="action",
            )
            self._update_hero()
            self._update_run_button()
            return
        # POST 已返回 202，但 running 可能稍后才翻转：每 600ms 轻量 GET 一次并复核。
        if not self._page_visible:
            return
        if not self._loading:
            self._fetch_data(silent=True, from_poll=True)
        elif not self._start_timer.isActive():
            self._start_timer.start(600)

    # ------------------------------------------------------------------ 作品查看
    def _artist_work_total(self, artist):
        if not isinstance(artist, dict):
            return 0
        counts = _explicit_counts(artist)
        if counts is not None and counts:
            return sum(counts.values())
        cached = self._works_cache.get(str(artist.get("id") or ""))
        if cached:
            return len(cached[0])
        return _int(artist.get("crawler_count"), _int(artist.get("works_count"), 0))

    def _card_for(self, artist_id):
        for card in self._artist_cards:
            if card.artist_id == artist_id:
                return card
        return None

    def _update_works_header(self, count_override=None):
        artist = self._artists_by_id.get(self._selected_id) if self._selected_id else None
        if artist is None:
            return
        name = str(
            artist.get("name") or artist.get("display_name") or self._selected_id or "画师"
        ).strip()
        title = f"{_clip(name, 24)} · 完整作品"
        self._works_title.setText(title)
        self._works_title.setToolTip(title)
        if count_override is not None:
            total = _int(count_override, 0)
        else:
            total = self._artist_work_total(artist)
        self._works_count.setText(f"共 {fmt_count(total)} 件完整作品")

    def _view_works(self, artist_id):
        artist = self._artists_by_id.get(str(artist_id or ""))
        if artist is None:
            return
        self._selected_id = str(artist_id)
        self._works_display_open = True
        self._body_stack.setCurrentIndex(1)
        self._update_works_header()
        cached = self._works_cache.get(self._selected_id)
        if cached:
            self._works_loading = False
            self._works_error = ""
            self._populate_works(cached[0])
        else:
            self._refresh_works()

    def _back_to_overview(self):
        self._show_overview(clear_selection=True)
        self._update_header()
        # 返回列表时若爬虫仍在运行，恢复轮询。
        if self._page_visible and self._data and self._data.get("running"):
            if not self._poll_timer.isActive():
                self._poll_timer.start()

    def _refresh_works(self):
        aid = self._selected_id
        if not aid:
            return
        self._works_token += 1
        token = self._works_token
        self._works_loading = True
        self._works_error = ""
        self._works_items = []
        self._clear_works_cards()
        self._works_stack.setCurrentIndex(self._WORKS_LOADING)
        self._update_works_header()

        api = getattr(self.shell, "api", None)
        if api is None or not hasattr(api, "artist"):
            self._works_loading = False
            self._works_error = "API 客户端不可用"
            self._works_error_label.setText(self._works_error)
            self._works_stack.setCurrentIndex(self._WORKS_ERROR)
            return

        def current():
            return (
                token == self._works_token
                and self._works_display_open
                and self._selected_id == aid
            )

        def ok(detail, token=token, aid=aid):
            if not current():
                return
            self._works_loading = False
            works = detail.get("crawler_works") if isinstance(detail, dict) else None
            if not isinstance(works, list):
                works = []
            works = [w for w in works if isinstance(w, dict)]
            now = time.time()
            self._works_cache[aid] = (works, now)
            counts = _counts_from_works(works)
            self._counts_cache[aid] = counts
            card = self._card_for(aid)
            if card is not None:
                card.set_counts(counts)
                card.set_work_count(len(works))
            self._populate_works(works)

        def fail(exc, token=token, aid=aid):
            if not current():
                return
            self._works_loading = False
            self._works_error = _error_text(exc)
            self._works_error_label.setText(self._works_error)
            self._works_error_label.setToolTip(self._works_error)
            self._works_stack.setCurrentIndex(self._WORKS_ERROR)
            self._works_count.setText("读取失败")

        try:
            self.shell.run_async(lambda a=aid: api.artist(a), ok, fail, owner=self)
        except Exception as exc:
            fail(exc)

    def _clear_works_cards(self):
        self._visible_thumb_timer.stop()
        for card in self._work_cards:
            try:
                card.hide()
                card.setParent(None)
                card.deleteLater()
            except RuntimeError:
                pass
        self._work_cards = []
        while self._works_flow.count():
            item = self._works_flow.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                try:
                    widget.hide()
                    widget.setParent(None)
                    widget.deleteLater()
                except RuntimeError:
                    pass

    def _populate_works(self, works):
        self._clear_works_cards()
        self._works_items = list(works)
        self._works_scroll.verticalScrollBar().setValue(0)
        images = getattr(self.shell, "images", None)
        for index, work in enumerate(works):
            card = _WorkCard(work, index, images=images)
            card.clicked.connect(self._open_work_at)
            self._work_cards.append(card)
            self._works_flow.addWidget(card)
        self._update_works_header(count_override=len(works))
        if not works:
            self._works_stack.setCurrentIndex(self._WORKS_EMPTY)
            return
        self._works_stack.setCurrentIndex(self._WORKS_READY)
        # 布局在下一轮事件循环才得到几何；稍后按可见范围分批加载缩略图。
        self._visible_thumb_timer.start(70)

    def _on_works_scrolled(self, value=0):
        if not self._works_display_open or not self._page_visible:
            return
        if self._works_stack.currentIndex() != self._WORKS_READY:
            return
        if any(not card.thumb_requested for card in self._work_cards):
            self._visible_thumb_timer.start(35)

    def _load_visible_work_thumbs(self):
        if not self._works_display_open or not self._page_visible:
            return
        if self._works_stack.currentIndex() != self._WORKS_READY:
            return
        cards = self._work_cards
        if not cards:
            return
        try:
            self._works_flow.activate()
        except Exception:
            pass
        vbar = self._works_scroll.verticalScrollBar()
        top = vbar.value() - 160
        bottom = vbar.value() + max(1, self._works_scroll.viewport().height()) + 240
        loaded = 0
        remaining = False
        for card in cards:
            if card.thumb_requested:
                continue
            try:
                geo = card.geometry()
                y0, y1 = geo.top(), geo.bottom()
            except RuntimeError:
                continue
            if y1 >= top and y0 <= bottom:
                if loaded >= 8:
                    remaining = True
                    break
                card.ensure_thumb_loaded()
                loaded += 1
        if loaded == 0:
            # 首轮布局尚未完成时兜底：先加载前几件，避免整页空白缩略图。
            unrequested = [c for c in cards if not c.thumb_requested]
            if unrequested:
                for card in unrequested[:4]:
                    card.ensure_thumb_loaded()
                    loaded += 1
                remaining = True
        if loaded > 0 and remaining:
            self._visible_thumb_timer.start(25)

    def _open_work_at(self, index):
        try:
            idx = int(index)
        except (TypeError, ValueError):
            return
        if idx < 0 or idx >= len(self._works_items):
            return
        items = []
        for i, work in enumerate(self._works_items):
            item = dict(work)
            if not item.get("id"):
                item["id"] = str(
                    item.get("key") or item.get("work_id") or f"work_{i}"
                )
            if "image" in item and item.get("image"):
                # 查看器按本地 image 加载；无需在此检查磁盘，失败由查看器提示。
                pass
            items.append(item)
        opener = getattr(self.shell, "open_viewer", None)
        if not callable(opener):
            self._toast("查看器暂不可用。", "error")
            return
        try:
            opener(items, idx)
        except Exception as exc:
            self._toast(f"无法打开查看器：{_error_text(exc)}", "error")

    def _open_artist_archive(self, artist_id):
        show = getattr(self.shell, "show_artist", None)
        if not callable(show):
            self._toast("画师档案暂不可用。", "error")
            return
        artist = self._artists_by_id.get(str(artist_id or ""))
        try:
            try:
                show(artist_id, artist)
            except TypeError:
                show(artist_id)
        except Exception as exc:
            self._toast(f"无法打开画师档案：{_error_text(exc)}", "error")

    def _toast(self, message, level="info"):
        toast = getattr(self.shell, "toast", None)
        if not callable(toast):
            return
        try:
            toast(message, level)
        except Exception:
            try:
                toast(message)
            except Exception:
                pass


def _explicit_counts(artist):
    """后端若未来提供 crawler_source_counts 等字段，则直接采用（兼容扩展）。"""
    if not isinstance(artist, dict):
        return None
    for key in ("crawler_source_counts", "crawler_platform_counts", "source_counts"):
        raw = artist.get(key)
        if isinstance(raw, dict):
            out = {}
            for name, value in raw.items():
                skey = _source_key(name)
                count = _int(value, 0)
                if skey and count > 0:
                    out[skey] = out.get(skey, 0) + count
            if out:
                return out
    return None
