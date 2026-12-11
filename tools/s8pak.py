"""Patch pack for the changed data files (M_MSG.S8, D_SCE.S8, G_*.S8 ...): build/SAN8EN.PAK.

The release can't contain Koei's files, so each changed file is stored as a diff against the clean
Steam file: COPY ranges of the original + ADD our bytes. Our koeicda.dll (hook/datafiles.c) reads the
pack at start-up, checks each original (size + CRC-32), writes the patched copy to <game>\\english\\
and redirects the game's opens of that file there. The Steam files are never changed.
The entry "@LAUNCHER" is the launcher's English resource DLL (tools/launcher.py), a diff against
San8WPK_Launcher.exe that the DLL writes to <game>\\San8WPK_LauncherLOC.dll.

Format (little-endian):
  header  "S8EN" u32 version (1) u32 count
  entry   char name[16] (NUL-padded, Steam spelling)  u32 orig_size u32 orig_crc
          u32 new_size u32 new_crc  u32 ops_offset u32 ops_length          (40 bytes each)
  ops     tag 0 ADD: uleb len, len bytes | tag 1 COPY: uleb len, sleb (src - end of last copy)
          | tag 2 END

usage: s8pak.py make OUT.PAK NAME=NEWFILE ...   (original from orig/, by name)
       s8pak.py apply PAK FOLDER OUTDIR          (reference decoder, for tests)
       s8pak.py list PAK"""
import os, struct, sys, zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths  # noqa: E402

KEY = 12          # bytes hashed per index entry
STEP = 4          # original indexed every STEP bytes
MIN_COPY = 16     # shorter matches stay ADD bytes
ENTRY = struct.Struct('<16s6I')


def uleb(n):
    out = bytearray()
    while True:
        b = n & 0x7f
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def sleb(n):
    return uleb((n << 1) ^ (n >> 63) if n < 0 else n << 1)


def diff(old, new):
    """Greedy copy/add diff of new against old -> ops bytes."""
    index = {}
    for i in range(0, len(old) - KEY + 1, STEP):
        index.setdefault(old[i:i + KEY], i)
    ops = bytearray()
    lit = bytearray()
    last = 0                     # end of the last copy in old
    i = 0
    n = len(new)

    def flush_lit():
        if lit:
            ops.append(0); ops.extend(uleb(len(lit))); ops.extend(lit); lit.clear()

    while i < n:
        j = index.get(new[i:i + KEY]) if i + KEY <= n else None
        if j is None:
            lit.append(new[i]); i += 1
            continue
        a, b = i, j                                     # extend backwards into pending literals
        while i - a < len(lit) and b > 0 and new[a - 1] == old[b - 1]:
            a -= 1; b -= 1
        e = i + KEY
        f = j + KEY
        while e < n and f < len(old) and new[e] == old[f]:
            e += 1; f += 1
        if e - a < MIN_COPY:
            lit.append(new[i]); i += 1
            continue
        del lit[len(lit) - (i - a):]
        flush_lit()
        ops.append(1); ops.extend(uleb(e - a)); ops.extend(sleb(b - last))
        last = b + (e - a)
        i = e
    flush_lit()
    ops.append(2)
    return bytes(ops)


def apply(old, ops):
    out = bytearray()
    p = 0
    last = 0

    def rd():
        nonlocal p
        v = s = 0
        while True:
            b = ops[p]; p += 1
            v |= (b & 0x7f) << s; s += 7
            if not b & 0x80:
                return v
    while True:
        t = ops[p]; p += 1
        if t == 2:
            return bytes(out)
        ln = rd()
        if t == 0:
            out += ops[p:p + ln]; p += ln
        else:
            z = rd(); d = -(z >> 1) - 1 if z & 1 else z >> 1
            src = last + d
            assert 0 <= src and src + ln <= len(old)
            out += old[src:src + ln]; last = src + ln


def crc(b):
    return zlib.crc32(b) & 0xffffffff


def steam_name(name):
    """The Steam folder's spelling (tools/steam_files.tsv), e.g. M_MSG.S8 -> m_msg.s8."""
    tsv = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'steam_files.tsv')
    for line in open(tsv, encoding='utf-8'):
        f = line.split('\t')[0]
        if f.lower() == name.lower():
            return f
    return name


LAUNCHER = '@LAUNCHER'                   # entry made from Steam's launcher EXE; the DLL writes it to OUT_NAME
SRC_NAME = {LAUNCHER: 'San8WPK_Launcher.exe'}
OUT_NAME = {LAUNCHER: 'San8WPK_LauncherLOC.dll'}


def source(name):
    """The file an entry is a diff against."""
    return SRC_NAME.get(name, name)


def make(out, files):
    """files: [(name, new bytes)] -> pack at out."""
    ents, blobs = [], []
    off = 12 + ENTRY.size * len(files)
    for name, new in files:
        old = open(paths.orig(source(name)), 'rb').read()
        ops = diff(old, new)
        assert apply(old, ops) == new
        nm = steam_name(name).encode()
        assert len(nm) < 16
        ents.append(ENTRY.pack(nm, len(old), crc(old), len(new), crc(new), off, len(ops)))
        blobs.append(ops)
        off += len(ops)
        print('  %-12s %9d -> %9d bytes, ops %d' % (nm.decode(), len(old), len(new), len(ops)))
    with open(out, 'wb') as f:
        f.write(b'S8EN' + struct.pack('<II', 1, len(files)))
        for e in ents:
            f.write(e)
        for b in blobs:
            f.write(b)


def read(pak):
    d = open(pak, 'rb').read()
    assert d[:4] == b'S8EN' and struct.unpack_from('<I', d, 4)[0] == 1
    n = struct.unpack_from('<I', d, 8)[0]
    for k in range(n):
        nm, osz, ocrc, nsz, ncrc, off, ln = ENTRY.unpack_from(d, 12 + ENTRY.size * k)
        yield nm.rstrip(b'\0').decode(), osz, ocrc, nsz, ncrc, d[off:off + ln]


def main(argv):
    if argv[0] == 'make':
        make(argv[1], [(a.split('=', 1)[0], open(a.split('=', 1)[1], 'rb').read()) for a in argv[2:]])
    elif argv[0] == 'list':
        for nm, osz, ocrc, nsz, ncrc, ops in read(argv[1]):
            print('%-12s %9d %08x -> %9d %08x  ops %d' % (nm, osz, ocrc, nsz, ncrc, len(ops)))
    elif argv[0] == 'apply':
        os.makedirs(argv[3], exist_ok=True)
        have = {f.lower(): f for f in os.listdir(argv[2])}
        for nm, osz, ocrc, nsz, ncrc, ops in read(argv[1]):
            old = open(os.path.join(argv[2], have[source(nm).lower()]), 'rb').read()
            assert len(old) == osz and crc(old) == ocrc, nm + ': not the expected original'
            new = apply(old, ops)
            assert len(new) == nsz and crc(new) == ncrc
            open(os.path.join(argv[3], OUT_NAME.get(nm, nm)), 'wb').write(new)
            print('ok', nm)
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main(sys.argv[1:])
