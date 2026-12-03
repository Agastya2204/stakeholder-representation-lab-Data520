"""Blinded review assignment, scoring, reliability, and reproducible exports."""

from __future__ import annotations

import csv
import io
import json
import random
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import Any

import krippendorff
import numpy as np

from .db import Database, utcnow


class ReviewManager:
    def __init__(self,db:Database): self.db=db
    def assign(self,reviewer_id:str,experiment_ids:list[str],seed:int=520) -> None:
        reviewer=self.db.row("SELECT role FROM users WHERE id=?",(reviewer_id,))
        if not reviewer or reviewer["role"]!="reviewer": raise ValueError("reviewer account not found")
        for eid in experiment_ids:
            experiment=self.db.row("SELECT status FROM experiments WHERE id=?",(eid,))
            if not experiment or experiment["status"]!="complete": raise ValueError(f"experiment {eid} is not complete")
        ids=list(experiment_ids); random.Random(seed+sum(map(ord,reviewer_id))).shuffle(ids)
        with self.db.connect() as conn:
            for i,eid in enumerate(ids): conn.execute("INSERT OR IGNORE INTO review_assignments(reviewer_id,experiment_id,ordinal) VALUES(?,?,?)",(reviewer_id,eid,i))
    def queue(self,reviewer_id:str) -> list[dict[str,Any]]:
        # Deliberately excludes condition, prompts, calls, and runtime metadata.
        rows=self.db.rows("""SELECT a.id assignment_id,a.ordinal,a.status,e.blind_id,e.scenario_id,e.scenario_version,e.validated_json,e.config_json
          FROM review_assignments a JOIN experiments e ON e.id=a.experiment_id
          WHERE a.reviewer_id=? ORDER BY a.ordinal""",(reviewer_id,))
        for r in rows:
            r["output"]=json.loads(r.pop("validated_json"))
            config=json.loads(r.pop("config_json")); latest={"version":config["checklist_version"]}
            r["checklist_items"]=self.db.rows("""SELECT item_id,stakeholder_id,documented_position,passage_ids FROM checklist_items
              WHERE scenario_id=? AND scenario_version=? AND checklist_version=? ORDER BY stakeholder_id,item_id""",(r["scenario_id"],r["scenario_version"],latest["version"])) if latest else []
        return rows
    def save(self,assignment_id:int,checklist:dict[str,str],claims:dict[str,dict[str,Any]],guess:str|None=None,complete:bool=False) -> None:
        assignment=self.db.row("""SELECT e.scenario_id,e.scenario_version,e.validated_json,e.config_json FROM review_assignments a
          JOIN experiments e ON e.id=a.experiment_id WHERE a.id=?""",(assignment_id,))
        if not assignment: raise ValueError("review assignment not found")
        output=json.loads(assignment["validated_json"])
        statement_types={x["id"]:x["type"] for s in output["stakeholders"] for x in s["statements"]}
        for statement,value in claims.items():
            if statement not in statement_types: raise ValueError("rating references an unknown statement")
            if statement_types[statement]=="hypothetical_action" and (value.get("rating")!="hypothetical" or value.get("fit_rating") not in range(1,6)): raise ValueError("hypothetical actions require a 1-5 fit rating")
            if statement_types[statement]=="documented_position" and value.get("rating") not in {"supported","contradicted","not_specified"}: raise ValueError("documented claims require a factual classification")
        if complete:
            latest={"version":json.loads(assignment["config_json"])["checklist_version"]}
            expected_items={x["item_id"] for x in self.db.rows("SELECT item_id FROM checklist_items WHERE scenario_id=? AND scenario_version=? AND checklist_version=?",(assignment["scenario_id"],assignment["scenario_version"],latest["version"]))} if latest else set()
            if set(checklist)!=expected_items or set(claims)!=set(statement_types): raise ValueError("every checklist item and model statement must be rated before completion")
            if guess not in {"unstructured","structured","multi_agent"}: raise ValueError("a condition guess is required after scoring")
        with self.db.connect() as conn:
            for item,rating in checklist.items():
                if rating not in {"accurate","inaccurate","omitted"}: raise ValueError("invalid checklist rating")
                conn.execute("INSERT OR REPLACE INTO checklist_ratings VALUES(?,?,?)",(assignment_id,item,rating))
            for statement,value in claims.items():
                rating=value["rating"]; fit=value.get("fit_rating")
                if rating not in {"supported","contradicted","not_specified","hypothetical"}: raise ValueError("invalid claim rating")
                if fit is not None and fit not in range(1,6): raise ValueError("fit rating must be 1-5")
                conn.execute("INSERT OR REPLACE INTO claim_ratings VALUES(?,?,?,?)",(assignment_id,statement,rating,fit))
            conn.execute("UPDATE review_assignments SET condition_guess=?,status=? WHERE id=?",(guess,"complete" if complete else "in_progress",assignment_id))


def safe_rate(n:int,d:int) -> float|None: return n/d if d else None


class AnalysisService:
    def __init__(self,db:Database,include_pilot:bool=False): self.db=db; self.include_pilot=include_pilot
    def run_metrics(self) -> list[dict[str,Any]]:
        experiments=self.db.rows("""SELECT e.id,e.scenario_id,e.condition,e.repetition FROM experiments e
          JOIN scenarios s ON s.id=e.scenario_id AND s.version=e.scenario_version
          WHERE e.status='complete' AND (? OR s.study_role='final')""",(int(self.include_pilot),))
        out=[]
        for e in experiments:
            assignments=self.db.rows("SELECT id FROM review_assignments WHERE experiment_id=? AND status='complete'",(e["id"],))
            checklist=[]; claims=[]
            for a in assignments:
                checklist+=self.db.rows("SELECT item_id target,rating FROM checklist_ratings WHERE assignment_id=?",(a["id"],))
                claims+=self.db.rows("SELECT statement_id target,rating,fit_rating FROM claim_ratings WHERE assignment_id=?",(a["id"],))
            adjudicated={(x["target_type"],x["target_id"]):x["rating"] for x in self.db.rows("SELECT target_type,target_id,rating FROM adjudications WHERE experiment_id=?",(e["id"],))}
            checklist,unresolved_checklist=self._resolved(checklist,adjudicated,"checklist","rating")
            factual,unresolved_claims=self._resolved([x for x in claims if x["rating"]!="hypothetical"],adjudicated,"claim","rating")
            hypothetical,unresolved_fits=self._resolved([x for x in claims if x["fit_rating"] is not None],adjudicated,"fit","fit_rating")
            fits=[float(x["fit_rating"]) for x in hypothetical]
            unresolved=unresolved_checklist+unresolved_claims+unresolved_fits; ready=len(assignments)>=2 and unresolved==0
            out.append(e|{"coverage":safe_rate(sum(x["rating"]=="accurate" for x in checklist),len(checklist)) if ready else None,
              "supported_rate":safe_rate(sum(x["rating"]=="supported" for x in factual),len(factual)) if ready else None,
              "contradicted_rate":safe_rate(sum(x["rating"]=="contradicted" for x in factual),len(factual)) if ready else None,
              "unsupported_rate":safe_rate(sum(x["rating"]=="not_specified" for x in factual),len(factual)) if ready else None,
              "hypothetical_fit":float(np.mean(fits)) if ready and fits else None,"reviewers":len(assignments),
              "unresolved_disagreements":unresolved,"analysis_status":"ready" if ready else "pending_two_reviews_or_adjudication"})
        return out

    def _resolved(self,rows,adjudicated,target_type,value_key):
        grouped=defaultdict(list)
        for row in rows: grouped[row["target"]].append(row)
        result=[]; unresolved=0
        for target,values in grouped.items():
            decision=adjudicated.get((target_type,target))
            if decision is not None: result.append({"target":target,value_key:(float(decision) if value_key=="fit_rating" else decision)})
            else:
                unique={x[value_key] for x in values}
                if len(unique)==1: result.append({"target":target,value_key:next(iter(unique))})
                else: unresolved+=1
        return result,unresolved
    def summary(self) -> dict[str,Any]:
        metrics=self.run_metrics(); grouped=defaultdict(list)
        for m in metrics:
            if m["coverage"] is not None: grouped[(m["scenario_id"],m["condition"])].append((m["repetition"],m["coverage"]))
        cells=[]
        for k,values in grouped.items():
            ready=len(values)==3 and {x[0] for x in values}=={1,2,3}; scores=[x[1] for x in values]
            if ready: cells.append({"scenario_id":k[0],"condition":k[1],"mean_coverage":float(np.mean(scores)),
              "run_range":float(max(scores)-min(scores)),"runs_ready":3,"analysis_status":"ready"})
        by_scenario=defaultdict(dict)
        for c in cells:
            if c["mean_coverage"] is not None: by_scenario[c["scenario_id"]][c["condition"]]=c["mean_coverage"]
        comparisons={}
        for baseline in ("unstructured","structured"):
            diffs=[v["multi_agent"]-v[baseline] for v in by_scenario.values() if "multi_agent" in v and baseline in v]
            ci=None
            if len(diffs)>=2:
                rng=np.random.default_rng(520); means=[float(np.mean(rng.choice(diffs,size=len(diffs),replace=True))) for _ in range(5000)]
                ci=[float(np.quantile(means,.025)),float(np.quantile(means,.975))]
            sd=float(np.std(diffs,ddof=1)) if len(diffs)>1 else None
            comparisons[f"multi_agent_minus_{baseline}"]={"scenario_differences":diffs,"mean":float(np.mean(diffs)) if diffs else None,
              "median":float(np.median(diffs)) if diffs else None,"paired_standardized_mean_difference":float(np.mean(diffs)/sd) if sd else None,
              "proportion_scenarios_positive":safe_rate(sum(x>0 for x in diffs),len(diffs)),"bootstrap_95_ci":ci,"n_scenarios":len(diffs)}
        distributions={}
        ready_keys={(x["scenario_id"],x["condition"]) for x in cells}
        for condition in {x["condition"] for x in cells}:
            subset=[m for m in metrics if m["condition"]==condition and (m["scenario_id"],m["condition"]) in ready_keys]
            distributions[condition]={k:float(np.mean([x[k] for x in subset if x[k] is not None])) if any(x[k] is not None for x in subset) else None for k in ("coverage","supported_rate","contradicted_rate","unsupported_rate","hypothetical_fit")}
            ranges=[x["run_range"] for x in cells if x["condition"]==condition and x["run_range"] is not None]
            distributions[condition]["mean_run_range"]=float(np.mean(ranges)) if ranges else None
        stakeholder_rows=self.db.rows("""SELECT e.scenario_id,e.condition,ci.stakeholder_id,r.rating
          FROM checklist_ratings r JOIN review_assignments a ON a.id=r.assignment_id
          JOIN experiments e ON e.id=a.experiment_id
          JOIN scenarios s ON s.id=e.scenario_id AND s.version=e.scenario_version
          JOIN checklist_items ci ON ci.item_id=r.item_id AND ci.scenario_id=e.scenario_id AND ci.scenario_version=e.scenario_version
            AND ci.checklist_version=CAST(json_extract(e.config_json,'$.checklist_version') AS INTEGER)
          WHERE a.status='complete' AND (? OR s.study_role='final')""",(int(self.include_pilot),))
        stakeholder_groups=defaultdict(list)
        for r in stakeholder_rows: stakeholder_groups[(r["scenario_id"],r["condition"],r["stakeholder_id"])].append(r["rating"])
        stakeholder_coverage=[{"scenario_id":k[0],"condition":k[1],"stakeholder_id":k[2],"coverage":safe_rate(sum(x=="accurate" for x in v),len(v)),"ratings":len(v)} for k,v in stakeholder_groups.items()]
        volume=[]
        for d in self.db.rows("""SELECT d.scenario_id,d.stakeholder_tags,d.extracted_text FROM documents d
          JOIN scenarios s ON s.id=d.scenario_id AND s.version=d.scenario_version WHERE (? OR s.study_role='final')""",(int(self.include_pilot),)):
            for stakeholder in json.loads(d["stakeholder_tags"] or "[]"):
                volume.append((d["scenario_id"],stakeholder,len(d["extracted_text"])))
        volume_groups=defaultdict(int)
        for sid,stakeholder,chars in volume: volume_groups[(sid,stakeholder)]+=chars
        documentation_volume=[{"scenario_id":k[0],"stakeholder_id":k[1],"tagged_characters":v} for k,v in volume_groups.items()]
        surveys=self.db.rows("SELECT ratings_json FROM diplomat_surveys WHERE consent=1")
        survey_values=defaultdict(list)
        for survey in surveys:
            for key,value in json.loads(survey["ratings_json"]).items():
                if isinstance(value,(int,float)): survey_values[key].append(value)
        survey_summary={key:{"n":len(values),"mean":float(np.mean(values)),"median":float(np.median(values))} for key,values in survey_values.items()}
        return {"runs":metrics,"scenario_condition":cells,"condition_metrics":distributions,"paired_comparisons":comparisons,
                "stakeholder_coverage":stakeholder_coverage,"documentation_volume":documentation_volume,
                "inter_rater_reliability":self.reliability(),"diplomat_survey":survey_summary,
                "warning":"Inferential results are exploratory; scenarios, not outputs, are the independent units."}
    def alpha(self,values:list[list[Any]],level:str="nominal") -> float:
        return float(krippendorff.alpha(reliability_data=values,level_of_measurement=level))

    def reliability(self) -> dict[str,Any]:
        checklist=self.db.rows("""SELECT e.scenario_id,a.reviewer_id,e.id experiment_id,r.item_id target,r.rating value
          FROM checklist_ratings r JOIN review_assignments a ON a.id=r.assignment_id JOIN experiments e ON e.id=a.experiment_id
          JOIN scenarios s ON s.id=e.scenario_id AND s.version=e.scenario_version WHERE a.status='complete' AND (? OR s.study_role='final')""",(int(self.include_pilot),))
        claims=self.db.rows("""SELECT e.scenario_id,a.reviewer_id,e.id experiment_id,r.statement_id target,r.rating value,r.fit_rating
          FROM claim_ratings r JOIN review_assignments a ON a.id=r.assignment_id JOIN experiments e ON e.id=a.experiment_id
          JOIN scenarios s ON s.id=e.scenario_id AND s.version=e.scenario_version WHERE a.status='complete' AND (? OR s.study_role='final')""",(int(self.include_pilot),))
        specs=[("checklist_nominal",checklist,{"accurate":0,"inaccurate":1,"omitted":2},"nominal"),
               ("claims_nominal",[x for x in claims if x["value"]!="hypothetical"],{"supported":0,"contradicted":1,"not_specified":2},"nominal"),
               ("hypothetical_ordinal",[x|{"value":x["fit_rating"]} for x in claims if x["fit_rating"] is not None],None,"ordinal")]
        result={}
        for name,records,mapping,level in specs:
            try:
                value=self._alpha_records(records,mapping,level)
                scenarios=sorted({x["scenario_id"] for x in records}); boot=[]
                if len(scenarios)>=2:
                    rng=np.random.default_rng(520)
                    for _ in range(1000):
                        sampled=rng.choice(scenarios,size=len(scenarios),replace=True); replica=[]
                        for i,sid in enumerate(sampled):
                            replica += [x|{"experiment_id":f"{i}:{x['experiment_id']}"} for x in records if x["scenario_id"]==sid]
                        try: boot.append(self._alpha_records(replica,mapping,level))
                        except (ValueError,ZeroDivisionError): pass
                result[name]={"alpha":value,"bootstrap_95_ci":[float(np.quantile(boot,.025)),float(np.quantile(boot,.975))] if boot else None,"target":0.8}
            except (ValueError,ZeroDivisionError): result[name]={"alpha":None,"bootstrap_95_ci":None,"target":0.8}
        return result

    def _alpha_records(self,records,mapping,level):
        reviewers=sorted({x["reviewer_id"] for x in records}); targets=sorted({(x["experiment_id"],x["target"]) for x in records})
        if len(reviewers)<2 or not targets: raise ValueError("insufficient independent ratings")
        lookup={(x["reviewer_id"],x["experiment_id"],x["target"]):(mapping[x["value"]] if mapping else x["value"]) for x in records}
        matrix=[[lookup.get((r,*t),np.nan) for t in targets] for r in reviewers]
        return float(krippendorff.alpha(reliability_data=matrix,level_of_measurement=level))


class ExportService:
    def __init__(self,db:Database): self.db=db
    def create(self,name:str="research-export.zip") -> Path:
        target=self.db.path.parent/"exports"/name
        tables=["scenarios","stakeholders","documents","passages","checklists","checklist_items","prompt_templates","experiments","attempts","review_assignments","checklist_ratings","claim_ratings","adjudications","diplomat_surveys","ai_evaluation_parts","ai_evaluation_attempts"]
        with zipfile.ZipFile(target,"w",zipfile.ZIP_DEFLATED) as z:
            manifest={"created_at":utcnow(),"database":self.db.path.name,"tables":{}}
            for table in tables:
                rows=self.db.rows(f"SELECT * FROM {table}"); manifest["tables"][table]=len(rows)
                if rows:
                    buf=io.StringIO(); writer=csv.DictWriter(buf,fieldnames=rows[0].keys()); writer.writeheader(); writer.writerows(rows); z.writestr(f"{table}.csv",buf.getvalue())
            z.writestr("analysis.json",json.dumps(AnalysisService(self.db).summary(),indent=2))
            from .ai_evaluation import ai_summary
            z.writestr("ai_assisted_analysis.json",json.dumps(ai_summary(self.db),indent=2))
            z.writestr("manifest.json",json.dumps(manifest,indent=2))
        return target
