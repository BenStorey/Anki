"""Apply the regenerated JA translations into the Korean Vocab notes.

Reads data/repair/ko_ja_fix/*.txt (===sentence: KO=== / Translation: JA),
matches against the notes whose f7 held a duplicate KO sentence, and writes
the JA translation into f7. Idempotent; Anki-closed guarded.
"""
import json
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path('/home/ben/dev/sino-korean')
COLLECTION = Path('/home/ben/snap/anki-desktop/common/User 1/collection.anki2')
KO_VOCAB_MID = 1738228000
NORM = lambda s: re.sub(r'\s+', '', s)


def main():
    try:
        con = sqlite3.connect(str(COLLECTION), timeout=3)
        con.execute('BEGIN IMMEDIATE')
        con.execute('ROLLBACK')
        con.close()
    except Exception as e:
        sys.exit(f'ABORT: collection locked ({e})')

    # build translation map from all ko_ja_fix outputs
    trans = {}
    for f in sorted((ROOT / 'data/repair/ko_ja_fix').glob('*.txt')):
        text = f.read_text(encoding='utf-8', errors='replace')
        for block in re.split(r'===sentence: ', text)[1:]:
            he = block.find('===')
            if he == -1:
                nl = block.find('\n')
                if nl == -1:
                    continue
                key_raw, body = block[:nl], block[nl + 1:]
            else:
                key_raw, body = block[:he], block[he + 3:]
            m = re.search(r'Translation:\s*(.+)', body)
            if not m:
                continue
            ja = m.group(1).strip()
            if ja:
                trans[NORM(key_raw)] = ja
    print(f'translation map: {len(trans)} entries')

    con = sqlite3.connect(str(COLLECTION))
    con.create_collation('unicase', lambda a, b: (a > b) - (a < b))
    cur = con.cursor()
    fixed = no_data = 0
    for (nid, flds) in cur.execute(
            'SELECT id, flds FROM notes WHERE mid = ?', (KO_VOCAB_MID,)).fetchall():
        p = flds.split('\x1f')
        if len(p) < 8 or not p[6].strip():
            continue
        f6, f7 = p[6].strip(), p[7].strip()
        # target: f7 holds hangul (the KO-duplicate defect)
        if not (f7 and any(0xAC00 <= ord(c) <= 0xD7A3 for c in f7)):
            continue
        ja = trans.get(NORM(f6))
        if not ja:
            no_data += 1
            continue
        p[7] = ja
        cur.execute('UPDATE notes SET flds = ?, usn = -1 WHERE id = ?',
                    ('\x1f'.join(p[:15]), nid))
        fixed += 1
    con.commit()
    con.close()
    print(f'JA translations applied: {fixed} | without data: {no_data}')


if __name__ == '__main__':
    main()
