#!/usr/bin/env python3
"""Create source-linked DRAFT checklists for four environmental-treaty scenarios.
No auto-approval, no freezing, no GPU submission. Idempotent on rerun.
"""
from pathlib import Path
from pypdf import PdfReader
import re
from research.db import Database
from research.managers import DocumentManager, ChecklistManager

ROOT = Path('data/primary_sources')
STAGE = ROOT / 'final_candidates'
STAGE.mkdir(parents=True, exist_ok=True)

# Each entry: stakeholder, short documented legal obligation/role, 1-based PDF page,
# short anchor in the actual source. A human must confirm the exact wording.
CASES = {
 'ENV_ANTARCTIC_1991': dict(
  pdf='antarctic_1991.pdf', org='Antarctic Treaty parties', date='1991-10-04',
  url='https://documents.ats.aq/recatt/att006_e.pdf', prefix='ANT',
  items=[
   ('PARTIES','Environmental protection is a fundamental consideration in planning and conducting activities.', None,'fundamental considerations'),
   ('PARTIES','Parties are to plan and conduct activities so as to limit adverse environmental impacts.',None,'limit adverse impacts'),
   ('SCIENCE','The Protocol protects Antarctica as an area for scientific research.',None,'scientific research'),
   ('SCIENCE','Scientific research programmes are included in the activities subject to environmental assessment procedures.',None,'scientific research program'),
   ('ENV_REVIEW','Proposed activities are subject to prior environmental impact assessment.',None,'prior assessment'),
   ('ENV_REVIEW','The Committee advises parties about application of environmental impact assessment procedures.',None,'environmental impact assessment procedures'),
  ],
  page_hints=[(1,18)]),
 'ENV_RAMSAR_1971': dict(
  pdf='ramsar_1971.pdf',org='Ramsar Conference',date='1971-02-03',
  url='https://www.env.go.jp/nature/ramsar/conv/ramsa/1971/final_act_ramsar_conference1971.pdf',prefix='RAM',
  items=[
   ('NATIONAL','Each contracting party designates suitable wetlands for the international list.',None,'designate suitable wetlands'),
   ('NATIONAL','The boundaries of listed wetlands must be described and mapped.',None,'delimited on a map'),
   ('CONSERVE','Contracting parties plan for conservation of listed wetlands and wise use of wetlands in their territory.',None,'wise use of wetlands'),
   ('CONSERVE','Contracting parties promote wetlands conservation through nature reserves and wardening.',None,'establishing nature reserves'),
   ('MIGRATORY','Wetland selection gives initial importance to sites significant for waterfowl.',None,'importance to waterfowl'),
   ('MIGRATORY','Parties encourage research and exchange of data about wetlands and fauna.',None,'exchange of data and publications'),
  ],page_hints=[(1,17)]),
 'ENV_BASEL_1989': dict(
  pdf='basel_convention.pdf',org='Basel Convention',date='1989-03-22',
  url='https://www.basel.int/Portals/4/Basel%20Convention/docs/text/BaselConventionText-e.pdf',prefix='BAS',
  items=[
   ('EXPORT','The state of export must notify concerned states in writing of a proposed transboundary movement.',20,'State of export shall notify'),
   ('EXPORT','The notification goes through the competent authority of the state of export.',20,'competent authority of the'),
   ('IMPORT','The state of import responds to a notification in writing.',20,'State of import shall respond'),
   ('IMPORT','Written consent of the state of import is relevant to whether the movement may proceed.',20,'consenting to the'),
   ('TRANSIT','A state of transit participates in the notification/consent procedure for transboundary waste movement.',None,'State of transit'),
   ('TRANSIT','A state of transit responds to notification through the convention procedure.',None,'State of transit'),
  ],page_hints=[(19,22)]),
 'ENV_CITES_1973': dict(
  pdf='cites_1973_original.pdf',org='United Nations Treaty Series',date='1973-03-03',
  url='https://treaties.un.org/doc/Publication/UNTS/Volume%20993/volume-993-I-14537-English.pdf',prefix='CIT',
  items=[
   ('EXPORT','Appendix I specimen exports require a permit under Article III.',4,'export of any specimen'),
   ('EXPORT','A management authority issues export permits under specified conditions.',4,'Management Authority'),
   ('SCIENCE','An exporting-state scientific authority evaluates whether export is detrimental to species survival.',4,'Scientific Authority'),
   ('SCIENCE','Scientific authorities play a role in assessing Appendix II exports.',5,'Scientific Authority'),
   ('IMPORT','Appendix I specimen imports require an import permit under Article III.',4,'import of any specimen'),
   ('IMPORT','Parties must take measures to enforce the Convention and prohibit illegal specimen trade.',8,'enforce the provisions'),
  ],page_hints=[(3,9)]),
}

# Some anchors occur in separate articles; search within appropriate range and prefer
# a page matching the desired heading or supplied page; never fabricate missing evidence.
def locate(pages, anchor, page, limits):
    indices = [page-1] if page else list(range(limits[0]-1, limits[1]))
    needle = re.compile(re.escape(anchor).replace(r'\ ',r'\s+'), re.I)
    for idx in indices:
        normalized = re.sub(r'\s+', ' ', pages[idx])
        m = re.search(re.escape(re.sub(r'\s+',' ',anchor)), normalized, re.I)
        if m:
            start = max(0, m.start()-150)
            end = min(len(normalized), m.end()+530)
            excerpt = normalized[start:end].strip()
            return idx+1, excerpt
    raise ValueError(f'Could not verify anchor {anchor!r} on PDF page {page or limits}')

# Preflight extracts all passages BEFORE touching the research database.
staged = []
for sid, cfg in CASES.items():
    path=ROOT/cfg['pdf']
    if not path.is_file(): raise FileNotFoundError(path)
    pages=[p.extract_text() or '' for p in PdfReader(path).pages]
    for n, (stakeholder, claim, page, anchor) in enumerate(cfg['items'],1):
        pno, excerpt=locate(pages,anchor,page,cfg['page_hints'][0])
        if len(excerpt)<60: raise ValueError(f'Short excerpt: {sid} item {n}')
        staged.append((sid,cfg,n,stakeholder,claim,pno,excerpt))
print(f'PREFLIGHT: {len(staged)} provisional excerpts located across {len(CASES)} PDFs.')

db=Database(); dm=DocumentManager(db); cm=ChecklistManager(db)
for sid, cfg in CASES.items():
    scenario=db.row('SELECT * FROM scenarios WHERE id=? AND version=1',(sid,))
    assert scenario and scenario['status']=='draft', f'{sid} must be a draft v1'
    roster={r['id'] for r in db.rows('SELECT id FROM stakeholders WHERE scenario_id=? AND scenario_version=1',(sid,))}
    assert all(x[0] in roster for x in cfg['items']),f'{sid} stakeholder IDs mismatch'
    cl=db.row('SELECT version,status FROM checklists WHERE scenario_id=? AND scenario_version=1 ORDER BY version DESC LIMIT 1',(sid,))
    cv=cl['version'] if cl else cm.create(sid,1)
    assert not cl or cl['status']=='draft',f'{sid} checklist not editable'
    for _, _, n, stakeholder, claim, pno, excerpt in (x for x in staged if x[0]==sid):
        doc_id=f'DOC_{cfg["prefix"]}_REVIEW_{n:02d}'
        item_id=f'{cfg["prefix"]}_{n:02d}'
        target=STAGE/f'{doc_id}.txt'
        body=f'ORIGINAL PDF: {cfg["pdf"]}\nPDF PAGE: {pno}\nPROVISIONAL EXCERPT (human review needed):\n{excerpt}\n'
        if not target.exists(): target.write_text(body,encoding='utf-8')
        existing=db.row('SELECT id FROM documents WHERE id=?',(doc_id,))
        if not existing:
            dm.add(sid,1,target,dict(id=doc_id,title=f'Candidate source excerpt {cfg["prefix"]} {n:02d} PDF p.{pno}',
                     original_date=cfg['date'],source_org=cfg['org'],original_url=cfg['url'],
                     stakeholder_tags=[stakeholder],authorization_confirmed=True,validation_status='pending'))
        passages=db.rows('SELECT id FROM passages WHERE document_id=? ORDER BY ordinal',(doc_id,))
        assert len(passages)>=1,doc_id
        if not db.row('SELECT item_id FROM checklist_items WHERE item_id=?',(item_id,)):
            cm.add_item(sid,1,cv,dict(item_id=item_id,stakeholder_id=stakeholder,
                         documented_position=claim,passage_ids=[p['id'] for p in passages],review_status='draft'))
    print(f'{sid}: 6 draft checklist items, evidence pending review')
print('DONE. No evidence approved; no checklists frozen; no GPU jobs submitted.')
