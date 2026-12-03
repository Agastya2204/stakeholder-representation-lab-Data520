#!/bin/bash
# First-time RAG setup for Longleaf / Hickory.
#   bash setup_rag.sh            set up (or finish setting up); finished parts are reused
#   bash setup_rag.sh --rebuild  throw away the Python environment and build it again
#
# There is exactly one Python environment ($WORK/rag-venv) and one container
# ($WORK/ollama.sif). To refresh the container, delete ollama.sif and re-run setup.
# The language model to download is LOCAL_LLM_MODEL in .env (default qwen3:8b).
# To switch models: edit .env, then re-run this script (it only downloads what is new).

COMMON="$(dirname "${BASH_SOURCE[0]}")/common.sh"
if [ ! -f "$COMMON" ]; then
  echo "Error: common.sh is missing from this folder ($(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd))." >&2
  echo "Copy the WHOLE project folder, including common.sh, then run this again." >&2
  exit 1
fi
source "$COMMON" || exit 1

# Instructors: pin this to the version you tested (e.g. docker://ollama/ollama:0.12.0)
OLLAMA_IMAGE=${OLLAMA_IMAGE:-docker://ollama/ollama:latest}
EMBED_MODEL=all-MiniLM-L6-v2
VENV="$WORK/rag-venv"

echo "Starting RAG setup in $RAG_DIR"
cd "$RAG_DIR" || fail "cannot enter $RAG_DIR"
[ -f requirements.txt ] || fail "requirements.txt not found in $RAG_DIR."

# Settings first, because they say which model to download.
if [ -f .env ]; then
  echo "Settings: .env already exists, leaving it alone."
else
  [ -f .env.example ] || fail ".env.example not found in $RAG_DIR."
  cp .env.example .env || fail "could not copy .env.example."
  echo "Settings: created .env"
fi
mkdir -p data
BASE_MODEL=$(env_value LOCAL_LLM_MODEL qwen3:8b)

echo "1/4 Python environment (first time takes 15-20 minutes; pip output is quiet, so be patient)..."
load_modules default
echo "    Python: $(python --version 2>&1) at $(command -v python)"

if [ "$1" = "--rebuild" ]; then
  echo "    --rebuild: removing the old environment."
  rm -rf "$VENV"
fi
if [ -x "$VENV/bin/python" ] && "$VENV/bin/python" -c 'import sys' >/dev/null 2>&1; then
  echo "    Reusing the existing environment."
else
  [ -e "$VENV" ] && echo "    The existing environment is broken; rebuilding it."
  rm -rf "$VENV"
  python -m venv "$VENV" || fail "could not create the virtual environment."
fi

# Remember which Python module built the venv, so start.sh loads the very same one.
PYMOD=$(module -t list 2>&1 | grep -i '^python' | head -n 1)
[ -n "$PYMOD" ] && echo "$PYMOD" > "$VENV/.python-module"

activate_venv
echo "    Installing into: $(command -v python)"
pip install -q --no-cache-dir -r requirements.txt || fail "pip install failed."
python -c "import sys, pysqlite3; sys.modules['sqlite3'] = sys.modules.pop('pysqlite3'); import flask, chromadb, openai, pypdf, dotenv, sentence_transformers" \
  || fail "packages installed but could not be imported. Try: bash setup_rag.sh --rebuild"

echo "2/4 Embedding model (so the first 'ingest' needs no network)..."
python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('$EMBED_MODEL')" \
  || fail "could not download the embedding model."

echo "3/4 Ollama container..."
if [ -f "$OLLAMA_SIF" ]; then
  echo "    already downloaded, skipping."
else
  apptainer pull "$OLLAMA_SIF" "$OLLAMA_IMAGE" || fail "apptainer pull failed."
fi

echo "4/4 Language model $BASE_MODEL (skipped if already downloaded; big models take a while)..."
export OLLAMA_HOST=127.0.0.1:$(pick_port 11500)
build_apptainer_cmd
"${APPT[@]}" ollama serve > ollama.log 2>&1 &
OLLAMA_PID=$!
cleanup() { pkill -P "$OLLAMA_PID" 2>/dev/null; kill "$OLLAMA_PID" 2>/dev/null; wait "$OLLAMA_PID" 2>/dev/null; }
trap cleanup EXIT
if ! wait_for_ollama "$OLLAMA_PID"; then
  echo "---- last lines of ollama.log ----"; tail -n 20 ollama.log
  fail "Ollama server did not start."
fi
"${APPT[@]}" ollama pull "$BASE_MODEL" || fail "model download failed. Check the name '$BASE_MODEL' (LOCAL_LLM_MODEL in .env)."
cleanup
trap - EXIT

echo
echo "Setup complete! Next:"
echo "  1. Put .txt / .pdf files in $RAG_DIR/data/"
echo "  2. bash start.sh ingest"
echo "  3. bash start.sh        (web page)   or   bash start.sh cli   (terminal)"
