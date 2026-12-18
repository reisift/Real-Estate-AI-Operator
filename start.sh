#!/usr/bin/env bash
set -euo pipefail
echo "[start] ai-operator-team group=${FLY_PROCESS_GROUP:-local} memory_bus=${MEMORY_BUS:-0}"
# Fly must signal the chat supervisor directly so it can stop all its gateways.
exec "$@"
