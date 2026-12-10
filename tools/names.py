"""Big5 -> English names dictionary (hook dict.h + translators' hints) from tl/names/ (English only) and orig/.

The Chinese keys come from D_SCE.S8 (tools/s8scen.py); tl/names holds only English, by table index:
  officers.tsv   index (0-657) <TAB> name <TAB> style name   (keys: surname+given = N, style = U)
  places.tsv     region|loc|city <TAB> index <TAB> English
  titles.tsv     index <TAB> English                          (皇帝, 魏王 ... 州牧)
  items.tsv      index <TAB> English
  forces.tsv     index <TAB> English
  couplets.tsv   index <TAB> English                          (scenario couplets; drawn after a date:
                                                               "184年 1月 <couplet>", so kind N)
  extra.tsv      Chinese <TAB> English [<TAB> kind]           (optional: historical names the tables
                                                               don't have; no game text)
Tables list a name once (its first index); records with the same Chinese share the key.
kind: N = name (also replaced inside longer strings; a 1-character key only where no other Chinese
touches it), U = whole string only (generic roles, style names, 1-character items/forces).
Output: build/names.tsv (Chinese<TAB>English<TAB>kind; local, has Chinese).

usage: names.py tsv [OUT] | stats | find TEXT | check"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths, s8scen  # noqa: E402

DIR = os.path.join(paths.TL, 'names')
OUT = os.path.join(paths.BUILD, 'names.tsv')
# officer records that are roles, not names (文官 Official, 市民 Townsman ...): whole strings only
ROLES = {575, 577, 579, 580, 581, 582, 583, 584, 585, 586, 588, 591, 592, 595, 596, 597}


def rows(name):
    p = os.path.join(DIR, name)
    if not os.path.exists(p):
        return
    for ln in open(p, encoding='utf-8'):
        ln = ln.rstrip('\n')
        if ln and not ln.startswith('#'):
            yield ln.split('\t')


def table():
    """-> {Chinese: (English, kind, source)}; raises on conflicting English for one key"""
    out = {}

    def add(zh, en, kind, src):
        if not zh or not en:
            return
        if zh in out and out[zh][0] != en:
            raise ValueError('%s: %s (%s) vs %s (%s)' % (zh, out[zh][0], out[zh][2], en, src))
        if zh in out and out[zh][1] == 'N':
            kind = 'N'
        out[zh] = (en, kind, src)

    d = s8scen.load()
    offs = s8scen.officers(d)
    tl_off = {int(r[0]): r[1:] for r in rows('officers.tsv')}
    for i, (a, b, st) in enumerate(offs):
        if i in tl_off and a:
            add((a + b).decode('big5'), tl_off[i][0], 'U' if i in ROLES else 'N', 'officer')

    place = {(r[0], int(r[1])): r[2] for r in rows('places.tsv')}
    for kind in ('region', 'loc', 'city'):
        for i, zh in enumerate(s8scen.table(d, kind)):
            if (kind, i) in place:
                add(zh.decode('big5'), place[kind, i], 'N', kind)
    for kind, fn in (('title', 'titles.tsv'), ('item', 'items.tsv'), ('force', 'forces.tsv'),
                     ('couplet', 'couplets.tsv')):
        en = {int(r[0]): r[1] for r in rows(fn)}
        for i, zh in enumerate(s8scen.table(d, kind)):
            if i in en:
                z = zh.decode('big5')
                k = 'U' if len(z) == 1 and kind in ('item', 'force') else 'N'
                add(z, en[i], k, kind)
    for r in rows('extra.tsv'):
        add(r[0], r[1], (r[2:] or ['N'])[0], 'extra')
    # style names last and only as whole strings: never over a name or a word
    for i, (a, b, st) in enumerate(offs):
        if st and i in tl_off and len(tl_off[i]) > 1 and tl_off[i][1]:
            z = st.decode('big5')
            if z not in out:
                out[z] = (tl_off[i][1], 'U', 'style')
    return out


def write(path=OUT):
    t = table()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        for k in sorted(t):
            f.write('%s\t%s\t%s\n' % (k, t[k][0], t[k][1]))
    return t


def check():
    """officers and items without English, non-ASCII English"""
    d = s8scen.load()
    tl_off = {int(r[0]): r[1:] for r in rows('officers.tsv')}
    bad = 0
    for i, (a, b, st) in enumerate(s8scen.officers(d)):
        if a and (i not in tl_off or not tl_off[i][0]):
            print('officer %d: no English' % i)
            bad += 1
        if st and i in tl_off and (len(tl_off[i]) < 2 or not tl_off[i][1]):
            print('officer %d: no style name' % i)
            bad += 1
    for zh, (en, kind, src) in table().items():
        if not en.isascii():
            print('non-ASCII:', src, en)
            bad += 1
    return bad


def main(argv):
    cmd = argv[0] if argv else 'stats'
    if cmd == 'tsv':
        t = write(argv[1] if len(argv) > 1 else OUT)
        print('names.tsv: %d keys' % len(t))
    elif cmd == 'stats':
        from collections import Counter
        print(Counter((src, kind) for _, kind, src in table().values()))
    elif cmd == 'find':
        for k, (v, kind, src) in sorted(table().items()):
            if argv[1] in k or argv[1].lower() in v.lower():
                print(k, v, kind, src, sep='\t')
    elif cmd == 'check':
        n = check()
        print('%d problems' % n)
    else:
        print(__doc__)


if __name__ == '__main__':
    main(sys.argv[1:])
