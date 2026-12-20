# -*- coding: utf-8 -*-
"""Round33: 系统托盘（关闭隐藏/点击恢复/右键退出并停后端）+ 后端 shutdown 路由。

运行（需要可见 Windows 桌面会话；测试自身不关闭真实后端，仅用 SpyApi 记录 shutdown 调用）：
    QT_QPA_PLATFORM=windows python -X utf8 tools/test_qt_tray.py
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "windows")

from PyQt5.QtWidgets import QApplication, QSystemTrayIcon

from qt_app.api import ApiClient, DEFAULT_BASE_URL
from qt_app.main import create_app
from qt_app.shell import MainWindow


class SpyApi(ApiClient):
    shutdown_calls = 0

    def shutdown_app(self, timeout: float = 4.0) -> dict:
        SpyApi.shutdown_calls += 1
        return {"ok": True, "spy": True}


def main() -> int:
    app = create_app(sys.argv[:1])
    checks = []

    def ck(name, cond):
        checks.append((name, bool(cond)))
        print(("PASS " if cond else "FAIL ") + name)

    def pump(sec: float):
        end = time.time() + sec
        while time.time() < end:
            app.processEvents()
            time.sleep(0.03)

    if not QSystemTrayIcon.isSystemTrayAvailable():
        print("SKIP 系统托盘不可用（当前会话无通知区域）")
        return 0
    api = SpyApi(DEFAULT_BASE_URL)
    win = MainWindow(api=api, enable_tray=True)
    win.show()
    pump(1.2)
    ck("托盘图标已创建并可见", win._tray is not None and win._tray.isVisible())
    ck("关闭窗口不退出应用（quitOnLastWindowClosed=False）", app.quitOnLastWindowClosed() is False)
    ck("托盘菜单含 显示/隐藏/退出", win._tray_menu is not None and
       [a.text() for a in win._tray_menu.actions() if not a.isSeparator()] == ["显示主窗口", "隐藏到托盘", "退出画师收集器"])

    win.close()
    pump(0.6)
    ck("点关闭后主窗隐藏而非退出", win.isVisible() is False and win._explicit_quit is False and win.isHidden() is True)
    ck("关闭到托盘时未请求停后端", SpyApi.shutdown_calls == 0)
    ck("隐藏后应用仍在运行", win._tray is not None and win._tray.isVisible())

    ck("托盘恢复：窗口重新可见", win._restore_from_tray() is True)
    pump(0.6)
    ck("恢复后 isVisible=True", win.isVisible() is True and win.isMinimized() is False)

    ck("隐藏到托盘：再次隐藏", win._hide_to_tray() is True)
    pump(0.4)
    ck("第二次隐藏仍不退出", win.isVisible() is False and SpyApi.shutdown_calls == 0)
    win._restore_from_tray()
    pump(0.4)

    win._quit_from_tray()
    pump(0.8)
    ck("托盘退出：调用后端 shutdown 一次", SpyApi.shutdown_calls == 1)
    ck("托盘退出：置 explicit_quit 且移除托盘", win._explicit_quit is True and win._tray is None)
    ck("托盘退出：窗口已关闭", win.isVisible() is False)

    passed = sum(1 for _, ok in checks if ok)
    failed = len(checks) - passed
    print("RESULT pass=%d fail=%d" % (passed, failed))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
