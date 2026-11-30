#!/usr/bin/env python3
"""Move sentence-length JP bug-victim notes to 'Japanese (Old)'.

The 3,475 notes damaged by 61_migrate_main.py's substring-meaning bug split
into:
  - expression > 6 chars = mined sentences → move to 'Japanese (Old)'
    (Ben: "I'm quite happy for us to just ignore them")
  - expression <= 6 chars = real words → STAY (queued for regeneration)

Safety: Anki-closed guard, collection backup, dry-run mode, exact victim-id
list from the audit (sino-korean/output/jp_substr_victim_ids.json).
"""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

COLLECTION = Path('/home/ben/snap/anki-desktop/common/User 1/collection.anki2')
BACKUP_DIR = Path('/home/ben/dev/sino-korean/backups')
VICTIMS = Path('/home/ben/dev/sino-korean/output/jp_substr_victim_ids.json')
TARGET_DECK = 'Japanese (Old)'
SOURCE_MID = 1738229000  # JP Enhanced notetype
MAX_WORD_LEN = 6


def check_anki_closed():
    for proc in ('anki', 'anki-qt', 'anki-desktop'):
        r = subprocess.run(['pgrep', '-x', proc], capture_output=True, text=True)
        if r.stdout.strip():
            sys.exit(f'ABORT: Anki ({proc}) is running')


def make_backup():
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime('%Y%m%d_%H%M%S')
    backup = BACKUP_DIR / f'collection_pre_jpsentence_move_{stamp}.anki2'
    src = sqlite3.connect(f'file:{COLLECTION}?mode=ro', uri=True)
    src.create_collation('unicase', lambda a, b: (a > b) - (a < b))
    dst = sqlite3.connect(str(backup))
    src.backup(dst)
    dst.close()
    src.close()
    print(f'backup: {backup}')
    return backup


def main():
    dry = '--dry-run' in sys.argv
    check_anki_closed()
    victim_ids = set(json.load(open(VICTIMS)))
    print(f'{len(victim_ids)} victim notes loaded')

    if not dry:
        make_backup()

    con = sqlite3.connect(str(COLLECTION))
    con.create_collation('unicase', lambda a, b: (a > b) - (a < b))

    # target deck id (resolve by name; create if missing)
    row = con.execute('SELECT id FROM decks WHERE name = ?', (TARGET_DECK,)).fetchone()
    if row:
        target_did = row[0]
    else:
        print(f'creating deck: {TARGET_DECK}')
        now = int(time.time() * 1000)
        target_did = now
        # use the same config/deck config as other JP decks (grab from Japanese)
        jp = con.execute("SELECT deck_config_id FROM decks WHERE name='Japanese'").fetchone()
        cfg = jp[0] if jp else con.execute('SELECT deck_config_id FROM decks LIMIT 1').fetchone()[0]
        con.execute(
            'INSERT INTO decks (id, name, deck_config_id, props) VALUES (?,?,?,?)',
            (target_did, TARGET_DECK, cfg, '{}'))
        con.commit()

    moved = stayed = missing = wrong_type = 0
    for nid in sorted(victim_ids):
        row = con.execute(
            'SELECT c.id, c.did, n.flds, n.mid FROM cards c '
            'JOIN notes n ON c.nid = n.id WHERE n.id = ?', (nid,)).fetchone()
        if row is None:
            missing += 1
            continue
        cid, did, flds, mid = row
        if mid != SOURCE_MID:
            wrong_type += 1
            continue
        if did == target_did:
            stayed += 1  # already moved (rerun idempotency)
            continue
        expr = flds.split('\x1f')[0].strip()
        if len(expr) > MAX_WORD_LEN:
            if not dry:
                con.execute('UPDATE cards SET did = ?, usn = -1 WHERE id = ?',
                            (target_did, cid))
            moved += 1
        else:
            stayed += 1
    con.commit()
    con.close()

    print(f'{"[DRY] " if dry else ""}moved: {moved} | stayed (short words): {stayed} '
          f'| missing: {missing} | other-notetype: {wrong_type}')
    if not dry:
        print('done — cards moved; note usn set to -1 so Anki syncs the change')


if __name__ == '__main__':
    main()
