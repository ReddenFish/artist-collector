"""主窗口外壳：顶栏（横向导航）、页面栈、异步任务、弹层与全局状态。"""
from __future__ import annotations

import importlib
import os
import time
import traceback
from pathlib import Path

from PyQt5.QtCore import QEvent, QObject, QSettings, QSize, Qt, QThreadPool, QTimer, QUrl, pyqtSignal, QRunnable
from PyQt5.QtGui import QDesktopServices, QIcon, QKeySequence
from PyQt5.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QMainWindow, QMenu, QPushButton, QShortcut,
    QSplitter, QStackedWidget, QSystemTrayIcon, QVBoxLayout, QWidget,
)

from .api import ApiClient, ApiError
from .images import ImageStore
from .theme import C
from .widgets.floating_progress import FloatingProgress
from .widgets.common import Toast, make_button
from .widgets.wheel_guard import install_wheel_guard

PAGE_SPECS = [
    # key, 标题, 模块, 类名
    ("artists", "画师档案", "qt_app.pages.artists_page", "ArtistsPage"),
    ("following", "关注列表", "qt_app.pages.following_page", "FollowingPage"),
    ("crawler", "爬虫列表", "qt_app.pages.crawler_page", "CrawlerPage"),
    ("eagle", "Eagle 档案", "qt_app.pages.eagle_page", "EaglePage"),
    ("settings", "设置", "qt_app.pages.settings_page", "SettingsPage"),
]


class _AsyncSignals(QObject):
    done = pyqtSignal(object)
    failed = pyqtSignal(object)


class _AsyncTask(QRunnable):
    def __init__(self, fn, signals: _AsyncSignals):
        super().__init__()
        self.fn = fn
        self.signals = signals

    def run(self) -> None:
        try:
            result = self.fn()
        except Exception as exc:  # noqa: BLE001 - 交给 UI 回调展示
            try:
                self.signals.failed.emit(exc)
            except Exception:
                pass
        else:
            try:
                self.signals.done.emit(result)
            except Exception:
                pass


class PlaceholderPage(QWidget):
    """页面模块缺失/加载失败时的占位（开发/诊断用）。"""

    def __init__(self, shell, key: str, title: str, error: str = ""):
        super().__init__()
        self.shell = shell
        self.key = key
        lay = QVBoxLayout(self)
        lay.setContentsMargins(32, 32, 32, 32)
        lay.addStretch(1)
        lab = QLabel(title)
        lab.setProperty("role", "title")
        lab.setAlignment(Qt.AlignCenter)
        lay.addWidget(lab)
        sub = QLabel("页面模块尚未就绪" + ("：" + error if error else "。"))
        sub.setProperty("role", "muted")
        sub.setAlignment(Qt.AlignCenter)
        sub.setWordWrap(True)
        lay.addWidget(sub)
        lay.addStretch(1)

    def refresh(self, force: bool = False) -> None:
        pass

    def on_show(self) -> None:
        pass


class MainWindow(QMainWindow):
    def __init__(self, api: ApiClient | None = None, data_dir: str | Path | None = None,
                 enable_tray: bool | None = None):
        super().__init__()
        self.api = api or ApiClient()
        self.data_dir = Path(data_dir) if data_dir else (Path(__file__).resolve().parent.parent / "data")
        self.images = ImageStore(self.api, self.data_dir, parent=self)
        self._tasks: set[_AsyncSignals] = set()
        self._pages: dict[str, QWidget] = {}
        self._nav_buttons: dict[str, QPushButton] = {}
        self._nav_titles: dict[str, str] = {}
        self._current_key = ""
        self._status_text = "连接本地服务…"
        self._meta_loaded = False
        self._overlay_stack: list[QWidget] = []
        self._overlay_meta: dict[QWidget, dict] = {}
        self._overlay_closing_all = False
        # 右侧画师详情分栏（Round 30）：详情不再压入 overlay_stack，而是放在
        # QSplitter 的右栏；查看器仍通过 overlay_host 叠在分栏之上。
        self._detail_dialog: QWidget | None = None
        self._detail_host: QWidget | None = None
        self._detail_layout: QVBoxLayout | None = None
        self._detail_refresh_on_close = False
        self._detail_swapping = False
        self._detail_ratio = 0.5
        self._detail_user_resized = False
        self._applying_split = False
        # 全局悬浮进度条（Round 31）：合并 ProgressHub 本地任务与 /api/crawler/status。
        self._progress_hold = 4.2
        self._progress_shutdown = False
        self._hub = None
        self._hub_snapshot: dict = {"active": False, "tasks": [], "latest": None}
        self._hub_latest_key = ""
        self._hub_latest: dict | None = None
        self._hub_latest_expiry = 0.0
        self._crawler_snapshot: dict = {}
        self._crawler_was_running = False
        self._crawler_poll_init = False
        self._crawler_poll_busy = False
        self._crawler_finished_seen = None
        self._crawler_done: dict | None = None
        self._crawler_done_expiry = 0.0
        self._cancel_crawler_pending = False
        # 托盘（Round 33）：真实桌面默认启用；offscreen / 测试可显式禁用。
        self._tray = None
        self._tray_menu = None
        self._tray_was_maximized = False
        self._tray_notice_shown = False
        self._explicit_quit = False
        self._ui_torn_down = False
        if enable_tray is None:
            platform = os.environ.get("QT_QPA_PLATFORM", "").strip().lower()
            disabled = os.environ.get("ARTIST_DISABLE_TRAY", "").strip().lower() in ("1", "true", "yes")
            enable_tray = (not disabled and platform not in ("offscreen", "minimal", "minimalegl")
                           and QSystemTrayIcon.isSystemTrayAvailable())
        self._tray_enabled = bool(enable_tray)
        # 全局滚轮守卫（Round 30 m18685）：鼠标经过下拉框时滚动页面，不误改选中项。
        install_wheel_guard(QApplication.instance())

        self.setWindowTitle("画师收集器")
        icon_path = Path(__file__).resolve().parent.parent / "app" / "assets" / "artist.ico"
        self._app_icon = QIcon(str(icon_path)) if icon_path.is_file() else QIcon()
        if not self._app_icon.isNull():
            self.setWindowIcon(self._app_icon)
        self.setMinimumSize(1020, 660)
        self.resize(1380, 880)

        root = QWidget()
        root.setObjectName("contentRoot")
        self.setCentralWidget(root)
        vbox = QVBoxLayout(root)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(0)

        self._build_topbar()
        vbox.addWidget(self.top_bar)

        body = QWidget()
        body.setObjectName("contentRoot")
        bl = QVBoxLayout(body)
        bl.setContentsMargins(18, 14, 18, 14)
        bl.setSpacing(0)
        self.splitter = QSplitter(Qt.Horizontal, body)
        self.splitter.setObjectName("mainSplitter")
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(6)
        self.splitter.setStyleSheet(
            "QSplitter#mainSplitter::handle { background: #262a32; }"
            "QSplitter#mainSplitter::handle:hover { background: #35557f; }"
            "QSplitter#mainSplitter::handle:pressed { background: #5b9cff; }"
        )
        self.stack = QStackedWidget()
        self.stack.setObjectName("pageStack")
        self.stack.setMinimumWidth(340)
        self.splitter.addWidget(self.stack)
        # 右栏宿主：默认隐藏；打开画师详情时显示，由 QSplitter 提供可拖动分隔条。
        detail_host = QWidget(self.splitter)
        detail_host.setObjectName("detailHost")
        detail_host.setAttribute(Qt.WA_StyledBackground, True)
        detail_host.setStyleSheet(f"QWidget#detailHost {{ background: {C['bg']}; }}")
        detail_host.setMinimumWidth(620)
        detail_layout = QVBoxLayout(detail_host)
        detail_layout.setContentsMargins(0, 0, 0, 0)
        detail_layout.setSpacing(0)
        self._detail_host = detail_host
        self._detail_layout = detail_layout
        self.splitter.addWidget(detail_host)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)
        self.splitter.setCollapsible(0, False)
        self.splitter.setCollapsible(1, False)
        detail_host.hide()
        self.splitter.splitterMoved.connect(self._on_splitter_moved)
        bl.addWidget(self.splitter)
        vbox.addWidget(body, 1)

        # 单窗口覆盖层：详情、图片查看器、分类面板都嵌在主窗内，不再各自弹顶层窗。
        # 放在 body 之后创建、位于 Toast 之前，Toast 仍可通过 raise_() 显示在最上层。
        host = QWidget(root)
        host.setObjectName("overlayHost")
        host.setAttribute(Qt.WA_StyledBackground, True)
        host.setStyleSheet(f"QWidget#overlayHost {{ background: {C['bg']}; }}")
        host.hide()
        self._overlay_host = host
        host.installEventFilter(self)

        # 悬浮进度条始终位于所有页面/覆盖层之上、Toast 之下；不加入布局，不占高度。
        self._floating_progress = FloatingProgress(root)
        self._floating_progress.cancelRequested.connect(self._on_progress_cancel)
        self._progress_expiry_timer = QTimer(self)
        self._progress_expiry_timer.setSingleShot(True)
        self._progress_expiry_timer.timeout.connect(self._expire_progress_transients)
        self._progress_timer = QTimer(self)
        self._progress_timer.setInterval(1000)
        self._progress_timer.timeout.connect(self._poll_crawler_status)
        self._init_progress_hub()
        self._progress_timer.start()

        self._toast = Toast(root)

        # 恢复窗口位置/大小
        try:
            settings = QSettings("ArtistCollector", "QtApp")
            geo = settings.value("window/geometry")
            if geo is not None:
                self.restoreGeometry(geo)
        except Exception:
            pass

        # 快捷键
        QShortcut(QKeySequence("Ctrl+R"), self, activated=self.refresh_all)
        QShortcut(QKeySequence("F5"), self, activated=self.refresh_all)
        for idx, (key, _title, _m, _c) in enumerate(PAGE_SPECS, start=1):
            QShortcut(QKeySequence(f"Ctrl+{idx}"), self, activated=lambda k=key: self.goto(k))

        self.goto("artists")
        self._setup_tray()
        # 顶栏状态/角标（异步，不阻塞首屏）
        QTimer.singleShot(40, self.refresh_meta)

    # -- system tray ----------------------------------------------------------
    def _setup_tray(self) -> None:
        """创建系统托盘图标：关闭主窗口仅隐藏，点击图标恢复，右键可退出并停后端。"""
        if not self._tray_enabled:
            return
        try:
            if not QSystemTrayIcon.isSystemTrayAvailable():
                return
            tray = QSystemTrayIcon(self._app_icon, self)
            tray.setToolTip("画师收集器")
            menu = QMenu(self)
            show_act = menu.addAction("显示主窗口")
            show_act.triggered.connect(self._restore_from_tray)
            hide_act = menu.addAction("隐藏到托盘")
            hide_act.triggered.connect(self._hide_to_tray)
            menu.addSeparator()
            quit_act = menu.addAction("退出画师收集器")
            quit_act.triggered.connect(self._quit_from_tray)
            tray.setContextMenu(menu)
            tray.activated.connect(self._on_tray_activated)
            tray.show()
            self._tray = tray
            self._tray_menu = menu
            app = QApplication.instance()
            if app is not None:
                app.setQuitOnLastWindowClosed(False)
                try:
                    app.aboutToQuit.connect(self._on_about_to_quit)
                except Exception:
                    pass
        except Exception:
            traceback.print_exc()
            self._tray = None

    def _on_tray_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self._restore_from_tray()

    def _hide_to_tray(self) -> bool:
        if self._tray is None:
            return False
        self._tray_was_maximized = bool(self.isMaximized())
        try:
            QSettings("ArtistCollector", "QtApp").setValue("window/geometry", self.saveGeometry())
        except Exception:
            pass
        self.hide()
        if not self._tray_notice_shown:
            self._tray_notice_shown = True
            try:
                self._tray.showMessage(
                    "画师收集器", "已隐藏到托盘，点击托盘图标重新打开；右键托盘图标可退出。",
                    QSystemTrayIcon.Information, 3500,
                )
            except Exception:
                pass
        return True

    def _restore_from_tray(self) -> bool:
        if self._tray is None:
            return False
        if getattr(self, "_tray_was_maximized", False):
            self.showMaximized()
        else:
            self.showNormal()
        self.raise_()
        self.activateWindow()
        try:
            QTimer.singleShot(60, self.activateWindow)
        except Exception:
            pass
        return True

    def _on_about_to_quit(self) -> None:
        try:
            if self._tray is not None:
                self._tray.hide()
        except Exception:
            pass

    def _shutdown_backend(self) -> None:
        """托盘退出时请求本机后端优雅退出，避免后台残留。"""
        if getattr(self, "_backend_shutdown_sent", False):
            return
        self._backend_shutdown_sent = True
        try:
            self.api.shutdown_app(timeout=3.0)
        except Exception:
            pass
        try:
            self.api.close()
        except Exception:
            pass

    def _quit_from_tray(self) -> None:
        if self._explicit_quit:
            return
        self._explicit_quit = True
        try:
            self._teardown_ui()
        except Exception:
            traceback.print_exc()
        self._shutdown_backend()
        try:
            if self._tray is not None:
                self._tray.hide()
        except Exception:
            pass
        self._tray = None
        try:
            self.close()
        except Exception:
            traceback.print_exc()
        app = QApplication.instance()
        if app is not None:
            try:
                QTimer.singleShot(0, app.quit)
            except Exception:
                app.quit()

    # -- top bar -------------------------------------------------------------
    def _build_topbar(self) -> None:
        bar = QWidget()
        bar.setObjectName("topBar")
        bar.setFixedHeight(60)
        self.top_bar = bar
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(20, 0, 16, 0)
        lay.setSpacing(6)

        mark = QLabel("画")
        mark.setObjectName("brandMark")
        mark.setAlignment(Qt.AlignCenter)
        mark.setFixedSize(34, 34)
        lay.addWidget(mark)

        title = QLabel("画师收集器")
        title.setObjectName("brandTitle")
        lay.addWidget(title)
        lay.addSpacing(16)

        for key, text, _mod, _cls in PAGE_SPECS:
            btn = QPushButton(text)
            btn.setObjectName("navBtn")
            btn.setProperty("page", key)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFocusPolicy(Qt.NoFocus)
            btn.clicked.connect(lambda _=False, k=key: self.goto(k))
            self._nav_buttons[key] = btn
            self._nav_titles[key] = text
            lay.addWidget(btn)

        lay.addStretch(1)

        self.status_pill = QLabel("● 连接本地服务…")
        self.status_pill.setObjectName("statusPill")
        self.status_pill.setAlignment(Qt.AlignCenter)
        self.status_pill.setStyleSheet(
            "background:#1c2a24; color:#8fd9b6; border:1px solid #2b463b; border-radius:10px;"
            "padding:4px 11px; font-size:11px;"
        )
        lay.addWidget(self.status_pill)
        lay.addSpacing(6)

        self.refresh_btn = QPushButton("↻")
        self.refresh_btn.setObjectName("refreshBtn")
        self.refresh_btn.setProperty("role", "icon")
        self.refresh_btn.setToolTip("刷新当前页面（Ctrl+R）")
        self.refresh_btn.setCursor(Qt.PointingHandCursor)
        self.refresh_btn.setFixedSize(32, 30)
        self.refresh_btn.clicked.connect(self.refresh_all)
        lay.addWidget(self.refresh_btn)

    # -- navigation ----------------------------------------------------------
    def goto(self, key: str, **_kwargs) -> None:
        if key not in self._nav_titles:
            return
        # 切换顶栏页面时收起右侧详情栏（同一页面重复点击保持现状）。
        if key != self._current_key and self._detail_dialog is not None:
            self.collapse_artist_panel()
        page = self._pages.get(key)
        if page is None:
            page = self._create_page(key)
            self._pages[key] = page
            self.stack.addWidget(page)
        self.stack.setCurrentWidget(page)
        self._current_key = key
        for k, btn in self._nav_buttons.items():
            btn.setProperty("active", "true" if k == key else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        if hasattr(page, "on_show"):
            try:
                page.on_show()
            except Exception:
                traceback.print_exc()

    def _create_page(self, key: str) -> QWidget:
        spec = next((s for s in PAGE_SPECS if s[0] == key), None)
        if spec is None:
            return PlaceholderPage(self, key, key)
        _k, title, module_name, class_name = spec
        try:
            mod = importlib.import_module(module_name)
            cls = getattr(mod, class_name)
            page = cls(self)
            page.setObjectName(f"page_{key}")
            return page
        except Exception as exc:  # noqa: BLE001 - 页面上展示诊断
            traceback.print_exc()
            return PlaceholderPage(self, key, title, error=f"{type(exc).__name__}: {exc}")

    def current_page(self):
        return self._pages.get(self._current_key)

    def refresh_all(self) -> None:
        page = self.current_page()
        if page is not None and hasattr(page, "refresh"):
            try:
                page.refresh(force=True)
            except Exception:
                traceback.print_exc()
        self.refresh_meta()

    # -- badges/status -------------------------------------------------------
    def refresh_meta(self) -> None:
        def work():
            health = self.api.health()
            following = self.api.following()
            crawler = self.api.crawler()
            return {"health": health, "following": following, "crawler": crawler}

        def ok(data):
            health = data.get("health") or {}
            artists = (health.get("data") or {}).get("artists")
            self._status_text = "服务正常" + (f" · {artists} 位" if artists is not None else "")
            self.status_pill.setText("● " + self._status_text)
            self.status_pill.setStyleSheet(
                "background:#1c2a24; color:#8fd9b6; border:1px solid #2b463b; border-radius:10px;"
                "padding:4px 11px; font-size:11px;"
            )
            fol = data.get("following") or {}
            new_count = int(fol.get("new_count") or 0)
            crawler = data.get("crawler") or {}
            crawler_n = int((crawler.get("counts") or {}).get("artists") or 0)
            self._set_nav_badge("following", new_count)
            self._set_nav_badge("crawler", crawler_n)
            self._meta_loaded = True

        def err(exc):
            self.status_pill.setText("● 本地服务未连接")
            self.status_pill.setToolTip(str(exc))
            self.status_pill.setStyleSheet(
                "background:#3a2225; color:#ffc0c0; border:1px solid #5a3237; border-radius:10px;"
                "padding:4px 11px; font-size:11px;"
            )

        self.run_async(work, ok, err)

    def _set_nav_badge(self, key: str, count: int) -> None:
        btn = self._nav_buttons.get(key)
        if btn is None:
            return
        base = self._nav_titles.get(key, key)
        if count > 0:
            text = f"{base}  {count if count < 1000 else '999+'}"
            btn.setProperty("badge", "true")
        else:
            text = base
            btn.setProperty("badge", "false")
        btn.setText(text)
        btn.style().unpolish(btn)
        btn.style().polish(btn)

    # -- async ---------------------------------------------------------------
    def run_async(self, fn, on_ok=None, on_err=None, owner=None):
        """后台执行 fn()，在主线程回调 on_ok(result) / on_err(exc)。"""
        signals = _AsyncSignals()
        self._tasks.add(signals)

        def _cleanup():
            self._tasks.discard(signals)

        def _ok(result):
            _cleanup()
            if owner is not None:
                try:
                    import sip
                    if sip.isdeleted(owner):
                        return
                except Exception:
                    pass
            if on_ok is not None:
                try:
                    on_ok(result)
                except Exception:
                    traceback.print_exc()

        def _err(exc):
            _cleanup()
            if owner is not None:
                try:
                    import sip
                    if sip.isdeleted(owner):
                        return
                except Exception:
                    pass
            if on_err is not None:
                try:
                    on_err(exc)
                except Exception:
                    traceback.print_exc()

        signals.done.connect(_ok)
        signals.failed.connect(_err)
        QThreadPool.globalInstance().start(_AsyncTask(fn, signals))
        return signals

    # -- toast / overlays ----------------------------------------------------
    def toast(self, text: str, kind: str = "info", msec: int = 2800) -> None:
        try:
            self._toast.show_message(text, kind, msec)
            try:
                if self._floating_progress.isVisible():
                    self._floating_progress._reposition()
                self._toast.raise_()
            except Exception:
                pass
        except Exception:
            traceback.print_exc()

    # -- global floating progress (Round 31) ---------------------------------
    def _init_progress_hub(self) -> None:
        """连接 following-frontend 的 ProgressHub；模块缺失时自动退化为仅爬虫进度。"""
        try:
            from .progress_hub import progress_hub
            self._hub = progress_hub()
            self._hub_snapshot = self._hub.snapshot()
            latest = self._hub_snapshot.get("latest") if isinstance(self._hub_snapshot, dict) else None
            # 启动前已存在的旧“最近完成”不弹出，只接新完成事件。
            if isinstance(latest, dict):
                self._hub_latest_key = str(latest.get("task_id") or "")
            self._hub.changed.connect(self._on_progress_hub_changed)
        except Exception:
            self._hub = None
            traceback.print_exc()

    def _on_progress_hub_changed(self, snapshot=None) -> None:
        if self._progress_shutdown:
            return
        try:
            snap = snapshot if isinstance(snapshot, dict) else (self._hub.snapshot() if self._hub else {})
            self._hub_snapshot = snap if isinstance(snap, dict) else {"active": False, "tasks": [], "latest": None}
            latest = self._hub_snapshot.get("latest")
            if isinstance(latest, dict) and latest.get("state") == "finished":
                key = str(latest.get("task_id") or "")
                if key and key != self._hub_latest_key:
                    self._hub_latest_key = key
                    self._hub_latest = dict(latest)
                    self._hub_latest_expiry = time.monotonic() + self._progress_hold
                    self._schedule_progress_expiry()
            self._refresh_floating_progress()
            self._adjust_crawler_poll_interval()
        except Exception:
            traceback.print_exc()

    def _poll_crawler_status(self) -> None:
        if self._progress_shutdown or self._crawler_poll_busy:
            return
        fn = getattr(self.api, "crawler_status", None)
        if not callable(fn):
            return
        self._crawler_poll_busy = True

        def work():
            return fn()

        def ok(payload):
            self._crawler_poll_busy = False
            self._on_crawler_status(payload)
            self._adjust_crawler_poll_interval(payload)

        def err(_exc):
            self._crawler_poll_busy = False
            # 状态轮询失败不打扰用户（断线提示由顶栏状态胶囊负责）；保留上一次已知进度。

        self.run_async(work, ok, err, owner=self)

    def _adjust_crawler_poll_interval(self, payload=None) -> None:
        """空闲时降低 /api/crawler/status 轮询频率，抓取/Eagle 进行中恢复 1 秒。"""
        try:
            snapshot = payload if isinstance(payload, dict) else (
                self._crawler_snapshot if isinstance(self._crawler_snapshot, dict) else {}
            )
            active = bool(snapshot.get("running"))
            eagle = snapshot.get("eagle") if isinstance(snapshot.get("eagle"), dict) else {}
            if eagle.get("running"):
                active = True
            if self._crawler_done is not None or self._hub_latest is not None:
                active = True
            hub = self._hub_snapshot if isinstance(self._hub_snapshot, dict) else {}
            if hub.get("tasks"):
                active = True
            interval = 1000 if active else 5000
            if self._progress_timer.interval() != interval:
                self._progress_timer.setInterval(interval)
        except Exception:
            traceback.print_exc()

    def _on_crawler_status(self, payload) -> None:
        if self._progress_shutdown or not isinstance(payload, dict):
            return
        try:
            running = bool(payload.get("running"))
            first = not self._crawler_poll_init
            prev_running = self._crawler_was_running
            finished_at = payload.get("finished_at")
            just_finished = prev_running or (
                not first and not running and bool(finished_at) and finished_at != self._crawler_finished_seen
            )
            self._crawler_snapshot = payload
            self._crawler_poll_init = True
            self._crawler_was_running = running
            if running:
                # 新一轮任务开始：收起上一轮的结果条。
                self._crawler_done = None
                self._crawler_done_expiry = 0.0
            elif just_finished:
                error = str(payload.get("last_error") or "").strip()
                ok = not error
                current = payload.get("current") if isinstance(payload.get("current"), dict) else {}
                label = "抓取作品"
                plats = {"pixiv": "Pixiv", "twitter": "Twitter/X", "gelbooru": "Gelbooru",
                         "artstation": "ArtStation", "bilibili": "哔哩哔哩", "mihuashi": "米画师",
                         "weibo": "微博", "xiaohongshu": "小红书"}
                platform = str(payload.get("platform") or "").strip()
                if not platform and str(current.get("phase") or "") in plats:
                    platform = str(current.get("phase") or "")
                if platform in plats:
                    label = "抓取作品 · " + plats[platform]
                detail = error or "抓取完成，作品列表已更新。"
                self._crawler_done = {
                    "key": "crawler-done", "source": "crawler", "label": label,
                    "detail": detail, "summary": detail, "state": "finished",
                    "ok": ok, "done": 0, "total": 0, "cancellable": False,
                }
                self._crawler_done_expiry = time.monotonic() + self._progress_hold
                self._schedule_progress_expiry()
            self._crawler_finished_seen = finished_at
            self._refresh_floating_progress()
        except Exception:
            traceback.print_exc()

    def _schedule_progress_expiry(self) -> None:
        try:
            now = time.monotonic()
            deadlines = []
            if self._hub_latest is not None and self._hub_latest_expiry > now:
                deadlines.append(self._hub_latest_expiry)
            if self._crawler_done is not None and self._crawler_done_expiry > now:
                deadlines.append(self._crawler_done_expiry)
            if deadlines and not self._progress_shutdown:
                self._progress_expiry_timer.start(max(40, int((min(deadlines) - now) * 1000) + 25))
        except Exception:
            traceback.print_exc()

    def _expire_progress_transients(self) -> None:
        try:
            now = time.monotonic()
            if self._hub_latest is not None and self._hub_latest_expiry <= now:
                self._hub_latest = None
            if self._crawler_done is not None and self._crawler_done_expiry <= now:
                self._crawler_done = None
            self._schedule_progress_expiry()
            self._refresh_floating_progress()
            self._adjust_crawler_poll_interval()
        except Exception:
            traceback.print_exc()

    def _progress_tasks(self) -> list[dict]:
        """把 ProgressHub 快照 + 爬虫状态归一成浮层行（运行中在前，短暂结果在后）。"""
        items: list[dict] = []
        now = time.monotonic()
        hub = self._hub_snapshot if isinstance(self._hub_snapshot, dict) else {}
        for task in hub.get("tasks") or []:
            if not isinstance(task, dict):
                continue
            total = max(0, int(task.get("total") or 0))
            done = max(0, int(task.get("done") or 0))
            detail = str(task.get("detail") or "").strip()
            if detail:
                detail_text = "正在处理：" + detail
            elif total > 0:
                detail_text = "已处理 %d/%d 位" % (min(done, total), total)
            else:
                detail_text = "正在更新预览…"
            items.append({
                "key": "hub:" + str(task.get("task_id") or ""),
                "source": "hub",
                "label": str(task.get("label") or "更新预览"),
                "detail": detail_text,
                "done": done, "total": total,
                "state": "running", "ok": None, "cancellable": False,
            })

        crawler = self._crawler_snapshot if isinstance(self._crawler_snapshot, dict) else {}
        if crawler.get("running"):
            cur = crawler.get("current") if isinstance(crawler.get("current"), dict) else {}
            plats = {"pixiv": "Pixiv", "twitter": "Twitter/X", "gelbooru": "Gelbooru",
                     "artstation": "ArtStation", "bilibili": "哔哩哔哩", "mihuashi": "米画师",
                     "weibo": "微博", "xiaohongshu": "小红书"}
            phase = str(cur.get("phase") or "").strip()
            platform = str(crawler.get("platform") or "").strip() or (phase if phase in plats else "")
            label = "抓取作品" + (" · " + plats[platform] if platform in plats else "")
            message = str(cur.get("message") or "").strip()
            artist = str(cur.get("artist_name") or "").strip()
            if artist and message and artist not in message:
                detail = artist + " · " + message
            else:
                detail = message or (("正在处理 " + artist + "…") if artist else "正在准备抓取…")
            items.append({
                "key": "crawler", "source": "crawler", "label": label,
                "detail": detail,
                "done": max(0, int(cur.get("done") or 0)),
                "total": max(0, int(cur.get("total") or 0)),
                "state": "running", "ok": None, "cancellable": True,
                "cancelling": bool(self._cancel_crawler_pending),
                "cancel_tip": "取消当前抓取任务" if not self._cancel_crawler_pending else "正在请求取消…",
            })
        eagle = crawler.get("eagle") if isinstance(crawler.get("eagle"), dict) else {}
        if eagle.get("running"):
            items.append({
                "key": "eagle-sync", "source": "eagle", "label": "Eagle 同步",
                "detail": str(eagle.get("message") or "").strip() or "正在将抓取结果同步到 Eagle…",
                "done": 0, "total": 0, "state": "running", "ok": None, "cancellable": False,
            })

        if self._hub_latest is not None and self._hub_latest_expiry > now:
            task = self._hub_latest
            summary = str(task.get("summary") or "").strip() or ("更新预览完成" if task.get("ok", True) else "更新预览未完成")
            items.append({
                "key": "hub-done:" + str(task.get("task_id") or ""),
                "source": "hub", "label": str(task.get("label") or "更新预览"),
                "detail": summary, "summary": summary,
                "done": int(task.get("total") or 0), "total": int(task.get("total") or 0),
                "state": "finished", "ok": bool(task.get("ok", True)), "cancellable": False,
            })
        if self._crawler_done is not None and self._crawler_done_expiry > now:
            items.append(dict(self._crawler_done))
        return items

    def _refresh_floating_progress(self) -> None:
        if self._progress_shutdown:
            return
        try:
            self._floating_progress.set_tasks(self._progress_tasks())
        except Exception:
            traceback.print_exc()

    def _on_progress_cancel(self, key: str) -> None:
        if str(key) == "crawler":
            self._request_cancel_crawler()

    def _request_cancel_crawler(self) -> None:
        if self._cancel_crawler_pending or not self._crawler_was_running:
            return
        self._cancel_crawler_pending = True
        self._refresh_floating_progress()
        # 说明：当前后端（Lead 20:21 版本）尚未实现 /api/crawler/cancel；此处按约定路径
        # 调用并在 404 时给出可读提示，待后端补齐后无需改 UI 即可生效。
        def work():
            return self.api.post("/api/crawler/cancel", {})

        def ok(_result):
            self._cancel_crawler_pending = False
            try:
                self.toast("已请求取消抓取任务，等待当前步骤收尾。", "info", 2600)
            except Exception:
                pass
            self._refresh_floating_progress()
            QTimer.singleShot(500, self._poll_crawler_status)

        def err(exc):
            self._cancel_crawler_pending = False
            self._refresh_floating_progress()
            status = int(getattr(exc, "status", 0) or 0)
            msg = str(getattr(exc, "message", "") or exc)
            if status == 404 or "不存在" in msg or "not_found" in str(getattr(exc, "code", "")):
                self.toast("当前本地服务暂不支持取消抓取任务（缺少 /api/crawler/cancel 接口）。", "warn", 3600)
            else:
                self.toast("取消抓取任务失败：" + msg, "error", 3200)
            self._schedule_progress_expiry()

        try:
            self.run_async(work, ok, err, owner=self)
        except Exception:
            self._cancel_crawler_pending = False
            self._refresh_floating_progress()
            traceback.print_exc()

    def _shutdown_progress_sources(self) -> None:
        self._progress_shutdown = True
        try:
            self._progress_timer.stop()
        except Exception:
            pass
        try:
            self._progress_expiry_timer.stop()
        except Exception:
            pass
        if self._hub is not None:
            try:
                self._hub.changed.disconnect(self._on_progress_hub_changed)
            except Exception:
                pass
        try:
            self._floating_progress.hide()
        except Exception:
            pass

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._sync_overlay_geometry()
        try:
            if self._detail_host is not None and self._detail_host.isVisible():
                self._apply_detail_split()
        except Exception:
            traceback.print_exc()
        try:
            self._toast._reposition()
        except Exception:
            pass
        try:
            if getattr(self, "_floating_progress", None) is not None:
                self._floating_progress._reposition()
        except Exception:
            pass

    def _teardown_ui(self) -> None:
        if self._ui_torn_down:
            return
        self._ui_torn_down = True
        self._shutdown_progress_sources()
        self._shutdown_overlays()
        self._shutdown_detail()
        try:
            QSettings("ArtistCollector", "QtApp").setValue("window/geometry", self.saveGeometry())
        except Exception:
            pass

    def closeEvent(self, ev):
        # 有托盘时：点 X 只隐藏到托盘，不退出、不停后端；托盘右键「退出」才真正退出。
        if self._tray is not None and not self._explicit_quit:
            ev.ignore()
            self._hide_to_tray()
            return
        self._teardown_ui()
        if self._explicit_quit:
            self._shutdown_backend()
        else:
            # 无托盘环境/测试：保留原有行为（后端由 desktop.py 决定是否复用）。
            try:
                self.api.close()
            except Exception:
                pass
        try:
            if self._tray is not None:
                self._tray.hide()
        except Exception:
            pass
        super().closeEvent(ev)

    def eventFilter(self, obj, ev):
        """拦截查看器黑色遮罩上的点击：点面板外黑区关闭查看器。"""
        try:
            if (obj is getattr(self, "_overlay_host", None)
                    and ev.type() == QEvent.MouseButtonPress
                    and getattr(ev, "button", lambda: None)() == Qt.LeftButton):
                stack = self._overlay_stack
                if stack:
                    top = stack[-1]
                    meta = self._overlay_meta.get(top) or {}
                    if meta.get("kind") == "viewer":
                        pos = self._overlay_host.mapFromGlobal(ev.globalPos())
                        if not top.geometry().contains(pos):
                            try:
                                top.close_viewer()
                            except Exception:
                                top.reject()
                            ev.accept()
                            return True
        except Exception:
            traceback.print_exc()
        return super().eventFilter(obj, ev)

    # -- embedded overlays (single-window) ----------------------------------
    def overlay_host(self) -> QWidget | None:
        """返回主窗内的覆盖层宿主控件；子对话框应嵌入它而不是成为顶层窗口。"""
        return self._overlay_host

    @property
    def overlay_active(self) -> bool:
        return bool(self._overlay_stack)

    def _sync_overlay_geometry(self) -> None:
        host = self._overlay_host
        root = self.centralWidget()
        if host is None or root is None:
            return
        try:
            host.setGeometry(root.rect())
            if self._overlay_stack:
                self._layout_overlays()
        except Exception:
            traceback.print_exc()

    def _layout_overlays(self) -> None:
        host = self._overlay_host
        if host is None:
            return
        hw, hh = max(1, host.width()), max(1, host.height())
        for widget in list(self._overlay_stack):
            meta = self._overlay_meta.get(widget) or {}
            try:
                if meta.get("kind") == "viewer":
                    # 查看器：居中约 72% × 78% 的面板（用户图二），黑区由宿主遮罩承担。
                    min_w = max(900, int(widget.minimumWidth() or 0))
                    min_h = max(580, int(widget.minimumHeight() or 0))
                    ww = int(round(hw * 0.72))
                    wh = int(round(hh * 0.78))
                    ww = max(min_w, min(ww, hw - 48))
                    wh = max(min_h, min(wh, hh - 48))
                    ww = min(max(1, hw), max(min_w, ww))
                    wh = min(max(1, hh), max(min_h, wh))
                    widget.setGeometry((hw - ww) // 2, (hh - wh) // 2, ww, wh)
                    continue
                if meta.get("fill", True):
                    widget.setGeometry(0, 0, hw, hh)
                    continue
                # 居中小面板（如 DSH 分类面板）：保持构造尺寸，超出宿主时收窄。
                want_w = max(1, int(widget.width() or 0))
                want_h = max(1, int(widget.height() or 0))
                min_w = max(1, int(widget.minimumWidth() or 0))
                min_h = max(1, int(widget.minimumHeight() or 0))
                ww = max(min_w, min(want_w, max(min_w, hw - 48)))
                wh = max(min_h, min(want_h, max(min_h, hh - 48)))
                widget.setGeometry((hw - ww) // 2, (hh - wh) // 2, ww, wh)
            except Exception:
                traceback.print_exc()

    def _apply_overlay_host_style(self) -> None:
        """查看器显示半透明黑色遮罩；其余内嵌弹层沿用不透明背景。"""
        host = self._overlay_host
        if host is None:
            return
        kind = ""
        if self._overlay_stack:
            top = self._overlay_stack[-1]
            kind = str((self._overlay_meta.get(top) or {}).get("kind") or "")
        try:
            if kind == "viewer":
                host.setStyleSheet("QWidget#overlayHost { background: rgba(6, 8, 12, 196); }")
            else:
                host.setStyleSheet(f"QWidget#overlayHost {{ background: {C['bg']}; }}")
        except Exception:
            traceback.print_exc()

    @staticmethod
    def _overlay_alive(widget) -> bool:
        if widget is None:
            return False
        try:
            import sip
            return not sip.isdeleted(widget)
        except Exception:
            return True

    def _focus_overlay(self, widget) -> None:
        if not self._overlay_alive(widget):
            return
        try:
            if widget.isVisible():
                widget.setFocus(Qt.OtherFocusReason)
        except Exception:
            pass

    def _prepare_embedded(self, dialog: QWidget) -> None:
        host = self._overlay_host
        if host is None:
            raise RuntimeError("覆盖层尚未初始化")
        # 顺序很重要：先挂到 host，再清掉 Dialog/Frameless 等顶层 flags，避免先出现
        # 一个顶层窗口。此时控件尚未 show()，用户不会看到任何闪现的小窗。
        # 已经是 host 的非顶层子控件（例如 viewer 以 embedded=True, parent=host 构造）
        # 时不要再 setParent/setWindowFlags，避免无谓的平台事件与 offscreen 警告。
        if dialog.parent() is not host:
            dialog.setParent(host)
        if dialog.isWindow() or int(dialog.windowType()) != 0:
            dialog.setWindowFlags(Qt.Widget)
        try:
            dialog.setModal(False)
            dialog.setWindowModality(Qt.NonModal)
        except Exception:
            pass
        try:
            dialog.setAttribute(Qt.WA_StyledBackground, True)
        except Exception:
            pass

    def open_embedded(self, dialog: QWidget, fill: bool = True, on_closed=None,
                      refresh_on_close: bool = False, kind: str = ""):
        """在主窗覆盖层中显示一个 QDialog/QWidget，而不是打开新的顶层窗口。

        - fill=True：铺满主窗内容区（画师详情、图片查看器）。
        - fill=False：居中显示（如 DSH 分类面板），保留构造时尺寸并随宿主缩放收窄。
        - kind="viewer"：按查看器尺寸（约 72%×78%）居中显示并使用半透明黑色遮罩；
          点击遮罩（面板外黑区）会关闭查看器。
        - 关闭（back/Esc/×/删除后 accept 等，最终走 QDialog.done/reject/accept）后
          自动出栈；若下面还有覆盖层（典型：详情上打开查看器），关闭查看器即返回详情。
        - 保留 `push_overlay` 别名与 `on_closed` 回调，供页面/面板按需清理自身引用。
        """
        host = self._overlay_host
        if host is None:
            raise RuntimeError("覆盖层尚未初始化")
        if dialog is None:
            raise ValueError("dialog 不能为空")
        if dialog in self._overlay_stack:
            try:
                dialog.show()
                dialog.raise_()
            except Exception:
                pass
            return dialog
        self._prepare_embedded(dialog)
        self._overlay_meta[dialog] = {
            "fill": bool(fill),
            "on_closed": on_closed,
            "refresh_on_close": bool(refresh_on_close),
            "kind": str(kind or ""),
        }

        def _finished(_result=0, w=dialog):
            self._on_overlay_closed(w)

        def _closed(*_args, w=dialog):
            self._on_overlay_closed(w)

        try:
            dialog.finished.connect(_finished)
        except Exception:
            pass
        closed_sig = getattr(dialog, "closed", None)
        if closed_sig is not None and hasattr(closed_sig, "connect"):
            try:
                closed_sig.connect(_closed)
            except Exception:
                pass

        if self._overlay_stack:
            try:
                self._overlay_stack[-1].hide()
            except Exception:
                pass
        self._overlay_stack.append(dialog)
        self._apply_overlay_host_style()
        self._sync_overlay_geometry()
        host.show()
        host.raise_()
        try:
            if self._floating_progress.isVisible():
                self._floating_progress.raise_()
        except Exception:
            pass
        try:
            dialog.show()
            dialog.raise_()
        except Exception:
            traceback.print_exc()
        if self._toast.isVisible():
            try:
                self._toast.raise_()
            except Exception:
                pass
        QTimer.singleShot(0, lambda w=dialog: self._focus_overlay(w))
        return dialog

    def push_overlay(self, dialog: QWidget, fill: bool = True, on_closed=None,
                     refresh_on_close: bool = False, kind: str = ""):
        """`open_embedded` 的别名，供页面与面板统一调用。"""
        return self.open_embedded(dialog, fill=fill, on_closed=on_closed,
                                  refresh_on_close=refresh_on_close, kind=kind)

    def _refresh_after_overlay(self) -> None:
        if self._overlay_closing_all:
            return
        page = self.current_page()
        if page is not None and hasattr(page, "refresh"):
            try:
                page.refresh()
            except Exception:
                traceback.print_exc()
        self.refresh_meta()

    def _on_overlay_closed(self, widget: QWidget) -> None:
        if widget is None:
            return
        if widget not in self._overlay_stack:
            return
        was_top = self._overlay_stack[-1] is widget
        try:
            self._overlay_stack.remove(widget)
        except ValueError:
            return
        meta = self._overlay_meta.pop(widget, None) or {}
        try:
            widget.hide()
        except Exception:
            pass
        try:
            widget.deleteLater()
        except Exception:
            pass
        self._apply_overlay_host_style()
        if was_top and self._overlay_stack:
            prev = self._overlay_stack[-1]
            try:
                prev.show()
                prev.raise_()
                self._layout_overlays()
            except Exception:
                traceback.print_exc()
            QTimer.singleShot(0, lambda w=prev: self._focus_overlay(w))
        elif was_top:
            if self._overlay_host is not None:
                try:
                    self._overlay_host.hide()
                except Exception:
                    pass
            if meta.get("refresh_on_close"):
                self._refresh_after_overlay()
        callback = meta.get("on_closed")
        if callable(callback):
            try:
                callback()
            except Exception:
                traceback.print_exc()

    def _shutdown_overlays(self) -> None:
        """主窗关闭时安全释放嵌入的查看器/详情/面板（视频播放器、定时器等）。"""
        self._overlay_closing_all = True
        try:
            for widget in list(self._overlay_stack):
                if widget not in self._overlay_stack:
                    continue
                try:
                    widget.close()
                except Exception:
                    pass
            for widget in list(self._overlay_stack):
                try:
                    self._overlay_stack.remove(widget)
                    self._overlay_meta.pop(widget, None)
                    widget.hide()
                    widget.deleteLater()
                except Exception:
                    pass
            self._overlay_stack.clear()
            self._overlay_meta.clear()
            if self._overlay_host is not None:
                self._overlay_host.hide()
        finally:
            self._overlay_closing_all = False

    # -- shared dialogs (embedded in the main window) -------------------------
    def _on_splitter_moved(self, pos: int, index: int) -> None:
        """记录用户拖动分隔条后的右栏比例（窗口缩放时保持该比例）。"""
        if self._applying_split or self._detail_host is None:
            return
        if self._detail_dialog is None or not self._detail_host.isVisible():
            return
        try:
            sizes = self.splitter.sizes()
        except Exception:
            return
        if len(sizes) != 2:
            return
        total = max(1, sizes[0] + sizes[1] + self.splitter.handleWidth())
        right = max(0, int(sizes[1]))
        if right <= 0:
            return
        self._detail_ratio = max(0.25, min(0.80, right / float(total)))
        self._detail_user_resized = True

    def _apply_detail_split(self, right: int | None = None) -> None:
        """按比例/指定宽度设置左页面与右详情的尺寸；右栏隐藏时让左栏铺满。"""
        host = self._detail_host
        splitter = getattr(self, "splitter", None)
        if host is None or splitter is None:
            return
        try:
            total = max(1, splitter.width() - splitter.handleWidth())
            if not host.isVisible():
                self._applying_split = True
                try:
                    splitter.setSizes([max(1, total), 0])
                finally:
                    self._applying_split = False
                return
            if right is None:
                right = int(round(total * self._detail_ratio))
            min_right = max(620, int(host.minimumWidth() or 620))
            min_left = max(340, int(getattr(self.stack, "minimumWidth", lambda: 340)() or 340))
            max_right = max(min_right, total - min_left)
            right = max(min_right, min(int(right), max_right))
            left = max(1, total - right)
            self._applying_split = True
            try:
                splitter.setSizes([left, right])
            finally:
                self._applying_split = False
        except Exception:
            traceback.print_exc()

    def _on_detail_finished(self, *_args) -> None:
        self._finalize_detail()

    def _finalize_detail(self, refresh: bool | None = None) -> None:
        """收尾右栏详情：隐藏宿主、删除控件，并按需刷新列表与角标。"""
        dlg = self._detail_dialog
        if dlg is None:
            return
        do_refresh = self._detail_refresh_on_close if refresh is None else bool(refresh)
        self._detail_dialog = None
        try:
            dlg.finished.disconnect(self._on_detail_finished)
        except Exception:
            pass
        try:
            dlg.hide()
        except Exception:
            pass
        try:
            dlg.setParent(None)
            dlg.deleteLater()
        except Exception:
            pass
        host = self._detail_host
        if host is not None:
            try:
                host.hide()
            except Exception:
                pass
        self._apply_detail_split(0)
        self._detail_refresh_on_close = False
        if do_refresh and not self._detail_swapping and not self._overlay_closing_all:
            self._refresh_after_detail()

    def _refresh_after_detail(self) -> None:
        if self._overlay_closing_all:
            return
        page = self.current_page()
        if page is not None and hasattr(page, "refresh"):
            try:
                page.refresh()
            except Exception:
                traceback.print_exc()
        self.refresh_meta()

    def _embed_detail(self, dlg: QWidget) -> None:
        host = self._detail_host
        layout = self._detail_layout
        if host is None or layout is None:
            raise RuntimeError("右侧详情栏尚未初始化")
        # 先挂到右栏宿主并清掉 QDialog 顶层 flags，再 show，避免任何独立小窗闪现。
        dlg.setParent(host)
        if dlg.isWindow() or int(dlg.windowType()) != 0:
            dlg.setWindowFlags(Qt.Widget)
        try:
            dlg.setModal(False)
            dlg.setWindowModality(Qt.NonModal)
        except Exception:
            pass
        try:
            dlg.setAttribute(Qt.WA_StyledBackground, True)
        except Exception:
            pass
        layout.addWidget(dlg)
        self._detail_dialog = dlg
        self._detail_refresh_on_close = True
        dlg.finished.connect(self._on_detail_finished)
        host.show()
        self._apply_detail_split()
        QTimer.singleShot(0, self._apply_detail_split)
        dlg.show()
        try:
            dlg.raise_()
        except Exception:
            pass
        QTimer.singleShot(0, lambda d=dlg: d.setFocus(Qt.OtherFocusReason))

    def collapse_artist_panel(self) -> None:
        """收起右侧画师详情栏（由详情里的返回/收起按钮或切换页面调用）。"""
        dlg = self._detail_dialog
        if dlg is None:
            if self._detail_host is not None:
                self._detail_host.hide()
            self._apply_detail_split(0)
            return
        try:
            dlg.reject()
        except Exception:
            traceback.print_exc()
        # 正常情况下 reject → finished → _finalize_detail 已同步执行；兜底再收一次。
        if self._detail_dialog is not None:
            self._finalize_detail()

    def _shutdown_detail(self) -> None:
        """主窗退出时释放详情控件（不触发关窗刷新）。"""
        self._detail_refresh_on_close = False
        dlg = self._detail_dialog
        self._detail_dialog = None
        if dlg is not None:
            try:
                dlg.finished.disconnect(self._on_detail_finished)
            except Exception:
                pass
            try:
                dlg.close()
            except Exception:
                pass
            try:
                dlg.deleteLater()
            except Exception:
                pass
        if self._detail_host is not None:
            try:
                self._detail_host.hide()
            except Exception:
                pass

    def open_viewer(self, items, index: int = 0) -> None:
        """在主窗内嵌打开图片查看器：居中面板 + 半透明黑遮罩，支持复制、缩放平移、
        底部鸟瞰图、左右箭头/键盘上下切换；点面板外黑区关闭。"""
        item_list = list(items or [])
        if not item_list:
            self.toast("该作品没有可显示的图片。", "warn")
            return
        try:
            from .widgets.image_viewer import ImageViewerDialog
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self.toast("图片查看器尚未就绪：%s" % exc, "error")
            return
        try:
            host = self.overlay_host()
            dlg = None
            try:
                dlg = ImageViewerDialog(self, item_list, int(index), embedded=True, parent=host)
            except TypeError:
                # 兼容尚未接受 embedded 参数的查看器：构造后由 shell 统一嵌入。
                dlg = ImageViewerDialog(self, item_list, int(index))
                prep = getattr(dlg, "prepare_embedded", None)
                if callable(prep):
                    try:
                        prep(host)
                    except TypeError:
                        prep()
            self.open_embedded(dlg, fill=False, refresh_on_close=False, kind="viewer")
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self.toast("打开图片查看器失败：%s" % exc, "error")

    def show_artist(self, artist_id: str, artist: dict | None = None) -> None:
        """在右侧画师详情分栏打开详情（不遮挡左侧列表），收起/返回后刷新列表与角标。"""
        try:
            from .widgets.artist_dialog import ArtistDetailDialog
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self.toast("画师详情页尚未就绪：%s" % exc, "error")
            return
        try:
            # 连续点击不同画师：先静默关闭旧详情，避免刷新列表/闪烁。
            if self._detail_dialog is not None:
                self._detail_swapping = True
                try:
                    old = self._detail_dialog
                    old.reject()
                except Exception:
                    self._finalize_detail(refresh=False)
                finally:
                    self._detail_swapping = False
            dlg = ArtistDetailDialog(self, artist_id, artist=artist)
            self._embed_detail(dlg)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self.toast("打开画师详情失败：%s" % exc, "error")

    def open_url(self, url: str) -> None:
        if not url:
            return
        if not (str(url).startswith("http://") or str(url).startswith("https://")):
            self.toast("只能打开 http/https 链接。", "warn")
            return
        QDesktopServices.openUrl(QUrl(str(url)))


__all__ = ["MainWindow", "PAGE_SPECS", "PlaceholderPage"]
