#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ASR 后端工厂。"""
from __future__ import annotations

from typing import Any

from uhura.core.registry import ASR_REGISTRY, get, names
from uhura.core.types import ASRBackend, Transcript


def create(name: str, **kwargs: Any) -> ASRBackend:
    """按名字建立 ASR 后端实例。

    Args:
        name: 后端名，如 "mlx_whisper"。
        **kwargs: 传给后端构造函数。

    Returns:
        ASRBackend 实例。
    """
    cls = get(ASR_REGISTRY, name)
    return cls(**kwargs)


def available() -> list[str]:
    """已注册的 ASR 后端名。"""
    return names(ASR_REGISTRY)


def transcribe(video, name: str, **kwargs) -> Transcript:
    """便捷函数：建后端并转写。"""
    backend = create(name, **kwargs)
    return backend.transcribe(video)
