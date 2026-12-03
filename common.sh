#!/bin/bash
# Shared helpers, sourced by setup_rag.sh and start.sh. Not meant to be run directly.
# Needs bash. Everything here is plain setup: no model or app logic.

fail() { echo "Error: $*" >&2; exit 1; }

# --- Ignore whatever Python environment the student's shell has active ---
# A conda (base) or another venv on PATH can hijack "python" and build/run the wrong
# environment. Strip them first; the Python module loaded below is then used instead,
# and the project's own venv is put in front explicitly (see activate_venv).
clean_python_env() {
  local p keep="" IFS=:
  for p in $PATH; do
    case "$p" in
      *conda*|*Conda*|*/rag-venv/*|*/ragvenv/*|"${VIRTUAL_ENV:-/nonexistent}"/*) ;;
      *) keep="${keep:+$keep:}$p" ;;
    esac
  done
  PATH=$keep
  export PYTHONNOUSERSITE=1   # never pick up packages from ~/.local (a common source of odd errors)
  unset PYTHONPATH PYTHONHOME PYTHONSTARTUP VIRTUAL_ENV \
        CONDA_PREFIX CONDA_DEFAULT_ENV CONDA_SHLVL CONDA_PYTHON_EXE CONDA_EXE _CE_CONDA _CE_M
  hash -r
}
clean_python_env

# The rag/ folder is wherever this file lives; WORK is the folder that contains it.
RAG_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORK="$(dirname "$RAG_DIR")"
export RAG_DIR WORK

# --- Must run inside a Slurm job, never on the login node ---
if [ -z "$ALLOW_LOGIN_NODE" ]; then
  if [ -z "$SLURM_JOB_ID" ] || [[ "$(hostname)" == *login* ]]; then
    echo "This must not run on the login node. Start an interactive session first:"
    echo "  srun -t 4:00:00 -p interact -n 1 --cpus-per-task=4 --mem=16g --pty /bin/bash"
    echo "(Or use an Open OnDemand Longleaf Desktop session with 4+ CPUs and 16+ GB memory.)"
    exit 1
  fi
fi

case "$RAG_DIR" in
  /work/*|/hickory/*) ;;
  *) echo "Warning: $RAG_DIR is not under /work or /hickory. Models are several GB and may exceed your home quota." ;;
esac

# --- Keep big caches out of the small home quota ---
export HF_HOME=$WORK/.cache/huggingface
export PIP_CACHE_DIR=$WORK/.cache/pip
export APPTAINER_CACHEDIR=$WORK/.cache/apptainer
export APPTAINER_TMPDIR=$WORK/.cache/apptainer/tmp
mkdir -p "$HF_HOME" "$PIP_CACHE_DIR" "$APPTAINER_CACHEDIR" "$APPTAINER_TMPDIR"

export OLLAMA_SIF=$WORK/ollama.sif
export OLLAMA_MODELS=$WORK/ollama-models
mkdir -p "$OLLAMA_MODELS"

# Use the GPU only if this node really has one (the interact partition does not).
NV=""
if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi >/dev/null 2>&1; then NV="--nv"; fi

# load_modules [default]: load the Python and Apptainer modules. Normally it loads the exact
# Python module the venv was built with (recorded by setup_rag.sh), so a cluster-wide
# default change can't break the venv. "default" ignores that record (used by setup).
PYTHON_MODULE_FILE="$WORK/rag-venv/.python-module"
load_modules() {
  local py=python
  if [ "${1:-}" != "default" ] && [ -s "$PYTHON_MODULE_FILE" ]; then py=$(cat "$PYTHON_MODULE_FILE"); fi
  module purge
  module load "$py" apptainer || fail "could not load the modules '$py' and 'apptainer'. If the Python module no longer exists, run: bash setup_rag.sh --rebuild"
}

# activate_venv: use the project's one venv ($WORK/rag-venv) by putting it first on PATH.
# Deliberately not "source activate", so nothing else can end up stacked on top of it.
activate_venv() {
  [ -x "$WORK/rag-venv/bin/python" ] || fail "Python environment missing. Run: bash setup_rag.sh"
  "$WORK/rag-venv/bin/python" -c 'import sys' >/dev/null 2>&1 \
    || fail "Python environment is broken (its Python module changed). Run: bash setup_rag.sh --rebuild"
  export VIRTUAL_ENV="$WORK/rag-venv"
  export PATH="$VIRTUAL_ENV/bin:$PATH"
  hash -r
}

# env_value NAME DEFAULT: value from the real environment, else from .env, else DEFAULT.
env_value() {
  local v="${!1}"
  if [ -z "$v" ]; then
    v=$(grep -E "^$1=" "$RAG_DIR/.env" 2>/dev/null | tail -n 1 | cut -d= -f2- | tr -d "\"' \r")
  fi
  echo "${v:-$2}"
}

# pick_port PREFERRED: echo PREFERRED if it is free, otherwise a random free port.
# Needs python, so call it after load_modules.
pick_port() {
  local p=$1
  if (echo > "/dev/tcp/127.0.0.1/$p") 2>/dev/null; then
    p=$(python -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')
  fi
  echo "$p"
}

# build_apptainer_cmd: sets APPT, the command prefix that runs ollama in the container.
# Call after OLLAMA_HOST is set. Use:  "${APPT[@]}" ollama serve
build_apptainer_cmd() {
  APPT=(apptainer exec $NV --bind "$WORK"
        --env "OLLAMA_HOST=$OLLAMA_HOST"
        --env "OLLAMA_MODELS=$OLLAMA_MODELS"
        --env "OLLAMA_KEEP_ALIVE=4h"
        "$OLLAMA_SIF")
}

# wait_for_ollama PID: wait up to ~2 minutes for the server; fail early if it died.
wait_for_ollama() {
  local i
  for i in $(seq 60); do
    curl -s "http://$OLLAMA_HOST" >/dev/null 2>&1 && return 0
    kill -0 "$1" 2>/dev/null || return 1
    sleep 2
  done
  return 1
}
