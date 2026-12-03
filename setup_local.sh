#!/bin/bash
# One-time macOS/Linux workstation setup. This does not delete existing data.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
VENV="${LOCAL_RAG_VENV:-$(dirname "$ROOT")/rag-local-venv}"
command -v python3 >/dev/null || { echo "python3 is required" >&2; exit 1; }
command -v ollama >/dev/null || { echo "Install Ollama first (macOS: brew install ollama)." >&2; exit 1; }
[ -d "$VENV" ] || python3 -m venv "$VENV"
"$VENV/bin/pip" install -r "$ROOT/requirements.txt"
echo "Local environment ready at $VENV"
echo "The required model can be installed with: ollama pull qwen3:8b"
echo "Start the application with: bash start_local.sh"

