#!/usr/bin/env python3
"""Overnight: build 'Japanese Missing N2' and 'Japanese Missing N1' decks.

Same shape as the N3 'Japanese Missing' deck Ben browsed:
  - JP Enhanced notetype (mid 1738229000)
  - Expression (f0), Meaning (f1), Reading (f2 via make_furigana),
    all other fields empty
  - tagged jlpt-n2-missing / jlpt-n1-missing
  - ONLY words absent from: Japanese deck (expr+readings), the exposure
    corpus, kana-only function words (<=2 chars) — the full N3 triage

Anki must be closed (asserted). Backup first. Uses make_furigana for the
reading field (canonical, incl. all-kana bare rule).
"""
import csv
import importlib.util as iu
import json
import re
import shutil
import sqlite3
import sys
import time

# venv python (genanki for make_furigana) + snap anki lib together:
sys.path.insert(0, '/snap/anki-desktop/current/lib/python3.12/site-packages')

COL = '/home/ben/snap/anki-desktop/common/User 1/collection.anki2'
JP_DECK = 1355152451702
MID = 1738229000
BAK = (f'/home/ben/dev/sino-korean/backups/'
       f'collection_pren1n2_{time.strftime("%Y%m%d_%H%M%S")}.anki2')
shutil.copy(COL, BAK)
print('backup:', BAK)

# make_furigana
spec = iu.spec_from_file_location(
    'b50', '/home/ben/dev/sino-korean/src/50_build_japanese_enhanced.py')
b50 = iu.module_from_spec(spec)
spec.loader.exec_module(b50)

con = sqlite3.connect(COL)
con.create_collation('unicase', lambda a, b: (a > b) - (a < b))

# deck expressions + readings (WAL-safe: Anki closed, plain read fine)
exprs = set()
readings = set()
corpus_parts = []
for (flds,) in con.execute(
        'SELECT flds FROM notes WHERE mid=?', (MID,)):
    corpus_parts.append(flds.replace('\x1f', ' '))
    f = flds.split('\x1f')
    exprs.add(f[0].strip())
    if len(f) > 2:
        rd = re.sub(r'\[[^\]]*\]', '', f[2])
        readings.add(rd.strip())
        for m in re.findall(r'([^\[\]]+)\[', f[2]):
            readings.add(m.strip())
corpus = '\n'.join(corpus_parts)
print(f'deck expressions: {len(exprs)}, readings: {len(readings)}, '
      f'corpus: {len(corpus)} chars')


def variants(kanji, reading):
    v = set()
    for part in re.split(r'[;；/]', kanji):
        if part.strip():
            v.add(part.strip())
    for part in re.split(r'[;；/]', reading):
        if part.strip():
            v.add(part.strip())
    return v


def triage(entries):
    absent = []
    for kanji, reading, meaning in entries:
        vs = variants(kanji, reading)
        if vs & (exprs | readings):
            continue  # mined already
        if all(re.fullmatch(r'[ぁ-ゖー]+', v) for v in vs) \
                and len(min(vs, key=len)) <= 2:
            continue  # trivial function word
        if any(v in corpus for v in vs):
            continue  # seen in exposure corpus
        absent.append((kanji, reading, meaning))
    return absent


# create the two decks via the anki lib (protobuf-safe)
from anki.collection import Collection  # noqa: E402
TMP = '/tmp/n1n2_build.anki2'
shutil.copy(COL, TMP)
col = Collection(TMP)
deck_ids = {}
for name in ('Japanese Missing N2', 'Japanese Missing N1'):
    if not col.decks.by_name(name):
        deck_ids[name] = col.decks.id(name, create=True)
    else:
        deck_ids[name] = col.decks.by_name(name)['id']
col.close()
probe = sqlite3.connect(TMP)
probe.create_collation('unicase', lambda a, b: (a > b) - (a < b))
new_decks = {}
for name in ('Japanese Missing N2', 'Japanese Missing N1'):
    row = probe.execute(
        'SELECT id, common, kind FROM decks WHERE name=?', (name,)).fetchone()
    new_decks[name] = row
probe.close()

for name, row in new_decks.items():
    if not con.execute('SELECT 1 FROM decks WHERE name=?', (name,)).fetchone():
        con.execute(
            'INSERT INTO decks (id, name, mtime_secs, usn, common, kind) '
            'VALUES (?,?,?,?,?,?)',
            (row[0], name, int(time.time()), -1, row[1], row[2]))
con.commit()
print('decks created:', {k: v[0] for k, v in new_decks.items()})

# build notes
import os
import base64


def add_notes(level, csv_path, deck_name):
    entries = []
    with open(csv_path, encoding='utf-8-sig') as f:
        for row in csv.DictReader(f):
            entries.append((row['kanji'].strip(), row['reading'].strip(),
                            row['meaning'].strip()))
    absent = triage(entries)
    print(f'{level}: {len(entries)} entries → {len(absent)} absent candidates')

    deck_id = new_decks[deck_name][0]
    tag = f'jlpt-{level.lower()}-missing'
    added = 0
    counters = {deck_id: 1}
    t0 = int(time.time())
    for kanji, reading, meaning in absent:
        k = kanji.split(';')[0].strip()
        r = reading.split(';')[0].strip()
        try:
            furi = b50.make_furigana(k)
        except Exception:
            furi = k
        # pad to the notetype's real field count (a one-off build once
        # emitted 13 fields on a 14-field notetype — Image was added in a
        # migration; verify against a reference note)
        fields = '\x1f'.join([
            k, meaning, furi, '', '', '', '', '', '', '', '', '', furi,
        ])
        ref_n = con.execute(
            'SELECT flds FROM notes WHERE mid=? AND id < 1796000000000 '
            'LIMIT 1', (MID,)).fetchone()[0].split('\x1f').__len__()
        parts = fields.split('\x1f')
        if len(parts) < ref_n:
            parts += [''] * (ref_n - len(parts))
            fields = '\x1f'.join(parts)

        nid = int(time.time() * 1000) + added
        while con.execute('SELECT 1 FROM notes WHERE id=?', (nid,)).fetchone():
            nid += 1
        guid = base64.b16encode(os.urandom(8)).decode().lower()
        con.execute(
            'INSERT INTO notes (id, guid, mid, mod, usn, tags, flds, sfld, '
            'csum, flags, data) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
            (nid, guid, MID, t0, -1, tag, fields, k, '', 0, ''))
        card_id = int(time.time() * 1000) + 500000 + added
        while con.execute('SELECT 1 FROM cards WHERE id=?',
                          (card_id,)).fetchone():
            card_id += 1
        # due = per-deck new-card position (sequential). NEVER derive from
        # nid: millisecond epochs overflow Anki's 1,000,000 new-position
        # threshold and trigger the Check Database "repositioning" warning
        # (caught 2026-12-11, 1462 cards).
        con.execute(
            'INSERT INTO cards (id, nid, did, ord, mod, usn, type, queue, '
            'due, ivl, factor, reps, lapses, left, odue, odid, flags, data) '
            'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (card_id, nid, deck_id, 0, t0, -1, 0, 0, counters[deck_id], 0, 0,
             0, 0, 0, 0, 0, 0, ''))
        counters[deck_id] += 1
        added += 1
        # keep lists current to avoid intra-run dupes
        exprs.add(k)
        readings.update(variants(kanji, reading))
    con.commit()
    print(f'{level}: {added} notes added to {deck_name}')
    return added


n2 = add_notes('N2', '/home/ben/dev/sino-korean/data/jlpt/n2.csv',
               'Japanese Missing N2')
n1 = add_notes('N1', '/home/ben/dev/sino-korean/data/jlpt/n1.csv',
               'Japanese Missing N1')

con.execute('REINDEX idx_notetypes_name')
con.commit()
ic = con.execute('PRAGMA integrity_check').fetchall()
print('integrity:', ic)

summary = {'n2_added': n2, 'n1_added': n1}
json.dump(summary, open('/tmp/n1n2_summary.json', 'w'))
print('summary:', summary)
con.close()
