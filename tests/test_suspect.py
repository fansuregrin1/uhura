#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""可疑片段检测测试。"""
from uhura.core.types import Cue
from uhura.suspect import (
    check_bilingual,
    check_cue,
    report,
    scan,
)


class TestCheckCue:
    """英文单语检查。"""

    def test_short_multi_word(self):
        cue = Cue(start=0, end=0.3, lines=["Green finder."])
        s = check_cue(1, cue)
        assert s is not None
        assert any("时长仅" in r for r in s.reasons)

    def test_normal_line_ok(self):
        cue = Cue(start=0, end=3.0,
                  lines=["Captain's log, stardate 1533.6."])
        assert check_cue(1, cue) is None

    def test_short_single_word_ok(self):
        # 单个词短时长的正常情况
        cue = Cue(start=0, end=0.3, lines=["No!"])
        assert check_cue(1, cue) is None

    def test_garbage_fragment(self):
        cue = Cue(start=0, end=1.4, lines=["pls"])
        s = check_cue(1, cue)
        assert s is not None
        assert any("乱码" in r for r in s.reasons)

    def test_common_short_word_ok(self):
        for w in ("yes", "you", "the", "sir"):
            cue = Cue(start=0, end=1.0, lines=[w])
            assert check_cue(1, cue) is None, w

    def test_empty_cue(self):
        assert check_cue(1, Cue(start=0, end=1, lines=[""])) is None


class TestCheckBilingual:
    """双语检查。"""

    def test_ratio_too_low(self):
        cue = Cue(start=0, end=3,
                  lines=["好", "This is a very long English sentence."])
        s = check_bilingual(1, cue)
        assert s is not None
        assert any("中文过短" in r for r in s.reasons)

    def test_untranslated(self):
        cue = Cue(start=0, end=3, lines=["Hello there.", "Hello there."])
        s = check_bilingual(1, cue)
        assert s is not None
        assert any("未翻译" in r for r in s.reasons)

    def test_normal_bilingual_ok(self):
        cue = Cue(start=0, end=3,
                  lines=["舰长日志，星历1533.6。",
                         "Captain's log, stardate 1533.6."])
        assert check_bilingual(1, cue) is None

    def test_single_line_skipped(self):
        assert check_bilingual(1, Cue(start=0, end=1, lines=["x"])) is None


class TestScan:
    """扫描文件。"""

    def test_scan_english(self, tmp_path):
        p = tmp_path / "a.en.srt"
        p.write_text(
            "1\n00:00:01,000 --> 00:00:04,000\n"
            "A normal full sentence here.\n\n"
            "2\n00:00:05,000 --> 00:00:05,300\n"
            "Green finder.\n",
            encoding="utf-8",
        )
        suspects = scan(p)
        assert len(suspects) == 1
        assert suspects[0].index == 2

    def test_scan_bilingual(self, tmp_path):
        p = tmp_path / "a.srt"
        p.write_text(
            "1\n00:00:01,000 --> 00:00:04,000\n"
            "舰长日志。\nCaptain's log.\n",
            encoding="utf-8",
        )
        assert scan(p) == []

    def test_scan_empty_file(self, tmp_path):
        p = tmp_path / "e.srt"
        p.write_text("", encoding="utf-8")
        assert scan(p) == []


class TestReport:
    """报告生成。"""

    def test_no_suspects(self, tmp_path):
        from pathlib import Path

        r = report([], Path("x.srt"))
        assert "无异常" in r

    def test_with_suspects(self, tmp_path):
        from pathlib import Path

        cue = Cue(start=983.98, end=984.28, lines=["Green finder."])
        s = check_cue(298, cue)
        r = report([s], Path("x.srt"))
        assert "[ 298]" in r
        assert "16:23" in r
        assert "Green finder." in r
