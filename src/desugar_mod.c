/* desugar_mod.c - one-click desugar: sugar syntax -> canonical style.
 *
 * Usage:  inimerse --desugar in.im out.im   (out.im optional: stdout)
 *
 * Rules (code regions only; strings/comments preserved verbatim):
 *   print  -> say          (x++ -> x = x + 1)
 *   &&     -> and          (x-- -> x = x - 1)
 *   ||     -> or           (fn   -> func)
 *   trailing ';' removed   (// comments -> # comments)
 *
 * Keeps the codebase canonical: the engine accepts the sugar (humans/AI
 * write faster), repositories keep the desugared form.
 *
 * Every output byte written by desugar_line() is also given a source anchor
 * (start column and end column on the original line) in a DsLineMap.  The
 * buffer-level entry point turns those per-line columns into a full
 * DesugarMap so compiler errors can point at the original source, even when a
 * rewrite changed the line's shape (print -> say, x++ -> x = x + 1, ...).
 */
#include "vm.h"
#include "desugar_mod.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>

#define DS_MAX_LINE 16384

/* Per-output-byte map for one line.  `col`/`end_col` are 1-based byte columns
   in the ORIGINAL line (end_col is the position just past the last byte). */
typedef struct {
    int *col;
    int *end_col;
    int cap;
} DsLineMap;

static void ds_map_at(DsLineMap *m, int i, int col, int end) {
    if (m && m->col && m->end_col && i >= 0 && i < m->cap) {
        m->col[i] = col;
        m->end_col[i] = end;
    }
}

static void ds_put_char(char *dst, int *d, int cap, DsLineMap *m,
                        char c, int col, int end) {
    if (*d < cap - 1) {
        int i = (*d)++;
        dst[i] = c;
        ds_map_at(m, i, col, end);
    }
}

/* Emit a synthesized token; every byte gets the same source anchor. */
static void ds_emit_at(char *dst, int *d, int cap, DsLineMap *m,
                       const char *s, int col, int end) {
    while (*s && *d < cap - 1) {
        int i = (*d)++;
        dst[i] = *s++;
        ds_map_at(m, i, col, end);
    }
}

/* Copy one source byte; its original column is derived from its pointer. */
static void ds_copy_src(char *dst, int *d, int cap, DsLineMap *m,
                        const char *src, const char *p) {
    int col = (int)(p - src) + 1;
    ds_put_char(dst, d, cap, m, *p, col, col + 1);
}

static void desugar_line(const char *src, char *dst, int cap, int *in_block,
                         DsLineMap *map) {
    int d = 0;
    const char *p = src;
    int in_str = 0;
    char q = 0;
    int last_code_semi = -1;   /* dst index of last code-region ';' */
    int line_code_start = -1;  /* first non-space code char in dst */
    int say_wrap = 0;
    int say_col = 1;
    int say_end = 2;
    /* unless condition { ... } -> if !(condition) { ... } */
    {
        const char *u = src; while (*u == ' ' || *u == '\t') u++;
        if (strncmp(u, "unless", 6) == 0 && (u[6] == ' ' || u[6] == '\t')) {
            const char *brace = strchr(u + 6, '{');
            if (brace) {
                int prefix = (int)(u - src);
                for (int i = 0; i < prefix && d < cap - 1; i++)
                    ds_copy_src(dst, &d, cap, map, src, src + i);
                ds_emit_at(dst, &d, cap, map, "if !(", prefix + 1, prefix + 7);
                for (const char *q = u + 6; q < brace && d < cap - 1; q++)
                    ds_copy_src(dst, &d, cap, map, src, q);
                ds_emit_at(dst, &d, cap, map, ") ", (int)(brace - src) + 1, (int)(brace - src) + 2);
                p = brace; line_code_start = d;
            }
        }
    }
    while (*p && d < cap - 1) {
        if (*in_block) {
            if (p[0] == ']') { *in_block = 0; ds_copy_src(dst, &d, cap, map, src, p); p++; continue; }
            ds_copy_src(dst, &d, cap, map, src, p); p++;
            continue;
        }
        if (p[0] == '#' && p[1] == '[') {
            *in_block = 1;
            ds_copy_src(dst, &d, cap, map, src, p); p++;
            ds_copy_src(dst, &d, cap, map, src, p); p++;
            continue;
        }
        if (in_str) {
            ds_copy_src(dst, &d, cap, map, src, p);
            if (*p == q) in_str = 0;
            p++;
            continue;
        }
        if (p[0] == '#' || (p[0] == '/' && p[1] == '/')) {
            if (p[0] == '/') {
                int col = (int)(p - src) + 1;
                ds_put_char(dst, &d, cap, map, '#', col, col + 1);
                p += 2;
            }
            while (*p && *p != '\n' && *p != '\r' && d < cap - 1) {
                ds_copy_src(dst, &d, cap, map, src, p);
                p++;
            }
            continue;
        }
        if (p[0] == '"' || p[0] == '\'') {
            q = p[0]; in_str = 1;
            if (line_code_start < 0) line_code_start = d;
            ds_copy_src(dst, &d, cap, map, src, p); p++;
            continue;
        }
        /* word-boundary helpers */
        int prev_is_word = (d > 0) && (isalnum((unsigned char)dst[d - 1]) || dst[d - 1] == '_');
        /* say@target expr -> say_target("target", expr) */
        if (!prev_is_word && strncmp(p, "say@", 4) == 0) {
            const char *t = p + 4; size_t tn = 0; while (isalnum((unsigned char)t[tn]) || t[tn] == '_') tn++;
            if (tn > 0 && tn < 32 && (t[tn] == ' ' || t[tn] == '\t')) {
                int start_col = (int)(p - src) + 1;
                int end_col = (int)(t + tn - src) + 1;
                ds_emit_at(dst, &d, cap, map, "say_target(\"", start_col, end_col);
                for (size_t i = 0; i < tn; ++i) {
                    int col = (int)(t + i - src) + 1;
                    ds_put_char(dst, &d, cap, map, t[i], col, col + 1);
                }
                ds_emit_at(dst, &d, cap, map, "\", ", end_col, end_col);
                p = t + tn; while (*p == ' ' || *p == '\t') p++;
                say_wrap = 1; say_col = start_col; say_end = end_col;
                continue;
            }
        }
        /* print -> say */
        if (!prev_is_word && strncmp(p, "print", 5) == 0 && (p[5] == ' ' || p[5] == '\t' || p[5] == '(')) {
            int col = (int)(p - src) + 1;
            ds_emit_at(dst, &d, cap, map, "say", col, col + 5);
            p += 5;
            if (line_code_start < 0) line_code_start = d;
            continue;
        }
        /* fn -> func */
        if (!prev_is_word && strncmp(p, "fn", 2) == 0 && (p[2] == ' ' || p[2] == '\t' || p[2] == '(')) {
            int col = (int)(p - src) + 1;
            ds_emit_at(dst, &d, cap, map, "func", col, col + 2);
            p += 2;
            if (line_code_start < 0) line_code_start = d;
            continue;
        }
        /* && -> and, || -> or */
        if (p[0] == '&' && p[1] == '&') {
            int col = (int)(p - src) + 1;
            ds_emit_at(dst, &d, cap, map, "and", col, col + 2);
            p += 2;
            if (line_code_start < 0) line_code_start = d;
            continue;
        }
        if (p[0] == '|' && p[1] == '|') {
            int col = (int)(p - src) + 1;
            ds_emit_at(dst, &d, cap, map, "or", col, col + 2);
            p += 2;
            if (line_code_start < 0) line_code_start = d;
            continue;
        }
        /* x++ / x-- -> x = x +/- 1 */
        if ((p[0] == '+' && p[1] == '+') || (p[0] == '-' && p[1] == '-')) {
            int k = d;
            while (k > 0 && (isalnum((unsigned char)dst[k - 1]) || dst[k - 1] == '_')) k--;
            if (k < d) {
                char ident[256];
                int idlen = d - k;
                if (idlen < 250) {
                    memcpy(ident, dst + k, idlen); ident[idlen] = 0;
                    int op_col = (int)(p - src) + 1;
                    int op_end = op_col + 2;
                    /* The first ident is already at dst[k..d) with its map
                       intact.  Append the rest; the second ident reuses the
                       original identifier's per-byte anchors. */
                    ds_emit_at(dst, &d, cap, map, " = ", op_col, op_end);
                    for (int i = 0; i < idlen; i++) {
                        int col = (map && map->col && k + i < map->cap) ? map->col[k + i] : op_col;
                        int end = (map && map->end_col && k + i < map->cap) ? map->end_col[k + i] : op_end;
                        ds_put_char(dst, &d, cap, map, ident[i], col, end);
                    }
                    ds_emit_at(dst, &d, cap, map, p[0] == '+' ? " + 1" : " - 1", op_col, op_end);
                    p += 2;
                    if (line_code_start < 0) line_code_start = d;
                    continue;
                }
            }
        }
        if (p[0] == ';') {
            if (say_wrap) { ds_emit_at(dst, &d, cap, map, ")", say_col, say_end); say_wrap = 0; }
            ds_copy_src(dst, &d, cap, map, src, p); p++;
            last_code_semi = d - 1;
            if (line_code_start < 0) line_code_start = d;
            continue;
        }
        ds_copy_src(dst, &d, cap, map, src, p); p++;
        if (line_code_start < 0 && !isspace((unsigned char)p[-1])) line_code_start = d;
    }
    /* remove a code-region trailing ';' (keep the newline) */
    if (last_code_semi >= 0) {
        int e = d;
        while (e > last_code_semi + 1 && (dst[e - 1] == ' ' || dst[e - 1] == '\t' || dst[e - 1] == '\n' || dst[e - 1] == '\r')) e--;
        if (e == last_code_semi + 1) {
            int count = d - last_code_semi - 1;
            memmove(dst + last_code_semi, dst + last_code_semi + 1, (size_t)count);
            if (map && map->col && map->end_col) {
                memmove(map->col + last_code_semi, map->col + last_code_semi + 1, (size_t)count * sizeof(int));
                memmove(map->end_col + last_code_semi, map->end_col + last_code_semi + 1, (size_t)count * sizeof(int));
            }
            d--;
        }
    }
    if (say_wrap) {
        int e = d; while (e > 0 && (dst[e - 1] == '\n' || dst[e - 1] == '\r' || dst[e - 1] == ' ' || dst[e - 1] == '\t')) e--;
        if (e < d && d < cap - 1) {
            memmove(dst + e + 1, dst + e, (size_t)(d - e));
            if (map && map->col && map->end_col) {
                memmove(map->col + e + 1, map->col + e, (size_t)(d - e) * sizeof(int));
                memmove(map->end_col + e + 1, map->end_col + e, (size_t)(d - e) * sizeof(int));
            }
        }
        if (e < cap - 1) {
            dst[e] = ')';
            ds_map_at(map, e, say_col, say_end);
            d++;
        }
    }
    dst[d] = 0;
}

int desugar_file(const char *in, const char *out) {
    FILE *fi = fopen(in, "rb");
    if (!fi) { fprintf(stderr, "desugar: cannot read %s\n", in); return 1; }
    FILE *fo = out ? fopen(out, "wb") : stdout;
    if (!fo) { fprintf(stderr, "desugar: cannot write %s\n", out); fclose(fi); return 1; }
    char raw[DS_MAX_LINE];
    char clean[DS_MAX_LINE];
    int in_block = 0;
    int lineno = 0;
    while (fgets(raw, sizeof raw, fi)) {
        lineno++;
        desugar_line(raw, clean, sizeof clean, &in_block, NULL);
        fputs(clean, fo);
    }
    fclose(fi);
    if (fo != stdout) fclose(fo);
    fprintf(stderr, "desugar: %d lines processed -> %s\n", lineno, out ? out : "(stdout)");
    return 0;
}

void desugar_map_free(DesugarMap *map) {
    if (!map) return;
    free(map->line);
    free(map->col);
    free(map->end_line);
    free(map->end_col);
    free(map);
}

static int ds_map_grow(DesugarMap *map, size_t newcap) {
    int *a = realloc(map->line, newcap * sizeof(int));
    if (!a) return 0;
    map->line = a;
    a = realloc(map->col, newcap * sizeof(int));
    if (!a) return 0;
    map->col = a;
    a = realloc(map->end_line, newcap * sizeof(int));
    if (!a) return 0;
    map->end_line = a;
    a = realloc(map->end_col, newcap * sizeof(int));
    if (!a) return 0;
    map->end_col = a;
    return 1;
}

/* Original EOF position, matching the lexer's line accounting (LF, CR, and
   CRLF each end one line; every other byte advances the column by one). */
static void ds_source_eof_pos(const char *src, int *line, int *col) {
    int ln = 1, c = 1;
    for (const char *p = src; *p; p++) {
        if (*p == '\n') { ln++; c = 1; }
        else if (*p == '\r') {
            if (p[1] == '\n') p++;
            ln++; c = 1;
        } else c++;
    }
    *line = ln; *col = c;
}

/* Apply the whole rewrite to one buffer.  Same per-line rules as the CLI, so
   the two paths cannot drift: this calls desugar_line() rather than
   re-implementing it.  `out` may be NULL to measure the result.
   Line-at-a-time because desugar_line() is (it carries the block-comment
   state across calls), and the CLI has always been line-oriented. */
char *desugar_source_mapped(const char *src, DesugarMap **out_map) {
    if (out_map) *out_map = NULL;
    if (!src) return NULL;
    size_t cap = strlen(src) * 4 + 64;   /* the sugar expansions can grow lines */
    char *out = malloc(cap);
    if (!out) return NULL;
    DesugarMap *map = calloc(1, sizeof(*map));
    if (!map) { free(out); return NULL; }
    map->line = malloc(cap * sizeof(int));
    map->col = malloc(cap * sizeof(int));
    map->end_line = malloc(cap * sizeof(int));
    map->end_col = malloc(cap * sizeof(int));
    int *lcol = malloc(DS_MAX_LINE * sizeof(int));
    int *lend = malloc(DS_MAX_LINE * sizeof(int));
    if (!map->line || !map->col || !map->end_line || !map->end_col || !lcol || !lend) {
        free(lcol); free(lend);
        desugar_map_free(map);
        free(out);
        return NULL;
    }
    ds_source_eof_pos(src, &map->eof_line, &map->eof_col);
    size_t d = 0;
    char raw[DS_MAX_LINE];
    char clean[DS_MAX_LINE];
    int in_block = 0;
    int lineno = 1;
    const char *p = src;
    out[0] = 0;
    while (*p) {
        size_t n = 0;
        while (*p && *p != '\n' && *p != '\r' && n < sizeof raw - 1) raw[n++] = *p++;
        raw[n] = 0;
        /* Split lines exactly like the lexer: LF, lone CR, and CRLF each end
           one line.  Keeping the original newline bytes also keeps byte counts
           and later line numbers stable. */
        int nl_len = 0;
        if (*p == '\n') nl_len = 1;
        else if (*p == '\r') nl_len = (p[1] == '\n') ? 2 : 1;
        const char *nl = p;
        p += nl_len;
        DsLineMap lm = { lcol, lend, DS_MAX_LINE };
        desugar_line(raw, clean, sizeof clean, &in_block, &lm);
        size_t cl = strlen(clean);
        if (d + cl + (size_t)nl_len + 2 >= cap) {
            size_t newcap = (d + cl + (size_t)nl_len + 2) * 2;
            char *grown = realloc(out, newcap);
            if (!grown) goto fail;
            out = grown;
            if (!ds_map_grow(map, newcap)) goto fail;
            cap = newcap;
        }
        for (size_t i = 0; i < cl; i++) {
            out[d + i] = clean[i];
            map->line[d + i] = lineno;
            map->col[d + i] = lm.col[i];
            map->end_line[d + i] = lineno;
            map->end_col[d + i] = lm.end_col[i];
        }
        d += cl;
        if (nl_len > 0) {
            for (int k = 0; k < nl_len; k++) {
                out[d] = nl[k];
                map->line[d] = lineno;
                map->col[d] = (int)n + 1 + k;
                map->end_line[d] = lineno;
                map->end_col[d] = (int)n + 2 + k;
                d++;
            }
        } else if (n > 0) {
            out[d] = '\n';
            map->line[d] = lineno;
            map->col[d] = (int)n + 1;
            map->end_line[d] = lineno;
            map->end_col[d] = (int)n + 2;
            d++;
        }
        out[d] = 0;
        if (nl_len > 0) lineno++;
    }
    map->length = (int)d;
    free(lcol);
    free(lend);
    if (out_map) *out_map = map;
    else desugar_map_free(map);
    return out;

fail:
    free(lcol);
    free(lend);
    desugar_map_free(map);
    free(out);
    return NULL;
}

char *desugar_source(const char *src) {
    return desugar_source_mapped(src, NULL);
}

void desugar_mod_register(VM *vm) {
    (void)vm; /* CLI-only: inimerse --desugar in.im out.im */
}
