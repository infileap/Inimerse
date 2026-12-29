#include "class_shape.h"
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* This is deliberately a front-end shape model, not a value type system.
   A shape is a named member table; `&` merges, `|` keeps only common names,
   and `-` removes names.  No runtime representation is implied. */

typedef struct {
    char *name;
    char *kind;   /* "field", "method", "unknown", "conflict" */
    char *desc;   /* canonical descriptor; opaque to this module */
    int kindMask; /* field=1, method=2, unknown=4; conflicts union their inputs */
    int *providers; /* class indices whose declaration supplies this member */
    int providerCount;
} ShapeMember;

typedef struct {
    ShapeMember *members;
    int count;
    bool constructible;
} Shape;

typedef struct {
    char *name;
    Stmt *decl;
    Shape shape;
    int state;    /* 0 = unseen, 1 = resolving, 2 = done */
} ClassEntry;

typedef struct {
    ClassEntry *entries;
    int count;
    const char *current_name;
    SourceSpan current_span;
} ShapeCtx;

typedef struct {
    char *s;
    size_t len;
    size_t cap;
} Buf;

static void cs_error(SourceSpan span, const char *fmt, ...) {
    va_list ap;
    fprintf(stderr, "class error at line %d:%d: ", span.line, span.col);
    va_start(ap, fmt);
    vfprintf(stderr, fmt, ap);
    va_end(ap);
    fputc('\n', stderr);
    exit(1);
}

static void buf_append(Buf *b, const char *s) {
    size_t n = strlen(s);
    if (b->len + n + 1 > b->cap) {
        b->cap = (b->cap ? b->cap * 2 : 64);
        while (b->cap < b->len + n + 1) b->cap *= 2;
        b->s = realloc(b->s, b->cap);
    }
    memcpy(b->s + b->len, s, n);
    b->len += n;
    b->s[b->len] = '\0';
}

static char *buf_take(Buf *b) {
    if (!b->s) {
        b->cap = 8;
        b->s = malloc(b->cap);
        b->s[0] = '\0';
    }
    return b->s;
}

static const char *shape_op_text(ClassShapeType t) {
    switch (t) {
        case CLASS_SHAPE_INTERSECTION: return "&";
        case CLASS_SHAPE_DIFFERENCE: return "-";
        case CLASS_SHAPE_UNION: return "|";
        default: return "";
    }
}

/* A canonical spelling is used where a class-shape annotation participates in
   a member descriptor.  This is syntactic (not resolved) on purpose: two
   different class names are conservatively different descriptors. */
static char *shape_expr_canon(const ClassShapeExpr *e) {
    if (!e) return strdup("?");
    if (e->type == CLASS_SHAPE_NAME) {
        /* StringView is not NUL-terminated. */
        size_t n = e->name.length;
        char *s = malloc(n + 7);
        memcpy(s, "class ", 6);
        memcpy(s + 6, e->name.start, n);
        s[6 + n] = '\0';
        return s;
    }
    char *l = shape_expr_canon(e->left);
    char *r = shape_expr_canon(e->right);
    Buf b = {0};
    buf_append(&b, "(");
    buf_append(&b, l);
    buf_append(&b, " ");
    buf_append(&b, shape_op_text(e->type));
    buf_append(&b, " ");
    buf_append(&b, r);
    buf_append(&b, ")");
    free(l);
    free(r);
    return buf_take(&b);
}

static const char *member_kind_text(ClassMemberKind k) {
    return k == CLASS_MEMBER_FIELD ? "field" : "method";
}

static char *member_desc(const ClassMember *m) {
    Buf b = {0};
    if (m->kind == CLASS_MEMBER_FIELD) {
        buf_append(&b, "F|type=");
        char *t = shape_expr_canon(m->type);
        buf_append(&b, t);
        free(t);
        /* Defaults are deliberately outside the shape descriptor: they are
           initialization policy, not part of a member's structural type. */
        buf_append(&b, "|default=-");
    } else {
        buf_append(&b, "M|params=");
        for (int i = 0; i < m->paramCount; i++) {
            if (i) buf_append(&b, ",");
            size_t n = m->params[i].name.length;
            char *pn = malloc(n + 1);
            memcpy(pn, m->params[i].name.start, n);
            pn[n] = '\0';
            buf_append(&b, pn);
            free(pn);
            buf_append(&b, ":");
            char *pt = shape_expr_canon(m->params[i].type);
            buf_append(&b, pt);
            free(pt);
        }
        buf_append(&b, "|ret=");
        char *rt = shape_expr_canon(m->type);
        buf_append(&b, rt);
        free(rt);
        if (m->isInit) buf_append(&b, "|init");
    }
    return buf_take(&b);
}

static Shape shape_empty(void) {
    Shape s = {0};
    s.constructible = true;
    return s;
}

static void shape_free(Shape *s) {
    for (int i = 0; i < s->count; i++) {
        free(s->members[i].name);
        free(s->members[i].kind);
        free(s->members[i].desc);
        free(s->members[i].providers);
    }
    free(s->members);
    s->members = NULL;
    s->count = 0;
}

static int shape_find(const Shape *s, const char *name) {
    for (int i = 0; i < s->count; i++)
        if (strcmp(s->members[i].name, name) == 0) return i;
    return -1;
}

static void shape_append_mask(Shape *s, const char *name, const char *kind,
                              const char *desc, int kindMask,
                              const int *providers, int providerCount);

static void shape_append_ex(Shape *s, const char *name, const char *kind,
                            const char *desc, const int *providers,
                            int providerCount) {
    int kindMask = strcmp(kind, "field") == 0 ? 1 :
                   strcmp(kind, "method") == 0 ? 2 :
                   strcmp(kind, "unknown") == 0 ? 4 : 0;
    shape_append_mask(s, name, kind, desc, kindMask, providers, providerCount);
}

static void shape_append_mask(Shape *s, const char *name, const char *kind,
                              const char *desc, int kindMask,
                              const int *providers, int providerCount) {
    s->members = realloc(s->members, (s->count + 1) * sizeof(ShapeMember));
    ShapeMember *m = &s->members[s->count++];
    m->name = strdup(name);
    m->kind = strdup(kind);
    m->desc = strdup(desc);
    m->kindMask = kindMask;
    m->providerCount = providerCount;
    m->providers = providerCount ? malloc(providerCount * sizeof(int)) : NULL;
    if (providerCount) memcpy(m->providers, providers, providerCount * sizeof(int));
}

static Shape shape_copy(const Shape *src, bool constructible) {
    Shape out = {0};
    out.constructible = constructible;
    for (int i = 0; i < src->count; i++)
        shape_append_mask(&out, src->members[i].name, src->members[i].kind,
                          src->members[i].desc, src->members[i].kindMask,
                          src->members[i].providers,
                          src->members[i].providerCount);
    return out;
}

static bool provider_has(const int *providers, int count, int idx) {
    for (int i = 0; i < count; i++)
        if (providers[i] == idx) return true;
    return false;
}

static int *provider_union(const int *a, int ac, const int *b, int bc, int *outN) {
    int *out = malloc((ac + bc) * sizeof(int) + 1);
    int n = 0;
    for (int i = 0; i < ac; i++) out[n++] = a[i];
    for (int i = 0; i < bc; i++) {
        if (!provider_has(out, n, b[i])) out[n++] = b[i];
    }
    *outN = n;
    return out;
}

static int *provider_intersect(const int *a, int ac, const int *b, int bc,
                               int *outN) {
    int *out = malloc((ac < bc ? ac : bc) * sizeof(int) + 1);
    int n = 0;
    for (int i = 0; i < ac; i++)
        if (provider_has(b, bc, a[i])) out[n++] = a[i];
    *outN = n;
    return out;
}

static int find_class(ShapeCtx *ctx, const char *name) {
    for (int i = 0; i < ctx->count; i++)
        if (strcmp(ctx->entries[i].name, name) == 0) return i;
    return -1;
}

static Shape resolve_class(ShapeCtx *ctx, int idx);

static Shape shape_of_expr(ShapeCtx *ctx, const ClassShapeExpr *e) {
    if (!e) return shape_empty();
    if (e->type == CLASS_SHAPE_NAME) {
        size_t n = e->name.length;
        char *name = malloc(n + 1);
        memcpy(name, e->name.start, n);
        name[n] = '\0';
        int idx = find_class(ctx, name);
        if (idx < 0) cs_error(e->span, "unknown class '%s'", name);
        if (ctx->entries[idx].state == 1)
            cs_error(ctx->current_span, "cyclic class shape through '%s'", name);
        Shape s = resolve_class(ctx, idx);
        Shape out = shape_copy(&s, s.constructible);
        free(name);
        return out;
    }

    Shape l = shape_of_expr(ctx, e->left);
    Shape r = shape_of_expr(ctx, e->right);
    Shape out = {0};
    out.constructible = l.constructible && r.constructible;

    if (e->type == CLASS_SHAPE_INTERSECTION) {
        for (int i = 0; i < l.count; i++) {
            const ShapeMember *lm = &l.members[i];
            int j = shape_find(&r, lm->name);
            if (j < 0) {
                shape_append_mask(&out, lm->name, lm->kind, lm->desc,
                                  lm->kindMask, lm->providers,
                                  lm->providerCount);
                continue;
            }
            const ShapeMember *rm = &r.members[j];
            int pn = 0;
            int *providers = provider_intersect(lm->providers, lm->providerCount,
                                                rm->providers, rm->providerCount,
                                                &pn);
            if (strcmp(lm->kind, rm->kind) == 0 &&
                strcmp(lm->desc, rm->desc) == 0 && pn > 0) {
                shape_append_mask(&out, lm->name, lm->kind, lm->desc,
                                  lm->kindMask | rm->kindMask, providers, pn);
            } else {
                /* A class body may restate this name; unresolved conflicts are
                   reported only after the body has been applied. */
                shape_append_mask(&out, lm->name, "conflict",
                                  "conflicting descriptors or providers in intersection",
                                  lm->kindMask | rm->kindMask, providers, pn);
            }
            free(providers);
        }
        for (int i = 0; i < r.count; i++) {
            const ShapeMember *rm = &r.members[i];
            if (shape_find(&l, rm->name) < 0)
                shape_append_mask(&out, rm->name, rm->kind, rm->desc,
                                  rm->kindMask, rm->providers,
                                  rm->providerCount);
        }
    } else if (e->type == CLASS_SHAPE_UNION) {
        out.constructible = false;
        for (int i = 0; i < l.count; i++) {
            const ShapeMember *lm = &l.members[i];
            int j = shape_find(&r, lm->name);
            if (j < 0) continue;
            const ShapeMember *rm = &r.members[j];
            int pn = 0;
            int *providers = provider_union(lm->providers, lm->providerCount,
                                            rm->providers, rm->providerCount,
                                            &pn);
            if (strcmp(lm->kind, rm->kind) == 0 &&
                strcmp(lm->desc, rm->desc) == 0) {
                shape_append_mask(&out, lm->name, lm->kind, lm->desc,
                                  lm->kindMask | rm->kindMask, providers, pn);
            } else if (strcmp(lm->kind, "conflict") == 0 ||
                       strcmp(rm->kind, "conflict") == 0) {
                shape_append_mask(&out, lm->name, "conflict",
                                  "conflicting descriptors in union",
                                  lm->kindMask | rm->kindMask, providers, pn);
            } else if (strcmp(lm->kind, "field") == 0 &&
                       strcmp(rm->kind, "field") == 0) {
                /* Formal model: field descriptor mismatch yields an unknown
                   field type, not a hard conflict. */
                shape_append_mask(&out, lm->name, "unknown",
                                  "unknown field descriptor in union",
                                  4, providers, pn);
            } else if (strcmp(lm->kind, "unknown") == 0 ||
                       strcmp(rm->kind, "unknown") == 0) {
                shape_append_mask(&out, lm->name, "unknown",
                                  "unknown member descriptor in union",
                                  4, providers, pn);
            } else if (strcmp(lm->kind, rm->kind) != 0) {
                /* field/method mismatch: the common name is not a member. */
            } else {
                shape_append_mask(&out, lm->name, "unknown",
                                  "unknown member descriptor in union",
                                  4, providers, pn);
            }
            free(providers);
        }
    } else { /* difference */
        out.constructible = l.constructible;
        for (int i = 0; i < l.count; i++) {
            const ShapeMember *lm = &l.members[i];
            if (shape_find(&r, lm->name) < 0)
                shape_append_mask(&out, lm->name, lm->kind, lm->desc,
                                  lm->kindMask, lm->providers,
                                  lm->providerCount);
        }
    }
    shape_free(&l);
    shape_free(&r);
    return out;
}

static void validate_shape_names(ShapeCtx *ctx, const ClassShapeExpr *e,
                                 SourceSpan decl_span) {
    if (!e) return;
    if (e->type == CLASS_SHAPE_NAME) {
        size_t n = e->name.length;
        char *name = malloc(n + 1);
        memcpy(name, e->name.start, n);
        name[n] = '\0';
        if (find_class(ctx, name) < 0)
            cs_error(e->span, "unknown class '%s' in class member annotation", name);
        free(name);
        return;
    }
    validate_shape_names(ctx, e->left, decl_span);
    validate_shape_names(ctx, e->right, decl_span);
}

static void validate_body_annotations(ShapeCtx *ctx, Stmt *decl) {
    for (int i = 0; i < decl->classStmt.memberCount; i++) {
        ClassMember *m = &decl->classStmt.members[i];
        validate_shape_names(ctx, m->type, m->span);
        for (int j = 0; j < m->paramCount; j++)
            validate_shape_names(ctx, m->params[j].type, m->params[j].span);
    }
}

static Shape resolve_class(ShapeCtx *ctx, int idx) {
    ClassEntry *ce = &ctx->entries[idx];
    if (ce->state == 2) return ce->shape;
    if (ce->state == 1)
        cs_error(ctx->current_span, "cyclic class shape through '%s'", ce->name);
    ce->state = 1;

    const char *saved_name = ctx->current_name;
    SourceSpan saved_span = ctx->current_span;
    ctx->current_name = ce->name;
    ctx->current_span = ce->decl->span;

    Shape shape = shape_empty();
    if (ce->decl->classStmt.shape) {
        shape_free(&shape);
        shape = shape_of_expr(ctx, ce->decl->classStmt.shape);
    }

    Stmt *decl = ce->decl;
    if (!shape.constructible && decl->classStmt.hasBody) {
        for (int i = 0; i < decl->classStmt.memberCount; i++)
            cs_error(decl->classStmt.members[i].span,
                     "class body is not allowed on a non-constructible shape (class '%s')",
                     ce->name);
    }

    /* Duplicate names inside the body are always an error. */
    for (int i = 0; i < decl->classStmt.memberCount; i++) {
        for (int j = 0; j < i; j++) {
            StringView a = decl->classStmt.members[i].name;
            StringView b = decl->classStmt.members[j].name;
            if (a.length == b.length && memcmp(a.start, b.start, a.length) == 0)
                cs_error(decl->classStmt.members[i].span,
                         "duplicate member '%.*s' in class '%s' body",
                         (int)a.length, a.start, ce->name);
        }
    }

    for (int i = 0; i < decl->classStmt.memberCount; i++) {
        ClassMember *m = &decl->classStmt.members[i];
        size_t n = m->name.length;
        char *name = malloc(n + 1);
        memcpy(name, m->name.start, n);
        name[n] = '\0';
        int old = shape_find(&shape, name);
        char *desc = member_desc(m);
        if (m->hasType || m->type) {
            validate_shape_names(ctx, m->type, m->span);
            for (int j = 0; j < m->paramCount; j++)
                validate_shape_names(ctx, m->params[j].type, m->params[j].span);
        }
        if (old >= 0) {
            int oldMask = shape.members[old].kindMask & 3;
            int newMask = m->kind == CLASS_MEMBER_FIELD ? 1 : 2;
            if (oldMask == 3)
                cs_error(m->span,
                         "member '%s' is a field in one shape and a method in another; "
                         "a class body cannot repair a field/method clash in class '%s'",
                         name, ce->name);
            if (oldMask != 0 && (oldMask & newMask) == 0)
                cs_error(m->span,
                         "restating member '%s' cannot change its field/method kind in class '%s'",
                         name, ce->name);
            /* Restatement replaces the descriptor/provider in place; field
               order from the inherited shape is preserved. */
            ShapeMember *sm = &shape.members[old];
            free(sm->kind);
            free(sm->desc);
            free(sm->providers);
            sm->kind = strdup(member_kind_text(m->kind));
            sm->desc = strdup(desc);
            sm->providers = malloc(sizeof(int));
            sm->providers[0] = idx;
            sm->providerCount = 1;
            sm->kindMask = newMask;
        } else {
            shape_append_ex(&shape, name, member_kind_text(m->kind), desc, &idx, 1);
        }
        free(desc);
        free(name);
    }

    for (int i = 0; i < shape.count; i++) {
        if (strcmp(shape.members[i].kind, "conflict") == 0)
            cs_error(ce->decl->span,
                     "member '%s' has conflicting descriptors in class '%s'; restate it in the class body",
                     shape.members[i].name, ce->name);
    }

    validate_body_annotations(ctx, decl);

    ce->shape = shape;
    ce->state = 2;
    ctx->current_name = saved_name;
    ctx->current_span = saved_span;
    return ce->shape;
}

static void collect_classes(ShapeCtx *ctx, Program *prog) {
    for (int i = 0; i < prog->count; i++) {
        Stmt *s = prog->stmts[i];
        if (s->type != STMT_CLASS) continue;
        size_t n = s->classStmt.name.length;
        char *name = malloc(n + 1);
        memcpy(name, s->classStmt.name.start, n);
        name[n] = '\0';
        if (find_class(ctx, name) >= 0)
            cs_error(s->span, "duplicate class '%s'", name);
        ctx->entries = realloc(ctx->entries, (ctx->count + 1) * sizeof(ClassEntry));
        ClassEntry *e = &ctx->entries[ctx->count++];
        memset(e, 0, sizeof(*e));
        e->name = name;
        e->decl = s;
    }
}

static void dump_shapes(ShapeCtx *ctx) {
    if (!getenv("INIMERSE_CLASS_DUMP")) return;
    for (int i = 0; i < ctx->count; i++) {
        ClassEntry *e = &ctx->entries[i];
        char *expr = shape_expr_canon(e->decl->classStmt.shape);
        printf("class %s constructible=%d expr=%s {", e->name,
               e->shape.constructible ? 1 : 0, expr);
        free(expr);
        for (int j = 0; j < e->shape.count; j++) {
            ShapeMember *m = &e->shape.members[j];
            printf("%s %s:", m->name, m->kind);
            printf("%s", m->desc);
            if (j + 1 < e->shape.count) printf(";");
        }
        printf("}\n");
    }
}

void class_shape_check(Program *prog) {
    ShapeCtx ctx = {0};
    collect_classes(&ctx, prog);
    for (int i = 0; i < ctx.count; i++) {
        if (ctx.entries[i].state == 0) resolve_class(&ctx, i);
    }
    dump_shapes(&ctx);
    for (int i = 0; i < ctx.count; i++) shape_free(&ctx.entries[i].shape);
    for (int i = 0; i < ctx.count; i++) free(ctx.entries[i].name);
    free(ctx.entries);
}
