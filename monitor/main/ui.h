// Schermate del monitor. Solo LVGL e C semplice (niente ESP-IDF): si compila anche sul PC per le anteprime.
// Tutte le funzioni vanno chiamate con LVGL bloccato (lvgl_port_lock sul monitor).
#pragma once

#include <stdbool.h>
#include <stdint.h>

#include "model.h"

typedef struct {
    void (*reconfigure)(void);                  // riapre la configurazione dal telefono (Wi-Fi e centrale)
    void (*brightness)(int percent, bool save); // luminosità: save solo quando si lascia il cursore
} ui_callbacks_t;

enum { UI_PAGE_PLANTS, UI_PAGE_SERVICES, UI_PAGE_GUARDS, UI_PAGE_SETTINGS, UI_PAGE_COUNT };

void ui_init(const ui_callbacks_t *cb, int brightness, const char *firmware_version);

// avviso a tutto schermo (avvio, collegamento, errori). reconfigure: mostra «Configura di nuovo»
void ui_show_message(const char *title, const char *text, bool error, bool busy, bool reconfigure);

// configurazione dal telefono: rete del monitor (con codice QR) e indirizzo della pagina
void ui_show_setup(const char *ap_ssid, const char *ap_pass, const char *url, const char *note);

// il server ha risposto «accesso richiesto»: abbinamento revocato
void ui_show_unpaired(void);

// nuovi dati del sinottico (chiude gli avvisi e torna alle pagine)
void ui_update(const m_snapshot_t *s);

// dati non aggiornati: dalla volta `since` (UTC) la centrale non risponde
void ui_set_stale(bool stale, int64_t since);

// testo delle informazioni nelle impostazioni (rete, indirizzo IP, centrale)
void ui_set_info(const char *text);

// cambia pagina (usata anche dalle anteprime)
void ui_goto(int page);
