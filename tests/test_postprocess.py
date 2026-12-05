#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""转写后处理测试：幻觉过滤、切句、碎片合并。"""
from uhura.core.types import Segment, Word
from uhura.postprocess import (
    MAX_CHARS,
    MIN_DUR,
    is_hallucination,
    is_sentence_end,
    merge_fragments,
    postprocess,
    split_by_words,
)


def words(*pairs):
    """便捷构造 Word 列表：("word", start, end)。"""
    return [Word(word=w, start=s, end=e) for w, s, e in pairs]


class TestIsHallucination:
    """幻觉判定。"""

    def test_known_phrase(self):
        assert is_hallucination("Thank you.", 30.0)

    def test_short_text_long_duration(self):
        assert is_hallucination("Oh yeah", 20.0)

    def test_normal_line(self):
        assert not is_hallucination("Captain's log, stardate 1533.6.", 3.0)

    def test_long_text_long_duration(self):
        text = "This is a complete sentence with many words in it."
        assert not is_hallucination(text, 15.0)

    def test_case_insensitive(self):
        assert is_hallucination("THANK YOU", 5.0)


class TestIsSentenceEnd:
    """句末判定（缩写不结束）。"""

    def test_period(self):
        assert is_sentence_end("trap.")

    def test_question(self):
        assert is_sentence_end("Nellis?")

    def test_exclamation(self):
        assert is_sentence_end("Annihilate!")

    def test_abbreviation_not_end(self):
        assert not is_sentence_end("Mr.")
        assert not is_sentence_end("Dr.")
        assert not is_sentence_end("Lt.")

    def test_no_punctuation(self):
        assert not is_sentence_end("word")

    def test_trailing_quote(self):
        assert is_sentence_end('stop."')


class TestSplitByWords:
    """按词切句。"""

    def test_sentence_boundary(self):
        seg = Segment(
            start=0, end=5, text="Hello. World.",
            words=words(("Hello.", 0, 2), (" ", 2, 2.1),
                        ("World.", 3, 5)),
        )
        chunks = split_by_words(seg)
        assert len(chunks) == 2
        assert chunks[0].text == "Hello."

    def test_abbreviation_kept_together(self):
        seg = Segment(
            start=0, end=2, text="Mr. Evans.",
            words=words(("Mr.", 0, 0.5), (" ", 0.5, 0.6),
                        ("Evans.", 0.6, 2)),
        )
        chunks = split_by_words(seg)
        assert len(chunks) == 1
        assert "Mr." in chunks[0].text

    def test_long_duration_split(self):
        # 超过 MAX_DUR 强制切分
        seg = Segment(
            start=0, end=10, text="a b c d e f g h",
            words=words(
                ("a ", 0, 1), ("b ", 1, 2), ("c ", 2, 3),
                ("d ", 3, 4), ("e ", 4, 5), ("f ", 5, 6),
                ("g ", 6, 7), ("h", 7, 10),
            ),
        )
        chunks = split_by_words(seg)
        assert len(chunks) > 1
        for c in chunks:
            assert c.end - c.start <= 10

    def test_no_words_returns_self(self):
        seg = Segment(start=0, end=1, text="Hello")
        assert split_by_words(seg) == [seg]

    def test_max_chars_split(self):
        long_word = "x" * (MAX_CHARS + 10)
        seg = Segment(
            start=0, end=3, text=long_word,
            words=words((long_word, 0, 3)),
        )
        chunks = split_by_words(seg)
        assert len(chunks) >= 1


class TestMergeFragments:
    """碎片合并。"""

    def test_merge_short_fragment(self):
        segs = [
            Segment(start=0, end=1, text="Mr."),
            Segment(start=1.05, end=2, text="Evans."),
        ]
        merged = merge_fragments(segs)
        assert len(merged) == 1
        assert merged[0].text == "Mr. Evans."

    def test_no_merge_session_gap(self):
        segs = [
            Segment(start=0, end=1, text="Line one."),
            Segment(start=1.05, end=2, text="Line two."),
        ]
        assert len(merge_fragments(segs)) == 2

    def test_no_merge_large_gap(self):
        segs = [
            Segment(start=0, end=1, text="Mr."),
            Segment(start=2, end=3, text="Evans."),
        ]
        assert len(merge_fragments(segs)) == 2

    def test_empty(self):
        assert merge_fragments([]) == []


class TestPostprocess:
    """整体后处理。"""

    def test_filters_hallucination(self):
        segs = [
            Segment(start=0, end=3, text="Real line here."),
            Segment(start=100, end=130, text="Thank you."),
        ]
        out = postprocess(segs)
        assert len(out) == 1
        assert "Real" in out[0].text

    def test_filters_empty(self):
        segs = [
            Segment(start=0, end=1, text=""),
            Segment(start=1, end=2, text="   "),
            Segment(start=2, end=3, text="ok"),
        ]
        assert len(postprocess(segs)) == 1

    def test_min_duration(self):
        segs = [Segment(start=10, end=10.01, text="hi")]
        out = postprocess(segs)
        assert out[0].end - out[0].start >= MIN_DUR

    def test_no_overlap(self):
        segs = [
            Segment(start=0, end=5, text="A"),
            Segment(start=3, end=8, text="B"),
        ]
        out = postprocess(segs)
        for i in range(1, len(out)):
            assert out[i].start >= out[i - 1].end

    def test_sorted_preserved(self):
        segs = [
            Segment(start=0, end=1, text="first"),
            Segment(start=2, end=3, text="second"),
            Segment(start=4, end=5, text="third"),
        ]
        out = postprocess(segs)
        starts = [s.start for s in out]
        assert starts == sorted(starts)
