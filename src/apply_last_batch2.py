import hashlib
import re
import secrets
import sqlite3
import sys
import time

sys.path.insert(0, '/home/ben/dev/sino-korean/src')
from apply_last_extra import EXTRA

COLLECTION = '/home/ben/snap/anki-desktop/common/User 1/collection.anki2'
JP_ENHANCED_MID = 1738229000


def main():
    try:
        con = sqlite3.connect(COLLECTION, timeout=3)
        con.execute('BEGIN IMMEDIATE')
        con.execute('ROLLBACK')
        con.close()
    except Exception as e:
        sys.exit(f'ABORT: collection locked ({e})')

    con = sqlite3.connect(COLLECTION)
    con.create_collation('unicase', lambda a, b: (a > b) - (a < b))
    cur = con.cursor()
    fixed = 0
    unmatched = []
    for (nid, flds) in cur.execute(
            "SELECT id, flds FROM notes WHERE mid = ? "
            "AND instr(flds, '(No specific meaning)') > 0",
            (JP_ENHANCED_MID,)).fetchall():
        p = flds.split('\x1f')
        expr = p[0].strip()
        content = None
        for k, v in EXTRA.items():
            kk = re.sub(r'[～~\sA-Za-z]|　', '', k)
            core = re.sub(r'[～~\sA-Za-z]|　', '', expr)
            if kk and (kk in core or core in kk):
                content = v
                break
        if content is None:
            unmatched.append(expr[:40])
            continue
        meaning, nuance_en, nuance_jp = content
        p[1] = meaning
        if len(p) > 10 and not p[10].strip():
            p[10] = nuance_en
        if len(p) > 11 and not p[11].strip():
            p[11] = nuance_jp
        cur.execute('UPDATE notes SET flds = ?, usn = -1 WHERE id = ?',
                    ('\x1f'.join(p), nid))
        fixed += 1
    con.commit()
    con.close()
    print(f'batch-2 hand-fixed: {fixed}')
    if unmatched:
        print('unmatched:', unmatched)


if __name__ == '__main__':
    main()
