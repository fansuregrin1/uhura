#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""人工修正补丁：修正 ASR 识别错误，不重新转写。

补丁文件格式（JSON）：
    [
      {
        "index": 298,
        "original": "Green finder.",
        "corrected": "Green! Find her.",
        "note": "ASR 漏标点，实际是 'Green! Find her.'"
      }
    ]

匹配规则：
  - 优先按 index（1 起）定位
  - index 对不上时按 original 文本匹配
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from uhura.core.subtitle import parse_file, write_file
from uhura.core.types import Cue

SUFFIX_FIXES = ".fixes.json"


@dataclass
class Fix:
    """一条修正。"""

    index: int = 0
    original: str = ""
    corrected: str = ""
    note: str = ""

    @property
    def key(self) -> str:
        return normalize(self.original)

    def to_dict(self) -> dict:
        d = {"corrected": self.corrected}
        if self.index:
            d["index"] = self.index
        if self.original:
            d["original"] = self.original
        if self.note:
            d["note"] = self.note
        return d


def normalize(text: str) -> str:
    """归一化文本用于匹配（去空白、小写、去尾部标点）。"""
    t = " ".join(text.split()).lower()
    return t.rstrip(".!?,;:")


def fixes_path(base: Path) -> Path:
    """补丁文件路径（与字幕同名）。"""
    return base.with_name(base.name + SUFFIX_FIXES)


def load(base: Path) -> list[Fix]:
    """读取补丁文件，不存在返回空列表。"""
    p = fixes_path(base)
    if not p.exists():
        return []
    data = json.loads(p.read_text(encoding="utf-8"))
    return [
        Fix(
            index=d.get("index", 0),
            original=d.get("original", ""),
            corrected=d.get("corrected", ""),
            note=d.get("note", ""),
        )
        for d in data
        if "corrected" in d
    ]


def save(base: Path, fixes: list[Fix]) -> Path:
    """写入补丁文件。"""
    p = fixes_path(base)
    p.write_text(
        json.dumps([f.to_dict() for f in fixes], ensure_ascii=False,
                   indent=2),
        encoding="utf-8",
    )
    return p


def apply_to_cues(cues: list[Cue], fixes: list[Fix]) -> tuple[int, list[int]]:
    """把补丁应用到 Cue 列表。

    Args:
        cues: 字幕条目（原地修改；删除项会从列表移除）。
        fixes: 补丁列表。corrected 为空表示删除该条。

    Returns:
        (应用成功数, 未匹配上的补丁下标列表)
    """
    if not fixes:
        return 0, []

    # 建索引：normalize 后文本 → cue 下标列表
    by_text: dict[str, list[int]] = {}
    for i, cue in enumerate(cues):
        key = normalize(" ".join(cue.lines))
        by_text.setdefault(key, []).append(i)

    applied = 0
    unmatched: list[int] = []
    used: set[int] = set()
    to_delete: set[int] = set()

    for fi, fix in enumerate(fixes):
        target = None

        # 1. 按 index（1 起）
        if fix.index:
            i = fix.index - 1
            if 0 <= i < len(cues) and i not in used:
                target = i

        # 2. 按文本匹配
        if target is None and fix.original:
            for i in by_text.get(fix.key, []):
                if i not in used:
                    target = i
                    break

        if target is None:
            unmatched.append(fi)
            continue

        line = fix.corrected.strip()
        if not line:
            # corrected 为空 → 删除这一条
            to_delete.add(target)
        elif len(cues[target].lines) >= 2:
            cues[target].lines[1] = line
        else:
            cues[target].lines[0] = line
        used.add(target)
        applied += 1

    # 从后往前删，避免下标错位
    for i in sorted(to_delete, reverse=True):
        del cues[i]

    return applied, unmatched


def apply_to_file(src: Path, dst: Path, base: Path | None = None) -> int:
    """读取 SRT，应用补丁，写出新 SRT。

    Args:
        src: 输入 SRT。
        dst: 输出 SRT。
        base: 补丁基名（默认用 src 的名字）。

    Returns:
        应用的补丁数。
    """
    base = base or src
    fixes = load(base)
    cues = parse_file(src)
    applied, unmatched = apply_to_cues(cues, fixes)
    write_file(cues, dst)
    if unmatched:
        print(f"  ⚠ {len(unmatched)} 条补丁未匹配上", flush=True)
    return applied


def add(base: Path, index: int, original: str, corrected: str,
        note: str = "") -> Path:
    """追加一条补丁并保存。"""
    fixes = load(base)
    fixes = [f for f in fixes if f.index != index]
    fixes.append(
        Fix(index=index, original=original, corrected=corrected, note=note)
    )
    fixes.sort(key=lambda f: f.index)
    return save(base, fixes)
