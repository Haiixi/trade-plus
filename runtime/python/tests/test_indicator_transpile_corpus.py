"""Rebuilt regression corpus for the Pine v5 indicator transpiler.

设计文档 docs/superpowers/specs/2026-11-22-indicator-output-contract-mtf-design.md 的
P0 验收引用了一份「16 例常见 TradingView 指标语料」，但原脚本从未入库。本模块按设计
文档第 8 节附录的类别重建语料（fixtures/pine_corpus），并把 P0 补洞后的期望状态固化
为回归：12/16 = 75% 通过；其余 4 例（13–16）的缺口属 P1 及后续阶段，排期见
docs/superpowers/plans/2026-11-22-indicator-output-contract-mtf.md。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tradepulse_runtime.indicator_transpile import transpile

CORPUS_DIR = Path(__file__).resolve().parent / "fixtures" / "pine_corpus"

# 预期失败的语料：键为文件名 id，值为预期的错误子串；
# None 表示只要求失败、不限定文案（15_swing_points 的代码块友好报错按排期在 P1 提供）。
KNOWN_GAPS: dict[str, str | None] = {
    "13_supertrend": "ta.supertrend",
    "14_heikin_ashi": ":=",
    "15_swing_points": None,
    "16_mtf_daily": "request.security",
}

# 降级/口径差异必须可见（带警告）而非静默：键为文件名 id，值为警告中应出现的字样。
WARNING_PROBES: dict[str, str] = {
    "08_cond_color": "条件着色",
    "12_vwap": "ta.vwap",
}

SCRIPT_PATHS = sorted(CORPUS_DIR.glob("*.pine"))
SCRIPT_IDS = [path.stem for path in SCRIPT_PATHS]


@pytest.mark.parametrize("script_path", SCRIPT_PATHS, ids=SCRIPT_IDS)
def test_corpus_script_matches_expected_state(script_path: Path) -> None:
    source = script_path.read_text(encoding="utf-8")
    result = transpile(source)
    if script_path.stem not in KNOWN_GAPS:
        assert result["status"] == "OK", result
        assert result["meta"]["series"], result
        probe = WARNING_PROBES.get(script_path.stem)
        if probe is not None:
            assert result["warnings"], result
            assert any(probe in warning for warning in result["warnings"]), result
        return
    if result["status"] == "OK":
        pytest.fail(
            f"预期失败但已转译成功，请更新语料期望（KNOWN_GAPS）: {script_path.stem} -> {result}"
        )
    error = result.get("error") or ""
    assert error, result
    assert "internal error" not in error, result
    expected = KNOWN_GAPS[script_path.stem]
    if expected is not None:
        assert expected in error, result


def test_corpus_ok_count_matches_expected_state() -> None:
    results = {
        path.stem: transpile(path.read_text(encoding="utf-8")) for path in SCRIPT_PATHS
    }
    ok_ids = sorted(stem for stem, result in results.items() if result["status"] == "OK")
    assert len(ok_ids) == 12, (
        f"P0 补洞后期望 12/16 = 75% 通过，实测 {len(ok_ids)}: {ok_ids}"
    )
