import time

COL = '/home/ben/snap/anki-desktop/common/User 1/collection.anki2'
JP, SENT = 1355152451702, 1787708123456
TAG = 'deck-split-2026-12'


def is_term(p):
    return any(m in p for m in ('～', '〜', '文法', 'Grammar', '＝', '=',
                                '<br>', 'grammar', 'ー＞', '→', '　・　', '＊'))


def classify(f0):
    """Sentence-first rule (round 3): Japanese mined expressions are
    almost always sentences; terms are the marked/short exceptions.
    Round 3 exists because Ben caught copula/past-tense stragglers
    (私の給料は歩合です etc) that the sentence-final-tail list kept
    missing — a tail list can never enumerate every Japanese sentence
    ending, so we classify sentence-first instead."""
    import re as _re
    p = _re.sub(r'\[[^\]]*\]', '', f0)
    p = _re.sub(r'<[^>]+>', '', p).replace('&nbsp;', '').strip()
    if p.endswith(('。', '？', '！')) or ('、' in p and len(p) >= 14):
        return 'sentence'
    if is_term(p):
        return 'word'
    if len(p) >= 10 and _re.search(r'は|を|が|に|で|も|から|まで|より', p):
        return 'sentence'
    return 'word'


def main():
    bak = (f'/home/ben/dev/sino-korean/backups/'
           f'collection_presplit3_{time.strftime("%Y%m%d_%H%M%S")}.anki2')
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
    import shutil
    import sqlite3
    import sys

    if '--dry-run' in sys.argv:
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
