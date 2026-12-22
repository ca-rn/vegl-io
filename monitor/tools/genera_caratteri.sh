#!/usr/bin/env bash
# Crea i caratteri del monitor (main/fonts/*.c) con le lettere accentate italiane e i simboli.
# Carattere: Atkinson Hyperlegible (licenza SIL OFL 1.1), pensato per leggersi bene da lontano.
# Simboli: FontAwesome 5 dal repository di LVGL. I file scaricati si controllano con la loro impronta.
# Serve Node.js (usa lv_font_conv con npx).
set -euo pipefail
cd "$(dirname "$0")/.."

FONTS_COMMIT=5e5a3e04a1af8effa6e5708e4e963a49faff93ab
LVGL_TAG=v9.2.2
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

prendi() {   # url, file, impronta git attesa
  curl -fsSL -o "$TMP/$2" "$1"
  got=$(git hash-object "$TMP/$2")
  if [ "$got" != "$3" ]; then
    echo "Il file $2 scaricato non è quello atteso ($got)"; exit 1
  fi
}
G=https://raw.githubusercontent.com/google/fonts/$FONTS_COMMIT/ofl/atkinsonhyperlegible
prendi "$G/AtkinsonHyperlegible-Regular.ttf" R.ttf b3cc4200fcf09d600eac74002ab4ea65b404a536
prendi "$G/AtkinsonHyperlegible-Bold.ttf" B.ttf ca3f613847de62b8da83d2dab500ec391c8fe477
prendi "https://raw.githubusercontent.com/lvgl/lvgl/$LVGL_TAG/scripts/built_in_font/FontAwesome5-Solid+Brands+Regular.woff" \
  FA.woff 791b4101398bdd5b8ff606d2628c38a0876727eb

# lettere: ASCII, Latin-1 (à è é ì ò ù « » ° €...), trattini, virgolette tipografiche, puntini
TESTO=0x20-0x7E,0xA0-0xFF,0x2013,0x2014,0x2018,0x2019,0x201C,0x201D,0x2022,0x2026,0x20AC,0x2192
# simboli come in LVGL: OK, chiudi, impostazioni, casa, aggiorna, attenzione, campanello, posizione,
# wifi, elenco, occhio, lucchetto
SIMBOLI=0xF00C,0xF00D,0xF013,0xF015,0xF021,0xF071,0xF0F3,0xF124,0xF1EB,0xF00B,0xF06E,0xF023

mkdir -p main/fonts
crea() {   # file del carattere, dimensione, nome
  npx --yes lv_font_conv@1.5.3 --no-compress --bpp 4 --size "$2" --format lvgl \
    --font "$TMP/$1" -r "$TESTO" --font "$TMP/FA.woff" -r "$SIMBOLI" \
    --lv-include lvgl.h --lv-font-name "$3" -o "main/fonts/$3.c"
  echo "creato $3 ($2 px)"
}
crea R.ttf 16 vio_16
crea R.ttf 22 vio_22
crea B.ttf 22 vio_22b
crea B.ttf 32 vio_32b
crea B.ttf 56 vio_56b
