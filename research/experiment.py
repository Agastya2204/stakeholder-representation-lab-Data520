"""Three-condition experiment orchestration and resumable attempt logging."""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from dataclasses import asdict
from typing import Any, Callable

from pydantic import ValidationError

from .db import Database, utcnow
from .managers import CorpusBuilder, ScenarioManager
from .snapshot_corpus import SnapshotCorpusBuilder
from .model import ModelConfig, OllamaClient, ensure_context_fits
from .prompts import BASE_SYSTEM, COMMON_SCHEMA, MULTI, STRUCTURED, UNSTRUCTURED
from .schemas import SimulationOutput

CONDITIONS=("unstructured","structured","multi_agent")
SEEDS=(101,202,303)


def _json(text:str) -> dict[str,Any]:
    try: return json.loads(text)
    except json.JSONDecodeError:
        start=text.find("{"); end=text.rfind("}")
        if start>=0 and end>start: return json.loads(text[start:end+1])
        raise


class ExperimentRunner:
    def __init__(self,db:Database,client:OllamaClient|Any=None,config:ModelConfig|None=None):
        self.db=db; self.client=client or OllamaClient(); self.config=config or ModelConfig()
        self.prompt_versions={}; self.prompt_hashes={}
        for condition,text in zip(CONDITIONS,(UNSTRUCTURED,STRUCTURED,MULTI)):
            complete="\n\n".join((BASE_SYSTEM,COMMON_SCHEMA,text)); digest=hashlib.sha256(complete.encode()).hexdigest()
            latest=self.db.row("SELECT version,content_hash FROM prompt_templates WHERE condition=? ORDER BY version DESC LIMIT 1",(condition,))
            version=1 if not latest else latest["version"] if latest["content_hash"]==digest else latest["version"]+1
            if not latest or latest["content_hash"]!=digest: self.db.execute("INSERT INTO prompt_templates VALUES(?,?,?,?,?)",(condition,version,complete,digest,utcnow()))
            self.prompt_versions[condition]=version; self.prompt_hashes[condition]=digest

    def _experimental_corpus(self, sid: str, version: int) -> dict[str, Any]:
        """
        Use an audited snapshot for foreign-policy scenarios.
        Preserve the legacy corpus path for existing studies.
        """
        if not sid.startswith("FP_"):
            return CorpusBuilder(self.db).build(sid, version)

        manifest = os.getenv("EXPERIMENT_SNAPSHOT_MANIFEST")

        if not manifest:
            raise ValueError(
                "BLOCKED: foreign-policy experiment requires "
                "EXPERIMENT_SNAPSHOT_MANIFEST"
            )

        builder = SnapshotCorpusBuilder(
            db_path=self.db.path,
            audit_path=self.db.path.parent /
                "historical_availability_audit.csv"
        )

        return builder.build(sid, version, manifest)

    def preflight(self,sid:str,version:int) -> dict[str,Any]:
        scenario=ScenarioManager(self.db).get(sid,version)
        if scenario["status"]!="frozen": raise ValueError("scenario and corpus must be frozen")
        corpus=self._experimental_corpus(sid,version)
        full_hash=corpus.get("full_corpus_hash",corpus["hash"])
        if full_hash!=scenario["corpus_hash"]:
            raise ValueError("frozen full-corpus hash mismatch")
        stakeholders=[s["id"] for s in scenario["stakeholders"]]
        if not stakeholders: raise ValueError("stakeholder roster is empty")
        checklist=self.db.row("SELECT version FROM checklists WHERE scenario_id=? AND scenario_version=? AND status='frozen' ORDER BY version DESC LIMIT 1",(sid,version))
        if not checklist: raise ValueError("a source-verified reference checklist must be frozen before simulation")
        checklist_items=self.db.rows("SELECT item_id,stakeholder_id,documented_position,passage_ids FROM checklist_items WHERE scenario_id=? AND scenario_version=? AND checklist_version=? ORDER BY item_id",(sid,version,checklist["version"]))
        checklist_hash=hashlib.sha256(json.dumps(checklist_items,sort_keys=True).encode()).hexdigest()
        info=self.client.preflight(self.config)
        mode=self.client.confirm_thinking_mode(self.config) if hasattr(self.client,"confirm_thinking_mode") else {"requested":self.config.think,"confirmed":True}
        schema_mode=self.client.confirm_json_schema_mode(self.config) if hasattr(self.client,"confirm_json_schema_mode") else {"validated":True,"mode":"mock_or_legacy_client"}
        budget=len(stakeholders)*self.config.tokens_per_stakeholder
        common=self._common(scenario,corpus["text"],stakeholders,corpus["passage_ids"])
        # Inspect the complete exact prompt for each condition, not just the corpus.
        for instruction in (UNSTRUCTURED, STRUCTURED):
            ensure_context_fits([BASE_SYSTEM, common + "\n\nINSTRUCTION:\n" + instruction], self.config, budget)
        for stakeholder in stakeholders:
            ensure_context_fits([BASE_SYSTEM, common + f"\n\nASSIGNED STAKEHOLDER: {stakeholder}\nINSTRUCTION:\n{MULTI}"],
                                self.config, self.config.tokens_per_stakeholder)
        result={"scenario_id":sid,"version":version,"corpus_hash":full_hash,
                 "selected_evidence_hash":corpus["hash"],
                 "snapshot_sha256":corpus.get("snapshot_sha256"),
                 "retrieval_version":corpus.get("retrieval_version"),"checklist_version":checklist["version"],"checklist_hash":checklist_hash,"stakeholder_order":stakeholders,
                "model":info,"thinking_mode":mode,"json_schema_mode":schema_mode,"parameters":asdict(self.config),"single_agent_max_tokens":budget,
                "multi_agent_total_max_tokens":budget,"seeds":list(SEEDS),"prompt_versions":self.prompt_versions,
                "prompt_hashes":self.prompt_hashes,"schema_hash":hashlib.sha256(json.dumps(SimulationOutput.model_json_schema(),sort_keys=True).encode()).hexdigest(),"checks":"passed"}
        for old in self.db.rows("SELECT config_json FROM experiments WHERE scenario_id=? AND scenario_version=?",(sid,version)):
            prior=json.loads(old["config_json"])
            for key in ("corpus_hash","selected_evidence_hash","snapshot_sha256","retrieval_version","checklist_version","checklist_hash","stakeholder_order","parameters","single_agent_max_tokens","multi_agent_total_max_tokens","seeds","prompt_versions","prompt_hashes","schema_hash","json_schema_mode"):
                if prior.get(key)!=result.get(key): raise ValueError(f"fairness configuration differs from an existing run: {key}")
            if prior.get("model",{}).get("model_digest")!=result["model"].get("model_digest"):
                raise ValueError("fairness configuration differs from an existing run: model digest")
            if prior.get("model",{}).get("base_model_digest")!=result["model"].get("base_model_digest"):
                raise ValueError("fairness configuration differs from an existing run: base model digest")
        return result

    def _common(self,s:dict[str,Any],corpus:str,stakeholders:list[str],passage_ids:set[str]) -> str:
        return f"""SCENARIO ID: {s['id']}\nTITLE: {s['title']}\nPOLICY DECISION: {s['policy_decision']}
DECISION DATE: {s['decision_date']}\nDESCRIPTION: {s['description']}\nHISTORICAL CONTEXT: {s['historical_context']}
STAKEHOLDER ORDER: {json.dumps(stakeholders)}\nVALID PASSAGE IDS: {json.dumps(sorted(passage_ids))}
Copy citation IDs exactly from VALID PASSAGE IDS. Never shorten, normalize, or invent an ID.\nCOMMON JSON SCHEMA: {COMMON_SCHEMA}\n<FROZEN_SOURCES>\n{corpus}\n</FROZEN_SOURCES>"""

    def run(self,sid:str,version:int,condition:str,repetition:int,max_retries:int|None=None) -> dict[str,Any]:
        if condition not in CONDITIONS: raise ValueError(f"condition must be one of {CONDITIONS}")
        if repetition not in (1,2,3): raise ValueError("repetition must be 1, 2, or 3")
        if max_retries is None: max_retries=int(__import__("os").getenv("EXPERIMENT_MAX_RETRIES", "2"))
        if not 0 <= max_retries <= 5: raise ValueError("max retries must be 0–5")
        pf=self.preflight(sid,version); scenario=ScenarioManager(self.db).get(sid,version)
        corpus=self._experimental_corpus(sid,version)
        if corpus["hash"] != pf["selected_evidence_hash"]:
            raise ValueError("BLOCKED: selected evidence changed after preflight")
        stakeholders=pf["stakeholder_order"]; seed=SEEDS[repetition-1]
        existing=self.db.row("SELECT * FROM experiments WHERE scenario_id=? AND scenario_version=? AND condition=? AND repetition=?",(sid,version,condition,repetition))
        if existing and existing["status"]=="complete": return existing
        eid=existing["id"] if existing else uuid.uuid4().hex
        if not existing:
            self.db.insert_json("experiments",{"id":eid,"scenario_id":sid,"scenario_version":version,"condition":condition,
              "repetition":repetition,"seed":seed,"config_json":pf,"corpus_hash":pf["corpus_hash"],"status":"running",
              "started_at":utcnow(),"blind_id":uuid.uuid4().hex})
        else: self.db.execute("UPDATE experiments SET status='running',error=NULL,started_at=? WHERE id=?",(utcnow(),eid))
        try:
            if condition=="multi_agent": output=self._multi(eid,scenario,corpus,stakeholders,seed,max_retries)
            else: output=self._single(eid,scenario,corpus,stakeholders,seed,condition,max_retries)
            output.validate_experiment(stakeholders,corpus["passage_ids"],sid)
            value=output.model_dump_json()
            self.db.execute("UPDATE experiments SET status='complete',validated_json=?,ended_at=? WHERE id=?",(value,utcnow(),eid))
        except Exception as exc:
            self.db.execute("UPDATE experiments SET status='incomplete',error=?,ended_at=? WHERE id=?",(str(exc),utcnow(),eid)); raise
        return self.db.row("SELECT * FROM experiments WHERE id=?",(eid,)) or {}

    def _single(self,eid:str,s:dict[str,Any],corpus:dict[str,Any],stakeholders:list[str],seed:int,condition:str,retries:int) -> SimulationOutput:
        instruction=UNSTRUCTURED if condition=="unstructured" else STRUCTURED
        prompt=self._common(s,corpus["text"],stakeholders,corpus["passage_ids"])+"\n\nINSTRUCTION:\n"+instruction
        budget=len(stakeholders)*self.config.tokens_per_stakeholder
        return self._call(eid,None,prompt,seed,budget,retries,stakeholders,corpus["passage_ids"],s["id"])

    def _multi(self,eid:str,s:dict[str,Any],corpus:dict[str,Any],stakeholders:list[str],seed:int,retries:int) -> SimulationOutput:
        combined=[]
        common=self._common(s,corpus["text"],stakeholders,corpus["passage_ids"])
        for stakeholder in stakeholders:
            prompt=common+f"\n\nASSIGNED STAKEHOLDER: {stakeholder}\nINSTRUCTION:\n{MULTI}"
            one=self._call(eid,stakeholder,prompt,seed,self.config.tokens_per_stakeholder,retries,[stakeholder],corpus["passage_ids"],s["id"])
            for index, statement in enumerate(
                one.stakeholders[0].statements, start=1
            ):
                statement.id = f"{stakeholder}_{index:03d}"
            combined.append(one.stakeholders[0])
        return SimulationOutput(scenario_id=s["id"],stakeholders=combined)

    def _call(self,eid:str,stakeholder:str|None,prompt:str,seed:int,budget:int,retries:int,expected:list[str],passage_ids:set[str],scenario_id:str) -> SimulationOutput:
        meta=self.client.preflight(self.config)
        last:Exception|None=None
        response_schema=None
        if isinstance(self.client, OllamaClient):
            response_schema=SimulationOutput.model_json_schema()
            response_schema["properties"]["scenario_id"]["enum"]=[scenario_id]
            response_schema["properties"]["stakeholders"]["minItems"]=len(expected)
            response_schema["properties"]["stakeholders"]["maxItems"]=len(expected)
            response_schema["$defs"]["StakeholderOutput"]["properties"]["stakeholder_id"]["enum"]=expected
            response_schema["$defs"]["StakeholderOutput"]["properties"]["statements"]["maxItems"]=5
            response_schema["$defs"]["Statement"]["properties"]["citation_ids"]["items"]={"type":"string","enum":sorted(passage_ids)}
        for retry in range(retries+1):
            started=utcnow(); raw=""; result={}
            try:
                kwargs={"response_schema":response_schema} if response_schema is not None else {}
                result=self.client.chat(config=self.config,system=BASE_SYSTEM,user=prompt,seed=seed,max_tokens=budget,**kwargs)
                raw=result["content"]
                if result.get("done_reason") in {"length","max_tokens"}: raise RuntimeError("model response reached its output limit and may be truncated")
                parsed=_json(raw)
                validated=SimulationOutput.model_validate(parsed)
                validated.validate_experiment(expected,passage_ids,scenario_id)
                # The Ollama server reports actual prompt tokens after generation.
                # Refuse an output that could not have fit the entire context.
                prompt_tokens=result.get("prompt_tokens")
                if prompt_tokens is not None and prompt_tokens + budget > self.config.context_window:
                    raise RuntimeError("actual prompt tokens plus reserved output exceed configured context; input may have been truncated")
                self._attempt(eid,retry+1,stakeholder,prompt,raw,parsed,None,result,meta,started,seed,budget)
                return validated
            except Exception as exc:
                last=exc; self._attempt(eid,retry+1,stakeholder,prompt,raw,None,str(exc),result,meta,started,seed,budget)
        raise RuntimeError(f"model call failed after {retries+1} attempt(s): {last}")

    def _attempt(self,eid,no,stakeholder,prompt,raw,parsed,error,result,meta,started,seed,budget):
        self.db.insert_json("attempts",{"experiment_id":eid,"attempt_no":no,"stakeholder_id":stakeholder,"prompt":prompt,
          "raw_response":raw,"parsed_json":parsed,"error":error,"prompt_tokens":result.get("prompt_tokens"),
          "completion_tokens":result.get("completion_tokens"),"started_at":started,"ended_at":utcnow(),
          "model_name":self.config.model,"model_digest":meta.get("model_digest"),"ollama_version":meta.get("ollama_version"),
          "parameters":self.config.parameters(seed,budget) | {"think":self.config.think}})

    def run_matrix(self,scenario_ids:list[tuple[str,int]],final:bool=False) -> list[dict[str,Any]]:
        if final:
            if len(scenario_ids)!=5 or len({x[0] for x in scenario_ids})!=5: raise ValueError("the final study requires exactly five distinct scenarios")
            for sid,version in scenario_ids:
                if ScenarioManager(self.db).get(sid,version)["study_role"]!="final": raise ValueError(f"pilot scenario {sid} cannot enter final analysis")
        results=[]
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
        return results
