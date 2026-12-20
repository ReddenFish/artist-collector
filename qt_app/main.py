"""Qt 原生界面入口。

用法：
  python -X utf8 -m qt_app.main [--api http://127.0.0.1:8788] [--data-dir data]
  python app/desktop.py        （推荐：先确保后端启动了再打开本窗口）
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

# 允许以脚本或 -m 方式运行
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication

from qt_app.api import ApiClient, DEFAULT_BASE_URL
from qt_app.shell import MainWindow
from qt_app.theme import apply_app_theme


def _install_hang_watchdog(data_path: Path) -> None:
    """主线程卡顿监测：事件循环超过 8 秒无心跳时把各线程栈写入 data/logs/qt_hang.log。

    只在真正运行桌面窗口（run_window）时启用，不影响测试/冒烟；可用 ARTIST_DISABLE_WATCHDOG=1 关闭。
    """
    if os.environ.get("ARTIST_DISABLE_WATCHDOG", "").strip().lower() in ("1", "true", "yes"):
        return
    try:
        import faulthandler
        import threading
        import time
        from PyQt5.QtCore import QTimer

        app = QApplication.instance()
        if app is None:
            return
        log_path = Path(data_path) / "logs" / "qt_hang.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        state = {"beat": time.monotonic(), "last_dump": 0.0}
        timer = QTimer()
        timer.setInterval(1000)

        def _beat() -> None:
            state["beat"] = time.monotonic()

        timer.timeout.connect(_beat)
        timer.start()
        app._qt_hang_timer = timer  # 保持引用，防止被回收

        def _watch() -> None:
            while True:
                time.sleep(2.0)
                now = time.monotonic()
                stalled = now - state["beat"]
                if stalled > 8.0 and now - state["last_dump"] > 30.0:
                    state["last_dump"] = now
                    try:
                        with open(log_path, "a", encoding="utf-8") as fh:
                            fh.write("\n[%s] 主线程超过 %.1f 秒无响应，线程栈转储：\n"
                                     % (time.strftime("%Y-%m-%d %H:%M:%S"), stalled))
                            fh.flush()
                            faulthandler.dump_traceback(file=fh, all_threads=True)
                            fh.flush()
                    except Exception:
                        pass

        threading.Thread(target=_watch, name="qt-hang-watchdog", daemon=True).start()
    except Exception:
        pass


def create_app(argv=None) -> QApplication:
    app = QApplication.instance()
    if app is None:
        QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
        QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
        try:
            QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
        except Exception:
            pass
        app = QApplication(argv if argv is not None else sys.argv[:1])
    app.setApplicationName("画师收集器")
    app.setApplicationDisplayName("画师收集器")
    app.setOrganizationName("ArtistCollector")
    apply_app_theme(app)
    return app


def run_window(api_url: str | None = None, data_dir: str | None = None, show: bool = True) -> int:
    app = create_app(sys.argv[:1])
    api = ApiClient(api_url or DEFAULT_BASE_URL)
    root = Path(__file__).resolve().parent.parent
    data_path = Path(data_dir) if data_dir else (Path(os.environ["ARTIST_DATA_DIR"]) if os.environ.get("ARTIST_DATA_DIR") else root / "data")
    win = MainWindow(api=api, data_dir=data_path)
    win.show()
    _install_hang_watchdog(data_path)
    return app.exec_()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="画师收集器 · Qt 原生界面")
    parser.add_argument("--api", default=None, help="本机后端地址（默认 http://127.0.0.1:8788）")
    parser.add_argument("--data-dir", default=None, help="本地数据目录（默认项目 data/；找不到图片时自动回退 /media/）")
    parser.add_argument("--smoke", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.smoke:
        app = create_app(sys.argv[:1])
        win = MainWindow(api=ApiClient(args.api or DEFAULT_BASE_URL),
                         data_dir=Path(args.data_dir) if args.data_dir else Path(__file__).resolve().parent.parent / "data")
        win.show()
        from PyQt5.QtCore import QTimer
        QTimer.singleShot(800, app.quit)
        return app.exec_()
    return run_window(args.api, args.data_dir)


if __name__ == "__main__":
    raise SystemExit(main())
