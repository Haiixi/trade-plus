from __future__ import annotations

import hashlib
import hmac
import time
import uuid


def signed_headers(
    secret: str,
    method: str,
    request_target: str,
    body: bytes = b"",
    *,
    timestamp: int | None = None,
    nonce: str | None = None,
) -> dict[str, str]:
    timestamp_value = str(int(time.time()) if timestamp is None else timestamp)
    nonce_value = uuid.uuid4().hex if nonce is None else nonce
    body_hash = hashlib.sha256(body).hexdigest()
    canonical = "\n".join(
        (timestamp_value, nonce_value, method.upper(), request_target, body_hash)
    )
    signature = hmac.new(secret.encode(), canonical.encode(), hashlib.sha256).hexdigest()
    return {
        "X-TradePulse-Timestamp": timestamp_value,
        "X-TradePulse-Nonce": nonce_value,
        "X-TradePulse-Signature": signature,
    }
