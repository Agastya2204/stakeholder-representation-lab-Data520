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
    "SAN_03": {
        "scenario": "FP_EU_UK_SANDEELS_2024",
        "title": "UK Parliament - Sandeels - HL1543",
        "date": "2024-10-25",
        "org": "UK Parliament",
        "url": "https://questions-statements.parliament.uk/written-questions/detail/2024-10-14/HL1543/",
        "tags": ["UK Government"],
        "keywords": ["sandeel", "25 october 2024"],
    },
    "WHL_01": {
        "scenario": "FP_AUSTRALIA_JAPAN_WHALING_2013",
        "title": "Japan Ministry of Foreign Affairs - Whaling Statement",
        "date": "2013-06-26",
        "org": "Ministry of Foreign Affairs of Japan",
        "url": "https://www.mofa.go.jp/policy/page24e_000004.html",
        "tags": ["Japanese Government"],
        "keywords": ["whaling", "japan"],
    },
    "WHL_03": {
        "scenario": "FP_AUSTRALIA_JAPAN_WHALING_2013",
        "title": "ICJ sets date for whaling submission",
        "date": "2013-04-16",
        "org": "New Zealand Government",
        "url": "https://www.beehive.govt.nz/release/icj-sets-date-whaling-submission",
        "tags": ["New Zealand Government"],
        "keywords": ["whaling", "new zealand"],
    },
}

prepared = {}

for doc_id, meta in sources.items():
    path = folder / f"{doc_id}.pdf"
    raw = path.read_bytes()

    if not raw.startswith(b"%PDF"):
        raise ValueError(f"{doc_id}: invalid PDF")

    pages = [
        (p.extract_text() or "").strip()
        for p in PdfReader(str(path)).pages
    ]

    full_text = "\n".join(pages)
    normalized = " ".join(full_text.lower().split())

    if len(normalized) < 150:
        raise ValueError(f"{doc_id}: insufficient readable text")

    if not all(k in normalized for k in meta["keywords"]):
        raise ValueError(
            f"{doc_id}: content verification failed. "
            f"Preview: {normalized[:350]}"
        )

    if "session has not been set" in normalized:
        raise ValueError(f"{doc_id}: error page detected")

    prepared[doc_id] = {
        "meta": meta,
        "path": path,
        "pages": pages,
        "text": full_text,
        "hash": hashlib.sha256(raw).hexdigest(),
    }

    print(
        "VALIDATED", doc_id,
        "pages:", len(pages),
        "characters:", len(full_text)
    )

db = sqlite3.connect(str(database))
db.execute("PRAGMA foreign_keys=ON")

try:
    before = db.execute(
        "SELECT COUNT(*) FROM experiments"
    ).fetchone()[0]

    for doc_id, item in prepared.items():
        scenario = item["meta"]["scenario"]
        found = db.execute(
            "SELECT 1 FROM scenarios WHERE id=? AND version=1",
            (scenario,)
        ).fetchone()

        if not found:
            raise ValueError(f"Missing scenario: {scenario}")

    backup = root / (
        "research_backup_before_gov_"
        + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        + ".sqlite3"
    )

    with sqlite3.connect(str(backup)) as dest:
        db.backup(dest)

    print("BACKUP:", backup)

    db.execute("BEGIN")
    now = datetime.now(timezone.utc).isoformat()

    for doc_id, item in prepared.items():
        if db.execute(
            "SELECT 1 FROM documents WHERE id=?",
            (doc_id,)
        ).fetchone():
            print("SKIPPED EXISTING:", doc_id)
            continue

        m = item["meta"]

        db.execute("""
            INSERT INTO documents (
                id, scenario_id, scenario_version,
                title, original_date, source_org,
                original_url, stakeholder_tags,
                filename, mime_type, extracted_text,
                content_hash, validation_status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            doc_id, m["scenario"], 1,
            m["title"], m["date"], m["org"],
            m["url"], json.dumps(m["tags"]),
            str(item["path"]), "application/pdf",
            item["text"], item["hash"], "pending", now
        ))

        ordinal = 0
        position = 0

        for page_no, text in enumerate(item["pages"], 1):
            for start in range(0, len(text), 1200):
                chunk = text[start:start + 1200]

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
                    doc_id, ordinal, chunk, page_no,
                    position + start,
                    position + start + len(chunk)
                ))

            position += len(text) + 1

        print("IMPORTED PENDING:", doc_id, "passages:", ordinal)

    after = db.execute(
        "SELECT COUNT(*) FROM experiments"
    ).fetchone()[0]

    if after != before:
        raise RuntimeError("Experiment count unexpectedly changed")

    db.commit()

    print("\nSUCCESS")
    print("Experiments preserved:", after)

    for row in db.execute("""
        SELECT id, validation_status
        FROM documents
        WHERE id IN ('SAN_03','WHL_01','WHL_03')
        ORDER BY id
    """):
        print(row)

except Exception:
    db.rollback()
    raise
finally:
    db.close()
