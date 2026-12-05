#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""雪花 ID 生成器测试。"""
import threading


class TestSnowflake:
    """基本行为。"""

    def test_increasing(self):
        from uhura.core.snowflake import Snowflake

        g = Snowflake(worker_id=1)
        ids = [g.next_id() for _ in range(1000)]
        assert ids == sorted(ids)
        assert len(set(ids)) == 1000

    def test_unique_across_workers(self):
        from uhura.core.snowflake import Snowflake

        a = Snowflake(worker_id=1)
        b = Snowflake(worker_id=2)
        ids = {a.next_id() for _ in range(200)}
        ids |= {b.next_id() for _ in range(200)}
        assert len(ids) == 400

    def test_thread_safe(self):
        from uhura.core.snowflake import Snowflake

        g = Snowflake(worker_id=3)
        out = []
        lock = threading.Lock()

        def worker():
            local = [g.next_id() for _ in range(200)]
            with lock:
                out.extend(local)

        threads = [threading.Thread(target=worker) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert len(out) == 1000
        assert len(set(out)) == 1000

    def test_string_form(self):
        from uhura.core.snowflake import Snowflake

        g = Snowflake(worker_id=0)
        s = g.next_str()
        assert isinstance(s, str) and s.isdigit()

    def test_invalid_worker(self):
        import pytest

        from uhura.core.snowflake import Snowflake

        with pytest.raises(ValueError):
            Snowflake(worker_id=2000)
        with pytest.raises(ValueError):
            Snowflake(worker_id=-1)

    def test_bits_layout(self):
        """64 位结构：时间戳 41 + worker 10 + 序列 12。"""
        from uhura.core.snowflake import (
            EPOCH,
            SEQUENCE_BITS,
            WORKER_BITS,
            Snowflake,
        )

        g = Snowflake(worker_id=5)
        n = g.next_id()
        seq = n & ((1 << SEQUENCE_BITS) - 1)
        worker = (n >> SEQUENCE_BITS) & ((1 << WORKER_BITS) - 1)
        ts = (n >> (WORKER_BITS + SEQUENCE_BITS)) + EPOCH
        assert worker == 5
        assert seq < (1 << SEQUENCE_BITS)
        assert ts > EPOCH

    def test_fits_int64(self):
        from uhura.core.snowflake import Snowflake

        g = Snowflake(worker_id=1023)
        n = g.next_id()
        assert 0 < n < 2**63

    def test_default_worker_in_range(self):
        from uhura.core.snowflake import MAX_WORKER, default_worker_id

        assert 0 <= default_worker_id() <= MAX_WORKER

    def test_module_level_helpers(self):
        from uhura.core import snowflake

        a = snowflake.next_id()
        b = snowflake.next_id()
        assert b > a
        assert snowflake.next_str().isdigit()
