/* Changed data files (m_msg.s8, G_*.s8 ...) for San8WPK.exe, without touching the Steam files.

   SAN8EN.PAK (next to our DLL; tools/s8pak.py) holds one diff per changed file against Koei's
   original. data_init() (koeicda.c, once the EXE is decrypted and before it opens any data file):
   for each entry, if english\<name> already holds the expected result (size + CRC-32) it is used;
   else the original in the game folder is checked (size + CRC-32: the Steam release we diffed
   against), the diff applied and the result written to english\<name>. Files that don't check out
   are skipped (logged), the game then reads the Chinese original.
   h_CreateFileA (EXE import, all of MFC's CFile::Open) opens english\<name> instead of <name>
   (any folder, any case) when it is opened without write access and the entry is ready.

   The entry "@LAUNCHER" is not a data file: it is a diff against San8WPK_Launcher.exe (Steam's launcher
   window, a separate MFC program) that gives San8WPK_LauncherLOC.dll in the game folder, the language
   resource DLL MFC loads by itself at the launcher's next start (tools/launcher.py). */
typedef unsigned char u8;
typedef unsigned int u32;
typedef int BOOL;
typedef void *HANDLE;
#define WINAPI __stdcall
#define BAD ((HANDLE)-1)

__declspec(dllimport) HANDLE WINAPI CreateFileA(const char *, u32, u32, void *, u32, u32, HANDLE);
__declspec(dllimport) BOOL WINAPI ReadFile(HANDLE, void *, u32, u32 *, void *);
__declspec(dllimport) BOOL WINAPI WriteFile(HANDLE, const void *, u32, u32 *, void *);
__declspec(dllimport) u32 WINAPI GetFileSize(HANDLE, u32 *);
__declspec(dllimport) BOOL WINAPI CloseHandle(HANDLE);
__declspec(dllimport) BOOL WINAPI CreateDirectoryA(const char *, void *);
__declspec(dllimport) BOOL WINAPI MoveFileExA(const char *, const char *, u32);
__declspec(dllimport) BOOL WINAPI DeleteFileA(const char *);
__declspec(dllimport) void *WINAPI VirtualAlloc(void *, u32, u32, u32);
__declspec(dllimport) BOOL WINAPI VirtualFree(void *, u32, u32);
__declspec(dllimport) u32 WINAPI GetModuleFileNameA(HANDLE, char *, u32);
void hook_note(const char *s, u32 a, u32 b);

#define MAXF 64
#define DIRNAME "english\\"
static struct { char name[16]; int ready, used; } files[MAXF];
static int nfiles;
static char dir[300];          /* game folder with trailing slash */
static int dirlen;
static HANDLE (WINAPI *o_CreateFileA)(const char *, u32, u32, void *, u32, u32, HANDLE);

static u32 crctab[256];
static u32 crc32(const u8 *p, u32 n)
{
    u32 c = 0xffffffffu;
    if (!crctab[1])
        for (u32 i = 0; i < 256; i++) {
            u32 v = i;
            for (int k = 0; k < 8; k++) v = v & 1 ? 0xedb88320u ^ (v >> 1) : v >> 1;
            crctab[i] = v;
        }
    while (n--) c = crctab[(c ^ *p++) & 0xff] ^ (c >> 8);
    return ~c;
}

static int lower(int c) { return c >= 'A' && c <= 'Z' ? c + 32 : c; }
static int eqi(const char *a, const char *b)
{
    for (; lower((u8)*a) == lower((u8)*b); a++, b++)
        if (!*a) return 1;
    return 0;
}
static u32 rd32(const u8 *p) { return p[0] | p[1] << 8 | p[2] << 16 | (u32)p[3] << 24; }

static char *path(char *out, const char *sub, const char *name, const char *ext)
{
    char *o = out;
    for (int i = 0; i < dirlen; i++) *o++ = dir[i];
    while (*sub) *o++ = *sub++;
    while (*name) *o++ = *name++;
    while (*ext) *o++ = *ext++;
    *o = 0;
    return out;
}

/* whole file into new memory (VirtualFree it); 0 if missing */
static u8 *load(const char *p, u32 *size)
{
    HANDLE h = o_CreateFileA(p, 0x80000000u, 1, 0, 3, 0x80, 0);
    u8 *m;
    u32 got;
    if (h == BAD) return 0;
    *size = GetFileSize(h, 0);
    m = VirtualAlloc(0, *size + 1, 0x3000, 0x04);
    if (m && (!ReadFile(h, m, *size, &got, 0) || got != *size)) { VirtualFree(m, 0, 0x8000); m = 0; }
    CloseHandle(h);
    return m;
}

static u32 uleb(const u8 **p, const u8 *end)
{
    u32 v = 0;
    for (int s = 0; *p < end && s < 35; s += 7) {
        u8 b = *(*p)++;
        v |= (u32)(b & 0x7f) << s;
        if (!(b & 0x80)) return v;
    }
    return 0xffffffffu;
}

/* apply ops to old -> out (new_size bytes); 1 if well-formed */
static int apply(const u8 *old, u32 osz, const u8 *p, const u8 *end, u8 *out, u32 nsz)
{
    u32 o = 0, last = 0;
    while (p < end) {
        u8 t = *p++;
        u32 n, z, src;
        if (t == 2) return o == nsz;
        n = uleb(&p, end);
        if (n > nsz - o) return 0;
        if (t == 0) {
            if (n > (u32)(end - p)) return 0;
            for (u32 i = 0; i < n; i++) out[o++] = *p++;
        } else if (t == 1) {
            z = uleb(&p, end);
            src = z & 1 ? last - (z >> 1) - 1 : last + (z >> 1);
            if (src > osz || n > osz - src) return 0;
            for (u32 i = 0; i < n; i++) out[o++] = old[src + i];
            last = src + n;
        } else return 0;
    }
    return 0;
}

static int write_file(const char *p, const u8 *m, u32 n)
{
    char tmp[340];
    u32 w;
    int i = 0;
    HANDLE h;
    for (; p[i]; i++) tmp[i] = p[i];
    for (const char *e = ".tmp"; *e; ) tmp[i++] = *e++;
    tmp[i] = 0;
    h = o_CreateFileA(tmp, 0x40000000u, 0, 0, 2 /* CREATE_ALWAYS */, 0x80, 0);
    if (h == BAD) return 0;
    BOOL ok = WriteFile(h, m, n, &w, 0) && w == n;
    CloseHandle(h);
    if (ok && MoveFileExA(tmp, p, 1 /* REPLACE_EXISTING */)) return 1;
    DeleteFileA(tmp);
    return 0;
}

/* one entry: 1 ready, 0 skipped */
static int prepare(const u8 *e, const u8 *pak, u32 paksz)
{
    char name[16], cp[340], op[340];
    u32 osz = rd32(e + 16), ocrc = rd32(e + 20), nsz = rd32(e + 24), ncrc = rd32(e + 28);
    u32 off = rd32(e + 32), len = rd32(e + 36), sz;
    u8 *old, *cur, *out;
    int ok = 0;
    const char *src = name;
    for (int i = 0; i < 15; i++) name[i] = (char)e[i];
    name[15] = 0;
    path(cp, DIRNAME, name, "");
    if (name[0] == '@') {                                /* "@LAUNCHER": see the top of the file */
        src = "San8WPK_Launcher.exe";
        path(cp, "", "San8WPK_LauncherLOC.dll", "");
    }
    if ((cur = load(cp, &sz))) {                         /* already built */
        ok = sz == nsz && crc32(cur, sz) == ncrc;
        VirtualFree(cur, 0, 0x8000);
        if (ok) return 1;
    }
    if (off > paksz || len > paksz - off) { hook_note("data: bad pack entry", off, len); return 0; }
    if (!(old = load(path(op, "", src, ""), &sz))) { hook_note("data: original missing", 0, 0); return 0; }
    if (sz != osz || crc32(old, sz) != ocrc) {
        hook_note("data: original differs (size, crc)", sz, crc32(old, sz));
        VirtualFree(old, 0, 0x8000);
        return 0;
    }
    if ((out = VirtualAlloc(0, nsz + 1, 0x3000, 0x04))) {
        if (!apply(old, osz, pak + off, pak + off + len, out, nsz) || crc32(out, nsz) != ncrc)
            hook_note("data: diff failed", nsz, 0);
        else if (!write_file(cp, out, nsz))
            hook_note("data: can't write english folder file", nsz, 0);
        else ok = 1;
        VirtualFree(out, 0, 0x8000);
    }
    VirtualFree(old, 0, 0x8000);
    return ok;
}

void data_init(HANDLE self, void *real_CreateFileA)
{
    char pp[340];
    u8 *pak;
    u32 paksz, n;
    o_CreateFileA = real_CreateFileA;
    GetModuleFileNameA(self, dir, 260);
    for (int i = 0; dir[i]; i++) if (dir[i] == '\\' || dir[i] == '/') dirlen = i + 1;
    dir[dirlen] = 0;
    if (!(pak = load(path(pp, "", "SAN8EN.PAK", ""), &paksz))) { hook_note("data: no SAN8EN.PAK", 0, 0); return; }
    if (paksz < 12 || rd32(pak) != 0x4e453853u /* "S8EN" */ || rd32(pak + 4) != 1
        || (n = rd32(pak + 8)) > MAXF || 12 + 40 * n > paksz) {
        hook_note("data: bad SAN8EN.PAK", paksz, 0);
        VirtualFree(pak, 0, 0x8000);
        return;
    }
    path(pp, DIRNAME, "", "");
    CreateDirectoryA(pp, 0);
    for (u32 k = 0; k < n; k++) {
        const u8 *e = pak + 12 + 40 * k;
        for (int i = 0; i < 15; i++) files[nfiles].name[i] = (char)e[i];
        files[nfiles].ready = prepare(e, pak, paksz);
        hook_note(files[nfiles].name, files[nfiles].ready, rd32(e + 24));
        nfiles++;
    }
    VirtualFree(pak, 0, 0x8000);
}

HANDLE WINAPI h_CreateFileA(const char *p, u32 acc, u32 share, void *sa, u32 disp, u32 fl, HANDLE t)
{
    if (p && !(acc & 0x40000000u)) {              /* no GENERIC_WRITE */
        const char *b = p;
        char np[340];
        for (const char *q = p; *q; q++) if (*q == '\\' || *q == '/' || *q == ':') b = q + 1;
        for (int k = 0; k < nfiles; k++)
            if (files[k].ready && eqi(b, files[k].name)) {
                if (!files[k].used++) hook_note("data: opened english copy", k, acc);
                return o_CreateFileA(path(np, DIRNAME, files[k].name, ""), acc, share, sa, disp, fl, t);
            }
    }
    return o_CreateFileA(p, acc, share, sa, disp, fl, t);
}
