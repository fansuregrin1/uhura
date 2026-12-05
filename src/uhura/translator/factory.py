#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""翻译后端工厂 + 双语字幕组装。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from uhura.core.registry import TRANSLATOR_REGISTRY, get, names
from uhura.core.subtitle import parse_file, write_file
from uhura.core.types import Cue, TranslatorBackend
from uhura.glossary import Glossary
from uhura.validate import check_terms


def create(name: str, **kwargs: Any) -> TranslatorBackend:
    """按名字建立翻译后端实例。

    Args:
        name: 后端名，如 "deepseek"。
        **kwargs: 传给后端构造函数。

    Returns:
        TranslatorBackend 实例。
    """
    cls = get(TRANSLATOR_REGISTRY, name)
    return cls(**kwargs)


def available() -> list[str]:
    """已注册的翻译后端名。"""
    return names(TRANSLATOR_REGISTRY)


def _translate_chunk(
    backend: TranslatorBackend,
    chunk: list[str],
    context: str,
) -> list[str]:
    """翻译一批，失败时逐条重试。

    三级策略：
      1. 整批请求
      2. 整批失败 → 逐条请求
      3. 单条也失败 → 退回原文
    """
    try:
        result = backend.translate(chunk, context=context)
        if len(result) == len(chunk):
            return result
    except Exception:  # noqa: BLE001
        pass

    out: list[str] = []
    for text in chunk:
        try:
            r = backend.translate([text], context=context)
            out.append(r[0] if r and r[0].strip() else text)
        except Exception:  # noqa: BLE001
            out.append(text)
    return out


def batch_translate(
    backend: TranslatorBackend,
    singles: list[str],
    batch_size: int = 15,
    glossary: Glossary | None = None,
    context: str = "",
    on_progress=None,
) -> list[str]:
    """分批翻译，返回等长列表。

    Args:
        backend: 翻译后端。
        singles: 待翻译文本。
        batch_size: 每批条数。
        glossary: 术语表。
        context: 额外上下文。
        on_progress: 进度回调 (阶段名, 百分比)；None 时打印到 stdout。
            阶段名固定为 "translate"，百分比为 0-100。
    """
    if not singles:
        return []

    if glossary:
        context = "\n\n".join(filter(None, [glossary.as_prompt(), context]))

    out: list[str] = []
    total = len(singles)
    for i in range(0, total, batch_size):
        chunk = singles[i:i + batch_size]
        out.extend(_translate_chunk(backend, chunk, context))
        done = min(i + batch_size, total)
        pct = int(done * 100 / total)
        if on_progress is not None:
            on_progress("translate", pct)
        else:
            print(f"  进度 {done}/{total}", flush=True)
    return out


def repass(
    backend: TranslatorBackend,
    singles: list[str],
    translations: list[str],
    glossary: Glossary | None = None,
    max_rounds: int = 1,
) -> list[str]:
    """把校验有问题的条目单独重译。

    Args:
        backend: 翻译后端。
        singles: 英文原文列表。
        translations: 当前译文（原地修改副本）。
        glossary: 术语表。
        max_rounds: 最多重译几轮。

    Returns:
        重译后的译文列表。
    """
    result = list(translations)
    context = glossary.as_prompt() if glossary else ""

    for round_no in range(max_rounds):
        issues = check_terms(list(zip(result, singles)))
        if not issues:
            break
        indices = sorted({i for i, _, _, _ in issues})
        print(
            f"  ↓ 第 {round_no + 1} 轮重译 {len(indices)} 条",
            flush=True,
        )
        for i in indices:
            try:
                r = backend.translate([singles[i]], context=context)
                if r and r[0].strip():
                    result[i] = r[0]
            except Exception:  # noqa: BLE001
                continue
    return result


def make_bilingual(cues: list[Cue], translations: list[str]) -> list[Cue]:
    """把英文 Cue 和译文组装成双语 Cue（中文在上，英文在下）。"""
    result = []
    for cue, zh in zip(cues, translations):
        en = " ".join(cue.lines).strip()
        result.append(Cue(
            start=cue.start,
            end=cue.end,
            lines=[zh.strip(), en],
        ))
    return result


def translate_file(
    src: Path,
    out: Path,
    backend: TranslatorBackend,
    batch_size: int = 15,
    glossary: Glossary | None = None,
) -> int:
    """英文字幕 → 双语字幕。返回违规条数。"""
    cues = parse_file(src)
    print(f"读入 {len(cues)} 条，开始翻译（batch={batch_size}）", flush=True)

    singles = [" ".join(c.lines).strip() for c in cues]
    translations = batch_translate(backend, singles, batch_size, glossary)
    translations = repass(backend, singles, translations, glossary)

    bilingual = make_bilingual(cues, translations)
    write_file(bilingual, out)
    print(f"写入 {out}", flush=True)

    issues = check_terms(list(zip(translations, singles)))
    report_issues(issues)
    return len(issues)


def report_issues(issues: list) -> None:
    """打印术语/漏译问题。"""
    if not issues:
        print("✓ 术语校验通过", flush=True)
        return
    print(f"⚠ 术语违规 {len(issues)} 处：", flush=True)
    for idx, en, zh, desc in issues:
        print(f"  [{idx + 1}] {desc}")
        print(f"     EN: {en}")
        print(f"     ZH: {zh}")
