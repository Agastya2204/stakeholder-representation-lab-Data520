#!/usr/bin/env python3
"""Consolidate duplicate draft treaty articles without touching the Montreal pilot.
Usage: python data520_dedupe_evidence.py --apply
Run only from ~/data520_project/rag, after reviewing the dry-run summary.
"""
import argparse
import datetime as dt
import json
import sqlite3
from collections import defaultdict
from pathlib import Path

DRAFTS = {
    'ENV_ANTARCTIC_1991', 'ENV_BASEL_1989', 'ENV_CITES_1973', 'ENV_RAMSAR_1971'
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--apply', action='store_true', help='Make a backed-up, transactional update')
    args = parser.parse_args()
    dbpath = Path('research_data/research.sqlite3')
    if not dbpath.is_file():
        raise SystemExit(f'Missing database: {dbpath}. Run from ~/data520_project/rag')
    conn = sqlite3.connect(str(dbpath), timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        scenarios = {r['id']: r['status'] for r in conn.execute(
            'SELECT id, status FROM scenarios WHERE version=1'
        )}
        for sid in DRAFTS:
            if scenarios.get(sid) != 'draft':
                raise RuntimeError(f'Refusing: {sid} must remain a draft; got {scenarios.get(sid)!r}')
        plans = []
        for sid in sorted(DRAFTS):
            docs = conn.execute('''SELECT id, content_hash, extracted_text FROM documents
                WHERE scenario_id=? AND scenario_version=1 ORDER BY id''', (sid,)).fetchall()
            if len(docs) != 6:
                raise RuntimeError(f'Refusing: unexpected document count for {sid}: {len(docs)} (expected 6)')
            groups = defaultdict(list)
            for row in docs:
                groups[row['content_hash']].append(row)
            for content_hash, members in groups.items():
                keeper = members[0]
                for redundant in members[1:]:
                    if redundant['extracted_text'] != keeper['extracted_text']:
                        raise RuntimeError(f'Hash collision/content mismatch: {keeper["id"]} {redundant["id"]}')
                    keep_passages = conn.execute('SELECT ordinal,id,text,page_number,start_offset,end_offset FROM passages WHERE document_id=? ORDER BY ordinal', (keeper['id'],)).fetchall()
                    dup_passages = conn.execute('SELECT ordinal,id,text,page_number,start_offset,end_offset FROM passages WHERE document_id=? ORDER BY ordinal', (redundant['id'],)).fetchall()
                    if len(keep_passages) != len(dup_passages) or not keep_passages:
                        raise RuntimeError(f'Passage count mismatch: {keeper["id"]}, {redundant["id"]}')
                    remap = {}
                    for a,b in zip(keep_passages,dup_passages):
                        if (a['ordinal'],a['text'],a['page_number'],a['start_offset'],a['end_offset']) != (b['ordinal'],b['text'],b['page_number'],b['start_offset'],b['end_offset']):
                            raise RuntimeError(f'Passage mismatch: {keeper["id"]}, {redundant["id"]}')
                        remap[b['id']] = a['id']
                    plans.append((sid, keeper['id'], redundant['id'], remap))
        print('=== DUPLICATE ARTICLE AUDIT ===')
        for sid in sorted(DRAFTS):
            ds = conn.execute('SELECT content_hash FROM documents WHERE scenario_id=? AND scenario_version=1', (sid,)).fetchall()
            print(f'{sid}: {len(ds)} document records, {len(set(x["content_hash"] for x in ds))} unique articles')
        print(f'Duplicate documents to consolidate: {len(plans)}')
        print('Pilot and existing experiment results: NOT MODIFIED')
        if not args.apply:
            print('DRY RUN only. To make the repair, rerun with --apply.')
            return
        if not plans:
            print('No duplicates to remove. No changes made.')
            return
        stamp = dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        backup = Path('research_data/backups') / f'before_dedupe_{stamp}.sqlite3'
        backup.parent.mkdir(parents=True, exist_ok=True)
        if backup.exists():
            raise RuntimeError(f'Backup already exists: {backup}')
        with sqlite3.connect(str(backup)) as dest:
            conn.backup(dest)
        print('Database backed up to:', backup)
        rename = {}
        for sid, keep, dup, mapping in plans:
            rename.update(mapping)
        conn.execute('BEGIN IMMEDIATE')
        try:
            items = conn.execute('''SELECT item_id, passage_ids FROM checklist_items
                 WHERE scenario_id IN (?,?,?,?)''', tuple(sorted(DRAFTS))).fetchall()
            revised = 0
            for item in items:
                original = json.loads(item['passage_ids'])
                new = list(dict.fromkeys(rename.get(x,x) for x in original))
                if new != original:
                    conn.execute('UPDATE checklist_items SET passage_ids=? WHERE item_id=?', (json.dumps(new),item['item_id']))
                    revised += 1
            for sid,keep,dup,mapping in plans:
                conn.execute('DELETE FROM passages WHERE document_id=?', (dup,))
                conn.execute('DELETE FROM documents WHERE id=?', (dup,))
            for sid in sorted(DRAFTS):
                docs = conn.execute('SELECT COUNT(*) n, COUNT(DISTINCT content_hash) unique_n FROM documents WHERE scenario_id=? AND scenario_version=1', (sid,)).fetchone()
                if docs['n']!=docs['unique_n']:
                    raise RuntimeError(f'Duplicates still remain in {sid}')
                for item in conn.execute('SELECT item_id,passage_ids FROM checklist_items WHERE scenario_id=?', (sid,)):
                    refs=json.loads(item['passage_ids'])
                    if not refs:
                        raise RuntimeError(f'No citations in {item["item_id"]}')
                    for pid in refs:
                        found=conn.execute('''SELECT 1 FROM passages p JOIN documents d ON p.document_id=d.id
                            WHERE p.id=? AND d.scenario_id=? AND d.scenario_version=1''',(pid,sid)).fetchone()
                        if found is None:
                            raise RuntimeError(f'Broken citation in {item["item_id"]}: {pid}')
            status=conn.execute('SELECT status FROM scenarios WHERE id=?',('ENV_MONTREAL_DELEGATIONS',)).fetchone()
            if not status or status['status']!='frozen':
                raise RuntimeError('Pilot status changed unexpectedly')
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        print(f'SUCCESS: {len(plans)} redundant documents consolidated; {revised} checklist items relinked.')
        print('All remaining draft evidence links verified. No draft evidence approved/frozen.')
        print('Raw source PDFs and uploaded archival copies have NOT been deleted.')
        print('NEXT: verify historic Basel wording and final Montreal evidence before freezing.')
    finally:
        conn.close()


if __name__ == '__main__':
    main()
