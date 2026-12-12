"""Pinyin tables for name input and display (hook/namein.c) -> build/pinyin.h.

English players type names in pinyin (no Chinese IME under Proton). The hook turns each typed syllable
into one Big5 character, so the game stores a normal Chinese name (the game's own checks pass: <= 2
characters per field), and romanizes Chinese names the dictionary doesn't know when it draws them.

Per syllable two characters:
  A = the character that starts a word (the one most used in the game's officer names, else a common
      one-reading character),
  B = the character that continues a word (a one-reading character no officer name uses).
Display: a word starts at every non-B character (after a compound surname; see namein.c), so a typed
"Liu" / "Shangxiang" / "Kongming" comes back exactly. Surnames typed as English go to the game's own
surname characters first ("Zhuge" -> the two characters of Zhuge Liang's surname).

Data: pypinyin (readings), D_SCE.S8 officer names (frequencies, surnames; via tools/s8scen.py) and
tl/names/officers.tsv (English surnames). Output has Big5 codes and pinyin only, no game text.

usage: pinyin.py [OUT] | test WORD..."""
import collections, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths, s8scen, names  # noqa: E402
from pypinyin import pinyin, Style  # noqa: E402

OUT = os.path.join(paths.BUILD, 'pinyin.h')
LEADS = list(range(0xA4, 0xC7)) + list(range(0xC9, 0xFA))
TRAILS = list(range(0x40, 0x7F)) + list(range(0xA1, 0xFF))
NTRAIL = len(TRAILS)                        # 157


def readings(ch):
    """-> list of toneless readings ('v' for u-umlaut), default first"""
    r = pinyin(ch, style=Style.NORMAL, heteronym=True, errors=lambda x: [None])[0]
    out = []
    for s in r:
        if s and s.isascii() and s.isalpha():
            s = s.replace('u:', 'v')
            if s not in out:
                out.append(s)
    return out


def chars():
    """-> {big5 code: char} of all Big5 hanzi"""
    out = {}
    for a in LEADS:
        for b in TRAILS:
            if (a == 0xC6 and b > 0x7E) or (a == 0xF9 and b > 0xD5):
                continue
            try:
                c = bytes([a, b]).decode('cp950')
            except UnicodeDecodeError:
                continue
            if len(c) == 1 and '一' <= c <= '鿿':
                out[(a << 8) | b] = c
    return out


def split_big5(b):
    return [b[i:i + 2] for i in range(0, len(b), 2)]


def tables():
    cs = chars()
    read = {code: readings(c) for code, c in cs.items()}
    offs = s8scen.officers(s8scen.load())
    freq = collections.Counter()
    for a, g, st in offs:
        for f in (a, g, st):
            for ch in split_big5(f):
                if len(ch) == 2:
                    freq[(ch[0] << 8) | ch[1]] += 1
    # English surnames -> game surname (most frequent Chinese for that English)
    tl = {int(r[0]): r[1:] for r in names.rows('officers.tsv')}
    sur = collections.defaultdict(collections.Counter)
    override = {}
    for i, (a, g, st) in enumerate(offs):
        if i in names.ROLES or i not in tl or not a or not tl[i] or ' ' not in tl[i][0]:
            continue
        en = tl[i][0].split(' ')[0]
        if not en.isalpha():
            continue
        sur[en.lower()][a] += 1
        if len(a) == 2:                     # one-character surname: its name reading
            override.setdefault((a[0] << 8) | a[1], collections.Counter())[en.lower()] += 1
    surnames = {en: c.most_common(1)[0][0] for en, c in sur.items()}
    compound = sorted({s for s in surnames.values() if len(s) == 4})
    syl_of = {}
    for code, r in read.items():
        if code in override:
            s = override[code].most_common(1)[0][0]
            if s in r or not r:
                syl_of[code] = s
                continue
        if r:
            syl_of[code] = r[0]
    sylls = sorted(set(syl_of.values()))
    # one syllable list for typing must be able to segment: keep plain a-z syllables
    a_of, b_of = {}, {}
    for s in sylls:
        cand = [c for c in syl_of if syl_of[c] == s]
        single = [c for c in cand if read[c] == [s]]
        used = sorted((c for c in cand if freq[c]), key=lambda c: (-freq[c], c))
        level1 = lambda c: c < 0xC67F                              # noqa: E731 (common characters)
        if used:
            a = used[0]
        else:
            pool = [c for c in single if level1(c)] or single or [c for c in cand if level1(c)] or cand
            a = pool[0]
        rest = [c for c in cand if c != a and not freq[c]]
        pool = ([c for c in rest if read[c] == [s] and level1(c)] or [c for c in rest if read[c] == [s]]
                or [c for c in rest if level1(c)] or rest)
        a_of[s], b_of[s] = a, (pool[0] if pool else a)
    return syl_of, sylls, a_of, b_of, surnames, compound


def display(s):
    return s.replace('v', 'u')


def write(out=OUT):
    syl_of, sylls, a_of, b_of, surnames, compound = tables()
    idx = {s: i + 1 for i, s in enumerate(sylls)}
    bset = {b_of[s] for s in sylls if b_of[s] != a_of[s]}
    cells = [0] * (len(LEADS) * NTRAIL)
    for code, s in syl_of.items():
        li, ti = LEADS.index(code >> 8), TRAILS.index(code & 0xFF)
        cells[li * NTRAIL + ti] = idx[s] | (0x8000 if code in bset else 0)
    L = ['/* generated by tools/pinyin.py: Big5 hanzi <-> pinyin (pypinyin data) */',
         '#define PY_NSYL %d' % len(sylls),
         '/* syllables (typing form, v = u-umlaut), index 1.. */',
         'static const char *const PY_SYL[%d] = {0,' % (len(sylls) + 1)]
    for i in range(0, len(sylls), 12):
        L.append('    ' + ' '.join('"%s",' % s for s in sylls[i:i + 12]))
    L.append('};')
    L.append('static const char *const PY_DISP[%d] = {0,' % (len(sylls) + 1))
    for i in range(0, len(sylls), 12):
        L.append('    ' + ' '.join('"%s",' % display(s) for s in sylls[i:i + 12]))
    L.append('};')
    L.append('/* syllable -> word-start / word-continuation character (Big5) */')
    L.append('static const unsigned short PY_A[%d] = {0,' % (len(sylls) + 1))
    for i in range(0, len(sylls), 12):
        L.append('    ' + ' '.join('0x%04x,' % a_of[s] for s in sylls[i:i + 12]))
    L.append('};')
    L.append('static const unsigned short PY_B[%d] = {0,' % (len(sylls) + 1))
    for i in range(0, len(sylls), 12):
        L.append('    ' + ' '.join('0x%04x,' % b_of[s] for s in sylls[i:i + 12]))
    L.append('};')
    L.append('/* Big5 cell (lead 0xA4-0xC6, 0xC9-0xF9; 157 trails) -> syllable | 0x8000 for a B character */')
    L.append('#define PY_NCELL %d' % len(cells))
    L.append('static const unsigned short PY_CELL[%d] = {' % len(cells))
    for i in range(0, len(cells), 16):
        L.append('    ' + ''.join('%d,' % v for v in cells[i:i + 16]))
    L.append('};')
    sn = sorted(surnames.items())
    L.append('/* English surname (lower case) -> the game\'s surname characters (Big5) */')
    L.append('#define PY_NSUR %d' % len(sn))
    L.append('static const struct { const char *en; const char *zh; } PY_SUR[%d] = {' % len(sn))
    for en, zh in sn:
        L.append('    {"%s", "%s"},' % (en, ''.join('\\x%02x' % b for b in zh)))
    L.append('};')
    L.append('/* two-character surnames (Big5, 4 bytes) */')
    L.append('#define PY_NCOMP %d' % len(compound))
    L.append('static const char *const PY_COMP[%d] = {' % max(1, len(compound)))
    for zh in compound:
        L.append('    "%s",' % ''.join('\\x%02x' % b for b in zh))
    L.append('};')
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, 'w') as f:
        f.write('\n'.join(L) + '\n')
    print('%s: %d syllables, %d B characters, %d surnames, %d compound' %
          (out, len(sylls), len(bset), len(sn), len(compound)))


def main(argv):
    if argv[1:2] == ['test']:
        syl_of, sylls, a_of, b_of, surnames, compound = tables()
        for w in argv[2:]:
            s = w.lower()
            print(w, s in surnames and surnames[s].decode('big5'),
                  s in a_of and bytes([a_of[s] >> 8, a_of[s] & 255]).decode('cp950'),
                  s in b_of and bytes([b_of[s] >> 8, b_of[s] & 255]).decode('cp950'))
        same = sum(1 for s in sylls if a_of[s] == b_of[s])
        print(len(sylls), 'syllables;', same, 'without a separate B character:',
              ' '.join(s for s in sylls if a_of[s] == b_of[s]))
        return
    write(argv[1] if len(argv) > 1 else OUT)


if __name__ == '__main__':
    main(sys.argv)
