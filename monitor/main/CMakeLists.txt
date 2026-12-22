# i caratteri (fonts/*.c) li crea tools/genera_caratteri.sh prima della compilazione
file(GLOB FONT_SRCS "${CMAKE_CURRENT_SOURCE_DIR}/fonts/*.c")

# model.c e ui.c non usano ESP-IDF: si compilano anche sul PC per le anteprime (monitor/anteprime)
idf_component_register(SRCS "main.c" "board.c" "model.c" "ui.c" "net.c" ${FONT_SRCS}
                       INCLUDE_DIRS ".")

# i testi troppo lunghi per lo schermo si tagliano apposta (senza spezzare le lettere accentate)
target_compile_options(${COMPONENT_LIB} PRIVATE -Wno-format-truncation)
