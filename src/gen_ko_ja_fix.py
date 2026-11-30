#!/usr/bin/env python3
"""Generate missing JA translations for KO example sentences.

1,264 notes have the KO sentence duplicated into the JA slot (LLM drift in
the original generation). Regenerates ja1 only (ko1/en1 are correct) via
the deepseek-flash pipeline → data/repair/ko_ja_fix/.
"""
import json
import re
import urllib.request
import time
from pathlib import Path

ROOT = Path('/home/ben/dev/sino-korean')
items = json.load(open(ROOT / 'output/ja_missing.json'))
print(f'{len(items)} notes needing JA')

# reuse the module's URL/MODEL/API_KEY by importing it
import importlib.util
spec = importlib.util.spec_from_file_location(
    'g', str(ROOT / 'src/generate_all_fixes.py'))
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)
MODEL, URL, API_KEY = g.MODEL, g.URL, g.API_KEY

PROMPT = """Translate each numbered Korean sentence into natural Japanese.

Rules:
- Output format per sentence, exactly:
===sentence: <the korean sentence>===
Translation: <natural japanese translation>
- Polite register (해요체 → です/ます).
- No romanisation, no notes, no English.
- Keep the meaning exactly; do not answer the question, translate it.

Sentences:
"""


def gen_batch(lines, out_path):
    body = '\n'.join(f'{i + 1}. {l}' for i, l in enumerate(lines))
    payload = json.dumps({
        'model': MODEL,
        'messages': [{'role': 'system', 'content': PROMPT},
                     {'role': 'user', 'content': body}],
        'max_tokens': 8000,
        'temperature': 0.4,
    }).encode()
    req = urllib.request.Request(URL, data=payload, headers={
        'Authorization': 'Bearer ' + API_KEY,
        'Content-Type': 'application/json'})
    for attempt in range(5):
        try:
            r = json.loads(urllib.request.urlopen(req, timeout=300).read().decode())
            out_path.write_text(r['choices'][0]['message']['content'],
                                encoding='utf-8')
            return True
        except Exception as e:
            wait = min(15 * (2 ** attempt), 240)
            print(f'  retry {attempt + 1} ({e}); waiting {wait}s', flush=True)
            time.sleep(wait)
    return False


out_dir = ROOT / 'data/repair/ko_ja_fix'
out_dir.mkdir(parents=True, exist_ok=True)
CHUNK = 20
total = 0
sentences = [it['ko1'] for it in items]
for i in range(0, len(sentences), CHUNK):
    chunk = sentences[i:i + CHUNK]
    out = out_dir / f'ja_{i // CHUNK:03d}.txt'
    if gen_batch(chunk, out):
        total += len(chunk)
        print(f'chunk {i // CHUNK}: ok {len(chunk)}', flush=True)
    else:
        out.unlink(missing_ok=True)
        print(f'chunk {i // CHUNK}: FAILED', flush=True)
print('total translated:', total)
