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

# --- inlined string copies ---------------------------------------------------------------------
# The compiler inlined strcpy / strcat of short literals as fixed loads (mov eax, [str]; mov cl,
# [str+4]; mov [buf], eax; mov [buf+4], cl): exactly the Chinese length + NUL is copied, so longer
# English in the same slot arrives cut and WITHOUT its NUL (player report: crash). Four routines:
h = bytes.fromhex
NOP = b'\x90'
# 1. 0x40cec0 (officer's strong point for the script: 勇猛 / 智謀 / 才能 into the 5-byte global
#    0x79bb00, returned by 0x40cf30): returns the string's address in eax instead.
DATA += [
    (0x40ced4, h('8b0d6c0c6d008a15700c6d00890d00bb7900881504bb7900c3'), h('b86c0c6d00c3') + NOP * 19),
    (0x40cef5, h('a1640c6d008a0d680c6d00a300bb7900880d04bb7900c3'), h('b8640c6d00c3') + NOP * 17),
    (0x40cf0c, h('8b155c0c6d00a0600c6d00891500bb7900a204bb7900c3'), h('b85c0c6d00c3') + NOP * 17),
    (0x40cf8c, h('b800bb7900'), NOP * 5),                               # keep eax from 0x40cec0
]
# 2. 0x4eed40 (appointment message, post name 軍師 / 太守 / 軍團長 into a stack buffer handed to
#    0x422bd0): the buffer's first dword holds the string's address; lea edx -> mov edx.
DATA += [
    (0x4eedbc, h('8b0d98a06d008a159ca06d00894c24088854240ceb4a'), h('c744240898a06d00eb56') + NOP * 12),
    (0x4eeddc, h('8b0da0a06d008a15a4a06d00894c24088854240ceb2a'), h('c7442408a0a06d00eb36') + NOP * 12),
    (0x4eedfc, h('8b0da8a06d00668b15aca06d00894c24088a0daea06d00668954240c884c240e'),
     h('c7442408a8a06d00eb16') + NOP * 22),
    (0x4eee2c, h('8d542408'), h('8b542408')),
]
# 3. 0x5005c0 (demand refused because of 大雪 / 颱風 / 洪水; 12-byte stack buffer handed to
#    0x422bd0 at 0x5009e2): same, the address instead of 5 copied bytes.
DATA += [
    (0x5005f3, h('8b0d6ca06d00'), h('b96ca06d0090')),
    (0x5005fb, h('8a1570a06d00'), NOP * 6),
    (0x500612, h('88542434'), NOP * 4),
    (0x500618, h('a17ca06d008a0d80a06d0089442430884c2434'), h('b87ca06d00') + NOP * 6 + h('89442430') + NOP * 4),
    (0x500631, h('8b1584a06d00a088a06d008954243088442434'), h('ba84a06d0090') + NOP * 5 + h('89542430') + NOP * 4),
    (0x50064e, h('88542434'), NOP * 4),
    (0x5009e2, h('8d4c2444'), h('8b4c2444')),
]
# 4. 0x502920 (demand: the list 資金‧軍糧‧士兵 built by strcpy + 2 strcat in a 20-byte stack buffer
#    right under the stack cookie). The heads copy their whole 8-byte slot now (byte load / store ->
#    dword), the two tails (16 bytes at 0x6e81f4, used by nothing else) are laid out again as
#    ", Troops" (9 bytes copied) + ", Food" (7): "Funds, Food, Troops" + NUL = 20 bytes.
DEMAND_TAILS = b', Troops\0, Food\0'
DATA += [
    (0x502e2c, h('8a0de09f6d00'), h('8b0de09f6d00')),
    (0x502e39, h('888c24e40c0000'), h('898c24e40c0000')),
    (0x502e50, h('a0d89f6d00'), h('a1d89f6d00')),
    (0x502e5c, h('888424e40c0000'), h('898424e40c0000')),
    (0x502eab, h('a0b49f6d00'), h('a1b49f6d00')),
    (0x502eb7, h('888424e40c0000'), h('898424e40c0000')),
    (0x502e7b, h('8b0dfc816e00668b1500826e0089088a0d02826e00'), h('8b0dfd816e00668b1501826e0089088a0d03826e00')),
    (0x502eda, h('8b0df4816e00668b15f8816e0089088a0dfa816e0066895004884806'),
     h('8b0df4816e0089088b0df8816e008948048a0dfc816e008848089090')),
    (0x6e81f4, h('a145a468a74c0000a145ad78c2b30000'), DEMAND_TAILS),
]
assert len(DEMAND_TAILS) == 16
# For tools/exestr.py (survey of the original EXE):
#   LOAD_DROP  code ranges whose loads are no inlined string copies any more (or never were:
#              0x4c3384.. is a 13-byte struct copy that starts at 魏)
#   REF_ADD    {address of a new imm32 / of a head that copies its whole slot: (string VA, kind)};
#              kind 'load' = in place only, the whole slot is copied
#   STR_SKIP   data ranges this file writes itself
LOAD_DROP = [(0x40ced4, 0x40cf23), (0x4eedbc, 0x4eee1c), (0x5005f3, 0x500652), (0x502e27, 0x502ef6),
             (0x4c3384, 0x4c33a8)]
REF_ADD = {0x40ced5: (0x6d0c6c, 'mov'), 0x40cef6: (0x6d0c64, 'mov'), 0x40cf0d: (0x6d0c5c, 'mov'),
           0x4eedc0: (0x6da098, 'movm'), 0x4eede0: (0x6da0a0, 'movm'), 0x4eee00: (0x6da0a8, 'movm'),
           0x5005f4: (0x6da06c, 'mov'), 0x500619: (0x6da07c, 'mov'), 0x500632: (0x6da084, 'mov'),
           0x502e28: (0x6d9fdc, 'load'), 0x502e4c: (0x6d9fd4, 'load'), 0x502ea7: (0x6d9fb0, 'load')}
LOAD_WIDE = {at for at, (va, k) in REF_ADD.items() if k == 'load'}
STR_SKIP = [(0x6e81f4, 0x6e8204)]

# --- list separators ----------------------------------------------------------------------------
# 、 (0x6e8130) and ‧ (0x6e6fd0) between the items of lists the EXE builds ("Forces taking part: A、B",
# also as inlined 3-byte strcat): punctuation only, so not in the string survey -> ", " in place.
DATA += [
    (0x6e8130, h('a14200'), b', \0'),
    (0x6e6fd0, h('a14500'), b', \0'),
]

# --- council: list of the city's priority works ---------------------------------------------------
# 0x52fda0 (work council, message 7.114 "our priorities are ...") joins up to four work names (table
# 0x742c20: Cultivate, Commerce, Tech, Fortify) in a 32-byte stack buffer right under the stack cookie:
# all four = 23 bytes in Chinese, 35 in English -> the game died (player's S8CRASH.TXT, stack guard at
# 0x530039). The frame grows by 0x20 (buffer 64 bytes; it stays at the bottom, so only the frame size,
# the cookie's and the argument's offsets change).
DATA += [
    (0x52fda0, h('83ec24'), h('83ec44')),                               # sub esp, 0x24
    (0x52fdaa, h('89442420'), h('89442440')),                           # store the cookie
    (0x52fe32, h('8b442430'), h('8b442450')),                           # the argument
    (0x53002e, h('8b4c2420'), h('8b4c2440')),                           # cookie, exit 1
    (0x530039, h('83c424'), h('83c444')),
    (0x530046, h('8b4c2430'), h('8b4c2450')),                           # cookie, exit 2
    (0x530056, h('83c424'), h('83c444')),
]
