#!/usr/bin/env python3
"""Image archives of the PC data (G_*.S8) and their palettes (P_MAIN.S8).

Archive = KOEI container (as M_MSG.S8, tools/s8msg.py): u32 table from 0x10 up to H, entry 0 = H-0x18,
entries 1 and 2 both 0 (the first image), so image n (local id) = table entry n + 2; offsets relative to
**H+0xC** (the game's loader 0x425a20: -1 marker at H, data at H+0xC; the last entry = end of data -> an empty
last image). Sessions 3-8 used H+8 by mistake: every image came out rolled by 4 px (s8gfx keeps those specs
working in its LEGACY view). Image data = raw 8 bpp, rows top-down, **no size stored**: width / height come from the EXE
(global id -> width 0x425ea0, height 0x427f40; palette pointer 0x446280 -> P_MAIN palette
(ptr - 0xb6da90) / 0x40c). Global ids: file k covers ids u16 table 0x74157e[k-1] .. [k]
(names 0x741548; G_MAIN appears twice). These EXE functions are pure if-chains: emulated with Unicorn
on dump/SAN8WPK.dec.exe once -> build/imgtab.tsv (cache). A few sizes depend on the screen mode (size
mismatch -> width guessed from the data) and some palettes are chosen at run time (marked dyn: G_STRCMD,
G_PSCMD, G_SENPOU, G_W01MAP, G_W02UNI; no UI lettering there so far) -> auto-picked by smoothness.

P_MAIN.S8: same container, 397 palettes of 256 x (r, g, b, 0); pixel value v = entry v, entry 0 = (0, 255, 0)
= transparent key (the "v + 1" rule of sessions 4-8 was the same 4-byte base error).
The standalone pictures (*BACKB.S8 1024x768, *BACKS.S8 800x600, SELGAME, OG_HAIKE ...) are plain 8-bpp BMPs.

  s8img.py table                      (re)build build/imgtab.tsv from the decrypted EXE
  s8img.py sheet FILE [first last]    contact sheets -> dump/gfx/<NAME>_<first>_pN.png
  s8img.py png FILE ENTRY OUT.png     one image
"""
import os, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import paths  # noqa: E402

DEC = os.path.join(paths.ROOT, 'dump', 'SAN8WPK.dec.exe')
TAB = os.path.join(paths.BUILD, 'imgtab.tsv')
PAL_BASE, PAL_SIZE = 0xb6da90, 0x40c
TRANSPARENT = 0


# ---------------------------------------------------------------- container

class Archive:
    """KOEI image archive: .images[n] = bytes of local image n; build() -> file bytes (same layout,
    images may change size)."""
    def __init__(self, data):
        if data[:4] != b'KOEI':
            raise ValueError('not a KOEI container')
        self.H = H = struct.unpack_from('<I', data, 8)[0]
        base = H + 0xc
        tab = list(struct.unpack_from('<%dI' % ((H - 0x10) // 4), data, 0x10))
        assert struct.unpack_from('<I', data, H)[0] == 0xffffffff
        self.pre, self.gap, self.e0 = data[:0x10], data[H:base], tab[0]
        offs = tab[1:]
        assert offs[0] == offs[1] == 0, 'entries 1 and 2 should both be the first image'
        ends = sorted(set(offs)) + [len(data) - base]
        nxt = {o: ends[i + 1] for i, o in enumerate(ends[:-1])}
        self.images = [data[base + o:base + nxt[o]] for o in offs[1:]]

    def build(self):
        offs, out, o = [], bytearray(), 0
        for im in self.images:
            offs.append(o); out += im; o += len(im)
        tab = [self.e0, 0] + offs
        head = bytearray(self.pre) + struct.pack('<%dI' % len(tab), *tab)
        assert len(head) == self.H, (len(head), self.H)
        return bytes(head) + self.gap + bytes(out)


_arch = {}
def archive(name):
    name = name.upper()
    if name not in _arch:
        _arch[name] = Archive(open(paths.orig(name), 'rb').read())
    return _arch[name]


def palettes():
    """-> list of 256 x (r, g, b) lists from P_MAIN.S8: pixel value v = entry v (0 = (0, 255, 0) = transparent)."""
    if 'P' not in _arch:
        a = archive('P_MAIN.S8')
        _arch['P'] = [[tuple(p[4 * i:4 * i + 3]) for i in range(256)]
                      for p in a.images if len(p) >= 1024]
    return _arch['P']


# ---------------------------------------------------------------- EXE tables (emulated)

def make_table():
    import pefile
    from unicorn import Uc, UC_ARCH_X86, UC_MODE_32, UC_HOOK_MEM_READ
    from unicorn.x86_const import UC_X86_REG_ESP, UC_X86_REG_EAX, UC_X86_REG_ECX
    pe = pefile.PE(DEC); B = 0x400000
    mu = Uc(UC_ARCH_X86, UC_MODE_32)
    mu.mem_map(B, 0x1000000)
    for s in pe.sections:
        mu.mem_write(B + s.VirtualAddress, s.get_data())
    STK, RET = 0x20000000, 0x30000000
    mu.mem_map(STK, 0x10000); mu.mem_map(RET, 0x1000)
    dyn = [False]
    def onread(uc, access, addr, size, value, ud):
        if 0xa00000 <= addr < 0x1400000:
            dyn[0] = True
    mu.hook_add(UC_HOOK_MEM_READ, onread)
    def call(fn, arg):
        sp = STK + 0x8000; dyn[0] = False
        mu.mem_write(sp, struct.pack('<II', RET, arg))
        mu.reg_write(UC_X86_REG_ESP, sp); mu.reg_write(UC_X86_REG_ECX, 0)
        try:
            mu.emu_start(fn, RET, count=200000)
        except Exception:
            return None
        return None if dyn[0] else mu.reg_read(UC_X86_REG_EAX)
    starts = [0] + list(struct.unpack('<13H', bytes(mu.mem_read(0x74157e, 26))))
    names = []
    for i in range(13):
        p = struct.unpack('<I', bytes(mu.mem_read(0x741548 + 4 * i, 4)))[0]
        names.append(bytes(mu.mem_read(p, 16)).split(b'\0')[0].decode().upper())
    os.makedirs(paths.BUILD, exist_ok=True)
    with open(TAB, 'w') as f:
        f.write('# gid\tfile\tlocal\twidth\theight\tpalette (- = chosen at run time)\n')
        for k in range(1, 13):
            for gid in range(starts[k], starts[k + 1]):
                p = call(0x446280, gid)
                pal = '-' if p is None or (p - PAL_BASE) % PAL_SIZE else str((p - PAL_BASE) // PAL_SIZE)
                f.write('%d\t%s\t%d\t%d\t%d\t%s\n' % (gid, names[k], gid - starts[k],
                                                       call(0x425ea0, gid), call(0x427f40, gid), pal))


_tab = None
def table():
    """-> {(FILE, local): (gid, w, h, pal or None)}"""
    global _tab
    if _tab is None:
        if not os.path.exists(TAB):
            make_table()
        _tab = {}
        for l in open(TAB):
            if l.startswith('#'):
                continue
            g, f, n, w, h, p = l.rstrip('\n').split('\t')
            _tab[(f, int(n))] = (int(g), int(w), int(h), None if p == '-' else int(p))
    return _tab


def guess_width(b):
    import numpy as np
    a = np.frombuffer(b, np.uint8); n = len(a); best = (9, n)
    for w in range(8, min(1025, n // 4 + 1)):
        if n % w == 0:
            m = a.reshape(n // w, w); best = min(best, (float(np.mean(m[1:] != m[:-1])), w))
    return best[1]


def pick_palette(pix, w, h):
    """Best P_MAIN palette for an image whose palette is chosen at run time (smoothness score)."""
    import numpy as np
    P = np.array(palettes(), np.float32)
    m = np.frombuffer(pix, np.uint8)[:w * h].reshape(h, w)
    a = m[:, :-1].ravel().astype(np.int32) * 256 + m[:, 1:].ravel()
    a = a[(a // 256) != (a % 256)]
    if len(a) == 0:
        return 0
    if len(a) > 20000:
        a = a[::len(a) // 20000]
    u, c = np.unique(a, return_counts=True)
    cost = (np.abs(P[:, u // 256] - P[:, u % 256]).sum(2) * c).sum(1) / c.sum()
    hv = np.bincount(m.ravel(), minlength=256).astype(np.float32); k = hv.nonzero()[0]
    k = k[np.argsort(-hv[k])[:64]]; hv = hv[k] / hv[k].sum()
    Q = P[:, k]
    rnd = np.einsum('i,j,pij->p', hv, hv, np.abs(Q[:, :, None] - Q[:, None, :]).sum(3))
    return int(np.argmin(cost / (rnd + 1)))


# run-time palettes the smoothness pick gets wrong (banner strips: the palette of their window)
# G_PSCMD 404-451, 499-582: the EXE's default run-time palette (image id -> palette emulated, dump/imgpal.py)
_PS = {**{i: 302 for i in range(404, 408)}, **{i: 293 for i in range(408, 446)}, **{i: 338 for i in range(446, 452)},
       **{i: 294 for i in range(499, 583)}, 534: 338, 574: 314, 575: 314, 576: 347, 577: 347, 580: 333, 581: 333, 582: 314}
PAL_FIX = {**{('G_PSCMD.S8', i): p for i, p in _PS.items()}, **{('G_PSCMD.S8', i): 338 for i in range(488, 496)}, ('G_PSCMD.S8', 577): 347, ('G_PSCMD.S8', 581): 333, **{('G_PSCMD.S8', i): 292 for i in range(452, 471)}}


def info(name, n):
    """-> (w, h, palette index, palette from the EXE?) of local image n."""
    name = name.upper()
    b = archive(name).images[n]
    g, w, h, pal = table().get((name, n), (None, 0, 0, None))
    if w * h != len(b):
        if w >= 16 and len(b) % w == 0:     # height off in the EXE table (G_PSCMD 482/483: 580x480)
            h = len(b) // w
        else:
            w = guess_width(b); h = len(b) // w
    exact = pal is not None
    if pal is None:
        pal = PAL_FIX.get((name, n)) or pick_palette(b, w, h)
    return w, h, pal, exact


def image(name, n, pal=None):
    """-> PIL 'P' image of local image n (with its palette)."""
    from PIL import Image
    w, h, p, _ = info(name, n)
    im = Image.frombytes('P', (w, h), archive(name).images[n][:w * h])
    im.putpalette([c for rgb in palettes()[p if pal is None else pal] for c in rgb])
    return im


def sheet(name, a=0, e=None, maxw=1400, page_h=1000):
    from PIL import Image, ImageDraw
    name = name.upper(); imgs = archive(name).images
    e = len(imgs) if e is None else min(e, len(imgs))
    tiles = []
    for n in range(a, e):
        try:
            im = image(name, n).convert('RGB')
        except Exception:
            continue
        if im.width > 700:
            im = im.resize((im.width // 2, im.height // 2))
        tiles.append((n, im))
    pages, x, y, rowh, top = [[]], 0, 0, 0, 0
    for n, im in tiles:
        if x + im.width > maxw:
            x = 0; y += rowh + 14; rowh = 0
            if y - top > page_h - 100:
                pages.append([]); top = y
        pages[-1].append((n, im, x, y - top)); x += im.width + 6; rowh = max(rowh, im.height)
    os.makedirs(os.path.join(paths.ROOT, 'dump', 'gfx'), exist_ok=True)
    for k, items in enumerate(p for p in pages if p):
        hh = max(yy + im.height + 14 for n, im, x, yy in items)
        S = Image.new('RGB', (maxw, hh), (255, 0, 255)); dr = ImageDraw.Draw(S)
        for n, im, x, yy in items:
            S.paste(im, (x, yy + 12)); dr.text((x, yy), str(n), fill=(255, 255, 255))
        out = os.path.join(paths.ROOT, 'dump', 'gfx', '%s_%d_p%d.png' % (name[:-3], a, k))
        S.save(out); print(out, items[0][0], items[-1][0])


def main():
    a = sys.argv[1:]
    if a[:1] == ['table']:
        make_table(); print(TAB)
    elif a[:1] == ['sheet'] and len(a) >= 2:
        sheet(a[1], *(int(x) for x in a[2:4]))
    elif a[:1] == ['png'] and len(a) == 4:
        image(a[1], int(a[2])).save(a[3])
    else:
        print(__doc__)


if __name__ == '__main__':
    main()
