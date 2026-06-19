#!/bin/bash
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT/server"
set -a
source "$ROOT/.env"
set +a
venv/bin/uvicorn main:app --port 8000
