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
 */
#include "vm.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>

#define DS_MAX_LINE 16384

static void ds_emit(char *dst, int *d, int cap, const char *s) {
    while (*s && *d < cap - 1) dst[(*d)++] = *s++;
}
static void ds_emit_char(char *dst, int *d, int cap, char c) { if (*d < cap - 1) dst[(*d)++] = c; }

static void desugar_line(const char *src, char *dst, int cap, int *in_block) {
    int d = 0;
    const char *p = src;
    int in_str = 0;
    char q = 0;
    int last_code_semi = -1;   /* dst index of last code-region ';' */
    int line_code_start = -1;  /* first non-space code char in dst */
    int say_wrap = 0;
    /* unless condition { ... } -> if !(condition) { ... } */
    {
        const char *u = src; while (*u == ' ' || *u == '\t') u++;
        if (strncmp(u, "unless", 6) == 0 && (u[6] == ' ' || u[6] == '\t')) {
            const char *brace = strchr(u + 6, '{');
            if (brace) {
                int prefix = (int)(u - src);
                for (int i = 0; i < prefix && d < cap - 1; i++) dst[d++] = src[i];
                ds_emit(dst, &d, cap, "if !(");
                for (const char *q = u + 6; q < brace && d < cap - 1; q++) dst[d++] = *q;
                ds_emit(dst, &d, cap, ") ");
                p = brace; line_code_start = d;
            }
        }
    }
    while (*p && d < cap - 1) {
        if (*in_block) {
            if (p[0] == ']') { *in_block = 0; dst[d++] = *p++; continue; }
            dst[d++] = *p++;
            continue;
        }
        if (p[0] == '#' && p[1] == '[') { *in_block = 1; dst[d++] = *p++; dst[d++] = *p++; continue; }
        if (in_str) {
            dst[d++] = *p;
            if (*p == q) in_str = 0;
            p++;
            continue;
        }
        if (p[0] == '#' || (p[0] == '/' && p[1] == '/')) {
            if (p[0] == '/') { dst[d++] = '#'; p += 2; }
            while (*p && *p != '\n' && *p != '\r' && d < cap - 1) dst[d++] = *p++;
            continue;
        }
        if (p[0] == '"' || p[0] == '\'') {
            q = p[0]; in_str = 1;
            if (line_code_start < 0) line_code_start = d;
            dst[d++] = *p++;
            continue;
        }
        /* word-boundary helpers */
        int prev_is_word = (d > 0) && (isalnum((unsigned char)dst[d - 1]) || dst[d - 1] == '_');
        /* say@target expr -> say_target("target", expr) */
        if (!prev_is_word && strncmp(p, "say@", 4) == 0) {
            const char *t = p + 4; size_t tn = 0; while (isalnum((unsigned char)t[tn]) || t[tn] == '_') tn++;
            if (tn > 0 && tn < 32 && (t[tn] == ' ' || t[tn] == '\t')) {
                ds_emit(dst, &d, cap, "say_target(\""); for (size_t i = 0; i < tn; ++i) ds_emit_char(dst, &d, cap, t[i]); ds_emit(dst, &d, cap, "\", "); p = t + tn; while (*p == ' ' || *p == '\t') p++; say_wrap = 1; continue;
            }
        }
        /* print -> say */
        if (!prev_is_word && strncmp(p, "print", 5) == 0 && (p[5] == ' ' || p[5] == '\t' || p[5] == '(')) {
            ds_emit(dst, &d, cap, "say");
            p += 5;
            if (line_code_start < 0) line_code_start = d;
            continue;
        }
        /* fn -> func */
        if (!prev_is_word && strncmp(p, "fn", 2) == 0 && (p[2] == ' ' || p[2] == '\t' || p[2] == '(')) {
            ds_emit(dst, &d, cap, "func");
            p += 2;
            if (line_code_start < 0) line_code_start = d;
            continue;
        }
        /* && -> and, || -> or */
        if (p[0] == '&' && p[1] == '&') { ds_emit(dst, &d, cap, "and"); p += 2; if (line_code_start < 0) line_code_start = d; continue; }
        if (p[0] == '|' && p[1] == '|') { ds_emit(dst, &d, cap, "or");  p += 2; if (line_code_start < 0) line_code_start = d; continue; }
        /* x++ / x-- -> x = x +/- 1 */
        if ((p[0] == '+' && p[1] == '+') || (p[0] == '-' && p[1] == '-')) {
            int k = d;
            while (k > 0 && (isalnum((unsigned char)dst[k - 1]) || dst[k - 1] == '_')) k--;
            if (k < d) {
                char ident[256];
                int idlen = d - k;
                if (idlen < 250) {
                    memcpy(ident, dst + k, idlen); ident[idlen] = 0;
                    d = k;
                    /* Emit the expansion through the bounded helper.  The
                     * previous sprintf could overrun DS_MAX_LINE when a
                     * nearly-full source line contained ++/--. */
                    ds_emit(dst, &d, cap, ident);
                    ds_emit(dst, &d, cap, " = ");
                    ds_emit(dst, &d, cap, ident);
                    ds_emit(dst, &d, cap, p[0] == '+' ? " + 1" : " - 1");
                    p += 2;
                    if (line_code_start < 0) line_code_start = d;
                    continue;
                }
            }
        }
        if (p[0] == ';') {
            if (say_wrap) { ds_emit(dst, &d, cap, ")"); say_wrap = 0; }
            dst[d++] = *p++;
            last_code_semi = d - 1;
            if (line_code_start < 0) line_code_start = d;
            continue;
        }
        dst[d++] = *p++;
        if (line_code_start < 0 && !isspace((unsigned char)p[-1])) line_code_start = d;
    }
    /* remove a code-region trailing ';' (keep the newline) */
    if (last_code_semi >= 0) {
        int e = d;
        while (e > last_code_semi + 1 && (dst[e - 1] == ' ' || dst[e - 1] == '\t' || dst[e - 1] == '\n' || dst[e - 1] == '\r')) e--;
        if (e == last_code_semi + 1) {
            memmove(dst + last_code_semi, dst + last_code_semi + 1, (size_t)(d - last_code_semi - 1));
            d--;
        }
    }
    if (say_wrap) {
        int e = d; while (e > 0 && (dst[e - 1] == '\n' || dst[e - 1] == '\r' || dst[e - 1] == ' ' || dst[e - 1] == '\t')) e--;
        if (e < d && d < cap - 1) memmove(dst + e + 1, dst + e, (size_t)(d - e));
        if (e < cap - 1) { dst[e] = ')'; d++; }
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
        desugar_line(raw, clean, sizeof clean, &in_block);
        fputs(clean, fo);
    }
    fclose(fi);
    if (fo != stdout) fclose(fo);
    fprintf(stderr, "desugar: %d lines processed -> %s\n", lineno, out ? out : "(stdout)");
    return 0;
}

/* Apply the whole rewrite to one buffer.  Same per-line rules as the CLI, so
   the two paths cannot drift: this calls desugar_line() rather than
   re-implementing it.  `out` may be NULL to measure the result.
   Line-at-a-time because desugar_line() is (it carries the block-comment
   state across calls), and the CLI has always been line-oriented. */
char *desugar_source(const char *src) {
    if (!src) return NULL;
    size_t cap = strlen(src) * 4 + 64;   /* the sugar expansions can grow lines */
    char *out = malloc(cap);
    if (!out) return NULL;
    size_t d = 0;
    char raw[DS_MAX_LINE];
    char clean[DS_MAX_LINE];
    int in_block = 0;
    const char *p = src;
    out[0] = 0;
    while (*p) {
        size_t n = 0;
        while (*p && *p != '\n' && n < sizeof raw - 1) raw[n++] = *p++;
        raw[n] = 0;
        if (*p == '\n') p++;
        desugar_line(raw, clean, sizeof clean, &in_block);
        size_t cl = strlen(clean);
        if (d + cl + 2 >= cap) {
            cap = (d + cl + 2) * 2;
            char *grown = realloc(out, cap);
            if (!grown) { free(out); return NULL; }
            out = grown;
        }
        memcpy(out + d, clean, cl);
        d += cl;
        if (*p || n) out[d++] = '\n';
        out[d] = 0;
    }
    return out;
}

void desugar_mod_register(VM *vm) {
    (void)vm; /* CLI-only: inimerse --desugar in.im out.im */
}
