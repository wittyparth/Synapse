#!/usr/bin/env bash
set -euo pipefail

# Startup script for Docker frontend container.
# Waits for backend to be ready, regenerates API types, then starts Next.js.

BACKEND_URL="${BACKEND_URL:-http://host.docker.internal:8000}"
OPENAPI_URL="${BACKEND_URL}/api/v1/openapi.json"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

echo "→ Waiting for backend at ${BACKEND_URL} ..."

# Retry up to 60s for backend readiness
for i in $(seq 1 60); do
  HTTP_STATUS=$(curl -s -o /dev/null -w "%{http_code}" "${OPENAPI_URL}" 2>/dev/null || echo "000")
  if [ "${HTTP_STATUS}" = "200" ]; then
    echo "  Backend ready (attempt ${i})"
    break
  fi
  if [ "${i}" -eq 60 ]; then
    echo "  WARNING: Backend not reachable after 60 attempts — continuing without API types"
    break
  fi
  sleep 1
done

# Regenerate API types (fetch + convert) — best-effort
echo "→ Regenerating API types from OpenAPI spec ..."
BACKEND_URL="${BACKEND_URL}" bash "${SCRIPT_DIR}/regenerate-api.sh" || echo "  WARNING: API type regeneration failed — continuing"

echo "→ Starting Next.js dev server ..."
exec bun run dev
