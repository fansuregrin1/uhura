#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""转写结果的后处理（与具体 ASR 后端无关）。

做四件事：
  1. 过滤幻觉长条
  2. 按词级时间戳重新切句（缩写白名单）
  3. 合并被错误拆开的碎片
  4. 保证时间单调不重叠
"""
from __future__ import annotations

import re

from uhura.core.types import Segment, Word

# ---- 参数 ----
MAX_DUR = 7.0        # 单条字幕最长秒数
MAX_CHARS = 84       # 单条字幕最多字符
MIN_GAP_SPLIT = 1.2  # 停顿超过这个秒数才断句
MERGE_GAP = 0.15     # 相邻碎片间隔小于此值才合并
MIN_DUR = 0.5        # 单条最短显示时长

# 常见缩写：句中句号不算句子结束
ABBREVIATIONS = {
    "mr", "mrs", "ms", "dr", "st", "lt", "cmdr", "capt", "sgt", "col",
    "gen", "adm", "rev", "prof", "jr", "sr", "vs", "etc", "no", "vol",
}

# 常见 Whisper 幻觉短语（纯音乐/静音时凭空生成）
HALLUCINATIONS = {
    "thank you", "thank you.", "thanks for watching", "thanks for watching!",
    "please subscribe", "subscribe", "you", "bye", "bye.", "okay.",
    "i'm sorry", "i'm sorry.", "it's all over now", "it's all over now.",
    "i've waited long", "i've waited long.", "no laughing.",
    "no. no laughing.", "oh, on the starship enterprise",
    "oh, on the starship enterprise.",
    # 常见乱码碎片（片头曲末尾、音乐渐弱处）
    "pls", "pls.", "please", "please.", "thanks", "thanks.",
    "thank", "thank.", "you.", "yeah.", "hmm.",
}


def is_hallucination(text: str, dur: float) -> bool:
    """长时长 + 短文本 + 在命中表里 → 判定幻觉。"""
    t = text.strip().lower()
    if t in HALLUCINATIONS:
        return True
    if dur > 12 and len(t.split()) <= 4:
        return True
    return False


def is_sentence_end(word: str) -> bool:
    """判断这个词是否是句子结束（排除 Mr./Dr. 之类缩写）。"""
    w = word.strip()
    if not w:
        return False
    # 先去掉结尾的引号/括号，再看标点
    core = re.sub(r"[\"'”’)\]]+$", "", w)
    if not re.search(r"[.!?]$", core):
        return False
    if not core.endswith("."):
        return True  # ! 或 ? 一定是句末
    parts = core[:-1].split()
    stem = parts[-1].lower() if parts else ""
    return stem not in ABBREVIATIONS


def split_by_words(seg: Segment) -> list[Segment]:
    """用词级时间戳把一段按句子边界/长度重新切分。"""
    if not seg.words:
        return [seg]

    chunks: list[Segment] = []
    cur: list[Word] = []

    def flush():
        if cur:
            chunks.append(Segment(
                start=cur[0].start,
                end=cur[-1].end,
                text="".join(w.word for w in cur).strip(),
                words=list(cur),
            ))
            cur.clear()

    for i, w in enumerate(seg.words):
        cur.append(w)
        dur = cur[-1].end - cur[0].start
        txt = "".join(x.word for x in cur).strip()
        gap = 0.0
        if i + 1 < len(seg.words):
            gap = seg.words[i + 1].start - w.end
        if (is_sentence_end(w.word) or dur >= MAX_DUR
                or len(txt) >= MAX_CHARS or gap >= MIN_GAP_SPLIT):
            flush()

    flush()
    return chunks


def _looks_incomplete(text: str) -> bool:
    """判断片段是否"没说完"（用于决定是否合并）。

    只有以下情况才算不完整：
      - 空文本
      - 单个词且不是完整句子（如 "Mr."、"and"）
      - 以缩写结尾（Mr. / Dr.）

    完整的句子（以句号/问号/叹号结尾且不是缩写）不算不完整，
    避免把 "Line one." 和 "Line two." 合并。
    """
    t = text.strip()
    if not t:
        return True

    core = re.sub(r"[\"'”’)\]]+$", "", t)
    parts = core.split()

    # 以缩写结尾 → 没说完
    if core.endswith("."):
        stem = parts[-1][:-1].lower() if parts else ""
        if stem in ABBREVIATIONS:
            return True
        # 以句号结尾且不是缩写 → 完整句子
        return False

    # 以 ! / ? 结尾 → 完整句子
    if core.endswith(("!", "?")):
        return False

    # 没有标点结尾：只有单个词才认为是被拆开的碎片
    return len(parts) <= 1


def merge_fragments(segs: list[Segment]) -> list[Segment]:
    """合并被错误拆开的碎片（如 'Mr.' + 'Evans.'）。"""
    if not segs:
        return segs

    out = [segs[0]]
    for s in segs[1:]:
        prev = out[-1]
        gap = s.start - prev.end
        combined = prev.text + " " + s.text
        if (gap <= MERGE_GAP
                and len(combined) <= MAX_CHARS
                and prev.duration < MAX_DUR
                and _looks_incomplete(prev.text)):
            prev.end = max(prev.end, s.end)
            prev.text = re.sub(r"\s+", " ", combined).strip()
            prev.words = prev.words + s.words
        else:
            out.append(s)
    return out


def postprocess(segments: list[Segment]) -> list[Segment]:
    """过滤幻觉 + 重新分段 + 合并碎片 + 清理。"""
    mid: list[Segment] = []
    for seg in segments:
        text = seg.text.strip()
        if not text or is_hallucination(text, seg.duration):
            continue
        mid.extend(split_by_words(seg))

    merged = merge_fragments(mid)

    cleaned: list[Segment] = []
    for s in merged:
        t = s.text.strip()
        if not t:
            continue
        if s.duration < MIN_DUR:
            s.end = s.start + MIN_DUR
        cleaned.append(
            Segment(start=s.start, end=s.end, text=t, words=s.words)
        )

    # 保证时间单调不重叠
    for i in range(1, len(cleaned)):
        if cleaned[i].start < cleaned[i - 1].end:
            cleaned[i].start = cleaned[i - 1].end
        if cleaned[i].end <= cleaned[i].start:
            cleaned[i].end = cleaned[i].start + MIN_DUR
    return cleaned
