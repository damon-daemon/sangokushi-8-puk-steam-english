"""English for Steam's launcher window (San8WPK_Launcher.exe, Koei's 35th-anniversary launcher: MFC, static).

The launcher is a second program that our koeicda.dll never sees. MFC looks for a language resource DLL
next to the program at start (CWinApp::LoadAppLangResourceDLL: "<exe name><LANG>.dll" for the user / system
UI language, then "<exe name>LOC.dll") and, when one loads, takes every resource from it. So the English
launcher is a resource-only **San8WPK_LauncherLOC.dll** in the game folder; the EXE is not touched.

That DLL = a new PE header + the launcher's whole .rsrc section at its old RVA (so nothing inside needs
re-basing) with the button bitmaps redrawn (same size, in place) and the texts (string tables, menu,
dialogs) replaced (new data appended, the directory's data entries repointed). It holds Koei's resources,
so it is never shipped: SAN8EN.PAK carries it as a diff against the launcher EXE, and our game DLL writes it
on the first start of the game (the launcher is English from the second start on).

usage: launcher.py build LAUNCHER.EXE OUT.dll | sheet LAUNCHER.EXE OUT.png"""
import os, struct, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pefile  # noqa: E402

FILE_ALIGN = 0x200
SECT_ALIGN = 0x1000


def _align(n, a):
    return (n + a - 1) // a * a


class Res:
    """The launcher's resource section, editable."""

    def __init__(self, exe):
        pe = pefile.PE(data=exe)
        s = next(s for s in pe.sections if s.Name.startswith(b'.rsrc'))
        self.va = s.VirtualAddress
        self.data = bytearray(exe[s.PointerToRawData:s.PointerToRawData + s.SizeOfRawData])
        self.ent = {}                           # (type, name, lang) -> offset of the data entry in the section
        for t in pe.DIRECTORY_ENTRY_RESOURCE.entries:
            tn = str(t.name) if t.name else pefile.RESOURCE_TYPE.get(t.id, str(t.id))
            for e in t.directory.entries:
                en = str(e.name) if e.name else e.id
                for lg in e.directory.entries:
                    self.ent[tn, en] = lg.data.struct.get_file_offset() - s.PointerToRawData

    def span(self, typ, name):
        rva, size = struct.unpack_from('<II', self.data, self.ent[typ, name])
        return rva - self.va, size

    def get(self, typ, name):
        o, n = self.span(typ, name)
        return bytes(self.data[o:o + n])

    def put(self, typ, name, new):
        o, n = self.span(typ, name)
        if len(new) <= n:                       # in place (bitmaps: always the same size)
            self.data[o:o + len(new)] = new
            struct.pack_into('<I', self.data, self.ent[typ, name] + 4, len(new))
            return
        while len(self.data) % 4:
            self.data.append(0)
        struct.pack_into('<II', self.data, self.ent[typ, name], self.va + len(self.data), len(new))
        self.data += new

    def dll(self):
        """A resource-only DLL: a reserved section up to the old RVA, then .rsrc."""
        raw = bytes(self.data) + bytes(_align(len(self.data), FILE_ALIGN) - len(self.data))
        hdr = 0x400
        img = self.va + _align(len(raw), SECT_ALIGN)
        dos = bytearray(0x40); dos[:2] = b'MZ'; struct.pack_into('<I', dos, 0x3c, 0x40)
        coff = struct.pack('<4sHHIIIHH', b'PE\0\0', 0x14c, 2, 0, 0, 0, 0xe0, 0x2102)   # EXECUTABLE | 32BIT | DLL
        opt = struct.pack('<HBBIIIIIIIIIHHHHHHIIIIHHIIIIII', 0x10b, 9, 0, 0, len(raw), self.va - SECT_ALIGN, 0, 0,
                          0, 0x10000000, SECT_ALIGN, FILE_ALIGN, 5, 0, 0, 0, 5, 0, 0, img, hdr, 0, 2, 0x0540,
                          0x100000, 0x1000, 0x100000, 0x1000, 0, 16)
        dirs = bytearray(16 * 8); struct.pack_into('<II', dirs, 2 * 8, self.va, len(self.data))
        sec = struct.pack('<8sIIIIIIHHI', b'.pad', self.va - SECT_ALIGN, SECT_ALIGN, 0, 0, 0, 0, 0, 0, 0x40000080)
        sec += struct.pack('<8sIIIIIIHHI', b'.rsrc', len(self.data), self.va, len(raw), hdr, 0, 0, 0, 0, 0x40000040)
        h = bytes(dos) + coff + opt + bytes(dirs) + sec
        return h + bytes(hdr - len(h)) + raw


# ---- button bitmaps -------------------------------------------------------------------------------------
FONT = '/usr/share/fonts/noto/NotoSerif-%sBold.ttf'
WIDTHS = ('', 'SemiCondensed', 'Condensed', 'ExtraCondensed')


def redraw(dib, text):
    """A button plate (24-bit DIB: frame, a plate that is one colour per row, dark lettering with a faint
    light glow) with its lettering replaced: the old text's columns get the row's plate colour, the
    English goes where the old text was centred, in the old text's colour."""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont, ImageFilter
    hs, w, h, planes, bpp = struct.unpack_from('<IiiHH', dib)
    assert bpp == 24 and h > 0
    stride = _align(w * 3, 4)
    a = np.frombuffer(dib, np.uint8, stride * h, hs).reshape(h, stride)[::-1, :w * 3].reshape(h, w, 3)[:, :, ::-1]
    a = a.astype(np.int32)                                   # top-down RGB
    plate = a[:, 12:13, :]                                    # the plate's colour in each row
    lum = a.sum(2)
    m = lum < lum[:, 12:13] * 0.72                            # lettering: clearly darker than the plate
    m[:3] = m[-5:] = False; m[:, :14] = m[:, -14:] = False
    ys, xs = np.nonzero(m)
    x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
    ink = a[m][lum[m].argmin()]                               # darkest text pixel
    near = np.zeros_like(m); near[y0 + 2:y1 - 1, x0 - 3:x1 + 4] = True     # (not the frame rows)
    g = lum - lum[:, 12:13]
    glow = a[near][g[near].argmax()] if g[near].max() > 12 else None
    e0, e1 = x0 - 8, x1 + 8                                  # erase: each row runs evenly from edge to edge
    t = np.linspace(0, 1, e1 - e0 + 1)[None, :, None]
    a[:, e0:e1 + 1, :] = a[:, e0:e0 + 1, :] * (1 - t) + a[:, e1:e1 + 1, :] * t
    cap = h * 0.42                                           # capital height by the plate (11 px on the small buttons)
    for wd in WIDTHS:
        f = ImageFont.truetype(FONT % wd, 10)
        size = max(8, round(10 * cap / (f.getbbox('H')[3] - f.getbbox('H')[1])))
        f = ImageFont.truetype(FONT % wd, size)
        l, t, r, b = f.getbbox(text)
        if r - l <= w - 36:
            break
    ht, hb = f.getbbox('H')[1], f.getbbox('H')[3]
    im = Image.new('L', (w, h), 0)
    ImageDraw.Draw(im).text(((x0 + x1 + 1 - (l + r)) // 2, (y0 + y1 + 2 - (ht + hb)) // 2), text, 255, font=f)   # whole px: crisp stems
    al = np.asarray(im, np.float32)[:, :, None] / 255
    a = a.astype(np.float32)
    if glow is not None:
        g = np.asarray(im.filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.GaussianBlur(1.2)), np.float32)[:, :, None] / 255
        a = a * (1 - 0.55 * g) + glow * 0.55 * g
    a = np.clip(np.rint(a * (1 - al) + ink * al), 0, 255).astype(np.uint8)
    out = np.zeros((h, stride), np.uint8)
    out[:, :w * 3] = a[::-1, :, ::-1].reshape(h, w * 3)
    return dib[:hs] + out.tobytes() + dib[hs + stride * h:]


# ---- texts ----------------------------------------------------------------------------------------------
def strings(block, tl, base):
    """RT_STRING block (16 x u16 length + UTF-16) with the ids found in tl replaced."""
    out, o = b'', 0
    for i in range(16):
        n = struct.unpack_from('<H', block, o)[0]
        s = block[o + 2:o + 2 + 2 * n]; o += 2 + 2 * n
        if n and 'STR.%d' % (base + i) in tl:
            s = tl['STR.%d' % (base + i)].replace('\\n', '\n').encode('utf-16le')
        out += struct.pack('<H', len(s) // 2) + s
    return out


def menu(data, tl, key):
    """RT_MENU (old MENUITEMTEMPLATE format) with item n's text replaced by tl[key.n]."""
    out, o, n = bytearray(data[:4]), 4, 0
    while o < len(data):
        flags = struct.unpack_from('<H', data, o)[0]
        k = 2 if flags & 0x10 else 4                         # MF_POPUP: no id word
        e = o + k
        while data[e:e + 2] != b'\0\0':
            e += 2
        t = tl.get('%s.%d' % (key, n))
        out += data[o:o + k] + (t.encode('utf-16le') if t else data[o + k:e]) + b'\0\0'
        o, n = e + 2, n + 1
    return bytes(out)


def load_tl(path):
    tl = {}
    for line in open(path, encoding='utf-8'):
        if line.strip() and not line.startswith('#'):
            k, v = line.rstrip('\n').split('\t', 1)
            tl[k] = v
    return tl


def build(exe, tl):
    r = Res(exe)
    names = sorted(k[1] for k in r.ent if k[0] == 'RT_BITMAP' and isinstance(k[1], str))
    stems = sorted({k for k in tl if k.startswith('BTN.')}, key=len, reverse=True)
    for nm in names:                                          # GAMEU / GAMEF / GAMED / GAMEX: one text, four states
        st = next((k for k in stems if nm[:-1] == k[4:]), None)
        if st is None:
            sys.exit('launcher: no text for button bitmap %s (tl/launcher.tsv BTN.%s)' % (nm, nm[:-1]))
        if tl[st] != '-':
            r.put('RT_BITMAP', nm, redraw(r.get('RT_BITMAP', nm), tl[st]))
    for (typ, nm) in sorted(r.ent, key=str):
        if typ == 'RT_STRING':
            new = strings(r.get(typ, nm), tl, (nm - 1) * 16)
            if new != r.get(typ, nm):
                r.put(typ, nm, new)
        elif typ == 'RT_MENU':
            new = menu(r.get(typ, nm), tl, 'MENU.%d' % nm)
            if new != r.get(typ, nm):
                r.put(typ, nm, new)
    return r.dll()


def sheet(exe, tl, out):
    """Before / after picture of every button bitmap."""
    from PIL import Image
    r = Res(exe)
    d = build(exe, tl)
    pe = pefile.PE(data=d)
    after = {}
    for t in pe.DIRECTORY_ENTRY_RESOURCE.entries:
        if t.id == 2:
            for e in t.directory.entries:
                de = e.directory.entries[0].data.struct
                after[str(e.name) if e.name else e.id] = pe.get_data(de.OffsetToData, de.Size)

    def img(dib):
        hs, w, h, _, bpp = struct.unpack_from('<IiiHH', dib)
        return Image.frombuffer('RGB', (w, h), dib[hs:], 'raw', 'BGR', _align(w * 3, 4), -1)
    names = sorted(k[1] for k in r.ent if k[0] == 'RT_BITMAP' and isinstance(k[1], str))
    o = Image.new('RGB', (460, 50 * len(names)), (255, 0, 255))
    for i, nm in enumerate(names):
        o.paste(img(r.get('RT_BITMAP', nm)), (4, 50 * i + 2)); o.paste(img(after[nm]), (232, 50 * i + 2))
    o.save(out)


def main():
    a = sys.argv[1:]
    tlp = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tl', 'launcher.tsv')
    if a[:1] == ['build'] and len(a) == 3:
        open(a[2], 'wb').write(build(open(a[1], 'rb').read(), load_tl(tlp)))
    elif a[:1] == ['sheet'] and len(a) == 3:
        sheet(open(a[1], 'rb').read(), load_tl(tlp), a[2])
    else:
        print(__doc__)


if __name__ == '__main__':
    main()
