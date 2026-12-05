#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""API 兼容性测试：确保命令行和配置接口稳定。"""
import inspect

import pytest

from uhura import asr, config, glossary, renderer, translator
from uhura.core.naming import (
    bilingual_suffix,
    output_paths,
    short_lang,
    transcript_suffix,
    with_sfx,
)
from uhura.core.pipeline import process_one


class TestGlossaryMerge:
    """术语表合并（全局 + 单集）。"""

    @staticmethod
    def _root():
        from pathlib import Path

        return Path(__file__).resolve().parent.parent

    def test_episode_overrides_global(self):
        g = glossary.load("tos", self._root(),
                          "Star.Trek.TOS.S01E01.The.Man.Trap")
        assert g.entries["Crater"] == "克雷特"

    def test_global_terms_survive(self):
        g = glossary.load("tos", self._root(),
                          "Star.Trek.TOS.S01E01.The.Man.Trap")
        assert g.entries["warp"] == "曲速"


class TestGlossaryPrompt:
    """术语表提示词。"""

    def test_prompt_format(self):
        g = glossary.Glossary(
            name="测试",
            entries={"warp": "曲速"},
        )
        p = g.as_prompt()
        assert "warp" in p
        assert "曲速" in p

    def test_empty_returns_empty(self):
        assert glossary.Glossary().as_prompt() == ""


class TestRendererFactory:
    """渲染器工厂。"""

    def test_available(self):
        avail = renderer.available()
        assert "srt" in avail
        assert "ass" in avail

    def test_render_srt(self):
        from uhura.core.types import Cue

        cues = [Cue(start=0, end=1, lines=["测试"])]
        out = renderer.render("srt", cues)
        assert "测试" in out

    def test_render_ass(self):
        from uhura.core.types import Cue

        cues = [Cue(start=0, end=1, lines=["测试", "test"])]
        out = renderer.render("ass", cues, {"title": "T"})
        assert "[Script Info]" in out
        assert "Dialogue:" in out


class TestConfigAPI:
    """配置对外接口。"""

    def test_load_config_signature(self):
        sig = inspect.signature(config.load_config)
        assert "path" in sig.parameters

    def test_config_has_sections(self):
        c = config.load_config()
        assert hasattr(c, "asr")
        assert hasattr(c, "translator")
        assert hasattr(c, "renderer")


class TestPipelineFunctionSignatures:
    """流水线对外函数签名。"""

    def test_process_one(self):
        sig = inspect.signature(process_one)
        params = list(sig.parameters)
        assert params[:3] == ["video", "out_dir", "cfg"]
        assert "force" in params

    def test_output_paths(self):
        sig = inspect.signature(output_paths)
        assert list(sig.parameters) == ["base", "cfg"]

    def test_already_done(self):
        from uhura.core.naming import already_done

        sig = inspect.signature(already_done)
        assert list(sig.parameters) == ["base", "cfg"]

    def test_missing_outputs(self):
        from uhura.core.naming import missing_outputs

        sig = inspect.signature(missing_outputs)
        assert list(sig.parameters) == ["base", "cfg"]


class TestSuffixConsistency:
    """后缀生成规则。"""

    def test_path_matches_suffix_functions(self, tmp_path):
        cfg = config.Config()
        base = tmp_path / "ep"
        paths = output_paths(base, cfg)

        assert paths["transcript"] == with_sfx(
            base, transcript_suffix(short_lang(cfg.asr.language))
        )
        assert paths["bilingual_srt"] == with_sfx(
            base,
            bilingual_suffix(
                short_lang(cfg.asr.language),
                short_lang(cfg.translator.target),
                "srt",
            ),
        )

    def test_all_paths_share_base(self, tmp_path):
        cfg = config.Config()
        base = tmp_path / "ep"
        for path in output_paths(base, cfg).values():
            assert path.name.startswith("ep.")


class TestASRFactory:
    """ASR 工厂。"""

    def test_available(self):
        import uhura.backends  # noqa: F401

        assert "mlx_whisper" in asr.available()

    def test_unknown_backend(self):
        with pytest.raises(KeyError):
            asr.create("no_such_backend")


class TestTranslatorFactory:
    """翻译工厂。"""

    def test_available(self):
        import uhura.backends  # noqa: F401

        assert "deepseek" in translator.available()

    def test_unknown_backend(self):
        with pytest.raises(KeyError):
            translator.create("no_such_backend")
