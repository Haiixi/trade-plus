from __future__ import annotations

import hashlib
import hmac
import json
import time
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from tradepulse_runtime.public_api.crypto_ingest_service import CryptoIngestService
from tradepulse_runtime.public_api.errors import ApiError, ErrorCode
from tradepulse_runtime.public_api.spring_binding import parse_java_long

router = APIRouter(prefix="/internal/v1/marketdata/crypto", tags=["internal-ingest"])

_TIMESTAMP = "x-tradepulse-timestamp"
_NONCE = "x-tradepulse-nonce"
_SIGNATURE = "x-tradepulse-signature"
_used_nonces: dict[str, float] = {}


def _invoke(app, action: str, *args: Any) -> Any:
    with app.state.store_factory.open() as store:
        return getattr(CryptoIngestService(store), action)(*args)


def _unauthorized() -> ApiError:
    return ApiError(ErrorCode.UNAUTHORIZED, 401, "Invalid ingest credentials")


def _verify(request: Request, body: bytes) -> None:
    settings = request.app.state.settings
    secret = settings.crypto_ingest_secret
    if not secret.strip():
        raise _unauthorized()
    nonce = request.headers.get(_NONCE)
    if nonce is None or not nonce.strip() or len(nonce) > 128:
        raise _unauthorized()
    timestamp_header = request.headers.get(_TIMESTAMP)
    try:
        timestamp = parse_java_long(timestamp_header or "")
    except ValueError as ex:
        raise _unauthorized() from ex
    now = time.time()
    skew = settings.crypto_ingest_max_skew_seconds
    if timestamp < now - skew or timestamp > now + skew:
        raise _unauthorized()
    body_hash = hashlib.sha256(body).hexdigest()
    # Java signs the raw header text (Long.parseLong accepts leading zeros
    # and a sign prefix), not a re-rendered integer.
    canonical = "\n".join(
        (timestamp_header, nonce, request.method.upper(), request.url.path, body_hash)
    )
    expected = hmac.new(
        secret.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256
    ).digest()
    try:
        supplied = bytes.fromhex(request.headers.get(_SIGNATURE, ""))
    except ValueError as ex:
        raise _unauthorized() from ex
    if not hmac.compare_digest(expected, supplied):
        raise _unauthorized()

    for key, expires in list(_used_nonces.items()):
        if expires < now:
            _used_nonces.pop(key, None)
    if nonce in _used_nonces:
        raise _unauthorized()
    _used_nonces[nonce] = now + skew


_SCALAR_ELEMENTS = (str, int, float, bool, Decimal)


class _RawNumber(str):
    """JSON number kept verbatim, like the parser text Jackson re-uses.

    Jackson coerces numbers to strings from the original token text
    (``1e2`` -> ``"1e2"``), while ``parse_float=Decimal`` re-renders the
    value (``1E+2``). ``parse_int``/``parse_float`` hand us exactly the
    document text, and keeping it in a ``str`` subclass lets the existing
    normalization act on it unchanged.
    """


def _reject_constant(name: str) -> Any:
    """``NaN``/``Infinity`` are non-standard JSON; Jackson cannot read them."""
    raise ValueError(f"non-standard JSON constant: {name}")


class _CheckpointObject(dict):
    """JSON object that keeps every member occurrence in document order.

    ``dict(pairs)`` already gives Java's "last value wins" for repeated
    keys; the extra ``members`` list preserves each occurrence so the route
    can bind every occurrence of a known field before the service runs,
    exactly like Jackson does while streaming the document. Nested objects
    (e.g. under unknown keys) become instances too, which is harmless.
    """

    def __init__(self, pairs: list[tuple[str, Any]]):
        super().__init__(pairs)
        self.members = list(pairs)


def _parse_checkpoint_payload(body: bytes) -> Any:
    return json.loads(
        body,
        parse_int=_RawNumber,
        parse_float=_RawNumber,
        parse_constant=_reject_constant,
        object_pairs_hook=_CheckpointObject,
    )


def _bindable_string(value: Any) -> bool:
    """Mirror Jackson binding of a ``String`` request property.

    Strings, null, numbers and booleans bind (numbers and booleans coerce to
    their token text); objects and arrays — including empty ones — fail,
    which Java reports as an unreadable request body.
    """
    return value is None or isinstance(value, (str, int, float, bool))


def _bindable_symbols(symbols: Any) -> bool:
    """Mirror Jackson binding of ``CryptoCheckpointRequest.symbols``.

    A missing/null field binds as null; only a JSON array of scalars or null
    elements binds to ``List<String>`` (Jackson coerces numbers and booleans
    to their string form). A string/object/number under ``symbols``, or a
    structured element, fails binding, which Java reports as an unreadable
    request body.
    """
    if symbols is None:
        return True
    if not isinstance(symbols, list):
        return False
    return all(
        element is None or isinstance(element, _SCALAR_ELEMENTS) for element in symbols
    )


_STRING_FIELDS = ("venue", "productType")


def _has_unbindable_known_member(payload: dict) -> bool:
    """True when any occurrence of a known member cannot bind (Java 400).

    Jackson binds every occurrence of a property immediately while streaming,
    so an early unbindable value makes the whole body unreadable even when a
    later value for the same key is legal — and the failure precedes the
    service's own validation. Key names match exactly (measured Jackson 3
    behaviour: ``Venue``/``VENUE`` are unknown keys). Plain dicts, with one
    value per key, behave identically through ``items()``.
    """
    members = payload.members if isinstance(payload, _CheckpointObject) else payload.items()
    for key, value in members:
        if key == "symbols":
            if not _bindable_symbols(value):
                return True
        elif key in _STRING_FIELDS and not _bindable_string(value):
            return True
    return False


@router.post("/checkpoints")
async def ingest_checkpoints(request: Request) -> JSONResponse:
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        raise StarletteHTTPException(status_code=415, detail="Unsupported Media Type")
    body = await request.body()
    if not body:
        # Spring rejects a missing request body before the controller (and
        # its signature verification) runs, so the default error body is
        # returned regardless of the credentials.
        raise StarletteHTTPException(status_code=400, detail="Bad Request")
    _verify(request, body)
    try:
        payload = _parse_checkpoint_payload(body)
    except Exception as ex:  # noqa: BLE001
        raise ApiError(
            ErrorCode.VALIDATION_ERROR, 400, "Invalid crypto marketdata JSON"
        ) from ex
    # Jackson binds the whole DTO before the service runs: a non-object body
    # other than JSON null, or any occurrence of venue/productType/symbols
    # that cannot become its Java type, is unreadable like any malformed
    # body. JSON null binds as the null request and reaches the service.
    if payload is not None and (
        not isinstance(payload, dict) or _has_unbindable_known_member(payload)
    ):
        raise ApiError(ErrorCode.VALIDATION_ERROR, 400, "Invalid crypto marketdata JSON")
    try:
        content = await run_in_threadpool(_invoke, request.app, "checkpoints", payload)
    except ApiError:
        raise
    except Exception as ex:  # noqa: BLE001 - Java wraps service failures as 400
        raise ApiError(
            ErrorCode.VALIDATION_ERROR, 400, "Invalid crypto marketdata JSON"
        ) from ex
    return JSONResponse(status_code=200, content=content)


@router.post("/candles")
async def ingest_candles(request: Request) -> JSONResponse:
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        raise StarletteHTTPException(status_code=415, detail="Unsupported Media Type")
    body = await request.body()
    _verify(request, body)
    try:
        payload = json.loads(body, parse_float=Decimal)
    except Exception as ex:  # noqa: BLE001
        raise ApiError(
            ErrorCode.VALIDATION_ERROR, 400, "Invalid crypto marketdata JSON"
        ) from ex
    try:
        content = await run_in_threadpool(_invoke, request.app, "ingest", payload)
    except ApiError:
        raise
    except Exception as ex:  # noqa: BLE001 - Java wraps service failures as 400
        raise ApiError(
            ErrorCode.VALIDATION_ERROR, 400, "Invalid crypto marketdata JSON"
        ) from ex
    return JSONResponse(status_code=200, content=content)
