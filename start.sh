#!/usr/bin/env bash
set -euo pipefail
echo "[start] ai-operator-team memory_bus=${MEMORY_BUS:-0}"
exec "$@"
