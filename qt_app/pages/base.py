"""页面基类：每个页面接收 shell（MainWindow），按需实现 refresh/on_show。"""
from __future__ import annotations

from PyQt5.QtWidgets import QWidget


class BasePage(QWidget):
    def __init__(self, shell):
        super().__init__()
        self.shell = shell

    def refresh(self, force: bool = False) -> None:  # pragma: no cover - 子类实现
        """首次进入或手动刷新时调用。"""

    def on_show(self) -> None:  # pragma: no cover - 子类实现
        """从其它页面切回时调用（可做轻量刷新）。"""

    def is_busy(self) -> bool:
        return False


__all__ = ["BasePage"]
