#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""渲染器工厂。"""
from __future__ import annotations

from typing import Any

from uhura.core.registry import RENDERER_REGISTRY, get, names
from uhura.core.types import Cue, Renderer


def create(name: str) -> Renderer:
    """按名字取渲染器（无状态，直接返回模块或类）。"""
    return get(RENDERER_REGISTRY, name)


def available() -> list[str]:
    """已注册的渲染器名。"""
    return names(RENDERER_REGISTRY)


def render(name: str, cues: list[Cue], meta: dict | None = None) -> str:
    """渲染成文本。"""
    r = create(name)
    if isinstance(r, type):
        r = r()
    return r.render(cues, meta)


def write(name: str, cues: list[Cue], path, meta: dict | None = None) -> None:
    """渲染并写文件。"""
    from pathlib import Path

    Path(path).write_text(render(name, cues, meta), encoding="utf-8")


def _unused(_: Any) -> None:  # pragma: no cover
    """占位，避免未使用导入告警。"""
