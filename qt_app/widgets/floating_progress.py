# -*- coding: utf-8 -*-
"""全局悬浮进度条（Round 31）。

主窗口底部的轻量圆角胶囊，不占布局高度、不进入页面栈：
- 同时显示多个任务（关注预览刷新来自 ProgressHub，抓取/Eagle 来自 /api/crawler/status）；
- 支持为单个任务提供「取消」按钮（通过 cancelRequested(str key) 交回 Shell 处理）；
- 任务完成后由 Shell 保留短暂结果条目，随后自动隐藏；空闲时整个控件隐藏。
"""
from __future__ import annotations

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton, QSizePolicy,
    QVBoxLayout, QWidget,
)

from ..theme import C

MAX_WIDTH = 560
DETAIL_MAX_WIDTH = 412


class _ProgressRow(QFrame):
    """单行任务：状态点 + 标题/计数 + 详情 + 细进度条 + 取消按钮。"""

    cancelRequested = pyqtSignal(str)

    def __init__(self, key: str, parent=None):
        super().__init__(parent)
        self.key = str(key)
        self._detail_full = ""
        self.setObjectName("floatingProgressRow")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(
            "QFrame#floatingProgressRow { background: transparent; border: none;"
            " border-bottom: 1px solid #2c323c; }"
        )
        self._build()

    def _build(self) -> None:
        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 7, 2, 8)
        lay.setSpacing(9)

        self.dot = QLabel("●")
        self.dot.setObjectName("floatingProgressDot")
        self.dot.setFixedWidth(12)
        self.dot.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self.dot.setStyleSheet(
            "background: transparent; border: none; color: %s; font-size: 11px;"
            " padding-top: 2px;" % C["accent"]
        )
        lay.addWidget(self.dot, 0, Qt.AlignTop)

        body = QVBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(3)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(8)
        self.title = QLabel("")
        self.title.setObjectName("floatingProgressLabel")
        self.title.setStyleSheet(
            "background: transparent; border: none; color: %s; font-size: 12px;"
            " font-weight: 600;" % C["text"]
        )
        self.count = QLabel("")
        self.count.setObjectName("floatingProgressCount")
        self.count.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.count.setStyleSheet(
            "background: transparent; border: none; color: %s; font-size: 11px;"
            " font-weight: 500;" % C["text2"]
        )
        top.addWidget(self.title)
        top.addStretch(1)
        top.addWidget(self.count)
        body.addLayout(top)

        self.detail = QLabel("")
        self.detail.setObjectName("floatingProgressDetail")
        self.detail.setTextFormat(Qt.PlainText)
        self.detail.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.detail.setMinimumWidth(0)
        self.detail.setStyleSheet(
            "background: transparent; border: none; color: %s; font-size: 11px;" % C["muted"]
        )
        body.addWidget(self.detail)

        self.bar = QProgressBar()
        self.bar.setObjectName("floatingProgressBar")
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(5)
        self.bar.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        body.addWidget(self.bar)
        lay.addLayout(body, 1)

        self.cancel_btn = QPushButton("取消")
        self.cancel_btn.setObjectName("floatingProgressCancel")
        self.cancel_btn.setCursor(Qt.PointingHandCursor)
        self.cancel_btn.setFocusPolicy(Qt.NoFocus)
        self.cancel_btn.setFixedHeight(28)
        self.cancel_btn.setMinimumWidth(54)
        self.cancel_btn.setStyleSheet(
            "QPushButton#floatingProgressCancel { background: #262b34; color: %s;"
            " border: 1px solid #3b4452; border-radius: 7px; padding: 3px 11px;"
            " font-size: 11px; }"
            "QPushButton#floatingProgressCancel:hover { background: #303744;"
            " border-color: #4d5869; color: %s; }"
            "QPushButton#floatingProgressCancel:pressed { background: #1d222a; }" % (C["text2"], C["text"])
        )
        self.cancel_btn.clicked.connect(lambda: self.cancelRequested.emit(self.key))
        lay.addWidget(self.cancel_btn, 0, Qt.AlignVCenter)

    def set_detail(self, text: str) -> None:
        self._detail_full = str(text or "")
        self._apply_elide()

    def _apply_elide(self) -> None:
        if not self._detail_full:
            self.detail.setText("")
            return
        fm = self.detail.fontMetrics()
        self.detail.setText(fm.elidedText(self._detail_full, Qt.ElideRight, DETAIL_MAX_WIDTH))

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._apply_elide()

    def update_item(self, item: dict) -> None:
        running = str(item.get("state") or "running") != "finished"
        ok = bool(item.get("ok", True))
        total = max(0, int(item.get("total") or 0))
        done = max(0, int(item.get("done") or 0))
        if total > 0:
            done = min(done, total)
        label = str(item.get("label") or "任务")
        if running:
            title = label
            count = ("%d/%d" % (done, total)) if total > 0 else "进行中"
            dot_color = C["accent"]
            bar_chunk = C["accent"]
            count_color = C["text2"]
            detail = str(item.get("detail") or "")
        else:
            title = label + (" · 完成" if ok else " · 未完成")
            count = "完成" if ok else "失败"
            dot_color = C["green"] if ok else C["red"]
            bar_chunk = C["green"] if ok else C["red"]
            count_color = C["green"] if ok else C["red"]
            detail = str(item.get("summary") or item.get("detail") or ("任务完成" if ok else "任务未完成"))
        self.title.setText(title)
        self.title.setToolTip(str(item.get("detail") or item.get("summary") or label))
        self.count.setText(count)
        self.count.setStyleSheet(
            "background: transparent; border: none; color: %s; font-size: 11px;"
            " font-weight: 500;" % count_color
        )
        self.dot.setStyleSheet(
            "background: transparent; border: none; color: %s; font-size: 11px;"
            " padding-top: 2px;" % dot_color
        )
        self.set_detail(detail)
        self.bar.setStyleSheet(
            "QProgressBar#floatingProgressBar { background: #2a303a; border: none;"
            " border-radius: 2px; height: 5px; max-height: 5px; }"
            "QProgressBar#floatingProgressBar::chunk { background: %s; border-radius: 2px; }"
            % bar_chunk
        )
        if running and total <= 0:
            self.bar.setRange(0, 0)  # 不确定进度：显示忙碌动画
        elif running:
            self.bar.setRange(0, total)
            self.bar.setValue(done)
        else:
            self.bar.setRange(0, 100)
            self.bar.setValue(100)
        cancellable = bool(running and item.get("cancellable"))
        self.cancel_btn.setVisible(cancellable)
        self.cancel_btn.setEnabled(cancellable and not bool(item.get("cancelling")))
        self.cancel_btn.setToolTip(str(item.get("cancel_tip") or "取消当前任务"))


class FloatingProgress(QWidget):
    """底部居中的悬浮任务面板；由 Shell 统一喂入合并后的任务列表。"""

    cancelRequested = pyqtSignal(str)

    def __init__(self, parent: QWidget | None = None, *, max_width: int = MAX_WIDTH):
        super().__init__(parent)
        self.setObjectName("floatingProgress")
        self.setAttribute(Qt.WA_StyledBackground, False)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setFocusPolicy(Qt.NoFocus)
        self._max_width = int(max_width)
        self._tasks: list[dict] = []
        self._rows: dict[str, _ProgressRow] = {}
        self._order: list[str] = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self._card = QFrame(self)
        self._card.setObjectName("floatingProgressCard")
        self._card.setAttribute(Qt.WA_StyledBackground, True)
        self._card.setStyleSheet(
            "QFrame#floatingProgressCard { background: #1b1e24; border: 1px solid #343c48;"
            " border-radius: 13px; }"
        )
        self._layout = QVBoxLayout(self._card)
        self._layout.setContentsMargins(15, 5, 13, 6)
        self._layout.setSpacing(0)
        outer.addWidget(self._card)
        self.hide()

    # -- data ----------------------------------------------------------------
    def tasks(self) -> list[dict]:
        return [dict(t) for t in self._tasks]

    def row_for(self, key: str) -> _ProgressRow | None:
        return self._rows.get(str(key))

    def row_widgets(self) -> list[_ProgressRow]:
        return [self._rows[k] for k in self._order if k in self._rows]

    def set_tasks(self, tasks: list[dict] | None) -> None:
        """原子替换当前显示的任务列表；空列表即隐藏。"""
        incoming = [dict(t) for t in (tasks or []) if isinstance(t, dict) and t.get("key")]
        self._tasks = incoming
        if not incoming:
            self._clear_rows()
            self.hide()
            return
        wanted = [str(t["key"]) for t in incoming]
        # 移除已不存在的行
        for key in list(self._rows):
            if key not in wanted:
                row = self._rows.pop(key)
                self._order.remove(key)
                self._layout.removeWidget(row)
                row.setParent(None)
                row.deleteLater()
        # 按目标顺序重建/更新
        new_order: list[str] = []
        for item in incoming:
            key = str(item["key"])
            new_order.append(key)
            row = self._rows.get(key)
            if row is None:
                row = _ProgressRow(key, self._card)
                row.cancelRequested.connect(self._on_row_cancel)
                self._rows[key] = row
            row.update_item(item)
        # 保证布局顺序与列表一致
        if new_order != self._order:
            for row in list(self._rows.values()):
                self._layout.removeWidget(row)
            for key in new_order:
                self._layout.addWidget(self._rows[key])
            self._order = new_order
        # 给最后一行去掉分隔线
        for i, key in enumerate(self._order):
            row = self._rows[key]
            if i == len(self._order) - 1:
                row.setStyleSheet(
                    "QFrame#floatingProgressRow { background: transparent; border: none; }"
                )
            else:
                row.setStyleSheet(
                    "QFrame#floatingProgressRow { background: transparent; border: none;"
                    " border-bottom: 1px solid #2c323c; }"
                )
        self._card.layout().activate()
        self.layout().activate()
        self.adjustSize()
        self._reposition()
        self.show()
        self.raise_()

    def _clear_rows(self) -> None:
        for row in list(self._rows.values()):
            self._layout.removeWidget(row)
            row.setParent(None)
            row.deleteLater()
        self._rows.clear()
        self._order = []
        self._tasks = []

    def _on_row_cancel(self, key: str) -> None:
        self.cancelRequested.emit(str(key))

    # -- geometry ------------------------------------------------------------
    def _reposition(self) -> None:
        p = self.parentWidget()
        if p is None:
            return
        w = min(self._max_width, max(280, p.width() - 32))
        self.resize(w, max(1, self.sizeHint().height()))
        x = max(0, (p.width() - w) // 2)
        y = max(8, p.height() - self.height() - 20)
        # 与 Toast 同时出现时上移，避免重叠（Toast 在底部居中）。
        try:
            toast = getattr(p, "_toast", None)
            if toast is None:
                # Shell 的 Toast 与浮层同挂在 centralWidget(root) 下；
                # 浮层的 parent 是 root，root 的 parent 才是 MainWindow。
                host = p.parentWidget()
                toast = getattr(host, "_toast", None) if host is not None else None
            if toast is not None and toast.isVisible():
                y = min(y, p.height() - self.height() - 26 - toast.height() - 8)
        except Exception:
            pass
        self.setGeometry(x, max(8, y), w, self.height())
        self.raise_()


__all__ = ["FloatingProgress", "MAX_WIDTH"]
