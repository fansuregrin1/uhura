#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""流水线编排：ASR → 翻译 → 渲染。

各环节通过配置文件或命令行参数选择后端，互不耦合。

产物命名：视频名 + 后缀
    Star.Trek.TOS.S01E02.Charlie.X.mkv
      .asr.json                 ASR 模型原始输出
      .transcript.en.srt        源语言字幕
      .bilingual.en-zh.srt      中英双语
      .bilingual.en-zh.ass      中英双语（带样式）

用法:
  uv run python -m uhura.pipeline <视频或目录> [选项]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Callable

import uhura.backends  # noqa: F401  注册所有后端
from uhura import asr, config, fixes, glossary, renderer, translator
from uhura.glossary import Glossary
from uhura.core.subtitle import (
    parse_file,
    segments_to_cues,
    write_file,
)
from uhura.core.types import Cue, Transcript
from uhura.validate import check_terms

VIDEO_EXT = {".mkv", ".mp4", ".avi", ".ts", ".m4v"}

# 回调类型
ProgressFn = Callable[[str, int], None]
"""进度回调：(阶段名, 百分比)。阶段名：asr / fixes / translate / render。"""

SegmentFn = Callable[[dict], None]
"""ASR 实时段落回调：{"start": float, "end": float, "text": str}。"""

# ---------------- 产物后缀 ----------------
# 命名规则：<视频名>.<内容类型>[.<语言对>].<格式>
#   xxx.asr.json                 ASR 模型原始输出（语言无关）
#   xxx.transcript.en.srt        源语言字幕（语言随 asr.language 变化）
#   xxx.bilingual.en-zh.srt      双语 SRT（源-目标语言）
#   xxx.bilingual.en-zh.ass      双语 ASS

SUFFIX_ASR_OUTPUT = ".asr.json"


def transcript_suffix(language: str) -> str:
    """源语言字幕后缀。

    Args:
        language: ISO 639 语言代码，如 "en"。

    Returns:
        形如 ".transcript.en.srt" 的后缀。
    """
    return f".transcript.{language}.srt"


def bilingual_suffix(source: str, target: str, fmt: str) -> str:
    """双语字幕后缀。

    Args:
        source: 源语言代码。
        target: 目标语言代码。
        fmt: 文件格式，srt 或 ass。

    Returns:
        形如 ".bilingual.en-zh.srt" 的后缀。
    """
    return f".bilingual.{source}-{target}.{fmt}"


def short_lang(code: str) -> str:
    """取语言代码主标签：zh-Hans → zh，en-GB → en。"""
    return code.split("-")[0]


# ---------------- 命名 ----------------


def video_stem(video: Path) -> str:
    """视频文件名（不含扩展名），用作所有产物的基名。"""
    return video.stem


def ass_title(video: Path) -> str:
    """ASS Title：点号换空格。"""
    return video.stem.replace(".", " ").strip()


def _emit(cb: ProgressFn | None, stage: str, percent: int) -> None:
    """调用进度回调（若有）。"""
    if cb is not None:
        cb(stage, percent)


def with_sfx(base: Path, suffix: str) -> Path:
    """追加后缀（不吃掉基名里的点号）。"""
    return base.with_name(base.name + suffix)


def output_paths(base: Path, cfg: config.Config) -> dict[str, Path]:
    """根据配置计算所有产物的路径。

    Args:
        base: 产物基名（含输出目录）。
        cfg: 配置。

    Returns:
        键为产物类型，值为路径：
          asr / transcript / bilingual_srt / bilingual_ass
    """
    src = short_lang(cfg.asr.language)
    tgt = short_lang(cfg.translator.target)

    paths = {
        "asr": with_sfx(base, SUFFIX_ASR_OUTPUT),
        "transcript": with_sfx(base, transcript_suffix(src)),
    }
    if cfg.renderer.srt:
        paths["bilingual_srt"] = with_sfx(
            base, bilingual_suffix(src, tgt, "srt")
        )
    if cfg.renderer.ass:
        paths["bilingual_ass"] = with_sfx(
            base, bilingual_suffix(src, tgt, "ass")
        )
    return paths


def missing_outputs(base: Path, cfg: config.Config) -> dict[str, bool]:
    """返回每个产物是否还缺失。

    用于断点续跑：只补缺的，不重做的。
    """
    return {
        key: not path.exists()
        for key, path in output_paths(base, cfg).items()
    }


def already_done(base: Path, cfg: config.Config) -> bool:
    """检查产物是否齐全。"""
    return not any(missing_outputs(base, cfg).values())


# ---------------- 单集处理 ----------------


def process_one(
    video: Path,
    out_dir: Path,
    cfg: config.Config,
    force: bool = False,
    on_progress: ProgressFn | None = None,
    on_segment: SegmentFn | None = None,
) -> bool:
    """处理单集（只补缺失的产物）。

    Args:
        video: 视频路径。
        out_dir: 输出目录。
        cfg: 配置。
        force: 忽略已有产物，全部重做。
        on_progress: 进度回调，参数为 (阶段名, 百分比)。
            为 None 时输出到 stdout。
        on_segment: ASR 实时段落回调；为 None 时不启用实时输出。

    Returns:
        是否成功。
    """
    name = video_stem(video)
    base = out_dir / name
    paths = output_paths(base, cfg)

    if force:
        todo = {k: True for k in paths}
    else:
        todo = {k: not p.exists() for k, p in paths.items()}

    if not any(todo.values()):
        _emit(on_progress, "skip", 100)
        print(f"[跳过] {name}（产物已存在）", flush=True)
        return True

    out_dir.mkdir(parents=True, exist_ok=True)
    skipped = [k for k, v in todo.items() if not v]
    print(f"\n{'=' * 60}\n[开始] {name}", flush=True)
    if skipped:
        print(f"（复用已有: {', '.join(skipped)}）", flush=True)

    # --- 1. ASR（asr 或 transcript 缺失时才跑）---
    source_srt = paths["transcript"]
    need_asr = todo["asr"] or todo["transcript"]
    if need_asr:
        print(f"[1/3] ASR（{cfg.asr.backend}）...", flush=True)
        _emit(on_progress, "asr", 0)
        try:
            transcript = _run_asr(video, cfg, on_segment=on_segment)
        except Exception as e:  # noqa: BLE001
            print(f"[失败] ASR: {e}", file=sys.stderr, flush=True)
            return False
        _save_asr_output(transcript, base)
        source_cues = segments_to_cues(transcript.segments)
        write_file(source_cues, source_srt)
        print(f"写入: {source_srt.name}", flush=True)
        _emit(on_progress, "asr", 100)
    else:
        print("[1/3] ASR 跳过，复用已有源语言字幕", flush=True)
        _emit(on_progress, "asr", 100)
        source_cues = parse_file(source_srt)

    # --- 1.5 应用人工修正补丁 ---
    _emit(on_progress, "fixes", 0)
    fixes_list = fixes.load(base)
    if fixes_list:
        applied, unmatched = fixes.apply_to_cues(source_cues, fixes_list)
        print(
            f"[1.5] 应用修正补丁 {applied}/{len(fixes_list)} 条",
            flush=True,
        )
        if unmatched:
            print(
                f"      ⚠ {len(unmatched)} 条未匹配（原文可能已变）",
                flush=True,
            )
        # 补丁改的是源语言行，需要重写保持同步
        write_file(source_cues, source_srt)
    _emit(on_progress, "fixes", 100)

    # --- 2/3. 翻译 + 渲染 ---
    bi_srt = paths.get("bilingual_srt")
    bi_ass = paths.get("bilingual_ass")
    bi_srt_exists = bi_srt is not None and bi_srt.exists()

    # 双语 SRT 缺失，或 ASS 缺失且无 SRT 可复用 → 必须翻译
    need_translate = todo.get("bilingual_srt", False) or (
        todo.get("bilingual_ass", False) and not bi_srt_exists
    )
    need_render_ass = todo.get("bilingual_ass", False)

    if need_translate:
        print(f"[2/3] 翻译（{cfg.translator.backend}）...", flush=True)
        _emit(on_progress, "translate", 0)
        try:
            bi_cues = _run_translate(
                source_cues, cfg, video, on_progress=on_progress
            )
        except Exception as e:  # noqa: BLE001
            print(f"[失败] 翻译: {e}", file=sys.stderr, flush=True)
            return False
        if bi_srt is not None:
            write_file(bi_cues, bi_srt)
            print(f"写入: {bi_srt.name}", flush=True)
    elif need_render_ass and bi_srt_exists:
        # 双语 SRT 已存在，直接复用它渲染 ASS
        print("[2/3] 翻译跳过，从已有双语 SRT 渲染", flush=True)
        bi_cues = parse_file(bi_srt)
    else:
        print("[2/3] 翻译跳过", flush=True)
        bi_cues = []

    # --- 渲染 ---
    if need_render_ass and bi_cues and bi_ass is not None:
        print("[3/3] 渲染...", flush=True)
        _emit(on_progress, "render", 0)
        src = short_lang(cfg.asr.language)
        tgt = short_lang(cfg.translator.target)
        meta = {
            "title": ass_title(video),
            "label": f"[Bilingual {src}-{tgt}]",
            "generated_by": (
                f"{cfg.asr.backend} + {cfg.translator.backend}"
            ),
            "author": cfg.renderer.author,
            "ass_style": cfg.renderer.ass_style,
        }
        renderer.write("ass", bi_cues, bi_ass, meta)
        print(f"写入: {bi_ass.name}", flush=True)
        _emit(on_progress, "render", 100)

    print(f"[完成] {name}", flush=True)
    _emit(on_progress, "done", 100)
    return True


def _run_asr(
    video: Path,
    cfg: config.Config,
    on_segment: SegmentFn | None = None,
) -> Transcript:
    """建立 ASR 后端并转写。

    段数统计由后端自己打印（pipeline 不再重复输出）。

    Args:
        video: 视频路径。
        cfg: 配置。
        on_segment: 实时段落回调；非 None 时后端会启用 verbose 输出。

    Returns:
        转写结果。
    """
    kwargs = {"model": cfg.asr.model}
    if cfg.asr.backend == "mlx_whisper":
        kwargs["word_timestamps"] = cfg.asr.word_timestamps
        kwargs["initial_prompt"] = cfg.asr.initial_prompt
        if on_segment is not None:
            kwargs["on_segment"] = on_segment
    backend = asr.create(cfg.asr.backend, **kwargs)
    return backend.transcribe(video, language=cfg.asr.language)


def _save_asr_output(transcript: Transcript, base: Path) -> None:
    """保存 ASR 模型的原始输出。"""
    if transcript.asr_output is None:
        return
    path = with_sfx(base, SUFFIX_ASR_OUTPUT)
    path.write_text(
        json.dumps(transcript.asr_output, ensure_ascii=False,
                   indent=1),
        encoding="utf-8",
    )
    print(f"ASR 输出: {path.name}", flush=True)


def _run_translate(
    cues: list[Cue],
    cfg: config.Config,
    video: Path | None = None,
    on_progress: ProgressFn | None = None,
) -> list[Cue]:
    """翻译并组装双语字幕。

    Args:
        cues: 英文 Cue。
        cfg: 配置。
        video: 视频路径，用于查找单集术语表。
        on_progress: 进度回调；每批完成后按百分比回调。
    """
    g = _load_glossary(cfg, video)
    if g:
        print(f"术语表: {g.name}（{len(g.entries)} 条）", flush=True)

    kwargs = {"model": cfg.translator.model}
    if cfg.translator.base_url:
        kwargs["base_url"] = cfg.translator.base_url
    backend = translator.create(cfg.translator.backend, **kwargs)

    singles = [" ".join(c.lines).strip() for c in cues]
    translations = translator.batch_translate(
        backend, singles, cfg.translator.batch_size, g,
        on_progress=on_progress,
    )
    translations = translator.repass(backend, singles, translations, g)

    issues = check_terms(list(zip(translations, singles)))
    translator.report_issues(issues)
    return translator.make_bilingual(cues, translations)


def _load_glossary(cfg: config.Config, video: Path | None) -> Glossary | None:
    """加载术语表（全局 + 单集）。

    术语表根目录为配置文件所在目录；未找到配置时用当前目录。

    Args:
        cfg: 配置。
        video: 视频路径，用于匹配单集术语表；None 则只加载全局表。

    Returns:
        合并后的术语表；未配置或为空时返回 None。

    Raises:
        FileNotFoundError: 配置了 glossary 但目录或文件不存在。
    """
    series = cfg.translator.glossary
    if not series:
        return None

    base_dir = cfg.source.parent if cfg.source else Path.cwd()
    stem = video.stem if video else ""

    g = glossary.load(series, base_dir, stem)
    return g if g.entries else None


# ---------------- 批量 ----------------


def collect_videos(target: Path) -> list[Path]:
    """收集视频（目录则递归）。"""
    if target.is_file():
        return [target]
    return sorted(
        p for p in target.rglob("*") if p.suffix.lower() in VIDEO_EXT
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


def open_store(enabled: bool = True):
    """打开任务存储；失败时返回 None（不阻止处理）。

    打开时顺手把上次中断的未完成任务标记为失败，避免一直显示
    “运行中”。
    """
    if not enabled:
        return None
    import uhura.web.store as store_mod

    try:
        store_mod.migrate_legacy(default_db_path())
        store = store_mod.JobStore(default_db_path())
        store.mark_interrupted()
        return store
    except Exception as e:  # noqa: BLE001
        print(f"[警告] 无法打开任务数据库，本次不记录: {e}",
              file=sys.stderr, flush=True)
        return None


def _cmd_jobs(args) -> None:
    """uhura jobs 子命令：查看历史任务。"""
    from uhura.core.task import JobStatus, job_from_dict

    store = open_store()
    if store is None:
        sys.exit("无法打开任务数据库")

    if args.action in ("list", "show") and not args.job_id:
        jobs = store.snapshot_jobs()
        if not jobs:
            print("还没有任务记录")
            return
        for d in jobs:
            j = job_from_dict(d)
            when = time.strftime(
                "%Y-%m-%d %H:%M", time.localtime(j.created_at)
            )
            label = {
                JobStatus.DONE: "完成",
                JobStatus.RUNNING: "运行中",
                JobStatus.PENDING: "等待",
                JobStatus.FAILED: "失败",
                JobStatus.CANCELLED: "已取消",
            }[j.status]
            print(
                f"{j.id}  {when}  {label:4}  "
                f"{d.get('done', 0)}/{d.get('total', 0)}  "
                f"{j.directory}"
            )
        return

    job = next(
        (job_from_dict(d) for d in store.snapshot_jobs()
         if d["id"] == args.job_id),
        None,
    )
    if job is None:
        sys.exit(f"任务不存在: {args.job_id}")

    if args.action == "show":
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
        return

    if args.action == "segments":
        if not args.episode:
            sys.exit("请指定单集名：uhura jobs segments <id> <episode>")
        segs = store.load_segments(job.id, args.episode)
        if not segs:
            print("没有字幕记录")
            return
        for s in segs:
            print(f"{_fmt_time(s['start'])}  {s['text']}")
        return

    sys.exit(f"未知操作: {args.action}")


def _fmt_time(sec: float) -> str:
    """秒 → mm:ss.mmm。"""
    m = int(sec // 60)
    s = sec % 60
    return f"{m:02d}:{s:06.3f}"


def _apply_cli_options(options: dict, config_path: Path | None = None):
    """按命令行选项构建配置（用于打印摘要并传给流水线）。"""
    from uhura.core.task import build_config

    return build_config(options, config_path)


def main():
    # `uhura jobs ...` 走子命令；其余情况沿用 `uhura <target>`。
    # 子命令：不带子命令时按 `uhura <target>` 处理，保持向后兼容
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

    ap = sub.add_parser("run", help="处理视频（默认命令）")
    ap.add_argument("target", help="视频文件或目录")
    ap.add_argument("-o", "--out", default="out", help="输出目录")
    ap.add_argument("--force", action="store_true", help="强制重做")

    # 配置覆盖
    ap.add_argument("--config", help="配置文件路径")
    ap.add_argument("--asr", help="ASR 后端名")
    ap.add_argument("--asr-model", help="ASR 模型")
    ap.add_argument("--language", help="源语言")
    ap.add_argument("--translator", help="翻译后端名")
    ap.add_argument("--translator-model", help="翻译模型")
    ap.add_argument("--glossary", help="术语表名或路径")
    ap.add_argument("--no-ass", action="store_true", help="不生成 ASS")
    ap.add_argument("--no-srt", action="store_true", help="不生成双语 SRT")
    ap.add_argument(
        "--no-record", action="store_true",
        help="不记录任务到数据库",
    )
    # 先判断是否带已知子命令；没有则把整个命令行当作 run 的参数，
    # 以兼容 `uhura <target> [选项]` 的旧用法。
    first = sys.argv[1] if len(sys.argv) > 1 else ""
    if first not in ("jobs", "run"):
        args = parser.parse_args(["run", *sys.argv[1:]])
    else:
        args = parser.parse_args()

    if args.command == "jobs":
        _cmd_jobs(args)
        return

    # 命令行覆盖 → 选项快照（与 Web UI 同一套语义）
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

    config_path = Path(args.config) if args.config else None

    target = Path(args.target)
    if not target.exists():
        sys.exit(f"路径不存在: {target}")

    from uhura.core.task import JobRunner, job_dict, make_job

    try:
        job = make_job(target, Path(args.out), options=options)
    except ValueError as e:
        sys.exit(str(e))

    # 先打开库（顺手清理上次中断的任务），再写入本次任务
    store = open_store(enabled=not args.no_record)
    cfg = _apply_cli_options(options, config_path)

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

    def on_progress(j, ep):
        """每集结束时打印一行。"""
        if ep.status.value not in ("done", "failed"):
            return
        if ep.name in printed:
            return
        printed.add(ep.name)
        counter["n"] += 1
        mark = "完成" if ep.status.value == "done" else "失败"
        print(
            f"[{counter['n']}/{total}] {mark}  {ep.name}",
            flush=True,
        )

    runner = JobRunner(
        store=store,
        on_progress=on_progress,
        config_path=config_path,
    )
    runner.run(job)

    ok = sum(
        1 for e in job.episodes.values()
        if e.status.value == "done"
    )
    fail = sum(
        1 for e in job.episodes.values()
        if e.status.value == "failed"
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


if __name__ == "__main__":
    main()
