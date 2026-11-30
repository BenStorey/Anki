#!/usr/bin/env python3
"""Generate Korean TTS audio for all Korean Vocab notes missing a
[sound:...] ref, using edge-tts (ko-KR-SunHiNeural — the curriculum voice).

- Writes mp3s into the Anki media dir:
  /home/ben/snap/anki-desktop/common/User 1/collection.media/<speak>.mp3
- Refuses to run if Anki is open (write-lock probe).
- 0.4s pace limiter; resumable (skips existing files + existing refs).
- Updates notes.f3 = [sound:<speak>.mp3] by note id (no LIKE matching).
- Records failures to output/tts_fails.json for retry.
"""
import re
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

VOICE = 'ko-KR-SunHiNeural'
COLLECTION = Path('/home/ben/snap/anki-desktop/common/User 1/collection.anki2')
MEDIA = Path('/home/ben/snap/anki-desktop/common/User 1/collection.media')
KO_VOCAB_MID = 1738228000
PACE = 0.4


def check_anki_closed():
    try:
        con = sqlite3.connect(str(COLLECTION), timeout=3)
        con.execute('BEGIN IMMEDIATE')
        con.execute('ROLLBACK')
        con.close()
    except Exception as e:
        sys.exit(f'ABORT: collection locked ({e}) — close Anki')


def clean_word(word):
    """Strip parenthetical grammar annotations for TTS: 挙手 （する） → 挙手"""
    w = re.sub(r'[（(].*?[)）]', '', word)
    w = re.sub(r'\s+', ' ', w).strip()
    return w


def gen_clip(word, out_path):
    cmd = ['edge-tts', '--voice', VOICE, '--text', word,
           '--write-media', str(out_path)]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=30)
        if r.returncode == 0 and out_path.exists() \
                and out_path.stat().st_size > 2000:
            return True
    except Exception:
        pass
    if out_path.exists():
        out_path.unlink()
    return False


def main():
    check_anki_closed()
    MEDIA.mkdir(parents=True, exist_ok=True)

    con = sqlite3.connect(str(COLLECTION))
    con.create_collation('unicase', lambda a, b: (a > b) - (a < b))
    cur = con.cursor()
    todo = []
    for (nid, flds) in cur.execute(
            'SELECT id, flds FROM notes WHERE mid = ?',
            (KO_VOCAB_MID,)).fetchall():
        p = flds.split('\x1f')
        word = p[0].strip()
        f3 = p[3].strip() if len(p) > 3 else ''
        if f3.startswith('[sound:'):
            continue
        speak = clean_word(word)
        if not speak:
            continue
        todo.append((nid, speak, word))
    print(f'{len(todo)} words need audio', flush=True)

    fails = []
    t0 = time.time()
    for i, (nid, speak, word) in enumerate(todo):
        out = MEDIA / f'{speak}.mp3'
        if not out.exists():
            if not gen_clip(speak, out):
                fails.append(speak)
                time.sleep(1.0)
                continue
            time.sleep(PACE)
        row = cur.execute('SELECT flds FROM notes WHERE id = ?',
                          (nid,)).fetchone()
        p = row[0].split('\x1f')
        while len(p) < 4:
            p.append('')
        if not p[3].strip().startswith('[sound:'):
            p[3] = f'[sound:{speak}.mp3]'
            cur.execute('UPDATE notes SET flds = ?, usn = -1 WHERE id = ?',
                        ('\x1f'.join(p[:15]), nid))
        if i % 100 == 0 and i:
            con.commit()  # periodic: crash-safe
        if i % 50 == 0 and i:
            rate = i / max(time.time() - t0, 1)
            eta = (len(todo) - i) / max(rate, 0.01) / 60
            print(f'{i}/{len(todo)} ({rate:.1f}/s) eta {eta:.0f}m', flush=True)
    con.commit()
    con.close()
    print(f'done; fails: {len(fails)}', flush=True)
    if fails:
        import json
        (Path('/home/ben/dev/sino-korean/output') / 'tts_fails.json').write_text(
            json.dumps(fails, ensure_ascii=False), encoding='utf-8')


if __name__ == '__main__':
    main()
