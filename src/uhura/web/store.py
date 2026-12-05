#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Web UI 的 SQLite 存储层。

三张表：

    jobs      每个提交的批量任务
    episodes  任务下每一集的状态与进度
    segments  ASR 实时输出的每一条字幕（用于回放）

只存基本类型，不涉及 ORM。写入由 worker 线程串行调用，
读取接口各自使用短连接。
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id            TEXT PRIMARY KEY,
    directory     TEXT NOT NULL,
    out_dir       TEXT NOT NULL,
    status        TEXT NOT NULL,
    created_at    REAL NOT NULL,
    cancelled     INTEGER NOT NULL DEFAULT 0,
    error         TEXT NOT NULL DEFAULT '',
    options       TEXT NOT NULL DEFAULT '{}',
    pid           INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS episodes (
    job_id        TEXT NOT NULL,
    name          TEXT NOT NULL,
    status        TEXT NOT NULL,
    stage         TEXT NOT NULL DEFAULT 'idle',
    percent       INTEGER NOT NULL DEFAULT 0,
    error         TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (job_id, name)
);

CREATE INDEX IF NOT EXISTS idx_episodes_job ON episodes(job_id);

CREATE TABLE IF NOT EXISTS segments (
    job_id        TEXT NOT NULL,
    episode       TEXT NOT NULL,
    start         REAL NOT NULL,
    end           REAL NOT NULL,
    text          TEXT NOT NULL,
    PRIMARY KEY (job_id, episode, start)
);

CREATE INDEX IF NOT EXISTS idx_segments_episode
    ON segments(job_id, episode, start);
"""


def _alive(pid: int) -> bool:
    """判断进程是否仍在运行。"""
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def migrate_legacy(path: Path) -> None:
    """把旧版数据库文件名迁移到新名字。

    早期 Web UI 用的是 ``.uhura-web.db``，后来与 CLI 共用，
    改名为 ``.uhura.db``。旧文件存在而新文件不存在时直接改名。

    Args:
        path: 新数据库路径。
    """
    old = path.with_name(".uhura-web.db")
    if path.exists() or not old.exists():
        return
    try:
        old.rename(path)
        for suffix in ("-wal", "-shm"):
            src = old.with_name(old.name + suffix)
            if src.exists():
                src.rename(path.with_name(path.name + suffix))
    except OSError:
        pass


class JobStore:
    """任务、进度与字幕的持久化存储。"""

    def __init__(self, path: Path):
        """建立存储。

        Args:
            path: 数据库文件路径，父目录会自动创建。
        """
        self.path = path
        self._db: sqlite3.Connection | None = None
        self._open()

    def _open(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(self.path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(SCHEMA)
        self._migrate()
        self._db.commit()

    def _migrate(self) -> None:
        """给旧库补上后来新增的列。"""
        assert self._db is not None
        cols = {
            r["name"]
            for r in self._db.execute("PRAGMA table_info(jobs)")
        }
        if "options" not in cols:
            self._db.execute(
                "ALTER TABLE jobs ADD COLUMN options TEXT NOT NULL "
                "DEFAULT '{}'"
            )
        if "pid" not in cols:
            self._db.execute(
                "ALTER TABLE jobs ADD COLUMN pid INTEGER NOT NULL "
                "DEFAULT 0"
            )

    @property
    def db(self) -> sqlite3.Connection:
        """数据库连接（惰性重连，防止被外部关闭）。"""
        if self._db is None:
            self._open()
        assert self._db is not None
        return self._db

    def close(self) -> None:
        """关闭连接。"""
        if self._db is not None:
            self._db.close()
            self._db = None

    # ---------- jobs ----------

    def snapshot_jobs(self) -> list[dict]:
        """读取全部任务及其单集，新的在前。"""
        rows = self.db.execute(
            "SELECT * FROM jobs ORDER BY created_at DESC"
        ).fetchall()
        if not rows:
            return []
        ep_rows = self.db.execute(
            "SELECT * FROM episodes ORDER BY rowid"
        ).fetchall()
        # 字幕条数直接统计 segments 表，保持与实际数据一致
        counts: dict[tuple[str, str], int] = {
            (r["job_id"], r["episode"]): r["n"]
            for r in self.db.execute(
                "SELECT job_id, episode, COUNT(*) AS n FROM segments "
                "GROUP BY job_id, episode"
            )
        }
        by_job: dict[str, list[dict]] = {}
        for r in ep_rows:
            ep = _episode_from_row(r)
            ep["segments"] = counts.get((r["job_id"], r["name"]), 0)
            by_job.setdefault(r["job_id"], []).append(ep)
        out = []
        for r in rows:
            job = _job_from_row(r)
            job["episodes"] = by_job.get(job["id"], [])
            job["total"] = len(job["episodes"])
            job["done"] = sum(
                1
                for e in job["episodes"]
                if e["status"] in ("done", "failed")
            )
            out.append(job)
        return out

    def save_job(self, job: dict) -> None:
        """写入或更新任务及全部单集（单事务）。"""
        db = self.db
        with db:
            db.execute(
                """
                INSERT INTO jobs
                    (id, directory, out_dir, status, created_at,
                     cancelled, error, options)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    directory=excluded.directory,
                    out_dir=excluded.out_dir,
                    status=excluded.status,
                    cancelled=excluded.cancelled,
                    error=excluded.error,
                    options=excluded.options
                """,
                (
                    job["id"],
                    job["directory"],
                    job["out_dir"],
                    job["status"],
                    job.get("created_at", time.time()),
                    1 if job.get("cancelled") else 0,
                    job.get("error", ""),
                    json.dumps(
                        job.get("options") or {}, ensure_ascii=False
                    ),
                ),
            )
            db.executemany(
                """
                INSERT INTO episodes
                    (job_id, name, status, stage, percent, error)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id, name) DO UPDATE SET
                    status=excluded.status,
                    stage=excluded.stage,
                    percent=excluded.percent,
                    error=excluded.error
                """,
                [
                    (
                        job["id"],
                        e["name"],
                        e["status"],
                        e.get("stage", "idle"),
                        e.get("percent", 0),
                        e.get("error", ""),
                    )
                    for e in job.get("episodes", [])
                ],
            )

    def mark_interrupted(self) -> int:
        """把所属进程已退出的未完成任务标记为失败。

        同机可能同时跑多个 CLI（或 CLI + Web）。只清理真正已经
        不存在进程留下的任务，避免误伤正在运行的其他任务。

        Returns:
            受影响的任务数。
        """
        db = self.db
        rows = db.execute(
            "SELECT id, pid FROM jobs WHERE status IN "
            "('pending', 'running')"
        ).fetchall()
        stale = [r["id"] for r in rows if not _alive(r["pid"])]
        if not stale:
            return 0
        marks = ",".join("?" * len(stale))
        with db:
            db.execute(
                f"""
                UPDATE jobs SET status='failed',
                    error='任务进程已退出'
                WHERE id IN ({marks})
                """,
                stale,
            )
            db.execute(
                f"""
                UPDATE episodes SET status='failed', stage='failed',
                    error='任务进程已退出'
                WHERE job_id IN ({marks})
                  AND status IN ('pending', 'running')
                """,
                stale,
            )
        return len(stale)

    def set_pid(self, job_id: str, pid: int) -> None:
        """记录提交该任务的进程号。"""
        with self.db:
            self.db.execute(
                "UPDATE jobs SET pid = ? WHERE id = ?", (pid, job_id)
            )

    # ---------- segments ----------

    def save_segments(
        self, job_id: str, episode: str, segs: list[dict]
    ) -> None:
        """批量写入字幕（同一时间点覆盖）。"""
        if not segs:
            return
        db = self.db
        with db:
            db.executemany(
                """
                INSERT INTO segments (job_id, episode, start, end, text)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(job_id, episode, start) DO UPDATE SET
                    end=excluded.end, text=excluded.text
                """,
                [
                    (
                        job_id,
                        episode,
                        float(s["start"]),
                        float(s["end"]),
                        s["text"],
                    )
                    for s in segs
                ],
            )

    def load_segments(self, job_id: str, episode: str) -> list[dict]:
        """读回某一集的字幕，按时间排序。"""
        rows = self.db.execute(
            """
            SELECT start, end, text FROM segments
            WHERE job_id = ? AND episode = ?
            ORDER BY start
            """,
            (job_id, episode),
        ).fetchall()
        return [
            {"start": r["start"], "end": r["end"], "text": r["text"]}
            for r in rows
        ]

    def segment_counts(self, job_id: str) -> dict[str, int]:
        """某一任务下每集已存储的字幕条数。"""
        rows = self.db.execute(
            """
            SELECT episode, COUNT(*) AS n FROM segments
            WHERE job_id = ? GROUP BY episode
            """,
            (job_id,),
        ).fetchall()
        return {r["episode"]: r["n"] for r in rows}


# ---------------- 行 → dict ----------------


def _job_from_row(r: sqlite3.Row) -> dict:
    try:
        options = json.loads(r["options"] or "{}")
    except (json.JSONDecodeError, IndexError):
        options = {}
    return {
        "id": r["id"],
        "directory": r["directory"],
        "out_dir": r["out_dir"],
        "status": r["status"],
        "created_at": r["created_at"],
        "cancelled": bool(r["cancelled"]),
        "error": r["error"],
        "options": options if isinstance(options, dict) else {},
        "episodes": [],
    }


def _episode_from_row(r: sqlite3.Row) -> dict:
    return {
        "job_id": r["job_id"],
        "name": r["name"],
        "status": r["status"],
        "stage": r["stage"],
        "percent": r["percent"],
        "error": r["error"],
    }
