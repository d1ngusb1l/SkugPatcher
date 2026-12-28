/* The Hitboxes page: a pose with its picture and boxes, in layers that can be hidden, and boxes that
   can be dragged. Part of patch_maker.c, which owns the edits, the moves and the windows.

   A drag first plans where the boxes would go. The plan is drawn while the mouse moves, and only
   letting go turns it into edits, one for each side of a box that ends up somewhere else. */

enum { LAYER_SPRITE, LAYER_ATTACK, LAYER_HURT, LAYER_PUSH, LAYER_BEFORE, LAYERS };
enum { SIDE_TOP = 1, SIDE_BOTTOM = 2, SIDE_LEFT = 4, SIDE_RIGHT = 8, MOVE_BOX = 15 };
enum { MAX_POSES = 1000, MAX_PLAN = 2000 };

typedef struct { int frame, sprite, start, ticks; } Pose; /* start: the tick it is first seen */
typedef struct { int frame, sprite, group, box; RECT to; } Planned;
typedef struct { double scale, x, y; } Lens; /* where the fighter's origin is on the canvas */

static Art art;
static BOOL hasArt;
static Pose poses[MAX_POSES];
static int poseCount, pose;
static Table *poseTable;
static State *poseState;
static BOOL layerOn[LAYERS] = {TRUE, TRUE, TRUE, FALSE, TRUE}, wholeHit;
static int boxGroup = -1, boxIndex = -1;
static Planned plan[MAX_PLAN];
static int planned;
static double zoom = 1, panX, panY; /* 1 fits the whole move */
static struct { BOOL on, moved, pan; int part, x, y, again; double panX, panY; } drag;

static const View *shownView(void) { return after ? after : before; }

static RECT boxOf(const View *v, int sprite, int group, int box) {
    int at = v->foit.sprite[sprite - 1].box[group] + 16 * box;
    return (RECT){(int)get(v->data, at + 8, 4), (int)get(v->data, at, 4), (int)get(v->data, at + 12, 4), (int)get(v->data, at + 4, 4)};
}
static int boxesOf(int sprite, int group) { return before->foit.sprite[sprite - 1].count[group]; }

/* A box as it is now, or as the drag would leave it. */
static RECT presentBox(int sprite, int group, int box) {
    for (int i = 0; i < planned; i++)
        if (plan[i].sprite == sprite && plan[i].group == group && plan[i].box == box) return plan[i].to;
    return boxOf(shownView(), sprite, group, box);
}

/* --- poses --- */

static int ticksOf(const View *v, const State *s, int frame) {
    return isInstant(v, &s->frame[frame].part[0]) ? 0 : s->frame[frame].part[0].ticks;
}

static void listPoses(Table *table, State *state) {
    int tick = 0;
    BOOL same = state == poseState;
    poseTable = table;
    poseState = state;
    poseCount = 0;
    for (int i = 0; state && i < state->frameCount && poseCount < MAX_POSES; i++) {
        BOOL instant = isInstant(before, &state->frame[i].part[0]);
        int sprite = poseOf(before, state, i), ticks = ticksOf(before, state, i);
        /* A frame that only runs a script is not seen, unless it is all there is. */
        if (sprite && !(instant && !state->frame[i].sprite[1])) poses[poseCount++] = (Pose){i, sprite, tick, ticks};
        tick += ticks;
    }
    if (!same) pose = 0, boxGroup = boxIndex = -1, zoom = 1, panX = panY = 0;
    if (pose >= poseCount) pose = max(0, poseCount - 1);
}

/* The poses that change together with the shown one: those of the same hit. */
static int hitPoses(int *list, int room) {
    Spot spot;
    char key[300];
    int count = 0;
    for (int i = 0; poseCount && i <= poses[pose].frame; i++)
        for (int p = 0; p < poseState->frame[i].partCount; p++) {
            if (!poseState->frame[i].part[p].hit) continue;
            snprintf(key, sizeof key, "%s%s/f%d/p%d/hit", poseTable->prefix, poseState->name, i, p);
            int found[64], many = findSpot(before, key, &spot) ? hitSprites(before, &spot, found, 64) : 0;
            for (int n = 0; n < many; n++)
                if (found[n] == poses[pose].sprite) { count = min(many, room); memcpy(list, found, count * sizeof *list); }
        }
    if (!count && poseCount) list[count++] = poses[pose].sprite;
    return count;
}
static int frameOf(int sprite) {
    for (int i = 0; i < poseCount; i++) if (poses[i].sprite == sprite) return poses[i].frame;
    return -1;
}

/* --- planning a change --- */

static void planBox(int sprite, int group, int box, RECT to) {
    RECT now = boxOf(shownView(), sprite, group, box);
    int frame = frameOf(sprite);
    if (EqualRect(&now, &to) || frame < 0 || planned == MAX_PLAN) return;
    plan[planned++] = (Planned){frame, sprite, group, box, to};
}
static LONG *sideOf(RECT *r, int part) { return part == SIDE_TOP ? &r->top : part == SIDE_BOTTOM ? &r->bottom : part == SIDE_LEFT ? &r->left : &r->right; }

/* Moves one side, and stops one pixel before the opposite one. */
static void pushSide(RECT *r, int part, int to) {
    if (part == SIDE_TOP) r->top = min(to, r->bottom - 1);
    if (part == SIDE_BOTTOM) r->bottom = max(to, r->top + 1);
    if (part == SIDE_LEFT) r->left = min(to, r->right - 1);
    if (part == SIDE_RIGHT) r->right = max(to, r->left + 1);
}

/* Moves the outer edge of all attack boxes of a pose: a box at the edge follows, and none stays outside. */
static void planEdge(int sprite, int part, int by) {
    RECT now[64];
    int count = min(64, boxesOf(sprite, 0)), sign = part == SIDE_TOP || part == SIDE_LEFT ? -1 : 1, edge = 0;
    for (int b = 0; b < count; b++) {
        now[b] = presentBox(sprite, 0, b);
        int at = *sideOf(&now[b], part);
        if (!b || at * sign > edge * sign) edge = at;
    }
    for (int b = 0; b < count; b++) {
        int at = *sideOf(&now[b], part);
        if (at != edge && at * sign <= (edge + by) * sign) continue;
        pushSide(&now[b], part, edge + by);
        for (int i = 0; i < planned; i++) /* a corner plans two sides of the same box */
            if (plan[i].sprite == sprite && !plan[i].group && plan[i].box == b) { plan[i].to = now[b]; goto next; }
        planBox(sprite, 0, b, now[b]);
    next:;
    }
}

static void planMove(int part, int x, int y) {
    planned = 0;
    if (boxGroup < 0 || !poseCount) return;
    if (wholeHit && boxGroup == 0) {
        int list[64], count = hitPoses(list, 64);
        for (int i = 0; i < count; i++) {
            if (part == MOVE_BOX)
                for (int b = 0; b < boxesOf(list[i], 0); b++) {
                    RECT r = boxOf(shownView(), list[i], 0, b);
                    OffsetRect(&r, x, y);
                    planBox(list[i], 0, b, r);
                }
            else for (int side = 1; side < 16; side <<= 1) if (part & side) planEdge(list[i], side, side < SIDE_LEFT ? y : x);
        }
        return;
    }
    int sprite = poses[pose].sprite;
    RECT r = boxOf(shownView(), sprite, boxGroup, boxIndex);
    if (part == MOVE_BOX) OffsetRect(&r, x, y);
    else for (int side = 1; side < 16; side <<= 1) if (part & side) pushSide(&r, side, *sideOf(&r, side) + (side < SIDE_LEFT ? y : x));
    planBox(sprite, boxGroup, boxIndex, r);
}

/* The edit that already changes this side of this pose, whichever move it was made in. */
static Wanted *findSide(const BoxSide *wanted) {
    for (int i = 0; i < editCount; i++) {
        Spot spot;
        BoxSide b;
        if (isBoxSide(edits[i].key) && findSpot(before, edits[i].key, &spot) && findBoxSide(before, edits[i].key, &spot, &b)
            && !memcmp(&b, wanted, sizeof b)) return &edits[i];
    }
    return NULL;
}

/* Turns the plan into edits. Undo takes back everything with the same key in one step. */
static void keepPlan(const char *undoKey) {
    if (!planned) return;
    if (editCount + 4 * planned > MAX_EDITS) {
        planned = 0;
        MessageBoxW(window, L"This patch already has as many changes as fit in one.", L"Patch maker", MB_OK | MB_ICONINFORMATION);
        return;
    }
    remember(undoKey);
    for (int i = 0; i < planned; i++) {
        const Planned *p = &plan[i];
        RECT now = boxOf(shownView(), p->sprite, p->group, p->box);
        const LONG was[4] = {now.top, now.bottom, now.left, now.right}, to[4] = {p->to.top, p->to.bottom, p->to.left, p->to.right};
        for (int side = 0; side < 4; side++) {
            char key[300];
            BoxSide b = {p->sprite, p->group, p->box, side};
            if (was[side] == to[side]) continue;
            Wanted *known = findSide(&b);
            if (known) snprintf(key, sizeof key, "%s", known->key);
            else snprintf(key, sizeof key, "%s%s/f%d/p0:%s%d.%s", poseTable->prefix, poseState->name, p->frame, GROUPS[p->group], p->box + 1, SIDES[side]);
            setEdit(key, side < 2 ? -to[side] : to[side]);
        }
    }
    planned = 0;
    refreshAfter();
    later();
    showBoxNumbers();
    redrawViews();
}

/* A number typed for a box always counts from where it was when the typing began, as 1 and 12 on the
   way to 120 would push other boxes together for good. */
static void beginTyping(void) {
    forgetSnapshot(&typing);
    typing = copyEdits(edits, editCount);
    *undoKey = 0;
}
static void keepTyped(const char *key) {
    if (planned) keepPlan(key);
    else later(), redrawViews(); /* back to the number it had */
}

/* Moves an outer edge of the hit shown on the first page to a number. Up counts as positive. */
static void moveHitEdge(int edge, int to) {
    static const int PART[] = {SIDE_RIGHT, SIDE_LEFT, SIDE_TOP, SIDE_BOTTOM};
    Spot spot;
    int list[64], count = hit >= 0 && findSpot(before, hits[hit].path, &spot) ? hitSprites(before, &spot, list, 64) : 0;
    if (!count) return;
    remember("edge");
    restoreEdits(&typing);
    refreshAfter();
    listPoses(spot.table, spot.state);
    int by = (edge < 2 ? to : -to) - outerEdge(shownView(), list[0], edge);
    planned = 0;
    for (int i = 0; by && i < count; i++) planEdge(list[i], PART[edge], by);
    keepTyped("edge");
}

/* --- drawing --- */

static const COLORREF GROUP_COLOUR[] = {RGB(214, 30, 30), RGB(20, 120, 215), RGB(200, 150, 0)};

static struct { int sprite; Picture picture; } pictures[2]; /* one for each page that shows a pose */
static void forgetPictures(void) {
    for (int i = 0; i < 2; i++) free(pictures[i].picture.pixel), memset(&pictures[i], 0, sizeof pictures[i]);
}
static const Picture *pictureOf(int which, int sprite) {
    if (pictures[which].sprite != sprite) {
        free(pictures[which].picture.pixel);
        pictures[which].picture = hasArt ? drawSprite(&art, before, sprite) : (Picture){0};
        pictures[which].sprite = sprite;
    }
    return &pictures[which].picture;
}

/* The space a pose takes: its boxes before and after, and its picture. */
static void spaceOf(int sprite, const Picture *p, RECT *all) {
    for (int g = 0; g < 3; g++)
        for (int b = 0; b < boxesOf(sprite, g); b++) {
            RECT was = boxOf(before, sprite, g, b), now = boxOf(shownView(), sprite, g, b);
            UnionRect(all, all, &was), UnionRect(all, all, &now);
        }
    if (p && p->pixel) {
        RECT r = {p->left, p->top, p->left + p->width, p->top + p->height};
        UnionRect(all, all, &r);
    }
}
static Lens lensFor(RECT all, int width, int height, double times, double x, double y) {
    double fit = min((width - 24.0) / max(1, all.right - all.left), (height - 24.0) / max(1, all.bottom - all.top));
    if (fit > 2) fit = 2;
    Lens l = {fit * times, 0, 0};
    l.x = width / 2.0 - (all.left + all.right) / 2.0 * l.scale + x;
    l.y = height / 2.0 - (all.top + all.bottom) / 2.0 * l.scale + y;
    return l;
}
static RECT seen(const Lens *l, RECT r) {
    return (RECT){(int)floor(l->x + r.left * l->scale), (int)floor(l->y + r.top * l->scale), (int)floor(l->x + r.right * l->scale), (int)floor(l->y + r.bottom * l->scale)};
}

/* Four samples a pixel, so that thin outlines stay whole when the picture is made smaller. */
static void paintPicture(uint32_t *to, int width, int height, const Picture *p, const Lens *l) {
    for (int y = 0; p->pixel && y < height; y++)
        for (int x = 0; x < width; x++) {
            int sum[4] = {0};
            for (int k = 0; k < 4; k++) {
                int from = (int)floor((x + .25 + k % 2 * .5 - l->x) / l->scale) - p->left, row = (int)floor((y + .25 + k / 2 * .5 - l->y) / l->scale) - p->top;
                if (from < 0 || row < 0 || from >= p->width || row >= p->height) continue;
                uint32_t c = p->pixel[row * p->width + from];
                for (int n = 0; n < 4; n++) sum[n] += c >> 8 * n & 255;
            }
            if (!sum[3]) continue;
            uint32_t *at = &to[y * width + x], out = 0;
            for (int n = 0; n < 3; n++) out |= (uint32_t)((sum[n] + (*at >> 8 * n & 255) * (1020 - sum[3]) / 255 + 2) / 4) << 8 * n;
            *at = out;
        }
}
static void tint(uint32_t *to, int width, int height, RECT r, COLORREF colour, int part) {
    uint32_t c[3] = {GetBValue(colour), GetGValue(colour), GetRValue(colour)};
    for (int y = max(0, r.top); y < min(height, r.bottom); y++)
        for (int x = max(0, r.left); x < min(width, r.right); x++) {
            uint32_t *at = &to[y * width + x], out = 0;
            for (int n = 0; n < 3; n++) out |= ((*at >> 8 * n & 255) * (256 - part) + c[n] * part) >> 8 << 8 * n;
            *at = out;
        }
}
static void outline(HDC dc, RECT r, COLORREF colour, int thick, BOOL dotted) {
    LOGBRUSH brush = {BS_SOLID, colour, 0};
    HPEN pen = dotted ? ExtCreatePen(PS_COSMETIC | PS_DOT, 1, &brush, 0, NULL) : CreatePen(PS_INSIDEFRAME, thick, colour);
    HGDIOBJ old = SelectObject(dc, pen), fill = SelectObject(dc, GetStockObject(NULL_BRUSH));
    Rectangle(dc, r.left, r.top, max(r.left + 2, r.right), max(r.top + 2, r.bottom));
    SelectObject(dc, old), SelectObject(dc, fill);
    DeleteObject(pen);
}

/* What is selected: a box, or all attack boxes of the pose. */
static BOOL selectedBox(RECT *out) {
    if (boxGroup < 0 || !poseCount || boxIndex >= boxesOf(poses[pose].sprite, boxGroup)) return FALSE;
    if (!wholeHit || boxGroup) { *out = presentBox(poses[pose].sprite, boxGroup, boxIndex); return TRUE; }
    for (int b = 0; b < boxesOf(poses[pose].sprite, 0); b++) {
        RECT r = presentBox(poses[pose].sprite, 0, b);
        *out = b ? (RECT){min(out->left, r.left), min(out->top, r.top), max(out->right, r.right), max(out->bottom, r.bottom)} : r;
    }
    return TRUE;
}

static void drawPose(HDC dc, int width, int height, int which, int sprite, const Lens *l, BOOL handles) {
    BITMAPINFO info = {{sizeof info.bmiHeader, width, -height, 1, 32, BI_RGB, 0, 0, 0, 0, 0}, {{0}}};
    uint32_t *pixel;
    HBITMAP canvas = CreateDIBSection(dc, &info, DIB_RGB_COLORS, (void **)&pixel, NULL, 0);
    if (!canvas) return;
    HDC memory = CreateCompatibleDC(dc);
    HGDIOBJ old = SelectObject(memory, canvas);
    for (int i = 0; i < width * height; i++) pixel[i] = 0xF4F4F4;
    int ground = (int)floor(l->y);
    if (ground >= 0 && ground < height) for (int x = 0; x < width; x++) pixel[ground * width + x] = 0xB8B8B8;
    if (layerOn[LAYER_SPRITE]) paintPicture(pixel, width, height, pictureOf(which, sprite), l);
    static const int ORDER[] = {2, 1, 0};
    for (int i = 0; i < 3; i++)
        for (int b = 0; layerOn[LAYER_ATTACK + ORDER[i]] && b < boxesOf(sprite, ORDER[i]); b++)
            tint(pixel, width, height, seen(l, presentBox(sprite, ORDER[i], b)), GROUP_COLOUR[ORDER[i]], ORDER[i] ? 38 : 90);
    GdiFlush();
    for (int i = 0; i < 3; i++)
        for (int b = 0; layerOn[LAYER_ATTACK + ORDER[i]] && b < boxesOf(sprite, ORDER[i]); b++) {
            RECT was = boxOf(before, sprite, ORDER[i], b), now = presentBox(sprite, ORDER[i], b);
            outline(memory, seen(l, now), GROUP_COLOUR[ORDER[i]], ORDER[i] ? 1 : 2, FALSE);
            if (layerOn[LAYER_BEFORE] && !EqualRect(&was, &now)) outline(memory, seen(l, was), RGB(40, 40, 40), 1, TRUE);
        }
    RECT chosen;
    if (handles && selectedBox(&chosen)) {
        RECT r = seen(l, chosen);
        int size = scale(4), xs[3] = {r.left, (r.left + r.right) / 2, r.right}, ys[3] = {r.top, (r.top + r.bottom) / 2, r.bottom};
        outline(memory, (RECT){r.left - 1, r.top - 1, r.right + 1, r.bottom + 1}, RGB(0, 0, 0), 2, FALSE);
        for (int i = 0; i < 9; i++) {
            if (i == 4) continue;
            Rectangle(memory, xs[i % 3] - size, ys[i / 3] - size, xs[i % 3] + size, ys[i / 3] + size);
        }
    }
    BitBlt(dc, 0, 0, width, height, memory, 0, 0, SRCCOPY);
    SelectObject(memory, old);
    DeleteObject(canvas);
    DeleteDC(memory);
}

static void drawNothing(HDC dc, RECT area, const wchar_t *why) {
    FillRect(dc, &area, GetSysColorBrush(COLOR_WINDOW));
    SetBkMode(dc, TRANSPARENT);
    SelectObject(dc, font);
    SetTextColor(dc, GREY);
    area.left += scale(8), area.right -= scale(8), area.top += scale(20);
    DrawTextW(dc, why, -1, &area, DT_CENTER | DT_WORDBREAK);
}

/* The small one on the first page. */
static void drawPicture(HDC dc, RECT area) {
    Spot spot;
    int sprite;
    if (!before || hit < 0 || !findSpot(before, hits[hit].path, &spot) || !hitSprites(before, &spot, &sprite, 1)) {
        drawNothing(dc, area, hitCount ? L"No hitbox to show" : L"This has no hit. Its other numbers are under All values.");
        return;
    }
    RECT all = {0, 0, 0, 0};
    spaceOf(sprite, pictureOf(0, sprite), &all);
    Lens l = lensFor(all, area.right, area.bottom, 1, 0, 0);
    drawPose(dc, area.right, area.bottom, 0, sprite, &l, FALSE);
}

/* The same size and place for every pose, and for a box that was dragged away, so nothing jumps. */
static Lens viewerLens(int width, int height) {
    RECT all = {-60, -200, 60, 10};
    for (int i = 0; i < poseCount; i++) {
        Layer layer[8];
        int from;
        Picture p = placeSprite(before, poses[i].sprite, layer, &from);
        RECT r = {p.left, p.top, p.left + p.width, p.top + p.height};
        if (hasArt && p.width) UnionRect(&all, &all, &r);
        for (int g = 0; g < 3; g++)
            for (int b = 0; b < boxesOf(poses[i].sprite, g); b++) {
                r = boxOf(before, poses[i].sprite, g, b);
                UnionRect(&all, &all, &r);
            }
    }
    return lensFor(all, width, height, zoom, panX, panY);
}

/* --- the mouse and the keys --- */

/* The part of a rectangle on screen that is under the mouse, or 0. */
static int partAt(RECT r, int x, int y) {
    int reach = scale(6);
    if (x < r.left - reach || x > r.right + reach || y < r.top - reach || y > r.bottom + reach) return 0;
    int part = 0, across = r.right - r.left, high = r.bottom - r.top;
    if (abs(x - r.left) <= reach && (x <= r.left || across > 3 * reach)) part |= SIDE_LEFT;
    else if (abs(x - r.right) <= reach) part |= SIDE_RIGHT;
    if (abs(y - r.top) <= reach && (y <= r.top || high > 3 * reach)) part |= SIDE_TOP;
    else if (abs(y - r.bottom) <= reach) part |= SIDE_BOTTOM;
    return part ? part : MOVE_BOX;
}

/* The boxes under the mouse: hitboxes first, then smaller ones. */
static int boxesAt(const Lens *l, int x, int y, int (*out)[2], int room) {
    int count = 0;
    for (int g = 0; g < 3; g++) {
        int first = count;
        double sizes[64];
        for (int b = 0; layerOn[LAYER_ATTACK + g] && b < boxesOf(poses[pose].sprite, g) && count < room; b++) {
            RECT r = presentBox(poses[pose].sprite, g, b), s = seen(l, r);
            if (x < s.left || x >= max(s.right, s.left + 3) || y < s.top || y >= max(s.bottom, s.top + 3)) continue;
            double size = (double)(r.right - r.left) * (r.bottom - r.top);
            int at = count++;
            for (; at > first && sizes[at - 1] > size; at--) sizes[at] = sizes[at - 1], out[at][0] = out[at - 1][0], out[at][1] = out[at - 1][1];
            sizes[at] = size, out[at][0] = g, out[at][1] = b;
        }
    }
    return count;
}

static void selectBox(int group, int box) {
    boxGroup = group, boxIndex = box;
    showBoxNumbers();
    redrawViews();
}
static void showPose(int index) {
    if (!poseCount) return;
    pose = max(0, min(poseCount - 1, index));
    if (boxGroup >= 0 && boxIndex >= boxesOf(poses[pose].sprite, boxGroup)) boxGroup = boxIndex = -1;
    listBoxes();
    redrawViews();
}

static void setPointer(HWND canvas, int x, int y) {
    RECT area, r;
    GetClientRect(canvas, &area);
    Lens l = viewerLens(area.right, area.bottom);
    int under[64][2], part = selectedBox(&r) ? partAt(seen(&l, r), x, y) : 0;
    const wchar_t *shape = (LPCWSTR)IDC_ARROW;
    if (part == MOVE_BOX) shape = (LPCWSTR)IDC_SIZEALL;
    else if (part == (SIDE_LEFT | SIDE_TOP) || part == (SIDE_RIGHT | SIDE_BOTTOM)) shape = (LPCWSTR)IDC_SIZENWSE;
    else if (part == (SIDE_RIGHT | SIDE_TOP) || part == (SIDE_LEFT | SIDE_BOTTOM)) shape = (LPCWSTR)IDC_SIZENESW;
    else if (part & (SIDE_LEFT | SIDE_RIGHT)) shape = (LPCWSTR)IDC_SIZEWE;
    else if (part) shape = (LPCWSTR)IDC_SIZENS;
    else if (poseCount && boxesAt(&l, x, y, under, 64)) shape = (LPCWSTR)IDC_HAND;
    SetCursor(LoadCursorW(NULL, shape));
}

static LRESULT CALLBACK canvasHandle(HWND self, UINT type, WPARAM w, LPARAM l) {
    int x = GET_X_LPARAM(l), y = GET_Y_LPARAM(l), under[64][2];
    RECT area, r;
    GetClientRect(self, &area);
    switch (type) {
    case WM_ERASEBKGND: return 1;
    case WM_PAINT:
        {
            PAINTSTRUCT paint;
            HDC dc = BeginPaint(self, &paint);
            if (!before || !poseCount) drawNothing(dc, area, L"This has no poses to show.");
            else {
                Lens lens = viewerLens(area.right, area.bottom);
                drawPose(dc, area.right, area.bottom, 1, poses[pose].sprite, &lens, TRUE);
                if (!hasArt || !pictureOf(1, poses[pose].sprite)->pixel) {
                    SetBkMode(dc, TRANSPARENT);
                    SelectObject(dc, font);
                    SetTextColor(dc, GREY);
                    TextOutW(dc, scale(8), scale(6), hasArt ? L"This pose has no picture." : L"The pictures were not found in data01.", hasArt ? 25 : 38);
                }
            }
            if (GetFocus() == self) DrawFocusRect(dc, &area);
            EndPaint(self, &paint);
        }
        return 0;
    case WM_SETFOCUS: case WM_KILLFOCUS: InvalidateRect(self, NULL, FALSE); return 0;
    case WM_GETDLGCODE: return DLGC_WANTARROWS;
    case WM_SETCURSOR: if (LOWORD(l) == HTCLIENT) return TRUE; break;
    case WM_LBUTTONDOWN: case WM_MBUTTONDOWN: case WM_RBUTTONDOWN:
        {
            SetFocus(self);
            if (!before || !poseCount || drag.on) return 0;
            Lens lens = viewerLens(area.right, area.bottom);
            memset(&drag, 0, sizeof drag);
            drag.on = TRUE, drag.x = x, drag.y = y, drag.panX = panX, drag.panY = panY, drag.again = -1;
            int count = type == WM_LBUTTONDOWN ? boxesAt(&lens, x, y, under, 64) : 0, now = -1;
            if (type == WM_LBUTTONDOWN && selectedBox(&r)) drag.part = partAt(seen(&lens, r), x, y);
            for (int i = 0; i < count; i++) if (under[i][0] == boxGroup && (under[i][1] == boxIndex || (wholeHit && !boxGroup))) now = i;
            if (drag.part) { /* a click without a drag goes on to the next box in the pile */
                if (drag.part == MOVE_BOX && now >= 0 && count > 1) drag.again = (now + 1) % count;
            } else if (count) {
                selectBox(under[0][0], under[0][1]);
                drag.part = selectedBox(&r) ? partAt(seen(&lens, r), x, y) : 0;
            } else drag.pan = TRUE;
            SetCapture(self);
        }
        return 0;
    case WM_MOUSEMOVE:
        if (!before || !poseCount) return 0;
        if (!drag.on) { setPointer(self, x, y); return 0; }
        if (!drag.moved && abs(x - drag.x) < 3 && abs(y - drag.y) < 3) return 0;
        drag.moved = TRUE;
        if (drag.pan) panX = drag.panX + x - drag.x, panY = drag.panY + y - drag.y;
        else {
            planned = 0;
            Lens lens = viewerLens(area.right, area.bottom);
            planMove(drag.part, (int)lround((x - drag.x) / lens.scale), (int)lround((y - drag.y) / lens.scale));
            showBoxNumbers();
        }
        InvalidateRect(self, NULL, FALSE);
        return 0;
    case WM_LBUTTONUP: case WM_MBUTTONUP: case WM_RBUTTONUP:
        if (!drag.on) return 0;
        drag.on = FALSE;
        ReleaseCapture();
        if (drag.moved && !drag.pan) keepPlan(NULL);
        else if (!drag.moved && drag.pan) selectBox(-1, -1);
        else if (!drag.moved && drag.again >= 0) {
            Lens lens = viewerLens(area.right, area.bottom);
            if (drag.again < boxesAt(&lens, x, y, under, 64)) selectBox(under[drag.again][0], under[drag.again][1]);
        }
        return 0;
    case WM_CAPTURECHANGED: /* another window took the mouse: leave the boxes alone */
        if (drag.on) drag.on = FALSE, planned = 0, showBoxNumbers(), InvalidateRect(self, NULL, FALSE);
        return 0;
    case WM_MOUSEWHEEL:
        {
            POINT at = {x, y};
            ScreenToClient(self, &at);
            Lens old = viewerLens(area.right, area.bottom);
            double wanted = zoom * (GET_WHEEL_DELTA_WPARAM(w) > 0 ? 1.25 : .8);
            if (drag.on || wanted < .5 || wanted > 12) return 0;
            zoom = wanted;
            Lens now = viewerLens(area.right, area.bottom);
            /* What is under the mouse stays there. */
            panX += at.x - (now.x + (at.x - old.x) / old.scale * now.scale);
            panY += at.y - (now.y + (at.y - old.y) / old.scale * now.scale);
            InvalidateRect(self, NULL, FALSE);
        }
        return 0;
    case WM_KEYDOWN:
        {
            int step = GetKeyState(VK_SHIFT) < 0 ? 10 : 1, sx = (w == VK_RIGHT) - (w == VK_LEFT), sy = (w == VK_DOWN) - (w == VK_UP);
            if (w == VK_ESCAPE && drag.on) { ReleaseCapture(); return 0; }
            if (!before || !poseCount || drag.on) return 0;
            if (w == VK_NEXT || w == VK_PRIOR) showPose(pose + (w == VK_NEXT ? 1 : -1));
            else if (w == VK_ESCAPE) selectBox(-1, -1);
            else if (sx || sy) {
                if (boxGroup < 0) { showPose(pose + sx); return 0; }
                /* With Ctrl the right or the lower side moves, which changes the size. */
                planMove(GetKeyState(VK_CONTROL) < 0 ? sx ? SIDE_RIGHT : SIDE_BOTTOM : MOVE_BOX, sx * step, sy * step);
                keepPlan(NULL);
            }
        }
        return 0;
    }
    return DefWindowProcW(self, type, w, l);
}
