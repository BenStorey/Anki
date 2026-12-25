#!/usr/bin/env python3
"""Fix the last 4 notes stuck on the legacy 3-field 'Chinese' notetype.

- 诉讼 (in Chinese deck) — an old duplicate; the Enhanced note exists, so
  delete this one (with graves).
- 退一步,海阔天空 (in Chinese deck) — no Enhanced twin: regenerate the full
  CN Enhanced content and migrate the note in place.
- 空洞 / 旅立つ (in Japanese deck) — Japanese words on the old Chinese
  notetype: regenerate as JP Enhanced and migrate in place.

Run with --apply (Anki closed; backup taken).
"""
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import cover_new_cards as m
from pypinyin import pinyin, Style

OLD_MID = 1351220176888
DIR = Path('data/repair/old_notetype_20261225')
DIR.mkdir(parents=True, exist_ok=True)

DUPS = [(1530888009793, '诉讼')]
CN_UPGRADE = [1783088764238]      # 退一步,海阔天空
JP_UPGRADE = [1361256048477, 1361256067068]  # 空洞, 旅立つ


def py(w):
    return ''.join(x[0] for x in pinyin(w, style=Style.TONE))


def main():
    con = m.open_snapshot()
    con.create_collation('unicase', m.unicase)
    cn_rows, jp_rows = [], []
    for nid in CN_UPGRADE:
        f = con.execute('select flds from notes where id=?', (nid,)).fetchone()[0].split(chr(31))
        cn_rows.append((nid, f[0]))
    for nid in JP_UPGRADE:
        f = con.execute('select flds from notes where id=?', (nid,)).fetchone()[0].split(chr(31))
        jp_rows.append((nid, f[0]))
    con.close()

    cfg_cn, cfg_jp = m.LANGUAGES['cn'], m.LANGUAGES['jp']
    cn_entries, jp_entries = {}, {}

    for _nid, w in cn_rows:
        txt = m.call_llm(f'{w}|{py(w)}', cfg_cn['system'])
        txt = re.sub(r'===word:(?=\S)', '===word: ', txt)
        cn_entries.update(m.parse_blocks(txt))
    print('CN blocks:', list(cn_entries))

    for _nid, w in jp_rows:
        r = m.get_make_furigana()(w)
        reading = re.sub(r'\[.*?\]', '', r).replace(' ', '')
        txt = m.call_llm(f'{w}|{reading}', cfg_jp['system'])
        txt = re.sub(r'===word:(?=\S)', '===word: ', txt)
        d = m.parse_blocks(txt)
        if not d.get(w, {}).get('meaning'):
            txt = m.call_llm(f'{w}|{reading}', cfg_jp['system'])
            txt = re.sub(r'===word:(?=\S)', '===word: ', txt)
            d.update(m.parse_blocks(txt))
        jp_entries.update(d)
    print('JP blocks:', list(jp_entries))

    (DIR / 'out.txt').write_text(
        m.render([(w, '', '') for w in list(cn_entries) + list(jp_entries)],
                 {**cn_entries, **jp_entries}), encoding='utf-8')

    if '--apply' not in sys.argv:
        return
    m.check_anki_closed()
    m.make_backup()
    m.delete_notes(DUPS)

    conn = m.sqlite3.connect(str(m.COLLECTION))
    conn.create_collation('unicase', m.unicase)
    now = int(time.time())
    conn.execute('BEGIN')
    for nid, w in cn_rows:
        e = cn_entries.get(w)
        if not e or not e.get('meaning'):
            print('MISSING', w); continue
        flds = m.build_fields(w, py(w), e, cfg_cn, '')
        conn.execute('UPDATE notes SET mid=?, flds=?, mod=?, usn=-1 WHERE id=?',
                     (cfg_cn['enhanced_mid'], flds, now, nid))
        conn.execute('UPDATE cards SET mod=?, usn=-1 WHERE nid=?', (now, nid))
        print('upgraded CN', w)
    for nid, w in jp_rows:
        e = jp_entries.get(w)
        if not e or not e.get('meaning'):
            print('MISSING', w); continue
        r = m.get_make_furigana()(w)
        flds = m.build_fields(w, r, e, cfg_jp, r)
        conn.execute('UPDATE notes SET mid=?, flds=?, mod=?, usn=-1 WHERE id=?',
                     (cfg_jp['enhanced_mid'], flds, now, nid))
        conn.execute('UPDATE cards SET mod=?, usn=-1 WHERE nid=?', (now, nid))
        print('upgraded JP', w)
    conn.execute('UPDATE col SET mod=?', (now,))
    conn.commit(); conn.close()


if __name__ == '__main__':
    main()
