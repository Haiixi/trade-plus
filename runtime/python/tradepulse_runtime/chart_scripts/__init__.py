"""Built-in chart study reference sources.

Each entry maps a study name to the *path* of a plain Python module file whose
text is the user script. The chart host (``tradepulse_runtime.chart_compute``)
reads the file text and executes it inside its sandbox — these modules are
never imported as code by the host or by tests.
"""

from __future__ import annotations

from pathlib import Path

_PACKAGE_DIR = Path(__file__).resolve().parent

SOURCES: dict[str, Path] = {
    "supertrend_special_patterns": _PACKAGE_DIR / "supertrend_special_patterns.py",
}


def load_source(name: str) -> str:
    """Return the full source text of the named built-in chart study."""
    path = SOURCES.get(name)
    if path is None:
        raise ValueError(
            f"unknown chart study {name!r} (available: {sorted(SOURCES)})"
        )
    return path.read_text(encoding="utf-8")
