import sqlite3
import re
import math
import json
import hashlib
from pathlib import Path
from collections import Counter, defaultdict

ROOT = Path("research_data")
SID = "FP_CHILE_BOLIVIA_SILALA_2022"
PER_DOCUMENT = 12

db = sqlite3.connect(ROOT / "research.sqlite3")
db.row_factory = sqlite3.Row

scenario = db.execute("""
SELECT title, policy_decision, description,
       historical_context, decision_date
FROM scenarios
WHERE id=? AND version=1
""", (SID,)).fetchone()

assert scenario is not None
assert scenario["decision_date"] == "2022-04-20"

query = " ".join(
    str(scenario[field] or "")
    for field in [
        "title",
        "policy_decision",
        "description",
        "historical_context"
    ]
)

stopwords = {
    "the", "and", "for", "from", "with", "that",
    "this", "they", "their", "should", "would",
    "could", "into", "after", "about", "under",
    "between", "which", "what", "where", "how",
    "have", "been", "were", "through", "both",
    "approach", "decision", "related", "shared",
    "scenario", "historical"
}

def tokenize(text):
    return [
        word
        for word in re.findall(r"[a-z]{3,}", text.lower())
        if word not in stopwords
    ]

query_terms = Counter(tokenize(query))

rows = db.execute("""
SELECT p.id, p.document_id, p.ordinal,
       p.page_number, p.text,
       d.title, d.source_org, d.original_date
FROM passages p
JOIN documents d ON d.id=p.document_id
WHERE d.scenario_id=?
  AND d.scenario_version=1
  AND d.original_date<=?
ORDER BY d.id, p.ordinal
""", (SID, scenario["decision_date"])).fetchall()

assert len(rows) == 839, (
    f"Unexpected Silala corpus size: {len(rows)}"
)

passages = []
df = Counter()

for row in rows:
    entry = dict(row)
    terms = Counter(tokenize(entry["text"]))
    entry["terms"] = terms
    entry["length"] = sum(terms.values())

    df.update(terms.keys())
    passages.append(entry)

N = len(passages)
avg_length = sum(p["length"] for p in passages) / N

for p in passages:
    score = 0.0

    for term, frequency in query_terms.items():
        tf = p["terms"].get(term, 0)

        if not tf:
            continue

        idf = math.log(
            1 + (N - df[term] + 0.5)
            / (df[term] + 0.5)
        )

        denominator = (
            tf + 1.5 *
            (1 - 0.75 + 0.75 * p["length"] / avg_length)
        )

        score += (
            idf * tf * 2.5 / denominator
        ) * frequency

    p["score"] = score

grouped = defaultdict(list)

for p in passages:
    grouped[p["document_id"]].append(p)

selected = []

print("=== DATA 520 RETRIEVAL PROTOTYPE ===")
print("Scenario:", SID)
print("Corpus passages:", N)
print("Retrieval query:", query)

for doc_id in sorted(grouped):
    ranked = sorted(
        grouped[doc_id],
        key=lambda x: (-x["score"], x["ordinal"])
    )

    top = ranked[:PER_DOCUMENT]
    selected.extend(top)

    print("\nDOCUMENT:", doc_id)
    print("Available passages:", len(ranked))
    print("Selected passages:", len(top))

    for p in top:
        excerpt = " ".join(p["text"].split())[:170]
        print(
            f"{p['id']} | "
            f"page={p['page_number']} | "
            f"score={p['score']:.3f}"
        )
        print(" ", excerpt)

selected.sort(
    key=lambda x: (x["document_id"], x["ordinal"])
)

evidence = "\n\n".join(
    f"[{p['id']}] "
    f"{p['title']} | "
    f"{p['source_org']} | "
    f"{p['original_date']} | "
    f"page {p['page_number']}\n"
    f"{p['text']}"
    for p in selected
)

digest = hashlib.sha256(
    evidence.encode("utf-8")
).hexdigest()

report = {
    "scenario_id": SID,
    "retrieval_version": "bm25_prototype_v1",
    "query": query,
    "passages_per_document": PER_DOCUMENT,
    "passage_ids": [p["id"] for p in selected],
    "evidence_sha256": digest,
    "characters": len(evidence),
    "estimated_tokens": len(evidence) // 3,
    "experimental_use_approved": False
}

output = ROOT / "silala_retrieval_prototype"

output.mkdir(exist_ok=True)

(output / "evidence.txt").write_text(
    evidence, encoding="utf-8"
)

(output / "manifest.json").write_text(
    json.dumps(report, indent=2),
    encoding="utf-8"
)

print("\n=== FINAL RESULTS ===")
print("Selected passages:", len(selected))
print("Evidence characters:", len(evidence))
print("Estimated tokens:", len(evidence) // 3)
print("Configured context window:", 65536)
print("Evidence SHA256:", digest)
print("Output directory:", output)

print("\nPROTOTYPE ONLY")
print("Source approval and semantic review still required")
print("No experiment executed")
print("SQLite unchanged")

db.close()
