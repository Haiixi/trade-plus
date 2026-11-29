"""Authentication scenario: 7 auth mappings replayed against one clone.

Every step sends real HTTP requests with per-run random credentials, records
normalized request/response evidence, SQL snapshots over users and refresh
sessions, and notification deltas (which must stay zero for auth endpoints).
Expected values come from reading the Java sources under
``tradepulse-bootstrap/src/main/java/com/tradepulse/auth``.

Round 19: token values are stored per (clone, step) in ``ctx.issued`` at the
moment the server issues them, and every later lookup uses that store - never
the redactor's alias table - so a same-value issuance can never redirect a
later lookup to another step or clone. ``REQUIRED_STEPS`` declares the step
IDs each mapping must produce on every clone (the coverage gate).

Round 20 (review finding: a38 diagnostics showed expected == actual for
inputs the verdict rejected): ``a38_check`` now carries EVERY condition that
participates in the verdict in both the expectation and the actual view -
header, claim key set, lifetime, ``sub`` attribution (alias), EMAIL
ATTRIBUTION (the test-mailbox constant, never a secret), ROLE, and the
ISSUING CLOCK (iat within ``A38_CLOCK_TOLERANCE_SECONDS`` of now; exp - iat
== 900). A single wrong input shows exactly which key disagrees
(``a38_diff_keys``).
"""

from __future__ import annotations

import base64
import hashlib
import json
import time

import httpx

from baseline_common import EMAIL_A, EMAIL_B, EMAIL_C, EMAIL_UNKNOWN, finish_step

MAPPING_REGISTER = "POST /api/v1/auth/register"
MAPPING_LOGIN = "POST /api/v1/auth/login"
MAPPING_ME = "GET /api/v1/auth/me"
MAPPING_REFRESH = "POST /api/v1/auth/refresh"
MAPPING_LOGOUT = "POST /api/v1/auth/logout"
MAPPING_LOGOUT_ALL = "POST /api/v1/auth/logout-all"
MAPPING_CHANGE = "POST /api/v1/auth/change-password"

# Coverage declaration consumed by run_java_baseline.build_mappings: every
# step here must be recorded exactly once per clone, must carry at least one
# assertion, and no undeclared step may appear under the mapping.
# Round 20 a38 clock tolerance for the issuing-clock condition.
A38_CLOCK_TOLERANCE_SECONDS = 120

REQUIRED_STEPS = {
    MAPPING_REGISTER: ["a01", "a02", "a03", "a33", "a34"],
    MAPPING_LOGIN: ["a04", "a05", "a06", "a19", "a22", "a23", "a24", "a29",
                    "a30", "a36", "a38"],
    MAPPING_ME: ["a07", "a08", "a09", "a16", "a18"],
    MAPPING_REFRESH: ["a10", "a11", "a12", "a17", "a25", "a31", "a37"],
    MAPPING_LOGOUT: ["a13", "a14", "a26", "a35"],
    MAPPING_LOGOUT_ALL: ["a15", "a27"],
    MAPPING_CHANGE: ["a20", "a21", "a28", "a32"],
}


def forged_access_token(subject: str, email: str) -> str:
    """HS256 JWT signed with a secret the server does not know."""

    def b64(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    header = b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    claims = b64(json.dumps({
        "sub": subject,
        "email": email,
        "role": "USER",
        "ver": 0,
        "iat": int(time.time()),
        "exp": int(time.time()) + 900,
    }).encode())
    signing_input = f"{header}.{claims}".encode()
    import hmac
    import hashlib

    signature = b64(hmac.new(b"pir19-forged-secret-not-known-by-server", signing_input,
                             hashlib.sha256).digest())
    return f"{header}.{claims}.{signature}"


def post_json(ctx, path: str, payload, *, token: str | None = None,
              content_type: str = "application/json", body_bytes: bytes | None = None):
    if body_bytes is None:
        body_bytes = json.dumps(payload, separators=(",", ":")).encode()
    headers = {"Content-Type": content_type}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    started = time.time()
    with httpx.Client(timeout=30) as client:
        response = client.post(f"http://127.0.0.1:{ctx.port}{path}",
                               content=body_bytes, headers=headers)
    return response, (started, time.time())


def get_json(ctx, path: str, *, token: str | None = None):
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    started = time.time()
    with httpx.Client(timeout=30) as client:
        response = client.get(f"http://127.0.0.1:{ctx.port}{path}", headers=headers)
    return response, (started, time.time())


def register_token_aliases(ctx, step_id: str, data: dict) -> None:
    """Record the values ACTUALLY issued in this step of THIS clone: the
    per-(clone, step) issued store is the only lookup channel; the redactor
    keeps every value (including superseded ones) covered for sanitation."""
    access = data.get("accessToken")
    refresh = data.get("refreshToken")
    if access is None or refresh is None:
        raise RuntimeError(
            f"{ctx.clone}/{step_id}: token response missing fields: "
            f"{json.dumps(data)[:220]}")
    ctx.issued[f"<access:{step_id}>"] = access
    ctx.issued[f"<refresh:{step_id}>"] = refresh
    ctx.redactor.register(f"<access:{step_id}>", access)
    ctx.redactor.register(f"<refresh:{step_id}>", refresh)


def error_of(ctx, response) -> dict:
    try:
        data = response.json()
    except Exception:  # noqa: BLE001
        return {"raw": response.text[:160]}
    return {"code": data.get("code"), "message": data.get("message")}


def run(ctx) -> None:
    suite = ctx.suite
    assert_ctx = ctx.asserter

    # a01: successful registration of user C; the mixed-case, whitespace-
    # padded email exercises registerEmail normalization (trim + lowercase).
    raw_c_email = f"  {EMAIL_C.upper().replace('@BASELINE.TEST', '@Baseline.Test')}  "
    before = ctx.notifications_before()
    response, bounds = post_json(ctx, "/api/v1/auth/register",
                                 {"email": raw_c_email, "password": ctx.passwords["C"]})
    data = response.json()
    if response.status_code != 201 or "accessToken" not in data:
        raise RuntimeError(
            f"a01 register C unexpected: status={response.status_code} body={response.text[:200]}")
    public_id = str(data["user"]["publicId"])
    ctx.normalizer.register_value(public_id, "<userC>")
    ctx.redactor.register("<userC>", public_id)
    register_token_aliases(ctx, "a01", data)
    snapshot_after = ctx.auth_snapshot()
    delta = len(ctx.listener.payloads) - before
    norm_body = ctx.normalizer.normalize(data, ts_bounds=bounds)
    assert_ctx.check("a01", MAPPING_REGISTER, "http", 201, response.status_code,
                     response.status_code == 201)
    assert_ctx.check("a01", MAPPING_REGISTER, "http",
                     {"tokenType": "Bearer", "expiresIn": 900,
                      "email": EMAIL_C, "role": "USER", "status": "ACTIVE"},
                     {"tokenType": norm_body.get("tokenType"),
                      "expiresIn": norm_body.get("expiresIn"),
                      "email": norm_body.get("user", {}).get("email"),
                      "role": norm_body.get("user", {}).get("role"),
                      "status": norm_body.get("user", {}).get("status")},
                     norm_body.get("tokenType") == "Bearer"
                     and norm_body.get("expiresIn") == 900
                     and norm_body.get("user", {}).get("publicId") == "<userC>"
                     and norm_body.get("user", {}).get("email") == EMAIL_C
                     and norm_body.get("user", {}).get("role") == "USER"
                     and norm_body.get("user", {}).get("status") == "ACTIVE")
    assert_ctx.check("a01", MAPPING_REGISTER, "sql",
                     {"users": 4, EMAIL_C: 1},  # default V2 user + A + B + C
                     {"users": snapshot_after.get("users"),
                      EMAIL_C: snapshot_after["per_user"][EMAIL_C]},
                     snapshot_after.get("users") == 4
                     and snapshot_after["per_user"][EMAIL_C]
                     == {"active_refresh_sessions": 1, "token_version": 0})
    assert_ctx.check("a01", MAPPING_REGISTER, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="a01", mapping=MAPPING_REGISTER,
                request={"method": "POST", "path": "/api/v1/auth/register",
                         "headers": {"Content-Type": "application/json"},
                         "body": {"email": raw_c_email, "password": "<passwordC>"}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": norm_body},
                ts_bounds=bounds, sql_snapshot=snapshot_after, notifications_delta=delta)

    # a02: duplicate email (uppercase variant exercises normalizeEmail) -> 409.
    before = ctx.notifications_before()
    snapshot_before = ctx.auth_snapshot()
    response, bounds = post_json(ctx, "/api/v1/auth/register",
                                 {"email": EMAIL_A.upper(), "password": ctx.passwords["C"]})
    snapshot_after = ctx.auth_snapshot()
    delta = len(ctx.listener.payloads) - before
    view = error_of(ctx, response)
    assert_ctx.check("a02", MAPPING_REGISTER, "http", 409, response.status_code,
                     response.status_code == 409)
    assert_ctx.check("a02", MAPPING_REGISTER, "http",
                     {"code": "EMAIL_TAKEN", "message": "Email already registered"}, view,
                     view == {"code": "EMAIL_TAKEN", "message": "Email already registered"})
    assert_ctx.check("a02", MAPPING_REGISTER, "sql", snapshot_before, snapshot_after,
                     snapshot_after == snapshot_before)
    assert_ctx.check("a02", MAPPING_REGISTER, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="a02", mapping=MAPPING_REGISTER,
                request={"method": "POST", "path": "/api/v1/auth/register",
                         "headers": {"Content-Type": "application/json"},
                         "body": {"email": EMAIL_A.upper(), "password": "<passwordC>"}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": ctx.normalizer.normalize(response.json(), ts_bounds=bounds)},
                ts_bounds=bounds, sql_snapshot=snapshot_after, notifications_delta=delta)

    # a03: too-short password -> 400 VALIDATION_ERROR from bean validation.
    before = ctx.notifications_before()
    snapshot_before = ctx.auth_snapshot()
    response, bounds = post_json(ctx, "/api/v1/auth/register",
                                 {"email": EMAIL_C, "password": "12345"})
    snapshot_after = ctx.auth_snapshot()
    delta = len(ctx.listener.payloads) - before
    view = error_of(ctx, response)
    assert_ctx.check("a03", MAPPING_REGISTER, "http", 400, response.status_code,
                     response.status_code == 400)
    assert_ctx.check("a03", MAPPING_REGISTER, "http",
                     {"code": "VALIDATION_ERROR",
                      "message": "password size must be between 6 and 2147483647"}, view,
                     view.get("code") == "VALIDATION_ERROR"
                     and view.get("message", "").startswith("password "))
    assert_ctx.check("a03", MAPPING_REGISTER, "sql", snapshot_before, snapshot_after,
                     snapshot_after == snapshot_before)
    assert_ctx.check("a03", MAPPING_REGISTER, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="a03", mapping=MAPPING_REGISTER,
                request={"method": "POST", "path": "/api/v1/auth/register",
                         "headers": {"Content-Type": "application/json"},
                         "body": {"email": EMAIL_C, "password": "<short>"}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": ctx.normalizer.normalize(response.json(), ts_bounds=bounds)},
                ts_bounds=bounds, sql_snapshot=snapshot_after, notifications_delta=delta)

    snapshot = ctx.auth_snapshot()
    assert_ctx.check("auth-state", MAPPING_REGISTER, "sql",
                     {"users": 4, EMAIL_A: 2, EMAIL_C: 1},
                     {"users": snapshot["users"],
                      EMAIL_A: snapshot["per_user"][EMAIL_A]["active_refresh_sessions"],
                      EMAIL_C: snapshot["per_user"][EMAIL_C]["active_refresh_sessions"]},
                     snapshot["users"] == 4
                     and snapshot["per_user"][EMAIL_A]["active_refresh_sessions"] == 2
                     and snapshot["per_user"][EMAIL_C]["active_refresh_sessions"] == 1)

    # a04: successful login for A.
    before = ctx.notifications_before()
    response, bounds = post_json(ctx, "/api/v1/auth/login",
                                 {"email": EMAIL_A, "password": ctx.passwords["A"]})
    data = response.json()
    register_token_aliases(ctx, "a04", data)
    snapshot_after = ctx.auth_snapshot()
    delta = len(ctx.listener.payloads) - before
    norm_body = ctx.normalizer.normalize(data, ts_bounds=bounds)
    assert_ctx.check("a04", MAPPING_LOGIN, "http", 200, response.status_code,
                     response.status_code == 200)
    assert_ctx.check("a04", MAPPING_LOGIN, "http",
                     {"publicId": "<userA>", "expiresIn": 900, "tokenType": "Bearer"},
                     {"publicId": norm_body.get("user", {}).get("publicId"),
                      "expiresIn": norm_body.get("expiresIn"),
                      "tokenType": norm_body.get("tokenType")},
                     norm_body.get("user", {}).get("publicId") == "<userA>"
                     and norm_body.get("expiresIn") == 900
                     and norm_body.get("tokenType") == "Bearer")
    assert_ctx.check("a04", MAPPING_LOGIN, "sql",
                     {EMAIL_A: 3}, snapshot_after["per_user"][EMAIL_A],
                     snapshot_after["per_user"][EMAIL_A]["active_refresh_sessions"] == 3)
    assert_ctx.check("a04", MAPPING_LOGIN, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="a04", mapping=MAPPING_LOGIN,
                request={"method": "POST", "path": "/api/v1/auth/login",
                         "headers": {"Content-Type": "application/json"},
                         "body": {"email": EMAIL_A, "password": "<passwordA>"}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": norm_body},
                ts_bounds=bounds, sql_snapshot=snapshot_after, notifications_delta=delta)

    # a05: wrong password -> 401 UNAUTHORIZED.
    before = ctx.notifications_before()
    response, bounds = post_json(ctx, "/api/v1/auth/login",
                                 {"email": EMAIL_A, "password": ctx.passwords["bad"]})
    delta = len(ctx.listener.payloads) - before
    snapshot_after = ctx.auth_snapshot()
    view = error_of(ctx, response)
    assert_ctx.check("a05", MAPPING_LOGIN, "http", 401, response.status_code,
                     response.status_code == 401)
    assert_ctx.check("a05", MAPPING_LOGIN, "http",
                     {"code": "UNAUTHORIZED", "message": "Invalid credentials"}, view,
                     view == {"code": "UNAUTHORIZED", "message": "Invalid credentials"})
    assert_ctx.check("a05", MAPPING_LOGIN, "sql",
                     {"active": 3}, snapshot_after["per_user"][EMAIL_A]["active_refresh_sessions"],
                     snapshot_after["per_user"][EMAIL_A]["active_refresh_sessions"] == 3)
    assert_ctx.check("a05", MAPPING_LOGIN, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="a05", mapping=MAPPING_LOGIN,
                request={"method": "POST", "path": "/api/v1/auth/login",
                         "headers": {"Content-Type": "application/json"},
                         "body": {"email": EMAIL_A, "password": "<passwordBad>"}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": ctx.normalizer.normalize(response.json(), ts_bounds=bounds)},
                ts_bounds=bounds, sql_snapshot=snapshot_after, notifications_delta=delta)

    # a06: unknown email -> same 401 UNAUTHORIZED.
    before = ctx.notifications_before()
    response, bounds = post_json(ctx, "/api/v1/auth/login",
                                 {"email": EMAIL_UNKNOWN, "password": ctx.passwords["A"]})
    delta = len(ctx.listener.payloads) - before
    view = error_of(ctx, response)
    assert_ctx.check("a06", MAPPING_LOGIN, "http", 401, response.status_code,
                     response.status_code == 401)
    assert_ctx.check("a06", MAPPING_LOGIN, "http",
                     {"code": "UNAUTHORIZED", "message": "Invalid credentials"}, view,
                     view == {"code": "UNAUTHORIZED", "message": "Invalid credentials"})
    assert_ctx.check("a06", MAPPING_LOGIN, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="a06", mapping=MAPPING_LOGIN,
                request={"method": "POST", "path": "/api/v1/auth/login",
                         "headers": {"Content-Type": "application/json"},
                         "body": {"email": EMAIL_UNKNOWN, "password": "<passwordA>"}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": ctx.normalizer.normalize(response.json(), ts_bounds=bounds)},
                ts_bounds=bounds, sql_snapshot=ctx.auth_snapshot(), notifications_delta=delta)

    # a07: /me with a valid access token.
    before = ctx.notifications_before()
    response, bounds = get_json(ctx, "/api/v1/auth/me", token=_alias_value(ctx, "<access:a04>"))
    delta = len(ctx.listener.payloads) - before
    norm_body = ctx.normalizer.normalize(response.json(), ts_bounds=bounds)
    assert_ctx.check("a07", MAPPING_ME, "http", 200, response.status_code,
                     response.status_code == 200)
    assert_ctx.check("a07", MAPPING_ME, "http",
                     {"publicId": "<userA>", "email": EMAIL_A, "role": "USER",
                      "status": "ACTIVE"},
                     {"publicId": norm_body.get("publicId"), "email": norm_body.get("email"),
                      "role": norm_body.get("role"), "status": norm_body.get("status")},
                     norm_body.get("publicId") == "<userA>"
                     and norm_body.get("email") == EMAIL_A
                     and norm_body.get("role") == "USER"
                     and norm_body.get("status") == "ACTIVE")
    assert_ctx.check("a07", MAPPING_ME, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="a07", mapping=MAPPING_ME,
                request={"method": "GET", "path": "/api/v1/auth/me",
                         "headers": {"Authorization": "Bearer <access:a04>"}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": norm_body},
                ts_bounds=bounds, notifications_delta=delta)

    # a08: /me without a token -> 401 UNAUTHORIZED from the security entry point.
    before = ctx.notifications_before()
    response, bounds = get_json(ctx, "/api/v1/auth/me")
    delta = len(ctx.listener.payloads) - before
    view = error_of(ctx, response)
    assert_ctx.check("a08", MAPPING_ME, "http", 401, response.status_code,
                     response.status_code == 401)
    assert_ctx.check("a08", MAPPING_ME, "http",
                     {"code": "UNAUTHORIZED", "message": "Authentication required"}, view,
                     view == {"code": "UNAUTHORIZED", "message": "Authentication required"})
    assert_ctx.check("a08", MAPPING_ME, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="a08", mapping=MAPPING_ME,
                request={"method": "GET", "path": "/api/v1/auth/me", "headers": {}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": ctx.normalizer.normalize(response.json(), ts_bounds=bounds)},
                ts_bounds=bounds, notifications_delta=delta)

    # a09: /me with a forged JWT -> 401 UNAUTHORIZED "Invalid access token".
    before = ctx.notifications_before()
    subject = ctx.normalizer.values.get(_reverse_alias(ctx, "<userA>"), "")
    forged = forged_access_token(subject, EMAIL_A)
    response, bounds = get_json(ctx, "/api/v1/auth/me", token=forged)
    delta = len(ctx.listener.payloads) - before
    view = error_of(ctx, response)
    ctx.issued["<access:forged>"] = forged
    ctx.redactor.register("<access:forged>", forged)
    assert_ctx.check("a09", MAPPING_ME, "http", 401, response.status_code,
                     response.status_code == 401)
    assert_ctx.check("a09", MAPPING_ME, "http",
                     {"code": "UNAUTHORIZED", "message": "Invalid access token"}, view,
                     view == {"code": "UNAUTHORIZED", "message": "Invalid access token"})
    assert_ctx.check("a09", MAPPING_ME, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="a09", mapping=MAPPING_ME,
                request={"method": "GET", "path": "/api/v1/auth/me",
                         "headers": {"Authorization": "Bearer <access:forged>"}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": ctx.normalizer.normalize(response.json(), ts_bounds=bounds)},
                ts_bounds=bounds, notifications_delta=delta)

    # a10: refresh rotation for A.
    before = ctx.notifications_before()
    response, bounds = post_json(ctx, "/api/v1/auth/refresh",
                                 {"refreshToken": _alias_value(ctx, "<refresh:a04>")})
    data = response.json()
    register_token_aliases(ctx, "a10", data)
    snapshot_after = ctx.auth_snapshot()
    delta = len(ctx.listener.payloads) - before
    norm_body = ctx.normalizer.normalize(data, ts_bounds=bounds)
    assert_ctx.check("a10", MAPPING_REFRESH, "http", 200, response.status_code,
                     response.status_code == 200)
    assert_ctx.check("a10", MAPPING_REFRESH, "http",
                     {"user": "<userA>", "expiresIn": 900},
                     {"user": norm_body.get("user", {}).get("publicId"),
                      "expiresIn": norm_body.get("expiresIn")},
                     norm_body.get("user", {}).get("publicId") == "<userA>"
                     and norm_body.get("expiresIn") == 900)
    assert_ctx.check("a10", MAPPING_REFRESH, "sql",
                     {EMAIL_A: 3}, snapshot_after["per_user"][EMAIL_A]["active_refresh_sessions"],
                     snapshot_after["per_user"][EMAIL_A]["active_refresh_sessions"] == 3)
    assert_ctx.check("a10", MAPPING_REFRESH, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="a10", mapping=MAPPING_REFRESH,
                request={"method": "POST", "path": "/api/v1/auth/refresh",
                         "headers": {"Content-Type": "application/json"},
                         "body": {"refreshToken": "<refresh:a04>"}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": norm_body},
                ts_bounds=bounds, sql_snapshot=snapshot_after, notifications_delta=delta)

    # a11: replaying the rotated refresh token -> 401 REFRESH_REVOKED.
    before = ctx.notifications_before()
    response, bounds = post_json(ctx, "/api/v1/auth/refresh",
                                 {"refreshToken": _alias_value(ctx, "<refresh:a04>")})
    delta = len(ctx.listener.payloads) - before
    snapshot_after = ctx.auth_snapshot()
    view = error_of(ctx, response)
    assert_ctx.check("a11", MAPPING_REFRESH, "http", 401, response.status_code,
                     response.status_code == 401)
    assert_ctx.check("a11", MAPPING_REFRESH, "http",
                     {"code": "REFRESH_REVOKED", "message": "Refresh token revoked"}, view,
                     view == {"code": "REFRESH_REVOKED", "message": "Refresh token revoked"})
    assert_ctx.check("a11", MAPPING_REFRESH, "sql",
                     {EMAIL_A: 3}, snapshot_after["per_user"][EMAIL_A]["active_refresh_sessions"],
                     snapshot_after["per_user"][EMAIL_A]["active_refresh_sessions"] == 3)
    assert_ctx.check("a11", MAPPING_REFRESH, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="a11", mapping=MAPPING_REFRESH,
                request={"method": "POST", "path": "/api/v1/auth/refresh",
                         "headers": {"Content-Type": "application/json"},
                         "body": {"refreshToken": "<refresh:a04>"}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": ctx.normalizer.normalize(response.json(), ts_bounds=bounds)},
                ts_bounds=bounds, sql_snapshot=snapshot_after, notifications_delta=delta)

    # a12: unknown refresh token -> 401 REFRESH_REVOKED.
    before = ctx.notifications_before()
    unknown_refresh = "pir19-not-a-real-refresh-token-" + "0123456789abcdef"
    ctx.issued["<refresh:unknown>"] = unknown_refresh
    ctx.redactor.register("<refresh:unknown>", unknown_refresh)
    response, bounds = post_json(ctx, "/api/v1/auth/refresh", {"refreshToken": unknown_refresh})
    delta = len(ctx.listener.payloads) - before
    view = error_of(ctx, response)
    assert_ctx.check("a12", MAPPING_REFRESH, "http", 401, response.status_code,
                     response.status_code == 401)
    assert_ctx.check("a12", MAPPING_REFRESH, "http",
                     {"code": "REFRESH_REVOKED", "message": "Refresh token revoked"}, view,
                     view == {"code": "REFRESH_REVOKED", "message": "Refresh token revoked"})
    assert_ctx.check("a12", MAPPING_REFRESH, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="a12", mapping=MAPPING_REFRESH,
                request={"method": "POST", "path": "/api/v1/auth/refresh",
                         "headers": {"Content-Type": "application/json"},
                         "body": {"refreshToken": "<refresh:unknown>"}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": ctx.normalizer.normalize(response.json(), ts_bounds=bounds)},
                ts_bounds=bounds, notifications_delta=delta)

    # a13: logout with another user's refresh token returns 204 and revokes nothing.
    before = ctx.notifications_before()
    response, bounds = post_json(ctx, "/api/v1/auth/logout",
                                 {"refreshToken": _alias_value(ctx, "<refresh:a10>")},
                                 token=_alias_value(ctx, "<access:a01>"))
    snapshot_after = ctx.auth_snapshot()
    delta = len(ctx.listener.payloads) - before
    assert_ctx.check("a13", MAPPING_LOGOUT, "http", 204, response.status_code,
                     response.status_code == 204)
    assert_ctx.check("a13", MAPPING_LOGOUT, "sql",
                     {EMAIL_A: 3, EMAIL_C: 1},
                     {EMAIL_A: snapshot_after["per_user"][EMAIL_A]["active_refresh_sessions"],
                      EMAIL_C: snapshot_after["per_user"][EMAIL_C]["active_refresh_sessions"]},
                     snapshot_after["per_user"][EMAIL_A]["active_refresh_sessions"] == 3
                     and snapshot_after["per_user"][EMAIL_C]["active_refresh_sessions"] == 1)
    assert_ctx.check("a13", MAPPING_LOGOUT, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="a13", mapping=MAPPING_LOGOUT,
                request={"method": "POST", "path": "/api/v1/auth/logout",
                         "headers": {"Authorization": "Bearer <access:a01>",
                                     "Content-Type": "application/json"},
                         "body": {"refreshToken": "<refresh:a10>"}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": None},
                sql_snapshot=snapshot_after, notifications_delta=delta)

    # a14: logout with C's own refresh token revokes exactly that session.
    before = ctx.notifications_before()
    response, bounds = post_json(ctx, "/api/v1/auth/logout",
                                 {"refreshToken": _alias_value(ctx, "<refresh:a01>")},
                                 token=_alias_value(ctx, "<access:a01>"))
    snapshot_after = ctx.auth_snapshot()
    delta = len(ctx.listener.payloads) - before
    assert_ctx.check("a14", MAPPING_LOGOUT, "http", 204, response.status_code,
                     response.status_code == 204)
    assert_ctx.check("a14", MAPPING_LOGOUT, "sql",
                     {EMAIL_A: 3, EMAIL_C: 0},
                     {EMAIL_A: snapshot_after["per_user"][EMAIL_A]["active_refresh_sessions"],
                      EMAIL_C: snapshot_after["per_user"][EMAIL_C]["active_refresh_sessions"]},
                     snapshot_after["per_user"][EMAIL_A]["active_refresh_sessions"] == 3
                     and snapshot_after["per_user"][EMAIL_C]["active_refresh_sessions"] == 0)
    assert_ctx.check("a14", MAPPING_LOGOUT, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="a14", mapping=MAPPING_LOGOUT,
                request={"method": "POST", "path": "/api/v1/auth/logout",
                         "headers": {"Authorization": "Bearer <access:a01>",
                                     "Content-Type": "application/json"},
                         "body": {"refreshToken": "<refresh:a01>"}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": None},
                sql_snapshot=snapshot_after, notifications_delta=delta)

    # a15: logout-all for A revokes every session and bumps token_version.
    before = ctx.notifications_before()
    response, bounds = post_json(ctx, "/api/v1/auth/logout-all", None,
                                 token=_alias_value(ctx, "<access:a10>"))
    snapshot_after = ctx.auth_snapshot()
    delta = len(ctx.listener.payloads) - before
    assert_ctx.check("a15", MAPPING_LOGOUT_ALL, "http", 204, response.status_code,
                     response.status_code == 204)
    assert_ctx.check("a15", MAPPING_LOGOUT_ALL, "sql",
                     {EMAIL_A: {"active": 0, "version": 1},
                      EMAIL_B: {"active": 1, "version": 0},
                      EMAIL_C: {"active": 0, "version": 0}},
                     {email: {"active": snapshot_after["per_user"][email]["active_refresh_sessions"],
                              "version": snapshot_after["per_user"][email]["token_version"]}
                      for email in (EMAIL_A, EMAIL_B, EMAIL_C)},
                     snapshot_after["per_user"][EMAIL_A] == {
                         "active_refresh_sessions": 0, "token_version": 1}
                     and snapshot_after["per_user"][EMAIL_B] == {
                         "active_refresh_sessions": 1, "token_version": 0}
                     and snapshot_after["per_user"][EMAIL_C] == {
                         "active_refresh_sessions": 0, "token_version": 0})
    assert_ctx.check("a15", MAPPING_LOGOUT_ALL, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="a15", mapping=MAPPING_LOGOUT_ALL,
                request={"method": "POST", "path": "/api/v1/auth/logout-all",
                         "headers": {"Authorization": "Bearer <access:a10>"}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": None},
                sql_snapshot=snapshot_after, notifications_delta=delta)

    # a16: old access token now fails with TOKEN_VERSION_MISMATCH.
    before = ctx.notifications_before()
    response, bounds = get_json(ctx, "/api/v1/auth/me", token=_alias_value(ctx, "<access:a04>"))
    delta = len(ctx.listener.payloads) - before
    view = error_of(ctx, response)
    assert_ctx.check("a16", MAPPING_ME, "http", 401, response.status_code,
                     response.status_code == 401)
    assert_ctx.check("a16", MAPPING_ME, "http",
                     {"code": "TOKEN_VERSION_MISMATCH", "message": "Token version mismatch"},
                     view,
                     view == {"code": "TOKEN_VERSION_MISMATCH",
                              "message": "Token version mismatch"})
    assert_ctx.check("a16", MAPPING_ME, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="a16", mapping=MAPPING_ME,
                request={"method": "GET", "path": "/api/v1/auth/me",
                         "headers": {"Authorization": "Bearer <access:a04>"}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": ctx.normalizer.normalize(response.json(), ts_bounds=bounds)},
                ts_bounds=bounds, notifications_delta=delta)

    # a17: any old refresh token is revoked as well.
    before = ctx.notifications_before()
    response, bounds = post_json(ctx, "/api/v1/auth/refresh",
                                 {"refreshToken": _alias_value(ctx, "<refresh:a10>")})
    delta = len(ctx.listener.payloads) - before
    view = error_of(ctx, response)
    assert_ctx.check("a17", MAPPING_REFRESH, "http", 401, response.status_code,
                     response.status_code == 401)
    assert_ctx.check("a17", MAPPING_REFRESH, "http",
                     {"code": "REFRESH_REVOKED", "message": "Refresh token revoked"}, view,
                     view == {"code": "REFRESH_REVOKED", "message": "Refresh token revoked"})
    assert_ctx.check("a17", MAPPING_REFRESH, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="a17", mapping=MAPPING_REFRESH,
                request={"method": "POST", "path": "/api/v1/auth/refresh",
                         "headers": {"Content-Type": "application/json"},
                         "body": {"refreshToken": "<refresh:a10>"}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": ctx.normalizer.normalize(response.json(), ts_bounds=bounds)},
                ts_bounds=bounds, notifications_delta=delta)

    # a18: user B is untouched by A's logout-all.
    before = ctx.notifications_before()
    response, bounds = get_json(ctx, "/api/v1/auth/me", token=_alias_value(ctx, "<access:seedB>"))
    delta = len(ctx.listener.payloads) - before
    norm_body = ctx.normalizer.normalize(response.json(), ts_bounds=bounds)
    assert_ctx.check("a18", MAPPING_ME, "http", 200, response.status_code,
                     response.status_code == 200)
    assert_ctx.check("a18", MAPPING_ME, "http",
                     {"publicId": "<userB>", "role": "USER"},
                     {"publicId": norm_body.get("publicId"), "role": norm_body.get("role")},
                     norm_body.get("publicId") == "<userB>" and norm_body.get("role") == "USER")
    assert_ctx.check("a18", MAPPING_ME, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="a18", mapping=MAPPING_ME,
                request={"method": "GET", "path": "/api/v1/auth/me",
                         "headers": {"Authorization": "Bearer <access:seedB>"}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": norm_body},
                ts_bounds=bounds, notifications_delta=delta)

    # a19: A logs in again after logout-all (token_version 1).
    before = ctx.notifications_before()
    response, bounds = post_json(ctx, "/api/v1/auth/login",
                                 {"email": EMAIL_A, "password": ctx.passwords["A"]})
    data = response.json()
    register_token_aliases(ctx, "a19", data)
    snapshot_after = ctx.auth_snapshot()
    delta = len(ctx.listener.payloads) - before
    assert_ctx.check("a19", MAPPING_LOGIN, "http", 200, response.status_code,
                     response.status_code == 200)
    assert_ctx.check("a19", MAPPING_LOGIN, "sql",
                     {EMAIL_A: {"active": 1, "version": 1}},
                     {EMAIL_A: {"active": snapshot_after["per_user"][EMAIL_A]["active_refresh_sessions"],
                                "version": snapshot_after["per_user"][EMAIL_A]["token_version"]}},
                     snapshot_after["per_user"][EMAIL_A]["active_refresh_sessions"] == 1
                     and snapshot_after["per_user"][EMAIL_A]["token_version"] == 1)
    assert_ctx.check("a19", MAPPING_LOGIN, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="a19", mapping=MAPPING_LOGIN,
                request={"method": "POST", "path": "/api/v1/auth/login",
                         "headers": {"Content-Type": "application/json"},
                         "body": {"email": EMAIL_A, "password": "<passwordA>"}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": ctx.normalizer.normalize(data, ts_bounds=bounds)},
                ts_bounds=bounds, sql_snapshot=snapshot_after, notifications_delta=delta)

    # a20: change-password with the wrong old password -> 401 UNAUTHORIZED.
    before = ctx.notifications_before()
    response, bounds = post_json(ctx, "/api/v1/auth/change-password",
                                 {"oldPassword": ctx.passwords["bad"],
                                  "newPassword": ctx.passwords["A2"]},
                                 token=_alias_value(ctx, "<access:a19>"))
    delta = len(ctx.listener.payloads) - before
    snapshot_after = ctx.auth_snapshot()
    view = error_of(ctx, response)
    assert_ctx.check("a20", MAPPING_CHANGE, "http", 401, response.status_code,
                     response.status_code == 401)
    assert_ctx.check("a20", MAPPING_CHANGE, "http",
                     {"code": "UNAUTHORIZED", "message": "Invalid credentials"}, view,
                     view == {"code": "UNAUTHORIZED", "message": "Invalid credentials"})
    assert_ctx.check("a20", MAPPING_CHANGE, "sql",
                     {EMAIL_A: 1}, snapshot_after["per_user"][EMAIL_A]["active_refresh_sessions"],
                     snapshot_after["per_user"][EMAIL_A]["active_refresh_sessions"] == 1)
    assert_ctx.check("a20", MAPPING_CHANGE, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="a20", mapping=MAPPING_CHANGE,
                request={"method": "POST", "path": "/api/v1/auth/change-password",
                         "headers": {"Authorization": "Bearer <access:a19>",
                                     "Content-Type": "application/json"},
                         "body": {"oldPassword": "<passwordBad>", "newPassword": "<passwordA2>"}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": ctx.normalizer.normalize(response.json(), ts_bounds=bounds)},
                ts_bounds=bounds, sql_snapshot=snapshot_after, notifications_delta=delta)

    # a21: successful change-password rotates the hash, revokes all sessions
    # and bumps token_version again.
    hash_before = suite.query(ctx.dsn, "SELECT password_hash FROM users WHERE email=%s",
                              (EMAIL_A,))[0][0]
    before = ctx.notifications_before()
    response, bounds = post_json(ctx, "/api/v1/auth/change-password",
                                 {"oldPassword": ctx.passwords["A"],
                                  "newPassword": ctx.passwords["A2"]},
                                 token=_alias_value(ctx, "<access:a19>"))
    delta = len(ctx.listener.payloads) - before
    snapshot_after = ctx.auth_snapshot()
    hash_after = suite.query(ctx.dsn, "SELECT password_hash FROM users WHERE email=%s",
                             (EMAIL_A,))[0][0]
    assert_ctx.check("a21", MAPPING_CHANGE, "http", 204, response.status_code,
                     response.status_code == 204)
    assert_ctx.check("a21", MAPPING_CHANGE, "sql", {"passwordHashChanged": True},
                     hash_before != hash_after, hash_before != hash_after)
    assert_ctx.check("a21", MAPPING_CHANGE, "sql",
                     {EMAIL_A: {"active": 0, "version": 2}},
                     {EMAIL_A: {"active": snapshot_after["per_user"][EMAIL_A]["active_refresh_sessions"],
                                "version": snapshot_after["per_user"][EMAIL_A]["token_version"]}},
                     snapshot_after["per_user"][EMAIL_A]["active_refresh_sessions"] == 0
                     and snapshot_after["per_user"][EMAIL_A]["token_version"] == 2)
    assert_ctx.check("a21", MAPPING_CHANGE, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="a21", mapping=MAPPING_CHANGE,
                request={"method": "POST", "path": "/api/v1/auth/change-password",
                         "headers": {"Authorization": "Bearer <access:a19>",
                                     "Content-Type": "application/json"},
                         "body": {"oldPassword": "<passwordA>", "newPassword": "<passwordA2>"}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": None},
                sql_snapshot={**snapshot_after, "password_hash_changed": True},
                notifications_delta=delta)

    # a22: the old password no longer logs in.
    before = ctx.notifications_before()
    response, bounds = post_json(ctx, "/api/v1/auth/login",
                                 {"email": EMAIL_A, "password": ctx.passwords["A"]})
    delta = len(ctx.listener.payloads) - before
    view = error_of(ctx, response)
    assert_ctx.check("a22", MAPPING_LOGIN, "http", 401, response.status_code,
                     response.status_code == 401)
    assert_ctx.check("a22", MAPPING_LOGIN, "http",
                     {"code": "UNAUTHORIZED", "message": "Invalid credentials"}, view,
                     view == {"code": "UNAUTHORIZED", "message": "Invalid credentials"})
    assert_ctx.check("a22", MAPPING_LOGIN, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="a22", mapping=MAPPING_LOGIN,
                request={"method": "POST", "path": "/api/v1/auth/login",
                         "headers": {"Content-Type": "application/json"},
                         "body": {"email": EMAIL_A, "password": "<passwordA>"}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": ctx.normalizer.normalize(response.json(), ts_bounds=bounds)},
                ts_bounds=bounds, notifications_delta=delta)

    # a23: the new password logs in (token_version 2).
    before = ctx.notifications_before()
    response, bounds = post_json(ctx, "/api/v1/auth/login",
                                 {"email": EMAIL_A, "password": ctx.passwords["A2"]})
    data = response.json()
    register_token_aliases(ctx, "a23", data)
    snapshot_after = ctx.auth_snapshot()
    delta = len(ctx.listener.payloads) - before
    assert_ctx.check("a23", MAPPING_LOGIN, "http", 200, response.status_code,
                     response.status_code == 200)
    assert_ctx.check("a23", MAPPING_LOGIN, "sql",
                     {EMAIL_A: {"active": 1, "version": 2}},
                     {EMAIL_A: {"active": snapshot_after["per_user"][EMAIL_A]["active_refresh_sessions"],
                                "version": snapshot_after["per_user"][EMAIL_A]["token_version"]}},
                     snapshot_after["per_user"][EMAIL_A]["active_refresh_sessions"] == 1
                     and snapshot_after["per_user"][EMAIL_A]["token_version"] == 2)
    assert_ctx.check("a23", MAPPING_LOGIN, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="a23", mapping=MAPPING_LOGIN,
                request={"method": "POST", "path": "/api/v1/auth/login",
                         "headers": {"Content-Type": "application/json"},
                         "body": {"email": EMAIL_A, "password": "<passwordA2>"}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": ctx.normalizer.normalize(data, ts_bounds=bounds)},
                ts_bounds=bounds, sql_snapshot=snapshot_after, notifications_delta=delta)

    # a24: JSON body with text/plain media type -> 415 from the framework.
    before = ctx.notifications_before()
    response, bounds = post_json(
        ctx, "/api/v1/auth/login",
        {"email": EMAIL_A, "password": ctx.passwords["A2"]},
        content_type="text/plain",
        body_bytes=json.dumps({"email": EMAIL_A, "password": ctx.passwords["A2"]}).encode(),
    )
    delta = len(ctx.listener.payloads) - before
    norm_body = ctx.normalizer.normalize(response.json(), ts_bounds=bounds) \
        if _is_json(response) else {"raw": response.text[:200]}
    assert_ctx.check("a24", MAPPING_LOGIN, "http", 415, response.status_code,
                     response.status_code == 415)
    assert_ctx.check("a24", MAPPING_LOGIN, "http",
                     {"mediaTypeError": "Unsupported Media Type"},
                     {"mediaTypeError": norm_body.get("error") or norm_body.get("title")},
                     (norm_body.get("error") or norm_body.get("title"))
                     == "Unsupported Media Type")
    assert_ctx.check("a24", MAPPING_LOGIN, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="a24", mapping=MAPPING_LOGIN,
                request={"method": "POST", "path": "/api/v1/auth/login",
                         "headers": {"Content-Type": "text/plain"},
                         "body": {"email": EMAIL_A, "password": "<passwordA2>"}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": norm_body},
                ts_bounds=bounds, notifications_delta=delta)

    # a25: same 415 behavior on the refresh JSON endpoint.
    before = ctx.notifications_before()
    response, bounds = post_json(
        ctx, "/api/v1/auth/refresh", {"refreshToken": "x"},
        content_type="text/plain",
        body_bytes=json.dumps({"refreshToken": "x"}).encode(),
    )
    delta = len(ctx.listener.payloads) - before
    norm_body = ctx.normalizer.normalize(response.json(), ts_bounds=bounds) \
        if _is_json(response) else {"raw": response.text[:200]}
    assert_ctx.check("a25", MAPPING_REFRESH, "http", 415, response.status_code,
                     response.status_code == 415)
    assert_ctx.check("a25", MAPPING_REFRESH, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="a25", mapping=MAPPING_REFRESH,
                request={"method": "POST", "path": "/api/v1/auth/refresh",
                         "headers": {"Content-Type": "text/plain"},
                         "body": {"refreshToken": "<redacted>"}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": norm_body},
                ts_bounds=bounds, notifications_delta=delta)

    # a26-a28: protected endpoints without any token -> 401 from the security
    # entry point, state unchanged.
    for step_id, mapping, path, body in (
        ("a26", MAPPING_LOGOUT, "/api/v1/auth/logout",
         {"refreshToken": _alias_value(ctx, "<refresh:a23>")}),
        ("a27", MAPPING_LOGOUT_ALL, "/api/v1/auth/logout-all", None),
        ("a28", MAPPING_CHANGE, "/api/v1/auth/change-password",
         {"oldPassword": ctx.passwords["A2"], "newPassword": ctx.passwords["bad"]}),
    ):
        before = ctx.notifications_before()
        snapshot_before = ctx.auth_snapshot()
        response, bounds = post_json(ctx, path, body)
        delta = len(ctx.listener.payloads) - before
        snapshot_after = ctx.auth_snapshot()
        view = error_of(ctx, response)
        assert_ctx.check(step_id, mapping, "http", 401, response.status_code,
                         response.status_code == 401)
        assert_ctx.check(step_id, mapping, "http",
                         {"code": "UNAUTHORIZED", "message": "Authentication required"}, view,
                         view == {"code": "UNAUTHORIZED", "message": "Authentication required"})
        assert_ctx.check(step_id, mapping, "sql", snapshot_before, snapshot_after,
                         snapshot_after == snapshot_before)
        assert_ctx.check(step_id, mapping, "notification", 0, delta, delta == 0)
        finish_step(ctx, step_id=step_id, mapping=mapping,
                    request={"method": "POST", "path": path,
                             "headers": {"Content-Type": "application/json"},
                             "body": body if body else None},
                    http_response=response,
                    response={"status": response.status_code,
                              "contentType": response.headers.get("content-type"),
                              "body": ctx.normalizer.normalize(
                                  response.json(), ts_bounds=bounds)
                              if _is_json(response) else None},
                    ts_bounds=bounds, sql_snapshot=snapshot_after, notifications_delta=delta)

    # a29-a32: bean validation rejections on the JSON endpoints. a32 needs a
    # valid access token (change-password is a protected endpoint); the
    # others are permitAll and go without one.
    for step_id, mapping, path, payload, message, token_alias in (
        ("a29", MAPPING_LOGIN, "/api/v1/auth/login",
         {"email": "", "password": ctx.passwords["A"]}, "email must not be blank", None),
        ("a30", MAPPING_LOGIN, "/api/v1/auth/login",
         {"email": EMAIL_A, "password": ""}, "password must not be blank", None),
        ("a31", MAPPING_REFRESH, "/api/v1/auth/refresh",
         {"refreshToken": ""}, "refreshToken must not be blank", None),
        ("a32", MAPPING_CHANGE, "/api/v1/auth/change-password",
         {"oldPassword": ctx.passwords["A2"], "newPassword": "12345"},
         "newPassword size must be between 6 and 2147483647", "<access:a23>"),
    ):
        before = ctx.notifications_before()
        snapshot_before = ctx.auth_snapshot()
        response, bounds = post_json(
            ctx, path, payload,
            token=_alias_value(ctx, token_alias) if token_alias else None)
        delta = len(ctx.listener.payloads) - before
        snapshot_after = ctx.auth_snapshot()
        view = error_of(ctx, response)
        request_headers = {"Content-Type": "application/json"}
        if token_alias:
            request_headers["Authorization"] = f"Bearer {token_alias}"
        assert_ctx.check(step_id, mapping, "http", 400, response.status_code,
                         response.status_code == 400)
        assert_ctx.check(step_id, mapping, "http",
                         {"code": "VALIDATION_ERROR", "message": message}, view,
                         view.get("code") == "VALIDATION_ERROR"
                         and view.get("message") == message)
        assert_ctx.check(step_id, mapping, "sql", snapshot_before, snapshot_after,
                         snapshot_after == snapshot_before)
        assert_ctx.check(step_id, mapping, "notification", 0, delta, delta == 0)
        finish_step(ctx, step_id=step_id, mapping=mapping,
                    request={"method": "POST", "path": path,
                             "headers": request_headers,
                             "body": _validation_request_view(payload)},
                    http_response=response,
                    response={"status": response.status_code,
                              "contentType": response.headers.get("content-type"),
                              "body": ctx.normalizer.normalize(response.json(),
                                                               ts_bounds=bounds)},
                    ts_bounds=bounds, sql_snapshot=snapshot_after, notifications_delta=delta)

    # a33: register with an email that has no @ -> 400 "Invalid email" from
    # the service-level format check (bean validation passes first).
    before = ctx.notifications_before()
    snapshot_before = ctx.auth_snapshot()
    response, bounds = post_json(ctx, "/api/v1/auth/register",
                                 {"email": "pir19-c-at-baseline.test",
                                  "password": ctx.passwords["C"]})
    delta = len(ctx.listener.payloads) - before
    snapshot_after = ctx.auth_snapshot()
    view = error_of(ctx, response)
    assert_ctx.check("a33", MAPPING_REGISTER, "http", 400, response.status_code,
                     response.status_code == 400)
    assert_ctx.check("a33", MAPPING_REGISTER, "http",
                     {"code": "VALIDATION_ERROR", "message": "Invalid email"}, view,
                     view == {"code": "VALIDATION_ERROR", "message": "Invalid email"})
    assert_ctx.check("a33", MAPPING_REGISTER, "sql", snapshot_before, snapshot_after,
                     snapshot_after == snapshot_before)
    assert_ctx.check("a33", MAPPING_REGISTER, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="a33", mapping=MAPPING_REGISTER,
                request={"method": "POST", "path": "/api/v1/auth/register",
                         "headers": {"Content-Type": "application/json"},
                         "body": {"email": "pir19-c-at-baseline.test",
                                  "password": "<passwordC>"}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": ctx.normalizer.normalize(response.json(), ts_bounds=bounds)},
                ts_bounds=bounds, sql_snapshot=snapshot_after, notifications_delta=delta)

    # a34: both register fields invalid; the framework reports one field
    # error first (recorded as observed, code asserted, clones must agree).
    before = ctx.notifications_before()
    response, bounds = post_json(ctx, "/api/v1/auth/register",
                                 {"email": "", "password": "12345"})
    delta = len(ctx.listener.payloads) - before
    view = error_of(ctx, response)
    assert_ctx.check("a34", MAPPING_REGISTER, "http", 400, response.status_code,
                     response.status_code == 400)
    assert_ctx.check("a34", MAPPING_REGISTER, "http",
                     {"code": "VALIDATION_ERROR",
                      "message_one_of": ["email must not be blank",
                                         "password size must be between 6 and 2147483647"]},
                     {"code": view.get("code"), "message": view.get("message")},
                     view.get("code") == "VALIDATION_ERROR"
                     and view.get("message") in ("email must not be blank",
                                                 "password size must be between 6 and 2147483647"))
    assert_ctx.check("a34", MAPPING_REGISTER, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="a34", mapping=MAPPING_REGISTER,
                request={"method": "POST", "path": "/api/v1/auth/register",
                         "headers": {"Content-Type": "application/json"},
                         "body": {"email": "", "password": "<short>"}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": ctx.normalizer.normalize(response.json(), ts_bounds=bounds)},
                ts_bounds=bounds, notifications_delta=delta)

    # a35: logout with no request body at all -> 204 and nothing revoked.
    before = ctx.notifications_before()
    snapshot_before = ctx.auth_snapshot()
    response, bounds = post_json(ctx, "/api/v1/auth/logout", None,
                                 token=_alias_value(ctx, "<access:a23>"))
    delta = len(ctx.listener.payloads) - before
    snapshot_after = ctx.auth_snapshot()
    assert_ctx.check("a35", MAPPING_LOGOUT, "http", 204, response.status_code,
                     response.status_code == 204)
    assert_ctx.check("a35", MAPPING_LOGOUT, "sql", snapshot_before, snapshot_after,
                     snapshot_after == snapshot_before)
    assert_ctx.check("a35", MAPPING_LOGOUT, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="a35", mapping=MAPPING_LOGOUT,
                request={"method": "POST", "path": "/api/v1/auth/logout",
                         "headers": {"Authorization": "Bearer <access:a23>",
                                     "Content-Type": "application/json"},
                         "body": None},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": None},
                sql_snapshot=snapshot_after, notifications_delta=delta)

    # a36: login with a broken JSON body -> framework default 400.
    before = ctx.notifications_before()
    response, bounds = post_json(ctx, "/api/v1/auth/login", None,
                                 body_bytes=b"{not json")
    delta = len(ctx.listener.payloads) - before
    norm_body = ctx.normalizer.normalize(response.json(), ts_bounds=bounds) \
        if _is_json(response) else {"raw": response.text[:200]}
    assert_ctx.check("a36", MAPPING_LOGIN, "http", 400, response.status_code,
                     response.status_code == 400)
    assert_ctx.check("a36", MAPPING_LOGIN, "http",
                     {"frameworkDefaultError": "Bad Request"},
                     {"frameworkDefaultError": norm_body.get("error")
                      or norm_body.get("title")},
                     (norm_body.get("error") or norm_body.get("title")) == "Bad Request")
    assert_ctx.check("a36", MAPPING_LOGIN, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="a36", mapping=MAPPING_LOGIN,
                request={"method": "POST", "path": "/api/v1/auth/login",
                         "headers": {"Content-Type": "application/json"},
                         "body": {"raw": "{not json"}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": norm_body},
                ts_bounds=bounds, notifications_delta=delta)

    # a37: the stored refresh session token_hash equals the SHA-256 of the
    # refresh token handed out by a23, and its TTL is exactly 30 days.
    refresh_value = _alias_value(ctx, "<refresh:a23>")
    token_hash_hex = hashlib.sha256(refresh_value.encode("utf-8")).hexdigest()
    hash_rows = suite.query(
        ctx.dsn,
        "SELECT count(*) FROM refresh_sessions r JOIN users u ON u.id = r.user_id"
        " WHERE u.email = %s AND r.revoked_at IS NULL AND r.token_hash = %s"
        "   AND r.expires_at - r.created_at = interval '30 days'",
        (EMAIL_A, token_hash_hex))
    hash_matches = int(hash_rows[0][0]) == 1
    assert_ctx.check("a37", MAPPING_REFRESH, "sql",
                     {"hash_matches_sha256_of_issued_refresh": True, "ttl_is_30_days": True},
                     {"hash_matches_sha256_of_issued_refresh": hash_matches,
                      "ttl_is_30_days": hash_matches},
                     hash_matches)
    finish_step(ctx, step_id="a37", mapping=MAPPING_REFRESH,
                request={"method": "SQL", "path": "refresh_sessions token_hash/TTL",
                         "body": {"checks": ["token_hash == sha256(refresh:a23)",
                                            "expires_at - created_at == 30d"]}},
                response={"status": "verified", "contentType": None, "body":
                          {"hash_matches": hash_matches, "ttl_30_days": hash_matches}},
                sql_snapshot={"hash_and_ttl_verified": hash_matches})

    # a38: decode (not verify) one issued access token per JwtService:
    # header exactly {"alg": "HS256"}, the six expected claims, 900s
    # lifetime, matching sub/ver. Expect, actual and verdict use the same
    # helper so they cannot drift apart (round 18 recorded a "typ" header
    # expectation the server never sends).
    subject_uuid = str(suite.query(ctx.dsn, "SELECT public_id FROM users WHERE email = %s",
                                   (EMAIL_A,))[0][0])
    token = _alias_value(ctx, "<access:a23>")
    header_b64, claims_b64, _signature = token.split(".")
    header = json.loads(_b64url_decode(header_b64))
    claims = json.loads(_b64url_decode(claims_b64))
    now_epoch = time.time()
    expect, actual, passed = a38_check(header, claims, subject_uuid, now_epoch)
    fresh_iat = abs(claims.get("iat", 0) - now_epoch) <= A38_CLOCK_TOLERANCE_SECONDS
    lifetime_ok = claims.get("exp", 0) - claims.get("iat", 0) == 900
    assert_ctx.check("a38", MAPPING_LOGIN, "http", expect, actual, passed)
    finish_step(ctx, step_id="a38", mapping=MAPPING_LOGIN,
                request={"method": "DECODE", "path": "access token from a23 (not verified)",
                         "body": {"token": "<access:a23>"}},
                response={"status": "decoded", "contentType": None, "body": {
                    "header": header,
                    "claims": {"sub": "<userA>", "email": claims.get("email"),
                               "role": claims.get("role"), "ver": claims.get("ver"),
                               "iat": "<iat-in-bounds>" if fresh_iat else claims.get("iat"),
                               "exp": "<exp-in-bounds>" if lifetime_ok else claims.get("exp")},
                }})

    snapshot = ctx.auth_snapshot()
    active_total = sum(row["active_refresh_sessions"] for row in snapshot["per_user"].values())
    revoked_total = int(suite.query(
        ctx.dsn, "SELECT count(*) FROM refresh_sessions WHERE revoked_at IS NOT NULL")[0][0])
    total = int(suite.query(ctx.dsn, "SELECT count(*) FROM refresh_sessions")[0][0])
    assert_ctx.check("auth-final", MAPPING_LOGOUT_ALL, "sql",
                     {"total": 8, "active": 2, "revoked": 6},
                     {"total": total, "active": active_total, "revoked": revoked_total},
                     total == 8 and active_total == 2 and revoked_total == 6)


def _b64url_decode(segment: str) -> bytes:
    import base64

    return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))


def a38_check(header: dict, claims: dict, subject_uuid: str, now_epoch: float,
              email: str = EMAIL_A) -> tuple[dict, dict, bool]:
    """Pure helper for the a38 JWT assertion (round 20 diagnostics): the
    machine-readable expectation, the actual view and the verdict come from
    this one function so they cannot disagree, and BOTH dicts carry every
    condition that participates in the verdict:

    - header exactly {"alg": "HS256"} (no "typ");
    - the claim key set exactly sub/email/role/ver/iat/exp;
    - lifetime exp - iat exactly 900;
    - the issuing clock: iat within A38_CLOCK_TOLERANCE_SECONDS of now;
    - sub attribution resolves to the <userA> alias;
    - email attribution equals the test-mailbox constant (an alias-like
      constant, never a secret);
    - role exactly "USER"; ver exactly 2.

    A normal sample has expect == actual and passes; a single wrong input
    shows expect != actual with the mismatching key(s) from ``a38_diff_keys``.
    """
    lifetime = claims.get("exp", 0) - claims.get("iat", 0)
    fresh_iat = abs(claims.get("iat", 0) - now_epoch) <= A38_CLOCK_TOLERANCE_SECONDS
    expect = {
        "header": {"alg": "HS256"},
        "claims_keys": sorted(["sub", "email", "role", "ver", "iat", "exp"]),
        "lifetime_seconds": 900,
        "iat_within_clock_tolerance": True,
        "sub_is": "<userA>",
        "email_is": email,
        "role_is": "USER",
        "ver": 2,
    }
    actual = {
        "header": header,
        "claims_keys": sorted(claims.keys()),
        "lifetime_seconds": lifetime,
        "iat_within_clock_tolerance": fresh_iat,
        "sub_is": "<userA>" if claims.get("sub") == subject_uuid else claims.get("sub"),
        "email_is": claims.get("email"),
        "role_is": claims.get("role"),
        "ver": claims.get("ver"),
    }
    passed = (
        header == {"alg": "HS256"}
        and set(claims) == {"sub", "email", "role", "ver", "iat", "exp"}
        and lifetime == 900
        and fresh_iat
        and claims.get("sub") == subject_uuid
        and claims.get("ver") == 2
        and claims.get("email") == email
        and claims.get("role") == "USER"
    )
    return expect, actual, passed


def a38_diff_keys(expect: dict, actual: dict) -> list[str]:
    """The keys whose expectation and actual disagree (the a38 diagnostic
    names the exact condition that broke)."""
    return sorted(key for key in set(expect) | set(actual)
                  if expect.get(key) != actual.get(key))


def _validation_request_view(payload: dict) -> dict:
    """Request view for validation steps with secrets masked by placeholder."""
    view = {}
    for key, value in payload.items():
        if key in ("password", "newPassword", "oldPassword") and value:
            view[key] = "<masked>"
        elif key == "refreshToken":
            view[key] = "<masked>" if value else value
        else:
            view[key] = value
    return view


def _is_json(response) -> bool:
    return "json" in (response.headers.get("content-type") or "")


def _alias_value(ctx, alias: str) -> str:
    """Round 19 token lookup: strictly the value issued in THIS clone at the
    step the alias names (or the run-level seed value). The redactor's alias
    table is never consulted, so a same-value issuance under one alias can
    never redirect the lookup of another."""
    return ctx.issued_value(alias)


def _reverse_alias(ctx, alias: str) -> str:
    for value, known in ctx.redactor.pairs:
        if known == alias:
            return value
    return ""
