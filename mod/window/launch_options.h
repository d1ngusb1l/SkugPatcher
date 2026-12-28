/* The "Launch options" window, included by patch_window.c.

   The game's own start options, as read from the option parser of version 3.7.20 (0x51ac70) and
   from the places that look up an option by name. FOLDER\launch-options.txt keeps them as one line
   of text, written the way Steam's launch options are; game_start.c hands that line to the game.
   Options that do nothing in this version (-noframelimit, -enablecloudsaves) or only repeat the
   default (-showping, -autoframeskip) are not listed, but can be typed into "Also add". */
enum { ID_OPTIONS = 200, ID_OPTION_LIST, ID_SIZE, ID_SCALE, ID_OTHER, ID_CLEAR, ID_OPTION_NOTE };
#define MAX_LINE 1000 /* what game_start.c accepts */

typedef struct { const wchar_t *flag, *about; int exclusive; BOOL on; } Option;
typedef struct { const wchar_t *name; int first; } Section;

/* Two options with the same number other than 0 cannot be used together. */
static Option options[] = {
    {L"-debugkeys", L"Training and replays: 0 stops and resumes, - slows down, then steps one frame, = back to normal", 0, 0},
    {L"-enablereplays", L"Saves every match as a replay and opens the replay menu", 0, 0},
    {L"-screenCapture", L"Hides the debug key and playback text, for clean recordings", 0, 0},
    {L"-ascendhigher", L"Adds an input delay setting for offline play to the menus", 0, 0},
    {L"-fs", L"Fullscreen", 1, 0},
    {L"-fw", L"Fullscreen as a borderless window", 1, 0},
    {L"-novsync", L"Turns vertical sync off", 2, 0},
    {L"-forcevsync", L"Keeps vertical sync on, also in a window", 2, 0},
    {L"-noframeskip", L"Never skips frames to catch up (offline)", 0, 0},
    {L"-disableextrasupershadows", L"Fewer shadow copies during supers", 0, 0},
    {L"-disablelighting", L"Turns the lighting on characters off", 0, 0},
    {L"-disablerainbowdouble", L"Stops the color cycling of Double's rainbow palette", 0, 0},
    {L"-oldunfocusbehavior", L"The game pauses while its window is not in front", 0, 0},
    {L"-ctrlshiftdrag", L"The window only moves with the mouse while Ctrl and Shift are held", 0, 0},
    {L"-defaultkeys", L"Resets all buttons to default at every launch while this is on", 0, 0},
    {L"-socdlikehitbox", L"Keyboard: up and down together count as up", 0, 0},
    {L"-vjoyfix", L"Reads the direction hat of more controllers; can break PS3 controllers", 0, 0},
    {L"-IncludeAllControllers", L"Also accepts devices that do not call themselves a game controller", 0, 0},
    {L"-nomenuwrap", L"Menus stop at the end instead of jumping back to the top", 0, 0},
    {L"-useclipboard", L"Copies menu text to the clipboard for screen readers, with a sound for the recovery spark", 0, 0},
    {L"-useclipboardsound", L"The same, and also a sound whenever the text changes", 0, 0},
    {L"-forceDisableTOLK", L"Turns the built-in screen reader support off", 0, 0},
    {L"-noonlineconfirm", L"No confirmation after picking a team online", 0, 0},
    {L"-disablewifidot", L"Hides the Wi-Fi warning dot online", 0, 0},
    {L"-noshowping", L"Hides the ping online", 0, 0},
    {L"-enablerollbackcamera", L"Smooths the camera after a rollback", 0, 0},
    {L"-log", L"Writes a log file. The game shows a warning at every launch and can run slower", 0, 0},
    {L"-logtoconsole", L"Writes the game's messages to the console window", 0, 0},
    {L"-ggpolog", L"Writes a log of online matches. The game shows a warning at every launch", 0, 0},
    {L"-ggpodebug", L"Developer option for online play, not tried", 0, 0},
    {L"-newSteamP2P", L"Developer option for Steam connections, not tried", 0, 0},
    {L"-inputResetButtonActive", L"Developer option for the training mode reset, not tried", 0, 0},
    {L"-savedatabughelp", L"Developer option: copies details of a save file problem to the clipboard", 0, 0},
    {L"-locqa", L"Developer option for checking translations, not tried", 0, 0},
    {L"-disablecrashdumps", L"Does not write a file when the game crashes", 0, 0},
    {L"--nomainmenu", L"Developer option: starts without the main menu, not tried", 0, 0},
};
static const Section sections[] = {
    {L"Training and replays", 0}, {L"Picture", 4}, {L"Window", 12}, {L"Controls", 14}, {L"Menus and screen readers", 18},
    {L"Online", 22}, {L"Logs and developer options", 26},
};
#define OPTION_COUNT ((int)(sizeof options / sizeof *options))
#define SECTION_COUNT ((int)(sizeof sections / sizeof *sections))

static wchar_t gameSize[32], gameScale[16], otherOptions[MAX_LINE + 1];
static HWND optionWindow, optionList, optionNote, sizeBox, scaleBox, otherBox;
static BOOL optionFill, optionsTaken;

static void addWord(wchar_t *line, const wchar_t *word) {
    if (*line && *word) append(line, MAX_LINE + 1, L" ", -1);
    append(line, MAX_LINE + 1, word, -1);
}

/* The next word of a line; text in quotes stays together. */
static BOOL nextWord(const wchar_t **at, wchar_t *word, int size) {
    int length = 0;
    BOOL quoted = FALSE;
    while (**at && **at <= L' ') ++*at;
    for (; **at && (quoted || **at > L' '); ++*at) {
        if (**at == L'"') quoted = !quoted;
        if (length < size - 1) word[length++] = **at;
    }
    word[length] = 0;
    return length > 0;
}

static void splitLine(const wchar_t *line) {
    static wchar_t word[MAX_LINE + 1];
    *gameSize = *gameScale = *otherOptions = 0;
    for (int i = 0; i < OPTION_COUNT; i++) options[i].on = FALSE;
    while (nextWord(&line, word, MAX_LINE + 1)) {
        int i = 0;
        while (i < OPTION_COUNT && wcscmp(options[i].flag, word)) i++;
        if (i < OPTION_COUNT) options[i].on = TRUE;
        else if (!wcscmp(word, L"-res")) nextWord(&line, gameSize, 32);
        else if (!wcscmp(word, L"-sc")) nextWord(&line, gameScale, 16);
        else addWord(otherOptions, word);
    }
}

static void joinLine(wchar_t *line) {
    *line = 0;
    for (int i = 0; i < OPTION_COUNT; i++)
        if (options[i].on) addWord(line, options[i].flag);
    if (*gameSize) { addWord(line, L"-res"); addWord(line, gameSize); }
    if (*gameScale) { addWord(line, L"-sc"); addWord(line, gameScale); }
    addWord(line, otherOptions);
}

static FILE *optionFile(const wchar_t *mode) {
    wchar_t path[MAX_PATH * 2 + 32];
    swprintf(path, MAX_PATH * 2 + 32, L"%ls\\launch-options.txt", folder);
    return _wfopen(path, mode);
}

/* The game reads its command line in the Windows code page, so the file uses that too. */
static void readOptions(void) {
    char bytes[MAX_LINE * 2 + 1];
    static wchar_t line[MAX_LINE * 2 + 1];
    FILE *file = optionFile(L"rb");
    if (!file) return;
    int size = (int)fread(bytes, 1, MAX_LINE * 2, file);
    fclose(file);
    line[MultiByteToWideChar(CP_ACP, 0, bytes, size, line, MAX_LINE * 2)] = 0;
    splitLine(line);
}

static BOOL writeOptions(void) {
    static wchar_t line[MAX_LINE + 1];
    char bytes[MAX_LINE * 2 + 1];
    joinLine(line);
    int size = WideCharToMultiByte(CP_ACP, 0, line, -1, bytes, sizeof bytes, NULL, NULL);
    FILE *file = optionFile(L"wb");
    if (!file) return FALSE;
    fprintf(file, "%s\r\n", size > 0 ? bytes : "");
    return fclose(file) == 0;
}

static int optionsOn(void) {
    int count = (*gameSize != 0) + (*gameScale != 0) + (*otherOptions != 0);
    for (int i = 0; i < OPTION_COUNT; i++) count += options[i].on;
    return count;
}

static const Option *exclusiveWith(int row) {
    for (int i = 0; i < OPTION_COUNT; i++)
        if (i != row && options[row].on && options[i].on && options[row].exclusive && options[i].exclusive == options[row].exclusive)
            return &options[i];
    return NULL;
}

static void showOptionNote(void) {
    wchar_t text[256] = L"These are the game's own start options. They are added to the ones set in Steam.";
    for (int i = 0; i < OPTION_COUNT; i++) {
        const Option *other = exclusiveWith(i);
        if (!other) continue;
        swprintf(text, 256, L"Conflict: %ls and %ls cannot be used together. Turn one of them off.", options[i].flag, other->flag);
        break;
    }
    SetWindowTextW(optionNote, text);
    InvalidateRect(optionNote, NULL, TRUE);
    InvalidateRect(optionList, NULL, FALSE);
}

static void fillOptions(void) {
    optionFill = TRUE;
    for (int i = 0; i < OPTION_COUNT; i++) ListView_SetCheckState(optionList, i, options[i].on);
    SetWindowTextW(sizeBox, gameSize);
    SetWindowTextW(scaleBox, gameScale);
    SetWindowTextW(otherBox, otherOptions);
    optionFill = FALSE;
    showOptionNote();
}

static BOOL validSize(const wchar_t *text) {
    wchar_t *end;
    if (!*text) return TRUE;
    long wide = wcstol(text, &end, 10);
    if (*end != L'x' || wide < 160 || wide > 16384) return FALSE;
    long high = wcstol(end + 1, &end, 10);
    return !*end && high >= 90 && high <= 16384;
}

static BOOL validScale(const wchar_t *text) {
    wchar_t *end;
    long value = wcstol(text, &end, 10);
    return !*text || (!*end && value >= 70 && value <= 100);
}

/* Takes the boxes over, or says what is wrong with them. */
static BOOL takeOptions(void) {
    static wchar_t other[MAX_LINE + 1], line[MAX_LINE + 1];
    wchar_t size[32], factor[16];
    const wchar_t *problem = NULL;
    HWND wrong = optionList;
    GetWindowTextW(sizeBox, size, 32);
    GetWindowTextW(scaleBox, factor, 16);
    GetWindowTextW(otherBox, other, MAX_LINE + 1);
    for (int i = 0; i < OPTION_COUNT; i++)
        if (exclusiveWith(i)) problem = L"Two of the options cannot be used together. Turn one of them off.";
    if (!validSize(size)) problem = L"Write the game size as WIDTHxHEIGHT, for example 1280x720, or leave it empty.", wrong = sizeBox;
    else if (!validScale(factor)) problem = L"Write the picture scale as a number from 70 to 100, or leave it empty.", wrong = scaleBox;
    if (!problem) {
        lstrcpyW(gameSize, size);
        lstrcpyW(gameScale, factor);
        lstrcpyW(otherOptions, other);
        joinLine(line);
        if (lstrlenW(line) >= MAX_LINE) problem = L"This is more text than the game can take. Shorten \"Also add\".", wrong = otherBox;
    }
    if (!problem) return TRUE;
    MessageBoxW(optionWindow, problem, L"Launch options", MB_OK | MB_ICONERROR);
    SetFocus(wrong);
    return FALSE;
}

static HWND part(const wchar_t *type, const wchar_t *text, DWORD style, DWORD extended, int id, int x, int y, int w, int h) {
    HWND made = CreateWindowExW(extended, type, text, WS_CHILD | WS_VISIBLE | style, scale(x), scale(y), scale(w), scale(h),
                                optionWindow, (HMENU)(INT_PTR)id, GetModuleHandleW(NULL), NULL);
    SendMessageW(made, WM_SETFONT, (WPARAM)font, TRUE);
    return made;
}

static void createOptions(void) {
    static const wchar_t *sizes[] = {L"1280x720", L"1600x900", L"1920x1080", L"2560x1440", L"3840x2160"};
    LVCOLUMNW column = {0};
    optionNote = part(L"STATIC", L"", SS_NOPREFIX, 0, ID_OPTION_NOTE, 12, 12, 756, 22);
    optionList = part(WC_LISTVIEWW, L"Launch options", WS_TABSTOP | LVS_REPORT | LVS_SINGLESEL | LVS_SHOWSELALWAYS | LVS_NOCOLUMNHEADER,
                      WS_EX_CLIENTEDGE, ID_OPTION_LIST, 12, 40, 756, 360);
    ListView_SetExtendedListViewStyle(optionList, LVS_EX_CHECKBOXES | LVS_EX_FULLROWSELECT | LVS_EX_DOUBLEBUFFER);
    column.mask = LVCF_WIDTH;
    column.cx = scale(210);
    ListView_InsertColumn(optionList, 0, &column);
    column.cx = scale(756 - 210 - 6) - GetSystemMetrics(SM_CXVSCROLL);
    ListView_InsertColumn(optionList, 1, &column);
    ListView_EnableGroupView(optionList, TRUE);
    for (int s = 0; s < SECTION_COUNT; s++) {
        LVGROUP group = {0};
        group.cbSize = sizeof group;
        group.mask = LVGF_HEADER | LVGF_GROUPID;
        group.pszHeader = (wchar_t *)sections[s].name;
        group.iGroupId = s;
        ListView_InsertGroup(optionList, -1, &group);
    }
    optionFill = TRUE;
    for (int i = 0, s = 0; i < OPTION_COUNT; i++) {
        LVITEMW row = {0};
        while (s + 1 < SECTION_COUNT && sections[s + 1].first <= i) s++;
        row.mask = LVIF_TEXT | LVIF_GROUPID;
        row.iItem = i;
        row.iGroupId = s;
        row.pszText = (wchar_t *)options[i].flag;
        ListView_InsertItem(optionList, &row);
        ListView_SetItemText(optionList, i, 1, (wchar_t *)options[i].about);
    }
    optionFill = FALSE;
    part(L"STATIC", L"&Game size:", 0, 0, 0, 12, 415, 74, 20);
    sizeBox = part(L"COMBOBOX", L"", WS_TABSTOP | WS_VSCROLL | CBS_DROPDOWN | CBS_AUTOHSCROLL, 0, ID_SIZE, 88, 411, 130, 200);
    for (int i = 0; i < (int)(sizeof sizes / sizeof *sizes); i++) SendMessageW(sizeBox, CB_ADDSTRING, 0, (LPARAM)sizes[i]);
    SendMessageW(sizeBox, CB_LIMITTEXT, 20, 0);
    part(L"STATIC", L"&Picture scale %:", 0, 0, 0, 238, 415, 104, 20);
    scaleBox = part(L"EDIT", L"", WS_TABSTOP | ES_AUTOHSCROLL, WS_EX_CLIENTEDGE, ID_SCALE, 344, 411, 50, 25);
    SendMessageW(scaleBox, EM_LIMITTEXT, 10, 0);
    part(L"STATIC", L"Leave both empty to use the game's own setting.", 0, 0, 0, 412, 415, 356, 20);
    part(L"STATIC", L"&Also add:", 0, 0, 0, 12, 451, 74, 20);
    otherBox = part(L"EDIT", L"", WS_TABSTOP | ES_AUTOHSCROLL, WS_EX_CLIENTEDGE, ID_OTHER, 88, 447, 680, 25);
    SendMessageW(otherBox, EM_LIMITTEXT, MAX_LINE - 1, 0);
    part(L"BUTTON", L"&Turn all off", WS_TABSTOP, 0, ID_CLEAR, 12, 488, 120, 32);
    part(L"BUTTON", L"OK", WS_TABSTOP | BS_DEFPUSHBUTTON, 0, IDOK, 516, 488, 120, 32);
    part(L"BUTTON", L"Cancel", WS_TABSTOP, 0, IDCANCEL, 648, 488, 120, 32);
    fillOptions();
}

static LRESULT CALLBACK handleOptions(HWND self, UINT type, WPARAM w, LPARAM l) {
    switch (type) {
    case WM_CREATE: optionWindow = self; createOptions(); return 0;
    case WM_CTLCOLORSTATIC: {
        BOOL red = FALSE;
        for (int i = 0; (HWND)l == optionNote && i < OPTION_COUNT; i++) red |= exclusiveWith(i) != NULL;
        SetTextColor((HDC)w, red ? RED : GetSysColor(COLOR_WINDOWTEXT));
        SetBkColor((HDC)w, GetSysColor(COLOR_BTNFACE));
        return (LRESULT)GetSysColorBrush(COLOR_BTNFACE);
    }
    case WM_NOTIFY: {
        NMHDR *note = (NMHDR *)l;
        if (note->idFrom != ID_OPTION_LIST) break;
        if (note->code == NM_CUSTOMDRAW) {
            NMLVCUSTOMDRAW *draw = (NMLVCUSTOMDRAW *)l;
            int row = (int)draw->nmcd.dwItemSpec;
            if (draw->nmcd.dwDrawStage == CDDS_PREPAINT) return CDRF_NOTIFYITEMDRAW;
            if (draw->nmcd.dwDrawStage != CDDS_ITEMPREPAINT || row < 0 || row >= OPTION_COUNT) return CDRF_DODEFAULT;
            if (exclusiveWith(row)) draw->clrText = RED;
            return CDRF_DODEFAULT;
        }
        if (note->code == LVN_ITEMCHANGED && !optionFill) {
            NMLISTVIEW *change = (NMLISTVIEW *)l;
            if ((change->uNewState ^ change->uOldState) & LVIS_STATEIMAGEMASK && change->iItem >= 0 && change->iItem < OPTION_COUNT) {
                options[change->iItem].on = ListView_GetCheckState(optionList, change->iItem) != 0;
                showOptionNote();
            }
        }
        return 0;
    }
    case WM_CLOSE:
        /* First, or Windows hands the focus to another program. */
        EnableWindow(GetWindow(self, GW_OWNER), TRUE);
        DestroyWindow(self);
        return 0;
    case WM_COMMAND:
        if (LOWORD(w) == IDOK && takeOptions()) optionsTaken = TRUE, SendMessageW(self, WM_CLOSE, 0, 0);
        else if (LOWORD(w) == IDCANCEL) SendMessageW(self, WM_CLOSE, 0, 0);
        else if (LOWORD(w) == ID_CLEAR) splitLine(L""), fillOptions();
        return 0;
    }
    return DefWindowProcW(self, type, w, l);
}

/* Shows the window until OK or Cancel. Nothing is saved here: Play or Save writes the file. */
static void editOptions(HWND owner) {
    static wchar_t before[MAX_LINE + 1];
    WNDCLASSW type = {0};
    RECT size = {0, 0, scale(780), scale(532)}, at;
    MSG next;
    joinLine(before);
    type.lpfnWndProc = handleOptions;
    type.hInstance = GetModuleHandleW(NULL);
    type.hCursor = LoadCursorW(NULL, (LPCWSTR)IDC_ARROW);
    type.hbrBackground = GetSysColorBrush(COLOR_BTNFACE);
    type.lpszClassName = L"SkugLaunchOptions";
    RegisterClassW(&type);
    AdjustWindowRectEx(&size, WS_POPUP | WS_CAPTION | WS_SYSMENU, FALSE, WS_EX_CONTROLPARENT | WS_EX_DLGMODALFRAME);
    GetWindowRect(owner, &at);
    int width = size.right - size.left, height = size.bottom - size.top;
    HWND made = CreateWindowExW(WS_EX_CONTROLPARENT | WS_EX_DLGMODALFRAME, type.lpszClassName, L"Launch options",
                                WS_POPUP | WS_CAPTION | WS_SYSMENU | WS_CLIPCHILDREN, max(0, (at.left + at.right - width) / 2),
                                max(0, (at.top + at.bottom - height) / 2), width, height, owner, NULL, type.hInstance, NULL);
    if (!made) return;
    EnableWindow(owner, FALSE);
    ShowWindow(made, SW_SHOWNORMAL);
    SetFocus(optionList);
    optionsTaken = FALSE;
    while (IsWindow(made) && GetMessageW(&next, NULL, 0, 0) > 0)
        if (!IsDialogMessageW(made, &next)) {
            TranslateMessage(&next);
            DispatchMessageW(&next);
        }
    if (!optionsTaken) splitLine(before);
}
