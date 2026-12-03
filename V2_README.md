# DATA 520 — Experiment v2 (upgrade package)

## What this upgrade changes

- **A distinct Experiment v2.** The initial `~/data520_project/rag` is not edited. The deployment script copies it to `~/data520_project_v2/rag`, preserves an immutable-by-convention `v1_snapshot.sqlite3`, creates a separate `v1_evaluation.sqlite3` for AI ratings of the baseline, and clears only **final-study** generations from the v2 **copy**. Pilot outputs are retained. It refuses to install over an existing v2 workspace.
- **Controlled Qwen3 structured output.** Every condition receives common output-length limits and the same source citation ID whitelist. Native Ollama JSON schema constrains citation IDs, output structure, and stakeholder IDs. Pydantic and an independent citation check still reject invalid generations; failed attempts remain logged. Default budget is 1,024 tokens per stakeholder and three generation attempts (initial + two retries). v1 remains unchanged.
- **Auditable AI evaluation.** A separate evaluator scores documented claims (`supported`, `partially_supported`, `contradicted`, `not_established`), and checklist items (`covered`, `partially_covered`, `omitted`, `contradicted`). Hypothetical actions are not scored as historical facts. All results, reasons, source IDs, model digests, and raw failed attempts are stored separately from legacy human-review records. Evaluations can resume by stakeholder without duplicating complete assessments.
- **Frontend.** Human review and adjudication pages are removed from navigation, replaced by AI Evaluation, comparison, and results dashboards. V1 generation reliability is displayed as a preserved baseline, and the app can show V1 AI-assisted ratings after the separate baseline evaluation job completes.
- **Research integrity.** The original question remains unchanged. Prompt/model hashes, scenario/checklist snapshots, and seed controls remain. Same-model AI evaluation may share generation biases; no independent human reviewers or reliability coefficients are claimed. Do **not** interpret checklist matching as verified historical truth.

## Deployment — three commands on a Longleaf LOGIN terminal

First upload `DATA520_v2_upgrade.tar.gz` to **Files → Home Directory** in UNC Open OnDemand.

```bash
tar -xzf ~/DATA520_v2_upgrade.tar.gz -C ~
bash ~/DATA520_v2_upgrade/deploy.sh
cd ~/data520_project_v2/rag
```

This should print `cleared_final_runs: 45` and `preserved_pilot_runs: 9` for the supplied version. It will not overwrite v1. The model, Ollama container, caches, and venv are symlinked to existing installations rather than copied.

## Submit the separate v2 jobs

```bash
cd ~/data520_project_v2/rag
GEN_JOB=$(sbatch --parsable v2_generate.slurm)
echo "Generation job: $GEN_JOB"
sbatch --dependency=afterany:$GEN_JOB v2_evaluate.slurm
```

This queues AI evaluation to start after generation finishes, **even if some outputs fail validation**. If the evaluation does not finish before its GPU time limit, submit `sbatch v2_evaluate.slurm` again: complete parts resume, and the existing validated generations are unchanged. Do not concurrently launch multiple evaluators against the same database.

Optionally evaluate **V1 separately** for a baseline comparison (the v1 source DB is still never modified):

```bash
sbatch v2_evaluate_v1.slurm
```

**Queue availability, site quotas, and GPU-runtime requirements cannot be verified without accessing Longleaf.** The Slurm scripts request `l40-gpu`, `gpu_access`, one GPU, 4 CPUs, 24 GB memory, and 4-hour allocations. Adjust only to approved local policies; save any changes with your reproducibility record.

To monitor jobs:

```bash
squeue -u "$USER"
sacct -j JOB_ID --format=JobID,State,ExitCode,Elapsed
```

The logs will appear under `~/data520_project_v2/rag/research_data/` and are named `v2-generate-JOBID.log`, `v2-evaluate-JOBID.log`, or `v1-evaluate-JOBID.log`.

## Launch the upgraded frontend

Start an **approved interactive compute-node or Desktop allocation**; don't start `start.sh` on a login node. Inside the compute session:

```bash
cd ~/data520_project_v2/rag
bash start.sh
```

The browser inside a Longleaf Desktop can open `http://127.0.0.1:3001` (use the actual printed port). For browser access from Windows via a single-hop tunnel, `WEB_BIND_HOST=0.0.0.0 bash start.sh` is an opt-in temporary workaround, **not** a recommended public deployment: it exposes the development server on compute-node interfaces. Prefer the authorized Desktop, authenticated application access, or a site-approved web proxy. Do not use the open network binding for public or untrusted environments.

### Initial app access

This v2 version requires creation of a **researcher account** before accepting database-changing API requests. Use the **Account** tab to bootstrap one the first time; existing passwords were never included in the upgrade archive. The original separate v1 database is not changed.

## Data interpretation

- V2 generation reliability: `valid / 15` for each method.
- AI-assessed checklist coverage: full match = 1, partial = 0.5, omitted / contradicted = 0; denominator comprises rated checklist items. **No evaluation** = missing value, not zero.
- AI-assessed factual support: documented statements only; do not count hypothetical actions as historical facts.
- Reliability-adjusted checklist coverage includes failed generations as zero delivered coverage, but does **not** call those failures factual inaccuracies.
- Paired comparisons use **five scenarios as the maximum independent sample units**, requiring three fully evaluated repetitions per method within each scenario. This is descriptive and exploratory.
- V1 vs V2 reflects changes to prompts, constraints, output handling and evaluation design. It is an engineering comparison, not proof that multi-agent prompting causally improves accuracy.

## Tests before launch

```bash
cd ~/data520_project_v2/rag
python -m pytest -q tests/test_v2.py
python -m compileall -q research server.py research_cli.py
```

The v2 upgrade was unit-tested offline on the exported sample database. Actual Ollama/Slurm GPU generation and full browser behavior must be tested on Longleaf because the sandbox cannot access your cluster.

## Critical remaining limitations

The study's historical source records represent treaty obligations more clearly than delegation-specific negotiating positions. The same model architecture can judge and generate, introducing correlated errors. No code change can turn AI ratings into independently validated historical ground truth. Keep these limitations in the paper and demo.
