#!/usr/bin/env python3
"""JP deck strict-split, round 2 (Ben found stragglers: 私の給料は歩合です
etc — 9-char sentences missed by the len>=10 threshold).

Final rule:
  sentence := ends 。？！
              OR (len>=8 AND has topic/object particle AND ends with a
                  sentence-final form OR one of かよねなわぞさ)
  term     := everything else, plus term-marker notes (～/文法/Grammar/＝
              /<br>/・ variant lists) are ALWAYS terms.

Moves card-level (usn=-1), tags moved notes, backup first, REINDEX after.
Reusable: run again any time to sweep stragglers (it only moves
misfiled cards; correctly-placed ones are untouched).
"""
import re
import shutil
import sqlite3
import sys
import time

COL = '/home/ben/snap/anki-desktop/common/User 1/collection.anki2'
JP, SENT = 1355152451702, 1787708123456
TAG = 'deck-split-2026-12'
SENT_FINAL = ('です', 'だ', 'である', 'ます', 'ました', 'ません', 'ましょう',
              'ない', 'だろう', 'まい', 'たい', 'でる')


def is_term(p):
    return any(m in p for m in ('～', '〜', '文法', 'Grammar', '＝', '=',
                                '<br>', 'grammar', 'ー＞', '→', '　・　'))


def classify(f0):
    p = re.sub(r'\[[^\]]*\]', '', f0)
    p = re.sub(r'<[^>]+>', '', p).replace('&nbsp;', '').strip()
    if p.endswith(('。', '？', '！')):
        return 'sentence'
    if is_term(p):
        return 'word'
    if len(p) >= 8 and re.search(r'(?<![年月々])は|を|には|では|も|が|から|まで|より', p):
        if p.endswith(SENT_FINAL) or p[-1] in 'かよねなわぞさ':
            return 'sentence'
    return 'word'


def main():
    bak = (f'/home/ben/dev/sino-korean/backups/'
           f'collection_presplit2_{time.strftime("%Y%m%d_%H%M%S")}.anki2')
    shutil.copy(COL, bak)
    print('backup:', bak)

    con = sqlite3.connect(COL)
    con.create_collation('unicase', lambda a, b: (a > b) - (a < b))
    rows = con.execute('''SELECT n.id, n.flds, c.id FROM notes n
        JOIN cards c ON c.nid=n.id WHERE n.mid=1738229000''').fetchall()

    moved_s = moved_w = 0
    t0 = int(time.time())
    seen = set()
    for nid, flds, cid in rows:
        kind = classify(flds.split('\x1f')[0].strip())
        did = con.execute('SELECT did FROM cards WHERE id=?',
                          (cid,)).fetchone()[0]
        wrong = (did == JP and kind == 'sentence') or \
                (did == SENT and kind == 'word')
        if not wrong:
            continue
        target = SENT if did == JP else JP
        con.execute('UPDATE cards SET did=?, usn=-1, mod=? WHERE id=?',
                    (target, t0, cid))
        if did == JP:
            moved_s += 1
        else:
            moved_w += 1
        if nid not in seen:
            tags = con.execute('SELECT tags FROM notes WHERE id=?',
                               (nid,)).fetchone()[0]
            if TAG not in tags:
                con.execute('UPDATE notes SET tags=?, usn=-1 WHERE id=?',
                            ((tags + ' ' + TAG).strip(), nid))
            seen.add(nid)
    con.commit()
    print(f'moved: {moved_s} sentences → Sentences, {moved_w} terms → Japanese')

    # post counts
    counts = {}
    for nid, flds, cid in rows:
        kind = classify(flds.split('\x1f')[0].strip())
        did = con.execute('SELECT did FROM cards WHERE id=?',
                          (cid,)).fetchone()[0]
        key = 'Japanese' if did == JP else 'Sentences'
        counts.setdefault(key, {}).setdefault(kind, 0)
        counts[key][kind] += 1
    for deck in ('Japanese', 'Sentences'):
        w = counts.get(deck, {}).get('word', 0)
        s = counts.get(deck, {}).get('sentence', 0)
        print(f'{deck}: {w} terms, {s} sentences')

    con.execute('REINDEX idx_notetypes_name')
    con.execute('REINDEX tags')
    con.commit()
    ic = con.execute('PRAGMA integrity_check').fetchall()
    print('integrity:', ic)
    con.close()


if __name__ == '__main__':
    if '--dry-run' in sys.argv:
        # report what WOULD move, no writes
        import tempfile
        src = sqlite3.connect(COL)
        dst = sqlite3.connect(':memory:')
        src.backup(dst)
        src.close()
        con = dst
        con.create_collation('unicase', lambda a, b: (a > b) - (a < b))
        rows = con.execute('''SELECT n.id, n.flds, c.did FROM notes n
            JOIN cards c ON c.nid=n.id WHERE n.mid=1738229000''').fetchall()
        s = w = 0
        for nid, flds, did in rows:
            k = classify(flds.split('\x1f')[0].strip())
            if did == JP and k == 'sentence':
                s += 1
            elif did == SENT and k == 'word':
                w += 1
        print(f'dry run: {s} sentences → Sentences, {w} terms → Japanese')
        con.close()
        sys.exit(0)
    main()
