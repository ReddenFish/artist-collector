#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""小红书单篇图文抓取（供 app/crawler.py 后续集成；task-60 支持 Chrome 登录态 Cookie）。

只做公开 HTML 读取；若本机 Chrome 桥同步了小红书登录 Cookie，则仅在
小红书站点 host 的笔记请求上附带（短链首跳与图片 CDN 不附带）：
* 不填写账号密码、不调用登录接口；
* 不伪造或计算 X-s/X-t 签名；
* 不尝试绕过验证码、滑块或风控，遇到 403/429/验证码立即报错且不重试；
* 仅支持带 xsec_token 的 /explore/<noteId>、/discovery/item/<noteId> 笔记链接，
  以及 xhslink.com 短链；主页链接直接拒绝，不做批量主页抓取。

对外接口::

    crawl_xiaohongshu(client, targets, artist_id, media_dir,
                      safe_mode=True, limit=500, reporter=None)
        -> (works, errors, note, partial)

只依赖 requests + 标准库。client 参数保留以匹配合并到 crawler 的调用约定，
本模块不依赖它（自行创建 Session）。reporter 可为空，接口异常会被忽略。
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
import urllib.parse
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import requests

try:  # task-55：全站最小请求间隔
    import crawl_policy as _crawl_policy
except ImportError:  # pragma: no cover - 包方式导入
    from app import crawl_policy as _crawl_policy

try:  # task-60：Chrome 登录态 Cookie 只读 helper
    import crawler_auth as _crawler_auth
except ImportError:  # pragma: no cover - 包方式导入
    from app import crawler_auth as _crawler_auth

PLATFORM = "xiaohongshu"
SOURCE_LABEL = "小红书"
MAX_WORKS_CAP = 500

NOTE = (
    "小红书为单篇笔记图文抓取；仅支持带 xsec_token 的笔记链接，"
    "不支持主页批量；图片可能为 WebP 压缩图。"
)
PROFILE_ERROR = (
    "小红书仅支持单篇图文笔记链接（需带 xsec_token），不支持主页批量抓取。"
)
MISSING_TOKEN_ERROR = (
    "小红书仅支持带 xsec_token 的单篇图文笔记链接，请重新复制带 xsec_token "
    "的笔记链接（不支持主页批量抓取）。"
)
UNSUPPORTED_URL_ERROR = (
    "小红书链接格式不受支持：仅支持 /explore/<noteId>、/discovery/item/<noteId>"
    "（需带 xsec_token）或 xhslink.com 短链。"
)
TOKEN_HINT = "若 xsec_token 已过期，请重新复制带 xsec_token 的分享链接后再试。"
RISK_HINT = "遇到 403/429 或验证码时已停止请求，未重试、未尝试绕过；请稍后再试并降低频率。"

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36"
)
_HTML_HEADERS = {
    "User-Agent": _UA,
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "image/avif,image/webp,*/*;q=0.8"
    ),
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
    "Upgrade-Insecure-Requests": "1",
}
_IMAGE_HEADERS = {
    "User-Agent": _UA,
    "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Referer": "https://www.xiaohongshu.com/",
}
_HTML_TIMEOUT = (8, 25)
_IMAGE_TIMEOUT = (8, 30)
_IMAGE_MAX_BYTES = 30 * 1024 * 1024
_IMAGE_RETRIES = 2
_IMAGE_CHUNK_BYTES = 64 * 1024
_IMAGE_RETRY_STATUS = {408, 500, 502, 503, 504}
_IMAGE_RISK_STATUS = {401, 403, 406, 429, 461}
_HTML_RISK_STATUS = {401, 403, 406, 429, 461}
_RETRY_SLEEP_BASE = 0.8

_XHS_HOSTS = {"www.xiaohongshu.com", "xiaohongshu.com", "m.xiaohongshu.com"}
_SHORT_HOSTS = {"xhslink.com", "www.xhslink.com", "xhslink.cn", "www.xhslink.cn"}
_NOTE_PATH_RE = re.compile(r"^/(?:explore|discovery/item)/([^/]+)/?$", re.I)
_PROFILE_PATH_RE = re.compile(r"^/user/profile(?:/|$)", re.I)
_NOTE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,96}$")
_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")
_STATE_MARKER_RE = re.compile(r"window\.__INITIAL_STATE__\s*=\s*")
_TOKEN_IN_TEXT_RE = re.compile(r"(?i)(xsec_token=)[^&\s'\"<>]+")
_JS_IDENT_RE = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*")
_ZERO_WIDTH = "\ufeff\u200b\u200c\u200d\u2060"

_IMAGE_CONTENT_TYPE_EXT = {
    "image/jpeg": "jpg",
    "image/jpg": "jpg",
    "image/pjpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "image/gif": "gif",
    "image/avif": "avif",
    "image/bmp": "bmp",
    "image/x-ms-bmp": "bmp",
    "image/heic": "heic",
    "image/heif": "heif",
    "image/tiff": "tiff",
    "image/x-icon": "ico",
    "image/vnd.microsoft.icon": "ico",
}
_IMAGE_EXTS = {
    "jpg", "jpeg", "png", "webp", "gif", "avif", "bmp", "heic", "heif", "tiff", "ico",
}
_NON_IMAGE_CONTENT_TYPES = {
    "application/json", "application/ld+json", "application/xml",
    "application/xhtml+xml", "application/javascript", "text/plain",
}

# 安全模式口径优先复用项目现有词表（与 app/crawler.py 一致），单独使用时回退到同词表。
try:
    from importers import _is_sensitive as _is_sensitive  # type: ignore
except Exception:  # pragma: no cover - 取决于 import 路径
    try:
        from app.importers import _is_sensitive as _is_sensitive  # type: ignore
    except Exception:

        _FALLBACK_SENSITIVE_WORDS = (
            "r-18", "r18", "r-18g", "r18g", "r-15", "r15", "成人", "色情", "涩图", "瑟图",
            "ロリ", "loli", "child", "幼女", "幼児", "shota", "ショタ", "正太",
            "rape", "レイプ", "強姦", "强奸", "輪姦", "轮奸", "陵辱", "凌辱", "調教", "调教",
            "奴隷", "奴隶", "監禁", "监禁", "近親", "近亲", "インセスト", "寝取られ", "ntr",
            "guro", "グロ", "猟奇", "猎奇", "触手", "排泄", "スカトロ", "孕ませ", "妊娠",
            "売春", "援交", "梅毒", "暴行", "暴力", "虐待", "asmr", "fetish", "nsfw", "porn",
            "おっぱい", "乳首", "裸", "全裸", "半裸", "無修正", "无修正", "中出", "性交",
            "セックス",
        )

        def _is_sensitive(text: Any) -> bool:
            low = str(text or "").casefold()
            return any(word in low for word in _FALLBACK_SENSITIVE_WORDS)


class _XhsError(Exception):
    """单条链接/图片的可读错误；risk=True 表示遇到限流、拒绝或验证码信号。"""

    def __init__(
        self,
        message: str,
        *,
        risk: bool = False,
        token_hint: bool = False,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.risk = bool(risk)
        self.token_hint = bool(token_hint)
        self.retryable = bool(retryable)


@dataclass
class _Target:
    original: str
    fetch_url: str
    kind: str  # "note" | "short"
    note_id: str = ""
    token: str = ""


def _as_bool(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().casefold() not in ("0", "false", "no", "off", "")
    return bool(value)


def _resolve_limit(limit: Any) -> int:
    if isinstance(limit, bool):
        raise ValueError("limit 必须是正整数。")
    if isinstance(limit, float) and not limit.is_integer():
        raise ValueError("limit 必须是正整数。")
    try:
        value = int(limit)
    except (TypeError, ValueError):
        raise ValueError("limit 必须是正整数。")
    if value < 1:
        raise ValueError("limit 必须是正整数（≥1）。")
    return min(value, MAX_WORKS_CAP)


def _validate_artist_id(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("artist_id 必须是字符串。")
    aid = value.strip()
    if (
        not aid
        or aid in (".", "..")
        or any(ch in aid for ch in '/\\:*?"<>|')
        or any(ord(ch) < 32 for ch in aid)
        or aid.endswith((" ", "."))
    ):
        raise ValueError("artist_id 不合法：不能包含路径分隔符、系统保留字符或控制字符。")
    return aid


def _resolve_media_dir(value: Any) -> Path:
    if value is None or (isinstance(value, str) and not value.strip()):
        raise ValueError("media_dir 不能为空。")
    try:
        return Path(value).expanduser()
    except TypeError:
        raise ValueError("media_dir 必须是路径字符串或 pathlib.Path。")


def _redact(text: Any) -> str:
    return _TOKEN_IN_TEXT_RE.sub(r"\1***", str(text or ""))


def _brief_exc(exc: BaseException, limit: int = 180) -> str:
    text = str(exc) or exc.__class__.__name__
    return _redact(text.replace("\r", " ").replace("\n", " "))[:limit]


def _raw_label(raw: Any) -> str:
    text = _redact(str(raw or "")).strip()
    return text[:100] or "<空链接>"


def _target_label(target: _Target) -> str:
    if target.kind == "note" and target.note_id:
        return "笔记 %s" % target.note_id
    try:
        parts = urllib.parse.urlsplit(target.original)
        label = "%s%s" % (parts.netloc, parts.path)
        return label[:100] or "短链"
    except Exception:
        return "小红书短链"


def _format_error(reason: str, label: str) -> str:
    return "%s（%s）" % (str(reason).strip(), label)


def _emit(
    reporter: Any, phase: str, done: int, total: int, message: str
) -> None:
    """尽力汇报进度；reporter 为空、接口不同或回调抛错都不影响抓取。"""
    if reporter is None:
        return
    try:
        emit = getattr(reporter, "emit", None)
        if callable(emit):
            emit(str(phase), int(done), int(total), str(message))
        elif callable(reporter):
            reporter(str(phase), int(done), int(total), str(message))
        else:
            callback = getattr(reporter, "callback", None)
            if callable(callback):
                callback(str(phase), int(done), int(total), str(message))
    except Exception:
        pass


# ---------------------------------------------------------------------------
# 链接校验：只允许单篇图文笔记链接或小红书短链
# ---------------------------------------------------------------------------


def _parse_target(raw: Any) -> tuple[Optional[_Target], Optional[str], bool]:
    """返回 (target, error, token_hint)；不发起网络请求。"""
    if not isinstance(raw, str):
        return None, UNSUPPORTED_URL_ERROR, False
    text = raw.translate({ord(ch): None for ch in _ZERO_WIDTH}).strip()
    if not text:
        return None, UNSUPPORTED_URL_ERROR, False
    if text.startswith("//"):
        text = "https:" + text
    elif not _SCHEME_RE.match(text):
        # 仅方便用户只贴 www.xiaohongshu.com/... 的情况；非法 scheme 仍由下方拒绝。
        text = "https://" + text
    try:
        parts = urllib.parse.urlsplit(text)
        scheme = (parts.scheme or "").lower()
        host = (parts.hostname or "").lower().rstrip(".")
        port = parts.port
    except ValueError:
        return None, UNSUPPORTED_URL_ERROR, False
    if scheme not in ("http", "https") or not host:
        return None, UNSUPPORTED_URL_ERROR, False
    if parts.username is not None or parts.password is not None:
        return None, UNSUPPORTED_URL_ERROR, False
    if port is not None and not (
        (scheme == "http" and port == 80) or (scheme == "https" and port == 443)
    ):
        return None, UNSUPPORTED_URL_ERROR, False

    if host in _SHORT_HOSTS:
        path = parts.path or "/"
        if _PROFILE_PATH_RE.match(urllib.parse.unquote(path)):
            return None, PROFILE_ERROR, False
        if not path.strip("/"):
            return None, UNSUPPORTED_URL_ERROR, False
        fetch_url = urllib.parse.urlunsplit(("https", host, path, parts.query, ""))
        return _Target(original=fetch_url, fetch_url=fetch_url, kind="short"), None, False

    if host not in _XHS_HOSTS:
        return None, UNSUPPORTED_URL_ERROR, False

    path = urllib.parse.unquote(parts.path or "")
    if _PROFILE_PATH_RE.match(path):
        return None, PROFILE_ERROR, False
    match = _NOTE_PATH_RE.match(path)
    if not match or not _NOTE_ID_RE.fullmatch(match.group(1)):
        return None, UNSUPPORTED_URL_ERROR, False
    note_id = match.group(1)
    token = ""
    try:
        query = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    except ValueError:
        query = []
    for key, value in query:
        if key.casefold() == "xsec_token" and str(value or "").strip():
            token = str(value).strip()
            break
    if not token:
        return None, MISSING_TOKEN_ERROR, True
    original = urllib.parse.urlunsplit(("https", host, path, parts.query, ""))
    return _Target(
        original=original,
        fetch_url=original,
        kind="note",
        note_id=note_id,
        token=token,
    ), None, False


def _url_kind(url: str) -> tuple[str, str]:
    """识别请求最终 URL 的类型，供短链解析/登录墙/主页判断。"""
    try:
        parts = urllib.parse.urlsplit(str(url or ""))
        host = (parts.hostname or "").lower().rstrip(".")
        path = urllib.parse.unquote(parts.path or "")
    except ValueError:
        return "foreign", ""
    if _is_login_url(url):
        return "login", ""
    if _PROFILE_PATH_RE.match(path):
        return "profile", ""
    if host in _XHS_HOSTS:
        match = _NOTE_PATH_RE.match(path or "/")
        if match and _NOTE_ID_RE.fullmatch(match.group(1)):
            return "note", match.group(1)
        return "other", ""
    if host in _SHORT_HOSTS:
        return "short", ""
    return "foreign", ""


def _is_login_url(url: str) -> bool:
    try:
        parts = urllib.parse.urlsplit(str(url or ""))
        host = (parts.hostname or "").lower().rstrip(".")
        path = urllib.parse.unquote(parts.path or "")
    except ValueError:
        return False
    low_path = path.casefold()
    if any(word in low_path for word in ("login", "signin", "website-login")):
        return True
    low_host = host.casefold()
    if "xiaohongshu.com" in low_host and host not in _XHS_HOSTS:
        if any(word in low_host for word in ("passport", "login", "account", "sso")):
            return True
    return False


# ---------------------------------------------------------------------------
# __INITIAL_STATE__ 解码 / 笔记详情提取
# ---------------------------------------------------------------------------


def _extract_state_json_text(html_text: str) -> str:
    marker = _STATE_MARKER_RE.search(html_text or "")
    if not marker:
        return ""
    pos = marker.end()
    while pos < len(html_text) and html_text[pos] in " \t\r\n":
        pos += 1
    if pos >= len(html_text):
        return ""
    if html_text[pos] != "{":
        found = re.search(r"(\{.*?\})\s*;?\s*</script>", html_text[pos:], re.S)
        return found.group(1) if found else ""
    # JSON 字符串里可能含大括号/转义引号，用简单的括号配对找到对象结尾。
    depth = 0
    quote: Optional[str] = None
    escaped = False
    for index in range(pos, len(html_text)):
        ch = html_text[index]
        if quote is not None:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                quote = None
            continue
        if ch in ('"', "'"):
            quote = ch
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return html_text[pos : index + 1]
    return ""


def _js_to_json_loose(text: str) -> str:
    """把 SSR 内嵌对象中的 undefined / NaN / new Set([...]) / new Map(...) 转成 JSON。"""
    out: list[str] = []
    index = 0
    length = len(text)
    while index < length:
        ch = text[index]
        if ch == '"':
            end = index + 1
            while end < length:
                if text[end] == "\\":
                    end += 2
                    continue
                if text[end] == '"':
                    end += 1
                    break
                end += 1
            out.append(text[index:end])
            index = end
            continue
        if ch == "n" and text.startswith("new", index):
            wrapper = re.match(r"new\s+(Set|Map)\s*\(", text[index:])
            if wrapper:
                kind = wrapper.group(1)
                start = index + wrapper.end()
                depth = 1
                cursor = start
                while cursor < length:
                    cur = text[cursor]
                    if cur == '"':
                        cursor += 1
                        while cursor < length:
                            if text[cursor] == "\\":
                                cursor += 2
                                continue
                            if text[cursor] == '"':
                                cursor += 1
                                break
                            cursor += 1
                        continue
                    if cur == "(":
                        depth += 1
                    elif cur == ")":
                        depth -= 1
                        if depth == 0:
                            break
                    cursor += 1
                inner = text[start:cursor].strip()
                if kind == "Set":
                    out.append(_js_to_json_loose(inner) if inner.startswith("[") else "[]")
                else:
                    out.append("{}")
                index = cursor + 1
                continue
        ident = _JS_IDENT_RE.match(text, index)
        if ident:
            word = ident.group(0)
            if word == "undefined":
                out.append("null")
            elif word in ("NaN", "Infinity"):
                out.append("null")
            elif word not in ("true", "false", "null") and re.match(
                r"\s*:", text[ident.end() :]
            ):
                # JavaScript 对象字面量允许未加引号的 key；转成合法 JSON 字符串 key。
                out.append(json.dumps(word))
            else:
                out.append(word)
            index = ident.end()
            continue
        out.append(ch)
        index += 1
    return "".join(out)


def _parse_state(html_text: str) -> Optional[dict[str, Any]]:
    raw = _extract_state_json_text(html_text)
    if not raw:
        return None
    try:
        parsed = json.loads(_js_to_json_loose(raw))
    except (TypeError, ValueError):
        # 个别页面可能仍是旧式纯文本替换即可解析的 JSON。
        try:
            fallback = raw.replace("undefined", "null")
            fallback = re.sub(
                r"new\s+Set\s*\(\[(.*?)\]\)", lambda m: "[" + m.group(1) + "]", fallback, flags=re.S
            )
            parsed = json.loads(fallback)
        except (TypeError, ValueError):
            return None
    return parsed if isinstance(parsed, dict) else None


def _state_note_hint(state: Optional[Mapping[str, Any]]) -> str:
    if not isinstance(state, Mapping):
        return ""
    root = state.get("note")
    if not isinstance(root, Mapping):
        return ""
    for key in ("currentNoteId", "firstNoteId"):
        value = root.get(key)
        if value:
            return str(value).strip()
    return ""


def _select_note(
    state: Optional[Mapping[str, Any]], wanted_id: str = ""
) -> tuple[Optional[Mapping[str, Any]], str]:
    """从 state.note.noteDetailMap 取目标笔记；返回 (note, reason)。"""
    if not isinstance(state, Mapping):
        return None, "no_state"
    note_root = state.get("note")
    if not isinstance(note_root, Mapping):
        return None, "missing_map"
    detail = note_root.get("noteDetailMap")
    if not isinstance(detail, Mapping) or not detail:
        return None, "missing_map"
    entries: dict[str, Mapping[str, Any]] = {}
    for key, entry in detail.items():
        if not isinstance(entry, Mapping):
            continue
        note = entry.get("note")
        if not isinstance(note, Mapping) or not note:
            continue
        id_value = str(note.get("noteId") or note.get("id") or key or "").strip()
        if id_value:
            entries[id_value] = note
    if not entries:
        return None, "empty_map"
    wanted = str(wanted_id or "").strip()
    if wanted:
        found = entries.get(wanted)
        if found is not None:
            return found, ""
        return None, "not_found"
    hint = _state_note_hint(state)
    if hint and hint in entries:
        return entries[hint], ""
    return next(iter(entries.values())), ""


def _looks_like_captcha(html_text: str, state_missing: bool) -> bool:
    text = str(html_text or "")
    strong_markers = (
        "验证码", "安全验证", "滑块验证", "滑动验证", "滑块",
        "当前笔记暂时无法浏览", "访问频次异常", "访问过于频繁",
        "操作频繁，请稍后再试", "captcha-verify", "captcha_verify",
    )
    if any(marker in text for marker in strong_markers):
        return True
    if state_missing:
        low = text.casefold()
        return len(text) < 30000 and ("captcha" in low or ("slider" in low and "verify" in low))
    return False


def _looks_like_login_html(html_text: str) -> bool:
    markers = (
        "website-login", "web-login", "登录小红书", "登录后查看",
        "login-container", "passport.xiaohongshu.com",
    )
    low = str(html_text or "").casefold()
    return any(marker.casefold() in low for marker in markers)


def _response_text(response: requests.Response) -> str:
    raw = response.content
    encoding = (response.encoding or "").strip()
    if not encoding or encoding.casefold() in ("iso-8859-1", "latin-1"):
        encoding = "utf-8"
    try:
        text = raw.decode(encoding, errors="replace")
    except LookupError:
        text = raw.decode("utf-8", errors="replace")
    return text.lstrip("\ufeff")


def _resolved_note_url(
    note: Mapping[str, Any], note_id: str, final_url: str, fallback_original: str
) -> str:
    """短链解析后生成可回访的笔记 URL；尽量保留/补上 xsec_token。"""
    state_token = str(note.get("xsecToken") or "").strip()
    try:
        parts = urllib.parse.urlsplit(final_url or "")
        host = (parts.hostname or "").lower().rstrip(".")
        path = urllib.parse.unquote(parts.path or "")
    except ValueError:
        return fallback_original
    if host in _XHS_HOSTS and _NOTE_PATH_RE.match(path):
        query = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
        has_token = any(
            key.casefold() == "xsec_token" and str(value or "").strip()
            for key, value in query
        )
        if has_token:
            return urllib.parse.urlunsplit(("https", host, path, parts.query, ""))
        if state_token:
            query = [(k, v) for k, v in query if k.casefold() != "xsec_token"]
            query.append(("xsec_token", state_token))
            return urllib.parse.urlunsplit(
                ("https", host, path, urllib.parse.urlencode(query), "")
            )
        return urllib.parse.urlunsplit(("https", host, path, parts.query, ""))
    if not state_token:
        return fallback_original
    query = [("xsec_token", state_token)]
    source = ""
    try:
        final_query = urllib.parse.parse_qs(urllib.parse.urlsplit(final_url or "").query)
        source = str((final_query.get("xsec_source") or [""])[0]).strip()
    except ValueError:
        source = ""
    if source:
        query.append(("xsec_source", source))
    return "https://www.xiaohongshu.com/explore/%s?%s" % (
        urllib.parse.quote(note_id, safe=""),
        urllib.parse.urlencode(query),
    )


# ---------------------------------------------------------------------------
# 单篇笔记 HTML 读取（只 GET 一次；不重试；不登录）
# ---------------------------------------------------------------------------


def _fetch_note(target: _Target) -> tuple[Mapping[str, Any], str, str]:
    """读取一页笔记 SSR 并解析；仅对小红书站点 host 附带登录 Cookie。"""
    response: Optional[requests.Response] = None
    try:
        with requests.Session() as session:
            # 全新 Session；仅对白名单站点 host 注入 Cookie（短链首跳/xhslink 不附带）。
            session.cookies.clear()
            try:
                _crawl_policy.wait_for_slot(target.fetch_url)
                html_headers = _crawler_auth.site_request_headers(
                    "xiaohongshu", target.fetch_url, _HTML_HEADERS
                )
                response = session.get(
                    target.fetch_url,
                    headers=html_headers,
                    timeout=_HTML_TIMEOUT,
                    allow_redirects=True,
                )
            except requests.RequestException as exc:
                raise _XhsError("访问小红书失败（网络错误：%s）" % _brief_exc(exc))
            status = int(response.status_code)
            final_url = str(response.url or target.fetch_url)
            login_url = _is_login_url(final_url)
            if status in (401, 403):
                raise _XhsError(
                    "小红书返回 HTTP %d（需要登录或访问被拒绝/可能触发风控），已停止且未重试。"
                    % status,
                    risk=True,
                    token_hint=True,
                )
            if status == 429:
                raise _XhsError(
                    "小红书返回 HTTP 429（访问受限/限流），已停止且未重试。",
                    risk=True,
                )
            if status in (406, 461):
                raise _XhsError(
                    "小红书返回 HTTP %d（访问被拒绝/疑似登录墙或风控），已停止且未重试。"
                    % status,
                    risk=True,
                    token_hint=True,
                )
            if login_url:
                raise _XhsError(
                    "小红书将请求重定向到登录页，已停止（未重试、未尝试绕过）。",
                    risk=True,
                    token_hint=True,
                )
            if status == 404:
                raise _XhsError(
                    "小红书笔记不存在或链接已失效（HTTP 404）。",
                    token_hint=True,
                )
            if status != 200:
                raise _XhsError("访问小红书失败（HTTP %d），未重试。" % status)
            html_text = _response_text(response)
            content_type = (response.headers.get("Content-Type") or "").split(";")[0].strip()
    except _XhsError:
        raise
    except requests.RequestException as exc:
        raise _XhsError("读取小红书页面失败（网络错误：%s）" % _brief_exc(exc))
    except Exception as exc:  # noqa: BLE001 - 单条链接错误不得拖垮整批
        raise _XhsError("读取小红书页面异常：%s" % _brief_exc(exc))
    finally:
        if response is not None:
            try:
                response.close()
            except Exception:
                pass

    final_kind, final_id = _url_kind(final_url)
    if final_kind == "profile":
        raise _XhsError(PROFILE_ERROR + "（短链指向小红书主页）")
    if final_kind == "foreign" and not _is_login_url(final_url):
        raise _XhsError("短链被重定向到非小红书站点，已停止访问。")

    state = _parse_state(html_text)
    wanted = target.note_id or (final_id if final_kind == "note" else "") or _state_note_hint(state)
    note, reason = _select_note(state, wanted)
    if note is None:
        if _looks_like_captcha(html_text, state is None):
            raise _XhsError(
                "小红书返回验证码/安全验证页面或风控提示，抓取已停止且未尝试绕过。",
                risk=True,
                token_hint=True,
            )
        if state is None and _looks_like_login_html(html_text):
            raise _XhsError(
                "小红书返回登录墙/访问被拒，已停止（未重试、未尝试绕过）。",
                risk=True,
                token_hint=True,
            )
        if target.kind == "short" and final_kind != "note":
            raise _XhsError(
                "短链未能解析出单篇笔记（可能已失效、指向主页或非图文内容）；"
                "请重新复制带 xsec_token 的单篇笔记分享链接。",
                token_hint=True,
            )
        if state is None:
            if content_type and "html" not in content_type.casefold():
                raise _XhsError(
                    "小红书页面返回的不是可解析的 HTML（Content-Type: %s）；请重新复制带 xsec_token 的链接。"
                    % content_type[:80],
                    token_hint=True,
                )
            raise _XhsError(
                "无法解析小红书笔记页面（未找到 window.__INITIAL_STATE__，可能是登录墙/验证码或页面结构变化），"
                "未重试，未尝试绕过。",
                token_hint=True,
            )
        if reason == "not_found" and wanted:
            raise _XhsError(
                "小红书未返回笔记 %s 的详情（笔记可能已删除，或 xsec_token 已过期/与链接不匹配）。"
                % wanted,
                token_hint=True,
            )
        raise _XhsError(
            "小红书页面缺少 noteDetailMap（未返回笔记详情，xsec_token 可能已过期或当前访问受限）。",
            token_hint=True,
        )

    note_id = str(note.get("noteId") or wanted or final_id or "").strip()
    if not note_id or not _NOTE_ID_RE.fullmatch(note_id):
        raise _XhsError("小红书笔记详情缺少合法 noteId，无法生成稳定作品键。")
    if target.note_id and note_id != target.note_id:
        raise _XhsError(
            "小红书返回了其他笔记（%s），与链接 %s 不匹配，已跳过。" % (note_id, target.note_id)
        )
    if target.kind == "note":
        note_url = target.original
    else:
        note_url = _resolved_note_url(note, note_id, final_url, target.original)
    return note, note_id, note_url


# ---------------------------------------------------------------------------
# 笔记字段解析
# ---------------------------------------------------------------------------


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


def _parse_count(value: Any) -> int:
    """把 123 / '1.2万' / '10万+' / '1,234' 等互动数转成非负 int。"""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return max(0, int(round(float(value))))
    text = str(value or "").strip().replace(",", "").replace("，", "")
    if not text:
        return 0
    match = re.match(r"^(\d+(?:\.\d+)?)\s*([万wW亿kK]?)", text)
    if not match:
        return 0
    try:
        number = float(match.group(1))
    except ValueError:
        return 0
    multiplier = {
        "": 1, "万": 10000, "w": 10000, "W": 10000,
        "亿": 100000000, "k": 1000, "K": 1000,
    }.get(match.group(2), 1)
    return max(0, int(round(number * multiplier)))


def _timestamp_to_utc(value: Any) -> str:
    if isinstance(value, bool) or value is None:
        return ""
    if isinstance(value, str):
        text = value.strip()
        if not re.fullmatch(r"\d+(?:\.\d+)?", text):
            return ""
        number = float(text)
    elif isinstance(value, (int, float)):
        number = float(value)
    else:
        return ""
    if number <= 0:
        return ""
    # 13 位毫秒、16 位微秒、19 位纳秒都归一到秒；10 位秒保持不变。
    if number >= 1e17:
        number /= 1e9
    elif number >= 1e14:
        number /= 1e6
    elif number >= 1e11:
        number /= 1e3
    try:
        return datetime.fromtimestamp(number, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    except (OverflowError, OSError, ValueError):
        return ""


def _note_created_at(note: Mapping[str, Any]) -> str:
    created = _timestamp_to_utc(note.get("time"))
    if created:
        return created
    return _timestamp_to_utc(note.get("lastUpdateTime"))


def _extract_tags(note: Mapping[str, Any]) -> list[str]:
    tags: list[str] = []
    raw_tags = note.get("tagList")
    if not isinstance(raw_tags, list):
        return tags
    seen: set[str] = set()
    for item in raw_tags:
        name = ""
        if isinstance(item, Mapping):
            name = str(
                item.get("name") or item.get("tagName") or item.get("title") or ""
            ).strip()
        elif isinstance(item, str):
            name = item.strip()
        if name and name not in seen:
            seen.add(name)
            tags.append(name)
    return tags


def _note_title(note: Mapping[str, Any], note_id: str) -> str:
    title = str(note.get("title") or "").strip()
    if title:
        return title
    desc = str(note.get("desc") or "").strip()
    for line in desc.splitlines():
        if line.strip():
            return line.strip()[:80]
    return "小红书笔记 %s" % note_id


def _note_author(note: Mapping[str, Any]) -> str:
    user = note.get("user")
    if isinstance(user, Mapping):
        name = str(
            user.get("nickname") or user.get("nickName") or user.get("name") or ""
        ).strip()
        if name:
            return name
    return ""


def _note_likes(note: Mapping[str, Any]) -> int:
    interact = note.get("interactInfo")
    if isinstance(interact, Mapping):
        for key in ("likedCount", "likes", "likeCount"):
            value = interact.get(key)
            if value not in (None, ""):
                return _parse_count(value)
    for key in ("likedCount", "likes", "likeCount"):
        value = note.get(key)
        if value not in (None, ""):
            return _parse_count(value)
    return 0


def _note_kind(note: Mapping[str, Any]) -> str:
    raw_type = str(note.get("type") or "normal").strip().lower()
    if raw_type == "video" or bool(note.get("video")):
        return "video"
    if raw_type in ("", "normal", "image", "images", "note"):
        return "normal"
    return raw_type or "normal"


def _normalize_image_url(value: Any) -> str:
    url = str(value or "").strip()
    if not url:
        return ""
    if url.startswith("//"):
        url = "https:" + url
    elif url.lower().startswith("http://"):
        url = "https://" + url[7:]
    if not url.lower().startswith(("http://", "https://")):
        return ""
    return url


def _pick_image_url(image_info: Mapping[str, Any]) -> str:
    # 若接口直接给出原图字段则优先（不同版本字段名不一）；否则用默认展示质量，
    # 最后才用 urlPre 预览图（原实现已优先 urlDefault/url，不会主动选预览缩略图）。
    for key in ("urlOriginal", "url_original", "originalUrl", "original_url", "urlRaw"):
        url = _normalize_image_url(image_info.get(key))
        if url:
            return url
    for key in ("urlDefault", "url", "urlPre"):
        url = _normalize_image_url(image_info.get(key))
        if url:
            return url
    info_list = image_info.get("infoList")
    if isinstance(info_list, list):
        for scene in ("WB_DFT", "WB_PRV"):
            for entry in info_list:
                if not isinstance(entry, Mapping):
                    continue
                if str(entry.get("imageScene") or "").strip() != scene:
                    continue
                url = _normalize_image_url(entry.get("url"))
                if url:
                    return url
        for entry in info_list:
            if isinstance(entry, Mapping):
                url = _normalize_image_url(entry.get("url"))
                if url:
                    return url
    return ""


def _collect_images(note: Mapping[str, Any]) -> list[dict[str, Any]]:
    raw_list = note.get("imageList")
    if not isinstance(raw_list, list):
        return []
    images: list[dict[str, Any]] = []
    for item in raw_list:
        if not isinstance(item, Mapping):
            continue
        url = _pick_image_url(item)
        if not url:
            continue
        images.append(
            {
                "url": url,
                "width": max(0, _to_int(item.get("width"))),
                "height": max(0, _to_int(item.get("height"))),
            }
        )
    return images


# ---------------------------------------------------------------------------
# 图片下载：仅 GET 原图 CDN（不携带登录 Cookie）；Content-Type + 文件头校验；重试 2 次
# ---------------------------------------------------------------------------


def _sniff_image(head: bytes) -> str:
    data = bytes(head or b"")
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if len(data) >= 12 and data[4:8] == b"ftyp":
        brand = data[8:12]
        if brand in (b"avif", b"avis"):
            return "avif"
        if brand in (b"heic", b"heix", b"hevc", b"hevx", b"mif1", b"msf1"):
            return "heic"
    if data[:2] == b"BM":
        return "bmp"
    if data[:4] in (b"II*\x00", b"MM\x00*"):
        return "tiff"
    if data[:4] == b"\x00\x00\x01\x00":
        return "ico"
    return ""


def _looks_like_non_image(head: bytes, content_type: str = "") -> bool:
    ctype = (content_type or "").split(";")[0].strip().casefold()
    if ctype.startswith("text/") or ctype in _NON_IMAGE_CONTENT_TYPES:
        return True
    data = bytes(head or b"").lstrip(b"\xef\xbb\xbf \t\r\n")
    low = data[:1024].lower()
    if data.startswith(b"<") or low.startswith(b"<!doctype html"):
        return True
    if any(marker in low for marker in (b"<html", b"<head", b"<body", b"<!doctype")):
        return True
    if data[:1] in (b"{", b"[") and not ctype.startswith("image/"):
        return True
    return False


def _ext_from_content_type(content_type: str) -> str:
    ctype = (content_type or "").split(";")[0].strip().casefold()
    return _IMAGE_CONTENT_TYPE_EXT.get(ctype, "")


def _ext_from_url(url: str) -> str:
    try:
        path = urllib.parse.urlsplit(str(url or "")).path
    except ValueError:
        return ""
    suffix = os.path.splitext(urllib.parse.unquote(path))[1].lstrip(".").casefold()
    if suffix == "jpeg":
        suffix = "jpg"
    return suffix if suffix in _IMAGE_EXTS else ""


def _choose_extension(url: str, content_type: str, head: bytes) -> str:
    ctype_ext = _ext_from_content_type(content_type)
    sniffed = _sniff_image(head)
    url_ext = _ext_from_url(url)
    if sniffed:
        # 实际文件头优先（例如 CDN 标成 image/jpeg 但发来 WebP 时仍保存为 .webp）。
        if ctype_ext and ctype_ext != sniffed and {ctype_ext, sniffed} <= {"jpg", "jpeg"}:
            return "jpg"
        return sniffed
    if ctype_ext:
        return ctype_ext
    if url_ext:
        return url_ext
    return ""


def _find_existing_image(dest_dir: Path, stem: str, max_bytes: int) -> Optional[Path]:
    for ext in sorted(_IMAGE_EXTS):
        path = dest_dir / ("%s.%s" % (stem, ext))
        try:
            if not path.is_file():
                continue
            size = path.stat().st_size
            if size <= 0 or size > max_bytes:
                continue
            with path.open("rb") as handle:
                head = handle.read(4096)
        except OSError:
            continue
        if _sniff_image(head) or not _looks_like_non_image(head, ""):
            # 只有可识别图片头或看起来不是 HTML/文本的已存在文件才复用。
            if _sniff_image(head):
                return path
    return None


def _download_image(url: str, dest_dir: Path, stem: str) -> str:
    """下载一张图到 dest_dir/<stem>.<ext>，成功返回文件名，失败抛 _XhsError。"""
    existing = _find_existing_image(dest_dir, stem, _IMAGE_MAX_BYTES)
    if existing is not None:
        return existing.name
    last_error = "图片下载失败"
    last_risk = False
    for attempt in range(_IMAGE_RETRIES + 1):
        response: Optional[requests.Response] = None
        session: Optional[requests.Session] = None
        fd: Optional[int] = None
        tmp_path: Optional[str] = None
        retryable = False
        risk = False
        try:
            session = requests.Session()
            session.cookies.clear()
            try:
                _crawl_policy.wait_for_slot(url)
                response = session.get(
                    url,
                    headers=dict(_IMAGE_HEADERS),
                    timeout=_IMAGE_TIMEOUT,
                    stream=True,
                    allow_redirects=True,
                )
            except requests.RequestException as exc:
                raise _XhsError(
                    "图片网络错误：%s" % _brief_exc(exc), retryable=True
                )
            status = int(response.status_code)
            if status in _IMAGE_RISK_STATUS:
                raise _XhsError(
                    "图片请求返回 HTTP %d（可能防盗链/限流/风控），已停止且未重试。" % status,
                    risk=True,
                )
            if status != 200:
                raise _XhsError(
                    "图片请求失败（HTTP %d）" % status,
                    retryable=status in _IMAGE_RETRY_STATUS,
                )
            content_type = (response.headers.get("Content-Type") or "").strip()
            ctype_base = content_type.split(";")[0].strip().casefold()
            if ctype_base.startswith("text/") or ctype_base in _NON_IMAGE_CONTENT_TYPES:
                raise _XhsError(
                    "图片地址返回的不是图片（Content-Type: %s，疑似 HTML/文本）"
                    % (ctype_base or "空"),
                    retryable=False,
                )
            content_length = response.headers.get("Content-Length")
            if content_length is not None:
                try:
                    declared = int(str(content_length).strip())
                except (TypeError, ValueError):
                    declared = 0
                if declared > _IMAGE_MAX_BYTES:
                    raise _XhsError(
                        "图片超过大小上限（30MB），已中止下载。", retryable=False
                    )
            fd, tmp_path = tempfile.mkstemp(
                prefix=".xhs-", suffix=".part", dir=str(dest_dir)
            )
            head = b""
            total = 0
            try:
                with os.fdopen(fd, "wb") as handle:
                    fd = None
                    for chunk in response.iter_content(chunk_size=_IMAGE_CHUNK_BYTES):
                        if not chunk:
                            continue
                        total += len(chunk)
                        if total > _IMAGE_MAX_BYTES:
                            raise _XhsError(
                                "图片超过大小上限（30MB），已中止下载。", retryable=False
                            )
                        if len(head) < 4096:
                            head += chunk[: 4096 - len(head)]
                        handle.write(chunk)
                    handle.flush()
                    os.fsync(handle.fileno())
            except _XhsError:
                raise
            except requests.RequestException as exc:
                raise _XhsError(
                    "读取图片中断（%s）" % _brief_exc(exc), retryable=True
                )
            except OSError as exc:
                raise _XhsError(
                    "写入临时图片失败（%s）" % _brief_exc(exc), retryable=False
                )
            if total <= 0:
                raise _XhsError("图片内容为空（0 字节）。", retryable=True)
            if _looks_like_non_image(head, content_type):
                raise _XhsError(
                    "返回内容不是有效图片（疑似 HTML/文本/验证码页）", retryable=False
                )
            ext = _choose_extension(url, content_type, head)
            if not ext:
                raise _XhsError(
                    "无法识别图片格式（Content-Type: %s），未保存。"
                    % (ctype_base or "空"),
                    retryable=False,
                )
            target_path = dest_dir / ("%s.%s" % (stem, ext))
            os.replace(tmp_path, target_path)
            tmp_path = None
            return target_path.name
        except _XhsError as exc:
            last_error = str(exc)
            last_risk = bool(exc.risk)
            risk = bool(exc.risk)
            retryable = bool(exc.retryable)
        except requests.RequestException as exc:
            last_error = "图片网络错误：%s" % _brief_exc(exc)
            retryable = True
        except Exception as exc:  # noqa: BLE001 - 单张图片失败不拖垮整批
            last_error = "图片下载异常：%s" % _brief_exc(exc)
            retryable = False
        finally:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
            if response is not None:
                try:
                    response.close()
                except Exception:
                    pass
            if session is not None:
                try:
                    session.close()
                except Exception:
                    pass
            if tmp_path:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
        if risk or not retryable or attempt >= _IMAGE_RETRIES:
            break
        time.sleep(_RETRY_SLEEP_BASE * (attempt + 1))
    raise _XhsError(last_error, risk=last_risk)


# ---------------------------------------------------------------------------
# 对外入口
# ---------------------------------------------------------------------------


def crawl_xiaohongshu(
    client: Any,
    targets: Any,
    artist_id: str,
    media_dir: Any,
    safe_mode: Any = True,
    limit: Any = 500,
    reporter: Any = None,
) -> tuple[list[dict[str, Any]], list[str], str, bool]:
    """抓取若干条单篇小红书图文笔记，下载图片并返回合并结果。

    仅读取公开 HTML/图片 CDN；API 请求仅对小红书站点 host 按需附带 Chrome 登录 Cookie，
    图片 CDN 不携带 Cookie；不重试风控/验证码。
    参数不合法抛 ValueError；单条链接/单张图片失败只进 errors，不抛异常。
    """
    aid = _validate_artist_id(artist_id)
    media_root = _resolve_media_dir(media_dir)
    max_works = _resolve_limit(limit)
    safe = _as_bool(safe_mode)

    if isinstance(targets, str):
        target_list: list[Any] = [targets]
    elif targets is None:
        target_list = []
    else:
        try:
            target_list = list(targets)
        except TypeError:
            raise ValueError("targets 必须是小红书笔记链接列表。")
    if not target_list:
        raise ValueError("没有可抓取的小红书目标。")

    works: list[dict[str, Any]] = []
    errors: list[str] = []
    hints: list[str] = []
    filtered_sensitive = 0
    seen_exact: set[str] = set()
    seen_fetched_notes: set[str] = set()
    risk_stop = False
    truncated_by_limit = False
    consumed_index = -1

    def add_hint(text: str) -> None:
        if text and text not in hints:
            hints.append(text)

    xhs_cookie, _xhs_source, xhs_auth_label = _crawler_auth.site_cookie_mode("xiaohongshu")
    if xhs_cookie:
        add_hint(
            "小红书：已使用 %s（仅对小红书站点 host 附带；xhslink.com 短链首跳与图片 CDN 保持匿名；"
            "若登录态仍受限则按真实响应报错，不绕过风控）。" % xhs_auth_label
        )
    else:
        add_hint("小红书：%s；保持匿名公开笔记抓取。" % xhs_auth_label)

    def make_note() -> str:
        parts = [NOTE] + hints
        return " ".join(parts)

    dest_dir = media_root / "crawler" / aid
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        message = "创建小红书图片目录失败：%s" % _brief_exc(exc)
        _emit(reporter, PLATFORM, 0, max_works, message)
        return [], [message], make_note(), True

    for consumed_index, raw in enumerate(target_list):
        if len(works) >= max_works:
            truncated_by_limit = True
            break
        target, parse_error, token_hint = _parse_target(raw)
        label = _raw_label(raw)
        if target is None:
            errors.append(_format_error(parse_error or UNSUPPORTED_URL_ERROR, label))
            if token_hint:
                add_hint(TOKEN_HINT)
            _emit(reporter, PLATFORM, len(works), max_works, "小红书：跳过无效链接 %s" % label)
            continue
        label = _target_label(target)
        if target.original in seen_exact:
            continue
        seen_exact.add(target.original)
        if target.kind == "note" and target.note_id in seen_fetched_notes:
            continue

        _emit(reporter, PLATFORM, len(works), max_works, "小红书：读取 %s…" % label)
        try:
            note, note_id, note_url = _fetch_note(target)
        except _XhsError as exc:
            errors.append(_format_error(str(exc), label))
            if exc.token_hint:
                add_hint(TOKEN_HINT)
            if exc.risk:
                risk_stop = True
                add_hint(RISK_HINT)
            _emit(reporter, PLATFORM, len(works), max_works, "小红书：%s读取失败" % label)
            if risk_stop:
                break
            continue
        if note_id in seen_fetched_notes:
            continue
        seen_fetched_notes.add(note_id)

        kind = _note_kind(note)
        if kind == "video":
            errors.append(
                "小红书笔记 %s：视频笔记已跳过（仅抓取图文笔记）。" % note_id
            )
            _emit(reporter, PLATFORM, len(works), max_works, "小红书：跳过视频笔记 %s" % note_id)
            continue
        if kind != "normal":
            errors.append(
                "小红书笔记 %s：不支持的笔记类型 %s，已跳过（仅抓取图文笔记）。"
                % (note_id, kind)
            )
            continue

        title = _note_title(note, note_id)
        author = _note_author(note)
        tags = _extract_tags(note)
        if safe and _is_sensitive(" ".join([title, str(note.get("desc") or "")] + tags)):
            filtered_sensitive += 1
            _emit(reporter, PLATFORM, len(works), max_works, "小红书：安全模式过滤笔记 %s" % note_id)
            continue

        images = _collect_images(note)
        if not images:
            errors.append(
                "小红书笔记 %s：没有可下载的图片（可能无图或笔记已失效），已跳过。" % note_id
            )
            continue

        likes = _note_likes(note)
        created_at = _note_created_at(note)
        page_count = len(images)
        note_had_success = False

        for media_index, image in enumerate(images, start=1):
            if len(works) >= max_works:
                truncated_by_limit = True
                break
            key = "xiaohongshu_%s_%d" % (note_id, media_index)
            work: dict[str, Any] = {
                "key": key,
                "work_id": "%s_%d" % (note_id, media_index),
                "source": PLATFORM,
                "title": title,
                "url": note_url,
                "original_url": image["url"],
                "author": author,
                "tags": tags,
                "created_at": created_at,
                "rating": "safe",
                "likes": likes,
                "width": int(image.get("width") or 0),
                "height": int(image.get("height") or 0),
                "page_count": page_count,
                "media_index": media_index,
                "image": "",
                "thumb": "",
            }
            _emit(
                reporter,
                PLATFORM,
                len(works),
                max_works,
                "小红书：下载笔记 %s 第 %d/%d 张图片…"
                % (note_id, media_index, page_count),
            )
            try:
                filename = _download_image(image["url"], dest_dir, key)
            except _XhsError as exc:
                reason = str(exc)
                if exc.risk:
                    add_hint(RISK_HINT)
                    risk_stop = True
                errors.append(
                    "小红书笔记 %s 第 %d 张图片下载失败：%s" % (note_id, media_index, reason)
                )
                if risk_stop:
                    break
                continue
            except Exception as exc:  # noqa: BLE001 - 单张图片失败不拖垮整批
                errors.append(
                    "小红书笔记 %s 第 %d 张图片下载异常：%s"
                    % (note_id, media_index, _brief_exc(exc))
                )
                continue
            relative = "images/crawler/%s/%s" % (aid, filename)
            work["image"] = relative
            work["thumb"] = relative
            works.append(work)
            note_had_success = True
            _emit(
                reporter, PLATFORM, len(works), max_works,
                "小红书：已保存 %s" % relative,
            )
        if risk_stop:
            break
        if not note_had_success and not any(
            ("笔记 %s " % note_id) in item for item in errors
        ):
            errors.append("小红书笔记 %s：所有图片均未能下载，已跳过。" % note_id)

    if risk_stop and consumed_index >= 0 and consumed_index + 1 < len(target_list):
        remaining = len(target_list) - consumed_index - 1
        errors.append(
            "小红书：已因前序 403/429/验证码/风控信号停止后续 %d 个目标的抓取（未重试、未绕过）。"
            % remaining
        )
    if truncated_by_limit:
        add_hint("已达到抓取上限 %d，后续小红书笔记/图片未继续抓取。" % max_works)
    if filtered_sensitive:
        add_hint("安全模式已过滤 %d 条疑似敏感的小红书笔记。" % filtered_sensitive)

    partial = bool(errors)
    _emit(
        reporter,
        PLATFORM,
        len(works),
        len(works),
        "小红书：完成 %d 件作品%s"
        % (len(works), ("（%d 条错误）" % len(errors)) if errors else ""),
    )
    return works, errors, make_note(), partial


__all__ = ["crawl_xiaohongshu", "PLATFORM", "NOTE"]
