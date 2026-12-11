"""Texts in San8WPK.exe's resources: dialog templates (RT_DIALOG), the menu (RT_MENU) and the string
table (RT_STRING). The EXE stays untouched: the build writes build/dialogs.h, and our koeicda.dll
(hook/dialogs.c, LoadResource / SizeofResource hooks) hands the game an English copy of a resource,
made at run time from the original bytes by a list of "copy this range / insert these bytes" steps
(so no Koei bytes are stored in the DLL; a resource whose FNV check fails is left alone).

Keys:  D<dialog id>.T        dialog caption
       D<dialog id>.<n>      text of control n (0-based position in the template)
       M<menu id>.<n>        menu item n (in file order, popups included)
       S<string id>          string table entry
tl/dialogs.txt: "key<TAB>English" lines ('#' comments); a key that is missing, or whose English is
"-", keeps the original text. Option after a second TAB, dialogs only:  x=.. y=.. w=.. h=..  set the
control's position / size (dialog units), dx=.. dy=.. dw=.. dh=.. change them.

usage: dlg.py export     script/dialogs.txt (key, class, id, x y w h, Chinese, English: git-ignored)
       dlg.py check      report keys of tl/dialogs.txt that match nothing
       dlg.py build      build/dialogs.h"""
import os, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import paths  # noqa: E402
import pefile  # noqa: E402

TL = os.path.join(paths.TL, 'dialogs.txt')
OUT = os.path.join(paths.BUILD, 'dialogs.h')
LANG = 0x404
RT_MENU, RT_DIALOG, RT_STRING = 4, 5, 6
CLASSES = {0x80: 'Button', 0x81: 'Edit', 0x82: 'Static', 0x83: 'ListBox', 0x84: 'ScrollBar', 0x85: 'ComboBox'}


def fnv(b):
    h = 0x811c9dc5
    for c in b:
        h = ((h ^ c) * 16777619) & 0xffffffff
    return h


def resources(types=(RT_DIALOG, RT_MENU, RT_STRING)):
    """-> [(type, id, rva, bytes)] of the Chinese (0x404) resources"""
    pe = pefile.PE(paths.exe(), fast_load=True)
    pe.parse_data_directories([pefile.DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_RESOURCE']])
    out = []
    for t in pe.DIRECTORY_ENTRY_RESOURCE.entries:
        if t.id not in types:
            continue
        for e in t.directory.entries:
            for l in e.directory.entries:
                if l.id == LANG:
                    d = l.data.struct
                    out.append((t.id, e.id, d.OffsetToData, pe.get_data(d.OffsetToData, d.Size)))
    return out


class Out:
    """The rebuilt resource as steps: ('c', off, len) copy from the original, ('l', bytes) literal."""

    def __init__(self, src):
        self.src, self.steps, self.n = src, [], 0

    def copy(self, a, b):
        if b <= a:
            return
        if self.steps and self.steps[-1][0] == 'c' and self.steps[-1][1] + self.steps[-1][2] == a:
            self.steps[-1] = ('c', self.steps[-1][1], self.steps[-1][2] + b - a)
        else:
            self.steps.append(('c', a, b - a))
        self.n += b - a

    def lit(self, b):
        if not b:
            return
        if self.steps and self.steps[-1][0] == 'l':
            self.steps[-1] = ('l', self.steps[-1][1] + b)
        else:
            self.steps.append(('l', b))
        self.n += len(b)

    def align(self, k):
        self.lit(b'\0' * (-self.n % k))

    def data(self):
        return b''.join(self.src[s[1]:s[1] + s[2]] if s[0] == 'c' else s[1] for s in self.steps)

    def changed(self):
        return self.data() != self.src


def wstr(s):
    return s.encode('utf-16-le') + b'\0\0'


class Rd:
    def __init__(self, b):
        self.b, self.p = b, 0

    def u16(self):
        v = struct.unpack_from('<H', self.b, self.p)[0]
        self.p += 2
        return v

    def u32(self):
        v = struct.unpack_from('<I', self.b, self.p)[0]
        self.p += 4
        return v

    def align(self, k=4):
        self.p += -self.p % k

    def sz(self):
        """string -> (start, end, text)"""
        a = self.p
        while self.b[self.p:self.p + 2] != b'\0\0':
            self.p += 2
        self.p += 2
        return a, self.p, self.b[a:self.p - 2].decode('utf-16-le')

    def sz_or_ord(self):
        """-> (start, end, text | int | None)"""
        a = self.p
        v = struct.unpack_from('<H', self.b, self.p)[0]
        if v == 0xffff:
            self.p += 4
            return a, self.p, struct.unpack_from('<H', self.b, a + 2)[0]
        if v == 0:
            self.p += 2
            return a, self.p, None
        return self.sz()


def dialog(b, tl=None, opts=None):
    """Parse a DLGTEMPLATE / DLGTEMPLATEEX. -> (items, Out): items = [(n | 'T', class, id, (x, y, w, h),
    text)]; Out = the template with the texts of tl {n: English} and the geometry of opts {n: {..}}."""
    tl, opts = tl or {}, opts or {}
    r, o, items = Rd(b), Out(b), []
    ex = b[:4] == b'\x01\x00\xff\xff'
    if ex:
        r.p = 12
        style = r.u32()
        n = r.u16()
    else:
        style = r.u32()
        r.p = 8
        n = r.u16()
    geo = struct.unpack_from('<4h', b, r.p)
    r.p += 8
    r.sz_or_ord()                                   # menu
    r.sz_or_ord()                                   # window class
    o.copy(0, r.p)
    a, e, title = r.sz()
    items.append(('T', 'Dialog', 0, geo, title))
    if 'T' in tl:
        o.lit(wstr(tl['T']))
    else:
        o.copy(a, e)
    a = r.p
    if style & 0x40:                                # DS_SETFONT
        r.p += 6 if ex else 2
        r.sz()
    o.copy(a, r.p)
    for k in range(n):
        r.align()
        o.align(4)
        a = r.p
        if ex:
            r.p += 12
            g = r.p
            geo = struct.unpack_from('<4h', b, g)
            r.p += 8
            cid = r.u32()
        else:
            r.p += 8
            g = r.p
            geo = struct.unpack_from('<4h', b, g)
            r.p += 8
            cid = r.u16()
        if k in opts:
            q = dict(zip('xywh', geo))
            for key, v in opts[k].items():
                if key[0] == 'd':
                    q[key[1]] += v
                else:
                    q[key] = v
            o.copy(a, g)
            o.lit(struct.pack('<4h', q['x'], q['y'], q['w'], q['h']))
            o.copy(g + 8, r.p)
        else:
            o.copy(a, r.p)
        a = r.p
        cls = r.sz_or_ord()[2]
        o.copy(a, r.p)
        a, e, text = r.sz_or_ord()
        if k in tl and isinstance(text, str):
            o.lit(wstr(tl[k]))
        else:
            o.copy(a, e)
        a = r.p
        extra = r.u16()
        r.p += extra
        o.copy(a, r.p)
        items.append((k, CLASSES.get(cls, cls), cid, geo, text))
    return items, o


def menu(b, tl=None):
    """Parse a MENU (old format). -> (items [(n, 'Popup' | 'Item', id, None, text)], Out)"""
    tl = tl or {}
    r, o, items = Rd(b), Out(b), []
    r.p = 4
    o.copy(0, 4)
    k = 0
    while r.p + 2 <= len(b):
        a = r.p
        fl = r.u16()
        cid = 0 if fl & 0x10 else r.u16()
        o.copy(a, r.p)
        a, e, text = r.sz()
        if k in tl and text:
            o.lit(wstr(tl[k]))
        else:
            o.copy(a, e)
        if text:
            items.append((k, 'Popup' if fl & 0x10 else 'Item', cid, None, text))
        k += 1
    return items, o


def strings(rid, b, tl=None):
    """Parse a string table block (16 counted strings). -> (items [(string id, 'String', ..)], Out)"""
    tl = tl or {}
    r, o, items = Rd(b), Out(b), []
    for k in range(16):
        sid = (rid - 1) * 16 + k
        n = r.u16()
        a = r.p - 2
        r.p += 2 * n
        if sid in tl and n:
            s = tl[sid].encode('utf-16-le')
            o.lit(struct.pack('<H', len(s) // 2) + s)
        else:
            o.copy(a, r.p)
        if n:
            items.append((sid, 'String', sid, None, b[a + 2:r.p].decode('utf-16-le')))
    return items, o


def load_tl():
    """-> {key: (English, opts)}"""
    out = {}
    if not os.path.exists(TL):
        return out
    for i, line in enumerate(open(TL, encoding='utf-8'), 1):
        line = line.rstrip('\n')
        if not line.strip() or line.startswith('#'):
            continue
        f = line.split('\t')
        if len(f) < 2:
            sys.exit('%s:%d: no TAB' % (TL, i))
        opts = {}
        for w in (f[2].split() if len(f) > 2 else []):
            k, v = w.split('=')
            if k not in ('x', 'y', 'w', 'h', 'dx', 'dy', 'dw', 'dh'):
                sys.exit('%s:%d: option %s' % (TL, i, w))
            opts[k] = int(v)
        if f[0] in out:
            sys.exit('%s:%d: %s twice' % (TL, i, f[0]))
        out[f[0]] = (f[1].replace('\\n', '\n').replace('\\t', '\t'), opts)
    return out


def walk(tl=None):
    """-> [(type, id, rva, bytes, prefix, items, Out)] with tl applied; marks used keys in tl['_used']"""
    tl = tl or {}
    used = tl.setdefault('_used', set())
    out = []
    for t, rid, rva, b in resources():
        if t == RT_STRING:
            pre, sub, opts = 'S', {}, None
            for k, v in tl.items():
                if k[0] == 'S' and v[0] != '-' and (int(k[1:]) >> 4) + 1 == rid:
                    sub[int(k[1:])] = v[0]
            items, o = strings(rid, b, sub)
        else:
            pre = '%s%d.' % ('D' if t == RT_DIALOG else 'M', rid)
            sub, opts = {}, {}
            for k, v in tl.items():
                if k.startswith(pre):
                    n = k[len(pre):]
                    n = n if n == 'T' else int(n)
                    if v[0] != '-':
                        sub[n] = v[0]
                    if v[1]:
                        opts[n] = v[1]
            items, o = dialog(b, sub, opts) if t == RT_DIALOG else menu(b, sub)
        for it in items:
            used.add('%s%s' % (pre, it[0]))
        out.append((t, rid, rva, b, pre, items, o))
    return out


def esc(s):
    return s.replace('\n', '\\n').replace('\t', '\\t').replace('\r', '\\r')


def export():
    tl = load_tl()
    os.makedirs(paths.SCRIPT, exist_ok=True)
    path = os.path.join(paths.SCRIPT, 'dialogs.txt')
    n = 0
    with open(path, 'w', encoding='utf-8') as f:
        for t, rid, rva, b, pre, items, o in walk(dict(tl)):
            rows = [it for it in items if isinstance(it[4], str) and it[4].strip()]
            if not rows:
                continue
            if t != RT_STRING:
                f.write('# %s%d (%d controls)\n' % (pre[0], rid, len(items) - 1))
            for k, cls, cid, geo, text in rows:
                key = '%s%s' % (pre, k)
                f.write('%s\t%s\t%d\t%s\t%s\t%s\n' % (key, cls, cid, ' '.join(map(str, geo)) if geo else '',
                                                    esc(text), esc(tl.get(key, ('',))[0])))
                n += 1
    print('%s: %d texts' % (path, n))


def check():
    tl = load_tl()
    walk(tl)
    bad = [k for k in tl if k != '_used' and k not in tl['_used']]
    for k in bad:
        print('unknown key', k)
    print('%d keys, %d unknown' % (len(tl) - 1, len(bad)))
    return not bad


def build():
    tl = load_tl()
    res = [x for x in walk(tl) if x[6].changed()]
    bad = [k for k in tl if k != '_used' and k not in tl['_used']]
    if bad:
        sys.exit('tl/dialogs.txt: unknown keys %s' % ' '.join(bad))
    lits, steps, rows = bytearray(), [], []
    for t, rid, rva, b, pre, items, o in res:
        first = len(steps)
        for s in o.steps:
            if s[0] == 'c':
                steps.append((0, s[1], s[2]))
            else:
                steps.append((1, len(lits), len(s[1])))
                lits += s[1]
        rows.append((rva, len(b), fnv(b), o.n, first, len(steps) - first))
    os.makedirs(paths.BUILD, exist_ok=True)
    with open(OUT, 'w') as f:
        f.write('/* generated by tools/dlg.py */\n')
        f.write('static const u8 RLIT[] = {%s};\n' % ','.join(map(str, lits or b'\0')))
        f.write('static const struct rstep RSTEPS[] = {%s};\n' %
                ','.join('{%d,%d,%d}' % s for s in steps or [(0, 0, 0)]))
        f.write('#define NRES %du\n' % len(rows))
        f.write('static const struct res RES[] = {\n%s};\n' %
                ''.join('    {0x%x, %d, 0x%08xu, %d, %d, %d},\n' % r for r in rows or [(0, 0, 0, 0, 0, 0)]))
    print('dialogs.h: %d resources, %d steps, %d literal bytes' % (len(rows), len(steps), len(lits)))


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    if cmd == 'export':
        export()
    elif cmd == 'check':
        sys.exit(0 if check() else 1)
    elif cmd == 'build':
        build()
    else:
        sys.exit(__doc__)
