# i caratteri (fonts/*.c) li crea tools/genera_caratteri.sh prima della compilazione
file(GLOB FONT_SRCS "${CMAKE_CURRENT_SOURCE_DIR}/fonts/*.c")

idf_component_register(SRCS "main.c" "board.c" ${FONT_SRCS}
                       INCLUDE_DIRS ".")
