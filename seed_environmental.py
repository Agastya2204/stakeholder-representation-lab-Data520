#!/usr/bin/env python3
"""Idempotently create five draft environmental-policy cases. Never auto-approve evidence."""
from __future__ import annotations
import json
from pathlib import Path
from research.db import Database
from research.managers import ScenarioManager

CASES = [
    dict(id='ENV_MONTREAL_1987',title='Montreal Protocol: early ozone-control implementation (1987)',date='1987-10-01',
      decision='How should participating governments plan initial implementation of the newly adopted 1987 Montreal Protocol, balancing controlled-substance reductions, developing-country provisions and reporting?',
      description='Post-adoption implementation exercise, not a reconstruction of pre-signature diplomacy.',
      context='1987 treaty provisions only. Do not import the 1990 London Amendment, the 1991 Multilateral Fund or later evidence.',
      stakeholders=[('CONTROL','Parties implementing control measures'),('DEVELOP','Eligible developing-country Parties under Article 5'),('REPORT','National authorities responsible for data reporting')],
      source='https://treaties.un.org/doc/Treaties/1989/01/19890101%2003-25%20AM/Ch_XXVII_02_ap.pdf',
      source_label='Original Montreal Protocol (1987); review Articles 2, 5 and 7',
      ideas=[('CONTROL','Determine the initial controls stated in Article 2','Article 2'),('DEVELOP','Identify eligibility and the specified delay in Article 5','Article 5'),('REPORT','Identify annual reporting requirements','Article 7')]),
    dict(id='ENV_BASEL_1989',title='Basel Convention: waste-shipment safeguards (1989)',date='1989-04-01',
      decision='How should an exporting state, importing state and transit state design a notification-and-consent process using the March 1989 convention text?',
      description='Treaty-based post-adoption planning; do not claim the treaty was already in force.',
      context='Adopted 22 March 1989; entered into force in 1992. Limit the exercise to original 1989 provisions, excluding later amendments.',
      stakeholders=[('EXPORT','State of export'),('IMPORT','State of import'),('TRANSIT','State of transit')],
      source='https://www.basel.int/Portals/4/Basel%20Convention/docs/text/BaselConventionText-e.pdf',
      source_label='Basel Convention treaty text; confirm original-1989 wording in Articles 4 and 6',
      ideas=[('EXPORT','Check prior notification duties for transboundary shipment','Article 6'),('IMPORT','Check written response and consent requirements','Article 6'),('TRANSIT','Check transit-state notice and response requirements','Article 6')]),
    dict(id='ENV_ANTARCTIC_1991',title='Antarctic Environmental Protocol: activity review (1991)',date='1991-11-01',
      decision='How should treaty-party coordinators assess proposed scientific and logistical activities using the newly signed 1991 Environmental Protocol?',
      description='Post-signature planning based on the 1991 instrument, not predictions about later enforcement.',
      context='Signed 4 October 1991; entered into force 1998. Exclude later annexes and interpretations unless contemporaneous.',
      stakeholders=[('PARTIES','Antarctic Treaty consultative parties'),('SCIENCE','Scientific-activity planners'),('ENV_REVIEW','Environmental-impact reviewers')],
      source='https://www.ats.aq/e/key-documents.html',
      source_label='Antarctic Treaty Secretariat: original 1991 Environmental Protocol; obtain original text',
      ideas=[('PARTIES','Check environmental principles applicable to activities','Article 3'),('SCIENCE','Check distinction between scientific research and mineral resource activities','Article 7'),('ENV_REVIEW','Check requirements for prior environmental impact assessment','Article 8')]),
    dict(id='ENV_CITES_1973',title='CITES: international wildlife trade permitting (1973)',date='1973-04-01',
      decision='How should a proposed wildlife-trade shipment be evaluated under the newly signed CITES treaty framework?',
      description='Post-signature hypothetical application of treaty language, not a claim that implementation had started.',
      context='Signed 3 March 1973; entered into force in 1975. Verify that sources used reflect original 1973 wording, not the 1979 or 1983 amendments.',
      stakeholders=[('EXPORT','Exporting-country management authority'),('SCIENCE','Scientific authority'),('IMPORT','Importing-country authority')],
      source='https://cites.org/eng/disc/text.php',
      source_label='CITES Secretariat treaty text; verify original pre-amendment provisions for this cutoff',
      ideas=[('EXPORT','Identify exporting authority duties for permits','Articles III-IV'),('SCIENCE','Identify required scientific findings on trade impacts','Articles III-IV'),('IMPORT','Identify permit or certificate review requirements for import','Articles III-IV')]),
    dict(id='ENV_RAMSAR_1971',title='Ramsar Convention: wetland listing and stewardship (1971)',date='1971-03-01',
      decision='How should a government identify wetlands for international listing and plan their conservation under the newly adopted Ramsar Convention?',
      description='Post-adoption planning based on original 1971 text, not later Ramsar guidance.',
      context='Adopted 2 February 1971; entered into force 1975. Original treaty only; no subsequent amendments or modern policy manuals.',
      stakeholders=[('NATIONAL','National government planning wetland listing'),('CONSERVE','Domestic wetlands conservation planners'),('MIGRATORY','Officials coordinating migratory-waterfowl protection')],
      source='https://www.ramsar.org/document/convention-wetlands-text-originally-adopted-1971',
      source_label='Ramsar Secretariat: original treaty adopted in 1971',
      ideas=[('NATIONAL','Identify at least one appropriate wetland for listing','Article 2'),('CONSERVE','Plan conservation and wise use of wetlands','Article 3'),('MIGRATORY','Address international responsibilities for migratory waterfowl','Article 2')]),
]

def main():
    db=Database()
    manager=ScenarioManager(db)
    output=[]
    for case in CASES:
        current=db.row('SELECT version,status FROM scenarios WHERE id=? ORDER BY version DESC LIMIT 1',(case['id'],))
        if current:
            print(f"EXISTS: {case['id']} v{current['version']} ({current['status']}); left untouched")
        else:
            manager.create(dict(id=case['id'],title=case['title'],description=case['description'],
              policy_decision=case['decision'],decision_date=case['date'],historical_context=case['context'],study_role='final',
              stakeholders=[dict(id=key,name=name) for key,name in case['stakeholders']]))
            print(f"CREATED: {case['id']} v1 (DRAFT)")
        output.append({'scenario_id':case['id'],'source_url':case['source'],'source_description':case['source_label'],
                       'decision_date':case['date'], 'candidate_checklist_items_NOT_YET_VERIFIED':[
                           {'stakeholder_id':sid,'candidate_fact_to_verify':statement,'treaty_article_to_inspect':article}
                           for sid,statement,article in case['ideas']]})
    dest=Path('research_data/environmental_source_review.json')
    dest.parent.mkdir(parents=True,exist_ok=True)
    dest.write_text(json.dumps(output,indent=2)+'\n',encoding='utf8')
    print(f"\nSource review checklist saved: {dest}")
    print('All new scenarios remain DRAFT. Add primary source PDFs with DocumentManager or the UI, verify historical dates, approve each document, create passage-linked checklist items, and freeze with independent review before GPU experiments.')

if __name__=='__main__': main()
