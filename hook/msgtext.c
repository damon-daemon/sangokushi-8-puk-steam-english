/* Message text output (speech window, event text, prompts): our replacement of the script VM's print
   function 0x414cb0.

   Koei's function prints a string character by character on a fixed grid (cell 24 or 16 px wide,
   x snapped to the grid, line break when the line is full, page break -> the rest of the string is
   parked in a buffer for the next call) and knows only Big5 characters: ASCII digits, space, + and -
   are turned into full-width forms, any other ASCII byte ends the string. English needs proportional
   advance and breaks between words, so msg_print() below is the same function (same globals, same
   draw call, same page/park logic, same return flags) with three additions:
     - a printable ASCII byte is drawn as it is and advances by the width GDI measured for it
       (the draw function 0x45e820 measures every character with GetTextExtentPoint32A; hook.c
       passes the result to msg_extent());
     - names (officers, places, items: the names dictionary of hook.c) are put in English first;
     - before a word that does not fit in the rest of the line, the line is broken (and a page
       break taken when the window is full) -- with the widths from a table of the font's ASCII
       advances, built the first time the font is seen for the cell size.
   Chinese text is laid out as before (grid), also after English on the same line (then without
   the snap, with a fit check in front of the character).

   Installed by msg_init() (koeicda.c, once the EXE is decrypted): a JMP at 0x414cb0, only if the
   function's first bytes are the expected ones. */
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
typedef int BOOL;
#define WINAPI __stdcall
__declspec(dllimport) BOOL WINAPI VirtualProtect(void *, u32, u32, u32 *);
__declspec(dllimport) BOOL WINAPI FlushInstructionCache(void *, const void *, u32);
__declspec(dllimport) void *WINAPI GetCurrentProcess(void);

int hook_text_width(void *dc, const char *s, int n);     /* hook.c: the real GetTextExtentPoint32A */
char *hook_xlat(const char *s, char *out);              /* hook.c: names dictionary (4096-byte out) */
void hook_note(const char *s, u32 a, u32 b);

#define PRINT_VA   0x414cb0
#define B(a) (*(u8 *)(a))
#define W(a) (*(u16 *)(a))
#define D(a) (*(u32 *)(a))
#define CUR_X   0x79ec2c    /* u16 cursor, screen coordinates */
#define CUR_Y   0x79ec30
#define FLAGS   0x79e768    /* 0x10 free position (no clamp/snap), 1 no window setup, 4 drop parked text */
#define INDENT  0x79e76c    /* u16 left indent of continuation lines */
#define PARKED  0x79e778    /* char[]: rest of a string that did not fit on the page */
#define WIN_L   0x74118c    /* text window rect */
#define WIN_T   0x741190
#define WIN_R   0x741194
#define WIN_B   0x741198
#define OFF_X   0x74119c
#define OFF_Y   0x7411a0
#define LINE_H  0x79bb60    /* u8 */
#define CELL_W  0x79bb61    /* u8 */
#define PAGE_H  0x79bb64    /* u16 */
#define LINE_W  0x79bb68    /* u16 */
#define SCREEN  (*(u8 **)(*(u8 **)0xb2fb88 + 0xd4))
#define NARR_OFF   80       /* how far off centre the 480 px column may be (OFF_X 280, 300 seen at 1024) */
#define NARR_SHIFT 88       /* widen the column by this much on both sides ... */
#define NARR_LEFT  100      /* ... but keep this left margin */

typedef void (__thiscall *setup_t)(void *, int);
typedef void (__thiscall *draw_t)(void *, int, int, const char *, int);
typedef int (__cdecl *mbb_t)(int);
typedef void *(__thiscall *surf_t)(void *, int);
#define find_surface ((surf_t)0x4497f0)
#define win_setup ((setup_t)0x44bdc0)
#define draw_char ((draw_t)0x44b780)
#define is_lead   ((mbb_t)0x67f28d)
#define is_trail  ((mbb_t)0x67f2a0)

/* ASCII advances of the message font, one table per cell size (24 / 16 px) */
static struct tab { u8 ok, w[96]; } tabs[2];
static int drawing, seen_cx;        /* during draw_char: width GDI measured */
static u8 drawn;                    /* the ASCII character being drawn */
static struct tab *cur;
static u16 dirty_x, dirty_y;        /* cursor we left behind in a line with proportional text */
static int dirty_set;

static void build(struct tab *t, void *dc)
{
    char c[2] = {0, 0};
    for (int i = 0; i < 95; i++) {
        c[0] = (char)(0x20 + i);
        int w = hook_text_width(dc, c, 1);
        t->w[i] = (u8)(w < 0 ? 0 : w > 255 ? 255 : w);
    }
    t->ok = 1;
}

/* hook.c: every GetTextExtentPoint32A of the game */
void msg_extent(void *dc, const char *s, int n, int cx)
{
    if (!drawing || n != 1 || (u8)s[0] != drawn) return;
    seen_cx = cx;
    if (cur && (!cur->ok || cur->w[drawn - 0x20] != cx)) build(cur, dc);   /* new or changed font */
}

static int ascii(u8 c) { return c >= 0x20 && c <= 0x7e; }
static int cw(u8 c, int cell) { return cur->ok ? cur->w[c - 0x20] : c == ' ' ? cell / 3 : cell / 2; }
static int closing(u8 c)
{
    return c == ',' || c == '.' || c == '!' || c == '?' || c == ';' || c == ':' || c == ')' || c == '\'' || c == '"';
}

/* line width for English and the left shift of the draw position. The game sets a window's layout
   in its first draw call, so this is asked again for every character. */
static void limits(int *lim, int *shift)
{
    *lim = W(LINE_W); *shift = 0;
    if ((D(SCREEN + 0x100) & 0x80000) && *lim >= 800 && !D(WIN_L)) {
        int ox = (int)D(OFF_X), off = 2 * ox + 480 - *lim;       /* 0 = the Chinese column is centred */
        if (off >= -NARR_OFF && off <= NARR_OFF) {
            *shift = ox - NARR_LEFT < NARR_SHIFT ? ox - NARR_LEFT : NARR_SHIFT;
            if (*shift < 0) *shift = 0;
            *lim -= 2 * (ox - *shift);
        } else if (ox > 0 && ox < *lim - 100) *lim -= ox + 24;
    }
}

static char nbuf[4096];             /* the string with its names in English (officer, place, item ...) */

u32 __cdecl msg_print(const char *s)
{
    if (s && *s) {
        char *t = hook_xlat(s, nbuf);
        if (t) s = t;
    }
    u16 cx = W(CUR_X);
    u8 fl = B(FLAGS);
    char ch[3] = {0, 0, 0};
    const char *saved = 0, *start;
    u32 ret = 0, pend = 0;
    int cell, lh, dirty, wrapped = 0;

    if (!(fl & 0x10)) {
        u16 ay;
        if (cx < (u16)D(WIN_L)) W(CUR_X) = cx = (u16)D(WIN_L);
        ay = W(CUR_Y);
        if (ay < (u16)D(WIN_T)) W(CUR_Y) = ay = (u16)D(WIN_T);
        if (cx > W(WIN_R)) W(CUR_X) = cx = 0;
        if (ay > W(WIN_B)) W(CUR_Y) = 0;
    }
    dirty = dirty_set && W(CUR_X) == dirty_x && W(CUR_Y) == dirty_y;
    dirty_set = 0;
    if (!(fl & 1)) {
        win_setup(SCREEN, 0x1fd);
        cx = W(CUR_X);
    }
    char al;
    if (B(FLAGS) & 4) B(PARKED) = al = 0;
    else al = (char)B(PARKED);
    u16 bp = W(INDENT);
    u32 x;                                              /* relative to the window */
    if (!bp) x = (u16)(D(CUR_X) - D(WIN_L));
    else x = cx < bp ? bp : cx;
    u32 y = (u16)(D(CUR_Y) - D(WIN_T));
    u16 count;

    /* The screen text surface (narration) is created by the first draw, which also makes the whole
       screen the text window (0x44b780 -> 0x412e60): have that done before we look at the layout. */
    if ((D(SCREEN + 0x100) & 0x80000) && !find_surface(SCREEN, 0x1fd))
        draw_char(SCREEN, D(OFF_X) + D(WIN_L) + x, D(OFF_Y) + D(WIN_T) + y, "", 0x1fd);
    cell = B(CELL_W); lh = B(LINE_H);
    cur = &tabs[cell == 16];
    /* Full-screen event narration (text on the screen surface at OFF_X/OFF_Y, Chinese lines pre-broken
       at 20 characters = 480 px in the middle of the screen; the "window" is the whole screen, so no
       line would ever be full): English gets a centred column, NARR_SHIFT px wider on both sides. */
    int lim, shift;
    limits(&lim, &shift);
    {                                                   /* TEXTLOG: each new layout once */
        static u32 seen[64];
        static int nseen;
        u32 a = fl | cell << 8 | lh << 16 | (D(SCREEN + 0x100) & 0x80000 ? 1u << 24 : 0), b = W(LINE_W) | W(PAGE_H) << 16;
        u32 c = (u16)D(WIN_L) | D(WIN_T) << 16, d = W(WIN_R) | W(WIN_B) << 16, e = W(CUR_X) | W(CUR_Y) << 16;
        u32 h = (((((a * 31 + b) * 31 + c) * 31 + d) * 31 + e) * 31 + bp) * 31 + D(OFF_X) * 7 + D(OFF_Y);
        int i;
        for (i = 0; i < nseen && seen[i] != h; i++) ;
        if (i == nseen && nseen < 64) {
            seen[nseen++] = h;
            hook_note("msg: flags/cell/lineh, linew/pageh", a, b);
            hook_note("msg: win l/t, r/b", c, d);
            hook_note("msg: cursor x/y, indent", e, bp);
            hook_note("msg: offset x, y", D(OFF_X), D(OFF_Y));
        }
    }

again:
    if (al) {
        pend |= 1;
        saved = s;
        s = (const char *)PARKED;
    }
    start = s;
    al = *s;
    count = 0;
    while (al) {
        u8 c = (u8)al;
        int prop = 0, adv;
        if (count >= 0x4b0) goto stop;
        if (c == '\n') {
            s++;
            wrapped = 0;
            goto newline;
        }
        cell = B(CELL_W); lh = B(LINE_H);
        limits(&lim, &shift);
        if (ascii(c)) {
            int indent = W(INDENT), lw = lim;
            prop = 1;
            if (wrapped && c == ' ' && (int)x == indent) {      /* no space at the start of a broken line */
                s++; count++; al = *s;
                continue;
            }
            /* word start: does the word fit? (a string that starts with closing punctuation
               belongs to the word the previous string ended with) */
            if (c != ' ' && (s == start || s[-1] == ' ' || s[-1] == '\n') && !(s == start && closing(c))) {
                int w = 0;
                for (const u8 *p = (const u8 *)s; ascii(*p) && *p != ' '; p++) w += cw(*p, cell);
                if ((int)x > indent && (int)x + w > lw && w <= lw - indent) goto wrap;
            }
            if (c != ' ' && (int)x > indent && (int)x + cw(c, cell) > lw && !(s == start && closing(c))) goto wrap;
            ch[0] = (char)c; ch[1] = 0;
        } else {
            if (!is_lead((signed char)s[0]) || !is_trail((signed char)s[1])) {
                B(PARKED) = 0;
                return ret | 0x100;
            }
            if (dirty && (int)x > W(INDENT) && (int)x + cell > lim) goto wrap;
            ch[0] = s[0]; ch[1] = s[1];
            s++;
        }
        s++;
        wrapped = 0;
        if (!(B(FLAGS) & 0x10)) {
            if (!prop && !dirty) x -= (u16)x % cell;
            y -= (u16)y % lh;
        }
        if (prop) dirty = 1;
        adv = cell;
        if (prop && c == ' ') adv = cw(c, cell);                /* nothing to draw */
        else {
            u8 *scr = SCREEN;
            drawn = prop ? c : 0; seen_cx = -1; drawing = prop;
            if (D(scr + 0x100) & 0x80000) draw_char(scr, D(OFF_X) - shift + D(WIN_L) + x, D(OFF_Y) + D(WIN_T) + y, ch, 0x1fd);
            else draw_char(scr, D(WIN_L) + x, D(WIN_T) + y, ch, 0x1fd);
            drawing = 0;
            if (prop) adv = seen_cx >= 0 ? seen_cx : cw(c, cell);
        }
        x = (u16)(x + adv);
        if (!prop && (u16)x >= W(LINE_W)) {                    /* grid line full */
            if (*s == '\n') { s++; count++; }
            goto newline;
        }
        goto next;
    wrap:
        wrapped = 1;
    newline:
        bp = W(INDENT);
        x = bp;
        y = (u16)(y + B(LINE_H));
        dirty = 0;
        if ((u16)y >= W(PAGE_H)) { ret |= 1; goto stop; }
        if (wrapped) { al = *s; continue; }                     /* the word is still to print */
    next:
        bp = W(INDENT);
        al = *s;
        count++;
    }
    goto end;
stop:
    if (*s) goto park;
end:
    if (ret & 1) goto park;
    if (!(pend & 1)) { B(PARKED) = 0; goto done; }
    s = saved;
    if (!s || !*s) goto done;
    pend &= ~1u;
    B(PARKED) = 0;
    al = 0;
    goto again;
park:
    x = bp;
    y = 0;
    {
        char *d = (char *)PARKED;
        while ((*d++ = *s++)) ;
    }
    if (!B(PARKED)) ret &= ~1u;
    dirty = 0;
done:
    if (!bp) W(CUR_X) = (u16)(D(WIN_L) + x);
    else W(CUR_X) = (u16)x;
    W(CUR_Y) = (u16)(D(WIN_T) + y);
    if (dirty) { dirty_set = 1; dirty_x = W(CUR_X); dirty_y = W(CUR_Y); }
    return ret;
}

/* the game passes the string in EAX */
__attribute__((naked)) static void print_stub(void)
{
    __asm__("pushl %eax\n"
            "calll _msg_print\n"
            "addl $4, %esp\n"
            "retl\n");
}

void msg_init(void)
{
    static const u8 head[] = {0x83, 0xec, 0x1c, 0x66, 0x8b, 0x0d, 0x2c, 0xec, 0x79, 0x00};
    u8 *at = (u8 *)PRINT_VA;
    u32 old, rel = (u32)print_stub - (PRINT_VA + 5);
    for (unsigned i = 0; i < sizeof head; i++)
        if (at[i] != head[i]) { hook_note("msg: print function differs, not hooked", PRINT_VA, 0); return; }
    VirtualProtect(at, 5, 0x40, &old);
    at[0] = 0xe9;
    for (int k = 0; k < 4; k++) at[1 + k] = (u8)(rel >> (8 * k));
    VirtualProtect(at, 5, old, &old);
    FlushInstructionCache(GetCurrentProcess(), at, 5);
    hook_note("msg: print hooked", PRINT_VA, (u32)print_stub);
}
