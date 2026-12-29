/* The patch maker's window: pick a fighter, a move and a hit, change numbers, save a patch file.

   Usage: PatchMaker.exe [GAME FOLDER]. Without a folder it uses the game it is installed in, two
   folders above mods\SkugMoves. It reads data01 and the patches folder, and only ever writes the
   .patch file it saves. foit.h reads the fighters and patch.h makes the patches and finds conflicts.

   ``edits`` is the whole state of the patch: the keys of the changed values with old and new
   numbers. The boxes on the page are filled from it, and it is what a saved patch keeps. */
#define WINVER 0x0601
#define _WIN32_WINNT 0x0601
#include <windows.h>
#include <windowsx.h>
#include <commctrl.h>
#include <commdlg.h>
#include <shellapi.h>
#include <shlobj.h>
#include <wchar.h>
#include "art.h"

enum {
    ID_FIGHTER = 100, ID_START, ID_OPEN, ID_NEW, ID_FIND, ID_SHOW, ID_MOVES, ID_TABS, ID_HITS, ID_ALL_HITS, ID_VALUES, ID_ONLY,
    ID_VALUE, ID_EDITS, ID_REMOVE, ID_CONFLICTS, ID_NAME, ID_ON, ID_SAVE, ID_REVEAL, ID_UNDO, ID_STATE, ID_DRAG_ONE, ID_DRAG_ALL,
    ID_BOX, ID_POSE, ID_BACK, ID_AHEAD, ID_FIT, ID_BAR, ID_PICTURE, ID_TAGS, ID_PICK, ID_LAYER = 140, ID_SIDE = 150, ID_SLOT = 200, ID_CHOICE = 300, TIMER = 1,
    ID_TAG = 1000 /* and up: the tags in the menu */
};
enum { GRID = 14, TIMING = GRID, EDGE = GRID + 3, SLOTS = GRID + 7, MAX_EDITS = 1000, MAX_HITS = 200, MAX_MOVES = 4000 };
#define RED RGB(196, 20, 20)
#define GREY RGB(110, 110, 110)
#define GREEN RGB(0, 102, 0)

static const struct { const char *key; const wchar_t *name; } FIGHTERS[] = {
    {"annie", L"Annie"}, {"beowulf", L"Beowulf"}, {"bigband", L"Big Band"}, {"blackdahlia", L"Black Dahlia"},
    {"cerebella", L"Cerebella"}, {"double", L"Double"}, {"eliza", L"Eliza"}, {"filia", L"Filia"}, {"fukua", L"Fukua"},
    {"marie", L"Marie"}, {"msfortune", L"Ms. Fortune"}, {"painwheel", L"Painwheel"}, {"parasoul", L"Parasoul"},
    {"peacock", L"Peacock"}, {"robofortune", L"Robo-Fortune"}, {"squigly", L"Squigly"}, {"umbrella", L"Umbrella"},
    {"valentine", L"Valentine"}};
enum { FIGHTER_COUNT = sizeof FIGHTERS / sizeof *FIGHTERS };

typedef struct { int value; const char *name; } Choice;
static const Choice HEIGHTS[] = {{3, "Mid"}, {1, "Overhead"}, {2, "Low"}, {4, "Throw"}, {16, "Always hits"}, {0, NULL}};
static const Choice REACTIONS[] = {
    {4, "High hit"}, {5, "Mid hit"}, {6, "Low hit"}, {1, "Trip"}, {2, "Sprawl"}, {3, "Knockdown"}, {7, "Floor bounce"},
    {8, "Wall bounce"}, {9, "Sliding"}, {10, "Crumple"}, {11, "Stagger"}, {14, "Sprawl, techable"}, {15, "Knockdown, techable"},
    {16, "Knockback"}, {17, "Wall splat"}, {18, "Launcher"}, {19, "Floor bounce, techable"}, {20, "Floor bounce, half"},
    {21, "Floor bounce, quarter"}, {22, "Ceiling bounce"}, {24, "Sliding, no OTG"}, {0, NULL}};

typedef struct { const char *key, *name; const Choice *choice; } Field;
static const Field HIT_GRID[GRID] = {
    {":damage", "Damage", NULL}, {":chip", "Chip damage", NULL}, {":meter", "Meter gain (100 = 1 bar)", NULL}, {":height", "Must be blocked", HEIGHTS},
    {":hitstop", "Hitstop", NULL}, {":hitstun.gnd", "Hitstun, standing", NULL}, {":hitstun.air", "Hitstun, in the air", NULL},
    {":blockstun", "Blockstun", NULL}, {":reaction.gnd", "Reaction, standing", REACTIONS}, {":reaction.air", "Reaction, in the air", REACTIONS},
    {":launch.gnd", "Launch speed, standing", NULL}, {":launch.air", "Launch speed, in the air", NULL},
    {":push.gnd", "Knockback, standing", NULL}, {":push.air", "Knockback, in the air", NULL}};
static const Field FIGHTER_GRID[] = {{"vars/64", "Health", NULL}, {"vars/124", "Air jumps", NULL}, {"vars/125", "Air dashes", NULL}, {NULL, NULL, NULL}};
static const Field OTHERS[] = {
    {":startup", "Startup", NULL}, {":active", "Active", NULL}, {":recovery", "Recovery", NULL}, {":box.front", "Hitbox front", NULL},
    {":box.back", "Hitbox back", NULL}, {":box.up", "Hitbox top", NULL}, {":box.down", "Hitbox bottom", NULL}};

typedef struct { HWND label, edit, choice, was; char key[260]; const Choice *list; double stock; BOOL usable, wrong; } Slot;
typedef struct { Table *table; State *state; char *name; const char *kind; } Move; /* without a state: the fighter itself */
typedef struct { char path[240]; char *name; } HitRow;

static char gameFolder[1024], patchFolder[1024], fighter[32], opened[128]; /* opened: the name of the patch being changed */
static wchar_t openedLabel[200], saved[1024];
static Library library;
static View *before, *after, *plain; /* the start, the same with the edits, and the original fighter */
static char startName[128];
static Wanted edits[MAX_EDITS];
static int editCount;
static Result result;
static Move moves[MAX_MOVES];
static int moveCount, shownMoves[MAX_MOVES], shownCount, move = -1, hitCount, hit = -1;
static HitRow hits[MAX_HITS];
static Arena moveArena, valueArena;
static Values values;
static int *shownValues, valueCount, value = -1;
static Slot slots[SLOTS];
static BOOL filling, dirty, allHits;
static int page;
static HWND window, fighterText, fighterBox, startText, startBox, openButton, newButton, findBox, showBox, moveList, heading, bar, tabs,
    hitList, allHitsBox, picture, valueList, onlyBox, valueText, valueBox, valueWas, editText, editList, removeButton, conflictText, conflicts,
    undoButton, canvas, stateBox, layerText, layerBox[5], dragText, dragOne, dragAll, boxText, boxList, sideText[4], sideBox[4], poseText,
    poseBar, backButton, aheadButton, fitButton, hint, nameText, nameBox, tagText, tagBox, tagButton, onBox, saveButton, revealButton, note;
static HFONT font, bold;
static int dpi = 96;

static int scale(int size) { return MulDiv(size, dpi, 96); }

/* --- text --- */

static wchar_t *wide(const char *text) {
    static wchar_t out[8][4096];
    static int turn;
    wchar_t *to = out[turn++ & 7];
    if (!MultiByteToWideChar(CP_UTF8, 0, text, -1, to, 4096)) to[4095] = 0;
    return to;
}
static void narrow(char *to, int size, const wchar_t *text) {
    if (!WideCharToMultiByte(CP_UTF8, 0, text, -1, to, size, NULL, NULL)) *to = 0;
}
static void setText(HWND box, const char *text) { SetWindowTextW(box, wide(text)); }

static const char *shown(double number) {
    static char out[4][40];
    static int turn;
    char *to = out[turn++ & 3];
    if (isnan(number)) snprintf(to, 40, "not set");
    else if (number == floor(number) && fabs(number) < 1e9) snprintf(to, 40, "%.0f", number);
    else snprintf(to, 40, "%.6g", number);
    return to;
}
static const char *choiceName(const Choice *list, double number) {
    for (; list && list->name; list++)
        if (list->value == number) return list->name;
    return shown(number);
}

/* The notation players use. The files call Filia's s.HP s.Fierce, and most light attacks W for weak. */
static char *pretty(Arena *arena, const char *name) {
    static const char *const names[][2] = {{"Jab", "LP"}, {"Short", "LK"}, {"Strong", "MP"}, {"Fwd", "MK"}, {"Fierce", "HP"}, {"RH", "HK"},
                                           {"WP", "LP"}, {"WK", "LK"}};
    char *out = print(arena, "%s", name);
    if (strchr("scj", name[0]) && name[1] == '.') {
        const char *plus = strchr(name, '+'), *at = plus ? plus + 1 : name + 2;
        size_t size = strcspn(at, "_");
        for (size_t i = 0; i < sizeof names / sizeof *names; i++)
            if (strlen(names[i][0]) == size && !strncmp(at, names[i][0], size))
                out = print(arena, "%.*s%s%s", (int)(at - name), name, names[i][1], at + size);
    }
    for (char *at = out; *at; at++) if (*at == '_') *at = ' ';
    return out;
}
static char *stateName(Arena *arena, const Table *t, const State *s) {
    if (!*t->prefix) return pretty(arena, s->name);
    return *t->name ? print(arena, "%s: %s", pretty(arena, t->name), pretty(arena, s->name)) : print(arena, "Object %d: %s", atoi(t->prefix + 1), pretty(arena, s->name));
}

/* What a key means, in words: "s.HP, hit 2: damage". */
/* As on the page; the files say left and right. */
static const char *const SIDE_WORDS[] = {"top", "bottom", "back", "front"};

static char *describe(Arena *arena, const View *v, const char *key) {
    if (!strncmp(key, "vars/", 5)) {
        for (const Field *f = FIGHTER_GRID; f->key; f++) if (!strcmp(f->key, key)) return print(arena, "%s", f->name);
        int index = atoi(key + 5);
        return print(arena, "Start value %s", index >= 0 && index < 177 ? VARIABLES[index] : "?");
    }
    Spot spot;
    if (!v || !findSpot(v, key, &spot)) return print(arena, "%s", key);
    char *name = stateName(arena, spot.table, spot.state);
    const char *field = strrchr(key, ':');
    if (isBoxSide(key)) {
        static const char *const group[] = {"hitbox", "hurtbox", "push box"};
        BoxSide b;
        if (!findBoxSide(v, key, &spot, &b)) return print(arena, "%s: %s", name, field + 1);
        return print(arena, "%s, frame %d: %s %d, %s", name, spot.frame, group[b.group], b.box + 1, SIDE_WORDS[b.side]);
    }
    if (!field) {
        Values all = stateValues(arena, spot.table, spot.state);
        for (int i = 0; i < all.count; i++)
            if (!strcmp(all.value[i].path, key)) {
                char number[40];
                snprintf(number, sizeof number, "%c", key[strlen(key) - 1]);
                return print(arena, "%s, %s: %s", name, all.value[i].where, all.value[i].text);
            }
        return print(arena, "%s: %s", name, key);
    }
    if (spot.hit) {
        int count = 0, mine = 0;
        for (int i = 0; i < spot.state->frameCount; i++)
            for (int p = 0; p < spot.state->frame[i].partCount; p++)
                if (spot.state->frame[i].part[p].hit) { count++; if (spot.state->frame[i].part[p].hit == spot.hit) mine = count; }
        if (count > 1 && mine) name = print(arena, "%s, hit %d", name, mine);
    }
    const char *what = field + 1;
    for (int i = 0; i < GRID; i++) if (!strcmp(HIT_GRID[i].key, field)) what = i == 2 ? "Meter gain" : HIT_GRID[i].name;
    for (int i = 0; i < 7; i++) if (!strcmp(OTHERS[i].key, field)) what = OTHERS[i].name;
    char *out = print(arena, "%s: %s", name, what);
    char *first = out + strlen(name) + 2;
    if (*first >= 'A' && *first <= 'Z') *first += 32;
    return out;
}

static const Choice *choicesOf(const char *key) {
    const char *field = strrchr(key, ':');
    for (int i = 0; field && i < GRID; i++) if (!strcmp(HIT_GRID[i].key, field)) return HIT_GRID[i].choice;
    return NULL;
}
/* --- the edits --- */

static Wanted *findEdit(const char *key) {
    for (int i = 0; i < editCount; i++) if (!strcmp(edits[i].key, key)) return &edits[i];
    return NULL;
}
static void dropEdit(int index) {
    free(edits[index].key), free(edits[index].what);
    memmove(edits + index, edits + index + 1, (--editCount - index) * sizeof *edits);
    dirty = TRUE;
}
static void clearEdits(void) { while (editCount) dropEdit(editCount - 1); dirty = FALSE; }

static void later(void) { SetTimer(window, TIMER, 300, NULL); }

/* What Undo goes back to: the edits before each change. Typing one number is one change. */
typedef struct { Wanted *list; int count; } Snapshot;
static Snapshot undos[100], typing; /* typing: the edits when the box with the cursor was entered */
static int undoCount;
static char undoKey[300];

static void forgetSnapshot(Snapshot *s) {
    for (int i = 0; i < s->count; i++) free(s->list[i].key), free(s->list[i].what);
    free(s->list);
    *s = (Snapshot){NULL, 0};
}
static Snapshot copyEdits(const Wanted *from, int count) {
    Snapshot s = {calloc(count + 1, sizeof(Wanted)), count};
    for (int i = 0; i < count; i++) s.list[i] = (Wanted){_strdup(from[i].key), _strdup(from[i].what), from[i].old, from[i].value};
    return s;
}
static void restoreEdits(const Snapshot *s) {
    while (editCount) dropEdit(editCount - 1);
    Snapshot own = copyEdits(s->list, s->count);
    memcpy(edits, own.list, own.count * sizeof *edits);
    editCount = own.count;
    free(own.list);
}
static void remember(const char *key) {
    if (key && !strcmp(key, undoKey)) return;
    snprintf(undoKey, sizeof undoKey, "%s", key ? key : "");
    if (undoCount == 100) forgetSnapshot(&undos[0]), memmove(undos, undos + 1, --undoCount * sizeof *undos);
    undos[undoCount++] = copyEdits(edits, editCount);
    EnableWindow(undoButton, TRUE);
}
static void forgetUndo(void) {
    while (undoCount) forgetSnapshot(&undos[--undoCount]);
    *undoKey = 0;
    EnableWindow(undoButton, FALSE);
}

static BOOL sameEdits(const Snapshot *s) {
    if (s->count != editCount) return FALSE;
    for (int i = 0; i < editCount; i++) if (strcmp(s->list[i].key, edits[i].key) || s->list[i].value != edits[i].value) return FALSE;
    return TRUE;
}

/* Notes a new number, or forgets the edit if it is the old one again. */
static void setEdit(const char *key, double number) {
    double old;
    if (!before || !readKey(before, key, &old)) return;
    Wanted *w = findEdit(key);
    if (sameNumber(old, number)) {
        if (w) dropEdit((int)(w - edits));
        return;
    }
    if (!w) {
        if (editCount == MAX_EDITS) return;
        Arena own = {0};
        w = &edits[editCount++];
        *w = (Wanted){_strdup(key), _strdup(describe(&own, before, key)), old, 0};
        release(&own);
    }
    w->value = number;
    dirty = TRUE;
}
static double present(const char *key) {
    double number = NAN;
    Wanted *w = findEdit(key);
    if (w) return w->value;
    if (before) readKey(before, key, &number);
    return number;
}

/* --- filling the window --- */

static void addColumn(HWND list, int index, const wchar_t *name) {
    LVCOLUMNW column = {0};
    column.mask = LVCF_WIDTH | LVCF_TEXT;
    column.cx = 80;
    column.pszText = (wchar_t *)name;
    ListView_InsertColumn(list, index, &column);
}
static void addRow(HWND list, int row, const char *text) {
    LVITEMW item = {0};
    item.mask = LVIF_TEXT;
    item.iItem = row;
    item.pszText = wide(text);
    ListView_InsertItem(list, &item);
}
static void selectRow(HWND list, int row) {
    ListView_SetItemState(list, row, LVIS_SELECTED | LVIS_FOCUSED, LVIS_SELECTED | LVIS_FOCUSED);
    ListView_EnsureVisible(list, row, FALSE);
}

static void fillSlot(int index, const char *key, const Field *field) {
    Slot *s = &slots[index];
    BOOL used = key != NULL;
    double number = NAN;
    s->usable = used && before && readKey(before, key, &number);
    s->stock = number;
    s->wrong = FALSE;
    s->list = field ? field->choice : NULL;
    snprintf(s->key, sizeof s->key, "%s", used ? key : "");
    if (field) setText(s->label, field->name);
    BOOL here = used && (index >= TIMING && index < EDGE ? TRUE : page == 0);
    ShowWindow(s->label, here ? SW_SHOW : SW_HIDE);
    ShowWindow(s->edit, here && !s->list ? SW_SHOW : SW_HIDE);
    ShowWindow(s->was, here && !s->list ? SW_SHOW : SW_HIDE);
    if (s->choice) ShowWindow(s->choice, here && s->list ? SW_SHOW : SW_HIDE);
    EnableWindow(s->label, s->usable);
    EnableWindow(s->edit, s->usable);
    if (s->choice) EnableWindow(s->choice, s->usable);
    if (!used) return;
    Wanted *w = findEdit(key);
    double now = w ? w->value : number;
    BOOL changed = w != NULL;
    if (index >= EDGE) changed = s->usable && after && readKey(after, key, &now) && now != number; /* comes from the edits of its boxes */
    filling = TRUE;
    if (s->list) {
        SendMessageW(s->choice, CB_RESETCONTENT, 0, 0);
        int chosen = -1, count = 0;
        for (const Choice *c = s->list; c->name; c++, count++) {
            SendMessageW(s->choice, CB_ADDSTRING, 0, (LPARAM)wide(c->name));
            SendMessageW(s->choice, CB_SETITEMDATA, count, c->value);
            if (s->usable && c->value == now) chosen = count;
        }
        if (chosen < 0 && s->usable) { /* a number the list has no name for, or none */
            SendMessageW(s->choice, CB_INSERTSTRING, 0, (LPARAM)wide(isnan(now) ? "Game's default" : shown(now)));
            SendMessageW(s->choice, CB_SETITEMDATA, 0, isnan(now) ? -1 : (LPARAM)now);
            chosen = 0;
        }
        SendMessageW(s->choice, CB_SETCURSEL, chosen, 0);
        SendMessageW(s->choice, CB_SETDROPPEDWIDTH, scale(170), 0);
    } else {
        setText(s->edit, s->usable && !isnan(now) ? shown(now) : "");
        setText(s->was, changed ? print(&moveArena, "was %s", isnan(s->stock) ? "none" : shown(s->stock)) : "");
    }
    filling = FALSE;
}

static void showSlots(void) {
    char key[300];
    const Move *m = move >= 0 ? &moves[move] : NULL;
    BOOL own = m && !m->state;
    const char *path = m && m->state && hit >= 0 ? hits[hit].path : NULL;
    int count = 0;
    while (own && FIGHTER_GRID[count].key) count++;
    for (int i = 0; i < GRID; i++) {
        if (own && i < count) fillSlot(i, FIGHTER_GRID[i].key, &FIGHTER_GRID[i]);
        else if (path) snprintf(key, sizeof key, "%s%s", path, HIT_GRID[i].key), fillSlot(i, key, &HIT_GRID[i]);
        else fillSlot(i, NULL, NULL);
    }
    for (int i = 0; i < 7; i++) {
        const char *base = i < 3 ? NULL : path;
        if (i < 3 && m && m->state) {
            snprintf(key, sizeof key, "%s%s%s", m->table->prefix, m->state->name, OTHERS[i].key);
            fillSlot(TIMING + i, key, &OTHERS[i]);
            /* A phase whose poses cannot be made longer or shorter. */
            Phases p = phasesOf(before, m->state);
            if (p.ticks[i] == 0) slots[TIMING + i].usable = FALSE, EnableWindow(slots[TIMING + i].edit, FALSE);
        } else if (base) snprintf(key, sizeof key, "%s%s", base, OTHERS[i].key), fillSlot(TIMING + i, key, &OTHERS[i]);
        else fillSlot(TIMING + i, NULL, NULL);
    }
}

static void showValue(int row);

static void showValues(void) {
    static const wchar_t *const none = L"";
    char keep[260] = "";
    if (value >= 0 && value < valueCount) snprintf(keep, sizeof keep, "%s", values.value[shownValues[value]].path);
    release(&valueArena);
    memset(&values, 0, sizeof values);
    valueCount = 0;
    value = -1;
    const Move *m = move >= 0 ? &moves[move] : NULL;
    Spot spot, old;
    if (before && m) {
        Values first = {0};
        if (!m->state) values = startValues(&valueArena, before->foit.root), first = startValues(&valueArena, plain->foit.root);
        else {
            BOOL found = hit >= 0 && findSpot(before, hits[hit].path, &spot);
            if (!found) spot.table = m->table, spot.state = m->state;
            values = stateValues(&valueArena, spot.table, spot.state);
            char *path = print(&valueArena, "%s%s", spot.table->prefix, spot.state->name);
            if (*startName && findSpot(plain, path, &old)) first = stateValues(&valueArena, old.table, old.state);
        }
        BOOL only = *startName && SendMessageW(onlyBox, BM_GETCHECK, 0, 0) == BST_CHECKED;
        shownValues = take(&valueArena, (values.count + 1) * sizeof(int));
        for (int i = 0, k = 0; i < values.count; i++) {
            BOOL same = FALSE;
            for (int turn = 0; only && turn < first.count; turn++) { /* both lists have the same order, so look onwards first */
                const Value *o = &first.value[(k + turn) % first.count];
                if (strcmp(o->path, values.value[i].path)) continue;
                same = sameNumber(valueAt(plain->data, o->at, o->form), valueAt(before->data, values.value[i].at, values.value[i].form));
                k = (k + turn) % first.count;
                break;
            }
            if (!same) shownValues[valueCount++] = i;
        }
    }
    ListView_SetItemCountEx(valueList, valueCount, 0);
    int row = 0;
    for (int i = 0; i < valueCount; i++) if (!strcmp(values.value[shownValues[i]].path, keep)) row = i;
    filling = TRUE;
    SetWindowTextW(valueBox, none);
    SetWindowTextW(valueWas, none);
    filling = FALSE;
    EnableWindow(valueBox, valueCount > 0);
    if (valueCount) selectRow(valueList, row), showValue(row);
    InvalidateRect(valueList, NULL, TRUE);
}

static void showValue(int row) {
    value = row >= 0 && row < valueCount ? row : -1;
    filling = TRUE;
    if (value >= 0) {
        const Value *v = &values.value[shownValues[value]];
        double old = valueAt(before->data, v->at, v->form);
        Wanted *w = findEdit(v->path);
        setText(valueBox, shown(w ? w->value : old));
        setText(valueWas, w ? print(&valueArena, "was %s", shown(old)) : "");
    }
    filling = FALSE;
}

static const char *kindOf(const State *s) {
    return hasTag(s, "Super") ? "Super" : hasTag(s, "THROW") ? "Throw" : hasTag(s, "Special") ? "Special" : hasTag(s, "Normal") ? "Normal" : "";
}

static void addHits(const Table *t, const State *s, BOOL own) {
    int number = 0;
    for (int i = 0; i <= s->frameCount; i++) {
        BOOL tick = i == s->frameCount;
        const Part *list = tick ? s->tick : s->frame[i].part;
        int count = tick ? s->tickCount : s->frame[i].partCount;
        for (int p = 0; p < count && hitCount < MAX_HITS; p++) {
            if (!list[p].hit) continue;
            HitRow *row = &hits[hitCount++];
            if (tick) snprintf(row->path, sizeof row->path, "%s%s/tick/p%d/hit", t->prefix, s->name, p);
            else snprintf(row->path, sizeof row->path, "%s%s/f%d/p%d/hit", t->prefix, s->name, i, p);
            char *name = print(&moveArena, tick ? "Hit %d (tested every tick)" : "Hit %d", ++number);
            row->name = own ? name : print(&moveArena, "%s, %s", stateName(&moveArena, t, s), name);
        }
    }
}

/* The present numbers of the hits. A script can work a value out, and then there is no one number. */
static void fillHits(void) {
    static const char *const keys[] = {":damage", ":hitstun.gnd", ":reaction.gnd"};
    for (int i = 0; i < hitCount; i++)
        for (int k = 0; k < 3; k++) {
            double number;
            char key[300];
            snprintf(key, sizeof key, "%s%s", hits[i].path, keys[k]);
            BOOL known = readKey(before, key, &number);
            number = present(key);
            ListView_SetItemText(hitList, i, k + 1, wide(!known ? "varies" : isnan(number) ? "" : k == 2 ? choiceName(REACTIONS, number) : shown(number)));
        }
}

static void listStates(void);

static void showMove(int index) {
    char keep[240] = "";
    if (index == move && hit >= 0) snprintf(keep, sizeof keep, "%s", hits[hit].path);
    move = index;
    hitCount = 0;
    hit = -1;
    const Move *m = index >= 0 ? &moves[index] : NULL;
    setText(heading, m ? m->state && strcmp(m->name, m->state->name) && !*m->table->prefix ? print(&moveArena, "%s   (%s in the files)", m->name, m->state->name) : m->name
                       : "Pick a move on the left");
    if (m && m->state) {
        addHits(m->table, m->state, TRUE);
        /* What the move throws, each object once. */
        const Table *seen[32];
        int known = 0;
        for (int i = 0; i < m->state->frameCount; i++)
            for (int p = 0; p < m->state->frame[i].partCount; p++)
                for (int k = 0; k < m->state->frame[i].part[p].spawnCount; k++) {
                    const Table *t = spawned(&before->foit, m->state->frame[i].part[p].spawn[k].child);
                    BOOL again = !t || known == 32;
                    for (int n = 0; n < known; n++) again |= seen[n] == t;
                    if (again) continue;
                    seen[known++] = t;
                    for (int s = 0; s < t->stateCount; s++) addHits(t, &t->state[s], FALSE);
                }
    }
    filling = TRUE;
    ListView_DeleteAllItems(hitList);
    int row = 0;
    for (int i = 0; i < hitCount; i++) {
        addRow(hitList, i, hits[i].name);
        if (!strcmp(hits[i].path, keep)) row = i;
    }
    fillHits();
    if (hitCount) hit = row, selectRow(hitList, row);
    filling = FALSE;
    showSlots();
    showValues();
    listStates();
    InvalidateRect(bar, NULL, TRUE);
}

/* Defined with the window, used by the viewer. */
static void showBoxNumbers(void);
static void listBoxes(void);
static void redrawViews(void);
static void refreshAfter(void);
#include "viewer.h"

/* --- the Hitboxes page --- */

static struct { Table *table; State *state; } views[64]; /* the move, and what it throws */
static int viewCount;

/* Shows a state, at the pose of the chosen hit, or else the first one that can hit. */
static void viewState(Table *table, State *state) {
    Spot spot;
    int sprite;
    listPoses(table, state);
    if (hit >= 0 && findSpot(before, hits[hit].path, &spot) && spot.state == state && hitSprites(before, &spot, &sprite, 1)) {
        for (int i = poseCount - 1; i >= 0; i--) if (poses[i].sprite == sprite && (poses[i].frame >= spot.frame || spot.frame < 0)) pose = i;
    } else for (int i = poseCount - 1; i >= 0; i--) if (boxesOf(poses[i].sprite, 0)) pose = i;
    if (poseCount && boxesOf(poses[pose].sprite, 0)) boxGroup = boxIndex = 0; else boxGroup = boxIndex = -1;
    listBoxes();
    redrawViews();
}

/* The states of the move that have poses to show. The one with the chosen hit is shown first. */
static void listStates(void) {
    const Move *m = move >= 0 ? &moves[move] : NULL;
    int chosen = 0;
    viewCount = 0;
    SendMessageW(stateBox, CB_RESETCONTENT, 0, 0);
    if (m && m->state) {
        views[viewCount].table = m->table, views[viewCount++].state = m->state;
        SendMessageW(stateBox, CB_ADDSTRING, 0, (LPARAM)L"The fighter");
    }
    for (int i = 0; i < hitCount; i++) {
        Spot spot;
        int at = 0;
        if (!findSpot(before, hits[i].path, &spot)) continue;
        while (at < viewCount && views[at].state != spot.state) at++;
        if (at == 64) continue;
        if (at == viewCount) {
            views[viewCount].table = spot.table, views[viewCount++].state = spot.state;
            SendMessageW(stateBox, CB_ADDSTRING, 0, (LPARAM)wide(stateName(&moveArena, spot.table, spot.state)));
        }
        if (i == hit) chosen = at;
    }
    SendMessageW(stateBox, CB_SETCURSEL, chosen, 0);
    SendMessageW(stateBox, CB_SETDROPPEDWIDTH, scale(260), 0);
    EnableWindow(stateBox, viewCount > 1);
    if (viewCount) viewState(views[chosen].table, views[chosen].state);
    else listPoses(NULL, NULL), listBoxes(), redrawViews();
}

/* The boxes of the pose, in the list and in the number fields. */
static void listBoxes(void) {
    static const char *const names[] = {"Hitbox", "Hurtbox", "Push box"};
    char text[100];
    filling = TRUE;
    SendMessageW(boxList, CB_RESETCONTENT, 0, 0);
    SendMessageW(boxList, CB_ADDSTRING, 0, (LPARAM)L"No box");
    SendMessageW(boxList, CB_SETITEMDATA, 0, -1);
    for (int g = 0; g < 3 && poseCount; g++)
        for (int b = 0; b < boxesOf(poses[pose].sprite, g); b++) {
            snprintf(text, sizeof text, "%s %d", names[g], b + 1);
            LRESULT row = SendMessageW(boxList, CB_ADDSTRING, 0, (LPARAM)wide(text));
            SendMessageW(boxList, CB_SETITEMDATA, row, g << 16 | b);
        }
    SendMessageW(poseBar, TBM_SETRANGE, TRUE, MAKELPARAM(0, max(0, poseCount - 1)));
    SendMessageW(poseBar, TBM_SETPOS, TRUE, pose);
    EnableWindow(poseBar, poseCount > 1);
    EnableWindow(backButton, pose > 0), EnableWindow(aheadButton, pose < poseCount - 1);
    if (poseCount) snprintf(text, sizeof text, "Pose %d of %d, frame %d, %d tick%s", pose + 1, poseCount, poses[pose].frame, poses[pose].ticks, poses[pose].ticks == 1 ? "" : "s");
    else *text = 0;
    setText(poseText, text);
    for (int i = 0; i < viewCount; i++) if (views[i].state == poseState) SendMessageW(stateBox, CB_SETCURSEL, i, 0);
    filling = FALSE;
    showBoxNumbers();
}

static const int SIDE_PARTS[] = {SIDE_LEFT, SIDE_RIGHT, SIDE_TOP, SIDE_BOTTOM};
static int typedSide = -1; /* the field being typed in, which is left alone */

static void showBoxNumbers(void) {
    RECT r;
    BOOL some = selectedBox(&r);
    int chosen = 0;
    filling = TRUE;
    for (int i = 1; some && i < SendMessageW(boxList, CB_GETCOUNT, 0, 0); i++)
        if (SendMessageW(boxList, CB_GETITEMDATA, i, 0) == (boxGroup << 16 | boxIndex)) chosen = i;
    SendMessageW(boxList, CB_SETCURSEL, chosen, 0);
    for (int i = 0; i < 4; i++) {
        int number = some ? *sideOf(&r, SIDE_PARTS[i]) : 0;
        EnableWindow(sideBox[i], some);
        if (i != typedSide) setText(sideBox[i], some ? shown(i < 2 ? number : -number) : "");
        InvalidateRect(sideBox[i], NULL, TRUE);
    }
    filling = FALSE;
}

static void redrawViews(void) {
    InvalidateRect(picture, NULL, FALSE);
    InvalidateRect(canvas, NULL, FALSE);
    if (page == 2) InvalidateRect(bar, NULL, FALSE);
}

/* The hit that is chosen on the first page, on this one. */
static void followHit(void) {
    Spot spot;
    if (hit < 0 || !findSpot(before, hits[hit].path, &spot)) return;
    viewState(spot.table, spot.state);
}

static BOOL contains(const char *text, const char *part) {
    size_t size = strlen(part);
    for (; *text; text++) if (!_strnicmp(text, part, size)) return TRUE;
    return !size;
}

/* What the patch it starts from did to a state. A big patch adds a way out to most of a fighter's
   states, so those come after the moves it made or changed. */
enum { MADE, CHANGED, EXITS, SAME };
static int patchDid(const Table *t, const State *s) {
    Arena own = {0};
    Spot spot;
    int did = MADE;
    if (findSpot(plain, print(&own, "%s%s", t->prefix, s->name), &spot)) {
        const State *old = spot.state;
        const byte *was = plain->data + old->at, *is = before->data + s->at;
        /* The counts of ways out, next state and frames stand before the frames, the ways out after them. */
        int head = 2 + (*is & 12 ? 4 : 0) + (*is & 2 ? 1 + 4 * s->tagCount : 0), size = s->exitAt - s->at;
        BOOL body = old->exitAt - old->at == size && !memcmp(was, is, head) && !memcmp(was + head + 4, is + head + 4, size - head - 4);
        did = !body ? CHANGED : old->end - old->at == s->end - s->at && !memcmp(was, is, s->end - s->at) ? SAME : EXITS;
    }
    release(&own);
    return did;
}

static void showMoves(void) {
    char find[100];
    wchar_t text[100];
    const State *keep = move >= 0 ? moves[move].state : NULL;
    int filter = (int)SendMessageW(showBox, CB_GETCURSEL, 0, 0), row = 0;
    GetWindowTextW(findBox, text, 100);
    narrow(find, sizeof find, text);
    filling = TRUE;
    SendMessageW(moveList, WM_SETREDRAW, FALSE, 0);
    ListView_DeleteAllItems(moveList);
    shownCount = 0;
    static byte did[MAX_MOVES];
    for (int i = 0; filter == 2 && i < moveCount; i++) did[i] = moves[i].state ? patchDid(moves[i].table, moves[i].state) : MADE;
    for (int turn = MADE; turn < (filter == 2 ? SAME : MADE + 1); turn++)
        for (int i = 0; i < moveCount; i++) {
            Move *m = &moves[i];
            if (filter == 2 && did[i] != turn) continue;
            if (*find && !contains(m->name, find) && !(m->state && contains(m->state->name, find))) continue;
            if (m->state && filter == 0) {
                BOOL hitting = !*m->table->prefix && hasHit(m->state);
                for (int k = 0; !*m->table->prefix && k < m->state->frameCount && !hitting; k++) hitting = spawnsHit(&before->foit, m->state, k);
                if (!hitting) continue;
            }
            if (m->state == keep && move >= 0) row = shownCount;
            addRow(moveList, shownCount, m->name);
            ListView_SetItemText(moveList, shownCount, 1, wide(filter == 2 && m->state && turn != CHANGED ? turn == MADE ? "New" : "Cancels" : m->kind));
            shownMoves[shownCount++] = i;
        }
    SendMessageW(moveList, WM_SETREDRAW, TRUE, 0);
    InvalidateRect(moveList, NULL, TRUE);
    /* The first move is more useful to start with than the fighter's own values. */
    if (!keep && shownCount > 1 && move < 0) row = 1;
    if (shownCount) selectRow(moveList, row);
    filling = FALSE;
    showMove(shownCount ? shownMoves[row] : -1);
}

static const char *labelOf(const char *name) {
    Patch *p = findPatch(&library, name);
    return p ? p->label : name;
}

/* The other moves that show a pose whose hitbox an edit changes, or NULL. A pose has one set of boxes. */
static char *sharedWith(Arena *arena, const char *key) {
    Spot spot;
    int sprite[64], count, found = 0;
    char *names = NULL;
    BoxSide b;
    if (!findSpot(before, key, &spot)) return NULL;
    if (findBoxSide(before, key, &spot, &b)) sprite[0] = b.sprite, count = 1;
    else if (strstr(key, ":box.")) count = hitSprites(before, &spot, sprite, 64);
    else return NULL;
    for (int t = 0; t < before->foit.tableCount; t++)
        for (int i = 0; i < before->foit.table[t]->stateCount; i++) {
            const State *s = &before->foit.table[t]->state[i];
            BOOL uses = FALSE;
            for (int f = 0; s != spot.state && f < s->frameCount; f++)
                for (int n = 0; n < count; n++) uses |= s->frame[f].sprite[1] == sprite[n];
            if (!uses) continue;
            if (++found <= 4) names = print(arena, "%s%s%s", names ? names : "", names ? ", " : "", stateName(arena, before->foit.table[t], s));
        }
    return found > 4 ? print(arena, "%s and %d more", names, found - 4) : names;
}

/* The fighter with the present edits. */
static void refreshAfter(void) {
    freeView(after);
    after = NULL;
    if (!before || !editCount) return;
    Patch *from = *startName ? findPatch(&library, startName) : NULL;
    const Version *first = mainVersion(&library, from);
    after = first ? viewOf(&library, first, from) : NULL;
    for (int i = 0; after && i < editCount; i++) writeKey(after, edits[i].key, edits[i].value);
}

/* The sides of one box are one line in the list of changes. */
static int rowEdit[MAX_EDITS], rowCount;
static BOOL sameLine(int a, int b) {
    if (a == b) return TRUE;
    if (!isBoxSide(edits[a].key) || !isBoxSide(edits[b].key)) return FALSE;
    size_t size = strrchr(edits[a].key, '.') - edits[a].key;
    return size == (size_t)(strrchr(edits[b].key, '.') - edits[b].key) && !strncmp(edits[a].key, edits[b].key, size);
}
static int firstOnLine(int edit) {
    int first = edit;
    for (int i = edit - 1; i >= 0; i--) if (sameLine(i, edit)) first = i;
    return first;
}
static char *lineName(Arena *arena, int edit) {
    const char *what = edits[edit].what, *side = isBoxSide(edits[edit].key) ? strrchr(what, ',') : NULL;
    return print(arena, "%.*s", side ? (int)(side - what) : (int)strlen(what), what);
}
static char *lineValue(Arena *arena, int edit, BOOL old) {
    if (!isBoxSide(edits[edit].key)) return print(arena, "%s", choiceName(choicesOf(edits[edit].key), old ? edits[edit].old : edits[edit].value));
    char *out = "";
    for (int side = 0; side < 4; side++)
        for (int i = edit; i < editCount; i++)
            if (sameLine(i, edit) && !strcmp(strrchr(edits[i].key, '.') + 1, SIDES[side]))
                out = print(arena, "%s%s%s %s", out, *out ? ", " : "", SIDE_WORDS[side], shown(old ? edits[i].old : edits[i].value));
    return out;
}

/* Makes the patch with the present edits, for its conflicts and for the drawings. */
static void compute(void) {
    static wchar_t text[16384];
    KillTimer(window, TIMER);
    freeResult(&result);
    Request request = {startName, opened, edits, editCount};
    if (before && editCount) result = make(&library, &request);
    else result.bad = -1;
    refreshAfter();
    Arena own = {0};
    filling = TRUE;
    int row = ListView_GetNextItem(editList, -1, LVNI_SELECTED);
    ListView_DeleteAllItems(editList);
    rowCount = 0;
    for (int i = 0; i < editCount; i++) {
        if (firstOnLine(i) != i) continue;
        addRow(editList, rowCount, lineName(&own, i));
        ListView_SetItemText(editList, rowCount, 1, wide(lineValue(&own, i, TRUE)));
        ListView_SetItemText(editList, rowCount, 2, wide(lineValue(&own, i, FALSE)));
        rowEdit[rowCount++] = i;
    }
    fillHits();
    if (rowCount) selectRow(editList, row >= 0 && row < rowCount ? row : rowCount - 1);
    filling = FALSE;
    *text = 0;
    #define ADD(part) wcsncat(text, part, 16383 - wcslen(text))
    if (result.problem) ADD(L"PROBLEM: "), ADD(wide(result.problem)), ADD(L"\r\nChange or remove that line, then you can save.");
    else if (editCount) {
        for (int i = 0; i < result.clashCount; i++) {
            ADD(L"CONFLICT with "), ADD(wide(labelOf(result.clash[i].with))), ADD(L": "), ADD(wide(result.clash[i].reason)), ADD(L"\r\n");
        }
        if (result.clashCount) ADD(L"You can still save. The patch window then lets players turn on only one of them.\r\n");
        else ADD(L"No conflicts with the installed patches.\r\n");
        for (int i = 0; i < result.needCount; i++) {
            ADD(L"\r\nNeeds "), ADD(wide(labelOf(result.need[i].with))), ADD(L" to be on.");
        }
        for (int i = 0; i < result.noteCount; i++) {
            BOOL again = FALSE;
            for (int k = 0; k < i; k++) again |= !strcmp(result.note[i], result.note[k]);
            if (again) continue;
            ADD(L"\r\nAlso changes this move, and works together with it: "), ADD(wide(result.note[i])), ADD(L".");
        }
        /* Several boxes of a hit usually share their pose with the same moves. */
        char *told[20];
        int tellings = 0;
        for (int i = 0; i < editCount && tellings < 20; i++) {
            char *names = firstOnLine(i) == i ? sharedWith(&own, edits[i].key) : NULL;
            BOOL again = !names;
            for (int k = 0; k < tellings; k++) again |= !strcmp(told[k], names);
            if (again) continue;
            told[tellings++] = names;
            ADD(L"\r\nThe changed boxes also count in these, which show the same pose: "), ADD(wide(names)), ADD(L".");
        }
    } else ADD(L"Change a number and the conflicts with other patches show up here.");
    #undef ADD
    release(&own);
    SetWindowTextW(conflicts, text);
    EnableWindow(removeButton, editCount > 0);
    EnableWindow(saveButton, editCount > 0 && !result.problem);
    InvalidateRect(conflicts, NULL, TRUE);
    InvalidateRect(bar, NULL, TRUE);
    redrawViews();
    InvalidateRect(valueList, NULL, FALSE);
}

/* Reads the start, original or patch, and lists its moves. */
static BOOL openStart(const char *name) {
    Patch *from = *name ? findPatch(&library, name) : NULL;
    const Version *first = mainVersion(&library, from);
    View *made = first ? viewOf(&library, first, from) : NULL;
    if (!made) {
        MessageBoxW(window, L"This patch was made for another version of the game or of the mod, so its numbers cannot be read.",
                    L"Patch maker", MB_OK | MB_ICONWARNING);
        return FALSE;
    }
    snprintf(startName, sizeof startName, "%s", name);
    freeView(before);
    before = made;
    listPoses(NULL, NULL);
    forgetPictures();
    forgetUndo();
    moveCount = 0;
    move = -1;
    release(&moveArena);
    moves[moveCount++] = (Move){before->foit.root, NULL, "The fighter: health, air jumps", ""};
    /* The fighter's own moves first. */
    for (int own = 1; own >= 0; own--)
        for (int t = 0; t < before->foit.tableCount; t++) {
            Table *table = before->foit.table[t];
            for (int i = 0; (*table->prefix == 0) == own && i < table->stateCount && moveCount < MAX_MOVES; i++)
                moves[moveCount++] = (Move){table, &table->state[i], stateName(&moveArena, table, &table->state[i]), own ? kindOf(&table->state[i]) : "Object"};
        }
    SendMessageW(showBox, CB_RESETCONTENT, 0, 0);
    SendMessageW(showBox, CB_ADDSTRING, 0, (LPARAM)L"Moves that hit");
    SendMessageW(showBox, CB_ADDSTRING, 0, (LPARAM)L"Everything, objects too");
    if (*name) SendMessageW(showBox, CB_ADDSTRING, 0, (LPARAM)L"What this patch changed");
    SendMessageW(showBox, CB_SETCURSEL, *name ? 2 : 0, 0);
    ShowWindow(onlyBox, *name && page == 1 ? SW_SHOW : SW_HIDE);
    SendMessageW(startBox, CB_SETCURSEL, 0, 0);
    for (int i = 0, row = 0; i < library.patchCount; i++) {
        if (!strncmp(library.patch[i]->name, "system.", 7)) continue;
        row++;
        if (!strcmp(library.patch[i]->name, name)) SendMessageW(startBox, CB_SETCURSEL, row, 0);
    }
    showMoves();
    compute();
    return TRUE;
}

static BOOL openFighter(const char *name) {
    char path[1100];
    snprintf(path, sizeof path, "%s\\data01", gameFolder);
    HCURSOR old = SetCursor(LoadCursorW(NULL, (LPCWSTR)IDC_WAIT));
    freeView(plain), freeView(after), freeView(before);
    plain = after = before = NULL;
    listPoses(NULL, NULL);
    forgetPictures();
    if (hasArt) closeArt(&art);
    hasArt = FALSE;
    move = hit = value = -1;
    moveCount = shownCount = hitCount = valueCount = 0;
    closeLibrary(&library);
    BOOL ok = openLibrary(&library, path, patchFolder, name) && (plain = viewOf(&library, &library.version[0], NULL)) != NULL;
    SetCursor(old);
    if (!ok) {
        MessageBoxW(window, L"This fighter could not be read from the game's data01 folder. The patch maker is for game version 3.7.20.",
                    L"Patch maker", MB_OK | MB_ICONERROR);
        return FALSE;
    }
    snprintf(fighter, sizeof fighter, "%s", name);
    hasArt = openArt(&art, path, name);
    for (int i = 0; i < FIGHTER_COUNT; i++) if (!strcmp(FIGHTERS[i].key, name)) SendMessageW(fighterBox, CB_SETCURSEL, i, 0);
    SendMessageW(startBox, CB_RESETCONTENT, 0, 0);
    SendMessageW(startBox, CB_ADDSTRING, 0, (LPARAM)L"The original fighter");
    for (int i = 0; i < library.patchCount; i++)
        if (strncmp(library.patch[i]->name, "system.", 7)) SendMessageW(startBox, CB_ADDSTRING, 0, (LPARAM)wide(library.patch[i]->label));
    return TRUE;
}

static void showTags(const char *typed) {
    filling = TRUE;
    setText(tagBox, typed);
    filling = FALSE;
}

static void typedNow(char *to, int size) {
    wchar_t text[400];
    GetWindowTextW(tagBox, text, 400);
    for (wchar_t *at = text; *at; at++) if (*at < 32) *at = L' ';
    narrow(to, size, text);
}

/* A menu of the known tags. The ones the patch has are ticked, and choosing one adds it or takes it out. */
static void pickTag(void) {
    char typed[1300];
    Arena own = {0};
    HMENU menu = CreatePopupMenu();
    RECT at;
    typedNow(typed, sizeof typed);
    for (int i = 0; i < library.tagCount; i++) {
        const char *list = typed;
        BOOL has = FALSE;
        for (char *tag; (tag = nextTag(&own, &list, ","));) has |= sameTag(tag, library.tag[i]);
        AppendMenuW(menu, MF_STRING | (has ? MF_CHECKED : 0), ID_TAG + i, wide(library.tag[i]));
    }
    GetWindowRect(tagButton, &at);
    int chosen = TrackPopupMenu(menu, TPM_RETURNCMD | TPM_NONOTIFY | TPM_RIGHTALIGN | TPM_BOTTOMALIGN, at.right, at.top, 0, window, NULL) - ID_TAG;
    DestroyMenu(menu);
    if (chosen >= 0 && chosen < library.tagCount) {
        const char *list = typed;
        char *out = "";
        BOOL had = FALSE;
        for (char *tag; (tag = nextTag(&own, &list, ","));) {
            if (sameTag(tag, library.tag[chosen])) had = TRUE;
            else out = print(&own, "%s%s%s", out, *out ? ", " : "", tag);
        }
        if (!had) out = print(&own, "%s%s%s", out, *out ? ", " : "", library.tag[chosen]);
        setText(tagBox, out); /* counts as typing */
    }
    release(&own);
}

static void startOver(void) {
    clearEdits();
    *opened = 0;
    *openedLabel = 0;
    SetWindowTextW(nameBox, L"");
    showTags("Custom");
    SetWindowTextW(note, L"");
    ShowWindow(revealButton, SW_HIDE);
    SendMessageW(onBox, BM_SETCHECK, BST_CHECKED, 0);
}

static BOOL mayDiscard(void) {
    return !dirty || !editCount || MessageBoxW(window, L"The changes in this patch are not saved. Discard them?", L"Patch maker",
                                               MB_YESNO | MB_ICONQUESTION | MB_DEFBUTTON2) == IDYES;
}

/* --- opening and saving --- */

static void showPage(int index);

/* A patch can say where the outer edge of a hit goes. Here every change is one of a box. */
static void splitEdges(void) {
    refreshAfter();
    for (int i = editCount - 1; i >= 0; i--) {
        Spot spot;
        int list[64];
        if (!strstr(edits[i].key, ":box.")) continue;
        int count = findSpot(before, edits[i].key, &spot) ? hitSprites(before, &spot, list, 64) : 0;
        dropEdit(i);
        if (!count || !after) continue;
        listPoses(spot.table, spot.state);
        for (int n = 0; n < count; n++)
            for (int b = 0; b < boxesOf(list[n], 0) && frameOf(list[n]) >= 0; b++) {
                RECT to = boxOf(after, list[n], 0, b);
                for (int side = 0; side < 4; side++) {
                    char key[300];
                    BoxSide same = {list[n], 0, b, side};
                    if (findSide(&same)) continue;
                    snprintf(key, sizeof key, "%s%s/f%d/p0:%s%d.%s", spot.table->prefix, spot.state->name, frameOf(list[n]), GROUPS[0], b + 1, SIDES[side]);
                    setEdit(key, side < 2 ? -(side ? to.bottom : to.top) : side == 2 ? to.left : to.right);
                }
            }
    }
    listPoses(NULL, NULL);
}

/* Shows the move and the hit a change is in, and a box on the page for boxes. */
static void goTo(const char *key) {
    Spot spot, own;
    BOOL some = findSpot(before, key, &spot);
    for (int i = 0; i < moveCount; i++) {
        if (moves[i].state != (some ? spot.state : NULL) || (!some && moves[i].table != before->foit.root)) continue;
        BOOL listed = FALSE;
        for (int n = 0; n < shownCount; n++) listed |= shownMoves[n] == i;
        move = i;
        if (!listed) { /* the filters hide it */
            filling = TRUE;
            SetWindowTextW(findBox, L"");
            filling = FALSE;
            SendMessageW(showBox, CB_SETCURSEL, 1, 0);
        }
        hit = -1;
        showMoves();
        for (int n = 0; some && spot.hit && n < hitCount; n++)
            if (findSpot(before, hits[n].path, &own) && own.hit == spot.hit) selectRow(hitList, n);
        BoxSide b;
        if (some && findBoxSide(before, key, &spot, &b)) {
            showPage(2);
            viewState(spot.table, spot.state);
            for (int n = poseCount - 1; n >= 0; n--) if (poses[n].frame == spot.frame) pose = n;
            boxGroup = b.group, boxIndex = b.box;
            layerOn[LAYER_ATTACK + b.group] = TRUE;
            SendMessageW(layerBox[LAYER_ATTACK + b.group], BM_SETCHECK, BST_CHECKED, 0);
            listBoxes();
            redrawViews();
        } else if (page == 2) showPage(0);
        return;
    }
}

static void openPatchFile(const char *path) {
    const char *file = strrchr(path, '\\') ? strrchr(path, '\\') + 1 : path;
    Patch *p = readPatch(path, file);
    if (!p || p->fighterCount != 1) {
        MessageBoxW(window, p ? L"This patch changes every fighter, and cannot be opened here." : L"This is not a patch file, or it is damaged.",
                    L"Patch maker", MB_OK | MB_ICONWARNING);
        freePatch(p);
        return;
    }
    if (!openFighter(p->fighter[0].character)) { freePatch(p); return; }
    startOver();
    SetWindowTextW(findBox, L"");
    if (!*p->recipe) {
        /* Not made here, so it can only be a start for a new one. */
        if (findPatch(&library, p->name)) openStart(p->name);
        else {
            MessageBoxW(window, L"Put this patch in the mod's patches folder first. Then its numbers can be changed here.", L"Patch maker", MB_OK | MB_ICONINFORMATION);
            openStart("");
        }
        freePatch(p);
        return;
    }
    char *from;
    Wanted *list;
    int count;
    readRecipe(&p->arena, p->recipe, &from, &list, &count);
    if (*from && !findPatch(&library, from)) {
        MessageBoxW(window, wide(print(&p->arena, "This patch is made on top of another one (%s), which is not in the patches folder.", from)), L"Patch maker",
                    MB_OK | MB_ICONWARNING);
        openStart("");
        freePatch(p);
        return;
    }
    snprintf(opened, sizeof opened, "%s", p->name);
    lstrcpynW(openedLabel, wide(p->label), 200);
    SetWindowTextW(nameBox, openedLabel);
    showTags(typedTags(&p->arena, p->tags));
    SendMessageW(onBox, BM_SETCHECK, p->on ? BST_CHECKED : BST_UNCHECKED, 0);
    if (openStart(from)) {
        for (int i = 0; i < count && editCount < MAX_EDITS; i++)
            edits[editCount++] = (Wanted){_strdup(list[i].key), _strdup(describe(&p->arena, before, list[i].key)), list[i].old, list[i].value};
        splitEdges();
        compute();
        if (editCount) goTo(edits[0].key);
        dirty = FALSE;
    }
    freePatch(p);
}

static void choosePatch(void) {
    static wchar_t path[1024];
    wchar_t folder[1024];
    OPENFILENAMEW ask = {0};
    lstrcpynW(folder, wide(patchFolder), 1024);
    *path = 0;
    ask.lStructSize = sizeof ask;
    ask.hwndOwner = window;
    ask.lpstrFilter = L"Patches (*.patch)\0*.patch\0";
    ask.lpstrFile = path;
    ask.nMaxFile = 1024;
    ask.lpstrInitialDir = folder;
    ask.Flags = OFN_FILEMUSTEXIST | OFN_HIDEREADONLY | OFN_NOCHANGEDIR;
    if (!GetOpenFileNameW(&ask)) return;
    char file[1024];
    narrow(file, sizeof file, path);
    openPatchFile(file);
}

static void undo(void) {
    while (undoCount && sameEdits(&undos[undoCount - 1])) forgetSnapshot(&undos[--undoCount]);
    if (undoCount) {
        restoreEdits(&undos[undoCount - 1]);
        forgetSnapshot(&undos[--undoCount]);
    }
    planned = 0;
    compute();
    beginTyping();
    showSlots();
    if (value >= 0) showValue(value);
    showBoxNumbers();
    EnableWindow(undoButton, undoCount > 0);
}

static void savePatch(void) {
    wchar_t label[200], text[1500];
    char name[128], path[1300], own[400], typed[1300], *problem;
    compute();
    if (!editCount || result.problem) return;
    for (int i = 0; i < SLOTS; i++)
        if (slots[i].wrong) {
            MessageBoxW(window, L"One of the numbers is not a usable number. Fix the red one first.", L"Patch maker", MB_OK | MB_ICONWARNING);
            SetFocus(slots[i].edit);
            return;
        }
    GetWindowTextW(nameBox, label, 81);
    for (wchar_t *at = label; *at; at++) if (*at < 32) *at = L' ';
    wchar_t *first = label;
    while (*first == L' ') first++;
    if (!*first) {
        MessageBoxW(window, L"Give the patch a name first. It is what players see in the patch window.", L"Patch maker", MB_OK | MB_ICONINFORMATION);
        SetFocus(nameBox);
        return;
    }
    Arena arena = {0};
    typedNow(typed, sizeof typed);
    char *tags = readTags(&arena, &library, typed, &problem);
    if (!tags) {
        MessageBoxW(window, wide(problem), L"Patch maker", MB_OK | MB_ICONWARNING);
        release(&arena);
        SetFocus(tagBox);
        return;
    }
    if (*opened && !wcscmp(first, openedLabel)) snprintf(name, sizeof name, "%s", opened);
    else {
        int size = 0;
        for (const wchar_t *at = first; *at && size < 60; at++) {
            wchar_t c = *at >= L'A' && *at <= L'Z' ? *at + 32 : *at;
            if ((c >= L'a' && c <= L'z') || (c >= L'0' && c <= L'9')) name[size++] = (char)c;
            else if (size && name[size - 1] != '-') name[size++] = '-';
        }
        while (size && name[size - 1] == '-') size--;
        name[size] = 0;
        if (!size) { /* a name without plain letters still needs a file name of its own */
            narrow(own, sizeof own, first);
            snprintf(name, sizeof name, "patch-%08x", checksum((byte *)own, (int)strlen(own)));
        }
    }
    snprintf(path, sizeof path, "%s\\%s.%s.patch", patchFolder, fighter, name);
    Patch *there = findPatch(&library, name);
    if (!there || !strcmp(name, startName)) there = there && !strcmp(name, startName) ? there : NULL;
    BOOL exists = GetFileAttributesW(widePath(path)) != INVALID_FILE_ATTRIBUTES;
    if (strcmp(name, opened) && (there || exists)) {
        Patch *old = there ? NULL : readPatch(path, "");
        BOOL mine = old && *old->recipe;
        freePatch(old);
        if (!mine) {
            MessageBoxW(window, L"A patch of the mod already has this name. Choose another one.", L"Patch maker", MB_OK | MB_ICONWARNING);
            SetFocus(nameBox);
            return;
        }
        if (MessageBoxW(window, L"You already have a patch with this name. Replace it?", L"Patch maker", MB_YESNO | MB_ICONQUESTION | MB_DEFBUTTON2) != IDYES) return;
    }
    /* A patch that has this name now is replaced, so it is no conflict. */
    char keep[128];
    snprintf(keep, sizeof keep, "%s", opened);
    snprintf(opened, sizeof opened, "%s", name);
    compute();
    if (result.problem) { snprintf(opened, sizeof opened, "%s", keep); return; }

    char *title = "";
    int listed = 0;
    for (; listed < rowCount && strlen(title) < 220; listed++) {
        int i = rowEdit[listed];
        title = print(&arena, "%s%s%s %s -> %s", title, listed ? "; " : "", lineName(&arena, i), lineValue(&arena, i, TRUE), lineValue(&arena, i, FALSE));
    }
    if (listed < rowCount) title = print(&arena, "%s; and %d more", title, rowCount - listed);
    narrow(own, sizeof own, first);
    Request request = {startName, opened, edits, editCount};
    Buffer out = patchBytes(&library, &request, &result, name, own, title, tags, SendMessageW(onBox, BM_GETCHECK, 0, 0) == BST_CHECKED);
    /* Written beside it first, so a full disk cannot leave half a patch. */
    char *part = print(&arena, "%s.new", path);
    FILE *file = openFile(part, "wb");
    BOOL ok = file && fwrite(out.data, 1, out.size, file) == (size_t)out.size;
    if (file) ok = !fclose(file) && ok;
    ok = ok && MoveFileExW(widePath(part), widePath(path), MOVEFILE_REPLACE_EXISTING);
    if (!ok) DeleteFileW(widePath(part));
    free(out.data);
    if (ok) addTags(&library, tags), showTags(typedTags(&arena, tags));
    release(&arena);
    if (!ok) {
        snprintf(opened, sizeof opened, "%s", keep);
        MessageBoxW(window, L"The patch could not be written to the patches folder.", L"Patch maker", MB_OK | MB_ICONERROR);
        return;
    }
    lstrcpynW(openedLabel, first, 200);
    lstrcpynW(saved, wide(path), 1024);
    dirty = FALSE;
    swprintf(text, 1500, L"Saved as %hs.%hs.patch. It is in the patch window the next time you start the game. To share it, send that file.", fighter, name);
    SetWindowTextW(note, text);
    ShowWindow(revealButton, SW_SHOW);
}

/* --- drawing --- */

static void drawBar(HDC dc, RECT area) {
    static const COLORREF colours[3] = {RGB(60, 150, 90), RGB(205, 60, 60), RGB(70, 110, 190)};
    FillRect(dc, &area, GetSysColorBrush(COLOR_BTNFACE));
    const Move *m = move >= 0 ? &moves[move] : NULL;
    if (!before || !m || !m->state) return;
    Spot spot;
    Arena own = {0};
    char *path = print(&own, "%s%s", m->table->prefix, m->state->name);
    Phases old = phasesOf(before, m->state), now = old;
    if (after && findSpot(after, path, &spot)) now = phasesOf(after, spot.state);
    int sumOld = old.ticks[0] + old.ticks[1] + old.ticks[2], sumNow = now.ticks[0] + now.ticks[1] + now.ticks[2], most = max(sumOld, sumNow);
    BOOL changed = memcmp(old.ticks, now.ticks, sizeof old.ticks) != 0;
    SetBkMode(dc, TRANSPARENT);
    SelectObject(dc, font);
    for (int row = 0; row < 1 + changed && most; row++) {
        const Phases *p = row ? &old : &now;
        int width = area.right - area.left - scale(70), x = area.left, done = 0, height = changed ? (area.bottom - area.top) * (row ? 2 : 3) / 5 : area.bottom - area.top;
        int top = row ? area.bottom - height : area.top;
        for (int i = 0; i < 3; i++) {
            done += p->ticks[i];
            RECT r = {x, top, area.left + MulDiv(width, done, most), top + height - 1};
            if (r.right <= r.left) continue;
            HBRUSH brush = CreateSolidBrush(row ? RGB(176, 176, 176) : colours[i]);
            FillRect(dc, &r, brush);
            DeleteObject(brush);
            if (i) { RECT line = {r.left, r.top, r.left + 1, r.bottom}; FillRect(dc, &line, GetStockObject(WHITE_BRUSH)); }
            SetTextColor(dc, row ? RGB(40, 40, 40) : RGB(255, 255, 255));
            DrawTextW(dc, wide(shown(p->ticks[i])), -1, &r, DT_CENTER | DT_VCENTER | DT_SINGLELINE);
            x = r.right;
        }
        RECT total = {x + scale(6), top, area.right, top + height - 1};
        SetTextColor(dc, row ? GREY : GetSysColor(COLOR_WINDOWTEXT));
        DrawTextW(dc, wide(print(&own, row ? "was %d" : "%d ticks", p->ticks[0] + p->ticks[1] + p->ticks[2])), -1, &total, DT_LEFT | DT_VCENTER | DT_SINGLELINE);
    }
    if (page == 2 && poseCount && poseState == m->state && most) { /* where the shown pose is */
        int tick = 0, x, reach = scale(5), width = area.right - area.left - scale(70);
        const State *s = after && findSpot(after, path, &spot) ? spot.state : m->state;
        for (int i = 0; i < poses[pose].frame; i++) tick += ticksOf(after && s != m->state ? after : before, s, i);
        x = area.left + MulDiv(width, tick, most);
        POINT arrow[] = {{x - reach, area.top}, {x + reach, area.top}, {x, area.top + 2 * reach}};
        SelectObject(dc, GetStockObject(BLACK_BRUSH)), SelectObject(dc, GetStockObject(WHITE_PEN));
        Polygon(dc, arrow, 3);
        RECT stroke = {x, area.top, x + 1, area.bottom};
        FillRect(dc, &stroke, GetStockObject(BLACK_BRUSH));
    }
    release(&own);
}

/* A click on the timeline shows the pose of that moment. */
static void barClicked(void) {
    POINT at;
    RECT area;
    const Move *m = move >= 0 ? &moves[move] : NULL;
    if (!before || !m || !m->state || !viewCount) return;
    GetCursorPos(&at), ScreenToClient(bar, &at), GetClientRect(bar, &area);
    Phases p = phasesOf(before, m->state);
    int most = p.ticks[0] + p.ticks[1] + p.ticks[2], tick = at.x * most / max(1, area.right - scale(70)), found = 0;
    if (page != 2) showPage(2);
    if (poseState != m->state) viewState(m->table, m->state);
    for (int i = 0; i < poseCount; i++) if (poses[i].start <= tick) found = i;
    showPose(found);
}

/* --- the window --- */

static HWND child(const wchar_t *type, const wchar_t *text, DWORD style, DWORD extended, int id) {
    HWND made = CreateWindowExW(extended, type, text, WS_CHILD | WS_VISIBLE | style, 0, 0, 10, 10, window, (HMENU)(INT_PTR)id, GetModuleHandleW(NULL), NULL);
    SendMessageW(made, WM_SETFONT, (WPARAM)font, TRUE);
    return made;
}
static HWND label(const wchar_t *text) { return child(L"STATIC", text, SS_LEFT | SS_CENTERIMAGE | SS_ENDELLIPSIS, 0, 0); }
static HWND combo(int id) { return child(L"COMBOBOX", L"", WS_TABSTOP | WS_VSCROLL | CBS_DROPDOWNLIST, 0, id); }
static HWND listView(const wchar_t *name, int id, DWORD style) {
    HWND made = child(WC_LISTVIEWW, name, WS_TABSTOP | LVS_REPORT | LVS_SINGLESEL | LVS_SHOWSELALWAYS | style, WS_EX_CLIENTEDGE, id);
    ListView_SetExtendedListViewStyle(made, LVS_EX_FULLROWSELECT | LVS_EX_DOUBLEBUFFER | LVS_EX_LABELTIP);
    return made;
}

static void create(void) {
    NONCLIENTMETRICSW metrics = {0};
    metrics.cbSize = sizeof metrics;
    SystemParametersInfoW(SPI_GETNONCLIENTMETRICS, sizeof metrics, &metrics, 0);
    font = CreateFontIndirectW(&metrics.lfMessageFont);
    metrics.lfMessageFont.lfWeight = FW_BOLD;
    bold = CreateFontIndirectW(&metrics.lfMessageFont);
    fighterText = label(L"&Fighter:");
    fighterBox = combo(ID_FIGHTER);
    for (int i = 0; i < FIGHTER_COUNT; i++) SendMessageW(fighterBox, CB_ADDSTRING, 0, (LPARAM)FIGHTERS[i].name);
    startText = label(L"S&tart from:");
    startBox = combo(ID_START);
    openButton = child(L"BUTTON", L"&Open a patch...", WS_TABSTOP, 0, ID_OPEN);
    newButton = child(L"BUTTON", L"Start o&ver", WS_TABSTOP, 0, ID_NEW);
    findBox = child(L"EDIT", L"", WS_TABSTOP | ES_AUTOHSCROLL, WS_EX_CLIENTEDGE, ID_FIND);
    SendMessageW(findBox, EM_SETCUEBANNER, TRUE, (LPARAM)L"Find a move");
    showBox = combo(ID_SHOW);
    moveList = listView(L"Moves", ID_MOVES, LVS_NOCOLUMNHEADER);
    addColumn(moveList, 0, L"Move"), addColumn(moveList, 1, L"Kind");
    heading = label(L"");
    SendMessageW(heading, WM_SETFONT, (WPARAM)bold, TRUE);
    bar = child(L"STATIC", L"Timeline of the move", SS_OWNERDRAW | SS_NOTIFY, 0, ID_BAR);
    /* The timing boxes come first in the tab order, as they are above the pages. */
    for (int n = 0; n < SLOTS; n++) {
        int i = n < 3 ? TIMING + n : n < 3 + GRID ? n - 3 : n;
        if (n == 3) {
            tabs = child(WC_TABCONTROLW, L"", WS_TABSTOP | WS_CLIPSIBLINGS, 0, ID_TABS);
            TCITEMW item = {0};
            item.mask = TCIF_TEXT;
            item.pszText = L"Common values";
            TabCtrl_InsertItem(tabs, 0, &item);
            item.pszText = L"All values";
            TabCtrl_InsertItem(tabs, 1, &item);
            item.pszText = L"Hitboxes";
            TabCtrl_InsertItem(tabs, 2, &item);
            hitList = listView(L"Hits of the move", ID_HITS, 0);
            addColumn(hitList, 0, L"Hit"), addColumn(hitList, 1, L"Damage"), addColumn(hitList, 2, L"Hitstun"), addColumn(hitList, 3, L"Reaction");
            allHitsBox = child(L"BUTTON", L"Change all hits of this &move together", WS_TABSTOP | BS_AUTOCHECKBOX, 0, ID_ALL_HITS);
        }
        slots[i].label = label(L"");
        slots[i].edit = child(L"EDIT", L"", WS_TABSTOP | ES_AUTOHSCROLL, WS_EX_CLIENTEDGE, ID_SLOT + i);
        if (i < GRID) slots[i].choice = combo(ID_CHOICE + i);
        if (i >= EDGE) SendMessageW(slots[i].edit, EM_SETLIMITTEXT, 5, 0);
        slots[i].was = label(L"");
    }
    picture = child(L"STATIC", L"Hitboxes. Click to change them.", SS_OWNERDRAW | SS_NOTIFY, WS_EX_CLIENTEDGE, ID_PICTURE);
    onlyBox = child(L"BUTTON", L"Only the numbers this patch &changed", WS_TABSTOP | BS_AUTOCHECKBOX, 0, ID_ONLY);
    SendMessageW(onlyBox, BM_SETCHECK, BST_CHECKED, 0);
    valueList = listView(L"All values", ID_VALUES, LVS_OWNERDATA);
    addColumn(valueList, 0, L"Where"), addColumn(valueList, 1, L"What it does"), addColumn(valueList, 2, L"Now"), addColumn(valueList, 3, L"New");
    valueText = label(L"New v&alue:");
    valueBox = child(L"EDIT", L"", WS_TABSTOP | ES_AUTOHSCROLL, WS_EX_CLIENTEDGE, ID_VALUE);
    valueWas = label(L"");
    canvas = child(L"SkugPatchCanvas", L"Hitboxes", WS_TABSTOP, WS_EX_CLIENTEDGE, 0);
    backButton = child(L"BUTTON", L"<", WS_TABSTOP, 0, ID_BACK);
    poseBar = child(TRACKBAR_CLASSW, L"Pose", WS_TABSTOP | TBS_HORZ | TBS_NOTICKS, 0, ID_POSE);
    SendMessageW(poseBar, TBM_SETPAGESIZE, 0, 1);
    aheadButton = child(L"BUTTON", L">", WS_TABSTOP, 0, ID_AHEAD);
    poseText = label(L"");
    hint = label(L"Drag a box to move it and its edges to resize it. Wheel: zoom. Arrow keys: move by 1.");
    stateBox = combo(ID_STATE);
    layerText = label(L"Show");
    SendMessageW(layerText, WM_SETFONT, (WPARAM)bold, TRUE);
    static const wchar_t *const LAYER_NAMES[] = {L"Sprite", L"Hitboxes (red)", L"Hurtboxes (blue)", L"Push box (yellow)", L"Before the change (dotted)"};
    for (int i = 0; i < LAYERS; i++) {
        layerBox[i] = child(L"BUTTON", LAYER_NAMES[i], WS_TABSTOP | BS_AUTOCHECKBOX, 0, ID_LAYER + i);
        SendMessageW(layerBox[i], BM_SETCHECK, layerOn[i] ? BST_CHECKED : BST_UNCHECKED, 0);
    }
    dragText = label(L"Dragging changes");
    SendMessageW(dragText, WM_SETFONT, (WPARAM)bold, TRUE);
    dragOne = child(L"BUTTON", L"One box in this pose", WS_TABSTOP | WS_GROUP | BS_AUTORADIOBUTTON, 0, ID_DRAG_ONE);
    dragAll = child(L"BUTTON", L"The whole hit, in all its poses", BS_AUTORADIOBUTTON, 0, ID_DRAG_ALL);
    SendMessageW(dragOne, BM_SETCHECK, BST_CHECKED, 0);
    boxText = label(L"Box");
    SendMessageW(boxText, WM_SETFONT, (WPARAM)bold, TRUE);
    boxList = combo(ID_BOX);
    static const wchar_t *const SIDE_NAMES[] = {L"Back", L"Front", L"Top", L"Bottom"};
    for (int i = 0; i < 4; i++) {
        sideText[i] = label(SIDE_NAMES[i]);
        sideBox[i] = child(L"EDIT", L"", WS_TABSTOP | ES_AUTOHSCROLL, WS_EX_CLIENTEDGE, ID_SIDE + i);
        SendMessageW(sideBox[i], EM_SETLIMITTEXT, 5, 0);
    }
    undoButton = child(L"BUTTON", L"&Undo", WS_TABSTOP, 0, ID_UNDO);
    EnableWindow(undoButton, FALSE);
    fitButton = child(L"BUTTON", L"Fit", WS_TABSTOP, 0, ID_FIT);
    editText = label(L"Changes in this patch");
    SendMessageW(editText, WM_SETFONT, (WPARAM)bold, TRUE);
    editList = listView(L"Changes in this patch", ID_EDITS, 0);
    addColumn(editList, 0, L"Value"), addColumn(editList, 1, L"Old"), addColumn(editList, 2, L"New");
    removeButton = child(L"BUTTON", L"&Remove", WS_TABSTOP, 0, ID_REMOVE);
    conflictText = label(L"Conflicts");
    SendMessageW(conflictText, WM_SETFONT, (WPARAM)bold, TRUE);
    conflicts = child(L"EDIT", L"", WS_TABSTOP | WS_VSCROLL | ES_MULTILINE | ES_READONLY, WS_EX_CLIENTEDGE, ID_CONFLICTS);
    nameText = label(L"&Name:");
    nameBox = child(L"EDIT", L"", WS_TABSTOP | ES_AUTOHSCROLL, WS_EX_CLIENTEDGE, ID_NAME);
    SendMessageW(nameBox, EM_SETLIMITTEXT, 80, 0);
    tagText = label(L"Ta&gs:");
    tagBox = child(L"EDIT", L"Custom", WS_TABSTOP | ES_AUTOHSCROLL, WS_EX_CLIENTEDGE, ID_TAGS);
    SendMessageW(tagBox, EM_SETLIMITTEXT, 200, 0);
    tagButton = child(L"BUTTON", L"&Pick...", WS_TABSTOP, 0, ID_PICK);
    onBox = child(L"BUTTON", L"O&n when it is added", WS_TABSTOP | BS_AUTOCHECKBOX, 0, ID_ON);
    SendMessageW(onBox, BM_SETCHECK, BST_CHECKED, 0);
    saveButton = child(L"BUTTON", L"&Save patch", WS_TABSTOP | BS_DEFPUSHBUTTON, 0, ID_SAVE);
    note = label(L"");
    revealButton = child(L"BUTTON", L"Show the f&ile", WS_TABSTOP, 0, ID_REVEAL);
    ShowWindow(revealButton, SW_HIDE);
}

static void place(HWND box, int x, int y, int width, int height) { MoveWindow(box, x, y, width, height, TRUE); }

static void layout(int width, int height) {
    int gap = scale(10), line = scale(24), left = scale(250), x = left + 2 * gap, right = width - x - gap;
    place(fighterText, gap, gap, scale(52), line);
    place(fighterBox, gap + scale(54), gap, left - scale(54), scale(400));
    place(startText, x, gap, scale(70), line);
    place(startBox, x + scale(72), gap, right - scale(72) - scale(240) - 2 * gap, scale(400));
    place(openButton, width - gap - scale(120) * 2 - gap, gap, scale(120), line + scale(1));
    place(newButton, width - gap - scale(120), gap, scale(120), line + scale(1));
    int top = gap * 2 + line, bottom = height - scale(196), low = bottom + gap;
    place(findBox, gap, top, left, line);
    place(showBox, gap, top + line + scale(4), left, scale(300));
    place(moveList, gap, top + 2 * line + scale(12), left, bottom - top - 2 * line - scale(12));
    ListView_SetColumnWidth(moveList, 1, scale(56));
    ListView_SetColumnWidth(moveList, 0, left - scale(56) - GetSystemMetrics(SM_CXVSCROLL) - scale(6));
    place(heading, x, top, right, line);
    place(bar, x, top + line + scale(2), right, scale(34));
    int row = top + line + scale(42), each = right / 3;
    for (int i = 0; i < 3; i++) {
        Slot *s = &slots[TIMING + i];
        place(s->label, x + i * each, row, scale(62), line);
        place(s->edit, x + i * each + scale(62), row, scale(52), line);
        place(s->was, x + i * each + scale(118), row, each - scale(118), line);
    }
    int pageTop = row + line + scale(8);
    place(tabs, x, pageTop, right, scale(26));
    pageTop += scale(32);
    int wide = scale(196), grid = right - wide - gap, column = grid / 2, listHeight = max(scale(70), bottom - pageTop - line - scale(4) - 7 * scale(27));
    place(hitList, x, pageTop, grid, listHeight);
    ListView_SetColumnWidth(hitList, 1, scale(60)), ListView_SetColumnWidth(hitList, 2, scale(60)), ListView_SetColumnWidth(hitList, 3, scale(120));
    ListView_SetColumnWidth(hitList, 0, grid - scale(240) - GetSystemMetrics(SM_CXVSCROLL) - scale(6));
    place(allHitsBox, x, pageTop + listHeight + scale(2), grid, line);
    int gridTop = pageTop + listHeight + line + scale(4);
    for (int i = 0; i < GRID; i++) {
        Slot *s = &slots[i];
        int sx = x + (i / 7) * column, sy = gridTop + (i % 7) * scale(27);
        place(s->label, sx, sy, scale(HIT_GRID[i].choice ? 108 : 150), scale(23));
        place(s->edit, sx + scale(152), sy, scale(52), scale(23));
        place(s->was, sx + scale(208), sy, column - scale(210), scale(23));
        place(s->choice, sx + scale(110), sy, column - scale(118), scale(300));
    }
    int px = x + grid + gap, edges = 4 * scale(27);
    place(picture, px, pageTop, wide, bottom - pageTop - edges - scale(4));
    for (int i = 0; i < 4; i++) {
        Slot *s = &slots[EDGE + i];
        int sy = bottom - edges + i * scale(27);
        place(s->label, px, sy, scale(86), scale(23));
        place(s->edit, px + scale(88), sy, scale(48), scale(23));
        place(s->was, px + scale(140), sy, wide - scale(140), scale(23));
    }
    place(onlyBox, x, pageTop, right, line);
    int listTop = pageTop + (*startName ? line + scale(2) : 0);
    place(valueList, x, listTop, right, bottom - listTop - line - scale(6));
    ListView_SetColumnWidth(valueList, 0, scale(200)), ListView_SetColumnWidth(valueList, 2, scale(76)), ListView_SetColumnWidth(valueList, 3, scale(76));
    ListView_SetColumnWidth(valueList, 1, right - scale(352) - GetSystemMetrics(SM_CXVSCROLL) - scale(6));
    place(valueText, x, bottom - line, scale(70), line);
    place(valueBox, x + scale(72), bottom - line, scale(90), line);
    place(valueWas, x + scale(170), bottom - line, scale(200), line);

    int step = scale(20), cw = right - wide - gap, side = x + cw + gap, y = pageTop, under = bottom - 2 * line - scale(4);
    place(canvas, x, pageTop, cw, under - pageTop - scale(4));
    place(backButton, x, under, scale(28), line);
    place(poseBar, x + scale(30), under, cw - scale(60) - scale(180), line);
    place(aheadButton, x + cw - scale(28) - scale(180), under, scale(28), line);
    place(poseText, x + cw - scale(172), under, scale(172), line);
    place(hint, x, bottom - line, cw, line);
    place(stateBox, side, y, wide, scale(300));
    y += line + scale(6);
    place(layerText, side, y, wide, step), y += step;
    for (int i = 0; i < LAYERS; i++) place(layerBox[i], side, y, wide, step), y += step;
    y += scale(6);
    place(dragText, side, y, wide, step), y += step;
    place(dragOne, side, y, wide, step), y += step;
    place(dragAll, side, y, wide, step), y += step + scale(6);
    place(boxText, side, y, scale(40), line);
    place(boxList, side + scale(48), y, wide - scale(48), scale(300)), y += line + scale(5);
    for (int i = 0; i < 4; i++) {
        int sx = side + i % 2 * wide / 2, sy = y + i / 2 * scale(26);
        place(sideText[i], sx, sy, scale(44), scale(23));
        place(sideBox[i], sx + scale(46), sy, scale(46), scale(23));
    }
    y += 2 * scale(26) + scale(4);
    place(fitButton, side + wide / 2 + scale(2), y, wide / 2 - scale(2), line + scale(1));

    int half = (width - 3 * gap) / 2, listing = scale(112);
    place(editText, gap, low, half - scale(160), line);
    place(undoButton, gap + half - scale(156), low, scale(76), line);
    place(removeButton, gap + half - scale(76), low, scale(76), line);
    place(editList, gap, low + line + scale(2), half, listing - line);
    int numbers = min(scale(195), half * 3 / 10);
    ListView_SetColumnWidth(editList, 1, numbers), ListView_SetColumnWidth(editList, 2, numbers);
    ListView_SetColumnWidth(editList, 0, half - 2 * numbers - GetSystemMetrics(SM_CXVSCROLL) - scale(6));
    place(conflictText, 2 * gap + half, low, half, line);
    place(conflicts, 2 * gap + half, low + line + scale(2), half, listing - line);
    int last = low + listing + scale(8);
    place(nameText, gap, last, scale(42), line);
    int tagsAt = gap + scale(44) + min(scale(300), width / 4) + gap, onAt = width - 2 * gap - scale(120) - scale(150);
    place(nameBox, gap + scale(44), last, tagsAt - 2 * gap - scale(44), line);
    place(tagText, tagsAt, last, scale(36), line);
    place(tagBox, tagsAt + scale(38), last, onAt - gap - scale(64) - tagsAt - scale(38), line);
    place(tagButton, onAt - gap - scale(60), last, scale(60), line + scale(1));
    place(onBox, onAt, last, scale(150), line);
    place(saveButton, width - gap - scale(120), last, scale(120), line + scale(2));
    place(note, gap, last + line + scale(8), width - 3 * gap - scale(120), line);
    place(revealButton, width - gap - scale(120), last + line + scale(8), scale(120), line + scale(1));
}

static void relayout(void) {
    RECT area;
    GetClientRect(window, &area);
    layout(area.right, area.bottom);
}

static void showPage(int index) {
    page = index;
    TabCtrl_SetCurSel(tabs, index);
    int common = index == 0 ? SW_SHOW : SW_HIDE, all = index == 1 ? SW_SHOW : SW_HIDE, view = index == 2 ? SW_SHOW : SW_HIDE;
    ShowWindow(hitList, common), ShowWindow(allHitsBox, common), ShowWindow(picture, common);
    ShowWindow(valueList, all), ShowWindow(valueText, all), ShowWindow(valueBox, all), ShowWindow(valueWas, all);
    HWND viewer[] = {canvas, backButton, poseBar, aheadButton, poseText, hint, stateBox, layerText, dragText, dragOne, dragAll, boxText, boxList, fitButton};
    for (size_t i = 0; i < sizeof viewer / sizeof *viewer; i++) ShowWindow(viewer[i], view);
    for (int i = 0; i < LAYERS; i++) ShowWindow(layerBox[i], view);
    for (int i = 0; i < 4; i++) ShowWindow(sideText[i], view), ShowWindow(sideBox[i], view);
    ShowWindow(onlyBox, index == 1 && *startName ? SW_SHOW : SW_HIDE);
    showSlots();
    showValues();
    listBoxes();
    InvalidateRect(bar, NULL, TRUE);
    relayout();
}

static BOOL readBox(HWND box, double *number) {
    wchar_t text[60], *end;
    GetWindowTextW(box, text, 60);
    for (wchar_t *at = text; *at; at++) if (*at == L',') *at = L'.';
    *number = wcstod(text, &end);
    BOOL some = end != text;
    while (*end == L' ') end++;
    return some && !*end && isfinite(*number) && fabs(*number) < 1e9;
}

/* A new number in one of the boxes; with the check box on, in every hit of the move. */
static void slotEdited(Slot *s, double number) {
    char key[300];
    const char *field = strrchr(s->key, ':');
    remember(s->key);
    setEdit(s->key, number);
    BOOL own = field && s - slots < GRID;
    for (int i = 0; own && allHits && i < hitCount; i++) {
        snprintf(key, sizeof key, "%s%s", hits[i].path, field);
        setEdit(key, number);
    }
    /* Falling reactions need a launch, and standing ones none. Shown in its box, so it can be changed. */
    for (int k = 0; own && k < 2; k++) {
        if (strcmp(field, k ? ":reaction.air" : ":reaction.gnd")) continue;
        for (int i = 0; i < hitCount; i++) {
            if (!allHits && i != hit) continue;
            snprintf(key, sizeof key, "%s%s", hits[i].path, k ? ":launch.air" : ":launch.gnd");
            double old, launch = present(key);
            if (!readKey(before, key, &old)) continue;
            BOOL bounce = number == 7 || (number >= 19 && number <= 21);
            double wanted = !leavesGround(number) ? k ? launch : 0 : bounce ? launch < 0 ? launch : -20 : launch > 0 ? launch : 15;
            if (!(isnan(wanted) && isnan(launch)) && wanted != launch && !(isnan(launch) && wanted == 0)) setEdit(key, wanted);
        }
        fillSlot(k ? 11 : 10, slots[k ? 11 : 10].key, &HIT_GRID[k ? 11 : 10]);
    }
}

/* The numbers of the edges come from the edits of their boxes. */
static BOOL isChanged(const Slot *s) {
    double now;
    if (s - slots < EDGE) return findEdit(s->key) != NULL;
    return s->usable && after && readKey(after, s->key, &now) && now != s->stock;
}

/* A number typed for a side of the chosen box. */
static void sideTyped(int index) {
    static const char *const keys[] = {"left", "right", "top", "bottom"};
    double number;
    RECT r;
    if (filling || !readBox(sideBox[index], &number) || number != floor(number) || fabs(number) > 100000) return;
    remember(keys[index]);
    restoreEdits(&typing);
    refreshAfter();
    planned = 0;
    if (!selectedBox(&r)) return;
    int by = (int)(index < 2 ? number : -number) - *sideOf(&r, SIDE_PARTS[index]);
    typedSide = index;
    if (by) planMove(SIDE_PARTS[index], index < 2 ? by : 0, index < 2 ? 0 : by);
    keepTyped(keys[index]);
    typedSide = -1;
}

static void slotTyped(int index) {
    Slot *s = &slots[index];
    double number;
    if (filling || !s->usable) return;
    BOOL blank = !GetWindowTextLengthW(s->edit), ok = readBox(s->edit, &number);
    if (blank) number = s->stock, ok = TRUE; /* an empty box brings the old number back */
    /* Only launch and knockback are fractions in the files as well. */
    const char *field = strrchr(s->key, ':');
    BOOL whole = !(field && (!strncmp(field, ":launch", 7) || !strncmp(field, ":push", 5) || !strcmp(field, ":meter")));
    if (ok && whole && !blank && number != floor(number)) ok = FALSE;
    s->wrong = !ok;
    if (ok) {
        if (index >= EDGE) moveHitEdge(index - EDGE, (int)number);
        else slotEdited(s, number);
        setText(s->was, isChanged(s) ? print(&moveArena, "was %s", isnan(s->stock) ? "none" : shown(s->stock)) : "");
        later();
    }
    InvalidateRect(s->edit, NULL, TRUE);
}

static LRESULT drawRow(NMLVCUSTOMDRAW *draw, int id) {
    int row = (int)draw->nmcd.dwItemSpec;
    switch (draw->nmcd.dwDrawStage) {
    case CDDS_PREPAINT: return CDRF_NOTIFYITEMDRAW;
    case CDDS_ITEMPREPAINT: return CDRF_NOTIFYSUBITEMDRAW;
    case CDDS_ITEMPREPAINT | CDDS_SUBITEM:
        draw->clrText = GetSysColor(COLOR_WINDOWTEXT);
        if (id == ID_EDITS && result.bad >= 0 && result.bad < editCount && row < rowCount && firstOnLine(result.bad) == rowEdit[row]) draw->clrText = RED;
        else if (id == ID_EDITS && draw->iSubItem == 2) draw->clrText = GREEN;
        else if (id == ID_VALUES && draw->iSubItem == 3) draw->clrText = GREEN;
        else if (id == ID_MOVES && draw->iSubItem) draw->clrText = GREY;
        return CDRF_NEWFONT;
    }
    return CDRF_DODEFAULT;
}

static LRESULT notified(NMHDR *head) {
    if (head->idFrom == ID_TABS && head->code == TCN_SELCHANGE) { showPage(TabCtrl_GetCurSel(tabs)); return 0; }
    if (head->code == NM_CUSTOMDRAW && head->idFrom >= ID_MOVES && head->idFrom <= ID_EDITS && head->idFrom != ID_TABS)
        return drawRow((NMLVCUSTOMDRAW *)head, (int)head->idFrom);
    if (head->idFrom == ID_VALUES && head->code == LVN_GETDISPINFOW) {
        LVITEMW *item = &((NMLVDISPINFOW *)head)->item;
        if (item->mask & LVIF_TEXT && item->iItem < valueCount) {
            const Value *v = &values.value[shownValues[item->iItem]];
            Wanted *w = item->iSubItem == 3 ? findEdit(v->path) : NULL;
            const char *text = item->iSubItem == 0 ? v->where : item->iSubItem == 1 ? v->text
                               : item->iSubItem == 2 ? shown(valueAt(before->data, v->at, v->form)) : w ? shown(w->value) : "";
            lstrcpynW(item->pszText, wide(text), item->cchTextMax);
        }
        return 0;
    }
    if (head->code == LVN_ITEMCHANGED) {
        NMLISTVIEW *change = (NMLISTVIEW *)head;
        BOOL chosen = change->uNewState & LVIS_SELECTED && !(change->uOldState & LVIS_SELECTED);
        if (!chosen) return 0;
        if (head->idFrom == ID_VALUES) showValue(change->iItem);
        else if (!filling && head->idFrom == ID_MOVES && change->iItem < shownCount) showMove(shownMoves[change->iItem]);
        else if (!filling && head->idFrom == ID_HITS && change->iItem < hitCount) {
            hit = change->iItem;
            showSlots();
            showValues();
            followHit();
        }
        return 0;
    }
    if (head->idFrom == ID_EDITS && head->code == NM_CLICK && ((NMITEMACTIVATE *)head)->iItem >= 0 && ((NMITEMACTIVATE *)head)->iItem < rowCount) {
        char key[300]; /* its own copy, as the list can change on the way */
        snprintf(key, sizeof key, "%s", edits[rowEdit[((NMITEMACTIVATE *)head)->iItem]].key);
        goTo(key);
        return 0;
    }
    if (head->idFrom == ID_EDITS && head->code == LVN_KEYDOWN && ((NMLVKEYDOWN *)head)->wVKey == VK_DELETE)
        SendMessageW(window, WM_COMMAND, ID_REMOVE, 0);
    return 0;
}

static void commanded(int id, int code) {
    double number;
    if (id >= ID_LAYER && id < ID_LAYER + LAYERS) {
        layerOn[id - ID_LAYER] = SendMessageW(layerBox[id - ID_LAYER], BM_GETCHECK, 0, 0) == BST_CHECKED;
        if (boxGroup >= 0 && !layerOn[LAYER_ATTACK + boxGroup]) selectBox(-1, -1); /* a hidden box cannot be dragged */
        redrawViews();
        return;
    }
    if (code == EN_SETFOCUS && ((id >= ID_SIDE && id < ID_SIDE + 4) || (id >= ID_SLOT && id < ID_SLOT + SLOTS) || id == ID_VALUE)) { beginTyping(); return; }
    if (id >= ID_SIDE && id < ID_SIDE + 4) { if (code == EN_CHANGE) sideTyped(id - ID_SIDE); return; }
    if (id >= ID_SLOT && id < ID_SLOT + SLOTS) { if (code == EN_CHANGE) slotTyped(id - ID_SLOT); return; }
    if (id >= ID_CHOICE && id < ID_CHOICE + GRID) {
        Slot *s = &slots[id - ID_CHOICE];
        if (code != CBN_SELCHANGE || filling || !s->usable) return;
        LRESULT chosen = SendMessageW(s->choice, CB_GETITEMDATA, SendMessageW(s->choice, CB_GETCURSEL, 0, 0), 0);
        *undoKey = 0;
        slotEdited(s, chosen == -1 ? s->stock : (double)chosen);
        later();
        return;
    }
    switch (id) {
    case ID_FIGHTER:
        if (code != CBN_SELCHANGE) return;
        {
            int index = (int)SendMessageW(fighterBox, CB_GETCURSEL, 0, 0);
            if (!mayDiscard()) {
                for (int i = 0; i < FIGHTER_COUNT; i++) if (!strcmp(FIGHTERS[i].key, fighter)) SendMessageW(fighterBox, CB_SETCURSEL, i, 0);
                return;
            }
            startOver();
            if (openFighter(FIGHTERS[index].key)) openStart("");
        }
        relayout();
        return;
    case ID_START:
        if (code != CBN_SELCHANGE) return;
        {
            int row = (int)SendMessageW(startBox, CB_GETCURSEL, 0, 0);
            const char *name = "";
            for (int i = 0; i < library.patchCount && row > 0; i++)
                if (strncmp(library.patch[i]->name, "system.", 7) && !--row) name = library.patch[i]->name;
            char keep[128];
            snprintf(keep, sizeof keep, "%s", startName);
            if (!strcmp(name, startName)) return;
            if (!mayDiscard()) { openStart(keep); return; }
            startOver();
            if (!openStart(name)) openStart(keep);
        }
        showPage(*startName ? page : 0);
        return;
    case ID_OPEN: if (mayDiscard()) { choosePatch(); relayout(); } return;
    case ID_NEW:
        if (!mayDiscard()) return;
        startOver();
        if (openFighter(fighter)) openStart("");
        relayout();
        return;
    case ID_FIND: if (code == EN_CHANGE && before && !filling) showMoves(); return;
    case ID_SHOW: if (code == CBN_SELCHANGE) showMoves(); return;
    case ID_ALL_HITS: allHits = SendMessageW(allHitsBox, BM_GETCHECK, 0, 0) == BST_CHECKED; return;
    case ID_ONLY: showValues(); return;
    case ID_VALUE:
        if (code != EN_CHANGE || filling || value < 0) return;
        {
            const Value *v = &values.value[shownValues[value]];
            double old = valueAt(before->data, v->at, v->form);
            if (!GetWindowTextLengthW(valueBox)) number = old;
            else if (!readBox(valueBox, &number)) return;
            remember(v->path);
            setEdit(v->path, number);
            setText(valueWas, findEdit(v->path) ? print(&valueArena, "was %s", shown(old)) : "");
            ListView_RedrawItems(valueList, value, value);
            later();
        }
        return;
    case ID_REMOVE:
        {
            int row = ListView_GetNextItem(editList, -1, LVNI_SELECTED);
            if (row < 0 || row >= rowCount) return;
            remember(NULL);
            for (int first = rowEdit[row], i = editCount - 1; i >= first; i--) if (sameLine(i, first)) dropEdit(i);
            compute();
            showSlots();
            showBoxNumbers();
            if (value >= 0) showValue(value);
        }
        return;
    case ID_UNDO: undo(); return;
    case ID_BAR: if (code == STN_CLICKED) barClicked(); return;
    case ID_PICTURE: if (code == STN_CLICKED && poseCount) showPage(2); return;
    case ID_BACK: showPose(pose - 1); return;
    case ID_AHEAD: showPose(pose + 1); return;
    case ID_FIT: zoom = 1, panX = panY = 0, redrawViews(); return;
    case ID_DRAG_ONE: case ID_DRAG_ALL:
        wholeHit = id == ID_DRAG_ALL;
        showBoxNumbers();
        redrawViews();
        return;
    case ID_BOX:
        if (code != CBN_SELCHANGE || filling) return;
        {
            int box = (int)SendMessageW(boxList, CB_GETITEMDATA, SendMessageW(boxList, CB_GETCURSEL, 0, 0), 0);
            if (box < 0) { selectBox(-1, -1); return; }
            layerOn[LAYER_ATTACK + (box >> 16)] = TRUE;
            SendMessageW(layerBox[LAYER_ATTACK + (box >> 16)], BM_SETCHECK, BST_CHECKED, 0);
            selectBox(box >> 16, box & 0xFFFF);
        }
        return;
    case ID_STATE:
        if (code != CBN_SELCHANGE || filling) return;
        {
            int row = (int)SendMessageW(stateBox, CB_GETCURSEL, 0, 0);
            if (row >= 0 && row < viewCount) viewState(views[row].table, views[row].state);
        }
        return;
    case ID_TAGS: if (code == EN_CHANGE && !filling) dirty = TRUE; return;
    case ID_PICK: pickTag(); return;
    case ID_SAVE: savePatch(); return;
    case ID_REVEAL:
        {
            wchar_t line[1100];
            swprintf(line, 1100, L"/select,\"%ls\"", saved);
            ShellExecuteW(window, NULL, L"explorer.exe", line, NULL, SW_SHOWNORMAL);
        }
        return;
    }
}

static LRESULT CALLBACK handle(HWND self, UINT type, WPARAM w, LPARAM l) {
    switch (type) {
    case WM_CREATE: window = self; create(); return 0;
    case WM_SIZE:
        layout(LOWORD(l), HIWORD(l));
        RedrawWindow(self, NULL, NULL, RDW_ERASE | RDW_INVALIDATE | RDW_ALLCHILDREN);
        return 0;
    case WM_GETMINMAXINFO:
        ((MINMAXINFO *)l)->ptMinTrackSize.x = scale(960);
        ((MINMAXINFO *)l)->ptMinTrackSize.y = scale(700);
        return 0;
    case WM_TIMER: compute(); return 0;
    case WM_DRAWITEM:
        {
            DRAWITEMSTRUCT *draw = (DRAWITEMSTRUCT *)l;
            int width = draw->rcItem.right, height = draw->rcItem.bottom;
            HDC memory = CreateCompatibleDC(draw->hDC);
            HBITMAP canvas = CreateCompatibleBitmap(draw->hDC, max(1, width), max(1, height));
            HGDIOBJ old = SelectObject(memory, canvas);
            if (draw->hwndItem == bar) drawBar(memory, draw->rcItem); else drawPicture(memory, draw->rcItem);
            BitBlt(draw->hDC, 0, 0, width, height, memory, 0, 0, SRCCOPY);
            SelectObject(memory, old);
            DeleteObject(canvas);
            DeleteDC(memory);
        }
        return TRUE;
    case WM_HSCROLL: if ((HWND)l == poseBar) showPose((int)SendMessageW(poseBar, TBM_GETPOS, 0, 0)); return 0;
    case WM_CTLCOLOREDIT:
        for (int i = 0; i < 4; i++)
            if ((HWND)l == sideBox[i]) {
                BOOL moved = FALSE;
                if (boxGroup >= 0 && poseCount) {
                    RECT was = boxOf(before, poses[pose].sprite, boxGroup, boxIndex), now = presentBox(poses[pose].sprite, boxGroup, boxIndex);
                    moved = *sideOf(&was, SIDE_PARTS[i]) != *sideOf(&now, SIDE_PARTS[i]);
                }
                SetTextColor((HDC)w, moved ? GREEN : GetSysColor(COLOR_WINDOWTEXT));
                SetBkColor((HDC)w, GetSysColor(COLOR_WINDOW));
                return (LRESULT)GetSysColorBrush(COLOR_WINDOW);
            }
        for (int i = 0; i < SLOTS; i++)
            if ((HWND)l == slots[i].edit) {
                SetTextColor((HDC)w, slots[i].wrong ? RED : isChanged(&slots[i]) ? GREEN : GetSysColor(COLOR_WINDOWTEXT));
                SetBkColor((HDC)w, GetSysColor(COLOR_WINDOW));
                return (LRESULT)GetSysColorBrush(COLOR_WINDOW);
            }
        break;
    case WM_CTLCOLORSTATIC:
        if ((HWND)l == conflicts) {
            SetTextColor((HDC)w, result.problem || result.clashCount ? RED : GetSysColor(COLOR_WINDOWTEXT));
            SetBkColor((HDC)w, GetSysColor(COLOR_WINDOW));
            return (LRESULT)GetSysColorBrush(COLOR_WINDOW);
        }
        for (int i = 0; i < SLOTS; i++) if ((HWND)l == slots[i].was) SetTextColor((HDC)w, GREY);
        if ((HWND)l == hint) SetTextColor((HDC)w, GREY);
        if ((HWND)l == note) SetTextColor((HDC)w, GREEN);
        SetBkColor((HDC)w, GetSysColor(COLOR_BTNFACE));
        return (LRESULT)GetSysColorBrush(COLOR_BTNFACE);
    case WM_NOTIFY: return notified((NMHDR *)l);
    case WM_COMMAND: commanded(LOWORD(w), HIWORD(w)); return 0;
    case WM_CLOSE: if (mayDiscard()) DestroyWindow(self); return 0;
    case WM_DESTROY: PostQuitMessage(0); return 0;
    }
    return DefWindowProcW(self, type, w, l);
}

/* --- finding the game --- */

static BOOL isFile(const char *path) { return GetFileAttributesW(widePath(path)) != INVALID_FILE_ATTRIBUTES; }

/* The game needs data01, and a mod with a patches folder. */
static BOOL useGame(const char *folder, const char *mod) {
    char path[2100];
    snprintf(path, sizeof path, "%s\\data01\\characters-foits.gfs", folder);
    if (!isFile(path)) return FALSE;
    if (mod) snprintf(path, sizeof path, "%s\\patches", mod);
    else snprintf(path, sizeof path, "%s\\mods\\SkugMoves\\patches", folder);
    if (strlen(path) >= sizeof patchFolder || !isFile(path)) return FALSE;
    snprintf(gameFolder, sizeof gameFolder, "%s", folder);
    snprintf(patchFolder, sizeof patchFolder, "%s", path);
    return TRUE;
}

static BOOL findGame(void) {
    int count;
    char folder[1024], mod[1024];
    wchar_t own[1024], **arguments = CommandLineToArgvW(GetCommandLineW(), &count);
    if (arguments && count > 1) {
        narrow(folder, sizeof folder, arguments[1]);
        if (useGame(folder, NULL)) return TRUE;
    }
    /* The mod's own folder is the one the program is in, whatever the mod is called. */
    GetModuleFileNameW(NULL, own, 1024);
    narrow(folder, sizeof folder, own);
    for (int up = 0; up < 3; up++) {
        char *slash = strrchr(folder, '\\');
        if (!slash) break;
        *slash = 0;
        if (!up) snprintf(mod, sizeof mod, "%s", folder);
    }
    if (useGame(folder, mod)) return TRUE;
    for (;;) {
        BROWSEINFOW ask = {0};
        ask.lpszTitle = L"Choose the Skullgirls folder that has the SkugMoves mod in it.";
        ask.ulFlags = BIF_RETURNONLYFSDIRS | BIF_NEWDIALOGSTYLE | BIF_NONEWFOLDERBUTTON;
        LPITEMIDLIST chosen = SHBrowseForFolderW(&ask);
        if (!chosen) return FALSE;
        BOOL ok = SHGetPathFromIDListW(chosen, own);
        CoTaskMemFree(chosen);
        narrow(folder, sizeof folder, own);
        if (ok && useGame(folder, NULL)) return TRUE;
        if (MessageBoxW(NULL, L"This folder has no data01\\characters-foits.gfs, or no mods\\SkugMoves\\patches.", L"Patch maker", MB_RETRYCANCEL | MB_ICONWARNING) != IDRETRY)
            return FALSE;
    }
}

int WINAPI wWinMain(HINSTANCE instance, HINSTANCE previous, PWSTR line, int show) {
    (void)previous, (void)line;
    CoInitialize(NULL);
    INITCOMMONCONTROLSEX controls = {sizeof controls, ICC_LISTVIEW_CLASSES | ICC_TAB_CLASSES | ICC_BAR_CLASSES | ICC_STANDARD_CLASSES};
    InitCommonControlsEx(&controls);
    if (!findGame()) return 1;
    HDC screen = GetDC(NULL);
    dpi = GetDeviceCaps(screen, LOGPIXELSX);
    ReleaseDC(NULL, screen);
    WNDCLASSW type = {0};
    type.lpfnWndProc = handle;
    type.hInstance = instance;
    type.hCursor = LoadCursorW(NULL, (LPCWSTR)IDC_ARROW);
    type.hIcon = LoadIconW(NULL, (LPCWSTR)IDI_APPLICATION);
    type.hbrBackground = GetSysColorBrush(COLOR_BTNFACE);
    type.lpszClassName = L"SkugPatchMaker";
    RegisterClassW(&type);
    WNDCLASSW view = {0};
    view.style = CS_HREDRAW | CS_VREDRAW;
    view.lpfnWndProc = canvasHandle;
    view.hInstance = instance;
    view.lpszClassName = L"SkugPatchCanvas";
    RegisterClassW(&view);
    RECT area;
    SystemParametersInfoW(SPI_GETWORKAREA, 0, &area, 0);
    int width = min(scale(1200), area.right - area.left), height = min(scale(900), area.bottom - area.top);
    result.bad = -1;
    HWND made = CreateWindowExW(WS_EX_CONTROLPARENT, type.lpszClassName, L"SkugMoves patch maker", WS_OVERLAPPEDWINDOW | WS_CLIPCHILDREN,
                                area.left + (area.right - area.left - width) / 2, area.top + (area.bottom - area.top - height) / 2, width, height,
                                NULL, NULL, instance, NULL);
    if (!made) return 1;
    showPage(0);
    if (!openFighter("filia") || !openStart("")) return 1;
    relayout();
    ShowWindow(made, show);
    MSG message;
    while (GetMessageW(&message, NULL, 0, 0) > 0) {
        /* Ctrl+Z takes back changes, except in the boxes for text; Escape would never reach the canvas. */
        if (message.message == WM_KEYDOWN && message.wParam == 'Z' && GetKeyState(VK_CONTROL) < 0 && message.hwnd != nameBox && message.hwnd != tagBox
            && message.hwnd != findBox && !drag.on) { undo(); continue; }
        if (message.message == WM_KEYDOWN && message.wParam == VK_ESCAPE && message.hwnd == canvas) { DispatchMessageW(&message); continue; }
        if (!IsDialogMessageW(made, &message)) TranslateMessage(&message), DispatchMessageW(&message);
    }
    return 0;
}
