// Scheda VIEWE UEDX80480070E-WB-A V1.1: schermo IPS 7" 800x480 RGB (ST7262), touch GT911, ESP32-S3 N16R8.
// Piedini e tempi dall'esempio ESP-IDF del produttore (examples/esp_idf/lvgl_port).
#pragma once

#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"
#include "lvgl.h"

#define BOARD_LCD_H_RES 800
#define BOARD_LCD_V_RES 480

typedef struct {
    lv_display_t *disp;
    lv_indev_t *touch;        // NULL se il touch non risponde
    uint8_t touch_addr;       // indirizzo I2C del GT911 trovato (0x5D o 0x14), 0 se assente
} board_t;

// accende schermo, touch e retroilluminazione e avvia LVGL
esp_err_t board_init(board_t *out);

// luminosità dello schermo, 0-100
void board_backlight(int percent);
