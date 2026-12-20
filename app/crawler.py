#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""画师收集器 V2 爬虫模块。

对外接口（见 docs/v2-crawler-spec.md §3）：

    PLATFORMS = ("pixiv", "twitter", "gelbooru", "artstation", "bilibili",
                 "mihuashi", "weibo", "xiaohongshu")
    normalize_targets(targets) -> dict
    suggest_targets(artist) -> dict
    crawl_artist(artist_id, targets, safe_mode=True, data_dir=None,
                 media_dir=None, progress=None, max_works=None,
                 only_platform=None) -> dict

设计口径：
* 仅依赖 requests + 标准库；
* 各来源互相隔离，单个来源失败只记入 sources.<source>.errors，不中断整次抓取；
* only_platform 可只抓一个来源并保留其他来源已有作品（行内单站抓取）；
* safe_mode 的敏感词口径直接复用 app/importers.py 的 `_is_sensitive`；
* 图片 ≥5KB 且非 HTML 才算成功；临时文件 + fsync + os.replace 原子写盘；
* 全部来源失败（没有任何作品且存在错误）时不覆盖旧的 works 文件。
"""

from __future__ import annotations

import concurrent.futures
import html as _html_mod
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import urllib.parse
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Optional

import requests

try:  # server.py 通常把 app/ 加入 sys.path 后 `import crawler`；包方式导入走兜底
    import crawler_auth as _crawler_auth
except ImportError:  # pragma: no cover - 取决于启动方式
    from app import crawler_auth as _crawler_auth

try:  # task-55：全局访问节流与 X 资料关联链接 sidecar
    import crawl_policy as _crawl_policy
    import crawl_links as _crawl_links
except ImportError:  # pragma: no cover - 包方式导入
    from app import crawl_policy as _crawl_policy
    from app import crawl_links as _crawl_links

try:  # task-57：Chrome 登录态采集桥（可用时 X/Pixiv 优先，不走匿名旧直连）
    import chrome_bridge as _chrome_bridge
except ImportError:  # pragma: no cover - 取决于启动方式
    try:
        from app import chrome_bridge as _chrome_bridge
    except Exception:  # noqa: BLE001 - 模块不可用时自动保留旧直连
        _chrome_bridge = None

PLATFORMS = (
    "pixiv", "twitter", "gelbooru",
    "artstation", "bilibili", "mihuashi", "weibo", "xiaohongshu",
)

_SOURCE_LABELS = {
    "pixiv": "Pixiv",
    "twitter": "Twitter/X",
    "gelbooru": "Gelbooru",
    "artstation": "ArtStation",
    "bilibili": "Bilibili",
    "mihuashi": "米画师",
    "weibo": "微博",
    "xiaohongshu": "小红书",
}
_MAX_TARGETS = 10
_DEFAULT_MAX_WORKS = 500
_MAX_WORKS_CAP = 500

# 新增站点模块由独立文件实现（各自负责站点请求与图片下载），这里只负责
# 统一调度与合并结果。优先按 server.py 的 app/ 路径导入，兜底包路径导入。
try:
    from crawler_sites_art_bili import (
        crawl_artstation as _crawl_artstation_source,
        crawl_bilibili as _crawl_bilibili_source,
    )
    from crawler_sites_mihuashi_weibo import (
        crawl_mihuashi as _crawl_mihuashi_source,
        crawl_weibo as _crawl_weibo_source,
    )
    from crawler_sites_xhs import crawl_xiaohongshu as _crawl_xiaohongshu_source
except ImportError:  # pragma: no cover - 取决于启动方式
    from app.crawler_sites_art_bili import (
        crawl_artstation as _crawl_artstation_source,
        crawl_bilibili as _crawl_bilibili_source,
    )
    from app.crawler_sites_mihuashi_weibo import (
        crawl_mihuashi as _crawl_mihuashi_source,
        crawl_weibo as _crawl_weibo_source,
    )
    from app.crawler_sites_xhs import crawl_xiaohongshu as _crawl_xiaohongshu_source

_HTTP_TIMEOUT = (8, 30)
_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36"
)
_FX_UA = "FxTwitter/1.0 (+https://github.com/FxEmbed/FxEmbed)"
_RETRY_STATUS = {408, 429, 500, 502, 503, 504}

_PIXIV_BASE = "https://www.pixiv.net"
# Pixiv 单作品最多允许 200 页；同时用作异常 pageCount 的防御上限。
_PIXIV_MAX_PAGES = 200
_PIXIV_HEADERS = {
    "User-Agent": _UA,
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Referer": _PIXIV_BASE + "/",
    "Origin": _PIXIV_BASE,
}


def _is_pixiv_url(url: str) -> bool:
    """URL 是否属于 Pixiv 图片/接口域（pixiv.net、i.pximg.net 等）。"""
    try:
        host = (urllib.parse.urlsplit(str(url or "")).hostname or "").casefold()
    except ValueError:
        return False
    return any(host == suffix or host.endswith("." + suffix) for suffix in ("pixiv.net", "pximg.net"))


def _pixiv_json_headers() -> dict[str, str]:
    """Pixiv JSON 接口 headers：保留既有 UA/Referer/Origin，并注入已配置的 Cookie。"""
    return _crawler_auth.get_headers("pixiv", _PIXIV_HEADERS)


def _pixiv_download_headers(candidate_headers: Optional[Mapping[str, str]]) -> dict[str, str]:
    """Pixiv 图片下载 headers：保留调用方的 UA/Referer，Cookie 用已配置值，缺 Referer 补 pixiv。"""
    headers = dict(candidate_headers or {})
    existing_referer = headers.get("Referer") or headers.get("referer") or (_PIXIV_BASE + "/")
    auth_headers = _crawler_auth.get_headers("pixiv", {"Referer": existing_referer})
    for key, value in auth_headers.items():
        if key == "Cookie":
            # 平台 Cookie 是登录态来源；调用方未显式传 Cookie 时直接使用配置值。
            headers.setdefault("Cookie", value)
        else:
            headers.setdefault(key, value)
    return headers


_FX_BASE = "https://api.fxtwitter.com"
_FX_MIRROR = "https://api.fixupx.com"
_TW_HEADERS = {
    "User-Agent": _UA,
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}
_TW_HEADERS_ALT = dict(_TW_HEADERS, **{"User-Agent": _FX_UA})
_TW_MAX_PAGES = 10
_GEL_BASE = "https://gelbooru.com"
_GEL_LIST_URL = _GEL_BASE + "/index.php?page=post&s=list"
_GEL_HEADERS = {
    "User-Agent": _UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Referer": _GEL_BASE + "/",
}
_GEL_PAGE_SIZE = 42
_GEL_MAX_PAGES = 30
# Gelbooru 抓取已切换为 Grabber CLI（Pixiv/Twitter 仍走各自的自研接口）。
_GRABBER_CLI_ENV = "GRABBER_CLI"
_GRABBER_SEARCH_TIMEOUT = 240
_GRABBER_DEFAULT_PATHS = (
    Path(r"D:\Program Files\Grabber\Grabber.com"),
    Path(r"C:\Program Files\Grabber\Grabber.com"),
    Path(r"C:\Program Files (x86)\Grabber\Grabber.com"),
)

_IMAGE_MIN_BYTES = 5 * 1024
_IMAGE_MAX_BYTES = 64 * 1024 * 1024
_HTML_HEAD_BYTES = 4096
_IMAGE_EXTS = {"jpg", "jpeg", "png", "gif", "webp", "avif", "bmp"}
_VIDEO_EXTS = {"webm", "mp4", "mov", "mkv", "m4v"}
_MEDIA_EXTS = _IMAGE_EXTS | _VIDEO_EXTS
_VIDEO_MIN_BYTES = 512
_VIDEO_MAX_BYTES = 256 * 1024 * 1024
_VIDEO_MAX_EDGE = 1920
_VIDEO_HTTP_TIMEOUT = (10, 120)
_FFMPEG_TIMEOUT = 240
_FFMPEG_ENV = "FFMPEG_BIN"
_FFMPEG_DEFAULT_PATHS = (
    Path("D:/UsefulSoftware/ffmpeg-2025-09-01-git-3ea6c2fe25-essentials_build/bin/ffmpeg.exe"),
    Path("C:/ffmpeg/bin/ffmpeg.exe"),
)
_FFPROBE_ENV = "FFPROBE_BIN"
_FFPROBE_DEFAULT_PATHS = (
    Path("D:/UsefulSoftware/ffmpeg-2025-09-01-git-3ea6c2fe25-essentials_build/bin/ffprobe.exe"),
    Path("C:/ffmpeg/bin/ffprobe.exe"),
)
_VIDEO_SOURCE_EXTS = {"webm", "mp4", "mov", "mkv", "m4v", "gif", "flv", "ts", "avi"}
_TW_VIDEO_DOWNLOAD_HEADERS = {
    "User-Agent": _UA,
    "Referer": "https://x.com/",
    "Accept": "video/webm,video/mp4,video/*;q=0.9,*/*;q=0.8",
}

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_DATA_DIR = _PROJECT_ROOT / "data"


# ---------------------------------------------------------------------------
# 敏感词口径：直接复用 importers._is_sensitive；极端情况下才使用同词表回退。
# ---------------------------------------------------------------------------
try:  # server.py 通常把 app/ 加入 sys.path 后 `import crawler`
    from importers import _is_sensitive as _is_sensitive  # type: ignore
except Exception:  # pragma: no cover - 取决于启动方式
    try:
        from app.importers import _is_sensitive as _is_sensitive  # type: ignore
    except Exception:

        _FALLBACK_SENSITIVE_WORDS = (
            "r-18", "r18", "r-18g", "r18g", "r-15", "r15", "成人", "色情", "涩图", "瑟图",
            "ロリ", "loli", "child", "幼女", "幼児", "shota", "ショタ", "正太",
            "rape", "レイプ", "強姦", "强奸", "輪姦", "轮奸", "陵辱", "凌辱", "調教", "调教",
            "奴隷", "奴隶", "監禁", "监禁", "近親", "近亲", "インセスト", "寝取られ", "ntr",
            "guro", "グロ", "猟奇", "猎奇", "触手", "触手", "排泄", "スカトロ", "孕ませ", "妊娠",
            "売春", "援交", "梅毒", "暴行", "暴力", "虐待", "asmr", "fetish", "nsfw", "porn",
            "おっぱい", "乳首", "裸", "全裸", "半裸", "無修正", "无修正", "中出", "性交", "セックス",
        )

        def _is_sensitive(text: Any) -> bool:
            low = str(text or "").casefold()
            return any(word in low for word in _FALLBACK_SENSITIVE_WORDS)


# ---------------------------------------------------------------------------
# 目标清洗 / 建议
# ---------------------------------------------------------------------------
_URL_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")
_DOMAIN_START_RE = re.compile(
    r"^(?:www\.)?[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+(?=[/?#]|$)"
)
_ZW_CHARS = "\ufeff\u200b\u200c\u200d\u2060"
_PIXIV_USER_PATH_RE = re.compile(
    r"^/(?:[A-Za-z]{2}(?:-[A-Za-z]{2})?/)?users/(\d{1,20})(?:/|$)"
)
_PIXIV_MEMBER_PATH_RE = re.compile(
    r"^/(?:[A-Za-z]{2}(?:-[A-Za-z]{2})?/)?member\.php$"
)
_TW_HANDLE_RE = re.compile(r"^[A-Za-z0-9_]{1,15}$")
_TW_HOSTS = {
    "twitter.com", "www.twitter.com", "mobile.twitter.com", "m.twitter.com",
    "x.com", "www.x.com", "mobile.x.com", "m.x.com",
}
_TW_RESERVED = {
    "i", "home", "search", "explore", "intent", "share", "login", "signin", "signup",
    "settings", "notifications", "messages", "hashtag", "compose", "account", "tos",
    "privacy", "logout", "download", "following", "followers", "about", "jobs", "help",
    "developer", "developers", "status", "statuses", "lists", "communities", "spaces",
    "media", "video", "photo", "oauth", "oauth2", "session", "sessions", "safety",
    "rules", "terms", "contact", "grok", "premium", "verified", "en", "ja", "zh",
}
_GEL_HOSTS = {"gelbooru.com", "www.gelbooru.com", "m.gelbooru.com", "mobile.gelbooru.com"}
_ART_RESERVED_FIRST = {
    "artwork", "artworks", "artists", "projects", "project", "search", "collections",
    "marketplace", "about", "jobs", "learning", "blog", "contests",
    "challenges", "print", "prints", "followers", "following", "likes",
}
_MHS_HOSTS = {"mihuashi.com", "www.mihuashi.com", "m.mihuashi.com"}
_WEIBO_HOSTS = {
    "weibo.com", "www.weibo.com", "m.weibo.com", "mobile.weibo.com", "s.weibo.com",
    "weibo.cn", "www.weibo.cn", "m.weibo.cn", "mobile.weibo.cn",
}
_XHS_HOSTS = {"xiaohongshu.com", "www.xiaohongshu.com", "m.xiaohongshu.com"}
_XHS_SHORT_HOSTS = {"xhslink.com", "www.xhslink.com", "xhslink.cn", "www.xhslink.cn"}
_XHS_NOTE_PATH_RE = re.compile(r"^/(?:explore|discovery/item)/([0-9a-fA-F]{10,40})/?$")
_XHS_PROFILE_PATH_RE = re.compile(r"^/user/profile/([0-9a-fA-F]{8,40})/?$")


def _empty_targets() -> dict[str, list[str]]:
    return {platform: [] for platform in PLATFORMS}


def _label(platform: str) -> str:
    return _SOURCE_LABELS.get(platform, platform)


def _clean_input_text(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip().strip(_ZW_CHARS).strip()


def _preview(text: Any, limit: int = 60) -> str:
    flat = re.sub(r"\s+", " ", str(text or "")).strip()
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _looks_like_url(text: str) -> bool:
    return bool(_URL_SCHEME_RE.match(text) or _DOMAIN_START_RE.match(text))


def _add_scheme(text: str) -> str:
    if _URL_SCHEME_RE.match(text):
        return text
    if text.startswith("//"):
        return "https:" + text
    return "https://" + text


def _bad_target(platform: str, raw: Any, hint: str = "") -> ValueError:
    hints = {
        "pixiv": "应填写 Pixiv 用户 ID（纯数字）或 https://www.pixiv.net/users/<id> 主页链接",
        "twitter": "应填写 @handle 或 https://x.com/<handle> 主页链接（字母、数字、下划线，1–15 位）",
        "gelbooru": "应填写 Gelbooru 标签串，或带 tags=... 的 Gelbooru 搜索链接",
        "artstation": "应填写 ArtStation 用户名（如 wlop）或主页链接 https://www.artstation.com/<用户名>",
        "bilibili": "应填写 Bilibili UID（纯数字）或空间链接 https://space.bilibili.com/<uid>",
        "mihuashi": "应填写米画师画师 ID（纯数字）或主页链接 https://www.mihuashi.com/profiles/<id>",
        "weibo": "应填写微博 UID（纯数字）或主页链接 https://weibo.com/u/<uid>",
        "xiaohongshu": "小红书支持带 xsec_token 的笔记链接（/explore/<id>、/discovery/item/<id>）或用户主页链接（/user/profile/<id>?xsec_token=...）；主页链接仅作定位保存，匿名抓取仍以单篇笔记为准",
    }
    message = "%s 目标不合法：%s。%s。" % (_label(platform), _preview(raw), hint or hints[platform])
    return ValueError(message)


def _parse_pixiv_target(text: str) -> str:
    t = _clean_input_text(text)
    if not t:
        raise _bad_target("pixiv", text)
    if re.fullmatch(r"\d{1,20}", t):
        number = int(t)
        if number <= 0:
            raise _bad_target("pixiv", text, "用户 ID 必须为正整数")
        return str(number)
    if not (_looks_like_url(t) or "pixiv.net" in t.casefold()):
        raise _bad_target("pixiv", text)
    try:
        parts = urllib.parse.urlsplit(_add_scheme(t))
    except ValueError:
        raise _bad_target("pixiv", text)
    host = (parts.hostname or "").casefold().rstrip(".")
    if not (host == "pixiv.net" or host.endswith(".pixiv.net")):
        raise _bad_target("pixiv", text, "链接域名必须是 pixiv.net")
    path = urllib.parse.unquote(parts.path or "")
    match = _PIXIV_USER_PATH_RE.match(path)
    uid = match.group(1) if match else ""
    if not uid and _PIXIV_MEMBER_PATH_RE.match(path):
        query = urllib.parse.parse_qs(parts.query)
        candidate = (query.get("id") or [""])[0].strip()
        if re.fullmatch(r"\d{1,20}", candidate):
            uid = candidate
    if not uid:
        raise _bad_target("pixiv", text, "链接中未找到 /users/<数字ID>")
    number = int(uid)
    if number <= 0:
        raise _bad_target("pixiv", text, "用户 ID 必须为正整数")
    return str(number)


def _parse_twitter_target(text: str) -> str:
    t = _clean_input_text(text)
    if not t:
        raise _bad_target("twitter", text)
    if _looks_like_url(t):
        try:
            parts = urllib.parse.urlsplit(_add_scheme(t))
        except ValueError:
            raise _bad_target("twitter", text)
        host = (parts.hostname or "").casefold().rstrip(".")
        if host not in _TW_HOSTS:
            raise _bad_target("twitter", text, "链接域名必须是 x.com 或 twitter.com")
        segments = [urllib.parse.unquote(seg) for seg in (parts.path or "").split("/") if seg]
        handle = ""
        if (
            len(segments) >= 2
            and segments[0].casefold() == "intent"
            and segments[1].casefold() == "user"
        ):
            query = urllib.parse.parse_qs(parts.query)
            handle = (query.get("screen_name") or [""])[0].strip()
        elif segments:
            handle = segments[0].lstrip("@").strip()
        if not handle:
            raise _bad_target("twitter", text, "链接中未找到 handle")
    else:
        handle = t.lstrip("@").strip()
    if not _TW_HANDLE_RE.fullmatch(handle):
        raise _bad_target("twitter", text)
    if handle.casefold() in _TW_RESERVED:
        raise _bad_target("twitter", text, "该路径是 X/Twitter 系统保留名，不是用户 handle")
    return handle


def _parse_gelbooru_target(text: str) -> str:
    if not isinstance(text, str):
        raise _bad_target("gelbooru", text)
    t = _clean_input_text(_html_mod.unescape(text))
    if not t:
        raise _bad_target("gelbooru", text)
    low = t.casefold()
    raw_tags = ""
    if _URL_SCHEME_RE.match(t) or _looks_like_url(t) or "gelbooru.com" in low:
        try:
            parts = urllib.parse.urlsplit(_add_scheme(t))
        except ValueError:
            raise _bad_target("gelbooru", text)
        host = (parts.hostname or "").casefold().rstrip(".")
        if host not in _GEL_HOSTS:
            raise _bad_target("gelbooru", text, "链接域名必须是 gelbooru.com")
        query = urllib.parse.parse_qs(parts.query, keep_blank_values=False)
        values = query.get("tags") or query.get("tag") or []
        raw_tags = " ".join(str(v) for v in values)
        if not _clean_input_text(raw_tags):
            raise ValueError(
                "Gelbooru 链接中缺少 tags= 查询标签：%s。请粘贴带 tags=... 的搜索链接，或直接填写标签。"
                % _preview(text)
            )
    elif low.startswith("tags="):
        raw_tags = urllib.parse.unquote_plus(t[5:])
    elif re.search(r"(?:^|[&?])tags=", t, re.I):
        query = urllib.parse.parse_qs(t.split("?", 1)[-1], keep_blank_values=False)
        raw_tags = " ".join(str(v) for v in (query.get("tags") or query.get("tag") or []))
        if not _clean_input_text(raw_tags):
            raise ValueError("Gelbooru 链接中缺少 tags= 查询标签：%s。" % _preview(text))
    else:
        raw_tags = t
    value = re.sub(r"[\s\u3000]+", " ", raw_tags).strip()
    if not value:
        raise _bad_target("gelbooru", text)
    if len(value) > 200:
        raise ValueError("Gelbooru 目标过长（%d 字符，最多 200 字符）：%s…" % (len(value), _preview(value, 40)))
    if any(ord(ch) < 32 or ord(ch) == 127 or ch in "<>" for ch in value):
        raise _bad_target("gelbooru", text, "标签中不能包含控制字符或尖括号")
    return value


def _parse_artstation_target(text: str) -> str:
    t = _clean_input_text(text)
    if not t:
        raise _bad_target("artstation", text)
    if _looks_like_url(t) or "artstation.com" in t.casefold():
        try:
            parts = urllib.parse.urlsplit(_add_scheme(t))
        except ValueError:
            raise _bad_target("artstation", text)
        host = (parts.hostname or "").casefold().rstrip(".")
        if host != "artstation.com" and not host.endswith(".artstation.com"):
            raise _bad_target("artstation", text, "链接域名必须是 artstation.com")
        segments = [urllib.parse.unquote(seg) for seg in (parts.path or "").split("/") if seg]
        if segments and segments[0].casefold() in ("users", "user", "artists"):
            segments = segments[1:]
        username = segments[0] if segments else ""
    else:
        username = t.lstrip("@").strip()
    if (
        not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,39}", username or "")
        or username.endswith(".")
        or ".." in username
        or username.casefold() in _ART_RESERVED_FIRST
    ):
        raise _bad_target("artstation", text)
    return username


def _parse_bilibili_target(text: str) -> str:
    t = _clean_input_text(text)
    if not t:
        raise _bad_target("bilibili", text)
    if re.fullmatch(r"\d{1,20}", t):
        number = int(t)
        if number <= 0:
            raise _bad_target("bilibili", text, "UID 必须为正整数")
        return str(number)
    if not (_looks_like_url(t) or "bilibili.com" in t.casefold() or "b23.tv" in t.casefold()):
        raise _bad_target("bilibili", text)
    try:
        parts = urllib.parse.urlsplit(_add_scheme(t))
    except ValueError:
        raise _bad_target("bilibili", text)
    host = (parts.hostname or "").casefold().rstrip(".")
    if host == "b23.tv" or host.endswith(".b23.tv"):
        raise _bad_target("bilibili", text, "b23.tv 短链需要跳转解析，请改用空间链接 https://space.bilibili.com/<uid> 或纯数字 UID")
    if host not in ("space.bilibili.com", "m.bilibili.com", "bilibili.com", "www.bilibili.com"):
        raise _bad_target("bilibili", text, "链接域名必须是 bilibili.com 或 space.bilibili.com")
    segments = [urllib.parse.unquote(seg) for seg in (parts.path or "").split("/") if seg]
    if host == "space.bilibili.com":
        uid = segments[0] if segments else ""
    elif len(segments) >= 2 and segments[0].casefold() == "space":
        uid = segments[1]
    else:
        uid = ""
    if not re.fullmatch(r"\d{1,20}", uid) or int(uid) <= 0:
        raise _bad_target("bilibili", text, "链接中未找到 /space/<纯数字 UID>")
    return str(int(uid))


def _parse_mihuashi_target(text: str) -> str:
    t = _clean_input_text(text)
    if not t:
        raise _bad_target("mihuashi", text)
    if re.fullmatch(r"\d{1,20}", t):
        number = int(t)
        if number <= 0:
            raise _bad_target("mihuashi", text, "画师 ID 必须为正整数")
        return str(number)
    if not (_looks_like_url(t) or "mihuashi.com" in t.casefold()):
        raise _bad_target("mihuashi", text)
    try:
        parts = urllib.parse.urlsplit(_add_scheme(t))
    except ValueError:
        raise _bad_target("mihuashi", text)
    host = (parts.hostname or "").casefold().rstrip(".")
    if host not in _MHS_HOSTS:
        raise _bad_target("mihuashi", text, "链接域名必须是 mihuashi.com")
    match = re.match(
        r"^/(?:profiles|users|artists)/(\d{1,20})(?:/.*)?$",
        urllib.parse.unquote(parts.path or ""),
        re.I,
    )
    if not match or int(match.group(1)) <= 0:
        raise _bad_target("mihuashi", text, "链接中未找到 /profiles/<数字画师ID>")
    return str(int(match.group(1)))


def _parse_weibo_target(text: str) -> str:
    t = _clean_input_text(text)
    if not t:
        raise _bad_target("weibo", text)
    if re.fullmatch(r"\d{1,20}", t):
        number = int(t)
        if number <= 0:
            raise _bad_target("weibo", text, "UID 必须为正整数")
        return str(number)
    if not (_looks_like_url(t) or "weibo.com" in t.casefold() or "weibo.cn" in t.casefold()):
        raise _bad_target("weibo", text)
    try:
        parts = urllib.parse.urlsplit(_add_scheme(t))
    except ValueError:
        raise _bad_target("weibo", text)
    host = (parts.hostname or "").casefold().rstrip(".")
    if host not in _WEIBO_HOSTS:
        raise _bad_target("weibo", text, "链接域名必须是 weibo.com 或 m.weibo.cn")
    path = urllib.parse.unquote(parts.path or "")
    uid = ""
    if host in ("m.weibo.cn", "mobile.weibo.cn", "weibo.cn", "www.weibo.cn"):
        match = re.match(r"^/(?:u|profile)/(\d{1,20})(?:/.*)?$", path, re.I)
        uid = match.group(1) if match else ""
    else:
        match = re.match(r"^/u/(\d{1,20})(?:/.*)?$", path, re.I)
        if match:
            uid = match.group(1)
        else:
            match = re.match(r"^/(\d{1,20})(?:/.*)?$", path)
            uid = match.group(1) if match else ""
    if re.match(r"^/n/", path, re.I):
        raise _bad_target("weibo", text, "无法匿名解析 /n/<昵称> 链接，请改用 /u/<数字 UID> 或纯数字 UID")
    if not uid or int(uid) <= 0:
        raise _bad_target("weibo", text)
    return str(int(uid))


def _parse_xiaohongshu_target(text: str) -> str:
    t = _clean_input_text(text)
    if not t:
        raise _bad_target("xiaohongshu", text)
    if not (
        _looks_like_url(t)
        or "xiaohongshu.com" in t.casefold()
        or "xhslink.com" in t.casefold()
        or "xhslink.cn" in t.casefold()
    ):
        raise _bad_target("xiaohongshu", text)
    try:
        parts = urllib.parse.urlsplit(_add_scheme(t))
    except ValueError:
        raise _bad_target("xiaohongshu", text)
    host = (parts.hostname or "").casefold().rstrip(".")
    if host in _XHS_SHORT_HOSTS:
        if not (parts.path or "").strip("/"):
            raise _bad_target("xiaohongshu", text)
        return urllib.parse.urlunsplit(("https", host, parts.path or "/", parts.query, ""))
    if host not in _XHS_HOSTS:
        raise _bad_target("xiaohongshu", text, "链接域名必须是 xiaohongshu.com 或 xhslink.com")
    path = urllib.parse.unquote(parts.path or "")
    if not (_XHS_NOTE_PATH_RE.match(path) or _XHS_PROFILE_PATH_RE.match(path)):
        raise _bad_target("xiaohongshu", text, "仅支持带 xsec_token 的笔记链接 /explore/<noteId>、/discovery/item/<noteId> 或用户主页链接 /user/profile/<id>")
    query = urllib.parse.parse_qs(parts.query, keep_blank_values=False)
    token = str((query.get("xsec_token") or [""])[0]).strip()
    if not token:
        raise _bad_target("xiaohongshu", text, "链接缺少 xsec_token 参数：小红书笔记或用户主页链接需要带 xsec_token")
    return urllib.parse.urlunsplit(("https", host, path, parts.query, ""))


_PARSERS: dict[str, Callable[[str], str]] = {
    "pixiv": _parse_pixiv_target,
    "twitter": _parse_twitter_target,
    "gelbooru": _parse_gelbooru_target,
    "artstation": _parse_artstation_target,
    "bilibili": _parse_bilibili_target,
    "mihuashi": _parse_mihuashi_target,
    "weibo": _parse_weibo_target,
    "xiaohongshu": _parse_xiaohongshu_target,
}


def _normalize_platform_targets(raw: Any, platform: str) -> list[str]:
    label = _label(platform)
    if raw is None:
        return []
    if isinstance(raw, str):
        raw_items = [raw]
    elif isinstance(raw, (list, tuple)):
        raw_items = list(raw)
    else:
        raise ValueError("%s 目标必须是字符串数组（收到 %s）。" % (label, type(raw).__name__))

    parser = _PARSERS[platform]
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        if not isinstance(item, str):
            raise ValueError("%s 目标必须是字符串（收到 %s）。" % (label, type(item).__name__))
        text = _clean_input_text(item)
        if not text:
            continue
        if platform == "gelbooru":
            if _URL_SCHEME_RE.match(text) or _looks_like_url(text) or "gelbooru.com" in text.casefold() or text.casefold().startswith("tags="):
                pieces = [text]
            else:
                pieces = [piece for piece in re.split(r"[\r\n,，;；]+", text) if _clean_input_text(piece)]
        else:
            # Pixiv ID / X handle / 主页 URL 都不会包含裸空格；逗号、分号、换行可用于批量粘贴。
            pieces = [piece for piece in re.split(r"[\s,，;；、]+", text) if piece]
        for piece in pieces:
            value = parser(piece)
            key = value.casefold()
            if key in seen:
                continue
            seen.add(key)
            cleaned.append(value)
    if len(cleaned) > _MAX_TARGETS:
        raise ValueError(
            "%s 目标最多 %d 个（当前去重后 %d 个），请删减后重试。" % (label, _MAX_TARGETS, len(cleaned))
        )
    return cleaned


def normalize_targets(targets: Any) -> dict[str, list[str]]:
    """清洗用户粘贴的 ID / handle / 标签或主页 URL，返回八平台目标。

    * 空值（None、空字符串、空数组、纯空白项）视为没有目标，不报错；
    * 不合法项、未知平台（非空）抛中文 ValueError；每类去重后最多 10 个。
    """
    result = _empty_targets()
    if targets is None:
        return result
    if not isinstance(targets, Mapping):
        raise ValueError("targets 必须是对象，包含 %s 数组。" % " / ".join(PLATFORMS))
    # 未知平台：空值宽容忽略，非空明确报错。
    for key, value in targets.items():
        if key in PLATFORMS:
            continue
        is_empty = value is None
        if isinstance(value, str) and not _clean_input_text(value):
            is_empty = True
        if isinstance(value, (list, tuple)) and all(
            (isinstance(v, str) and not _clean_input_text(v)) or v is None for v in value
        ):
            is_empty = True
        if not is_empty:
            raise ValueError("不支持的平台：%s（仅支持 %s）。" % (_preview(key, 30), "、".join(PLATFORMS)))
    for platform in PLATFORMS:
        result[platform] = _normalize_platform_targets(targets.get(platform), platform)
    return result


def suggest_targets(artist: Any) -> dict[str, list[str]]:
    """从 artist.profile_url 与 social_links[].url 推导爬虫目标；不访问网络。

    只按链接本身推断，不使用旧的 pixiv_id 等不可靠字段。
    """
    result = _empty_targets()
    if not isinstance(artist, Mapping):
        return result
    urls: list[str] = []

    def add_url(value: Any) -> None:
        if isinstance(value, str):
            cleaned = _html_mod.unescape(value).strip()
            if cleaned:
                urls.append(cleaned)

    add_url(artist.get("profile_url"))
    links = artist.get("social_links")
    if isinstance(links, (list, tuple)):
        for entry in links:
            if isinstance(entry, Mapping):
                add_url(entry.get("url") or entry.get("link") or entry.get("href"))
            elif isinstance(entry, str):
                add_url(entry)
    seen: dict[str, set[str]] = {platform: set() for platform in PLATFORMS}
    for raw in urls:
        if not _looks_like_url(raw):
            continue
        try:
            parts = urllib.parse.urlsplit(_add_scheme(raw))
        except ValueError:
            continue
        host = (parts.hostname or "").casefold().rstrip(".")
        platform = ""
        if host == "pixiv.net" or host.endswith(".pixiv.net"):
            platform = "pixiv"
        elif host in _TW_HOSTS:
            platform = "twitter"
        elif host in _GEL_HOSTS:
            platform = "gelbooru"
        elif host == "artstation.com" or host.endswith(".artstation.com"):
            platform = "artstation"
        elif host in ("space.bilibili.com", "m.bilibili.com", "bilibili.com", "www.bilibili.com"):
            platform = "bilibili"
        elif host in _MHS_HOSTS:
            platform = "mihuashi"
        elif host in _WEIBO_HOSTS:
            platform = "weibo"
        if not platform:
            continue
        try:
            value = _PARSERS[platform](raw)
        except ValueError:
            continue
        key = value.casefold()
        if key in seen[platform] or len(result[platform]) >= _MAX_TARGETS:
            continue
        seen[platform].add(key)
        result[platform].append(value)
    return result


# ---------------------------------------------------------------------------
# 代理 / HTTP
# ---------------------------------------------------------------------------
class _NetworkError(Exception):
    pass


class CrawlCancelled(Exception):
    """用户取消了当前抓取任务（在来源/保存边界协作式停止）。"""


class _SourceError(Exception):
    """来源级或作品级错误，message 为可读中文，写入 sources.errors。"""


def _brief_exc(exc: BaseException, limit: int = 180) -> str:
    text = str(exc).strip()
    if not text:
        text = type(exc).__name__
    return "%s: %s" % (type(exc).__name__, text[:limit])


def _normalize_proxy_url(raw: str) -> str:
    value = str(raw or "").strip()
    if not value:
        return ""
    match = re.match(r"^([A-Za-z][A-Za-z0-9+.-]*)://", value)
    if match:
        if match.group(1).casefold() not in ("http", "https"):
            return ""
        return value
    return "http://" + value


def _proxy_alive(proxy_url: str, timeout: float = 0.4) -> bool:
    try:
        parts = urllib.parse.urlsplit(proxy_url)
        host = parts.hostname
        port = parts.port
        if not host or not port:
            return False
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False
    except ValueError:
        return False


def _env_proxy(scheme: str) -> str:
    for name in (scheme + "_proxy", scheme.upper() + "_PROXY"):
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return ""


def _windows_registry_proxy() -> Optional[dict[str, str]]:
    """只读 Windows 当前用户 Internet Settings 代理配置；不修改系统。"""
    try:
        import winreg  # type: ignore
    except Exception:
        return None
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Internet Settings",
        ) as key:
            enabled, _ = winreg.QueryValueEx(key, "ProxyEnable")
            server, _ = winreg.QueryValueEx(key, "ProxyServer")
    except OSError:
        return None
    if not enabled or not isinstance(server, str) or not server.strip():
        return None
    server = server.strip()
    mapping: dict[str, str] = {}
    if "=" in server:
        for part in server.split(";"):
            if "=" not in part:
                continue
            scheme, value = part.split("=", 1)
            scheme = scheme.strip().casefold()
            if scheme in ("http", "https"):
                url = _normalize_proxy_url(value)
                if url:
                    mapping[scheme] = url
        if "https" in mapping and "http" not in mapping:
            mapping["http"] = mapping["https"]
        if "http" in mapping and "https" not in mapping:
            mapping["https"] = mapping["http"]
    else:
        url = _normalize_proxy_url(server)
        if url:
            mapping = {"http": url, "https": url}
    return mapping or None


def _detect_proxies() -> Optional[dict[str, str]]:
    """环境变量 → Windows 系统代理 → 本机 127.0.0.1:7890 探测 → 直连。

    只有实际能建立 TCP 连接的代理才会被采用，因此无代理环境会自动直连。
    """
    http = _normalize_proxy_url(_env_proxy("http"))
    https = _normalize_proxy_url(_env_proxy("https"))
    all_proxy = _normalize_proxy_url(_env_proxy("all"))
    env_map: dict[str, str] = {}
    if http:
        env_map["http"] = http
    if https:
        env_map["https"] = https
    if all_proxy:
        env_map.setdefault("http", all_proxy)
        env_map.setdefault("https", all_proxy)
    if not env_map.get("https") and env_map.get("http"):
        env_map["https"] = env_map["http"]
    if env_map and all(_proxy_alive(url) for url in set(env_map.values())):
        return env_map
    registry = _windows_registry_proxy()
    if registry and all(_proxy_alive(url) for url in set(registry.values())):
        return registry
    local = "http://127.0.0.1:7890"
    if _proxy_alive(local):
        return {"http": local, "https": local}
    return None


class _HttpClient:
    """线程内复用 requests.Session，传递探测到的代理；网络异常统一为 _NetworkError。"""

    def __init__(self, proxies: Any = "__auto__", timeout: tuple[int, int] = _HTTP_TIMEOUT) -> None:
        self.proxies = _detect_proxies() if proxies == "__auto__" else proxies
        self.timeout = timeout
        self._local = threading.local()

    def _session(self) -> requests.Session:
        session = getattr(self._local, "session", None)
        if session is None:
            session = requests.Session()
            session.trust_env = False  # 代理由本模块统一按 env/系统配置解析
            self._local.session = session
        return session

    def get(
        self,
        url: str,
        *,
        headers: Optional[Mapping[str, str]] = None,
        params: Optional[Mapping[str, Any]] = None,
        timeout: Optional[tuple[int, int]] = None,
        retries: int = 0,
        backoff: float = 0.8,
        stream: bool = False,
    ) -> requests.Response:
        attempts = max(1, int(retries) + 1)
        last_exc: Optional[BaseException] = None
        for attempt in range(attempts):
            try:
                # task-55：所有经 _HttpClient 的公网请求共享进程级最小间隔；
                # loopback 不等待，避免拖慢隔离测试。
                _crawl_policy.wait_for_slot(url)
                response = self._session().get(
                    url,
                    headers=dict(headers) if headers else None,
                    params=dict(params) if params else None,
                    timeout=timeout or self.timeout,
                    proxies=self.proxies,
                    stream=stream,
                    allow_redirects=True,
                )
            except requests.RequestException as exc:
                last_exc = exc
                if attempt + 1 < attempts:
                    time.sleep(backoff * (attempt + 1))
                    continue
                raise _NetworkError(_brief_exc(exc)) from exc
            if attempt + 1 < attempts and response.status_code in _RETRY_STATUS:
                response.close()
                time.sleep(backoff * (attempt + 1))
                continue
            return response
        raise _NetworkError(_brief_exc(last_exc or RuntimeError("请求失败")))


def _response_text(response: requests.Response) -> str:
    raw = response.content
    enc = (response.encoding or "").strip()
    if not enc or enc.casefold() in ("iso-8859-1", "latin-1"):
        enc = "utf-8"
    try:
        return raw.decode(enc, errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


def _get_text(
    client: _HttpClient,
    url: str,
    *,
    headers: Optional[Mapping[str, str]] = None,
    params: Optional[Mapping[str, Any]] = None,
    label: str = "接口",
    retries: int = 2,
    timeout: Optional[tuple[int, int]] = None,
) -> str:
    response: Optional[requests.Response] = None
    try:
        try:
            response = client.get(
                url, headers=headers, params=params, retries=retries, timeout=timeout
            )
        except _NetworkError as exc:
            raise _SourceError("%s请求失败（网络错误：%s）" % (label, exc)) from exc
        if response.status_code != 200:
            raise _SourceError("%s请求失败（HTTP %d）" % (label, response.status_code))
        return _response_text(response)
    finally:
        if response is not None:
            response.close()


def _get_json(
    client: _HttpClient,
    url: str,
    *,
    headers: Optional[Mapping[str, str]] = None,
    params: Optional[Mapping[str, Any]] = None,
    label: str = "接口",
    retries: int = 2,
    timeout: Optional[tuple[int, int]] = None,
) -> dict[str, Any]:
    text = _get_text(
        client, url, headers=headers, params=params, label=label, retries=retries, timeout=timeout
    )
    try:
        data = json.loads(text)
    except ValueError:
        raise _SourceError("%s返回的不是有效 JSON" % label)
    if not isinstance(data, dict):
        raise _SourceError("%s返回的数据格式异常" % label)
    return data


# ---------------------------------------------------------------------------
# 进度 / 并发 / 时间
# ---------------------------------------------------------------------------
class _Reporter:
    """progress(phase, done, total, message) 的线程安全包装；回调异常不影响抓取。"""

    def __init__(self, callback: Optional[Callable[..., Any]]) -> None:
        self.callback = callback if callable(callback) else None
        self._lock = threading.RLock()

    def emit(self, phase: str, done: int = 0, total: int = 0, message: str = "") -> None:
        if self.callback is None:
            return
        try:
            done_i = max(0, int(done))
            total_i = max(0, int(total))
        except (TypeError, ValueError):
            done_i, total_i = 0, 0
        with self._lock:
            try:
                self.callback(str(phase), done_i, total_i, str(message))
            except Exception:
                pass


def _parallel(
    tasks: list[Callable[[], Any]],
    workers: int,
    on_done: Optional[Callable[[int, int, int], None]] = None,
) -> list[tuple[str, Any]]:
    """按输入顺序返回 [("ok", value) | ("err", exc)]；on_done(done, total, index) 按完成顺序回调。"""
    total = len(tasks)
    if total == 0:
        return []
    results: list[Optional[tuple[str, Any]]] = [None] * total
    # task-55：全站爬虫强制串行，忽略调用方传入的 workers。
    worker_count = 1
    with concurrent.futures.ThreadPoolExecutor(max_workers=worker_count) as pool:
        futures = {pool.submit(task): index for index, task in enumerate(tasks)}
        done = 0
        for future in concurrent.futures.as_completed(futures):
            index = futures[future]
            try:
                results[index] = ("ok", future.result())
            except Exception as exc:  # noqa: BLE001 - 单任务错误交由调用方汇总
                results[index] = ("err", exc)
            done += 1
            if on_done is not None:
                try:
                    on_done(done, total, index)
                except Exception:
                    pass
    return [item if item is not None else ("err", RuntimeError("任务未完成")) for item in results]


def _format_item_errors(prefix: str, failures: list[tuple[str, str]], max_details: int = 4) -> str:
    details = "；".join("%s（%s）" % (item_id, reason) for item_id, reason in failures[:max_details])
    if len(failures) > max_details:
        details += "；…"
    return "%s %d 件，已跳过：%s" % (prefix, len(failures), details)


def _to_int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        text = value.strip().replace(",", "")
        if re.fullmatch(r"-?\d+", text):
            try:
                return int(text)
            except ValueError:
                return default
    return default


def _to_float(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool):
        return float(value)
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip().replace(",", ""))
        except ValueError:
            return default
    return default


def _iso_to_utc(value: Any, default_tz: timezone = timezone.utc) -> str:
    """把 ISO / RFC2822 时间字符串规范为 UTC 'YYYY-MM-DD HH:MM:SS'。"""
    text = str(value or "").strip()
    if not text:
        return ""
    dt: Optional[datetime] = None
    try:
        if "T" in text or re.match(r"^\d{4}-\d{2}-\d{2} ", text):
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        else:
            from email.utils import parsedate_to_datetime

            dt = parsedate_to_datetime(text)
    except Exception:
        dt = None
    if dt is None:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=default_tz)
    try:
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# 图片校验 / 下载 / 原子写盘
# ---------------------------------------------------------------------------
class _ImageDownloadError(Exception):
    def __init__(self, message: str, retryable: bool = True) -> None:
        super().__init__(message)
        self.retryable = bool(retryable)


def _safe_file_stem(key: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(key or "")).strip("._-")
    return stem[:120] or "image"


def _looks_like_non_image(head: bytes, content_type: str = "") -> bool:
    ct = (content_type or "").split(";")[0].strip().casefold()
    if ct.startswith("text/") or ct in (
        "application/json", "application/ld+json", "application/xml",
        "application/xhtml+xml", "application/javascript",
    ):
        return True
    h = bytes(head or b"").lstrip(b"\xef\xbb\xbf \t\r\n")
    low = h[:1024].lower()
    if h.startswith(b"<"):
        return True
    if low.startswith(b"<!doctype html") or b"<html" in low or b"<head" in low or b"<body" in low:
        return True
    if h[:1] in (b"{", b"[") and not ct.startswith("image/"):
        return True
    return False


def _sniff_image(head: bytes) -> str:
    h = bytes(head or b"")
    if h.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if h.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if h[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if h[:4] == b"RIFF" and h[8:12] == b"WEBP":
        return "webp"
    if h[4:8] == b"ftyp":
        brand = h[8:12]
        if brand in (b"avif", b"avis"):
            return "avif"
    if h[:2] == b"BM":
        return "bmp"
    return ""


def _ext_from_url(url: str) -> str:
    try:
        path = urllib.parse.urlsplit(str(url or "")).path
    except ValueError:
        return ""
    suffix = os.path.splitext(urllib.parse.unquote(path))[1].lstrip(".").casefold()
    if suffix == "jpeg":
        suffix = "jpg"
    return suffix if suffix in _IMAGE_EXTS else ""


def _ext_from_content_type(content_type: str) -> str:
    ct = (content_type or "").split(";")[0].strip().casefold()
    mapping = {
        "image/jpeg": "jpg", "image/jpg": "jpg", "image/pjpeg": "jpg",
        "image/png": "png", "image/gif": "gif", "image/webp": "webp",
        "image/avif": "avif", "image/bmp": "bmp",
    }
    return mapping.get(ct, "")


def _choose_extension(url: str, content_type: str, head: bytes) -> str:
    ext = _ext_from_url(url) or _ext_from_content_type(content_type)
    if ext:
        return ext
    sniffed = _sniff_image(head)
    return sniffed if sniffed in _IMAGE_EXTS else "jpg"


def _existing_file_ok(path: Path) -> bool:
    try:
        if not path.is_file() or path.stat().st_size < _IMAGE_MIN_BYTES:
            return False
        with path.open("rb") as handle:
            head = handle.read(_HTML_HEAD_BYTES)
    except OSError:
        return False
    return not _looks_like_non_image(head, "")


def _find_existing_image(dest_dir: Path, stem: str) -> Optional[Path]:
    try:
        entries = list(dest_dir.iterdir())
    except OSError:
        return None
    pattern = re.compile(r"^" + re.escape(stem) + r"\.([A-Za-z0-9]{1,5})$")
    for entry in entries:
        if pattern.match(entry.name) and _existing_file_ok(entry):
            return entry
    return None


def _video_ext_from_url(url: str) -> str:
    """从 URL 后缀判断视频/动图输入格式（仅用于候选与转码分支，不影响图片识别）。"""
    try:
        path = urllib.parse.urlsplit(str(url or "")).path
    except ValueError:
        return ""
    suffix = os.path.splitext(urllib.parse.unquote(path))[1].lstrip(".").casefold()
    if suffix in _VIDEO_SOURCE_EXTS:
        return suffix
    return ""


def _video_ext_from_content_type(content_type: str) -> str:
    ct = (content_type or "").split(";")[0].strip().casefold()
    mapping = {
        "video/webm": "webm",
        "video/mp4": "mp4",
        "video/quicktime": "mov",
        "video/x-matroska": "mkv",
        "video/x-m4v": "m4v",
        "video/x-flv": "flv",
        "video/mpeg": "ts",
        "video/mp2t": "ts",
        "image/gif": "gif",
    }
    return mapping.get(ct, "")


def _sniff_video(head: bytes) -> str:
    """按文件魔数识别常见视频容器；WebM 与 Matroska 共用 EBML 头，靠 DocType 区分。"""
    h = bytes(head or b"")
    if h.startswith(b"\x1a\x45\xdf\xa3"):
        # EBML 头的 DocType 元素（0x4282）通常在文件前 64 字节内。
        return "webm" if b"webm" in h[:256].lower() else "mkv"
    if h[4:8] == b"ftyp":
        brand = h[8:12]
        if brand in (b"avif", b"avis"):
            return ""
        if brand == b"qt  ":
            return "mov"
        return "mp4"
    if h[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if h[:4] == b"FLV\x01":
        return "flv"
    return ""


def _find_ffmpeg() -> Optional[str]:
    """定位 ffmpeg：优先环境变量 FFMPEG_BIN，其次已知固定路径，最后 PATH。"""
    env_value = os.environ.get(_FFMPEG_ENV, "").strip().strip('"')
    if env_value:
        candidate = Path(env_value).expanduser()
        if candidate.is_file():
            return str(candidate)
        resolved = shutil.which(env_value)
        if resolved:
            return resolved
    for candidate in _FFMPEG_DEFAULT_PATHS:
        try:
            if candidate.is_file():
                return str(candidate)
        except OSError:
            continue
    return shutil.which("ffmpeg")


def _find_ffprobe() -> Optional[str]:
    """定位 ffprobe（仅用于媒体修复时的额外校验，缺失不影响 webm 魔数校验）。"""
    env_value = os.environ.get(_FFPROBE_ENV, "").strip().strip('"')
    if env_value:
        candidate = Path(env_value).expanduser()
        if candidate.is_file():
            return str(candidate)
        resolved = shutil.which(env_value)
        if resolved:
            return resolved
    for candidate in _FFPROBE_DEFAULT_PATHS:
        try:
            if candidate.is_file():
                return str(candidate)
        except OSError:
            continue
    return shutil.which("ffprobe")


def _webm_file_ok(path: Path) -> bool:
    """WebM 魔数 + DocType + 大小的快速校验（足以排除 HTML/空文件/明显残缺）。"""
    try:
        if not path.is_file() or path.stat().st_size < _VIDEO_MIN_BYTES:
            return False
        with path.open("rb") as handle:
            head = handle.read(_HTML_HEAD_BYTES)
    except OSError:
        return False
    return head.startswith(b"\x1a\x45\xdf\xa3") and b"webm" in head[:256].lower()


def _probe_video_ok(path: Path) -> bool:
    """若系统可用 ffprobe，再确认文件至少含一条可解码的视频流；否则退回魔数校验。"""
    if not _webm_file_ok(path):
        return False
    probe = _find_ffprobe()
    if not probe:
        return True
    cmd = [
        probe, "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=codec_name,width,height",
        "-of", "default=noprint_wrappers=1:nokey=0", str(path),
    ]
    kwargs: dict[str, Any] = {
        "stdin": subprocess.DEVNULL, "stdout": subprocess.PIPE, "stderr": subprocess.PIPE,
        "timeout": 25,
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        completed = subprocess.run(cmd, **kwargs)
    except (OSError, subprocess.TimeoutExpired):
        return False
    output = (completed.stdout or b"").decode("utf-8", "replace")
    return completed.returncode == 0 and "codec_name=" in output


def _video_file_ok(path: Path) -> bool:
    return _probe_video_ok(path)


def _is_video_candidate(candidate: Mapping[str, Any]) -> bool:
    if candidate.get("is_video") or candidate.get("media_type") == "video":
        return True
    # 只有明确的视频容器才走视频管线；普通 gif 图仍按图片下载（gif 只在转码输入里允许）。
    return _video_ext_from_url(str(candidate.get("_image_url") or "")) in _VIDEO_EXTS


def _find_existing_video(dest_dir: Path, stem: str) -> Optional[Path]:
    """视频统一输出 <stem>.webm；仅复用校验通过的既有文件。"""
    target = dest_dir / ("%s.webm" % stem)
    return target if _webm_file_ok(target) else None


_VIDEO_SCALE_FILTER = (
    "scale=w='if(gte(iw,ih),2*trunc(min(%d,iw)/2),-2)':"
    "h='if(gte(iw,ih),-2,2*trunc(min(%d,ih)/2))'"
    % (_VIDEO_MAX_EDGE, _VIDEO_MAX_EDGE)
)


def _convert_video_to_webm(
    src_path: Path,
    dest_dir: Path,
    ffmpeg: Optional[str] = None,
    timeout: int = _FFMPEG_TIMEOUT,
) -> tuple[Optional[Path], str]:
    """用 ffmpeg 把源视频/动图转为无声 WebM（优先 VP9，失败回退 VP8）。

    成功返回 (同目录临时 .webm 路径, "")，由调用方 os.replace 到最终文件；
    失败返回 (None, 可读原因) 且不留下任何临时输出。
    """
    binary = ffmpeg or _find_ffmpeg()
    if not binary:
        return None, "未找到 ffmpeg（请安装或设置环境变量 FFMPEG_BIN）"
    base_cmd = [
        binary, "-y", "-hide_banner", "-loglevel", "error", "-nostdin",
        "-i", str(src_path), "-an", "-sn", "-dn", "-map", "0:v:0",
        "-vf", _VIDEO_SCALE_FILTER, "-pix_fmt", "yuv420p", "-fps_mode", "vfr",
    ]
    codec_attempts = (
        ["-c:v", "libvpx-vp9", "-b:v", "0", "-crf", "32", "-row-mt", "1",
         "-deadline", "good", "-cpu-used", "4", "-threads", "2"],
        ["-c:v", "libvpx", "-b:v", "1M", "-crf", "10", "-threads", "2"],
    )
    kwargs: dict[str, Any] = {
        "stdin": subprocess.DEVNULL, "stdout": subprocess.PIPE, "stderr": subprocess.PIPE,
        "timeout": max(10, int(timeout or _FFMPEG_TIMEOUT)),
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    last_error = "未知错误"
    timed_out = False
    for codec_args in codec_attempts:
        fd, tmp_name = tempfile.mkstemp(prefix=".conv-", suffix=".webm", dir=str(dest_dir))
        os.close(fd)
        tmp_path = Path(tmp_name)
        try:
            tmp_path.unlink()
        except OSError:
            pass
        try:
            completed = subprocess.run(base_cmd + codec_args + [str(tmp_path)], **kwargs)
        except subprocess.TimeoutExpired:
            last_error = "转码超时（超过 %d 秒）" % kwargs["timeout"]
            timed_out = True
            try:
                tmp_path.unlink()
            except OSError:
                pass
            break
        except OSError as exc:
            try:
                tmp_path.unlink()
            except OSError:
                pass
            return None, "无法启动 ffmpeg：%s" % _brief_exc(exc)
        stderr_text = (completed.stderr or b"").decode("utf-8", "replace").strip()
        if completed.returncode == 0 and _webm_file_ok(tmp_path):
            return tmp_path, ""
        if stderr_text:
            compact = re.sub(r"\s+", " ", stderr_text)
            last_error = compact[-240:]
        else:
            last_error = "ffmpeg 退出码 %s" % completed.returncode
        try:
            tmp_path.unlink()
        except OSError:
            pass
        if completed.returncode == 0:
            # 返回码为 0 却没有有效产物：不再尝试其他编码器。
            break
    if timed_out:
        return None, last_error
    return None, last_error


def _download_video_candidate(
    client: _HttpClient,
    candidate: Mapping[str, Any],
    dest_dir: Path,
    stem: str,
) -> tuple[Optional[str], Optional[str]]:
    """下载视频并确保最终保存为合法 .webm（直下 WebM 或 ffmpeg 转码）。"""
    existing = _find_existing_video(dest_dir, stem)
    if existing is not None:
        return existing.name, None
    url = str(candidate.get("_image_url") or "").strip()
    if not url:
        return None, "缺少视频地址"
    if re.search(r"\.m3u8(?:$|[?#])", url, re.I) or url.casefold().split("?", 1)[0].endswith(".m3u8"):
        return None, "暂不支持 HLS（m3u8）流媒体视频"
    key = str(candidate.get("key") or "")
    download_headers = dict(candidate.get("_download_headers") or {})
    is_pixiv_candidate = (
        str(candidate.get("source") or "").casefold() == "pixiv"
        or key.casefold().startswith("pixiv_")
        or _is_pixiv_url(url)
    )
    if is_pixiv_candidate:
        download_headers = _pixiv_download_headers(download_headers)
    last_error = "视频下载失败"
    for attempt in range(3):
        response: Optional[requests.Response] = None
        tmp_path: Optional[str] = None
        try:
            try:
                response = client.get(
                    url, headers=download_headers, timeout=_VIDEO_HTTP_TIMEOUT, retries=0, stream=True
                )
            except _NetworkError as exc:
                raise _ImageDownloadError("网络错误：%s" % exc, retryable=True)
            if response.status_code != 200:
                raise _ImageDownloadError(
                    "HTTP %d" % response.status_code,
                    retryable=response.status_code in _RETRY_STATUS,
                )
            content_type = (response.headers.get("Content-Type") or "").strip()
            ct_low = content_type.casefold()
            if ct_low.startswith(("text/", "application/json", "application/xml")) or "html" in ct_low:
                raise _ImageDownloadError("返回内容不是视频（Content-Type: %s）" % content_type, retryable=True)
            fd, tmp_path = tempfile.mkstemp(prefix=".dl-", suffix=".part", dir=str(dest_dir))
            total = 0
            head = b""
            try:
                with os.fdopen(fd, "wb") as handle:
                    for chunk in response.iter_content(chunk_size=128 * 1024):
                        if not chunk:
                            continue
                        total += len(chunk)
                        if total > _VIDEO_MAX_BYTES:
                            raise _ImageDownloadError(
                                "视频超过大小上限（%dMB）" % (_VIDEO_MAX_BYTES // (1024 * 1024)),
                                retryable=False,
                            )
                        if len(head) < _HTML_HEAD_BYTES:
                            head += chunk[: _HTML_HEAD_BYTES - len(head)]
                        handle.write(chunk)
                    handle.flush()
                    os.fsync(handle.fileno())
            except _ImageDownloadError:
                raise
            except requests.RequestException as exc:
                raise _ImageDownloadError("读取视频中断（%s）" % _brief_exc(exc), retryable=True)
            except OSError as exc:
                raise _ImageDownloadError("写入临时视频失败（%s）" % exc, retryable=False)
            try:
                response.close()
            except Exception:
                pass
            response = None
            if total < _VIDEO_MIN_BYTES:
                raise _ImageDownloadError("视频过小（%d 字节，需 ≥%d 字节）" % (total, _VIDEO_MIN_BYTES), retryable=False)
            if _looks_like_non_image(head, content_type):
                raise _ImageDownloadError("返回内容不是有效视频（疑似 HTML/文本）", retryable=True)
            sniffed = _sniff_video(head)
            if sniffed == "webm" or (
                not sniffed and _video_ext_from_url(url) == "webm" and _webm_file_ok(Path(tmp_path))
            ):
                target = dest_dir / ("%s.webm" % stem)
                os.replace(tmp_path, target)
                tmp_path = None
                return target.name, None
            source_kind = sniffed or _video_ext_from_url(url) or _video_ext_from_content_type(content_type)
            if source_kind not in _VIDEO_SOURCE_EXTS:
                raise _ImageDownloadError(
                    "返回内容不是可识别的视频（格式：%s）" % (source_kind or content_type or "未知"),
                    retryable=False,
                )
            if source_kind == "m3u8":
                raise _ImageDownloadError("暂不支持 HLS（m3u8）流媒体视频", retryable=False)
            ffmpeg = _find_ffmpeg()
            if not ffmpeg:
                raise _ImageDownloadError(
                    "未找到 ffmpeg，无法将 %s 转换为 WebM（可安装 ffmpeg 或设置 FFMPEG_BIN）" % source_kind.upper(),
                    retryable=False,
                )
            converted, conv_error = _convert_video_to_webm(Path(tmp_path), dest_dir, ffmpeg=ffmpeg)
            if converted is None:
                raise _ImageDownloadError("视频转码失败：%s" % (conv_error or "未知错误"), retryable=False)
            try:
                target = dest_dir / ("%s.webm" % stem)
                os.replace(converted, target)
            except OSError as exc:
                try:
                    converted.unlink()
                except OSError:
                    pass
                raise _ImageDownloadError("保存转码视频失败：%s" % _brief_exc(exc), retryable=False)
            # 保留下载的源文件到 finally 清理。
            return target.name, None
        except _ImageDownloadError as exc:
            last_error = str(exc)
            if not exc.retryable:
                break
        except Exception as exc:  # noqa: BLE001 - 单个视频失败不拖垮整批
            last_error = _brief_exc(exc)
        finally:
            if response is not None:
                try:
                    response.close()
                except Exception:
                    pass
            if tmp_path:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
        if attempt < 2:
            time.sleep(0.7 * (attempt + 1))
    return None, last_error


def _download_candidate(
    client: _HttpClient,
    candidate: Mapping[str, Any],
    dest_dir: Path,
) -> tuple[Optional[str], Optional[str]]:
    """下载一张图片；成功返回 (filename, None)，失败返回 (None, 可读原因)。"""
    key = str(candidate.get("key") or "")
    stem = _safe_file_stem(key)
    if _is_video_candidate(candidate):
        return _download_video_candidate(client, candidate, dest_dir, stem)
    existing = _find_existing_image(dest_dir, stem)
    if existing is not None:
        return existing.name, None
    url = str(candidate.get("_image_url") or "").strip()
    if not url:
        return None, "缺少图片地址"
    download_headers = dict(candidate.get("_download_headers") or {})
    is_pixiv_candidate = (
        str(candidate.get("source") or "").casefold() == "pixiv"
        or key.casefold().startswith("pixiv_")
        or _is_pixiv_url(url)
    )
    if is_pixiv_candidate:
        # Pixiv 原图在 i.pximg.net，需要 pixiv Referer；登录 Cookie 随配置注入。
        download_headers = _pixiv_download_headers(download_headers)
    last_error = "下载失败"
    for attempt in range(3):
        response: Optional[requests.Response] = None
        tmp_path: Optional[str] = None
        try:
            try:
                response = client.get(url, headers=download_headers, timeout=_HTTP_TIMEOUT, retries=0, stream=True)
            except _NetworkError as exc:
                raise _ImageDownloadError("网络错误：%s" % exc, retryable=True)
            if response.status_code != 200:
                raise _ImageDownloadError(
                    "HTTP %d" % response.status_code,
                    retryable=response.status_code in _RETRY_STATUS,
                )
            content_type = (response.headers.get("Content-Type") or "").strip()
            fd, tmp_path = tempfile.mkstemp(prefix=".dl-", suffix=".part", dir=str(dest_dir))
            total = 0
            head = b""
            try:
                with os.fdopen(fd, "wb") as handle:
                    for chunk in response.iter_content(chunk_size=64 * 1024):
                        if not chunk:
                            continue
                        total += len(chunk)
                        if total > _IMAGE_MAX_BYTES:
                            raise _ImageDownloadError(
                                "图片超过大小上限（%dMB）" % (_IMAGE_MAX_BYTES // (1024 * 1024)),
                                retryable=False,
                            )
                        if len(head) < _HTML_HEAD_BYTES:
                            head += chunk[: _HTML_HEAD_BYTES - len(head)]
                        handle.write(chunk)
                    handle.flush()
                    os.fsync(handle.fileno())
            except _ImageDownloadError:
                raise
            except requests.RequestException as exc:
                raise _ImageDownloadError("读取图片中断（%s）" % _brief_exc(exc), retryable=True)
            except OSError as exc:
                raise _ImageDownloadError("写入临时图片失败（%s）" % exc, retryable=False)
            try:
                response.close()
            except Exception:
                pass
            response = None
            if total < _IMAGE_MIN_BYTES:
                raise _ImageDownloadError("图片过小（%d 字节，需 ≥5KB）" % total, retryable=True)
            if _looks_like_non_image(head, content_type):
                raise _ImageDownloadError("返回内容不是有效图片（疑似 HTML/文本）", retryable=True)
            ext = _choose_extension(url, content_type, head)
            target = dest_dir / ("%s.%s" % (stem, ext))
            os.replace(tmp_path, target)
            tmp_path = None
            return target.name, None
        except _ImageDownloadError as exc:
            last_error = str(exc)
            if not exc.retryable:
                break
        except Exception as exc:  # noqa: BLE001 - 单张图片失败不拖垮整批
            last_error = _brief_exc(exc)
        finally:
            if response is not None:
                try:
                    response.close()
                except Exception:
                    pass
            if tmp_path:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
        if attempt < 2:
            time.sleep(0.7 * (attempt + 1))
    return None, last_error


def _public_work(candidate: Mapping[str, Any], image_rel: str) -> dict[str, Any]:
    work = {key: value for key, value in candidate.items() if not str(key).startswith("_")}
    work["image"] = image_rel
    work["thumb"] = image_rel
    return work


def _download_candidates(
    client: _HttpClient,
    candidates: list[dict[str, Any]],
    artist_id: str,
    media_dir: Path,
    source_label: str,
    phase: str,
    reporter: _Reporter,
) -> tuple[list[dict[str, Any]], list[str]]:
    """并发 4 下载候选图片，返回 (成功作品列表[按候选顺序], 失败汇总错误)。"""
    total = len(candidates)
    if total == 0:
        return [], []
    dest_dir = media_dir / "crawler" / artist_id
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return [], ["创建图片目录失败：%s" % exc]
    tasks: list[Callable[[], Any]] = []
    for candidate in candidates:
        tasks.append(
            lambda candidate=candidate: _download_candidate(client, candidate, dest_dir)  # type: ignore[misc]
        )
    reporter.emit(phase, 0, total, "%s：下载图片 0/%d" % (source_label, total))
    pairs = _parallel(
        tasks,
        workers=4,
        on_done=lambda done, count, _index: reporter.emit(
            phase, done, count, "%s：下载图片 %d/%d" % (source_label, done, count)
        ),
    )
    works: list[Optional[dict[str, Any]]] = [None] * total
    failures: list[tuple[str, str]] = []
    for index, (status, value) in enumerate(pairs):
        key = str(candidates[index].get("key") or "")
        if status == "err":
            failures.append((key, _brief_exc(value)))
            continue
        filename, error = value
        if not filename:
            failures.append((key, error or "下载失败"))
            continue
        image_rel = "images/crawler/%s/%s" % (artist_id, filename)
        works[index] = _public_work(candidates[index], image_rel)
    errors: list[str] = []
    if failures:
        errors.append(_format_item_errors("图片下载失败", failures))
    return [work for work in works if work is not None], errors


def _chrome_bridge_ready() -> bool:
    """Chrome 扩展心跳在线时才走 Chrome 采集；模块缺失/异常均视为不可用。"""
    if _chrome_bridge is None:
        return False
    try:
        return bool(_chrome_bridge.is_available())
    except Exception:  # noqa: BLE001 - 弹窗/状态读取异常不应拖垮旧直连
        return False


def _chrome_work_tags(work: Mapping[str, Any]) -> list[str]:
    raw = work.get("tags")
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list):
        return []
    tags: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            continue
        tag = re.sub(r"\s+", " ", _html_mod.unescape(item)).strip()[:80]
        if tag and tag.casefold() not in seen:
            seen.add(tag.casefold())
            tags.append(tag)
    return tags[:24]


def _chrome_work_is_sensitive(work: Mapping[str, Any]) -> bool:
    """Chrome 返回的敏感评级/标题/标签统一按现有 safe_mode 规则过滤。"""
    title = str(work.get("title") or "")
    tags = _chrome_work_tags(work)
    if _is_sensitive(" ".join([title] + tags)):
        return True
    rating = str(work.get("rating") or "").strip().casefold()
    if rating in ("sensitive", "explicit", "r18", "r-18", "restricted", "nsfw", "adult"):
        return True
    if work.get("possibly_sensitive") or work.get("is_sensitive"):
        return True
    return _to_int(work.get("xRestrict"), 0) != 0


def _chrome_candidate_key(platform: str, work: Mapping[str, Any], index: int, handle: str = "") -> str:
    """生成全站唯一的 work key；Pixiv 多图页按 `_p<idx>` 展开，X 每图一个 key。"""
    raw_key = str(work.get("key") or "").strip()
    raw_id = str(work.get("work_id") or work.get("id") or "").strip()
    tweet_id = str(work.get("tweet_id") or work.get("tweetId") or "").strip()
    if platform == "pixiv":
        prefix = "pixiv_"
        if raw_key.startswith(prefix):
            return raw_key
        if raw_id.startswith(prefix):
            return raw_id
        base = raw_id or ("%s_%d" % (raw_key or "pixiv", index + 1))
        page_count = _to_int(work.get("page_count") or work.get("album_count"), 1)
        if page_count > 1:
            album_index = _to_int(
                work.get("album_index"),
                max(0, _to_int(work.get("media_index"), index + 1) - 1),
            )
            return "pixiv_%s_p%d" % (base, album_index)
        return "pixiv_%s" % base
    prefix = "twitter_"
    if raw_key.startswith(prefix):
        return raw_key
    if raw_id.startswith(prefix):
        return raw_id
    if not tweet_id:
        match = re.match(r"(\d+)", raw_id)
        tweet_id = match.group(1) if match else ""
    media_index = _to_int(work.get("media_index"), index + 1)
    if tweet_id:
        return "twitter_%s_%d" % (tweet_id, media_index)
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", raw_id or handle or "x").strip("_") or "x"
    return "twitter_%s_%d" % (stem, index + 1)


def _pixiv_base_ids(works: Iterable[Any]) -> set[str]:
    """旧 Pixiv 作品的基础 illust ID 集合（多图页 pixiv_<id>_pN 归一到 <id>）。"""
    out: set[str] = set()
    for work in works or []:
        if not isinstance(work, Mapping):
            continue
        text = " ".join(
            str(work.get(field) or "")
            for field in ("key", "work_id", "url", "album_id", "image", "thumb")
        )
        for match in re.finditer(r"(?:pixiv_|/artworks/)(\d+)", text, re.I):
            out.add(match.group(1))
    return out


def _crawl_chrome_source(
    client: _HttpClient,
    platform: str,
    configured: list[str],
    artist_id: str,
    media_dir: Path,
    safe_mode: bool,
    limit: int,
    reporter: _Reporter,
    data_dir: Optional[Path] = None,
    cancel_event: Optional[Any] = None,
    since: str = "",
    previous_identities: Optional[set[str]] = None,
    known_ids: Optional[set[str]] = None,
) -> tuple[list[dict[str, Any]], list[str], str, bool]:
    """task-57：X/Pixiv 的 Chrome 登录态采集来源。

    * Chrome 已经在线时，collect 失败直接报错，不回退匿名 FxTwitter/Pixiv 直连。
    * 下载仍复用 `_download_candidates`（全局单线程 + 限速），产物结构与旧来源一致。
    * 图片上限：X 最多 120 张、Pixiv 最多 500 张（全量 ID 模式），同时尊重 max_works/limit。
    """
    label = "Twitter/X" if platform == "twitter" else "Pixiv"
    errors: list[str] = []
    notes: list[str] = []
    all_works: list[dict[str, Any]] = []
    partial = False
    skipped_sensitive = 0
    if not _chrome_bridge_ready():
        return [], ["Chrome 登录态采集通道未连接，无法使用 Chrome 采集。"], "", True
    hard_cap = 120 if platform == "twitter" else 500
    try:
        requested_limit = int(limit or 0)
    except (TypeError, ValueError):
        requested_limit = 0
    max_images = min(requested_limit, hard_cap) if requested_limit > 0 else hard_cap
    if max_images <= 0:
        max_images = hard_cap
    try:
        cookie = str(_chrome_bridge.get_cookie(platform) or "")
    except Exception:  # noqa: BLE001 - Cookie 读取失败仍可尝试下载公开图
        cookie = ""
    if not cookie:
        try:
            cookie = str(_crawler_auth.get_cookie(platform) or "")
        except Exception:  # noqa: BLE001
            cookie = ""
    handles = [str(item).lstrip("@").strip() for item in configured] if platform == "twitter" else []
    for raw_target in configured:
        if len(all_works) >= max_images:
            break
        remaining = max_images - len(all_works)
        if platform == "pixiv":
            uid = str(raw_target).strip()
            bridge_target = {
                "platform": "pixiv",
                "id": uid,
                "profile_url": "https://www.pixiv.net/users/%s" % uid,
            }
            handle = ""
        else:
            handle = str(raw_target).lstrip("@").strip()
            bridge_target = {
                "platform": "twitter",
                "id": handle,
                "profile_url": "https://x.com/%s" % handle,
            }
        reporter.emit(platform, 0, 0, "%s：Chrome 登录态采集 @%s…" % (label, handle) if platform == "twitter" else "%s：Chrome 登录态采集用户 %s…" % (label, bridge_target["id"]))
        try:
            data = _chrome_bridge.collect(
                platform,
                bridge_target,
                mode="crawl",
                limit=remaining,
                timeout=300,
                include_r18=not safe_mode,
                cancel_event=cancel_event,
                since=str(since or ""),
                known_ids=sorted(known_ids) if (platform == "pixiv" and known_ids) else None,
            )
        except Exception as exc:  # noqa: BLE001 - Chrome 已连接但失败：记错误、绝不匿名回退
            cancelled_cls = getattr(_chrome_bridge, "ChromeBridgeCancelled", ())
            if cancelled_cls and isinstance(exc, cancelled_cls):
                raise CrawlCancelled("抓取已取消。") from exc
            errors.append("%s：Chrome 登录态采集失败：%s" % (label, str(exc).strip()[:240] or _brief_exc(exc)))
            partial = True
            continue
        if not isinstance(data, Mapping):
            errors.append("%s：Chrome 登录态采集返回格式异常。" % label)
            partial = True
            continue
        reported_platform = str(data.get("platform") or platform).strip().casefold()
        if reported_platform != platform:
            errors.append("%s：Chrome 登录态采集返回的平台不匹配（%s）。" % (label, reported_platform))
            partial = True
            continue
        if data.get("partial"):
            partial = True
        user = data.get("user") if isinstance(data.get("user"), Mapping) else {}
        raw_works = data.get("works") if isinstance(data.get("works"), list) else []
        bridge_errors = data.get("errors") if isinstance(data.get("errors"), list) else []
        bridge_note = str(data.get("note") or "").strip()
        if bridge_errors:
            detail = "；".join(str(item).strip()[:160] for item in bridge_errors[:3] if str(item).strip())
            if detail:
                errors.append("%s：Chrome 采集部分失败：%s" % (label, detail))
                partial = True
        if bridge_note:
            notes.append("%s：%s" % (label, bridge_note[:240]))
        if platform == "twitter" and data_dir is not None and user:
            # task-55：Chrome 取回的 X 资料同样记录关联链接 sidecar（绝不自动抓取/合并）。
            try:
                _crawl_links.record_twitter_profile(
                    Path(data_dir),
                    artist_id,
                    handle,
                    dict(user),
                    exclude_handles=list(handles),
                )
            except Exception:  # noqa: BLE001 - sidecar 失败不影响作品
                pass
        author_name = str(
            user.get("name")
            or user.get("screen_name")
            or user.get("handle")
            or (("@" + handle) if handle else "")
            or user.get("id")
            or ""
        ).strip()
        if not author_name:
            author_name = ("@" + handle) if handle else ("Pixiv 用户 %s" % bridge_target["id"])
        referer = "https://www.pixiv.net/" if platform == "pixiv" else "https://x.com/"
        headers = {
            "User-Agent": _UA,
            "Referer": referer,
            "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
        }
        if cookie:
            headers["Cookie"] = cookie
        candidates: list[dict[str, Any]] = []
        seen_keys: set[str] = set()
        for index, raw_work in enumerate(raw_works):
            if len(candidates) >= remaining:
                break
            if not isinstance(raw_work, Mapping):
                continue
            if str(raw_work.get("media_type") or "").strip().casefold() == "video":
                continue
            image_url = ""
            for field in ("image_url", "original_url", "thumb_url"):
                value = str(raw_work.get(field) or "").strip()
                if value.lower().startswith(("http://", "https://")):
                    image_url = value
                    break
            if not image_url:
                continue
            title = re.sub(r"\s+", " ", _html_mod.unescape(str(raw_work.get("title") or ""))).strip()
            tags = _chrome_work_tags(raw_work)
            if safe_mode and _chrome_work_is_sensitive(raw_work):
                skipped_sensitive += 1
                continue
            key = _chrome_candidate_key(platform, raw_work, index, handle)
            duplicate_n = 1
            base_key = key
            while key in seen_keys:
                duplicate_n += 1
                key = "%s_%d" % (base_key, duplicate_n)
            seen_keys.add(key)
            raw_id = str(raw_work.get("work_id") or raw_work.get("id") or "").strip()
            work_id = raw_id or key
            tweet_id = str(raw_work.get("tweet_id") or raw_work.get("tweetId") or "").strip()
            if not tweet_id and platform == "twitter":
                match = re.search(r"(\d{5,})", raw_id or key)
                tweet_id = match.group(1) if match else ""
            if not title:
                title = (
                    ("Pixiv 作品 %s" % str(raw_work.get("id") or key)) if platform == "pixiv"
                    else ("Twitter 作品 %s" % (tweet_id or key))
                )
            title = title[:200]
            work_url = str(raw_work.get("url") or "").strip()
            if not work_url:
                if platform == "pixiv":
                    id_match = re.search(r"pixiv_(\d+)", key)
                    pixiv_id = id_match.group(1) if id_match else (tweet_id or work_id)
                    work_url = "https://www.pixiv.net/artworks/%s" % pixiv_id
                else:
                    work_url = "https://x.com/%s/status/%s" % (handle, tweet_id or work_id)
            page_count = _to_int(raw_work.get("page_count") or raw_work.get("album_count"), 1) or 1
            media_index = _to_int(raw_work.get("media_index"), index + 1)
            x_restrict = _to_int(raw_work.get("xRestrict"), 0)
            rating = str(raw_work.get("rating") or "").strip().casefold()
            if rating not in ("safe", "sensitive", "explicit", "unknown", ""):
                rating = ""
            if not rating:
                rating = {0: "safe", 1: "sensitive", 2: "explicit"}.get(x_restrict, "unknown")
            candidate: dict[str, Any] = {
                "key": key,
                "work_id": work_id,
                "source": platform,
                "title": title,
                "url": work_url,
                "original_url": image_url,
                "author": author_name,
                "tags": tags,
                "created_at": str(
                    raw_work.get("created_at") or raw_work.get("create_date") or raw_work.get("createDate") or ""
                ),
                "rating": rating,
                "likes": _to_int(raw_work.get("likes")),
                "bookmarks": _to_int(raw_work.get("bookmarks")),
                "replies": _to_int(raw_work.get("replies")),
                "reposts": _to_int(raw_work.get("reposts") or raw_work.get("retweets")),
                "views": _to_int(raw_work.get("views")),
                "width": _to_int(raw_work.get("width")),
                "height": _to_int(raw_work.get("height")),
                "page_count": page_count,
                "media_index": media_index,
                "_image_url": image_url,
                "_download_headers": dict(headers),
            }
            if platform == "pixiv":
                id_match = re.search(r"pixiv_(\d+)", key)
                default_album_id = id_match.group(1) if id_match else re.sub(r"_p\d+$", "", work_id)
                album_index = _to_int(raw_work.get("album_index"), max(0, media_index - 1))
                album_id = str(raw_work.get("album_id") or default_album_id or work_id)
                candidate["album_id"] = album_id
                candidate["album_index"] = album_index
                candidate["album_count"] = page_count
                candidate["is_album"] = bool(page_count > 1)
            else:
                if tweet_id:
                    candidate["tweet_id"] = tweet_id
                for extra_key in ("album_id", "album_index", "album_count", "is_album"):
                    if extra_key in raw_work:
                        candidate[extra_key] = raw_work.get(extra_key)
                if raw_work.get("possibly_sensitive"):
                    candidate["rating"] = "sensitive"
            # 增量预过滤：早于截止日/边界同身份的旧作品在下载前就丢弃，避免更新时重复下载
            # 与触发平台限流；与 _filter_incremental_new 的规则保持一致。
            # Pixiv 全量 ID 模式：known_ids 过滤已收录作品，旧缺失作品（早于 since）必须保留，
            # 因此跳过日期预过滤；X 等其它来源仍沿用日期预过滤。
            if since and not (platform == "pixiv" and known_ids):
                created = _work_date_utc(candidate)
                ident = _work_identity(candidate)
                prev_ids = previous_identities or set()
                if created:
                    if created < since or (created == since and ident in prev_ids):
                        continue
                elif ident in prev_ids:
                    continue
            candidates.append(candidate)
        if not candidates:
            if skipped_sensitive:
                notes.append("%s：安全模式过滤了 %d 件敏感作品，未留下可抓取作品" % (label, skipped_sensitive))
            elif not bridge_errors:
                notes.append("%s：Chrome 登录态采集未返回可抓取作品" % label)
            reporter.emit(platform, 0, 0, "%s：Chrome 登录态采集未取得可抓取作品" % label)
            continue
        reporter.emit(platform, 0, len(candidates), "%s：读取 Chrome 采集媒体 0/%d" % (label, len(candidates)))
        works, download_errors = _download_candidates(
            client, candidates, artist_id, media_dir, label, platform, reporter
        )
        if download_errors:
            errors.extend("%s：%s" % (label, text) for text in download_errors)
        all_works.extend(works)
        reporter.emit(
            platform,
            len(all_works),
            len(all_works),
            "%s：Chrome 采集完成 %d 件" % (label, len(works)),
        )
    note = "；".join(text for text in notes if text)
    if not all_works and not errors and not note:
        note = "%s：Chrome 登录态采集未获取到可抓取作品" % label
    return all_works, errors, note, bool(partial or errors)


def _atomic_write_json(path: Path, data: Any) -> None:
    """同目录临时文件 → fsync → os.replace 原子写 JSON。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(str(tmp_path), str(path))
        tmp_path = None
        try:
            dir_fd = os.open(str(path.parent), os.O_RDONLY)
        except OSError:
            dir_fd = None
        if dir_fd is not None:
            try:
                os.fsync(dir_fd)
            except OSError:
                pass
            finally:
                os.close(dir_fd)
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink()
            except OSError:
                pass


# ---------------------------------------------------------------------------
# Pixiv
# ---------------------------------------------------------------------------
def _pixiv_tags(body: Mapping[str, Any]) -> list[str]:
    tags_obj = body.get("tags")
    entries: Any = tags_obj.get("tags") if isinstance(tags_obj, Mapping) else tags_obj
    if not isinstance(entries, list):
        return []
    tags: list[str] = []
    seen: set[str] = set()
    for entry in entries:
        raw: Any = None
        if isinstance(entry, Mapping):
            raw = entry.get("tag") if entry.get("tag") is not None else entry.get("name")
        elif isinstance(entry, str):
            raw = entry
        if not isinstance(raw, str):
            continue
        tag = raw.strip()
        if not tag or tag.casefold() in seen:
            continue
        seen.add(tag.casefold())
        tags.append(tag)
    return tags


_PIXIV_URL_KEYS = ("original", "regular", "small", "thumb", "mini")
_PIXIV_PAGE_TOKEN_RE = re.compile(
    r"(?i)(_p)0(?=(?:_[A-Za-z0-9]+)?\.(?:jpe?g|png|gif|webp|avif|bmp)(?=$|[?#]))"
)
_PIXIV_PAGE_TOKEN_BARE_RE = re.compile(r"(?i)(_p)0(?=$|[?#])")


def _pixiv_page_url(url: str, page_index: int) -> str:
    """把 Pixiv 第 0 页图片地址改写为第 page_index 页（p0 → p1、p2…）。

    仅改写文件名中的 ``_p0`` 页码标记，保留目录、扩展名（含 ``_master1200``
    等质量后缀）和查询串；无法识别页码时，第 0 页原样返回，其余页返回空串，
    避免拼出并不存在的图片地址。
    """
    text = str(url or "").strip()
    if not text or page_index <= 0:
        return text
    for pattern in (_PIXIV_PAGE_TOKEN_RE, _PIXIV_PAGE_TOKEN_BARE_RE):
        rewritten, count = pattern.subn(lambda match: match.group(1) + str(page_index), text, count=1)
        if count:
            return rewritten
    return ""


def _pixiv_page_variant_urls(urls: Any, page_index: int) -> tuple[str, str]:
    """按 original → regular → small → thumb → mini 为单页选择地址。

    返回 ``(下载地址, original_url)``；若该页没有 original，则 original_url
    退回所选地址。不同质量档位的页码标记分别改写，避免原始地址缺失时无法翻页。
    """
    selected = ""
    original = ""
    if isinstance(urls, Mapping):
        for url_key in _PIXIV_URL_KEYS:
            value = urls.get(url_key)
            if not (isinstance(value, str) and value.strip().lower().startswith("http")):
                continue
            page_url = _pixiv_page_url(value.strip(), page_index)
            if not page_url:
                continue
            if not selected:
                selected = page_url
            if url_key == "original" and not original:
                original = page_url
    return selected, original or selected


def _pixiv_detail(client: _HttpClient, illust_id: str, safe_mode: bool) -> Optional[dict[str, Any]]:
    try:
        payload = _get_json(
            client,
            "%s/ajax/illust/%s" % (_PIXIV_BASE, illust_id),
            headers=_pixiv_json_headers(),
            params={"lang": "zh"},
            label="作品 %s 详情" % illust_id,
            retries=2,
        )
        if payload.get("error"):
            raise _SourceError(str(payload.get("message") or "接口返回错误").strip()[:200])
        body = payload.get("body")
        if not isinstance(body, Mapping):
            raise _SourceError("详情返回格式异常（缺少 body）")
        raw_id = str(body.get("illustId") or body.get("id") or illust_id).strip()
        if not raw_id.isdigit():
            raw_id = illust_id
        x_restrict = _to_int(body.get("xRestrict"), 0)
        title = str(body.get("illustTitle") or body.get("title") or "").strip() or ("Pixiv #%s" % raw_id)
        description = str(body.get("description") or body.get("caption") or "").strip()
        tags = _pixiv_tags(body)
        if safe_mode and (x_restrict != 0 or _is_sensitive(" ".join([title, description] + tags))):
            return None
        urls = body.get("urls")
        declared_pages = _to_int(body.get("pageCount"), 1)
        if declared_pages < 1:
            declared_pages = 1
        declared_pages = min(declared_pages, _PIXIV_MAX_PAGES)
        page_specs: list[tuple[str, str]] = []
        for page_index in range(declared_pages):
            selected_url, original_url = _pixiv_page_variant_urls(urls, page_index)
            if not selected_url:
                break
            page_specs.append((selected_url, original_url))
        if not page_specs:
            raise _SourceError("没有可下载的图片地址")
        page_count = len(page_specs)
        rating = {0: "safe", 1: "sensitive", 2: "explicit"}.get(x_restrict, "unknown")
        user_name = str(body.get("userName") or "").strip() or ("Pixiv 用户 %s" % raw_id)
        base: dict[str, Any] = {
            "key": "pixiv_%s" % raw_id,
            "work_id": raw_id,
            "source": "pixiv",
            "title": title,
            "url": "%s/artworks/%s" % (_PIXIV_BASE, raw_id),
            "original_url": "",
            "author": user_name,
            "tags": list(tags),
            "created_at": _iso_to_utc(body.get("createDate"), timezone.utc),
            "rating": rating,
            "likes": _to_int(body.get("likeCount")),
            "bookmarks": _to_int(body.get("bookmarkCount")),
            "replies": 0,
            "reposts": 0,
            "views": _to_int(body.get("viewCount")),
            "width": _to_int(body.get("width")),
            "height": _to_int(body.get("height")),
            "page_count": page_count,
            "album_id": raw_id,
            "album_index": page_index,
            "album_count": page_count,
            "is_album": bool(page_count > 1),
        }
        page_candidates: list[dict[str, Any]] = []
        for page_index, (image_url, original_url) in enumerate(page_specs):
            candidate = dict(base)
            candidate["tags"] = list(tags)
            candidate["original_url"] = original_url
            candidate["_image_url"] = image_url
            candidate["_download_headers"] = {
                "User-Agent": _UA,
                "Referer": _PIXIV_BASE + "/",
                "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
            }
            if page_count > 1:
                # 多图帖每页拆成独立 work：key / work_id 都必须逐页唯一，
                # 否则下载组装会把多页压成一张。_p<index> 与 Pixiv 文件名的
                # 0 基页码一致；media_index 按其他多图来源约定从 1 开始。
                candidate["key"] = "pixiv_%s_p%d" % (raw_id, page_index)
                candidate["work_id"] = "%s_p%d" % (raw_id, page_index)
                candidate["media_index"] = page_index + 1
            candidate["album_id"] = raw_id
            candidate["album_index"] = page_index
            candidate["album_count"] = page_count
            candidate["is_album"] = bool(page_count > 1)
            page_candidates.append(candidate)
        primary = dict(page_candidates[0])
        if len(page_candidates) > 1:
            # 保持 _pixiv_detail 对单页/旧调用返回 dict 的兼容；多图页列表通过
            # 私有字段交给 _crawl_pixiv_source 展开，_public_work 会剥离。
            primary["_page_candidates"] = page_candidates
        return primary
    except _SourceError as exc:
        raise _SourceError("作品 %s：%s" % (illust_id, exc)) from exc
    except Exception as exc:  # noqa: BLE001 - 单作品解析异常转成可读错误
        raise _SourceError("作品 %s：%s" % (illust_id, _brief_exc(exc))) from exc


def _crawl_pixiv_source(
    client: _HttpClient,
    targets: list[str],
    artist_id: str,
    media_dir: Path,
    safe_mode: bool,
    limit: int,
    reporter: _Reporter,
) -> tuple[list[dict[str, Any]], list[str], str, bool]:
    errors: list[str] = []
    candidate_ids: list[str] = []
    seen_ids: set[str] = set()
    note = ""

    for target in targets:
        if len(candidate_ids) >= limit:
            break
        reporter.emit("pixiv", 0, 0, "Pixiv：获取用户 %s 的作品列表…" % target)
        try:
            payload = _get_json(
                client,
                "%s/ajax/user/%s/profile/all" % (_PIXIV_BASE, target),
                headers=_pixiv_json_headers(),
                params={"lang": "zh"},
                label="用户 %s 作品列表" % target,
                retries=2,
            )
        except _SourceError as exc:
            errors.append(str(exc))
            continue
        if payload.get("error"):
            errors.append(
                "用户 %s：%s" % (target, str(payload.get("message") or "接口返回错误").strip()[:200])
            )
            continue
        body = payload.get("body")
        if not isinstance(body, Mapping):
            errors.append("用户 %s：作品列表返回格式异常（缺少 body）" % target)
            continue
        ids: list[str] = []
        for group_name in ("illusts", "manga"):
            group = body.get(group_name)
            if isinstance(group, Mapping):
                for key, value in group.items():
                    found = ""
                    if isinstance(value, Mapping):
                        raw = value.get("id") or value.get("illustId")
                        if raw is not None:
                            found = str(raw).strip()
                    if not found and isinstance(key, str) and key.strip().isdigit():
                        found = key.strip()
                    if found.isdigit():
                        ids.append(found)
            elif isinstance(group, list):
                for value in group:
                    raw: Any = None
                    if isinstance(value, Mapping):
                        raw = value.get("id") or value.get("illustId")
                    elif isinstance(value, (str, int)) and not isinstance(value, bool):
                        raw = value
                    if raw is not None and str(raw).strip().isdigit():
                        ids.append(str(raw).strip())
        added = 0
        for illust_id in ids:
            if illust_id in seen_ids:
                continue
            if len(candidate_ids) >= limit:
                break
            seen_ids.add(illust_id)
            candidate_ids.append(illust_id)
            added += 1
        if added == 0 and not ids:
            reporter.emit("pixiv", 0, 0, "Pixiv：用户 %s 没有公开作品" % target)

    total = len(candidate_ids)
    if total == 0:
        if not errors and targets:
            note = "Pixiv 未获取到可抓取的公开作品（标签/用户可能没有公开插画，或在安全模式下被全部过滤）"
        reporter.emit("pixiv", 0, 0, "Pixiv：没有可抓取的作品")
        return [], errors, note, bool(errors)

    reporter.emit("pixiv", 0, total, "Pixiv：读取作品详情 0/%d" % total)
    tasks = [
        (lambda illust_id=illust_id: _pixiv_detail(client, illust_id, safe_mode))
        for illust_id in candidate_ids
    ]
    pairs = _parallel(
        tasks,
        workers=4,
        on_done=lambda done, count, _index: reporter.emit(
            "pixiv", done, count, "Pixiv：读取作品详情 %d/%d" % (done, count)
        ),
    )
    metadata: list[dict[str, Any]] = []
    failures: list[tuple[str, str]] = []
    filtered = 0
    for index, (status, value) in enumerate(pairs):
        illust_id = candidate_ids[index]
        if status == "err":
            reason = str(value) if isinstance(value, _SourceError) else _brief_exc(value)
            failures.append((illust_id, reason))
            continue
        if value is None:
            filtered += 1
            continue
        metadata.append(value)
    if failures:
        errors.append(_format_item_errors("Pixiv 作品详情获取失败", failures))

    # 多图帖：详情返回的每个候选都携带逐页的 _page_candidates。把每一页展开成
    # 独立下载候选（单页作品没有该字段，保持原样），由 _download_candidates
    # 逐页并发下载、逐页记录失败，任何一页失败都不会丢掉同帖其它页。
    expanded_candidates: list[dict[str, Any]] = []
    for candidate in metadata:
        page_candidates = candidate.get("_page_candidates")
        if isinstance(page_candidates, list) and page_candidates:
            expanded_candidates.extend(
                page for page in page_candidates if isinstance(page, dict)
            )
        else:
            expanded_candidates.append(candidate)

    works, download_errors = _download_candidates(
        client, expanded_candidates, artist_id, media_dir, "Pixiv", "pixiv", reporter
    )
    errors.extend(download_errors)
    if metadata and not works and not errors:
        # 候选都有图片地址却一个都没下成时，download 函数会给出错误；这里只是防御。
        errors.append("Pixiv 图片全部下载失败")
    if not works and not errors:
        note = "Pixiv 未获取到可抓取作品"
        if filtered:
            note = "Pixiv：%d 件作品被安全模式过滤，未获取到可抓取作品" % filtered
        reporter.emit("pixiv", 0, 0, note)
    elif works:
        reporter.emit(
            "pixiv",
            len(works),
            len(works),
            "Pixiv：完成 %d 件作品" % len(works) + ("（%d 条错误）" % len(errors) if errors else ""),
        )
    else:
        reporter.emit("pixiv", 0, 0, "Pixiv：未获取到可用作品")
    return works, errors, note, bool(errors)


# ---------------------------------------------------------------------------
# Twitter / X（FxTwitter API；statuses → /media → count=6 预览 → profile 兜底）
# ---------------------------------------------------------------------------
_TW_PHOTO_DOWNLOAD_HEADERS = {
    "User-Agent": _UA,
    "Referer": "https://x.com/",
    "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
}


def _tw_api_call(
    client: _HttpClient,
    base: str,
    handle: str,
    endpoint: str,
    count: int,
    cursor: Optional[str],
    headers: Mapping[str, str],
    retries: int = 0,
    backoff: float = 1.0,
    timeout: tuple[int, int] = _HTTP_TIMEOUT,
) -> tuple[Optional[dict[str, Any]], Optional[str]]:
    url = "%s/2/profile/%s/%s" % (base, urllib.parse.quote(handle, safe=""), endpoint)
    params: dict[str, Any] = {"count": int(count)}
    if cursor:
        params["cursor"] = cursor
    response: Optional[requests.Response] = None
    try:
        try:
            response = client.get(
                url, headers=headers, params=params, retries=retries, backoff=backoff, timeout=timeout
            )
        except _NetworkError as exc:
            reason = str(exc).split(":", 1)[0].strip() or "网络错误"
            return None, "网络错误（%s）" % reason
        if response.status_code != 200:
            return None, "HTTP %d" % response.status_code
        text = _response_text(response)
        try:
            data = json.loads(text)
        except ValueError:
            return None, "返回的不是有效 JSON"
        if not isinstance(data, dict):
            return None, "返回格式异常"
        code = data.get("code")
        if code is not None and _to_int(code, 200) != 200:
            message = str(data.get("message") or "").strip()[:120]
            return None, "接口错误 code=%s%s" % (code, ("：" + message) if message else "")
        results = data.get("results")
        if not isinstance(results, list):
            return None, "响应缺少 results"
        return data, None
    finally:
        if response is not None:
            try:
                response.close()
            except Exception:
                pass


def _tw_collect(
    client: _HttpClient,
    base: str,
    handle: str,
    endpoint: str,
    count: int,
    headers: Mapping[str, str],
    *,
    retries: int = 0,
    backoff: float = 1.0,
    timeout: tuple[int, int] = _HTTP_TIMEOUT,
    max_pages: int = _TW_MAX_PAGES,
) -> tuple[list[dict[str, Any]], Optional[int], Optional[str]]:
    """尽力翻页收集 results；返回 (results, author 的 statuses/media_count 提示, error)。

    error 为 None 表示至少成功拿到一页（允许 0 条）。已见 ID 与 cursor 用于防止循环；
    count 不保证严格截断，若已拿到 author.media_count/statuses 提示数量则提前停止。
    """
    all_results: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    seen_cursors: set[str] = set()
    cursor: Optional[str] = None
    hint: Optional[int] = None
    pages = 0
    last_error: Optional[str] = None
    while pages < max(1, int(max_pages)):
        payload, error = _tw_api_call(
            client, base, handle, endpoint, count, cursor, headers, retries, backoff, timeout
        )
        if error:
            last_error = error
            break
        pages += 1
        assert payload is not None
        page_results = payload.get("results")
        if not isinstance(page_results, list) or not page_results:
            last_error = None
            break
        new_count = 0
        for item in page_results:
            if not isinstance(item, Mapping):
                continue
            raw_id = item.get("id")
            item_id = str(raw_id) if raw_id is not None else ""
            if item_id and item_id in seen_ids:
                continue
            if item_id:
                seen_ids.add(item_id)
            all_results.append(dict(item))
            new_count += 1
            if hint is None:
                author = item.get("author")
                if isinstance(author, Mapping):
                    hint_key = "media_count" if endpoint == "media" else "statuses"
                    raw_hint = author.get(hint_key)
                    if raw_hint is not None:
                        hint = _to_int(raw_hint, -1)
                        if hint < 0:
                            hint = None
        if new_count == 0:
            last_error = None
            break
        if hint is not None and len(all_results) >= hint:
            last_error = None
            break
        cursor_obj = payload.get("cursor")
        next_cursor: Optional[str] = None
        if isinstance(cursor_obj, Mapping):
            raw_cursor = cursor_obj.get("bottom")
            if isinstance(raw_cursor, str) and raw_cursor.strip():
                next_cursor = raw_cursor.strip()
        if not next_cursor or next_cursor in seen_cursors:
            last_error = None
            break
        seen_cursors.add(next_cursor)
        cursor = next_cursor
    # 若在翻页中途失败但已拿到部分结果，调用方应知道不完整：把错误一并返回。
    if last_error and all_results:
        return all_results, hint, "翻页中断（已获取 %d 条）：%s" % (len(all_results), last_error)
    if last_error:
        return [], hint, last_error
    return all_results, hint, None


def _tw_try_chain(
    client: _HttpClient,
    handle: str,
    endpoint: str,
    count: int,
    specs: list[tuple[str, str, Mapping[str, str], int, float, tuple[int, int]]],
) -> tuple[bool, list[dict[str, Any]], Optional[int], list[str], Optional[str]]:
    """依次尝试端点/UA/镜像；即便最终失败，也保留翻页中断前拿到的最大部分结果。"""
    failures: list[str] = []
    best_results: list[dict[str, Any]] = []
    best_hint: Optional[int] = None
    best_error: Optional[str] = None
    for label, base, headers, retries, backoff, timeout in specs:
        results, hint, error = _tw_collect(
            client, base, handle, endpoint, count, headers,
            retries=retries, backoff=backoff, timeout=timeout,
        )
        if error is None:
            return True, results, hint, failures, None
        failures.append("%s %s" % (label, error))
        if results and len(results) > len(best_results):
            best_results, best_hint, best_error = results, hint, error
    return False, best_results, best_hint, failures, best_error


def _tw_profile(
    client: _HttpClient, handle: str
) -> tuple[Optional[dict[str, Any]], Optional[str], list[str]]:
    failures: list[str] = []
    quoted = urllib.parse.quote(handle, safe="")
    attempts = [
        ("profile 主端点", "%s/2/profile/%s" % (_FX_BASE, quoted), _TW_HEADERS, (8, 20)),
        # FxTwitter 的 /2 路径偶发整体 404（约数十秒），但 v1 资料接口仍能返回 200，
        # 因此保留 v1 作为账号存在性/预览兜底，避免把真实账号误报为不存在。
        ("profile v1 兜底", "%s/%s" % (_FX_BASE, quoted), _TW_HEADERS, (8, 20)),
        ("profile 备用 UA", "%s/2/profile/%s" % (_FX_BASE, quoted), _TW_HEADERS_ALT, (8, 20)),
        ("profile 镜像", "%s/2/profile/%s" % (_FX_MIRROR, quoted), _TW_HEADERS, (8, 15)),
    ]
    for label, url, headers, timeout in attempts:
        response: Optional[requests.Response] = None
        try:
            try:
                response = client.get(url, headers=headers, timeout=timeout, retries=0)
            except _NetworkError as exc:
                reason = str(exc).split(":", 1)[0].strip() or "网络错误"
                failures.append("%s 网络错误（%s）" % (label, reason))
                continue
            if response.status_code == 404:
                failures.append("%s HTTP 404" % label)
                if label == "profile v1 兜底" and any(
                    item.startswith("profile 主端点 HTTP 404") for item in failures
                ):
                    break
                continue
            if response.status_code != 200:
                failures.append("%s HTTP %d" % (label, response.status_code))
                continue
            try:
                data = json.loads(_response_text(response))
            except ValueError:
                failures.append("%s 返回的不是有效 JSON" % label)
                continue
            user = data.get("user") if isinstance(data, dict) else None
            if isinstance(user, Mapping):
                profile = dict(user)
                if "statuses" not in profile and "tweets" in profile:
                    profile["statuses"] = profile.get("tweets")
                return profile, None, failures
            failures.append("%s 返回缺少 user" % label)
        finally:
            if response is not None:
                try:
                    response.close()
                except Exception:
                    pass
    return None, failures[-1] if failures else "未知错误", failures


def _tw_hashtags(text: str) -> list[str]:
    tags: list[str] = []
    seen: set[str] = set()
    for match in re.finditer(r"(?<![\w&])#([A-Za-z0-9_]+|[\u3040-\u30ff\u3400-\u9fff]+)", text or ""):
        tag = match.group(1).strip()
        if not tag or tag.casefold() in seen:
            continue
        seen.add(tag.casefold())
        tags.append(tag)
    return tags


def _tw_count_media_tweets(results: list[Mapping[str, Any]], handle: str) -> int:
    """统计 results 中属于该账号、带任何媒体（图片/视频）的推文数（按 id 去重）。"""
    seen: set[str] = set()
    handle_cf = handle.casefold()
    for result in results:
        if not isinstance(result, Mapping):
            continue
        author = result.get("author")
        if not isinstance(author, Mapping):
            continue
        screen = str(author.get("screen_name") or author.get("screenName") or "").strip()
        if screen.casefold() != handle_cf:
            continue
        media = result.get("media")
        has_media = isinstance(media, Mapping) and any(
            isinstance(media.get(field), list) and len(media.get(field)) > 0
            for field in ("photos", "videos", "all", "mosaic")
        )
        if not has_media:
            # 旧 status 形状可能只提供 extended_entities.media（例如纯 animated_gif），
            # 同样算作媒体推文，避免与 author.media_count 对比时漏计触发多余补全。
            has_media = bool(_tw_collect_video_descriptors(result))
        if not has_media:
            continue
        tweet_id = str(result.get("id") or "")
        if tweet_id:
            seen.add(tweet_id)
    return len(seen)


def _tw_created_at(result: Mapping[str, Any]) -> str:
    created = _iso_to_utc(result.get("created_at"), timezone.utc)
    if created:
        return created
    timestamp = result.get("created_timestamp")
    if timestamp is not None:
        try:
            return datetime.fromtimestamp(float(timestamp), tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        except (ValueError, OverflowError, OSError, TypeError):
            pass
    return ""


def _tw_original_image_url(url: str) -> str:
    """把 FxTwitter 返回的图片 URL 规范为原图：twimg 图片缺 name 或非 orig 时统一用 name=orig。"""
    raw = str(url or "").strip()
    if not raw:
        return raw
    try:
        parts = urllib.parse.urlsplit(raw)
    except ValueError:
        return raw
    host = (parts.hostname or "").casefold()
    if not (host == "twimg.com" or host.endswith(".twimg.com")):
        return raw
    pairs = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    if any(key == "name" and value == "orig" for key, value in pairs):
        return raw  # 已经是 name=orig，保持原 URL 不变（含其它查询参数）
    has_name = any(key == "name" for key, _ in pairs)
    if has_name:
        # name=small/medium/large 等缩略尺寸统一升级到 orig。
        new_pairs = [(key, "orig" if key == "name" else value) for key, value in pairs]
    else:
        new_pairs = pairs + [("name", "orig")]
    return urllib.parse.urlunsplit(
        (parts.scheme, parts.netloc, parts.path, urllib.parse.urlencode(new_pairs), parts.fragment)
    )


def _tw_pick_video_variant(variants: Any) -> tuple[str, int]:
    """从 variants/formats 列表中选最高码率的可下载视频（跳过 HLS/m3u8）；返回 (url, bitrate)。"""
    if isinstance(variants, Mapping):
        variants = list(variants.values())
    if not isinstance(variants, (list, tuple)):
        return "", 0
    best_url = ""
    best_bitrate = -1
    best_rank = -1
    for item in variants:
        if isinstance(item, str):
            url, bitrate, ctype = item.strip(), 0, ""
        elif isinstance(item, Mapping):
            url = str(item.get("url") or item.get("src") or item.get("video_url") or "").strip()
            ctype = str(
                item.get("content_type") or item.get("contentType") or item.get("mime_type") or ""
            ).casefold()
            bitrate = _to_int(item.get("bitrate") or item.get("bit_rate") or 0, 0)
        else:
            continue
        if not url:
            continue
        if url.startswith("//"):
            url = "https:" + url
        url_low = url.casefold()
        if ".m3u8" in url_low or "mpegurl" in ctype:
            continue  # HLS 清单不是可直接保存的媒体文件
        if not url_low.startswith(("http://", "https://")):
            continue
        # 同码率时优先 mp4，其次 webm，其余作为兜底；最终输出都会由 ffmpeg 转成 webm。
        rank = 2 if ("mp4" in ctype or ".mp4" in url_low) else 1 if ("webm" in ctype or ".webm" in url_low) else 0
        if bitrate > best_bitrate or (bitrate == best_bitrate and rank > best_rank):
            best_url, best_bitrate, best_rank = url, bitrate, rank
    return best_url, max(best_bitrate, 0)


def _tw_collect_video_descriptors(result: Mapping[str, Any]) -> list[dict[str, Any]]:
    """收集 FxTwitter v2 / 旧 status 形状 / 原始 extended_entities 中的视频与动图。

    兼容 media.videos（列表或映射）、media.animated、media.all/mosaic、原始
    extended_entities.media（type=video/animated_gif + video_info.variants）；
    每条推文按最终视频 URL 去重，优先最高 bitrate 的 mp4。
    """
    descriptors: list[dict[str, Any]] = []
    seen: set[str] = set()

    def consider(entry: Any) -> None:
        if isinstance(entry, str):
            entry = {"url": entry}
        if not isinstance(entry, Mapping):
            return
        kind = str(entry.get("type") or entry.get("media_type") or "").strip().casefold()
        if kind in ("photo", "image"):
            return
        variants = (
            entry.get("variants")
            or entry.get("formats")
            or entry.get("video_variants")
            or entry.get("urls")
        )
        video_info = entry.get("video_info")
        if not variants and isinstance(video_info, Mapping):
            variants = video_info.get("variants")
        url, bitrate = ("", 0)
        if variants:
            url, bitrate = _tw_pick_video_variant(variants)
        if not url:
            for field in ("url", "video_url", "src", "source", "media_url_https", "media_url"):
                candidate = str(entry.get(field) or "").strip()
                if candidate.startswith("//"):
                    candidate = "https:" + candidate
                if not candidate.casefold().startswith(("http://", "https://")):
                    continue
                if ".m3u8" in candidate.casefold():
                    continue
                url = candidate
                break
        if not url or ".m3u8" in url.casefold():
            return
        url_low = url.casefold()
        has_video_marker = (
            bool(variants)
            or isinstance(video_info, Mapping)
            or kind in ("video", "gif", "animated_gif", "animated", "movie")
            or any(ext in url_low for ext in (".mp4", ".webm", ".mov", ".mkv", ".m4v", ".gif", ".flv"))
        )
        if not has_video_marker:
            return
        if url in seen:
            return
        seen.add(url)
        thumbnail = ""
        for field in ("thumbnail_url", "thumbnail", "thumb", "media_url_https", "poster"):
            value = entry.get(field)
            if isinstance(value, str) and value.startswith(("http://", "https://")):
                thumbnail = value
                break
        width = _to_int(entry.get("width"), 0)
        height = _to_int(entry.get("height"), 0)
        original_info = entry.get("original_info")
        if isinstance(original_info, Mapping):
            width = width or _to_int(original_info.get("width"), 0)
            height = height or _to_int(original_info.get("height"), 0)
        sizes = entry.get("sizes")
        if isinstance(sizes, Mapping) and isinstance(sizes.get("large"), Mapping):
            width = width or _to_int(sizes["large"].get("w"), 0)
            height = height or _to_int(sizes["large"].get("h"), 0)
        duration = int(round(_to_float(entry.get("duration"), 0.0)))
        if not duration and isinstance(video_info, Mapping):
            millis = _to_int(video_info.get("duration_millis"), 0)
            # 2500ms 这类半秒按常规四舍五入为 3s；避免 Python round 的银行家舍入。
            duration = int((millis + 500) // 1000) if millis else 0
        if not bitrate and isinstance(video_info, Mapping):
            bitrate = _to_int(video_info.get("bitrate"), 0)
        descriptor: dict[str, Any] = {
            "url": url,
            "thumbnail_url": thumbnail,
            "width": width,
            "height": height,
            "duration": duration,
            "bitrate": bitrate,
        }
        descriptors.append(descriptor)

    def consume(container: Any) -> None:
        if not isinstance(container, Mapping):
            return
        for field in ("videos", "animated", "gifs"):
            items = container.get(field)
            if isinstance(items, Mapping):
                items = list(items.values())
            if isinstance(items, list):
                for item in items:
                    consider(item)
        for field in ("all", "mosaic"):
            items = container.get(field)
            if isinstance(items, Mapping):
                items = list(items.values())
            if isinstance(items, list):
                for item in items:
                    if isinstance(item, Mapping):
                        kind = str(item.get("type") or item.get("media_type") or "").strip().casefold()
                        if kind in ("photo", "image"):
                            continue
                    consider(item)

    consume(result.get("media"))
    tweet = result.get("tweet")
    if isinstance(tweet, Mapping):
        consume(tweet.get("media"))
    for holder in (result, tweet):
        if not isinstance(holder, Mapping):
            continue
        extended = holder.get("extended_entities") or holder.get("extendedEntities")
        media_items = extended.get("media") if isinstance(extended, Mapping) else extended
        if isinstance(media_items, list):
            for item in media_items:
                if isinstance(item, Mapping):
                    kind = str(item.get("type") or "").strip().casefold()
                    if kind in ("video", "animated_gif") or item.get("video_info"):
                        consider(item)
    return descriptors


def _tw_count_media_items(results: list[Mapping[str, Any]]) -> int:
    """统计结果中的媒体条目总数（照片 + 视频/动图），用于进度与 note 展示。"""
    total = 0
    for item in results:
        if not isinstance(item, Mapping):
            continue
        media = item.get("media")
        photos = media.get("photos") if isinstance(media, Mapping) else None
        if isinstance(photos, list):
            total += len(photos)
        total += len(_tw_collect_video_descriptors(item))
    return total


def _tw_results_to_candidates(
    results: list[Mapping[str, Any]], handle: str, safe_mode: bool
) -> tuple[list[dict[str, Any]], int]:
    candidates: list[dict[str, Any]] = []
    skipped_sensitive = 0
    handle_cf = handle.casefold()
    for result in results:
        author = result.get("author")
        if not isinstance(author, Mapping):
            continue
        author_screen = str(author.get("screen_name") or author.get("screenName") or "").strip()
        if author_screen.casefold() != handle_cf:
            continue
        tweet_id = str(result.get("id") or "").strip()
        if not tweet_id.isdigit():
            continue
        media = result.get("media")
        photos = media.get("photos") if isinstance(media, Mapping) else None
        if not isinstance(photos, list):
            photos = []
        videos = _tw_collect_video_descriptors(result)
        if not photos and not videos:
            continue
        raw_text = str(result.get("text") or "").strip()
        if not raw_text:
            raw_text = str(result.get("raw_text") or "").strip()
        tags = _tw_hashtags(raw_text)
        possibly_sensitive = bool(result.get("possibly_sensitive"))
        if safe_mode and (possibly_sensitive or _is_sensitive(" ".join([raw_text] + tags))):
            skipped_sensitive += 1
            continue
        first_line = ""
        for line in raw_text.splitlines():
            if line.strip():
                first_line = line.strip()
                break
        title = re.sub(r"https?://\S+", "", first_line)
        title = re.sub(r"\s+", " ", title).strip(" \t-–—|")
        if not title:
            title = "推文 %s" % tweet_id
        tweet_url = str(result.get("url") or "").strip()
        if not tweet_url:
            tweet_url = "https://x.com/%s/status/%s" % (handle, tweet_id)
        author_name = str(author.get("name") or "").strip() or ("@" + handle)
        rating = "sensitive" if possibly_sensitive else "safe"
        created_at = _tw_created_at(result)
        likes = _to_int(result.get("likes"))
        replies = _to_int(result.get("replies"))
        reposts = _to_int(result.get("reposts"))
        bookmarks = _to_int(result.get("bookmarks"))
        views = _to_int(result.get("views"))
        page_count = len(photos) + len(videos)
        for index, photo in enumerate(photos, start=1):
            if not isinstance(photo, Mapping):
                continue
            image_url = _tw_original_image_url(str(photo.get("url") or "").strip())
            if not image_url.lower().startswith("http"):
                continue
            work_title = title
            if not first_line or not re.sub(r"https?://\S+", "", first_line).strip():
                work_title = "推文 %s #%d" % (tweet_id, index)
            candidates.append(
                {
                    "key": "twitter_%s_%s_%d" % (handle.casefold(), tweet_id, index),
                    "work_id": "%s_%d" % (tweet_id, index),
                    "source": "twitter",
                    "title": work_title,
                    "url": tweet_url,
                    "original_url": image_url,
                    "author": author_name,
                    "tags": list(tags),
                    "created_at": created_at,
                    "rating": rating,
                    "likes": likes,
                    "bookmarks": bookmarks,
                    "replies": replies,
                    "reposts": reposts,
                    "views": views,
                    "width": _to_int(photo.get("width")),
                    "height": _to_int(photo.get("height")),
                    "page_count": page_count,
                    "media_index": index,
                    "tweet_id": tweet_id,
                    "_image_url": image_url,
                    "_download_headers": dict(_TW_PHOTO_DOWNLOAD_HEADERS),
                }
            )
        video_offset = len(photos)
        for video_index, video in enumerate(videos, start=1):
            video_url = str(video.get("url") or "").strip()
            if not video_url.lower().startswith(("http://", "https://")):
                continue
            index = video_offset + video_index
            work_title = title
            if not first_line or not re.sub(r"https?://\S+", "", first_line).strip():
                work_title = "推文 %s #%d" % (tweet_id, index)
            candidate: dict[str, Any] = {
                "key": "twitter_%s_%s_%d" % (handle.casefold(), tweet_id, index),
                "work_id": "%s_%d" % (tweet_id, index),
                "source": "twitter",
                "title": work_title,
                "url": tweet_url,
                "original_url": video_url,
                "author": author_name,
                "tags": list(tags),
                "created_at": created_at,
                "rating": rating,
                "likes": likes,
                "bookmarks": bookmarks,
                "replies": replies,
                "reposts": reposts,
                "views": views,
                "width": _to_int(video.get("width")),
                "height": _to_int(video.get("height")),
                "page_count": page_count,
                "media_index": index,
                "tweet_id": tweet_id,
                "media_type": "video",
                "is_video": True,
                "_image_url": video_url,
                "_download_headers": dict(_TW_VIDEO_DOWNLOAD_HEADERS),
            }
            duration = _to_int(video.get("duration"), 0)
            if duration:
                candidate["duration"] = duration
            bitrate = _to_int(video.get("bitrate"), 0)
            if bitrate:
                candidate["bitrate"] = bitrate
            candidates.append(candidate)
    return candidates, skipped_sensitive


def _tw_failure_summary(failures: list[str], max_items: int = 3) -> str:
    if not failures:
        return "未知错误"
    parts: list[str] = []
    for text in failures[:max_items]:
        compact = re.sub(r"\s+", " ", str(text)).strip()
        if len(compact) > 100:
            compact = compact[:99] + "…"
        parts.append(compact)
    if len(failures) > max_items:
        parts.append("…")
    return "；".join(parts)


def _tw_not_found(text: Any) -> bool:
    value = str(text or "")
    return "HTTP 404" in value or "code=404" in value or "User not found" in value


def _tw_all_not_found(failures: list[str]) -> bool:
    """判断是否所有真实端点尝试都返回 404（忽略 fixupx 镜像的 SSL 失败）。"""
    real = [item for item in failures if not ("镜像" in item and "网络错误" in item)]
    return bool(real) and all(_tw_not_found(item) for item in real)


def _crawl_twitter_source(
    client: _HttpClient,
    targets: list[str],
    artist_id: str,
    media_dir: Path,
    safe_mode: bool,
    limit: int,
    reporter: _Reporter,
    data_dir: Optional[Path] = None,
) -> tuple[list[dict[str, Any]], list[str], str, bool]:
    errors: list[str] = []
    notes: list[str] = []
    all_works: list[dict[str, Any]] = []

    status_specs = [
        ("statuses 主端点", _FX_BASE, _TW_HEADERS, 1, 1.0, (8, 25)),
        ("statuses 备用 UA", _FX_BASE, _TW_HEADERS_ALT, 0, 0.8, (8, 25)),
        ("statuses 镜像", _FX_MIRROR, _TW_HEADERS, 0, 0.8, (8, 15)),
    ]
    media_specs = [
        ("media 主端点", _FX_BASE, _TW_HEADERS, 1, 1.0, (8, 30)),
        ("media 备用 UA", _FX_BASE, _TW_HEADERS_ALT, 0, 0.8, (8, 30)),
        ("media 镜像", _FX_MIRROR, _TW_HEADERS, 0, 0.8, (8, 15)),
    ]
    preview_specs = [
        ("media count=6 兜底", _FX_BASE, _TW_HEADERS, 0, 0.8, (8, 30)),
        ("media count=6 备用 UA", _FX_BASE, _TW_HEADERS_ALT, 0, 0.8, (8, 30)),
    ]

    for handle in targets:
        remaining = limit - len(all_works)
        if remaining <= 0:
            break
        reporter.emit("twitter", 0, 0, "Twitter/X：获取 @%s 的媒体作品…" % handle)

        # 先读账号资料（/2 404 时自动改走 v1）：既作为最终预览兜底，也能在账号
        # 确实不存在/受保护时立即结束，避免对失效的 /2 端点反复等待。
        profile_user, profile_error, profile_failures = _tw_profile(client, handle)
        profile_not_found = (
            profile_user is None
            and any(item.startswith("profile 主端点") and _tw_not_found(item) for item in profile_failures)
            and any(item.startswith("profile v1 兜底") and _tw_not_found(item) for item in profile_failures)
        )
        if profile_not_found:
            errors.append(
                "@%s：X/Twitter 账号不存在或不可用（profile HTTP 404：%s），未获取到作品。"
                % (handle, _tw_failure_summary(profile_failures))
            )
            notes.append("账号资料端点（/2 与 v1）均返回 404，未获取到作品")
            reporter.emit("twitter", 0, 0, "Twitter/X：@%s 账号不存在或不可用" % handle)
            continue
        # task-55：资料获取成功后记录关联链接 sidecar（失败绝不影响作品抓取）。
        if profile_user is not None:
            try:
                sidecar_root = Path(data_dir) if data_dir is not None else Path(media_dir).parent
                _crawl_links.record_twitter_profile(
                    sidecar_root,
                    artist_id,
                    handle,
                    profile_user,
                    exclude_handles=list(targets),
                )
            except Exception:
                pass
        if profile_user is not None and bool(profile_user.get("protected")):
            errors.append(
                "@%s：X/Twitter 账号受保护，无法获取公开作品，结果不完整（仅获取到账号资料预览）。"
                % handle
            )
            notes.append(
                "仅获取到账号资料预览（@%s，protected=true），未获取到作品列表，结果不完整"
                % str(profile_user.get("screen_name") or handle)
            )
            reporter.emit("twitter", 0, 0, "Twitter/X：@%s 账号受保护" % handle)
            continue

        status_failures: list[str] = []
        ok, results, hint, status_failures, status_partial_error = _tw_try_chain(
            client, handle, "statuses", 100, status_specs
        )
        mode = "statuses"
        note_parts: list[str] = []
        if ok and results:
            if status_failures:
                note_parts.append(
                    "statuses 主端点失败后经备用尝试成功（%s）" % _tw_failure_summary(status_failures)
                )
            # /statuses 即使成功查看，也可能只覆盖最近一段推文（例如受游标或账号
            # 状态数影响），漏掉较早的媒体推文；用它和账号的 media_count 对照，
            # 若明显不足则用 /media 完整媒体时间线补齐，避免静默少抓。
            expected_media = (
                _to_int(profile_user.get("media_count"), 0) if profile_user is not None else 0
            )
            status_media_count = _tw_count_media_tweets(results, handle)
            if expected_media > 0 and status_media_count < expected_media:
                more_ok, more_results, more_hint, more_failures, _more_partial = _tw_try_chain(
                    client, handle, "media", 100, media_specs
                )
                if more_ok and more_results:
                    merged: list[dict[str, Any]] = []
                    seen_tweets: set[str] = set()
                    for item in list(results) + list(more_results):
                        if not isinstance(item, Mapping):
                            continue
                        item_id = str(item.get("id") or "")
                        if item_id and item_id in seen_tweets:
                            continue
                        if item_id:
                            seen_tweets.add(item_id)
                        merged.append(dict(item))
                    results = merged
                    hint = more_hint if more_hint is not None else hint
                    mode = "statuses+media"
                    note_parts.append(
                        "FxTwitter /statuses 仅返回 %d 条媒体推文（账号 media_count=%d），已合并 /media 端点补齐（共 %d 条推文、%d 个媒体）"
                        % (
                            status_media_count,
                            expected_media,
                            len(results),
                            _tw_count_media_items(results),
                        )
                    )
                else:
                    errors.append(
                        "@%s：FxTwitter /statuses 仅返回 %d 条媒体推文，少于账号 media_count=%d；用于补全的 /media 端点失败（%s），结果可能不完整。"
                        % (
                            handle,
                            status_media_count,
                            expected_media,
                            _tw_failure_summary(more_failures),
                        )
                    )
                    note_parts.append(
                        "/statuses 媒体推文不全（%d/%d 条），/media 补全失败，结果不完整"
                        % (status_media_count, expected_media)
                    )
        else:
            # statuses 失败或返回 0 条：尝试稳定一些的 /media 端点（完整媒体时间线）。
            status_reason = _tw_failure_summary(status_failures) if status_failures else ""
            status_partial = list(results) if (not ok and results) else []
            status_partial_hint = hint if status_partial else None
            ok_media, media_results, media_hint, media_failures, media_partial_error = _tw_try_chain(
                client, handle, "media", 100, media_specs
            )
            if ok_media:
                mode = "media"
                results = media_results
                hint = media_hint
                if status_failures:
                    if results:
                        note_parts.append(
                            "FxTwitter /statuses 端点不可用（%s），已自动改用 /media 端点（获取 %d 条推文、%d 个媒体，数据完整）"
                            % (status_reason, len(results), _tw_count_media_items(results))
                        )
                    elif ok:
                        # statuses 拿到空结果，/media 也为空：视为没有媒体作品，不算错误。
                        note_parts.append(
                            "FxTwitter statuses 与 /media 均返回 0 条推文（账号可能没有图片作品）"
                        )
                    else:
                        note_parts.append(
                            "FxTwitter /statuses 端点不可用（%s），已改用 /media 端点，但未返回媒体推文"
                            % status_reason
                        )
                elif ok:
                    note_parts.append("FxTwitter statuses 端点返回 0 条，已改用 /media 端点（%d 条推文）" % len(results))
            else:
                # 翻页中断前拿到的部分推文不能静默丢弃：优先保留条数更多的一份，
                # 并在 errors 中明确标注结果不完整。
                partial_results = status_partial
                partial_hint = status_partial_hint
                partial_error = status_partial_error if status_partial else None
                if len(media_results or []) > len(partial_results):
                    partial_results = list(media_results or [])
                    partial_hint = media_hint
                    partial_error = media_partial_error
                if partial_results:
                    mode = "partial"
                    results = partial_results
                    hint = partial_hint
                    note_parts.append(
                        "FxTwitter /statuses 与 /media 翻页中断，仅保留已获取的 %d 条推文（结果不完整）"
                        % len(partial_results)
                    )
                    errors.append(
                        "@%s：FxTwitter /statuses 与 /media 端点翻页中断，仅获取到部分推文（%d 条，author 提示总数 media_count=%s），结果不完整。statuses 失败：%s；media 失败：%s"
                        % (
                            handle, len(partial_results),
                            partial_hint if partial_hint is not None else "未知",
                            _tw_failure_summary(status_failures),
                            _tw_failure_summary(media_failures),
                        )
                    )
                    if partial_error:
                        note_parts.append("最后中断原因：%s" % partial_error)
                else:
                    # /media（count=100）最终失败：再尝试 count=6 的小预览兜底。
                    # 若 statuses 与 media 的真实端点清一色 404，通常 /2 正在整体抽风，
                    # 再试 count=6 只会重复等约 12 秒，直接走已有的账号资料预览。
                    skip_preview = _tw_all_not_found(status_failures) and _tw_all_not_found(media_failures)
                    if skip_preview:
                        ok_preview = False
                        preview_results, preview_hint = [], None
                        preview_failures = ["count=6 预览：statuses 与 media 端点均为 HTTP 404，跳过重复尝试"]
                    else:
                        ok_preview, preview_results, preview_hint, preview_failures, _preview_partial = _tw_try_chain(
                            client, handle, "media", 6, preview_specs
                        )
                    if ok_preview and preview_results:
                        mode = "media6"
                        results = preview_results
                        hint = preview_hint
                        preview_complete = preview_hint is not None and len(preview_results) >= preview_hint
                        note_parts.append(
                            "/statuses 与 /media 主端点不可用，已降级为 count=6 预览兜底（获取 %d 条推文）"
                            % len(preview_results)
                        )
                        if not preview_complete:
                            errors.append(
                                "@%s：FxTwitter /statuses 与 /media 主端点均不可用，仅回退到 count=6 预览，获取到 %d 条推文（author.media_count=%s），结果可能不完整。statuses 失败：%s；media 失败：%s"
                                % (
                                    handle, len(preview_results),
                                    preview_hint if preview_hint is not None else "未知",
                                    _tw_failure_summary(status_failures),
                                    _tw_failure_summary(media_failures + preview_failures),
                                )
                            )
                    elif ok_preview and not preview_results:
                        # 兜底预览成功但 0 条：无法确认是账号没有媒体还是端点仍异常。
                        errors.append(
                            "@%s：FxTwitter /statuses 与 /media 端点均不可用，count=6 预览兜底也仅返回 0 条，未获取到作品列表，结果不完整。statuses 失败：%s；media 失败：%s"
                            % (
                                handle,
                                _tw_failure_summary(status_failures),
                                _tw_failure_summary(media_failures + preview_failures),
                            )
                        )
                        note_parts.append("仅 count=6 预览兜底返回 0 条，未获取到作品")
                        mode = "media6"
                        results = []
                    else:
                        # 所有媒体端点失败：使用预检的 profile 预览，明确记录不完整，不静默。
                        user = profile_user
                        all_failure_text = (
                            "statuses 失败：%s；/media 失败：%s；count=6 兜底失败：%s"
                            % (
                                _tw_failure_summary(status_failures),
                                _tw_failure_summary(media_failures),
                                _tw_failure_summary(preview_failures),
                            )
                        )
                        if user is not None:
                            screen = str(user.get("screen_name") or handle)
                            media_count = user.get("media_count")
                            statuses_count = user.get("statuses")
                            errors.append(
                                "@%s：FxTwitter /statuses 与 /media 端点均不可用，仅获取到账号资料预览（@%s，media_count=%s，statuses=%s），未获取到作品列表，结果不完整。%s"
                                % (handle, screen, media_count, statuses_count, all_failure_text)
                            )
                            note_parts.append(
                                "仅获取到账号资料预览（@%s，media_count=%s），未获取到作品列表，结果不完整"
                                % (screen, media_count)
                            )
                        else:
                            errors.append(
                                "@%s：账号资料兜底也失败（%s），未获取到作品。%s"
                                % (handle, profile_error or "未知错误", all_failure_text)
                            )
                            note_parts.append("所有 FxTwitter 端点与 profile 兜底均失败，未获取到作品")
                        mode = "profile"
                        results = []
                        hint = None

        candidates, skipped_sensitive = _tw_results_to_candidates(results, handle, safe_mode)
        candidates = candidates[:remaining]
        if mode == "statuses" and results and not candidates:
            if safe_mode and skipped_sensitive and skipped_sensitive >= len(results):
                # 全部被安全过滤并非错误，只留 note 说明，避免来源被误判为失败。
                if not note_parts:
                    note_parts.append("安全模式过滤了 @%s 的 %d 条敏感推文，未留下可抓取作品" % (handle, skipped_sensitive))
            elif not note_parts:
                note_parts.append("@%s 的推文中没有可下载的图片或视频（可能只有文字）" % handle)
        if mode == "statuses" and status_failures and ok and results:
            pass
        if note_parts:
            notes.append("；".join(note_parts))
        if not candidates:
            reporter.emit("twitter", 0, 0, "Twitter/X：@%s 没有可抓取的图片或视频作品" % handle)
            continue

        reporter.emit("twitter", 0, len(candidates), "Twitter/X：@%s 读取媒体 0/%d" % (handle, len(candidates)))
        works, download_errors = _download_candidates(
            client, candidates, artist_id, media_dir, "Twitter/X", "twitter", reporter
        )
        if download_errors:
            errors.extend("@%s：%s" % (handle, text) for text in download_errors)
        all_works.extend(works)
        reporter.emit(
            "twitter",
            len(all_works),
            len(all_works),
            "Twitter/X：@%s 完成 %d 件" % (handle, len(works)),
        )

    note = "；".join(text for text in notes if text)
    if not all_works and not errors and not note and targets:
        note = "Twitter/X：未获取到可抓取的媒体推文"
    return all_works, errors, note, bool(errors)


# ---------------------------------------------------------------------------
# Gelbooru（HTML 列表 + 详情页；JSON API 401 不走）
# ---------------------------------------------------------------------------
_GEL_ARTICLE_RE = re.compile(
    r"<article\b[^>]*\bthumbnail-preview\b[^>]*>(.*?)</article>", re.I | re.S
)
_GEL_ANCHOR_RE = re.compile(r"<a\b[^>]*>", re.I | re.S)
_GEL_IMG_RE = re.compile(r"<img\b[^>]*>", re.I | re.S)
_GEL_PAGE_SIZE = 42


def _html_unescape(text: Any) -> str:
    return _html_mod.unescape(str(text or ""))


def _attr(tag: str, name: str) -> str:
    match = re.search(
        r"(?:^|\s)" + re.escape(name) + r"\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s>]+))",
        tag,
        re.I | re.S,
    )
    if not match:
        return ""
    return next((group for group in match.groups() if group is not None), "")


def _gel_unescape(text: Any) -> str:
    # Gelbooru 的 img title/alt 常被双重转义（如 t&amp;#039;au），解两次得到真实标签。
    return _html_unescape(_html_unescape(text))


def _gel_normalize_url(raw: Any) -> str:
    value = _html_mod.unescape(str(raw or "")).strip()
    if not value:
        return ""
    if value.startswith("//"):
        return "https:" + value
    if value.startswith("/"):
        return _GEL_BASE + value
    if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", value):
        return value
    return _GEL_BASE + "/" + value.lstrip("/")


def _gel_parse_list(page_html: str) -> list[dict[str, Any]]:
    """解析包含 article.thumbnail-preview 的列表页；结构变了返回空（由调用方判定）。"""
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for chunk in _GEL_ARTICLE_RE.findall(page_html or ""):
        post_id = ""
        for anchor_match in _GEL_ANCHOR_RE.finditer(chunk):
            tag = anchor_match.group(0)
            id_match = re.search(r"\bid\s*=\s*[\"']p(\d+)[\"']", tag, re.I)
            if id_match:
                post_id = id_match.group(1)
                break
        if not post_id:
            # 兼容 id 不再叫 p<id> 但锚点 href 仍有 view&id=<id> 的小改版。
            for anchor_match in _GEL_ANCHOR_RE.finditer(chunk):
                href = _attr(anchor_match.group(0), "href")
                href_match = re.search(r"[?&](?:amp;)?id=(\d+)", href)
                if href_match:
                    post_id = href_match.group(1)
                    break
        if not post_id or post_id in seen:
            continue
        img_match = None
        for candidate in _GEL_IMG_RE.finditer(chunk):
            img_match = candidate
            break
        if img_match is None:
            continue
        img_tag = img_match.group(0)
        src = _attr(img_tag, "src")
        title = _gel_unescape(_attr(img_tag, "title"))
        alt = _gel_unescape(_attr(img_tag, "alt"))
        img_class = _attr(img_tag, "class").casefold()
        if not title:
            title = alt
        is_video = (
            "webm" in img_class
            or "video" in img_class
            or re.search(r"\.(?:webm|mp4|mkv|mov)(?:$|[?#])", src, re.I) is not None
        )
        seen.add(post_id)
        items.append(
            {
                "id": post_id,
                "thumbnail_url": _gel_normalize_url(src),
                "raw_title": title,
                "alt": alt,
                "is_video": is_video,
            }
        )
    return items


_GEL_RATING_RE = re.compile(r"(?:^|\s)rating:([A-Za-z]+)\b", re.I)
_GEL_SCORE_RE = re.compile(r"(?:^|\s)score:(-?\d+)\b", re.I)


def _gel_parse_title(raw_title: str) -> tuple[str, list[str], int]:
    """从 img title 拆出 (rating token, tags, score)；去掉 rating:/score: 元数据。"""
    rating_match = _GEL_RATING_RE.search(raw_title or "")
    rating_token = rating_match.group(1).casefold() if rating_match else ""
    score_match = _GEL_SCORE_RE.search(raw_title or "")
    score = int(score_match.group(1)) if score_match else 0
    tags: list[str] = []
    seen: set[str] = set()
    for token in re.split(r"\s+", (raw_title or "").strip()):
        if not token:
            continue
        low = token.casefold()
        if low.startswith("rating:") or low.startswith("score:"):
            continue
        if low in seen:
            continue
        seen.add(low)
        tags.append(token)
    return rating_token, tags, score


def _gel_rating_enum(token: Any) -> str:
    value = str(token or "").strip().casefold()
    if value in ("general", "safe"):
        return "safe"
    if value in ("sensitive", "questionable", "explicit"):
        return value
    return "unknown"


def _gel_query_for_target(target: str, safe_mode: bool) -> str:
    value = re.sub(r"\s+", " ", str(target or "")).strip()
    if safe_mode and not re.search(r"(?:^|\s)rating:", value, re.I):
        value = (value + " rating:general").strip()
    return value


def _gel_extract_rating_token(page_html: str) -> str:
    # 详情页的 <meta name="rating" content="general"> 比列表 title 更权威。
    # 不能直接全页搜索 "Rating:"：页首搜索框的 placeholder 含有
    # "rating:sensitive"，会误匹配成 sensitive（曾导致 general 作品全被过滤）。
    text = page_html or ""
    patterns = (
        r"<meta\b[^>]*\bname\s*=\s*[\"']rating[\"'][^>]*\bcontent\s*=\s*[\"']([A-Za-z]+)[\"']",
        r"<meta\b[^>]*\bcontent\s*=\s*[\"']([A-Za-z]+)[\"'][^>]*\bname\s*=\s*[\"']rating[\"']",
        r"\bdata-rating\s*=\s*[\"']([A-Za-z]+)[\"']",
        r"<li[^>]*>\s*Rating:\s*(?:<[^>]+>\s*)*([A-Za-z]+)",
    )
    for pattern in patterns:
        match = re.search(pattern, text, re.I | re.S)
        if match:
            return match.group(1).casefold()
    return ""


def _gel_extract_view_tags(page_html: str) -> list[str]:
    tags: list[str] = []
    seen: set[str] = set()
    for block in re.finditer(
        r"<li\b[^>]*\bclass\s*=\s*[\"'][^\"']*\btag-type-[^\"']*[\"'][^>]*>(.*?)</li>",
        page_html or "",
        re.I | re.S,
    ):
        for anchor in re.finditer(r"<a\b[^>]*>(.*?)</a>", block.group(1), re.I | re.S):
            text = re.sub(r"<[^>]+>", "", anchor.group(1))
            text = _gel_unescape(text).strip()
            if not text or text.casefold() in seen:
                continue
            seen.add(text.casefold())
            tags.append(text)
    return tags


def _gel_extract_posted(page_html: str) -> str:
    match = re.search(
        r"Posted:\s*(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}(?::\d{2})?)", page_html or "", re.I
    )
    if not match:
        return ""
    time_part = match.group(2)
    if len(time_part) == 5:
        time_part += ":00"
    return "%s %s" % (match.group(1), time_part)


def _gel_extract_dimensions(page_html: str) -> tuple[int, int]:
    text = page_html or ""
    match = re.search(
        r"data-width\s*=\s*[\"'](\d+)[\"'][^>]*data-height\s*=\s*[\"'](\d+)[\"']", text, re.I
    )
    if not match:
        match = re.search(
            r"data-height\s*=\s*[\"'](\d+)[\"'][^>]*data-width\s*=\s*[\"'](\d+)[\"']", text, re.I
        )
        if match:
            return _to_int(match.group(2)), _to_int(match.group(1))
    if match:
        return _to_int(match.group(1)), _to_int(match.group(2))
    for img_match in _GEL_IMG_RE.finditer(text):
        tag = img_match.group(0)
        if re.search(r"\bid\s*=\s*[\"']image[\"']", tag, re.I):
            width = _attr(tag, "width")
            height = _attr(tag, "height")
            if width.isdigit() and height.isdigit():
                return int(width), int(height)
            break
    return 0, 0


def _gel_tidy_url(raw: Any) -> str:
    url = _gel_normalize_url(raw)
    if not url:
        return ""
    try:
        parts = urllib.parse.urlsplit(url)
        if parts.netloc:
            path = re.sub(r"/{2,}", "/", parts.path)
            return urllib.parse.urlunsplit((parts.scheme, parts.netloc, path, parts.query, parts.fragment))
    except ValueError:
        pass
    return url


def _gel_is_video_url(url: Any) -> bool:
    return _video_ext_from_url(str(url or "")) in _VIDEO_EXTS


def _gel_extract_video_url(page_html: str) -> str:
    """从 Gelbooru 视频详情页提取最高优先级的视频文件（优先直接 WebM，其次 MP4）。"""
    text = page_html or ""
    best_url = ""
    best_rank = -1

    def add(raw: Any, ctype: str = "") -> None:
        nonlocal best_url, best_rank
        url = _gel_tidy_url(raw)
        if not url.startswith(("http://", "https://")):
            return
        ext = _video_ext_from_url(url)
        if ext not in _VIDEO_EXTS:
            return
        type_low = ctype.casefold()
        if ext == "webm" or "webm" in type_low:
            rank = 4
        elif ext == "mp4" or "mp4" in type_low:
            rank = 3
        else:
            rank = 2
        if rank > best_rank:
            best_url, best_rank = url, rank

    # Gelbooru 视频详情页：<video poster="...jpg"><source src="...mp4" type="video/mp4">
    # <source src="...webm" type="video/webm"></video>；优先直接取 webm。
    for tag_match in re.finditer(r"<(?:source|video|a)\b[^>]*>", text, re.I | re.S):
        tag = tag_match.group(0)
        ctype = _attr(tag, "type")
        for attr_name in ("src", "data-src", "href"):
            raw = _attr(tag, attr_name)
            if raw:
                add(raw, ctype)
    for meta_match in re.finditer(r"<meta\b[^>]*>", text, re.I | re.S):
        tag = meta_match.group(0)
        key = (_attr(tag, "property") or _attr(tag, "name")).strip().casefold()
        if key in (
            "og:video",
            "og:video:url",
            "og:video:secure_url",
            "og:image",
            "og:image:secure_url",
            "twitter:player:stream",
        ):
            add(_attr(tag, "content"), _attr(tag, "type"))
    for raw_match in re.finditer(
        r"https?://[^\s\"'<>]+?\.(?:webm|mp4|mov|mkv|m4v)(?:\?[^\s\"'<>]*)?", text, re.I
    ):
        add(raw_match.group(0))
    return best_url


def _gel_extract_image_url(page_html: str) -> str:
    text = page_html or ""
    # 详情页的 <img id="image"> 是作品原图；og:image 往往只是预览图，因此原图优先。
    img_tags = [match.group(0) for match in _GEL_IMG_RE.finditer(text)]
    for tag in img_tags:
        if re.search(r"\bid\s*=\s*[\"']image[\"']", tag, re.I):
            image_url = _gel_normalize_url(_attr(tag, "src"))
            if image_url:
                return image_url
    meta = re.search(
        r"<meta\b[^>]*\b(?:property|name)\s*=\s*[\"']og:image[\"'][^>]*>", text, re.I | re.S
    )
    if meta:
        image_url = _gel_normalize_url(_attr(meta.group(0), "content"))
        if image_url:
            return image_url
    # 再兜底：id="image" 容器内的 img 或明显是 gelbooru 原图/大图的 img。
    container = re.search(
        r"<div\b[^>]*\bid\s*=\s*[\"']image[\"'][^>]*>(.*?)</div>", text, re.I | re.S
    )
    if container:
        for img_match in _GEL_IMG_RE.finditer(container.group(1)):
            image_url = _gel_normalize_url(_attr(img_match.group(0), "src"))
            if image_url:
                return image_url
    for tag in img_tags:
        src = _gel_normalize_url(_attr(tag, "src"))
        lower = src.casefold()
        if not src or "thumbnail" in lower or "/thumbs/" in lower:
            continue
        if "/images/" in lower or "/samples/" in lower:
            return src
    return ""


def _parse_gel_view(page_html: str) -> dict[str, Any]:
    image_url = _gel_extract_image_url(page_html)
    video_url = _gel_extract_video_url(page_html)
    if video_url:
        image_url = video_url
    is_video = bool(video_url) or _gel_is_video_url(image_url)
    width, height = _gel_extract_dimensions(page_html)
    rating_token = _gel_extract_rating_token(page_html)
    view_tags = _gel_extract_view_tags(page_html)
    posted = _gel_extract_posted(page_html)
    return {
        "image_url": image_url,
        "video_url": video_url,
        "is_video": is_video,
        "width": width,
        "height": height,
        "rating_token": rating_token,
        "tags": view_tags,
        "posted": posted,
    }


def _gel_fetch_list_page(client: _HttpClient, query: str, post_offset: int) -> str:
    params: dict[str, Any] = {"page": "post", "s": "list", "tags": query}
    if post_offset:
        params["pid"] = str(post_offset)
    return _get_text(
        client,
        _GEL_BASE + "/index.php",
        headers=_GEL_HEADERS,
        params=params,
        label="Gelbooru 标签“%s”列表" % _preview(query, 80),
        retries=2,
    )


def _gel_view(client: _HttpClient, post_id: str) -> dict[str, Any]:
    try:
        page_html = _get_text(
            client,
            _GEL_BASE + "/index.php",
            headers=_GEL_HEADERS,
            params={"page": "post", "s": "view", "id": post_id},
            label="Gelbooru 作品 %s 详情页" % post_id,
            retries=2,
        )
    except _SourceError as exc:
        raise _SourceError(str(exc)) from exc
    info = _parse_gel_view(page_html)
    if not info["image_url"]:
        raise _SourceError("Gelbooru 作品 %s：详情页未找到原图/视频地址（可能已删除或页面结构改版）" % post_id)
    return info


def _find_grabber_cli() -> Optional[Path]:
    """定位 Grabber CLI（优先环境变量 GRABBER_CLI，其次常见安装位置）。"""
    candidates: list[Path] = []
    env_value = os.environ.get(_GRABBER_CLI_ENV, "").strip().strip('"')
    if env_value:
        candidates.append(Path(env_value).expanduser())
    candidates.extend(_GRABBER_DEFAULT_PATHS)
    local_app_data = os.environ.get("LOCALAPPDATA", "")
    if local_app_data:
        candidates.append(Path(local_app_data) / "Programs" / "Grabber" / "Grabber.com")
    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    for name in ("Grabber.com", "grabber"):
        found = shutil.which(name)
        if found:
            try:
                return Path(found)
            except OSError:
                continue
    return None


def _grabber_error_detail(stderr: str, limit: int = 240) -> str:
    lines = [line.strip() for line in (stderr or "").splitlines() if line.strip()]
    if not lines:
        return ""
    error_lines = [line for line in lines if "error" in line.casefold() or "错误" in line]
    picked = error_lines[-2:] if error_lines else lines[-2:]
    detail = " | ".join(picked)
    return detail[:limit]


def _grabber_proxy_arg(client: _HttpClient) -> Optional[str]:
    proxies = getattr(client, "proxies", None)
    if not isinstance(proxies, Mapping):
        return None
    value = str(proxies.get("https") or proxies.get("http") or "").strip()
    if not value:
        return None
    parsed = urllib.parse.urlsplit(value if "://" in value else "http://" + value)
    host = parsed.hostname
    if not host:
        return None
    try:
        port = parsed.port
    except ValueError:
        port = None
    authority = "%s:%d" % (host, port) if port else host
    if parsed.username:
        auth = urllib.parse.unquote(parsed.username)
        if parsed.password:
            auth += ":" + urllib.parse.unquote(parsed.password)
        authority = "%s@%s" % (auth, authority)
    return authority


def _grabber_query_for_target(target: str, safe_mode: bool) -> str:
    value = re.sub(r"\s+", " ", str(target or "")).strip()
    if not safe_mode:
        return value
    # 安全模式下强制只保留 general，即使用户输入里带了 rating:explicit 等修饰符。
    value = re.sub(r"(?i)(?:^|\s)rating:[^\s]+", " ", value)
    value = re.sub(r"\s+", " ", value).strip()
    return (value + " rating:general").strip()


def _grabber_tags_from_entry(entry: Mapping[str, Any]) -> list[str]:
    raw = entry.get("tags")
    values: list[Any]
    if isinstance(raw, list):
        values = [
            item.get("name") if isinstance(item, Mapping) and item.get("name") is not None else item
            for item in raw
        ]
    elif isinstance(raw, str):
        values = re.split(r"[\s,]+", raw)
    else:
        values = []
    tags: list[str] = []
    seen: set[str] = set()
    for item in values:
        if not isinstance(item, str):
            continue
        tag = _gel_unescape(item).strip()
        if not tag or tag.casefold() in seen:
            continue
        if tag.casefold().startswith(("rating:", "score:")):
            continue
        seen.add(tag.casefold())
        tags.append(tag)
        if len(tags) >= 80:
            break
    return tags


def _grabber_entry_media(entry: Mapping[str, Any]) -> tuple[str, bool]:
    """从 Grabber 结果里选媒体文件地址；返回 (url, is_video)。

    Grabber 的 Gelbooru 源对视频作品会给出 isVideo 以及 url_original（可能是
    .webm 或 .mp4）；优先使用其原始文件地址，避免误把封面/缩略图当作品保存。
    """
    def flag(key: str) -> bool:
        value = entry.get(key)
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return value != 0
        return str(value or "").strip().casefold() in ("1", "true", "yes", "y", "on")

    flagged_video = flag("isVideo") or flag("is_video")
    ordered: list[str] = []
    for field in (
        "url_original", "url_file", "url_video", "url_video_file", "url_original_file", "url_sample",
    ):
        raw = entry.get(field)
        if isinstance(raw, str) and raw.strip():
            tidy = _gel_tidy_url(raw)
            if tidy and tidy not in ordered:
                ordered.append(tidy)
    if flagged_video:
        for url in ordered:
            if _gel_is_video_url(url):
                return url, True
        # 少数版本字段名不同：仍只接受明确视频后缀，绝不回退到图片。
        for value in entry.values():
            if isinstance(value, str) and _gel_is_video_url(value):
                tidy = _gel_tidy_url(value)
                if tidy:
                    return tidy, True
        return "", True
    for url in ordered:
        if _gel_is_video_url(url):
            return url, True
    return (ordered[0] if ordered else ""), False


def _grabber_search_gelbooru(
    query: str, limit: int, proxy: Optional[str]
) -> list[dict[str, Any]]:
    """调用 Grabber CLI 的 Gelbooru 源并解析 --json 输出。

    说明：Grabber 的 Gelbooru (0.2) 源默认先试 XML API，而该 API 现要求 API key；
    这里使用 --ignore-error 让 Grabber 自动回退到其 Regex/HTML API，再配合
    --no-login 避免依赖账号/Cookie（与用户现有 Grabber 配置兼容，不修改其设置）。
    """
    exe = _find_grabber_cli()
    if exe is None:
        raise _SourceError(
            "未找到 Grabber CLI：请安装 Grabber（含 Grabber.com），或设置环境变量 "
            "%s 指向 Grabber.com" % _GRABBER_CLI_ENV
        )
    args = [
        str(exe),
        "-s",
        "gelbooru.com",
        "-t",
        query,
        "-m",
        str(int(limit)),
        "-i",
        "42",
        "--return-images",
        "--json",
        "--ignore-error",
        "--no-login",
    ]
    if proxy:
        args.extend(["--proxy", proxy])
    run_kwargs: dict[str, Any] = {
        "capture_output": True,
        "timeout": _GRABBER_SEARCH_TIMEOUT,
    }
    if os.name == "nt":
        run_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        completed = subprocess.run(args, **run_kwargs)
    except subprocess.TimeoutExpired:
        raise _SourceError(
            "Grabber 检索超时（%d 秒），请检查代理或稍后重试" % _GRABBER_SEARCH_TIMEOUT
        )
    except OSError as exc:
        raise _SourceError("无法启动 Grabber CLI（%s）：%s" % (exe, _brief_exc(exc)))
    stdout = (completed.stdout or b"").decode("utf-8-sig", errors="replace").strip()
    stderr = (completed.stderr or b"").decode("utf-8", errors="replace").strip()
    if not stdout:
        if completed.returncode == 0:
            return []
        detail = _grabber_error_detail(stderr) or ("退出码 %s" % completed.returncode)
        raise _SourceError("Grabber 检索失败：%s" % detail)
    data: Any = None
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError:
        start = stdout.find("[")
        end = stdout.rfind("]")
        if start != -1 and end > start:
            try:
                data = json.loads(stdout[start : end + 1])
            except json.JSONDecodeError:
                data = None
    if data is None:
        detail = _grabber_error_detail(stderr) or _preview(stdout, 180)
        raise _SourceError("Grabber 输出不是有效 JSON：%s" % detail)
    if isinstance(data, Mapping):
        for key in ("images", "posts", "results"):
            if isinstance(data.get(key), list):
                data = data[key]
                break
    if not isinstance(data, list):
        raise _SourceError("Grabber 返回格式异常（应为 JSON 数组）")
    return [entry for entry in data if isinstance(entry, Mapping)]


def _crawl_gelbooru_source(
    client: _HttpClient,
    targets: list[str],
    artist_id: str,
    media_dir: Path,
    safe_mode: bool,
    limit: int,
    reporter: _Reporter,
) -> tuple[list[dict[str, Any]], list[str], str, bool]:
    """用 Grabber CLI 抓取 Gelbooru 完整作品列表（仅替换 Gelbooru，Pixiv/Twitter 不变）。"""
    errors: list[str] = []
    candidates: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    failures: list[tuple[str, str]] = []
    note = ""
    safe_filtered = 0
    proxy = _grabber_proxy_arg(client)

    for target in targets:
        if len(candidates) >= limit:
            break
        remaining = limit - len(candidates)
        query = _grabber_query_for_target(target, safe_mode)
        reporter.emit("gelbooru", 0, 0, "Gelbooru：Grabber 检索标签 %s" % query)
        try:
            entries = _grabber_search_gelbooru(query, remaining, proxy)
        except _SourceError as exc:
            errors.append(str(exc))
            continue
        for entry in entries:
            if len(candidates) >= limit:
                break
            post_id = str(entry.get("id") or "").strip()
            if not post_id or not post_id.isdigit() or post_id in seen_ids:
                continue
            seen_ids.add(post_id)
            gallery_flag = entry.get("isGallery")
            if gallery_flag is True or str(gallery_flag or "").strip().casefold() in ("1", "true", "yes"):
                continue
            image_url, is_video = _grabber_entry_media(entry)
            if not image_url:
                failures.append(
                    (
                        post_id,
                        "Grabber 视频结果缺少原文件地址"
                        if is_video
                        else "Grabber 结果缺少原图地址",
                    )
                )
                continue
            rating = _gel_rating_enum(entry.get("rating"))
            tags = _grabber_tags_from_entry(entry)
            if safe_mode:
                if rating != "safe" or _is_sensitive(" ".join(tags)):
                    safe_filtered += 1
                    continue
            page_url = str(entry.get("url_page") or "").strip()
            if not page_url:
                page_url = "%s/index.php?page=post&s=view&id=%s" % (_GEL_BASE, post_id)
            raw_date = str(entry.get("date") or entry.get("created_at") or "").strip()
            try:
                created_at = _iso_to_utc(raw_date, timezone.utc) if raw_date else ""
            except Exception:  # noqa: BLE001 - 非标准日期不影响作品
                created_at = ""
            width = max(0, _to_int(entry.get("width"), 0))
            height = max(0, _to_int(entry.get("height"), 0))
            candidate = {
                "key": "gelbooru_%s" % post_id,
                "work_id": post_id,
                "source": "gelbooru",
                "title": "gelbooru #%s" % post_id,
                "url": page_url,
                "original_url": image_url,
                "author": "Gelbooru",
                "tags": tags,
                "created_at": created_at,
                "rating": rating,
                "likes": 0,
                "bookmarks": 0,
                "replies": 0,
                "reposts": 0,
                "views": 0,
                "width": width,
                "height": height,
                "page_count": 1,
                "score": _to_int(entry.get("score"), 0),
                "_image_url": image_url,
                "_download_headers": {
                    "User-Agent": _UA,
                    "Referer": _GEL_BASE + "/",
                    "Accept": (
                        "video/webm,video/mp4,video/*;q=0.9,*/*;q=0.8"
                        if is_video
                        else "image/avif,image/webp,image/apng,image/*,*/*;q=0.8"
                    ),
                },
            }
            if is_video:
                candidate["media_type"] = "video"
                candidate["is_video"] = True
            candidates.append(candidate)
        reporter.emit(
            "gelbooru",
            0,
            0,
            "Gelbooru：Grabber 标签 %s 已找到 %d 个候选" % (query, len(candidates)),
        )

    if failures:
        errors.append(_format_item_errors("Gelbooru（Grabber）结果缺少原图", failures))

    if not candidates:
        if not errors and targets:
            if safe_mode:
                note = (
                    "Gelbooru：Grabber 没有匹配到可抓取的 general 图片作品"
                    "（可能无结果，或结果被安全模式过滤）"
                )
            else:
                note = "Gelbooru：Grabber 没有找到可抓取的图片作品（可能无结果）"
        reporter.emit("gelbooru", 0, 0, "Gelbooru：没有可抓取的作品")
        return [], errors, note, bool(errors)

    works, download_errors = _download_candidates(
        client, candidates, artist_id, media_dir, "Gelbooru", "gelbooru", reporter
    )
    errors.extend(download_errors)
    if not works and not errors:
        if safe_filtered:
            note = "Gelbooru：%d 件作品被安全模式过滤，未获取到可抓取作品" % safe_filtered
        else:
            note = "Gelbooru（Grabber）未获取到可抓取作品"
        reporter.emit("gelbooru", 0, 0, note)
    elif works:
        reporter.emit(
            "gelbooru",
            len(works),
            len(works),
            "Gelbooru：完成 %d 件作品（Grabber）" % len(works)
            + ("（%d 条错误）" % len(errors) if errors else ""),
        )
    else:
        reporter.emit("gelbooru", 0, 0, "Gelbooru：未获取到可用作品")
    return works, errors, note, bool(errors)


def _crawl_gelbooru_legacy_html_source(
    client: _HttpClient,
    targets: list[str],
    artist_id: str,
    media_dir: Path,
    safe_mode: bool,
    limit: int,
    reporter: _Reporter,
) -> tuple[list[dict[str, Any]], list[str], str, bool]:
    errors: list[str] = []
    candidates: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    note = ""

    for target in targets:
        if len(candidates) >= limit:
            break
        query = _gel_query_for_target(target, safe_mode)
        reporter.emit("gelbooru", 0, 0, "Gelbooru：检索标签 %s" % query)
        page = 0
        post_offset = 0
        target_error = ""
        while len(candidates) < limit and page < _GEL_MAX_PAGES:
            try:
                page_html = _gel_fetch_list_page(client, query, post_offset)
            except _SourceError as exc:
                target_error = str(exc) + ("（第 %d 页）" % (page + 1) if page else "")
                break
            page += 1
            thumbnails = _gel_parse_list(page_html)
            if not thumbnails:
                if page == 1 and re.search(
                    r"<a\b[^>]*\bid\s*=\s*[\"']p\d+[\"']", page_html or "", re.I
                ):
                    target_error = (
                        "Gelbooru 标签“%s”：列表页结构无法识别（检测到作品锚点但未解析出缩略图，页面可能改版）"
                        % _preview(query, 80)
                    )
                break
            new_count = 0
            for item in thumbnails:
                post_id = item["id"]
                if post_id in seen_ids:
                    continue
                seen_ids.add(post_id)
                new_count += 1
                title_token, title_tags, title_score = _gel_parse_title(item["raw_title"])
                item["_target"] = target
                item["_query"] = query
                item["_title_rating"] = _gel_rating_enum(title_token)
                item["_title_tags"] = title_tags
                item["_title_score"] = title_score
                if safe_mode:
                    if item["_title_rating"] != "safe":
                        continue
                    if _is_sensitive(" ".join([item["raw_title"]] + title_tags)):
                        continue
                candidates.append(item)
                if len(candidates) >= limit:
                    break
            if new_count == 0:
                break
            # 每页 42；pid 是偏移量（0, 42, 84 …）。即使某页不足 42 也再翻一页确认无新 ID。
            post_offset = page * _GEL_PAGE_SIZE
        if target_error:
            errors.append(target_error)
        reporter.emit(
            "gelbooru", 0, 0, "Gelbooru：标签 %s 已找到 %d 个候选" % (query, len(candidates))
        )

    total = len(candidates)
    if total == 0:
        if not errors and targets:
            if safe_mode:
                note = "Gelbooru 标签没有匹配到可抓取的 general 图片/视频作品（可能无结果或结果过少被过滤）"
            else:
                note = "Gelbooru 标签没有匹配到可抓取的图片/视频作品（可能无结果）"
        reporter.emit("gelbooru", 0, 0, "Gelbooru：没有可抓取的作品")
        return [], errors, note, bool(errors)

    reporter.emit("gelbooru", 0, total, "Gelbooru：读取作品详情 0/%d" % total)
    tasks = [
        (lambda post_id=item["id"]: _gel_view(client, post_id)) for item in candidates
    ]
    pairs = _parallel(
        tasks,
        workers=3,
        on_done=lambda done, count, _index: reporter.emit(
            "gelbooru", done, count, "Gelbooru：读取作品详情 %d/%d" % (done, count)
        ),
    )
    metadata: list[dict[str, Any]] = []
    failures: list[tuple[str, str]] = []
    safe_filtered = 0
    for index, (status, value) in enumerate(pairs):
        item = candidates[index]
        post_id = item["id"]
        if status == "err":
            reason = str(value) if isinstance(value, _SourceError) else _brief_exc(value)
            failures.append((post_id, reason))
            continue
        info = value
        # 按任务口径：rating 优先从列表 title（rating:general 等）解析；
        # title 缺失时才用详情页 meta rating。
        rating_token = item["_title_rating"]
        if not rating_token or rating_token == "unknown":
            rating_token = str(info.get("rating_token") or "")
        rating = _gel_rating_enum(rating_token)
        if rating == "unknown":
            rating = _gel_rating_enum(info.get("rating_token"))
        # 按任务口径：tags 从 title 分解（去掉 rating:/score:）；详情页标签仅兜底。
        tags = list(item["_title_tags"])
        if not tags:
            tags = list(info.get("tags") or [])
        if safe_mode:
            if rating != "safe" or _is_sensitive(
                " ".join([item["raw_title"]] + tags + list(info.get("tags") or []))
            ):
                safe_filtered += 1
                continue
        image_url = str(info.get("image_url") or "").strip()
        if not image_url:
            failures.append((post_id, "详情页没有可下载的原图/视频地址"))
            continue
        is_video = bool(info.get("is_video")) or bool(item.get("is_video"))
        if is_video and not _gel_is_video_url(image_url):
            failures.append((post_id, "详情页未找到可下载的视频文件地址（仅返回封面/缩略图）"))
            continue
        if not is_video and _gel_is_video_url(image_url):
            is_video = True
        width = _to_int(info.get("width"))
        height = _to_int(info.get("height"))
        created_at = _iso_to_utc(info.get("posted"), timezone.utc) if info.get("posted") else ""
        metadata.append(
            {
                "key": "gelbooru_%s" % post_id,
                "work_id": post_id,
                "source": "gelbooru",
                "title": "gelbooru #%s" % post_id,
                "url": "%s/index.php?page=post&s=view&id=%s" % (_GEL_BASE, post_id),
                "original_url": image_url,
                "author": "Gelbooru",
                "tags": tags,
                "created_at": created_at,
                "rating": rating,
                "likes": 0,
                "bookmarks": 0,
                "replies": 0,
                "reposts": 0,
                "views": 0,
                "width": width,
                "height": height,
                "page_count": 1,
                "score": _to_int(item.get("_title_score"), 0),
                "_image_url": image_url,
                "_download_headers": {
                    "User-Agent": _UA,
                    "Referer": _GEL_BASE + "/",
                    "Accept": (
                        "video/webm,video/mp4,video/*;q=0.9,*/*;q=0.8"
                        if is_video
                        else "image/avif,image/webp,image/apng,image/*,*/*;q=0.8"
                    ),
                },
                **({"media_type": "video", "is_video": True} if is_video else {}),
            }
        )
    if failures:
        errors.append(_format_item_errors("Gelbooru 作品详情获取失败", failures))

    works, download_errors = _download_candidates(
        client, metadata, artist_id, media_dir, "Gelbooru", "gelbooru", reporter
    )
    errors.extend(download_errors)
    if not works and not errors:
        if safe_filtered:
            note = "Gelbooru：%d 件作品被安全模式过滤，未获取到可抓取作品" % safe_filtered
        else:
            note = "Gelbooru 未获取到可抓取作品"
        reporter.emit("gelbooru", 0, 0, note)
    elif works:
        reporter.emit(
            "gelbooru",
            len(works),
            len(works),
            "Gelbooru：完成 %d 件作品" % len(works) + ("（%d 条错误）" % len(errors) if errors else ""),
        )
    else:
        reporter.emit("gelbooru", 0, 0, "Gelbooru：未获取到可用作品")
    return works, errors, note, bool(errors)


# ---------------------------------------------------------------------------
# 汇总 / 写盘 / 清理 / 对外入口
# ---------------------------------------------------------------------------
def _validate_artist_id(artist_id: Any) -> str:
    if not isinstance(artist_id, str):
        raise ValueError("artist_id 必须是字符串。")
    aid = artist_id.strip()
    if not aid:
        raise ValueError("artist_id 不能为空。")
    if (
        aid in (".", "..")
        or len(aid) > 120
        or any(ch in aid for ch in '/\\:*?"<>|')
        or any(ord(ch) < 32 for ch in aid)
    ):
        raise ValueError(
            "artist_id 不合法：%s（不能包含路径分隔符、系统保留字符或控制字符）。" % _preview(artist_id, 40)
        )
    return aid


def _resolve_limit(max_works: Any) -> int:
    if max_works is None:
        return _DEFAULT_MAX_WORKS
    if isinstance(max_works, bool):
        raise ValueError("max_works 必须是正整数。")
    if isinstance(max_works, float) and not max_works.is_integer():
        raise ValueError("max_works 必须是正整数。")
    try:
        value = int(max_works)
    except (TypeError, ValueError):
        raise ValueError("max_works 必须是正整数。")
    if value < 1:
        raise ValueError("max_works 必须是正整数（≥1）。")
    return min(value, _MAX_WORKS_CAP)


def _resolve_dir(value: Any, default: Path, name: str) -> Path:
    if value is None or (isinstance(value, str) and not value.strip()):
        return default
    try:
        return Path(value).expanduser()
    except TypeError:
        raise ValueError("%s 必须是路径字符串或 pathlib.Path。" % name)


def _sort_works(works: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """created_at 倒序；缺失的排最后；稳定排序保留来源顺序与来源内原顺序。"""
    dated: list[tuple[str, int, dict[str, Any]]] = []
    undated: list[tuple[int, dict[str, Any]]] = []
    for index, work in enumerate(works):
        created = str(work.get("created_at") or "").strip()
        if created:
            dated.append((created, index, work))
        else:
            undated.append((index, work))
    dated.sort(key=lambda item: item[0], reverse=True)
    return [work for _, _, work in dated] + [work for _, work in undated]


def _cleanup_unreferenced_images(
    media_root: Path, artist_id: str, works: list[dict[str, Any]]
) -> list[str]:
    """写盘成功后删除该画师 crawler 目录中未被新 works 引用的图片/视频与残留临时文件。"""
    errors: list[str] = []
    dest_dir = media_root / "crawler" / artist_id
    try:
        if not dest_dir.is_dir():
            return errors
        entries = list(dest_dir.iterdir())
    except OSError as exc:
        return ["读取图片目录失败：%s" % exc]
    referenced: set[str] = set()
    for work in works:
        for field in ("image", "thumb"):
            value = str(work.get(field) or "")
            if value:
                referenced.add(Path(value).name)
    for entry in entries:
        try:
            if not entry.is_file():
                continue
            name = entry.name
            if name in referenced:
                continue
            ext = entry.suffix.casefold().lstrip(".")
            is_temp = (
                name.startswith(".dl-")
                or name.startswith(".conv-")
                or name.endswith(".part")
                or name.endswith(".tmp")
            )
            if ext in _MEDIA_EXTS or is_temp:
                entry.unlink()
        except OSError as exc:
            errors.append("%s：%s" % (entry.name, exc))
    return errors


_X_SNOWFLAKE_RE = re.compile(r"(?<!\d)(\d{17,20})(?!\d)")
_X_SNOWFLAKE_EPOCH_MS = 1288834974657


def _snowflake_to_utc(value: Any) -> str:
    """由 X/Twitter 状态 ID（snowflake）推导 UTC 时间；非 X ID 返回空串。"""
    for raw in _X_SNOWFLAKE_RE.findall(str(value or "")):
        try:
            ms = (int(raw) >> 22) + _X_SNOWFLAKE_EPOCH_MS
            dt = datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            continue
        if 2006 <= dt.year <= 2100:
            return dt.strftime("%Y-%m-%d %H:%M:%S")
    return ""


def _work_date_utc(work: Any) -> str:
    """作品的 UTC 时间（YYYY-MM-DD HH:MM:SS）；X 旧数据缺失 created_at 时由 tweet_id/key/url 推导。"""
    if not isinstance(work, dict):
        return ""
    for field in ("created_at", "create_date", "date", "published_at", "publish_time"):
        value = _iso_to_utc(work.get(field))
        if value:
            return value
    if str(work.get("source") or "").strip().casefold() in ("twitter", "x"):
        parts = [str(work.get(field) or "") for field in ("tweet_id", "status_id", "work_id", "id", "key", "url")]
        return _snowflake_to_utc(" ".join(parts))
    return ""


def _work_identity(work: Any) -> str:
    """稳定的作品身份键；旧 works 与本次新抓作品都带 key（缺失时回退到 URL 等）。"""
    if not isinstance(work, dict):
        return ""
    for field in ("key", "work_id", "id", "url", "eagle_item_id"):
        value = str(work.get(field) or "").strip()
        if value:
            return field + ":" + value
    return "title:%s|%s" % (str(work.get("title") or ""), str(work.get("image") or ""))


def _incremental_cutoff(works: list[dict[str, Any]]) -> str:
    """旧作品中最新的 UTC 日期；没有任何可判定日期时返回空串（该平台回退全量）。"""
    dates = [d for d in (_work_date_utc(w) for w in works) if d]
    return max(dates) if dates else ""


def _filter_incremental_new(
    previous: list[dict[str, Any]], fresh: list[dict[str, Any]], cutoff: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """从本次抓取结果中只保留增量新作，返回 (新作品, 旧作品中需保留的部分)。

    * 身份键不在旧作品里：一律保留（canonical 作品集内缺失的旧作也要补回，如 Pixiv 第 2 页
      及更早作品；同时自然覆盖所有日期晚于 cutoff 的新作）；
    * 身份键已在旧作品里：仅当带日期且 created_at > cutoff 时用新作覆盖旧作，否则保留旧作；
    * 早于 cutoff 且身份未知的作品保留（用于补齐旧作）；其是否存在由上游来源决定
      （Pixiv 用 known_ids 精确筛出未收录作品；其他来源沿用日期预过滤）。
    """
    prev = [w for w in previous if isinstance(w, dict)]
    prev_by_identity = {_work_identity(w): w for w in prev}
    seen: set[str] = set()
    kept: list[dict[str, Any]] = []
    for work in fresh:
        if not isinstance(work, dict):
            continue
        ident = _work_identity(work)
        if not ident or ident in seen:
            continue
        created = _work_date_utc(work)
        if ident in prev_by_identity:
            # 旧作已存在：只有严格晚于截止日期的新版本才覆盖；边界/更早的旧作保留旧对象与 Eagle 引用。
            if not created or created <= cutoff:
                continue
        seen.add(ident)
        kept.append(work)
    merged_old = [w for w in prev if _work_identity(w) not in seen]
    return kept, merged_old


def crawl_artist(
    artist_id: str,
    targets: Any,
    safe_mode: bool = True,
    data_dir: Any = None,
    media_dir: Any = None,
    progress: Optional[Callable[..., Any]] = None,
    max_works: Any = None,
    only_platform: Optional[str] = None,
    eagle_upload: bool = False,
    eagle_folder_id: str = "",
    eagle_artist: Optional[dict[str, Any]] = None,
    eagle_base_url: str = "http://127.0.0.1:8788",
    eagle_data_dir: Any = None,
    eagle_timeout: float = 60.0,
    use_chrome_bridge: Optional[bool] = None,
    cancel_event: Optional[Any] = None,
    incremental: bool = False,
    eagle_deferred: bool = False,
) -> dict[str, Any]:
    """抓取各来源并合并，下载图片、原子写盘。

    * only_platform=None：按全部已配置来源重新抓取（旧行为）。
    * only_platform="<platform>"：只抓该来源；其他来源已有作品原样保留，
      目标仍按本次传入的 targets 统一保存。该来源失败且无作品时不覆盖旧文件。
    * eagle_upload=True：抓取结束后把本地临时图片加入 Eagle，把 works 的
      image/thumb 改写为绝对 Eagle 媒体 URL 后再写盘；写盘成功后清理本地图片。
      Eagle 入库失败时不覆盖旧 works，并删除本次新增的临时图片。默认 False 保持旧行为。

    参数错误（artist_id/targets 不合法、没有目标、max_works 非正整数、
    不支持的 only_platform 或所选来源没有目标）抛 ValueError；单个来源或
    图片的错误只记入 sources.<source>.errors，不抛异常。

    task-57：`use_chrome_bridge=None`（默认自动）时，X/Pixiv 在 Chrome 登录态
    采集通道在线时只走 Chrome 来源；Chrome 已连接但失败不回退匿名旧直连。
    通道未连接时保留旧直连并在 note 说明。显式 True 强制 Chrome，False 强制旧路径。

    incremental=True：对「已有旧作品且能判定旧作品最新日期」的来源做增量更新：
    把旧作品最大日期作为 cutoff 传给 Chrome 采集（since），抓回后仅保留日期
    >= cutoff 的新作品，与旧作品合并后只上传新增作品到 Eagle；旧作品（含其
    Eagle 引用）原样保留。没有旧作品或旧作品没有可用日期的来源仍全量抓取。
    """
    aid = _validate_artist_id(artist_id)
    normalized = normalize_targets(targets)
    selected: Optional[str] = None
    if only_platform is not None:
        selected = str(only_platform).strip()
        if selected not in PLATFORMS:
            raise ValueError("不支持的平台：%s" % _preview(only_platform, 30))
        if not normalized[selected]:
            raise ValueError(
                "没有可抓取的 %s 目标：请至少填写一个 %s 目标。"
                % (_label(selected), _label(selected))
            )
    if not any(normalized[platform] for platform in PLATFORMS):
        raise ValueError("没有可抓取的爬虫目标：请至少填写一个爬取目标。")
    if isinstance(safe_mode, str):
        safe = safe_mode.strip().casefold() not in ("0", "false", "no", "off", "")
    else:
        safe = bool(safe_mode)
    if isinstance(incremental, str):
        incremental_enabled = incremental.strip().casefold() not in ("0", "false", "no", "off", "")
    else:
        incremental_enabled = bool(incremental)
    limit = _resolve_limit(max_works)
    default_data = _PROJECT_ROOT / "data"
    data_root = _resolve_dir(data_dir, default_data, "data_dir")
    media_root = _resolve_dir(media_dir, data_root / "images", "media_dir")
    reporter = _Reporter(progress)
    client = _HttpClient()

    works_path = data_root / "crawler" / "works" / ("%s.json" % aid)
    previous_doc_works: list[dict[str, Any]] = []
    try:
        if works_path.is_file():
            _prev_doc = json.loads(works_path.read_text(encoding="utf-8"))
            if isinstance(_prev_doc, dict):
                previous_doc_works = [w for w in (_prev_doc.get("works") or []) if isinstance(w, dict)]
    except (OSError, ValueError):
        previous_doc_works = []
    previous_by_source: dict[str, list[dict[str, Any]]] = {platform: [] for platform in PLATFORMS}
    previous_all_by_source: dict[str, list[dict[str, Any]]] = {platform: [] for platform in PLATFORMS}
    for _work in previous_doc_works:
        _source = str(_work.get("source") or "")
        if _source in PLATFORMS:
            previous_all_by_source[_source].append(_work)
    if selected:
        # 只抓单个来源时，保留其他来源已抓到的作品，避免行内抓取覆盖整份结果。
        try:
            previous_raw = json.loads(works_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            previous_raw = {}
        if isinstance(previous_raw, dict):
            for work in previous_raw.get("works") or []:
                if not isinstance(work, dict):
                    continue
                source = str(work.get("source") or "")
                if source in PLATFORMS and source != selected:
                    previous_by_source[source].append(work)

    source_works: dict[str, list[dict[str, Any]]] = {platform: [] for platform in PLATFORMS}
    source_errors: dict[str, list[str]] = {platform: [] for platform in PLATFORMS}
    source_notes: dict[str, str] = {platform: "" for platform in PLATFORMS}
    source_partial: dict[str, bool] = {platform: False for platform in PLATFORMS}

    source_functions: dict[str, Callable[..., tuple[list[dict[str, Any]], list[str], str, bool]]] = {
        "pixiv": _crawl_pixiv_source,
        "twitter": _crawl_twitter_source,
        "gelbooru": _crawl_gelbooru_source,
        "artstation": _crawl_artstation_source,
        "bilibili": _crawl_bilibili_source,
        "mihuashi": _crawl_mihuashi_source,
        "weibo": _crawl_weibo_source,
        "xiaohongshu": _crawl_xiaohongshu_source,
    }
    platforms_to_crawl = [selected] if selected else list(PLATFORMS)
    # 增量窗口：每个来源取旧作品的最新日期；只有已有旧作品且能得到日期才启用增量。
    incremental_cutoffs: dict[str, str] = {}
    incremental_pixiv_known_ids: set[str] = set()
    if incremental_enabled and max_works is None:
        for platform in platforms_to_crawl:
            prev_for_platform = previous_all_by_source.get(platform) or []
            if prev_for_platform:
                cutoff = _incremental_cutoff(prev_for_platform)
                if cutoff:
                    incremental_cutoffs[platform] = cutoff
                    if platform == "pixiv":
                        incremental_pixiv_known_ids = _pixiv_base_ids(prev_for_platform)
    incremental_active = bool(incremental_cutoffs)
    for platform in platforms_to_crawl:
        if cancel_event is not None and cancel_event.is_set():
            raise CrawlCancelled("抓取已取消。")
        configured = normalized[platform]
        if not configured:
            continue
        label = _label(platform)
        used_chrome = False
        chrome_connected = _chrome_bridge_ready() if platform in ("twitter", "pixiv") else False
        if platform in ("twitter", "pixiv"):
            if use_chrome_bridge is True or (use_chrome_bridge is None and chrome_connected):
                used_chrome = True
        try:
            if used_chrome:
                works, errors, note, partial = _crawl_chrome_source(
                    client, platform, configured, aid, media_root, safe, limit, reporter,
                    data_dir=data_root,
                    cancel_event=cancel_event,
                    since=incremental_cutoffs.get(platform, ""),
                    previous_identities={
                        _work_identity(w) for w in (previous_all_by_source.get(platform) or []) if isinstance(w, dict)
                    } if platform in incremental_cutoffs else None,
                    known_ids=incremental_pixiv_known_ids if platform == "pixiv" else None,
                )
            elif platform == "twitter" and source_functions[platform] is _crawl_twitter_source:
                works, errors, note, partial = source_functions[platform](
                    client, configured, aid, media_root, safe, limit, reporter,
                    data_dir=data_root,
                )
            else:
                works, errors, note, partial = source_functions[platform](
                    client, configured, aid, media_root, safe, limit, reporter
                )
            if (
                platform in ("twitter", "pixiv")
                and not used_chrome
                and use_chrome_bridge is None
                and not chrome_connected
            ):
                note = (str(note or "") + "；" if note else "") + "Chrome 登录态采集通道未连接，使用旧采集方式。"
        except CrawlCancelled:
            raise
        except Exception as exc:  # noqa: BLE001 - 来源异常不得拖垮整次抓取
            works, errors, note, partial = (
                [],
                ["%s 抓取异常：%s" % (label, _brief_exc(exc))],
                "",
                True,
            )
        source_works[platform] = list(works)
        source_errors[platform] = list(errors)
        source_notes[platform] = str(note or "")
        source_partial[platform] = bool(partial)

    if cancel_event is not None and cancel_event.is_set():
        raise CrawlCancelled("抓取已取消。")

    # 增量过滤：只保留比旧作品更新的作品；旧作品（及其 Eagle 引用）原样保留。
    previous_kept: dict[str, list[dict[str, Any]]] = {platform: [] for platform in PLATFORMS}
    new_counts: dict[str, int] = {platform: 0 for platform in PLATFORMS}
    upload_ids: set[int] = set()
    for platform in platforms_to_crawl:
        if platform in incremental_cutoffs:
            kept, merged_old = _filter_incremental_new(
                previous_all_by_source.get(platform) or [],
                source_works[platform],
                incremental_cutoffs[platform],
            )
            source_works[platform] = kept
            previous_kept[platform] = merged_old
            # 增量模式下旧作品无需重复上传 Eagle；仅新增候选进入上传列表。
            upload_ids.update(id(work) for work in kept)
            new_counts[platform] = len(kept)
        else:
            upload_ids.update(id(work) for work in source_works[platform])
            new_counts[platform] = len(source_works[platform])

    # task-55：读取 Twitter 资料关联链接 sidecar（只读本地文件，不触发其它平台抓取）。
    linked_accounts: list[dict[str, Any]] = []
    try:
        linked_accounts = _crawl_links.read_linked_accounts(data_root, aid)
    except Exception:
        linked_accounts = []

    all_works: list[dict[str, Any]] = []
    if selected:
        for platform in PLATFORMS:
            if platform == selected:
                all_works.extend(source_works[platform])
                all_works.extend(previous_kept[platform])
            else:
                all_works.extend(previous_by_source[platform])
    else:
        for platform in PLATFORMS:
            all_works.extend(source_works[platform])
            all_works.extend(previous_kept[platform])
    final_works = _sort_works(all_works)
    now = datetime.now().astimezone().isoformat(timespec="seconds")

    sources: dict[str, dict[str, Any]] = {}
    top_errors: list[str] = []
    top_notes: list[str] = []
    for platform in PLATFORMS:
        if selected and platform != selected:
            # 未参与本次抓取的来源：作品数沿用旧结果，清除上一轮的错误/提示，
            # 避免旧错误混入本次任务状态。
            sources[platform] = {
                "targets": list(normalized[platform]),
                "count": len(previous_by_source[platform]),
                "new_count": 0,
                "previous": len(previous_by_source[platform]),
                "total": len(previous_by_source[platform]),
                "errors": [],
            }
            continue
        _prev_count = len(previous_kept.get(platform) or [])
        entry: dict[str, Any] = {
            "targets": list(normalized[platform]),
            "count": len(source_works[platform]),
            "new_count": len(source_works[platform]),
            "previous": _prev_count,
            "total": len(source_works[platform]) + _prev_count,
            "errors": list(source_errors[platform]),
        }
        if source_notes[platform]:
            entry["note"] = source_notes[platform]
        if source_partial[platform]:
            entry["partial"] = True
        sources[platform] = entry
        label = _label(platform)
        for error in source_errors[platform]:
            top_errors.append("%s：%s" % (label, error))
        if source_notes[platform]:
            note_text = str(source_notes[platform])
            # 部分来源（如 Gelbooru）的 note 自身已带平台名前缀，避免出现
            # “Gelbooru：Gelbooru：…” 的重复。
            label_prefix = label + "："
            if note_text.startswith(label_prefix) or note_text.startswith(label + ":"):
                top_notes.append(note_text)
            else:
                top_notes.append("%s：%s" % (label, note_text))

    def build_result(
        works: list[dict[str, Any]], errors: list[str], notes: list[str]
    ) -> dict[str, Any]:
        if not works:
            _new_count = 0
        elif incremental_active:
            _new_count = sum(new_counts.values())
        else:
            _new_count = len(works)
        payload: dict[str, Any] = {
            "works": works,
            "sources": sources,
            "crawler_last": now,
            "safe_mode": safe,
            "incremental": incremental_active,
            "new_count": _new_count,
            "total_count": len(works),
        }
        if errors:
            payload["errors"] = errors
        if notes:
            payload["note"] = "；".join(notes)
        if linked_accounts:
            payload["linked_accounts"] = linked_accounts
        return payload

    selected_failed = bool(selected and not source_works[selected] and source_errors[selected])
    # 本次抓取没有作品且有错误：保留旧 works 文件与旧图片，返回空结果 + 错误。
    # 增量模式下若来源失败但旧作品仍在，则继续返回旧作品 + 错误（不丢本地缓存）。
    if (selected_failed and not incremental_active) or (not final_works and top_errors):
        reporter.emit(
            "done", 0, 0, "抓取失败：%d 条错误，未产出作品，已保留旧结果" % len(top_errors)
        )
        return build_result([], top_errors, top_notes)

    if cancel_event is not None and cancel_event.is_set():
        raise CrawlCancelled("抓取已取消。")

    # 只上传本次新增候选：增量模式下旧作品保留既有 Eagle 引用，不重复上传。
    upload_works = [work for work in final_works if id(work) in upload_ids]
    eagle_pending_error = ""
    eagle_upload_ok = False
    eagle_deferred_active = bool(eagle_upload and upload_works and eagle_deferred)
    if eagle_deferred_active:
        # 本地优先：先把图片完整保存在本地缓存并写盘，立即返回；Eagle 入库交给后端
        # 后台队列集中处理（单件慢/重复/超时都不阻塞抓取，失败也不回收已成功的图）。
        for work in upload_works:
            work["storage"] = "local"
            work["eagle_item_id"] = ""
        reporter.emit("save", 0, 1, "已保存本地缓存（新增 %d 件），Eagle 将后台入库…" % len(upload_works))
    elif eagle_upload and upload_works:
        try:
            try:
                import eagle_media as _eagle_media
            except ImportError:  # pragma: no cover - 包方式导入
                from app import eagle_media as _eagle_media
            folder_id = str(eagle_folder_id or (eagle_artist or {}).get("eagle_folder_id") or "").strip()
            updated_works = _eagle_media.upload_crawler_works(
                eagle_artist or {"id": aid},
                upload_works,
                media_root,
                folder_id=folder_id,
                base_url=eagle_base_url,
                data_dir=eagle_data_dir if eagle_data_dir is not None else data_root,
                timeout=eagle_timeout,
            )
            updated_by_identity = {
                _work_identity(work): work for work in updated_works if isinstance(work, dict)
            }
            for work in updated_works:
                if isinstance(work, dict):
                    work["storage"] = "eagle"
            final_works = [
                updated_by_identity.get(_work_identity(work), work) for work in final_works
            ]
            eagle_upload_ok = True
        except Exception as exc:  # noqa: BLE001 - Eagle 入库失败：保留本地缓存，稍后自动重试
            # 本地缓存策略：Eagle 不可用/超时/重复冲突时不再丢弃本次下载的图片和作品；
            # works 保留本地相对路径（/media/crawler/<aid>/... 可直接显示），
            # 并标记 eagle_pending，由后端自动或手动重试入库。旧作品保持原样。
            eagle_pending_error = "Eagle 入库失败：%s" % _brief_exc(exc)
            for work in upload_works:
                work["storage"] = "local"
                work["eagle_item_id"] = ""
            reporter.emit("save", 0, 1, "Eagle 暂不可用，先保存本地缓存（新增 %d 件）…" % len(upload_works))

    result = build_result(final_works, top_errors, top_notes)
    if eagle_deferred_active:
        result["eagle_pending"] = True
        result["eagle_deferred"] = True
    elif eagle_pending_error:
        result["eagle_pending"] = True
        result["eagle_error"] = eagle_pending_error
    elif eagle_upload_ok:
        result["eagle_pending"] = False
    try:
        reporter.emit("save", 0, 1, "保存爬虫结果 %d 件作品…" % len(final_works))
        _atomic_write_json(works_path, result)
        reporter.emit("save", 1, 1, "已保存 %s" % works_path)
    except OSError as exc:
        message = "保存爬虫结果失败：%s" % exc
        failed_errors = top_errors + [message]
        for platform in PLATFORMS:
            sources[platform]["count"] = 0
            sources[platform]["errors"] = list(source_errors[platform])
        reporter.emit("done", 0, 0, message)
        return build_result([], failed_errors, top_notes)

    # 仅在成功写盘后清理旧图。
    cleanup_errors = _cleanup_unreferenced_images(media_root, aid, final_works)
    if cleanup_errors:
        cleanup_message = "清理过期图片失败：%s" % "；".join(cleanup_errors[:3])
        top_errors = top_errors + [cleanup_message]
        result = build_result(final_works, top_errors, top_notes)
        try:
            _atomic_write_json(works_path, result)
        except OSError:
            pass
        reporter.emit("save", 1, 1, cleanup_message)

    if eagle_deferred_active:
        if incremental_active:
            new_total = sum(new_counts.values())
            message = "已保存本地缓存：新增 %d 件，当前共 %d 件作品（Eagle 后台入库中）" % (
                new_total, len(final_works),
            )
        else:
            message = "已保存本地缓存：%d 件作品（Eagle 后台入库中）" % len(final_works)
    elif eagle_pending_error:
        message = "已保存本地缓存：%d 件作品（%s，稍后自动重试入库）" % (
            len(final_works), eagle_pending_error,
        )
    elif incremental_active:
        new_total = sum(new_counts.values())
        if new_total > 0:
            message = "增量更新：新增 %d 件，当前共 %d 件作品" % (new_total, len(final_works))
        else:
            message = "增量更新：未发现新作品，当前共 %d 件作品" % len(final_works)
    else:
        message = "抓取完成：%d 件作品" % len(final_works)
    if top_errors:
        message += "，%d 条错误" % len(top_errors)
    reporter.emit("done", len(final_works), len(final_works), message)
    return result
