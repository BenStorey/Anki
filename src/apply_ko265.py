#!/usr/bin/env python3
"""Apply the regenerated examples for the 265 old-format KO notes +
clean entity garbage in their f1/f2 (meaning/hanja).

SAFETY: write-lock probe + backup. The ko_examples_265 blocks contain
numbered KO/JA/EN triplets; they map to f6-f14 exactly like the original
ko_examples apply: triplets 1/2/3 → f6/f7/f8, f9/f10/f11, f12/f13/f14.
NEVER touches f3 (audio refs).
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
REGEN = ROOT / 'data/repair/ko_examples_265'
KO_MID = 1738228000

CLEAN_RULES = [
    (re.compile(r'&lt,\s*br\s*/?\s*&gt,?'), ' / '),
    (re.compile(r'&amp,\s*nbsp,?\s*'), ' '),
    (re.compile(r'&lt,\s*i\s*&gt,\s*'), ''),
    (re.compile(r'&lt,\s*/\s*i\s*&gt,?\s*'), ''),
    (re.compile(r'&lt\s*/?\s*strong\s*&gt,?', re.I), ''),
    (re.compile(r',\s*/\s*'), ' / '),
    (re.compile(r'/\s*,\s*'), ' / '),
    (re.compile(r'\s{2,}'), ' '),
    (re.compile(r'^\s*[/,]+\s*'), ''),
    (re.compile(r'\s*[/,]+\s*$'), ''),
]


def check_anki_closed():
    try:
        con = sqlite3.connect(str(COLLECTION), timeout=3)
        con.execute('BEGIN IMMEDIATE')
        con.execute('ROLLBACK')
        con.close()
        print('Anki-closed check ✓')
    except Exception as e:
        sys.exit(f'ABORT: collection locked ({e}) — close Anki')


def parse_blocks(path):
    """Returns {word: {ko1, ja1, en1, ko2, ..., en3}} from the numbered
    triplet format."""
    out = {}
    for f in sorted(path.glob('*.txt')):
        txt = f.read_text(encoding='utf-8', errors='replace')
        for block in re.split(r'===word: ', txt)[1:]:
            nl = block.find('\n')
            key = re.sub(r'=+$', '', block[:nl if nl != -1 else len(block)].strip())
            word = key.split('|')[0].strip()
            body = block[nl + 1:] if nl != -1 else ''
            # parse numbered items: 1. ko / ja / en
            fields = {}
            current = None
            seq = {'ko': 0, 'ja': 0, 'en': 0}
            for line in body.split('\n'):
                s = line.strip()
                m = re.match(r'^(\d)\.\s*(.*)$', s)
                if m:
                    current = int(m.group(1))
                    if m.group(2).strip():
                        fields[f'ko{current}'] = m.group(2).strip()
                        seq = {'ko': 1, 'ja': 0, 'en': 0}
                    else:
                        seq = {'ko': 0, 'ja': 0, 'en': 0}
                    continue
                if current and s:
                    if not seq['ko']:
                        fields[f'ko{current}'] = s
                        seq = {'ko': 1, 'ja': 0, 'en': 0}
                    elif not seq['ja']:
                        fields[f'ja{current}'] = s
                        seq['ja'] = 1
                    elif not seq['en']:
                        fields[f'en{current}'] = s
                        seq['en'] = 1
            out[word] = fields
    return out


def main():
    check_anki_closed()
    stamp = time.strftime('%Y%m%d_%H%M%S')
    backup = ROOT / 'backups' / f'collection_pre_ko265_{stamp}.anki2'
    src = sqlite3.connect(f'file:{COLLECTION}?mode=ro', uri=True)
    dst = sqlite3.connect(str(backup))
    src.backup(dst)
    dst.close()
    src.close()
    print(f'backup: {backup}')

    blocks = parse_blocks(REGEN)
    items = json.load(open('/tmp/ko_regen_265.json'))

    con = sqlite3.connect(str(COLLECTION))
    con.create_collation('unicase', lambda a, b: (a > b) - (a < b))
    cur = con.cursor()

    applied = cleaned = no_data = 0
    for it in items:
        word = it['line'].split('|')[0].strip()
        data = blocks.get(word)
        row = cur.execute('SELECT flds FROM notes WHERE id = ?',
                          (it['id'],)).fetchone()
        if not row:
            continue
        p = row[0].split('\x1f')
        changed = False
        if data and all(f'ko{k}' in data for k in (1, 2, 3)):
            while len(p) < 15:
                p.append('')
            p[6] = data['ko1']
            p[7] = data.get('ja1', '')
            p[8] = data.get('en1', '')
            p[9] = data.get('ko2', '')
            p[10] = data.get('ja2', '')
            p[11] = data.get('en2', '')
            p[12] = data.get('ko3', '')
            p[13] = data.get('ja3', '')
            p[14] = data.get('en3', '')
            changed = True
            applied += 1
        else:
            no_data += 1
        # entity cleanup on f1/f2 regardless
        for i in (1, 2):
            if i < len(p) and re.search(r'&lt|&gt|&amp', p[i]):
                new = p[i]
                for pat, rep in CLEAN_RULES:
                    new = pat.sub(rep, new)
                if new != p[i]:
                    p[i] = new
                    changed = True
                    cleaned += 1
        if changed:
            cur.execute('UPDATE notes SET flds = ?, usn = -1 WHERE id = ?',
                        ('\x1f'.join(p[:15]), it['id']))
    con.commit()
    con.close()
    print(f'APPLY COMPLETE: {applied} example rewrites, {cleaned} f1/f2 '
          f'cleanups, {no_data} without data')
    con = sqlite3.connect(str(COLLECTION))
    con.create_collation('unicase', lambda a, b: (a > b) - (a < b))
    bad = [x[0] for x in con.execute('PRAGMA integrity_check').fetchall()
           if x[0] != 'ok']
    con.close()
    print('integrity:', bad if bad else 'CLEAN')


if __name__ == '__main__':
    main()
