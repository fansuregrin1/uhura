#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""双语字幕语言转换脚本测试。"""
import pytest

pytest.importorskip("opencc")

import sys  # noqa: E402
from pathlib import Path  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from trad_to_simp import (  # noqa: E402
    _is_source_line,
    _opencc_config,
    _target_name,
    load_glossary,
    make_text_converter,
    main,
    split_by_language,
    split_bilingual,
)


SAMPLE = """1
00:00:05,590 --> 00:00:09,050
艦長日誌，星曆1513.1
Captain's log, stardate 1513.1.

2
00:00:12,780 --> 00:00:14,060
在企業號上
On board the Enterprise,

3
00:00:14,520 --> 00:00:17,480
史巴克暫時代為指揮
Mr. Spock, temporarily in command.
"""


class TestLanguagePair:
    """语言对判断。"""

    def test_opencc_config(self):
        assert _opencc_config("zh-Hant", "zh-Hans") == "t2s"
        assert _opencc_config("zh-Hans", "zh-Hant") == "s2t"
        assert _opencc_config("zh-TW", "zh-Hans") == "tw2s"
        assert _opencc_config("en", "zh") is None

    def test_source_line_detect(self):
        assert _is_source_line("艦長日誌", "zh-Hant", "zh-Hans")
        assert not _is_source_line("Captain's log", "zh-Hant", "zh-Hans")

    def test_source_line_has_latin(self):
        """中文行夹带拉丁字母（M-113）仍判为中文。"""
        assert _is_source_line("我們在行星M-113上", "zh-Hant", "zh-Hans")

    def test_split_by_language(self):
        src, keep = split_by_language(
            "艦長日誌\nCaptain's log", "zh-Hant", "zh-Hans"
        )
        assert src == "艦長日誌"
        assert keep == "Captain's log"

    def test_split_bilingual(self):
        zh, en = split_bilingual("艦長\nCaptain's log")
        assert zh == "艦長"
        assert en == "Captain's log"


class TestConverter:
    """文本转换函数。"""

    def test_opencc_only(self):
        fn = make_text_converter("zh-Hant", "zh-Hans")
        assert fn("艦長日誌") == "舰长日志"

    def test_opencc_with_glossary(self):
        fn = make_text_converter(
            "zh-Hant", "zh-Hans",
            {"企業號": "进取号", "史巴克": "斯波克"},
        )
        assert fn("在企業號上") == "在进取号上"
        assert fn("史巴克") == "斯波克"

    def test_glossary_simplified_key(self):
        """术语表 key 若写成简体，也能匹配转换后的文本。"""
        fn = make_text_converter(
            "zh-Hant", "zh-Hans", {"企业号": "进取号"},
        )
        assert fn("在企業號上") == "在进取号上"


class TestGlossary:
    """术语表加载。"""

    def test_load_file(self, tmp_path):
        f = tmp_path / "g.toml"
        f.write_text(
            'name = "t"\n\n[persons]\n"企業號" = "进取号"\n',
            encoding="utf-8",
        )
        g = load_glossary(str(f))
        assert g["企業號"] == "进取号"

    def test_load_dir(self, tmp_path):
        (tmp_path / "a.toml").write_text(
            '[persons]\n"史巴克" = "斯波克"\n', encoding="utf-8"
        )
        (tmp_path / "b.toml").write_text(
            '[persons]\n"寇克" = "柯克"\n', encoding="utf-8"
        )
        g = load_glossary(str(tmp_path))
        assert g["史巴克"] == "斯波克"
        assert g["寇克"] == "柯克"

    def test_none(self):
        assert load_glossary(None) == {}


class TestTargetName:
    """输出文件名改写。"""

    def test_trad_to_simp(self):
        name = "a.繁體雙語.zh-Hant.srt"
        assert _target_name(name, "zh-Hans") == "a.简体双语.zh-Hans.srt"

    def test_simp_to_trad(self):
        name = "a.简体双语.zh-Hans.srt"
        assert _target_name(name, "zh-Hant") == "a.繁體雙語.zh-Hant.srt"


class TestCLI:
    """命令行。"""

    def _src(self, tmp_path):
        src = tmp_path / "a.繁體雙語.zh-Hant.srt"
        src.write_text(SAMPLE, encoding="utf-8")
        return src

    def test_convert_srt(self, tmp_path):
        src = self._src(tmp_path)
        main([str(src), "--convert", "zh-Hant:zh-Hans"])
        out = tmp_path / "a.简体双语.zh-Hans.srt"
        assert out.exists()
        text = out.read_text(encoding="utf-8")
        assert "舰长日志" in text
        assert "企業號" not in text

    def test_convert_ass_only(self, tmp_path):
        src = self._src(tmp_path)
        main([str(src), "--convert", "zh-Hant:zh-Hans", "-f", "ass"])
        assert (tmp_path / "a.简体双语.zh-Hans.ass").exists()
        assert not (tmp_path / "a.简体双语.zh-Hans.srt").exists()

    def test_convert_multi_format(self, tmp_path):
        src = self._src(tmp_path)
        main([str(src), "--convert", "zh-Hant:zh-Hans",
              "-f", "srt", "-f", "ass"])
        assert (tmp_path / "a.简体双语.zh-Hans.srt").exists()
        assert (tmp_path / "a.简体双语.zh-Hans.ass").exists()

    def test_with_glossary(self, tmp_path):
        src = self._src(tmp_path)
        g = tmp_path / "g.toml"
        g.write_text(
            '[persons]\n"企業號" = "进取号"\n"史巴克" = "斯波克"\n',
            encoding="utf-8",
        )
        main([str(src), "--convert", "zh-Hant:zh-Hans",
              "--glossary", str(g)])
        text = (tmp_path / "a.简体双语.zh-Hans.srt").read_text(
            encoding="utf-8"
        )
        assert "在进取号上" in text
        assert "斯波克" in text

    def test_requires_convert(self, tmp_path):
        src = self._src(tmp_path)
        with pytest.raises(SystemExit):
            main([str(src)])

    def test_bad_convert_format(self, tmp_path):
        src = self._src(tmp_path)
        with pytest.raises(SystemExit):
            main([str(src), "--convert", "zh-Hant"])
