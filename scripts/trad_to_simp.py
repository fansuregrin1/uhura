#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""双语字幕语言转换。

双语字幕由两种语言组成（如 繁体中文 + 英文）。本脚本把其中一种
语言（「源语言」）转换为「目标语言」，另一种语言保持不变直接照抄。

转换方式按语言对自动判断：

    - 同语言的不同文字形式（如 zh-Hant → zh-Hans）
      → 用 OpenCC 做字形转换（确定性、快、不联网）
    - 不同语言（如 ja → ko）
      → 用翻译后端翻译（默认 DeepSeek）

源语言行的判定：按字符集自动识别。比如 --convert zh-Hant:zh-Hans
时，「含汉字的行」就是源语言行，「纯拉丁字母的行」保持不变；对
ja:ko，含假名的行会被视为日文行，翻译成韩文。

可用 --glossary 传入术语表对译名做约束：
    - 字形转换时：术语表做字符串替换（如 史巴克 → 斯波克）
    - 翻译时：术语表拼进提示词（复用 Glossary.as_prompt）

用法：
    uv run python scripts/trad_to_simp.py <输入> --convert zh-Hant:zh-Hans
    uv run python scripts/trad_to_simp.py <输入> --convert ja:ko

    <输入> 可以是目录或单个 *双语* SRT 文件。
    -o 指定输出目录；不给则与输入同目录。
    -f 可重复指定输出格式：-f srt -f ass（默认 srt）。
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from uhura import renderer, translator
from uhura.core.naming import ass_title
from uhura.core.subtitle import Cue, parse_file, write_file
from uhura.glossary import Glossary
from uhura.glossary import _parse as parse_glossary_toml

# 语言代码 → OpenCC 配置（同语言的不同文字形式之间）
_OPENCC = {
    ("zh-hant", "zh-hans"): "t2s",
    ("zh-tw", "zh-hans"): "tw2s",
    ("zh-hk", "zh-hans"): "hk2s",
    ("zh-hans", "zh-hant"): "s2t",
    ("zh-hans", "zh-tw"): "s2tw",
    ("zh-hans", "zh-hk"): "s2hk",
    ("zh-tw", "zh-hant"): "tw2t",
    ("zh-hant", "zh-tw"): "t2tw",
    ("zh-hant", "zh-hk"): "t2hk",
    ("zh-hk", "zh-hant"): "hk2t",
    ("zh-tw", "zh-hk"): "tw2hk",
    ("zh-hk", "zh-tw"): "hk2tw",
}

# 中文语言代码集合（用于判断「是否同一种语言」）
_CHINESE = {"zh", "zh-hans", "zh-hant", "zh-cn", "zh-tw", "zh-hk", "zh-sg"}

# 字形检测用正则
_HAN = re.compile(r"[\u4e00-\u9fff]")
_KANA = re.compile(r"[\u3040-\u30ff\u31f0-\u31ff]")
_HANGUL = re.compile(r"[\uac00-\ud7af\u1100-\u11ff]")
_LATIN = re.compile(r"[A-Za-z]")


def _norm_lang(code: str) -> str:
    """语言代码归一化（小写，'_' → '-'）。"""
    return code.strip().lower().replace("_", "-")


def _is_same_language(src: str, dst: str) -> bool:
    """两个语言代码是否属于同一种语言（如 zh-Hant 与 zh-Hans）。"""
    a, b = _norm_lang(src), _norm_lang(dst)
    return a == b or (a in _CHINESE and b in _CHINESE)


def _opencc_config(src: str, dst: str) -> str | None:
    """取同语言文字形式转换对应的 OpenCC 配置；没有则 None。"""
    return _OPENCC.get((_norm_lang(src), _norm_lang(dst)))


def _script_of(line: str) -> str:
    """判断一行文本的主要文字系统。

    Returns:
        含假名 → "kana"；含谚文 → "hangul"；含汉字 → "han"；
        含拉丁字母 → "latin"；否则 "other"。
    """
    if _KANA.search(line):
        return "kana"
    if _HANGUL.search(line):
        return "hangul"
    if _HAN.search(line):
        return "han"
    if _LATIN.search(line):
        return "latin"
    return "other"


def _lang_script(code: str) -> str:
    """语言代码 → 该语言主要使用的文字系统。"""
    c = _norm_lang(code)
    if c.startswith("ja"):
        return "kana"
    if c.startswith("ko"):
        return "hangul"
    if c in _CHINESE or c.startswith("zh-"):
        return "han"
    return "latin"


def _is_source_line(line: str, src_lang: str, dst_lang: str) -> bool:
    """判断这条双语字幕的某一行是否属于源语言（需要转换的那行）。

    双语字幕里两种语言各占一行。规则：源语言用哪套文字，
    含那套文字的行就归源语言；否则归保持不变的另一种语言。

    Args:
        line: 字幕的一行文本。
        src_lang: 要转换的源语言代码。
        dst_lang: 转换后的目标语言代码。
    """
    script = _script_of(line)
    want = _lang_script(src_lang)
    if script == want:
        return True
    # 源语言是中文时，含汉字（但没有假名/谚文）的行都算中文
    if want == "han" and script == "han":
        return True
    # 没命中源语言文字 → 视作「另一种语言」，除非它也不是目标语言
    # 的字形（如中文行夹带拉丁字母的 M-113）
    if script == "other":
        return want == "other"
    return False


def split_bilingual(text: str) -> tuple[str, str]:
    """把一条双语文本拆成（中文, 英文或另一语言）。

    兼容旧接口：按「含汉字」判中文行。新代码请用
    :func:`split_by_language`。
    """
    zh, en = [], []
    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue
        if _HAN.search(line):
            zh.append(line)
        else:
            en.append(line)
    return "\n".join(zh), "\n".join(en)


def split_by_language(
    text: str, src_lang: str, dst_lang: str
) -> tuple[str, str]:
    """按源/目标语言把一条双语文本拆成（源语言行, 另一语言行）。"""
    src, keep = [], []
    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue
        if _is_source_line(line, src_lang, dst_lang):
            src.append(line)
        else:
            keep.append(line)
    return "\n".join(src), "\n".join(keep)


def load_glossary(path: str | None) -> dict[str, str]:
    """加载术语表，返回 源词 → 目标译名 的扁平映射。

    Args:
        path: 术语表目录（加载其中全部 toml）或单个 toml 文件。

    Returns:
        术语映射；path 为 None 时返回空 dict。
    """
    if not path:
        return {}
    p = Path(path).expanduser()
    files = [p] if p.is_file() else sorted(p.glob("*.toml"))
    entries: dict[str, str] = {}
    for f in files:
        entries.update(parse_glossary_toml(f).entries)
    return entries


def make_text_converter(
    src_lang: str, dst_lang: str, glossary: dict[str, str] | None = None
):
    """返回把一行文本从 src_lang 转成 dst_lang 的函数。

    同语言 → OpenCC 字形转换 + 术语表替换；不同语言 → 翻译后端。
    """
    cfg = _opencc_config(src_lang, dst_lang)
    terms = {k: v for k, v in (glossary or {}).items() if k != v}

    if cfg is not None:
        import opencc

        cc = opencc.OpenCC(cfg)

        # 术语表 key 可能按源语言写（繁体「企業號」），也可能是
        # 目标字形（简体「企业号」）。统一在字形转换后的文本上匹配，
        # 所以先把 key 也过一遍 OpenCC。
        mapped = {cc.convert(k): v for k, v in terms.items()}

        def convert_line(s: str) -> str:
            out = cc.convert(s)
            for k, v in mapped.items():
                out = out.replace(k, v)
            return out

        return convert_line

    backend = translator.create("deepseek")

    def convert_line(s: str) -> str:
        if not s.strip():
            return s
        context = ""
        if terms:
            g = Glossary(entries=terms)
            context = g.as_prompt()
        r = backend.translate([s], context=context)
        return r[0] if r and r[0].strip() else s

    return convert_line


def convert_cues(
    src: Path,
    convert_line,
    src_lang: str = "zh-Hant",
    dst_lang: str = "zh-Hans",
) -> list[Cue]:
    """读入双语 SRT，把源语言行转换后返回 Cue 列表。

    Args:
        src: 双语 SRT（两种语言各占一行）。
        convert_line: 单行转换函数。
        src_lang: 源语言代码。
        dst_lang: 目标语言代码。
    """
    cues = parse_file(src)
    out: list[Cue] = []
    for cue in cues:
        text = "\n".join(cue.lines)
        source, keep = split_by_language(text, src_lang, dst_lang)
        converted = convert_line(source) if source else ""
        lines = [x for x in (converted, keep) if x]
        out.append(Cue(start=cue.start, end=cue.end, lines=lines))
    return out


def _normalize_formats(formats: list[str] | None) -> set[str]:
    """把命令行给的一组格式归一化成 {"srt", "ass"} 的子集。"""
    return set(formats or ["srt"])


def convert_file(
    src: Path,
    dst: Path,
    convert_line,
    formats=None,
    lang_pair: str = "",
    src_lang: str = "zh-Hant",
    dst_lang: str = "zh-Hans",
) -> int:
    """转换一集并写出指定格式。

    Args:
        src: 源双语 SRT。
        dst: 输出 SRT 路径（ass 写到同名 .ass）。
        convert_line: 单行转换函数。
        formats: 格式集合（srt / ass），默认 {"srt"}。
        lang_pair: 语言对标签，写进 ASS 元信息。
        src_lang: 源语言代码。
        dst_lang: 目标语言代码。

    Returns:
        字幕条数。
    """
    if isinstance(formats, str):
        formats = [formats]
    chosen = _normalize_formats(formats)
    cues = convert_cues(src, convert_line, src_lang, dst_lang)

    if "srt" in chosen:
        write_file(cues, dst)

    if "ass" in chosen:
        label = f"[Bilingual {lang_pair}]" if lang_pair else "[Bilingual]"
        video_stem = re.sub(r"\.(繁體雙語|简体双语|双语)\.\S+$", "",
                            dst.name)
        meta = {
            "title": ass_title(Path(video_stem)),
            "label": label,
            "generated_by": "language convert",
            "author": "",
            "ass_style": "bilingual_cn_en",
        }
        renderer.write("ass", cues, dst.with_suffix(".ass"), meta)

    return len(cues)


def _target_name(src_name: str, dst_lang: str) -> str:
    """根据目标语言改写输出文件名。

    如 Star.Trek.TOS.S01E01.繁體雙語.zh-Hant.srt
       → Star.Trek.TOS.S01E01.简体双语.zh-Hans.srt
    """
    lang = _norm_lang(dst_lang)
    tag = {
        "zh-hans": "简体双语",
        "zh-hant": "繁體雙語",
    }.get(lang, dst_lang)
    return re.sub(
        r"(繁體雙語|简体双语|双语)\.\S+(?=\.srt$)",
        f"{tag}.{dst_lang}",
        src_name,
    )


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        prog="bilingual_convert",
        description="双语字幕语言转换（保持一种语言，转换另一种）",
    )
    ap.add_argument("source", help="双语 SRT 文件或目录")
    ap.add_argument(
        "-o", "--out", help="输出目录（默认与输入同目录）"
    )
    ap.add_argument(
        "-f", "--format", action="append", choices=("srt", "ass"),
        default=None,
        help="输出格式，可重复指定：-f srt -f ass；默认 srt",
    )
    ap.add_argument(
        "--convert", required=True, metavar="SRC:DST",
        help="要转换的语言对，如 zh-Hant:zh-Hans 或 ja:ko",
    )
    ap.add_argument(
        "--glossary", help="术语表目录或 toml 文件（可选）",
    )
    args = ap.parse_args(argv)

    try:
        src_lang, dst_lang = args.convert.split(":", 1)
    except ValueError:
        sys.exit("--convert 需要 SRC:DST 格式，如 zh-Hant:zh-Hans")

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
            if "繁體雙語" in f.name or "简体双语" in f.name
        )

    if not files:
        sys.exit("没有找到双语字幕（*繁體雙語/简体双语*.srt）")

    glossary = load_glossary(args.glossary)
    if args.glossary and not glossary:
        print(f"[警告] 术语表为空: {args.glossary}", file=sys.stderr)
    convert_line = make_text_converter(src_lang, dst_lang, glossary)

    if _opencc_config(src_lang, dst_lang) is not None:
        print(f"字形转换：{src_lang} → {dst_lang}（OpenCC）")
    elif _is_same_language(src_lang, dst_lang):
        print(f"同语言：{src_lang} → {dst_lang}（无 OpenCC 配置，"
              f"直接照抄）")
    else:
        print(f"跨语言翻译：{src_lang} → {dst_lang}（DeepSeek）")
    if glossary:
        print(f"术语表：{len(glossary)} 条")

    n = 0
    for f in files:
        dst = (out_dir or src_dir) / _target_name(f.name, dst_lang)
        count = convert_file(
            f, dst, convert_line, args.format,
            f"{src_lang}-{dst_lang}", src_lang, dst_lang,
        )
        print(f"{f.name} → {dst.name} ({count} 条)", flush=True)
        n += 1
    chosen = _normalize_formats(args.format)
    print(f"完成 {n} 集（格式: {'+'.join(sorted(chosen))}）")


if __name__ == "__main__":
    main()
