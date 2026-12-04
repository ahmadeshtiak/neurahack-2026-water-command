#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

VENV_DIR="$ROOT_DIR/.venv"
if [[ ! -x "$VENV_DIR/bin/python" ]]; then
    PYTHON_BOOTSTRAP="${PYTHON_BOOTSTRAP:-python3}"
    if ! command -v "$PYTHON_BOOTSTRAP" >/dev/null 2>&1; then
        printf 'Python is required to create %s.\n' "$VENV_DIR" >&2
        exit 1
    fi
    "$PYTHON_BOOTSTRAP" -m venv "$VENV_DIR"
fi

# shellcheck disable=SC1091
source "$VENV_DIR/bin/activate"
if ! python -c 'import fastapi, httpx, jsonschema, uvicorn' >/dev/null 2>&1; then
    python -m pip install -r requirements.txt
fi
if ! command -v curl >/dev/null 2>&1; then
    printf 'curl is required to check API readiness.\n' >&2
    exit 1
fi

python -m app.cli reset

API_PID=""
UI_PID=""
stop_process_tree() {
    local pid="$1"
    local child
    local children

    children="$(ps -o pid= --ppid "$pid" 2>/dev/null || true)"
    for child in $children; do
        stop_process_tree "$child"
    done
    kill -TERM "$pid" 2>/dev/null || true
}

cleanup() {
    local pid
    for pid in "$UI_PID" "$API_PID"; do
        if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
            stop_process_tree "$pid"
        fi
    done
    for pid in "$UI_PID" "$API_PID"; do
        if [[ -n "$pid" ]]; then
            wait "$pid" 2>/dev/null || true
        fi
    done
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

uvicorn app.main:app --host 0.0.0.0 --port 8000 &
API_PID=$!

ready=0
for _ in {1..60}; do
    if ! kill -0 "$API_PID" 2>/dev/null; then
        wait "$API_PID" 2>/dev/null || true
        printf 'API process exited before becoming healthy.\n' >&2
        exit 1
    fi
    http_status="$(curl --silent --output /dev/null --write-out '%{http_code}' \
        http://127.0.0.1:8000/health || true)"
    if [[ "$http_status" == "200" ]]; then
        ready=1
        break
    fi
    sleep 1
done
if [[ "$ready" -ne 1 ]]; then
    printf 'API did not become healthy within 60 seconds.\n' >&2
    exit 1
fi

if [[ -f "$ROOT_DIR/ui/package.json" ]]; then
    if ! command -v npm >/dev/null 2>&1; then
        printf 'ui/package.json exists, but npm is not installed.\n' >&2
        exit 1
    fi
    if [[ ! -d "$ROOT_DIR/ui/node_modules" ]]; then
        if [[ -f "$ROOT_DIR/ui/package-lock.json" ]]; then
            (cd "$ROOT_DIR/ui" && npm ci)
        else
            (cd "$ROOT_DIR/ui" && npm install)
        fi
    fi
    (
        cd "$ROOT_DIR/ui"
        export VITE_API_BASE_URL="${VITE_API_BASE_URL:-http://localhost:8000}"
        exec npm run dev -- --host 0.0.0.0 --port 5173
    ) &
    UI_PID=$!
    printf 'API: http://localhost:8000\nUI:  http://localhost:5173\n'
else
    printf 'API:     http://localhost:8000\nSwagger: http://localhost:8000/docs\n'
    printf 'No ui/package.json found; starting API only.\n'
fi

if [[ -n "$UI_PID" ]]; then
    set +e
    wait -n "$API_PID" "$UI_PID"
    status=$?
    set -e
    exit "$status"
fi

wait "$API_PID"
