from __future__ import annotations

import os
from pathlib import Path

from .health import check_health


def main() -> None:
    path = Path(os.getenv("COLLECTOR_HEALTH_PATH", "/var/lib/tradepulse-collector/health.json"))
    max_age = int(os.getenv("HEALTH_MAX_RECONCILE_AGE_SECONDS", "900"))
    healthy, message = check_health(path, max_age)
    print(message)
    raise SystemExit(0 if healthy else 1)


if __name__ == "__main__":
    main()
