#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SRT 读写。

统一入口，避免各模块各写一套解析。
"""
from __future__ import annotations

import re
from pathlib import Path

from uhura.core.types import Cue, Segment

TS = re.compile(
    r"(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*"
    r"(\d{2}):(\d{2}):(\d{2})[,.](\d{3})"
)


def fmt_ts(sec: float) -> str:
    """秒 → SRT 时间戳 HH:MM:SS,mmm。"""
    ms = int(round(sec * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _ts_to_sec(h: int, mi: int, s: int, ms: int) -> float:
    return h * 3600 + mi * 60 + s + ms / 1000


def parse(text: str) -> list[Cue]:
    """解析 SRT 文本为 Cue 列表。"""
    lines = text.splitlines()
    cues: list[Cue] = []
    i = 0
    while i < len(lines):
        m = TS.search(lines[i])
        if not m:
            i += 1
            continue
        g = list(map(int, m.groups()))
        start = _ts_to_sec(*g[0:4])
        end = _ts_to_sec(*g[4:8])
        body: list[str] = []
        j = i + 1
        while (j < len(lines) and lines[j].strip()
               and not TS.search(lines[j])):
            body.append(lines[j].strip())
            j += 1
        cues.append(Cue(start=start, end=end, lines=body))
        i = j
    return cues


def parse_file(path) -> list[Cue]:
    """读 SRT 文件（接受 str 或 Path）。"""
    return parse(Path(path).read_text(encoding="utf-8-sig"))


def render(cues: list[Cue], meta: dict | None = None) -> str:
    """把 Cue 列表渲染成 SRT 文本。"""
    parts = []
    for idx, cue in enumerate(cues, 1):
        body = "\n".join(cue.lines)
        t0 = fmt_ts(cue.start)
        t1 = fmt_ts(cue.end)
        parts.append(f"{idx}\n{t0} --> {t1}\n{body}")
    return "\n\n".join(parts) + "\n"


def write_file(cues: list[Cue], path) -> None:
    """写 SRT 文件（接受 str 或 Path）。"""
    Path(path).write_text(render(cues), encoding="utf-8")


def segments_to_cues(segments: list[Segment]) -> list[Cue]:
    """Segment 列表 → Cue 列表（每条一段文本）。"""
    return [
        Cue(start=s.start, end=s.end, lines=[s.text])
        for s in segments
        if s.text.strip()
    ]
