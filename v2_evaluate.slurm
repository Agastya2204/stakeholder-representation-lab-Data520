#!/bin/bash
#SBATCH --job-name=data520-v2-ai-eval
#SBATCH --partition=l40-gpu
#SBATCH --qos=gpu_access
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=4
#SBATCH --mem=24G
#SBATCH --time=04:00:00
#SBATCH --output=research_data/v2-evaluate-%j.log
set -euo pipefail
cd "$HOME/data520_project_v2/rag"
[ -n "${SLURM_JOB_ID:-}" ] || { echo "Run via sbatch"; exit 1; }
export ALLOW_LOGIN_NODE=1
source ./common.sh
load_modules
activate_venv
export RESEARCH_DATA_DIR="$PWD/research_data"
export LOCAL_LLM_MODEL=qwen3:8b
export EXPERIMENT_BASE_MODEL=qwen3:8b
export EXPERIMENT_THINK=false
export OLLAMA_HOST="127.0.0.1:$(pick_port 11500)"
export LOCAL_LLM_BASE_URL="http://${OLLAMA_HOST}/v1"
build_apptainer_cmd
"${APPT[@]}" ollama serve > "research_data/v2-eval-ollama-${SLURM_JOB_ID}.log" 2>&1 &
OLLAMA_PID=$!
trap 'kill "$OLLAMA_PID" 2>/dev/null || true' EXIT
wait_for_ollama "$OLLAMA_PID" || fail "Ollama failed to start"
python - <<'PY'
from research.db import Database
D=Database()
print('V2 AI evaluation database:',D.path.resolve(),flush=True)
assert 'data520_project_v2' in str(D.path.resolve()), 'REFUSING to write in v1 DB'
PY
python research_cli.py ai-evaluate
python research_cli.py ai-results
python research_cli.py export
