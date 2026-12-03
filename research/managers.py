"""Scenario, document, checklist, and frozen-corpus management."""

from __future__ import annotations

import hashlib
import json
import mimetypes
import re
import shutil
import uuid
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pypdf
from dateutil.parser import isoparse

from .db import Database, utcnow

ALLOWED = {".pdf", ".txt", ".md"}


def stable_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()

def safe_url(value: str | None) -> str | None:
    if not value: return None
    if urlparse(value).scheme not in {"http","https"}: raise ValueError("original URL must use http or https")
    return value

def safe_id(value:str,label:str="ID") -> str:
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}",value): raise ValueError(f"{label} may contain only letters, numbers, dot, underscore, and hyphen")
    return value


class ScenarioManager:
    def __init__(self, db: Database): self.db = db

    def create(self, payload: dict[str, Any]) -> dict[str, Any]:
        sid = safe_id(payload.get("id") or f"SC_{uuid.uuid4().hex[:8].upper()}","scenario ID")
        stakeholders = payload.pop("stakeholders", [])
        for stakeholder in stakeholders: safe_id(stakeholder["id"],"stakeholder ID")
        with self.db.connect() as conn:
            conn.execute("""INSERT INTO scenarios(id,version,title,description,policy_decision,decision_date,
                historical_context,study_role,status,created_at) VALUES(?,1,?,?,?,?,?,?, 'draft',?)""",
                (sid, payload["title"], payload.get("description", ""), payload["policy_decision"],
                 payload["decision_date"], payload.get("historical_context", ""), payload.get("study_role", "final"), utcnow()))
            for i, s in enumerate(stakeholders):
                conn.execute("INSERT INTO stakeholders VALUES(?,?,?,?,?)", (sid, 1, s["id"], s.get("name", s["id"]), i))
        return self.get(sid, 1)

    def get(self, sid: str, version: int | None = None) -> dict[str, Any]:
        if version is None:
            row = self.db.row("SELECT * FROM scenarios WHERE id=? ORDER BY version DESC LIMIT 1", (sid,))
        else: row = self.db.row("SELECT * FROM scenarios WHERE id=? AND version=?", (sid, version))
        if not row: raise KeyError("scenario not found")
        row["stakeholders"] = self.db.rows("SELECT id,name,ordinal FROM stakeholders WHERE scenario_id=? AND scenario_version=? ORDER BY ordinal", (sid, row["version"]))
        return row

    def update(self, sid: str, payload: dict[str, Any]) -> dict[str, Any]:
        current = self.get(sid)
        if current["status"] == "frozen":
            return self.duplicate(sid, current["version"], payload)
        fields = ["title", "description", "policy_decision", "decision_date", "historical_context", "study_role"]
        with self.db.connect() as conn:
            for name in fields:
                if name in payload: conn.execute(f"UPDATE scenarios SET {name}=? WHERE id=? AND version=?", (payload[name], sid, current["version"]))
            if "stakeholders" in payload:
                conn.execute("DELETE FROM stakeholders WHERE scenario_id=? AND scenario_version=?", (sid,current["version"]))
                for i,s in enumerate(payload["stakeholders"]):
                    safe_id(s["id"],"stakeholder ID")
                    conn.execute("INSERT INTO stakeholders VALUES(?,?,?,?,?)", (sid,current["version"],s["id"],s.get("name",s["id"]),i))
        return self.get(sid, current["version"])

    def duplicate(self, sid: str, version: int, overrides: dict[str, Any] | None = None) -> dict[str, Any]:
        src = self.get(sid, version); overrides = overrides or {}; new_v = self.get(sid)["version"] + 1
        with self.db.connect() as conn:
            conn.execute("""INSERT INTO scenarios(id,version,title,description,policy_decision,decision_date,historical_context,study_role,status,created_at)
                VALUES(?,?,?,?,?,?,?,?, 'draft',?)""", (sid,new_v,overrides.get("title",src["title"]),overrides.get("description",src["description"]),overrides.get("policy_decision",src["policy_decision"]),overrides.get("decision_date",src["decision_date"]),overrides.get("historical_context",src["historical_context"]),overrides.get("study_role",src["study_role"]),utcnow()))
            for i,s in enumerate(overrides.get("stakeholders",src["stakeholders"])): conn.execute("INSERT INTO stakeholders VALUES(?,?,?,?,?)",(sid,new_v,s["id"],s.get("name",s["id"]),i))
        docs=self.db.rows("SELECT * FROM documents WHERE scenario_id=? AND scenario_version=? ORDER BY id",(sid,version))
        with self.db.connect() as conn:
            for d in docs:
                new_doc=f"{d['id']}_V{new_v}"
                conn.execute("""INSERT INTO documents(id,scenario_id,scenario_version,title,original_date,source_org,original_url,
                  stakeholder_tags,filename,mime_type,extracted_text,content_hash,validation_status,created_at)
                  VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",(new_doc,sid,new_v,d["title"],d["original_date"],d["source_org"],d["original_url"],d["stakeholder_tags"],d["filename"],d["mime_type"],d["extracted_text"],d["content_hash"],d["validation_status"],utcnow()))
                for p in self.db.rows("SELECT * FROM passages WHERE document_id=? ORDER BY ordinal",(d["id"],)):
                    conn.execute("INSERT INTO passages VALUES(?,?,?,?,?,?,?)",(f"{new_doc}:P{p['ordinal']:03d}",new_doc,p["ordinal"],p["text"],p["page_number"],p["start_offset"],p["end_offset"]))
        return self.get(sid,new_v)

    def clone(self, sid: str, version: int, new_id: str) -> dict[str, Any]:
        """Create an independent draft scenario with copied evidence and new stable IDs."""
        safe_id(new_id,"scenario ID")
        if self.db.row("SELECT id FROM scenarios WHERE id=?", (new_id,)):
            raise ValueError("target scenario ID already exists")
        src=self.get(sid,version)
        created=self.create({"id":new_id,"title":f"Copy of {src['title']}","description":src["description"],
          "policy_decision":src["policy_decision"],"decision_date":src["decision_date"],
          "historical_context":src["historical_context"],"study_role":"pilot",
          "stakeholders":[{"id":x["id"],"name":x["name"]} for x in src["stakeholders"]]})
        docs=self.db.rows("SELECT * FROM documents WHERE scenario_id=? AND scenario_version=? ORDER BY id",(sid,version))
        with self.db.connect() as conn:
            for d in docs:
                new_doc=f"{new_id}_{d['id']}"
                conn.execute("""INSERT INTO documents(id,scenario_id,scenario_version,title,original_date,source_org,original_url,
                  stakeholder_tags,filename,mime_type,extracted_text,content_hash,validation_status,created_at)
                  VALUES(?,?,1,?,?,?,?,?,?,?,?,?,?,?)""",(new_doc,new_id,d["title"],d["original_date"],d["source_org"],d["original_url"],d["stakeholder_tags"],d["filename"],d["mime_type"],d["extracted_text"],d["content_hash"],d["validation_status"],utcnow()))
                for p in self.db.rows("SELECT * FROM passages WHERE document_id=? ORDER BY ordinal",(d["id"],)):
                    pid=f"{new_doc}:P{p['ordinal']:03d}"
                    conn.execute("INSERT INTO passages VALUES(?,?,?,?,?,?,?)",(pid,new_doc,p["ordinal"],p["text"],p["page_number"],p["start_offset"],p["end_offset"]))
        return created

    def freeze(self, sid: str, version: int) -> dict[str, Any]:
        scenario = self.get(sid, version)
        if not scenario["stakeholders"]: raise ValueError("at least one stakeholder is required")
        docs = self.db.rows("SELECT id,original_date,validation_status,content_hash,stakeholder_tags FROM documents WHERE scenario_id=? AND scenario_version=? ORDER BY id",(sid,version))
        if not docs: raise ValueError("at least one validated document is required")
        cutoff = isoparse(scenario["decision_date"]).date()
        roster={x["id"] for x in scenario["stakeholders"]}
        for d in docs:
            if not d["original_date"]: raise ValueError(f"{d['id']} has an unknown original date and needs manual review")
            if isoparse(d["original_date"]).date() > cutoff: raise ValueError(f"{d['id']} is after the decision cutoff")
            if d["validation_status"] != "approved": raise ValueError(f"{d['id']} is not approved")
            if not set(json.loads(d["stakeholder_tags"] or "[]"))<=roster: raise ValueError(f"{d['id']} contains stakeholder tags outside the current roster")
        corpus = CorpusBuilder(self.db).build(sid,version)
        self.db.execute("UPDATE scenarios SET status='frozen',frozen_at=?,corpus_hash=? WHERE id=? AND version=?",(utcnow(),stable_hash(corpus["text"]),sid,version))
        return self.get(sid,version)


class DocumentManager:
    def __init__(self, db: Database): self.db=db

    def add(self, sid: str, version: int, file_path: str | Path, metadata: dict[str, Any]) -> dict[str, Any]:
        scenario = ScenarioManager(self.db).get(sid,version)
        if scenario["status"] != "draft": raise ValueError("frozen scenarios cannot be modified; create a new version")
        if metadata.get("authorization_confirmed") is not True: raise ValueError("upload authorization must be confirmed; do not upload classified or restricted material")
        tags=set(metadata.get("stakeholder_tags",[])); roster={x["id"] for x in scenario["stakeholders"]}
        if not tags<=roster: raise ValueError("document stakeholder tags must match the scenario roster")
        path=Path(file_path); suffix=path.suffix.lower()
        if suffix not in ALLOWED: raise ValueError("only PDF, TXT, and Markdown files are accepted")
        head=path.read_bytes()[:4096]
        if suffix==".pdf" and not head.startswith(b"%PDF-"): raise ValueError("file extension does not match PDF content")
        if suffix in {".txt",".md"} and b"\x00" in head: raise ValueError("text upload appears to be binary")
        limit=int(__import__('os').getenv("UPLOAD_MAX_MB","50"))*1024*1024
        if path.stat().st_size > limit: raise ValueError("upload exceeds configured size limit")
        if metadata.get("validation_status","pending") not in {"pending","approved","rejected"}: raise ValueError("invalid validation status")
        doc_id=safe_id(metadata.get("id") or f"DOC_{uuid.uuid4().hex[:8].upper()}","document ID")
        if self.db.row("SELECT id FROM documents WHERE id=?",(doc_id,)): raise ValueError("document ID already exists")
        text,pages=self._extract(path)
        if not text.strip(): raise ValueError("document contains no extractable text")
        digest=stable_hash(text)
        target=self.db.path.parent/"uploads"/f"{doc_id}{suffix}"
        staged=target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
        shutil.copyfile(path,staged); staged.replace(target)
        with self.db.connect() as conn:
            conn.execute("""INSERT INTO documents VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
              (doc_id,sid,version,metadata["title"],metadata.get("original_date"),metadata.get("source_org", ""),safe_url(metadata.get("original_url")),json.dumps(metadata.get("stakeholder_tags",[])),target.name,mimetypes.guess_type(path.name)[0] or "application/octet-stream",text,digest,metadata.get("validation_status","pending"),utcnow()))
            ordinal=1
            for page_no,page_text in pages:
                for start in range(0,len(page_text),1200):
                    piece=page_text[start:start+1200].strip()
                    if piece:
                        conn.execute("INSERT INTO passages VALUES(?,?,?,?,?,?,?)",(f"{doc_id}:P{ordinal:03d}",doc_id,ordinal,piece,page_no,start,start+len(piece))); ordinal+=1
        return self.db.row("SELECT * FROM documents WHERE id=?",(doc_id,)) or {}

    def _extract(self,path:Path) -> tuple[str,list[tuple[int|None,str]]]:
        if path.suffix.lower()==".pdf":
            reader=pypdf.PdfReader(path); pages=[(i+1,p.extract_text() or "") for i,p in enumerate(reader.pages)]
        else: pages=[(None,path.read_text(encoding="utf-8",errors="replace"))]
        return "\n\n".join(x[1] for x in pages),pages

    def update_metadata(self,doc_id:str,payload:dict[str,Any]) -> dict[str,Any]:
        doc=self.db.row("SELECT * FROM documents WHERE id=?",(doc_id,))
        if not doc: raise KeyError("document not found")
        scenario=ScenarioManager(self.db).get(doc["scenario_id"],doc["scenario_version"])
        if scenario["status"]!="draft": raise ValueError("frozen document metadata cannot be modified")
        allowed={"title","original_date","source_org","original_url","validation_status","stakeholder_tags"}
        with self.db.connect() as conn:
            for key,value in payload.items():
                if key not in allowed: continue
                if key=="validation_status" and value not in {"pending","approved","rejected"}: raise ValueError("invalid validation status")
                if key=="stakeholder_tags":
                    roster={x["id"] for x in scenario["stakeholders"]}
                    if not set(value)<=roster: raise ValueError("document stakeholder tags must match the scenario roster")
                    value=json.dumps(value)
                if key=="original_url": value=safe_url(value)
                conn.execute(f"UPDATE documents SET {key}=? WHERE id=?",(value,doc_id))
        return self.db.row("SELECT * FROM documents WHERE id=?",(doc_id,)) or {}


class CorpusBuilder:
    def __init__(self,db:Database): self.db=db
    def build(self,sid:str,version:int) -> dict[str,Any]:
        passages=self.db.rows("""SELECT p.id,p.text,p.page_number,d.title,d.original_date,d.source_org
          FROM passages p JOIN documents d ON d.id=p.document_id
          WHERE d.scenario_id=? AND d.scenario_version=? ORDER BY d.id,p.ordinal""",(sid,version))
        text="\n\n".join(f"[{p['id']}] {p['title']} | {p['source_org']} | {p['original_date']}"+(f" | page {p['page_number']}" if p['page_number'] else "")+f"\n{p['text']}" for p in passages)
        return {"text":text,"passages":passages,"passage_ids":{p["id"] for p in passages},"hash":stable_hash(text)}


class ChecklistManager:
    def __init__(self,db:Database): self.db=db
    def create(self,sid:str,sv:int) -> int:
        latest=self.db.row("SELECT MAX(version) v FROM checklists WHERE scenario_id=? AND scenario_version=?",(sid,sv)); v=(latest["v"] or 0)+1
        self.db.execute("INSERT INTO checklists VALUES(?,?,?,'draft',?,NULL)",(sid,sv,v,utcnow())); return v
    def add_item(self,sid:str,sv:int,cv:int,item:dict[str,Any]) -> None:
        safe_id(item["item_id"],"checklist item ID")
        if not item.get("documented_position","").strip(): raise ValueError("documented position is required")
        if not item.get("passage_ids"): raise ValueError("at least one supporting passage is required")
        if item.get("review_status","draft") not in {"draft","approved","rejected"}: raise ValueError("invalid checklist review status")
        cl=self.db.row("SELECT status FROM checklists WHERE scenario_id=? AND scenario_version=? AND version=?",(sid,sv,cv))
        if not cl or cl["status"]!="draft": raise ValueError("checklist is not editable")
        valid={x["id"] for x in self.db.rows("SELECT p.id FROM passages p JOIN documents d ON d.id=p.document_id WHERE d.scenario_id=? AND d.scenario_version=?",(sid,sv))}
        if not set(item["passage_ids"])<=valid: raise ValueError("checklist cites an unknown passage")
        stakeholders={x["id"] for x in self.db.rows("SELECT id FROM stakeholders WHERE scenario_id=? AND scenario_version=?",(sid,sv))}
        if item["stakeholder_id"] not in stakeholders: raise ValueError("checklist stakeholder is not in the frozen roster")
        self.db.execute("INSERT INTO checklist_items VALUES(?,?,?,?,?,?,?,?)",(item["item_id"],sid,sv,cv,item["stakeholder_id"],item["documented_position"],json.dumps(item["passage_ids"]),item.get("review_status","draft")))
    def items(self,sid:str,sv:int,cv:int) -> list[dict[str,Any]]:
        rows=self.db.rows("SELECT * FROM checklist_items WHERE scenario_id=? AND scenario_version=? AND checklist_version=? ORDER BY stakeholder_id,item_id",(sid,sv,cv))
        for row in rows: row["passage_ids"]=json.loads(row["passage_ids"])
        return rows
    def update_item(self,sid:str,sv:int,cv:int,item_id:str,payload:dict[str,Any]) -> dict[str,Any]:
        cl=self.db.row("SELECT status FROM checklists WHERE scenario_id=? AND scenario_version=? AND version=?",(sid,sv,cv))
        if not cl or cl["status"]!="draft": raise ValueError("checklist is not editable")
        current=self.db.row("SELECT * FROM checklist_items WHERE item_id=? AND scenario_id=? AND scenario_version=? AND checklist_version=?",(item_id,sid,sv,cv))
        if not current: raise KeyError("checklist item not found")
        if "passage_ids" in payload:
            valid={x["id"] for x in self.db.rows("SELECT p.id FROM passages p JOIN documents d ON d.id=p.document_id WHERE d.scenario_id=? AND d.scenario_version=?",(sid,sv))}
            if not set(payload["passage_ids"])<=valid: raise ValueError("checklist cites an unknown passage")
        if "stakeholder_id" in payload:
            roster={x["id"] for x in self.db.rows("SELECT id FROM stakeholders WHERE scenario_id=? AND scenario_version=?",(sid,sv))}
            if payload["stakeholder_id"] not in roster: raise ValueError("checklist stakeholder is not in the frozen roster")
        if "review_status" in payload and payload["review_status"] not in {"draft","approved","rejected"}: raise ValueError("invalid checklist review status")
        allowed={"stakeholder_id","documented_position","passage_ids","review_status"}
        with self.db.connect() as conn:
            for key,value in payload.items():
                if key in allowed: conn.execute(f"UPDATE checklist_items SET {key}=? WHERE item_id=? AND scenario_id=? AND scenario_version=? AND checklist_version=?",(json.dumps(value) if key=="passage_ids" else value,item_id,sid,sv,cv))
        return next(x for x in self.items(sid,sv,cv) if x["item_id"]==item_id)
    def delete_item(self,sid:str,sv:int,cv:int,item_id:str) -> None:
        cl=self.db.row("SELECT status FROM checklists WHERE scenario_id=? AND scenario_version=? AND version=?",(sid,sv,cv))
        if not cl or cl["status"]!="draft": raise ValueError("checklist is not editable")
        self.db.execute("DELETE FROM checklist_items WHERE item_id=? AND scenario_id=? AND scenario_version=? AND checklist_version=?",(item_id,sid,sv,cv))
    def freeze(self,sid:str,sv:int,cv:int) -> None:
        items=self.db.rows("SELECT review_status FROM checklist_items WHERE scenario_id=? AND scenario_version=? AND checklist_version=?",(sid,sv,cv))
        if not items or any(x["review_status"]!="approved" for x in items): raise ValueError("all checklist items must be approved")
        self.db.execute("UPDATE checklists SET status='frozen',frozen_at=? WHERE scenario_id=? AND scenario_version=? AND version=?",(utcnow(),sid,sv,cv))
