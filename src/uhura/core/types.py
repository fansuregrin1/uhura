#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""核心数据类型与协议定义。

所有环节只依赖这里的类型，不直接依赖具体实现：
  - ASR 后端输出 Transcript
  - 翻译后端吃 list[str]，吐 list[str]
  - 渲染器吃 Cue 列表，吐文本
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, runtime_checkable


@dataclass
class Word:
    """词级时间戳。"""

    word: str
    start: float
    end: float


@dataclass
class Segment:
    """一条转写片段。"""

    start: float
    end: float
    text: str
    words: list[Word] = field(default_factory=list)

    @property
    def duration(self) -> float:
        return self.end - self.start


@dataclass
class Transcript:
    """一次完整转写的结果。"""

    segments: list[Segment]
    language: str = "en"
    asr_output: dict | None = None
    """ASR 模型的原始输出，可直接写入 .asr.json。"""
    source: Path | None = None
    backend: str = ""
    asr_segment_count: int = 0
    """ASR 输出的段数（后处理前），0 表示未统计。"""

    def __len__(self) -> int:
        return len(self.segments)


@dataclass
class Cue:
    """一条成品字幕（可能双语）。"""

    start: float
    end: float
    lines: list[str] = field(default_factory=list)

    @property
    def duration(self) -> float:
        return self.end - self.start

    def line(self, idx: int) -> str:
        """取第 idx 行，越界返回空串。"""
        return self.lines[idx] if idx < len(self.lines) else ""


# ---------------- 协议 ----------------


@runtime_checkable
class ASRBackend(Protocol):
    """语音识别后端。"""

    name: str

    def transcribe(
        self,
        video: Path,
        language: str = "en",
    ) -> Transcript:
        """把视频音轨转成 Transcript。"""
        ...


@runtime_checkable
class TranslatorBackend(Protocol):
    """翻译后端。"""

    name: str

    def translate(
        self,
        texts: list[str],
        context: str = "",
    ) -> list[str]:
        """批量翻译，返回与输入等长的译文列表。"""
        ...


@runtime_checkable
class Renderer(Protocol):
    """字幕渲染器（输出某种文件格式的文本）。"""

    name: str
    suffix: str

    def render(
        self,
        cues: list[Cue],
        meta: dict | None = None,
    ) -> str:
        """把 Cue 列表渲染成文件内容。"""
        ...
