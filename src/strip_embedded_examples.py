#!/usr/bin/env python3
"""Strip LLM-embedded example sets from Nuance fields.

Defect found 2026-11-30 (Ben: "everything is stuffed into Nuance_JP a second
time"): 707 JP Enhanced notes had the LLM's extra example sets appended
inside Nuance_JP (f11) after the nuance prose — "Example1: ... Example1_EN:
..." etc. The template then renders those again inside the nuance block.

This strips everything from the first " ExampleN:" / "ExampleN:" marker
onward in f10/f11. Idempotent. Numbered sense-lists (1. ... 2. ...) are
legitimate nuance content and preserved.
"""
import re
import sqlite3
import sys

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
    cleaned = 0
    for (nid, flds) in cur.execute(
            'SELECT id, flds FROM notes WHERE mid = ?',
            (JP_ENHANCED_MID,)).fetchall():
        p = flds.split('\x1f')
        changed = False
        for idx in (10, 11):
            if len(p) <= idx:
                continue
            m = re.search(r'\s*Example\d:', p[idx])
            if m:
                new = p[idx][:m.start()].rstrip()
                if new != p[idx]:
                    p[idx] = new
                    changed = True
        if changed:
            cur.execute('UPDATE notes SET flds = ?, usn = -1 WHERE id = ?',
                        ('\x1f'.join(p[:14]), nid))
            cleaned += 1
    con.commit()
    con.close()
    print(f'embedded-example cleanup: {cleaned} notes')


if __name__ == '__main__':
    main()
