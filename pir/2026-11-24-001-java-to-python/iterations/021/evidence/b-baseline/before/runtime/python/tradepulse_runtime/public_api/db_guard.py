"""One-shot pre-migration database target check for Compose.

Flyway cannot run the public API's Python settings guard, so Compose invokes
this module before ``db-migrate``. It fails closed when the JDBC target, the
legacy API DSN, or the worker DSN name different databases.
"""

from __future__ import annotations

import os
import sys

from tradepulse_runtime.public_api.config import ConfigError, Settings


def main() -> int:
    env = dict(os.environ)
    env.setdefault("TRADEPULSE_JWT_SECRET", "db-config-check-placeholder-secret-32b")
    try:
        settings = Settings.from_env(env)
    except ConfigError as ex:
        print(f"database configuration rejected: {ex}", file=sys.stderr)
        return 2
    if settings.database_url is None:
        print("database configuration rejected: no database target", file=sys.stderr)
        return 2
    print("database targets are consistent")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())