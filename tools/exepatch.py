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

# --- name boxes: no auto-advance -------------------------------------------------------------
# The name dialogs move the focus to the next box once a box holds its limit (EN_CHANGE: 4 bytes = 2
# hanzi; 10 for the reading). Names are typed in pinyin now (hook/namein.c), so "Kongm..." would jump
# away mid-word: the jump is switched off (click or Tab to the next box).
#   0x54d8d0 = the shared "length >= n -> focus next" helper of dialogs 162 / 167 -> ret 0xc;
#   dialog 407 (0x579b00 / 0x579bc0 / 0x579c80 / 0x579d40): jb -> jmp.
DATA += [
    (0x54d8d0, bytes.fromhex('8b4c2404'), bytes.fromhex('c20c0090')),
    (0x579b6e, bytes.fromhex('720b'), bytes.fromhex('eb0b')),
    (0x579c2e, bytes.fromhex('720b'), bytes.fromhex('eb0b')),
    (0x579cee, bytes.fromhex('720b'), bytes.fromhex('eb0b')),
    (0x579dae, bytes.fromhex('720b'), bytes.fromhex('eb0b')),
]

# --- multibyte code page: always Big5 ---------------------------------------------------------
# The static CRT takes its multibyte code page (_setmbcp(_MB_CP_ANSI) at start-up; _ismbblead, _mbbtype)
# from GetACP. On Windows with a Western system locale (ACP 1252) 0xA1.. are no lead bytes; the Game
# Guide's link-line painter (0x4aaa60, tokens from 0x4aa8b0) then gets an empty token for a line that
# starts with a full-width space and loops forever (user report: guide window "Not Responding").
# Proton's prefix runs zh-TW (950), so it never showed there. getSystemCP 0x688041: call [GetACP] ->
# mov eax, 950 (the code page the game was made for).
DATA += [
    (0x68808b, bytes.fromhex('ff15ac016d00'), bytes.fromhex('b8b603000090')),
]
