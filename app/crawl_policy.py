#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全站爬虫访问节流策略（task-55）。

所有爬虫共享一个进程级最小请求间隔：默认公网 2.0 秒，可用环境变量
``ARTIST_COLLECTOR_CRAWL_INTERVAL`` 覆盖（0 或负数关闭节流）。
loopback（localhost / 127.0.0.0/8 / ::1）不等待，避免拖慢本机隔离测试。

模块不依赖 requests：调用方只需在真正发出 HTTP 请求前调用
``wait_for_slot(url)``。测试可构造 ``CrawlRateLimiter(interval=..., sleep=...,
clock=...)`` 注入假时钟/假睡眠，或替换 ``LIMITER``。
"""

from __future__ import annotations

import os
import threading
import time
import urllib.parse
from typing import Any, Callable, Optional

ENV_NAME = "ARTIST_COLLECTOR_CRAWL_INTERVAL"
DEFAULT_INTERVAL = 2.0


def get_configured_interval() -> float:
    """读取当前环境变量配置；未设置/非法时返回默认 2.0 秒。"""
    raw = os.environ.get(ENV_NAME)
    if raw is None or not str(raw).strip():
        return DEFAULT_INTERVAL
    try:
        value = float(str(raw).strip())
    except (TypeError, ValueError):
        return DEFAULT_INTERVAL
    if value != value:  # NaN
        return DEFAULT_INTERVAL
    return max(0.0, value)


def is_loopback_url(url: Any) -> bool:
    """判断 URL 是否指向本机 loopback（只对这些地址免节流）。"""
    text = str(url or "").strip()
    if not text:
        return False
    if "://" not in text:
        text = "http://" + text.lstrip("/")
    try:
        host = urllib.parse.urlsplit(text).hostname
    except ValueError:
        host = None
    if not host:
        return False
    host = host.strip("[]").lower().rstrip(".")
    if host in ("localhost", "::1") or host.endswith(".localhost"):
        return True
    return host.startswith("127.")


class CrawlRateLimiter:
    """线程安全的全局最小请求间隔限流器。

    * ``interval=None`` 时每次等待都读取环境变量（便于运行中/测试覆盖）；
    * 传数字时固定该间隔（0 关闭），单测可完全控制；
    * ``sleep`` / ``clock`` 可注入，便于用假时钟验证请求间隔；
    * 锁覆盖“等待 + 更新上次请求时间”，因此所有线程串行通过，任意两次
      公网请求开始时间间隔不小于 ``interval``。
    """

    def __init__(
        self,
        interval: Optional[float] = None,
        sleep: Optional[Callable[[float], Any]] = None,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self._fixed_interval = interval
        self._sleep = sleep or time.sleep
        self._clock = clock or time.monotonic
        self._lock = threading.Lock()
        self._last_request_at: Optional[float] = None

    def interval(self) -> float:
        if self._fixed_interval is None:
            return get_configured_interval()
        try:
            value = float(self._fixed_interval)
        except (TypeError, ValueError):
            return DEFAULT_INTERVAL
        if value != value:
            return DEFAULT_INTERVAL
        return max(0.0, value)

    def reset(self) -> None:
        with self._lock:
            self._last_request_at = None

    @property
    def last_request_at(self) -> Optional[float]:
        with self._lock:
            return self._last_request_at

    def wait_if_needed(self, url: Any = "") -> float:
        """在发起请求前调用；返回实际等待秒数（loopback / 关闭时为 0）。"""
        if is_loopback_url(url):
            return 0.0
        interval = self.interval()
        if interval <= 0:
            return 0.0
        with self._lock:
            now = float(self._clock())
            waited = 0.0
            if self._last_request_at is not None:
                remaining = self._last_request_at + interval - now
                if remaining > 0:
                    waited = remaining
                    self._sleep(remaining)
                    now = float(self._clock())
            self._last_request_at = now
            return waited

    # 短别名，供调用方/测试使用
    wait = wait_if_needed


# 进程级默认限流器：所有爬虫与导入器共用同一个实例。
LIMITER = CrawlRateLimiter()


def wait_for_slot(url: Any = "") -> float:
    """等待到允许发起下一次公网请求；返回等待秒数。"""
    return LIMITER.wait_if_needed(url)


def reset_for_tests(interval: Optional[float] = None) -> None:
    """替换全局 LIMITER 的便捷函数（仅测试/诊断使用）。"""
    global LIMITER
    LIMITER = CrawlRateLimiter(interval=interval)


def set_limiter(limiter: CrawlRateLimiter) -> None:
    """替换全局 LIMITER（测试注入假时钟/假睡眠用）。"""
    global LIMITER
    if not isinstance(limiter, CrawlRateLimiter):
        raise TypeError("limiter 必须是 CrawlRateLimiter")
    LIMITER = limiter
