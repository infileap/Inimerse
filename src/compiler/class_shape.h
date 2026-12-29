#ifndef CLASS_SHAPE_H
#define CLASS_SHAPE_H

#include "../parser/parser.h"

/* P0 front-end check for `class` declarations and class-shape expressions.
   It only collects/validates shapes; it does not generate runtime code. */
void class_shape_check(Program *prog);

#endif
