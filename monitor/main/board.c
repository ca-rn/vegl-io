#include "board.h"

#include "driver/gpio.h"
#include "driver/i2c_master.h"
#include "driver/ledc.h"
#include "esp_check.h"
#include "esp_lcd_panel_ops.h"
#include "esp_lcd_panel_rgb.h"
#include "esp_lcd_touch_gt911.h"
#include "esp_log.h"
#include "esp_lvgl_port.h"

static const char *TAG = "scheda";

// schermo RGB a 16 bit (RGB565)
#define PIN_BL     GPIO_NUM_2
#define PIN_HSYNC  GPIO_NUM_39
#define PIN_VSYNC  GPIO_NUM_41
#define PIN_DE     GPIO_NUM_40
#define PIN_PCLK   GPIO_NUM_42
static const int PIN_DATA[16] = {
    8, 3, 46, 9, 1,          // B0..B4
    5, 6, 7, 15, 16, 4,      // G0..G5
    45, 48, 47, 21, 14,      // R0..R4
};

// touch GT911 su I2C. Reset e interrupt non collegati nella configurazione del produttore:
// l'indirizzo dipende da come si è avviato il chip, quindi si provano tutti e due
#define PIN_TOUCH_SDA GPIO_NUM_19
#define PIN_TOUCH_SCL GPIO_NUM_20

static esp_lcd_panel_handle_t s_panel;

static esp_err_t lcd_init(void)
{
    esp_lcd_rgb_panel_config_t cfg = {
        .clk_src = LCD_CLK_SRC_DEFAULT,
        .dma_burst_size = 64,
        .data_width = 16,
        .bits_per_pixel = 16,
        .num_fbs = 2,
        .bounce_buffer_size_px = BOARD_LCD_H_RES * 10,
        .de_gpio_num = PIN_DE,
        .pclk_gpio_num = PIN_PCLK,
        .vsync_gpio_num = PIN_VSYNC,
        .hsync_gpio_num = PIN_HSYNC,
        .disp_gpio_num = GPIO_NUM_NC,
        // 15 MHz come nell'esempio del produttore: più stabile con il Wi-Fi acceso
        .timings = {
            .pclk_hz = 15 * 1000 * 1000,
            .h_res = BOARD_LCD_H_RES,
            .v_res = BOARD_LCD_V_RES,
            .hsync_pulse_width = 48,
            .hsync_back_porch = 40,
            .hsync_front_porch = 88,
            .vsync_pulse_width = 6,
            .vsync_back_porch = 26,
            .vsync_front_porch = 30,
            .flags.pclk_active_neg = true,
        },
        .flags.fb_in_psram = 1,
    };
    for (int i = 0; i < 16; i++) {
        cfg.data_gpio_nums[i] = PIN_DATA[i];
    }
    ESP_RETURN_ON_ERROR(esp_lcd_new_rgb_panel(&cfg, &s_panel), TAG, "schermo RGB");
    ESP_RETURN_ON_ERROR(esp_lcd_panel_reset(s_panel), TAG, "reset schermo");
    ESP_RETURN_ON_ERROR(esp_lcd_panel_init(s_panel), TAG, "avvio schermo");
    return ESP_OK;
}

static void backlight_init(void)
{
    ledc_timer_config_t t = {
        .speed_mode = LEDC_LOW_SPEED_MODE,
        .duty_resolution = LEDC_TIMER_10_BIT,
        .timer_num = LEDC_TIMER_0,
        .freq_hz = 5000,
        .clk_cfg = LEDC_AUTO_CLK,
    };
    ESP_ERROR_CHECK(ledc_timer_config(&t));
    ledc_channel_config_t c = {
        .gpio_num = PIN_BL,
        .speed_mode = LEDC_LOW_SPEED_MODE,
        .channel = LEDC_CHANNEL_0,
        .timer_sel = LEDC_TIMER_0,
        .duty = 0,
    };
    ESP_ERROR_CHECK(ledc_channel_config(&c));
}

void board_backlight(int percent)
{
    if (percent < 0) {
        percent = 0;
    } else if (percent > 100) {
        percent = 100;
    }
    ledc_set_duty(LEDC_LOW_SPEED_MODE, LEDC_CHANNEL_0, (1023 * percent) / 100);
    ledc_update_duty(LEDC_LOW_SPEED_MODE, LEDC_CHANNEL_0);
}

static esp_lcd_touch_handle_t touch_init(uint8_t *addr_out)
{
    *addr_out = 0;
    i2c_master_bus_handle_t bus = NULL;
    i2c_master_bus_config_t bus_cfg = {
        .i2c_port = I2C_NUM_0,
        .sda_io_num = PIN_TOUCH_SDA,
        .scl_io_num = PIN_TOUCH_SCL,
        .clk_source = I2C_CLK_SRC_DEFAULT,
        .glitch_ignore_cnt = 7,
        .flags.enable_internal_pullup = true,
    };
    if (i2c_new_master_bus(&bus_cfg, &bus) != ESP_OK) {
        ESP_LOGE(TAG, "bus I2C del touch non disponibile");
        return NULL;
    }
    const uint8_t candidates[] = {0x5D, 0x14};
    for (size_t i = 0; i < sizeof(candidates); i++) {
        if (i2c_master_probe(bus, candidates[i], 50) == ESP_OK) {
            *addr_out = candidates[i];
            break;
        }
    }
    if (*addr_out == 0) {
        ESP_LOGE(TAG, "touch GT911 non trovato né a 0x5D né a 0x14");
        return NULL;
    }
    ESP_LOGI(TAG, "touch GT911 trovato a 0x%02X", *addr_out);

    esp_lcd_panel_io_handle_t io = NULL;
    esp_lcd_panel_io_i2c_config_t io_cfg = ESP_LCD_TOUCH_IO_I2C_GT911_CONFIG();
    io_cfg.dev_addr = *addr_out;
    io_cfg.scl_speed_hz = 400000;
    if (esp_lcd_new_panel_io_i2c(bus, &io_cfg, &io) != ESP_OK) {
        ESP_LOGE(TAG, "collegamento I2C al touch non riuscito");
        return NULL;
    }
    esp_lcd_touch_io_gt911_config_t gt_cfg = {.dev_addr = io_cfg.dev_addr};
    esp_lcd_touch_config_t tp_cfg = {
        .x_max = BOARD_LCD_H_RES,
        .y_max = BOARD_LCD_V_RES,
        .rst_gpio_num = GPIO_NUM_NC,
        .int_gpio_num = GPIO_NUM_NC,
        .driver_data = &gt_cfg,
    };
    esp_lcd_touch_handle_t tp = NULL;
    if (esp_lcd_touch_new_i2c_gt911(io, &tp_cfg, &tp) != ESP_OK) {
        ESP_LOGE(TAG, "avvio del touch GT911 non riuscito");
        return NULL;
    }
    return tp;
}

esp_err_t board_init(board_t *out)
{
    *out = (board_t){0};
    backlight_init();
    ESP_RETURN_ON_ERROR(lcd_init(), TAG, "schermo");

    lvgl_port_cfg_t lv_cfg = ESP_LVGL_PORT_INIT_CONFIG();
    lv_cfg.task_priority = 4;
    lv_cfg.task_stack = 12 * 1024;
    lv_cfg.task_affinity = 1;          // LVGL sul secondo nucleo, Wi-Fi e rete sul primo
    lv_cfg.task_max_sleep_ms = 500;
    lv_cfg.timer_period_ms = 5;
    ESP_RETURN_ON_ERROR(lvgl_port_init(&lv_cfg), TAG, "LVGL");

    // si disegna direttamente nelle due immagini dello schermo, alternandole: niente righe spezzate
    const lvgl_port_display_cfg_t disp_cfg = {
        .panel_handle = s_panel,
        .buffer_size = BOARD_LCD_H_RES * BOARD_LCD_V_RES,
        .double_buffer = true,
        .hres = BOARD_LCD_H_RES,
        .vres = BOARD_LCD_V_RES,
        .monochrome = false,
        .color_format = LV_COLOR_FORMAT_RGB565,
        .rotation = {.swap_xy = false, .mirror_x = false, .mirror_y = false},
        .flags = {
            .buff_dma = false,
            .buff_spiram = false,
            .full_refresh = true,
            .swap_bytes = false,
        },
    };
    const lvgl_port_display_rgb_cfg_t rgb_cfg = {
        .flags = {.bb_mode = true, .avoid_tearing = true},
    };
    out->disp = lvgl_port_add_disp_rgb(&disp_cfg, &rgb_cfg);
    ESP_RETURN_ON_FALSE(out->disp, ESP_FAIL, TAG, "schermo in LVGL");

    esp_lcd_touch_handle_t tp = touch_init(&out->touch_addr);
    if (tp) {
        const lvgl_port_touch_cfg_t touch_cfg = {.disp = out->disp, .handle = tp};
        out->touch = lvgl_port_add_touch(&touch_cfg);
    }
    board_backlight(100);
    return ESP_OK;
}
