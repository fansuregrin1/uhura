#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""配置加载：uhura.toml → 结构化对象。

查找顺序：
  1. 环境变量 UHURA_CONFIG 指向的文件（必须存在，否则报错）
  2. 从当前目录向上逐级查找 uhura.toml
  3. 都没找到 → 使用内置默认值

优先级：环境变量 > 向上查找 > 默认值。
"""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

CONFIG_NAME = "uhura.toml"
CONFIG_ENV = "UHURA_CONFIG"


@dataclass
class ASRConfig:
    backend: str = "mlx_whisper"
    model: str = "models/whisper-large-v3-turbo"
    language: str = "en"
    word_timestamps: bool = True
    initial_prompt: str = ""
    """ASR 上下文提示，留空则不给模型任何提示。"""


@dataclass
class TranslatorConfig:
    backend: str = "deepseek"
    model: str = "deepseek-chat"
    target: str = "zh-Hans"
    batch_size: int = 15
    glossary: str = ""
    base_url: str = ""
    api_key_env: str = ""


@dataclass
class RendererConfig:
    srt: bool = True
    ass: bool = True
    ass_style: str = "bilingual_cn_en"
    author: str = "fansuregrin"
    """写入 ASS 元信息的作者名。"""


@dataclass
class Config:
    asr: ASRConfig = field(default_factory=ASRConfig)
    translator: TranslatorConfig = field(default_factory=TranslatorConfig)
    renderer: RendererConfig = field(default_factory=RendererConfig)
    source: Path | None = None


def find_config() -> Path | None:
    """查找配置文件。

    优先级：
      1. 环境变量 UHURA_CONFIG（文件必须存在，否则抛错）
      2. 从当前目录向上逐级查找 uhura.toml

    Returns:
        配置文件路径，未找到返回 None。

    Raises:
        FileNotFoundError: 环境变量指向的文件不存在。
    """
    env = os.environ.get(CONFIG_ENV)
    if env:
        p = Path(env).expanduser()
        if not p.exists():
            raise FileNotFoundError(
                f"{CONFIG_ENV} 指向的文件不存在: {p}"
            )
        return p

    d = Path.cwd().resolve()
    for parent in [d, *d.parents]:
        p = parent / CONFIG_NAME
        if p.exists():
            return p
    return None


def _apply(obj, section: dict) -> None:
    """把 toml 字典套到 dataclass 实例上（忽略未知键）。"""
    for k, v in section.items():
        if hasattr(obj, k):
            setattr(obj, k, v)


def load_config(path: Path | None = None) -> Config:
    """读取配置，找不到文件就返回默认值。"""
    cfg = Config()
    p = path or find_config()
    if not p or not p.exists():
        return cfg

    data = tomllib.loads(p.read_text(encoding="utf-8"))
    if "asr" in data:
        _apply(cfg.asr, data["asr"])
    if "translator" in data:
        _apply(cfg.translator, data["translator"])
    if "renderer" in data:
        _apply(cfg.renderer, data["renderer"])
    cfg.source = p
    return cfg
