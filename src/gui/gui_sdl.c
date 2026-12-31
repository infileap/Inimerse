/* gui_sdl.c -- SDL3/SDL3_ttf/SDL3_image backend for the advisory GUI module.
 *
 * Everything here is single-threaded: the VM runs on the main thread and so
 * does SDL, which is what the platform asks for.  Geometry is stored in an
 * offscreen RGBA32 target of a fixed logical size so window resizes never
 * disturb the script-visible coordinate system.
 */
#include "gui_sdl.h"

#include <SDL3/SDL.h>
#include <SDL3_ttf/SDL_ttf.h>
#include <SDL3_image/SDL_image.h>

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

#define GUI_MAX_TEXT_CACHE 128
#define GUI_MAX_IMAGE_CACHE 64
#define GUI_MAX_FONTS 16

typedef struct {
    char *text;
    int size;
    uint32_t rgb;
    SDL_Texture *tex;
    int w, h;
    uint64_t last_used;
} TextCacheEntry;

typedef struct {
    char *path;
    SDL_Texture *tex;
    int w, h;
    int failed;
} ImageCacheEntry;

static struct {
    int initialized;
    int sdl_inited;
    int ttf_inited;
    int open;
    int quitting;
    int escape;
    int width, height;
    int click_pending;
    float click_win_x, click_win_y;
    int wheel;
    uint64_t start_ms;

    SDL_Window *window;
    SDL_Renderer *renderer;
    SDL_Texture *frame;
} S;

static TextCacheEntry g_text_cache[GUI_MAX_TEXT_CACHE];
static uint64_t g_text_tick = 0;
static ImageCacheEntry g_image_cache[GUI_MAX_IMAGE_CACHE];

static char g_font_path[1024];
static int g_font_resolved = 0;
static TTF_Font *g_fonts[GUI_MAX_FONTS];
static int g_font_sizes[GUI_MAX_FONTS];
static int g_font_count = 0;

static int file_exists(const char *path)
{
    FILE *f = fopen(path, "rb");
    if (!f) return 0;
    fclose(f);
    return 1;
}

static void resolve_font_path(void)
{
    if (g_font_resolved) return;

    const char *env = getenv("INIMERSE_GUI_FONT");
    if (env && *env && file_exists(env)) {
        snprintf(g_font_path, sizeof g_font_path, "%s", env);
        g_font_resolved = 1;
        return;
    }

    static const char *candidates[] = {
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        NULL
    };
    for (int i = 0; candidates[i]; i++) {
        if (file_exists(candidates[i])) {
            snprintf(g_font_path, sizeof g_font_path, "%s", candidates[i]);
            g_font_resolved = 1;
            return;
        }
    }

    /* Last resort: ask fontconfig for a Simplified-Chinese sans face. */
    FILE *p = popen("fc-match -f '%{file}' 'sans:lang=zh' 2>/dev/null", "r");
    if (p) {
        char line[1024];
        if (fgets(line, sizeof line, p)) {
            size_t n = strlen(line);
            while (n > 0 && (line[n - 1] == '\n' || line[n - 1] == '\r' ||
                             line[n - 1] == ' ' || line[n - 1] == '\t'))
                line[--n] = '\0';
            if (n > 0 && file_exists(line)) {
                snprintf(g_font_path, sizeof g_font_path, "%s", line);
                g_font_resolved = 1;
            }
        }
        pclose(p);
    }
    if (!g_font_resolved) {
        g_font_path[0] = '\0';
        g_font_resolved = 1;
        fprintf(stderr, "[gui-sdl] no usable font found (set INIMERSE_GUI_FONT "
                        "to a .ttf/.ttc/.otf); text rendering disabled\n");
    }
}

const char *gui_sdl_font_path(void)
{
    resolve_font_path();
    return g_font_path;
}

int gui_sdl_text_available(void)
{
    resolve_font_path();
    return S.ttf_inited && g_font_path[0] != '\0';
}

static TTF_Font *get_font(int pixel_size)
{
    if (!S.ttf_inited || !g_font_path[0]) return NULL;
    if (pixel_size < 6) pixel_size = 6;
    if (pixel_size > 256) pixel_size = 256;
    for (int i = 0; i < g_font_count; i++) {
        if (g_font_sizes[i] == pixel_size) return g_fonts[i];
    }
    if (g_font_count >= GUI_MAX_FONTS) return g_fonts[0];
    TTF_Font *font = TTF_OpenFont(g_font_path, (float)pixel_size);
    if (!font) {
        fprintf(stderr, "[gui-sdl] TTF_OpenFont(%s, %d) failed: %s\n",
                g_font_path, pixel_size, SDL_GetError());
        return NULL;
    }
    g_fonts[g_font_count] = font;
    g_font_sizes[g_font_count] = pixel_size;
    g_font_count++;
    return font;
}

static void set_draw_color(uint32_t rgb, Uint8 alpha)
{
    if (!S.renderer) return;
    SDL_SetRenderDrawColor(S.renderer, (Uint8)((rgb >> 16) & 0xFF),
                           (Uint8)((rgb >> 8) & 0xFF), (Uint8)(rgb & 0xFF),
                           alpha);
}

int gui_sdl_open(int width, int height, const char *title)
{
    if (width <= 0) width = 800;
    if (height <= 0) height = 600;
    if (width > 16384) width = 16384;
    if (height > 16384) height = 16384;

    if (!S.initialized) {
        memset(&S, 0, sizeof S);
        S.initialized = 1;
        S.start_ms = SDL_GetTicks();
        if (!SDL_Init(SDL_INIT_VIDEO | SDL_INIT_EVENTS)) {
            fprintf(stderr, "[gui-sdl] SDL_Init(video) failed: %s; running "
                            "headless\n", SDL_GetError());
        } else {
            S.sdl_inited = 1;
            if (!TTF_Init()) {
                fprintf(stderr, "[gui-sdl] TTF_Init failed: %s; text "
                                "rendering disabled\n", SDL_GetError());
            } else {
                S.ttf_inited = 1;
            }
        }
    }

    if (S.sdl_inited) {
        if (!S.window) {
            S.window = SDL_CreateWindow(title && *title ? title : "Inimerse",
                                        width, height, SDL_WINDOW_RESIZABLE);
            if (!S.window) {
                fprintf(stderr, "[gui-sdl] SDL_CreateWindow failed: %s; "
                                "running headless\n", SDL_GetError());
            } else {
                /* Prefer the CPU software renderer: this stack is a CPU
                 * RGBA prototype, and the software driver is the most
                 * portable option on headless/remote Linux (GPU drivers may
                 * be absent or blocked).  Fall back to SDL's default choice
                 * if the software renderer is not built in. */
                S.renderer = SDL_CreateRenderer(S.window, "software");
                if (!S.renderer) {
                    S.renderer = SDL_CreateRenderer(S.window, NULL);
                }
                if (!S.renderer) {
                    fprintf(stderr, "[gui-sdl] no SDL renderer: %s; running "
                                    "headless\n", SDL_GetError());
                } else {
                    SDL_SetRenderDrawBlendMode(S.renderer, SDL_BLENDMODE_BLEND);
                }
            }
        } else {
            SDL_SetWindowTitle(S.window, title && *title ? title : "Inimerse");
            SDL_SetWindowSize(S.window, width, height);
        }
        if (S.renderer) {
            if (S.frame) SDL_DestroyTexture(S.frame);
            S.frame = SDL_CreateTexture(S.renderer, SDL_PIXELFORMAT_RGBA32,
                                        SDL_TEXTUREACCESS_TARGET, width, height);
            if (!S.frame) {
                fprintf(stderr, "[gui-sdl] offscreen texture unavailable: %s; "
                                "drawing directly to the window\n",
                        SDL_GetError());
            }
        }
    }

    S.width = width;
    S.height = height;
    S.open = 1;
    S.quitting = 0;
    S.escape = 0;
    S.click_pending = 0;
    S.wheel = 0;
    return 1;
}

static void free_text_cache(void)
{
    for (int i = 0; i < GUI_MAX_TEXT_CACHE; i++) {
        if (g_text_cache[i].text) free(g_text_cache[i].text);
        if (g_text_cache[i].tex) SDL_DestroyTexture(g_text_cache[i].tex);
        memset(&g_text_cache[i], 0, sizeof g_text_cache[i]);
    }
}

static void free_image_cache(void)
{
    for (int i = 0; i < GUI_MAX_IMAGE_CACHE; i++) {
        if (g_image_cache[i].path) free(g_image_cache[i].path);
        if (g_image_cache[i].tex) SDL_DestroyTexture(g_image_cache[i].tex);
        memset(&g_image_cache[i], 0, sizeof g_image_cache[i]);
    }
}

void gui_sdl_close(void)
{
    if (!S.initialized) return;

    free_text_cache();
    free_image_cache();
    for (int i = 0; i < g_font_count; i++) {
        if (g_fonts[i]) TTF_CloseFont(g_fonts[i]);
        g_fonts[i] = NULL;
        g_font_sizes[i] = 0;
    }
    g_font_count = 0;

    if (S.frame) SDL_DestroyTexture(S.frame);
    S.frame = NULL;
    if (S.renderer) SDL_DestroyRenderer(S.renderer);
    S.renderer = NULL;
    if (S.window) SDL_DestroyWindow(S.window);
    S.window = NULL;
    if (S.ttf_inited) TTF_Quit();
    S.ttf_inited = 0;
    if (S.sdl_inited) SDL_Quit();
    S.sdl_inited = 0;
    S.open = 0;
    S.initialized = 0;
    S.quitting = 0;
    S.escape = 0;
}

int gui_sdl_is_open(void) { return S.open; }
int gui_sdl_renderer_active(void) { return S.open && S.renderer != NULL; }
int gui_sdl_width(void) { return S.open ? S.width : 0; }
int gui_sdl_height(void) { return S.open ? S.height : 0; }

void gui_sdl_set_title(const char *title)
{
    if (S.window && title) SDL_SetWindowTitle(S.window, title);
}

uint64_t gui_sdl_now_ms(void) { return SDL_GetTicks(); }
void gui_sdl_sleep_ms(unsigned int ms) { SDL_Delay(ms); }

static int window_to_frame_x(float wx)
{
    int ww = 0, wh = 0;
    if (!S.window) return (int)wx;
    SDL_GetWindowSize(S.window, &ww, &wh);
    if (ww <= 0 || S.width <= 0) return (int)wx;
    return (int)(wx * (float)S.width / (float)ww);
}

static int window_to_frame_y(float wy)
{
    int ww = 0, wh = 0;
    if (!S.window) return (int)wy;
    SDL_GetWindowSize(S.window, &ww, &wh);
    if (wh <= 0 || S.height <= 0) return (int)wy;
    return (int)(wy * (float)S.height / (float)wh);
}

static SDL_Scancode scancode_for_name(const char *name)
{
    if (!name || !name[0]) return SDL_SCANCODE_UNKNOWN;
    static const struct { const char *n; SDL_Scancode sc; } aliases[] = {
        {"left", SDL_SCANCODE_LEFT}, {"right", SDL_SCANCODE_RIGHT},
        {"up", SDL_SCANCODE_UP}, {"down", SDL_SCANCODE_DOWN},
        {"space", SDL_SCANCODE_SPACE}, {"enter", SDL_SCANCODE_RETURN},
        {"return", SDL_SCANCODE_RETURN}, {"tab", SDL_SCANCODE_TAB},
        {"esc", SDL_SCANCODE_ESCAPE}, {"escape", SDL_SCANCODE_ESCAPE},
        {"backspace", SDL_SCANCODE_BACKSPACE},
        {"delete", SDL_SCANCODE_DELETE}, {"del", SDL_SCANCODE_DELETE},
        {"shift", SDL_SCANCODE_LSHIFT}, {"ctrl", SDL_SCANCODE_LCTRL},
        {"control", SDL_SCANCODE_LCTRL}, {"alt", SDL_SCANCODE_LALT},
        {"caps", SDL_SCANCODE_CAPSLOCK}, {"capslock", SDL_SCANCODE_CAPSLOCK},
        {"home", SDL_SCANCODE_HOME}, {"end", SDL_SCANCODE_END},
        {"pageup", SDL_SCANCODE_PAGEUP}, {"pagedown", SDL_SCANCODE_PAGEDOWN},
        {NULL, SDL_SCANCODE_UNKNOWN}
    };
    for (int i = 0; aliases[i].n; i++) {
        if (strcasecmp(name, aliases[i].n) == 0) return aliases[i].sc;
    }
    if (name[0] && !name[1]) {
        char c = name[0];
        if (c >= 'a' && c <= 'z') return (SDL_Scancode)(SDL_SCANCODE_A + (c - 'a'));
        if (c >= 'A' && c <= 'Z') return (SDL_Scancode)(SDL_SCANCODE_A + (c - 'A'));
        if (c >= '1' && c <= '9') return (SDL_Scancode)(SDL_SCANCODE_1 + (c - '1'));
        if (c == '0') return SDL_SCANCODE_0;
    }
    return SDL_GetScancodeFromName(name);
}

int gui_sdl_pump_events(void)
{
    if (!S.sdl_inited) return S.quitting;
    SDL_Event ev;
    while (SDL_PollEvent(&ev)) {
        switch (ev.type) {
        case SDL_EVENT_QUIT:
            S.quitting = 1;
            break;
        case SDL_EVENT_WINDOW_CLOSE_REQUESTED:
            S.quitting = 1;
            break;
        case SDL_EVENT_KEY_DOWN:
            if (ev.key.key == SDLK_ESCAPE) S.escape = 1;
            break;
        case SDL_EVENT_MOUSE_BUTTON_DOWN:
            if (ev.button.button == SDL_BUTTON_LEFT) {
                S.click_pending = 1;
                S.click_win_x = ev.button.x;
                S.click_win_y = ev.button.y;
            }
            break;
        case SDL_EVENT_MOUSE_WHEEL:
            S.wheel += (int)ev.wheel.y;
            break;
        default:
            break;
        }
    }
    return S.quitting;
}

int gui_sdl_quit_requested(void) { return S.quitting; }
void gui_sdl_request_quit(void) { S.quitting = 1; }
int gui_sdl_escape_pressed(void) { return S.escape; }

int gui_sdl_key_down(const char *name)
{
    if (!S.sdl_inited) return 0;
    SDL_Scancode sc = scancode_for_name(name);
    if (sc == SDL_SCANCODE_UNKNOWN) return 0;
    SDL_PumpEvents();
    int n = 0;
    const bool *keys = SDL_GetKeyboardState(&n);
    if (!keys || (int)sc >= n) return 0;
    return keys[sc] ? 1 : 0;
}

int gui_sdl_mouse_x(void)
{
    if (!S.sdl_inited) return 0;
    float x = 0, y = 0;
    SDL_PumpEvents();
    SDL_GetMouseState(&x, &y);
    return window_to_frame_x(x);
}

int gui_sdl_mouse_y(void)
{
    if (!S.sdl_inited) return 0;
    float x = 0, y = 0;
    SDL_PumpEvents();
    SDL_GetMouseState(&x, &y);
    return window_to_frame_y(y);
}

int gui_sdl_mouse_down(void)
{
    if (!S.sdl_inited) return 0;
    float x = 0, y = 0;
    SDL_PumpEvents();
    SDL_MouseButtonFlags flags = SDL_GetMouseState(&x, &y);
    return (flags & SDL_BUTTON_LMASK) ? 1 : 0;
}

int gui_sdl_mouse_clicked(void)
{
    if (!S.sdl_inited) return 0;
    gui_sdl_pump_events();
    if (!S.click_pending) return 0;
    S.click_pending = 0;
    return 1;
}

int gui_sdl_click_x(void)
{
    return window_to_frame_x(S.click_win_x);
}

int gui_sdl_click_y(void)
{
    return window_to_frame_y(S.click_win_y);
}

int gui_sdl_wheel(void)
{
    if (!S.sdl_inited) return 0;
    gui_sdl_pump_events();
    int v = S.wheel;
    S.wheel = 0;
    return v;
}

void gui_sdl_frame_begin(void)
{
    if (!S.open || !S.renderer) return;
    if (S.frame) SDL_SetRenderTarget(S.renderer, S.frame);
    else SDL_SetRenderTarget(S.renderer, NULL);
    set_draw_color(0x000000, 255);
    SDL_RenderClear(S.renderer);
}

void gui_sdl_frame_end(void)
{
    if (!S.open || !S.renderer) return;
    if (S.frame) {
        SDL_SetRenderTarget(S.renderer, NULL);
        set_draw_color(0x000000, 255);
        SDL_RenderClear(S.renderer);
        SDL_RenderTexture(S.renderer, S.frame, NULL, NULL);
    }
    SDL_RenderPresent(S.renderer);
}

void gui_sdl_draw_rect(int x, int y, int w, int h, uint32_t rgb)
{
    if (!S.open || !S.renderer || w <= 0 || h <= 0) return;
    set_draw_color(rgb, 255);
    SDL_FRect r = {(float)x, (float)y, (float)w, (float)h};
    SDL_RenderFillRect(S.renderer, &r);
}

void gui_sdl_draw_frame(int x, int y, int w, int h, uint32_t rgb)
{
    if (!S.open || !S.renderer || w <= 0 || h <= 0) return;
    int t = 1;
    set_draw_color(rgb, 255);
    SDL_FRect top = {(float)x, (float)y, (float)w, (float)t};
    SDL_FRect bottom = {(float)x, (float)(y + h - t), (float)w, (float)t};
    SDL_FRect left = {(float)x, (float)y, (float)t, (float)h};
    SDL_FRect right = {(float)(x + w - t), (float)y, (float)t, (float)h};
    SDL_RenderFillRect(S.renderer, &top);
    SDL_RenderFillRect(S.renderer, &bottom);
    SDL_RenderFillRect(S.renderer, &left);
    SDL_RenderFillRect(S.renderer, &right);
}

void gui_sdl_draw_circle(int cx, int cy, int radius, uint32_t rgb)
{
    if (!S.open || !S.renderer || radius < 0) return;
    set_draw_color(rgb, 255);
    if (radius == 0) {
        SDL_FRect r = {(float)cx, (float)cy, 1.0f, 1.0f};
        SDL_RenderFillRect(S.renderer, &r);
        return;
    }
    for (int dy = -radius; dy <= radius; dy++) {
        int dx = (int)sqrt((double)(radius * radius - dy * dy));
        SDL_FRect r = {(float)(cx - dx), (float)(cy + dy),
                       (float)(2 * dx + 1), 1.0f};
        SDL_RenderFillRect(S.renderer, &r);
    }
}

void gui_sdl_draw_line(int x1, int y1, int x2, int y2, uint32_t rgb)
{
    if (!S.open || !S.renderer) return;
    set_draw_color(rgb, 255);
    SDL_RenderLine(S.renderer, (float)x1, (float)y1, (float)x2, (float)y2);
}

static void draw_text_fallback(int x, int y, const char *utf8, int pixel_size,
                               uint32_t rgb)
{
    if (!S.renderer) return;
    int len = (int)strlen(utf8);
    if (len <= 0) return;
    float w = (float)len * (float)pixel_size * 0.55f;
    float h = (float)pixel_size * 0.75f;
    set_draw_color(rgb, 160);
    SDL_FRect r = {(float)x, (float)y, w, h};
    SDL_RenderFillRect(S.renderer, &r);
}

void gui_sdl_draw_text(int x, int y, const char *utf8, int pixel_size,
                       uint32_t rgb)
{
    if (!S.open || !S.renderer || !utf8 || !utf8[0]) return;
    if (pixel_size <= 0) pixel_size = 18;
    resolve_font_path();
    TTF_Font *font = get_font(pixel_size);
    if (!font) {
        draw_text_fallback(x, y, utf8, pixel_size, rgb);
        return;
    }

    TextCacheEntry *slot = NULL;
    uint64_t oldest = ~(uint64_t)0;
    for (int i = 0; i < GUI_MAX_TEXT_CACHE; i++) {
        TextCacheEntry *e = &g_text_cache[i];
        if (e->text && e->size == pixel_size && e->rgb == rgb &&
            strcmp(e->text, utf8) == 0) {
            e->last_used = ++g_text_tick;
            slot = e;
            break;
        }
        if (!e->text && !slot) slot = e;
        else if (!slot && e->last_used < oldest) {
            oldest = e->last_used;
            slot = e;
        }
    }
    if (!slot) return;

    if (!slot->text || slot->size != pixel_size || slot->rgb != rgb ||
        strcmp(slot->text, utf8) != 0) {
        if (slot->tex) SDL_DestroyTexture(slot->tex);
        free(slot->text);
        slot->text = NULL;
        slot->tex = NULL;
        slot->w = slot->h = 0;

        SDL_Color color = {(Uint8)((rgb >> 16) & 0xFF),
                           (Uint8)((rgb >> 8) & 0xFF),
                           (Uint8)(rgb & 0xFF), 255};
        SDL_Surface *surf =
            TTF_RenderText_Blended(font, utf8, strlen(utf8), color);
        if (!surf) {
            draw_text_fallback(x, y, utf8, pixel_size, rgb);
            return;
        }
        slot->tex = SDL_CreateTextureFromSurface(S.renderer, surf);
        slot->w = surf->w;
        slot->h = surf->h;
        SDL_DestroySurface(surf);
        if (!slot->tex) {
            draw_text_fallback(x, y, utf8, pixel_size, rgb);
            return;
        }
        SDL_SetTextureBlendMode(slot->tex, SDL_BLENDMODE_BLEND);
        slot->text = strdup(utf8);
        slot->size = pixel_size;
        slot->rgb = rgb;
        slot->last_used = ++g_text_tick;
    }
    if (slot->tex && slot->text) {
        SDL_FRect dst = {(float)x, (float)y, (float)slot->w, (float)slot->h};
        SDL_RenderTexture(S.renderer, slot->tex, NULL, &dst);
    }
}

void gui_sdl_draw_rgba(const uint8_t *rgba, int sw, int sh,
                       int x, int y, int w, int h)
{
    if (!S.open || !S.renderer || !rgba || sw <= 0 || sh <= 0) return;
    if (w <= 0) w = sw;
    if (h <= 0) h = sh;
    SDL_Texture *tex = SDL_CreateTexture(S.renderer, SDL_PIXELFORMAT_RGBA32,
                                         SDL_TEXTUREACCESS_STATIC, sw, sh);
    if (!tex) return;
    if (!SDL_UpdateTexture(tex, NULL, rgba, sw * 4)) {
        SDL_DestroyTexture(tex);
        return;
    }
    SDL_SetTextureBlendMode(tex, SDL_BLENDMODE_BLEND);
    SDL_FRect dst = {(float)x, (float)y, (float)w, (float)h};
    SDL_RenderTexture(S.renderer, tex, NULL, &dst);
    SDL_DestroyTexture(tex);
}

int gui_sdl_draw_image(const char *path, int x, int y, int w, int h)
{
    if (!S.open || !S.renderer || !path || !*path) return 0;

    ImageCacheEntry *entry = NULL;
    ImageCacheEntry *free_slot = NULL;
    for (int i = 0; i < GUI_MAX_IMAGE_CACHE; i++) {
        ImageCacheEntry *e = &g_image_cache[i];
        if (e->path && strcmp(e->path, path) == 0) {
            entry = e;
            break;
        }
        if (!e->path && !free_slot) free_slot = e;
    }
    if (!entry) {
        if (!free_slot) return 0;
        entry = free_slot;
        entry->path = strdup(path);
        entry->failed = 0;
        entry->tex = IMG_LoadTexture(S.renderer, path);
        if (!entry->tex) {
            entry->failed = 1;
            entry->w = entry->h = 0;
            fprintf(stderr, "[gui-sdl] image not loaded (missing or "
                            "unsupported): %s (%s)\n", path, SDL_GetError());
        } else {
            float tw = 0, th = 0;
            SDL_GetTextureSize(entry->tex, &tw, &th);
            entry->w = (int)tw;
            entry->h = (int)th;
            SDL_SetTextureBlendMode(entry->tex, SDL_BLENDMODE_BLEND);
        }
    }
    if (entry->failed || !entry->tex) return 0;

    if (w <= 0 && h <= 0) {
        w = entry->w;
        h = entry->h;
    } else if (w <= 0 && entry->w > 0) {
        w = (int)((double)entry->w * (double)h / (double)entry->h);
    } else if (h <= 0 && entry->h > 0) {
        h = (int)((double)entry->h * (double)w / (double)entry->w);
    }
    SDL_FRect dst = {(float)x, (float)y, (float)w, (float)h};
    SDL_RenderTexture(S.renderer, entry->tex, NULL, &dst);
    return 1;
}

int gui_sdl_snapshot(const char *path)
{
    if (!S.open || !S.renderer || !S.frame || !path || !*path) return 0;
    if (!SDL_SetRenderTarget(S.renderer, S.frame)) return 0;
    SDL_Surface *surf = SDL_RenderReadPixels(S.renderer, NULL);
    SDL_SetRenderTarget(S.renderer, NULL);
    if (!surf) {
        fprintf(stderr, "[gui-sdl] snapshot read failed: %s\n", SDL_GetError());
        return 0;
    }
    int ok = SDL_SaveBMP(surf, path) ? 1 : 0;
    if (!ok) {
        fprintf(stderr, "[gui-sdl] snapshot save failed: %s\n", SDL_GetError());
    }
    SDL_DestroySurface(surf);
    return ok;
}

int gui_sdl_save_rgba_bmp(const char *path, const uint8_t *rgba, int w, int h)
{
    if (!path || !*path || !rgba || w <= 0 || h <= 0) return 0;
    SDL_Surface *surf = SDL_CreateSurfaceFrom(w, h, SDL_PIXELFORMAT_RGBA32,
                                              (void *)rgba, w * 4);
    if (!surf) {
        fprintf(stderr, "[gui-sdl] surface for %s failed: %s\n", path,
                SDL_GetError());
        return 0;
    }
    int ok = SDL_SaveBMP(surf, path) ? 1 : 0;
    if (!ok) {
        fprintf(stderr, "[gui-sdl] BMP save failed: %s\n", SDL_GetError());
    }
    SDL_DestroySurface(surf);
    return ok;
}
