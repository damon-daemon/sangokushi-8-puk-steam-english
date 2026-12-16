/* Battle map text that the game cuts by byte counts made for Chinese.

   1. Stage battles (PK Tactical Campaign): the place name of the battle HUD and its callers.

   0x5c6600 (thiscall) returns the place of the current battle. For a stage battle it takes the stage
   title (message 0x118 / stage + 4, "陽平關之戰") and copies it up to its 之 (no 之 in the first 12
   bytes: 4 bytes) into the global 0xbe9264. The English titles ("Battle of Yangping Pass") have no 之,
   so the HUD showed "Batt".

   stage_place() does the same for Big5 titles and for English ones drops the lead-in up to the last
   " of " / " from " (and a leading "the "): "Yangping Pass", "Han River", "Hanzhong". Result at most
   STAGE_MAX bytes: caller 0x6295d1 sprintf's it into a stack buffer of 60 bytes (to the cookie); the
   others use CStrings or the 1200-byte message slots.

   Installed by battle_init() (koeicda.c, after the decryption): a JMP at 0x5c6623 (stage path, eax =
   stage index, nothing pushed yet) to stage_stub, which returns stage_place(eax) to the caller.

   2. Unit hover panel (0x5fef0c): the unit kind ("攻擊方正規軍") is shown in the two header boxes as
   Left(6) / Right(6) (攻擊方 | 正規軍): "Attacker main" gave "Attack" | "r main". The two calls
   (CString Left 0x433640 / Right 0x467150, thiscall ecx = source, args out, n) go through split
   stubs: an ASCII text with a space is split there ("Attacker" | "main"); anything else as before.

   3. Failed tactic speech (0x60ce80, message 0x26 / 0x3e "What luck! X's %s seems to have failed."):
   sprintf(buf, tactic name) at 0x60ceff into an 8-byte stack buffer right below the stack cookie. The
   Chinese names are 4 bytes; "Surprise", "Spear Wall", "Fire Arrow", "Arrow Storm", "Rockfall",
   "Witchcraft" overran it -> the cookie check at the return ended the game (player report after v0.9.4,
   S8CRASH.TXT: stack guard at 0x60cf84). Now the call copies into tacbuf (ours, 32 bytes) and the message
   argument (lea ecx, [esp+0x18]; push ecx at 0x60cf44) becomes push tacbuf: the stack buffer stays unused. */
typedef unsigned char u8;
typedef unsigned int u32;
typedef int BOOL;
#define WINAPI __stdcall
__declspec(dllimport) BOOL WINAPI VirtualProtect(void *, u32, u32, u32 *);
__declspec(dllimport) BOOL WINAPI FlushInstructionCache(void *, const void *, u32);
__declspec(dllimport) void *WINAPI GetCurrentProcess(void);

void hook_note(const char *s, u32 a, u32 b);

#define STAGE_VA  0x5c6623
#define STAGE_MAX 31

typedef const char *(__cdecl *getmsg_t)(int, int);
static char place[STAGE_MAX + 1];

static int has_at(const char *s, int i, const char *w)
{
    for (int k = 0; w[k]; k++)
        if (s[i + k] != w[k]) return 0;
    return 1;
}

char *stage_place(int idx)
{
    const u8 *s = (const u8 *)((getmsg_t)0x422980)(0x118, idx + 4);
    int n = 0, start = 0, len;
    if (!s) s = (const u8 *)"";
    while (s[n]) n++;
    if (s[0] >= 0x80) {                    /* Big5: as the game, up to the last 之 in bytes 0..11 */
        len = 4;
        for (int i = 0; i < 12 && i + 1 < n; i++)
            if (s[i] == 0xa4 && s[i + 1] == 0xa7) len = i;
    } else {
        for (int i = 0; i < n; i++) {
            if (has_at((const char *)s, i, " of ")) start = i + 4;
            else if (has_at((const char *)s, i, " from ")) start = i + 6;
        }
        if (has_at((const char *)s, start, "the ")) start += 4;
        len = n - start;
    }
    if (len > n - start) len = n - start;
    if (len > STAGE_MAX) len = STAGE_MAX;
    for (int i = 0; i < len; i++) place[i] = (char)s[start + i];
    place[len] = 0;
    return place;
}

__attribute__((naked)) static void stage_stub(void)
{
    __asm__("pushl %eax\n"
            "calll _stage_place\n"
            "addl $4, %esp\n"
            "retl\n");
}

/* n for Left (right = 0) or Right (right = 1) of s: the parts around the first space of English text */
int split_n(const char *s, int n, int right)
{
    int len = 0, sp = -1;
    if (!s || n != 6) return n;
    for (; s[len]; len++) {
        if ((u8)s[len] >= 0x80) return n;
        if (s[len] == ' ' && sp < 0) sp = len;
    }
    if (sp < 0) return n;
    return right ? len - sp - 1 : sp;
}

__attribute__((naked)) static void left_stub(void)
{
    __asm__("pushl %ecx\n"
            "pushl $0\n"
            "pushl 16(%esp)\n"              /* n */
            "pushl (%ecx)\n"                /* the CString's text */
            "calll _split_n\n"
            "addl $12, %esp\n"
            "popl %ecx\n"
            "movl %eax, 8(%esp)\n"
            "movl $0x433640, %eax\n"
            "jmpl *%eax\n");
}

__attribute__((naked)) static void right_stub(void)
{
    __asm__("pushl %ecx\n"
            "pushl $1\n"
            "pushl 16(%esp)\n"
            "pushl (%ecx)\n"
            "calll _split_n\n"
            "addl $12, %esp\n"
            "popl %ecx\n"
            "movl %eax, 8(%esp)\n"
            "movl $0x467150, %eax\n"
            "jmpl *%eax\n");
}

static void put_call(u32 va, u32 want, void *to)          /* redirect one E8 call to `to` */
{
    u8 *at = (u8 *)va;
    u32 old, cur = va + 5 + *(u32 *)(at + 1), rel = (u32)to - (va + 5);
    if (at[0] != 0xe8 || cur != want) { hook_note("battle: call differs, not hooked", va, cur); return; }
    VirtualProtect(at, 5, 0x40, &old);
    for (int k = 0; k < 4; k++) at[1 + k] = (u8)(rel >> (8 * k));
    VirtualProtect(at, 5, old, &old);
    FlushInstructionCache(GetCurrentProcess(), at, 5);
}

static char tacbuf[32];

int tac_copy(char *dst, const char *src)              /* cdecl, in place of sprintf(dst, src) */
{
    int n = 0;
    (void)dst;
    while (src && src[n] && n < (int)sizeof tacbuf - 1) { tacbuf[n] = src[n]; n++; }
    tacbuf[n] = 0;
    return n;
}

static int put_push(u32 va, const u8 *want, unsigned nwant, u32 imm)   /* 5 bytes -> push imm32 */
{
    u8 *at = (u8 *)va;
    u32 old;
    for (unsigned i = 0; i < nwant; i++)
        if (at[i] != want[i]) { hook_note("battle: bytes differ, not patched", va, at[i]); return 0; }
    VirtualProtect(at, 5, 0x40, &old);
    at[0] = 0x68;
    for (int k = 0; k < 4; k++) at[1 + k] = (u8)(imm >> (8 * k));
    VirtualProtect(at, 5, old, &old);
    FlushInstructionCache(GetCurrentProcess(), at, 5);
    return 1;
}

void battle_init(void)
{
    static const u8 lea_push[] = {0x8d, 0x4c, 0x24, 0x18, 0x51};
    const u8 *c = (const u8 *)0x60ceff;                  /* both or neither */
    if (c[0] == 0xe8 && 0x60cf04 + *(const u32 *)(c + 1) == 0x67f2b3 &&
        put_push(0x60cf44, lea_push, sizeof lea_push, (u32)tacbuf))
    {
        put_call(0x60ceff, 0x67f2b3, tac_copy);
        hook_note("battle: tactic name copy patched", 0x60ceff, (u32)tacbuf);
    } else
        hook_note("battle: tactic name copy not patched", 0x60ceff, 0);
    put_call(0x5fef17, 0x433640, left_stub);
    put_call(0x5fef2c, 0x467150, right_stub);
    static const u8 head[] = {0x56, 0xbe, 0x04, 0x00, 0x00, 0x00, 0x57, 0x03, 0xc6};
    u8 *at = (u8 *)STAGE_VA;
    u32 old, rel = (u32)stage_stub - (STAGE_VA + 5);
    for (unsigned i = 0; i < sizeof head; i++)
        if (at[i] != head[i]) { hook_note("stage: function differs, not hooked", STAGE_VA, 0); return; }
    VirtualProtect(at, 5, 0x40, &old);
    at[0] = 0xe9;
    for (int k = 0; k < 4; k++) at[1 + k] = (u8)(rel >> (8 * k));
    VirtualProtect(at, 5, old, &old);
    FlushInstructionCache(GetCurrentProcess(), at, 5);
    hook_note("battle: hooked", STAGE_VA, (u32)stage_stub);
}
