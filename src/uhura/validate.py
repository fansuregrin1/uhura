#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""译文校验：术语一致性 + 漏译检测。

与具体翻译后端无关，所有后端共用。
"""
from __future__ import annotations

import re

# 中文行里允许保留的英文（专有名词、缩写、拟声词）
ALLOW_EN_WORDS = {
    "cc", "abc", "cbs", "nasa", "tv", "ok", "okay", "usa", "m113",
    "antares", "vulcan", "spock", "kirk", "mccoy", "enterprise",
    # 拟声词/重复词，原文如此
    "blah", "hmm", "uh", "um", "er", "ah", "oh",
    # 北约音标字母（读字母名，不翻译）：Able 7 Baker = A7B
    "able", "baker", "charlie", "dog", "easy", "fox", "george",
    "how", "item", "jig", "king", "love", "mike", "nan", "oboe",
    "peter", "queen", "roger", "sugar", "tare", "uncle", "victor",
    "william", "xray", "yoke", "zebra",
}

# (英文模式, 中文禁忌模式, 说明)
RULES = [
    (r"\bLieutenant\b", r"上尉", "Lieutenant 应为「中尉」"),
    (r"\benergy pile|power pile\b", r"能量堆",
     "energy pile 应为「能源反应堆」"),
    (r"\bbaffle plate\b", r"折流板", "baffle plate 应统一译「偏导板」"),
    (r"\bphaser\b", r"激光", "phaser 不能译成「激光」"),
    (r"\bquarters\b", r"住处", "quarters 应统一为「舱房」"),
    (r"\bscanners?\b", r"扫描器", "scanners 应为「传感器」"),
    (r"Colony 5", r"阿尔法", "Colony 5 不应加「阿尔法」"),
    (r"\bEnterprise\b", r"企业号", "Enterprise 应译「进取号」"),
    (r"\bSpock\b", r"史巴克|史波克", "Spock 应译「斯波克」"),
    (r"\bKirk\b", r"寇克", "Kirk 应译「柯克」"),
    (r"\bshield\b", r"挡板|护盾", "shield 应译「防护罩」"),
    (r"\bEarth\b", r"\bEarth\b", "Earth 应译「地球」"),
]


def check_terms(pairs) -> list[tuple[int, str, str, str]]:
    """检查译文。

    Args:
        pairs: [(中文, 英文)] 列表。

    Returns:
        [(索引, 英文, 中文, 问题)]，无问题返回空列表。
    """
    issues: list[tuple[int, str, str, str]] = []
    for idx, (zh, en) in enumerate(pairs):
        for pat_en, pat_zh, desc in RULES:
            if re.search(pat_en, en, re.I) and re.search(pat_zh, zh):
                issues.append((idx, en, zh, desc))
        # 中文行里残留连续英文单词
        leak = re.search(r"[A-Za-z]{4,}", zh)
        if leak and leak.group().lower() not in ALLOW_EN_WORDS:
            issues.append((idx, en, zh,
                           f"中文残留英文「{leak.group()}」"))
    return issues
