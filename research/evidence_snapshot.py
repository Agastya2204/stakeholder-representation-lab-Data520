"""Validation gate for reproducible historical evidence snapshots."""

import csv
import hashlib
import json
import sqlite3
from pathlib import Path


def audit_snapshot(db_path, manifest_path, audit_path):
    errors = []
    warnings = []

    manifest_path = Path(manifest_path)
    evidence_path = manifest_path.with_name("evidence.txt")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    evidence = evidence_path.read_text(encoding="utf-8")

    sid = manifest["scenario_id"]
    ids = manifest["passage_ids"]

    digest = hashlib.sha256(evidence.encode("utf-8")).hexdigest()

    if digest != manifest["evidence_sha256"]:
        errors.append("Evidence file SHA256 mismatch")

    if not ids or len(ids) != len(set(ids)):
        errors.append("Empty or duplicate passage IDs")

    with Path(audit_path).open(encoding="utf-8", newline="") as f:
        availability = {
            row["document_id"]: row
            for row in csv.DictReader(f)
        }

    db = sqlite3.connect(db_path)
    db.row_factory = sqlite3.Row

    try:
        scenario = db.execute("""
            SELECT decision_date, status
            FROM scenarios
            WHERE id=? AND version=1
        """, (sid,)).fetchone()

        if scenario is None:
            raise ValueError("Scenario not found")

        cutoff = scenario["decision_date"]

        if scenario["status"] != "frozen":
            warnings.append("Scenario is not yet frozen")

        rows = db.execute("""
            SELECT p.id, p.ordinal, p.text, p.page_number,
                   d.id AS document_id,
                   d.title, d.source_org, d.original_date,
                   d.validation_status, d.content_hash
            FROM passages p
            JOIN documents d ON d.id=p.document_id
            WHERE d.scenario_id=?
              AND d.scenario_version=1
        """, (sid,)).fetchall()

        by_id = {row["id"]: row for row in rows}
        selected = []
        used_documents = set()

        for pid in ids:
            row = by_id.get(pid)

            if row is None:
                errors.append(f"Unknown passage: {pid}")
                continue

            selected.append(row)
            used_documents.add(row["document_id"])

        for doc_id in sorted(used_documents):
            rows_for_doc = [
                row for row in selected
                if row["document_id"] == doc_id
            ]

            doc = rows_for_doc[0]

            if doc["validation_status"] != "approved":
                errors.append(f"{doc_id}: document not approved")

            if not doc["original_date"] or doc["original_date"] > cutoff:
                errors.append(f"{doc_id}: invalid original date")

            record = availability.get(doc_id)

            if not record:
                errors.append(f"{doc_id}: missing availability audit")
                continue

            if record.get("availability_status") != (
                "VERIFIED_PUBLIC_BEFORE_CUTOFF"
            ):
                errors.append(f"{doc_id}: availability unverified")

            public_date = record.get("verified_public_date", "")

            if not public_date or public_date > cutoff:
                errors.append(f"{doc_id}: invalid public availability date")

        reconstructed = "\n\n".join(
            f"[{row['id']}] {row['title']} | "
            f"{row['source_org']} | {row['original_date']} "
            f"| page {row['page_number']}\n{row['text']}"
            for row in sorted(
                selected,
                key=lambda x: (x["document_id"], x["ordinal"])
            )
        )

        if reconstructed != evidence:
            errors.append(
                "Snapshot differs from current database passages"
            )

        if len(selected) != len(ids):
            errors.append("Some selected passages are missing")

        if manifest.get("experimental_use_approved") is not True:
            errors.append(
                "Snapshot is not authorized for experimental use"
            )

        print("=== DATA 520 EVIDENCE SNAPSHOT AUDIT ===")
        print("Scenario:", sid)
        print("Decision cutoff:", cutoff)
        print("Selected passage IDs:", len(ids))
        print("Resolved passages:", len(selected))
        print("Source documents:", sorted(used_documents))
        print("SHA256 valid:", digest == manifest["evidence_sha256"])

        print("\n=== ERRORS / APPROVAL BLOCKERS ===")
        for error in errors:
            print("-", error)

        if not errors:
            print("None")

        print("\n=== WARNINGS ===")
        for warning in warnings:
            print("-", warning)

        if not warnings:
            print("None")

        print("\n=== VERDICT ===")
        if errors:
            print("BLOCKED: snapshot must not enter experiments")
        else:
            print("SOURCE GATE PASSED")
            print("Further methodology and runner checks required")

        print("\nRead-only database audit complete")

        return not errors

    finally:
        db.close()


if __name__ == "__main__":
    audit_snapshot(
        "research_data/research.sqlite3",
        "research_data/silala_retrieval_v2/manifest.json",
        "research_data/historical_availability_audit.csv"
    )
