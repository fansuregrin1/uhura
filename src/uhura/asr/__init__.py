#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ASR 后端。

导入本包即注册所有后端：
    import uhura.asr  # noqa: F401
"""
from uhura.asr.factory import available, create, transcribe
from uhura.asr.mlx_whisper import MlxWhisperBackend  # noqa: F401

__all__ = ["available", "create", "transcribe", "MlxWhisperBackend"]
