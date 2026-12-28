/* Reads the pictures of a fighter from the player's own game: characters-art.gfs, characters-art-pt.gfs
   and the first palette in sprites.gfs. Nothing of it is kept or written.

   A sprite in the fighter file has up to eight layers of 16 x 16 tiles. The first two are the picture and
   the seventh is its shadow, which is left out here. Each layer has three packed channels in the art file:
   light, shade with line strength, and palette row. Light is not needed for a flat picture. */
#ifndef MAKER_ART_H
#define MAKER_ART_H
#include "patch.h"

typedef struct { char *path; int at, size; } ArtFile;
typedef struct { ArtFile file[2]; byte *colours; int rows; Arena arena; } Art; /* file: main art, then the other one */
typedef struct { int left, top, width, height; uint32_t *pixel; } Picture; /* BGRA, multiplied by its alpha; seen from the fighter's origin */

/* Finds a file in an archive without reading it. */
static int findAsset(const char *path, const char *wanted, int *at, int *size) {
    FILE *file = openFile(path, "rb");
    if (!file) return 0;
    uint64_t offset = bigNumber(file, 4);
    int found = 0;
    for (int i = 0; i < 2; i++) {
        uint64_t skipped = bigNumber(file, 8);
        if (skipped > 200) { fclose(file); return 0; }
        fseek(file, (long)skipped, SEEK_CUR);
    }
    uint64_t count = bigNumber(file, 8);
    for (uint64_t i = 0; i < count && !feof(file) && !found; i++) {
        char name[256] = "";
        uint64_t length = bigNumber(file, 8);
        if (length > 255 || fread(name, 1, (size_t)length, file) != length) break;
        uint64_t bytes = bigNumber(file, 8), align = bigNumber(file, 4);
        if (align > 1) offset = (offset + align - 1) / align * align;
        if (!strcmp(name, wanted) && bytes < 1 << 28 && offset + bytes < 0x7FFFFFFF) *at = (int)offset, *size = (int)bytes, found = 1;
        offset += bytes;
    }
    fclose(file);
    return found;
}

static void closeArt(Art *a) {
    release(&a->arena);
    memset(a, 0, sizeof *a);
}

/* Without the pictures the boxes still work, so a missing archive only leaves them out. */
static int openArt(Art *a, const char *data01, const char *character) {
    static const char *const archive[2] = {"characters-art", "characters-art-pt"}, *const ending[2] = {"art", "art-pt"};
    memset(a, 0, sizeof *a);
    for (int i = 0; i < 2; i++) {
        a->file[i].path = print(&a->arena, "%s/%s.gfs", data01, archive[i]);
        findAsset(a->file[i].path, print(&a->arena, "characters/%s.%s", character, ending[i]), &a->file[i].at, &a->file[i].size);
    }
    Bytes dds = readAsset(print(&a->arena, "%s/sprites.gfs", data01), print(&a->arena, "sprites/%s_1p.dds", character));
    if (dds.data && dds.size >= 128 + 64 && !memcmp(dds.data, "DDS ", 4) && get(dds.data, 16, 4) == 16 && get(dds.data, 88, 4) == 32) {
        a->rows = (dds.size - 128) / 64;
        if (a->rows > 256) a->rows = 256;
        a->colours = take(&a->arena, a->rows * 64);
        memcpy(a->colours, dds.data + 128, a->rows * 64);
    }
    free(dds.data);
    return a->rows && (a->file[0].size || a->file[1].size);
}

static int unpackChannel(const byte *in, int size, byte *out, int room) {
    int at = 0, made = 0;
    while (at < size) {
        int flag = in[at++], code = flag & 127, length = code + 1;
        if (code > 124) {
            length = 0;
            for (int i = 124; i < code; i++) {
                if (at >= size || length > 1 << 22) return 0;
                length = length << 8 | in[at++];
            }
            if (!length) length = 1;
        }
        if (length > room - made || at + (flag & 128 ? 1 : length) > size) return 0;
        if (flag & 128) memset(out + made, in[at++], length);
        else memcpy(out + made, in + at, length), at += length;
        made += length;
    }
    return made == room;
}

/* The colour of a palette row at a shade; the upper three bits of the shade are how much of it is outline. */
static uint32_t colourOf(const Art *a, int row, int shade) {
    if (row >= a->rows) return 0;
    double index = 15 * (1 - (shade & 31) / 31.0), line = (shade >> 5) / 7.0;
    int low = (int)index, high = low < 15 ? low + 1 : 15;
    const byte *one = a->colours + row * 64 + low * 4, *two = a->colours + row * 64 + high * 4;
    double alpha = one[3] + (two[3] - one[3]) * (index - low);
    if (alpha < line * 255) alpha = line * 255;
    uint32_t out = (uint32_t)(alpha + .5) << 24;
    for (int i = 0; i < 3; i++) out |= (uint32_t)((one[i] + (two[i] - one[i]) * (index - low)) * (1 - line) * alpha / 255 + .5) << 8 * i;
    return out;
}

typedef struct { int columns, rows, used, flags, offset, size[3], mask; } Layer; /* mask: where the list of used tiles is, or 0 */

/* Reads the layers of a sprite and the place its picture takes, without the pixels. The picture is in
   layers 0 and 1 of the result. */
static Picture placeSprite(const View *v, int sprite, Layer layer[8], int *from) {
    Picture out = {0, 0, 0, 0, NULL};
    if (sprite < 1 || sprite > v->foit.spriteCount) return out;
    const byte *d = v->data;
    int at = v->foit.sprite[sprite - 1].at, originX = (int)get(d, at, 4), originY = (int)get(d, at + 4, 4), bank = d[at + 8];
    at += 9;
    at += 1 + 12 * d[at];
    memset(layer, 0, 8 * sizeof *layer);
    int present = d[at++];
    for (int i = 0; i < 8; i++) {
        if (!(present >> i & 1)) continue;
        Layer *l = &layer[i];
        int total = get(d, at, 2);
        l->columns = get(d, at + 2, 2), l->rows = get(d, at + 4, 2), l->used = get(d, at + 6, 2), l->flags = d[at + 8];
        at += 9 + (l->flags & 4 ? 8 : 0);
        if (l->flags & 16) l->mask = at, at += (total + 7) / 8;
        l->offset = (int)get(d, at, 4);
        for (int c = 0; c < 3; c++) l->size[c] = (int)get(d, at + 4 + 4 * c, 4);
        at += 16;
    }
    if (bank < 4 || bank > 6) return out;
    *from = bank == 5 ? 0 : 1;
    int columns = 0, rows = 0;
    /* Ms. Fortune has layers 2 and 3 with her head and 4 and 5 without it, in place of 0 and 1. Each pair
       has a place of its own after the layers. */
    int first = !layer[0].used && !layer[1].used && (layer[2].used || layer[3].used) ? 2 : 0;
    if (first) layer[0] = layer[2], layer[1] = layer[3], at += 8;
    for (int i = 0; i < 2; i++)
        if (layer[i].used) {
            if (layer[i].columns > columns) columns = layer[i].columns;
            if (layer[i].rows > rows) rows = layer[i].rows;
        }
    if (!columns || !rows || columns > 160 || rows > 160) return out;
    out = (Picture){(int)get(d, at, 4) - originX, (int)get(d, at + 4, 4) - originY, columns * 16, rows * 16, NULL};
    return out;
}

/* The picture of a sprite, or an empty one. Free its pixels. */
static Picture drawSprite(const Art *a, const View *v, int sprite) {
    const byte *d = v->data;
    Layer layer[8];
    int from;
    Picture out = placeSprite(v, sprite, layer, &from);
    if (!out.width || !a->rows || !a->file[from].size) return (Picture){0, 0, 0, 0, NULL};
    const ArtFile *file = &a->file[from];
    out.pixel = calloc(out.width * out.height, 4);
    FILE *in = out.pixel ? openFile(file->path, "rb") : NULL;
    for (int i = 0; in && i < 2; i++) {
        const Layer *l = &layer[i];
        int stride = l->used * 16, room = stride * 16;
        double packed = (double)l->size[0] + l->size[1] + l->size[2];
        if (!l->used || l->size[0] < 0 || l->size[1] <= 0 || l->size[2] <= 0 || l->offset < 0 || l->offset + packed > file->size) continue;
        int size = l->size[1] + l->size[2];
        byte *raw = malloc(size), *shade = malloc(room), *row = malloc(room);
        if (raw && shade && row && !fseek(in, file->at + l->offset + l->size[0], SEEK_SET) && fread(raw, 1, size, in) == (size_t)size
            && unpackChannel(raw, l->size[1], shade, room) && unpackChannel(raw + l->size[1], l->size[2], row, room)) {
            /* With this flag the odd lines hold only the outline, and their shade lies between their neighbours'. */
            for (int y = 1; l->flags & 64 && y < 15; y += 2)
                for (int x = 0; x < stride; x++) {
                    byte *to = shade + y * stride + x;
                    *to = (*to & 224) | ((to[-stride] & 31) + (to[stride] & 31)) / 2;
                }
            int colour[256];
            for (int n = 0; n < 256; n++) colour[n] = -1;
            uint32_t *known = malloc(65536 * 4);
            for (int tile = 0, n = 0; known && tile < l->columns * l->rows && n < l->used; tile++) {
                if (l->mask && !(d[l->mask + tile / 8] >> tile % 8 & 1)) continue;
                for (int y = 0; y < 16; y++)
                    for (int x = 0; x < 16; x++) {
                        int from = y * stride + n * 16 + x, r = row[from];
                        if (colour[r] < 0)
                            for (colour[r] = 0; colour[r] < 256; colour[r]++) known[r * 256 + colour[r]] = colourOf(a, r, colour[r]);
                        uint32_t over = known[r * 256 + shade[from]], alpha = over >> 24;
                        uint32_t *to = &out.pixel[(tile / l->columns * 16 + y) * out.width + tile % l->columns * 16 + x];
                        if (alpha == 255) *to = over;
                        else if (alpha) {
                            uint32_t mixed = over;
                            for (int c = 0; c < 32; c += 8) mixed += ((*to >> c & 255) * (255 - alpha) / 255) << c;
                            *to = mixed;
                        }
                    }
                n++;
            }
            free(known);
        }
        free(raw), free(shade), free(row);
    }
    if (in) fclose(in);
    return out;
}

#endif
