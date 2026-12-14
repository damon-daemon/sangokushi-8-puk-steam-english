"""San8WPK.exe program strings (Big5 in .data, referenced from the code or pointer tables) -> English.

San8WPK.exe is never changed on disk: our koeicda.dll applies the strings at run time (build/patches.h,
tools/patchgen.py). Its .text is SteamStub-encrypted, so finding the references needs the decrypted
analysis image (dump/, local only); the result is committed as addresses only:

  tl/exestr_refs.tsv   VA<TAB>slot<TAB>flags<TAB>ref,ref,...   (survey output; ref = VA:kind)
  tl/exestr.txt        VA<TAB>English   (our translation; no Koei text in the repo)
  script/exestr.txt    VA<TAB>Chinese<TAB>English<TAB># refs   (local working copy, git-ignored)

Survey: a string = NUL-terminated Big5 (common-character range) in .rdata or .data (the Steam build's
compiler puts literals in .rdata; the CD build had them in .data), starting after a NUL or at a
4-byte boundary, with a reference: an imm32 of push / mov r32 / mov r/m32 / lea in .text, or an
aligned pointer word in .rdata/.data. (A 2-character string of one ASCII byte + one CJK character is table noise.) A
reference into the middle of a string is flagged MID: that string can only change in place.
slot = the string's bytes up to the next one (NUL and padding to 4 bytes included, cut at the next
referenced address).

English: empty line or missing = keep the Chinese unless another string with the same Chinese has
English (translation memory); "-" = keep the Chinese on purpose (names the hook translates at draw
time, sentinels, file names). "\\n" = newline. printf conversions must match the Chinese.

  exestr.py survey [DECRYPTED.EXE]  (local) write tl/exestr_refs.tsv from the analysis image
  exestr.py export                  write/merge script/exestr.txt (Chinese from orig/, English from tl/)
  exestr.py save                    script/exestr.txt English column -> tl/exestr.txt
  exestr.py todo [N]                unique Chinese strings without English
  exestr.py stats
"""
import bisect, collections, os, re, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import paths, exepatch  # noqa: E402
ROOT = paths.ROOT
DUMP = os.path.join(ROOT, 'dump', 'SAN8WPK.dec.exe')
REFS = os.path.join(paths.TL, 'exestr_refs.tsv')
TL = os.path.join(paths.TL, 'exestr.txt')
WORK = os.path.join(paths.SCRIPT, 'exestr.txt')
BASE = 0x400000
GOOD = re.compile(rb'^(?:[\xa1-\xa3\xa4-\xc6\xc9-\xf9][\x40-\x7e\xa1-\xfe]|\x81\x40|[\x09\x0a\x0d\x20-\x7e])+$')
# (81 40 = a Shift-JIS full-width space left in a format string (0x6fae40, duel prompt), shown as boxes)
FMT = re.compile(r'%[-+ #0]*\d*(?:\.\d+)?[hl]?[diouxXcsfeEgGp%]')


def convs(s):
    return [re.sub(r'^%[-+ #0]*\d*(?:\.\d+)?', '%', c) for c in FMT.findall(s)]


class Exe:
    """Sections of San8WPK.exe by name: (va, file offset, raw size); file bytes in .raw"""
    def __init__(self, path=None):
        import pefile
        self.path = path or paths.exe()
        self.pe = pefile.PE(self.path, fast_load=True)
        self.raw = bytes(open(self.path, 'rb').read())
        self.sec = {s.Name.rstrip(b'\0').decode(): s for s in self.pe.sections}

    def span(self, name):
        s = self.sec[name]
        return s.VirtualAddress + BASE, s.PointerToRawData, min(s.SizeOfRawData, s.Misc_VirtualSize)

    def data(self):
        """(va, bytes) of .rdata..end of .data's raw part (contiguous in San8WPK.exe)"""
        rva, roff, _ = self.span('.rdata')
        dva, doff, dlen = self.span('.data')
        assert doff - roff == dva - rva
        return rva, self.raw[roff:doff + dlen]


def cstr(dva, data, va):
    """the Chinese string starting at va, or None"""
    o = va - dva
    if not 0 <= o < len(data) or (o and data[o - 1] and va % 4):    # start: after a NUL or aligned
        return None
    e = data.find(b'\0', o)
    if e < 0:
        return None
    s = data[o:e]
    if not GOOD.match(s) or not re.search(rb'[\xa4-\xf9]', s):
        return None
    try:
        t = s.replace(b'\x81\x40', b'\xa1\x40').decode('big5')
    except UnicodeDecodeError:
        return None
    if len(t) == 2 and re.search(r'[\x20-\x7e]', t):
        return None
    return t


def slot_len(dva, data, va, n):
    """bytes from va up to the next string: n + NUL + zero padding up to a 4-byte boundary"""
    o = va - dva
    e = o + n + 1
    while e < len(data) and data[e] == 0 and (dva + e) % 4:
        e += 1
    return e - o


def imm_kind(tb, i):
    """kind of the instruction whose imm32/disp32 operand is at tb[i:i+4] (None = not an address)"""
    p = tb[i - 1]
    if p == 0x68:
        return 'push'
    if 0xb8 <= p <= 0xbf:
        return 'mov'
    if i >= 2 and tb[i - 2] == 0x8d and (p & 0xc7) == 5:
        return 'lea'
    # C7 /0 imm32: the immediate is the last operand
    for back, ok in ((1, lambda m: m & 0xc0 == 0 and m & 7 not in (4, 5)),
                     (2, lambda m: m & 0xc0 == 0x40 and m & 7 != 4),
                     (3, lambda m: m & 0xc7 == 0x44),
                     (5, lambda m: m & 0xc0 == 0x80 and m & 7 != 4),
                     (6, lambda m: m & 0xc7 in (0x84, 0x05))):
        a = i - back - 1
        if a >= 0 and tb[a] == 0xc7 and ok(tb[a + 1]) and tb[a + 1] & 0x38 == 0:
            return 'movm'
    # loads from an absolute address (inlined strcpy / strcat of a short literal: mov eax, [str];
    # mov cl, [str+4]; mov [buf], eax ...): exactly the string + NUL is copied, whatever the slot holds
    if p in (0xa0, 0xa1) or (i >= 2 and tb[i - 2] in (0x8b, 0x8a) and (p & 0xc7) == 5):
        return 'load'
    return None


def survey(path=DUMP):
    """-> ({va: Chinese}, {va: [(ref va, kind)]}, {va: slot}, set of va with mid refs)"""
    exe = Exe(path)
    dva, data = exe.data()
    dlen = len(data)
    tva, toff, tlen = exe.span('.text')
    tb = exe.raw[toff:toff + tlen]
    lo, hi = (dva >> 16) & 0xff, ((dva + dlen - 1) >> 16) & 0xff
    cand = []                                   # (word va, target, kind)
    text = set()                                # .rdata/.data words that look like ASCII text
    for m in re.finditer(rb'[%s-%s]\x00' % (re.escape(bytes([lo])), re.escape(bytes([hi]))), tb):
        i = m.start() - 2
        if i < 1:
            continue
        w = struct.unpack_from('<I', tb, i)[0]
        if not dva <= w < dva + dlen:
            continue
        k = imm_kind(tb, i)
        if k:
            cand.append((tva + i, w, k))
    for n in ('.rdata', '.data'):
        v, o, ln = exe.span(n)
        b = exe.raw[o:o + ln]
        for i in range(0, ln - 3, 4):
            w = struct.unpack_from('<I', b, i)[0]
            if dva <= w < dva + dlen:
                cand.append((v + i, w, 'ptr'))
                # ASCII text that happens to read as an address ("Run\0" = 0x006e7552), with no
                # pointer next to it: not used to cut slots or mark MID strings
                near = [struct.unpack_from('<I', b, k)[0] for k in (i - 4, i + 4) if 0 <= k <= ln - 4]
                if all(0x20 <= c < 0x7f for c in b[i:i + 3]) and \
                        not any(dva <= x < dva + dlen for x in near):
                    text.add(v + i)
    # inlined copies that tools/exepatch.py rewrites
    cand = [c for c in cand if not (c[2] == 'load' and any(a <= c[0] < b for a, b in exepatch.LOAD_DROP))
            and not any(a <= c[1] < b for a, b in exepatch.STR_SKIP)]
    cand += [(at, w, k) for at, (w, k) in exepatch.REF_ADD.items()]
    strs, refs = {}, collections.defaultdict(list)
    for at, w, k in cand:
        if w not in strs:
            t = cstr(dva, data, w)
            if t is None:
                continue
            strs[w] = t
        refs[w].append((at, k))
    starts = sorted(strs)
    slot = {va: slot_len(dva, data, va, len(strs[va].encode('big5'))) for va in starts}
    # a slot ends at the next referenced address: the zero padding of one string can be another
    # (empty) string, e.g. the game's shared "" at 0x6d0c71 inside the 0x6d0c6c slot
    targets = sorted(set(w for at, w, _ in cand if at not in text))
    for va in starts:
        j = bisect.bisect_right(targets, va)
        if j < len(targets) and targets[j] < va + slot[va]:
            slot[va] = max(len(strs[va].encode('big5')) + 1, targets[j] - va)
    ends = [va + len(strs[va].encode('big5')) for va in starts]
    # an inlined copy moves exactly the string + NUL (kind 'load'; its later loads point into the
    # string and are no MID references): English in place must fit the Chinese length there
    loaded = set(va for va in starts if any(k == 'load' for _, k in refs[va]))
    for va in loaded:
        if not all(at in exepatch.LOAD_WIDE for at, k in refs[va] if k == 'load'):
            slot[va] = len(strs[va].encode('big5')) + 1
    mid = set()
    for at, w, k in cand:
        if at in text:
            continue
        j = bisect.bisect_right(starts, w) - 1
        if j >= 0 and starts[j] < w <= ends[j] and w != starts[j] and k == 'load' and starts[j] in loaded:
            continue
        if j >= 0 and starts[j] < w < ends[j]:
            mid.add(starts[j])
    # the tail of an inlined copy is no string of its own
    for j, va in enumerate(starts):
        k = j - 1
        if k >= 0 and starts[k] in loaded and va <= ends[k] and all(kd == 'load' for _, kd in refs[va]):
            del strs[va], refs[va]
    return strs, dict(refs), slot, mid


def write_refs(path=DUMP):
    strs, refs, slot, mid = survey(path)
    with open(REFS, 'w') as f:
        f.write('# San8WPK.exe strings (tools/exestr.py survey): VA<TAB>slot<TAB>flags<TAB>refs (VA:kind)\n')
        for va in sorted(strs):
            f.write('%x\t%d\t%s\t%s\n' % (va, slot[va], 'MID' if va in mid else '-',
                                          ','.join('%x:%s' % r for r in sorted(refs[va]))))
    print('%d strings, %d unique, %d MID -> %s' % (len(strs), len(set(strs.values())), len(mid), REFS))


def load_refs():
    """-> {va: (slot, mid, [(ref va, kind)])}"""
    out = {}
    for ln in open(REFS):
        if ln.startswith('#'):
            continue
        va, slot, fl, rs = ln.rstrip('\n').split('\t')
        out[int(va, 16)] = (int(slot), fl == 'MID',
                            [(int(a, 16), k) for a, k in (r.split(':') for r in rs.split(',') if r)])
    return out


def chinese():
    """-> {va: Chinese} for the surveyed strings, read from orig/SAN8WPK.EXE (.data is not encrypted)"""
    dva, data = Exe().data()
    out = {}
    for va in load_refs():
        t = cstr(dva, data, va)
        if t is None:
            sys.exit('%x: no string in orig/%s: wrong EXE or survey' % (va, paths.EXE_NAME))
        out[va] = t
    return out


# --- tl files ------------------------------------------------------------------------------

def esc(s):
    return s.replace('\\', '\\\\').replace('\n', '\\n').replace('\t', '\\t').replace('\r', '\\r')


def unesc(s):
    return re.sub(r'\\(.)', lambda m: {'n': '\n', 't': '\t', 'r': '\r'}.get(m.group(1), m.group(1)), s)


def load_tl(path=TL):
    """-> {va: English} (escapes resolved)"""
    out = {}
    if os.path.exists(path):
        for ln in open(path, encoding='utf-8'):
            ln = ln.rstrip('\n')
            if ln and not ln.startswith('#'):
                f = ln.split('\t')
                if '@' not in f[0]:
                    out[int(f[0], 16)] = unesc(f[1]) if len(f) > 1 else ''
    return out


def load_ref_tl(path=TL):
    """-> {(va, ref address): English}: lines 'VA@REF<TAB>English' give one reference its own string"""
    out = {}
    if os.path.exists(path):
        for ln in open(path, encoding='utf-8'):
            f = ln.rstrip('\n').split('\t')
            if len(f) > 1 and '@' in f[0] and not ln.startswith('#'):
                va, at = f[0].split('@')
                out[int(va, 16), int(at, 16)] = unesc(f[1])
    return out


def resolve(zh, tl):
    """-> {va: English} for every string that gets English (translation memory by Chinese)"""
    mem = {}
    for va in sorted(tl):
        if tl[va] and va in zh:
            mem.setdefault(zh[va], tl[va])
    out = {}
    for va in zh:
        en = tl.get(va) or mem.get(zh[va], '')
        if en and en != '-':
            out[va] = en
    return out


def check_fmt(zh, en):
    return convs(zh) == convs(en)


def export():
    zh, refs, tl = chinese(), load_refs(), load_tl()
    old = {}
    if os.path.exists(WORK):                    # unsaved English in the working copy wins
        for ln in open(WORK, encoding='utf-8'):
            f = ln.rstrip('\n').split('\t')
            if not ln.startswith('#') and len(f) >= 3 and f[2]:
                old[int(f[0], 16)] = unesc(f[2])
    os.makedirs(paths.SCRIPT, exist_ok=True)
    with open(WORK, 'w', encoding='utf-8') as f:
        f.write('# San8WPK.exe strings (exestr.py export; save -> tl/exestr.txt). VA<TAB>Chinese<TAB>English'
                '  (empty = same as another line with this Chinese; "-" = keep Chinese)\n')
        for va in sorted(zh):
            slot, mid, rs = refs[va]
            info = ' '.join(sorted(set(k for _, k in rs))) + (' MID' if mid else '')
            f.write('%x\t%s\t%s\t# %d %s slot %d\n' % (va, esc(zh[va]), esc(old.get(va, tl.get(va, ''))),
                                                      len(rs), info, slot))
    print('%d strings, %d unique -> %s' % (len(zh), len(set(zh.values())), WORK))


def save():
    zh = chinese()
    out, bad = [], 0
    for ln in open(WORK, encoding='utf-8'):
        f = ln.rstrip('\n').split('\t')
        if ln.startswith('#') or len(f) < 3 or not f[2]:
            continue
        va, en = int(f[0], 16), unesc(f[2])
        if en != '-' and not check_fmt(zh[va], en):
            print('! %x printf conversions differ: %s -> %s' % (va, esc(zh[va]), f[2]))
            bad += 1
        out.append('%x\t%s\n' % (va, esc(en)))
    with open(TL, 'w', encoding='utf-8') as f:
        f.write('# San8WPK.exe strings: VA<TAB>English (tools/exestr.py; "-" = keep the original)\n')
        f.writelines(out)
    print('%d lines -> %s, %d printf errors' % (len(out), TL, bad))


def todo(n=None):
    zh, tl = chinese(), load_tl()
    have = set(zh[va] for va in resolve(zh, tl)) | set(zh[va] for va, en in tl.items() if en == '-' and va in zh)
    seen = []
    for va in sorted(zh):
        if zh[va] not in have and zh[va] not in seen:
            seen.append(zh[va])
    for s in seen[:n]:
        print(esc(s))
    print('%d unique without English' % len(seen), file=sys.stderr)


def stats():
    zh, tl = chinese(), load_tl()
    en = resolve(zh, tl)
    keep = sum(1 for va in zh if va not in en and tl.get(va) == '-')
    print('%d strings: %d English, %d kept Chinese ("-"), %d untranslated'
          % (len(zh), len(en), keep, len(zh) - len(en) - keep))


def main():
    a = sys.argv[1:]
    if not a:
        sys.exit(__doc__)
    if a[0] == 'survey':
        write_refs(*a[1:])
    elif a[0] == 'export':
        export()
    elif a[0] == 'save':
        save()
    elif a[0] == 'todo':
        todo(int(a[1]) if len(a) > 1 else None)
    elif a[0] == 'stats':
        stats()
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main()
