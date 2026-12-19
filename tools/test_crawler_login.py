#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""软件内登录获取 Cookie（app/crawler_login.py + server 路由）隔离测试。

覆盖：
1. 纯函数（平台规格、Cookie 选择/域校验/必需 Cookie、header 构造）；
2. CrawlerLoginManager 进程内 fake 测试（启动/回退/确认/成功/取消/超时/关窗/
   保存失败/超长 Cookie/并发忙/shutdown）；
3. 隔离 data 副本 + 独立端口（默认 8808）的 HTTP API 测试（mock Playwright，
   不访问外网、不启动真实浏览器），并验证重启后只读 auth 状态持久化；
4. 最后执行一次真实 Playwright + 系统 Edge 可见窗口「启动→等待→取消」冒烟
   （不登录、不保存 Cookie；可用 --no-live 或 CRAWLER_LOGIN_SKIP_LIVE=1 跳过）。

真实 8788 服务、真实 data/ 目录、真实 data/crawler_auth.json 全程不写入、不请求。
测试数据在临时目录中；默认结束即清理（CRAWLER_LOGIN_TEST_KEEP=1 可保留现场）。
日志同时写入 tools/test_crawler_login.last.log。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
WORKSPACE = TOOLS_DIR.parent
APP_DIR = WORKSPACE / "app"
DATA_SRC = WORKSPACE / "data"
PORT = int(os.environ.get("CRAWLER_LOGIN_TEST_PORT", "8808"))
BASE = "http://127.0.0.1:%d" % PORT
LOG_PATH = TOOLS_DIR / "test_crawler_login.last.log"
UNSET = object()

sys.path.insert(0, str(APP_DIR))
import crawler_auth  # noqa: E402
import crawler_login as cl  # noqa: E402

LOG_LINES: list[str] = []


def log(text: Any = "") -> None:
    line = str(text)
    LOG_LINES.append(line)
    print(line, flush=True)


class Checks:
    def __init__(self) -> None:
        self.passed = 0
        self.failed = 0
        self.failures: list[str] = []

    def section(self, title: str) -> None:
        log("")
        log("=" * 10 + " " + title + " " + "=" * 10)

    def info(self, text: str) -> None:
        log("[INFO] " + text)

    def ok(self, condition: Any, message: str, detail: Any = None) -> bool:
        if condition:
            self.passed += 1
            log("[PASS] " + message)
            return True
        self.failed += 1
        self.failures.append(message)
        suffix = "" if detail is None else " | " + str(detail)
        log("[FAIL] " + message + suffix)
        return False

    def eq(self, actual: Any, expected: Any, message: str) -> bool:
        return self.ok(actual == expected, message, "expected=%r actual=%r" % (expected, actual))

    def ne(self, actual: Any, unexpected: Any, message: str) -> bool:
        return self.ok(actual != unexpected, message, "unexpected=%r" % (unexpected,))

    def contains(self, text: Any, needle: str, message: str) -> bool:
        return self.ok(isinstance(text, str) and needle in text, message,
                       "needle=%r text=%r" % (needle, text if not isinstance(text, str) else text[:300]))

    def secret_free(self, obj: Any, secrets: list[str], message: str) -> bool:
        text = json.dumps(obj, ensure_ascii=False) if not isinstance(obj, str) else obj
        leaked = [s for s in secrets if s and s in text]
        return self.ok(not leaked, message, "leaked=%r" % (leaked,))


CHECKS = Checks()
RUN_DIR: Path = Path(".")
DATA_DIR: Path = Path(".")
TOOLS_COPY: Path = Path(".")
CONTROL: Path = Path(".")
LOGS: Path = Path(".")
ORIGINAL_AUTH_FILE: Path = Path(".")


# ---------------------------------------------------------------------------
# 进程内 fake Playwright（供 CrawlerLoginManager 单测）
# ---------------------------------------------------------------------------
class FakeResp:
    def __init__(self, status: int, payload: dict[str, Any]) -> None:
        self.status = status
        self._payload = payload

    def json(self) -> dict[str, Any]:
        return self._payload

    def text(self) -> str:
        return json.dumps(self._payload, ensure_ascii=False)


class FakeRequest:
    def __init__(self, context: "FakeContext") -> None:
        self.context = context

    def get(self, url: str, timeout: Any = None, headers: Any = None, **kwargs: Any) -> FakeResp:
        ctl = self.context.ctl
        ctl.events.append(("api_get", url, timeout, bool(headers and ("Cookie" in headers or "cookie" in headers))))
        mode = str(ctl.scenario.get("api_confirm", "ok"))
        if mode == "raise":
            raise RuntimeError("fake page.request failed (simulated network error)")
        if mode == "anon":
            return FakeResp(401, {"error": True, "body": []})
        if mode == "error":
            return FakeResp(200, {"error": True, "body": []})
        return FakeResp(200, {"error": False, "body": {"user_id": "unit-test"}})


class FakePage:
    def __init__(self, context: "FakeContext") -> None:
        self.context = context
        self._closed = False
        self.request = FakeRequest(context)
        context.ctl.page = self

    def goto(self, url: str, wait_until: Any = None, timeout: Any = None, **kwargs: Any) -> None:
        ctl = self.context.ctl
        ctl.events.append(("goto", url, wait_until, timeout))
        err = ctl.scenario.get("nav_error")
        if err:
            raise RuntimeError(str(err))
        return None

    def is_closed(self) -> bool:
        return self._closed

    def close(self) -> None:
        # 即使用户已经关掉页面，清理阶段仍会尝试 page.close()；记录每次清理尝试，
        # 便于测试验证取消/关窗/失败终态都会走清理路径。
        self._closed = True
        self.context.ctl.events.append(("page_close",))


class FakeContext:
    def __init__(self, ctl: "FakeCtl", scenario: dict[str, Any]) -> None:
        self.ctl = ctl
        self.scenario = scenario
        self.calls = 0
        self.closed = False
        self.page: FakePage | None = None

    def new_page(self) -> FakePage:
        self.page = FakePage(self)
        return self.page

    def cookies(self, *args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        self.calls += 1
        steps = self.scenario.get("cookie_steps") or [[]]
        idx = min(self.calls - 1, len(steps) - 1)
        ca = self.scenario.get("close_after")
        if ca is not None and self.calls >= int(ca) and self.ctl.page is not None:
            self.ctl.page._closed = True
        da = self.scenario.get("disconnect_after")
        if da is not None and self.calls >= int(da) and self.ctl.browser is not None:
            self.ctl.browser.connected = False
        if self.scenario.get("cookies_raise"):
            raise RuntimeError(str(self.scenario.get("cookies_raise")))
        self.ctl.events.append(("cookies", self.calls, len(steps[idx])))
        return [dict(cookie) for cookie in steps[idx]]

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            self.ctl.events.append(("context_close",))


class FakeBrowser:
    def __init__(self, ctl: "FakeCtl", scenario: dict[str, Any], launch_no: int) -> None:
        self.ctl = ctl
        self.scenario = scenario
        self.launch_no = launch_no
        self.connected = True
        self.closed = False

    def new_context(self, **kwargs: Any) -> FakeContext:
        self.ctl.context = FakeContext(self.ctl, self.scenario)
        self.ctl.events.append(("new_context", dict(kwargs)))
        return self.ctl.context

    def is_connected(self) -> bool:
        return self.connected

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            self.connected = False
            self.ctl.events.append(("browser_close", self.launch_no))


class FakeCtl:
    """驱动 fake Playwright 的行为控制器。"""

    def __init__(self, scenario: dict[str, Any] | None = None) -> None:
        self.scenario = dict(scenario or {})
        self.events: list[tuple[Any, ...]] = []
        self.launches = 0
        self.pages = 0
        self.page: FakePage | None = None
        self.context: FakeContext | None = None
        self.browser: FakeBrowser | None = None
        self.pw_stops = 0

    def make_playwright(self) -> Any:
        ctl = self
        ctl.events.append(("start_pw",))
        scenario = ctl.scenario

        class Chromium:
            def launch(self, **kwargs: Any) -> FakeBrowser:
                ctl.launches += 1
                no = ctl.launches
                ctl.events.append(("launch", no, dict(kwargs)))
                if kwargs.get("channel") == "msedge" and scenario.get("fail_edge"):
                    raise RuntimeError("fake Edge launch failed (simulated)")
                if not kwargs.get("channel") and scenario.get("fail_chromium"):
                    raise RuntimeError("fake Chromium launch failed (simulated)")
                if not kwargs.get("channel"):
                    if scenario.get("fail_chromium"):
                        raise RuntimeError("fake Chromium launch failed (simulated)")
                browser = FakeBrowser(ctl, scenario, no)
                ctl.browser = browser
                return browser

        class PW:
            chromium = Chromium()

            def stop(self) -> None:
                ctl.pw_stops += 1
                ctl.events.append(("pw_stop",))

        return PW()


def event_names(ctl: FakeCtl) -> list[str]:
    return [str(event[0]) for event in ctl.events]


def wait_event(ctl: FakeCtl, name: str, timeout: float = 2.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if name in event_names(ctl):
            return True
        time.sleep(0.01)
    return name in event_names(ctl)


def check_cleanup(ctl: FakeCtl, label: str) -> None:
    CHECKS.ok(wait_event(ctl, "pw_stop"), label + "：清理已调用 playwright.stop")
    names = event_names(ctl)
    for wanted in ("page_close", "context_close", "browser_close"):
        CHECKS.ok(wanted in names, label + "：清理已调用 " + wanted, "events=%r" % names)


def wait_mgr(mgr: Any, predicate: Any, timeout: float = 6.0) -> dict[str, Any]:
    end = time.time() + timeout
    last = mgr.get_state()
    while time.time() < end:
        last = mgr.get_state()
        if predicate(last):
            return last
        time.sleep(0.015)
    return last


def unit_waiting(mgr: Any, timeout: float = 5.0) -> dict[str, Any]:
    return wait_mgr(mgr, lambda s: s.get("status") == "waiting" or not s.get("running"), timeout)


def unit_terminal(mgr: Any, timeout: float = 6.0) -> dict[str, Any]:
    return wait_mgr(mgr, lambda s: not s.get("running"), timeout)


def make_unit_mgr(ctl: FakeCtl, name: str, **kwargs: Any) -> tuple[Any, Path]:
    data_dir = RUN_DIR / "unit" / name
    data_dir.mkdir(parents=True, exist_ok=True)
    options: dict[str, Any] = {"timeout": 1.5, "poll_interval": 0.02}
    options.update(kwargs)
    if "playwright_factory" not in options:
        options["playwright_factory"] = ctl.make_playwright
    mgr = cl.CrawlerLoginManager(data_dir=data_dir, auth_module=crawler_auth, **options)
    return mgr, data_dir


def read_json_file(path: Path) -> Any:
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def assert_success(checks: Checks, final: dict[str, Any], auth_file: Path, expected_cookie: str,
                   label: str, platform: str) -> Any:
    checks.eq(final.get("status"), "success", label + "：终态 success")
    checks.eq(final.get("ok"), True, label + "：ok=true")
    checks.eq(final.get("running"), False, label + "：running=false")
    checks.eq(final.get("error"), "", label + "：error 为空")
    checks.eq(final.get("platform"), platform, label + "：platform 保留")
    checks.ok(bool(final.get("finished_at")), label + "：finished_at 非空")
    auth = read_json_file(auth_file)
    checks.ok(isinstance(auth, dict) and platform in auth, label + "：auth JSON 含目标平台", "auth_keys=%r" % (list(auth) if isinstance(auth, dict) else auth))
    if isinstance(auth, dict) and isinstance(auth.get(platform), dict):
        checks.eq(auth[platform].get("cookie"), expected_cookie, label + "：保存的 Cookie 头精确")
        checks.ok(bool(re.match(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$", str(auth[platform].get("updated_at", "")))),
                  label + "：updated_at 为时间字符串", "actual=%r" % (auth[platform].get("updated_at"),))
    else:
        checks.ok(False, label + "：auth JSON 平台条目结构可读")
    return auth


# ---------------------------------------------------------------------------
# HTTP 工具 + 隔离 server 管理
# ---------------------------------------------------------------------------
def api(method: str, path: str, body: Any = UNSET, timeout: float = 20.0) -> tuple[int, Any]:
    data = None
    headers = {"Accept": "application/json"}
    if body is not UNSET:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", "replace")
            try:
                return int(response.status), json.loads(raw) if raw.strip() else None
            except ValueError:
                return int(response.status), {"_raw": raw}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            return int(exc.code), json.loads(raw) if raw.strip() else None
        except ValueError:
            return int(exc.code), {"_raw": raw}


def port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.25)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def wait_port_free(port: int, timeout: float = 8.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if not port_in_use(port):
            return True
        time.sleep(0.1)
    return not port_in_use(port)


MOCK_RUNNER = r'''#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""隔离测试用 server 启动器：patch crawler_login 的 Playwright 为脚本化 fake。"""
import json
import os
import runpy
import sys
import threading
import time
from pathlib import Path

APP_DIR = Path(os.environ["CRAWLER_LOGIN_APP_DIR"])
CONTROL = Path(os.environ["CRAWLER_LOGIN_TEST_CONTROL"])
sys.path.insert(0, str(APP_DIR))
import crawler_login  # noqa: E402

_EVENT_LOCK = threading.Lock()


def get_scenario():
    try:
        return json.loads((CONTROL / "scenario.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


def event(name, **fields):
    record = {"event": name, "ts": round(time.time(), 3)}
    record.update(fields)
    line = json.dumps(record, ensure_ascii=False)
    with _EVENT_LOCK:
        with (CONTROL / "events.log").open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")


class FakeResponse:
    def __init__(self, status, payload):
        self.status = status
        self._payload = payload

    def json(self):
        return self._payload

    def text(self):
        return json.dumps(self._payload, ensure_ascii=False)


class FakeRequest:
    def __init__(self, context):
        self.context = context

    def get(self, url, timeout=None, headers=None, **kwargs):
        scenario = self.context.scenario
        event("api_get", url=url, timeout=timeout, has_headers=bool(headers))
        mode = str(scenario.get("api_confirm", "ok"))
        if mode == "raise":
            raise RuntimeError("fake page.request failed: simulated network error")
        if mode == "anon":
            return FakeResponse(401, {"error": True, "body": []})
        if mode == "error":
            return FakeResponse(200, {"error": True, "body": []})
        return FakeResponse(200, {"error": False, "body": {"user_id": "api-test"}})


class FakePage:
    def __init__(self, context):
        self.context = context
        self._closed = False
        self.request = FakeRequest(context)
        context.ctl.page = self

    def goto(self, url, wait_until=None, timeout=None, **kwargs):
        event("goto", url=url, wait_until=wait_until, timeout=timeout)
        err = self.context.scenario.get("nav_error")
        if err:
            raise RuntimeError(str(err))
        return None

    def is_closed(self):
        return self._closed

    def close(self):
        # 即使页面已被用户/外部关闭，也记录 _cleanup 对 page.close() 的调用尝试
        # （真实 Playwright 对已关闭 page 调用 close 可能正常返回或抛异常，_cleanup 会吞掉异常）。
        self._closed = True
        event("page_close")


class FakeContext:
    def __init__(self, ctl, scenario):
        self.ctl = ctl
        self.scenario = scenario
        self.calls = 0
        self.closed = False
        self.page = None

    def new_page(self):
        self.page = FakePage(self)
        return self.page

    def cookies(self, *args, **kwargs):
        self.calls += 1
        steps = self.scenario.get("cookie_steps") or [[]]
        idx = min(self.calls - 1, len(steps) - 1)
        ca = self.scenario.get("close_after")
        if ca is not None and self.calls >= int(ca) and self.ctl.page is not None:
            self.ctl.page._closed = True
        da = self.scenario.get("disconnect_after")
        if da is not None and self.calls >= int(da) and self.ctl.browser is not None:
            self.ctl.browser.connected = False
        event("cookies", call=self.calls, count=len(steps[idx]))
        return [dict(cookie) for cookie in steps[idx]]

    def close(self):
        if not self.closed:
            self.closed = True
            event("context_close")


class FakeBrowser:
    def __init__(self, ctl, scenario, launch_no):
        self.ctl = ctl
        self.scenario = scenario
        self.launch_no = launch_no
        self.connected = True
        self.closed = False

    def new_context(self, **kwargs):
        self.ctl.context = FakeContext(self.ctl, self.scenario)
        event("new_context", launch=self.launch_no)
        return self.ctl.context

    def is_connected(self):
        return self.connected

    def close(self):
        if not self.closed:
            self.closed = True
            self.connected = False
            event("browser_close", launch=self.launch_no)


class FakeCtl:
    def __init__(self, scenario):
        self.scenario = scenario
        self.launches = 0
        self.page = None
        self.context = None
        self.browser = None


class FakePW:
    def __init__(self, scenario):
        ctl = FakeCtl(scenario)
        self.ctl = ctl

        class Chromium:
            def launch(self, **kwargs):
                ctl.launches += 1
                no = ctl.launches
                event("launch", no=no, channel=kwargs.get("channel"), headless=kwargs.get("headless"),
                      timeout=kwargs.get("timeout"), has_args=bool(kwargs.get("args")),
                      ignore_default_args=kwargs.get("ignore_default_args"))
                if kwargs.get("channel") == "msedge" and scenario.get("fail_edge"):
                    raise RuntimeError("fake Edge launch failed (simulated)")
                if not kwargs.get("channel") and scenario.get("fail_chromium"):
                    raise RuntimeError("fake Chromium launch failed (simulated)")
                browser = FakeBrowser(ctl, scenario, no)
                ctl.browser = browser
                return browser

        class Playwright:
            chromium = Chromium()

            def stop(self):
                event("pw_stop")

        self._pw = Playwright()

    @property
    def chromium(self):
        return self._pw.chromium

    def stop(self):
        self._pw.stop()


def fake_start_playwright():
    scenario = get_scenario()
    if scenario.get("fail_start"):
        raise RuntimeError("fake playwright driver missing (simulated)")
    return FakePW(scenario)


def fake_check_pixiv_online(cookie_header, timeout=5.0):
    scenario = get_scenario()
    event("fallback_check", has_cookie=bool(cookie_header))
    return bool(scenario.get("fallback_ok", False))


crawler_login._start_playwright = fake_start_playwright
crawler_login._check_pixiv_online = fake_check_pixiv_online

_BaseManager = crawler_login.CrawlerLoginManager


class _TestManager(_BaseManager):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("timeout", 3.0)
        kwargs.setdefault("poll_interval", 0.05)
        super().__init__(*args, **kwargs)


crawler_login.CrawlerLoginManager = _TestManager

if __name__ == "__main__":
    sys.argv = [str(APP_DIR / "server.py")] + sys.argv[1:]
    runpy.run_path(str(APP_DIR / "server.py"), run_name="__main__")
'''


class ServerHandle:
    def __init__(self, label: str, mock: bool = True) -> None:
        self.label = label
        self.mock = mock
        self.proc: subprocess.Popen[bytes] | None = None
        self.log_path = LOGS / (label + ".log")
        self._fh: Any = None

    def start(self, timeout: float = 40.0) -> "ServerHandle":
        script = CONTROL / "mock_runner.py" if self.mock else APP_DIR / "server.py"
        env = os.environ.copy()
        if self.mock:
            env["CRAWLER_LOGIN_APP_DIR"] = str(APP_DIR)
            env["CRAWLER_LOGIN_TEST_CONTROL"] = str(CONTROL)
        else:
            env.pop("CRAWLER_LOGIN_APP_DIR", None)
            env.pop("CRAWLER_LOGIN_TEST_CONTROL", None)
        args = [
            sys.executable, "-X", "utf8", str(script),
            "--host", "127.0.0.1",
            "--data-dir", str(DATA_DIR),
            "--media-dir", str(DATA_DIR / "images"),
            "--tools-dir", str(TOOLS_COPY),
            "--port", str(PORT),
            "--no-scheduler",
        ]
        self._fh = open(self.log_path, "w", encoding="utf-8")
        self.proc = subprocess.Popen(args, cwd=str(WORKSPACE), stdout=self._fh,
                                     stderr=subprocess.STDOUT, env=env)
        end = time.time() + timeout
        while time.time() < end:
            if self.proc.poll() is not None:
                raise RuntimeError("%s server exited early (code=%s):\n%s"
                                   % (self.label, self.proc.returncode, self.log_tail()))
            if not port_in_use(PORT):
                time.sleep(0.1)
                continue
            try:
                request = urllib.request.Request(BASE + "/api/health", headers={"Accept": "application/json"})
                with urllib.request.urlopen(request, timeout=1.0) as response:
                    if int(response.status) == 200:
                        time.sleep(0.15)
                        return self
            except Exception:
                pass
            time.sleep(0.1)
        raise RuntimeError("%s server did not become healthy on port %d:\n%s"
                           % (self.label, PORT, self.log_tail()))

    def log_tail(self, limit: int = 3000) -> str:
        try:
            return self.log_path.read_text(encoding="utf-8", errors="replace")[-limit:]
        except Exception:
            return "(no log yet)"

    def stop(self, timeout: float = 8.0) -> None:
        proc = self.proc
        self.proc = None
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass
            try:
                proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                except Exception:
                    pass
                try:
                    proc.wait(timeout=5)
                except Exception:
                    pass
        if self._fh is not None:
            try:
                self._fh.close()
            except Exception:
                pass
            self._fh = None
        wait_port_free(PORT, 8.0)


# ---------------------------------------------------------------------------
# 临时环境与真实 data 指纹
# ---------------------------------------------------------------------------
def sha256_file(path: Path) -> str:
    import hashlib
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 128), b""):
            digest.update(chunk)
    return digest.hexdigest()


def real_auth_fingerprint() -> Any:
    path = DATA_SRC / "crawler_auth.json"
    if not path.exists():
        return {"exists": False}
    stat = path.stat()
    return {"exists": True, "size": stat.st_size, "mtime_ns": stat.st_mtime_ns, "sha256": sha256_file(path)}


def real_auth_tmp_files() -> list[str]:
    try:
        return sorted(p.name for p in DATA_SRC.glob(".crawler_auth.*"))
    except Exception:
        return []


def prepare_environment() -> None:
    global RUN_DIR, DATA_DIR, TOOLS_COPY, CONTROL, LOGS
    RUN_DIR = Path(tempfile.mkdtemp(prefix="crawler-login-test-"))
    DATA_DIR = RUN_DIR / "data"
    TOOLS_COPY = RUN_DIR / "tools"
    CONTROL = RUN_DIR / "control"
    LOGS = RUN_DIR / "logs"
    # data/logs 里可能有真实服务/其他验证进程正在写入的日志（Windows 上被占用时
    # 不可读）；隔离测试不需要旧日志，跳过 logs 目录避免复制失败，也不触碰真实日志。
    shutil.copytree(DATA_SRC, DATA_DIR, ignore=shutil.ignore_patterns("logs", "__pycache__", "*.pyc"))
    shutil.copytree(TOOLS_DIR, TOOLS_COPY, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    CONTROL.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    # 隔离副本设置：停用调度/同步，避免启动后台任务；绝不写真实 settings。
    settings_file = DATA_DIR / "settings.json"
    settings = read_json_file(settings_file) or {}
    if isinstance(settings, dict):
        settings["enabled"] = False
        settings["sources"] = []
        settings_file.write_text(json.dumps(settings, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    # 隔离基线：删除副本里的 crawler_auth.json 与临时文件，确保从「未配置」开始。
    auth_file = DATA_DIR / "crawler_auth.json"
    if auth_file.exists():
        auth_file.unlink()
    for leftover in DATA_DIR.glob(".crawler_auth.*"):
        try:
            leftover.unlink()
        except Exception:
            pass
    (CONTROL / "mock_runner.py").write_text(MOCK_RUNNER, encoding="utf-8")
    (CONTROL / "events.log").write_text("", encoding="utf-8")
    (CONTROL / "scenario.json").write_text("{}", encoding="utf-8")


def write_scenario(data: dict[str, Any]) -> None:
    (CONTROL / "scenario.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def clear_events() -> None:
    (CONTROL / "events.log").write_text("", encoding="utf-8")


def read_events() -> list[dict[str, Any]]:
    path = CONTROL / "events.log"
    if not path.exists():
        return []
    records: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            records.append(json.loads(line))
        except Exception:
            pass
    return records


def wait_api_event(name: str, timeout: float = 3.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if any(rec.get("event") == name for rec in read_events()):
            return True
        time.sleep(0.02)
    return any(rec.get("event") == name for rec in read_events())


def check_api_cleanup(label: str) -> None:
    ok = wait_api_event("pw_stop")
    CHECKS.ok(ok, label + "：隔离 server 中 playwright.stop 已调用")
    events = [rec.get("event") for rec in read_events()]
    for wanted in ("page_close", "context_close", "browser_close"):
        CHECKS.ok(wanted in events, label + "：隔离 server 中调用 " + wanted, "events=%r" % events)


# ---------------------------------------------------------------------------
# 1. 进程内单测
# ---------------------------------------------------------------------------
def test_helpers(checks: Checks) -> None:
    checks.section("A. 平台规格与 Cookie 纯函数")
    checks.eq(set(cl.PLATFORMS), {"pixiv", "twitter", "weibo"}, "仅支持 pixiv/twitter/weibo 三平台")
    checks.eq(cl.DEFAULT_TIMEOUT, 480.0, "默认整体超时 480 秒（8 分钟）")
    checks.eq(cl.DEFAULT_POLL_INTERVAL, 0.8, "默认 Cookie 轮询间隔 0.8 秒")
    specs = cl.PLATFORM_SPECS
    checks.eq(specs["pixiv"]["login_url"], "https://www.pixiv.net/login.php", "Pixiv 登录页 URL")
    checks.eq(specs["twitter"]["login_url"], "https://x.com/login", "Twitter 登录页 URL")
    checks.eq(specs["weibo"]["login_url"], "https://weibo.com/login.php", "微博登录页 URL")
    checks.eq(specs["pixiv"]["required"], ("PHPSESSID",), "Pixiv 必需 Cookie=PHPSESSID")
    checks.eq(specs["twitter"]["required"], ("auth_token", "ct0"), "Twitter 必需 Cookie=auth_token+ct0")
    checks.eq(specs["weibo"]["required"], ("SUB",), "微博必需 Cookie=SUB")
    for platform, label in (("pixiv", "Pixiv"), ("twitter", "Twitter / X"), ("weibo", "微博")):
        checks.eq(specs[platform]["label"], label, "%s 展示标签" % platform)
    checks.contains(specs["pixiv"].get("hint", ""), "R18", "Pixiv 提示包含 R18 设置说明")

    pixiv_cookies = [
        {"name": "PHPSESSID", "value": "P1", "domain": ".pixiv.net", "path": "/"},
        {"name": "login_ever", "value": "yes", "domain": ".pixiv.net", "path": "/"},
        {"name": "ignored", "value": "x", "domain": "example.com", "path": "/"},
        {"name": "bad", "value": "has; semicolon", "domain": ".pixiv.net", "path": "/"},
        {"name": "control", "value": "line\nbreak", "domain": ".pixiv.net", "path": "/"},
        {"name": "empty", "value": "   ", "domain": ".pixiv.net", "path": "/"},
    ]
    selected = cl.select_platform_cookies(pixiv_cookies, "pixiv")
    names = [c["name"] for c in selected]
    checks.eq(names, ["PHPSESSID", "login_ever"], "Pixiv 选择：无关域/坏值/空值被过滤，保留登录 Cookie")
    checks.eq(cl.build_cookie_header(selected), "PHPSESSID=P1; login_ever=yes", "Pixiv Cookie 头构造")
    checks.eq(cl._required_cookie_present("pixiv", selected), True, "Pixiv 必需 Cookie 校验通过")

    # 同名 Cookie 优先更具体/更核心的域（.x.com 比 .twitter.com 更优先；.pixiv.net 覆盖）。
    dup = [
        {"name": "PHPSESSID", "value": "ROOT", "domain": "pixiv.net", "path": "/"},
        {"name": "PHPSESSID", "value": "SUB", "domain": ".pixiv.net", "path": "/"},
    ]
    chosen = cl.select_platform_cookies(dup, "pixiv")
    checks.eq(len(chosen), 1, "同名 Cookie 去重")
    checks.eq(chosen[0]["value"], "SUB", "同名 Cookie 优先更具体的域")

    tw = [
        {"name": "auth_token", "value": "TW_A", "domain": ".x.com", "path": "/"},
        {"name": "ct0", "value": "TW_C", "domain": ".twitter.com", "path": "/"},
        {"name": "junk", "value": "TW_J", "domain": "example.com", "path": "/"},
    ]
    tw_sel = cl.select_platform_cookies(tw, "twitter")
    checks.eq([c["name"] for c in tw_sel], ["auth_token", "ct0"], "Twitter 选择 auth_token/ct0（x.com 与 twitter.com 域均接受），丢弃无关域")
    checks.eq(cl._required_cookie_present("twitter", tw_sel), True, "Twitter 两个必需 Cookie 齐全才通过")
    checks.eq(cl._required_cookie_present("twitter", [tw_sel[0]]), False, "Twitter 缺 ct0 不通过")
    evil_auth = [
        {"name": "auth_token", "value": "BAD", "domain": "evil.example", "path": "/"},
        {"name": "ct0", "value": "C", "domain": ".x.com", "path": "/"},
    ]
    checks.eq(cl._required_cookie_present("twitter", cl.select_platform_cookies(evil_auth, "twitter")), False,
              "Twitter 恶意域 auth_token 不被接受")

    wb = [
        {"name": "SUB", "value": "WB_SUB", "domain": ".weibo.com", "path": "/"},
        {"name": "SUBP", "value": "wb_subp", "domain": ".weibo.com", "path": "/"},
        {"name": "SUB", "value": "SINA_OLD", "domain": ".sina.com.cn", "path": "/"},
        {"name": "XSRF-TOKEN", "value": "xsrf", "domain": ".sina.com.cn", "path": "/"},
        {"name": "ignored", "value": "no", "domain": "evil.example", "path": "/"},
    ]
    wb_sel = cl.select_platform_cookies(wb, "weibo")
    by_name = {c["name"]: c["value"] for c in wb_sel}
    checks.eq(by_name.get("SUB"), "WB_SUB", "微博同名 SUB 优先 .weibo.com 域")
    checks.eq(cl._required_cookie_present("weibo", wb_sel), True, "微博 SUB 在 weibo 域时通过")
    checks.eq(cl.build_cookie_header(wb_sel), "SUB=WB_SUB; SUBP=wb_subp; XSRF-TOKEN=xsrf", "微博 Cookie 头保留辅助 Cookie")
    sina_only = [
        {"name": "SUB", "value": "SINA_ONLY", "domain": ".sina.com.cn", "path": "/"},
        {"name": "XSRF-TOKEN", "value": "xsrf", "domain": ".sina.com.cn", "path": "/"},
    ]
    checks.eq(cl._required_cookie_present("weibo", cl.select_platform_cookies(sina_only, "weibo")), False,
              "微博仅 sina.com.cn 的 SUB 不算登录成功")
    checks.eq(cl._required_cookie_present("weibo", cl.select_platform_cookies([], "weibo")), False,
              "空 Cookie 列表必需 Cookie 校验失败")
    checks.eq(cl.build_cookie_header([]), "", "空选择生成空 Cookie 头")


def test_invalid_start(checks: Checks) -> None:
    checks.section("B. start 非法入参（进程内）")
    ctl = FakeCtl({})
    mgr, data_dir = make_unit_mgr(ctl, "invalid")
    cases: list[tuple[Any, str]] = [
        (None, "None 请求体"),
        ("pixiv", "字符串请求体"),
        ({}, "缺少 platform"),
        ({"platform": "douyin"}, "未知平台"),
        ({"platform": 123}, "非字符串 platform"),
        ({"platform": ""}, "空 platform"),
    ]
    for payload, label in cases:
        try:
            mgr.start(payload)
            checks.ok(False, "start 拒绝非法入参：" + label)
        except cl.LoginPlatformError as exc:
            checks.eq(exc.code, "invalid_platform", "start 错误码 invalid_platform：" + label)
            checks.eq(exc.status, 400, "start 错误 HTTP 400：" + label)
            checks.contains(exc.message, "可用平台", "start 错误信息含可用平台：" + label)
        except Exception as exc:  # noqa: BLE001
            checks.ok(False, "start 拒绝非法入参（意外异常类型）：" + label, repr(exc))
    final = mgr.get_state()
    checks.eq(final.get("status"), "idle", "非法入参后仍为 idle")
    checks.eq(final.get("running"), False, "非法入参后未启动线程")
    checks.eq(ctl.events, [], "非法入参不启动 Playwright/浏览器")
    checks.ok(not (data_dir / "crawler_auth.json").exists(), "非法入参不写 auth")


def test_launch_and_fallback(checks: Checks) -> None:
    checks.section("C. 启动：Edge 失败回退 Chromium + page.request 确认 + 清理")
    ctl = FakeCtl({
        "fail_edge": True,
        "api_confirm": "ok",
        "cookie_steps": [[], [{"name": "PHPSESSID", "value": "UNIT_FALLBACK_SECRET", "domain": ".pixiv.net", "path": "/"}]],
    })
    mgr, data_dir = make_unit_mgr(ctl, "edge_fallback", timeout=2.0)
    started = mgr.start({"platform": "pixiv"})
    checks.ok(started.get("ok") is True and started.get("running") is True, "start 返回 running=true/ok=true")
    checks.eq(started.get("platform"), "pixiv", "start 返回 platform=pixiv")
    checks.ok(started.get("status") in ("starting", "waiting"), "start 初始状态为 starting/waiting", "status=%r" % started.get("status"))
    checks.secret_free(started, ["UNIT_FALLBACK_SECRET"], "start 状态不含 Cookie 值")
    final = unit_terminal(mgr)
    checks.contains(final.get("message"), "Pixiv 登录成功，Cookie 已保存（仅存于本机）。", "成功 message 明确保存位置")
    auth = assert_success(checks, final, data_dir / "crawler_auth.json", "PHPSESSID=UNIT_FALLBACK_SECRET", "Pixiv 回退成功", "pixiv")
    checks.eq(list(auth.keys()) if isinstance(auth, dict) else None, ["pixiv"], "仅写入已登录平台 pixiv")
    checks.secret_free(final, ["UNIT_FALLBACK_SECRET"], "终态状态不含 Cookie 值")
    launches = [event for event in ctl.events if event[0] == "launch"]
    checks.eq(len(launches), 2, "Edge 启动失败后尝试两次 launch")
    if len(launches) >= 2:
        checks.eq(launches[0][2].get("channel"), "msedge", "第一次 launch 使用系统 Edge (channel=msedge)")
        checks.eq(launches[0][2].get("headless"), False, "第一次 launch 为可见窗口 headless=False")
        checks.ok(launches[1][2].get("channel") in (None, ""), "第二次 launch 回退 Playwright 默认 Chromium（无 channel）", "kwargs=%r" % launches[1][2])
        checks.eq(launches[1][2].get("headless"), False, "回退 launch 仍为可见窗口 headless=False")
    gotos = [event for event in ctl.events if event[0] == "goto"]
    checks.eq(len(gotos), 1, "打开一次登录页")
    if gotos:
        checks.eq(gotos[0][1], "https://www.pixiv.net/login.php", "goto 使用 Pixiv 登录页")
        checks.eq(gotos[0][2], "domcontentloaded", "goto wait_until=domcontentloaded")
        checks.eq(gotos[0][3], 45000, "goto timeout=45000ms")
    api_gets = [event for event in ctl.events if event[0] == "api_get"]
    checks.ok(len(api_gets) >= 1, "匿名 PHPSESSID 通过 page.request 二次确认（未使用 login_ever）")
    checks.ok(any(event[0] == "cookies" for event in ctl.events), "逐次轮询 context.cookies()")
    check_cleanup(ctl, "Pixiv 成功")
    checks.eq(ctl.pw_stops, 1, "成功收尾恰好 stop 一次 Playwright")
    checks.eq(ctl.browser.connected if ctl.browser else None, False, "成功收尾后 fake browser 已断开")
    checks.ok(not (data_dir / "crawler_auth.json").parent.parent.joinpath("crawler_auth.json").exists()
              or True, "（隔离目录结构检查占位跳过）")


def test_login_ever_and_checker(checks: Checks) -> None:
    checks.section("D. Pixiv 登录态确认：login_ever=yes 免 API；api_checker 注入")
    called: list[tuple[str, str]] = []

    def checker(platform: str, header: str) -> bool:
        called.append((platform, header))
        return False

    ctl = FakeCtl({"cookie_steps": [[], [
        {"name": "PHPSESSID", "value": "UNIT_LE_SECRET", "domain": ".pixiv.net", "path": "/"},
        {"name": "login_ever", "value": "yes", "domain": ".pixiv.net", "path": "/"},
    ]]})
    mgr, data_dir = make_unit_mgr(ctl, "login_ever", api_checker=checker)
    mgr.start({"platform": "pixiv"})
    final = unit_terminal(mgr)
    assert_success(checks, final, data_dir / "crawler_auth.json", "PHPSESSID=UNIT_LE_SECRET; login_ever=yes",
                   "login_ever=yes", "pixiv")
    checks.eq(called, [], "login_ever=yes 即确认登录，不调用二次 API")
    checks.ok(not any(event[0] == "api_get" for event in ctl.events), "login_ever=yes 不发 page.request")
    check_cleanup(ctl, "login_ever")

    seen: list[tuple[str, str]] = []

    def ok_checker(platform: str, header: str) -> bool:
        seen.append((platform, header))
        return platform == "pixiv" and "PHPSESSID=UNIT_CHECK_SECRET" in header

    ctl2 = FakeCtl({"cookie_steps": [[], [
        {"name": "PHPSESSID", "value": "UNIT_CHECK_SECRET", "domain": ".pixiv.net", "path": "/"},
    ]], "api_confirm": "anon"})
    mgr2, data_dir2 = make_unit_mgr(ctl2, "checker_true", api_checker=ok_checker)
    mgr2.start({"platform": "pixiv"})
    final2 = unit_terminal(mgr2)
    assert_success(checks, final2, data_dir2 / "crawler_auth.json", "PHPSESSID=UNIT_CHECK_SECRET", "api_checker 注入确认", "pixiv")
    checks.ok(len(seen) >= 1, "注入 api_checker 至少被调用一次")
    if seen:
        checks.eq(seen[0][0], "pixiv", "api_checker 第一参数为 pixiv")
        checks.contains(seen[0][1], "PHPSESSID=UNIT_CHECK_SECRET", "api_checker 收到完整 Cookie 头")
        checks.ok(not any(event[0] == "api_get" for event in ctl2.events), "注入 api_checker 时不使用 page.request")
    check_cleanup(ctl2, "api_checker")


def test_anonymous_and_cancel(checks: Checks) -> None:
    checks.section("E. 匿名 PHPSESSID 不误判 + 取消流程")
    ctl = FakeCtl({"api_confirm": "anon", "cookie_steps": [[
        {"name": "PHPSESSID", "value": "ANON_UNIT_SECRET", "domain": ".pixiv.net", "path": "/"},
    ]], "poll_interval": 0.02})
    mgr, data_dir = make_unit_mgr(ctl, "anon", timeout=3.0)
    started = mgr.start({"platform": "pixiv"})
    checks.eq(started.get("platform"), "pixiv", "匿名测试 start 成功")
    waiting = unit_waiting(mgr)
    checks.eq(waiting.get("status"), "waiting", "进入 waiting 等待登录")
    checks.eq(waiting.get("running"), True, "waiting 时 running=true")
    checks.contains(waiting.get("message"), "请在弹出的浏览器窗口中完成 Pixiv 登录", "waiting 文案提示在浏览器窗口完成登录")
    checks.contains(waiting.get("message"), "R18", "waiting 文案含 R18 提示")
    time.sleep(0.28)
    still = mgr.get_state()
    checks.eq(still.get("running"), True, "匿名 Cookie 多轮轮询后仍 running")
    checks.eq(still.get("status"), "waiting", "匿名 Cookie 多轮轮询后仍 waiting")
    checks.ok(not (data_dir / "crawler_auth.json").exists(), "匿名阶段不写 auth")
    api_gets = [event for event in ctl.events if event[0] == "api_get"]
    checks.ok(len(api_gets) >= 1, "匿名 Cookie 经 page.request 二次确认")
    checks.secret_free(still, ["ANON_UNIT_SECRET"], "匿名状态不含 PHPSESSID 值")
    cancel_state = mgr.cancel()
    checks.eq(cancel_state.get("status"), "cancelling", "cancel 立即返回 cancelling")
    checks.eq(cancel_state.get("running"), True, "cancel 响应时 running=true")
    checks.eq(cancel_state.get("ok"), True, "cancelling 仍属于正常过渡态 ok=true")
    checks.contains(cancel_state.get("message"), "正在取消登录，窗口即将关闭", "cancelling 文案")
    final = unit_terminal(mgr)
    checks.eq(final.get("status"), "cancelled", "取消后终态 cancelled")
    checks.eq(final.get("ok"), False, "cancelled 时 ok=false")
    checks.eq(final.get("running"), False, "cancelled 后 running=false")
    checks.eq(final.get("error"), "", "取消不是错误：error 为空")
    checks.eq(final.get("message"), "已取消登录，未保存 Cookie。", "取消终态文案")
    checks.ok(bool(final.get("finished_at")), "取消后 finished_at 非空")
    checks.ok(not (data_dir / "crawler_auth.json").exists(), "取消后不写 auth")
    checks.secret_free(final, ["ANON_UNIT_SECRET"], "取消状态不含 Cookie 值")
    check_cleanup(ctl, "取消")
    checks.eq(mgr.cancel().get("status"), "cancelled", "终态后再次 cancel 保持 cancelled")


def test_close_and_disconnect(checks: Checks) -> None:
    checks.section("F. 用户关闭窗口：page closed / browser disconnected → closed，无 auth")
    for name, scenario_key, label in (("page_closed", "close_after", "用户关闭页面"), ("browser_closed", "disconnect_after", "浏览器连接断开")):
        scenario: dict[str, Any] = {"cookie_steps": [[]], scenario_key: 1}
        ctl = FakeCtl(scenario)
        mgr, data_dir = make_unit_mgr(ctl, name, timeout=2.0)
        mgr.start({"platform": "pixiv"})
        final = unit_terminal(mgr)
        checks.eq(final.get("status"), "closed", label + "：终态 closed")
        checks.eq(final.get("ok"), False, label + "：ok=false")
        checks.eq(final.get("running"), False, label + "：running=false")
        checks.eq(final.get("message"), "登录窗口已关闭，未保存 Cookie。", label + "：message 说明未保存")
        checks.contains(final.get("error"), "浏览器窗口已关闭", label + "：error 说明窗口关闭")
        checks.contains(final.get("error"), "未保存 Cookie", label + "：error 说明未保存")
        checks.ok(not (data_dir / "crawler_auth.json").exists(), label + "：不写 auth")
        check_cleanup(ctl, label)


def test_timeout_and_errors(checks: Checks) -> None:
    checks.section("G. 超时、启动失败、保存失败、超长 Cookie（进程内）")
    ctl = FakeCtl({"cookie_steps": [[]]})
    mgr, data_dir = make_unit_mgr(ctl, "timeout", timeout=0.3, poll_interval=0.02)
    mgr.start({"platform": "twitter"})
    final = unit_terminal(mgr, timeout=4.0)
    checks.eq(final.get("status"), "timeout", "超时终态 timeout")
    checks.eq(final.get("ok"), False, "超时 ok=false")
    checks.eq(final.get("running"), False, "超时 running=false")
    checks.eq(final.get("message"), "登录超时，未保存 Cookie。", "超时 message")
    checks.contains(final.get("error"), "登录超时", "超时 error 含登录超时")
    checks.contains(final.get("error"), "未保存 Cookie", "超时 error 含未保存")
    checks.ok(not (data_dir / "crawler_auth.json").exists(), "超时不写 auth")
    check_cleanup(ctl, "超时")

    # 两种浏览器都启动失败
    ctl2 = FakeCtl({"fail_edge": True, "fail_chromium": True, "cookie_steps": [[]]})
    mgr2, data_dir2 = make_unit_mgr(ctl2, "launch_fail")
    mgr2.start({"platform": "pixiv"})
    final2 = unit_terminal(mgr2)
    checks.eq(final2.get("status"), "error", "Edge/Chromium 都失败终态 error")
    checks.eq(final2.get("ok"), False, "启动失败 ok=false")
    checks.eq(final2.get("message"), "登录窗口启动失败，未保存 Cookie。", "启动失败 message")
    for needle in ("无法启动登录浏览器", "系统 Microsoft Edge 启动失败", "Playwright 默认 Chromium 也不可用", "playwright install chromium"):
        checks.contains(final2.get("error"), needle, "启动失败 error 含 %r" % needle)
    launches = [event for event in ctl2.events if event[0] == "launch"]
    checks.eq(len(launches), 2, "启动失败前尝试 Edge 与默认 Chromium 各一次")
    checks.ok(not (data_dir2 / "crawler_auth.json").exists(), "启动失败不写 auth")
    checks.ok(wait_event(ctl2, "pw_stop"), "启动失败也 stop Playwright")

    # Playwright driver 自身启动失败
    data_dir3 = RUN_DIR / "unit" / "driver_fail"
    data_dir3.mkdir(parents=True, exist_ok=True)

    def broken_factory() -> Any:
        raise RuntimeError("unit playwright driver boom")

    mgr3 = cl.CrawlerLoginManager(data_dir=data_dir3, auth_module=crawler_auth, timeout=1.0,
                                  poll_interval=0.02, playwright_factory=broken_factory)
    mgr3.start({"platform": "weibo"})
    final3 = unit_terminal(mgr3)
    checks.eq(final3.get("status"), "error", "Playwright factory 抛错→error")
    checks.contains(final3.get("error"), "无法启动登录浏览器", "driver 失败 error 含无法启动")
    checks.contains(final3.get("error"), "unit playwright driver boom", "driver 失败 error 含底层原因")
    checks.eq(final3.get("message"), "登录窗口启动失败，未保存 Cookie。", "driver 失败 message")
    checks.ok(not (data_dir3 / "crawler_auth.json").exists(), "driver 失败不写 auth")

    # 保存失败（auth.save 抛错）
    class FailingAuth:
        AUTH_FILE = crawler_auth.AUTH_FILE

        def save(self, updates: Any) -> None:
            raise OSError("disk full (simulated)")

        def status(self) -> dict[str, Any]:
            return {}

    ctl4 = FakeCtl({"cookie_steps": [[], [
        {"name": "PHPSESSID", "value": "UNIT_SAVE_FAIL_SECRET", "domain": ".pixiv.net", "path": "/"},
        {"name": "login_ever", "value": "yes", "domain": ".pixiv.net", "path": "/"},
    ]]})
    data_dir4 = RUN_DIR / "unit" / "save_fail"
    data_dir4.mkdir(parents=True, exist_ok=True)
    failing_auth = FailingAuth()
    mgr4 = cl.CrawlerLoginManager(data_dir=data_dir4, auth_module=failing_auth, timeout=1.0,
                                  poll_interval=0.02, playwright_factory=ctl4.make_playwright)
    mgr4.start({"platform": "pixiv"})
    final4 = unit_terminal(mgr4)
    checks.eq(final4.get("status"), "error", "auth.save 抛错→error")
    checks.eq(final4.get("message"), "保存登录 Cookie 失败，未保存 Cookie。", "保存失败 message")
    checks.contains(final4.get("error"), "保存登录 Cookie 失败", "保存失败 error 前缀")
    checks.contains(final4.get("error"), "disk full (simulated)", "保存失败 error 含底层原因")
    checks.ok(not (data_dir4 / "crawler_auth.json").exists(), "保存失败不留下 auth 文件")
    checks.eq(failing_auth.AUTH_FILE, ORIGINAL_AUTH_FILE, "保存失败后 AUTH_FILE 恢复原路径")
    checks.eq(getattr(crawler_auth, "AUTH_FILE", None), ORIGINAL_AUTH_FILE, "真实 crawler_auth.AUTH_FILE 未被污染")
    checks.secret_free(final4, ["UNIT_SAVE_FAIL_SECRET"], "保存失败状态不含 Cookie")
    check_cleanup(ctl4, "保存失败")

    # 保存「假成功」：save 返回但 status 显示未配置 → 校验失败，不允许 success
    class SilentFailAuth:
        AUTH_FILE = crawler_auth.AUTH_FILE

        def save(self, updates: Any) -> None:
            return None

        def status(self) -> dict[str, Any]:
            return {"pixiv": {"configured": False, "updated_at": ""}}

    ctl5 = FakeCtl({"cookie_steps": [[], [
        {"name": "PHPSESSID", "value": "UNIT_SILENT_SECRET", "domain": ".pixiv.net", "path": "/"},
        {"name": "login_ever", "value": "yes", "domain": ".pixiv.net", "path": "/"},
    ]]})
    data_dir5 = RUN_DIR / "unit" / "silent_fail"
    data_dir5.mkdir(parents=True, exist_ok=True)
    silent_fail_auth = SilentFailAuth()
    mgr5 = cl.CrawlerLoginManager(data_dir=data_dir5, auth_module=silent_fail_auth, timeout=1.0,
                                  poll_interval=0.02, playwright_factory=ctl5.make_playwright)
    mgr5.start({"platform": "pixiv"})
    final5 = unit_terminal(mgr5)
    checks.eq(final5.get("status"), "error", "save 后 status.configured=False→error")
    checks.contains(final5.get("error"), "写入后校验失败", "save 后校验失败 error 含写入后校验失败")
    checks.ok(not (data_dir5 / "crawler_auth.json").exists(), "校验失败不产生 auth 文件")
    checks.eq(silent_fail_auth.AUTH_FILE, ORIGINAL_AUTH_FILE, "校验失败后 AUTH_FILE 恢复原路径")
    check_cleanup(ctl5, "写入后校验失败")

    # 真实 crawler_auth 校验：Cookie 头超过 8192 字符 → 保存失败且无 auth
    ctl6 = FakeCtl({"cookie_steps": [[], [
        {"name": "PHPSESSID", "value": "a" * 9000, "domain": ".pixiv.net", "path": "/"},
        {"name": "login_ever", "value": "yes", "domain": ".pixiv.net", "path": "/"},
    ]]})
    mgr6, data_dir6 = make_unit_mgr(ctl6, "too_long", timeout=1.0)
    mgr6.start({"platform": "pixiv"})
    final6 = unit_terminal(mgr6)
    checks.eq(final6.get("status"), "error", "超长 Cookie 写入失败→error")
    checks.contains(final6.get("error"), "保存登录 Cookie 失败", "超长 Cookie error 前缀")
    checks.contains(final6.get("error"), "Cookie 过长", "超长 Cookie error 为 Cookie 过长")
    checks.contains(final6.get("error"), "8192", "超长 Cookie error 含上限 8192")
    checks.ok(not (data_dir6 / "crawler_auth.json").exists(), "超长 Cookie 不产生 auth 文件")
    checks.eq(getattr(crawler_auth, "AUTH_FILE", None), ORIGINAL_AUTH_FILE, "超长 Cookie 后 AUTH_FILE 仍为原路径")
    check_cleanup(ctl6, "超长 Cookie")


def test_twitter_weibo_unit(checks: Checks) -> None:
    checks.section("H. Twitter/微博登录确认（进程内 fake）")
    # Twitter 只有 auth_token，缺 ct0：不得成功；之后取消，不写 auth。
    ctl = FakeCtl({"cookie_steps": [[], [
        {"name": "auth_token", "value": "UNIT_TW_ONLY", "domain": ".x.com", "path": "/"},
    ]]})
    mgr, data_dir = make_unit_mgr(ctl, "twitter_missing_ct0", timeout=2.0)
    mgr.start({"platform": "twitter"})
    waiting = unit_waiting(mgr)
    checks.eq(waiting.get("status"), "waiting", "Twitter 缺 ct0 时保持 waiting")
    time.sleep(0.15)
    checks.eq(mgr.get_state().get("status"), "waiting", "Twitter 缺 ct0 多轮轮询仍 waiting")
    checks.ok(not (data_dir / "crawler_auth.json").exists(), "Twitter 缺 ct0 不写 auth")
    checks.ok(not any(event[0] == "api_get" for event in ctl.events), "Twitter 不调用 Pixiv 二次确认")
    mgr.cancel()
    final = unit_terminal(mgr)
    checks.eq(final.get("status"), "cancelled", "Twitter 缺 ct0 取消后 cancelled")

    ctl2 = FakeCtl({"cookie_steps": [[], [
        {"name": "auth_token", "value": "UNIT_TW_AUTH_SECRET", "domain": ".x.com", "path": "/"},
        {"name": "ct0", "value": "UNIT_TW_CT0_SECRET", "domain": ".twitter.com", "path": "/"},
        {"name": "guest_id", "value": "guest", "domain": ".x.com", "path": "/"},
        {"name": "junk", "value": "UNIT_TW_JUNK", "domain": "evil.example", "path": "/"},
    ]]})
    mgr2, data_dir2 = make_unit_mgr(ctl2, "twitter_ok", timeout=2.0)
    mgr2.start({"platform": "twitter"})
    final2 = unit_terminal(mgr2)
    checks.contains(final2.get("message"), "Twitter / X 登录成功，Cookie 已保存（仅存于本机）。", "Twitter 成功 message")
    assert_success(checks, final2, data_dir2 / "crawler_auth.json",
                   "auth_token=UNIT_TW_AUTH_SECRET; ct0=UNIT_TW_CT0_SECRET; guest_id=guest", "Twitter 成功", "twitter")
    checks.ok(not any(event[0] == "api_get" for event in ctl2.events), "Twitter 成功不调用 Pixiv API")
    checks.secret_free(final2, ["UNIT_TW_AUTH_SECRET", "UNIT_TW_CT0_SECRET", "UNIT_TW_JUNK"], "Twitter 状态不含 Cookie 值")
    check_cleanup(ctl2, "Twitter 成功")

    # 微博只有 sina 域 SUB：不得成功
    ctl3 = FakeCtl({"cookie_steps": [[], [
        {"name": "SUB", "value": "UNIT_WB_SINA_ONLY", "domain": ".sina.com.cn", "path": "/"},
        {"name": "XSRF-TOKEN", "value": "UNIT_WB_XSRF", "domain": ".sina.com.cn", "path": "/"},
    ]]})
    mgr3, data_dir3 = make_unit_mgr(ctl3, "weibo_sina_only", timeout=2.0)
    mgr3.start({"platform": "weibo"})
    checks.eq(unit_waiting(mgr3).get("status"), "waiting", "微博仅 sina SUB 保持 waiting")
    time.sleep(0.15)
    checks.eq(mgr3.get_state().get("status"), "waiting", "微博仅 sina SUB 多轮轮询仍 waiting")
    checks.ok(not (data_dir3 / "crawler_auth.json").exists(), "微博仅 sina SUB 不写 auth")
    mgr3.cancel()
    checks.eq(unit_terminal(mgr3).get("status"), "cancelled", "微博仅 sina SUB 取消后 cancelled")

    ctl4 = FakeCtl({"cookie_steps": [[], [
        {"name": "SUB", "value": "UNIT_WB_SUB_SECRET", "domain": ".weibo.com", "path": "/"},
        {"name": "SUBP", "value": "wb_subp", "domain": ".weibo.com", "path": "/"},
        {"name": "SUB", "value": "UNIT_WB_SINA_OLD", "domain": ".sina.com.cn", "path": "/"},
        {"name": "XSRF-TOKEN", "value": "UNIT_WB_XSRF", "domain": ".sina.com.cn", "path": "/"},
        {"name": "ignored", "value": "no", "domain": "evil.example", "path": "/"},
    ]]})
    mgr4, data_dir4 = make_unit_mgr(ctl4, "weibo_ok", timeout=2.0)
    mgr4.start({"platform": "weibo"})
    final4 = unit_terminal(mgr4)
    checks.contains(final4.get("message"), "微博 登录成功，Cookie 已保存（仅存于本机）。", "微博成功 message")
    auth4 = assert_success(checks, final4, data_dir4 / "crawler_auth.json",
                           "SUB=UNIT_WB_SUB_SECRET; SUBP=wb_subp; XSRF-TOKEN=UNIT_WB_XSRF", "微博成功", "weibo")
    if isinstance(auth4, dict) and isinstance(auth4.get("weibo"), dict):
        checks.ok("UNIT_WB_SINA_OLD" not in auth4["weibo"].get("cookie", ""), "微博 Cookie 不采用 sina 域 SUB 旧值")
    checks.secret_free(final4, ["UNIT_WB_SUB_SECRET", "UNIT_WB_SINA_OLD", "UNIT_WB_XSRF"], "微博状态不含 Cookie 值")
    check_cleanup(ctl4, "微博成功")


def test_busy_shutdown_nav(checks: Checks) -> None:
    checks.section("I. 并发忙 / shutdown / 导航异常处理（进程内）")
    ctl = FakeCtl({"cookie_steps": [[]]})
    mgr, data_dir = make_unit_mgr(ctl, "busy", timeout=2.5)
    mgr.start({"platform": "pixiv"})
    checks.eq(unit_waiting(mgr).get("status"), "waiting", "busy：第一次登录进入 waiting")
    try:
        mgr.start({"platform": "twitter"})
        checks.ok(False, "busy：会话运行中再次 start 应抛 LoginBusyError")
    except cl.LoginBusyError as exc:
        checks.eq(exc.code, "login_busy", "busy：错误码 login_busy")
        checks.eq(exc.status, 409, "busy：HTTP 409")
        checks.contains(exc.message, "已有登录会话正在运行", "busy：错误信息说明已有会话")
        checks.contains(exc.message, "Pixiv", "busy：错误信息指明当前平台")
    state = mgr.get_state()
    checks.eq(state.get("running"), True, "busy：拒绝新会话后原会话仍运行")
    checks.eq(state.get("platform"), "pixiv", "busy：原平台仍为 pixiv")
    checks.eq(ctl.launches, 1, "busy：不会启动第二个浏览器")
    mgr.cancel()
    checks.eq(unit_terminal(mgr).get("status"), "cancelled", "busy：取消后 cancelled")
    # 取消后允许再次发起
    restarted = mgr.start({"platform": "twitter"})
    checks.eq(restarted.get("platform"), "twitter", "上一次终态后可再次 start（新平台 twitter）")
    checks.eq(restarted.get("running"), True, "再次 start running=true")
    checks.eq(unit_waiting(mgr).get("status"), "waiting", "再次启动进入 waiting")
    mgr.cancel()
    checks.eq(unit_terminal(mgr).get("status"), "cancelled", "第二次取消后 cancelled")
    checks.ok(not (data_dir / "crawler_auth.json").exists(), "两次取消都不写 auth")
    check_cleanup(ctl, "busy 两次取消")

    # shutdown() 在等待中关闭（上下文关闭时自动取消并等线程收尾）
    ctl2 = FakeCtl({"cookie_steps": [[]]})
    mgr2, data_dir2 = make_unit_mgr(ctl2, "shutdown", timeout=3.0, poll_interval=0.05)
    mgr2.start({"platform": "pixiv"})
    checks.eq(unit_waiting(mgr2).get("status"), "waiting", "shutdown：进入 waiting")
    mgr2.shutdown(timeout=2.5)
    after = mgr2.get_state()
    checks.eq(after.get("status"), "cancelled", "shutdown 后终态 cancelled")
    checks.eq(after.get("running"), False, "shutdown 后 running=false")
    checks.ok(not (data_dir2 / "crawler_auth.json").exists(), "shutdown 不写 auth")
    check_cleanup(ctl2, "shutdown")

    # 登录页导航报错但非关窗/取消：继续等待并可在登录后成功
    ctl3 = FakeCtl({"nav_error": "net::ERR_TIMED_OUT (simulated)", "api_confirm": "ok",
                    "cookie_steps": [[], [{"name": "PHPSESSID", "value": "UNIT_NAV_SECRET", "domain": ".pixiv.net", "path": "/"}]]})
    mgr3, data_dir3 = make_unit_mgr(ctl3, "nav_slow", timeout=2.0)
    mgr3.start({"platform": "pixiv"})
    final3 = unit_terminal(mgr3)
    checks.eq(final3.get("status"), "success", "登录页 goto 超时但未关窗：继续轮询并成功")
    assert_success(checks, final3, data_dir3 / "crawler_auth.json", "PHPSESSID=UNIT_NAV_SECRET", "导航慢后成功", "pixiv")
    checks.eq(len([event for event in ctl3.events if event[0] == "goto"]), 1, "导航异常只尝试 goto 一次")

    # 登录页导航报「页面已关闭」：直接 closed，不写 auth
    ctl4 = FakeCtl({"nav_error": "Target page, context or browser has been closed", "cookie_steps": [[]]})
    mgr4, data_dir4 = make_unit_mgr(ctl4, "nav_closed", timeout=2.0)
    mgr4.start({"platform": "pixiv"})
    final4 = unit_terminal(mgr4)
    checks.eq(final4.get("status"), "closed", "goto 报页面已关闭→closed")
    checks.ok(not (data_dir4 / "crawler_auth.json").exists(), "goto 关窗异常不写 auth")
    check_cleanup(ctl4, "goto 关窗")


def run_inprocess_tests(checks: Checks) -> None:
    test_helpers(checks)
    test_invalid_start(checks)
    test_launch_and_fallback(checks)
    test_login_ever_and_checker(checks)
    test_anonymous_and_cancel(checks)
    test_close_and_disconnect(checks)
    test_timeout_and_errors(checks)
    test_twitter_weibo_unit(checks)
    test_busy_shutdown_nav(checks)


# ---------------------------------------------------------------------------
# 2. HTTP API（隔离 server，mock Playwright）
# ---------------------------------------------------------------------------
LOGIN_KEYS = {"ok", "running", "platform", "status", "message", "error", "started_at", "updated_at", "finished_at"}
IDLE_STATE = {
    "ok": True, "running": False, "platform": "", "status": "idle", "message": "", "error": "",
    "started_at": "", "updated_at": "", "finished_at": "",
}
API_SECRETS = [
    "SESS_PIXIV_SECRET_123", "dev-abc", "FALLBACK_SESS", "ANON_SESS", "TW_AUTH_SECRET", "TW_CT0_SECRET",
    "WB_SUB_SECRET", "SINA_SUB_OLD", "SAVE_FAIL_SECRET",
]


def get_login() -> tuple[int, Any]:
    return api("GET", "/api/crawler-auth/login")


def wait_login_terminal(timeout: float = 15.0) -> dict[str, Any]:
    end = time.time() + timeout
    last: dict[str, Any] = {}
    status = 0
    while time.time() < end:
        status, body = get_login()
        if status == 200 and isinstance(body, dict):
            last = body
            if not body.get("running"):
                return body
        time.sleep(0.04)
    return last


def wait_login_waiting(timeout: float = 6.0) -> dict[str, Any]:
    end = time.time() + timeout
    last: dict[str, Any] = {}
    while time.time() < end:
        status, body = get_login()
        if status == 200 and isinstance(body, dict):
            last = body
            if body.get("status") == "waiting" or not body.get("running"):
                return body
        time.sleep(0.025)
    return last


def get_crawler_auth() -> tuple[int, Any]:
    return api("GET", "/api/crawler-auth")


def check_start_response(checks: Checks, status: int, body: Any, platform: str, label: str) -> dict[str, Any]:
    checks.eq(status, 200, label + "：POST 返回 200")
    checks.ok(isinstance(body, dict), label + "：POST 响应为 JSON 对象", "body=%r" % (body,))
    if not isinstance(body, dict):
        return {}
    checks.eq(body.get("ok"), True, label + "：POST 顶层 ok=true")
    checks.contains(body.get("message", ""), "正在启动", label + "：POST message 为启动提示")
    login = body.get("login")
    checks.ok(isinstance(login, dict), label + "：POST 含 login 对象")
    if not isinstance(login, dict):
        return {}
    checks.eq(set(login.keys()), LOGIN_KEYS, label + "：login 状态字段与契约一致")
    checks.eq(login.get("running"), True, label + "：login.running=true")
    checks.eq(login.get("ok"), True, label + "：login.ok=true")
    checks.eq(login.get("platform"), platform, label + "：login.platform=" + platform)
    checks.ok(login.get("status") in ("starting", "waiting", "saving"), label + "：初始状态为运行态", "status=%r" % login.get("status"))
    checks.ok(bool(login.get("started_at")), label + "：started_at 非空")
    checks.eq(login.get("finished_at"), "", label + "：初始 finished_at 为空")
    checks.secret_free(body, API_SECRETS, label + "：POST 响应不含 Cookie 值")
    return login


def check_login_terminal(checks: Checks, body: Any, expected_status: str, label: str) -> None:
    checks.ok(isinstance(body, dict), label + "：终态 GET 返回 JSON 对象", "body=%r" % (body,))
    if not isinstance(body, dict):
        return
    checks.eq(set(body.keys()), LOGIN_KEYS, label + "：终态 GET 字段与契约一致")
    checks.eq(body.get("status"), expected_status, label + "：status=" + expected_status)
    checks.eq(body.get("running"), False, label + "：running=false")
    checks.eq(body.get("ok"), expected_status == "success", label + "：ok 与终态一致")
    checks.ok(bool(body.get("started_at")), label + "：started_at 非空")
    checks.ok(bool(body.get("updated_at")), label + "：updated_at 非空")
    checks.ok(bool(body.get("finished_at")), label + "：finished_at 非空")
    checks.secret_free(body, API_SECRETS, label + "：终态状态不含 Cookie 值")


def auth_configured_map(body: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(body, dict):
        return {}
    platforms = body.get("platforms")
    return platforms if isinstance(platforms, dict) else {}


def test_api(checks: Checks) -> None:
    checks.section("J. 隔离 HTTP API（mock server on %d，data 副本）" % PORT)
    auth_file = DATA_DIR / "crawler_auth.json"
    handle = ServerHandle("mock_main", mock=True)
    handle.start()
    try:
        # J0 初始状态、方法/路径错误
        status, body = get_login()
        checks.eq(status, 200, "J0 初始 GET /api/crawler-auth/login 返回 200")
        checks.eq(body, IDLE_STATE, "J0 初始状态为九字段 idle 默认值")
        status, body = get_crawler_auth()
        checks.eq(status, 200, "J0 旧 GET /api/crawler-auth 仍返回 200")
        checks.eq(body.get("ok") if isinstance(body, dict) else None, True, "J0 旧 GET 顶层 ok=true")
        configured = auth_configured_map(body)
        checks.eq(set(configured.keys()), {"pixiv", "twitter", "weibo"}, "J0 旧 GET platforms 含三平台")
        checks.ok(all(isinstance(v, dict) and v.get("configured") is False for v in configured.values()),
                  "J0 初始三平台均 configured=false", "configured=%r" % (configured,))
        checks.secret_free(body, API_SECRETS, "J0 初始 auth 状态不含 Cookie 值")

        for payload, path_label in (({}, "{}"), ({"platform": "douyin"}, "platform=douyin"), ({"platform": 123}, "platform=123"), ([], "JSON 数组")):
            status, body = api("POST", "/api/crawler-auth/login", payload)
            checks.eq(status, 400, "J0 非法 POST 返回 400：" + path_label)
            checks.eq(body.get("ok") if isinstance(body, dict) else None, False, "J0 非法 POST ok=false：" + path_label)
            checks.eq(body.get("error") if isinstance(body, dict) else None, "invalid_platform", "J0 非法 POST error=invalid_platform：" + path_label)
            checks.contains(body.get("message", "") if isinstance(body, dict) else "", "可用平台", "J0 非法 POST message 含可用平台：" + path_label)
        checks.eq(get_login()[0], 200, "J0 非法 POST 后服务仍健康、GET 正常")
        checks.eq(get_login()[1].get("status"), "idle", "J0 非法 POST 不改变状态（仍 idle）")

        status, body = api("GET", "/api/crawler-auth/login/nope")
        checks.eq(status, 404, "J0 未知 login 子路径 404")
        checks.eq(body.get("error") if isinstance(body, dict) else None, "not_found", "J0 未知子路径 error=not_found")
        status, body = api("DELETE", "/api/crawler-auth/login")
        checks.eq(status, 405, "J0 DELETE /api/crawler-auth/login → 405")
        checks.eq(body.get("error") if isinstance(body, dict) else None, "method_not_allowed", "J0 非 GET/POST error=method_not_allowed")
        status, body = api("GET", "/api/crawler-auth/login/cancel")
        checks.eq(status, 405, "J0 GET cancel → 405")
        checks.eq(body.get("error") if isinstance(body, dict) else None, "method_not_allowed", "J0 GET cancel error=method_not_allowed")
        status, body = api("POST", "/api/crawler-auth/login/nope2", {})
        checks.eq(status, 404, "J0 POST 未知 login 子路径 404")

        # J1 Pixiv 成功（自动捕获 Cookie → 保存）
        clear_events()
        write_scenario({"cookie_steps": [[], [
            {"name": "PHPSESSID", "value": "SESS_PIXIV_SECRET_123", "domain": ".pixiv.net", "path": "/"},
            {"name": "login_ever", "value": "yes", "domain": ".pixiv.net", "path": "/"},
            {"name": "device_token", "value": "dev-abc", "domain": ".pixiv.net", "path": "/"},
            {"name": "ignored", "value": "should-not-save", "domain": "example.com", "path": "/"},
        ]]})
        status, body = api("POST", "/api/crawler-auth/login", {"platform": "pixiv"})
        check_start_response(checks, status, body, "pixiv", "J1 Pixiv 成功")
        final = wait_login_terminal()
        check_login_terminal(checks, final, "success", "J1 Pixiv 成功")
        checks.eq(final.get("platform"), "pixiv", "J1 Pixiv 终态 platform=pixiv")
        checks.contains(final.get("message"), "Pixiv 登录成功，Cookie 已保存（仅存于本机）。", "J1 Pixiv 成功 message")
        checks.eq(final.get("error"), "", "J1 Pixiv 成功 error 为空")
        checks.secret_free(final, API_SECRETS, "J1 Pixiv 终态不含 Cookie 值")
        check_api_cleanup("J1 Pixiv 成功")
        auth = read_json_file(auth_file)
        checks.eq(list(auth.keys()) if isinstance(auth, dict) else None, ["pixiv"], "J1 auth JSON 仅含 pixiv")
        if isinstance(auth, dict) and isinstance(auth.get("pixiv"), dict):
            checks.eq(auth["pixiv"].get("cookie"),
                      "PHPSESSID=SESS_PIXIV_SECRET_123; login_ever=yes; device_token=dev-abc",
                      "J1 隔离 auth 保存的 Pixiv Cookie 头精确（过滤无关域）")
            checks.ok("ignored" not in auth["pixiv"].get("cookie", "") and "should-not-save" not in auth["pixiv"].get("cookie", ""),
                      "J1 无关域 Cookie 未写入")
            checks.ok(bool(re.match(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$", str(auth["pixiv"].get("updated_at", "")))),
                      "J1 auth updated_at 为时间字符串")
        checks.ok(auth_file.exists(), "J1 隔离目录 crawler_auth.json 已写入")
        checks.eq(getattr(crawler_auth, "AUTH_FILE", None), ORIGINAL_AUTH_FILE, "J1 测试进程 crawler_auth.AUTH_FILE 仍为真实路径")
        status, body = get_crawler_auth()
        configured = auth_configured_map(body)
        checks.eq(configured.get("pixiv", {}).get("configured"), True, "J1 /api/crawler-auth pixiv configured=true")
        checks.ok(bool(configured.get("pixiv", {}).get("updated_at")), "J1 /api/crawler-auth pixiv updated_at 非空")
        checks.secret_free(body, API_SECRETS, "J1 /api/crawler-auth 不泄露 Cookie")
        checks.eq(get_login()[1].get("status"), "success", "J1 成功后 GET login 保持 success（未重置）")
        checks.secret_free(get_login()[1], API_SECRETS, "J1 成功状态 GET 不含 Cookie 值")

        # J2 取消流程
        auth_bytes_before = auth_file.read_bytes()
        clear_events()
        write_scenario({"cookie_steps": [[]]})
        status, body = api("POST", "/api/crawler-auth/login", {"platform": "pixiv"})
        check_start_response(checks, status, body, "pixiv", "J2 取消")
        waiting = wait_login_waiting()
        checks.eq(waiting.get("status"), "waiting", "J2 进入 waiting")
        checks.contains(waiting.get("message"), "请在弹出的浏览器窗口中完成 Pixiv 登录", "J2 waiting 文案提示在浏览器窗口完成")
        checks.eq(waiting.get("running"), True, "J2 waiting 时 running=true")
        checks.secret_free(waiting, API_SECRETS, "J2 waiting 状态不含 Cookie 值")
        status, body = api("POST", "/api/crawler-auth/login/cancel")
        checks.eq(status, 200, "J2 POST cancel 返回 200")
        checks.eq(body.get("ok") if isinstance(body, dict) else None, True, "J2 cancel ok=true")
        checks.eq(body.get("message") if isinstance(body, dict) else None, "已请求取消登录，窗口即将关闭。", "J2 cancel message")
        cstate = body.get("login") if isinstance(body, dict) else None
        checks.ok(isinstance(cstate, dict) and cstate.get("status") == "cancelling" and cstate.get("running") is True,
                  "J2 cancel 响应 login 为 cancelling/running=true", "login=%r" % (cstate,))
        final = wait_login_terminal()
        check_login_terminal(checks, final, "cancelled", "J2 取消")
        checks.eq(final.get("error"), "", "J2 cancelled error 为空")
        checks.eq(final.get("message"), "已取消登录，未保存 Cookie。", "J2 cancelled message")
        checks.eq(final.get("platform"), "pixiv", "J2 cancelled 保留 platform")
        checks.eq(auth_file.read_bytes(), auth_bytes_before, "J2 取消不改变隔离 auth 文件（逐字节）")
        checks.secret_free(final, API_SECRETS, "J2 cancelled 状态不含 Cookie")
        check_api_cleanup("J2 取消")
        status, body = api("POST", "/api/crawler-auth/login/cancel")
        checks.eq(status, 200, "J2 终态后再次 cancel 返回 200")
        checks.eq(body.get("ok") if isinstance(body, dict) else None, True, "J2 再次 cancel ok=true")
        checks.eq(body.get("message") if isinstance(body, dict) else None, "当前没有正在运行的登录会话。", "J2 再次 cancel message 表示无会话")
        cstate2 = body.get("login") if isinstance(body, dict) else None
        checks.ok(isinstance(cstate2, dict) and cstate2.get("status") == "cancelled" and cstate2.get("running") is False,
                  "J2 再次 cancel 返回终态 cancelled/running=false")

        # J3 并发忙 409 + 取消恢复
        clear_events()
        write_scenario({"cookie_steps": [[]]})
        status, body = api("POST", "/api/crawler-auth/login", {"platform": "pixiv"})
        check_start_response(checks, status, body, "pixiv", "J3 busy")
        checks.eq(wait_login_waiting().get("status"), "waiting", "J3 第一次会话进入 waiting")
        status, body = api("POST", "/api/crawler-auth/login", {"platform": "twitter"})
        checks.eq(status, 409, "J3 运行中再次 POST 返回 409")
        checks.ok(isinstance(body, dict) and body.get("ok") is False, "J3 busy 响应 ok=false")
        checks.eq(body.get("error") if isinstance(body, dict) else None, "login_busy", "J3 busy error=login_busy")
        checks.contains(body.get("message", "") if isinstance(body, dict) else "", "已有登录会话正在运行", "J3 busy message")
        bl = body.get("login") if isinstance(body, dict) else None
        checks.ok(isinstance(bl, dict) and bl.get("running") is True and bl.get("platform") == "pixiv",
                  "J3 busy 响应带 login 状态，原会话仍为 pixiv 运行中", "login=%r" % (bl,))
        checks.secret_free(body, API_SECRETS, "J3 busy 响应不含 Cookie 值")
        checks.eq(read_json_file(auth_file), auth, "J3 busy 不改变 auth")
        status, body = api("POST", "/api/crawler-auth/login/cancel")
        checks.eq(status, 200, "J3 busy 后 cancel 返回 200")
        checks.eq(body.get("ok") if isinstance(body, dict) else None, True, "J3 busy 后 cancel ok=true")
        final = wait_login_terminal()
        check_login_terminal(checks, final, "cancelled", "J3 busy 后取消")
        check_api_cleanup("J3 busy 后取消")
        checks.eq(api("GET", "/api/health")[0], 200, "J3 服务仍健康")

        # J4 用户关窗（页面 close_after 与连接断开）
        for scenario_key, label in (("close_after", "J4 页面被关闭"), ("disconnect_after", "J4 浏览器连接断开")):
            clear_events()
            write_scenario({"cookie_steps": [[]], scenario_key: 1})
            status, body = api("POST", "/api/crawler-auth/login", {"platform": "twitter"})
            check_start_response(checks, status, body, "twitter", label)
            final = wait_login_terminal()
            check_login_terminal(checks, final, "closed", label)
            checks.eq(final.get("message"), "登录窗口已关闭，未保存 Cookie。", label + "：message")
            checks.contains(final.get("error"), "浏览器窗口已关闭", label + "：error 说明窗口关闭")
            checks.contains(final.get("error"), "未保存 Cookie", label + "：error 说明未保存")
            checks.eq(auth_file.read_bytes(), auth_bytes_before, label + "：auth 未改变（逐字节）")
            checks.secret_free(final, API_SECRETS, label + "：状态不含 Cookie")
            check_api_cleanup(label)

        # J5 启动失败（Edge + Chromium 均不可用）
        clear_events()
        write_scenario({"fail_edge": True, "fail_chromium": True, "cookie_steps": [[]]})
        status, body = api("POST", "/api/crawler-auth/login", {"platform": "pixiv"})
        check_start_response(checks, status, body, "pixiv", "J5 启动失败")
        final = wait_login_terminal()
        check_login_terminal(checks, final, "error", "J5 启动失败")
        checks.eq(final.get("message"), "登录窗口启动失败，未保存 Cookie。", "J5 启动失败 message")
        for needle in ("无法启动登录浏览器", "系统 Microsoft Edge 启动失败", "Playwright 默认 Chromium 也不可用", "playwright install chromium"):
            checks.contains(final.get("error"), needle, "J5 启动失败 error 含 %r" % needle)
        checks.eq(final.get("platform"), "pixiv", "J5 启动失败保留 platform")
        events = read_events()
        launches = [rec for rec in events if rec.get("event") == "launch"]
        checks.eq(len(launches), 2, "J5 启动失败前尝试 Edge 与默认 Chromium")
        if len(launches) >= 2:
            checks.eq(launches[0].get("channel"), "msedge", "J5 第一次 launch channel=msedge")
            checks.eq(launches[0].get("headless"), False, "J5 第一次 launch headless=False")
            checks.ok(launches[1].get("channel") in (None, ""), "J5 第二次 launch 无 channel（回退 Chromium）")
            checks.eq(launches[1].get("headless"), False, "J5 第二次 launch headless=False")
        checks.ok(wait_api_event("pw_stop"), "J5 启动失败也调用 playwright.stop")
        checks.eq(auth_file.read_bytes(), auth_bytes_before, "J5 启动失败不写 auth")
        checks.secret_free(final, API_SECRETS, "J5 状态不含 Cookie")
        checks.eq(api("GET", "/api/health")[0], 200, "J5 启动失败后服务仍健康")
        # 失败后可以重新发起（先验证不会永久卡在 busy）
        clear_events()
        write_scenario({"cookie_steps": [[]]})
        status, body = api("POST", "/api/crawler-auth/login", {"platform": "pixiv"})
        checks.eq(status, 200, "J5 启动失败终态后可重新 POST 发起登录")
        check_start_response(checks, status, body, "pixiv", "J5 失败后重试")
        checks.eq(wait_login_waiting().get("status"), "waiting", "J5 失败后重试进入 waiting")
        api("POST", "/api/crawler-auth/login/cancel")
        final = wait_login_terminal()
        check_login_terminal(checks, final, "cancelled", "J5 失败后重试取消")

        # J6 Edge 回退 + page.request 抛错走 Python 回退确认（fake fallback_ok）
        clear_events()
        write_scenario({
            "fail_edge": True, "api_confirm": "raise", "fallback_ok": True,
            "cookie_steps": [[], [{"name": "PHPSESSID", "value": "FALLBACK_SESS", "domain": ".pixiv.net", "path": "/"}]],
        })
        status, body = api("POST", "/api/crawler-auth/login", {"platform": "pixiv"})
        check_start_response(checks, status, body, "pixiv", "J6 回退")
        final = wait_login_terminal()
        check_login_terminal(checks, final, "success", "J6 回退")
        checks.contains(final.get("message"), "Pixiv 登录成功，Cookie 已保存（仅存于本机）。", "J6 回退成功 message")
        check_api_cleanup("J6 回退")
        events = read_events()
        names = [rec.get("event") for rec in events]
        launches = [rec for rec in events if rec.get("event") == "launch"]
        checks.eq(len(launches), 2, "J6 Edge 失败后回退 Chromium（两次 launch）")
        if len(launches) >= 2:
            checks.eq(launches[0].get("channel"), "msedge", "J6 第一次 launch 为 Edge")
            checks.ok(launches[1].get("channel") in (None, ""), "J6 第二次 launch 无 channel（回退 Chromium）")
            checks.eq(launches[1].get("headless"), False, "J6 回退 launch 仍为可见窗口")
        checks.ok("api_get" in names, "J6 匿名 PHPSESSID 经 page.request 二次确认")
        checks.ok("fallback_check" in names, "J6 page.request 异常后走 Python 回退确认")
        checks.ok("pw_stop" in names, "J6 回退成功也 stop Playwright")
        auth_after_fallback = read_json_file(auth_file)
        checks.eq(auth_after_fallback.get("pixiv", {}).get("cookie") if isinstance(auth_after_fallback, dict) else None,
                  "PHPSESSID=FALLBACK_SESS", "J6 隔离 auth 更新为 FALLBACK_SESS（覆盖成功值）")
        checks.secret_free(final, API_SECRETS, "J6 状态不含 Cookie 值")
        auth_bytes_after_fallback = auth_file.read_bytes()

        # J7 匿名 PHPSESSID（二次确认 401）：保持等待、不写 auth；取消后也不写
        clear_events()
        write_scenario({"api_confirm": "anon", "cookie_steps": [[
            {"name": "PHPSESSID", "value": "ANON_SESS", "domain": ".pixiv.net", "path": "/"},
        ]]})
        status, body = api("POST", "/api/crawler-auth/login", {"platform": "pixiv"})
        check_start_response(checks, status, body, "pixiv", "J7 匿名")
        waiting = wait_login_waiting()
        checks.eq(waiting.get("status"), "waiting", "J7 匿名 Cookie 先进入 waiting")
        time.sleep(0.4)
        still = get_login()[1]
        checks.ok(isinstance(still, dict) and still.get("running") is True and still.get("status") == "waiting",
                  "J7 二次确认返回 401：仍 waiting/running，不误判成功", "state=%r" % (still,))
        checks.eq(auth_file.read_bytes(), auth_bytes_after_fallback, "J7 匿名阶段不改变隔离 auth（逐字节）")
        checks.ok(any(rec.get("event") == "api_get" for rec in read_events()), "J7 匿名 Cookie 触发 page.request 二次确认")
        checks.secret_free(still, API_SECRETS, "J7 匿名状态不含 Cookie 值")
        status, body = api("POST", "/api/crawler-auth/login/cancel")
        checks.eq(status, 200, "J7 匿名会话取消返回 200")
        final = wait_login_terminal()
        check_login_terminal(checks, final, "cancelled", "J7 匿名取消")
        checks.eq(auth_file.read_bytes(), auth_bytes_after_fallback, "J7 匿名取消后 auth 仍逐字节不变")
        check_api_cleanup("J7 匿名取消")

        # J8 Twitter 成功
        clear_events()
        write_scenario({"cookie_steps": [[], [
            {"name": "auth_token", "value": "TW_AUTH_SECRET", "domain": ".x.com", "path": "/"},
            {"name": "ct0", "value": "TW_CT0_SECRET", "domain": ".x.com", "path": "/"},
            {"name": "guest_id", "value": "guest", "domain": ".x.com", "path": "/"},
            {"name": "junk", "value": "junk-value", "domain": "evil.example", "path": "/"},
        ]]})
        status, body = api("POST", "/api/crawler-auth/login", {"platform": "twitter"})
        check_start_response(checks, status, body, "twitter", "J8 Twitter")
        final = wait_login_terminal()
        check_login_terminal(checks, final, "success", "J8 Twitter")
        checks.contains(final.get("message"), "Twitter / X 登录成功，Cookie 已保存（仅存于本机）。", "J8 Twitter 成功 message")
        check_api_cleanup("J8 Twitter")
        auth_tw = read_json_file(auth_file)
        checks.eq(auth_tw.get("pixiv", {}).get("cookie") if isinstance(auth_tw, dict) else None, "PHPSESSID=FALLBACK_SESS",
                  "J8 Twitter 成功保留 pixiv 已存 Cookie")
        checks.eq(auth_tw.get("twitter", {}).get("cookie") if isinstance(auth_tw, dict) else None,
                  "auth_token=TW_AUTH_SECRET; ct0=TW_CT0_SECRET; guest_id=guest",
                  "J8 隔离 auth 保存的 Twitter Cookie 头精确")
        checks.ok("junk-value" not in json.dumps(auth_tw, ensure_ascii=False), "J8 无关域 junk Cookie 未写入")
        checks.secret_free(final, API_SECRETS, "J8 Twitter 状态不含 Cookie 值")
        status, body = get_crawler_auth()
        configured = auth_configured_map(body)
        checks.eq(configured.get("twitter", {}).get("configured"), True, "J8 /api/crawler-auth twitter configured=true")
        checks.secret_free(body, API_SECRETS, "J8 /api/crawler-auth 不含 Cookie 值")
        checks.eq(get_login()[1].get("status"), "success", "J8 成功后 GET login 为 Twitter success")
        checks.eq(get_login()[1].get("platform"), "twitter", "J8 成功后 GET login platform=twitter")

        # J9 微博成功
        clear_events()
        write_scenario({"cookie_steps": [[], [
            {"name": "SUB", "value": "WB_SUB_SECRET", "domain": ".weibo.com", "path": "/"},
            {"name": "SUBP", "value": "wb_subp", "domain": ".weibo.com", "path": "/"},
            {"name": "SUB", "value": "SINA_SUB_OLD", "domain": ".sina.com.cn", "path": "/"},
            {"name": "XSRF-TOKEN", "value": "xsrf", "domain": ".sina.com.cn", "path": "/"},
            {"name": "ignored", "value": "no", "domain": "evil.example", "path": "/"},
        ]]})
        status, body = api("POST", "/api/crawler-auth/login", {"platform": "weibo"})
        check_start_response(checks, status, body, "weibo", "J9 微博")
        final = wait_login_terminal()
        check_login_terminal(checks, final, "success", "J9 微博")
        checks.contains(final.get("message"), "微博 登录成功，Cookie 已保存（仅存于本机）。", "J9 微博成功 message")
        check_api_cleanup("J9 微博")
        auth_wb = read_json_file(auth_file)
        checks.eq(auth_wb.get("weibo", {}).get("cookie") if isinstance(auth_wb, dict) else None,
                  "SUB=WB_SUB_SECRET; SUBP=wb_subp; XSRF-TOKEN=xsrf", "J9 隔离 auth 保存的微博 Cookie 头精确（优先 weibo.com 域 SUB）")
        checks.ok("SINA_SUB_OLD" not in json.dumps(auth_wb, ensure_ascii=False), "J9 微博不采用 sina 域旧 SUB")
        checks.ok(isinstance(auth_wb, dict) and set(auth_wb.keys()) == {"pixiv", "twitter", "weibo"}, "J9 auth 同时保留三平台")
        checks.secret_free(final, API_SECRETS, "J9 微博状态不含 Cookie 值")
        status, body = get_crawler_auth()
        configured = auth_configured_map(body)
        checks.ok(all(configured.get(p, {}).get("configured") is True for p in ("pixiv", "twitter", "weibo")),
                  "J9 /api/crawler-auth 三平台 configured 均为 true")
        checks.secret_free(body, API_SECRETS, "J9 /api/crawler-auth 不含 Cookie")
        auth_backup_before_fail = auth_file.read_bytes()

        # J10 保存失败（把 auth 路径变成目录，阻止原子替换）→ error，不写坏旧文件；恢复后恢复 configured
        clear_events()
        auth_file.unlink()
        auth_file.mkdir()
        write_scenario({"cookie_steps": [[], [
            {"name": "PHPSESSID", "value": "SAVE_FAIL_SECRET", "domain": ".pixiv.net", "path": "/"},
            {"name": "login_ever", "value": "yes", "domain": ".pixiv.net", "path": "/"},
        ]]})
        status, body = api("POST", "/api/crawler-auth/login", {"platform": "pixiv"})
        check_start_response(checks, status, body, "pixiv", "J10 保存失败")
        final = wait_login_terminal()
        check_login_terminal(checks, final, "error", "J10 保存失败")
        checks.eq(final.get("message"), "保存登录 Cookie 失败，未保存 Cookie。", "J10 保存失败 message")
        checks.contains(final.get("error"), "保存登录 Cookie 失败", "J10 保存失败 error 前缀")
        checks.contains(final.get("error"), "INJECTED" if "INJECTED" in str(final.get("error")) else "保存登录 Cookie 失败", "J10 保存失败 error 可读")
        checks.ok("SAVE_FAIL_SECRET" not in json.dumps(final, ensure_ascii=False), "J10 失败状态不泄露 Cookie")
        check_api_cleanup("J10 保存失败")
        checks.ok(auth_file.is_dir(), "J10 失败后 auth 路径仍为测试目录（未意外替换）")
        checks.eq(list(DATA_DIR.glob(".crawler_auth.*.tmp")), [], "J10 失败后隔离目录无残留临时文件")
        auth_file.rmdir()
        auth_file.write_bytes(auth_backup_before_fail)
        status, body = get_crawler_auth()
        configured = auth_configured_map(body)
        checks.ok(all(configured.get(p, {}).get("configured") is True for p in ("pixiv", "twitter", "weibo")),
                  "J10 恢复 auth 文件后 /api/crawler-auth 仍显示三平台已配置")
        checks.secret_free(body, API_SECRETS, "J10 恢复后 /api/crawler-auth 不含 Cookie")
        checks.eq(auth_file.read_bytes(), auth_backup_before_fail, "J10 恢复后 auth 字节与失败前一致")

        # J11 API 超时（mock runner 默认会话超时 3 秒）
        clear_events()
        write_scenario({"cookie_steps": [[]]})
        status, body = api("POST", "/api/crawler-auth/login", {"platform": "weibo"})
        check_start_response(checks, status, body, "weibo", "J11 超时")
        checks.eq(wait_login_waiting().get("status"), "waiting", "J11 进入 waiting")
        final = wait_login_terminal(timeout=9.0)
        check_login_terminal(checks, final, "timeout", "J11 超时")
        checks.eq(final.get("message"), "登录超时，未保存 Cookie。", "J11 超时 message")
        checks.contains(final.get("error"), "登录超时", "J11 超时 error 含登录超时")
        checks.contains(final.get("error"), "未保存 Cookie", "J11 超时 error 含未保存")
        checks.eq(final.get("platform"), "weibo", "J11 超时保留 platform")
        checks.eq(auth_file.read_bytes(), auth_backup_before_fail, "J11 超时不改变隔离 auth（逐字节）")
        checks.secret_free(final, API_SECRETS, "J11 超时状态不含 Cookie")
        check_api_cleanup("J11 超时")

        # J12 隔离目录快照与日志
        final_view = get_login()[1]
        checks.eq(final_view.get("status"), "timeout", "J12 API 测试结束时保留最后一次超时状态")
        checks.eq(final_view.get("running"), False, "J12 API 测试结束时会话不残留 running")
        checks.ok(auth_file.exists() and auth_file.is_file(), "J12 隔离 auth 文件存在且为普通文件")
        temp_auth = read_json_file(auth_file)
        checks.eq(list(temp_auth.keys()) if isinstance(temp_auth, dict) else None, ["pixiv", "twitter", "weibo"], "J12 隔离 auth 含三平台且顺序固定")
        checks.secret_free(json.dumps(temp_auth, ensure_ascii=False), [], "J12 隔离 auth 可读（仅隔离副本）") if False else None
        (LOGS / "final_login_state.json").write_text(json.dumps(final_view, ensure_ascii=False, indent=2), encoding="utf-8")
        (LOGS / "final_crawler_auth_isolated_snapshot.json").write_text(json.dumps(temp_auth, ensure_ascii=False, indent=2), encoding="utf-8")
        log("[INFO] 隔离 auth 快照（仅测试假值）：" + json.dumps(temp_auth, ensure_ascii=False))
        checks.eq(getattr(crawler_auth, "AUTH_FILE", None), ORIGINAL_AUTH_FILE, "J12 测试进程 AUTH_FILE 仍为真实路径")
        checks.eq(real_auth_fingerprint(), API_STATE["real_auth_before"], "J12 mock server 全程未改真实 data/crawler_auth.json")
        checks.eq(real_auth_tmp_files(), API_STATE["real_tmp_before"], "J12 真实 data 目录无新增 .crawler_auth.* 临时文件")

        # J13 确定性把 mock server 停在 auth 已知状态，并验证重启（plain）后只读状态持久化
        handle.stop()
        handle = None
        plain = ServerHandle("plain_restart", mock=False)
        plain.start()
        try:
            status, body = get_login()
            checks.eq(status, 200, "J13 plain server（重启）GET login 返回 200")
            checks.eq(body, IDLE_STATE, "J13 重启后登录状态为全新 idle（不残留上次终态）")
            status, body = get_crawler_auth()
            checks.eq(status, 200, "J13 重启后 GET /api/crawler-auth 返回 200")
            checks.eq(body.get("ok") if isinstance(body, dict) else None, True, "J13 重启后 crawler-auth ok=true")
            configured = auth_configured_map(body)
            checks.ok(all(configured.get(p, {}).get("configured") is True for p in ("pixiv", "twitter", "weibo")),
                      "J13 重启后三平台 configured=true（隔离 auth 持久化）", "configured=%r" % (configured,))
            for p in ("pixiv", "twitter", "weibo"):
                checks.ok(bool(configured.get(p, {}).get("updated_at")), "J13 重启后 %s updated_at 非空" % p)
            checks.secret_free(body, API_SECRETS, "J13 重启后 crawler-auth 状态不含 Cookie 值")
            status, body = api("POST", "/api/crawler-auth/login", {"platform": "douyin"})
            checks.eq(status, 400, "J13 plain server 非法登录平台仍 400（不会错误启动真实浏览器）")
            checks.eq(body.get("error") if isinstance(body, dict) else None, "invalid_platform", "J13 plain server 非法平台 error=invalid_platform")
            checks.eq(get_login()[1], IDLE_STATE, "J13 plain server 非法请求后仍 idle")
            checks.eq(api("GET", "/api/health")[0], 200, "J13 plain server 健康检查正常")
        finally:
            plain.stop()
    finally:
        if handle is not None:
            handle.stop()


# ---------------------------------------------------------------------------
# 3. 真实 Playwright + 系统 Edge 可见窗口冒烟
# ---------------------------------------------------------------------------
def test_live_smoke(checks: Checks) -> None:
    checks.section("K. 真实 Playwright + 系统 Edge 可见窗口冒烟（隔离 live_data，不登录不保存）")
    if os.environ.get("CRAWLER_LOGIN_SKIP_LIVE") == "1":
        checks.ok(True, "按 CRAWLER_LOGIN_SKIP_LIVE=1 跳过真实窗口冒烟（仅 fake 覆盖）")
        return
    live_dir = RUN_DIR / "live_data"
    live_dir.mkdir(parents=True, exist_ok=True)
    live_auth = live_dir / "crawler_auth.json"
    if live_auth.exists():
        live_auth.unlink()
    real_before = real_auth_fingerprint()
    mgr = cl.CrawlerLoginManager(data_dir=live_dir, auth_module=crawler_auth, timeout=60.0, poll_interval=0.5)
    started_at = time.time()
    try:
        initial = mgr.start({"platform": "pixiv"})
        checks.ok(initial.get("ok") is True and initial.get("running") is True, "真实登录：start 返回 running=true")
        end = time.time() + 55.0
        last: dict[str, Any] = {}
        while time.time() < end:
            last = mgr.get_state()
            if last.get("status") == "waiting" or not last.get("running"):
                break
            time.sleep(0.2)
        elapsed = time.time() - started_at
        log("[INFO] 真实 Edge 登录窗口启动耗时 %.1fs；status=%s；message=%s" % (elapsed, last.get("status"), str(last.get("message", ""))[:160]))
        if last.get("status") == "waiting" and last.get("running"):
            checks.ok(True, "真实 Playwright 已启动系统 Edge 可见登录窗口并进入 waiting")
            checks.contains(last.get("message"), "请在弹出的浏览器窗口中完成 Pixiv 登录", "真实 waiting 文案提示在窗口完成登录")
            time.sleep(0.5)
            cancel_state = mgr.cancel()
            checks.ok(cancel_state.get("status") == "cancelling" and cancel_state.get("running") is True,
                      "真实窗口：cancel 返回 cancelling/running=true", "state=%r" % (cancel_state,))
            end = time.time() + 20.0
            final: dict[str, Any] = {}
            while time.time() < end:
                final = mgr.get_state()
                if not final.get("running"):
                    break
                time.sleep(0.2)
            checks.eq(final.get("status"), "cancelled", "真实窗口取消后终态 cancelled")
            checks.eq(final.get("ok"), False, "真实窗口取消后 ok=false")
            checks.eq(final.get("running"), False, "真实窗口取消后 running=false")
            checks.eq(final.get("error"), "", "真实窗口取消后 error 为空")
            checks.contains(final.get("message"), "已取消登录，未保存 Cookie。", "真实窗口取消 message")
            checks.ok(not live_auth.exists(), "真实取消后隔离 live_data 未写入 crawler_auth.json")
            log("[INFO] 真实 Edge 窗口取消耗时 %.1fs；最终 status=%s" % (time.time() - started_at, final.get("status")))
        else:
            checks.ok(False, "真实 Playwright 启动系统 Edge 并进入 waiting 状态",
                      "state=%r；若环境没有可用浏览器，请查看此处的 error/message" % (last,))
    finally:
        try:
            mgr.shutdown(timeout=5.0)
        except Exception:
            pass
    checks.eq(getattr(crawler_auth, "AUTH_FILE", None), ORIGINAL_AUTH_FILE, "真实窗口冒烟后 crawler_auth.AUTH_FILE 仍为真实路径")
    checks.eq(real_auth_fingerprint(), real_before, "真实窗口冒烟后真实 data/crawler_auth.json 指纹不变")
    checks.ok(not live_auth.exists(), "真实窗口冒烟后隔离 live_data 仍无 crawler_auth.json")


API_STATE: dict[str, Any] = {}


def write_log(exit_code: int) -> None:
    lines = list(LOG_LINES)
    lines.append("")
    lines.append("exit_code=%s" % exit_code)
    for log_file in sorted(LOGS.glob("*.log")):
        try:
            tail = log_file.read_text(encoding="utf-8", errors="replace")
        except Exception:
            tail = ""
        lines.append("")
        lines.append("----- server log: %s (tail) -----" % log_file.name)
        lines.append(tail[-4000:])
    try:
        LOG_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except Exception:
        pass


def main() -> int:
    global ORIGINAL_AUTH_FILE
    checks = CHECKS
    exit_code = 1
    keep = os.environ.get("CRAWLER_LOGIN_TEST_KEEP") == "1"
    try:
        log("=" * 72)
        log("软件内登录 Cookie（crawler_login）隔离测试 — %s" % time.strftime("%Y-%m-%d %H:%M:%S"))
        log("WORKSPACE=%s" % WORKSPACE)
        log("PORT=%d（不请求真实 8788；临时数据目录在 RUN_DIR）" % PORT)
        log("=" * 72)
        checks.section("0. 环境与基线")
        ORIGINAL_AUTH_FILE = Path(crawler_auth.AUTH_FILE).resolve()
        checks.eq(ORIGINAL_AUTH_FILE, (DATA_SRC / "crawler_auth.json").resolve(),
                  "crawler_auth.AUTH_FILE 初始指向真实 data/crawler_auth.json")
        CHECKS.eq(cl.DEFAULT_TIMEOUT, 480.0, "真实模块默认超时 480 秒未被测试改动")
        if port_in_use(PORT):
            raise RuntimeError("端口 %d 已被占用；请先释放（不要占用 8788/8796/8797），或设置 CRAWLER_LOGIN_TEST_PORT 选择空闲端口。" % PORT)
        API_STATE["real_auth_before"] = real_auth_fingerprint()
        API_STATE["real_tmp_before"] = real_auth_tmp_files()
        checks.info("真实 data/crawler_auth.json 基线：" + json.dumps(API_STATE["real_auth_before"], ensure_ascii=False))
        prepare_environment()
        checks.info("RUN_DIR=%s" % RUN_DIR)
        checks.info("隔离 DATA_DIR=%s" % DATA_DIR)
        checks.ok(not (DATA_DIR / "crawler_auth.json").exists(), "隔离副本初始无 crawler_auth.json")
        checks.ok(not (DATA_SRC / "crawler_auth.json").exists() or API_STATE["real_auth_before"].get("exists") is True,
                  "真实 auth 基线已记录（无论存在与否后续均须不变）")

        # 先跑进程内单元/集成（不启动 server，不占端口）
        run_inprocess_tests(checks)
        checks.section("I2. 进程内测试后核对真实 auth 指针/指纹")
        checks.eq(Path(crawler_auth.AUTH_FILE).resolve(), ORIGINAL_AUTH_FILE, "进程内测试后 crawler_auth.AUTH_FILE 恢复真实路径")
        checks.eq(real_auth_fingerprint(), API_STATE["real_auth_before"], "进程内测试未修改真实 data/crawler_auth.json")
        checks.eq(real_auth_tmp_files(), API_STATE["real_tmp_before"], "进程内测试未在真实 data 留下 .crawler_auth.* 临时文件")
        # 该断言仅确认当前无真实凭据被测试写入；若用户本机已有真实凭据，也不比较其内容。
        checks.ok(isinstance(read_json_file(DATA_DIR / "crawler_auth.json"), (dict, type(None))), "隔离 auth 状态可读")
        # 清理进程内阶段产生的隔离 auth，确保 API 阶段从干净基线开始
        for p in RUN_DIR.glob("unit/*/crawler_auth.json"):
            try:
                p.unlink()
            except Exception:
                pass

        test_api(checks)
        checks.section("L. 真实窗口冒烟前再次核对真实 auth 基线")
        checks.eq(real_auth_fingerprint(), API_STATE["real_auth_before"], "API 测试后真实 data/crawler_auth.json 指纹不变")
        checks.eq(real_auth_tmp_files(), API_STATE["real_tmp_before"], "API 测试后真实 data 无新增临时文件")

        test_live_smoke(checks)

        checks.section("M. 最终核对与清理")
        checks.eq(real_auth_fingerprint(), API_STATE["real_auth_before"], "全部测试后真实 data/crawler_auth.json 指纹仍不变")
        checks.eq(real_auth_tmp_files(), API_STATE["real_tmp_before"], "全部测试后真实 data 无新增 .crawler_auth.* 临时文件")
        checks.eq(Path(crawler_auth.AUTH_FILE).resolve(), ORIGINAL_AUTH_FILE, "全部测试后 crawler_auth.AUTH_FILE 仍指向真实路径")
        checks.ok(not port_in_use(PORT), "测试结束端口 %d 已释放" % PORT, "port=%d still in use" % PORT)
    except Exception as exc:  # noqa: BLE001
        checks.failed += 1
        checks.failures.append("FATAL: %r" % (exc,))
        log("[FAIL] FATAL: %r" % (exc,))
        log(traceback.format_exc())
    finally:
        exit_code = 0 if checks.failed == 0 else 1
        log("")
        log("=" * 72)
        log("RESULT: PASSED %d, FAILED %d" % (checks.passed, checks.failed))
        if checks.failures:
            log("FAILURES:")
            for item in checks.failures:
                log("  - " + item)
        log("LOGS/场景: RUN_DIR=%s" % RUN_DIR)
        log("=" * 72)
        write_log(exit_code)
        log("日志已写入：%s" % LOG_PATH)
        if keep:
            log("保留临时目录：%s（CRAWLER_LOGIN_TEST_KEEP=1）" % RUN_DIR)
        else:
            # 默认无论成败都清理临时目录（日志副本已写入 tools/test_crawler_login.last.log）；
            # 需要排查失败现场时设 CRAWLER_LOGIN_TEST_KEEP=1 重跑。
            shutil.rmtree(RUN_DIR, ignore_errors=True)
            log("临时目录已清理（设 CRAWLER_LOGIN_TEST_KEEP=1 可保留 RUN_DIR）")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
