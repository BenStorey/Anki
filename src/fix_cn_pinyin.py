#!/usr/bin/env python3
"""Regenerate the Pinyin field of Chinese Enhanced notes that carry Pleco HTML.

Some notes (1,893) have pinyin like:
    <span class="tone4">sù</span> <span class="tone4">sòng</span><!--su song-->
which renders as markup in the Pinyin field.  Rather than strip the old
markup out, the pinyin is regenerated from the Expression with pypinyin
(dominant deck style: no spaces between syllables).

Usage: python3 src/fix_cn_pinyin.py [--apply] [--validate]
"""
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import cover_new_cards as m
from pypinyin import pinyin, Style

MID = 1787807921282
HTML = re.compile(r'<[^>]+>|<!--.*?-->', re.S)


def gen(word):
    return ''.join(x[0] for x in pinyin(word, style=Style.TONE))


def main():
    con = m.open_snapshot()
    con.create_collation('unicase', m.unicase)
    todo = []
    for nid, flds in con.execute('select id, flds from notes where mid=?', (MID,)):
        f = flds.split(chr(31))
        if '<' in f[2] or '<!--' in f[2]:
            new = gen(f[0])
            todo.append((nid, f[0], f[2], new, f))
    con.close()
    print('CN notes with HTML pinyin:', len(todo))
    if '--validate' in sys.argv:
        mism = []
        for nid, word, old, new, f in todo:
            old_plain = re.sub(r'\s+', '', HTML.sub('', old))
            if old_plain != new:
                mism.append((word, old_plain, new))
        print('mismatch vs extracted old text:', len(mism))
        for w, a, b in mism[:30]:
            print('  ', w, '| old:', a, '| new:', b)
        return
    for nid, word, old, new, f in todo[:3]:
        print(' ', word, '->', new)
    if '--apply' not in sys.argv:
        return
    m.check_anki_closed()
    m.make_backup()
    conn = m.sqlite3.connect(str(m.COLLECTION))
    conn.create_collation('unicase', m.unicase)
    now = int(time.time())
    conn.execute('BEGIN')
    for nid, word, old, new, f in todo:
        f[2] = new
        conn.execute('UPDATE notes SET flds=?, mod=?, usn=-1 WHERE id=?',
                     (chr(31).join(f), now, nid))
        conn.execute('UPDATE cards SET mod=?, usn=-1 WHERE nid=?', (now, nid))
    conn.execute('UPDATE col SET mod=?', (now,))
    conn.commit()
    conn.close()
    print('applied to', len(todo), 'notes')


if __name__ == '__main__':
    main()
