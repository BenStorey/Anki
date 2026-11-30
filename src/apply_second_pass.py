import sys
import json
import sqlite3
import shutil
import os

sys.path.insert(0, '/home/ben/dev/sino-korean/src')
from apply_all_fixes import parse_blocks, AGGR, REPAIR, JP_ENHANCED_MID

sent_data = parse_blocks(REPAIR / 'jp_sentences', None)
victims = set(json.load(open('/home/ben/dev/sino-korean/output/jp_substr_victim_ids.json')))

con = sqlite3.connect('/home/ben/snap/anki-desktop/common/User 1/collection.anki2')
con.create_collation('unicase', lambda a, b: (a > b) - (a < b))
fixed = missed = 0
for (nid, flds) in con.execute('SELECT id, flds FROM notes WHERE mid = ?',
                               (JP_ENHANCED_MID,)).fetchall():
    if nid not in victims:
        continue
    p = flds.split('\x1f')
    expr = p[0].strip()
    if len(expr) <= 6:
        continue
    # only notes still in Japanese Sentences (the moved sentence cards)
    row = con.execute(
        'SELECT d.name FROM cards c JOIN decks d ON c.did = d.id WHERE c.nid = ?',
        (nid,)).fetchone()
    if not row or row[0] != 'Japanese Sentences':
        continue
    # only those still carrying junk (old examples present)
    if not (len(p) > 4 and p[4].strip()):
        continue
    d = sent_data.get(AGGR(expr))
    if not d or 'Translation' not in d:
        missed += 1
        continue
    p[1] = d['Translation']
    for i in range(3, min(len(p), 12)):
        p[i] = ''
    new_flds = '\x1f'.join(p[:14])
    con.execute('UPDATE notes SET flds = ?, usn = -1 WHERE id = ?',
                (new_flds, nid))
    fixed += 1
con.commit()
con.close()
print(f'second pass: {fixed} sentence-victims cleaned, {missed} without translation')
