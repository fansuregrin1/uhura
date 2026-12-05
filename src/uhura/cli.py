#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""命令行界面。

子命令：

    transcribe <target>   转写视频并生成字幕（ASR → 翻译 → 渲染）
    jobs [...]            查看任务记录

用法:
    uv run uhura transcribe <视频或目录> [选项]
    uv run uhura jobs [list|show|segments] [id] [episode]
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

from uhura import config
from uhura.core.store import JobStore
from uhura.core.task import (
    JobRunner,
    JobStatus,
    build_config,
    job_dict,
    job_from_dict,
    make_job,
)


# ---------------- 任务存储 ----------------


def default_db_path() -> Path:
    """任务数据库位置。

    优先放配置目录（$UHURA_CONFIG 所在目录，即项目根或用户
    主目录），否则放项目根；都没有再退回用户主目录。
    """
    cfg_path = config.find_config()
    if cfg_path is not None:
        return cfg_path.resolve().parent / ".uhura.db"
    root = Path(__file__).resolve().parents[2]
    if (root / "pyproject.toml").exists():
        return root / ".uhura.db"
    return Path.home() / ".uhura.db"


def open_store(enabled: bool = True) -> JobStore | None:
    """打开任务存储；失败时返回 None（不阻止处理）。

    打开时顺手把已退出进程遗留的未完成任务标记为失败，避免一直
    显示“运行中”。
    """
    if not enabled:
        return None
    try:
        store = JobStore(default_db_path())
        store.mark_interrupted()
        return store
    except Exception as e:  # noqa: BLE001
        print(f"[警告] 无法打开任务数据库，本次不记录: {e}",
              file=sys.stderr, flush=True)
        return None


# ---------------- jobs 子命令 ----------------


_LABELS = {
    JobStatus.DONE: "完成",
    JobStatus.RUNNING: "运行中",
    JobStatus.PENDING: "等待",
    JobStatus.FAILED: "失败",
    JobStatus.CANCELLED: "已取消",
}


def fmt_time(sec: float) -> str:
    """秒 → mm:ss.mmm。"""
    m = int(sec // 60)
    s = sec % 60
    return f"{m:02d}:{s:06.3f}"


def _cmd_jobs(args) -> None:
    """查看历史任务。"""
    store = open_store()
    if store is None:
        sys.exit("无法打开任务数据库")

    if args.action in ("list", "show") and not args.job_id:
        _list_jobs(store)
        return

    job = next(
        (job_from_dict(d) for d in store.snapshot_jobs()
         if d["id"] == args.job_id),
        None,
    )
    if job is None:
        sys.exit(f"任务不存在: {args.job_id}")

    if args.action == "show":
        _show_job(job)
    elif args.action == "segments":
        _show_segments(store, job, args.episode)
    else:
        sys.exit(f"未知操作: {args.action}")


def _list_jobs(store: JobStore) -> None:
    jobs = store.snapshot_jobs()
    if not jobs:
        print("还没有任务记录")
        return
    for d in jobs:
        job = job_from_dict(d)
        when = time.strftime(
            "%Y-%m-%d %H:%M", time.localtime(job.created_at)
        )
        label = _LABELS[job.status]
        print(
            f"{job.id}  {when}  {label:4}  "
            f"{d.get('done', 0)}/{d.get('total', 0)}  "
            f"{job.directory}"
        )


def _show_job(job) -> None:
    print(f"任务 {job.id}  {job.status.value}  {job.directory}")
    print(f"输出目录: {job.out_dir}")
    if job.options:
        print(f"选项: {job.options}")
    for ep in job.episodes.values():
        extra = f"  {ep.error}" if ep.error else ""
        print(
            f"  {ep.name}  {ep.status.value}  "
            f"{ep.stage} {ep.percent}%  "
            f"字幕 {ep.segments} 条{extra}"
        )


def _show_segments(store: JobStore, job, episode: str | None) -> None:
    if not episode:
        sys.exit("请指定单集名：uhura jobs segments <id> <episode>")
    segs = store.load_segments(job.id, episode)
    if not segs:
        print("没有字幕记录")
        return
    for s in segs:
        print(f"{fmt_time(s['start'])}  {s['text']}")


# ---------------- transcribe 子命令 ----------------


def _options_from_args(args) -> dict:
    """把命令行参数转成任务选项快照（与 Web UI 同一套语义）。"""
    options: dict = {}
    if args.asr:
        options["asr_backend"] = args.asr
    if args.asr_model:
        options["asr_model"] = args.asr_model
    if args.language:
        options["language"] = args.language
    if args.translator:
        options["translator_backend"] = args.translator
    if args.translator_model:
        options["translator_model"] = args.translator_model
    if args.glossary:
        options["glossary"] = args.glossary
    if args.no_ass:
        options["render_ass"] = False
    if args.no_srt:
        options["render_srt"] = False
    if args.force:
        options["force"] = True
    return options


def _cmd_transcribe(args) -> None:
    """转写视频并生成字幕。"""
    options = _options_from_args(args)
    config_path = Path(args.config) if args.config else None

    target = Path(args.target)
    if not target.exists():
        sys.exit(f"路径不存在: {target}")

    try:
        job = make_job(target, Path(args.out), options=options)
    except ValueError as e:
        sys.exit(str(e))

    # 先打开库（顺手清理上次中断的任务），再写入本次任务
    store = open_store(enabled=not args.no_record)
    cfg = build_config(options, config_path)

    print(
        f"ASR={cfg.asr.backend}({cfg.asr.model})  "
        f"翻译={cfg.translator.backend}({cfg.translator.model})  "
        f"术语表={cfg.translator.glossary or '(无)'}",
        flush=True,
    )
    print(f"共 {len(job.videos)} 个视频，输出到 {args.out}", flush=True)

    if store is not None:
        store.save_job(job_dict(job))
        store.set_pid(job.id, os.getpid())
        print(
            f"任务 {job.id}（`uhura jobs show {job.id}` 查看）",
            flush=True,
        )

    total = len(job.videos)
    counter = {"n": 0}
    printed: set[str] = set()

    def on_progress(_job, ep):
        """每集结束时打印一行。"""
        if ep.status.value not in ("done", "failed"):
            return
        if ep.name in printed:
            return
        printed.add(ep.name)
        counter["n"] += 1
        mark = "完成" if ep.status.value == "done" else "失败"
        print(f"[{counter['n']}/{total}] {mark}  {ep.name}", flush=True)

    runner = JobRunner(
        store=store,
        on_progress=on_progress,
        config_path=config_path,
    )
    runner.run(job)

    ok = sum(
        1 for e in job.episodes.values() if e.status.value == "done"
    )
    fail = sum(
        1 for e in job.episodes.values() if e.status.value == "failed"
    )
    failed = [
        e.name for e in job.episodes.values()
        if e.status.value == "failed"
    ]

    print(f"\n{'=' * 60}")
    print(f"成功 {ok}，失败 {fail}")
    if failed:
        print("失败列表:")
        for f in failed:
            print("  -", f)
        sys.exit(1)


# ---------------- 入口 ----------------


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="uhura")
    sub = parser.add_subparsers(dest="command")

    jobs_p = sub.add_parser("jobs", help="查看任务记录")
    jobs_p.add_argument(
        "action", nargs="?", default="list",
        choices=["list", "show", "segments"],
        help="list（默认）/ show / segments",
    )
    jobs_p.add_argument("job_id", nargs="?")
    jobs_p.add_argument("episode", nargs="?")

    tp = sub.add_parser(
        "transcribe", help="转写视频并生成字幕（ASR → 翻译 → 渲染）"
    )
    tp.add_argument("target", help="视频文件或目录")
    tp.add_argument("-o", "--out", default="out", help="输出目录")
    tp.add_argument("--force", action="store_true", help="强制重做")
    tp.add_argument("--config", help="配置文件路径")
    tp.add_argument("--asr", help="ASR 后端名")
    tp.add_argument("--asr-model", help="ASR 模型")
    tp.add_argument("--language", help="源语言")
    tp.add_argument("--translator", help="翻译后端名")
    tp.add_argument("--translator-model", help="翻译模型")
    tp.add_argument("--glossary", help="术语表名或路径")
    tp.add_argument("--no-ass", action="store_true", help="不生成 ASS")
    tp.add_argument("--no-srt", action="store_true", help="不生成双语 SRT")
    tp.add_argument(
        "--no-record", action="store_true",
        help="不记录任务到数据库",
    )
    return parser


def main() -> None:
    """命令行入口。"""
    parser = _build_parser()
    args = parser.parse_args()

    if args.command is None:
        parser.print_help()
        sys.exit(1)

    if args.command == "jobs":
        _cmd_jobs(args)
    elif args.command == "transcribe":
        _cmd_transcribe(args)
