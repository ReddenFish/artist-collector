"""画师详情 · Eagle 文件夹选择器（Qt 原生、可搜索、窗口内嵌 overlay）。

旧实现是 ArrowComboBox；这里替换为独立选择器，同时保留旧 QComboBox 兼容代理
（count/itemText/itemData/findData/setCurrentIndex/currentData/currentIndex/
currentText/isEnabled/setEnabled/currentIndexChanged），旧回归脚本无需改写。

交互：
  * 点击搜索框或下拉按钮展开 overlay 列表（窗口子控件，不是顶层窗）；
  * 在搜索框输入关键字按路径/名称多词筛选（全部词均命中）；无匹配显示中文提示；
  * 清空搜索恢复全部选项（含“不关联 Eagle 文件夹”）；
  * ↓/↑ 打开并移动高亮，Enter 确认，Esc 关闭；鼠标点选立即生效（尚需点“保存关联”）；
  * 点击选择器外区域、窗口缩放/移动/隐藏时自动关闭 overlay；
  * 支持禁用（加载中/保存中），禁用时禁止展开并关闭 overlay。

选中只作为草稿（由详情弹窗 _eagle_dirty 判断并点“保存关联”才 PATCH）；本控件不发任何网络请求。
"""
from __future__ import annotations

from typing import Any, Iterable, Optional

from PyQt5.QtCore import QEvent, QPoint, QRect, QSize, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QKeyEvent
from PyQt5.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)

from ..theme import C
from .detail_parts import ElidedLabel

NO_LINK_TEXT = "不关联 Eagle 文件夹"


class EagleFolderPicker(QWidget):
    """可搜索的 Eagle 文件夹选择器。

    数据项为 ``{"fid": str, "text": str, "tooltip": str}``（也可以传 ``(fid, text)``）。
    ``fid == ""`` 固定表示“不关联 Eagle 文件夹”。
    """

    currentIndexChanged = pyqtSignal(int)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("dtEagleCombo")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setAccessibleName("Eagle 文件夹选择器")

        self._items: list[dict] = []
        self._filtered: list[dict] = []
        self._selected_fid: str = ""
        self._query: str = ""
        self._placeholder: str = ""
        self._syncing_search: bool = False
        self._enabled: bool = True
        self._shutdown: bool = False

        self._popup: Optional[QFrame] = None
        self._popup_list: Optional[QListWidget] = None
        self._popup_empty: Optional[QLabel] = None
        self._popup_hint: Optional[QLabel] = None
        self._window: Optional[QWidget] = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)

        row = QHBoxLayout()
        row.setSpacing(5)
        self.search_edit = QLineEdit(self)
        self.search_edit.setObjectName("dtEagleSearch")
        self.search_edit.setPlaceholderText("搜索 Eagle 文件夹路径…")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setMinimumHeight(34)
        self.search_edit.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.search_edit.setAccessibleName("搜索 Eagle 文件夹")
        self.search_edit.setToolTip("输入关键字筛选 Eagle 文件夹路径；清空可查看全部。")
        self.search_edit.textChanged.connect(self._on_search_changed)
        self.search_edit.installEventFilter(self)
        row.addWidget(self.search_edit, 1)

        self.dropdown_btn = QToolButton(self)
        self.dropdown_btn.setObjectName("dtEaglePickerBtn")
        self.dropdown_btn.setText("▾")
        self.dropdown_btn.setToolTip("展开 Eagle 文件夹列表；也可直接在左侧搜索")
        self.dropdown_btn.setAccessibleName("展开 Eagle 文件夹列表")
        self.dropdown_btn.setCursor(Qt.PointingHandCursor)
        self.dropdown_btn.setFixedSize(34, 34)
        self.dropdown_btn.setFocusPolicy(Qt.TabFocus)
        self.dropdown_btn.clicked.connect(self._on_dropdown_clicked)
        row.addWidget(self.dropdown_btn, 0)
        lay.addLayout(row)

        self.current_label = ElidedLabel("", self)
        self.current_label.setObjectName("dtEaglePickCurrent")
        self.current_label.setFixedHeight(16)
        self.current_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.current_label.setAccessibleName("当前选择的 Eagle 文件夹")
        lay.addWidget(self.current_label)

        self._update_current_label()

    # ------------------------------------------------------------------ Qt events
    def showEvent(self, ev) -> None:
        super().showEvent(ev)
        if not self._shutdown:
            self._install_window_filter()

    def hideEvent(self, ev) -> None:
        if self._popup is not None and self._popup.isVisible():
            self.close_popup()
        super().hideEvent(ev)

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        if self._popup is not None and self._popup.isVisible():
            self._position_popup()

    def changeEvent(self, ev) -> None:
        super().changeEvent(ev)
        if ev.type() == QEvent.EnabledChange:
            self._enabled = bool(self.isEnabled())
            if not self._enabled and self._popup is not None and self._popup.isVisible():
                self.close_popup()
            for child in (getattr(self, "search_edit", None), getattr(self, "dropdown_btn", None)):
                if child is not None:
                    child.setEnabled(self._enabled)

    def _install_window_filter(self) -> None:
        win = self.window()
        if win is None:
            return
        if self._window is not win:
            if self._window is not None:
                try:
                    self._window.removeEventFilter(self)
                except Exception:
                    pass
            win.installEventFilter(self)
            self._window = win
            if self._popup is not None and self._popup.parent() is not win:
                self._destroy_popup()

    # ------------------------------------------------------------------ compat API
    def setEnabled(self, enabled: bool) -> None:  # noqa: N802 (Qt 命名)
        self._enabled = bool(enabled)
        super().setEnabled(self._enabled)
        if hasattr(self, "search_edit"):
            self.search_edit.setEnabled(self._enabled)
            self.dropdown_btn.setEnabled(self._enabled)
        if not self._enabled and self._popup is not None and self._popup.isVisible():
            self.close_popup()

    def count(self) -> int:
        return len(self._filtered)

    def itemText(self, index: int) -> str:  # noqa: N802
        if 0 <= index < len(self._filtered):
            return str(self._filtered[index]["text"])
        return ""

    def itemData(self, index: int, role: int = Qt.UserRole):  # noqa: N802
        if 0 <= index < len(self._filtered):
            if role == Qt.ToolTipRole:
                return str(self._filtered[index].get("tooltip") or "")
            return str(self._filtered[index]["fid"])
        return None

    def findData(self, fid: Any) -> int:  # noqa: N802
        target = "" if fid is None else str(fid)
        for i, it in enumerate(self._filtered):
            if str(it["fid"]) == target:
                return i
        return -1

    def findDataAll(self, fid: Any) -> int:  # noqa: N802
        target = "" if fid is None else str(fid)
        for i, it in enumerate(self._items):
            if str(it["fid"]) == target:
                return i
        return -1

    def currentData(self):  # noqa: N802
        return self._selected_fid

    def currentIndex(self) -> int:  # noqa: N802
        return self.findData(self._selected_fid)

    def currentText(self) -> str:  # noqa: N802
        for it in self._items:
            if str(it["fid"]) == self._selected_fid:
                return str(it["text"])
        return ""

    def setCurrentIndex(self, index: int) -> None:  # noqa: N802
        if not (0 <= index < len(self._filtered)):
            return
        self._choose_fid(str(self._filtered[index]["fid"]))

    # ------------------------------------------------------------------ data API
    def set_options(self, items: Iterable[Any], selected_fid: Any = "") -> None:
        """设置可选项与当前已保存的选择。不触发 currentIndexChanged。"""
        normalized: list[dict] = []
        seen: set[str] = set()
        if self._popup is not None and self._popup.isVisible():
            self.close_popup()
        for raw in items or []:
            if isinstance(raw, dict):
                fid = raw.get("fid", "")
                text = raw.get("text", "")
                tip = raw.get("tooltip", text)
            elif isinstance(raw, (tuple, list)):
                fid = raw[0] if len(raw) > 0 else ""
                text = raw[1] if len(raw) > 1 else ""
                tip = raw[2] if len(raw) > 2 else text
            else:
                fid = text = raw
                tip = str(raw)
            fid = "" if fid is None else str(fid)
            text = str(text or "")
            if fid in seen:
                continue
            seen.add(fid)
            normalized.append({"fid": fid, "text": text or fid, "tooltip": str(tip or text or fid)})
        self._items = normalized
        self._selected_fid = "" if selected_fid is None else str(selected_fid)
        self._placeholder = ""
        self._set_search_text("")
        self._apply_filter("")
        self._update_current_label()
        if self._popup is not None and self._popup.isVisible():
            self._render_list()
            self._position_popup()

    def set_placeholder(self, text: str) -> None:
        """加载中/不可用时的占位态（不可选择，不触发信号）。"""
        if self._popup is not None and self._popup.isVisible():
            self.close_popup()
        self._placeholder = str(text or "")
        self._items = [{"fid": "", "text": self._placeholder, "tooltip": self._placeholder}]
        self._filtered = list(self._items)
        self._selected_fid = ""
        self._set_search_text("")
        self._update_current_label()

    def visible_items(self) -> list[dict]:
        return list(self._filtered)

    def visible_fids(self) -> list[str]:
        return [str(it["fid"]) for it in self._filtered]

    def all_items(self) -> list[dict]:
        return list(self._items)

    def search_text(self) -> str:
        return self.search_edit.text()

    def set_search_text(self, text: str) -> None:
        self._set_search_text(text)
        self._apply_filter(self.search_edit.text())

    def clear_search(self) -> None:
        self.set_search_text("")

    def popup_visible(self) -> bool:
        return self._popup is not None and self._popup.isVisible()

    # ------------------------------------------------------------------ popup
    def _popup_qss(self) -> str:
        return (
            "QFrame#dtEaglePickerPopup { background: %s; border: 1px solid #3a414b; border-radius: 8px; }"
            "QListWidget#dtEaglePickerList { background: transparent; color: %s; border: none; outline: 0; font-size: 12px; }"
            "QListWidget#dtEaglePickerList::item { padding: 5px 8px; border-radius: 5px; }"
            "QListWidget#dtEaglePickerList::item:selected { background: %s; color: %s; }"
            "QLabel#dtEaglePickerEmpty { color: %s; font-size: 12px; padding: 4px 2px; }"
            "QLabel#dtEaglePickerHint { color: %s; font-size: 10.5px; }"
        ) % (
            C.get("surface2", "#20242b"), C.get("text", "#e7ebf0"), C.get("accent_soft", "#26384f"),
            C.get("text", "#e7ebf0"), C.get("muted", "#9aa3ae"), C.get("dim", "#7b8490"),
        )

    def _ensure_popup(self) -> None:
        win = self.window()
        if win is None:
            win = self
        if self._popup is not None and self._popup.parent() is not win:
            self._destroy_popup()
        if self._popup is not None:
            return
        popup = QFrame(win)
        popup.setObjectName("dtEaglePickerPopup")
        popup.setFrameShape(QFrame.NoFrame)
        popup.setAttribute(Qt.WA_StyledBackground, True)
        popup.setStyleSheet(self._popup_qss())
        popup.setFocusPolicy(Qt.NoFocus)
        lay = QVBoxLayout(popup)
        lay.setContentsMargins(8, 8, 8, 6)
        lay.setSpacing(4)

        listw = QListWidget(popup)
        listw.setObjectName("dtEaglePickerList")
        listw.setFocusPolicy(Qt.StrongFocus)
        listw.setMouseTracking(True)
        listw.setUniformItemSizes(True)
        listw.setSpacing(1)
        listw.setAccessibleName("Eagle 文件夹候选列表")
        listw.itemClicked.connect(self._on_item_clicked)
        listw.installEventFilter(self)
        lay.addWidget(listw)

        empty = QLabel("没有匹配的 Eagle 文件夹；可清空搜索词查看全部。", popup)
        empty.setObjectName("dtEaglePickerEmpty")
        empty.setAlignment(Qt.AlignCenter)
        empty.setWordWrap(True)
        empty.setFixedHeight(34)
        empty.setVisible(False)
        lay.addWidget(empty)

        hint = QLabel("↑↓ 选择 · Enter 确认 · Esc 关闭 · 清空搜索可恢复全部", popup)
        hint.setObjectName("dtEaglePickerHint")
        hint.setAlignment(Qt.AlignCenter)
        hint.setFixedHeight(16)
        lay.addWidget(hint)

        self._popup = popup
        self._popup_list = listw
        self._popup_empty = empty
        self._popup_hint = hint

    def _destroy_popup(self) -> None:
        if self._popup is not None:
            try:
                self._popup.hide()
                self._popup.deleteLater()
            except Exception:
                pass
        self._popup = None
        self._popup_list = None
        self._popup_empty = None
        self._popup_hint = None

    def _on_dropdown_clicked(self, _checked: bool = False) -> None:
        if self._popup is not None and self._popup.isVisible():
            self.close_popup()
        else:
            self.open_popup(focus_list=True)

    def open_popup(self, focus_list: bool = False) -> None:
        """展开 overlay 列表（当前搜索词已生效）。"""
        if self._shutdown or not self._enabled or not self.isEnabled():
            return
        self._ensure_popup()
        if self._popup is None:
            return
        self._render_list()
        self._position_popup()
        self._popup.show()
        self._popup.raise_()
        if focus_list and self._popup_list is not None:
            self._popup_list.setFocus(Qt.PopupFocusReason)

    def close_popup(self) -> None:
        if self._popup is not None and self._popup.isVisible():
            self._popup.hide()

    def _render_list(self) -> None:
        if self._popup is None or self._popup_list is None:
            return
        listw = self._popup_list
        listw.blockSignals(True)
        listw.clear()
        for it in self._filtered:
            item = QListWidgetItem(str(it["text"]))
            item.setData(Qt.UserRole, str(it["fid"]))
            item.setToolTip(str(it.get("tooltip") or ""))
            listw.addItem(item)
        listw.blockSignals(False)
        has = bool(self._filtered)
        listw.setVisible(has)
        empty = self._popup_empty
        if empty is not None:
            empty.setVisible(not has)
        if has:
            row = 0
            if not self._query.strip():
                sel = self.findData(self._selected_fid)
                if sel >= 0:
                    row = sel
            listw.setCurrentRow(row)
            listw.setFixedHeight(min(len(self._filtered), 8) * 32 + 6)
        else:
            listw.setFixedHeight(0)
        if self._popup_hint is not None:
            self._popup_hint.setVisible(True)

    def _position_popup(self) -> None:
        if self._popup is None:
            return
        win = self.window() or self
        ww = max(1, win.width())
        wh = max(1, win.height())
        has = bool(self._filtered)
        list_h = (min(len(self._filtered), 8) * 32 + 6) if has else 0
        empty_h = 0 if has else 34
        h = 8 + list_h + empty_h + 4 + 16 + 6 + 4
        w = min(max(self.width(), 360), max(240, ww - 24))
        base = self.mapTo(win, QPoint(0, 0))
        below_y = self.mapTo(win, QPoint(0, self.height() + 4)).y()
        x = min(max(8, base.x()), max(8, ww - w - 8))
        if below_y + h <= wh - 8:
            y = below_y
        else:
            y = max(8, base.y() - h - 4)
        self._popup.setGeometry(QRect(int(x), int(y), int(w), int(h)))

    def _current_list_fid(self) -> Optional[str]:
        if self._popup_list is None:
            return None
        item = self._popup_list.currentItem()
        if item is None:
            return None
        fid = item.data(Qt.UserRole)
        return None if fid is None else str(fid)

    def _on_item_clicked(self, item: QListWidgetItem) -> None:
        fid = item.data(Qt.UserRole)
        if fid is not None:
            self._choose_fid(str(fid))

    # ------------------------------------------------------------------ search / choose
    def _set_search_text(self, text: str) -> None:
        self._syncing_search = True
        try:
            self.search_edit.setText(str(text or ""))
        finally:
            self._syncing_search = False

    def _on_search_changed(self, text: str) -> None:
        if self._syncing_search or self._shutdown:
            return
        self._apply_filter(text)
        if self.search_edit.hasFocus() and self._enabled and not self._shutdown:
            self.open_popup(focus_list=False)

    def _apply_filter(self, query: str) -> None:
        self._query = str(query or "")
        tokens = [t.casefold() for t in self._query.split() if t.strip()]
        if not tokens:
            self._filtered = list(self._items)
        else:
            out = []
            for it in self._items:
                hay = (str(it.get("text") or "") + " " + str(it.get("tooltip") or "")).casefold()
                if all(tok in hay for tok in tokens):
                    out.append(it)
            self._filtered = out
        if self._popup is not None and self._popup.isVisible():
            self._render_list()
            self._position_popup()

    def _choose_fid(self, fid: str) -> None:
        fid = str(fid)
        found = None
        for it in self._items:
            if str(it["fid"]) == fid:
                found = it
                break
        if found is None:
            return
        changed = fid != self._selected_fid
        self._selected_fid = fid
        self._update_current_label()
        self._set_search_text("")
        self._apply_filter("")
        self.close_popup()
        if changed:
            self.currentIndexChanged.emit(self.findData(fid))

    def _update_current_label(self) -> None:
        if getattr(self, "current_label", None) is None:
            return
        if self._placeholder:
            text = self._placeholder
        elif self._selected_fid == "":
            text = "当前选择：" + NO_LINK_TEXT
        else:
            hit = None
            for it in self._items:
                if str(it["fid"]) == self._selected_fid:
                    hit = it
                    break
            text = "当前选择：" + (str(hit["text"]) if hit is not None else self._selected_fid)
        self.current_label.set_full_text(text)

    # ------------------------------------------------------------------ events / keys
    def _open_after_search_click(self) -> None:
        if self._shutdown or not self._enabled or not self.isEnabled():
            return
        if self.search_edit.hasFocus():
            self.open_popup(focus_list=False)

    def eventFilter(self, obj, ev):  # noqa: N802
        t = ev.type()
        if obj is self.search_edit:
            if t == QEvent.KeyPress:
                key = ev.key()
                if key in (Qt.Key_Down, Qt.Key_Up):
                    if self._popup is None or not self._popup.isVisible():
                        self.open_popup(focus_list=False)
                    if self._popup_list is not None:
                        if key == Qt.Key_Down and self._popup is not None and self._popup.isVisible():
                            # 刚打开时保持当前行；若已在列表中则下移一格
                            if self._popup_list.hasFocus():
                                r = self._popup_list.currentRow()
                                if r < self._popup_list.count() - 1:
                                    self._popup_list.setCurrentRow(r + 1)
                        self._popup_list.setFocus(Qt.PopupFocusReason)
                    return True
                if key in (Qt.Key_Return, Qt.Key_Enter):
                    if self._popup is not None and self._popup.isVisible():
                        fid = self._current_list_fid()
                        if fid is not None:
                            self._choose_fid(fid)
                            self.search_edit.setFocus()
                        return True
                    return False
                if key == Qt.Key_Escape:
                    if self._popup is not None and self._popup.isVisible():
                        self.close_popup()
                        return True
                    return False
            elif t == QEvent.MouseButtonPress:
                QTimer.singleShot(0, self._open_after_search_click)
                return False
            return super().eventFilter(obj, ev)

        if obj is self._popup_list:
            if t == QEvent.KeyPress:
                key = ev.key()
                if key in (Qt.Key_Return, Qt.Key_Enter):
                    fid = self._current_list_fid()
                    if fid is not None:
                        self._choose_fid(fid)
                        self.search_edit.setFocus()
                    return True
                if key == Qt.Key_Escape:
                    self.close_popup()
                    self.search_edit.setFocus()
                    return True
                if key in (Qt.Key_Down, Qt.Key_Up):
                    row = self._popup_list.currentRow()
                    count = self._popup_list.count()
                    if count > 0:
                        if key == Qt.Key_Down:
                            row = min(count - 1, row + 1)
                        else:
                            row = max(0, row - 1)
                        self._popup_list.setCurrentRow(row)
                    return True
                if key == Qt.Key_Tab:
                    self.close_popup()
                    return False
                if key == Qt.Key_Backspace:
                    self.search_edit.setFocus()
                    self.search_edit.backspace()
                    return True
            return super().eventFilter(obj, ev)

        if self._window is not None and obj is self._window:
            if t == QEvent.MouseButtonPress and self._popup is not None and self._popup.isVisible():
                try:
                    pos = ev.pos()
                    in_popup = self._popup.geometry().contains(pos)
                    in_self = self.rect().contains(self.mapFrom(self._window, pos))
                    if not in_popup and not in_self:
                        self.close_popup()
                except Exception:
                    pass
            elif t in (QEvent.Resize, QEvent.Move, QEvent.Hide, QEvent.Close):
                if self._popup is not None and self._popup.isVisible():
                    self.close_popup()
            return super().eventFilter(obj, ev)

        return super().eventFilter(obj, ev)

    # ------------------------------------------------------------------ cleanup
    def shutdown(self) -> None:
        """随详情弹窗关闭调用：销毁 overlay、断开事件过滤器（幂等）。"""
        if self._shutdown:
            return
        self._shutdown = True
        self.close_popup()
        if self._window is not None:
            try:
                self._window.removeEventFilter(self)
            except Exception:
                pass
        self._window = None
        self._destroy_popup()
        self._items = []
        self._filtered = []
        self._query = ""
        self._syncing_search = True
        try:
            self.search_edit.blockSignals(True)
            self.search_edit.clear()
        finally:
            self.search_edit.blockSignals(False)
            self._syncing_search = False
