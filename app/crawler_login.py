#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""软件内登录获取抓取 Cookie（Pixiv / Twitter(X) / 微博）。

设计口径：
* 由服务器后台线程启动**本机桌面浏览器窗口**：Playwright 同步 API，优先使用系统
  Microsoft Edge（``channel="msedge", headless=False``），失败时回退到 Playwright
  自带的 Chromium；两者都不可用时只把登录状态置为 error，绝不抛出到服务线程外。
* 用户在弹出的真实窗口中手动登录（含两步验证）；后台轮询该浏览器上下文里的
  Cookie：
    - Pixiv：必须存在 ``PHPSESSID``，且 ``login_ever=yes`` 或
      ``/ajax/user/extra`` 接口确认已登录（匿名访问也会拿到 PHPSESSID，不能只看它）；
    - Twitter / X：必须同时存在非空的 ``auth_token`` 与 ``ct0``；
    - 微博：必须存在来自微博域的非空 ``SUB``。
* 只有确认登录成功后，才把该平台域下 Cookie 拼成 ``k=v; ...``，交给
  :mod:`crawler_auth` 的 ``save`` 写入 ``<data_dir>/crawler_auth.json``（隔离 data
  目录时写隔离副本，绝不写真实 data）。取消、超时、用户关窗、启动失败、保存失败
  都不会写 Cookie。
* 状态对象只包含平台、状态、时间与可读提示，**绝不包含 Cookie 名称/值**；
  模块也不写日志。
* 同一时间只允许一个登录会话；HTTP 请求只读状态或投递信号，不等待浏览器。
"""

from __future__ import annotations

import contextlib
import json
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR = ROOT / "data"

PLATFORMS = ("pixiv", "twitter", "weibo")
PLATFORM_LABELS = {"pixiv": "Pixiv", "twitter": "Twitter / X", "weibo": "微博"}

DEFAULT_TIMEOUT = 480.0          # 8 分钟
DEFAULT_POLL_INTERVAL = 0.8      # 秒
DEFAULT_LAUNCH_TIMEOUT_MS = 45000
DEFAULT_NAV_TIMEOUT_MS = 45000
PIXIV_API_CHECK_TIMEOUT_MS = 5000
PIXIV_API_CHECK_INTERVAL = 4.0   # 同一组 Cookie 未登录时最多每 4 秒确认一次
PIXIV_API_CHECK_URL = "https://www.pixiv.net/ajax/user/extra"

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# 每个平台的登录入口、收集 Cookie 的域（含可选辅助域）、判定登录所依赖的域。
PLATFORM_SPECS: dict[str, dict[str, Any]] = {
    "pixiv": {
        "label": "Pixiv",
        # 会 302 到当前正确的 accounts.pixiv.net 登录页，登录后返回 www.pixiv.net。
        "login_url": "https://www.pixiv.net/login.php",
        "hint": "提示：R18 内容需在 Pixiv 账号设置中开启显示 R18。",
        "cookie_domains": ("pixiv.net",),
        "core_domains": ("pixiv.net",),
        "required_domains": ("pixiv.net",),
        "required": ("PHPSESSID",),
    },
    "twitter": {
        "label": "Twitter / X",
        "login_url": "https://x.com/login",
        "hint": "登录时可能需要输入用户名、密码及两步验证码。",
        "cookie_domains": ("x.com", "twitter.com"),
        "core_domains": ("x.com", "twitter.com"),
        "required_domains": ("x.com", "twitter.com"),
        "required": ("auth_token", "ct0"),
    },
    "weibo": {
        "label": "微博",
        "login_url": "https://weibo.com/login.php",
        "hint": "登录时可能需要扫码或输入短信验证码。",
        "cookie_domains": ("weibo.com", "weibo.cn", "sina.com.cn"),
        "core_domains": ("weibo.com", "weibo.cn"),
        "required_domains": ("weibo.com", "weibo.cn"),
        "required": ("SUB",),
    },
}

_RUNNING_STATUSES = frozenset({"starting", "waiting", "saving", "cancelling"})
_OK_STATUSES = frozenset({"idle", "starting", "waiting", "saving", "cancelling", "success"})

_BROWSER_ARGS = [
    "--start-maximized",
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-blink-features=AutomationControlled",
]
_IGNORE_DEFAULT_ARGS = ["--enable-automation"]

_IDLE_STATE: dict[str, Any] = {
    "ok": True,
    "running": False,
    "platform": "",
    "status": "idle",
    "message": "",
    "error": "",
    "started_at": "",
    "updated_at": "",
    "finished_at": "",
}


# ---------------------------------------------------------------------------
# 异常
# ---------------------------------------------------------------------------
class CrawlerLoginError(Exception):
    """登录模块对 HTTP 层暴露的可预期错误（带错误码与 HTTP 状态）。"""

    def __init__(self, message: str, *, code: str = "login_error", status: int = 400):
        super().__init__(message)
        self.message = str(message)
        self.code = str(code)
        self.status = int(status)


class LoginPlatformError(CrawlerLoginError):
    """platform 缺失/未知/请求体不是 JSON 对象。"""

    def __init__(self, message: str):
        super().__init__(message, code="invalid_platform", status=400)


class LoginBusyError(CrawlerLoginError):
    """已有登录会话在运行（包括正在取消）。"""

    def __init__(self, message: str):
        super().__init__(message, code="login_busy", status=409)


class BrowserLaunchError(Exception):
    """系统 Edge 与默认 Chromium 都无法启动。消息已经整理为友好说明。"""


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _short(value: Any, limit: int = 180) -> str:
    text = str(value).replace("\r", " ").replace("\n", " ").strip()
    if len(text) > limit:
        return text[: limit - 1] + "…"
    return text


def _domain_root(domain: Any) -> str:
    if not isinstance(domain, str):
        return ""
    return domain.strip().lower().lstrip(".")


def _domain_matches(domain: Any, roots: Any) -> bool:
    d = _domain_root(domain)
    if not d:
        return False
    for root in roots:
        if d == root or d.endswith("." + root):
            return True
    return False


def _cookie_fields_ok(name: Any, value: Any) -> bool:
    """拒绝会破坏 Cookie 头或夹带控制字符的字段；只做校验，不改写值。"""
    if not isinstance(name, str) or not isinstance(value, str):
        return False
    if not name.strip() or not value.strip():
        return False
    for ch in name:
        if ord(ch) < 0x20 or ord(ch) == 0x7F or ch in ";= \t\r\n":
            return False
    for ch in value:
        if ord(ch) < 0x20 or ord(ch) == 0x7F or ch == ";":
            return False
    return True


def select_platform_cookies(cookies: Any, platform: str) -> list[dict[str, Any]]:
    """按平台域筛选 Playwright 的 cookies，并按名称去重。

    返回记录列表（保持首次出现顺序），每条形如
    ``{"name","value","domain","path"}``。同名 Cookie 优先核心域、根域、
    更长路径、较晚出现者，避免把辅助域（如 sina.com.cn）的旧值放在前面。
    """
    spec = PLATFORM_SPECS[platform]
    include_roots = spec["cookie_domains"]
    core_roots = spec["core_domains"]
    chosen: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    if not isinstance(cookies, (list, tuple)):
        return []
    for index, raw in enumerate(cookies):
        if not isinstance(raw, Mapping):
            continue
        name = raw.get("name")
        value = raw.get("value")
        if not _cookie_fields_ok(name, value):
            continue
        name_text = str(name)
        value_text = str(value).strip()
        if not value_text:
            continue
        domain = _domain_root(raw.get("domain"))
        if not _domain_matches(domain, include_roots):
            continue
        path = raw.get("path")
        if not isinstance(path, str) or not path.startswith("/"):
            path = "/"
        core = 1 if _domain_matches(domain, core_roots) else 0
        root_exact = 1 if domain in include_roots else 0
        score = (core, root_exact, len(path), index)
        record = {
            "name": name_text,
            "value": value_text,
            "domain": domain,
            "path": path,
            "_score": score,
        }
        if name_text not in chosen:
            chosen[name_text] = record
            order.append(name_text)
        elif score > chosen[name_text]["_score"]:
            chosen[name_text] = record
    return [
        {k: v for k, v in chosen[name].items() if k != "_score"}
        for name in order
    ]


def build_cookie_header(selected: list[dict[str, Any]]) -> str:
    """把筛选后的 Cookie 记录拼成 ``k=v; k2=v2``。"""
    part_list: list[str] = []
    for record in selected or []:
        if not isinstance(record, Mapping):
            continue
        name = record.get("name")
        value = record.get("value")
        if isinstance(name, str) and isinstance(value, str) and name and value:
            part_list.append("%s=%s" % (name, value))
    return "; ".join(part_list)


def _required_cookie_present(platform: str, selected: list[dict[str, Any]]) -> bool:
    spec = PLATFORM_SPECS[platform]
    by_name = {record["name"]: record for record in selected}
    for name in spec["required"]:
        record = by_name.get(name)
        if not record or not record.get("value"):
            return False
        if not _domain_matches(record.get("domain"), spec["required_domains"]):
            return False
    return True


# ---------------------------------------------------------------------------
# 浏览器启动 / 清理（可被测试 monkeypatch）
# ---------------------------------------------------------------------------
def _start_playwright():
    """启动 Playwright driver；延迟导入，服务启动时不增加额外开销。"""
    from playwright.sync_api import sync_playwright

    return sync_playwright().start()


def _build_browser_error(edge_exc: Any, chromium_exc: Any) -> str:
    return (
        "无法启动登录浏览器：系统 Microsoft Edge 启动失败（%s）；"
        "Playwright 默认 Chromium 也不可用（%s）。"
        "请确认本机已安装 Microsoft Edge，或在命令行执行 "
        "`python -m playwright install chromium` 后重试。"
        % (_short(edge_exc, 150), _short(chromium_exc, 150))
    )


def _launch_browser(playwright: Any, timeout_ms: int = DEFAULT_LAUNCH_TIMEOUT_MS):
    """优先系统 Edge（有界面），失败回退默认 Chromium；都失败抛友好错误。"""
    edge_exc: Optional[BaseException] = None
    chromium_exc: Optional[BaseException] = None
    try:
        return playwright.chromium.launch(
            channel="msedge",
            headless=False,
            timeout=timeout_ms,
            args=list(_BROWSER_ARGS),
            ignore_default_args=list(_IGNORE_DEFAULT_ARGS),
        )
    except Exception as exc:  # noqa: BLE001 - 继续尝试默认 Chromium
        edge_exc = exc
    try:
        return playwright.chromium.launch(
            headless=False,
            timeout=timeout_ms,
            args=list(_BROWSER_ARGS),
            ignore_default_args=list(_IGNORE_DEFAULT_ARGS),
        )
    except Exception as exc:  # noqa: BLE001 - 两种浏览器都不可用
        chromium_exc = exc
    raise BrowserLaunchError(_build_browser_error(edge_exc, chromium_exc))


def _looks_closed_error(exc: Any) -> bool:
    text = str(exc).lower()
    markers = (
        "has been closed",
        "target closed",
        "target page, context or browser has been closed",
        "browser has been closed",
        "browser closed",
        "connection closed",
        "page closed",
        "context closed",
        "playwright connection closed",
    )
    return any(marker in text for marker in markers)


def _browser_connected(browser: Any) -> bool:
    checker = getattr(browser, "is_connected", None)
    if callable(checker):
        try:
            return bool(checker())
        except Exception:  # noqa: BLE001
            return False
    return True


def _page_closed(page: Any) -> bool:
    checker = getattr(page, "is_closed", None)
    if callable(checker):
        try:
            return bool(checker())
        except Exception:  # noqa: BLE001
            return True
    return False


def _check_pixiv_online(cookie_header: str, timeout: float = 5.0) -> bool:
    """在无法使用浏览器上下文请求时的兜底确认：带 Cookie 请求用户信息接口。"""
    if not cookie_header:
        return False
    request = urllib.request.Request(
        PIXIV_API_CHECK_URL,
        headers={
            "Cookie": cookie_header,
            "User-Agent": _USER_AGENT,
            "Referer": "https://www.pixiv.net/",
            "Accept": "application/json, text/plain, */*",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = int(getattr(response, "status", 0) or response.getcode() or 0)
            raw = response.read(64 * 1024)
    except Exception:  # noqa: BLE001 - 401/403/网络失败都只表示“尚未确认登录”
        return False
    if status != 200:
        return False
    try:
        payload = json.loads(raw.decode("utf-8", "replace"))
    except Exception:  # noqa: BLE001
        return False
    if not isinstance(payload, Mapping) or payload.get("error") is True:
        return False
    return bool(payload.get("body"))


# ---------------------------------------------------------------------------
# 登录会话管理
# ---------------------------------------------------------------------------
class CrawlerLoginManager:
    """单实例、单会话的登录窗口管理器（由 AppContext 持有）。

    参数（除 data_dir/auth_module 外主要供测试注入）：
    * ``data_dir``：Cookie 写入 ``<data_dir>/crawler_auth.json``；隔离数据目录时
      只写隔离副本。
    * ``auth_module``：默认 ``crawler_auth``；需要提供 ``save({platform: cookie})``
      与 ``status()``。保存时会临时把模块的 ``AUTH_FILE`` 指向目标路径，保存后
      恢复原值。
    * ``timeout``：整体等待秒数（默认 480 秒=8 分钟）。
    * ``playwright_factory``：默认 :func:`_start_playwright`；测试可替换成 fake。
    * ``browser_launcher``：默认 :func:`_launch_browser`；测试可替换。
    * ``api_checker``：Pixiv 登录态确认回调 ``(platform, cookie_header) -> bool``；
      不传时优先用 ``page.request`` 请求 ``/ajax/user/extra``。
    """

    def __init__(
        self,
        data_dir: Optional[Any] = None,
        auth_module: Any = None,
        *,
        timeout: float = DEFAULT_TIMEOUT,
        poll_interval: float = DEFAULT_POLL_INTERVAL,
        launch_timeout_ms: int = DEFAULT_LAUNCH_TIMEOUT_MS,
        nav_timeout_ms: int = DEFAULT_NAV_TIMEOUT_MS,
        playwright_factory: Optional[Callable[[], Any]] = None,
        browser_launcher: Optional[Callable[..., Any]] = None,
        api_checker: Optional[Callable[[str, str], bool]] = None,
        now_func: Optional[Callable[[], str]] = None,
    ):
        self.data_dir = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
        if auth_module is None:
            try:
                import crawler_auth as auth_module  # type: ignore[no-redef]
            except Exception:  # noqa: BLE001 - 模块缺失时在保存阶段给出可读错误
                auth_module = None
        self.auth_module = auth_module
        self.timeout = max(0.05, float(timeout))
        self.poll_interval = max(0.02, float(poll_interval))
        self.launch_timeout_ms = max(100, int(launch_timeout_ms))
        self.nav_timeout_ms = max(100, int(nav_timeout_ms))
        self._playwright_factory = playwright_factory or _start_playwright
        self._browser_launcher = browser_launcher or _launch_browser
        self._api_checker = api_checker
        self._now_func = now_func or _now

        self._lock = threading.RLock()
        self._generation = 0
        self._active = False
        self._thread: Optional[threading.Thread] = None
        self._cancel_event = threading.Event()
        self._state = self._idle_state()

        # 仅 worker 线程访问的 Pixiv API 确认缓存。
        self._pixiv_check_header = ""
        self._pixiv_check_at = 0.0
        self._pixiv_check_ok = False

    # -- 状态快照 ----------------------------------------------------------
    @staticmethod
    def _idle_state() -> dict[str, Any]:
        return dict(_IDLE_STATE)

    def _now_text(self) -> str:
        try:
            return str(self._now_func())
        except Exception:  # noqa: BLE001
            return _now()

    def _apply_locked(self, **changes: Any) -> None:
        """在已持锁时更新状态字段，并统一维护 running/ok/updated_at。"""
        self._state.update(changes)
        self._state["updated_at"] = self._now_text()
        status = self._state.get("status", "idle")
        self._state["running"] = status in _RUNNING_STATUSES
        self._state["ok"] = status in _OK_STATUSES

    def _finish_locked(
        self,
        generation: int,
        status: str,
        message: str,
        error: str = "",
    ) -> bool:
        if generation != self._generation:
            return False
        now = self._now_text()
        self._apply_locked(
            status=status,
            message=message,
            error=error,
            running=False,
            finished_at=now,
        )
        self._active = False
        return True

    def _finish(self, generation: int, status: str, message: str, error: str = "") -> bool:
        with self._lock:
            return self._finish_locked(generation, status, message, error)

    def _update(self, generation: int, **changes: Any) -> None:
        with self._lock:
            if generation != self._generation:
                return
            self._apply_locked(**changes)

    def get_state(self) -> dict[str, Any]:
        """返回状态对象副本（绝不含 Cookie 内容）。"""
        with self._lock:
            return dict(self._state)

    # 兼容更语义化的别名。
    public_state = get_state

    # -- HTTP 层调用 -------------------------------------------------------
    def start(self, payload: Any) -> dict[str, Any]:
        """发起登录会话并立即返回初始状态（浏览器在后台线程启动）。"""
        if not isinstance(payload, Mapping):
            raise LoginPlatformError(
                "请求体必须是 JSON 对象，并提供 platform 字段；可用平台：pixiv、twitter、weibo。"
            )
        raw_platform = payload.get("platform")
        platform = raw_platform.strip().lower() if isinstance(raw_platform, str) else ""
        if platform not in PLATFORM_SPECS:
            shown = _short(raw_platform, 30) if isinstance(raw_platform, str) and raw_platform.strip() else "未提供"
            raise LoginPlatformError(
                "不支持的登录平台：%s；可用平台：pixiv、twitter、weibo。" % shown
            )
        label = PLATFORM_SPECS[platform]["label"]
        now = self._now_text()
        with self._lock:
            if self._active:
                current_platform = self._state.get("platform", "")
                current_label = PLATFORM_LABELS.get(current_platform, current_platform or "")
                current_status = self._state.get("status", "")
                raise LoginBusyError(
                    "已有登录会话正在运行（平台：%s，状态：%s），请先完成或取消当前登录。"
                    % (current_label or "未知", current_status or "unknown")
                )
            self._generation += 1
            generation = self._generation
            cancel_event = threading.Event()
            self._cancel_event = cancel_event
            self._active = True
            self._pixiv_check_header = ""
            self._pixiv_check_at = 0.0
            self._pixiv_check_ok = False
            self._state = {
                "ok": True,
                "running": True,
                "platform": platform,
                "status": "starting",
                "message": "正在启动 %s 登录窗口…" % label,
                "error": "",
                "started_at": now,
                "updated_at": now,
                "finished_at": "",
            }
            thread = threading.Thread(
                target=self._run_session,
                args=(platform, generation, cancel_event),
                name="CrawlerLogin-%s-%d" % (platform, generation),
                daemon=True,
            )
            self._thread = thread
            try:
                thread.start()
            except Exception as exc:  # noqa: BLE001 - 线程都起不来时返回 error 状态
                self._finish_locked(
                    generation,
                    "error",
                    "登录窗口启动失败，未保存 Cookie。",
                    "启动后台登录线程失败：%s" % _short(exc, 180),
                )
                return dict(self._state)
        return self.get_state()

    def cancel(self) -> dict[str, Any]:
        """请求取消当前会话；没有进行中的会话时原样返回最后状态。"""
        with self._lock:
            if self._active:
                self._cancel_event.set()
                # 保存阶段持有同一把锁：若观察到的状态仍是运行态，则取消先于保存，
                # 保存阶段会再次检查 cancel_event，保证不会写出 Cookie。
                if self._state.get("status") in ("starting", "waiting", "saving"):
                    self._apply_locked(
                        status="cancelling",
                        message="正在取消登录，窗口即将关闭…",
                        error="",
                    )
            return dict(self._state)

    def shutdown(self, timeout: float = 2.5) -> None:
        """关闭上下文时请求取消并短暂等待窗口线程退出（daemon 线程不阻塞退出）。"""
        with self._lock:
            if self._active:
                self._cancel_event.set()
                if self._state.get("status") in ("starting", "waiting", "saving"):
                    self._apply_locked(
                        status="cancelling",
                        message="正在取消登录，窗口即将关闭…",
                        error="",
                    )
            thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            try:
                thread.join(timeout=max(0.0, float(timeout)))
            except Exception:  # noqa: BLE001
                pass

    close = shutdown

    # -- worker 内部 -------------------------------------------------------
    def _cancelled(self, generation: int, cancel_event: threading.Event) -> bool:
        with self._lock:
            return cancel_event.is_set() or generation != self._generation

    @staticmethod
    def _open_page(browser: Any) -> tuple[Any, Any]:
        new_context = getattr(browser, "new_context", None)
        if callable(new_context):
            try:
                context = new_context(locale="zh-CN", viewport={"width": 1280, "height": 860})
            except TypeError:
                context = new_context()
            page = context.new_page()
            return context, page
        page = browser.new_page()
        return getattr(page, "context", None), page

    @staticmethod
    def _cleanup(page: Any, context: Any, browser: Any, playwright: Any) -> None:
        for target, method_name in (
            (page, "close"),
            (context, "close"),
            (browser, "close"),
            (playwright, "stop"),
        ):
            if target is None:
                continue
            method = getattr(target, method_name, None)
            if not callable(method):
                continue
            try:
                method()
            except Exception:  # noqa: BLE001 - 清理阶段任何异常都不能影响状态
                pass

    def _save_cookie(self, platform: str, header: str) -> None:
        """把 Cookie 头保存到隔离/当前 data 目录的 crawler_auth.json。"""
        auth = self.auth_module
        if auth is None:
            raise RuntimeError("crawler_auth 模块不可用，无法保存登录 Cookie")
        target = (Path(self.data_dir) / "crawler_auth.json").resolve()
        lock = getattr(auth, "_LOCK", None)
        lock_context = lock if lock is not None and callable(getattr(lock, "__enter__", None)) else contextlib.nullcontext()
        with lock_context:
            previous_path = getattr(auth, "AUTH_FILE", target)
            auth.AUTH_FILE = target
            try:
                auth.save({platform: header})
                status_map = auth.status() if callable(getattr(auth, "status", None)) else {}
            finally:
                auth.AUTH_FILE = previous_path
        entry = status_map.get(platform) if isinstance(status_map, Mapping) else None
        if not isinstance(entry, Mapping) or not entry.get("configured"):
            raise RuntimeError("Cookie 写入后校验失败")

    def _check_pixiv_api(self, header: str, page: Any) -> bool:
        checker = self._api_checker
        if checker is not None:
            try:
                return bool(checker("pixiv", header))
            except Exception:  # noqa: BLE001 - 确认接口异常只视为尚未确认
                return False
        # 优先使用浏览器上下文的请求：与登录窗口同一网络栈/Cookie 罐，避免
        # Cloudflare 等对 Python 直连 UA/指纹不一致造成的误判。
        request = getattr(page, "request", None) if page is not None else None
        request_get = getattr(request, "get", None) if request is not None else None
        if callable(request_get):
            try:
                response = request_get(
                    PIXIV_API_CHECK_URL,
                    timeout=PIXIV_API_CHECK_TIMEOUT_MS,
                    headers={
                        "Referer": "https://www.pixiv.net/",
                        "Accept": "application/json, text/plain, */*",
                    },
                )
                status = int(getattr(response, "status", 0) or 0)
                if status != 200:
                    return False
                try:
                    payload = response.json()
                except Exception:  # noqa: BLE001
                    payload = json.loads(response.text())
                return (
                    isinstance(payload, Mapping)
                    and payload.get("error") is not True
                    and bool(payload.get("body"))
                )
            except Exception:  # noqa: BLE001 - 回退 Python 直连确认
                pass
        try:
            return _check_pixiv_online(header, timeout=PIXIV_API_CHECK_TIMEOUT_MS / 1000.0)
        except Exception:  # noqa: BLE001
            return False

    def _login_confirmed(
        self,
        platform: str,
        selected: list[dict[str, Any]],
        header: str,
        page: Any,
    ) -> bool:
        if not _required_cookie_present(platform, selected):
            return False
        if platform != "pixiv":
            # Twitter: auth_token + ct0；微博: SUB —— 只有登录后才下发，命名与域
            # 已在上一步校验。
            return True
        by_name = {record["name"]: record for record in selected}
        login_ever = by_name.get("login_ever")
        if (
            login_ever
            and str(login_ever.get("value", "")).strip().lower() == "yes"
            and _domain_matches(login_ever.get("domain"), PLATFORM_SPECS["pixiv"]["required_domains"])
        ):
            return True
        # 匿名也会拿到 PHPSESSID：继续用 /ajax/user/extra 确认；同一 Cookie 头
        # 未登录时限制确认频率，成功后立即缓存。
        now = time.monotonic()
        if self._pixiv_check_header == header and (now - self._pixiv_check_at) < PIXIV_API_CHECK_INTERVAL:
            return self._pixiv_check_ok
        ok = self._check_pixiv_api(header, page)
        self._pixiv_check_header = header
        self._pixiv_check_at = now
        self._pixiv_check_ok = ok
        return ok

    def _run_session(self, platform: str, generation: int, cancel_event: threading.Event) -> None:
        spec = PLATFORM_SPECS[platform]
        label = spec["label"]
        login_url = spec["login_url"]
        hint = spec["hint"]
        playwright: Any = None
        browser: Any = None
        context: Any = None
        page: Any = None
        deadline = time.monotonic() + self.timeout
        try:
            if self._cancelled(generation, cancel_event):
                self._finish(generation, "cancelled", "已取消登录，未保存 Cookie。", "")
                return
            try:
                playwright = self._playwright_factory()
            except Exception as exc:  # noqa: BLE001 - 启动失败只置状态
                self._finish(
                    generation,
                    "error",
                    "登录窗口启动失败，未保存 Cookie。",
                    "无法启动登录浏览器：%s。请确认已安装 Microsoft Edge 或 Playwright Chromium 后重试。"
                    % _short(exc, 180),
                )
                return
            if self._cancelled(generation, cancel_event):
                self._finish(generation, "cancelled", "已取消登录，未保存 Cookie。", "")
                return
            try:
                browser = self._browser_launcher(playwright, self.launch_timeout_ms)
            except BrowserLaunchError as exc:
                self._finish(generation, "error", "登录窗口启动失败，未保存 Cookie。", str(exc))
                return
            except Exception as exc:  # noqa: BLE001
                self._finish(
                    generation,
                    "error",
                    "登录窗口启动失败，未保存 Cookie。",
                    "无法启动登录浏览器：%s。请确认已安装 Microsoft Edge 或 Playwright Chromium 后重试。"
                    % _short(exc, 180),
                )
                return
            if browser is None:
                self._finish(
                    generation,
                    "error",
                    "登录窗口启动失败，未保存 Cookie。",
                    "无法启动登录浏览器：浏览器启动器未返回有效窗口。",
                )
                return
            if self._cancelled(generation, cancel_event):
                self._finish(generation, "cancelled", "已取消登录，未保存 Cookie。", "")
                return
            try:
                context, page = self._open_page(browser)
            except Exception as exc:  # noqa: BLE001
                self._finish(
                    generation,
                    "error",
                    "登录窗口启动失败，未保存 Cookie。",
                    "无法创建登录窗口页面：%s" % _short(exc, 160),
                )
                return
            if self._cancelled(generation, cancel_event):
                self._finish(generation, "cancelled", "已取消登录，未保存 Cookie。", "")
                return
            nav_note = ""
            try:
                page.goto(login_url, wait_until="domcontentloaded", timeout=self.nav_timeout_ms)
            except Exception as exc:  # noqa: BLE001
                if self._cancelled(generation, cancel_event):
                    self._finish(generation, "cancelled", "已取消登录，未保存 Cookie。", "")
                    return
                if (
                    _looks_closed_error(exc)
                    or not _browser_connected(browser)
                    or _page_closed(page)
                ):
                    self._finish(
                        generation,
                        "closed",
                        "登录窗口已关闭，未保存 Cookie。",
                        "浏览器窗口已关闭，登录已取消，未保存 Cookie。",
                    )
                    return
                nav_note = (
                    " 页面加载较慢或暂时不可用（%s），如窗口空白可在地址栏手动打开 %s。"
                    % (_short(exc, 100), login_url)
                )
            if self._cancelled(generation, cancel_event):
                self._finish(generation, "cancelled", "已取消登录，未保存 Cookie。", "")
                return
            self._update(
                generation,
                status="waiting",
                message=(
                    "请在弹出的浏览器窗口中完成 %s 登录并保持窗口打开；"
                    "登录成功后会自动保存并关闭窗口。%s%s"
                    % (label, hint, nav_note)
                ),
            )
            while True:
                if self._cancelled(generation, cancel_event):
                    self._finish(generation, "cancelled", "已取消登录，未保存 Cookie。", "")
                    return
                if time.monotonic() >= deadline:
                    seconds = int(round(self.timeout))
                    self._finish(
                        generation,
                        "timeout",
                        "登录超时，未保存 Cookie。",
                        "登录超时（%d 秒），未保存 Cookie。请重新发起登录。" % seconds,
                    )
                    return
                if not _browser_connected(browser) or _page_closed(page):
                    self._finish(
                        generation,
                        "closed",
                        "登录窗口已关闭，未保存 Cookie。",
                        "浏览器窗口已关闭，登录已取消，未保存 Cookie。",
                    )
                    return
                try:
                    cookies = context.cookies()
                except Exception as exc:  # noqa: BLE001
                    if (
                        _looks_closed_error(exc)
                        or not _browser_connected(browser)
                        or _page_closed(page)
                    ):
                        self._finish(
                            generation,
                            "closed",
                            "登录窗口已关闭，未保存 Cookie。",
                            "浏览器窗口已关闭，登录已取消，未保存 Cookie。",
                        )
                        return
                    cookies = []
                selected = select_platform_cookies(cookies, platform)
                header = build_cookie_header(selected)
                if header and self._login_confirmed(platform, selected, header, page):
                    # 保存与取消共用 self._lock：要么在取消前完成保存并置 success，
                    # 要么取消先取得锁并让保存阶段看到 cancel_event 后置 cancelled。
                    with self._lock:
                        if generation != self._generation:
                            return
                        if cancel_event.is_set():
                            self._finish_locked(
                                generation, "cancelled", "已取消登录，未保存 Cookie。", ""
                            )
                            return
                        self._apply_locked(
                            status="saving",
                            message="检测到 %s 登录成功，正在保存 Cookie…" % label,
                        )
                        try:
                            self._save_cookie(platform, header)
                        except Exception as exc:  # noqa: BLE001
                            self._finish_locked(
                                generation,
                                "error",
                                "保存登录 Cookie 失败，未保存 Cookie。",
                                "保存登录 Cookie 失败：%s" % _short(exc, 200),
                            )
                            return
                        self._finish_locked(
                            generation,
                            "success",
                            "%s 登录成功，Cookie 已保存（仅存于本机）。" % label,
                            "",
                        )
                    return
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    continue
                wait_until = time.monotonic() + min(self.poll_interval, remaining)
                while True:
                    if self._cancelled(generation, cancel_event):
                        self._finish(generation, "cancelled", "已取消登录，未保存 Cookie。", "")
                        return
                    left = wait_until - time.monotonic()
                    if left <= 0:
                        break
                    cancel_event.wait(min(0.1, left))
        except Exception as exc:  # noqa: BLE001 - worker 最后一道兜底，不能留下 running=true
            self._finish(
                generation,
                "error",
                "登录窗口异常，未保存 Cookie。",
                "登录窗口异常：%s" % _short(exc, 200),
            )
        finally:
            self._cleanup(page, context, browser, playwright)
            with self._lock:
                if generation == self._generation and self._active:
                    self._finish_locked(
                        generation,
                        "error",
                        "登录窗口异常，未保存 Cookie。",
                        "登录会话异常结束，未保存 Cookie。",
                    )


__all__ = [
    "DEFAULT_DATA_DIR",
    "DEFAULT_TIMEOUT",
    "PLATFORMS",
    "PLATFORM_LABELS",
    "PLATFORM_SPECS",
    "CrawlerLoginError",
    "LoginPlatformError",
    "LoginBusyError",
    "BrowserLaunchError",
    "CrawlerLoginManager",
    "select_platform_cookies",
    "build_cookie_header",
]
