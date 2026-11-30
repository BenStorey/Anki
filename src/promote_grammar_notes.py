"""Promote the 17 grammar notes to JP Enhanced with hand-formatted fields.

Ben's own notes, hand-curated (no LLM): Expression cleaned, Meaning = crisp
gloss, Nuance_EN/JP = his own prose preserved, Reading kept.
Cards move into the Japanese deck.
"""
import hashlib
import re
import secrets
import sqlite3
import sys
import time
from pathlib import Path

COLLECTION = Path('/home/ben/snap/anki-desktop/common/User 1/collection.anki2')
JP_ENHANCED_MID = 1738229000
JP_DECK_NAME = 'Japanese'

# hand-formatted: (clean expression, meaning, nuance_en, nuance_jp, reading)
NOTES = [
    ('～にして', 'apparently just; emphasis (literary)',
     'Literary emphatic form: "precisely ~", "at the very moment ~". Also marks age/time emphatically (三十にして = at the ripe age of thirty).',
     '文語的な強調表現。「三十にして」のように年齢や時点を強調する。',
     '~にして'),
    ('～だに', 'even; so much as (classical/literary)',
     'Classical particle surviving in formal writing: "even the mere thought of ~". dream話すだに = even to speak of it is... Always literary.',
     '古典文法の残留。〜することさえ、という強調。文章語。',
     '~だに'),
    ('～てこそ', 'only by doing ~; precisely because',
     'Emphasises that something is possible or meaningful only when a condition holds. Pairs with ものだ for emphasis: 努力してこそ実力がつく。',
     '〜の条件があってこそ成り立つ、という強調。努力してこそ実力がつく。',
     '~てこそ'),
    ('～こそ…が', 'though ~, admittedly, but (emphasis + contrast)',
     'こそ marks the concession, が contrasts: 高いこそ高いが、価値はある = admittedly expensive, but worth it.',
     '前項を認めたうえで対比。「高いことは高いが、価値はある」。',
     '~こそ…が'),
    ('～たが最後', 'once you ~, there\'s no going back',
     'Once X happens, something (usually bad or irreversible) continues: 壊したが最後、直せない = once broken, it can\'t be fixed.',
     '〜したら最後、そのまま続いてしまう（取り返しがつかない）。',
     '~たが 最後[さいご]'),
    ('所謂（いわゆる）', 'so-called; what is called',
     'The famous 所謂. Precedes a term the listener may not know: いわゆる common in writing.',
     'いわゆる。一般に知られているものを指す語。',
     '所[ところ]謂[い]る'),
    ('～に至って', 'reaching (an extreme degree/stage)',
     'Marks an extreme or critical stage: 事ここに至って = things having come to this pass.',
     '極端な段階・程度に達したことを示す。',
     '~に 至[いた]って'),
    ('～を以て', 'with; by means of; as of (formal)',
     'Formal means/limit marker: 以上を以て終了します = we will end with this. をもちまして is the greeting form.',
     '手段・期限を表す硬い表現。以上を以て終了いたします。',
     '~を 以[もっ]て'),
    ('～つ～つ', 'doing X and Y alternately (literary)',
     'Literary alternating form, like ったり: 泣きつ笑いつ = crying and laughing by turns.',
     '〜たり〜たりの文語。泣きつ笑いつ。',
     '~つ ~つ'),
    ('～を身につける', 'to acquire; to learn (a skill/knowledge)',
     'Attach to a noun + を: 語学を身につける = acquire language skills.',
     '技術や知識を自分のものにする。',
     '~を 身[み]につける'),
    ('～ぶり', 'the state/look of ~; after a period of',
     'Two uses: manner appearing from outside (想像を絶するぶり), and interval (久しぶり pattern: Xぶりに = for the first time in X).',
     '外から見た様子、または「〜ぶりに」で間隔を表す。',
     '~ぶり'),
    ('～始末だ', 'to end up (in a bad state)',
     'Expresses an unwelcome final outcome: 言うことを聞かず、家を出てしまう始末だ.',
     '最後によくない結果になったことを表す。',
     '~ 始末[しまつ]だ'),
    ('～んがために', 'in order to (strong literary intent)',
     'Classical strong-purpose form: 勝たんがために練習する = training in order to win.',
     '強い意志を表す文語。「勝たんがために」。',
     '~んがために'),
    ('～に先駆けて', 'preceding; prior to',
     'Formal: 開幕に先駆けて = preceding the opening.',
     '〜に先立って。開幕に先駆けてプレイベント。',
     '~に 先駆[さきが]けて'),
    ('～を機に', 'taking ~ as an opportunity; on the occasion of',
     'を機会として: 引っ越しを機に家具を一新した.',
     'を機会として。引っ越しを機に生活を見直す。',
     '~を 機[き]に'),
    ('～がる', 'to show signs of; to feel/appear (3rd person)',
     'Attaches to adjective stems for third-person emotions: 怖がる, 寒がる. Also ～がり屋 for personality types.',
     '形容詞語幹につけて三人称の感情を表す。怖がる・寒がる。～がり屋。',
     '~がる'),
    ('～ざる', '~ not... (classical negative, 〜ざるを得ない)',
     'Classical negative: せざる = does not do. Live pattern: 〜ざるを得ない = cannot help but ~.',
     '文語の打ち消し。現代では「〜ざるを得ない」でよく使う。',
     '~ざる'),
]


def check_anki_closed():
    try:
        con = sqlite3.connect(str(COLLECTION), timeout=3)
        con.execute('BEGIN IMMEDIATE')
        con.execute('ROLLBACK')
        con.close()
        print('Anki-closed check ✓')
    except Exception as e:
        sys.exit(f'ABORT: collection locked ({e})')


def main():
    check_anki_closed()
    con = sqlite3.connect(str(COLLECTION))
    con.create_collation('unicase', lambda a, b: (a > b) - (a < b))
    cur = con.cursor()
    did_old = cur.execute(
        "SELECT id FROM decks WHERE name = 'Japanese Sentences'").fetchone()[0]
    did_jp = cur.execute(
        "SELECT id FROM decks WHERE name = 'Japanese'").fetchone()[0]
    now = int(time.time())

    # map clean expression → old note id
    old_notes = {}
    for (nid, flds) in cur.execute(
            'SELECT n.id, n.flds FROM cards c JOIN notes n ON c.nid = n.id '
            'WHERE c.did = ? AND n.mid = ?', (did_old, LEGACY_MID)).fetchall():
        raw = flds.split('\x1f')[0].strip()
        # match on the grammar core (strip Grammar suffix etc.)
        core = re.sub(r'\s*Grammar\s*$', '', raw)
        core = re.sub(r'^(所謂\s*|を機に|に至って)', lambda m: m.group(0), core)
        old_notes[nid] = (raw, core)

    promoted = 0
    for (clean_expr, meaning, nuance_en, nuance_jp, reading) in NOTES:
        target = AGGR_G(clean_expr)
        matched = None
        for nid, (raw, core) in old_notes.items():
            c = core.replace('　', '').replace(' ', '')
            c = c.replace('～', '~').replace('（文法）', '').replace('&nbsp;', '')
            if target.replace('~', '') in c.replace('~', '') or c == target:
                matched = nid
                break
        if matched is None:
            print('NO MATCH:', clean_expr)
            continue
        old_flds = cur.execute('SELECT flds FROM notes WHERE id = ?',
                               (matched,)).fetchone()[0]
        parts = old_flds.split('\x1f')
        orig_reading = parts[2].strip() if len(parts) > 2 else reading
        # ruby-ify the reading if it has [kanji] annotations → Furigana field
        furigana = orig_reading
        fields = [clean_expr, meaning, orig_reading, nuance_jp,
                  '', '', '', '', '', '', nuance_en, '', furigana, '']
        new_nid = cur.execute('SELECT max(id) + 1 FROM notes').fetchone()[0]
        guid = secrets.token_hex(5)
        sfld = clean_expr
        csum = int(hashlib.sha1(sfld.encode('utf-8')).hexdigest()[:8], 16)
        cur.execute(
            'INSERT INTO notes (id, guid, mid, mod, usn, tags, flds, '
            'sfld, csum, flags, data) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
            (new_nid, guid, JP_ENHANCED_MID, now, -1, '',
             '\x1f'.join(fields), sfld, csum, 0, ''))
        for (cid,) in cur.execute('SELECT id FROM cards WHERE nid = ?',
                                  (matched,)).fetchall():
            cur.execute('UPDATE cards SET nid = ?, did = ?, usn = -1 '
                        'WHERE id = ?', (new_nid, did_jp, cid))
        cur.execute('DELETE FROM notes WHERE id = ?', (matched,))
        promoted += 1
    con.commit()
    print(f'promoted {promoted}/17 grammar notes into Japanese')
    con.close()


def AGGR_G(s):
    s = re.sub(r'\s+', '', s)
    s = s.replace('～', '~').replace('Grammar', '')
    s = re.sub(r'[（(].*?[)）]', '', s)
    return s


LEGACY_MID = 1351215240429

if __name__ == '__main__':
    main()
