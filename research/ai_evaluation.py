"""Auditable AI-assisted evidence review; never presented as human gold-standard ratings.

Each stakeholder is evaluated independently against the SAME frozen evidence and
checklist, regardless of the generation condition. Every raw judge output and
failure is saved. Outputs are not revised based on evaluation feedback.
"""
from __future__ import annotations

import hashlib
import json
import os
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from .db import Database, utcnow
from .model import OllamaClient, ModelConfig, ensure_context_fits
from .schemas import SimulationOutput

EVALUATOR_VERSION = "data520-ai-judge-v2.0"
CLAIM_RATINGS = {"supported", "partially_supported", "contradicted", "not_established", "hypothetical"}
COVERAGE_RATINGS = {"covered", "partially_covered", "omitted", "contradicted"}
PROMPT_SYSTEM = """You are an evidence auditor for an historical foreign-policy experiment.
You are grading an already-frozen model output, NOT generating a new simulation.
Use only the provided primary-source excerpts, not outside knowledge. The
reference checklist is hidden from the generation model; its presence here is
solely for after-the-fact evaluation. An exact citation identifier is not proof
that a claim is correct. Distinguish treaty legal requirements from documented
stakeholder beliefs, and distinguish an adopted provision from one in force on
the scenario decision date. Never reward factual errors or unsupported legal
exceptions. For unsupported or ambiguous information, use not_established or
partially_supported, not supported. For hypothetical_action statements, use
hypothetical and never treat them as historically verified facts.
For each checklist item, assess whether the *generated response* covers it,
not merely whether the provided documents contain it. Do not add unmentioned
checklist facts to the generated response. Justify in one short sentence and
name available evidence IDs. Return only valid JSON in the supplied format."""


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def evaluation_schema(claim_ids: list[str], checklist_ids: list[str], passage_ids: list[str]) -> dict[str, Any]:
    """Ollama's supported JSON-schema format; independent Python validation follows."""
    evidence = {"type": "array", "items": {"type": "string", "enum": passage_ids}, "uniqueItems": True}
    return {"type": "object", "additionalProperties": False, "required": ["claims", "checklist"], "properties": {
        "claims": {"type": "array", "minItems": len(claim_ids), "maxItems": len(claim_ids), "items": {
            "type": "object", "additionalProperties": False,
            "required": ["id", "rating", "evidence_ids", "reason"], "properties": {
                "id": {"type": "string", "enum": claim_ids},
                "rating": {"type": "string", "enum": sorted(CLAIM_RATINGS)},
                "evidence_ids": evidence, "reason": {"type": "string"}}}},
        "checklist": {"type": "array", "minItems": len(checklist_ids), "maxItems": len(checklist_ids), "items": {
            "type": "object", "additionalProperties": False,
            "required": ["id", "rating", "matching_statement_ids", "reason"], "properties": {
                "id": {"type": "string", "enum": checklist_ids},
                "rating": {"type": "string", "enum": sorted(COVERAGE_RATINGS)},
                "matching_statement_ids": {"type": "array", "items": {"type": "string", "enum": claim_ids}},
                "reason": {"type": "string"}}}}
    }}


def verify_judgment(data: dict[str, Any], claim_ids: list[str], types: dict[str, str], checklist_ids: list[str], valid_passages: set[str]) -> None:
    if set(data) != {"claims", "checklist"}: raise ValueError("judge output needs exactly claims and checklist")
    claims, checks = data["claims"], data["checklist"]
    if len(claims) != len(claim_ids) or {x["id"] for x in claims} != set(claim_ids):
        raise ValueError("judge must rate every generated statement exactly once")
    if len(checks) != len(checklist_ids) or {x["id"] for x in checks} != set(checklist_ids):
        raise ValueError("judge must rate every checklist item exactly once")
    for x in claims:
        if x["rating"] not in CLAIM_RATINGS: raise ValueError("invalid claim rating")
        if x["rating"] == "hypothetical" and types[x["id"]] != "hypothetical_action":
            raise ValueError("documented position cannot be labeled hypothetical")
        if types[x["id"]] == "hypothetical_action" and x["rating"] != "hypothetical":
            raise ValueError("hypothetical action must be handled separately")
        if not set(x["evidence_ids"]) <= valid_passages: raise ValueError("judge invented a passage ID")
        if not x["reason"].strip(): raise ValueError("missing claim explanation")
    for x in checks:
        if x["rating"] not in COVERAGE_RATINGS: raise ValueError("invalid coverage rating")
        if not set(x["matching_statement_ids"]) <= set(claim_ids): raise ValueError("judge invented a statement ID")
        if x["rating"] == "omitted" and x["matching_statement_ids"]:
            raise ValueError("omitted item must have no matched statements")
        if x["rating"] != "omitted" and not x["matching_statement_ids"]:
            raise ValueError("non-omitted item must cite an actual generated statement")
        if not x["reason"].strip(): raise ValueError("missing coverage explanation")


@dataclass(frozen=True)
class EvaluationConfig:
    max_output_tokens: int = 2500
    max_retries: int = 1
    temperature: float = 0.0


class AIEvaluator:
    def __init__(self, db: Database, client: OllamaClient | None = None, model: ModelConfig | None = None,
                 cfg: EvaluationConfig | None = None):
        self.db = db
        self.client = client or OllamaClient()
        self.model = model or ModelConfig()
        self.cfg = cfg or EvaluationConfig()

    def evaluate(self, experiment_id: str) -> dict[str, Any]:
        exp = self.db.row("SELECT * FROM experiments WHERE id=?", (experiment_id,))
        if not exp or exp["status"] != "complete" or not exp["validated_json"]:
            raise ValueError("only a completed, validated experiment can be evaluated")
        scenario = self.db.row("SELECT * FROM scenarios WHERE id=? AND version=?", (exp["scenario_id"], exp["scenario_version"]))
        if not scenario: raise ValueError("scenario missing")
        config = json.loads(exp["config_json"])
        cv = int(config["checklist_version"])
        checklists = self.db.rows("SELECT * FROM checklist_items WHERE scenario_id=? AND scenario_version=? AND checklist_version=? ORDER BY item_id",
                                  (exp["scenario_id"], exp["scenario_version"], cv))
        if not checklists: raise ValueError("reference checklist missing")
        evidence = self.db.rows("""SELECT p.id,p.text,p.page_number,d.title FROM passages p
                  JOIN documents d ON d.id=p.document_id WHERE d.scenario_id=? AND d.scenario_version=? ORDER BY p.id""",
                  (exp["scenario_id"], exp["scenario_version"]))
        passages = {x["id"]: x for x in evidence}
        snapshot_hash = _digest(json.dumps(checklists, sort_keys=True) + json.dumps(evidence, sort_keys=True)
                                + exp["validated_json"] + PROMPT_SYSTEM
                                + json.dumps(self.cfg.__dict__, sort_keys=True) + EVALUATOR_VERSION)
        output = SimulationOutput.model_validate_json(exp["validated_json"])
        meta = self.client.preflight(self.model)
        # An evaluation that is already complete must not be silently replaced by a changed judge.
        for stakeholder in output.stakeholders:
            sid = stakeholder.stakeholder_id
            existing = self.db.row("SELECT * FROM ai_evaluation_parts WHERE experiment_id=? AND stakeholder_id=?", (experiment_id, sid))
            if existing and existing["status"] == "complete":
                if (existing["input_hash"] != snapshot_hash or existing["evaluator_digest"] != meta.get("model_digest")
                        or existing["evaluator_version"] != EVALUATOR_VERSION):
                    raise ValueError("evaluation evidence or model digest changed; fork a new evaluation database")
                continue
            items = [x for x in checklists if x["stakeholder_id"] == sid]
            claims = [x.model_dump() for x in stakeholder.statements]
            types = {x["id"]: x["type"] for x in claims}
            raw_items = [{"id": x["item_id"], "expected_position": x["documented_position"],
                          "source_passages": json.loads(x["passage_ids"])} for x in items]
            all_relevant = {p for x in claims for p in x["citation_ids"]} | {p for x in raw_items for p in x["source_passages"]}
            # Include only documents cited by the output or checklist; no unrelated source filler.
            source_rows = [passages[p] for p in sorted(all_relevant) if p in passages]
            source_text = "\n\n".join(f"[{x['id']}] {x['title']} (page {x['page_number']})\n{x['text']}" for x in source_rows)
            prompt = (f"SCENARIO: {scenario['id']}\nDECISION DATE: {scenario['decision_date']}\n"
                      f"STAKEHOLDER: {sid}\n\nPRIMARY SOURCE PASSAGES:\n{source_text}\n\n"
                      f"GENERATED STATEMENTS (DO NOT EDIT):\n{json.dumps(claims, ensure_ascii=False)}\n\n"
                      f"HIDDEN CHECKLIST (FOR EVALUATION ONLY):\n{json.dumps(raw_items, ensure_ascii=False)}\n\n"
                      f"REQUIRED EXACT STATEMENT IDS: {json.dumps(list(types))}\n"
                      f"REQUIRED EXACT CHECKLIST IDS: {json.dumps([x['id'] for x in raw_items])}\n"
                      "Return one assessment for each ID. Use the prescribed JSON keys claims and checklist.")
            budget = self.cfg.max_output_tokens
            ensure_context_fits([PROMPT_SYSTEM, prompt], self.model, budget)
            schema = evaluation_schema(list(types), [x["id"] for x in raw_items], [x["id"] for x in source_rows])
            with self.db.connect() as conn:
                conn.execute("""INSERT INTO ai_evaluation_parts (experiment_id,stakeholder_id,status,input_hash,evaluator_digest,created_at)
                  VALUES(?,?,?,?,?,?) ON CONFLICT(experiment_id,stakeholder_id) DO UPDATE SET
                  status='running',error=NULL,input_hash=excluded.input_hash,evaluator_digest=excluded.evaluator_digest""",
                  (experiment_id,sid,"running",snapshot_hash,meta.get("model_digest"),utcnow()))
            last: Exception | None = None
            for attempt in range(1, self.cfg.max_retries + 2):
                response: dict[str, Any] = {}
                raw = ""
                try:
                    # The evaluation is deliberately deterministic and NOT a second human reviewer.
                    response = self.client.chat(config=self.model, system=PROMPT_SYSTEM, user=prompt,
                                                seed=520, max_tokens=budget, response_schema=schema,
                                                temperature=self.cfg.temperature)
                    raw = response.get("content", "")
                    if response.get("done_reason") in {"length", "max_tokens"}:
                        raise ValueError("AI evaluation truncated at output budget")
                    data = json.loads(raw)
                    verify_judgment(data, list(types), types, [x["id"] for x in raw_items], set(passages))
                    self.db.execute("""INSERT INTO ai_evaluation_attempts
                      (experiment_id,stakeholder_id,attempt_no,raw_response,error,prompt,parameters_json,
                       evaluator_model,evaluator_digest,evaluator_version,created_at)
                      VALUES(?,?,?,?,?,?,?,?,?,?,?)""", (experiment_id,sid,attempt,raw,None,prompt,
                       json.dumps({"seed":520,"temperature":self.cfg.temperature,"max_tokens":budget,"schema":schema},sort_keys=True),
                       self.model.model,meta.get("model_digest"),EVALUATOR_VERSION,utcnow()))
                    with self.db.connect() as conn:
                        conn.execute("""UPDATE ai_evaluation_parts SET status='complete',result_json=?,error=NULL,
                          evaluator_model=?,evaluator_digest=?,evaluator_version=?,updated_at=?
                          WHERE experiment_id=? AND stakeholder_id=?""",
                          (json.dumps(data, sort_keys=True), self.model.model, meta.get("model_digest"),
                           EVALUATOR_VERSION, utcnow(), experiment_id, sid))
                    last = None
                    break
                except Exception as exc:
                    last = exc
                    self.db.execute("""INSERT INTO ai_evaluation_attempts
                      (experiment_id,stakeholder_id,attempt_no,raw_response,error,prompt,parameters_json,
                       evaluator_model,evaluator_digest,evaluator_version,created_at)
                      VALUES(?,?,?,?,?,?,?,?,?,?,?)""", (experiment_id,sid,attempt,raw,str(exc),prompt,
                       json.dumps({"seed":520,"temperature":self.cfg.temperature,"max_tokens":budget,"schema":schema},sort_keys=True),
                       self.model.model,meta.get("model_digest"),EVALUATOR_VERSION,utcnow()))
            if last is not None:
                self.db.execute("UPDATE ai_evaluation_parts SET status='incomplete',error=?,updated_at=? WHERE experiment_id=? AND stakeholder_id=?",
                                (str(last),utcnow(),experiment_id,sid))
                raise RuntimeError(f"AI evaluation incomplete for {exp['scenario_id']} {sid}: {last}")
        return {"experiment_id": experiment_id, "parts": self.db.rows("SELECT stakeholder_id,status,error FROM ai_evaluation_parts WHERE experiment_id=? ORDER BY stakeholder_id", (experiment_id,))}

    def evaluate_all(self, include_pilot: bool = False) -> dict[str, int]:
        rows = self.db.rows("""SELECT e.id FROM experiments e JOIN scenarios s
          ON s.id=e.scenario_id AND s.version=e.scenario_version
          WHERE e.status='complete' AND (? OR s.study_role='final') ORDER BY e.scenario_id,e.condition,e.repetition""",
          (int(include_pilot),))
        completed = failed = 0
        for row in rows:
            try:
                self.evaluate(row["id"]); completed += 1
                print(f"AI EVAL COMPLETE {row['id']} ({completed}/{len(rows)})", flush=True)
            except Exception as exc:
                failed += 1
                print(f"AI EVAL INCOMPLETE {row['id']}: {exc}", flush=True)
        return {"completed_or_resumed": completed, "incomplete": failed, "total_runs": len(rows)}


def ai_summary(db: Database) -> dict[str, Any]:
    experiments = db.rows("""SELECT e.id,e.scenario_id,e.condition,e.repetition,e.status,s.study_role
      FROM experiments e JOIN scenarios s ON s.id=e.scenario_id AND s.version=e.scenario_version
      WHERE s.study_role='final'""")
    grouped = defaultdict(lambda: {"attempted": 0, "valid": 0, "evaluated": 0, "claims": [], "coverage": [], "errors": 0})
    scenario_grouped = defaultdict(lambda: {"attempted": 0, "valid": 0, "evaluated": 0, "coverage": []})
    detail = []
    for exp in experiments:
        d = grouped[exp["condition"]]
        c = scenario_grouped[(exp["scenario_id"], exp["condition"])]
        d["attempted"] += 1; c["attempted"] += 1
        if exp["status"] != "complete":
            d["errors"] += 1
            continue
        d["valid"] += 1; c["valid"] += 1
        parts = db.rows("SELECT stakeholder_id,status,result_json,error FROM ai_evaluation_parts WHERE experiment_id=?", (exp["id"],))
        if not parts or any(p["status"] != "complete" for p in parts): continue
        count_stakeholders = db.row("SELECT COUNT(*) n FROM stakeholders WHERE scenario_id=? AND scenario_version=(SELECT scenario_version FROM experiments WHERE id=?)",
                                    (exp["scenario_id"], exp["id"]))["n"]
        if len(parts) != count_stakeholders: continue
        claim_ratings, checklist_ratings = [], []
        for part in parts:
            data = json.loads(part["result_json"])
            claim_ratings += [x["rating"] for x in data["claims"] if x["rating"] != "hypothetical"]
            checklist_ratings += [x["rating"] for x in data["checklist"]]
        d["claims"].extend(claim_ratings); d["coverage"].extend(checklist_ratings); d["evaluated"] += 1
        c["coverage"].extend(checklist_ratings); c["evaluated"] += 1
        detail.append({"scenario_id": exp["scenario_id"], "condition": exp["condition"],
                       "repetition": exp["repetition"], "claims": len(claim_ratings), "checklist_items": len(checklist_ratings),
                       "support_rate": (claim_ratings.count("supported") / len(claim_ratings)) if claim_ratings else None,
                       "weighted_coverage": ((checklist_ratings.count("covered") + 0.5 * checklist_ratings.count("partially_covered")) / len(checklist_ratings)) if checklist_ratings else None})
    results = {}
    for condition, v in grouped.items():
        facts = v["claims"]; checks = v["coverage"]
        results[condition] = {"attempted": v["attempted"], "valid": v["valid"], "evaluated": v["evaluated"],
          "generation_success_rate": v["valid"] / v["attempted"] if v["attempted"] else None,
          "fully_supported_claim_rate": facts.count("supported") / len(facts) if facts else None,
          "weighted_claim_support_rate": (facts.count("supported") + 0.5*facts.count("partially_supported")) / len(facts) if facts else None,
          "weighted_checklist_coverage": (checks.count("covered") + 0.5*checks.count("partially_covered"))/len(checks) if checks else None,
          "reliability_adjusted_coverage": ((checks.count("covered") + 0.5*checks.count("partially_covered"))/(v["attempted"]*6)
              if v["attempted"] and v["evaluated"] == v["valid"] else None),
          "claims_rated": len(facts), "checklist_items_rated": len(checks),
          "claims_by_rating": {x: facts.count(x) for x in sorted(CLAIM_RATINGS - {"hypothetical"})},
          "coverage_by_rating": {x: checks.count(x) for x in sorted(COVERAGE_RATINGS)}}
    # Compare methods at the SCENARIO level, not as though 758 statements
    # were independent samples. A cell is comparable only with 3 scored reps.
    cell_runs = defaultdict(list)
    for row in detail:
        cell_runs[(row["scenario_id"],row["condition"])].append(row)
    ready = {(sid, cond): sum(r["weighted_coverage"] for r in rows)/3
             for (sid, cond),rows in cell_runs.items()
             if len(rows)==3 and {r["repetition"] for r in rows}=={1,2,3}
             and all(r["weighted_coverage"] is not None for r in rows)}
    paired=[]
    for baseline in ("unstructured", "structured"):
        differences=[]
        for sid in sorted({k[0] for k in ready}):
            multi=ready.get((sid,"multi_agent")); base=ready.get((sid,baseline))
            if multi is not None and base is not None:
                differences.append({"scenario_id":sid,"difference":multi-base})
        paired.append({"comparison":f"multi_agent minus {baseline}",
                       "n_independent_scenarios":len(differences),
                       "mean_difference":sum(d["difference"] for d in differences)/len(differences) if differences else None,
                       "scenario_differences":differences})
    return {"evaluator": "AI-assisted, not independent human verification", "evaluator_version": EVALUATOR_VERSION,
       "conditions": results,
       "by_scenario": [{"scenario_id": sid, "condition": cond, "attempted": v["attempted"], "valid": v["valid"],
          "evaluated": v["evaluated"],
          "weighted_coverage": ((v["coverage"].count("covered") + 0.5*v["coverage"].count("partially_covered")) / len(v["coverage"])) if v["coverage"] else None}
            for (sid, cond), v in sorted(scenario_grouped.items())],
       "evaluated_runs": detail, "total_evaluated_runs": len(detail),
       "paired_scenario_comparisons":paired,
       "warning": "AI judge may share the generator's biases. Do not present these ratings as independent historical ground truth, inter-rater reliability, or causal proof."}
