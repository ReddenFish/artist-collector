#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""X/Twitter 资料关联链接解析与 sidecar 持久化（task-55）。

只做“资料字段 → 规范化关联账号”与本地 sidecar 读写，不发起任何网络请求，
也不自动抓取/合并其它平台。供 crawler 在抓 Twitter 资料后写入、server
在 GET /api/artists/<id> 时读取 ``linked_accounts``。
"""

from __future__ import annotations

import html as _html
import json
import os
import re
import tempfile
import threading
import urllib.parse
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional

SIDECAR_VERSION = 1
SIDECAR_DIR_PARTS = ("crawler", "profiles")

_SAFE_ARTIST_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,180}$")
_URL_RE = re.compile(r"(?:(?:https?://)|(?:www\.))[^\s<>\"'`，。；、）)】\]]+", re.I)
_TRAILING_PUNCT = ".,;:!?，。；：！？）)】]}>\"'"

_TW_RESERVED = {
    "home", "explore", "search", "settings", "notifications", "messages", "i",
    "intent", "share", "hashtag", "login", "logout", "signup", "tos", "privacy",
    "download", "jobs", "about", "help", "lists", "communities", "verified",
    "premium", "premium_sign_up", "account", "compose", "bookmarks",
}
_ARTSTATION_RESERVED = {
    "artwork", "projects", "search", "jobs", "contests", "about", "login",
    "signup", "marketplace", "prints", "blog", "guides", "learning", "podcast",
    "challenges", "schools", "studios", "careers", "terms", "privacy",
}
_WEIBO_RESERVED = {"status", "statuses", "detail", "home", "login", "signup", "p", "n"}
_BILIBILI_CONTENT_SEGMENTS = {"video", "read", "opus", "dynamic", "bangumi", "cheese", "audio"}


def _bare_host(host: str) -> str:
    host = (host or "").strip().lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    return host


def _clean_candidate(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    text = _html.unescape(value).strip()
    if not text:
        return ""
    if text.startswith("//"):
        text = "https:" + text
    elif text.lower().startswith("www."):
        text = "https://" + text
    elif "://" not in text and re.match(r"^[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+(?:[/?#].*)?$", text):
        text = "https://" + text
    return text.rstrip(_TRAILING_PUNCT)


def normalize_pixiv_url(url: str) -> Optional[dict[str, str]]:
    """识别 Pixiv 用户主页/旧式 member.php 链接并返回 {target, canonical_url}。

    作品、插画、搜索等非资料链接返回 None。可独立调用便于测试/复用。
    """
    try:
        parsed = urllib.parse.urlsplit(str(url or "").strip())
    except ValueError:
        return None
    host = _bare_host(parsed.hostname or "")
    if not (host == "pixiv.net" or host.endswith(".pixiv.net") or host in ("pixiv.me", "pixiv.com")):
        return None
    path = parsed.path or "/"
    target = ""
    if parsed.query:
        query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
        for key in ("id", "illust_id", "user_id"):
            values = query.get(key) or []
            if values and str(values[0]).strip().isdigit():
                if key == "id" and ("member" in path.lower() or "member" in host):
                    target = str(values[0]).strip()
                    break
                if key in ("user_id",):
                    target = str(values[0]).strip()
                    break
    if not target:
        match = re.match(r"^/(?:[a-z]{2}/)?users/(\d+)(?:/|$)", path, re.I)
        if match:
            target = match.group(1)
    if not target:
        return None
    return {
        "target": target,
        "canonical_url": "https://www.pixiv.net/users/%s" % target,
    }


def _extract_instagram(url: str, host: str, parsed: Any) -> Optional[dict[str, str]]:
    if not (host == "instagram.com" or host.endswith(".instagram.com")):
        return None
    parts = [p for p in (parsed.path or "").split("/") if p]
    reserved = {"p", "reel", "reels", "explore", "stories", "accounts", "direct", "tv"}
    if not parts or parts[0].lower() in reserved:
        return None
    handle = parts[0].lstrip("@")
    if not re.match(r"^[A-Za-z0-9_.]{1,40}$", handle):
        return None
    return {"target": handle, "canonical_url": "https://www.instagram.com/%s" % handle}


def _group_url_record(url: str) -> Optional[dict[str, str]]:
    """把单个候选 URL 归类为关联账号记录；应过滤的返回 None。"""
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError:
        return None
    scheme = (parsed.scheme or "").lower()
    host_full = (parsed.hostname or "").lower().rstrip(".")
    if scheme not in ("http", "https") or not host_full:
        return None
    if host_full == "t.co" or host_full.endswith(".t.co"):
        return None
    host = _bare_host(host_full)
    path = parsed.path or "/"
    segments = [p for p in path.split("/") if p]
    base = {
        "url": url,
        "host": host_full,
        "domain": host,
        "platform": "other",
        "target": "",
        "canonical_url": "",
    }

    # --- Pixiv / 关联 fanbox ------------------------------------------------
    if host == "pixiv.net" or host.endswith(".pixiv.net") or host in ("pixiv.me", "pixiv.com"):
        info = normalize_pixiv_url(url)
        if not info:
            return None
        base.update({"platform": "pixiv", "target": info["target"], "canonical_url": info["canonical_url"]})
        return base
    if host == "fanbox.cc" or host.endswith(".fanbox.cc"):
        creator = ""
        if host.endswith(".fanbox.cc") and host != "fanbox.cc":
            creator = host[: -len(".fanbox.cc")]
        elif segments and segments[0].startswith("@"):
            creator = segments[0][1:]
        if not creator or creator in ("www", "api"):
            return None
        base.update({
            "platform": "fanbox",
            "target": creator,
            "canonical_url": "https://www.fanbox.cc/@%s" % creator,
        })
        return base

    # --- Twitter / X --------------------------------------------------------
    if host in ("x.com", "twitter.com", "mobile.twitter.com", "m.twitter.com"):
        low_path = path.lower()
        if any(token in low_path for token in ("/status/", "/statuses/", "/intent/", "/share", "/search", "/hashtag/")):
            return None
        if len(segments) != 1:
            return None
        handle = segments[0]
        if handle.lower() in _TW_RESERVED or not re.match(r"^[A-Za-z0-9_]{1,15}$", handle):
            return None
        base.update({
            "platform": "twitter",
            "target": handle,
            "canonical_url": "https://x.com/%s" % handle,
        })
        return base

    # --- Bilibili -----------------------------------------------------------
    if host == "bilibili.com" or host.endswith(".bilibili.com"):
        if any(seg.lower() in _BILIBILI_CONTENT_SEGMENTS for seg in segments):
            return None
        uid = ""
        if len(segments) >= 2 and segments[0].lower() == "space" and segments[1].isdigit():
            uid = segments[1]
        elif segments and segments[0].isdigit() and host.startswith("space."):
            uid = segments[0]
        if not uid and host.startswith("space."):
            uid = segments[0] if segments and segments[0].isdigit() else ""
        if not uid:
            return None
        base.update({
            "platform": "bilibili",
            "target": uid,
            "canonical_url": "https://space.bilibili.com/%s" % uid,
        })
        return base
    if host == "b23.tv":
        # 短链无法离线解析目标，视为包装链接丢弃。
        return None

    # --- Weibo --------------------------------------------------------------
    if host == "weibo.com" or host.endswith(".weibo.com") or host == "weibo.cn" or host.endswith(".weibo.cn"):
        low_path = path.lower()
        if any(token in low_path for token in ("/status/", "/detail/", "/statuses/")):
            return None
        target = ""
        if len(segments) >= 2 and segments[0].lower() == "u" and segments[1].isdigit():
            target = segments[1]
        elif len(segments) >= 2 and segments[0].lower() == "profile" and segments[1].isdigit():
            target = segments[1]
        elif len(segments) >= 2 and segments[0].lower() == "n":
            target = segments[1]
        elif host.startswith("weibo.com") and segments:
            cand = segments[0]
            if cand.lower() not in _WEIBO_RESERVED and re.match(r"^[A-Za-z0-9_]{1,40}$", cand):
                target = cand
        if not target:
            return None
        canonical = ("https://weibo.com/u/%s" % target) if target.isdigit() else ("https://weibo.com/%s" % target)
        base.update({"platform": "weibo", "target": target, "canonical_url": canonical})
        return base

    # --- ArtStation ---------------------------------------------------------
    if host == "artstation.com" or host.endswith(".artstation.com"):
        if len(segments) != 1:
            return None
        username = segments[0]
        if username.lower() in _ARTSTATION_RESERVED or not re.match(r"^[A-Za-z0-9_.-]{1,80}$", username):
            return None
        base.update({
            "platform": "artstation",
            "target": username,
            "canonical_url": "https://www.artstation.com/%s" % username,
        })
        return base

    # --- Mihuashi -----------------------------------------------------------
    if host == "mihuashi.com" or host.endswith(".mihuashi.com"):
        low_path = path.lower()
        if any(token in low_path for token in ("/artworks/", "/artwork/", "/exhibitions")):
            return None
        target = ""
        if len(segments) >= 2 and segments[0].lower() in ("profiles", "artists", "users"):
            target = segments[1]
        if not target or not re.match(r"^[A-Za-z0-9_-]{1,80}$", target):
            return None
        base.update({
            "platform": "mihuashi",
            "target": target,
            "canonical_url": "https://www.mihuashi.com/profiles/%s" % target,
        })
        return base

    # --- Booth / Skeb / Misskey / Instagram ---------------------------------
    if host == "booth.pm" or host.endswith(".booth.pm"):
        target = segments[0] if host == "booth.pm" and segments else host.split(".")[0]
        if host == "booth.pm" and not segments:
            return None
        base.update({"platform": "booth", "target": target, "canonical_url": url})
        return base
    if host == "skeb.jp" or host.endswith(".skeb.jp"):
        if len(segments) == 1 and segments[0].startswith("@"):
            target = segments[0][1:]
        else:
            target = segments[0] if segments else ""
        if not target:
            return None
        base.update({"platform": "skeb", "target": target, "canonical_url": "https://skeb.jp/@%s" % target})
        return base
    if host in ("misskey.io", "misskey.design") or "misskey" in host:
        if len(segments) == 1 and segments[0].startswith("@"):
            target = segments[0][1:]
            base.update({"platform": "misskey", "target": target, "canonical_url": url})
            return base
        return None
    insta = _extract_instagram(url, host, parsed)
    if insta:
        base.update({"platform": "instagram", "target": insta["target"], "canonical_url": insta["canonical_url"]})
        return base

    # 未知站点：保留为普通外部链接（仍过滤明显的作品详情路径）。
    if any(token in path.lower() for token in ("/status/", "/statuses/", "/artworks/", "/artwork/")):
        return None
    return base


def _candidate_values(profile: Mapping[str, Any], source: str, values: list[tuple[str, str]]) -> None:
    """从 profile 指定字段收集原始候选 URL；source 记录来源字段。"""
    value = profile.get(source)
    if value is None:
        return
    if isinstance(value, Mapping):
        # 优先取展开后的 URL；同时保留 url 供 t.co 被过滤后仍可解析。
        for key in ("expanded_url", "expandedUrl", "unwrapped_url", "url", "href"):
            if key in value:
                _candidate_values({source: value.get(key)}, source, values)
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            _candidate_values({source: item}, source, values)
        return
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return
        if "://" in text or text.lower().startswith("www."):
            cleaned = _clean_candidate(text)
            if cleaned:
                values.append((cleaned, source))
        else:
            for match in _URL_RE.findall(text):
                cleaned = _clean_candidate(match)
                if cleaned:
                    values.append((cleaned, source))
        # description 等自由文本里可能同时有多条 URL
        if source in ("description", "bio") and len(_URL_RE.findall(text)) > 1:
            for match in _URL_RE.findall(text):
                cleaned = _clean_candidate(match)
                if cleaned and cleaned != _clean_candidate(text):
                    values.append((cleaned, source))


def _extract_urls_from_text(text: Any) -> list[str]:
    if not isinstance(text, str) or not text:
        return []
    return [cleaned for cleaned in (_clean_candidate(m) for m in _URL_RE.findall(text)) if cleaned]


def _link_identity(link: Mapping[str, Any]) -> str:
    platform = str(link.get("platform") or "other").casefold()
    target = str(link.get("target") or "").strip().casefold()
    if target:
        return "%s:%s" % (platform, target)
    url = str(link.get("url") or "").strip()
    try:
        parsed = urllib.parse.urlsplit(url)
        normalized = "%s://%s%s" % (
            parsed.scheme.lower(), (parsed.hostname or "").lower(), (parsed.path or "/").rstrip("/") or "/"
        )
        if parsed.query:
            normalized += "?" + parsed.query
        return "url:" + normalized
    except ValueError:
        return "url:" + url.casefold()


def dedupe_linked_accounts(links: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """按平台+target（未知站点按规范化 URL）去重并保持首次出现顺序。"""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in links or []:
        if not isinstance(item, Mapping):
            continue
        url = str(item.get("url") or "").strip()
        platform = str(item.get("platform") or "")
        target = str(item.get("target") or "").strip()
        if not url or not platform:
            continue
        key = _link_identity(item)
        if key in seen:
            continue
        seen.add(key)
        out.append(dict(item))
    return out


def _normalize_excludes(owner_handle: Any = "", exclude_handles: Any = None) -> set[str]:
    raw: list[Any] = []
    if owner_handle:
        raw.append(owner_handle)
    if exclude_handles:
        if isinstance(exclude_handles, str):
            raw.append(exclude_handles)
        else:
            raw.extend(list(exclude_handles))
    return {str(item or "").strip().lstrip("@").casefold() for item in raw if str(item or "").strip()}


def extract_linked_accounts(
    profile: Mapping[str, Any],
    owner_handle: Any = "",
    exclude_handles: Any = None,
) -> list[dict[str, Any]]:
    """从 X/Twitter 资料 user 对象解析关联账号链接。

    输入可包含 website(str|dict)、url、entities.url.urls、
    entities.description.urls、description 中的 URL；返回去重后的链接列表，
    每项包含 ``url``（原始展开 URL）、``host``、``domain``、``platform``、
    ``target``、``canonical_url``、``source``。
    """
    if not isinstance(profile, Mapping):
        return []
    excluded = _normalize_excludes(owner_handle, exclude_handles)
    candidates: list[tuple[str, str]] = []
    seen_raw: set[str] = set()

    def add(url: str, source: str) -> None:
        cleaned = _clean_candidate(url)
        if not cleaned or cleaned in seen_raw:
            return
        seen_raw.add(cleaned)
        candidates.append((cleaned, source))

    # website / url（str 或 dict）
    for field in ("website", "url", "website_url"):
        value = profile.get(field)
        if isinstance(value, Mapping):
            for key in ("expanded_url", "expandedUrl", "unwrapped_url", "url"):
                if isinstance(value.get(key), str):
                    add(value[key], field)
        elif isinstance(value, str):
            add(value, field)

    # entities.url.urls / entities.description.urls（兼容 entities.urls）
    entities = profile.get("entities")
    if isinstance(entities, Mapping):
        for name in ("url", "description"):
            block = entities.get(name)
            items: list[Any] = []
            if isinstance(block, Mapping):
                urls = block.get("urls")
                if isinstance(urls, list):
                    items = urls
            elif isinstance(block, list):
                items = block
            for item in items:
                if isinstance(item, Mapping):
                    for key in ("expanded_url", "expandedUrl", "unwrapped_url", "url"):
                        if isinstance(item.get(key), str):
                            add(item[key], "entities.%s.urls" % name)
                elif isinstance(item, str):
                    add(item, "entities.%s.urls" % name)
        urls_flat = entities.get("urls")
        if isinstance(urls_flat, list):
            for item in urls_flat:
                if isinstance(item, Mapping):
                    for key in ("expanded_url", "expandedUrl", "unwrapped_url", "url"):
                        if isinstance(item.get(key), str):
                            add(item[key], "entities.urls")
                elif isinstance(item, str):
                    add(item, "entities.urls")

    # description 中 URL（含 bio 兜底）
    for field in ("description", "bio"):
        for found in _extract_urls_from_text(profile.get(field)):
            add(found, field)

    out: list[dict[str, Any]] = []
    for url, source in candidates:
        record = _group_url_record(url)
        if record is None:
            continue
        if record["platform"] == "twitter":
            handle = str(record.get("target") or "").strip().casefold()
            if handle and handle in excluded:
                continue
        record["source"] = source
        out.append(record)
    return dedupe_linked_accounts(out)


# 兼容/语义别名
parse_profile_links = extract_linked_accounts
extract_profile_links = extract_linked_accounts


# ---------------------------------------------------------------------------
# sidecar 持久化
# ---------------------------------------------------------------------------
_sidecar_locks: dict[str, threading.Lock] = {}
_sidecar_locks_guard = threading.Lock()


def _sidecar_lock(path: Path) -> threading.Lock:
    key = str(path.resolve()) if path.parent.exists() else str(path)
    with _sidecar_locks_guard:
        lock = _sidecar_locks.get(key)
        if lock is None:
            lock = threading.Lock()
            _sidecar_locks[key] = lock
        return lock


def _validate_artist_id(artist_id: Any) -> str:
    aid = str(artist_id or "").strip()
    if not _SAFE_ARTIST_ID_RE.match(aid) or ".." in aid:
        raise ValueError("artist_id 不合法")
    return aid


def sidecar_path(data_dir: Any, artist_id: str) -> Path:
    aid = _validate_artist_id(artist_id)
    root = Path(data_dir).expanduser()
    return root.joinpath(*SIDECAR_DIR_PARTS, aid + ".json")


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def load_profile_sidecar(data_dir: Any, artist_id: str) -> dict[str, Any]:
    """读取 sidecar；文件不存在/损坏/字段非法时安全返回 {}。"""
    try:
        path = sidecar_path(data_dir, artist_id)
    except ValueError:
        return {}
    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return data


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(str(tmp_path), str(path))
    except Exception:
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise


def record_twitter_profile(
    data_dir: Any,
    artist_id: str,
    handle: str,
    profile: Mapping[str, Any],
    links: Optional[list[dict[str, Any]]] = None,
    fetched_at: Optional[str] = None,
    exclude_handles: Any = None,
) -> dict[str, Any]:
    """把单个 handle 的资料解析结果合并进 ``crawler/profiles/<aid>.json``。

    * 保留 sidecar 中已有字段及其它 handle 的记录；
    * 顶层 ``linked_accounts`` 为所有已记录 handle 的关联链接去重合并；
    * 原子写；失败返回 {} 并由调用方决定是否吞掉异常。
    """
    aid = _validate_artist_id(artist_id)
    screen = str(profile.get("screen_name") or handle or "").strip().lstrip("@")
    clean_handle = str(handle or screen or "").strip().lstrip("@")
    if not clean_handle:
        raise ValueError("handle 不能为空")
    now = fetched_at or _now_iso()
    if links is None:
        links = extract_linked_accounts(profile, owner_handle=clean_handle, exclude_handles=exclude_handles)
    profile_links = dedupe_linked_accounts(links)
    website = profile.get("website")
    if website is None:
        website = profile.get("url")
    entry = {
        "handle": clean_handle,
        "screen_name": screen or clean_handle,
        "name": str(profile.get("name") or "").strip(),
        "description": str(profile.get("description") or profile.get("bio") or ""),
        "website": website,
        "profile_url": "https://x.com/%s" % (screen or clean_handle),
        "fetched_at": now,
        "linked_accounts": profile_links,
    }
    path = sidecar_path(data_dir, aid)
    lock = _sidecar_lock(path)
    with lock:
        existing = load_profile_sidecar(data_dir, aid)
        old_profiles = existing.get("profiles")
        profiles: dict[str, Any] = dict(old_profiles) if isinstance(old_profiles, Mapping) else {}
        profiles[clean_handle] = entry
        old_links = existing.get("linked_accounts")
        merged_pool: list[dict[str, Any]] = []
        if isinstance(old_links, list):
            merged_pool.extend(item for item in old_links if isinstance(item, Mapping))
        for item in profile_links:
            enriched = dict(item)
            enriched.setdefault("source_handle", clean_handle)
            merged_pool.append(enriched)
        merged = dedupe_linked_accounts(merged_pool)
        doc = dict(existing)
        doc.update({
            "schema": SIDECAR_VERSION,
            "artist_id": aid,
            "updated_at": now,
            "profiles": profiles,
            "linked_accounts": merged,
        })
        _atomic_write_json(path, doc)
    return doc


def read_linked_accounts(data_dir: Any, artist_id: str) -> list[dict[str, Any]]:
    """读取 sidecar 中的 linked_accounts；没有则返回 []。"""
    doc = load_profile_sidecar(data_dir, artist_id)
    links = doc.get("linked_accounts")
    if isinstance(links, list):
        return dedupe_linked_accounts(item for item in links if isinstance(item, Mapping))
    profiles = doc.get("profiles")
    if isinstance(profiles, Mapping):
        pool: list[dict[str, Any]] = []
        for value in profiles.values():
            if isinstance(value, Mapping) and isinstance(value.get("linked_accounts"), list):
                pool.extend(item for item in value["linked_accounts"] if isinstance(item, Mapping))
        return dedupe_linked_accounts(pool)
    return []
