#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

cleanup() {
  echo "Menghentikan backend & frontend..."
  kill 0 2>/dev/null || true
}
trap cleanup EXIT INT TERM

echo "Menjalankan FastAPI backend di http://127.0.0.1:8000 ..."
(cd "$ROOT_DIR/backend" && uv run bot-api) &

echo "Menjalankan React GUI di http://127.0.0.1:5173 ..."
(cd "$ROOT_DIR/frontend" && pnpm dev) &

wait
