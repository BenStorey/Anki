#!/usr/bin/env python3
"""Regenerate meanings+nuance for the 1,289 confirmed-contaminated JP notes.

Batched (20/call ≈ 65 calls) using the proven jp_words prompt. Output to
data/repair/contamination_regen/ — NO database writes (Ben reviews first).

The strict-confirmed list carries (id, expr, meaning); the regeneration
input line format is 'expr|reading' so we pull readings from the collection
(ro read at start).
"""
import importlib.util
import json
import re
import sqlite3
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


def main():
    strict = json.load(open(ROOT / 'output/contamination_confirmed_strict.json'))
    print(f'{len(strict)} notes to regenerate', flush=True)

    # ro read: expression → reading (per-note connections, Anki-safe)
    lines = []
    missing_note = 0
    for s in strict:
        con = sqlite3.connect(f'file:{COLLECTION}?mode=ro', uri=True,
                              timeout=5)
        try:
            row = con.execute('SELECT flds FROM notes WHERE id = ?',
                              (s['id'],)).fetchone()
        finally:
            con.close()
        if not row:
            missing_note += 1
            continue
        p = row[0].split('\x1f')
        expr = re.sub(r'<[^>]+>', '', p[0]).strip()
        reading = re.sub(r'<[^>]+>', '', p[2]).strip() if len(p) > 2 else ''
        lines.append(f'{expr}|{reading}')
    print(f'{len(lines)} lines built ({missing_note} notes missing)',
          flush=True)

    out_dir = ROOT / 'data/repair/contamination_regen'
    out_dir.mkdir(parents=True, exist_ok=True)

    ok = 0
    t0 = time.time()
    for i in range(0, len(lines), CHUNK):
        chunk = lines[i:i + CHUNK]
        out = out_dir / f'regen_{i // CHUNK:03d}.txt'
        # skip already-generated chunks (resumable)
        if out.exists() and '===word:' in out.read_text(encoding='utf-8'):
            ok += len(chunk)
            continue
        if g.generate_batch('jp_words', chunk, out):
            ok += len(chunk)
        else:
            out.unlink(missing_ok=True)
            print(f'chunk {i // CHUNK}: FAILED', flush=True)
        done = i + len(chunk)
        rate = done / max(time.time() - t0, 1)
        eta = (len(lines) - done) / max(rate, 0.01) / 60
        print(f'{done}/{len(lines)} generated, eta {eta:.0f}m', flush=True)
    print(f'REGENERATION COMPLETE: {ok}/{len(lines)}', flush=True)


if __name__ == '__main__':
    main()
