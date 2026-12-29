/* Turns edited numbers into a patch file, and finds the patches they conflict with.

   A patch file (SKUGPTC4) holds one change for every version of the fighter it can meet: the
   original one, and the original one with each allowed combination of the larger patches. So every
   edit is found again by name in each of those versions, never by its place. native_mod.lua reads
   these files and export_mod.py writes the ones of the package; the formats have to stay the same.

   A patch can start from the original fighter or from an installed patch. The larger patches are
   versions of their own, so the new patch goes on top of one and needs it. The others are lists
   of edits. A second list cannot reach inside the first, so the new patch is a changed copy. */
#ifndef PATCH_H
#define PATCH_H

#include "foit.h"
#ifdef _WIN32
#include <windows.h>
#else
#include <dirent.h>
#endif

/* --- files; paths are UTF-8 --- */

#ifdef _WIN32
static wchar_t *widePath(const char *path) {
    static wchar_t out[4][1024];
    static int turn;
    wchar_t *to = out[turn++ & 3];
    if (!MultiByteToWideChar(CP_UTF8, 0, path, -1, to, 1024)) *to = 0;
    return to;
}
static FILE *openFile(const char *path, const char *mode) { return _wfopen(widePath(path), widePath(mode)); }
#else
static FILE *openFile(const char *path, const char *mode) { return fopen(path, mode); }
#endif

typedef struct { byte *data; int size; } Bytes;

static Bytes readFile(const char *path) {
    Bytes out = {NULL, 0};
    FILE *file = openFile(path, "rb");
    if (!file) return out;
    fseek(file, 0, SEEK_END);
    long size = ftell(file);
    rewind(file);
    if (size >= 0 && size < 1 << 28 && (out.data = malloc((size_t)size + 1))) {
        out.size = (int)fread(out.data, 1, (size_t)size, file);
        out.data[out.size] = 0;
    }
    fclose(file);
    return out;
}

/* One asset of a .gfs archive. Its numbers are big-endian. */
static uint64_t bigNumber(FILE *file, int size) {
    uint64_t value = 0;
    while (size--) value = value << 8 | (byte)fgetc(file);
    return value;
}
static Bytes readAsset(const char *path, const char *wanted) {
    Bytes out = {NULL, 0};
    FILE *file = openFile(path, "rb");
    if (!file) return out;
    uint64_t offset = bigNumber(file, 4);
    for (int i = 0; i < 2; i++) {
        uint64_t size = bigNumber(file, 8);
        if (size > 200) { fclose(file); return out; }
        fseek(file, (long)size, SEEK_CUR);
    }
    uint64_t count = bigNumber(file, 8);
    for (uint64_t i = 0; i < count && !feof(file); i++) {
        char name[256] = "";
        uint64_t length = bigNumber(file, 8);
        if (length > 255 || fread(name, 1, (size_t)length, file) != length) break;
        uint64_t size = bigNumber(file, 8), align = bigNumber(file, 4);
        if (align > 1) offset = (offset + align - 1) / align * align;
        if (!strcmp(name, wanted)) {
            if (size < 1 << 28 && offset < 0x7FFFFFFF && !fseek(file, (long)offset, SEEK_SET) && (out.data = malloc((size_t)size + 1))) {
                out.size = (int)size;
                if (fread(out.data, 1, (size_t)size, file) != size) { free(out.data); out.data = NULL; }
            }
            break;
        }
        offset += size;
    }
    fclose(file);
    return out;
}

static uint32_t checksum(const byte *data, int size) {
    static uint32_t table[256];
    if (!table[1])
        for (uint32_t i = 0; i < 256; i++) {
            uint32_t c = i;
            for (int k = 0; k < 8; k++) c = c & 1 ? c >> 1 ^ 0xEDB88320 : c >> 1;
            table[i] = c;
        }
    uint32_t c = 0xFFFFFFFF;
    for (int i = 0; i < size; i++) c = c >> 8 ^ table[(c ^ data[i]) & 255];
    return ~c;
}

/* --- bytes being written --- */

typedef struct { byte *data; int size, room; } Buffer;

static void put(Buffer *b, const void *data, int size) {
    if (b->size + size > b->room) {
        b->room = (b->size + size) * 2 + 64;
        b->data = realloc(b->data, b->room);
        if (!b->data) abort();
    }
    if (size) memcpy(b->data + b->size, data, size);
    b->size += size;
}
static void putNumber(Buffer *b, uint32_t value) {
    byte raw[4] = {value, value >> 8, value >> 16, value >> 24};
    put(b, raw, 4);
}
static void putText(Buffer *b, const char *text) { putNumber(b, (uint32_t)strlen(text)); put(b, text, (int)strlen(text)); }
static void putShort(Buffer *b, uint32_t value) { /* seven bits a byte, the lowest first */
    byte raw[5];
    int size = 0;
    for (; value > 127; value >>= 7) raw[size++] = value | 128;
    raw[size++] = value;
    put(b, raw, size);
}
static uint32_t withSign(int32_t value) { return value >= 0 ? (uint32_t)value * 2 : (uint32_t)-(value + 1) * 2 + 1; }

/* --- bytes being read --- */

typedef struct { const byte *data; int size, pos, bad; } Input;

static uint32_t readNumber(Input *in) {
    if (in->bad || in->pos > in->size - 4) { in->bad = 1; return 0; }
    in->pos += 4;
    return get(in->data, in->pos - 4, 4);
}
static const byte *readBytes(Input *in, uint32_t size) {
    if (in->bad || size > (uint32_t)(in->size - in->pos)) { in->bad = 1; return in->data; }
    in->pos += size;
    return in->data + in->pos - size;
}
static char *readText(Input *in, Arena *arena) {
    uint32_t size = readNumber(in);
    const byte *from = readBytes(in, size);
    if (in->bad) return "";
    char *out = take(arena, size + 1);
    memcpy(out, from, size);
    return out;
}
static uint32_t readShort(Input *in) {
    uint32_t value = 0;
    for (int shift = 0; shift < 35; shift += 7) {
        if (in->bad || in->pos >= in->size) break;
        byte next = in->data[in->pos++];
        value |= (uint32_t)(next & 127) << shift;
        if (next < 128) return value;
    }
    in->bad = 1;
    return 0;
}
static int32_t readSigned(Input *in) {
    uint32_t value = readShort(in);
    return value & 1 ? -(int32_t)(value >> 1) - 1 : (int32_t)(value >> 1);
}

/* --- one change to a fighter, as patch_edits.py has it --- */

typedef struct { int start, end, size; byte *data; } Edit;   /* old[start:end] becomes data */
typedef struct { int place; int32_t amount; } Add;           /* a 32-bit number that several patches move */
typedef struct { int edit, at; } Fix;                        /* a number in an edit's data that the size of other patches moves */
typedef struct { Edit *edit; Add *add; Fix *fix; int edits, adds, fixes; } Change;

static Change unpack(Arena *arena, const byte *data, int size, int *bad) {
    Change c = {0};
    Input in = {data, size, 0, 0};
    int last = 0;
    uint32_t count = readShort(&in);
    if (count > (uint32_t)size) in.bad = 1, count = 0;
    c.add = take(arena, (count + 1) * sizeof(Add));
    for (uint32_t i = 0; i < count && !in.bad; i++) {
        last += readShort(&in);
        c.add[c.adds++] = (Add){last, readSigned(&in)};
    }
    count = readShort(&in);
    if (count > (uint32_t)size) in.bad = 1, count = 0;
    c.edit = take(arena, (count + 1) * sizeof(Edit));
    last = 0;
    for (uint32_t i = 0; i < count && !in.bad; i++) {
        Edit *e = &c.edit[c.edits++];
        e->start = last + readShort(&in);
        e->end = last = e->start + readShort(&in);
        e->size = readShort(&in);
        const byte *from = readBytes(&in, e->size);
        if (in.bad) break;
        e->data = take(arena, e->size + 1);
        memcpy(e->data, from, e->size);
    }
    count = readShort(&in);
    if (count > (uint32_t)size) in.bad = 1, count = 0;
    c.fix = take(arena, (count + 1) * sizeof(Fix));
    for (uint32_t i = 0; i < count && !in.bad; i++) {
        int edit = readShort(&in) - 1;
        c.fix[c.fixes++] = (Fix){edit, (int)readShort(&in) - 1};
    }
    if (in.bad || in.pos != size) *bad = 1;
    return c;
}

static void pack(Buffer *out, const Change *c) {
    int last = 0;
    putShort(out, c->adds);
    for (int i = 0; i < c->adds; last = c->add[i++].place) {
        putShort(out, c->add[i].place - last);
        putShort(out, withSign(c->add[i].amount));
    }
    putShort(out, c->edits);
    last = 0;
    for (int i = 0; i < c->edits; last = c->edit[i++].end) {
        putShort(out, c->edit[i].start - last);
        putShort(out, c->edit[i].end - c->edit[i].start);
        putShort(out, c->edit[i].size);
        put(out, c->edit[i].data, c->edit[i].size);
    }
    putShort(out, c->fixes);
    for (int i = 0; i < c->fixes; i++) {
        putShort(out, c->fix[i].edit + 1);
        putShort(out, c->fix[i].at + 1);
    }
}

/* Where each stretch of a changed fighter comes from: the old bytes, or the data of an edit. */
typedef struct { int at, size, edit, from; } Stretch; /* edit is -1 for old bytes */

typedef struct {
    const byte *old;
    int oldSize;
    Change change;
    byte *data; /* the changed fighter */
    int size, stretches;
    Stretch *stretch;
    Foit foit;
    Arena arena;
} View;

static void addStretch(View *v, int at, int size, int edit, int from) {
    if (!size) return;
    v->stretch = grow(&v->arena, v->stretch, v->stretches, sizeof(Stretch));
    v->stretch[v->stretches++] = (Stretch){at, size, edit, from};
}

/* Builds v->data out of v->old and v->change, and reads it. */
static int rebuild(View *v) {
    Change *c = &v->change;
    int size = v->oldSize, at = 0, done = 0;
    for (int i = 0; i < c->edits; i++) {
        if (c->edit[i].start < at || c->edit[i].end > v->oldSize) return 0;
        size += c->edit[i].size - (c->edit[i].end - c->edit[i].start);
        at = c->edit[i].end;
    }
    byte *made = malloc(size + 1);
    if (!made) return 0;
    v->stretch = NULL;
    v->stretches = 0;
    at = 0;
    for (int i = 0; i <= c->edits; i++) {
        int stop = i < c->edits ? c->edit[i].start : v->oldSize;
        memcpy(made + done, v->old + at, stop - at);
        addStretch(v, done, stop - at, -1, at);
        done += stop - at;
        if (i == c->edits) break;
        memcpy(made + done, c->edit[i].data, c->edit[i].size);
        addStretch(v, done, c->edit[i].size, i, 0);
        done += c->edit[i].size;
        at = c->edit[i].end;
    }
    /* The added amounts lie in old bytes. */
    for (int i = 0, k = 0; i < c->adds; i++) {
        int place = c->add[i].place;
        while (k < v->stretches && (v->stretch[k].edit >= 0 || v->stretch[k].from + v->stretch[k].size < place + 4)) k++;
        if (k == v->stretches || v->stretch[k].from > place) { free(made); return 0; }
        int spot = v->stretch[k].at + place - v->stretch[k].from;
        uint32_t value = get(made, spot, 4) + (uint32_t)c->add[i].amount;
        for (int b = 0; b < 4; b++) made[spot + b] = value >> 8 * b;
    }
    free(v->data);
    release(&v->foit.arena);
    v->data = made;
    v->size = size;
    return openFoit(&v->foit, made, size);
}

static View *newView(const byte *old, int size) {
    View *v = calloc(1, sizeof *v);
    if (!v) abort();
    v->old = old;
    v->oldSize = size;
    return v;
}

static void freeView(View *v) {
    if (!v) return;
    free(v->data);
    release(&v->foit.arena);
    release(&v->arena);
    free(v);
}

static Stretch *stretchAt(View *v, int at) {
    int low = 0, high = v->stretches - 1;
    while (low < high) {
        int middle = (low + high + 1) / 2;
        if (v->stretch[middle].at <= at) low = middle; else high = middle - 1;
    }
    return &v->stretch[low];
}

/* Puts an edit in its place in the list and keeps the numbers of the fixes right. */
static Edit *insertEdit(View *v, int start, int end, const byte *data, int size) {
    Change *c = &v->change;
    int at = 0;
    while (at < c->edits && (c->edit[at].start < start || (c->edit[at].start == start && c->edit[at].end <= end))) at++;
    Edit *made = take(&v->arena, (c->edits + 1) * sizeof(Edit));
    if (at) memcpy(made, c->edit, at * sizeof(Edit));
    if (c->edits - at) memcpy(made + at + 1, c->edit + at, (c->edits - at) * sizeof(Edit));
    byte *own = take(&v->arena, size + 1);
    memcpy(own, data, size);
    made[at] = (Edit){start, end, size, own};
    c->edit = made;
    c->edits++;
    for (int i = 0; i < c->fixes; i++) c->fix[i].edit += c->fix[i].edit >= at;
    for (int i = 0; i < v->stretches; i++) v->stretch[i].edit += v->stretch[i].edit >= at;
    return &made[at];
}

/* Overwrites bytes of the changed fighter. Nothing moves, so what was read stays right. A number
   is written whole even if one of its bytes stays the same: another patch's edit then overlaps. */
static int overwrite(View *v, int at, const byte *data, int size) {
    memcpy(v->data + at, data, size);
    while (size) {
        Stretch *s = stretchAt(v, at);
        int length = s->at + s->size - at, from = s->from + at - s->at;
        if (length > size) length = size;
        if (s->edit >= 0) memcpy(v->change.edit[s->edit].data + from, data, length);
        else {
            for (int i = 0; i < v->change.adds; i++)
                if (from < v->change.add[i].place + 4 && v->change.add[i].place < from + length) return 0;
            int index = (int)(insertEdit(v, from, from + length, data, length) - v->change.edit);
            /* The stretch now has the new edit in it. */
            Stretch old = *stretchAt(v, at), *made = take(&v->arena, (v->stretches + 3) * sizeof(Stretch));
            int place = (int)(stretchAt(v, at) - v->stretch), count = 0;
            for (int i = 0; i < place; i++) made[count++] = v->stretch[i];
            if (at > old.at) made[count++] = (Stretch){old.at, at - old.at, -1, old.from};
            made[count++] = (Stretch){at, length, index, 0};
            if (at + length < old.at + old.size)
                made[count++] = (Stretch){at + length, old.at + old.size - at - length, -1, from + length};
            for (int i = place + 1; i < v->stretches; i++) made[count++] = v->stretch[i];
            v->stretch = made;
            v->stretches = count;
        }
        at += length, data += length, size -= length;
    }
    return 1;
}

/* Puts new bytes after the byte at ``after``. Everything has to be read again afterwards. */
static int insertBytes(View *v, int after, const byte *data, int size) {
    Change *c = &v->change;
    Foit *f = &v->foit;
    /* Where a child's data starts moves with it. */
    for (int i = 0; i < f->wordCount; i++) {
        int word = f->word[i];
        uint32_t value = get(v->data, word, 4);
        if ((int)value <= after) continue;
        Stretch *s = stretchAt(v, word);
        if (s->at + s->size < word + 4) return 0;
        if (s->edit >= 0) {
            byte *to = c->edit[s->edit].data + word - s->at;
            for (int b = 0; b < 4; b++) to[b] = (value + size) >> 8 * b;
            continue;
        }
        int place = s->from + word - s->at, at = 0;
        while (at < c->adds && c->add[at].place < place) at++;
        if (at < c->adds && c->add[at].place == place) { c->add[at].amount += size; continue; }
        Add *made = take(&v->arena, (c->adds + 1) * sizeof(Add));
        if (at) memcpy(made, c->add, at * sizeof(Add));
        if (c->adds - at) memcpy(made + at + 1, c->add + at, (c->adds - at) * sizeof(Add));
        made[at] = (Add){place, size};
        c->add = made;
        c->adds++;
    }
    Stretch *s = stretchAt(v, after);
    int from = s->from + after - s->at + 1;
    if (s->edit < 0) {
        int next = -1;
        for (int i = 0; i < c->edits; i++)
            if (c->edit[i].start == from) { next = i; break; }
        if (next < 0) { insertEdit(v, from, from, data, size); return 1; }
        s = &(Stretch){0, 0, next, 0};
        from = 0;
    }
    Edit *e = &c->edit[s->edit];
    byte *made = take(&v->arena, e->size + size + 1);
    memcpy(made, e->data, from);
    memcpy(made + from, data, size);
    memcpy(made + from + size, e->data + from, e->size - from);
    e->data = made;
    e->size += size;
    for (int i = 0; i < c->fixes; i++)
        if (c->fix[i].edit == s->edit && c->fix[i].at >= from) c->fix[i].at += size;
    return 1;
}

/* Whether two changes of the same fighter touch the same place, as the mod finds out at launch. */
static int placeOverlap(int a, int b, int c, int d) {
    if (a == b && c == d) return a == c;
    return a == b ? c < a && a < d : c == d ? a < c && c < b : a < d && c < b;
}
static int overlap(const Change *a, const Change *b) {
    for (int i = 0; i < a->edits; i++) {
        const Edit *e = &a->edit[i];
        for (int k = 0; k < b->edits; k++)
            if (placeOverlap(e->start, e->end, b->edit[k].start, b->edit[k].end)) return 1;
        for (int k = 0; k < b->adds; k++)
            if (placeOverlap(e->start, e->end, b->add[k].place, b->add[k].place + 4)) return 1;
    }
    for (int i = 0; i < b->edits; i++)
        for (int k = 0; k < a->adds; k++)
            if (placeOverlap(b->edit[i].start, b->edit[i].end, a->add[k].place, a->add[k].place + 4)) return 1;
    return 0;
}

/* --- the values the window shows by name --- */

/* What a hit's script leaves in a variable of the defender. */
typedef struct { enum { NOT_SET, SET, VARIES } kind; float value; const Line *line; } Effect;

static Effect effectOf(const View *v, const Script *s, int variable, int blocked) {
    Effect out = {NOT_SET, 0, NULL};
    for (int i = 0; i < s->count; i++) {
        const Line *l = &s->line[i];
        if (l->flags & 1 || l->side[2].kind != 1 || (int)l->side[2].raw != variable) continue;
        int plain = !l->side[0].kind && l->op == 1;
        int split = !l->side[0].kind && (l->op == 14 || l->op == 15) && l->side[1].kind == 1 && l->side[1].raw == BLOCKED;
        if (split && (l->op == 14) != blocked) continue;
        if (!plain && !split) { out.kind = VARIES; continue; }
        out = (Effect){SET, asFloat(get(v->data, l->side[0].at, 4)), l};
    }
    return out;
}

static int writeFloat(View *v, int at, double value) {
    uint32_t bits = asBits((float)value);
    byte raw[4] = {bits, bits >> 8, bits >> 16, bits >> 24};
    return overwrite(v, at, raw, 4);
}

static int writeValue(View *v, int at, char form, double value) {
    if (form == 'f') return isfinite(value) && writeFloat(v, at, value);
    double low = form == 'i' ? -2147483648.0 : 0, high = form == 'B' ? 255 : form == 'H' ? 65535 : 2147483647.0;
    if (value != floor(value) || value < low || value > high) return 0;
    uint32_t bits = (uint32_t)(int32_t)value;
    byte raw[4] = {bits, bits >> 8, bits >> 16, bits >> 24};
    return overwrite(v, at, raw, formSize(form));
}

/* Adds a line at the end of a script that sets a variable. op is 1, 14 (if blocked) or 15 (if not). */
static int appendLine(View *v, const Script *s, int op, int variable, double value) {
    byte line[16] = {0, op != 1, 1, 0, op};
    uint32_t bits = asBits((float)value);
    int size = 5;
    for (int b = 0; b < 4; b++) line[size++] = bits >> 8 * b;
    if (op == 1) size += 4;
    else line[size++] = BLOCKED;
    line[size++] = variable;
    const Line *last = &s->line[s->count - 1];
    byte more = last->flags | 2;
    return overwrite(v, last->at + 3, &more, 1) && insertBytes(v, s->end - 1, line, size) && rebuild(v);
}

typedef struct { Table *table; State *state; Part *part; Hit *hit; int frame; } Spot; /* frame is -1 for every tick */

/* The state, and for a hit its part, that a path such as #3/s.Jab/f7/p0/hit leads to. */
static int findSpot(const View *v, const char *path, Spot *out) {
    memset(out, 0, sizeof *out);
    const char *at = path;
    while (*at == '#' && strchr(at, '/')) at = strchr(at, '/') + 1;
    size_t name = strcspn(at, "/:");
    out->state = findState(&v->foit, path, at + name - path, &out->table);
    if (!out->state) return 0;
    at += name;
    if (strncmp(at, "/tick/", 6) && !(at[0] == '/' && at[1] == 'f' && at[2] >= '0' && at[2] <= '9')) return 1; /* the state itself */
    int part = -1;
    const Part *list = NULL;
    int count = 0;
    out->frame = -1;
    if (!strncmp(at, "/tick/p", 7)) part = atoi(at + 7), list = out->state->tick, count = out->state->tickCount;
    else if (sscanf(at, "/f%d/p%d", &out->frame, &part) == 2 && out->frame >= 0 && out->frame < out->state->frameCount)
        list = out->state->frame[out->frame].part, count = out->state->frame[out->frame].partCount;
    if (part < 0 || part >= count) return 0;
    out->part = (Part *)&list[part];
    out->hit = out->part->hit;
    return 1;
}

static int isInstant(const View *v, const Part *p) { return effectOf(v, &p->script, SKIPPED, 0).kind == SET && effectOf(v, &p->script, SKIPPED, 0).value == 1; }

static int hasHit(const State *s) {
    for (int i = 0; i < s->frameCount; i++)
        for (int p = 0; p < s->frame[i].partCount; p++)
            if (s->frame[i].part[p].hit) return 1;
    for (int p = 0; p < s->tickCount; p++)
        if (s->tick[p].hit) return 1;
    return 0;
}

static const Table *spawned(const Foit *f, int child) { return child < f->root->childCount ? f->root->child[child] : NULL; }

static int spawnsHit(const Foit *f, const State *s, int frame) {
    for (int p = 0; p < s->frame[frame].partCount; p++)
        for (int k = 0; k < s->frame[frame].part[p].spawnCount; k++) {
            const Table *t = spawned(f, s->frame[frame].part[p].spawn[k].child);
            for (int i = 0; t && i < t->stateCount; i++)
                if (hasHit(&t->state[i])) return 1;
        }
    return 0;
}

/* The three phases of a move: [0, first) startup, [first, last] active, the rest recovery.
   Without a hit of its own, the object it throws stands for the hit and nothing is active. */
typedef struct { int first, last, ticks[3], least[3], projectile; } Phases;

static Phases phasesOf(const View *v, const State *s) {
    Phases p = {-1, -1, {0}, {0}, 0};
    int active = 0;
    for (int i = 0; i < s->frameCount; i++) {
        int hit = 0;
        for (int k = 0; k < s->frame[i].partCount; k++) hit |= s->frame[i].part[k].hit != NULL;
        if (s->frame[i].part[0].header[0] & ENDS_HIT) active = 0;
        if (hit) { active = 1; if (p.first < 0) p.first = i; }
        int picture = s->frame[i].sprite[1];
        if (active && !isInstant(v, &s->frame[i].part[0])
            && (hit || !picture || picture > v->foit.spriteCount || v->foit.sprite[picture - 1].count[0])) p.last = i;
    }
    for (int i = 0; i < s->frameCount && p.first < 0; i++)
        if (spawnsHit(&v->foit, s, i)) p.first = i, p.last = i - 1, p.projectile = 1;
    if (p.first < 0) p.first = s->frameCount, p.last = s->frameCount - 1;
    if (!p.projectile && p.last < p.first && p.first < s->frameCount) p.last = p.first;
    for (int i = 0; i < s->frameCount; i++) {
        if (isInstant(v, &s->frame[i].part[0])) continue;
        int phase = i < p.first ? 0 : i <= p.last ? 1 : 2, ticks = s->frame[i].part[0].ticks;
        p.ticks[phase] += ticks;
        p.least[phase] += s->frame[i].partCount == 1 && ticks ? 1 : ticks; /* frames with several versions stay */
    }
    return p;
}

static int phaseOfName(const char *name) { return !strcmp(name, "startup") ? 0 : !strcmp(name, "active") ? 1 : !strcmp(name, "recovery") ? 2 : -1; }

static int writePhase(View *v, const char *path, int phase, int wanted) {
    Spot spot;
    if (!findSpot(v, path, &spot)) return 0;
    State *s = spot.state;
    Phases p = phasesOf(v, s);
    int total = p.ticks[phase], count = s->frameCount;
    if (wanted < p.least[phase]) return 0;
    int *ticks = take(&v->arena, count * sizeof(int));
    #define FREE(i) (((i) < p.first ? 0 : (i) <= p.last ? 1 : 2) == phase && s->frame[i].partCount == 1 && s->frame[i].part[0].ticks \
                     && !isInstant(v, &s->frame[i].part[0]))
    for (int i = 0; i < count; i++) ticks[i] = s->frame[i].part[0].ticks;
    /* One tick at a time, where the poses keep their share of the phase best. */
    for (; total != wanted; total += total < wanted ? 1 : -1) {
        int best = -1;
        double cost = 0;
        for (int i = 0; i < count; i++) {
            if (!FREE(i) || (total > wanted && ticks[i] <= 1)) continue;
            double share = (total < wanted ? ticks[i] + 1 : ticks[i]) / (double)s->frame[i].part[0].ticks;
            if (best < 0 || (total < wanted ? share < cost : share > cost)) best = i, cost = share;
        }
        if (best < 0) return 0;
        ticks[best] += total < wanted ? 1 : -1;
        if (ticks[best] > 65535) return 0;
    }
    /* From the last frame to the first, so that the places of the ones left stay right. */
    for (int i = count - 1; i >= 0; i--) {
        Part *part = &s->frame[i].part[0];
        if (!FREE(i) || ticks[i] == part->ticks) continue;
        byte raw[2] = {ticks[i], ticks[i] >> 8}, flags = part->header[0] | FRONT_TICKS;
        if (part->header[0] & FRONT_TICKS) {
            if (!overwrite(v, part->ticksAt, raw, 2)) return 0;
            part->ticks = ticks[i];
            continue;
        }
        int at = part->at, after = part->ticksAt - 1;
        if (!overwrite(v, at, &flags, 1) || !insertBytes(v, after, raw, 2) || !rebuild(v) || !findSpot(v, path, &spot)) return 0;
        s = spot.state;
    }
    #undef FREE
    return 1;
}

/* The poses a hit uses: from its frame to the end of the hit. */
static int hitSprites(const View *v, const Spot *spot, int *list, int room) {
    int count = 0;
    for (int i = spot->frame; spot->frame >= 0 && i < spot->state->frameCount; i++) {
        const Frame *f = &spot->state->frame[i];
        int again = 0;
        for (int p = 0; p < f->partCount; p++) again |= f->part[p].hit != NULL;
        if (i > spot->frame && (again || f->part[0].header[0] & ENDS_HIT)) break;
        int picture = f->sprite[1], known = 0;
        if (!picture || picture > v->foit.spriteCount || !v->foit.sprite[picture - 1].count[0]) continue;
        for (int k = 0; k < count; k++) known |= list[k] == picture;
        if (!known && count < room) list[count++] = picture;
    }
    return count;
}

/* The outer edge of a pose's attack boxes. Boxes are top, bottom, left, right; the fighter faces right. */
static const struct { const char *name; int side, sign; } EDGES[] = {{"box.front", 3, 1}, {"box.back", 2, -1}, {"box.up", 0, -1}, {"box.down", 1, 1}};

static int boxSide(const View *v, int sprite, int box, int side) {
    return (int)get(v->data, v->foit.sprite[sprite - 1].box[0] + 16 * box + 4 * side, 4);
}
static int outerEdge(const View *v, int sprite, int edge) {
    int side = EDGES[edge].side, sign = EDGES[edge].sign, best = boxSide(v, sprite, 0, side);
    for (int b = 1; b < v->foit.sprite[sprite - 1].count[0]; b++)
        if (boxSide(v, sprite, b, side) * sign > best * sign) best = boxSide(v, sprite, b, side);
    return best;
}
static int writeEdge(View *v, const Spot *spot, int edge, int moved) {
    int list[64], count = hitSprites(v, spot, list, 64), side = EDGES[edge].side, sign = EDGES[edge].sign, opposite = side ^ 1;
    for (int i = 0; i < count; i++) {
        int old = outerEdge(v, list[i], edge), limit = old + moved;
        for (int b = 0; b < v->foit.sprite[list[i] - 1].count[0]; b++) {
            int now = boxSide(v, list[i], b, side), wanted = now, other = boxSide(v, list[i], b, opposite);
            if (now == old || now * sign > limit * sign) wanted = limit;
            if ((wanted - other) * sign < 1) wanted = other + sign; /* a box keeps one pixel */
            if (wanted != now && !writeValue(v, v->foit.sprite[list[i] - 1].box[0] + 16 * b + 4 * side, 'i', wanted)) return 0;
        }
    }
    return count > 0;
}

/* The pose a frame shows. One without a sprite of its own keeps the one before it. */
static int poseOf(const View *v, const State *s, int frame) {
    for (; frame >= 0; frame--)
        if (s->frame[frame].sprite[1]) return s->frame[frame].sprite[1] <= v->foit.spriteCount ? s->frame[frame].sprite[1] : 0;
    return 0;
}

/* One side of one box of a pose, such as attack1.left or hurt3.top. Up is positive, as in box.up. */
static const char *const GROUPS[] = {"attack", "hurt", "push"}, *const SIDES[] = {"top", "bottom", "left", "right"};
typedef struct { int sprite, group, box, side; } BoxSide;
static int isBoxSide(const char *key) {
    const char *name = strrchr(key, ':');
    for (int g = 0; name && g < 3; g++) {
        size_t size = strlen(GROUPS[g]);
        if (!strncmp(name + 1, GROUPS[g], size) && name[1 + size] >= '1' && name[1 + size] <= '9') return 1;
    }
    return 0;
}
static int findBoxSide(const View *v, const char *key, const Spot *spot, BoxSide *out) {
    if (!isBoxSide(key) || spot->frame < 0 || !spot->part) return 0;
    const char *name = strrchr(key, ':') + 1, *side = strchr(name, '.');
    out->sprite = poseOf(v, spot->state, spot->frame);
    out->side = -1;
    for (int g = 0; g < 3; g++) if (!strncmp(name, GROUPS[g], strlen(GROUPS[g]))) out->group = g, out->box = atoi(name + strlen(GROUPS[g])) - 1;
    for (int i = 0; side && i < 4; i++) if (!strcmp(side + 1, SIDES[i])) out->side = i;
    return out->sprite && out->side >= 0 && out->box < v->foit.sprite[out->sprite - 1].count[out->group];
}
static int sideAt(const View *v, const BoxSide *b) { return v->foit.sprite[b->sprite - 1].box[b->group] + 16 * b->box + 4 * b->side; }

/* Two sides are written one after the other, so only the finished box is checked. */
static int boxIsRight(const View *v, const char *key) {
    Spot spot;
    BoxSide b;
    if (!isBoxSide(key)) return 1;
    if (!findSpot(v, key, &spot) || !findBoxSide(v, key, &spot, &b)) return 0;
    int at = sideAt(v, &b) - 4 * b.side;
    return (int)get(v->data, at, 4) < (int)get(v->data, at + 4, 4) && (int)get(v->data, at + 8, 4) < (int)get(v->data, at + 12, 4);
}

static const struct { const char *name; int slot, variable; } SCRIPT_FIELDS[] = {
    {"reaction.gnd", 1, ANIMHINT}, {"reaction.air", 0, ANIMHINT}, {"launch.gnd", 1, YVEL}, {"launch.air", 0, YVEL},
    {"push.gnd", 1, XVEL}, {"push.air", 0, XVEL}};

/* Whether a reaction takes a standing defender off the ground. */
static int leavesGround(double reaction) {
    return reaction == 1 || reaction == 2 || reaction == 3 || (reaction >= 7 && reaction <= 9) || reaction == 14 || reaction == 15
        || (reaction >= 17 && reaction <= 22) || reaction == 24;
}

static double payload(const View *v, const Hit *h, const char *name, int *at, char *form) {
    for (int i = 0; i < HIT_FIELD_COUNT; i++)
        if (!strcmp(HIT_FIELDS[i].name, name)) {
            *at = h->at + HIT_FIELDS[i].at;
            *form = HIT_FIELDS[i].form;
            return valueAt(v->data, *at, *form);
        }
    *at = 0;
    return 0;
}

/* The place of a value that is named by its path in foit.py. */
static int findRaw(const View *v, const char *key, int *at, char *form) {
    Spot spot;
    Arena arena = {0};
    Values all = {0};
    const char *vars = strstr(key, "vars/");
    if (vars && (vars == key || vars[-1] == '/')) {
        for (int i = 0; i < v->foit.tableCount; i++)
            if (strlen(v->foit.table[i]->prefix) == (size_t)(vars - key) && !strncmp(key, v->foit.table[i]->prefix, vars - key))
                all = startValues(&arena, v->foit.table[i]);
    } else if (findSpot(v, key, &spot)) all = stateValues(&arena, spot.table, spot.state);
    *at = 0;
    for (int i = 0; i < all.count && !*at; i++)
        if (!strcmp(all.value[i].path, key)) *at = all.value[i].at, *form = all.value[i].form;
    release(&arena);
    return *at > 0;
}

/* Reads a value by its key. Returns 0 if this version does not have it, or it is not one plain number.
   NAN stands for a number that no line of the script sets. */
static int readKey(const View *v, const char *key, double *value) {
    const char *name = strrchr(key, ':');
    int at;
    char form;
    if (!name) {
        if (!findRaw(v, key, &at, &form)) return 0;
        *value = valueAt(v->data, at, form);
        return 1;
    }
    Spot spot;
    if (!findSpot(v, key, &spot)) return 0;
    name++;
    if (isBoxSide(key)) {
        BoxSide b;
        if (!findBoxSide(v, key, &spot, &b)) return 0;
        *value = (int)get(v->data, sideAt(v, &b), 4) * (b.side < 2 ? -1.0 : 1.0);
        return 1;
    }
    int phase = phaseOfName(name);
    if (phase >= 0) {
        *value = phasesOf(v, spot.state).ticks[phase];
        return 1;
    }
    Hit *h = spot.hit;
    if (!h) return 0;
    for (int i = 0; i < 4; i++)
        if (!strcmp(name, EDGES[i].name)) {
            int sprite;
            if (!hitSprites(v, &spot, &sprite, 1)) return 0;
            *value = outerEdge(v, sprite, i) * (i < 2 ? 1 : -1);
            return 1;
        }
    for (int i = 0; i < 6; i++)
        if (!strcmp(name, SCRIPT_FIELDS[i].name)) {
            const Script *s = &h->slot[SCRIPT_FIELDS[i].slot];
            Effect e = effectOf(v, s, SCRIPT_FIELDS[i].variable, 0);
            *value = e.kind == SET ? e.value : NAN;
            return s->count && e.kind != VARIES;
        }
    int blocked = !strcmp(name, "blockstun"), stop = !strcmp(name, "hitstop");
    if (blocked || stop || !strncmp(name, "hitstun.", 8)) {
        int slot = !strcmp(name, "hitstun.air") ? 0 : 1;
        Effect e = effectOf(v, &h->slot[slot], stop ? HITPAUSE : HITSTUN, blocked);
        Effect other = effectOf(v, &h->slot[0], stop ? HITPAUSE : HITSTUN, blocked);
        if (e.kind == VARIES || ((blocked || stop) && other.kind == VARIES)) return 0;
        if (blocked && !(h->slot[0].count && h->slot[1].count)) return 0;
        /* Without scripts there is one hitstun for both, and it goes by the name of the standing one. */
        if (!blocked && !stop && !h->slot[slot].count && !(slot == 1 && !h->slot[0].count)) return 0;
        *value = e.kind == SET ? e.value : payload(v, h, stop ? "hitstop" : "hitstun", &at, &form);
        return 1;
    }
    *value = payload(v, h, name, &at, &form);
    return at > 0;
}

static double stunOf(const View *v, const Hit *h, int slot, int blocked) {
    int at;
    char form;
    Effect e = effectOf(v, &h->slot[slot], HITSTUN, blocked);
    return e.kind == SET ? e.value : payload(v, h, "hitstun", &at, &form);
}

/* Sets one variable in one of a hit's scripts, with the line that already does it or with a new one. */
static int writeEffect(View *v, const char *path, int slot, int variable, int op, double value) {
    Spot spot;
    if (!findSpot(v, path, &spot) || !spot.hit || !spot.hit->slot[slot].count) return 0;
    Effect e = effectOf(v, &spot.hit->slot[slot], variable, op == 14);
    if (e.kind == VARIES) return 0;
    if (e.kind == SET && (op == 1 || e.line->op == op)) return e.value == (float)value || writeFloat(v, e.line->side[0].at, value);
    return appendLine(v, &spot.hit->slot[slot], op, variable, value);
}

/* Writes a value by its key. What the player did not touch keeps its value: more hitstun leaves the
   blockstun alone, even where the game takes both from one number. */
static int writeKey(View *v, const char *key, double value) {
    const char *name = strrchr(key, ':');
    int at;
    char form;
    if (!name) return findRaw(v, key, &at, &form) && writeValue(v, at, form, value);
    Spot spot;
    name++;
    double before;
    if (!isfinite(value) || !readKey(v, key, &before) || !findSpot(v, key, &spot)) return 0;
    BoxSide b;
    if (findBoxSide(v, key, &spot, &b)) return value == floor(value) && fabs(value) < 100000 && writeValue(v, sideAt(v, &b), 'i', b.side < 2 ? -value : value);
    int phase = phaseOfName(name);
    if (phase >= 0) return value == floor(value) && value >= 0 && value < 65536 && writePhase(v, key, phase, (int)value);
    Hit *h = spot.hit;
    for (int i = 0; i < 4; i++)
        if (!strcmp(name, EDGES[i].name))
            return value == floor(value) && fabs(value) < 100000 && writeEdge(v, &spot, i, (int)(value - before) * (i < 2 ? 1 : -1));
    for (int i = 0; i < 6; i++) {
        if (strcmp(name, SCRIPT_FIELDS[i].name)) continue;
        if (!writeEffect(v, key, SCRIPT_FIELDS[i].slot, SCRIPT_FIELDS[i].variable, 1, value)) return 0;
        if (i == 0) {
            /* A standing defender only leaves the ground with physics 2; stock standing hits have none or 3. */
            findSpot(v, key, &spot);
            Effect physics = effectOf(v, &spot.hit->slot[1], PHYSICSTYPE, 0);
            if (physics.kind == VARIES) return 1;
            if (leavesGround(value) && !(physics.kind == SET && physics.value == 2)) return writeEffect(v, key, 1, PHYSICSTYPE, 1, 2);
            if (!leavesGround(value) && physics.kind == SET && physics.value == 2) return writeEffect(v, key, 1, PHYSICSTYPE, 1, 3);
        }
        return 1;
    }
    if (!strcmp(name, "hitstop")) {
        for (int slot = 0; slot < 2; slot++) {
            Effect e = effectOf(v, &h->slot[slot], HITPAUSE, 0);
            if (e.kind == SET && !writeFloat(v, e.line->side[0].at, value)) return 0;
        }
        payload(v, h, name, &at, &form);
        return writeValue(v, at, form, value);
    }
    if (!strcmp(name, "blockstun")) {
        if (value != floor(value) || value < 0 || value > 65535) return 0;
        for (int slot = 0; slot < 2; slot++)
            if (findSpot(v, key, &spot) && stunOf(v, spot.hit, slot, 1) != value && !writeEffect(v, key, slot, HITSTUN, 14, value)) return 0;
        return 1;
    }
    if (!strncmp(name, "hitstun.", 8)) {
        int slot = !strcmp(name, "hitstun.air") ? 0 : 1;
        if (value != floor(value) || value < 0 || value > 65535) return 0;
        if (!h->slot[slot].count) {
            payload(v, h, "hitstun", &at, &form);
            return writeValue(v, at, form, value);
        }
        Effect e = effectOf(v, &h->slot[slot], HITSTUN, 0);
        double blockstun = stunOf(v, h, slot, 1);
        int keep = effectOf(v, &h->slot[slot], HITSTUN, 1).kind != VARIES;
        if (!writeEffect(v, key, slot, HITSTUN, e.kind == SET ? 1 : 15, value) || !findSpot(v, key, &spot)) return 0;
        return !keep || stunOf(v, spot.hit, slot, 1) == blockstun || writeEffect(v, key, slot, HITSTUN, 14, blockstun);
    }
    payload(v, h, name, &at, &form);
    return at && writeValue(v, at, form, value);
}

/* --- patch files --- */

typedef struct { char *with, *reason; int stock; } Pair;
typedef struct { const char *key, *below; uint32_t crc, belowCrc; int at, size; } Base;
typedef struct { uint32_t crc; int at, size; } PartOf;
typedef struct { char *character; int baseCount, partCount; Base *base; PartOf *part; } Fighter;
typedef struct {
    char *file, *name, *label, *title, *script, *tags, *was, *recipe; /* recipe: how the patch maker made it, or "" */
    int large, on, needCount, clashCount, fighterCount, blobSize;
    uint32_t order;
    Pair *need, *clash;
    Fighter *fighter;
    byte *blob;
    Arena arena;
} Patch;

/* Puts repeated parts back (squeeze in export_mod.py). */
static byte *expand(Input *in, Arena *arena, int *size) {
    Buffer out = {0};
    for (;;) {
        uint32_t count = readShort(in);
        const byte *from = readBytes(in, count);
        if (in->bad) break;
        put(&out, from, count);
        if (in->pos >= in->size) break;
        uint32_t length = readShort(in), distance = readShort(in);
        if (in->bad || !distance || distance > (uint32_t)out.size || length > 1 << 27) { in->bad = 1; break; }
        for (uint32_t i = 0; i < length; i++) {
            byte copy = out.data[out.size - distance];
            put(&out, &copy, 1);
        }
    }
    byte *made = take(arena, out.size + 1);
    if (out.size) memcpy(made, out.data, out.size);
    *size = out.size;
    free(out.data);
    return made;
}

/* Writes data with repeats at any distance replaced, as squeeze in export_mod.py does. A changed copy of a
   patch holds nearly the same bytes for every version of the fighter. */
static void squeeze(Buffer *out, const byte *data, int size) {
    enum { MATCH = 12, SLOTS = 1 << 16 }; /* the shortest repeat worth a reference */
    int *seen = calloc(SLOTS, sizeof *seen); /* one past the last place with these bytes */
    if (!seen) abort();
    #define SLOT(at) ((get(data, at, 4) * 0x9E3779B1u ^ get(data, (at) + 4, 4) * 0x85EBCA77u ^ get(data, (at) + 8, 4) * 0xC2B2AE3Du) >> 16)
    int at = 0, start = 0;
    while (at + MATCH <= size) {
        int *slot = &seen[SLOT(at)], found = *slot - 1, length = MATCH;
        *slot = at + 1;
        if (found < 0 || memcmp(data + found, data + at, MATCH)) { at++; continue; }
        while (at + length < size && data[found + length] == data[at + length]) length++;
        putShort(out, at - start);
        put(out, data + start, at - start);
        putShort(out, length);
        putShort(out, at - found);
        int end = at + length;
        while (++at < end) if (at + MATCH <= size) seen[SLOT(at)] = at + 1;
        start = at;
    }
    #undef SLOT
    putShort(out, size - start);
    put(out, data + start, size - start);
    free(seen);
}

static void freePatch(Patch *p) { if (p) { release(&p->arena); free(p); } }

static Patch *readPatch(const char *path, const char *file) {
    Bytes text = readFile(path);
    if (!text.data) return NULL;
    Patch *p = calloc(1, sizeof *p);
    Arena *a = &p->arena;
    if (text.size < 17 || memcmp(text.data, "SKUGPTC4", 8) || checksum(text.data + 12, text.size - 12) != get(text.data, 8, 4)) goto bad;
    {
        Input all = {text.data, text.size, 12, 0};
        uint32_t headSize = readNumber(&all);
        Input in = {readBytes(&all, headSize), (int)headSize, 0, 0};
        if (all.bad) goto bad;
        p->file = print(a, "%s", file);
        p->name = readText(&in, a);
        p->order = readNumber(&in);
        p->large = readNumber(&in) == 1;
        p->on = readNumber(&in) == 1;
        p->label = readText(&in, a);
        p->title = readText(&in, a);
        p->script = readText(&in, a);
        p->tags = readText(&in, a);
        p->was = readText(&in, a);
        for (int turn = 0; turn < 2; turn++) {
            uint32_t count = readNumber(&in);
            for (uint32_t i = 0; i < count && !in.bad; i++) {
                Pair pair = {readText(&in, a), readText(&in, a), 0};
                if (!turn) {
                    pair.stock = readNumber(&in);
                    p->need = grow(a, p->need, p->needCount, sizeof(Pair));
                    p->need[p->needCount++] = pair;
                } else {
                    p->clash = grow(a, p->clash, p->clashCount, sizeof(Pair));
                    p->clash[p->clashCount++] = pair;
                }
            }
        }
        uint32_t fighters = readNumber(&in);
        for (uint32_t i = 0; i < fighters && !in.bad; i++) {
            Fighter f = {readText(&in, a), 0, 0, NULL, NULL};
            uint32_t count = readNumber(&in);
            for (uint32_t k = 0; k < count && !in.bad; k++) {
                Base b = {0};
                b.key = readText(&in, a);
                b.crc = readNumber(&in);
                b.below = readText(&in, a);
                b.belowCrc = readNumber(&in);
                b.at = readNumber(&in);
                b.size = readNumber(&in);
                f.base = grow(a, f.base, f.baseCount, sizeof(Base));
                f.base[f.baseCount++] = b;
            }
            count = readNumber(&in);
            for (uint32_t k = 0; k < count && !in.bad; k++) {
                PartOf part;
                part.crc = readNumber(&in);
                part.at = readNumber(&in);
                part.size = readNumber(&in);
                f.part = grow(a, f.part, f.partCount, sizeof(PartOf));
                f.part[f.partCount++] = part;
            }
            p->fighter = grow(a, p->fighter, p->fighterCount, sizeof(Fighter));
            p->fighter[p->fighterCount++] = f;
        }
        p->recipe = !in.bad && in.pos < in.size ? readText(&in, a) : "";
        if (strncmp(p->recipe, "MAKER1\n", 7)) p->recipe = "";
        p->blob = expand(&all, a, &p->blobSize);
        if (in.bad || all.bad) goto bad;
        for (int i = 0; i < p->fighterCount; i++) {
            Fighter *f = &p->fighter[i];
            for (int k = 0; k < f->baseCount; k++)
                if (f->base[k].at < 0 || f->base[k].size < 0 || f->base[k].at > p->blobSize - f->base[k].size) goto bad;
            for (int k = 0; k < f->partCount; k++)
                if (f->part[k].at < 0 || f->part[k].size < 0 || f->part[k].at > p->blobSize - f->part[k].size) goto bad;
        }
    }
    free(text.data);
    return p;
bad:
    free(text.data);
    freePatch(p);
    return NULL;
}

static Fighter *fighterOf(const Patch *p, const char *character) {
    for (int i = 0; i < p->fighterCount; i++)
        if (!strcmp(p->fighter[i].character, character)) return &p->fighter[i];
    return NULL;
}

static PartOf *partFor(const Patch *p, const char *character, uint32_t crc) {
    Fighter *f = fighterOf(p, character);
    for (int i = 0; f && i < f->partCount; i++)
        if (f->part[i].crc == crc) return &f->part[i];
    return NULL;
}

/* A delta copies stretches of the smaller combination and adds new bytes between them. */
static Bytes applyDelta(const byte *old, int oldSize, const byte *delta, int size) {
    Input in = {delta, size, 0, 0};
    Buffer out = {0};
    int source = 0;
    while (in.pos < in.size && !in.bad) {
        source += readSigned(&in);
        uint32_t length = readShort(&in), extra = readShort(&in);
        const byte *data = readBytes(&in, extra);
        if (in.bad || source < 0 || length > (uint32_t)oldSize || source > oldSize - (int)length) { in.bad = 1; break; }
        put(&out, old + source, length);
        put(&out, data, extra);
        source += length;
    }
    if (in.bad) { free(out.data); return (Bytes){NULL, 0}; }
    return (Bytes){out.data, out.size};
}

/* --- one fighter with all of its installed patches --- */

typedef struct { const char *key; uint32_t crc; Bytes data; } Version; /* key: the names of the larger patches in it */

typedef struct {
    char character[32];
    Patch **patch;
    char **tag; /* every tag of the installed patches of any fighter, and the usual ones */
    int patchCount, versionCount, badFiles, tagCount;
    Version *version; /* the original first, then by number of patches */
    Arena arena;
} Library;

static int wordCount(const char *key) {
    int count = *key != 0;
    for (; *key; key++) count += *key == ' ';
    return count;
}
static int hasWord(const char *key, const char *word) {
    size_t length = strlen(word);
    for (const char *at = key; *at;) {
        size_t size = strcspn(at, " ");
        if (size == length && !strncmp(at, word, size)) return 1;
        at += size + (at[size] == ' ');
    }
    return 0;
}

static Version *findVersion(const Library *l, const char *key) {
    for (int i = 0; i < l->versionCount; i++)
        if (!strcmp(l->version[i].key, key)) return &l->version[i];
    return NULL;
}
static Patch *findPatch(const Library *l, const char *name) {
    for (int i = 0; i < l->patchCount; i++)
        if (!strcmp(l->patch[i]->name, name)) return l->patch[i];
    return NULL;
}

static void closeLibrary(Library *l) {
    for (int i = 0; i < l->patchCount; i++) freePatch(l->patch[i]);
    for (int i = 0; i < l->versionCount; i++) free(l->version[i].data.data);
    release(&l->arena);
    memset(l, 0, sizeof *l);
}

/* --- tags: what the patch window groups patches under --- */

enum { TAG_LENGTH = 20 }; /* characters, as in export_mod.py; the patch window has room for 31 */

static int sameTag(const char *a, const char *b) {
    for (; *a && *b; a++, b++)
        if ((*a >= 'A' && *a <= 'Z' ? *a + 32 : *a) != (*b >= 'A' && *b <= 'Z' ? *b + 32 : *b)) return 0;
    return *a == *b;
}

/* The next tag of a list like "Rework|Extra buff", without the spaces around it, or NULL at the end. */
static char *nextTag(Arena *arena, const char **list, const char *between) {
    while (**list) {
        const char *at = *list;
        size_t size = strcspn(at, between);
        *list = at + size + (at[size] != 0);
        while (size && *at == ' ') at++, size--;
        while (size && at[size - 1] == ' ') size--;
        if (size) return print(arena, "%.*s", (int)size, at);
    }
    return NULL;
}

static int isStandardTag(const char *tag) { return sameTag(tag, "Default") || sameTag(tag, "Optional"); }

static void addTags(Library *l, const char *list) {
    for (char *tag; (tag = nextTag(&l->arena, &list, "|"));) {
        int known = isStandardTag(tag);
        for (int i = 0; i < l->tagCount; i++) known |= sameTag(l->tag[i], tag);
        if (known) continue;
        l->tag = grow(&l->arena, l->tag, l->tagCount, sizeof(char *));
        l->tag[l->tagCount++] = tag;
    }
}

/* Turns typed tags, separated by commas, into the list a patch file keeps. A tag that only differs in
   capitals from a known one is that one, as the window tells them apart. NULL and a problem if one cannot be used. */
static char *readTags(Arena *arena, const Library *l, const char *typed, char **problem) {
    char *out = "";
    *problem = NULL;
    for (char *tag; (tag = nextTag(arena, &typed, ","));) {
        int length = 0, usable = *tag != '-', twice = 0;
        if (isStandardTag(tag)) {
            *problem = print(arena, "Leave out the tag \"%s\". The patch gets Default or Optional from the \"On when it is added\" box.", tag);
            return NULL;
        }
        for (const char *at = tag; *at; at++) {
            byte c = (byte)*at;
            length += (c & 0xC0) != 0x80;
            usable &= c >= 0x80 || (c >= '0' && c <= '9') || (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || c == '_' || c == '-' || c == ' ';
        }
        if (!usable || length > TAG_LENGTH) {
            *problem = print(arena, "The tag \"%s\" cannot be used. A tag has up to %d letters, digits, spaces and hyphens. Put a comma between tags.",
                             tag, TAG_LENGTH);
            return NULL;
        }
        for (int i = 0; i < l->tagCount; i++) if (sameTag(l->tag[i], tag)) { tag = l->tag[i]; break; }
        const char *have = out;
        for (char *other; (other = nextTag(arena, &have, "|"));) twice |= sameTag(other, tag);
        if (!twice) out = print(arena, "%s%s%s", out, *out ? "|" : "", tag);
    }
    return out;
}

/* The tags of a patch as they are typed, without the Default or Optional every patch has. */
static char *typedTags(Arena *arena, const char *list) {
    char *out = "";
    for (char *tag; (tag = nextTag(arena, &list, "|"));)
        if (!isStandardTag(tag)) out = print(arena, "%s%s%s", out, *out ? ", " : "", tag);
    return out;
}

static void addPatchFile(Library *l, const char *folder, const char *file) {
    size_t length = strlen(file);
    if (length < 7 || strcmp(file + length - 6, ".patch")) return;
    Patch *p = readPatch(print(&l->arena, "%s/%s", folder, file), file);
    if (!p) { l->badFiles++; return; }
    addTags(l, p->tags);
    if (!fighterOf(p, l->character) || findPatch(l, p->name)) { freePatch(p); return; }
    l->patch = grow(&l->arena, l->patch, l->patchCount, sizeof(Patch *));
    l->patch[l->patchCount++] = p;
}

static int byLabel(const void *a, const void *b) {
    const Patch *x = *(Patch *const *)a, *y = *(Patch *const *)b;
    int first = !strncmp(x->name, "system.", 7), second = !strncmp(y->name, "system.", 7);
    return first != second ? first - second : strcmp(x->label, y->label);
}

/* Reads the original fighter and every patch for it. Returns 0 if the original is not there. */
static int openLibrary(Library *l, const char *data01, const char *patches, const char *character) {
    memset(l, 0, sizeof *l);
    snprintf(l->character, sizeof l->character, "%s", character);
    addTags(l, "Custom|Extra buff|New move|Reversion|Rework");
    Bytes stock = readAsset(print(&l->arena, "%s/characters-foits.gfs", data01), print(&l->arena, "characters/%s.foit", character));
    if (!stock.data) return 0;
    l->version = grow(&l->arena, NULL, 0, sizeof(Version));
    l->version[l->versionCount++] = (Version){"", checksum(stock.data, stock.size), stock};
#ifdef _WIN32
    WIN32_FIND_DATAW found;
    HANDLE search = FindFirstFileW(widePath(print(&l->arena, "%s/*.patch", patches)), &found);
    if (search != INVALID_HANDLE_VALUE) {
        do {
            char name[1024];
            if (WideCharToMultiByte(CP_UTF8, 0, found.cFileName, -1, name, sizeof name, NULL, NULL)) addPatchFile(l, patches, name);
        } while (FindNextFileW(search, &found));
        FindClose(search);
    }
#else
    DIR *folder = opendir(patches);
    for (struct dirent *entry; folder && (entry = readdir(folder));) addPatchFile(l, patches, entry->d_name);
    if (folder) closedir(folder);
#endif
    if (l->patchCount) qsort(l->patch, l->patchCount, sizeof *l->patch, byLabel);
    /* A combination stands on a smaller one, so go by the number of patches in it. */
    for (int words = 1, any = 1; any && words < 32; words++) {
        any = 0;
        for (int i = 0; i < l->patchCount; i++) {
            Fighter *f = fighterOf(l->patch[i], character);
            for (int k = 0; k < f->baseCount; k++) {
                Base *b = &f->base[k];
                any |= wordCount(b->key) > words;
                if (wordCount(b->key) != words || findVersion(l, b->key)) continue;
                Version *below = findVersion(l, b->below);
                if (!below || below->crc != b->belowCrc) continue;
                Bytes data = applyDelta(below->data.data, below->data.size, l->patch[i]->blob + b->at, b->size);
                if (!data.data) continue;
                if (checksum(data.data, data.size) != b->crc) { free(data.data); continue; }
                l->version = grow(&l->arena, l->version, l->versionCount, sizeof(Version));
                l->version[l->versionCount++] = (Version){b->key, b->crc, data};
            }
        }
    }
    return 1;
}

/* --- making a patch --- */

typedef struct { char *key, *what; double old, value; } Wanted; /* what: for messages, such as "s.HP: damage" */

typedef struct {
    const char *from; /* the name of the patch it starts from, or "" */
    const char *skip; /* the name of the patch being edited, which it does not conflict with */
    Wanted *wanted;
    int count;
} Request;

typedef struct { uint32_t crc; Buffer data; } Made;
typedef struct {
    char *problem;    /* why nothing could be made, or NULL */
    int bad;          /* the edit that cannot be made, or -1 */
    Made *made;
    Pair *need, *clash;
    char **note;      /* patches that change the same move and still go together with it */
    int madeCount, needCount, clashCount, noteCount;
    Arena arena;
} Result;

static void freeResult(Result *r) {
    for (int i = 0; i < r->madeCount; i++) free(r->made[i].data.data);
    release(&r->arena);
    memset(r, 0, sizeof *r);
    r->bad = -1;
}

static int sameNumber(double a, double b) { return (isnan(a) && isnan(b)) || fabs(a - b) <= 1e-5 * (1 + fabs(a)); }

/* The version a patch is shown on: the original, or the smallest one that a larger patch is in. */
static const Version *mainVersion(const Library *l, const Patch *from) {
    if (!from) return &l->version[0];
    for (int i = 0; i < l->versionCount; i++)
        if (from->large ? hasWord(l->version[i].key, from->name) : partFor(from, l->character, l->version[i].crc) != NULL)
            return &l->version[i];
    return NULL;
}

/* A version, with the edits of a patch that is not a version of its own. */
static View *viewOf(const Library *l, const Version *version, const Patch *with) {
    View *v = newView(version->data.data, version->data.size);
    int bad = 0;
    if (with && !with->large) {
        PartOf *part = partFor(with, l->character, version->crc);
        if (part) v->change = unpack(&v->arena, with->blob + part->at, part->size, &bad);
        else bad = 1;
    }
    if (bad || !rebuild(v)) { freeView(v); return NULL; }
    return v;
}

static Pair *addPair(Arena *arena, Pair **list, int *count, const char *with, const char *reason, int stock) {
    for (int i = 0; i < *count; i++)
        if (!strcmp((*list)[i].with, with)) return &(*list)[i];
    *list = grow(arena, *list, *count, sizeof(Pair));
    (*list)[*count] = (Pair){print(arena, "%s", with), print(arena, "%s", reason), stock};
    return &(*list)[(*count)++];
}

/* The first edit that this version does not have with the value it was made for, or -1. */
static int firstChanged(const View *v, const Request *q) {
    for (int i = 0; i < q->count; i++) {
        double now;
        if (!readKey(v, q->wanted[i].key, &now) || !sameNumber(now, q->wanted[i].old)) return i;
    }
    return -1;
}

static char *bothChange(Arena *arena, const Request *q, int edit) {
    return edit < 0 ? print(arena, "Both change the same part of the fighter.") : print(arena, "Both change %s.", q->wanted[edit].what);
}

/* The start and end of the state an edit is in. */
static int stateRange(const View *v, const char *key, int *start, int *end) {
    Spot spot;
    if (!findSpot(v, key, &spot)) return 0;
    *start = spot.state->at;
    *end = spot.state->end;
    return 1;
}

/* Whether a patch that is a list of edits changes anything in the states of the request. */
static int touches(const View *stock, const Change *c, const Request *q) {
    for (int i = 0; i < q->count; i++) {
        int start, end;
        if (strstr(q->wanted[i].key, "vars/") || strstr(q->wanted[i].key, ":box.") || isBoxSide(q->wanted[i].key) || !stateRange(stock, q->wanted[i].key, &start, &end)) return 1;
        for (int k = 0; k < c->edits; k++)
            if (c->edit[k].start < end && c->edit[k].end >= start) return 1;
    }
    return 0;
}

static int hitsIn(const Spot *spot) {
    int hits = 0;
    for (int p = 0; spot->frame >= 0 && p < spot->state->frame[spot->frame].partCount; p++) hits += spot->state->frame[spot->frame].part[p].hit != NULL;
    for (int p = 0; spot->frame < 0 && p < spot->state->tickCount; p++) hits += spot->state->tick[p].hit != NULL;
    return hits;
}

/* The first edit of a hit that the other version has a second copy of, such as one that is only used
   until an air dash. The copy would keep its own numbers. -1 without one. */
static int secondHit(const View *plain, const View *with, const Request *q) {
    Spot one, two;
    for (int i = 0; i < q->count; i++)
        if (!isBoxSide(q->wanted[i].key) && !strstr(q->wanted[i].key, ":box.") && findSpot(plain, q->wanted[i].key, &one) && one.hit && findSpot(with, q->wanted[i].key, &two) && hitsIn(&two) > hitsIn(&one)) return i;
    return -1;
}

/* Makes the change for every version, and finds the needs and conflicts. */
static Result make(const Library *l, const Request *q) {
    Result r = {0};
    Arena *a = &r.arena;
    r.bad = -1;
    const Patch *from = *q->from ? findPatch(l, q->from) : NULL;
    if (*q->from && !from) { r.problem = print(a, "The patch it starts from (%s) is not in the patches folder.", q->from); return r; }
    const Version *first = mainVersion(l, from);
    if (!first) { r.problem = print(a, "%s was made for another version of the game or of the mod.", from->label); return r; }

    /* What comes with the patch it starts from. */
    if (from && from->large)
        addPair(a, &r.need, &r.needCount, from->name, "It changes numbers inside that patch.", 0);
    else if (from) {
        for (int i = 0; i < from->needCount; i++) addPair(a, &r.need, &r.needCount, from->need[i].with, from->need[i].reason, from->need[i].stock);
        addPair(a, &r.clash, &r.clashCount, from->name, "This is a changed copy of that patch, so only one of them can be on.", 0);
        for (int i = 0; i < from->clashCount; i++)
            if (strcmp(from->clash[i].with, q->skip)) addPair(a, &r.clash, &r.clashCount, from->clash[i].with, from->clash[i].reason, 0);
        for (int i = 0; i < l->patchCount; i++)
            for (int k = 0; k < l->patch[i]->clashCount; k++)
                if (!strcmp(l->patch[i]->clash[k].with, from->name) && strcmp(l->patch[i]->name, q->skip))
                    addPair(a, &r.clash, &r.clashCount, l->patch[i]->name, l->patch[i]->clash[k].reason, 0);
    }

    for (int turn = -1; turn < l->versionCount; turn++) {
        const Version *version = turn < 0 ? first : &l->version[turn];
        if (turn >= 0 && version == first) continue;
        if (from && from->large && !hasWord(version->key, from->name)) continue;
        if (from && !from->large && !partFor(from, l->character, version->crc)) continue;
        int apart = 0;
        for (int i = 0; i < r.clashCount; i++) apart |= hasWord(version->key, r.clash[i].with);
        if (apart) continue;
        View *v = viewOf(l, version, from);
        int changed = v ? firstChanged(v, q) : -1;
        /* The larger patches in this version that are not in the first one. */
        const char *others[32];
        int otherCount = 0;
        for (const char *at = version->key; *at && otherCount < 32;) {
            size_t size = strcspn(at, " ");
            char *name = print(a, "%.*s", (int)size, at);
            if (!hasWord(first->key, name)) others[otherCount++] = name;
            at += size + (at[size] == ' ');
        }
        if (!v || changed >= 0) {
            if (version == first) {
                r.bad = changed;
                r.problem = changed < 0 ? print(a, "This fighter could not be read.")
                                        : print(a, "%s is not what this patch was made for.", q->wanted[changed].what);
                freeView(v);
                return r;
            }
            for (int i = 0; i < otherCount; i++) addPair(a, &r.clash, &r.clashCount, others[i], bothChange(a, q, changed), 0);
            freeView(v);
            continue;
        }
        if (version != first && otherCount == 1 && turn >= 0) {
            /* Not a conflict, but worth knowing: the same move is different with that patch. */
            View *plain = viewOf(l, first, from);
            int copy = plain ? secondHit(plain, v, q) : -1;
            if (copy >= 0) {
                addPair(a, &r.clash, &r.clashCount, others[0], bothChange(a, q, copy), 0);
                freeView(plain), freeView(v);
                continue;
            }
            for (int i = 0; plain && i < q->count; i++) {
                int s1, e1, s2, e2;
                if (stateRange(v, q->wanted[i].key, &s1, &e1) && stateRange(plain, q->wanted[i].key, &s2, &e2)
                    && (e1 - s1 != e2 - s2 || memcmp(v->data + s1, plain->data + s2, e1 - s1))) {
                    Patch *p = findPatch(l, others[0]);
                    r.note = grow(a, r.note, r.noteCount, sizeof(char *));
                    r.note[r.noteCount++] = print(a, "%s", p ? p->label : others[0]);
                    break;
                }
            }
            freeView(plain);
        }
        for (int i = 0; i < q->count; i++) {
            if (writeKey(v, q->wanted[i].key, q->wanted[i].value)) continue;
            r.bad = i;
            r.problem = print(a, "%s cannot be set to %g.", q->wanted[i].what, q->wanted[i].value);
            freeView(v);
            return r;
        }
        for (int i = 0; i < q->count; i++) {
            if (boxIsRight(v, q->wanted[i].key)) continue;
            r.bad = i;
            r.problem = print(a, "%s would leave the box without a size.", q->wanted[i].what);
            freeView(v);
            return r;
        }
        /* The list of edits has to give exactly the fighter that was edited. */
        byte *edited = malloc(v->size + 1);
        int size = v->size;
        memcpy(edited, v->data, size);
        int same = rebuild(v) && v->size == size && !memcmp(v->data, edited, size);
        free(edited);
        if (!same) { r.problem = print(a, "The change could not be written safely."); freeView(v); return r; }

        for (int i = 0; i < l->patchCount && q->count; i++) {
            const Patch *p = l->patch[i];
            PartOf *part = partFor(p, l->character, version->crc);
            int known = p == from || !strcmp(p->name, q->skip) || !part;
            for (int k = 0; k < r.clashCount; k++) known |= !strcmp(r.clash[k].with, p->name);
            if (known) continue;
            Arena own = {0};
            int bad = 0, field = -1, clash;
            Change c = unpack(&own, p->blob + part->at, part->size, &bad);
            clash = !bad && overlap(&v->change, &c);
            /* The same value can also be changed through another number of the move. */
            if (version == first && !bad) {
                View *plain = viewOf(l, version, NULL);
                if (plain && touches(plain, &c, q) && (!from || from->large || clash)) {
                    View *with = viewOf(l, version, p);
                    field = with ? firstChanged(with, q) : -1;
                    if (with && field < 0) field = secondHit(plain, with, q);
                    clash |= field >= 0;
                    int start, end, close = 0;
                    for (int w = 0; w < q->count; w++)
                        for (int k = 0; k < c.edits && stateRange(plain, q->wanted[w].key, &start, &end); k++)
                            close |= c.edit[k].start < end && c.edit[k].end >= start;
                    if (!clash && close) {
                        r.note = grow(a, r.note, r.noteCount, sizeof(char *));
                        r.note[r.noteCount++] = print(a, "%s", p->label);
                    }
                    freeView(with);
                }
                freeView(plain);
            }
            if (clash) addPair(a, &r.clash, &r.clashCount, p->name, bothChange(a, q, field), 0);
            release(&own);
        }
        r.made = grow(a, r.made, r.madeCount, sizeof(Made));
        r.made[r.madeCount] = (Made){version->crc, {0}};
        pack(&r.made[r.madeCount++].data, &v->change);
        freeView(v);
    }
    return r;
}

/* --- the file --- */

static void numberText(char *to, size_t size, double value) {
    if (isnan(value)) snprintf(to, size, "none");
    else if (value == floor(value) && fabs(value) < 1e15) snprintf(to, size, "%.0f", value);
    else snprintf(to, size, "%.9g", value);
}

static Buffer patchBytes(const Library *l, const Request *q, const Result *r, const char *name, const char *label, const char *title,
                         const char *tags, int on) {
    Buffer head = {0}, blob = {0}, out = {0};
    const Patch *from = *q->from ? findPatch(l, q->from) : NULL;
    Arena a = {0};
    putText(&head, name);
    putNumber(&head, 1000); /* after the package's own patches in the window */
    putNumber(&head, 0);
    putNumber(&head, on);
    putText(&head, label);
    putText(&head, title);
    putText(&head, from && !from->large ? from->script : "");
    putText(&head, print(&a, "%s%s%s", on ? "Default" : "Optional", *tags ? "|" : "", tags));
    putText(&head, "");
    putNumber(&head, r->needCount);
    for (int i = 0; i < r->needCount; i++) putText(&head, r->need[i].with), putText(&head, r->need[i].reason), putNumber(&head, r->need[i].stock);
    putNumber(&head, r->clashCount);
    for (int i = 0; i < r->clashCount; i++) putText(&head, r->clash[i].with), putText(&head, r->clash[i].reason);
    putNumber(&head, 1);
    putText(&head, l->character);
    putNumber(&head, 0);
    putNumber(&head, r->madeCount);
    for (int i = 0; i < r->madeCount; i++) {
        putNumber(&head, r->made[i].crc);
        putNumber(&head, blob.size);
        putNumber(&head, r->made[i].data.size);
        put(&blob, r->made[i].data.data, r->made[i].data.size);
    }
    /* The mod stops reading before this. With it, the patch can be opened and changed again. */
    Buffer recipe = {0};
    char line[600], old[40], value[40];
    snprintf(line, sizeof line, "MAKER1\nfrom\t%s\n", q->from);
    put(&recipe, line, (int)strlen(line));
    for (int i = 0; i < q->count; i++) {
        numberText(old, sizeof old, q->wanted[i].old);
        numberText(value, sizeof value, q->wanted[i].value);
        snprintf(line, sizeof line, "edit\t%s\t%s\t%s\n", q->wanted[i].key, old, value);
        put(&recipe, line, (int)strlen(line));
    }
    put(&recipe, "", 1);
    putText(&head, (char *)recipe.data);
    Buffer body = {0};
    putNumber(&body, head.size);
    put(&body, head.data, head.size);
    squeeze(&body, blob.data, blob.size);
    put(&out, "SKUGPTC4", 8);
    putNumber(&out, checksum(body.data, body.size));
    put(&out, body.data, body.size);
    free(head.data), free(blob.data), free(body.data), free(recipe.data);
    release(&a);
    return out;
}

/* Reads the edits back out of a patch the maker made. The strings live in the arena. */
static int readRecipe(Arena *arena, const char *recipe, char **from, Wanted **wanted, int *count) {
    *from = "";
    *wanted = NULL;
    *count = 0;
    if (strncmp(recipe, "MAKER1\n", 7)) return 0;
    for (const char *line = recipe + 7; *line;) {
        size_t size = strcspn(line, "\n");
        char *own = print(arena, "%.*s", (int)size, line), *cell[4] = {own};
        int cells = 1;
        for (char *at = own; *at && cells < 4; at++)
            if (*at == '\t') *at = 0, cell[cells++] = at + 1;
        if (!strcmp(cell[0], "from") && cells > 1) *from = cell[1];
        if (!strcmp(cell[0], "edit") && cells > 3) {
            *wanted = grow(arena, *wanted, *count, sizeof(Wanted));
            (*wanted)[(*count)++] = (Wanted){cell[1], cell[1], strcmp(cell[2], "none") ? atof(cell[2]) : NAN, atof(cell[3])};
        }
        line += size + (line[size] == '\n');
    }
    return 1;
}

#endif
