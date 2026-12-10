"""D_SCE.S8 (134,024 bytes, raw, no header magic): the master data of all scenarios.

Name tables (offsets in the file; names are Big5, NUL-terminated, space-padded fields):
  region  16 x 0x11 from 0x22      u8 ?, u8 index, name 15
  loc    192 x 9    from 0x132     u8 ?, u8 index, name 7        (map locations: cities, gates, ports, fields)
  city   0x4f x 16  from 0x7f0     u8 x3, u8 index, name 12      (cities; last = 無, index 0xff)
  title   31 x 12   from 0xd7d     u8 index, name 11             (皇帝, 魏王 ... 州牧; then 無)
  item   255 x 0x15 from 0xefd     u8 index?, name 20            (treasures)
  officer 658 x 0x4f from 0x2437   u16 index, surname 16, given 16, style 16, data 29
  force   from 0xef45 x 0x10       u8 index, name 13, u16 ruler   (魏 蜀 吳 ... 黃巾賊; mostly empty)
  couplet 55 x 0x43 from 0x1fd24   (chapter couplets of the scenarios, two halves split by U+3000)

usage: s8scen.py dump [TABLE]"""
import os, struct, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths  # noqa: E402

# name: (offset of the name of record 0, stride, count, field size)
TABLES = {
    'region': (0x24, 0x11, 16, 15),
    'loc': (0x134, 9, 192, 7),
    'city': (0x7f4, 0x10, 0, 12),       # count = up to the 無 record
    'title': (0xd7e, 12, 31, 11),
    'item': (0xefe, 0x15, 255, 20),
    'force': (0xef46, 0x10, 0x26, 13),
    'couplet': (0x1fd24, 0x43, 55, 0x43),
}
OFF0, OFFSZ, NOFF = 0x2437, 0x4f, 658


def load():
    return open(paths.orig('D_SCE.S8'), 'rb').read()


def cut(b):
    return b.split(b'\0')[0]


def table(d, name):
    """-> [Big5 bytes] by index ('' for empty records)"""
    o, st, n, w = TABLES[name]
    out = []
    i = 0
    while n == 0 or i < n:
        s = cut(d[o + i * st:][:w]).rstrip(b' ')
        if n == 0 and s == '無'.encode('big5'):
            break
        out.append(s)
        i += 1
    return out


def officers(d):
    """-> [(surname, given, style)] raw Big5 bytes, index = officer number"""
    out = []
    for i in range(NOFF):
        r = OFF0 + i * OFFSZ
        assert struct.unpack_from('<H', d, r)[0] == i
        out.append(tuple(cut(d[r + a:r + a + 16]) for a in (2, 18, 34)))
    return out


def main(argv):
    d = load()
    which = argv[1:] or list(TABLES) + ['officer']
    for t in which:
        rows = officers(d) if t == 'officer' else [(x,) for x in table(d, t)]
        for i, r in enumerate(rows):
            print(t, i, *(x.decode('big5', 'replace') for x in r), sep='\t')


if __name__ == '__main__':
    if len(sys.argv) < 2 or sys.argv[1] != 'dump':
        sys.exit(__doc__)
    main(sys.argv[1:])
