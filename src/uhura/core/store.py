#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""任务记录的 SQLite 存储层（CLI 与 Web UI 共用）。

三张表：

    jobs      每个提交的批量任务
    episodes  任务下每一集的状态与进度
    segments  ASR 实时输出的每一条字幕（用于回放）

约定：

    - 每张表都有自增 ``id`` 作物理主键
    - 业务 key 为雪花 ID，存为 SQLite INTEGER（64 位有符号）
    - 表间关联使用业务 key：episodes.job_id、segments.episode_id
    - 对外（dict / JSON / URL）一律用字符串表示业务 key，
      因为 64 位整数超出 JavaScript 安全整数范围

写入由执行任务的进程/线程串行调用，读取接口各自使用短连接。
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path

SCHEMA = """
-- 所有表都有自增 id 作物理主键；业务 key 为雪花 ID（INTEGER）。
-- 表间关联一律使用业务 key。

CREATE TABLE IF NOT EXISTS jobs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id        INTEGER NOT NULL UNIQUE,   -- 雪花 ID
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
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    episode_id    INTEGER NOT NULL UNIQUE,   -- 雪花 ID
    job_id        INTEGER NOT NULL REFERENCES jobs(job_id),
    name          TEXT NOT NULL,             -- 集名（视频文件名）
    status        TEXT NOT NULL,
    stage         TEXT NOT NULL DEFAULT 'idle',
    percent       INTEGER NOT NULL DEFAULT 0,
    error         TEXT NOT NULL DEFAULT '',
    UNIQUE (job_id, name)
);

CREATE INDEX IF NOT EXISTS idx_episodes_job ON episodes(job_id);

-- 字幕只引用单集业务 key，避免每行都重复存一长串视频名
CREATE TABLE IF NOT EXISTS segments (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    episode_id    INTEGER NOT NULL REFERENCES episodes(episode_id),
    start         REAL NOT NULL,
    end           REAL NOT NULL,
    text          TEXT NOT NULL,
    UNIQUE (episode_id, start)
);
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


def to_key(value: str | int) -> int:
    """字符串业务 key → 入库用的 64 位整数。"""
    return int(value)


def from_key(value: int | str) -> str:
    """出库的 64 位整数 → 字符串业务 key。"""
    return str(value)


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
        """检查表结构，旧版本数据库直接报错提示重建。"""
        assert self._db is not None
        rows = self._db.execute("PRAGMA table_info(jobs)").fetchall()
        cols = {r["name"]: r["type"] for r in rows}
        # 业务 key 由 job_key(TEXT) 改为 job_id(INTEGER)
        if cols and cols.get("job_id", "").upper() != "INTEGER":
            raise RuntimeError(
                f"数据库结构已更新，请删除后重试: {self.path}\n"
                "（删除后历史任务记录会丢失）"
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
            "SELECT * FROM episodes ORDER BY id"
        ).fetchall()
        # 字幕条数直接统计 segments 表，保持与实际数据一致
        counts: dict[int, int] = {
            r["episode_id"]: r["n"]
            for r in self.db.execute(
                "SELECT episode_id, COUNT(*) AS n FROM segments "
                "GROUP BY episode_id"
            )
        }
        by_job: dict[int, list[dict]] = {}
        for r in ep_rows:
            ep = _episode_from_row(r)
            ep["segments"] = counts.get(r["episode_id"], 0)
            by_job.setdefault(r["job_id"], []).append(ep)
        out = []
        for r in rows:
            job = _job_from_row(r)
            job["episodes"] = by_job.get(r["job_id"], [])
            job["total"] = len(job["episodes"])
            job["done"] = sum(
                1
                for e in job["episodes"]
                if e["status"] in ("done", "failed")
            )
            out.append(job)
        return out

    def _stable_episode_id(self, job_id: str, ep: dict) -> str:
        """取单集的业务 key。

        同一任务下同名集已存在时沿用库里的 episode_id，避免重新
        提交任务后单集换了 key、已保存的字幕与之失联。
        """
        row = self.db.execute(
            "SELECT episode_id FROM episodes WHERE job_id = ? AND name = ?",
            (to_key(job_id), ep["name"]),
        ).fetchone()
        if row is not None:
            return str(row["episode_id"])
        return ep["id"]

    def save_job(self, job: dict) -> None:
        """写入或更新任务及全部单集（单事务）。"""
        db = self.db
        with db:
            db.execute(
                """
                INSERT INTO jobs
                    (job_id, directory, out_dir, status, created_at,
                     cancelled, error, options)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    directory=excluded.directory,
                    out_dir=excluded.out_dir,
                    status=excluded.status,
                    cancelled=excluded.cancelled,
                    error=excluded.error,
                    options=excluded.options
                """,
                (
                    to_key(job["id"]),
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
                    (episode_id, job_id, name, status, stage,
                     percent, error)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id, name) DO UPDATE SET
                    status=excluded.status,
                    stage=excluded.stage,
                    percent=excluded.percent,
                    error=excluded.error
                """,
                [
                    (
                        to_key(self._stable_episode_id(
                            job["id"], e
                        )),
                        to_key(job["id"]),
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
            "SELECT job_id, pid FROM jobs WHERE status IN "
            "('pending', 'running')"
        ).fetchall()
        stale = [r["job_id"] for r in rows if not _alive(r["pid"])]
        if not stale:
            return 0
        marks = ",".join("?" * len(stale))
        with db:
            db.execute(
                f"""
                UPDATE jobs SET status='failed',
                    error='任务进程已退出'
                WHERE job_id IN ({marks})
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
                "UPDATE jobs SET pid = ? WHERE job_id = ?",
                (pid, to_key(job_id)),
            )

    # ---------- segments ----------

    def _episode_id(self, job_id: str, episode: str) -> int | None:
        """按任务业务 key 与单集名查单集业务 key。"""
        row = self.db.execute(
            "SELECT episode_id FROM episodes "
            "WHERE job_id = ? AND name = ?",
            (to_key(job_id), episode),
        ).fetchone()
        return row["episode_id"] if row is not None else None

    def save_segments(
        self, job_id: str, episode: str, segs: list[dict]
    ) -> None:
        """批量写入字幕（同一时间点覆盖）。"""
        if not segs:
            return
        ep_id = self._episode_id(job_id, episode)
        if ep_id is None:
            return
        db = self.db
        with db:
            db.executemany(
                """
                INSERT INTO segments (episode_id, start, end, text)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(episode_id, start) DO UPDATE SET
                    end=excluded.end, text=excluded.text
                """,
                [
                    (
                        ep_id,
                        float(s["start"]),
                        float(s["end"]),
                        s["text"],
                    )
                    for s in segs
                ],
            )

    def load_segments(self, job_id: str, episode: str) -> list[dict]:
        """读回某一集的字幕，按时间排序。"""
        ep_id = self._episode_id(job_id, episode)
        if ep_id is None:
            return []
        rows = self.db.execute(
            """
            SELECT start, end, text FROM segments
            WHERE episode_id = ?
            ORDER BY start
            """,
            (ep_id,),
        ).fetchall()
        return [
            {"start": r["start"], "end": r["end"], "text": r["text"]}
            for r in rows
        ]

    def segment_counts(self, job_id: str) -> dict[str, int]:
        """某一任务下每集已存储的字幕条数（键为单集名）。"""
        rows = self.db.execute(
            """
            SELECT e.name AS name, COUNT(s.id) AS n
            FROM episodes e
            LEFT JOIN segments s ON s.episode_id = e.episode_id
            WHERE e.job_id = ?
            GROUP BY e.episode_id
            """,
            (to_key(job_id),),
        ).fetchall()
        return {r["name"]: r["n"] for r in rows}


# ---------------- 行 → dict ----------------


def _job_from_row(r: sqlite3.Row) -> dict:
    try:
        options = json.loads(r["options"] or "{}")
    except (json.JSONDecodeError, IndexError):
        options = {}
    return {
        "id": from_key(r["job_id"]),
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
        "id": from_key(r["episode_id"]),
        "job_id": from_key(r["job_id"]),
        "name": r["name"],
        "status": r["status"],
        "stage": r["stage"],
        "percent": r["percent"],
        "error": r["error"],
    }
