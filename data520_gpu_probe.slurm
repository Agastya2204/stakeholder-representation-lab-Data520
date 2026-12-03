#!/bin/bash
#SBATCH --job-name=data520_gpu_probe
#SBATCH --account=rc_gaikwad_pi
#SBATCH --partition=rtx6k_gpu
#SBATCH --qos=gpu_rtx6k
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=4
#SBATCH --mem=16G
#SBATCH --time=00:10:00
#SBATCH --output=logs/gpu_probe_%j.out
#SBATCH --error=logs/gpu_probe_%j.err

set -euo pipefail

echo "=== COMPUTE NODE ==="
hostname

echo
echo "=== GPU INFORMATION ==="
nvidia-smi

echo
echo "=== GPU MEMORY ==="
nvidia-smi --query-gpu=name,memory.total,memory.free \
  --format=csv

echo
echo "=== OLLAMA INSTALLATION ==="
if command -v ollama >/dev/null 2>&1; then
    which ollama
    ollama --version || true
else
    echo "Ollama not found in PATH"
fi

echo
echo "=== MODEL CONFIG ==="
module load python/3.12.4

cd ~/data520_project_v2/rag

~/data520_project/rag-venv/bin/python - <<'PY'
from research.model import ModelConfig

config = ModelConfig()

print("Model:", config.model)
print("Context:", config.context_window)
print("Temperature:", config.temperature)
print("Top-p:", config.top_p)
print("Tokens per stakeholder:", config.tokens_per_stakeholder)
PY

echo
echo "GPU DIAGNOSTIC COMPLETE"
