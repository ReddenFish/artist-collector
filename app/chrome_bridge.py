#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Chrome 登录态采集桥（task-57）。

Chrome 扩展在后台轮询本模块的任务队列，用用户已登录的浏览器页面采集 X/Pixiv，
再把结果回传。后端业务线程通过 :func:`collect` 同步等待结果。

安全口径：
* Cookie 只在内存、``chrome_bridge_cookies.json``（0600）与既有
  ``crawler_auth.json`` 中保存；不写日志，不出现在 status/poll 响应里。
* 内存锁只保护队列/任务/结果；等待 collector 不持锁。
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import time
import uuid
import urllib.parse
from collections import OrderedDict, deque
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
STATE_FILE = DATA_DIR / "chrome_bridge_state.json"
COOKIES_FILE = DATA_DIR / "chrome_bridge_cookies.json"

PLATFORMS = (
    "pixiv", "twitter", "bilibili", "weibo", "xiaohongshu",
    "artstation", "mihuashi", "gelbooru",
)
WORKER_DEFAULT = "chrome-extension"
CONNECTED_TTL = 40.0
INFLIGHT_TTL = 600.0
POLL_AFTER_MS = 1200
PREVIEW_TIMEOUT = 90.0
CRAWL_TIMEOUT = 300.0
MAX_COOKIE_LENGTH = 60 * 1024
MAX_RESULTS = 64

try:
    import crawler_auth as _crawler_auth
except ImportError:  # pragma: no cover - 包方式导入
    try:
        from app import crawler_auth as _crawler_auth
    except Exception:
        _crawler_auth = None

try:
    import crawl_policy as _crawl_policy
except ImportError:  # pragma: no cover - 包方式导入
    try:
        from app import crawl_policy as _crawl_policy
    except Exception:
        _crawl_policy = None


class ChromeBridgeError(RuntimeError):
    """Chrome 登录态采集失败（扩展回传 ok=false、参数错误或超时）。"""


class ChromeBridgeUnavailable(ChromeBridgeError):
    """Chrome 扩展尚未连接。"""


class ChromeBridgeTimeout(ChromeBridgeError):
    """等待扩展回传结果超时。"""


class ChromeBridgeCancelled(ChromeBridgeError):
    """等待扩展结果期间被用户取消。"""


def _iso_now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _has_control(value: str) -> bool:
    return any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value)


def _empty_state() -> dict[str, Any]:
    return {
        "worker_id": "",
        "version": "",
        "last_seen": "",
        "last_seen_ts": 0.0,
        "cookie_sync_at": "",
    }


_lock = threading.RLock()
_state: dict[str, Any] = _empty_state()
_cookies: dict[str, str] = {}
_queue: deque[dict[str, Any]] = deque()
_inflight: Optional[dict[str, Any]] = None
_waiters: dict[str, "_Waiter"] = {}
_results: "OrderedDict[str, dict[str, Any]]" = OrderedDict()


class _Waiter:
    __slots__ = ("event", "result")

    def __init__(self) -> None:
        self.event = threading.Event()
        self.result: Optional[dict[str, Any]] = None


def _write_json_private(path: Path, data: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.chmod(tmp_path, 0o600)
        except OSError:
            pass
        os.replace(str(tmp_path), str(path))
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    except BaseException:
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise


def _read_json_file(path: Path) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        return None


def configure(data_dir: Any = None, state_file: Any = None, cookies_file: Any = None) -> None:
    """切换状态文件位置；隔离 data_dir 的测试服务器必须调用。"""
    global STATE_FILE, COOKIES_FILE, _state, _cookies, _queue, _inflight, _waiters, _results
    with _lock:
        if data_dir is not None:
            root = Path(data_dir)
            STATE_FILE = root / "chrome_bridge_state.json"
            COOKIES_FILE = root / "chrome_bridge_cookies.json"
        if state_file is not None:
            STATE_FILE = Path(state_file)
        if cookies_file is not None:
            COOKIES_FILE = Path(cookies_file)
        _state = _empty_state()
        _cookies = {}
        _queue = deque()
        _inflight = None
        _waiters = {}
        _results = OrderedDict()
        raw_state = _read_json_file(STATE_FILE)
        if isinstance(raw_state, dict):
            for key in ("worker_id", "version", "cookie_sync_at"):
                if isinstance(raw_state.get(key), str):
                    _state[key] = raw_state[key][:160]
            try:
                ts = float(raw_state.get("last_seen_ts") or 0.0)
            except (TypeError, ValueError):
                ts = 0.0
            if ts > 0:
                _state["last_seen_ts"] = ts
                _state["last_seen"] = str(raw_state.get("last_seen") or "")
        raw_cookies = _read_json_file(COOKIES_FILE)
        if isinstance(raw_cookies, dict):
            for platform in PLATFORMS:
                value = raw_cookies.get(platform)
                if isinstance(value, str) and value.strip():
                    cleaned = value.strip()
                    if len(cleaned) <= MAX_COOKIE_LENGTH and not _has_control(cleaned):
                        _cookies[platform] = cleaned


def reset_for_tests(data_dir: Any = None) -> None:
    """重置内存态并按需指向临时 data_dir（测试用）。"""
    configure(data_dir=data_dir)


def _save_state_locked() -> None:
    try:
        _write_json_private(STATE_FILE, dict(_state))
    except OSError:
        pass


def _save_cookies_locked() -> None:
    try:
        _write_json_private(COOKIES_FILE, {p: _cookies[p] for p in PLATFORMS if p in _cookies})
    except OSError:
        pass


def is_connected() -> bool:
    with _lock:
        ts = float(_state.get("last_seen_ts") or 0.0)
        return ts > 0 and (time.time() - ts) <= CONNECTED_TTL


def is_available() -> bool:
    """供 importers/crawler 判断是否优先走 Chrome 登录态通道。"""
    return is_connected()


def get_cookie(platform: str) -> str:
    """返回平台 Cookie（空串表示未配置）；优先 Chrome 同步值，再回退旧登录配置。"""
    name = str(platform or "").strip().lower()
    with _lock:
        value = _cookies.get(name, "")
        if value:
            return value
    if _crawler_auth is not None and name in getattr(_crawler_auth, "PLATFORMS", ()):
        try:
            return _crawler_auth.get_cookie(name) or ""
        except Exception:
            return ""
    return ""


def get_cookie_headers(platform: str, extra: Optional[Mapping[str, Any]] = None) -> dict[str, str]:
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


def _sync_auth_cookies(updates: Mapping[str, str]) -> None:
    """把白名单平台同步到 crawler_auth（>8192 的跳过，仍保留在 bridge 存储）。"""
    if _crawler_auth is None or not updates:
        return
    allowed = set(getattr(_crawler_auth, "PLATFORMS", ("pixiv", "twitter", "weibo")))
    limit = int(getattr(_crawler_auth, "MAX_COOKIE_LENGTH", 8192))
    batch: dict[str, str] = {}
    for platform, value in updates.items():
        if platform not in allowed:
            continue
        if value and len(value) > limit:
            continue
        batch[platform] = value
    if not batch:
        return
    try:
        _crawler_auth.save(batch)
    except Exception:
        pass


def heartbeat(payload: Any) -> dict[str, Any]:
    """扩展心跳：更新在线状态并同步 Cookie。空串清除该平台；未传平台保持。"""
    if not isinstance(payload, Mapping):
        raise ChromeBridgeError("heartbeat 请求体必须是 JSON 对象。")
    worker_id = str(payload.get("worker_id") or WORKER_DEFAULT).strip()[:80] or WORKER_DEFAULT
    version = str(payload.get("version") or "").strip()[:40]
    cookies = payload.get("cookies")
    if cookies is not None and not isinstance(cookies, Mapping):
        raise ChromeBridgeError("cookies 必须是平台到 Cookie 字符串的映射。")
    now = time.time()
    auth_updates: dict[str, str] = {}
    changed = False
    with _lock:
        if isinstance(cookies, Mapping):
            for raw_key, raw_value in cookies.items():
                platform = str(raw_key or "").strip().lower()
                if platform not in PLATFORMS:
                    continue
                if not isinstance(raw_value, str):
                    continue
                value = raw_value.strip()
                if not value:
                    if platform in _cookies:
                        _cookies.pop(platform, None)
                        auth_updates[platform] = ""
                        changed = True
                    continue
                if len(value) > MAX_COOKIE_LENGTH or _has_control(value):
                    # 单平台异常只忽略该平台，保留其他平台与旧值。
                    continue
                if _cookies.get(platform) != value:
                    _cookies[platform] = value
                    auth_updates[platform] = value
                    changed = True
        _state["worker_id"] = worker_id
        _state["version"] = version
        _state["last_seen_ts"] = now
        _state["last_seen"] = _iso_now()
        if changed:
            _state["cookie_sync_at"] = _state["last_seen"]
        _save_state_locked()
        if changed:
            _save_cookies_locked()
    if auth_updates:
        _sync_auth_cookies(auth_updates)
    return {"ok": True, "connected": True, "poll_after_ms": POLL_AFTER_MS}


def status() -> dict[str, Any]:
    now = time.time()
    with _lock:
        ts = float(_state.get("last_seen_ts") or 0.0)
        connected = ts > 0 and (now - ts) <= CONNECTED_TTL
        inflight_id = ""
        if _inflight is not None:
            inflight_id = str((_inflight.get("job") or {}).get("id") or "")
        return {
            "ok": True,
            "connected": bool(connected),
            "last_seen": _state.get("last_seen") or "",
            "worker_id": _state.get("worker_id") or "",
            "version": _state.get("version") or "",
            "pending": len(_queue),
            "inflight": inflight_id or None,
            "cookie_platforms": [p for p in PLATFORMS if p in _cookies],
            "cookie_sync_at": _state.get("cookie_sync_at") or "",
        }


def _expire_inflight_locked(now: Optional[float] = None) -> None:
    global _inflight
    if _inflight is None:
        return
    now = time.time() if now is None else now
    if now - float(_inflight.get("dispatched_at") or 0.0) <= INFLIGHT_TTL:
        return
    job = _inflight.get("job") or {}
    jid = str(job.get("id") or "")
    _inflight = None
    waiter = _waiters.pop(jid, None)
    if waiter is not None and not waiter.event.is_set():
        waiter.result = {"ok": False, "data": None, "error": "Chrome 登录态采集超时（扩展超过 600 秒未回传结果）。"}
        waiter.event.set()
    _results[jid] = {"ok": False, "data": None, "error": "inflight_expired", "expired": True}
    while len(_results) > MAX_RESULTS:
        _results.popitem(last=False)


def poll(worker_id: Any = "") -> dict[str, Any]:
    """扩展拉取任务：队列 FIFO，同一时刻只发一个 inflight。"""
    global _inflight
    worker = str(worker_id or WORKER_DEFAULT).strip()[:80] or WORKER_DEFAULT
    with _lock:
        now = time.time()
        _expire_inflight_locked(now)
        if _inflight is not None:
            return {"ok": True, "job": None}
        if not _queue:
            return {"ok": True, "job": None}
        job = _queue.popleft()
        _inflight = {"job": job, "dispatched_at": now, "worker_id": worker}
        return {"ok": True, "job": dict(job)}


def result(payload: Any) -> dict[str, Any]:
    """扩展回传结果；按 id 唤醒等待的 collector。未知 id 幂等返回 ok。"""
    global _inflight
    if not isinstance(payload, Mapping):
        raise ChromeBridgeError("result 请求体必须是 JSON 对象。")
    jid = str(payload.get("id") or "").strip()
    if not jid:
        raise ChromeBridgeError("result 缺少任务 id。")
    ok = bool(payload.get("ok"))
    data = payload.get("data") if ok else None
    error = "" if ok else str(payload.get("error") or "Chrome 登录态采集失败。").strip()[:500]
    outcome = {"ok": ok, "data": data, "error": error}
    with _lock:
        if _inflight is not None and str((_inflight.get("job") or {}).get("id") or "") == jid:
            _inflight = None
        # 极少数情况下结果先于 poll 返回（或任务仍在队列）：移除队列中的同 id 任务。
        try:
            for queued in list(_queue):
                if str(queued.get("id") or "") == jid:
                    _queue.remove(queued)
        except ValueError:
            pass
        waiter = _waiters.get(jid)
        if waiter is not None and not waiter.event.is_set():
            waiter.result = outcome
            waiter.event.set()
        _results[jid] = outcome
        while len(_results) > MAX_RESULTS:
            _results.popitem(last=False)
    return {"ok": True}


def _normalize_target(platform: str, target: Any) -> dict[str, str]:
    if not isinstance(target, Mapping):
        raise ChromeBridgeError("Chrome 采集目标必须是对象 {platform,id,profile_url}。")
    plat = str(target.get("platform") or platform or "").strip().lower()
    if not re.match(r"^[a-z][a-z0-9_]{1,31}$", plat):
        raise ChromeBridgeError("Chrome 采集目标平台无效。")
    ident = str(target.get("id") or target.get("key") or target.get("uid") or "").strip()
    raw_profile = str(target.get("profile_url") or "").strip()
    if plat == "twitter":
        ident = ident.lstrip("@").strip()
        if not ident and raw_profile:
            try:
                parts = urllib.parse.urlsplit(raw_profile if "://" in raw_profile else "https://" + raw_profile)
                if (parts.hostname or "").casefold() in ("x.com", "twitter.com", "www.x.com", "www.twitter.com", "mobile.twitter.com"):
                    ident = parts.path.strip("/").split("/")[0]
            except ValueError:
                pass
        if not re.match(r"^[A-Za-z0-9_]{1,30}$", ident):
            raise ChromeBridgeError("Twitter/X 采集目标缺少有效 handle。")
        profile_url = "https://x.com/%s" % ident
    elif plat == "pixiv":
        if not ident and raw_profile:
            match = re.search(r"/users/(\d+)", raw_profile) or re.search(r"member\.php\?id=(\d+)", raw_profile)
            if match:
                ident = match.group(1)
        if not ident.isdigit():
            raise ChromeBridgeError("Pixiv 采集目标缺少有效数字 uid。")
        profile_url = "https://www.pixiv.net/users/%s" % ident
    else:
        if not ident:
            raise ChromeBridgeError("Chrome 采集目标缺少 id。")
        profile_url = raw_profile
    if profile_url and not profile_url.lower().startswith(("http://", "https://")):
        raise ChromeBridgeError("Chrome 采集目标的 profile_url 无效。")
    return {"platform": plat, "id": ident, "profile_url": profile_url}


def _normalize_limit(limit: Any) -> int:
    if isinstance(limit, bool):
        raise ChromeBridgeError("limit 必须是正整数。")
    try:
        value = int(limit)
    except (TypeError, ValueError):
        raise ChromeBridgeError("limit 必须是正整数。")
    if value <= 0:
        raise ChromeBridgeError("limit 必须是正整数。")
    return min(value, 500)


def _normalize_known_ids(value: Any) -> list[str]:
    """旧作品基础 ID 列表（Pixiv illust id）；只接受纯数字，去重并限长。"""
    if value is None:
        return []
    if isinstance(value, (str, bytes)):
        value = [value]
    try:
        items = list(value)
    except TypeError:
        raise ChromeBridgeError("known_ids 必须是字符串列表。")
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        text = str(item or "").strip()
        if not text or not text.isdigit() or len(text) > 24:
            continue
        if text not in seen:
            seen.add(text)
            out.append(text)
        if len(out) >= 5000:
            break
    return out


def _wait_policy(platform: str) -> None:
    if _crawl_policy is None:
        return
    url = "https://x.com/" if platform == "twitter" else ("https://www.pixiv.net/" if platform == "pixiv" else "https://chrome-bridge.local/")
    try:
        _crawl_policy.wait_for_slot(url)
    except Exception:
        pass


def collect(
    platform: str,
    target: Any,
    mode: str = "preview",
    limit: int = 6,
    timeout: Optional[float] = None,
    include_r18: bool = True,
    cancel_event: Optional[Any] = None,
    since: str = "",
    known_ids: Any = None,
) -> dict[str, Any]:
    """入队一个 Chrome 采集任务并同步等待结果；多个业务线程会各自等待自己的结果。"""
    global _inflight
    plat = str(platform or "").strip().lower()
    if not plat:
        raise ChromeBridgeError("Chrome 采集缺少平台。")
    mode_value = str(mode or "preview").strip().lower()
    if mode_value not in ("preview", "crawl"):
        raise ChromeBridgeError("Chrome 采集 mode 只能是 preview 或 crawl。")
    limit_value = _normalize_limit(limit)
    target_value = _normalize_target(plat, target)
    known_values = _normalize_known_ids(known_ids) if plat == "pixiv" else []
    if not is_connected():
        raise ChromeBridgeUnavailable(
            "Chrome 登录态采集通道未连接，请确认 Chrome 已打开并已重载扩展、已登录对应站点。"
        )
    if timeout is None:
        wait_seconds = PREVIEW_TIMEOUT if mode_value == "preview" else CRAWL_TIMEOUT
    else:
        try:
            wait_seconds = float(timeout)
        except (TypeError, ValueError):
            raise ChromeBridgeError("timeout 必须是数字。")
        if wait_seconds <= 0:
            wait_seconds = 0.01
    _wait_policy(plat)
    jid = uuid.uuid4().hex
    job = {
        "id": jid,
        "platform": plat,
        "target": target_value,
        "mode": mode_value,
        "limit": limit_value,
        "include_r18": bool(include_r18),
        "since": str(since or "").strip()[:32],
        "created_at": _iso_now(),
    }
    if known_values:
        job["known_ids"] = known_values
    waiter = _Waiter()
    with _lock:
        _waiters[jid] = waiter
        _queue.append(job)
    # 分段等待，允许抓取任务在等待浏览器回传时及时取消（不必等满 300 秒）。
    deadline = time.monotonic() + wait_seconds
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        if waiter.event.wait(min(0.2, remaining)):
            break
        if cancel_event is not None and cancel_event.is_set():
            with _lock:
                _waiters.pop(jid, None)
                try:
                    _queue.remove(job)
                except ValueError:
                    pass
                if _inflight is not None and str((_inflight.get("job") or {}).get("id") or "") == jid:
                    _inflight = None
            raise ChromeBridgeCancelled("Chrome 登录态采集已取消。")
    finished = waiter.event.is_set()
    if not finished:
        with _lock:
            _waiters.pop(jid, None)
            try:
                _queue.remove(job)
            except ValueError:
                pass
            if _inflight is not None and str((_inflight.get("job") or {}).get("id") or "") == jid:
                _inflight = None
        raise ChromeBridgeTimeout(
            "Chrome 登录态采集超时（%s 秒），请确认 Chrome 扩展仍在运行且对应标签页可正常打开。"
            % (int(wait_seconds) if float(wait_seconds).is_integer() else wait_seconds)
        )
    with _lock:
        _waiters.pop(jid, None)
        outcome = waiter.result or {"ok": False, "data": None, "error": "Chrome 登录态采集未返回结果。"}
    if not outcome.get("ok"):
        raise ChromeBridgeError(str(outcome.get("error") or "Chrome 登录态采集失败。"))
    data = outcome.get("data")
    if not isinstance(data, Mapping):
        raise ChromeBridgeError("Chrome 登录态采集返回的数据格式无效。")
    return dict(data)


# 兼容契约中提到的去重入口名称：同一任务结果由 id 匹配，重复请求按 FIFO 排队。
dedupe_collect = collect


__all__ = [
    "ChromeBridgeError",
    "ChromeBridgeUnavailable",
    "ChromeBridgeTimeout",
    "PLATFORMS",
    "STATE_FILE",
    "COOKIES_FILE",
    "configure",
    "reset_for_tests",
    "heartbeat",
    "poll",
    "result",
    "status",
    "collect",
    "dedupe_collect",
    "is_connected",
    "is_available",
    "get_cookie",
    "get_cookie_headers",
]
