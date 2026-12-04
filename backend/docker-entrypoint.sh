#!/bin/sh
set -eu

DB_PATH="${WRAPPED_DB_PATH:-/app/var/wrapped.db}"
mkdir -p "$(dirname "$DB_PATH")"

# Seed fixture demo DB on first boot so `docker compose up` works without API keys.
if [ ! -f "$DB_PATH" ]; then
  echo "No wrapped.db at ${DB_PATH}; seeding from data/fixtures (no API keys required)..."
  python -m ingest --fixture --db "$DB_PATH"
fi

exec "$@"
