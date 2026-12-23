#!/usr/bin/env python3
"""Regenerate the template-junk examples/nuance from the original JP main build.

The deepseek batch that produced data/sentences_raw/jp_main/out_00043.txt
collapsed into template mode for its last 101 words ("「X」という言葉を、最近
よく耳にします。…").  This script finds those notes in the collection, asks the
LLM for real Usage examples + nuance, writes them to data/repair/... (resumable),
and (with --apply, Anki closed) writes the new fields back in place.

Usage:
    python3 src/regen_template_jp.py --generate
    python3 src/regen_template_jp.py --apply
"""
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import cover_new_cards as m

JP_MID = 1738229000
PATTERNS = [
    "という言葉を、最近よく耳にします",
    "の意味を詳しく説明してくださいました",
    "の使い方を覚えると、表現の幅が広がります",
    "上記の意味を持つ",
]
DIR = Path("data/repair/jp_template_examples/run_20261223")
DIR.mkdir(parents=True, exist_ok=True)


def find_notes():
    con = m.open_snapshot()
    con.create_collation("unicase", m.unicase)
    out = []
    for nid, flds in con.execute("select id, flds from notes where mid=?", (JP_MID,)):
        f = flds.split(chr(31))
        joined = chr(31).join(f[4:12])
        if any(p in joined for p in PATTERNS):
            reading = re.sub(r"\[.*?\]", "", f[2]).replace(" ", "")
            out.append({"nid": nid, "word": f[0], "reading": reading,
                        "meaning": f[1], "flds": f})
    con.close()
    out.sort(key=lambda x: x["nid"])
    return out


def generate(notes):
    words = [(n["word"], n["reading"], n["meaning"]) for n in notes]
    cfg = m.LANGUAGES["jp"]
    entries = {}
    for i in range(0, len(words), m.CHUNK):
        chunk = words[i:i + m.CHUNK]
        of = DIR / f"out_{i // m.CHUNK + 1:03d}.txt"
        if of.exists():
            entries.update(m.parse_blocks(of.read_text(encoding="utf-8")))
            print(f"chunk {i // m.CHUNK + 1}: cached", flush=True)
            continue
        lines = [f"{w}|{r}" for w, r, _ in chunk]
        for attempt in range(6):
            try:
                t0 = time.time()
                txt = m.call_llm("\n".join(lines), cfg["system"])
                parsed = m.parse_blocks(txt)
                filled = sum(1 for w, _, _ in chunk
                             if w in parsed and parsed[w].get("meaning"))
                if filled >= len(chunk) * 0.85:
                    for w, _, _ in chunk:
                        if w in parsed:
                            entries[w] = parsed[w]
                    of.write_text(m.render(chunk, entries), encoding="utf-8")
                    print(f"chunk {i // m.CHUNK + 1}: {filled}/{len(chunk)} ({time.time()-t0:.0f}s)", flush=True)
                    break
                print(f"chunk {i // m.CHUNK + 1}: {filled}/{len(chunk)} att{attempt+1}", flush=True)
            except Exception as e:
                print(f"chunk {i // m.CHUNK + 1} att{attempt+1}: {type(e).__name__} {e}", flush=True)
            time.sleep(5)
        else:
            print(f"FAILED chunk {i // m.CHUNK + 1}", flush=True)
    return entries


def check_quality(notes, entries):
    bad = []
    for n in notes:
        e = entries.get(n["word"])
        if not e:
            bad.append((n["word"], "missing block")); continue
        txt = " ".join(e.get(k, "") for k in ("ex1", "ex2", "ex3"))
        if any(p in txt for p in PATTERNS):
            bad.append((n["word"], "template again"))
        stem = n["word"]
        # crude containment: word or reading or first kanji
        if stem not in txt and n["reading"] not in txt:
            bad.append((n["word"], "word not in examples: " + txt[:80]))
    for w, why in bad:
        print("  CHECK:", w, "|", why)
    print(f"quality check: {len(notes)-len(bad)}/{len(notes)} ok, {len(bad)} flagged")
    return bad


def apply(entries):
    m.check_anki_closed()
    m.make_backup()
    con = m.sqlite3.connect(str(m.COLLECTION))
    con.create_collation("unicase", m.unicase)
    now = int(time.time())
    n = 0
    con.execute("BEGIN")
    for nid, flds in con.execute("select id, flds from notes where mid=?", (JP_MID,)).fetchall():
        f = flds.split(chr(31))
        joined = chr(31).join(f[4:12])
        if not any(p in joined for p in PATTERNS):
            continue
        e = entries.get(f[0])
        if not e:
            continue
        f[4] = e.get("ex1", ""); f[5] = e.get("ex1_en", "")
        f[6] = e.get("ex2", ""); f[7] = e.get("ex2_en", "")
        f[8] = e.get("ex3", ""); f[9] = e.get("ex3_en", "")
        f[10] = e.get("nuance_en", ""); f[11] = e.get("nuance_jp", "")
        con.execute("UPDATE notes SET flds=?, mod=?, usn=-1 WHERE id=?",
                    (chr(31).join(f), now, nid))
        con.execute("UPDATE cards SET mod=?, usn=-1 WHERE nid=?", (now, nid))
        n += 1
    con.execute("UPDATE col SET mod=?", (now,))
    con.commit(); con.close()
    print("applied to", n, "notes")


def main():
    notes = find_notes()
    print("template notes found:", len(notes))
    entries = generate(notes)
    check_quality(notes, entries)
    if "--apply" in sys.argv:
        apply(entries)


if __name__ == "__main__":
    main()
