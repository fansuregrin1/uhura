#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""注册表测试。"""
import pytest

from uhura.core.registry import get, names, register


class TestRegister:
    """注册与查找。"""

    def test_register_and_get(self):
        reg = {}

        @register(reg, "demo")
        class Demo:
            pass

        assert get(reg, "demo") is Demo
        assert names(reg) == ["demo"]

    def test_duplicate_rejected(self):
        reg = {}

        @register(reg, "dup")
        class A:
            pass

        with pytest.raises(ValueError, match="已注册"):
            @register(reg, "dup")
            class B:
                pass

    def test_unknown_name(self):
        reg = {}
        with pytest.raises(KeyError, match="未知后端"):
            get(reg, "nope")

    def test_error_lists_available(self):
        reg = {}
        register(reg, "alpha")(object)
        register(reg, "beta")(object)
        with pytest.raises(KeyError) as exc:
            get(reg, "gamma")
        assert "alpha" in str(exc.value)
        assert "beta" in str(exc.value)

    def test_names_sorted(self):
        reg = {}
        for n in ("z", "a", "m"):
            register(reg, n)(object)
        assert names(reg) == ["a", "m", "z"]

    def test_empty_registry_message(self):
        with pytest.raises(KeyError, match="空"):
            get({}, "x")


class TestBuiltinRegistries:
    """内置注册表内容。"""

    def test_asr_registered(self):
        import uhura.backends  # noqa: F401
        from uhura.asr import available

        assert "mlx_whisper" in available()

    def test_translator_registered(self):
        import uhura.backends  # noqa: F401
        from uhura.translator import available

        assert "deepseek" in available()

    def test_renderers_registered(self):
        import uhura.renderer  # noqa: F401
        from uhura.renderer import available

        r = available()
        assert "srt" in r
        assert "ass" in r
