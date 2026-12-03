import sqlite3, hashlib, shutil, re
from pathlib import Path
from datetime import datetime, timezone
import requests
from bs4 import BeautifulSoup

root = Path("research_data")
url = "https://ecowastecoalition.blogspot.com/2019/04/ecowaste-coalition-urges-prime-minister.html"

r = requests.get(url, timeout=30, headers={
    "User-Agent": "Mozilla/5.0"
})
r.raise_for_status()

soup = BeautifulSoup(r.text, "html.parser")
article = soup.select_one(".post-body.entry-content") or soup.select_one(".post-body")

if article is None:
    raise RuntimeError("Cannot locate article body; database unchanged")

for element in article.select("script, style"):
    element.decompose()

text = article.get_text("\n", strip=True)
text = re.sub(r"\n{3,}", "\n\n", text)

required = [
    "EcoWaste Coalition",
    "Prime Minister Trudeau",
    "Basel Convention",
    "April 23",
]

for phrase in required:
    if phrase.lower() not in text.lower():
        raise RuntimeError(f"Missing expected phrase: {phrase}")

if len(text) < 1500:
    raise RuntimeError("Extraction unexpectedly short")

if "Watch Group Tells Cosmetics Company" in text:
    raise RuntimeError("Wrong article extracted")

print("VALIDATED correct article")
print("Characters:", len(text))
print("Preview:", text[:500])

db_path = root / "research.sqlite3"
db = sqlite3.connect(db_path)

try:
    old = db.execute(
        "SELECT original_url FROM documents WHERE id='CA_PH_02'"
    ).fetchone()

    if not old or old[0] != url:
        raise RuntimeError("Database source mismatch")

    backup = root / (
        "research_backup_before_ecowaste_"
        + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        + ".sqlite3"
    )

    with sqlite3.connect(backup) as dest:
        db.backup(dest)
    print("BACKUP:", backup)

    db.execute("BEGIN")

    db.execute("""
        UPDATE documents
        SET extracted_text=?,
            content_hash=?,
            validation_status='pending'
        WHERE id='CA_PH_02'
    """, (text, hashlib.sha256(text.encode()).hexdigest()))

    db.execute(
        "DELETE FROM passages WHERE document_id='CA_PH_02'"
    )

    for i, start in enumerate(range(0, len(text), 1200), 1):
        chunk = text[start:start+1200]
        db.execute("""
            INSERT INTO passages
            (id, document_id, ordinal, text,
             page_number, start_offset, end_offset)
            VALUES (?, ?, ?, ?, NULL, ?, ?)
        """, (
            f"CA_PH_02:P{i:03d}",
            "CA_PH_02", i, chunk, start, start+len(chunk)
        ))

    db.commit()

    count = db.execute("""
        SELECT COUNT(*) FROM passages
        WHERE document_id='CA_PH_02'
    """).fetchone()[0]

    print("SUCCESS: CA_PH_02 repaired")
    print("Passages:", count)
    print("Validation status: pending")
    print("Experiments preserved:",
          db.execute("SELECT COUNT(*) FROM experiments").fetchone()[0])

except Exception:
    db.rollback()
    raise
finally:
    db.close()
