/* wasm_backend.c - minimal WebAssembly MVP output backend
 *
 * Emits a standalone .wasm binary (no external toolchain needed).  Every
 * variable/temp is an 8-byte linear-memory slot [tag: i32][payload: i64],
 * tags NIL=0 INT=1 FLOAT=2 BOOL=3 (STRING=4 traps at runtime).  Arithmetic,
 * comparison and truthiness semantics mirror the C VM exactly:
 *   - L_ADD/L_SUB/L_MUL: int ops are 32-bit, overflow -> float
 *   - L_DIV: always double; int/0 throws division_by_zero
 *   - L_MOD: int%int, else (int)as_double(a) % (int)as_double(b)
 *   - val_cmp: ordering comparisons go through the double path
 *   - val_eq: same-tag payload compare; cross int/float via double
 *   - L_JUMP_IF_FALSE truthiness (0 / 0.0 / nil are false)
 * Output goes through the fixed import table (docs/WASM.md PAL principle):
 *   env.im_print_int(i64) / env.im_print_float(f64) / env.im_print_bool(i32)
 *   env.im_print_nil() / env.im_error(i32)
 * Unsupported constructs are rejected at compile time with line numbers. */
#include "wasm_backend.h"
#include "../vm/vm.h"
#include "../parser/ast.h"
#include "../parser/parser.h"
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* ---------- binary buffer ---------- */
typedef struct { unsigned char *b; size_t n, cap; int blocks; } Buf;

static void bput(Buf *w, unsigned char c) {
    if (w->n == w->cap) { w->cap = w->cap ? w->cap * 2 : 4096; w->b = realloc(w->b, w->cap); }
    w->b[w->n++] = c;
}
static void bword(Buf *w, const char *s) {
    size_t len = strlen(s);
    if (len > 127) len = 127;
    bput(w, (unsigned char)len);
    for (size_t i = 0; i < len; i++) bput(w, (unsigned char)s[i]);
}
static void bleb_u(Buf *w, unsigned long v) {
    do { unsigned char c = v & 0x7F; v >>= 7; if (v) c |= 0x80; bput(w, c); } while (v);
}
static void bleb_s(Buf *w, long long v) {
    int more = 1;
    while (more) {
        unsigned char c = v & 0x7F;
        v >>= 7;
        if ((v == 0 && !(c & 0x40)) || (v == -1 && (c & 0x40))) more = 0;
        else c |= 0x80;
        bput(w, c);
    }
}
static void bf64(Buf *w, double d) {
    unsigned char *p = (unsigned char *)&d;
    for (int i = 0; i < 8; i++) bput(w, p[i]);
}

/* ---------- layout ---------- */
#define TAG_NIL 0
#define TAG_INT 1
#define TAG_FLOAT 2
#define TAG_BOOL 3
#define TAG_STR 4
#define TAG_ARR 5                          /* heap-allocated array (see below) */

#define FRAME_SLOTS 256
#define SLOT_BYTES 16                      /* [tag i32 @+0][pad][i64 payload @+8] */
#define FRAME_BYTES (FRAME_SLOTS * SLOT_BYTES) /* 4096 */
#define LOCAL_MAX 120
#define TEMP_BASE 128
#define TEMP_MAX 64
#define STACK_FRAMES 1024
#define GLOBALS_BASE (FRAME_BYTES + STACK_FRAMES * FRAME_BYTES) /* 4198400 */
#define MEM_PAGES 128

/* ---- linear-memory heap (docs/WASM.md "Heap") --------------------------
   Fixed-size arena carved out of the unused tail of linear memory.  Blocks
   carry a 16-byte header: [size i32 @+0][refs i32 @+4][next_free i32 @+8]
   [elements i32 @+12]; payloads are 16-byte aligned, which matches one boxed
   value slot.  Reclamation is deterministic (refcounts), never a tracing GC:
   the WebAssembly GC proposal is a different feature and is NOT implemented
   here.  Exhaustion is explicit - im_error(ERR_HEAP_EXHAUSTED) + trap.
   Allocation strategy is first-fit over a LIFO free list with a bump
   fallback; a freed block that abuts the bump top is trimmed back.        */
#define HEAP_HEADER 16
#define HEAP_BASE_RAW (GLOBALS_BASE + 512 * SLOT_BYTES)
#define HEAP_BASE (((HEAP_BASE_RAW) + 15) & ~15)
#define HEAP_END ((long long)MEM_PAGES * 65536)
#define HEAP_BYTES (HEAP_END - HEAP_BASE)
#define ARRAY_MAX_ELEMS ((HEAP_BYTES - HEAP_HEADER) / SLOT_BYTES)
/* host-visible error codes handed to env.im_error (tools/wasm_run.js) */
#define ERR_HEAP_EXHAUSTED 4
#define ERR_ARRAY_INDEX 5
#define ERR_ARRAY_OP 6
/* heap helper/benchmark functions are appended after the three ABI probes so
   that every existing function index stays valid */
#define HFN_ALLOC 0
#define HFN_FREE 1
#define HFN_RETAIN 2
#define HFN_RELEASE 3
#define HFN_COUNT 4
#define FUNC_HELPER(h) (FUNC_MAIN + 4 + g_func_count + (h))
#define FUNC_BENCH_SCALAR (FUNC_MAIN + 4 + g_func_count + HFN_COUNT)
#define FUNC_BENCH_SIMD (FUNC_MAIN + 5 + g_func_count + HFN_COUNT)

/* ---------- opcodes ---------- */
#define W_UNREACHABLE 0x00
#define W_BLOCK 0x02
#define W_LOOP 0x03
#define W_IF 0x04
#define W_ELSE 0x05
#define W_END 0x0B
#define W_BR 0x0C
#define W_BR_IF 0x0D
#define W_RETURN 0x0F
#define W_CALL 0x10
#define W_LOCAL_GET 0x20
#define W_LOCAL_SET 0x21
#define W_LOCAL_TEE 0x22
#define W_GLOBAL_GET 0x23
#define W_GLOBAL_SET 0x24
#define W_I32_LOAD 0x28
#define W_I64_LOAD 0x29
#define W_I32_LOAD8_U 0x2D
#define W_I32_STORE 0x36
#define W_I64_STORE 0x37
#define W_I32_STORE8 0x3A
#define W_MEMORY_SIZE 0x3F
#define W_MEMORY_GROW 0x40
#define W_I32_EQZ 0x45
#define W_I32_EQ 0x46
#define W_I32_NE 0x47
#define W_I32_LT_S 0x48
#define W_I32_LT_U 0x49
#define W_I32_GT_S 0x4A
#define W_I32_GT_U 0x4B
#define W_I32_GE_S 0x4E
#define W_I32_GE_U 0x4F
#define W_I64_EQ 0x51
#define W_I64_NE 0x52
#define W_I64_EQZ 0x50
#define W_I64_LT_S 0x53
#define W_I64_LT_U 0x54
#define W_I64_GT_S 0x55   /* 53=lt_s 54=lt_u 55=gt_s 56=gt_u */
#define W_I64_GT_U 0x56
#define W_I64_LE_S 0x57   /* 57=le_s 58=le_u 59=ge_s 60=ge_u */
#define W_I64_GE_S 0x59
#define W_I64_GE_U 0x5A
#define W_F64_EQ 0x61
#define W_F64_NE 0x62
#define W_F64_LT 0x63
#define W_F64_GT 0x64
#define W_F64_LE 0x65
#define W_F64_GE 0x66
#define W_I32_ADD 0x6A
#define W_I32_SUB 0x6B
#define W_I32_MUL 0x6C
#define W_I32_AND 0x71
#define W_I32_OR 0x72
#define W_I32_XOR 0x73
#define W_I32_SHL 0x74
#define W_I64_ADD 0x7C
#define W_I64_SUB 0x7D
#define W_I64_MUL 0x7E
#define W_I64_DIV_S 0x7F
#define W_I64_REM_S 0x81
#define W_I64_AND 0x83
#define W_I64_OR 0x84
#define W_I64_XOR 0x85
#define W_I64_SHL 0x86
#define W_I64_SHR_U 0x88
#define W_F64_ADD 0xA0
#define W_F64_SUB 0xA1
#define W_F64_MUL 0xA2
#define W_F64_DIV 0xA3
#define W_F64_FLOOR 0x9C
#define W_F64_NEG 0x9A
#define W_I32_CONST 0x41
#define W_I64_CONST 0x42
#define W_F64_CONST 0x44
#define W_I32_WRAP_I64 0xA7
/* SIMD (v128) - the 0xFD prefix takes a u32 LEB opcode (f64x2.add = FD F0 01) */
#define W_SIMD 0xFD
#define S_F64X2_SPLAT 0x14
#define S_F64X2_ADD 0xF0
#define S_F64X2_EXTRACT_LANE 0x21

#define W_I64_EXTEND_I32_S 0xAC
#define W_I64_EXTEND_I32_U 0xAD
#define W_F64_CONVERT_I32_S 0xB7
#define W_F64_CONVERT_I64_S 0xB9   /* f64.convert_i64_s: B7=i32_s, B8=i32_u, B9=i64_s */
#define W_I64_REINTERPRET_F64 0xBD
#define W_F64_REINTERPRET_I64 0xBF

/* func indices: 0..4 imports, 5 = main, 6.. = user funcs */
#define IMP_PRINT_INT 0
#define IMP_PRINT_FLOAT 1
#define IMP_PRINT_BOOL 2
#define IMP_PRINT_NIL 3
#define IMP_ERROR 4
#define FUNC_MAIN 5
#define GIDX_SP 0                          /* $sp global (mut i32) */
#define GIDX_HBUMP 1                       /* heap bump pointer (mut i32) */
#define GIDX_HFREE 2                       /* heap free-list head (mut i32) */

/* locals: 0 = base param; declared groups follow (see emit_locals_decl) */
#define LOC_TAGA 1
#define LOC_TAGB 2
#define LOC_RES 3
#define LOC_CNT 4
#define LOC_FBASE 5
#define LOC_IA 6
#define LOC_IB 7
#define LOC_IC 8                           /* i64: integer-op result, held here so the
                                              overflow check can still see both operands */
#define LOC_ARR 9                          /* i32: array base during indexing */
#define LOC_IDX 10                         /* i32: decoded array index */

/* slot address kinds */
#define KIND_FRAME 0                       /* via local 0 (own frame base) */
#define KIND_CALLEE 1                      /* via LOC_FBASE (callee frame) */
#define KIND_GLOBAL 2

/* ---------- context ---------- */
typedef struct { char *name; int slot; } Named;
typedef struct {
    Named locals[LOCAL_MAX];
    int local_count;
    const char *gdecls[LOCAL_MAX];
    int gdecl_count;
    int in_function;
    int nparams;                           /* params are released by the caller */
    int line;
} FnEnv;

typedef struct {
    Named globals[512];
    int global_count;
    struct { char *name; int params; } funcs[256];
    int func_count;
    char err[512];
    int line;
} Cg;

static int g_kind_writes, g_kind_conflicts;
static int g_type_checks, g_type_conflicts;

static char g_err[512];
const char *wasm_backend_last_error(void) { return g_err; }

static int fail(Cg *cg, FnEnv *env, const char *fmt, ...) {
    if (cg->err[0]) return -1;
    char msg[384];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(msg, sizeof(msg), fmt, ap);
    va_end(ap);
    snprintf(cg->err, sizeof(cg->err), "wasm MVP subset: %s (line %d)", msg, env ? env->line : cg->line);
    return -1;
}

/* ---------- emit helpers ---------- */
static void e(Buf *w, unsigned char op) {
    if (op == 0x02 || op == 0x03 || op == 0x04) w->blocks++;
    else if (op == 0x0B) w->blocks--;
    bput(w, op);
}
static void e_u(Buf *w, unsigned long v) { bleb_u(w, v); }
static void e_i(Buf *w, long long v) { bleb_s(w, v); }
static void e_i32c(Buf *w, long long v) { e(w, W_I32_CONST); e_i(w, v); }
static void e_i64c(Buf *w, long long v) { e(w, W_I64_CONST); e_i(w, v); }
static void e_f64c(Buf *w, double v) { e(w, W_F64_CONST); bf64(w, v); }
static void e_trunc_sat_i32(Buf *w) { e(w, 0xFC); e_u(w, 2); } /* i32.trunc_sat_f64_s: FC 02 */
/* i64.trunc_sat_f64_s: FC 06.  `%` narrows its operands to 64 bits; doing that
   through i32 saturated 3000000000 to INT32_MAX and made `3000000000 % 7`
   yield 1 instead of 4.  See docs/AUDIT.md §1.6. */
static void e_trunc_sat_i64(Buf *w) { e(w, 0xFC); e_u(w, 6); }

static void e_addr(Buf *w, int kind, int slot) {
    if (kind == KIND_GLOBAL) {
        e_i32c(w, GLOBALS_BASE + (long long)slot * SLOT_BYTES);
    } else {
        e(w, W_LOCAL_GET); e_u(w, kind == KIND_CALLEE ? LOC_FBASE : 0);
        e_i32c(w, (long long)slot * SLOT_BYTES);
        e(w, W_I32_ADD);
    }
}

/* ---------- ownership: deterministic refcount reclamation ----------------
   docs/WASM.md "Ownership".  A slot that OWNS a reference is a named local,
   a global, a callee parameter/return slot, or an array element slot; each
   owning slot counts exactly one reference.  Frame temporaries (slot >=
   TEMP_BASE) only BORROW, so a store into a temporary emits no refcount code
   at all.  Every store into an owning slot retains the new object and then
   releases the object it replaces; retain comes first so that 'a = a[0]'
   cannot free the object it is about to store.                              */
static int g_func_count;                    /* set before codegen, for FUNC_HELPER */

static void e_call_helper(Buf *w, int h) {
    e(w, W_CALL); e_u(w, (unsigned long)FUNC_HELPER(h));
}
/* if the value held in the LOC_TAGA/LOC_IA pair is an array, retain it */
static void e_ret_loaded(Buf *w) {
    e(w, W_LOCAL_GET); e_u(w, LOC_TAGA);
    e_i32c(w, TAG_ARR);
    e(w, W_I32_EQ);
    e(w, W_IF); e_u(w, 0x40);
    e(w, W_LOCAL_GET); e_u(w, LOC_IA); e(w, W_I32_WRAP_I64);
    e_call_helper(w, HFN_RETAIN);
    e(w, W_END);
}
/* if the slot holds an array, call retain/release on its pointer */
static void e_ref_slot(Buf *w, int kind, int slot, int h) {
    e_addr(w, kind, slot);
    e(w, W_I32_LOAD); e_u(w, 2); e_u(w, 0);
    e_i32c(w, TAG_ARR);
    e(w, W_I32_EQ);
    e(w, W_IF); e_u(w, 0x40);
    e_addr(w, kind, slot);
    e_i32c(w, 8); e(w, W_I32_ADD);
    e(w, W_I64_LOAD); e_u(w, 3); e_u(w, 0);
    e(w, W_I32_WRAP_I64);
    e_call_helper(w, h);
    e(w, W_END);
}
static int is_owned_slot(int kind, int slot) {
    if (kind == KIND_FRAME) return slot < TEMP_BASE;
    return 1;                              /* callee slot, global */
}

static void e_store_tag(Buf *w, int kind, int slot, int tag) {
    if (is_owned_slot(kind, slot)) e_ref_slot(w, kind, slot, HFN_RELEASE);
    e_addr(w, kind, slot);
    e_i32c(w, tag);
    e(w, W_I32_STORE); e_u(w, 2); e_u(w, 0);
}
static void e_store_payload_i64_from_stack(Buf *w, int kind, int slot) {
    /* stack: [value]; wasm store wants addr below value -> stage the value */
    e(w, W_LOCAL_SET); e_u(w, LOC_IB);
    e_addr(w, kind, slot);
    e_i32c(w, 8); e(w, W_I32_ADD);
    e(w, W_LOCAL_GET); e_u(w, LOC_IB);
    e(w, W_I64_STORE); e_u(w, 3); e_u(w, 0);
}
static void e_store_payload_f64_from_stack(Buf *w, int kind, int slot) {
    e(w, W_I64_REINTERPRET_F64);
    e_store_payload_i64_from_stack(w, kind, slot);
}
static void e_store_int_const(Buf *w, int kind, int slot, long long v) {
    e_store_tag(w, kind, slot, TAG_INT);
    e_i64c(w, v);
    e_store_payload_i64_from_stack(w, kind, slot);
}
static void e_store_float_const(Buf *w, int kind, int slot, double v) {
    e_store_tag(w, kind, slot, TAG_FLOAT);
    e_f64c(w, v);
    e(w, W_I64_REINTERPRET_F64);
    e_store_payload_i64_from_stack(w, kind, slot);
}
static void e_store_bool_const(Buf *w, int kind, int slot, int v) {
    e_store_tag(w, kind, slot, TAG_BOOL);
    e_i64c(w, v ? 1 : 0);
    e_store_payload_i64_from_stack(w, kind, slot);
}
/* store BOOL from an i32 on the stack */
static void e_store_bool_from_stack(Buf *w, int kind, int slot) {
    e_store_tag(w, kind, slot, TAG_BOOL);
    e(w, W_I64_EXTEND_I32_S);
    e_store_payload_i64_from_stack(w, kind, slot);
}

static void e_load_val(Buf *w, int which, int kind, int slot) {
    int tloc = which ? LOC_TAGB : LOC_TAGA;
    int iloc = which ? LOC_IB : LOC_IA;
    e_addr(w, kind, slot);
    e(w, W_I32_LOAD); e_u(w, 2); e_u(w, 0);
    e(w, W_LOCAL_SET); e_u(w, tloc);
    e_addr(w, kind, slot);
    e_i32c(w, 8); e(w, W_I32_ADD);
    e(w, W_I64_LOAD); e_u(w, 3); e_u(w, 0);
    e(w, W_LOCAL_SET); e_u(w, iloc);
}

/* push f64 interpretation of the loaded value (val_as_double) */
static void e_push_as_double(Buf *w, int which) {
    int tloc = which ? LOC_TAGB : LOC_TAGA;
    int iloc = which ? LOC_IB : LOC_IA;
    e(w, W_LOCAL_GET); e_u(w, tloc);
    e(w, W_IF); e_u(w, 0x7C);                        /* f64 result; not NIL */
    e(w, W_LOCAL_GET); e_u(w, tloc);
    e_i32c(w, TAG_INT);
    e(w, W_I32_EQ);
    e(w, W_IF); e_u(w, 0x7C);
    e(w, W_LOCAL_GET); e_u(w, iloc);
    e(w, W_F64_CONVERT_I64_S);
    e(w, W_ELSE);
    e(w, W_LOCAL_GET); e_u(w, tloc);
    e_i32c(w, TAG_FLOAT);
    e(w, W_I32_EQ);
    e(w, W_IF); e_u(w, 0x7C);
    e(w, W_LOCAL_GET); e_u(w, iloc);
    e(w, W_F64_REINTERPRET_I64);
    e(w, W_ELSE);
    e(w, W_LOCAL_GET); e_u(w, tloc);
    e_i32c(w, TAG_BOOL);
    e(w, W_I32_EQ);
    e(w, W_IF); e_u(w, 0x7C);
    e(w, W_LOCAL_GET); e_u(w, iloc);                 /* BOOL payload is 0/1 */
    e(w, W_F64_CONVERT_I64_S);
    e(w, W_ELSE);                                    /* STR/ARR: refuse loudly */
    e_i32c(w, ERR_ARRAY_OP);
    e(w, W_CALL); e_u(w, IMP_ERROR);
    e(w, W_UNREACHABLE);
    e(w, W_END);
    e(w, W_END);
    e(w, W_END);
    e(w, W_ELSE);
    e_f64c(w, 0.0);                                  /* NIL */
    e(w, W_END);
}

static void e_trap_on_string(Buf *w) {
    e(w, W_LOCAL_GET); e_u(w, LOC_TAGA);
    e_i32c(w, TAG_STR);
    e(w, W_I32_EQ);
    e(w, W_LOCAL_GET); e_u(w, LOC_TAGB);
    e_i32c(w, TAG_STR);
    e(w, W_I32_EQ);
    e(w, W_I32_OR);
    e(w, W_IF); e_u(w, 0x40);
    e(w, W_UNREACHABLE);
    e(w, W_END);
}

static void e_copy_val(Buf *w, int sk, int ss, int dk, int ds) {
    if (sk == dk && ss == ds) return;      /* self copy: nothing to move */
    if (is_owned_slot(dk, ds)) {
        e_ref_slot(w, sk, ss, HFN_RETAIN);  /* keep the source alive first */
        e_ref_slot(w, dk, ds, HFN_RELEASE);
    }
    /* wasm stores take [addr, value] (value on top): push dst first, then
       src, and let the load place the value above the dst address */
    e_addr(w, dk, ds);
    e_addr(w, sk, ss);
    e(w, W_I32_LOAD); e_u(w, 2); e_u(w, 0);
    e(w, W_I32_STORE); e_u(w, 2); e_u(w, 0);
    e_addr(w, dk, ds);
    e_i32c(w, 8); e(w, W_I32_ADD);
    e_addr(w, sk, ss);
    e_i32c(w, 8); e(w, W_I32_ADD);
    e(w, W_I64_LOAD); e_u(w, 3); e_u(w, 0);
    e(w, W_I64_STORE); e_u(w, 3); e_u(w, 0);
}

/* ---------- raw i32 staging in frame temporaries ------------------------
   Scratch stays in memory (not in a wasm local) so that a nested array
   literal or index expression can never clobber an outer one.             */
static void e_push_slot_i32(Buf *w, int slot) {
    e_addr(w, KIND_FRAME, slot);
    e_i32c(w, 8); e(w, W_I32_ADD);
    e(w, W_I64_LOAD); e_u(w, 3); e_u(w, 0);
    e(w, W_I32_WRAP_I64);
}
/* store the i32 currently on the stack into a frame temporary */
static void e_pop_slot_i32(Buf *w, int slot) {
    e(w, W_I64_EXTEND_I32_S);
    e_store_payload_i64_from_stack(w, KIND_FRAME, slot);
}

/* trap unless the value in the LOC_TAGA pair has the given tag */
static void e_expect_tag_a(Buf *w, int tag, int err) {
    e(w, W_LOCAL_GET); e_u(w, LOC_TAGA);
    e_i32c(w, tag);
    e(w, W_I32_EQ);
    e(w, W_IF); e_u(w, 0x40);
    e(w, W_ELSE);
    e_i32c(w, err);
    e(w, W_CALL); e_u(w, IMP_ERROR);
    e(w, W_UNREACHABLE);
    e(w, W_END);
}

/* ---------- name resolution ---------- */
static Named *global_lookup(Cg *cg, const char *name) {
    for (int i = 0; i < cg->global_count; i++)
        if (strcmp(cg->globals[i].name, name) == 0) return &cg->globals[i];
    return NULL;
}
static Named *local_lookup(FnEnv *env, const char *name) {
    for (int i = 0; i < env->local_count; i++)
        if (strcmp(env->locals[i].name, name) == 0) return &env->locals[i];
    return NULL;
}
static int is_gdecl(FnEnv *env, const char *name) {
    for (int i = 0; i < env->gdecl_count; i++)
        if (strcmp(env->gdecls[i], name) == 0) return 1;
    return 0;
}
static int new_global(Cg *cg, FnEnv *env, const char *name, int *slot) {
    if (cg->global_count >= 512) { fail(cg, env, "too many globals (max 512)"); return -1; }
    cg->globals[cg->global_count].name = strdup(name);
    cg->globals[cg->global_count].slot = cg->global_count;
    *slot = cg->global_count++;
    return 0;
}
static int resolve_var(Cg *cg, FnEnv *env, const char *name, int *kind, int *slot) {
    if (env->in_function) {
        Named *l = local_lookup(env, name);
        if (l && !is_gdecl(env, name)) { *kind = KIND_FRAME; *slot = l->slot; return 0; }
    }
    Named *g = global_lookup(cg, name);
    if (!g) {
        if (new_global(cg, env, name, slot) != 0) return -1;
        *kind = KIND_GLOBAL;
        return 0;
    }
    *kind = KIND_GLOBAL; *slot = g->slot;
    return 0;
}
static int resolve_read(Cg *cg, FnEnv *env, const char *name, int *kind, int *slot) {
    if (env->in_function) {
        Named *l = local_lookup(env, name);
        if (l && !is_gdecl(env, name)) { *kind = KIND_FRAME; *slot = l->slot; return 0; }
    }
    Named *g = global_lookup(cg, name);
    if (!g) {
        fail(cg, env, "variable '%s' used before assignment", name);
        return -1;
    }
    *kind = KIND_GLOBAL; *slot = g->slot;
    return 0;
}

/* ---------- codegen ---------- */
static void cg_expr(Cg *cg, FnEnv *env, Buf *w, Expr *x, int dst_kind, int dst_slot, int depth);
static void cg_stmt(Cg *cg, FnEnv *env, Buf *w, Stmt *s);
static void e_epilogue_release(Buf *w, FnEnv *env);

/* ---------- arrays (heap-backed, docs/WASM.md "Arrays") ------------------
   An array value is TAG_ARR with the block pointer as its i64 payload; the
   block itself is [len i32 @+0][12 bytes pad][element slots 16B each @+16].
   Element slots are ordinary boxed value slots, so an element may itself be
   an array.  Out-of-range reads yield nil, matching the interpreter;
   out-of-range writes are REFUSED with im_error(ERR_ARRAY_INDEX) because the
   interpreter silently grows the array and a silent wasm-side shrink/grow
   would be a silent divergence.  The block header keeps the element count so
   release() can recursively drop element references.                       */

/* element address base + constant index (i, compile time) */
static void e_addr_elem_k(Buf *w, int base_slot, int i) {
    e_push_slot_i32(w, base_slot);
    e_i32c(w, (long long)i * SLOT_BYTES);
    e(w, W_I32_ADD);
}
/* element address base + runtime index held in LOC_IDX */
static void e_addr_elem_dyn(Buf *w, int base_slot) {
    e_push_slot_i32(w, base_slot);
    e(w, W_LOCAL_GET); e_u(w, LOC_IDX);
    e_i32c(w, 4);
    e(w, W_I32_SHL);
    e(w, W_I32_ADD);
}

/* store LOC_TAGA/LOC_IA into the constant element index i of base slot */
static void e_store_elem_k(Buf *w, int base_slot, int i) {
    e_addr_elem_k(w, base_slot, i);
    e(w, W_LOCAL_GET); e_u(w, LOC_TAGA);
    e(w, W_I32_STORE); e_u(w, 2); e_u(w, 0);
    e_addr_elem_k(w, base_slot, i);
    e_i32c(w, 8); e(w, W_I32_ADD);
    e(w, W_LOCAL_GET); e_u(w, LOC_IA);
    e(w, W_I64_STORE); e_u(w, 3); e_u(w, 0);
}

/* new array literal; dst may be an owning slot or a temporary */
static void cg_array_literal(Cg *cg, FnEnv *env, Buf *w, Expr *x, int dst_kind, int dst_slot, int depth) {
    int n = x->list.count;
    int t_ptr = TEMP_BASE + depth + 1, t_el = TEMP_BASE + depth + 2;
    if (n > ARRAY_MAX_ELEMS) {
        fail(cg, env, "array literal too large (%d elements, heap allows %d)", n, (int)ARRAY_MAX_ELEMS);
        return;
    }
    /* allocate: header + n element slots; fresh blocks start with refs == 0.
       Payload layout: [element 0][element 1]... with the count in the header
       at payload-4. */
    e_i32c(w, HEAP_HEADER + (long long)n * SLOT_BYTES);
    e_call_helper(w, HFN_ALLOC);
    e_pop_slot_i32(w, t_ptr);
    /* element count in the block header (payload-4); it is also the length
       len() reports, so elements start at payload+0 and no slot is wasted */
    e_push_slot_i32(w, t_ptr);
    e_i32c(w, -4); e(w, W_I32_ADD);
    e_i32c(w, n);
    e(w, W_I32_STORE); e_u(w, 2); e_u(w, 0);
    /* evaluate and store the elements left to right */
    for (int i = 0; i < n; i++) {
        cg_expr(cg, env, w, x->list.items[i], KIND_FRAME, t_el, depth + 3);
        if (cg->err[0]) return;
        e_load_val(w, 0, KIND_FRAME, t_el);
        e_ret_loaded(w);                     /* the element slot owns a reference */
        e_store_elem_k(w, t_ptr, i);
    }
    /* publish into dst: release the old value, then take one reference */
    if (is_owned_slot(dst_kind, dst_slot)) e_ref_slot(w, dst_kind, dst_slot, HFN_RELEASE);
    e_addr(w, dst_kind, dst_slot);
    e_i32c(w, TAG_ARR);
    e(w, W_I32_STORE); e_u(w, 2); e_u(w, 0);
    e_addr(w, dst_kind, dst_slot);
    e_i32c(w, 8); e(w, W_I32_ADD);
    e_push_slot_i32(w, t_ptr);
    e(w, W_I64_EXTEND_I32_S);
    e(w, W_I64_STORE); e_u(w, 3); e_u(w, 0);
    if (is_owned_slot(dst_kind, dst_slot)) e_ref_slot(w, dst_kind, dst_slot, HFN_RETAIN);
}

/* resolve the ident an index expression is rooted at; 0 on success */
/* Evaluate the base of a[i] and leave the raw array pointer in the local i32
   temp t_ptr.  Any expression may be a base: the interpreter allows
   say g()[1], so make() [1] etc. are accepted.  Returns -1 after fail(). */
static int cg_index_base_ptr(Cg *cg, FnEnv *env, Buf *w, Expr *x, int t_ptr, int depth) {
    if (x->index.object->type == EXPR_IDENT) {
        char name[256];
        int kind, slot;
        snprintf(name, sizeof(name), "%.*s", (int)x->index.object->identName.length,
                 x->index.object->identName.start);
        if (resolve_read(cg, env, name, &kind, &slot) != 0) return -1;
        e_load_val(w, 0, kind, slot);
    } else {
        cg_expr(cg, env, w, x->index.object, KIND_FRAME, t_ptr, depth);
        if (cg->err[0]) return -1;
        e_load_val(w, 0, KIND_FRAME, t_ptr);
    }
    e_expect_tag_a(w, TAG_ARR, ERR_ARRAY_OP);
    e(w, W_LOCAL_GET); e_u(w, LOC_IA); e(w, W_I32_WRAP_I64);
    e_pop_slot_i32(w, t_ptr);
    return 0;
}

/* encode the int/float value in the B pair as an i32 index in LOC_IDX */
static void e_index_to_i32(Buf *w) {
    e(w, W_LOCAL_GET); e_u(w, LOC_TAGB);
    e_i32c(w, TAG_INT);
    e(w, W_I32_EQ);
    e(w, W_IF); e_u(w, 0x7F);
    e(w, W_LOCAL_GET); e_u(w, LOC_IB);
    e(w, W_I32_WRAP_I64);
    e(w, W_ELSE);
    e(w, W_LOCAL_GET); e_u(w, LOC_TAGB);
    e_i32c(w, TAG_FLOAT);
    e(w, W_I32_EQ);
    e(w, W_IF); e_u(w, 0x7F);
    e(w, W_LOCAL_GET); e_u(w, LOC_IB);
    e(w, W_F64_REINTERPRET_I64);
    e_trunc_sat_i32(w);
    e(w, W_ELSE);
    e_i32c(w, ERR_ARRAY_OP);
    e(w, W_CALL); e_u(w, IMP_ERROR);
    e(w, W_UNREACHABLE);
    e(w, W_END);
    e(w, W_END);
    e(w, W_LOCAL_SET); e_u(w, LOC_IDX);
}

/* push (idx < 0 || idx >= len) for the array whose pointer is in slot */
static void e_oob_test(Buf *w, int base_slot) {
    e(w, W_LOCAL_GET); e_u(w, LOC_IDX);
    e_i32c(w, 0);
    e(w, W_I32_LT_S);
    e(w, W_LOCAL_GET); e_u(w, LOC_IDX);
    e_push_slot_i32(w, base_slot);
    e_i32c(w, -4); e(w, W_I32_ADD);
    e(w, W_I32_LOAD); e_u(w, 2); e_u(w, 0);      /* element count lives in the header */
    e(w, W_I32_GE_S);
    e(w, W_I32_OR);
}

/* zero a destination slot (nil) */
static void e_store_nil(Buf *w, int kind, int slot) {
    e_addr(w, kind, slot);
    e_i32c(w, TAG_NIL);
    e(w, W_I32_STORE); e_u(w, 2); e_u(w, 0);
    e_addr(w, kind, slot);
    e_i32c(w, 8); e(w, W_I32_ADD);
    e_i64c(w, 0);
    e(w, W_I64_STORE); e_u(w, 3); e_u(w, 0);
}

/* a[i] as a value; a[i] must be readable (out of range yields nil) */
static void cg_index_read(Cg *cg, FnEnv *env, Buf *w, Expr *x, int dst_kind, int dst_slot, int depth) {
    int t_ptr = TEMP_BASE + depth + 1, t_idx = TEMP_BASE + depth + 2, t_el = TEMP_BASE + depth + 3;
    if (cg_index_base_ptr(cg, env, w, x, t_ptr, depth + 6) != 0) return;
    cg_expr(cg, env, w, x->index.index, KIND_FRAME, t_idx, depth + 3);
    if (cg->err[0]) return;
    e_load_val(w, 1, KIND_FRAME, t_idx);
    e_index_to_i32(w);
    int owned = is_owned_slot(dst_kind, dst_slot);
    e_oob_test(w, t_ptr);
    e(w, W_IF); e_u(w, 0x40);
    {
        if (owned) e_ref_slot(w, dst_kind, dst_slot, HFN_RELEASE);
        e_store_nil(w, dst_kind, dst_slot);
    }
    e(w, W_ELSE);
    {
        e_addr_elem_dyn(w, t_ptr);
        e_pop_slot_i32(w, t_el);
        e_push_slot_i32(w, t_el);
        e(w, W_I32_LOAD); e_u(w, 2); e_u(w, 0);
        e(w, W_LOCAL_SET); e_u(w, LOC_TAGA);
        e_push_slot_i32(w, t_el);
        e_i32c(w, 8); e(w, W_I32_ADD);
        e(w, W_I64_LOAD); e_u(w, 3); e_u(w, 0);
        e(w, W_LOCAL_SET); e_u(w, LOC_IA);
        if (owned) {
            e_ret_loaded(w);
            e_ref_slot(w, dst_kind, dst_slot, HFN_RELEASE);
        }
        e_addr(w, dst_kind, dst_slot);
        e(w, W_LOCAL_GET); e_u(w, LOC_TAGA);
        e(w, W_I32_STORE); e_u(w, 2); e_u(w, 0);
        e(w, W_LOCAL_GET); e_u(w, LOC_IA);
        e_store_payload_i64_from_stack(w, dst_kind, dst_slot);
    }
    e(w, W_END);
}

/* a[i] = value; out of range is refused (the interpreter grows instead) */
static void cg_index_write(Cg *cg, FnEnv *env, Buf *w, Expr *x, Expr *value, int depth) {
    int t_ptr = TEMP_BASE + depth + 1, t_idx = TEMP_BASE + depth + 2;
    int t_el = TEMP_BASE + depth + 3, t_val = TEMP_BASE + depth + 4;
    if (cg_index_base_ptr(cg, env, w, x, t_ptr, depth + 6) != 0) return;
    /* Pin the base block: evaluating the value may reassign the variable the
       base came from (a[0] = (a = [9])), which would free the block we are
       about to write into.  Released again below, after the store. */
    e_push_slot_i32(w, t_ptr);
    e_call_helper(w, HFN_RETAIN);
    cg_expr(cg, env, w, x->index.index, KIND_FRAME, t_idx, depth + 3);
    if (cg->err[0]) return;
    e_load_val(w, 1, KIND_FRAME, t_idx);
    e_index_to_i32(w);
    e_oob_test(w, t_ptr);
    e(w, W_IF); e_u(w, 0x40);
    e_i32c(w, ERR_ARRAY_INDEX);
    e(w, W_CALL); e_u(w, IMP_ERROR);
    e(w, W_UNREACHABLE);
    e(w, W_END);
    /* element address survives arbitrary nested evaluation: it is in memory */
    e_addr_elem_dyn(w, t_ptr);
    e_pop_slot_i32(w, t_el);
    cg_expr(cg, env, w, value, KIND_FRAME, t_val, depth + 5);
    if (cg->err[0]) return;
    e_load_val(w, 0, KIND_FRAME, t_val);
    e_ret_loaded(w);                         /* the element slot owns a reference */
    /* release whatever the element held before */
    e_push_slot_i32(w, t_el);
    e(w, W_I32_LOAD); e_u(w, 2); e_u(w, 0);
    e_i32c(w, TAG_ARR);
    e(w, W_I32_EQ);
    e(w, W_IF); e_u(w, 0x40);
    e_push_slot_i32(w, t_el);
    e_i32c(w, 8); e(w, W_I32_ADD);
    e(w, W_I64_LOAD); e_u(w, 3); e_u(w, 0);
    e(w, W_I32_WRAP_I64);
    e_call_helper(w, HFN_RELEASE);
    e(w, W_END);
    /* store */
    e_push_slot_i32(w, t_el);
    e(w, W_LOCAL_GET); e_u(w, LOC_TAGA);
    e(w, W_I32_STORE); e_u(w, 2); e_u(w, 0);
    e_push_slot_i32(w, t_el);
    e_i32c(w, 8); e(w, W_I32_ADD);
    e(w, W_LOCAL_GET); e_u(w, LOC_IA);
    e(w, W_I64_STORE); e_u(w, 3); e_u(w, 0);
    e_push_slot_i32(w, t_ptr);
    e_call_helper(w, HFN_RELEASE);
}

/* len(a) - the only collection builtin in the wasm subset */
static void cg_len_builtin(Cg *cg, FnEnv *env, Buf *w, Expr *x, int dst_kind, int dst_slot, int depth) {
    if (x->call.argCount != 1) { fail(cg, env, "len() takes exactly one argument"); return; }
    cg_expr(cg, env, w, x->call.args[0], KIND_FRAME, TEMP_BASE + depth, depth + 1);
    if (cg->err[0]) return;
    e_load_val(w, 0, KIND_FRAME, TEMP_BASE + depth);
    e_expect_tag_a(w, TAG_ARR, ERR_ARRAY_OP);
    e(w, W_LOCAL_GET); e_u(w, LOC_IA); e(w, W_I32_WRAP_I64);
    e_i32c(w, -4); e(w, W_I32_ADD);
    e(w, W_I32_LOAD); e_u(w, 2); e_u(w, 0);      /* length lives in the header; read before releasing dst */
    e(w, W_I64_EXTEND_I32_S);
    e(w, W_LOCAL_SET); e_u(w, LOC_IB);
    e_store_tag(w, dst_kind, dst_slot, TAG_INT);
    e(w, W_LOCAL_GET); e_u(w, LOC_IB);
    e_store_payload_i64_from_stack(w, dst_kind, dst_slot);
}

/* emit truthiness of expr as i32 on the stack (short-circuit and/or) */
static void cg_cond(Cg *cg, FnEnv *env, Buf *w, Expr *x, int depth) {
    if (cg->err[0]) return;
    if (x->type == EXPR_BINARY && x->binary.op == TOK_AND) {
        cg_cond(cg, env, w, x->binary.left, depth);
        e(w, W_IF); e_u(w, 0x7F);
        cg_cond(cg, env, w, x->binary.right, depth);
        e(w, W_ELSE);
        e_i32c(w, 0);
        e(w, W_END);
        return;
    }
    if (x->type == EXPR_BINARY && x->binary.op == TOK_OR) {
        cg_cond(cg, env, w, x->binary.left, depth);
        e(w, W_IF); e_u(w, 0x7F);
        e_i32c(w, 1);
        e(w, W_ELSE);
        cg_cond(cg, env, w, x->binary.right, depth);
        e(w, W_END);
        return;
    }
    if (x->type == EXPR_UNARY && x->unary.op == TOK_NOT) {
        cg_cond(cg, env, w, x->unary.operand, depth);
        e(w, W_I32_EQZ);
        return;
    }
    if (depth >= TEMP_MAX) { fail(cg, env, "expression too deep (max %d)", TEMP_MAX); return; }
    cg_expr(cg, env, w, x, KIND_FRAME, TEMP_BASE + depth, depth + 1);
    if (cg->err[0]) return;
    e_load_val(w, 0, KIND_FRAME, TEMP_BASE + depth);
    e(w, W_LOCAL_GET); e_u(w, LOC_TAGA);
    e(w, W_IF); e_u(w, 0x7F);                        /* tag != NIL */
    e(w, W_LOCAL_GET); e_u(w, LOC_TAGA);
    e_i32c(w, TAG_INT);
    e(w, W_I32_EQ);
    e(w, W_IF); e_u(w, 0x7F);
    e(w, W_LOCAL_GET); e_u(w, LOC_IA);
    e_i64c(w, 0);
    e(w, W_I64_NE);
    e(w, W_ELSE);
    e(w, W_LOCAL_GET); e_u(w, LOC_TAGA);             /* BOOL branch */
    e_i32c(w, TAG_BOOL);
    e(w, W_I32_EQ);
    e(w, W_IF); e_u(w, 0x7F);
    e(w, W_LOCAL_GET); e_u(w, LOC_IA);
    e_i64c(w, 0);
    e(w, W_I64_NE);
    e(w, W_ELSE);
    e(w, W_LOCAL_GET); e_u(w, LOC_TAGA);
    e_i32c(w, TAG_FLOAT);
    e(w, W_I32_EQ);
    e(w, W_IF); e_u(w, 0x7F);
    e(w, W_LOCAL_GET); e_u(w, LOC_IA);
    e(w, W_F64_REINTERPRET_I64);
    e_f64c(w, 0.0);
    e(w, W_F64_EQ);
    e(w, W_I32_EQZ);
    e(w, W_ELSE);
    e(w, W_LOCAL_GET); e_u(w, LOC_TAGA);
    e_i32c(w, TAG_NIL);
    e(w, W_I32_EQ);
    e(w, W_IF); e_u(w, 0x7F);
    e_i32c(w, 0);
    e(w, W_ELSE);
    e_i32c(w, 1);
    e(w, W_END);
    e(w, W_END);
    e(w, W_END);
    e(w, W_END);
    e(w, W_ELSE);
    e_i32c(w, 0);                                    /* NIL -> false */
    e(w, W_END);
}

/* push i32: 1 when LOC_TAG<which> is an integer-valued tag (INT or BOOL).
   A boolean carries 0/1 in its i64 payload (see e_push_as_double), so mixing one
   into arithmetic must stay on the integer path.  Testing only for TAG_INT dragged
   the whole expression onto the double path instead and lost precision past 2^53
   (measured: `true * 9007199254740993` gave ...992 here while the AOT backend,
   which keeps `long long` throughout, gave ...993).  See docs/AUDIT.md §1.14. */
static void e_push_is_intlike(Buf *w, int which) {
    int tloc = which ? LOC_TAGB : LOC_TAGA;
    e(w, W_LOCAL_GET); e_u(w, tloc); e_i32c(w, TAG_INT);  e(w, W_I32_EQ);
    e(w, W_LOCAL_GET); e_u(w, tloc); e_i32c(w, TAG_BOOL); e(w, W_I32_EQ);
    e(w, W_I32_OR);
}

/* push i32: 1 when LOC_TAG<which> is any numeric tag (INT, FLOAT or BOOL).
   `==`/`!=` across those three tags is numerically equivalent (D2), so the
   cross-tag branch needs all three, not just the two that used to be listed. */
static void e_push_is_numeric(Buf *w, int which) {
    int tloc = which ? LOC_TAGB : LOC_TAGA;
    e_push_is_intlike(w, which);
    e(w, W_LOCAL_GET); e_u(w, tloc); e_i32c(w, TAG_FLOAT); e(w, W_I32_EQ);
    e(w, W_I32_OR);
}

static void cg_arith(Cg *cg, FnEnv *env, Buf *w, Expr *x, int dst_kind, int dst_slot, int depth, InimerseTokenType op) {
    if (depth + 1 >= TEMP_MAX) { fail(cg, env, "expression too deep"); return; }
    cg_expr(cg, env, w, x->binary.left, KIND_FRAME, TEMP_BASE + depth, depth + 1);
    if (cg->err[0]) return;
    cg_expr(cg, env, w, x->binary.right, KIND_FRAME, TEMP_BASE + depth + 1, depth + 2);
    if (cg->err[0]) return;
    e_load_val(w, 0, KIND_FRAME, TEMP_BASE + depth);
    e_load_val(w, 1, KIND_FRAME, TEMP_BASE + depth + 1);
    e_trap_on_string(w);

    if (op == TOK_PLUS || op == TOK_MINUS || op == TOK_STAR) {
        e_push_is_intlike(w, 0);
        e_push_is_intlike(w, 1);
        e(w, W_I32_AND);
        e(w, W_IF); e_u(w, 0x40);                    /* intlike x intlike */
        e(w, W_LOCAL_GET); e_u(w, LOC_IA);
        e(w, W_LOCAL_GET); e_u(w, LOC_IB);
        if (op == TOK_PLUS) e(w, W_I64_ADD);
        else if (op == TOK_MINUS) e(w, W_I64_SUB);
        else e(w, W_I64_MUL);
        e(w, W_LOCAL_SET); e_u(w, LOC_IC);           /* r; both operands stay live */
        /* Overflow is an error, not a silent wrap (docs/AUDIT.md §1.14): the
           interpreter raises numeric_overflow, so this backend must refuse too.
             add:  ((a^r) & (b^r)) < 0
             sub:  ((a^b) & (a^r)) < 0
             mul:  r/b != a, with b == 0 (never overflows) and b == -1 (the one
                   divisor that traps i64.div_s) special-cased. */
        if (op == TOK_PLUS) {
            e(w, W_LOCAL_GET); e_u(w, LOC_IA); e(w, W_LOCAL_GET); e_u(w, LOC_IC); e(w, W_I64_XOR);
            e(w, W_LOCAL_GET); e_u(w, LOC_IB); e(w, W_LOCAL_GET); e_u(w, LOC_IC); e(w, W_I64_XOR);
            e(w, W_I64_AND);
            e_i64c(w, 0); e(w, W_I64_LT_S);
        } else if (op == TOK_MINUS) {
            e(w, W_LOCAL_GET); e_u(w, LOC_IA); e(w, W_LOCAL_GET); e_u(w, LOC_IB); e(w, W_I64_XOR);
            e(w, W_LOCAL_GET); e_u(w, LOC_IA); e(w, W_LOCAL_GET); e_u(w, LOC_IC); e(w, W_I64_XOR);
            e(w, W_I64_AND);
            e_i64c(w, 0); e(w, W_I64_LT_S);
        } else {
            e(w, W_LOCAL_GET); e_u(w, LOC_IB); e_i64c(w, 0); e(w, W_I64_EQ);
            e(w, W_IF); e_u(w, 0x7F);                /* result i32 */
            e_i32c(w, 0);
            e(w, W_ELSE);
            e(w, W_LOCAL_GET); e_u(w, LOC_IB); e_i64c(w, -1); e(w, W_I64_EQ);
            e(w, W_IF); e_u(w, 0x7F);
            e(w, W_LOCAL_GET); e_u(w, LOC_IA);
            e_i64c(w, -9223372036854775807LL - 1);
            e(w, W_I64_EQ);
            e(w, W_ELSE);
            e(w, W_LOCAL_GET); e_u(w, LOC_IC); e(w, W_LOCAL_GET); e_u(w, LOC_IB); e(w, W_I64_DIV_S);
            e(w, W_LOCAL_GET); e_u(w, LOC_IA); e(w, W_I64_NE);
            e(w, W_END);
            e(w, W_END);
        }
        e(w, W_IF); e_u(w, 0x40);
        e_i32c(w, 7);                                /* error 7: numeric_overflow */
        e(w, W_CALL); e_u(w, IMP_ERROR);
        e(w, W_UNREACHABLE);
        e(w, W_END);
        e_store_tag(w, dst_kind, dst_slot, TAG_INT);
        e(w, W_LOCAL_GET); e_u(w, LOC_IC);
        e_store_payload_i64_from_stack(w, dst_kind, dst_slot);
        e(w, W_ELSE);                                /* mixed/non-int: double path */
        e_push_as_double(w, 0);
        e_push_as_double(w, 1);
        if (op == TOK_PLUS) e(w, W_F64_ADD);
        else if (op == TOK_MINUS) e(w, W_F64_SUB);
        else e(w, W_F64_MUL);
        e_store_tag(w, dst_kind, dst_slot, TAG_FLOAT);
        e_store_payload_f64_from_stack(w, dst_kind, dst_slot);
        e(w, W_END);
        return;
    }
    if (op == TOK_FLOOR_DIV) {
        e_push_is_intlike(w, 0);
        e_push_is_intlike(w, 1);
        e(w, W_I32_AND);
        e(w, W_IF); e_u(w, 0x40);                    /* intlike // intlike */
        e(w, W_LOCAL_GET); e_u(w, LOC_IB);
        e_i64c(w, 0);
        e(w, W_I64_EQ);
        e(w, W_IF); e_u(w, 0x40);
        e_i32c(w, 1);                                /* division_by_zero */
        e(w, W_CALL); e_u(w, IMP_ERROR);
        e(w, W_UNREACHABLE);
        e(w, W_END);
        /* INT64_MIN // -1 overflows int64; interpreter promotes to float. */
        e(w, W_LOCAL_GET); e_u(w, LOC_IB); e_i64c(w, -1); e(w, W_I64_EQ);
        e(w, W_LOCAL_GET); e_u(w, LOC_IA);
        e_i64c(w, -9223372036854775807LL - 1);
        e(w, W_I64_EQ);
        e(w, W_I32_AND);
        e(w, W_IF); e_u(w, 0x40);
        e(w, W_LOCAL_GET); e_u(w, LOC_IA); e(w, W_F64_CONVERT_I64_S);
        e(w, W_LOCAL_GET); e_u(w, LOC_IB); e(w, W_F64_CONVERT_I64_S);
        e(w, W_F64_DIV);
        e_store_tag(w, dst_kind, dst_slot, TAG_FLOAT);
        e_store_payload_f64_from_stack(w, dst_kind, dst_slot);
        e(w, W_ELSE);
        e(w, W_LOCAL_GET); e_u(w, LOC_IA);
        e(w, W_LOCAL_GET); e_u(w, LOC_IB);
        e(w, W_I64_DIV_S);
        e(w, W_LOCAL_SET); e_u(w, LOC_IC);
        /* If remainder != 0 and signs differ, truncation rounded toward 0;
           Python floor division needs one less. */
        e(w, W_LOCAL_GET); e_u(w, LOC_IA);
        e(w, W_LOCAL_GET); e_u(w, LOC_IB);
        e(w, W_I64_REM_S);
        e_i64c(w, 0);
        e(w, W_I64_NE);
        e(w, W_LOCAL_GET); e_u(w, LOC_IA);
        e(w, W_LOCAL_GET); e_u(w, LOC_IB);
        e(w, W_I64_XOR);
        e_i64c(w, 0);
        e(w, W_I64_LT_S);
        e(w, W_I32_AND);
        e(w, W_IF); e_u(w, 0x40);
        e(w, W_LOCAL_GET); e_u(w, LOC_IC);
        e_i64c(w, 1);
        e(w, W_I64_SUB);
        e(w, W_LOCAL_SET); e_u(w, LOC_IC);
        e(w, W_END);
        e_store_tag(w, dst_kind, dst_slot, TAG_INT);
        e(w, W_LOCAL_GET); e_u(w, LOC_IC);
        e_store_payload_i64_from_stack(w, dst_kind, dst_slot);
        e(w, W_END);
        e(w, W_ELSE);                                /* float/mixed */
        e_push_as_double(w, 0);
        e_push_as_double(w, 1);
        e_push_as_double(w, 1);
        e_f64c(w, 0.0);
        e(w, W_F64_EQ);
        e(w, W_IF); e_u(w, 0x40);
        e_i32c(w, 1);
        e(w, W_CALL); e_u(w, IMP_ERROR);
        e(w, W_UNREACHABLE);
        e(w, W_END);
        e(w, W_F64_DIV);
        e(w, W_F64_FLOOR);
        e_store_tag(w, dst_kind, dst_slot, TAG_FLOAT);
        e_store_payload_f64_from_stack(w, dst_kind, dst_slot);
        e(w, W_END);
        return;
    }
    if (op == TOK_SLASH) {
        e_push_is_intlike(w, 0);
        e_push_is_intlike(w, 1);
        e(w, W_I32_AND);
        e(w, W_IF); e_u(w, 0x40);                    /* intlike / intlike */
        e(w, W_LOCAL_GET); e_u(w, LOC_IB);
        e_i64c(w, 0);
        e(w, W_I64_EQ);
        e(w, W_IF); e_u(w, 0x40);
        e_i32c(w, 1);                                /* error 1: division_by_zero */
        e(w, W_CALL); e_u(w, IMP_ERROR);
        e(w, W_UNREACHABLE);
        e(w, W_END);
        /* An exact integer division stays an integer, matching nv_div in
           src/compilation/aot_native.c ("4/2 prints 2, 7/2 prints 3.5, 6/4 prints
           1.5").  The double path alone lost precision above 2^53 and made the
           quotient a float, which then missed every integer guard -- so `x / 0`
           past int32 quietly became inf.  b == -1 is excluded because
           INT64_MIN / -1 overflows; it falls through to the float path.
           See docs/AUDIT.md §1.14. */
        e(w, W_LOCAL_GET); e_u(w, LOC_IB); e_i64c(w, -1); e(w, W_I64_NE);
        e(w, W_LOCAL_GET); e_u(w, LOC_IA); e(w, W_LOCAL_GET); e_u(w, LOC_IB);
        e(w, W_I64_REM_S);
        e_i64c(w, 0); e(w, W_I64_EQ);
        e(w, W_I32_AND);
        e(w, W_IF); e_u(w, 0x40);                    /* exact */
        e(w, W_LOCAL_GET); e_u(w, LOC_IA); e(w, W_LOCAL_GET); e_u(w, LOC_IB);
        e(w, W_I64_DIV_S);
        e(w, W_LOCAL_SET); e_u(w, LOC_IC);
        e_store_tag(w, dst_kind, dst_slot, TAG_INT);
        e(w, W_LOCAL_GET); e_u(w, LOC_IC);
        e_store_payload_i64_from_stack(w, dst_kind, dst_slot);
        e(w, W_ELSE);
        e(w, W_LOCAL_GET); e_u(w, LOC_IA); e(w, W_F64_CONVERT_I64_S);
        e(w, W_LOCAL_GET); e_u(w, LOC_IB); e(w, W_F64_CONVERT_I64_S);
        e(w, W_F64_DIV);
        e_store_tag(w, dst_kind, dst_slot, TAG_FLOAT);
        e_store_payload_f64_from_stack(w, dst_kind, dst_slot);
        e(w, W_END);
        e(w, W_ELSE);                                /* a float operand */
        e_push_as_double(w, 0);
        e_push_as_double(w, 1);
        e(w, W_F64_DIV);
        e_store_tag(w, dst_kind, dst_slot, TAG_FLOAT);
        e_store_payload_f64_from_stack(w, dst_kind, dst_slot);
        e(w, W_END);
        return;
    }
    if (op == TOK_PERCENT) {
        e_push_is_intlike(w, 0);
        e_push_is_intlike(w, 1);
        e(w, W_I32_AND);
        e(w, W_IF); e_u(w, 0x40);                    /* intlike % intlike */
        e(w, W_LOCAL_GET); e_u(w, LOC_IB);
        e_i64c(w, 0);
        e(w, W_I64_EQ);
        e(w, W_IF); e_u(w, 0x40);
        e_i32c(w, 1);
        e(w, W_CALL); e_u(w, IMP_ERROR);
        e(w, W_UNREACHABLE);
        e(w, W_END);
        e_store_tag(w, dst_kind, dst_slot, TAG_INT);
        e(w, W_LOCAL_GET); e_u(w, LOC_IA);
        e(w, W_LOCAL_GET); e_u(w, LOC_IB);
        e(w, W_I64_REM_S);
        e_store_payload_i64_from_stack(w, dst_kind, dst_slot);
        e(w, W_ELSE);                                /* general: (long long)da % (long long)db */
        e_push_as_double(w, 0);
        e_trunc_sat_i64(w);
        e(w, W_LOCAL_SET); e_u(w, LOC_IA);           /* LOC_IA: i64 dividend */
        e_push_as_double(w, 1);
        e_trunc_sat_i64(w);
        e(w, W_LOCAL_SET); e_u(w, LOC_IB);           /* LOC_IB: i64 divisor */
        e(w, W_LOCAL_GET); e_u(w, LOC_IB);
        e_i64c(w, 0);
        e(w, W_I64_EQ);
        e(w, W_IF); e_u(w, 0x40);
        e_i32c(w, 1);
        e(w, W_CALL); e_u(w, IMP_ERROR);
        e(w, W_UNREACHABLE);
        e(w, W_END);
        e_store_tag(w, dst_kind, dst_slot, TAG_INT);
        e(w, W_LOCAL_GET); e_u(w, LOC_IA);
        e(w, W_LOCAL_GET); e_u(w, LOC_IB);
        e(w, W_I64_REM_S);
        e_store_payload_i64_from_stack(w, dst_kind, dst_slot);
        e(w, W_END);
        return;
    }
    fail(cg, env, "operator not supported");
}

/* compare the already-loaded values (LOC_TAGA/IA vs LOC_TAGB/IB) and store
   the BOOL result; val_eq / val_cmp semantics */
static void cg_compare_loaded(Cg *cg, FnEnv *env, Buf *w, int dst_kind, int dst_slot, InimerseTokenType op) {
    if (op == TOK_EQEQ || op == TOK_NEQ) {
        e(w, W_LOCAL_GET); e_u(w, LOC_TAGA);
        e(w, W_LOCAL_GET); e_u(w, LOC_TAGB);
        e(w, W_I32_EQ);
        e(w, W_IF); e_u(w, 0x7F);                    /* same tag */
        e(w, W_LOCAL_GET); e_u(w, LOC_TAGA);
        e_i32c(w, TAG_FLOAT);
        e(w, W_I32_EQ);
        e(w, W_IF); e_u(w, 0x7F);
        e(w, W_LOCAL_GET); e_u(w, LOC_IA);
        e(w, W_F64_REINTERPRET_I64);
        e(w, W_LOCAL_GET); e_u(w, LOC_IB);
        e(w, W_F64_REINTERPRET_I64);
        e(w, W_F64_EQ);
        e(w, W_ELSE);
        e(w, W_LOCAL_GET); e_u(w, LOC_TAGA);
        e_i32c(w, TAG_NIL);
        e(w, W_I32_EQ);
        e(w, W_IF); e_u(w, 0x7F);
        e_i32c(w, 1);                                /* nil == nil */
        e(w, W_ELSE);
        e(w, W_LOCAL_GET); e_u(w, LOC_TAGA);
        e_i32c(w, TAG_STR);
        e(w, W_I32_EQ);
        e(w, W_IF); e_u(w, 0x40);
        e(w, W_UNREACHABLE);                         /* string equality unsupported */
        e(w, W_END);
        e(w, W_LOCAL_GET); e_u(w, LOC_IA);           /* int/bool payload compare */
        e(w, W_LOCAL_GET); e_u(w, LOC_IB);
        e(w, W_I64_EQ);
        e(w, W_END);
        e(w, W_END);
        e(w, W_ELSE);                                /* different tags: numeric cross-compare */
        e_push_is_numeric(w, 0);
        e_push_is_numeric(w, 1);
        e(w, W_I32_AND);
        e(w, W_IF); e_u(w, 0x7F);
        e_push_as_double(w, 0);
        e_push_as_double(w, 1);
        e(w, W_F64_EQ);
        e(w, W_ELSE);
        e_i32c(w, 0);
        e(w, W_END);                                 /* cross-compare if */
        e(w, W_END);                                 /* outer same-tag if */
        if (op == TOK_NEQ) e(w, W_I32_EQZ);
        e_store_bool_from_stack(w, dst_kind, dst_slot);
        return;
    }
    /* Two integer-valued operands compare exactly in i64.  The double path below
       rounds both to the nearest representable double first, so `<`/`>` were lossy
       above 2^53 -- exactly where the interpreter (int64) and the AOT backend
       (`long long`) compared exactly.  See docs/AUDIT.md §1.14. */
    e_push_is_intlike(w, 0);
    e_push_is_intlike(w, 1);
    e(w, W_I32_AND);
    e(w, W_IF); e_u(w, 0x7F);
    e(w, W_LOCAL_GET); e_u(w, LOC_IA);
    e(w, W_LOCAL_GET); e_u(w, LOC_IB);
    if (op == TOK_LT) e(w, W_I64_LT_S);
    else if (op == TOK_GT) e(w, W_I64_GT_S);
    else if (op == TOK_LE) e(w, W_I64_LE_S);
    else e(w, W_I64_GE_S);
    e(w, W_ELSE);
    e_push_as_double(w, 0);
    e_push_as_double(w, 1);
    if (op == TOK_LT) e(w, W_F64_LT);
    else if (op == TOK_GT) e(w, W_F64_GT);
    else if (op == TOK_LE) e(w, W_F64_LE);
    else e(w, W_F64_GE);
    e(w, W_END);
    e_store_bool_from_stack(w, dst_kind, dst_slot);
}

/* core comparison of two operand expressions */
static void cg_compare_core(Cg *cg, FnEnv *env, Buf *w, Expr *lhs, Expr *rhs, int dst_kind, int dst_slot, int depth, InimerseTokenType op) {
    if (depth + 1 >= TEMP_MAX) { fail(cg, env, "expression too deep"); return; }
    cg_expr(cg, env, w, lhs, KIND_FRAME, TEMP_BASE + depth, depth + 1);
    if (cg->err[0]) return;
    cg_expr(cg, env, w, rhs, KIND_FRAME, TEMP_BASE + depth + 1, depth + 2);
    if (cg->err[0]) return;
    e_load_val(w, 0, KIND_FRAME, TEMP_BASE + depth);
    e_load_val(w, 1, KIND_FRAME, TEMP_BASE + depth + 1);
    e_trap_on_string(w);
    cg_compare_loaded(cg, env, w, dst_kind, dst_slot, op);
}

/* chained comparison a op1 b op2 c — the parser emits EXPR_CHAIN_COMPARE
   (chain.count = OPERAND count, ops has count-1 entries) even for single
   comparisons.  Matches the interpreter: AND of steps, short-circuit (later
   operands are not evaluated once a step is false). */
static void cg_chain_compare(Cg *cg, FnEnv *env, Buf *w, Expr *x, int dst_kind, int dst_slot, int depth) {
    int nops = x->chain.count - 1;
    if (nops < 1) { fail(cg, env, "empty comparison chain"); return; }
    if (depth + 2 >= TEMP_MAX) { fail(cg, env, "expression too deep"); return; }
    cg_expr(cg, env, w, x->chain.operands[0], KIND_FRAME, TEMP_BASE + depth, depth + 1);
    if (cg->err[0]) return;
    e_i32c(w, 1);
    e(w, W_LOCAL_SET); e_u(w, LOC_RES);
    for (int k = 0; k < nops; k++) {
        /* short-circuit: skip the rest once a step was false */
        e(w, W_LOCAL_GET); e_u(w, LOC_RES);
        e(w, W_IF); e_u(w, 0x40);
        cg_expr(cg, env, w, x->chain.operands[k + 1], KIND_FRAME, TEMP_BASE + depth + 1, depth + 2);
        if (cg->err[0]) return;
        e_load_val(w, 0, KIND_FRAME, TEMP_BASE + depth);
        e_load_val(w, 1, KIND_FRAME, TEMP_BASE + depth + 1);
        e_trap_on_string(w);
        cg_compare_loaded(cg, env, w, KIND_FRAME, TEMP_BASE + depth + 2, x->chain.ops[k]);
        /* RES = RES && payload(step bool) */
        e_addr(w, KIND_FRAME, TEMP_BASE + depth + 2);
        e_i32c(w, 8); e(w, W_I32_ADD);
        e(w, W_I64_LOAD); e_u(w, 3); e_u(w, 0);
        e(w, W_I32_WRAP_I64);
        e(w, W_LOCAL_GET); e_u(w, LOC_RES);
        e(w, W_I32_AND);
        e(w, W_LOCAL_SET); e_u(w, LOC_RES);
        /* carry: running left = this right */
        e_copy_val(w, KIND_FRAME, TEMP_BASE + depth + 1, KIND_FRAME, TEMP_BASE + depth);
        e(w, W_END);
    }
    e(w, W_LOCAL_GET); e_u(w, LOC_RES);
    e_store_bool_from_stack(w, dst_kind, dst_slot);
}

static int find_func(Cg *cg, const char *name) {
    for (int i = 0; i < cg->func_count; i++)
        if (strcmp(cg->funcs[i].name, name) == 0) return i;
    return -1;
}

static void cg_call(Cg *cg, FnEnv *env, Buf *w, Expr *x, int dst_kind, int dst_slot, int depth) {
    char name[256];
    snprintf(name, sizeof(name), "%.*s", (int)x->call.callee->identName.length, x->call.callee->identName.start);
    int fi = find_func(cg, name);
    if (fi < 0) {
        if (strcmp(name, "len") == 0) {              /* the one collection builtin */
            cg_len_builtin(cg, env, w, x, dst_kind, dst_slot, depth);
            return;
        }
        fail(cg, env, "function '%s' not found (builtins are not in the wasm MVP subset)", name);
        return;
    }
    int params = cg->funcs[fi].params;
    if (x->call.argCount > params) {
        fail(cg, env, "too many arguments for '%s' (max %d)", name, params);
        return;
    }
    /* callee frame: $fbase = $sp; $sp += FRAME_BYTES */
    e(w, W_GLOBAL_GET); e_u(w, GIDX_SP);
    e(w, W_LOCAL_SET); e_u(w, LOC_FBASE);
    e(w, W_GLOBAL_GET); e_u(w, GIDX_SP);
    e_i32c(w, FRAME_BYTES);
    e(w, W_I32_ADD);
    e(w, W_GLOBAL_SET); e_u(w, GIDX_SP);
    e(w, W_GLOBAL_GET); e_u(w, GIDX_SP);
    e_i32c(w, GLOBALS_BASE);
    e(w, W_I32_GT_S);
    e(w, W_IF); e_u(w, 0x40);
    e_i32c(w, 3);                                    /* error 3: stack overflow */
    e(w, W_CALL); e_u(w, IMP_ERROR);
    e(w, W_UNREACHABLE);
    e(w, W_END);
    /* nil-fill param slots, then evaluate args into them */
    for (int i = 0; i < params; i++) {
        e_addr(w, KIND_CALLEE, 1 + i);
        e_i32c(w, TAG_NIL);
        e(w, W_I32_STORE); e_u(w, 2); e_u(w, 0);
        e_addr(w, KIND_CALLEE, 1 + i);
        e_i32c(w, 8); e(w, W_I32_ADD);
        e_i64c(w, 0);
        e(w, W_I64_STORE); e_u(w, 3); e_u(w, 0);
    }
    for (int i = 0; i < x->call.argCount; i++) {
        cg_expr(cg, env, w, x->call.args[i], KIND_CALLEE, 1 + i, depth + 1);
        if (cg->err[0]) return;
    }
    e(w, W_LOCAL_GET); e_u(w, LOC_FBASE);
    e(w, W_CALL); e_u(w, (unsigned long)(FUNC_MAIN + 1 + fi));
    /* copy return value (callee slot 0) to dst, then free the frame */
    e_copy_val(w, KIND_CALLEE, 0, dst_kind, dst_slot);
    /* the caller owns the argument references and the returned one.  A
       borrowed temporary cannot be released (its lifetime is not tracked),
       so in that case the reference stays with the temporary - bounded and
       documented in docs/WASM.md. */
    if (is_owned_slot(dst_kind, dst_slot)) e_ref_slot(w, KIND_CALLEE, 0, HFN_RELEASE);
    for (int i = 0; i < params; i++) e_ref_slot(w, KIND_CALLEE, 1 + i, HFN_RELEASE);
    e(w, W_GLOBAL_GET); e_u(w, GIDX_SP);
    e_i32c(w, FRAME_BYTES);
    e(w, W_I32_SUB);
    e(w, W_GLOBAL_SET); e_u(w, GIDX_SP);
}

static void cg_expr(Cg *cg, FnEnv *env, Buf *w, Expr *x, int dst_kind, int dst_slot, int depth) {
    if (cg->err[0]) return;
    if (depth >= TEMP_MAX) { fail(cg, env, "expression too deep (max %d)", TEMP_MAX); return; }
    switch (x->type) {
        case EXPR_NUMBER: {
            /* A numeric literal is a 64-bit integer and it stays one.  Demoting
               out-of-int32 literals to f64 lost precision above 2^53 and made
               the integer division-by-zero guard unreachable
               (docs/AUDIT.md §1.14). */
            e_store_int_const(w, dst_kind, dst_slot, x->intVal);
            return;
        }
        case EXPR_FLOAT:
            e_store_float_const(w, dst_kind, dst_slot, x->floatVal);
            return;
        case EXPR_BOOL:
            e_store_bool_const(w, dst_kind, dst_slot, x->boolVal ? 1 : 0);
            return;
        case EXPR_IDENT: {
            char name[256];
            snprintf(name, sizeof(name), "%.*s", (int)x->identName.length, x->identName.start);
            int kind, slot;
            if (resolve_read(cg, env, name, &kind, &slot) != 0) return;
            e_copy_val(w, kind, slot, dst_kind, dst_slot);
            return;
        }
        case EXPR_UNARY: {
            if (x->unary.op == TOK_MINUS) {
                cg_expr(cg, env, w, x->unary.operand, KIND_FRAME, TEMP_BASE + depth, depth + 1);
                if (cg->err[0]) return;
                e_load_val(w, 0, KIND_FRAME, TEMP_BASE + depth);
                e_trap_on_string(w);
                e_push_is_intlike(w, 0);     /* a bool carries 0/1 in its i64
                                                payload, so it negates on the
                                                integer path (src/vm/vm.c L_NEG) */
                e(w, W_IF); e_u(w, 0x40);
                e(w, W_LOCAL_GET); e_u(w, LOC_IA);
                e_i64c(w, -9223372036854775807LL - 1);
                e(w, W_I64_EQ);
                e(w, W_IF); e_u(w, 0x40);            /* -(-2^63): the only int64
                                                        negation that overflows */
                e_i32c(w, 7);                        /* error 7: numeric_overflow */
                e(w, W_CALL); e_u(w, IMP_ERROR);
                e(w, W_UNREACHABLE);
                e(w, W_ELSE);
                e_store_tag(w, dst_kind, dst_slot, TAG_INT);
                e(w, W_LOCAL_GET); e_u(w, LOC_IA);
                e_i64c(w, -1);
                e(w, W_I64_MUL);
                e_store_payload_i64_from_stack(w, dst_kind, dst_slot);
                e(w, W_END);
                e(w, W_ELSE);
                e_push_as_double(w, 0);
                e(w, W_F64_NEG);
                e_store_tag(w, dst_kind, dst_slot, TAG_FLOAT);
                e_store_payload_f64_from_stack(w, dst_kind, dst_slot);
                e(w, W_END);
                return;
            }
            if (x->unary.op == TOK_NOT) {
                /* cg_cond already emits the truth-value of the whole `not`:
                   it walks the operand and then applies i32.eqz (see the
                   EXPR_UNARY/TOK_NOT branch in cg_cond).  Applying eqz again
                   here negated the result a second time, so `not 0` printed
                   false on wasm while the interpreter and the native backend
                   both printed true -- every `not` was inverted. */
                cg_cond(cg, env, w, x, depth);
                if (cg->err[0]) return;
                e_store_bool_from_stack(w, dst_kind, dst_slot);
                return;
            }
            fail(cg, env, "unary operator not supported");
            return;
        }
        case EXPR_BINARY: {
            InimerseTokenType op = x->binary.op;
            if (op == TOK_PLUS || op == TOK_MINUS || op == TOK_STAR || op == TOK_SLASH || op == TOK_FLOOR_DIV || op == TOK_PERCENT) {
                cg_arith(cg, env, w, x, dst_kind, dst_slot, depth, op);
                return;
            }
            if (op == TOK_EQEQ || op == TOK_NEQ || op == TOK_LT || op == TOK_GT || op == TOK_LE || op == TOK_GE) {
                cg_compare_core(cg, env, w, x->binary.left, x->binary.right, dst_kind, dst_slot, depth, op);
                return;
            }
            if (op == TOK_AND || op == TOK_OR) {
                /* BOOLEAN semantics (docs/AUDIT.md §1.0, §1.6, §5 O0): the
                   result is a truth-value, which is exactly what cg_cond
                   already emits -- short-circuit included.  This used to be a
                   hard refusal, which made `x = a and b` a compile error here
                   while the interpreter returned an operand and AOT returned a
                   boolean: three answers for one operator. */
                cg_cond(cg, env, w, x, depth);
                if (cg->err[0]) return;
                e_store_bool_from_stack(w, dst_kind, dst_slot);
                return;
            }
            fail(cg, env, "operator not supported by wasm MVP subset");
            return;
        }
        case EXPR_CHAIN_COMPARE: {
            cg_chain_compare(cg, env, w, x, dst_kind, dst_slot, depth);
            return;
        }
        case EXPR_LIST: {
            cg_array_literal(cg, env, w, x, dst_kind, dst_slot, depth);
            return;
        }
        case EXPR_INDEX: {
            cg_index_read(cg, env, w, x, dst_kind, dst_slot, depth);
            return;
        }
        case EXPR_CALL: {
            if (x->call.callee->type != EXPR_IDENT) {
                fail(cg, env, "only direct function calls are supported");
                return;
            }
            cg_call(cg, env, w, x, dst_kind, dst_slot, depth);
            return;
        }
        default:
            fail(cg, env, "expression type %d not supported by wasm MVP subset (strings/collections need the interpreter)", (int)x->type);
    }
}

/* print one value: dispatch on tag to the print imports.
   Tag 0 (nil) is handled first - the pre-array code skipped it and printed
   nothing at all, which silently disagreed with the interpreter. */
static void cg_print_slot(Cg *cg, FnEnv *env, Buf *w, int kind, int slot) {
    e_load_val(w, 0, kind, slot);
    e(w, W_LOCAL_GET); e_u(w, LOC_TAGA);
    e(w, W_I32_EQZ);
    e(w, W_IF); e_u(w, 0x40);
    e(w, W_CALL); e_u(w, IMP_PRINT_NIL);
    e(w, W_ELSE);
    e(w, W_LOCAL_GET); e_u(w, LOC_TAGA);
    e_i32c(w, TAG_INT);
    e(w, W_I32_EQ);
    e(w, W_IF); e_u(w, 0x40);
    e(w, W_LOCAL_GET); e_u(w, LOC_IA);
    e(w, W_CALL); e_u(w, IMP_PRINT_INT);
    e(w, W_ELSE);
    e(w, W_LOCAL_GET); e_u(w, LOC_TAGA);
    e_i32c(w, TAG_FLOAT);
    e(w, W_I32_EQ);
    e(w, W_IF); e_u(w, 0x40);
    e(w, W_LOCAL_GET); e_u(w, LOC_IA);
    e(w, W_F64_REINTERPRET_I64);
    e(w, W_CALL); e_u(w, IMP_PRINT_FLOAT);
    e(w, W_ELSE);
    e(w, W_LOCAL_GET); e_u(w, LOC_TAGA);
    e_i32c(w, TAG_BOOL);
    e(w, W_I32_EQ);
    e(w, W_IF); e_u(w, 0x40);
    e(w, W_LOCAL_GET); e_u(w, LOC_IA);
    e(w, W_I32_WRAP_I64);
    e(w, W_CALL); e_u(w, IMP_PRINT_BOOL);
    e(w, W_ELSE);
    e(w, W_LOCAL_GET); e_u(w, LOC_TAGA);
    e_i32c(w, TAG_STR);
    e(w, W_I32_EQ);
    e(w, W_IF); e_u(w, 0x40);
    e(w, W_UNREACHABLE);                             /* strings are refused earlier */
    e(w, W_ELSE);
    /* the interpreter prints [1, 2, 3]; the wasm subset refuses instead of
       printing something different (docs/WASM.md "divergences") */
    e_i32c(w, ERR_ARRAY_OP);
    e(w, W_CALL); e_u(w, IMP_ERROR);
    e(w, W_UNREACHABLE);
    e(w, W_END);
    e(w, W_END);
    e(w, W_END);
    e(w, W_END);
    e(w, W_END);
}

static void cg_body(Cg *cg, FnEnv *env, Buf *w, Stmt **body, int count) {
    for (int i = 0; i < count; i++) {
        int before = w->blocks;
        int err_before = cg->err[0];
        cg_stmt(cg, env, w, body[i]);
        if (cg->err[0] && !err_before) return;
        if (w->blocks != before && !cg->err[0]) {
            snprintf(cg->err, sizeof(cg->err),
                     "wasm backend: statement at line %d left %d unclosed block(s) (internal)",
                     body[i]->line, w->blocks - before);
            return;
        }
    }
}

static void cg_stmt(Cg *cg, FnEnv *env, Buf *w, Stmt *s) {
    if (cg->err[0]) return;
    if (s->line > 0) env->line = s->line;
    switch (s->type) {
        case STMT_SAY: {
            if (s->sayStmt.message->type == EXPR_STRING) {
                fail(cg, env, "strings are not supported by the wasm MVP subset");
                return;
            }
            int b0 = w->blocks;
            cg_expr(cg, env, w, s->sayStmt.message, KIND_FRAME, TEMP_BASE, 1);
            if (cg->err[0]) return;
            if (w->blocks != b0) {
                fail(cg, env, "internal: expression left %d unclosed blocks", w->blocks - b0);
                return;
            }
            cg_print_slot(cg, env, w, KIND_FRAME, TEMP_BASE);
            if (w->blocks != b0) {
                fail(cg, env, "internal: print left %d unclosed blocks", w->blocks - b0);
                return;
            }
            return;
        }
        case STMT_ASSIGN: {
            if (s->assignStmt.target->type == EXPR_INDEX) {
                if (!s->assignStmt.value) {
                    fail(cg, env, "assignment without a value is not supported by the wasm MVP subset");
                    return;
                }
                cg_index_write(cg, env, w, s->assignStmt.target, s->assignStmt.value, 1);
                return;
            }
            if (s->assignStmt.target->type != EXPR_IDENT) {
                fail(cg, env, "only simple variable assignment is supported (a = value)");
                return;
            }
            char name[256];
            snprintf(name, sizeof(name), "%.*s", (int)s->assignStmt.target->identName.length, s->assignStmt.target->identName.start);
            int kind, slot;
            if (resolve_var(cg, env, name, &kind, &slot) != 0) return;
            if (!s->assignStmt.value) {
                fail(cg, env, "assignment without a value is not supported by the wasm MVP subset");
                return;
            }
            cg_expr(cg, env, w, s->assignStmt.value, kind, slot, 1);
            return;
        }
        case STMT_IF: {
            cg_cond(cg, env, w, s->ifStmt.condition, 1);
            if (cg->err[0]) return;
            e(w, W_IF); e_u(w, 0x40);
            cg_body(cg, env, w, s->ifStmt.thenBody, s->ifStmt.thenCount);
            if (cg->err[0]) return;
            if (s->ifStmt.elseCount > 0) {
                e(w, W_ELSE);
                cg_body(cg, env, w, s->ifStmt.elseBody, s->ifStmt.elseCount);
                if (cg->err[0]) return;
            }
            e(w, W_END);
            return;
        }
        case STMT_WHILE: {
            e(w, W_BLOCK); e_u(w, 0x40);             /* depth 1 = exit */
            e(w, W_LOOP); e_u(w, 0x40);              /* depth 0 = top */
            cg_cond(cg, env, w, s->whileStmt.condition, 1);
            if (cg->err[0]) return;
            e(w, W_I32_EQZ);
            e(w, W_BR_IF); e_u(w, 1);
            cg_body(cg, env, w, s->whileStmt.body, s->whileStmt.bodyCount);
            if (cg->err[0]) return;
            e(w, W_BR); e_u(w, 0);
            e(w, W_END);
            e(w, W_END);
            return;
        }
        case STMT_REPEAT: {
            /* interpreter: counter starts 0, count expr re-evaluated every
               iteration, exits when counter >= count (OP_LT double compare) */
            e_i32c(w, 0);
            e(w, W_LOCAL_SET); e_u(w, LOC_CNT);
            e(w, W_BLOCK); e_u(w, 0x40);
            e(w, W_LOOP); e_u(w, 0x40);
            /* cond: (double)cnt < as_double(count) */
            e(w, W_LOCAL_GET); e_u(w, LOC_CNT);
            e(w, W_F64_CONVERT_I32_S);
            cg_expr(cg, env, w, s->repeatStmt.count, KIND_FRAME, TEMP_BASE, 1);
            if (cg->err[0]) return;
            e_load_val(w, 0, KIND_FRAME, TEMP_BASE);
            e_trap_on_string(w);
            e_push_as_double(w, 0);
            e(w, W_F64_LT);
            e(w, W_I32_EQZ);
            e(w, W_BR_IF); e_u(w, 1);
            cg_body(cg, env, w, s->repeatStmt.body, s->repeatStmt.bodyCount);
            if (cg->err[0]) return;
            e(w, W_LOCAL_GET); e_u(w, LOC_CNT);
            e_i32c(w, 1);
            e(w, W_I32_ADD);
            e(w, W_LOCAL_SET); e_u(w, LOC_CNT);
            e(w, W_BR); e_u(w, 0);
            e(w, W_END);
            e(w, W_END);
            return;
        }
        case STMT_FUNC:
            return;                                  /* compiled separately */
        case STMT_GLOBAL: {
            if (!env->in_function) return;           /* top-level: no-op */
            for (int i = 0; i < s->globalStmt.nameCount; i++) {
                if (env->gdecl_count >= LOCAL_MAX) { fail(cg, env, "too many global declarations"); return; }
                char name[256];
                snprintf(name, sizeof(name), "%.*s", (int)s->globalStmt.names[i].length, s->globalStmt.names[i].start);
                env->gdecls[env->gdecl_count++] = strdup(name);
            }
            return;
        }
        case STMT_RETURN: {
            if (s->returnStmt.value) {
                cg_expr(cg, env, w, s->returnStmt.value, KIND_FRAME, 0, 1);
                if (cg->err[0]) return;
            } else {
                e_store_tag(w, KIND_FRAME, 0, TAG_NIL);
                e_i64c(w, 0);
                e_store_payload_i64_from_stack(w, KIND_FRAME, 0);
            }
            e_epilogue_release(w, env);
            e(w, W_RETURN);
            return;
        }
        case STMT_EXPR: {
            if (s->exprStmt.expr->type != EXPR_CALL) {
                fail(cg, env, "only call expressions may stand alone");
                return;
            }
            cg_expr(cg, env, w, s->exprStmt.expr, KIND_FRAME, TEMP_BASE, 1);
            return;
        }
        default:
            fail(cg, env, "statement type not supported by wasm MVP subset");
    }
}

/* release the owning named locals this function is responsible for:
   slot 0 (the return value) and the parameters belong to the caller */
static void e_epilogue_release(Buf *w, FnEnv *env) {
    for (int i = env->nparams; i < env->local_count; i++)
        e_ref_slot(w, KIND_FRAME, env->locals[i].slot, HFN_RELEASE);
}

/* ---------- module assembly ---------- */
static void emit_func_body(Cg *cg, Buf *code, Stmt **body, int count, int nparams, char **params) {
    Buf fb = {0};
    FnEnv env;
    memset(&env, 0, sizeof(env));
    env.in_function = 1;
    env.nparams = nparams;
    for (int i = 0; i < nparams; i++) {
        env.locals[env.local_count].name = strdup(params[i]);
        env.locals[env.local_count].slot = 1 + i;
        env.local_count++;
    }
    cg_body(cg, &env, &fb, body, count);
    e_epilogue_release(&fb, &env);           /* deterministic reclamation */
    /* implicit end */
    bput(&fb, W_END);
    /* locals declaration: (5 x i32)(3 x i64)(2 x i32) */
    Buf out = {0};
    bleb_u(&out, 3);
    bleb_u(&out, LOC_IA - 1); bleb_u(&out, 0x7F);    /* locals 1..5: i32 */
    bleb_u(&out, 3); bleb_u(&out, 0x7E);             /* LOC_IA/LOC_IB/LOC_IC: i64 */
    bleb_u(&out, LOC_IDX - LOC_ARR + 1); bleb_u(&out, 0x7F);  /* LOC_ARR/LOC_IDX */
    /* entry prologue: nil-fill the return slot and every declared local; a
       local assigned only inside a branch must not read stale frame memory */
    e_store_nil(&out, KIND_FRAME, 0);
    for (int i = nparams + 1; i <= env.local_count; i++) e_store_nil(&out, KIND_FRAME, i);
    /* append size-prefixed body to code section */
    bleb_u(code, (unsigned long)(out.n + fb.n));
    for (size_t i = 0; i < out.n; i++) bput(code, out.b[i]);
    for (size_t i = 0; i < fb.n; i++) bput(code, fb.b[i]);
    free(out.b);
    free(fb.b);
}

/* ---------- heap helper + benchmark bodies ------------------------------
   These are hand-emitted wasm functions appended after the probes, so every
   index that existed before stays valid.  They are ordinary wasm: no host
   support is needed beyond the existing im_error import.                  */

static void emit_body(Buf *code, Buf *fb) {
    bleb_u(code, (unsigned long)fb->n);
    for (size_t i = 0; i < fb->n; i++) bput(code, fb->b[i]);
}

/* im_heap_alloc(total_bytes i32) -> payload i32
   first-fit over the LIFO free list, else bump $hbump; exhaustion is
   im_error(ERR_HEAP_EXHAUSTED) + unreachable, never a silent continue. */
static void emit_heap_alloc_body(Buf *code) {
    Buf w = {0};
    bleb_u(&w, 1); bleb_u(&w, 4); bleb_u(&w, 0x7F);  /* 1 need 2 prev 3 cur 4 res */
    /* need = (arg + 15) & ~15 */
    e(&w, W_LOCAL_GET); e_u(&w, 0);
    e_i32c(&w, 15); e(&w, W_I32_ADD);
    e_i32c(&w, -16); e(&w, W_I32_AND);
    e(&w, W_LOCAL_SET); e_u(&w, 1);
    /* if (need < HEAP_HEADER) need = HEAP_HEADER */
    e(&w, W_LOCAL_GET); e_u(&w, 1); e_i32c(&w, HEAP_HEADER); e(&w, W_I32_LT_U);
    e(&w, W_IF); e_u(&w, 0x40);
    e_i32c(&w, HEAP_HEADER); e(&w, W_LOCAL_SET); e_u(&w, 1);
    e(&w, W_END);
    /* prev = -1; cur = $hfree */
    e_i32c(&w, -1); e(&w, W_LOCAL_SET); e_u(&w, 2);
    e(&w, W_GLOBAL_GET); e_u(&w, GIDX_HFREE); e(&w, W_LOCAL_SET); e_u(&w, 3);
    e(&w, W_BLOCK); e_u(&w, 0x40);
    e(&w, W_LOOP); e_u(&w, 0x40);
    e(&w, W_LOCAL_GET); e_u(&w, 3); e(&w, W_I32_EQZ); e(&w, W_BR_IF); e_u(&w, 1);
    e(&w, W_LOCAL_GET); e_u(&w, 3); e(&w, W_I32_LOAD); e_u(&w, 2); e_u(&w, 0);
    e(&w, W_LOCAL_GET); e_u(&w, 1);
    e(&w, W_I32_GE_U);
    e(&w, W_IF); e_u(&w, 0x40);
    e(&w, W_LOCAL_GET); e_u(&w, 2); e_i32c(&w, -1); e(&w, W_I32_EQ);
    e(&w, W_IF); e_u(&w, 0x40);
    e(&w, W_LOCAL_GET); e_u(&w, 3); e(&w, W_I32_LOAD); e_u(&w, 2); e_u(&w, 8);
    e(&w, W_GLOBAL_SET); e_u(&w, GIDX_HFREE);
    e(&w, W_ELSE);
    e(&w, W_LOCAL_GET); e_u(&w, 2);
    e(&w, W_LOCAL_GET); e_u(&w, 3); e(&w, W_I32_LOAD); e_u(&w, 2); e_u(&w, 8);
    e(&w, W_I32_STORE); e_u(&w, 2); e_u(&w, 8);
    e(&w, W_END);
    e(&w, W_LOCAL_GET); e_u(&w, 3); e(&w, W_LOCAL_SET); e_u(&w, 4);
    e(&w, W_BR); e_u(&w, 2);
    e(&w, W_END);
    e(&w, W_LOCAL_GET); e_u(&w, 3); e(&w, W_LOCAL_SET); e_u(&w, 2);
    e(&w, W_LOCAL_GET); e_u(&w, 3); e(&w, W_I32_LOAD); e_u(&w, 2); e_u(&w, 8);
    e(&w, W_LOCAL_SET); e_u(&w, 3);
    e(&w, W_BR); e_u(&w, 0);
    e(&w, W_END);
    e(&w, W_END);
    /* if (res == 0) bump */
    e(&w, W_LOCAL_GET); e_u(&w, 4); e(&w, W_I32_EQZ);
    e(&w, W_IF); e_u(&w, 0x40);
    e(&w, W_GLOBAL_GET); e_u(&w, GIDX_HBUMP); e(&w, W_LOCAL_SET); e_u(&w, 3);
    /* if (cur + need > HEAP_END) trap */
    e(&w, W_LOCAL_GET); e_u(&w, 3); e(&w, W_LOCAL_GET); e_u(&w, 1); e(&w, W_I32_ADD);
    e_i32c(&w, HEAP_END);
    e(&w, W_I32_GT_U);
    e(&w, W_IF); e_u(&w, 0x40);
    e_i32c(&w, ERR_HEAP_EXHAUSTED); e(&w, W_CALL); e_u(&w, IMP_ERROR);
    e(&w, W_UNREACHABLE);
    e(&w, W_END);
    e(&w, W_LOCAL_GET); e_u(&w, 3); e(&w, W_LOCAL_GET); e_u(&w, 1); e(&w, W_I32_ADD);
    e(&w, W_GLOBAL_SET); e_u(&w, GIDX_HBUMP);
    e(&w, W_LOCAL_GET); e_u(&w, 3); e(&w, W_LOCAL_SET); e_u(&w, 4);
    e(&w, W_LOCAL_GET); e_u(&w, 3); e(&w, W_LOCAL_GET); e_u(&w, 1);
    e(&w, W_I32_STORE); e_u(&w, 2); e_u(&w, 0);      /* block size */
    e(&w, W_END);
    /* header: refs = 0, elements = 0 (both paths); the receiving owning slot
       takes one reference when the value is published */
    e(&w, W_LOCAL_GET); e_u(&w, 4); e_i32c(&w, 0);
    e(&w, W_I32_STORE); e_u(&w, 2); e_u(&w, 4);
    e(&w, W_LOCAL_GET); e_u(&w, 4); e_i32c(&w, 0);
    e(&w, W_I32_STORE); e_u(&w, 2); e_u(&w, 12);
    e(&w, W_LOCAL_GET); e_u(&w, 4); e_i32c(&w, HEAP_HEADER); e(&w, W_I32_ADD);
    e(&w, W_END);                                     /* end of function body */
    emit_body(code, &w);
    free(w.b);
}

/* im_heap_free(payload i32): trim $hbump when the block is on top,
   otherwise push it on the free list */
static void emit_heap_free_body(Buf *code) {
    Buf w = {0};
    bleb_u(&w, 1); bleb_u(&w, 1); bleb_u(&w, 0x7F);  /* 1 t */
    e(&w, W_LOCAL_GET); e_u(&w, 0); e_i32c(&w, HEAP_HEADER); e(&w, W_I32_SUB);
    e(&w, W_LOCAL_SET); e_u(&w, 1);
    e(&w, W_LOCAL_GET); e_u(&w, 1);
    e(&w, W_LOCAL_GET); e_u(&w, 1); e(&w, W_I32_LOAD); e_u(&w, 2); e_u(&w, 0);
    e(&w, W_I32_ADD);
    e(&w, W_GLOBAL_GET); e_u(&w, GIDX_HBUMP);
    e(&w, W_I32_EQ);
    e(&w, W_IF); e_u(&w, 0x40);
    e(&w, W_LOCAL_GET); e_u(&w, 1); e(&w, W_GLOBAL_SET); e_u(&w, GIDX_HBUMP);
    e(&w, W_ELSE);
    e(&w, W_LOCAL_GET); e_u(&w, 1);
    e(&w, W_GLOBAL_GET); e_u(&w, GIDX_HFREE);
    e(&w, W_I32_STORE); e_u(&w, 2); e_u(&w, 8);
    e(&w, W_LOCAL_GET); e_u(&w, 1); e(&w, W_GLOBAL_SET); e_u(&w, GIDX_HFREE);
    e(&w, W_END);
    e(&w, W_END);                                     /* end of function body */
    emit_body(code, &w);
    free(w.b);
}

/* im_retain(payload i32) */
static void emit_heap_retain_body(Buf *code) {
    Buf w = {0};
    bleb_u(&w, 0);
    e(&w, W_LOCAL_GET); e_u(&w, 0); e_i32c(&w, HEAP_HEADER); e(&w, W_I32_SUB);
    e_i32c(&w, 4); e(&w, W_I32_ADD);
    e(&w, W_LOCAL_GET); e_u(&w, 0); e_i32c(&w, HEAP_HEADER); e(&w, W_I32_SUB);
    e(&w, W_I32_LOAD); e_u(&w, 2); e_u(&w, 4);
    e_i32c(&w, 1); e(&w, W_I32_ADD);
    e(&w, W_I32_STORE); e_u(&w, 2); e_u(&w, 0);
    e(&w, W_END);
    emit_body(code, &w);
    free(w.b);
}

/* im_release(payload i32): drop a reference; at zero, recursively release
   array elements and hand the block back to the allocator */
static void emit_heap_release_body(Buf *code) {
    Buf w = {0};
    bleb_u(&w, 1); bleb_u(&w, 3); bleb_u(&w, 0x7F);  /* 1 t 2 i 3 tag */
    e(&w, W_LOCAL_GET); e_u(&w, 0); e_i32c(&w, HEAP_HEADER); e(&w, W_I32_SUB);
    e(&w, W_LOCAL_SET); e_u(&w, 1);
    e(&w, W_LOCAL_GET); e_u(&w, 1); e_i32c(&w, 4); e(&w, W_I32_ADD);
    e(&w, W_LOCAL_GET); e_u(&w, 1); e(&w, W_I32_LOAD); e_u(&w, 2); e_u(&w, 4);
    e_i32c(&w, 1); e(&w, W_I32_SUB);
    e(&w, W_I32_STORE); e_u(&w, 2); e_u(&w, 0);
    e(&w, W_LOCAL_GET); e_u(&w, 1); e(&w, W_I32_LOAD); e_u(&w, 2); e_u(&w, 4);
    e(&w, W_I32_EQZ);
    e(&w, W_IF); e_u(&w, 0x40);
    e_i32c(&w, 0);
    e(&w, W_LOCAL_SET); e_u(&w, 2);
    e(&w, W_BLOCK); e_u(&w, 0x40);
    e(&w, W_LOOP); e_u(&w, 0x40);
    e(&w, W_LOCAL_GET); e_u(&w, 2);
    e(&w, W_LOCAL_GET); e_u(&w, 1); e(&w, W_I32_LOAD); e_u(&w, 2); e_u(&w, 12);
    e(&w, W_I32_GE_U);
    e(&w, W_BR_IF); e_u(&w, 1);
    e(&w, W_LOCAL_GET); e_u(&w, 1); e_i32c(&w, HEAP_HEADER); e(&w, W_I32_ADD);
    e(&w, W_LOCAL_GET); e_u(&w, 2); e_i32c(&w, SLOT_BYTES); e(&w, W_I32_MUL);
    e(&w, W_I32_ADD);
    e(&w, W_I32_LOAD); e_u(&w, 2); e_u(&w, 0);
    e(&w, W_LOCAL_SET); e_u(&w, 3);
    e(&w, W_LOCAL_GET); e_u(&w, 3); e_i32c(&w, TAG_ARR); e(&w, W_I32_EQ);
    e(&w, W_IF); e_u(&w, 0x40);
    e(&w, W_LOCAL_GET); e_u(&w, 1); e_i32c(&w, HEAP_HEADER); e(&w, W_I32_ADD);
    e(&w, W_LOCAL_GET); e_u(&w, 2); e_i32c(&w, SLOT_BYTES); e(&w, W_I32_MUL);
    e(&w, W_I32_ADD);
    e(&w, W_I64_LOAD); e_u(&w, 3); e_u(&w, 8);
    e(&w, W_I32_WRAP_I64);
    e(&w, W_CALL); e_u(&w, FUNC_HELPER(HFN_RELEASE));
    e(&w, W_END);
    e(&w, W_LOCAL_GET); e_u(&w, 2); e_i32c(&w, 1); e(&w, W_I32_ADD);
    e(&w, W_LOCAL_SET); e_u(&w, 2);
    e(&w, W_BR); e_u(&w, 0);
    e(&w, W_END);
    e(&w, W_END);
    e(&w, W_LOCAL_GET); e_u(&w, 1); e_i32c(&w, HEAP_HEADER); e(&w, W_I32_ADD);
    e(&w, W_CALL); e_u(&w, FUNC_HELPER(HFN_FREE));
    e(&w, W_END);
    e(&w, W_END);                                     /* end of function body */
    emit_body(code, &w);
    free(w.b);
}

/* v128 literal with two f64 lanes */
static void e_v128c(Buf *w, double a, double b) {
    e(w, W_SIMD); e_u(w, 0x0C);
    bf64(w, a);
    bf64(w, b);
}

/* benchmark pair: sum 1.0 n times, scalar and two-lane (v128).
   Every partial sum is an exact integer <= 2^53, so both forms are
   bit-identical to n - that is what lets the test assert equality. */
static void emit_bench_scalar_body(Buf *code) {
    Buf w = {0};
    bleb_u(&w, 2); bleb_u(&w, 1); bleb_u(&w, 0x7F);  /* 1 i */
    bleb_u(&w, 1); bleb_u(&w, 0x7C);                 /* 2 acc */
    e_f64c(&w, 0.0); e(&w, W_LOCAL_SET); e_u(&w, 2);
    e_i32c(&w, 0); e(&w, W_LOCAL_SET); e_u(&w, 1);
    e(&w, W_BLOCK); e_u(&w, 0x40);
    e(&w, W_LOOP); e_u(&w, 0x40);
    e(&w, W_LOCAL_GET); e_u(&w, 1); e(&w, W_LOCAL_GET); e_u(&w, 0);
    e(&w, W_I32_GE_S);
    e(&w, W_BR_IF); e_u(&w, 1);
    e(&w, W_LOCAL_GET); e_u(&w, 2); e_f64c(&w, 1.0); e(&w, W_F64_ADD);
    e(&w, W_LOCAL_SET); e_u(&w, 2);
    e(&w, W_LOCAL_GET); e_u(&w, 1); e_i32c(&w, 1); e(&w, W_I32_ADD);
    e(&w, W_LOCAL_SET); e_u(&w, 1);
    e(&w, W_BR); e_u(&w, 0);
    e(&w, W_END);
    e(&w, W_END);
    e(&w, W_LOCAL_GET); e_u(&w, 2);
    e(&w, W_END);
    emit_body(code, &w);
    free(w.b);
}

static void emit_bench_simd_body(Buf *code) {
    Buf w = {0};
    bleb_u(&w, 3); bleb_u(&w, 1); bleb_u(&w, 0x7F);  /* 1 i */
    bleb_u(&w, 1); bleb_u(&w, 0x7C);                 /* 2 acc (f64 sum) */
    bleb_u(&w, 1); bleb_u(&w, 0x7B);                 /* 3 v (v128) */
    e_f64c(&w, 0.0);
    e(&w, W_SIMD); e_u(&w, S_F64X2_SPLAT);
    e(&w, W_LOCAL_SET); e_u(&w, 3);
    e_i32c(&w, 0); e(&w, W_LOCAL_SET); e_u(&w, 1);
    e(&w, W_BLOCK); e_u(&w, 0x40);
    e(&w, W_LOOP); e_u(&w, 0x40);
    e(&w, W_LOCAL_GET); e_u(&w, 1); e_i32c(&w, 2); e(&w, W_I32_ADD);
    e(&w, W_LOCAL_GET); e_u(&w, 0);
    e(&w, W_I32_GT_S);                              /* exit when i+2 > n */
    e(&w, W_BR_IF); e_u(&w, 1);
    e(&w, W_LOCAL_GET); e_u(&w, 3);
    e_v128c(&w, 1.0, 1.0);
    e(&w, W_SIMD); e_u(&w, S_F64X2_ADD);
    e(&w, W_LOCAL_SET); e_u(&w, 3);
    e(&w, W_LOCAL_GET); e_u(&w, 1); e_i32c(&w, 2); e(&w, W_I32_ADD);
    e(&w, W_LOCAL_SET); e_u(&w, 1);
    e(&w, W_BR); e_u(&w, 0);
    e(&w, W_END);
    e(&w, W_END);
    /* horizontal add of the two lanes, then the possible odd leftover */
    e(&w, W_LOCAL_GET); e_u(&w, 3);
    e(&w, W_SIMD); e_u(&w, S_F64X2_EXTRACT_LANE); e_u(&w, 0);
    e(&w, W_LOCAL_GET); e_u(&w, 3);
    e(&w, W_SIMD); e_u(&w, S_F64X2_EXTRACT_LANE); e_u(&w, 1);
    e(&w, W_F64_ADD);
    e(&w, W_LOCAL_SET); e_u(&w, 2);
    e(&w, W_LOCAL_GET); e_u(&w, 1); e(&w, W_LOCAL_GET); e_u(&w, 0); e(&w, W_I32_LT_S);
    e(&w, W_IF); e_u(&w, 0x40);
    e(&w, W_LOCAL_GET); e_u(&w, 2); e_f64c(&w, 1.0); e(&w, W_F64_ADD);
    e(&w, W_LOCAL_SET); e_u(&w, 2);
    e(&w, W_END);
    e(&w, W_LOCAL_GET); e_u(&w, 2);
    e(&w, W_END);
    emit_body(code, &w);
    free(w.b);
}

int wasm_compile_program(Program *prog, const char *output_path) {
    Cg cg;
    memset(&cg, 0, sizeof(cg));
    g_err[0] = 0;
    cg.line = 1;

    /* pass 1: collect functions */
    for (int i = 0; i < prog->count; i++) {
        Stmt *s = prog->stmts[i];
        if (s->type != STMT_FUNC) continue;
        if (cg.func_count >= 256) { snprintf(g_err, sizeof(g_err), "wasm MVP subset: too many functions (max 256)"); return -1; }
        char name[256];
        snprintf(name, sizeof(name), "%.*s", (int)s->funcDef.name.length, s->funcDef.name.start);
        if (find_func(&cg, name) >= 0) {
            snprintf(g_err, sizeof(g_err), "wasm MVP subset: duplicate function '%s'", name);
            return -1;
        }
        cg.funcs[cg.func_count].name = strdup(name);
        cg.funcs[cg.func_count].params = s->funcDef.paramCount;
        cg.func_count++;
    }
    g_func_count = cg.func_count;

    Buf mod = {0};
    /* magic + version */
    bput(&mod, 0x00); bput(&mod, 'a'); bput(&mod, 's'); bput(&mod, 'm');
    bput(&mod, 1); bput(&mod, 0); bput(&mod, 0); bput(&mod, 0);

    /* type section: 0:(i64)->() 1:(f64)->() 2:(i32)->() 3:()->() 4:()->i32
       5:(i32)->i32 (heap helpers) 6:(i32)->f64 (benchmarks) */
    {
        Buf t = {0};
        bleb_u(&t, 7);
        bput(&t, 0x60); bleb_u(&t, 1); bleb_u(&t, 0x7E); bleb_u(&t, 0);
        bput(&t, 0x60); bleb_u(&t, 1); bleb_u(&t, 0x7C); bleb_u(&t, 0);
        bput(&t, 0x60); bleb_u(&t, 1); bleb_u(&t, 0x7F); bleb_u(&t, 0);
        bput(&t, 0x60); bleb_u(&t, 0); bleb_u(&t, 0);
        bput(&t, 0x60); bleb_u(&t, 0); bleb_u(&t, 1); bleb_u(&t, 0x7F);
        bput(&t, 0x60); bleb_u(&t, 1); bleb_u(&t, 0x7F); bleb_u(&t, 1); bleb_u(&t, 0x7F);
        bput(&t, 0x60); bleb_u(&t, 1); bleb_u(&t, 0x7F); bleb_u(&t, 1); bleb_u(&t, 0x7C);
        bput(&mod, 1); bleb_u(&mod, (unsigned long)t.n);
        for (size_t i = 0; i < t.n; i++) bput(&mod, t.b[i]);
        free(t.b);
    }
    /* import section */
    {
        Buf t = {0};
        bleb_u(&t, 5);
        bword(&t, "env"); bword(&t, "im_print_int");   bput(&t, 0x00); bleb_u(&t, 0);
        bword(&t, "env"); bword(&t, "im_print_float"); bput(&t, 0x00); bleb_u(&t, 1);
        bword(&t, "env"); bword(&t, "im_print_bool");  bput(&t, 0x00); bleb_u(&t, 2);
        bword(&t, "env"); bword(&t, "im_print_nil");   bput(&t, 0x00); bleb_u(&t, 3);
        bword(&t, "env"); bword(&t, "im_error");       bput(&t, 0x00); bleb_u(&t, 2);
        bput(&mod, 2); bleb_u(&mod, (unsigned long)t.n);
        for (size_t i = 0; i < t.n; i++) bput(&mod, t.b[i]);
        free(t.b);
    }
    /* function section: main + user funcs (type 2: (i32)->()) + 3 probes
       (type 4: ()->(i32)) + 4 heap helpers + 2 benchmarks (type 6)
       body order must match exactly */
    {
        Buf t = {0};
        bleb_u(&t, 4 + cg.func_count + HFN_COUNT + 2);
        bleb_u(&t, 2);
        for (int i = 0; i < cg.func_count; i++) bleb_u(&t, 2);
        bleb_u(&t, 4); bleb_u(&t, 4); bleb_u(&t, 4);
        bleb_u(&t, 5);                     /* im_heap_alloc  */
        bleb_u(&t, 2); bleb_u(&t, 2); bleb_u(&t, 2);  /* free/retain/release */
        bleb_u(&t, 6); bleb_u(&t, 6);      /* bench_sum_scalar / _simd */
        bput(&mod, 3); bleb_u(&mod, (unsigned long)t.n);
        for (size_t i = 0; i < t.n; i++) bput(&mod, t.b[i]);
        free(t.b);
    }
    /* memory section */
    {
        Buf t = {0};
        bleb_u(&t, 1);
        bput(&t, 0x00); bleb_u(&t, MEM_PAGES);
        bput(&mod, 5); bleb_u(&mod, (unsigned long)t.n);
        for (size_t i = 0; i < t.n; i++) bput(&mod, t.b[i]);
        free(t.b);
    }
    /* global section: $sp, $hbump, $hfree */
    {
        Buf t = {0};
        bleb_u(&t, 3);
        bput(&t, 0x7F); bput(&t, 0x01);              /* i32 mutable */
        bput(&t, W_I32_CONST); bleb_s(&t, FRAME_BYTES);
        bput(&t, W_END);
        bput(&t, 0x7F); bput(&t, 0x01);
        bput(&t, W_I32_CONST); bleb_s(&t, HEAP_BASE);
        bput(&t, W_END);
        bput(&t, 0x7F); bput(&t, 0x01);
        bput(&t, W_I32_CONST); bleb_s(&t, 0);
        bput(&t, W_END);
        bput(&mod, 6); bleb_u(&mod, (unsigned long)t.n);
        for (size_t i = 0; i < t.n; i++) bput(&mod, t.b[i]);
        free(t.b);
    }
    /* export section */
    {
        Buf t = {0};
        bleb_u(&t, 7);
        bword(&t, "memory");                bput(&t, 0x02); bleb_u(&t, 0);
        bword(&t, "inimerse_run");          bput(&t, 0x00); bleb_u(&t, FUNC_MAIN);
        bword(&t, "inimerse_probe");        bput(&t, 0x00); bleb_u(&t, FUNC_MAIN + 1 + cg.func_count);
        bword(&t, "inimerse_abi_version");  bput(&t, 0x00); bleb_u(&t, FUNC_MAIN + 2 + cg.func_count);
        bword(&t, "inimerse_capabilities"); bput(&t, 0x00); bleb_u(&t, FUNC_MAIN + 3 + cg.func_count);
        bword(&t, "bench_sum_scalar");      bput(&t, 0x00); bleb_u(&t, FUNC_BENCH_SCALAR);
        bword(&t, "bench_sum_simd");        bput(&t, 0x00); bleb_u(&t, FUNC_BENCH_SIMD);
        bput(&mod, 7); bleb_u(&mod, (unsigned long)t.n);
        for (size_t i = 0; i < t.n; i++) bput(&mod, t.b[i]);
        free(t.b);
    }
    /* code section: main, user funcs, 3 probe funcs, 4 heap helpers,
       2 benchmark funcs */
    {
        Buf t = {0};
        bleb_u(&t, 4 + cg.func_count + HFN_COUNT + 2);

        /* main body */
        {
            Buf fb = {0};
            bleb_u(&fb, 3);
            bleb_u(&fb, LOC_IA - 1); bleb_u(&fb, 0x7F);
            bleb_u(&fb, 3); bleb_u(&fb, 0x7E);
            bleb_u(&fb, LOC_IDX - LOC_ARR + 1); bleb_u(&fb, 0x7F);
            FnEnv env;
            memset(&env, 0, sizeof(env));
            env.in_function = 0;
            cg_body(&cg, &env, &fb, prog->stmts, prog->count);
            int had_err = cg.err[0] != 0;
            if (!had_err && fb.blocks != 0) {
                snprintf(g_err, sizeof(g_err), "wasm backend: unbalanced control flow in main (%d unclosed blocks) — please report", fb.blocks);
                free(fb.b); free(t.b); free(mod.b);
                return -1;
            }
            bput(&fb, W_END);
            bleb_u(&t, (unsigned long)fb.n);
            for (size_t i = 0; i < fb.n; i++) bput(&t, fb.b[i]);
            free(fb.b);
            if (had_err) {
                snprintf(g_err, sizeof(g_err), "%s", cg.err);
                free(t.b);
                free(mod.b);
                return -1;
            }
        }
        /* user funcs */
        for (int i = 0; i < cg.func_count && !cg.err[0]; i++) {
            Stmt *fn = NULL;
            for (int j = 0; j < prog->count; j++) {
                Stmt *s = prog->stmts[j];
                if (s->type != STMT_FUNC) continue;
                char name[256];
                snprintf(name, sizeof(name), "%.*s", (int)s->funcDef.name.length, s->funcDef.name.start);
                if (strcmp(name, cg.funcs[i].name) == 0) { fn = s; break; }
            }
            if (!fn) break;
            char *params[64];
            int np = fn->funcDef.paramCount > 64 ? 64 : fn->funcDef.paramCount;
            for (int k = 0; k < np; k++) {
                params[k] = malloc(128);
                snprintf(params[k], 128, "%.*s", (int)fn->funcDef.params[k].length, fn->funcDef.params[k].start);
            }
            emit_func_body(&cg, &t, fn->funcDef.body, fn->funcDef.bodyCount, np, params);
            for (int k = 0; k < np; k++) free(params[k]);
            if (cg.err[0]) { free(t.b); snprintf(g_err, sizeof(g_err), "%s", cg.err); free(mod.b); return -1; }
        }
        /* probe funcs */
        struct { const char *name; long long val; } probes[3] = {
            {"probe", 0x0500}, {"abi", 1}, {"caps", 0}
        };
        for (int i = 0; i < 3; i++) {
            (void)probes[i].name;
            Buf fb = {0};
            bleb_u(&fb, 0);                          /* no locals */
            bput(&fb, W_I32_CONST); bleb_s(&fb, probes[i].val);
            bput(&fb, W_END);
            bleb_u(&t, (unsigned long)fb.n);
            for (size_t j = 0; j < fb.n; j++) bput(&t, fb.b[j]);
            free(fb.b);
        }
        if (cg.err[0]) { free(t.b); free(mod.b); return -1; }
        /* heap helpers + benchmarks (same order as the function section) */
        emit_heap_alloc_body(&t);
        emit_heap_free_body(&t);
        emit_heap_retain_body(&t);
        emit_heap_release_body(&t);
        emit_bench_scalar_body(&t);
        emit_bench_simd_body(&t);
        bput(&mod, 10); bleb_u(&mod, (unsigned long)t.n);
        for (size_t i = 0; i < t.n; i++) bput(&mod, t.b[i]);
        free(t.b);
    }

    FILE *f = fopen(output_path, "wb");
    if (!f) {
        snprintf(g_err, sizeof(g_err), "wasm MVP subset: cannot write '%s'", output_path);
        free(mod.b);
        return -1;
    }
    fwrite(mod.b, 1, mod.n, f);
    fclose(f);
    free(mod.b);
    return 0;
}

/* ========================================================================
   The MIR path: an instruction stream in, a module out.

   This is a SECOND consumer of the IR, and that is the point of it -- one
   consumer only proves that something happens to feed a backend; two prove the
   IR is an IR.  It is deliberately not a refactor of the AST path above: the
   two share the module writer's leaf helpers (Buf, bput, bleb_*, bword) and
   nothing else.  The AST path dispatches on Expr/Stmt through cg_expr/cg_stmt
   and has no opcode switch at all; this one never holds an Expr or a Stmt, only
   an IrInsn, so every step below is re-emitted from (op, dst, a, b, imm).

   What it does NOT cover matters as much as what it does: the value model here
   is int/float/bool only.  IrModule.kstr is a MATERIALISED StringView array,
   while the AST path carries strings as Expr nodes -- there is no common form,
   so string opcodes stay on the AST route and are named one by one by the
   coverage reading rather than approximated here.
   ======================================================================== */

enum { MIR_K_INT = 0, MIR_K_FLOAT = 1, MIR_K_BOOL = 2, MIR_K_NIL = 3,
       MIR_K_STRING = 4, MIR_K_ARRAY = 5, MIR_K_DICT = 6 };

#define MIR_MAX_REGS 120
#define MIR_MAX_GLOBALS 64
/* The printers, the error hook and the string printer; they occupy function
   indices 0..5 and every local function sits after them.  Named once so the
   export section and the CALL encoding cannot disagree. */
#define MIR_IMPORTS 6
#define MIR_IMP_PRINT_STRING 5
#define MIR_CONCAT_TEMPS 6
#define MIR_GLOBAL_BUMP 0

typedef struct {
    const IrModule *m;
    const IrFunc  *fn;
    Buf             *w;
    int              slot[MIR_MAX_REGS];    /* reg -> wasm local index, -1 unset */
    int              kind[MIR_MAX_REGS];    /* MIR_K_*: picks the printer, and
                                               decides which local group holds it */
    int              n_int;                 /* i64 locals: int and bool regs */
    int              kind_op[MIR_MAX_REGS];    /* the opcode that decided it, so a
                                                refusal can name both instructions */
    int              next_extra;            /* next unused i64 local reserved for a
                                               bool written into a float register */
    int              int_total;             /* i64 locals declared, scratch included */
    int              ip;                    /* current instruction index, for jump depth */
    int             *jump_targets;          /* sorted forward targets, one block each */
    int              jump_target_count;
    int              global_index[MIR_MAX_GLOBALS];   /* script global indices mapped */
    int              global_slot[MIR_MAX_GLOBALS];    /* their wasm i64 locals */
    int              global_stored[MIR_MAX_GLOBALS];  /* set by the first store */
    int              n_globals;
    int              global_base;
    unsigned long    array_off, dict_off;
} MirCtx;

static void mir_push_i64(MirCtx *c, long long v) { bput(c->w, W_I64_CONST); bleb_s(c->w, v); }
static void mir_push_f64(MirCtx *c, double v)   { bput(c->w, W_F64_CONST); bf64(c->w, v); }

/* The blocks for forward jump targets are opened outermost-first, so a branch
   to `target` at `c->ip` skips the still-open blocks whose ends lie between
   the branch and the target. */
static int mir_branch_depth(const MirCtx *c, int target) {
    int depth = 0;
    for (int k = 0; k < c->jump_target_count; k++) {
        int t = c->jump_targets[k];
        if (t > c->ip && t < target) depth++;
    }
    return depth;
}

/* The instructions whose VM result is always a bool.  They may retag a
   register that first held a float to a fresh bool local; claim_slot refuses
   a later non-bool write so a following SAY cannot print a bool for the VM's
   integer or float. */
static int op_writes_bool(int op) {
    return op == OP_NOT || op == OP_EQ || op == OP_NEQ ||
           op == OP_EQK || op == OP_NEQK ||
           op == OP_LT || op == OP_GT || op == OP_LE || op == OP_GE ||
           op == OP_AND || op == OP_OR || op == OP_IS_NIL || op == OP_IN;
}

static int mir_is_target(const MirCtx *c, int target) {
    for (int k = 0; k < c->jump_target_count; k++)
        if (c->jump_targets[k] == target) return 1;
    return 0;
}

static int mir_global_lookup(const MirCtx *c, int idx) {
    for (int k = 0; k < c->n_globals; k++)
        if (c->global_index[k] == idx) return k;
    return -1;
}

static int mir_op_reads_numeric(int op) {
    return op == OP_NEG || op == OP_EQ || op == OP_NEQ ||
           op == OP_LT || op == OP_GT || op == OP_LE || op == OP_GE ||
           op == OP_ADD || op == OP_SUB || op == OP_MUL ||
           op == OP_DIV || op == OP_MOD;
}

static int mir_op_writes_result(int op) {
    switch (op) {
    case OP_LOADK_INT: case OP_LOADK_BOOL: case OP_LOADK_FLOAT:
    case OP_LOADK_I64: case OP_LOADK_STRING:
    case OP_NEG: case OP_NOT: case OP_EQ: case OP_NEQ:
    case OP_EQK: case OP_NEQK:
    case OP_LT: case OP_GT: case OP_LE: case OP_GE:
    case OP_AND: case OP_OR: case OP_IN:
    case OP_ADD: case OP_SUB: case OP_MUL:
    case OP_DIV: case OP_FLOOR_DIV: case OP_MOD: case OP_CONCAT:
    case OP_MIN: case OP_MAX:
    case OP_LOAD_GLOBAL: case OP_IS_NIL: case OP_INDEX_GET:
    case OP_NEW_ARRAY: case OP_NEW_DICT:
        return 1;
    default:
        return 0;
    }
}

static int mir_last_result_writer(const IrFunc *fn, int ip, int reg) {
    for (int k = ip - 1; k >= 0; k--) {
        if (fn->insns[k].dst == reg && mir_op_writes_result(fn->insns[k].op))
            return k;
    }
    return -1;
}

static int mir_string_literal_index(const IrFunc *fn, int ip, int reg) {
    int w = mir_last_result_writer(fn, ip, reg);
    if (w < 0 || fn->insns[w].op != OP_LOADK_STRING) return -1;
    return (int)ir_insn_r2(&fn->insns[w]);
}

static int mir_int_constant(const IrFunc *fn, int ip, int reg, int *out) {
    int w = mir_last_result_writer(fn, ip, reg);
    if (w < 0) return 0;
    if (fn->insns[w].op == OP_LOADK_INT) {
        *out = (int)ir_insn_r2(&fn->insns[w]);
        return 1;
    }
    if (fn->insns[w].op == OP_NEG) {
        int s = (int)ir_insn_r2(&fn->insns[w]);
        int sw = mir_last_result_writer(fn, w, s);
        if (sw >= 0 && fn->insns[sw].op == OP_LOADK_INT) {
            *out = -(int)ir_insn_r2(&fn->insns[sw]);
            return 1;
        }
    }
    return 0;
}

static const char *mir_kind_name(int kind) {
    return kind == MIR_K_FLOAT ? "float" :
           kind == MIR_K_BOOL ? "bool" :
           kind == MIR_K_NIL ? "nil" :
           kind == MIR_K_STRING ? "string" :
           kind == MIR_K_ARRAY ? "array" :
           kind == MIR_K_DICT ? "dict" : "integer";
}

static const char *mir_kind_article(int kind) {
    return kind == MIR_K_FLOAT ? "a float" :
           kind == MIR_K_BOOL ? "a bool" :
           kind == MIR_K_NIL ? "a nil" :
           kind == MIR_K_STRING ? "a string" :
           kind == MIR_K_ARRAY ? "an array" :
           kind == MIR_K_DICT ? "a dict" : "an integer";
}

static int mir_string_offset(const IrModule *m, int idx, unsigned long *off) {
    unsigned long total = 0;
    if (idx < 0 || idx >= m->nkstr || !m->kstr) return -1;
    for (int i = 0; i < idx; i++) {
        if (!m->kstr[i].start || m->kstr[i].length <= 0) return -1;
        if (total > 0xFFFFFFFFUL - (unsigned long)m->kstr[i].length) return -1;
        total += (unsigned long)m->kstr[i].length;
    }
    if (!m->kstr[idx].start || m->kstr[idx].length <= 0) return -1;
    *off = total;
    return 0;
}

static void mir_put_string(Buf *b, const char *start, int width) {
    int n = width > 0 ? width - 1 : 0;
    int at = 0;
    while (at < n) {
        unsigned int c = (unsigned char)start[at++];
        unsigned int cp = 0xFFFD;
        int extra = 0;
        if (c < 0x80) {
            cp = c;
        } else if (c >= 0xC2 && c <= 0xDF) {
            cp = c & 0x1F;
            extra = 1;
        } else if (c >= 0xE0 && c <= 0xEF) {
            cp = c & 0x0F;
            extra = 2;
        } else if (c >= 0xF0 && c <= 0xF4) {
            cp = c & 0x07;
            extra = 3;
        }
        if (extra > 0) {
            int ok = 1;
            if (at + extra > n) {
                bleb_u(b, 0xFFFD);
                break;
            }
            for (int k = 0; k < extra; k++) {
                unsigned int cc = (unsigned char)start[at + k];
                if ((cc & 0xC0) != 0x80) { ok = 0; break; }
                cp = (cp << 6) | (cc & 0x3F);
            }
            if (!ok) {
                bleb_u(b, 0xFFFD);
                continue;
            }
            at += extra;
            if ((extra == 2 && cp < 0x800) ||
                (extra == 3 && cp < 0x10000) ||
                cp > 0x10FFFF || (cp >= 0xD800 && cp <= 0xDFFF)) {
                bleb_u(b, 0xFFFD);
                continue;
            }
        }
        bleb_u(b, cp);
    }
    bleb_u(b, 0);
}

/* One wasm local holds one value type, and every instruction that writes a
   register makes a claim about that type before it emits the store.  The store
   itself proves nothing: it keeps whatever the previous instruction pushed, so
   an f64 constant stored into an i64 local is a valid instruction stream and an
   invalid module.  The engine then reports function #4 and "local.set[0]
   expected type i64" -- an instruction index and nothing about the program, so
   this refusal has to happen here and it has to name the instruction that
   disagreed, not just the register.

   Both counters are part of the reading rather than decoration: writes checked
   and conflicts found are printed together, so a lowering that stops asking
   shows writes=0 instead of looking clean.

   The comparison always has an answer to compare against: Pass A hands every
   register it assigns a kind before any body byte is written, and a register
   outside that range never reaches this path, which is what the bound below is
   for.  An instruction that would have to compare against "no kind yet" cannot
   be built. */
static int claim_slot(MirCtx *c, int dst, int kind, int op) {
    if (dst < 0 || dst >= MIR_MAX_REGS) return 0;
    g_kind_writes++;
    if ((c->kind[dst] == MIR_K_FLOAT) != (kind == MIR_K_FLOAT)) {
        g_kind_conflicts++;
        snprintf(g_err, sizeof(g_err),
                 "wasm mir: register %d was made %s by %s, and %s "
                 "writes %s into it; one wasm local holds one value type",
                 dst, mir_kind_name(c->kind[dst]),
                 vm_opcode_name(c->kind_op[dst]), vm_opcode_name(op),
                 mir_kind_article(kind));
        return 3;
    }
    /* A bool-result instruction may retag a register to bool.  A later write
       into that register keeps the same i64 local but would have to change
       its label back; without a per-instruction label the emitter cannot do
       that, so it refuses instead of letting a later SAY print a bool for
       what the VM calls an integer. */
    if (c->kind[dst] == MIR_K_BOOL &&
        (op_writes_bool(c->kind_op[dst]) || c->kind_op[dst] == OP_MOV) &&
        kind != MIR_K_BOOL && op != OP_LOADK_BOOL && op != OP_MOD) {
        /* OP_LOADK_BOOL writes a bool as well: the compiler's short-circuit
           branch reloads the same register with a bool constant after a
           bool-result AND/OR, which is the same label rather than a write of
           another type. */
        snprintf(g_err, sizeof(g_err),
                 "wasm mir: register %d was made bool by %s, and %s "
                 "writes %s into it; this path cannot relabel a bool register "
                 "for a later instruction",
                 dst, vm_opcode_name(c->kind_op[dst]), vm_opcode_name(op),
                 mir_kind_article(kind));
        return 3;
    }
    if (c->kind[dst] == MIR_K_STRING && kind != MIR_K_STRING) {
        snprintf(g_err, sizeof(g_err),
                 "wasm mir: register %d was made string by %s, and %s "
                 "writes %s into it; this path cannot relabel a string register "
                 "for a later instruction",
                 dst, vm_opcode_name(c->kind_op[dst]), vm_opcode_name(op),
                 mir_kind_article(kind));
        return 3;
    }
    if ((c->kind[dst] == MIR_K_ARRAY || c->kind[dst] == MIR_K_DICT) &&
        kind != c->kind[dst]) {
        snprintf(g_err, sizeof(g_err),
                 "wasm mir: register %d was made %s by %s, and %s "
                 "writes %s into it; this path cannot relabel a container "
                 "register for a later instruction",
                 dst, mir_kind_name(c->kind[dst]),
                 vm_opcode_name(c->kind_op[dst]), vm_opcode_name(op),
                 mir_kind_article(kind));
        return 3;
    }
    return 0;
}

/* One IrInsn -> wasm instructions.  0 emitted, 1 outside this subset, 2 emitted
   and terminates the body, 3 refused with a reason already written to g_err. */
static int mir_emit_one(MirCtx *c, const IrInsn *in) {
    int op = in->op;
    int r2 = (int)ir_insn_r2(in);
    int r3 = (int)ir_insn_r3(in);
    int s1, s2;
    if (mir_op_reads_numeric(op)) {
        int nilreg = -1, strreg = -1, bagreg = -1, bagkind = MIR_K_INT;
        if (r2 >= 0 && r2 < MIR_MAX_REGS && c->slot[r2] >= 0 &&
            c->kind[r2] == MIR_K_NIL)
            nilreg = r2;
        else if (op != OP_NEG && r3 >= 0 && r3 < MIR_MAX_REGS &&
                 c->slot[r3] >= 0 && c->kind[r3] == MIR_K_NIL)
            nilreg = r3;
        if (r2 >= 0 && r2 < MIR_MAX_REGS && c->slot[r2] >= 0 &&
            c->kind[r2] == MIR_K_STRING)
            strreg = r2;
        else if (op != OP_NEG && r3 >= 0 && r3 < MIR_MAX_REGS &&
                 c->slot[r3] >= 0 && c->kind[r3] == MIR_K_STRING)
            strreg = r3;
        if (nilreg >= 0) {
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: %s reads nil register %d; this path has no "
                     "nil value for numeric or comparison operands",
                     vm_opcode_name(op), nilreg);
            return 3;
        }
        if (strreg >= 0) {
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: %s reads string register %d; this path has no "
                     "string value for numeric or comparison operands",
                     vm_opcode_name(op), strreg);
            return 3;
        }
        if (r2 >= 0 && r2 < MIR_MAX_REGS && c->slot[r2] >= 0 &&
            (c->kind[r2] == MIR_K_ARRAY || c->kind[r2] == MIR_K_DICT)) {
            bagreg = r2;
            bagkind = c->kind[r2];
        } else if (op != OP_NEG && r3 >= 0 && r3 < MIR_MAX_REGS &&
                   c->slot[r3] >= 0 &&
                   (c->kind[r3] == MIR_K_ARRAY || c->kind[r3] == MIR_K_DICT)) {
            bagreg = r3;
            bagkind = c->kind[r3];
        }
        if (bagreg >= 0) {
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: %s reads %s register %d; this path has no "
                     "%s value for numeric or comparison operands",
                     vm_opcode_name(op), mir_kind_name(bagkind), bagreg,
                     mir_kind_name(bagkind));
            return 3;
        }
    }
    switch (op) {
    case OP_LOADK_INT:
        if (claim_slot(c, in->dst, MIR_K_INT, op)) return 3;
        mir_push_i64(c, (long long)r2);
        bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)c->slot[in->dst]);
        return 0;
    case OP_LOADK_BOOL:
        if (claim_slot(c, in->dst, MIR_K_INT, op)) return 3;
        mir_push_i64(c, r2 ? 1 : 0);
        bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)c->slot[in->dst]);
        return 0;
    case OP_LOADK_FLOAT:
        if (r2 < 0 || r2 >= c->m->nkfloat) return 1;
        if (claim_slot(c, in->dst, MIR_K_FLOAT, op)) return 3;
        mir_push_f64(c, c->m->kfloat[r2]);
        bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)c->slot[in->dst]);
        return 0;
    case OP_LOADK_I64: {
        /* Both halves are unsigned 32-bit parts in the VM: the low word is r2
           and the high word is r3 even when the literal is negative, so each
           half has to be widened through unsigned int before the sign reaches
           the i64 local. */
        unsigned long long bits =
            (unsigned long long)(unsigned int)r2 |
            ((unsigned long long)(unsigned int)r3 << 32);
        if (claim_slot(c, in->dst, MIR_K_INT, op)) return 3;
        mir_push_i64(c, (long long)bits);
        bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)c->slot[in->dst]);
        return 0;
    }
    case OP_LOADK_STRING: {
        int idx = r2;
        unsigned long off = 0;
        int slen;
        long long packed;
        if (idx < 0 || idx >= c->m->nkstr || !c->m->kstr) return 1;
        if (mir_string_offset(c->m, idx, &off)) return 1;
        slen = c->m->kstr[idx].length - 1;
        if (slen < 0) return 1;
        packed = (long long)(((unsigned long long)(unsigned int)slen << 32) |
                             (unsigned int)off);
        if (in->dst < 0 || in->dst >= MIR_MAX_REGS || c->slot[in->dst] < 0)
            return 1;
        if (c->kind[in->dst] == MIR_K_FLOAT) {
            g_kind_writes++;
            if (c->next_extra >= c->int_total) {
                snprintf(g_err, sizeof(g_err),
                         "wasm mir: OP_LOADK_STRING needs a new string local for "
                         "register %d but none was reserved", in->dst);
                return 3;
            }
            c->slot[in->dst] = c->next_extra++;
        } else if (claim_slot(c, in->dst, MIR_K_STRING, op)) {
            return 3;
        }
        mir_push_i64(c, packed);
        bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)c->slot[in->dst]);
        c->kind[in->dst] = MIR_K_STRING;
        c->kind_op[in->dst] = OP_LOADK_STRING;
        return 0;
    }
    case OP_MOV:
        /* A move is a write too: copying a float register into an integer slot
           is the same invalid module as a direct float store, reached by a
           longer route.  The source has to exist first -- a move from a
           register nothing wrote used to read slot[-1].  A move carries the
           source's kind, and the compiler's chain comparisons copy their bool
           result through OP_MOV; a bool moved into a register that first held
           a float needs a fresh i64 local, the same transition OP_NOT uses. */
        if (in->dst < 0 || in->dst >= MIR_MAX_REGS || c->slot[in->dst] < 0)
            return 1;
        if (r2 < 0 || r2 >= MIR_MAX_REGS || c->slot[r2] < 0) return 1;
        {
            int src_kind = c->kind[r2];
            if ((src_kind == MIR_K_BOOL || src_kind == MIR_K_STRING) &&
                c->kind[in->dst] == MIR_K_FLOAT) {
                g_kind_writes++;
                if (c->next_extra >= c->int_total) {
                    snprintf(g_err, sizeof(g_err),
                             "wasm mir: OP_MOV needs a new %s local for "
                             "register %d but none was reserved",
                             mir_kind_name(src_kind), in->dst);
                    return 3;
                }
                c->slot[in->dst] = c->next_extra++;
            } else if (claim_slot(c, in->dst, src_kind, op)) {
                return 3;
            }
            if (src_kind == MIR_K_BOOL) {
                c->kind[in->dst] = MIR_K_BOOL;
                c->kind_op[in->dst] = OP_MOV;
            } else if (src_kind == MIR_K_NIL || c->kind[in->dst] == MIR_K_NIL ||
                       src_kind == MIR_K_STRING ||
                       c->kind[in->dst] == MIR_K_STRING ||
                       src_kind == MIR_K_ARRAY || src_kind == MIR_K_DICT ||
                       c->kind[in->dst] == MIR_K_ARRAY ||
                       c->kind[in->dst] == MIR_K_DICT) {
                c->kind[in->dst] = src_kind;
            }
        }
        s1 = c->slot[in->dst]; s2 = c->slot[r2];
        bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)s2);
        bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)s1);
        return 0;
    case OP_LOAD_GLOBAL: {
        if (r2 == -1) {
            if (in->dst < 0 || in->dst >= MIR_MAX_REGS || c->slot[in->dst] < 0)
                return 1;
            if (claim_slot(c, in->dst, MIR_K_NIL, op)) return 3;
            mir_push_i64(c, 0);
            bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)c->slot[in->dst]);
            c->kind[in->dst] = MIR_K_NIL;
            c->kind_op[in->dst] = OP_LOAD_GLOBAL;
            return 0;
        }
        {
            int g = r2;
            int gi;
            if (c->m->nfuncs != 1 || c->jump_target_count != 0) {
                snprintf(g_err, sizeof(g_err),
                         "wasm mir: OP_LOAD_GLOBAL of global %d is refused: this "
                         "path maps globals to locals only in a single-function "
                         "straight-line module (functions=%d, jump-targets=%d)",
                         g, c->m->nfuncs, c->jump_target_count);
                return 3;
            }
            gi = mir_global_lookup(c, g);
            if (gi < 0 || !c->global_stored[gi]) {
                snprintf(g_err, sizeof(g_err),
                         "wasm mir: OP_LOAD_GLOBAL of global %d reads before any "
                         "OP_STORE_GLOBAL; this path only loads a mapped global "
                         "after its first integer store", g);
                return 3;
            }
            if (in->dst < 0 || in->dst >= MIR_MAX_REGS || c->slot[in->dst] < 0)
                return 1;
            if (c->kind[in->dst] == MIR_K_FLOAT) {
                snprintf(g_err, sizeof(g_err),
                         "wasm mir: OP_LOAD_GLOBAL of global %d writes integer "
                         "register %d which this path holds as float; it cannot "
                         "relabel a float register for a later instruction", g,
                         in->dst);
                return 3;
            }
            if (claim_slot(c, in->dst, MIR_K_INT, op)) return 3;
            bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)c->global_slot[gi]);
            bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)c->slot[in->dst]);
            c->kind[in->dst] = MIR_K_INT;
            c->kind_op[in->dst] = OP_LOAD_GLOBAL;
            return 0;
        }
    }
    case OP_STORE_GLOBAL: {
        int g = in->dst;
        int src = r2;
        int gi;
        if (c->m->nfuncs != 1 || c->jump_target_count != 0) {
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: OP_STORE_GLOBAL of global %d is refused: this "
                     "path maps globals to locals only in a single-function "
                     "straight-line module (functions=%d, jump-targets=%d)",
                     g, c->m->nfuncs, c->jump_target_count);
            return 3;
        }
        if (src < 0 || src >= MIR_MAX_REGS || c->slot[src] < 0) return 1;
        if (c->kind[src] != MIR_K_INT) {
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: OP_STORE_GLOBAL of global %d stores %s register "
                     "%d; this path only stores integer registers",
                     g, mir_kind_name(c->kind[src]), src);
            return 3;
        }
        gi = mir_global_lookup(c, g);
        if (gi < 0) {
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: OP_STORE_GLOBAL of global %d has no reserved "
                     "integer local", g);
            return 3;
        }
        bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)c->slot[src]);
        bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)c->global_slot[gi]);
        c->global_stored[gi] = 1;
        return 0;
    }
    case OP_NEW_ARRAY:
    case OP_NEW_DICT: {
        /* Empty containers are the only statically representable form here:
           both pack into the same (length, offset) i64 shape as a string, and
           the VM's printers for an empty array/dict are the two bytes [] and
           {}.  A non-empty literal needs OP_PUSH_REG to have filled the VM
           stack first, which this path does not lower. */
        int dst = in->dst;
        int kind = op == OP_NEW_ARRAY ? MIR_K_ARRAY : MIR_K_DICT;
        unsigned long off;
        long long packed;
        if (r3 != 0) {
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: %s with %d element%s is refused: this path "
                     "only lowers an empty container literal",
                     vm_opcode_name(op), r3, r3 == 1 ? "" : "s");
            return 3;
        }
        if (dst < 0 || dst >= MIR_MAX_REGS || c->slot[dst] < 0) return 1;
        if (claim_slot(c, dst, kind, op)) return 3;
        off = kind == MIR_K_ARRAY ? c->array_off : c->dict_off;
        packed = (long long)(((unsigned long long)2U << 32) |
                             (unsigned int)off);
        mir_push_i64(c, packed);
        bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)c->slot[dst]);
        c->kind[dst] = kind;
        c->kind_op[dst] = op;
        return 0;
    }
    case OP_MIN:
    case OP_MAX: {
        /* The VM's min/max reduces a set, and a set cannot be built on this
           path.  Every reachable operand is therefore a non-set and the VM
           result is nil; the value is emitted as a static nil.  A float
           destination needs a fresh i64 local, as with OP_NOT/OP_IS_NIL.
           Other destinations are checked by claim_slot. */
        int dst = in->dst;
        int src = r2;
        int dst_slot;
        if (src < 0 || src >= MIR_MAX_REGS || c->slot[src] < 0) return 1;
        if (dst < 0 || dst >= MIR_MAX_REGS || c->slot[dst] < 0) return 1;
        if (c->kind[dst] == MIR_K_FLOAT) {
            g_kind_writes++;
            if (c->next_extra >= c->int_total) {
                snprintf(g_err, sizeof(g_err),
                         "wasm mir: %s needs a new nil local for register %d "
                         "but none was reserved", vm_opcode_name(op), dst);
                return 3;
            }
            dst_slot = c->next_extra++;
            c->slot[dst] = dst_slot;
        } else {
            if (claim_slot(c, dst, MIR_K_NIL, op)) return 3;
            dst_slot = c->slot[dst];
        }
        mir_push_i64(c, 0);
        bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)dst_slot);
        c->kind[dst] = MIR_K_NIL;
        c->kind_op[dst] = op;
        return 0;
    }
    case OP_IS_NIL: {
        int src = r2;
        int dst = in->dst;
        int src_kind, dst_slot;
        if (src < 0 || src >= MIR_MAX_REGS || c->slot[src] < 0) return 1;
        if (dst < 0 || dst >= MIR_MAX_REGS || c->slot[dst] < 0) return 1;
        /* The static kind of a register is not a runtime tag: a register
           written by different branches can hold different kinds when this
           instruction runs.  This first nil driver only tests a value that
           the immediately preceding instruction just produced, and only when
           a branch cannot land directly on the test. */
        if (c->ip <= 0 || mir_is_target(c, c->ip) || !c->fn ||
            c->fn->insns[c->ip - 1].dst != src ||
            !mir_op_writes_result(c->fn->insns[c->ip - 1].op)) {
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: OP_IS_NIL at instruction %d tests register %d "
                     "but this path only tests a value written by the "
                     "immediately preceding instruction; the static kind is "
                     "not a runtime tag", c->ip, src);
            return 3;
        }
        src_kind = c->kind[src];
        if (c->kind[dst] == MIR_K_FLOAT) {
            g_kind_writes++;
            if (c->next_extra >= c->int_total) {
                snprintf(g_err, sizeof(g_err),
                         "wasm mir: OP_IS_NIL needs a new bool local for "
                         "register %d but none was reserved", dst);
                return 3;
            }
            dst_slot = c->next_extra++;
            c->slot[dst] = dst_slot;
        } else {
            if (claim_slot(c, dst, MIR_K_BOOL, op)) return 3;
            dst_slot = c->slot[dst];
        }
        mir_push_i64(c, src_kind == MIR_K_NIL ? 1 : 0);
        bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)dst_slot);
        c->kind[dst] = MIR_K_BOOL;
        c->kind_op[dst] = op;
        return 0;
    }
    case OP_IN: {
        /* The VM's membership test is false for every non-container right
           operand, and for an empty array it is true only when the left
           operand is also an array (the subset's arrays are all empty).  The
           set and non-empty container cases cannot reach this path: their
           producers (OP_NEW_SET/OP_PUSH_REG) are not lowered.  A result that
           overwrites an array, dict, string or nil register reuses its i64
           local, because those values already live in i64; a float target
           needs the extra i64 local reserved for bool results. */
        int lhs = r2, rhs = r3, dst = in->dst, dst_slot;
        if (lhs < 0 || lhs >= MIR_MAX_REGS || c->slot[lhs] < 0) return 1;
        if (rhs < 0 || rhs >= MIR_MAX_REGS || c->slot[rhs] < 0) return 1;
        if (dst < 0 || dst >= MIR_MAX_REGS || c->slot[dst] < 0) return 1;
        if (c->kind[dst] == MIR_K_FLOAT) {
            g_kind_writes++;
            if (c->next_extra >= c->int_total) {
                snprintf(g_err, sizeof(g_err),
                         "wasm mir: OP_IN needs a new bool local for register %d "
                         "but none was reserved", dst);
                return 3;
            }
            dst_slot = c->next_extra++;
            c->slot[dst] = dst_slot;
        } else if (c->kind[dst] == MIR_K_STRING ||
                   c->kind[dst] == MIR_K_ARRAY ||
                   c->kind[dst] == MIR_K_DICT ||
                   c->kind[dst] == MIR_K_NIL) {
            g_kind_writes++;
            dst_slot = c->slot[dst];
        } else {
            if (claim_slot(c, dst, MIR_K_BOOL, op)) return 3;
            dst_slot = c->slot[dst];
        }
        mir_push_i64(c, (c->kind[rhs] == MIR_K_ARRAY &&
                         c->kind[lhs] == MIR_K_ARRAY) ? 1 : 0);
        bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)dst_slot);
        c->kind[dst] = MIR_K_BOOL;
        c->kind_op[dst] = OP_IN;
        return 0;
    }
    case OP_NEG: {
        /* The operand keeps its kind: float negates with f64.neg, an integer
           is 0 - operand.  A boolean operand is refused because the result is
           an integer in the VM while its register here is still the bool
           register SAY reads.  Register reuse reaches the same refusal: a
           shared temporary first written by LOADK_BOOL stays labelled bool,
           so a later integer negation names the register rather than emitting
           a module whose SAY would print the wrong type. */
        int src_kind;
        if (r2 < 0 || r2 >= MIR_MAX_REGS || c->slot[r2] < 0) return 1;
        src_kind = c->kind[r2];
        if (src_kind == MIR_K_BOOL) {
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: OP_NEG of boolean register %d is refused: the VM "
                     "negates it to an integer, but this path keeps the register "
                     "bool, so SAY would print a bool instead of the VM's number",
                     r2);
            return 3;
        }
        if (claim_slot(c, in->dst, src_kind, op)) return 3;
        s1 = c->slot[in->dst];
        if (src_kind == MIR_K_FLOAT) {
            bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)c->slot[r2]);
            bput(c->w, W_F64_NEG);
        } else {
            mir_push_i64(c, 0);
            bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)c->slot[r2]);
            bput(c->w, W_I64_SUB);
        }
        bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)s1);
        return 0;
    }
    case OP_NOT: {
        /* The VM result is always a bool: `truth ? 0 : 1` over vm_truthy.
           A bool lives in an i64 local here, so an int operand needs i64.eqz
           and a float operand needs a comparison that agrees with
           `fval != 0.0` -- including NaN (truthy) and -0.0 (false).  A
           destination that already holds a float needs a new i64 local for
           the bool; later reads in the same body, SAY included, then follow
           the new slot and the BOOL kind.  Pass A reserves that local. */
        int src = r2;
        int dst = in->dst;
        int src_kind, src_slot, dst_slot;
        if (src < 0 || src >= MIR_MAX_REGS || c->slot[src] < 0) return 1;
        if (dst < 0 || dst >= MIR_MAX_REGS || c->slot[dst] < 0) return 1;
        src_kind = c->kind[src];
        if (src_kind == MIR_K_STRING) {
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: OP_NOT reads string register %d; this path has no "
                     "string truthiness lowering", src);
            return 3;
        }
        src_slot = c->slot[src];
        if (c->kind[dst] == MIR_K_FLOAT) {
            g_kind_writes++;
            if (c->next_extra >= c->int_total) {
                snprintf(g_err, sizeof(g_err),
                         "wasm mir: OP_NOT needs a new bool local for register %d "
                         "but none was reserved", dst);
                return 3;
            }
            dst_slot = c->next_extra++;
            c->slot[dst] = dst_slot;
        } else {
            if (claim_slot(c, dst, MIR_K_BOOL, op)) return 3;
            dst_slot = c->slot[dst];
        }
        bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)src_slot);
        if (src_kind == MIR_K_FLOAT) {
            mir_push_f64(c, 0.0);
            bput(c->w, W_F64_EQ);           /* i32: operand == 0.0; NaN gives 0 */
            bput(c->w, W_I64_EXTEND_I32_S); /* i64 bool: not truthy when equal */
        } else {
            bput(c->w, W_I64_EQZ);          /* i64: 1 iff operand is zero */
            bput(c->w, W_I64_EXTEND_I32_S); /* eqz gives i32; the local is i64 */
        }
        bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)dst_slot);
        c->kind[dst] = MIR_K_BOOL;
        c->kind_op[dst] = OP_NOT;
        return 0;
    }
    case OP_AND: case OP_OR: {
        /* The VM result is always a bool: it asks vm_truthy of both operands
           and writes `a && b` / `a || b`.  A bool/int operand is truthy iff
           its i64 is nonzero; a float operand is truthy iff `fval != 0.0`,
           which f64.ne against 0.0 gives for every value, including NaN
           (true) and -0.0 (false).  Both operands are read before the result
           retags an aliased destination, the same transition OP_NOT uses when
           the destination first held a float. */
        int dst = in->dst;
        int ka, kb, dst_slot, sa, sb;
        if (r2 < 0 || r2 >= MIR_MAX_REGS || r3 < 0 || r3 >= MIR_MAX_REGS ||
            c->slot[r2] < 0 || c->slot[r3] < 0)
            return 1;
        if (dst < 0 || dst >= MIR_MAX_REGS || c->slot[dst] < 0) return 1;
        ka = c->kind[r2];
        kb = c->kind[r3];
        if (ka == MIR_K_STRING || kb == MIR_K_STRING) {
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: %s reads string register %d; this path has no "
                     "string truthiness lowering for boolean operands",
                     vm_opcode_name(op), ka == MIR_K_STRING ? r2 : r3);
            return 3;
        }
        sa = c->slot[r2];
        sb = c->slot[r3];
        if (c->kind[dst] == MIR_K_FLOAT) {
            g_kind_writes++;
            if (c->next_extra >= c->int_total) {
                snprintf(g_err, sizeof(g_err),
                         "wasm mir: %s needs a new bool local for register %d "
                         "but none was reserved", vm_opcode_name(op), dst);
                return 3;
            }
            dst_slot = c->next_extra++;
            c->slot[dst] = dst_slot;
        } else {
            if (claim_slot(c, dst, MIR_K_BOOL, op)) return 3;
            dst_slot = c->slot[dst];
        }
        if (ka == MIR_K_FLOAT) {
            bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)sa);
            mir_push_f64(c, 0.0);
            bput(c->w, W_F64_NE);
        } else {
            bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)sa);
            bput(c->w, W_I64_EQZ);
            bput(c->w, W_I32_EQZ);
        }
        if (kb == MIR_K_FLOAT) {
            bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)sb);
            mir_push_f64(c, 0.0);
            bput(c->w, W_F64_NE);
        } else {
            bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)sb);
            bput(c->w, W_I64_EQZ);
            bput(c->w, W_I32_EQZ);
        }
        bput(c->w, op == OP_AND ? W_I32_AND : W_I32_OR);
        bput(c->w, W_I64_EXTEND_I32_S);
        bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)dst_slot);
        c->kind[dst] = MIR_K_BOOL;
        c->kind_op[dst] = op;
        return 0;
    }
    case OP_EQ: case OP_NEQ: {
        /* The VM always writes a bool.  Two non-float operands (INT or BOOL)
           compare exactly as i64: val_eq compares equal types directly and
           coerces a bool to 0/1, which i64 equality matches.  Two floats use
           f64.eq/f64.ne, so NaN is unequal and -0.0 equals 0.0.  A mixed
           float/non-float pair is refused: val_eq coerces both to double,
           which this path does not perform.  A destination that already
           holds a float is retagged to a fresh i64 local, the same transition
           OP_NOT uses for its bool result. */
        int dst = in->dst;
        int fa, fb, dst_slot, sa, sb;
        if (r2 < 0 || r2 >= MIR_MAX_REGS || r3 < 0 || r3 >= MIR_MAX_REGS ||
            c->slot[r2] < 0 || c->slot[r3] < 0)
            return 1;
        if (dst < 0 || dst >= MIR_MAX_REGS || c->slot[dst] < 0) return 1;
        fa = (c->kind[r2] == MIR_K_FLOAT);
        fb = (c->kind[r3] == MIR_K_FLOAT);
        if (fa != fb) {
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: %s mixes a float operand (register %d) with a "
                     "non-float one (register %d); this path compares only "
                     "same-kind pairs",
                     vm_opcode_name(op), fa ? r2 : r3, fa ? r3 : r2);
            return 3;
        }
        sa = c->slot[r2];
        sb = c->slot[r3];
        if (c->kind[dst] == MIR_K_FLOAT) {
            g_kind_writes++;
            if (c->next_extra >= c->int_total) {
                snprintf(g_err, sizeof(g_err),
                         "wasm mir: %s needs a new bool local for register %d "
                         "but none was reserved", vm_opcode_name(op), dst);
                return 3;
            }
            dst_slot = c->next_extra++;
            c->slot[dst] = dst_slot;
        } else {
            if (claim_slot(c, dst, MIR_K_BOOL, op)) return 3;
            dst_slot = c->slot[dst];
        }
        bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)sa);
        bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)sb);
        if (fa)
            bput(c->w, op == OP_EQ ? W_F64_EQ : W_F64_NE);
        else
            bput(c->w, op == OP_EQ ? W_I64_EQ : W_I64_NE);
        bput(c->w, W_I64_EXTEND_I32_S);
        bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)dst_slot);
        c->kind[dst] = MIR_K_BOOL;
        c->kind_op[dst] = op;
        return 0;
    }
    case OP_EQK: case OP_NEQK: {
        /* The VM compares the register against one entry of the string pool.
           A string operand is a packed (length << 32) | offset i64 local, so
           equality is a length comparison followed by a byte-by-byte memory
           comparison against the constant's bytes in the data segment.  Any
           non-string operand is never equal to the string, so the result is
           the constant false (EQK) or true (NEQK).

           String-valued destinations are i64 locals like bool results, so a
           string destination can be retagged in place; a float destination
           still needs a fresh i64 local, the same transition OP_NOT uses. */
        int dst = in->dst;
        int dst_slot, sa;
        unsigned long off = 0;
        int clen;
        if (dst < 0 || dst >= MIR_MAX_REGS || c->slot[dst] < 0) return 1;
        if (r2 < 0 || r2 >= MIR_MAX_REGS || c->slot[r2] < 0) return 1;
        if (r3 < 0 || r3 >= c->m->nkstr || !c->m->kstr) return 1;
        if (mir_string_offset(c->m, r3, &off)) return 1;
        clen = c->m->kstr[r3].length - 1;
        if (clen < 0) return 1;
        if (c->kind[dst] == MIR_K_FLOAT) {
            g_kind_writes++;
            if (c->next_extra >= c->int_total) {
                snprintf(g_err, sizeof(g_err),
                         "wasm mir: %s needs a new bool local for register %d "
                         "but none was reserved",
                         vm_opcode_name(op), dst);
                return 3;
            }
            dst_slot = c->next_extra++;
            c->slot[dst] = dst_slot;
        } else if (c->kind[dst] == MIR_K_STRING) {
            g_kind_writes++;
            dst_slot = c->slot[dst];
        } else {
            if (claim_slot(c, dst, MIR_K_BOOL, op)) return 3;
            dst_slot = c->slot[dst];
        }
        if (c->kind[r2] != MIR_K_STRING) {
            mir_push_i64(c, op == OP_NEQK ? 1 : 0);
        } else {
            sa = c->slot[r2];
            bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)sa);
            mir_push_i64(c, 32);
            bput(c->w, W_I64_SHR_U);
            bput(c->w, W_I32_WRAP_I64);
            bput(c->w, W_I32_CONST); bleb_s(c->w, clen);
            bput(c->w, W_I32_EQ);
            for (int i = 0; i < clen; i++) {
                bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)sa);
                bput(c->w, W_I32_WRAP_I64);
                if (i) {
                    bput(c->w, W_I32_CONST); bleb_s(c->w, i);
                    bput(c->w, W_I32_ADD);
                }
                bput(c->w, W_I32_LOAD8_U);
                bleb_u(c->w, 0);
                bleb_u(c->w, 0);
                bput(c->w, W_I32_CONST);
                bleb_s(c->w, (unsigned char)c->m->kstr[r3].start[i]);
                bput(c->w, W_I32_EQ);
                bput(c->w, W_I32_AND);
            }
            if (op == OP_NEQK) bput(c->w, W_I32_EQZ);
            bput(c->w, W_I64_EXTEND_I32_S);
        }
        bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)dst_slot);
        c->kind[dst] = MIR_K_BOOL;
        c->kind_op[dst] = op;
        return 0;
    }
    case OP_LT: case OP_GT: case OP_LE: case OP_GE: {
        /* The VM orders two numbers (int, bool or float) and two strings;
           strings have no kind in this path's subset, so every operand here is
           numeric.  Two intlike operands compare exactly as i64.  If either is
           a float the VM coerces both through double; this emits the matching
           f64 conversion.  NaN is the subtle part: the VM's val_cmp returns 0
           for an unordered pair, so LT/GT are false but LE/GE are true.  LE
           and GE are therefore lowered as !(a > b) and !(a < b), not f64.le /
           f64.ge, whose NaN result would disagree. */
        int dst = in->dst;
        int fa, fb, dst_slot, sa, sb;
        if (r2 < 0 || r2 >= MIR_MAX_REGS || r3 < 0 || r3 >= MIR_MAX_REGS ||
            c->slot[r2] < 0 || c->slot[r3] < 0)
            return 1;
        if (dst < 0 || dst >= MIR_MAX_REGS || c->slot[dst] < 0) return 1;
        fa = (c->kind[r2] == MIR_K_FLOAT);
        fb = (c->kind[r3] == MIR_K_FLOAT);
        sa = c->slot[r2];
        sb = c->slot[r3];
        if (c->kind[dst] == MIR_K_FLOAT) {
            g_kind_writes++;
            if (c->next_extra >= c->int_total) {
                snprintf(g_err, sizeof(g_err),
                         "wasm mir: %s needs a new bool local for register %d "
                         "but none was reserved", vm_opcode_name(op), dst);
                return 3;
            }
            dst_slot = c->next_extra++;
            c->slot[dst] = dst_slot;
        } else {
            if (claim_slot(c, dst, MIR_K_BOOL, op)) return 3;
            dst_slot = c->slot[dst];
        }
        bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)sa);
        if (fa || fb) {
            if (!fa) bput(c->w, W_F64_CONVERT_I64_S);
            bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)sb);
            if (!fb) bput(c->w, W_F64_CONVERT_I64_S);
            if (op == OP_LT) {
                bput(c->w, W_F64_LT);
            } else if (op == OP_GT) {
                bput(c->w, W_F64_GT);
            } else if (op == OP_LE) {
                bput(c->w, W_F64_GT);
                bput(c->w, W_I32_EQZ);
            } else {
                bput(c->w, W_F64_LT);
                bput(c->w, W_I32_EQZ);
            }
        } else {
            bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)sb);
            if (op == OP_LT) bput(c->w, W_I64_LT_S);
            else if (op == OP_GT) bput(c->w, W_I64_GT_S);
            else if (op == OP_LE) bput(c->w, W_I64_LE_S);
            else bput(c->w, W_I64_GE_S);
        }
        bput(c->w, W_I64_EXTEND_I32_S);
        bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)dst_slot);
        c->kind[dst] = MIR_K_BOOL;
        c->kind_op[dst] = op;
        return 0;
    }
    case OP_ADD: case OP_SUB: case OP_MUL: {
        /* The mnemonic does not decide the instruction -- the operand KINDS do.
           `say 1.5 + 2.5` dumps as LOADK_FLOAT, LOADK_FLOAT, OP_ADD and this
           branch used to emit i64.add over two f64 slots; the engine then rejects
           the module ("i64.add[0] expected type i64, found local.get of type
           f64"), which names the instruction and nothing about the source.  A
           mixed pair has no single wasm instruction at all, so it is refused here
           by name instead of emitted into a module that only fails later. */
        int fa = (c->kind[r2] == MIR_K_FLOAT);
        int fb = (c->kind[r3] == MIR_K_FLOAT);
        /* No separate dst check here: claim_slot below already compares the
           kind this instruction is about to write against the one the register
           was given, which is the same comparison and one that also counts. */
        if (fa != fb) {
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: %s mixes a float operand (register %d) with a "
                     "non-float one (register %d); no single wasm instruction computes it",
                     vm_opcode_name(op), fa ? r2 : r3, fa ? r3 : r2);
            return 3;
        }
        if (claim_slot(c, in->dst, fa ? MIR_K_FLOAT : MIR_K_INT, op)) return 3;
        s1 = c->slot[in->dst];
        bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)c->slot[r2]);
        bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)c->slot[r3]);
        if (fa)
            bput(c->w, op == OP_ADD ? W_F64_ADD : (op == OP_SUB ? W_F64_SUB : W_F64_MUL));
        else
            bput(c->w, op == OP_ADD ? W_I64_ADD : (op == OP_SUB ? W_I64_SUB : W_I64_MUL));
        bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)s1);
        return 0;
    }
    case OP_DIV: {
        /* Only the double/double form is lowered here.  With two float
           operands the VM divides the two doubles directly, never throws on
           a zero divisor (1.0 / 0.0 is inf), and always writes a float.  An
           int/int division is a data-dependent kind: 4 / 2 is the integer 2
           while 6 / 4 is the float 1.5, and a zero divisor throws
           division_by_zero; one wasm local cannot hold both result kinds.
           Mixed operands need a conversion this path does not perform. */
        if (r2 < 0 || r2 >= MIR_MAX_REGS || r3 < 0 || r3 >= MIR_MAX_REGS ||
            c->slot[r2] < 0 || c->slot[r3] < 0)
            return 1;
        {
            int fa = (c->kind[r2] == MIR_K_FLOAT);
            int fb = (c->kind[r3] == MIR_K_FLOAT);
            if (!(fa && fb)) {
                if (fa != fb) {
                    snprintf(g_err, sizeof(g_err),
                             "wasm mir: OP_DIV mixes a float operand (register %d) "
                             "with a non-float one (register %d); this path only "
                             "lowers the double/double case",
                             fa ? r2 : r3, fa ? r3 : r2);
                } else {
                    snprintf(g_err, sizeof(g_err),
                             "wasm mir: OP_DIV of two non-float operands (registers "
                             "%d and %d) is refused: the VM returns an integer only "
                             "when the quotient is exact and a float otherwise, and "
                             "throws division_by_zero on a zero divisor; one wasm "
                             "local cannot hold both result kinds",
                             r2, r3);
                }
                return 3;
            }
            if (claim_slot(c, in->dst, MIR_K_FLOAT, op)) return 3;
            s1 = c->slot[in->dst];
            bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)c->slot[r2]);
            bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)c->slot[r3]);
            bput(c->w, W_F64_DIV);
            bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)s1);
            return 0;
        }
    }
    case OP_FLOOR_DIV: {
        if (r2 < 0 || r2 >= MIR_MAX_REGS || r3 < 0 || r3 >= MIR_MAX_REGS ||
            c->slot[r2] < 0 || c->slot[r3] < 0)
            return 1;
        {
            int fa = (c->kind[r2] == MIR_K_FLOAT);
            int fb = (c->kind[r3] == MIR_K_FLOAT);
            if (!(fa && fb)) {
                if (fa != fb) {
                    snprintf(g_err, sizeof(g_err),
                             "wasm mir: OP_FLOOR_DIV mixes a float operand (register %d) "
                             "with a non-float one (register %d); this path only "
                             "lowers the double/double case",
                             fa ? r2 : r3, fa ? r3 : r2);
                } else {
                    snprintf(g_err, sizeof(g_err),
                             "wasm mir: OP_FLOOR_DIV of two non-float operands (registers "
                             "%d and %d) is refused: the VM returns an integer and the "
                             "wasm backend still refuses int/int division",
                             r2, r3);
                }
                return 3;
            }
            if (claim_slot(c, in->dst, MIR_K_FLOAT, op)) return 3;
            s1 = c->slot[in->dst];
            bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)c->slot[r2]);
            bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)c->slot[r3]);
            bput(c->w, W_F64_DIV);
            bput(c->w, W_F64_FLOOR);
            bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)s1);
            return 0;
        }
    }
    case OP_MOD: {
        /* The VM always yields an INT here.  For a non-float pair it is
           i64.rem_s after a zero-divisor check.  With a float operand both
           operands go through val_as_double and im_dbl_to_i64, which is
           exactly f64 conversion plus i64.trunc_sat_f64_s (NaN -> 0, out of
           range saturates, otherwise truncates toward zero); the divisor is
           narrowed before the zero check, so 7 % 0.5 throws too.  i64.rem_s
           returns 0 for INT64_MIN % -1, matching the VM's explicit -1 arm. */
        if (r2 < 0 || r2 >= MIR_MAX_REGS || r3 < 0 || r3 >= MIR_MAX_REGS ||
            c->slot[r2] < 0 || c->slot[r3] < 0)
            return 1;
        if (in->dst < 0 || in->dst >= MIR_MAX_REGS) return 1;
        {
            int fa = (c->kind[r2] == MIR_K_FLOAT);
            int fb = (c->kind[r3] == MIR_K_FLOAT);
            int src2 = c->slot[r2], src3 = c->slot[r3];
            int dst_slot;
            if (c->kind[in->dst] == MIR_K_FLOAT) {
                g_kind_writes++;
                if (c->next_extra >= c->int_total) {
                    snprintf(g_err, sizeof(g_err),
                             "wasm mir: OP_MOD needs a new integer local for "
                             "register %d but none was reserved", in->dst);
                    return 3;
                }
                dst_slot = c->next_extra++;
                c->slot[in->dst] = dst_slot;
            } else {
                if (claim_slot(c, in->dst, MIR_K_INT, op)) return 3;
                dst_slot = c->slot[in->dst];
            }
            if (!fa && !fb) {
                bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)src3);
                bput(c->w, W_I64_EQZ);
                bput(c->w, W_IF); bput(c->w, 0x40);
                bput(c->w, W_I32_CONST); bleb_s(c->w, 1);
                bput(c->w, W_CALL); bleb_u(c->w, IMP_ERROR);
                bput(c->w, W_UNREACHABLE);
                bput(c->w, W_END);
                bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)src2);
                bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)src3);
                bput(c->w, W_I64_REM_S);
            } else {
                bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)src3);
                if (!fb) bput(c->w, W_F64_CONVERT_I64_S);
                bput(c->w, 0xFC); bleb_u(c->w, 6);
                bput(c->w, W_LOCAL_SET); bleb_u(c->w, 0);
                bput(c->w, W_LOCAL_GET); bleb_u(c->w, 0);
                bput(c->w, W_I64_EQZ);
                bput(c->w, W_IF); bput(c->w, 0x40);
                bput(c->w, W_I32_CONST); bleb_s(c->w, 1);
                bput(c->w, W_CALL); bleb_u(c->w, IMP_ERROR);
                bput(c->w, W_UNREACHABLE);
                bput(c->w, W_END);
                bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)src2);
                if (!fa) bput(c->w, W_F64_CONVERT_I64_S);
                bput(c->w, 0xFC); bleb_u(c->w, 6);
                bput(c->w, W_LOCAL_GET); bleb_u(c->w, 0);
                bput(c->w, W_I64_REM_S);
            }
            bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)dst_slot);
            c->kind[in->dst] = MIR_K_INT;
            c->kind_op[in->dst] = OP_MOD;
            return 0;
        }
    }
    case OP_CONCAT: {
        /* All-string chains allocate one buffer in linear memory.  The VM's
           all-string fast path marks the result heap-owned and NUL-terminates
           it; the packed (length << 32) | offset form already carries length
           separately, so the data region for the result needs no stored NUL
           and later string operations read exactly the bytes.  The bump global
           starts at the end of the static string data and grows the memory
           when the result crosses the current page boundary.  Non-string
           operands are refused; the VM's general path stringifies values and
           handles sets, neither of which this path models. */
        int dst = in->dst;
        int count = (int)ir_insn_r3(in);
        int first = r2;
        int dst_slot;
        if (count <= 0) {
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: OP_CONCAT with count %d is refused: this path "
                     "lowers only one or more string operands", count);
            return 3;
        }
        if (first < 0 || first >= MIR_MAX_REGS ||
            first + count > MIR_MAX_REGS) {
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: OP_CONCAT reads registers %d..%d outside the "
                     "register window", first, first + count - 1);
            return 3;
        }
        if (dst < 0 || dst >= MIR_MAX_REGS || c->slot[dst] < 0) return 1;
        for (int k = 0; k < count; k++) {
            int src = first + k;
            if (c->slot[src] < 0 || c->kind[src] != MIR_K_STRING) {
                snprintf(g_err, sizeof(g_err),
                         "wasm mir: OP_CONCAT reads non-string register %d "
                         "as operand %d; this path lowers only all-string "
                         "concatenation", src, k);
                return 3;
            }
        }
        if (c->kind[dst] == MIR_K_FLOAT) {
            g_kind_writes++;
            if (c->next_extra >= c->int_total) {
                snprintf(g_err, sizeof(g_err),
                         "wasm mir: OP_CONCAT needs a new string local for "
                         "register %d but none was reserved", dst);
                return 3;
            }
            dst_slot = c->next_extra++;
            c->slot[dst] = dst_slot;
        } else if (claim_slot(c, dst, MIR_K_STRING, op)) {
            return 3;
        } else {
            dst_slot = c->slot[dst];
        }
        if (count == 1) {
            bput(c->w, W_LOCAL_GET);
            bleb_u(c->w, (unsigned long)c->slot[first]);
            bput(c->w, W_LOCAL_SET);
            bleb_u(c->w, (unsigned long)dst_slot);
            c->kind[dst] = MIR_K_STRING;
            c->kind_op[dst] = OP_CONCAT;
            return 0;
        }
        {
            int t0 = c->int_total + 0;
            int t1 = c->int_total + 1;
            int t2 = c->int_total + 2;
            int t3 = c->int_total + 3;
            int t4 = c->int_total + 4;
            int t5 = c->int_total + 5;
            /* t0 = total length of every operand. */
            mir_push_i64(c, 0);
            bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)t0);
            for (int k = 0; k < count; k++) {
                int src = first + k;
                bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)c->slot[src]);
                mir_push_i64(c, 32);
                bput(c->w, W_I64_SHR_U);
                bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)t0);
                bput(c->w, W_I64_ADD);
                bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)t0);
            }
            /* t1 = old bump (the result offset), t2 = new bump. */
            bput(c->w, W_GLOBAL_GET); bleb_u(c->w, MIR_GLOBAL_BUMP);
            bput(c->w, W_I64_EXTEND_I32_U);
            bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)t1);
            bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)t1);
            bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)t0);
            bput(c->w, W_I64_ADD);
            bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)t2);
            /* Grow only when the result end is past the current memory size. */
            bput(c->w, W_MEMORY_SIZE); bleb_u(c->w, 0);
            bput(c->w, W_I64_EXTEND_I32_U);
            mir_push_i64(c, 16);
            bput(c->w, W_I64_SHL);
            bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)t3);
            bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)t2);
            bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)t3);
            bput(c->w, W_I64_GT_U);
            bput(c->w, W_IF); bput(c->w, 0x40);
            bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)t2);
            mir_push_i64(c, 65535);
            bput(c->w, W_I64_ADD);
            mir_push_i64(c, 16);
            bput(c->w, W_I64_SHR_U);
            bput(c->w, W_MEMORY_SIZE); bleb_u(c->w, 0);
            bput(c->w, W_I64_EXTEND_I32_U);
            bput(c->w, W_I64_SUB);
            bput(c->w, W_I32_WRAP_I64);
            bput(c->w, W_MEMORY_GROW); bleb_u(c->w, 0);
            bput(c->w, W_I32_CONST); bleb_s(c->w, -1);
            bput(c->w, W_I32_EQ);
            bput(c->w, W_IF); bput(c->w, 0x40);
            bput(c->w, W_UNREACHABLE);
            bput(c->w, W_END);
            bput(c->w, W_END);
            bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)t2);
            bput(c->w, W_I32_WRAP_I64);
            bput(c->w, W_GLOBAL_SET); bleb_u(c->w, MIR_GLOBAL_BUMP);
            /* t4 = running destination pointer. */
            bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)t1);
            bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)t4);
            for (int k = 0; k < count; k++) {
                int src = first + k;
                /* t2 = packed operand, t5 = source pointer, t2 = length. */
                bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)c->slot[src]);
                bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)t2);
                bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)t2);
                mir_push_i64(c, 0xFFFFFFFFLL);
                bput(c->w, W_I64_AND);
                bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)t5);
                bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)t2);
                mir_push_i64(c, 32);
                bput(c->w, W_I64_SHR_U);
                bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)t2);
                mir_push_i64(c, 0);
                bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)t3);
                bput(c->w, W_BLOCK); bput(c->w, 0x40);
                bput(c->w, W_LOOP); bput(c->w, 0x40);
                bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)t3);
                bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)t2);
                bput(c->w, W_I64_GE_U);
                bput(c->w, W_BR_IF); bleb_u(c->w, 1);
                bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)t4);
                bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)t3);
                bput(c->w, W_I64_ADD);
                bput(c->w, W_I32_WRAP_I64);
                bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)t5);
                bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)t3);
                bput(c->w, W_I64_ADD);
                bput(c->w, W_I32_WRAP_I64);
                bput(c->w, W_I32_LOAD8_U); bleb_u(c->w, 0); bleb_u(c->w, 0);
                bput(c->w, W_I32_STORE8); bleb_u(c->w, 0); bleb_u(c->w, 0);
                bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)t3);
                mir_push_i64(c, 1);
                bput(c->w, W_I64_ADD);
                bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)t3);
                bput(c->w, W_BR); bleb_u(c->w, 0);
                bput(c->w, W_END);
                bput(c->w, W_END);
                bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)t4);
                bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)t2);
                bput(c->w, W_I64_ADD);
                bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)t4);
            }
            bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)t0);
            mir_push_i64(c, 32);
            bput(c->w, W_I64_SHL);
            bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)t1);
            bput(c->w, W_I64_OR);
            bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)dst_slot);
            c->kind[dst] = MIR_K_STRING;
            c->kind_op[dst] = OP_CONCAT;
            return 0;
        }
    }
    case OP_INDEX_GET: {
        /* The VM returns a one-byte string for an in-range index and nil for
           an out-of-range one, so a string-or-nil result is a runtime tag this
           path does not have.  Lower the provable subset only: a straight-line
           function, a string literal as the object, and a constant integer
           index proven to be in range.  The slice points into the module's
           static string bytes with its one-byte length already packed; no
           allocation or copy is needed. */
        int obj = r2, idxreg = r3, dst = in->dst;
        int sidx, idx, slen;
        int wobj, widx;
        int dst_slot;
        unsigned long off = 0;
        long long packed;
        if (c->jump_target_count != 0) {
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: OP_INDEX_GET in a function with control flow is "
                     "refused: this path only lowers straight-line literal "
                     "string indexing");
            return 3;
        }
        if (obj < 0 || obj >= MIR_MAX_REGS || c->slot[obj] < 0 ||
            idxreg < 0 || idxreg >= MIR_MAX_REGS || c->slot[idxreg] < 0 ||
            dst < 0 || dst >= MIR_MAX_REGS || c->slot[dst] < 0)
            return 1;
        if (c->kind[obj] != MIR_K_STRING) {
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: OP_INDEX_GET reads %s register %d as the object; "
                     "this path lowers only a packed string object",
                     mir_kind_name(c->kind[obj]), obj);
            return 3;
        }
        if (c->kind[idxreg] != MIR_K_INT) {
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: OP_INDEX_GET index register %d is %s; this path "
                     "lowers only an integer index",
                     idxreg, mir_kind_name(c->kind[idxreg]));
            return 3;
        }
        sidx = mir_string_literal_index(c->fn, c->ip, obj);
        if (sidx < 0) {
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: OP_INDEX_GET base register %d is written by %s, "
                     "not a string literal; this path needs a literal string "
                     "object",
                     obj, c->kind_op[obj] ? vm_opcode_name(c->kind_op[obj]) : "nothing");
            return 3;
        }
        if (!mir_int_constant(c->fn, c->ip, idxreg, &idx)) {
            wobj = mir_last_result_writer(c->fn, c->ip, idxreg);
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: OP_INDEX_GET index register %d is written by %s, "
                     "not a constant integer; this path needs a constant index",
                     idxreg, wobj >= 0 ? vm_opcode_name(c->fn->insns[wobj].op) : "nothing");
            return 3;
        }
        if (sidx >= c->m->nkstr || !c->m->kstr ||
            mir_string_offset(c->m, sidx, &off) != 0) {
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: OP_INDEX_GET names string literal %d but this "
                     "module has no materialised bytes for it", sidx);
            return 3;
        }
        slen = c->m->kstr[sidx].length - 1;
        if (slen < 0) {
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: OP_INDEX_GET names string literal %d with an "
                     "invalid materialised length", sidx);
            return 3;
        }
        if (idx < 0) idx += slen;
        if (idx < 0 || idx >= slen) {
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: OP_INDEX_GET index %d is outside string literal "
                     "length %d; the VM would return nil and this path has no "
                     "string-or-nil result",
                     idx, slen);
            return 3;
        }
        packed = (long long)(((unsigned long long)1U << 32) |
                             (unsigned int)(off + (unsigned long)idx));
        if (c->kind[dst] == MIR_K_FLOAT) {
            g_kind_writes++;
            if (c->next_extra >= c->int_total) {
                snprintf(g_err, sizeof(g_err),
                         "wasm mir: OP_INDEX_GET needs a new string local for "
                         "register %d but none was reserved", dst);
                return 3;
            }
            dst_slot = c->next_extra++;
            c->slot[dst] = dst_slot;
        } else if (claim_slot(c, dst, MIR_K_STRING, op)) {
            return 3;
        } else {
            dst_slot = c->slot[dst];
        }
        mir_push_i64(c, packed);
        bput(c->w, W_LOCAL_SET); bleb_u(c->w, (unsigned long)dst_slot);
        c->kind[dst] = MIR_K_STRING;
        c->kind_op[dst] = OP_INDEX_GET;
        return 0;
    }
    case OP_SAY: {
        /* SAY carries its operand in r1 -- the dump shows r1=1, r2=0 -- so the
           register is dst and not a source.  The printer follows that register's
           KIND, which the opcode that wrote it decided, not a table beside the
           emitter.  SAY of a register nothing has written is a refusal, not a
           silent zero. */
        int reg = in->dst;
        if (reg < 0 || reg >= MIR_MAX_REGS || c->slot[reg] < 0) return 1;
        bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)c->slot[reg]);
        /* Imports occupy the low function indices, so `call 0` is
           im_print_int and not "the first local function".  The four printers
           are declared in this order, and the mapping is spelled out here
           instead of inferred from a counter. */
        if (c->kind[reg] == MIR_K_STRING ||
            c->kind[reg] == MIR_K_ARRAY ||
            c->kind[reg] == MIR_K_DICT) {
            /* A string value is packed into one i64: the low 32 bits are its
               offset in the module's data segment and the high 32 bits are its
               length without the NUL terminator that the pool stores. */
            bput(c->w, W_I32_WRAP_I64);
            bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)c->slot[reg]);
            mir_push_i64(c, 32);
            bput(c->w, W_I64_SHR_U);
            bput(c->w, W_I32_WRAP_I64);
            bput(c->w, W_CALL);
            bleb_u(c->w, MIR_IMP_PRINT_STRING);
            return 0;
        }
        if (c->kind[reg] == MIR_K_BOOL) {
            /* im_print_bool takes i32 and a register is an i64 slot, so the
               value is narrowed at the call rather than stored as i32 -- the
               slot keeps one type for the whole body. */
            bput(c->w, W_I32_WRAP_I64);
        }
        bput(c->w, W_CALL);
        bleb_u(c->w, c->kind[reg] == MIR_K_FLOAT ? 1 :
                    (c->kind[reg] == MIR_K_BOOL ? 2 :
                     (c->kind[reg] == MIR_K_NIL ? 3 : 0)));
        return 0;
    }
    case OP_HALT:
        bput(c->w, W_RETURN);
        return 2;
    case OP_STOP:
        /* The interpreter's arm is the same two statements as OP_HALT
           (`t->running = false; continue;`).  In the single straight-line
           main function this path accepts, stopping the running thread and
           ending the program are the same event, so returning from the
           exported run function ends it before anything after the stop.
           If CALL_FUNC or thread lowering is added later, OP_STOP in a
           callee must unwind the whole program instead of returning to its
           caller. */
        bput(c->w, W_RETURN);
        return 2;
    case OP_JUMP: {
        /* Forward-only, validated before Pass A: the target's block is open at
           this instruction, and the depth is the number of inner blocks whose
           ends lie between here and the target.  A branch to the end of a
           plain `block` discards no values because every instruction leaves the
           wasm operand stack empty. */
        bput(c->w, W_BR);
        bleb_u(c->w, (unsigned long)mir_branch_depth(c, r2));
        return 0;
    }
    case OP_JUMP_IF_FALSE:
    case OP_JUMP_IF_TRUE: {
        int cond = in->dst;
        if (cond < 0 || cond >= MIR_MAX_REGS || c->slot[cond] < 0) return 1;
        if (c->kind[cond] == MIR_K_STRING) {
            /* vm_truthy returns 1 for every string, so the branch condition is
               a constant and the packed value need not be decoded here. */
            bput(c->w, W_I32_CONST);
            bleb_s(c->w, op == OP_JUMP_IF_TRUE ? 1 : 0);
        } else if (c->kind[cond] == MIR_K_FLOAT) {
            bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)c->slot[cond]);
            mir_push_f64(c, 0.0);
            /* f64.eq turns 0.0 and -0.0 into true and NaN into false, which is
               exactly `!vm_truthy`: JUMP_IF_FALSE branches on it directly, and
               JUMP_IF_TRUE branches on the inequality (NaN is truthy). */
            bput(c->w, op == OP_JUMP_IF_FALSE ? W_F64_EQ : W_F64_NE);
        } else {
            bput(c->w, W_LOCAL_GET); bleb_u(c->w, (unsigned long)c->slot[cond]);
            /* An i64 local (int or bool; bool is stored as 0/1) is falsy iff 0.
               i64.eqz gives the JUMP_IF_FALSE condition; JUMP_IF_TRUE negates
               the i32 result. */
            bput(c->w, W_I64_EQZ);
            if (op == OP_JUMP_IF_TRUE) bput(c->w, W_I32_EQZ);
        }
        bput(c->w, W_BR_IF);
        bleb_u(c->w, (unsigned long)mir_branch_depth(c, r2));
        return 0;
    }
    case OP_RETURN:
        /* Only the root function's return is lowered.  At the root the VM
           records the value in t->result and stops the run; the CLI never
           prints that value or maps it to an exit code, so the void wasm
           return matches.  A callee's return value would have to travel to
           its caller, and this path lowers no call (OP_CALL_FUNC is outside
           the subset), so a callee return is refused instead of silently
           dropping its value.  The instruction is not a terminator for the
           emitter: code after it is still emitted for the other paths of an
           enclosing conditional and for jump targets. */
        if (c->fn->id != 0) {
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: OP_RETURN in function %d is refused; only the "
                     "root function's return is lowered (callee return values "
                     "need CALL_FUNC, which this path does not support)",
                     c->fn->id);
            return 3;
        }
        bput(c->w, W_RETURN);
        return 0;
    case OP_DECLARE: {
        /* OP_DECLARE sets a resource ceiling.  The VM enforces every kind:
           mem/time/inst at execution checkpoints, threads on thread start,
           vram in gui_mod.  This route supports none of those operations and
           does not reproduce a ceiling, so a positive value is refused by
           name.  The VM only engages a ceiling when its value is positive;
           a non-positive value disables it and is therefore a no-op. */
        int kind = in->dst;
        int fidx = r2;
        double dv;
        if (kind < 0 || kind > 4) {
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: OP_DECLARE has unknown declaration kind %d", kind);
            return 3;
        }
        if (fidx < 0 || fidx >= c->m->nkfloat) {
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: OP_DECLARE float pool index %d is out of range (count=%d)",
                     fidx, c->m->nkfloat);
            return 3;
        }
        dv = c->m->kfloat[fidx];
        if (dv > 0.0) {
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: OP_DECLARE kind %d = %.17g sets a ceiling this path "
                     "cannot reproduce", kind, dv);
            return 3;
        }
        return 0;
    }
    case OP_YIELD: {
        /* The VM's OP_YIELD only cooperatively yields when the executing
           thread is a task; on the root thread it is a no-op.  This path
           lowers no thread-start instruction, so a module that reaches
           OP_YIELD executes on the non-task root where the VM treats it
           as a no-op.  Programs that start a thread are refused earlier at
           OP_THREAD_START. */
        return 0;
    }
    case OP_WAIT: {
        /* OP_WAIT carries its duration in r1, not a result.  The VM computes
           ms = (int)(seconds * 1000); ms == 0 skips every wait branch and
           only calls sleep_ms(0), so a duration that is definitely integer
           zero is a no-op on this path.  A positive duration would need a
           real sleep, and a negative one is turned into a huge unsigned
           sleep by the platform shim, so both are refused by name rather
           than approximated. */
        int reg = in->dst;
        int seconds;
        if (reg < 0 || reg >= MIR_MAX_REGS || c->slot[reg] < 0) {
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: OP_WAIT duration register %d is not a mapped "
                     "local", reg);
            return 3;
        }
        if (!mir_int_constant(c->fn, c->ip, reg, &seconds)) {
            int w = mir_last_result_writer(c->fn, c->ip, reg);
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: OP_WAIT duration register %d is written by %s, "
                     "not a constant integer; this path only lowers a wait of "
                     "integer zero",
                     reg, w >= 0 ? vm_opcode_name(c->fn->insns[w].op) : "nothing");
            return 3;
        }
        if (seconds != 0) {
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: OP_WAIT duration %lld ms is not a no-op; this "
                     "path only lowers a wait of integer zero",
                     (long long)seconds * 1000);
            return 3;
        }
        return 0;
    }
    case OP_RECORD: {
        /* VM L_RECORD handles two forms.  The script-global form writes
           record metadata (and may read a loaded record), so it is refused.
           The gidx == -1 form only stores the default persistence store in
           vm->record_default_store; the tracked tree has no reader today
           (see git grep record_default_store), so accepting it as a no-op
           preserves every currently observable result. */
        if (in->dst != -1) {
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: OP_RECORD names script global %d; this path "
                     "only accepts the unobservable record default store",
                     in->dst);
            return 3;
        }
        return 0;
    }
    default:
        return 1;
    }
}

/* The opcodes this path has a body for, as one NUL-terminated string.  The tool
   reads it from here instead of restating the list in its own file: two copies
   of "what can this lowering emit" is the defect this batch is about. */
static const char *kMirCases =
    "OP_LOADK_INT,OP_LOADK_BOOL,OP_LOADK_FLOAT,OP_LOADK_I64,OP_LOADK_STRING,OP_MOV,OP_NEG,OP_NOT,OP_EQ,OP_NEQ,OP_EQK,OP_NEQK,OP_LT,OP_GT,OP_LE,OP_GE,OP_AND,OP_OR,OP_ADD,OP_SUB,OP_MUL,OP_DIV,OP_MOD,OP_LOAD_GLOBAL,OP_STORE_GLOBAL,OP_IS_NIL,OP_JUMP,OP_JUMP_IF_FALSE,OP_JUMP_IF_TRUE,OP_SAY,OP_CONCAT,OP_INDEX_GET,OP_STOP,OP_RETURN,OP_MIN,OP_MAX,OP_NEW_ARRAY,OP_NEW_DICT,OP_HALT,OP_DECLARE,OP_IN,OP_YIELD,OP_WAIT,OP_RECORD";

const char *wasm_mir_cases(void) { return kMirCases; }

int wasm_mir_kind_writes(void) { return g_kind_writes; }
int wasm_mir_kind_conflicts(void) { return g_kind_conflicts; }
int wasm_mir_type_checks(void) { return g_type_checks; }
int wasm_mir_type_conflicts(void) { return g_type_conflicts; }

int wasm_mir_case_count(void) {
    int n = 1;
    for (const char *p = kMirCases; *p; p++) if (*p == ',') n++;
    return n;
}
/* The module this path writes: the printers the host already provides, one
   function per IrFunc, memory, the three ABI probes, and the `inimerse_run`
   export.  Smaller than the AST path's module on purpose -- a consumer that
   reused the whole other module writer would be a second call site, not a
   second implementation. */
int wasm_compile_mir(const IrModule *m, const char *output_path) {
    Buf mod = {0};
    Buf bodies = {0};
    Buf s = {0};
    int nfuncs;
    unsigned long str_total = 0, mem_pages = 1;
    int need_container_data = 0;
    unsigned long array_off = 0, dict_off = 3;
    FILE *f;

    g_err[0] = 0;
    g_kind_writes = g_kind_conflicts = 0;
    g_type_checks = g_type_conflicts = 0;
    if (!m || m->nfuncs <= 0) {
        snprintf(g_err, sizeof(g_err), "wasm mir: empty module");
        return -1;
    }
    if (m->nkstr > 0) {
        if (!m->kstr) {
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: string pool has no byte view");
            return -1;
        }
        for (int i = 0; i < m->nkstr; i++) {
            if (!m->kstr[i].start || m->kstr[i].length <= 0) {
                snprintf(g_err, sizeof(g_err),
                         "wasm mir: string pool entry %d has no bytes", i);
                return -1;
            }
            if (str_total > 0xFFFFFFFFUL - (unsigned long)m->kstr[i].length) {
                snprintf(g_err, sizeof(g_err),
                         "wasm mir: string pool exceeds 4 GiB");
                return -1;
            }
            str_total += (unsigned long)m->kstr[i].length;
        }
        mem_pages = (str_total + 65535UL) / 65536UL;
        if (mem_pages > 65536UL) {
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: string data needs too many pages");
            return -1;
        }
    }
    for (int fi = 0; fi < m->nfuncs; fi++) {
        const IrFunc *fn = &m->funcs[fi];
        for (int i = 0; i < fn->ninsns; i++) {
            int op = fn->insns[i].op;
            if (op == OP_NEW_ARRAY || op == OP_NEW_DICT) {
                need_container_data = 1;
                break;
            }
        }
    }
    array_off = str_total;
    dict_off = str_total + 3;
    if (need_container_data) {
        if (str_total > 0xFFFFFFFFUL - 6UL) {
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: container literals exceed the 4 GiB data limit");
            return -1;
        }
        str_total += 6;
        mem_pages = (str_total + 65535UL) / 65536UL;
        if (mem_pages == 0) mem_pages = 1;
        if (mem_pages > 65536UL) {
            snprintf(g_err, sizeof(g_err),
                     "wasm mir: string data needs too many pages");
            return -1;
        }
    }
    nfuncs = m->nfuncs;
    if (nfuncs > 256) {
        snprintf(g_err, sizeof(g_err), "wasm mir: too many functions (max 256)");
        return -1;
    }

    for (int fi = 0; fi < nfuncs; fi++) {
        const IrFunc *fn = &m->funcs[fi];
        MirCtx c;
        Buf code = {0};
        int n_int = 0, n_flt = 0;
        int extra_int = 0;
        int assigned[MIR_MAX_REGS];
        int terminated = 0;
        int *targets = NULL;
        int ntargets = 0;

        memset(assigned, 0, sizeof(assigned));

        memset(&c, 0, sizeof(c));
        c.m = m; c.fn = fn; c.w = &code;
        c.array_off = array_off;
        c.dict_off = dict_off;
        for (int i = 0; i < MIR_MAX_REGS; i++) { c.slot[i] = -1; c.kind[i] = MIR_K_INT; }

        /* Collect and validate forward jump targets before Pass A touches the
           registers.  Only forward jumps inside this body are in scope: the VM
           already rejects a target at or after the code count, and a backward
           target is a loop this straight-line lowering cannot express. */
        for (int i = 0; i < fn->ninsns; i++) {
            const IrInsn *in = &fn->insns[i];
            int op = in->op;
            int target;
            if (op != OP_JUMP && op != OP_JUMP_IF_FALSE && op != OP_JUMP_IF_TRUE)
                continue;
            target = (int)ir_insn_r2(in);
            if (target <= i || target >= fn->ninsns) {
                snprintf(g_err, sizeof(g_err),
                         "wasm mir: %s at instruction %d targets %d; this path "
                         "lowers only forward jumps to another instruction in "
                         "the same body (target must be > %d and < %d)",
                         vm_opcode_name(op), i, target, i, fn->ninsns);
                free(code.b); free(bodies.b); free(s.b); free(mod.b);
                free(targets);
                return -1;
            }
            {
                int seen = 0;
                for (int k = 0; k < ntargets; k++)
                    if (targets[k] == target) { seen = 1; break; }
                if (!seen) {
                    int *grown = (int *)realloc(targets,
                                                (size_t)(ntargets + 1) * sizeof(int));
                    if (!grown) {
                        snprintf(g_err, sizeof(g_err),
                                 "wasm mir: out of memory reading jump targets");
                        free(code.b); free(bodies.b); free(s.b); free(mod.b);
                        free(targets);
                        return -1;
                    }
                    targets = grown;
                    targets[ntargets++] = target;
                }
            }
        }
        for (int a = 1; a < ntargets; a++) {
            int v = targets[a], b = a - 1;
            while (b >= 0 && targets[b] > v) {
                targets[b + 1] = targets[b];
                b--;
            }
            targets[b + 1] = v;
        }
        /* A terminator ends the emitted body.  A jump target beyond one would
           point at code this lowering deliberately does not write. */
        if (ntargets > 0) {
            for (int i = 0; i < fn->ninsns; i++) {
                if (fn->insns[i].op != OP_HALT && fn->insns[i].op != OP_STOP)
                    continue;
                if (targets[ntargets - 1] > i) {
                    snprintf(g_err, sizeof(g_err),
                             "wasm mir: jump target %d lies after %s at "
                             "instruction %d; this path does not lower code "
                             "past a terminating instruction",
                             targets[ntargets - 1],
                             vm_opcode_name(fn->insns[i].op), i);
                    free(code.b); free(bodies.b); free(s.b); free(mod.b);
                    free(targets);
                    return -1;
                }
                break;
            }
        }
        c.jump_targets = targets;
        c.jump_target_count = ntargets;

        /* Collect each script global a store names, in first-appearance order.
           The mapped locals are allocated after the register and concat
           temporaries, once their count is known. */
        for (int i = 0; i < fn->ninsns; i++) {
            const IrInsn *in = &fn->insns[i];
            int g;
            if (in->op != OP_STORE_GLOBAL) continue;
            g = in->dst;
            if (mir_global_lookup(&c, g) >= 0) continue;
            if (c.n_globals >= MIR_MAX_GLOBALS) {
                snprintf(g_err, sizeof(g_err),
                         "wasm mir: too many script globals for this path (max %d)",
                         MIR_MAX_GLOBALS);
                free(code.b); free(bodies.b); free(s.b); free(mod.b);
                free(targets);
                return -1;
            }
            c.global_index[c.n_globals++] = g;
        }

        /* Pass A: decide each register's kind from the opcode that writes it,
           then hand out local indices -- i64 locals first, f64 locals after,
           because wasm locals are grouped by type and a register's index has
           to be settled before any body byte is written.  The kind is also
           what SAY reads to pick a printer, so there is no second table. */
        for (int i = 0; i < fn->ninsns; i++) {
            const IrInsn *in = &fn->insns[i];
            int d = in->dst;
            if (in->op == OP_JUMP || in->op == OP_JUMP_IF_FALSE ||
                in->op == OP_JUMP_IF_TRUE || in->op == OP_STORE_GLOBAL ||
                in->op == OP_DECLARE || in->op == OP_YIELD ||
                in->op == OP_WAIT || in->op == OP_RECORD)
                continue;
            if (d < 0 || d >= MIR_MAX_REGS) continue;
            if (assigned[d]) continue;
            switch (in->op) {
            case OP_LOADK_FLOAT: c.kind[d] = MIR_K_FLOAT; break;
            case OP_LOADK_BOOL:  c.kind[d] = MIR_K_BOOL;  break;
            case OP_LOADK_STRING: c.kind[d] = MIR_K_STRING; break;
            case OP_CONCAT:      c.kind[d] = MIR_K_STRING; break;
            case OP_INDEX_GET:   c.kind[d] = MIR_K_STRING; break;
            case OP_LOAD_GLOBAL: c.kind[d] = (ir_insn_r2(in) == -1)
                                                ? MIR_K_NIL : MIR_K_INT;
                                  break;
            case OP_NOT:         c.kind[d] = MIR_K_BOOL;  break;
            case OP_EQ: case OP_NEQ:
            case OP_EQK: case OP_NEQK:
            case OP_LT: case OP_GT: case OP_LE: case OP_GE:
            case OP_AND: case OP_OR: case OP_IS_NIL: case OP_IN:
                                 c.kind[d] = MIR_K_BOOL;  break;
            case OP_MIN: case OP_MAX:
                                 c.kind[d] = MIR_K_NIL;   break;
            case OP_NEW_ARRAY:   c.kind[d] = MIR_K_ARRAY; break;
            case OP_NEW_DICT:    c.kind[d] = MIR_K_DICT;  break;
            case OP_MOV: {
                int s = (int)ir_insn_r2(in);
                c.kind[d] = (s >= 0 && s < MIR_MAX_REGS) ? c.kind[s]
                                                         : MIR_K_INT;
                break;
            }
            case OP_DIV: {
                int a = (int)ir_insn_r2(in);
                int b = (int)ir_insn_r3(in);
                int both_float = a >= 0 && a < MIR_MAX_REGS &&
                                 b >= 0 && b < MIR_MAX_REGS &&
                                 c.kind[a] == MIR_K_FLOAT &&
                                 c.kind[b] == MIR_K_FLOAT;
                c.kind[d] = both_float ? MIR_K_FLOAT : MIR_K_INT; /* refused forms never emit */
                break;
            }
            case OP_FLOOR_DIV: {
                int a = (int)ir_insn_r2(in);
                int b = (int)ir_insn_r3(in);
                int both_float = a >= 0 && a < MIR_MAX_REGS &&
                                 b >= 0 && b < MIR_MAX_REGS &&
                                 c.kind[a] == MIR_K_FLOAT &&
                                 c.kind[b] == MIR_K_FLOAT;
                c.kind[d] = both_float ? MIR_K_FLOAT : MIR_K_INT; /* refused forms never emit */
                break;
            }
            default:             c.kind[d] = MIR_K_INT;   break;
            }
            /* Cross-check, never precedence: if the builder labelled this
               instruction's result, the label and the opcode have to agree.  A
               fallback order would let a wrong builder outvote a correct
               derivation, which is the shape this batch exists to remove --
               and it would make a disagreement agent silently green. */
            if (in->type != IR_T_UNKNOWN) {
                int labelled_float = (in->type == IR_T_FLOAT);
                g_type_checks++;
                if (labelled_float != (c.kind[d] == MIR_K_FLOAT)) {
                    g_type_conflicts++;
                    snprintf(g_err, sizeof(g_err),
                             "wasm mir: %s writes register %d as %s, but the "
                             "builder labelled the instruction %s; the derived kind and "
                             "the declared type cannot both be true",
                             vm_opcode_name(in->op), d, c.kind[d] == MIR_K_FLOAT ? "float" : "integer",
                             labelled_float ? "float" : "integer");
                    free(code.b); free(bodies.b); free(s.b); free(mod.b);
                    free(targets);
                    return -1;
                }
            }
            c.kind_op[d] = in->op;
            /* This loop is where a register's kind is decided, and it stops
               after the first write: `assigned` sends later writes away without
               looking at them.  That is reachable and wanted -- the kind has to
               be settled before local indices are handed out -- and it is why
               the second, disagreeing write is caught in Pass B by claim_slot,
               which sees every write instead of only the first one.  A duplicate
               of this switch used to sit right here and refuse when its answer
               disagreed with the one above; the two were textually identical and
               this loop visits a register once, so that refusal never fired for
               any program. */
            assigned[d] = 1;
            if (c.kind[d] == MIR_K_FLOAT)
                n_flt++;
            else
                n_int++;
        }
        /* A bool-result instruction that overwrites a register already holding
           a float cannot store its bool into the f64 local.  Reserve one extra
           i64 local per such register; the first such instruction on that
           register consumes it and later ones reuse the bool local.  Pass B
           performs the same transition in the same order, so the slot count is
           exact. */
        {
            int boolized[MIR_MAX_REGS];
            int scan_bool[MIR_MAX_REGS];
            int scan_string[MIR_MAX_REGS];
            memset(boolized, 0, sizeof(boolized));
            for (int r = 0; r < MIR_MAX_REGS; r++) {
                scan_bool[r] = (c.kind[r] == MIR_K_BOOL);
                scan_string[r] = (c.kind[r] == MIR_K_STRING);
            }
            for (int i = 0; i < fn->ninsns; i++) {
                const IrInsn *in = &fn->insns[i];
                int d = in->dst;
                int s = (int)ir_insn_r2(in);
                if (in->op == OP_JUMP || in->op == OP_JUMP_IF_FALSE ||
                    in->op == OP_JUMP_IF_TRUE || in->op == OP_STORE_GLOBAL)
                    continue;
                int writes_bool = op_writes_bool(in->op) ||
                    (in->op == OP_MOV && s >= 0 && s < MIR_MAX_REGS &&
                     scan_bool[s]);
                int writes_int = (in->op == OP_MOD) ||
                    (in->op == OP_LOAD_GLOBAL && s != -1);
                int minmax_nil = (in->op == OP_MIN || in->op == OP_MAX);
                int writes_nil = (in->op == OP_LOAD_GLOBAL && s == -1) ||
                                 minmax_nil;
                int writes_string = (in->op == OP_LOADK_STRING) ||
                    (in->op == OP_CONCAT) ||
                    (in->op == OP_INDEX_GET) ||
                    (in->op == OP_MOV && s >= 0 && s < MIR_MAX_REGS &&
                     scan_string[s]);
                if ((writes_bool || writes_int || writes_string || minmax_nil) &&
                    d >= 0 && d < MIR_MAX_REGS &&
                    assigned[d] && c.kind[d] == MIR_K_FLOAT && !boolized[d]) {
                    extra_int++;
                    boolized[d] = 1;
                }
                if (d >= 0 && d < MIR_MAX_REGS) {
                    if (in->op == OP_MOV) {
                        if (s >= 0 && s < MIR_MAX_REGS) {
                            scan_bool[d] = scan_bool[s];
                            scan_string[d] = scan_string[s];
                        }
                    } else if (writes_int || writes_nil) {
                        scan_bool[d] = 0;
                        scan_string[d] = 0;
                    } else if (writes_bool) {
                        scan_bool[d] = 1;
                        scan_string[d] = 0;
                    } else if (writes_string) {
                        scan_bool[d] = 0;
                        scan_string[d] = 1;
                    }
                }
            }
        }
        /* Resolve: i64 group starts at local 1 (local 0 is the i64 scratch this
           module's ABI already declares), the f64 group after it. */
        {
            int ii = 1;
            int ff = 1 + n_int + extra_int + MIR_CONCAT_TEMPS + c.n_globals;
            c.global_base = 1 + n_int + extra_int + MIR_CONCAT_TEMPS;
            for (int r = 0; r < MIR_MAX_REGS; r++) {
                if (!assigned[r]) { c.slot[r] = -1; continue; }
                if (c.kind[r] == MIR_K_FLOAT) c.slot[r] = ff++;
                else                          c.slot[r] = ii++;
            }
            for (int g = 0; g < c.n_globals; g++)
                c.global_slot[g] = c.global_base + g;
            c.n_int = n_int;
            c.next_extra = 1 + n_int;
            c.int_total = 1 + n_int + extra_int;
        }

        /* Pass B: emit. */
        /* Every forward target gets a block whose end is that target.  Opening
           outermost (largest target) to innermost (smallest) makes a branch's
           depth the count of still-open blocks that end before the target. */
        for (int k = ntargets - 1; k >= 0; k--) {
            bput(&code, W_BLOCK);
            bput(&code, 0x40);
        }
        {
            int next_target = 0;
        for (int i = 0; i < fn->ninsns && !terminated; i++) {
            while (next_target < ntargets && targets[next_target] == i) {
                bput(&code, W_END);
                next_target++;
            }
            c.ip = i;
            int rc = mir_emit_one(&c, &fn->insns[i]);
            if (rc == 1) {
                snprintf(g_err, sizeof(g_err),
                         "wasm mir: opcode %d is outside this path's subset (covered: %s)",
                         (int)fn->insns[i].op, kMirCases);
                free(code.b); free(bodies.b); free(s.b); free(mod.b);
                free(targets);
                return -1;
            }
            if (rc == 3) {
                /* The emitter wrote the reason itself.  Overwriting it with the
                   subset message would say "outside the subset" about an opcode
                   that IS in the subset -- what has no instruction is the
                   operand-kind pair, and that is the sentence worth reading. */
                free(code.b); free(bodies.b); free(s.b); free(mod.b);
                free(targets);
                return -1;
            }
            if (rc == 2) terminated = 1;
        }
        while (next_target < ntargets) {
            bput(&code, W_END);
            next_target++;
        }
        }
        /* Every body ends with END: RETURN leaves the frame, it does not close
           the function body in the binary format. */
        bput(&code, W_END);

        {
            Buf b = {0};
            /* Local 0 is the i64 scratch, so a body that uses k i64 registers
               declares k + 1 i64 locals: slots run 1..k.  Declaring exactly k
               leaves the last slot one past the window (the decoder refused it
               as "invalid local index"). */
            int ngroups = (n_int + extra_int + 1 + MIR_CONCAT_TEMPS +
                           c.n_globals > 0) + (n_flt > 0);
            bleb_u(&b, (unsigned long)ngroups);
            /* Declaration order IS the local index order: i64 locals
               0..n_int+extra_int, then the OP_CONCAT constants 0..MIR_CONCAT_TEMPS-1,
               then f64 locals -- which is exactly how the slot resolver numbered them. */
            bleb_u(&b, (unsigned long)(n_int + extra_int + 1 + MIR_CONCAT_TEMPS +
                                       c.n_globals));
            bput(&b, 0x7E);
            if (n_flt > 0) { bleb_u(&b, (unsigned long)n_flt); bput(&b, 0x7C); }
            for (size_t k = 0; k < code.n; k++) bput(&b, code.b[k]);
            bleb_u(&bodies, (unsigned long)b.n);
            for (size_t k = 0; k < b.n; k++) bput(&bodies, b.b[k]);
            free(b.b);
        }
        free(code.b);
        free(targets);
    }

    bput(&mod, 0x00); bput(&mod, 'a'); bput(&mod, 's'); bput(&mod, 'm');
    bput(&mod, 1); bput(&mod, 0); bput(&mod, 0); bput(&mod, 0);

    bleb_u(&s, 6);
    bput(&s, 0x60); bleb_u(&s, 1); bleb_u(&s, 0x7E); bleb_u(&s, 0);
    bput(&s, 0x60); bleb_u(&s, 1); bleb_u(&s, 0x7C); bleb_u(&s, 0);
    bput(&s, 0x60); bleb_u(&s, 1); bleb_u(&s, 0x7F); bleb_u(&s, 0);
    bput(&s, 0x60); bleb_u(&s, 0);    bleb_u(&s, 0);
    bput(&s, 0x60); bleb_u(&s, 0);    bleb_u(&s, 1); bleb_u(&s, 0x7F);
    bput(&s, 0x60); bleb_u(&s, 2); bleb_u(&s, 0x7F); bleb_u(&s, 0x7F); bleb_u(&s, 0);
    bput(&mod, 1); bleb_u(&mod, (unsigned long)s.n);
    for (size_t i = 0; i < s.n; i++) bput(&mod, s.b[i]);
    s.n = 0;

    bleb_u(&s, MIR_IMPORTS);
    bword(&s, "env"); bword(&s, "im_print_int");   bput(&s, 0x00); bleb_u(&s, 0);
    bword(&s, "env"); bword(&s, "im_print_float"); bput(&s, 0x00); bleb_u(&s, 1);
    bword(&s, "env"); bword(&s, "im_print_bool");  bput(&s, 0x00); bleb_u(&s, 2);
    bword(&s, "env"); bword(&s, "im_print_nil");   bput(&s, 0x00); bleb_u(&s, 3);
    bword(&s, "env"); bword(&s, "im_error");       bput(&s, 0x00); bleb_u(&s, 4);
    bword(&s, "env"); bword(&s, "im_print_string"); bput(&s, 0x00); bleb_u(&s, 5);
    bput(&mod, 2); bleb_u(&mod, (unsigned long)s.n);
    for (size_t i = 0; i < s.n; i++) bput(&mod, s.b[i]);
    s.n = 0;

    bleb_u(&s, (unsigned long)(nfuncs + 3));
    for (int i = 0; i < nfuncs; i++) bleb_u(&s, 3);
    bleb_u(&s, 4); bleb_u(&s, 4); bleb_u(&s, 4);
    bput(&mod, 3); bleb_u(&mod, (unsigned long)s.n);
    for (size_t i = 0; i < s.n; i++) bput(&mod, s.b[i]);
    s.n = 0;

    bleb_u(&s, 1); bput(&s, 0x00); bleb_u(&s, mem_pages);
    bput(&mod, 5); bleb_u(&mod, (unsigned long)s.n);
    for (size_t i = 0; i < s.n; i++) bput(&mod, s.b[i]);
    s.n = 0;

    {
        /* One mutable i32 global: the string bump allocator starts right after
           the static string data.  The bytes at [0, str_total) are immutable
           data; concatenation results live at and after str_total. */
        Buf g = {0};
        bleb_u(&g, 1);
        bput(&g, 0x7F);                 /* i32 */
        bput(&g, 0x01);                 /* mutable */
        bput(&g, W_I32_CONST);
        bleb_s(&g, (long long)(int)(unsigned int)str_total);
        bput(&g, W_END);
        bput(&mod, 6);
        bleb_u(&mod, (unsigned long)g.n);
        for (size_t i = 0; i < g.n; i++) bput(&mod, g.b[i]);
        free(g.b);
    }

    bleb_u(&s, 5);
    bword(&s, "memory");                bput(&s, 0x02); bleb_u(&s, 0);
    /* Imports share the function index space, so the first LOCAL function sits
       after MIR_IMPORTS, not at 0.  Exporting 0 pointed `inimerse_run` at
       im_print_int, which the host then called with no argument. */
    bword(&s, "inimerse_run");          bput(&s, 0x00); bleb_u(&s, MIR_IMPORTS);
    bword(&s, "inimerse_probe");        bput(&s, 0x00); bleb_u(&s, (unsigned long)(MIR_IMPORTS + nfuncs));
    bword(&s, "inimerse_abi_version");  bput(&s, 0x00); bleb_u(&s, (unsigned long)(MIR_IMPORTS + nfuncs + 1));
    bword(&s, "inimerse_capabilities"); bput(&s, 0x00); bleb_u(&s, (unsigned long)(MIR_IMPORTS + nfuncs + 2));
    bput(&mod, 7); bleb_u(&mod, (unsigned long)s.n);
    for (size_t i = 0; i < s.n; i++) bput(&mod, s.b[i]);
    s.n = 0;

    for (int i = 0; i < 3; i++) {
        Buf b = {0};
        bleb_u(&b, 0);
        bput(&b, W_I32_CONST); bleb_s(&b, i == 0 ? 0x0500 : (i == 1 ? 1 : 0));
        bput(&b, W_END);
        bleb_u(&bodies, (unsigned long)b.n);
        for (size_t k = 0; k < b.n; k++) bput(&bodies, b.b[k]);
        free(b.b);
    }
    /* The code section is id, size, THEN the body count, then the bodies.  The
       count is its own byte sequence: folding it into the size -- or omitting
       it -- makes the decoder read the first body's size as the count, which
       is exactly the "body count 23 mismatch" a first draft produced. */
    bput(&mod, 10);
    bleb_u(&mod, (unsigned long)(bodies.n + 1));   /* +1: the count byte itself */
    bleb_u(&mod, (unsigned long)(nfuncs + 3));
    for (size_t i = 0; i < bodies.n; i++) bput(&mod, bodies.b[i]);

    if (str_total > 0) {
        Buf d = {0};
        bleb_u(&d, 1);               /* one active data segment */
        bput(&d, 0x00);              /* memory index 0 */
        bput(&d, W_I32_CONST); bleb_s(&d, 0);
        bput(&d, W_END);
        bleb_u(&d, str_total);
        for (int i = 0; i < m->nkstr; i++)
            mir_put_string(&d, m->kstr[i].start, m->kstr[i].length);
        if (need_container_data) {
            mir_put_string(&d, "[]", 3);
            mir_put_string(&d, "{}", 3);
        }
        bput(&mod, 11);
        bleb_u(&mod, (unsigned long)d.n);
        for (size_t i = 0; i < d.n; i++) bput(&mod, d.b[i]);
        free(d.b);
    }

    f = fopen(output_path, "wb");
    if (!f) {
        snprintf(g_err, sizeof(g_err), "wasm mir: cannot write '%s'", output_path);
        free(bodies.b); free(s.b); free(mod.b);
        return -1;
    }
    fwrite(mod.b, 1, mod.n, f);
    fclose(f);
    free(bodies.b); free(s.b); free(mod.b);
    return 0;
}
