#!/usr/bin/env python3
"""Find G_MAINDY / G_STRCMD button tiles baked into the BMP setup screens and the G_MAINDY screen copies
1692-1709 (FFT template match on luminance, rms < 24) -> lines for tl/gfx_paste.tsv
("SCREEN x y KEY slot rms"; drop STRCMD.396 and PKENV* hits, keep the manual MAINDY.1798 lines).
  gfxmatch.py SCREEN.0 ... | MAINDY.n ...
  probe(): best templates around one spot (unmatched tiles)."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np, s8gfx, s8img

def lum(tex):
    im = np.array(tex.image(), dtype=np.float64)
    return im[..., :3].mean(-1), im[..., 3] > 0

ENTRIES = [('MAINDY', e) for e in list(range(1700, 1800)) + list(range(2110, 2340)) if not 1752 <= e <= 1759 and e != 2116] + \
    [('STRCMD', e) for e in range(374, 420)]
def templates():
    out = []
    for src, e in ENTRIES:
        key = '%s.%d' % (src, e)
        try:
            w, h, _, _ = s8img.info('G_%s.S8' % src, e)
        except Exception:
            continue
        if w * h > 40000 or h < 10:
            continue
        L, A = lum(s8gfx.load(key)[0])
        cols = s8gfx.COLS.get(key, 1)
        cw = w // cols
        for c in range(cols):
            T, M = L[:, c * cw:(c + 1) * cw], A[:, c * cw:(c + 1) * cw]
            if M.sum() < 0.6 * M.size or T[M].std() < 15:
                continue
            out.append((key, c, T * M, M.astype(float), (T[M] ** 2).sum(), M.sum()))
    return out

def run(name, tpl, thr=24.0):
    S, _ = lum(s8gfx.load(name)[0])
    H, W = S.shape
    FS, FS2 = np.fft.rfft2(S), np.fft.rfft2(S * S)
    hits = []
    for key, c, T, M, t2, n in tpl:
        h, w = T.shape
        if h > H or w > W:
            continue
        FT = np.conj(np.fft.rfft2(T, S.shape)); FM = np.conj(np.fft.rfft2(M, S.shape))
        st = np.fft.irfft2(FS * FT, S.shape)[:H - h + 1, :W - w + 1]
        s2 = np.fft.irfft2(FS2 * FM, S.shape)[:H - h + 1, :W - w + 1]
        rms = np.sqrt(np.maximum(s2 - 2 * st + t2, 0) / n)
        for y, x in zip(*np.nonzero(rms < thr)):
            hits.append((rms[y, x], x, y, key, c, w, h))
    keep = []
    for r in sorted(hits):
        if any(abs(r[1] - q[1]) < r[5] * 0.6 and abs(r[2] - q[2]) < r[6] * 0.6 for q in keep):
            continue
        keep.append(r)
    for r in sorted(keep, key=lambda r: (r[2], r[1])):
        print(name, r[1], r[2], r[3], r[4], '%.1f' % r[0], flush=True)

if __name__ == '__main__':
    tpl = templates()
    print(len(tpl), 'templates', file=sys.stderr)
    for name in sys.argv[1:]:
        run(name, tpl)

def probe(name, rect, tpl, top=4):
    """best templates whose top-left lies in rect"""
    S, _ = lum(s8gfx.load(name)[0])
    x0, y0, x1, y1 = rect
    res = []
    for key, c, T, M, t2, n in tpl:
        h, w = T.shape
        best = None
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                if y + h > S.shape[0] or x + w > S.shape[1]:
                    continue
                r = np.sqrt(((S[y:y + h, x:x + w] - T) ** 2 * M).sum() / n)
                if best is None or r < best[0]:
                    best = (r, x, y)
        if best:
            res.append(best + (key, c))
    for r in sorted(res)[:top]:
        print(name, rect, r[1], r[2], r[3], r[4], '%.1f' % r[0])
