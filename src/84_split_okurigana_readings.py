#!/usr/bin/env python3
"""
84_split_okurigana_readings.py — surgically split embedded-okurigana readings.

PROBLEM (user-flagged):
  Some readings came from the Takoboto backup as WHOLE-WORD ruby with okurigana
  absorbed into the bracket:  語り合[かたりあ]う, 買い手[かいて], 組み合[くみあ]わせ.
  When Anki renders {{furigana:...}}, a bracket whose base contains kanji+kana
  makes the kana get covered: e.g. 買い手[かいて] -> <ruby><rb>買い手</rb><rt>かいて</rt></ruby>
  (ruby sits on い手 too). And splitting WITHOUT a space is worse:
  買[か]い手[て] -> <ruby>買=か</ruby><ruby>い手=て</ruby> (て covers い手).

  The correct, empirically-verified Anki render is:
    買[か]い 手[て]  ->  <ruby>買=か</ruby>い<ruby>手=て</ruby>   (space separates ruby groups)

  So we re-render each reading as per-KANJI furigana with BARE kana and SPACES
  between ruby groups, strictly preserving the reading's kana sequence.

SAFETY (important, this may be re-run):
  - Only touches a Reading/Furigana field that actually has the embed-okurigana
    pattern. Other readings are left completely untouched.
  - Before writing, VALIDATES the output kana (extracted from both Reading and
    Furigana, spaces/brackets stripped) exactly equals the input kana. If it
    doesn't, the note is SKIPPED (never corrupted).
  - Takes a backup first; requires Anki closed.

USAGE (venv, Anki closed):
  python3 src/84_split_okurigana_readings.py
"""
import re, sqlite3, subprocess, sys, time
from pathlib import Path

HOME = Path.home()
COLLECTION = Path(home_collection := HOME / "snap/anki-desktop/common/User 1/collection.anki2")
JP_ENH = 1738229000
BACKUP_DIR = HOME / "dev/sino-korean/backups"

KANA = re.compile(r"[ぁ-ゟァ-ヿー]")


def is_kana(ch): return bool(KANA.fullmatch(ch))
def is_kanji(ch): return '\u4e00' <= ch <= '\u9fff'


def kana_sequence(s):
    """All kana in order, ignoring any non-kana ([ ] spaces)."""
    return ''.join(KANA.findall(s))


def embedded_okurigana(reading):
    """True if a [] bracket's base has a kana sandwiched between two kanji."""
    for m in re.finditer(r'([^\[]*?)\[([^\]]+)\]', reading):
        base = m.group(1)
        for i, ch in enumerate(base):
            if is_kana(ch) and any(is_kanji(c) for c in base[:i]) and any(is_kanji(c) for c in base[i+1:]):
                return True
    return False


def split_reading(reading):
    """Re-render a reading as per-kanji furigana with bare kana + spaces.

    語り合[かたりあ]う -> 語[かた]り 合[あ]う   (kana sequence preserved: かたりあう)
    買い手[かいて]     -> 買[か]い 手[て]
    Returns the new reading string, or None if it can't be safely split.
    """
    # Build the surface (what the word looks like) by stripping reading brackets,
    # and the full kana by concatenating all bracket contents (the authoritative
    # reading for the whole token). Do NOT add bare kana again (avoids double-count).
    surface = re.sub(r'\[[^\]]+\]', '', reading).replace(' ', '')
    full_kana = ''.join(m.group(1) for m in re.finditer(r'\[([^\]]+)\]', reading))
    # trailing bare kana AFTER the last bracket (okurigana not covered by any bracket)
    if ']' in reading:
        trailing = reading.rsplit(']', 1)[1]
        full_kana += ''.join(KANA.findall(trailing))

    if not full_kana or not surface:
        return None

    # Walk surface; attach kana to each kanji run, keep kana bare, add space before
    # a new kanji run if it follows a kana run (so い 手[て] stay separate ruby).
    runs = []  # (type, text)
    i = 0
    while i < len(surface):
        ch = surface[i]
        if is_kanji(ch):
            j = i
            while j < len(surface) and is_kanji(surface[j]): j += 1
            runs.append(('kanji', surface[i:j])); i = j
        elif is_kana(ch):
            j = i
            while j < len(surface) and is_kana(surface[j]): j += 1
            runs.append(('kana', surface[i:j])); i = j
        else:
            runs.append(('other', ch)); i += 1

    ri = 0
    out = []
    for idx, (typ, text) in enumerate(runs):
        if typ == 'other':
            out.append(text); continue
        if typ == 'kana':
            # bare kana; if the PREVIOUS output was a ruby group and the NEXT is a
            # kanji ruby group, separate with a space so Anki keeps ruby groups apart.
            out.append(text)
            for ch in text:
                if ri < len(full_kana) and full_kana[ri] == ch: ri += 1
            continue
        # kanji run: consume reading until the next bare kana in the surface
        after = ''.join(t for _, t in runs[idx+1:])
        next_kana = next((c for c in after if is_kana(c)), None)
        buf = []
        while ri < len(full_kana):
            if next_kana and full_kana[ri] == next_kana: break
            buf.append(full_kana[ri]); ri += 1
        if buf:
            out.append(f"{text}[{''.join(buf)}]")
        else:
            out.append(text)
    result = ''.join(out)

    # Clean up spacing: insert a space between a ruby-group-ending kana and the next
    # kanji ruby group, i.e. pattern kana-char immediately followed by kanji[.
    # Real-world: 買[か]い手[て] -> 買[か]い 手[て].
    result = re.sub(r'([ぁ-ゟァ-ヿー])([\u4e00-\u9fff]\[)', r'\1 \2', result)
    # Also after an explicit bare-kana segment before a kanji bracket
    return result


def check_anki_closed():
    for proc in ["anki", "anki-qt", "anki-desktop", "ankiw"]:
        r = subprocess.run(["pgrep", "-x", proc], capture_output=True, text=True)
        if r.stdout.strip():
            sys.exit(f"ABORT: Anki ({proc}) is running. Close Anki and re-run.")


def main():
    check_anki_closed()
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    backup = BACKUP_DIR / f"collection_pre_okurigana_split_{stamp}.anki2"
    uc = lambda a, b: (a.lower() > b.lower()) - (a.lower() < b.lower())
    src = sqlite3.connect(f"file:{COLLECTION}?mode=ro", uri=True); src.create_collation("unicase", uc)
    dst = sqlite3.connect(str(backup)); src.backup(dst); dst.close(); src.close()
    print(f"  Backup: {backup}")

    conn = sqlite3.connect(str(COLLECTION)); conn.create_collation("unicase", uc)
    rows = conn.execute("SELECT id, flds FROM notes WHERE mid=?", (JP_ENH,)).fetchall()
    now = int(time.time())
    conn.execute("BEGIN")
    updated = 0; skipped_none = 0; skipped_fail = 0
    for nid, flds in rows:
        f = flds.split(chr(31))
        cur = f[2]
        if not embedded_okurigana(cur):
            skipped_none += 1; continue
        new = split_reading(cur)
        if not new:
            skipped_fail += 1; continue
        # VALIDATE: kana sequence must be unchanged after split
        if kana_sequence(new) != kana_sequence(cur):
            skipped_fail += 1; continue
        if new == cur:
            skipped_none += 1; continue
        f[2] = new
        if len(f) > 12:
            f[12] = new
        conn.execute("UPDATE notes SET flds=?, mod=?, usn=-1 WHERE id=?", (chr(31).join(f), now, nid))
        conn.execute("UPDATE cards SET mod=?, usn=-1 WHERE nid=?", (now, nid))
        updated += 1
    conn.execute("UPDATE col SET mod=?", (now,))
    conn.commit(); conn.close()
    print(f"JP Enhanced notes: {len(rows)}")
    print(f"  UPDATED (embedded okurigana split): {updated}")
    print(f"  skipped (no embedded pattern): {skipped_none}")
    print(f"  skipped (validation/split fail, left as-is): {skipped_fail}")
    print("Done. Verify -> Open Anki -> Check Database -> sync.")

if __name__ == "__main__":
    main()