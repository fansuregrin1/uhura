#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""术语表加载测试。"""
import pytest

from uhura.glossary import Glossary, _episode_candidates, load, merge


@pytest.fixture
def series_dir(tmp_path):
    """建一个临时术语表目录结构。"""
    d = tmp_path / "glossaries" / "tos"
    d.mkdir(parents=True)
    (d / "tos.toml").write_text(
        'name = "测试剧"\n'
        'target = "zh-Hans"\n'
        "\n"
        "[persons]\n"
        'Kirk = "柯克"\n'
        'Spock = "斯波克"\n'
        "\n"
        "[tech]\n"
        'warp = "曲速"\n',
        encoding="utf-8",
    )
    return tmp_path


class TestLoadGlobal:
    """全局术语表加载。"""

    def test_basic(self, series_dir):
        g = load("tos", series_dir)
        assert g.name == "测试剧"
        assert g.target == "zh-Hans"
        assert g.entries["Kirk"] == "柯克"
        assert g.entries["warp"] == "曲速"

    def test_source_recorded(self, series_dir):
        g = load("tos", series_dir)
        assert g.source is not None
        assert g.source.name == "tos.toml"

    def test_empty_series_returns_empty(self, series_dir):
        g = load("", series_dir)
        assert g.entries == {}

    def test_missing_dir_raises(self, tmp_path):
        with pytest.raises(FileNotFoundError, match="术语表目录不存在"):
            load("nope", tmp_path)

    def test_missing_global_file_raises(self, tmp_path):
        (tmp_path / "glossaries" / "empty").mkdir(parents=True)
        with pytest.raises(FileNotFoundError, match="术语表文件不存在"):
            load("empty", tmp_path)


class TestEpisodeCandidates:
    """候选名生成。"""

    def test_full_name_first(self):
        cands = _episode_candidates("Star.Trek.TOS.S01E01.The.Man.Trap")
        assert cands[0] == "Star.Trek.TOS.S01E01.The.Man.Trap"
        assert cands[1] == "Star.Trek.TOS.S01E01"

    def test_space_separated(self):
        cands = _episode_candidates("Star Trek - S02E05 - Title")
        assert cands[1] == "Star Trek.S02E05"

    def test_no_episode(self):
        assert _episode_candidates("Venom.2018") == ["Venom.2018"]

    def test_case_normalized(self):
        cands = _episode_candidates("Show.s01e03.Title")
        assert cands[1] == "Show.S01E03"


class TestLoadEpisode:
    """单集术语表加载。"""

    def _add_episode(self, series_dir, filename, content):
        p = series_dir / "glossaries" / "tos" / filename
        p.write_text(content, encoding="utf-8")

    def test_full_name_match(self, series_dir):
        self._add_episode(
            series_dir,
            "Star.Trek.TOS.S01E01.The.Man.Trap.toml",
            '[persons]\nCrater = "克雷特"\n',
        )
        g = load("tos", series_dir, "Star.Trek.TOS.S01E01.The.Man.Trap")
        assert g.entries["Crater"] == "克雷特"
        assert g.entries["Kirk"] == "柯克"     # 全局仍在

    def test_show_ep_fallback(self, series_dir):
        self._add_episode(
            series_dir,
            "Star.Trek.TOS.S01E01.toml",
            '[persons]\nCrater = "克雷特"\n',
        )
        g = load("tos", series_dir, "Star.Trek.TOS.S01E01.The.Man.Trap")
        assert g.entries["Crater"] == "克雷特"

    def test_full_name_priority(self, series_dir):
        self._add_episode(
            series_dir,
            "Star.Trek.TOS.S01E01.The.Man.Trap.toml",
            '[persons]\nCrater = "完整名版本"\n',
        )
        self._add_episode(
            series_dir,
            "Star.Trek.TOS.S01E01.toml",
            '[persons]\nCrater = "兜底版本"\n',
        )
        g = load("tos", series_dir, "Star.Trek.TOS.S01E01.The.Man.Trap")
        assert g.entries["Crater"] == "完整名版本"

    def test_episode_overrides_global(self, series_dir):
        self._add_episode(
            series_dir,
            "Star.Trek.TOS.S01E01.toml",
            '[persons]\nKirk = "改过的柯克"\n',
        )
        g = load("tos", series_dir, "Star.Trek.TOS.S01E01.X")
        assert g.entries["Kirk"] == "改过的柯克"

    def test_no_episode_file_returns_global(self, series_dir):
        g = load("tos", series_dir, "Star.Trek.TOS.S09E09.None")
        assert g.entries["Kirk"] == "柯克"
        assert "Crater" not in g.entries

    def test_no_video_stem_returns_global(self, series_dir):
        self._add_episode(
            series_dir, "Star.Trek.TOS.S01E01.toml",
            '[persons]\nCrater = "x"\n',
        )
        g = load("tos", series_dir, "")
        assert "Crater" not in g.entries


class TestMerge:
    """术语表合并。"""

    def test_extra_overrides(self):
        base = Glossary(name="base", entries={"a": "1", "b": "2"})
        extra = Glossary(name="ep", entries={"b": "3", "c": "4"})
        m = merge(base, extra)
        assert m.entries == {"a": "1", "b": "3", "c": "4"}

    def test_names_joined(self):
        m = merge(Glossary(name="A"), Glossary(name="B"))
        assert m.name == "A + B"

    def test_target_from_extra(self):
        m = merge(Glossary(target="zh-Hans"), Glossary(target="zh-Hant"))
        assert m.target == "zh-Hant"


class TestPrompt:
    """提示词渲染。"""

    def test_contains_entries(self):
        g = Glossary(name="T", entries={"warp": "曲速"})
        p = g.as_prompt()
        assert "warp" in p
        assert "曲速" in p

    def test_empty_returns_empty(self):
        assert Glossary().as_prompt() == ""


class TestRealGlossary:
    """项目内置术语表。"""

    def test_tos_global(self):
        from pathlib import Path

        root = Path(__file__).resolve().parent.parent
        g = load("tos", root)
        assert g.entries["warp"] == "曲速"
        assert g.entries["Spock"] == "斯波克"
        assert len(g.entries) > 50

    def test_tos_episode(self):
        from pathlib import Path

        root = Path(__file__).resolve().parent.parent
        g = load("tos", root, "Star.Trek.TOS.S01E01.The.Man.Trap")
        assert g.entries["Crater"] == "克雷特"
