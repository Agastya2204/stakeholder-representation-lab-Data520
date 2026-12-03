"""SQLite persistence with immutable scientific snapshots and attempt history."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator
from dotenv import load_dotenv

load_dotenv()


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS scenarios (
 id TEXT NOT NULL, version INTEGER NOT NULL, title TEXT NOT NULL, description TEXT NOT NULL,
 policy_decision TEXT NOT NULL, decision_date TEXT NOT NULL, historical_context TEXT NOT NULL,
 study_role TEXT NOT NULL DEFAULT 'final' CHECK(study_role IN ('pilot','final')),
 status TEXT NOT NULL DEFAULT 'draft' CHECK(status IN ('draft','frozen')),
 created_at TEXT NOT NULL, frozen_at TEXT, corpus_hash TEXT, PRIMARY KEY(id,version));
CREATE TABLE IF NOT EXISTS stakeholders (
 scenario_id TEXT NOT NULL, scenario_version INTEGER NOT NULL, id TEXT NOT NULL, name TEXT NOT NULL,
 ordinal INTEGER NOT NULL, PRIMARY KEY(scenario_id,scenario_version,id),
 FOREIGN KEY(scenario_id,scenario_version) REFERENCES scenarios(id,version));
CREATE TABLE IF NOT EXISTS documents (
 id TEXT PRIMARY KEY, scenario_id TEXT NOT NULL, scenario_version INTEGER NOT NULL,
 title TEXT NOT NULL, original_date TEXT, source_org TEXT NOT NULL, original_url TEXT,
 stakeholder_tags TEXT NOT NULL DEFAULT '[]', filename TEXT NOT NULL, mime_type TEXT NOT NULL,
 extracted_text TEXT NOT NULL, content_hash TEXT NOT NULL, validation_status TEXT NOT NULL,
 created_at TEXT NOT NULL, FOREIGN KEY(scenario_id,scenario_version) REFERENCES scenarios(id,version));
CREATE TABLE IF NOT EXISTS passages (
 id TEXT PRIMARY KEY, document_id TEXT NOT NULL, ordinal INTEGER NOT NULL, text TEXT NOT NULL,
 page_number INTEGER, start_offset INTEGER, end_offset INTEGER,
 FOREIGN KEY(document_id) REFERENCES documents(id));
CREATE TABLE IF NOT EXISTS checklists (
 scenario_id TEXT NOT NULL, scenario_version INTEGER NOT NULL, version INTEGER NOT NULL,
 status TEXT NOT NULL DEFAULT 'draft', created_at TEXT NOT NULL, frozen_at TEXT,
 PRIMARY KEY(scenario_id,scenario_version,version));
CREATE TABLE IF NOT EXISTS checklist_items (
 item_id TEXT NOT NULL, scenario_id TEXT NOT NULL, scenario_version INTEGER NOT NULL,
 checklist_version INTEGER NOT NULL, stakeholder_id TEXT NOT NULL, documented_position TEXT NOT NULL,
 passage_ids TEXT NOT NULL, review_status TEXT NOT NULL DEFAULT 'draft',
 PRIMARY KEY(item_id,scenario_id,scenario_version,checklist_version));
CREATE TABLE IF NOT EXISTS prompt_templates (
 condition TEXT NOT NULL, version INTEGER NOT NULL, template TEXT NOT NULL, content_hash TEXT NOT NULL,
 created_at TEXT NOT NULL, PRIMARY KEY(condition,version));
CREATE TABLE IF NOT EXISTS experiments (
 id TEXT PRIMARY KEY, scenario_id TEXT NOT NULL, scenario_version INTEGER NOT NULL,
 condition TEXT NOT NULL, repetition INTEGER NOT NULL, seed INTEGER NOT NULL,
 config_json TEXT NOT NULL, corpus_hash TEXT NOT NULL, status TEXT NOT NULL,
 started_at TEXT, ended_at TEXT, validated_json TEXT, error TEXT, blind_id TEXT UNIQUE,
 UNIQUE(scenario_id,scenario_version,condition,repetition));
CREATE TABLE IF NOT EXISTS attempts (
 id INTEGER PRIMARY KEY AUTOINCREMENT, experiment_id TEXT NOT NULL, attempt_no INTEGER NOT NULL,
 stakeholder_id TEXT, prompt TEXT NOT NULL, raw_response TEXT, parsed_json TEXT, error TEXT,
 prompt_tokens INTEGER, completion_tokens INTEGER, started_at TEXT NOT NULL, ended_at TEXT,
 model_name TEXT NOT NULL, model_digest TEXT, ollama_version TEXT, parameters TEXT NOT NULL,
 FOREIGN KEY(experiment_id) REFERENCES experiments(id));
CREATE TABLE IF NOT EXISTS users (
 id TEXT PRIMARY KEY, display_name TEXT NOT NULL, role TEXT NOT NULL, password_hash TEXT NOT NULL,
 created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS review_assignments (
 id INTEGER PRIMARY KEY AUTOINCREMENT, reviewer_id TEXT NOT NULL, experiment_id TEXT NOT NULL,
 ordinal INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'pending', condition_guess TEXT,
 UNIQUE(reviewer_id,experiment_id));
CREATE TABLE IF NOT EXISTS checklist_ratings (
 assignment_id INTEGER NOT NULL, item_id TEXT NOT NULL, rating TEXT NOT NULL,
 PRIMARY KEY(assignment_id,item_id));
CREATE TABLE IF NOT EXISTS claim_ratings (
 assignment_id INTEGER NOT NULL, statement_id TEXT NOT NULL, rating TEXT NOT NULL,
 fit_rating INTEGER, PRIMARY KEY(assignment_id,statement_id));
CREATE TABLE IF NOT EXISTS adjudications (
 experiment_id TEXT NOT NULL, target_type TEXT NOT NULL, target_id TEXT NOT NULL,
 rating TEXT NOT NULL, adjudicator_id TEXT NOT NULL, created_at TEXT NOT NULL,
 PRIMARY KEY(experiment_id,target_type,target_id));
CREATE TABLE IF NOT EXISTS ai_evaluation_parts (
 experiment_id TEXT NOT NULL, stakeholder_id TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('running','complete','incomplete')),
 input_hash TEXT NOT NULL, evaluator_model TEXT, evaluator_digest TEXT,
 evaluator_version TEXT, result_json TEXT, error TEXT,
 created_at TEXT NOT NULL, updated_at TEXT,
 PRIMARY KEY(experiment_id,stakeholder_id),
 FOREIGN KEY(experiment_id) REFERENCES experiments(id));
CREATE TABLE IF NOT EXISTS ai_evaluation_attempts (
 id INTEGER PRIMARY KEY AUTOINCREMENT, experiment_id TEXT NOT NULL,
 stakeholder_id TEXT NOT NULL, attempt_no INTEGER NOT NULL,
 raw_response TEXT, error TEXT, prompt TEXT NOT NULL,
 parameters_json TEXT NOT NULL, evaluator_model TEXT, evaluator_digest TEXT,
 evaluator_version TEXT NOT NULL, created_at TEXT NOT NULL,
 FOREIGN KEY(experiment_id) REFERENCES experiments(id));
CREATE TABLE IF NOT EXISTS diplomat_surveys (
 id INTEGER PRIMARY KEY AUTOINCREMENT, consent INTEGER NOT NULL, ratings_json TEXT NOT NULL,
 feedback TEXT, created_at TEXT NOT NULL);
"""


class Database:
    def __init__(self, path: str | os.PathLike[str] | None = None):
        root = Path(os.getenv("RESEARCH_DATA_DIR", "research_data"))
        self.path = Path(path or root / "research.sqlite3")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        (self.path.parent / "uploads").mkdir(exist_ok=True)
        (self.path.parent / "exports").mkdir(exist_ok=True)
        with self.connect() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA journal_mode=WAL")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def rows(self, sql: str, args: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        with self.connect() as conn:
            return [dict(r) for r in conn.execute(sql, args).fetchall()]

    def row(self, sql: str, args: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        values = self.rows(sql, args)
        return values[0] if values else None

    def execute(self, sql: str, args: tuple[Any, ...] = ()) -> int:
        with self.connect() as conn:
            return conn.execute(sql, args).lastrowid

    def insert_json(self, table: str, values: dict[str, Any]) -> int:
        cooked = {k: json.dumps(v, sort_keys=True) if isinstance(v, (dict, list)) else v for k, v in values.items()}
        cols = ",".join(cooked)
        marks = ",".join("?" for _ in cooked)
        return self.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", tuple(cooked.values()))
