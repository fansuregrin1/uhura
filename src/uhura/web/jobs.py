#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""后台任务管理。

单 worker 线程串行执行任务（ASR 独占 GPU），
通过事件队列向 SSE 订阅者广播进度。

持久化由 :class:`uhura.web.store.JobStore` 负责：
任务、单集进度和实时字幕都写入 SQLite，服务重启后仍可查看
历史任务并回放字幕。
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
from uhura.web.store import JobStore

# 字幕落盘节流：超过这么多条就写一次库
SEGMENT_FLUSH_COUNT = 50
# 或距上次写库超过这么多秒就写一次
SEGMENT_FLUSH_SECONDS = 2.0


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
    options: dict = field(default_factory=dict)
    """本任务的选项快照（只含与配置文件不同的项）。"""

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
        videos = files if files else collect_videos(target)
        if not videos:
            raise ValueError(f"没有找到视频文件: {target}")

        job = Job(
            id=uuid.uuid4().hex[:12],
            directory=target,
            out_dir=out_dir,
            videos=videos,
            options=dict(options or {}),
        )
        with self._lock:
            self._jobs[job.id] = job

        self._queue.put(job.id)
        self._publish(Event("job", job_dict(job)))
        self._save_job(job)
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
        job.status = JobStatus.RUNNING
        self._publish(Event("job", job_dict(job)))
        self._save_job(job)

        cfg = build_config(job.options)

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
        self._save_job(job)

        # 字幕缓冲：按条数或时间节流写库
        buffer: list[dict] = []
        last_flush = time.monotonic()

        def flush_segments(force: bool = False) -> None:
            nonlocal last_flush
            if not buffer:
                return
            now = time.monotonic()
            if (
                not force
                and len(buffer) < SEGMENT_FLUSH_COUNT
                and now - last_flush < SEGMENT_FLUSH_SECONDS
            ):
                return
            self._save_segments(job.id, name, buffer)
            ep.segments += len(buffer)
            buffer.clear()
            last_flush = now

        def on_progress(stage: str, percent: int) -> None:
            ep.stage = stage
            ep.percent = percent
            # 阶段变化时顺带落盘，保证进度不丢
            flush_segments(force=True)
            self._publish(Event("episode", episode_dict(job.id, ep)))
            self._save_job(job)

        def on_segment(seg: dict) -> None:
            buffer.append(seg)
            flush_segments()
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
                force=bool(job.options.get("force")),
                on_progress=on_progress,
                on_segment=on_segment,
            )
        except Exception as e:  # noqa: BLE001
            flush_segments(force=True)
            ep.status = JobStatus.FAILED
            ep.stage = "failed"
            ep.error = str(e)
            self._publish(Event("episode", episode_dict(job.id, ep)))
            self._save_job(job)
            return
        flush_segments(force=True)

        if ok:
            ep.status = JobStatus.DONE
            ep.stage = "done"
            ep.percent = 100
        else:
            ep.status = JobStatus.FAILED
            ep.stage = "failed"
            ep.error = "处理失败"

        self._publish(Event("episode", episode_dict(job.id, ep)))
        self._save_job(job)


# ---------------- 选项 → 配置 ----------------

# 选项键 → (Config 上的位置, 属性名)
_OPTION_TARGETS = {
    "asr_backend": ("asr", "backend"),
    "asr_model": ("asr", "model"),
    "language": ("asr", "language"),
    "translator_backend": ("translator", "backend"),
    "translator_model": ("translator", "model"),
    "target": ("translator", "target"),
    "glossary": ("translator", "glossary"),
    "batch_size": ("translator", "batch_size"),
    "render_srt": ("renderer", "srt"),
    "render_ass": ("renderer", "ass"),
}


def build_config(options: dict | None = None) -> config.Config:
    """读取配置文件，并套用任务级选项。

    Args:
        options: 任务选项快照。空值（空串/None）表示沿用配置文件，
            布尔项则总是覆盖。

    Returns:
        该任务专用的配置副本。
    """
    cfg = config.load_config()
    opts = options or {}
    for key, (section, attr) in _OPTION_TARGETS.items():
        if key not in opts:
            continue
        value = opts[key]
        if isinstance(value, str):
            value = value.strip()
            if not value:
                continue
        if value is None:
            continue
        setattr(getattr(cfg, section), attr, value)
    return cfg


# ---------------- 序列化 ----------------


def job_dict(job: Job) -> dict:
    """序列化 Job 为可 JSON 化的 dict。"""
    total = len(job.videos) or len(job.episodes)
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
        "created_at": job.created_at,
        "cancelled": job.cancelled,
        "error": job.error,
        "options": job.options,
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


def _job_from_dict(d: dict) -> Job:
    """从数据库读出的 dict 恢复 Job。

    恢复的任务只用于展示历史，不会重新入队执行。
    """
    episodes = {
        e["name"]: EpisodeState(
            name=e["name"],
            status=JobStatus(e["status"]),
            stage=e.get("stage", "idle"),
            percent=int(e.get("percent", 0)),
            error=e.get("error", ""),
            segments=int(e.get("segments", 0)),
        )
        for e in d.get("episodes", [])
    }
    return Job(
        id=d["id"],
        directory=Path(d["directory"]),
        out_dir=Path(d["out_dir"]),
        videos=[],
        status=JobStatus(d["status"]),
        episodes=episodes,
        created_at=float(d.get("created_at", time.time())),
        cancelled=bool(d.get("cancelled", False)),
        error=d.get("error", ""),
        options=d.get("options") or {},
    )
