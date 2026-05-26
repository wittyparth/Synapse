#!/usr/bin/env bash
set -euo pipefail

# Generate TypeScript types from the backend OpenAPI spec.
# Usage:
#   ./scripts/generate-api-types.sh              # uses default BACKEND_URL
#   BACKEND_URL=http://host:8000 ./script.sh      # custom URL (Docker)

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
BACKEND_URL="${BACKEND_URL:-http://localhost:8000}"
OPENAPI_URL="${BACKEND_URL}/api/v1/openapi.json"
OUTPUT_FILE="${PROJECT_DIR}/src/lib/api/schema.ts"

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

# Generate types
echo "→ Generating TypeScript types → ${OUTPUT_FILE} ..."
mkdir -p "$(dirname "${OUTPUT_FILE}")"
if ! npx --yes openapi-typescript "${OPENAPI_URL}" -o "${OUTPUT_FILE}" 2>&1; then
  echo "  ERROR: openapi-typescript failed" >&2
  exit 1
fi

echo "✓ Done. Generated $(wc -l < "${OUTPUT_FILE}") lines of types."
