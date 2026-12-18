#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把繁体双语字幕转成简体双语字幕（大陆术语）。

流程：
    1. 读入繁体双语 SRT（繁中 + 英文）
    2. 中文行用 OpenCC 繁转简（字形转换）
    3. 用术语表把繁体译名替换为大陆译名（如 史巴克→斯波克）
    4. 按 --format 输出 简体双语 SRT 和/或 ASS

用法：
    uv run python scripts/trad_to_simp.py <输入> [-o 输出] [-f srt|ass|both]

    <输入> 可以是目录（处理其中全部 *繁體雙語.zh-Hant.srt）或单个文件。
    不给 -o 时输出到输入位置（文件名中的 繁體雙語.zh-Hant 换成
    简体双语.zh-Hans）。

示例：
    # 转成 SRT（默认）
    uv run python scripts/trad_to_simp.py ~/Downloads/subs -o out

    # 同时生成 SRT 和 ASS
    uv run python scripts/trad_to_simp.py ~/Downloads/subs -o out -f both

    # 只生成 ASS
    uv run python scripts/trad_to_simp.py ~/Downloads/subs -o out -f ass
"""
from __future__ import annotations

import argparse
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

FORMATS = ("srt", "ass", "both")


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


def convert_cues(src: Path, cc: opencc.OpenCC) -> list[Cue]:
    """读入繁体双语 SRT，返回转换后的 Cue 列表。"""
    cues = parse_file(src)
    out: list[Cue] = []
    for cue in cues:
        text = "\n".join(cue.lines)
        zh, en = split_bilingual(text)
        s_zh = convert_line(zh, cc) if zh else ""
        lines = [x for x in (s_zh, en) if x]
        out.append(Cue(start=cue.start, end=cue.end, lines=lines))
    return out


def _normalize_formats(formats: list[str] | None) -> set[str]:
    """把命令行给的一组格式归一化成 {"srt", "ass"} 的子集。

    默认（None）只出 srt；both 等价于 srt + ass。
    """
    raw = formats or ["srt"]
    out = set()
    for f in raw:
        if f == "both":
            out.update(("srt", "ass"))
        else:
            out.add(f)
    return out


def convert_file(
    src: Path, dst: Path, cc: opencc.OpenCC, formats=None
) -> int:
    """转换一集：繁体双语 → 简体双语。

    Args:
        src: 繁体双语 SRT。
        dst: 输出 SRT 路径（ass 会写到同名 .ass）。
        cc: OpenCC 实例。
        formats: 格式集合或列表（srt / ass / both），默认 {"srt"}。

    Returns:
        字幕条数。
    """
    if isinstance(formats, str):
        formats = [formats]
    chosen = _normalize_formats(formats)
    cues = convert_cues(src, cc)

    if "srt" in chosen:
        write_file(cues, dst)

    if "ass" in chosen:
        video_stem = dst.name.replace(".简体双语.zh-Hans.srt", "")
        meta = {
            "title": ass_title(Path(video_stem)),
            "label": "[Bilingual en-zh]",
            "generated_by": "t2s + glossary",
            "author": "",
            "ass_style": "bilingual_cn_en",
        }
        renderer.write("ass", cues, dst.with_suffix(".ass"), meta)

    return len(cues)


def _target(src: Path, src_dir: Path, out_dir: Path | None) -> Path:
    """计算输出 SRT 路径。"""
    name = src.name.replace("繁體雙語.zh-Hant", "简体双语.zh-Hans")
    return (out_dir or src_dir) / name


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        prog="trad_to_simp",
        description="繁体双语字幕 → 简体双语字幕（大陆术语）",
    )
    ap.add_argument("source", help="繁体双语 SRT 文件或目录")
    ap.add_argument(
        "-o", "--out", help="输出目录（默认与输入同目录）"
    )
    ap.add_argument(
        "-f", "--format",
        action="append",
        choices=("srt", "ass", "both"),
        default=None,
        help=(
            "输出格式，可重复指定：-f srt -f ass；"
            "默认 srt，both = srt+ass"
        ),
    )
    args = ap.parse_args(argv)

    source = Path(args.source).expanduser()
    if not source.exists():
        sys.exit(f"路径不存在: {source}")
    out_dir = Path(args.out).expanduser() if args.out else None
    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)

    if source.is_file():
        files = [source]
        src_dir = source.parent
    else:
        src_dir = source
        files = sorted(
            f for f in source.glob("*.srt")
            if "繁體雙語" in f.name
        )

    if not files:
        sys.exit("没有找到繁体双语字幕（*繁體雙語.zh-Hant.srt）")

    cc = opencc.OpenCC("t2s")
    n = 0
    for f in files:
        dst = _target(f, src_dir, out_dir)
        count = convert_file(f, dst, cc, args.format)
        print(f"{f.name} → {dst.name} ({count} 条)", flush=True)
        n += 1
    chosen = _normalize_formats(args.format)
    print(f"完成 {n} 集（格式: {'+'.join(sorted(chosen))}）")


if __name__ == "__main__":
    main()
