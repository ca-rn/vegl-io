// LVGL per le anteprime sul PC: come sul monitor, ma a 32 bit per salvare le immagini
#pragma once
#define LV_COLOR_DEPTH 32
#define LV_USE_STDLIB_MALLOC LV_STDLIB_CLIB
#define LV_USE_STDLIB_STRING LV_STDLIB_CLIB
#define LV_USE_STDLIB_SPRINTF LV_STDLIB_CLIB
#define LV_USE_OS LV_OS_NONE
#define LV_USE_LOG 0
#define LV_USE_QRCODE 1
#define LV_FONT_MONTSERRAT_14 1
#define LV_USE_OBSERVER 1
