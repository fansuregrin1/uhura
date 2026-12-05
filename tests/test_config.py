#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""配置加载测试。"""
import pytest

from uhura.config import (
    ASRConfig,
    Config,
    RendererConfig,
    TranslatorConfig,
    load_config,
)


class TestDefaults:
    """默认值。"""

    def test_asr_defaults(self):
        c = ASRConfig()
        assert c.backend == "mlx_whisper"
        assert c.language == "en"
        assert c.word_timestamps is True

    def test_translator_defaults(self):
        c = TranslatorConfig()
        assert c.backend == "deepseek"
        assert c.batch_size == 15

    def test_renderer_defaults(self):
        c = RendererConfig()
        assert c.srt is True
        assert c.ass is True
        # 作者名默认为空（不写入 ASS 元信息）
        assert c.author == ""

    def test_config_factory(self):
        c = Config()
        assert c.asr.backend
        assert c.translator.backend
        assert c.renderer.srt


class TestLoadConfig:
    """从文件加载。"""

    def test_missing_file_returns_defaults(self, tmp_path):
        c = load_config(tmp_path / "nope.toml")
        assert c.asr.backend == "mlx_whisper"
        assert c.source is None

    def test_load_full(self, tmp_path):
        p = tmp_path / "uhura.toml"
        p.write_text(
            "[asr]\n"
            'backend = "test_asr"\n'
            'language = "ja"\n'
            "\n"
            "[translator]\n"
            'backend = "test_tr"\n'
            "batch_size = 30\n"
            "\n"
            "[renderer]\n"
            "srt = false\n"
            'author = "me"\n',
            encoding="utf-8",
        )
        c = load_config(p)
        assert c.asr.backend == "test_asr"
        assert c.asr.language == "ja"
        assert c.translator.backend == "test_tr"
        assert c.translator.batch_size == 30
        assert c.renderer.srt is False
        assert c.renderer.author == "me"
        assert c.source == p

    def test_partial_file_keeps_defaults(self, tmp_path):
        p = tmp_path / "uhura.toml"
        p.write_text('[asr]\nbackend = "custom"\n', encoding="utf-8")
        c = load_config(p)
        assert c.asr.backend == "custom"
        # 未指定的保持默认
        assert c.asr.language == "en"
        assert c.translator.backend == "deepseek"

    def test_unknown_keys_ignored(self, tmp_path):
        p = tmp_path / "uhura.toml"
        p.write_text(
            '[asr]\nbackend = "x"\nno_such_key = 1\n',
            encoding="utf-8",
        )
        c = load_config(p)
        assert c.asr.backend == "x"
        assert not hasattr(c.asr, "no_such_key")


class TestFindConfig:
    """配置文件查找。"""

    def test_env_points_to_existing(self, tmp_path, monkeypatch):
        p = tmp_path / "custom.toml"
        p.write_text("[asr]\nbackend = \"x\"\n", encoding="utf-8")
        monkeypatch.setenv("UHURA_CONFIG", str(p))
        from uhura.config import find_config

        assert find_config() == p

    def test_env_missing_file_raises(self, tmp_path, monkeypatch):
        monkeypatch.setenv("UHURA_CONFIG", str(tmp_path / "nope.toml"))
        from uhura.config import find_config

        with pytest.raises(FileNotFoundError, match="不存在"):
            find_config()

    def test_walks_up(self, tmp_path, monkeypatch):
        monkeypatch.delenv("UHURA_CONFIG", raising=False)
        (tmp_path / "uhura.toml").write_text("[asr]\n", encoding="utf-8")
        sub = tmp_path / "a" / "b"
        sub.mkdir(parents=True)

        from uhura.config import find_config

        monkeypatch.chdir(sub)
        assert find_config() == tmp_path / "uhura.toml"

    def test_not_found(self, tmp_path, monkeypatch):
        monkeypatch.delenv("UHURA_CONFIG", raising=False)
        from uhura.config import find_config

        monkeypatch.chdir(tmp_path)
        # 临时目录的父级可能没有配置，容忍 None 或找到上级
        result = find_config()
        assert result is None or result.name == "uhura.toml"

    def test_env_overrides_search(self, tmp_path, monkeypatch):
        (tmp_path / "uhura.toml").write_text("[asr]\n", encoding="utf-8")
        custom = tmp_path / "custom.toml"
        custom.write_text("[asr]\n", encoding="utf-8")
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("UHURA_CONFIG", str(custom))

        from uhura.config import find_config

        assert find_config() == custom

    def test_load_config_uses_env(self, tmp_path, monkeypatch):
        p = tmp_path / "env.toml"
        p.write_text('[asr]\nbackend = "from_env"\n', encoding="utf-8")
        monkeypatch.setenv("UHURA_CONFIG", str(p))

        c = load_config()
        assert c.asr.backend == "from_env"


class TestAsrInitialPrompt:
    """ASR 提示词配置。"""

    def test_default_empty(self):
        assert ASRConfig().initial_prompt == ""

    def test_from_toml(self, tmp_path):
        p = tmp_path / "uhura.toml"
        p.write_text(
            '[asr]\ninitial_prompt = "Kirk. Spock."\n',
            encoding="utf-8",
        )
        c = load_config(p)
        assert c.asr.initial_prompt == "Kirk. Spock."

    def test_omitted_keeps_empty(self, tmp_path):
        p = tmp_path / "uhura.toml"
        p.write_text("[asr]\nlanguage = \"en\"\n", encoding="utf-8")
        assert load_config(p).asr.initial_prompt == ""
