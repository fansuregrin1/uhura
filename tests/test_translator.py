#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""翻译工厂测试（用假后端，不调真实 API）。"""
from uhura.core.types import Cue
from uhura.glossary import Glossary
from uhura.translator.factory import (
    _translate_chunk,
    batch_translate,
    make_bilingual,
    repass,
)


class FakeBackend:
    """可编程的假翻译后端。"""

    def __init__(self, fail_batch=False, fail_all=False, prefix="译:"):
        self.name = "fake"
        self.fail_batch = fail_batch
        self.fail_all = fail_all
        self.prefix = prefix
        self.calls = []

    def translate(self, texts, context=""):
        self.calls.append(list(texts))
        if self.fail_all or (self.fail_batch and len(texts) > 1):
            raise RuntimeError("模拟失败")
        return [self.prefix + t for t in texts]


class TestTranslateChunk:
    """单批翻译的三级重试。"""

    def test_normal(self):
        b = FakeBackend()
        out = _translate_chunk(b, ["a", "b"], "")
        assert out == ["译:a", "译:b"]

    def test_batch_fail_falls_back_to_single(self):
        b = FakeBackend(fail_batch=True)
        out = _translate_chunk(b, ["a", "b"], "")
        # 逐条重试成功
        assert out == ["译:a", "译:b"]
        # 第一批整批 + 两次单条
        assert len(b.calls) == 3

    def test_all_fail_returns_original(self):
        b = FakeBackend(fail_all=True)
        out = _translate_chunk(b, ["a", "b"], "")
        assert out == ["a", "b"]

    def test_wrong_length_falls_back(self):
        class ShortBackend:
            name = "short"

            def translate(self, texts, context=""):
                return texts[:1]

        out = _translate_chunk(ShortBackend(), ["a", "b"], "")
        assert len(out) == 2


class TestBatchTranslate:
    """分批翻译。"""

    def test_batching(self):
        b = FakeBackend()
        out = batch_translate(b, [f"t{i}" for i in range(35)], batch_size=15)
        assert len(out) == 35
        # 15 + 15 + 5 = 3 批
        assert len(b.calls) == 3
        assert len(b.calls[-1]) == 5

    def test_empty(self):
        assert batch_translate(FakeBackend(), []) == []

    def test_glossary_in_context(self):
        class Capture(FakeBackend):
            contexts = []

            def translate(self, texts, context=""):
                self.contexts.append(context)
                return super().translate(texts, context)

        c = Capture()
        g = Glossary(name="测试", entries={"hello": "你好"})
        batch_translate(c, ["hello"], glossary=g)
        assert "你好" in c.contexts[0]


class TestRepass:
    """自动重译。"""

    def test_fixes_leak(self):
        class Fixer:
            name = "fixer"
            n = 0

            def translate(self, texts, context=""):
                self.n += 1
                # 第一次返回带英文的，第二次返回正确译文
                if self.n == 1:
                    return texts
                return [t.replace("maneuver", "机动") for t in texts]

        b = Fixer()
        singles = ["Now maneuvering to approach."]
        first = b.translate(singles)
        fixed = repass(b, singles, first, max_rounds=1)
        assert "maneuver" not in fixed[0]
        assert "机动" in fixed[0]

    def test_no_issues_no_call(self):
        class Counter:
            name = "c"
            n = 0

            def translate(self, texts, context=""):
                self.n += 1
                return texts

        b = Counter()
        singles = ["Captain's log, stardate 1533.6."]
        good = ["舰长日志，星历1533.6。"]
        out = repass(b, singles, good)
        assert out == good
        assert b.n == 0

    def test_failure_keeps_original(self):
        class AlwaysFail:
            name = "fail"

            def translate(self, texts, context=""):
                raise RuntimeError("nope")

        singles = ["Now maneuvering."]
        first = ["现在正 maneuver。"]
        out = repass(AlwaysFail(), singles, first)
        assert out[0] == first[0]


class TestMakeBilingual:
    """双语组装。"""

    def test_two_lines(self):
        cues = [Cue(start=0, end=1, lines=["Hello"])]
        out = make_bilingual(cues, ["你好"])
        assert out[0].lines == ["你好", "Hello"]

    def test_timing_preserved(self):
        cues = [Cue(start=1.5, end=3.25, lines=["Hi"])]
        out = make_bilingual(cues, ["嗨"])
        assert out[0].start == 1.5
        assert out[0].end == 3.25

    def test_multi_line_english_joined(self):
        cues = [Cue(start=0, end=1, lines=["line one", "line two"])]
        out = make_bilingual(cues, ["多行"])
        assert out[0].lines[1] == "line one line two"
