#!/bin/bash
# Local workstation launcher. Longleaf users should continue using start.sh.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
VENV="${LOCAL_RAG_VENV:-$(dirname "$ROOT")/rag-local-venv}"
MODE="${1:-web}"
[ -x "$VENV/bin/python" ] || { echo "Local environment missing. Run: bash setup_local.sh" >&2; exit 1; }
command -v ollama >/dev/null || { echo "Ollama is not installed." >&2; exit 1; }
export OLLAMA_HOST="${OLLAMA_HOST:-127.0.0.1:11500}"
export LOCAL_LLM_BASE_URL="http://$OLLAMA_HOST/v1"
export LOCAL_LLM_MODEL="${LOCAL_LLM_MODEL:-qwen3:8b}"
export EXPERIMENT_BASE_MODEL="${EXPERIMENT_BASE_MODEL:-qwen3:8b}"
OLLAMA_PID=""
if ! curl -fsS "http://$OLLAMA_HOST/api/version" >/dev/null 2>&1; then
  OLLAMA_FLASH_ATTENTION=1 OLLAMA_KV_CACHE_TYPE=q8_0 ollama serve > "$ROOT/ollama.log" 2>&1 &
  OLLAMA_PID=$!
  for _ in $(seq 1 60); do curl -fsS "http://$OLLAMA_HOST/api/version" >/dev/null 2>&1 && break; kill -0 "$OLLAMA_PID" 2>/dev/null || { echo "Ollama failed to start" >&2; exit 1; }; sleep 1; done
fi
cleanup(){ [ -z "$OLLAMA_PID" ] || kill "$OLLAMA_PID" 2>/dev/null || true; }
trap cleanup EXIT INT TERM
curl -fsS "http://$OLLAMA_HOST/api/tags" | grep -q 'qwen3:8b' || { echo "qwen3:8b is not installed. Run: ollama pull qwen3:8b" >&2; exit 1; }
cd "$ROOT"
case "$MODE" in
  web) "$VENV/bin/python" server.py ;;
  preflight) "$VENV/bin/python" research_cli.py preflight "${2:?scenario ID required}" --version "${3:-1}" ;;
  experiment) shift; "$VENV/bin/python" research_cli.py "$@" ;;
  real-test) env RUN_REAL_OLLAMA=1 "$VENV/bin/pytest" -q -m real_ollama ;;
  *) echo "Usage: bash start_local.sh [web|preflight SCENARIO [VERSION]|experiment ARGS...|real-test]" >&2; exit 2 ;;
esac

