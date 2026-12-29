/* The patch maker without its window, for tests and scripts.

     maker_cli values DATA01 PATCHES CHARACTER FROM KEY...            the present values
     maker_cli make DATA01 PATCHES CHARACTER FROM OUT.patch NAME KEY=NEW...
                                                                      tags=A,B sets its tags
     maker_cli recipe FILE.patch                                      the edits a patch was made from
     maker_cli tags FILE.patch                                        its tags, as they are typed in the window
     maker_cli moves DATA01 PATCHES CHARACTER FROM                    every state and what it has

   FROM is the name of the patch to start from, or - for the original fighter. */
#include "patch.h"

int main(int count, char **word) {
    if (count == 3 && (!strcmp(word[1], "recipe") || !strcmp(word[1], "tags"))) {
        Patch *p = readPatch(word[2], "");
        if (!p) return 1;
        fputs(*word[1] == 'r' ? p->recipe : typedTags(&p->arena, p->tags), stdout);
        freePatch(p);
        return 0;
    }
    if (count < 6) return 2;
    Library l;
    if (!openLibrary(&l, word[2], word[3], word[4])) { printf("no fighter\n"); return 1; }
    const char *from = strcmp(word[5], "-") ? word[5] : "";
    const Version *first = mainVersion(&l, *from ? findPatch(&l, from) : NULL);
    View *v = first ? viewOf(&l, first, *from ? findPatch(&l, from) : NULL) : NULL;
    if (!v) { printf("no version\n"); return 1; }
    int bad = 0;
    if (!strcmp(word[1], "moves")) {
        for (int t = 0; t < v->foit.tableCount; t++)
            for (int i = 0; i < v->foit.table[t]->stateCount; i++) {
                State *s = &v->foit.table[t]->state[i];
                Phases p = phasesOf(v, s);
                printf("%s%s\t%d\t%d\t%d\t%d\t%d\n", v->foit.table[t]->prefix, s->name, hasHit(s), p.ticks[0], p.ticks[1], p.ticks[2], p.projectile);
            }
    } else if (!strcmp(word[1], "values")) {
        for (int i = 6; i < count; i++) {
            double value;
            char text[40];
            int ok = readKey(v, word[i], &value);
            if (ok) numberText(text, sizeof text, value);
            printf("%s\t%s\n", word[i], ok ? text : "-");
        }
    } else if (!strcmp(word[1], "make") && count > 8) {
        Wanted *wanted = calloc(count, sizeof *wanted);
        Request q = {from, word[7], wanted, 0};
        char *tags = "Custom", *problem;
        for (int i = 8; i < count; i++) {
            if (!strncmp(word[i], "tags=", 5)) {
                tags = readTags(&l.arena, &l, word[i] + 5, &problem);
                if (!tags) { printf("problem\t%s\n", problem); return 1; }
                continue;
            }
            char *is = strrchr(word[i], '=');
            Wanted *w = &wanted[q.count++];
            if (!is) return 2;
            *is = 0;
            w->key = w->what = word[i];
            w->value = atof(is + 1);
            if (!readKey(v, w->key, &w->old)) { printf("problem\t%s cannot be edited\n", w->key); return 1; }
        }
        Result r = make(&l, &q);
        if (r.problem) printf("problem\t%s\n", r.problem), bad = 1;
        else {
            for (int i = 0; i < r.needCount; i++) printf("needs\t%s\t%s\n", r.need[i].with, r.need[i].reason);
            for (int i = 0; i < r.clashCount; i++) printf("clash\t%s\t%s\n", r.clash[i].with, r.clash[i].reason);
            for (int i = 0; i < r.noteCount; i++) printf("note\t%s\n", r.note[i]);
            printf("versions\t%d of %d\n", r.madeCount, l.versionCount);
            Buffer out = patchBytes(&l, &q, &r, word[7], word[7], "Test", tags, 1);
            FILE *file = openFile(word[6], "wb");
            bad = !file || fwrite(out.data, 1, out.size, file) != (size_t)out.size;
            if (file) fclose(file);
            free(out.data);
        }
        freeResult(&r);
        free(wanted);
    } else bad = 2;
    freeView(v);
    closeLibrary(&l);
    return bad;
}
