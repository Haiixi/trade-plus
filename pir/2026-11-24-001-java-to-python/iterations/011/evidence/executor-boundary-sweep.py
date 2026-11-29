"""Executor self-check: Python close-candle rule vs an independent Java-semantics reference.

Reference is written straight from CryptoIngestService.validate:
    reject iff input.openTime().plus(5, MINUTES).isAfter(now.plusSeconds(5))
Instant.isAfter compares (epochSecond, nano) lexicographically, so the reference
uses tuple comparison instead of the implementation's nanosecond formula.
"""

from __future__ import annotations

import random
import sys
from datetime import datetime, timezone
from decimal import Decimal

sys.path.insert(0, "tests")

from conftest import MemoryAuthStore, MemoryStoreFactory  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from tradepulse_runtime.public_api import crypto_ingest_service as cis  # noqa: E402
from tradepulse_runtime.public_api.config import Settings  # noqa: E402
from tradepulse_runtime.public_api.errors import ApiError  # noqa: E402
from tradepulse_runtime.public_api.main import create_app  # noqa: E402

NS = 1_000_000_000
E = int(datetime(2025, 6, 4, 0, 10, tzinfo=timezone.utc).timestamp())
ORIG_CLOCK = cis._clock_ns
feed = cis._require_feed("BINANCE", "SPOT")


def reference_reject(open_sec: int, open_nanos: int, now_sec: int, now_nanos: int) -> bool:
    return (open_sec + 300, open_nanos) > (now_sec + 5, now_nanos)


def python_reject(open_sec: int, open_nanos: int, now_ns: int) -> bool:
    raw = {
        "symbol": "BTCUSDT",
        "interval": "5m",
        "openTime": Decimal(open_sec) + Decimal(open_nanos) / Decimal(NS),
        "open": "100",
        "high": "110",
        "low": "90",
        "close": "105",
        "volume": "1",
        "transport": "REST",
    }
    try:
        cis._validate(feed, raw, now_ns, 0)
    except ApiError as exc:
        assert "not a closed 5m candle" in str(exc), exc
        return True
    return False


# 1) Exact boundary table: open 00:10:00 (+nanos), now around 00:14:55.
print("boundary: open=00:10:00(+nanos)  now=00:14:55(+delta)  [py == ref]")
mismatch = 0
for open_nanos in (0, 1, 500_000_000, 999_999_999):
    row = []
    for delta in (-2, -1, 0, 1, 2):
        now_ns = (E + 295) * NS + delta
        py = python_reject(E, open_nanos, now_ns)
        ref = reference_reject(E, open_nanos, now_ns // NS, now_ns % NS)
        mismatch += py != ref
        row.append(f"{delta:+d}ns:{'R' if py else 'A'}")
    print(f"  open+{open_nanos:09d}ns -> {' '.join(row)}")
print(f"boundary mismatches={mismatch}")

# 2) Dispatch points.
points = [
    ("now=00:10:01 open=00:10:00", E, 0, E + 1, True),
    ("now=00:14:55 open=00:10:00", E, 0, E + 295, False),
    ("now=00:14:55 open=00:10:00.000000001", E, 1, E + 295, True),
]
ok = True
for label, open_sec, open_nanos, now_sec, expect_reject in points:
    got = python_reject(open_sec, open_nanos, now_sec * NS)
    ref = reference_reject(open_sec, open_nanos, now_sec, 0)
    good = got == ref == expect_reject
    ok &= good
    print(f"point {label}: py={'reject' if got else 'accept'} ref={'reject' if ref else 'accept'} expected={'reject' if expect_reject else 'accept'} ok={good}")
print(f"dispatch points ok={ok}")

# 3) Random sweep across aligned opens with arbitrary nanos.
rng = random.Random(20261126)
samples = 300_000
bad = []
for _ in range(samples):
    now_ns = rng.randrange((E - 400 * NS), E + 400 * NS)
    open_sec = (rng.randrange(E - 700, E + 400) // 300) * 300
    open_nanos = rng.randrange(NS)
    py = python_reject(open_sec, open_nanos, now_ns)
    ref = reference_reject(open_sec, open_nanos, now_ns // NS, now_ns % NS)
    if py != ref:
        bad.append((open_sec, open_nanos, now_ns))
print(f"random sweep samples={samples} mismatches={len(bad)} {bad[:3]}")

# 4) HTTP layer with a frozen clock: status, body shape, store side effects.
secret = "review-ingest-secret"
settings = Settings(
    database_url="postgresql://test/test",
    jwt_secret="test-secret-at-least-32-chars-long!!",
    bcrypt_rounds=4,
    crypto_ingest_secret=secret,
)
path = "/internal/v1/marketdata/crypto/candles"


def http_case(label, now_ns, open_text, symbol):
    store = MemoryAuthStore()
    client = TestClient(create_app(settings, MemoryStoreFactory(store)))
    reads = []

    def frozen():
        reads.append(1)
        return now_ns

    cis._clock_ns = frozen
    try:
        body = __import__("json").dumps(
            {
                "venue": "BINANCE",
                "productType": "SPOT",
                "candles": [
                    {
                        "symbol": symbol,
                        "interval": "5m",
                        "openTime": open_text,
                        "open": "100",
                        "high": "110",
                        "low": "90",
                        "close": "105",
                        "volume": "1",
                        "transport": "REST",
                    }
                ],
            },
            separators=(",", ":"),
        ).encode()
        import time
        import uuid

        from tradepulse_runtime.marketdata_collector.signing import signed_headers

        headers = signed_headers(secret, "POST", path, body, timestamp=int(time.time()), nonce=uuid.uuid4().hex)
        headers["Content-Type"] = "application/json"
        response = client.post(path, content=body, headers=headers)
    finally:
        cis._clock_ns = ORIG_CLOCK
    payload = response.json()
    print(
        f"http {label}: status={response.status_code} code={payload.get('code')} msg={payload.get('message')} "
        f"checkpoints={'checkpoints' in payload} candles={len(store.candles)} notifications={len(store.notifications)} clock_reads={len(reads)}"
    )
    return response.status_code


s1 = http_case("now=00:10:01 open=00:10:00", (E + 1) * NS, "2025-06-04T00:10:00Z", "BTCUSDT")
s2 = http_case("now=00:14:55 open=00:10:00", (E + 295) * NS, "2025-06-04T00:10:00Z", "ETHUSDT")
s3 = http_case("now=00:14:55 open=00:10:00.000000001", (E + 295) * NS, "2025-06-04T00:10:00.000000001Z", "LTCUSDT")
print(f"http statuses={[s1, s2, s3]} expected=[400, 200, 400] ok={[s1, s2, s3] == [400, 200, 400]}")
sys.exit(0 if (mismatch == 0 and ok and not bad and [s1, s2, s3] == [400, 200, 400]) else 1)
