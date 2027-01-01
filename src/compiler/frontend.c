/* Compiler front-end source stage: the sugar rewrite is a real stage of the
   compiler pipeline, not a CLI-only preprocessor.

   desugar_source_mapped() (src/desugar_mod.c) is the single rewrite+map
   implementation.  Both entry points the compiler exposes -- the in-memory
   stage used by run/compile --desugar and the external `--desugar in [out]`
   writer -- call it here, so the transformed bytes and the byte -> original
   (line, column) map cannot drift between the two paths.  With the stage off
   the front end is still parse_program_file() with no rewrite. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

#include "compiler.h"
#include "../parser/parser.h"
#include "../common/common.h"
#include "../desugar_mod.h"

char *compiler_desugar_stage_apply(const char *source, struct DesugarMap **map_out) {
    DesugarMap *map = NULL;
    char *out = desugar_source_mapped(source, &map);
    if (!out) {
        if (map_out) *map_out = NULL;
        return NULL;
    }
    if (map_out) {
        *map_out = (struct DesugarMap *)map;
    } else {
        desugar_map_free(map);
    }
    return out;
}

/* Number of lines as desugar_file()'s fgets loop saw them: every '\n' ends a
   line, and a non-empty tail without '\n' is one more line. */
static int stage_line_count(const char *src) {
    int lines = 0;
    size_t n = strlen(src);
    for (size_t i = 0; i < n; i++) {
        if (src[i] == '\n') lines++;
    }
    if (n > 0 && src[n - 1] != '\n') lines++;
    return lines;
}

int compiler_desugar_stage_write_file(const char *in, const char *out) {
    FILE *fi = fopen(in, "rb");
    if (!fi) {
        fprintf(stderr, "desugar: cannot read %s\n", in);
        return 1;
    }
    if (fseek(fi, 0, SEEK_END) != 0) {
        fclose(fi);
        fprintf(stderr, "desugar: cannot read %s\n", in);
        return 1;
    }
    long len = ftell(fi);
    if (len < 0) {
        fclose(fi);
        fprintf(stderr, "desugar: cannot read %s\n", in);
        return 1;
    }
    rewind(fi);
    char *src = (char *)malloc((size_t)len + 1);
    if (!src) {
        fclose(fi);
        fprintf(stderr, "desugar: out of memory\n");
        return 1;
    }
    size_t rd = fread(src, 1, (size_t)len, fi);
    fclose(fi);
    src[rd] = '\0';

    int lines = stage_line_count(src);
    char *text = compiler_desugar_stage_apply(src, NULL);
    free(src);
    if (!text) {
        fprintf(stderr, "desugar: out of memory\n");
        return 1;
    }
    FILE *fo = out ? fopen(out, "wb") : stdout;
    if (!fo) {
        fprintf(stderr, "desugar: cannot write %s\n", out);
        free(text);
        return 1;
    }
#ifdef _WIN32
    if (!out) _setmode(_fileno(stdout), _O_BINARY);
#endif
    fputs(text, fo);
    if (out) fclose(fo);
    fprintf(stderr, "desugar: %d lines processed -> %s\n", lines, out ? out : "(stdout)");
    free(text);
    return 0;
}

Program *compiler_frontend_load(const char *path, int enable_desugar, CompilerFrontendInput *input_out) {
    if (input_out) {
        input_out->text = NULL;
        input_out->map = NULL;
        input_out->desugared = 0;
    }
    if (!enable_desugar) return parse_program_file(path);

    char *raw = inim_load_text(path);
    if (!raw) return NULL;
    DesugarMap *map = NULL;
    char *text = desugar_source_mapped(raw, &map);
    free(raw);
    if (!text) return NULL;
    if (input_out) {
        input_out->text = text;
        input_out->map = (struct DesugarMap *)map;
        input_out->desugared = 1;
    }
    /* The buffer and map are deliberately retained: the AST's StringViews
       point into the transformed text and the parser/diagnostics can consult
       the map after the parse returns (same lifetime as parse_program_file's
       intentionally leaked source). */
    return parse_program_mapped(text, map);
}
