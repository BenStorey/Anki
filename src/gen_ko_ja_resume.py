import importlib.util
import json
import re
import time
import urllib.request
from pathlib import Path

ROOT = Path('/home/ben/dev/sino-korean')
todo = json.load(open('/tmp/ja_todo2.json'))
spec = importlib.util.spec_from_file_location(
    'g', str(ROOT / 'src/generate_all_fixes.py'))
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)
sys_p = """Translate each numbered Korean sentence into natural Japanese.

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
    payload = json.dumps({'model': g.MODEL, 'messages': [
        {'role': 'system', 'content': sys_p},
        {'role': 'user', 'content': body}],
        'max_tokens': 8000, 'temperature': 0.4}).encode()
    req = urllib.request.Request(g.URL, data=payload, headers={
        'Authorization': 'Bearer ' + g.API_KEY,
        'Content-Type': 'application/json'})
    for attempt in range(5):
        try:
            r = json.loads(urllib.request.urlopen(req, timeout=300).read().decode())
            out_path.write_text(r['choices'][0]['message']['content'],
                                encoding='utf-8')
            return True
        except Exception as e:
            wait = min(15 * (2 ** attempt), 240)
            print(f'retry {attempt + 1} ({e}); waiting {wait}s', flush=True)
            time.sleep(wait)
    return False


out_dir = ROOT / 'data/repair/ko_ja_fix'
CHUNK = 20
total = 0
for i in range(0, len(todo), CHUNK):
    chunk = todo[i:i + CHUNK]
    out = out_dir / f'ja3_{i // CHUNK:03d}.txt'
    if gen_batch(chunk, out):
        total += len(chunk)
        print(f'chunk {i // CHUNK}: ok {len(chunk)}', flush=True)
    else:
        out.unlink()
        print(f'chunk {i // CHUNK}: FAILED', flush=True)
print('total:', total)
