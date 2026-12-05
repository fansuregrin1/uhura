#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jellyfin 外部字幕命名工具。

规则：`视频名.<语言代码>[.<标题>].<ext>`
  - 语言代码必须是 ISO 639（2 或 3 字母）或 BCP-47
  - 纯文字（非语言代码）会被当作轨道标题
  - 注意 "bi" 是 Bislama 的语言代码，不能当"双语"简写用
"""
from __future__ import annotations

import re

ISO639_1 = set(
    "aa ab ae af ak am an ar as av ay az ba be bg bh bi bm bn bo br bs ca "
    "ce ch co cr cs cu cv cy da de dv dz ee el en eo es et eu fa ff fi fj "
    "fo fr fy ga gd gl gn gu gv ha he hi ho hr ht hu hy hz ia id ie ig ii "
    "ik io is it iu ja jv ka kg ki kj kk kl km kn ko kr ks ku kv kw ky la "
    "lb lg li ln lo lt lu lv mg mh mi mk ml mn mr ms mt my na nb nd ne ng "
    "nl nn no nr nv ny oc oj om or os pa pi pl ps pt qu rm rn ro ru rw sa "
    "sc sd se sg si sk sl sm sn so sq sr ss st su sv sw ta te tg th ti tk "
    "tl tn to tr ts tt tw ty ug uk ur uz ve vi vo wa wo"
    " xh yi yo za zh zu".split()
)

ISO639_2 = set(
    "eng spa fre ger deu ita jpn kor por rus ara hin ben vie tha zho chi "
    "ces cze dan dut nld fin gre ell heb hun ice isl ind ira per fas pol "
    "rum ron slo slk swe tur ukr wel cym".split()
)


def is_language_code(s: str) -> bool:
    """判断字符串是否会被 Jellyfin 当成语言代码。"""
    s = s.lower()
    if not re.fullmatch(r"[a-z]{2,8}(-[a-z0-9]{1,8})*", s):
        return False
    primary = s.split("-")[0]
    return primary in ISO639_1 or primary in ISO639_2


def subtitle_name(video_stem: str, lang: str, title: str = "",
                  ext: str = "srt") -> str:
    """生成字幕文件名，并在 title 撞上语言代码时自动规避。

    Args:
        video_stem: 视频文件名（不含扩展名）
        lang: 语言代码，如 "zh-Hans"
        title: 可选轨道标题，如 "简体双语"
        ext: 扩展名，默认 srt

    Returns:
        完整的字幕文件名
    """
    parts = [video_stem]

    if not is_language_code(lang):
        raise ValueError(f"{lang!r} 不是合法的 ISO 639 语言代码")

    if title:
        if is_language_code(title):
            raise ValueError(
                f"{title!r} 会被当成语言代码，不能用作标题"
                "（例如 'bi' 是 Bislama，'en-chinese' 是复合标签）"
            )
        parts.append(title)

    parts.append(lang)
    return ".".join(parts) + "." + ext


if __name__ == "__main__":
    stem = "Star.Trek.TOS.S01E02.Charlie.X"
    cases = [
        (stem, "zh-Hans", "简体双语"),
        (stem, "zh-Hans", ""),
        (stem, "en", ""),
        (stem, "zh-Hans", "bi"),
        (stem, "zh-Hans", "en-chinese"),
    ]
    for st, lang, title in cases:
        try:
            print(subtitle_name(st, lang, title))
        except ValueError as e:
            print(f"错误: {e}")
