#!/usr/bin/env python3
"""Redraw the Chinese lettering baked into the PC images (G_*.S8 archives and the *.S8 BMP screens) with English.

Engine from VII's tools/s7gfx.py (itself from VI): the old lettering is found by brightness in each
cell, erased (row fill / inpainting from the plate around it, tools/imgops.py) and the English drawn
with Noto Serif / Sans Bold (antialiased, mapped to the image's own palette).

Images (tools/s8img.py): key NAME.entry = local image `entry` of G_NAME.S8 (8 bpp, sizes and palettes
from the EXE, pixel value 0 = transparent); key NAME.0 for a BMP file NAME.S8 (ENVBACKB, SELGAME ...).
Most button images hold several buttons (rows) x their states (columns).

tl/gfx.txt: "NAME.entry.row<TAB>English" = the entry's rows top to bottom ('|' = line break; '@VA' =
tl/exestr.txt's English of that EXE string; '-' = keep that row; '_' = erase only). Rows / columns /
options: ITEMS (explicit spots), LABELS (free-standing labels found in the image) or cells() (COLS
columns x as many rows as the entry has lines, INSET, OPTS).

  s8gfx.py preview OUT.png [KEY prefixes] [--scale N]   before/after sheet (keep outside the game dirs)
  s8gfx.py apply OUTDIR                                  redrawn files -> OUTDIR (build.py: build/data)
"""
import collections, os, random, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import paths                    # noqa: E402
import imgops as G              # noqa: E402
import s8img                    # noqa: E402
from PIL import Image, ImageDraw, ImageFilter, ImageFont   # noqa: E402
TL = os.path.join(paths.TL, 'gfx.txt')

# Sessions 4-8 read the archives 4 bytes early (s8img base H+8 instead of the game's H+0xC): every image was
# seen rolled right by 4 px (wrapping into the row above). Their boxes were mostly set from the image size, so
# in game the text sat 4 px left of centre; session 9 switched to the real view with the same coordinates.
# A key in LEGACY still runs in the old view (load rolls, store unrolls) where a spec was made to the old
# picture's features. tl/gfx_paste.tsv positions are in the real frame.
LEGACY_ROLL = 4
LEGACY = {'MAIN.65', 'MAIN.66', 'MAIN.321', 'MAINDY.2118', 'MAINDY.2281'} | {'STRCMD.%d' % i for i in range(7)}

OPAQUE = 0x80
NOTO = '/usr/share/fonts/noto/'
FONTS = {
    'serif': [NOTO + 'NotoSerif-%sBold.ttf' % w for w in ('', 'SemiCondensed', 'Condensed', 'ExtraCondensed')],
    'sans': [NOTO + 'NotoSans-%sBold.ttf' % w for w in ('', 'SemiCondensed', 'Condensed', 'ExtraCondensed')],
}


class Tex:
    """8-bit indexed image with the PS1 Texture interface."""
    def __init__(self, w, h, pix, pal):
        self.w, self.h, self.pix, self.pal = w, h, bytearray(pix), pal

    def get(self, x, y):
        return self.pal[self.pix[y * self.w + x]]

    def idx(self, x, y):
        return self.pix[y * self.w + x]

    def put(self, x, y, i):
        assert 0 <= i < len(self.pal)
        self.pix[y * self.w + x] = i

    def copy(self):
        t = Tex(self.w, self.h, self.pix, self.pal)
        t.solid = getattr(self, 'solid', False)
        return t

    def image(self):
        im = Image.new('RGBA', (self.w, self.h))
        im.putdata([c[:3] + (255 if c[3] else 0,) for c in (self.pal[i] for i in self.pix)])
        return im


class Canvas(G.Canvas):
    """G.Canvas whose nearest-colour search never picks the transparent value 0 (nor 255, which has no
    file colour) for opaque colours in archive images; BMP screens use all 256."""
    def index(self, rgb, alpha=OPAQUE):
        if alpha < OPAQUE // 2:
            return 0
        key = tuple(int(round(v)) for v in rgb[:3])
        if key not in self.cache:
            cand = range(256) if getattr(self.t, 'solid', False) else range(1, 255)
            self.cache[key] = min(cand,
                                  key=lambda i: sum((a - b) ** 2 for a, b in zip(self.pal[i][:3], key)))
        return self.cache[key]




# ---------------------------------------------------------------- containers

def rgba(pal):
    """256 x (r, g, b) -> (r, g, b, alpha) with value 0 transparent; entry 255 (no file colour) unused."""
    return [tuple(c) + (0 if i == 0 else OPAQUE,) for i, c in enumerate(pal)]


def bmp_read(data):
    """8-bpp BMP -> (w, h, top-down pixels, palette, pixel offset, row stride)"""
    off, = struct.unpack_from('<I', data, 10)
    hs, w, h, _, bpp = struct.unpack_from('<IiiHH', data, 14)
    assert bpp == 8, bpp
    ncol = struct.unpack_from('<I', data, 46)[0] or 256
    pal = [(data[14 + hs + 4 * i + 2], data[14 + hs + 4 * i + 1], data[14 + hs + 4 * i], OPAQUE) for i in range(ncol)]
    pal += [(0, 0, 0, OPAQUE)] * (256 - ncol)
    stride = (w + 3) & ~3
    down = h < 0
    h = abs(h)
    rows = [data[off + y * stride:off + y * stride + w] for y in range(h)]
    if not down:
        rows.reverse()
    return w, h, b''.join(rows), pal, off, stride, down


def bmp_starts(data):
    """Offsets of the BMPs in a BMP file: SELGAME.S8 = the start dialog picture + its 3 button strips
    (each a whole BMP with its own palette, at 0x800-aligned offsets)."""
    out, i = [], 0
    while 0 <= i < len(data) - 54:
        if data[i:i + 2] == b'BM' and struct.unpack_from('<I', data, i + 14)[0] == 40:
            out.append(i)
            i += struct.unpack_from('<I', data, i + 2)[0]
            i = data.find(b'BM', i)
        else:
            i = data.find(b'BM', i + 2)
    return out


def is_bmp(name):
    return not name.startswith('G_')


def load(key, files=None):
    """-> (Tex, store(tex, files)) for NAME.entry; files = {file name: Archive or bytearray} being built."""
    files = files if files is not None else {}
    name, entry = key.split('.')
    entry = int(entry)
    if not name.startswith('G_') and not os.path.exists(os.path.join(paths.ORIG, 'G_%s.S8' % name)):   # BMP screen
        fname = name + '.S8'
        if fname not in files:
            files[fname] = bytearray(open(paths.orig(fname), 'rb').read())
        base = bmp_starts(bytes(files[fname]))[entry]     # entry n > 0: the n-th further BMP in the file
        w, h, pix, pal, off, stride, down = bmp_read(bytes(files[fname][base:]))
        off += base
        tex = Tex(w, h, pix, pal)
        tex.solid = True
        def store(t, fs):
            for y in range(t.h):
                yy = y if down else t.h - 1 - y
                fs[fname][off + yy * stride:off + yy * stride + t.w] = t.pix[y * t.w:(y + 1) * t.w]
        return tex, store
    fname = 'G_%s.S8' % name
    if fname not in files:
        files[fname] = s8img.Archive(open(paths.orig(fname), 'rb').read())
    arch = files[fname]
    w, h, p, _ = s8img.info(fname, entry)
    raw = arch.images[entry][:w * h]
    r = LEGACY_ROLL if key in LEGACY else 0
    if r:                           # legacy view: the image as sessions 4-8 saw it (rolled by 4 bytes)
        raw = raw[-r:] + raw[:-r]
    tex = Tex(w, h, raw, rgba(s8img.palettes()[p]))
    tex.solid = False
    def store(t, fs):
        a = fs[fname]
        pix = bytes(t.pix)
        if r:
            pix = pix[r:] + pix[:r]
        a.images[entry] = pix + bytes(a.images[entry][w * h:])
    return tex, store


def out_bytes(obj):
    return obj.build() if isinstance(obj, s8img.Archive) else bytes(obj)


# ---------------------------------------------------------------- lettering

_fonts = {}
def font(path, size):
    k = (path, size)
    if k not in _fonts:
        _fonts[k] = ImageFont.truetype(path, size)
    return _fonts[k]


SMALL = []        # (cap px, width variant, text) of every layout (preview --small)


def layout(text, box_w, box_h, cap, family='serif', min_px=8, wrap=True):
    """Largest font size (cap height <= cap) and width variant that fits text into box_w x box_h.
    Lines: '|' explicit; else one line, or two split at a space when wrap and box_h allows.
    -> (font, lines, cap height px, line pitch)"""
    if '|' in text:
        options = [text.split('|')]
    else:
        words = text.split(' ')
        options = [[text]] + ([[' '.join(words[:k]), ' '.join(words[k:])] for k in range(1, len(words))]
                              if wrap and len(words) > 1 else [])
    size = 40
    while size >= min_px:
        for path in FONTS[family]:
            f = font(path, size)
            ch = f.getbbox('H', anchor='ls')
            capp = -ch[1]
            if capp > cap:
                break
            pitch = capp + max(2, round(capp * 0.45))
            for lines in options:
                tw = max(f.getbbox(l, anchor='ls')[2] - f.getbbox(l, anchor='ls')[0] for l in lines)
                th = capp + pitch * (len(lines) - 1)
                if tw <= box_w and th <= box_h:
                    SMALL.append((capp, FONTS[family].index(path), text))
                    return f, lines, capp, pitch
        size -= 1
    raise ValueError('%r does not fit %dx%d' % (text, box_w, box_h))


def render(text, box_w, box_h, cap, family='serif', **kw):
    """-> (coverage image 'L' of the text, ink box (x0, y0, x1, y1) of the caps block in it)"""
    f, lines, capp, pitch = layout(text, box_w, box_h, cap, family, **kw)
    W = box_w + 8
    H = capp + pitch * (len(lines) - 1) + 12
    im = Image.new('L', (W, H), 0)
    d = ImageDraw.Draw(im)
    for k, l in enumerate(lines):
        bb = f.getbbox(l, anchor='ls')
        x = (W - (bb[2] - bb[0])) / 2 - bb[0]
        d.text((round(x), 4 + capp + k * pitch), l, font=f, fill=255, anchor='ls')
    return im, (0, 4, W, 4 + capp + pitch * (len(lines) - 1))


def stamp(cv, box, im, ibox, cx2, cy2, fill, shadow=None, sdx=1, sdy=1, ring=None, alpha_min=0.5, glow=None):
    """Draw coverage im into cv, its caps block centred on (cx2/2, cy2/2), clipped to box: shadow =
    rgb drawn under the text offset (sdx, sdy); ring = rgb of a 1 px outline; glow = (rgb, strength):
    a soft blurred halo under it all (may reach 4 px outside box). Transparent pixels get the ink
    only where coverage >= alpha_min (index 0 is a colour key)."""
    x0, y0, x1, y1 = box
    ox = (cx2 - im.width) // 2
    oy = (cy2 - (ibox[1] + ibox[3])) // 2
    if glow:
        pad = 6
        big = Image.new('L', (im.width + 2 * pad, im.height + 2 * pad), 0)
        big.paste(im, (pad + 1, pad + 1))
        halo = big.filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.GaussianBlur(2))
        for y in range(halo.height):
            for x in range(halo.width):
                tx, ty = ox + x - pad, oy + y - pad
                h = halo.getpixel((x, y)) / 255 * glow[1]
                if h <= 0.03 or not (x0 - 4 <= tx <= x1 + 4 and y0 - 4 <= ty <= y1 + 4) or \
                        not (0 <= tx < cv.w and 0 <= ty < cv.h):
                    continue
                base = cv.get(tx, ty)
                if base[3]:
                    cv.put(tx, ty, cv.index(tuple(p + (q - p) * min(1, h) for p, q in zip(base[:3], glow[0]))))
    cov = im
    under = None
    if ring is not None:
        under = im.filter(ImageFilter.MaxFilter(3))
    elif shadow is not None:
        under = Image.new('L', im.size, 0)
        under.paste(im, (sdx, sdy))
    for y in range(im.height):
        for x in range(im.width):
            tx, ty = ox + x, oy + y
            if not (x0 <= tx <= x1 and y0 <= ty <= y1):
                continue
            c = cov.getpixel((x, y)) / 255
            e = under.getpixel((x, y)) / 255 if under is not None else 0
            if c <= 0.03 and e <= 0.05:
                continue
            base = cv.get(tx, ty)
            if not base[3]:                       # transparent: hard edge
                if max(c, e) < alpha_min:
                    continue
                col = fill if c >= alpha_min else (ring or shadow)
                cv.put(tx, ty, cv.index(col))
                continue
            col = base[:3]
            if e > 0:
                col = tuple(p + (q - p) * min(1, e * 1.2) for p, q in zip(col, ring or shadow))
            if c > 0:
                col = tuple(p + (q - p) * min(1, c * 1.1) for p, q in zip(col, fill))
            cv.put(tx, ty, cv.index(col))


def icon(cv, text, box, bgpt, cap=8, min_px=5, family='sans', **_):
    """One-glyph icon tile: box filled with the ground colour (pixel bgpt), text in the old glyph's
    colour (the commonest colour far from the ground) with a 1 px ring of the colour farthest from it."""
    x0, y0, x1, y1 = box
    cnt = collections.Counter(cv.get(x, y)[:3] for y in range(y0, y1 + 1) for x in range(x0, x1 + 1) if cv.get(x, y)[3])
    bg = cnt.most_common(1)[0][0] if bgpt == 'common' else cv.get(*bgpt)[:3]
    far = [(n, c) for c, n in cnt.items() if abs(G.luma(c) - G.luma(bg)) >= 60]
    fg = max(far)[1] if far else ((8, 8, 8) if G.luma(bg) > 128 else (248, 248, 248))
    ring = min(cnt, key=lambda c: -abs(G.luma(c) - G.luma(fg)))
    ring = ring if abs(G.luma(ring) - G.luma(fg)) >= 80 and ring != bg else None
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            cv.put(x, y, cv.index(bg))
    im, ibox = render(text, x1 - x0 + 1, y1 - y0 + 1, cap, family, wrap=False, min_px=min_px)
    stamp(cv, box, im, ibox, x0 + x1 + 1, y0 + y1 + 1, fg, ring=ring)


def logo(cv, box, im, ibox, cx2, cy2, fill, rim, glow, width=2, ocol=None, ow=1):
    """Text on transparency (title logos): fill, a rim width px wide, and a soft halo of the rim
    colour (strength glow), composited over whatever is in box (transparent: index 0). ocol: a
    solid outer edge ow px wide in that colour round the rim instead of the soft halo."""
    ox = round(cx2 / 2 - (ibox[0] + ibox[2]) / 2)
    oy = round(cy2 / 2 - (ibox[1] + ibox[3]) / 2)
    W, H = box[2] - box[0] + 1, box[3] - box[1] + 1
    m = Image.new('L', (W, H), 0)
    m.paste(im, (ox - box[0], oy - box[1]))
    r = m.filter(ImageFilter.MaxFilter(2 * width + 1))
    h = r.filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.GaussianBlur(2))
    o = r.filter(ImageFilter.MaxFilter(2 * ow + 1)) if ocol else None
    for y in range(H):
        for x in range(W):
            a, b, c = m.getpixel((x, y)) / 255, r.getpixel((x, y)) / 255, h.getpixel((x, y)) / 255 * glow
            if a >= 0.5:
                rgb = tuple(f * a + q * (1 - a) for f, q in zip(fill[:3], rim[:3]))
            elif b >= 0.5:
                rgb = rim
            elif ocol:
                if o.getpixel((x, y)) < 128:
                    continue
                rgb = ocol
            elif c >= 0.35:
                rgb = rim
            else:
                continue
            cv.put(box[0] + x, box[1] + y, cv.index(rgb[:3]))


def banner(cv, text, plaques, frame=4, bevel=7, shadow=4, cap=12, fill=(248, 248, 248), rim=(24, 16, 24), lum=(60, 150)):
    """Titles spelt one glyph per square plaque (PK tournaments: 漢 詩 大 會): one plaque from the first's
    left edge to the last's right edge (frame and bevel columns copied from the end plaques, frame and
    shadow rows from the first one's middle column, interior rows = their median colour away from the
    glyph), then text in the old glyph colours. plaques = boxes (x0, y0, x1, y1), same rows."""
    P = plaques
    x0, y0, x1, y1 = P[0][0], P[0][1], P[-1][2], P[0][3]
    mid = (P[0][0] + P[0][2]) // 2
    src = [[cv.idx(x, y) for x in range(cv.w)] for y in range(cv.h)]
    for y in range(y0, min(cv.h - 1, y1 + shadow) + 1):
        row = sorted((cv.get(x, y) for p in P for x in range(p[0] + bevel, p[2] - bevel + 1)
                      if lum[0] <= G.luma(cv.get(x, y)) <= lum[1]), key=G.luma)
        med = cv.index(row[len(row) // 2][:3]) if row else None
        for x in range(x0, x1 + 1):
            if x < x0 + bevel:
                i = src[y][x]
            elif x > x1 - bevel:
                i = src[y][x]
            elif y < y0 + frame or y > y1 - frame or med is None:
                i = src[y][mid]
            else:
                i = med
            cv.put(x, y, i)
    w, h = x1 - x0 - 2 * bevel, y1 - y0 - 2 * frame
    im, ibox = render(text, w, h, cap, 'serif', wrap=False, min_px=7)
    box = (x0 + bevel, y0 + frame, x1 - bevel, y1 - frame)
    stamp(cv, box, im, ibox, box[0] + box[2] + 1, box[1] + box[3] + 1, fill, shadow=rim, sdx=1, sdy=1)


def seal(cv, text, cap=20, family='serif', tilt=-12, margin=2, **_):
    """Round / octagonal stamp on transparency (G_PSCMD 496 / 497): the lettering touches the ring, so
    everything inside the inner ring is cleared and the English drawn there, tilted by `tilt` degrees,
    in the stamp's own dark red with its lighter edge colour as a 1 px ring. The ring = the opaque
    pixels whose octagon distance from the centre (any rotation; the one with the sharpest inner
    edge is taken) is past the inner ring's inner edge."""
    import math
    pts = [(x, y) for y in range(cv.h) for x in range(cv.w) if cv.get(x, y)[3]]
    cx = (min(x for x, _ in pts) + max(x for x, _ in pts)) / 2
    cy = (min(y for _, y in pts) + max(y for _, y in pts)) / 2
    best = None
    for a10 in range(0, 450, 15):            # rotation of the octagon (0 .. 45 degrees)
        a = math.radians(a10 / 10)
        ns = [(math.cos(a + k * math.pi / 4), math.sin(a + k * math.pi / 4)) for k in range(8)]
        d = sorted(max((x - cx) * u + (y - cy) * v for u, v in ns) for x, y in pts)
        # the rings = the two highest peaks of the radius histogram (outer 40 %); the sharpest rotation wins
        hist = collections.Counter(int(v) for v in d)
        rmax = int(d[-1])
        peaks = sorted(((hist.get(r, 0) + hist.get(r + 1, 0), r) for r in range(int(rmax * 0.6), rmax + 1)), reverse=True)
        top = peaks[0]
        second = next((p for p in peaks[1:] if abs(p[1] - top[1]) >= 5), top)
        score = -(top[0] + second[0])
        if best is None or score < best[0]:
            best = (score, a, ns, min(top[1], second[1]) - 3)
    _, a, ns, rin = best
    norm = lambda x, y: max((x - cx) * u + (y - cy) * v for u, v in ns)
    inside = [(x, y) for x, y in pts if norm(x, y) < rin + 0.5]
    cols = sorted((cv.get(x, y) for x, y in inside), key=G.luma)
    fill = cols[len(cols) // 3][:3]
    edge = cols[len(cols) * 9 // 10][:3]
    for x, y in inside:
        cv.put(x, y, 0)
    w = int(2 * (rin - margin) * 0.92)
    im, ibox = render(text, w, w, cap, family, wrap=' ' in text or '|' in text, min_px=8)
    big = Image.new('L', (im.width + 40, im.height + 40), 0)
    big.paste(im, (20, 20))
    big = big.rotate(-tilt, resample=Image.BICUBIC, expand=False)
    bb = big.getbbox() or (0, 0, 1, 1)
    ox, oy = round(cx - (bb[0] + bb[2]) / 2), round(cy - (bb[1] + bb[3]) / 2)
    ring = big.filter(ImageFilter.MaxFilter(3))
    for y in range(big.height):
        for x in range(big.width):
            tx, ty = ox + x, oy + y
            if not (0 <= tx < cv.w and 0 <= ty < cv.h) or norm(tx, ty) >= rin - 1:
                continue
            c, e = big.getpixel((x, y)) / 255, ring.getpixel((x, y)) / 255
            if c >= 0.5:
                cv.put(tx, ty, cv.index(fill))
            elif e >= 0.5:
                cv.put(tx, ty, cv.index(edge))


def inner(pts, box):
    """pts without bevel lines (columns/rows that are 80 %+ lettering) and without the 8-connected
    components that touch the box's border and are thin lines or span nearly the whole box."""
    x0, y0, x1, y1 = box
    cols = collections.Counter(x for x, _ in pts)
    rows = collections.Counter(y for _, y in pts)
    left = {(x, y) for x, y in pts if cols[x] < (y1 - y0 + 1) * 0.8 and rows[y] < (x1 - x0 + 1) * 0.8}
    out = set()
    while left:
        seed = left.pop()
        comp, todo = {seed}, [seed]
        while todo:
            x, y = todo.pop()
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    q = (x + dx, y + dy)
                    if q in left:
                        left.discard(q); comp.add(q); todo.append(q)
        cw = max(x for x, _ in comp) - min(x for x, _ in comp)
        ch = max(y for _, y in comp) - min(y for _, y in comp)
        edge = any(x in (x0, x1) or y in (y0, y1) for x, y in comp)
        if not edge or not (cw <= 2 or ch <= 2 or cw >= (x1 - x0) * 0.9 or ch >= (y1 - y0) * 0.9):
            out |= comp
    return out


def locate_outlined(cv, box, dark=90, ring=3, share=0.6, grow=(3, 3), min_size=12, ref=None):
    """Box of dark lettering on a coloured sign held by a figure (command signs): the sign colour =
    the most common hue among the cell's saturated pixels; lettering = pixels darker than `dark`
    whose square ring at distance `ring` is >= share sign-coloured or white; the biggest cluster
    (4 px reach), grown by grow, clipped to box. A greyed (dim) state has no hue: ref = the box
    found in another state with the same pose, moved into this cell."""
    import colorsys
    x0, y0, x1, y1 = box
    px = {(x, y): cv.get(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1) if cv.get(x, y)[3]}
    hues = collections.Counter()
    for c in px.values():
        h, l, s_ = colorsys.rgb_to_hls(*(v / 255 for v in c[:3]))
        if s_ > 0.45 and 0.25 < l < 0.8:
            hues[int(h * 24)] += 1
    if not hues or hues.most_common(1)[0][1] < 80:
        if ref is None:
            raise ValueError('no sign colour in %r' % (box,))
        return ref
    hb = hues.most_common(1)[0][0]
    def signlike(c):
        h, l, s_ = colorsys.rgb_to_hls(*(v / 255 for v in c[:3]))
        return G.luma(c) > 200 or (s_ > 0.35 and abs(int(h * 24) - hb) <= 1 and l > 0.2)
    sl = {p for p, c in px.items() if signlike(c)}
    ringpts = [(dx, dy) for dx in range(-ring, ring + 1) for dy in range(-ring, ring + 1) if max(abs(dx), abs(dy)) == ring]
    hits = {p for p, c in px.items() if G.luma(c) < dark and
            sum(1 for dx, dy in ringpts if (p[0] + dx, p[1] + dy) in sl) >= share * len(ringpts)}
    left, best = set(hits), set()
    while left:
        seed = left.pop()
        comp, todo = {seed}, [seed]
        while todo:
            x, y = todo.pop()
            for dx in range(-4, 5):
                for dy in range(-4, 5):
                    q = (x + dx, y + dy)
                    if q in left:
                        left.discard(q); comp.add(q); todo.append(q)
        if len(comp) > len(best):
            best = comp
    if len(best) < min_size:
        if ref is None:
            raise ValueError('no lettering in %r' % (box,))
        return ref
    bx0, by0 = min(x for x, _ in best), min(y for _, y in best)
    bx1, by1 = max(x for x, _ in best), max(y for _, y in best)
    return (max(x0, bx0 - grow[0]), max(y0, by0 - grow[1]), min(x1, bx1 + grow[0]), min(y1, by1 + grow[1]))


def opaque_box(cv, box, shrink=(0, 0)):
    """Bounding box of the opaque pixels in box, shrunk by (fx, fy) of its size on each side."""
    x0, y0, x1, y1 = box
    pts = [(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1) if cv.get(x, y)[3]]
    ox0, oy0 = min(x for x, _ in pts), min(y for _, y in pts)
    ox1, oy1 = max(x for x, _ in pts), max(y for _, y in pts)
    dx, dy = round((ox1 - ox0) * shrink[0]), round((oy1 - oy0) * shrink[1])
    return (ox0 + dx, oy0 + dy, ox1 - dx, oy1 - dy)


def drop_edge(pts, rect, reach=1):
    """pts without the components (8-connected, gaps up to reach px) that touch rect's border."""
    x0, y0, x1, y1 = rect
    left, out = set(pts), set()
    r = range(-reach, reach + 1)
    while left:
        seed = left.pop()
        comp, todo = {seed}, [seed]
        while todo:
            x, y = todo.pop()
            for dx in r:
                for dy in r:
                    q = (x + dx, y + dy)
                    if q in left:
                        left.discard(q); comp.add(q); todo.append(q)
        if not any(x in (x0, x1) or y in (y0, y1) for x, y in comp):
            out |= comp
    return out


def strokefill(cv, box, rect, dark=80, white=190, seed=0, mask=None):
    """Erase outlined lettering (dark strokes with a white outline: command signs) by inpainting
    only its pixels: strokes = dark pixels with a white pixel within 2 px, in components not
    touching rect's border; + the light pixels within 2 px of them; + 1 px. The sign's shading,
    frame and the figure stay as they are."""
    rx0, ry0, rx1, ry1 = max(box[0], rect[0]), max(box[1], rect[1]), min(box[2], rect[2]), min(box[3], rect[3])
    if mask is not None:            # given (the dim state reuses the normal state's mask: same pose)
        G.erase(cv, (rx0 - 4, ry0 - 4, rx1 + 4, ry1 + 4), mask, seed=seed)
        return mask
    L = {(x, y): G.luma(cv.get(x, y)) for y in range(ry0, ry1 + 1) for x in range(rx0, rx1 + 1) if cv.get(x, y)[3]}
    near2 = [(dx, dy) for dx in range(-2, 3) for dy in range(-2, 3)]
    v = sorted(L.values())
    med = v[len(v) // 2]
    dark, white = min(dark, med * 0.5), max(white - 40, med + (255 - med) * 0.45)   # dim state: greys
    strokes = {p for p, l in L.items() if l < dark and any(L.get((p[0] + dx, p[1] + dy), 0) > white for dx, dy in near2)}
    strokes = drop_edge(strokes, (rx0, ry0, rx1, ry1))
    if not strokes:
        raise ValueError('no outlined lettering in %r' % (rect,))
    halo = {(p[0] + dx, p[1] + dy) for p in strokes for dx, dy in near2}
    mask = strokes | {p for p in halo if L.get(p, 0) > white - 30}
    mask |= {(p[0] + dx, p[1] + dy) for p in mask for dx in (-1, 0, 1) for dy in (-1, 0, 1)}
    mask = {p for p in mask if p in L}
    G.erase(cv, (rx0, ry0, rx1, ry1), mask, seed=seed)
    return mask


def smoothfill(cv, box, rect, mask=(), seed=0, feather=2, keep=45, tight=4):
    """Repaint rect (clipped to box) with a smooth quadratic colour surface (per channel, least
    squares) fitted to rect's plate pixels: opaque, not in mask (+1 px), the 70 % closest to the
    median colour. Light noise; the outer `feather` px of rect blend into the original. Pixels that
    are neither lettering (mask) nor within `keep` of the surface colour stay (sign frame). tight:
    rect shrinks to the dark strokes' box + tight px."""
    import numpy as np, random
    rnd = random.Random(seed)
    x0, y0, x1, y1 = box
    rx0, ry0, rx1, ry1 = max(x0, rect[0]), max(y0, rect[1]), min(x1, rect[2]), min(y1, rect[3])
    L = {(x, y): G.luma(cv.get(x, y)) for y in range(ry0, ry1 + 1) for x in range(rx0, rx1 + 1) if cv.get(x, y)[3]}
    # lettering strokes: dark pixels with the glyphs' white outline within 2 px, in components that
    # do not touch the rect's border (armour, frame edges)
    strokes = {p for p, l in L.items() if l < 80 and any(L.get((p[0] + dx, p[1] + dy), 0) > 190
                                                       for dx in range(-2, 3) for dy in range(-2, 3))}
    strokes = inner(strokes, (rx0, ry0, rx1, ry1))
    grown = {(x + dx, y + dy) for (x, y) in strokes for dx in range(-2, 3) for dy in range(-2, 3)}
    if strokes and tight:           # work only round the lettering (it lies well inside the sign)
        rx0 = max(rx0, min(x for x, _ in strokes) - tight)
        rx1 = min(rx1, max(x for x, _ in strokes) + tight)
        ry0 = max(ry0, min(y for _, y in strokes) - tight)
        ry1 = min(ry1, max(y for _, y in strokes) + tight)
    pts = [(x, y) for y in range(ry0, ry1 + 1) for x in range(rx0, rx1 + 1) if cv.get(x, y)[3] and (x, y) not in grown]
    med = [sorted(cv.get(*p)[k] for p in pts)[len(pts) // 2] for k in range(3)]
    pts.sort(key=lambda p: sum((cv.get(*p)[k] - med[k]) ** 2 for k in range(3)))
    pts = pts[:len(pts) * 7 // 10]
    cx, cy, sx, sy = (x0 + x1) / 2, (y0 + y1) / 2, max(1, (x1 - x0) / 2), max(1, (y1 - y0) / 2)
    def feats(x, y):
        u, v = (x - cx) / sx, (y - cy) / sy
        return [1, u, v, u * u, v * v, u * v]
    A = np.array([feats(*p) for p in pts], float)
    coef = [np.linalg.lstsq(A, np.array([cv.get(*p)[k] for p in pts], float), rcond=None)[0] for k in range(3)]
    for y in range(ry0, ry1 + 1):
        for x in range(rx0, rx1 + 1):
            if not cv.get(x, y)[3]:
                continue
            f = np.array(feats(x, y))
            col = [float(f @ coef[k]) + rnd.uniform(-4, 4) for k in range(3)]
            o = cv.get(x, y)
            if (x, y) not in grown and sum((o[k] - col[k]) ** 2 for k in range(3)) > keep ** 2:
                continue            # not plate and not lettering (frame, armour): keep
            e = min(x - rx0, rx1 - x, y - ry0, ry1 - y)
            if e < feather and (x, y) not in grown:
                t = (e + 1) / (feather + 1)
                o = cv.get(x, y)
                col = [o[k] + (col[k] - o[k]) * t for k in range(3)]
            cv.put(x, y, cv.index(col))


def discfill(cv, box, inner=0.66, outer=0.93, seed=0):
    """Round button: repaint the disc inside the cell's opaque area with a smooth quadratic shading
    (per channel, least squares) fitted to its ring between inner and outer x radius (trimmed of
    glyph-coloured outliers), blended back into the original towards the rim."""
    import numpy as np, random
    rnd = random.Random(seed)
    x0, y0, x1, y1 = box
    pts = [(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1) if cv.get(x, y)[3]]
    cx = (min(x for x, _ in pts) + max(x for x, _ in pts)) / 2
    cy = (min(y for _, y in pts) + max(y for _, y in pts)) / 2
    r = min(max(x for x, _ in pts) - min(x for x, _ in pts), max(y for _, y in pts) - min(y for _, y in pts)) / 2 + 0.5
    d = {p: ((p[0] - cx) ** 2 + (p[1] - cy) ** 2) ** 0.5 / r for p in pts}
    ring = [p for p in pts if inner <= d[p] <= outer]
    L = sorted(ring, key=lambda p: G.luma(cv.get(*p)))
    ring = L[len(L) // 6:len(L) * 5 // 6]
    def feats(x, y):
        u, v = (x - cx) / r, (y - cy) / r
        return [1, u, v, u * u, v * v, u * v]
    A = np.array([feats(*p) for p in ring], float)
    coef = [np.linalg.lstsq(A, np.array([cv.get(*p)[k] for p in ring], float), rcond=None)[0] for k in range(3)]
    for p in pts:
        if d[p] > outer:
            continue
        f = np.array(feats(*p))
        col = [float(f @ coef[k]) + rnd.uniform(-3, 3) for k in range(3)]
        t = 1.0 if d[p] <= inner + 0.1 else max(0.0, (outer - d[p]) / (outer - inner - 0.1))
        if t < 1:
            o = cv.get(*p)
            col = [o[k] + (col[k] - o[k]) * t for k in range(3)]
        cv.put(p[0], p[1], cv.index(col))


def guess_mode(cv, box):
    """'light' or 'dark' lettering: whichever 2 % extreme of the middle of the box lies further from
    its median brightness."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    L = [G.luma(cv.get(x, y)) for y in range(y0 + h // 4, y1 - h // 4 + 1) for x in range(x0 + w // 8, x1 - w // 8 + 1)
         if cv.get(x, y)[3]]
    v = sorted(L)
    med = v[len(v) // 2]
    return 'light' if v[len(v) * 49 // 50] - med >= med - v[len(v) // 50] else 'dark'


def find_glyph(cv, box, mode='light', sens=24, grow=1, hue=None, hue_min=48, within=None):
    """Old lettering in box: glyph = pixels much brighter (light) / darker (dark) than the box's
    median, rim = the opposite extreme next to it (shadow/ring). -> (erase mask, glyph set,
    fill rgb, rim rgb or None)"""
    x0, y0, x1, y1 = box
    px = [(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1) if cv.get(x, y)[3]]
    L = {p: G.luma(cv.get(*p)) for p in px}
    vals = sorted(L.values())
    if not vals:
        raise ValueError('empty box %r' % (box,))
    med = vals[len(vals) // 2]
    light = mode == 'light'
    ext = vals[int(len(vals) * 0.97)] if light else vals[int(len(vals) * 0.03)]
    th = med + max(sens, (ext - med) * 0.4) if light else med - max(sens, (med - ext) * 0.4)
    if hue is not None:
        glyph = {p for p in px if cv.get(*p)[hue] - max(c for k, c in enumerate(cv.get(*p)[:3]) if k != hue) >= hue_min}
    else:
        glyph = {p for p in px if (L[p] >= th if light else L[p] <= th)}
    if within:                      # glyph = what lies inside this rect (statistics: the whole box)
        glyph = {(x, y) for x, y in glyph if within[0] <= x <= within[2] and within[1] <= y <= within[3]}
    else:
        glyph = inner(glyph, box)
    if not glyph:
        raise ValueError('no glyph in %r' % (box,))
    th2 = med - max(sens, (med - vals[int(len(vals) * 0.03)]) * 0.4) if light else \
        med + max(sens, (vals[int(len(vals) * 0.97)] - med) * 0.4)
    near = {(x + dx, y + dy) for (x, y) in glyph for dx in (-2, -1, 0, 1, 2) for dy in (-2, -1, 0, 1, 2)}
    rim = {p for p in near if p in L and p not in glyph and (L[p] <= th2 if light else L[p] >= th2)}
    fillc = sorted((cv.get(*p) for p in glyph), key=G.luma)
    fill = fillc[int(len(fillc) * 0.8)] if light else fillc[len(fillc) // 5]
    ringc = sorted((cv.get(*p) for p in rim), key=G.luma)
    rimc = (ringc[len(ringc) // 10] if light else ringc[len(ringc) * 9 // 10]) if ringc else None
    mask = glyph | rim
    # antialiasing pixels of the old glyph: grown from the mask while their colour (not just
    # brightness) stands out from the plate's median colour
    plate = [p for p in px if p not in mask]
    medc = [sorted(cv.get(*p)[k] for p in plate)[len(plate) // 2] for k in range(3)] if plate else [med] * 3
    dist = {p: sum((cv.get(*p)[k] - medc[k]) ** 2 for k in range(3)) ** 0.5 for p in px}
    dv = sorted(dist[p] for p in plate) or [0]
    dth = max(14, dv[len(dv) // 2] * 2.2)
    for _ in range(grow + 1):
        mask |= {(x + dx, y + dy) for (x, y) in mask for dx in (-1, 0, 1) for dy in (-1, 0, 1)
                 if (x + dx, y + dy) in dist and dist[x + dx, y + dy] > dth}
    return mask, glyph, fill[:3], rimc[:3] if rimc else None


def rowfill(cv, box, rect, mask=(), seed=0, clean=False):
    """Erase rect (inside box) by copying random pixels of the same row from outside it (inside box):
    keeps a plate's vertical gradient and its grain. Rows with fewer than 8 such pixels (narrow
    buttons): the row's median plate colour (pixels not in mask) plus a random grain offset taken
    from the plate pixels of the whole box."""
    import random
    rnd = random.Random(seed)
    x0, y0, x1, y1 = box
    mx0, my0 = max(x0, rect[0]), max(y0, rect[1])
    mx1, my1 = min(x1, rect[2]), min(y1, rect[3])
    grown = {(x + dx, y + dy) for (x, y) in mask for dx in (-1, 0, 1) for dy in (-1, 0, 1)}
    rowmed, grain = {}, []
    for y in range(y0, y1 + 1):
        px = [cv.get(x, y) for x in range(x0, x1 + 1) if cv.get(x, y)[3] and (x, y) not in grown]
        if px:
            rowmed[y] = [sorted(c[k] for c in px)[len(px) // 2] for k in range(3)]
            grain += [[c[k] - rowmed[y][k] for k in range(3)] for c in px]
    grain.sort(key=lambda g: sum(v * v for v in g))
    grain = grain[:len(grain) * 3 // 4]         # without the outliers (old antialiasing, bevel)
    for y in range(my0, my1 + 1):
        src = [cv.idx(x, y) for x in list(range(x0, mx0)) + list(range(mx1 + 1, x1 + 1)) if cv.get(x, y)[3]]
        if clean and src:           # only the plate's own colours (no frame lines, ornaments)
            ls = sorted(G.luma(cv.pal[i]) for i in src)
            med = ls[len(ls) // 2]
            tol = max(10, 2.5 * sorted(abs(l - med) for l in ls)[len(ls) // 2])
            src = [i for i in src if abs(G.luma(cv.pal[i]) - med) <= tol]
        if len(src) < 8:
            src = []
        near = [rowmed[yy] for yy in sorted(rowmed, key=lambda yy: abs(yy - y))[:1]]
        for x in range(mx0, mx1 + 1):
            if not cv.get(x, y)[3]:
                continue
            if src:
                cv.put(x, y, rnd.choice(src))
            elif near and grain:
                g = rnd.choice(grain)
                cv.put(x, y, cv.index([near[0][k] + g[k] for k in range(3)]))


def retext(cv, text, boxes, mode='auto', sens=24, grow=2, hue=None, hue_min=48, cap=None, capr=0.62, family='serif',
           under='shadow', sdx=1, sdy=1, colour=None, rim=None, wrap=None, min_px=8, center='glyph',
           erase='rows', pad=(4, 2), area='glyph', text_shrink=None, rowclean=False, tbox=None, glow=None,
           tile=None, rotate=False, bg=None, rimw=2, grect=None, halo=3, ocol=None, ow=1):
    """One button in its states (boxes = the same lettering area in each state image): erase the old
    lettering and draw text in each state's own colours. The erase rectangle = the union of the
    glyph boxes found in all states (+pad), so a state where the detection misses strokes is still
    cleared; the text is laid out once (same size in every state), centred on the box, following
    the old glyph's shift by up to 1 px (center 'glyph': pressed states). under: 'shadow' (rim
    colour offset sdx, sdy), 'ring' or None. cap = max cap height (default 0.62 x the old glyph
    height). wrap: allow two lines (default: when the box is at least 30 px high). area 'box': erase
    the whole box instead of the old glyph's columns. text_shrink = (fx, fy): the text goes into the
    box's opaque area shrunk by these fractions (round buttons). rotate: the text turned 90 degrees
    clockwise (reads top to bottom: narrow vertical tabs). colour / rim / ocol may be lists: one per
    state (box)."""
    per = lambda v, k: v[k] if isinstance(v, list) else v
    tboxes = [opaque_box(cv, b, text_shrink) for b in boxes] if text_shrink else \
        (list(tbox) if isinstance(tbox, list) else [tbox] * len(boxes)) if tbox else boxes
    # mode 'each': light or dark lettering decided per state (dim states with inverted colours)
    modes = [guess_mode(cv, b) for b in boxes] if mode == 'each' else \
        [guess_mode(cv, boxes[0]) if mode == 'auto' else mode] * len(boxes)
    found = []
    for box, mode in zip(boxes, modes):     # 1st pass: the glyph box (median over the states)
        x0, y0, x1, y1 = box
        try:
            mask, glyph, fill, rimc = find_glyph(cv, box, mode, sens * 2 // 3, grow, hue, hue_min)
        except ValueError:
            found.append(None)
            continue
        g = (min(x for x, _ in glyph) - x0, min(y for _, y in glyph) - y0,
             max(x for x, _ in glyph) - x0, max(y for _, y in glyph) - y0)
        found.append((g, mask, fill, rimc))
    ok = [f for f in found if f]
    if not ok:
        raise ValueError('no glyph in %r' % (boxes[0],))
    u = tuple(sorted(f[0][k] for f in ok)[len(ok) // 2] for k in range(4))     # median glyph box
    hs = sorted(f[0][3] - f[0][1] + 1 for f in ok)
    gh = hs[len(hs) // 2]
    if cap is None:
        cap = max(7, round(gh * capr))
    sw = 1 if under else 0
    bw = min(b[2] - b[0] for b in tboxes) + 1 - sw
    bh = min(b[3] - b[1] for b in tboxes) + 1 - sw
    if text and rotate:
        im, ibox = render(text, bh, bw, cap, family, wrap=bw >= 30 if wrap is None else wrap, min_px=min_px)
        im = im.rotate(-90, expand=True)
        ibox = bb = im.getbbox() or (0, 0, 1, 1)
    elif text:
        im, ibox = render(text, bw, bh, cap, family, wrap=bh >= 30 if wrap is None else wrap, min_px=min_px)
        bb = im.getbbox() or (0, 0, 1, 1)
    mid = sorted(((f[0][0] + f[0][2]), (f[0][1] + f[0][3])) for f in ok)[len(ok) // 2]
    for k, box in enumerate(boxes):     # 2nd pass: each state's colours, inside the median glyph box
        x0, y0, x1, y1 = box
        sub = (max(x0, x0 + u[0] - 1), max(y0, y0 + u[1] - 1), min(x1, x0 + u[2] + 1), min(y1, y0 + u[3] + 1))
        try:
            m2, g2, f2, r2 = find_glyph(cv, box, modes[k], sens, grow, hue, hue_min, within=sub)
            g = found[k][0] if found[k] else (u[0], u[1], u[2], u[3])
            found[k] = (g, m2 | (found[k][1] if found[k] else set()), f2, r2 or (found[k][3] if found[k] else None))
        except ValueError:
            pass
    ok = [f for f in found if f]
    smask = None
    for si, (box, f, tbox) in enumerate(zip(boxes, found, tboxes)):
        x0, y0, x1, y1 = box
        gx2 = 2 * x0 + u[0] + u[2] + 1          # old glyph's centre x (doubled)
        rect = (x0 + u[0] - pad[0], y0 + u[1] - pad[1], x0 + u[2] + pad[0], y0 + u[3] + pad[1])
        if area == 'box':           # erase the whole box (lettering + ornaments in it)
            rect = box
        if grect:                   # fixed erase rect, relative to the box (detection unreliable)
            rect = (x0 + grect[0], y0 + grect[1], x0 + grect[2], y0 + grect[3])
        if erase == 'rows':         # full box height: strokes the detection missed are cleared too
            rowfill(cv, box, (rect[0], y0, rect[2], y1), f[1] if f else (), clean=rowclean)
        elif erase == 'clear':      # lettering on transparency: clear the box
            for y in range(y0, y1 + 1):
                for x in range(x0, x1 + 1):
                    cv.put(x, y, 0)
        elif erase == 'strokes':
            k = boxes.index(box)
            if k == 3 and smask:    # dim state: the normal state's pose
                dx, dy = box[0] - boxes[0][0], box[1] - boxes[0][1]
                strokefill(cv, box, rect, mask={(x + dx, y + dy) for x, y in smask})
            else:
                m = strokefill(cv, box, rect)
                if k == 0:
                    smask = m
        elif erase == 'smooth':
            smoothfill(cv, box, rect, f[1] if f else ())
        elif erase == 'flat':       # each row = the median colour of its pixels outside the glyph mask
            m = f[1] if f else set()
            allp = sorted((cv.get(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1) if (x, y) not in m), key=G.luma)
            for y in range(y0, y1 + 1):
                row = sorted((cv.get(x, y) for x in range(x0, x1 + 1) if (x, y) not in m), key=G.luma)
                c = row[len(row) // 2] if len(row) >= 3 else allp[len(allp) // 2]
                for x in range(x0, x1 + 1):
                    cv.put(x, y, cv.index(c))
        elif erase == 'tile':       # the box gets the plate texture of columns tile[0]..tile[1] (same rows)
            tw = tile[1] - tile[0] + 1
            for y in range(y0, y1 + 1):
                for x in range(x0, x1 + 1):
                    cv.put(x, y, cv.idx(tile[0] + (x - x0) % tw, y))
        elif erase == 'mirror':     # textured plates: the glyph columns = the plate beside them, mirrored
            r0, r1 = max(x0, rect[0]), min(x1, rect[2])  # (left half from the left, right half from the right)
            mid_ = (r0 + r1) / 2
            ry0, ry1 = max(y0, rect[1]), min(y1, rect[3])
            plate = [cv.get(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)
                     if cv.get(x, y)[3] and not (r0 <= x <= r1 and ry0 <= y <= ry1)]
            medc = [sorted(c[k] for c in plate)[len(plate) // 2] for k in range(3)]
            dist = lambda c: sum((c[k] - medc[k]) ** 2 for k in range(3)) ** 0.5
            dth = sorted(dist(c) for c in plate)[len(plate) * 4 // 5]
            W = r1 - r0 + 1
            for y in range(ry0, ry1 + 1):    # sources off the plate (rim, frame) are skipped
                for x in range(r0, r1 + 1):
                    a, b = r0 - 1 - (x - r0), r1 + 1 + (r1 - x)
                    cand = ([a, b] if x <= mid_ else [b, a]) + [x - W, x + W, (a + r0) // 2, (b + r1) // 2]
                    for sx in cand:
                        if 0 <= sx < cv.w and not r0 <= sx <= r1 and cv.get(sx, y)[3] and dist(cv.get(sx, y)) <= dth:
                            cv.put(x, y, cv.idx(sx, y))
                            break
        elif erase == 'speckle':    # mottled plates: rect filled with random plate pixels of this box
            r = (max(x0, rect[0]), max(y0, rect[1]), min(x1, rect[2]), min(y1, rect[3]))
            plate = [cv.idx(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)
                     if cv.get(x, y)[3] and not (r[0] <= x <= r[2] and r[1] <= y <= r[3])]
            cols = [cv.get(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)
                    if cv.get(x, y)[3] and not (r[0] <= x <= r[2] and r[1] <= y <= r[3])]
            medc = [sorted(c[q] for c in cols)[len(cols) // 2] for q in range(3)]
            dist = [sum((c[q] - medc[q]) ** 2 for q in range(3)) ** 0.5 for c in cols]
            dth = sorted(dist)[len(dist) * 3 // 4]
            pool = [i for i, d in zip(plate, dist) if d <= dth]
            rnd = random.Random(x0 * 7919 + y0)
            for y in range(r[1], r[3] + 1):
                for x in range(r[0], r[2] + 1):
                    cv.put(x, y, rnd.choice(pool))
        elif erase == 'common':     # the box filled with its most frequent colour (flat marker tiles)
            c = collections.Counter(cv.idx(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)).most_common(1)[0][0]
            for y in range(y0, y1 + 1):
                for x in range(x0, x1 + 1):
                    cv.put(x, y, c)
        elif erase == 'solid':      # the box filled with colour bg (redrawn tiles)
            for y in range(y0, y1 + 1):
                for x in range(x0, x1 + 1):
                    cv.put(x, y, cv.index(bg))
        elif erase == 'disc':
            discfill(cv, box)
        elif erase == 'halo':       # white glyphs on a black glow: the glyphs + halo px filled with the glow
            k = boxes.index(box)    # colour; every state uses the normal state's mask (same pose)
            if k == 0 or smask is None:
                m = {(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)
                     if cv.get(x, y)[3] and min(cv.get(x, y)[:3]) >= 150 and
                     max(cv.get(x, y)[:3]) - min(cv.get(x, y)[:3]) < 48}
                smask = {(x + dx - x0, y + dy - y0) for x, y in m for dx in range(-halo, halo + 1)
                         for dy in range(-halo, halo + 1) if dx * dx + dy * dy <= halo * halo}
            pts = [(x0 + x, y0 + y) for x, y in smask if x0 <= x0 + x <= x1 and y0 <= y0 + y <= y1
                   and cv.get(x0 + x, y0 + y)[3]]
            lit = sorted((cv.get(*q) for q in pts), key=G.luma)[-max(1, len(pts) // 12):]
            hfill = tuple(sorted(d[ch] for d in lit)[len(lit) // 2] for ch in range(3))
            dark = sorted((cv.get(*q) for q in pts), key=G.luma)[:max(1, len(pts) // 6)]
            c = [sorted(d[ch] for d in dark)[len(dark) // 2] for ch in range(3)]
            for q in pts:
                cv.put(q[0], q[1], cv.index(c))
        elif erase == 'rect':       # inpaint the glyph rectangle from its surroundings
            r = (max(x0, rect[0]), max(y0, rect[1]), min(x1, rect[2]), min(y1, rect[3]))
            G.erase(cv, (x0 - 3, y0 - 3, x1 + 3, y1 + 3), {(x, y) for y in range(r[1], r[3] + 1)
                                                         for x in range(r[0], r[2] + 1) if cv.get(x, y)[3]})
        else:
            G.erase(cv, box, {p for p in f[1] if cv.get(*p)[3]} if f else set())
        if not text:
            continue
        box = tbox
        x0, y0, x1, y1 = box
        fill, rimc = (f[2], f[3]) if f else (ok[0][2], ok[0][3])
        if erase == 'halo':
            fill = hfill
        k = si
        fill, rimc = per(colour, k) or fill, per(rim, k) or rimc
        cx2, cy2 = x0 + x1 + 1, y0 + y1 + 1
        if center == 'old':         # on the old glyph's centre (then kept inside tbox below)
            cx2 = gx2
        if center == 'glyph' and f:
            cx2 += max(-2, min(2, f[0][0] + f[0][2] - mid[0]))
            cy2 += max(-2, min(2, f[0][1] + f[0][3] - mid[1]))
        if center == 'left':        # ink starts at the text box's left edge
            cx2 = 2 * (x0 - bb[0]) + im.width
        left = (cx2 - im.width) // 2 + bb[0]
        if left < x0:
            cx2 += 2 * (x0 - left)
        elif left + bb[2] - bb[0] - 1 + sw > x1:
            cx2 -= 2 * (left + bb[2] - bb[0] - 1 + sw - x1)
        if under == 'logo':
            logo(cv, box, im, ibox, cx2, cy2, fill, rimc, glow or 0, rimw, per(ocol, k), ow)
            continue
        stamp(cv, box, im, ibox, cx2, cy2, fill, shadow=rimc if under == 'shadow' else None, sdx=sdx, sdy=sdy,
              ring=rimc if under == 'ring' else None, glow=(rimc, glow) if glow and rimc else None)




# ---------------------------------------------------------------- spots (VIII)

COLS = {}           # columns (button states) per NAME or NAME.entry
INSET = {}          # (left, top, right, bottom) inset of each cell
OPTS = {}           # retext options per NAME or NAME.entry
ITEMS = {}          # NAME.entry -> list of rows, each a list of cell dicts (box + options)
LABELS = {}         # NAME.entry -> options for free-standing labels (labels())
LABEL_ROW = {}      # (NAME.entry, row) -> options for one label
SPLIT = {}          # (NAME.entry, cluster) -> n labels in one cluster
# G_STRCMD: main-screen command group plaques (0-6: normal at x 7-99, dim copy at 295-383; 7-20: wide
# single plaques 160x48), the text right of the knot ornament
_GROUP = dict(mode='light', cap=11, min_px=7, center='box', wrap=False, family='serif', rowclean=True, pad=(3, 2))
ITEMS.update({'STRCMD.%d' % i: [[dict(_GROUP, box=(37, 9, 98, 38)), dict(_GROUP, box=(325, 9, 382, 38))]] for i in range(7)})
ITEMS.update({'STRCMD.%d' % i: [[dict(_GROUP, box=(37, 9, 156, 38))]] for i in range(7, 21)})
# G_STRCMD 28-62: action buttons 224x30 = 4 states of 56 px [normal | pressed | (empty) | dim]
COLS.update({'STRCMD.%d' % i: 4 for i in range(28, 63)})
INSET.update({'STRCMD.%d' % i: (3, 3, 3, 3) for i in range(28, 63)})
OPTS.update({'STRCMD.%d' % i: dict(mode='light', cap=8, min_px=6, center='glyph', family='sans', rowclean=True) for i in range(28, 63)})


def strip(x0, step, n, w, y0, y1, inset=(0, 0, 0, 0), **o):
    """One row of n state cells: cell k = x0 + k*step .. + w - 1, y0..y1, inset (l, t, r, b)."""
    l, t, r, b = inset
    return [dict(o, box=(x0 + k * step + l, y0 + t, x0 + k * step + w - 1 - r, y1 - b)) for k in range(n)]


# G_MAIN 7-8, 18-40: list window titles, 92x64 = 2 states stacked (grey / gold)
_TITLE = dict(mode='light', cap=10, min_px=7, center='box', wrap=False, family='serif', rowclean=True, pad=(3, 2))
ITEMS.update({'MAIN.%d' % i: [[dict(_TITLE, box=(3, 4, 88, 28)), dict(_TITLE, box=(3, 36, 88, 60))]]
              for i in (7, 8) + tuple(range(18, 41))})
# G_MAIN 5/6: 取消全部 / 選擇全部, 4 states of 72 px (third empty)
_PILL = dict(mode='light', cap=9, min_px=6, center='glyph', wrap=False, family='sans', rowclean=True, pad=(6, 2))
ITEMS.update({'MAIN.%d' % i: [[dict(_PILL, box=b, erase='flat', tbox=(b[0] + 2, 6, b[2] - 2, 25)) for b in ((1, 2, 73, 29), (76, 2, 148, 29), (220, 2, 287, 29))]]
              for i in (5, 6)})
# G_MAIN 331-361: main-screen pill buttons, 4 states (82 px, or 129 px for the wide ones)
ITEMS.update({'MAIN.%d' % i: [strip(4, 84, 4, 80, 0, 31, (5, 6, 3, 6), **_PILL)]
              for i in (331, 332, 333) + tuple(range(344, 347)) + tuple(range(350, 358)) + (359, 360, 361)})
ITEMS.update({'MAIN.%d' % i: [strip(4, 132, 4, 128, 0, 31, (6, 6, 4, 6), **_PILL)] for i in (347, 348, 349, 358)})
# G_MAIN 334-342: round seals (2 glyphs stacked), 4 states of 36 px
_SEAL = dict(mode='light', cap=7, min_px=5, center='box', wrap=True, family='sans', area='box', erase='disc',
             under='ring', text_shrink=(0.1, 0.18))
ITEMS.update({'MAIN.%d' % i: [strip(4, 36, 4, 32, 0, 35, **_SEAL)] for i in range(334, 343)})
# G_MAIN 363-379: vertical date glyph tiles on transparency (32 x 16..31): cleared and redrawn
_DATEG = dict(mode='light', center='box', wrap=False, family='serif', erase='clear', under='shadow', min_px=6)
_DH = {363: 24, 364: 16, 365: 21, 366: 24, 367: 20, 368: 24, 369: 24, 370: 25, 371: 20, 372: 26, 373: 26,
       374: 31, 375: 30, 376: 29, 377: 30, 378: 28, 379: 29}
ITEMS.update({'MAIN.%d' % i: [[dict(_DATEG, box=(0, 0, 31, h - 1), tbox=(1, 1, 30, h - 2),
                                     cap=min(13, h - 5) if i < 374 else 9 if i > 375 else 14)]] for i, h in _DH.items()})
# G_MAIN 66: map legend 道路種類 / 通常 河川 山岳 (white pixel font with a black outline on a dark box)
_LEG = dict(mode='light', cap=7, min_px=5, center='box', wrap=False, family='sans', under='ring', erase='flat',
            area='box', colour=(248, 248, 248), rim=(0, 0, 0))
ITEMS['MAIN.66'] = [[dict(_LEG, box=(34, 2, 92, 16))], [dict(_LEG, box=(63, 19, 92, 31))],
                    [dict(_LEG, box=(63, 32, 92, 43))], [dict(_LEG, box=(63, 44, 92, 57))]]
# G_MAIN 63: map hover tag 州域 (orange pixel glyphs on a dark box, left of the province name)
ITEMS['MAIN.63'] = [[dict(_LEG, erase='common', colour=(248, 160, 16), cap=8, box=(1, 2, 38, 21))]]
# SELGAME 1-3: start dialog buttons 全螢幕表示 / 視窗表示 / 啟動中止 (BMPs after the picture in SELGAME.S8,
# 768x32 = 4 states of 192 px, third empty; cream serif lettering on a textured plate)
_SELB = dict(mode='each', cap=12, min_px=8, center='glyph', wrap=False, family='serif', erase='speckle', pad=(4, 2))
ITEMS.update({'SELGAME.%d' % i: [[dict(_SELB, box=(x + 8, 4, x + 183, 27)) for x in (0, 192, 576)]]
              for i in (1, 2, 3)})
# G_MAIN 321: status panel labels (white lettering left of the fields)
_STAT = dict(mode='light', cap=9, min_px=6, center='box', wrap=False, family='sans', rowclean=True, pad=(2, 1),
             under='ring')
_STAT_BOX = [(103, 4, 135, 24), (210, 4, 245, 24), (324, 3, 361, 23), (439, 4, 473, 24),
             (102, 26, 135, 45), (210, 26, 245, 45), (326, 25, 360, 45), (440, 27, 474, 45),
             (102, 56, 137, 75), (209, 57, 244, 75), (310, 56, 344, 75), (408, 56, 443, 75),
             (104, 78, 139, 97), (210, 78, 243, 97), (310, 78, 344, 97), (407, 78, 444, 97), (474, 78, 495, 97)]
ITEMS['MAIN.321'] = [[dict(_STAT, box=b)] for b in _STAT_BOX]
_LABEL = dict(center='box', mode='light', wrap=False, min_px=7, area='glyph', widen=(2, 2), minw=160, pad=(4, 2), cap=10,
              vpad=(5, 6), glow=0.6, rowclean=True)

# G_MAINDY 1848-1863 / 1864-1879: province names on the map (vertical glyph pairs with a soft brown
# shadow on transparency, 2 sets): cleared, the English written turned 90 degrees (reads top to
# bottom) in the old glyph colour with a dark rim and halo
_PROV_SIZE = [(96, 148), (84, 124), (76, 96), (64, 96), (56, 108), (52, 100), (80, 112), (68, 108), (64, 112),
              (72, 156), (84, 136), (96, 148), (60, 112), (104, 148), (72, 140), (76, 164)]
for _k, (_w, _h) in enumerate(_PROV_SIZE):
    for _base in (1848, 1864):
        ITEMS['MAINDY.%d' % (_base + _k)] = [[dict(box=(0, 0, _w - 1, _h - 1), tbox=(4, 4, _w - 5, _h - 5),
                                                  mode='light', erase='clear', rotate=True, under='logo', glow=0.7, rimw=1,
                                                  rim=(48, 32, 24), family='serif', cap=min(20, round(_w * 0.4)), wrap=False,
                                                  center='box', min_px=8, sens=40)]]


# G_MAINDY 2140-2179: info / edit windows (panel with the title dim in its top band + a 40 px banner
# strip with the title bright): labels = light grey lettering inside the frame; the title lies between
# the two red jewels of the top band (x = their inner edges -/+ 20) -> the last row of the panel,
# row 0 of the banner.
_WIN_JEWELS = {2140: (190, 319), 2142: (66, 195), 2144: (35, 179), 2146: (99, 243), 2148: (90, 219),
               2150: (270, 399), 2152: (98, 227), 2154: (202, 331), 2156: (214, 343), 2164: (88, 181),
               2166: (258, 387), 2168: (240, 369), 2170: (106, 235), 2172: (264, 393), 2175: (95, 188),
               2176: (329, 424), 2178: (140, 273)}
_WIN_PAIR = {2140: 2141, 2142: 2143, 2144: 2145, 2146: 2147, 2148: 2149, 2150: 2151, 2152: 2153, 2154: 2155,
             2156: 2157, 2164: 2165, 2166: 2167, 2168: 2169, 2170: 2171, 2172: 2173, 2175: 2174, 2176: 2177,
             2178: 2179}
_WTITLE = dict(mode='light', cap=11, min_px=8, center='box', wrap=False, family='serif', rowclean=True, pad=(3, 2),
               sens=16)


def _wgrey(r, g, b):
    return min(r, g, b) >= 176 and max(r, g, b) - min(r, g, b) < 40


for _p, _b in _WIN_PAIR.items():
    _j = _WIN_JEWELS[_p]
    _t = dict(_WTITLE, box=(_j[0] + 18, 6, _j[1] - 18, 35))
    LABELS['MAINDY.%d' % _p] = dict(region=(12, 42, -14, -30), lit=_wgrey, minw=0, widen=(40, 120), asym=True, cap=9, family='sans',
                                       fields=True, center='old',
                                       colour=(232, 232, 224),
                                       extra=[_t])
    ITEMS['MAINDY.%d' % _b] = [[_t]]
LABEL_ROW[('MAINDY.2172', 16)] = dict(box=(423, 206, 474, 226))
# 2158 2160-2163: one-label strips laid over a window row (官爵 特權 階級 親密 官爵)
LABELS.update({'MAINDY.%d' % i: dict(lit=_wgrey, minw=0, widen=(4, 40), asym=True, cap=9, family='sans', fields=True,
                                     center='old', colour=(232, 232, 224)) for i in (2158, 2160, 2161, 2162, 2163)})
# G_STRCMD 467-481: oval buttons, 4 states [normal | pressed | (empty) | dim] of 64 px (481: 72 px)
COLS.update({'STRCMD.%d' % i: 4 for i in range(467, 482)})
INSET.update({'STRCMD.%d' % i: (9, 6, 9, 6) for i in range(467, 482)})
OPTS.update({'STRCMD.%d' % i: dict(mode='light', cap=9, min_px=6, center='glyph', family='sans', rowclean=True,
                                    wrap=False, under='ring', pad=(3, 2)) for i in range(467, 482)})
# G_STRCMD 232 / 233: the proposal scroll's 拒絕 / 同意 ovals (red, 4 states of 84 x 42)
COLS.update({'STRCMD.232': 4, 'STRCMD.233': 4})
INSET.update({'STRCMD.232': (11, 8, 11, 8), 'STRCMD.233': (11, 8, 11, 8)})
OPTS.update({'STRCMD.%d' % i: dict(OPTS['STRCMD.467'], cap=11) for i in (232, 233)})
# G_STRCMD 234-367: tab / label buttons, 4 states [normal | pressed | (empty) | dim]; 256-261 with a
# check box at the left; 360-367 only 2 states. 374-419: skill / tactic tiles, 2 states [lit | dim].
_TAB = dict(mode='light', cap=8, min_px=6, center='glyph', family='sans', wrap=False, pad=(2, 1), area='box',
            erase='flat')
for _i in range(234, 368):
    COLS['STRCMD.%d' % _i] = 4
    INSET['STRCMD.%d' % _i] = (16, 3, 0, 3) if 256 <= _i <= 261 else \
        (3, 3, 0, 3) if _i in (248, 249, 250, 254) else (3, 3, 1, 3)
    OPTS['STRCMD.%d' % _i] = _TAB
for _i in range(374, 420):
    COLS['STRCMD.%d' % _i] = 2
    INSET['STRCMD.%d' % _i] = (3, 3, 0, 3) if _i < 400 else (3, 3, 1, 3)
    OPTS['STRCMD.%d' % _i] = dict(_TAB, cap=7)
# 420-426: battle side banners (攻擊方/防守方 正規軍 支援軍 增援軍, 聯合作戰), one cell
for _i in range(420, 427):
    ITEMS['STRCMD.%d' % _i] = [[dict(_TAB, cap=8,
                                     box=(3, 1, 59, 18) if _i == 426 else (3, 1, 148, 18))]]
# 192-228: command dialog title strips (title on the dark band between two flower ornaments)
_CBAND = {200: (98, 164), 201: (98, 164), 202: (327, 432), 203: (228, 333), 212: (186, 253), 213: (186, 253),
          214: (59, 164), 215: (59, 164), 216: (59, 164), 220: (98, 164), 222: (166, 274), 223: (59, 164),
          224: (98, 164), 226: (59, 164), 227: (86, 152)}
for _i in range(192, 229):
    _b = _CBAND.get(_i, (78, 145))
    ITEMS['STRCMD.%d' % _i] = [[dict(mode='light', cap=11 if _i != 202 else 8, min_px=7, center='box', wrap=False,
                                     family='serif', rowclean=True, pad=(3, 2), box=(_b[0], 5, _b[1], 34))]]
# 149-191: command dialog panels (dark green, light labels); the title on the top band = the matching
# strip's band (_CPAIR panel -> strip), redrawn in the panel's own (dim) colours as the last row
_CPAIR = {**{a: a + 42 for a in range(150, 158)}, 159: 200, 160: 201, 161: 202, 162: 203,
          **{a: a + 41 for a in range(163, 183)}, 185: 224, 186: 225, 187: 226, 188: 227, 189: 228, 191: 228}
for _i in range(149, 192):
    _o = dict(lit=_wgrey, minw=0, widen=(40, 120), asym=True, cap=9, family='sans', fields=True, center='old')
    if _i in _CPAIR:
        _b = _CBAND.get(_CPAIR[_i], (78, 145))
        _o['extra'] = [dict(mode='light', cap=11 if _i != 161 else 8, min_px=7, center='box', wrap=False,
                            family='serif', rowclean=True, pad=(3, 2), sens=12, box=(_b[0], 5, _b[1], 34))]
    LABELS['STRCMD.%d' % _i] = _o
SPLIT.update({('STRCMD.158', 3): 4, ('STRCMD.158', 4): 2, ('STRCMD.181', 1): 4, ('STRCMD.181', 7): 5,
              ('STRCMD.181', 8): 3, ('STRCMD.182', 5): 2, ('STRCMD.183', 1): 2, ('STRCMD.183', 6): 3,
              ('STRCMD.184', 1): 2, ('STRCMD.184', 7): 2})
for _i in range(396, 400):      # hidden skills: the dim state reads ?? (kept)
    ITEMS['STRCMD.%d' % _i] = [[dict(_TAB, cap=7, box=(3, 3, 39, 20))]]
# G_PSCMD 576/577: map window (same style), 452-470: its toggle buttons (4 states of 72; 462-470 an icon
# at the left)
_t = dict(_WTITLE, box=(259 + 18, 6, 354 - 18, 35))
LABELS['PSCMD.576'] = dict(LABELS['MAINDY.2156'], extra=[_t])
ITEMS['PSCMD.577'] = [[_t]]
for _i in range(452, 471):
    COLS['PSCMD.%d' % _i] = 4
    INSET['PSCMD.%d' % _i] = (24, 3, 1, 3) if _i >= 462 else (3, 3, 1, 3)
    OPTS['PSCMD.%d' % _i] = _TAB
# G_PSCMD 408-418: city view building seals (2 glyphs stacked on transparency), 4 states side by side
# [gold | grey | lit (blue glow) | dark]: cleared, the English turned 90 degrees in each state's colours
_SEALW = {408: 32, 409: 28, 410: 36, 411: 32, 412: 32, 413: 32, 414: 32, 415: 32, 416: 28, 417: 36, 418: 36}
_SEALC = dict(mode='each', erase='clear', rotate=True, under='logo', rimw=1, ow=1, family='sans', wrap=None,
              center='box', min_px=7, sens=40,
              colour=[(248, 248, 208), (128, 152, 168), (248, 248, 248), (48, 48, 48)],
              rim=[(104, 24, 0), (16, 16, 16), (0, 0, 32), (168, 160, 168)],
              ocol=[(128, 128, 128), (152, 152, 152), (152, 232, 248), (128, 128, 128)])
for _i, _w in _SEALW.items():
    _h = {409: 52, 410: 60, 411: 56, 416: 48, 417: 64, 418: 60}.get(_i, 52)
    ITEMS['PSCMD.%d' % _i] = [[dict(_SEALC, box=(k * _w, 0, k * _w + _w - 1, _h - 1), cap=min(12, _w // 3),
                                    tbox=(k * _w + 3, 2, k * _w + _w - 4, _h - 3)) for k in range(4)]]
# 419-445: city command octagons (2 glyphs stacked on a purple plate), 4 slots of 40
# [normal | pressed | (empty) | dim]: English turned 90 degrees
for _i in range(419, 446):
    COLS['PSCMD.%d' % _i] = 4
    INSET['PSCMD.%d' % _i] = (5, 4, 6, 5)
    OPTS['PSCMD.%d' % _i] = dict(mode='dark', cap=10, min_px=6, center='box', family='sans', rotate=True,
                                 wrap=False, under='ring', area='box', erase='speckle', grect=(2, 0, 27, 42),
                                 colour=[(248, 240, 248), (232, 224, 232), (184, 176, 184)],
                                 rim=[(40, 8, 48), (40, 8, 48), (24, 24, 24)])
# G_PSCMD 499-581: city command windows (wooden panel + 40 px banner strip; 535-540 share banner 541):
# labels light grey as in the info windows; the title on the dark band between the two blue clouds
# (_PS_BAND: band of the banner) -> the panel's last row, row 0 of the banner
_PS_BAND = {500: (104, 186), 502: (68, 150), 504: (104, 186), 506: (108, 190), 508: (192, 274), 510: (104, 186),
            512: (104, 186), 514: (108, 190), 516: (104, 186), 518: (296, 378), 520: (192, 274), 522: (104, 186),
            524: (108, 190), 526: (104, 186), 528: (108, 190), 530: (88, 170), 532: (180, 262), 541: (72, 154),
            543: (176, 258), 545: (252, 334), 547: (104, 186), 549: (104, 186), 551: (256, 338), 553: (104, 186),
            555: (104, 186), 557: (108, 190), 559: (169, 296), 561: (84, 166), 563: (227, 357), 565: (100, 182),
            567: (256, 338), 569: (122, 204), 571: (72, 154), 573: (168, 250), 579: (101, 253), 581: (176, 288)}
_PS_PAIR = {**{a: a + 1 for a in range(499, 533, 2)}, **{a: 541 for a in range(535, 541)},
            **{a: a + 1 for a in range(542, 573, 2)}, 578: 579, 580: 581}
for _p, _b in _PS_PAIR.items():
    _j = _PS_BAND[_b]
    _t = dict(_WTITLE, box=(_j[0] + 3, 12, _j[1] - 3, 38), sens=12)
    LABELS['PSCMD.%d' % _p] = dict(region=(12, 42, -14, -30), lit=_wgrey, minw=0, widen=(40, 120), asym=True, cap=9,
                                   family='sans', fields=True, center='old', colour=(232, 232, 224), extra=[_t])
    ITEMS['PSCMD.%d' % _b] = [[_t]]
SPLIT[('PSCMD.568', 1)] = 2
# 533: item slots laid over the Buy window (3 x 買價)
LABELS['PSCMD.533'] = dict(lit=_wgrey, minw=0, widen=(40, 120), asym=True, cap=9, family='sans', fields=True,
                           center='old', colour=(232, 232, 224))
# one-glyph icon tiles: PSCMD 451 行 (action points, red square in the command windows), 
# STRCMD 446 商 (merchant in the city, status panel)
ITEMS['PSCMD.451'] = [[dict(box=(3, 3, 20, 20), bgpt='common', cap=8, min_px=5)]]
# STRCMD 368 參 / 369 總: Adviser / Commander marks (March Setup "Battles" column)
ITEMS['STRCMD.368'] = [[dict(box=(3, 3, 20, 20), bgpt='common', cap=10, min_px=6)]]
ITEMS['STRCMD.369'] = [[dict(box=(3, 3, 20, 20), bgpt='common', cap=10, min_px=6)]]
# STRCMD 449-452: 16 px marks on the save slot panels 447 / 448 (0x63cc8f: 初 / 上 = Beginner / Advanced,
# 假 / 史 = Fictional / Historical); 370-373: round marks beside the portrait (0x520ad6): 行 AP, then 戰 strategy
# points (default) / 金 gold / 特 privilege
for _i in range(449, 453):
    ITEMS['STRCMD.%d' % _i] = [[dict(box=(1, 1, 14, 14), bgpt=(14, 8), cap=10, min_px=6)]]
for _i in range(370, 374):
    ITEMS['STRCMD.%d' % _i] = [[dict(box=(3, 4, 15, 14), bgpt=(9, 15), cap=8, min_px=5)]]
ITEMS['STRCMD.446'] = [[dict(box=(4, 9, 19, 20), bgpt=(5, 10), cap=8, min_px=5)]]
# G_MAINDY 1889: date strip 年 月 (gold glyphs with a dark rim on transparency)
ITEMS['MAINDY.1889'] = [[dict(box=b, mode='light', erase='clear', under='logo', rimw=1, family='serif', cap=12,
                              min_px=7, center='box', wrap=False, sens=40)] for b in ((42, 1, 74, 30), (95, 1, 120, 30))]
# G_PSCMD 446-450: small city-view labels 開墾 商業 技術 修補 治安 (white on a black 28x16 tile)
for _i in range(446, 451):
    ITEMS['PSCMD.%d' % _i] = [[dict(_LEG, box=(0, 0, 27, 15), tbox=(1, 2, 26, 13), min_px=5, cap=7)]]
LABEL_ROW.update({('PSCMD.578', 2): dict(box=(91, 79, 122, 96)), ('PSCMD.578', 3): dict(box=(157, 79, 188, 97))})
SPLIT.update({('MAINDY.2156', 12): 2, ('MAINDY.2156', 32): 4, ('MAINDY.2154', 22): 4})

# G_MAIN 50 / 51: message box 否 / 可 ovals, 4 slots of 120 (2 used: normal, pressed)
_OVAL = dict(mode='light', cap=12, min_px=7, center='glyph', family='serif', rowclean=True, wrap=False,
             under='ring', pad=(3, 2))
for _i in (50, 51):
    COLS['MAIN.%d' % _i] = 4
    INSET['MAIN.%d' % _i] = (28, 8, 28, 8)
    OPTS['MAIN.%d' % _i] = dict(_OVAL, erase='mirror', grect=(12, 1, 52, 36), center='box', cap=16,
                                colour=(244, 244, 236), rim=(20, 20, 16))
# G_MAIN 65: corps colour legend 第1軍團 .. 第8軍團 (2 columns of 4, white pixel font on dark)
ITEMS['MAIN.65'] = [[dict(_LEG, box=(x0, y0, x1, y1))] for x0, x1 in ((20, 66), (81, 126))
                    for y0, y1 in ((1, 13), (14, 28), (28, 42), (42, 54))]
# G_MAINDY 1716-1719: 中止 / 決定 ovals (setup screens), 4 slots of 64 [normal | pressed | - | dim]
for _i in range(1716, 1720):
    COLS['MAINDY.%d' % _i] = 4
    INSET['MAINDY.%d' % _i] = (9, 6, 9, 6) if _i < 1718 else (9, 5, 9, 5)
    OPTS['MAINDY.%d' % _i] = dict(_OVAL, cap=9, min_px=6, family='sans')
# 1700 / 1701: grey ovals (? 決定 中止 / 中止) baked on a background crop
_GOV = dict(_OVAL, cap=10, min_px=6, family='sans', center='box')
ITEMS['MAINDY.1700'] = [[dict(_GOV, box=(57, 9, 108, 26))], [dict(_GOV, box=(129, 9, 179, 26))]]
ITEMS['MAINDY.1701'] = [[dict(_GOV, box=(56, 9, 107, 26))]]
# ENVBACKB / ENVBACKS: game settings screen (BMP): labels (light grey serif on the dark panel, left
# aligned), the title (gold, top tab) and the baked dim buttons (76 x 26, the game draws the lit
# states from G_MAINDY over them)
_ENVL = dict(mode='light', cap=11, min_px=7, center='left', family='serif', wrap=False, rowclean=True, pad=(3, 2))
_ENVB = dict(_TAB, cap=9)


# G_INIT 17-28: start menu / PK sub menu round plaques, 4 slots [normal | pressed | (empty) | dim]; the
# white glyphs (dark glow round them, lattice behind) filled with the glow colour, English in two lines
_INITW = {17: 512, 18: 416, 19: 352, 20: 368, 21: 496, 22: 480, 23: 480, 24: 464, 25: 432, 26: 480, 27: 512,
          28: 384}
_INITH = {17: 132, 18: 100, 19: 96, 20: 92, 21: 124, 22: 122, 23: 116, 24: 112, 25: 110, 26: 118, 27: 124,
          28: 94}
_PLAQ = dict(mode='light', min_px=7, center='box', wrap=True, family='serif', erase='halo', under='ring',
             glow=0.8, pad=(3, 3), sens=30, halo=3)
for _i, _w in _INITW.items():
    _cw, _h = _w // 4, _INITH[_i]
    _mx, _my = round(_cw * {28: 0.03, 18: 0.1}.get(_i, 0.15)), round(_h * {28: 0.15, 18: 0.17}.get(_i, 0.2))
    ITEMS['INIT.%d' % _i] = [[dict(_PLAQ, cap=min(15, round(_h * 0.12)),
                                   box=(k * _cw + _mx, _my, (k + 1) * _cw - 1 - _mx, _h - 1 - _my)) for k in range(4)]]
# G_INIT 2: 請按一下滑鼠左鍵 (title screen prompt, cyan lettering on transparency)
ITEMS['INIT.2'] = [[dict(mode='light', cap=13, min_px=8, center='box', wrap=False, family='sans', erase='clear',
                         under='ring', box=(0, 0, 319, 31), tbox=(2, 3, 317, 28))]]


# G_STRCMD 447 / 448: save slot panels (2 states of 180 px): [year] 年 [month] 月 / [year] 年開始 / [n] 人玩家
_SLOT = dict(mode='light', cap=10, min_px=7, center='left', family='sans', wrap=False, rowclean=True, pad=(2, 2),
             under='shadow')
for _i in (447, 448):
    ITEMS['STRCMD.%d' % _i] = [strip(x0, 180, 4, x1 - x0 + 1, y0, y1, **_SLOT) for x0, y0, x1, y1 in
                               ((45, 33, 64, 52), (84, 33, 101, 52), (45, 55, 112, 75), (123, 55, 176, 75))]


# G_STRCMD 462-465: load / save screens (title between the two lions, prompt line) + their title strips
_LSTIT = dict(mode='light', cap=14, min_px=8, center='box', wrap=False, family='serif', rowclean=True, pad=(3, 2),
              sens=16, box=(272, 14, 348, 46))
for _i in (462, 463):
    ITEMS['STRCMD.%d' % _i] = [[dict(_LSTIT)], [dict(mode='light', cap=12, min_px=8, center='left', wrap=False,
                                                     family='serif', rowclean=True, pad=(3, 2), box=(28, 58, 300, 84))]]
for _i in (464, 465):
    ITEMS['STRCMD.%d' % _i] = [[dict(_LSTIT)]]


# G_STRCMD 427-441: city pictures (5 kinds x 大 / 中 / 小, black glyph with a white halo top left), 442-444
# the same as 24 px tiles: one letter L / M / S
_SIZE = dict(mode='dark', cap=14, min_px=8, center='box', wrap=False, family='serif', erase='inpaint', under='ring',
             rim=(248, 248, 240), colour=(16, 16, 16), pad=(3, 3), grow=3)
for _i in range(427, 442):
    ITEMS['STRCMD.%d' % _i] = [[dict(_SIZE, box=(3, 0, 28, 23))]]
for _i in range(442, 445):
    ITEMS['STRCMD.%d' % _i] = [[dict(_SIZE, cap=12, box=(2, 2, 21, 21))]]


# G_PSCMD 484 / 485: 上頁 / 下頁 arrow buttons, 486 / 487: 返回 / 關閉 ovals (4 slots [normal | pressed | - | dim]),
# 500: 毀謗 window banner (title between the cloud ornaments)
for _i, _ins in ((484, (22, 8, 6, 8)), (485, (6, 8, 13, 8)), (486, (10, 5, 10, 5)), (487, (10, 5, 10, 5))):
    COLS['PSCMD.%d' % _i] = 4
    INSET['PSCMD.%d' % _i] = _ins
    OPTS['PSCMD.%d' % _i] = dict(_OVAL, cap=11, min_px=7, family='serif', center='box', pad=(6, 2))
    if _i < 486:
        OPTS['PSCMD.%d' % _i].update(pad=(6, 4))
    if _i >= 486:
        OPTS['PSCMD.%d' % _i].update(erase='rect', grect=(24, 5, 86, 34))
ITEMS['PSCMD.500'] = [[dict(_WTITLE, box=(118, 8, 170, 38))]]


# G_PSCMD 496 / 497: 失敗 / 成功 stamps (red, octagonal double ring on transparency)
for _i in (496, 497):
    ITEMS['PSCMD.%d' % _i] = [[dict(box=(0, 0, 131, 131), seal=dict(cap=26, tilt=-12, margin=0))]]


# G_PSCMD 488-494: tactic mastery marks of the officer editor (24 px owner-drawn buttons, ids 0x9FC-0xA0A, paint
# 0x45bf50; image = global id 0x18CA + level, 0x549d10): 未 初 貳 參 四 五 極; white glyph with a dark outline on a
# bevelled field (3..20) inside a coloured double frame. Palette 338 (s8img.PAL_FIX, matched to a live shot).
_MARK = dict(mode='light', cap=9, min_px=6, center='box', wrap=False, family='sans', erase='common', under='ring',
             rim=(16, 16, 16), colour=(248, 248, 248), tbox=(3, 4, 20, 19), pad=(0, 0))
for _i in range(488, 495):
    ITEMS['PSCMD.%d' % _i] = [[dict(_MARK, box=(4, 4, 19, 19))]]
ITEMS['PSCMD.494'][0][0].update(erase='solid', bg=(152, 144, 184))    # 極: the outline is the commonest colour


def _env(dx, dy, odx, ody):
    """rows of the settings screen; panel moved by (dx, dy), the ovals at the bottom by (odx, ody)
    (ENVBACKS = the same panel at another spot)"""
    m = lambda b, ox=dx, oy=dy: (b[0] + ox, b[1] + oy, b[2] + ox, b[3] + oy)
    rows = [[dict(_ENVL, box=m((b[0] - 3, b[1] - 3, b[2] + 6, b[3] + 3)), tbox=m((b[0], b[1] - 2, b[0] + w, b[3] + 2)))]
            for b, w in _ENV_LAB]
    rows.append([dict(_ENVL, cap=14, center='box', box=m((205, 44, 425, 68)), tbox=m((210, 46, 420, 66)))])
    rows += [[dict(_ENVB, box=m((x + 4, y + 4, x + 71, y + 21)))] for x, y in _ENV_BTN]
    rows += [[dict(_GOV, box=m(b, odx, ody))] for b in ((770, 609, 820, 631), (842, 609, 893, 631))]
    return rows


_ENV_LAB = [((212, 92, 281, 108), 300), ((545, 92, 645, 108), 280), ((213, 159, 245, 175), 160),
            ((548, 160, 578, 173), 160), ((212, 224, 244, 240), 160), ((546, 225, 579, 240), 160),
            ((212, 291, 245, 307), 160), ((547, 318, 613, 335), 86)]
_ENV_BTN = [(214, 117), (308, 117), (402, 117), (546, 117), (640, 117), (734, 117),
            (214, 183), (402, 183), (546, 183), (734, 183),
            (214, 250), (402, 250), (546, 250), (734, 250),
            (214, 316), (402, 316), (640, 316)]
ITEMS['ENVBACKB.0'] = _env(0, 0, 0, 0)
ITEMS['ENVBACKS.0'] = _env(-111, -38, -112, -48)
ITEMS['PKENVB.0'], ITEMS['PKENVS.0'] = ITEMS['ENVBACKB.0'], ITEMS['ENVBACKS.0']   # same pictures (PK build uses these)

# 1721-1726 (68 px), 1740-1778 (76 px): setup / editor buttons, 4 slots [normal | lit | - | dim]
for _i in list(range(1721, 1727)) + list(range(1740, 1752)) + list(range(1762, 1770)) + list(range(1772, 1779)):
    COLS['MAINDY.%d' % _i] = 4
    INSET['MAINDY.%d' % _i] = (3, 3, 3, 3)
    OPTS['MAINDY.%d' % _i] = dict(_TAB, cap=9)
# 1779-1799: new officer traits (44 px)
for _i in range(1779, 1800):
    COLS['MAINDY.%d' % _i] = 4
    INSET['MAINDY.%d' % _i] = (3, 3, 2, 3)
    OPTS['MAINDY.%d' % _i] = dict(_TAB, cap=8)
# 1727-1738: PK battle scenario plaques (140 px, 2 used), 1752-1759: scenario era plaques (96 px, 2 lines)
_PLQ = dict(mode='light', min_px=7, center='glyph', family='serif', rowclean=True, pad=(3, 2))
for _i in range(1727, 1739):
    ITEMS['MAINDY.%d' % _i] = [strip(4, 140, 2, 138, 0, 67, (10, 10, 10, 10), cap=13, **_PLQ)]
for _i in range(1752, 1760):
    ITEMS['MAINDY.%d' % _i] = [strip(4, 96, 2, 96, 0, 58, (7, 7, 7, 7), cap=10, wrap=True, **_PLQ)]


# G_MAINDY 2283-2289, 2337: editor / settings buttons (4 slots), 2292-2336: tactic / skill tiles
# (4 slots, 2 used [lit | dim]), 2281/2282: era plaques like 1752
for _i in list(range(2283, 2290)) + [2337]:
    COLS['MAINDY.%d' % _i] = 4
    INSET['MAINDY.%d' % _i] = (3, 3, 3, 3)
    OPTS['MAINDY.%d' % _i] = dict(_TAB, cap=9)
for _i in range(2292, 2337):
    COLS['MAINDY.%d' % _i] = 4
    INSET['MAINDY.%d' % _i] = (3, 3, 1, 3)
    OPTS['MAINDY.%d' % _i] = dict(_TAB, cap=7)
for _i in (2281, 2282):
    ITEMS['MAINDY.%d' % _i] = [strip(4, 96, 2, 96, 0, 58, (7, 7, 7, 7), cap=10, wrap=True, **_PLQ)]
# 2119-2121: battle result banners (big pink / blue lettering on transparency): cleared, redrawn
for _i in (2119, 2120, 2121):
    ITEMS['MAINDY.%d' % _i] = [[dict(box=(0, 0, 231, 47), tbox=(2, 3, 229, 44), mode='light', erase='clear',
                                     under='logo', glow=0.6, rimw=2, family='serif', cap=24, wrap=False,
                                     center='box', min_px=10, sens=40)]]
# 2118: battle plaque "<name>軍 對 <name>軍" (names drawn in the two dark boxes): 軍 erased, 對 -> vs
_PLA = dict(mode='light', cap=11, min_px=7, center='box', family='serif', wrap=False, erase='rect', pad=(1, 1), sens=16)
ITEMS['MAINDY.2118'] = [[dict(_PLA, box=(100, 6, 121, 32))], [dict(_PLA, box=(122, 6, 148, 32))],
                        [dict(_PLA, box=(234, 6, 255, 32))]]
# 2181 / 2182: version window (title between the jewels)
ITEMS['MAINDY.2181'] = ITEMS['MAINDY.2182'] = [[dict(_WTITLE, box=(136, 6, 198, 35))]]


# BMP setup / editor screens (*BACKB/S, PKED*, PKTCT; G_MAINDY 1692-1709 = copies of 8 of them): the
# baked button tiles are pasted from the English tiles (tl/gfx_paste.tsv, paste()); titles, headings
# and labels are retexted from specs in 1024-screen coordinates (glyph boxes as dump/bmpfind.py finds
# them). Kinds: 'T' title in the top tab (gold, centred), 'L' label (left aligned, text width w), 'C'
# label centred on the glyphs (text width w), 'B' button face rect. The 800 screens: the same panel
# moved by an offset per screen (dump/bmpoff.py).
SOV = {}           # screen key -> first row of its retexted OK / Cancel ovals
SAME = {}          # screen key -> key whose tl rows it uses (800 screens, G_MAINDY copies)
_SL = dict(mode='light', cap=11, min_px=7, center='left', family='serif', wrap=False, rowclean=True, pad=(3, 2))


def _scr(spec, d=(0, 0)):
    dx, dy = d
    m = lambda b: (b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy)
    rows = []
    for it in spec:
        kind, g = it[0], it[1]
        w = it[2] if len(it) > 2 and not isinstance(it[2], dict) else None
        o = it[-1] if isinstance(it[-1], dict) else {}
        x0, y0, x1, y1 = g
        if kind == 'T':
            e = w if w is not None else 8
            r = dict(_SL, cap=14, center='box', box=(x0 - 4, y0 - 2, x1 + 4, y1 + 3), tbox=(x0 - e, y0 - 1, x1 + e, y1 + 1))
        elif kind == 'L':
            r = dict(_SL, box=(x0 - 3, y0 - 3, x1 + 4, y1 + 3), tbox=(x0, y0 - 2, x0 + (w or 3 * (x1 - x0)), y1 + 2))
        elif kind == 'C':
            c, h = (x0 + x1) // 2, (w or 2 * (x1 - x0)) // 2
            r = dict(_SL, center='box', box=(x0 - 3, y0 - 3, x1 + 3, y1 + 3), tbox=(c - h, y0 - 2, c + h, y1 + 2))
        elif kind == 'B':
            r = dict(_ENVB, box=g)
        r.update(o)
        r['box'] = m(r['box'])
        if 'tbox' in r:
            r['tbox'] = m(r['tbox'])
        rows.append([r])
    return rows


_SOV = [[dict(_GOV, box=(658 + x, 561, 708 + x, 583))] for x in (0, 72)]


def _screens(name, spec, ds, copy=None, sov=False):
    """ITEMS for NAMEB / NAMES (+ the G_MAINDY copies at +4, 0); sov: the 800 screen's OK / Cancel
    ovals are baked with lettering (not the tile: retexted)"""
    ITEMS[name + 'B.0'] = _scr(spec)
    ITEMS[name + 'S.0'] = _scr(spec, ds)
    SAME[name + 'S.0'] = name + 'B.0'
    if copy:
        ITEMS['MAINDY.%d' % copy] = _scr(spec, (4, 0))
        ITEMS['MAINDY.%d' % (copy + 10)] = _scr(spec, (ds[0] + 4, ds[1]))
        SAME['MAINDY.%d' % copy] = SAME['MAINDY.%d' % (copy + 10)] = name + 'B.0'
    if sov:
        for k, dx in [(name + 'S.0', 0)] + ([('MAINDY.%d' % (copy + 10), 4)] if copy else []):
            SOV[k] = len(ITEMS[k])
            ITEMS[k] = ITEMS[k] + [[dict(r[0], box=(r[0]['box'][0] + dx, r[0]['box'][1], r[0]['box'][2] + dx, r[0]['box'][3]))]
                                   for r in _SOV]
        SAME['MAINDY.%d' % copy] = SAME['MAINDY.%d' % (copy + 10)] = name + 'B.0'


_screens('YEABACK', [('T', (148, 43, 266, 61)), ('C', (562, 68, 596, 84), 90), ('C', (748, 68, 783, 84), 120)], (-112, -34))
_screens('PERBACK', [('T', (155, 42, 320, 61)), ('C', (774, 49, 807, 63), 34), ('C', (835, 48, 854, 64), 20),
                     ('C', (875, 48, 889, 64), 16), ('L', (132, 439, 203, 457), 76, dict(wrap=True, tbox=(130, 437, 208, 482)))],
         (-111, -34), copy=1699, sov=True)

_screens('SCEBACK', [('T', (175, 54, 364, 72))] +
         [it for k in range(5) for it in (('L', (648, 99 + 95 * k, 679, 113 + 95 * k), 38),
                                          ('L', (648, 126 + 95 * k, 679, 142 + 95 * k), 38),
                                          ('L', (649, 154 + 95 * k, 680, 170 + 95 * k), 38),
                                          ('L', (771, 98 + 95 * k, 801, 114 + 95 * k), 36),
                                          ('L', (770, 126 + 95 * k, 803, 142 + 95 * k), 36))], (-113, -45))
_screens('TYPBACK', [('T', (163, 51, 277, 69))], (-111, -42))
_screens('SELBACK', [('T', (228, 65, 369, 84)), ('L', (243, 522, 311, 540), 74)], (-111, -57), copy=1696, sov=True)
_screens('FACBACK', [('T', (176, 48, 393, 66))], (-113, -39), copy=1693, sov=True)
_screens('FCEBACK', [('T', (216, 56, 353, 75)), ('L', (205, 100, 257, 117), 90), ('L', (408, 101, 442, 116), 80),
                     ('L', (585, 101, 621, 117), 90), ('L', (408, 259, 443, 276), 80)], (-110, -48), copy=1698)
_screens('LOCBACK', [('T', (162, 74, 427, 92), 14)], (-112, -65), copy=1697, sov=True)
_screens('LODBACK', [('T', (231, 60, 371, 78), 14)], (-112, -44))
_screens('RELBACK', [('T', (157, 54, 324, 73)), ('L', (136, 81, 208, 97), 100), ('L', (470, 81, 526, 97), 100),
                     ('C', (651, 81, 885, 97), 0, dict(tbox=(618, 79, 886, 99), cap=10))], (-112, -46), copy=1692, sov=True)
_screens('PKEDFAC', [('T', (175, 48, 367, 66))], (-113, -39), copy=1694)
_screens('PKEDLST', [('T', (242, 65, 359, 84))], (-111, -57))
_screens('PKTCT', [('T', (198, 46, 358, 65)), ('L', (140, 79, 210, 97), 90),
                   ('C', (364, 102, 432, 119), 72, dict(tbox=(362, 100, 436, 121))), ('L', (460, 79, 530, 97), 90),
                   ('L', (139, 340, 208, 357), 130)], (-111, -38))
# new officer / officer editor: name row, stats, growth, skills / tactics headings
_NAME = [('L', (142, 90, 174, 105), 40), ('C', (198, 90, 216, 104), 0, dict(tbox=(184, 88, 217, 106), cap=8, family='sans')),
         ('C', (263, 89, 277, 105), 0, dict(tbox=(258, 87, 282, 107), cap=8, family='sans', min_px=7)),
         ('C', (328, 89, 343, 106), 0, dict(tbox=(324, 87, 345, 107), cap=8, family='sans', min_px=7)),
         ('L', (200, 117, 358, 132), 200, dict(cap=9, family='sans'))]
_GROW = [('L', (588, 90, 654, 106), 110), ('L', (630, 119, 661, 134), 44), ('L', (629, 194, 664, 210), 44),
         ('L', (588, 264, 623, 281), 44), ('L', (580, 389, 623, 408), 52)]
_STATS = [('L', (368, 150, 444, 165), 120)] + [('L', (366, y, 401, y + 17), 46, dict(cap=9, family='sans')) for y in
                                               (176, 208, 239, 272, 304, 336, 370, 400, 433, 465, 496)]
_ERA = lambda x, ys: [('L', (x, y, x + 122, y + 18), 128, dict(cap=10)) for y in ys]
_AGE = lambda x, ys: [('L', (x, y, x + 20, y + 18), 22, dict(cap=9, family='sans', tbox=(x + 3, y - 2, x + 25, y + 20))) for y in ys]
_TACT = [('B', (x + 2, y + 2, x + 44, y + 20)) for x in (641, 720, 799) for y in range(383, 484, 25)]
_screens('NEWBACK', [('T', (158, 54, 299, 73))] + _NAME +
         [('L', (134, 152, 177, 167), 80), ('L', (364, 152, 418, 168), 100), ('L', (134, 255, 265, 273), 150)] +
         _ERA(375, (211, 239, 268, 296, 324)) + _AGE(542, (211, 239, 268, 296, 324)) +
         [('L', (141, 360, 176, 374), 100), ('L', (146, 388, 179, 404), 37, dict(cap=10)),
          ('L', (144, 444, 179, 461), 39, dict(cap=10)), ('L', (144, 500, 179, 518), 39, dict(cap=10)), ('L', (588, 89, 620, 105), 60),
          ('C', (615, 125, 652, 160), 0, dict(tbox=(600, 123, 667, 162), wrap=True, cap=10))] +
         [('L', (687, y, 720, y + 17), 40) for y in (104, 137, 168, 200)] +
         [('L', (588, 253, 623, 270), 60), ('L', (580, 381, 623, 397), 60)] + _TACT, (-111, -46), copy=1695)
_screens('PKEDHST', [('T', (172, 54, 289, 73))] + _NAME + [('L', (134, 150, 177, 165), 80)] + _STATS + _GROW,
         (-111, -46))
_screens('PKEDNEW', [('T', (172, 54, 289, 73))] + _NAME + [('L', (134, 150, 177, 165), 80)] + _STATS + _GROW +
         [('L', (140, 270, 195, 285), 100)] + _ERA(153, (329, 358, 386, 414, 442)) +
         _AGE(320, (329, 358, 386, 414, 442)) + [('L', (141, 477, 175, 493), 100), ('B', (213, 496, 275, 511))],
         (-111, -46))


# G_W00TMP: tactical battle UI. 2-77, 86: command buttons, 4 slots [normal | pressed | (empty) | dim]
# of 72 px (8 14 17 22: 48 px, 16: 144 px, 86: 32 px; 51 / 66: 4 states); 0: round 切換 buttons (dark
# glyphs, 3 slots of 32 + a gap). 87-101: title strips (lettering with a dark halo on transparency,
# 2 states [lit | dim] of 80 px; 91 one 146 px strip): cleared and redrawn.
_BTN = dict(mode='light', cap=9, min_px=6, center='glyph', family='sans', rowclean=True, wrap=True, pad=(3, 2))
for _i in tuple(range(2, 78)) + (86,):
    COLS['W00TMP.%d' % _i] = 4
    INSET['W00TMP.%d' % _i] = (4, 4, 4, 4) if _i not in (8, 14, 17, 22, 16) else (3, 3, 3, 3)
    OPTS['W00TMP.%d' % _i] = dict(_BTN, wrap=False) if _i in (8, 14, 17, 22, 16, 86) else _BTN
_STRIP = dict(mode='light', erase='clear', under='logo', rimw=1, ow=1, glow=0.8, family='sans', wrap=False,
              center='box', min_px=7, cap=11, sens=40, rim=(32, 8, 32))
for _i in range(87, 102):
    ITEMS['W00TMP.%d' % _i] = [[dict(_STRIP, box=(0, 0, 145, 23))]] if _i == 91 else \
        [[dict(_STRIP, box=(k * 80, 0, k * 80 + 79, 23)) for k in range(1 if _i in (92, 100) else 2)]]
# 147-166: battle windows (purple plate, gold frame, warm white labels; the title grey-green in the top
# cartouche, last row)
def _wwarm(r, g, b):
    return min(r, g, b) >= 180 and b >= r - 40 and r + g + b >= 600


_BW = dict(lit=_wwarm, minw=0, widen=(40, 120), asym=True, cap=9, family='sans', fields=True, center='old',
           colour=(240, 236, 220))
_BT = dict(_WTITLE, cap=12, colour=(120, 160, 140), rim=(32, 16, 32))
for _i, _reg, _t in ((147, (12, 42, -30, -30), (150, 19, 242, 46)), (148, (24, 42, -28, -30), (46, 19, 130, 46)),
                     (150, (12, 36, -24, -12), None), (152, (12, 42, -28, -30), (186, 17, 282, 45)),
                     (153, (12, 42, -28, -30), (186, 17, 282, 45)), (162, (12, 42, -28, -30), (208, 17, 306, 45))):
    LABELS['W00TMP.%d' % _i] = dict(_BW, region=_reg, extra=[dict(_BT, box=_t)] if _t else [])
for _i, _dy in ((152, 0), (153, -64)):     # framed labels on black: interior filled black, text redrawn
    _o = dict(erase='solid', bg=(0, 0, 0), area='box', mode='light', sens=40)
    LABEL_ROW[('W00TMP.%d' % _i, 5)] = dict(_o, ebox=(227, 290 + _dy, 314, 305 + _dy), box=(227, 290 + _dy, 314, 305 + _dy))
    LABEL_ROW[('W00TMP.%d' % _i, 6)] = dict(_o, ebox=(350, 290 + _dy, 388, 305 + _dy), box=(350, 290 + _dy, 388, 305 + _dy))
    LABELS['W00TMP.%d' % _i]['extra'].append(dict(_o, cap=9, min_px=6, family='sans', center='box', wrap=False,
                                                  colour=(240, 236, 220), box=(400, 290 + _dy, 431, 305 + _dy)))
LABEL_ROW[('W00TMP.162', 17)] = dict(ebox=(198, 369, 250, 399), box=(198, 372, 300, 394))
# small battle panels: explicit label boxes
_BL = dict(mode='light', cap=9, min_px=6, center='left', wrap=False, family='sans', rowclean=True, pad=(2, 1),
           colour=(240, 236, 220))
_BC = dict(_BL, center='box')
ITEMS['W00TMP.149'] = [[dict(_BL, box=(17, 19, 58, 39))], [dict(_BL, box=(17, 42, 58, 62))]]
ITEMS['W00TMP.151'] = [[dict(_BL, box=(17, 19, 58, 39))]]
ITEMS['W00TMP.161'] = [[dict(_BL, box=(5, 7, 70, 30))]]
ITEMS['W00TMP.164'] = [[dict(_BL, box=(5, 7, 70, 30))]]
ITEMS['W00TMP.175'] = [[dict(_BC, box=(171, 28, 229, 48))], [dict(_BC, box=(171, 52, 229, 72))],
                       [dict(_BC, box=(171, 76, 229, 96))], [dict(_BC, box=(171, 99, 229, 119))],
                       [dict(mode='light', erase='common', area='box', center='box', family='sans', cap=7, min_px=5,
                             wrap=False, under='ring', rim=(0, 0, 0), colour=(248, 248, 248), box=(77, 9, 93, 25))],
                       [dict(mode='light', erase='common', area='box', center='box', family='sans', cap=7, min_px=5,
                             wrap=False, under='ring', rim=(0, 0, 0), colour=(248, 248, 248), box=(307, 9, 323, 25))]]
ITEMS['W00TMP.176'] = [[dict(_BC, box=(49, 15, 65, 33))], [dict(_BC, box=(87, 15, 101, 33))],
                       [dict(_BC, box=(64, 38, 101, 58))], [dict(_BC, box=(21, 70, 42, 88))],
                       [dict(_BC, box=(63, 70, 101, 88))]]
ITEMS['W00TMP.166'] = [[dict(_BT, box=(14, 22, 166, 47))]]
ITEMS['W00TMP.0'] = [[dict(mode='dark', cap=7, min_px=5, center='box', family='sans', wrap=False, area='box',
                           erase='disc', under=None, text_shrink=(0.12, 0.3), box=(x, 0, x + 31, 31))
                      for x in (0, 32, 96)]]
# small battle-map markers: 235 挑撥 (provoked), 244 委中 (delegated), 256 指中 (under orders) = 40x20
# plaques; 257 毀 (Breach) / 258 堅 (Firm) round castle marks; 259-266 參 總 援 正 unit marks (blue = ours,
# red = enemy): Adviser / Commander / Reinforcements / Main army -> one letter
_BMK = dict(mode='light', erase='common', area='box', center='box', family='sans', cap=7, min_px=5, wrap=False,
            under='ring', rim=(0, 0, 0), colour=(248, 248, 248))
for _i in (235, 244, 256):
    ITEMS['W00TMP.%d' % _i] = [[dict(_BMK, cap=8, box=(3, 3, 36, 16))]]
for _i in (257, 258):
    ITEMS['W00TMP.%d' % _i] = [[dict(_BMK, cap=9, erase='disc', under=None, text_shrink=(0.1, 0.1),
                                     box=(0, 0, 19, 19))]]
# 242 指 = the order target cell (32x16 diamond overlay, glyph on a light diamond)
# 240 移 (move, blue) and 241 強 (edge of the forced-march range, red) are the same kind of tile
for _i, _c in ((240, (40, 40, 168)), (241, (200, 64, 16)), (242, (56, 104, 40))):
    ITEMS['W00TMP.%d' % _i] = [[dict(_BMK, cap=7, min_px=5, erase='clear', under='ring', rim=_c,
                                     box=(7, 0, 24, 15))]]
for _i in range(259, 267):
    ITEMS['W00TMP.%d' % _i] = [[dict(box=(3, 3, 16, 17), bgpt=(4, 4), cap=9, min_px=6)]]
# G_GUNGI: war council. 0-5 octagon buttons (as the city view's, 4 slots of 40), 6 army info panel,
# 8 date panel (as W00TMP.176), 9/10 攻 / 守 tiles
for _i in range(6):
    COLS['GUNGI.%d' % _i] = 4
    INSET['GUNGI.%d' % _i] = (5, 3, 5, 3)
    OPTS['GUNGI.%d' % _i] = dict(OPTS['PSCMD.419'], grect=(4, 1, 25, 31))
ITEMS['GUNGI.6'] = [[dict(_BC, colour=None, box=b)] for b in (
    (56, 5, 122, 23), (126, 5, 182, 23), (254, 5, 312, 23), (58, 29, 117, 47), (192, 29, 254, 47), (66, 53, 112, 71),
    (192, 53, 254, 71), (192, 77, 254, 95), (348, 5, 412, 23), (488, 5, 516, 23), (356, 29, 414, 47),
    (356, 53, 414, 71), (356, 77, 414, 95))]
ITEMS['GUNGI.8'] = [[dict(_BC, box=b, erase='speckle')] for b in ((51, 14, 68, 34), (90, 14, 104, 34), (67, 39, 104, 59),
                                                  (25, 70, 46, 90), (66, 70, 104, 90))]
ITEMS['GUNGI.9'] = [[dict(ITEMS['W00TMP.175'][4][0], box=(5, 5, 18, 18))]]
ITEMS['GUNGI.10'] = [[dict(ITEMS['W00TMP.175'][4][0], box=(5, 5, 18, 18))]]

# G_IKUNIT: duel UI. 38-49 policy plaques, 4 slots of 104 [normal | lit | (empty) | dim]; 50-52 oval
# buttons, 4 slots of 72; 55-59 prompts (lettering with a dark halo on transparency: cleared, redrawn)
for _i in range(38, 50):
    COLS['IKUNIT.%d' % _i] = 4
    INSET['IKUNIT.%d' % _i] = (5, 4, 5, 4)
    OPTS['IKUNIT.%d' % _i] = dict(mode='light', cap=10, min_px=6, center='glyph', family='sans', rowclean=True,
                                  wrap=False, pad=(3, 2))
for _i in range(50, 53):
    COLS['IKUNIT.%d' % _i] = 4
    INSET['IKUNIT.%d' % _i] = (9, 12, 9, 12)
    OPTS['IKUNIT.%d' % _i] = dict(OPTS['STRCMD.467'], cap=9)
_PROMPT = dict(mode='light', erase='clear', under='logo', rimw=1, ow=1, glow=0.8, family='sans', wrap=False,
               center='box', min_px=7, cap=11, sens=40, colour=(208, 248, 0), rim=(16, 16, 32))
for _i in (55, 56):
    ITEMS['IKUNIT.%d' % _i] = [[dict(_PROMPT, box=(0, 0, 251, 28))],
                               [dict(_PROMPT, cap=9, colour=(248, 248, 224), rim=(88, 8, 24), box=(30, 31, 110, 59))],
                               [dict(_PROMPT, cap=9, colour=(248, 248, 224), rim=(32, 48, 88), box=(140, 31, 230, 59))]]
ITEMS['IKUNIT.57'] = [[dict(_PROMPT, box=(0, 0, 143, 27))]]
ITEMS['IKUNIT.58'] = [[dict(_PROMPT, box=(0, 0, 251, 27))]]
ITEMS['IKUNIT.59'] = [[dict(_PROMPT, box=(0, 0, 251, 27))]]
# 5 = the bar over the duel screen: six gold plaques 武力 / 剩餘回合 / 武力, 氣力 / 體力 / 氣力 (dark lettering)
ITEMS['IKUNIT.5'] = [[dict(mode='dark', cap=7, min_px=5, center='box', family='sans', wrap=False, area='box',
                           erase='flat', under=None, pad=(0, 0), box=b)]
                     for b in ((212, 24, 238, 36), (321, 24, 366, 36), (449, 24, 475, 36),
                               (123, 70, 149, 83), (330, 70, 356, 83), (537, 70, 563, 83))]

# OG_HAIKE: war council screen (1024 only): labels 戰術 / 軍議點數 left of the fields
ITEMS['OG_HAIKE.0'] = [[dict(_SL, cap=10, box=(262, 557, 305, 581), tbox=(264, 559, 305, 580))],
                       [dict(_SL, cap=10, box=(262, 580, 346, 604), tbox=(264, 582, 362, 603))]]


def _white(r, g, b):
    return min(r, g, b) >= 190 and r + g + b >= 645 and max(r, g, b) - min(r, g, b) < 40


def labels(key, tex):
    pal = tex.pal
    lit = LABELS[key].get('lit', _white)
    rx0, ry0, rx1, ry1 = LABELS[key].get('region', (0, 0, tex.w - 1, tex.h - 1))
    if rx1 < 0:
        rx1 += tex.w
    if ry1 < 0:
        ry1 += tex.h
    pts = set()
    for y in range(ry0, ry1 + 1):
        for x in range(rx0, rx1 + 1):
            r, g, b, a = pal[tex.pix[y * tex.w + x]]
            if a and lit(r, g, b):
                pts.add((x, y))
    found, seen = [], set()
    for p in sorted(pts):
        if p in seen:
            continue
        comp, todo = [p], [p]
        seen.add(p)
        while todo:
            x, y = todo.pop()
            for dx in range(-16, 17):
                for dy in range(-3, 4):
                    q = (x + dx, y + dy)
                    if q in pts and q not in seen:
                        seen.add(q); comp.append(q); todo.append(q)
        b = (min(x for x, _ in comp), min(y for _, y in comp), max(x for x, _ in comp), max(y for _, y in comp))
        if len(comp) >= 15 and b[3] - b[1] >= 6:
            found.append(b)
    found.sort(key=lambda b: (b[1] // 8, b[0]))
    for k in sorted((k for (n, k) in SPLIT if n == key), reverse=True):
        b, parts = found[k], SPLIT[(key, k)]
        # cut at the parts-1 widest runs of glyph-free columns
        gaps, run = [], None
        for x in range(b[0], b[2] + 2):
            empty = x > b[2] or not any((x, y) in pts for y in range(b[1], b[3] + 1))
            if empty and run is None:
                run = x
            elif not empty and run is not None:
                gaps.append((x - run, run, x - 1))
                run = None
        cuts = sorted(sorted(gaps, reverse=True)[:parts - 1], key=lambda g: g[1])
        xs = [b[0]] + [v for g in cuts for v in (g[1] - 1, g[2] + 1)] + [b[2]]
        found[k:k + 1] = [(xs[2 * i], b[1], xs[2 * i + 1], b[3]) for i in range(parts)]
    def lum(x, y):
        c = pal[tex.pix[y * tex.w + x]]
        return G.luma(c) if c[3] else -999

    def reach(b, step, start, limit):
        """last column from start outward (step -1 / +1, at most limit) that looks like the plate
        around the glyph (luma reference: the rows just above and below it): stops at other labels,
        at straight edges (a column of one colour off the plate: fields, frames) and, past the old
        lettering's shadow (6 px), at anything 40 off the plate"""
        cols = [x for x in range(start, start + step * limit, step) if 0 <= x < tex.w]
        ref = sorted(lum(x, y) for x in range(b[0], b[2] + 1)
                     for y in list(range(b[1] - 8, b[1] - 4)) + list(range(b[3] + 6, b[3] + 10)) if 0 <= y < tex.h)
        ref = [v for v in ref if v > -999] or [0]
        med = ref[len(ref) // 2]
        last = start - step
        for n, x in enumerate(cols):
            col = [lum(x, y) for y in range(b[1], b[3] + 1)]
            if any((x, y) in pts for y in range(b[1], b[3] + 1)) or \
                    (max(col) - min(col) <= 8 and abs(sum(col) / len(col) - med) > 30) or \
                    (n >= 6 and any(abs(v - med) > 40 for v in col)):
                break
            last = x
        return last

    def fieldreach(b, step, start, limit):
        """last column from start outward (at most limit) still on the plate: stops 3 px before a
        field (3 columns in a row whose 80th percentile luma over the label's rows is <= 24), 3 px
        before a frame line (column median <= 20 or >= 70, or half of it brighter than 80) and 4 px
        before other lettering"""
        last, dark = start - step, 0
        for x in range(start, start + step * limit, step):
            if not 0 <= x < tex.w:
                break
            col = sorted(lum(x, y) for y in range(b[1], b[3] + 1))
            if any((x, y) in pts for y in range(b[1] - 2, b[3] + 3)):
                return x - step * 4
            if sum(1 for v in col if v > 80) * 2 >= len(col) or not 20 < col[len(col) // 2] < 70:
                return x - step * 3     # frame / bevel line (one dark or light column)
            dark = dark + 1 if col[len(col) * 4 // 5] <= 24 else 0
            if dark == 3:
                return x - step * 5
            last = x
        return last

    rows = []
    for k, b in enumerate(found):
        o = {**_LABEL, **LABELS[key], **LABEL_ROW.get((key, k), {})}
        if o.pop('fields', False) and 'box' not in o:     # text box = the plate between fields / frames
            wl, wr = o['widen']
            x0 = min(b[0] - 2, fieldreach(b, -1, b[0] - 4, wl))      # (the old shadow: 3 px)
            x1 = max(b[2] + 2, fieldreach(b, 1, b[2] + 4, wr))
            o['box'] = (max(0, x0), max(0, b[1] - 2), min(tex.w - 1, x1), min(tex.h - 1, b[3] + 3))
        for k_ in ('lit', 'region', 'extra'):
            o.pop(k_, None)
        wl, wr = o.pop('widen')
        minw = o.pop('minw')
        free = o.pop('free', False)
        asym = o.pop('asym', False)
        vt, vb = o.pop('vpad')
        # text box: centred on the glyph, minw wide (at least glyph + widen), cut where the plate ends
        c = (b[0] + b[2]) // 2
        x0, x1 = min(b[0] - wl, c - minw // 2), max(b[2] + wr, c + minw // 2)
        el, er = reach(b, -1, b[0] - 1, 10), reach(b, 1, b[2] + 1, 10)
        if not free:
            x0 = max(x0, reach(b, -1, b[0] - 1, b[0] - x0) + 1)
            x1 = min(x1, reach(b, 1, b[2] + 1, x1 - b[2]) - 1)
        if not free and not asym:       # symmetric about the glyph
            h = max(min(c - x0, x1 - c), (b[2] - b[0]) // 2)
            x0, x1 = max(x0, c - h), min(x1, c + h)
        x0, x1 = min(x0, b[0] - wl), max(x1, b[2] + wr)
        y0, y1 = max(0, b[1] - 2), min(tex.h - 1, b[3] + 3)
        tbox = o.pop('box', None) or (max(0, x0), y0, min(tex.w - 1, x1), y1)
        y0, y1 = max(0, b[1] - vt), min(tex.h - 1, b[3] + vb)    # the old lettering's blurred shadow
        # erase box: the glyph + up to 10 px of plate (rowfill takes the plate pixels around the glyph)
        ebox = o.pop('ebox', None) or (max(0, min(b[0] - 6, el)), y0, min(tex.w - 1, max(b[2] + 5, er)), y1)
        rows.append([dict(o, box=ebox, tbox=tbox)])
    return rows + [[dict(e)] for e in LABELS[key].get('extra', [])]


def cells(key, rows, tex):
    """Default spots of an entry: rows x COLS cells, inset."""
    name = key.split('.')[0]
    ncol = COLS.get(key, COLS.get(name, 1))
    l, t, r, b = INSET.get(key, INSET.get(name, (2, 2, 2, 2)))
    cw, rh = tex.w // ncol, tex.h // rows
    opts = dict(OPTS.get(name, {}), **OPTS.get(key, {}))
    return [[dict(opts, box=(c * cw + l, k * rh + t, (c + 1) * cw - 1 - r, (k + 1) * rh - 1 - b))
             for c in range(ncol)] for k in range(rows)]


def exestr_english():
    """{VA: English} of tl/exestr.txt."""
    out = {}
    for line in open(os.path.join(paths.TL, 'exestr.txt'), encoding='utf-8'):
        f = line.rstrip('\n').split('\t')
        if len(f) >= 2 and not line.startswith('#'):
            out[f[0].lower()] = f[1]
    return out


def load_tl():
    """tl/gfx.txt lines "NAME.entry.row<TAB>English" ('@VA' = tl/exestr.txt English of that EXE string,
    '-' = keep the row, '_' = erase only). -> {image key: {row: text}} ('' = keep)"""
    ex = exestr_english()
    out = collections.defaultdict(dict)
    for n, line in enumerate(open(TL, encoding='utf-8').read().splitlines(), 1):
        if not line.strip() or line.startswith('#'):
            continue
        k, _, en = line.partition('\t')
        key, _, row = k.rpartition('.')
        if en.startswith('@'):
            en = ex.get(en[1:].lower(), '')
            if not en or en == '-':
                raise ValueError('gfx.txt:%d: no exestr English for %s' % (n, k))
        elif en == '-':
            en = ''
        out[key][int(row)] = en
    for k, src in SAME.items():
        if src in out and k not in out:
            out[k] = dict(out[src])
    for k, n in SOV.items():
        out[k].update({n: 'OK', n + 1: 'Cancel'})
    return out




PASTE_TL = os.path.join(paths.TL, 'gfx_paste.tsv')
_paste = None
_tiles = {}


def pastes():
    """tl/gfx_paste.tsv -> {screen key: [(x, y, tile key, slot)]}"""
    global _paste
    if _paste is None:
        _paste = collections.defaultdict(list)
        for line in open(PASTE_TL, encoding='utf-8'):
            if line.startswith('#') or not line.strip():
                continue
            k, x, y, src, slot = line.split()
            # a LEGACY tile / archive screen is seen shifted right by LEGACY_ROLL
            dx = (LEGACY_ROLL if k in LEGACY else 0) - (LEGACY_ROLL if src in LEGACY else 0)
            _paste[k].append((int(x) + dx, int(y), src, int(slot)))
    return _paste


def english_tile(src):
    """-> (English Tex, original Tex) of a tile image (memo)"""
    if src not in _tiles:
        a, b, _ = redraw(src, load_tl().get(src, {}))
        _tiles[src] = (a, b)
    return _tiles[src]


def paste(cv, key):
    """baked copies of button tiles in a screen: the English tile's changed pixels pasted over"""
    lum = lambda c: (c[0] + c[1] + c[2]) / 3
    for x, y, src, slot in pastes().get(key, ()):
        eng, org = english_tile(src)
        cw = eng.w // COLS.get(src, 1)
        cells = [(xx, yy, yy * eng.w + slot * cw + xx) for yy in range(eng.h) for xx in range(cw)]
        cells = [c for c in cells if org.pix[c[2]] and x + c[0] < cv.t.w and y + c[1] < cv.t.h]
        # the baked copy may be a grey (dim) rendering of a coloured tile: then each channel is
        # fitted as a + b * (tile luminance) over the opaque pixels and the English mapped through it
        pairs = [(org.pal[org.pix[i]], cv.get(x + xx, y + yy)) for xx, yy, i in cells]
        err = sum(sum((a - b) ** 2 for a, b in zip(p[:3], q[:3])) for p, q in pairs) / (3 * len(pairs))
        fit = None
        if err > 20 ** 2:
            ls = [lum(p) for p, _ in pairs]
            ml = sum(ls) / len(ls)
            var = sum((v - ml) ** 2 for v in ls) or 1
            fit = []
            for ch in range(3):
                qs = [q[ch] for _, q in pairs]
                mq = sum(qs) / len(qs)
                b = sum((v - ml) * (q - mq) for v, q in zip(ls, qs)) / var
                fit.append((mq - b * ml, b))
        for xx, yy, i in cells:
            if eng.pix[i] != org.pix[i] and eng.pix[i]:
                c = eng.pal[eng.pix[i]]
                if fit:
                    L = lum(c)
                    c = tuple(max(0, min(255, a + b * L)) for a, b in fit)
                cv.t.put(x + xx, y + yy, cv.index(c))


def redraw(key, spots, files=None):
    """-> (edited Tex, clean Tex, store)"""
    tex, store = load(key, files)
    clean = tex.copy()
    cv = Canvas(tex)
    paste(cv, key)
    if not spots:
        return tex, clean, store
    rows = ITEMS.get(key) or (labels(key, tex) if key in LABELS else cells(key, max(spots) + 1, tex))
    for row, text in sorted(spots.items()):
        if not text:                # '-' : keep this row
            continue
        if row >= len(rows):
            raise ValueError('%s.%d: no such row (%d)' % (key, row, len(rows)))
        cl = [c for c in rows[row] if not c.get('skip')]
        # a cell that is mostly transparent (empty state slot) is left alone
        cl = [c for c in cl if key in LABELS or c.get('erase') == 'clear' or sum(1 for y in range(c['box'][1], c['box'][3] + 1)
                                   for x in range(c['box'][0], c['box'][2] + 1) if cv.get(x, y)[3])
              >= 0.3 * (c['box'][2] - c['box'][0] + 1) * (c['box'][3] - c['box'][1] + 1)]
        if not cl:
            raise ValueError('%s.%d: all cells empty' % (key, row))
        o = dict(cl[0])
        o.pop('box')
        if 'tbox' in o and len(cl) > 1:     # each state its own text box
            o['tbox'] = [c.get('tbox') or c['box'] for c in cl]
        if 'bgpt' in o:             # one-glyph icon tile
            icon(cv, text, cl[0]['box'], **o)
            continue
        if 'banner' in o:
            banner(cv, text, **o['banner'])
            continue
        if 'seal' in o:
            seal(cv, text, **o['seal'])
            continue
        shrink = o.pop('shrink', None)
        if shrink:                  # box = the cell's opaque area shrunk by these fractions
            for c in cl:
                c['box'] = opaque_box(cv, c['box'], shrink)
        try:
            retext(cv, '' if text == '_' else text, [c['box'] for c in cl], **o)
        except ValueError as e:
            raise ValueError('%s.%d %r: %s' % (key, row, text, e))
    return tex, clean, store


def apply_all():
    """-> {file name: bytes}"""
    files = {}
    tl = load_tl()
    for key in sorted(set(tl) | set(pastes())):
        tex, _, store = redraw(key, tl.get(key, {}), files)
        store(tex, files)
    return {k: out_bytes(v) for k, v in files.items()}


def _keyorder(kv):
    n, e = kv[0].split('.')
    return (n, int(e))


def preview(out, prefixes=None, scale=2):
    cells_ = []
    tl = load_tl()
    for key, spots in sorted(((k, tl.get(k, {})) for k in set(tl) | set(pastes())), key=_keyorder):
        if prefixes and not any(key == p or key.startswith(p + '.') for p in prefixes):
            continue
        try:
            a, b, _ = redraw(key, spots)
        except ValueError as e:
            print(e)
            continue
        cells_.append((key, [x.image().resize((x.w * scale, x.h * scale), Image.NEAREST) for x in (b, a)]))
    W = max([2000] + [p[0].width * 2 + 18 for _, p in cells_])
    x = y = rowh = 0
    pos = []
    for lab, (a, b) in cells_:
        cw = a.width * 2 + 8
        if x + cw > W:
            x, y, rowh = 0, y + rowh + 16, 0
        pos.append((x, y))
        x += cw + 12
        rowh = max(rowh, a.height)
    sheet = Image.new('RGBA', (W, y + rowh + 16), (60, 0, 60, 255))
    dr = ImageDraw.Draw(sheet)
    for (lab, (a, b)), (px, py) in zip(cells_, pos):
        dr.text((px, py), lab, fill=(255, 255, 0, 255))
        sheet.alpha_composite(a, (px, py + 12))
        sheet.alpha_composite(b, (px + a.width + 8, py + 12))
    sheet.save(out)
    print(out, len(cells_))


def main():
    a = sys.argv[1:]
    if a and a[0] == 'preview':
        sc = 2
        if '--scale' in a:
            k = a.index('--scale'); sc = int(a[k + 1]); del a[k:k + 2]
        preview(a[1], a[2:], sc)
    elif a and a[0] == 'apply':
        os.makedirs(a[1], exist_ok=True)
        files = apply_all()
        for name, data in files.items():
            open(os.path.join(a[1], name), 'wb').write(data)
        print('%d files' % len(files))
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main()
