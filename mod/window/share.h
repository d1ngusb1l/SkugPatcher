/* Sharing the choice of patches, included by patch_window.c after its lists.

   "Copy setup" writes one line that fits in any chat, for example
       SkugMoves 16 setup 4KQ7-X2MD: annie: +star-bar eliza: -upper-khat squigly: +charge-flames=9f3a10c2 end
   The words after the colon are only what differs from the defaults: patches of the release by name,
   other patches with the checksum of what they do. The code stands for everything that is on, and for
   the files it comes from, so two players with the same code have the same patches in the game.
   Patches without a checksum change nothing in a match (the undizzy display). They are in neither. */
#define SETUP_SIZE 32768
#define NO_CODE L"xxxx-xxxx"

static const wchar_t *baseMark; /* checksums of the scripts that are always on; none from an older SkugMoves.lua */

static void hashText(unsigned long long *hash, const wchar_t *text) {
    for (; *text; text++) *hash = (*hash ^ (*text & 0xFFFF)) * 0x100000001B3ULL;
    *hash = (*hash ^ 10) * 0x100000001B3ULL;
}

/* Whether everything that is on also reaches the game, without another mod's fighters. */
static BOOL allFine(void) {
    BOOL red;
    if (!baseMark) return FALSE;
    for (int g = 0; g < groupCount; g++) if (*groupProblem(g)) return FALSE;
    for (int i = 0; i < itemCount; i++) {
        statusOf(&items[i], &red);
        if (red) return FALSE;
    }
    return TRUE;
}

/* The code of the current choice, as XXXX-XXXX. The order of the patches does not count. Without a code
   (xxxx-xxxx) nobody can tell what the game will have. */
static void matchCode(wchar_t code[10]) {
    static const wchar_t digits[] = L"0123456789ABCDEFGHJKMNPQRSTVWXYZ"; /* without I, L, O and U */
    unsigned long long sum = 0, hash = 0xCBF29CE484222325ULL;
    lstrcpynW(code, NO_CODE, 10);
    if (!allFine()) return;
    hashText(&hash, baseMark);
    for (int i = 0; i < itemCount; i++) {
        if (!items[i].on || !*items[i].mark) continue;
        unsigned long long one = 0xCBF29CE484222325ULL;
        hashText(&one, items[i].key);
        hashText(&one, items[i].mark);
        sum += one;
    }
    hash = (hash ^ sum) * 0x100000001B3ULL;
    hash ^= hash >> 32;
    for (int i = 0; i < 9; i++) {
        if (i == 4) { code[i] = L'-'; continue; }
        code[i] = digits[hash & 31];
        hash >>= 5;
    }
    code[9] = 0;
}

/* Writes the line for the clipboard. */
static void writeSetup(wchar_t *out) {
    wchar_t code[10];
    matchCode(code);
    out[0] = 0;
    append(out, SETUP_SIZE, caption, -1);
    append(out, SETUP_SIZE, L" setup ", -1);
    append(out, SETUP_SIZE, code, -1);
    append(out, SETUP_SIZE, L":", -1);
    /* The keys without a character first, then each character once, followed by the rest of its keys. */
    const wchar_t *last = L"";
    size_t lastSize = 0;
    for (int i = 0; i < 2 * itemCount; i++) {
        Item *item = &items[i % itemCount];
        const wchar_t *dot = wcschr(item->key, L'.');
        size_t size = dot ? (size_t)(dot - item->key) + 1 : 0;
        if ((dot != NULL) != (i >= itemCount) || !*item->mark || item->on == (item->own && item->standard)) continue;
        if (size && (size != lastSize || wcsncmp(last, item->key, size))) {
            append(out, SETUP_SIZE, L" ", -1);
            append(out, SETUP_SIZE, item->key, (int)size - 1);
            append(out, SETUP_SIZE, L":", -1);
            last = item->key;
            lastSize = size;
        }
        append(out, SETUP_SIZE, item->on ? L" +" : L" -", -1);
        append(out, SETUP_SIZE, item->key + size, -1);
        if (item->own) continue;
        append(out, SETUP_SIZE, L"=", -1);
        append(out, SETUP_SIZE, item->mark, -1);
    }
    append(out, SETUP_SIZE, L" end", -1);
}

static void nameItem(wchar_t *report, size_t size, const Item *item) {
    append(report, size, L"\n    ", -1);
    append(report, size, groups[groupOf(item)].name, -1);
    append(report, size, L": ", -1);
    append(report, size, item->label, -1);
}

/* Sets the patches as in the text, which can have other words around it, and writes what the player has
   to know. Returns 1 if both now have the same, 0 if not, and -1, with nothing changed, if there is no
   whole setup in the text. */
static int readSetup(const wchar_t *text, wchar_t *report, size_t size) {
    static wchar_t missing[4096], other[4096];
    wchar_t code[10], theirs[10] = L"", version[32] = L"";
    const wchar_t *space = wcsrchr(caption, L' '), *at = text, *list, *end = NULL;
    size_t name = space ? (size_t)(space - caption) + 1 : wcslen(caption);
    report[0] = missing[0] = other[0] = 0;
    /* The last one counts, in case a whole conversation was copied. */
    for (const wchar_t *found = text; (found = wcsstr(found, L" setup ")); found++) {
        const wchar_t *start = found;
        while (start > text && start[-1] > L' ') start--;
        if ((size_t)(start - text) < name || wcsncmp(start - name, caption, name)) continue;
        if (wcslen(found) < 17 || found[11] != L'-' || found[16] != L':') continue;
        lstrcpynW(version, start, (int)min(found - start + 1, 32));
        lstrcpynW(theirs, found + 7, 10);
        at = found + 17;
        end = NULL;
        for (list = at; *list;) {
            size_t space_ = wcsspn(list, L" \t\r\n"), word = wcscspn(list + space_, L" \t\r\n");
            if (word == 3 && !wcsncmp(list + space_, L"end", 3)) { end = list + space_; break; }
            if (list[space_] != L'+' && list[space_] != L'-' && (!word || list[space_ + word - 1] != L':')) break;
            list += space_ + word;
        }
    }
    if (!*theirs) {
        append(report, size, L"There is no setup on the clipboard. Ask your friend to press Copy setup, then copy the whole line they send you.", -1);
        return -1;
    }
    if (!end) {
        append(report, size, L"The setup on the clipboard is cut off. Copy the whole line, up to the word \"end\".", -1);
        return -1;
    }
    for (int i = 0; i < itemCount; i++)
        if (*items[i].mark) items[i].on = items[i].own && items[i].standard;
    const wchar_t *character = L"";
    size_t characterSize = 0;
    while (at < end) {
        at += wcsspn(at, L" \t\r\n");
        if (at >= end) break;
        size_t word = wcscspn(at, L" \t\r\n"), mark = min(wcscspn(at, L"="), word);
        if (at[word - 1] == L':') {
            character = at;
            characterSize = word - 1;
            at += word;
            continue;
        }
        wchar_t key[200] = L"";
        append(key, 200, character, (int)characterSize);
        if (characterSize) append(key, 200, L".", -1);
        append(key, 200, at + 1, (int)mark - 1);
        Item *item = findItem(key, wcslen(key));
        if (*at == L'-') { if (item) item->on = FALSE; }
        else if (!item) {
            append(missing, 4096, L"\n    ", -1);
            append(missing, 4096, key, -1);
            append(missing, 4096, L".patch", -1);
        } else {
            item->on = TRUE;
            if (mark < word && *item->mark && (wcslen(item->mark) != word - mark - 1 || wcsncmp(at + mark + 1, item->mark, word - mark - 1)))
                nameItem(other, 4096, item);
        }
        at += word;
    }
    matchCode(code);
    BOOL same = !wcscmp(code, theirs) && wcscmp(code, NO_CODE) && !*missing, broken = !allFine(), unsure = !wcscmp(theirs, NO_CODE);
    if (same) {
        append(report, size, L"You now have the same patches as your friend. Both match codes are ", -1);
        append(report, size, code, -1);
        append(report, size, L".", -1);
    } else {
        append(report, size, L"Your friend's choices are set, but you do NOT have the same patches yet. An online match could desync.", -1);
        if (space && wcscmp(version, space + 1)) {
            append(report, size, L"\n\nYour friend has version ", -1);
            append(report, size, version, -1);
            append(report, size, L" and you have ", -1);
            append(report, size, space + 1, -1);
            append(report, size, L". Both of you need the same one.", -1);
        }
        if (*missing) append(report, size, L"\n\nYou do not have these patches. Ask your friend for the files and put them in the patches folder:", -1);
        append(report, size, missing, -1);
        if (*other) append(report, size, L"\n\nYour file is not the same as your friend's. One of you has to send the other theirs:", -1);
        append(report, size, other, -1);
        if (broken) append(report, size, L"\n\nSome patches will not be in your game. Look for the red names on the left.", -1);
        if (unsure) append(report, size, L"\n\nYour friend's window showed red names when they copied this. They have to fix those and send it again.", -1);
        if (!broken && !unsure && !*missing && !*other && (!space || !wcscmp(version, space + 1)))
            append(report, size, L"\n\nThe same patches are on, but some files differ. Both of you should copy the mods folder from the same zip again.", -1);
    }
    return same;
}
