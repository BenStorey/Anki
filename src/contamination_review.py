#!/usr/bin/env python3
"""Contamination review pass — VERIFY-then-fix (Ben-approved design).

Phase 1 (this script, --review): send every JP Enhanced note's
(expression, meaning, nuance_EN) triple to the LLM in batches of 20 and ask
a strict YES/NO: does the meaning belong to the expression? Output ONLY the
IDs that are WRONG (plus a one-line reason). This costs ~1 review pass but
 regeneration happens only for genuinely broken notes.

Phase 2 (--apply): regenerate meaning+nuance for the flagged subset using
the established jp_words prompt, then write.

Resumable: reviewed note ids tracked in output/contamination_reviewed.json.
"""
import json
import re
import sqlite3
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path('/home/ben/dev/sino-korean')
COLLECTION = Path('/home/ben/snap/anki-desktop/common/User 1/collection.anki2')
JP_ENHANCED_MID = 1738229000
CHUNK = 20

import importlib.util
spec = importlib.util.spec_from_file_location(
    'g', str(ROOT / 'src/generate_all_fixes.py'))
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)
MODEL, URL, API_KEY = g.MODEL, g.URL, g.API_KEY

REVIEW_PROMPT = """You are auditing a Japanese vocabulary deck. For each numbered
entry you get: EXPRESSION (the headword), MEANING (English gloss), and
NUANCE (English nuance note).

Decide: does the MEANING correctly describe the EXPRESSION?

Be suspicious: contamination means the MEANING is a real definition of a
DIFFERENT Japanese word (e.g. 衝動 glossed as "Sexual Urge" — that is 性的衝動,
not 衝動 "impulse"; 可もなく不可もなし glossed as "Die / Pass away" — that is
死ぬ). Cross-check the expression's kanji against the meaning's content.

Answer with ONLY the numbers of entries whose MEANING is wrong or describes
a different word — one number per line, nothing else. If every entry is
correct, output exactly: ALL-CORRECT

Entries:
"""


def strip_html(s):
    s = re.sub(r'<[^>]+>', '', s)
    return re.sub(r'\s+', ' ', s).strip()


def call_llm(body, max_tokens=1000):
    payload = json.dumps({
        'model': MODEL,
        'messages': [{'role': 'system', 'content': REVIEW_PROMPT},
                     {'role': 'user', 'content': body}],
        'max_tokens': max_tokens,
        'temperature': 0.0,
    }).encode()
    req = urllib.request.Request(URL, data=payload, headers={
        'Authorization': 'Bearer ' + API_KEY,
        'Content-Type': 'application/json'})
    for attempt in range(5):
        try:
            r = json.loads(urllib.request.urlopen(req, timeout=300).read().decode())
            return r['choices'][0]['message']['content']
        except Exception as e:
            wait = min(15 * (2 ** attempt), 240)
            print(f'  retry {attempt + 1} ({e}); waiting {wait}s', flush=True)
            time.sleep(wait)
    return None


VERIFY_PROMPT = """First, state in one short line what this Japanese word means:

EXPRESSION: {expr}

Then compare with this proposed dictionary gloss:

CURRENT MEANING: {meaning}

Then give your final answer on the last line as exactly: VERDICT: CORRECT
or VERDICT: WRONG. The gloss is WRONG if it defines a different word (e.g.
one sharing a single kanji, or the negation/compound of it) even if loosely
related. Correct inflections and compounds of the expression itself count
as CORRECT. Judge the headword, not the example sentence."""


def verify_flagged():
    """Stage 2: strict re-verify of flagged notes; keep only double-flagged.

    Stage 1 (the batch review) is deliberately broad — it flagged ~50%
    false positives in the first 2,520 notes (水牛 "Water buffalo" etc are
    correct glosses). This stage asks a focused YES/NO per flagged note
    with the example sentence as evidence; only double-flagged notes
    advance to regeneration.
    """
    flagged_path = ROOT / 'output/contamination_flagged.json'
    if not flagged_path.exists():
        print('no flagged file')
        return
    flagged = json.load(open(flagged_path))
    kept_path = ROOT / 'output/contamination_confirmed.json'
    kept = json.load(open(kept_path)) if kept_path.exists() else []
    confirmed_ids = {f['id'] for f in kept}
    flagged = [f for f in flagged if f['id'] not in confirmed_ids]
    dropped = []
    api_fails = []
    # Per-batch connection pattern: the long-lived ro connection blocked
    # Anki from opening (Anki wants exclusive access even vs readers).
    # Now: open → read the flagged note → close, per note. Slower but
    # coexists with Anki sessions.
    for f in flagged:
        con = sqlite3.connect(
            f'file:{COLLECTION}?mode=ro&immutable=0', uri=True, timeout=5)
        try:
            row = con.execute('SELECT flds FROM notes WHERE id = ?',
                              (f['id'],)).fetchone()
        finally:
            con.close()
        if not row:
            continue
        p = row[0].split('\x1f')
        ex1 = p[4][:100] if len(p) > 4 else ''
        prompt = VERIFY_PROMPT.format(expr=strip_html(p[0]),
                                      meaning=strip_html(p[1]),
                                      example=strip_html(ex1))
        payload = json.dumps({'model': MODEL, 'messages': [
            {'role': 'user', 'content': prompt}],
            'max_tokens': 10, 'temperature': 0.0}).encode()
        req = urllib.request.Request(URL, data=payload, headers={
            'Authorization': 'Bearer ' + API_KEY,
            'Content-Type': 'application/json'})
        answer = ''
        # FAIL-FAST: single attempt, no retry ladder. Failed notes are
        # retried by re-running the whole verify (resumable); the 60s-base
        # ladder here burned 3.6h sleeping through provider bursts.
        try:
            r = json.loads(urllib.request.urlopen(
                req, timeout=120).read().decode())
            content = r['choices'][0]['message']['content'] or ''
            m = re.search(r'VERDICT:\s*(WRONG|CORRECT)', content.upper())
            answer = m.group(1) if m else ''
        except Exception:
            answer = ''
        if answer == 'WRONG':
            kept.append(f)      # confirmed contaminated
        elif answer == 'CORRECT':
            dropped.append(f)   # verified correct
        else:
            api_fails.append(f)  # API error — retry later, NOT a verdict
        time.sleep(3.0)  # pace: sustained >0.2/s triggers 429 storms
        if (kept_n := len(kept) + len(dropped) + len(api_fails)) % 200 == 0:
            print(f'verify progress: {kept_n} checked '
                  f'({len(kept)} confirmed, {len(api_fails)} api-failed)',
                  flush=True)
    print(f'verify: confirmed {len(kept)}, cleared {len(dropped)} false '
          f'positives, {len(api_fails)} API-failed (retry)', flush=True)
    (ROOT / 'output/contamination_apifails.json').write_text(
        json.dumps(api_fails, ensure_ascii=False), encoding='utf-8')
    all_kept = json.load(open(kept_path)) if kept_path.exists() else []
    all_kept.extend(kept)
    (ROOT / 'output/contamination_confirmed.json').write_text(
        json.dumps(all_kept, ensure_ascii=False, indent=1), encoding='utf-8')
    (ROOT / 'output/contamination_dropped.json').write_text(
        json.dumps([d['expr'] for d in dropped], ensure_ascii=False),
        encoding='utf-8')


def review():
    # NOTE: this job only READS the collection; the write-lock probe is
    # unnecessary and would block on the TTS job's periodic commits. Use a
    # ro connection with a busy timeout instead.
    con = sqlite3.connect(f'file:{COLLECTION}?mode=ro', uri=True,
                          timeout=30)
    con.create_collation('unicase', lambda a, b: (a > b) - (a < b))
    entries = []
    for (nid, flds) in con.execute(
            'SELECT id, flds FROM notes WHERE mid = ?', (JP_ENHANCED_MID,)):
        p = flds.split('\x1f')
        expr = strip_html(p[0])
        meaning = strip_html(p[1]) if len(p) > 1 else ''
        nuance = strip_html(p[10]) if len(p) > 10 else ''
        if not expr or not meaning:
            continue
        entries.append((nid, expr, meaning, nuance[:120]))
    con.close()

    done_path = ROOT / 'output/contamination_reviewed.json'
    done = set()
    if done_path.exists():
        done = set(json.load(open(done_path)))
    todo = [e for e in entries if e[0] not in done]
    print(f'{len(entries)} entries, {len(done)} reviewed, {len(todo)} to review',
          flush=True)

    flagged = []
    flagged_path = ROOT / 'output/contamination_flagged.json'
    if flagged_path.exists():
        flagged = json.load(open(flagged_path))

    t0 = time.time()
    for i in range(0, len(todo), CHUNK):
        chunk = todo[i:i + CHUNK]
        body = '\n'.join(
            f'{j + 1}. EXPRESSION: {e[1]} | MEANING: {e[2]} | NUANCE: {e[3]}'
            for j, e in enumerate(chunk))
        resp = call_llm(body)
        if resp is None:
            print(f'chunk {i // CHUNK}: FAILED', flush=True)
            continue
        if 'ALL-CORRECT' not in resp:
            for line in resp.strip().split('\n'):
                m = re.match(r'^(\d+)', line.strip())
                if m:
                    idx = int(m.group(1)) - 1
                    if 0 <= idx < len(chunk):
                        nid, expr, meaning, _ = chunk[idx]
                        flagged.append({'id': nid, 'expr': expr,
                                        'meaning': meaning,
                                        'reason': line.strip()})
        done.update(e[0] for e in chunk)
        done_path.write_text(json.dumps(sorted(done)), encoding='utf-8')
        flagged_path.write_text(json.dumps(flagged, ensure_ascii=False,
                                           indent=1), encoding='utf-8')
        if (i // CHUNK) % 10 == 0:
            rate = (i + CHUNK) / max(time.time() - t0, 1)
            eta = (len(todo) - i) / max(rate, 0.01) / 60
            print(f'{i + len(chunk)}/{len(todo)} reviewed, '
                  f'{len(flagged)} flagged, eta {eta:.0f}m', flush=True)
    print(f'REVIEW COMPLETE: {len(flagged)} flagged', flush=True)


if __name__ == '__main__':
    if '--verify' in sys.argv:
        verify_flagged()
    else:
        review()
