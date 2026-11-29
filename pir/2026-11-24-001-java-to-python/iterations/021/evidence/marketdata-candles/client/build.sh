#!/bin/sh
# Round 21 evidence: build the web client chain bundle from the ORIGINAL,
# READ-ONLY repo modules.
#
# Usage: build.sh <api-base> <outfile>
#
# The loopback base of THIS run is injected at BUILD time via esbuild
# --define of import.meta.env.VITE_API_BASE_URL (the only import.meta usage
# in the bundled graph is shared/http/client.ts's API_BASE). The bearer
# token is NOT part of the bundle: it reaches the chain at RUNTIME via the
# PIR21_TOKEN environment variable.
set -eu

HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
# client -> marketdata-candles -> evidence -> 021 -> iterations ->
# 2026-11-24-001-java-to-python -> pir -> repository root
ROOT=$(CDPATH= cd -- "$HERE/../../../../../../../" && pwd)

API_BASE="$1"
OUTFILE="$2"
ESBUILD="$ROOT/apps/web/node_modules/.bin/esbuild"

if [ ! -x "$ESBUILD" ]; then
  echo "esbuild not found at $ESBUILD" >&2
  exit 3
fi

exec "$ESBUILD" "$HERE/entry.mjs" \
  --bundle \
  --platform=node \
  --format=cjs \
  "--define:import.meta.env.VITE_API_BASE_URL=\"$API_BASE\"" \
  "--outfile=$OUTFILE" \
  --log-level=warning
