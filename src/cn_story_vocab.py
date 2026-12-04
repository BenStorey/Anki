#!/usr/bin/env python3
"""Check a Chinese story text against Ben's Anki deck + HSK 3.0 levels.

Usage: python3 src/cn_story_vocab.py <story.md>
Prints: segmentation, per-word HSK level, in-deck status, and the
NOT-in-deck words (the story's target vocabulary) with glosses.
"""
import json
import re
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path('/home/ben/dev/sino-korean')


def load_deck_words():
    tmp = tempfile.mkdtemp(prefix='cnvocab-')
    copy = os.path.join(tmp, 'c.anki2')
    shutil.copy('/home/ben/snap/anki-desktop/common/User 1/collection.anki2', copy)
    con = sqlite3.connect(copy)
    words = set()
    for (flds,) in con.execute('SELECT flds FROM notes WHERE mid=1787807921282'):
        e = flds.split('\x1f')[0].strip()
        if e:
            words.add(e)
    con.close()
    shutil.rmtree(tmp, ignore_errors=True)
    return words


def load_hsk():
    levels = {}
    import csv
    with open(ROOT / 'data/hsk/hsk-3.0-vocabulary.csv', encoding='utf-8') as f:
        for row in csv.DictReader(f):
            levels[row['simplified'].strip()] = {
                'level': row['level'],
                'pinyin': row['pinyin'],
                'en': row['definitions'],
            }
    return levels


def load_cedict():
    gloss = {}
    for line in open(ROOT / 'data/raw/cedict.txt', encoding='utf-8'):
        if line.startswith('#'):
            continue
        m = re.match(r'^(\S+)\s+(\S+)\s+\[(.*?)\]\s+/(.*)/$', line.rstrip('\r\n'))
        if m:
            trad, simp, pyn, defs = m.groups()
            gloss.setdefault(simp, (pyn, defs.split('/')[0]))
    return gloss


def main(path):
    import jieba
    text = Path(path).read_text(encoding='utf-8')
    # strip YAML frontmatter + translation blocks (lines starting with >)
    body = '\n'.join(l for l in text.split('\n')
                     if not l.startswith('>') and not l.startswith('---'))
    deck = load_deck_words()
    hsk = load_hsk()
    cedict = load_cedict()

    seen = {}
    for seg in jieba.cut(body):
        seg = seg.strip()
        if not seg or not re.search(r'[\u4e00-\u9fff]', seg):
            continue
        seen.setdefault(seg, 0)
        seen[seg] += 1

    unknown = []
    for w, count in sorted(seen.items(), key=lambda kv: (-kv[1], kv[0])):
        if w in deck:
            continue
        info = hsk.get(w) or {}
        lvl = info.get('level', '')
        pyn = info.get('pinyin') or (cedict.get(w, ('', ''))[0])
        en = info.get('en') or (cedict.get(w, ('', ''))[1])
        unknown.append((w, count, lvl, pyn, en))

    print(f'=== unknown words: {len(unknown)} unique, '
          f'{sum(u[1] for u in unknown)} tokens ===')
    for w, count, lvl, pyn, en in unknown:
        print(f'  {w} (x{count}) HSK {lvl or "?"} {pyn} — {en[:60]}')

    known_count = sum(1 for w in seen if w in deck)
    total_tokens = sum(seen.values())
    print(f'\n=== coverage: {known_count}/{len(seen)} unique known '
          f'({100 * known_count / max(len(seen), 1):.0f}%), '
          f'{len(unknown)} unknown types')


if __name__ == '__main__':
    main(sys.argv[1])
