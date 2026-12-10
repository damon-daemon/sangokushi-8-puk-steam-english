"""Layout patches to San8WPK.exe's tables and code (the English needs more room), applied at run time by
our koeicda.dll (tools/patchgen.py -> build/patches.h); the EXE file is never changed.

Each patch is applied only where the image holds the original bytes (checked by hash)."""
import struct


def rec(*v):
    return struct.pack('<5i', *v)


def u32(v):
    return struct.pack('<I', v)


# (VA, original bytes, new bytes)
DATA = []

# --- m_msg.s8 block buffer --------------------------------------------------------------------
# The script object (0x7415a0) holds one 0x35000-byte buffer: +0 (0x10000) and +0x30000 (0x5000)
# for the first block (message ids 0x7d0.., 0x871..), +0x10000 (0x20000) for the current block.
# The loader 0x429ed0 refuses a block that is larger than its slot; the biggest block (47) is
# 74.9 KB in Chinese and passes 128 KB in English. New layout: current block 0x70000 (448 KB),
# the 0x5000 slot behind it at +0x80000, 0x85000 in all.
CUR_SIZE = 0x70000          # tools/s8msg.py checks the rebuilt blocks against these
FIRST_SIZE = 0x5000
DATA += [
    (0x429e71, u32(0x35000), u32(0x10000 + CUR_SIZE + FIRST_SIZE)),      # buffer size
    (0x42a99f, u32(0x20000), u32(CUR_SIZE)),                             # load: size of the current slot
    (0x41a119, u32(0x25000), u32(CUR_SIZE + FIRST_SIZE)),                # current slot -> end of the buffer
] + [(va, u32(0x30000), u32(0x10000 + CUR_SIZE))                         # address of the 0x5000 slot
     for va in (0x41900c, 0x41901c, 0x419027, 0x419fd7, 0x42a946)]
