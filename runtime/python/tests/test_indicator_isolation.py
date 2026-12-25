"""AC-02 / review E2 — the indicator HTTP routes must run user code out of process.

The round-2 review found that a successful HTTP compute executed the user's
``compute(ctx)`` inside the FastAPI service process: same PID, same
environment, and a runaway computation could not be terminated (the timeout
only abandoned a thread). These tests pin the fixed contract:

- ``/v1/indicators/compute`` returns the right numbers *and* computes them in a
  separate worker process (host-side observation point: the worker command is
  swapped for a probe that records its own PID and environment, then delegates
  to the real CLI);
- the worker inherits only the allowlisted environment — synthetic probe flags,
  ``PG_DSN`` and every ``TRADEPULSE_*`` value are absent;
- a runaway script is killed on timeout, the worker process is gone afterwards,
  and the next request succeeds normally;
- ``/v1/indicators/validate`` dry-runs out of process too.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tradepulse_runtime import indicator_compute
from tradepulse_runtime.main import app

client = TestClient(app)

# Benign SMA: close = 1..5, n=5 -> 3.0 on the last bar (the review's probe).
SMA_SOURCE = '''
META = {
    "series": [{"key": "sma", "type": "line"}],
    "params": [{"key": "n", "type": "int", "default": 5}],
}

def compute(ctx):
    n = ctx["params"]["n"]
    bars = ctx["bars"]
    closes = [float(b["close"]) for b in bars]
    out = []
    for i, b in enumerate(bars):
        if i + 1 < n:
            out.append({"openTime": b["openTime"], "values": {"sma": None}})
            continue
        window = closes[i + 1 - n:i + 1]
        out.append({"openTime": b["openTime"], "values": {"sma": sum(window) / n}})
    return out
'''

RUNAWAY_SOURCE = '''
META = {"series": [{"key": "v", "type": "line"}]}

def compute(ctx):
    total = 0
    while True:
        total += 1
    return []
'''

BROKEN_SOURCE = '''
META = {"series": [{"key": "v", "type": "line"}]}

def compute(ctx):
    raise ValueError("boom from user code")
'''

# Records its own PID + environment, then becomes the real indicator CLI.
PROBE_SOURCE = '''
import json, os, runpy, sys
sys.path.insert(0, os.getcwd())
with open(sys.argv[1], "w", encoding="utf-8") as fh:
    json.dump(
        {"pid": os.getpid(), "ppid": os.getppid(), "env": sorted(os.environ)},
        fh,
        ensure_ascii=False,
    )
runpy.run_module("tradepulse_runtime.indicator_compute", run_name="__main__")
'''


def _bars(count: int = 5) -> list[dict[str, str]]:
    return [
        {
            "openTime": f"2026-01-01T00:0{i}:00Z",
            "open": str(i + 1),
            "high": str(i + 1),
            "low": str(i + 1),
            "close": str(i + 1),
            "volume": "10",
        }
        for i in range(count)
    ]


def _compute(*, source: str, timeout: float | None = None):
    body = {
        "sourceText": source,
        "bars": _bars(),
        "params": {"n": 5},
        "seriesKeys": ["sma", "v"],
    }
    if timeout is not None:
        body["timeout"] = timeout
    return client.post("/v1/indicators/compute", json=body)


def _pid_alive(pid: int) -> bool:
    """True if the OS still has ``pid`` (uses tasklist on Windows, ps elsewhere)."""
    if os.name == "nt":
        out = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        ).stdout
        return str(pid) in out
    try:
        os.kill(pid, 0)  # POSIX only; on Windows os.kill would terminate the process
    except OSError:
        return False
    return True


@pytest.fixture()
def probe(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Swap the worker command for a probe that records pid + environment."""
    probe_path = tmp_path / "probe.py"
    probe_path.write_text(PROBE_SOURCE, encoding="utf-8")
    out_path = tmp_path / "probe.json"

    def fake_command() -> list[str]:
        return [sys.executable, "-X", "utf8", str(probe_path), str(out_path)]

    monkeypatch.setattr(indicator_compute, "_worker_command", fake_command)

    def read() -> dict:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if out_path.exists():
                try:
                    return json.loads(out_path.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    time.sleep(0.05)
                    continue
            time.sleep(0.05)
        raise AssertionError("worker probe never wrote its record")

    def reset() -> None:
        out_path.unlink(missing_ok=True)

    return read, reset


def test_compute_returns_correct_value_in_a_separate_process(probe, monkeypatch) -> None:
    read, reset = probe
    # Synthetic flags plus a credential: none of these may reach the worker.
    monkeypatch.setenv("TRADEPULSE_SYNTHETIC_PROBE_A", "1")
    monkeypatch.setenv("TRADEPULSE_SYNTHETIC_PROBE_B", "1")
    monkeypatch.setenv("TRADEPULSE_SYNTHETIC_PROBE_C", "1")
    monkeypatch.setenv("TRADEPULSE_LIVE_TRADING", "1")
    monkeypatch.setenv("PG_DSN", "postgres://user:secret@db/x")

    res = _compute(source=SMA_SOURCE)
    assert res.status_code == 200, res.text
    points = res.json()["points"]
    assert float(points[-1]["values"]["sma"]) == pytest.approx(3.0)

    record = read()
    # 计算发生在另一个进程：不再是「HTTP 服务进程里算」的旧缺陷
    assert record["pid"] != os.getpid()
    # 注意：venv 的 python.exe 是转接启动器，worker 的 ppid 是启动器而不是
    # 本进程，因此这里不断言 ppid，只断言 PID 不同（真正的隔离判据）。
    env = set(record["env"])
    assert not any(name.startswith("TRADEPULSE_") for name in env), sorted(env)
    assert "PG_DSN" not in env
    assert "PATH" in env
    reset()


def test_runaway_script_is_killed_and_later_requests_recover(probe) -> None:
    read, reset = probe
    started = time.monotonic()
    res = _compute(source=RUNAWAY_SOURCE, timeout=1)
    elapsed = time.monotonic() - started
    assert res.status_code == 400, res.text
    assert "exceeded timeout" in res.json()["detail"]
    # worker 自己到点就退出（daemon 线程不阻塞解释器退出），父进程的硬杀只是
    # 兜底：整条请求应在「子进程超时 + 余量」内结束，而不是等满兜底期限。
    assert elapsed < 1 + 5, elapsed

    record = read()
    assert not _pid_alive(record["pid"]), record
    reset()

    # 超时之后后续正常任务可用
    ok = _compute(source=SMA_SOURCE)
    assert ok.status_code == 200, ok.text
    assert float(ok.json()["points"][-1]["values"]["sma"]) == pytest.approx(3.0)


def test_user_error_is_reported_without_running_in_process(probe) -> None:
    read, _reset = probe
    res = _compute(source=BROKEN_SOURCE)
    assert res.status_code == 400, res.text
    assert "boom from user code" in res.json()["detail"]
    record = read()
    assert record["pid"] != os.getpid()


def test_validate_dry_run_is_out_of_process(probe) -> None:
    read, _reset = probe
    res = client.post("/v1/indicators/validate", json={"sourceText": BROKEN_SOURCE})
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "FAILED"
    assert "boom from user code" in body["error"]
    record = read()
    assert record["pid"] != os.getpid()


def test_worker_environment_keeps_only_the_allowlist(monkeypatch) -> None:
    monkeypatch.setenv("PG_DSN", "postgres://user:secret@db/x")
    monkeypatch.setenv("TRADEPULSE_TOKEN", "abc")
    monkeypatch.setenv("SOMETHING_ELSE", "1")
    env = indicator_compute._worker_environment()
    assert "PG_DSN" not in env
    assert "TRADEPULSE_TOKEN" not in env
    assert "SOMETHING_ELSE" not in env
    assert env["PYTHONIOENCODING"] == "utf-8"
    assert Path(env["PYTHONPATH"], "tradepulse_runtime").is_dir()
