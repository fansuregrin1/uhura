#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""翻译后端。

导入本包即注册所有后端：
    import uhura.translator  # noqa: F401
"""
from uhura.core.registry import TRANSLATOR_REGISTRY, register
from uhura.translator.deepseek import DeepSeekBackend
from uhura.translator.factory import (
    available,
    batch_translate,
    create,
    make_bilingual,
    repass,
    report_issues,
    translate_file,
)


@register(TRANSLATOR_REGISTRY, "deepseek")
class DeepSeek(DeepSeekBackend):
    """DeepSeek 翻译后端。"""


__all__ = [
    "available",
    "batch_translate",
    "create",
    "DeepSeek",
    "DeepSeekBackend",
    "make_bilingual",
    "repass",
    "report_issues",
    "translate_file",
]
