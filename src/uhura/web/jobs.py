#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Web 端的后台任务管理。

单 worker 线程串行执行任务（ASR 独占 GPU），通过事件队列向
SSE 订阅者广播进度。

任务模型与执行逻辑在 :mod:`uhura.core.task`，与 CLI 共用；
本模块只负责线程调度、事件广播和取消。
"""
from __future__ import annotations

import os
import queue
import threading
from dataclasses import dataclass
from pathlib import Path

from uhura.core.task import (  # noqa: F401  对外保持原有导入路径
    Job,
    JobRunner,
    JobStatus,
    EpisodeState,
    build_config,
    episode_dict,
    job_dict,
    job_from_dict as _job_from_dict,
    make_job,
)
from uhura.core.store import JobStore


@dataclass
class Event:
    """推送给前端的事件。"""

    type: str           # job / episode / segment
    data: dict


class JobManager:
    """任务管理器：单 worker 串行执行。"""

    def __init__(self, db_path: Path | None = None):
        """建立管理器。

        Args:
            db_path: SQLite 数据库路径。重启后历史任务仍可在
                界面查看，进程外的旧任务会被标记为中断。
                None 表示只存在内存里，不落盘。
        """
        self._jobs: dict[str, Job] = {}
        self._queue: queue.Queue[str] = queue.Queue()
        self._subscribers: list[queue.Queue[Event]] = []
        self._lock = threading.Lock()
        self._worker: threading.Thread | None = None
        self._store = JobStore(db_path) if db_path is not None else None
        if self._store is not None:
            self._load()

    # ---------- 生命周期 ----------

    def start(self) -> None:
        """启动 worker 线程（幂等）。"""
        if self._worker is None:
            self._worker = threading.Thread(
                target=self._run_loop,
                daemon=True,
                name="uhura-worker",
            )
            self._worker.start()

    # ---------- 事件订阅 ----------

    def subscribe(self) -> queue.Queue[Event]:
        """注册订阅者，返回其队列。"""
        q: queue.Queue[Event] = queue.Queue(maxsize=1000)
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[Event]) -> None:
        """取消订阅。"""
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def _publish(self, event: Event) -> None:
        """广播事件（订阅者已满则丢弃）。"""
        with self._lock:
            subs = list(self._subscribers)
        for q in subs:
            try:
                q.put_nowait(event)
            except queue.Full:
                pass

    # ---------- 持久化 ----------

    def _load(self) -> None:
        """从数据库恢复任务列表。"""
        assert self._store is not None
        try:
            self._store.mark_interrupted()
            for d in self._store.snapshot_jobs():
                job = _job_from_dict(d)
                self._jobs[job.id] = job
        except Exception:  # noqa: BLE001  数据库损坏不应阻止启动
            pass

    def _save_job(self, job: Job) -> None:
        """把单个任务写库。"""
        if self._store is None:
            return
        try:
            self._store.save_job(job_dict(job))
        except Exception:  # noqa: BLE001  落盘失败不影响处理
            pass

    def _save_segments(
        self, job_id: str, episode: str, segs: list[dict]
    ) -> None:
        """把一批字幕写库。"""
        if self._store is None:
            return
        try:
            self._store.save_segments(job_id, episode, segs)
        except Exception:  # noqa: BLE001
            pass

    def segments(self, job_id: str, episode: str) -> list[dict]:
        """读取某一集已保存的字幕（供界面回放）。"""
        if self._store is None:
            return []
        try:
            return self._store.load_segments(job_id, episode)
        except Exception:  # noqa: BLE001
            return []

    # ---------- 任务操作 ----------

    def submit(
        self,
        target: Path,
        out_dir: Path,
        files: list[Path] | None = None,
        options: dict | None = None,
    ) -> Job:
        """提交任务。

        Args:
            target: 目标路径，用于任务展示和术语表定位。
            out_dir: 输出目录。
            files: 明确指定的视频文件列表；为 None 时从 target
                递归收集（target 可以是单个视频或目录）。
            options: 本任务的选项快照，覆盖配置文件中的对应项。

        Raises:
            ValueError: 没有可处理的视频。
        """
        job = make_job(target, out_dir, files=files, options=options)
        with self._lock:
            self._jobs[job.id] = job

        self._queue.put(job.id)
        self._publish(Event("job", job_dict(job)))
        self._save_job(job)
        if self._store is not None:
            try:
                self._store.set_pid(job.id, os.getpid())
            except Exception:  # noqa: BLE001
                pass
        return job

    def _snapshot(self) -> list[dict]:
        """任务列表快照：库里的为准，叠加本进程内正在跑的任务。

        别的进程（CLI 或多个 Web）会直接写库，本进程内存里看不到
        它们的进度；因此每次读取都回源数据库，保证界面能看到
        所有进程的最新状态。
        """
        rows: dict[str, dict] = {}
        if self._store is not None:
            try:
                for d in self._store.snapshot_jobs():
                    rows[d["id"]] = d
            except Exception:  # noqa: BLE001  读库失败时退回内存
                pass
        # 本进程内刚提交、可能还没落到库里的任务
        for job in self._jobs.values():
            rows.setdefault(job.id, job_dict(job))
        return sorted(
            rows.values(),
            key=lambda d: d.get("created_at", 0),
            reverse=True,
        )

    def get_dict(self, job_id: str) -> dict | None:
        """按 id 取任务的序列化结果（回源数据库）。"""
        for d in self._snapshot():
            if d["id"] == job_id:
                return d
        return None

    def get(self, job_id: str) -> Job | None:
        """按 id 取内存中的任务（仅本进程提交的任务）。"""
        return self._jobs.get(job_id)

    def list_job_dicts(self) -> list[dict]:
        """全部任务（数据库 + 内存），新的在前。"""
        return self._snapshot()

    def list_jobs(self) -> list[Job]:
        """内存中的任务，新的在前（仅本进程）。"""
        return sorted(
            self._jobs.values(), key=lambda j: j.created_at, reverse=True
        )

    def cancel(self, job_id: str) -> bool:
        """取消任务：当前集跑完后停止。"""
        job = self._jobs.get(job_id)
        if not job or job.status in (
            JobStatus.DONE, JobStatus.FAILED, JobStatus.CANCELLED
        ):
            return False
        job.cancelled = True
        self._publish(Event("job", job_dict(job)))
        self._save_job(job)
        return True

    # ---------- worker ----------

    def _run_loop(self) -> None:
        while True:
            job_id = self._queue.get()
            job = self._jobs.get(job_id)
            if job is None:
                continue
            try:
                self._run_job(job)
            except Exception as e:  # noqa: BLE001
                job.status = JobStatus.FAILED
                job.error = str(e)
                self._publish(Event("job", job_dict(job)))
            self._save_job(job)

    def _run_job(self, job: Job) -> None:
        self._publish(Event("job", job_dict(job)))

        runner = JobRunner(
            store=self._store,
            on_progress=self._on_progress,
            on_segment=self._on_segment,
            should_cancel=lambda: job.cancelled,
        )
        runner.run(job)

        # 跑完后从库里补回每集字幕条数
        for ep in job.episodes.values():
            ep.segments = runner.segment_count(job, ep.name)
        self._publish(Event("job", job_dict(job)))

    def _on_progress(self, job: Job, ep: EpisodeState) -> None:
        self._publish(Event("episode", episode_dict(job.id, ep)))

    def _on_segment(self, job: Job, name: str, seg: dict) -> None:
        self._publish(Event("segment", {
            "job_id": job.id,
            "episode": name,
            **seg,
        }))
