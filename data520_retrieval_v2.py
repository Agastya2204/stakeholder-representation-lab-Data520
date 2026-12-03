import sqlite3
import re
import math
import json
import hashlib
from pathlib import Path
from collections import Counter, defaultdict

ROOT = Path("research_data")
SID = "FP_CHILE_BOLIVIA_SILALA_2022"
PER_DOC = 16

db = sqlite3.connect(ROOT / "research.sqlite3")
db.row_factory = sqlite3.Row

scenario = db.execute("""
SELECT title, policy_decision, description,
       historical_context, decision_date
FROM scenarios
WHERE id=? AND version=1
""", (SID,)).fetchone()

assert scenario
assert scenario["decision_date"] == "2022-04-20"

query = " ".join(str(scenario[k] or "") for k in [
    "title", "policy_decision",
    "description", "historical_context"
])

stop = {
    "the", "and", "for", "from", "with",
    "that", "this", "they", "their", "should",
    "would", "could", "into", "after", "about",
    "under", "between", "which", "what", "where",
    "how", "have", "been", "were", "through",
    "both", "approach", "decision", "scenario"
}

def tokens(text):
    return [
        x for x in re.findall(r"[a-z]{3,}", text.lower())
        if x not in stop
    ]

rows = db.execute("""
SELECT p.id, p.document_id, p.ordinal,
       p.page_number, p.text,
       d.title, d.source_org, d.original_date,
       d.stakeholder_tags
FROM passages p
JOIN documents d ON d.id=p.document_id
WHERE d.scenario_id=?
  AND d.scenario_version=1
  AND d.original_date<=?
ORDER BY d.id, p.ordinal
""", (SID, scenario["decision_date"])).fetchall()

assert len(rows) == 839

docs = []
df = Counter()

for row in rows:
    d = dict(row)
    d["terms"] = Counter(tokens(d["text"]))
    d["length"] = sum(d["terms"].values())
    d["set"] = set(d["terms"])
    df.update(d["set"])
    docs.append(d)

N = len(docs)
avgdl = sum(d["length"] for d in docs) / N

grouped = defaultdict(list)

for d in docs:
    grouped[d["document_id"]].append(d)

def bm25(d, query_terms):
    score = 0.0

    for term, qtf in query_terms.items():
        tf = d["terms"].get(term, 0)
        if not tf:
            continue

        idf = math.log(
            1 + (N - df[term] + 0.5) /
            (df[term] + 0.5)
        )

        denom = tf + 1.5 * (
            0.25 + 0.75 * d["length"] / avgdl
        )

        score += idf * tf * 2.5 / denom * qtf

    return score

def similarity(a, b):
    union = a["set"] | b["set"]
    if not union:
        return 0
    return len(a["set"] & b["set"]) / len(union)

selected = []

print("=== DATA 520 RETRIEVAL V2 ===")
print("Query:", query)
print("Corpus passages:", len(docs))

for doc_id in sorted(grouped):
    pool = grouped[doc_id]

    tags = json.loads(pool[0]["stakeholder_tags"] or "[]")
    stakeholder_terms = Counter()

    for tag in tags:
        stakeholder_terms.update(tokens(tag))

    q = Counter(tokens(query))
    q.update(stakeholder_terms)

    for d in pool:
        score = bm25(d, q)

        # Downweight boilerplate without excluding
        # potentially relevant evidence outright.
        text = d["text"].lower()

        if "table of contents" in text:
            score *= 0.35
        if "terms of reference" in text:
            score *= 0.5
        if d["length"] < 35:
            score *= 0.5

        d["score"] = score

    chosen = []
    candidates = list(pool)

    while candidates and len(chosen) < PER_DOC:
        def value(d):
            redundancy = (
                max(similarity(d, x) for x in chosen)
                if chosen else 0
            )
            return d["score"] * (1 - 0.65 * redundancy)

        best = max(
            candidates,
            key=lambda d: (value(d), -d["ordinal"])
        )

        chosen.append(best)
        candidates.remove(best)

    selected.extend(chosen)

    print("\nDOCUMENT:", doc_id)
    print("Available:", len(pool))
    print("Selected:", len(chosen))

    for d in sorted(chosen, key=lambda x: -x["score"]):
        print(
            d["id"],
            "| page:", d["page_number"],
            "| score:", round(d["score"], 3)
        )
        print(" ", " ".join(d["text"].split())[:150])

selected.sort(key=lambda d: (
    d["document_id"], d["ordinal"]
))

evidence = "\n\n".join(
    f"[{d['id']}] {d['title']} | "
    f"{d['source_org']} | {d['original_date']} "
    f"| page {d['page_number']}\n{d['text']}"
    for d in selected
)

digest = hashlib.sha256(evidence.encode()).hexdigest()

output = ROOT / "silala_retrieval_v2"
output.mkdir(exist_ok=True)

manifest = {
    "scenario_id": SID,
    "version": "stakeholder_diverse_bm25_v2",
    "query": query,
    "passages_per_document": PER_DOC,
    "passage_ids": [d["id"] for d in selected],
    "evidence_sha256": digest,
    "characters": len(evidence),
    "estimated_tokens": len(evidence) // 3,
    "experimental_use_approved": False
}

(output / "manifest.json").write_text(
    json.dumps(manifest, indent=2),
    encoding="utf-8"
)

(output / "evidence.txt").write_text(
    evidence, encoding="utf-8"
)

print("\n=== RESULTS ===")
print("Selected passages:", len(selected))
print("Characters:", len(evidence))
print("Estimated tokens:", len(evidence) // 3)
print("Configured limit:", 65536)
print("SHA256:", digest)
print("Saved:", output)

print("\nResearch prototype only")
print("No checklist used for selection")
print("No model inference")
print("No database modifications")

db.close()
