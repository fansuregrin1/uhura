#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FastAPI 应用：REST + SSE。

路由：
    GET  /                   Web UI
    GET  /api/jobs           任务列表
    POST /api/jobs           提交任务
    POST /api/jobs/{id}/cancel  取消任务
    GET  /api/stream         SSE 事件流
    GET  /api/browse        浏览目录
    GET  /api/config         读取配置
    PUT  /api/config         写入配置
"""
from __future__ import annotations

import asyncio
import json
import queue
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from uhura import config as uhura_config
from uhura.pipeline import VIDEO_EXT
from uhura.web.jobs import JobManager, job_dict

STATIC_DIR = Path(__file__).parent / "static"


# ---------------- 请求模型 ----------------


class SubmitRequest(BaseModel):
    """提交任务请求。"""

    directory: str
    out_dir: str = "out"


class ConfigUpdate(BaseModel):
    """配置更新请求（整体替换为 TOML 文本）。"""

    toml: str


# ---------------- 应用工厂 ----------------


def create_app(
    host: str = "127.0.0.1",
    port: int = 20230,
) -> FastAPI:
    """建立 FastAPI 应用。

    Args:
        host: 监听地址（仅用于显示）。
        port: 监听端口（仅用于显示）。

    Returns:
        FastAPI 实例。
    """
    app = FastAPI(title="uhura", version="0.1.0")
    manager = JobManager()
    manager.start()

    app.state.manager = manager
    app.state.host = host
    app.state.port = port

    # ---------------- 静态资源 ----------------

    if STATIC_DIR.is_dir():
        app.mount(
            "/static",
            StaticFiles(directory=str(STATIC_DIR)),
            name="static",
        )

    @app.get("/")
    def index():
        """返回 Web UI 页面。"""
        p = STATIC_DIR / "index.html"
        if not p.exists():
            return {"error": "Web UI 资源缺失"}
        return FileResponse(p)

    # ---------------- 任务 API ----------------

    @app.get("/api/jobs")
    def list_jobs():
        """任务列表（新的在前）。"""
        return [job_dict(j) for j in manager.list_jobs()]

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str):
        """单个任务详情。"""
        job = manager.get(job_id)
        if not job:
            raise HTTPException(404, "任务不存在")
        return job_dict(job)

    @app.post("/api/jobs")
    def submit(req: SubmitRequest):
        """提交任务。"""
        directory = Path(req.directory).expanduser()
        if not directory.exists():
            raise HTTPException(400, f"目录不存在: {directory}")
        if not directory.is_dir():
            raise HTTPException(400, f"不是目录: {directory}")

        out_dir = Path(req.out_dir).expanduser()
        try:
            job = manager.submit(directory, out_dir)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        return job_dict(job)

    @app.post("/api/jobs/{job_id}/cancel")
    def cancel(job_id: str):
        """取消任务。"""
        if not manager.cancel(job_id):
            raise HTTPException(409, "任务无法取消")
        return {"ok": True}

    # ---------------- SSE ----------------

    @app.get("/api/stream")
    def stream():
        """SSE 事件流。"""

        async def gen():
            q = manager.subscribe()
            try:
                # 先推一次当前状态，让新连接拿到快照
                for job in manager.list_jobs():
                    payload = json.dumps(
                        {"type": "job", "data": job_dict(job)},
                        ensure_ascii=False,
                    )
                    yield f"data: {payload}\n\n"

                while True:
                    try:
                        event = await asyncio.to_thread(
                            q.get, True, 15.0
                        )
                    except queue.Empty:
                        # 心跳，保持连接
                        yield ": ping\n\n"
                        continue

                    payload = json.dumps(
                        {"type": event.type, "data": event.data},
                        ensure_ascii=False,
                    )
                    yield f"data: {payload}\n\n"
            finally:
                manager.unsubscribe(q)

        return StreamingResponse(
            gen(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
                "Connection": "keep-alive",
            },
        )

    # ---------------- 文件浏览 ----------------

    @app.get("/api/browse")
    def browse(path: str = Query(default="~")):
        """列出目录内容。

        Args:
            path: 目录路径，默认用户主目录。

        Returns:
            {"path": 绝对路径, "parent": 上级路径或 null,
             "dirs": [{name, path}], "videos": [{name, path}]}
        """
        p = Path(path).expanduser()
        if not p.exists():
            raise HTTPException(404, f"路径不存在: {p}")
        if not p.is_dir():
            raise HTTPException(400, f"不是目录: {p}")

        p = p.resolve()
        dirs, videos = [], []
        try:
            for child in sorted(p.iterdir()):
                if child.name.startswith("."):
                    continue
                try:
                    if child.is_dir():
                        dirs.append({
                            "name": child.name,
                            "path": str(child),
                        })
                    elif child.suffix.lower() in VIDEO_EXT:
                        videos.append({
                            "name": child.name,
                            "path": str(child),
                            "size": child.stat().st_size,
                        })
                except OSError:
                    continue
        except PermissionError as e:
            raise HTTPException(403, f"无权限读取: {p}") from e

        parent = str(p.parent) if p.parent != p else None
        return {
            "path": str(p),
            "parent": parent,
            "dirs": dirs,
            "videos": videos,
        }

    # ---------------- 配置 ----------------

    @app.get("/api/config")
    def get_config():
        """读取当前配置（TOML 文本）。"""
        cfg = uhura_config.load_config()
        if cfg.source and cfg.source.exists():
            return {
                "path": str(cfg.source),
                "toml": cfg.source.read_text(encoding="utf-8"),
            }
        return {"path": None, "toml": ""}

    @app.put("/api/config")
    def put_config(req: ConfigUpdate):
        """写入配置文件。"""
        import tomllib

        try:
            tomllib.loads(req.toml)
        except tomllib.TOMLDecodeError as e:
            raise HTTPException(400, f"TOML 格式错误: {e}") from e

        cfg = uhura_config.load_config()
        target = cfg.source or (
            Path.cwd() / uhura_config.CONFIG_NAME
        )
        target.write_text(req.toml, encoding="utf-8")
        return {"ok": True, "path": str(target)}

    return app
