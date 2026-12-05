#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jellyfin 字幕命名测试。

重点：语言代码误判（"bi" 是 Bislama）。
"""
import pytest

from uhura.jellyfin import is_language_code, subtitle_name


class TestIsLanguageCode:
    """ISO 639 判定。"""

    def test_two_letter_codes(self):
        for code in ("en", "zh", "de", "ja", "bi"):
            assert is_language_code(code), code

    def test_bi_is_bislama(self):
        # "bi" 是 Bislama，必须被识别为语言代码
        assert is_language_code("bi")

    def test_three_letter_codes(self):
        for code in ("eng", "zho", "jpn"):
            assert is_language_code(code)

    def test_script_subtag(self):
        assert is_language_code("zh-Hans")
        assert is_language_code("zh-Hant")

    def test_region_subtag(self):
        assert is_language_code("en-GB")
        assert is_language_code("zh-CN")

    def test_chinese_text_not_code(self):
        assert not is_language_code("简体双语")
        assert not is_language_code("简英")

    def test_english_word_not_code(self):
        assert not is_language_code("chinese")
        assert not is_language_code("bilingual")

    def test_mixed_label_not_code(self):
        # 中文标签不可能是语言代码
        assert not is_language_code("中英双语")

    def test_empty(self):
        assert not is_language_code("")

    def test_chs_cht_not_iso(self):
        # chs / cht 不是 ISO 639 代码
        assert not is_language_code("chs")
        assert not is_language_code("cht")


class TestSubtitleName:
    """字幕文件名生成。"""

    def test_basic(self):
        name = subtitle_name("Movie", "en")
        assert name == "Movie.en.srt"

    def test_custom_ext(self):
        assert subtitle_name("Movie", "en", ext="ass") == "Movie.en.ass"

    def test_with_title(self):
        name = subtitle_name(
            "Star.Trek.TOS.S01E02.Charlie.X",
            "zh-Hans",
            "简体双语",
        )
        assert name == (
            "Star.Trek.TOS.S01E02.Charlie.X.简体双语.zh-Hans.srt"
        )

    def test_title_bi_rejected(self):
        # "bi" 会被当语言代码，必须拒绝
        with pytest.raises(ValueError, match="语言代码"):
            subtitle_name("Movie", "zh-Hans", "bi")

    def test_title_en_chinese_rejected(self):
        with pytest.raises(ValueError, match="语言代码"):
            subtitle_name("Movie", "zh-Hans", "en-chinese")

    def test_invalid_lang_rejected(self):
        with pytest.raises(ValueError, match="语言代码"):
            subtitle_name("Movie", "简体")

    def test_preserves_dots_in_stem(self):
        # 基名里的点不能被吃掉
        name = subtitle_name("S01E02.Charlie.X", "zh-Hans", "简体双语")
        assert "S01E02.Charlie.X." in name

    def test_chinese_title_ok(self):
        name = subtitle_name("Movie", "zh-Hans", "简英")
        assert name == "Movie.简英.zh-Hans.srt"

    def test_empty_title(self):
        assert subtitle_name("Movie", "zh-Hans", "") == "Movie.zh-Hans.srt"
