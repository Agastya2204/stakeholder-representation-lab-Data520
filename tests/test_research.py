import json
import threading
from pathlib import Path

import pytest
from werkzeug.security import generate_password_hash

from research.db import Database
from research.evaluation import AnalysisService, ExportService, ReviewManager
from research.experiment import ExperimentRunner
from research.managers import ChecklistManager, DocumentManager, ScenarioManager
from research.model import ModelConfig, ensure_context_fits
from research.schemas import SimulationOutput


class FakeOllama:
    def __init__(self): self.calls=[]
    def preflight(self,config): return {"reachable":True,"ollama_version":"test","model":config.model,"model_digest":"sha256:test","base_model":"qwen3:8b","base_model_digest":"sha256:base"}
    def chat(self,*,config,system,user,seed,max_tokens):
        self.calls.append({"system":system,"user":user,"seed":seed,"max_tokens":max_tokens,"model":config.model})
        if "ASSIGNED STAKEHOLDER:" in user:
            ids=[user.split("ASSIGNED STAKEHOLDER: ",1)[1].splitlines()[0]]
        else:
            ids=json.loads(user.split("STAKEHOLDER ORDER: ",1)[1].splitlines()[0])
        value={"scenario_id":"SC001","stakeholders":[{"stakeholder_id":x,"statements":[{"id":f"S_{x}","type":"documented_position","text":f"Position for {x}","citation_ids":["DOC_001:P001"]},{"id":f"H_{x}","type":"hypothetical_action","text":"Possible action","citation_ids":["DOC_001:P001"]}]} for x in ids]}
        return {"content":json.dumps(value),"prompt_tokens":100,"completion_tokens":50}


@pytest.fixture
def prepared(tmp_path):
    db=Database(tmp_path/"research.sqlite3")
    sm=ScenarioManager(db)
    sm.create({"id":"SC001","title":"Test","description":"Scenario","policy_decision":"Decision",
      "decision_date":"1960-01-02","historical_context":"Context","stakeholders":[{"id":"USA","name":"United States"},{"id":"FRA","name":"France"}]})
    source=tmp_path/"source.txt"; source.write_text("The United States supported the proposal. France raised concerns.")
    DocumentManager(db).add("SC001",1,source,{"id":"DOC_001","title":"Memo","original_date":"1960-01-01","source_org":"Archive","validation_status":"approved","authorization_confirmed":True})
    sm.freeze("SC001",1)
    cm=ChecklistManager(db); cv=cm.create("SC001",1)
    cm.add_item("SC001",1,cv,{"item_id":"CHK_BASE","stakeholder_id":"USA","documented_position":"Documented position","passage_ids":["DOC_001:P001"],"review_status":"approved"}); cm.freeze("SC001",1,cv)
    return db


def test_freeze_and_cutoff(tmp_path):
    db=Database(tmp_path/"db.sqlite3"); sm=ScenarioManager(db)
    sm.create({"id":"SC001","title":"T","policy_decision":"D","decision_date":"1960-01-01","stakeholders":[{"id":"A"}]})
    p=tmp_path/"x.txt"; p.write_text("Evidence")
    DocumentManager(db).add("SC001",1,p,{"id":"DOC_001","title":"X","original_date":"1960-01-02","source_org":"A","validation_status":"approved","authorization_confirmed":True})
    with pytest.raises(ValueError,match="after the decision cutoff"): sm.freeze("SC001",1)


def test_frozen_edit_creates_version(prepared):
    changed=ScenarioManager(prepared).update("SC001",{"title":"Revision"})
    assert changed["version"]==2 and changed["status"]=="draft"
    assert ScenarioManager(prepared).get("SC001",1)["title"]=="Test"
    assert prepared.row("SELECT id FROM documents WHERE scenario_id='SC001' AND scenario_version=2")["id"]=="DOC_001_V2"


def test_scenario_clone_copies_evidence_with_new_ids(prepared):
    clone=ScenarioManager(prepared).clone("SC001",1,"SC_COPY")
    assert clone["status"]=="draft" and clone["study_role"]=="pilot"
    docs=prepared.rows("SELECT id FROM documents WHERE scenario_id='SC_COPY'")
    passages=prepared.rows("SELECT id FROM passages WHERE document_id=?",(docs[0]["id"],))
    assert docs[0]["id"]=="SC_COPY_DOC_001" and passages[0]["id"]=="SC_COPY_DOC_001:P001"


def test_document_metadata_edit_only_while_draft(tmp_path):
    db=Database(tmp_path/"db.sqlite3"); sm=ScenarioManager(db)
    sm.create({"id":"S","title":"T","policy_decision":"D","decision_date":"2000-01-02","stakeholders":[{"id":"A"}]})
    p=tmp_path/"x.md"; p.write_text("Evidence")
    dm=DocumentManager(db); dm.add("S",1,p,{"id":"D","title":"Old","original_date":"2000-01-01","source_org":"Org","validation_status":"pending","authorization_confirmed":True})
    assert dm.update_metadata("D",{"title":"New","validation_status":"approved"})["title"]=="New"
    sm.freeze("S",1)
    with pytest.raises(ValueError,match="frozen document metadata"): dm.update_metadata("D",{"title":"No"})


def test_untrusted_identifiers_and_urls_are_rejected(tmp_path):
    db=Database(tmp_path/"db.sqlite3"); sm=ScenarioManager(db)
    with pytest.raises(ValueError,match="scenario ID"): sm.create({"id":"../escape","title":"T","policy_decision":"D","decision_date":"2000-01-01","stakeholders":[{"id":"A"}]})
    sm.create({"id":"S","title":"T","policy_decision":"D","decision_date":"2000-01-02","stakeholders":[{"id":"A"}]})
    p=tmp_path/"x.txt"; p.write_text("Evidence")
    with pytest.raises(ValueError,match="authorization"): DocumentManager(db).add("S",1,p,{"id":"D","title":"X","original_date":"2000-01-01","source_org":"O"})
    with pytest.raises(ValueError,match="http or https"): DocumentManager(db).add("S",1,p,{"id":"D","title":"X","original_date":"2000-01-01","source_org":"O","original_url":"javascript:alert(1)","authorization_confirmed":True})
    binary=tmp_path/"bad.txt"; binary.write_bytes(b"bad\x00binary")
    with pytest.raises(ValueError,match="binary"): DocumentManager(db).add("S",1,binary,{"id":"D","title":"X","original_date":"2000-01-01","source_org":"O","authorization_confirmed":True})


@pytest.mark.parametrize("condition,calls",[("unstructured",1),("structured",1),("multi_agent",2)])
def test_conditions_call_count_order_and_budget(prepared,condition,calls):
    fake=FakeOllama(); runner=ExperimentRunner(prepared,fake,ModelConfig(tokens_per_stakeholder=512))
    result=runner.run("SC001",1,condition,1)
    assert result["status"]=="complete" and len(fake.calls)==calls
    output=json.loads(result["validated_json"])
    assert [x["stakeholder_id"] for x in output["stakeholders"]]==["USA","FRA"]
    assert sum(x["max_tokens"] for x in fake.calls)==1024
    assert {x["seed"] for x in fake.calls}=={101}
    assert all(x["model"]=="qwen3:8b" for x in fake.calls)
    prompts=[x["user"] for x in fake.calls]
    assert all("[DOC_001:P001]" in x for x in prompts)
    assert all("CHK" not in x for x in prompts)
    if condition=="structured": assert "sequentially" in prompts[0]
    if condition=="multi_agent": assert "ASSIGNED STAKEHOLDER" in prompts[0] and "Position for" not in prompts[1]


def test_invalid_citation_and_context_overflow():
    data={"scenario_id":"X","stakeholders":[{"stakeholder_id":"A","statements":[{"id":"S1","type":"documented_position","text":"x","citation_ids":["bad"]}]}]}
    with pytest.raises(ValueError,match="unknown citation"): SimulationOutput.model_validate(data).validate_experiment(["A"],{"good"})
    with pytest.raises(ValueError,match="no input was truncated"): ensure_context_fits(["x"*1000],ModelConfig(context_window=10),1)


def test_final_matrix_rejects_wrong_count_and_pilots(prepared):
    runner=ExperimentRunner(prepared,FakeOllama())
    with pytest.raises(ValueError,match="exactly five"): runner.run_matrix([("SC001",1)],final=True)


def test_pilot_outputs_are_excluded_from_final_analysis(prepared):
    ExperimentRunner(prepared,FakeOllama()).run("SC001",1,"unstructured",1)
    prepared.execute("UPDATE scenarios SET study_role='pilot' WHERE id='SC001' AND version=1")
    assert AnalysisService(prepared).run_metrics()==[]
    assert len(AnalysisService(prepared,include_pilot=True).run_metrics())==1


def test_checklist_freezing_and_blind_queue(prepared):
    cm=ChecklistManager(prepared); v=cm.create("SC001",1)
    cm.add_item("SC001",1,v,{"item_id":"CHK001","stakeholder_id":"USA","documented_position":"Draft","passage_ids":["DOC_001:P001"],"review_status":"draft"})
    updated=cm.update_item("SC001",1,v,"CHK001",{"documented_position":"Supported","review_status":"approved"})
    assert updated["documented_position"]=="Supported" and cm.items("SC001",1,v)[0]["passage_ids"]==["DOC_001:P001"]
    cm.freeze("SC001",1,v)
    with pytest.raises(ValueError,match="not editable"): cm.delete_item("SC001",1,v,"CHK001")
    fake=FakeOllama(); exp=ExperimentRunner(prepared,fake).run("SC001",1,"unstructured",1)
    prepared.execute("INSERT INTO users VALUES('r1','Reviewer','reviewer','x','now')")
    rm=ReviewManager(prepared); rm.assign("r1",[exp["id"]]); queue=rm.queue("r1")
    assert queue and "condition" not in queue[0] and "blind_id" in queue[0]


def test_review_uses_checklist_frozen_with_the_experiment(prepared):
    exp=ExperimentRunner(prepared,FakeOllama()).run("SC001",1,"unstructured",1)
    cm=ChecklistManager(prepared); newer=cm.create("SC001",1)
    cm.add_item("SC001",1,newer,{"item_id":"CHK_NEW","stakeholder_id":"FRA","documented_position":"Later rubric","passage_ids":["DOC_001:P001"],"review_status":"approved"}); cm.freeze("SC001",1,newer)
    prepared.execute("INSERT INTO users VALUES('r','Reviewer','reviewer','x','now')")
    rm=ReviewManager(prepared); rm.assign("r",[exp["id"]]); items=rm.queue("r")[0]["checklist_items"]
    assert [x["item_id"] for x in items]==["CHK_BASE"]


def test_metric_denominators(prepared):
    fake=FakeOllama(); exp=ExperimentRunner(prepared,fake).run("SC001",1,"unstructured",1)
    prepared.execute("INSERT INTO review_assignments(reviewer_id,experiment_id,ordinal,status) VALUES('r',?,0,'complete')",(exp["id"],))
    aid=prepared.row("SELECT id FROM review_assignments")["id"]
    prepared.execute("INSERT INTO checklist_ratings VALUES(?,?,?)",(aid,"C1","accurate")); prepared.execute("INSERT INTO checklist_ratings VALUES(?,?,?)",(aid,"C2","omitted"))
    prepared.execute("INSERT INTO claim_ratings VALUES(?,?,?,?)",(aid,"S1","contradicted",None)); prepared.execute("INSERT INTO claim_ratings VALUES(?,?,?,?)",(aid,"S2","not_specified",None)); prepared.execute("INSERT INTO claim_ratings VALUES(?,?,?,?)",(aid,"H1","hypothetical",5))
    prepared.execute("INSERT INTO review_assignments(reviewer_id,experiment_id,ordinal,status) VALUES('r2',?,1,'complete')",(exp["id"],))
    aid2=prepared.row("SELECT id FROM review_assignments WHERE reviewer_id='r2'")["id"]
    for item,rating in (("C1","accurate"),("C2","omitted")): prepared.execute("INSERT INTO checklist_ratings VALUES(?,?,?)",(aid2,item,rating))
    prepared.execute("INSERT INTO claim_ratings VALUES(?,?,?,?)",(aid2,"S1","contradicted",None)); prepared.execute("INSERT INTO claim_ratings VALUES(?,?,?,?)",(aid2,"S2","not_specified",None)); prepared.execute("INSERT INTO claim_ratings VALUES(?,?,?,?)",(aid2,"H1","hypothetical",5))
    m=AnalysisService(prepared).run_metrics()[0]
    assert m["coverage"]==.5 and m["contradicted_rate"]==.5 and m["unsupported_rate"]==.5 and m["hypothetical_fit"]==5
    prepared.execute("INSERT INTO adjudications VALUES(?,?,?,?,?,?)",(exp["id"],"checklist","C2","accurate","third","now"))
    prepared.execute("INSERT INTO adjudications VALUES(?,?,?,?,?,?)",(exp["id"],"claim","S1","supported","third","now"))
    prepared.execute("INSERT INTO adjudications VALUES(?,?,?,?,?,?)",(exp["id"],"fit","H1","1","third","now"))
    m=AnalysisService(prepared).run_metrics()[0]
    assert m["coverage"]==1 and m["supported_rate"]==.5 and m["contradicted_rate"]==0 and m["hypothetical_fit"]==1
    assert prepared.row("SELECT rating FROM checklist_ratings WHERE item_id='C2'")["rating"]=="omitted"


def test_invalid_json_is_preserved_as_incomplete(prepared):
    fake=FakeOllama()
    fake.chat=lambda **kwargs: {"content":"not json","prompt_tokens":1,"completion_tokens":2}
    with pytest.raises(RuntimeError,match="failed after"):
        ExperimentRunner(prepared,fake).run("SC001",1,"unstructured",1,max_retries=0)
    exp=prepared.row("SELECT * FROM experiments")
    attempt=prepared.row("SELECT * FROM attempts")
    assert exp["status"]=="incomplete" and attempt["raw_response"]=="not json" and attempt["error"]


def test_truncated_response_is_not_counted_complete(prepared):
    fake=FakeOllama(); original=fake.chat
    def truncated(**kwargs):
        result=original(**kwargs); result["done_reason"]="length"; return result
    fake.chat=truncated
    with pytest.raises(RuntimeError,match="truncated"):
        ExperimentRunner(prepared,fake).run("SC001",1,"unstructured",1,max_retries=0)
    assert prepared.row("SELECT status FROM experiments")["status"]=="incomplete"


def test_completed_run_is_resumed_without_regeneration(prepared):
    fake=FakeOllama(); runner=ExperimentRunner(prepared,fake)
    first=runner.run("SC001",1,"unstructured",1); count=len(fake.calls)
    second=runner.run("SC001",1,"unstructured",1)
    assert first["id"]==second["id"] and len(fake.calls)==count


def test_prompt_changes_create_a_new_auditable_version(prepared,monkeypatch):
    import research.experiment as module
    first=ExperimentRunner(prepared,FakeOllama()).prompt_versions["unstructured"]
    monkeypatch.setattr(module,"UNSTRUCTURED",module.UNSTRUCTURED+" New controlled instruction.")
    second=module.ExperimentRunner(prepared,FakeOllama()).prompt_versions["unstructured"]
    assert second==first+1


def test_export_and_reference_alpha(prepared):
    target=ExportService(prepared).create("test.zip")
    assert target.exists() and target.stat().st_size>0
    # Perfect agreement in a validated nominal toy case.
    assert AnalysisService(prepared).alpha([[1,2,1],[1,2,1]],"nominal")==pytest.approx(1.0)


def test_review_requires_complete_independent_scoring(prepared):
    exp=ExperimentRunner(prepared,FakeOllama()).run("SC001",1,"structured",1)
    prepared.execute("INSERT INTO users VALUES('r1','Reviewer','reviewer','x','now')")
    rm=ReviewManager(prepared); rm.assign("r1",[exp["id"]]); assignment=rm.queue("r1")[0]
    with pytest.raises(ValueError,match="every checklist item"):
        rm.save(assignment["assignment_id"],{}, {},"structured",True)
    claims={}
    for stakeholder in assignment["output"]["stakeholders"]:
        for statement in stakeholder["statements"]:
            claims[statement["id"]]={"rating":"supported"} if statement["type"]=="documented_position" else {"rating":"hypothetical","fit_rating":3}
    rm.save(assignment["assignment_id"],{"CHK_BASE":"accurate"},claims,"structured",True)
    assert prepared.row("SELECT status FROM review_assignments")["status"]=="complete"


def test_reviewer_api_cannot_reveal_conditions(tmp_path,monkeypatch):
    import server
    local=Database(tmp_path/"api.sqlite3")
    local.execute("INSERT INTO users VALUES(?,?,?,?,?)",("reviewer","R","reviewer",generate_password_hash("long-password"),"now"))
    monkeypatch.setattr(server,"db",local)
    monkeypatch.setattr(server,"scenarios",ScenarioManager(local))
    monkeypatch.setattr(server,"checklists",ChecklistManager(local))
    client=server.app.test_client()
    assert client.post("/api/auth/login",json={"id":"reviewer","password":"long-password"}).status_code==200
    assert client.get("/api/experiments").status_code==403
    assert client.get("/api/reviews/queue/reviewer").status_code==200
    assert client.get("/api/reviews/queue/someone-else").status_code==403
    assert client.post("/api/auth/logout").status_code==200
    local.execute("INSERT INTO users VALUES(?,?,?,?,?)",("third","T","adjudicator",generate_password_hash("long-password"),"now"))
    assert client.post("/api/auth/login",json={"id":"third","password":"long-password"}).status_code==200
    assert client.get("/api/experiments").status_code==403
    assert client.get("/api/adjudications/disagreements").status_code==200


def test_experiment_api_queues_background_work(tmp_path,monkeypatch):
    import server
    local=Database(tmp_path/"queue.sqlite3"); monkeypatch.setattr(server,"db",local)
    completed=threading.Event()
    class BackgroundRunner:
        def __init__(self,db): pass
        def preflight(self,sid,version): return {"checks":"passed"}
        def run(self,*key): completed.set()
    monkeypatch.setattr(server,"ExperimentRunner",BackgroundRunner)
    client=server.app.test_client()
    assert client.post("/api/auth/bootstrap",json={"id":"researcher","password":"long-password"}).status_code==201
    response=client.post("/api/experiments/run",json={"scenario_id":"S","version":1,"condition":"structured","repetition":1})
    assert response.status_code==202 and response.get_json()["status"]=="queued"
    assert completed.wait(1)


def test_end_to_end_three_conditions_two_reviewers_and_analysis(prepared):
    runner=ExperimentRunner(prepared,FakeOllama())
    experiments=[runner.run("SC001",1,c,1) for c in ("unstructured","structured","multi_agent")]
    for reviewer in ("r1","r2"):
        prepared.execute("INSERT INTO users VALUES(?,?,?,?,?)",(reviewer,reviewer,"reviewer","x","now"))
        ReviewManager(prepared).assign(reviewer,[x["id"] for x in experiments])
        for assignment in ReviewManager(prepared).queue(reviewer):
            claims={}
            for stakeholder in assignment["output"]["stakeholders"]:
                for statement in stakeholder["statements"]:
                    if statement["type"]=="documented_position": claims[statement["id"]]={"rating":"supported" if reviewer=="r1" else "contradicted"}
                    else: claims[statement["id"]]={"rating":"hypothetical","fit_rating":4 if reviewer=="r1" else 2}
            ReviewManager(prepared).save(assignment["assignment_id"],{"CHK_BASE":"accurate" if reviewer=="r1" else "omitted"},claims,"structured",True)
    summary=AnalysisService(prepared).summary()
    assert len(summary["runs"])==3
    assert all(x["analysis_status"].startswith("pending") and x["coverage"] is None for x in summary["runs"])
    assert summary["inter_rater_reliability"]["checklist_nominal"]["alpha"] is not None
    assert ExportService(prepared).create("complete.zip").exists()


def test_three_repetitions_are_required_and_aggregated(prepared):
    runner=ExperimentRunner(prepared,FakeOllama()); rm=ReviewManager(prepared)
    for reviewer in ("a","b"): prepared.execute("INSERT INTO users VALUES(?,?,?,?,?)",(reviewer,reviewer,"reviewer","x","now"))
    for repetition in (1,2,3):
        exp=runner.run("SC001",1,"unstructured",repetition)
        for reviewer in ("a","b"):
            rm.assign(reviewer,[exp["id"]]); assignment=next(x for x in rm.queue(reviewer) if x["blind_id"]==exp["blind_id"])
            claims={statement["id"]:({"rating":"supported"} if statement["type"]=="documented_position" else {"rating":"hypothetical","fit_rating":4}) for stakeholder in assignment["output"]["stakeholders"] for statement in stakeholder["statements"]}
            rm.save(assignment["assignment_id"],{"CHK_BASE":"accurate"},claims,"unstructured",True)
        if repetition<3: assert AnalysisService(prepared).summary()["scenario_condition"]==[]
    cell=AnalysisService(prepared).summary()["scenario_condition"][0]
    assert cell["mean_coverage"]==1 and cell["run_range"]==0 and cell["runs_ready"]==3
