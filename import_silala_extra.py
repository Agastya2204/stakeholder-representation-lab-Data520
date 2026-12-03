import sqlite3
import hashlib
import json
from pathlib import Path
from datetime import datetime, timezone
from pypdf import PdfReader

root = Path("research_data")
folder = root / "recovered_sources"
db_path = root / "research.sqlite3"

sources = {
    "SIL_03": {
        "title": "Memorial of the Republic of Chile",
        "date": "2017-07-03",
        "stakeholder": "Chile",
        "expected": ["MEMORIAL OF THE", "REPUBLIC OF CHILE", "3 JULY 2017"],
    },
    "SIL_04": {
        "title": "Counter-Memorial of Bolivia",
        "date": "2018-09-03",
        "stakeholder": "Bolivia",
        "expected": ["COUNTER", "MEMORIAL", "BOLIVIA", "3 SEPTEMBER 2018"],
    },
}

scenario = "FP_CHILE_BOLIVIA_SILALA_2022"
prepared = {}

for doc_id, meta in sources.items():
    path = folder / f"{doc_id}.pdf"

    if not path.is_file():
        raise FileNotFoundError(path)

    with path.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()

    reader = PdfReader(str(path))
    pages = [(page.extract_text() or "").strip()
             for page in reader.pages]

    full_text = "\n".join(pages)

    if len(full_text.strip()) < 1000:
        raise ValueError(f"{doc_id}: insufficient extracted text")

    header = " ".join(full_text[:6000].upper().split())

    for phrase in meta["expected"]:
        if phrase not in header:
            raise ValueError(
                f"{doc_id}: missing expected text: {phrase}"
            )

    prepared[doc_id] = (meta, path, pages, full_text, digest)

    print(
        "VALIDATED:", doc_id,
        "pages:", len(pages),
        "characters:", len(full_text),
        flush=True
    )

db = sqlite3.connect(str(db_path))
db.execute("PRAGMA foreign_keys=ON")

try:
    before = db.execute(
        "SELECT COUNT(*) FROM experiments"
    ).fetchone()[0]

    found = db.execute(
        "SELECT 1 FROM scenarios WHERE id=? AND version=1",
        (scenario,)
    ).fetchone()

    if not found:
        raise ValueError("Silala scenario not found")

    backup = root / (
        "research_backup_before_silala_"
        + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        + ".sqlite3"
    )

    with sqlite3.connect(str(backup)) as destination:
        db.backup(destination)

    print("BACKUP:", backup, flush=True)

    db.execute("BEGIN")
    now = datetime.now(timezone.utc).isoformat()

    for doc_id, (meta, path, pages, full_text, digest) in prepared.items():

        exists = db.execute(
            "SELECT 1 FROM documents WHERE id=?",
            (doc_id,)
        ).fetchone()

        if exists:
            print("SKIPPED EXISTING:", doc_id)
            continue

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
            scenario,
            1,
            meta["title"],
            meta["date"],
            "International Court of Justice",
            "https://www.icj-cij.org/case/162",
            json.dumps([meta["stakeholder"]]),
            str(path),
            "application/pdf",
            full_text,
            digest,
            "pending",
            now
        ))

        ordinal = 0
        offset = 0

        for page_no, page_text in enumerate(pages, 1):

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
                    page_no,
                    offset + start,
                    offset + start + len(chunk)
                ))

            offset += len(page_text) + 1

        print(
            "IMPORTED PENDING:", doc_id,
            "passages:", ordinal,
            flush=True
        )

    after = db.execute(
        "SELECT COUNT(*) FROM experiments"
    ).fetchone()[0]

    if after != before:
        raise RuntimeError("Existing experiment count changed")

    db.commit()

    print("\nSUCCESS")
    print("Existing experiments preserved:", after)

    for row in db.execute("""
        SELECT id, validation_status
        FROM documents
        WHERE id IN ('SIL_03', 'SIL_04')
        ORDER BY id
    """):
        print(row)

except Exception:
    db.rollback()
    raise

finally:
    db.close()
