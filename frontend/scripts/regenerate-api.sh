#!/usr/bin/env bash
set -euo pipefail

# Full pipeline: fetch OpenAPI spec from backend, then convert it to TypeScript types.
# Usage:
#   ./scripts/regenerate-api.sh                           # BACKEND_URL default
#   BACKEND_URL=http://host:8000 ./scripts/regenerate-api.sh   # custom URL (Docker)
#
# This is equivalent to running:
#   ./scripts/fetch-openapi.sh && ./scripts/generate-api-types.sh

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

echo "=== Step 1: Fetch OpenAPI spec ==="
if ! bash "${SCRIPT_DIR}/fetch-openapi.sh"; then
  echo "  ERROR: Failed to fetch OpenAPI spec" >&2
  exit 1
fi

echo ""
echo "=== Step 2: Generate TypeScript types ==="
if ! bash "${SCRIPT_DIR}/generate-api-types.sh"; then
  echo "  ERROR: Failed to generate TypeScript types" >&2
  exit 1
fi

echo ""
echo "✓ API types regenerated successfully!"
echo "   $(cat $(dirname "${SCRIPT_DIR}")/openapi.json | wc -c | tr -d ' ') bytes spec → src/lib/api/schema.ts"
