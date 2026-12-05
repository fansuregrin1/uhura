#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SRT 字幕渲染。"""
from __future__ import annotations

from uhura.core import subtitle
from uhura.core.types import Cue


def render(cues: list[Cue], meta: dict | None = None) -> str:
    """把 Cue 列表渲染成 SRT 文本。"""
    return subtitle.render(cues, meta)


def write_file(cues: list[Cue], path) -> None:
    """写 SRT 文件。"""
    subtitle.write_file(cues, path)
