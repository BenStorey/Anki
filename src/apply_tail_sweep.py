#!/usr/bin/env python3
"""Apply the tail sweep: 119 word examples + 325 sentence translations.

SAFETY: write-lock probe + backup first. Per-note short connections.

Word-notes (tail tw blocks): examples → f4-f9 (jp_examples slot map),
stay in Japanese.
Sentence-notes (tail ts blocks): translation → f1, junk fields cleared,
cards move to Japanese Sentences.
"""
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path('/home/ben/dev/sino-korean')
COLLECTION = Path('/home/ben/snap/anki-desktop/common/User 1/collection.anki2')
TAIL = ROOT / 'data/repair/tail_sweep'
JP_ENHANCED_MID = 1738229000


def AGGR2(s):
    s = s.split('|')[0]
    s = re.sub(r'\[.*?\]', '', s)
    s = re.sub(r'\s+', '', s)
    s = re.sub(r'[（(].*?[)）]', '', s)
    s = re.sub(r'&nbsp;|<[^>]+>|<br>', '', s)
    s = re.sub(r'[。、！？.!?~〜\-/&＝→]', '', s)
    return s


def check_anki_closed():
    try:
        con = sqlite3.connect(str(COLLECTION), timeout=3)
        con.execute('BEGIN IMMEDIATE')
        con.execute('ROLLBACK')
        con.close()
        print('Anki-closed check ✓')
    except Exception as e:
        sys.exit(f'ABORT: collection locked ({e}) — close Anki')


def make_backup():
    stamp = time.strftime('%Y%m%d_%H%M%S')
    backup = ROOT / 'backups' / f'collection_pre_tailapply_{stamp}.anki2'
    src = sqlite3.connect(f'file:{COLLECTION}?mode=ro', uri=True)
    dst = sqlite3.connect(str(backup))
    src.backup(dst)
    dst.close()
    src.close()
    print(f'backup: {backup}')


def parse_blocks(path):
    result = {}
    for f in sorted(path.glob('*.txt')):
        txt = f.read_text(encoding='utf-8', errors='replace')
        for kind in ('word', 'sentence'):
            for block in re.split(rf'==={kind}: ', txt)[1:]:
                nl = block.find('\n')
                key_raw = block[:nl if nl != -1 else len(block)]
                key_raw = re.sub(r'=+$', '', key_raw.strip())
                key = AGGR2(key_raw)
                body = block[nl + 1:] if nl != -1 else ''
                fields = {}
                for line in body.split('\n'):
                    s = line.strip()
                    m = re.match(r'^([A-Za-z0-9_]+):\s*(.*)$', s)
                    if m and m.group(1) in ('Meaning', 'Translation',
                                            'Example1', 'Example1_EN',
                                            'Example2', 'Example2_EN',
                                            'Example3', 'Example3_EN',
                                            'Nuance_EN', 'Nuance_JP'):
                        fields[m.group(1)] = m.group(2).strip()
                result[(kind, key)] = fields
    return result


def main():
    check_anki_closed()
    make_backup()

    blocks = parse_blocks(TAIL)
    cache = json.load(open('/tmp/tail_sweep_cache.json'))

    con = sqlite3.connect(str(COLLECTION))
    con.create_collation('unicase', lambda a, b: (a > b) - (a < b))
    cur = con.cursor()
    did_jp = cur.execute("SELECT id FROM decks WHERE name = 'Japanese'").fetchone()[0]
    did_sent = cur.execute(
        "SELECT id FROM decks WHERE name = 'Japanese Sentences'").fetchone()[0]

    applied_w = applied_s = no_data = 0
    for it in cache['words'] + cache['sentences']:
        key = AGGR2(it['expr'])
        is_word = it in cache['words']
        kind = 'word' if is_word else 'sentence'
        data = blocks.get((kind, key))
        if not data and is_word:
            # あたかも special-case
            data = blocks.get(('word', AGGR2(it['expr'].split()[0])))
        if not data:
            no_data += 1
            continue
        con_n = sqlite3.connect(str(COLLECTION), timeout=5)
        con_n.create_collation('unicase', lambda a, b: (a > b) - (a < b))
        row = con_n.execute('SELECT flds FROM notes WHERE id = ?',
                            (it['id'],)).fetchone()
        if not row:
            con_n.close()
            continue
        p = row[0].split('\x1f')
        if is_word and ('Meaning' in data or 'Example1' in data):
            while len(p) < 14:
                p.append('')
            # tw blocks: short phrases got Meaning+Nuance; real words got
            # full example sets. Apply whichever exists.
            if 'Meaning' in data and not p[1].strip():
                p[1] = data['Meaning']
            # jp_words slot map: f4/f5 Ex1, f6/f7 Ex2, f8/f9 Ex3,
            # f10 Nuance_EN, f11 Nuance_JP
            p[4] = data.get('Example1', p[4] if len(p) > 4 else '')
            p[5] = data.get('Example1_EN', p[5] if len(p) > 5 else '')
            p[6] = data.get('Example2', p[6] if len(p) > 6 else '')
            p[7] = data.get('Example2_EN', p[7] if len(p) > 7 else '')
            p[8] = data.get('Example3', p[8] if len(p) > 8 else '')
            p[9] = data.get('Example3_EN', p[9] if len(p) > 9 else '')
            if not p[10].strip():
                p[10] = data.get('Nuance_EN', '')
            if not p[11].strip():
                p[11] = data.get('Nuance_JP', '')
            con_n.execute('UPDATE notes SET flds = ?, usn = -1 WHERE id = ?',
                          ('\x1f'.join(p[:14]), it['id']))
            applied_w += 1
        elif not is_word and 'Translation' in data:
            p[1] = data['Translation']
            for i in range(3, min(len(p), 12)):
                p[i] = ''
            con_n.execute('UPDATE notes SET flds = ?, usn = -1 WHERE id = ?',
                          ('\x1f'.join(p[:14]), it['id']))
            # move card to Japanese Sentences
            for (cid,) in con_n.execute(
                    'SELECT id FROM cards WHERE nid = ?', (it['id'],)).fetchall():
                con_n.execute(
                    'UPDATE cards SET did = ?, usn = -1 WHERE id = ?',
                    (did_sent, cid))
            applied_s += 1
        con_n.commit()
        con_n.close()
        time.sleep(0.05)

    con.close()
    print(f'TAIL APPLY COMPLETE: {applied_w} word-notes, {applied_s} '
          f'sentence-notes, {no_data} without data', flush=True)
    con = sqlite3.connect(str(COLLECTION))
    con.create_collation('unicase', lambda a, b: (a > b) - (a < b))
    bad = [x[0] for x in con.execute('PRAGMA integrity_check').fetchall()
           if x[0] != 'ok']
    con.close()
    print('integrity:', bad if bad else 'CLEAN')


if __name__ == '__main__':
    main()
