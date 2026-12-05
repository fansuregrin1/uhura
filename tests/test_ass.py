#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ASS 渲染测试：时间格式、转义、样式、双轨。"""
import pytest

from uhura.core.types import Cue
from uhura.renderer import ass


class TestAssTs:
    """时间戳格式 H:MM:SS.cc。"""

    def test_zero(self):
        assert ass.ass_ts(0) == "0:00:00.00"

    def test_simple(self):
        assert ass.ass_ts(65.5) == "0:01:05.50"

    def test_hour(self):
        assert ass.ass_ts(3725.25) == "1:02:05.25"

    def test_centiseconds(self):
        # ASS 用百分秒，不是毫秒
        assert ass.ass_ts(1.234) == "0:00:01.23"
        assert ass.ass_ts(1.239) == "0:00:01.24"

    def test_no_leading_zero_hour(self):
        # ASS 小时不补零
        assert ass.ass_ts(5) == "0:00:05.00"


class TestEscape:
    """ASS 特殊字符转义。"""

    def test_braces(self):
        assert ass.escape("{test}") == "\\{test\\}"

    def test_backslash(self):
        assert ass.escape("a\\b") == "a\\\\b"

    def test_plain(self):
        assert ass.escape("正常文本") == "正常文本"


class TestStyle:
    """样式解析。"""

    def test_default_style(self):
        s = ass.resolve_style()
        assert s["size_primary"] == 52
        assert s["size_secondary"] == 40

    def test_preset_large(self):
        s = ass.resolve_style("bilingual_large")
        assert s["size_primary"] == 64
        assert s["size_secondary"] == 48

    def test_overrides(self):
        s = ass.resolve_style(overrides={"size_primary": 80})
        assert s["size_primary"] == 80
        assert s["size_secondary"] == 40

    def test_unknown_preset(self):
        with pytest.raises(KeyError, match="未知样式"):
            ass.resolve_style("no_such_style")


class TestRender:
    """ASS 渲染。"""

    def test_single_language(self):
        cues = [Cue(start=1, end=2, lines=["Hello"])]
        out = ass.render(cues)
        assert "Dialogue: 0,0:00:01.00,0:00:02.00,Primary" in out
        assert "Hello" in out

    def test_bilingual_two_events(self):
        cues = [Cue(start=0, end=1, lines=["中文", "English"])]
        out = ass.render(cues)
        # 同一条字幕产生两条 Dialogue
        assert out.count("Dialogue:") == 2
        assert ",Primary," in out
        assert ",Secondary," in out

    def test_en_cn_order(self):
        cues = [Cue(start=0, end=1, lines=["中文", "English"])]
        out = ass.render(cues, order="en_cn")
        lines = [ln for ln in out.splitlines()
                 if ln.startswith("Dialogue:")]
        # 第一行（English）用 Primary
        assert "Primary" in lines[0]
        assert "English" in lines[0]

    def test_empty_line_skipped(self):
        cues = [Cue(start=0, end=1, lines=["", "English"])]
        out = ass.render(cues)
        assert out.count("Dialogue:") == 1

    def test_header_contains_title(self):
        cues = [Cue(start=0, end=1, lines=["x"])]
        out = ass.render(cues, {"title": "My Show",
                                "label": "[Bilingual]"})
        assert "Title: My Show [Bilingual]" in out

    def test_header_author(self):
        cues = [Cue(start=0, end=1, lines=["x"])]
        out = ass.render(cues, {"author": "tester"})
        assert "; Author: tester" in out

    def test_play_res(self):
        out = ass.render([Cue(start=0, end=1, lines=["x"])])
        assert "PlayResX: 1920" in out
        assert "PlayResY: 1080" in out

    def test_style_line_present(self):
        out = ass.render([Cue(start=0, end=1, lines=["x"])])
        assert "Style: Primary," in out
        assert "Style: Secondary," in out

    def test_ass_style_applied(self):
        out = ass.render(
            [Cue(start=0, end=1, lines=["x"])],
            {"ass_style": "bilingual_large"},
        )
        assert ",64," in out      # size_primary
        assert ",48," in out      # size_secondary

    def test_escaped_braces(self):
        cues = [Cue(start=0, end=1, lines=["{not a tag}"])]
        out = ass.render(cues)
        assert "\\{not a tag\\}" in out
