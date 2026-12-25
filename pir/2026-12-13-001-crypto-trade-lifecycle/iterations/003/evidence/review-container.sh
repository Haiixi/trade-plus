#!/usr/bin/env bash
# Run from the repo root. Simulate a Docker name being reused after inspection.
set -euo pipefail
E2E_RUN_DIR="$(mktemp -d)"
trap 'rm -rf "$E2E_RUN_DIR"' EXIT
E2E_PG_CONTAINER=review-paper-db
source scripts/e2e/paper_lifecycle_env.sh
ownership_set pg_container_name "$E2E_PG_CONTAINER"
ownership_set pg_container_id owned-id
ownership_set pg_created_by_script 1

docker() {
    case "$1" in
        inspect)
            if [[ "$2" == -f ]]; then
                echo owned-id
                # Between inspect and rm, a different container takes the name.
                echo replacement-id > "$E2E_RUN_DIR/current"
            fi
            ;;
        rm)
            target="$3"
            if [[ "$target" == "$E2E_PG_CONTAINER" ]]; then
                target="$(cat "$E2E_RUN_DIR/current")"
            fi
            echo "mock rm target=$target" >&2
            if [[ "$target" == replacement-id ]]; then
                touch "$E2E_RUN_DIR/wrong-target"
            fi
            ;;
        *) return 1 ;;
    esac
}

cmd_down
test ! -f "$E2E_RUN_DIR/wrong-target"
