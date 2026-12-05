#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""字幕渲染器。

导入本包即注册所有渲染器：
    import uhura.renderer  # noqa: F401
"""
from uhura.core.registry import RENDERER_REGISTRY, register
from uhura.renderer import ass, srt


@register(RENDERER_REGISTRY, "srt")
class SrtRenderer:
    """SRT 渲染器。"""

    name = "srt"
    suffix = ".srt"

    def render(self, cues, meta=None):
        return srt.render(cues, meta)


@register(RENDERER_REGISTRY, "ass")
class AssRenderer:
    """ASS 渲染器。"""

    name = "ass"
    suffix = ".ass"

    def render(self, cues, meta=None):
        return ass.render(cues, meta)


def available() -> list[str]:
    """已注册渲染器。"""
    from uhura.renderer.factory import available as _available

    return _available()


def render(name: str, cues, meta=None) -> str:
    """按名字渲染。"""
    from uhura.renderer.factory import render as _render

    return _render(name, cues, meta)


def write(name: str, cues, path, meta=None) -> None:
    """渲染并写文件。"""
    from uhura.renderer.factory import write as _write

    _write(name, cues, path, meta)


__all__ = ["available", "ass", "srt", "render", "write"]
