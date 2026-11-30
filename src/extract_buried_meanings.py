#!/usr/bin/env python3
"""Extract buried example sets + nuances from the 11 legacy HTML-formatted
Meaning fields, and redistribute:

  f1 (Meaning)     = definitions only (plain text)
  f10 (Nuance_EN)  = nuance prose (if the note lacks one)
  f4/f5..f9        = the example sentences (KO/EN pairs) if slots free

Handles the two HTML shapes found:
  A) <strong>JA</strong><br><em>(EN)</em> pairs inside <ol>
  B) <div>SENTENCE<br>(EN)</div> pairs inside <ol>
"""
import re
import sqlite3
import sys

COLLECTION = '/home/ben/snap/anki-desktop/common/User 1/collection.anki2'
JP_ENHANCED_MID = 1738229000
IDS = [1223122500628, 1225453306140, 1321171367631, 1371533316910,
       1406636578939, 1533461158132, 1573825156388, 1655307029379,
       1698592349741, 1733748735888, 1759199928728]


def strip_tags(html):
    text = re.sub(r'<[^>]+>', ' ', html)
    return re.sub(r'\s+', ' ', text).strip()


def extract(f1):
    plain = strip_tags(f1)
    m_nuance = re.search(r'Nuances?:', plain, re.I)
    m_ex = (re.search(r'Example Sentences?:', plain, re.I)
            or re.search(r'Examples?:', plain, re.I))
    meaning = plain[:m_nuance.start()].strip(' —-') if m_nuance else plain
    nuance_en = ''
    if m_nuance:
        end = m_ex.start() if m_ex else len(plain)
        nuance_en = plain[m_nuance.end():end].strip(' -—')
    # shape A: <strong>JA</strong><br><em>(EN)</em>
    pairs = re.findall(r'<strong>([^<]{4,120})</strong>\s*<br>\s*<em>\(?([^)<]{4,200})', f1)
    if not pairs:
        # shape B: JA text directly followed by (EN) after <br>
        pairs = re.findall(r'<(?:div|li)[^>]*>\s*([^<>]*[一-鿿ぁ-んァ-ヶー][^<>]*)\s*<br>\s*\(([^)<]{4,200})\)',
                           f1)
    return meaning, nuance_en, pairs


def main():
    try:
        con = sqlite3.connect(COLLECTION, timeout=3)
        con.execute('BEGIN IMMEDIATE')
        con.execute('ROLLBACK')
        con.close()
    except Exception as e:
        sys.exit(f'ABORT: collection locked ({e}) — close Anki')

    con = sqlite3.connect(COLLECTION)
    con.create_collation('unicase', lambda a, b: (a > b) - (a < b))
    cur = con.cursor()
    for nid in IDS:
        row = cur.execute('SELECT flds FROM notes WHERE id = ?', (nid,)).fetchone()
        if not row:
            continue
        p = row[0].split('\x1f')
        f1 = p[1]
        if not any(m in f1.lower() for m in ('example sentences:', 'example:',
                                             'nuances:')):
            continue
        meaning, nuance_en, pairs = extract(f1)
        # write meaning
        p[1] = meaning
        while len(p) < 12:
            p.append('')
        # nuance_EN if empty
        if not p[10].strip() and nuance_en:
            p[10] = nuance_en
        # examples into free f4-f9 slots
        slot = 4
        for ja, en in pairs[:3]:
            while slot < 10 and p[slot].strip():
                slot += 2
            if slot >= 10:
                break
            p[slot] = ja.strip()
            p[slot + 1] = en.strip()
            slot += 2
        cur.execute('UPDATE notes SET flds = ?, usn = -1 WHERE id = ?',
                    ('\x1f'.join(p[:14]), nid))
        print(f'{p[0][:18]!r}: meaning {len(meaning)}ch, nuance {len(nuance_en)}ch, '
              f'{len(pairs)} examples')
    con.commit()
    con.close()
    print('done')


if __name__ == '__main__':
    main()
