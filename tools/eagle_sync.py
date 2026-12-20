#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""画师收集器 · Eagle 同步（Web API V2）。

数据来源是爬虫抓取的完整作品：data/crawler/works/<artist_id>.json。
只有 curated 画师记录里 crawler_targets 任一非空，才算加入爬虫列表。
只同步 work["image"] 指向的本地存在图片；不再同步 representative_works/预览图。

安全约定：
- --dry-run 只读 Eagle GET + 只读本地文件，绝不做 item/add、item/update、
  folder/create、folder/update，也绝不写 eagle_state.json / eagle_sync_state.json。
- 清理只回收 Eagle 根文件夹“画师收集器”及其子文件夹内的条目；带根外文件夹的
  条目一律保护，不回收。
- 文件夹枚举统一使用 GET /api/folder/list（整库树）；artist.eagle_folder_id 指向
  库内任意已有文件夹时直接复用为外部绑定（不改位置/名称/描述/图标，不参与清理）。
- 真实运行由 lead 执行；普通开发/测试请使用 --dry-run 或假接口单测。
"""
from __future__ import annotations

import argparse
import concurrent.futures
import copy
import hashlib
import json
import os
import re
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple
from urllib.parse import urlparse

import requests

ROOT = Path(__file__).resolve().parent.parent
EAGLE_BASE = "http://127.0.0.1:41595"
STATE_FILE = ROOT / "data" / "eagle_state.json"
CURATED_FILE = ROOT / "data" / "curated" / "artists.json"
CRAWLED_WORKS_DIR = ROOT / "data" / "crawler" / "works"

ROOT_FOLDER_NAME = "画师收集器"
DEFAULT_ROOT_ID = "MXQE7V5IIAEAC"
ROOT_DESCRIPTION = "画师收集器 · 爬虫完整作品同步"
CATEGORY_ORDER = ["插画师", "穿搭", "游戏/资讯", "Coser", "娃圈"]
CATEGORY_DESCRIPTIONS = {
    "插画师": "画师收集器 · 插画师",
    "穿搭": "画师收集器 · 穿搭",
    "游戏/资讯": "画师收集器 · 游戏/资讯",
    "Coser": "画师收集器 · Coser",
    "娃圈": "画师收集器 · 娃圈",
}
CATEGORY_ICON_COLORS = {
    "插画师": "blue",
    "穿搭": "pink",
    "游戏/资讯": "green",
    "Coser": "purple",
    "娃圈": "yellow",
}

PAGE_SIZE = 1000                      # Eagle item/get / folder/get 文档最大 limit
ITEM_FIELDS = ["id", "name", "url", "folders", "tags", "annotation", "isDeleted"]
MAX_ITEM_NAME = 160
MAX_TAGS = 18
MAX_ARTIST_TAGS = 6
MAX_WORK_TAGS = 8
MAX_ANNOTATION_TAGS = 12
ITEM_ID_MAX_LEN = 64
ITEM_ID_PREFIX = "full_"
PREVIEW_ID_PREFIX = "shu_"


def _env_number(name: str, default: float, low: float, high: float) -> float:
    """读取可选的环境调参；非法值回退默认值并夹在安全范围内。"""
    try:
        raw = os.environ.get(name, "")
        value = float(raw) if raw else float(default)
    except (TypeError, ValueError):
        value = float(default)
    if value != value:  # NaN
        value = float(default)
    return max(low, min(high, value))


# 新增是主要瓶颈：旧实现逐项串行，并且给失败条目固定等待 25s+15s。
# 现在默认 4 路并发 + thread-local Session；单个失败条目等待缩短，但仍覆盖
# 正常 Eagle 本地落盘延迟。可通过环境变量调参，无需改 server.py。
SYNC_WORKERS = int(_env_number("EAGLE_SYNC_WORKERS", 4, 1, 8))
ADD_WAIT_TIMEOUT = _env_number("EAGLE_SYNC_ADD_TIMEOUT", 15.0, 2.0, 120.0)
ADD_DUPLICATE_CHECK_TIMEOUT = 0.8
RESTORE_WAIT_TIMEOUT = _env_number("EAGLE_SYNC_RESTORE_TIMEOUT", 8.0, 2.0, 120.0)
TRASH_WORKERS = 4
TRASH_PASSES = 2
TRASH_SETTLE_SECONDS = 0.25
MAX_FAILURES_IN_STATE = 80

SOURCE_LABELS = {
    "pixiv": "Pixiv",
    "twitter": "Twitter",
    "xiaohongshu": "小红书",
    "gelbooru": "Gelbooru",
    "danbooru": "Danbooru",
    "yandere": "Yande.re",
    "weibo": "微博",
    "fanbox": "Fanbox",
    "patreon": "Patreon",
    "instagram": "Instagram",
    "bilibili": "哔哩哔哩",
    "artstation": "ArtStation",
    "lofter": "Lofter",
    "pinterest": "Pinterest",
    "tiktok": "TikTok",
    "douyin": "抖音",
}

PLATFORM_ALIASES = {
    "pixiv": "pixiv",
    "twitter": "twitter",
    "x": "twitter",
    "tweet": "twitter",
    "xhs": "xiaohongshu",
    "xiaohongshu": "xiaohongshu",
    "redbook": "xiaohongshu",
    "小红书": "xiaohongshu",
    "gelbooru": "gelbooru",
    "danbooru": "danbooru",
    "yandere": "yandere",
    "yande.re": "yandere",
    "weibo": "weibo",
    "微博": "weibo",
    "fanbox": "fanbox",
    "patreon": "patreon",
    "instagram": "instagram",
    "ins": "instagram",
    "bilibili": "bilibili",
    "b站": "bilibili",
    "artstation": "artstation",
    "lofter": "lofter",
    "pinterest": "pinterest",
    "tiktok": "tiktok",
    "douyin": "douyin",
    "抖音": "douyin",
}


class EagleError(RuntimeError):
    """Eagle 接口或同步流程的可读错误。"""


_LOG_LOCK = threading.Lock()
_HTTP_LOCAL = threading.local()


def log(message: str) -> None:
    # 并发 worker 会同时写日志；加锁避免多行粘连/交错。
    with _LOG_LOCK:
        print(f"[eagle_sync] {message}", flush=True)


def _http_session() -> requests.Session:
    """每个工作线程复用一个 requests.Session（连接池/keep-alive），降低连接开销。

    requests.Session 不保证跨线程安全，因此不共享全局 Session。
    """
    session = getattr(_HTTP_LOCAL, "session", None)
    if session is None:
        session = requests.Session()
        _HTTP_LOCAL.session = session
    return session


# ---------------------------------------------------------------------------
# 文件 / JSON / Eagle HTTP 基础
# ---------------------------------------------------------------------------


def load_json_file(path: Path) -> Any:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def atomic_write_json(path: Path, data: Any) -> None:
    """原子写 JSON（先写临时文件再 replace）。仅真实运行调用。"""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except OSError as exc:
        raise EagleError(f"写入 {path} 失败：{exc}") from exc


def load_state(path: Optional[Path] = None) -> Dict[str, Any]:
    path = STATE_FILE if path is None else path
    if not path.is_file():
        return {}
    try:
        data = load_json_file(path)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError) as exc:
        log(f"警告：读取旧 state 失败（按空状态继续）：{exc}")
        return {}


def write_state(state: Dict[str, Any], path: Optional[Path] = None) -> None:
    atomic_write_json(STATE_FILE if path is None else path, state)


def _api_error_message(path: str, payload: Any) -> str:
    if isinstance(payload, dict):
        for key in ("message", "error", "msg"):
            val = payload.get(key)
            if val:
                return str(val)
        return json.dumps(payload, ensure_ascii=False)[:300]
    return str(payload)[:300]


def _eagle_once(
    method: str,
    path: str,
    payload: Optional[Dict[str, Any]] = None,
    params: Optional[Dict[str, Any]] = None,
    timeout: float = 30.0,
) -> Any:
    url = EAGLE_BASE.rstrip("/") + path
    query = dict(params or {})
    body = payload
    if method.upper() == "GET" and payload:
        query.update(payload)
        body = None
    try:
        resp = _http_session().request(
            method.upper(), url, params=query or None, json=body, timeout=timeout,
        )
    except requests.RequestException as exc:
        raise EagleError(
            f"无法连接 Eagle API（{url}）：请确认 Eagle 已启动且 API V2 服务开启。"
            f"原始错误：{exc}"
        ) from exc
    if resp.status_code >= 400:
        raise EagleError(f"Eagle API {path} HTTP {resp.status_code}：{resp.text[:300]}")
    try:
        data = resp.json()
    except ValueError as exc:
        raise EagleError(f"Eagle API {path} 返回非 JSON：{resp.text[:300]}") from exc
    if not isinstance(data, dict) or data.get("status") != "success":
        raise EagleError(f"Eagle API {path} 返回失败：{_api_error_message(path, data)}")
    return data.get("data")


def eagle_call(
    method: str,
    path: str,
    payload: Optional[Dict[str, Any]] = None,
    params: Optional[Dict[str, Any]] = None,
    timeout: float = 30.0,
    attempts: int = 1,
    backoff: float = 0.5,
) -> Any:
    """调用 Eagle V2 API；attempts>1 时按退避重试。测试可整体 monkeypatch 本函数。"""
    attempts = max(1, int(attempts))
    last_exc: Optional[EagleError] = None
    for index in range(attempts):
        try:
            return _eagle_once(method, path, payload=payload, params=params, timeout=timeout)
        except EagleError as exc:
            last_exc = exc
            if index + 1 < attempts:
                time.sleep(min(backoff * (2 ** index), 5.0))
    assert last_exc is not None
    raise last_exc


def read_library_path(prev_state: Dict[str, Any]) -> str:
    """只读获取 Eagle 素材库路径；失败时退回旧 state 的值。"""
    try:
        data = eagle_call("GET", "/api/v2/library/info", timeout=12.0, attempts=1)
        if isinstance(data, dict):
            raw = data.get("path") or data.get("library") or data.get("name") or ""
            if isinstance(raw, str) and raw.strip():
                return raw.strip()
    except EagleError:
        pass
    raw = prev_state.get("library")
    return raw if isinstance(raw, str) else ""


# ---------------------------------------------------------------------------
# 纯文本 / 标签 / item 字段构建
# ---------------------------------------------------------------------------

_TEXT_KEYS = (
    "name", "title", "text", "label", "value", "tag", "display_name",
    "translated_name", "original", "username", "handle", "id",
)


def _text_of(value: Any) -> str:
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, dict):
        for key in _TEXT_KEYS:
            if key in value and value[key] not in (None, "", [], {}):
                text = _text_of(value[key])
                if text:
                    return text
        return ""
    if isinstance(value, (list, tuple)):
        for item in value:
            text = _text_of(item)
            if text:
                return text
    return str(value)


def clean_text(value: Any, max_len: Optional[int] = None) -> str:
    text = _text_of(value)
    text = text.replace("\u3000", " ").replace("\r", " ").replace("\n", " ")
    text = re.sub(r"\s+", " ", text).strip()
    if max_len is not None and len(text) > max_len:
        if max_len <= 1:
            text = text[:max_len]
        else:
            text = text[: max_len - 1].rstrip() + "…"
    return text


def _id_text(value: Any) -> str:
    if isinstance(value, (str, int)) and not isinstance(value, bool):
        return str(value).strip()
    if isinstance(value, dict):
        for key in ("id", "value", "uid", "user_id", "work_id", "key"):
            if value.get(key) not in (None, "", [], {}):
                return str(value[key]).strip()
    return ""


def canonical_platform(raw: Any) -> str:
    """把平台/域名/label 归一为已知平台键；未知的短英文 token 原样返回。"""
    text = clean_text(raw).lower()
    if not text:
        return ""
    if "://" in text or text.startswith("www."):
        host = ""
        try:
            host = (urlparse(text if "://" in text else "https://" + text).hostname or "").lower()
        except ValueError:
            host = ""
        text = host
        if "pixiv" in host:
            return "pixiv"
        if "twitter" in host or host in ("x.com", "www.x.com"):
            return "twitter"
        if "xiaohongshu" in host or "xhslink" in host:
            return "xiaohongshu"
        if "gelbooru" in host:
            return "gelbooru"
        if "danbooru" in host:
            return "danbooru"
        if "yande.re" in host:
            return "yandere"
        if "weibo" in host:
            return "weibo"
        if "fanbox" in host:
            return "fanbox"
        if "patreon" in host:
            return "patreon"
        if "instagram" in host:
            return "instagram"
        if "bilibili" in host or host == "b23.tv":
            return "bilibili"
        if "artstation" in host:
            return "artstation"
        if "lofter" in host:
            return "lofter"
        if "pinterest" in host:
            return "pinterest"
        if "douyin" in host:
            return "douyin"
        if "tiktok" in host:
            return "tiktok"
        return ""
    compact = text.replace(" ", "").replace("-", "_")
    if compact in PLATFORM_ALIASES:
        return PLATFORM_ALIASES[compact]
    if re.fullmatch(r"[a-z][a-z0-9_.]{1,31}", compact):
        return compact
    return ""


def known_platform(raw: Any) -> str:
    """只接受已知平台 token（避免任意 work key 前缀被误当来源）。"""
    text = clean_text(raw).lower().replace(" ", "").replace("-", "_")
    return PLATFORM_ALIASES.get(text, "")


def _platform_from_url(url: str) -> str:
    return canonical_platform(url)


def artist_platform(artist: Dict[str, Any]) -> str:
    for key in ("platform", "source_platform", "site"):
        val = canonical_platform(artist.get(key))
        if val:
            return val
    for key in ("id", "artist_id"):
        raw = _id_text(artist.get(key))
        if "_" in raw:
            pref = known_platform(raw.split("_", 1)[0])
            if pref:
                return pref
        if raw:
            low = raw.lower()
            for token, plat in (
                ("pixiv", "pixiv"), ("twitter", "twitter"), ("xhs", "xiaohongshu"),
                ("xiaohongshu", "xiaohongshu"), ("gelbooru", "gelbooru"),
                ("danbooru", "danbooru"), ("weibo", "weibo"),
            ):
                if low.startswith(token):
                    return plat
    for key in ("profile_url", "url", "website"):
        val = artist.get(key)
        if isinstance(val, str):
            plat = _platform_from_url(val)
            if plat:
                return plat
    label = clean_text(artist.get("platform_label")).lower()
    if label:
        for token, plat in PLATFORM_ALIASES.items():
            if label == token:
                return plat
    return ""


def _source_label(platform: str, artist: Optional[Dict[str, Any]] = None) -> str:
    if platform and artist is not None:
        ap = artist_platform(artist)
        if ap == platform:
            label = clean_text(artist.get("platform_label"))
            if label:
                return label
    label = SOURCE_LABELS.get(platform)
    if label:
        return label
    label = clean_text((artist or {}).get("platform_label"))
    if label:
        return label
    return platform.replace("_", " ").title() if platform else "其他"


def normalized_category(raw: Any) -> str:
    text = clean_text(raw)
    if not text:
        return CATEGORY_ORDER[0]
    low = text.replace("／", "/").casefold()
    for cat in CATEGORY_ORDER:
        if cat.casefold() == low:
            return cat
    aliases = {
        "插画": "插画师", "插画师": "插画师", "illustrator": "插画师", "illustration": "插画师",
        "穿搭": "穿搭", "ootd": "穿搭", "fashion": "穿搭",
        "coser": "Coser", "cos": "Coser", "cosplay": "Coser",
        "娃圈": "娃圈", "doll": "娃圈", "bjd": "娃圈",
        "游戏/资讯": "游戏/资讯", "游戏资讯": "游戏/资讯", "游戏": "游戏/资讯", "资讯": "游戏/资讯",
    }
    return aliases.get(low, text)


def safe_folder_name(raw: Any, fallback: str = "未命名画师") -> str:
    text = clean_text(raw)
    if not text:
        text = fallback
    text = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "・", text)
    text = text.strip()
    return (text or fallback)[:100]


def folder_description(artist: Dict[str, Any], category: str) -> str:
    name = clean_text(artist.get("name")) or cleaned_artist_id(artist)
    intro = clean_text(artist.get("bio") or artist.get("notes_note") or "")
    if intro:
        return clean_text(f"画师收集器 · {name}（{category}）｜{intro}", max_len=500)
    return clean_text(f"画师收集器 · {name}（{category}）")


def _artist_raw_id(artist: Dict[str, Any]) -> str:
    for key in ("id", "artist_id", "platform_id", "uid"):
        val = _id_text(artist.get(key))
        if val:
            return val
    for key in ("profile_url", "url", "website"):
        val = clean_text(artist.get(key))
        if val:
            return val
    for key in ("name", "nickname"):
        val = clean_text(artist.get(key))
        if val:
            return val
    return "unknown_artist"


def cleaned_artist_id(artist: Dict[str, Any]) -> str:
    """稳定且适合拼 Eagle item id / 文件名；正常 crawler artist id 原样返回。"""
    raw = _artist_raw_id(artist)
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", raw).strip("_.")
    if safe and safe not in (".", ".."):
        return safe[:80]
    return "artist_" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def artist_scope(artist: Dict[str, Any]) -> str:
    """画师作用域：优先原始 artist id（用作 crawler 文件名），否则清洗后的 id。"""
    raw = _artist_raw_id(artist)
    if re.fullmatch(r"[A-Za-z0-9_.@-]+", raw) and raw not in (".", ".."):
        return raw
    return cleaned_artist_id(artist)


def _artist_name(artist: Dict[str, Any], scope: str = "") -> str:
    name = clean_text(artist.get("name") or artist.get("nickname") or artist.get("title"))
    return name or scope or cleaned_artist_id(artist)


def make_item_id(scope: str, key: str) -> str:
    """稳定 item id：full_<artist_scope_hash8>_<sanitized work key>，最多 64 字符。"""
    scope_hash = hashlib.sha1(str(scope).encode("utf-8")).hexdigest()[:8]
    prefix = f"{ITEM_ID_PREFIX}{scope_hash}_"
    raw_key = str(key if key is not None else "").strip()
    sanitized = re.sub(r"[^A-Za-z0-9_-]+", "_", raw_key)
    sanitized = re.sub(r"_+", "_", sanitized).strip("_-")
    max_key_len = ITEM_ID_MAX_LEN - len(prefix)
    if sanitized and len(sanitized) <= max_key_len:
        return prefix + sanitized
    digest = hashlib.sha1(raw_key.encode("utf-8")).hexdigest()[:12]
    if sanitized:
        room = max_key_len - len(digest) - 1
        base = sanitized[:room].rstrip("_-") if room > 0 else ""
        if base:
            return (prefix + base + "_" + digest)[:ITEM_ID_MAX_LEN]
    fallback = "work_" + digest
    return prefix + fallback[:max_key_len]


def _work_key(work: Dict[str, Any]) -> str:
    for key in ("key", "work_key", "id", "work_id"):
        val = work.get(key)
        if val not in (None, "", [], {}):
            return _id_text(val)
    return ""


def _work_title(work: Dict[str, Any]) -> str:
    for key in ("title", "name", "caption"):
        val = work.get(key)
        if val not in (None, "", [], {}):
            text = clean_text(val)
            if text:
                return text
    return "无题"


def _work_url(work: Dict[str, Any]) -> str:
    for key in ("url", "website", "post_url", "web_url", "original_url", "page_url"):
        val = work.get(key)
        if isinstance(val, dict):
            for sub in ("url", "href", "link"):
                if isinstance(val.get(sub), str) and val[sub].strip():
                    return val[sub].strip()
        elif isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def _work_platform(work: Dict[str, Any], key: str, artist: Dict[str, Any]) -> str:
    for field in ("platform", "source_platform", "site", "source"):
        val = work.get(field)
        if isinstance(val, dict):
            for sub in ("platform", "name", "label", "url"):
                if val.get(sub):
                    plat = canonical_platform(val[sub])
                    if plat:
                        return plat
            continue
        if isinstance(val, str):
            text = val.strip()
            if not text:
                continue
            # source 可能是 URL / 说明文字；只接受能识别为平台的 token/域名。
            if "://" in text or text.startswith("www."):
                plat = _platform_from_url(text)
            else:
                plat = known_platform(text) or known_platform(text.split("_", 1)[0])
            if plat:
                return plat
    if key:
        prefix = key.split("_", 1)[0]
        plat = known_platform(prefix)
        if plat:
            return plat
    url = _work_url(work)
    if url:
        plat = _platform_from_url(url)
        if plat:
            return plat
    return artist_platform(artist)


def _collect_tag_texts(*values: Any) -> List[str]:
    out: List[str] = []
    for value in values:
        if value is None or value is False:
            continue
        if isinstance(value, str):
            # 字符串标签允许逗号/顿号/分号分隔；保留斜杠（如 游戏/资讯）。
            for part in re.split(r"[,，、;；\n]+", value):
                text = clean_text(part, max_len=40)
                if text:
                    out.append(text)
        elif isinstance(value, dict):
            text = clean_text(value, max_len=40)
            if text:
                out.append(text)
        elif isinstance(value, (list, tuple, set)):
            for element in value:
                out.extend(_collect_tag_texts(element))
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            out.append(str(value))
    return out


def _append_unique(tags: List[str], seen: Set[str], candidates: Sequence[str], limit: int) -> int:
    added = 0
    for tag in candidates:
        if added >= limit or len(tags) >= MAX_TAGS:
            break
        key = tag.casefold()
        if not tag or key in seen:
            continue
        seen.add(key)
        tags.append(tag)
        added += 1
    return added


def _stat_int(value: Any) -> int:
    if value is None or isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        try:
            n = int(value)
        except (ValueError, OverflowError):
            return 0
        return max(0, n)
    if isinstance(value, str):
        text = value.strip().replace(",", "").replace(" ", "")
        if not text:
            return 0
        multiplier = 1
        if text.endswith("万"):
            multiplier = 10000
            text = text[:-1]
        elif text.lower().endswith("k"):
            multiplier = 1000
            text = text[:-1]
        try:
            return max(0, int(float(text) * multiplier))
        except ValueError:
            return 0
    if isinstance(value, dict):
        for key in ("count", "value", "total", "likes", "bookmarks"):
            if key in value:
                return _stat_int(value[key])
    return 0


def _work_stats(work: Dict[str, Any]) -> Tuple[int, int]:
    likes = 0
    bookmarks = 0
    for key in ("likes", "like_count", "liked_count", "likes_count", "favorites", "fav_count", "favs"):
        if key in work and work.get(key) not in (None, ""):
            likes = _stat_int(work.get(key))
            if likes:
                break
    for key in ("bookmarks", "bookmark_count", "bookmarked_count", "collects", "collected_count", "collections"):
        if key in work and work.get(key) not in (None, ""):
            bookmarks = _stat_int(work.get(key))
            if bookmarks:
                break
    stats = work.get("stats") or work.get("statistics") or work.get("counts")
    if isinstance(stats, dict):
        if not likes:
            for key in ("likes", "like_count", "liked_count", "favorites"):
                if stats.get(key) is not None:
                    likes = _stat_int(stats.get(key))
                    if likes:
                        break
        if not bookmarks:
            for key in ("bookmarks", "bookmark_count", "collects", "collections"):
                if stats.get(key) is not None:
                    bookmarks = _stat_int(stats.get(key))
                    if bookmarks:
                        break
    return likes, bookmarks


def _shorten_title(title: str, artist_name: str, max_len: int = MAX_ITEM_NAME) -> str:
    title = clean_text(title) or "无题"
    artist_name = clean_text(artist_name)
    if not artist_name:
        return clean_text(title, max_len=max_len)
    separator = " — "
    full = f"{title}{separator}{artist_name}"
    if len(full) <= max_len:
        return full
    room = max_len - len(separator) - len(artist_name)
    if room >= 4:
        short_title = title[: room - 1].rstrip() + "…"
        return f"{short_title}{separator}{artist_name}"
    if len(artist_name) <= max_len:
        return artist_name
    return clean_text(artist_name, max_len=max_len)


_WIN_ILLEGAL_NAME_MAP = str.maketrans({
    ":": "：", "/": "／", "\\": "＼", "*": "＊", "?": "？",
    '"': "＂", "<": "＜", ">": "＞", "|": "｜",
})


def safe_eagle_item_name(name: str) -> str:
    """把 Windows 文件名非法字符替换为全角字符，避免 Eagle 的“按 name 找媒体文件”失败。

    Eagle 会把 title 当作 ``name`` 并据此定位 ``<name>.<ext>`` / ``<name>_thumbnail.png``；
    FAT/NTFS 不允许半角 ``: / \\ * ? " < > |``，Eagle 写盘时会把它们去掉，但查文件仍按
    原始 name 拼路径，结果就是“找不到文件”（如 “Hyperdimension: Girls Frontline”）。
    在入库前统一做全角替换，写盘名与 metadata.name 就能一一对应。
    """
    text = str(name or "").translate(_WIN_ILLEGAL_NAME_MAP)
    text = "".join(ch for ch in text if ch >= " " and ch not in "\x7f")
    text = text.rstrip(" .")
    return text or "无题"


def work_image_candidates(work: Dict[str, Any]) -> List[str]:
    """只取 image（以及少数同义本地字段，仅 image 字符串缺失时兜底）。"""
    image = work.get("image")
    candidates: List[str] = []
    if isinstance(image, str) and image.strip():
        candidates.append(image.strip())
    elif isinstance(image, dict):
        for key in ("path", "local_path", "file", "file_path", "image_path"):
            val = image.get(key)
            if isinstance(val, str) and val.strip():
                candidates.append(val.strip())
    if not candidates:
        for field in ("image_path", "local_image", "image_file"):
            val = work.get(field)
            if isinstance(val, str) and val.strip():
                candidates.append(val.strip())
    return candidates


def resolve_local_image(raw: Any) -> Optional[Path]:
    """解析 image 本地路径；相对路径按项目根解析。仅用于 is_file 检查/传给 item/add。"""
    text = clean_text(raw)
    if not text:
        return None
    low = text.lower()
    if low.startswith(("http://", "https://", "data:", "file://")):
        return None
    try:
        path = Path(text).expanduser()
    except (OSError, RuntimeError, ValueError):
        return None
    candidates: List[Path] = []
    if path.is_absolute():
        candidates.append(path)
    else:
        candidates.append(ROOT / path)
        # 爬虫作品与导入图片的本地路径以媒体根 data/images 为基准（如 images/crawler/...），
        # 而旧预览/raw 记录的路径可能已带 data/ 前缀；两种写法都尝试。
        candidates.append(ROOT / "data" / path)
    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate.resolve()
        except (OSError, RuntimeError):
            continue
    return None


def _work_image_path(work: Dict[str, Any]) -> Optional[Path]:
    for raw in work_image_candidates(work):
        resolved = resolve_local_image(raw)
        if resolved is not None:
            return resolved
    return None


def build_item(
    artist: Dict[str, Any],
    work: Dict[str, Any],
    folder_id: Optional[str] = None,
    item_id: Optional[str] = None,
    *,
    scope: Optional[str] = None,
    category: Optional[str] = None,
) -> Dict[str, Any]:
    """构造期望的 Eagle item 字段（纯函数，无 API/文件写）。

    返回字段：id/name/tags/annotation/folders/website；真实 add 时另加本地 path。
    若传入 item_id（正常同步路径），同 work 永远复用同一 id；否则由 scope+work.key 计算。
    """
    scope = scope or artist_scope(artist)
    category = normalized_category(category if category is not None else artist.get("category"))
    artist_name = _artist_name(artist, scope)
    key = _work_key(work)
    if item_id is None:
        item_id = make_item_id(scope, key or "work_0")
    title = _work_title(work)
    url = _work_url(work)
    work_platform = _work_platform(work, key, artist)
    source_label = _source_label(work_platform, artist if work_platform == artist_platform(artist) else None)

    name = safe_eagle_item_name(_shorten_title(title, artist_name, MAX_ITEM_NAME))

    tags: List[str] = []
    seen: Set[str] = set()
    core = [ROOT_FOLDER_NAME, category, source_label, artist_name]
    _append_unique(tags, seen, [clean_text(t, max_len=40) for t in core], MAX_TAGS)
    _append_unique(tags, seen, _collect_tag_texts(artist.get("style_tags")), MAX_ARTIST_TAGS)
    _append_unique(tags, seen, _collect_tag_texts(artist.get("tags")), MAX_ARTIST_TAGS)
    work_tags_all = _collect_tag_texts(work.get("tags"))
    _append_unique(tags, seen, work_tags_all, MAX_WORK_TAGS)
    tags = tags[:MAX_TAGS]

    lines: List[str] = []
    artist_line = f"画师：{artist_name}"
    details: List[str] = []
    artist_source_label = _source_label(artist_platform(artist), artist) if artist_platform(artist) else ""
    if artist_source_label:
        details.append(artist_source_label)
    if scope and scope != "unknown_artist":
        details.append(scope)
    if details:
        artist_line += "（" + " · ".join(details) + "）"
    lines.append(artist_line)
    lines.append(f"作品：{title}")
    if url:
        lines.append(f"来源：{url}")
    if work_tags_all:
        lines.append("标签：" + " / ".join(work_tags_all[:MAX_ANNOTATION_TAGS]))
    likes, bookmarks = _work_stats(work)
    if likes or bookmarks:
        parts = []
        if likes:
            parts.append(f"点赞 {likes}")
        if bookmarks:
            parts.append(f"收藏 {bookmarks}")
        lines.append(" · ".join(parts))
    annotation = "\n".join(lines)[:4000]

    folders = [str(folder_id)] if folder_id else []
    item: Dict[str, Any] = {
        "id": item_id,
        "name": name,
        "tags": tags,
        "annotation": annotation,
        "folders": folders,
        "website": url,
    }
    return item


def _item_field_set(live: Dict[str, Any], key: str) -> str:
    val = live.get(key)
    if isinstance(val, list):
        return str(val[0]) if val else ""
    return str(val or "")


def item_metadata_diff(live: Dict[str, Any], wanted: Dict[str, Any], folder_id: str) -> List[str]:
    """比较 Eagle 现有条目与期望字段，返回有差异的字段名列表。"""
    changes: List[str] = []
    if (live.get("name") or "") != (wanted.get("name") or ""):
        changes.append("name")
    live_tags = [str(t) for t in (live.get("tags") or [])]
    wanted_tags = [str(t) for t in (wanted.get("tags") or [])]
    if set(live_tags) != set(wanted_tags):
        changes.append("tags")
    if (live.get("annotation") or "") != (wanted.get("annotation") or ""):
        changes.append("annotation")
    live_folders = [str(f) for f in (live.get("folders") or [])]
    if live_folders != [str(folder_id)]:
        changes.append("folders")
    wanted_url = wanted.get("website") or ""
    if wanted_url:
        live_url = _item_field_set(live, "url") or _item_field_set(live, "website")
        if live_url != wanted_url:
            changes.append("website")
    return changes


def item_metadata_dirty(live: Dict[str, Any], wanted: Dict[str, Any], folder_id: str) -> bool:
    return bool(item_metadata_diff(live, wanted, folder_id))


def _update_payload(item_id: str, wanted: Dict[str, Any], folder_id: str, *, restore: bool = False) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "id": item_id,
        "name": wanted["name"],
        "tags": list(wanted.get("tags") or []),
        "annotation": wanted.get("annotation") or "",
        "folders": [str(folder_id)],
    }
    if wanted.get("website"):
        payload["url"] = wanted["website"]
    if restore:
        payload["isDeleted"] = False
    return payload


def update_item_metadata(
    item_id: str,
    wanted: Dict[str, Any],
    folder_id: str,
    timeout: float = 20.0,
) -> Any:
    """更新已存在条目的元数据/归属（仅在 item_metadata_dirty 为真时调用）。"""
    payload = _update_payload(item_id, wanted, folder_id)
    return eagle_call("POST", "/api/v2/item/update", payload, timeout=timeout, attempts=3, backoff=0.5)


def get_live_item(item_id: str, timeout: float = 20.0) -> Optional[Dict[str, Any]]:
    data = eagle_call(
        "POST",
        "/api/v2/item/get",
        {"ids": [str(item_id)], "fields": ITEM_FIELDS},
        timeout=timeout,
        attempts=2,
        backoff=0.4,
    )
    for item in _extract_items(data):
        if str(item.get("id")) == str(item_id) and not item.get("isDeleted"):
            return item
    return None


def wait_for_live_item(
    item_id: str,
    folder_id: Optional[str] = None,
    timeout: float = 30.0,
    interval: float = 0.2,
) -> Optional[Dict[str, Any]]:
    """轮询直到条目 live 且归属目标文件夹（或超时返回最后一个 live 条目）。"""
    deadline = time.monotonic() + max(0.0, float(timeout))
    last_live: Optional[Dict[str, Any]] = None
    last_exc: Optional[EagleError] = None
    while True:
        remaining = deadline - time.monotonic()
        try:
            live = get_live_item(item_id, timeout=min(20.0, max(2.0, remaining)))
        except EagleError as exc:
            live = None
            last_exc = exc
        if live is not None:
            last_live = live
            if not folder_id or str(folder_id) in [str(f) for f in (live.get("folders") or [])]:
                return live
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            if last_live is not None:
                return last_live
            if last_exc is not None:
                raise last_exc
            return None
        time.sleep(min(interval, remaining))


def add_from_path(
    image_path: Any,
    wanted: Dict[str, Any],
    timeout: float = 60.0,
    wait_timeout: Optional[float] = None,
) -> Dict[str, Any]:
    """把本地临时图片按已构造的 wanted 加入 Eagle，返回 live 条目。

    供爬虫直传 Eagle 使用（app/eagle_media.py）：与 ``_sync_one_entry`` 的新增分支
    使用同一 ``/api/v2/item/add`` 负载与等待逻辑；已 live 时直接返回，不重复添加。
    """
    item_id = str(wanted.get("id") or "").strip()
    if not item_id:
        raise EagleError("add_from_path 需要 wanted 中包含有效 id。")
    folder_id = str((wanted.get("folders") or [""])[0] or "")
    try:
        live = get_live_item(item_id, timeout=min(8.0, max(2.0, float(timeout) / 2.0)))
    except EagleError:
        live = None
    if live is not None and not live.get("isDeleted"):
        return live

    entry = {"id": item_id, "image": str(image_path)}
    add_error: Optional[EagleError] = None
    try:
        eagle_call(
            "POST", "/api/v2/item/add", _add_payload(entry, wanted),
            timeout=timeout, attempts=1,
        )
    except EagleError as exc:
        add_error = exc

    # 无论 add 返回成功还是超时/报错，都短轮询确认 live（Eagle 偶发先落盘后响应）。
    try:
        live = wait_for_live_item(
            item_id, folder_id,
            timeout=wait_timeout if wait_timeout is not None else ADD_WAIT_TIMEOUT,
        )
    except EagleError as exc:
        if add_error is not None:
            raise add_error
        raise exc
    if live is not None and not live.get("isDeleted"):
        return live

    # 可能是同 id 旧条目在回收站：尝试恢复后再确认。
    try:
        _restore_item(item_id, wanted, folder_id)
        live = wait_for_live_item(item_id, folder_id, timeout=ADD_WAIT_TIMEOUT)
        if live is not None and not live.get("isDeleted"):
            return live
    except EagleError:
        pass
    if add_error is not None:
        raise EagleError("Eagle 新增条目失败（%s）：%s" % (item_id, add_error))
    raise EagleError("Eagle 新增条目超时：%s（%s）" % (item_id, wanted.get("name") or ""))


# ---------------------------------------------------------------------------
# 爬虫作品读取 / 期望集合
# ---------------------------------------------------------------------------


def is_crawler_artist(artist: Dict[str, Any]) -> bool:
    """crawler_targets 三个键任一非空 -> 加入爬虫列表。"""
    targets = artist.get("crawler_targets")
    if targets is None:
        return False

    def non_empty(value: Any) -> bool:
        if value is None or value is False:
            return False
        if isinstance(value, str):
            return bool(value.strip()) and value.strip().lower() not in ("none", "null", "false")
        if isinstance(value, dict):
            return any(non_empty(v) for v in value.values())
        if isinstance(value, (list, tuple, set)):
            return any(non_empty(v) for v in value)
        if isinstance(value, (int, float)):
            return value > 0
        return bool(value)

    return non_empty(targets)


def works_file_for(scope: str, works_dir: Optional[Path] = None) -> Path:
    base = Path(works_dir) if works_dir is not None else CRAWLED_WORKS_DIR
    raw = str(scope)
    # 防止 artist id 中含路径分隔符；正常 ASCII id 不改名。
    safe = raw if re.fullmatch(r"[A-Za-z0-9_.@-]+", raw) and raw not in (".", "..") else re.sub(
        r'[\\/:*?"<>|\x00-\x1f]+', "_", raw
    ).strip(" .") or hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]
    return base / f"{safe}.json"


def load_artist_works(scope: str, works_dir: Optional[Path] = None) -> Tuple[List[Dict[str, Any]], Path, bool]:
    """读取完整作品文件；不存在/为空 -> 0 件；损坏给出警告并按 0 件。返回 (works,path,exists)。"""
    path = works_file_for(scope, works_dir)
    if not path.is_file():
        return [], path, False
    try:
        raw = load_json_file(path)
    except (OSError, ValueError) as exc:
        log(f"警告：作品文件解析失败，按 0 件处理：{path}（{exc}）")
        return [], path, True
    works: List[Dict[str, Any]] = []
    if isinstance(raw, list):
        works = [w for w in raw if isinstance(w, dict)]
    elif isinstance(raw, dict):
        container = None
        for key in ("works", "items", "results", "entries", "data"):
            if isinstance(raw.get(key), (list, dict)):
                container = raw.get(key)
                break
        if isinstance(container, list):
            works = [w for w in container if isinstance(w, dict)]
        elif isinstance(container, dict):
            for key, val in container.items():
                if isinstance(val, dict):
                    item = dict(val)
                    if not _work_key(item):
                        item["key"] = str(key)
                    works.append(item)
        elif _work_key(raw) or "image" in raw:
            works = [raw]
    return works, path, True


def build_artist_plans(
    artists: Sequence[Dict[str, Any]],
    limit: Optional[int] = None,
    works_dir: Optional[Path] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    """纯读取：生成所有爬虫画师的期望计划（不受 limit 影响）及被选中的处理子集。

    返回 (all_active_plans, selected_plans, summary)。
    每件作品进入 entries/expected_ids 的方式：
    * 已带 ``eagle_item_id``（爬虫已直接入 Eagle / 已迁移）：视为 Eagle 原生条目，
      entry 标 ``eagle_native=True``，不再要求本地图片，同步时只更新元数据；
    * 其余旧作品：只有 image 指向本地存在文件时才进入 entries/expected_ids。
    """
    active: List[Dict[str, Any]] = []
    seen_scopes: Set[str] = set()
    for artist in artists:
        if not isinstance(artist, dict) or not is_crawler_artist(artist):
            continue
        scope = artist_scope(artist)
        if scope in seen_scopes:
            log(f"警告：重复 artist id，忽略后续记录：{scope}")
            continue
        seen_scopes.add(scope)
        works, path, exists = load_artist_works(scope, works_dir)
        platform = artist_platform(artist)
        category = normalized_category(artist.get("category"))
        entries: List[Dict[str, Any]] = []
        missing: List[Dict[str, Any]] = []
        seen_ids: Set[str] = set()
        duplicates = 0
        for idx, work in enumerate(works):
            key = _work_key(work) or f"idx_{idx}"
            eagle_item_id = str(work.get("eagle_item_id") or "").strip()
            eagle_native = bool(eagle_item_id and re.match(r"^[A-Za-z0-9_-]{1,160}$", eagle_item_id))
            item_id = eagle_item_id if eagle_native else make_item_id(scope, key)
            if item_id in seen_ids:
                duplicates += 1
                continue
            seen_ids.add(item_id)
            if eagle_native:
                entries.append({
                    "id": item_id, "key": key, "work": work, "image": "",
                    "eagle_native": True,
                })
                continue
            image_path = _work_image_path(work)
            if image_path is None:
                raw_image = work.get("image")
                missing.append({"id": item_id, "key": key, "image": _text_of(raw_image)})
                continue
            entries.append({"id": item_id, "key": key, "work": work, "image": image_path})
        plan = {
            "artist": artist,
            "artist_id": scope,
            "name": _artist_name(artist, scope),
            "category": category,
            "platform": platform,
            "entries": entries,
            "missing": missing,
            "missing_count": len(missing),
            "duplicates": duplicates,
            "works_file": str(path),
            "works_file_exists": exists,
            "work_count": len(works),
        }
        active.append(plan)

    selected = active if limit is None else active[: max(0, int(limit))]
    all_expected_ids: Set[str] = set()
    skipped_missing = 0
    for plan in active:
        all_expected_ids.update(entry["id"] for entry in plan["entries"])
        skipped_missing += plan["missing_count"]
    summary = {
        "crawler_artists": len(active),
        "processed_artists": len(selected),
        "expected_items": len(all_expected_ids),
        "expected_ids": all_expected_ids,
        "skipped_missing": skipped_missing,
        "missing": [m for plan in active for m in plan["missing"]],
    }
    return active, selected, summary


def load_curated_artists(curated_file: Optional[Path] = None) -> List[Dict[str, Any]]:
    path = CURATED_FILE if curated_file is None else curated_file
    try:
        raw = load_json_file(path)
    except FileNotFoundError as exc:
        raise EagleError(f"找不到 curated 画师数据：{path}") from exc
    except (OSError, ValueError) as exc:
        raise EagleError(f"读取 curated 画师数据失败：{path}（{exc}）") from exc
    if isinstance(raw, dict):
        artists = raw.get("artists")
        if isinstance(artists, list):
            return [a for a in artists if isinstance(a, dict)]
        if isinstance(raw.get("data"), list):
            return [a for a in raw["data"] if isinstance(a, dict)]
        return []
    if isinstance(raw, list):
        return [a for a in raw if isinstance(a, dict)]
    return []


# ---------------------------------------------------------------------------
# Eagle 文件夹 / 条目枚举（只读）
# ---------------------------------------------------------------------------


def _extract_list(data: Any, *, allow_single_id: bool = False) -> List[Any]:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("data", "items", "results", "list", "folders"):
            val = data.get(key)
            if isinstance(val, list):
                return val
            if isinstance(val, dict) and isinstance(val.get("data"), list):
                return val["data"]
        if allow_single_id and data.get("id"):
            return [data]
    return []


def _extract_items(data: Any) -> List[Dict[str, Any]]:
    out = []
    for item in _extract_list(data, allow_single_id=True):
        if isinstance(item, dict) and item.get("id"):
            out.append(item)
    return out


def _extract_folder_list(data: Any) -> List[Dict[str, Any]]:
    out = []
    for folder in _extract_list(data, allow_single_id=True):
        if isinstance(folder, dict) and folder.get("id"):
            out.append(folder)
    return out


def _extract_entity_id(data: Any) -> str:
    if isinstance(data, dict):
        if data.get("id"):
            return str(data["id"])
        nested = data.get("data")
        if isinstance(nested, dict) and nested.get("id"):
            return str(nested["id"])
        if isinstance(nested, list) and nested and isinstance(nested[0], dict):
            return str(nested[0].get("id") or "")
    if isinstance(data, list) and data and isinstance(data[0], dict):
        return str(data[0].get("id") or "")
    return ""


def _normalize_folder_node(raw: Dict[str, Any], parent_id: Optional[str] = None) -> Dict[str, Any]:
    node = dict(raw)
    fid = str(raw.get("id") or "")
    node["id"] = fid
    node["name"] = clean_text(raw.get("name") or "")
    node["parent"] = raw.get("parent") if raw.get("parent") is not None else parent_id
    children = []
    for child in raw.get("children") or []:
        if isinstance(child, dict) and child.get("id"):
            children.append(_normalize_folder_node(child, fid))
    node["children"] = children
    return node


def list_all_folders(timeout: float = 30.0) -> List[Dict[str, Any]]:
    """GET /api/folder/list：一次返回 Eagle 整库顶层文件夹树（children 嵌套）。"""
    data = eagle_call("GET", "/api/folder/list", timeout=timeout, attempts=3, backoff=0.5)
    return [_normalize_folder_node(f) for f in _extract_folder_list(data)]


def _walk_forest(roots: Sequence[Dict[str, Any]]) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, str]]:
    """整库树索引：id -> node、id -> parent_id（以树结构为准，不信任旧 parent 字段）。"""
    folder_by_id: Dict[str, Dict[str, Any]] = {}
    parent_of: Dict[str, str] = {}

    def walk(node: Dict[str, Any], parent_id: Optional[str]) -> None:
        fid = str(node.get("id") or "")
        if not fid:
            return
        folder_by_id[fid] = node
        if parent_id:
            parent_of[fid] = str(parent_id)
        for child in node.get("children") or []:
            if isinstance(child, dict):
                walk(child, fid)

    for top in roots:
        if isinstance(top, dict):
            walk(top, None)
    return folder_by_id, parent_of


def get_folder(folder_id: str, timeout: float = 30.0) -> Dict[str, Any]:
    """在整库 folder/list 树中按 id 查找文件夹节点（不再调用无效的 v2 folder/get）。"""
    target = str(folder_id or "")
    for top in list_all_folders(timeout=timeout):
        for node in _iter_folders(top):
            if str(node.get("id") or "") == target:
                return node
    raise EagleError(f"Eagle 文件夹树中未找到文件夹 {target}")


def folder_tree(root_id: str) -> Dict[str, Any]:
    """读取指定文件夹的完整子树（整库 folder/list 中定位对应节点）。"""
    return get_folder(root_id)


def list_top_folders(timeout: float = 30.0) -> List[Dict[str, Any]]:
    """列出整库顶层文件夹（真实 GET /api/folder/list，不用 v2 folder/get）。"""
    return list_all_folders(timeout=timeout)


def _find_existing_root(
    root_id: Optional[str],
    roots: Optional[Sequence[Dict[str, Any]]] = None,
) -> Tuple[Optional[str], Optional[Dict[str, Any]], Optional[EagleError]]:
    """只在整库树里按 id 或名称定位「画师收集器」根；不创建任何文件夹。"""
    if roots is None:
        roots = list_top_folders()
    if root_id:
        wanted = str(root_id)
        for top in roots:
            for node in _iter_folders(top):
                if str(node.get("id") or "") == wanted:
                    return wanted, node, None
    target = ROOT_FOLDER_NAME.casefold()
    # 顶层优先，其次任意后代中同名节点。
    for top in roots:
        if clean_text(top.get("name")).casefold() == target:
            return str(top.get("id") or ""), top, None
    for top in roots:
        for node in _iter_folders(top):
            if node is top:
                continue
            if clean_text(node.get("name")).casefold() == target:
                return str(node.get("id") or ""), node, None
    return None, None, None


def locate_root_readonly(root_id: Optional[str]) -> Tuple[Optional[str], Optional[Dict[str, Any]]]:
    """只读定位根（不创建）；Eagle 连接失败会抛 EagleError，找不到返回 (None,None)。"""
    found_id, tree, _ = _find_existing_root(root_id)
    return found_id, tree


def create_folder(
    name: str,
    parent_id: Optional[str] = None,
    description: str = "",
    icon_color: Optional[str] = None,
) -> str:
    payload: Dict[str, Any] = {"name": name}
    if description:
        payload["description"] = description
    if parent_id:
        payload["parent"] = str(parent_id)
    if icon_color:
        payload["iconColor"] = icon_color
    data = eagle_call("POST", "/api/v2/folder/create", payload, timeout=30.0, attempts=3, backoff=0.5)
    new_id = _extract_entity_id(data)
    if not new_id:
        # 创建成功但响应不带 id：刷新父文件夹找同名新子文件夹。
        parent_id_lookup = str(parent_id) if parent_id else ""
        if parent_id_lookup:
            try:
                parent = folder_tree(parent_id_lookup)
                for child in parent.get("children") or []:
                    if clean_text(child.get("name")) == clean_text(name):
                        new_id = str(child["id"])
                        break
            except EagleError:
                pass
    if not new_id:
        raise EagleError(f"Eagle folder/create 成功但无法确定新文件夹 id：{name}")
    return new_id


def locate_or_create_root(
    root_id: Optional[str] = None,
    dry_run: bool = False,
    create_if_missing: bool = True,
    roots: Optional[Sequence[Dict[str, Any]]] = None,
) -> Tuple[str, Dict[str, Any]]:
    """定位根文件夹；真实运行且缺失时创建。dry-run 绝不创建（返回虚拟占位节点）。"""
    root_id = root_id or DEFAULT_ROOT_ID
    found_id, tree, _ = _find_existing_root(root_id, roots=roots)
    if found_id and tree is not None:
        return found_id, tree
    if not create_if_missing:
        return "", {"id": "", "name": ROOT_FOLDER_NAME, "children": [], "parent": None, "virtual": True}
    if dry_run:
        virtual_id = "<new-root>"
        return virtual_id, {
            "id": virtual_id, "name": ROOT_FOLDER_NAME, "children": [], "parent": None, "virtual": True,
        }
    new_id = create_folder(ROOT_FOLDER_NAME, parent_id=None, description=ROOT_DESCRIPTION, icon_color="blue")
    node = {
        "id": new_id, "name": ROOT_FOLDER_NAME, "children": [], "parent": None,
        "description": ROOT_DESCRIPTION, "iconColor": "blue",
    }
    return new_id, node


def list_folder_items(
    folder_id: str,
    fields: Optional[Sequence[str]] = None,
    page_size: int = PAGE_SIZE,
    timeout: float = 30.0,
) -> List[Dict[str, Any]]:
    """取全某文件夹所有 live 条目：offset/limit 分页；API 封顶 limit 时也能继续。"""
    fields_list = list(fields or ITEM_FIELDS)
    page_size = max(1, min(int(page_size), PAGE_SIZE))
    offset = 0
    out: List[Dict[str, Any]] = []
    seen_ids: Set[str] = set()
    max_pages = 2000
    for _ in range(max_pages):
        data = eagle_call(
            "POST",
            "/api/v2/item/get",
            {
                "folders": [str(folder_id)],
                "fields": fields_list,
                "limit": page_size,
                "offset": offset,
            },
            timeout=timeout,
            attempts=2,
            backoff=0.5,
        )
        batch = _extract_items(data)
        if not batch:
            break
        new_items = []
        for item in batch:
            iid = str(item.get("id") or "")
            if not iid or iid in seen_ids:
                continue
            if item.get("isDeleted"):
                continue
            seen_ids.add(iid)
            new_items.append(item)
        if not new_items:
            # offset 未生效/重复返回：停止，避免死循环。
            break
        out.extend(new_items)
        offset += len(batch)
    else:
        raise EagleError(f"文件夹 {folder_id} 条目分页超过 {max_pages} 页，已中止")
    return out


def _iter_folders(node: Dict[str, Any]) -> Iterable[Dict[str, Any]]:
    yield node
    for child in node.get("children") or []:
        if isinstance(child, dict):
            yield from _iter_folders(child)


def enumerate_root_items(root_id: str, tree: Optional[Dict[str, Any]] = None) -> Dict[str, Dict[str, Any]]:
    """枚举根及其所有后代文件夹的条目（去重）。任何文件夹查询失败会抛 EagleError。"""
    if not str(root_id or "").strip() and tree is None:
        return {}
    if tree is None:
        tree = folder_tree(root_id)
    if not isinstance(tree, dict) or tree.get("virtual") or tree.get("no_root") or not tree.get("id"):
        return {}
    items: Dict[str, Dict[str, Any]] = {}
    for folder in _iter_folders(tree):
        fid = str(folder.get("id") or "")
        if not fid or folder.get("virtual"):
            continue
        try:
            folder_items = list_folder_items(fid)
        except EagleError as exc:
            fname = folder.get("name") or fid
            raise EagleError(f"枚举文件夹 {fname}（{fid}）条目失败：{exc}") from exc
        for item in folder_items:
            iid = str(item.get("id") or "")
            if not iid:
                continue
            if iid in items:
                # 同一条目多文件夹：合并 folders 以防外部分类保护被漏判。
                existing = items[iid]
                merged = list(existing.get("folders") or [])
                for f in item.get("folders") or []:
                    if f not in merged:
                        merged.append(f)
                existing["folders"] = merged
            else:
                items[iid] = item
    return items


def get_items_by_ids(ids: Sequence[str], timeout: float = 30.0) -> Dict[str, Dict[str, Any]]:
    """按 id 批量查询 live 条目（可发现根外/被移动的期望条目）。

    Eagle 的 `/api/v2/item/get` 对 `ids` 数组查询存在兼容问题：某些较长 id
    （如 `full_9304c1b2_...`）在数组里查不到，但用单个 `id` 查询可以正常返回。
    因此批量查询后对缺失 id 逐个用 `{"id": iid}` 兜底，避免把实际存在的条目
    误判为缺失而反复恢复/报失败。
    """
    result: Dict[str, Dict[str, Any]] = {}
    ids_list = [str(i) for i in ids]
    for start in range(0, len(ids_list), 100):
        chunk = ids_list[start:start + 100]
        data = eagle_call(
            "POST",
            "/api/v2/item/get",
            {"ids": chunk, "fields": ITEM_FIELDS, "limit": min(1000, len(chunk))},
            timeout=timeout,
            attempts=3,
            backoff=0.5,
        )
        for item in _extract_items(data):
            if item.get("isDeleted"):
                continue
            iid = str(item.get("id") or "")
            if iid and iid in chunk:
                result[iid] = item
    missing = [i for i in ids_list if i not in result]
    for iid in missing:
        try:
            data = eagle_call(
                "POST",
                "/api/v2/item/get",
                {"id": iid, "fields": ITEM_FIELDS},
                timeout=min(float(timeout), 12.0),
                attempts=2,
                backoff=0.4,
            )
        except EagleError:
            continue
        for item in _extract_items(data):
            if item.get("isDeleted"):
                continue
            if str(item.get("id") or "") == iid:
                result[iid] = item
                break
    return result


# ---------------------------------------------------------------------------
# 文件夹确保（复用已有，按需创建）
# ---------------------------------------------------------------------------


def _find_category_node(root: Dict[str, Any], category: str) -> Optional[Dict[str, Any]]:
    target = category.casefold()
    for child in root.get("children") or []:
        if isinstance(child, dict) and clean_text(child.get("name")).casefold() == target:
            return child
    return None


def _ensure_category(
    root: Dict[str, Any],
    category: str,
    dry_run: bool,
    parent_of: Dict[str, str],
    root_child_ids: Set[str],
) -> Dict[str, Any]:
    node = _find_category_node(root, category)
    if node is not None:
        return node
    name = category
    desc = CATEGORY_DESCRIPTIONS.get(category, f"画师收集器 · {category}")
    icon = CATEGORY_ICON_COLORS.get(category, "blue")
    if dry_run:
        virtual_id = f"<new-category:{category}>"
        node = {"id": virtual_id, "name": name, "children": [], "parent": root["id"], "virtual": True}
    else:
        new_id = create_folder(name, parent_id=root["id"], description=desc, icon_color=icon)
        node = {"id": new_id, "name": name, "children": [], "parent": root["id"]}
        parent_of[new_id] = str(root["id"])
        root_child_ids.add(new_id)
    root.setdefault("children", []).append(node)
    return node


def _ensure_artist_folder(
    plan: Dict[str, Any],
    root: Dict[str, Any],
    folder_by_id: Dict[str, Dict[str, Any]],
    parent_of: Dict[str, str],
    root_child_ids: Set[str],
    prev_folders: Dict[str, Dict[str, Any]],
    dry_run: bool,
    all_folder_by_id: Optional[Dict[str, Dict[str, Any]]] = None,
    root_subtree_ids: Optional[Set[str]] = None,
) -> Tuple[Dict[str, Any], str]:
    """确保本画师文件夹存在；返回 (folder_node, category_actual_name)。

    优先级：
    1) artist.eagle_folder_id 在整库存在且位于 App 根子树之外（或没有根）→ 直接作为
       外部绑定复用，不移动/不改名称描述图标，node 临时标记 _external=True；
       state 外部绑定（prev_folders）在没有有效 artist.eagle_folder_id 时兜底。
    2) 否则进入 App 根（必要时创建根/分类）：已在根子树内的旧绑定/旧 state 映射沿用
       并移动到目标分类下（旧行为）；分类下同名复用；仍无则新建。
    """
    cat_name = plan["category"]
    scope = plan["artist_id"]
    artist = plan["artist"]
    root_id = str(root.get("id") or "")
    root_is_real = bool(root_id) and not root.get("virtual") and not root.get("no_root")
    full_index = all_folder_by_id if all_folder_by_id is not None else folder_by_id
    subtree_ids: Set[str] = set(root_subtree_ids) if root_subtree_ids is not None else set(folder_by_id.keys())
    if root_is_real:
        subtree_ids.add(root_id)

    bound_id = str(artist.get("eagle_folder_id") or "").strip()
    prev_entry = prev_folders.get(scope) or {}
    prev_id = str(prev_entry.get("id") or "").strip()

    def external_candidate(cid: str) -> Optional[Dict[str, Any]]:
        """整库中存在、且不属于 App 根子树（也不是根/顶层分类）的已有文件夹。"""
        if not cid:
            return None
        node = full_index.get(cid)
        if node is None:
            return None
        if root_is_real and (cid == root_id or cid in subtree_ids or cid in root_child_ids):
            return None
        return node

    # 1) 绑定文件夹在整库有效：根外 → 外部复用；根内 → 走下面的受管逻辑（移动/复用）。
    bound_is_protected_root_node = bool(
        root_is_real and bound_id and (bound_id == root_id or bound_id in root_child_ids)
    )
    bound_exists = bool(bound_id) and bound_id in full_index

    external = external_candidate(bound_id)
    if external is not None:
        external["_external"] = True
        external["_in_root"] = False
        return external, cat_name

    # 没有有效的 artist.eagle_folder_id 时，尝试 state 标记的外部绑定兜底。
    if prev_id and prev_id != bound_id and (not bound_exists or bound_is_protected_root_node):
        external = external_candidate(prev_id)
        if external is not None:
            external["_external"] = True
            external["_in_root"] = False
            return external, cat_name

    # 2) App 根/分类下的受管文件夹。
    category_node = _ensure_category(root, cat_name, dry_run, parent_of, root_child_ids)
    category_id = str(category_node["id"])

    def move_under_category(node: Dict[str, Any]) -> Dict[str, Any]:
        fid = str(node["id"])
        old_parent = parent_of.get(fid)
        if old_parent == category_id:
            return node
        if dry_run:
            # 只规划：不改真实树；state 仍按目标分类展示。
            return node
        try:
            eagle_call(
                "POST", "/api/v2/folder/update", {"id": fid, "parent": category_id},
                timeout=20.0, attempts=3, backoff=0.5,
            )
        except EagleError as exc:
            raise EagleError(f"移动已有画师文件夹 {node.get('name')}（{fid}）到分类 {cat_name} 失败：{exc}") from exc
        if old_parent:
            old_node = folder_by_id.get(old_parent)
            if old_node is not None:
                old_node["children"] = [c for c in (old_node.get("children") or []) if str(c.get("id")) != fid]
        category_node.setdefault("children", []).append(node)
        node["parent"] = category_id
        parent_of[fid] = category_id
        return node

    # 2a) 已有 eagle_folder_id / 旧 state 记录：只要在根子树内、且不是根/顶层分类，就复用。
    candidate_ids: List[str] = []
    for raw in (bound_id, prev_id):
        cid = str(raw or "").strip()
        if cid and cid not in candidate_ids:
            candidate_ids.append(cid)
    for cid in candidate_ids:
        if cid == root_id or cid in root_child_ids:
            continue
        # 外部文件夹绝不进入受管移动逻辑；只认根子树内的节点。
        if root_is_real and cid not in subtree_ids:
            continue
        node = folder_by_id.get(cid)
        if node is not None:
            return move_under_category(node), clean_text(category_node.get("name")) or cat_name

    # 2b) 分类下按名称匹配（旧 state 无 id 时兜底）。
    wanted_names: Set[str] = set()
    for raw_name in (artist.get("name"), plan.get("name")):
        cleaned = clean_text(raw_name)
        if cleaned:
            wanted_names.add(cleaned.casefold())
            wanted_names.add(safe_folder_name(cleaned, fallback=scope).casefold())
    prev = prev_folders.get(scope) or {}
    prev_leaf = clean_text(prev.get("name"))
    if "/" in prev_leaf:
        prev_leaf = prev_leaf.rsplit("/", 1)[-1]
    if prev_leaf:
        wanted_names.add(prev_leaf.casefold())
    for child in category_node.get("children") or []:
        if isinstance(child, dict) and clean_text(child.get("name")).casefold() in wanted_names:
            return move_under_category(child), clean_text(category_node.get("name")) or cat_name

    # 2c) 新建画师文件夹。
    folder_name = safe_folder_name(artist.get("name") or plan.get("name"), fallback=scope)
    if dry_run:
        virtual_id = f"<new-folder:{scope}>"
        node = {
            "id": virtual_id, "name": folder_name, "children": [], "parent": category_id, "virtual": True,
        }
        category_node.setdefault("children", []).append(node)
        folder_by_id[virtual_id] = node
        return node, clean_text(category_node.get("name")) or cat_name
    new_id = create_folder(
        folder_name, parent_id=category_id, description=folder_description(artist, cat_name),
        icon_color=CATEGORY_ICON_COLORS.get(cat_name, "blue"),
    )
    node = {"id": new_id, "name": folder_name, "children": [], "parent": category_id}
    folder_by_id[new_id] = node
    parent_of[new_id] = category_id
    category_node.setdefault("children", []).append(node)
    return node, clean_text(category_node.get("name")) or cat_name


def _collect_folder_index(
    root: Dict[str, Any],
    all_folders: Optional[Sequence[Dict[str, Any]]] = None,
) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, str], Set[str], Set[str]]:
    """整库文件夹索引 + App 根子树信息。

    返回 (folder_by_id, parent_of, root_child_ids, root_subtree_ids)：
    folder_by_id/parent_of 覆盖整库（用于外部绑定复用）；root_child_ids 与
    root_subtree_ids 只含 App 根直接子文件夹 / 根及其全部后代（用于清理许可集）。
    root 为 dry-run 虚拟节点或无根占位时不产生任何 root_subtree 项。
    """
    folder_by_id: Dict[str, Dict[str, Any]] = {}
    parent_of: Dict[str, str] = {}
    root_child_ids: Set[str] = set()
    root_id = str(root.get("id") or "")
    root_subtree_ids: Set[str] = set()
    root_is_real = bool(root_id) and not root.get("virtual") and not root.get("no_root")
    if all_folders is not None:
        folder_by_id, parent_of = _walk_forest(all_folders)

    def walk_root(node: Dict[str, Any], parent: Optional[str]) -> None:
        fid = str(node.get("id") or "")
        if not fid or node.get("virtual") or node.get("no_root"):
            return
        # 用根子树的新鲜节点覆盖整库索引中同一 id，保留其它整库节点（外部绑定）。
        folder_by_id[fid] = node
        if parent is not None:
            parent_of[fid] = parent
        else:
            parent_of.pop(fid, None)
        if root_is_real:
            root_subtree_ids.add(fid)
            if parent == root_id and fid != root_id:
                root_child_ids.add(fid)
        for child in node.get("children") or []:
            if isinstance(child, dict):
                walk_root(child, fid)

    if isinstance(root, dict):
        walk_root(root, None)
    return folder_by_id, parent_of, root_child_ids, root_subtree_ids


def _folder_path(
    folder_id: str,
    folder_by_id: Dict[str, Dict[str, Any]],
    parent_of: Dict[str, str],
) -> str:
    """由 parent_of 拼出整库路径（顶级 → … → 本文件夹，用 / 连接）；防环。"""
    parts: List[str] = []
    seen: Set[str] = set()
    current = str(folder_id or "")
    while current and current not in seen:
        seen.add(current)
        node = folder_by_id.get(current)
        if node is None:
            break
        parts.append(clean_text(node.get("name")) or current)
        current = str(parent_of.get(current) or "")
    parts.reverse()
    return "/".join(parts)


# ---------------------------------------------------------------------------
# 新增 / 恢复 / 回收
# ---------------------------------------------------------------------------


def _add_payload(entry: Dict[str, Any], wanted: Dict[str, Any]) -> Dict[str, Any]:
    payload = {
        "id": entry["id"],
        "path": str(entry["image"]),
        "name": wanted["name"],
        "tags": list(wanted.get("tags") or []),
        "folders": list(wanted.get("folders") or []),
        "annotation": wanted.get("annotation") or "",
    }
    if wanted.get("website"):
        payload["website"] = wanted["website"]
    return payload


def _restore_item(item_id: str, wanted: Dict[str, Any], folder_id: str, timeout: float = 20.0) -> Any:
    payload = _update_payload(item_id, wanted, folder_id, restore=True)
    return eagle_call("POST", "/api/v2/item/update", payload, timeout=timeout, attempts=3, backoff=0.5)


def _trash_item_once(item_id: str) -> None:
    eagle_call(
        "POST", "/api/v2/item/update", {"id": str(item_id), "isDeleted": True},
        timeout=20.0, attempts=3, backoff=0.5,
    )


def _extract_clean_prefix_count(ids: Iterable[str], prefix: str = PREVIEW_ID_PREFIX) -> int:
    return sum(1 for i in ids if str(i).startswith(prefix))


# ---------------------------------------------------------------------------
# 主同步流程
# ---------------------------------------------------------------------------


def _now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _base_state(prev: Dict[str, Any], root_name: str, root_id: str, library: str) -> Dict[str, Any]:
    state = copy.deepcopy(prev) if isinstance(prev, dict) else {}
    state["root_folder"] = root_name or ROOT_FOLDER_NAME
    # 无根 / 全部外部绑定时不保留已失效的旧 root id；dry-run 的虚拟 root id 不写入。
    state["root_folder_id"] = root_id if root_id and not str(root_id).startswith("<") else ""
    state["library"] = library or (prev.get("library") if isinstance(prev.get("library"), str) else "")
    state["folders"] = []
    state["items_imported"] = 0
    state["last_sync"] = _now_text()
    state["status"] = "ok"
    state["message"] = ""
    return state


def _error_state(prev: Dict[str, Any], exc: Exception) -> Dict[str, Any]:
    state = copy.deepcopy(prev) if isinstance(prev, dict) else {}
    state.setdefault("root_folder", ROOT_FOLDER_NAME)
    state.setdefault("root_folder_id", DEFAULT_ROOT_ID)
    state.setdefault("library", "")
    if not isinstance(state.get("folders"), list):
        state["folders"] = []
    try:
        state["items_imported"] = int(state.get("items_imported") or 0)
    except (TypeError, ValueError):
        state["items_imported"] = 0
    state["last_sync"] = _now_text()
    state["status"] = "error"
    state["message"] = f"Eagle 同步失败：{exc}"
    state["failed"] = max(1, int(state.get("failed") or 0) if isinstance(state.get("failed"), (int, float)) else 1)
    state["failures"] = [{"id": "", "action": "sync", "error": str(exc)}]
    return state


def _plan_cleanup(
    root_items: Dict[str, Dict[str, Any]],
    expected_ids: Set[str],
    allowed_folder_ids: Set[str],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """初始枚举 -> (计划回收条目, 受保护不回收条目)。"""
    to_trash: List[Dict[str, Any]] = []
    protected: List[Dict[str, Any]] = []
    for iid, item in root_items.items():
        if iid in expected_ids:
            continue
        folders = [str(f) for f in (item.get("folders") or [])]
        if any(f not in allowed_folder_ids for f in folders):
            protected.append(item)
        else:
            to_trash.append(item)
    to_trash.sort(key=lambda x: str(x.get("id") or ""))
    protected.sort(key=lambda x: str(x.get("id") or ""))
    return to_trash, protected


def _load_crawler_protect_ids() -> Set[str]:
    """读取爬虫入库保护名单（data/eagle_crawler_protect.json，带 TTL）。

    爬虫上传 Eagle 期间/失败回滚前后，同步任务可能并发运行；保护名单内的条目
    暂不当作「根内多余条目」回收，避免把尚未保存作品的条目移入回收站。
    """
    path = STATE_FILE.parent / "eagle_crawler_protect.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return set()
    if not isinstance(payload, dict):
        return set()
    try:
        until = float(payload.get("until") or 0)
    except (TypeError, ValueError):
        until = 0.0
    if until and time.time() > until:
        return set()
    ids = payload.get("ids")
    if not isinstance(ids, list):
        return set()
    return {str(i).strip() for i in ids if str(i).strip()}


def _summarize_planned_counts(state: Dict[str, Any]) -> str:
    keys = (
        "items_imported", "added", "restored", "existing", "updated", "trashed",
        "preview_removed", "skipped_missing", "failed", "protected", "extra_remaining",
    )
    return "，".join(f"{k}={state.get(k, 0)}" for k in keys)


def _sync_one_entry(
    plan: Dict[str, Any],
    entry: Dict[str, Any],
    folder_id: str,
    live: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """在 worker 线程内调和单个期望条目；只读入口快照，不修改全局计数。

    返回增量的 added/restored/existing/updated、可读日志行与 failures，
    由主线程汇总；单条异常不抛出到线程池外，保证其它条目继续。
    """
    item_id = str(entry["id"])
    scope = str(plan["artist_id"])
    wanted = build_item(
        plan["artist"], entry["work"], folder_id, item_id=item_id,
        scope=scope, category=plan["category"],
    )
    out: Dict[str, Any] = {
        "id": item_id, "name": wanted["name"], "added": 0, "restored": 0,
        "existing": 0, "updated": 0, "failures": [], "logs": [],
    }
    name = wanted["name"]
    if entry.get("eagle_native") and live is None:
        # Eagle 原生条目（本地不再保存图片）被手动删除/回收站中：不能重新下载本地图，
        # 记为失败让上层 per-item failure 计数，清理保护仍由 expected_ids 覆盖。
        error_text = "Eagle 原生条目不存在或已被删除（缺少本地图片，无法自动重建）"
        out["failures"].append({"id": item_id, "action": "eagle_native_missing", "error": error_text})
        out["logs"].append(f"  ! Eagle 原生条目缺失：{item_id}：{error_text}")
        return out

    if live is not None:
        # 已有条目：先统计 existing，再仅在字段有差异时发一次 update。
        out["existing"] = 1
        changes = item_metadata_diff(live, wanted, folder_id)
        if changes:
            try:
                update_item_metadata(item_id, wanted, folder_id)
                out["updated"] = 1
                out["logs"].append(f"  ~ 更新 {','.join(changes)}：{name}（{item_id}）")
            except EagleError as exc:
                out["failures"].append({"id": item_id, "action": "update", "error": str(exc)})
                out["logs"].append(f"  ! 更新失败：{item_id}：{exc}")
        return out

    # 新增；add 后等待 live；失败时尝试用 item/update isDeleted:false 恢复同 id 回收站条目。
    add_error: Optional[EagleError] = None
    wait_error: Optional[EagleError] = None
    live = None
    used_restore = False
    try:
        eagle_call(
            "POST", "/api/v2/item/add", _add_payload(entry, wanted),
            timeout=60.0, attempts=1,
        )
    except EagleError as exc:
        add_error = exc

    if add_error is None:
        try:
            live = wait_for_live_item(item_id, folder_id, timeout=ADD_WAIT_TIMEOUT)
        except EagleError as exc:
            wait_error = exc
            live = None
    else:
        # 可能已 live（如上一轮恢复/并发同名 id），先短查；不存在再恢复。
        try:
            live = wait_for_live_item(item_id, folder_id, timeout=ADD_DUPLICATE_CHECK_TIMEOUT)
        except EagleError:
            live = None

    if live is None:
        # 可能是之前被回收的旧 full 条目（或被手动移入回收站）：恢复同 id。
        try:
            _restore_item(item_id, wanted, folder_id)
        except EagleError as restore_exc:
            errors = []
            if add_error is not None:
                errors.append(f"item/add 失败：{add_error}")
            if wait_error is not None:
                errors.append(f"等待新增条目失败：{wait_error}")
            errors.append(f"尝试从回收站恢复失败：{restore_exc}")
            message = "；".join(errors)
            out["failures"].append({"id": item_id, "action": "add", "error": message})
            out["logs"].append(f"  ! 新增失败：{item_id}：{message}")
            return out
        used_restore = True
        try:
            live = wait_for_live_item(item_id, folder_id, timeout=RESTORE_WAIT_TIMEOUT)
        except EagleError as exc:
            out["failures"].append({
                "id": item_id, "action": "add",
                "error": f"恢复请求已发送但等待条目失败：{exc}",
            })
            out["logs"].append(f"  ! 恢复后等待失败：{item_id}：{exc}")
            return out
        if live is None:
            errors = []
            if add_error is not None:
                errors.append(f"item/add 失败：{add_error}")
            if wait_error is not None:
                errors.append(f"等待新增条目失败：{wait_error}")
            errors.append("已尝试从回收站恢复但条目仍不可见")
            message = "；".join(errors)
            out["failures"].append({"id": item_id, "action": "add", "error": message})
            out["logs"].append(f"  ! 新增失败：{item_id}：{message}")
            return out

    # 新增/恢复后如果 API 没有完整应用元数据（常见于 add 仅返回 id），补齐差异。
    if live is not None and item_metadata_dirty(live, wanted, folder_id):
        try:
            update_item_metadata(item_id, wanted, folder_id)
            out["updated"] = 1
        except EagleError as exc:
            out["failures"].append({
                "id": item_id, "action": "add",
                "error": f"条目已出现但补齐元数据/归属失败：{exc}",
            })
            out["logs"].append(f"  ! 新增后补齐失败：{item_id}：{exc}")
            return out

    if used_restore:
        out["restored"] = 1
        out["logs"].append(f"  ↺ 从回收站恢复：{name}（{item_id}）")
    elif add_error is not None:
        # add 报错但条目短查已 live：按已有条目处理（上方已补齐差异）。
        out["existing"] = 1
        out["logs"].append(f"  = add 报错但条目已存在，按已有处理：{item_id}（{add_error}）")
    else:
        out["added"] = 1
        out["logs"].append(f"  + 新增：{name}（{item_id}）")
    return out


def _sync_impl(
    prev_state: Dict[str, Any],
    dry_run: bool,
    limit: Optional[int],
    workers: Optional[int] = None,
) -> Dict[str, Any]:
    curated = load_curated_artists()
    all_plans, selected_plans, summary = build_artist_plans(curated, limit=limit)
    expected_ids: Set[str] = set(summary["expected_ids"])
    skipped_missing = int(summary["skipped_missing"])
    all_active_count = len(all_plans)
    selected_scopes = {p["artist_id"] for p in selected_plans}

    prev_root_id = str(prev_state.get("root_folder_id") or DEFAULT_ROOT_ID)
    prev_folders = {
        str(f.get("artist_id")): f
        for f in (prev_state.get("folders") or [])
        if isinstance(f, dict) and str(f.get("artist_id") or "").strip()
    }
    library = read_library_path(prev_state)

    # 整库树一次读取：根定位、外部绑定复用、清理许可集都以它为准。
    all_folders = list_all_folders()
    all_by_id, _all_parent_of = _walk_forest(all_folders)
    found_root_id, found_root_tree, _ = _find_existing_root(prev_root_id, roots=all_folders)
    found_root_subtree: Set[str] = set()
    found_root_child_ids: Set[str] = set()
    if found_root_tree is not None:
        for node in _iter_folders(found_root_tree):
            fid = str(node.get("id") or "")
            if not fid:
                continue
            found_root_subtree.add(fid)
            if str(node.get("parent") or "") == str(found_root_id) and fid != str(found_root_id):
                found_root_child_ids.add(fid)

    def root_owned_id(raw: Any) -> bool:
        """是否为「画师收集器」根自身、顶层分类或根子树内受管节点。"""
        cid = str(raw or "").strip()
        if not cid or not found_root_id:
            return False
        return cid == str(found_root_id) or cid in found_root_subtree or cid in found_root_child_ids

    def external_binding_id(plan: Dict[str, Any]) -> str:
        """绑定到 App 根子树之外、整库真实存在的文件夹（外部复用），否则返回空串。"""
        bound_raw = str(plan["artist"].get("eagle_folder_id") or "").strip()
        if bound_raw and bound_raw in all_by_id and not root_owned_id(bound_raw):
            return bound_raw
        # state 外部绑定兜底：仅当 artist.eagle_folder_id 缺失/无效/指向根自身节点。
        if not bound_raw or bound_raw not in all_by_id or root_owned_id(bound_raw):
            prev = prev_folders.get(plan["artist_id"]) or {}
            prev_id = str(prev.get("id") or "").strip()
            if prev_id and prev_id in all_by_id and not root_owned_id(prev_id):
                return prev_id
        return ""

    external_ids = {p["artist_id"]: external_binding_id(p) for p in all_plans}
    all_external = bool(all_plans) and all(external_ids.get(p["artist_id"]) for p in all_plans)
    need_create_root = found_root_tree is None and bool(all_plans) and not all_external

    if found_root_tree is not None:
        root_id, root_tree = str(found_root_id), found_root_tree
    elif need_create_root:
        root_id, root_tree = locate_or_create_root(
            prev_root_id, dry_run=dry_run, create_if_missing=True, roots=all_folders,
        )
    else:
        # 无根且所有画师都已外部绑定（或没有爬虫画师）：保持无根，不创建「画师收集器」。
        root_id = ""
        root_tree = {"id": "", "name": ROOT_FOLDER_NAME, "children": [], "parent": None, "no_root": True}
    if root_tree is None:
        root_tree = {"id": "", "name": ROOT_FOLDER_NAME, "children": [], "parent": None, "no_root": True}
    root_real = bool(root_tree.get("id")) and not root_tree.get("virtual") and not root_tree.get("no_root")
    root_id = str(root_tree.get("id") or "")
    root_name = clean_text(root_tree.get("name")) or ROOT_FOLDER_NAME

    initial_folder_by_id, initial_parent_of, initial_root_child_ids, initial_root_subtree_ids = _collect_folder_index(
        root_tree, all_folders,
    )
    # 清理只允许作用于 App 根子树（根 + 后代）；外部文件夹/根外节点永不在许可集。
    allowed_folder_ids: Set[str] = set(initial_root_subtree_ids)
    if root_real:
        allowed_folder_ids.add(root_id)
    root_items = enumerate_root_items(root_id, root_tree) if root_real else {}

    # 期望条目中已 live 的（可能位于根外/被移动，也照常复用并拉回画师文件夹）。
    existing_by_id = get_items_by_ids(sorted(expected_ids)) if expected_ids else {}

    # 内容级去重：同一画师（或跨画师）可能有多个作品 ID 指向完全相同的图片字节
    # （例如 Pixiv 重复投稿）。Eagle 会按文件内容判重并弹出「重复添加提示」，
    # 导致同步无限重试/失败。这里用 SHA-256 识别：若同内容已有 live 条目或本轮
    # 已安排入库，则跳过多余条目，不把它计入期望/失败。
    content_hash_cache: Dict[str, str] = {}

    def _entry_content_hash(entry: Dict[str, Any]) -> str:
        iid = str(entry.get("id") or "")
        if iid in content_hash_cache:
            return content_hash_cache[iid]
        path = str(entry.get("image") or "")
        digest = ""
        if path and os.path.isfile(path):
            try:
                h = hashlib.sha256()
                with open(path, "rb") as fh:
                    for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                        h.update(chunk)
                digest = h.hexdigest()
            except OSError:
                digest = ""
        content_hash_cache[iid] = digest
        return digest

    content_live: Dict[str, str] = {}
    for plan in selected_plans:
        for entry in plan["entries"]:
            iid = str(entry["id"])
            if iid not in existing_by_id:
                continue
            digest = _entry_content_hash(entry)
            if digest:
                content_live.setdefault(digest, iid)
    content_pending: Dict[str, str] = {}
    duplicate_skip: Dict[str, str] = {}
    for plan in selected_plans:
        for entry in plan["entries"]:
            iid = str(entry["id"])
            if iid in existing_by_id or entry.get("eagle_native"):
                continue
            digest = _entry_content_hash(entry)
            if not digest:
                continue
            if digest in content_live:
                duplicate_skip[iid] = content_live[digest]
            elif digest in content_pending:
                duplicate_skip[iid] = content_pending[digest]
            else:
                content_pending[digest] = iid
    if duplicate_skip:
        for plan in selected_plans:
            before = len(plan["entries"])
            plan["entries"] = [e for e in plan["entries"] if str(e.get("id") or "") not in duplicate_skip]
            plan["content_duplicates"] = before - len(plan["entries"])
        expected_ids.difference_update(duplicate_skip.keys())
        log(
            f"内容去重：{len(duplicate_skip)} 件与已有/本轮已采集条目内容完全相同（SHA-256），跳过重复入库。"
        )
        for dup_id, owner_id in list(duplicate_skip.items())[:5]:
            log(f"  = 跳过重复内容：{dup_id}（同 {owner_id}）")

    to_trash, protected = _plan_cleanup(root_items, expected_ids, allowed_folder_ids)
    protect_ids = _load_crawler_protect_ids() - expected_ids
    if protect_ids and to_trash:
        keep: List[Dict[str, Any]] = []
        remain: List[Dict[str, Any]] = []
        for item in to_trash:
            if str(item.get("id") or "") in protect_ids:
                keep.append(item)
            else:
                remain.append(item)
        if keep:
            protected.extend(keep)
            to_trash = remain
            log(f"爬虫保护：暂缓回收 {len(keep)} 件刚由爬虫入库的条目（等待作品保存或回滚）。")
    preview_planned = _extract_clean_prefix_count(str(i.get("id")) for i in to_trash)

    base = _base_state(prev_state, root_name, root_id, library)
    failures: List[Dict[str, Any]] = []
    folder_states: List[Dict[str, Any]] = []

    # 计数器。
    added = 0
    restored = 0
    existing_count = 0
    updated = 0
    skipped_duplicates = sum(int(p.get("duplicates") or 0) for p in all_plans) + len(duplicate_skip)
    processed_artists = 0

    prev_folders: Dict[str, Dict[str, Any]] = {}
    for entry in prev_state.get("folders") or []:
        if isinstance(entry, dict) and entry.get("artist_id"):
            prev_folders[str(entry["artist_id"])] = entry

    folder_by_id = initial_folder_by_id
    parent_of = initial_parent_of
    root_child_ids = initial_root_child_ids

    dry_add_samples: List[Dict[str, Any]] = []
    dry_update_samples: List[Dict[str, Any]] = []
    dry_trash_samples: List[Dict[str, Any]] = []

    if dry_run:
        if root_real:
            log(f"根文件夹：{root_name}（{root_id}）；素材库：{library or '(沿用旧值/未知)'}")
        elif root_tree.get("no_root"):
            log(f"根文件夹：无（不创建「{root_name}」，全部画师使用外部关联文件夹）；素材库：{library or '(沿用旧值/未知)'}")
        else:
            log(f"根文件夹：{root_name}（dry-run 规划创建）；素材库：{library or '(沿用旧值/未知)'}")
        log(
            f"curated 画师 {len(curated)} 位；爬虫画师 {all_active_count} 位；"
            f"本次处理 {len(selected_plans)} 位；期望条目 {len(expected_ids)} 件；"
            f"缺失图片跳过 {skipped_missing} 件。"
        )
        log(f"Eagle 根内现有 {len(root_items)} 件；计划回收 {len(to_trash)} 件（旧预览 {preview_planned} 件）；受保护 {len(protected)} 件。")

    # 确保所需画师文件夹（只为 selected / 真实运行才创建）。
    assignments: Dict[str, Dict[str, Any]] = {}
    for plan in selected_plans:
        scope = plan["artist_id"]
        try:
            node, cat_actual = _ensure_artist_folder(
                plan, root_tree, folder_by_id, parent_of, root_child_ids, prev_folders, dry_run,
                all_folder_by_id=folder_by_id,
                root_subtree_ids=initial_root_subtree_ids,
            )
            is_external = bool(node.get("_external"))
            node_id = str(node.get("id") or "")
            if is_external:
                # 外部已有文件夹：以整库路径作为 state.name/path；不改 Eagle 位置/名称/描述/图标。
                folder_display = _folder_path(node_id, folder_by_id, parent_of) or clean_text(node.get("name")) or node_id
            else:
                folder_display = f"{cat_actual}/{node.get('name')}"
            assignments[scope] = {"node": node, "category_actual": cat_actual}
            folder_states.append({
                "id": node_id,
                "name": folder_display,
                "count": len(plan["entries"]),
                "artist_id": scope,
                "category": cat_actual,
                "external": is_external,
                "in_root": False if is_external else True,
            })
            if is_external:
                folder_states[-1]["path"] = folder_display
            plan["category_actual"] = cat_actual
            processed_artists += 1
        except EagleError as exc:
            log(f"文件夹确保失败：{scope}（{plan.get('name')}）：{exc}")
            failures.append({"id": "", "artist_id": scope, "action": "folder", "error": str(exc)})

    # 逐画师处理期望条目。
    if dry_run:
        for plan in selected_plans:
            assignment = assignments.get(plan["artist_id"])
            if assignment is None:
                continue
            folder = assignment["node"]
            folder_id = str(folder.get("id") or "")
            for entry in plan["entries"]:
                wanted = build_item(
                    plan["artist"], entry["work"], folder_id, item_id=entry["id"],
                    scope=plan["artist_id"], category=plan["category"],
                )
                live = existing_by_id.get(entry["id"])
                if entry.get("eagle_native") and live is None:
                    failures.append({
                        "id": entry["id"], "artist_id": plan["artist_id"],
                        "action": "eagle_native_missing",
                        "error": "Eagle 原生条目不存在或已被删除（缺少本地图片，无法自动重建）",
                    })
                    continue
                if live is not None:
                    existing_count += 1
                    changes = item_metadata_diff(live, wanted, folder_id)
                    if changes:
                        updated += 1
                        if len(dry_update_samples) < 5:
                            dry_update_samples.append({
                                "id": entry["id"], "name": wanted["name"],
                                "fields": changes, "folder": folder_id,
                                "old_folder": live.get("folders") or [],
                            })
                else:
                    added += 1
                    if len(dry_add_samples) < 5:
                        dry_add_samples.append({
                            "id": entry["id"], "name": wanted["name"],
                            "artist_id": plan["artist_id"], "category": plan["category"],
                            "folder": folder_id, "image": str(entry["image"]),
                            "tags": wanted["tags"], "website": wanted["website"],
                        })
        for item in to_trash:
            if len(dry_trash_samples) < 5:
                dry_trash_samples.append({
                    "id": str(item.get("id") or ""),
                    "name": item.get("name") or "",
                    "folders": item.get("folders") or [],
                    "legacy_preview": str(item.get("id") or "").startswith(PREVIEW_ID_PREFIX),
                })

        # 预测 state（与实际写入字段一致；dry-run 不落盘）。
        state = dict(base)
        state.update({
            "library": library,
            "folders": folder_states,
            "items_imported": len(expected_ids),
            "added": added,
            "restored": 0,
            "existing": existing_count,
            "updated": updated,
            "trashed": len(to_trash),
            "archived": len(to_trash),
            "preview_removed": preview_planned,
            "skipped_missing": skipped_missing,
            "skipped_duplicates": skipped_duplicates,
            "failed": len(protected),
            "protected": len(protected),
            "extra_remaining": len(protected),
            "expected_items": len(expected_ids),
            "crawler_artists": all_active_count,
            "processed_artists": processed_artists,
            "limited": limit is not None,
            "limit": limit,
            "failures": [
                {"id": str(i.get("id") or ""), "name": i.get("name") or "", "action": "protected",
                 "error": "条目包含根文件夹之外的文件夹，受保护未回收"}
                for i in protected[:MAX_FAILURES_IN_STATE]
            ],
        })
        state["status"] = "error" if (protected or failures) else "ok"
        state["message"] = _compose_message(
            all_active_count=all_active_count, processed_artists=processed_artists,
            items_expected=len(expected_ids), added=added, restored=0, existing=existing_count,
            updated=updated, trashed=len(to_trash), preview_removed=preview_planned,
            skipped_missing=skipped_missing, failed=len(protected) + len(failures),
            extra_remaining=len(protected), limit=limit, all_plans=all_plans,
        )
        if state["status"] != "ok":
            state["message"] += "（dry-run 规划：存在需人工关注的受保护/失败项）"

        log(f"计划新增 {added} 件、更新 {updated} 件、已存在免更新 {existing_count - updated} 件、回收 {len(to_trash)} 件。")
        if dry_add_samples:
            log("新增样例：")
            for sample in dry_add_samples:
                log(
                    f"  + {sample['id']} | {sample['name']} | 画师 {sample['artist_id']} | "
                    f"文件夹 {sample['folder']} | 图片 {sample['image']}"
                )
        else:
            log("新增样例：无")
        if dry_update_samples:
            log("更新样例：")
            for sample in dry_update_samples:
                log(
                    f"  ~ {sample['id']} | {sample['name']} | 变化字段 {','.join(sample['fields'])} | "
                    f"文件夹 {sample['old_folder']} -> {sample['folder']}"
                )
        else:
            log("更新样例：无")
        if dry_trash_samples:
            log("计划回收样例：")
            for sample in dry_trash_samples:
                tag = " [旧预览]" if sample["legacy_preview"] else ""
                log(f"  - {sample['id']} | {sample['name']} | folders={sample['folders']}{tag}")
        else:
            log("计划回收样例：无")
        if len(to_trash) > len(dry_trash_samples):
            log(f"  … 其余 {len(to_trash) - len(dry_trash_samples)} 件计划回收条目省略")
        if protected:
            log(f"受保护（含根外文件夹，计划不回收）{len(protected)} 件，样例：")
            for item in protected[:5]:
                log(f"  ! {item.get('id')} | {item.get('name')} | folders={item.get('folders')}")
        if failures:
            log(f"文件夹确保失败 {len(failures)} 项：")
            for failure in failures[:5]:
                log(f"  ! {failure.get('artist_id')} | {failure.get('error')}")
        log("[dry-run] 将写入的 state 摘要（不落盘）：")
        print(json.dumps(state, ensure_ascii=False, indent=2), flush=True)
        log("[dry-run] 只读完成：未执行 item/add、item/update、folder/create/folder/update，未写入 state 文件。")
        return state

    # ------------------------------ 真实运行 ------------------------------
    log(f"根文件夹：{root_name}（{root_id}）；素材库：{library or '(沿用旧值/未知)'}")
    log(f"爬虫画师 {all_active_count} 位，本次处理 {len(selected_plans)} 位；期望条目 {len(expected_ids)} 件（跳过缺失图片 {skipped_missing} 件）。")
    log(f"根内现有 {len(root_items)} 件：计划回收 {len(to_trash)} 件（旧预览 {preview_planned} 件），保护 {len(protected)} 件。")

    worker_count = SYNC_WORKERS if workers is None else max(1, min(8, int(workers)))
    tasks: List[Tuple[Dict[str, Any], Dict[str, Any], str]] = []
    for artist_index, plan in enumerate(selected_plans, start=1):
        scope = plan["artist_id"]
        assignment = assignments.get(scope)
        if assignment is None:
            continue
        folder = assignment["node"]
        folder_id = str(folder.get("id") or "")
        log(
            f"处理画师 [{artist_index}/{len(selected_plans)}] {plan.get('name')} · {plan['category']}"
            f"（{scope}）：完整作品 {len(plan['entries'])} 件，缺失图片 {plan['missing_count']} 件"
        )
        for entry in plan["entries"]:
            tasks.append((plan, entry, folder_id))

    # 新增/恢复/更新彼此独立，按工作线程并发；已有条目走轻量 diff 或一次 update。
    # 主线程汇总计数与失败，单条异常只影响该条；回收阶段仍独立并发并校验。
    def run_task(task: Tuple[Dict[str, Any], Dict[str, Any], str]) -> Dict[str, Any]:
        plan, entry, folder_id = task
        item_id = str(entry["id"])
        try:
            return _sync_one_entry(plan, entry, folder_id, existing_by_id.get(item_id))
        except Exception as exc:  # noqa: BLE001 - 单条失败不拖垮整轮同步
            title = str((entry.get("work") or {}).get("title") or item_id)
            message = f"处理条目异常（{type(exc).__name__}）：{exc}"
            return {
                "id": item_id, "name": title, "added": 0, "restored": 0,
                "existing": 0, "updated": 0,
                "failures": [{"id": item_id, "action": "add", "error": message}],
                "logs": [f"  ! 新增失败：{item_id}：{message}"],
            }

    def consume(result: Dict[str, Any]) -> None:
        nonlocal added, restored, existing_count, updated
        added += int(result.get("added") or 0)
        restored += int(result.get("restored") or 0)
        existing_count += int(result.get("existing") or 0)
        updated += int(result.get("updated") or 0)
        for failure in result.get("failures") or []:
            failures.append(failure)
        for line in result.get("logs") or []:
            log(line)

    log(
        f"开始处理 {len(tasks)} 件期望条目（并发 {worker_count}；单条等待 add={ADD_WAIT_TIMEOUT:g}s/"
        f"restore={RESTORE_WAIT_TIMEOUT:g}s，失败条目不再独占整轮）…"
    )
    if worker_count <= 1 or len(tasks) <= 1:
        for task in tasks:
            consume(run_task(task))
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=worker_count) as executor:
            futures = [executor.submit(run_task, task) for task in tasks]
            for future in concurrent.futures.as_completed(futures):
                consume(future.result())

    # ------------------------------ 清理回收 ------------------------------
    final_root_items: Dict[str, Dict[str, Any]] = root_items
    trash_errors: Dict[str, str] = {}
    pending: List[Dict[str, Any]] = list(to_trash)
    if pending:
        log(f"开始回收根内多余条目 {len(pending)} 件（含旧预览 {preview_planned} 件；并发 {TRASH_WORKERS}）…")
        for pass_no in range(1, TRASH_PASSES + 1):
            if not pending:
                break
            this_pass = list(pending)
            if TRASH_WORKERS <= 1 or len(this_pass) == 1:
                results: List[Tuple[str, Optional[str]]] = []
                for item in this_pass:
                    iid = str(item.get("id") or "")
                    try:
                        _trash_item_once(iid)
                        results.append((iid, None))
                    except EagleError as exc:
                        results.append((iid, str(exc)))
            else:
                def worker(item: Dict[str, Any]) -> Tuple[str, Optional[str]]:
                    iid = str(item.get("id") or "")
                    try:
                        _trash_item_once(iid)
                        return iid, None
                    except EagleError as exc:
                        return iid, str(exc)

                with concurrent.futures.ThreadPoolExecutor(max_workers=TRASH_WORKERS) as executor:
                    results = list(executor.map(worker, this_pass))
            for iid, err in results:
                if err:
                    trash_errors[iid] = err
            time.sleep(TRASH_SETTLE_SECONDS)
            try:
                final_root_items = enumerate_root_items(root_id, root_tree)
            except EagleError as exc:
                raise EagleError(f"回收第 {pass_no} 轮后校验枚举失败：{exc}") from exc
            present_ids = set(final_root_items.keys())
            pending = [item for item in pending if str(item.get("id") or "") in present_ids]
            log(f"回收第 {pass_no} 轮结束：本轮提交 {len(this_pass)} 件，根内仍可见待回收 {len(pending)} 件。")
    else:
        log("根内没有需要回收的多余条目。")

    # 最终以最新枚举为准计算回收数与残留；包括其他意外残留/受保护条目。
    final_extras = [item for iid, item in final_root_items.items() if iid not in expected_ids]
    to_trash_ids = {str(i.get("id") or "") for i in to_trash}
    final_extra_ids = {str(i.get("id") or "") for i in final_extras}
    trashed = len([iid for iid in to_trash_ids if iid not in final_extra_ids])
    preview_removed = _extract_clean_prefix_count(
        [iid for iid in to_trash_ids if iid not in final_extra_ids]
    )
    protected_ids = {str(i.get("id") or "") for i in protected}
    residual_nontrash = [i for i in final_extras if str(i.get("id") or "") not in protected_ids]
    for item in residual_nontrash:
        iid = str(item.get("id") or "")
        if any(f.get("id") == iid and f.get("action") in ("trash", "protected") for f in failures):
            continue
        err = trash_errors.get(iid) or "回收后校验仍存在于根内"
        failures.append({"id": iid, "name": item.get("name") or "", "action": "trash", "error": err})
    for item in protected:
        iid = str(item.get("id") or "")
        if iid in final_extra_ids and not any(f.get("id") == iid for f in failures):
            failures.append({
                "id": iid, "name": item.get("name") or "", "action": "protected",
                "error": "条目包含根文件夹之外的文件夹，受保护未回收",
            })

    extra_remaining = len(final_extras)
    failed_total = len(failures)
    limited = limit is not None
    state = dict(base)
    state.update({
        "library": library,
        "folders": folder_states,
        "items_imported": len(expected_ids),
        "added": added,
        "restored": restored,
        "existing": existing_count,
        "updated": updated,
        "trashed": trashed,
        "archived": trashed,
        "preview_removed": preview_removed,
        "skipped_missing": skipped_missing,
        "skipped_duplicates": skipped_duplicates,
        "failed": failed_total,
        "protected": len(protected),
        "extra_remaining": extra_remaining,
        "expected_items": len(expected_ids),
        "crawler_artists": all_active_count,
        "processed_artists": processed_artists,
        "limited": limited,
        "limit": limit,
        "failures": failures[:MAX_FAILURES_IN_STATE],
        "failures_truncated": max(0, len(failures) - MAX_FAILURES_IN_STATE),
    })
    state["status"] = "ok" if (failed_total == 0 and extra_remaining == 0) else "error"
    state["message"] = _compose_message(
        all_active_count=all_active_count, processed_artists=processed_artists,
        items_expected=len(expected_ids), added=added, restored=restored, existing=existing_count,
        updated=updated, trashed=trashed, preview_removed=preview_removed,
        skipped_missing=skipped_missing, failed=failed_total,
        extra_remaining=extra_remaining, limit=limit, all_plans=all_plans,
    )
    write_state(state)
    log(f"同步完成：{state['message']}")
    log(
        f"state 已写入：items_imported={len(expected_ids)}，folders={len(folder_states)}，"
        f"added={added}，restored={restored}，updated={updated}，trashed={trashed}（旧预览 {preview_removed}），"
        f"failed={failed_total}，status={state['status']}"
    )
    return state


def _compose_message(
    *,
    all_active_count: int,
    processed_artists: int,
    items_expected: int,
    added: int,
    restored: int,
    existing: int,
    updated: int,
    trashed: int,
    preview_removed: int,
    skipped_missing: int,
    failed: int,
    extra_remaining: int,
    limit: Optional[int],
    all_plans: List[Dict[str, Any]],
) -> str:
    if all_active_count == 0:
        msg = f"爬虫列表为空，已回收旧条目：回收 {trashed} 件"
        if preview_removed:
            msg += f"（其中旧预览 {preview_removed} 件）"
        if failed:
            msg += f"；失败 {failed} 项（残留多余 {extra_remaining} 件，详见 failures）"
        else:
            msg += "。"
        return msg
    msg = (
        f"Eagle 同步完成：{processed_artists} 位爬虫画师，{items_expected} 件完整作品"
        f"（本次新增 {added}、从回收站恢复 {restored}、已存在 {existing}、更新元数据/归属 {updated}；"
        f"回收 {trashed} 件，其中旧预览 {preview_removed} 件；缺失图片跳过 {skipped_missing} 件）。"
    )
    if limit is not None:
        msg += f" [--limit {limit}：仅处理前 {processed_artists}/{all_active_count} 位爬虫画师，未处理画师已有期望条目保留、不清算；如需完整同步请不带 --limit 重跑]"
    if failed or extra_remaining:
        msg += f" 失败 {failed} 项，残留多余 {extra_remaining} 件（详见 state.failures）。"
    return msg


def sync(
    dry_run: bool = False,
    limit: Optional[int] = None,
    workers: Optional[int] = None,
) -> Dict[str, Any]:
    """执行同步。dry_run=True 完全只读、不写任何文件。返回 state 字典。

    Eagle 连接/致命接口失败：真实运行写 status=error 的 state 后返回；dry-run 抛 EagleError。
    """
    prev_state = load_state()
    try:
        return _sync_impl(prev_state, dry_run=dry_run, limit=limit, workers=workers)
    except EagleError as exc:
        if dry_run:
            raise
        state = _error_state(prev_state, exc)
        try:
            write_state(state)
        except EagleError as write_exc:
            log(f"警告：同步失败后写 state 也失败：{write_exc}")
        log(f"错误：{state['message']}")
        return state


def _positive_int(value: str) -> int:
    try:
        num = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("必须是正整数") from exc
    if num < 1:
        raise argparse.ArgumentTypeError("必须是正整数（>=1）")
    return num


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="画师收集器 · Eagle 同步：只同步爬虫完整作品，并回收根内不在期望集合中的旧条目。",
    )
    parser.add_argument("--dry-run", action="store_true", help="只读演练：GET 查询、打印计划与 state 摘要，不写 Eagle/本地文件")
    parser.add_argument(
        "--limit", type=_positive_int, default=None, metavar="N",
        help="仅处理前 N 位爬虫画师的新增/更新；清理仍按完整爬虫列表保护期望条目（完整同步请不要使用）",
    )
    parser.add_argument(
        "--workers", type=_positive_int, default=None, metavar="N",
        help=f"真实运行的新增/更新并发数（1–8，默认 {SYNC_WORKERS}；环境变量 EAGLE_SYNC_WORKERS 可调，dry-run 忽略）",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    # Windows 控制台/重定向默认可能是 GBK；日志和 dry-run state 含中文/emoji，
    # 统一用 UTF-8 输出，避免 UnicodeEncodeError 或乱码。
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass
    args = parse_args(argv)
    try:
        state = sync(dry_run=args.dry_run, limit=args.limit, workers=args.workers)
    except EagleError as exc:
        log(f"错误：{exc}")
        return 1
    if args.dry_run:
        return 0
    if state.get("status") != "ok":
        log(f"同步结束但有失败：{state.get('message')}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
