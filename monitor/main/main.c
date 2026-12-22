// Vegl-IO Monitor: prima prova dello schermo (colori, angoli, lettere accentate, touch).
// Serve a controllare la scheda prima di caricare il monitor vero e proprio.
#include <stdio.h>

#include "board.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_lvgl_port.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#define VERSIONE "0.1.0-prova"

LV_FONT_DECLARE(vio_16);
LV_FONT_DECLARE(vio_22);
LV_FONT_DECLARE(vio_32b);

static const char *TAG = "monitor";

static lv_obj_t *s_touch_label;
static lv_obj_t *s_dot;
static uint32_t s_touches;

static void on_touch(lv_event_t *e)
{
    lv_indev_t *indev = lv_indev_active();
    if (!indev) {
        return;
    }
    lv_point_t p;
    lv_indev_get_point(indev, &p);
    if (lv_event_get_code(e) == LV_EVENT_PRESSED) {
        s_touches++;
        ESP_LOGI(TAG, "tocco %lu a x=%d y=%d", (unsigned long)s_touches, (int)p.x, (int)p.y);
    }
    lv_label_set_text_fmt(s_touch_label, "Tocco n. %lu: x = %d, y = %d", (unsigned long)s_touches, (int)p.x,
                          (int)p.y);
    lv_obj_set_pos(s_dot, p.x - 14, p.y - 14);
    lv_obj_remove_flag(s_dot, LV_OBJ_FLAG_HIDDEN);
}

static lv_obj_t *label(lv_obj_t *parent, const lv_font_t *font, lv_color_t color, const char *text)
{
    lv_obj_t *l = lv_label_create(parent);
    lv_obj_set_style_text_font(l, font, 0);
    lv_obj_set_style_text_color(l, color, 0);
    lv_label_set_text(l, text);
    return l;
}

static void corner(lv_obj_t *scr, lv_align_t align)
{
    lv_obj_t *c = lv_obj_create(scr);
    lv_obj_remove_style_all(c);
    lv_obj_set_size(c, 16, 16);
    lv_obj_set_style_bg_opa(c, LV_OPA_COVER, 0);
    lv_obj_set_style_bg_color(c, lv_color_hex(0xFFFFFF), 0);
    lv_obj_align(c, align, 0, 0);
}

static void build_ui(const board_t *b)
{
    lv_obj_t *scr = lv_screen_active();
    lv_obj_set_style_bg_color(scr, lv_color_hex(0x0E1116), 0);
    lv_obj_set_style_bg_opa(scr, LV_OPA_COVER, 0);
    lv_obj_remove_flag(scr, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_add_flag(scr, LV_OBJ_FLAG_CLICKABLE);

    lv_obj_t *t = label(scr, &vio_32b, lv_color_hex(0xF2F4F7), "Vegl-IO Monitor · prova dello schermo");
    lv_obj_align(t, LV_ALIGN_TOP_LEFT, 28, 22);
    lv_obj_t *acc = label(scr, &vio_22, lv_color_hex(0xC9D1DB),
                          "Lettere: à è é ì ò ù  À È É Ì Ò Ù  «Allarme» – 21 °C … €");
    lv_obj_align(acc, LV_ALIGN_TOP_LEFT, 28, 70);

    // barre di colore: se l'ordine dei colori è sbagliato si vede subito
    static const struct {
        uint32_t c;
        const char *n;
    } bars[] = {
        {0xFF0000, "Rosso"}, {0x00FF00, "Verde"}, {0x0000FF, "Blu"}, {0xFFFFFF, "Bianco"},
        {0xFFFF00, "Giallo"}, {0x00FFFF, "Ciano"}, {0xFF00FF, "Magenta"}, {0x808080, "Grigio"},
    };
    const int bw = 93, bx0 = 28, by = 112;
    for (int i = 0; i < 8; i++) {
        lv_obj_t *r = lv_obj_create(scr);
        lv_obj_remove_style_all(r);
        lv_obj_set_size(r, bw - 6, 92);
        lv_obj_set_pos(r, bx0 + i * bw, by);
        lv_obj_set_style_bg_opa(r, LV_OPA_COVER, 0);
        lv_obj_set_style_bg_color(r, lv_color_hex(bars[i].c), 0);
        lv_obj_t *n = label(scr, &vio_16, lv_color_hex(0xC9D1DB), bars[i].n);
        lv_obj_set_pos(n, bx0 + i * bw, by + 96);
    }

    // sfumatura dal nero al bianco: deve essere continua, senza gradini evidenti
    lv_obj_t *g = lv_obj_create(scr);
    lv_obj_remove_style_all(g);
    lv_obj_set_size(g, 744 - 6, 36);
    lv_obj_set_pos(g, bx0, 236);
    lv_obj_set_style_bg_opa(g, LV_OPA_COVER, 0);
    lv_obj_set_style_bg_color(g, lv_color_hex(0x000000), 0);
    lv_obj_set_style_bg_grad_color(g, lv_color_hex(0xFFFFFF), 0);
    lv_obj_set_style_bg_grad_dir(g, LV_GRAD_DIR_HOR, 0);

    s_touch_label = label(scr, &vio_22, lv_color_hex(0x7DD3FC),
                          b->touch ? "Tocca lo schermo in un punto qualsiasi" :
                                     "Touch non trovato: controlla il cavo piatto del touch");
    if (!b->touch) {
        lv_obj_set_style_text_color(s_touch_label, lv_color_hex(0xFF6B6B), 0);
    }
    lv_obj_align(s_touch_label, LV_ALIGN_TOP_LEFT, 28, 296);

    char info[160];
    snprintf(info, sizeof info,
             "Firmware %s · touch %s0x%02X · memoria libera: interna %u KB, PSRAM %u KB", VERSIONE,
             b->touch ? "GT911 a " : "assente ", b->touch_addr,
             (unsigned)(heap_caps_get_free_size(MALLOC_CAP_INTERNAL) / 1024),
             (unsigned)(heap_caps_get_free_size(MALLOC_CAP_SPIRAM) / 1024));
    lv_obj_t *i = label(scr, &vio_16, lv_color_hex(0x8B96A5), info);
    lv_obj_align(i, LV_ALIGN_BOTTOM_LEFT, 28, -22);
    lv_obj_t *h = label(scr, &vio_16, lv_color_hex(0x8B96A5),
                        "Nei quattro angoli devono vedersi quattro quadratini bianchi");
    lv_obj_align(h, LV_ALIGN_BOTTOM_LEFT, 28, -48);

    corner(scr, LV_ALIGN_TOP_LEFT);
    corner(scr, LV_ALIGN_TOP_RIGHT);
    corner(scr, LV_ALIGN_BOTTOM_LEFT);
    corner(scr, LV_ALIGN_BOTTOM_RIGHT);

    s_dot = lv_obj_create(scr);
    lv_obj_remove_style_all(s_dot);
    lv_obj_set_size(s_dot, 28, 28);
    lv_obj_set_style_radius(s_dot, LV_RADIUS_CIRCLE, 0);
    lv_obj_set_style_bg_opa(s_dot, LV_OPA_COVER, 0);
    lv_obj_set_style_bg_color(s_dot, lv_color_hex(0x7DD3FC), 0);
    lv_obj_add_flag(s_dot, LV_OBJ_FLAG_HIDDEN);
    lv_obj_remove_flag(s_dot, LV_OBJ_FLAG_CLICKABLE);

    lv_obj_add_event_cb(scr, on_touch, LV_EVENT_PRESSED, NULL);
    lv_obj_add_event_cb(scr, on_touch, LV_EVENT_PRESSING, NULL);
}

void app_main(void)
{
    ESP_LOGI(TAG, "Vegl-IO Monitor %s: avvio", VERSIONE);
    board_t b;
    ESP_ERROR_CHECK(board_init(&b));
    if (lvgl_port_lock(0)) {
        build_ui(&b);
        lvgl_port_unlock();
    }
    ESP_LOGI(TAG, "VEGLIO-MONITOR PRONTO · touch %s", b.touch ? "presente" : "assente");
    for (;;) {
        vTaskDelay(pdMS_TO_TICKS(10000));
        ESP_LOGI(TAG, "memoria libera: interna %u KB, PSRAM %u KB, minima interna %u KB",
                 (unsigned)(heap_caps_get_free_size(MALLOC_CAP_INTERNAL) / 1024),
                 (unsigned)(heap_caps_get_free_size(MALLOC_CAP_SPIRAM) / 1024),
                 (unsigned)(heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL) / 1024));
    }
}
