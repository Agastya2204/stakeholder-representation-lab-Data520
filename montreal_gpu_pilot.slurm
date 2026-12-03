#!/bin/bash
#SBATCH --job-name=data520-montreal
#SBATCH --partition=l40-gpu
#SBATCH --qos=gpu_access
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=4
#SBATCH --mem=24G
#SBATCH --time=02:00:00
#SBATCH --output=research_data/montreal-%j.log

set -euo pipefail
cd "$HOME/data520_project/rag"

export ALLOW_LOGIN_NODE=1
source ./common.sh
load_modules
activate_venv

echo "GPU NODE:"
hostname
nvidia-smi

export OLLAMA_HOST="127.0.0.1:$(pick_port 11500)"
export LOCAL_LLM_BASE_URL="http://${OLLAMA_HOST}/v1"

build_apptainer_cmd
"${APPT[@]}" ollama serve > "research_data/ollama-${SLURM_JOB_ID}.log" 2>&1 &
OLLAMA_PID=$!
trap 'kill "$OLLAMA_PID" 2>/dev/null || true' EXIT

wait_for_ollama "$OLLAMA_PID" || fail "Ollama failed to start"

echo "RUNNING PREFLIGHT"
python research_cli.py preflight ENV_MONTREAL_DELEGATIONS

echo "RUNNING PILOT"
python research_cli.py matrix ENV_MONTREAL_DELEGATIONS:1

echo "PILOT COMPLETE"
python research_cli.py results
