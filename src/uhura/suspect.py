#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""可疑片段检测：找出可能的 ASR 错误。

判定规则（命中任一即标记）：
  1. 时长过短（< 0.5 秒）却包含 2 个以上单词
  2. 词级时间戳异常（单词起始与结束相同）
  3. 单个单词但没有标点结尾
  4. 译文与原文长度比例异常（中文过短/过长）
  5. 译文出现疑似"未翻译"的痕迹

用法:
  uv run python -m uhura.suspect out/xxx.en.srt
  uv run python -m uhura.suspect out/xxx.bilingual.srt
"""
from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from uhura.core.subtitle import parse_file
from uhura.core.types import Cue

# 阈值
SHORT_DUR = 0.5          # 秒
SHORT_WORD_COUNT = 2     # 短于 SHORT_DUR 却含这么多词 → 可疑
RATIO_MIN = 0.25         # 中文/英文字符数比例下限
RATIO_MAX = 2.5          # 上限

# 常见的 1-3 字母英文词（避免误判为乱码）
COMMON_WORDS = {
    "a", "i", "am", "an", "as", "at", "be", "by", "do", "go", "he",
    "if", "in", "is", "it", "me", "my", "no", "of", "oh", "ok", "on",
    "or", "so", "to", "up", "us", "we", "ye", "yes", "you", "the",
    "and", "but", "can", "did", "for", "get", "got", "had", "has",
    "her", "him", "his", "how", "its", "let", "may", "not", "now",
    "our", "out", "she", "sir", "too", "was", "way", "who", "why",
    "will", "with", "what", "your", "well", "here",
}


@dataclass
class Suspect:
    """一条可疑片段。"""

    index: int
    start: float
    duration: float
    text: str
    reasons: list[str]

    def fmt_time(self) -> str:
        m, s = divmod(int(self.start), 60)
        return f"{m:02d}:{s:02d}"


def check_cue(idx: int, cue: Cue) -> Suspect | None:
    """检查单条英文 Cue。

    只标记真正需要人工核对的情况：
      - 极短时长却包含多个词（可能漏了停顿/标点）
      - 单个"词"但不像单词（可能是乱码）
    """
    text = " ".join(cue.lines).strip()
    if not text:
        return None

    reasons = []
    dur = cue.duration
    words = text.split()

    # 规则 1：极短且多词 —— 最可疑
    if dur < SHORT_DUR and len(words) >= SHORT_WORD_COUNT:
        reasons.append(
            f"时长仅 {dur:.2f}s 却有 {len(words)} 个词"
        )

    # 规则 2：单词但不像正常英文词（全是辅音/数字混合）
    if len(words) == 1 and re.fullmatch(r"[a-z]{1,3}", text.strip(".!?")) \
            and text.strip(".!?").lower() not in COMMON_WORDS:
        reasons.append("疑似乱码或缩写")

    return Suspect(idx, cue.start, dur, text, reasons) if reasons else None


def check_bilingual(idx: int, cue: Cue) -> Suspect | None:
    """检查双语 Cue：对比中英文长度。"""
    if len(cue.lines) < 2:
        return None
    zh, en = cue.lines[0].strip(), cue.lines[1].strip()

    reasons = []
    dur = cue.duration

    if dur < SHORT_DUR and len(en.split()) >= SHORT_WORD_COUNT:
        reasons.append(
            f"时长仅 {dur:.2f}s 却有 {len(en.split())} 个词"
        )

    # 中英比例
    zh_len = len(re.findall(r"[\u4e00-\u9fff]", zh))
    en_len = len(re.findall(r"[A-Za-z]", en))
    if zh_len and en_len:
        ratio = zh_len / en_len
        if ratio < RATIO_MIN:
            reasons.append(
                f"中文过短（{zh_len} 字 / {en_len} 字母 = {ratio:.2f}）"
            )
        elif ratio > RATIO_MAX:
            reasons.append(
                f"中文过长（{zh_len} 字 / {en_len} 字母 = {ratio:.2f}）"
            )

    # 中文行几乎等于英文原文 → 没翻译
    if zh.lower().strip() == en.lower().strip():
        reasons.append("译文与原文相同（未翻译）")

    return Suspect(idx, cue.start, dur, f"{zh} | {en}", reasons) \
        if reasons else None


def scan(path: Path) -> list[Suspect]:
    """扫描字幕文件，返回可疑列表。"""
    cues = parse_file(path)
    if not cues:
        return []

    bilingual = any(len(c.lines) >= 2 for c in cues)
    checker = check_bilingual if bilingual else check_cue

    out = []
    for i, cue in enumerate(cues, 1):
        s = checker(i, cue)
        if s:
            out.append(s)
    return out


def report(suspects: list[Suspect], path: Path) -> str:
    """生成可读报告。"""
    lines = [f"# {path.name}"]
    if not suspects:
        lines.append("无异常。")
        return "\n".join(lines)

    lines.append(f"共 {len(suspects)} 条可疑：\n")
    for s in suspects:
        lines.append(
            f"[{s.index:4d}] {s.fmt_time()}  "
            f"{s.duration:.2f}s  {s.text}"
        )
        for r in s.reasons:
            lines.append(f"       · {r}")
        lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+", help="字幕文件")
    ap.add_argument("-o", "--output", help="报告输出路径")
    args = ap.parse_args()

    reports = []
    total = 0
    for f in args.files:
        p = Path(f)
        if not p.exists():
            print(f"跳过（不存在）: {f}", file=sys.stderr)
            continue
        suspects = scan(p)
        total += len(suspects)
        reports.append(report(suspects, p))

    text = "\n\n".join(reports)
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
        print(f"报告写入 {args.output}（{total} 条可疑）")
    else:
        print(text)


if __name__ == "__main__":
    main()
