#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""端到端测试：用假后端跑完整流水线（不调真实 ASR/API）。"""
from pathlib import Path

import pytest

from uhura import config
from uhura.core.naming import output_paths
from uhura.core.pipeline import process_one


class FakeASR:
    """假 ASR：返回固定两段。"""

    name = "fake_asr"

    def __init__(self, **kwargs):
        self.kwargs = kwargs

    def transcribe(self, video, language="en"):
        from uhura.core.types import Segment, Transcript

        segs = [
            Segment(start=1.0, end=3.0, text="Captain's log."),
            Segment(start=4.0, end=6.0, text="We are approaching."),
        ]
        return Transcript(
            segments=segs,
            language=language,
            asr_output={"segments": [{"start": 1.0, "text": "C'log."}]},
            source=Path(video),
            backend=self.name,
            asr_segment_count=len(segs),
        )


class FakeTranslator:
    """假翻译：加前缀。"""

    name = "fake_tr"

    def __init__(self, **kwargs):
        pass

    def translate(self, texts, context=""):
        return [f"译:{t}" for t in texts]


@pytest.fixture
def fake_backends(monkeypatch):
    """把假后端注册进注册表。"""
    from uhura.core.registry import ASR_REGISTRY, TRANSLATOR_REGISTRY

    monkeypatch.setitem(ASR_REGISTRY, "fake_asr", FakeASR)
    monkeypatch.setitem(TRANSLATOR_REGISTRY, "fake_tr", FakeTranslator)


@pytest.fixture
def video(tmp_path):
    """假视频文件（流水线不真读它，假 ASR 也不读）。"""
    v = tmp_path / "Star.Trek.TOS.S01E01.Test.mkv"
    v.write_text("fake video")
    return v


@pytest.fixture
def cfg():
    """使用假后端的配置。"""
    c = config.Config()
    c.asr.backend = "fake_asr"
    c.translator.backend = "fake_tr"
    c.translator.glossary = ""
    return c


class TestFullRun:
    """完整跑一遍。"""

    def test_creates_all_outputs(self, fake_backends, video, cfg,
                                 tmp_path):
        out = tmp_path / "out"
        assert process_one(video, out, cfg) is True

        base = out / video.stem
        for key, path in output_paths(base, cfg).items():
            assert path.exists(), key

    def test_english_srt_content(self, fake_backends, video, cfg,
                                 tmp_path):
        out = tmp_path / "out"
        process_one(video, out, cfg)

        p = output_paths(out / video.stem, cfg)["transcript"]
        text = p.read_text()
        assert "Captain's log." in text
        assert "We are approaching." in text

    def test_bilingual_srt_content(self, fake_backends, video, cfg,
                                   tmp_path):
        out = tmp_path / "out"
        process_one(video, out, cfg)

        p = output_paths(out / video.stem, cfg)["bilingual_srt"]
        text = p.read_text()
        assert "译:Captain's log." in text
        # 中文在上
        lines = text.splitlines()
        assert lines[2].startswith("译:")
        assert lines[3].startswith("Captain")

    def test_ass_content(self, fake_backends, video, cfg, tmp_path):
        out = tmp_path / "out"
        process_one(video, out, cfg)

        p = output_paths(out / video.stem, cfg)["bilingual_ass"]
        text = p.read_text()
        assert "Dialogue:" in text
        assert "Star Trek TOS S01E01 Test" in text
        assert "译:Captain's log." in text

    def test_asr_json_saved(self, fake_backends, video, cfg, tmp_path):
        import json

        out = tmp_path / "out"
        process_one(video, out, cfg)

        p = output_paths(out / video.stem, cfg)["asr"]
        data = json.loads(p.read_text())
        assert "segments" in data


class TestResume:
    """断点续跑。"""

    def test_skip_when_complete(self, fake_backends, video, cfg,
                                tmp_path, capsys):
        out = tmp_path / "out"
        process_one(video, out, cfg)
        capsys.readouterr()

        assert process_one(video, out, cfg) is True
        assert "跳过" in capsys.readouterr().out

    def test_regenerate_only_ass(self, fake_backends, video, cfg,
                                 tmp_path, capsys):
        out = tmp_path / "out"
        process_one(video, out, cfg)
        capsys.readouterr()

        # 删掉 ASS
        output_paths(out / video.stem, cfg)["bilingual_ass"].unlink()
        process_one(video, out, cfg)

        output = capsys.readouterr().out
        assert "ASR 跳过" in output
        assert "从已有双语 SRT 渲染" in output
        assert output_paths(out / video.stem, cfg)["bilingual_ass"].exists()

    def test_force_reruns(self, fake_backends, video, cfg, tmp_path,
                          capsys):
        out = tmp_path / "out"
        process_one(video, out, cfg)
        capsys.readouterr()

        process_one(video, out, cfg, force=True)
        output = capsys.readouterr().out
        assert "ASR" in output
        assert "翻译" in output


class TestFailure:
    """失败处理。"""

    def test_asr_failure_returns_false(self, monkeypatch, video, cfg,
                                       tmp_path):
        from uhura.core.registry import ASR_REGISTRY

        class Broken:
            name = "broken"

            def __init__(self, **kw):
                pass

            def transcribe(self, v, language="en"):
                raise RuntimeError("boom")

        monkeypatch.setitem(ASR_REGISTRY, "broken", Broken)
        cfg.asr.backend = "broken"

        assert process_one(video, tmp_path / "out", cfg) is False

    def test_partial_products_kept(self, monkeypatch, video, cfg,
                                   tmp_path):
        """翻译失败时，ASR 产物应保留。"""
        from uhura.core.registry import TRANSLATOR_REGISTRY

        monkeypatch.setitem(
            TRANSLATOR_REGISTRY, "boom_tr",
            type("B", (), {
                "name": "boom_tr",
                "__init__": lambda self, **kw: None,
                "translate": lambda self, t, context="": (
                    _ for _ in ()
                ).throw(RuntimeError("nope")),
            }),
        )
        cfg.asr.backend = "fake_asr"
        cfg.translator.backend = "boom_tr"

        from uhura.core.registry import ASR_REGISTRY
        ASR_REGISTRY.setdefault("fake_asr", FakeASR)

        out = tmp_path / "out"
        # 翻译失败不抛异常（batch_translate 会退回原文）
        result = process_one(video, out, cfg)
        base = out / video.stem
        # ASR 产物应该有
        assert output_paths(base, cfg)["transcript"].exists()
        assert result is True


class TestRendererFlags:
    """渲染开关。"""

    def test_no_ass(self, fake_backends, video, cfg, tmp_path):
        cfg.renderer.ass = False
        out = tmp_path / "out"
        process_one(video, out, cfg)

        base = out / video.stem
        paths = output_paths(base, cfg)
        assert "bilingual_srt" in paths
        assert "bilingual_ass" not in paths

    def test_no_srt(self, fake_backends, video, cfg, tmp_path):
        cfg.renderer.srt = False
        out = tmp_path / "out"
        process_one(video, out, cfg)

        base = out / video.stem
        paths = output_paths(base, cfg)
        assert "bilingual_srt" not in paths
        assert "bilingual_ass" in paths
