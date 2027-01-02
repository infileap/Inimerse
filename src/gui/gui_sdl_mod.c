/* gui_sdl_mod.c -- VM-facing GUI builtins over the SDL3 backend.
 *
 * This module is the Linux/POSIX counterpart of the Win32-only src/mod/
 * gui_mod.c.  It is deliberately a vertical slice rather than a full port:
 * it covers the window/stage primitives, immediate-mode drawing, text and
 * image display, a software canvas, a small sprite/2D-math surface, input
 * polling and the broadcast/wait primitives used by the compiler's GUI
 * lowering (forever / when / on).  Unimplemented Win32-only facilities
 * (dialogs, clipboard, audio, GPU offscreen rendering, ...) are simply not
 * registered, so using them reports the usual "unknown builtin" instead of
 * pretending to work.
 */
#include "gui_sdl.h"

#include "vm/vm.h"
#include "platform/platform.h"

#include <SDL3/SDL.h>

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define MAX_SHAPES 2048
#define MAX_TEXTS 256
#define MAX_SPRITES 128
#define MAX_CANVASES 64
#define MAX_BROADCAST 32
#define MAX_BROADCAST_LEN 64

typedef struct {
    int kind; /* 0 rect, 1 frame, 2 circle, 10..17 extended paint */
    int x, y, w, h;
    uint32_t color;
    int radius;
    uint32_t color2;
    int stroke, blur;
} Shape;

typedef struct {
    int x, y;
    char *text;
    int size;
    uint32_t color;
} TextItem;

typedef struct {
    int used;
    char name[64];
    char image[512];
    int canvas; /* -1 = no canvas */
    double x, y;
    int w, h; /* display size, 0 = native */
    int visible;
} Sprite;

typedef struct {
    int used;
    int w, h;
    uint8_t *rgba;
} Canvas;

static struct {
    int stage_created;
    int stage_w, stage_h;
    char title[256];
    uint32_t background;
    int quit_on_escape;
    uint64_t start_ms;
    int atexit_registered;
    uint64_t auto_close_ms;
    int auto_close_parsed;

    Shape shapes[MAX_SHAPES];
    int shape_count;
    TextItem texts[MAX_TEXTS];
    int text_count;
    Sprite sprites[MAX_SPRITES];
    Canvas canvases[MAX_CANVASES];
    uint64_t vram_used;

    char broadcasts[MAX_BROADCAST][MAX_BROADCAST_LEN];
    int broadcast_count;

    int dirty;
    int present_count;
    uint64_t last_present_ms;

    double cam_x, cam_y, cam_zoom;
    char scene[64];
    double dt;

    VM *vm;
} G;

/* --------------------------------------------------------------------- */
/* Argument helpers: args are pushed source order (first arg lowest).      */
/* --------------------------------------------------------------------- */

static int gui_argc(VM *vm)
{
    return vm->cur_argc > 0 ? vm->cur_argc : 0;
}

static Value gui_arg(VM *vm, int argc, int j)
{
    Value v;
    memset(&v, 0, sizeof v);
    if (j < 0 || j >= argc) return v;
    Value *st = vm_cur_stack(vm);
    int idx = vm_cur_sp(vm) - (argc - 1 - j);
    if (!st || idx < 0) return v;
    return st[idx];
}

static double gui_num(VM *vm, int argc, int j)
{
    Value v = gui_arg(vm, argc, j);
    if (v.type == VAL_INT || v.type == VAL_BOOL) return (double)v.ival;
    if (v.type == VAL_FLOAT) return v.fval;
    if (v.type == VAL_STRING && v.sval) return strtod(v.sval, NULL);
    return 0.0;
}

static const char *gui_str(VM *vm, int argc, int j)
{
    Value v = gui_arg(vm, argc, j);
    if ((v.type == VAL_STRING || v.type == VAL_FLOAT || v.type == VAL_INT) &&
        v.sval) {
        return v.sval;
    }
    return "";
}

static void gui_drop(VM *vm, int argc)
{
    int sp = vm_cur_sp(vm);
    vm_cur_set_sp(vm, sp - argc);
}

static void gui_ret_int(VM *vm, long long v)
{
    push_int(vm, v);
}

static void gui_ret_num(VM *vm, double v)
{
    push_double(vm, v);
}

static void gui_ret_bool(VM *vm, int v)
{
    push_int(vm, v ? 1 : 0);
}

/* --------------------------------------------------------------------- */
/* Stage / frame round-trip                                               */
/* --------------------------------------------------------------------- */

static void gui_present(void);

static void gui_atexit(void)
{
    if (!G.stage_created) return;
    /* Do not call SDL_RenderPresent from an atexit handler: presenting from
     * process teardown crashes the Mesa llvmpipe path used by the software
     * renderer on some systems.  Scripts that want their final frame use
     * screenshot() or gui_wait()/gui_quit() while still running.  Cleanup
     * itself is safe here because our handler was registered after SDL_Init
     * (atexit is LIFO), so SDL is still alive. */
    gui_sdl_close();
}

static void gui_parse_env(void)
{
    if (G.auto_close_parsed) return;
    G.auto_close_parsed = 1;
    const char *ac = getenv("INIMERSE_GUI_AUTOCLOSE_MS");
    if (ac && *ac) {
        unsigned long long ms = strtoull(ac, NULL, 10);
        if (ms > 0) G.auto_close_ms = (uint64_t)ms;
    }
}

static void gui_register_atexit(void)
{
    if (G.atexit_registered) return;
    G.atexit_registered = 1;
    atexit(gui_atexit);
}

/* The VM polls this from long-running wait statements; returning 1 asks the
 * current thread to stop (the window was closed / escape was pressed), it
 * does not kill the whole process. */
static int gui_vm_pump(void)
{
    gui_sdl_pump_events();
    gui_present();
    return (gui_sdl_quit_requested() || !gui_sdl_is_open()) ? 1 : 0;
}

static int gui_time_abort(VM *vm)
{
    /* VM deadlines use the platform clock, not SDL_GetTicks (which starts
     * counting at SDL_Init), so compare on the same time base. */
    uint64_t now = im_platform_now_ms();
    if (vm && vm->exec_timeout_ms > 0 && vm->exec_start_ms > 0 &&
        now - (uint64_t)vm->exec_start_ms > (uint64_t)vm->exec_timeout_ms) {
        fprintf(stderr, "\n[timeout] execution exceeded %lu ms, auto-exit.\n",
                vm->exec_timeout_ms);
        return 1;
    }
    if (vm && vm->limit_time > 0 && vm->t_start > 0 &&
        (double)(now - (uint64_t)vm->t_start) / 1000.0 > vm->limit_time) {
        fprintf(stderr, "\n[resource limit] time exceeds declared limit "
                        "%.2fs, auto-exit.\n", vm->limit_time);
        return 1;
    }
    if (G.auto_close_ms > 0 && now - G.start_ms >= G.auto_close_ms) {
        return 1;
    }
    return 0;
}

static void ensure_stage(int w, int h, const char *title)
{
    gui_parse_env();

    if (!G.stage_created) {
        if (w <= 0) w = 800;
        if (h <= 0) h = 600;
        G.stage_w = w;
        G.stage_h = h;
        G.stage_created = 1;
        G.start_ms = im_platform_now_ms();
        if (title && *title)
            snprintf(G.title, sizeof G.title, "%s", title);
        else
            snprintf(G.title, sizeof G.title, "Inimerse");
        gui_sdl_open(G.stage_w, G.stage_h, G.title);
        /* Register cleanup only after SDL_Init: atexit handlers run LIFO, so
         * this orders our render/teardown before any SDL-registered cleanup
         * handler and keeps SDL alive while the last frame is presented. */
        gui_register_atexit();
        G.dirty = 1;
    } else {
        if (w > 0 && h > 0 && (w != G.stage_w || h != G.stage_h)) {
            G.stage_w = w;
            G.stage_h = h;
            gui_sdl_open(w, h, G.title);
            G.dirty = 1;
        }
        if (title && *title) {
            snprintf(G.title, sizeof G.title, "%s", title);
            gui_sdl_set_title(G.title);
        }
    }
    if (G.vm) G.vm->gui_pump = gui_vm_pump;
}

static void gui_touch(void)
{
    if (!G.stage_created) return;
    G.dirty = 1;
    G.present_count++;
    uint64_t now = gui_sdl_now_ms();
    if (G.present_count >= 64 ||
        (G.last_present_ms > 0 && now - G.last_present_ms >= 16)) {
        gui_present();
    }
}

static void text_add(int x, int y, const char *s, int size, uint32_t color)
{
    if (!s || !*s) return;
    if (G.text_count >= MAX_TEXTS) {
        free(G.texts[0].text);
        memmove(&G.texts[0], &G.texts[1],
                sizeof G.texts[0] * (MAX_TEXTS - 1));
        G.text_count = MAX_TEXTS - 1;
    }
    TextItem *t = &G.texts[G.text_count++];
    t->x = x;
    t->y = y;
    t->size = size > 0 ? size : 18;
    t->color = color;
    t->text = strdup(s);
}

static void shape_add(int kind, int x, int y, int w, int h, uint32_t color,
                      int radius)
{
    if (G.shape_count >= MAX_SHAPES) {
        memmove(&G.shapes[0], &G.shapes[1],
                sizeof G.shapes[0] * (MAX_SHAPES - 1));
        G.shape_count = MAX_SHAPES - 1;
    }
    Shape *s = &G.shapes[G.shape_count++];
    s->kind = kind;
    s->x = x;
    s->y = y;
    s->w = w;
    s->h = h;
    s->color = color;
    s->radius = radius;
    s->color2 = 0; s->stroke = 0; s->blur = 0;
}

static unsigned char ext_clamp8(double v) {
    if (v <= 0) return 0; if (v >= 255) return 255; return (unsigned char)(v + 0.5);
}
static double ext_sd_rrect(double px, double py, double x, double y, double w, double h, double r) {
    if (r < 0) r = 0;
    if (r > w * 0.5) r = w * 0.5;
    if (r > h * 0.5) r = h * 0.5;
    double qx = fabs(px - (x + w * 0.5)) - (w * 0.5 - r);
    double qy = fabs(py - (y + h * 0.5)) - (h * 0.5 - r);
    double ax = qx > 0 ? qx : 0, ay = qy > 0 ? qy : 0;
    return sqrt(ax * ax + ay * ay) + (qx > qy ? qx : qy) - r;
}
static void ext_px(unsigned char *buf, int i, uint32_t argb, double cover) {
    int a = (int)(((argb >> 24) & 255) * cover + 0.5);
    if (a <= 0) return;
    buf[i * 4 + 0] = (unsigned char)((argb >> 16) & 255);
    buf[i * 4 + 1] = (unsigned char)((argb >> 8) & 255);
    buf[i * 4 + 2] = (unsigned char)(argb & 255);
    buf[i * 4 + 3] = (unsigned char)a;
}
static uint32_t ext_mix(uint32_t c1, uint32_t c2, double u) {
    int a = (int)((1 - u) * ((c1 >> 24) & 255) + u * ((c2 >> 24) & 255));
    int r = (int)((1 - u) * ((c1 >> 16) & 255) + u * ((c2 >> 16) & 255));
    int g = (int)((1 - u) * ((c1 >> 8) & 255) + u * ((c2 >> 8) & 255));
    int b = (int)((1 - u) * (c1 & 255) + u * (c2 & 255));
    if (a < 0) a = 0; if (a > 255) a = 255;
    return ((uint32_t)a << 24) | ((uint32_t)r << 16) | ((uint32_t)g << 8) | (uint32_t)b;
}
static void ext_present(const Shape *s) {
    int t = s->kind;
    int x = s->x, y = s->y, w = s->w, h = s->h;
    if (t == 16) { x = s->x - s->radius; y = s->y - s->radius; w = h = s->radius * 2; }
    if (t == 15) { int blur = s->blur > 0 ? s->blur : 1; x -= blur; y -= blur; w += blur * 2; h += blur * 2; }
    if (w <= 0 || h <= 0 || w > 4096 || h > 4096) return;
    unsigned char *buf = (unsigned char *)calloc((size_t)w * h, 4);
    if (!buf) return;
    if (t == 10) {
        for (int py = 0; py < h; py++) for (int px = 0; px < w; px++) ext_px(buf, py * w + px, s->color, 1.0);
    } else if (t == 11 || t == 12 || t == 17) {
        double radius = s->radius;
        double half = s->stroke > 0 ? s->stroke * 0.5 : 0.0;
        for (int py = 0; py < h; py++) for (int px = 0; px < w; px++) {
            double sd = ext_sd_rrect(px + 0.5, py + 0.5, 0, 0, w, h, radius);
            double cover = t == 12 ? 0.5 + (half - fabs(sd)) : 0.5 - sd;
            if (cover <= 0) continue;
            if (cover > 1) cover = 1;
            uint32_t c = s->color;
            if (t == 17) {
                double u = h > 1 ? (double)py / (h - 1) : 0;
                c = ext_mix(s->color, s->color2, u);
            }
            ext_px(buf, py * w + px, c, cover);
        }
    } else if (t == 13) {
        for (int py = 0; py < h; py++) {
            double u = h > 1 ? (double)py / (h - 1) : 0;
            uint32_t c = ext_mix(s->color, s->color2, u);
            for (int px = 0; px < w; px++) ext_px(buf, py * w + px, c, 1.0);
        }
    } else if (t == 14) {
        double cx = w * 0.5, cy = h * 0.5;
        for (int py = 0; py < h; py++) for (int px = 0; px < w; px++) {
            double dx = (px + 0.5 - cx) / cx, dy = (py + 0.5 - cy) / cy;
            double d = sqrt(dx * dx + dy * dy); if (d > 1) d = 1;
            ext_px(buf, py * w + px, ext_mix(s->color, s->color2, d), 1.0);
        }
    } else if (t == 15) {
        int blur = s->blur > 0 ? s->blur : 1;
        for (int py = 0; py < h; py++) for (int px = 0; px < w; px++) {
            double sd = ext_sd_rrect(px + 0.5, py + 0.5, blur, blur,
                                     s->w, s->h, s->radius);
            double cover = 1.0;
            if (sd > 0) { if (sd >= blur) continue; double q = 1.0 - sd / blur; cover = q * q * (3 - 2 * q); }
            ext_px(buf, py * w + px, s->color, cover);
        }
    } else if (t == 16) {
        double r = s->radius > 0 ? s->radius : 1;
        for (int py = 0; py < h; py++) for (int px = 0; px < w; px++) {
            double dx = px + 0.5 - r, dy = py + 0.5 - r;
            double cover = 0.5 - (sqrt(dx * dx + dy * dy) - r);
            if (cover > 0) { if (cover > 1) cover = 1; ext_px(buf, py * w + px, s->color, cover); }
        }
    }
    gui_sdl_draw_rgba(buf, w, h, x, y, w, h);
    free(buf);
}

static void clear_shapes(void) { G.shape_count = 0; }

static void clear_texts(void)
{
    for (int i = 0; i < G.text_count; i++) {
        free(G.texts[i].text);
        G.texts[i].text = NULL;
    }
    G.text_count = 0;
}

static void canvas_free(Canvas *c)
{
    free(c->rgba);
    memset(c, 0, sizeof *c);
}

static void clear_canvases(void)
{
    for (int i = 0; i < MAX_CANVASES; i++) {
        if (G.canvases[i].used) canvas_free(&G.canvases[i]);
    }
    G.vram_used = 0;
}

static void clear_sprites(void)
{
    for (int i = 0; i < MAX_SPRITES; i++) memset(&G.sprites[i], 0, sizeof G.sprites[i]);
}

static void gui_present(void)
{
    if (!G.stage_created || !gui_sdl_renderer_active()) {
        G.dirty = 0;
        G.present_count = 0;
        G.last_present_ms = gui_sdl_now_ms();
        return;
    }
    gui_sdl_frame_begin();
    gui_sdl_draw_rect(0, 0, G.stage_w, G.stage_h, G.background);

    for (int i = 0; i < G.shape_count; i++) {
        Shape *s = &G.shapes[i];
        if (s->kind == 0)
            gui_sdl_draw_rect(s->x, s->y, s->w, s->h, s->color);
        else if (s->kind == 1)
            gui_sdl_draw_frame(s->x, s->y, s->w, s->h, s->color);
        else if (s->kind == 2)
            gui_sdl_draw_circle(s->x + s->radius, s->y + s->radius,
                                s->radius, s->color);
        else if (s->kind >= 10 && s->kind <= 17)
            ext_present(s);
    }

    for (int i = 0; i < MAX_SPRITES; i++) {
        Sprite *sp = &G.sprites[i];
        if (!sp->used || !sp->visible) continue;
        int x = (int)sp->x, y = (int)sp->y;
        if (sp->canvas >= 0 && sp->canvas < MAX_CANVASES &&
            G.canvases[sp->canvas].used) {
            Canvas *c = &G.canvases[sp->canvas];
            gui_sdl_draw_rgba(c->rgba, c->w, c->h, x, y,
                              sp->w > 0 ? sp->w : c->w,
                              sp->h > 0 ? sp->h : c->h);
        } else if (sp->image[0]) {
            gui_sdl_draw_image(sp->image, x, y, sp->w, sp->h);
        }
    }

    for (int i = 0; i < G.text_count; i++) {
        TextItem *t = &G.texts[i];
        if (t->text) gui_sdl_draw_text(t->x, t->y, t->text, t->size, t->color);
    }

    gui_sdl_frame_end();
    G.dirty = 0;
    G.present_count = 0;
    G.last_present_ms = gui_sdl_now_ms();
}

/* --------------------------------------------------------------------- */
/* Window / stage builtins                                                */
/* --------------------------------------------------------------------- */

static int builtin_window(VM *vm)
{
    int argc = gui_argc(vm);
    int w = (int)gui_num(vm, argc, 0);
    int h = (int)gui_num(vm, argc, 1);
    const char *title = argc >= 3 ? gui_str(vm, argc, 2) : NULL;
    gui_drop(vm, argc);
    ensure_stage(w, h, title);
    gui_ret_int(vm, 1);
    return 1;
}

static int builtin_gui_stage(VM *vm)
{
    int argc = gui_argc(vm);
    int w = (int)gui_num(vm, argc, 0);
    int h = (int)gui_num(vm, argc, 1);
    gui_drop(vm, argc);
    ensure_stage(w, h, NULL);
    gui_ret_int(vm, 1);
    return 1;
}

static int builtin_gui_resize(VM *vm)
{
    int argc = gui_argc(vm);
    int w = (int)gui_num(vm, argc, 0);
    int h = (int)gui_num(vm, argc, 1);
    gui_drop(vm, argc);
    if (w > 0 && h > 0) ensure_stage(w, h, NULL);
    gui_ret_int(vm, 1);
    return 1;
}

/* Logical viewport compatibility: SDL3 stages are already sized and scaled in
 * the renderer's logical space by the window size. Accept the two arguments so
 * cross-backend programs can set a fixed logical viewport; on SDL3 the window
 * and logical canvas are the same size. */
static int builtin_gui_viewport(VM *vm)
{
    gui_drop(vm, gui_argc(vm));
    gui_ret_int(vm, 1);
    return 1;
}

static int builtin_gui_width(VM *vm)
{
    gui_drop(vm, gui_argc(vm));
    gui_ret_int(vm, G.stage_created ? G.stage_w : 0);
    return 1;
}

static int builtin_gui_height(VM *vm)
{
    gui_drop(vm, gui_argc(vm));
    gui_ret_int(vm, G.stage_created ? G.stage_h : 0);
    return 1;
}

static int builtin_gui_title(VM *vm)
{
    int argc = gui_argc(vm);
    const char *title = argc >= 1 ? gui_str(vm, argc, 0) : "";
    gui_drop(vm, argc);
    if (title && *title) {
        snprintf(G.title, sizeof G.title, "%s", title);
        gui_sdl_set_title(G.title);
    }
    gui_ret_int(vm, 1);
    return 1;
}

static int builtin_gui_background(VM *vm)
{
    int argc = gui_argc(vm);
    if (argc >= 1) G.background = (uint32_t)gui_num(vm, argc, 0) & 0xFFFFFFu;
    gui_drop(vm, argc);
    G.dirty = 1;
    gui_ret_int(vm, 1);
    return 1;
}

static int builtin_gui_quit(VM *vm)
{
    gui_drop(vm, gui_argc(vm));
    gui_sdl_request_quit();
    gui_ret_int(vm, 1);
    return 1;
}

static int builtin_gui_quit_on_escape(VM *vm)
{
    int argc = gui_argc(vm);
    G.quit_on_escape = argc >= 1 ? (gui_num(vm, argc, 0) != 0) : 1;
    gui_drop(vm, argc);
    gui_ret_int(vm, 1);
    return 1;
}

static int builtin_gui_wait(VM *vm)
{
    gui_drop(vm, gui_argc(vm));
    if (!G.stage_created) {
        gui_ret_int(vm, 1);
        return 1;
    }
    for (;;) {
        int closed = gui_sdl_pump_events();
        gui_present();
        if (closed || gui_sdl_quit_requested()) break;
        if (gui_sdl_escape_pressed()) break;
        if (!gui_sdl_is_open()) break;
        if (gui_time_abort(vm)) break;
        gui_sdl_sleep_ms(15);
    }
    gui_ret_int(vm, 1);
    return 1;
}

static int builtin_gui_frame_interval(VM *vm)
{
    int argc = gui_argc(vm);
    if (argc >= 1) vm->im2d_interval_ms = (int)gui_num(vm, argc, 0);
    gui_drop(vm, argc);
    gui_ret_int(vm, vm->im2d_interval_ms);
    return 1;
}

/* --------------------------------------------------------------------- */
/* Immediate-mode drawing builtins                                        */
/* --------------------------------------------------------------------- */

static int builtin_gui_rect(VM *vm)
{
    int argc = gui_argc(vm);
    int x = (int)gui_num(vm, argc, 0);
    int y = (int)gui_num(vm, argc, 1);
    int w = (int)gui_num(vm, argc, 2);
    int h = (int)gui_num(vm, argc, 3);
    uint32_t color = argc >= 5 ? (uint32_t)gui_num(vm, argc, 4) & 0xFFFFFFu
                               : 0xFFFFFFu;
    gui_drop(vm, argc);
    shape_add(0, x, y, w, h, color, 0);
    gui_touch();
    gui_ret_int(vm, 1);
    return 1;
}

static int builtin_gui_frame(VM *vm)
{
    int argc = gui_argc(vm);
    int x = (int)gui_num(vm, argc, 0);
    int y = (int)gui_num(vm, argc, 1);
    int w = (int)gui_num(vm, argc, 2);
    int h = (int)gui_num(vm, argc, 3);
    uint32_t color = argc >= 5 ? (uint32_t)gui_num(vm, argc, 4) & 0xFFFFFFu
                               : 0xFFFFFFu;
    gui_drop(vm, argc);
    shape_add(1, x, y, w, h, color, 0);
    gui_touch();
    gui_ret_int(vm, 1);
    return 1;
}

static int builtin_gui_hline(VM *vm)
{
    int argc = gui_argc(vm);
    int x = (int)gui_num(vm, argc, 0);
    int y = (int)gui_num(vm, argc, 1);
    int w = (int)gui_num(vm, argc, 2);
    uint32_t color = argc >= 4 ? (uint32_t)gui_num(vm, argc, 3) & 0xFFFFFFu
                               : 0xFFFFFFu;
    gui_drop(vm, argc);
    shape_add(0, x, y, w, 1, color, 0);
    gui_touch();
    gui_ret_int(vm, 1);
    return 1;
}

static int builtin_gui_vline(VM *vm)
{
    int argc = gui_argc(vm);
    int x = (int)gui_num(vm, argc, 0);
    int y = (int)gui_num(vm, argc, 1);
    int h = (int)gui_num(vm, argc, 2);
    uint32_t color = argc >= 4 ? (uint32_t)gui_num(vm, argc, 3) & 0xFFFFFFu
                               : 0xFFFFFFu;
    gui_drop(vm, argc);
    shape_add(0, x, y, 1, h, color, 0);
    gui_touch();
    gui_ret_int(vm, 1);
    return 1;
}

static int builtin_gui_circle(VM *vm)
{
    int argc = gui_argc(vm);
    int x = (int)gui_num(vm, argc, 0);
    int y = (int)gui_num(vm, argc, 1);
    int r = (int)gui_num(vm, argc, 2);
    uint32_t color = argc >= 4 ? (uint32_t)gui_num(vm, argc, 3) & 0xFFFFFFu
                               : 0xFFFFFFu;
    gui_drop(vm, argc);
    if (r < 0) r = 0;
    shape_add(2, x - r, y - r, 2 * r, 2 * r, color, r);
    gui_touch();
    gui_ret_int(vm, 1);
    return 1;
}

static int builtin_gui_panel(VM *vm)
{
    int argc = gui_argc(vm);
    int x = (int)gui_num(vm, argc, 0);
    int y = (int)gui_num(vm, argc, 1);
    int w = (int)gui_num(vm, argc, 2);
    int h = (int)gui_num(vm, argc, 3);
    const char *title = argc >= 5 ? gui_str(vm, argc, 4) : "";
    uint32_t bg = argc >= 6 ? (uint32_t)gui_num(vm, argc, 5) & 0xFFFFFFu
                            : 0x202020u;
    uint32_t fg = argc >= 7 ? (uint32_t)gui_num(vm, argc, 6) & 0xFFFFFFu
                            : 0xFFFFFFu;
    gui_drop(vm, argc);
    shape_add(0, x, y, w, h, bg, 0);
    shape_add(1, x, y, w, h, fg, 0);
    if (title && *title) text_add(x + 8, y + 5, title, 18, fg);
    gui_touch();
    gui_ret_int(vm, 1);
    return 1;
}

static int builtin_gui_text(VM *vm)
{
    int argc = gui_argc(vm);
    int x = (int)gui_num(vm, argc, 0);
    int y = (int)gui_num(vm, argc, 1);
    const char *s = gui_str(vm, argc, 2);
    int size = argc >= 4 ? (int)gui_num(vm, argc, 3) : 18;
    uint32_t color = argc >= 5 ? (uint32_t)gui_num(vm, argc, 4) & 0xFFFFFFu
                               : 0xFFFFFFu;
    gui_drop(vm, argc);
    text_add(x, y, s, size, color);
    gui_touch();
    gui_ret_int(vm, 1);
    return 1;
}

static int builtin_gui_text_a(VM *vm)
{
    int argc = gui_argc(vm);
    const char *s = gui_str(vm, argc, 0);
    int x = (int)gui_num(vm, argc, 1);
    int y = (int)gui_num(vm, argc, 2);
    int w = (int)gui_num(vm, argc, 3);
    int align = argc >= 5 ? (int)gui_num(vm, argc, 4) : 0;
    gui_drop(vm, argc);
    /* The backend does not expose text measurement; approximate a centered
     * or right-aligned anchor so layout still looks reasonable. */
    int approx = (int)strlen(s) * 10;
    if (align == 1) x += (w - approx) / 2;
    else if (align == 2) x += w - approx;
    if (x < 0 && align != 0) x = 0;
    text_add(x, y, s, 18, 0xFFFFFFu);
    gui_touch();
    gui_ret_int(vm, 1);
    return 1;
}

/* P0 extended paint: same names/signatures as src/mod/gui_mod.c. */
static int builtin_gui_fill_rect(VM *vm) {
    int argc = gui_argc(vm);
    int x = (int)gui_num(vm, argc, 0), y = (int)gui_num(vm, argc, 1);
    int w = (int)gui_num(vm, argc, 2), h = (int)gui_num(vm, argc, 3);
    uint32_t c = (uint32_t)gui_num(vm, argc, 4);
    gui_drop(vm, argc);
    shape_add(10, x, y, w, h, c, 0); gui_touch(); gui_ret_int(vm, 1); return 1;
}
static int builtin_gui_fill_rrect(VM *vm) {
    int argc = gui_argc(vm);
    int x = (int)gui_num(vm, argc, 0), y = (int)gui_num(vm, argc, 1);
    int w = (int)gui_num(vm, argc, 2), h = (int)gui_num(vm, argc, 3);
    int r = (int)gui_num(vm, argc, 4); uint32_t c = (uint32_t)gui_num(vm, argc, 5);
    gui_drop(vm, argc);
    shape_add(11, x, y, w, h, c, r); gui_touch(); gui_ret_int(vm, 1); return 1;
}
static int builtin_gui_stroke_rrect(VM *vm) {
    int argc = gui_argc(vm);
    int x = (int)gui_num(vm, argc, 0), y = (int)gui_num(vm, argc, 1);
    int w = (int)gui_num(vm, argc, 2), h = (int)gui_num(vm, argc, 3);
    int r = (int)gui_num(vm, argc, 4), sw = (int)gui_num(vm, argc, 5);
    uint32_t c = (uint32_t)gui_num(vm, argc, 6);
    gui_drop(vm, argc);
    shape_add(12, x, y, w, h, c, r);
    if (G.shape_count) G.shapes[G.shape_count - 1].stroke = sw;
    gui_touch(); gui_ret_int(vm, 1); return 1;
}
static int builtin_gui_gradient_v(VM *vm) {
    int argc = gui_argc(vm);
    int x = (int)gui_num(vm, argc, 0), y = (int)gui_num(vm, argc, 1);
    int w = (int)gui_num(vm, argc, 2), h = (int)gui_num(vm, argc, 3);
    uint32_t c1 = (uint32_t)gui_num(vm, argc, 4), c2 = (uint32_t)gui_num(vm, argc, 5);
    gui_drop(vm, argc);
    shape_add(13, x, y, w, h, c1, 0);
    if (G.shape_count) G.shapes[G.shape_count - 1].color2 = c2;
    gui_touch(); gui_ret_int(vm, 1); return 1;
}
static int builtin_gui_radial_glow(VM *vm) {
    int argc = gui_argc(vm);
    int x = (int)gui_num(vm, argc, 0), y = (int)gui_num(vm, argc, 1);
    int w = (int)gui_num(vm, argc, 2), h = (int)gui_num(vm, argc, 3);
    uint32_t c1 = (uint32_t)gui_num(vm, argc, 4), c2 = (uint32_t)gui_num(vm, argc, 5);
    gui_drop(vm, argc);
    shape_add(14, x, y, w, h, c1, 0);
    if (G.shape_count) G.shapes[G.shape_count - 1].color2 = c2;
    gui_touch(); gui_ret_int(vm, 1); return 1;
}
static int builtin_gui_shadow_rrect(VM *vm) {
    int argc = gui_argc(vm);
    int x = (int)gui_num(vm, argc, 0), y = (int)gui_num(vm, argc, 1);
    int w = (int)gui_num(vm, argc, 2), h = (int)gui_num(vm, argc, 3);
    int r = (int)gui_num(vm, argc, 4), blur = (int)gui_num(vm, argc, 5);
    uint32_t c = (uint32_t)gui_num(vm, argc, 6);
    gui_drop(vm, argc);
    shape_add(15, x, y, w, h, c, r);
    if (G.shape_count) G.shapes[G.shape_count - 1].blur = blur;
    gui_touch(); gui_ret_int(vm, 1); return 1;
}
static int builtin_gui_fill_circle(VM *vm) {
    int argc = gui_argc(vm);
    int cx = (int)gui_num(vm, argc, 0), cy = (int)gui_num(vm, argc, 1);
    int r = (int)gui_num(vm, argc, 2); uint32_t c = (uint32_t)gui_num(vm, argc, 3);
    gui_drop(vm, argc);
    shape_add(16, cx, cy, r * 2, r * 2, c, r); gui_touch(); gui_ret_int(vm, 1); return 1;
}
static int builtin_gui_rrect_gradient(VM *vm) {
    int argc = gui_argc(vm);
    int x = (int)gui_num(vm, argc, 0), y = (int)gui_num(vm, argc, 1);
    int w = (int)gui_num(vm, argc, 2), h = (int)gui_num(vm, argc, 3);
    int r = (int)gui_num(vm, argc, 4);
    uint32_t c1 = (uint32_t)gui_num(vm, argc, 5), c2 = (uint32_t)gui_num(vm, argc, 6);
    gui_drop(vm, argc);
    shape_add(17, x, y, w, h, c1, r);
    if (G.shape_count) G.shapes[G.shape_count - 1].color2 = c2;
    gui_touch(); gui_ret_int(vm, 1); return 1;
}
static int builtin_gui_text_styled(VM *vm) {
    int argc = gui_argc(vm);
    const char *s = gui_str(vm, argc, 0);
    int x = (int)gui_num(vm, argc, 1), y = (int)gui_num(vm, argc, 2);
    int size = (int)gui_num(vm, argc, 3);
    uint32_t c = (uint32_t)gui_num(vm, argc, 4);
    int align = (int)gui_num(vm, argc, 6), width = (int)gui_num(vm, argc, 7);
    gui_drop(vm, argc);
    int approx = (int)strlen(s) * (size > 0 ? size : 18) / 3;
    if (align == 1) x += (width - approx) / 2;
    else if (align == 2) x += width - approx;
    text_add(x, y, s, size > 0 ? size : 18, c & 0xFFFFFFu);
    gui_touch(); gui_ret_int(vm, 1); return 1;
}

static int builtin_gui_clear_shapes(VM *vm)
{
    gui_drop(vm, gui_argc(vm));
    clear_shapes();
    gui_touch();
    gui_ret_int(vm, 1);
    return 1;
}

static int builtin_gui_clear_text(VM *vm)
{
    gui_drop(vm, gui_argc(vm));
    clear_texts();
    gui_touch();
    gui_ret_int(vm, 1);
    return 1;
}

static int builtin_gui_color_rgb(VM *vm)
{
    int argc = gui_argc(vm);
    int r = (int)gui_num(vm, argc, 0);
    int g = (int)gui_num(vm, argc, 1);
    int b = (int)gui_num(vm, argc, 2);
    gui_drop(vm, argc);
    gui_ret_int(vm, ((r & 255) << 16) | ((g & 255) << 8) | (b & 255));
    return 1;
}

/* --------------------------------------------------------------------- */
/* Images and sprites                                                     */
/* --------------------------------------------------------------------- */

static Sprite *sprite_find(const char *name)
{
    if (!name || !*name) return NULL;
    for (int i = 0; i < MAX_SPRITES; i++) {
        if (G.sprites[i].used && strcmp(G.sprites[i].name, name) == 0)
            return &G.sprites[i];
    }
    return NULL;
}

static Sprite *sprite_alloc(const char *name)
{
    Sprite *sp = sprite_find(name);
    if (sp) return sp;
    for (int i = 0; i < MAX_SPRITES; i++) {
        if (!G.sprites[i].used) {
            sp = &G.sprites[i];
            memset(sp, 0, sizeof *sp);
            sp->used = 1;
            snprintf(sp->name, sizeof sp->name, "%s", name);
            sp->canvas = -1;
            sp->visible = 1;
            sp->x = G.stage_created ? G.stage_w / 2.0 : 0;
            sp->y = G.stage_created ? G.stage_h / 2.0 : 0;
            return sp;
        }
    }
    return NULL;
}

static int builtin_gui_sprite(VM *vm)
{
    int argc = gui_argc(vm);
    /* Win32 order: gui_sprite(path, name).  Accept a one-argument form as a
     * name-only placeholder sprite so small scripts can still bind/draw it. */
    char path[512];
    char name[64];
    snprintf(path, sizeof path, "%s", gui_str(vm, argc, 0) ? gui_str(vm, argc, 0) : "");
    snprintf(name, sizeof name, "%s",
             argc >= 2 && gui_str(vm, argc, 1) ? gui_str(vm, argc, 1) : path);
    gui_drop(vm, argc);
    Sprite *sp = sprite_alloc(name);
    if (sp) {
        if (argc >= 2) snprintf(sp->image, sizeof sp->image, "%s", path);
        sp->visible = 1;
    }
    gui_ret_int(vm, sp ? 1 : 0);
    return 1;
}

static int builtin_gui_costume(VM *vm)
{
    int argc = gui_argc(vm);
    const char *name = gui_str(vm, argc, 0);
    Value v = gui_arg(vm, argc, 1);
    int cid = (v.type == VAL_STRING && v.sval) ? atoi(v.sval) : (int)gui_num(vm, argc, 1);
    gui_drop(vm, argc);
    Sprite *sp = sprite_alloc(name);
    if (!sp) {
        gui_ret_int(vm, 0);
        return 1;
    }
    sp->image[0] = '\0';
    sp->canvas = (cid >= 0 && cid < MAX_CANVASES && G.canvases[cid].used) ? cid : -1;
    gui_ret_int(vm, sp->canvas >= 0 ? 1 : 0);
    return 1;
}

static int builtin_gui_goto(VM *vm)
{
    int argc = gui_argc(vm);
    const char *name = gui_str(vm, argc, 0);
    double x = gui_num(vm, argc, 1);
    double y = gui_num(vm, argc, 2);
    gui_drop(vm, argc);
    Sprite *sp = sprite_find(name);
    if (sp) {
        sp->x = x;
        sp->y = y;
    }
    gui_ret_int(vm, sp ? 1 : 0);
    return 1;
}

static int builtin_gui_move(VM *vm)
{
    int argc = gui_argc(vm);
    const char *name = gui_str(vm, argc, 0);
    double dx = gui_num(vm, argc, 1);
    double dy = gui_num(vm, argc, 2);
    gui_drop(vm, argc);
    Sprite *sp = sprite_find(name);
    if (sp) {
        sp->x += dx;
        sp->y += dy;
    }
    gui_ret_int(vm, sp ? 1 : 0);
    return 1;
}

static int builtin_gui_show(VM *vm)
{
    int argc = gui_argc(vm);
    const char *name = gui_str(vm, argc, 0);
    gui_drop(vm, argc);
    Sprite *sp = sprite_alloc(name);
    if (sp) sp->visible = 1;
    gui_ret_int(vm, sp ? 1 : 0);
    return 1;
}

static int builtin_gui_hide(VM *vm)
{
    int argc = gui_argc(vm);
    const char *name = gui_str(vm, argc, 0);
    gui_drop(vm, argc);
    Sprite *sp = sprite_find(name);
    if (sp) sp->visible = 0;
    gui_ret_int(vm, sp ? 1 : 0);
    return 1;
}

static int builtin_show_image(VM *vm)
{
    int argc = gui_argc(vm);
    const char *path = gui_str(vm, argc, 0);
    ensure_stage(0, 0, NULL);
    Sprite *sp = sprite_alloc("image");
    if (!sp) {
        gui_drop(vm, argc);
        gui_ret_int(vm, 0);
        return 1;
    }
    snprintf(sp->image, sizeof sp->image, "%s", path);
    sp->canvas = -1;
    sp->visible = 1;
    sp->x = G.stage_w / 2.0;
    sp->y = G.stage_h / 2.0;
    sp->w = sp->h = 0;
    if (argc >= 3) {
        sp->x = gui_num(vm, argc, 1);
        sp->y = gui_num(vm, argc, 2);
    }
    if (argc >= 5) {
        sp->w = (int)gui_num(vm, argc, 3);
        sp->h = (int)gui_num(vm, argc, 4);
    }
    gui_drop(vm, argc);
    gui_touch();
    gui_ret_int(vm, 1);
    return 1;
}

static int builtin_hide_image(VM *vm)
{
    gui_drop(vm, gui_argc(vm));
    Sprite *sp = sprite_find("image");
    if (sp) sp->visible = 0;
    gui_ret_int(vm, 1);
    return 1;
}

/* --------------------------------------------------------------------- */
/* Canvas builtins                                                        */
/* --------------------------------------------------------------------- */

static int builtin_gui_canvas(VM *vm)
{
    int argc = gui_argc(vm);
    int w = (int)gui_num(vm, argc, 0);
    int h = (int)gui_num(vm, argc, 1);
    gui_drop(vm, argc);
    if (w < 1 || h < 1 || w > 8192 || h > 8192) {
        gui_ret_int(vm, -1);
        return 1;
    }
    uint64_t bytes = (uint64_t)w * (uint64_t)h * 4u;
    if (vm->limit_vram > 0 && (double)(G.vram_used + bytes) > vm->limit_vram) {
        fprintf(stderr, "[gui-sdl] gui_canvas: VRAM limit exceeded\n");
        gui_ret_int(vm, -1);
        return 1;
    }
    for (int i = 0; i < MAX_CANVASES; i++) {
        if (!G.canvases[i].used) {
            Canvas *c = &G.canvases[i];
            c->rgba = (uint8_t *)calloc((size_t)w * (size_t)h, 4);
            if (!c->rgba) {
                gui_ret_int(vm, -1);
                return 1;
            }
            c->used = 1;
            c->w = w;
            c->h = h;
            G.vram_used += bytes;
            gui_ret_int(vm, i);
            return 1;
        }
    }
    gui_ret_int(vm, -1);
    return 1;
}

static int builtin_gui_canvas_clear(VM *vm)
{
    int argc = gui_argc(vm);
    int id = (int)gui_num(vm, argc, 0);
    uint32_t color = argc >= 2 ? (uint32_t)gui_num(vm, argc, 1) & 0xFFFFFFu : 0;
    gui_drop(vm, argc);
    if (id < 0 || id >= MAX_CANVASES || !G.canvases[id].used) {
        gui_ret_int(vm, 0);
        return 1;
    }
    Canvas *c = &G.canvases[id];
    uint8_t r = (uint8_t)((color >> 16) & 0xFF);
    uint8_t g = (uint8_t)((color >> 8) & 0xFF);
    uint8_t b = (uint8_t)(color & 0xFF);
    uint8_t *p = c->rgba;
    size_t n = (size_t)c->w * (size_t)c->h;
    for (size_t i = 0; i < n; i++, p += 4) {
        p[0] = r;
        p[1] = g;
        p[2] = b;
        p[3] = 255;
    }
    gui_ret_int(vm, 1);
    return 1;
}

static int builtin_gui_px(VM *vm)
{
    int argc = gui_argc(vm);
    int id = (int)gui_num(vm, argc, 0);
    int x = (int)gui_num(vm, argc, 1);
    int y = (int)gui_num(vm, argc, 2);
    uint32_t color = (uint32_t)gui_num(vm, argc, 3) & 0xFFFFFFu;
    gui_drop(vm, argc);
    if (id < 0 || id >= MAX_CANVASES || !G.canvases[id].used) {
        gui_ret_int(vm, 0);
        return 1;
    }
    Canvas *c = &G.canvases[id];
    if (x < 0 || y < 0 || x >= c->w || y >= c->h) {
        gui_ret_int(vm, 0);
        return 1;
    }
    uint8_t *p = c->rgba + ((size_t)y * (size_t)c->w + (size_t)x) * 4u;
    p[0] = (uint8_t)((color >> 16) & 0xFF);
    p[1] = (uint8_t)((color >> 8) & 0xFF);
    p[2] = (uint8_t)(color & 0xFF);
    p[3] = 255;
    gui_ret_int(vm, 1);
    return 1;
}

static int builtin_gui_canvas_sprite(VM *vm)
{
    int argc = gui_argc(vm);
    int id = (int)gui_num(vm, argc, 0);
    const char *name = gui_str(vm, argc, 1);
    gui_drop(vm, argc);
    if (id < 0 || id >= MAX_CANVASES || !G.canvases[id].used) {
        gui_ret_int(vm, 0);
        return 1;
    }
    Sprite *sp = sprite_alloc(name);
    if (!sp) {
        gui_ret_int(vm, 0);
        return 1;
    }
    sp->image[0] = '\0';
    sp->canvas = id;
    sp->x = G.stage_w / 2.0;
    sp->y = G.stage_h / 2.0;
    sp->visible = 1;
    gui_ret_int(vm, 1);
    return 1;
}

static int builtin_gui_canvas_save(VM *vm)
{
    int argc = gui_argc(vm);
    int id = (int)gui_num(vm, argc, 0);
    const char *path = gui_str(vm, argc, 1);
    gui_drop(vm, argc);
    if (id < 0 || id >= MAX_CANVASES || !G.canvases[id].used) {
        gui_ret_int(vm, 0);
        return 1;
    }
    Canvas *c = &G.canvases[id];
    int ok = gui_sdl_save_rgba_bmp(path, c->rgba, c->w, c->h);
    gui_ret_int(vm, ok ? 1 : 0);
    return 1;
}

static int builtin_gui_vram_used(VM *vm)
{
    gui_drop(vm, gui_argc(vm));
    gui_ret_num(vm, (double)G.vram_used);
    return 1;
}

static int builtin_gui_vram_limit(VM *vm)
{
    int argc = gui_argc(vm);
    if (argc >= 1) vm->limit_vram = gui_num(vm, argc, 0);
    gui_drop(vm, argc);
    gui_ret_num(vm, vm->limit_vram);
    return 1;
}

/* --------------------------------------------------------------------- */
/* Noise / 2D layer                                                       */
/* --------------------------------------------------------------------- */

static double hash2(uint32_t x, uint32_t y, uint32_t seed)
{
    uint32_t h = x * 374761393u + y * 668265263u + seed * 2147483647u;
    h = (h ^ (h >> 13)) * 1274126177u;
    h ^= h >> 16;
    return (double)h / 4294967296.0;
}

static double smoothstep(double t) { return t * t * (3.0 - 2.0 * t); }

static double value_noise(double x, double y, uint32_t seed)
{
    double fx = floor(x), fy = floor(y);
    int ix = (int)fx, iy = (int)fy;
    double tx = smoothstep(x - fx), ty = smoothstep(y - fy);
    double a = hash2((uint32_t)ix, (uint32_t)iy, seed);
    double b = hash2((uint32_t)(ix + 1), (uint32_t)iy, seed);
    double c = hash2((uint32_t)ix, (uint32_t)(iy + 1), seed);
    double d = hash2((uint32_t)(ix + 1), (uint32_t)(iy + 1), seed);
    double top = a + (b - a) * tx;
    double bot = c + (d - c) * tx;
    return top + (bot - top) * ty;
}

static int builtin_noise2d(VM *vm)
{
    int argc = gui_argc(vm);
    double x = gui_num(vm, argc, 0);
    double y = gui_num(vm, argc, 1);
    uint32_t seed = argc >= 3 ? (uint32_t)gui_num(vm, argc, 2) : 1337u;
    gui_drop(vm, argc);
    double v = value_noise(x, y, seed);
    if (v < 0) v = 0;
    if (v > 1) v = 1;
    gui_ret_num(vm, v);
    return 1;
}

static void world_to_screen(double wx, double wy, double *sx, double *sy)
{
    double cx = G.stage_w / 2.0, cy = G.stage_h / 2.0;
    *sx = (wx - G.cam_x) * G.cam_zoom + cx;
    *sy = (wy - G.cam_y) * G.cam_zoom + cy;
}

static int builtin_im2d_init(VM *vm)
{
    int argc = gui_argc(vm);
    int w = 0, h = 0, interval = 0;
    if (argc >= 3) {
        w = (int)gui_num(vm, argc, 0);
        h = (int)gui_num(vm, argc, 1);
        interval = (int)gui_num(vm, argc, 2);
    } else if (argc == 2) {
        w = (int)gui_num(vm, argc, 0);
        h = (int)gui_num(vm, argc, 1);
        interval = vm->im2d_interval_ms > 0 ? vm->im2d_interval_ms : 16;
    } else if (argc == 1) {
        interval = (int)gui_num(vm, argc, 0);
    }
    gui_drop(vm, argc);
    if (w > 0 && h > 0) ensure_stage(w, h, NULL);
    if (interval >= 0) vm->im2d_interval_ms = interval;
    vm->im2d_ready = 1;
    vm->im2d_next_frame = 0;
    G.dt = 0;
    G.last_present_ms = gui_sdl_now_ms();
    gui_ret_int(vm, 1);
    return 1;
}

static int builtin_im2d_camera(VM *vm)
{
    int argc = gui_argc(vm);
    G.cam_x = gui_num(vm, argc, 0);
    G.cam_y = gui_num(vm, argc, 1);
    G.cam_zoom = argc >= 3 ? gui_num(vm, argc, 2) : 1.0;
    if (G.cam_zoom <= 0) G.cam_zoom = 1.0;
    gui_drop(vm, argc);
    gui_ret_int(vm, 1);
    return 1;
}

static int builtin_im2d_goto_scene(VM *vm)
{
    int argc = gui_argc(vm);
    const char *name = gui_str(vm, argc, 0);
    gui_drop(vm, argc);
    snprintf(G.scene, sizeof G.scene, "%s", name ? name : "");
    snprintf(vm->im2d_scene, sizeof vm->im2d_scene, "%s", name ? name : "");
    gui_ret_int(vm, 1);
    return 1;
}

static int builtin_im2d_dt(VM *vm)
{
    gui_drop(vm, gui_argc(vm));
    gui_ret_num(vm, G.dt);
    return 1;
}

static int builtin_im2d_cam_x(VM *vm)
{
    gui_drop(vm, gui_argc(vm));
    gui_ret_num(vm, G.cam_x);
    return 1;
}

static int builtin_im2d_cam_y(VM *vm)
{
    gui_drop(vm, gui_argc(vm));
    gui_ret_num(vm, G.cam_y);
    return 1;
}

static int builtin_im2d_cam_zoom(VM *vm)
{
    gui_drop(vm, gui_argc(vm));
    gui_ret_num(vm, G.cam_zoom);
    return 1;
}

static int builtin_im2d_world_to_screen(VM *vm)
{
    int argc = gui_argc(vm);
    double wx = gui_num(vm, argc, 0);
    double wy = gui_num(vm, argc, 1);
    gui_drop(vm, argc);
    double sx = 0, sy = 0;
    world_to_screen(wx, wy, &sx, &sy);
    int aidx = vm_array_new(vm);
    Value v;
    memset(&v, 0, sizeof v);
    v.type = VAL_FLOAT;
    v.fval = sx;
    vm_array_push(vm, aidx, &v);
    memset(&v, 0, sizeof v);
    v.type = VAL_FLOAT;
    v.fval = sy;
    vm_array_push(vm, aidx, &v);
    Value arr;
    memset(&arr, 0, sizeof arr);
    arr.type = VAL_ARRAY;
    arr.ival = aidx + 1;
    vm_cur_set_sp(vm, vm_cur_sp(vm) + 1);
    vm_cur_stack(vm)[vm_cur_sp(vm)] = arr;
    return 1;
}

static int builtin_im2d_draw_sprite(VM *vm)
{
    int argc = gui_argc(vm);
    const char *name = gui_str(vm, argc, 0);
    Sprite *sp = sprite_find(name);
    if (sp) {
        if (argc >= 3) {
            sp->x = gui_num(vm, argc, 1);
            sp->y = gui_num(vm, argc, 2);
        }
        sp->visible = 1;
        double sx = 0, sy = 0;
        world_to_screen(sp->x, sp->y, &sx, &sy);
        sp->x = sx;
        sp->y = sy;
    }
    gui_drop(vm, argc);
    gui_touch();
    gui_ret_int(vm, sp ? 1 : 0);
    return 1;
}

static int builtin_im2d_draw_rect(VM *vm)
{
    int argc = gui_argc(vm);
    double wx = gui_num(vm, argc, 0);
    double wy = gui_num(vm, argc, 1);
    double ww = gui_num(vm, argc, 2);
    double wh = gui_num(vm, argc, 3);
    uint32_t color = argc >= 5 ? (uint32_t)gui_num(vm, argc, 4) & 0xFFFFFFu
                               : 0xFFFFFFu;
    gui_drop(vm, argc);
    double sx = 0, sy = 0;
    world_to_screen(wx, wy, &sx, &sy);
    shape_add(0, (int)sx, (int)sy, (int)(ww * G.cam_zoom),
              (int)(wh * G.cam_zoom), color, 0);
    gui_touch();
    gui_ret_int(vm, 1);
    return 1;
}

/* --------------------------------------------------------------------- */
/* Broadcast / bind (compiler GUI lowering support)                       */
/* --------------------------------------------------------------------- */

static int builtin_gui_broadcast(VM *vm)
{
    int argc = gui_argc(vm);
    const char *msg = gui_str(vm, argc, 0);
    gui_drop(vm, argc);
    if (!msg || !*msg) {
        gui_ret_int(vm, 0);
        return 1;
    }
    if (G.broadcast_count >= MAX_BROADCAST) {
        memmove(G.broadcasts[0], G.broadcasts[1],
                sizeof G.broadcasts[0] * (MAX_BROADCAST - 1));
        G.broadcast_count = MAX_BROADCAST - 1;
    }
    snprintf(G.broadcasts[G.broadcast_count], MAX_BROADCAST_LEN, "%s", msg);
    G.broadcast_count++;
    gui_ret_int(vm, 1);
    return 1;
}

static int broadcast_take(const char *name)
{
    if (!name || !*name) return 0;
    for (int i = 0; i < G.broadcast_count; i++) {
        if (strcmp(G.broadcasts[i], name) == 0) {
            memmove(G.broadcasts[i], G.broadcasts[i + 1],
                    sizeof G.broadcasts[0] * (G.broadcast_count - 1 - i));
            G.broadcast_count--;
            return 1;
        }
    }
    return 0;
}

static int builtin_gui_wait_broadcast(VM *vm)
{
    int argc = gui_argc(vm);
    const char *name = gui_str(vm, argc, 0);
    char want[MAX_BROADCAST_LEN];
    snprintf(want, sizeof want, "%s", name ? name : "");
    gui_drop(vm, argc);
    if (G.stage_created) {
        for (;;) {
            gui_sdl_pump_events();
            gui_present();
            if (broadcast_take(want)) {
                gui_ret_int(vm, 1);
                return 1;
            }
            if (gui_sdl_quit_requested() || gui_sdl_escape_pressed() ||
                !gui_sdl_is_open() || gui_time_abort(vm)) {
                break;
            }
            gui_sdl_sleep_ms(10);
        }
    } else if (broadcast_take(want)) {
        gui_ret_int(vm, 1);
        return 1;
    }
    gui_ret_int(vm, 0);
    return 1;
}

static int builtin_gui_bind(VM *vm)
{
    int argc = gui_argc(vm);
    const char *name = gui_str(vm, argc, 0);
    gui_drop(vm, argc);
    /* Binding is advisory: sprite builtins already take explicit names. */
    if (name && *name) {
        Sprite *sp = sprite_alloc(name);
        if (sp) sp->visible = 1;
    }
    gui_ret_int(vm, 1);
    return 1;
}

/* --------------------------------------------------------------------- */
/* Input, timing, misc                                                    */
/* --------------------------------------------------------------------- */

static int builtin_key(VM *vm)
{
    int argc = gui_argc(vm);
    const char *name = gui_str(vm, argc, 0);
    gui_drop(vm, argc);
    gui_ret_int(vm, gui_sdl_key_down(name));
    return 1;
}

static int builtin_mouse_x(VM *vm)
{
    gui_drop(vm, gui_argc(vm));
    gui_ret_int(vm, gui_sdl_mouse_x());
    return 1;
}

static int builtin_mouse_y(VM *vm)
{
    gui_drop(vm, gui_argc(vm));
    gui_ret_int(vm, gui_sdl_mouse_y());
    return 1;
}

static int builtin_mouse_down(VM *vm)
{
    gui_drop(vm, gui_argc(vm));
    gui_ret_int(vm, gui_sdl_mouse_down());
    return 1;
}

static int builtin_clicked(VM *vm)
{
    gui_drop(vm, gui_argc(vm));
    gui_ret_int(vm, gui_sdl_mouse_clicked());
    return 1;
}

static int builtin_click_x(VM *vm)
{
    gui_drop(vm, gui_argc(vm));
    gui_ret_int(vm, gui_sdl_click_x());
    return 1;
}

static int builtin_click_y(VM *vm)
{
    gui_drop(vm, gui_argc(vm));
    gui_ret_int(vm, gui_sdl_click_y());
    return 1;
}

static int builtin_wheel(VM *vm)
{
    gui_drop(vm, gui_argc(vm));
    gui_ret_int(vm, gui_sdl_wheel());
    return 1;
}

static int builtin_timer(VM *vm)
{
    gui_drop(vm, gui_argc(vm));
    uint64_t now = im_platform_now_ms();
    uint64_t base = G.stage_created ? G.start_ms : 0;
    gui_ret_num(vm, (double)(now - base) / 1000.0);
    return 1;
}

static int builtin_screenshot(VM *vm)
{
    int argc = gui_argc(vm);
    const char *path = gui_str(vm, argc, 0);
    gui_drop(vm, argc);
    if (G.stage_created) gui_present();
    int ok = gui_sdl_snapshot(path);
    gui_ret_int(vm, ok);
    return 1;
}

/* --------------------------------------------------------------------- */
/* Registration                                                           */
/* --------------------------------------------------------------------- */

static const struct {
    const char *name;
    BuiltinFunc fn;
} GUI_BUILTINS[] = {
    {"window", builtin_window},
    {"show_image", builtin_show_image},
    {"hide_image", builtin_hide_image},
    {"gui_wait", builtin_gui_wait},
    {"gui_stage", builtin_gui_stage},
    {"gui_resize", builtin_gui_resize},
    {"gui_quit", builtin_gui_quit},
    {"gui_quit_on_escape", builtin_gui_quit_on_escape},
    {"gui_width", builtin_gui_width},
    {"gui_viewport", builtin_gui_viewport},
    {"gui_height", builtin_gui_height},
    {"gui_screen_w", builtin_gui_width},
    {"gui_screen_h", builtin_gui_height},
    {"gui_title", builtin_gui_title},
    {"gui_background", builtin_gui_background},
    {"gui_frame_interval", builtin_gui_frame_interval},

    {"gui_rect", builtin_gui_rect},
    {"gui_fill_rect", builtin_gui_fill_rect},
    {"gui_fill_rrect", builtin_gui_fill_rrect},
    {"gui_stroke_rrect", builtin_gui_stroke_rrect},
    {"gui_gradient_v", builtin_gui_gradient_v},
    {"gui_radial_glow", builtin_gui_radial_glow},
    {"gui_shadow_rrect", builtin_gui_shadow_rrect},
    {"gui_fill_circle", builtin_gui_fill_circle},
    {"gui_rrect_gradient", builtin_gui_rrect_gradient},
    {"gui_text_styled", builtin_gui_text_styled},
    {"gui_frame", builtin_gui_frame},
    {"gui_hline", builtin_gui_hline},
    {"gui_vline", builtin_gui_vline},
    {"gui_circle", builtin_gui_circle},
    {"gui_panel", builtin_gui_panel},
    {"gui_text", builtin_gui_text},
    {"gui_text_a", builtin_gui_text_a},
    {"gui_clear_shapes", builtin_gui_clear_shapes},
    {"gui_clear_text", builtin_gui_clear_text},
    {"gui_color_rgb", builtin_gui_color_rgb},

    {"gui_sprite", builtin_gui_sprite},
    {"gui_costume", builtin_gui_costume},
    {"gui_goto", builtin_gui_goto},
    {"gui_move", builtin_gui_move},
    {"gui_show", builtin_gui_show},
    {"gui_hide", builtin_gui_hide},

    {"gui_canvas", builtin_gui_canvas},
    {"gui_canvas_clear", builtin_gui_canvas_clear},
    {"gui_px", builtin_gui_px},
    {"gui_canvas_sprite", builtin_gui_canvas_sprite},
    {"gui_canvas_save", builtin_gui_canvas_save},
    {"gui_vram_used", builtin_gui_vram_used},
    {"gui_vram_limit", builtin_gui_vram_limit},

    {"noise2d", builtin_noise2d},
    {"im2d_init", builtin_im2d_init},
    {"im2d_camera", builtin_im2d_camera},
    {"im2d_goto_scene", builtin_im2d_goto_scene},
    {"im2d_dt", builtin_im2d_dt},
    {"im2d_cam_x", builtin_im2d_cam_x},
    {"im2d_cam_y", builtin_im2d_cam_y},
    {"im2d_cam_zoom", builtin_im2d_cam_zoom},
    {"im2d_world_to_screen", builtin_im2d_world_to_screen},
    {"im2d_draw_sprite", builtin_im2d_draw_sprite},
    {"im2d_draw_rect", builtin_im2d_draw_rect},

    {"gui_broadcast", builtin_gui_broadcast},
    {"gui_wait_broadcast", builtin_gui_wait_broadcast},
    {"gui_bind", builtin_gui_bind},

    {"key", builtin_key},
    {"mouse_x", builtin_mouse_x},
    {"mouse_y", builtin_mouse_y},
    {"mouse_down", builtin_mouse_down},
    {"clicked", builtin_clicked},
    {"gui_clicked", builtin_clicked},
    {"click_x", builtin_click_x},
    {"click_y", builtin_click_y},
    {"wheel", builtin_wheel},
    {"gui_wheel", builtin_wheel},
    {"timer", builtin_timer},
    {"screenshot", builtin_screenshot},
};

void gui_mod_register(VM *vm)
{
    memset(&G, 0, sizeof G);
    G.vm = vm;
    G.cam_zoom = 1.0;
    G.background = 0x000000;
    for (int i = 0; i < MAX_SPRITES; i++) G.sprites[i].canvas = -1;

    for (size_t i = 0; i < sizeof(GUI_BUILTINS) / sizeof(GUI_BUILTINS[0]); i++) {
        vm_register_builtin(vm, GUI_BUILTINS[i].name, GUI_BUILTINS[i].fn);
    }

    /* -1 means "not set by the script"; keep 0 meaning unlimited as the VM
     * default so existing script resource declarations are preserved. */
    if (vm->limit_vram <= 0) vm->limit_vram = 0;
}
