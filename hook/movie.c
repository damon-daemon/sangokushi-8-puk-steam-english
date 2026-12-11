/* No opening movie, skippable ending. San8WPK.exe plays opening.avi / ending.avi with MCI (avivideo): MCI_OPEN with the
   file name, MCI_PLAY with MCI_NOTIFY (callback = the movie window), and goes on when that window gets
   MM_MCINOTIFY(MCI_NOTIFY_SUCCESSFUL, device) (handler 0x511440). The game has no skip key: its
   WH_GETMESSAGE hook only forwards mouse messages from the video window.
   h_mciSendCommandA (EXE import, hooked in hook.c) remembers the device of an .avi and, while it
   plays, a small thread watches for a left click, Esc, Space or Enter while one of the game's windows
   is in front: on release it wakes the game thread, which (in DispatchMessageA: MCI commands only
   work from the thread that opened the device) stops the device, seeks it to the end and plays from
   there with MCI_NOTIFY, so the game gets a real end-of-movie notification. (A posted notification alone is not enough: the movie
   window's parent then rewinds and replays it, WM_COMMAND code 7 via 0x511240 -> 0x511360.) (The key must first be seen up after the play
   started, and is acted on when released, so the click does not also go to the title screen.)
   The opening movie (opening.avi) is not shown at all: its MCI_PLAY (from the game thread) first
   seeks the device to the end, so the play ends at once with the normal notification. */
typedef unsigned int u32;
typedef unsigned short u16;
typedef void *HANDLE;
typedef void *HWND;
typedef int BOOL;
#define WINAPI __stdcall

__declspec(dllimport) HANDLE WINAPI CreateThread(void *, u32, u32 (WINAPI *)(void *), void *, u32, u32 *);
__declspec(dllimport) void WINAPI Sleep(u32);
__declspec(dllimport) u32 WINAPI GetCurrentProcessId(void);
__declspec(dllimport) short WINAPI GetAsyncKeyState(int);
__declspec(dllimport) HWND WINAPI GetForegroundWindow(void);
__declspec(dllimport) BOOL WINAPI PostMessageA(HWND, u32, u32, long);
__declspec(dllimport) u32 WINAPI GetWindowThreadProcessId(HWND, u32 *);

void hook_note(const char *s, u32 a, u32 b);

#define MCI_OPEN 0x803
#define MCI_CLOSE 0x804
#define MCI_PLAY 0x806
#define MCI_STOP 0x808
#define MCI_SEEK 0x807
#define MCI_WAIT 2
#define MCI_SEEK_TO_END 0x200
#define MCI_NOTIFY 1
#define MCI_FROM 4
#define MCI_TO 8
#define MCI_OPEN_ELEMENT 0x200
#define MCI_OPEN_TYPE_ID 0x1000
#define MCI_OPEN_ELEMENT_ID 0x800

u32 (WINAPI *o_mciSendCommandA)(u32, u32, u32, u32);

static volatile u32 avi_dev, play_dev, callback, skip_dev, opening_dev;
static volatile int thread_up;

static int is_avi(const char *s)
{
    const char *e = 0;
    for (; *s; s++) if (*s == '.') e = s;
    return e && (e[1] | 32) == 'a' && (e[2] | 32) == 'v' && (e[3] | 32) == 'i' && !e[4];
}

static int is_opening(const char *s)
{
    const char *b = s, *t = "opening.avi";
    for (; *s; s++) if (*s == '\\' || *s == '/' || *s == ':') b = s + 1;
    for (; *t; b++, t++) if ((*b | 32) != *t) return 0;
    return !*b;
}

static int ours_in_front(void)
{
    u32 pid = 0;
    HWND w = GetForegroundWindow();
    if (!w) return 0;
    GetWindowThreadProcessId(w, &pid);
    return pid == GetCurrentProcessId();
}

static int key_down(void)
{
    static const int keys[] = {0x01 /* left button */, 0x1b /* Esc */, 0x20 /* Space */, 0x0d /* Enter */};
    for (unsigned i = 0; i < sizeof keys / sizeof *keys; i++)
        if (GetAsyncKeyState(keys[i]) & 0x8000) return 1;
    return 0;
}

static u32 WINAPI watch(void *arg)
{
    int was_up = 0, pressed = 0;
    (void)arg;
    for (;;) {
        Sleep(30);
        u32 dev = play_dev;
        if (!dev) { was_up = pressed = 0; continue; }
        int down = key_down() && ours_in_front();
        if (!down) {
            if (pressed) {                          /* released: skip (on the game's thread) */
                skip_dev = dev;
                PostMessageA((HWND)callback, 0 /* WM_NULL: wakes the message loop */, 0, 0);
                pressed = 0;
            }
            was_up = 1;
        } else if (was_up) {
            pressed = 1;
        }
    }
    return 0;
}

/* MCI devices only take commands from the thread that opened them: the skip runs in the game
   thread's DispatchMessageA (EXE import, hooked in hook.c) */
long (WINAPI *o_DispatchMessageA)(const void *);

void test_mouse(const void *msg);     /* hook.c: test driving */

long WINAPI h_DispatchMessageA(const void *m)
{
    test_mouse(m);
    u32 dev = skip_dev;
    if (dev) {
        u32 none[3] = {0, 0, 0}, play[3] = {callback, 0, 0};
        skip_dev = 0;
        if (dev == play_dev) {
            play_dev = 0;
            u32 r1 = o_mciSendCommandA(dev, MCI_STOP, MCI_WAIT, (u32)none);
            u32 r2 = o_mciSendCommandA(dev, MCI_SEEK, MCI_SEEK_TO_END | MCI_WAIT, (u32)none);
            u32 r3 = o_mciSendCommandA(dev, MCI_PLAY, MCI_NOTIFY, (u32)play);
            hook_note("movie skipped", dev, callback);
            hook_note("movie stop/seek/play", (r1 << 16) | r2, r3);
        }
    }
    return o_DispatchMessageA(m);
}

u32 WINAPI h_mciSendCommandA(u32 dev, u32 msg, u32 flags, u32 parms)
{
    u32 *p = (u32 *)parms;
    if (msg == MCI_PLAY && dev && dev == opening_dev && (flags & MCI_NOTIFY)) {
        u32 none[3] = {0, 0, 0};
        u32 r1 = o_mciSendCommandA(dev, MCI_SEEK, MCI_SEEK_TO_END | MCI_WAIT, (u32)none);
        u32 r2 = o_mciSendCommandA(dev, msg, flags & ~(u32)(MCI_FROM | MCI_TO), parms);
        hook_note("opening movie left out: seek/play", r1, r2);
        return r2;
    }
    u32 r = o_mciSendCommandA(dev, msg, flags, parms);
    if (r) return r;
    if (msg == MCI_OPEN && p && (flags & MCI_OPEN_ELEMENT) && !(flags & MCI_OPEN_ELEMENT_ID)
            && p[3] && is_avi((const char *)p[3])) {
        avi_dev = (u16)p[1];                        /* MCI_OPEN_PARMS.wDeviceID */
        opening_dev = is_opening((const char *)p[3]) ? avi_dev : 0;
    } else if (msg == MCI_PLAY && dev && dev == avi_dev && p && (flags & MCI_NOTIFY)) {
        callback = p[0];                            /* MCI_PLAY_PARMS.dwCallback */
        play_dev = dev;
        if (!thread_up) {
            thread_up = 1;
            CreateThread(0, 0, watch, 0, 0, 0);
        }
    } else if ((msg == MCI_CLOSE || msg == MCI_STOP) && dev && dev == play_dev) {
        play_dev = 0;
        if (msg == MCI_CLOSE) avi_dev = opening_dev = 0;
    }
    return r;
}
