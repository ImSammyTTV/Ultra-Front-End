/* Ultra Front End's in-game helper (x64 only, no C runtime). Loaded into one game the person switched it on for, it does
   two things, and only while the app says Quick Access is open:
     1. The game keeps believing it is the active window: its top-level windows are subclassed and the deactivation messages
        (WM_ACTIVATEAPP FALSE, WM_ACTIVATE WA_INACTIVE, WM_NCACTIVATE FALSE, WM_KILLFOCUS) are kept from it, and its own
        GetActiveWindow / GetForegroundWindow / GetFocus answer with its window. So Quick Access can take the real focus
        while the game keeps running and playing sound. Once the menu closes, a game that is no longer in front gets the
        deactivation it missed; one that is back in front gets nothing extra.
     2. The controller reads as nothing pressed: XInputGetState, XInputGetStateEx (ordinal 100) and XInputGetKeystroke from
        xinput1_4, xinput1_3 and xinput9_1_0, and SDL2's controller and joystick getters and event calls, as imported by the
        game's own modules (those in the game's folder), are wrapped through their import tables.
   The signal is a manual-reset event the app owns, Local\UltraFrontEnd.InGame.<pid>: set = menu open. It is opened by name
   every few hundredths of a second and never held, so when the app closes it (asked to stop) or exits, it is gone, and the
   helper puts everything back and stays inert for the rest of the game's life. The app's second event,
   Local\UltraFrontEnd.InGameReady.<pid>, is set here once everything is in place and reset if the helper goes inert.
   Any failure while setting up undoes what was done and leaves the helper inert. It never draws, writes files (a debug log
   only when the tests' environment variable names one), opens connections, or reads or changes the game's data. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <psapi.h>
#include <intrin.h>

#ifndef _M_X64
#error The in-game helper is x64 only
#endif

#define DLL_NAME L"UltraFrontEndInGame.dll"
#define LOG_VAR L"ULTRAFRONTEND_INGAME_TEST_LOG"
#define POLL_MS 30      /* how often the app's event is looked at */
#define GRACE_MS 400    /* after the menu closes, how long the game may take to come back to the front */
#define RESCAN_MS 1000  /* new modules and windows are looked for this often */
#define MAX_PATCHES 512
#define MAX_WINDOWS 16
#define MAX_MODULES 1024
#define EVENT_SIZE 56   /* sizeof(SDL_Event) in SDL2 on 64-bit */

/* ---------- state ---------- */
static HMODULE g_self;
static DWORD g_pid;
static volatile LONG g_open;  /* menu open: the controller reads as nothing pressed */
static volatile LONG g_keep;  /* the game's deactivation is being kept from it (menu open, then the grace time) */
static volatile LONG g_dead;  /* put back for good */
static HANDLE g_ready;
static WCHAR g_event[96], g_readyName[96], g_root[MAX_PATH], g_log[MAX_PATH];
static int g_rootLen, g_logOn;
static HWND volatile g_keptActive, g_keptFocus;

static void zero(void *p, SIZE_T n) { __stosb((unsigned char *)p, 0, n); }
static void copy(void *d, const void *s, SIZE_T n) { __movsb((unsigned char *)d, (const unsigned char *)s, n); }

static void note(const char *fmt, ...)
{
    char line[512];
    va_list ap;
    HANDLE f;
    DWORD n;
    int len;
    if (!g_logOn)
        return;
    va_start(ap, fmt);
    len = wvsprintfA(line, fmt, ap);
    va_end(ap);
    if (len < 0 || len > 500)
        return;
    line[len++] = '\r';
    line[len++] = '\n';
    f = CreateFileW(g_log, FILE_APPEND_DATA, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (f != INVALID_HANDLE_VALUE) {
        WriteFile(f, line, (DWORD)len, &n, NULL);
        CloseHandle(f);
    }
}

/* ---------- hook targets: the real functions and what replaces them ---------- */
enum {
    T_XI = 0,                 /* 3 per xinput DLL: GetState, GetStateEx (ordinal 100), GetKeystroke */
    T_POLL = 9, T_WAIT, T_WAITTO, T_PEEP, T_GCBTN, T_GCAXIS, T_JBTN, T_JAXIS, T_JHAT, T_JBALL,
    T_ACTIVE, T_FORE, T_FOCUS,
    T_COUNT
};
static void *volatile g_real[T_COUNT];
static void *g_hook[T_COUNT];
static void *g_sdlFromId, *g_sdlInitial; /* SDL_JoystickFromInstanceID, SDL_JoystickGetAxisInitialState (called, not hooked) */
static int neutral(void) { return g_open && !g_dead; }
static int keeping(void) { return g_keep && !g_dead; }

typedef DWORD(WINAPI *XState)(DWORD, BYTE *);
typedef DWORD(WINAPI *XKey)(DWORD, DWORD, BYTE *);
#define XI_HOOKS(n)                                                                                                        \
    static DWORD WINAPI XGetState##n(DWORD i, BYTE *s)                                                                    \
    {                                                                                                                      \
        DWORD r = ((XState)g_real[T_XI + 3 * n])(i, s);                                                                    \
        if (r == ERROR_SUCCESS && s && neutral())                                                                          \
            zero(s + 4, 12); /* XINPUT_GAMEPAD: buttons, triggers, sticks; the packet number stays */                    \
        return r;                                                                                                          \
    }                                                                                                                      \
    static DWORD WINAPI XGetStateEx##n(DWORD i, BYTE *s)                                                                  \
    {                                                                                                                      \
        DWORD r = ((XState)g_real[T_XI + 3 * n + 1])(i, s);                                                                \
        if (r == ERROR_SUCCESS && s && neutral())                                                                          \
            zero(s + 4, 12);                                                                                               \
        return r;                                                                                                          \
    }                                                                                                                      \
    static DWORD WINAPI XGetKeystroke##n(DWORD i, DWORD reserved, BYTE *k)                                                \
    {                                                                                                                      \
        int tries;                                                                                                         \
        for (tries = 0; tries < 64; tries++) { /* presses are used up unseen; a release still arrives, so nothing sticks */ \
            DWORD r = ((XKey)g_real[T_XI + 3 * n + 2])(i, reserved, k);                                                    \
            if (r != ERROR_SUCCESS || !k || !neutral() || (*(WORD *)(k + 4) & 0x0002 /* XINPUT_KEYSTROKE_KEYUP */))        \
                return r;                                                                                                  \
        }                                                                                                                  \
        return ERROR_EMPTY;                                                                                                \
    }
XI_HOOKS(0)
XI_HOOKS(1)
XI_HOOKS(2)

/* SDL2: SDL_Event is a 56-byte union whose first Uint32 is its type. Joystick and controller axis events keep their value at
   byte 16, a hat event its value at byte 13 (SDL_events.h). */
typedef int(__cdecl *SPollFn)(BYTE *);
typedef int(__cdecl *SWaitToFn)(BYTE *, int);
typedef int(__cdecl *SPeepFn)(BYTE *, int, int, UINT32, UINT32);
typedef BYTE(__cdecl *SBtnFn)(void *, int);
typedef SHORT(__cdecl *SAxisFn)(void *, int);
typedef int(__cdecl *SBallFn)(void *, int, int *, int *);
typedef void *(__cdecl *SFromIdFn)(INT32);
typedef int(__cdecl *SInitialFn)(void *, int, SHORT *);

static SHORT rest_value(void *joystick, int axis)
{
    SHORT v = 0;
    if (joystick && g_sdlInitial && ((SInitialFn)g_sdlInitial)(joystick, axis, &v))
        return v; /* (a trigger rests at -32768 on a plain joystick) */
    return 0;
}

static int keep_event(BYTE *e) /* 0: dropped. Presses and motion away from rest are dropped; releases still arrive */
{
    switch (*(UINT32 *)e) {
    case 0x600: /* SDL_JOYAXISMOTION: put back at rest */
        *(SHORT *)(e + 16) = rest_value(g_sdlFromId ? ((SFromIdFn)g_sdlFromId)(*(INT32 *)(e + 8)) : NULL, e[12]);
        return 1;
    case 0x602: /* SDL_JOYHATMOTION: centred */
        e[13] = 0;
        return 1;
    case 0x650: /* SDL_CONTROLLERAXISMOTION: controller axes rest at 0 */
        *(SHORT *)(e + 16) = 0;
        return 1;
    case 0x601: /* SDL_JOYBALLMOTION */
    case 0x603: /* SDL_JOYBUTTONDOWN */
    case 0x651: /* SDL_CONTROLLERBUTTONDOWN */
    case 0x656: /* SDL_CONTROLLERTOUCHPADDOWN */
    case 0x657: /* SDL_CONTROLLERTOUCHPADMOTION */
    case 0x659: /* SDL_CONTROLLERSENSORUPDATE */
        return 0;
    default:
        return 1;
    }
}

static int __cdecl SPoll(BYTE *e)
{
    for (;;) {
        int r = ((SPollFn)g_real[T_POLL])(e);
        if (!r || !e || !neutral() || keep_event(e))
            return r;
    }
}
static int __cdecl SWait(BYTE *e)
{
    for (;;) {
        int r = ((SPollFn)g_real[T_WAIT])(e);
        if (!r || !e || !neutral() || keep_event(e))
            return r;
    }
}
static int __cdecl SWaitTo(BYTE *e, int ms)
{
    int r = ((SWaitToFn)g_real[T_WAITTO])(e, ms);
    while (r && e && neutral() && !keep_event(e)) /* one dropped: whatever else is already there, else as if it timed out */
        r = g_real[T_POLL] ? ((SPollFn)g_real[T_POLL])(e) : 0;
    return r;
}
static int __cdecl SPeep(BYTE *ev, int n, int action, UINT32 lo, UINT32 hi)
{
    int r = ((SPeepFn)g_real[T_PEEP])(ev, n, action, lo, hi), i, k = 0;
    if (r <= 0 || !ev || action == 0 /* SDL_ADDEVENT */ || !neutral())
        return r;
    for (i = 0; i < r; i++) {
        BYTE *e = ev + (SIZE_T)i * EVENT_SIZE;
        if (keep_event(e)) {
            if (k != i)
                copy(ev + (SIZE_T)k * EVENT_SIZE, e, EVENT_SIZE);
            k++;
        }
    }
    return k;
}
static BYTE __cdecl SGcButton(void *c, int b) { return neutral() ? 0 : ((SBtnFn)g_real[T_GCBTN])(c, b); }
static SHORT __cdecl SGcAxis(void *c, int a) { return neutral() ? 0 : ((SAxisFn)g_real[T_GCAXIS])(c, a); }
static BYTE __cdecl SJButton(void *j, int b) { return neutral() ? 0 : ((SBtnFn)g_real[T_JBTN])(j, b); }
static SHORT __cdecl SJAxis(void *j, int a) { return neutral() ? rest_value(j, a) : ((SAxisFn)g_real[T_JAXIS])(j, a); }
static BYTE __cdecl SJHat(void *j, int h) { return neutral() ? 0 : ((SBtnFn)g_real[T_JHAT])(j, h); }
static int __cdecl SJBall(void *j, int b, int *dx, int *dy)
{
    int r = ((SBallFn)g_real[T_JBALL])(j, b, dx, dy);
    if (neutral()) {
        if (dx)
            *dx = 0;
        if (dy)
            *dy = 0;
    }
    return r;
}

/* The game's own questions about the focus, answered with its window while its deactivation is being kept from it. */
typedef HWND(WINAPI *HwndFn)(void);
static DWORD window_pid(HWND h)
{
    DWORD p = 0;
    if (h)
        GetWindowThreadProcessId(h, &p);
    return p;
}
static HWND kept_for_thread(HWND h)
{
    return keeping() && h && IsWindow(h) && GetWindowThreadProcessId(h, NULL) == GetCurrentThreadId() ? h : NULL;
}
static HWND WINAPI FActive(void)
{
    HWND r = ((HwndFn)g_real[T_ACTIVE])(), k;
    return !r && (k = kept_for_thread(g_keptActive)) != NULL ? k : r;
}
static HWND WINAPI FFocus(void)
{
    HWND r = ((HwndFn)g_real[T_FOCUS])(), k;
    return !r && (k = kept_for_thread(g_keptFocus)) != NULL ? k : r;
}
static HWND WINAPI FFore(void)
{
    HWND r = ((HwndFn)g_real[T_FORE])(), k = g_keptActive;
    return keeping() && k && IsWindow(k) && window_pid(r) != g_pid ? k : r;
}

/* ---------- import table patches ---------- */
typedef struct { HMODULE mod; void **slot; void *orig, *hook; } Patch;
static Patch g_patch[MAX_PATCHES];
static int g_patches;

typedef struct { DWORD Attributes, DllNameRVA, ModuleHandleRVA, ImportAddressTableRVA, ImportNameTableRVA,
                 BoundImportAddressTableRVA, UnloadInformationTableRVA, TimeDateStamp; } DelayDesc;

static int write_slot(void **slot, void *value)
{
    DWORD old, tmp;
    if (!VirtualProtect(slot, sizeof(void *), PAGE_READWRITE, &old))
        return 0;
    InterlockedExchangePointer(slot, value);
    VirtualProtect(slot, sizeof(void *), old, &tmp);
    return 1;
}

static int target_of(void *value)
{
    int t;
    if (!value)
        return -1;
    for (t = 0; t < T_COUNT; t++)
        if (g_real[t] == value && g_hook[t])
            return t;
    return -1;
}

/* One table of import slots (n of them from rva); 0 on a failure that must undo everything. */
static int patch_table(HMODULE mod, BYTE *base, DWORD size, DWORD rva)
{
    void **slot;
    DWORD at;
    if (!rva || rva >= size)
        return 1;
    for (at = rva; at + sizeof(void *) <= size; at += sizeof(void *)) {
        int t;
        slot = (void **)(base + at);
        if (!*slot)
            break;
        t = target_of(*slot);
        if (t < 0)
            continue;
        if (g_patches >= MAX_PATCHES)
            return 0;
        g_patch[g_patches].mod = mod;
        g_patch[g_patches].slot = slot;
        g_patch[g_patches].orig = *slot;
        g_patch[g_patches].hook = g_hook[t];
        if (!write_slot(slot, g_hook[t]))
            return 0;
        g_patches++;
        note("hooked import %d in module %p", t, mod);
    }
    return 1;
}

static int patch_module(HMODULE mod)
{
    BYTE *base = (BYTE *)mod;
    IMAGE_DOS_HEADER *dos = (IMAGE_DOS_HEADER *)base;
    IMAGE_NT_HEADERS64 *nt;
    IMAGE_DATA_DIRECTORY *dir;
    DWORD size, at;
    if (dos->e_magic != IMAGE_DOS_SIGNATURE || dos->e_lfanew <= 0 || dos->e_lfanew > 0x1000)
        return 1;
    nt = (IMAGE_NT_HEADERS64 *)(base + dos->e_lfanew);
    if (nt->Signature != IMAGE_NT_SIGNATURE || nt->FileHeader.Machine != IMAGE_FILE_MACHINE_AMD64 ||
        nt->OptionalHeader.Magic != IMAGE_NT_OPTIONAL_HDR64_MAGIC)
        return 1;
    size = nt->OptionalHeader.SizeOfImage;
    dir = &nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_IMPORT];
    if (dir->VirtualAddress && dir->VirtualAddress < size) {
        for (at = dir->VirtualAddress; at + sizeof(IMAGE_IMPORT_DESCRIPTOR) <= size; at += sizeof(IMAGE_IMPORT_DESCRIPTOR)) {
            IMAGE_IMPORT_DESCRIPTOR *d = (IMAGE_IMPORT_DESCRIPTOR *)(base + at);
            if (!d->Name && !d->FirstThunk)
                break;
            if (!patch_table(mod, base, size, d->FirstThunk))
                return 0;
        }
    }
    dir = &nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT];
    if (dir->VirtualAddress && dir->VirtualAddress < size) { /* delay-loaded imports: only those already bound match */
        for (at = dir->VirtualAddress; at + sizeof(DelayDesc) <= size; at += sizeof(DelayDesc)) {
            DelayDesc *d = (DelayDesc *)(base + at);
            if (!d->DllNameRVA)
                break;
            if ((d->Attributes & 1) && !patch_table(mod, base, size, d->ImportAddressTableRVA))
                return 0;
        }
    }
    return 1;
}

static int in_game_folder(HMODULE mod)
{
    WCHAR path[MAX_PATH];
    DWORD n = GetModuleFileNameW(mod, path, MAX_PATH);
    if (!n || n >= MAX_PATH || (int)n <= g_rootLen)
        return 0;
    return CompareStringOrdinal(path, g_rootLen, g_root, g_rootLen, TRUE) == CSTR_EQUAL;
}

static HMODULE g_mods[MAX_MODULES];

static int patch_modules(void)
{
    DWORD need = 0, i, count;
    if (!K32EnumProcessModules(GetCurrentProcess(), g_mods, sizeof(g_mods), &need))
        return 1; /* (tried again at the next scan) */
    count = need / sizeof(HMODULE);
    if (count > MAX_MODULES)
        count = MAX_MODULES;
    for (i = 0; i < count; i++) {
        HMODULE held = NULL;
        int ok = 1;
        if (g_mods[i] == g_self)
            continue;
        /* held while it is read, so it can't be unloaded meanwhile */
        if (!GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS, (LPCWSTR)g_mods[i], &held) || held != g_mods[i]) {
            if (held)
                FreeLibrary(held);
            continue;
        }
        if (in_game_folder(held))
            ok = patch_module(held);
        FreeLibrary(held);
        if (!ok)
            return 0;
    }
    return 1;
}

static void unpatch_all(void)
{
    int i;
    for (i = g_patches - 1; i >= 0; i--) {
        Patch *p = &g_patch[i];
        HMODULE now = NULL;
        /* only where the module is still the one patched and the slot still holds this hook (else it's someone else's now) */
        if (GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS, (LPCWSTR)p->slot, &now) && now == p->mod && *p->slot == p->hook)
            write_slot(p->slot, p->orig);
        if (now)
            FreeLibrary(now);
    }
    g_patches = 0;
}

static void resolve(void)
{
    static const WCHAR *xi[3] = {L"xinput1_4.dll", L"xinput1_3.dll", L"xinput9_1_0.dll"};
    static const char *sdl[] = {"SDL_PollEvent", "SDL_WaitEvent", "SDL_WaitEventTimeout", "SDL_PeepEvents",
                                "SDL_GameControllerGetButton", "SDL_GameControllerGetAxis", "SDL_JoystickGetButton",
                                "SDL_JoystickGetAxis", "SDL_JoystickGetHat", "SDL_JoystickGetBall"};
    HMODULE m;
    int i;
    for (i = 0; i < 3; i++) { /* only DLLs the game has loaded itself: none is ever loaded here */
        m = GetModuleHandleW(xi[i]);
        if (m && !g_real[T_XI + 3 * i]) {
            g_real[T_XI + 3 * i + 1] = (void *)GetProcAddress(m, (LPCSTR)100);
            g_real[T_XI + 3 * i + 2] = (void *)GetProcAddress(m, "XInputGetKeystroke");
            g_real[T_XI + 3 * i] = (void *)GetProcAddress(m, "XInputGetState");
        }
    }
    m = GetModuleHandleW(L"SDL2.dll");
    if (m && !g_real[T_POLL]) {
        g_sdlFromId = (void *)GetProcAddress(m, "SDL_JoystickFromInstanceID");
        g_sdlInitial = (void *)GetProcAddress(m, "SDL_JoystickGetAxisInitialState");
        for (i = 1; i < 10; i++)
            g_real[T_POLL + i] = (void *)GetProcAddress(m, sdl[i]);
        g_real[T_POLL] = (void *)GetProcAddress(m, sdl[0]);
    }
    m = GetModuleHandleW(L"user32.dll");
    if (m && !g_real[T_ACTIVE]) {
        g_real[T_FORE] = (void *)GetProcAddress(m, "GetForegroundWindow");
        g_real[T_FOCUS] = (void *)GetProcAddress(m, "GetFocus");
        g_real[T_ACTIVE] = (void *)GetProcAddress(m, "GetActiveWindow");
    }
}

/* ---------- the game's windows ---------- */
#define M_APP 1
#define M_ACT 2
#define M_NC 4
#define M_FOCUS 8
typedef struct { HWND volatile hwnd; WNDPROC orig; int unicode; volatile LONG missed; } Win;
static Win g_win[MAX_WINDOWS];

static Win *find_win(HWND h)
{
    int i;
    for (i = 0; i < MAX_WINDOWS; i++)
        if (g_win[i].hwnd == h)
            return &g_win[i];
    return NULL;
}

static int menu_open_now(void) /* asked straight away when a deactivation arrives just as the menu opens */
{
    HANDLE e = OpenEventW(SYNCHRONIZE, FALSE, g_event);
    int open = 0;
    if (e) {
        open = WaitForSingleObject(e, 0) == WAIT_OBJECT_0;
        CloseHandle(e);
    }
    if (open && !g_dead) {
        InterlockedExchange(&g_keep, 1);
        InterlockedExchange(&g_open, 1);
    }
    return open;
}

static int elsewhere(HWND other) { return !other || window_pid(other) != g_pid; }

static LRESULT CALLBACK SubProc(HWND h, UINT m, WPARAM w, LPARAM l)
{
    Win *s = find_win(h);
    WNDPROC orig;
    LRESULT r;
    if (!s)
        return IsWindowUnicode(h) ? DefWindowProcW(h, m, w, l) : DefWindowProcA(h, m, w, l);
    orig = s->orig;
    if (!g_dead) {
        int deact = (m == WM_ACTIVATEAPP && !w) || (m == WM_ACTIVATE && LOWORD(w) == WA_INACTIVE && elsewhere((HWND)l)) ||
                    (m == WM_NCACTIVATE && !w) || (m == WM_KILLFOCUS && elsewhere((HWND)w));
        if (deact && (g_keep || menu_open_now())) {
            switch (m) {
            case WM_ACTIVATEAPP: InterlockedOr(&s->missed, M_APP); break;
            case WM_ACTIVATE: InterlockedOr(&s->missed, M_ACT); g_keptActive = h; break;
            case WM_NCACTIVATE: InterlockedOr(&s->missed, M_NC); break;
            default: InterlockedOr(&s->missed, M_FOCUS); g_keptFocus = h; break;
            }
            note("kept msg %x from window %p", m, h);
            return m == WM_NCACTIVATE ? TRUE : 0; /* (TRUE: Windows carries on with the deactivation itself) */
        }
        /* coming back to the front without ever having seen itself leave: the game is told nothing new. Windows' own
           handling still runs, so the keyboard focus lands where it would. */
        if (s->missed) {
            LONG bit = m == WM_ACTIVATEAPP && w ? M_APP : m == WM_ACTIVATE && LOWORD(w) != WA_INACTIVE ? M_ACT :
                       m == WM_NCACTIVATE && w ? M_NC : m == WM_SETFOCUS ? M_FOCUS : 0;
            if (bit && (InterlockedAnd(&s->missed, ~bit) & bit)) {
                note("matched msg %x on window %p", m, h);
                if (m == WM_ACTIVATE || m == WM_NCACTIVATE)
                    return s->unicode ? DefWindowProcW(h, m, w, l) : DefWindowProcA(h, m, w, l);
                return 0;
            }
        }
    }
    r = s->unicode ? CallWindowProcW(orig, h, m, w, l) : CallWindowProcA(orig, h, m, w, l);
    if (m == WM_NCDESTROY)
        InterlockedExchangePointer((void *volatile *)&s->hwnd, NULL);
    return r;
}

static BOOL CALLBACK each_window(HWND h, LPARAM unused)
{
    WCHAR cls[32];
    int i, free_slot = -1, uni;
    LONG_PTR old;
    (void)unused;
    if (window_pid(h) != g_pid || GetWindow(h, GW_OWNER) || (GetWindowLongPtrW(h, GWL_STYLE) & WS_CHILD))
        return TRUE;
    if (GetClassNameW(h, cls, 32) && (CompareStringOrdinal(cls, -1, L"IME", -1, TRUE) == CSTR_EQUAL ||
                                      CompareStringOrdinal(cls, -1, L"MSCTFIME UI", -1, TRUE) == CSTR_EQUAL))
        return TRUE;
    for (i = 0; i < MAX_WINDOWS; i++) {
        if (g_win[i].hwnd == h)
            return TRUE; /* already ours */
        if (!g_win[i].hwnd && free_slot < 0)
            free_slot = i;
    }
    if (free_slot < 0 || !IsWindowVisible(h))
        return TRUE;
    uni = IsWindowUnicode(h);
    g_win[free_slot].unicode = uni;
    g_win[free_slot].missed = 0;
    g_win[free_slot].orig = (WNDPROC)(uni ? GetWindowLongPtrW(h, GWLP_WNDPROC) : GetWindowLongPtrA(h, GWLP_WNDPROC));
    if (!g_win[free_slot].orig)
        return TRUE;
    g_win[free_slot].hwnd = h; /* ready before the window can reach SubProc */
    SetLastError(0);
    old = uni ? SetWindowLongPtrW(h, GWLP_WNDPROC, (LONG_PTR)SubProc) : SetWindowLongPtrA(h, GWLP_WNDPROC, (LONG_PTR)SubProc);
    if (!old && GetLastError()) {
        g_win[free_slot].hwnd = NULL;
        return TRUE;
    }
    g_win[free_slot].orig = (WNDPROC)old; /* (the same value, unless the game changed it in between) */
    note("subclassed window %p", h);
    return TRUE;
}

static void unsubclass_all(void)
{
    int i;
    for (i = 0; i < MAX_WINDOWS; i++) {
        HWND h = g_win[i].hwnd;
        if (!h || !IsWindow(h))
            continue;
        /* only where SubProc is still on top: under someone else's subclass it stays, passing everything through */
        if (g_win[i].unicode ? GetWindowLongPtrW(h, GWLP_WNDPROC) == (LONG_PTR)SubProc : GetWindowLongPtrA(h, GWLP_WNDPROC) == (LONG_PTR)SubProc) {
            if (g_win[i].unicode)
                SetWindowLongPtrW(h, GWLP_WNDPROC, (LONG_PTR)g_win[i].orig);
            else
                SetWindowLongPtrA(h, GWLP_WNDPROC, (LONG_PTR)g_win[i].orig);
        }
    }
}

/* The menu has closed (and the grace time is over), or the app has gone: what the game missed, if it isn't in front. */
static void end_keep(void)
{
    HWND fg = GetForegroundWindow();
    DWORD fpid = 0, ftid = fg ? GetWindowThreadProcessId(fg, &fpid) : 0;
    int i, ours = fg && fpid == g_pid;
    InterlockedExchange(&g_keep, 0);
    for (i = 0; i < MAX_WINDOWS; i++) {
        HWND h = g_win[i].hwnd;
        LONG m = InterlockedExchange(&g_win[i].missed, 0);
        if (!h || !m || ours || !IsWindow(h))
            continue;
        note("delivering missed %x to window %p", m, h);
        /* in Windows' own order, posted to the window's thread as sent messages */
        if (m & M_NC)
            SendNotifyMessageW(h, WM_NCACTIVATE, FALSE, 0);
        if (m & M_ACT)
            SendNotifyMessageW(h, WM_ACTIVATE, WA_INACTIVE, 0);
        if (m & M_APP)
            SendNotifyMessageW(h, WM_ACTIVATEAPP, FALSE, (LPARAM)ftid);
        if (m & M_FOCUS)
            SendNotifyMessageW(h, WM_KILLFOCUS, 0, 0);
    }
    g_keptActive = g_keptFocus = NULL;
    note("keep ended, game %s", ours ? "in front" : "not in front");
}

static int rescan(void)
{
    resolve();
    EnumWindows(each_window, 0);
    return patch_modules();
}

static void put_back(void)
{
    InterlockedExchange(&g_open, 0);
    end_keep();
    InterlockedExchange(&g_dead, 1);
    unpatch_all();
    unsubclass_all();
    if (g_ready) {
        ResetEvent(g_ready);
        CloseHandle(g_ready);
        g_ready = NULL;
    }
    note("put back, inert");
}

static DWORD WINAPI Watch(LPVOID unused)
{
    HANDLE e;
    HMODULE pin;
    DWORD n;
    ULONGLONG closed_at = 0, scanned = 0;
    int open = 0, i;
    (void)unused;
    g_pid = GetCurrentProcessId();
    n = GetEnvironmentVariableW(LOG_VAR, g_log, MAX_PATH);
    g_logOn = n > 0 && n < MAX_PATH;
    if (GetModuleHandleW(DLL_NAME) != g_self) { /* another copy is already in this game: this one does nothing */
        note("another copy is loaded, staying inert");
        return 0;
    }
    wsprintfW(g_event, L"Local\\UltraFrontEnd.InGame.%lu", g_pid);
    wsprintfW(g_readyName, L"Local\\UltraFrontEnd.InGameReady.%lu", g_pid);
    e = OpenEventW(SYNCHRONIZE, FALSE, g_event);
    if (!e) {
        note("no event from the app, staying inert");
        return 0;
    }
    CloseHandle(e);
    g_ready = OpenEventW(EVENT_MODIFY_STATE, FALSE, g_readyName);
    if (!g_ready) {
        note("no ready event from the app, staying inert");
        return 0;
    }
    n = GetModuleFileNameW(NULL, g_root, MAX_PATH); /* the game's folder: the folder of its program */
    if (!n || n >= MAX_PATH) {
        put_back();
        return 0;
    }
    for (i = (int)n - 1; i > 0 && g_root[i] != L'\\'; i--)
        ;
    if (i <= 2) {
        put_back();
        return 0;
    }
    g_root[i + 1] = 0;
    g_rootLen = i + 1;
    g_hook[T_XI + 0] = (void *)XGetState0; g_hook[T_XI + 1] = (void *)XGetStateEx0; g_hook[T_XI + 2] = (void *)XGetKeystroke0;
    g_hook[T_XI + 3] = (void *)XGetState1; g_hook[T_XI + 4] = (void *)XGetStateEx1; g_hook[T_XI + 5] = (void *)XGetKeystroke1;
    g_hook[T_XI + 6] = (void *)XGetState2; g_hook[T_XI + 7] = (void *)XGetStateEx2; g_hook[T_XI + 8] = (void *)XGetKeystroke2;
    g_hook[T_POLL] = (void *)SPoll; g_hook[T_WAIT] = (void *)SWait; g_hook[T_WAITTO] = (void *)SWaitTo; g_hook[T_PEEP] = (void *)SPeep;
    g_hook[T_GCBTN] = (void *)SGcButton; g_hook[T_GCAXIS] = (void *)SGcAxis; g_hook[T_JBTN] = (void *)SJButton; g_hook[T_JAXIS] = (void *)SJAxis;
    g_hook[T_JHAT] = (void *)SJHat; g_hook[T_JBALL] = (void *)SJBall;
    g_hook[T_ACTIVE] = (void *)FActive; g_hook[T_FORE] = (void *)FFore; g_hook[T_FOCUS] = (void *)FFocus;
    if (!rescan()) {
        note("setup failed, putting back");
        put_back();
        return 0;
    }
    /* never unloaded from now on, even if the game frees a library by this name: its hooks may still be on a thread's stack */
    GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_PIN, (LPCWSTR)Watch, &pin);
    SetEvent(g_ready);
    note("ready: %d import slots", g_patches);
    scanned = GetTickCount64();
    for (;;) {
        DWORD r;
        int now;
        e = OpenEventW(SYNCHRONIZE, FALSE, g_event);
        if (!e)
            break; /* the app closed it or has exited */
        r = WaitForSingleObject(e, open ? 0 : POLL_MS);
        CloseHandle(e);
        now = r == WAIT_OBJECT_0;
        if (now && !open) {
            InterlockedExchange(&g_keep, 1);
            InterlockedExchange(&g_open, 1);
            open = 1;
            closed_at = 0;
            note("menu open");
        } else if (!now && open) {
            InterlockedExchange(&g_open, 0); /* the controller is the game's again at once */
            open = 0;
            closed_at = GetTickCount64();
            note("menu closed");
        }
        if (!open && g_open) { /* (opened and closed again between two looks, seen only by SubProc) */
            InterlockedExchange(&g_open, 0);
            if (!closed_at)
                closed_at = GetTickCount64();
        }
        if (!open && g_keep && (!closed_at || GetTickCount64() - closed_at >= GRACE_MS)) {
            end_keep();
            closed_at = 0;
        }
        if (open)
            Sleep(POLL_MS);
        if (GetTickCount64() - scanned >= RESCAN_MS) {
            if (!rescan()) {
                note("rescan failed");
                break;
            }
            scanned = GetTickCount64();
        }
    }
    put_back();
    return 0;
}

BOOL WINAPI DllMain(HINSTANCE inst, DWORD reason, LPVOID reserved)
{
    (void)reserved;
    if (reason == DLL_PROCESS_ATTACH) {
        HANDLE t;
        g_self = inst;
        DisableThreadLibraryCalls(inst);
        t = CreateThread(NULL, 0, Watch, NULL, 0, NULL); /* (it starts once the loader is done) */
        if (t)
            CloseHandle(t);
    }
    return TRUE;
}
