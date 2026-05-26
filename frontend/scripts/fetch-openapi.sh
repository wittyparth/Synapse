#!/usr/bin/env bash
set -euo pipefail

# Fetch the OpenAPI spec from the running backend and save as a local JSON file.
# Usage:
#   ./scripts/fetch-openapi.sh                         # saves to frontend/openapi.json
#   BACKEND_URL=http://host:8000 ./scripts/fetch-openapi.sh   # custom URL (Docker)

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
BACKEND_URL="${BACKEND_URL:-http://localhost:8000}"
OPENAPI_URL="${BACKEND_URL}/api/v1/openapi.json"
OUTPUT_FILE="${PROJECT_DIR}/openapi.json"

echo "→ Fetching OpenAPI spec from ${OPENAPI_URL} ..."

# Retry up to 30s for backend readiness
for i in $(seq 1 30); do
  HTTP_STATUS=$(curl -s -o /dev/null -w "%{http_code}" "${OPENAPI_URL}" 2>/dev/null || echo "000")
  if [ "${HTTP_STATUS}" = "200" ]; then
    echo "  Backend ready (attempt ${i})"
    break
  fi
  if [ "${i}" -eq 30 ]; then
    echo "  ERROR: Backend not reachable at ${OPENAPI_URL} after 30 attempts" >&2
    exit 1
  fi
  sleep 1
done

echo "→ Saving spec to ${OUTPUT_FILE} ..."
curl -sS "${OPENAPI_URL}" -o "${OUTPUT_FILE}"
echo "✓ Done. Saved $(wc -c < "${OUTPUT_FILE}") bytes to $(basename "${OUTPUT_FILE}")"
