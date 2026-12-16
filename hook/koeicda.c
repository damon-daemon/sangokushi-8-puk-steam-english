/* Our koeicda.dll for the Steam San8WPK.exe: text hook (hook.c) + runtime patches of the EXE's code.

   The 20 CDAudio* exports are PE forwarders to Koei's original DLL, renamed koeicda_orig.dll by the
   installer (build.sh: /export:CDAudioX=koeicda_orig.CDAudioX), so sound behaves exactly as before
   (Koei's DLL is byte-identical to VII's; San8WPK.exe imports 7 of the exports; music is BGMnn.wav).

   San8WPK.exe is wrapped by SteamStub (3.1, x86): its .text is AES-encrypted on disk and decrypted
   by the stub in .bind *after* the loader has run our DllMain. Import-table hooks (hook.c) work from
   DllMain (the IAT is in .rdata, not encrypted); patches to code bytes have to wait. The first thing
   the decrypted program does at its entry point (0x68133e: __security_init_cookie) is call
   GetSystemTimeAsFileTime (0x68bf05) through the IAT: we hook that entry, and on each call until done check
   that the code is decrypted (known bytes at the entry point) and then apply exe_patches()
   (exepatch.c) and data_init() (datafiles.c: patched copies of the changed data files in english\,
   KERNEL32!CreateFileA hooked to open them). The EXE file on disk is never changed.

   Build: see build.sh. */
typedef unsigned char u8;
typedef unsigned int u32;
typedef int BOOL;
typedef void *HANDLE;
#define WINAPI __stdcall

__declspec(dllimport) BOOL WINAPI VirtualProtect(void *, u32, u32, u32 *);

void hook_init(HANDLE self);   /* hook.c: import-table hooks (text) */
void exe_patches(u8 *base);    /* exepatch.c: code/data patches, run once .text is decrypted */
void hook_note(const char *s, u32 a, u32 b);   /* hook.c: log line (TEXTLOG.TXT) */
void msg_init(void);           /* msgtext.c: replaces the message print function */
void test_patch(void);         /* hook.c: test switches (TESTDUEL.TXT) */
void crash_init(void);         /* crash.c: S8CRASH.TXT record when the game dies */
void sprite_init(void);        /* sprite.c: English names in text sprites, wider bitmaps */
void battle_init(void);        /* battle.c: stage place name, unit kind split (Chinese byte counts) */
extern int patch_ok, patch_bad;
void data_init(HANDLE self, void *real_CreateFileA);   /* datafiles.c: english\ copies of changed files */
void *__stdcall h_CreateFileA(const char *, u32, u32, void *, u32, u32, HANDLE);

#define OEP 0x68133e                                      /* call __security_init_cookie; jmp ... */
static const u8 OEP_BYTES[] = { 0xe8, 0x8b, 0xab, 0x00, 0x00, 0xe9, 0x16, 0xfe, 0xff, 0xff };

static void (WINAPI *o_GetSystemTimeAsFileTime)(void *);
static void **gst_slot, **cfa_slot;
static HANDLE self;
static volatile int patched;

static int decrypted(void)
{
    const u8 *p = (const u8 *)OEP;
    for (unsigned i = 0; i < sizeof OEP_BYTES; i++)
        if (p[i] != OEP_BYTES[i]) return 0;
    return 1;
}

static void WINAPI h_GetSystemTimeAsFileTime(void *ft)
{
    if (!patched && decrypted()) {
        u32 old;
        patched = 1;
        exe_patches((u8 *)0x400000);
        msg_init();                                       /* msgtext.c: message print function */
        sprite_init();
        battle_init();
        crash_init();
        test_patch();                                    /* sprite.c: text sprite names */
        hook_note("exe decrypted, patches ok/bad", patch_ok, patch_bad);
        if (cfa_slot) {                                   /* data files, before the game opens any */
            data_init(self, *cfa_slot);
            VirtualProtect(cfa_slot, 4, 0x04, &old);
            *cfa_slot = (void *)h_CreateFileA;
        }
        VirtualProtect(gst_slot, 4, 0x04, &old);          /* done: put the original back */
        *gst_slot = (void *)o_GetSystemTimeAsFileTime;
    }
    o_GetSystemTimeAsFileTime(ft);
}

static int streqi(const char *a, const char *b)
{
    for (;; a++, b++) {
        if ((*a | 0x20) != (*b | 0x20)) return 0;
        if (!*a) return 1;
    }
}

/* find the EXE's import slots KERNEL32!CreateFileA, hook KERNEL32!GetSystemTimeAsFileTime */
static void hook_trigger(u8 *base)
{
    u32 pe = *(u32 *)(base + 0x3c), irva = *(u32 *)(base + pe + 0x80);
    for (u32 *d = (u32 *)(base + irva); d[3]; d += 5) {
        if (!streqi((const char *)(base + d[3]), "KERNEL32.dll")) continue;
        u32 *names = (u32 *)(base + (d[0] ? d[0] : d[4]));
        void **iat = (void **)(base + d[4]);
        for (int i = 0; names[i]; i++) {
            if (names[i] & 0x80000000) continue;
            if (streqi((const char *)(base + names[i] + 2), "CreateFileA")) cfa_slot = &iat[i];
            if (streqi((const char *)(base + names[i] + 2), "GetSystemTimeAsFileTime")) {
                u32 old;
                gst_slot = &iat[i];
                o_GetSystemTimeAsFileTime = (void (WINAPI *)(void *))iat[i];
                VirtualProtect(gst_slot, 4, 0x04, &old);
                *gst_slot = (void *)h_GetSystemTimeAsFileTime;
            }
        }
    }
}

BOOL WINAPI DllMain(HANDLE inst, u32 reason, void *res)
{
    (void)res;
    if (reason == 1) {
        u8 *peb, *exe;
        __asm__("movl %%fs:0x30, %0" : "=r"(peb));
        exe = *(u8 **)(peb + 8);
        self = inst;
        hook_init(inst);
        if (exe == (u8 *)0x400000) hook_trigger(exe);
        hook_note("koeicda loaded, trigger slot", (u32)gst_slot, decrypted());
    }
    return 1;
}
