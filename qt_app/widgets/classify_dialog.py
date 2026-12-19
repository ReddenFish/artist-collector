"""DSH 自动分类控制对话框（Qt 原生）。

仅由用户在「画师档案」页点击入口后打开；打开时只读取 `/api/categories` 与
`/api/classify/status`，不会自动启动任务。用户点击「开始自动分类」才会调用
`POST /api/classify/run`，之后按固定间隔轮询状态直到 `running` 变为 false。
关闭窗口只会停止本地计时器，不取消后台任务；再次打开会从 status 恢复。
"""
from __future__ import annotations

import threading
from string import Template
from typing import Any, Callable, Optional

from PyQt5.QtCore import QObject, Qt, QTimer, pyqtSignal, pyqtSlot
from PyQt5.QtWidgets import (
    QButtonGroup,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..api import ApiError
from ..theme import C, app_font
from .common import make_button, toast as common_toast

class _AsyncRelay(QObject):
    """无 shell 时把后台线程结果安全投递回主线程。"""

    _done = pyqtSignal(object, object)

    def __init__(self, parent, on_ok, on_err):
        super().__init__(parent)
        self._on_ok = on_ok
        self._on_err = on_err
        self._done.connect(self._deliver)

    @pyqtSlot(object, object)
    def _deliver(self, result, exc) -> None:
        try:
            if exc is not None:
                self._on_err(exc)
            else:
                self._on_ok(result)
        finally:
            self.deleteLater()

_STYLE_TMPL = Template("""
QDialog#dshClassifyDialog { background: $bg; }
QFrame#dshCard {
    background: $surface; border: 1px solid $border; border-radius: 12px;
}
QLabel#dshTitle { color: $text; font-size: 18px; font-weight: 700; background: transparent; }
QLabel#dshSubtitle { color: $muted; font-size: 12px; background: transparent; }
QLabel#dshSectionTitle { color: $text2; font-size: 12.5px; font-weight: 600; background: transparent; }
QLabel#dshCountsLabel { color: $text; font-size: 12.5px; font-weight: 600; background: transparent; }
QLabel#dshAvailabilityLabel { color: $muted; font-size: 11.5px; background: transparent; }
QLabel#dshProgressText { color: $text; font-size: 12.5px; font-weight: 600; background: transparent; }
QLabel#dshCurrentText { color: $text2; font-size: 11.5px; background: transparent; }
QLabel#dshMessageText { color: $muted; font-size: 11.5px; background: transparent; }

QLabel#dshStateBadge {
    border-radius: 9px; padding: 3px 10px; font-size: 11px; font-weight: 600;
    background: $surface2; color: $text2; border: 1px solid $border;
}
QLabel#dshStateBadge[state="running"] { background: $accent_soft; color: #9fc4ff; border-color: $accent_line; }
QLabel#dshStateBadge[state="done"] { background: $green_soft; color: #a8efc9; border-color: #2e5444; }
QLabel#dshStateBadge[state="error"] { background: $red_soft; color: #ffc0c0; border-color: #5a3237; }
QLabel#dshStateBadge[state="cancelled"] { background: $gold_soft; color: $gold; border-color: #5b4a28; }

QRadioButton#dshModeUnclassified, QRadioButton#dshModeMissingSubtags {
    color: $text2; font-size: 12.5px; spacing: 8px; padding: 3px 0; background: transparent;
}
QRadioButton::indicator { width: 14px; height: 14px; border-radius: 8px; border: 1px solid #4a5260; background: $surface2; }
QRadioButton::indicator:checked { border: 4px solid $accent; background: $text; width: 8px; height: 8px; }
QRadioButton::indicator:disabled { border-color: $border; background: $bg_soft; }
QRadioButton#dshModeUnclassified:disabled, QRadioButton#dshModeMissingSubtags:disabled { color: $dim; }

QProgressBar#dshProgress {
    background: $surface2; border: 1px solid $border; border-radius: 5px;
    min-height: 9px; max-height: 9px; text-align: center;
}
QProgressBar#dshProgress::chunk { background: $accent; border-radius: 4px; }

QLabel#dshErrorLabel {
    background: $red_soft; color: #ffc0c0; border: 1px solid #5a3237;
    border-radius: 8px; padding: 8px 10px; font-size: 12px;
}
QLabel#dshHintLabel { color: $muted; font-size: 11.5px; background: transparent; }

QPushButton#dshStartBtn {
    background: $accent; color: #ffffff; border: 1px solid $accent;
    border-radius: 9px; padding: 9px 16px; font-weight: 700; font-size: 13px;
}
QPushButton#dshStartBtn:hover { background: $accent_hover; border-color: $accent_hover; }
QPushButton#dshStartBtn:pressed { background: #3f8fe8; }
QPushButton#dshStartBtn:disabled { background: $surface2; color: $dim; border-color: $border_soft; font-weight: 500; }

QPushButton#dshCancelBtn {
    background: $surface2; color: $text; border: 1px solid $border;
    border-radius: 9px; padding: 9px 14px; font-weight: 600; font-size: 12.5px;
}
QPushButton#dshCancelBtn:hover { background: $card_hover; border-color: #3a414b; }
QPushButton#dshCancelBtn:disabled { color: $dim; background: $surface; border-color: $border_soft; }

QPushButton#dshRetryBtn { background: transparent; color: #8cbcff; border: none; padding: 7px 6px; font-size: 12px; font-weight: 500; }
QPushButton#dshRetryBtn:hover { color: #a8d2ff; }
QPushButton#dshRetryBtn:disabled { color: $dim; }

QPushButton#dshCloseBtn {
    background: $surface2; color: $text; border: 1px solid $border;
    border-radius: 8px; padding: 6px 12px; font-weight: 600; font-size: 12px;
}
QPushButton#dshCloseBtn:hover { background: $card_hover; border-color: #3a414b; }
""")


def _qss() -> str:
    return _STYLE_TMPL.substitute(C)


def _to_int(value: Any) -> int:
    try:
        return int(value or 0)
    except Exception:
        return 0


def _error_text(exc: BaseException) -> str:
    msg = str(getattr(exc, "message", "") or "").strip()
    if not msg:
        msg = str(exc or "").strip()
    return msg or "未知错误"


def _plain_label(text: str = "", object_name: str = "", wrap: bool = True) -> QLabel:
    lab = QLabel(str(text or ""))
    if object_name:
        lab.setObjectName(object_name)
    lab.setTextFormat(Qt.PlainText)
    lab.setWordWrap(bool(wrap))
    if wrap:
        lab.setMinimumWidth(0)
        lab.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    else:
        lab.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
    return lab


class ClassifyDialog(QDialog):
    """DSH 自动分类：读取状态 / 启动 / 轮询 / 取消 / 关闭后恢复。"""

    POLL_MS = 1800
    dataChanged = pyqtSignal()

    def __init__(self, shell=None, parent=None, *, api=None, poll_ms: Optional[int] = None):
        super().__init__(parent)
        self.shell = shell
        self.api = api if api is not None else getattr(shell, "api", None)
        self._poll_ms = max(40, int(poll_ms if poll_ms is not None else self.POLL_MS))
        self.setObjectName("dshClassifyDialog")
        self.setWindowTitle("DSH 自动分类")
        self.setModal(True)
        self.setMinimumSize(600, 560)
        self.resize(720, 620)
        self.setStyleSheet(_qss())

        self._closed = False
        self._context_loaded = False
        self._context_loading = False
        self._context_inflight = False
        self._start_inflight = False
        self._cancel_inflight = False
        self._poll_inflight = False

        self._categories: dict = {}
        self._snap: dict = {}
        self._state = ""  # "" | idle | running | done | error | cancelled
        self._pending_mode = "unclassified"
        self._unavailable = False
        self._unavailable_message = ""
        self._context_error = ""
        self._poll_error = ""
        self._action_error = ""
        self._conflict_error = ""
        self._notified_runs: set[str] = set()

        self._poll_timer = QTimer(self)
        self._poll_timer.setSingleShot(True)
        self._poll_timer.setInterval(self._poll_ms)
        self._poll_timer.timeout.connect(self._poll_tick)

        self._build_ui()
        self._render_status()
        self._update_controls()
        # 只读加载：分类统计 + 当前 DSH 状态；绝不在这里启动任务。
        self._load_context()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)

        top = QHBoxLayout()
        top.setSpacing(10)
        title_wrap = QVBoxLayout()
        title_wrap.setSpacing(3)
        title = _plain_label("DSH 自动分类", "dshTitle", wrap=False)
        title_wrap.addWidget(title)
        sub = _plain_label(
            "用 DSH 读取作品封面，为未分类画师写入主分类，或只补齐「画师」的二级分类。",
            "dshSubtitle", wrap=True,
        )
        title_wrap.addWidget(sub)
        top.addLayout(title_wrap, 1)
        self._availability_label = _plain_label("DSH 服务：检测中…", "dshAvailabilityLabel", wrap=False)
        top.addWidget(self._availability_label, 0, Qt.AlignTop)
        self._close_btn = make_button("关闭", "", "dshCloseBtn", "关闭窗口（后台任务不会被取消）")
        self._close_btn.setAccessibleName("关闭 DSH 自动分类窗口")
        self._close_btn.clicked.connect(self.reject)
        top.addWidget(self._close_btn, 0, Qt.AlignTop)
        root.addLayout(top)

        card = QFrame(self)
        card.setObjectName("dshCard")
        cv = QVBoxLayout(card)
        cv.setContentsMargins(16, 14, 16, 14)
        cv.setSpacing(10)

        count_row = QHBoxLayout()
        count_row.setSpacing(8)
        self._counts_label = _plain_label("正在读取分类统计…", "dshCountsLabel", wrap=True)
        count_row.addWidget(self._counts_label, 1)
        self._state_badge = _plain_label("读取中…", "dshStateBadge", wrap=False)
        self._state_badge.setAlignment(Qt.AlignCenter)
        self._state_badge.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        count_row.addWidget(self._state_badge, 0, Qt.AlignTop)
        cv.addLayout(count_row)

        self._mode_group = QButtonGroup(self)
        self._mode_group.setExclusive(True)
        self._radio_unclassified = QRadioButton()
        self._radio_unclassified.setObjectName("dshModeUnclassified")
        self._radio_unclassified.setAccessibleName("自动分类未分类画师")
        self._radio_missing = QRadioButton()
        self._radio_missing.setObjectName("dshModeMissingSubtags")
        self._radio_missing.setAccessibleName("仅补齐二级分类")
        self._mode_group.addButton(self._radio_unclassified)
        self._mode_group.addButton(self._radio_missing)
        self._radio_unclassified.setChecked(True)
        self._radio_unclassified.toggled.connect(lambda on: self._on_mode_toggled("unclassified", on))
        self._radio_missing.toggled.connect(lambda on: self._on_mode_toggled("missing_subtags", on))
        cv.addWidget(self._radio_unclassified)
        cv.addWidget(self._radio_missing)

        self._progress = QProgressBar(self)
        self._progress.setObjectName("dshProgress")
        self._progress.setTextVisible(False)
        self._progress.setRange(0, 1)
        self._progress.setValue(0)
        self._progress.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        cv.addWidget(self._progress)

        self._progress_text = _plain_label("尚未运行 DSH 自动分类。", "dshProgressText", wrap=True)
        cv.addWidget(self._progress_text)
        self._current_text = _plain_label("", "dshCurrentText", wrap=True)
        self._current_text.setVisible(False)
        cv.addWidget(self._current_text)
        self._message_text = _plain_label("", "dshMessageText", wrap=True)
        self._message_text.setVisible(False)
        cv.addWidget(self._message_text)
        root.addWidget(card)

        self._error_label = _plain_label("", "dshErrorLabel", wrap=True)
        self._error_label.setVisible(False)
        self._error_label.setAccessibleName("自动分类错误提示")
        root.addWidget(self._error_label)

        hint = _plain_label(
            "提示：任务在本机后台运行，关闭窗口不会中断；重新打开后会恢复进度。"
            "开始前请先保存详情页里未提交的分类编辑。自动分类只更新档案分类字段，不改动 Eagle。",
            "dshHintLabel", wrap=True,
        )
        root.addWidget(hint)
        root.addStretch(1)

        bottom = QHBoxLayout()
        bottom.setSpacing(8)
        self._retry_btn = make_button("刷新状态", "", "dshRetryBtn", "重新读取分类统计与 DSH 状态；出错后也可点此重试")
        self._retry_btn.setAccessibleName("刷新状态或重试")
        self._retry_btn.clicked.connect(self._on_retry)
        bottom.addWidget(self._retry_btn)
        bottom.addStretch(1)
        self._cancel_btn = make_button("停止任务", "", "dshCancelBtn", "请求停止正在运行的 DSH 任务")
        self._cancel_btn.setAccessibleName("停止 DSH 自动分类任务")
        self._cancel_btn.clicked.connect(self._on_cancel)
        self._cancel_btn.setVisible(False)
        bottom.addWidget(self._cancel_btn)
        self._start_btn = make_button("开始自动分类", "primary", "dshStartBtn", "启动 DSH 自动分类（仅在点击后运行）")
        self._start_btn.setAccessibleName("开始 DSH 自动分类")
        self._start_btn.clicked.connect(self._on_start)
        bottom.addWidget(self._start_btn)
        root.addLayout(bottom)

    # ------------------------------------------------------------------ helpers
    def _alive(self) -> bool:
        return not self._closed

    def _notify(self, text: str, kind: str = "info", msec: int = 3600) -> None:
        text = str(text or "").strip()
        if not text:
            return
        try:
            if self.shell is not None and hasattr(self.shell, "toast") and callable(self.shell.toast):
                self.shell.toast(text, kind, msec)
                return
        except Exception:
            pass
        try:
            common_toast(self, text, kind, msec)
        except Exception:
            pass

    def _async(self, work: Callable[[], Any], on_ok: Callable[[Any], None],
               on_err: Callable[[BaseException], None]) -> bool:
        if self._closed:
            return False
        try:
            if self.shell is not None and hasattr(self.shell, "run_async") and callable(self.shell.run_async):
                self.shell.run_async(work, on_ok, on_err, owner=self)
                return True
        except Exception:
            pass
        try:
            relay = _AsyncRelay(self, on_ok, on_err)

            def runner():
                try:
                    result = work()
                except BaseException as exc:  # noqa: BLE001
                    relay._done.emit(None, exc)
                    return
                relay._done.emit(result, None)

            threading.Thread(target=runner, daemon=True).start()
            return True
        except Exception:
            return False

    @staticmethod
    def _run_key(snap: dict, state: str) -> str:
        # 首次加载前没有旧快照：不能把空快照拼成 "|||" 之类的非空键，
        # 否则重开对话框读到已完成任务时会被误判为“旧任务→新终态”。
        if not isinstance(snap, dict) or not snap:
            return ""
        run_id = str(snap.get("run_id") or "").strip()
        started = str(snap.get("started_at") or "").strip()
        if run_id or started:
            return run_id + "|" + started
        return "|".join([
            state, str(snap.get("finished_at") or ""), str(snap.get("total") or ""),
            str(snap.get("processed") or ""),
        ])

    def _mode_counts(self) -> tuple[int, int]:
        cat = self._categories if isinstance(self._categories, dict) else {}
        return _to_int(cat.get("unclassified")), _to_int(cat.get("missing_subtags"))

    def _selected_mode(self) -> str:
        return "missing_subtags" if self._radio_missing.isChecked() else "unclassified"

    def _selected_pending(self) -> int:
        unclassified, missing = self._mode_counts()
        return missing if self._selected_mode() == "missing_subtags" else unclassified

    def _error_message(self) -> str:
        if self._conflict_error:
            return self._conflict_error
        if self._action_error:
            return self._action_error
        if self._poll_error:
            return self._poll_error
        if self._context_error:
            return self._context_error
        if self._unavailable_message:
            return self._unavailable_message
        if self._state == "error" and isinstance(self._snap, dict):
            raw = str(self._snap.get("error") or self._snap.get("message") or "").strip()
            return ("DSH 自动分类失败：" + raw) if raw else "DSH 自动分类失败，请稍后重试。"
        return ""

    def _error_label_text(self) -> str:
        return self._error_message()

    def _state_for_badge(self) -> str:
        if self._state == "running":
            return "running"
        if self._state in ("done", "error", "cancelled"):
            return self._state
        return "idle"

    def _badge_text(self) -> str:
        if self._state == "running":
            return "● 运行中"
        if self._state == "done":
            return "已完成"
        if self._state == "error":
            return "失败"
        if self._state == "cancelled":
            return "已停止"
        if self._state == "idle":
            return "待运行"
        if self._context_loading and not self._context_loaded:
            return "读取中…"
        return "状态未知"

    # ------------------------------------------------------------------ rendering
    def _render_status(self) -> None:
        if not hasattr(self, "_progress"):
            return
        if self._context_loading and not self._context_loaded and not self._snap:
            if not self._error_message():
                # 初次加载时才显示“正在读取”；出错时保留下方的错误提示与按钮。
                pass
        # ---- 分类统计 ----
        if isinstance(self._categories, dict) and self._categories:
            cat = self._categories
            unclassified, missing = self._mode_counts()
            counts_text = "待分类：未分类 %d 位 · 待补二级分类 %d 位 · 已分类 %d / %d 位" % (
                unclassified, missing, _to_int(cat.get("classified")), _to_int(cat.get("total_artists")),
            )
            self._counts_label.setText(counts_text)
            self._radio_unclassified.setText(
                "自动分类未分类画师（主分类为「未分类」） · %d 位" % unclassified
            )
            self._radio_missing.setText(
                "只补齐二级分类（主分类为「画师」且尚无二级分类） · %d 位" % missing
            )
        elif self._context_loading:
            self._counts_label.setText("正在读取分类统计…")
            self._radio_unclassified.setText("自动分类未分类画师（主分类为「未分类」）")
            self._radio_missing.setText("只补齐二级分类（主分类为「画师」且尚无二级分类）")
        else:
            self._counts_label.setText("分类统计暂时无法读取，请点击「重试」。")
            self._radio_unclassified.setText("自动分类未分类画师（主分类为「未分类」）")
            self._radio_missing.setText("只补齐二级分类（主分类为「画师」且尚无二级分类）")

        # ---- DSH 可用性 ----
        if self._unavailable or self._unavailable_message:
            self._availability_label.setText("DSH 服务：不可用")
        elif self._context_loaded and not self._context_error:
            self._availability_label.setText("DSH 服务：可用")
        elif self._context_loading:
            self._availability_label.setText("DSH 服务：检测中…")
        else:
            self._availability_label.setText("DSH 服务：状态未知")

        # ---- 状态徽标 ----
        state = self._state
        badge_state = self._state_for_badge()
        self._state_badge.setText(self._badge_text())
        self._state_badge.setProperty("state", badge_state)
        try:
            self._state_badge.style().unpolish(self._state_badge)
            self._state_badge.style().polish(self._state_badge)
        except Exception:
            pass

        # ---- 进度与文案 ----
        snap = self._snap if isinstance(self._snap, dict) else {}
        total = max(0, _to_int(snap.get("total")))
        processed = max(0, _to_int(snap.get("processed")))
        failed = max(0, _to_int(snap.get("failed")))
        skipped = max(0, _to_int(snap.get("skipped")))
        cancelled_req = bool(snap.get("cancel_requested"))

        if state == "running":
            self._progress.setRange(0, max(1, total))
            self._progress.setValue(max(0, min(processed, total)))
            extra = ("，跳过 %d" % skipped) if skipped else ""
            prefix = "正在停止，等待 DSH 处理完当前画师…" if cancelled_req else "正在分类"
            self._progress_text.setText(
                "%s：已处理 %d / %d，失败 %d%s" % (prefix, processed, total, failed, extra)
            )
            current_raw = snap.get("current")
            current_text = ""
            if isinstance(current_raw, dict):
                nm = str(current_raw.get("name") or "").strip()
                aid = str(current_raw.get("artist_id") or "").strip()
                idx = _to_int(current_raw.get("index"))
                bits = [x for x in (nm, ("（%s）" % aid) if aid else "") if x]
                if bits:
                    label = "".join(bits)
                    if idx:
                        current_text = "当前第 %d 位：%s" % (idx, label)
                    else:
                        current_text = "当前：%s" % label
            elif isinstance(current_raw, str) and current_raw.strip():
                current_text = "当前：" + current_raw.strip()
            if not current_text and not cancelled_req:
                current_text = "等待 DSH 返回下一位画师…"
            self._current_text.setText(current_text)
            self._current_text.setVisible(bool(current_text))
        elif state == "done":
            self._progress.setRange(0, max(1, total))
            self._progress.setValue(max(1, total) if total else 0)
            extra = ("，跳过 %d" % skipped) if skipped else ""
            self._progress_text.setText(
                "分类完成：已处理 %d / %d，失败 %d%s" % (processed, total, failed, extra)
            )
            self._current_text.setVisible(False)
        elif state == "cancelled":
            self._progress.setRange(0, max(1, total))
            self._progress.setValue(max(0, min(processed, total)))
            self._progress_text.setText(
                "任务已停止：已处理 %d / %d，失败 %d" % (processed, total, failed)
            )
            self._current_text.setVisible(False)
        elif state == "error":
            self._progress.setRange(0, max(1, total))
            self._progress.setValue(max(0, min(processed, total)))
            self._progress_text.setText(
                "任务失败：已处理 %d / %d，失败 %d" % (processed, total, failed)
            )
            self._current_text.setVisible(False)
        elif self._start_inflight:
            self._progress.setRange(0, 1)
            self._progress.setValue(0)
            self._progress_text.setText("正在启动 DSH 自动分类…")
            self._current_text.setVisible(False)
        elif state == "idle" and snap:
            self._progress.setRange(0, 1)
            self._progress.setValue(0)
            self._progress_text.setText("尚未运行 DSH 自动分类。")
            self._current_text.setVisible(False)
        elif self._context_loading and not self._context_loaded:
            self._progress.setRange(0, 1)
            self._progress.setValue(0)
            self._progress_text.setText("正在读取 DSH 状态…")
            self._current_text.setVisible(False)
        else:
            self._progress.setRange(0, 1)
            self._progress.setValue(0)
            if not self._error_message():
                self._progress_text.setText("尚未运行 DSH 自动分类。")
            elif self._context_loaded:
                self._progress_text.setText("自动分类暂未启动。")
            self._current_text.setVisible(False)

        msg = str(snap.get("message") or "").strip()
        # 终态 error 时 msg 与 error 可能同时存在；优先展示错误字段（消息中已有“失败”时也保留）。
        if state == "error":
            detail = str(snap.get("error") or "").strip()
            if detail:
                msg = detail
        self._message_text.setText(msg)
        self._message_text.setVisible(bool(msg))

        # ---- 错误提示 ----
        err = self._error_label_text()
        self._error_label.setText(err)
        self._error_label.setVisible(bool(err))

        # ---- 按钮文案 ----
        if self._start_inflight:
            self._start_btn.setText("正在启动任务…")
        elif self._context_loading and not self._context_loaded:
            self._start_btn.setText("正在读取待分类数量…")
        elif state == "running":
            self._start_btn.setText("任务运行中…")
        else:
            pending = self._selected_pending()
            if self._context_loaded and pending > 0:
                self._start_btn.setText("开始自动分类（%d 位）" % pending)
            else:
                self._start_btn.setText("开始自动分类")

        if self._cancel_inflight:
            self._cancel_btn.setText("正在取消…")
        elif cancelled_req and state == "running":
            self._cancel_btn.setText("正在停止…")
        else:
            self._cancel_btn.setText("停止任务")

        if self._error_message():
            self._retry_btn.setText("重试")
        else:
            self._retry_btn.setText("刷新状态")

    def _update_controls(self) -> None:
        if not hasattr(self, "_start_btn"):
            return
        alive = self._alive()
        running = self._state == "running"
        blocked = running or self._start_inflight or self._cancel_inflight
        has_counts = self._context_loaded and isinstance(self._categories, dict) and bool(self._categories)
        can_start = bool(
            alive and has_counts and not blocked and not self._context_loading
            and not self._unavailable and not self._unavailable_message
            and not self._poll_error and not self._context_error
            and self._selected_pending() > 0
        )
        self._start_btn.setEnabled(can_start)
        self._start_btn.setVisible(True)

        can_pick = bool(alive and has_counts and not blocked and not self._context_loading)
        unclassified, missing = self._mode_counts()
        self._radio_unclassified.setEnabled(can_pick)
        self._radio_missing.setEnabled(bool(can_pick and missing > 0))
        if not can_pick and self._radio_missing.isChecked() and missing <= 0:
            # 不能选中数量为 0 的模式；恢复默认未分类（不触发启动）。
            self._radio_unclassified.blockSignals(True)
            self._radio_unclassified.setChecked(True)
            self._radio_unclassified.blockSignals(False)

        visible_cancel = bool(alive and (running or self._cancel_inflight))
        self._cancel_btn.setVisible(visible_cancel)
        self._cancel_btn.setEnabled(bool(alive and running and not self._cancel_inflight))
        self._retry_btn.setEnabled(bool(alive and not self._poll_inflight and not self._context_inflight))

    def _on_mode_toggled(self, mode: str, checked: bool) -> None:
        if not checked or self._closed:
            return
        if self._pending_mode != mode:
            self._pending_mode = mode
            # 切换待处理范围后，旧的启动错误不再适用。
            if self._action_error:
                self._action_error = ""
            self._render_status()
            self._update_controls()

    # ------------------------------------------------------------------ context load
    def _load_context(self) -> None:
        if self._closed or self._context_inflight or self.api is None:
            return
        self._context_inflight = True
        self._context_loading = True
        self._render_status()
        self._update_controls()

        def work():
            out: dict[str, Any] = {}
            try:
                out["categories"] = self.api.categories()
            except BaseException as exc:  # noqa: BLE001
                out["categories_error"] = exc
            try:
                out["status"] = self.api.classify_status()
            except BaseException as exc:  # noqa: BLE001
                out["status_error"] = exc
            return out

        def ok(out):
            if not self._alive():
                return
            self._context_inflight = False
            self._context_loading = False
            out = out if isinstance(out, dict) else {}
            cat = out.get("categories")
            cat_err = out.get("categories_error")
            status = out.get("status")
            status_err = out.get("status_error")

            self._context_error = ""
            self._unavailable = False
            self._unavailable_message = ""

            if isinstance(cat, dict) and isinstance(cat.get("groups"), list):
                self._categories = cat
                self._context_loaded = True
            else:
                self._categories = {}
                self._context_loaded = False
                msg = _error_text(cat_err) if cat_err is not None else "服务返回了无法识别的分类数据。"
                self._context_error = "读取分类统计失败：" + msg

            if status_err is not None:
                msg = _error_text(status_err)
                status_code = _to_int(getattr(status_err, "status", 0))
                code = str(getattr(status_err, "code", "") or "")
                if status_code in (404, 405, 501) or code in ("not_found", "method_not_allowed"):
                    self._unavailable = True
                    self._unavailable_message = "DSH 自动分类接口不可用：" + msg
                elif status_code == 503 or code == "dsh_unavailable":
                    self._unavailable = True
                    self._unavailable_message = msg if msg.startswith("DSH 自动分类暂不可用") else (
                        "DSH 自动分类暂不可用：" + msg
                    )
                else:
                    self._context_error = (self._context_error + "\n" if self._context_error else "") + (
                        "读取 DSH 状态失败：" + msg
                    )
                self._render_status()
                self._update_controls()
                return

            if isinstance(status, dict):
                self._apply_snapshot(status, source="context")
            else:
                self._context_error = (self._context_error + "\n" if self._context_error else "") + (
                    "DSH 状态返回了无法识别的内容。"
                )
                self._render_status()
                self._update_controls()

        def err(exc):
            if not self._alive():
                return
            self._context_inflight = False
            self._context_loading = False
            self._context_error = "读取分类统计与 DSH 状态失败：" + _error_text(exc)
            self._render_status()
            self._update_controls()

        self._async(work, ok, err)

    # ------------------------------------------------------------------ snapshot
    def _apply_snapshot(self, snap: Any, source: str = "poll") -> None:
        if not self._alive():
            return
        snap = snap if isinstance(snap, dict) else {}
        state = str(snap.get("state") or "").strip().lower()
        running = bool(snap.get("running")) or state == "running"
        if running:
            if state not in ("running", "starting"):
                state = "running"
        elif not state:
            state = "idle"

        prev_state = self._state
        prev_run_key = self._run_key(self._snap, prev_state) if isinstance(self._snap, dict) else ""
        self._snap = snap
        self._state = state
        self._poll_inflight = False
        # 新的权威快照（打开/重试加载、启动被接受、停止成功）到达后，之前
        # 轮询失败留下的错误已过期；否则重试到终态时仍显示旧“查询失败”。
        if source in ("start", "context", "cancel"):
            self._poll_error = ""

        if running:
            # 新快照仍在运行：清掉旧的轮询错误，继续轮询。
            self._poll_error = ""
            if source in ("start", "context"):
                self._poll_error = ""
            self._schedule_poll()
        else:
            self._poll_timer.stop()
            # 终态时清掉启动期间的错误，改为按快照显示。
            if state in ("done", "error", "cancelled"):
                self._action_error = ""
                if source in ("poll", "start", "cancel"):
                    self._conflict_error = ""

        self._render_status()
        self._update_controls()

        self._after_snapshot(snap, state, running, source, prev_state, prev_run_key)

    def _after_snapshot(self, snap: dict, state: str, running: bool, source: str,
                        prev_state: str, prev_run_key: str) -> None:
        if running:
            return
        if state not in ("done", "error", "cancelled"):
            return
        # 首次打开时读到的“上次任务”只展示，不弹 toast、不重复刷新。
        initial_read = source == "context" and not prev_run_key and not self._snap_was_terminal_notified()
        if initial_read:
            return
        if prev_state == "running" and source == "context":
            # 如打开时状态正好结束（极少见），也应更新一次页面。
            pass
        key = self._run_key(snap, state)
        if key in self._notified_runs:
            self._emit_changed_once(key)
            return
        self._notified_runs.add(key)
        processed = max(0, _to_int(snap.get("processed")))
        total = max(0, _to_int(snap.get("total")))
        failed = max(0, _to_int(snap.get("failed")))
        skipped = max(0, _to_int(snap.get("skipped")))
        if state == "done":
            text = "DSH 自动分类完成：已处理 %d / %d" % (processed, total)
            if failed:
                text += "，失败 %d（可在档案中手动修正）" % failed
            if skipped:
                text += "，跳过 %d" % skipped
            self._notify(text + "。", "success" if failed == 0 else "warn", 5200)
        elif state == "cancelled":
            self._notify("已停止 DSH 自动分类任务（已处理 %d / %d）。" % (processed, total), "info", 3600)
        elif state == "error":
            detail = str(snap.get("error") or snap.get("message") or "").strip()
            self._notify("DSH 自动分类失败：" + (detail or "未知错误"), "error", 5600)
        self._emit_changed_once(key)
        self._notify_changed = True
        # 完成后重新读取统计（延迟到本轮回调结束之后，避免界面重入）。
        QTimer.singleShot(0, self._reload_context_if_alive)

    def _snap_was_terminal_notified(self) -> bool:
        # 当前 _snap 已在调用前设置；仅用于判断这是否只是“打开对话框时读取到的旧终态”。
        return False

    def _emit_changed_once(self, key: str) -> None:
        emitted = getattr(self, "_emitted_keys", None)
        if emitted is None:
            emitted = set()
            self._emitted_keys = emitted
        if key in emitted:
            return
        emitted.add(key)
        try:
            self.dataChanged.emit()
        except Exception:
            pass

    def _reload_context_if_alive(self) -> None:
        if self._alive() and not self._context_inflight:
            self._load_context()

    # ------------------------------------------------------------------ polling
    def _schedule_poll(self) -> None:
        if self._closed:
            return
        self._poll_timer.start(self._poll_ms)

    def _poll_tick(self) -> None:
        if self._closed or self._poll_inflight or self._start_inflight or self._cancel_inflight:
            return
        if self._context_inflight:
            return
        self._poll_inflight = True
        try:
            self._retry_btn.setEnabled(False)
        except Exception:
            pass

        def work():
            return self.api.classify_status()

        def ok(res):
            if not self._alive():
                return
            self._poll_inflight = False
            self._poll_error = ""
            self._apply_snapshot(res, source="poll")

        def err(exc):
            if not self._alive():
                return
            self._poll_inflight = False
            self._poll_timer.stop()
            msg = _error_text(exc)
            code = str(getattr(exc, "code", "") or "")
            status = _to_int(getattr(exc, "status", 0))
            if status == 503 or code == "dsh_unavailable":
                self._unavailable = True
                self._unavailable_message = msg if msg.startswith("DSH 自动分类暂不可用") else (
                    "DSH 自动分类暂不可用：" + msg
                )
                self._poll_error = "查询 DSH 状态失败：" + msg
            else:
                self._poll_error = "查询 DSH 状态失败：" + msg
            self._render_status()
            self._update_controls()

        self._async(work, ok, err)

    # ------------------------------------------------------------------ user actions
    def _on_start(self) -> None:
        if self._closed or self._start_inflight or self._cancel_inflight or self._poll_inflight:
            return
        if self._start_btn.isEnabled() is False:
            return
        if self._state == "running":
            return
        mode = self._selected_mode()
        pending = self._selected_pending()
        if pending <= 0:
            return
        self._start_inflight = True
        self._action_error = ""
        self._conflict_error = ""
        self._poll_error = ""
        self._context_error = ""
        if not self._snap:
            self._snap = {}
        self._render_status()
        self._update_controls()

        def work():
            # 默认 unclassified；只补二级分类时显式传 mode。不传 ids/limit，按全量处理。
            return self.api.classify_run(mode)

        def ok(res):
            if not self._alive():
                return
            self._start_inflight = False
            self._apply_snapshot(res, source="start")

        def err(exc):
            if not self._alive():
                return
            self._start_inflight = False
            msg = _error_text(exc)
            status = _to_int(getattr(exc, "status", 0))
            code = str(getattr(exc, "code", "") or "")
            payload = getattr(exc, "payload", None)
            payload = payload if isinstance(payload, dict) else {}
            if status == 409 or code == "classify_conflict" or payload.get("conflict"):
                text = msg if "已有" in msg or "正在进行" in msg else "已有任务正在进行中：" + msg
                self._conflict_error = text
                self._notify(text, "error", 4600)
                # 409 的响应体里附带当前运行快照；直接接管轮询，避免重复启动。
                if payload.get("running") is True or payload.get("state"):
                    self._apply_snapshot(payload, source="context")
                    if not self._conflict_error:
                        self._conflict_error = text
                    self._render_status()
                    self._update_controls()
                else:
                    self._load_context()
                return
            self._action_error = "启动自动分类失败：" + msg
            self._notify("DSH 自动分类启动失败：" + msg, "error", 5200)
            self._render_status()
            self._update_controls()

        self._async(work, ok, err)

    def _on_cancel(self) -> None:
        if self._closed or self._cancel_inflight or self._start_inflight:
            return
        if self._state != "running":
            return
        self._cancel_inflight = True
        self._action_error = ""
        self._render_status()
        self._update_controls()

        def work():
            return self.api.classify_cancel()

        def ok(res):
            if not self._alive():
                return
            self._cancel_inflight = False
            self._apply_snapshot(res, source="cancel")

        def err(exc):
            if not self._alive():
                return
            self._cancel_inflight = False
            msg = _error_text(exc)
            self._action_error = "停止任务失败：" + msg
            self._notify("停止任务失败：" + msg, "error", 4800)
            self._render_status()
            self._update_controls()
            # 取消请求失败后仍应继续跟踪原任务状态。
            if self._state == "running":
                self._schedule_poll()

        self._async(work, ok, err)

    def _on_retry(self) -> None:
        if self._closed:
            return
        if self._start_inflight or self._cancel_inflight or self._poll_inflight or self._context_inflight:
            return
        if self._state == "running":
            self._load_context()
            return
        if self._action_error or (self._context_loaded and not self._unavailable and not self._poll_error):
            # 启动失败后的重试：再次发起同一个用户已选择的模式。
            if self._start_btn.isEnabled():
                self._on_start()
            else:
                self._load_context()
            return
        self._load_context()

    # ------------------------------------------------------------------ window lifecycle
    def _shutdown(self) -> None:
        self._closed = True
        try:
            self._poll_timer.stop()
        except Exception:
            pass

    def keyPressEvent(self, ev) -> None:
        if ev.key() == Qt.Key_Escape:
            ev.accept()
            self.reject()
            return
        super().keyPressEvent(ev)

    def closeEvent(self, ev) -> None:
        self._shutdown()
        super().closeEvent(ev)

    def reject(self) -> None:
        self._shutdown()
        super().reject()

    def done(self, r: int) -> None:
        self._shutdown()
        super().done(r)


__all__ = ["ClassifyDialog"]
