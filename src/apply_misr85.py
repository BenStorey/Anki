import re
import sqlite3
import sys

sys.path.insert(0, '/home/ben/dev/sino-korean/src')
from apply_all_fixes import parse_blocks, AGGR, REPAIR, JP_ENHANCED_MID

try:
    con = sqlite3.connect('/home/ben/snap/anki-desktop/common/User 1/collection.anki2',
                          timeout=3)
    con.execute('BEGIN IMMEDIATE')
    con.execute('ROLLBACK')
    con.close()
except Exception as e:
    sys.exit(f'ABORT: collection locked ({e})')

ex_data = parse_blocks(REPAIR / 'jp_examples', None)
words_data = parse_blocks(REPAIR / 'jp_words', None)

con = sqlite3.connect('/home/ben/snap/anki-desktop/common/User 1/collection.anki2')
con.create_collation('unicase', lambda a, b: (a > b) - (a < b))
cur = con.cursor()
fixed = no_data = 0
for (nid, flds) in cur.execute('SELECT id, flds FROM notes WHERE mid = ?',
                               (JP_ENHANCED_MID,)).fetchall():
    p = flds.split('\x1f')
    expr = re.sub(r'<[^>]+>', '', p[0]).replace('\u3000', ' ').strip()
    if len(expr) > 6 or any(c in expr for c in '。？！'):
        continue
    if len(p) > 4 and p[4].strip():
        continue
    d = ex_data.get(AGGR(expr))
    if not d or 'Example1' not in d:
        d = words_data.get(AGGR(expr))
        if not d or 'Meaning' not in d:
            no_data += 1
            continue
        # words-style data: meaning + nuance only
        p[1] = d['Meaning']
        while len(p) < 12:
            p.append('')
        if not p[10].strip():
            p[10] = d.get('Nuance_EN', '')
        if not p[11].strip():
            p[11] = d.get('Nuance_JP', '')
        cur.execute('UPDATE notes SET flds = ?, usn = -1 WHERE id = ?',
                    ('\x1f'.join(p[:14]), nid))
        fixed += 1
        continue
    p[4] = d.get('Example1', '')
    p[5] = d.get('Example1_EN', '')
    p[6] = d.get('Example2', '')
    p[7] = d.get('Example2_EN', '')
    p[8] = d.get('Example3', '')
    p[9] = d.get('Example3_EN', '')
    while len(p) < 12:
        p.append('')
    if not p[10].strip():
        p[10] = d.get('Nuance_EN', '')
    if not p[11].strip():
        p[11] = d.get('Nuance_JP', '')
    cur.execute('UPDATE notes SET flds = ?, usn = -1 WHERE id = ?',
                ('\x1f'.join(p[:14]), nid))
    fixed += 1
con.commit()
con.close()
print(f'misrouted examples applied: {fixed} | without data: {no_data}')
