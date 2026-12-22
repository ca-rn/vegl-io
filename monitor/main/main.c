// Vegl-IO Monitor: sinottico, stato dei servizi e guardie della centrale su uno schermo da 7".
// Solo visione: dal monitor non si può comandare niente.
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

#include "board.h"
#include "esp_event.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_lvgl_port.h"
#include "esp_netif.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "net.h"
#include "nvs.h"
#include "nvs_flash.h"
#include "ui.h"

#define VERSIONE "0.2.0"

static const char *TAG = "monitor";

static void on_reconfigure(void)
{
    net_reconfigure();
}

static void on_brightness(int percent, bool save)
{
    board_backlight(percent);
    if (save) {
        nvs_handle_t h;
        if (nvs_open("veglio", NVS_READWRITE, &h) == ESP_OK) {
            nvs_set_u8(h, "bri", (uint8_t)percent);
            nvs_commit(h);
            nvs_close(h);
        }
    }
}

static const ui_callbacks_t CALLBACKS = {.reconfigure = on_reconfigure, .brightness = on_brightness};

void app_main(void)
{
    esp_err_t err = nvs_flash_init();
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        err = nvs_flash_init();
    }
    ESP_ERROR_CHECK(err);
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    setenv("TZ", "CET-1CEST,M3.5.0,M10.5.0/3", 1);     // ora italiana con l'ora legale
    tzset();

    uint8_t bri = 80;
    nvs_handle_t h;
    if (nvs_open("veglio", NVS_READONLY, &h) == ESP_OK) {
        nvs_get_u8(h, "bri", &bri);
        nvs_close(h);
    }
    if (bri < 10 || bri > 100) {
        bri = 80;
    }

    board_t b;
    ESP_ERROR_CHECK(board_init(&b));
    board_backlight(bri);
    if (lvgl_port_lock(0)) {
        ui_init(&CALLBACKS, bri, VERSIONE);
        ui_show_message("Avvio", "Vegl-IO Monitor " VERSIONE, false, true, false);
        lvgl_port_unlock();
    }
    ESP_LOGI(TAG, "VEGLIO-MONITOR %s avviato · touch %s", VERSIONE, b.touch ? "presente" : "assente");
    net_start(VERSIONE);

    for (;;) {
        vTaskDelay(pdMS_TO_TICKS(60000));
        ESP_LOGI(TAG, "memoria libera: interna %u KB (minima %u KB), PSRAM %u KB",
                 (unsigned)(heap_caps_get_free_size(MALLOC_CAP_INTERNAL) / 1024),
                 (unsigned)(heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL) / 1024),
                 (unsigned)(heap_caps_get_free_size(MALLOC_CAP_SPIRAM) / 1024));
    }
}
