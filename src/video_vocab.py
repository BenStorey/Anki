import csv
import re
import sqlite3
import sys
from collections import Counter, defaultdict

import fugashi

SRT = sys.argv[1]
tagger = fugashi.Tagger()

blocks = re.split(r'\n\s*\n', open(SRT, encoding='utf-8').read().strip())
cues = []
for b in blocks:
    lines = b.splitlines()
    if len(lines) >= 3:
        cues.append(''.join(lines[2:]).strip())
acc = ''
for t in cues:
    t = t.strip()
    if not t:
        continue
    best = 0
    for k in range(min(len(acc), len(t)), 0, -1):
        if acc.endswith(t[:k]):
            best = k
            break
    acc += t[best:]
text = acc

KATA2HIRA = str.maketrans('ァイウエオカキクケコサシスセソタチツテトナニヌネノハヒフヘホマミムメモヤユヨラリルレロワン', 'ぁいうぇおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろわん')
def to_hira(s):
    return s.translate(KATA2HIRA).replace('ー', '')
def read_furi(f2):
    res = []
    for p in re.split(r'(\[[^\]]*\])', f2):
        res.append(p[1:-1] if p.startswith('[') else re.sub(r'[\u4e00-\u9fff]', '', p))
    return ''.join(res).replace(' ', '').replace('\u3000', '').strip()

deck_path = '/home/ben/snap/anki-desktop/common/User 1/collection.anki2'
con = sqlite3.connect(f'file:{deck_path}?mode=ro', uri=True)
con.create_collation('unicase', lambda a, b: (a > b) - (a < b))
jp = con.execute("SELECT id FROM decks WHERE name='Japanese'").fetchone()[0]
exprs = set(); kana_set = set()
for (flds,) in con.execute('SELECT n.flds FROM notes n JOIN cards c ON c.nid=n.id WHERE c.did=? GROUP BY n.id', (jp,)):
    f = flds.split('\x1f')
    exprs.add(f[0].strip())
    if len(f) > 2:
        kana_set.add(read_furi(f[2]))
con.close()

# JLPT lists
jlpt = {}
for lv in ('n5', 'n4', 'n3', 'n2', 'n1'):
    with open(f'/home/ben/dev/sino-korean/data/jlpt/{lv}.csv', encoding='utf-8-sig') as fh:
        for row in csv.DictReader(fh):
            for k in row['kanji'].split(';'):
                if k.strip(): jlpt.setdefault(k.strip(), lv.upper())
            for r in row['reading'].split(';'):
                if r.strip(): jlpt.setdefault(r.strip(), lv.upper())

FUNC = {'助詞', '助動詞', '補助記号', '記号'}
toks = []
for w in tagger(text):
    s = w.surface
    if not s.strip() or s in '、。！？「」『』ー…・（）()':
        continue
    feat = w.feature
    pos = getattr(feat, 'pos1', '') or ''
    lemma = getattr(feat, 'lemma', None) or s
    if lemma == '*':
        lemma = s
    kb = getattr(feat, 'kanaBase', None) or getattr(feat, 'kana', None) or ''
    kana = to_hira(kb)
    ob = getattr(feat, 'orthBase', None) or ''
    toks.append((s, lemma, pos, kana, ob))

def known(s, lemma, kana, ob=''):
    if s in exprs or lemma in exprs or (ob and ob in exprs):
        return True
    if kana and kana in kana_set:
        return True
    if s in kana_set:
        return True
    return False

unk = Counter(); known_n = 0; content_tot = 0; content_known = 0
for s, lemma, pos, kana, ob in toks:
    k = known(s, lemma, kana, ob)
    if k:
        known_n += 1
    if pos not in FUNC:
        content_tot += 1
        content_known += 1 if k else 0
        if not k:
            unk[(lemma, s, pos)] += 1

print(f'ALL tokens {len(toks)}: known {known_n} ({100*known_n/len(toks):.1f}%)')
k2=0; c2=0
for s_, lem, pos_, kana_, ob_ in toks:
    if pos_ in FUNC: continue
    c2 += 1
    if known(s_, lem, kana_, ob_) or jlpt.get(s_) or jlpt.get(lem) or jlpt.get(kana_) or jlpt.get(ob_):
        k2 += 1
print(f'CONTENT tokens known by deck OR in JLPT lists: {k2}/{c2} ({100*k2/c2:.1f}%)')
print(f'CONTENT tokens {content_tot}: known {content_known} ({100*content_known/content_tot:.1f}%)')
print('unique unknown content items:', len(unk))
print()
# group by JLPT knowledge
in_jlpt = []
not_jlpt = []
for (lemma, s, pos), c in unk.most_common():
    lv = jlpt.get(s) or jlpt.get(lemma) or jlpt.get(lemma.replace('る', '') )
    if lv:
        in_jlpt.append((s, lemma, pos, c, lv))
    else:
        not_jlpt.append((s, lemma, pos, c))
print('--- unknown but in JLPT lists (basic, likely known anyway):', len(in_jlpt))
print('--- unknown, NOT in JLPT (candidate new vocab):', len(not_jlpt))
print()
for s, lemma, pos, c in not_jlpt:
    print(f'{c:3d}  {s}\t({lemma})\t{pos}')
