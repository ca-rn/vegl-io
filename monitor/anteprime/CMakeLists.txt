# Anteprime delle schermate del monitor sul PC (Linux): stesse model.c e ui.c del firmware,
# LVGL 9.2.2 e dati di esempio. Crea un'immagine PPM per ogni schermata.
cmake_minimum_required(VERSION 3.16)
project(veglio_anteprime C)
set(CMAKE_C_STANDARD 11)

include(FetchContent)
FetchContent_Declare(lvgl GIT_REPOSITORY https://github.com/lvgl/lvgl.git GIT_TAG v9.2.2 GIT_SHALLOW TRUE)
FetchContent_Declare(cjson GIT_REPOSITORY https://github.com/DaveGamble/cJSON.git GIT_TAG v1.7.18 GIT_SHALLOW TRUE)
FetchContent_Populate(lvgl)
FetchContent_Populate(cjson)

file(GLOB_RECURSE LVGL_SRCS "${lvgl_SOURCE_DIR}/src/*.c")
file(GLOB FONT_SRCS "${CMAKE_CURRENT_SOURCE_DIR}/../main/fonts/*.c")
add_executable(anteprime anteprime.c ../main/model.c ../main/ui.c ${cjson_SOURCE_DIR}/cJSON.c ${FONT_SRCS} ${LVGL_SRCS})
target_include_directories(anteprime PRIVATE ${CMAKE_CURRENT_SOURCE_DIR} ${lvgl_SOURCE_DIR} ${cjson_SOURCE_DIR}
                           ${CMAKE_CURRENT_SOURCE_DIR}/../main)
target_compile_definitions(anteprime PRIVATE LV_CONF_INCLUDE_SIMPLE LV_LVGL_H_INCLUDE_SIMPLE)
target_compile_options(anteprime PRIVATE -O1 -w)
target_link_libraries(anteprime m)
