/* Names typed in pinyin (child naming at a birth, the PK officer editors).
   The game's name boxes (Edit controls limited to 4 bytes = 2 hanzi by EM_LIMITTEXT: dialogs 162, 167,
   407) take only Big5 hanzi (check 0x578d30); under Proton there is no Chinese IME. So:
   - EM_LIMITTEXT 4 on an Edit: the box is tracked and its limit raised (pinyin is longer);
   - the game reads the box (GetWindowTextLengthA / GetWindowTextA): typed pinyin becomes one Big5
     character per syllable (build/pinyin.h from tools/pinyin.py): an English surname of the game
     ("Liu", "Zhuge") -> the game's surname characters; otherwise the first syllable of a word -> its
     A character, the next ones -> B characters. Text the game put into the box (a Chinese name shown
     in English by xlat) comes back as the original Chinese. Text that is no pinyin stays as typed
     (the game then shows its "at most 2 characters" message);
   - any other Edit whose game text xlat changed hands the original back while it is unchanged;
   - drawing (hook.c xlat, after the dictionary): a run of 1-4 hanzi no dictionary entry covers is
     romanized: words start after a two-character surname of the game, and at every non-B character
     when the run has a B character (else only after the one-character surname). */
typedef unsigned char u8;
typedef unsigned int u32;
typedef void *HWND;

#include "pinyin.h"

#define NBOX 16
static struct box { HWND w; int sur; char orig[16]; char shown[64]; } boxes[NBOX];
static int nbox_next;

static int nlen(const char *s) { int n = 0; while (s[n]) n++; return n; }
static int lower(int c) { return c >= 'A' && c <= 'Z' ? c + 32 : c; }

static int cell(const u8 *p)
{
    int a = p[0], b = p[1], li, ti;
    if (a >= 0xA4 && a <= 0xC6) li = a - 0xA4;
    else if (a >= 0xC9 && a <= 0xF9) li = a - 0xC9 + (0xC7 - 0xA4);
    else return 0;
    if (b >= 0x40 && b <= 0x7E) ti = b - 0x40;
    else if (b >= 0xA1 && b <= 0xFE) ti = b - 0xA1 + 63;
    else return 0;
    int i = li * 157 + ti;
    return i < PY_NCELL ? PY_CELL[i] : 0;
}

/* s[0..n): length in bytes of the hanzi run at s that has pinyin (0 = s is no such hanzi) */
static int hz(const u8 *s, int n) { return n >= 2 && (cell(s) & 0x7fff) ? 2 : 0; }

int namein_is_hz(const u8 *s, int n) { return hz(s, n); }

/* romanize the run at s (caller: the character before s is no hanzi). -> bytes consumed, 0 = not a
   name run (longer than 4, or followed by more hanzi). out gets the English, *olen its length. */
int namein_run(const u8 *s, int n, char *out, int cap, int *olen)
{
    int k = 0, c[4];
    while (k < 5 && hz(s + 2 * k, n - 2 * k)) { if (k < 4) c[k] = cell(s + 2 * k); k++; }
    if (k == 0 || k > 4) return 0;
    int comp = 0, anyb = 0;
    if (k >= 2)
        for (int j = 0; j < PY_NCOMP; j++) {
            const u8 *z = (const u8 *)PY_COMP[j];
            if (z[0] == s[0] && z[1] == s[1] && z[2] == s[2] && z[3] == s[3]) { comp = 2; break; }
        }
    int sur = comp ? 2 : 1;
    for (int i = sur; i < k; i++) if (c[i] & 0x8000) anyb = 1;
    int o = 0;
    for (int i = 0; i < k; i++) {
        int b = c[i] & 0x8000, word;
        if (i == 0) word = 1;
        else if (i < comp) word = 0;
        else if (i == comp && comp) word = 1;
        else if (b) word = 0;
        else word = anyb || i == sur;
        if (word && i && o < cap - 1) out[o++] = ' ';
        const char *p = PY_DISP[c[i] & 0x7fff];
        if (!word && (p[0] == 'a' || p[0] == 'e' || p[0] == 'o') && o < cap - 1) out[o++] = '\'';
        for (int j = 0; p[j] && o < cap - 1; j++) out[o++] = (char)(word && !j ? p[j] - 32 : p[j]);
    }
    out[o] = 0;
    *olen = o;
    return 2 * k;
}

/* ---- name boxes ---- */

static struct box *find(HWND w)
{
    for (int i = 0; i < NBOX; i++) if (boxes[i].w == w) return &boxes[i];
    return 0;
}

/* EM_LIMITTEXT(4) on an Edit: track it; returns the new limit */
u32 namein_limit(HWND w, int ctrl_id)
{
    struct box *b = find(w);
    if (!b) { b = &boxes[nbox_next]; nbox_next = (nbox_next + 1) % NBOX; }
    b->w = w;
    b->sur = ctrl_id == 2725 || ctrl_id == 2601 || ctrl_id == 1124;      /* family name boxes */
    b->orig[0] = b->shown[0] = 0;
    return 24;
}

/* other Edit controls whose game text xlat changed (a biography in the PK editor): reading the box back
   unchanged gives the game its original text */
#define NED 8
static struct ed { HWND w; u32 h; int n; char orig[1024]; } eds[NED];
static int ned_next;

static u32 fnv(const char *s, int n)
{
    u32 h = 2166136261u;
    for (int i = 0; i < n; i++) h = (h ^ (u8)s[i]) * 16777619u;
    return h;
}

static struct ed *find_ed(HWND w)
{
    for (int i = 0; i < NED; i++) if (eds[i].w == w) return &eds[i];
    return 0;
}

int namein_tracked(HWND w) { return find(w) != 0 || find_ed(w) != 0; }

/* the game sets text s into the box, shown as e (0 = as is); edit = w is an Edit control */
void namein_settext(HWND w, const char *s, const char *e, int edit)
{
    struct box *b = find(w);
    if (!b && edit && s) {
        struct ed *d = find_ed(w);
        int n = nlen(s);
        if (!e || n >= (int)sizeof d->orig) { if (d) d->w = 0; return; }
        if (!d) { d = &eds[ned_next]; ned_next = (ned_next + 1) % NED; }
        d->w = w;
        for (int i = 0; i <= n; i++) d->orig[i] = s[i];
        d->n = nlen(e);
        d->h = fnv(e, d->n);
        return;
    }
    if (!b || !s) return;
    int n = nlen(s), m = e ? nlen(e) : 0;
    if (!e || n >= (int)sizeof b->orig || m >= (int)sizeof b->shown) { b->orig[0] = b->shown[0] = 0; return; }
    for (int i = 0; i <= n; i++) b->orig[i] = s[i];
    for (int i = 0; i <= m; i++) b->shown[i] = e[i];
}

static int syl(const char *w, int n)
{
    for (int i = 1; i <= PY_NSYL; i++) {
        const char *p = PY_SYL[i];
        int j = 0;
        while (j < n && p[j] && p[j] == w[j]) j++;
        if (j == n && !p[j]) return i;
    }
    return 0;
}

/* one word (lower case letters, ' = syllable break) -> Big5 into out; -> bytes, -1 = no pinyin */
static int word(const char *w, int n, char *out, int cap)
{
    int best[33], from[33], id[33];
    if (n > 32) return -1;
    best[0] = 0;
    for (int i = 1; i <= n; i++) {
        best[i] = 99;
        if (w[i - 1] == '\'') { if (best[i - 1] < 99) { best[i] = best[i - 1]; from[i] = i - 1; id[i] = 0; } continue; }
        for (int j = i - 1; j >= 0 && i - j <= 6; j--) {
            if (best[j] >= 99) continue;
            int s = syl(w + j, i - j);
            if (s && best[j] + 1 < best[i]) { best[i] = best[j] + 1; from[i] = j; id[i] = s; }
        }
    }
    if (best[n] >= 99) return -1;
    int seq[33], k = 0;
    for (int i = n; i > 0; i = from[i]) if (id[i]) seq[k++] = id[i];
    if (2 * k > cap) return -1;
    for (int t = 0; t < k; t++) {
        int s = seq[k - 1 - t];
        unsigned short z = t == 0 ? PY_A[s] : PY_B[s];
        out[2 * t] = (char)(z >> 8);
        out[2 * t + 1] = (char)z;
    }
    return 2 * k;
}

/* text s read from box w -> Big5 into out (cap bytes incl. NUL); -> length, or -1 = leave s as is */
int namein_convert(HWND w, const char *s, char *out, int cap)
{
    struct box *b = find(w);
    if (!s) return -1;
    if (!b) {
        struct ed *d = find_ed(w);
        int n = nlen(s);
        if (!d || n != d->n || fnv(s, n) != d->h || nlen(d->orig) >= cap) return -1;
        int m = nlen(d->orig);
        for (int i = 0; i <= m; i++) out[i] = d->orig[i];
        return m;
    }
    int n = nlen(s), letters = 0;
    for (int i = 0; i < n; i++) {
        u8 c = s[i];
        if (c >= 0x80) return -1;                                       /* Chinese typed or kept */
        if ((c | 32) >= 'a' && (c | 32) <= 'z') letters = 1;
    }
    if (!letters) return -1;
    if (b->shown[0] && nlen(b->shown) == n) {                           /* unchanged game text */
        int same = 1;
        for (int i = 0; i < n; i++) if (lower(s[i]) != lower(b->shown[i])) same = 0;
        if (same) {
            int m = nlen(b->orig);
            if (m >= cap) return -1;
            for (int i = 0; i <= m; i++) out[i] = b->orig[i];
            return m;
        }
    }
    char t[64];
    int m = 0;
    for (int i = 0; i < n && m < 63; i++) {
        int c = lower((u8)s[i]);
        if (c == ' ' || c == '-' || c == '.' || c == '\'' || c == 0x60) c = c == '\'' || c == 0x60 ? '\'' : ' ';
        else if (c < 'a' || c > 'z') return -1;
        t[m++] = (char)c;
    }
    t[m] = 0;
    int o = 0;
    if (b->sur) {                                                       /* a surname of the game */
        char u[64];
        int q = 0;
        for (int i = 0; i < m; i++) if (t[i] != ' ' && t[i] != '\'') u[q++] = t[i];
        u[q] = 0;
        for (int j = 0; j < PY_NSUR; j++) {
            const char *e = PY_SUR[j].en;
            int k = 0;
            while (e[k] && e[k] == u[k]) k++;
            if (!e[k] && !u[k]) {
                const char *z = PY_SUR[j].zh;
                int zl = nlen(z);
                if (zl >= cap) return -1;
                for (int i = 0; i <= zl; i++) out[i] = z[i];
                return zl;
            }
        }
    }
    for (int i = 0; i < m;) {
        while (i < m && t[i] == ' ') i++;
        int j = i;
        while (j < m && t[j] != ' ') j++;
        if (j > i) {
            int r = word(t + i, j - i, out + o, cap - 1 - o);
            if (r < 0) return -1;
            o += r;
        }
        i = j;
    }
    if (!o) return -1;
    out[o] = 0;
    return o;
}
