"""关注列表行控件（Qt 原生界面）。

本模块只负责「一条关注记录」的展示与交互信号，以及关注数据的字段归一化：
- 真实接口字段见 ``app/following.py`` / ``docs/following-extension-spec.md``：
  ``id/name/handle/avatar/avatar_url/platform/platform_label/bio/in_archive/
  artist_id/preview_count/preview_error/preview_supported/preview_note/
  collected_at/updated_at/source_page/owners``。
- 兼容网页端旧约定字段（``archived`` / ``brief`` / ``label`` 等），保证
  接口轻微演进时页面仍可渲染。

头像策略（性能）：每页最多 40 行，行内头像通过 ``ImageStore.pixmap`` 懒加载，
本地头像先用 ``ImageStore.placeholder``，远程头像或加载失败时用首字母渐变头像。
"""
from __future__ import annotations

from typing import Any

from PyQt5.QtCore import QRect, QRectF, QSize, Qt, pyqtSignal
from PyQt5.QtGui import (
    QBrush, QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPen, QPixmap,
)
from PyQt5.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from ..images import circle_pixmap
from ..theme import C
from .common import make_button


PLATFORM_ORDER = ["pixiv", "twitter", "bilibili", "xiaohongshu", "weibo", "artstation", "mihuashi"]
PLATFORM_LABELS = {
    "pixiv": "Pixiv",
    "twitter": "Twitter/X",
    "bilibili": "Bilibili",
    "xiaohongshu": "小红书",
    "weibo": "微博",
    "artstation": "ArtStation",
    "mihuashi": "米画师",
}
PLATFORM_STYLES = {
    "pixiv": {"color": "#8fbfff", "bg": "#1c2c44", "border": "#2d4568"},
    "twitter": {"color": "#e6e8ec", "bg": "#2a2e35", "border": "#3a404a"},
    "bilibili": {"color": "#ff9fba", "bg": "#3a2630", "border": "#563542"},
    "xiaohongshu": {"color": "#ff9aa3", "bg": "#3a2529", "border": "#57343a"},
    "weibo": {"color": "#ffb27a", "bg": "#3a2d22", "border": "#57402c"},
    "artstation": {"color": "#86d0ff", "bg": "#1f303d", "border": "#2e4c61"},
    "mihuashi": {"color": "#f0c27a", "bg": "#382f20", "border": "#56472b"},
}
DEFAULT_PLATFORM_STYLE = {"color": "#c7cbd3", "bg": "#2a2e35", "border": "#3a404a"}
XHS_NOTE = "小红书不自动抓取作品，封面使用采集到的头像。"
AVATAR_SIZE = 46


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------
def _text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _compact(value: Any) -> str:
    """压缩换行/连续空白，供单行展示使用。"""
    return " ".join(_text(value).split())


def _bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return default


def _int(value: Any, default: int | None = 0) -> int | None:
    if value is None or isinstance(value, bool):
        return default
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def platform_style(key: str) -> dict:
    return PLATFORM_STYLES.get(key, DEFAULT_PLATFORM_STYLE)


def fmt_time(raw: Any, seconds: bool = False) -> str:
    """把 ``YYYY-MM-DD HH:MM[:SS]`` 压成易读时间；无法识别时原样返回。"""
    text = _text(raw)
    if not text:
        return ""
    text = text.replace("T", " ")
    if len(text) >= 16 and text[4] == "-" and text[7] == "-":
        return text[:19] if seconds else text[:16]
    return text


def short_source(raw: Any) -> str:
    """来源 URL 去掉协议与 www.，显示成紧凑的站点路径。"""
    text = _text(raw)
    if not text:
        return ""
    for prefix in ("https://", "http://"):
        if text.startswith(prefix):
            text = text[len(prefix):]
            break
    if text.startswith("www."):
        text = text[4:]
    return text.rstrip("/")


# ---------------------------------------------------------------------------
# 字段归一化
# ---------------------------------------------------------------------------
def normalize_entry(raw: Any) -> dict:
    """将一条关注记录归一化为页面内部使用的稳定结构。"""
    if not isinstance(raw, dict):
        raw = {}
    cid = _text(raw.get("id") or raw.get("entry_id") or raw.get("cid"))
    platform = _text(raw.get("platform") or raw.get("source")).lower()

    archived_raw = raw.get("in_archive")
    if archived_raw is None:
        archived_raw = raw.get("archived")
    if archived_raw is None:
        archived = bool(_text(raw.get("artist_id")) and _text(raw.get("artist_id")) == cid)
    else:
        archived = _bool(archived_raw)

    artist_id = _text(raw.get("artist_id") or raw.get("artistId"))
    if not artist_id and archived:
        artist_id = cid

    name = _compact(
        raw.get("name") or raw.get("artist_name") or raw.get("handle") or raw.get("user_id") or cid
    ) or "未命名画师"
    handle = _text(raw.get("handle") or raw.get("username") or raw.get("screen_name"))
    bio = _compact(raw.get("bio") or raw.get("brief") or raw.get("description") or raw.get("intro") or "")

    avatar = _text(raw.get("avatar"))
    avatar_url = _text(raw.get("avatar_url"))
    if avatar.startswith(("http://", "https://")):
        if not avatar_url:
            avatar_url = avatar
        avatar = ""
    # 个别旧数据可能把远程头像放在 avatar 字段
    if not avatar_url and avatar.startswith("//"):
        avatar_url = "https:" + avatar
        avatar = ""

    platform_label = _text(
        raw.get("platform_label") or raw.get("label") or raw.get("platform_name")
    ) or PLATFORM_LABELS.get(platform, platform or "未知平台")

    xhs = platform == "xiaohongshu"
    ps_raw = raw.get("preview_supported")
    supported = (not xhs) if ps_raw is None else (_bool(ps_raw) and not xhs)
    preview_note = _text(raw.get("preview_note")) or (XHS_NOTE if xhs else "")
    if xhs:
        supported = False
        if not preview_note:
            preview_note = XHS_NOTE

    pc_raw = raw.get("preview_count")
    if pc_raw is None:
        for alias in ("preview_total", "previews_count", "preview_num"):
            if alias in raw:
                pc_raw = raw.get(alias)
                break
    if pc_raw is None:
        previews = raw.get("previews") or raw.get("preview_works") or []
        preview_count = len(previews) if isinstance(previews, (list, tuple)) else 0
    else:
        preview_count = max(0, _int(pc_raw, 0) or 0)

    preview_error = _compact(raw.get("preview_error") or raw.get("preview_error_message") or "")
    source_page = _text(
        raw.get("source_page") or raw.get("source_url") or raw.get("page_url") or raw.get("source")
    )
    if source_page.startswith(("pixiv", "twitter", "x.com")) and "://" not in source_page:
        source_page = ""
    owners_raw = raw.get("owners")
    if isinstance(owners_raw, (list, tuple)):
        owners = [_text(item) for item in owners_raw if _text(item)]
    else:
        owners = [_text(owners_raw)] if _text(owners_raw) else []

    collected_at = _text(raw.get("collected_at") or raw.get("collect_time") or raw.get("created_at"))
    updated_at = _text(raw.get("updated_at"))
    imported_at = _text(raw.get("imported_at"))
    last_preview_update = _text(raw.get("last_preview_update") or raw.get("preview_updated_at"))
    profile_url = _text(raw.get("profile_url") or raw.get("homepage") or raw.get("url"))
    user_id = _text(raw.get("user_id"))

    return {
        "id": cid,
        "platform": platform,
        "platform_label": platform_label,
        "user_id": user_id,
        "handle": handle,
        "name": name,
        "profile_url": profile_url,
        "avatar": avatar,
        "avatar_url": avatar_url,
        "bio": bio,
        "collected_at": collected_at,
        "updated_at": updated_at,
        "source_page": source_page,
        "in_archive": archived,
        "archived": archived,
        "artist_id": artist_id,
        "artist_name": _text(raw.get("artist_name")),
        "preview_count": preview_count,
        "has_preview": preview_count > 0,
        "preview_supported": supported,
        "preview_note": preview_note,
        "preview_error": preview_error,
        "last_preview_update": last_preview_update,
        "imported_at": imported_at,
        "owners": owners,
        "raw": raw,
    }


def _computed_counts(entries: list[dict]) -> dict:
    counts: dict[str, dict[str, int]] = {}
    for entry in entries:
        key = entry["platform"] or "_"
        slot = counts.setdefault(key, {"count": 0, "new_count": 0, "failed_count": 0})
        slot["count"] += 1
        if not entry["in_archive"]:
            slot["new_count"] += 1
        if entry["preview_error"]:
            slot["failed_count"] += 1
    return counts


def normalize_following(raw: Any) -> dict:
    """归一化 ``GET /api/following`` 的返回结构。"""
    if not isinstance(raw, dict):
        raw = {}
    raw_entries = raw.get("entries")
    if not isinstance(raw_entries, (list, tuple)):
        raw_entries = []
    entries: list[dict] = []
    seen: set[str] = set()
    for item in raw_entries:
        entry = normalize_entry(item)
        cid = entry["id"]
        if not cid or cid in seen:
            continue
        seen.add(cid)
        entries.append(entry)

    computed = _computed_counts(entries)
    sum_count = len(entries)
    sum_new = sum(1 for e in entries if not e["in_archive"])
    sum_archived = sum(1 for e in entries if e["in_archive"])
    sum_failed = sum(1 for e in entries if e["preview_error"])

    def pick(*keys: str) -> int | None:
        for key in keys:
            if key in raw and raw.get(key) is not None and not isinstance(raw.get(key), bool):
                value = _int(raw.get(key), None)
                if value is not None:
                    return value
        return None

    total = pick("total")
    if total is None:
        total = sum_count
    new_count = pick("new_count", "unarchived_count")
    if new_count is None:
        new_count = sum_new
    archived_count = pick("archived_count", "in_archive_count")
    if archived_count is None:
        archived_count = sum_archived
    failed_count = pick("failed_count", "preview_failed_count")
    if failed_count is None:
        failed_count = sum_failed

    # 平台：保留接口顺序，只展示实际有数据的平台（页面层决定是否隐藏 0 计数）。
    platforms: list[dict] = []
    raw_platforms = raw.get("platforms")
    if isinstance(raw_platforms, dict):
        raw_platforms = [
            dict(value, key=key) for key, value in raw_platforms.items() if isinstance(value, dict)
        ]
    if not isinstance(raw_platforms, (list, tuple)):
        raw_platforms = []
    seen_platforms: set[str] = set()

    for item in raw_platforms:
        if not isinstance(item, dict):
            continue
        key = _text(item.get("key") or item.get("platform")).lower()
        if not key or key in seen_platforms:
            continue
        seen_platforms.add(key)
        stat = computed.get(key, {"count": 0, "new_count": 0, "failed_count": 0})
        raw_count = _int(item.get("count"), 0) or 0
        # 以实际条目数为准，接口计数只作兜底，避免「tab 有数字但点进去为空」。
        count = stat["count"] if stat["count"] > 0 else max(0, raw_count)
        xhs = key == "xiaohongshu"
        ps = item.get("preview_supported")
        supported = (not xhs) if ps is None else (_bool(ps) and not xhs)
        note = _text(item.get("preview_note")) or (XHS_NOTE if xhs else "")
        platforms.append({
            "key": key,
            "label": _text(item.get("label") or item.get("name")) or PLATFORM_LABELS.get(key, key),
            "count": count,
            "new_count": stat["new_count"] if stat["count"] else max(0, _int(item.get("new_count"), 0) or 0),
            "failed_count": stat["failed_count"] if stat["count"] else max(0, _int(item.get("failed_count"), 0) or 0),
            "preview_supported": supported,
            "preview_note": note,
        })

    # 接口未列出但实际出现的平台（兼容精简 mock）按规范顺序补充。
    extra_keys = [k for k in PLATFORM_ORDER if k in computed and k not in seen_platforms]
    extra_keys += [k for k in computed if k not in seen_platforms and k not in PLATFORM_ORDER]
    for key in extra_keys:
        stat = computed.get(key, {"count": 0, "new_count": 0, "failed_count": 0})
        xhs = key == "xiaohongshu"
        platforms.append({
            "key": key,
            "label": PLATFORM_LABELS.get(key, key or "未知平台"),
            "count": stat["count"],
            "new_count": stat["new_count"],
            "failed_count": stat["failed_count"],
            "preview_supported": not xhs,
            "preview_note": XHS_NOTE if xhs else "",
        })

    return {
        "entries": entries,
        "total": max(0, total),
        "new_count": max(0, new_count),
        "archived_count": max(0, archived_count),
        "failed_count": max(0, failed_count),
        "archived": max(0, archived_count),
        "platforms": platforms,
        "updated_at": _text(raw.get("updated_at")),
        "raw": raw,
    }


# ---------------------------------------------------------------------------
# 首字母头像（远程头像未加载/失败时的兜底）
# ---------------------------------------------------------------------------
_AVATAR_TONES = [
    ("#3b5b86", "#20344f"),
    ("#5b4a8a", "#2d2547"),
    ("#3d6b60", "#1f3a34"),
    ("#80603c", "#3d2c1b"),
    ("#7c435c", "#3b202c"),
    ("#356078", "#1c3442"),
    ("#5f6048", "#2e2e22"),
]


def _px_font(px: int, weight: int = QFont.Normal, family: str = "Microsoft YaHei UI") -> QFont:
    font = QFont(family)
    font.setPixelSize(max(8, int(px)))
    font.setWeight(weight)
    return font


def initial_avatar_pixmap(name: str, size: int = AVATAR_SIZE) -> QPixmap:
    """按名字生成稳定的渐变首字母圆形头像。"""
    size = max(8, int(size))
    text = _compact(name) or "?"
    initial = text[0].upper() if text else "?"
    seed = sum(ord(ch) for ch in (name or "")) % len(_AVATAR_TONES)
    top, bottom = _AVATAR_TONES[seed]
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.TextAntialiasing, True)
    rect = QRectF(0.5, 0.5, size - 1.0, size - 1.0)
    gradient = QLinearGradient(0, 0, size, size)
    gradient.setColorAt(0.0, QColor(top))
    gradient.setColorAt(1.0, QColor(bottom))
    painter.setPen(Qt.NoPen)
    painter.setBrush(QBrush(gradient))
    painter.drawEllipse(rect)
    painter.setPen(QPen(QColor(255, 255, 255, 34), 1.0))
    painter.setBrush(Qt.NoBrush)
    painter.drawEllipse(rect.adjusted(1.0, 1.0, -1.0, -1.0))
    painter.setFont(_px_font(round(size * 0.42), QFont.DemiBold))
    painter.setPen(QColor(255, 255, 255, 238))
    painter.drawText(pm.rect(), Qt.AlignCenter, initial)
    painter.end()
    return pm


# ---------------------------------------------------------------------------
# 省略标签：宽度变化时实时用 … 截断（QLabel 本身不会自动省略）
# ---------------------------------------------------------------------------
class ElidedLabel(QLabel):
    """单行省略文本，完整内容放 tooltip；不参与撑宽父布局。"""

    def __init__(self, text: str = "", color: str = C["text2"], size_px: int = 12,
                 weight: int = QFont.Normal, parent: QWidget | None = None,
                 tooltip: str | None = None):
        super().__init__(parent)
        self._full = str(text or "")
        self._color = QColor(color)
        self._mode = Qt.ElideRight
        self.setFont(_px_font(size_px, weight))
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        fm = QFontMetrics(self.font())
        self.setFixedHeight(fm.height() + 2)
        self.setToolTip(self._full if tooltip is None else tooltip)
        self.setTextInteractionFlags(Qt.NoTextInteraction)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, False)

    def full_text(self) -> str:
        return self._full

    def setText(self, text: str) -> None:  # noqa: N802 - Qt API
        self._full = str(text or "")
        self.setToolTip(self._full)
        self.update()

    def set_tooltip_text(self, tip: str) -> None:
        self.setToolTip(str(tip or ""))

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(0, self.height())

    def sizeHint(self) -> QSize:  # noqa: N802
        fm = QFontMetrics(self.font())
        return QSize(min(fm.horizontalAdvance(self._full), 640), fm.height() + 2)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.TextAntialiasing, True)
        painter.setFont(self.font())
        painter.setPen(self._color)
        fm = QFontMetrics(self.font())
        text = fm.elidedText(self._full, self._mode, max(0, self.width()))
        painter.drawText(self.rect(), int(Qt.AlignVCenter | Qt.AlignLeft), text)
        painter.end()


def _chip(text: str, color: str, bg: str, border: str = "transparent") -> QLabel:
    lab = QLabel(str(text))
    lab.setObjectName("fgChip")
    lab.setStyleSheet(
        f"background:{bg}; color:{color}; border:1px solid {border};"
        "border-radius:6px; padding:1px 7px; font-size:11px; font-weight:500;"
    )
    lab.setAlignment(Qt.AlignCenter)
    lab.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
    lab.setFixedHeight(20)
    return lab


class FollowingRow(QFrame):
    """关注列表的一行（仅在分页内按需创建，每页最多 40 个实例）。"""

    action = pyqtSignal(str, str)  # (entry_id, action_name)

    def __init__(self, entry: dict, images, parent: QWidget | None = None,
                 avatar_size: int = AVATAR_SIZE):
        super().__init__(parent)
        self.entry = entry
        self.entry_id = str(entry.get("id") or "")
        self.images = images
        self._avatar_size = int(avatar_size or AVATAR_SIZE)
        self._busy_kind: str | None = None
        self._locked = False
        self._avatar_loaded = False

        self.setObjectName("followingRow")
        self.setProperty("entryId", self.entry_id)
        self.setProperty("row", "true")
        self.setFrameShape(QFrame.NoFrame)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setAccessibleName(self.entry.get("name") or "关注记录")

        self._build_ui()
        self._apply_button_states()
        self._load_avatar()

    # -- 构建 ----------------------------------------------------------------
    def _build_ui(self) -> None:
        e = self.entry
        outer = QHBoxLayout(self)
        outer.setContentsMargins(14, 11, 12, 11)
        outer.setSpacing(12)

        # 头像
        self.avatar_label = QLabel(self)
        self.avatar_label.setObjectName("followingAvatar")
        self.avatar_label.setFixedSize(self._avatar_size, self._avatar_size)
        self.avatar_label.setAlignment(Qt.AlignCenter)
        self.avatar_label.setStyleSheet("background:transparent;")
        outer.addWidget(self.avatar_label, 0, Qt.AlignVCenter)

        # 文本信息
        info = QVBoxLayout()
        info.setContentsMargins(0, 0, 0, 0)
        info.setSpacing(2)

        line1 = QHBoxLayout()
        line1.setContentsMargins(0, 0, 0, 0)
        line1.setSpacing(6)
        self.name_label = ElidedLabel(
            e.get("name") or "未命名画师", color=C["text"], size_px=14,
            weight=QFont.DemiBold, parent=self,
        )
        self.name_label.setObjectName("followingName")
        line1.addWidget(self.name_label, 1)

        handle = str(e.get("handle") or "").strip()
        if handle:
            self.handle_label = ElidedLabel(
                "@" + handle.lstrip("@"), color=C["muted"], size_px=11, parent=self,
            )
            self.handle_label.setObjectName("followingHandle")
            self.handle_label.setMaximumWidth(150)
            line1.addWidget(self.handle_label, 0)

        style = platform_style(e.get("platform") or "")
        self.platform_badge = _chip(
            e.get("platform_label") or e.get("platform") or "未知平台",
            style["color"], style["bg"], style["border"],
        )
        self.platform_badge.setObjectName("followingPlatformBadge")
        self.platform_badge.setProperty("platform", e.get("platform") or "")
        line1.addWidget(self.platform_badge, 0, Qt.AlignVCenter)

        archived = bool(e.get("in_archive"))
        if archived:
            self.state_badge = _chip("已入档", "#8fe0bb", "#1d332b", "#2b5442")
        else:
            self.state_badge = _chip("未入档", "#ffd28a", "#3a2f1c", "#5b4a28")
        self.state_badge.setObjectName("followingStateBadge")
        line1.addWidget(self.state_badge, 0, Qt.AlignVCenter)

        error = str(e.get("preview_error") or "")
        if error:
            self.failed_badge = _chip("抓取失败", "#ffb3b3", "#3a2225", "#5a3237")
            self.failed_badge.setObjectName("followingFailedBadge")
            line1.addWidget(self.failed_badge, 0, Qt.AlignVCenter)
        else:
            self.failed_badge = None

        supported = bool(e.get("preview_supported"))
        count = int(e.get("preview_count") or 0)
        if not supported:
            preview_text = "仅头像"
            preview_style = ("#f0c27a", "#332a1c", "#514225")
        elif count > 0:
            preview_text = f"预览 {count}"
            preview_style = ("#9bd7ff", "#1c2f40", "#2d4b63")
        elif error:
            preview_text = "预览 0"
            preview_style = (C["muted"], C["surface2"], "transparent")
        elif archived:
            preview_text = "暂无预览"
            preview_style = (C["muted"], C["surface2"], "transparent")
        else:
            preview_text = "未更新预览"
            preview_style = (C["dim"], C["surface2"], "transparent")
        self.preview_badge = _chip(preview_text, preview_style[0], preview_style[1], preview_style[2])
        self.preview_badge.setObjectName("followingPreviewBadge")
        line1.addWidget(self.preview_badge, 0, Qt.AlignVCenter)
        info.addLayout(line1)

        # 简介
        bio = str(e.get("bio") or "")
        self.bio_label = ElidedLabel(
            bio if bio else "暂无简介",
            color=C["text2"] if bio else C["dim"], size_px=12, parent=self,
            tooltip=bio,
        )
        self.bio_label.setObjectName("followingBio")
        info.addWidget(self.bio_label)

        # 来源 / 采集时间 / 预览更新时间
        meta_parts: list[str] = []
        source = short_source(e.get("source_page"))
        if source:
            meta_parts.append("来源 " + source)
        elif e.get("owners"):
            meta_parts.append("来自关注 " + "、".join(str(x) for x in e.get("owners")[:2]))
        collected = fmt_time(e.get("collected_at") or e.get("updated_at"))
        if collected:
            meta_parts.append("采集 " + collected)
        preview_at = fmt_time(e.get("last_preview_update"))
        if preview_at and supported and not error:
            meta_parts.append("预览更新 " + preview_at)
        meta_text = "  ·  ".join(meta_parts) if meta_parts else "来源信息暂缺"
        self.meta_label = ElidedLabel(meta_text, color=C["muted"], size_px=11, parent=self)
        self.meta_label.setObjectName("followingMeta")
        info.addWidget(self.meta_label)

        # 失败原因 / XHS 说明（行内完整展示，tooltip 保留全文）
        self.error_label = None
        self.note_label = None
        if error:
            self.error_label = ElidedLabel(error, color="#f19a9a", size_px=11, parent=self)
            self.error_label.setObjectName("followingRowError")
            info.addWidget(self.error_label)
        elif not supported and e.get("preview_note"):
            self.note_label = ElidedLabel(
                "仅使用头像作封面，不支持自动更新预览；仍可加入档案。",
                color="#d8b877", size_px=11, parent=self,
                tooltip=str(e.get("preview_note") or ""),
            )
            self.note_label.setObjectName("followingXhsNote")
            info.addWidget(self.note_label)

        outer.addLayout(info, 1)

        # 操作按钮
        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(6)
        self.join_btn = make_button("加入档案", role="gold", object_name="followingJoinBtn",
                                    tip="仅保存头像与基本资料到画师档案，不抓取作品")
        self.refresh_btn = make_button("更新预览图", role="primary", object_name="followingRefreshBtn",
                                       tip="未入档会先自动建档，再抓取最新作品预览")
        self.open_btn = make_button("打开档案", object_name="followingOpenBtn", tip="打开画师档案详情")
        self.remove_btn = make_button("移除记录", role="ghost", object_name="followingRemoveBtn",
                                      tip="从关注列表移除该记录（不删除画师档案与预览图）")
        self._row_buttons = [self.join_btn, self.refresh_btn, self.open_btn, self.remove_btn]
        for btn in self._row_buttons:
            btn.setProperty("rowbtn", "true")
            btn.setFixedHeight(30)
            btn.setAutoDefault(False)
            btn.setFocusPolicy(Qt.TabFocus)
            actions.addWidget(btn)
        self._bind_actions(actions)
        action_host = QWidget(self)
        action_host.setObjectName("followingRowActions")
        action_host.setLayout(actions)
        action_host.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        outer.addWidget(action_host, 0, Qt.AlignVCenter)
        self._action_host = action_host

    def _bind_actions(self, layout: QHBoxLayout) -> None:
        # 只在布局上挂接，避免重复父对象；按钮 parent 由 addWidget 决定
        self.join_btn.clicked.connect(lambda _=False: self._emit("import"))
        self.refresh_btn.clicked.connect(lambda _=False: self._emit(
            "retry" if self.entry.get("preview_error") else "refresh"
        ))
        self.open_btn.clicked.connect(lambda _=False: self._emit("open"))
        self.remove_btn.clicked.connect(lambda _=False: self._emit("remove"))

    def _emit(self, action: str) -> None:
        if self._locked or self._busy_kind is not None:
            return
        self.action.emit(self.entry_id, action)

    # -- 头像 ----------------------------------------------------------------
    def _load_avatar(self) -> None:
        e = self.entry
        size = self._avatar_size
        name = str(e.get("name") or "?")
        local_ref = str(e.get("avatar") or "")
        remote_ref = str(e.get("avatar_url") or "")
        ref = local_ref or remote_ref
        if not ref or self.images is None:
            self.avatar_label.setPixmap(initial_avatar_pixmap(name, size))
            self._avatar_loaded = False
            return
        # 本地引用先用占位图（通常几十毫秒内回调）；远程引用立即显示首字母，避免长时间空头像。
        if local_ref and not local_ref.startswith(("http://", "https://")):
            try:
                self.avatar_label.setPixmap(self.images.placeholder(size, size, "avatar"))
            except Exception:
                self.avatar_label.setPixmap(initial_avatar_pixmap(name, size))
        else:
            self.avatar_label.setPixmap(initial_avatar_pixmap(name, size))
        try:
            self.images.pixmap(ref, size, size, callback=self._on_avatar_loaded,
                               owner=self.avatar_label)
        except Exception:
            if not self._avatar_loaded:
                self.avatar_label.setPixmap(initial_avatar_pixmap(name, size))

    def _on_avatar_loaded(self, pm) -> None:
        try:
            if pm is not None and not pm.isNull():
                self.avatar_label.setPixmap(circle_pixmap(pm, self._avatar_size))
                self._avatar_loaded = True
            elif not self._avatar_loaded:
                self.avatar_label.setPixmap(initial_avatar_pixmap(
                    str(self.entry.get("name") or "?"), self._avatar_size
                ))
        except Exception:
            pass

    # -- 状态切换 ------------------------------------------------------------
    def set_state(self, busy_kind: str | None = None, locked: bool = False) -> None:
        """更新本行的忙碌/禁用状态（不重建整行、不丢焦点）。"""
        if busy_kind != self._busy_kind or bool(locked) != self._locked:
            self._busy_kind = busy_kind
            self._locked = bool(locked)
            self._apply_button_states()

    def _apply_button_states(self) -> None:
        e = self.entry
        busy = self._busy_kind
        locked = self._locked
        idle = (not locked) and busy is None
        name = str(e.get("name") or "")

        # 加入档案：仅未入档显示
        if not e.get("in_archive"):
            self.join_btn.setVisible(True)
            self.join_btn.setText("加入中…" if busy == "import" else "加入档案")
            self.join_btn.setEnabled(idle)
            self.join_btn.setAccessibleName(("正在加入 " if busy == "import" else "加入档案 ") + name)
        else:
            self.join_btn.setVisible(False)

        # 更新预览 / 重试抓取 / XHS 禁用
        supported = bool(e.get("preview_supported"))
        self.refresh_btn.setVisible(True)
        if not supported:
            self.refresh_btn.setText("不支持预览")
            self.refresh_btn.setEnabled(False)
            self.refresh_btn.setToolTip(
                (str(e.get("preview_note") or XHS_NOTE)) + " 仍可先「加入档案」；想展示作品请改用爬虫或手动添加。"
            )
        else:
            if busy in ("refresh", "retry"):
                text = "更新中…" if busy == "refresh" else "重试中…"
            else:
                text = "重试抓取" if e.get("preview_error") else "更新预览图"
            self.refresh_btn.setText(text)
            self.refresh_btn.setEnabled(idle)
            if e.get("preview_error"):
                tip = "上次抓取失败，点击重试；未入档会先自动建档，失败会保留原有预览。"
            elif not e.get("in_archive"):
                tip = ("更新预览图与信息：单行更新会先自动加入档案，再抓取最新作品预览；"
                       "每批最多 4 位顺序执行，失败保留原有预览。")
            else:
                tip = "更新预览图：每批最多 4 位顺序执行；未入档会先自动建档，失败保留原有预览。"
            note = str(e.get("preview_note") or "")
            self.refresh_btn.setToolTip(tip + ((" " + note) if note else ""))
            self.refresh_btn.setAccessibleName(
                (("重试抓取 " if e.get("preview_error") else "更新预览图 ") + name)
            )

        # 打开档案：仅已入档显示
        if e.get("in_archive") and e.get("artist_id"):
            self.open_btn.setVisible(True)
            self.open_btn.setText("打开档案")
            self.open_btn.setEnabled(idle)
            self.open_btn.setAccessibleName("打开档案 " + name)
        else:
            self.open_btn.setVisible(False)

        # 移除记录：总是显示；忙碌中给出反馈
        self.remove_btn.setVisible(True)
        self.remove_btn.setText("移除中…" if busy == "remove" else "移除记录")
        self.remove_btn.setEnabled(idle)
        self.remove_btn.setAccessibleName(("正在移除 " if busy == "remove" else "移除记录 ") + name)
        self.remove_btn.setToolTip("从关注列表移除该记录（不删除画师档案与预览图）")

    # -- 测试/调试辅助 -------------------------------------------------------
    def button(self, name: str) -> QPushButton | None:
        return {
            "import": self.join_btn,
            "join": self.join_btn,
            "refresh": self.refresh_btn,
            "open": self.open_btn,
            "remove": self.remove_btn,
        }.get(name)


__all__ = [
    "FollowingRow", "ElidedLabel", "normalize_entry", "normalize_following",
    "initial_avatar_pixmap", "platform_style", "fmt_time", "short_source",
    "PLATFORM_LABELS", "PLATFORM_ORDER", "XHS_NOTE", "AVATAR_SIZE",
]
