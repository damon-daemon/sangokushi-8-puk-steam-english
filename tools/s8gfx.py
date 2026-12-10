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
import collections, os, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import paths                    # noqa: E402
import imgops as G              # noqa: E402
import s8img                    # noqa: E402
from PIL import Image, ImageDraw, ImageFilter, ImageFont   # noqa: E402
TL = os.path.join(paths.TL, 'gfx.txt')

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


def is_bmp(name):
    return not name.startswith('G_')


def load(key, files=None):
    """-> (Tex, store(tex, files)) for NAME.entry; files = {file name: Archive or bytearray} being built."""
    files = files if files is not None else {}
    name, entry = key.split('.')
    entry = int(entry)
    if not os.path.exists(paths.orig('G_%s.S8' % name)):       # standalone BMP screen
        fname = name + '.S8'
        if fname not in files:
            files[fname] = bytearray(open(paths.orig(fname), 'rb').read())
        w, h, pix, pal, off, stride, down = bmp_read(bytes(files[fname]))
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
    raw = arch.images[entry]
    tex = Tex(w, h, raw[:w * h], rgba(s8img.palettes()[p]))
    tex.solid = False
    def store(t, fs):
        a = fs[fname]
        a.images[entry] = bytes(t.pix) + bytes(a.images[entry][w * h:])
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


def logo(cv, box, im, ibox, cx2, cy2, fill, rim, glow, width=2):
    """Text on transparency (title logos): fill, a rim width px wide, and a soft halo of the rim
    colour (strength glow), composited over whatever is in box (transparent: index 0)."""
    ox = round(cx2 / 2 - (ibox[0] + ibox[2]) / 2)
    oy = round(cy2 / 2 - (ibox[1] + ibox[3]) / 2)
    W, H = box[2] - box[0] + 1, box[3] - box[1] + 1
    m = Image.new('L', (W, H), 0)
    m.paste(im, (ox - box[0], oy - box[1]))
    r = m.filter(ImageFilter.MaxFilter(2 * width + 1))
    h = r.filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.GaussianBlur(2))
    for y in range(H):
        for x in range(W):
            a, b, c = m.getpixel((x, y)) / 255, r.getpixel((x, y)) / 255, h.getpixel((x, y)) / 255 * glow
            if a >= 0.5:
                rgb = tuple(f * a + q * (1 - a) for f, q in zip(fill[:3], rim[:3]))
            elif b >= 0.5:
                rgb = rim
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
           tile=None, rotate=False, bg=None):
    """One button in its states (boxes = the same lettering area in each state image): erase the old
    lettering and draw text in each state's own colours. The erase rectangle = the union of the
    glyph boxes found in all states (+pad), so a state where the detection misses strokes is still
    cleared; the text is laid out once (same size in every state), centred on the box, following
    the old glyph's shift by up to 1 px (center 'glyph': pressed states). under: 'shadow' (rim
    colour offset sdx, sdy), 'ring' or None. cap = max cap height (default 0.62 x the old glyph
    height). wrap: allow two lines (default: when the box is at least 30 px high). area 'box': erase
    the whole box instead of the old glyph's columns. text_shrink = (fx, fy): the text goes into the
    box's opaque area shrunk by these fractions (round buttons). rotate: the text turned 90 degrees
    clockwise (reads top to bottom: narrow vertical tabs)."""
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
    for box, f, tbox in zip(boxes, found, tboxes):
        x0, y0, x1, y1 = box
        rect = (x0 + u[0] - pad[0], y0 + u[1] - pad[1], x0 + u[2] + pad[0], y0 + u[3] + pad[1])
        if area == 'box':           # erase the whole box (lettering + ornaments in it)
            rect = box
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
        fill, rimc = colour or fill, rim or rimc
        cx2, cy2 = x0 + x1 + 1, y0 + y1 + 1
        if center == 'glyph' and f:
            cx2 += max(-2, min(2, f[0][0] + f[0][2] - mid[0]))
            cy2 += max(-2, min(2, f[0][1] + f[0][3] - mid[1]))
        left = (cx2 - im.width) // 2 + bb[0]
        if left < x0:
            cx2 += 2 * (x0 - left)
        elif left + bb[2] - bb[0] - 1 + sw > x1:
            cx2 -= 2 * (left + bb[2] - bb[0] - 1 + sw - x1)
        if under == 'logo':
            logo(cv, box, im, ibox, cx2, cy2, fill, rimc, glow or 0)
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


def _white(r, g, b):
    return min(r, g, b) >= 190 and r + g + b >= 645 and max(r, g, b) - min(r, g, b) < 40


def labels(key, tex):
    pal = tex.pal
    lit = LABELS[key].get('lit', _white)
    pts = set()
    for y in range(tex.h):
        for x in range(tex.w):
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

    rows = []
    for k, b in enumerate(found):
        o = {**_LABEL, **LABELS[key], **LABEL_ROW.get((key, k), {})}
        o.pop('lit', None)
        wl, wr = o.pop('widen')
        minw = o.pop('minw')
        free = o.pop('free', False)
        vt, vb = o.pop('vpad')
        # text box: centred on the glyph, minw wide (at least glyph + widen), cut where the plate ends
        c = (b[0] + b[2]) // 2
        x0, x1 = min(b[0] - wl, c - minw // 2), max(b[2] + wr, c + minw // 2)
        el, er = reach(b, -1, b[0] - 1, 10), reach(b, 1, b[2] + 1, 10)
        if not free:
            x0 = max(x0, reach(b, -1, b[0] - 1, b[0] - x0) + 1)
            x1 = min(x1, reach(b, 1, b[2] + 1, x1 - b[2]) - 1)
        if not free:                    # symmetric about the glyph
            h = max(min(c - x0, x1 - c), (b[2] - b[0]) // 2)
            x0, x1 = max(x0, c - h), min(x1, c + h)
        x0, x1 = min(x0, b[0] - wl), max(x1, b[2] + wr)
        y0, y1 = max(0, b[1] - 2), min(tex.h - 1, b[3] + 3)
        tbox = o.pop('box', None) or (max(0, x0), y0, min(tex.w - 1, x1), y1)
        y0, y1 = max(0, b[1] - vt), min(tex.h - 1, b[3] + vb)    # the old lettering's blurred shadow
        # erase box: the glyph + up to 10 px of plate (rowfill takes the plate pixels around the glyph)
        rows.append([dict(o, box=(max(0, min(b[0] - 6, el)), y0, min(tex.w - 1, max(b[2] + 5, er)), y1), tbox=tbox)])
    return rows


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
    return out




def redraw(key, spots, files=None):
    """-> (edited Tex, clean Tex, store)"""
    tex, store = load(key, files)
    clean = tex.copy()
    cv = Canvas(tex)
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
    for key, spots in sorted(load_tl().items()):
        tex, _, store = redraw(key, spots, files)
        store(tex, files)
    return {k: out_bytes(v) for k, v in files.items()}


def _keyorder(kv):
    n, e = kv[0].split('.')
    return (n, int(e))


def preview(out, prefixes=None, scale=2):
    cells_ = []
    for key, spots in sorted(load_tl().items(), key=_keyorder):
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
