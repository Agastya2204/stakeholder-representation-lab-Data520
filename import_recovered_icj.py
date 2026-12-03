import sqlite3
import hashlib
import json
from pathlib import Path
from datetime import datetime, timezone
from pypdf import PdfReader

root = Path("research_data")
folder = root / "recovered_sources"
database = root / "research.sqlite3"

sources = {
    "SIL_02": (
        "FP_CHILE_BOLIVIA_SILALA_2022",
        "Chile - Application Instituting Proceedings",
        "2016-06-06",
        "https://www.icj-cij.org/case/162",
        ["Chile"],
    ),
    "CR_NI_01": (
        "FP_COSTA_RICA_NICARAGUA_2017",
        "Costa Rica - Memorial on Compensation",
        "2017-04-03",
        "https://www.icj-cij.org/case/150",
        ["Costa Rica"],
    ),
    "CR_NI_02": (
        "FP_COSTA_RICA_NICARAGUA_2017",
        "Nicaragua - Counter-Memorial on Compensation",
        "2017-06-02",
        "https://www.icj-cij.org/case/150",
        ["Nicaragua"],
    ),
}

# Validate and extract everything before changing the database.
prepared = {}

for doc_id, metadata in sources.items():
    path = folder / f"{doc_id}.pdf"
    if not path.is_file():
        raise FileNotFoundError(path)

    raw = path.read_bytes()
    if not raw.startswith(b"%PDF"):
        raise ValueError(f"{doc_id}: invalid PDF")

    reader = PdfReader(str(path))
    pages = [
        (page.extract_text() or "").strip()
        for page in reader.pages
    ]

    full_text = "\n".join(pages)

    if len(full_text.strip()) < 500:
        raise ValueError(f"{doc_id}: insufficient extracted text")

    prepared[doc_id] = {
        "path": path,
        "metadata": metadata,
        "pages": pages,
        "text": full_text,
        "hash": hashlib.sha256(raw).hexdigest(),
    }

    print(f"VALIDATED {doc_id}: {len(pages)} pages")

db = sqlite3.connect(str(database))
db.execute("PRAGMA foreign_keys=ON")

try:
    before = db.execute(
        "SELECT COUNT(*) FROM experiments"
    ).fetchone()[0]

    # Verify scenarios and existing document identifiers.
    for doc_id, item in prepared.items():
        scenario = item["metadata"][0]

        if not db.execute(
            "SELECT 1 FROM scenarios WHERE id=? AND version=1",
            (scenario,),
        ).fetchone():
            raise ValueError(f"Missing scenario: {scenario}")

    # Create a consistent SQLite backup.
    backup = root / (
        "research_backup_before_icj_"
        + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        + ".sqlite3"
    )

    with sqlite3.connect(str(backup)) as backup_db:
        db.backup(backup_db)

    print("BACKUP:", backup)

    db.execute("BEGIN")

    now = datetime.now(timezone.utc).isoformat()

    for doc_id, item in prepared.items():
        if db.execute(
            "SELECT 1 FROM documents WHERE id=?",
            (doc_id,),
        ).fetchone():
            print("SKIPPED EXISTING:", doc_id)
            continue

        scenario, title, date, url, tags = item["metadata"]

        db.execute("""
            INSERT INTO documents (
                id, scenario_id, scenario_version,
                title, original_date, source_org,
                original_url, stakeholder_tags,
                filename, mime_type, extracted_text,
                content_hash, validation_status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            doc_id, scenario, 1,
            title, date, "International Court of Justice",
            url, json.dumps(tags),
            str(item["path"]), "application/pdf",
            item["text"], item["hash"], "pending", now
        ))

        ordinal = 0
        position = 0

        for page_number, page_text in enumerate(item["pages"], 1):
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
                    doc_id, ordinal, chunk, page_number,
                    position + start,
                    position + start + len(chunk)
                ))

            position += len(page_text) + 1

        print("IMPORTED PENDING:", doc_id, "passages:", ordinal)

    after = db.execute(
        "SELECT COUNT(*) FROM experiments"
    ).fetchone()[0]

    if before != after:
        raise RuntimeError("Experiment count changed unexpectedly")

    db.commit()

    print("\nSUCCESS")
    print("Existing experiments preserved:", after)

    for row in db.execute("""
        SELECT id, validation_status
        FROM documents
        WHERE id IN ('SIL_02','CR_NI_01','CR_NI_02')
        ORDER BY id
    """):
        print(row)

except Exception:
    db.rollback()
    raise
finally:
    db.close()
