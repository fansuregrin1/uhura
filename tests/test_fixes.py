#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""修正补丁测试。"""
import json

from uhura.core.types import Cue
from uhura.fixes import (
    Fix,
    add,
    apply_to_cues,
    apply_to_file,
    fixes_path,
    load,
    normalize,
    save,
)


class TestNormalize:
    """文本归一化。"""

    def test_lowercase(self):
        assert normalize("Hello") == "hello"

    def test_strip_punct(self):
        assert normalize("Green finder.") == "green finder"

    def test_collapse_space(self):
        assert normalize("  a   b  ") == "a b"

    def test_question_mark(self):
        assert normalize("What?") == "what"


class TestApplyToCues:
    """应用补丁。"""

    def test_replace_by_index(self):
        cues = [
            Cue(start=0, end=1, lines=["first"]),
            Cue(start=1, end=2, lines=["Green finder."]),
        ]
        fixes = [Fix(index=2, corrected="Green! Find her.")]
        applied, unmatched = apply_to_cues(cues, fixes)
        assert applied == 1
        assert unmatched == []
        assert cues[1].lines[0] == "Green! Find her."

    def test_replace_by_text(self):
        cues = [Cue(start=0, end=1, lines=["Green finder."])]
        fixes = [Fix(original="Green finder.", corrected="Green! Find her.")]
        applied, _ = apply_to_cues(cues, fixes)
        assert applied == 1
        assert cues[0].lines[0] == "Green! Find her."

    def test_bilingual_replaces_english_only(self):
        cues = [Cue(start=0, end=1, lines=["格林，发现者。", "Green finder."])]
        fixes = [Fix(index=1, corrected="Green! Find her.")]
        apply_to_cues(cues, fixes)
        assert cues[0].lines[0] == "格林，发现者。"
        assert cues[0].lines[1] == "Green! Find her."

    def test_delete_when_empty(self):
        cues = [
            Cue(start=0, end=1, lines=["keep"]),
            Cue(start=1, end=2, lines=["pls"]),
            Cue(start=2, end=3, lines=["also keep"]),
        ]
        fixes = [Fix(index=2, corrected="")]
        applied, _ = apply_to_cues(cues, fixes)
        assert applied == 1
        assert len(cues) == 2
        assert [c.lines[0] for c in cues] == ["keep", "also keep"]

    def test_unmatched_reported(self):
        cues = [Cue(start=0, end=1, lines=["a"])]
        fixes = [Fix(index=99, original="not here", corrected="x")]
        applied, unmatched = apply_to_cues(cues, fixes)
        assert applied == 0
        assert unmatched == [0]

    def test_empty_fixes(self):
        cues = [Cue(start=0, end=1, lines=["a"])]
        assert apply_to_cues(cues, []) == (0, [])

    def test_index_out_of_range_falls_back_to_text(self):
        cues = [Cue(start=0, end=1, lines=["hello"])]
        fixes = [Fix(index=99, original="hello", corrected="hi")]
        applied, _ = apply_to_cues(cues, fixes)
        assert applied == 1
        assert cues[0].lines[0] == "hi"


class TestFileIO:
    """补丁文件读写。"""

    def test_save_and_load(self, tmp_path):
        base = tmp_path / "ep"
        fixes = [
            Fix(index=1, original="a", corrected="b", note="test"),
        ]
        p = save(base, fixes)
        assert p.exists()

        loaded = load(base)
        assert len(loaded) == 1
        assert loaded[0].corrected == "b"
        assert loaded[0].note == "test"

    def test_load_missing(self, tmp_path):
        assert load(tmp_path / "nope") == []

    def test_keeps_delete_entries(self, tmp_path):
        base = tmp_path / "ep"
        save(base, [Fix(index=1, corrected="")])
        loaded = load(base)
        assert len(loaded) == 1
        assert loaded[0].corrected == ""

    def test_add_replaces_same_index(self, tmp_path):
        base = tmp_path / "ep"
        add(base, 1, "a", "b")
        add(base, 1, "a", "c")
        loaded = load(base)
        assert len(loaded) == 1
        assert loaded[0].corrected == "c"

    def test_add_sorted(self, tmp_path):
        base = tmp_path / "ep"
        add(base, 5, "e", "E")
        add(base, 2, "b", "B")
        loaded = load(base)
        assert [f.index for f in loaded] == [2, 5]

    def test_fixes_path(self, tmp_path):
        base = tmp_path / "ep"
        assert fixes_path(base).name == "ep.fixes.json"

    def test_json_format(self, tmp_path):
        base = tmp_path / "ep"
        p = save(base, [Fix(index=1, original="a", corrected="b")])
        data = json.loads(p.read_text())
        assert data[0]["index"] == 1
        assert data[0]["corrected"] == "b"


class TestApplyToFile:
    """应用到 SRT 文件。"""

    def test_roundtrip(self, tmp_path):
        src = tmp_path / "ep.en.srt"
        src.write_text(
            "1\n00:00:01,000 --> 00:00:02,000\nGreen finder.\n",
            encoding="utf-8",
        )
        base = tmp_path / "ep"
        save(base, [Fix(index=1, corrected="Green! Find her.")])

        dst = tmp_path / "out.srt"
        applied = apply_to_file(src, dst, base)
        assert applied == 1
        assert "Green! Find her." in dst.read_text()
