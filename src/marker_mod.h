#ifndef INIMERSE_MARKER_MOD_H
#define INIMERSE_MARKER_MOD_H

/* Comment-marker output (--show-markers / --lang).
 *
 * Off by default: markers_enabled() is 0 until markers_enable() runs, so a
 * program that never asks for the switch behaves and prints exactly as before.
 * The language selects only the marker labels (en / zh); every other diagnostic
 * in the engine stays English.  Markers are read from comments only -- line
 * comments `# ...` / `// ...` and block comments `#[ ... ]` -- using the same
 * lexical rules as src/lexer/lexer.c, never from string literals or code. */

void markers_enable(void);
int markers_enabled(void);

/* "en" (default) or "zh".  Returns 0 on success, 2 for any other value. */
int markers_set_lang(const char *lang);

/* Print one line per marker found in the source comments of `path` to stdout.
 * Never writes to `path` or any compile output.  Returns 0 on success, 1 when
 * the file cannot be read. */
int markers_print_file(const char *path);

#endif
