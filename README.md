# Stakeholder Representation Research Lab

This repository extends the Mr. Gaikwad's RAG starter into a controlled comparison of unstructured single-agent, structured single-agent, and independent stakeholder-agent Qwen3 8B simulations. The original exploratory RAG remains available but is excluded from the primary comparison.

## Research quick start (Longleaf)

Never run inference on a login node. Start an Open OnDemand desktop or an interactive job, then:

```bash
cd <persistent-work-folder>/rag
bash setup_rag.sh
bash start.sh
```

Open the URL printed by `start.sh`. In the dashboard:

1. Create a scenario and ordered stakeholders.
2. Upload PDF, TXT, or Markdown sources with original dates and approve their metadata.
3. Inspect stable passages, then freeze the scenario/corpus.
4. Create, approve, and freeze a human reference checklist.
5. Run the fairness preflight and each of three conditions for repetitions 1–3.
6. Assign completed outputs to two reviewers, score independently, adjudicate disagreements, and export results.

The application never silently truncates an oversized corpus. It preserves raw failed attempts and does not send reference checklists to Qwen.
Web launches are queued in a background worker (sequential by default), so the page may be closed while inference continues. Final metrics remain pending until two complete independent reviews exist, disagreements are adjudicated, and all three repetitions are ready. Each simulation remains bound to the exact frozen checklist version recorded at launch.

Uploads require an explicit authorization confirmation, reject mismatched PDF/binary text content, and should never contain classified or otherwise restricted material.

## Local workstation setup

With Ollama installed, run:

```bash
bash setup_local.sh
ollama pull qwen3:8b
bash start_local.sh
```

The local launcher starts Ollama only when needed and shuts down only the process it started. It never deletes model, research, or cache data. Use `bash start_local.sh real-test` for the opt-in real-model check.

### Command-line operation

With `bash start.sh` managing the Longleaf Ollama process:

```bash
bash start.sh preflight SC001 1
bash start.sh experiment run SC001 unstructured --version 1 --repetition 1
bash start.sh experiment run SC001 structured --version 1 --repetition 1
bash start.sh experiment run SC001 multi_agent --version 1 --repetition 1
```

To run all 45 final outputs after five scenarios are frozen:

```bash
bash start.sh experiment final SC001:1 SC002:1 SC003:1 SC004:1 SC005:1
```

For a checkpointed batch job using persistent SQLite state:

```bash
sbatch --export=ALL,SCENARIOS=SC001:1,SC002:1,SC003:1,SC004:1,SC005:1 run_experiment.slurm
```

Completed unique runs are durable; interrupted attempts remain incomplete and may be rerun. Do not change frozen model, prompt, corpus, checklist, or token settings during a final study.

### Experimental controls

- Required model: `qwen3:8b` through the native Ollama API.
- Temperature `0.2`, top-p `0.9`, explicit context `32768`, non-thinking mode, and seeds `101/202/303`.
- Default allowance `K=512` tokens per stakeholder. Both single-agent conditions receive `N×K`; multi-agent receives `K` for each of `N` independent calls.
- All calls receive the identical complete frozen corpus, roster, order, decision cutoff, logical schema, and model installation.
- The structured baseline is exactly one call. The multi-agent result is combined deterministically without a summarizer.
- Citation existence is machine-validated; support and historical correctness remain human judgments.

Run a separate pilot before freezing final settings to verify that `K=512` is adequate. Pilot scenarios are marked and excluded from final interpretation.

### Testing

```bash
pytest -q
```

Unit tests use mocked Ollama responses and do not download Qwen. A real preflight requires a running Ollama service with the model installed:

```bash
bash start.sh preflight SC001 1
```

On an allocated node, the opt-in direct integration check is:

```bash
RUN_REAL_OLLAMA=1 pytest -q -m real_ollama
```

Formatting tests do not establish historical accuracy, and Longleaf execution must still be verified on an allocated cluster node with Apptainer and Slurm.

The later local Qwen verification is recorded in [`REAL_MODEL_VERIFICATION.md`](REAL_MODEL_VERIFICATION.md). Longleaf/Slurm execution still requires verification on the cluster.

### Storage, reproducibility, and collaboration

`research_data/research.sqlite3` contains metadata, attempts, ratings, and analysis inputs; uploaded files and exports live below `research_data/`. Keep this directory on persistent `/work` or `/hickory` storage and back it up. It is intentionally ignored by Git.

The export endpoint and `python research_cli.py export` produce CSV tables, an analysis JSON file, and a manifest. Every run records its prompts, parameters, seed, timestamps, raw output, token counts, validation state, model digest, and Ollama version.

Create feature branches (`git switch -c feature/name`), run tests, and review migrations before merging. Never commit `.env`, credentials, model weights, restricted sources, or research participant data. No remote is configured or pushed automatically.

## Original exploratory RAG quick start

1. Get a Slurm session with **at least 4 CPUs and 16 GB** (section 0).
2. First time only: `bash setup_rag.sh`
3. Put `.txt` / `.pdf` files in `data/`, then `bash start.sh ingest`
4. `bash start.sh` (web page) or `bash start.sh cli` (ask questions in the terminal)

Always run these with `bash`, from inside the `rag` folder, never with `source`.

## How it works

```
data/*.txt, *.pdf --ingest--> chunks + embeddings --> chroma_db/ (local vector database)

your question --> embed --> find the 3 closest chunks --> Llama answers from them --> web page or terminal
```

| File | What it does |
|------|--------------|
| `setup_rag.sh` | Run **once**: installs Python packages, downloads Ollama and the models |
| `start.sh` | Run **every time**: `bash start.sh` (web), `bash start.sh cli` (terminal), `bash start.sh ingest` (index documents) |
| `common.sh` | Shared setup used by the two scripts above. You never run it |
| `ingest.py` | Splits your documents into chunks and stores them in `chroma_db/` |
| `rag.py` | Retrieval and answer generation |
| `server.py` | The web server (serves `public/index.html` and `/api/chat`) |
| `cli.py` | The terminal front end, started by `bash start.sh cli` |
| `.env` | Settings (created by the setup script from `.env.example`) |

## 0. Get a Slurm session (don't run on the login node)

Longleaf's rules: **research applications must not run on the login node.** The scripts
refuse to run there. **Ask for at least 4 CPUs and 16 GB of memory.** With fewer CPUs
answers take minutes. `start.sh` automatically uses however many CPUs your session has.

**Option A: Open OnDemand (easiest for viewing the web page)**
Log in at https://ondemand.rc.unc.edu/ and start a Longleaf Desktop session. **In the launch
form set CPUs to 4 or more and memory to 16 GB or more.** Open a terminal inside the desktop
and follow the steps below. You can open a web browser inside the same desktop, so no SSH
tunnel is needed. (There is no GPU on the `interact` partition; you don't need one.)

**Option B: SSH + interactive session**
```bash
ssh <your-onyen>@longleaf.unc.edu          # off campus: connect to the UNC VPN first
srun -t 4:00:00 -p interact -n 1 --cpus-per-task=4 --mem=16g --pty /bin/bash
```
Your prompt will change to a compute node name. Run everything below in that shell.
The `interact` partition allows at most 8 hours. When the time runs out, the session ends and
the app stops, so just start a new one.

## 1. First-time setup (once)

1. Find your work folder. It is `/work/users/<x>/<y>/<your-onyen>` or, for newer accounts,
   `/hickory/users/<x>/<y>/<your-onyen>`. Check with:
   `ls -d /work/users/*/*/$USER /hickory/users/*/*/$USER 2>/dev/null`
2. Upload the project files to a folder named `rag` inside it.
3. In your Slurm session (section 0), run:
   ```bash
   cd <your work folder>/rag
   bash setup_rag.sh
   ```
   This takes **15-20 minutes** and downloads a few GB. It prints little while pip works, so
   be patient. Wait for `Setup complete!`. It is safe to re-run if something fails.

**About Python environments.** The project uses exactly one: `rag-venv`, next to the `rag`
folder. You never activate anything yourself, and a conda `(base)` or any other environment
active in your shell is ignored by these scripts. Don't create other environments for this
project. If `start.sh` says the environment is broken or missing, run
`bash setup_rag.sh --rebuild`. To clean up old attempts (check the names first):
`ls -d <your work folder>/*venv*` and delete extras with `rm -rf`.

## 2. Add your documents

Put `.txt` and `.pdf` files in the `data/` folder inside `rag/` (subfolders are fine), then build the database:

```bash
bash start.sh ingest
```

- Run it again any time you add, change or delete files. Unchanged files are skipped, and
  files you deleted from `data/` are removed from the database.
- To wipe the database and start fresh: `bash start.sh ingest --reset`
- Scanned PDFs (images of text) won't work. The PDF must contain real, selectable text; the
  script warns you if it finds none.
- The last line tells you how many chunks and files are in the database.

## 3. Start the app (every time)

Start a Slurm session (section 0), then:

```bash
cd <your work folder>/rag
bash start.sh          # web page
bash start.sh cli      # or: ask questions in the terminal, no browser needed
```

`start.sh` prints a line starting `node=...` with your session's facts, loads the model
(**up to a minute or two the first time**), and then tells you the address to open. Later
questions take roughly 5-20 seconds.

Press **Ctrl+C** to stop. This shuts down Ollama too.

### Opening the page

The port is usually 3001, but `start.sh` picks another free one if needed. **Use the address it prints.**

- **OnDemand desktop:** open a browser inside the desktop and go to the printed address.
- **SSH:** the app is on a compute node, not on your laptop, so you need a tunnel.
  `start.sh` prints the exact command with your node name filled in. Run it on
  **your own computer**, then browse to the address it shows. If it is refused, use the
  OnDemand option instead.

## Choosing a model

Change `LOCAL_LLM_MODEL` in `.env`, then run `bash setup_rag.sh` again. It downloads only the
new model and reuses everything else. Sizes are download sizes from public model listings; the
memory column is a rough estimate (download size + about 4 GB), not something measured on
Longleaf. Run `seff <jobid>` after a session to see what you really used.

| Model (`LOCAL_LLM_MODEL`) | Download | `--mem` | Where | Notes |
|---|---|---|---|---|
| `llama3.2:3b` (default) | 2.0 GB | 8-16g | CPU, 4 CPUs | Fastest on CPU |
| `llama3.1:8b` | 4.9 GB | 16g | CPU 4-8 CPUs, or GPU | Several times slower than 3b on CPU |
| `qwen3:8b` | 5.2 GB | 16g | CPU 8 CPUs, or GPU | Reasoning model: set `LOCAL_LLM_MAX_TOKENS=1500` |
| `gpt-oss:20b` | 13 GB | 32g | **GPU** | Reasoning model: set `LOCAL_LLM_MAX_TOKENS=1500`. The tag is `20b` (there is no 22b) |

There is no GPT-4 in Ollama (OpenAI has not released its weights). OpenAI's open-weight
`gpt-oss` models are the closest thing that runs here. GPT-4 itself needs the Azure option in `.env`.

## Using a GPU (optional)

The `interact` partition has no GPU. Models up to about 8B work on CPU; `gpt-oss:20b` really
wants a GPU. From Longleaf's docs (https://help.rc.unc.edu/gpu/): GPU partitions include
`l40-gpu` (48 GB), `a100-gpu` (40 GB), `rtx6k_gpu` (96 GB), `volta-gpu` (16 GB) and `gpu`
(GTX 1080, 8 GB). GPU jobs need `--qos=gpu_access` and `--gres=gpu:1`, and are limited to
16 CPUs and 128 GB RAM. Request one GPU only. Interactive GPU sessions through OnDemand offer
A100 slices (5 GB, 10 GB) or a full A100 (2 hour limit, one per user).

## Troubleshooting

| Problem | Fix |
|---------|-----|
| `common.sh is missing` | The project folder is incomplete. Copy ALL files into `rag/` (including `common.sh`), then re-run `bash setup_rag.sh` |
| "The model returned an empty answer" | Reasoning model used its tokens thinking. Set `LOCAL_LLM_MAX_TOKENS=1500` in `.env` and restart |
| `This must not run on the login node` | Start a Slurm session first (section 0) |
| `WARNING: this session has only N CPU(s)` | Restart your session with 4 or more CPUs. In OnDemand set CPUs in the launch form |
| `Python environment missing` / `ollama.sif is missing` | Run `bash setup_rag.sh` |
| `Python environment is broken` / `libpython ... cannot open shared object file` | Run `bash setup_rag.sh --rebuild` |
| `could not prepare model` | The model isn't downloaded. Re-run `bash setup_rag.sh` |
| Answer is always "I don't know based on the provided documents." | Run `bash start.sh ingest`. The database is probably empty or your question doesn't match the documents |
| Answers seem to ignore a document you added | Re-run `bash start.sh ingest` and check it printed your file's name |
| Page says "Error: No answer from the model..." | `start.sh` must still be running in this same session. If it is, the model is overloaded; check `ollama.log` |
| Page can't reach the server / tunnel errors (`Connection refused`) | `start.sh` isn't running on the node in your tunnel command. Start it, then use the tunnel command it prints |
| "The model did not respond within 5 minutes" | Check the CPU count in the `node=...` line and the `ollama.log` lines it printed |
| Slow answers | Normal on CPU. Keep questions focused; more CPUs in your session help |
| Session ended and the app disappeared | Slurm sessions have a time limit. Start a new session and run `bash start.sh` again |
| Disk quota errors | Make sure `rag` lives in your work folder, not your home directory |
| Anything else | Send your instructor the `node=...` line and the last 20 lines of `ollama.log` |

## Settings (optional)

Edit `.env` in the `rag` folder:

- `LOCAL_LLM_MODEL`: the Ollama model name (default `llama3.2:3b`). After changing it, re-run
  `bash setup_rag.sh` to download the new model (see "Choosing a model").
- `LOCAL_LLM_MAX_TOKENS` / `LOCAL_LLM_TIMEOUT`: answer length cap (default 400) and seconds to wait (default 180).
- `LOCAL_EMBEDDING_MODEL`: the embedding model. **If you change it, run `bash start.sh ingest`**
  (it downloads the new model and re-indexes). Each embedding model gets its own collection.
- Chunk size is set at the top of `ingest.py`. Changing it re-ingests every file on the next run.
- The Ollama address and port are set automatically by `start.sh`.

## For instructors

- **Pin versions** so every student gets what you tested. After a working setup, run
  `pip freeze > requirements.txt` in the venv (large because of PyTorch, but exact), and pin
  the Ollama container by setting `OLLAMA_IMAGE=docker://ollama/ollama:<version>` when running
  `setup_rag.sh`, or by editing the default at the top of that file.
- `start.sh` creates a small per-session model named like `rag-llama3.2-3b-t4` whose thread
  count equals the Slurm allocation. The weights are shared, so it costs almost no disk.
- Ollama stays loaded for 4 hours of idle time, so questions after a pause aren't slow.
