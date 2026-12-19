"""画师详情弹窗的底层小部件与纯函数。

只被 ``qt_app.widgets.artist_dialog`` 使用：
- AsyncThumb：带占位图/圆角/圆形头像的异步图片标签（复用 ImageStore）。
- ElidedLabel：单行省略标题（宽度自适应，完整文本放 tooltip）。
- ArrowComboBox：带 ▾ 指示的深色下拉框。
- 爬虫目标规范化/URL 构造：与 app/server.py 的校验规则保持一致。
"""
from __future__ import annotations

import re
import urllib.parse

from PyQt5.QtCore import QSize, Qt
from PyQt5.QtGui import QColor, QPainter, QPalette, QPen
from PyQt5.QtWidgets import QComboBox, QLabel, QSizePolicy

from ..images import circle_pixmap, rounded_pixmap
from ..theme import C

# -- 展示常量 ----------------------------------------------------------------
MAIN_TAG_LABELS = {
    "插画师": "画师",
    "穿搭": "穿搭",
    "Coser": "Coser",
    "游戏/资讯": "游戏/资讯",
    "未分类": "未分类",
}

CRAWLER_PLATFORMS = (
    "pixiv", "twitter", "gelbooru", "artstation",
    "bilibili", "mihuashi", "weibo", "xiaohongshu",
)

PLATFORM_LABELS = {
    "pixiv": "Pixiv",
    "twitter": "Twitter/X",
    "gelbooru": "Gelbooru",
    "artstation": "ArtStation",
    "bilibili": "Bilibili",
    "mihuashi": "米画师",
    "weibo": "微博",
    "xiaohongshu": "小红书",
}

SOURCE_LABELS = {
    "pixiv": "Pixiv",
    "twitter": "Twitter",
    "gelbooru": "Gelbooru",
    "artstation": "ArtStation",
    "bilibili": "Bilibili",
    "mihuashi": "米画师",
    "weibo": "微博",
    "xiaohongshu": "小红书",
}

TARGET_PLACEHOLDERS = {
    "pixiv": "用户 ID（如 22334948）或主页链接",
    "twitter": "用户名（@handle）或 x.com 链接",
    "gelbooru": "标签组合，如 artist:name",
    "artstation": "用户名（如 wlop）或主页链接",
    "bilibili": "UID 或 space.bilibili.com 空间链接",
    "mihuashi": "画师 ID（纯数字）或主页链接",
    "weibo": "UID 或 weibo.com/u/<uid>",
    "xiaohongshu": "完整笔记/主页链接（须含 xsec_token）",
}

TARGET_HINTS = {
    "pixiv": "填写纯数字用户 ID，或主页链接 https://www.pixiv.net/users/<id>（仅 pixiv.net 域名）。",
    "twitter": "填写用户名（@handle），或粘贴 x.com/<handle> / twitter.com/<handle> 的主页链接；不支持 /i/user/… 等非主页链接。",
    "artstation": "填写 ArtStation 用户名（如 wlop）或主页链接 https://www.artstation.com/<用户名>。",
    "bilibili": "填写 Bilibili UID（纯数字）或空间链接 https://space.bilibili.com/<uid>。",
    "mihuashi": "填写米画师画师 ID（纯数字）或主页链接 https://www.mihuashi.com/profiles/<id>。",
    "weibo": "填写微博 UID（纯数字）或主页链接 https://weibo.com/u/<uid>。",
    "xiaohongshu": "需要带 xsec_token 的完整小红书链接（/explore/<id>、/discovery/item/<id> 或 /user/profile/<id>?xsec_token=...）。",
}

TWITTER_RESERVED = {
    "i", "home", "search", "explore", "intent", "share", "login", "signup",
    "settings", "notifications", "messages", "hashtag", "compose", "account",
    "tos", "privacy", "logout", "download", "following", "followers",
}


def main_tag_label(value) -> str:
    raw = str(value or "").strip()
    if not raw:
        return "未分类"
    return MAIN_TAG_LABELS.get(raw, raw)


def platform_label(value) -> str:
    raw = str(value or "").strip()
    return PLATFORM_LABELS.get(raw.lower(), raw or "未知平台")


def source_label(value) -> str:
    raw = str(value or "").strip()
    return SOURCE_LABELS.get(raw.lower(), raw.upper() if raw else "")


def short_date(value) -> str:
    """把 '2026-12-08 01:28:00' / '2026/12/08' 等显示成 '2026-12-08'。"""
    raw = str(value or "").strip()
    if not raw:
        return ""
    m = re.match(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", raw)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    return raw[:10]


# -- 爬虫目标规范化（与 app/server.py 的 _target_value 系列保持一致） ----------
def _raw_text(text) -> str:
    return str(text or "").strip()


def _pixiv_value(raw: str) -> str:
    if not raw:
        return ""
    if re.fullmatch(r"\d{1,20}", raw):
        return raw
    candidate = raw if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", raw) else "https://" + raw
    try:
        parsed = urllib.parse.urlsplit(candidate)
    except ValueError:
        return ""
    if parsed.scheme.casefold() not in ("http", "https"):
        return ""
    host = (parsed.hostname or "").casefold()
    if host != "pixiv.net" and not host.endswith(".pixiv.net"):
        return ""
    m = re.fullmatch(r"/(?:[A-Za-z]{2}/)?users/(\d{1,20})(?:/.*)?", parsed.path)
    return m.group(1) if m else ""


def _twitter_value(raw: str) -> str:
    if not raw:
        return ""
    if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", raw) or "/" in raw:
        candidate = raw if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", raw) else "https://" + raw
        try:
            parsed = urllib.parse.urlsplit(candidate)
        except ValueError:
            return ""
        if parsed.scheme.casefold() not in ("http", "https"):
            return ""
        host = (parsed.hostname or "").casefold()
        if not (
            host == "x.com" or host.endswith(".x.com")
            or host == "twitter.com" or host.endswith(".twitter.com")
        ):
            return ""
        segments = [item for item in parsed.path.split("/") if item]
        if not segments:
            return ""
        first = urllib.parse.unquote(segments[0]).lstrip("@")
        # /i/user/<id>、/home、/intent 等不是用户主页；无解析能力，拒绝而不是误当 handle。
        if not first or first.casefold() in TWITTER_RESERVED:
            return ""
        handle = first
    else:
        handle = raw.lstrip("@").strip()
    if not re.fullmatch(r"[A-Za-z0-9_]{1,30}", handle):
        return ""
    if handle.casefold() in TWITTER_RESERVED:
        return ""
    return handle


def _gelbooru_value(raw: str) -> str:
    if not raw:
        return ""
    value = raw
    if re.match(r"^https?://", raw, re.I) or "gelbooru.com" in raw.casefold():
        try:
            parsed = urllib.parse.urlsplit(raw if re.match(r"^https?://", raw, re.I) else "https://" + raw)
            query = urllib.parse.parse_qs(parsed.query, keep_blank_values=False)
        except ValueError:
            return ""
        tags = query.get("tags") or query.get("tag") or []
        value = " ".join(str(item) for item in tags).strip()
    if value.lower().startswith("tags="):
        value = value[5:]
    value = re.sub(r"\s+", " ", value).strip()
    if not value or len(value) > 200:
        return ""
    return value


def _artstation_value(raw: str) -> str:
    if not raw:
        return ""
    if re.match(r"^https?://", raw, re.I) or "artstation.com" in raw.casefold():
        try:
            parsed = urllib.parse.urlsplit(raw if re.match(r"^https?://", raw, re.I) else "https://" + raw)
        except ValueError:
            return ""
        host = (parsed.hostname or "").casefold()
        if host != "artstation.com" and not host.endswith(".artstation.com"):
            return ""
        segments = [urllib.parse.unquote(item) for item in parsed.path.split("/") if item]
        if segments and segments[0].casefold() in ("users", "user", "artists", "artist"):
            segments = segments[1:]
        if not segments:
            return ""
        value = segments[0]
        if value.casefold() in {
            "artwork", "artworks", "projects", "project", "search", "collections",
            "marketplace", "about", "jobs", "learning", "blog", "contests",
            "challenges", "print", "prints", "followers", "following", "likes",
        }:
            return ""
    else:
        value = raw.lstrip("@").strip()
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,39}", value):
        return ""
    return value


def _bilibili_value(raw: str) -> str:
    if not raw:
        return ""
    if re.fullmatch(r"\d{1,20}", raw):
        return raw if int(raw) > 0 else ""
    is_url = bool(re.match(r"^https?://", raw, re.I) or "bilibili.com" in raw.casefold() or "b23.tv" in raw.casefold())
    if not is_url:
        return ""
    try:
        parsed = urllib.parse.urlsplit(raw if re.match(r"^https?://", raw, re.I) else "https://" + raw)
    except ValueError:
        return ""
    host = (parsed.hostname or "").casefold()
    if host == "b23.tv" or host.endswith(".b23.tv"):
        return ""
    if host != "bilibili.com" and not host.endswith(".bilibili.com"):
        return ""
    segments = [item for item in parsed.path.split("/") if item]
    if host == "space.bilibili.com":
        candidate = segments[0] if segments else ""
    elif len(segments) >= 2 and segments[0].casefold() == "space":
        candidate = segments[1]
    else:
        candidate = ""
    if not re.fullmatch(r"\d{1,20}", candidate or "") or int(candidate) <= 0:
        return ""
    return candidate


def _mihuashi_value(raw: str) -> str:
    if not raw:
        return ""
    if re.fullmatch(r"\d{1,20}", raw):
        return raw if int(raw) > 0 else ""
    is_url = bool(re.match(r"^https?://", raw, re.I) or "mihuashi.com" in raw.casefold())
    if not is_url:
        return ""
    try:
        parsed = urllib.parse.urlsplit(raw if re.match(r"^https?://", raw, re.I) else "https://" + raw)
    except ValueError:
        return ""
    host = (parsed.hostname or "").casefold()
    if host != "mihuashi.com" and not host.endswith(".mihuashi.com"):
        return ""
    segments = [item for item in parsed.path.split("/") if item]
    if len(segments) >= 2 and segments[0].casefold() in ("profiles", "users") and re.fullmatch(r"\d{1,20}", segments[1]):
        if int(segments[1]) > 0:
            return segments[1]
    return ""


def _weibo_value(raw: str) -> str:
    if not raw:
        return ""
    if re.fullmatch(r"\d{1,20}", raw):
        return raw if int(raw) > 0 else ""
    is_url = bool(re.match(r"^https?://", raw, re.I) or "weibo.com" in raw.casefold() or "weibo.cn" in raw.casefold())
    if not is_url:
        return ""
    try:
        parsed = urllib.parse.urlsplit(raw if re.match(r"^https?://", raw, re.I) else "https://" + raw)
    except ValueError:
        return ""
    host = (parsed.hostname or "").casefold()
    if not (host == "weibo.com" or host.endswith(".weibo.com") or host == "weibo.cn" or host.endswith(".weibo.cn")):
        return ""
    segments = [item for item in parsed.path.split("/") if item]
    candidate = ""
    if segments:
        first = segments[0].casefold()
        if first in ("u", "profile") and len(segments) >= 2:
            candidate = segments[1]
        elif first.isdigit():
            candidate = segments[0]
    if not re.fullmatch(r"\d{1,20}", candidate or "") or int(candidate) <= 0:
        return ""
    return candidate


def _xiaohongshu_value(raw: str) -> str:
    if not raw:
        return ""
    is_url = bool(re.match(r"^https?://", raw, re.I) or "xiaohongshu.com" in raw.casefold() or "xhslink.com" in raw.casefold())
    if not is_url:
        return ""
    normalized = raw if re.match(r"^https?://", raw, re.I) else "https://" + raw
    try:
        parsed = urllib.parse.urlsplit(normalized)
    except ValueError:
        return ""
    host = (parsed.hostname or "").casefold()
    if host == "xhslink.com" or host.endswith(".xhslink.com"):
        if not parsed.path.strip("/"):
            return ""
        return normalized
    if host != "xiaohongshu.com" and not host.endswith(".xiaohongshu.com"):
        return ""
    m = re.match(
        r"^/(?:(?:explore|discovery/item)/([0-9a-fA-F]{10,40})|user/profile/([0-9a-fA-F]{8,40}))/?$",
        parsed.path,
    )
    if not m:
        return ""
    query = urllib.parse.parse_qs(parsed.query, keep_blank_values=False)
    token = str((query.get("xsec_token") or [""])[0]).strip()
    if not token:
        return ""
    return normalized


_PARSERS = {
    "pixiv": _pixiv_value,
    "twitter": _twitter_value,
    "gelbooru": _gelbooru_value,
    "artstation": _artstation_value,
    "bilibili": _bilibili_value,
    "mihuashi": _mihuashi_value,
    "weibo": _weibo_value,
    "xiaohongshu": _xiaohongshu_value,
}


def normalize_target(platform: str, text) -> str:
    """把用户输入归一化成后端保存的干净值；格式不对返回空串。"""
    parser = _PARSERS.get(platform)
    raw = _raw_text(text)
    if parser is None or not raw:
        return ""
    try:
        return parser(raw)
    except Exception:
        return ""


def target_error(platform: str, text) -> str:
    """返回中文错误；合法或为空返回空串。"""
    raw = _raw_text(text)
    if not raw:
        return ""
    if normalize_target(platform, raw):
        return ""
    hint = TARGET_HINTS.get(platform)
    if hint:
        return "%s 目标格式不正确：%s" % (platform_label(platform), hint)
    return "%s 目标格式不正确：%s" % (platform_label(platform), raw[:50])


def target_url(platform: str, value) -> str:
    """把规范化后的目标值拼成可访问的主页/列表 URL。"""
    v = _raw_text(value)
    if not v:
        return ""
    if platform == "pixiv":
        return "https://www.pixiv.net/users/" + urllib.parse.quote(v, safe="")
    if platform == "twitter":
        return "https://x.com/" + urllib.parse.quote(v, safe="")
    if platform == "gelbooru":
        return "https://gelbooru.com/index.php?page=post&s=list&tags=" + urllib.parse.quote(v, safe=":() ")
    if platform == "artstation":
        return "https://www.artstation.com/" + urllib.parse.quote(v, safe="")
    if platform == "bilibili":
        return "https://space.bilibili.com/" + urllib.parse.quote(v, safe="")
    if platform == "mihuashi":
        return "https://www.mihuashi.com/profiles/" + urllib.parse.quote(v, safe="")
    if platform == "weibo":
        return "https://weibo.com/u/" + urllib.parse.quote(v, safe="")
    if platform == "xiaohongshu":
        if v.startswith("http://") or v.startswith("https://"):
            return v
        if "xiaohongshu.com" in v or "xhslink.com" in v:
            return "https://" + v.lstrip("/")
        return ""
    return ""


# -- 小部件 -------------------------------------------------------------------
class AsyncThumb(QLabel):
    """异步加载图片的 QLabel。

    - 构造后先 ``set_placeholder(store, display_w, display_h)``，再在需要时 ``load(store, ref)``。
    - 显示尺寸（display）与请求分辨率（res）分开：缩略图统一按较大分辨率加载，
      通过 setScaledContents 缩小显示，窗口缩放/换列时无需重新解码。
    - 同一个 (ref, res) 只加载一次；可通过多次 load 换图（用于列表重建）。
    - 只显示：不接收鼠标事件，点击由父卡片处理。
    """

    def __init__(self, parent=None, kind: str = "image", radius: int = 8, circular: bool = False):
        super().__init__(parent)
        self._kind = kind
        self._radius = int(radius or 0)
        self._circular = bool(circular)
        self._token = 0
        self._load_key = None
        self._ref = ""
        self._dw = 0
        self._dh = 0
        self._rw = 0
        self._rh = 0
        self._store = None
        self.setAlignment(Qt.AlignCenter)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.setScaledContents(True)

    @property
    def loaded_key(self):
        return self._load_key

    def set_placeholder(self, store, w: int, h: int, kind: str | None = None,
                        res_w: int | None = None, res_h: int | None = None) -> None:
        """设置显示尺寸与占位图；res_w/res_h 是实际请求解码的分辨率（默认同显示尺寸）。"""
        self._store = store
        self._token += 1
        self._load_key = None
        self._dw = max(1, int(w))
        self._dh = max(1, int(h))
        self._rw = max(1, int(res_w if res_w is not None else self._dw))
        self._rh = max(1, int(res_h if res_h is not None else self._dh))
        self.setFixedSize(self._dw, self._dh)
        if store is not None:
            self.setPixmap(store.placeholder(self._rw, self._rh, kind or self._kind))
        self.setAccessibleName("图片加载中")

    @staticmethod
    def fit_request_size(w: int, h: int, max_w: int = 900, max_h: int = 1200) -> tuple[int, int]:
        """按显示宽高比计算 2x 请求尺寸；超出上限时等比缩小，避免裁切变形。"""
        dw, dh = max(1, int(w)), max(1, int(h))
        rw, rh = max(1, int(round(dw * 2))), max(1, int(round(dh * 2)))
        scale = min(1.0, float(max_w) / float(rw), float(max_h) / float(rh))
        if scale < 1.0:
            rw = max(1, int(round(rw * scale)))
            rh = max(1, int(round(rh * scale)))
        return rw, rh

    def resize_display(self, w: int, h: int) -> None:
        """改显示尺寸；若已有图/在加载，按新宽高比重算请求尺寸并重载。

        请求尺寸始终与显示框保持同一宽高比（等比限制在 900×1200 内），
        因此 ``ImageStore`` 的裁剪不会切掉作品画面；旧图在新图到达前暂留显示，
        避免拖动滑块时闪烁，旧回调由 token 丢弃。
        """
        ndw, ndh = max(1, int(w)), max(1, int(h))
        changed = (ndw != self._dw or ndh != self._dh)
        self._dw, self._dh = ndw, ndh
        self.setFixedSize(self._dw, self._dh)
        if not changed or self._store is None:
            return
        rw, rh = self.fit_request_size(self._dw, self._dh)
        if (rw, rh) == (self._rw, self._rh):
            return
        had_image = self._load_key is not None
        self._rw, self._rh = rw, rh
        self._token += 1
        self._load_key = None
        if had_image and self._ref:
            self.load(self._store, self._ref)

    def load(self, store=None, ref=None, res_w: int | None = None, res_h: int | None = None) -> None:
        store = store or self._store
        if store is None:
            return
        self._store = store
        if res_w is not None and res_h is not None:
            rw, rh = max(1, int(res_w)), max(1, int(res_h))
            if (rw, rh) != (self._rw, self._rh):
                self._rw, self._rh = rw, rh
                if self._load_key is None:
                    self.setPixmap(store.placeholder(rw, rh, self._kind))
                self._load_key = None
        ref = str(ref or "").strip()
        self._ref = ref
        if not ref:
            return
        key = (ref, self._rw, self._rh)
        if self._load_key == key:
            return
        self._load_key = key
        self._token += 1
        token = self._token

        def on_pm(pm):
            if token != self._token:
                return
            if pm is None or pm.isNull():
                return
            self._apply(pm)

        store.pixmap(ref, self._rw, self._rh, callback=on_pm, owner=self)

    def _apply(self, pm) -> None:
        # 以当前显示尺寸生成最终像素图：请求分辨率与显示框同宽高比，圆角/圆形
        # 只在显示尺寸上处理，既清晰又不会在缩放后沿用旧比例的裁切。
        dw, dh = max(1, int(self._dw)), max(1, int(self._dh))
        if self._circular:
            shown = circle_pixmap(pm, min(dw, dh))
            if shown is not None and not shown.isNull():
                self.setPixmap(shown)
            return
        if self._radius > 0:
            shown = rounded_pixmap(pm, dw, dh, self._radius)
            if shown is not None and not shown.isNull():
                self.setPixmap(shown)
            return
        if pm.width() != dw or pm.height() != dh:
            pm = pm.scaled(dw, dh, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        self.setPixmap(pm)


class ElidedLabel(QLabel):
    """单行省略文本；完整文本放入 tooltip/accessibleName，绘制不依赖 QLabel 自带布局。"""

    def __init__(self, text: str = "", parent=None, color: str | None = None):
        super().__init__(parent)
        self._full = str(text or "")
        self._color = QColor(color or C["text"])
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setMinimumWidth(10)
        self.setFixedHeight(max(18, self.fontMetrics().height() + 3))
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._update_a11y()

    def _update_a11y(self) -> None:
        self.setToolTip(self._full)
        self.setAccessibleName(self._full)

    def set_full_text(self, text: str) -> None:
        self._full = str(text or "")
        self._update_a11y()
        self.update()

    def full_text(self) -> str:
        return self._full

    def sizeHint(self) -> QSize:
        return QSize(60, max(18, self.fontMetrics().height() + 3))

    def minimumSizeHint(self) -> QSize:
        return QSize(10, max(18, self.fontMetrics().height() + 3))

    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.TextAntialiasing, True)
        p.setPen(self._color)
        p.setFont(self.font())
        fm = self.fontMetrics()
        avail = max(0, self.width() - 2)
        text = fm.elidedText(self._full, Qt.ElideRight, avail)
        p.drawText(self.rect(), int(Qt.AlignLeft | Qt.AlignVCenter), text)
        p.end()


class ArrowComboBox(QComboBox):
    """在 Fusion 深色主题下补一个克制的 ▾ 指示（全局 QSS 去掉原生箭头）。"""

    def paintEvent(self, ev) -> None:
        super().paintEvent(ev)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        col = QColor(C["dim"] if not self.isEnabled() else C["muted"])
        p.setPen(QPen(col, 1.5))
        x = self.width() - 15
        y = self.height() // 2
        p.drawLine(x - 4, y - 2, x, y + 2)
        p.drawLine(x, y + 2, x + 4, y - 2)
        p.end()


__all__ = [
    "MAIN_TAG_LABELS", "CRAWLER_PLATFORMS", "PLATFORM_LABELS", "SOURCE_LABELS",
    "TARGET_PLACEHOLDERS", "TARGET_HINTS", "TWITTER_RESERVED",
    "main_tag_label", "platform_label", "source_label", "short_date",
    "normalize_target", "target_error", "target_url",
    "AsyncThumb", "ElidedLabel", "ArrowComboBox",
]
