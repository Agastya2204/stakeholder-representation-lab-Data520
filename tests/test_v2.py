"""V2 regression tests. These use synthetic judge responses and never claim accuracy."""
import json
import os
import sqlite3
from pathlib import Path

import pytest

from research.ai_evaluation import AIEvaluator, ai_summary, verify_judgment
from research.db import Database
from v2_prepare import prepare


class FakeJudge:
    def preflight(self, config):
        return {"model_digest": "sha256:synthetic", "model": config.model}

    def chat(self, **kwargs):
        prompt = kwargs["user"]
        claims = json.loads(prompt.split("GENERATED STATEMENTS (DO NOT EDIT):\n", 1)[1]
                            .split("\n\nHIDDEN CHECKLIST", 1)[0])
        items = json.loads(prompt.split("HIDDEN CHECKLIST (FOR EVALUATION ONLY):\n", 1)[1]
                           .split("\n\nREQUIRED EXACT", 1)[0])
        data = {"claims": [{"id": x["id"],
                            "rating": "hypothetical" if x["type"] == "hypothetical_action" else "not_established",
                            "evidence_ids": [], "reason": "Synthetic unit test: not evidence verified."} for x in claims],
                "checklist": [{"id": x["id"], "rating": "omitted", "matching_statement_ids": [],
                               "reason": "Synthetic unit test: no historical rating."} for x in items]}
        return {"content": json.dumps(data), "done_reason": "stop", "completion_tokens": 150}


def test_judge_validation_rejects_missing_ids():
    with pytest.raises(ValueError, match="every generated statement"):
        verify_judgment({"claims": [], "checklist": []}, ["one"], {"one": "documented_position"}, [], set())


def test_judge_validation_rejects_hallucinated_sources():
    with pytest.raises(ValueError, match="invented a passage"):
        verify_judgment({"claims": [{"id": "one", "rating": "supported", "evidence_ids": ["invented"], "reason": "a"}],
                         "checklist": []}, ["one"], {"one": "documented_position"}, [], {"real"})


@pytest.fixture
def original_study_db():
    path = os.getenv("DATA520_ORIGINAL_STUDY_DB")
    if not path:
        pytest.skip("set DATA520_ORIGINAL_STUDY_DB to run against the original study database")
    database = Path(path)
    if not database.is_file():
        pytest.fail(f"Original study database not found at {database}")
    return database


def test_v2_clone_preserves_original_database(tmp_path, original_study_db):
    original = original_study_db
    before = original.read_bytes()
    result = prepare(original, tmp_path/'v2')
    assert result['cleared_final_runs'] == 45
    assert result['preserved_pilot_runs'] == 9
    assert original.read_bytes() == before
    new = sqlite3.connect(result['v2_database'])
    assert new.execute('SELECT COUNT(*) FROM experiments').fetchone()[0] == 9
    snap = sqlite3.connect(result['v1_snapshot'])
    assert snap.execute('SELECT COUNT(*) FROM experiments').fetchone()[0] == 54
    with pytest.raises(FileExistsError): prepare(original, tmp_path/'v2')


def test_resumable_evaluation_saves_auditable_parts(tmp_path, original_study_db):
    original = original_study_db
    with sqlite3.connect(original) as src, sqlite3.connect(tmp_path/'judge.sqlite3') as dest:
        src.backup(dest)
    db = Database(tmp_path/'judge.sqlite3')
    e = db.row("SELECT id FROM experiments WHERE scenario_id='ENV_RAMSAR_1971' AND condition='structured' AND status='complete' LIMIT 1")
    assert e
    evaluator = AIEvaluator(db, client=FakeJudge())
    evaluator.evaluate(e['id'])
    evaluator.evaluate(e['id'])
    parts = db.rows('SELECT * FROM ai_evaluation_parts WHERE experiment_id=?',(e['id'],))
    assert len(parts) == 3 and all(p['status'] == 'complete' for p in parts)
    assert len(db.rows('SELECT * FROM ai_evaluation_attempts WHERE experiment_id=?',(e['id'],))) == 3
    summary = ai_summary(db)
    assert summary['total_evaluated_runs'] == 1
    assert summary['conditions']['structured']['fully_supported_claim_rate'] == 0
    assert summary['conditions']['structured']['weighted_checklist_coverage'] == 0


def test_ollama_latest_model_alias(monkeypatch):
    from research.model import OllamaClient, ModelConfig
    class R:
        def __init__(self, value): self.value = value
        def raise_for_status(self): pass
        def json(self): return self.value
    def get(url, **kwargs):
        if url.endswith('/api/version'): return R({'version':'test'})
        return R({'models':[{'name':'rag-qwen3-8b-t4:latest','digest':'modelhash'},
                             {'name':'qwen3:8b','digest':'basehash'}]})
    monkeypatch.setattr('research.model.requests.get', get)
    monkeypatch.setattr('research.model.requests.post', lambda *a,**k:R({'details':{}}))
    data=OllamaClient(base_url='http://127.0.0.1:11500').preflight(ModelConfig(model='rag-qwen3-8b-t4'))
    assert data['model_digest']=='modelhash'
    assert data['base_model_digest']=='basehash'
