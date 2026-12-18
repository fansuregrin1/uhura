#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把繁体双语字幕转成简体双语字幕（大陆术语）。

流程：
    1. 读入繁体双语 SRT（繁中 + 英文）
    2. 中文行用 OpenCC 繁转简（字形转换）
    3. 用术语表把繁体译名替换为大陆译名（如 史巴克→斯波克）
    4. 输出 简体双语 SRT 并渲染 ASS

Usage:
    uv run python scripts/trad_to_simp.py <输入目录> <输出目录>
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import opencc

from uhura import renderer
from uhura.core.naming import ass_title
from uhura.core.subtitle import Cue, parse_file, write_file

# 繁体版译名（繁转简后的写法）→ 大陆版译名（术语表）
TERM_MAP: dict[str, str] = {
    "史巴克": "斯波克",
    "寇克": "柯克",
    "企业号": "进取号",
    "星际舰队": "星际舰队",
    "麦考伊": "麦考伊",
    "史考特": "斯科特",
    "苏鲁": "苏鲁",
    "克林贡": "克林贡",
    "相位炮": "相位枪",
    "传送器": "传送器",
    "三录仪": "三录仪",
    "防护罩": "防护罩",
    "星舰": "星舰",
    "星际联邦": "星际联邦",
    "舰长": "舰长",
}

# 只做有意义的替换（源 != 目标）
REPLACE = {k: v for k, v in TERM_MAP.items() if k != v}


def convert_line(zh: str, cc: opencc.OpenCC) -> str:
    """繁体中文 → 简体 + 大陆术语。"""
    s = cc.convert(zh)
    for trad, simp in REPLACE.items():
        s = s.replace(trad, simp)
    return s


def split_bilingual(text: str) -> tuple[str, str]:
    """把一条双语文本拆成（中文, 英文）。

    字幕里中文和英文各占一行。中文行可能夹带英文字母（如
    M-113），所以用「是否含汉字」判断，而不是是否含字母。
    """
    zh, en = [], []
    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue
        if re.search(r"[\u4e00-\u9fff]", line):
            zh.append(line)
        else:
            en.append(line)
    return "\n".join(zh), "\n".join(en)


def convert_file(src: Path, dst: Path, cc: opencc.OpenCC) -> int:
    """转换一集：繁体双语 → 简体双语（SRT + ASS）。返回条数。"""
    cues = parse_file(src)
    out: list[Cue] = []
    for cue in cues:
        text = "\n".join(cue.lines)
        zh, en = split_bilingual(text)
        s_zh = convert_line(zh, cc) if zh else ""
        lines = [x for x in (s_zh, en) if x]
        out.append(Cue(
            start=cue.start,
            end=cue.end,
            lines=lines,
        ))
    write_file(out, dst)

    # 同时渲染 ASS
    video_stem = dst.name.replace(".简体双语.zh-Hans.srt", "")
    meta = {
        "title": ass_title(Path(video_stem)),
        "label": "[Bilingual en-zh]",
        "generated_by": "t2s + glossary",
        "author": "",
        "ass_style": "bilingual_cn_en",
    }
    renderer.write("ass", out, dst.with_suffix(".ass"), meta)
    return len(out)


def main() -> None:
    if len(sys.argv) < 3:
        sys.exit("用法: trad_to_simp.py <输入目录> <输出目录>")
    src_dir = Path(sys.argv[1])
    dst_dir = Path(sys.argv[2])
    dst_dir.mkdir(parents=True, exist_ok=True)
    cc = opencc.OpenCC("t2s")

    n = 0
    for f in sorted(src_dir.glob("*.srt")):
        if "繁體雙語" not in f.name:
            continue
        dst = dst_dir / f.name.replace("繁體雙語.zh-Hant", "简体双语.zh-Hans")
        count = convert_file(f, dst, cc)
        print(f"{f.name} → {dst.name} ({count} 条)")
        n += 1
    print(f"完成 {n} 集")


if __name__ == "__main__":
    main()
