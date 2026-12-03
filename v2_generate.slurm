#!/bin/bash
#SBATCH --job-name=data520-v2-generate
#SBATCH --partition=l40-gpu
#SBATCH --qos=gpu_access
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=4
#SBATCH --mem=24G
#SBATCH --time=04:00:00
#SBATCH --output=research_data/v2-generate-%j.log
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
export EXPERIMENT_TOKENS_PER_STAKEHOLDER=1024
export EXPERIMENT_MAX_RETRIES=2
export EXPERIMENT_TEMPERATURE=0.2
export EXPERIMENT_TOP_P=0.9
export EXPERIMENT_CONTEXT_WINDOW=32768
export EXPERIMENT_THINK=false
export OLLAMA_HOST="127.0.0.1:$(pick_port 11500)"
export LOCAL_LLM_BASE_URL="http://${OLLAMA_HOST}/v1"
build_apptainer_cmd
"${APPT[@]}" ollama serve > "research_data/v2-ollama-${SLURM_JOB_ID}.log" 2>&1 &
OLLAMA_PID=$!
trap 'kill "$OLLAMA_PID" 2>/dev/null || true' EXIT
wait_for_ollama "$OLLAMA_PID" || fail "Ollama failed to start"
python - <<'PY'
from research.db import Database
from research.model import ModelConfig
D=Database()
print('V2 database:',D.path.resolve(),flush=True)
assert 'data520_project_v2' in str(D.path.resolve()), 'REFUSING to write in v1 DB'
print('Model generation controls:',ModelConfig(),flush=True)
PY
for s in ENV_MONTREAL_1987 ENV_BASEL_1989 ENV_ANTARCTIC_1991 ENV_CITES_1973 ENV_RAMSAR_1971; do
  python research_cli.py preflight "$s" || exit 1
done
set +e
python research_cli.py final ENV_MONTREAL_1987:1 ENV_BASEL_1989:1 ENV_ANTARCTIC_1991:1 ENV_CITES_1973:1 ENV_RAMSAR_1971:1
RESULT=$?
set -e
python research_cli.py export || true
python - <<'PY'
from research.db import Database
D=Database()
rows=D.rows("""SELECT condition,status,COUNT(*) n FROM experiments
 WHERE scenario_id IN ('ENV_MONTREAL_1987','ENV_BASEL_1989','ENV_ANTARCTIC_1991','ENV_CITES_1973','ENV_RAMSAR_1971')
 GROUP BY condition,status ORDER BY condition,status""")
for r in rows: print('V2',r,flush=True)
PY
exit "$RESULT"
