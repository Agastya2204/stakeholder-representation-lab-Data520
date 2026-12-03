import os
import time
import sqlite3
from research.db import Database
from research.experiment import ExperimentRunner

path = os.environ["PILOT_DB"]
runner = ExperimentRunner(Database(path))

print("=== RAMSAR RECOVERY ===", flush=True)

success = 0

for repetition in (1, 2, 3):
    print(f"START {repetition}/3", flush=True)
    started = time.monotonic()

    result = runner.run(
        "ENV_RAMSAR_1971",
        1,
        "multi_agent",
        repetition,
        max_retries=2
    )

    if result["status"] != "complete":
        raise RuntimeError(str(result))

    success += 1
    print(
        f"COMPLETE {success}/3",
        "seconds:",
        round(time.monotonic() - started, 1),
        flush=True
    )

with sqlite3.connect(path) as db:
    count = db.execute("""
        SELECT COUNT(*) FROM experiments
        WHERE scenario_id='ENV_RAMSAR_1971'
        AND condition='multi_agent'
        AND status='complete'
    """).fetchone()[0]

    integrity = db.execute(
        "PRAGMA integrity_check"
    ).fetchone()[0]

assert count == 3
assert integrity == "ok"

print("RECOVERY SUCCESS: 3/3", flush=True)
print("Recovery database:", path, flush=True)
