#!/bin/bash
# Submit from persistent project storage, for example:
# sbatch --export=ALL,SCENARIOS=SC001:1,SC002:1 run_experiment.slurm
#SBATCH --job-name=stakeholder-experiment
#SBATCH --cpus-per-task=8
#SBATCH --mem=32G
#SBATCH --time=08:00:00
#SBATCH --output=research_data/slurm-%j.log
set -euo pipefail
[ -n "${SCENARIOS:-}" ] || { echo "Set SCENARIOS to comma-separated ID:version values" >&2; exit 2; }
export ALLOW_LOGIN_NODE=1
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"
source ./common.sh
load_modules
activate_venv
export OLLAMA_HOST="127.0.0.1:$(pick_port 11500)"
export LOCAL_LLM_BASE_URL="http://$OLLAMA_HOST/v1"
build_apptainer_cmd
"${APPT[@]}" ollama serve > "research_data/ollama-${SLURM_JOB_ID}.log" 2>&1 &
OLLAMA_PID=$!
trap 'kill "$OLLAMA_PID" 2>/dev/null || true' EXIT INT TERM
wait_for_ollama "$OLLAMA_PID" || fail "Ollama did not start"
IFS=, read -ra ITEMS <<< "$SCENARIOS"
python research_cli.py final "${ITEMS[@]}"
