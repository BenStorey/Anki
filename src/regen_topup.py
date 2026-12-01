#!/usr/bin/env python3
"""Top-up pass: regenerate the under-delivered subset.

Reads /tmp/regen_missing_ids.json (note ids), fetches expr|reading per-note
(ro connections, Anki-safe), regenerates into contamination_regen/topup_*.
Resumable per-chunk like the main run.
"""
import importlib.util
import json
import re
import sqlite3
import time
from pathlib import Path

ROOT = Path('/home/ben/dev/sino-korean')
COLLECTION = Path('/home/ben/snap/anki-desktop/common/User 1/collection.anki2')
CHUNK = 20

spec = importlib.util.spec_from_file_location(
    'g', str(ROOT / 'src/generate_all_fixes.py'))
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)

ids = json.load(open('/tmp/regen_missing_ids.json'))
print(f'{len(ids)} notes to top-up', flush=True)

out_dir = ROOT / 'data/repair/contamination_regen'
ok = 0
t0 = time.time()
for i in range(0, len(ids), CHUNK):
    chunk_ids = ids[i:i + CHUNK]
    out = out_dir / f'topup_{i // CHUNK:03d}.txt'
    if out.exists() and '===word:' in out.read_text(encoding='utf-8'):
        ok += len(chunk_ids)
        continue
    lines = []
    for nid in chunk_ids:
        con = sqlite3.connect(f'file:{COLLECTION}?mode=ro', uri=True,
                              timeout=5)
        try:
            row = con.execute('SELECT flds FROM notes WHERE id = ?',
                              (nid,)).fetchone()
        finally:
            con.close()
        if not row:
            continue
        p = row[0].split('\x1f')
        expr = re.sub(r'<[^>]+>', '', p[0]).strip()
        reading = re.sub(r'<[^>]+>', '', p[2]).strip() if len(p) > 2 else ''
        lines.append(f'{expr}|{reading}')
    if not lines:
        continue
    if g.generate_batch('jp_words', lines, out):
        ok += len(lines)
        print(f'topup chunk {i // CHUNK}: ok {len(lines)}', flush=True)
    else:
        out.unlink(missing_ok=True)
        print(f'topup chunk {i // CHUNK}: FAILED', flush=True)
print(f'TOP-UP COMPLETE: {ok}/{len(ids)}', flush=True)
