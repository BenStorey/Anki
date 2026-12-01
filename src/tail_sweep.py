#!/usr/bin/env python3
"""Tail sweep: generate content for the 444 short no-example notes.

Splits by expression type:
  - word-ish → jp_words prompt (example sets) — STAY in Japanese
  - sentence-ish → jp_sentences prompt (translations) — will be moved to
    Japanese Sentences at apply time (they're sentence-notes by nature)

Read-only against the collection (per-note connections, Anki-safe).
Outputs to data/repair/tail_sweep/ — NO DB writes.
"""
import importlib.util
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path('/home/ben/dev/sino-korean')
COLLECTION = Path('/home/ben/snap/anki-desktop/common/User 1/collection.anki2')
JP_ENHANCED_MID = 1738229000
CHUNK = 20

spec = importlib.util.spec_from_file_location(
    'g', str(ROOT / 'src/generate_all_fixes.py'))
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)


def scan():
    """Scan + split the short no-example notes. Caches to /tmp."""
    cache = Path('/tmp/tail_sweep_cache.json')
    if cache.exists():
        return json.load(open(cache))
    words = []
    sentences = []
    for (nid, flds) in _iter_notes():
        p = flds.split('\x1f')
        expr = re.sub(r'<[^>]+>', '', p[0]).strip()
        if len(expr) > 12 or any(c in expr for c in '。？！'):
            continue
        if len(p) > 4 and p[4].strip():
            continue  # has examples
        reading = re.sub(r'<[^>]+>', '', p[2]).strip() if len(p) > 2 else ''
        if re.search(r'は|が|を', expr) or expr.endswith(
                ('だ', 'です', 'ます', 'か', 'ね', 'よ')):
            sentences.append({'id': nid, 'expr': expr, 'reading': reading})
        else:
            words.append({'id': nid, 'expr': expr, 'reading': reading})
    data = {'words': words, 'sentences': sentences}
    cache.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    return data


def _iter_notes():
    con = sqlite3.connect(f'file:{COLLECTION}?mode=ro', uri=True, timeout=10)
    con.create_collation('unicase', lambda a, b: (a > b) - (a < b))
    for (nid, flds) in con.execute(
            'SELECT id, flds FROM notes WHERE mid = ?', (JP_ENHANCED_MID,)):
        yield nid, flds
    con.close()


def run_job(job, items, out_prefix):
    ok = 0
    lines = []
    for it in items:
        if job == 'jp_words':
            lines.append(f"{it['expr']}|{it['reading']}")
        else:
            lines.append(it['expr'])
    for i in range(0, len(lines), CHUNK):
        chunk = lines[i:i + CHUNK]
        out = ROOT / 'data/repair/tail_sweep' / f'{out_prefix}_{i // CHUNK:03d}.txt'
        if out.exists() and ('===word:' in out.read_text(encoding='utf-8')
                             or '===sentence:' in out.read_text(encoding='utf-8')):
            ok += len(chunk)
            continue
        if g.generate_batch(job, chunk, out):
            ok += len(chunk)
            print(f'{out_prefix} chunk {i // CHUNK}: ok {len(chunk)}',
                  flush=True)
        else:
            out.unlink(missing_ok=True)
            print(f'{out_prefix} chunk {i // CHUNK}: FAILED', flush=True)
        time.sleep(1.0)
    print(f'{out_prefix}: {ok}/{len(lines)}', flush=True)
    return ok


def main():
    data = scan()
    words, sentences = data['words'], data['sentences']
    print(f'tail sweep: {len(words)} word-ish, {len(sentences)} sentence-ish',
          flush=True)
    (ROOT / 'data/repair/tail_sweep').mkdir(parents=True, exist_ok=True)
    ok_w = run_job('jp_words', words, 'tw')
    ok_s = run_job('jp_sentences', sentences, 'ts')
    print(f'TAIL SWEEP COMPLETE: words {ok_w}/{len(words)}, '
          f'sentences {ok_s}/{len(sentences)}', flush=True)


if __name__ == '__main__':
    main()
