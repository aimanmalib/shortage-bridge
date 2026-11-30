#!/usr/bin/env bash
# Generate both MCP servers with Synapse CLI from config/endpoints.toml. Arguments pass through to build_servers.py.
set -euo pipefail
cd "$(dirname "$0")/.."
export SYNAPSE_TELEMETRY=0
PY=".venv/bin/python"; [ -x "$PY" ] || PY="python3"
exec "$PY" scripts/build_servers.py "$@"
