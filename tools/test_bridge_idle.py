"""Chrome 登录态采集桥：空闲退避 + 后台开关 实测（Playwright + 真实扩展 + 本机 stub）。

验证：
1. 空闲时轮询按 1.5s→3s→6s→8s 退避，13 秒内仅约 2–4 次 poll（旧实现约 11 次）；
2. 关闭 popup 开关后，扩展显示「已暂停」，6 秒内 0 次 bridge 请求（心跳/轮询全停）；
3. 重新打开开关后恢复「已连接」，轮询重新开始；
4. 全程使用隔离 stub（127.0.0.1:8795）与临时 profile，不接触真实 8788/data 或用户 Chrome。
"""
from __future__ import annotations

import json
import shutil
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXT = ROOT / "extension"
PORT = 8795
BASE = f"http://127.0.0.1:{PORT}"
CHROME = r"C:\Users\mimsd\AppData\Local\ms-playwright\chromium-978106\chrome-win\chrome.exe"

START = time.time()
EVENTS: list[tuple[float, str, str]] = []
LOCK = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # noqa: D102
        pass

    def _send(self, obj, code=200):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        with LOCK:
            EVENTS.append((time.time() - START, "GET", self.path))
        if self.path.startswith("/api/chrome-bridge/status"):
            self._send({"ok": True, "connected": True, "pending": False, "cookie_platforms": ["pixiv"], "extension": {}})
        elif self.path.startswith("/api/chrome-bridge/poll"):
            self._send({"ok": True, "job": None})
        elif self.path.startswith("/api/health"):
            self._send({"ok": True, "status": "ok", "data": {"artists": 1}})
        else:
            self._send({"ok": True})

    def do_POST(self):  # noqa: N802
        n = int(self.headers.get("Content-Length") or 0)
        if n:
            self.rfile.read(n)
        with LOCK:
            EVENTS.append((time.time() - START, "POST", self.path))
        if self.path.startswith("/api/chrome-bridge/heartbeat"):
            self._send({"ok": True, "connected": True, "poll_after_ms": 1200})
        else:
            self._send({"ok": True})


def bridge_events(since: float = 0.0, kind: str | None = None) -> list[tuple[float, str, str]]:
    with LOCK:
        out = [e for e in EVENTS if e[0] >= since and "/chrome-bridge/" in e[2]]
    if kind:
        out = [e for e in out if e[1] == kind]
    return out


def main() -> int:
    from playwright.sync_api import sync_playwright

    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    profile = tempfile.mkdtemp(prefix="ac_bridge_idle_", dir=str(ROOT / "data" / "logs"))
    checks: list[tuple[str, bool]] = []

    def check(name: str, ok: bool, extra: str = "") -> None:
        checks.append((name, bool(ok)))
        print(("PASS" if ok else "FAIL") + " " + name + ((": " + extra) if extra else ""))

    try:
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(
                profile, executable_path=CHROME, headless=False,
                args=[
                    "--no-sandbox", "--no-first-run", "--no-default-browser-check",
                    "--window-position=-3000,-3000", "--window-size=800,600",
                    "--disable-features=DisableLoadExtensionCommandLineSwitch",
                    f"--disable-extensions-except={str(EXT)}", f"--load-extension={str(EXT)}",
                ],
            )
            try:
                sw = None
                for _ in range(30):
                    for worker in ctx.service_workers:
                        if "background.js" in worker.url:
                            sw = worker
                    if sw is not None:
                        break
                    time.sleep(0.5)
                if sw is None:
                    raise RuntimeError("真实扩展已加载但未发现 background service worker")
                ext_id = sw.url.split("/")[2]
                # 把扩展指向隔离 stub；popup 的连接设置输入在脚本里不触发原生事件，改用 storage+reload。
                sw.evaluate("(b) => chrome.storage.local.set({baseUrl: b})", BASE)
                time.sleep(0.5)
                try:
                    sw.evaluate("() => chrome.runtime.reload()")
                except Exception:
                    pass  # reload 会断开旧 worker 句柄
                time.sleep(3.0)
                for _ in range(20):
                    if any("/chrome-bridge/" in e[2] for e in EVENTS):
                        break
                    time.sleep(0.25)
                page = ctx.new_page()
                errors: list[str] = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.goto(f"chrome-extension://{ext_id}/popup.html", wait_until="domcontentloaded")
                page.wait_for_function("!!document.querySelector('#bridgeEnabled')", timeout=8000)

                def js(expr: str):
                    return page.evaluate(expr)

                def text(sel: str) -> str:
                    return str(js(f"document.querySelector({sel!r}).textContent"))

                def checked() -> bool:
                    return bool(js("document.querySelector('#bridgeEnabled').checked"))

                def toggle() -> None:
                    js("document.querySelector('#bridgeEnabled').click()")

                time.sleep(1.5)
                check("初始开关为开", checked())
                check("初始状态已连接", "已连接" in text("#bridgeTitle"), text("#bridgeTitle"))
                detail = text("#bridgeDetail")
                check("状态说明含空闲轮询提示", "空闲每 8 秒" in detail, detail[:60])

                t0 = time.time() - START
                time.sleep(13.0)
                polls = bridge_events(t0, "GET")
                polls = [e for e in polls if "/poll" in e[2]]
                heartbeats = [e for e in bridge_events(t0, "POST") if "/heartbeat" in e[2]]
                check("空闲 13s 轮询 ≤ 5 次（退避生效）", 1 <= len(polls) <= 5, f"polls={len(polls)}")
                check("空闲 13s 心跳 ≤ 2 次", len(heartbeats) <= 2, f"heartbeats={len(heartbeats)}")

                toggle()
                time.sleep(1.2)
                check("关闭后开关为关", not checked())
                check("关闭后显示已暂停", "已暂停" in text("#bridgeTitle"), text("#bridgeTitle"))
                check("关闭后说明提示停止后台", "已停止" in text("#bridgeDetail"), text("#bridgeDetail")[:60])
                off_at = time.time() - START
                time.sleep(6.0)
                off_events = bridge_events(off_at)
                check("关闭后 6s 无 bridge 请求", len(off_events) == 0, f"events={len(off_events)}")

                toggle()
                time.sleep(3.5)
                check("重新开启后开关为开", checked())
                check("重新开启后恢复已连接", "已连接" in text("#bridgeTitle"), text("#bridgeTitle"))
                on_events = bridge_events(off_at + 6.0)
                check("重新开启后轮询恢复", any("/poll" in e[2] for e in on_events), f"events={len(on_events)}")
                check("popup 无 JS 异常", not errors, "; ".join(errors[:2]))
            finally:
                ctx.close()
    finally:
        srv.shutdown()
        shutil.rmtree(profile, ignore_errors=True)

    failed = [n for n, ok in checks if not ok]
    print(f"\nRESULT pass={len(checks) - len(failed)} fail={len(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
