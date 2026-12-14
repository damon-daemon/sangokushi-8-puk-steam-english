"""Generate build/patches.h: the runtime patches our koeicda.dll applies to San8WPK.exe's image
(hook/exepatch.c), from
  - tools/exepatch.py DATA (table/code layouts), and
  - the program strings: tl/exestr.txt English + tl/exestr_refs.tsv (tools/exestr.py).
English that fits the string's slot is written in place; longer English goes into BLOB (inside the
DLL) and every reference to the string is repointed there (not possible for MID strings: error).

Each patch carries a check of what it replaces: FNV-1a of the original bytes (P_BYTES) or the
original address (P_BLOB), so no Koei bytes end up in the DLL, and a different EXE build is left
alone (counted as "bad" in the log).

usage: patchgen.py        (orig/ from tools/setup.py)"""
import os, re, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import paths, exepatch, exestr  # noqa: E402
import pefile  # noqa: E402

OUT = os.path.join(paths.BUILD, 'patches.h')
TEXT_END = 0x6d0000      # end of the encrypted .text (imports start at 0x6d0000)


# sprintf formats whose stack buffer is small: the most bytes the English may have besides its
# conversions (buffer - 1 - the longest Chinese arguments: city 6, force / officer name 8, post 9)
FIXED_MAX = {
    0x6e7554: 17,   # 0x4deac0, 32 bytes: city, force
    0x6e7568: 10,   #                     city (4: every city has 2 hanzi), force, post (Tactician)
    0x6e7540: 16,   #                     city, post
    0x6e757c: 16,   #                     city, post
    0x6e7534: 25,   #                     city
    0x6e8f68: 13,   # 0x53ff60, 16 bytes: %d (2 digits)
    0x6e8254: 9,    # 0x51aa40, 12 bytes: %d (2 digits)
}


def fnv(b):
    h = 0x811c9dc5
    for c in b:
        h = ((h ^ c) * 16777619) & 0xffffffff
    return h


def image():
    """va -> bytes reader over orig San8WPK.exe (sections outside the encrypted .text)"""
    pe = pefile.PE(paths.exe(), fast_load=True)
    base = pe.OPTIONAL_HEADER.ImageBase

    def read(va, n):
        return pe.get_data(va - base, n)
    return read


def strings(read):
    """-> ([(va, len, 'B'|'R', check, bytes)], blob, errors)"""
    zh, refs, tl = exestr.chinese(), exestr.load_refs(), exestr.load_tl()
    want = exestr.resolve(zh, tl)
    out, blob, bad = [], bytearray(), []
    own = {}        # reference address -> BLOB offset of its own string (VA@REF lines)
    for (va, at), en in sorted(exestr.load_ref_tl().items()):
        if va not in refs or at not in [r for r, _ in refs[va][2]] or refs[va][1]:
            bad.append('%x@%x: no such reference' % (va, at))
            continue
        b = en.encode('big5') + b'\0'
        own[at] = len(blob)
        blob += b + b'\0' * (-len(b) % 4)
        out.append((at, 4, 'R', va, struct.pack('<I', own[at])))
    for va, en in sorted(want.items()):
        slot, mid, rs = refs[va]
        if va in FIXED_MAX and len(re.sub(r'%[-0-9*]*[sd]', '', en)) > FIXED_MAX[va]:
            bad.append('%x: at most %d bytes besides the conversions (stack buffer): %r' % (va, FIXED_MAX[va], en))
            continue
        if not exestr.check_fmt(zh[va], en):
            bad.append('%x: printf conversions differ: %r -> %r' % (va, zh[va], en))
            continue
        try:
            b = en.encode('big5') + b'\0'
        except UnicodeEncodeError as e:
            bad.append('%x: %s' % (va, e))
            continue
        if len(b) <= slot:
            out.append((va, slot, 'B', fnv(read(va, slot)), b + b'\0' * (slot - len(b))))
        elif mid:
            bad.append('%x: referenced mid-string, English must fit %d bytes: %r' % (va, slot - 1, en))
        elif any(k == 'load' for _, k in rs):
            bad.append('%x: copied inline (fixed length), English must fit %d bytes: %r' % (va, slot - 1, en))
        else:
            off = len(blob)
            blob += b + b'\0' * (-len(b) % 4)
            for at, _ in rs:
                if at not in own:
                    out.append((at, 4, 'R', va, struct.pack('<I', off)))
    return out, blob, bad


def cbytes(b):
    return ','.join('%d' % c for c in b)


def main():
    read = image()
    pats = [(va, len(new), 'B', fnv(old), new) for va, old, new in exepatch.DATA]
    # .text is encrypted on disk (SteamStub): code patches are checked against the decrypted dump
    # when there is one (dump/unstub.py); the DLL checks every patch again in the running game.
    dec = os.path.join(paths.ROOT, 'dump', 'SAN8WPK.dec.exe')
    if os.path.exists(dec):
        pe = pefile.PE(dec, fast_load=True)
        read = lambda va, n: pe.get_data(va - pe.OPTIONAL_HEADER.ImageBase, n)  # noqa: E731
    for va, old, new in exepatch.DATA:
        assert len(old) == len(new), 'exepatch %x: length' % va
        if os.path.exists(dec) or va >= TEXT_END:
            assert read(va, len(old)) == old, 'exepatch %x: original bytes differ' % va
    sread = image()     # strings live in .rdata/.data (not encrypted): read them from orig/
    sp, blob, bad = strings(sread)
    pats += sp
    for m in bad:
        print('!', m)
    lines = ['/* generated by tools/patchgen.py: do not edit */',
             'static u8 BLOB[] = {%s};' % (cbytes(blob) or '0')]
    for i, (va, n, kind, chk, data) in enumerate(pats):
        lines.append('static const u8 D%d[] = {%s};' % (i, cbytes(data)))
    lines.append('#define NPATCHES %du' % len(pats))
    lines.append('static const struct patch PATCHES[%d] = {' % max(1, len(pats)))
    for i, (va, n, kind, chk, data) in enumerate(pats):
        lines.append('    {0x%x, %d, %s, 0x%08x, D%d},' % (va, n, 'P_BYTES' if kind == 'B' else 'P_BLOB', chk, i))
    lines.append('};')
    os.makedirs(paths.BUILD, exist_ok=True)
    with open(OUT, 'w') as f:
        f.write('\n'.join(lines) + '\n')
    nin = sum(1 for p in sp if p[2] == 'B')
    print('%s: %d patches (%d layout, %d strings in place, %d references to %d bytes moved), %d errors'
          % (OUT, len(pats), len(exepatch.DATA), nin, len(sp) - nin, len(blob), len(bad)))
    if bad:
        sys.exit(1)


if __name__ == '__main__':
    main()
