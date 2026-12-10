import sys, os
def unpack(d):
    assert d[:4]==b'LS11'
    dic=d[16:16+256]; p=272; ents=[]
    while True:
        cs,us,off=(int.from_bytes(d[p+i:p+i+4],'big') for i in (0,4,8)); p+=12
        if cs==0: break
        ents.append((cs,us,off))
    outs=[]
    for cs,us,off in ents:
        if cs==us: outs.append(d[off:off+us]); continue
        src=d[off:off+cs]; bp=0
        def bit():
            nonlocal bp
            b=(src[bp>>3]>>(7-(bp&7)))&1; bp+=1; return b
        def code():
            c=0;n=0
            while True:
                b=bit(); c=(c<<1)|b; n+=1
                if not b: break
            v=0
            for _ in range(n): v=(v<<1)|bit()
            return c+v
        o=bytearray()
        while len(o)<us:
            c=code()
            if c<256: o.append(dic[c])
            else:
                dist=c-256; ln=code()+3
                for _ in range(ln): o.append(o[-dist])
        outs.append(bytes(o[:us]))
    return outs
if __name__=='__main__':
    d=open(sys.argv[1],'rb').read(); outs=unpack(d); od=sys.argv[2]; os.makedirs(od,exist_ok=True)
    for i,o in enumerate(outs): open(f'{od}/{i:03d}.bin','wb').write(o)
    print(len(outs),'entries', sum(map(len,outs)),'bytes')


def _put_code(bits, x):
    n = 1
    while x >= (1 << (n + 1)) - 2:
        n += 1
    bits.extend([1] * (n - 1) + [0])
    v = x - ((1 << n) - 2)
    bits.extend((v >> (n - 1 - i)) & 1 for i in range(n))


def _compress(data, inv):
    """LZ (greedy, hash chains) in the LS11 code scheme; matches >= 3 bytes."""
    bits, i, n = [], 0, len(data)
    heads = {}
    while i < n:
        best_len = best_dist = 0
        if i + 3 <= n:
            key = data[i:i + 3]
            for j in reversed(heads.get(key, [])[-64:]):
                l = 3
                while i + l < n and data[j + l] == data[i + l]:
                    l += 1
                if l > best_len:
                    best_len, best_dist = l, i - j
        if best_len >= 3:
            _put_code(bits, 256 + best_dist)
            _put_code(bits, best_len - 3)
            step = best_len
        else:
            _put_code(bits, inv[data[i]])
            step = 1
        for k in range(i, min(i + step, n - 2)):
            heads.setdefault(data[k:k + 3], []).append(k)
        i += step
    out = bytearray((len(bits) + 7) // 8)
    for k, b in enumerate(bits):
        if b:
            out[k >> 3] |= 0x80 >> (k & 7)
    return bytes(out)


def pack(entries, dic=None, compress=True, orig=None):
    """entries -> LS11 file. dic = 256-byte dictionary (default: by byte frequency).
    An entry is stored raw (csize == usize) when compressing doesn't shrink it.
    orig = the original LS11 file: its dictionary is used and entries equal to the original's keep
    their original compressed bytes (the data-file diff, tools/s8pak.py, then just copies them)."""
    same = {}
    if orig is not None:
        dic = orig[16:272]
        p = 272
        for e in unpack(orig):
            cs, off = int.from_bytes(orig[p:p + 4], 'big'), int.from_bytes(orig[p + 8:p + 12], 'big')
            same.setdefault(e, orig[off:off + cs])
            p += 12
    if dic is None:
        freq = [0] * 256
        for e in entries:
            for c in e:
                freq[c] += 1
        dic = bytes(sorted(range(256), key=lambda c: -freq[c]))
    inv = [0] * 256
    for k, c in enumerate(dic):
        inv[c] = k
    datas = []
    for e in entries:
        if e in same:
            datas.append(same[e])
            continue
        c = _compress(e, inv) if compress and e else e
        datas.append(c if len(c) < len(e) else e)
    off = 16 + 256 + 12 * len(entries) + 4
    head = bytearray(b'LS11' + bytes(12) + dic)
    for e, c in zip(entries, datas):
        head += len(c).to_bytes(4, 'big') + len(e).to_bytes(4, 'big') + off.to_bytes(4, 'big')
        off += len(c)
    head += bytes(4)
    return bytes(head) + b''.join(datas)
