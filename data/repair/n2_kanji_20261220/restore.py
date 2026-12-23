#!/usr/bin/env python3
"""Re-apply the 2026-12-20 'Japanese Missing N2' clean-up after an AnkiWeb
download overwrites the local collection.

What it re-applies (from restore_plan.json, diff of the pre-edit backup vs the
edited collection):
  * 46 deletions  — 40 hiragana-only N2 notes whose kanji word was already in
                    the Japanese deck + 6 more whose kanji note existed
                    under a different furigana reading
  * 41 field edits — 36 hiragana -> kanji expression upgrades (Reading and
                    Furigana regenerated), 4 Japanese-deck furigana fixes
                    (見す見す / 叩きのめす / 連む / 燻る) and 連む's meaning,
                    plus 行く行く's meaning/nuance.

Idempotent: a note that is already in its 'after' state is left alone; a note
that is neither in its 'before' nor 'after' state is reported and skipped.

Scheduling data on the cards is NOT touched.  Anki must be closed.
"""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLAN = json.loads((HERE / 'restore_plan.json').read_text())
COLL = sys.argv[1] if len(sys.argv) > 1 else '/home/ben/snap/anki-desktop/common/User 1/collection.anki2'
BAKDIR = Path('/home/ben/dev/sino-korean/backups')

if subprocess.run(['pgrep', '-x', 'anki'], capture_output=True).returncode == 0:
    sys.exit('Anki is running — close it first (the edit needs the collection closed).')

stamp = time.strftime('%Y%m%d_%H%M%S')
bak = BAKDIR / f'collection_prerestore_{stamp}.anki2'
shutil.copy2(COLL, bak)
print('backup:', bak)

con = sqlite3.connect(COLL)
con.create_collation('unicase', lambda a, b: (a > b) - (a < b))
now = int(time.time())

deleted_now = 0
skipped_deleted = 0
mismatch = []
for item in PLAN['deleted']:
    nid = item['nid']
    row = con.execute('SELECT flds FROM notes WHERE id=?', (nid,)).fetchone()
    if row is None:
        skipped_deleted += 1
        continue
    if row[0] != item['before']:
        mismatch.append(('delete', nid, row[0].split('\x1f')[0]))
        continue
    nusn = con.execute('SELECT usn FROM notes WHERE id=?', (nid,)).fetchone()[0]
    for cid, cusn in con.execute('SELECT id, usn FROM cards WHERE nid=?', (nid,)).fetchall():
        con.execute('INSERT OR IGNORE INTO graves (oid, type, usn) VALUES (?, 0, ?)',
                    (cid, cusn if cusn >= 0 else nusn))
    con.execute('INSERT OR IGNORE INTO graves (oid, type, usn) VALUES (?, 1, ?)',
                (nid, nusn if nusn >= 0 else -1))
    con.execute('DELETE FROM cards WHERE nid=?', (nid,))
    con.execute('DELETE FROM notes WHERE id=?', (nid,))
    deleted_now += 1

updated = 0
skipped_updated = 0
for item in PLAN['updates']:
    nid = item['nid']
    row = con.execute('SELECT flds FROM notes WHERE id=?', (nid,)).fetchone()
    if row is None:
        mismatch.append(('update-missing', nid, '?'))
        continue
    if row[0] == item['after']:
        skipped_updated += 1
        continue
    if row[0] != item['before']:
        mismatch.append(('update-content', nid, row[0].split('\x1f')[0]))
        continue
    con.execute('UPDATE notes SET flds=?, mod=?, usn=-1 WHERE id=?',
                (item['after'], now, nid))
    updated += 1

con.execute('UPDATE col SET mod=?', (now,))
con.commit()
con.execute('REINDEX')
con.commit()
ic = con.execute('PRAGMA integrity_check').fetchall()
con.close()

print(f'deletions applied: {deleted_now} (already gone: {skipped_deleted})')
print(f'updates applied:   {updated} (already current: {skipped_updated})')
if mismatch:
    print('NEEDS A LOOK (skipped):')
    for m in mismatch:
        print('  ', m)
print('integrity:', ic)
