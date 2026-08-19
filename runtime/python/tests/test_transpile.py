"""Unit tests for dialect transpile."""

from __future__ import annotations

import ast

import pytest

from tradepulse_runtime.transpile.aiscript import TranspileError
from tradepulse_runtime.transpile.service import transpile


def test_aiscript_sma_cross_compiles():
    src = '{"kind":"sma_cross","fast":10,"slow":30}'
    out = transpile("AISCRIPT", src)
    ast.parse(out)
    assert "def on_bar(ctx):" in out


def test_pine_sma_cross_compiles():
    src = """
//@version=5
fast = ta.sma(close, 10)
slow = ta.sma(close, 30)
ta.crossover(fast, slow)
ta.crossunder(fast, slow)
"""
    out = transpile("PINE_SCRIPT", src)
    ast.parse(out)
    assert "def on_bar(ctx):" in out


def test_pine_like_alias():
    src = "ta.sma(close, 5)\nta.sma(close, 20)\nta.crossover(a,b)\nta.crossunder(a,b)"
    out = transpile("PINE_LIKE", src)
    assert "def on_bar(ctx):" in out


def test_pine_unsupported_strategy():
    with pytest.raises(TranspileError, match="unsupported"):
        transpile("PINE_SCRIPT", "strategy.entry('L', strategy.long)")


def test_aiscript_bad_kind():
    with pytest.raises(TranspileError, match="unsupported"):
        transpile("AISCRIPT", '{"kind":"macd","fast":1,"slow":2}')
