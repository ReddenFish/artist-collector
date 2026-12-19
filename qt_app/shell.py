"""主窗口外壳：顶栏（横向导航）、页面栈、异步任务、弹层与全局状态。"""
from __future__ import annotations

import importlib
import traceback
from pathlib import Path

from PyQt5.QtCore import QObject, QSettings, QSize, Qt, QThreadPool, QTimer, QUrl, pyqtSignal, QRunnable
from PyQt5.QtGui import QDesktopServices, QIcon, QKeySequence
from PyQt5.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QMainWindow, QPushButton, QShortcut,
    QStackedWidget, QVBoxLayout, QWidget,
)

from .api import ApiClient, ApiError
from .images import ImageStore
from .theme import C
from .widgets.common import Toast, make_button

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
    def __init__(self, api: ApiClient | None = None, data_dir: str | Path | None = None):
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

        self.setWindowTitle("画师收集器")
        icon_path = Path(__file__).resolve().parent.parent / "app" / "assets" / "artist.ico"
        if icon_path.is_file():
            self.setWindowIcon(QIcon(str(icon_path)))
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
        self.stack = QStackedWidget()
        self.stack.setObjectName("pageStack")
        bl.addWidget(self.stack)
        vbox.addWidget(body, 1)

        # 单窗口覆盖层：详情、图片查看器、分类面板都嵌在主窗内，不再各自弹顶层窗。
        # 放在 body 之后创建、位于 Toast 之前，Toast 仍可通过 raise_() 显示在最上层。
        host = QWidget(root)
        host.setObjectName("overlayHost")
        host.setAttribute(Qt.WA_StyledBackground, True)
        host.setStyleSheet(f"QWidget#overlayHost {{ background: {C['bg']}; }}")
        host.hide()
        self._overlay_host = host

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
        # 顶栏状态/角标（异步，不阻塞首屏）
        QTimer.singleShot(40, self.refresh_meta)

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
        except Exception:
            traceback.print_exc()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._sync_overlay_geometry()
        try:
            self._toast._reposition()
        except Exception:
            pass

    def closeEvent(self, ev):
        self._shutdown_overlays()
        try:
            QSettings("ArtistCollector", "QtApp").setValue("window/geometry", self.saveGeometry())
        except Exception:
            pass
        try:
            self.api.close()
        except Exception:
            pass
        super().closeEvent(ev)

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
                      refresh_on_close: bool = False):
        """在主窗覆盖层中显示一个 QDialog/QWidget，而不是打开新的顶层窗口。

        - fill=True：铺满主窗内容区（画师详情、图片查看器）。
        - fill=False：居中显示（如 DSH 分类面板），保留构造时尺寸并随宿主缩放收窄。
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
        self._sync_overlay_geometry()
        host.show()
        host.raise_()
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
                     refresh_on_close: bool = False):
        """`open_embedded` 的别名，供页面与面板统一调用。"""
        return self.open_embedded(dialog, fill=fill, on_closed=on_closed,
                                  refresh_on_close=refresh_on_close)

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
    def open_viewer(self, items, index: int = 0) -> None:
        """在主窗内嵌打开图片查看器（支持复制、缩放平移、底部鸟瞰图、上下切换）。"""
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
            self.open_embedded(dlg, fill=True, refresh_on_close=False)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self.toast("打开图片查看器失败：%s" % exc, "error")

    def show_artist(self, artist_id: str, artist: dict | None = None) -> None:
        """在主窗内嵌打开画师详情（三栏原生化），关闭后刷新列表与顶栏角标。"""
        try:
            from .widgets.artist_dialog import ArtistDetailDialog
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self.toast("画师详情页尚未就绪：%s" % exc, "error")
            return
        try:
            # 若当前顶层正是另一份详情（例如键盘/脚本连续触发），先正常关闭它，
            # 避免详情嵌套在详情上；查看器叠在详情上时则允许继续压栈。
            if self._overlay_stack:
                top = self._overlay_stack[-1]
                try:
                    if top.objectName() == "artistDetailDialog":
                        top.reject()
                except Exception:
                    pass
            dlg = ArtistDetailDialog(self, artist_id, artist=artist)
            self.open_embedded(dlg, fill=True, refresh_on_close=True)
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
