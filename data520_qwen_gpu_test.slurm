#!/bin/bash
#SBATCH --job-name=data520_qwen_test
#SBATCH --account=rc_gaikwad_pi
#SBATCH --partition=rtx6k_gpu
#SBATCH --qos=gpu_rtx6k
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=4
#SBATCH --mem=24G
#SBATCH --time=00:20:00
#SBATCH --output=logs/qwen_test_%j.out
#SBATCH --error=logs/qwen_test_%j.err

set -euo pipefail

cd "$HOME/data520_project_v2/rag"

export ALLOW_LOGIN_NODE=1
source ./common.sh
load_modules
source "$HOME/data520_project/rag-venv/bin/activate"

echo "=== COMPUTE NODE ==="
hostname

echo
echo "=== GPU BEFORE INFERENCE ==="
nvidia-smi --query-gpu=name,memory.total,memory.used \
  --format=csv

echo
echo "=== STARTING OLLAMA ==="

export OLLAMA_HOST="127.0.0.1:$(pick_port 11500)"
export LOCAL_LLM_BASE_URL="http://${OLLAMA_HOST}"

test -f "$OLLAMA_SIF"
test -f "$OLLAMA_MODELS/manifests/registry.ollama.ai/library/qwen3/8b"

build_apptainer_cmd

"${APPT[@]}" ollama serve \
  > "logs/ollama_test_${SLURM_JOB_ID}.log" 2>&1 &

OLLAMA_PID=$!

cleanup() {
    kill "$OLLAMA_PID" 2>/dev/null || true
}
trap cleanup EXIT

READY=0

for i in $(seq 1 90); do
    if curl -fsS --max-time 2 \
       "http://${OLLAMA_HOST}/api/version" >/dev/null 2>&1; then
        READY=1
        break
    fi

    if ! kill -0 "$OLLAMA_PID" 2>/dev/null; then
        echo "ERROR: Ollama server exited"
        tail -50 "logs/ollama_test_${SLURM_JOB_ID}.log"
        exit 1
    fi

    sleep 2
done

if [ "$READY" -ne 1 ]; then
    echo "ERROR: Ollama failed to become ready"
    tail -50 "logs/ollama_test_${SLURM_JOB_ID}.log"
    exit 1
fi

echo "Ollama server: READY"

echo
echo "=== MODEL AVAILABILITY ==="

python - <<'PY'
import os
import requests

base = os.environ["LOCAL_LLM_BASE_URL"]

response = requests.get(
    base + "/api/tags",
    timeout=30
)
response.raise_for_status()

models = [
    model["name"]
    for model in response.json().get("models", [])
]

print("Available models:", models)

assert any(
    name == "qwen3:8b" or name.startswith("qwen3:8b-")
    for name in models
), "qwen3:8b not available in Ollama"

print("Qwen3 8B: FOUND")
PY

echo
echo "=== REAL MODEL INFERENCE ==="

python - <<'PY'
import os
import time
import requests

base = os.environ["LOCAL_LLM_BASE_URL"]

payload = {
    "model": "qwen3:8b",
    "stream": False,
    "think": False,
    "format": "json",
    "messages": [
        {
            "role": "system",
            "content": (
                "Return only valid JSON. "
                "Do not include explanations."
            )
        },
        {
            "role": "user",
            "content": (
                "Return a JSON object with exactly "
                "two keys: status and number. "
                "Set status to ready and number to 520."
            )
        }
    ],
    "options": {
        "num_ctx": 65536,
        "num_predict": 128,
        "temperature": 0.2,
        "top_p": 0.9,
        "seed": 101
    }
}

start = time.monotonic()

response = requests.post(
    base + "/api/chat",
    json=payload,
    timeout=600
)

response.raise_for_status()
data = response.json()

elapsed = time.monotonic() - start

content = data.get("message", {}).get("content", "")

print("Model response:", content)
print("Elapsed seconds:", round(elapsed, 2))
print("Prompt tokens:", data.get("prompt_eval_count"))
print("Completion tokens:", data.get("eval_count"))
print("Completion reason:", data.get("done_reason"))

import json

parsed = json.loads(content)

assert parsed["status"] == "ready"
assert parsed["number"] == 520

print("JSON validation: PASS")
print("Model inference: PASS")
PY

echo
echo "=== GPU AFTER INFERENCE ==="

nvidia-smi --query-gpu=name,memory.total,memory.used \
  --format=csv

echo
echo "=== STEP 79 COMPLETE ==="
echo "Real Qwen3 8B inference verified"
echo "No official experiments executed"
