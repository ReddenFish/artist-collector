#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""画师收集器 · 米画师 / 微博抓取来源模块（task-60 支持 Chrome 登录态 Cookie）。

对外接口（供 app/crawler.py 后续集成调用）::

    crawl_mihuashi(client, targets, artist_id, media_dir,
                   safe_mode=True, limit=10, reporter=None)
    crawl_weibo(client, targets, artist_id, media_dir,
                safe_mode=True, limit=10, reporter=None)

两个函数均返回 ``(works, errors, note, partial)``，且不抛出异常。
两者均可在本机 Chrome 桥同步了登录 Cookie 时附带使用：

* 米画师：用本机 Chrome（临时 profile，无头模式）打开画师主页；若 Chrome 桥有
  米画师 Cookie，则仅通过 CDP `Network.setCookie` 为 `www.mihuashi.com` 设置
  host-only Cookie（图片 CDN 下载保持匿名），
  通过原生 CDP 捕获页面自己发出的已签名 API 响应；若捕获失败则回退到
  无头 Chrome ``--dump-dom`` 的渲染 DOM 取作品图（DOM 回退路径不携带 Cookie）。
  不伪造签名、不填写账号密码。
* 微博：用 Playwright 启动本机 Chrome；若 Chrome 桥有微博 Cookie，则写入
  `m.weibo.cn` 的 host-only 浏览器上下文并用于 getIndex 请求；否则保持旧匿名
  访客 Cookie（MLOGIN=0）回退。图片 CDN 下载始终不携带 Cookie。
  只抓最近一页原创带图微博（跳过转发/无图）。

图片保存到 ``<media_dir>/crawler/<artist_id>/``，work 的 image/thumb 为
相对路径 ``images/crawler/<artist_id>/<filename>``。每张图片一个 work。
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
import time
import urllib.parse
import urllib.request
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping, Optional

import requests

try:  # task-55：全站最小请求间隔
    import crawl_policy as _crawl_policy
except ImportError:  # pragma: no cover - 包方式导入
    from app import crawl_policy as _crawl_policy

try:  # task-60：Chrome 登录态 Cookie 只读 helper
    import crawler_auth as _crawler_auth
except ImportError:  # pragma: no cover - 包方式导入
    from app import crawler_auth as _crawler_auth

# ---------------------------------------------------------------------------
# 常量 / 敏感词口径（与 crawler.py 一致：优先复用 importers._is_sensitive）
# ---------------------------------------------------------------------------
_UA_DESKTOP = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/135.0.0.0 Safari/537.36"
)
_UA_MOBILE = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.6 "
    "Mobile/15E148 Safari/604.1"
)
_IMAGE_MIN_BYTES = 5 * 1024
_IMAGE_MAX_BYTES = 64 * 1024 * 1024
_DOWNLOAD_TIMEOUT = (8, 30)
_DOWNLOAD_WORKERS = 1  # task-55：所有爬虫下载强制单线程
_RETRY_STATUS = {408, 429, 500, 502, 503, 504}
_SOURCE_BUDGET = 84.0  # 预留收尾时间，确保整个来源 ≤ 90 秒

_MHS_HOSTS = {"mihuashi.com", "www.mihuashi.com", "m.mihuashi.com"}
_MHS_PROFILE_URL = "https://www.mihuashi.com/profiles/%s?role=painter"
_MHS_UA_HEADERS = {
    "User-Agent": _UA_DESKTOP,
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}
_WEIBO_API = "https://m.weibo.cn/api/container/getIndex"

_CHROME_CANDIDATES = (
    r"H:\下载\爬虫\operator_images\chrome-win64\chrome.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
)
_EDGE_CANDIDATES = (
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
)

try:  # server.py 通常把 app/ 加入 sys.path 后 import
    from importers import _is_sensitive as _importers_sensitive  # type: ignore
except Exception:  # pragma: no cover
    try:
        from app.importers import _is_sensitive as _importers_sensitive  # type: ignore
    except Exception:
        _importers_sensitive = None  # type: ignore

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
    raw = str(text or "")
    if not raw:
        return False
    if _importers_sensitive is not None:
        try:
            return bool(_importers_sensitive(raw))
        except Exception:
            pass
    low = raw.casefold()
    return any(word in low for word in _FALLBACK_SENSITIVE_WORDS)


def _emit(reporter: Any, phase: str, done: int, total: int, message: str) -> None:
    if reporter is None:
        return
    try:
        reporter.emit(phase, done, total, message)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# 通用清洗 / 目标解析
# ---------------------------------------------------------------------------
def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    text = _html_mod.unescape(str(value))
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</p\s*>", "\n", text)
    text = re.sub(r"<[^>]{1,500}>", "", text)
    text = text.replace("\u200b", "").replace("\ufeff", "")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    return text.strip()


def _safe_segment(value: Any, fallback: str = "unknown") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value or "")).strip("._")
    return cleaned[:80] or fallback


def _coerce_limit(limit: Any) -> int:
    try:
        value = int(limit)
    except Exception:
        value = 10
    return max(1, min(value, 100))


def _parse_created_at(value: Any) -> str:
    """把站点时间转成 UTC ``YYYY-MM-DD HH:MM:SS``；无法解析返回空串。"""
    if value is None or value == "":
        return ""
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value), tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            return ""
    raw = str(value).strip()
    # 微博格式：Thu Dec 17 18:39:35 +0800 2026
    match = re.match(
        r"^[A-Za-z]{3}\s+([A-Za-z]{3})\s+(\d{1,2})\s+(\d{1,2}):(\d{2}):(\d{2})\s+([+-])(\d{2})(\d{2})\s+(\d{4})$",
        raw,
    )
    if match:
        months = {
            "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
            "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
        }
        try:
            month = months[match.group(1).lower()]
            offset = timedelta(hours=int(match.group(7)), minutes=int(match.group(8)))
            if match.group(6) == "-":
                offset = -offset
            dt = datetime(
                int(match.group(9)), month, int(match.group(2)),
                int(match.group(3)), int(match.group(4)), int(match.group(5)),
                tzinfo=timezone(offset),
            )
            return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            return ""
    iso = raw.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone(timedelta(hours=8)))
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S"):
        try:
            dt = datetime.strptime(raw, fmt).replace(tzinfo=timezone(timedelta(hours=8)))
            return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            continue
    return ""


def _parse_mihuashi_target(raw: Any) -> tuple[Optional[str], str]:
    """返回 (数字画师 ID, 错误说明)。仅接受数字 ID 与已验证的三种公开路径。"""
    text = str(raw or "").strip().strip("\ufeff\u200b").strip()
    if not text:
        return None, "米画师目标为空"
    if re.fullmatch(r"\d{1,20}", text):
        return text, ""
    candidate = text if "://" in text else "https://" + text
    try:
        parsed = urllib.parse.urlparse(candidate)
        host = (parsed.hostname or "").lower()
        path = urllib.parse.unquote(parsed.path or "")
    except Exception:
        return None, "无法解析米画师目标「%s」" % text[:100]
    if host not in _MHS_HOSTS:
        return None, "无法解析米画师目标「%s」：仅支持 mihuashi.com 的 /profiles、/users、/artists 数字链接或纯数字画师 ID" % text[:100]
    match = re.match(r"^/(?:profiles|users|artists)/(\d{1,20})(?:/.*)?$", path, re.I)
    if match:
        return match.group(1), ""
    return None, (
        "无法从米画师目标「%s」解析数字画师 ID（目前仅验证 /profiles/<数字>、/users/<数字>、/artists/<数字> 与纯数字 ID；"
        "用户名 slug 未验证匿名可用）" % text[:100]
    )


def _parse_weibo_target(raw: Any) -> tuple[Optional[str], str]:
    """返回 (数字 UID, 错误说明)。/n/<name> 昵称链接无法匿名解析为 UID，明确报错。"""
    text = str(raw or "").strip().strip("\ufeff\u200b").strip()
    if not text:
        return None, "微博目标为空"
    if re.fullmatch(r"\d{1,20}", text):
        return text, ""
    candidate = text if "://" in text else "https://" + text
    try:
        parsed = urllib.parse.urlparse(candidate)
        host = (parsed.hostname or "").lower()
        path = urllib.parse.unquote(parsed.path or "")
    except Exception:
        return None, "无法解析微博目标「%s」" % text[:100]
    if host in {"m.weibo.cn", "mobile.weibo.cn", "weibo.cn", "www.weibo.cn"}:
        match = re.match(r"^/(?:u|profile)/(\d{1,20})(?:/.*)?$", path, re.I)
        if match:
            return match.group(1), ""
        if re.match(r"^/n/", path, re.I):
            return None, "无法匿名解析微博昵称链接「%s」：/n/<昵称> 需要登录态/额外查询，请改用 /u/<数字 UID> 或纯数字 UID" % text[:100]
        return None, "无法解析微博目标「%s」：仅支持 /u/<数字 UID>、weibo.com/<数字 UID>、m.weibo.cn/u/<数字 UID> 或纯数字 UID" % text[:100]
    if host in {"weibo.com", "www.weibo.com", "m.weibo.com", "mobile.weibo.com", "s.weibo.com"}:
        match = re.match(r"^/u/(\d{1,20})(?:/.*)?$", path, re.I)
        if match:
            return match.group(1), ""
        match = re.match(r"^/(\d{1,20})(?:/.*)?$", path)
        if match:
            return match.group(1), ""
        if re.match(r"^/n/", path, re.I):
            return None, "无法匿名解析微博昵称链接「%s」：/n/<昵称> 需要登录态/额外查询，请改用 /u/<数字 UID> 或纯数字 UID" % text[:100]
        return None, "无法解析微博目标「%s」：仅支持 /u/<数字 UID>、weibo.com/<数字 UID>、m.weibo.cn/u/<数字 UID> 或纯数字 UID" % text[:100]
    return None, "无法解析微博目标「%s」：仅支持 weibo.com / m.weibo.cn 的公开主页链接或纯数字 UID" % text[:100]


# ---------------------------------------------------------------------------
# 图片下载：非 HTML / 大小上限 / 重试 2 次 / 原子写盘
# ---------------------------------------------------------------------------
def _image_extension(head: bytes, content_type: str = "") -> Optional[str]:
    ctype = (content_type or "").casefold()
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    if head[:2] == b"BM":
        return "bmp"
    if len(head) >= 12 and head[4:8] == b"ftyp" and any(tag in head[:64] for tag in (b"avif", b"avis", b"heic", b"heix", b"mif1")):
        return "avif"
    return None


def _existing_image(dest_dir: Path, stem: str) -> Optional[Path]:
    for ext in ("jpg", "png", "gif", "webp", "avif", "bmp"):
        path = dest_dir / ("%s.%s" % (stem, ext))
        try:
            if path.is_file() and path.stat().st_size >= _IMAGE_MIN_BYTES:
                return path
        except OSError:
            continue
    return None


def _download_one(
    session: requests.Session,
    url: str,
    headers: Mapping[str, str],
    dest_dir: Path,
    key: str,
    deadline: float,
) -> tuple[Optional[str], str]:
    """下载单图，返回 (filename, 错误信息)。最多尝试 3 次（重试 2 次）。"""
    stem = _safe_segment(key, "image")
    existing = _existing_image(dest_dir, stem)
    if existing is not None:
        return existing.name, ""
    last_error = "下载失败"
    for attempt in range(3):
        remaining = deadline - time.monotonic()
        if remaining < 2.5:
            return None, "超过来源时间预算，已停止下载"
        response: Optional[requests.Response] = None
        tmp_path: Optional[str] = None
        try:
            _crawl_policy.wait_for_slot(url)
            response = session.get(
                url,
                headers=dict(headers),
                timeout=(min(8.0, remaining), min(30.0, max(3.0, remaining))),
                stream=True,
                allow_redirects=True,
            )
            status = response.status_code
            if status == 200:
                content_type = response.headers.get("Content-Type", "")
                fd, tmp_path = tempfile.mkstemp(prefix=".dl-", suffix=".part", dir=str(dest_dir))
                total = 0
                head = b""
                too_large = False
                with os.fdopen(fd, "wb") as handle:
                    for chunk in response.iter_content(chunk_size=64 * 1024):
                        if not chunk:
                            continue
                        total += len(chunk)
                        if total > _IMAGE_MAX_BYTES:
                            too_large = True
                            break
                        if len(head) < 64:
                            head += chunk[: 64 - len(head)]
                        handle.write(chunk)
                    handle.flush()
                response.close()
                response = None
                if too_large:
                    try:
                        os.unlink(tmp_path)
                    except OSError:
                        pass
                    tmp_path = None
                    return None, "图片超过大小上限（%dMB）" % (_IMAGE_MAX_BYTES // (1024 * 1024))
                if total < _IMAGE_MIN_BYTES:
                    raise RuntimeError("图片过小（%d 字节，需 ≥5KB）" % total)
                low_head = head.lstrip().lower()
                if low_head.startswith((b"<!doctype", b"<html", b"<?xml", b"<head", b"<body")):
                    raise RuntimeError("返回内容不是有效图片（疑似 HTML/文本）")
                ext = _image_extension(head, content_type)
                if ext is None:
                    raise RuntimeError("返回内容不是有效图片（文件头无法识别）")
                target = dest_dir / ("%s.%s" % (stem, ext))
                os.replace(tmp_path, str(target))
                tmp_path = None
                return target.name, ""
            if status in _RETRY_STATUS:
                raise RuntimeError("HTTP %d" % status)
            return None, "HTTP %d" % status
        except Exception as exc:  # noqa: BLE001 - 单图失败不拖垮整批
            last_error = str(exc)[:180] or type(exc).__name__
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
            time.sleep(0.6 * (attempt + 1))
    return None, last_error


def _download_candidates(
    candidates: list[dict[str, Any]],
    dest_dir: Path,
    artist_dir: str,
    headers: Mapping[str, str],
    limit: int,
    deadline: float,
    label: str,
    reporter: Any,
    phase: str,
) -> tuple[list[dict[str, Any]], list[str]]:
    """并发下载，按候选顺序返回最多 limit 个 work；失败写入 errors。"""
    if not candidates:
        return [], []
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return [], ["%s：创建图片目录失败：%s" % (label, exc)]
    total = len(candidates)
    _emit(reporter, phase, 0, min(total, limit + 2), "%s：下载图片 0/%d" % (label, min(total, limit + 2)))
    session = requests.Session()
    session.headers.update({"User-Agent": _UA_DESKTOP})

    def task(candidate: dict[str, Any]) -> tuple[Optional[str], str]:
        return _download_one(
            session,
            str(candidate.get("original_url") or ""),
            headers,
            dest_dir,
            str(candidate.get("key") or "image"),
            deadline,
        )

    results: list[tuple[Optional[str], str]] = []
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=_DOWNLOAD_WORKERS) as pool:
            futures = [pool.submit(task, candidate) for candidate in candidates]
            for future in futures:
                try:
                    results.append(future.result())
                except Exception as exc:  # noqa: BLE001
                    results.append((None, str(exc)[:160] or type(exc).__name__))
    except Exception as exc:  # noqa: BLE001
        return [], ["%s：图片下载调度异常：%s" % (label, str(exc)[:160])]
    finally:
        try:
            session.close()
        except Exception:
            pass

    works: list[dict[str, Any]] = []
    errors: list[str] = []
    for index, (filename, error) in enumerate(results):
        candidate = candidates[index]
        if filename:
            if len(works) >= limit:
                continue
            rel = "images/crawler/%s/%s" % (artist_dir, filename)
            work = dict(candidate)
            work["image"] = rel
            work["thumb"] = rel
            works.append(work)
            _emit(reporter, phase, len(works), min(total, limit + 2), "%s：下载图片 %d/%d" % (label, len(works), min(total, limit + 2)))
        else:
            errors.append("%s图片下载失败（%s）：%s" % (label, candidate.get("key"), error or "下载失败"))
    if len(errors) > 6:
        errors = errors[:6] + ["%s：另有 %d 张图片下载失败" % (label, len(errors) - 6)]
    return works, errors


# ---------------------------------------------------------------------------
# 米画师：原生 Chrome + CDP（临时 profile），失败回退 --dump-dom
# ---------------------------------------------------------------------------
def _find_browser(prefer_chrome: bool = True) -> Optional[str]:
    env_names = ["CHROME_PATH", "CHROME_BIN", "GOOGLE_CHROME_PATH"]
    if not prefer_chrome:
        env_names.append("EDGE_PATH")
    for name in env_names:
        value = os.environ.get(name, "").strip().strip('"')
        if value and Path(value).is_file():
            return value
    local_app = os.environ.get("LOCALAPPDATA", "")
    candidates = list(_CHROME_CANDIDATES)
    if local_app:
        candidates.append(os.path.join(local_app, r"Google\Chrome\Application\chrome.exe"))
    candidates.extend(_EDGE_CANDIDATES)
    for candidate in candidates:
        try:
            if candidate and Path(candidate).is_file():
                return candidate
        except OSError:
            continue
    return None


def _kill_process_tree(proc: Optional[subprocess.Popen], cdp: Any = None) -> None:
    if cdp is not None:
        try:
            cdp.call("Browser.close", timeout=2.0)
        except Exception:
            pass
    if proc is None:
        return
    try:
        proc.terminate()
    except Exception:
        pass
    try:
        proc.wait(timeout=2)
    except Exception:
        pass
    if proc.poll() is None:
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=8,
            )
        except Exception:
            pass


class _CdpSession:
    """极简 CDP 客户端：命令响应等待期间把事件放入队列，避免丢失网络事件。"""

    def __init__(self, ws_url: str) -> None:
        import websocket  # type: ignore

        self._ws = websocket.create_connection(ws_url, timeout=8, suppress_origin=True)
        self._next_id = 0
        self._events: deque[dict[str, Any]] = deque()

    def call(self, method: str, params: Optional[dict[str, Any]] = None, timeout: float = 10.0) -> dict[str, Any]:
        self._next_id += 1
        mid = self._next_id
        self._ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self._ws.settimeout(max(0.05, min(0.5, end - time.monotonic())))
            try:
                raw = self._ws.recv()
            except Exception:
                continue
            try:
                message = json.loads(raw)
            except Exception:
                continue
            if message.get("id") == mid:
                if "error" in message:
                    raise RuntimeError(str(message.get("error"))[:200])
                return message.get("result") or {}
            if "method" in message:
                self._events.append(message)
        raise TimeoutError("CDP %s 超时" % method)

    def next_event(self, timeout: float = 0.4) -> Optional[dict[str, Any]]:
        if self._events:
            return self._events.popleft()
        self._ws.settimeout(timeout)
        try:
            raw = self._ws.recv()
        except Exception:
            return None
        try:
            message = json.loads(raw)
        except Exception:
            return None
        if "method" in message:
            return message
        return None

    def close(self) -> None:
        try:
            self.call("Browser.close", timeout=1.5)
        except Exception:
            pass
        try:
            self._ws.close()
        except Exception:
            pass


def _free_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])
    finally:
        sock.close()


def _cdp_page_target(port: int, deadline: float) -> Optional[dict[str, Any]]:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    while time.monotonic() < deadline:
        try:
            with opener.open("http://127.0.0.1:%d/json" % port, timeout=1.5) as response:
                targets = json.loads(response.read().decode("utf-8", "replace"))
            pages = [t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
            if pages:
                return pages[0]
        except Exception:
            pass
        time.sleep(0.2)
    return None


def _mihuashi_api_kind(url: str) -> Optional[str]:
    try:
        parsed = urllib.parse.urlparse(url)
        host = (parsed.hostname or "").lower()
        path = parsed.path.rstrip("/")
    except Exception:
        return None
    if (host == "mihuashi.com" or host.endswith(".mihuashi.com")) is False:
        return None
    if not path.startswith("/api/"):
        return None
    if re.search(r"/api/v1/users/\d+$", path):
        return "user"
    if re.search(r"/api/v1/users/\d+/artworks$", path):
        return "artworks"
    if re.search(r"/api/v1/users/\d+/exhibition_taggings/configurable$", path):
        return "tags"
    return None


def _integrate_mihuashi_payload(
    kind: str,
    url: str,
    body: str,
    state: dict[str, Any],
) -> None:
    try:
        payload = json.loads(body)
    except Exception:
        return
    if not isinstance(payload, dict):
        return
    if kind == "user":
        user = payload.get("user")
        if isinstance(user, dict):
            state["user"] = user
    elif kind == "tags":
        tags = payload.get("tags") or payload.get("exhibition_taggings") or []
        if isinstance(tags, list):
            state["config_tags"] = tags
    elif kind == "artworks":
        artworks = payload.get("artworks")
        if not isinstance(artworks, list):
            return
        try:
            page = int((urllib.parse.parse_qs(urllib.parse.urlparse(url).query).get("page") or ["999"])[0])
        except Exception:
            page = 999
        state["total_pages"] = payload.get("total_pages", state.get("total_pages"))
        for pos, art in enumerate(artworks):
            if not isinstance(art, dict):
                continue
            art_id = art.get("id")
            if art_id is None:
                continue
            art_id = str(art_id)
            if art_id not in state["artworks"]:
                state["artworks"][art_id] = (page, pos, art)
        state["artwork_pages"].add(page)


def _eval_mihuashi_dom(cdp: _CdpSession) -> dict[str, Any]:
    expression = """({
      title: document.title || '',
      url: location.href || '',
      imgs: Array.from(document.querySelectorAll('img')).map(function (i) {
        return {src: i.currentSrc || i.src || '', alt: i.alt || ''};
      }).filter(function (x) { return x.src; }),
      text: (document.body ? document.body.innerText : '').slice(0, 1500)
    })"""
    try:
        result = cdp.call(
            "Runtime.evaluate",
            {"expression": expression, "returnByValue": True},
            timeout=6.0,
        )
        value = (result.get("result") or {}).get("value")
        if isinstance(value, dict):
            return value
    except Exception:
        pass
    return {}


def _capture_mihuashi_cdp(
    chrome: str,
    profile_url: str,
    limit: int,
    deadline: float,
    cookie: str = "",
) -> tuple[dict[str, Any], str]:
    """原生 Chrome CDP 捕获；仅有 cookie 时注入 www.mihuashi.com host-only Cookie。"""
    state: dict[str, Any] = {
        "user": None, "artworks": {}, "artwork_pages": set(), "total_pages": None,
        "config_tags": [], "dom": {}, "cdp_error": "", "auth_cookie_applied": 0,
    }
    profile_dir = tempfile.mkdtemp(prefix="mhs_crawler_cdp_")
    proc: Optional[subprocess.Popen] = None
    cdp: Optional[_CdpSession] = None
    error = ""
    try:
        port = _free_port()
        args = [
            chrome, "--headless=new", "--disable-gpu", "--no-sandbox",
            "--disable-dev-shm-usage", "--hide-scrollbars",
            "--remote-debugging-port=%d" % port, "--remote-allow-origins=*",
            "--user-data-dir=" + profile_dir, "--window-size=1400,2000",
            "--no-first-run", "--no-default-browser-check", "about:blank",
        ]
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.Popen(
            args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
        )
        target = _cdp_page_target(port, min(deadline, time.monotonic() + 12.0))
        if not target:
            error = "原生 Chrome CDP 启动超时（未找到 page target）"
            return state, error
        try:
            cdp = _CdpSession(str(target["webSocketDebuggerUrl"]))
        except Exception as exc:  # noqa: BLE001
            error = "连接 Chrome CDP 失败：%s" % (str(exc)[:160] or type(exc).__name__)
            return state, error
        try:
            cdp.call("Network.enable", {"maxTotalBufferSize": 50 * 1024 * 1024, "maxResourceBufferSize": 20 * 1024 * 1024}, timeout=6.0)
            cdp.call("Network.setCacheDisabled", {"cacheDisabled": True}, timeout=4.0)
            if cookie:
                state["auth_cookie_applied"] = _mihuashi_apply_cookies(cdp, cookie)
            cdp.call("Page.enable", timeout=4.0)
            cdp.call("Page.navigate", {"url": profile_url}, timeout=8.0)
        except Exception as exc:  # noqa: BLE001
            error = "Chrome CDP 初始化页面失败：%s" % (str(exc)[:160] or type(exc).__name__)
            return state, error
        pending: dict[str, dict[str, Any]] = {}
        loaded = False
        last_api_at: Optional[float] = None
        first_api_at: Optional[float] = None
        first_art_at: Optional[float] = None
        while time.monotonic() < deadline:
            artworks = state["artworks"]
            # 已有足够候选时等到 API 空闲 2.5s；候选不足则多等一轮自动加载（最多 4.5s）。
            if loaded and artworks and last_api_at is not None:
                idle = time.monotonic() - last_api_at
                need_more = len(artworks) < (limit + 6) and len(artworks) < 30
                if idle >= (4.5 if need_more else 2.5):
                    break
            if loaded and not artworks and last_api_at is not None and time.monotonic() - last_api_at > 3.0:
                # 页面 API 已空闲但仍未捕获作品列表，给一点时间后结束（随后回退 DOM）。
                break
            if loaded and not artworks and first_api_at is not None and time.monotonic() - first_api_at > 25.0:
                break
            message = cdp.next_event(0.4)
            if not message:
                continue
            method = message.get("method")
            params = message.get("params") or {}
            if method == "Network.responseReceived":
                request_id = params.get("requestId")
                response = params.get("response") or {}
                url = str(response.get("url") or "")
                kind = _mihuashi_api_kind(url)
                if kind is not None and request_id:
                    pending[request_id] = {
                        "url": url, "status": response.get("status"),
                        "mime": response.get("mimeType"), "kind": kind,
                    }
            elif method == "Network.loadingFinished":
                request_id = params.get("requestId")
                info = pending.pop(request_id, None) if request_id else None
                if info and info.get("status") == 200:
                    body = ""
                    try:
                        result = cdp.call("Network.getResponseBody", {"requestId": request_id}, timeout=6.0)
                        body = str(result.get("body") or "")
                        if result.get("base64Encoded"):
                            import base64
                            body = base64.b64decode(body).decode("utf-8", "replace")
                    except Exception:
                        body = ""
                    if body:
                        now = time.monotonic()
                        first_api_at = first_api_at or now
                        last_api_at = now
                        _integrate_mihuashi_payload(info["kind"], info["url"], body, state)
                        if info["kind"] == "artworks" and state["artworks"]:
                            first_art_at = first_art_at or now
            elif method == "Network.loadingFailed":
                request_id = params.get("requestId")
                if request_id:
                    pending.pop(request_id, None)
            elif method == "Page.loadEventFired":
                loaded = True
                if first_art_at is None:
                    first_art_at = time.monotonic()
            # 页面因资源较慢导致 load 很晚时，仍需在 API 完整后收尾
            if (not loaded) and state["artworks"] and last_api_at is not None:
                if time.monotonic() - last_api_at >= 5.0 and time.monotonic() - first_api_at > 12.0:
                    break
        # 给渲染/懒加载一点收尾时间，再取 DOM 作为回退与标题来源
        try:
            state["dom"] = _eval_mihuashi_dom(cdp)
        except Exception:
            state["dom"] = {}
        return state, error
    except Exception as exc:  # noqa: BLE001
        error = "米画师浏览器捕获异常：%s" % (str(exc)[:180] or type(exc).__name__)
        return state, error
    finally:
        _kill_process_tree(proc, cdp)
        try:
            if cdp is not None:
                cdp.close()
        except Exception:
            pass
        time.sleep(0.3)
        shutil.rmtree(profile_dir, ignore_errors=True)


def _cookie_pairs(cookie_header: str) -> list[tuple[str, str]]:
    """把 Cookie 请求头拆成 (name, value) 列表；拒绝控制字符/空名，不记录原值。"""
    pairs: list[tuple[str, str]] = []
    for part in str(cookie_header or "").split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        name, value = part.split("=", 1)
        name = name.strip()
        value = value.strip()
        if not name:
            continue
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in name + value):
            continue
        pairs.append((name, value))
    return pairs


def _mihuashi_apply_cookies(cdp: Any, cookie_header: str) -> int:
    """通过 CDP Network.setCookie 为 www.mihuashi.com 设置 host-only Cookie；返回成功数。"""
    applied = 0
    for name, value in _cookie_pairs(cookie_header):
        try:
            cdp.call(
                "Network.setCookie",
                {
                    "name": name,
                    "value": value,
                    "url": "https://www.mihuashi.com/",
                    "path": "/",
                },
                timeout=4.0,
            )
            applied += 1
        except Exception:
            continue
    return applied


def _dump_dom_mihuashi(chrome: str, profile_url: str, deadline: float) -> tuple[str, str]:
    """回退：--dump-dom --virtual-time-budget 拿匿名渲染 HTML。返回 (html, error)。"""
    remaining = deadline - time.monotonic()
    if remaining < 6.0:
        return "", "剩余时间不足以执行 DOM 回退"
    profile_dir = tempfile.mkdtemp(prefix="mhs_crawler_dom_")
    try:
        args = [
            chrome, "--headless=new", "--disable-gpu", "--no-sandbox",
            "--disable-dev-shm-usage", "--hide-scrollbars",
            "--user-data-dir=" + profile_dir, "--window-size=1400,2000",
            "--no-first-run", "--no-default-browser-check",
            "--virtual-time-budget=25000", "--dump-dom", profile_url,
        ]
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=max(5.0, min(36.0, remaining - 1.0)),
            creationflags=creationflags,
        )
        html = (proc.stdout or b"").decode("utf-8", "replace")
        if not html.strip():
            return "", "DOM 回退未返回内容（退出码 %s）" % proc.returncode
        return html, ""
    except subprocess.TimeoutExpired:
        return "", "DOM 回退超时"
    except Exception as exc:  # noqa: BLE001
        return "", "DOM 回退失败：%s" % (str(exc)[:150] or type(exc).__name__)
    finally:
        shutil.rmtree(profile_dir, ignore_errors=True)


def _strip_mihuashi_suffix(url: str) -> str:
    raw = str(url or "").strip()
    if raw.startswith("//"):
        raw = "https:" + raw
    # CDN 缩略/裁切后缀形如 !artwork.square / !artwork.square.vertical
    return re.sub(r"!artwork(?:\.[A-Za-z0-9_-]+)*$", "", raw)


def _mihuashi_dom_records(dom: Mapping[str, Any]) -> list[dict[str, str]]:
    records: list[dict[str, str]] = []
    seen: set[str] = set()
    imgs = dom.get("imgs")
    if not isinstance(imgs, list):
        return records
    for item in imgs:
        if isinstance(item, Mapping):
            src = str(item.get("src") or "")
            alt = str(item.get("alt") or "")
        else:
            src, alt = str(item or ""), ""
        src = _html_mod.unescape(src).strip()
        if not src or "artwork" not in src:
            continue
        original = _strip_mihuashi_suffix(src)
        if not original.startswith(("http://", "https://")) or original in seen:
            continue
        seen.add(original)
        records.append({"url": original, "alt": alt})
    return records


def _mihuashi_dom_records_from_html(html_text: str) -> list[dict[str, str]]:
    records: list[dict[str, str]] = []
    seen: set[str] = set()
    for match in re.finditer(r"<img\b[^>]*>", html_text or "", re.I):
        tag = match.group(0)
        src_match = re.search(r"""\bsrc\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""", tag, re.I)
        if not src_match:
            continue
        src = _html_mod.unescape(next((g for g in src_match.groups() if g is not None), "")).strip()
        if not src or "artwork" not in src:
            continue
        original = _strip_mihuashi_suffix(src)
        if not original.startswith(("http://", "https://")) or original in seen:
            continue
        seen.add(original)
        alt_match = re.search(r"""\balt\s*=\s*(?:"([^"]*)"|'([^']*)')""", tag, re.I)
        alt = _html_mod.unescape(next((g for g in alt_match.groups() if g is not None), "")) if alt_match else ""
        records.append({"url": original, "alt": alt})
    return records


def _mihuashi_author_from_title(title: str) -> str:
    clean = _clean_text(title)
    clean = re.sub(r"\s*-\s*米画师.*$", "", clean).strip()
    clean = re.sub(r"\s*的主页$", "", clean).strip()
    return clean[:80]


def _mihuashi_artworks(state: Mapping[str, Any]) -> list[dict[str, Any]]:
    entries = list((state.get("artworks") or {}).values())
    entries.sort(key=lambda entry: (entry[0], entry[1]))
    return [entry[2] for entry in entries]


def _mihuashi_media_items(art: Mapping[str, Any]) -> list[dict[str, Any]]:
    """兼容单 media dict / media 列表；返回 [{url,width,height}]。"""
    items: list[dict[str, Any]] = []
    media = art.get("media")
    candidates: list[Any] = []
    if isinstance(media, list):
        candidates.extend(media)
    elif isinstance(media, Mapping):
        candidates.append(media)
    if not candidates:
        candidates.append({"url": art.get("url"), "width": art.get("width"), "height": art.get("height")})
    for item in candidates:
        if not isinstance(item, Mapping):
            continue
        url = _strip_mihuashi_suffix(str(item.get("url") or item.get("poster_url") or ""))
        if not url.startswith(("http://", "https://")):
            continue
        width = item.get("width", art.get("width"))
        height = item.get("height", art.get("height"))
        try:
            width = int(width or 0)
        except Exception:
            width = 0
        try:
            height = int(height or 0)
        except Exception:
            height = 0
        items.append({"url": url, "width": width, "height": height})
    return items


def _mihuashi_tags(art: Mapping[str, Any]) -> list[str]:
    tags: list[str] = []
    seen: set[str] = set()
    raw_tags = art.get("tags")
    if isinstance(raw_tags, list):
        for tag in raw_tags:
            if isinstance(tag, Mapping):
                name = tag.get("name") or tag.get("tag_name")
            else:
                name = tag
            text = _clean_text(name)
            if text and text.casefold() not in seen:
                seen.add(text.casefold())
                tags.append(text)
    return tags


def crawl_mihuashi(
    client: Any,
    targets: list[str],
    artist_id: str,
    media_dir: Any,
    safe_mode: bool = True,
    limit: int = 10,
    reporter: Any = None,
) -> tuple[list[dict[str, Any]], list[str], str, bool]:
    """抓取米画师公开画师主页作品（原生无头 Chrome/CDP，回退 DOM）。

    返回 ``(works, errors, note, partial)``；不抛异常、不伪造数据。
    若 Chrome 桥同步了米画师 Cookie，仅注入 www.mihuashi.com 的 host-only Cookie。
    """
    start = time.monotonic()
    deadline = start + _SOURCE_BUDGET
    phase = "mihuashi"
    label = "米画师"
    works_all: list[dict[str, Any]] = []
    errors: list[str] = []
    notes: list[str] = []
    used_dom_fallback = False
    limited_more = False
    safe_skipped = 0
    mhs_cookie, _mhs_source, mhs_auth_label = _crawler_auth.site_cookie_mode("mihuashi")
    mhs_cookie_applied_any = False
    try:
        want_limit = _coerce_limit(limit)
        artist_key = _safe_segment(artist_id, "unknown")
        media_root = Path(media_dir)
        dest_dir = media_root / "crawler" / artist_key
        chrome = _find_browser()
        parsed_targets: list[str] = []
        seen_targets: set[str] = set()
        raw_targets = list(targets or [])
        for raw in raw_targets:
            target_id, error = _parse_mihuashi_target(raw)
            if error:
                errors.append(error)
                continue
            if target_id and target_id not in seen_targets:
                seen_targets.add(target_id)
                parsed_targets.append(target_id)
        if not parsed_targets:
            if not errors:
                errors.append("没有可抓取的米画师目标：请输入数字画师 ID 或 /profiles/<id> 主页链接")
            return works_all, errors, "；".join(notes), True

        if chrome is None:
            msg = "未找到本机 Chrome（或 Edge），无法渲染米画师主页；请安装本机 Chrome 或设置 CHROME_PATH 环境变量后重试（当前认证：%s）" % mhs_auth_label
            errors.append(msg)
            return works_all, errors, msg, True
        try:
            import websocket  # type: ignore  # noqa: F401
            cdp_available = True
        except Exception:
            cdp_available = False

        for target_id in parsed_targets:
            if len(works_all) >= want_limit:
                break
            if deadline - time.monotonic() < 8.0:
                errors.append("米画师：超过来源 90 秒时间预算，画师 %s 等目标未抓取" % target_id)
                limited_more = True
                break
            profile_url = _MHS_PROFILE_URL % target_id
            _emit(reporter, phase, len(works_all), want_limit, "米画师：打开画师主页 %s…" % target_id)
            state: dict[str, Any] = {"artworks": {}, "user": None, "dom": {}}
            cdp_error = ""
            if cdp_available:
                state, cdp_error = _capture_mihuashi_cdp(
                    chrome, profile_url, min(want_limit, 30),
                    min(deadline - 3.0, time.monotonic() + 45.0),
                    cookie=mhs_cookie,
                )
                if int(state.get("auth_cookie_applied") or 0) > 0:
                    mhs_cookie_applied_any = True
            else:
                cdp_error = "未安装 websocket-client，跳过原生 CDP"
            arts = _mihuashi_artworks(state)
            user = state.get("user") if isinstance(state.get("user"), dict) else {}
            dom = state.get("dom") if isinstance(state.get("dom"), dict) else {}
            dom_imgs = _mihuashi_dom_records(dom)
            full_pages = state.get("artwork_pages") or set()
            total_pages = state.get("total_pages")

            author = _clean_text(user.get("name")) or _mihuashi_author_from_title(str(dom.get("title") or "")) or ("米画师画师 %s" % target_id)
            candidates: list[dict[str, Any]] = []
            source_mode = "api"
            if arts:
                for art in arts:
                    art_id = str(art.get("id") or "").strip()
                    if not art_id:
                        continue
                    title = _clean_text(art.get("description")) or ("%s 的米画师作品 %s" % (author, art_id))
                    tags = _mihuashi_tags(art)
                    if safe_mode and _is_sensitive(" ".join([title] + tags)):
                        safe_skipped += 1
                        continue
                    media_items = _mihuashi_media_items(art)
                    page_count = max(1, len(media_items))
                    created_at = _parse_created_at(art.get("created_at"))
                    try:
                        likes = int(art.get("likes_count") or 0)
                    except Exception:
                        likes = 0
                    for media_index, media_item in enumerate(media_items, start=1):
                        if len(candidates) >= want_limit + 2:
                            break
                        if page_count > 1:
                            key = "mihuashi_%s_%d" % (_safe_segment(art_id), media_index)
                            work_id = "%s_%d" % (art_id, media_index)
                        else:
                            key = "mihuashi_%s" % _safe_segment(art_id)
                            work_id = art_id
                        candidates.append({
                            "key": key,
                            "work_id": work_id,
                            "source": "mihuashi",
                            "title": title,
                            "url": "https://www.mihuashi.com/artworks/%s" % art_id,
                            "original_url": media_item["url"],
                            "author": author,
                            "tags": tags,
                            "created_at": created_at,
                            "rating": "safe",
                            "likes": likes,
                            "width": media_item["width"],
                            "height": media_item["height"],
                            "page_count": page_count,
                            "media_index": media_index,
                        })
                    if len(candidates) >= want_limit + 2:
                        break
                if not candidates and safe_skipped:
                    notes.append("米画师：安全模式按文案/标签过滤了 %d 件疑似敏感作品，未留下可抓取作品" % safe_skipped)
            if not candidates and not (safe_skipped and arts):
                # 回退一：CDP 没有拿到作品时的渲染 DOM（CDP 中已有的 DOM 或 --dump-dom）
                dom_records = dom_imgs
                if not dom_records and deadline - time.monotonic() > 8.0:
                    html_text, dump_error = _dump_dom_mihuashi(chrome, profile_url, min(deadline - 4.0, time.monotonic() + 42.0))
                    if html_text:
                        dom_records = _mihuashi_dom_records_from_html(html_text)
                        title_match = re.search(r"<title[^>]*>(.*?)</title>", html_text, re.I | re.S)
                        if title_match and not author.startswith("米画师画师"):
                            pass
                        if not author or author == "米画师画师 %s" % target_id:
                            author = _mihuashi_author_from_title(_clean_text(title_match.group(1))) if title_match else author
                    elif dump_error and not cdp_error:
                        cdp_error = dump_error
                if dom_records:
                    used_dom_fallback = True
                    if cdp_error:
                        notes.append("米画师：结构化 API 捕获失败（%s），已回退渲染 DOM，仅能读取作品图片，缺少作品 ID/标签/点赞/时间/尺寸" % cdp_error)
                    else:
                        notes.append("米画师：未捕获到结构化作品 API，已回退渲染 DOM，仅能读取作品图片，缺少作品 ID/标签/点赞/时间/尺寸")
                    for index, record in enumerate(dom_records, start=1):
                        if len(candidates) >= want_limit + 2:
                            break
                        url = record["url"]
                        digest = __import__("hashlib").sha1(url.encode("utf-8")).hexdigest()[:14]
                        alt_title = _clean_text(record.get("alt"))
                        title = alt_title or ("%s 的米画师作品" % author)
                        if safe_mode and _is_sensitive(title):
                            safe_skipped += 1
                            continue
                        candidates.append({
                            "key": "mihuashi_dom_%s" % digest,
                            "work_id": "dom_%s" % digest,
                            "source": "mihuashi",
                            "title": title,
                            "url": profile_url,
                            "original_url": url,
                            "author": author,
                            "tags": [],
                            "created_at": "",
                            "rating": "safe",
                            "likes": 0,
                            "width": 0,
                            "height": 0,
                            "page_count": 1,
                            "media_index": 1,
                        })
            if not candidates:
                if safe_skipped and not arts:
                    notes.append("米画师：安全模式过滤了 %d 张疑似敏感图片，未留下可抓取作品" % safe_skipped)
                reason = cdp_error or "未获取到作品列表"
                errors.append(
                    "米画师画师 %s：%s；可能是页面未渲染出作品、画师 ID 不存在/已隐藏，或站点反爬/登录态限制（当前认证：%s）"
                    % (target_id, reason, ("Chrome 登录态 Cookie" if mhs_cookie_applied_any else mhs_auth_label))
                )
                continue
            if not arts and not used_dom_fallback:
                source_mode = "dom"
            if source_mode == "api":
                if total_pages is not None:
                    try:
                        total_pages_int = int(total_pages)
                    except Exception:
                        total_pages_int = 0
                    if full_pages and total_pages_int > max(full_pages) and len(candidates) < want_limit:
                        limited_more = True
            # 图片请求头：CDN 实测不校验 Referer，仍带站点 Referer 作为礼貌标识
            dl_headers = dict(_MHS_UA_HEADERS)
            dl_headers.update({
                "Referer": profile_url,
                "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
            })
            remaining_slots = want_limit - len(works_all)
            target_limit = min(remaining_slots, want_limit)
            # 严格不下载超过 limit 的候选图（每张图都会落盘，不能多下）。
            target_candidates = candidates[:target_limit]
            target_works, dl_errors = _download_candidates(
                target_candidates, dest_dir, artist_key, dl_headers, target_limit,
                deadline, label, reporter, phase,
            )
            errors.extend(dl_errors)
            if not target_works and target_candidates:
                errors.append("米画师画师 %s：候选图片全部下载失败，未产出作品" % target_id)
            works_all.extend(target_works)
            if len(works_all) >= want_limit:
                break

        # 汇总说明与 partial
        if mhs_cookie and mhs_cookie_applied_any:
            notes.insert(
                0,
                "米画师：已使用 %s（CDP 仅为 www.mihuashi.com 设置 host-only Cookie；图片 CDN 下载保持匿名）。"
                % mhs_auth_label,
            )
        elif mhs_cookie:
            notes.insert(
                0,
                "米画师：检测到 %s，但未能通过 CDP 注入登录 Cookie；实际请求按匿名回退，不伪造成功。"
                % mhs_auth_label,
            )
        else:
            notes.insert(0, "米画师：%s；保持匿名临时 Chrome profile。" % mhs_auth_label)
        if works_all:
            if used_dom_fallback:
                notes.append("米画师：DOM 回退模式下作品 ID 由图片地址生成，缺少标签/点赞/创建时间/尺寸，且可能只含首屏加载的作品；DOM 回退路径不携带登录 Cookie（匿名）")
            else:
                notes.append("米画师：仅抓取公开主页展示的作品，按每图一件计；最多 %d 张" % want_limit)
            if safe_mode:
                notes.append("米画师没有公开的统一 NSFW 标记，安全模式仅按作品文案与标签敏感词过滤，无法保证识别未标注的敏感内容")
            elif not safe_mode:
                notes.append("未启用安全模式；接口无统一 NSFW 标记，rating=safe 仅表示未做内容风险判定")
        elif errors:
            if not notes:
                notes.append("米画师未返回可抓取作品；本模块不伪造数据")
        else:
            notes.append("米画师：未获取到带图作品（可能没有公开作品或被安全模式过滤）")
        partial = bool(errors) or used_dom_fallback or limited_more or (bool(works_all) and len(works_all) < want_limit)
        if works_all:
            _emit(reporter, phase, len(works_all), len(works_all), "米画师：完成 %d 件作品" % len(works_all) + ("（%d 条错误）" % len(errors) if errors else ""))
        else:
            _emit(reporter, phase, 0, 0, "米画师：未获取到可用作品")
        return works_all, errors, "；".join(dict.fromkeys(text for text in notes if text)), partial
    except Exception as exc:  # noqa: BLE001 - 单来源异常不拖垮整次抓取
        errors.append("米画师抓取异常：%s" % (str(exc)[:200] or type(exc).__name__))
        try:
            _emit(reporter, phase, 0, 0, "米画师：抓取异常")
        except Exception:
            pass
        return works_all, errors, "；".join(notes) or "米画师抓取异常，未完成；未伪造数据", True


# ---------------------------------------------------------------------------
# 微博：Playwright 无头 Chrome 匿名访客 Cookie → 公开移动端 getIndex
# ---------------------------------------------------------------------------
def _weibo_clean_cookie_header(cookies: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for cookie in cookies or []:
        try:
            name = str(cookie.get("name") or "").strip()
            value = str(cookie.get("value") or "")
            domain = str(cookie.get("domain") or "").lstrip(".").lower()
        except Exception:
            continue
        if not name or "weibo.cn" not in domain:
            continue
        parts.append("%s=%s" % (name, value))
    return "; ".join(parts)


def _weibo_seed_cookies(ctx: Any, cookie_header: str) -> int:
    """把 Chrome 微博 Cookie 写入浏览器上下文（仅 m.weibo.cn host-only）；返回注入数。"""
    items = [
        {"name": name, "value": value, "url": "https://m.weibo.cn/", "path": "/"}
        for name, value in _cookie_pairs(cookie_header)
    ]
    if not items:
        return 0
    try:
        ctx.add_cookies(items)
        return len(items)
    except Exception:
        added = 0
        for item in items:
            try:
                ctx.add_cookies([item])
                added += 1
            except Exception:
                continue
        return added


def _weibo_merge_cookie_headers(
    chrome_cookie: str,
    ctx_cookies: list[dict[str, Any]],
) -> str:
    """合并 Chrome 微博 Cookie 与浏览器上下文 Cookie；Chrome 同名项优先，仅取微博域。"""
    ordered: dict[str, str] = {}
    for name, value in _cookie_pairs(chrome_cookie):
        ordered.setdefault(name, value)
    for cookie in ctx_cookies or []:
        try:
            name = str(cookie.get("name") or "").strip()
            value = str(cookie.get("value") or "")
            domain = str(cookie.get("domain") or "").lstrip(".").lower()
        except Exception:
            continue
        if not name or "weibo.cn" not in domain:
            continue
        if name not in ordered:
            ordered[name] = value
    return "; ".join("%s=%s" % (name, value) for name, value in ordered.items())


def _weibo_tags(mblog: Mapping[str, Any]) -> list[str]:
    tags: list[str] = []
    seen: set[str] = set()

    def add(raw: Any) -> None:
        text = _clean_text(raw).strip("# ").strip()
        if text and len(text) <= 60 and text.casefold() not in seen:
            seen.add(text.casefold())
            tags.append(text)

    darwin = mblog.get("darwin_tags")
    if isinstance(darwin, list):
        for tag in darwin:
            if isinstance(tag, Mapping):
                add(tag.get("tag_name") or tag.get("name") or tag.get("tag"))
            elif isinstance(tag, str):
                add(tag)
    text = str(mblog.get("text") or "")
    for match in re.finditer(r"#([^#\r\n]{1,40}?)#", text):
        add(match.group(1))
    return tags


def _weibo_candidates_from_payload(
    payload: Mapping[str, Any],
    uid: str,
    limit: int,
    safe_mode: bool,
    stats: dict[str, int],
) -> list[dict[str, Any]]:
    data = payload.get("data") if isinstance(payload, Mapping) else None
    if not isinstance(data, Mapping):
        return []
    cards = data.get("cards")
    if not isinstance(cards, list):
        return []
    candidates: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    for card in cards:
        if not isinstance(card, Mapping):
            continue
        mblog = card.get("mblog")
        if not isinstance(mblog, Mapping):
            continue
        # 只取原创带图微博；转发（retweeted_status）与无图/视频贴跳过
        if isinstance(mblog.get("retweeted_status"), Mapping) and mblog.get("retweeted_status"):
            stats["retweets"] += 1
            continue
        pics = mblog.get("pics")
        if not isinstance(pics, list) or not pics:
            stats["no_media"] += 1
            continue
        mid = str(mblog.get("mid") or mblog.get("id") or "").strip()
        if not mid:
            continue
        user = mblog.get("user") if isinstance(mblog.get("user"), Mapping) else {}
        author = _clean_text(user.get("screen_name")) or ("微博用户 %s" % uid)
        raw_text = str(mblog.get("text") or "")
        title = _clean_text(raw_text) or ("%s 的微博" % author)
        tags = _weibo_tags(mblog)
        if safe_mode and _is_sensitive(" ".join([title] + tags)):
            stats["safe_skipped"] += 1
            continue
        created_at = _parse_created_at(mblog.get("created_at"))
        try:
            likes = int(mblog.get("attitudes_count") or 0)
        except Exception:
            likes = 0
        if mblog.get("isLongText"):
            stats["long_text"] += 1
        # 过滤明显非图片的媒体页（视频贴通常无 pics；此处再按 URL/扩展兜底）
        pic_total = 0
        planned: list[tuple[int, dict[str, Any], str, str, int, int]] = []
        for pic in pics:
            if not isinstance(pic, Mapping):
                continue
            large = pic.get("large") if isinstance(pic.get("large"), Mapping) else {}
            original_url = str(large.get("url") or pic.get("url") or "").strip()
            if original_url.startswith("//"):
                original_url = "https:" + original_url
            if not original_url.startswith(("http://", "https://")):
                continue
            if re.search(r"\.(mp4|m3u8|mov|flv)(?:$|\?)", original_url, re.I):
                continue
            geo = large.get("geo") if isinstance(large.get("geo"), Mapping) else {}
            if not geo and isinstance(pic.get("geo"), Mapping):
                geo = pic.get("geo")  # type: ignore[assignment]
            try:
                width = int((geo or {}).get("width") or 0)
            except Exception:
                width = 0
            try:
                height = int((geo or {}).get("height") or 0)
            except Exception:
                height = 0
            pic_total += 1
            planned.append((pic_total, dict(pic), original_url, created_at, width, height))
        if not planned:
            stats["no_media"] += 1
            continue
        page_count = len(planned)
        for media_index, _pic, original_url, created_at_value, width, height in planned:
            if len(candidates) >= limit + 2:
                break
            key = "weibo_%s_%s_%d" % (_safe_segment(uid), _safe_segment(mid), media_index)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            candidates.append({
                "key": key,
                "work_id": "%s_%d" % (mid, media_index),
                "source": "weibo",
                "title": title,
                "url": "https://m.weibo.cn/detail/%s" % mid,
                "original_url": original_url,
                "author": author,
                "tags": tags,
                "created_at": created_at_value,
                "rating": "safe",
                "likes": likes,
                "width": width,
                "height": height,
                "page_count": page_count,
                "media_index": media_index,
            })
        if len(candidates) >= limit + 2:
            break
    return candidates


def _weibo_fetch_json(page: Any, api_url: str) -> tuple[Optional[dict[str, Any]], int, str]:
    """在匿名浏览器页面内 fetch（同源、自动带访客 Cookie）。返回 (json, status, error)。"""
    script = """async (api) => {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 12000);
      try {
        const resp = await fetch(api, {credentials: 'include', signal: controller.signal,
          headers: {'Accept': 'application/json, text/plain, */*'}});
        const text = await resp.text();
        return {status: resp.status, text: text};
      } catch (e) {
        return {status: 0, error: String(e)};
      } finally {
        clearTimeout(timer);
      }
    }"""
    try:
        raw = page.evaluate(script, api_url)
        if not isinstance(raw, Mapping):
            return None, 0, "页面 fetch 返回异常"
        status = int(raw.get("status") or 0)
        if raw.get("error"):
            return None, status, str(raw.get("error"))[:180]
        text = str(raw.get("text") or "")
        try:
            data = json.loads(text)
        except Exception:
            return None, status, "返回非 JSON（%d 字节，可能为 HTML/访客验证页）" % len(text)
        if not isinstance(data, dict):
            return None, status, "返回 JSON 顶层不是对象"
        return data, status, ""
    except Exception as exc:  # noqa: BLE001
        return None, 0, "页面 fetch 异常：%s" % (str(exc)[:160] or type(exc).__name__)


def crawl_weibo(
    client: Any,
    targets: list[str],
    artist_id: str,
    media_dir: Any,
    safe_mode: bool = True,
    limit: int = 10,
    reporter: Any = None,
) -> tuple[list[dict[str, Any]], list[str], str, bool]:
    """抓取微博最近一页原创带图微博（每图一件；Chrome 登录态 Cookie 优先，匿名访客回退）。

    返回 ``(works, errors, note, partial)``；不抛异常、不伪造数据。
    只接受数字 UID 或可解析出数字 UID 的公开主页链接；/n/<昵称> 会返回清晰错误。
    """
    start = time.monotonic()
    deadline = start + _SOURCE_BUDGET
    phase = "weibo"
    label = "微博"
    works_all: list[dict[str, Any]] = []
    errors: list[str] = []
    notes: list[str] = []
    stats = {"retweets": 0, "no_media": 0, "safe_skipped": 0, "long_text": 0}
    any_page_limited = False
    wb_cookie, _wb_source, wb_auth_label = _crawler_auth.site_cookie_mode("weibo")
    wb_cookie_used = False
    if wb_cookie:
        notes.append(
            "微博：检测到 %s，将尝试写入 m.weibo.cn host-only 浏览器上下文并用于接口请求"
            "（图片 CDN 下载保持匿名）。" % wb_auth_label
        )
    else:
        notes.append("微博：%s；保持匿名访客 Cookie 回退。" % wb_auth_label)
    try:
        want_limit = _coerce_limit(limit)
        artist_key = _safe_segment(artist_id, "unknown")
        media_root = Path(media_dir)
        dest_dir = media_root / "crawler" / artist_key
        parsed_uids: list[str] = []
        seen_uids: set[str] = set()
        for raw in list(targets or []):
            uid, error = _parse_weibo_target(raw)
            if error:
                errors.append(error)
                continue
            if uid and uid not in seen_uids:
                seen_uids.add(uid)
                parsed_uids.append(uid)
        if not parsed_uids:
            if not errors:
                errors.append("没有可抓取的微博目标：请输入纯数字 UID 或 /u/<uid> 主页链接")
            return works_all, errors, "；".join(notes), True

        chrome = _find_browser()
        if chrome is None:
            msg = "未找到本机 Chrome（或 Edge），无法启动微博浏览器页面；请安装本机 Chrome 或设置 CHROME_PATH 环境变量后重试（当前认证：%s）" % wb_auth_label
            errors.append(msg)
            return works_all, errors, msg, True
        try:
            from playwright.sync_api import sync_playwright
        except Exception as exc:  # noqa: BLE001
            msg = "未安装 Playwright 或无法导入（%s），无法启动本机 Chrome 获取微博 Cookie/页面；未抓取到作品" % (str(exc)[:100] or type(exc).__name__)
            errors.append(msg)
            return works_all, errors, msg, True

        profile_dir = tempfile.mkdtemp(prefix="weibo_crawler_profile_")
        ctx = None
        playwright_cm = None
        pw = None
        visitor_ok = False
        visitor_note = ""
        try:
            playwright_cm = sync_playwright()
            pw = playwright_cm.__enter__()
            launch_timeout_ms = max(5000, min(30000, int((deadline - time.monotonic() - 15.0) * 1000)))
            _emit(reporter, phase, 0, 0, "微博：启动浏览器准备访问 m.weibo.cn…")
            ctx = pw.chromium.launch_persistent_context(
                profile_dir,
                executable_path=chrome,
                headless=True,
                args=["--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage", "--window-size=1400,2000"],
                viewport={"width": 1400, "height": 2000},
                locale="zh-CN",
                user_agent=_UA_DESKTOP,
                timeout=launch_timeout_ms,
            )
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            if wb_cookie:
                seeded = _weibo_seed_cookies(ctx, wb_cookie)
                if seeded > 0:
                    wb_cookie_used = True
                    notes.append(
                        "微博：已使用 %s（仅写入 m.weibo.cn host-only 上下文；接口请求附带登录 Cookie，图片 CDN 下载匿名）。"
                        % wb_auth_label
                    )
                else:
                    notes.append(
                        "微博：检测到 %s，但写入浏览器上下文失败；回退匿名访客 Cookie。" % wb_auth_label
                    )
            try:
                page.goto("https://m.weibo.cn/", wait_until="domcontentloaded", timeout=max(5000, min(30000, int((deadline - time.monotonic() - 10.0) * 1000))))
            except Exception as exc:  # noqa: BLE001
                visitor_note = "打开 m.weibo.cn 首页异常：%s" % (str(exc)[:140] or type(exc).__name__)
            # 有 Chrome 登录态 Cookie 时无需等待匿名访客系统；否则保持旧匿名访客回退。
            last_cookie_names: list[str] = []
            if wb_cookie_used:
                visitor_ok = True
                try:
                    page.wait_for_timeout(600)
                except Exception:
                    time.sleep(0.6)
            boot_deadline = min(deadline - 20.0, time.monotonic() + 20.0)
            while (not wb_cookie_used) and time.monotonic() < boot_deadline:
                try:
                    page.wait_for_timeout(500)
                except Exception:
                    time.sleep(0.5)
                try:
                    cookies_now = ctx.cookies()
                except Exception:
                    cookies_now = []
                last_cookie_names = [str(c.get("name") or "") for c in cookies_now]
                names = set(last_cookie_names)
                try:
                    current_url = page.url or ""
                except Exception:
                    current_url = ""
                if {"_T_WM", "MLOGIN"}.issubset(names) and "m.weibo.cn" in current_url and "visitor" not in current_url:
                    visitor_ok = True
                    break
            if visitor_ok:
                try:
                    page.wait_for_timeout(600)
                except Exception:
                    time.sleep(0.6)
                if wb_cookie_used:
                    _emit(reporter, phase, 0, 0, "微博：Chrome 登录态 Cookie 已注入浏览器上下文")
                else:
                    cookies_for_api = ctx.cookies()
                    cookie_names = {str(c.get("name") or "") for c in cookies_for_api}
                    # 万一缺失 _T_WM 但已有核心 Cookie，也继续尝试 API（由结果判断）
                    if "MLOGIN" not in cookie_names:
                        visitor_ok = False
                        visitor_note = "访客 Cookie 中未出现 MLOGIN"
                    else:
                        _emit(reporter, phase, 0, 0, "微博：匿名访客 Cookie 已就绪（MLOGIN=0）")
            else:
                if not visitor_note:
                    try:
                        visitor_note = "未在限时内通过新浪访客系统（当前 URL：%s；Cookie：%s）" % (page.url[:100], ",".join(last_cookie_names[:12]))
                    except Exception:
                        visitor_note = "未在限时内获得匿名访客 Cookie"

            if not visitor_ok:
                errors.append("微博浏览器/访客初始化失败：%s；需要本机 Chrome+Playwright 且网络可访问 m.weibo.cn，未抓取到作品（当前认证：%s）" % (visitor_note[:220] or "未知原因", wb_auth_label))
                notes.append("微博：页面未就绪，本模块不会绕过验证码；%s" % wb_auth_label)
                return works_all, errors, "；".join(notes), True

            cookie_header = _weibo_merge_cookie_headers(
                wb_cookie if wb_cookie_used else "", ctx.cookies()
            )
            for uid in parsed_uids:
                if len(works_all) >= want_limit:
                    break
                if deadline - time.monotonic() < 8.0:
                    errors.append("微博：超过来源 90 秒时间预算，UID %s 等目标未抓取" % uid)
                    any_page_limited = True
                    break
                api_url = "%s?type=uid&value=%s&containerid=107603%s&page=1" % (_WEIBO_API, uid, uid)
                _emit(reporter, phase, len(works_all), want_limit, "微博：读取 UID %s 最近一页原创带图微博…" % uid)
                payload: Optional[dict[str, Any]] = None
                status = 0
                fetch_error = ""
                # 首选：Python requests + 刚获取的匿名访客 Cookie + 移动端 UA + Referer（与探测一致）
                remaining = deadline - time.monotonic()
                try:
                    api_headers = {
                        "User-Agent": _UA_MOBILE,
                        "Accept": "application/json, text/plain, */*",
                        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                        "Referer": "https://m.weibo.cn/u/%s" % uid,
                        "X-Requested-With": "XMLHttpRequest",
                        "Cookie": cookie_header,
                    }
                    _crawl_policy.wait_for_slot(api_url)
                    response = requests.get(
                        api_url, headers=api_headers,
                        timeout=(min(8.0, remaining), min(25.0, max(3.0, remaining))),
                        allow_redirects=False,
                    )
                    status = response.status_code
                    ctype = (response.headers.get("Content-Type") or "").lower()
                    if status == 200 and "json" in ctype:
                        try:
                            candidate = response.json()
                            if isinstance(candidate, dict):
                                payload = candidate
                        except Exception:
                            fetch_error = "HTTP 200 但响应不是有效 JSON"
                    elif status == 432:
                        fetch_error = "HTTP 432（接口被风控/访客系统拦截，空响应）"
                    elif 300 <= status < 400:
                        fetch_error = "HTTP %d 重定向到 %s" % (status, str(response.headers.get("Location") or "")[:100])
                    else:
                        fetch_error = "HTTP %d（Content-Type %s，非 JSON）" % (status, ctype[:50] or "空")
                except Exception as exc:  # noqa: BLE001
                    fetch_error = "requests 请求异常：%s" % (str(exc)[:130] or type(exc).__name__)
                # 回退：仍在匿名访客页面内 fetch（同源浏览器 Cookie）
                if payload is None:
                    _emit(reporter, phase, len(works_all), want_limit, "微博：直连未返回 JSON，改用浏览器页面内请求 UID %s…" % uid)
                    browser_payload, browser_status, browser_error = _weibo_fetch_json(page, api_url)
                    if browser_payload is not None:
                        payload = browser_payload
                        status = browser_status or 200
                        fetch_error = ""
                    else:
                        fetch_error = (fetch_error + "；" if fetch_error else "") + "浏览器内请求：" + (browser_error or "无结果")
                if payload is None:
                    auth_now = "Chrome 登录态 Cookie" if wb_cookie_used else wb_auth_label
                    errors.append("微博 UID %s：接口未返回可用 JSON（%s）；当前认证：%s；可能触发访客/风控限制或 UID 不存在，本次未获取到作品" % (uid, fetch_error[:260], auth_now))
                    notes.append("微博接口可能返回 432/HTML（访客/风控验证）；遇到该情况本模块会停止，不绕过验证码（当前认证：%s）" % auth_now)
                    continue
                if payload.get("ok") != 1:
                    detail = str(payload.get("msg") or payload.get("message") or payload.get("url") or "")[:160]
                    errors.append("微博 UID %s：接口返回 ok=%s（%s），未获取到作品；请确认 UID 是否正确或稍后重试" % (uid, payload.get("ok"), detail or "无说明"))
                    continue
                any_page_limited = True  # 本模块固定只取第 1 页（后续页易被 432/HTML 拦截）
                target_stats = {"retweets": 0, "no_media": 0, "safe_skipped": 0, "long_text": 0}
                candidates = _weibo_candidates_from_payload(payload, uid, want_limit, safe_mode, target_stats)
                for stat_key in stats:
                    stats[stat_key] += target_stats[stat_key]
                if not candidates:
                    if target_stats["safe_skipped"]:
                        notes.append("微博 UID %s：最近一页的带图原创微博被安全模式过滤了 %d 条，未留下可抓取作品" % (uid, target_stats["safe_skipped"]))
                    else:
                        notes.append("微博 UID %s：最近一页没有原创带图微博（已跳过 %d 条转发、%d 条无图）" % (uid, target_stats["retweets"], target_stats["no_media"]))
                    continue
                dl_headers = {
                    "User-Agent": _UA_MOBILE,
                    "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
                    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                    "Referer": "https://m.weibo.cn/",
                }
                remaining_slots = want_limit - len(works_all)
                target_limit = min(remaining_slots, want_limit)
                target_works, dl_errors = _download_candidates(
                    candidates[:target_limit], dest_dir, artist_key, dl_headers,
                    target_limit, deadline, label, reporter, phase,
                )
                errors.extend(dl_errors)
                if not target_works and candidates:
                    errors.append("微博 UID %s：候选图片全部下载失败，未产出作品" % uid)
                works_all.extend(target_works)
                if len(works_all) >= want_limit:
                    break

            if works_all:
                notes.append("微博：仅抓取最近一页（page=1）的原创带图微博，跳过转发与无图/纯视频贴；多图逐张计为作品，最多 %d 张；当前未翻页（page=2 可能返回 432/HTML）" % want_limit)
                if stats["retweets"]:
                    notes.append("已跳过 %d 条转发（含原作者图片的转发未归入本画师名下）" % stats["retweets"])
                if stats["long_text"]:
                    notes.append("最近一页含长文标记微博，时间线仅提供摘要文本，未抓取长文/长图扩展内容")
                if safe_mode:
                    notes.append("微博没有统一公开 NSFW 标记，安全模式仅按正文与话题标签敏感词过滤，无法保证识别未标注的敏感内容")
            elif not errors:
                notes.append("微博：没有可抓取的原创带图微博（可能最近一页只有转发/文字/视频，或被安全模式过滤）")
            elif any_page_limited:
                notes.append("微博：仅支持最近一页；当前接口可能受 432/HTML 访客/风控限制")
            if works_all:
                _emit(reporter, phase, len(works_all), len(works_all), "微博：完成 %d 件作品" % len(works_all) + ("（%d 条错误）" % len(errors) if errors else ""))
            else:
                _emit(reporter, phase, 0, 0, "微博：未获取到可用作品")
            partial = bool(errors) or any_page_limited and (bool(works_all) and len(works_all) < want_limit) or (not works_all and bool(errors))
            return works_all, errors, "；".join(dict.fromkeys(text for text in notes if text)), bool(partial)
        finally:
            if ctx is not None:
                try:
                    ctx.close()
                except Exception:
                    pass
            if playwright_cm is not None:
                try:
                    playwright_cm.__exit__(None, None, None)
                except Exception:
                    pass
            time.sleep(0.2)
            shutil.rmtree(profile_dir, ignore_errors=True)
    except Exception as exc:  # noqa: BLE001
        errors.append("微博抓取异常：%s" % (str(exc)[:200] or type(exc).__name__))
        try:
            _emit(reporter, phase, 0, 0, "微博：抓取异常")
        except Exception:
            pass
        return works_all, errors, "；".join(notes) or "微博抓取异常，未完成；未伪造数据", True


__all__ = ["crawl_mihuashi", "crawl_weibo"]
