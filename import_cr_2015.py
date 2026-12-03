import sqlite3
import hashlib
import json
from pathlib import Path
from datetime import datetime, timezone
from pypdf import PdfReader

root = Path("research_data")
path = root / "recovered_sources/CR_NI_2015_SUMMARY.pdf"
database = root / "research.sqlite3"

doc_id = "CR_NI_2015_SUMMARY"
scenario_id = "FP_COSTA_RICA_NICARAGUA_2017"

if not path.is_file():
    raise FileNotFoundError(path)

reader = PdfReader(str(path))
pages = [(page.extract_text() or "").strip()
         for page in reader.pages]

text = "\n".join(pages)
header = " ".join(text[:5000].lower().split())

required = [
    "16 december 2015",
    "costa rica",
    "nicaragua",
    "international court of justice"
]

for phrase in required:
    if phrase not in header:
        raise ValueError(f"Document identity check failed: {phrase}")

if len(pages) < 10 or len(text) < 10000:
    raise ValueError("Unexpected PDF length or extraction")

with path.open("rb") as f:
    digest = hashlib.file_digest(f, "sha256").hexdigest()

print("VALIDATED:", doc_id)
print("Pages:", len(pages))
print("Characters:", len(text))

db = sqlite3.connect(str(database))
db.execute("PRAGMA foreign_keys=ON")

try:
    experiments_before = db.execute(
        "SELECT COUNT(*) FROM experiments"
    ).fetchone()[0]

    scenario = db.execute("""
        SELECT status, decision_date
        FROM scenarios
        WHERE id=? AND version=1
    """, (scenario_id,)).fetchone()

    if not scenario or scenario[0] != "draft":
        raise RuntimeError("Expected draft scenario not found")

    if scenario[1] < "2015-12-16":
        raise RuntimeError("Document is after decision cutoff")

    exists = db.execute(
        "SELECT 1 FROM documents WHERE id=?",
        (doc_id,)
    ).fetchone()

    if exists:
        raise RuntimeError("Document ID already exists; no changes made")

    timestamp = datetime.now(timezone.utc)

    backup = root / (
        "research_backup_before_cr2015_"
        + timestamp.strftime("%Y%m%dT%H%M%SZ")
        + ".sqlite3"
    )

    with sqlite3.connect(str(backup)) as destination:
        db.backup(destination)

    print("BACKUP:", backup)

    db.execute("BEGIN")

    db.execute("""
        INSERT INTO documents (
            id, scenario_id, scenario_version,
            title, original_date, source_org,
            original_url, stakeholder_tags,
            filename, mime_type, extracted_text,
            content_hash, validation_status, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        doc_id,
        scenario_id,
        1,
        "ICJ Summary of Judgment of 16 December 2015",
        "2015-12-16",
        "International Court of Justice",
        "https://www.icj-cij.org/case/150",
        json.dumps(["COSTA_RICA", "NICARAGUA"]),
        str(path),
        "application/pdf",
        text,
        digest,
        "pending",
        timestamp.isoformat()
    ))

    ordinal = 0
    offset = 0

    for page_number, page_text in enumerate(pages, 1):
        for start in range(0, len(page_text), 1200):
            chunk = page_text[start:start + 1200]

            if not chunk.strip():
                continue

            ordinal += 1

            db.execute("""
                INSERT INTO passages (
                    id, document_id, ordinal, text,
                    page_number, start_offset, end_offset
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                f"{doc_id}:P{ordinal:04d}",
                doc_id,
                ordinal,
                chunk,
                page_number,
                offset + start,
                offset + start + len(chunk)
            ))

        offset += len(page_text) + 1

    experiments_after = db.execute(
        "SELECT COUNT(*) FROM experiments"
    ).fetchone()[0]

    if experiments_after != experiments_before:
        raise RuntimeError("Experiment count changed")

    db.commit()

    print("\nSUCCESS")
    print("Document:", doc_id)
    print("Passages:", ordinal)
    print("Status: pending")
    print("Experiments preserved:", experiments_after)
    print("No checklists approved or scenarios frozen")

except Exception:
    db.rollback()
    raise
finally:
    db.close()
