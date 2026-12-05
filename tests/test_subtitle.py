#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SRT 读写往返测试。"""
from uhura.core.subtitle import (
    fmt_ts,
    parse,
    parse_file,
    render,
    segments_to_cues,
)
from uhura.core.types import Cue, Segment


class TestFmtTs:
    """时间戳格式化。"""

    def test_zero(self):
        assert fmt_ts(0) == "00:00:00,000"

    def test_simple(self):
        assert fmt_ts(65.5) == "00:01:05,500"

    def test_hour(self):
        assert fmt_ts(3661.234) == "01:01:01,234"

    def test_round_ms(self):
        # 0.9995 秒应进位到 1000ms → 1.000
        assert fmt_ts(0.9995) == "00:00:01,000"


class TestParse:
    """SRT 解析。"""

    def test_single_cue(self):
        text = "1\n00:00:01,000 --> 00:00:02,500\nHello\n"
        cues = parse(text)
        assert len(cues) == 1
        assert cues[0].start == 1.0
        assert cues[0].end == 2.5
        assert cues[0].lines == ["Hello"]

    def test_multi_lines(self):
        text = (
            "1\n00:00:01,000 --> 00:00:02,000\n"
            "中文行\nEnglish line\n"
        )
        cues = parse(text)
        assert cues[0].lines == ["中文行", "English line"]

    def test_multiple_cues(self):
        text = (
            "1\n00:00:01,000 --> 00:00:02,000\nA\n\n"
            "2\n00:00:03,000 --> 00:00:04,000\nB\n"
        )
        cues = parse(text)
        assert len(cues) == 2
        assert [c.lines[0] for c in cues] == ["A", "B"]

    def test_ignores_garbage(self):
        text = "前言\n\n1\n00:00:01,000 --> 00:00:02,000\nHello\n"
        cues = parse(text)
        assert len(cues) == 1

    def test_empty(self):
        assert parse("") == []

    def test_dot_separator_tolerated(self):
        text = "1\n00:00:01.000 --> 00:00:02.000\nHello\n"
        cues = parse(text)
        assert len(cues) == 1
        assert cues[0].start == 1.0


class TestRender:
    """SRT 渲染。"""

    def test_single(self):
        cues = [Cue(start=1.0, end=2.5, lines=["Hello"])]
        out = render(cues)
        assert out == "1\n00:00:01,000 --> 00:00:02,500\nHello\n"

    def test_bilingual(self):
        cues = [Cue(start=0, end=1, lines=["中文", "English"])]
        out = render(cues)
        assert "中文\nEnglish" in out

    def test_index_increments(self):
        cues = [
            Cue(start=0, end=1, lines=["A"]),
            Cue(start=2, end=3, lines=["B"]),
        ]
        out = render(cues)
        assert "\n1\n" in f"\n{out}"
        assert "\n2\n" in out


class TestRoundTrip:
    """解析 → 渲染 → 解析，数据一致。"""

    def test_roundtrip(self):
        original = [
            Cue(start=1.0, end=2.5, lines=["中文行", "English"]),
            Cue(start=3.0, end=5.25, lines=["第二段"]),
        ]
        text = render(original)
        parsed = parse(text)

        assert len(parsed) == len(original)
        for a, b in zip(original, parsed):
            assert abs(a.start - b.start) < 0.001
            assert abs(a.end - b.end) < 0.001
            assert a.lines == b.lines

    def test_roundtrip_unicode(self):
        cues = [Cue(start=0, end=1, lines=["舰长日志，星历1533.6。"])]
        assert parse(render(cues))[0].lines == cues[0].lines


class TestSegmentsToCues:
    """Segment → Cue 转换。"""

    def test_basic(self):
        segs = [Segment(start=0, end=1, text="Hello")]
        cues = segments_to_cues(segs)
        assert len(cues) == 1
        assert cues[0].lines == ["Hello"]

    def test_skips_empty(self):
        segs = [
            Segment(start=0, end=1, text="A"),
            Segment(start=1, end=2, text="   "),
        ]
        assert len(segments_to_cues(segs)) == 1


class TestParseFile:
    """文件读取。"""

    def test_reads_utf8_bom(self, tmp_path):
        p = tmp_path / "a.srt"
        p.write_text(
            "\ufeff1\n00:00:01,000 --> 00:00:02,000\nHello\n",
            encoding="utf-8",
        )
        cues = parse_file(p)
        assert cues[0].lines == ["Hello"]
        assert cues[0].start == 1.0
