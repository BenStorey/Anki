#!/usr/bin/env python3
"""generate_all_fixes.py — generate ALL pending LLM content to disk (no DB writes).

Per Ben's instruction (2026-11-30): generate everything first, review, apply later.

Jobs:
  ko_examples   — KO examples (KO+JA+EN trios) for 6,390 Korean Vocab notes
                  beyond the original batch_001_110 coverage
  jp_words      — Meaning+Nuance regen for 293 short-word substring-bug victims
  jp_examples   — full example sets for 1,968 JP Enhanced notes without examples
  jp_sentences  — EN translation of the Expression for 3,182 moved sentence-notes
                  (rescue as sentence cards; junk fields cleared at apply time)
  jp_legacy     — full Enhanced fields for the 106 legacy word-notes parked in
                  Japanese (Old) (3-field old model → promote)

Output: data/repair/{job}/out_NNNN.txt  (===word: blocks, resumable, git-committed)
Writes NOTHING to the Anki collection. Apply is a separate reviewed step.

Usage:
    python3 src/generate_all_fixes.py [--jobs ko_examples,jp_words,...] [--limit N]
    python3 src/generate_all_fixes.py --status
"""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HOME = Path.home()
ROOT = HOME / 'dev/sino-korean'
COLLECTION = HOME / 'snap/anki-desktop/common/User 1/collection.anki2'
OUT_ROOT = ROOT / 'data/repair'
API_KEY = next((l.split('=', 1)[1].strip().strip('"').strip("'")
                for l in open(HOME / '.hermes' / '.env')
                if l.startswith('OPENROUTER_API_KEY=')), None)
MODEL = 'deepseek/deepseek-v4-flash'
URL = 'https://openrouter.ai/api/v1/chat/completions'
CHUNK = 20
RUN_STAMP = time.strftime('run_%Y%m%d_%H%M%S')

# ─────────────────────────── prompts ───────────────────────────
PROMPTS = {
    'ko_examples': """You produce Korean vocabulary example sentences for an advanced learner
who knows Japanese. For EACH Korean word, write THREE example sentences.
For each sentence output exactly three lines in this order:
Korean sentence (polite 해요 style)
Japanese translation (natural, grammatically parallel)
English translation
Rules: natural modern Korean, complete sentences, use polite register.
Output format per word:
===word: WORD===
1. <korean>
<japanese>
<english>
2. <korean>
<japanese>
<english>
3. <korean>
<japanese>
<english>""",
    'jp_words': """You produce Japanese vocabulary flashcard fields for an N1 learner.
Input lines: word|reading   (this is ALL you are given — generate everything else yourself)
For EACH word output exactly:
===word: WORD===
Meaning: clean English gloss, 1-5 words
Nuance_EN: English, 1-2 sentences on meaning/usage/register
Nuance_JP: Japanese, 1-2 sentences on the nuance
Rules: ===word: header matches input exactly; blank line after each block.""",
    'jp_examples': """You produce Japanese vocabulary flashcard example sentences for an N1 learner.
Input lines: word|reading
For EACH word output exactly:
===word: WORD===
Example1: natural Japanese sentence (です/ます), COMPLETE and grammatical
Example1_EN: natural English translation
Example2: natural Japanese sentence
Example2_EN: English translation
Example3: natural Japanese sentence
Example3_EN: English translation
Rules: ===word: header matches input exactly; all examples natural polite register.""",
    'jp_sentences': """You translate Japanese sentences into natural English.
Input lines: sentences (one per line). For EACH sentence output exactly:
===sentence: SENTENCE===
Translation: natural English translation
Rules: translate THE SENTENCE AS GIVEN — do not add context or guess missing
words; ===sentence: header matches the input exactly.""",
    'jp_legacy': """You produce Japanese vocabulary flashcard fields for an N1 learner.
Input lines: word|reading|meaning   (meaning is provided — use it as the base)
For EACH word output exactly:
===word: WORD===
Meaning: the provided meaning, lightly cleaned (no HTML)
Nuance_EN: English, 1-2 sentences on meaning/usage/register
Nuance_JP: Japanese, 1-2 sentences on the nuance
Example1: natural Japanese sentence (です/ます)
Example1_EN: natural English translation
Example2: natural Japanese sentence
Example2_EN: English translation
Example3: natural Japanese sentence
Example3_EN: English translation""",
}


def unicase(a, b):
    return (a.lower() > b.lower()) - (a.lower() < b.lower())


def open_col_ro():
    con = sqlite3.connect(f'file:{COLLECTION}?mode=ro', uri=True)
    con.create_collation('unicase', unicase)
    return con


def collect_work():
    """Return {job: [prompt-line strings]}"""
    work = {}
    con = open_col_ro()
    # KO: 6,500 notes on Korean Vocab; skip words covered by batch_001_110
    covered = set(re.findall(r'===word: (.+?)===',
                  open(ROOT / 'data/sentences_raw/batch_001_110.txt',
                       encoding='utf-8').read()))
    for (flds,) in con.execute(
            'SELECT flds FROM notes WHERE mid = 1738228000'):
        p = flds.split('\x1f')
        word, meaning = p[0].strip(), p[1].strip()
        if word in covered:
            continue
        work.setdefault('ko_examples', []).append(f'{word}|{meaning}')
    # JP Enhanced notes
    victims = set(json.load(open(ROOT / 'output/jp_substr_victim_ids.json')))
    for (nid, flds) in con.execute('SELECT id, flds FROM notes WHERE mid = 1738229000'):
        p = flds.split('\x1f')
        expr = p[0].strip()
        reading = p[2].strip()
        if nid in victims and len(expr) <= 6:
            work.setdefault('jp_words', []).append(f'{expr}|{reading}')
            continue
        has_ex = len(p) > 4 and p[4].strip()
        if not has_ex and nid not in victims:
            work.setdefault('jp_examples', []).append(f'{expr}|{reading}')
        if nid in victims and len(expr) > 6:
            work.setdefault('jp_sentences', []).append(expr)
    # JP legacy word notes in Japanese (Old): 3-field old model
    did_old = con.execute(
        "SELECT id FROM decks WHERE name = 'Japanese (Old)'").fetchone()[0]
    for (flds,) in con.execute(
            'SELECT n.flds FROM cards c JOIN notes n ON c.nid = n.id '
            'WHERE c.did = ?', (did_old,)):
        p = flds.split('\x1f')
        if len(p) != 3:
            continue  # only the OLD 3-field model (legacy leftovers)
        expr = p[0].strip()
        if 'Grammar' in expr or '～' in expr:
            continue
        meaning = re.sub(r'<[^>]+>', '', p[1]).strip()
        reading = p[2].strip()
        work.setdefault('jp_legacy', []).append(f'{expr}|{reading}|{meaning}')
    con.close()
    return work


def generate_batch(job, lines, out_path):
    system = PROMPTS[job]
    body = '\n'.join(lines)
    payload = json.dumps({
        'model': MODEL,
        'messages': [{'role': 'system', 'content': system},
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
            text = r['choices'][0]['message']['content']
            out_path.write_text(text, encoding='utf-8')
            return True
        except Exception as e:
            wait = min(15 * (2 ** attempt), 240)
            print(f'  retry {attempt + 1} ({e}); waiting {wait}s', flush=True)
            time.sleep(wait)
    return False


def run_job(job, lines, limit):
    out_dir = OUT_ROOT / job
    out_dir.mkdir(parents=True, exist_ok=True)
    def _norm(s):
        return re.sub(r'\s+', '', s)
    done_words = set()
    pattern = '===sentence: ' if job == 'jp_sentences' else '===word: '
    for f in sorted(out_dir.glob('*.txt')):
        done_words.update(_norm(w) for w in
                          re.findall(re.escape(pattern) + r'(.+?)===',
                                     f.read_text(encoding='utf-8')))
    todo = [l for l in lines
            if _norm(l.split('|')[0].split('===')[0].strip()) not in done_words]
    if limit:
        todo = todo[:limit]
    print(f'{job}: {len(lines)} total, {len(done_words)} already done, {len(todo)} to generate',
          flush=True)
    ok = fail = 0
    t0 = time.time()
    for i in range(0, len(todo), CHUNK):
        chunk = todo[i:i + CHUNK]
        out_path = out_dir / (RUN_STAMP + f'_{i // CHUNK:05d}.txt')
        if generate_batch(job, chunk, out_path):
            ok += len(chunk)
        else:
            fail += len(chunk)
            out_path.unlink(missing_ok=True)
        done = i + len(chunk)
        rate = done / max(time.time() - t0, 1)
        eta_min = (len(todo) - done) / max(rate, 0.01) / 60
        print(f'  {done}/{len(todo)} (ok={ok} fail={fail}) eta {eta_min:.0f}min', flush=True)
    return ok, fail


def status():
    work = collect_work()
    print(f'{"job":15} {"pending":>8} {"done":>8}')
    for job, lines in work.items():
        out_dir = OUT_ROOT / job
        done = 0
        if out_dir.exists():
            for f in out_dir.glob('*.txt'):
                done += len(re.findall(r'===word: ', f.read_text(encoding='utf-8')))
                if job == 'jp_sentences':
                    done = sum(1 for f2 in out_dir.glob('*.txt')
                               for _ in re.findall(r'===sentence: ', f2.read_text(encoding='utf-8')))
                    break
        print(f'{job:15} {len(lines):8} {done:8}')


def main():
    if '--status' in sys.argv:
        status()
        return
    jobs_arg = None
    limit = None
    for i, a in enumerate(sys.argv):
        if a == '--jobs':
            jobs_arg = sys.argv[i + 1].split(',')
        if a == '--limit':
            limit = int(sys.argv[i + 1])
    work = collect_work()
    jobs = jobs_arg or list(work.keys())
    grand_ok = grand_fail = 0
    for job in jobs:
        if job not in work:
            print(f'unknown job {job}')
            continue
        ok, fail = run_job(job, work[job], limit)
        grand_ok += ok
        grand_fail += fail
    print(f'\nTOTAL generated: {grand_ok}, failed: {grand_fail}')
    print('Data lives in data/repair/ — commit to git before applying to Anki.')


if __name__ == '__main__':
    main()
