#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""画师收集器 · 独立桌面入口（Qt 原生界面）

启动本机数据服务（app/server.py，默认 8788），再用 PyQt5 原生窗口
（qt_app/）展示界面——不再使用 WebView2 / 浏览器页面，也不依赖 Chrome。

窗口只负责界面；后台服务持续运行，所以关闭窗口后定时刷新与 Eagle 同步
仍会按「设置」里的间隔执行。再次打开桌面入口会复用已在运行的后台服务。

窗口/任务栏图标：进程会显式声明 AppUserModelID，Qt 窗口使用
app/assets/artist.ico（与 画师收集器.exe 内嵌图标同款），因此任务栏按
「画师收集器」单独分组并显示画师收集器图标，而不是 Python 图标。
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
ROOT = APP_DIR.parent
LOG_DIR = ROOT / "data" / "logs"
ICON_PATH = APP_DIR / "assets" / "artist.ico"
WINDOW_TITLE = "画师收集器"
APP_USER_MODEL_ID = "ArtistCollector.Desktop"
DEFAULT_PORT = 8788


def log(message: str) -> None:
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        with (LOG_DIR / "desktop.log").open("a", encoding="utf-8") as fh:
            fh.write("[%s] %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), message))
    except OSError:
        pass


def message_box(text: str, title: str = "画师收集器") -> None:
    try:
        ctypes.windll.user32.MessageBoxW(None, text, title, 0x10)
    except Exception:
        print(text, file=sys.stderr)


def set_app_user_model_id(app_id: str = APP_USER_MODEL_ID) -> bool:
    """为当前进程声明稳定的 AppUserModelID（必须在创建任何窗口之前调用）。

    Qt 窗口由 pythonw.exe 托管；不声明 AUMID 时，Windows 会把任务栏按钮归到
    Python 的默认分组里，从而沿用 Python 图标。显式 AUMID 让任务栏按
    「画师收集器」单独分组，并使用 Qt 窗口图标（app/assets/artist.ico）。
    """
    if os.name != "nt":
        return False
    try:
        fn = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
        fn.argtypes = [ctypes.c_wchar_p]
        fn.restype = ctypes.c_long
        hr = fn(app_id)
        if hr != 0:
            log("SetCurrentProcessExplicitAppUserModelID(%r) failed: hr=0x%08X" % (app_id, hr & 0xFFFFFFFF))
            return False
        return True
    except Exception as exc:
        log("SetCurrentProcessExplicitAppUserModelID(%r) error: %r" % (app_id, exc))
        return False


def health(port: int, timeout: float = 1.6) -> dict | None:
    try:
        req = urllib.request.Request("http://127.0.0.1:%d/api/health" % port)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if data.get("ok") and data.get("service") == "画师档案库":
            return data
    except Exception:
        pass
    return None


def port_in_use(port: int) -> bool:
    import socket

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(0.6)
    try:
        return sock.connect_ex(("127.0.0.1", port)) == 0
    finally:
        sock.close()


def server_python() -> str:
    """后台服务用 python.exe（不是 pythonw），便于捕获日志。"""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        plain = exe.with_name("python.exe")
        if plain.exists():
            return str(plain)
    return str(exe)


def ensure_backend(port: int) -> dict:
    """确保本机服务在运行；若端口被别的程序占用则报错。返回 health 数据。"""
    data = health(port)
    if data:
        log("reuse backend pid=%s port=%s" % (data.get("pid"), port))
        return data
    if port_in_use(port):
        raise RuntimeError("端口 %d 已被其他程序占用，无法启动画师收集器后台服务。" % port)

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    out_log = (LOG_DIR / "server.out.log").open("a", encoding="utf-8")
    err_log = (LOG_DIR / "server.err.log").open("a", encoding="utf-8")
    env = dict(os.environ)
    env.setdefault("PYTHONUTF8", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    creationflags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
    cmd = [server_python(), "-u", str(APP_DIR / "server.py"), "--port", str(port)]
    log("starting backend: %s" % " ".join(cmd))
    proc = subprocess.Popen(
        cmd,
        cwd=str(ROOT),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=out_log,
        stderr=err_log,
        creationflags=creationflags,
        close_fds=True,
    )
    log("backend pid=%s" % proc.pid)
    deadline = time.time() + 45
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(
                "后台服务启动失败（退出码 %s）。请查看 data/logs/server.err.log。" % proc.returncode
            )
        data = health(port)
        if data:
            return data
        time.sleep(0.4)
    raise RuntimeError("后台服务在 45 秒内未就绪，请查看 data/logs/server.err.log。")


def open_window(port: int, debug: bool = False) -> None:
    url = "http://127.0.0.1:%d/" % port
    # 在创建窗口之前声明 AUMID；放在这里也保证直接调用 open_window() 时生效。
    set_app_user_model_id()
    try:
        # 确保以脚本方式或 pythonw 启动时都能找到项目根的 qt_app 包。
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from qt_app.main import run_window  # noqa: PLC0415
    except Exception as exc:  # PyQt5 缺失
        log("qt unavailable: %r" % (exc,))
        message_box("Qt 界面组件不可用，无法打开窗口。\n\n请确认已安装 PyQt5。\n\n%s" % exc)
        return
    try:
        log("opening Qt window for %s" % url)
        rc = run_window(api_url=url.rstrip("/"), data_dir=str(ROOT / "data"))
        log("qt window closed rc=%s" % (rc,))
    except Exception as exc:
        log("qt window failed: %r\n%s" % (exc, traceback.format_exc()))
        message_box("Qt 窗口启动失败。\n\n%s" % exc)


def main() -> int:
    # 尽早声明 AUMID：此时还没有创建任何窗口，后续错误弹窗/桌面窗口都归属于「画师收集器」。
    if set_app_user_model_id():
        log("app_user_model_id=%s" % APP_USER_MODEL_ID)
    parser = argparse.ArgumentParser(description="画师收集器 desktop entry")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--backend-only", action="store_true", help="only ensure the local backend is running")
    parser.add_argument("--debug", action="store_true", help="保留兼容参数（Qt 原生窗口不提供网页 devtools）")
    args = parser.parse_args()

    try:
        info = ensure_backend(args.port)
    except Exception as exc:
        log("backend error: %s" % exc)
        message_box(str(exc))
        return 1

    log("backend ready pid=%s artists=%s" % (info.get("pid"), (info.get("data") or {}).get("artists")))
    if args.backend_only:
        return 0
    open_window(args.port, debug=args.debug)
    return 0


if __name__ == "__main__":
    sys.exit(main())
