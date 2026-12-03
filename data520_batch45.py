import os
import sqlite3
import time
from research.db import Database
from research.experiment import ExperimentRunner

SCENARIOS = [
    "ENV_MONTREAL_1987",
    "ENV_BASEL_1989",
    "ENV_ANTARCTIC_1991",
    "ENV_CITES_1973",
    "ENV_RAMSAR_1971",
]

CONDITIONS = [
    "unstructured",
    "structured",
    "multi_agent",
]

path = os.environ["PILOT_DB"]

# Validate every scenario before model inference.
with sqlite3.connect(path) as conn:
    for sid in SCENARIOS:
        row = conn.execute("""
            SELECT s.status, COUNT(c.version)
            FROM scenarios s
            LEFT JOIN checklists c
              ON c.scenario_id=s.id
             AND c.scenario_version=s.version
             AND c.status='frozen'
            WHERE s.id=? AND s.version=1
            GROUP BY s.id
        """, (sid,)).fetchone()

        if not row or row[0] != "frozen" or row[1] < 1:
            raise RuntimeError(
                f"Scenario not eligible: {sid}"
            )

runner = ExperimentRunner(Database(path))
total = 45
completed = 0
failures = []

print("=== DATA 520 45-OUTPUT TEST ===", flush=True)

for sid in SCENARIOS:
    for condition in CONDITIONS:
        for repetition in (1, 2, 3):
            number = completed + len(failures) + 1
            print(
                f"START {number}/45:",
                sid, condition, repetition,
                flush=True
            )

            start = time.monotonic()

            try:
                result = runner.run(
                    sid, 1, condition, repetition,
                    max_retries=2
                )
                if result["status"] != "complete":
                    raise RuntimeError(
                        f"Unexpected status: {result['status']}"
                    )
                completed += 1
                print(
                    f"COMPLETE {completed}/45:",
                    sid, condition, repetition,
                    "seconds:",
                    round(time.monotonic()-start, 1),
                    flush=True
                )
            except Exception as exc:
                failures.append(
                    (sid, condition, repetition, str(exc))
                )
                print(
                    "FAILED:", sid, condition,
                    repetition, str(exc),
                    flush=True
                )

print("=== FINAL SUMMARY ===", flush=True)
print("Completed:", completed, "/45", flush=True)
print("Failed:", len(failures), flush=True)
print("Database:", path, flush=True)

if failures:
    raise SystemExit(1)

print("45-OUTPUT TEST COMPLETE", flush=True)
