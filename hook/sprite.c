/* Text sprites: names drawn into a small bitmap (status panel Force / Pref., officer lists, ...).

   0x42aea0 (cdecl: width, height, text, colour, ...) creates a text sprite: a bitmap of width x height
   the text is drawn into with DrawText (left, single line). The callers size it from the Chinese string
   (strlen x 8 for the 16 px font: 張角 -> 32 px), so the English name, put in by hook.c's DrawText
   dictionary at draw time, had to be squeezed into the Chinese width ("Zhang Jiao" in 32 px).

   sprite_fix() runs first: when the text is a dictionary name, the sprite gets the English string and
   a width by the same rule (strlen x height / 2, a multiple of 4), at most SPRITE_CAP px (the panel
   field boxes hold 4 Chinese characters = 64 px) unless the Chinese one was wider already.
   hook.c's fit_font still condenses a name that needs more than the sprite.

   Installed by sprite_init() (koeicda.c, after the decryption): a JMP at 0x42aea0 to sprite_stub, which
   runs the 10 bytes it replaced and jumps back to 0x42aeaa. */
typedef unsigned char u8;
typedef unsigned int u32;
typedef int BOOL;
#define WINAPI __stdcall
__declspec(dllimport) BOOL WINAPI VirtualProtect(void *, u32, u32, u32 *);
__declspec(dllimport) BOOL WINAPI FlushInstructionCache(void *, const void *, u32);
__declspec(dllimport) void *WINAPI GetCurrentProcess(void);

char *hook_xlat(const char *s, char *out);              /* hook.c: names dictionary (4096-byte out) */
void hook_note(const char *s, u32 a, u32 b);

#define SPRITE_VA  0x42aea0
#define SPRITE_CAP 64

static char sbuf[4096];          /* the game copies the text (CString at sprite+0x3c) */

void sprite_fix(int *a)          /* a[0] width, a[1] height, a[2] text */
{
    const char *s = (const char *)a[2];
    if (!s || a[1] <= 0 || a[1] > 64) return;
    char *e = hook_xlat(s, sbuf);
    if (!e) return;
    int n = 0;
    while (e[n]) n++;
    int w = (n * a[1] / 2 + 3) & ~3;
    int cap = a[0] > SPRITE_CAP ? a[0] : SPRITE_CAP;
    if (w > cap) w = cap & ~3;
    if (w > a[0]) a[0] = w;
    a[2] = (int)e;
}

__attribute__((naked)) static void sprite_stub(void)
{
    __asm__("leal 4(%esp), %eax\n"
            "pushl %eax\n"
            "calll _sprite_fix\n"
            "addl $4, %esp\n"
            "pushl %ebp\n"                 /* the replaced bytes */
            "movl %esp, %ebp\n"
            "pushl $-1\n"
            "pushl $0x69549a\n"
            "movl $0x42aeaa, %eax\n"       /* eax is loaded from fs:[0] right there */
            "jmpl *%eax\n");
}

void sprite_init(void)
{
    static const u8 head[] = {0x55, 0x8b, 0xec, 0x6a, 0xff, 0x68, 0x9a, 0x54, 0x69, 0x00};
    u8 *at = (u8 *)SPRITE_VA;
    u32 old, rel = (u32)sprite_stub - (SPRITE_VA + 5);
    for (unsigned i = 0; i < sizeof head; i++)
        if (at[i] != head[i]) { hook_note("sprite: function differs, not hooked", SPRITE_VA, 0); return; }
    VirtualProtect(at, 5, 0x40, &old);
    at[0] = 0xe9;
    for (int k = 0; k < 4; k++) at[1 + k] = (u8)(rel >> (8 * k));
    VirtualProtect(at, 5, old, &old);
    FlushInstructionCache(GetCurrentProcess(), at, 5);
    hook_note("sprite: hooked", SPRITE_VA, (u32)sprite_stub);
}
