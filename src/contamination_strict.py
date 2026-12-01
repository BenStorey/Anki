#!/usr/bin/env python3
"""Stage-1.5: batched strict re-verification of flagged notes.

The individual CoT verify (1 call/note) fails ~96% under the provider's
sustained-use rate limit, but BATCHED calls (20 notes/call) succeeded at
scale overnight (28,073 notes in ~3h). This re-verifies the 2,670 flagged
notes in batches of 20 using the hardened strict prompt, asking the LLM to
output ONLY the numbers of entries that are genuinely wrong.

Output: output/contamination_confirmed_strict.json — the subset to
regenerate. Much cheaper: ~134 calls instead of 2,670.
"""
import importlib.util
import json
import re
import sqlite3
import sys
import time
import urllib.request as u
from pathlib import Path

ROOT = Path('/home/ben/dev/sino-korean')
COLLECTION = Path('/home/ben/snap/anki-desktop/common/User 1/collection.anki2')
CHUNK = 20

spec = importlib.util.spec_from_file_location(
    'cr', str(ROOT / 'src/contamination_review.py'))
cr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cr)
MODEL, URL, API_KEY = cr.MODEL, cr.URL, cr.API_KEY
strip_html = cr.strip_html

STRICT_PROMPT = """You are auditing a Japanese vocabulary deck. For each numbered
entry: EXPRESSION (headword), MEANING (gloss), EXAMPLE (a sentence using the
expression).

Decide: does the MEANING correctly describe the EXPRESSION itself?

Be strict about cross-contamination: the MEANING must define THIS headword,
not a different word sharing one kanji, not a compound of it. Correct
inflections/compounds of the headword are fine. Note the EXAMPLE may use the
expression correctly even if the MEANING is wrong — judge the MEANING
against the EXPRESSION itself.

Answer with ONLY the numbers of entries whose MEANING is wrong — one number
per line, nothing else. If every entry is correct, output exactly:
ALL-CORRECT

Entries:
"""


def batch_verify(entries, out_path):
    body = '\n'.join(
        f'{j + 1}. EXPRESSION: {e[1]} | MEANING: {e[2]} | EXAMPLE: {e[3]}'
        for j, e in enumerate(entries))
    payload = json.dumps({'model': MODEL, 'messages': [
        {'role': 'system', 'content': STRICT_PROMPT},
        {'role': 'user', 'content': body}],
        'max_tokens': 400, 'temperature': 0.0}).encode()
    req = u.Request(URL, data=payload, headers={
        'Authorization': 'Bearer ' + API_KEY,
        'Content-Type': 'application/json'})
    for attempt in range(4):
        try:
            r = json.loads(u.urlopen(req, timeout=300).read().decode())
            content = r['choices'][0]['message']['content'] or ''
            out_path.write_text(content, encoding='utf-8')
            return content
        except Exception as e:
            wait = min(20 * (2 ** attempt), 300)
            print(f'  retry {attempt + 1} ({str(e)[:60]}); waiting {wait}s',
                  flush=True)
            time.sleep(wait)
    return None


def main():
    flagged = json.load(open(ROOT / 'output/contamination_flagged.json'))
    confirmed_ids = {f['id'] for f in
                     json.load(open(ROOT / 'output/contamination_confirmed.json'))}
    todo = [f for f in flagged if f['id'] not in confirmed_ids]
    print(f'{len(flagged)} flagged, {len(confirmed_ids)} already confirmed, '
          f'{len(todo)} to batch-reverify', flush=True)

    con = sqlite3.connect(f'file:{COLLECTION}?mode=ro', uri=True, timeout=10)
    con.create_collation('unicase', lambda a, b: (a > b) - (a < b))

    out_dir = ROOT / 'data/repair/contamination_strict'
    out_dir.mkdir(parents=True, exist_ok=True)

    strict = []
    strict_path = ROOT / 'output/contamination_confirmed_strict.json'
    if strict_path.exists():
        strict = json.load(open(strict_path))
    done_keys = {s['id'] for s in strict}

    t0 = time.time()
    for i in range(0, len(todo), CHUNK):
        chunk = todo[i:i + CHUNK]
        if all(f['id'] in done_keys for f in chunk):
            continue
        entries = []
        for f in chunk:
            row = con.execute('SELECT flds FROM notes WHERE id = ?',
                              (f['id'],)).fetchone()
            if not row:
                continue
            p = row[0].split('\x1f')
            ex1 = p[4][:80] if len(p) > 4 else ''
            entries.append((f['id'], strip_html(p[0]),
                            strip_html(p[1])[:80], strip_html(ex1)))
        content = batch_verify(entries, out_dir / f'strict_{i // CHUNK:03d}.txt')
        if content is None:
            print(f'chunk {i // CHUNK}: FAILED (all retries)', flush=True)
            continue
        if 'ALL-CORRECT' not in content:
            for line in content.strip().split('\n'):
                m = re.match(r'^(\d+)', line.strip())
                if m:
                    idx = int(m.group(1)) - 1
                    if 0 <= idx < len(entries):
                        nid, expr, meaning, _ = entries[idx]
                        strict.append({'id': nid, 'expr': expr,
                                       'meaning': meaning,
                                       'reason': line.strip()})
        done_keys.update(e[0] for e in entries)
        strict_path.write_text(json.dumps(strict, ensure_ascii=False,
                                          indent=1), encoding='utf-8')
        done = i + len(chunk)
        rate = done / max(time.time() - t0, 1)
        eta = (len(todo) - done) / max(rate, 0.01) / 60
        print(f'{done}/{len(todo)} checked, {len(strict)} strict-confirmed, '
              f'eta {eta:.0f}m', flush=True)
    con.close()
    print(f'STRICT VERIFY COMPLETE: {len(strict)} confirmed', flush=True)


if __name__ == '__main__':
    main()
