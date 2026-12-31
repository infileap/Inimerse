/* gui_sdl.h -- small C surface over SDL3 + SDL3_ttf + SDL3_image.
 *
 * This is the backend of the optional Linux GUI stack.  The VM-facing
 * builtins live in gui_sdl_mod.c; this layer knows only about a window, an
 * offscreen RGBA frame, fonts, images and the event queue.  Every entry point
 * is a safe no-op when the backend could not obtain a window (for example a
 * machine without a display), so a script still runs to completion there.
 */
#ifndef INIMERSE_GUI_SDL_H
#define INIMERSE_GUI_SDL_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Lifecycle ------------------------------------------------------------- */
/* Open (or resize) the window and its offscreen frame.  Returns 1 even when
 * SDL could not create a window: rendering is then disabled but the rest of
 * the GUI builtins keep working. */
int  gui_sdl_open(int width, int height, const char *title);
void gui_sdl_close(void);
int  gui_sdl_is_open(void);
int  gui_sdl_renderer_active(void);
int  gui_sdl_width(void);
int  gui_sdl_height(void);
void gui_sdl_set_title(const char *title);

uint64_t gui_sdl_now_ms(void);
void gui_sdl_sleep_ms(unsigned int ms);

/* Events --------------------------------------------------------------- */
/* Pump the SDL queue; returns 1 once the window has been asked to close. */
int  gui_sdl_pump_events(void);
int  gui_sdl_quit_requested(void);
void gui_sdl_request_quit(void);
int  gui_sdl_escape_pressed(void);

int  gui_sdl_key_down(const char *name);
int  gui_sdl_mouse_x(void);
int  gui_sdl_mouse_y(void);
int  gui_sdl_mouse_down(void);
int  gui_sdl_mouse_clicked(void); /* 1 once per fresh left click */
int  gui_sdl_click_x(void);
int  gui_sdl_click_y(void);
int  gui_sdl_wheel(void);

/* Frame drawing -------------------------------------------------------- */
void gui_sdl_frame_begin(void);
void gui_sdl_frame_end(void);
void gui_sdl_draw_rect(int x, int y, int w, int h, uint32_t rgb);
void gui_sdl_draw_frame(int x, int y, int w, int h, uint32_t rgb);
void gui_sdl_draw_circle(int cx, int cy, int radius, uint32_t rgb);
void gui_sdl_draw_line(int x1, int y1, int x2, int y2, uint32_t rgb);
void gui_sdl_draw_text(int x, int y, const char *utf8, int pixel_size,
                       uint32_t rgb);
/* Draw an RGBA (byte order R,G,B,A) bitmap at (x,y) scaled to (w,h). */
void gui_sdl_draw_rgba(const uint8_t *rgba, int sw, int sh,
                       int x, int y, int w, int h);
/* Returns 1 when the image was loaded and drawn, 0 otherwise. */
int  gui_sdl_draw_image(const char *path, int x, int y, int w, int h);
/* Save the last completed frame as a BMP. Returns 1 on success. */
int  gui_sdl_snapshot(const char *path);
/* Save a raw RGBA canvas bitmap as a BMP. Returns 1 on success. */
int  gui_sdl_save_rgba_bmp(const char *path, const uint8_t *rgba,
                           int w, int h);

/* Introspection -------------------------------------------------------- */
const char *gui_sdl_font_path(void); /* "" when no font could be found */
int  gui_sdl_text_available(void);

#ifdef __cplusplus
}
#endif

#endif /* INIMERSE_GUI_SDL_H */
