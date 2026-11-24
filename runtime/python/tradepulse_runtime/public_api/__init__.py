"""Public 8080 API (Python replacement for the Spring Boot bootstrap module)."""

from __future__ import annotations

__all__ = ["create_app"]


def create_app(*args, **kwargs):  # pragma: no cover - thin re-export
    from tradepulse_runtime.public_api.main import create_app as _create_app

    return _create_app(*args, **kwargs)