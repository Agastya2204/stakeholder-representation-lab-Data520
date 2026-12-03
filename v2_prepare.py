"""ONE-TIME preparation of an isolated Experiment v2 database.

Copies an online-consistent snapshot of v1, then deletes only final-study runs
from the v2 copy. Original v1 database is never written to. Idempotence:
refuses to initialize if the v2 database already exists with any experiment data.
"""
import argparse
import sqlite3
from pathlib import Path


def backup(src: Path, dst: Path) -> None:
    with sqlite3.connect(f"file:{src.resolve()}?mode=ro", uri=True) as old:
        with sqlite3.connect(dst) as new:
            old.backup(new)


def prepare(original: Path, dest: Path) -> dict:
    if not original.is_file(): raise FileNotFoundError(f"original research database does not exist: {original}")
    dest.mkdir(parents=True, exist_ok=True)
    v1 = dest / 'v1_snapshot.sqlite3'
    v1_eval = dest / 'v1_evaluation.sqlite3'
    v2 = dest / 'research.sqlite3'
    if v1.exists() or v1_eval.exists() or v2.exists():
        raise FileExistsError("v2 DB or baseline snapshot already exists: preparation refuses to overwrite existing results")
    backup(original, v1)
    backup(v1, v1_eval)
    backup(v1, v2)
    try:
        with sqlite3.connect(v2) as con:
            con.execute('PRAGMA foreign_keys=ON')
            eids = [row[0] for row in con.execute('''SELECT e.id FROM experiments e
              JOIN scenarios s ON s.id=e.scenario_id AND s.version=e.scenario_version
              WHERE s.study_role='final' ''')]
            for eid in eids:
                aids=[r[0] for r in con.execute('SELECT id FROM review_assignments WHERE experiment_id=?',(eid,))]
                for aid in aids:
                    con.execute('DELETE FROM checklist_ratings WHERE assignment_id=?',(aid,))
                    con.execute('DELETE FROM claim_ratings WHERE assignment_id=?',(aid,))
                con.execute('DELETE FROM review_assignments WHERE experiment_id=?',(eid,))
                con.execute('DELETE FROM adjudications WHERE experiment_id=?',(eid,))
                con.execute('DELETE FROM attempts WHERE experiment_id=?',(eid,))
                # The original schema has no v2 evaluation tables; defensive on re-import.
                tables={r[0] for r in con.execute('SELECT name FROM sqlite_master WHERE type="table"')}
                if 'ai_evaluation_parts' in tables: con.execute('DELETE FROM ai_evaluation_parts WHERE experiment_id=?',(eid,))
                if 'ai_evaluation_attempts' in tables: con.execute('DELETE FROM ai_evaluation_attempts WHERE experiment_id=?',(eid,))
                con.execute('DELETE FROM experiments WHERE id=?',(eid,))
            left=con.execute('''SELECT COUNT(*) FROM experiments e JOIN scenarios s
              ON s.id=e.scenario_id AND s.version=e.scenario_version WHERE s.study_role='final' ''').fetchone()[0]
            assert left == 0
            pilot=con.execute('''SELECT COUNT(*) FROM experiments e JOIN scenarios s
              ON s.id=e.scenario_id AND s.version=e.scenario_version WHERE s.study_role='pilot' ''').fetchone()[0]
        return {'v1_snapshot':str(v1),'v1_evaluation_database':str(v1_eval),'v2_database':str(v2),'cleared_final_runs':len(eids),'preserved_pilot_runs':pilot}
    except Exception:
        v2.unlink(missing_ok=True)
        raise


if __name__ == '__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--original',type=Path,required=True)
    p.add_argument('--dest',type=Path,required=True)
    args=p.parse_args()
    print(prepare(args.original,args.dest))
