#!/usr/bin/env python3
"""Apply the regenerated meanings for the 1,289 contaminated JP notes.

SAFETY: write-lock probe + full backup first. Per-note short connections
(Anki-safe if reopened mid-run). Idempotent.

Word-notes (regen blocks with Meaning): f1 = meaning, f10 = Nuance_EN,
f11 = Nuance_JP (only where empty — never overwrite existing nuance).
Sentence-notes (regen blocks with Translation): f1 = translation.
"""
import json
import re
import shutil
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path('/home/ben/dev/sino-korean')
COLLECTION = Path('/home/ben/snap/anki-desktop/common/User 1/collection.anki2')
REGEN = ROOT / 'data/repair/contamination_regen'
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
    backup = ROOT / 'backups' / f'collection_pre_contam_apply_{stamp}.anki2'
    src = sqlite3.connect(f'file:{COLLECTION}?mode=ro', uri=True)
    dst = sqlite3.connect(str(backup))
    src.backup(dst)
    dst.close()
    src.close()
    print(f'backup: {backup}')


def parse_blocks(path):
    """Tolerant parser: word + sentence blocks, handles unspaced/unclosed
    headers. Returns {(kind, aggr_key): {label: text}}."""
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
                    if m and m.group(1) in (
                            'Meaning', 'Translation', 'Nuance_EN',
                            'Nuance_JP'):
                        fields[m.group(1)] = m.group(2).strip()
                result[(kind, key)] = fields
    return result


def main():
    check_anki_closed()
    make_backup()

    blocks = parse_blocks(REGEN)
    strict = json.load(open(ROOT / 'output/contamination_confirmed_strict.json'))

    con = sqlite3.connect(str(COLLECTION))
    con.create_collation('unicase', lambda a, b: (a > b) - (a < b))
    cur = con.cursor()

    applied = no_data = 0
    committed = 0
    for i, s in enumerate(strict):
        key = AGGR2(s['expr'])
        # word-note block preferred; sentence block fallback
        data = blocks.get(('word', key)) or blocks.get(('sentence', key))
        if not data:
            no_data += 1
            continue
        # per-note connection (Anki-safe)
        con_n = sqlite3.connect(str(COLLECTION), timeout=5)
        con_n.create_collation('unicase', lambda a, b: (a > b) - (a < b))
        row = con_n.execute('SELECT flds FROM notes WHERE id = ?',
                            (s['id'],)).fetchone()
        if not row:
            con_n.close()
            continue
        p = row[0].split('\x1f')
        if 'Meaning' in data:
            p[1] = data['Meaning']
            while len(p) < 12:
                p.append('')
            if len(p) > 10 and not p[10].strip():
                p[10] = data.get('Nuance_EN', '')
            if len(p) > 11 and not p[11].strip():
                p[11] = data.get('Nuance_JP', '')
        elif 'Translation' in data:
            p[1] = data['Translation']
        new_flds = '\x1f'.join(p[:14])
        con_n.execute('UPDATE notes SET flds = ?, usn = -1 WHERE id = ?',
                      (new_flds, s['id']))
        con_n.commit()
        con_n.close()
        applied += 1
        committed += 1
        if committed % 100 == 0:
            print(f'{applied} applied...', flush=True)
        time.sleep(0.05)

    con.close()
    print(f'APPLY COMPLETE: {applied} notes updated, {no_data} without data',
          flush=True)
    # final integrity
    con = sqlite3.connect(str(COLLECTION))
    bad = [x[0] for x in con.execute('PRAGMA integrity_check').fetchall()
           if x[0] != 'ok']
    con.close()
    print('integrity:', bad if bad else 'CLEAN')


if __name__ == '__main__':
    main()
