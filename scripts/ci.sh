#!/usr/bin/env bash
# TradePulse unified checks.
#
# Usage: scripts/ci.sh [all|backend|frontend|python]
#
#   all       run backend, then frontend, then python (default)
#   backend   mvn -pl tradepulse-bootstrap test (repo root; needs Docker)
#   frontend  npm run lint, npm run build, node --test (apps/web; needs Node 22)
#   python    python -m pytest -q (runtime/python; prefers runtime/python/.venv, else python on PATH, CI_PYTHON overrides)
#
# Each segment runs in a subshell from its own directory, so the caller's
# working directory never changes. The first failing segment stops the run
# with a non-zero exit code.
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
REPO_ROOT="$(cd -- "${SCRIPT_DIR}/.." && pwd -P)"

usage() {
  cat <<'EOF'
Usage: scripts/ci.sh [all|backend|frontend|python]

Run TradePulse checks for the whole repo or a single segment (default: all).

Segments (always run in this order):
  backend    mvn -pl tradepulse-bootstrap test         (repo root; needs Docker)
  frontend   npm run lint, npm run build, node --test  (apps/web; needs Node 22)
  python     python -m pytest -q                       (runtime/python; prefers .venv, CI_PYTHON overrides)
  all        backend, then frontend, then python

Options:
  -h, --help  show this help and exit

The first failing segment stops the run and exits non-zero.
EOF
}

run_backend() {
  mvn -pl tradepulse-bootstrap test
}

run_frontend() {
  npm run lint || return 1
  npm run build || return 1
  node --experimental-strip-types --test tests/*.test.ts || return 1
}

run_python() {
  local py="${CI_PYTHON:-}"
  if [[ -z "${py}" ]]; then
    if [[ -x "${REPO_ROOT}/runtime/python/.venv/bin/python" ]]; then
      py="${REPO_ROOT}/runtime/python/.venv/bin/python"
    else
      py="python"
    fi
  fi
  echo "python interpreter: ${py}"
  "${py}" -m pytest -q
}

run_stage() {
  local name="$1"
  local dir="$2"
  local func="$3"
  echo "==> [${name}] running in ${dir}..."
  if ! ( cd "${dir}" && "${func}" ); then
    echo "FAIL: ${name} segment failed" >&2
    exit 1
  fi
  echo "PASS: ${name}"
}

target="${1:-all}"
if [[ "${target}" == "-h" || "${target}" == "--help" ]]; then
  usage
  exit 0
fi

if [[ $# -gt 1 ]]; then
  echo "error: too many arguments" >&2
  usage >&2
  exit 2
fi

case "${target}" in
  all|backend|frontend|python) ;;
  *)
    echo "error: unknown segment: ${target}" >&2
    usage >&2
    exit 2
    ;;
esac

echo "TradePulse checks (repo: ${REPO_ROOT})"

case "${target}" in
  all)
    run_stage backend "${REPO_ROOT}" run_backend
    run_stage frontend "${REPO_ROOT}/apps/web" run_frontend
    run_stage python "${REPO_ROOT}/runtime/python" run_python
    echo "SUMMARY: all segments passed (backend, frontend, python)"
    ;;
  backend)
    run_stage backend "${REPO_ROOT}" run_backend
    echo "SUMMARY: backend segment passed"
    ;;
  frontend)
    run_stage frontend "${REPO_ROOT}/apps/web" run_frontend
    echo "SUMMARY: frontend segment passed"
    ;;
  python)
    run_stage python "${REPO_ROOT}/runtime/python" run_python
    echo "SUMMARY: python segment passed"
    ;;
esac
