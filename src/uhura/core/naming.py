#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""产物命名规则。

命名规则：<视频名>.<内容类型>[.<语言对>].<格式>

    xxx.asr.json                 ASR 模型原始输出（语言无关）
    xxx.transcript.en.srt        源语言字幕（语言随 asr.language 变化）
    xxx.bilingual.en-zh.srt      双语 SRT（源-目标语言）
    xxx.bilingual.en-zh.ass      双语 ASS
"""
from __future__ import annotations

from pathlib import Path

from uhura import config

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


def video_stem(video: Path) -> str:
    """视频文件名（不含扩展名），用作所有产物的基名。"""
    return video.stem


def ass_title(video: Path) -> str:
    """ASS Title：点号换空格。"""
    return video.stem.replace(".", " ").strip()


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
