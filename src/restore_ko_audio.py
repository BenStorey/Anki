#!/usr/bin/env python3
"""Restore KO Audio fields (f3) from the pre-apply backup.

The buggy first apply replaced f3 with a sentence; the offset-fix run then
cleared it to empty, losing the original [sound:...] refs (830 notes).
This restores them word-by-word from the backup extract.
"""
import json
import sqlite3
import sys
from pathlib import Path

COLLECTION = Path('/home/ben/snap/anki-desktop/common/User 1/collection.anki2')
KO_VOCAB_MID = 1738228000
audio = json.load(open(Path('/home/ben/dev/sino-korean/output/ko_audio_restore.json')))


def main():
    try:
        con = sqlite3.connect(str(COLLECTION), timeout=3)
        con.execute('BEGIN IMMEDIATE')
        con.execute('ROLLBACK')
        con.close()
    except Exception as e:
        sys.exit(f'ABORT: collection locked ({e})')

    con = sqlite3.connect(str(COLLECTION))
    con.create_collation('unicase', lambda a, b: (a > b) - (a < b))
    cur = con.cursor()
    restored = 0
    for (nid, flds) in cur.execute(
            'SELECT id, flds FROM notes WHERE mid = ?', (KO_VOCAB_MID,)).fetchall():
        p = flds.split('\x1f')
        word = p[0].strip()
        ref = audio.get(word)
        if not ref:
            continue
        while len(p) < 4:
            p.append('')
        if p[3].strip() == ref:
            continue  # already correct
        p[3] = ref
        cur.execute('UPDATE notes SET flds = ?, usn = -1 WHERE id = ?',
                    ('\x1f'.join(p[:15]), nid))
        restored += 1
    con.commit()
    con.close()
    print(f'audio restored: {restored}')


if __name__ == '__main__':
    main()
