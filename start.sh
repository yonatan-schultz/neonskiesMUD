#!/bin/bash
# Neon Skies MUD — startup script
cd "$(dirname "$0")"

if [ ! -d .venv ]; then
    echo "[neonskies] Creating virtualenv..."
    python3 -m venv .venv
    .venv/bin/pip install aiosqlite anthropic --quiet
fi

if [ -z "$ANTHROPIC_API_KEY" ]; then
    echo "[neonskies] Warning: ANTHROPIC_API_KEY not set. NPCs will use fallback dialogue."
fi

echo "[neonskies] Starting server on port ${NS_PORT:-4000}..."
echo "[neonskies] Connect with: telnet localhost ${NS_PORT:-4000}"
exec .venv/bin/python server.py
