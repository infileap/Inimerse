#ifndef INIMERSE_PLATFORM_SYNC_H
#define INIMERSE_PLATFORM_SYNC_H

/* IM_PLATFORM_* / IM_HAS_* -- the compile-time capability table.
   Carried through here because vm.h includes this header and every module
   includes vm.h, so a module can ask "is this Windows?" by NAME instead of
   testing _WIN32 itself.  Measured 2026-12-15: seven files under src/mod/
   spelled the raw macro while src/platform/pal_features.h, which declares the
   flags, had ZERO consumers -- the declaration existed and nothing read it.
   Included from THIS header (not vm.h) because docs/ cites vm.h's lines and
   nothing cites this one: adding a line to a cited header moves every number
   below it, which is what check_line_refs measures. */
#include "pal_features.h"

typedef struct ImMutex ImMutex;

ImMutex *im_mutex_new(void);
void im_mutex_free(ImMutex *mutex);
void im_mutex_lock(ImMutex *mutex);
void im_mutex_unlock(ImMutex *mutex);

#endif
