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
from uhura.core.registry import (
    ASR_REGISTRY,
    TRANSLATOR_REGISTRY,
    names,
)
from uhura.core.video import VIDEO_EXT
from uhura.web.jobs import JobManager, job_dict

STATIC_DIR = Path(__file__).parent / "static"
PROJECT_ROOT = Path(__file__).resolve().parents[3]

# 任务数据库位置：优先放配置目录（$UHURA_CONFIG 所在目录，
# 即项目根或用户主目录），否则放项目根；都没有再退回用户主目录。
_cfg = uhura_config.find_config()
if _cfg is not None:
    JOB_DB_PATH = _cfg.resolve().parent / ".uhura.db"
elif (PROJECT_ROOT / "pyproject.toml").exists():
    JOB_DB_PATH = PROJECT_ROOT / ".uhura.db"
else:
    JOB_DB_PATH = Path.home() / ".uhura.db"

# 任务的默认输出目录：项目根下的 out（与 CLI 默认一致，
# 但为绝对路径，便于界面展示和跨 cwd 追踪）。
DEFAULT_OUT_DIR = PROJECT_ROOT / "out"


# ---------------- 请求模型 ----------------


class JobOptions(BaseModel):
    """单个任务的选项，覆盖配置文件中的对应项。

    字符串为空表示沿用配置文件；render_* / force 总是生效。
    """

    asr_backend: str = ""
    asr_model: str = ""
    language: str = ""
    translator_backend: str = ""
    translator_model: str = ""
    target: str = ""
    glossary: str = ""
    batch_size: int | None = None
    render_srt: bool = True
    render_ass: bool = True
    force: bool = False


class SubmitRequest(BaseModel):
    """提交任务请求。"""

    # 兼容既有字段名：可以是目录，也可以是单个视频文件
    directory: str
    out_dir: str = ""
    # 目录模式下只处理这些文件（为空则处理整个目录）
    files: list[str] = []
    options: JobOptions = JobOptions()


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
    manager = JobManager(db_path=JOB_DB_PATH)
    manager.start()

    app.state.manager = manager
    app.state.host = host
    app.state.port = port

    # ---------------- 静态资源 ----------------

    class NoCacheStatic(StaticFiles):
        """禁止浏览器缓存静态资源。

        Web UI 直接改源码后刷新即可生效，无需清缓存。
        """

        async def get_response(self, path, scope):
            resp = await super().get_response(path, scope)
            resp.headers["Cache-Control"] = "no-store"
            return resp

    if STATIC_DIR.is_dir():
        app.mount(
            "/static",
            NoCacheStatic(directory=str(STATIC_DIR)),
            name="static",
        )

    @app.get("/")
    def index():
        """返回 Web UI 页面。"""
        p = STATIC_DIR / "index.html"
        if not p.exists():
            return {"error": "Web UI 资源缺失"}
        return FileResponse(
            p, headers={"Cache-Control": "no-store"}
        )

    # ---------------- 任务 API ----------------

    @app.get("/api/jobs")
    def list_jobs():
        """任务列表（新的在前）。"""
        return manager.list_job_dicts()

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str):
        """单个任务详情。"""
        data = manager.get_dict(job_id)
        if not data:
            raise HTTPException(404, "任务不存在")
        return data

    @app.post("/api/jobs")
    def submit(req: SubmitRequest):
        """提交任务。

        req.directory 可以是目录（递归处理其中的视频）或单个
        视频文件；目录模式下 req.files 非空时只处理这些文件。
        """
        target = Path(req.directory).expanduser()
        if not target.exists():
            raise HTTPException(400, f"路径不存在: {target}")

        def _check_video(p: Path) -> Path:
            if not p.is_file():
                raise HTTPException(400, f"文件不存在: {p}")
            if p.suffix.lower() not in VIDEO_EXT:
                raise HTTPException(400, f"不是支持的视频文件: {p}")
            return p.resolve()

        files: list[Path] = []
        if target.is_file():
            if req.files:
                raise HTTPException(
                    400, "请选择目录或单个视频文件，不能同时指定"
                )
            parent = target.parent.resolve()
            files = [_check_video(target)]
        else:
            parent = target.resolve()
            for f in req.files:
                p = _check_video(Path(f).expanduser())
                if not p.is_relative_to(parent):
                    raise HTTPException(
                        400, f"文件不在所选目录内: {p}"
                    )
                files.append(p)

        out_dir = Path(req.out_dir.strip() or DEFAULT_OUT_DIR).expanduser()
        if not out_dir.is_absolute():
            out_dir = PROJECT_ROOT / out_dir
        options = req.options.model_dump()
        try:
            job = manager.submit(
                parent,
                out_dir,
                files=files or None,
                options=options,
            )
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        return job_dict(job)

    @app.get("/api/options")
    def get_options():
        """下拉候选项与配置文件里的当前值。"""
        cfg = uhura_config.load_config()

        # 本地模型：扫描项目 models/ 下的目录
        models = []
        models_dir = PROJECT_ROOT / "models"
        if models_dir.is_dir():
            models = sorted(
                p.name for p in models_dir.iterdir() if p.is_dir()
            )
        if cfg.asr.model and cfg.asr.model not in models:
            models.insert(0, cfg.asr.model)

        # 术语表：扫描 glossaries/ 下的子目录
        glossaries = []
        gdir = PROJECT_ROOT / "glossaries"
        if gdir.is_dir():
            glossaries = sorted(
                p.name for p in gdir.iterdir() if p.is_dir()
            )

        return {
            "asr_backends": names(ASR_REGISTRY),
            "translator_backends": names(TRANSLATOR_REGISTRY),
            "asr_models": models,
            "translator_models": [
                "deepseek-chat",
                "deepseek-reasoner",
            ],
            "languages": [
                "en", "zh", "ja", "ko", "fr", "de", "es", "ru",
                "it", "pt",
            ],
            "targets": [
                "zh-Hans", "zh-Hant", "en", "ja", "ko",
                "fr", "de", "es",
            ],
            "glossaries": glossaries,
            "defaults": {
                "asr_backend": cfg.asr.backend,
                "asr_model": cfg.asr.model,
                "language": cfg.asr.language,
                "translator_backend": cfg.translator.backend,
                "translator_model": cfg.translator.model,
                "target": cfg.translator.target,
                "glossary": cfg.translator.glossary,
                "batch_size": cfg.translator.batch_size,
                "render_srt": cfg.renderer.srt,
                "render_ass": cfg.renderer.ass,
                "force": False,
            },
            "config_path": str(cfg.source) if cfg.source else None,
        }

    @app.get("/api/jobs/{job_id}/episodes/{episode}/segments")
    def episode_segments(job_id: str, episode: str):
        """读取某一集已保存的字幕（用于界面回放）。

        运行中的任务也能拿到已输出的部分。
        """
        job = manager.get(job_id)
        if not job:
            raise HTTPException(404, "任务不存在")
        if episode not in job.episodes:
            raise HTTPException(404, "单集不存在")
        return {
            "job_id": job_id,
            "episode": episode,
            "segments": manager.segments(job_id, episode),
        }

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

        # 其他进程（CLI / 另一个 Web）写库不会发 SSE，
        # 因此除了本进程事件，还要定期对比数据库快照补推变化。
        SYNC_SECONDS = 2.0
        PING_SECONDS = 15.0

        async def gen():
            q = manager.subscribe()
            seen: dict[str, str] = {}

            def push_jobs(jobs: list[dict]) -> list[str]:
                """把有变化的任务序列化成 SSE 帧。"""
                frames = []
                for d in jobs:
                    sig = json.dumps(d, sort_keys=True, ensure_ascii=False)
                    if seen.get(d["id"]) == sig:
                        continue
                    seen[d["id"]] = sig
                    frames.append(
                        "data: "
                        + json.dumps(
                            {"type": "job", "data": d},
                            ensure_ascii=False,
                        )
                        + "\n\n"
                    )
                return frames

            try:
                # 新连接先拿一份完整快照
                for frame in push_jobs(manager.list_job_dicts()):
                    yield frame

                idle = 0.0
                while True:
                    try:
                        event = await asyncio.to_thread(
                            q.get, True, SYNC_SECONDS
                        )
                    except queue.Empty:
                        # 没有本进程事件：从库里补推其他进程的变化
                        frames = push_jobs(manager.list_job_dicts())
                        if frames:
                            idle = 0.0
                            for frame in frames:
                                yield frame
                            continue
                        idle += SYNC_SECONDS
                        if idle >= PING_SECONDS:
                            idle = 0.0
                            yield ": ping\n\n"
                        continue

                    # 本进程事件：更新快照指纹，避免随后重复推送
                    if event.type == "job":
                        seen[event.data["id"]] = json.dumps(
                            event.data, sort_keys=True,
                            ensure_ascii=False,
                        )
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
