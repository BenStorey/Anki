#!/usr/bin/env python3
"""apply_all_fixes.py — THE apply step for all generated repairs.

SAFETY: refuses to run if Anki is open (write-lock probe), takes a full
collection backup first. Every write is idempotent (rerun-safe).

Jobs applied (in order):
  1. ko_examples   — 6,390 Korean Vocab notes: examples → fields f6-f14
  2. jp_words      — 292 victims: Meaning (f1) + Nuance_EN/JA (f10/f11)
  3. jp_examples   — no-example word notes: Example1-3 → f4-f9
  4. jp_sentences  — sentence-notes: Meaning (f1) = translation, clear
                     Nuance (f3) + Example1-3 (f4-f9) + Nuance_EN/JP (f10/f11)
  5. jp_legacy     — 106 old-model word notes → new JP Enhanced notes
                     (cards move to Japanese deck)
  6. jp_grammar    — 23 grammar notes hand-formatted → new JP Enhanced notes
  7. rename deck   — Japanese (Old) → Japanese Sentences
"""
import json
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

ROOT = Path('/home/ben/dev/sino-korean')
REPAIR = ROOT / 'data/repair'
COLLECTION = Path('/home/ben/snap/anki-desktop/common/User 1/collection.anki2')
BACKUP_DIR = ROOT / 'backups'
JP_ENHANCED_MID = 1738229000
KO_VOCAB_MID = 1738228000
LEGACY_JP_MID = 1351215240429
JP_ENHANCED_NFIELDS = 14

FIELD_LABELS = {
    'nuance_en': 'Nuance_EN', 'nuance_jp': 'Nuance_JP',
    'ex1': 'Example1', 'ex1_en': 'Example1_EN',
    'ex2': 'Example2', 'ex2_en': 'Example2_EN',
    'ex3': 'Example3', 'ex3_en': 'Example3_EN',
}


def AGGR(s):
    s = s.split('|')[0]
    s = re.sub(r'\s+', '', s)
    s = re.sub(r'[（(].*?[)）]', '', s)
    s = re.sub(r'&nbsp;|<[^>]+>|<br>', '', s)
    s = re.sub(r'[。、！？.!?~〜\-/&]', '', s)
    return s


def check_anki_closed():
    # decisive: acquire a write lock on the collection (Anki holds it when open)
    try:
        con = sqlite3.connect(str(COLLECTION), timeout=3)
        con.execute('BEGIN IMMEDIATE')
        con.execute('ROLLBACK')
        con.close()
        print('Anki-closed check: write lock acquired ✓')
    except Exception as e:
        sys.exit(f'ABORT: collection is locked ({e}). Close Anki and re-run.')


def make_backup():
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime('%Y%m%d_%H%M%S')
    backup = BACKUP_DIR / f'collection_pre_apply_{stamp}.anki2'
    src = sqlite3.connect(f'file:{COLLECTION}?mode=ro', uri=True)
    src.create_collation('unicase', lambda a, b: (a > b) - (a < b))
    dst = sqlite3.connect(str(backup))
    src.backup(dst)
    dst.close()
    src.close()
    print(f'backup: {backup}')


def parse_blocks(path, header_pattern):
    """Parse ===word:/===sentence: blocks → {key: {label: text}}"""
    result = {}
    for f in sorted(path.glob('*.txt')):
        text = f.read_text(encoding='utf-8', errors='replace')
        for block in re.split(r'===\w+: ', text)[1:]:
            he = block.find('===')
            if he == -1:
                # header without closing === (LLM drift): whole block is body
                key_raw, body = block, ''
                nl = key_raw.find('\n')
                if nl == -1:
                    continue
                key_raw, body = key_raw[:nl], key_raw[nl + 1:]
            else:
                key_raw, body = block[:he], block[he + 3:]
            fields = {}
            current = None
            for line in body.split('\n'):
                s = line.strip()
                if not s:
                    continue
                m = re.match(r'^([A-Za-z0-9_]+):\s*(.*)$', s)
                if m and m.group(1) in ('Meaning', 'Translation', 'Nuance',
                                        'Nuance_EN', 'Nuance_JP', 'Nuance_CN',
                                        'Example1', 'Example1_EN',
                                        'Example2', 'Example2_EN',
                                        'Example3', 'Example3_EN'):
                    current = m.group(1)
                    fields[current] = m.group(2).strip()
                elif current and (s.startswith(('1.', '2.', '3.'))
                                  or (line and not line.startswith(' ')
                                      and not s[:1].isdigit())):
                    # continuation lines for ko trios: first non-numbered line
                    # after a numbered line is the JP translation, then EN
                    pass
            result.setdefault(AGGR(key_raw), {}).update(fields)
    return result


def parse_ko_trios(path):
    """Korean trio format:
    ===word: WORD===
    1. <ko>
    <ja>
    <en>
    2. ...
    → {word: {'ko1':…, 'ja1':…, 'en1':…, …}}"""
    result = {}
    for f in sorted(path.glob('*.txt')):
        text = f.read_text(encoding='utf-8', errors='replace')
        for block in re.split(r'===word: ', text)[1:]:
            he = block.find('===')
            if he == -1:
                continue
            word = AGGR(block[:he])
            body = block[he + 3:]
            lines = [l.strip() for l in body.split('\n') if l.strip()]
            trios = {}
            idx = 0
            i = 0
            while i < len(lines):
                if re.match(r'^[123]\.\s', lines[i]):
                    idx = int(lines[i][0])
                    ko = lines[i][3:].strip()
                    ja = lines[i + 1] if i + 1 < len(lines) else ''
                    en = lines[i + 2] if i + 2 < len(lines) else ''
                    i += 3
                    trios[f'ko{idx}'] = ko
                    trios[f'ja{idx}'] = ja
                    trios[f'en{idx}'] = en
                else:
                    i += 1
            if word not in result:
                result[word] = {}
            result[word].update(trios)
    return result


def main():
    dry = '--dry-run' in sys.argv
    check_anki_closed()
    if dry:
        print('[DRY RUN] no writes will be made')
    else:
        make_backup()

    con = sqlite3.connect(str(COLLECTION))
    con.create_collation('unicase', lambda a, b: (a > b) - (a < b))
    con.row_factory = sqlite3.Row
    cur = con.cursor()

    stats = {}

    # ── 1. KO examples ──────────────────────────────────────────────
    trios = parse_ko_trios(REPAIR / 'ko_examples')
    done = failed = 0
    for (nid, flds) in cur.execute(
            'SELECT id, flds FROM notes WHERE mid = ?', (KO_VOCAB_MID,)).fetchall():
        p = flds.split('\x1f')
        if len(p) > 8 and p[6].strip():
            continue  # already has examples
        word = AGGR(p[0])
        t = trios.get(word)
        if not t or not all(k in t for k in ('ko1', 'ja1', 'en1')):
            failed += 1
            continue
        # fields: f6=ko1, f7=ja1, f8=en1, f9=ko2, f10=ja2, f11=en2,
        #         f12=ko3, f13=ja3, f14=en3
        for i in (1, 2, 3):
            base = 3 + 3 * (i - 1)
            for j, k in enumerate(('ko', 'ja', 'en')):
                idx = base + j
                if idx < len(p):
                    p[idx] = t.get(f'{k}{i}', '')
        new_flds = '\x1f'.join(p)
        if not dry:
            cur.execute('UPDATE notes SET flds = ?, usn = -1 WHERE id = ?',
                        (new_flds, nid))
        done += 1
    stats['ko_examples'] = (done, failed)
    con.commit()
    print(f'1. ko_examples: {done} updated, {failed} without data')

    # ── 2. jp_words (victims ≤6 chars) ─────────────────────────────
    victims = set(json.load(open(ROOT / 'output/jp_substr_victim_ids.json')))
    words_data = parse_blocks(REPAIR / 'jp_words', None)
    done = failed = 0
    for (nid, flds) in cur.execute(
            'SELECT id, flds FROM notes WHERE mid = ?', (JP_ENHANCED_MID,)).fetchall():
        if nid not in victims:
            continue
        p = flds.split('\x1f')
        expr = p[0].strip()
        if len(expr) > 6:
            continue
        d = words_data.get(AGGR(expr))
        if not d or 'Meaning' not in d:
            failed += 1
            continue
        p[1] = d['Meaning']
        p[9] = d.get('Nuance_EN', p[9] if len(p) > 9 else '')
        p[10] = d.get('Nuance_JP', '')
        # pad to 14 fields
        while len(p) < JP_ENHANCED_NFIELDS:
            p.append('')
        new_flds = '\x1f'.join(p[:JP_ENHANCED_NFIELDS])
        if not dry:
            cur.execute('UPDATE notes SET flds = ?, usn = -1 WHERE id = ?',
                        (new_flds, nid))
        done += 1
    stats['jp_words'] = (done, failed)
    con.commit()
    print(f'2. jp_words: {done} updated, {failed} without data')

    # ── 3+4. jp_examples & jp_sentences (no-example notes + sentence-victims)
    ex_data = parse_blocks(REPAIR / 'jp_examples', None)
    sent_data = parse_blocks(REPAIR / 'jp_sentences', None)
    n_ex = n_sent = fail_ex = fail_sent = 0
    for (nid, flds, tags) in cur.execute(
            'SELECT id, flds, tags FROM notes WHERE mid = ?',
            (JP_ENHANCED_MID,)).fetchall():
        if 'grammar-note' in (tags or ''):
            continue  # grammar cards: no example sets by design
        p = flds.split('\x1f')
        expr = p[0].strip()
        f1_junk = '(No specific meaning)' in (p[1] if len(p) > 1 else '')
        if len(p) > 4 and p[4].strip() and not f1_junk:
            continue  # has examples (and a real meaning)
        aggr = AGGR(expr)
        d_ex = ex_data.get(aggr)
        if not d_ex:
            d_ex = words_data.get(aggr)  # cross-job fallback
        sentence_like = (nid in victims and len(expr) > 6) \
            or len(expr) > 8 or '。' in expr or '？' in expr
        d_sent = sent_data.get(aggr) if sentence_like else None
        if sentence_like and d_sent and 'Translation' in d_sent:
            # sentence rescue: f1 = translation; clear junk f3-f11
            p[1] = d_sent['Translation']
            for i in range(3, min(len(p), 12)):
                p[i] = ''
            if not dry:
                cur.execute('UPDATE notes SET flds = ?, usn = -1 WHERE id = ?',
                            ('\x1f'.join(p[:JP_ENHANCED_NFIELDS]), nid))
            n_sent += 1
        elif d_ex and 'Example1' in d_ex:
            # word note: write example sets f4-f9 (+ nuance if empty)
            p[4] = d_ex.get('Example1', '')
            p[5] = d_ex.get('Example1_EN', '')
            p[6] = d_ex.get('Example2', '')
            p[7] = d_ex.get('Example2_EN', '')
            p[8] = d_ex.get('Example3', '')
            p[9] = d_ex.get('Example3_EN', '')
            if len(p) > 10 and not p[10].strip():
                p[10] = d_ex.get('Nuance_EN', '')
            if len(p) > 11 and not p[11].strip():
                p[11] = d_ex.get('Nuance_JP', '')
            if not dry:
                cur.execute('UPDATE notes SET flds = ?, usn = -1 WHERE id = ?',
                            ('\x1f'.join(p[:JP_ENHANCED_NFIELDS]), nid))
            n_ex += 1
        elif sentence_like and d_sent:
            fail_sent += 1
        else:
            fail_ex += 1
    stats['jp_examples'] = (n_ex, fail_ex)
    stats['jp_sentences'] = (n_sent, fail_sent)
    con.commit()
    print(f'3. jp_examples: {n_ex} updated, {fail_ex} without data')
    print(f'4. jp_sentences: {n_sent} rescued, {fail_sent} without translation')

    # ── 5+6. legacy promotion (words + grammar) ────────────────────
    row_old = cur.execute(
        "SELECT id FROM decks WHERE name = 'Japanese (Old)' OR "
        "name = 'Japanese Sentences'").fetchone()
    if row_old is None:
        print('5. jp_legacy: deck gone (already promoted) — skipping')
        con.close()
        return
    did_old = row_old[0]
    # legacy promotion only applies to old-model notes still present
    legacy_count = cur.execute(
        'SELECT count(*) FROM cards c JOIN notes n ON c.nid = n.id '
        'WHERE c.did = ? AND n.mid = ?', (did_old, LEGACY_JP_MID)).fetchone()[0]
    if legacy_count == 0:
        print('5. jp_legacy: no old-model notes left (all promoted) — skipping')
        con.close()
        return
    legacy = cur.execute(
        'SELECT n.id, n.flds FROM cards c JOIN notes n ON c.nid = n.id '
        'WHERE c.did = ? AND n.mid = ?', (did_old, LEGACY_JP_MID)).fetchall()
    legacy_words = [r for r in legacy
                    if 'Grammar' not in r[1].split('\x1f')[0]
                    and '～' not in r[1].split('\x1f')[0]
                    and '～' not in r[1].split('\x1f')[0]]
    # NOTE: words job also parses jp_legacy outputs (full Enhanced fields)
    legacy_data = parse_blocks(REPAIR / 'jp_legacy', None)
    promoted = failed = 0
    for (nid, flds) in legacy_words:
        p = flds.split('\x1f')
        expr = p[0].strip()
        reading = p[2].strip() if len(p) > 2 else ''
        meaning = re.sub(r'<[^>]+>', '', p[1]).strip()
        d = legacy_data.get(AGGR(expr), {})
        # build 14-field JP Enhanced note
        fields = [expr, d.get('Meaning', meaning), reading,
                  d.get('Nuance', d.get('Nuance_JP', '')),
                  d.get('Example1', ''), d.get('Example1_EN', ''),
                  d.get('Example2', ''), d.get('Example2_EN', ''),
                  d.get('Example3', ''), d.get('Example3_EN', ''),
                  d.get('Nuance_EN', ''), d.get('Nuance_JP', ''),
                  '', '']  # Furigana, Image
        if not dry:
            import hashlib
            import secrets
            now = int(time.time() * 1000)
            new_nid = cur.execute(
                'SELECT max(id) + 1 FROM notes').fetchone()[0] or now
            guid = secrets.token_hex(5)  # 10-char, Anki-style
            sfld = re.sub(r'<[^>]+>', '', fields[0]).strip()
            csum = int(hashlib.sha1(sfld.encode('utf-8')).hexdigest()[:8], 16)
            cur.execute(
                'INSERT INTO notes (id, guid, mid, mod, usn, tags, flds, '
                'sfld, csum, flags, data) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                (new_nid, guid, JP_ENHANCED_MID, now // 1000, -1, '',
                 '\x1f'.join(fields), sfld, csum, 0, ''))
            # move existing cards to the new note
            for (cid,) in cur.execute(
                    'SELECT id FROM cards WHERE nid = ?', (nid,)).fetchall():
                cur.execute(
                    'UPDATE cards SET nid = ?, usn = -1 WHERE id = ?', (new_nid, cid))
            cur.execute('DELETE FROM notes WHERE id = ?', (nid,))
        promoted += 1
    stats['jp_legacy_promoted'] = (promoted, failed)
    con.commit()
    print(f'5. jp_legacy: {promoted} promoted to JP Enhanced')

    con.close()
    print('\n[DRY RUN] nothing written' if dry else '\nALL WRITES COMMITTED.')
    print(json.dumps(stats, indent=1))


if __name__ == '__main__':
    main()
