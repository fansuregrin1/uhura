#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""兼容入口。

实现已拆分到：

    单集处理    uhura.core.pipeline
    产物命名    uhura.core.naming
    视频收集    uhura.core.video
    批量任务    uhura.core.task
    命令行界面  uhura.cli

本模块保留原有的导入路径与 ``python -m uhura.pipeline`` 入口，
便于既有代码和脚本继续使用，新代码请直接导入上述模块。
"""
from __future__ import annotations

from uhura.cli import default_db_path, fmt_time, main, open_store
from uhura.core.naming import (
    SUFFIX_ASR_OUTPUT,
    already_done,
    ass_title,
    bilingual_suffix,
    missing_outputs,
    output_paths,
    short_lang,
    transcript_suffix,
    video_stem,
    with_sfx,
)
from uhura.core.pipeline import (  # noqa: F401  兼容导出
    ProgressFn,
    SegmentFn,
    process_one,
)
from uhura.core.video import VIDEO_EXT, collect_videos

# 旧测试/脚本使用的私有名，指向新的公开函数
_fmt_time = fmt_time

__all__ = [
    "VIDEO_EXT",
    "SUFFIX_ASR_OUTPUT",
    "ProgressFn",
    "SegmentFn",
    "already_done",
    "ass_title",
    "bilingual_suffix",
    "collect_videos",
    "default_db_path",
    "missing_outputs",
    "open_store",
    "output_paths",
    "process_one",
    "short_lang",
    "transcript_suffix",
    "video_stem",
    "with_sfx",
]


if __name__ == "__main__":
    main()
