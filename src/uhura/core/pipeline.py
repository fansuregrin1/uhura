#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""单集处理：ASR → 修正补丁 → 翻译 → 渲染。

产物命名见 :mod:`uhura.core.naming`；批量调度见
:class:`uhura.core.task.JobRunner`。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Callable

from uhura import asr, config, fixes, glossary, renderer, translator
from uhura.core.naming import (
    SUFFIX_ASR_OUTPUT,
    ass_title,
    output_paths,
    short_lang,
    video_stem,
    with_sfx,
)
from uhura.core.subtitle import (
    parse_file,
    segments_to_cues,
    write_file,
)
from uhura.core.types import Cue, Transcript
from uhura.glossary import Glossary
from uhura.validate import check_terms

ProgressFn = Callable[[str, int], None]
"""进度回调：(阶段名, 百分比)。阶段名：asr / fixes / translate / render。"""

SegmentFn = Callable[[dict], None]
"""ASR 实时段落回调：{"start": float, "end": float, "text": str}。"""


def _emit(cb: ProgressFn | None, stage: str, percent: int) -> None:
    """调用进度回调（若有）。"""
    if cb is not None:
        cb(stage, percent)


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
            transcript = run_asr(video, cfg, on_segment=on_segment)
        except Exception as e:  # noqa: BLE001
            print(f"[失败] ASR: {e}", file=sys.stderr, flush=True)
            return False
        save_asr_output(transcript, base)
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
    apply_fixes(source_cues, base, source_srt)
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
            bi_cues = run_translate(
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
        render_ass(bi_cues, bi_ass, video, cfg)
        print(f"写入: {bi_ass.name}", flush=True)
        _emit(on_progress, "render", 100)

    print(f"[完成] {name}", flush=True)
    _emit(on_progress, "done", 100)
    return True


def apply_fixes(
    cues: list[Cue], base: Path, source_srt: Path
) -> tuple[int, int]:
    """应用人工修正补丁，并同步重写源语言字幕。

    Args:
        cues: 源语言字幕（原地修改）。
        base: 产物基名，补丁文件为 ``<base>.fixes.json``。
        source_srt: 源语言字幕路径。

    Returns:
        (已应用条数, 未匹配条数)。
    """
    fixes_list = fixes.load(base)
    if not fixes_list:
        return 0, 0
    applied, unmatched = fixes.apply_to_cues(cues, fixes_list)
    print(f"[1.5] 应用修正补丁 {applied}/{len(fixes_list)} 条", flush=True)
    if unmatched:
        print(
            f"      ⚠ {len(unmatched)} 条未匹配（原文可能已变）",
            flush=True,
        )
    # 补丁改的是源语言行，需要重写保持同步
    write_file(cues, source_srt)
    return applied, len(unmatched)


def run_asr(
    video: Path,
    cfg: config.Config,
    on_segment: SegmentFn | None = None,
) -> Transcript:
    """建立 ASR 后端并转写。

    段数统计由后端自己打印。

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


def save_asr_output(transcript: Transcript, base: Path) -> None:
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


def run_translate(
    cues: list[Cue],
    cfg: config.Config,
    video: Path | None = None,
    on_progress: ProgressFn | None = None,
) -> list[Cue]:
    """翻译并组装双语字幕。

    Args:
        cues: 源语言 Cue。
        cfg: 配置。
        video: 视频路径，用于查找单集术语表。
        on_progress: 进度回调；每批完成后按百分比回调。

    Returns:
        双语字幕。
    """
    g = load_glossary(cfg, video)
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


def render_ass(
    cues: list[Cue], path: Path, video: Path, cfg: config.Config
) -> None:
    """把双语字幕渲染成带样式的 ASS。"""
    src = short_lang(cfg.asr.language)
    tgt = short_lang(cfg.translator.target)
    meta = {
        "title": ass_title(video),
        "label": f"[Bilingual {src}-{tgt}]",
        "generated_by": f"{cfg.asr.backend} + {cfg.translator.backend}",
        "author": cfg.renderer.author,
        "ass_style": cfg.renderer.ass_style,
    }
    renderer.write("ass", cues, path, meta)


def load_glossary(
    cfg: config.Config, video: Path | None
) -> Glossary | None:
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
