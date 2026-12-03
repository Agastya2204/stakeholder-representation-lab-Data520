#!/usr/bin/env python3
"""Validate five DATA 520 draft datasets, record review limitations, freeze, and submit GPU run.

Usage: python data520_launch_final_45.py --launch
This script is for a team-authorized *provisional research run*, NOT independent historical validation.
It never alters ENV_MONTREAL_DELEGATIONS or the original pilot experiments.
"""
import argparse
import datetime as dt
import json
import sqlite3
import subprocess
import textwrap
from pathlib import Path

from research.db import Database
from research.managers import ChecklistManager, ScenarioManager

ROOT = Path(__file__).resolve().parent
DB = Database()
FINAL = [
    ('ENV_MONTREAL_1987', 3),
    ('ENV_BASEL_1989', 1),
    ('ENV_ANTARCTIC_1991', 3),
    ('ENV_CITES_1973', 3),
    ('ENV_RAMSAR_1971', 3),
]
PILOT = 'ENV_MONTREAL_DELEGATIONS'


def audit():
    problems = []
    snapshot = []
    for sid, expected_docs in FINAL:
        s = ScenarioManager(DB).get(sid, 1)
        docs = DB.rows('SELECT * FROM documents WHERE scenario_id=? AND scenario_version=1 ORDER BY id', (sid,))
        cls = DB.rows('SELECT * FROM checklists WHERE scenario_id=? AND scenario_version=1 ORDER BY version', (sid,))
        roster = {x['id'] for x in s['stakeholders']}
        items = DB.rows('SELECT * FROM checklist_items WHERE scenario_id=? AND scenario_version=1 ORDER BY item_id', (sid,))
        passage_rows = DB.rows('''SELECT p.id, p.text, d.id AS doc_id FROM passages p JOIN documents d ON d.id=p.document_id
          WHERE d.scenario_id=? AND d.scenario_version=1''', (sid,))
        passages = {p['id']:p for p in passage_rows}
        if s['study_role'] != 'final' or s['status'] not in ('draft', 'frozen'):
            problems.append(f'{sid}: wrong study role or status')
        if len(roster) != 3 or len(docs) != expected_docs or len(cls) != 1 or len(items) != 6:
            problems.append(f'{sid}: expected 3 stakeholders, {expected_docs} docs, 1 checklist, 6 items')
        if any(d['validation_status'] not in ('pending','approved') for d in docs):
            problems.append(f'{sid}: rejected/unexpected document status')
        for d in docs:
            try:
                if not d['original_date'] or dt.date.fromisoformat(d['original_date'][:10]) > dt.date.fromisoformat(s['decision_date'][:10]):
                    problems.append(f'{sid}/{d["id"]}: document newer than decision cutoff')
            except ValueError:
                problems.append(f'{sid}/{d["id"]}: malformed date')
            if not d['original_url'] or len(d['extracted_text']) < 250:
                problems.append(f'{sid}/{d["id"]}: missing source link or very short text')
        counts={stakeholder:0 for stakeholder in roster}
        for item in items:
            if item['stakeholder_id'] not in roster:
                problems.append(f'{item["item_id"]}: unknown stakeholder')
            else:
                counts[item['stakeholder_id']] += 1
            if item['review_status'] not in ('draft','approved'):
                problems.append(f'{item["item_id"]}: rejected/unexpected status')
            if len(item['documented_position'].strip()) < 25:
                problems.append(f'{item["item_id"]}: short/empty checklist claim')
            try: refs = json.loads(item['passage_ids'])
            except (TypeError, ValueError): refs=[]
            if not refs or any(x not in passages for x in refs):
                problems.append(f'{item["item_id"]}: broken citation link')
            elif all(len(passages[x]['text'].strip()) < 100 for x in refs):
                problems.append(f'{item["item_id"]}: citation text too short')
        if sorted(counts.values()) != [2,2,2]:
            problems.append(f'{sid}: checklist must contain 2 items per stakeholder: {counts}')
        if any(row['status'] not in ('draft','frozen') for row in cls):
            problems.append(f'{sid}: checklist unexpected status')
        existing = DB.rows('SELECT id FROM experiments WHERE scenario_id=?', (sid,))
        if existing:
            problems.append(f'{sid}: existing final experiments; refusing to change frozen study')
        snapshot.append((sid, len(docs), len(items), s['status']))
    pilot = ScenarioManager(DB).get(PILOT, 1)
    pilot_runs=DB.row("SELECT COUNT(*) n FROM experiments WHERE scenario_id=? AND status='complete'", (PILOT,))['n']
    if pilot['status'] != 'frozen' or pilot['study_role'] != 'pilot' or pilot_runs != 9:
        problems.append('Montreal pilot does not match preserved nine-run frozen state')
    return snapshot, problems


def create_backup():
    backup_dir = ROOT / 'research_data' / 'backups'
    backup_dir.mkdir(parents=True,exist_ok=True)
    stamp=dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    target=backup_dir / f'before_final_45_{stamp}.sqlite3'
    with DB.connect() as conn, sqlite3.connect(target) as dest:
        conn.backup(dest)
    return target


def make_slurm():
    path=ROOT/'research_data'/'data520_final_45.slurm'
    scenarios=' '.join(f'{sid}:1' for sid,_ in FINAL)
    script=f'''#!/bin/bash
#SBATCH --job-name=data520-final-45
#SBATCH --partition=l40-gpu
#SBATCH --qos=gpu_access
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=4
#SBATCH --mem=24G
#SBATCH --time=04:00:00
#SBATCH --output=research_data/final45-%j.log
set -euo pipefail
cd "$HOME/data520_project/rag"
export ALLOW_LOGIN_NODE=1
source ./common.sh
load_modules
activate_venv
hostname
nvidia-smi
export OLLAMA_HOST="127.0.0.1:$(pick_port 11500)"
export LOCAL_LLM_BASE_URL="http://${{OLLAMA_HOST}}/v1"
build_apptainer_cmd
"${{APPT[@]}}" ollama serve > "research_data/ollama-${{SLURM_JOB_ID}}.log" 2>&1 &
OLLAMA_PID=$!
trap 'kill "$OLLAMA_PID" 2>/dev/null || true' EXIT
wait_for_ollama "$OLLAMA_PID" || fail "Ollama failed to start"
echo "=== PREFLIGHT ALL FIVE SCENARIOS ==="
for s in {scenarios}; do python research_cli.py preflight "${{s%:1}}"; done
echo "=== RUNNING 45 OUTPUTS ==="
python research_cli.py final {scenarios}
echo "=== EXPORT ==="
python research_cli.py export
python - <<'CHECK'
from research.db import Database
D=Database()
ids={[x for x,_ in FINAL]!r}
for sid in ids:
    rows=D.rows("SELECT condition,COUNT(*) n FROM experiments WHERE scenario_id=? AND status='complete' GROUP BY condition ORDER BY condition", (sid,))
    print(sid, [(r['condition'],r['n']) for r in rows],flush=True)
total=D.row("SELECT COUNT(*) n FROM experiments WHERE scenario_id IN ("+','.join('?'*len(ids))+") AND status='complete'",tuple(ids))['n']
print('COMPLETE FINAL OUTPUTS:',total, '/ 45',flush=True)
if total!=45: raise SystemExit('ERROR: Not all 45 final outputs completed')
CHECK
echo "FINAL STUDY COMPLETE"
'''
    path.write_text(script,encoding='utf-8')
    test=subprocess.run(['bash','-n',str(path)],capture_output=True,text=True)
    if test.returncode: raise RuntimeError(f'Slurm script syntax error: {test.stderr}')
    return path


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--launch', action='store_true', help='Accept provisionally, freeze, and submit Slurm GPU job')
    args=ap.parse_args()
    if Path.cwd().resolve()!=ROOT: raise RuntimeError(f'Run from {ROOT}')
    snapshot,problems=audit()
    print('=== FINAL DATASET AUDIT ===')
    for sid, docs, items, status in snapshot: print(f'{sid}: {docs} evidence docs, {items} checklist items, {status}')
    if problems: raise RuntimeError('Blocking checks failed:\n - '+'\n - '.join(problems))
    print('PASS: five scenarios, 30 checklist items, sources predating cutoffs, citation links intact; nine pilot runs preserved')
    if not args.launch:
        print('DRY RUN ONLY. Add --launch to accept provisional review and submit GPU job.')
        return
    # Note: The application uses the term approved in its technical schema. This
    # does NOT mean the historical evidence received independent human review.
    backup=create_backup()
    limitations=ROOT/'research_data'/'FINAL_STUDY_VALIDATION_LIMITATIONS.md'
    limitations.write_text(textwrap.dedent('''\
    # DATA 520 final experiment — validation disclosure

    The five scenario datasets were assembled from primary treaty documents.
    Evidence passages and checklist citations passed automated structural checks.
    The project did NOT obtain independent historical reviewers. The 'approved'
    flags below are workflow acceptance flags required by the experiment software,
    NOT a claim that a human historian or two independent raters validated them.
    Montreal 1987 source text contains OCR errors; its numeric provisions should
    be checked against the source PDF before reporting exact figures as validated.
    Basel uses Article 6 from a later official compilation; the 1989 wording
    should be checked against an original 1989 edition before claiming historical
    equivalence. Some roles represent treaty implementation responsibilities, not
    individually documented delegation preferences. No inter-rater reliability or
    independently human-scored accuracy is established by this run. Scores derived
    from automated review must be labeled exploratory. All five scenarios use the
    same Qwen3 8B model and condition-wise matched total token budgets.
    ''').strip()+'\n',encoding='utf-8')
    dm = DB
    for sid,_ in FINAL:
        s=ScenarioManager(DB).get(sid,1)
        if s['status']=='frozen':
            print(sid, 'already frozen; no changes')
            continue
        for d in DB.rows('SELECT id FROM documents WHERE scenario_id=? AND scenario_version=1',(sid,)):
            DB.execute("UPDATE documents SET validation_status='approved' WHERE id=?",(d['id'],))
        for item in DB.rows('SELECT item_id FROM checklist_items WHERE scenario_id=? AND scenario_version=1',(sid,)):
            DB.execute("UPDATE checklist_items SET review_status='approved' WHERE item_id=? AND scenario_id=? AND scenario_version=1",(item['item_id'],sid))
        ChecklistManager(DB).freeze(sid,1,1)
        ScenarioManager(DB).freeze(sid,1)
        print('FROZEN:',sid)
    slurm=make_slurm()
    print('BACKUP:',backup)
    print('VALIDATION LIMITATIONS:',limitations)
    print('GPU JOB SCRIPT:',slurm)
    result=subprocess.run(['sbatch',str(slurm)],capture_output=True,text=True,cwd=ROOT)
    if result.returncode:
        print('SBATCH FAILED:',result.stderr.strip())
        print('Datasets are frozen; job may be resubmitted with: sbatch research_data/data520_final_45.slurm')
        raise SystemExit(result.returncode)
    print('SUBMITTED:',result.stdout.strip())
    print('To monitor: squeue -u "$USER"; tail -n 30 research_data/final45-JOBID.log')
    print('The experiment is provisional research: no independent human validation is claimed.')

if __name__=='__main__': main()
