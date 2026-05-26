#!/usr/bin/env bash
set -euo pipefail

# Convert a local OpenAPI JSON file to TypeScript types using openapi-typescript.
# Usage:
#   ./scripts/generate-api-types.sh                        # reads frontend/openapi.json
#   OPENAPI_FILE=path/to/spec.json ./scripts/generate-api-types.sh   # custom path

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
INPUT_FILE="${OPENAPI_FILE:-${PROJECT_DIR}/openapi.json}"
OUTPUT_FILE="${PROJECT_DIR}/src/lib/api/schema.ts"

if [ ! -f "${INPUT_FILE}" ]; then
  echo "  ERROR: OpenAPI spec not found at ${INPUT_FILE}" >&2
  echo "  Run 'scripts/fetch-openapi.sh' first to download it from a running backend." >&2
  exit 1
fi

echo "→ Generating TypeScript types from $(basename "${INPUT_FILE}") → ${OUTPUT_FILE} ..."
mkdir -p "$(dirname "${OUTPUT_FILE}")"

if ! npx --yes openapi-typescript "${INPUT_FILE}" -o "${OUTPUT_FILE}" 2>&1; then
  echo "  ERROR: openapi-typescript failed" >&2
  exit 1
fi

echo "✓ Done. Generated $(wc -l < "${OUTPUT_FILE}") lines of types."
