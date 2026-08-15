from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import time
from typing import Any


class CollectorHealth:
    def __init__(self, path: Path, venue: str, product_type: str):
        self.path = path
        self.state: dict[str, Any] = {
            "venue": venue,
            "productType": product_type,
            "startedAt": _now(),
            "lastReconcileSuccess": None,
            "lastIngestSuccess": None,
            "lastWsMessage": None,
            "lastError": None,
            "pending": 0,
            "dead": 0,
            "maxMissingBarsIn72h": 0,
            "maxLagSeconds": -1,
        }
        self._last_ws_write = 0.0
        self._write()

    def reconcile_succeeded(self) -> None:
        self.state["lastReconcileSuccess"] = _now()
        self.state["lastError"] = None
        self._write()

    def ingest_succeeded(self) -> None:
        self.state["lastIngestSuccess"] = _now()
        self.state["lastError"] = None
        self._write()

    def ws_message_received(self) -> None:
        if time.monotonic() - self._last_ws_write < 10.0:
            return
        self._last_ws_write = time.monotonic()
        self.state["lastWsMessage"] = _now()
        self._write()

    def failed(self, error: Exception | str) -> None:
        self.state["lastError"] = str(error)[:1000]
        self._write()

    def outbox_status(self, pending: int, dead: int) -> None:
        self.state["pending"] = pending
        self.state["dead"] = dead
        self._write()

    def data_quality(self, quality: dict[str, dict[str, int]]) -> None:
        if not quality:
            return
        self.state["maxMissingBarsIn72h"] = max(
            item.get("missingBarsIn72h", 0) for item in quality.values()
        )
        self.state["maxLagSeconds"] = max(
            item.get("lagSeconds", -1) for item in quality.values()
        )
        self._write()

    def _write(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_text(
            json.dumps(self.state, separators=(",", ":"), sort_keys=True),
            encoding="utf-8",
        )
        temporary.replace(self.path)


def check_health(path: Path, max_reconcile_age_seconds: int) -> tuple[bool, str]:
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return False, f"health state unavailable: {exc}"
    if int(state.get("dead", 0)) > 0:
        return False, f"outbox dead={state['dead']}"
    if int(state.get("maxMissingBarsIn72h", 0)) > 0:
        return False, f"missing bars in 72h={state['maxMissingBarsIn72h']}"
    if int(state.get("maxLagSeconds", -1)) > max_reconcile_age_seconds:
        return False, f"marketdata lag={state['maxLagSeconds']}s"
    raw_reconcile = state.get("lastReconcileSuccess")
    if not raw_reconcile:
        return False, "initial reconciliation has not succeeded"
    reconciled_at = datetime.fromisoformat(str(raw_reconcile).replace("Z", "+00:00"))
    age = (datetime.now(timezone.utc) - reconciled_at).total_seconds()
    if age > max_reconcile_age_seconds:
        return False, f"last reconciliation is {int(age)}s old"
    return True, "ok"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
