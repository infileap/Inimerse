/* parser_span_probe -- dump lexer/parser source spans for the span regression
   test (tools/span_spans.test.py).

   Usage:
     parser_span_probe --tokens <source>
     parser_span_probe <source>
     parser_span_probe [--tokens] --file <source-file>

   --file reads the source as UTF-8 bytes.  Windows passes command-line text
   through the ANSI code page, so non-ASCII source passed as an argument is
   already damaged before main() sees it; a file preserves the bytes.

   Output is one line per token/node:
     T <tokenType> <start> <end> <line> <col> <endLine> <endCol>
     S <stmtName>  <start> <end> <line> <col> <endLine> <endCol>
     E <exprName>  <start> <end> <line> <col> <endLine> <endCol>
   Offsets are bytes, ends exclusive; lines and columns are 1-based byte
   columns.  The Python test turns each span into its source slice and checks
   it against the syntax it was parsed from.
*/
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "parser.h"

static const char *expr_name(ExprType t) {
    switch (t) {
    case EXPR_NUMBER: return "NUMBER";
    case EXPR_FLOAT: return "FLOAT";
    case EXPR_STRING: return "STRING";
    case EXPR_IDENT: return "IDENT";
    case EXPR_BOOL: return "BOOL";
    case EXPR_BINARY: return "BINARY";
    case EXPR_UNARY: return "UNARY";
    case EXPR_CALL: return "CALL";
    case EXPR_MEMBER: return "MEMBER";
    case EXPR_INDEX: return "INDEX";
    case EXPR_LIST: return "LIST";
    case EXPR_DICT: return "DICT";
    case EXPR_TAG_ACCESS: return "TAG_ACCESS";
    case EXPR_SETLIT: return "SETLIT";
    case EXPR_SETINTERVAL: return "SETINTERVAL";
    case EXPR_SETCOMP: return "SETCOMP";
    case EXPR_ARROW_CAST: return "ARROW_CAST";
    case EXPR_LAMBDA: return "LAMBDA";
    case EXPR_CHAIN_COMPARE: return "CHAIN_COMPARE";
    case EXPR_PROPAGATE: return "PROPAGATE";
    }
    return "?";
}

static const char *stmt_name(StmtType t) {
    switch (t) {
    case STMT_USING: return "USING";
    case STMT_WINDOW: return "WINDOW";
    case STMT_SHOW: return "SHOW";
    case STMT_HIDE: return "HIDE";
    case STMT_NEW: return "NEW";
    case STMT_BLOCK_DEF: return "BLOCK_DEF";
    case STMT_THREAD_DEF: return "THREAD_DEF";
    case STMT_ON: return "ON";
    case STMT_IF: return "IF";
    case STMT_WHILE: return "WHILE";
    case STMT_FOR: return "FOR";
    case STMT_REPEAT: return "REPEAT";
    case STMT_DO_UNTIL: return "DO_UNTIL";
    case STMT_WAIT_UNTIL: return "WAIT_UNTIL";
    case STMT_WAIT: return "WAIT";
    case STMT_STOP: return "STOP";
    case STMT_YIELD: return "YIELD";
    case STMT_SAY: return "SAY";
    case STMT_CURSOR: return "CURSOR";
    case STMT_INCLUDE: return "INCLUDE";
    case STMT_EXPR: return "EXPR";
    case STMT_DELETE: return "DELETE";
    case STMT_ASSIGN: return "ASSIGN";
    case STMT_BREAK: return "BREAK";
    case STMT_FUNC: return "FUNC";
    case STMT_RETURN: return "RETURN";
    case STMT_IMPORT: return "IMPORT";
    case STMT_MAIN: return "MAIN";
    case STMT_GLOBAL: return "GLOBAL";
    case STMT_START: return "START";
    case STMT_THREAD_CTRL: return "THREAD_CTRL";
    case STMT_JOIN: return "JOIN";
    case STMT_THREAD_WAIT: return "THREAD_WAIT";
    case STMT_LOCK: return "LOCK";
    case STMT_SEND: return "SEND";
    case STMT_RECV: return "RECV";
    case STMT_GUI: return "GUI";
    case STMT_DECLARE: return "DECLARE";
    case STMT_CASE: return "CASE";
    case STMT_TYPE: return "TYPE";
    case STMT_RECORD: return "RECORD";
    case STMT_WITH: return "WITH";
    case STMT_CONST: return "CONST";
    case STMT_TAG: return "TAG";
    case STMT_BIND: return "BIND";
    case STMT_TRY: return "TRY";
    case STMT_THROW: return "THROW";
    case STMT_CONTINUE: return "CONTINUE";
    case STMT_LABEL: return "LABEL";
    case STMT_GOTO_LABEL: return "GOTO_LABEL";
    case STMT_THREAD_GOTO: return "THREAD_GOTO"; case STMT_CLASS: return "CLASS"; case STMT_FORMAT: return "FORMAT";
    }
    return "?";
}

static void print_span(const char *kind, const char *name, SourceSpan s) {
    printf("%s %s %d %d %d %d %d %d\n",
           kind, name, s.start, s.end, s.line, s.col, s.endLine, s.endCol);
}

static void dump_expr(const Expr *e) {
    if (!e) return;
    print_span("E", expr_name(e->type), e->span);
    switch (e->type) {
    case EXPR_BINARY:
        dump_expr(e->binary.left);
        dump_expr(e->binary.right);
        break;
    case EXPR_UNARY:
        dump_expr(e->unary.operand);
        break;
    case EXPR_CALL:
        dump_expr(e->call.callee);
        for (int i = 0; i < e->call.argCount; i++) dump_expr(e->call.args[i]);
        break;
    case EXPR_MEMBER:
        dump_expr(e->member.object);
        break;
    case EXPR_INDEX:
        dump_expr(e->index.object);
        dump_expr(e->index.index);
        break;
    case EXPR_LIST:
        for (int i = 0; i < e->list.count; i++) dump_expr(e->list.items[i]);
        break;
    case EXPR_DICT:
        for (int i = 0; i < e->dict.count * 2; i++) dump_expr(e->dict.items[i]);
        break;
    case EXPR_TAG_ACCESS:
        dump_expr(e->tagAccess.obj);
        break;
    case EXPR_ARROW_CAST:
        dump_expr(e->arrowCast.object);
        break;
    case EXPR_SETLIT:
        for (int i = 0; i < e->setlit.count; i++) dump_expr(e->setlit.items[i]);
        break;
    case EXPR_SETINTERVAL:
        dump_expr(e->setinterval.lo);
        dump_expr(e->setinterval.hi);
        break;
    case EXPR_SETCOMP:
        dump_expr(e->setcomp.set);
        dump_expr(e->setcomp.cond);
        break;
    case EXPR_LAMBDA:
        dump_expr(e->lambda.body);
        break;
    case EXPR_CHAIN_COMPARE:
        for (int i = 0; i < e->chain.count; i++) dump_expr(e->chain.operands[i]);
        break;
    case EXPR_PROPAGATE:
        dump_expr(e->propagate.value);
        break;
    default:
        break;
    }
}

static void dump_stmt(const Stmt *s) {
    if (!s) return;
    print_span("S", stmt_name(s->type), s->span);
    switch (s->type) {
    case STMT_EXPR: dump_expr(s->exprStmt.expr); break;
    case STMT_ASSIGN:
        dump_expr(s->assignStmt.target);
        dump_expr(s->assignStmt.value);
        break;
    case STMT_CONST: dump_expr(s->constStmt.value); break;
    case STMT_RECORD: dump_expr(s->recordStmt.value); break;
    case STMT_SAY: dump_expr(s->sayStmt.message); break;
    case STMT_RETURN: dump_expr(s->returnStmt.value); break;
    case STMT_IF: dump_expr(s->ifStmt.condition); break;
    case STMT_THROW: dump_expr(s->throwStmt.expr); break;
    default: break;
    }
}

int main(int argc, char **argv) {
    int tokens = 0;
    const char *source = NULL;
    const char *file = NULL;
    if (argc == 2 && strcmp(argv[1], "--tokens") != 0) {
        source = argv[1];
    } else if (argc == 3 && strcmp(argv[1], "--tokens") == 0) {
        tokens = 1;
        source = argv[2];
    } else if (argc == 3 && strcmp(argv[1], "--file") == 0) {
        file = argv[2];
    } else if (argc == 4 && strcmp(argv[1], "--tokens") == 0
               && strcmp(argv[2], "--file") == 0) {
        tokens = 1;
        file = argv[3];
    } else {
        fprintf(stderr, "usage: parser_span_probe [--tokens] <source> | "
                        "[--tokens] --file <source-file>\n");
        return 2;
    }
    char *owned = NULL;
    if (file) {
        FILE *f = fopen(file, "rb");
        if (!f) {
            fprintf(stderr, "parser_span_probe: cannot read %s\n", file);
            return 2;
        }
        if (fseek(f, 0, SEEK_END) != 0) {
            fclose(f);
            fprintf(stderr, "parser_span_probe: cannot read %s\n", file);
            return 2;
        }
        long len = ftell(f);
        if (len < 0) {
            fclose(f);
            fprintf(stderr, "parser_span_probe: cannot read %s\n", file);
            return 2;
        }
        rewind(f);
        owned = (char *)malloc((size_t)len + 1);
        if (!owned) {
            fclose(f);
            return 1;
        }
        size_t got = fread(owned, 1, (size_t)len, f);
        fclose(f);
        owned[got] = '\0';
        source = owned;
    }
    if (tokens) {
        Lexer lex;
        lexer_init(&lex, source);
        Token t = lex.current;
        for (;;) {
            print_span("T", "-", t.span);
            if (t.type == TOK_EOF) break;
            t = lexer_next(&lex);
        }
        free(owned);
        return 0;
    }
    Program *prog = parse_program(source);
    if (!prog) {
        free(owned);
        return 1;
    }
    for (int i = 0; i < prog->count; i++) dump_stmt(prog->stmts[i]);
    free(owned);
    return 0;
}
