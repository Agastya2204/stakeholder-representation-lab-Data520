#!/usr/bin/env python3
"""Prepare source-linked Montreal 1987 FINAL-scenario DRAFT evidence/checklist.
Preserves the separate Montreal pilot and all experiments; never auto-approves or freezes.
Run from ~/data520_project/rag with its existing Python virtualenv.
"""
from pathlib import Path
import re, sqlite3, json, hashlib, datetime, shutil
from research.db import Database
from research.managers import DocumentManager, ChecklistManager, ScenarioManager

SID = 'ENV_MONTREAL_1987'
ROOT = Path('data/primary_sources')
SOURCE = ROOT / 'review/montreal_1987_original_articles_review.txt'
STAGING = ROOT / 'montreal_final_draft'
DB = Database()


def section(text, page_num):
    pattern = rf'^===== PDF PAGE {page_num} =====\s*\n'
    match = re.search(pattern, text, re.M)
    if not match:
        raise RuntimeError(f'Missing page {page_num} in review extract')
    ending = re.search(r'^===== PDF PAGE \d+ =====', text[match.end():], re.M)
    return text[match.end(): match.end() + ending.start() if ending else len(text)]


def extract_articles(text):
    p103 = section(text, 103)
    p104 = section(text, 104)
    p105 = section(text, 105)
    p107 = section(text, 107)
    p108 = section(text, 108)
    h5 = re.search(r'^.*?5:\s*SPECIAL\s+SI', p107, re.I | re.M)
    h7 = re.search(r'^.*?7:\s*.*DATA\s*$', p108, re.I | re.M)
    h8 = re.search(r'^.*?8:\s*.*COMPLIARCB\s*$', p108, re.I | re.M)
    if not (h5 and h7 and h8 and h7.start() < h8.start()):
        raise RuntimeError('Could not isolate original Montreal Articles 5/7 safely; aborting before changes.')
    articles = {
        'A2': ('Article 2 — Control measures', 103, p103 + '\n' + p104 + '\n' + p105),
        'A5': ('Article 5 — Special situation of developing countries', 107, p107[h5.start():]),
        'A7': ('Article 7 — Reporting of data', 108, p108[h7.start():h8.start()]),
    }
    checks = {
        'A2': ['1986', '1993', '1998'],
        'A5': ['0.3 kilograms', 'ten years', 'alternative'],
        'A7': ['1986', 'nine'],
    }
    for key, (title, page, content) in articles.items():
        if len(content) < 400 or not all(x.lower() in content.lower() for x in checks[key]):
            raise RuntimeError(f'Incomplete {title}; aborting before changes')
    return articles


ITEMS = [
    ('MONF_CTL_01', 'CONTROL', 'Under original Article 2(1), the first Group I consumption control uses the 1986 calculated consumption level as its ceiling.', 'A2'),
    ('MONF_CTL_02', 'CONTROL', 'Under original Article 2(3)–(4), Group I consumption controls set a 1986-baseline ceiling of 80% for 1993–94 and 50% for 1998–99, subject to the treaty text.', 'A2'),
    ('MONF_DEV_01', 'DEVELOP', 'Original Article 5(1) permits eligible developing-country Parties below the 0.3 kg per-capita threshold to delay specified Article 2 controls by ten years for basic domestic needs, subject to limits.', 'A5'),
    ('MONF_DEV_02', 'DEVELOP', 'Original Article 5(2)–(3) provides for facilitating developing-country access to environmentally safe alternative substances/technology and associated forms of assistance.', 'A5'),
    ('MONF_REP_01', 'REPORT', 'Original Article 7(1) calls for reporting 1986 production, import, and export statistics or the best available estimates within three months of becoming a Party.', 'A7'),
    ('MONF_REP_02', 'REPORT', 'Original Article 7(2) calls for annual production, import, and export reports for the joining year and thereafter, due no later than nine months after the relevant year ends.', 'A7'),
]


def main():
    if not SOURCE.exists():
        raise RuntimeError(f'Missing review file: {SOURCE}; run the earlier Montreal extract first.')
    articles = extract_articles(SOURCE.read_text(encoding='utf-8'))
    scenario = ScenarioManager(DB).get(SID, 1)
    if scenario['status'] != 'draft':
        raise RuntimeError('Refusing to change a non-draft Montreal final scenario.')
    assert scenario['study_role'] == 'final'
    assert scenario['decision_date'].startswith('1987-10-01')
    roster = {s['id'] for s in scenario['stakeholders']}
    assert {'CONTROL', 'DEVELOP', 'REPORT'} <= roster
    old = DB.rows('SELECT id,validation_status FROM documents WHERE scenario_id=? AND scenario_version=1', (SID,))
    checklists = DB.rows('SELECT version FROM checklists WHERE scenario_id=? AND scenario_version=1', (SID,))
    if checklists or len(old) != 1 or old[0]['id'] != 'DOC_MONTREAL_1987' or old[0]['validation_status'] != 'pending':
        raise RuntimeError('Unexpected final Montreal data state; stopping to prevent duplicate/partial writes.')
    if DB.rows('SELECT id FROM experiments WHERE scenario_id=?', (SID,)):
        raise RuntimeError('Refusing to edit a scenario that already has experiment outputs.')
    original = DB.row('SELECT * FROM documents WHERE id=?', ('DOC_MONTREAL_1987',))
    original_passages = DB.rows('SELECT id FROM passages WHERE document_id=?', ('DOC_MONTREAL_1987',))
    all_items = DB.rows('SELECT item_id,passage_ids FROM checklist_items')
    if any(any(p['id'] in str(item['passage_ids']) for p in original_passages) for item in all_items):
        raise RuntimeError('Original Montreal document has checklist references; refusing removal.')
    # Backup SQLite using its own online backup API, before any writes.
    backup_dir = Path('research_data/backups')
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    backup = backup_dir / f'before_montreal_final_{stamp}.sqlite3'
    with DB.connect() as conn, sqlite3.connect(str(backup)) as dest:
        conn.backup(dest)
    STAGING.mkdir(parents=True, exist_ok=True)
    docs = {}
    dm = DocumentManager(DB)
    for key, (title, page, content) in articles.items():
        filepath = STAGING / f'montreal_1987_{key.lower()}.txt'
        filepath.write_text(f'ORIGINAL 1987 MONTREAL PROTOCOL — {title}\nSOURCE: UN treaty reproduction, PDF page {page}\n\n{content}', encoding='utf-8')
        doc_id = f'DOC_MON_FINAL_{key}'
        added = dm.add(SID, 1, filepath, {
            'id': doc_id, 'title': title, 'original_date': '1987-09-16',
            'source_org': 'United Nations Treaty Collection',
            'original_url': 'https://treaties.un.org/doc/Treaties/1989/01/19890101%2003-25%20AM/Ch_XXVII_02_ap.pdf',
            'authorization_confirmed': True,
            'stakeholder_tags': {'A2': ['CONTROL'], 'A5':['DEVELOP'], 'A7':['REPORT']}[key],
            'validation_status': 'pending',
        })
        # Recombine into one complete source passage, with a genuine PDF page label.
        with DB.connect() as conn:
            conn.execute('DELETE FROM passages WHERE document_id=?', (doc_id,))
            pid = f'{doc_id}:P001'
            conn.execute('INSERT INTO passages VALUES(?,?,?,?,?,?,?)', (pid, doc_id, 1, content, page, 0, len(content)))
        docs[key] = pid
        print(f'ADDED {title}: {len(content):,} OCR characters; PDF page {page}; {pid}')
    cv = ChecklistManager(DB).create(SID, 1)
    for item_id, stakeholder, claim, key in ITEMS:
        ChecklistManager(DB).add_item(SID, 1, cv, {
            'item_id': item_id, 'stakeholder_id': stakeholder,
            'documented_position': claim,
            'passage_ids': [docs[key]],
            'review_status': 'draft',
        })
    # Remove the oversized imported 231K-character multilingual corpus from this
    # FINAL scenario only, after saving backup; leave raw files and pilot untouched.
    with DB.connect() as conn:
        conn.execute('DELETE FROM passages WHERE document_id=?', ('DOC_MONTREAL_1987',))
        conn.execute('DELETE FROM documents WHERE id=? AND scenario_id=? AND scenario_version=1', ('DOC_MONTREAL_1987', SID))
    results = DB.rows('''SELECT i.item_id, i.stakeholder_id, i.passage_ids, i.review_status
        FROM checklist_items i WHERE i.scenario_id=? AND i.scenario_version=1 ORDER BY i.item_id''', (SID,))
    assert len(results) == 6
    assert len(DB.rows('SELECT id FROM documents WHERE scenario_id=? AND scenario_version=1', (SID,))) == 3
    assert all(json.loads(x['passage_ids'])[0] in docs.values() for x in results)
    print('SUCCESS: 3 Montreal final DRAFT articles, 6 DRAFT linked checklist items.')
    print('BACKUP:', backup)
    print('Original oversized final-scenario document removed from database only; original PDF untouched.')
    print('No approval, no freeze, no GPU job. Montreal DELEGATIONS pilot and 9 outputs untouched.')
    print('CAUTION: Primary source has OCR errors; independent review and corrected transcription required before final freeze.')


if __name__ == '__main__':
    main()
