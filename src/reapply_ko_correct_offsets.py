#!/usr/bin/env python3
"""Re-apply Korean examples with CORRECT field offsets.

The original KO writer used base = 3 + 3*(i-1) → trio1 landed in
f3(Audio)/f4(Number)/f5(Nuance) instead of f6/f7/f8. This shifts every
trio down by 3 fields. Fix: clear f3/f4/f5 (restore Audio=[sound:...] or
empty, Number, Nuance) and write the trios at f6-f14.
"""
import re
import shutil
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, '/home/ben/dev/sino-korean/src')
from apply_all_fixes import parse_ko_trios, AGGR, REPAIR, KO_VOCAB_MID

COLLECTION = Path('/home/ben/snap/anki-desktop/common/User 1/collection.anki2')


def main():
    try:
        con = sqlite3.connect(str(COLLECTION), timeout=3)
        con.execute('BEGIN IMMEDIATE')
        con.execute('ROLLBACK')
        con.close()
    except Exception as e:
        sys.exit(f'ABORT: collection locked ({e}) — close Anki')

    # backup first
    stamp = time.strftime('%Y%m%d_%H%M%S')
    backup = Path(f'/home/ben/dev/sino-korean/backups/'
                  f'collection_pre_kofix_{stamp}.anki2')
    src = sqlite3.connect(f'file:{COLLECTION}?mode=ro', uri=True)
    src.create_collation('unicase', lambda a, b: (a > b) - (a < b))
    dst = sqlite3.connect(str(backup))
    src.backup(dst)
    dst.close()
    src.close()
    print(f'backup: {backup}')

    con = sqlite3.connect(str(COLLECTION))
    con.create_collation('unicase', lambda a, b: (a > b) - (a < b))
    cur = con.cursor()
    trios = parse_ko_trios(REPAIR / 'ko_examples')
    print(f'parsed trios: {len(trios)}')

    fixed = no_data = 0
    for (nid, flds) in cur.execute(
            'SELECT id, flds FROM notes WHERE mid = ?', (KO_VOCAB_MID,)).fetchall():
        p = flds.split('\x1f')
        word = AGGR(p[0])
        t = trios.get(word)
        # condition: f3 contains a KO sentence (the bug signature), or f6
        # already has the correct data (idempotent skip)
        f3_is_sentence = (len(p) > 3 and p[3].strip()
                          and not p[3].strip().startswith('[sound:'))
        if not f3_is_sentence and len(p) > 8 and p[6].strip():
            continue  # already correct
        if not t:
            no_data += 1
            continue
        # restore correct layout:
        # f3 Audio: keep existing [sound:...] if present, else empty
        old_audio = p[3] if (len(p) > 3
                             and p[3].strip().startswith('[sound:')) else ''
        p[3] = old_audio
        while len(p) < 4:
            p.append('')
        p[4] = ''   # Number
        p[5] = ''   # Nuance
        while len(p) < 6:
            p.append('')
        for i in (1, 2, 3):
            base = 3 + 3 * i  # trio1 → f6, trio2 → f9, trio3 → f12
            for j, k in enumerate(('ko', 'ja', 'en')):
                idx = base + j
                while len(p) <= idx:
                    p.append('')
                p[idx] = t.get(f'{k}{i}', '')
        new_flds = '\x1f'.join(p[:15])
        cur.execute('UPDATE notes SET flds = ?, usn = -1 WHERE id = ?',
                    (new_flds, nid))
        fixed += 1
    con.commit()
    con.close()
    print(f'fixed: {fixed} | no trio data: {no_data}')


if __name__ == '__main__':
    main()
