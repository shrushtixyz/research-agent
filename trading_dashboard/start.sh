#!/bin/bash
# Start backend + frontend for the trading dashboard
set -e
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

if [ ! -d ".venv" ]; then
  echo "Creating venv..."
  python3 -m venv .venv
  .venv/bin/pip install -q -r requirements.txt
fi

echo "Starting API on http://localhost:8000 ..."
.venv/bin/python backend/main.py &
API_PID=$!

sleep 2
if ! curl -sf http://localhost:8000/api/health >/dev/null; then
  echo "Backend failed to start. Check errors above."
  kill $API_PID 2>/dev/null || true
  exit 1
fi

echo "Starting React UI on http://localhost:3000 ..."
cd frontend
if [ ! -d node_modules ]; then
  npm install
fi
npm start

kill $API_PID 2>/dev/null || true
