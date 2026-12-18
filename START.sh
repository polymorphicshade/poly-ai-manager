#!/usr/bin/env bash
# Launches the hub. Extra arguments are passed to "poly-ai-manager serve".
set -e
cd "$(dirname "$0")"

if [ ! -f ".venv/bin/activate" ]; then
    echo "Virtual environment not found at .venv. See README.md for setup."
    exit 1
fi

source ".venv/bin/activate"
exec poly-ai-manager serve --port 8080 "$@"
