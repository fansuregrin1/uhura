#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""视频文件相关的工具：收集与识别。"""
from __future__ import annotations

from pathlib import Path

VIDEO_EXT = {".mkv", ".mp4", ".avi", ".ts", ".m4v"}


def collect_videos(target: Path) -> list[Path]:
    """收集视频：单个文件直接返回，目录则递归查找。

    Args:
        target: 视频文件或目录。

    Returns:
        按路径排序的视频列表。
    """
    if target.is_file():
        return [target]
    return sorted(
        p for p in target.rglob("*") if p.suffix.lower() in VIDEO_EXT
    )


def is_video(path: Path) -> bool:
    """按扩展名判断是否为支持的视频文件。"""
    return path.suffix.lower() in VIDEO_EXT
