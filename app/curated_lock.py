#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""app/curated_lock.py — data/curated/artists.json 的跨进程共享写锁。

用途：
  * server.py 的 curated 写路由（在 repo._lock 外先取本锁，再取 repo._lock）；
  * app/dsh_classify.py 的写回合并；
  * tools/sync_all.py 的最终字段 merge 写盘；
  * tools/curate.py 的读→写全过程。

协议：
  * 锁文件固定为与 curated 同目录的 ``artists.json.lock``，保留不删。
  * 统一锁序：**curated 共享锁 → repo._lock**（tools 只取共享锁，不碰 repo._lock）。
  * 同进程同线程可重入（depth 计数）；不同线程/不同进程互斥。
  * 获取是轮询式非阻塞锁（每 0.05s 重试），可设 timeout 与 cancel，避免死等。
  * 本模块不读写业务数据、不打印、不落盘任何敏感信息。

推荐用法::

    from curated_lock import acquire
    with acquire(data_dir=str(cfg.data_dir), timeout=60.0) as lock:
        ...  # 读/改/写 artists.json

    # 也可直接构造：
    lock = CuratedLock(path=..., timeout=60.0, cancel=job.is_cancel_requested)
    if not lock.acquire():
        ...
    try:
        ...
    finally:
        lock.release()
"""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path

try:  # Windows
    import msvcrt  # type: ignore
except ImportError:  # pragma: no cover - POSIX
    msvcrt = None  # type: ignore

try:  # POSIX
    import fcntl  # type: ignore
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore

ROOT = Path(__file__).resolve().parents[1]
CURATED_LOCK_NAME = "artists.json.lock"
DEFAULT_LOCK_TIMEOUT = 60.0
DEFAULT_POLL_INTERVAL = 0.05


class CuratedLockError(RuntimeError):
    """共享写锁相关错误基类。"""


class CuratedLockTimeout(CuratedLockError):
    """在给定 timeout 内没有取得共享写锁。"""


class CuratedLockCancelled(CuratedLockError):
    """等待共享写锁期间收到取消信号。"""


def _default_data_dir() -> Path:
    env = (os.environ.get("ARTIST_DATA_DIR") or os.environ.get("DSH_CLASSIFY_DATA_DIR") or "").strip()
    return Path(env) if env else ROOT / "data"


def default_lock_path(curated_file=None, data_dir=None) -> Path:
    """返回共享写锁文件路径。

    * ``curated_file`` 给定时：同目录下 ``<文件名>.lock``（artists.json → artists.json.lock）；
    * 否则 ``data_dir`` 给定时：``<data_dir>/curated/artists.json.lock``；
    * 否则依次读取 env ``ARTIST_DATA_DIR`` / ``DSH_CLASSIFY_DATA_DIR``，最后回退到
      ``<repo>/data/curated/artists.json.lock``。
    """
    if curated_file is not None and str(curated_file).strip():
        p = Path(curated_file).expanduser()
        return p.with_name(p.name + ".lock").absolute()
    d = Path(data_dir).expanduser() if data_dir is not None and str(data_dir).strip() else _default_data_dir()
    return (d / "curated" / CURATED_LOCK_NAME).absolute()


def _is_cancelled(cancel) -> bool:
    if cancel is None:
        return False
    try:
        if callable(cancel) and not hasattr(cancel, "is_set"):
            return bool(cancel())
        is_set = getattr(cancel, "is_set", None)
        if callable(is_set):
            return bool(is_set())
        if isinstance(cancel, bool):
            return cancel
    except Exception:
        return False
    return False


def _open_lock_file(path: Path):
    """打开（必要时创建）锁文件并保证至少有 1 个字节可供加锁。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(path, "a+b")
    try:
        fh.seek(0, os.SEEK_END)
        if fh.tell() == 0:
            fh.write(b"\0")
            fh.flush()
        fh.seek(0)
    except Exception:
        fh.close()
        raise
    return fh


def _try_os_lock(fh) -> bool:
    """非阻塞尝试对锁文件第 0 字节加排他锁；失败返回 False。"""
    if msvcrt is not None:  # Windows
        try:
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False
    if fcntl is not None:  # POSIX
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False
    raise CuratedLockError("当前平台不支持跨进程文件锁")


def _os_unlock(fh) -> None:
    try:
        if msvcrt is not None:
            try:
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        elif fcntl is not None:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
    finally:
        try:
            fh.close()
        except Exception:
            pass


class _Lease:
    __slots__ = ("path", "thread_ident", "depth", "fh")

    def __init__(self, path: str, thread_ident: int, fh):
        self.path = path
        self.thread_ident = thread_ident
        self.depth = 1
        self.fh = fh


_REGISTRY_LOCK = threading.RLock()
_LEASES: dict[str, _Lease] = {}


class CuratedLock:
    """curated 共享写锁；可重入、可设超时/取消，支持上下文管理器。

    参数：
      * ``path``：锁文件路径；省略时由 ``curated_file`` / ``data_dir`` 推导；
      * ``timeout``：默认等待秒数（None 表示不限时）；
      * ``cancel``：callable 或 ``threading.Event``，等待期间为真即放弃；
      * ``poll``：轮询间隔秒数。

    ``acquire(timeout=None, cancel=None) -> bool``：阻塞轮询直到取得（True）或
    超时/取消（False）。同进程同线程重入时深度 +1。``release()`` 释放一层；
    深度归零时解锁并关闭文件句柄。超时不会抛异常（由调用方判断返回值）；
    ``with lock:``（``__enter__``）在失败时抛 ``CuratedLockTimeout`` /
    ``CuratedLockCancelled``。
    """

    def __init__(self, path=None, timeout=DEFAULT_LOCK_TIMEOUT, cancel=None,
                 poll=DEFAULT_POLL_INTERVAL, data_dir=None, curated_file=None):
        if path is None:
            path = default_lock_path(curated_file=curated_file, data_dir=data_dir)
        self.path = Path(path).absolute()
        self.timeout = timeout
        self.cancel = cancel
        self.poll = max(0.005, float(poll if poll is not None else DEFAULT_POLL_INTERVAL))
        self._lease: _Lease | None = None
        self._last_timeout = timeout

    @property
    def held(self) -> bool:
        return self._lease is not None

    def acquire(self, timeout=None, cancel=None) -> bool:
        if self._lease is not None:
            # 同一个实例重复调用：与同线程重入语义一致，已持有时直接成功。
            return True
        wait = self.timeout if timeout is None else timeout
        cancel = self.cancel if cancel is None else cancel
        self._last_timeout = wait
        ident = threading.get_ident()
        key = str(self.path)
        deadline = None if wait is None else (time.monotonic() + max(0.0, float(wait)))
        while True:
            if _is_cancelled(cancel):
                return False
            with _REGISTRY_LOCK:
                lease = _LEASES.get(key)
                if lease is not None:
                    if lease.thread_ident == ident:
                        lease.depth += 1
                        self._lease = lease
                        return True
                    # 同进程其它线程持有：不能在本进程再次尝试 OS 锁，等待其释放。
                else:
                    fh = None
                    try:
                        fh = _open_lock_file(self.path)
                    except OSError:
                        fh = None
                    if fh is not None:
                        if _try_os_lock(fh):
                            lease = _Lease(key, ident, fh)
                            _LEASES[key] = lease
                            self._lease = lease
                            return True
                        try:
                            fh.close()
                        except Exception:
                            pass
            if deadline is not None and time.monotonic() >= deadline:
                return False
            if _is_cancelled(cancel):
                return False
            time.sleep(self.poll)

    def release(self) -> None:
        with _REGISTRY_LOCK:
            lease = self._lease
            if lease is None:
                return
            self._lease = None
            lease.depth -= 1
            if lease.depth > 0:
                return
            current = _LEASES.get(lease.path)
            if current is lease:
                _LEASES.pop(lease.path, None)
                _os_unlock(lease.fh)

    def __enter__(self):
        if not self.acquire():
            if _is_cancelled(self.cancel):
                raise CuratedLockCancelled("等待 curated 共享写锁已取消：%s" % self.path)
            raise CuratedLockTimeout(
                "等待 curated 共享写锁超时（%ss）：%s" % (self._last_timeout, self.path)
            )
        return self

    def __exit__(self, exc_type, exc, tb):
        self.release()
        return False


def acquire(curated_file=None, data_dir=None, timeout=DEFAULT_LOCK_TIMEOUT,
            cancel=None, poll=DEFAULT_POLL_INTERVAL) -> CuratedLock:
    """取得共享写锁并返回已持有的 ``CuratedLock``（用于 with）。

    超时抛 ``CuratedLockTimeout``；被 cancel 抛 ``CuratedLockCancelled``。
    """
    lock = CuratedLock(path=default_lock_path(curated_file=curated_file, data_dir=data_dir),
                       timeout=timeout, cancel=cancel, poll=poll)
    if not lock.acquire():
        if _is_cancelled(cancel):
            raise CuratedLockCancelled("等待 curated 共享写锁已取消：%s" % lock.path)
        raise CuratedLockTimeout(
            "等待 curated 共享写锁超时（%ss）：%s" % (timeout, lock.path)
        )
    return lock


__all__ = [
    "CURATED_LOCK_NAME",
    "DEFAULT_LOCK_TIMEOUT",
    "DEFAULT_POLL_INTERVAL",
    "CuratedLock",
    "CuratedLockError",
    "CuratedLockTimeout",
    "CuratedLockCancelled",
    "acquire",
    "default_lock_path",
]
