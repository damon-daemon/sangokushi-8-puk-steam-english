/* Text hook for San8WPK.exe, linked into our KOEICDA.DLL (koeicda.c calls hook_init from DllMain).
   Patches San8WPK.exe's import table (as VI's s6hook does).
   Translation: every drawn/measured/window string goes through xlat(): Big5 names (officers,
   places; dict.h from tools/names.py + mkdict.py) are replaced inside the string; a key that is
   the whole string may also be a non-name (kind U).
   DrawTextA word-wraps English (multi-line calls whose text has no Big5 left, or was
   translated) by pixels: message bubbles are measured with DT_CALCRECT first (wrapped at
   WRAP_PX, the bubble's text area) and then drawn in the measured rect (wrapped at its width
   again -> same lines). Mostly-Chinese text (biographies, pre-broken) is not wrapped.
   A translated single line wider than its DrawTextA rect (names in list columns and panels)
   is drawn with a horizontally condensed copy of the font (lfWidth), down to FIT_MIN %.
   Survey logger: when TEXTLOG.TXT (game folder) exists at start-up, every distinct call of the GDI/USER text functions, of the
   window-text functions (most game text is the window text of STATIC child controls, painted by
   user32 itself: SetWindowTextA, WM_SETTEXT, CreateWindowExA) and every font creation is appended
   to it, one line each:
     <fn> c=<caller> s=<first game-code return addresses on the stack> f=<font> x y ... "<text>"
   TEXTLST.TXT then holds the hook entered last (for a freeze or crash inside a hook).
   Text bytes >= 0x20 are written raw (Big5), others as {xx}. Distinct = hash of function,
   caller, position and text; the game redraws the same strings every frame. */
typedef unsigned char u8;
typedef unsigned int u32;
typedef int BOOL;
typedef void *HANDLE;
typedef void *HDC;
#define WINAPI __stdcall

__declspec(dllimport) HANDLE WINAPI CreateFileA(const char *, u32, u32, void *, u32, u32, HANDLE);
__declspec(dllimport) BOOL WINAPI WriteFile(HANDLE, const void *, u32, u32 *, void *);
__declspec(dllimport) u32 WINAPI GetFileAttributesA(const char *);
__declspec(dllimport) BOOL WINAPI VirtualProtect(void *, u32, u32, u32 *);
__declspec(dllimport) u32 WINAPI GetModuleFileNameA(HANDLE, char *, u32);
__declspec(dllimport) int WINAPI GetObjectA(void *, int, void *);
__declspec(dllimport) BOOL WINAPI GetTextMetricsA(void *, void *);
__declspec(dllimport) BOOL WINAPI DeleteObject(void *);
__declspec(dllimport) void *WINAPI SelectObject(void *, void *);
__declspec(dllimport) void *WINAPI GetCurrentObject(void *, u32);

typedef BOOL (WINAPI *TextOutA_t)(HDC, int, int, const char *, int);
typedef BOOL (WINAPI *ExtTextOutA_t)(HDC, int, int, u32, const int *, const char *, u32, const int *);
typedef int (WINAPI *DrawTextA_t)(HDC, const char *, int, int *, u32);
typedef long (WINAPI *TabbedTextOutA_t)(HDC, int, int, const char *, int, int, const int *, int);
typedef BOOL (WINAPI *GetTextExtentPointA_t)(HDC, const char *, int, int *);
typedef void *(WINAPI *CreateFontIndirectA_t)(const void *);
typedef int (WINAPI *DrawTextExA_t)(HDC, char *, int, int *, u32, void *);
typedef void *(WINAPI *CreateFontA_t)(int, int, int, int, int, u32, u32, u32, u32, u32, u32, u32, u32, const char *);
typedef void *(WINAPI *GetCurrentObject_t)(HDC, u32);
typedef void *HWND;
typedef BOOL (WINAPI *SetWindowTextA_t)(HWND, const char *);
typedef BOOL (WINAPI *SetDlgItemTextA_t)(HWND, int, const char *);
typedef long (WINAPI *SendMessageA_t)(HWND, u32, u32, long);
typedef HWND (WINAPI *CreateWindowExA_t)(u32, const char *, const char *, u32, int, int, int, int, HWND, void *, void *, void *);
typedef BOOL (WINAPI *MoveWindow_t)(HWND, int, int, int, int, BOOL);
typedef BOOL (WINAPI *SetWindowPos_t)(HWND, HWND, int, int, int, int, u32);
typedef int (WINAPI *GetDlgCtrlID_t)(HWND);
typedef BOOL (WINAPI *GetClientRect_t)(HWND, int *);
typedef HDC (WINAPI *GetDC_t)(HWND);
typedef int (WINAPI *ReleaseDC_t)(HWND, HDC);
typedef int (WINAPI *GetClassNameA_t)(HWND, char *, int);
typedef long (WINAPI *GetWindowLongA_t)(HWND, int);
typedef int (WINAPI *GetWindowTextA_t)(HWND, char *, int);

static TextOutA_t o_TextOutA;
static ExtTextOutA_t o_ExtTextOutA;
static DrawTextA_t o_DrawTextA;
static TabbedTextOutA_t o_TabbedTextOutA;
static GetTextExtentPointA_t o_GetTextExtentPointA;
static CreateFontIndirectA_t o_CreateFontIndirectA;
static DrawTextExA_t o_DrawTextExA;
static CreateFontA_t o_CreateFontA;
static GetCurrentObject_t o_GetCurrentObject;
static SetWindowTextA_t o_SetWindowTextA;
static SetDlgItemTextA_t o_SetDlgItemTextA;
static SendMessageA_t o_SendMessageA;
static CreateWindowExA_t o_CreateWindowExA;
static MoveWindow_t o_MoveWindow;
static SetWindowPos_t o_SetWindowPos;
static GetDlgCtrlID_t o_GetDlgCtrlID;
static GetClientRect_t o_GetClientRect;
static GetDC_t o_GetDC;
static ReleaseDC_t o_ReleaseDC;
static GetClassNameA_t o_GetClassNameA;
static GetWindowLongA_t o_GetWindowLongA;
static GetWindowTextA_t o_GetWindowTextA;

static HANDLE logf = (HANDLE)-1;
static u32 seen[65536];

static int slen(const char *s) { int n = 0; while (s[n]) n++; return n; }

static char line[2048];
static int lp;
static void put(const char *s) { while (*s && lp < (int)sizeof line - 8) line[lp++] = *s++; }
static void hex(u32 v)
{
    char b[9];
    for (int i = 7; i >= 0; i--, v >>= 4) b[i] = "0123456789abcdef"[v & 15];
    b[8] = 0;
    put(b);
}
static void dec(int v)
{
    char b[12], *p = b + 11;
    int neg = v < 0;
    u32 u = neg ? -(u32)v : (u32)v;
    *p = 0;
    do *--p = '0' + u % 10; while (u /= 10);
    if (neg) *--p = '-';
    put(p);
}
static void text(const char *s, int n)
{
    put("\"");
    for (int i = 0; i < n && lp < (int)sizeof line - 16; i++) {
        u8 c = s[i];
        if (c >= 0x81 && c <= 0xfe && i + 1 < n) { line[lp++] = c; line[lp++] = s[++i]; }   /* Big5 pair */
        else if (c >= 0x20 && c != '"' && c != '{') line[lp++] = c;
        else { put("{"); line[lp++] = "0123456789abcdef"[c >> 4]; line[lp++] = "0123456789abcdef"[c & 15]; put("}"); }
    }
    put("\"");
}

/* San8WPK.exe (Steam build): the game's own code is 0x401000..GAME_END (approximate: the statically
   linked MFC 8 / CRT follows, its first file-name asserts are referenced from 0x66aee9; to refine).
   A few MFC inline wrappers were linked into that range: their return addresses are not "game
   callers" (0x45abae = CDC::DrawText's ::DrawTextA call, ret 0x10). */
#define GAME_END 0x667000
#define MFC_DRAWTEXT_RET 0x45abae
/* VII's caller-specific layouts (help popups, bio panel), not yet found in VIII: 0 = off */
#define POPUP_CALC_CALLER 0
#define POPUP_DRAW_CALLER 0
static int in_game(u32 v)
{
    return v > 0x401000 && v < GAME_END && v != MFC_DRAWTEXT_RET;
}

/* caller + the first 3 return addresses into the game's own code found on the stack */
static void head(const char *fn, void *caller, u32 *sp, HDC dc)
{
    lp = 0;
    put(fn); put(" c="); hex((u32)caller); put(" s=");
    int k = 0;
    for (int i = 0; i < 160 && k < 3; i++) {
        u32 v = sp[i];
        if (in_game(v)) { if (k) put(","); hex(v); k++; }
    }
    if (dc && o_GetCurrentObject) { put(" f="); hex((u32)o_GetCurrentObject(dc, 6)); }
}

static int fresh(u32 h)
{
    u32 i = h & 0xffff;
    if (seen[i] == h) return 0;
    seen[i] = h;
    return 1;
}
static u32 mix(u32 h, const char *s, int n)
{
    for (int i = 0; i < n; i++) h = (h ^ (u8)s[i]) * 16777619u;
    return h;
}

static void flush(void)
{
    u32 w;
    put("\r\n");
    WriteFile(logf, line, lp, &w, 0);
}

#define ON (logf != (HANDLE)-1)

/* TEXTLST.TXT (written while the log is on): the hook entered last, for a freeze or crash inside one */
__declspec(dllimport) u32 WINAPI SetFilePointer(HANDLE, long, long *, u32);
static HANDLE lastf = (HANDLE)-1;
static void tr(const char *fn, void *caller)
{
    if (lastf == (HANDLE)-1) return;
    char b[48]; int n = 0; u32 w, v = (u32)caller;
    while (*fn && n < 24) b[n++] = *fn++;
    b[n++] = ' ';
    for (int i = 7; i >= 0; i--) b[n++] = "0123456789abcdef"[(v >> (4 * i)) & 15];
    while (n < 40) b[n++] = ' ';
    SetFilePointer(lastf, 0, 0, 0);
    WriteFile(lastf, b, n, &w, 0);
}
#define TR(fn) tr(fn, __builtin_return_address(0))

#define CAP 4096
#define WRAP_PX 384     /* DT_CALCRECT without a rect: the scenario description box (24 chars of 16 px) */
#define WRAP_MIN 80
static char wbuf[CAP], wsrc[CAP], buf1[CAP], buf2[CAP];

static int lead(u8 c) { return c >= 0x81 && c <= 0xfe; }

/* dict.h (mkdict.py): struct ent DICT[NDICT] sorted by (h, klen), h = FNV-1a 64 of the Big5 key
   (the DLL carries no Chinese); LENS[NLENS] = the distinct key lengths of kind-N keys, longest first */
typedef unsigned long long u64;
struct ent { u64 h; const char *e; u8 klen; u8 name; };
#include "dict.h"

/* namein.c: pinyin names */
int namein_run(const u8 *s, int n, char *out, int cap, int *olen);
int namein_is_hz(const u8 *s, int n);
u32 namein_limit(HWND w, int ctrl_id);
int namein_tracked(HWND w);
void namein_settext(HWND w, const char *s, const char *e, int edit);
static int is_edit(HWND w);
int namein_convert(HWND w, const char *s, char *out, int cap);

static u64 fnv64(const char *s, int n)
{
    u64 h = 0xcbf29ce484222325ull;
    for (int i = 0; i < n; i++) h = (h ^ (u8)s[i]) * 0x100000001b3ull;
    return h;
}

/* exact key s[0..n) -> entry or 0 */
static const struct ent *find(const char *s, int n)
{
    if (n <= 0 || n > 255) return 0;
    u64 h = fnv64(s, n);
    int lo = 0, hi = NDICT - 1;
    while (lo <= hi) {
        int mid = (lo + hi) >> 1;
        const struct ent *d = &DICT[mid];
        if (d->h == h && d->klen == n) return d;
        if (d->h < h || (d->h == h && d->klen < n)) lo = mid + 1; else hi = mid - 1;
    }
    return 0;
}

/* translate s[0..n) into out (NUL-terminated); returns out, or 0 when nothing changed.
   A 1-character (2-byte) name is replaced only when it is not next to other Chinese. */
static char *xlat(const char *s, int n, char *out)
{
    if (!s) return 0;
    if (n < 0) n = slen(s);
    if (n == 0 || n >= CAP) return 0;
    int any = 0;
    for (int i = 0; i < n; i++) if (lead((u8)s[i])) { any = 1; break; }
    if (!any) return 0;
    const struct ent *e = find(s, n);
    if (e) {
        int j = 0;
        while (e->e[j] && j < CAP - 1) { out[j] = e->e[j]; j++; }
        out[j] = 0;
        return out;
    }
    int o = 0, hit = 0, prev_dbcs = 0, prev_hz = 0;
    for (int i = 0; i < n && o < CAP - 1;) {
        if (!lead((u8)s[i]) || i + 1 >= n) { out[o++] = s[i++]; prev_dbcs = prev_hz = 0; continue; }
        const struct ent *m = 0;
        for (int L = 0; L < NLENS && !m; L++) {
            int k = LENS[L];
            if (i + k > n) continue;
            const struct ent *c = find(s + i, k);
            if (!c || !c->name) continue;
            if (k == 2 && (prev_dbcs || (i + 2 < n && lead((u8)s[i + 2])))) continue;
            /* a key must end on a character boundary: k bytes from i are whole characters */
            int p = i;
            while (p < i + k) p += lead((u8)s[p]) ? 2 : 1;
            if (p == i + k) m = c;
        }
        int rl, ol;
        if (m) {
            for (int j = 0; m->e[j] && o < CAP - 1; j++) out[o++] = m->e[j];
            i += m->klen;
            hit = 1;
            prev_dbcs = 0;
            prev_hz = 1;
        } else if (!prev_hz && (rl = namein_run((const u8 *)s + i, n - i, out + o, CAP - o, &ol))) {
            o += ol;                                    /* a name no dictionary entry has: pinyin */
            i += rl;
            hit = 1;
            prev_dbcs = 0;
            prev_hz = 1;
        } else {
            prev_hz = namein_is_hz((const u8 *)s + i, n - i) != 0;
            out[o++] = s[i];
            if (o < CAP - 1) out[o++] = s[i + 1];
            i += 2;
            prev_dbcs = 1;
        }
    }
    out[o] = 0;
    return hit ? out : 0;
}

/* greedy word wrap of s at px (existing line breaks kept) into out; 0 when no line is wider */
static char *wrap(HDC dc, const char *s, char *out, int px)
{
    int o = 0, line = 0, changed = 0;   /* line = start of the current line in out */
    for (int i = 0; s[i] && o < CAP - 1;) {
        /* copy the next word (spaces before it included) */
        int w0 = o;
        while (s[i] == ' ' && o < CAP - 1) out[o++] = s[i++];
        while (s[i] && s[i] != ' ' && s[i] != '\n' && o < CAP - 1) {
            if (lead((u8)s[i]) && s[i + 1]) out[o++] = s[i++];
            out[o++] = s[i++];
        }
        int sz[2];
        if (o > line && w0 > line && o_GetTextExtentPointA(dc, out + line, o - line, sz) && sz[0] > px) {
            /* the word doesn't fit: break before it (drop the spaces) */
            int ws = w0;
            while (ws < o && out[ws] == ' ') ws++;
            int wl = o - ws;
            out[w0] = '\n';
            for (int j = 0; j < wl; j++) out[w0 + 1 + j] = out[ws + j];
            o = w0 + 1 + wl;
            line = w0 + 1;
            changed = 1;
        }
        if (s[i] == '\n' && o < CAP - 1) { out[o++] = s[i++]; line = o; }
    }
    out[o] = 0;
    return changed ? out : 0;
}

/* English multi-line text -> wrapped copy (or 0: draw as is); tr = s is our translation */
/* help / info popups and the officer-selection bio panel are measured from 0x43164a; the panel shows
   only about 5 lines of a 340 px box, so long English text there is wrapped wider (up to POPUP_MAX) */
#define FIT_MIN 55
#define POPUP_LINES 5
#define POPUP_MAX 328
static int lines(const char *s)
{
    int k = 1;
    for (; *s; s++) k += *s == '\n';
    return k;
}

static char *wrap_draw(HDC dc, const char *s, int n, const int *r, u32 f, int tr, int popup)
{
    if (f & 0x20 || !r || !o_GetTextExtentPointA) return 0;          /* DT_SINGLELINE */
    int m = n < 0 ? slen(s) : n;
    if (m >= CAP) return 0;
    int zh = 0;
    for (int j = 0; j < m; j++)
        if (lead((u8)s[j])) { zh += 2; j++; }
    if (zh * 2 >= m) return 0;                                       /* mostly Chinese: pre-broken */
    (void)tr;    /* English with a name left in Chinese (not in the dictionary) is wrapped too */
    for (int j = 0; j < m; j++) wsrc[j] = s[j];
    wsrc[m] = 0;
    int px = f & 0x400 ? WRAP_PX : r[2] - r[0];                      /* DT_CALCRECT */
    /* text the game split every L bytes (Drill window: tactic description, a break after each 24 bytes,
       in the middle of English words): every line but the last is L bytes long -> joined again and
       wrapped at the width of L half-width cells; the box is sized from the measured text */
    int joined = 0;
    if (!zh) {
        int L = 0, brk = 0, ok = 1, mid = 0, st = 0;
        for (int j = 0; j < m && ok; j++)
            if (wsrc[j] == '\n') {
                if (!L) L = j - st;
                if (j - st != L || L < 16) ok = 0;
                if (j && j + 1 < m && wsrc[j - 1] > ' ' && wsrc[j + 1] > ' ') mid = 1;
                st = j + 1; brk++;
            }
        if (ok && brk && m - st <= L && (brk >= 2 || mid)) {
            int o = 0;
            for (int j = 0; j < m; j++) if (wsrc[j] != '\n') wsrc[o++] = wsrc[j];
            wsrc[m = o] = 0;
            joined = 1;
            if (f & 0x400) px = L * 8;
        }
    }
    if (px < WRAP_MIN) return joined ? wsrc : 0;
    if (f & 0x400) {               /* "184, Month  1  <scenario title>" (settings screen bar): one line */
        int j = 0;
        while (wsrc[j] >= '0' && wsrc[j] <= '9') j++;
        if (j && wsrc[j] == ',' && wsrc[j + 1] == ' ' && wsrc[j + 2] == 'M' && wsrc[j + 3] == 'o'
            && wsrc[j + 4] == 'n' && wsrc[j + 5] == 't' && wsrc[j + 6] == 'h' && wsrc[j + 7] == ' ') return 0;
    }
    if (!(f & 0x400)) {            /* a box one line high (settings screen: scenario line): condense, no wrap */
        int sz[2], nl = 0;
        for (int j = 0; j < m; j++) nl |= wsrc[j] == '\n';
        if (!nl && o_GetTextExtentPointA(dc, wsrc, m, sz) && sz[0] > px && r[3] - r[1] < 2 * sz[1]
            && sz[0] * FIT_MIN <= px * 100) return 0;
    }
    char *w = wrap(dc, wsrc, wbuf, px);
    if (!w && joined) return wsrc;
    if (popup && f & 0x400)        /* popup measured: widen until it needs <= POPUP_LINES lines */
        while (w && lines(w) > POPUP_LINES && px < POPUP_MAX) {
            px += 16;
            w = wrap(dc, wsrc, wbuf, px);
        }
    return w;
}

/* Cache of the fonts made here (condensed / smaller copies of a game font). Keyed by the base font's
   LOGFONT, not its handle: the game makes and deletes its fonts again and again, and a key by handle
   filled the old fixed tables, after which every fitted text made a new font that was never freed
   (GDI handle leak: Windows stops a process at 10,000 GDI objects; Wine let it run). Now the cache is
   a ring: when it is full the oldest font is deleted, unless a STATIC control still uses it. */
#define NFC 256
static struct { u32 lfh; int kind, a, b; void *font; } fc[NFC];
static int fc_n, fc_next;
static int font_held(void *f);

static u32 font_key(void *base)
{
    int lf[15];
    return GetObjectA(base, sizeof lf, lf) ? mix(0x811c9dc5u, (const char *)lf, sizeof lf) | 1 : 0;
}

static void *fc_find(u32 lfh, int kind, int a, int b)
{
    for (int i = 0; i < fc_n; i++)
        if (fc[i].lfh == lfh && fc[i].kind == kind && fc[i].a == a && fc[i].b == b) return fc[i].font;
    return 0;
}

static void fc_add(u32 lfh, int kind, int a, int b, void *f)
{
    int k;
    if (fc_n < NFC) k = fc_n++;
    else {
        k = fc_next;
        fc_next = (fc_next + 1) % NFC;
        if (!font_held(fc[k].font)) DeleteObject(fc[k].font);
    }
    fc[k].lfh = lfh; fc[k].kind = kind; fc[k].a = a; fc[k].b = b; fc[k].font = f;
}

/* condensed fonts: (font, rect width needed) -> font with a smaller lfWidth */
#define FIT_SMALL 80    /* text needs < 80 % of its width: try a smaller font first */
#define FIT_H 70

static void *fit_font(HDC dc, const char *s, int px)
{
    void *base = GetCurrentObject(dc, 6 /* OBJ_FONT */);
    int sz[2], tm[14];
    if (!o_GetTextExtentPointA(dc, s, slen(s), sz) || sz[0] <= px) return 0;
    u32 lfh = font_key(base);
    if (!lfh) return 0;
    void *hit = fc_find(lfh, 1, px, sz[0]);
    if (hit) return hit;
    int lf[15];                                                       /* LOGFONTA, 60 bytes */
    if (!GetObjectA(base, sizeof lf, lf) || !GetTextMetricsA(dc, tm)) return 0;
    int avg = tm[5];                                                  /* tmAveCharWidth */
    int key_w = sz[0], key_px = px;
    void *f = 0;
    if (sz[0] * FIT_SMALL > px * 100) {
        /* a heavy squeeze (city names in 2-character boxes): first a smaller font, down to FIT_H % */
        int pc = px * 100 / sz[0];
        if (pc < FIT_H) pc = FIT_H;
        int h0 = lf[0];
        lf[0] = h0 * pc / 100;
        lf[1] = 0;
        f = o_CreateFontIndirectA(lf);
        void *old = SelectObject(dc, f);
        int s2[2], tm2[14];
        o_GetTextExtentPointA(dc, s, slen(s), s2);
        GetTextMetricsA(dc, tm2);
        SelectObject(dc, old);
        if (s2[0] <= px) goto done;
        DeleteObject(f);
        f = 0;
        sz[0] = s2[0];
        avg = tm2[5];
    }
    if (sz[0] * FIT_MIN > px * 100) px = sz[0] * FIT_MIN / 100;
    for (int k = 0; k < 4; k++) {                                     /* shrink until it fits */
        lf[1] = avg * px / sz[0] - k;
        if (lf[1] < 1) break;
        if (f) DeleteObject(f);
        f = o_CreateFontIndirectA(lf);
        void *old = SelectObject(dc, f);
        int s2[2];
        o_GetTextExtentPointA(dc, s, slen(s), s2);
        SelectObject(dc, old);
        if (s2[0] <= px) break;
    }
done:
    if (f) fc_add(lfh, 1, key_px, key_w, f);
    return f;
}

static BOOL WINAPI h_TextOutA(HDC dc, int x, int y, const char *s, int n)
{
    TR("TextOutA");
    u32 sp;
    if (ON && fresh(mix(mix(1, (char *)&x, 4) ^ y * 31, s, n) ^ (u32)__builtin_return_address(0))) {
        head("TextOut", __builtin_return_address(0), &sp, dc);
        put(" "); dec(x); put(" "); dec(y); put(" "); text(s, n); flush();
    }
    const char *e = xlat(s, n, buf1);
    return e ? o_TextOutA(dc, x, y, e, slen(e)) : o_TextOutA(dc, x, y, s, n);
}

static BOOL WINAPI h_ExtTextOutA(HDC dc, int x, int y, u32 f, const int *r, const char *s, u32 n, const int *dx)
{
    TR("ExtTextOutA");
    u32 sp;
    if (ON && s && !(f & 0x10) && fresh(mix(mix(2, (char *)&x, 4) ^ y * 31, s, n) ^ (u32)__builtin_return_address(0))) {
        head("ExtTextOut", __builtin_return_address(0), &sp, dc);
        put(" "); dec(x); put(" "); dec(y); put(" fl="); hex(f);
        if (r) { put(" r="); dec(r[0]); put(","); dec(r[1]); put(","); dec(r[2]); put(","); dec(r[3]); }
        if (dx) put(" dx");
        put(" "); text(s, n); flush();
    }
    const char *e = s && !(f & 0x10) ? xlat(s, (int)n, buf1) : 0;      /* not ETO_GLYPH_INDEX */
    return e ? o_ExtTextOutA(dc, x, y, f, r, e, slen(e), 0) : o_ExtTextOutA(dc, x, y, f, r, s, n, dx);
}

/* the n-th (1-based) return address into the game's code found on the stack above frame fp */
static u32 game_caller(u32 *fp, int n)
{
    volatile u32 *p = fp;               /* scans past the frame: keep clang from folding it */
    int k = 0;
    for (int i = 0; i < 160; i++) {
        u32 x = p[i];
        if (in_game(x) && ++k == n) return x;
    }
    return 0;
}

/* help / info popups (command "?" help, officer summaries; drawn from 0x4313c7; CD build 0x4306cb) are sized from a
   skin bitmap about one line short of their text (the original Chinese was cut too; the clip box
   doesn't show it, the text goes to a bigger bitmap): multi-line text is drawn with a font of
   smaller height so that it needs one line less, down to TALL_MIN %. */
#define TALL_MIN 75

static void *tall_font(HDC dc, const char *s, const int *r, u32 f)
{
    int rc[4] = {r[0], r[1], r[2], r[3]}, tm[14];
    int need = o_DrawTextA(dc, s, -1, rc, f | 0x400);
    if (!GetTextMetricsA(dc, tm) || need < 2 * tm[0]) return 0;
    int avail = need - tm[0];                       /* the popup shows about one line less */
    void *base = GetCurrentObject(dc, 6 /* OBJ_FONT */);
    u32 lfh = font_key(base);
    if (!lfh) return 0;
    void *hit = fc_find(lfh, 2, need, avail);
    if (hit) return hit;
    int lf[15];                                                       /* LOGFONTA */
    if (!GetObjectA(base, sizeof lf, lf)) return 0;
    int h0 = lf[0], w0 = lf[1];
    void *best = 0;
    for (int pc = 95; pc >= TALL_MIN; pc -= 5) {
        lf[0] = h0 * pc / 100;
        lf[1] = w0 * pc / 100;
        void *nf = o_CreateFontIndirectA(lf);
        void *old = SelectObject(dc, nf);
        int r2[4] = {r[0], r[1], r[2], r[3]};
        int h = o_DrawTextA(dc, s, -1, r2, f | 0x400);
        SelectObject(dc, old);
        if (best) DeleteObject(best);
        best = nf;
        if (h <= avail) break;
    }
    if (best) fc_add(lfh, 2, need, avail, best);
    return best;
}

/* DrawTextA; with the log on, DT_CALCRECT results are logged too */
static int calc_logged(HDC dc, const char *s, int n, int *r, u32 f)
{
    int ret = o_DrawTextA(dc, s, n, r, f);
    if (ON && f & 0x400 && r) {
        lp = 0;
        put("  calc -> "); dec(r[2] - r[0]); put("x"); dec(r[3] - r[1]); put(" ret="); dec(ret);
        flush();
    }
    return ret;
}

static int WINAPI h_DrawTextA(HDC dc, const char *s, int n, int *r, u32 f)
{
    TR("DrawTextA");
    u32 sp;
    int m = !s ? 0 : n < 0 ? slen(s) : n;
    if (ON && s && r && fresh(mix(mix(3, (char *)r, 16), s, m) ^ (u32)__builtin_return_address(0))) {
        head("DrawText", __builtin_return_address(0), &sp, dc);
        put(" r="); dec(r[0]); put(","); dec(r[1]); put(","); dec(r[2]); put(","); dec(r[3]);
        put(" fl="); hex(f); put(" "); text(s, m); flush();
    }
    char *e = xlat(s, n, buf1);
    if (e) { s = e; n = -1; }
    /* Work Orders panel (council, after Assign Work; 0x44a634): each cell is drawn in a rect of its own
       text width at the column start (shadow at +2): the rect is cut to the column, fit_font condenses */
    int cell[4];
    if (r && !(f & 0x400) && game_caller((u32 *)__builtin_frame_address(0), 2) == 0x44a634) {
        static const int col[][2] = {{36, 78}, {116, 46}, {164, 46}, {252, 62}};
        for (unsigned i = 0; i < 4; i++)
            if ((r[0] == col[i][0] || r[0] == col[i][0] + 2) && r[2] - r[0] > col[i][1]) {
                cell[0] = r[0]; cell[1] = r[1]; cell[2] = r[0] + col[i][1]; cell[3] = r[3];
                r = cell;
            }
    }
    char *w = wrap_draw(dc, s, n, r, f, e != 0,
                        (f & 0x400) && POPUP_CALC_CALLER && game_caller((u32 *)__builtin_frame_address(0), 1) == POPUP_CALC_CALLER);
    if (r && !(f & 0x400) && r[2] > r[0]
        && POPUP_DRAW_CALLER && game_caller((u32 *)__builtin_frame_address(0), 1) == POPUP_DRAW_CALLER) {     /* help / info popup */
        const char *t = w ? w : s;
        int nl = 0, zh = 0;
        for (int j = 0; t[j] && (n < 0 || w || j < n); j++) { nl |= t[j] == '\n'; zh |= lead((u8)t[j]); }
        void *cf = nl && !zh ? tall_font(dc, t, r, f) : 0;
        if (cf) {
            void *old = SelectObject(dc, cf);
            int ret = o_DrawTextA(dc, t, w ? -1 : n, r, f);
            SelectObject(dc, old);
            return ret;
        }
    }
    if (w) return calc_logged(dc, w, -1, r, f);
    if (!e && s && m < CAP) {                                         /* ASCII from the game (English, numbers) */
        int zh = 0;
        for (int j = 0; j < m; j++) { zh |= lead((u8)s[j]); }
        if (!zh) {                                                    /* also digits: "189" in 24 px */
            for (int j = 0; j < m; j++) buf1[j] = s[j];
            buf1[m] = 0;
            e = buf1;
        }
    }
    if (e && r && !(f & 0x400) && r[2] > r[0]) {                     /* not DT_CALCRECT */
        int nl = 0;
        for (const char *p = e; *p; p++) nl |= *p == '\n';
        void *cf = nl ? 0 : fit_font(dc, e, r[2] - r[0]);
        if (cf) {
            void *old = SelectObject(dc, cf);
            int ret = o_DrawTextA(dc, e, -1, r, f);
            SelectObject(dc, old);
            return ret;
        }
    }
    return calc_logged(dc, s, n, r, f);
}

static long WINAPI h_TabbedTextOutA(HDC dc, int x, int y, const char *s, int n, int nt, const int *t, int o)
{
    TR("TabbedTextOutA");
    u32 sp;
    if (ON && fresh(mix(mix(4, (char *)&x, 4) ^ y * 31, s, n) ^ (u32)__builtin_return_address(0))) {
        head("TabbedTextOut", __builtin_return_address(0), &sp, dc);
        put(" "); dec(x); put(" "); dec(y); put(" "); text(s, n); flush();
    }
    return o_TabbedTextOutA(dc, x, y, s, n, nt, t, o);
}

void msg_extent(void *dc, const char *s, int n, int cx);    /* msgtext.c */
/* msgtext.c: names in a message string -> English in out (4096 bytes); 0 when nothing changed */
char *hook_xlat(const char *s, char *out) { return xlat(s, -1, out); }
int hook_text_width(void *dc, const char *s, int n)
{
    int sz[2] = {0, 0};
    return o_GetTextExtentPointA(dc, s, n, sz) ? sz[0] : -1;
}

static BOOL WINAPI h_GetTextExtentPointA(HDC dc, const char *s, int n, int *sz)
{
    TR("GetTextExtentPointA");
    u32 sp;
    const char *e = xlat(s, n, buf2);
    BOOL ok = e ? o_GetTextExtentPointA(dc, e, slen(e), sz) : o_GetTextExtentPointA(dc, s, n, sz);
    if (ON && fresh(mix(5, s, n) ^ (u32)__builtin_return_address(0))) {
        head("Extent", __builtin_return_address(0), &sp, dc);
        put(" "); dec(sz[0]); put("x"); dec(sz[1]); put(" "); text(s, n); flush();
    }
    if (ok && !e) msg_extent(dc, s, n, sz[0]);
    return ok;
}

/* English face for the game's fonts: every font the game creates is 細明體 (MingLiU), which most
   Windows installs lack and Wine/Proton replace with a tall CJK fallback (tmHeight 32 at -16 px) that
   clips one-line fields and list rows. Arial ships with Windows and Proton; GDI font linking
   (SystemLink) still draws any Chinese left in a string. */
#define EN_FACE "Arial"
static const u8 mingliu[] = {0xb2, 0xd3, 0xa9, 0xfa, 0xc5, 0xe9, 0};   /* 細明體 in Big5 */

static int is_mingliu(const char *face)
{
    const u8 *a = (const u8 *)face, *b = mingliu;
    if (a[0] == 0xb7 && a[1] == 0x73) a += 2;                        /* 新細明體 */
    while (*b && *a == *b) a++, b++;
    if (!*b && !*a) return 1;
    a = (const u8 *)face;
    if ((a[0] | 0x20) == 'p') a++;
    const char *m = "mingliu";
    while (*m && (*a | 0x20) == *m) a++, m++;
    return !*m && !*a;
}

static void *WINAPI h_CreateFontIndirectA(const void *lf)
{
    TR("CreateFontIndirectA");
    u32 sp;
    void *f;
    if (is_mingliu((const char *)lf + 28)) {
        u8 en[60];
        for (int i = 0; i < 28; i++) en[i] = ((const u8 *)lf)[i];
        for (int i = 28; i < 60; i++) en[i] = 0;
        for (int i = 0; EN_FACE[i]; i++) en[28 + i] = EN_FACE[i];
        en[23] = 1;     /* DEFAULT_CHARSET: with CHINESEBIG5_CHARSET (help-dictionary popups) Wine
                           ignores the face and takes a CJK font (letter-spaced Latin) */
        /* scenario list (caller 0x556aed: -12 px, lfWidth 6, two title lines in a 24 px box):
           Arial 12 is 14 px per line, so 10 px at its natural width */
        if ((u32)__builtin_return_address(0) == 0x556aed && ((int *)en)[0] == -12) {
            ((int *)en)[0] = -10;
            ((int *)en)[1] = 0;
        }
        f = o_CreateFontIndirectA(en);
    } else
        f = o_CreateFontIndirectA(lf);
    const int *l = lf;
    const u8 *b = (const u8 *)lf + 20;
    if (ON && fresh(mix(6, lf, 60) ^ (u32)__builtin_return_address(0))) {
        head("Font", __builtin_return_address(0), &sp, 0);
        put(" -> "); hex((u32)f); put(" h="); dec(l[0]); put(" w="); dec(l[1]); put(" wt="); dec(l[4]);
        put(" it="); dec(b[0]); put(" cs="); dec(b[3]); put(" q="); dec(b[6]); put(" pf="); dec(b[7]);
        put(" "); text((const char *)lf + 28, slen((const char *)lf + 28)); flush();
    }
    return f;
}

/* VIII also draws through DrawTextExA (MFC CDC::DrawTextEx) and creates two fonts with CreateFontA:
   logged; the font gets the same face swap. Translation for DrawTextExA: when its callers are known. */
static int WINAPI h_DrawTextExA(HDC dc, char *s, int n, int *r, u32 f, void *dp)
{
    TR("DrawTextExA");
    u32 sp;
    int m = !s ? 0 : n < 0 ? slen(s) : n;
    if (ON && s && r && fresh(mix(mix(7, (char *)r, 16), s, m) ^ (u32)__builtin_return_address(0))) {
        head("DrawTextEx", __builtin_return_address(0), &sp, dc);
        put(" r="); dec(r[0]); put(","); dec(r[1]); put(","); dec(r[2]); put(","); dec(r[3]);
        put(" fl="); hex(f); put(" "); text(s, m); flush();
    }
    return o_DrawTextExA(dc, s, n, r, f, dp);
}

static void *WINAPI h_CreateFontA(int h, int w, int esc, int ori, int wt, u32 it, u32 ul, u32 so, u32 cs,
                                  u32 op, u32 cp, u32 q, u32 pf, const char *face)
{
    TR("CreateFontA");
    u32 sp;
    void *f = o_CreateFontA(h, w, esc, ori, wt, it, ul, so, face && is_mingliu(face) ? 1 : cs, op, cp, q, pf,
                            face && is_mingliu(face) ? EN_FACE : face);
    if (ON && fresh(mix(mix(8, (char *)&h, 4), (char *)&w, 4) ^ (u32)__builtin_return_address(0))) {
        head("FontA", __builtin_return_address(0), &sp, 0);
        put(" -> "); hex((u32)f); put(" h="); dec(h); put(" w="); dec(w); put(" wt="); dec(wt);
        put(" cs="); dec(cs); put(" "); if (face) text(face, slen(face)); flush();
    }
    return f;
}

/* STATIC controls painted by user32 (SS_LEFT/CENTER/RIGHT, word-wrapped): English that doesn't fit
   gets a smaller font (WM_SETFONT). Multi-line statics: lfHeight shrinks until the wrapped text fits
   the client height (down to SHRINK_MIN %); one-line statics: condensed width (fit_font). The
   control's own font is remembered, so every new text starts from it again. */
static int streqi(const char *a, const char *b);
#define SHRINK_MIN 75
#define NSTAT 64
static struct { HWND w; void *font; } stat[NSTAT];
static int nstat;
static void *shrunk(void *base, int h)
{
    u32 lfh = font_key(base);
    if (!lfh) return 0;
    void *hit = fc_find(lfh, 3, h, 0);
    if (hit) return hit;
    int lf[15];
    if (!GetObjectA(base, sizeof lf, lf)) return 0;
    lf[0] = -h;
    lf[1] = 0;
    void *f = o_CreateFontIndirectA(lf);
    if (f) fc_add(lfh, 3, h, 0, f);
    return f;
}

/* a font set on a STATIC control by fit_static (WM_SETFONT) must stay alive */
static int font_held(void *f)
{
    for (int i = 0; i < nstat; i++)
        if (stat[i].w && o_SendMessageA(stat[i].w, 0x31 /* WM_GETFONT */, 0, 0) == (long)f) return 1;
    return 0;
}

/* the control's own font (remembered at the first fit, or set by the game: font != 0) */
static int stat_slot(HWND w, void *font)
{
    int k;
    for (k = 0; k < nstat && stat[k].w != w; k++) ;
    if (k == nstat) {
        if (nstat == NSTAT) k = 0, nstat = 0;
        stat[k].w = w;
        stat[k].font = font ? font : (void *)o_SendMessageA(w, 0x31 /* WM_GETFONT */, 0, 0);
        if (k == nstat) nstat++;
    } else if (font)
        stat[k].font = font;
    return k;
}

static void fit_static(HWND w, const char *s)
{
    char cls[16];
    int r[4], k;
    if (!s || !o_GetClassNameA || !o_GetClassNameA(w, cls, sizeof cls) || !streqi(cls, "Static")) return;
    if ((o_GetWindowLongA(w, -16) & 0x1f) > 2) return;                /* not SS_LEFT/CENTER/RIGHT */
    for (k = 0; s[k]; k++) if (lead((u8)s[k])) return;                  /* Chinese: as it is */
    if (!k || !o_GetClientRect(w, r) || r[2] <= 0) return;
    k = stat_slot(w, 0);
    void *base = stat[k].font, *use = base;
    HDC dc = o_GetDC(w);
    void *old = SelectObject(dc, base);
    int tm[14];
    GetTextMetricsA(dc, tm);
    int h0 = tm[0] - tm[3];                                               /* tmHeight - tmInternalLeading */
    if (r[3] < 2 * tm[0]) {                                               /* one line */
        void *f = fit_font(dc, s, r[2]);
        if (f) use = f;
    } else {
        for (int h = h0; h * 100 >= h0 * SHRINK_MIN; h--) {
            void *f = h == h0 ? base : shrunk(base, h);
            if (!f) break;
            SelectObject(dc, f);
            int c[4] = {0, 0, r[2], 0};
            o_DrawTextA(dc, s, -1, c, 0x410 /* DT_CALCRECT | DT_WORDBREAK */);
            use = f;
            if (ON) {
                u32 sp;
                head("FitStatic", __builtin_return_address(0), &sp, 0);
                put(" w="); hex((u32)w); put(" "); dec(r[2]); put("x"); dec(r[3]); put(" h="); dec(h);
                put(" tm="); dec(tm[0]); put(" -> "); dec(c[2]); put("x"); dec(c[3]); flush();
            }
            if (c[3] <= r[3]) break;
        }
    }
    SelectObject(dc, old);
    o_ReleaseDC(w, dc);
    if (use != (void *)o_SendMessageA(w, 0x31, 0, 0)) o_SendMessageA(w, 0x30 /* WM_SETFONT */, (u32)use, 0);
}

static BOOL WINAPI h_SetWindowTextA(HWND w, const char *s)
{
    TR("SetWindowTextA");
    u32 sp;
    if (ON && s && fresh(mix(7, s, slen(s)) ^ (u32)w ^ (u32)__builtin_return_address(0))) {
        head("SetWindowText", __builtin_return_address(0), &sp, 0);
        put(" w="); hex((u32)w); put(" "); text(s, slen(s)); flush();
    }
    const char *e = xlat(s, -1, buf1);
    namein_settext(w, s, e, is_edit(w));
    fit_static(w, e ? e : s);
    return o_SetWindowTextA(w, e ? e : s);
}

static BOOL WINAPI h_SetDlgItemTextA(HWND w, int id, const char *s)
{
    TR("SetDlgItemTextA");
    u32 sp;
    if (ON && s && fresh(mix(8, s, slen(s)) ^ (u32)w ^ id ^ (u32)__builtin_return_address(0))) {
        head("SetDlgItemText", __builtin_return_address(0), &sp, 0);
        put(" w="); hex((u32)w); put(" id="); dec(id); put(" "); text(s, slen(s)); flush();
    }
    const char *e = xlat(s, -1, buf1);
    return o_SetDlgItemTextA(w, id, e ? e : s);
}

/* ListView column (LVM_INSERTCOLUMNA / LVM_SETCOLUMNA with LVCF_WIDTH|LVCF_TEXT): a header label
   wider than its column (English) widens the column; the game's owner-drawn cells follow the
   column widths. LV_PAD = the header's text margins. */
#define LV_PAD 16
static void lv_fit(HWND w, int *c)
{
    const char *t = (const char *)c[3];
    for (int k = 0; t[k]; k++) if (lead((u8)t[k])) return;
    HDC dc = o_GetDC(w);
    void *old = SelectObject(dc, (void *)o_SendMessageA(w, 0x31 /* WM_GETFONT */, 0, 0));
    int sz[2];
    if (o_GetTextExtentPointA(dc, t, slen(t), sz) && sz[0] + LV_PAD > c[2]) c[2] = sz[0] + LV_PAD;
    SelectObject(dc, old);
    o_ReleaseDC(w, dc);
}

static long WINAPI h_SendMessageA(HWND w, u32 m, u32 wp, long lp)
{
    TR("SendMessageA");
    u32 sp;
    if (ON && m == 0x0c && lp && fresh(mix(9, (char *)lp, slen((char *)lp)) ^ (u32)w ^ (u32)__builtin_return_address(0))) {
        head("WM_SETTEXT", __builtin_return_address(0), &sp, 0);
        put(" w="); hex((u32)w); put(" "); text((char *)lp, slen((char *)lp)); flush();
    }
    if (ON && (m == 0x101b || m == 0x101a || m == 0x1060 || m == 0x1061) && lp) {  /* LVM_INSERT/SETCOLUMNA (old/new ids) */
        const int *c = (const int *)lp;                                  /* LVCOLUMNA: mask fmt cx pszText */
        if (fresh(mix(11, (char *)lp, 16) ^ (u32)w ^ wp)) {
            head("LVColumn", __builtin_return_address(0), &sp, 0);
            put(" w="); hex((u32)w); put(" m="); hex(m); put(" i="); dec(wp); put(" mask="); hex(c[0]);
            put(" cx="); dec(c[2]); put(" ");
            if ((c[0] & 4) && c[3]) text((const char *)c[3], slen((const char *)c[3]));
            flush();
        }
    }
    if (m == 0x30 && wp && o_GetWindowTextA) {                       /* WM_SETFONT from the game */
        char cls[16];
        if (o_GetClassNameA(w, cls, sizeof cls) && streqi(cls, "Static")) {
            long r = o_SendMessageA(w, m, wp, lp);
            stat_slot(w, (void *)wp);
            if (o_GetWindowTextA(w, wbuf, CAP) > 0) fit_static(w, wbuf);
            return r;
        }
    }
    if ((m == 0x101b || m == 0x101a) && lp && (((int *)lp)[0] & 6) == 6 && ((int *)lp)[3])
        lv_fit(w, (int *)lp);
    if (m == 0xc5 && wp == 4 && o_GetClassNameA) {                     /* EM_LIMITTEXT: a name box? */
        char cls[16];
        if (o_GetClassNameA(w, cls, sizeof cls) && streqi(cls, "Edit"))
            wp = namein_limit(w, o_GetDlgCtrlID ? o_GetDlgCtrlID(w) : 0);
    }
    const char *e = m == 0x0c && lp ? xlat((const char *)lp, -1, buf1) : 0;      /* WM_SETTEXT */
    if (m == 0x0c && lp) namein_settext(w, (const char *)lp, e, is_edit(w));
    return o_SendMessageA(w, m, wp, e ? (long)e : lp);
}

static int is_edit(HWND w)
{
    char cls[16];
    return o_GetClassNameA && o_GetClassNameA(w, cls, sizeof cls) && streqi(cls, "Edit");
}

/* name boxes (namein.c): the game reads typed pinyin as Big5 */
typedef int (WINAPI *GetWindowTextLengthA_t)(HWND);
static GetWindowTextLengthA_t o_GetWindowTextLengthA;
static char nbuf[4096], nbuf2[2048];

static int WINAPI h_GetWindowTextLengthA(HWND w)
{
    TR("GetWindowTextLengthA");
    int r = o_GetWindowTextLengthA(w);
    if (r > 0 && r < (int)sizeof nbuf && namein_tracked(w) && o_GetWindowTextA(w, nbuf, sizeof nbuf) > 0) {
        int c = namein_convert(w, nbuf, nbuf2, sizeof nbuf2);
        if (c > 0) return c;
    }
    return r;
}

static int WINAPI h_GetWindowTextA(HWND w, char *out, int max)
{
    TR("GetWindowTextA");
    if (out && max > 0 && namein_tracked(w) && o_GetWindowTextA(w, nbuf, sizeof nbuf) > 0) {
        int c = namein_convert(w, nbuf, nbuf2, sizeof nbuf2);
        if (c > 0 && c < max) {
            for (int i = 0; i <= c; i++) out[i] = nbuf2[i];
            return c;
        }
    }
    return o_GetWindowTextA(w, out, max);
}

static HWND WINAPI h_CreateWindowExA(u32 ex, const char *cls, const char *name, u32 st, int x, int y, int cx, int cy,
                                    HWND parent, void *menu, void *inst, void *param)
{
    TR("CreateWindowExA");
    u32 sp;
    const char *e = name && (u32)name >= 0x10000 ? xlat(name, -1, buf1) : 0;
    HWND w = o_CreateWindowExA(ex, cls, e ? e : name, st, x, y, cx, cy, parent, menu, inst, param);
    if (w && name && (u32)name >= 0x10000) fit_static(w, e ? e : name);
    if (ON) {
        head("CreateWindow", __builtin_return_address(0), &sp, 0);
        put(" -> "); hex((u32)w); put(" cls=");
        if ((u32)cls < 0x10000) hex((u32)cls); else text(cls, slen(cls));
        put(" st="); hex(st); put(" ex="); hex(ex); put(" ");
        dec(x); put(","); dec(y); put(" "); dec(cx); put("x"); dec(cy);
        put(" id="); hex((u32)menu); put(" parent="); hex((u32)parent); put(" ");
        if (name && (u32)name >= 0x10000) text(name, slen(name));
        flush();
    }
    return w;
}

/* window placement (logged only): control id + rect */
static void logpos(const char *fn, void *caller, HWND w, int x, int y, int cx, int cy, u32 fl)
{
    u32 sp;
    if (!ON || !fresh(mix(10, (char *)&x, 4) ^ y * 31 ^ cx * 131 ^ cy * 1031 ^ (u32)w ^ (u32)caller)) return;
    head(fn, caller, &sp, 0);
    put(" w="); hex((u32)w); put(" id="); dec(o_GetDlgCtrlID ? o_GetDlgCtrlID(w) : -1);
    put(" "); dec(x); put(","); dec(y); put(" "); dec(cx); put("x"); dec(cy);
    put(" fl="); hex(fl); flush();
}

/* text statics made taller for English (down to just above the window's Close button):
   control id, x, y, width, old height -> new height, new y. 4891 = officer biography (武將列傳, 5 lines at
   the shrunk font), 4920 = item description (寶物情報). tools/tl.py BOXES measures with these. */
static const int GROW[][7] = {{4891, 16, 72, 290, 64, 78, 72}, {4920, 160, 144, 161, 64, 76, 144},
                              {2056, 240, 208, 160, 64, 76, 204}};     /* Gift / Sell windows: item description, 4 px up */

static BOOL WINAPI h_MoveWindow(HWND w, int x, int y, int cx, int cy, BOOL rp)
{
    TR("MoveWindow");
    if (o_GetDlgCtrlID) {
        int id = o_GetDlgCtrlID(w);
        for (unsigned i = 0; i < sizeof GROW / sizeof GROW[0]; i++)
            if (id == GROW[i][0] && x == GROW[i][1] && y == GROW[i][2] && cx == GROW[i][3] && cy == GROW[i][4])
                cy = GROW[i][5], y = GROW[i][6];
    }
    logpos("MoveWindow", __builtin_return_address(0), w, x, y, cx, cy, rp);
    return o_MoveWindow(w, x, y, cx, cy, rp);
}

static BOOL WINAPI h_SetWindowPos(HWND w, HWND after, int x, int y, int cx, int cy, u32 fl)
{
    TR("SetWindowPos");
    if ((fl & 3) != 3) logpos("SetWindowPos", __builtin_return_address(0), w, x, y, cx, cy, fl);
    return o_SetWindowPos(w, after, x, y, cx, cy, fl);
}

static int streqi(const char *a, const char *b)
{
    for (;; a++, b++) {
        int x = *a | 0x20, y = *b | 0x20;
        if (x != y) return 0;
        if (!*a) return 1;
    }
}

struct imp { const char *dll, *name; void **orig; void *hook; };
extern u32 (WINAPI *o_mciSendCommandA)(u32, u32, u32, u32);        /* movie.c: skippable movies */
u32 WINAPI h_mciSendCommandA(u32, u32, u32, u32);
extern long (WINAPI *o_DispatchMessageA)(const void *);
long WINAPI h_DispatchMessageA(const void *);

/* dialogs.c: English copies of dialog / menu / string resources */
const void *res_swap(const void *p, u32 *size);
static void *(WINAPI *o_LoadResource)(void *, void *);
static u32 (WINAPI *o_SizeofResource)(void *, void *);

static void *WINAPI h_LoadResource(void *mod, void *rsrc)
{
    TR("LoadResource");
    return (void *)res_swap(o_LoadResource(mod, rsrc), 0);
}

static u32 WINAPI h_SizeofResource(void *mod, void *rsrc)
{
    TR("SizeofResource");
    u32 n = o_SizeofResource(mod, rsrc);
    if (rsrc) res_swap(o_LoadResource(mod, rsrc), &n);
    return n;
}

/* Test driving (dump/xsend.py): when TESTCUR.TXT (game folder) exists at start-up, GetCursorPos answers
   with the position of the last mouse message (seen by PeekMessageA / GetMessageA / DispatchMessageA) instead of the real pointer, so that synthetic X events
   also reach the screens that poll the cursor (war council octagons, battle map). Off in normal play. */
static int testcur, tc_have;
static long tc_pt[2];
static BOOL (WINAPI *o_GetCursorPos)(long *);

void test_mouse(const void *msg)
{
    const u32 *m = msg;
    if (testcur && m[1] >= 0x200 && m[1] <= 0x20d) { tc_pt[0] = (long)m[5]; tc_pt[1] = (long)m[6]; tc_have = 1; }
}

static BOOL WINAPI h_GetCursorPos(long *pt)
{
    TR("GetCursorPos");
    if (!tc_have) return o_GetCursorPos(pt);
    pt[0] = tc_pt[0]; pt[1] = tc_pt[1];
    return 1;
}

static BOOL (WINAPI *o_PeekMessageA)(void *, void *, u32, u32, u32);
static BOOL (WINAPI *o_GetMessageA)(void *, void *, u32, u32);

static BOOL WINAPI h_PeekMessageA(void *m, void *w, u32 lo, u32 hi, u32 rm)
{
    TR("PeekMessageA");
    BOOL r = o_PeekMessageA(m, w, lo, hi, rm);
    if (r) test_mouse(m);
    return r;
}

static BOOL WINAPI h_GetMessageA(void *m, void *w, u32 lo, u32 hi)
{
    TR("GetMessageA");
    BOOL r = o_GetMessageA(m, w, lo, hi);
    if (r > 0) test_mouse(m);
    return r;
}

static void patch(u8 *base)
{
    struct imp imps[] = {
        {"USER32.dll", "GetCursorPos", (void **)&o_GetCursorPos, testcur ? (void *)h_GetCursorPos : 0},
        {"USER32.dll", "PeekMessageA", (void **)&o_PeekMessageA, testcur ? (void *)h_PeekMessageA : 0},
        {"USER32.dll", "GetMessageA", (void **)&o_GetMessageA, testcur ? (void *)h_GetMessageA : 0},
        {"WINMM.dll", "mciSendCommandA", (void **)&o_mciSendCommandA, (void *)h_mciSendCommandA},   /* movie.c */
        {"USER32.dll", "DispatchMessageA", (void **)&o_DispatchMessageA, (void *)h_DispatchMessageA},
        {"KERNEL32.dll", "LoadResource", (void **)&o_LoadResource, (void *)h_LoadResource},
        {"KERNEL32.dll", "SizeofResource", (void **)&o_SizeofResource, (void *)h_SizeofResource},
        {"GDI32.dll", "TextOutA", (void **)&o_TextOutA, (void *)h_TextOutA},
        {"GDI32.dll", "ExtTextOutA", (void **)&o_ExtTextOutA, (void *)h_ExtTextOutA},
        {"GDI32.dll", "GetTextExtentPoint32A", (void **)&o_GetTextExtentPointA, (void *)h_GetTextExtentPointA},
        {"GDI32.dll", "CreateFontIndirectA", (void **)&o_CreateFontIndirectA, (void *)h_CreateFontIndirectA},
        {"GDI32.dll", "CreateFontA", (void **)&o_CreateFontA, (void *)h_CreateFontA},
        {"USER32.dll", "DrawTextExA", (void **)&o_DrawTextExA, (void *)h_DrawTextExA},
        {"GDI32.dll", "GetCurrentObject", (void **)&o_GetCurrentObject, 0},
        {"USER32.dll", "DrawTextA", (void **)&o_DrawTextA, (void *)h_DrawTextA},
        {"USER32.dll", "TabbedTextOutA", (void **)&o_TabbedTextOutA, (void *)h_TabbedTextOutA},
        {"USER32.dll", "SetWindowTextA", (void **)&o_SetWindowTextA, (void *)h_SetWindowTextA},
        {"USER32.dll", "SetDlgItemTextA", (void **)&o_SetDlgItemTextA, (void *)h_SetDlgItemTextA},
        {"USER32.dll", "SendMessageA", (void **)&o_SendMessageA, (void *)h_SendMessageA},
        {"USER32.dll", "CreateWindowExA", (void **)&o_CreateWindowExA, (void *)h_CreateWindowExA},
        {"USER32.dll", "MoveWindow", (void **)&o_MoveWindow, (void *)h_MoveWindow},
        {"USER32.dll", "SetWindowPos", (void **)&o_SetWindowPos, (void *)h_SetWindowPos},
        {"USER32.dll", "GetDlgCtrlID", (void **)&o_GetDlgCtrlID, 0},
        {"USER32.dll", "GetClientRect", (void **)&o_GetClientRect, 0},
        {"USER32.dll", "GetDC", (void **)&o_GetDC, 0},
        {"USER32.dll", "ReleaseDC", (void **)&o_ReleaseDC, 0},
        {"USER32.dll", "GetClassNameA", (void **)&o_GetClassNameA, 0},
        {"USER32.dll", "GetWindowLongA", (void **)&o_GetWindowLongA, 0},
        {"USER32.dll", "GetWindowTextA", (void **)&o_GetWindowTextA, (void *)h_GetWindowTextA},
        {"USER32.dll", "GetWindowTextLengthA", (void **)&o_GetWindowTextLengthA, (void *)h_GetWindowTextLengthA},
    };
    u32 pe = *(u32 *)(base + 0x3c);
    u32 irva = *(u32 *)(base + pe + 0x80);
    for (u32 *d = (u32 *)(base + irva); d[3]; d += 5) {
        const char *dll = (const char *)(base + d[3]);
        u32 *names = (u32 *)(base + (d[0] ? d[0] : d[4]));
        void **iat = (void **)(base + d[4]);
        for (int i = 0; names[i]; i++) {
            if (names[i] & 0x80000000) continue;
            const char *fn = (const char *)(base + names[i] + 2);
            for (unsigned k = 0; k < sizeof imps / sizeof *imps; k++) {
                if (streqi(dll, imps[k].dll) && streqi(fn, imps[k].name)) {
                    u32 old;
                    *imps[k].orig = iat[i];
                    if (!imps[k].hook) continue;
                    VirtualProtect(&iat[i], 4, 0x04, &old);
                    iat[i] = imps[k].hook;
                }
            }
        }
    }
}

/* Test only (TESTDUEL.TXT in the game folder; install.py --testduel on): the battle's Choose Attack popup
   always offers Duel (0x60b8c0 "duel possible" -> 1) and the acceptance chance 0x60bba0 is fixed at 100
   (TESTDU0L.TXT: 0), so that the duel screen can be reached in a test run. Called after decryption. */
static int testduel;
void test_patch(void)
{
    static const u8 yes[] = {0xb8, 1, 0, 0, 0, 0xc3};            /* mov eax, 1; ret */
    u8 pct[] = {0xb8, 100, 0, 0, 0, 0xc3};
    u32 old;
    if (!testduel) return;
    if (testduel == 2) pct[1] = 0;
    VirtualProtect((void *)0x60b8c0, 6, 0x40, &old);
    for (int i = 0; i < 6; i++) ((u8 *)0x60b8c0)[i] = yes[i];
    VirtualProtect((void *)0x60b8c0, 6, old, &old);
    VirtualProtect((void *)0x60bba0, 6, 0x40, &old);
    for (int i = 0; i < 6; i++) ((u8 *)0x60bba0)[i] = pct[i];
    VirtualProtect((void *)0x60bba0, 6, old, &old);
}

void hook_init(HANDLE self)
{
    char path[300], *p, *slash = 0;
    u8 *peb;
    GetModuleFileNameA(self, path, 260);
    for (p = path; *p; p++) if (*p == '\\' || *p == '/') slash = p;
    p = slash ? slash + 1 : path;
    for (const char *q = "TEXTLOG.TXT"; (*p++ = *q++); ) ;
    if (GetFileAttributesA(path) != 0xffffffff) {                /* logging on */
        logf = CreateFileA(path, 4 /* FILE_APPEND_DATA */, 3, 0, 3 /* OPEN_EXISTING */, 0x80, 0);
        if (ON) { p[-7] = 'S'; p[-6] = 'T'; lastf = CreateFileA(path, 0x40000000, 3, 0, 2 /* CREATE_ALWAYS */, 0x80, 0); }
    }
    p = slash ? slash + 1 : path;
    for (const char *q = "TESTCUR.TXT"; (*p++ = *q++); ) ;
    testcur = GetFileAttributesA(path) != 0xffffffff;
    p = slash ? slash + 1 : path;
    for (const char *q = "TESTDUEL.TXT"; (*p++ = *q++); ) ;
    if (GetFileAttributesA(path) != 0xffffffff) testduel = 1;
    p[-6] = '0';                                                 /* TESTDU0L.TXT: challenges always refused */
    if (GetFileAttributesA(path) != 0xffffffff) testduel = 2;
    __asm__("movl %%fs:0x30, %0" : "=r"(peb));
    patch(*(u8 **)(peb + 8));
}

/* one log line "<s> <a> <b>" (koeicda.c: runtime patch results) */
void hook_note(const char *s, u32 a, u32 b)
{
    if (!ON) return;
    lp = 0;
    put(s); put(" "); hex(a); put(" "); hex(b);
    flush();
}
