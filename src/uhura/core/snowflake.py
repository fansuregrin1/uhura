#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""雪花算法（Snowflake）ID 生成器。

64 位整数，结构（自最高位起）：

    1 位  符号位，恒为 0
    41 位 毫秒时间戳（约 69 年）
    10 位 机器/进程标识
    12 位 毫秒内序列号（每毫秒 4096 个）

特点：全局趋势递增、多进程不冲突、无需中央协调。

同类实现在各语言中多用 int64 表示，超出 JavaScript 安全整数
范围（2^53），因此对外传输时一律按字符串处理。
"""
from __future__ import annotations

import os
import socket
import threading
import time

# 自定义纪元：2024-01-01 00:00:00 UTC，毫秒
EPOCH = 1704067200000

WORKER_BITS = 10
SEQUENCE_BITS = 12

MAX_WORKER = (1 << WORKER_BITS) - 1
MAX_SEQUENCE = (1 << SEQUENCE_BITS) - 1


def default_worker_id() -> int:
    """根据主机名与进程号推导机器标识（0-1023）。

    同一台机器上的多个进程会分到不同的 worker，避免冲突。
    """
    host = socket.gethostname()
    seed = (hash(host) & 0x7FFFFFFF) ^ os.getpid()
    return seed & MAX_WORKER


class Snowflake:
    """线程安全的雪花 ID 生成器。"""

    def __init__(self, worker_id: int | None = None):
        """初始化。

        Args:
            worker_id: 机器标识 0-1023；None 时自动推导。
        """
        if worker_id is None:
            worker_id = default_worker_id()
        if not 0 <= worker_id <= MAX_WORKER:
            raise ValueError(f"worker_id 需在 0-{MAX_WORKER} 之间")
        self.worker_id = worker_id
        self._lock = threading.Lock()
        self._last_ts = -1
        self._sequence = 0

    def _now(self) -> int:
        return int(time.time() * 1000)

    def next_id(self) -> int:
        """生成下一个 ID（int）。

        Raises:
            RuntimeError: 系统时钟回拨。
        """
        with self._lock:
            ts = self._now()
            if ts < self._last_ts:
                raise RuntimeError(
                    f"系统时钟回拨 {self._last_ts - ts} 毫秒"
                )
            if ts == self._last_ts:
                self._sequence = (self._sequence + 1) & MAX_SEQUENCE
                if self._sequence == 0:
                    # 当前毫秒用尽，等到下一毫秒
                    while ts <= self._last_ts:
                        ts = self._now()
            else:
                self._sequence = 0

            self._last_ts = ts
            return (
                ((ts - EPOCH) << (WORKER_BITS + SEQUENCE_BITS))
                | (self.worker_id << SEQUENCE_BITS)
                | self._sequence
            )

    def next_str(self) -> str:
        """生成下一个 ID（字符串，便于 JSON 传输）。"""
        return str(self.next_id())


_default = Snowflake()


def next_id() -> int:
    """用进程级默认生成器取下一个 ID。"""
    return _default.next_id()


def next_str() -> str:
    """用进程级默认生成器取下一个 ID 字符串。"""
    return _default.next_str()
