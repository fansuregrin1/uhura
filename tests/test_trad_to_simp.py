#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""繁体双语 → 简体双语转换脚本测试。"""
import pytest

pytest.importorskip("opencc")

import sys  # noqa: E402
from pathlib import Path  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from trad_to_simp import (  # noqa: E402
    convert_line,
    split_bilingual,
    main,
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


class TestConvertLine:
    """单行转换。"""

    def test_trad_to_simp(self):
        import opencc

        cc = opencc.OpenCC("t2s")
        assert convert_line("艦長日誌", cc) == "舰长日志"

    def test_ball_pass_term(self):
        import opencc

        cc = opencc.OpenCC("t2s")
        assert convert_line("企業號", cc) == "进取号"
        assert convert_line("史巴克", cc) == "斯波克"
        assert convert_line("寇克", cc) == "柯克"


class TestSplitBilingual:
    """中英文拆分。"""

    def test_zh_and_en(self):
        zh, en = split_bilingual("艦長\nCaptain's log")
        assert zh == "艦長"
        assert en == "Captain's log"

    def test_zh_with_latin(self):
        """中文行夹带英文（M-113）时仍应判为中文。"""
        zh, en = split_bilingual("我們在行星M-113上\nWe are on M-113.")
        assert zh == "我們在行星M-113上"
        assert en == "We are on M-113."


class TestFormats:
    """输出格式控制。"""

    def _make(self, tmp_path):
        src = tmp_path / "a.繁體雙語.zh-Hant.srt"
        src.write_text(SAMPLE, encoding="utf-8")
        return src

    def test_srt_only(self, tmp_path):
        src = self._make(tmp_path)
        main([str(src), "-f", "srt"])
        assert (tmp_path / "a.简体双语.zh-Hans.srt").exists()
        assert not (tmp_path / "a.简体双语.zh-Hans.ass").exists()

    def test_ass_only(self, tmp_path):
        src = self._make(tmp_path)
        main([str(src), "-f", "ass"])
        assert (tmp_path / "a.简体双语.zh-Hans.ass").exists()
        assert not (tmp_path / "a.简体双语.zh-Hans.srt").exists()

    def test_both(self, tmp_path):
        src = self._make(tmp_path)
        main([str(src), "-f", "both"])
        assert (tmp_path / "a.简体双语.zh-Hans.srt").exists()
        assert (tmp_path / "a.简体双语.zh-Hans.ass").exists()

    def test_multi_flags(self, tmp_path):
        """-f 可重复指定，顺序无关。"""
        src = self._make(tmp_path)
        main([str(src), "-f", "ass", "-f", "srt"])
        assert (tmp_path / "a.简体双语.zh-Hans.srt").exists()
        assert (tmp_path / "a.简体双语.zh-Hans.ass").exists()

    def test_multi_flags_srt_ass(self, tmp_path):
        src = self._make(tmp_path)
        main([str(src), "-f", "srt", "-f", "ass"])
        assert (tmp_path / "a.简体双语.zh-Hans.srt").exists()
        assert (tmp_path / "a.简体双语.zh-Hans.ass").exists()

    def test_default_is_srt(self, tmp_path):
        src = self._make(tmp_path)
        main([str(src)])
        assert (tmp_path / "a.简体双语.zh-Hans.srt").exists()
        assert not (tmp_path / "a.简体双语.zh-Hans.ass").exists()

    def test_content(self, tmp_path):
        src = self._make(tmp_path)
        main([str(src)])
        text = (tmp_path / "a.简体双语.zh-Hans.srt").read_text(
            encoding="utf-8"
        )
        assert "在进取号上" in text
        assert "斯波克暂时代为指挥" in text
        assert "企業號" not in text
