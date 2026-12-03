import csv
import json
import sqlite3
from pathlib import Path
from datetime import datetime, timezone
from collections import defaultdict

root = Path("research_data")
database = root / "research.sqlite3"
source = root / "checklist_source_specific_review_v2.csv"

with source.open(encoding="utf-8", newline="") as f:
    rows = list(csv.DictReader(f))

if len(rows) != 37:
    raise RuntimeError("Expected exactly 37 checklist candidates")

grouped = defaultdict(list)
for row in rows:
    grouped[row["scenario_id"]].append(row)

if len(grouped) != 5:
    raise RuntimeError("Expected exactly five scenarios")

db = sqlite3.connect(database)
db.execute("PRAGMA foreign_keys=ON")

try:
    experiments_before = db.execute(
        "SELECT COUNT(*) FROM experiments"
    ).fetchone()[0]

    # Validate all references before writing anything.
    for scenario_id, items in grouped.items():
        scenario = db.execute("""
            SELECT status, decision_date
            FROM scenarios
            WHERE id=? AND version=1
        """, (scenario_id,)).fetchone()

        if not scenario or scenario[0] != "draft":
            raise RuntimeError(
                f"Scenario missing or not draft: {scenario_id}"
            )

        cutoff = scenario[1]

        existing = db.execute("""
            SELECT version, status
            FROM checklists
            WHERE scenario_id=? AND scenario_version=1
        """, (scenario_id,)).fetchall()

        if existing:
            raise RuntimeError(
                f"Checklist already exists for {scenario_id}. "
                "Stopped to avoid modifying existing work."
            )

        stakeholders = {
            r[0] for r in db.execute("""
                SELECT id FROM stakeholders
                WHERE scenario_id=? AND scenario_version=1
            """, (scenario_id,))
        }

        for item in items:
            stakeholder = item["stakeholder_id"]
            passage_id = item["candidate_passage_id"]
            document_id = item["source_document_id"]

            if stakeholder not in stakeholders:
                raise RuntimeError(
                    f"Unknown stakeholder: {stakeholder}"
                )

            if not passage_id or not document_id:
                raise RuntimeError("Missing evidence reference")

            result = db.execute("""
                SELECT d.id, d.scenario_id, d.scenario_version,
                       d.original_date
                FROM passages p
                JOIN documents d ON p.document_id=d.id
                WHERE p.id=?
            """, (passage_id,)).fetchone()

            if not result:
                raise RuntimeError(
                    f"Missing passage: {passage_id}"
                )

            if (result[0] != document_id
                or result[1] != scenario_id
                or result[2] != 1):
                raise RuntimeError(
                    f"Evidence mismatch: {passage_id}"
                )

            if result[3] and result[3] > cutoff:
                raise RuntimeError(
                    f"Post-decision evidence: {passage_id}"
                )

    print("PREFLIGHT PASSED")
    print("Scenarios:", len(grouped))
    print("Candidate items:", len(rows))

    timestamp = datetime.now(timezone.utc)
    backup = root / (
        "research_backup_before_checklists_"
        + timestamp.strftime("%Y%m%dT%H%M%SZ")
        + ".sqlite3"
    )

    with sqlite3.connect(backup) as destination:
        db.backup(destination)

    print("BACKUP:", backup, flush=True)

    db.execute("BEGIN")
    now = timestamp.isoformat()

    total = 0

    for scenario_id, items in sorted(grouped.items()):
        db.execute("""
            INSERT INTO checklists (
                scenario_id, scenario_version, version,
                status, created_at, frozen_at
            ) VALUES (?, 1, 1, 'draft', ?, NULL)
        """, (scenario_id, now))

        for number, item in enumerate(items, 1):
            item_id = f"{scenario_id}:CL1:{number:03d}"

            db.execute("""
                INSERT INTO checklist_items (
                    item_id, scenario_id, scenario_version,
                    checklist_version, stakeholder_id,
                    documented_position, passage_ids,
                    review_status
                ) VALUES (?, ?, 1, 1, ?, ?, ?, ?)
            """, (
                item_id,
                scenario_id,
                item["stakeholder_id"],
                item["claim"],
                json.dumps([item["candidate_passage_id"]]),
                "pending"
            ))

            total += 1

        print(
            "REGISTERED DRAFT:",
            scenario_id,
            "items:", len(items),
            flush=True
        )

    experiments_after = db.execute(
        "SELECT COUNT(*) FROM experiments"
    ).fetchone()[0]

    if experiments_after != experiments_before:
        raise RuntimeError("Experiment count changed")

    if total != 37:
        raise RuntimeError("Unexpected inserted item count")

    db.commit()

    print("\nSUCCESS")
    print("Draft checklists created:", len(grouped))
    print("Pending checklist items:", total)
    print("Experiments preserved:", experiments_after)
    print("No approvals or scenario freezes performed")

except Exception:
    db.rollback()
    raise
finally:
    db.close()
