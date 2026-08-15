#!/usr/bin/env bash
# Local Java API smoke: login (or register+login) then read-only GETs.
# Docs: docs/superpowers/specs/2026-08-15-ops-smoke-api-design.md
#       docs/superpowers/api/2026-08-15-ops-smoke-api-api.md
set -euo pipefail

BASE_URL="${BASE_URL:-http://localhost:8080}"
export SMOKE_EMAIL="${SMOKE_EMAIL:-guojiawei@tradepulse.local}"
export SMOKE_PASSWORD="${SMOKE_PASSWORD:-123456}"
SMOKE_REGISTER="${SMOKE_REGISTER:-0}"

HTTP_CODE=""
HTTP_BODY=""

die() {
  echo "FAIL: $*" >&2
  exit 1
}

require_cmd() {
  command -v "$1" >/dev/null 2>&1 || die "missing required command: $1"
}

require_cmd curl
require_cmd python3

json_get() {
  python3 -c 'import json,sys; print(json.load(sys.stdin)[sys.argv[1]])' "$1"
}

auth_payload() {
  python3 -c 'import json,os; print(json.dumps({"email": os.environ["SMOKE_EMAIL"], "password": os.environ["SMOKE_PASSWORD"]}))'
}

http_request() {
  local method="$1"
  local path="$2"
  local body="${3:-}"
  local token="${4:-}"
  local url="${BASE_URL%/}${path}"
  local tmp err code curl_ec
  tmp="$(mktemp)"
  err="$(mktemp)"
  local args=(-sS -o "$tmp" -w '%{http_code}' --connect-timeout 5 -X "$method" "$url" -H 'Accept: application/json')
  if [[ -n "$body" ]]; then
    args+=(-H 'Content-Type: application/json' -d "$body")
  fi
  if [[ -n "$token" ]]; then
    args+=(-H "Authorization: Bearer ${token}")
  fi

  set +e
  code="$(curl "${args[@]}" 2>"$err")"
  curl_ec=$?
  set -e

  HTTP_BODY="$(cat "$tmp")"
  HTTP_CODE="$code"
  local curl_err
  curl_err="$(cat "$err")"
  rm -f "$tmp" "$err"

  if [[ "$curl_ec" -ne 0 ]]; then
    if [[ "$curl_ec" -eq 7 ]]; then
      die "connection refused: cannot reach ${url} (is Java up at ${BASE_URL}?)"
    fi
    die "request failed: ${method} ${url} (curl exit ${curl_ec})${curl_err:+: ${curl_err}}"
  fi
}

expect_status() {
  local want="$1"
  local step="$2"
  if [[ "$HTTP_CODE" != "$want" ]]; then
    die "${step}: expected HTTP ${want}, got ${HTTP_CODE}${HTTP_BODY:+; body: ${HTTP_BODY}}"
  fi
  echo "OK ${step}"
}

payload="$(auth_payload)"

if [[ "$SMOKE_REGISTER" == "1" ]]; then
  http_request POST /api/v1/auth/register "$payload"
  expect_status 201 "POST /api/v1/auth/register"
fi

http_request POST /api/v1/auth/login "$payload"
expect_status 200 "POST /api/v1/auth/login"

ACCESS_TOKEN="$(printf '%s' "$HTTP_BODY" | json_get accessToken)" || die "login response missing accessToken"
[[ -n "$ACCESS_TOKEN" ]] || die "login response accessToken is empty"

http_request GET /api/v1/strategies "" "$ACCESS_TOKEN"
expect_status 200 "GET /api/v1/strategies"

http_request GET /api/v1/strategy-books "" "$ACCESS_TOKEN"
expect_status 200 "GET /api/v1/strategy-books"

http_request GET /api/v1/agent/tools "" "$ACCESS_TOKEN"
expect_status 200 "GET /api/v1/agent/tools"

http_request GET /api/v1/marketdata/indicators/recompute "" "$ACCESS_TOKEN"
expect_status 200 "GET /api/v1/marketdata/indicators/recompute"

echo "OK"
