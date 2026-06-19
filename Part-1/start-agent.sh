#!/bin/bash
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT/agent"
set -a
source "$ROOT/.env"
set +a
export SSL_CERT_FILE="$ROOT/agent/venv/lib/python3.12/site-packages/certifi/cacert.pem"
export PYTHONUNBUFFERED=1
exec venv/bin/python agent.py dev
