#include "../vm/vm.h"
#include <stdio.h>

static void unsupported(const char *name) { fprintf(stderr, "inimerse: capability '%s' is not available on this POSIX build yet\n", name); }
#define STUB_REG(name) void name(VM *vm) { (void)vm; }
STUB_REG(gui_mod_register) STUB_REG(build_mod_register) STUB_REG(io_mod_register)
STUB_REG(identity_mod_register)
STUB_REG(social_mod_register) STUB_REG(ai_mod_register)
int build_project_impl(void *vm, const char *cfg, int mode, const char *out) { (void)vm;(void)cfg;(void)mode;(void)out; unsupported("build"); return -1; }
/* lint_check and desugar_file are provided by their portable implementations. */

/*
 * Keep the GUI registration stub weak so the optional SDL3 GUI module
 * (INIMERSE_GUI_SDL3=ON, src/gui/gui_sdl_mod.c) can provide the strong
 * gui_mod_register symbol.  With the option OFF this remains a no-op stub.
 * Appended at the end so existing cited line numbers and anchor text in this
 * file do not move.
 */
#if defined(__GNUC__) || defined(__clang__)
#pragma weak gui_mod_register
#endif
