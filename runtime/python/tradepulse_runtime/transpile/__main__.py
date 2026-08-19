"""CLI: read JSON stdin {dialect, sourceText} → stdout {executableSource} or exit 1."""

from __future__ import annotations

import json
import sys

from tradepulse_runtime.transpile.aiscript import TranspileError
from tradepulse_runtime.transpile.service import transpile


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError as ex:
        print(json.dumps({"message": f"invalid JSON: {ex}"}), file=sys.stderr)
        return 1
    dialect = str(payload.get("dialect", ""))
    source = payload.get("sourceText", "")
    if not isinstance(source, str):
        print(json.dumps({"message": "sourceText must be string"}), file=sys.stderr)
        return 1
    try:
        executable = transpile(dialect, source)
    except TranspileError as ex:
        print(json.dumps({"message": str(ex)}), file=sys.stderr)
        return 1
    print(json.dumps({"executableSource": executable, "contractVersion": "1"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
