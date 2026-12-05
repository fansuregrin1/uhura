#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""后台任务管理。

单 worker 线程串行执行任务（ASR 独占 GPU），
通过事件队列向 SSE 订阅者广播进度。
"""
from __future__ import annotations

import queue
import threading
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from uhura import config
from uhura.pipeline import collect_videos, process_one, video_stem


class JobStatus(Enum):
    """任务状态。"""

    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class EpisodeState:
    """单集进度。"""

    name: str
    status: JobStatus = JobStatus.PENDING
    stage: str = "idle"
    percent: int = 0
    error: str = ""
    segments: int = 0


@dataclass
class Job:
    """一个批量处理任务。"""

    id: str
    directory: Path
    out_dir: Path
    videos: list[Path]
    status: JobStatus = JobStatus.PENDING
    episodes: dict[str, EpisodeState] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    cancelled: bool = False
    error: str = ""

    def __post_init__(self):
        for v in self.videos:
            name = video_stem(v)
            self.episodes[name] = EpisodeState(name=name)


@dataclass
class Event:
    """推送给前端的事件。"""

    type: str           # job / episode / segment
    data: dict


class JobManager:
    """任务管理器：单 worker 串行执行。"""

    def __init__(self):
        self._jobs: dict[str, Job] = {}
        self._queue: queue.Queue[str] = queue.Queue()
        self._subscribers: list[queue.Queue[Event]] = []
        self._lock = threading.Lock()
        self._worker: threading.Thread | None = None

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

    # ---------- 任务操作 ----------

    def submit(self, directory: Path, out_dir: Path) -> Job:
        """提交任务。"""
        videos = collect_videos(directory)
        if not videos:
            raise ValueError(f"目录中没有视频文件: {directory}")

        job = Job(
            id=uuid.uuid4().hex[:12],
            directory=directory,
            out_dir=out_dir,
            videos=videos,
        )
        with self._lock:
            self._jobs[job.id] = job

        self._queue.put(job.id)
        self._publish(Event("job", job_dict(job)))
        return job

    def get(self, job_id: str) -> Job | None:
        """按 id 取任务。"""
        return self._jobs.get(job_id)

    def list_jobs(self) -> list[Job]:
        """全部任务，新的在前。"""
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

    def _run_job(self, job: Job) -> None:
        job.status = JobStatus.RUNNING
        self._publish(Event("job", job_dict(job)))

        cfg = config.load_config()

        for video in job.videos:
            if job.cancelled:
                break
            self._run_episode(job, video, cfg)

        if job.cancelled:
            job.status = JobStatus.CANCELLED
        elif any(
            e.status == JobStatus.FAILED for e in job.episodes.values()
        ):
            job.status = JobStatus.FAILED
        else:
            job.status = JobStatus.DONE

        self._publish(Event("job", job_dict(job)))

    def _run_episode(
        self, job: Job, video: Path, cfg: config.Config
    ) -> None:
        name = video_stem(video)
        ep = job.episodes[name]
        ep.status = JobStatus.RUNNING
        ep.stage = "asr"
        ep.percent = 0
        self._publish(Event("episode", episode_dict(job.id, ep)))

        def on_progress(stage: str, percent: int) -> None:
            ep.stage = stage
            ep.percent = percent
            self._publish(Event("episode", episode_dict(job.id, ep)))

        def on_segment(seg: dict) -> None:
            self._publish(Event("segment", {
                "job_id": job.id,
                "episode": name,
                **seg,
            }))

        try:
            ok = process_one(
                video,
                job.out_dir,
                cfg,
                on_progress=on_progress,
                on_segment=on_segment,
            )
        except Exception as e:  # noqa: BLE001
            ep.status = JobStatus.FAILED
            ep.stage = "failed"
            ep.error = str(e)
            self._publish(Event("episode", episode_dict(job.id, ep)))
            return

        if ok:
            ep.status = JobStatus.DONE
            ep.stage = "done"
            ep.percent = 100
        else:
            ep.status = JobStatus.FAILED
            ep.stage = "failed"
            ep.error = "处理失败"

        self._publish(Event("episode", episode_dict(job.id, ep)))


# ---------------- 序列化 ----------------


def job_dict(job: Job) -> dict:
    """序列化 Job 为可 JSON 化的 dict。"""
    total = len(job.videos)
    done = sum(
        1
        for e in job.episodes.values()
        if e.status in (JobStatus.DONE, JobStatus.FAILED)
    )
    return {
        "id": job.id,
        "directory": str(job.directory),
        "out_dir": str(job.out_dir),
        "status": job.status.value,
        "total": total,
        "done": done,
        "cancelled": job.cancelled,
        "error": job.error,
        "episodes": [
            episode_dict(job.id, e) for e in job.episodes.values()
        ],
    }


def episode_dict(job_id: str, ep: EpisodeState) -> dict:
    """序列化单集状态。"""
    return {
        "job_id": job_id,
        "name": ep.name,
        "status": ep.status.value,
        "stage": ep.stage,
        "percent": ep.percent,
        "error": ep.error,
        "segments": ep.segments,
    }
