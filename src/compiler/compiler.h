#ifndef COMPILER_H
#define COMPILER_H

#include "ast.h"
#include "bytecode.h"

typedef struct {
    char *name;
    int index;
} GlobalVar;

typedef struct {
    char *name;
} BuiltinInfo;

typedef struct { char *name; int start_off; int end_off; } LabelDef;
typedef struct { int jump_pos; char *label; int kind; } LabelPatch; /* kind 0=to(start) 1=break(end) 2=thread-goto */

/* compilation target channel (v0.5 roadmap §2.3; only HOST is stable) */
typedef enum { TARGET_HOST = 0, TARGET_WASM = 1, TARGET_AOT = 2 } CompileTarget;

typedef struct Compiler {
    Bytecode *mainBC;
    Bytecode *curBC;            /* 褰撳墠鍙戝皠鐩爣锛堜富绋嬪簭鎴栧嚱鏁颁綋鎴栫嚎绋嬩綋锛?*/
    GlobalVar *globals;
    int globalCount, globalCap;
    BuiltinInfo builtins[64];
    int builtinCount;
    /* 鍑芥暟鍐呭眬閮ㄥ彉閲忥細鍚嶅瓧 鈫?瀵勫瓨鍣ㄥ彿 */
    struct { char *name; int reg; } locals[1024];
    int localCount;
    int in_function;            /* 姝ｅ湪缂栬瘧鍑芥暟浣?绾跨▼浣擄紙灞€閮ㄥ彉閲忔ā寮忥級 */
    /* using 妯＄粍鍚嶆敹闆嗭紙鎵撳寘鏃剁敤浜庡祵鍏ュ搴旀ā缁勶級 */
    char **usingMods;
    int usingCount;
    /* 绾跨▼琛細鍚嶅瓧 鈫?瀛楄妭鐮佹绱㈠紩 */
    struct { char *name; int idx; } threads[64];
    int threadCount;
    /* 浜掓枼閿佽〃锛氬悕瀛?鈫?閿佺储寮?*/
    struct { char *name; int idx; } mutexes[256];
    int mutexCount;
    /* 绾跨▼浣撳弬鏁颁釜鏁帮紙缂栬瘧绾跨▼浣撴椂鐢級 */
    int cur_thread_argc;
    int in_thread;
    /* record: tag context stack & registration flags */
    RecordTag **tag_stack;
    int *tag_stack_count;
    int tag_depth;
    int *record_flags;
    int record_flags_cap;
 int *const_flags; /* const globals (by global index) */
 int const_flags_cap;
    /* 瀵勫瓨鍣ㄦ按浣嶏細local_peak=宸插懡鍚嶅眬閮ㄥ彉閲忕殑鏈€澶ф按浣嶏紙鎸佷箙锛屼笉鍙噴鏀撅級 */
    int local_peak;
    int last_temp;          /* 鏈€杩戜竴娆?compile_expr 鐨勭粨鏋滃瘎瀛樺櫒鏄惁涓存椂锛堝彲瑕嗙洊锛?*/
    /* 鍑芥暟鍐?global 澹版槑鍒楄〃锛氭樉寮忓０鏄庡悗鍐欏叏灞€锛圥ython 寮忥紱鏈０鏄庤祴鍊?灞€閮級 */
    char *gdecl[1024];
    int gdeclCount;
    /* continue targets (current loop) */
    int **cont_list;
    int *cont_count;
    /* label block system */
    LabelDef *labels;
    int labelCount;
    LabelPatch *patches;
    int patchCount;
    struct {
        Stmt **body;
        int count;
    } finally_stack[64];
    int finally_depth;
    int compiling_finally;

    /* import/include 编译期解析（命名空间前缀栈，取代 parser 拼接+rename） */
    char cur_ns[512];      /* 当前命名空间前缀："m." / "outer.s."；"" = 根 */
    char cur_dir[1024];    /* 当前文件目录（相对 import 路径基准），"" = CWD */
    char **ns_visible;     /* 当前模块内可见的命名空间相对名（import as 声明） */
    int ns_visible_count;
    int ns_visible_cap;
    struct ImportEntry { char *key; char *path; char *display; int state; Program *prog; } *imports; /* state: 0=进行中 1=已收集 2=已编译 */
    int import_count;
    int import_cap;
    int import_depth;      /* 递归深度防护 */
    /* compilation target + ABI version (v0.5 roadmap §1.1/§2.3; appended last) */
    CompileTarget target;
    int abi_version;       /* requested ABI version, -1 = toolchain default */
    /* resolved import file paths for incremental-build dependency tracking
       (v0.5 roadmap §1.2; appended last) */
    char **dep_paths;
    int dep_count, dep_cap;
    /* compile-time sets for `type Name = <set>` declarations (STATUS 10.368) */
    struct { char *name; struct ImTypeSet *set; } *types_proto;
    int types_proto_count;
} Compiler;

Compiler *compiler_new(void);
int register_global(Compiler *comp, const char *name);
void compiler_free(Compiler *comp);
void compiler_compile(Compiler *comp, Program *prog);
Bytecode *compiler_get_main_bytecode(Compiler *comp);

/* 杩斿洖鑴氭湰涓?using 鐨勬ā缁勫悕锛堥€楀彿鍒嗛殧锛宮alloc锛岃皟鐢ㄨ€?free锛夛紝鏃犲垯杩斿洖 NULL */
char *compiler_get_using_mods(Compiler *comp);

/* Declared here (at the END of the header, past every cited line) rather than
   included in compiler.c: compiler.c's lines are cited in docs/ by number, so
   an #include added above them moves every citation below it.  types/typeset_eval.c
   is the first consumer of src/types/typeset.c -- see docs/STATUS.md 10.360. */
struct Expr;
const char *im_compile_time_set_says(const struct Expr *e);

/* The named-type table lives in types/typeset_eval.c, which the include at the
   top of compiler.c cannot pull in here (the header is cited by line).  The
   compiler reaches it through these two declarations; the implementation is
   there, and it is declared with the same two names so the two definitions
   are the same symbol. */
struct ImTypeSet;
void im_typeset_named_types_set(const char *name, struct ImTypeSet *set);
void im_typeset_named_types_clear(void);
/* Resolve a `type Name = <set>` declaration's set and install it under Name.
   Takes the expression node so compiler.c needs no typeset.h include (its
   lines are cited).  Returns 1 when the set was static and installed. */
int im_typeset_declare(const char *name, const struct Expr *e); char *im_metaformat_compile_source(const char *text, const struct ImTypeSet *(*resolver)(const char *name), char *errbuf, size_t errcap); const struct ImTypeSet *im_typeset_lookup_named(const char *name);

/* Compiler-internal desugar stage (src/compiler/frontend.c).  The sugar
   rewrite is a front-end stage of the compiler pipeline: it yields the
   transformed source plus a DesugarMap from output bytes back to original
   line/column, which parse_program_mapped() consumes for AST spans and
   diagnostics.  The external `--desugar in [out]` writer and the in-compiler
   `run/compile --desugar` path both enter through these declarations and share
   desugar_source_mapped(), so their bytes and maps cannot drift.  With
   enable_desugar == 0 the front end calls parse_program_file() unchanged.
   Declared at the END of this header so cited line numbers above do not move. */
struct DesugarMap;
typedef struct CompilerFrontendInput {
    char *text;                  /* transformed buffer (owned by the stage) */
    struct DesugarMap *map;      /* byte -> original line/col; NULL when off */
    int desugared;
} CompilerFrontendInput;

/* Run the desugar stage over a whole source buffer.  Returns a newly
   allocated transformed string, or NULL on failure.  When map_out is non-NULL
   it receives a newly allocated map the caller frees with desugar_map_free();
   when map_out is NULL the map is released immediately. */
char *compiler_desugar_stage_apply(const char *source, struct DesugarMap **map_out);

/* External `--desugar in [out]` writer; same stage, same bytes.  Returns 0 on
   success, 1 on I/O or allocation failure. */
int compiler_desugar_stage_write_file(const char *in, const char *out);

/* Front end entry for run/compile: reads the file, runs the stage when
   enable_desugar, and parses (mapped when the stage ran).  The transformed
   buffer and map stay owned by the front end and are intentionally retained
   for the parsed Program's lifetime.  input_out, when non-NULL, receives that
   state; callers must not free it while the Program is alive. */
Program *compiler_frontend_load(const char *path, int enable_desugar, CompilerFrontendInput *input_out);

#endif
