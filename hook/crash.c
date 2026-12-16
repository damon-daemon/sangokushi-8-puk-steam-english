/* Crash record: when the game dies, a few lines go to S8CRASH.TXT in the game folder (the working
   directory), so that a player's report can name the place. Nothing is written in a normal run.

   - A vectored handler notes access violations and the like (first chance: at most MAXREC records a run,
     a record does not always mean the game died).
   - The compiler's stack-guard failure (0x685271, reached by a jump from __security_check_cookie: a local
     buffer was overrun) raises no exception: a JMP there notes the stack and ends the process, as the
     original does.
   - An unhandled-exception filter notes the exception that ends the game (always written).
   Each record: code, address, the process's GDI / USER object counts (Windows stops a process at 10,000
   GDI objects: v0.9.3 leaked fonts), registers and the stack words that point into the game's code. */
typedef unsigned char u8;
typedef unsigned int u32;
typedef int BOOL;
typedef void *HANDLE;
#define WINAPI __stdcall
__declspec(dllimport) BOOL WINAPI VirtualProtect(void *, u32, u32, u32 *);
__declspec(dllimport) BOOL WINAPI FlushInstructionCache(void *, const void *, u32);
__declspec(dllimport) void *WINAPI GetCurrentProcess(void);
__declspec(dllimport) HANDLE WINAPI CreateFileA(const char *, u32, u32, void *, u32, u32, HANDLE);
__declspec(dllimport) BOOL WINAPI WriteFile(HANDLE, const void *, u32, u32 *, void *);
__declspec(dllimport) BOOL WINAPI CloseHandle(HANDLE);
__declspec(dllimport) BOOL WINAPI TerminateProcess(HANDLE, u32);
__declspec(dllimport) void *WINAPI AddVectoredExceptionHandler(u32, void *);
__declspec(dllimport) void *WINAPI SetUnhandledExceptionFilter(void *);
__declspec(dllimport) u32 WINAPI GetGuiResources(HANDLE, u32);

#define GSFAIL_VA 0x685271
#define MAXREC 8
#define TEXT_LO 0x401000u
#define TEXT_HI 0x6c0000u

static char line[2048];
static int lp, nrec;
extern u8 __ImageBase;

static void put(const char *s) { while (*s && lp < (int)sizeof line - 12) line[lp++] = *s++; }
static void hex(u32 v)
{
    for (int i = 28; i >= 0; i -= 4) line[lp++] = "0123456789abcdef"[(v >> i) & 15];
    line[lp++] = ' ';
}

static void record(const char *what, u32 code, u32 ip, u32 addr, const u32 *reg, const u32 *sp)
{
    u32 n, self = (u32)&__ImageBase;
    HANDLE f;
    if (nrec++ >= MAXREC) return;
    lp = 0;
    put(what); put(" code "); hex(code); put("at "); hex(ip); put("addr "); hex(addr);
    put("dll "); hex(self);
    put("gdi "); hex(GetGuiResources(GetCurrentProcess(), 0)); put("user "); hex(GetGuiResources(GetCurrentProcess(), 1));
    if (reg) { put("\r\n  eax ecx edx ebx esi edi ebp esp: "); for (int i = 0; i < 8; i++) hex(reg[i]); }
    put("\r\n  stack: ");
    u32 top;
    __asm__("movl %%fs:4, %0" : "=r"(top));                       /* TEB StackBase */
    for (int i = 0, k = 0; sp && i < 4096 && k < 48; i++) {
        u32 v;
        if ((u32)(sp + i) >= top) break;
        v = sp[i];
        if ((v >= TEXT_LO && v < TEXT_HI) || (v >= self && v < self + 0x80000)) { hex(v); k++; }
    }
    put("\r\n");
    f = CreateFileA("S8CRASH.TXT", 4 /* FILE_APPEND_DATA */, 3, 0, 4 /* OPEN_ALWAYS */, 0x80, 0);
    if (f != (HANDLE)-1) { WriteFile(f, line, lp, &n, 0); CloseHandle(f); }
}

static void note(const char *what, void **info)
{
    u32 *rec = info[0], *ctx = info[1], code = rec[0], reg[8];
    /* x86 CONTEXT: edi 0x9c, esi 0xa0, ebx 0xa4, edx 0xa8, ecx 0xac, eax 0xb0, ebp 0xb4, eip 0xb8, esp 0xc4 */
    reg[0] = ctx[0xb0 / 4]; reg[1] = ctx[0xac / 4]; reg[2] = ctx[0xa8 / 4]; reg[3] = ctx[0xa4 / 4];
    reg[4] = ctx[0xa0 / 4]; reg[5] = ctx[0x9c / 4]; reg[6] = ctx[0xb4 / 4]; reg[7] = ctx[0xc4 / 4];
    record(what, code, ctx[0xb8 / 4], rec[4] >= 2 ? rec[6] : 0, reg,
           code == 0xc00000fd ? 0 : (const u32 *)(reg[7] & ~3u));
}

static long WINAPI unhandled(void **info)
{
    nrec = 0;
    note("unhandled", info);
    return 0;                                                   /* EXCEPTION_CONTINUE_SEARCH */
}

static long WINAPI veh(void **info)
{
    u32 code = ((u32 *)info[0])[0];
    if (code != 0xc0000005 && code != 0xc000001d && code != 0xc0000094 && code != 0xc0000096 &&
        code != 0xc00000fd && code != 0xc0000409 && code != 0xc0000374)
        return 0;                                               /* EXCEPTION_CONTINUE_SEARCH */
    note("exception", info);
    return 0;
}

void crash_gs(u32 *sp)               /* sp[0] = return address inside the function whose guard failed */
{
    nrec = 0;
    record("stack guard", 0xc0000409, sp[0], 0, 0, sp);
    TerminateProcess(GetCurrentProcess(), 0xc0000409);
}

__attribute__((naked)) static void gs_stub(void)
{
    __asm__("pushl %esp\n"
            "calll _crash_gs\n"
            "int3\n");
}

void crash_init(void)                /* after the decryption */
{
    u8 *at = (u8 *)GSFAIL_VA;
    u32 old, rel = (u32)gs_stub - (GSFAIL_VA + 5);
    AddVectoredExceptionHandler(0, veh);
    SetUnhandledExceptionFilter(unhandled);
    if (*(u32 *)0x67e7ea != 0x81f00d3b || ((u8 *)0x67e7ea)[10] != 0xe9) return;   /* cmp ecx, [cookie] ... jmp */
    VirtualProtect(at, 5, 0x40, &old);
    at[0] = 0xe9;
    for (int k = 0; k < 4; k++) at[1 + k] = (u8)(rel >> (8 * k));
    VirtualProtect(at, 5, old, &old);
    FlushInstructionCache(GetCurrentProcess(), at, 5);
}
