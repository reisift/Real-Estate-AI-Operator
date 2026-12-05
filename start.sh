#!/usr/bin/env bash
set -euo pipefail
echo "[start] re-ai-operator-bootcamp memory_bus=${MEMORY_BUS:-0}"
exec "$@"
