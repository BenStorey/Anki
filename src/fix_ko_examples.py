#!/usr/bin/env python3
"""Normalise the Korean deck's example trios (fields 6..14).

Some notes carry leftover formatting from the generation prompts:
    "1. 눈이 와요." / "(ja) 雪が降ります。" / "(en) It's snowing."
    "1. 주말에 집을 청소해요. | 週末に家を掃除します。 | I clean the house on weekends."
    "1. 몇 학년이에요? — 何年生ですか？ — What school year are you in?"

This strips numbering/labels/dash prefixes and splits pipe/em-dash crammed
lines back into the 9 Example1..3 (KO/JA/EN) fields.  Formatting only —
the sentence text itself is not rewritten.

Usage: python3 src/fix_ko_examples.py [--apply]
"""
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import cover_new_cards as m

MID = 1738228000
NUM = re.compile(r'^\s*\d+\.\s*')
LABEL = re.compile(r'^\s*(\((?:ja|en|ko|jp)\)|（(?:ja|en|ko|jp)）|—|―|-)\s*', re.I)
SPLIT = re.compile(r'\s+\|\s+|\s+—\s+|\s+―\s+')


def clean(x):
    x = NUM.sub('', x.strip())
    x = LABEL.sub('', x).strip()
    return x


def normalise(exs):
    """Return (new_exs, changed, err) for a note's 9 example fields."""
    orig = list(exs)
    # only notes that actually carry leftover prefixes need touching; a "—"
    # inside dialogue text (별말씀) is content, not a separator.
    if not any(NUM.match(x) or LABEL.match(x) for x in exs):
        return orig, False, ''
    vals = [clean(x) for x in exs]
    flat = []
    for v in vals:
        if v:
            flat.extend(p.strip() for p in SPLIT.split(v) if p.strip())
    if len(flat) == 9:
        new = flat
    elif len(flat) == len([v for v in vals if v.strip()]):
        # no compound splits: just the cleaned values in place
        new = vals
    else:
        return orig, False, f'flat={len(flat)}'
    if new != orig:
        return new, True, ''
    return orig, False, ''


def main():
    con = m.open_snapshot()
    con.create_collation('unicase', m.unicase)
    todo = []
    for nid, flds in con.execute('select id, flds from notes where mid=?', (MID,)):
        f = flds.split(chr(31))
        new, changed, err = normalise(f[6:15])
        if err:
            print('SKIP', f[0], err)
        if changed:
            todo.append((nid, f[0], f, new))
    con.close()
    print('notes needing example cleanup:', len(todo))

    # sanity on a sample
    for nid, word, f, new in todo[:3]:
        print(' ', word, '->', [x[:28] for x in new])

    if '--apply' not in sys.argv:
        return
    m.check_anki_closed()
    m.make_backup()
    conn = m.sqlite3.connect(str(m.COLLECTION))
    conn.create_collation('unicase', m.unicase)
    now = int(time.time())
    conn.execute('BEGIN')
    for nid, word, f, new in todo:
        f[6:15] = new
        conn.execute('UPDATE notes SET flds=?, mod=?, usn=-1 WHERE id=?',
                     (chr(31).join(f), now, nid))
        conn.execute('UPDATE cards SET mod=?, usn=-1 WHERE nid=?', (now, nid))
    conn.execute('UPDATE col SET mod=?', (now,))
    conn.commit()
    conn.close()
    print('applied to', len(todo), 'notes')


if __name__ == '__main__':
    main()
