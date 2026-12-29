/* The window that opens before the game: every patch with a check box, conflicts in red.

   Usage: PatchWindow.exe FOLDER during a launch; without FOLDER it uses the folder it is in and
   leaves the answer for the next launch. native_mod.lua writes FOLDER\window.txt (tab-separated rows)
   and starts this program. The answer goes to FOLDER\choices.txt: one KEY=0 or KEY=1 per line,
   then "done" for Play, or "closed" if the window was closed; then nothing changes and the game
   does not start.
   The setup line that players send each other is in share.h.
   The game's start options are in launch_options.h and go to FOLDER\launch-options.txt.
   All rules about files stay in the Lua script; this only shows rows and keeps needs and
   conflicts straight while the player clicks.

   The first row on the left stands for all characters. The Show box limits both lists to the
   patches with one tag, and the check boxes on the left then only switch those. */
#define WINVER 0x0601
#define _WIN32_WINNT 0x0601
#include <windows.h>
#include <commctrl.h>
#include <shellapi.h>
#include <stdio.h>
#include <stdlib.h>
#include <wchar.h>

#define MAX_GROUPS 64
#define MAX_ITEMS 1024
enum { ID_GROUPS = 100, ID_ITEMS, ID_DETAILS, ID_DEFAULTS, ID_ALL_OFF, ID_AGAIN, ID_BANNER, ID_TAGS, ID_TAG_ON, ID_TAG_OFF, ID_LAUNCH, ID_COPY, ID_PASTE };
#define MAX_TAGS 64
#define ALL (-1) /* the row for all characters */
#define RED RGB(196, 20, 20)
#define GREY RGB(110, 110, 110)

typedef struct { wchar_t *key, *name, *problem; } Group;
typedef struct {
    wchar_t *key, *group, *label, *title, *needs, *clashes, *problem, *tags, *mark; /* mark: checksum of what it does, or empty */
    BOOL on, standard, fresh, own; /* own: part of the release */
} Item;

static Group groups[MAX_GROUPS];
static Item items[MAX_ITEMS];
static wchar_t tags[MAX_TAGS][32];
static int groupCount, itemCount, tagCount, shown[MAX_ITEMS], shownCount;
static int listed[MAX_GROUPS + 1], listedCount, chosen = ALL; /* the group of each row on the left, and the selected one */
static const wchar_t *tag = L""; /* the tag shown, or nothing for all patches */
static wchar_t folder[MAX_PATH * 2], *caption = L"Patches", *message = L"";
static BOOL again = TRUE, launching, filling, answered;
static HWND window, groupList, itemList, details, banner, againBox, optionButton, buttons[3], tagText, tagBox, tagButtons[2], codeText, shareButtons[2];
static HFONT font, bold;
static int dpi = 96;

static int scale(int value) { return MulDiv(value, dpi, 96); }

static Item *findItem(const wchar_t *key, size_t length) {
    for (int i = 0; i < itemCount; i++)
        if (wcslen(items[i].key) == length && !wcsncmp(items[i].key, key, length)) return &items[i];
    return NULL;
}

static BOOL isTakeover(const Item *item) { return !wcsncmp(item->key, L"takeover.", 9); }

static int groupOf(const Item *item) {
    for (int g = 0; g < groupCount; g++)
        if (!wcscmp(item->group, groups[g].key)) return g;
    return 0;
}

static BOOL inGroup(const Item *item, int group) { return group == ALL || !wcscmp(item->group, groups[group].key); }

static BOOL hasTag(const Item *item, const wchar_t *name) {
    size_t length = wcslen(name);
    for (const wchar_t *at = item->tags; *at;) {
        size_t size = wcscspn(at, L"|");
        if (size == length && !wcsncmp(at, name, size)) return TRUE;
        at += size + (at[size] == L'|');
    }
    return FALSE;
}

/* Whether the Show box lets a patch through. Replacing another mod is not a patch and only shows without a tag. */
static BOOL matches(const Item *item) { return !*tag || hasTag(item, tag); }

/* The next KEY=REASON of item->clashes or item->needs, separated by bars. */
static Item *nextPair(const wchar_t **at, const wchar_t **reason, int *reasonLength) {
    while (**at) {
        const wchar_t *start = *at;
        size_t length = wcscspn(start, L"|"), key = wcscspn(start, L"=|");
        *at = start + length + (start[length] == L'|');
        Item *found = findItem(start, key);
        if (found && key < length) {
            *reason = start + key + 1;
            *reasonLength = (int)(length - key - 1);
            return found;
        }
    }
    return NULL;
}

static Item *activeClash(const Item *item, const wchar_t **reason, int *length) {
    const wchar_t *at = item->clashes;
    if (item->on)
        for (Item *other; (other = nextPair(&at, reason, length));)
            if (other->on) return other;
    return NULL;
}

/* A patch this one cannot do without and that is off. The reason starts with * if the stock game is in the way. */
static Item *missingNeed(const Item *item, const wchar_t **reason, int *length) {
    const wchar_t *at = item->needs;
    if (item->on)
        for (Item *need; (need = nextPair(&at, reason, length));)
            if (!need->on) return need;
    return NULL;
}

/* The other mod's hold on a character, unless the player chose to replace it. */
static const wchar_t *groupProblem(int group) {
    if (group == ALL) return L"";
    for (int i = 0; i < itemCount; i++)
        if (inGroup(&items[i], group) && !wcsncmp(items[i].key, L"takeover.", 9) && items[i].on) return L"";
    return groups[group].problem;
}

static const wchar_t *statusOf(const Item *item, BOOL *red) {
    const wchar_t *reason;
    int length;
    *red = TRUE;
    if (activeClash(item, &reason, &length)) return L"CONFLICT";
    if (missingNeed(item, &reason, &length)) return *reason == L'*' ? L"CONFLICT" : L"NEEDS PATCH";
    if (item->on && *item->problem) return L"PROBLEM";
    if (item->on && !isTakeover(item) && *groupProblem(groupOf(item))) return L"CONFLICT";
    *red = FALSE;
    if (item->fresh) return L"New";
    return L"";
}

static BOOL groupRed(int group) {
    if (group == ALL) return FALSE;
    BOOL red = FALSE;
    for (int i = 0; i < itemCount && !red; i++)
        if (inGroup(&items[i], group)) statusOf(&items[i], &red);
    return red;
}

static void append(wchar_t *to, size_t size, const wchar_t *text, int length) {
    size_t used = wcslen(to), extra = length < 0 ? wcslen(text) : (size_t)length;
    if (used + extra + 1 > size) extra = size - used - 1;
    wmemcpy(to + used, text, extra);
    to[used + extra] = 0;
}

static void showDetails(void) {
    static wchar_t text[16384];
    const wchar_t *reason, *at;
    int length, row = ListView_GetNextItem(itemList, -1, LVNI_SELECTED);
    text[0] = 0;
    int group = chosen == ALL && row >= 0 && row < shownCount ? groupOf(&items[shown[row]]) : chosen;
    if (*groupProblem(group)) {
        append(text, 16384, L"CONFLICT: ", -1);
        append(text, 16384, groupProblem(group), -1);
        append(text, 16384, L"\r\n\r\n", -1);
    }
    if (row >= 0 && row < shownCount) {
        Item *item = &items[shown[row]];
        append(text, 16384, item->label, -1);
        for (const wchar_t *name = item->tags, *mark = L"  ["; *name; mark = L", ") {
            size_t size = wcscspn(name, L"|");
            append(text, 16384, mark, -1);
            append(text, 16384, name, (int)size);
            name += size + (name[size] == L'|');
        }
        append(text, 16384, *item->tags ? L"]\r\n" : L"\r\n", -1);
        append(text, 16384, item->title, -1);
        append(text, 16384, L".\r\n", -1);
        if (*item->problem) {
            append(text, 16384, L"\r\n", -1);
            append(text, 16384, item->problem, -1);
            append(text, 16384, L"\r\n", -1);
        }
        at = item->needs;
        for (Item *need; (need = nextPair(&at, &reason, &length));) {
            BOOL stock = *reason == L'*';
            append(text, 16384, !item->on || need->on ? L"\r\nNeeds " : stock ? L"\r\nCONFLICT with the stock game. Needs " : L"\r\nMISSING: needs ", -1);
            append(text, 16384, need->label, -1);
            append(text, 16384, L": ", -1);
            append(text, 16384, reason + stock, length - stock);
        }
        for (int i = 0; i < itemCount; i++) {
            at = items[i].needs;
            for (Item *need; items[i].on && (need = nextPair(&at, &reason, &length));) {
                if (need != item) continue;
                append(text, 16384, item->on ? L"\r\nNeeded by " : L"\r\nTurned off, but needed by ", -1);
                append(text, 16384, items[i].label, -1);
            }
        }
        at = item->clashes;
        for (Item *other; (other = nextPair(&at, &reason, &length));) {
            append(text, 16384, item->on && other->on ? L"\r\nCONFLICT with " : L"\r\nCannot be used with ", -1);
            append(text, 16384, other->label, -1);
            append(text, 16384, L": ", -1);
            append(text, 16384, reason, length);
        }
    }
    SetWindowTextW(details, text);
}

#include "share.h"

static int conflictCount(void) {
    const wchar_t *reason;
    int count = 0, length;
    for (int i = 0; i < itemCount; i++) 
        count += activeClash(&items[i], &reason, &length) || missingNeed(&items[i], &reason, &length);
    return count;
}

static void refresh(void) {
    wchar_t text[600];
    BOOL red;
    BOOL hidden = FALSE;
    int problems = 0;
    filling = TRUE;
    for (int row = 0; row < listedCount; row++) {
        int total = 0, on = 0;
        for (int i = 0; i < itemCount; i++)
            if (inGroup(&items[i], listed[row]) && matches(&items[i]) && !isTakeover(&items[i])) total++, on += items[i].on;
        swprintf(text, 600, L"%d of %d", on, total);
        ListView_SetItemText(groupList, row, 1, text);
        ListView_SetCheckState(groupList, row, on > 0);
    }
    for (int g = 0; g < groupCount; g++) problems += groupRed(g);
    for (int i = 0; i < itemCount && !hidden; i++) {
        statusOf(&items[i], &red);
        hidden = red && !matches(&items[i]);
    }
    for (int row = 0; row < shownCount; row++) {
        Item *item = &items[shown[row]];
        ListView_SetCheckState(itemList, row, item->on);
        ListView_SetItemText(itemList, row, 2, (wchar_t *)statusOf(item, &red));
    }
    filling = FALSE;
    if (conflictCount())
        lstrcpyW(text, L"Some patches conflict or need another patch. Look for the red names on the left.");
    else if (*message)
        lstrcpynW(text, message, 600);
    else if (problems)
        lstrcpyW(text, L"Some patches will not be in the game. Look for the red names on the left.");
    else
        lstrcpyW(text, launching ? L"Choose the patches for this launch. Your choice is kept for the next one."
                                 : L"Choose the patches for the next launch.");
    if (hidden) lstrcatW(text, L" Some are only listed under All patches.");
    SetWindowTextW(banner, text);
    if (!baseMark) lstrcpyW(text, L"Match code: none, because the mod's files are from different versions");
    else if (!allFine()) lstrcpyW(text, L"Match code: none while a name is red");
    else {
        wchar_t code[10];
        matchCode(code);
        swprintf(text, 600, L"Match code: %ls  (same code, same patches)", code);
    }
    SetWindowTextW(codeText, text);
    for (int i = 0; i < 2; i++) EnableWindow(shareButtons[i], baseMark != NULL);
    InvalidateRect(banner, NULL, TRUE);
    InvalidateRect(groupList, NULL, FALSE);
    InvalidateRect(itemList, NULL, FALSE);
    showDetails();
}

static void showGroup(int group) {
    LVITEMW entry = {0};
    filling = TRUE;
    chosen = group;
    ListView_DeleteAllItems(itemList);
    shownCount = 0;
    for (int i = 0; i < itemCount; i++) {
        if (!inGroup(&items[i], group) || !matches(&items[i])) continue;
        wchar_t text[400] = L"";
        if (group == ALL) {
            append(text, 400, groups[groupOf(&items[i])].name, -1);
            append(text, 400, L": ", -1);
        }
        append(text, 400, items[i].label, -1);
        entry.mask = LVIF_TEXT;
        entry.iItem = shownCount;
        entry.pszText = text;
        ListView_InsertItem(itemList, &entry);
        text[0] = 0;
        for (const wchar_t *name = items[i].tags; *name;) {
            size_t size = wcscspn(name, L"|");
            if (*text) append(text, 400, L", ", -1);
            append(text, 400, name, (int)size);
            name += size + (name[size] == L'|');
        }
        ListView_SetItemText(itemList, shownCount, 1, text);
        shown[shownCount++] = i;
    }
    /* A patch that needs attention is selected, so its error shows below. */
    int first = 0;
    BOOL red;
    for (int row = shownCount - 1; row >= 0; row--) {
        statusOf(&items[shown[row]], &red);
        if (red) first = row;
    }
    ListView_SetItemState(itemList, first, LVIS_SELECTED | LVIS_FOCUSED, LVIS_SELECTED | LVIS_FOCUSED);
    ListView_EnsureVisible(itemList, first, FALSE);
    filling = FALSE;
    refresh();
}

/* The left list: all characters, then every group with a patch the Show box lets through. Selects one group. */
static void showGroups(int group) {
    LVITEMW row = {0};
    int selected = 0;
    filling = TRUE;
    ListView_DeleteAllItems(groupList);
    listedCount = 0;
    for (int g = ALL; g < groupCount; g++) {
        BOOL any = g == ALL || !*tag;
        for (int i = 0; i < itemCount && !any; i++) any = inGroup(&items[i], g) && matches(&items[i]);
        if (!any) continue;
        row.mask = LVIF_TEXT;
        row.iItem = listedCount;
        row.pszText = g == ALL ? L"All characters" : groups[g].name;
        ListView_InsertItem(groupList, &row);
        if (g == group) selected = listedCount;
        listed[listedCount++] = g;
    }
    ListView_SetItemState(groupList, selected, LVIS_SELECTED | LVIS_FOCUSED, LVIS_SELECTED | LVIS_FOCUSED);
    ListView_EnsureVisible(groupList, selected, FALSE);
    filling = FALSE;
    showGroup(listed[selected]);
}

static void showTag(int index, int group) {
    tag = index > 0 && index <= tagCount ? tags[index - 1] : L"";
    SendMessageW(tagBox, CB_SETCURSEL, *tag ? index : 0, 0);
    for (int i = 0; i < 2; i++) ShowWindow(tagButtons[i], *tag ? SW_SHOW : SW_HIDE);
    showGroups(group);
}

/* A group's listed patches off, or on. Without a tag, on means the standard ones, or all if none is standard. */
static void toggleGroup(int group, BOOL on) {
    BOOL any = FALSE;
    for (int pass = 0; pass < 2 && !any; pass++)
        for (int i = 0; i < itemCount; i++) {
            Item *item = &items[i];
            if (!inGroup(item, group) || !matches(item) || isTakeover(item)) continue;
            item->on = on && (*tag || pass || item->standard);
            any |= item->on || !on;
        }
}

static BOOL answer(BOOL play) {
    wchar_t path[MAX_PATH * 2 + 32];
    swprintf(path, MAX_PATH * 2 + 32, L"%ls\\choices.txt", folder);
    FILE *file = _wfopen(path, L"wb");
    if (!file) return FALSE;
    fprintf(file, "answer\n");
    for (int i = 0; play && i < itemCount; i++) fprintf(file, "%ls=%d\n", items[i].key, items[i].on);
    if (play) fprintf(file, "window=%d\n", again);
    fprintf(file, play ? "done\n" : "closed\n");
    return fclose(file) == 0;
}

static void copySetup(void) {
    static wchar_t text[SETUP_SIZE];
    writeSetup(text);
    size_t bytes = (wcslen(text) + 1) * sizeof *text;
    HGLOBAL memory = GlobalAlloc(GMEM_MOVEABLE, bytes);
    BOOL copied = FALSE;
    if (memory) {
        memcpy(GlobalLock(memory), text, bytes);
        GlobalUnlock(memory);
        /* Another program can be holding the clipboard for a moment. */
        for (int attempt = 0; attempt < 10 && !(copied = OpenClipboard(window)); attempt++) Sleep(20);
        if (copied) {
            EmptyClipboard();
            copied = SetClipboardData(CF_UNICODETEXT, memory) != NULL;
            CloseClipboard();
        }
        if (!copied) GlobalFree(memory);
    }
    SetWindowTextW(banner, copied ? L"Copied. Paste it into a chat. Your friend copies the line and presses Paste setup."
                                  : L"The setup could not be copied, because another program is using the clipboard. Try again.");
}

static void pasteSetup(void) {
    static wchar_t report[12000];
    wchar_t *text = NULL;
    for (int attempt = 0; attempt < 10; attempt++, Sleep(20)) {
        if (!OpenClipboard(window)) continue;
        HANDLE memory = GetClipboardData(CF_UNICODETEXT);
        const wchar_t *held = memory ? GlobalLock(memory) : NULL;
        if (held) {
            text = _wcsdup(held);
            GlobalUnlock(memory);
        }
        CloseClipboard();
        break;
    }
    int result = readSetup(text ? text : L"", report, 12000);
    free(text);
    if (result >= 0) {
        showTag(0, chosen);
        append(report, 12000, launching ? L"\n\nPress Play to use it." : L"\n\nPress Save to use it at the next launch.", -1);
    }
    MessageBoxW(window, report, L"Paste setup", MB_OK | (result == 1 ? MB_ICONINFORMATION : MB_ICONWARNING));
}

#include "launch_options.h"

static void showOptionCount(void) {
    wchar_t text[48] = L"&Launch options...";
    if (optionsOn()) swprintf(text, 48, L"&Launch options (%d)...", optionsOn());
    SetWindowTextW(optionButton, text);
}

static void play(void) {
    static wchar_t text[8192];
    const wchar_t *reason;
    int length;
    text[0] = 0;
    for (int i = 0; i < itemCount; i++) {
        const wchar_t *at = items[i].clashes;
        for (Item *other; items[i].on && (other = nextPair(&at, &reason, &length));) {
            if (!other->on || other < &items[i]) continue;
            append(text, 8000, items[i].label, -1);
            append(text, 8000, L"  and  ", -1);
            append(text, 8000, other->label, -1);
            append(text, 8000, L"\n", -1);
            append(text, 8000, reason, length);
            append(text, 8000, L"\n\n", -1);
        }
        Item *need = missingNeed(&items[i], &reason, &length);
        if (need) {
            BOOL stock = *reason == L'*';
            append(text, 8000, items[i].label, -1);
            append(text, 8000, stock ? L" conflicts with the stock game and needs " : L" needs ", -1);
            append(text, 8000, need->label, -1);
            append(text, 8000, L"\n", -1);
            append(text, 8000, reason + stock, length - stock);
            append(text, 8000, L"\n\n", -1);
        }
    }
    if (*text) {
        append(text, 8190, L"Turn one patch of each conflict off, or turn on the one that is needed. Then press ", -1);
        append(text, 8190, launching ? L"Play again." : L"Save again.", -1);
        MessageBoxW(window, text, L"Conflicting patches", MB_OK | MB_ICONERROR);
        for (int g = 0; g < groupCount; g++)
            for (int i = 0; i < itemCount; i++)
                if (inGroup(&items[i], g) && (activeClash(&items[i], &reason, &length) || missingNeed(&items[i], &reason, &length))) {
                    showTag(0, g);
                    return;
                }
        return;
    }
    again = SendMessageW(againBox, BM_GETCHECK, 0, 0) == BST_CHECKED;
    BOOL saved = writeOptions();
    if (!answer(TRUE) || !saved)
        MessageBoxW(window, L"Your choice could not be saved. The previous one stays in use.", caption, MB_OK | MB_ICONWARNING);
    answered = TRUE;
    DestroyWindow(window);
}

static LRESULT drawRow(NMLVCUSTOMDRAW *draw, BOOL group) {
    int row = (int)draw->nmcd.dwItemSpec;
    BOOL red = FALSE;
    const wchar_t *status = L"";
    switch (draw->nmcd.dwDrawStage) {
    case CDDS_PREPAINT: return CDRF_NOTIFYITEMDRAW;
    case CDDS_ITEMPREPAINT: return CDRF_NOTIFYSUBITEMDRAW;
    case CDDS_ITEMPREPAINT | CDDS_SUBITEM:
        if (group) red = row < listedCount && groupRed(listed[row]);
        else if (row < shownCount) status = statusOf(&items[shown[row]], &red);
        draw->clrText = red ? RED : draw->iSubItem == 2 && *status ? RGB(0, 102, 0) : draw->iSubItem ? GREY : GetSysColor(COLOR_WINDOWTEXT);
        SelectObject(draw->nmcd.hdc, red ? bold : font);
        return CDRF_NEWFONT;
    }
    return CDRF_DODEFAULT;
}

static void layout(int width, int height) {
    int gap = scale(12), left = scale(250), top = scale(88), bottom = height - scale(96), note = scale(150);
    int button = scale(120), tall = scale(32);
    MoveWindow(banner, gap, scale(12), width - 2 * gap, scale(36), TRUE);
    MoveWindow(tagText, gap, scale(57), scale(44), scale(20), TRUE);
    MoveWindow(tagBox, gap + scale(46), scale(53), left - scale(46), scale(400), TRUE);
    for (int i = 0; i < 2; i++)
        MoveWindow(tagButtons[i], left + 2 * gap + i * (scale(150) + gap), scale(52), scale(150), scale(27), TRUE);
    MoveWindow(groupList, gap, top, left, bottom - top, TRUE);
    MoveWindow(itemList, left + 2 * gap, top, width - left - 3 * gap, bottom - top - note - gap, TRUE);
    MoveWindow(details, left + 2 * gap, bottom - note, width - left - 3 * gap, note, TRUE);
    MoveWindow(againBox, gap, height - scale(43), scale(250), tall, TRUE);
    for (int i = 0; i < 3; i++)
        MoveWindow(buttons[i], width - (gap + button) * (3 - i), height - scale(44), button, tall, TRUE);
    MoveWindow(optionButton, width - gap - scale(160), scale(52), scale(160), scale(27), TRUE);
    for (int i = 0; i < 2; i++)
        MoveWindow(shareButtons[i], width - (gap + button) * (2 - i), height - scale(84), button, scale(27), TRUE);
    MoveWindow(codeText, gap, height - scale(79), width - 2 * (gap + button) - 2 * gap, scale(20), TRUE);
    int bar = GetSystemMetrics(SM_CXVSCROLL) + scale(6);
    ListView_SetColumnWidth(groupList, 1, scale(64));
    ListView_SetColumnWidth(groupList, 0, left - scale(64) - bar);
    ListView_SetColumnWidth(itemList, 1, scale(130));
    ListView_SetColumnWidth(itemList, 2, scale(100));
    ListView_SetColumnWidth(itemList, 0, width - left - 3 * gap - scale(230) - bar);
}

static HWND child(const wchar_t *type, const wchar_t *text, DWORD style, DWORD extended, int id) {
    HWND made = CreateWindowExW(extended, type, text, WS_CHILD | WS_VISIBLE | style, 0, 0, 10, 10, window,
                                (HMENU)(INT_PTR)id, GetModuleHandleW(NULL), NULL);
    SendMessageW(made, WM_SETFONT, (WPARAM)font, TRUE);
    return made;
}

static HWND list(const wchar_t *name, int id) {
    LVCOLUMNW column = {0};
    HWND made = child(WC_LISTVIEWW, name, WS_TABSTOP | LVS_REPORT | LVS_SINGLESEL | LVS_SHOWSELALWAYS | LVS_NOCOLUMNHEADER,
                      WS_EX_CLIENTEDGE, id);
    ListView_SetExtendedListViewStyle(made, LVS_EX_CHECKBOXES | LVS_EX_FULLROWSELECT | LVS_EX_DOUBLEBUFFER);
    column.mask = LVCF_WIDTH;
    column.cx = 100;
    ListView_InsertColumn(made, 0, &column);
    ListView_InsertColumn(made, 1, &column);
    if (id == ID_ITEMS) ListView_InsertColumn(made, 2, &column);
    return made;
}

static void create(void) {
    NONCLIENTMETRICSW metrics = {0};
    metrics.cbSize = sizeof metrics;
    SystemParametersInfoW(SPI_GETNONCLIENTMETRICS, sizeof metrics, &metrics, 0);
    font = CreateFontIndirectW(&metrics.lfMessageFont);
    metrics.lfMessageFont.lfWeight = FW_BOLD;
    bold = CreateFontIndirectW(&metrics.lfMessageFont);
    banner = child(L"STATIC", L"", SS_NOPREFIX, 0, ID_BANNER);
    tagText = child(L"STATIC", L"S&how:", 0, 0, 0);
    tagBox = child(L"COMBOBOX", L"", WS_TABSTOP | WS_VSCROLL | CBS_DROPDOWNLIST, 0, ID_TAGS);
    tagButtons[0] = child(L"BUTTON", L"Turn all of these on", WS_TABSTOP, 0, ID_TAG_ON);
    tagButtons[1] = child(L"BUTTON", L"Turn all of these off", WS_TABSTOP, 0, ID_TAG_OFF);
    optionButton = child(L"BUTTON", L"", WS_TABSTOP, 0, ID_LAUNCH);
    showOptionCount();
    groupList = list(L"Characters", ID_GROUPS);
    itemList = list(L"Patches", ID_ITEMS);
    details = child(L"EDIT", L"", WS_TABSTOP | WS_VSCROLL | ES_MULTILINE | ES_READONLY, WS_EX_CLIENTEDGE, ID_DETAILS);
    codeText = child(L"STATIC", L"", SS_NOPREFIX, 0, 0);
    shareButtons[0] = child(L"BUTTON", L"&Copy setup", WS_TABSTOP, 0, ID_COPY);
    shareButtons[1] = child(L"BUTTON", L"Paste s&etup", WS_TABSTOP, 0, ID_PASTE);
    againBox = child(L"BUTTON", L"&Show this window at every launch", WS_TABSTOP | BS_AUTOCHECKBOX, 0, ID_AGAIN);
    buttons[0] = child(L"BUTTON", L"Turn all &off", WS_TABSTOP, 0, ID_ALL_OFF);
    buttons[1] = child(L"BUTTON", L"&Defaults", WS_TABSTOP, 0, ID_DEFAULTS);
    buttons[2] = child(L"BUTTON", launching ? L"&Play" : L"&Save", WS_TABSTOP | BS_DEFPUSHBUTTON, 0, IDOK);
    SendMessageW(againBox, BM_SETCHECK, again ? BST_CHECKED : BST_UNCHECKED, 0);
    SendMessageW(tagBox, CB_ADDSTRING, 0, (LPARAM)L"All patches");
    for (int t = 0; t < tagCount; t++) {
        wchar_t text[64];
        int count = 0;
        for (int i = 0; i < itemCount; i++) count += hasTag(&items[i], tags[t]);
        swprintf(text, 64, L"%ls (%d)", tags[t], count);
        SendMessageW(tagBox, CB_ADDSTRING, 0, (LPARAM)text);
    }
    /* Start on the first group that needs attention. */
    int first = ALL;
    for (int g = groupCount - 1; g >= 0; g--)
        if (groupRed(g)) first = g;
    showTag(0, first);
}

static LRESULT CALLBACK handle(HWND self, UINT type, WPARAM w, LPARAM l) {
    switch (type) {
    case WM_CREATE: window = self; create(); return 0;
    case WM_SIZE: layout(LOWORD(l), HIWORD(l)); return 0;
    case WM_GETMINMAXINFO:
        ((MINMAXINFO *)l)->ptMinTrackSize.x = scale(800);
        ((MINMAXINFO *)l)->ptMinTrackSize.y = scale(500);
        return 0;
    case WM_CTLCOLORSTATIC:
        if ((HWND)l == banner) {
            BOOL red = conflictCount() > 0 || *message;
            for (int g = 0; g < groupCount && !red; g++) red = groupRed(g);
            SetTextColor((HDC)w, red ? RED : GetSysColor(COLOR_WINDOWTEXT));
        } else if ((HWND)l == details) {
            SetBkColor((HDC)w, GetSysColor(COLOR_WINDOW));
            return (LRESULT)GetSysColorBrush(COLOR_WINDOW);
        }
        if ((HWND)l != details) SetBkColor((HDC)w, GetSysColor(COLOR_BTNFACE));
        return (LRESULT)GetSysColorBrush(COLOR_BTNFACE);
    case WM_NOTIFY: {
        NMHDR *note = (NMHDR *)l;
        if (note->idFrom != ID_GROUPS && note->idFrom != ID_ITEMS) break;
        if (note->code == NM_CUSTOMDRAW) return drawRow((NMLVCUSTOMDRAW *)l, note->idFrom == ID_GROUPS);
        if (note->code == LVN_ITEMCHANGED && !filling) {
            NMLISTVIEW *change = (NMLISTVIEW *)l;
            BOOL box = (change->uNewState & LVIS_STATEIMAGEMASK) != (change->uOldState & LVIS_STATEIMAGEMASK)
                       && change->uOldState & LVIS_STATEIMAGEMASK;
            BOOL on = (change->uNewState & LVIS_STATEIMAGEMASK) == INDEXTOSTATEIMAGEMASK(2);
            BOOL selected = change->uNewState & LVIS_SELECTED && !(change->uOldState & LVIS_SELECTED);
            if (note->idFrom == ID_GROUPS) {
                if (change->iItem >= listedCount) return 0;
                if (box) {
                    toggleGroup(listed[change->iItem], on);
                    ListView_SetItemState(groupList, change->iItem, LVIS_SELECTED | LVIS_FOCUSED, LVIS_SELECTED | LVIS_FOCUSED);
                    refresh();
                } else if (selected) showGroup(listed[change->iItem]);
            } else if (box && change->iItem < shownCount) {
                items[shown[change->iItem]].on = on;
                filling = TRUE;
                ListView_SetItemState(itemList, change->iItem, LVIS_SELECTED | LVIS_FOCUSED, LVIS_SELECTED | LVIS_FOCUSED);
                filling = FALSE;
                refresh();
            } else if (selected) showDetails();
        }
        return 0;
    }
    case WM_COMMAND:
        switch (LOWORD(w)) {
        case IDOK: play(); return 0;
        case IDCANCEL: DestroyWindow(self); return 0;
        case ID_TAGS:
            /* Keys in the open list can move the selection once more as it closes. */
            if (HIWORD(w) == CBN_SELCHANGE || HIWORD(w) == CBN_CLOSEUP) showTag((int)SendMessageW(tagBox, CB_GETCURSEL, 0, 0), chosen);
            return 0;
        case ID_TAG_ON:
        case ID_TAG_OFF:
            toggleGroup(ALL, LOWORD(w) == ID_TAG_ON);
            refresh();
            return 0;
        case ID_LAUNCH:
            editOptions(self);
            showOptionCount();
            return 0;
        case ID_COPY: copySetup(); return 0;
        case ID_PASTE: pasteSetup(); return 0;
        case ID_ALL_OFF:
            for (int i = 0; i < itemCount; i++) items[i].on = FALSE;
            refresh();
            return 0;
        case ID_DEFAULTS:
            for (int i = 0; i < itemCount; i++) items[i].on = items[i].standard;
            refresh();
            return 0;
        }
        break;
    case WM_DESTROY:
        if (!answered && launching) answer(FALSE);
        /* The game opens its own window next. Without this, Windows may leave it behind the others
           and without the keyboard, because the last input went to this program. */
        AllowSetForegroundWindow(ASFW_ANY);
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProcW(self, type, w, l);
}

static wchar_t *readText(void) {
    wchar_t path[MAX_PATH * 2 + 32];
    swprintf(path, MAX_PATH * 2 + 32, L"%ls\\window.txt", folder);
    FILE *file = _wfopen(path, L"rb");
    if (!file) return NULL;
    fseek(file, 0, SEEK_END);
    long size = ftell(file);
    rewind(file);
    char *bytes = malloc(size + 1);
    size = (long)fread(bytes, 1, size, file);
    fclose(file);
    int length = MultiByteToWideChar(CP_UTF8, 0, bytes, size, NULL, 0);
    wchar_t *text = calloc(length + 1, sizeof *text);
    MultiByteToWideChar(CP_UTF8, 0, bytes, size, text, length);
    free(bytes);
    return text;
}

static BOOL readRows(wchar_t *text) {
    for (wchar_t *line = text, *next; *line; line = next) {
        wchar_t *cells[14];
        int count = 0;
        next = line + wcscspn(line, L"\n");
        if (*next) *next++ = 0;
        for (wchar_t *at = line; count < 14; count++) {
            cells[count] = at;
            at += wcscspn(at, L"\t");
            if (!*at) { count++; break; }
            *at++ = 0;
        }
        if (!wcscmp(cells[0], L"title") && count > 1) caption = cells[1];
        else if (!wcscmp(cells[0], L"message") && count > 1) message = cells[1];
        else if (!wcscmp(cells[0], L"scripts") && count > 1) baseMark = cells[1];
        else if (!wcscmp(cells[0], L"window") && count > 1) again = *cells[1] == L'1';
        else if (!wcscmp(cells[0], L"group") && count > 3 && groupCount < MAX_GROUPS)
            groups[groupCount++] = (Group){cells[1], cells[2], cells[3]};
        else if (!wcscmp(cells[0], L"item") && count > 10 && itemCount < MAX_ITEMS)
            items[itemCount++] = (Item){cells[1], cells[2], cells[5], cells[6], cells[7], cells[8], cells[9],
                                        count > 11 ? cells[11] : L"", count > 12 ? cells[12] : L"",
                                        *cells[3] == L'1', *cells[4] == L'1', *cells[10] != 0, count > 13 && *cells[13] == L'1'};
    }
    /* Every tag once, Default and Optional first because every patch starts with one of them. */
    for (int first = 1; first >= 0; first--)
        for (int i = 0; i < itemCount; i++)
            for (const wchar_t *at = items[i].tags; *at;) {
                wchar_t name[32] = L"";
                size_t size = wcscspn(at, L"|");
                BOOL known = FALSE;
                append(name, 32, at, (int)size);
                for (int t = 0; t < tagCount; t++) known |= !wcscmp(tags[t], name);
                if (!known && tagCount < MAX_TAGS && (at == items[i].tags) == first) lstrcpyW(tags[tagCount++], name);
                at += size + (at[size] == L'|');
            }
    return groupCount && itemCount;
}

int WINAPI wWinMain(HINSTANCE instance, HINSTANCE previous, PWSTR line, int show) {
    int count;
    wchar_t **arguments = CommandLineToArgvW(GetCommandLineW(), &count);
    (void)previous, (void)line, (void)show;
    launching = arguments && count > 1;
    if (launching) lstrcpynW(folder, arguments[1], MAX_PATH * 2);
    else {
        GetModuleFileNameW(NULL, folder, MAX_PATH * 2);
        wchar_t *slash = wcsrchr(folder, L'\\');
        if (slash) *slash = 0;
    }
    wchar_t *text = *folder ? readText() : NULL;
    if (!text || !readRows(text)) {
        MessageBoxW(NULL, L"Start the game once first. This window then opens by itself.", L"Patches", MB_OK | MB_ICONINFORMATION);
        return 1;
    }
    readOptions();
    INITCOMMONCONTROLSEX controls = {sizeof controls, ICC_LISTVIEW_CLASSES | ICC_STANDARD_CLASSES};
    InitCommonControlsEx(&controls);
    HDC screen = GetDC(NULL);
    dpi = GetDeviceCaps(screen, LOGPIXELSX);
    ReleaseDC(NULL, screen);
    WNDCLASSW type = {0};
    type.lpfnWndProc = handle;
    type.hInstance = instance;
    type.hCursor = LoadCursorW(NULL, (LPCWSTR)IDC_ARROW);
    type.hIcon = LoadIconW(NULL, (LPCWSTR)IDI_APPLICATION);
    type.hbrBackground = GetSysColorBrush(COLOR_BTNFACE);
    type.lpszClassName = L"SkugPatchWindow";
    RegisterClassW(&type);
    RECT area;
    SystemParametersInfoW(SPI_GETWORKAREA, 0, &area, 0);
    int width = min(scale(980), area.right - area.left), height = min(scale(680), area.bottom - area.top);
    HWND made = CreateWindowExW(WS_EX_CONTROLPARENT | WS_EX_APPWINDOW, type.lpszClassName, caption, WS_OVERLAPPEDWINDOW | WS_CLIPCHILDREN,
                                area.left + (area.right - area.left - width) / 2, area.top + (area.bottom - area.top - height) / 2,
                                width, height, NULL, NULL, instance, NULL);
    if (!made) return 1;
    ShowWindow(made, SW_SHOWNORMAL);
    /* Steam's own windows can be in front at this moment. */
    SetWindowPos(made, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE);
    SetWindowPos(made, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE);
    SetForegroundWindow(made);
    SetFocus(groupList);
    MSG next;
    while (GetMessageW(&next, NULL, 0, 0) > 0)
        if (!IsDialogMessageW(made, &next)) {
            TranslateMessage(&next);
            DispatchMessageW(&next);
        }
    return 0;
}
