from __future__ import annotations

from pathlib import Path


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def test_compose_binds_flyway_api_and_all_workers_to_one_database():
    compose = (_repo_root() / "docker-compose.yml").read_text(encoding="utf-8")
    assert compose.count("${TRADEPULSE_JDBC_URL:-jdbc:postgresql://postgres:5432/tradepulse}") == 3
    assert "FLYWAY_URL: ${TRADEPULSE_JDBC_URL" in compose
    assert "SPRING_DATASOURCE_URL: ${TRADEPULSE_JDBC_URL" in compose
    worker_default = "${TRADEPULSE_WORKER_DSN:-postgresql://tradepulse:tradepulse@postgres:5432/tradepulse}"
    assert compose.count(f"PG_DSN: {worker_default}") == 4
    assert compose.count(f"TRADEPULSE_WORKER_DSN: {worker_default}") == 2
    # The old DSN is passed through only so Settings can fail closed on a target
    # that differs from the JDBC/worker database.
    assert "TRADEPULSE_PUBLIC_API_DSN: ${TRADEPULSE_PUBLIC_API_DSN:-}" in compose
    assert "db-config-check:" in compose
    assert "command: [\"python\", \"-m\", \"tradepulse_runtime.public_api.db_guard\"]" in compose
    assert "condition: service_completed_successfully" in compose


def test_both_8080_units_conflict_with_one_directed_stop_before_start_edge():
    deploy = _repo_root() / "deploy"
    python_unit = (deploy / "tradepulse-public-api.service").read_text(encoding="utf-8")
    java_unit = (deploy / "tradepulse-bootstrap.service").read_text(encoding="utf-8")

    assert "Conflicts=tradepulse-bootstrap.service" in python_unit
    assert "Conflicts=tradepulse-public-api.service" in java_unit
    # The migration direction (stop Java, then start Python) is ordered; the
    # reverse direction relies on Conflicts and the explicit ops step.
    assert "After=network-online.target postgresql.service tradepulse-bootstrap.service" in python_unit
    java_after = [line for line in java_unit.splitlines() if line.startswith("After=")]
    assert java_after
    assert all("tradepulse-public-api.service" not in line for line in java_after)


def _compose_settings(extra_env: dict[str, str]):
    import json
    import os
    import shutil
    import subprocess

    from tradepulse_runtime.public_api.config import Settings

    if shutil.which("docker") is None:
        import pytest

        pytest.skip("docker CLI unavailable")
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), **extra_env}
    result = subprocess.run(
        [
            "docker",
            "compose",
            "--env-file",
            "/dev/null",
            "--profile",
            "migrate",
            "--profile",
            "python-api",
            "--profile",
            "workers",
            "config",
            "--format",
            "json",
        ],
        capture_output=True,
        text=True,
        env=env,
    )
    if result.returncode != 0:
        import pytest

        pytest.skip(f"docker compose unavailable: {result.stderr.strip()[:120]}")
    services = json.loads(result.stdout)["services"]
    api_env = {
        key: value
        for key, value in services["public-api"]["environment"].items()
        if isinstance(value, str)
    }
    api_env["TRADEPULSE_JWT_SECRET"] = "test-secret-at-least-32-chars-long!!"
    return Settings.from_env(api_env), services


def test_compose_rendered_targets_accept_default_and_reject_split_configs():
    import pytest

    from tradepulse_runtime.public_api.config import ConfigError

    default, services = _compose_settings({})
    assert default.database_url is not None
    assert "postgres:5432/tradepulse" in default.database_url
    for name in ("strategy-runner", "backtest-worker", "execution-engine", "fusion-engine"):
        assert "postgres:5432/tradepulse" in services[name]["environment"]["PG_DSN"]

    # Legacy-only targets must fail instead of silently using the default JDBC.
    with pytest.raises(ConfigError, match="different databases"):
        _compose_settings({"TRADEPULSE_PUBLIC_API_DSN": "postgresql://old:5432/other"})

    with pytest.raises(ConfigError, match="different databases"):
        _compose_settings({"TRADEPULSE_JDBC_URL": "jdbc:postgresql://db.example:5544/demo"})

    consistent, services = _compose_settings(
        {
            "TRADEPULSE_JDBC_URL": "jdbc:postgresql://db.example:5544/demo",
            "TRADEPULSE_DB_USER": "u1",
            "TRADEPULSE_DB_PASSWORD": "p1",
            "TRADEPULSE_WORKER_DSN": "postgresql://u2:p2@db.example:5544/demo",
        }
    )
    assert "db.example:5544/demo" in consistent.database_url
    assert "u2:p2@db.example:5544/demo" in services["strategy-runner"]["environment"]["PG_DSN"]
