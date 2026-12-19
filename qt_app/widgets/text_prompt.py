# -*- coding: utf-8 -*-
"""主窗口内嵌的单行文本输入面板（替代 `QInputDialog.getText` 顶层弹窗）。

新建/重命名收藏夹等用户操作由页面构造 `TextPromptDialog`，再经
`shell.open_embedded(dialog, fill=False, on_closed=...)` 显示在主窗覆盖层里：
构造、显示、关闭全程都不会创建独立顶层窗口。确认后页面通过 `confirmed()`
与 `value()` 取回文本，再沿用原有校验与异步 API 流程。

仅当宿主没有 `open_embedded`（例如旧测试里的 Fake shell）时，页面才回退到
`QInputDialog.getText`，保证既有离屏测试仍可驱动。
"""
from __future__ import annotations

from typing import Optional

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QLineEdit, QVBoxLayout, QWidget,
)

from ..theme import C
from .common import make_button


class TextPromptDialog(QDialog):
    """单行文本输入：标题 + 说明 + 输入框 + 取消/确认，内嵌居中显示。"""

    def __init__(
        self,
        title: str = "输入名称",
        label: str = "",
        text: str = "",
        confirm_text: str = "确定",
        cancel_text: str = "取消",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("textPromptDialog")
        self.setWindowTitle(str(title or "输入"))
        self.setModal(True)
        self._title_text = str(title or "")
        self._label_text = str(label or "")
        self._confirmed = False
        self._value = ""
        self._finished_once = False
        self._build_ui(str(confirm_text or "确定"), str(cancel_text or "取消"))
        self.edit.setText(str(text or ""))
        # 先按布局算高度，再固定宽度；open_embedded(fill=False) 居中时直接使用该尺寸。
        self.setFixedWidth(480)
        self.adjustSize()
        self.setMinimumHeight(self.sizeHint().height())
        # 宿主把焦点交给 dialog 时会自动转给输入框。
        self.setFocusProxy(self.edit)

    # ------------------------------------------------------------------ UI
    def _build_ui(self, confirm_text: str, cancel_text: str) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(8)
        title = QLabel(self._title_text, self)
        title.setObjectName("textPromptTitle")
        title.setWordWrap(True)
        title.setStyleSheet(
            f"color:{C['text']}; font-size:16px; font-weight:700; background:transparent;"
        )
        head.addWidget(title, 1, Qt.AlignVCenter)
        self.close_btn = make_button("×", "ghost", "textPromptCloseBtn", "关闭（Esc 取消）")
        self.close_btn.setAccessibleName("关闭输入面板")
        self.close_btn.setFixedSize(28, 28)
        self.close_btn.setAutoDefault(False)
        self.close_btn.setDefault(False)
        self.close_btn.clicked.connect(self.reject)
        head.addWidget(self.close_btn, 0, Qt.AlignTop)
        root.addLayout(head)

        if self._label_text:
            label = QLabel(self._label_text, self)
            label.setObjectName("textPromptLabel")
            label.setWordWrap(True)
            label.setStyleSheet(
                f"color:{C['muted']}; font-size:12px; background:transparent;"
            )
            root.addWidget(label)

        self.edit = QLineEdit(self)
        self.edit.setObjectName("textPromptEdit")
        self.edit.setAccessibleName(self._title_text or "输入名称")
        self.edit.setPlaceholderText("请输入")
        self.edit.setMaxLength(200)
        self.edit.setClearButtonEnabled(True)
        self.edit.returnPressed.connect(self.accept)
        root.addWidget(self.edit)

        hint = QLabel("按 Enter 确认 · Esc 取消", self)
        hint.setObjectName("textPromptHint")
        hint.setStyleSheet(f"color:{C['dim']}; font-size:11px; background:transparent;")
        root.addWidget(hint)

        bottom = QHBoxLayout()
        bottom.setSpacing(8)
        bottom.addStretch(1)
        self.cancel_btn = make_button(cancel_text, "", "textPromptCancelBtn", "取消（Esc）")
        self.cancel_btn.setAccessibleName("取消输入")
        self.cancel_btn.setAutoDefault(False)
        self.cancel_btn.setDefault(False)
        self.cancel_btn.clicked.connect(self.reject)
        bottom.addWidget(self.cancel_btn)
        self.ok_btn = make_button(confirm_text, "primary", "textPromptOkBtn", "确认（Enter）")
        self.ok_btn.setAccessibleName(confirm_text)
        self.ok_btn.setAutoDefault(False)
        self.ok_btn.setDefault(False)
        self.ok_btn.clicked.connect(self.accept)
        bottom.addWidget(self.ok_btn)
        root.addLayout(bottom)

    # ------------------------------------------------------------------ focus
    def focus_input(self) -> None:
        try:
            self.edit.setFocus(Qt.OtherFocusReason)
            self.edit.selectAll()
        except Exception:
            pass

    def showEvent(self, ev) -> None:  # noqa: N802 (Qt 命名)
        super().showEvent(ev)
        QTimer.singleShot(0, self.focus_input)

    # ------------------------------------------------------------------ result
    def done(self, r: int) -> None:
        """先记录结果再走 QDialog.done：finished 发出时调用方可直接读值。"""
        if self._finished_once:
            return
        self._finished_once = True
        self._confirmed = (int(r) == int(QDialog.Accepted))
        if self._confirmed:
            try:
                self._value = self.edit.text()
            except Exception:
                self._value = ""
        super().done(r)

    def confirmed(self) -> bool:
        return bool(self._confirmed)

    def value(self) -> str:
        return str(self._value or "")


__all__ = ["TextPromptDialog"]
