#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

# Easy start: VIRA Server + bundled Ollama.
if [ ! -f .env ] && [ -f .env.example ]; then
  cp .env.example .env
  echo "Created .env from .env.example"
fi
docker compose --env-file .env -f deploy/compose.yaml up -d --build

echo
echo "VIRA Server:  http://localhost:${VIRA_PORT:-8000}"
echo "Model pull:   docker compose --env-file .env -f deploy/compose.yaml --profile setup run --rm model-pull"
echo "Logs:         docker compose --env-file .env -f deploy/compose.yaml logs -f vira"
