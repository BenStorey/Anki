#!/usr/bin/env python3
"""Check a Chinese story text against Ben's Anki deck + HSK 3.0 levels.

Usage: python3 src/cn_story_vocab.py <story.md>
Prints: segmentation, per-word HSK level, in-deck status, and the
NOT-in-deck words (the story's target vocabulary) with glosses.
"""
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path('/home/ben/dev/sino-korean')


def load_deck_words():
    # Use the sqlite3 online-backup API: it checkpoints WAL correctly.
    # (Plain shutil.copy misses notes sitting in -wal; immutable=1 ignores
    # WAL too — both caused false "unknown" verdicts, Ben caught it.)
    src = sqlite3.connect(
        '/home/ben/snap/anki-desktop/common/User 1/collection.anki2')
    tmp = tempfile.mkdtemp(prefix='cnvocab-')
    dstpath = os.path.join(tmp, 'c.anki2')
    dst = sqlite3.connect(dstpath)
    src.backup(dst)
    dst.close()
    con = sqlite3.connect(dstpath)
    con.create_collation('unicase', lambda a, b: (a > b) - (a < b))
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

    # TARGET list: HSK 6+ or not in the HSK list at all (real content words).
    # Skip: measure-word phrases (digit+measure+noun), segmentation artifacts
    # ending in particles, single function chars that HSK1-5 covers.
    particle_endings = ('了', '着', '的', '们', '他', '她', '照')
    def is_target(w, lvl):
        if w in ('的', '了', '着', '是', '在', '有', '不', '他', '她', '们',
                 '这', '那', '都', '也', '就', '还', '很', '被', '把', '让',
                 '给', '和', '或', '但', '而', '上', '下', '里', '去', '到',
                 '吃', '做', '写', '前', '刚', '只', '单', '楼', '老'):
            return False
        if re.match(r'^[0-9一二三四五六七八九十两]+[个只份栋扇楼层单元笔种回次条名]", ', w):
            return False
        if w.endswith(particle_endings) and len(w) <= 2:
            return False
        if lvl in ('6', '7-9'):
            return True
        if not lvl and re.search(r'[\u4e00-\u9fff]', w) and len(w) >= 2:
            return True
        return False

    targets = [u for u in unknown if is_target(u[0], u[2])]
    print(f'=== ALL unknown ({len(unknown)} types) — informational ===')
    for w, count, lvl, pyn, en in unknown:
        if lvl and lvl not in ('6', '7-9'):
            continue
        print(f'  {w} (x{count}) HSK {lvl or "?"} {pyn} — {en[:60]}')
    print(f'\n=== TARGET vocab for the story page ({len(targets)}) ===')
    for w, count, lvl, pyn, en in targets:
        print(f'  {w}\tHSK {lvl or "—"}\t{pyn}\t{en[:70]}')

    known_count = sum(1 for w in seen if w in deck)
    total_tokens = sum(seen.values())
    print(f'\n=== coverage: {known_count}/{len(seen)} unique known '
          f'({100 * known_count / max(len(seen), 1):.0f}%), '
          f'{len(unknown)} unknown types')


if __name__ == '__main__':
    main(sys.argv[1])


def order_table_by_appearance(table_rows, zh_text):
    """Sort vocab-table rows by first appearance in the story text.

    table_rows: list of dicts with at least {'word': ...}.
    Drops any word NOT literally present in zh_text (-1 sort keys floated
    呢子 to the top of story 3's table — Ben caught it; the word was a
    hand-guessed dictionary form that jieba never segments out of the
    actual text).
    """
    present, dropped = [], []
    for row in table_rows:
        (present if zh_text.find(row['word']) >= 0 else dropped).append(row)
    if dropped:
        print('!! dropped from table (not literally in text):',
              ', '.join(r['word'] for r in dropped))
    present.sort(key=lambda r: zh_text.find(r['word']))
    return present


_freq_subtlex = None
_freq_jieba = None

def _load_freq():
    """Load SUBTLEX-CH ranks (preferred) + jieba dict ranks (fallback)."""
    global _freq_subtlex, _freq_jieba
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if _freq_subtlex is None:
        _freq_subtlex = {}
        path = os.path.join(base, 'data/freq/subtlex-ch-rank.tsv')
        if os.path.exists(path):
            for line in open(path, encoding='utf-8'):
                parts = line.rstrip('\n').split('\t')
                if len(parts) >= 2:
                    _freq_subtlex[parts[0]] = int(parts[1])
    if _freq_jieba is None:
        _freq_jieba = {}
        path = os.path.join(base, 'data/freq/jieba-rank.tsv')
        if os.path.exists(path):
            for line in open(path, encoding='utf-8'):
                parts = line.rstrip('\n').split('\t')
                if len(parts) >= 2:
                    _freq_jieba[parts[0]] = int(parts[1])
    return _freq_subtlex, _freq_jieba

def freq_rank(word):
    """Corpus frequency rank for a word.

    Returns a human string like '8.4k' (SUBTLEX preferred) or '~37k'
    (jieba fallback, ≈ marks jieba-fallback approximate rank), or '' if unlisted.
    """
    st, jb = _load_freq()
    if word in st:
        r = st[word]
        prefix = ''
    elif word in jb:
        r = jb[word]
        prefix = '≈'
    else:
        return ''
    return f'{prefix}{r/1000:.1f}k' if r >= 1000 else f'{prefix}{r}'


def freq_span(word):
    """Colour-coded frequency cell: <span class="fr-X">rank</span>.

    Bands: <10k green (fr-a), <30k blue (fr-b), <100k amber (fr-c),
    else/unlisted muted (fr-d). ~ markers ≈ jieba-fallback approximate.
    """
    rank_str = freq_rank(word)
    if not rank_str:
        return '<span class="fr-d">—</span>'
    approx = rank_str.startswith('≈')
    num = float(rank_str.lstrip('≈').rstrip('k')) * (1000 if 'k' in rank_str else 1)
    if num < 10000:
        cls = 'fr-a'
    elif num < 30000:
        cls = 'fr-b'
    elif num < 100000:
        cls = 'fr-c'
    else:
        cls = 'fr-d'
    return f'<span class="{cls}">{rank_str}</span>'
