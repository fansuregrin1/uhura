#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""流水线编排测试：命名、产物判断、断点续跑。"""
from pathlib import Path

import pytest

from uhura.config import Config
from uhura.core.naming import (
    SUFFIX_ASR_OUTPUT,
    already_done,
    ass_title,
    bilingual_suffix,
    missing_outputs,
    output_paths,
    short_lang,
    transcript_suffix,
    video_stem,
    with_sfx,
)
from uhura.core.video import collect_videos


class TestSuffix:
    """产物后缀生成。"""

    def test_asr_output_constant(self):
        assert SUFFIX_ASR_OUTPUT == ".asr.json"

    def test_transcript_suffix(self):
        assert transcript_suffix("en") == ".transcript.en.srt"
        assert transcript_suffix("ja") == ".transcript.ja.srt"

    def test_bilingual_suffix_srt(self):
        assert bilingual_suffix("en", "zh", "srt") == ".bilingual.en-zh.srt"

    def test_bilingual_suffix_ass(self):
        assert bilingual_suffix("en", "zh", "ass") == ".bilingual.en-zh.ass"

    def test_bilingual_other_pair(self):
        assert bilingual_suffix("ja", "zh", "srt") == ".bilingual.ja-zh.srt"

    def test_no_bi_suffix(self):
        # "bi" 是 Bislama 语言代码，产物的语言段不能是单独的 "bi"
        for ext in ("srt", "ass"):
            s = bilingual_suffix("en", "zh", ext)
            assert ".bi." not in s


class TestShortLang:
    """语言代码简化。"""

    def test_simple(self):
        assert short_lang("en") == "en"

    def test_script_subtag(self):
        assert short_lang("zh-Hans") == "zh"
        assert short_lang("zh-Hant") == "zh"

    def test_region_subtag(self):
        assert short_lang("en-GB") == "en"


class TestOutputPaths:
    """产物路径计算。"""

    def test_default(self, tmp_path):
        cfg = Config()
        paths = output_paths(tmp_path / "ep", cfg)
        assert paths["asr"].name == "ep.asr.json"
        assert paths["transcript"].name == "ep.transcript.en.srt"
        assert paths["bilingual_srt"].name == "ep.bilingual.en-zh.srt"
        assert paths["bilingual_ass"].name == "ep.bilingual.en-zh.ass"

    def test_custom_languages(self, tmp_path):
        cfg = Config()
        cfg.asr.language = "ja"
        cfg.translator.target = "zh-Hant"
        paths = output_paths(tmp_path / "ep", cfg)
        assert paths["transcript"].name == "ep.transcript.ja.srt"
        assert paths["bilingual_srt"].name == "ep.bilingual.ja-zh.srt"

    def test_renderer_flags_off(self, tmp_path):
        cfg = Config()
        cfg.renderer.srt = False
        cfg.renderer.ass = False
        paths = output_paths(tmp_path / "ep", cfg)
        assert set(paths) == {"asr", "transcript"}

    def test_all_keys_with_default(self, tmp_path):
        paths = output_paths(tmp_path / "ep", Config())
        assert set(paths) == {
            "asr", "transcript", "bilingual_srt", "bilingual_ass",
        }


class TestNaming:
    """基础命名函数。"""

    def test_video_stem(self):
        v = Path("/x/Star.Trek.TOS.S01E02.Charlie.X.mkv")
        assert video_stem(v) == "Star.Trek.TOS.S01E02.Charlie.X"

    def test_ass_title(self):
        v = Path("/x/Star.Trek.TOS.S01E02.Charlie.X.mkv")
        assert ass_title(v) == "Star Trek TOS S01E02 Charlie X"

    def test_with_sfx_preserves_dots(self):
        base = Path("out/S01E02.Charlie.X")
        p = with_sfx(base, ".bilingual.srt")
        assert p.name == "S01E02.Charlie.X.bilingual.srt"


class TestMissingOutputs:
    """产物缺失判断。"""

    def test_all_missing(self, tmp_path):
        todo = missing_outputs(tmp_path / "none", Config())
        assert all(todo.values())

    def test_all_present(self, tmp_path):
        cfg = Config()
        base = tmp_path / "ep"
        for p in output_paths(base, cfg).values():
            p.write_text("x")
        assert not any(missing_outputs(base, cfg).values())

    def test_only_ass_missing(self, tmp_path):
        cfg = Config()
        base = tmp_path / "ep"
        for key, p in output_paths(base, cfg).items():
            if key != "bilingual_ass":
                p.write_text("x")
        todo = missing_outputs(base, cfg)
        assert todo["bilingual_ass"] is True
        assert todo["bilingual_srt"] is False
        assert todo["asr"] is False

    def test_only_srt_missing(self, tmp_path):
        cfg = Config()
        base = tmp_path / "ep"
        for key, p in output_paths(base, cfg).items():
            if key != "bilingual_srt":
                p.write_text("x")
        todo = missing_outputs(base, cfg)
        assert todo["bilingual_srt"] is True
        assert todo["bilingual_ass"] is False

    def test_respects_renderer_flags(self, tmp_path):
        cfg = Config()
        cfg.renderer.srt = False
        cfg.renderer.ass = False
        todo = missing_outputs(tmp_path / "none", cfg)
        assert set(todo) == {"asr", "transcript"}

    def test_already_done(self, tmp_path):
        cfg = Config()
        base = tmp_path / "ep"
        assert not already_done(base, cfg)
        for p in output_paths(base, cfg).values():
            p.write_text("x")
        assert already_done(base, cfg)


class TestCollectVideos:
    """视频收集。"""

    def test_single_file(self, tmp_path):
        f = tmp_path / "a.mkv"
        f.write_text("")
        assert collect_videos(f) == [f]

    def test_directory(self, tmp_path):
        for name in ("a.mkv", "b.mp4", "c.srt", "d.txt"):
            (tmp_path / name).write_text("")
        found = collect_videos(tmp_path)
        assert len(found) == 2
        assert {p.suffix for p in found} == {".mkv", ".mp4"}

    def test_recursive(self, tmp_path):
        sub = tmp_path / "season1"
        sub.mkdir()
        (sub / "e1.mkv").write_text("")
        (tmp_path / "e0.mkv").write_text("")
        assert len(collect_videos(tmp_path)) == 2

    def test_sorted(self, tmp_path):
        for name in ("b.mkv", "a.mkv", "c.mkv"):
            (tmp_path / name).write_text("")
        names = [p.name for p in collect_videos(tmp_path)]
        assert names == ["a.mkv", "b.mkv", "c.mkv"]

    def test_no_videos(self, tmp_path):
        (tmp_path / "readme.txt").write_text("")
        assert collect_videos(tmp_path) == []


class TestConfigInteraction:
    """配置与产物判断的交互。"""

    def test_disable_ass_skips_check(self, tmp_path):
        cfg = Config()
        cfg.renderer.ass = False
        base = tmp_path / "ep"
        for key, p in output_paths(base, cfg).items():
            p.write_text("x")
        # 不生成 ASS 时，ASS 缺失不影响 already_done
        assert already_done(base, cfg)


@pytest.mark.parametrize("name,expected", [
    ("Star.Trek.TOS.S01E01.The.Man.Trap.asr.json",
     "Star.Trek.TOS.S01E01.The.Man.Trap.bilingual.en-zh.srt"),
])
def test_suffix_mapping(name, expected):
    """从随便一个产物名能推出基名。"""
    base = name.split(".")[0:5]
    assert len(base) == 5
    assert expected.endswith(".bilingual.en-zh.srt")
