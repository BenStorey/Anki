#!/usr/bin/env python3
"""Regenerate the 265 old-format KO notes (the vendor-audio batch).

Their examples are in the legacy '(ko)/(ja)/(en)' triple-crammed shape;
regenerating gives them the standard 3-triplet format every other note has.
Input: /tmp/ko_regen_265.json (note id + word|meaning lines).
Output: data/repair/ko_examples_265/ — NO DB writes (review-before-apply).
"""
import importlib.util
import json
import sys
import time
from pathlib import Path

ROOT = Path('/home/ben/dev/sino-korean')
spec = importlib.util.spec_from_file_location(
    'g', str(ROOT / 'src/generate_all_fixes.py'))
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)

items = json.load(open('/tmp/ko_regen_265.json'))
lines = [it['line'] for it in items]
print(f'{len(lines)} notes to regenerate', flush=True)

out_dir = ROOT / 'data/repair/ko_examples_265'
out_dir.mkdir(parents=True, exist_ok=True)

CHUNK = 20
ok = 0
t0 = time.time()
for i in range(0, len(lines), CHUNK):
    chunk = lines[i:i + CHUNK]
    out = out_dir / f'ko265_{i // CHUNK:03d}.txt'
    if out.exists() and '===word:' in out.read_text(encoding='utf-8'):
        ok += len(chunk)
        continue
    if g.generate_batch('ko_examples', chunk, out):
        ok += len(chunk)
        print(f'chunk {i // CHUNK}: ok {len(chunk)} ({time.time() - t0:.0f}s)',
              flush=True)
    else:
        out.unlink(missing_ok=True)
        print(f'chunk {i // CHUNK}: FAILED', flush=True)
print(f'DONE: {ok}/{len(lines)}', flush=True)
