#!/bin/sh
set -eu

config="${VIRA_CONFIG:-/data/config.yaml}"
if [ ! -f "$config" ] && [ -f /app/config.yaml ]; then
  mkdir -p "$(dirname "$config")"
  cp /app/config.yaml "$config"
fi

exec "$@"
