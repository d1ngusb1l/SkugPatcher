/* Reads a fighter file (.foit, version 9) for the patch maker. Plain C, no Windows calls.

   The layout is described in the project's foit value map. Every value keeps its place in the
   file, because a patch is a list of places and new bytes. Reading stops with ``bad`` set at the
   first thing that does not fit, so a file of another game version is refused and not misread. */
#ifndef FOIT_H
#define FOIT_H

#include <math.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef unsigned char byte;

/* --- memory that is freed all at once --- */

typedef struct Block { struct Block *next; size_t used, size; } Block;
typedef struct { Block *first; } Arena;

static void *take(Arena *arena, size_t size) {
    size = (size + 15) & ~(size_t)15;
    if (!arena->first || arena->first->used + size > arena->first->size) {
        size_t room = size > 1 << 20 ? size : 1 << 20;
        Block *made = calloc(1, sizeof(Block) + 16 + room);
        if (!made) abort();
        made->size = room;
        made->next = arena->first;
        arena->first = made;
    }
    char *start = (char *)(((uintptr_t)(arena->first + 1) + 15) & ~(uintptr_t)15);
    void *out = start + arena->first->used;
    arena->first->used += size;
    return out;
}

static void release(Arena *arena) {
    while (arena->first) {
        Block *next = arena->first->next;
        free(arena->first);
        arena->first = next;
    }
}

/* Makes room for one more element of a list that lives in an arena. */
static void *grow(Arena *arena, void *list, int count, size_t each) {
    if (count & (count - 1)) return list;
    void *made = take(arena, (count ? count * 2 : 1) * each);
    if (count) memcpy(made, list, count * each);
    return made;
}

static char *print(Arena *arena, const char *format, ...) {
    va_list list, again;
    va_start(list, format);
    va_copy(again, list);
    int size = vsnprintf(NULL, 0, format, list);
    char *out = take(arena, size + 1);
    vsnprintf(out, size + 1, format, again);
    va_end(list);
    va_end(again);
    return out;
}

/* --- the parts of a fighter file --- */

typedef struct { byte kind, size; int at; uint32_t raw; } Operand;
typedef struct { int at; byte flags, op; Operand side[3]; } Line; /* a, b and where the result goes */
typedef struct { int at, end, count; Line *line; } Script;        /* at is 0 without a script */
typedef struct { byte directions[3], flags; int hold; Script tests; byte buttons[15]; } Step;
typedef struct { int at, count; Step *step; } Condition;
typedef struct { int at; byte flags; Script slot[4]; } Hit;
typedef struct { int at, child; Script script; } Spawn;
typedef struct {
    int at, ticksAt; /* where the stored ticks are, or where they would go */
    byte header[3];
    int ticks, spawnCount;
    Script script;
    Condition condition;
    Hit *hit;
    Spawn *spawn;
} Part;
typedef struct { int sprite[3], partCount; Part *part; } Frame;
typedef struct { int target; Condition condition; } Exit;
typedef struct {
    const char *name;
    int id, at, exitAt, end, next, frameCount, tickCount, exitCount, tagCount;
    Frame *frame;
    Part *tick;
    Script entry;
    Exit *exit;
    uint32_t *tag;
} State;
typedef struct Table {
    const char *name, *prefix; /* "" or "#3/" */
    int defaults, stateCount, childCount;
    State *state;
    struct Table **child;
} Table;
typedef struct { int at, box[3], count[3]; } Sprite; /* box: the place of the first box of each group */
typedef struct {
    const byte *data;
    int size, pos, bad, spriteCount, wordCount, tableCount;
    Sprite *sprite;
    int *word; /* places of the numbers that say where a child's data starts */
    Table *root, **table;
    Arena arena;
} Foit;

enum { FRONT_TICKS = 1, ENDS_HIT = 8, HAS_SCRIPT = 128 };
enum { BLOCKED = 7, HITPAUSE = 52, HITSTUN = 53, SKIPPED = 58, PHYSICSTYPE = 59, ANIMHINT = 93, XVEL = 158, YVEL = 159 };

static uint32_t get(const byte *data, int at, int size) {
    uint32_t value = 0;
    for (int i = 0; i < size; i++) value |= (uint32_t)data[at + i] << 8 * i;
    return value;
}
static float asFloat(uint32_t bits) { float value; memcpy(&value, &bits, 4); return value; }
static uint32_t asBits(float value) { uint32_t bits; memcpy(&bits, &value, 4); return bits; }

static uint32_t next(Foit *f, int size) {
    if (f->bad || f->pos > f->size - size) { f->bad = 1; return 0; }
    f->pos += size;
    return get(f->data, f->pos - size, size);
}
static void skip(Foit *f, int size) {
    if (f->bad || size < 0 || f->pos > f->size - size) f->bad = 1;
    else f->pos += size;
}
static const char *readName(Foit *f) {
    int size = next(f, 1), at = f->pos;
    skip(f, size);
    char *out = take(&f->arena, size + 1);
    if (!f->bad) memcpy(out, f->data + at, size);
    return out;
}

static Script readScript(Foit *f) {
    Script s = {f->pos, 0, 0, NULL};
    for (int more = 1; more && !f->bad;) {
        s.line = grow(&f->arena, s.line, s.count, sizeof(Line));
        Line *l = &s.line[s.count++];
        l->at = f->pos;
        for (int i = 0; i < 3; i++) l->side[i].kind = next(f, 1);
        l->flags = next(f, 1);
        l->op = next(f, 1);
        for (int i = 0; i < 3; i++) {
            Operand *o = &l->side[i];
            o->size = o->kind & 1 ? 1 : 4;
            o->at = f->pos;
            o->raw = next(f, o->size);
        }
        more = l->flags & 2;
    }
    s.end = f->pos;
    return s;
}

static Condition readCondition(Foit *f) {
    Condition c = {f->pos, 0, NULL};
    skip(f, 4);
    int count = next(f, 2), flags = next(f, 1);
    c.count = count + (flags & 2 ? 1 : 0);
    if (c.count > f->size - f->pos) f->bad = 1;
    if (f->bad) return c;
    c.step = take(&f->arena, c.count * sizeof(Step));
    for (int i = 0; i < c.count && !f->bad; i++) {
        Step *s = &c.step[i];
        for (int d = 0; d < 3; d++) s->directions[d] = next(f, 1);
        s->hold = next(f, 2);
        s->flags = next(f, 1);
        if (s->flags & 2) s->tests = readScript(f);
        for (int b = 0; b < 15; b++) s->buttons[b] = next(f, 1);
    }
    return c;
}

static Part *readParts(Foit *f, int *count) {
    Part *parts = NULL;
    Condition condition = {0};
    for (*count = 0; !f->bad;) {
        parts = grow(&f->arena, parts, *count, sizeof(Part));
        Part *p = &parts[(*count)++];
        memset(p, 0, sizeof *p);
        p->condition = condition;
        p->at = f->pos;
        for (int i = 0; i < 3; i++) p->header[i] = next(f, 1);
        if (p->header[2] & HAS_SCRIPT) p->script = readScript(f);
        p->ticksAt = f->pos;
        p->ticks = p->header[0] & FRONT_TICKS ? (int)next(f, 2) : 1;
        if (p->header[2] & 64) skip(f, 1);
        int holds = next(f, 1);
        if (holds & ~7) f->bad = 1;
        if (holds & 1 && !f->bad) {
            Hit *h = p->hit = take(&f->arena, sizeof(Hit));
            h->at = f->pos;
            skip(f, 27);
            h->flags = next(f, 1);
            skip(f, 1);
            for (int i = 0; i < 4; i++)
                if (h->flags & 1 << i) h->slot[i] = readScript(f);
            if (h->flags & 16) skip(f, 2);
        }
        for (int more = holds & 2; more && !f->bad;) {
            p->spawn = grow(&f->arena, p->spawn, p->spawnCount, sizeof(Spawn));
            Spawn *s = &p->spawn[p->spawnCount++];
            memset(s, 0, sizeof *s);
            s->at = f->pos;
            s->child = next(f, 2);
            skip(f, 8);
            if (next(f, 1) & 2) s->script = readScript(f);
            more = next(f, 1);
        }
        if (holds & 4) skip(f, 4 * next(f, 1));
        if (!next(f, 1)) break;
        condition = readCondition(f);
    }
    return parts;
}

static Table *readTable(Foit *f, const char *prefix, int depth) {
    Table *t = take(&f->arena, sizeof(Table));
    t->prefix = prefix;
    t->name = "";
    f->table = grow(&f->arena, f->table, f->tableCount, sizeof(Table *));
    f->table[f->tableCount++] = t;
    skip(f, 1);
    t->stateCount = next(f, 2);
    t->state = take(&f->arena, (t->stateCount + 1) * sizeof(State));
    for (int i = 0; i < t->stateCount && !f->bad; i++) {
        State *s = &t->state[i];
        s->id = i;
        s->at = f->pos;
        int flags = next(f, 1);
        if (flags & ~15) f->bad = 1;
        if (flags & 12) skip(f, 4);
        skip(f, 1);
        if (flags & 2) {
            s->tagCount = next(f, 1);
            s->tag = take(&f->arena, 4 * s->tagCount);
            for (int g = 0; g < s->tagCount; g++) s->tag[g] = next(f, 4);
        }
        s->exitCount = next(f, 2);
        s->next = next(f, 2);
        s->frameCount = next(f, 2);
        s->frame = take(&f->arena, s->frameCount * sizeof(Frame));
        for (int k = 0; k < s->frameCount && !f->bad; k++) {
            for (int n = 0; n < 3; n++) s->frame[k].sprite[n] = next(f, 2);
            s->frame[k].part = readParts(f, &s->frame[k].partCount);
        }
        if (next(f, 1)) {
            Condition condition = readCondition(f);
            s->tick = readParts(f, &s->tickCount);
            if (s->tick) s->tick[0].condition = condition;
        }
        if (next(f, 1)) s->entry = readScript(f);
        s->exitAt = f->pos;
        s->exit = take(&f->arena, s->exitCount * sizeof(Exit));
        for (int e = 0; e < s->exitCount && !f->bad; e++) {
            s->exit[e].target = next(f, 2);
            s->exit[e].condition = readCondition(f);
        }
        s->end = f->pos;
    }
    skip(f, 4);
    if (next(f, 1)) skip(f, 2);
    skip(f, 18);
    int children = next(f, 4);
    if (depth > 8 || children > 4096) f->bad = 1;
    for (int c = 0; c < children && !f->bad; c++) {
        f->word = grow(&f->arena, f->word, f->wordCount, sizeof(int));
        f->word[f->wordCount++] = f->pos;
        int data = next(f, 4);
        if (next(f, 4) != 0x4E535256 || next(f, 4) != 9 || data < f->pos || data > f->size) f->bad = 1;
        if (f->bad) break;
        f->pos = data;
        const char *name = readName(f);
        skip(f, 4);
        if (next(f, 1)) f->bad = 1;
        skip(f, 5 * next(f, 1));
        int defaults = f->pos;
        skip(f, 177 * 4);
        int scripts = next(f, 1);
        for (int bit = 1; bit < 8; bit <<= 1)
            if (scripts & bit) readScript(f);
        if (next(f, 1)) f->bad = 1;
        Table *child = readTable(f, print(&f->arena, "%s#%d/", prefix, c), depth + 1);
        child->name = name;
        child->defaults = defaults;
        t->child = grow(&f->arena, t->child, t->childCount, sizeof(Table *));
        t->child[t->childCount++] = child;
    }
    for (int i = 0; i < t->stateCount && !f->bad; i++) {
        t->state[i].name = readName(f);
        if (!*t->state[i].name) t->state[i].name = print(&f->arena, "@%d", i);
    }
    return t;
}

/* Reads the sprite table that starts at ``at``, then everything after it. */
static int readFrom(Foit *f, int at) {
    f->bad = f->spriteCount = f->wordCount = f->tableCount = 0;
    f->pos = at;
    int count = next(f, 4);
    if (count <= 0 || count >= 20000 || count > (f->size - at) / 57) return 0;
    f->sprite = take(&f->arena, count * sizeof(Sprite));
    for (int i = 0; i < count && !f->bad; i++) {
        f->sprite[i].at = f->pos;
        skip(f, 9);
        skip(f, 12 * next(f, 1));
        for (int layers = next(f, 1); layers && !f->bad; layers &= layers - 1) {
            int total = next(f, 2), columns = next(f, 2), rows = next(f, 2);
            skip(f, 2);
            int flags = next(f, 1);
            if (total != columns * rows || (flags & 40) != 40) f->bad = 1;
            skip(f, (flags & 4 ? 8 : 0) + (flags & 16 ? (total + 7) / 8 : 0) + 16);
        }
        skip(f, 40);
        for (int g = 0; g < 3; g++) {
            f->sprite[i].count[g] = next(f, 2);
            f->sprite[i].box[g] = f->pos;
            skip(f, 16 * f->sprite[i].count[g]);
        }
    }
    f->spriteCount = count;
    if (f->bad) return 0;
    f->root = readTable(f, "", 0);
    f->root->defaults = at - 2 - 177 * 4;
    return !f->bad && f->pos == f->size && f->root->defaults > 12 && !f->data[at - 2] && f->data[at - 1] == 1;
}

/* Returns whether the file could be read to its last byte. ``data`` has to stay where it is. */
static int openFoit(Foit *f, const byte *data, int size) {
    memset(f, 0, sizeof *f);
    f->data = data;
    f->size = size;
    if (size < 64 || memcmp(data + 4, "VRSN\x09\0\0\0", 8)) return 0;
    for (int start = 5; start < 300011 && start < size - 41; start++) {
        if (data[start - 5] != 1 || data[start + 9] || !(data[start + 10] & 1)) continue;
        if (readFrom(f, start - 4)) return 1;
        release(&f->arena);
        f->sprite = NULL, f->word = NULL, f->table = NULL, f->root = NULL;
    }
    f->bad = 1;
    return 0;
}

/* --- names and readable lines --- */

static uint32_t nameHash(const char *text) {
    uint32_t value = 5381;
    for (; *text; text++) value = value * 33 ^ (byte)(*text >= 'a' && *text <= 'z' ? *text - 32 : *text);
    return value;
}

static int hasTag(const State *s, const char *name) {
    uint32_t wanted = nameHash(name);
    for (int i = 0; i < s->tagCount; i++)
        if (s->tag[i] == wanted) return 1;
    return 0;
}

static const char *const VARIABLES[177] = {
    "FRAMESINSTATE", "NUMHITS", "NUMBLOCKS", "NUMTOUCHES", "HITTYPE", "ONGROUND", "GOTHIT", "BLOCKED", "ENEMYATTACKING",
    "THROWING", "THROWN", "MYCOMBOCOUNT", "THEIRCOMBOCOUNT", "TOUCHSCREENLR", "TOUCHSCREENUD", "CAMEDGEL", "CAMEDGER",
    "CAMEDGEU", "CAMEDGED", "WALLSTOPDELTA", "ENEMYAHEAD", "LastHitCannotKill", "INFINITEFOUND", "FACINGTOENEMY",
    "FACINGTOATTACKER", "PLAYERNUM", "TEAMPOS", "ISPOINT", "ASSISTOK", "ASSISTCALLXOFFSET", "ROUNDOVER", "POINTX", "POINTY",
    "POINTFACING", "POINTASSISTLOCK", "SPUN", "UNDIZZYFALLOFFTIMER", "DEBUG1", "TOTALSTUN", "STATENUM", "PREVSTATENUM",
    "PREVVISIBLESTATENUM", "ARMORCANCELTIME", "DISALLOWTAGS", "HIGHLOWUNBLKTIMER", "TETHERPT", "PALFXSELF2RATE", "MYNAME",
    "POINTNAME", "PREVPOINTNAME", "ENEMYNAME", "ATTACKERNAME", "HITPAUSE", "HITSTUN", "WEIGHT", "FRICTION", "FACINGDIR",
    "TETHEREDTO", "SKIPPED", "PHYSICSTYPE", "BLOCKTYPE", "INVINCIBLE", "SPRITESTATE", "CAMSHAKE", "LIFEBAR", "REDLIFE",
    "SUPERBAR", "EXTRADAMAGE", "DAMAGEMULT", "ASSISTDMGMOD", "WASCH", "SUPERFLASH", "SUPERSHADOWS", "PALFXSELF",
    "PALFXSELFTIME", "PALFXSELF2", "PALFXSELF2TIME", "PALFXHIT", "PALFXHITTIME", "PALFXSTATUS", "FX32", "FX32FRAME",
    "FX32BLEND", "DAMAGESCALE", "DAMAGE", "v85", "CHIPDAMAGE", "STUNDAMAGE", "BASESTUN", "METERGAIN", "NOCOUNTERS", "AIRHINT",
    "BASEMETERGAIN", "ANIMHINT", "WASHITBYASSIST", "PUSHBACKTIME", "PUSHBACK", "PUSHBACKDELTA", "PUSHBACKALWAYS", "LIGHTR",
    "LIGHTG", "LIGHTB", "LIGHTI", "LIGHTRAD", "LIGHTX", "LIGHTY", "LIGHTZ", "FAKESPARK", "FAKESPARKX", "FAKESPARKY",
    "FAKESPARKSOUND", "THROW", "THROWX", "THROWY", "THROWPT", "THROWADDHITS", "THROWADDDMG", "THROWCAMXPCT", "THROWCAMYPCT",
    "THROWFATAL", "THROWFINALIZE", "BEAMSTRETCH", "ARTROTATION", "ARMORHITS", "JUMPSLEFT", "DASHESLEFT", "NORMALJUMP",
    "CHAINLV", "AIRDASHLOCKOUT", "THROWTECHTIME", "THROWUNBLKFIXTIMER", "COMBOSTARTEDATMAXUNDIZZY", "COUNTERHIT", "CANCELOK",
    "DHCNUM", "DOPOSE", "IPSSTAGE", "DHCINFOTIMER", "PBGCTIMER", "USEALTFRAMES", "HOLDTIMER", "INPUTLAG", "EXTRAGRDOFFSET",
    "INTERACT", "ISPROJECTILE", "ISBIGCHARACTER", "MODIFIERMOTIONAGE", "TAGTO", "TAGINFO", "ASSISTLOCKNOW", "ASSISTREADY",
    "PLAYASSISTMOTION", "SOUNDSLOT", "PALETTEOPTIONSET", "LINECOLORR", "LINECOLORG", "LINECOLORB", "LINECOLORMIX", "XVEL",
    "YVEL", "XPOS", "YPOS", "SOLIDFLOOR", "SOLIDWALLS", "XSCALE", "YSCALE", "ALPHA", "MAXREPEATS", "SLOT0", "SLOT1", "SLOT2",
    "SLOT3", "SLOT4", "SLOT5", "SLOT6", "SLOT7", "SLOT8"};

static void operandText(char *to, size_t size, const Operand *o) {
    int whose = o->kind & 0xD8;
    const char *who = whose == 8 ? "owner." : whose == 16 ? "enemy." : whose == 24 ? "point." : whose == 64 ? "victim."
                      : whose == 72 ? "owner.victim." : whose == 128 ? "attacker." : whose == 144 ? "parent." : "";
    float value = asFloat(o->raw);
    if (o->kind & 1 && o->kind & 2) snprintf(to, size, "global%u", o->raw);
    else if (o->kind & 1 && o->raw < 177) snprintf(to, size, "%s%s", who, VARIABLES[o->raw]);
    else if (o->kind & 1) snprintf(to, size, "%sv%u", who, o->raw);
    else if ((o->kind & 0x24) == 0x24) snprintf(to, size, "name %08x", o->raw);
    else if (o->kind & 0x20) snprintf(to, size, "%sFLAG%g", who, value);
    else if (o->kind & 4) snprintf(to, size, "random(%g)", value);
    else snprintf(to, size, "%g", value);
}

/* One line of a script in words: a and b are the inputs, d is where the result goes. */
static void lineText(char *to, size_t size, const Line *l) {
    static const char *const sets[] = {
        [1] = "d = a", [2] = "d = a + b", [3] = "d = a - b", [4] = "d = a * b", [5] = "d = a / b", [6] = "d = abs(a)",
        [7] = "d = int(a)", [8] = "d = start value of a", [9] = "d = sin(a)", [10] = "d = cos(a)", [11] = "d = max(a, b)",
        [12] = "d = min(a, b)", [13] = "d = atan2(b, a)", [14] = "if b != 0: d = a", [15] = "if b == 0: d = a",
        [28] = "d = a | b", [29] = "d = a & b", [30] = "d = a % b", [31] = "d = sqrt(a)", [34] = "d = a ** b",
        [35] = "d = (a == b)", [36] = "d = (a != b)", [37] = "d = (a < b)"};
    static const char *const tests[] = {[16] = "a < d", [17] = "a > d", [18] = "a == d", [19] = "a >= d", [20] = "a <= d",
                                        [21] = "a != d", [22] = "a is d", [23] = "a is not d", [24] = "always"};
    int test = l->flags & 1;
    const char *form = test ? l->op < sizeof tests / sizeof *tests ? tests[l->op] : NULL
                            : l->op < sizeof sets / sizeof *sets ? sets[l->op] : NULL;
    char side[3][64];
    for (int i = 0; i < 3; i++) operandText(side[i], sizeof side[i], &l->side[i]);
    if (!form) {
        if (test) snprintf(to, size, "test %d: %s, %s", l->op, side[0], side[2]);
        else snprintf(to, size, "%s = operation %d of %s, %s", side[2], l->op, side[0], side[1]);
        return;
    }
    size_t used = 0;
    *to = 0;
    for (const char *at = form; *at && used + 1 < size; at++) {
        /* A single letter stands for a side; every other letter is part of a word. */
        int alone = (at == form || !((at[-1] | 32) >= 'a' && (at[-1] | 32) <= 'z')) && !((at[1] | 32) >= 'a' && (at[1] | 32) <= 'z');
        if (*at >= 'a' && *at <= 'd' && *at != 'c' && alone) {
            const char *text = side[*at == 'a' ? 0 : *at == 'b' ? 1 : 2];
            used += snprintf(to + used, size - used, "%s", text);
        } else {
            to[used++] = *at;
            to[used] = 0;
        }
    }
}

/* --- every number that can be edited, with the same paths as foit.py --- */

typedef struct { const char *path, *where, *text; int at; char form; } Value; /* form: B, H, i or f */
typedef struct { Arena *arena; Value *value; int count; } Values;

static double valueAt(const byte *data, int at, char form) {
    uint32_t raw = get(data, at, form == 'B' ? 1 : form == 'H' ? 2 : 4);
    return form == 'f' ? asFloat(raw) : form == 'i' ? (double)(int32_t)raw : raw;
}
static int formSize(char form) { return form == 'B' ? 1 : form == 'H' ? 2 : 4; }

static const struct { const char *name; int at; char form; } HIT_FIELDS[] = {
    {"hitstun", 0, 'H'}, {"minscale", 2, 'f'}, {"height", 6, 'B'}, {"damage", 7, 'H'}, {"chip", 9, 'H'}, {"strength", 11, 'B'},
    {"meter", 12, 'f'}, {"hitstop", 16, 'H'}, {"effect", 18, 'B'}, {"airhit", 23, 'B'}, {"airblock", 24, 'B'},
    {"gndhit", 25, 'B'}, {"gndblock", 26, 'B'}};
enum { HIT_FIELD_COUNT = sizeof HIT_FIELDS / sizeof *HIT_FIELDS };

static void addValue(Values *v, const char *path, const char *where, const char *text, int at, char form) {
    v->value = grow(v->arena, v->value, v->count, sizeof(Value));
    v->value[v->count++] = (Value){path, where, text, at, form};
}

static void addScript(Values *v, const Script *s, const char *path, const char *where) {
    for (int i = 0; i < s->count; i++) {
        const Line *l = &s->line[i];
        for (int side = 0; side < 3; side++) {
            /* A test compares a with d; the others work on a and b. */
            if (l->side[side].kind || side == (l->flags & 1 ? 1 : 2)) continue;
            if (!(l->flags & 1) && side == 1 && l->op == 1) continue; /* unused by a plain assignment */
            char text[200];
            lineText(text, sizeof text, l);
            addValue(v, print(v->arena, "%s/x%d/%c", path, i, "abd"[side]), where, print(v->arena, "%s", text), l->side[side].at, 'f');
        }
    }
}

static void addCondition(Values *v, const Condition *c, const char *path, const char *where) {
    if (!c->at) return;
    addValue(v, print(v->arena, "%s/window", path), where, "Input window (ticks)", c->at, 'H');
    addValue(v, print(v->arena, "%s/buffer", path), where, "Input buffer (ticks)", c->at + 2, 'H');
    for (int i = 0; i < c->count; i++) addScript(v, &c->step[i].tests, print(v->arena, "%s/step%d", path, i), where);
}

static void addParts(Values *v, const Part *parts, int count, const char *path, const char *where) {
    static const char *const slots[] = {"air", "gnd", "hits_if", "fx_if"};
    static const char *const slotNames[] = {"hit in the air", "hit on the ground", "hits only if", "effect only if"};
    for (int i = 0; i < count; i++) {
        const Part *p = &parts[i];
        const char *own = print(v->arena, "%s/p%d", path, i), *place = i ? print(v->arena, "%s, version %d", where, i + 1) : where;
        addCondition(v, &p->condition, print(v->arena, "%s/if", own), place);
        addScript(v, &p->script, own, place);
        if (p->header[0] & FRONT_TICKS) addValue(v, print(v->arena, "%s/ticks", own), place, "Length (ticks)", p->ticksAt, 'H');
        if (p->hit) {
            const char *hit = print(v->arena, "%s, hit", place);
            for (int k = 0; k < HIT_FIELD_COUNT; k++)
                addValue(v, print(v->arena, "%s/hit/%s", own, HIT_FIELDS[k].name), hit, HIT_FIELDS[k].name, p->hit->at + HIT_FIELDS[k].at, HIT_FIELDS[k].form);
            for (int k = 0; k < 4; k++)
                addScript(v, &p->hit->slot[k], print(v->arena, "%s/hit/%s", own, slots[k]), print(v->arena, "%s, %s", place, slotNames[k]));
        }
        for (int k = 0; k < p->spawnCount; k++) {
            const char *spawn = print(v->arena, "%s/spawn%d", own, k), *object = print(v->arena, "%s, new object %d", place, k + 1);
            addValue(v, print(v->arena, "%s/x", spawn), object, "Start position, sideways", p->spawn[k].at + 2, 'i');
            addValue(v, print(v->arena, "%s/y", spawn), object, "Start position, up and down", p->spawn[k].at + 6, 'i');
            addScript(v, &p->spawn[k].script, spawn, object);
        }
    }
}

static Values stateValues(Arena *arena, const Table *t, const State *s) {
    Values v = {arena, NULL, 0};
    const char *base = print(arena, "%s%s", t->prefix, s->name);
    addScript(&v, &s->entry, print(arena, "%s/entry", base), "On entering");
    for (int i = 0; i < s->frameCount; i++)
        addParts(&v, s->frame[i].part, s->frame[i].partCount, print(arena, "%s/f%d", base, i), print(arena, "Frame %d", i));
    addParts(&v, s->tick, s->tickCount, print(arena, "%s/tick", base), "Every tick");
    for (int i = 0; i < s->exitCount; i++) {
        int target = s->exit[i].target;
        addCondition(&v, &s->exit[i].condition, print(arena, "%s/exit%d", base, i),
                     print(arena, "Leads to %s", target < t->stateCount ? t->state[target].name : "?"));
    }
    return v;
}

static Values startValues(Arena *arena, const Table *t) {
    Values v = {arena, NULL, 0};
    for (int i = 0; i < 177; i++)
        addValue(&v, print(arena, "%svars/%d", t->prefix, i), "Start value", VARIABLES[i], t->defaults + 4 * i, 'f');
    return v;
}

static State *findState(const Foit *f, const char *path, size_t length, Table **table) {
    for (int i = 0; i < f->tableCount; i++) {
        Table *t = f->table[i];
        size_t prefix = strlen(t->prefix);
        if (prefix > length || strncmp(path, t->prefix, prefix) || (prefix < length && path[prefix] == '#')) continue;
        for (int k = 0; k < t->stateCount; k++)
            if (strlen(t->state[k].name) == length - prefix && !strncmp(t->state[k].name, path + prefix, length - prefix)) {
                if (table) *table = t;
                return &t->state[k];
            }
    }
    return NULL;
}

#endif
