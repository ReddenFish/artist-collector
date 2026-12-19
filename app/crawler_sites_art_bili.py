#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""画师收集器动态站点爬虫：ArtStation 与 Bilibili。

本模块可被 ``app/crawler.py`` 直接导入，不反向依赖 crawler.py，避免循环导入：

    crawl_artstation(client, targets, artist_id, media_dir, safe_mode=True,
                     limit=10, reporter=None)
    crawl_bilibili(client, targets, artist_id, media_dir, safe_mode=True,
                   limit=10, reporter=None)

两者均返回 ``(works, errors, note, partial)``。task-60 起，若本机 Chrome 桥同步了
ArtStation/Bilibili 登录 Cookie，仅对对应站点 API host 附带 Cookie（图片 CDN
下载保持匿名）；未同步时保持旧匿名公开接口。不使用账号密码、不伪造签名。

数据来源（2026-12 实测）：
* ArtStation：``GET /users/<username>/projects.json`` 可取得项目列表与
  封面缩略图；项目详情/原图被 Cloudflare challenge 拦截，当前不抓取。
* Bilibili：``GET /x/polymer/web-dynamic/v1/opus/feed/space`` 列出图文
  （opus）动态，``/x/polymer/web-dynamic/v1/detail`` 取得多图详情。
  不抓取视频、转发或受限动态；不调用需要 buvid3/WBI 的旧版动态接口。
"""

from __future__ import annotations

import os
import re
import tempfile
import time
import urllib.parse
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

try:  # task-55：全站最小请求间隔
    import crawl_policy as _crawl_policy
except ImportError:  # pragma: no cover - 包方式导入
    from app import crawl_policy as _crawl_policy

try:  # task-60：Chrome 登录态 Cookie 只读 helper
    import crawler_auth as _crawler_auth
except ImportError:  # pragma: no cover - 包方式导入
    from app import crawler_auth as _crawler_auth

__all__ = ["crawl_artstation", "crawl_bilibili"]


# ---------------------------------------------------------------------------
# 通用常量 / 小工具
# ---------------------------------------------------------------------------
_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36"
)
_HTTP_TIMEOUT = (8, 30)
_IMAGE_MAX_BYTES = 50 * 1024 * 1024
_IMAGE_RETRIES = 2  # 首次请求失败后最多再重试 2 次（共 3 次尝试）
_IMAGE_RETRY_DELAY = 0.4
_HTML_HEAD_BYTES = 4096
_IMAGE_EXTS = {"jpg", "jpeg", "png", "gif", "webp", "avif", "bmp"}

_ARTSTATION_BASE = "https://www.artstation.com"
_ARTSTATION_PER_PAGE = 24
_ARTSTATION_MAX_PAGES = 30
_ARTSTATION_NOTE_BASE = (
    "ArtStation：仅可获取项目列表和封面缩略图（清晰度有限），"
    "全图/完整标签需登录或通过 Cloudflare 验证，当前未抓取。"
)
_ARTSTATION_HEADERS = {
    "User-Agent": _UA,
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": _ARTSTATION_BASE + "/",
}
_ARTSTATION_IMAGE_HEADERS = {
    "User-Agent": _UA,
    "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": _ARTSTATION_BASE + "/",
}

_BILI_FEED_URL = "https://api.bilibili.com/x/polymer/web-dynamic/v1/opus/feed/space"
_BILI_DETAIL_URL = "https://api.bilibili.com/x/polymer/web-dynamic/v1/detail"
_BILI_DETAIL_FEATURES = "itemOpusStyle,opusBigCover"
_BILI_MAX_PAGES = 5
_BILI_DETAIL_INTERVAL = 0.25  # 逐条详情请求之间稍作停顿，降低触发匿名风控的概率
_BILI_NOTE_BASE = "Bilibili：抓取图文/opus 动态，不含视频、转发或受限动态。"
_BILI_IMAGE_ACCEPT = "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8"


def _brief_exc(exc: BaseException) -> str:
    text = re.sub(r"\s+", " ", str(exc or "")).strip()
    if len(text) > 180:
        text = text[:179] + "…"
    name = type(exc).__name__
    return "%s: %s" % (name, text) if text else name


def _clip(text: Any, limit: int = 80) -> str:
    value = re.sub(r"\s+", " ", str(text or "")).strip()
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _to_int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else default
    if isinstance(value, str):
        text = value.strip().replace(",", "")
        if re.fullmatch(r"[+-]?\d+", text):
            try:
                return int(text)
            except ValueError:
                return default
    return default


def _safe_bool(value: Any, default: bool = True) -> bool:
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().casefold() not in ("0", "false", "no", "off", "")
    return bool(value)


def _validate_artist_id(artist_id: Any) -> str:
    raw = "" if artist_id is None else str(artist_id)
    aid = raw.strip()
    if (
        not aid
        or aid in (".", "..")
        or len(aid) > 180
        or re.search(r'[\\/:*?"<>|\x00-\x1f]', aid)
        or aid.endswith((" ", "."))
    ):
        raise ValueError("artist_id 不合法：%s（不能为空或包含路径分隔符/控制字符）。" % _clip(raw, 60))
    return aid


def _normalize_limit(limit: Any) -> int:
    if limit is None:
        return 10
    if isinstance(limit, bool):
        raise ValueError("limit 必须是正整数。")
    try:
        value = int(limit)
    except (TypeError, ValueError):
        raise ValueError("limit 必须是正整数。")
    if value < 1:
        raise ValueError("limit 必须是正整数（≥1）。")
    return value


def _iter_targets(targets: Any) -> list[Any]:
    if targets is None:
        return []
    if isinstance(targets, str):
        return [targets]
    try:
        return list(targets)
    except TypeError:
        return [targets]


def _emit(reporter: Any, phase: str, done: int = 0, total: int = 0, message: str = "") -> None:
    """兼容可调用 reporter 与带 .emit 方法的对象；任何回调异常均不影响抓取。"""
    if reporter is None:
        return
    try:
        callback = reporter if callable(reporter) else getattr(reporter, "emit", None)
        if callable(callback):
            callback(str(phase), max(0, _to_int(done)), max(0, _to_int(total)), str(message))
    except Exception:
        pass


def _get_json(url: str, headers: Mapping[str, str]) -> tuple[Any, int, str, str]:
    """GET JSON；返回 (payload, HTTP status, transport error, content-type)。"""
    response = None
    try:
        _crawl_policy.wait_for_slot(url)
        response = requests.get(url, headers=dict(headers), timeout=_HTTP_TIMEOUT)
    except Exception as exc:  # requests.RequestException 及连接层异常
        return None, 0, _brief_exc(exc), ""
    try:
        status = _to_int(getattr(response, "status_code", 0))
        content_type = str((getattr(response, "headers", {}) or {}).get("Content-Type") or "")
        try:
            payload = response.json()
        except Exception:
            payload = None
        return payload, status, "", content_type
    finally:
        try:
            response.close()
        except Exception:
            pass


def _iso_to_utc(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    try:
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, OverflowError, OSError):
        return ""


def _epoch_to_utc(value: Any) -> str:
    ts_text = str(value or "").strip()
    if not ts_text:
        return ""
    try:
        ts = float(ts_text)
    except ValueError:
        return ""
    if not ts > 0:
        return ""
    if ts > 1e11:  # 兼容毫秒时间戳
        ts /= 1000.0
    try:
        return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, OverflowError, OSError):
        return ""


def _clean_title(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _first_line(value: Any) -> str:
    for line in str(value or "").splitlines():
        cleaned = _clean_title(line)
        if cleaned:
            return cleaned
    return ""


def _collect_tags(raw: Any, out: list[str], depth: int = 0) -> None:
    if raw is None or depth > 4:
        return
    if isinstance(raw, str):
        text = raw.strip()
        if text and text not in out:
            out.append(text)
        return
    if isinstance(raw, Mapping):
        for key in ("name", "tag_name", "text", "title"):
            value = raw.get(key)
            if isinstance(value, str) and value.strip():
                _collect_tags(value, out, depth + 1)
                return
        for key in ("tags", "list", "items", "tag_list"):
            if key in raw:
                _collect_tags(raw.get(key), out, depth + 1)
        return
    if isinstance(raw, (list, tuple)):
        for entry in raw:
            _collect_tags(entry, out, depth + 1)


def _normalize_tags(raw: Any) -> list[str]:
    tags: list[str] = []
    _collect_tags(raw, tags)
    return tags


# ---------------------------------------------------------------------------
# 图片来源识别 / 文件复用 / 下载
# ---------------------------------------------------------------------------
class _ImageError(Exception):
    def __init__(self, message: str, retryable: bool = True) -> None:
        super().__init__(message)
        self.retryable = bool(retryable)


def _safe_file_stem(key: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(key or "")).strip("._-")
    return stem[:120] or "image"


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
    if h[4:8] == b"ftyp" and h[8:12] in (b"avif", b"avis"):
        return "avif"
    if h[:2] == b"BM":
        return "bmp"
    return ""


def _ext_from_content_type(content_type: str) -> str:
    ct = (content_type or "").split(";")[0].strip().casefold()
    mapping = {
        "image/jpeg": "jpg",
        "image/jpg": "jpg",
        "image/pjpeg": "jpg",
        "image/png": "png",
        "image/gif": "gif",
        "image/webp": "webp",
        "image/avif": "avif",
        "image/bmp": "bmp",
    }
    return mapping.get(ct, "")


def _ext_from_url(url: str) -> str:
    try:
        path = urllib.parse.urlsplit(str(url or "")).path
    except ValueError:
        return ""
    suffix = os.path.splitext(urllib.parse.unquote(path))[1].lstrip(".").casefold()
    if suffix == "jpeg":
        suffix = "jpg"
    return suffix if suffix in _IMAGE_EXTS else ""


def _looks_like_non_image(head: bytes, content_type: str = "") -> bool:
    ct = (content_type or "").split(";")[0].strip().casefold()
    if ct.startswith("text/") or ct in (
        "application/json",
        "application/ld+json",
        "application/xml",
        "application/xhtml+xml",
        "application/javascript",
    ):
        return True
    h = bytes(head or b"").lstrip(b"\xef\xbb\xbf \t\r\n")
    low = h[:1024].lower()
    if h.startswith(b"<"):
        return True
    if low.startswith(b"<!doctype html") or b"<html" in low or b"<head" in low or b"<body" in low:
        return True
    # 正常图片的魔数不会以 JSON 的 { / [ 开头；即使响应头误标 image/* 也按非图片处理。
    if h[:1] in (b"{", b"["):
        return True
    return False


def _image_extension(head: bytes, content_type: str, url: str) -> str:
    sniffed = _sniff_image(head)
    if sniffed:
        return sniffed
    ct = (content_type or "").split(";")[0].strip().casefold()
    if ct.startswith("image/") and not _looks_like_non_image(head, content_type):
        ext = _ext_from_content_type(content_type) or _ext_from_url(url)
        return ext if ext in _IMAGE_EXTS else "jpg"
    return ""


def _existing_image_ok(path: Path) -> bool:
    try:
        size = path.stat().st_size
        if not path.is_file() or size <= 0 or size > _IMAGE_MAX_BYTES:
            return False
        with path.open("rb") as handle:
            head = handle.read(_HTML_HEAD_BYTES)
    except OSError:
        return False
    return bool(_image_extension(head, "", ""))


def _find_existing_image(dest_dir: Path, stem: str) -> Path | None:
    try:
        entries = sorted(dest_dir.iterdir(), key=lambda item: item.name)
    except OSError:
        return None
    pattern = re.compile(r"^" + re.escape(stem) + r"\.([A-Za-z0-9]{1,5})$")
    for entry in entries:
        if pattern.match(entry.name) and entry.is_file() and _existing_image_ok(entry):
            return entry
    return None


def _download_image(
    url: str,
    dest_dir: Path,
    stem: str,
    headers: Mapping[str, str],
) -> tuple[str | None, str | None]:
    """下载一张图片并原子落盘；成功返回 (filename, None)。已有同 key 图片复用。"""
    existing = _find_existing_image(dest_dir, stem)
    if existing is not None:
        return existing.name, None

    last_error = "下载失败"
    for attempt in range(_IMAGE_RETRIES + 1):
        response = None
        tmp_path: str | None = None
        try:
            try:
                _crawl_policy.wait_for_slot(url)
                response = requests.get(url, headers=dict(headers), timeout=_HTTP_TIMEOUT, stream=True)
            except Exception as exc:
                raise _ImageError("网络错误：%s" % _brief_exc(exc), retryable=True)
            status = _to_int(getattr(response, "status_code", 0))
            if status != 200:
                raise _ImageError("HTTP %d" % status, retryable=True)
            response_headers = getattr(response, "headers", {}) or {}
            content_type = str(response_headers.get("Content-Type") or "")
            declared_size = _to_int(response_headers.get("Content-Length"), 0)
            if declared_size > _IMAGE_MAX_BYTES:
                raise _ImageError(
                    "图片超过大小上限（%d MB）" % (_IMAGE_MAX_BYTES // (1024 * 1024)),
                    retryable=False,
                )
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
                            raise _ImageError(
                                "图片超过大小上限（%d MB）" % (_IMAGE_MAX_BYTES // (1024 * 1024)),
                                retryable=False,
                            )
                        if len(head) < _HTML_HEAD_BYTES:
                            head += chunk[: _HTML_HEAD_BYTES - len(head)]
                        handle.write(chunk)
                    handle.flush()
                    os.fsync(handle.fileno())
            except _ImageError:
                raise
            except Exception as exc:
                raise _ImageError("读取图片中断（%s）" % _brief_exc(exc), retryable=True)
            try:
                response.close()
            except Exception:
                pass
            response = None
            if total <= 0:
                raise _ImageError("图片为空（0 字节）", retryable=True)
            ext = _image_extension(head, content_type, url)
            if not ext:
                raise _ImageError("返回内容不是有效图片（Content-Type=%s）" % (content_type or "未知"), retryable=True)
            target = dest_dir / ("%s.%s" % (stem, ext))
            os.replace(tmp_path, target)
            tmp_path = None
            return target.name, None
        except _ImageError as exc:
            last_error = str(exc)
            retryable = bool(exc.retryable)
        except Exception as exc:
            last_error = _brief_exc(exc)
            retryable = True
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
        if not retryable:
            break
        if attempt < _IMAGE_RETRIES:
            time.sleep(_IMAGE_RETRY_DELAY * (attempt + 1))
    return None, last_error


def _public_work(candidate: Mapping[str, Any], image_rel: str) -> dict[str, Any]:
    work = {key: value for key, value in candidate.items() if not str(key).startswith("_")}
    work["image"] = image_rel
    work["thumb"] = image_rel
    return work


def _download_candidates(
    candidates: list[dict[str, Any]],
    artist_id: str,
    media_dir: Path,
    reporter: Any,
    label: str,
    fail_prefix: str,
) -> tuple[list[dict[str, Any]], list[str]]:
    works: list[dict[str, Any]] = []
    errors: list[str] = []
    if not candidates:
        return works, errors
    dest_dir = media_dir / "crawler" / artist_id
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return [], ["%s：创建图片目录失败（%s）" % (label, _brief_exc(exc))]
    total = len(candidates)
    _emit(reporter, "collect", 0, total, "%s：下载图片 0/%d" % (label, total))
    for index, candidate in enumerate(candidates, start=1):
        key = str(candidate.get("key") or "")
        stem = _safe_file_stem(key)
        image_url = str(candidate.get("_image_url") or "")
        headers = candidate.get("_download_headers") or {}
        filename, error = _download_image(image_url, dest_dir, stem, headers)
        if not filename:
            errors.append("%s：%s（%s）" % (fail_prefix, key or "unknown", error or "下载失败"))
        else:
            image_rel = "images/crawler/%s/%s" % (artist_id, filename)
            works.append(_public_work(candidate, image_rel))
        _emit(reporter, "collect", index, total, "%s：下载图片 %d/%d" % (label, index, total))
    return works, errors


# ---------------------------------------------------------------------------
# ArtStation
# ---------------------------------------------------------------------------
_ART_USERNAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_ART_RESERVED_FIRST = {
    "artwork", "artworks", "artists", "projects", "contests", "jobs", "blog", "search",
    "learning", "channel", "features", "guides", "store", "prints", "careers",
    "about", "login", "signup", "marketplace", "collections", "series",
}


def _parse_artstation_username(raw: Any) -> str:
    text = str(raw or "").strip()
    hint = "支持用户名（如 wlop）或 profile URL（https://www.artstation.com/wlop、/users/wlop、/artists/wlop）"
    if not text:
        raise ValueError("ArtStation 目标为空（%s）" % hint)
    username = ""
    if "/" in text:
        candidate = text if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", text) else ("https://" + text.lstrip("/"))
        try:
            parsed = urllib.parse.urlsplit(candidate)
        except ValueError:
            raise ValueError("ArtStation 目标 URL 无效：%s（%s）" % (_clip(text), hint))
        if parsed.scheme.lower() not in ("http", "https"):
            raise ValueError("ArtStation 目标 URL 无效：%s（%s）" % (_clip(text), hint))
        host = (parsed.hostname or "").lower().rstrip(".")
        if host.startswith("www."):
            host = host[4:]
        if host != "artstation.com":
            raise ValueError("ArtStation 目标不是 artstation.com 的个人主页：%s（%s）" % (_clip(text), hint))
        segments = [urllib.parse.unquote(part) for part in parsed.path.split("/") if part]
        if not segments:
            raise ValueError("ArtStation 目标缺少用户名：%s（%s）" % (_clip(text), hint))
        first = segments[0]
        if first.casefold() in ("users", "user", "artists"):
            if len(segments) < 2:
                raise ValueError("ArtStation 目标缺少用户名：%s（%s）" % (_clip(text), hint))
            username = segments[1]
        else:
            if first.casefold() in _ART_RESERVED_FIRST:
                raise ValueError("ArtStation 目标不是个人主页：%s（%s）" % (_clip(text), hint))
            username = first
    else:
        username = text.lstrip("@").strip()
    if (
        not _ART_USERNAME_RE.fullmatch(username)
        or username.endswith(".")
        or ".." in username
        or username.casefold() in _ART_RESERVED_FIRST
    ):
        raise ValueError("ArtStation 用户名无效：%s（%s）" % (_clip(username), hint))
    return username


def _parse_artstation_targets(targets: Any) -> tuple[list[str], list[str]]:
    usernames: list[str] = []
    errors: list[str] = []
    seen: set[str] = set()
    for raw in _iter_targets(targets):
        try:
            username = _parse_artstation_username(raw)
        except ValueError as exc:
            errors.append(str(exc))
            continue
        key = username.casefold()
        if key not in seen:
            seen.add(key)
            usernames.append(username)
    return usernames, errors


def _artstation_page_url(username: str, page: int) -> str:
    return "%s/users/%s/projects.json?page=%d&per_page=%d" % (
        _ARTSTATION_BASE,
        urllib.parse.quote(username, safe=""),
        page,
        _ARTSTATION_PER_PAGE,
    )


_ARTSTATION_COVER_LARGE_KEYS = (
    "large_image_url",
    "large_url",
    "original_image_url",
    "original_url",
    "image_url",
    "medium_image_url",
    "medium_url",
    "small_image_url",
    "small_url",
)
_ARTSTATION_COVER_THUMB_KEYS = (
    "small_square_url",
    "smaller_square_url",
    "thumb_url",
    "micro_square_image_url",
)
# ArtStation CDN 的同一张图按尺寸目录区分：.../<size>/<name>.jpg。
# 列表接口通常只给 small_square/thumb 缩略图；把尺寸目录换成 large 即得高分辨率版本
# （实测 small_square 342KB → large 1.23MB，同一文件名可访问；/original/ 已停用）。
_ARTSTATION_CDN_SIZE_RE = re.compile(
    r"/(small_square|smaller_square|micro_square|micro_square_image|thumbnail|thumb|small|medium)/",
    re.I,
)


def _artstation_absolute_url(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    url = value.strip()
    if url.startswith("//"):
        url = "https:" + url
    if url.lower().startswith(("http://", "https://")):
        return url
    return ""


def _artstation_upgrade_cover_url(url: str) -> str:
    """把 ArtStation CDN 封面地址的缩略/中等尺寸目录升级为 large；非 ArtStation CDN 原样返回。"""
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return url
    host = (parts.hostname or "").lower()
    if not (host == "artstation.com" or host.endswith(".artstation.com")):
        return url
    if not parts.path.lower().startswith("/p/assets/"):
        return url
    new_path, replaced = _ARTSTATION_CDN_SIZE_RE.subn("/large/", parts.path, count=1)
    if not replaced:
        return url
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, new_path, parts.query, parts.fragment))


def _artstation_cover_url(project: Mapping[str, Any]) -> str:
    """选封面可用的最大尺寸：优先显式大图字段，缺失时把方形缩略图升级为 large。"""
    cover = project.get("cover")
    if not isinstance(cover, Mapping):
        return ""
    for key in _ARTSTATION_COVER_LARGE_KEYS:
        url = _artstation_absolute_url(cover.get(key))
        if url:
            # medium/small 等显式字段也统一升级到 large；已是 large/original 的保持。
            return _artstation_upgrade_cover_url(url)
    for key in _ARTSTATION_COVER_THUMB_KEYS:
        url = _artstation_absolute_url(cover.get(key))
        if url:
            return _artstation_upgrade_cover_url(url)
    return ""


def _artstation_author(project: Mapping[str, Any], username: str) -> str:
    for key in ("user", "artist", "owner"):
        block = project.get(key)
        if isinstance(block, Mapping):
            value = block.get("username") or block.get("display_name") or block.get("full_name")
            if isinstance(value, str) and value.strip():
                return value.strip()
    value = project.get("username")
    if isinstance(value, str) and value.strip():
        return value.strip()
    return username


def _artstation_asset_urls(project: Mapping[str, Any]) -> list[str]:
    """尽量从项目 assets 中提取可下载的插图 URL（列表接口有 assets 时生效）。

    ArtStation 列表接口通常只给 cover；部分接口会附带 assets。这里只接受
    image 资产，忽略视频/3D/PSD 等非图片资产，保持按原顺序去重。
    """
    assets = project.get("assets")
    if not isinstance(assets, list):
        return []
    urls: list[str] = []
    seen: set[str] = set()
    for asset in assets:
        if not isinstance(asset, Mapping):
            continue
        asset_type = str(asset.get("asset_type") or "").strip().lower()
        if asset_type and "image" not in asset_type:
            continue
        raw = ""
        for key in ("image_url", "url"):
            candidate = asset.get(key)
            if isinstance(candidate, str) and candidate.strip():
                raw = candidate
                break
        if not raw:
            image_block = asset.get("image")
            if isinstance(image_block, Mapping):
                for key in ("original", "large", "medium", "small", "url"):
                    candidate = image_block.get(key)
                    if isinstance(candidate, str) and candidate.strip():
                        raw = candidate
                        break
        url = _artstation_upgrade_cover_url(_artstation_absolute_url(raw))
        if url and url not in seen:
            seen.add(url)
            urls.append(url)
    return urls


def _artstation_status_error(username: str, page: int, status: int, content_type: str = "") -> str:
    hint = ""
    if status == 404:
        hint = "（用户可能不存在）"
    elif status in (403, 429, 503):
        hint = "（可能触发 Cloudflare 验证或访问频率限制）"
    return "ArtStation 用户 %s 第 %d 页列表请求失败：HTTP %d%s" % (username, page, status, hint)


def crawl_artstation(client, targets, artist_id, media_dir, safe_mode=True, limit=10, reporter=None):
    """抓取 ArtStation 项目列表封面缩略图，每个 project 返回一个 work。"""
    _ = client  # 按统一接口接收，模块内部自行请求
    aid = _validate_artist_id(artist_id)
    max_works = _normalize_limit(limit)
    safe = _safe_bool(safe_mode)
    media_root = Path(media_dir)

    usernames, errors = _parse_artstation_targets(targets)
    art_cookie, _art_source, art_auth_label = _crawler_auth.site_cookie_mode("artstation")
    note_parts = [_ARTSTATION_NOTE_BASE]
    if art_cookie:
        note_parts.append(
            "ArtStation：已使用 %s（仅发送到 www.artstation.com API；封面 CDN 下载保持匿名）。"
            % art_auth_label
        )
    else:
        note_parts.append("ArtStation：%s；保持匿名公开接口。" % art_auth_label)
    partial_flag = False
    cap_hit = False
    skipped_adult = 0
    seen_hashes: set[str] = set()
    candidates: list[dict[str, Any]] = []

    if not usernames:
        if not errors:
            errors.append("ArtStation：未提供有效的目标用户名。")
        return [], errors, "".join(note_parts), True

    for username in usernames:
        if len(candidates) >= max_works:
            break
        page = 1
        _emit(reporter, "collect", 0, max_works, "ArtStation：读取用户 %s 的项目列表…" % username)
        while page <= _ARTSTATION_MAX_PAGES and len(candidates) < max_works:
            url = _artstation_page_url(username, page)
            list_headers = _crawler_auth.site_request_headers(
                "artstation", url, _ARTSTATION_HEADERS
            )
            payload, status, transport_error, content_type = _get_json(url, list_headers)
            if transport_error:
                errors.append(
                    "ArtStation 用户 %s 第 %d 页列表网络错误：%s（当前请求：%s）"
                    % (username, page, transport_error, art_auth_label)
                )
                partial_flag = True
                break
            if status != 200:
                errors.append(
                    _artstation_status_error(username, page, status, content_type)
                    + "（当前请求：%s）" % art_auth_label
                )
                partial_flag = True
                break
            if not isinstance(payload, Mapping):
                errors.append(
                    "ArtStation 用户 %s 第 %d 页列表返回非 JSON 数据（可能触发 Cloudflare 验证；当前请求：%s）"
                    % (username, page, art_auth_label)
                )
                partial_flag = True
                break
            raw_items = payload.get("data")
            if not isinstance(raw_items, list):
                raw_items = payload.get("items")
            if not isinstance(raw_items, list):
                errors.append("ArtStation 用户 %s 第 %d 页列表缺少项目数组。" % (username, page))
                partial_flag = True
                break
            total_count = _to_int(payload.get("total_count"), -1)
            if not raw_items:
                break

            for project in raw_items:
                if len(candidates) >= max_works:
                    break
                if not isinstance(project, Mapping):
                    errors.append("ArtStation 用户 %s 的项目条目格式异常，已跳过。" % username)
                    partial_flag = True
                    continue
                hash_raw = str(project.get("hash_id") or "").strip()
                if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", hash_raw):
                    errors.append(
                        "ArtStation 项目缺少有效 hash_id（id=%s），已跳过。"
                        % _clip(project.get("id") or "?")
                    )
                    partial_flag = True
                    continue
                if hash_raw in seen_hashes:
                    continue
                seen_hashes.add(hash_raw)
                adult_flag = bool(
                    project.get("adult_content")
                    or project.get("admin_adult_content")
                    or project.get("hide_as_adult")
                )
                if safe and adult_flag:
                    skipped_adult += 1
                    continue
                cover_url = _artstation_cover_url(project)
                if not cover_url:
                    errors.append("ArtStation 项目 %s 缺少可匿名访问的封面 URL，已跳过。" % hash_raw)
                    partial_flag = True
                    continue
                work_title = _clean_title(project.get("title")) or ("ArtStation 作品 %s" % hash_raw)
                permalink = str(project.get("permalink") or "").strip()
                if permalink.startswith("//"):
                    permalink = "https:" + permalink
                if not permalink.lower().startswith(("http://", "https://")):
                    permalink = "%s/artwork/%s" % (_ARTSTATION_BASE, hash_raw)
                created_at = _iso_to_utc(project.get("created_at")) or _iso_to_utc(
                    project.get("published_at")
                )
                cover = project.get("cover") if isinstance(project.get("cover"), Mapping) else {}
                width = _to_int(project.get("width")) or _to_int(cover.get("width"))
                height = _to_int(project.get("height")) or _to_int(cover.get("height"))
                rating = "sensitive" if adult_flag else "safe"
                assets_count = _to_int(project.get("assets_count"), 1)
                if assets_count < 1:
                    assets_count = 1
                # 多图项目（assets_count>1）：若列表/详情 payload 带 assets 图片数组，
                # 按页展开下载；否则只能取封面，但仍携带 album 元数据供后续重抓补全。
                asset_urls = _artstation_asset_urls(project)
                image_urls = [cover_url]
                for url in asset_urls:
                    if url != cover_url and url not in image_urls:
                        image_urls.append(url)
                # 将封面排到第一页：若 assets 包含封面则保持封面首图。
                # 声明张数（assets_count）与实际可下载图片数取较大值：这样
                # “assets 只返回 cover+1 张但声明 3 张”时，落盘值与
                # server.annotate_album_fields 读回值一致；若 assets 实际多于
                # 声明值（异常数据）也不会丢弃已抓到的页。
                album_total = max(len(image_urls), assets_count)
                multi = len(image_urls) > 1
                for page_index, image_url in enumerate(image_urls):
                    if multi:
                        key = "artstation_%s_p%d" % (hash_raw, page_index)
                        work_id = "%s_p%d" % (hash_raw, page_index)
                        media_index = page_index + 1
                    else:
                        key = "artstation_%s" % hash_raw
                        work_id = hash_raw
                        media_index = 1
                    candidates.append(
                        {
                            "key": key,
                            "work_id": work_id,
                            "source": "artstation",
                            "title": work_title,
                            "url": permalink,
                            "original_url": image_url,
                            "author": _artstation_author(project, username),
                            "tags": _normalize_tags(project.get("tag_list")),
                            "created_at": created_at,
                            "rating": rating,
                            "likes": _to_int(project.get("likes_count")),
                            "width": width,
                            "height": height,
                            "page_count": 1,
                            "media_index": media_index,
                            "hash_id": hash_raw,
                            "project_id": str(project.get("id") or ""),
                            "assets_count": assets_count,
                            "album_id": hash_raw,
                            "album_index": page_index,
                            "album_count": album_total,
                            "is_album": bool(album_total > 1),
                            "_image_url": image_url,
                            "_download_headers": dict(_ARTSTATION_IMAGE_HEADERS),
                        }
                    )

            if len(candidates) >= max_works:
                break
            # 判断是否还有下一页；有 total_count 时以它为准，否则以整页为线索。
            if total_count >= 0:
                more_pages = page * _ARTSTATION_PER_PAGE < total_count
            else:
                more_pages = len(raw_items) >= _ARTSTATION_PER_PAGE
            if not more_pages:
                break
            if page >= _ARTSTATION_MAX_PAGES:
                cap_hit = True
                break
            page += 1

    if cap_hit:
        partial_flag = True
        note_parts.append(
            "已限制每个用户名最多扫描 %d 页项目列表，结果可能不完整。" % _ARTSTATION_MAX_PAGES
        )
    if skipped_adult:
        note_parts.append("安全模式已跳过带成人/遮挡标记的项目 %d 件。" % skipped_adult)

    works, download_errors = _download_candidates(
        candidates, aid, media_root, reporter, "ArtStation", "ArtStation 封面下载失败"
    )
    errors.extend(download_errors)
    if download_errors:
        partial_flag = True
    if not candidates and not errors:
        _emit(reporter, "collect", 0, 0, "ArtStation：用户 %s 没有可抓取的项目" % ", ".join(usernames))
    partial = bool(partial_flag or errors)
    return works, errors, "".join(note_parts), partial


# ---------------------------------------------------------------------------
# Bilibili
# ---------------------------------------------------------------------------
def _parse_bilibili_uid(raw: Any) -> str:
    text = str(raw or "").strip()
    hint = "支持数字 UID 或 space.bilibili.com/<uid>、m.bilibili.com/space/<uid> 链接"
    if not text:
        raise ValueError("Bilibili 目标为空（%s）" % hint)
    uid_text = ""
    if re.fullmatch(r"\d{1,20}", text):
        uid_text = text
    else:
        candidate = text if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", text) else ("https://" + text.lstrip("/"))
        try:
            parsed = urllib.parse.urlsplit(candidate)
        except ValueError:
            raise ValueError("Bilibili 目标 URL 无效：%s（%s）" % (_clip(text), hint))
        if parsed.scheme.lower() not in ("http", "https"):
            raise ValueError("Bilibili 目标 URL 无效：%s（%s）" % (_clip(text), hint))
        host = (parsed.hostname or "").lower().rstrip(".")
        if host.startswith("www."):
            host = host[4:]
        segments = [urllib.parse.unquote(part) for part in parsed.path.split("/") if part]
        if host == "space.bilibili.com":
            if len(segments) < 1:
                raise ValueError("Bilibili 链接缺少 UID：%s（%s）" % (_clip(text), hint))
            uid_text = segments[0]
        elif host in ("m.bilibili.com", "bilibili.com"):
            if len(segments) >= 2 and segments[0].casefold() == "space":
                uid_text = segments[1]
            else:
                raise ValueError("Bilibili 链接缺少 /space/<uid> 路径：%s（%s）" % (_clip(text), hint))
        else:
            raise ValueError("Bilibili 目标不是有效的个人空间链接：%s（%s）" % (_clip(text), hint))
    if not re.fullmatch(r"\d{1,20}", uid_text):
        raise ValueError("Bilibili UID 无效：%s（%s）" % (_clip(uid_text), hint))
    uid = str(int(uid_text))
    if uid == "0":
        raise ValueError("Bilibili UID 无效：0（%s）" % hint)
    return uid


def _parse_bilibili_targets(targets: Any) -> tuple[list[str], list[str]]:
    uids: list[str] = []
    errors: list[str] = []
    seen: set[str] = set()
    for raw in _iter_targets(targets):
        try:
            uid = _parse_bilibili_uid(raw)
        except ValueError as exc:
            errors.append(str(exc))
            continue
        if uid not in seen:
            seen.add(uid)
            uids.append(uid)
    return uids, errors


def _bilibili_feed_url(uid: str, page: int, offset: str = "") -> str:
    params: list[tuple[str, str]] = [("host_mid", uid), ("page", str(page))]
    if offset:
        params.append(("offset", offset))
    params.extend([("type", "all"), ("web_location", "333.1387")])
    return _BILI_FEED_URL + "?" + urllib.parse.urlencode(params)


def _bilibili_detail_url(opus_id: str) -> str:
    return "%s?id=%s&features=%s" % (
        _BILI_DETAIL_URL,
        urllib.parse.quote(opus_id, safe=""),
        _BILI_DETAIL_FEATURES,
    )


def _bilibili_api_headers(referer: str) -> dict[str, str]:
    return {
        "User-Agent": _UA,
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Referer": referer,
    }


def _bilibili_post_url(raw_jump: Any, opus_id: str) -> str:
    url = str(raw_jump or "").strip()
    if url.startswith("//"):
        url = "https:" + url
    if url.lower().startswith(("http://", "https://")):
        return url
    return "https://www.bilibili.com/opus/%s" % opus_id


def _bilibili_stat_count(module_stat: Any, key: str) -> int:
    if not isinstance(module_stat, Mapping):
        return 0
    block = module_stat.get(key)
    if not isinstance(block, Mapping):
        return 0
    return _to_int(block.get("count"))


def _bilibili_parse_detail(item: Mapping[str, Any], feed_item: Mapping[str, Any], opus_id: str, uid: str) -> dict[str, Any]:
    modules = item.get("modules") if isinstance(item.get("modules"), Mapping) else {}
    author = modules.get("module_author") if isinstance(modules.get("module_author"), Mapping) else {}
    dynamic = modules.get("module_dynamic") if isinstance(modules.get("module_dynamic"), Mapping) else {}
    major = dynamic.get("major") if isinstance(dynamic.get("major"), Mapping) else {}
    opus = major.get("opus") if isinstance(major.get("opus"), Mapping) else {}
    basic = item.get("basic") if isinstance(item.get("basic"), Mapping) else {}
    module_stat = modules.get("module_stat")

    pics: list[dict[str, Any]] = []
    raw_pics = opus.get("pics") if isinstance(opus.get("pics"), list) else []
    for pic in raw_pics:
        if not isinstance(pic, Mapping):
            continue
        pic_url = str(pic.get("url") or "").strip()
        if pic_url.startswith("//"):
            pic_url = "https:" + pic_url
        if not pic_url.lower().startswith(("http://", "https://")):
            continue
        pics.append(
            {
                "url": pic_url,
                "width": _to_int(pic.get("width")),
                "height": _to_int(pic.get("height")),
            }
        )

    summary = opus.get("summary")
    summary_text = str(summary.get("text") or "") if isinstance(summary, Mapping) else ""
    raw_title = str(opus.get("title") or "")
    if raw_title.strip():
        title = _clean_title(raw_title)
    else:
        title = (
            _first_line(summary_text)
            or _first_line(feed_item.get("content"))
            or ("Bilibili 图文 %s" % opus_id)
        )

    author_name = str(author.get("name") or "").strip() or uid
    author_mid = author.get("mid")
    author_mid_text = str(author_mid).strip() if author_mid not in (None, "") else uid
    post_url = _bilibili_post_url(
        opus.get("jump_url") or basic.get("jump_url"),
        opus_id,
    )
    created_at = _epoch_to_utc(author.get("pub_ts"))
    likes = _bilibili_stat_count(module_stat, "like")
    replies = _bilibili_stat_count(module_stat, "comment")
    reposts = _bilibili_stat_count(module_stat, "forward")

    tags: list[str] = []
    _collect_tags(modules.get("module_tag"), tags)
    _collect_tags(dynamic.get("topic"), tags)
    _collect_tags(opus.get("tags"), tags)

    paywall = opus.get("paywall")
    visible = item.get("visible")
    restricted = bool(
        basic.get("is_only_fans")
        or basic.get("in_audit")
        or visible is False
        or bool(paywall)
    )
    return {
        "title": title,
        "url": post_url,
        "author": author_name,
        "author_mid": author_mid_text,
        "created_at": created_at,
        "likes": likes,
        "replies": replies,
        "reposts": reposts,
        "tags": tags,
        "pics": pics,
        "restricted": restricted,
    }


def _bilibili_api_error(scope: str, code: Any, message: str, status: int = 200) -> tuple[str, bool]:
    """构造 Bilibili API 错误；返回 (error string, 是否风控类错误)。"""
    code_text = str(code).strip()
    msg = _clip(message, 160)
    risky = code_text == "-412"
    if risky:
        detail = "code=-412" + ("，%s" % msg if msg else "")
        return (
            "%s触发接口风控（%s）；已停止抓取，请稍后再试。" % (scope, detail),
            True,
        )
    detail = "code=%s%s" % (code_text, "，%s" % msg if msg else "")
    if status != 200:
        detail += "，HTTP %d" % status
    return ("%s接口返回失败（%s）；已停止抓取。" % (scope, detail), False)


def crawl_bilibili(client, targets, artist_id, media_dir, safe_mode=True, limit=10, reporter=None):
    """抓取 Bilibili 图文/opus 动态；每张图一个 work，最多 limit 张（Cookie 可选）。"""
    _ = client
    aid = _validate_artist_id(artist_id)
    max_works = _normalize_limit(limit)
    safe = _safe_bool(safe_mode)
    media_root = Path(media_dir)

    uids, errors = _parse_bilibili_targets(targets)
    bili_cookie, _bili_source, bili_auth_label = _crawler_auth.site_cookie_mode("bilibili")
    note_parts = [_BILI_NOTE_BASE]
    if bili_cookie:
        note_parts.append(
            "Bilibili：已使用 %s（仅发送到 api.bilibili.com；图片 CDN 下载保持匿名；"
            "若 Cookie 仍不足，接口可能要求 WBI/buvid 等额外参数，保持真实结果不伪造成功）。"
            % bili_auth_label
        )
    else:
        note_parts.append("Bilibili：%s；保持匿名公开接口。" % bili_auth_label)
    partial_flag = False
    cap_hit = False
    api_code_stop = ""
    skipped_no_pics = 0
    skipped_restricted = 0
    last_detail_at = 0.0
    seen_opus: set[str] = set()
    candidates: list[dict[str, Any]] = []

    if not uids:
        if not errors:
            errors.append("Bilibili：未提供有效的 UID。")
        return [], errors, "".join(note_parts), True

    stop_all = False
    for uid in uids:
        if stop_all or len(candidates) >= max_works:
            break
        offset = ""
        _emit(reporter, "collect", 0, 0, "Bilibili：读取 UID %s 的图文/opus 动态…" % uid)
        for page in range(_BILI_MAX_PAGES):
            if stop_all or len(candidates) >= max_works:
                break
            feed_url = _bilibili_feed_url(uid, page, offset)
            feed_referer = "https://space.bilibili.com/%s/dynamic" % uid
            payload, status, transport_error, _content_type = _get_json(
                feed_url,
                _crawler_auth.site_request_headers(
                    "bilibili", feed_url, _bilibili_api_headers(feed_referer)
                ),
            )
            if transport_error:
                errors.append(
                    "Bilibili UID %s 第 %d 页动态列表网络错误：%s；已停止抓取。"
                    % (uid, page + 1, transport_error)
                )
                partial_flag = True
                stop_all = True
                break
            if not isinstance(payload, Mapping):
                if status != 200:
                    errors.append(
                        "Bilibili UID %s 第 %d 页动态列表请求失败：HTTP %d；已停止抓取。"
                        % (uid, page + 1, status)
                    )
                else:
                    errors.append(
                        "Bilibili UID %s 第 %d 页动态列表返回非 JSON 数据；已停止抓取。"
                        % (uid, page + 1)
                    )
                partial_flag = True
                stop_all = True
                break
            code = payload.get("code")
            if str(code) != "0":
                msg_text = str(payload.get("message") or payload.get("msg") or "")
                err, _risky = _bilibili_api_error(
                    "Bilibili UID %s 动态列表" % uid, code, msg_text, status
                )
                errors.append(err)
                api_code_stop = "code=%s" % str(code).strip()
                partial_flag = True
                stop_all = True
                break
            if status != 200:
                errors.append(
                    "Bilibili UID %s 第 %d 页动态列表 HTTP %d（响应 code=0，状态异常）；已停止抓取。"
                    % (uid, page + 1, status)
                )
                partial_flag = True
                stop_all = True
                break
            data = payload.get("data")
            if not isinstance(data, Mapping):
                errors.append("Bilibili UID %s 第 %d 页动态列表缺少 data；已停止抓取。" % (uid, page + 1))
                partial_flag = True
                stop_all = True
                break
            items = data.get("items")
            if not isinstance(items, list):
                errors.append("Bilibili UID %s 第 %d 页动态列表缺少 items；已停止抓取。" % (uid, page + 1))
                partial_flag = True
                stop_all = True
                break
            if not items:
                break

            for feed_item in items:
                if stop_all or len(candidates) >= max_works:
                    break
                if not isinstance(feed_item, Mapping):
                    continue
                opus_id = str(feed_item.get("opus_id") or "").strip()
                if not (opus_id.isdigit() and len(opus_id) <= 32):
                    match = re.search(r"/opus/(\d+)", str(feed_item.get("jump_url") or ""))
                    opus_id = match.group(1) if match else ""
                if not (opus_id.isdigit() and len(opus_id) <= 32):
                    continue
                if opus_id in seen_opus:
                    continue
                seen_opus.add(opus_id)

                # 逐条详情之间做短暂停顿；第一条不等待。
                if last_detail_at:
                    wait = _BILI_DETAIL_INTERVAL - (time.monotonic() - last_detail_at)
                    if wait > 0:
                        time.sleep(wait)
                detail_url = _bilibili_detail_url(opus_id)
                detail_referer = "https://www.bilibili.com/opus/%s" % opus_id
                _emit(reporter, "collect", len(candidates), max_works, "Bilibili：读取图文 %s 的详情…" % opus_id)
                detail_payload, detail_status, detail_transport, _ = _get_json(
                    detail_url,
                    _crawler_auth.site_request_headers(
                        "bilibili", detail_url, _bilibili_api_headers(detail_referer)
                    ),
                )
                last_detail_at = time.monotonic()
                detail_scope = "Bilibili 图文 %s 详情" % opus_id
                if detail_transport:
                    errors.append(
                        "%s网络错误：%s；已停止抓取。" % (detail_scope, detail_transport)
                    )
                    partial_flag = True
                    stop_all = True
                    break
                if not isinstance(detail_payload, Mapping):
                    if detail_status != 200:
                        errors.append(
                            "%s请求失败：HTTP %d；已停止抓取。" % (detail_scope, detail_status)
                        )
                    else:
                        errors.append("%s返回非 JSON 数据；已停止抓取。" % detail_scope)
                    partial_flag = True
                    stop_all = True
                    break
                detail_code = detail_payload.get("code")
                if str(detail_code) != "0":
                    msg_text = str(detail_payload.get("message") or detail_payload.get("msg") or "")
                    err, _risky = _bilibili_api_error(
                        detail_scope, detail_code, msg_text, detail_status
                    )
                    errors.append(err)
                    api_code_stop = "code=%s" % str(detail_code).strip()
                    partial_flag = True
                    stop_all = True
                    break
                if detail_status != 200:
                    errors.append(
                        "%s HTTP %d（响应 code=0，状态异常）；已停止抓取。"
                        % (detail_scope, detail_status)
                    )
                    partial_flag = True
                    stop_all = True
                    break
                detail_data = detail_payload.get("data")
                item = detail_data.get("item") if isinstance(detail_data, Mapping) else None
                if not isinstance(item, Mapping):
                    errors.append("%s缺少作品数据，已跳过。" % detail_scope)
                    partial_flag = True
                    continue

                parsed = _bilibili_parse_detail(item, feed_item, opus_id, uid)
                if parsed["restricted"] and safe:
                    skipped_restricted += 1
                    continue
                pics = parsed["pics"]
                if not pics:
                    skipped_no_pics += 1
                    continue

                remaining = max_works - len(candidates)
                take = pics[:remaining]
                page_count = len(pics)
                rating = "sensitive" if parsed["restricted"] else "safe"
                for media_index, pic in enumerate(take, start=1):
                    candidates.append(
                        {
                            "key": "bilibili_%s_%s_%d" % (uid, opus_id, media_index),
                            "work_id": "%s_%d" % (opus_id, media_index),
                            "source": "bilibili",
                            "title": parsed["title"],
                            "url": parsed["url"],
                            "original_url": pic["url"],
                            "author": parsed["author"],
                            "tags": list(parsed["tags"]),
                            "created_at": parsed["created_at"],
                            "rating": rating,
                            "likes": parsed["likes"],
                            "replies": parsed["replies"],
                            "reposts": parsed["reposts"],
                            "width": pic["width"],
                            "height": pic["height"],
                            "page_count": page_count,
                            "media_index": media_index,
                            "opus_id": opus_id,
                            "author_mid": parsed["author_mid"],
                            "_image_url": pic["url"],
                            "_download_headers": dict(
                                {
                                    "User-Agent": _UA,
                                    "Accept": _BILI_IMAGE_ACCEPT,
                                    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                                    "Referer": parsed["url"],
                                }
                            ),
                        }
                    )

            if stop_all or len(candidates) >= max_works:
                break
            next_offset = str(data.get("offset") or "").strip()
            if "has_more" in data:
                has_more = bool(data.get("has_more"))
            else:
                has_more = bool(next_offset)
            if has_more and not next_offset:
                # 少数响应未带 offset 时，按图集/opus 列表约定以最后一条 opus_id 作为游标兜底。
                last_id = str(items[-1].get("opus_id") or "").strip() if items else ""
                next_offset = last_id
            if not has_more:
                break
            if not next_offset or next_offset == offset:
                partial_flag = True
                note_parts.append("动态列表分页游标缺失或未前进，已停止翻页，结果可能不完整。")
                break
            if page >= _BILI_MAX_PAGES - 1:
                cap_hit = True
                break
            offset = next_offset

    if cap_hit:
        partial_flag = True
        note_parts.append(
            "已达到最多 %d 页的翻页上限且仍有更多动态，结果可能不完整。" % _BILI_MAX_PAGES
        )
    if api_code_stop:
        if api_code_stop == "code=-412":
            note_parts.append(
                "接口返回风控（code=-412），已提前停止；请稍后再试（当前请求：%s）。"
                % bili_auth_label
            )
        else:
            note_parts.append(
                "接口返回错误（%s），已提前停止（当前请求：%s）。"
                % (api_code_stop, bili_auth_label)
            )
    if skipped_restricted:
        note_parts.append("安全模式已跳过仅粉丝/付费/审核中等受限图文 %d 条。" % skipped_restricted)
    if skipped_no_pics:
        note_parts.append("已跳过无图片的纯文字条目 %d 条。" % skipped_no_pics)

    works, download_errors = _download_candidates(
        candidates, aid, media_root, reporter, "Bilibili", "Bilibili 图片下载失败"
    )
    errors.extend(download_errors)
    if download_errors:
        partial_flag = True
    if not candidates and not errors and not skipped_no_pics and not skipped_restricted:
        _emit(reporter, "collect", 0, 0, "Bilibili：UID %s 没有可抓取的图文动态" % ", ".join(uids))
    partial = bool(partial_flag or errors)
    return works, errors, "".join(note_parts), partial
