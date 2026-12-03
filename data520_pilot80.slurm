#!/bin/bash
#SBATCH --job-name=data520-pilot80
#SBATCH --account=rc_gaikwad_pi
#SBATCH --partition=rtx6k_gpu
#SBATCH --qos=gpu_rtx6k
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=4
#SBATCH --mem=24G
#SBATCH --time=02:00:00
#SBATCH --output=logs/pilot80_%j.out
#SBATCH --error=logs/pilot80_%j.err

set -eo pipefail
cd "$HOME/data520_project_v2/rag"

export ALLOW_LOGIN_NODE=1
source ./common.sh
load_modules
source "$HOME/data520_project/rag-venv/bin/activate"

export LOCAL_LLM_MODEL=qwen3:8b
export EXPERIMENT_BASE_MODEL=qwen3:8b
export EXPERIMENT_CONTEXT_WINDOW=65536
export EXPERIMENT_TOKENS_PER_STAKEHOLDER=1024
export EXPERIMENT_TEMPERATURE=0.2
export EXPERIMENT_TOP_P=0.9
export EXPERIMENT_THINK=false
export LOCAL_LLM_TIMEOUT=900
export EXPERIMENT_MAX_RETRIES=1

export OLLAMA_HOST="127.0.0.1:$(pick_port 11500)"
export LOCAL_LLM_BASE_URL="http://${OLLAMA_HOST}"

mkdir -p research_data/pilot80
export PILOT_DB="$PWD/research_data/pilot80/pilot_${SLURM_JOB_ID}.sqlite3"

python - <<'PY'
import os
import sqlite3
from pathlib import Path

src = Path("research_data/research.sqlite3")
dst = Path(os.environ["PILOT_DB"])
assert src.is_file()
assert not dst.exists()

source = sqlite3.connect(f"file:{src.resolve()}?mode=ro", uri=True)
target = sqlite3.connect(dst)
source.backup(target)
assert target.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

row = target.execute("""
SELECT s.status, c.status
FROM scenarios s
JOIN checklists c
ON c.scenario_id=s.id AND c.scenario_version=s.version
WHERE s.id='ENV_BASEL_1989' AND s.version=1
AND c.status='frozen'
LIMIT 1
""").fetchone()

assert row and row[0] == "frozen", "Pilot scenario not eligible"
print("PILOT DATABASE:", dst, flush=True)
print("Original research database preserved", flush=True)

source.close()
target.close()
PY

build_apptainer_cmd

"${APPT[@]}" ollama serve \
  > "logs/pilot80_ollama_${SLURM_JOB_ID}.log" 2>&1 &
OLLAMA_PID=$!

trap 'kill "$OLLAMA_PID" 2>/dev/null || true' EXIT

READY=0
for i in $(seq 1 90); do
    if curl -fsS --max-time 2 \
       "http://${OLLAMA_HOST}/api/version" >/dev/null 2>&1; then
        READY=1
        break
    fi
    kill -0 "$OLLAMA_PID" 2>/dev/null || break
    sleep 2
done

[ "$READY" -eq 1 ] || {
    echo "ERROR: Ollama did not start"
    tail -30 "logs/pilot80_ollama_${SLURM_JOB_ID}.log"
    exit 1
}

echo "OLLAMA READY"

python -u <<'PY'
import os
import time
from research.db import Database
from research.experiment import ExperimentRunner

db = Database(os.environ["PILOT_DB"])
runner = ExperimentRunner(db)

scenario = "ENV_BASEL_1989"

print("PILOT START:", scenario, flush=True)

for condition in ("unstructured", "structured", "multi_agent"):
    print("START:", condition, flush=True)
    started = time.monotonic()

    try:
        result = runner.run(
            scenario, 1, condition, 1, max_retries=1
        )
    except Exception as exc:
        print("FAILED:", condition, str(exc), flush=True)
        raise

    elapsed = round(time.monotonic() - started, 2)
    print(
        "RESULT:", condition,
        result.get("status"),
        "seconds:", elapsed,
        flush=True
    )

print("STEP 80 PILOT COMPLETE", flush=True)
PY
