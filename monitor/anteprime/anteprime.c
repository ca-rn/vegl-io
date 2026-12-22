// Anteprime delle schermate del monitor: carica esempio.json, disegna ogni schermata con LVGL
// e la salva come immagine PPM (800x480) nella cartella indicata.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "cJSON.h"
#include "lvgl.h"
#include "model.h"
#include "ui.h"

#define W 800
#define H 480

static uint32_t s_fb[W * H];
static uint32_t s_ms;
static const char *s_dir;

static uint32_t tick(void)
{
    return s_ms;
}

static void flush(lv_display_t *d, const lv_area_t *a, uint8_t *px)
{
    (void)a;
    (void)px;
    lv_display_flush_ready(d);
}

static void run(int ms)
{
    for (int t = 0; t < ms; t += 50) {
        s_ms += 50;
        lv_timer_handler();
    }
    lv_obj_invalidate(lv_screen_active());
    lv_refr_now(NULL);
}

static void save(const char *name)
{
    run(100);
    char path[512];
    snprintf(path, sizeof path, "%s/%s.ppm", s_dir, name);
    FILE *f = fopen(path, "wb");
    if (!f) {
        perror(path);
        exit(1);
    }
    fprintf(f, "P6\n%d %d\n255\n", W, H);
    for (int i = 0; i < W * H; i++) {
        uint32_t p = s_fb[i];      // XRGB8888
        unsigned char rgb[3] = {(unsigned char)(p >> 16), (unsigned char)(p >> 8), (unsigned char)p};
        fwrite(rgb, 1, 3, f);
    }
    fclose(f);
    printf("%s\n", path);
}

static void on_reconf(void) {}
static void on_bri(int p, bool save_it)
{
    (void)p;
    (void)save_it;
}

int main(int argc, char **argv)
{
    if (argc < 3) {
        fprintf(stderr, "uso: anteprime esempio.json cartella\n");
        return 2;
    }
    s_dir = argv[2];
    setenv("TZ", "CET-1CEST,M3.5.0,M10.5.0/3", 1);
    tzset();

    FILE *f = fopen(argv[1], "rb");
    if (!f) {
        perror(argv[1]);
        return 1;
    }
    static char json[256 * 1024];
    size_t n = fread(json, 1, sizeof json - 1, f);
    fclose(f);
    json[n] = 0;
    cJSON *root = cJSON_ParseWithLength(json, n);
    static m_snapshot_t snap;
    if (!model_parse(root, &snap)) {
        fprintf(stderr, "esempio.json non valido\n");
        return 1;
    }
    cJSON_Delete(root);
    printf("impianti %d, eventi %d, ricevitori %d, guardie %d\n", snap.n_items, snap.n_recent, snap.n_rx,
           snap.n_guards);

    lv_init();
    lv_tick_set_cb(tick);
    lv_display_t *d = lv_display_create(W, H);
    lv_display_set_buffers(d, s_fb, NULL, sizeof s_fb, LV_DISPLAY_RENDER_MODE_DIRECT);
    lv_display_set_flush_cb(d, flush);

    static const ui_callbacks_t cb = {.reconfigure = on_reconf, .brightness = on_bri};
    ui_init(&cb, 80, "0.2.0");

    ui_show_message("Avvio", "Vegl-IO Monitor 0.2.0", false, true, false);
    save("01-avvio");
    ui_show_setup("Veglio-Monitor-1A2B", "k7m2p9x4qa", "http://192.168.4.1", "");
    save("02-configurazione");
    ui_show_setup("Veglio-Monitor-1A2B", "k7m2p9x4qa", "http://192.168.4.1",
                  "Il link di abbinamento è scaduto o è già stato usato: creane uno nuovo nel pannello "
                  "(Gestione \xC2\xB7 Monitor).");
    save("03-configurazione-errore");
    ui_update(&snap);
    save("04-impianti");
    ui_goto(UI_PAGE_SERVICES);
    save("05-servizi");
    ui_goto(UI_PAGE_GUARDS);
    save("06-guardie");
    ui_set_info("Monitor Vegl-IO 0.2.0\nWi-Fi «Ufficio» \xC2\xB7 segnale -58 dBm \xC2\xB7 indirizzo 192.168.1.50\n"
                "Centrale: centrale.esempio.it\nNome sulla centrale: Sala operativa - parete\n"
                "Memoria libera: 180 KB interna, 6000 KB PSRAM");
    ui_goto(UI_PAGE_SETTINGS);
    save("07-impostazioni");
    ui_goto(UI_PAGE_PLANTS);
    ui_set_stale(true, snap.generated - 90);
    save("08-centrale-non-raggiungibile");
    ui_set_stale(false, 0);
    ui_show_message("Centrale non raggiungibile",
                    "Il certificato HTTPS della centrale non è valido (scaduto, di un altro nome o non firmato da "
                    "un'autorità riconosciuta).\n\nContinuo a riprovare da solo.",
                    true, true, true);
    save("09-errore");
    ui_show_unpaired();
    save("10-abbinamento-revocato");
    return 0;
}
