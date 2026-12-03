"""Fail-closed adapter between audited evidence and experiment execution."""

import json
import sqlite3
from pathlib import Path

from .db import Database
from .managers import CorpusBuilder, stable_hash
from .evidence_snapshot import audit_snapshot


class SnapshotCorpusBuilder:

    def __init__(self, db_path="research_data/research.sqlite3",
                 audit_path="research_data/historical_availability_audit.csv"):
        self.db_path = Path(db_path)
        self.audit_path = Path(audit_path)

    def build(self, scenario_id, version, manifest_path):
        if version != 1:
            raise ValueError(
                "Prototype snapshots support scenario version 1 only"
            )

        manifest_path = Path(manifest_path)
        manifest = json.loads(
            manifest_path.read_text(encoding="utf-8")
        )

        if manifest.get("scenario_id") != scenario_id:
            raise ValueError("Snapshot scenario mismatch")

        if manifest.get("experimental_use_approved") is not True:
            raise ValueError(
                "BLOCKED: snapshot has not been authorized for experimental use"
            )

        with sqlite3.connect(
            f"file:{self.db_path.resolve()}?mode=ro",
            uri=True
        ) as conn:
            conn.row_factory = sqlite3.Row

            scenario = conn.execute("""
                SELECT status, corpus_hash
                FROM scenarios
                WHERE id=? AND version=?
            """, (scenario_id, version)).fetchone()

            if not scenario:
                raise ValueError("Scenario not found")

            if scenario["status"] != "frozen":
                raise ValueError("BLOCKED: scenario not frozen")

            frozen_checklist = conn.execute("""
                SELECT version
                FROM checklists
                WHERE scenario_id=?
                  AND scenario_version=?
                  AND status='frozen'
                ORDER BY version DESC
                LIMIT 1
            """, (scenario_id, version)).fetchone()

            if not frozen_checklist:
                raise ValueError(
                    "BLOCKED: reference checklist not frozen"
                )

            # A frozen source corpus must still match its original hash.
            full = CorpusBuilder(
                Database(self.db_path)
            ).build(scenario_id, version)

            if full["hash"] != scenario["corpus_hash"]:
                raise ValueError(
                    "BLOCKED: frozen full-corpus hash mismatch"
                )

            # Check historical availability, source approval,
            # passage identities and exact evidence bytes.
            if not audit_snapshot(
                self.db_path,
                manifest_path,
                self.audit_path
            ):
                raise ValueError(
                    "BLOCKED: evidence snapshot audit failed"
                )

            ids = manifest["passage_ids"]
            placeholders = ",".join("?" for _ in ids)

            rows = conn.execute(f"""
                SELECT p.id, p.text, p.page_number,
                       d.title, d.original_date, d.source_org
                FROM passages p
                JOIN documents d ON d.id=p.document_id
                WHERE p.id IN ({placeholders})
            """, ids).fetchall()

            by_id = {row["id"]: dict(row) for row in rows}

            if len(by_id) != len(ids):
                raise ValueError("Snapshot references missing passages")

            passages = [by_id[pid] for pid in ids]

        evidence = manifest_path.with_name(
            "evidence.txt"
        ).read_text(encoding="utf-8")

        return {
            "text": evidence,
            "passages": passages,
            "passage_ids": set(ids),
            "hash": stable_hash(evidence),
            "snapshot_sha256": manifest["evidence_sha256"],
            "full_corpus_hash": full["hash"],
            "retrieval_version": manifest.get(
                "version",
                manifest.get("retrieval_version")
            )
        }
