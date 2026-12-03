"""Research dashboard API plus the professor's exploratory RAG endpoint."""
from __future__ import annotations
import json, os, secrets, tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from flask import Flask, jsonify, request, send_file, session
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename
from research.db import Database, utcnow
from research.evaluation import AnalysisService, ExportService, ReviewManager
from research.ai_evaluation import AIEvaluator, ai_summary
from research.experiment import ExperimentRunner
from research.managers import ChecklistManager, DocumentManager, ScenarioManager
from research.model import ModelConfig, OllamaClient

app=Flask(__name__,static_folder="public",static_url_path="")
app.secret_key=os.getenv("FLASK_SECRET_KEY") or secrets.token_hex(32)
app.config["MAX_CONTENT_LENGTH"]=int(os.getenv("UPLOAD_MAX_MB","50"))*1024*1024
db=Database(); scenarios=ScenarioManager(db); checklists=ChecklistManager(db)
experiment_pool=ThreadPoolExecutor(max_workers=max(1,int(os.getenv("EXPERIMENT_WORKERS","1"))),thread_name_prefix="experiment")
pending_runs=set(); pending_lock=threading.Lock()
def body(): return request.get_json(silent=True) or {}
def error(exc,code=400): return jsonify({"error":str(exc)}),code

@app.before_request
def access_control():
    if not request.path.startswith("/api/") or request.path in {"/api/status","/api/auth/bootstrap","/api/auth/login","/api/auth/logout","/api/auth/me","/api/diplomat-surveys"}: return None
    if not db.row("SELECT id FROM users LIMIT 1"):
        if request.method in {"GET", "HEAD"}: return None
        return error("create a researcher account before changing research data", 401)
    uid=session.get("user_id"); user=db.row("SELECT id,role FROM users WHERE id=?",(uid,)) if uid else None
    if not user: return error("login required",401)
    if user["role"]=="reviewer":
        allowed=request.path==f"/api/reviews/queue/{user['id']}" or (request.method=="PUT" and request.path.removeprefix("/api/reviews/").isdigit()) or (request.method=="GET" and request.path.startswith("/api/passages/"))
        if not allowed: return error("reviewer accounts cannot access condition-identifying research metadata",403)
    if user["role"]=="adjudicator":
        allowed=request.path.startswith("/api/adjudications") or request.path=="/api/results" or (request.method=="GET" and request.path.startswith("/api/passages/"))
        if not allowed: return error("adjudicator accounts are limited to disagreements, evidence, and results",403)

@app.errorhandler(413)
def too_large(_): return jsonify({"error":"upload exceeds configured size limit"}),413
@app.get("/")
def home(): return app.send_static_file("index.html")
@app.get("/api/status")
def status():
    counts={"scenarios":db.row("SELECT COUNT(DISTINCT id) n FROM scenarios")["n"],
      "documents":db.row("SELECT COUNT(*) n FROM documents")["n"],
      "completed_experiments":db.row("SELECT COUNT(*) n FROM experiments WHERE status='complete'")["n"],
      "ai_evaluated_parts":db.row("SELECT COUNT(*) n FROM ai_evaluation_parts WHERE status='complete'")["n"]}
    try: model=OllamaClient().preflight(ModelConfig())
    except Exception as exc: model={"reachable":False,"error":str(exc),"model":ModelConfig().model}
    return jsonify({"counts":counts,"model":model})
@app.post("/api/auth/bootstrap")
def bootstrap():
    if db.row("SELECT id FROM users LIMIT 1"): return error("users already exist",409)
    p=body(); uid=p.get("id","researcher")
    db.execute("INSERT INTO users VALUES(?,?,?,?,?)",(uid,p.get("display_name",uid),"researcher",generate_password_hash(p["password"]),utcnow()))
    session["user_id"]=uid; return jsonify({"id":uid,"role":"researcher"}),201
@app.post("/api/auth/login")
def login():
    p=body(); user=db.row("SELECT * FROM users WHERE id=?",(p.get("id"),))
    if not user or not check_password_hash(user["password_hash"],p.get("password","")): return error("invalid credentials",401)
    session["user_id"]=user["id"]; return jsonify({"id":user["id"],"role":user["role"]})
@app.get("/api/auth/me")
def me():
    user=db.row("SELECT id,display_name,role FROM users WHERE id=?",(session.get("user_id"),)) if session.get("user_id") else None
    return jsonify(user or {"authenticated":False})
@app.post("/api/auth/logout")
def logout(): session.clear(); return jsonify({"ok":True})
@app.post("/api/users")
def create_user():
    p=body()
    actor=db.row("SELECT role FROM users WHERE id=?",(session.get("user_id"),))
    if actor and actor["role"]!="researcher": return error("researcher role required",403)
    if p.get("role") not in {"researcher","reviewer","adjudicator"}: return error("invalid role")
    try: db.execute("INSERT INTO users VALUES(?,?,?,?,?)",(p["id"],p.get("display_name",p["id"]),p["role"],generate_password_hash(p["password"]),utcnow())); return jsonify({"id":p["id"],"role":p["role"]}),201
    except Exception as exc: return error(exc)
@app.get("/api/scenarios")
def list_scenarios(): return jsonify(db.rows("SELECT * FROM scenarios ORDER BY id,version DESC"))
@app.post("/api/scenarios")
def create_scenario():
    try: return jsonify(scenarios.create(body())),201
    except Exception as exc: return error(exc)
@app.get("/api/scenarios/<sid>/<int:version>")
def get_scenario(sid,version):
    try: return jsonify(scenarios.get(sid,version))
    except Exception as exc: return error(exc,404)
@app.put("/api/scenarios/<sid>")
def update_scenario(sid):
    try: return jsonify(scenarios.update(sid,body()))
    except Exception as exc: return error(exc)
@app.post("/api/scenarios/<sid>/<int:version>/clone")
def clone_scenario(sid,version):
    try: return jsonify(scenarios.clone(sid,version,body()["new_id"])),201
    except Exception as exc: return error(exc)
@app.post("/api/scenarios/<sid>/<int:version>/freeze")
def freeze_scenario(sid,version):
    try: return jsonify(scenarios.freeze(sid,version))
    except Exception as exc: return error(exc)
@app.post("/api/scenarios/<sid>/<int:version>/documents")
def upload_document(sid,version):
    f=request.files.get("file")
    if not f or not secure_filename(f.filename): return error("file is required")
    meta=json.loads(request.form.get("metadata","{}")); suffix=Path(secure_filename(f.filename)).suffix
    tmp=Path(tempfile.gettempdir())/f"rag-upload-{secrets.token_hex(8)}{suffix}"
    try: f.save(tmp); return jsonify(DocumentManager(db).add(sid,version,tmp,meta)),201
    except Exception as exc: return error(exc)
    finally: tmp.unlink(missing_ok=True)
@app.get("/api/documents")
def documents(): return jsonify(db.rows("SELECT id,scenario_id,scenario_version,title,original_date,source_org,original_url,content_hash,validation_status FROM documents ORDER BY id"))
@app.get("/api/documents/<doc_id>/passages")
def passages(doc_id): return jsonify(db.rows("SELECT * FROM passages WHERE document_id=? ORDER BY ordinal",(doc_id,)))
@app.put("/api/documents/<doc_id>")
def update_document(doc_id):
    try: return jsonify(DocumentManager(db).update_metadata(doc_id,body()))
    except KeyError as exc: return error(exc,404)
    except Exception as exc: return error(exc)
@app.get("/api/passages/<path:passage_id>")
def passage(passage_id):
    row=db.row("""SELECT p.*,d.title,d.source_org,d.original_date,d.original_url FROM passages p
      JOIN documents d ON d.id=p.document_id WHERE p.id=?""",(passage_id,))
    return jsonify(row) if row else error("passage not found",404)
@app.post("/api/scenarios/<sid>/<int:sv>/checklists")
def create_checklist(sid,sv):
    try: return jsonify({"version":checklists.create(sid,sv)}),201
    except Exception as exc: return error(exc)
@app.get("/api/scenarios/<sid>/<int:sv>/checklists/<int:cv>")
def get_checklist_metadata(sid,sv,cv):
    """Read-only checklist status for the researcher UI; the database remains authoritative."""
    row=db.row("SELECT scenario_id,scenario_version,version,status,frozen_at FROM checklists WHERE scenario_id=? AND scenario_version=? AND version=?",(sid,sv,cv))
    return jsonify(row) if row else error("checklist not found",404)

@app.post("/api/scenarios/<sid>/<int:sv>/checklists/<int:cv>/items")
def add_checklist_item(sid,sv,cv):
    try: checklists.add_item(sid,sv,cv,body()); return jsonify({"ok":True}),201
    except Exception as exc: return error(exc)
@app.get("/api/scenarios/<sid>/<int:sv>/checklists/<int:cv>/items")
def list_checklist_items(sid,sv,cv): return jsonify(checklists.items(sid,sv,cv))
@app.put("/api/scenarios/<sid>/<int:sv>/checklists/<int:cv>/items/<item_id>")
def update_checklist_item(sid,sv,cv,item_id):
    try: return jsonify(checklists.update_item(sid,sv,cv,item_id,body()))
    except KeyError as exc: return error(exc,404)
    except Exception as exc: return error(exc)
@app.delete("/api/scenarios/<sid>/<int:sv>/checklists/<int:cv>/items/<item_id>")
def delete_checklist_item(sid,sv,cv,item_id):
    try: checklists.delete_item(sid,sv,cv,item_id); return jsonify({"ok":True})
    except Exception as exc: return error(exc)
@app.post("/api/scenarios/<sid>/<int:sv>/checklists/<int:cv>/freeze")
def freeze_checklist(sid,sv,cv):
    try: checklists.freeze(sid,sv,cv); return jsonify({"ok":True})
    except Exception as exc: return error(exc)
@app.post("/api/experiments/preflight")
def preflight():
    p=body()
    try: return jsonify(ExperimentRunner(db).preflight(p["scenario_id"],int(p["version"])))
    except Exception as exc: return error(exc)
@app.post("/api/experiments/run")
def run_experiment():
    p=body()
    try:
        key=(p["scenario_id"],int(p["version"]),p["condition"],int(p["repetition"]))
        ExperimentRunner(db).preflight(key[0],key[1])
        with pending_lock:
            if key in pending_runs: return error("this simulation is already queued or running",409)
            pending_runs.add(key)
        def task():
            try: ExperimentRunner(db).run(*key)
            except Exception: app.logger.exception("background experiment failed: %s",key)
            finally:
                with pending_lock: pending_runs.discard(key)
        experiment_pool.submit(task)
        return jsonify({"status":"queued","scenario_id":key[0],"version":key[1],"condition":key[2],"repetition":key[3]}),202
    except Exception as exc: return error(exc)
@app.get("/api/experiments")
def experiments(): return jsonify(db.rows("SELECT id,blind_id,scenario_id,scenario_version,condition,repetition,seed,status,started_at,ended_at,error,validated_json FROM experiments ORDER BY started_at DESC"))
@app.post("/api/reviews/assign")
def assign_reviews():
    p=body(); ReviewManager(db).assign(p["reviewer_id"],p["experiment_ids"],int(p.get("seed",520))); return jsonify({"ok":True})
@app.get("/api/reviews/queue/<reviewer_id>")
def review_queue(reviewer_id): return jsonify(ReviewManager(db).queue(reviewer_id))
@app.put("/api/reviews/<int:assignment_id>")
def save_review(assignment_id):
    p=body()
    assigned=db.row("SELECT reviewer_id FROM review_assignments WHERE id=?",(assignment_id,))
    user=db.row("SELECT role FROM users WHERE id=?",(session.get("user_id"),)) if session.get("user_id") else None
    if user and user["role"]=="reviewer" and (not assigned or assigned["reviewer_id"]!=session["user_id"]): return error("review belongs to a different reviewer",403)
    try: ReviewManager(db).save(assignment_id,p.get("checklist",{}),p.get("claims",{}),p.get("condition_guess"),p.get("complete",False)); return jsonify({"ok":True})
    except Exception as exc: return error(exc)
@app.post("/api/adjudications")
def adjudicate():
    p=body()
    try:
        allowed={"checklist":{"accurate","inaccurate","omitted"},"claim":{"supported","contradicted","not_specified"},"fit":{"1","2","3","4","5"}}
        target_type=p["target_type"]; rating=str(p["rating"])
        if target_type not in allowed or rating not in allowed[target_type]: raise ValueError("invalid adjudication rating")
        adjudicator=session.get("user_id") or p.get("adjudicator_id")
        if not adjudicator: raise ValueError("adjudicator identity is required")
        db.execute("INSERT OR REPLACE INTO adjudications VALUES(?,?,?,?,?,?)",(p["experiment_id"],target_type,p["target_id"],rating,adjudicator,utcnow()))
        return jsonify({"ok":True}),201
    except Exception as exc: return error(exc)
@app.get("/api/adjudications/disagreements")
def disagreements():
    checklist=db.rows("""SELECT e.id experiment_id,'checklist' target_type,r.item_id target_id,
      GROUP_CONCAT(DISTINCT r.rating) ratings,COUNT(DISTINCT r.rating) variants
      FROM checklist_ratings r JOIN review_assignments a ON a.id=r.assignment_id JOIN experiments e ON e.id=a.experiment_id
      WHERE a.status='complete' GROUP BY e.id,r.item_id HAVING variants>1""")
    claims=db.rows("""SELECT e.id experiment_id,'claim' target_type,r.statement_id target_id,
      GROUP_CONCAT(DISTINCT r.rating) ratings,COUNT(DISTINCT r.rating) variants
      FROM claim_ratings r JOIN review_assignments a ON a.id=r.assignment_id JOIN experiments e ON e.id=a.experiment_id
      WHERE a.status='complete' GROUP BY e.id,r.statement_id HAVING variants>1""")
    fits=db.rows("""SELECT e.id experiment_id,'fit' target_type,r.statement_id target_id,
      GROUP_CONCAT(DISTINCT r.fit_rating) ratings,COUNT(DISTINCT r.fit_rating) variants
      FROM claim_ratings r JOIN review_assignments a ON a.id=r.assignment_id JOIN experiments e ON e.id=a.experiment_id
      WHERE a.status='complete' AND r.fit_rating IS NOT NULL GROUP BY e.id,r.statement_id HAVING variants>1""")
    return jsonify(checklist+claims+fits)
@app.post("/api/diplomat-surveys")
def diplomat_survey():
    p=body()
    if not p.get("consent"): return error("voluntary consent is required")
    ratings=p.get("ratings",{})
    if not ratings or any(not isinstance(x,(int,float)) or x<1 or x>5 for x in ratings.values()): return error("survey ratings must be between 1 and 5")
    db.insert_json("diplomat_surveys",{"consent":1,"ratings_json":ratings,"feedback":p.get("feedback"),"created_at":utcnow()})
    return jsonify({"ok":True}),201
@app.get("/api/v1/ai-results")
def v1_ai_results():
    source = db.path.parent / "v1_evaluation.sqlite3"
    if not source.exists(): return jsonify({"available": False})
    # This copy is deliberately separate from the read-only v1_snapshot baseline.
    from research.db import Database as DB
    return jsonify({"available": True, "summary": ai_summary(DB(source))})

@app.get("/api/v1/baseline")
def v1_baseline():
    import sqlite3
    source = db.path.parent / "v1_snapshot.sqlite3"
    if not source.exists(): return jsonify({"available": False})
    # SQLite read-only URI: v1 cannot be modified by the v2 web app.
    with sqlite3.connect("file:" + str(source.resolve()) + "?mode=ro", uri=True) as conn:
        rows = conn.execute("""SELECT e.condition,e.status,COUNT(*) FROM experiments e
          JOIN scenarios s ON s.id=e.scenario_id AND s.version=e.scenario_version
          WHERE s.study_role='final' GROUP BY e.condition,e.status""").fetchall()
    return jsonify({"available": True, "study": "v1 preserved baseline",
      "counts": [{"condition": a, "status": b, "n": n} for a,b,n in rows]})

@app.get("/api/ai-evaluations")
def ai_evaluations():
    return jsonify(ai_summary(db))

@app.get("/api/ai-evaluations/<experiment_id>")
def ai_evaluation_detail(experiment_id):
    run = db.row("SELECT id,scenario_id,condition,repetition,status FROM experiments WHERE id=?", (experiment_id,))
    if not run: return error("experiment not found", 404)
    parts = db.rows("SELECT stakeholder_id,status,error,result_json,evaluator_model,evaluator_digest,evaluator_version FROM ai_evaluation_parts WHERE experiment_id=? ORDER BY stakeholder_id", (experiment_id,))
    for part in parts:
        part["ratings"] = json.loads(part.pop("result_json")) if part.get("result_json") else None
    return jsonify({"experiment": run, "parts": parts,
      "warning": "AI-assisted, not independent human historical verification"})

@app.post("/api/ai-evaluations/run")
def run_ai_evaluation():
    experiment_id = str(body().get("experiment_id", "")).strip()
    if not experiment_id: return error("experiment_id is required")
    if not db.row("SELECT id FROM experiments WHERE id=? AND status='complete'", (experiment_id,)):
        return error("experiment not found or not complete", 404)
    key = "ai-eval:" + experiment_id
    with pending_lock:
        if key in pending_runs: return jsonify({"status": "already_running", "experiment_id": experiment_id}), 202
        pending_runs.add(key)
    def background():
        try: AIEvaluator(db).evaluate(experiment_id)
        except Exception: app.logger.exception("AI evaluation failed for %s", experiment_id)
        finally:
            with pending_lock: pending_runs.discard(key)
    experiment_pool.submit(background)
    return jsonify({"status": "queued", "experiment_id": experiment_id}), 202

@app.get("/api/results")
def results(): return jsonify(AnalysisService(db).summary())
@app.post("/api/exports")
def export(): return send_file(ExportService(db).create(),as_attachment=True)
@app.post("/api/chat")
def chat():
    query=body().get("query","").strip()
    if not query: return error("query is required")
    try:
        from rag import generate_response
        return jsonify(generate_response(query))
    except Exception as exc: app.logger.exception("RAG pipeline failed"); return error(exc,500)
if __name__=="__main__":
    port=int(os.environ.get("PORT",3001)); print(f"Research app running at http://localhost:{port}"); app.run(host=os.getenv("WEB_BIND_HOST","127.0.0.1"),port=port,debug=False)
