import re
import sqlite3
import sys
from collections import Counter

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
print('chars:', len(text))

KANJI = re.compile(r'[\u4e00-\u9fff]')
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
print('deck exprs:', len(exprs), 'deck kana:', len(kana_set))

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
    kana = getattr(feat, 'kana', None) or ''
    toks.append((s, lemma, pos, to_hira(kana) if kana else ''))

def known(s, lemma, kana):
    hk = to_hira(kana) if kana else ''
    if s in exprs or lemma in exprs:
        return True
    if hk and hk in kana_set:
        return True
    if s in kana_set:
        return True
    return False

unk = Counter(); known_n = 0; tot = 0
content_tot = 0; content_known = 0
for s, lemma, pos, kana in toks:
    tot += 1
    k = known(s, lemma, kana)
    if k:
        known_n += 1
    if pos not in FUNC:
        content_tot += 1
        if k:
            content_known += 1
    if not k:
        unk[(lemma, s, pos)] += 1

print(f'ALL tokens {tot}: known {known_n} ({100*known_n/tot:.1f}%)')
print(f'CONTENT tokens {content_tot}: known {content_known} ({100*content_known/content_tot:.1f}%)')
print('unique unknown items:', len(unk))
print()
for (lemma, s, pos), c in unk.most_common(150):
    print(f'{c:3d}  {s}\t({lemma})\t{pos}')
