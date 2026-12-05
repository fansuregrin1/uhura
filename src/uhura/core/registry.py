#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""后端注册表。

各环节通过名字查找实现，便于配置化和扩展。

用法:
    from uhura.core.registry import ASR_REGISTRY, register

    @register(ASR_REGISTRY, "mlx_whisper")
    class MlxWhisperBackend: ...
"""
from __future__ import annotations

from typing import Any, Callable

ASR_REGISTRY: dict[str, Callable[..., Any]] = {}
TRANSLATOR_REGISTRY: dict[str, Callable[..., Any]] = {}
RENDERER_REGISTRY: dict[str, Callable[..., Any]] = {}


def register(registry: dict, name: str):
    """注册装饰器。"""

    def deco(cls_or_fn):
        if name in registry:
            raise ValueError(f"「{name}」已注册")
        registry[name] = cls_or_fn
        return cls_or_fn

    return deco


def get(registry: dict, name: str):
    """按名字取实现，找不到给清晰报错。"""
    if name not in registry:
        avail = ", ".join(sorted(registry)) or "(空)"
        raise KeyError(f"未知后端「{name}」，可用：{avail}")
    return registry[name]


def names(registry: dict) -> list[str]:
    """列出已注册的名字。"""
    return sorted(registry)
