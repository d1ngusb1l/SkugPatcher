/* GameStart.dll: gives the game the start options from launch-options.txt and brings its window to
   the front. The mod's script loads it, because at that moment SkullLoader's own functions cannot
   reach the game's memory yet.

   The game opens its window first and reads its options after that. The one call that reads them is
   sent through here; the options are added to the text the game got from Steam, and it handles them
   as usual. Only the running game's memory changes. It also ends the game if the patch window was
   closed without Play. Addresses are offsets from the game's start. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#define TIMESTAMP 0x6AF3723F
#define IMAGE_SIZE 0x8BD000
#define CALL 0x117C4A     /* in the game's setup: call READ */
#define READ 0x11AC70     /* reads all options; ecx = the command line as a string object */
#define APPEND 0x052520   /* adds text to a string object */
#define LIST 0x1D39A0     /* fills the list of options that are looked up by name; ecx = the string */
#define KEYBOARD 0x85EA50 /* pointer that is set right after the options have been read */
#define WINDOW 0x85EA1C   /* the game's window */
#define LIMIT 1000

/* The game's own functions take the string in ecx. For APPEND, edx is not used. */
typedef void(__fastcall *Append)(void *string, void *unused, const char *text, unsigned length);
typedef void(__fastcall *List)(void *string);

/* What start() returns; mod/native_mod.lua has the same list. */
enum { OK, NOT_SUPPORTED, CHANGED, TOO_LATE, TOO_LONG, NOT_WRITABLE };

static char *game, folder[MAX_PATH], options[LIMIT + 2];
static void *stockRead;

static HANDLE openFile(const char *name, DWORD access, DWORD how) {
    char path[MAX_PATH + 32];
    lstrcpyA(path, folder);
    lstrcatA(path, name);
    return CreateFileA(path, access, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, how, 0, NULL);
}

/* The first line of launch-options.txt behind one space, or nothing. */
static int readOptions(void) {
    HANDLE file = openFile("launch-options.txt", GENERIC_READ, OPEN_EXISTING);
    DWORD size = 0, length = 0, from = 0;
    options[0] = ' ';
    if (file != INVALID_HANDLE_VALUE) {
        if (!ReadFile(file, options + 1, LIMIT + 1, &size, NULL)) size = 0;
        CloseHandle(file);
    }
    while (length < size && options[1 + length] != '\r' && options[1 + length] != '\n') length++;
    if (length > LIMIT) return 0;
    for (DWORD i = 1; i <= length; i++)
        if ((unsigned char)options[i] < ' ') options[i] = ' ';
    while (length && options[length] == ' ') length--;
    while (from < length && options[1 + from] == ' ') from++;
    for (DWORD i = from; from && i <= length; i++) options[i - from] = options[i];
    options[length ? length - from + 1 : 0] = 0;
    return 1;
}

static void report(const char *text) {
    HANDLE file = openFile("log.txt", FILE_APPEND_DATA, OPEN_ALWAYS);
    DWORD done;
    if (file == INVALID_HANDLE_VALUE) return;
    WriteFile(file, text, lstrlenA(text), &done, NULL);
    CloseHandle(file);
}

/* Runs on the game's own thread, just before it reads its options. */
static void __cdecl beforeRead(void *line) {
    HWND window = *(HWND *)(game + WINDOW);
    if (options[0]) {
        ((Append)(game + APPEND))(line, NULL, options, lstrlenA(options));
        ((List)(game + LIST))(line);
        report("Launch options:");
        report(options);
        report("\n");
    }
    /* The patch window was in front until now. Without the keyboard, keys such as 0 do nothing. */
    if (GetForegroundWindow() != window) SetForegroundWindow(window);
    report(GetForegroundWindow() == window ? "Game window: in front\n"
                                           : "Game window: not in front, click it to use the keyboard\n");
}

/* Stands in for READ: calls beforeRead with ecx, leaves every register as it was and goes on in the game. */
#ifdef _MSC_VER
static __declspec(naked) void hook(void) {
    __asm {
        pushad
        push ecx
        call beforeRead
        add esp, 4
        popad
        jmp stockRead
    }
}
#else
static __attribute__((naked)) void hook(void) {
    __asm__("pushal\n\t"
            "pushl %%ecx\n\t"
            "call %P0\n\t"
            "addl $4, %%esp\n\t"
            "popal\n\t"
            "jmp *%1" : : "i"(beforeRead), "m"(stockRead));
}
#endif

static int same(const char *at, const char *bytes, int count) {
    while (count--)
        if (at[count] != bytes[count]) return 0;
    return 1;
}

/* Finds the folder this file is in, and keeps the file loaded, because the game goes on calling into it. */
static int stayLoaded(void) {
    HMODULE self;
    DWORD length;
    if (!GetModuleHandleExA(GET_MODULE_HANDLE_EX_FLAG_PIN | GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS, (const char *)folder, &self)) return 0;
    length = GetModuleFileNameA(self, folder, MAX_PATH);
    if (!length || length >= MAX_PATH) return 0;
    while (length && folder[length - 1] != '\\') length--;
    folder[length] = 0;
    return length != 0;
}

/* Called by Lua as a C function. The number it returns is a count of results for Lua, so the script
   passes enough values and counts what comes back. */
__declspec(dllexport) int start(void *lua) {
    IMAGE_NT_HEADERS32 *header;
    DWORD old;
    LONG distance;
    (void)lua;
    game = (char *)GetModuleHandleA(NULL);
    header = (IMAGE_NT_HEADERS32 *)(game + ((IMAGE_DOS_HEADER *)game)->e_lfanew);
    if (header->FileHeader.TimeDateStamp != TIMESTAMP || header->OptionalHeader.SizeOfImage != IMAGE_SIZE) return NOT_SUPPORTED;
    distance = READ - CALL - 5;
    if (game[CALL] != (char)0xE8 || !same(game + CALL + 1, (char *)&distance, 4)
        || !same(game + APPEND, "\x55\x8B\xEC\x83\xEC\x10\x53\x8B\x5D\x0C\x56\x57\x8B\xF9\x8B\x57", 16)
        || !same(game + LIST, "\x53\x8B\xDC\x83\xEC\x08\x83\xE4\xF8\x83\xC4\x04\x55", 13)) return CHANGED;
    if (*(void **)(game + KEYBOARD)) return TOO_LATE;
    if (!stayLoaded()) return NOT_WRITABLE;
    if (!readOptions()) return TOO_LONG;
    stockRead = game + READ;
    distance = (char *)hook - (game + CALL + 5);
    if (!VirtualProtect(game + CALL, 5, PAGE_EXECUTE_READWRITE, &old)) return NOT_WRITABLE;
    CopyMemory(game + CALL + 1, &distance, 4);
    VirtualProtect(game + CALL, 5, old, &old);
    FlushInstructionCache(GetCurrentProcess(), game + CALL, 5);
    return OK;
}

/* Ends the game before it has started, when the patch window was closed without Play. The script runs
   while Windows is still loading a DLL; ExitProcess would run every DLL's cleanup in that state. */
__declspec(dllexport) int quit(void *lua) {
    (void)lua;
    TerminateProcess(GetCurrentProcess(), 0);
    return 0;
}
