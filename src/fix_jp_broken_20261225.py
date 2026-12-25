#!/usr/bin/env python3
"""Regenerate broken JP Enhanced fields (2026-12-25).

Two classes:
  A. Nuance_EN holds an LLM placeholder like "(No nuance provided in input)".
     179 notes.  The Japanese nuance (Nuance_JP) is fine — regenerate the
     English nuance from word + meaning + Nuance_JP.
  B. The Meaning field holds a whole pasted LLM answer (HTML dump with
     "Nuance" heading and Example Sentences) — 被曝, 口伝, and three notes
     whose meaning is wrapped in <div>/<br /> artefacts (暗号化, 散漫, 降格圏).
     Regenerate the whole note content (meaning, examples, nuance) with the
     standard JP prompt.

Output to data/repair/jp_broken_20261225/ (resumable), then --apply writes
the fields back (Anki closed + backup).
"""
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import cover_new_cards as m

JP_MID = 1738229000
DIR = Path('data/repair/jp_broken_20261225')
DIR.mkdir(parents=True, exist_ok=True)
FULL_WORDS = {'被曝', '口伝', '暗号化', '散漫', '降格圏'}

NUANCE_SYS = (
    "You write short English nuance notes for Japanese vocabulary flashcards "
    "(N1 learner). You are given lines: word|meaning|japanese_nuance. "
    "For EACH word output exactly:\n"
    "===word: WORD===\n"
    "Nuance_EN: 1-2 natural English sentences on meaning, usage and register.\n"
    "No other lines. Never write 'no nuance' or any placeholder. "
    "Header must match the input word exactly."
)


def collect():
    con = m.open_snapshot()
    con.create_collation('unicase', m.unicase)
    nuance, full = [], []
    for nid, flds in con.execute('select id, flds from notes where mid=?', (JP_MID,)):
        f = flds.split(chr(31))
        w = f[0]
        if w in FULL_WORDS:
            reading = re.sub(r'\[.*?\]', '', f[2]).replace(' ', '')
            full.append({'nid': nid, 'word': w, 'reading': reading, 'f': f})
        elif 'no nuance' in f[10].lower():
            nuance.append({'nid': nid, 'word': w, 'meaning': f[1],
                           'nuance_jp': f[11], 'f': f})
    con.close()
    return nuance, full


def call(part, system, lines, key, need):
    """Generic resumable chunked LLM call. Returns parsed {word: fields}."""
    out = DIR / f'{part}_out.txt'
    parsed = m.parse_blocks(out.read_text(encoding='utf-8')) if out.exists() else {}
    todo = [l for l in lines if l.split('|')[0] not in parsed]
    if not todo:
        return parsed
    results = dict(parsed)
    for i in range(0, len(todo), 20):
        chunk = todo[i:i + 20]
        for attempt in range(5):
            try:
                txt = m.call_llm('\n'.join(chunk), system)
                txt = re.sub(r'===word:(?=\S)', '===word: ', txt)
                got = m.parse_blocks(txt)
                for line in chunk:
                    w = line.split('|')[0]
                    if w in got and got[w].get(need):
                        results[w] = got[w]
                print(f'  {part} {i // 20 + 1}: {sum(1 for l in chunk if l.split("|")[0] in results)}/{len(chunk)}', flush=True)
                break
            except Exception as e:
                print('   retry', type(e).__name__, e, flush=True)
                time.sleep(4)
        out.write_text(m.render([(w, '', '') for w in results], results), encoding='utf-8')
    return results


def main():
    nuance, full = collect()
    print('A: placeholder Nuance_EN notes:', len(nuance), '| B: full-regen notes:', len(full))

    # ---- A: nuance EN
    lines = [f"{n['word']}|{n['meaning']}|{n['nuance_jp']}" for n in nuance]
    a_out = call('nuance', NUANCE_SYS, lines, None, 'nuance_en')
    bad_a = [n['word'] for n in nuance
             if not a_out.get(n['word'], {}).get('nuance_en')
             or 'no nuance' in a_out.get(n['word'], {}).get('nuance_en', '').lower()]
    print(f'A: got {len(a_out)}/{len(nuance)}; bad/missing: {len(bad_a)} {bad_a[:5]}')

    # ---- B: full regen
    cfg = m.LANGUAGES['jp']
    lines_b = [f"{n['word']}|{n['reading']}" for n in full]
    b_out = call('full', cfg['system'], lines_b, None, 'meaning')
    print(f'B: got {len(b_out)}/{len(full)}')

    if '--apply' not in sys.argv:
        return
    m.check_anki_closed()
    m.make_backup()
    conn = m.sqlite3.connect(str(m.COLLECTION))
    conn.create_collation('unicase', m.unicase)
    now = int(time.time())
    conn.execute('BEGIN')
    n_a = n_b = 0
    for n in nuance:
        e = a_out.get(n['word'])
        if not e or not e.get('nuance_en') or 'no nuance' in e['nuance_en'].lower():
            continue
        f = list(n['f'])
        f[10] = e['nuance_en']
        conn.execute('UPDATE notes SET flds=?, mod=?, usn=-1 WHERE id=?',
                     (chr(31).join(f), now, n['nid']))
        conn.execute('UPDATE cards SET mod=?, usn=-1 WHERE nid=?', (now, n['nid']))
        n_a += 1
    for n in full:
        e = b_out.get(n['word'])
        if not e or not e.get('meaning'):
            continue
        f = list(n['f'])
        f[1] = e['meaning']
        f[4], f[5] = e.get('ex1', ''), e.get('ex1_en', '')
        f[6], f[7] = e.get('ex2', ''), e.get('ex2_en', '')
        f[8], f[9] = e.get('ex3', ''), e.get('ex3_en', '')
        f[10] = e.get('nuance_en', '')
        f[11] = e.get('nuance_jp', '')
        conn.execute('UPDATE notes SET flds=?, mod=?, usn=-1 WHERE id=?',
                     (chr(31).join(f), now, n['nid']))
        conn.execute('UPDATE cards SET mod=?, usn=-1 WHERE nid=?', (now, n['nid']))
        n_b += 1
    conn.execute('UPDATE col SET mod=?', (now,))
    conn.commit()
    conn.close()
    print('applied: nuance', n_a, 'full', n_b)


if __name__ == '__main__':
    main()
