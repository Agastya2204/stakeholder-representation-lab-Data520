#!/usr/bin/env python3
"""Recover DATA 520 final run after output-token truncation.

Run in ~/data520_project/rag. Archives the prior final-run database,
resets ONLY five final scenario experiment records (not the pilot),
raises identical output-token allowance for all experimental conditions,
patches batch failure isolation, and optionally submits the existing Slurm job.
"""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys

FINAL_IDS = (
    'ENV_MONTREAL_1987', 'ENV_BASEL_1989', 'ENV_ANTARCTIC_1991',
    'ENV_CITES_1973', 'ENV_RAMSAR_1971',
)
TOKEN_SETTING = 1024  # single-agent total 3 * 1024 = 3072; multi 1024 per stakeholder
OLD_LINE = 'return [self.run(sid,v,c,r) for sid,v in scenario_ids for c in CONDITIONS for r in (1,2,3)]'
NEW_BLOCK = '''results=[]
        failures=[]
        for sid,v in scenario_ids:
            for c in CONDITIONS:
                for r in (1,2,3):
                    try:
                        record=self.run(sid,v,c,r)
                        results.append(record)
                        print(f"RUN COMPLETE {sid} {c} repetition={r}", flush=True)
                    except Exception as exc:
                        failures.append((sid,c,r,str(exc)))
                        print(f"RUN INCOMPLETE {sid} {c} repetition={r}: {exc}", flush=True)
        print(f"MATRIX SUMMARY: {len(results)} complete/previously complete, {len(failures)} failures", flush=True)
        if failures:
            raise RuntimeError(f"{len(failures)} experiment(s) incomplete; see RUN INCOMPLETE log lines; rerunning resumes missing runs")
        return results'''


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--apply', action='store_true', help='perform backup/reset/patch and submit GPU job')
    args=ap.parse_args()
    root=Path(__file__).resolve().parent
    os.chdir(root)
    sys.path.insert(0,str(root))
    from research.db import Database
    db=Database()
    dbpath=Path(db.path)
    if not dbpath.exists(): raise RuntimeError('Database does not exist')
    exp_path=root/'research'/'experiment.py'
    env_path=root/'.env'
    slurm_path=root/'research_data'/'data520_final_45.slurm'
    if not slurm_path.is_file(): raise RuntimeError(f'Missing prior batch script {slurm_path}')
    current=exp_path.read_text()
    if OLD_LINE not in current and NEW_BLOCK not in current:
        raise RuntimeError('Unexpected experiment.py: cannot safely patch run_matrix')
    if not env_path.is_file(): raise RuntimeError('Missing .env file')
    slurm=slurm_path.read_text()
    if 'research_cli.py' not in slurm or 'final' not in slurm:
        raise RuntimeError('Unexpected Slurm job script; refusing to submit')
    if re.search(r'(?m)^\s*(?:export\s+)?EXPERIMENT_TOKENS_PER_STAKEHOLDER=',slurm):
        raise RuntimeError('Slurm script overrides tokens-per-stakeholder; manual review required')
    # An active previous job could be writing database rows.
    status=subprocess.run(['squeue','-h','-j','10407343','-o','%T'],capture_output=True,text=True)
    if status.returncode == 0 and status.stdout.strip():
        raise RuntimeError('Old Slurm job 10407343 is still active: '+status.stdout.strip())
    placeholders=','.join('?' for _ in FINAL_IDS)
    with db.connect() as con:
        rows=con.execute(f'SELECT scenario_id,status,COUNT(*) FROM experiments WHERE scenario_id IN ({placeholders}) GROUP BY scenario_id,status',FINAL_IDS).fetchall()
        pilot_count=con.execute("SELECT COUNT(*) FROM experiments WHERE scenario_id='ENV_MONTREAL_DELEGATIONS'").fetchone()[0]
        ids=[r[0] for r in con.execute(f'SELECT id FROM experiments WHERE scenario_id IN ({placeholders})',FINAL_IDS)]
        dependent=[]
        for (table,) in con.execute("SELECT name FROM sqlite_master WHERE type='table'"):
            if table.startswith('sqlite_') or table in ('experiments','attempts'): continue
            # Explicit FKs or experiment_id column are guarded.
            cols={r[1] for r in con.execute('PRAGMA table_info("'+table.replace('"','""')+'")')}
            if 'experiment_id' in cols and ids:
                n=con.execute('SELECT COUNT(*) FROM "'+table.replace('"','""')+'" WHERE experiment_id IN ('+','.join('?' for _ in ids)+')',ids).fetchone()[0]
                if n: dependent.append((table,n))
    print('Final run rows:',[(r[0],r[1],r[2]) for r in rows])
    print('Pilot experiment records (preserved):',pilot_count)
    if dependent: raise RuntimeError(f'Other tables contain final-run records: {dependent}; safe reset requires custom migration')
    if not args.apply:
        print('DRY RUN: use --apply to archive prior runs, reset only final-study experiment rows, increase all token budgets, and resubmit.')
        return
    stamp=dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    backupdir=root/'research_data'/'backups'; backupdir.mkdir(parents=True,exist_ok=True)
    dbbackup=backupdir/f'before_token_budget_restart_{stamp}.sqlite3'
    with sqlite3.connect(str(dbpath)) as original, sqlite3.connect(str(dbbackup)) as dest:
        original.backup(dest)
    shutil.copy2(exp_path, backupdir/f'experiment_before_token_budget_restart_{stamp}.py')
    shutil.copy2(env_path, backupdir/f'env_before_token_budget_restart_{stamp}.txt')
    # Do not modify any source prompts or outputs; change only budget and error isolation.
    if OLD_LINE in current:
        patched=current.replace(OLD_LINE,NEW_BLOCK,1)
        compile(patched,str(exp_path),'exec')
        exp_path.write_text(patched)
    env=env_path.read_text()
    if re.search(r'(?m)^\s*EXPERIMENT_TOKENS_PER_STAKEHOLDER\s*=',env):
        env=re.sub(r'(?m)^(\s*EXPERIMENT_TOKENS_PER_STAKEHOLDER\s*=).*$','\\g<1>'+str(TOKEN_SETTING),env)
    else:
        env+='\nEXPERIMENT_TOKENS_PER_STAKEHOLDER='+str(TOKEN_SETTING)+'\n'
    env_path.write_text(env)
    # Delete records from prior final experiment only. The complete SQLite snapshot above
    # preserves original outputs, errors and attempts for reproducibility.
    with db.connect() as con:
        con.execute('BEGIN IMMEDIATE')
        try:
            con.execute('DELETE FROM attempts WHERE experiment_id IN (SELECT id FROM experiments WHERE scenario_id IN ('+placeholders+'))',FINAL_IDS)
            con.execute('DELETE FROM experiments WHERE scenario_id IN ('+placeholders+')',FINAL_IDS)
            remaining=con.execute('SELECT COUNT(*) FROM experiments WHERE scenario_id IN ('+placeholders+')',FINAL_IDS).fetchone()[0]
            newpilot=con.execute("SELECT COUNT(*) FROM experiments WHERE scenario_id='ENV_MONTREAL_DELEGATIONS'").fetchone()[0]
            if remaining or newpilot!=pilot_count: raise RuntimeError('Post-reset integrity check failed')
            con.commit()
        except Exception:
            con.rollback()
            raise
    note=root/'research_data'/f'TOKEN_BUDGET_RESTART_{stamp}.txt'
    note.write_text('Reason: earlier 1536-token JSON output truncated mid-string twice.\n'
        f'Original experiments retained in complete SQLite snapshot: {dbbackup}\n'
        f'New common budget: {TOKEN_SETTING} tokens/stakeholder; 3072 single-agent total, 3072 multi-agent total.\n'
        'Same model, temperature, top_p, seed and prompts. 45 final-study conditions restarted as a new budget configuration; earlier 3 completed final outputs excluded from new analysis. Pilot untouched.\n'
        'Failures remain recorded as incomplete; batch continues to test remaining combinations and exits nonzero if any remain incomplete.\n')
    print('ARCHIVED OLD FINAL RUN:',dbbackup)
    print('NEW TOKEN ALLOWANCE: 1024 per stakeholder = 3072 total for each condition')
    print('CHANGED: research/experiment.py failure isolation; existing prompts unchanged')
    print('PILOT EXPERIMENTS PRESERVED:',pilot_count)
    print('AUDIT NOTE:',note)
    result=subprocess.run(['sbatch',str(slurm_path)],capture_output=True,text=True)
    print('SBATCH:',(result.stdout+result.stderr).strip())
    if result.returncode: raise RuntimeError('Submission failed; database backup and code changes are already applied. Resolve and resubmit existing .slurm only.')

if __name__=='__main__':
    main()
