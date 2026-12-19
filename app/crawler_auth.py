#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抓取站点的登录 Cookie 本地存储（Pixiv / Twitter / 微博）。

设计口径：
* 仅落盘到 ``data/crawler_auth.json``，结构::

      {"pixiv": {"cookie": "...", "updated_at": "YYYY-MM-DD HH:MM:SS"}, ...}

* 原子写 + 0600 权限（Windows 上 chmod 失败可忽略；目录尽量收紧为 0700）；
* 保存前 strip、限制单平台 Cookie 最长 8192 字符、拒绝控制字符；空值删除平台键；
* 读取永不因文件缺失/损坏/无权限而抛异常，损坏时视为未配置（下次保存会覆盖）；
* Cookie 只出现在返回给调用方的 header/值里，不写日志、不进 status；
* 所有读写都通过模块级 ``AUTH_FILE`` 解析路径，测试可 monkeypatch ``AUTH_FILE``。

供 server.py 接线的公共接口::

    status() -> {"pixiv": {"configured": bool, "updated_at": str}, ...}
    get_cookie(platform) -> str
    save(updates: dict) -> status           # {"pixiv": "cookie", ...}，空串/None 清除
    clear(platform) -> status
    get_headers(platform, extra=None) -> dict
    handle_get() -> status
    handle_post(payload) -> status
        # 单平台: {"platform": "pixiv", "cookie": "..."}，{"platform": "pixiv", "clear": true}
        # 批量:   {"pixiv": "...", "twitter": ""} 或 {"updates": {...}}
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import urllib.parse
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parent.parent
AUTH_FILE = ROOT / "data" / "crawler_auth.json"

PLATFORMS = ("pixiv", "twitter", "weibo")
SUPPORTED_PLATFORMS = PLATFORMS

# task-60：其余站点爬虫只读消费 Chrome 桥同步的 Cookie；这里只列允许携带
# Cookie 的站点 API host（精确匹配，不匹配 CDN/第三方子域）。
SITE_COOKIE_PLATFORMS = (
    "artstation", "bilibili", "weibo", "mihuashi", "xiaohongshu", "gelbooru",
)
SITE_COOKIE_HOSTS = {
    "artstation": frozenset({"www.artstation.com", "artstation.com"}),
    "bilibili": frozenset({
        "api.bilibili.com", "www.bilibili.com", "space.bilibili.com", "bilibili.com",
    }),
    "weibo": frozenset({
        "m.weibo.cn", "weibo.cn", "www.weibo.cn",
        "weibo.com", "www.weibo.com", "s.weibo.com",
    }),
    "mihuashi": frozenset({"www.mihuashi.com", "mihuashi.com", "m.mihuashi.com"}),
    "xiaohongshu": frozenset({
        "www.xiaohongshu.com", "xiaohongshu.com", "m.xiaohongshu.com",
    }),
    "gelbooru": frozenset({"gelbooru.com", "www.gelbooru.com", "api.gelbooru.com"}),
}
_SITE_AUTH_LABELS = {
    "chrome": "Chrome 登录态 Cookie",
    "crawler_auth": "本地登录 Cookie（crawler_auth 回退）",
    "": "匿名回退（未检测到 Chrome 登录态 Cookie）",
}

MAX_COOKIE_LENGTH = 8192
DEFAULT_DATA_DIR = ROOT / "data"

_LOCK = threading.RLock()


def _auth_path() -> Path:
    """每次调用时解析模块级 AUTH_FILE，保证测试 monkeypatch 生效。"""
    return Path(AUTH_FILE)


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _empty_config() -> dict[str, dict[str, str]]:
    return {}


def _read_config() -> dict[str, dict[str, str]]:
    """读取并清洗配置；文件缺失/损坏/格式异常/权限不足均返回空配置。"""
    try:
        path = _auth_path()
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError, ValueError):
        return _empty_config()
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return _empty_config()
    if not isinstance(data, Mapping):
        return _empty_config()
    config: dict[str, dict[str, str]] = {}
    for platform in PLATFORMS:
        entry = data.get(platform)
        if not isinstance(entry, Mapping):
            continue
        cookie = entry.get("cookie")
        if not isinstance(cookie, str):
            continue
        cookie = cookie.strip()
        if not cookie or len(cookie) > MAX_COOKIE_LENGTH or _has_control(cookie):
            continue
        updated_at = entry.get("updated_at")
        if not isinstance(updated_at, str):
            updated_at = ""
        config[platform] = {"cookie": cookie, "updated_at": updated_at.strip()[:32]}
    return config


def _has_control(value: str) -> bool:
    """拒绝 C0 控制字符（含 CR/LF/TAB）与 DEL，避免 header 注入/多行 Cookie。"""
    return any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value)


def _chmod(path: Path, mode: int) -> None:
    try:
        os.chmod(path, mode)
    except OSError:
        pass  # Windows 上可能不支持 POSIX 权限位，忽略失败。


def _write_config(config: Mapping[str, Mapping[str, str]]) -> None:
    path = _auth_path()
    parent = path.parent
    parent.mkdir(parents=True, exist_ok=True)
    _chmod(parent, 0o700)
    payload = json.dumps(dict(config), ensure_ascii=False, indent=2, sort_keys=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".crawler_auth.", suffix=".tmp", dir=str(parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        _chmod(tmp_path, 0o600)
        os.replace(str(tmp_path), str(path))
        _chmod(path, 0o600)
    except BaseException:
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise


def _validate_value(platform: str, value: Any) -> Optional[str]:
    """返回清洗后的 Cookie；空值返回 None（表示清除）。非法值抛 ValueError。"""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("%s 的 Cookie 必须是字符串" % platform)
    cleaned = value.strip()
    if not cleaned:
        return None
    if len(cleaned) > MAX_COOKIE_LENGTH:
        raise ValueError("%s 的 Cookie 过长（最多 %d 字符）" % (platform, MAX_COOKIE_LENGTH))
    if _has_control(cleaned):
        raise ValueError("%s 的 Cookie 包含控制字符" % platform)
    return cleaned


def status() -> dict[str, dict[str, Any]]:
    """返回各平台配置状态；绝不返回 Cookie 原文。"""
    with _LOCK:
        config = _read_config()
    result: dict[str, dict[str, Any]] = {}
    for platform in PLATFORMS:
        entry = config.get(platform)
        if entry:
            result[platform] = {"configured": True, "updated_at": entry.get("updated_at", "")}
        else:
            result[platform] = {"configured": False, "updated_at": ""}
    return result


def get_cookie(platform: str) -> str:
    """返回平台 Cookie；未配置/未知平台/文件损坏时返回空串。"""
    if platform not in PLATFORMS:
        return ""
    with _LOCK:
        entry = _read_config().get(platform)
    return entry["cookie"] if entry else ""


def get_headers(platform: str, extra: Optional[Mapping[str, Any]] = None) -> dict[str, str]:
    """返回可直接用于请求的 headers：有 Cookie 时带 Cookie，再合并 extra（extra 覆盖同名键）。"""
    headers: dict[str, str] = {}
    cookie = get_cookie(platform)
    if cookie:
        headers["Cookie"] = cookie
    if extra:
        for key, value in extra.items():
            if value is None:
                continue
            headers[str(key)] = str(value)
    return headers


def _bridge_cookie_direct(name: str) -> str:
    """只读探测 chrome_bridge 内存中的直接同步值（不写、不打印）。"""
    try:
        import chrome_bridge as _bridge  # type: ignore
    except ImportError:  # pragma: no cover - 包方式导入
        try:
            from app import chrome_bridge as _bridge  # type: ignore
        except Exception:
            return ""
    except Exception:
        return ""
    cookies = getattr(_bridge, "_cookies", None)
    if not isinstance(cookies, dict):
        return ""
    lock = getattr(_bridge, "_lock", None)
    try:
        if lock is not None:
            with lock:
                return str(cookies.get(name) or "")
        return str(cookies.get(name) or "")
    except Exception:
        return ""


def get_site_cookie(platform: str) -> tuple[str, str]:
    """返回 ``(cookie, source)``；source: ``chrome`` / ``crawler_auth`` / ``""``。

    task-60 只读 helper：优先 Chrome 桥同步的 Cookie，再回退旧 crawler_auth
    （仅 weibo 有旧值）。绝不把 Cookie 值写日志、异常或返回给状态接口。
    """
    name = str(platform or "").strip().lower()
    raw = ""
    try:
        import chrome_bridge as _bridge  # type: ignore
        raw = str(_bridge.get_cookie(name) or "")
    except ImportError:  # pragma: no cover - 包方式导入
        try:
            from app import chrome_bridge as _bridge  # type: ignore
            raw = str(_bridge.get_cookie(name) or "")
        except Exception:
            raw = ""
    except Exception:
        raw = ""
    if raw:
        if name in PLATFORMS:
            return raw, ("chrome" if _bridge_cookie_direct(name) else "crawler_auth")
        return raw, "chrome"
    if name in PLATFORMS:
        try:
            raw = str(get_cookie(name) or "")
        except Exception:
            raw = ""
        if raw:
            return raw, "crawler_auth"
    return "", ""


def site_cookie_mode(platform: str) -> tuple[str, str, str]:
    """返回 ``(cookie, source, label)``；label 用于 note/errors，不含 Cookie 值。"""
    cookie, source = get_site_cookie(platform)
    return cookie, source, _SITE_AUTH_LABELS.get(source, _SITE_AUTH_LABELS[""])


def site_url_allowed(platform: str, url: str) -> bool:
    """仅当 URL 的 host 精确属于该平台站点白名单时才允许附带 Cookie。"""
    try:
        host = (urllib.parse.urlsplit(str(url or "")).hostname or "").strip().lower()
    except Exception:
        return False
    if not host:
        return False
    return host in SITE_COOKIE_HOSTS.get(str(platform or "").strip().lower(), frozenset())


def site_request_headers(
    platform: str,
    url: str,
    extra: Optional[Mapping[str, Any]] = None,
) -> dict[str, str]:
    """构造只对白名单站点 host 附带 Cookie 的请求头；CDN/其它 host 永不附带。"""
    headers = dict(extra or {})
    cookie, _source = get_site_cookie(platform)
    if cookie and site_url_allowed(platform, url):
        headers["Cookie"] = cookie
    return headers


def save(updates: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """保存/清除若干平台 Cookie，返回最新 status。

    updates 形如 {"pixiv": "cookie", "twitter": "", "weibo": None}；
    未提及的平台保持原值；空串/全空白/None 删除对应平台键。
    不支持的平台、非字符串值、控制字符、超长 Cookie 抛 ValueError。
    """
    if not isinstance(updates, Mapping):
        raise ValueError("updates 必须是 {platform: cookie} 映射")
    unknown = [str(key) for key in updates if key not in PLATFORMS]
    if unknown:
        raise ValueError("不支持的平台：%s" % ", ".join(sorted(unknown)))
    cleaned_updates: dict[str, Optional[str]] = {}
    for platform, value in updates.items():
        cleaned_updates[platform] = _validate_value(platform, value)
    with _LOCK:
        config = _read_config()
        for platform, value in cleaned_updates.items():
            if value is None:
                config.pop(platform, None)
            else:
                config[platform] = {"cookie": value, "updated_at": _now()}
        # 写回时按固定顺序排布，便于人工排查。
        ordered = {platform: config[platform] for platform in PLATFORMS if platform in config}
        _write_config(ordered)
        return status()


def clear(platform: str) -> dict[str, dict[str, Any]]:
    """清除单个平台 Cookie。"""
    if platform not in PLATFORMS:
        raise ValueError("不支持的平台：%s" % platform)
    return save({platform: ""})


def handle_get() -> dict[str, dict[str, Any]]:
    """GET /api/crawler-auth 的数据体（server 可包成 {"ok": True, "platforms": ...}）。"""
    return status()


def handle_post(payload: Any) -> dict[str, dict[str, Any]]:
    """POST /api/crawler-auth 的数据体；返回最新 status，入参非法抛 ValueError。

    支持：
    * {"platform": "pixiv", "cookie": "..."}        单平台保存
    * {"platform": "pixiv", "clear": true}          单平台清除
    * {"pixiv": "...", "twitter": ""}               批量保存/清除
    * {"updates": {"pixiv": "..."}}                 批量（updates 包裹）
    """
    if not isinstance(payload, Mapping):
        raise ValueError("请求体必须是 JSON 对象")
    if "updates" in payload:
        return save(payload["updates"])  # type: ignore[arg-type]
    if "platform" in payload:
        platform = payload.get("platform")
        if platform not in PLATFORMS:
            raise ValueError("不支持的平台：%s" % platform)
        if payload.get("clear") is True:
            return save({platform: ""})
        return save({platform: payload.get("cookie", "")})
    batch = {key: value for key, value in payload.items() if key in PLATFORMS}
    if batch:
        return save(batch)
    raise ValueError("请求体需要 platform+cookie、clear 或平台名映射")


__all__ = [
    "AUTH_FILE",
    "PLATFORMS",
    "SUPPORTED_PLATFORMS",
    "MAX_COOKIE_LENGTH",
    "status",
    "get_cookie",
    "get_headers",
    "save",
    "clear",
    "handle_get",
    "handle_post",
    "SITE_COOKIE_PLATFORMS",
    "SITE_COOKIE_HOSTS",
    "get_site_cookie",
    "site_cookie_mode",
    "site_url_allowed",
    "site_request_headers",
]
