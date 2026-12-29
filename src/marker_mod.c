#include "marker_mod.h"
#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int g_markers_on = 0;
static int g_markers_zh = 0;

void markers_enable(void) { g_markers_on = 1; }
int markers_enabled(void) { return g_markers_on; }

int markers_set_lang(const char *lang) {
    if (!lang) return 2;
    if (strcmp(lang, "en") == 0) { g_markers_zh = 0; return 0; }
    if (strcmp(lang, "zh") == 0) { g_markers_zh = 1; return 0; }
    return 2;
}

typedef struct {
    const char *token;
    const char *en;
    const char *zh;
} MarkerDef;

static const MarkerDef marker_defs[] = {
    {"@to do",      "To Do",      "\xe5\xbe\x85\xe5\xae\x9e\xe7\x8e\xb0"},
    {"@to improve", "To Improve", "\xe5\xbe\x85\xe6\x94\xb9\xe8\xbf\x9b"},
    {"@author",     "Author",     "\xe4\xbd\x9c\xe8\x80\x85"},
    {"@version",    "Version",    "\xe7\x89\x88\xe6\x9c\xac"},
    {"@profile",    "Profile",    "\xe6\x80\xa7\xe8\x83\xbd\xe5\x88\x86\xe6\x9e\x90"},
};

static int marker_is_word_char(unsigned char c) {
    return isalnum(c) || c == '_';
}

static void marker_trim(const char **start, const char **end) {
    while (*start < *end && (**start == ' ' || **start == '\t' || **start == '\r'))
        (*start)++;
    while (*end > *start && ((*end)[-1] == ' ' || (*end)[-1] == '\t' || (*end)[-1] == '\r'))
        (*end)--;
}

/* One comment line's text (no newline, no comment delimiters). */
static void marker_scan_segment(const char *text, size_t len) {
    size_t i = 0;
    while (i < len) {
        if (text[i] != '@') { i++; continue; }
        const MarkerDef *found = NULL;
        size_t found_len = 0;
        for (size_t m = 0; m < sizeof(marker_defs) / sizeof(marker_defs[0]); m++) {
            size_t tl = strlen(marker_defs[m].token);
            if (i + tl > len || memcmp(text + i, marker_defs[m].token, tl) != 0)
                continue;
            /* The marker must be a whole token: `@authority` is not `@author`,
               and `me@author` is an address rather than a marker. */
            if (i > 0 && marker_is_word_char((unsigned char)text[i - 1]))
                continue;
            if (i + tl < len && marker_is_word_char((unsigned char)text[i + tl]))
                continue;
            found = &marker_defs[m];
            found_len = tl;
            break;
        }
        if (!found) { i++; continue; }
        const char *content = text + i + found_len;
        const char *content_end = text + len;
        marker_trim(&content, &content_end);
        if (g_markers_zh)
            printf("%s\xef\xbc\x9a%.*s\n", found->zh, (int)(content_end - content), content);
        else
            printf("%s: %.*s\n", found->en, (int)(content_end - content), content);
        i += found_len;
    }
}

typedef struct {
    char *buf;
    size_t len;
    size_t cap;
} MarkerSeg;

static void marker_seg_append(MarkerSeg *seg, char c) {
    if (seg->len + 1 >= seg->cap) {
        size_t ncap = seg->cap ? seg->cap * 2 : 64;
        char *nb = realloc(seg->buf, ncap);
        if (!nb) return;
        seg->buf = nb;
        seg->cap = ncap;
    }
    seg->buf[seg->len++] = c;
}

static void marker_seg_flush(MarkerSeg *seg) {
    if (seg->len > 0) marker_scan_segment(seg->buf, seg->len);
    seg->len = 0;
}

static char *marker_read_all(const char *path, size_t *out_len) {
    FILE *fp = fopen(path, "rb");
    if (!fp) return NULL;
    if (fseek(fp, 0, SEEK_END) != 0) { fclose(fp); return NULL; }
    long sz = ftell(fp);
    if (sz < 0) { fclose(fp); return NULL; }
    if (fseek(fp, 0, SEEK_SET) != 0) { fclose(fp); return NULL; }
    char *buf = malloc((size_t)sz + 1);
    if (!buf) { fclose(fp); return NULL; }
    size_t n = fread(buf, 1, (size_t)sz, fp);
    fclose(fp);
    buf[n] = '\0';
    *out_len = n;
    return buf;
}

int markers_print_file(const char *path) {
    if (!g_markers_on || !path) return 0;
    size_t plen = strlen(path);
    /* Bytecode and packaged jars are not source: their data is not comments. */
    if (plen > 5 && strcmp(path + plen - 5, ".inim") == 0) return 0;
    if (plen > 6 && strcmp(path + plen - 6, ".imjar") == 0) return 0;
    size_t len = 0;
    char *src = marker_read_all(path, &len);
    if (!src) return 1;

    MarkerSeg seg = {NULL, 0, 0};
    size_t i = 0;
    while (i < len) {
        char c = src[i];
        if (c == '"' || c == '\'') {
            /* String literal: same rule as src/lexer/lexer.c -- matching quote,
               backslash escapes the next byte, unterminated ends at newline. */
            char q = c;
            i++;
            while (i < len && src[i] != q && src[i] != '\n' && src[i] != '\r') {
                if (src[i] == '\\' && i + 1 < len) i += 2;
                else i++;
            }
            if (i < len && src[i] == q) i++;
            continue;
        }
        if (c == '/' && i + 1 < len && src[i + 1] == '/') {
            i += 2;
            size_t start = i;
            while (i < len && src[i] != '\n' && src[i] != '\r') i++;
            marker_scan_segment(src + start, i - start);
            continue;
        }
        if (c == '#') {
            if (i + 1 < len && src[i + 1] == '[') {
                i += 2;
                int depth = 1;
                seg.len = 0;
                while (i < len && depth > 0) {
                    char b = src[i];
                    if (b == '[') { depth++; i++; }
                    else if (b == ']') {
                        depth--;
                        i++;
                        if (depth == 0) {
                            marker_seg_flush(&seg);
                            /* The lexer treats the rest of the same line as
                               comment text after a block comment closes. */
                            size_t start = i;
                            while (i < len && src[i] != '\n' && src[i] != '\r') i++;
                            marker_scan_segment(src + start, i - start);
                            break;
                        }
                    } else if (b == '\n') {
                        marker_seg_flush(&seg);
                        i++;
                    } else if (b == '\r') {
                        marker_seg_flush(&seg);
                        i++;
                        if (i < len && src[i] == '\n') i++;
                    } else {
                        marker_seg_append(&seg, b);
                        i++;
                    }
                }
                if (depth > 0) marker_seg_flush(&seg);
                continue;
            }
            i++;
            size_t start = i;
            while (i < len && src[i] != '\n' && src[i] != '\r') i++;
            marker_scan_segment(src + start, i - start);
            continue;
        }
        i++;
    }
    free(seg.buf);
    free(src);
    return 0;
}
