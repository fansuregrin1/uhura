#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""术语表加载。

目录结构（<配置目录>/glossaries/）：
    <glossary>/
    ├── <glossary>.toml              全局术语表
    └── Star.Trek.TOS.S01E01.toml    单集术语表（可选）

TOML 格式：
    name = "星际迷航：原初系列（大陆版）"
    target = "zh-Hans"

    [persons]
    "Captain Kirk" = "柯克舰长"

    [tech]
    warp = "曲速"
"""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

# 术语表根目录名（相对于配置文件所在目录）
GLOSSARIES_DIRNAME = "glossaries"


@dataclass
class Glossary:
    """一份术语表。"""

    name: str = ""
    target: str = ""
    entries: dict[str, str] = field(default_factory=dict)
    source: Path | None = None

    def as_prompt(self) -> str:
        """渲染成提示词片段，供翻译后端拼接。"""
        if not self.entries:
            return ""
        lines = [
            f"【术语表：{self.name}】以下是必须严格遵守的译法，"
            "遇到时不能用别的译法："
        ]
        for src, dst in self.entries.items():
            lines.append(f"- {src} → {dst}")
        return "\n".join(lines)


def _parse(path: Path) -> Glossary:
    """解析单个 TOML 文件。"""
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    entries = data.get("glossary", {})
    # 扁平化嵌套分组，如 [persons] / [tech]
    for key, val in list(data.items()):
        if isinstance(val, dict) and key != "glossary":
            entries.update(val)

    return Glossary(
        name=data.get("name", path.stem),
        target=data.get("target", ""),
        entries=entries,
        source=path,
    )


def _episode_candidates(video_stem: str) -> list[str]:
    """根据视频名生成单集术语表的候选基名。

    例：Star.Trek.TOS.S01E01.The.Man.Trap
        → ["Star.Trek.TOS.S01E01.The.Man.Trap", "Star.Trek.TOS.S01E01"]

    Args:
        video_stem: 视频文件名（不含扩展名）。

    Returns:
        按优先级排列的候选名（完整名优先）。
    """
    candidates = [video_stem]

    m = re.search(r"^(.*?)\.?(S\d{2}E\d{2})", video_stem, re.I)
    if m:
        show = re.sub(r"[._\-\s]+$", "", m.group(1))
        ep = m.group(2).upper()
        if show:
            candidates.append(f"{show}.{ep}")

    return candidates


def load(series: str, base_dir: Path, video_stem: str = "") -> Glossary:
    """加载某剧的术语表（全局 + 单集）。

    Args:
        series: 术语表目录名，如 "tos"。
        base_dir: 术语表根目录（通常是配置文件所在目录）。
        video_stem: 视频文件名，用于匹配单集术语表；空则不加载。

    Returns:
        合并后的术语表；series 为空时返回空 Glossary。

    Raises:
        FileNotFoundError: 术语表目录或全局术语表不存在。
    """
    if not series:
        return Glossary()

    series_dir = base_dir / GLOSSARIES_DIRNAME / series
    if not series_dir.is_dir():
        raise FileNotFoundError(f"术语表目录不存在: {series_dir}")

    global_file = series_dir / f"{series}.toml"
    if not global_file.exists():
        raise FileNotFoundError(f"术语表文件不存在: {global_file}")

    base = _parse(global_file)

    if not video_stem:
        return base

    for cand in _episode_candidates(video_stem):
        p = series_dir / f"{cand}.toml"
        if p.exists():
            return merge(base, _parse(p))

    return base


def merge(base: Glossary, extra: Glossary) -> Glossary:
    """合并两份术语表，extra 覆盖 base。

    Args:
        base: 基础表（如全剧通用术语）。
        extra: 覆盖表（如单集人物）。

    Returns:
        合并后的新 Glossary。
    """
    entries = dict(base.entries)
    entries.update(extra.entries)
    return Glossary(
        name=" + ".join(filter(None, [base.name, extra.name])),
        target=extra.target or base.target,
        entries=entries,
        source=extra.source or base.source,
    )
