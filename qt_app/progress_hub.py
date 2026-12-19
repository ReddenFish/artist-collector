# -*- coding: utf-8 -*-
"""线程安全的全局进度中心（主界面底部悬浮「更新预览和爬取进度」的数据源）。

设计目标
--------
- 轻量、无第三方依赖：只依赖 PyQt5 的 ``QObject`` / ``pyqtSignal``；
- 线程安全：所有读写都在 ``RLock`` 内完成，可从任意工作线程调用 ``begin/update/finish``；
  信号由 Qt 自动按接收者所在线程排队（UI 线程的槽会被队列调用）；
- 单例：``progress_hub()`` 返回进程内唯一实例（首次调用请在 GUI 主线程完成，例如 Shell
  初始化时，这样 ``changed`` 的 AutoConnection 会把跨线程 emit 排队到 UI 线程）；
- 当前只承载「更新预览」任务（批量与单条），后续爬虫/其它长任务可复用同一接口，通过
  ``kind`` 区分；``snapshot()["tasks"]`` 可同时包含多个运行中任务。

对外接口
--------
信号（全部可选；一般只连 ``changed`` 即可）：:

    changed(dict snapshot)                                  # 任何状态变化都发
    taskStarted(str task_id, str kind, str label, int total)
    taskProgress(str task_id, int done, int total, str label, str detail)
    taskFinished(str task_id, str summary, bool ok)

便捷 API（均线程安全）::

    hub = progress_hub()
    tid = hub.begin("refresh", "更新预览", total=10, detail="第一位画师名")  # -> task_id
    hub.update(tid, done=4, detail="当前画师名")                             # 部分字段可省略
    hub.update(tid, done=4, total=10)                                        # 也可只改 done
    hub.finish(tid, "更新预览完成 · 已更新 9 位 · 失败 1 位", ok=False)     # 幂等；结束即移除
    hub.reset(emit=False)                                                    # 测试用，清空全部状态

快照结构（``snapshot()`` 返回深拷贝）::

    {
      "active": bool,              # 是否有运行中的任务
      "running_count": int,
      "tasks": [                   # 仅运行中的任务，按开始顺序
        {"task_id", "kind", "label", "total", "done", "detail",
         "state": "running", "ok": None, "summary": "",
         "started_at": float, "updated_at": float, "seq": int}
      ],
      "latest": {...} | None,      # 最近一个已结束任务（state="finished", ok=bool, summary=str,
                                   # finished_at 等）；无结束任务时为 None
      "updated_at": float,
    }

约定：``ok=True`` 表示任务无失败完成（跳过/不支持预览不算失败）；取消、HTTP 中断、存在失败
条目时 ``ok=False``。``finish`` 对已结束或不存在的 task_id 是安全的空操作（返回 None）。
"""
from __future__ import annotations

import copy
import threading
import time
import uuid

from PyQt5.QtCore import QObject, pyqtSignal

__all__ = ["ProgressHub", "progress_hub"]


def _to_int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


class ProgressHub(QObject):
    """进程内进度中心；可独立实例化（测试），业务侧使用 :func:`progress_hub` 单例。"""

    changed = pyqtSignal(dict)
    taskStarted = pyqtSignal(str, str, str, int)
    taskProgress = pyqtSignal(str, int, int, str, str)
    taskFinished = pyqtSignal(str, str, bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._lock = threading.RLock()
        self._seq = 0
        self._tasks: dict[str, dict] = {}   # task_id -> 运行中任务（保持开始顺序）
        self._latest: dict | None = None    # 最近结束的任务
        self._updated_at = 0.0

    # ------------------------------------------------------------------
    # 内部工具（调用方需持锁）
    # ------------------------------------------------------------------
    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    def _snapshot_locked(self) -> dict:
        return {
            "active": bool(self._tasks),
            "running_count": len(self._tasks),
            "tasks": [dict(t) for t in self._tasks.values()],
            "latest": dict(self._latest) if self._latest is not None else None,
            "updated_at": float(self._updated_at or time.time()),
        }

    # ------------------------------------------------------------------
    # 只读查询
    # ------------------------------------------------------------------
    def snapshot(self) -> dict:
        """返回当前状态深拷贝；任意线程可调用。"""
        with self._lock:
            snap = self._snapshot_locked()
        return copy.deepcopy(snap)

    def active(self) -> bool:
        """是否有运行中的任务。"""
        with self._lock:
            return bool(self._tasks)

    def tasks(self) -> list[dict]:
        """运行中的任务列表（拷贝）。"""
        with self._lock:
            return [dict(t) for t in self._tasks.values()]

    def latest(self) -> dict | None:
        """最近结束的任务（拷贝），没有则 None。"""
        with self._lock:
            return dict(self._latest) if self._latest is not None else None

    def get(self, task_id: str) -> dict | None:
        """按 task_id 查询运行中或最近结束的任务（拷贝）。"""
        tid = str(task_id)
        with self._lock:
            task = self._tasks.get(tid)
            if task is None and self._latest is not None and self._latest.get("task_id") == tid:
                task = self._latest
            return dict(task) if task is not None else None

    # ------------------------------------------------------------------
    # 写接口（任意线程可调用；信号在持锁期间按顺序发出，槽内重入安全）
    # ------------------------------------------------------------------
    def begin(self, kind: str = "refresh", label: str = "更新预览", total: int = 0,
              detail: str = "", task_id: str | None = None) -> str:
        """开始一个任务并返回 task_id；发出 taskStarted + changed。"""
        kind_s = str(kind or "task")
        label_s = str(label or kind_s)
        detail_s = str(detail or "")
        total_i = max(0, _to_int(total, 0))
        now = time.time()
        with self._lock:
            tid = str(task_id or f"{kind_s}-{uuid.uuid4().hex[:12]}")
            if tid in self._tasks:
                tid = f"{tid}-{uuid.uuid4().hex[:4]}"
            seq = self._next_seq()
            task = {
                "task_id": tid,
                "kind": kind_s,
                "label": label_s,
                "total": total_i,
                "done": 0,
                "detail": detail_s,
                "state": "running",
                "ok": None,
                "summary": "",
                "started_at": now,
                "updated_at": now,
                "seq": seq,
            }
            self._tasks[tid] = task
            self._updated_at = now
            self.taskStarted.emit(tid, kind_s, label_s, total_i)
            self.changed.emit(self._snapshot_locked())
            return tid

    def update(self, task_id: str, done: int | None = None, total: int | None = None,
               label: str | None = None, detail: str | None = None) -> dict | None:
        """更新运行中任务的进度；发出 taskProgress + changed。

        只传需要修改的字段；``done`` 会自动夹在 ``[0, total]``（total 为 0 时不设上限）。
        任务不存在或已结束时返回 None（空操作，不抛异常）。
        """
        tid = str(task_id)
        with self._lock:
            task = self._tasks.get(tid)
            if task is None:
                return None
            if total is not None:
                task["total"] = max(0, _to_int(total, task["total"]))
            if done is not None:
                d = max(0, _to_int(done, task["done"]))
                if task["total"] > 0:
                    d = min(d, task["total"])
                task["done"] = d
            if label is not None:
                task["label"] = str(label)
            if detail is not None:
                task["detail"] = str(detail)
            now = time.time()
            task["updated_at"] = now
            self._updated_at = now
            snap_task = dict(task)
            self.taskProgress.emit(
                tid, task["done"], task["total"], task["label"], task["detail"]
            )
            self.changed.emit(self._snapshot_locked())
            return snap_task

    def finish(self, task_id: str, summary: str = "", ok: bool = True,
               detail: str | None = None) -> dict | None:
        """结束任务并写入汇总；发出 taskFinished + changed。

        幂等：任务不存在或已结束时返回 None（不重复发信号）。
        """
        tid = str(task_id)
        with self._lock:
            task = self._tasks.pop(tid, None)
            if task is None:
                return None
            now = time.time()
            if detail is not None:
                task["detail"] = str(detail)
            task["state"] = "finished"
            task["ok"] = bool(ok)
            task["summary"] = str(summary or "")
            task["updated_at"] = now
            task["finished_at"] = now
            self._latest = task
            self._updated_at = now
            snap_task = dict(task)
            self.taskFinished.emit(tid, task["summary"], task["ok"])
            self.changed.emit(self._snapshot_locked())
            return snap_task

    def reset(self, emit: bool = True) -> None:
        """清空全部状态（运行中任务与 latest），供测试/异常收尾使用。

        ``emit=True`` 时发一次 ``changed``（空快照）；``emit=False`` 时静默清空（测试 setUp 用）。
        """
        with self._lock:
            self._tasks.clear()
            self._latest = None
            self._updated_at = time.time()
            snap = self._snapshot_locked() if emit else None
        if snap is not None:
            self.changed.emit(snap)


# ---------------------------------------------------------------------------
# 单例
# ---------------------------------------------------------------------------
_INSTANCE: ProgressHub | None = None
_INSTANCE_LOCK = threading.Lock()


def progress_hub() -> ProgressHub:
    """返回进程内唯一的 :class:`ProgressHub` 实例。

    首次调用请放在 GUI 主线程（如 Shell.__init__ / 首个页面初始化）——之后即使在工作线程
    调用 begin/update/finish，Qt 也会把信号排队到 UI 线程的槽。重复调用是线程安全的。
    """
    global _INSTANCE
    inst = _INSTANCE
    if inst is None:
        with _INSTANCE_LOCK:
            inst = _INSTANCE
            if inst is None:
                inst = ProgressHub()
                _INSTANCE = inst
    return inst
