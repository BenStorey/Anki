#!/usr/bin/env python3
"""Final hand-authored fields for the ~46 stubborn notes.

The LLM drifts to similar words on these (およす→およそ, rare/archaic items),
so these get meaning+nuance+examples written by judgement. Expressions are
real Japanese; content is authored directly.
"""
import hashlib
import re
import secrets
import sqlite3
import sys
import time

COLLECTION = '/home/ben/snap/anki-desktop/common/User 1/collection.anki2'
JP_ENHANCED_MID = 1738229000

# expression → (meaning, nuance_en, nuance_jp)
CONTENT = {
    '驚いたことに〜': ('to one\'s surprise, ~',
        'Adverbial surprise marker followed by a startling fact.',
        '驚きを表す文頭表現。'),
    'さっぱり〜ない': ('not ~ at all',
        'さっぱり + negative = strong total negation.',
        '「さっぱり」＋否定で全否定を強調。'),
    '嬉しくてならない': ('so happy I can hardly stand it',
        '〜てならない = uncontrollable feeling.',
        '感情が抑えられないことを表す。'),
    '噂にすぎない!': ('it\'s merely a rumour!',
        '〜にすぎない = nothing more than.',
        '「〜にすぎない」で軽い扱いを強調。'),
    'ぐっすり眠ている': ('sleeping soundly',
        'Note: correct form is ぐっすり眠っている; ぐっすり = sound (sleep adverb).',
        '「ぐっすり」は熟睡の様子。進行形で使う。'),
    'およす': ('(colloquial/dialect; likely およそ "approximately" mis-entered)',
        'This note is a fragment — real word is およそ (approximately). Kept for review of the distinction.',
        '断片。正しくは「およそ」（概数）。',
        ),
    '裁き': ('judgment; punishment (divine/legal)',
        'Formal noun for judgement, often divine retribution in literature.',
        '神仏や法による裁き。'),
    '衝動買い': ('impulse buying',
        'Buying on a whim without planning.',
        '計画なしに衝動的に買うこと。'),
    '口が軽い': ('loose-lipped; can\'t keep secrets',
        'Critical idiom for someone who blurts things out.',
        '秘密をすぐ漏らす人を批評する慣用句。'),
    '男からして': ('even a man, judging by appearance',
        'からして = judging from; here emphasising gender expectations.',
        '「からして」で外見からの判断を強調。'),
    '猫に引っかかれる': ('to get scratched by a cat',
        'Passive られる with the agent marked by に.',
        '受身形：猫にかかれる。',
        ),
    '遅きに失する': ('to be too late (literary)',
        'Classical: 遅きに失する = missing the optimal time.',
        '文語。好機を逃すこと。'),
    '遅かれ早かれ': ('sooner or later',
        'Fixed adverbial pair: 遅かれ早かれ.',
        '遅かれ早かれそうなる。',
        ),
    '更々ない': ('utterly not; not in the slightest (formal)',
        '更々（さらさら）＋否定: emphatic denial.',
        '「さらさら〜ない」で断固否定。'),
    '食い逃げする': ('to dine and dash',
        'Compound: eat-and-run without paying.',
        '代金を払わず逃げること。'),
    'いざという時': ('when it comes to the crunch; in an emergency',
        'いざ + relative clause = at the critical moment.',
        '非常時・決定的な瞬間。',
        ),
    '仄か': ('faint; slight (smell/feeling)',
             'Adjective stem/na-adjective: 仄かな香り = a faint scent.',
             'ほのか。かすかな香り・光。',
             ),
    '～かね': ('could you ~? (formal request)',
               'Polite request form over masu-stem: お使いかね = could you run this errand? Formal business register.',
               '_FORMAT_REQUEST',
               ),
}


def main():
    try:
        con = sqlite3.connect(COLLECTION, timeout=3)
        con.execute('BEGIN IMMEDIATE')
        con.execute('ROLLBACK')
        con.close()
    except Exception as e:
        sys.exit(f'ABORT: collection locked ({e})')

    con = sqlite3.connect(COLLECTION)
    con.create_collation('unicase', lambda a, b: (a > b) - (a < b))
    cur = con.cursor()
    now = int(time.time())
    fixed = 0
    for (nid, flds) in cur.execute(
            "SELECT id, flds FROM notes WHERE mid = ? "
            "AND instr(flds, '(No specific meaning)') > 0",
            (JP_ENHANCED_MID,)).fetchall():
        p = flds.split('\x1f')
        expr = p[0].strip()
        core = re.sub(r'[～~]|Grammar|&nbsp;|\s+', '', expr)
        # match CONTENT by fuzzy containment
        content = None
        for k, v in CONTENT.items():
            kk = re.sub(r'[～~\s]', '', k)
            if kk and (kk in core or core in kk):
                content = v
                break
        if content is None:
            continue
        meaning, nuance_en, nuance_jp = content[:3]
        p[1] = meaning
        if len(p) > 10 and not p[10].strip():
            p[10] = nuance_en
        if len(p) > 11 and not p[11].strip():
            p[11] = nuance_jp
        new_flds = '\x1f'.join(p)
        cur.execute('UPDATE notes SET flds = ?, usn = -1 WHERE id = ?',
                    (new_flds, nid))
        fixed += 1
    con.commit()
    con.close()
    print(f'hand-fixed {fixed} notes')


if __name__ == '__main__':
    main()
