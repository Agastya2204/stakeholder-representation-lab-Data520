#!/usr/bin/env python3
"""Repair provisional DATA 520 evidence links using complete primary-source articles.

ONLY modifies four DRAFT v1 environmental scenarios. Creates SQLite backup and
keeps every document/checklist unapproved, with no freeze or model execution.
Does not touch the frozen Montreal delegation pilot.
"""
from pathlib import Path
from datetime import datetime, timezone
import csv, json, re, sqlite3
from pypdf import PdfReader
from research.db import Database
from research.managers import stable_hash

ROOT = Path('data/primary_sources')
CASES = {
 'ENV_ANTARCTIC_1991': {
   'pdf': 'antarctic_1991.pdf', 'pages': (1, 14),
   'patterns': {'3': r'ARTICLE\s+3\s+ENVIRONMENTAL\s+PRINCIPLES',
                '8': r'ARTICLE\s+8\s+ENVIRONMENTAL\s+IMPACT\s+ASSESSMENT',
                '12': r'ARTICLE\s+12\s+FUNCTIONS\s+OF\s+THE\s+COMMITTEE'},
   'ends': {'3': r'ARTICLE\s+4\s+RELATIONSHIP',
            '8': r'ARTICLE\s+9\s+ANNEXES',
            '12': r'ARTICLE\s+13\s+COMPLIANCE'},
   'map': {'ANT_01':'3','ANT_02':'3','ANT_03':'3','ANT_04':'8','ANT_05':'8','ANT_06':'12'},
 },
 'ENV_RAMSAR_1971': {
   'pdf': 'ramsar_1971.pdf', 'pages': (7, 13),
   'patterns': {'2':r'Article\s+2\s+1\.\s*Each\s+Contracting\s+Party',
                '3':r'Article\s+3\s+1\.\s*The\s+Contracting\s+Parties',
                '4':r'Article\s+4\s+1\.\s*Each\s+Contracting\s+Party'},
   'ends': {'2':r'Article\s+3\s+1\.\s*The\s+Contracting\s+Parties',
            '3':r'Article\s+4\s+1\.\s*Each\s+Contracting\s+Party',
            '4':r'Article\s+5\s+1\.\s*The\s+Contracting\s+Parties'},
   'map': {'RAM_01':'2','RAM_02':'2','RAM_03':'3','RAM_04':'4','RAM_05':'2','RAM_06':'4'},
 },
 'ENV_BASEL_1989': {
   'pdf': 'basel_convention.pdf', 'pages': (17, 24),
   'patterns': {'6':r'ARTICLE\s+6\s+TRANSBOUNDARY\s+MOVEMENT\s+BETWEEN\s+PARTIES'},
   'ends': {'6':r'ARTICLE\s+7\s+TRANSBOUNDARY'},
   'map': {f'BAS_{i:02d}':'6' for i in range(1,7)},
 },
 'ENV_CITES_1973': {
   'pdf': 'cites_1973_original.pdf', 'pages': (3, 10),
   'patterns': {'III':r'Article\s+III\.\s+REGULATION\s+OF\s+TRADE',
                'IV':r'Article\s+IV\.\s+REGULATION\s+OF\s+TRADE',
                'VIII':r'Article\s+VIII\.\s+MEASURES\s+TO\s+BE\s+TAKEN'},
   'ends': {'III':r'Article\s+IV\.\s+REGULATION\s+OF\s+TRADE',
            'IV':r'Article\s+V\.\s+REGULATION\s+OF\s+TRADE',
            'VIII':r'Article\s+IX\.\s+MANAGEMENT'},
   'map': {'CIT_01':'III','CIT_02':'III','CIT_03':'III','CIT_04':'IV','CIT_05':'III','CIT_06':'VIII'},
 },
}

def clean(s):
    return re.sub(r'\s+', ' ', s).strip()

def extract_articles(cfg):
    reader = PdfReader(ROOT / cfg['pdf'])
    start, stop = cfg['pages']
    # Form a concatenated string and remember offset of each PDF page.
    pieces = []
    offsets = []
    at = 0
    for pno in range(start, min(stop, len(reader.pages))+1):
        t = clean(reader.pages[pno - 1].extract_text() or '')
        offsets.append((at, at + len(t), pno))
        pieces.append(t)
        at += len(t) + 1
    body = '\n'.join(pieces)
    result = {}
    for aid, start_re in cfg['patterns'].items():
        m = re.search(start_re, body, re.I)
        if not m:
            raise ValueError(f'{cfg["pdf"]}: cannot locate start of Article {aid} (no database changes made)')
        end = re.search(cfg['ends'][aid], body[m.end():], re.I)
        if not end:
            raise ValueError(f'{cfg["pdf"]}: cannot locate end of Article {aid} (no database changes made)')
        stop_pos = m.end()+end.start()
        section = clean(body[m.start():stop_pos])
        first_page = next(p for a,b,p in offsets if a <= m.start() < b)
        last_page = next((p for a,b,p in offsets if a <= stop_pos-1 < b), first_page)
        if len(section) < 200 or len(section) > 18000:
            raise ValueError(f'{cfg["pdf"]} Article {aid} unexpected length {len(section)}')
        # Avoid accidentally entering later articles with a too-broad heading match.
        result[aid] = (section, first_page, last_page)
    return result

# Preflight ALL primary PDFs and current DB records before touching anything.
db = Database()
all_extracts = {sid: extract_articles(cfg) for sid,cfg in CASES.items()}
expected = []
for sid,cfg in CASES.items():
    scenario = db.row('SELECT status FROM scenarios WHERE id=? AND version=1',(sid,))
    if not scenario or scenario['status'] != 'draft':
        raise ValueError(f'{sid}: expected an editable draft v1; no changes made')
    for item_id,article in cfg['map'].items():
        item = db.row('SELECT * FROM checklist_items WHERE item_id=? AND scenario_id=?',(item_id,sid))
        if not item or item['review_status'] != 'draft':
            raise ValueError(f'{item_id}: expected draft checklist item; no changes made')
        docs = json.loads(item['passage_ids'])
        if not docs:
            raise ValueError(f'{item_id}: no existing citation')
        doc_id = docs[0].split(':P')[0]
        doc = db.row('SELECT * FROM documents WHERE id=? AND scenario_id=? AND scenario_version=1',(doc_id,sid))
        if not doc or doc['validation_status'] != 'pending':
            raise ValueError(f'{doc_id}: expected pending draft document; no changes made')
        expected.append((sid,item_id,doc_id,article,item['documented_position']))
if len(expected) != 24 or len({x[2] for x in expected}) != 24:
    raise ValueError('Expected 24 unique pending draft source documents; no changes made')

print('PREFLIGHT PASSED: 24 draft items, 4 original PDFs, complete article boundaries located')
for sid,cfg in CASES.items():
    for aid,(text,p1,p2) in all_extracts[sid].items():
        print(f'{sid} Article {aid}: PDF pages {p1}-{p2}; {len(text)} characters')

# Create a restorable backup with SQLite's native backup API.
backup_dir = db.path.parent / 'backups'
backup_dir.mkdir(parents=True, exist_ok=True)
stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
backup = backup_dir / f'before_full_article_repair_{stamp}.sqlite3'
with sqlite3.connect(db.path) as src, sqlite3.connect(backup) as dst:
    src.backup(dst)
print('DATABASE BACKUP:',backup)

uploads_dir = db.path.parent / 'uploads'
uploads_dir.mkdir(exist_ok=True)
review_path = db.path.parent / f'full_article_review_{stamp}.csv'
report = []
for sid,item_id,doc_id,aid,claim in expected:
    cfg = CASES[sid]
    section,p1,p2 = all_extracts[sid][aid]
    body = f'PRIMARY SOURCE: {cfg["pdf"]}\nPDF PAGES: {p1}-{p2}\nARTICLE: {aid}\nHISTORICAL REVIEW REQUIRED\n\n{section}\n'
    # New file, leaving the old candidate upload bytes untouched.
    new_filename = f'{doc_id}_COMPLETE_{stamp}.txt'
    (uploads_dir/new_filename).write_text(body, encoding='utf-8')
    # Split at 1200 characters to stay consistent with DocumentManager.add.
    chunks = [(i,body[i:i+1200].strip()) for i in range(0,len(body),1200)]
    chunks = [(i,s) for i,s in chunks if s]
    passage_ids = [f'{doc_id}:P{n:03d}' for n in range(1,len(chunks)+1)]
    report.append((sid,item_id,doc_id,aid,p1,p2,claim,body,new_filename,chunks,passage_ids))

# One transaction: all records are updated or none are committed.
with db.connect() as conn:
    for sid,item_id,doc_id,aid,p1,p2,claim,body,new_filename,chunks,pids in report:
        conn.execute('DELETE FROM passages WHERE document_id=?',(doc_id,))
        for n,(offset,piece) in enumerate(chunks,1):
            conn.execute('INSERT INTO passages (id,document_id,ordinal,text,page_number,start_offset,end_offset) VALUES (?,?,?,?,?,?,?)',
                         (pids[n-1],doc_id,n,piece,p1,offset,offset+len(piece)))
        conn.execute('UPDATE documents SET extracted_text=?, content_hash=?, filename=?, validation_status=? WHERE id=?',
                     (body,stable_hash(body),new_filename,'pending',doc_id))
        conn.execute('UPDATE checklist_items SET passage_ids=?, review_status=? WHERE item_id=? AND scenario_id=?',
                     (json.dumps(pids),'draft',item_id,sid))

with review_path.open('w',newline='',encoding='utf-8') as handle:
    writer = csv.writer(handle)
    writer.writerow(['scenario','item','source_article','pdf','start_pdf_page','end_pdf_page','document','checklist_claim','review_status'])
    for sid,item_id,doc_id,aid,p1,p2,claim,body,new_filename,chunks,pids in report:
        writer.writerow([sid,item_id,aid,CASES[sid]['pdf'],p1,p2,doc_id,claim,'NEEDS INDEPENDENT REVIEW'])
print('REPAIRED: 24 draft evidence links with complete source articles')
print('REVIEW CSV:',review_path)
print('NO approval, NO freeze, NO GPU job; Montreal pilot unchanged.')
