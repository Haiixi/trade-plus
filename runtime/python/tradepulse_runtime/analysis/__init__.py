"""Shared analysis core injected into chart / strategy sandboxes.

``trend_core.py``, ``smc_core.py`` and ``permission_core.py`` are plain,
import-free modules so the same source can be executed inside the restricted
namespaces used by the chart and indicator workers. The host prepends
``core_prelude()`` before executing a user chart study or strategy, which makes
the ``core_*`` functions available without granting the sandbox an ``import``
statement.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

CORE_FILES = ("trend_core.py", "smc_core.py", "permission_core.py")
CORE_NAMES = (
    "core_interval_seconds",
    "core_htf_interval",
    "core_infer_interval",
    "core_interval_label",
    "core_epoch",
    "core_format_time",
    "core_resample_bars",
    "core_has_gap",
    "core_atr",
    "core_atr_series",
    "core_supertrend_directions",
    "core_supertrend_direction",
    "core_confirmed_pivots",
    "core_leg_transition",
    "core_structure_events",
    "core_latest_event",
    "core_order_block_for_event",
    "core_fair_value_gaps",
    "core_equal_highs_lows",
    "core_liquidity_sweep",
    "core_detect_idm",
    "core_entry_confirmation",
    "core_premium_discount",
    "core_zone_buffer",
    "core_stop_for_zone",
    "core_select_zone",
    "core_zone_ttl",
    "core_build_zones",
    "core_zone_is_usable",
    "core_resolve_stop_zone",
    "core_trend_regime",
    "core_trend_strength",
    "core_htf_structure_bias",
    "core_htf_structure_point",
    "core_mtf_zone",
    "core_ltf_trigger",
    "core_permission_state",
)


@lru_cache(maxsize=1)
def core_prelude() -> str:
    """Return the source text of the shared analysis core (import-free)."""
    package_dir = Path(__file__).resolve().parent
    parts = []
    for name in CORE_FILES:
        text = (package_dir / name).read_text(encoding="utf-8")
        lines = [
            line
            for line in text.splitlines()
            if not line.startswith("from __future__ import")
        ]
        parts.append("\n".join(lines).strip())
    header = (
        "# --- TradePulse shared analysis core (auto-injected; do not edit here) ---\n"
    )
    return header + "\n\n".join(parts) + "\n"


def core_namespace() -> dict:
    """Execute the prelude into a fresh namespace.

    Mirrors the sandbox layout where ``trend_core`` and ``smc_core`` share one
    namespace (SMC zone helpers call trend helpers such as ``core_atr_series``).
    Used by unit tests that need the combined namespace without a sandbox.
    """
    namespace: dict = {}
    exec(compile(core_prelude(), "<analysis-core>", "exec"), namespace)
    return namespace
