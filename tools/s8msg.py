"""M_MSG.S8 (PC, Big5): the compiled message/event script. Parse, show, export, rebuild.

Container "KOEI": u32 magic, u32 0, u32 H, u32 0; u32 table at 0x10 up to H (0xffffffff at H);
entry 0 = H-0x18 (kept as is), entries 1.. = block offsets relative to H+8 (entries 1 and 2 both
0 = the same first block; m_msg: 325 entries, 323 blocks, the last a bare 4-byte header).

Block: u32 head (`$<\0\0`, `$"\0\0`, ...; 0 in the first block) + u32 n + (n-4)/4 u32 message
offsets + code.
Message offsets and jump targets are relative to the code start (= block + 4 + n). Code before the
first message = subroutines (block 50: gosub targets).

Code tokens (interpreter SAN8WPK.EXE 0x421700, skip/length function 0x414230, exec 0x41d610):
  text    any byte but '$' up to and including NUL (Big5 / ASCII; one string, max 0x4af bytes)
  @R      2 bytes, line break (no NUL)
  $ op    '$' + u16 op + args:
          0x11 goto, 0x13-0x17 switch (2/3/4/8/12 targets), 0x18 gosub, 0x19-0x1d switch-gosub:
            u32 offsets into the block code (JUMP)
          0x3e-0x190: NUL-terminated key string ("N", "MIBUN", "AZANA", "KIN" ...): a name/value
          0x1a2-0x1b1 3 u32; 0x1b2-0x1c1, 0x1d7, 0x1d8 one u32; 0x4e9-0x4f7, 0x50a-0x518 two u32;
          0x191-0x19e, 0x1d9-0x1dd, 0x1e2-0x1f4, 0x1f5-0x4d0, 0x554-0x5f4 none;
          others: the EXE's fixed table (0x414230: 0/1/2/3/4 u32), checked against the data.

Notation (show / tl): text as is (Big5 (cp950) decoded), {R} = @R line break, codes as {op} / {op:hexargs}
/ {op:"key"} (op = 4 hex digits), jumps as {op>offset,...} (hex offsets of the original code),
{@} = a jump lands here (inside a message, in front of text): keep it in place.
'{' and '}' never occur in message text.

usage: s8msg.py check                 parse all blocks, verify the rebuild (identity + a resized one)
       s8msg.py show B [M [N]]        messages M..N of block B in notation
       s8msg.py stats                 blocks / messages / strings / characters
       s8msg.py export [OUT]          every message with text in notation -> script/msg.txt
                                      (records `@B.M` + one line; Chinese: script/ is git-ignored)"""
import collections, os, re, struct, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths, exepatch  # noqa: E402

JUMP = {0x11: 1, 0x13: 2, 0x14: 3, 0x15: 4, 0x16: 8, 0x17: 12,
        0x18: 1, 0x19: 2, 0x1a: 3, 0x1b: 4, 0x1c: 8, 0x1d: 12}
# fixed argument bytes from the EXE's length function 0x414230 (value - 2), for ops not listed above
_FIX = {}
for _ops, _n in (((0x24, 0x25, 0x26, 0x27, 0x28, 0x29, 0x2a, 0x2b, 0x2c, 0x2d, 0x2e, 0x2f, 0x30,
                   0x31, 0x32, 0x33, 0x34, 0x37, 0x1a1, 0x1c2, 0x1c4, 0x1c6, 0x1c7, 0x1ca, 0x1d0,
                   0x1d1, 0x1d3, 0x1d5, 0x1d6, 0x1de, 0x4d1, 0x4d2, 0x4d3, 0x4d6, 0x4d7, 0x4d8,
                   0x4d9, 0x4db, 0x4dc, 0x4dd, 0x4de, 0x4e0, 0x4e3, 0x4e5, 0x4e6, 0x508, 0x509,
                   0x519, 0x51c, 0x51e, 0x521, 0x522, 0x523, 0x524, 0x526, 0x527, 0x528, 0x529,
                   0x52a, 0x52b, 0x530, 0x531), 4),
                 ((0x1cc, 0x1df, 0x4d5, 0x4e7, 0x4e8, 0x507, 0x51b, 0x51f, 0x532, 0x533, 0x534,
                   0x535, 0x536, 0x537, 0x538, 0x539, 0x53b) + tuple(range(0x53f, 0x550)), 8),
                 ((0x19f, 0x4d4, 0x51a, 0x52c, 0x52d, 0x52e, 0x52f, 0x53a, 0x53c, 0x53d, 0x53e), 12),
                 ((0x4e4,), 16)):
    for _o in _ops:
        _FIX[_o] = _n


def argkind(op):
    """-> ('jump', n) / ('key', None) / ('fixed', nbytes)."""
    if op in JUMP:
        return 'jump', JUMP[op]
    if 0x3e <= op <= 0x190:
        return 'key', None
    if 0x1a2 <= op <= 0x1b1:
        return 'fixed', 12
    if 0x4e9 <= op <= 0x4f7 or 0x50a <= op <= 0x518:
        return 'fixed', 8
    if 0x1b2 <= op <= 0x1c1 or op in (0x1d7, 0x1d8):
        return 'fixed', 4
    if (0x191 <= op <= 0x19e or 0x1d9 <= op <= 0x1dd or 0x1e2 <= op <= 0x1f4
            or 0x1f5 <= op <= 0x4d0 or 0x554 <= op <= 0x5f4):
        return 'fixed', 0
    return 'fixed', _FIX.get(op, 0)


class Bad(Exception):
    pass


def inline(op):
    """Codes that print a name / value / form of address inside a sentence (they belong to the text
    around them: tools/tl.py segments)."""
    return (0x3e <= op <= 0x190 or 0x191 <= op <= 0x19e or 0x1d7 <= op <= 0x1dd
            or 0x554 <= op <= 0x5f4) and op != 0x1de


Tok = collections.namedtuple('Tok', 'off kind raw')     # kind: 'S' text, 'R' @R, int op


def tokenize(code, start=0, end=None):
    end = len(code) if end is None else end
    out, p = [], start
    while p < end:
        if code[p] != 0x24:
            if code[p:p + 2] == b'@R':
                out.append(Tok(p, 'R', b'@R'))
                p += 2
                continue
            e = code.find(b'\0', p, end)
            if e < 0:
                raise Bad('unterminated string at %x' % p)
            out.append(Tok(p, 'S', code[p:e + 1]))
            p = e + 1
            continue
        op = code[p + 1] | code[p + 2] << 8
        k, n = argkind(op)
        if k == 'jump':
            L = 3 + 4 * n
        elif k == 'key':
            e = code.find(b'\0', p + 3, end)
            if e < 0:
                raise Bad('unterminated key at %x' % p)
            L = e + 1 - p
        else:
            L = 3 + n
        out.append(Tok(p, op, code[p:p + L]))
        p += L
    if p != end:
        raise Bad('token runs past the end (%x > %x)' % (p, end))
    return out


def targets(tok):
    if isinstance(tok.kind, int) and tok.kind in JUMP:
        return list(struct.unpack_from('<%dI' % JUMP[tok.kind], tok.raw, 3))
    return []


class Block:
    def __init__(self, idx, raw):
        self.idx, self.raw = idx, raw
        if len(raw) < 8:
            self.head, self.tab, self.code, self.toks, self.jumped = raw, None, b'', [], set()
            return
        self.head = raw[:4]
        n = struct.unpack_from('<I', raw, 4)[0]
        self.tab = list(struct.unpack_from('<%dI' % ((n - 4) // 4), raw, 8))
        self.code = raw[4 + n:]
        self.toks = tokenize(self.code)
        starts = {t.off for t in self.toks} | {len(self.code)}     # empty messages at the end
        for m, o in enumerate(self.tab):
            if o not in starts:
                raise Bad('block %d message %d: offset %x not a token start' % (idx, m, o))
        self.jumped = set()
        for t in self.toks:
            for x in targets(t):
                if x not in starts:
                    raise Bad('block %d: jump at %x to %x not a token start' % (idx, t.off, x))
                self.jumped.add(x)

    def ranges(self):
        """-> [(name, start, end)]: 'pre' (code before message 0, if any), then 0..n-1."""
        if self.tab is None:
            return []
        out = []
        if self.tab and self.tab[0]:
            out.append(('pre', 0, self.tab[0]))
        ends = self.tab[1:] + [len(self.code)]
        out += [(m, a, e) for m, (a, e) in enumerate(zip(self.tab, ends))]
        return out

    def items(self, a, e):
        """Tokens of code range a..e with a zero-length label Tok(off, 'L', b'') in front of every
        text/@R token that a jump targets (except at a): the notation's {@}."""
        out = []
        for t in self.toks:
            if a <= t.off < e:
                if t.off in self.jumped and t.off != a and isinstance(t.kind, str):
                    out.append(Tok(t.off, 'L', b''))
                out.append(t)
        return out

    def message(self, m):
        for name, a, e in self.ranges():
            if name == m:
                return self.items(a, e)
        raise KeyError(m)

    def parts(self, a, e):
        """Code range a..e -> [('code', Tok) | ('seg', [Tok...])]: a segment = a maximal run of
        text, @R and inline codes (inline()), also cut in front of every jump target. Segments
        are what tools/tl.py translates (key: message, index among the parts that are segments)."""
        out = []
        for t in self.toks:
            if not a <= t.off < e:
                continue
            if isinstance(t.kind, str) or inline(t.kind):
                if out and out[-1][0] == 'seg' and t.off not in self.jumped:
                    out[-1][1].append(t)
                else:
                    out.append(('seg', [t]))
            else:
                out.append(('code', t))
        return out

    def segments(self):
        """-> {(message, k): [Tok...]} every segment of the block, in order."""
        out = {}
        for name, a, e in self.ranges():
            k = 0
            for kind, x in self.parts(a, e):
                if kind == 'seg':
                    out[name, k] = x
                    k += 1
        return out

    def rebuild(self, segs=None):
        """segs: {(message, k): [Tok...]} new tokens of segments (text, @R, inline codes: free) ->
        new block bytes; jump targets and message offsets follow their code / segment start."""
        if self.tab is None:
            return self.raw
        segs = segs or {}
        out_toks, newpos, pos = [], {}, 0
        for name, a, e in self.ranges():
            newpos.setdefault(a, pos)
            k = 0
            for kind, x in self.parts(a, e):
                if kind == 'code':
                    x = [x]
                    new = x
                else:
                    new = segs.get((name, k), x)
                    k += 1
                    if any(not (isinstance(t.kind, str) or inline(t.kind)) or t.kind == 'L'
                           for t in new):
                        raise Bad('block %d message %s: structure code in a segment' % (self.idx, name))
                newpos.setdefault(x[0].off, pos)
                for t in new:
                    out_toks.append(t)
                    pos += len(t.raw)
        newpos[len(self.code)] = pos
        code = bytearray()
        for t in out_toks:
            raw = t.raw
            if isinstance(t.kind, int) and t.kind in JUMP:
                for x in targets(t):
                    if x not in newpos:
                        raise Bad('block %d: jump target %x lost' % (self.idx, x))
                raw = raw[:3] + struct.pack('<%dI' % JUMP[t.kind], *(newpos[x] for x in targets(t)))
            code += raw
        if any(o not in newpos for o in self.tab):
            raise Bad('block %d: message offset lost' % self.idx)
        tab = [newpos[o] for o in self.tab]
        n = 4 + 4 * len(tab)
        return self.head + struct.pack('<I%dI' % len(tab), n, *tab) + bytes(code)

    def build(self, repl=None):
        """repl: {message: [Tok...]} new items (offsets ignored; jump operands = old targets) ->
        new block bytes. The codes and labels of a replaced message must stay the same, in order;
        old jump targets and message offsets map to the new position of the same code/label."""
        if self.tab is None:
            return self.raw
        repl = repl or {}
        out_toks, newpos = [], {}
        pos = 0
        for name, a, e in self.ranges():
            old = self.items(a, e)
            new = repl.get(name)
            if new is None:
                for t in old:
                    newpos.setdefault(t.off, pos)
                    out_toks.append(t)
                    pos += len(t.raw)
                continue
            newpos[a] = pos
            oa = [t for t in old if t.kind != 'S' and t.kind != 'R']
            na = [t for t in new if t.kind != 'S' and t.kind != 'R']
            if [(t.kind, t.raw) for t in oa] != [(t.kind, t.raw) for t in na]:
                raise Bad('block %d message %s: codes/labels changed' % (self.idx, name))
            k = 0
            for t in new:
                if t.kind != 'S' and t.kind != 'R':
                    newpos.setdefault(oa[k].off, pos)
                    k += 1
                out_toks.append(t)
                pos += len(t.raw)
        end = pos
        newpos[len(self.code)] = end
        code = bytearray()
        for t in out_toks:
            raw = t.raw
            if isinstance(t.kind, int) and t.kind in JUMP:
                for x in targets(t):
                    if x not in newpos:
                        raise Bad('block %d: jump target %x lost' % (self.idx, x))
                raw = raw[:3] + struct.pack('<%dI' % JUMP[t.kind], *(newpos[x] for x in targets(t)))
            code += raw
        if any(o not in newpos for o in self.tab):
            raise Bad('block %d: message offset lost' % self.idx)
        tab = [newpos[o] for o in self.tab]
        n = 4 + 4 * len(tab)
        return self.head + struct.pack('<I%dI' % len(tab), n, *tab) + bytes(code)


class MsgFile:
    def __init__(self, data):
        if data[:4] != b'KOEI':
            raise Bad('not a KOEI container')
        self.H = struct.unpack_from('<I', data, 8)[0]
        self.base = self.H + 8
        cnt = (self.H - 0x10) // 4
        self.entries = list(struct.unpack_from('<%dI' % cnt, data, 0x10))
        if struct.unpack_from('<I', data, self.H)[0] != 0xffffffff:
            raise Bad('table terminator missing')
        self.pre = data[:0x10]
        self.gap = data[self.H:self.base]
        offs = sorted(set(self.entries[1:]))
        if offs[0] != 0:
            raise Bad('first block not at the base')
        first = {}
        for i, o in enumerate(self.entries):
            if i:
                first.setdefault(o, i)
        self.order = [first[o] for o in offs]           # block id = first entry naming it
        self.blocks = {}
        for k, o in enumerate(offs):
            e = offs[k + 1] if k + 1 < len(offs) else len(data) - self.base
            self.blocks[first[o]] = Block(first[o], data[self.base + o:self.base + e])

    def build(self, repl=None, segs=None):
        """repl: {block: {message: [Tok...]}} or segs: {block: {(message, k): [Tok...]}} (see
        Block.rebuild) -> file bytes."""
        repl = repl or {}
        entries = list(self.entries)
        body = bytearray()
        new = {}
        for k, i in enumerate(self.order):
            new[self.entries[i]] = len(body)
            blk = (self.blocks[i].rebuild(segs.get(i)) if segs is not None
                   else self.blocks[i].build(repl.get(i)))
            # the game's load slots (see tools/exepatch.py: enlarged at run time by our DLL)
            limit = exepatch.FIRST_SIZE if k == 0 else exepatch.CUR_SIZE
            if len(blk) >= limit:
                raise Bad('block %d: %d bytes, the game loads at most %d' % (i, len(blk), limit - 1))
            body += blk
        entries[1:] = [new[o] for o in self.entries[1:]]
        table = struct.pack('<%dI' % len(entries), *entries)
        return self.pre + table + self.gap + bytes(body)


def load(path=None):
    with open(path or paths.orig('M_MSG.S8'), 'rb') as f:
        return MsgFile(f.read())


def notation(toks):
    out = []
    for t in toks:
        if t.kind == 'S':
            out.append(t.raw[:-1].decode('cp950', 'replace'))
        elif t.kind == 'R':
            out.append('{R}')
        elif t.kind == 'L':
            out.append('{@}')
        else:
            k, _ = argkind(t.kind)
            if k == 'jump':
                out.append('{%04x>%s}' % (t.kind, ','.join('%x' % x for x in targets(t))))
            elif k == 'key':
                out.append('{%04x:"%s"}' % (t.kind, t.raw[3:-1].decode('ascii')))
            elif len(t.raw) > 3:
                out.append('{%04x:%s}' % (t.kind, t.raw[3:].hex()))
            else:
                out.append('{%04x}' % t.kind)
    return ''.join(out)


ITEM = re.compile(r'\{R\}|\{@\}|\{([0-9a-f]{4})(?:>([0-9a-f,]+)|:"([A-Za-z0-9_]*)"|:([0-9a-f]*))?\}')


def parse_notation(s, encoding='cp950'):
    """Notation -> [Tok]: text between codes becomes one string each."""
    out, p = [], 0

    def text(t):
        if t:
            b = t.encode(encoding)
            if b'\0' in b or b.startswith(b'$') or b.startswith(b'@R'):
                raise Bad('bad text %r' % t)
            out.append(Tok(0, 'S', b + b'\0'))

    for m in ITEM.finditer(s):
        text(s[p:m.start()])
        p = m.end()
        if m.group(0) == '{R}':
            out.append(Tok(0, 'R', b'@R'))
            continue
        if m.group(0) == '{@}':
            out.append(Tok(0, 'L', b''))
            continue
        op = int(m.group(1), 16)
        head = b'$' + struct.pack('<H', op)
        if m.group(2) is not None:
            xs = [int(x, 16) for x in m.group(2).split(',')]
            out.append(Tok(0, op, head + struct.pack('<%dI' % len(xs), *xs)))
        elif m.group(3) is not None:
            out.append(Tok(0, op, head + m.group(3).encode() + b'\0'))
        else:
            out.append(Tok(0, op, head + bytes.fromhex(m.group(4) or '')))
    text(s[p:])
    if '{' in s[p:] or '}' in s[p:]:
        raise Bad('stray brace in %r' % s)
    return out


def cmd_check():
    path = paths.orig('M_MSG.S8')
    data = open(path, 'rb').read()
    f = MsgFile(data)
    nmsg = sum(len(b.tab or []) for b in f.blocks.values())
    njump = sum(len(targets(t)) for b in f.blocks.values() for t in b.toks)
    print('%d blocks, %d messages, %d jump targets: parse ok' % (len(f.blocks), nmsg, njump))
    if f.build() != data:
        raise SystemExit('identity rebuild differs')
    print('identity rebuild: byte-identical')
    # notation round trip of every message, then a resized rebuild (every string gets 'XYZ')
    repl, rt = {}, 0
    for i, b in f.blocks.items():
        for name, a, e in b.ranges():
            old = b.items(a, e)
            back = parse_notation(notation(old))
            if [t.raw for t in back] != [t.raw for t in _merge(old)]:
                raise SystemExit('notation round trip differs: block %d message %s' % (i, name))
            rt += 1
            repl.setdefault(i, {})[name] = [Tok(0, 'S', t.raw[:-1] + b' English XYZ\0')
                                            if t.kind == 'S' else t for t in back]
    print('notation round trip: %d messages ok' % rt)
    new = f.build(repl)
    g = MsgFile(new)
    for i, b in f.blocks.items():
        if signature(b) != signature(g.blocks[i]):
            raise SystemExit('resized: structure differs in block %d' % i)
    print('resized rebuild (text runs merged, every string longer): %d -> %d bytes, reparsed, '
          'codes, jumps and message offsets the same' % (len(data), len(new)))


def signature(b):
    """Block structure without text: codes in order, jump targets and message offsets as anchor
    indices (anchors = code tokens, jump targets, message starts, the end)."""
    kind = {t.off: ('code' if isinstance(t.kind, int) else 'text') for t in b.toks}
    kind[len(b.code)] = 'end'
    anchors = sorted({t.off for t in b.toks if isinstance(t.kind, int)} | b.jumped |
                     set(b.tab or []) | {len(b.code)})
    idx = {o: k for k, o in enumerate(anchors)}
    codes = [(t.raw[:3] if t.kind in JUMP else t.raw, [idx[x] for x in targets(t)])
             for t in b.toks if isinstance(t.kind, int)]
    return [kind[o] for o in anchors], codes, [idx[o] for o in (b.tab or [])]

def _merge(toks):
    """Adjacent text tokens as parse_notation produces them (one string per text run)."""
    out = []
    for t in toks:
        if t.kind == 'S' and out and out[-1].kind == 'S':
            out[-1] = Tok(out[-1].off, 'S', out[-1].raw[:-1] + t.raw)
        else:
            out.append(t)
    return out


def cmd_show(b, m0=None, m1=None):
    f = load()
    blk = f.blocks[b]
    for name, a, e in blk.ranges():
        if m0 is not None and name != 'pre' and not (m0 <= name <= (m1 if m1 is not None else m0)):
            continue
        if m0 is not None and name == 'pre':
            continue
        print('@%d.%s  [%x]' % (b, name, a))
        print(notation(blk.items(a, e)))
        print()


def cmd_stats():
    f = load()
    nmsg = strings = chars = 0
    uniq = set()
    for b in f.blocks.values():
        nmsg += len(b.tab or [])
        for t in b.toks:
            if t.kind == 'S':
                strings += 1
                chars += len(t.raw[:-1].decode('cp950', 'replace'))
                uniq.add(t.raw)
    print('%d blocks, %d messages, %d strings (%d unique), %d characters' %
          (len(f.blocks), nmsg, strings, len(uniq), chars))


def cmd_export(out=None):
    out = out or os.path.join(paths.SCRIPT, 'msg.txt')
    os.makedirs(os.path.dirname(out), exist_ok=True)
    f = load()
    n = 0
    with open(out, 'w', encoding='utf-8') as w:
        for i in f.order:
            b = f.blocks[i]
            for name, a, e in b.ranges():
                items = b.items(a, e)
                if any(t.kind == 'S' for t in items):
                    w.write('@%d.%s\n%s\n\n' % (i, name, notation(items)))
                    n += 1
    print('%d messages -> %s' % (n, out))


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['check']:
        cmd_check()
    elif a[:1] == ['show'] and len(a) >= 2:
        cmd_show(*[int(x) for x in a[1:4]])
    elif a[:1] == ['stats']:
        cmd_stats()
    elif a[:1] == ['export']:
        cmd_export(*a[1:2])
    else:
        print(__doc__)
