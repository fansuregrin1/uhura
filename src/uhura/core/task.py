#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""任务模型与执行器。

CLI 与 Web UI 共用：把一批视频当作一个「任务」处理，并通过
:class:`uhura.core.store.JobStore` 记录进度与实时字幕。

本模块不依赖 FastAPI，只用标准库与流水线本身。
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Callable

from uhura import config
from uhura.core.naming import video_stem
from uhura.core.snowflake import next_str
from uhura.core.pipeline import process_one
from uhura.core.store import JobStore
from uhura.core.video import collect_videos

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
    key: str = field(default_factory=next_str)
    """单集业务 key（雪花 ID），字幕按它关联。"""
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
        # 只补齐缺失的单集；已有状态（如从库中恢复）不能被覆盖
        for v in self.videos:
            name = video_stem(v)
            self.episodes.setdefault(name, EpisodeState(name=name))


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


def build_config(
    options: dict | None = None,
    config_path: Path | None = None,
) -> config.Config:
    """读取配置文件，并套用任务级选项。

    Args:
        options: 任务选项快照。空字符串/None 表示沿用配置文件，
            布尔项则总是覆盖。
        config_path: 指定配置文件；None 表示按默认规则查找。

    Returns:
        该任务专用的配置副本。
    """
    cfg = config.load_config(config_path)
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


# ---------------- 任务创建 ----------------


def make_job(
    target: Path,
    out_dir: Path,
    files: list[Path] | None = None,
    options: dict | None = None,
) -> Job:
    """建立一个待执行的任务。

    Args:
        target: 视频或目录。
        out_dir: 输出目录。
        files: 明确指定的视频；None 时从 target 递归收集。
        options: 选项快照。

    Raises:
        ValueError: 没有可处理的视频。
    """
    videos = files if files else collect_videos(target)
    if not videos:
        raise ValueError(f"没有找到视频文件: {target}")
    return Job(
        id=next_str(),
        directory=target,
        out_dir=out_dir,
        videos=videos,
        options=dict(options or {}),
    )


# ---------------- 执行 ----------------

ProgressFn = Callable[[Job, EpisodeState], None]
SegmentFn = Callable[[Job, str, dict], None]
CancelFn = Callable[[], bool]


class JobRunner:
    """执行任务并把状态写入存储。"""

    def __init__(
        self,
        store: JobStore | None = None,
        on_progress: ProgressFn | None = None,
        on_segment: SegmentFn | None = None,
        should_cancel: CancelFn | None = None,
        config_path: Path | None = None,
        save_segments: bool = True,
    ):
        """初始化执行器。

        Args:
            store: 持久化存储；None 表示只跑不记录。
            on_progress: 每次单集状态变化后的回调。
            on_segment: 每收到一条 ASR 字幕时的回调。
            should_cancel: 返回 True 时在下一集之前停止。
            config_path: 指定配置文件路径。
            save_segments: 是否把字幕写入存储（回放用）。
        """
        self.store = store
        self.on_progress = on_progress
        self.on_segment = on_segment
        self.should_cancel = should_cancel
        self.config_path = config_path
        self.save_segments = save_segments

    def _save_job(self, job: Job) -> None:
        """把任务状态写库。"""
        if self.store is None:
            return
        try:
            self.store.save_job(job_dict(job))
        except Exception:  # noqa: BLE001  落盘失败不影响处理
            pass

    def _publish(self, job: Job, ep: EpisodeState) -> None:
        if self.on_progress is not None:
            self.on_progress(job, ep)

    def segment_count(self, job: Job, name: str) -> int:
        """某一集已保存的字幕条数。"""
        if self.store is None:
            return job.episodes[name].segments
        try:
            return self.store.segment_counts(job.id).get(name, 0)
        except Exception:  # noqa: BLE001
            return job.episodes[name].segments

    def run(self, job: Job) -> Job:
        """执行任务，返回更新后的 job。"""
        job.status = JobStatus.RUNNING
        self._save_job(job)

        cfg = build_config(job.options, self.config_path)

        for video in job.videos:
            if self.should_cancel is not None and self.should_cancel():
                job.cancelled = True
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

        return self.finalize(job)

    def _run_episode(
        self, job: Job, video: Path, cfg: config.Config
    ) -> None:
        name = video_stem(video)
        ep = job.episodes[name]
        ep.status = JobStatus.RUNNING
        ep.stage = "asr"
        ep.percent = 0
        self._publish(job, ep)
        self._save_job(job)

        buffer: list[dict] = []
        last_flush = time.monotonic()
        lock = threading.Lock()

        def flush(force: bool = False) -> None:
            nonlocal last_flush
            with lock:
                if not buffer:
                    return
                now = time.monotonic()
                if (
                    not force
                    and len(buffer) < SEGMENT_FLUSH_COUNT
                    and now - last_flush < SEGMENT_FLUSH_SECONDS
                ):
                    return
                if self.store is not None and self.save_segments:
                    try:
                        self.store.save_segments(job.id, name, buffer)
                    except Exception:  # noqa: BLE001
                        pass
                # 无论是否写库都累计条数，供界面/CLI 展示
                ep.segments += len(buffer)
                buffer.clear()
                last_flush = now

        def on_progress(stage: str, percent: int) -> None:
            ep.stage = stage
            ep.percent = percent
            flush(force=True)
            self._publish(job, ep)
            self._save_job(job)

        def on_segment(seg: dict) -> None:
            buffer.append(seg)
            flush()
            if self.on_segment is not None:
                self.on_segment(job, name, seg)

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
            flush(force=True)
            ep.status = JobStatus.FAILED
            ep.stage = "failed"
            ep.error = str(e)
            self._finish_episode(job, ep)
            return
        flush(force=True)

        if ok:
            ep.status = JobStatus.DONE
            ep.stage = "done"
            ep.percent = 100
        else:
            ep.status = JobStatus.FAILED
            ep.stage = "failed"
            ep.error = "处理失败"

        self._finish_episode(job, ep)

    def _finish_episode(self, job: Job, ep: EpisodeState) -> None:
        self._publish(job, ep)
        self._save_job(job)

    def finalize(self, job: Job) -> Job:
        """跑完后落盘（字幕条数已在 flush 时累计）。"""
        self._save_job(job)
        return job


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
        "id": ep.key,
        "job_id": job_id,
        "name": ep.name,
        "status": ep.status.value,
        "stage": ep.stage,
        "percent": ep.percent,
        "error": ep.error,
        "segments": ep.segments,
    }


def job_from_dict(d: dict) -> Job:
    """从存储读出的 dict 恢复 Job。

    恢复的任务只用于展示历史，不会重新入队执行。
    """
    episodes = {
        e["name"]: EpisodeState(
            name=e["name"],
            key=e.get("id", ""),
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
