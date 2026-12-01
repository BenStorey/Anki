#!/usr/bin/env python3
"""Hand-fix the 14 死ぬ-family contamination stragglers.

12 sentence-expressions get proper translations (they're sentence-notes
that carried 死ぬ's meaning). 性衝動 "Sexual Urge" is CORRECT for 性衝動
(sexual impulse/drive) — left alone. ともなると/でなくてなんろう are grammar
notes → correct grammar glosses.
"""
import re
import sqlite3
import sys

COLLECTION = '/home/ben/snap/anki-desktop/common/User 1/collection.anki2'
JP_ENHANCED_MID = 1738229000

TRANSLATIONS = {
    '被災者を救うための特別な措置が取られました。':
        'Special measures were taken to rescue the disaster victims.',
    '私があなたの安全を保障します。':
        'I guarantee your safety.',
    '違法駐車の取り締まりが厳しくなったの。':
        'Crackdowns on illegal parking have gotten stricter.',
    '昨年は異常な冷夏で、稲作は１０年ぶりの凶作だった。':
        'Last year had an unusually cold summer, and the rice harvest was '
        'the worst in ten years.',
    '可笑しな':
        'strange, odd, funny',
    '彼は粋な格好をしてる':
        'He is dressed stylishly.',
    '彼は莫大な遺産を残した':
        'He left behind an enormous fortune.',
    'アラスカは寒冷な土地です':
        'Alaska is a cold region.',
    '彼は何て哀れな男なんだ':
        'What a pitiful man he is.',
    'あなたの言葉で報われました':
        'Your words made it all worthwhile.',
    '用意周到に見えてどこかで抜けるしな。':
        'He seems meticulous, but something\'s missing.',
    'ともなると':
        'with ~ coming into play; once ~ is involved',
    'でなくてなんだろう':
        'what else could it be but ~ (rhetorical emphasis)',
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
    fixed = 0
    for (nid, flds) in cur.execute(
            'SELECT id, flds FROM notes WHERE mid = ? '
            'AND (instr(flds, "Die / Pass away") > 0 '
            'OR instr(flds, "Sexual Urge") > 0)',
            (JP_ENHANCED_MID,)).fetchall():
        p = flds.split('\x1f')
        expr = p[0].strip()
        if '性衝動' in expr:
            continue  # 性衝動 = sexual urge/drive — the gloss is correct
        # grammar notes get a grammar gloss; sentences get translations
        trans = TRANSLATIONS.get(expr.replace('\u3000', ' ').strip())
        if trans is None:
            # fuzzy: strip Grammar suffix / fullwidth spaces
            core = re.sub(r'\s*Grammar\s*$', '', expr)
            core = core.replace('\u3000', ' ').strip()
            trans = TRANSLATIONS.get(core)
        if trans is None:
            print(f'NO TRANSLATION for {expr[:40]!r}')
            continue
        p[1] = trans
        cur.execute('UPDATE notes SET flds = ?, usn = -1 WHERE id = ?',
                    ('\x1f'.join(p[:14]), nid))
        fixed += 1
    con.commit()
    con.close()
    print(f'hand-fixed: {fixed}')


if __name__ == '__main__':
    main()
