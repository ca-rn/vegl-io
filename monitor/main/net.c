// Rete del Vegl-IO Monitor.
//
// Configurazione: il monitor apre una sua rete Wi-Fi (WPA2, password casuale mostrata sullo schermo) e una
// pagina su http://192.168.4.1 dove dal telefono si scelgono la rete e si incolla il link di abbinamento
// creato nel pannello (Gestione → Monitor). Il link vale una volta sola: il monitor lo usa solo quando ha
// rete e ora esatta, e salva subito la chiave ricevuta dalla centrale.
//
// Funzionamento: ogni 4 secondi legge /api/synoptic in HTTPS (certificati verificati con l'elenco delle
// autorità incluso in ESP-IDF, connessione tenuta aperta). Mai nei log: chiave, password, link.
#include "net.h"

#include <ctype.h>
#include <stdio.h>
#include <string.h>
#include <strings.h>
#include <time.h>

#include "cJSON.h"
#include "esp_crt_bundle.h"
#include "esp_event.h"
#include "esp_heap_caps.h"
#include "esp_http_client.h"
#include "esp_http_server.h"
#include "esp_log.h"
#include "esp_lvgl_port.h"
#include "esp_mac.h"
#include "esp_netif.h"
#include "esp_netif_sntp.h"
#include "esp_random.h"
#include "esp_system.h"
#include "esp_tls.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "freertos/task.h"
#include "model.h"
#include "nvs.h"
#include "ui.h"

#define NS "veglio"
#define BODY_MAX (384 * 1024)
#define POLL_MS 4000
#define STALE_S 20
#define AP_URL "http://192.168.4.1"
#define EV_UP BIT0
#define EV_FAIL BIT1
#define EV_FORM BIT2
#define DOT "\xC2\xB7"

static const char *TAG = "rete";

typedef struct {
    char ssid[33];
    char pass[65];
    char base[129];     // https://indirizzo[:porta][/percorso], senza /sinottico
    char tok[80];
} cfg_t;

typedef struct {
    char *buf;
    size_t len, cap;
    bool overflow;
    char cookie[80];
    char location[160];
    int tls_flags;      // errore del certificato nell'ultima richiesta
} resp_t;

static cfg_t s_cfg;
static EventGroupHandle_t s_ev;
static int s_retries, s_max_retries = -1;   // -1: non ricollegarsi da solo, 0: per sempre
static uint8_t s_reason;
static char s_ip[16];
static volatile bool s_reconf;
static const char *s_version;

static struct {
    char ssid[33], pass[65], base[129], code[96];
} s_form;
static char s_scan[12][33];
static int s_nscan;
static char s_ap_ssid[24], s_ap_pass[12];
static char s_form_err[200];
static httpd_handle_t s_httpd;

static m_snapshot_t *s_snap;
static resp_t s_resp;

// ---------------------------------------------------------------- schermo

static void show(const char *title, const char *text, bool error, bool busy, bool reconf)
{
    if (lvgl_port_lock(0)) {
        ui_show_message(title, text, error, busy, reconf);
        lvgl_port_unlock();
    }
}

// ---------------------------------------------------------------- impostazioni salvate

static void cfg_load(void)
{
    memset(&s_cfg, 0, sizeof s_cfg);
    nvs_handle_t h;
    if (nvs_open(NS, NVS_READONLY, &h) != ESP_OK) {
        return;
    }
    size_t n = sizeof s_cfg.ssid;
    nvs_get_str(h, "ssid", s_cfg.ssid, &n);
    n = sizeof s_cfg.pass;
    nvs_get_str(h, "pass", s_cfg.pass, &n);
    n = sizeof s_cfg.base;
    nvs_get_str(h, "base", s_cfg.base, &n);
    n = sizeof s_cfg.tok;
    nvs_get_str(h, "tok", s_cfg.tok, &n);
    nvs_close(h);
}

static void cfg_save(void)
{
    nvs_handle_t h;
    if (nvs_open(NS, NVS_READWRITE, &h) != ESP_OK) {
        return;
    }
    nvs_set_str(h, "ssid", s_cfg.ssid);
    nvs_set_str(h, "pass", s_cfg.pass);
    nvs_set_str(h, "base", s_cfg.base);
    nvs_set_str(h, "tok", s_cfg.tok);
    nvs_commit(h);
    nvs_close(h);
}

static void tok_erase(void)
{
    s_cfg.tok[0] = 0;
    nvs_handle_t h;
    if (nvs_open(NS, NVS_READWRITE, &h) == ESP_OK) {
        nvs_erase_key(h, "tok");
        nvs_commit(h);
        nvs_close(h);
    }
}

// «apri la configurazione al prossimo avvio»: si toglie appena letta, così spegnendo e riaccendendo
// senza salvare il monitor riparte come prima
static void setup_flag_set(void)
{
    nvs_handle_t h;
    if (nvs_open(NS, NVS_READWRITE, &h) == ESP_OK) {
        nvs_set_u8(h, "setup", 1);
        nvs_commit(h);
        nvs_close(h);
    }
}

static bool setup_flag_take(void)
{
    uint8_t v = 0;
    nvs_handle_t h;
    if (nvs_open(NS, NVS_READWRITE, &h) == ESP_OK) {
        if (nvs_get_u8(h, "setup", &v) == ESP_OK) {
            nvs_erase_key(h, "setup");
            nvs_commit(h);
        }
        nvs_close(h);
    }
    return v != 0;
}

void net_reconfigure(void)
{
    s_reconf = true;
}

static void reconf_if_asked(void)
{
    if (s_reconf) {
        ESP_LOGI(TAG, "configurazione richiesta dallo schermo: riavvio");
        setup_flag_set();
        esp_restart();
    }
}

static void wait_ms(int ms)
{
    for (; ms > 0; ms -= 100) {
        reconf_if_asked();
        vTaskDelay(pdMS_TO_TICKS(100));
    }
}

// ---------------------------------------------------------------- Wi-Fi

static void wifi_event(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    (void)arg;
    if (base == WIFI_EVENT && id == WIFI_EVENT_STA_DISCONNECTED) {
        const wifi_event_sta_disconnected_t *d = data;
        s_reason = d->reason;
        s_ip[0] = 0;
        xEventGroupClearBits(s_ev, EV_UP);
        if (s_max_retries == 0 || (s_max_retries > 0 && s_retries < s_max_retries)) {
            s_retries++;
            esp_wifi_connect();
        } else if (s_max_retries > 0) {
            xEventGroupSetBits(s_ev, EV_FAIL);
        }
    } else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) {
        const ip_event_got_ip_t *e = data;
        snprintf(s_ip, sizeof s_ip, IPSTR, IP2STR(&e->ip_info.ip));
        s_retries = 0;
        xEventGroupSetBits(s_ev, EV_UP);
    }
}

static const char *reason_text(uint8_t r)
{
    switch (r) {
    case WIFI_REASON_NO_AP_FOUND:
        return "la rete non si trova (nome giusto? è a 2,4 GHz? il monitor è troppo lontano?)";
    case WIFI_REASON_AUTH_FAIL:
    case WIFI_REASON_4WAY_HANDSHAKE_TIMEOUT:
    case WIFI_REASON_HANDSHAKE_TIMEOUT:
    case WIFI_REASON_MIC_FAILURE:
        return "la password del Wi-Fi sembra sbagliata";
    case WIFI_REASON_ASSOC_FAIL:
    case WIFI_REASON_AUTH_EXPIRE:
        return "il router non accetta il collegamento";
    default:
        return "il collegamento non riesce";
    }
}

static void wifi_init(void)
{
    s_ev = xEventGroupCreate();
    esp_netif_create_default_wifi_sta();
    esp_netif_create_default_wifi_ap();
    wifi_init_config_t wc = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&wc));
    ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));     // le impostazioni le teniamo noi
    ESP_ERROR_CHECK(esp_event_handler_register(WIFI_EVENT, WIFI_EVENT_STA_DISCONNECTED, wifi_event, NULL));
    ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP, wifi_event, NULL));
}

static void sta_begin(const char *ssid, const char *pass, int retries)
{
    wifi_config_t c = {0};
    strlcpy((char *)c.sta.ssid, ssid, sizeof c.sta.ssid);
    strlcpy((char *)c.sta.password, pass, sizeof c.sta.password);
    c.sta.threshold.authmode = pass[0] ? WIFI_AUTH_WPA2_PSK : WIFI_AUTH_OPEN;
    c.sta.pmf_cfg.capable = true;
    c.sta.sae_pwe_h2e = WPA3_SAE_PWE_BOTH;
    s_max_retries = -1;
    esp_wifi_disconnect();
    xEventGroupClearBits(s_ev, EV_UP | EV_FAIL);
    s_retries = 0;
    s_max_retries = retries;
    esp_wifi_set_config(WIFI_IF_STA, &c);
    esp_wifi_connect();
}

static bool time_sync(int timeout_ms)
{
    static bool started;
    if (!started) {
        esp_sntp_config_t c = ESP_NETIF_SNTP_DEFAULT_CONFIG("pool.ntp.org");
        esp_netif_sntp_init(&c);
        started = true;
    }
    for (int t = 0; t < timeout_ms; t += 500) {
        if (time(NULL) > 1700000000) {
            return true;
        }
        reconf_if_asked();
        vTaskDelay(pdMS_TO_TICKS(500));
    }
    return time(NULL) > 1700000000;
}

// ---------------------------------------------------------------- HTTPS

static esp_err_t http_event(esp_http_client_event_t *e)
{
    resp_t *r = e->user_data;
    if (!r) {
        return ESP_OK;
    }
    if (e->event_id == HTTP_EVENT_ERROR && e->data) {
        int code = 0, flags = 0;
        esp_tls_get_and_clear_last_error((esp_tls_error_handle_t)e->data, &code, &flags);
        r->tls_flags = flags;
    } else if (e->event_id == HTTP_EVENT_ON_HEADER) {
        if (!strcasecmp(e->header_key, "Set-Cookie") && !strncmp(e->header_value, "siaip_monitor=", 14)) {
            const char *v = e->header_value + 14;
            size_t n = strcspn(v, ";");
            if (n > 0 && n < sizeof r->cookie) {
                memcpy(r->cookie, v, n);
                r->cookie[n] = 0;
            }
        } else if (!strcasecmp(e->header_key, "Location")) {
            strlcpy(r->location, e->header_value, sizeof r->location);
        }
    } else if (e->event_id == HTTP_EVENT_ON_DATA && r->buf) {
        if (r->len + (size_t)e->data_len >= r->cap) {
            r->overflow = true;
        } else {
            memcpy(r->buf + r->len, e->data, (size_t)e->data_len);
            r->len += (size_t)e->data_len;
        }
    }
    return ESP_OK;
}

static void http_error_text(const resp_t *r, esp_err_t err, char *out, size_t n)
{
    if (r->tls_flags) {
        snprintf(out, n, "il certificato HTTPS della centrale non è valido (scaduto, di un altro nome o non "
                         "firmato da un'autorità riconosciuta)");
    } else if (err == ESP_ERR_HTTP_CONNECT) {
        snprintf(out, n, "non riesco a raggiungere la centrale (indirizzo sbagliato, porta chiusa o niente internet)");
    } else if (err == ESP_ERR_HTTP_EAGAIN || err == ESP_ERR_TIMEOUT) {
        snprintf(out, n, "la centrale non risponde in tempo");
    } else {
        snprintf(out, n, "errore di rete (%s)", esp_err_to_name(err));
    }
}

typedef enum { PAIR_OK, PAIR_EXPIRED, PAIR_ERROR } pair_t;

static pair_t pair(const char *base, const char *code, char *err, size_t errn)
{
    char url[300];
    snprintf(url, sizeof url, "%s/sinottico?pair=%s", base, code);
    resp_t r = {0};
    esp_http_client_config_t c = {
        .url = url,
        .crt_bundle_attach = esp_crt_bundle_attach,
        .timeout_ms = 15000,
        .disable_auto_redirect = true,
        .event_handler = http_event,
        .user_data = &r,
    };
    esp_http_client_handle_t cli = esp_http_client_init(&c);
    if (!cli) {
        snprintf(err, errn, "memoria insufficiente");
        return PAIR_ERROR;
    }
    esp_http_client_set_header(cli, "User-Agent", "Vegl-IO Monitor ESP32");
    esp_err_t e = esp_http_client_perform(cli);
    int status = esp_http_client_get_status_code(cli);
    if (e != ESP_OK) {
        http_error_text(&r, e, err, errn);
    }
    esp_http_client_cleanup(cli);
    memset(url, 0, sizeof url);
    if (e != ESP_OK) {
        ESP_LOGW(TAG, "abbinamento: errore di rete %s", esp_err_to_name(e));
        return PAIR_ERROR;
    }
    ESP_LOGI(TAG, "abbinamento: risposta %d", status);
    if (r.cookie[0]) {
        strlcpy(s_cfg.tok, r.cookie, sizeof s_cfg.tok);
        memset(&r, 0, sizeof r);
        return PAIR_OK;
    }
    if (strstr(r.location, "scaduto")) {
        return PAIR_EXPIRED;
    }
    snprintf(err, errn, "la centrale ha risposto %d senza abbinare il monitor (il link è di Vegl-IO?)", status);
    return PAIR_ERROR;
}

// ---------------------------------------------------------------- pagina di configurazione

static int hexval(char c)
{
    if (c >= '0' && c <= '9') {
        return c - '0';
    }
    c = (char)tolower((unsigned char)c);
    return (c >= 'a' && c <= 'f') ? c - 'a' + 10 : -1;
}

// campo di un modulo «a=1&b=2» con la decodifica di + e %XX
static void form_field(const char *body, const char *key, char *dst, size_t n)
{
    dst[0] = 0;
    size_t kl = strlen(key);
    const char *p = body;
    while (p && *p) {
        if (!strncmp(p, key, kl) && p[kl] == '=') {
            p += kl + 1;
            size_t o = 0;
            while (*p && *p != '&' && o + 1 < n) {
                if (*p == '+') {
                    dst[o++] = ' ';
                    p++;
                } else if (*p == '%' && hexval(p[1]) >= 0 && hexval(p[2]) >= 0) {
                    dst[o++] = (char)(hexval(p[1]) * 16 + hexval(p[2]));
                    p += 3;
                } else {
                    dst[o++] = *p++;
                }
            }
            dst[o] = 0;
            return;
        }
        p = strchr(p, '&');
        if (p) {
            p++;
        }
    }
}

static void trim(char *s)
{
    size_t l = strlen(s);
    while (l && isspace((unsigned char)s[l - 1])) {
        s[--l] = 0;
    }
    size_t i = 0;
    while (s[i] && isspace((unsigned char)s[i])) {
        i++;
    }
    memmove(s, s + i, l - i + 1);
}

// https://indirizzo/sinottico?pair=CODICE → indirizzo base e codice. Solo HTTPS.
static bool parse_link(const char *link, char *base, size_t bn, char *code, size_t cn, char *err, size_t en)
{
    if (strncmp(link, "https://", 8) != 0) {
        snprintf(err, en, "Il link deve cominciare con https:// (copialo intero dal pannello).");
        return false;
    }
    const char *s = strstr(link, "/sinottico?");
    const char *p = s ? strstr(s, "pair=") : NULL;
    if (!s || !p || (size_t)(s - link) >= bn || s - link <= 8) {
        snprintf(err, en, "Questo non è un link di abbinamento: deve contenere /sinottico?pair=");
        return false;
    }
    for (const char *c = link + 8; c < s; c++) {
        if (isspace((unsigned char)*c) || *c == '@' || *c == '?' || *c == '#') {
            snprintf(err, en, "L'indirizzo della centrale nel link non è valido.");
            return false;
        }
    }
    memcpy(base, link, (size_t)(s - link));
    base[s - link] = 0;
    p += 5;
    size_t n = strcspn(p, "&#");
    if (n < 8 || n >= cn) {
        snprintf(err, en, "Il codice nel link è incompleto: copia di nuovo il link intero.");
        return false;
    }
    for (size_t i = 0; i < n; i++) {
        if (!isalnum((unsigned char)p[i]) && p[i] != '-' && p[i] != '_') {
            snprintf(err, en, "Il codice nel link contiene caratteri non validi: copia di nuovo il link intero.");
            return false;
        }
    }
    memcpy(code, p, n);
    code[n] = 0;
    return true;
}

static void html_esc(char *dst, size_t n, const char *src)
{
    size_t o = 0;
    for (; *src && o + 7 < n; src++) {
        const char *r = NULL;
        switch (*src) {
        case '&':
            r = "&amp;";
            break;
        case '<':
            r = "&lt;";
            break;
        case '>':
            r = "&gt;";
            break;
        case '"':
            r = "&quot;";
            break;
        case '\'':
            r = "&#39;";
            break;
        default:
            dst[o++] = *src;
            continue;
        }
        o += (size_t)snprintf(dst + o, n - o, "%s", r);
    }
    dst[o] = 0;
}

static const char PAGE_HEAD[] =
    "<!doctype html><html lang=it><meta charset=utf-8>"
    "<meta name=viewport content=\"width=device-width,initial-scale=1\"><title>Vegl-IO Monitor</title><style>"
    "body{font-family:system-ui,sans-serif;background:#0e151c;color:#d1dae2;margin:0 auto;padding:20px;max-width:480px}"
    "h1{color:#edf2f6;font-size:22px}label{display:block;margin:18px 0 6px;color:#edf2f6;font-weight:600}"
    "input{width:100%;box-sizing:border-box;padding:12px;font-size:17px;border-radius:8px;border:1px solid #243241;"
    "background:#151f29;color:#edf2f6}button{margin-top:24px;width:100%;padding:14px;font-size:18px;border:0;"
    "border-radius:8px;background:#6cc9e0;color:#0e151c;font-weight:700}.n{color:#8796a5;font-size:14px;margin-top:6px}"
    ".e{background:#3a1a20;color:#ffc9ce;padding:12px;border-radius:8px}</style>";

static esp_err_t send_form(httpd_req_t *req)
{
    char *b = heap_caps_malloc(8192, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (!b) {
        return httpd_resp_send_500(req);
    }
    char esc[120];
    size_t o = (size_t)snprintf(b, 8192, "%s<h1>Configura Vegl-IO Monitor</h1>", PAGE_HEAD);
    if (s_form_err[0]) {
        html_esc(esc, sizeof esc, s_form_err);
        o += (size_t)snprintf(b + o, 8192 - o, "<p class=e>%s</p>", esc);
    }
    html_esc(esc, sizeof esc, s_cfg.ssid);
    o += (size_t)snprintf(b + o, 8192 - o,
                          "<form method=post action=/salva><label for=s>Rete Wi-Fi (2,4 GHz)</label>"
                          "<input id=s name=ssid list=r value=\"%s\" required maxlength=32 autocomplete=off "
                          "autocapitalize=off><datalist id=r>", esc);
    for (int i = 0; i < s_nscan; i++) {
        html_esc(esc, sizeof esc, s_scan[i]);
        o += (size_t)snprintf(b + o, 8192 - o, "<option value=\"%s\">", esc);
    }
    o += (size_t)snprintf(b + o, 8192 - o,
                          "</datalist><label for=p>Password del Wi-Fi</label>"
                          "<input id=p name=pass type=password maxlength=63 autocomplete=off>%s"
                          "<label for=l>Link di abbinamento</label>"
                          "<input id=l name=link type=url placeholder=\"https://…/sinottico?pair=…\" "
                          "autocomplete=off autocapitalize=off%s>"
                          "<div class=n>Nel pannello della centrale: Gestione " DOT " Monitor, abbina un monitor e "
                          "copia il link (vale 15 minuti).%s</div><button>Salva e collega</button></form>",
                          s_cfg.pass[0] ? "<div class=n>Lascia vuoto per usare quella già salvata per questa rete.</div>"
                                        : "",
                          s_cfg.tok[0] ? "" : " required",
                          s_cfg.tok[0] ? " Lascia vuoto per restare con la centrale attuale." : "");
    httpd_resp_set_type(req, "text/html; charset=utf-8");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    esp_err_t r = httpd_resp_send(req, b, (ssize_t)o);
    free(b);
    return r;
}

static esp_err_t h_root(httpd_req_t *req)
{
    return send_form(req);
}

static esp_err_t h_other(httpd_req_t *req)
{
    httpd_resp_set_status(req, "302 Found");
    httpd_resp_set_hdr(req, "Location", AP_URL "/");
    return httpd_resp_send(req, NULL, 0);
}

static esp_err_t h_save(httpd_req_t *req)
{
    if (req->content_len > 1536) {
        return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Dati troppo lunghi");
    }
    char body[1540];
    size_t got = 0;
    while (got < req->content_len) {
        int r = httpd_req_recv(req, body + got, req->content_len - got);
        if (r <= 0) {
            return ESP_FAIL;
        }
        got += (size_t)r;
    }
    body[got] = 0;
    char ssid[64], pass[96], link[400];
    form_field(body, "ssid", ssid, sizeof ssid);
    form_field(body, "pass", pass, sizeof pass);
    form_field(body, "link", link, sizeof link);
    memset(body, 0, sizeof body);
    trim(ssid);
    trim(link);
    s_form_err[0] = 0;
    if (!ssid[0] || strlen(ssid) > 32) {
        snprintf(s_form_err, sizeof s_form_err, "Scrivi il nome della rete Wi-Fi (al massimo 32 caratteri).");
    } else if (strlen(pass) > 63 || (pass[0] && strlen(pass) < 8)) {
        snprintf(s_form_err, sizeof s_form_err, "La password del Wi-Fi deve avere da 8 a 63 caratteri.");
    } else if (!pass[0] && s_cfg.pass[0] && strcmp(ssid, s_cfg.ssid) != 0) {
        snprintf(s_form_err, sizeof s_form_err, "Per una rete nuova serve la sua password.");
    } else if (!link[0] && !s_cfg.tok[0]) {
        snprintf(s_form_err, sizeof s_form_err, "Incolla il link di abbinamento creato nel pannello.");
    } else if (link[0]) {
        parse_link(link, s_form.base, sizeof s_form.base, s_form.code, sizeof s_form.code, s_form_err,
                   sizeof s_form_err);
    } else {
        s_form.code[0] = 0;
    }
    memset(link, 0, sizeof link);
    if (s_form_err[0]) {
        memset(pass, 0, sizeof pass);
        return send_form(req);
    }
    strlcpy(s_form.ssid, ssid, sizeof s_form.ssid);
    strlcpy(s_form.pass, pass, sizeof s_form.pass);
    memset(pass, 0, sizeof pass);
    char page[1400];
    int n = snprintf(page, sizeof page,
                     "%s<h1>Ricevuto</h1><p>Il monitor si sta collegando: guarda il suo schermo.</p>"
                     "<p class=n>Se qualcosa non va, la rete «%s» del monitor ricompare: ricollegati e "
                     "correggi i dati.</p>",
                     PAGE_HEAD, s_ap_ssid);
    httpd_resp_set_type(req, "text/html; charset=utf-8");
    httpd_resp_send(req, page, n);
    xEventGroupSetBits(s_ev, EV_FORM);
    return ESP_OK;
}

static void httpd_begin(void)
{
    if (s_httpd) {
        return;
    }
    httpd_config_t c = HTTPD_DEFAULT_CONFIG();
    c.uri_match_fn = httpd_uri_match_wildcard;
    c.stack_size = 8192;
    c.max_open_sockets = 4;
    c.lru_purge_enable = true;
    if (httpd_start(&s_httpd, &c) != ESP_OK) {
        ESP_LOGE(TAG, "pagina di configurazione non avviata");
        return;
    }
    static const httpd_uri_t root = {.uri = "/", .method = HTTP_GET, .handler = h_root};
    static const httpd_uri_t save = {.uri = "/salva", .method = HTTP_POST, .handler = h_save};
    static const httpd_uri_t other = {.uri = "/*", .method = HTTP_GET, .handler = h_other};
    httpd_register_uri_handler(s_httpd, &root);
    httpd_register_uri_handler(s_httpd, &save);
    httpd_register_uri_handler(s_httpd, &other);
}

static void scan_networks(void)
{
    wifi_scan_config_t sc = {.show_hidden = false};
    s_nscan = 0;
    if (esp_wifi_scan_start(&sc, true) != ESP_OK) {
        return;
    }
    uint16_t n = 20;
    wifi_ap_record_t *rec = calloc(n, sizeof *rec);
    if (!rec) {
        esp_wifi_clear_ap_list();
        return;
    }
    esp_wifi_scan_get_ap_records(&n, rec);
    for (int i = 0; i < n && s_nscan < 12; i++) {
        const char *name = (const char *)rec[i].ssid;
        bool dup = !name[0];
        for (int j = 0; j < s_nscan && !dup; j++) {
            dup = !strcmp(s_scan[j], name);
        }
        if (!dup) {
            strlcpy(s_scan[s_nscan++], name, sizeof s_scan[0]);
        }
    }
    free(rec);
}

static void run_mode(bool connected);

static void setup_mode(void)
{
    static const char alphabet[] = "abcdefghjkmnpqrstuvwxyz23456789";
    uint8_t mac[6];
    esp_read_mac(mac, ESP_MAC_WIFI_SOFTAP);
    snprintf(s_ap_ssid, sizeof s_ap_ssid, "Veglio-Monitor-%02X%02X", mac[4], mac[5]);
    for (int i = 0; i < 10; i++) {
        s_ap_pass[i] = alphabet[esp_random() % (sizeof alphabet - 1)];
    }
    s_ap_pass[10] = 0;
    char note[260] = "";
    ESP_LOGI(TAG, "configurazione dal telefono: rete %s", s_ap_ssid);

    for (;;) {
        s_max_retries = -1;
        esp_wifi_stop();
        esp_wifi_set_mode(WIFI_MODE_APSTA);
        wifi_config_t ap = {0};
        strlcpy((char *)ap.ap.ssid, s_ap_ssid, sizeof ap.ap.ssid);
        ap.ap.ssid_len = (uint8_t)strlen(s_ap_ssid);
        strlcpy((char *)ap.ap.password, s_ap_pass, sizeof ap.ap.password);
        ap.ap.channel = 1;
        ap.ap.max_connection = 2;
        ap.ap.authmode = WIFI_AUTH_WPA2_PSK;
        esp_wifi_set_config(WIFI_IF_AP, &ap);
        esp_wifi_start();
        esp_wifi_set_ps(WIFI_PS_NONE);
        scan_networks();
        httpd_begin();
        if (lvgl_port_lock(0)) {
            ui_show_setup(s_ap_ssid, s_ap_pass, AP_URL, note);
            lvgl_port_unlock();
        }
        xEventGroupClearBits(s_ev, EV_FORM);
        xEventGroupWaitBits(s_ev, EV_FORM, pdTRUE, pdFALSE, portMAX_DELAY);
        vTaskDelay(pdMS_TO_TICKS(1500));       // la risposta arriva al telefono prima di cambiare canale

        char msg[200];
        const char *pass = (!s_form.pass[0] && !strcmp(s_form.ssid, s_cfg.ssid)) ? s_cfg.pass : s_form.pass;
        snprintf(msg, sizeof msg, "Rete «%s»", s_form.ssid);
        show("Collegamento al Wi-Fi", msg, false, true, false);
        sta_begin(s_form.ssid, pass, 4);
        EventBits_t bits = xEventGroupWaitBits(s_ev, EV_UP | EV_FAIL, pdFALSE, pdFALSE, pdMS_TO_TICKS(30000));
        if (!(bits & EV_UP)) {
            snprintf(note, sizeof note, "Non mi collego alla rete «%s»: %s.", s_form.ssid, reason_text(s_reason));
            continue;
        }
        show("Lettura dell'ora", "Serve per controllare il certificato della centrale.", false, true, false);
        if (!time_sync(20000)) {
            snprintf(note, sizeof note, "Il monitor è in rete ma non legge l'ora da internet (porta UDP 123 "
                                        "chiusa?): senza ora esatta non può verificare il certificato.");
            continue;
        }
        if (s_form.code[0]) {
            show("Abbinamento con la centrale", s_form.base + 8, false, true, false);
            char err[200] = "";
            pair_t r = pair(s_form.base, s_form.code, err, sizeof err);
            memset(s_form.code, 0, sizeof s_form.code);     // vale una volta sola: non si riusa
            if (r == PAIR_EXPIRED) {
                snprintf(note, sizeof note, "Il link di abbinamento è scaduto o è già stato usato: creane uno "
                                            "nuovo nel pannello (Gestione " DOT " Monitor).");
                continue;
            }
            if (r != PAIR_OK) {
                snprintf(note, sizeof note, "Abbinamento non riuscito: %s.", err);
                continue;
            }
            strlcpy(s_cfg.base, s_form.base, sizeof s_cfg.base);
        }
        strlcpy(s_cfg.ssid, s_form.ssid, sizeof s_cfg.ssid);
        if (pass != s_cfg.pass) {
            strlcpy(s_cfg.pass, pass, sizeof s_cfg.pass);
        }
        memset(s_form.pass, 0, sizeof s_form.pass);
        cfg_save();
        ESP_LOGI(TAG, "configurazione salvata");
        httpd_stop(s_httpd);
        s_httpd = NULL;
        s_max_retries = 0;
        esp_wifi_set_mode(WIFI_MODE_STA);       // chiude la rete del monitor, il Wi-Fi resta collegato
        run_mode(true);
        return;
    }
}

// ---------------------------------------------------------------- funzionamento normale

static void *psram_malloc(size_t n)
{
    return heap_caps_malloc(n, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
}

static void update_info(void)
{
    char b[480], host[96];
    wifi_ap_record_t ap;
    int rssi = esp_wifi_sta_get_ap_info(&ap) == ESP_OK ? ap.rssi : 0;
    strlcpy(host, s_cfg.base + (strncmp(s_cfg.base, "https://", 8) ? 0 : 8), sizeof host);
    snprintf(b, sizeof b,
             "Monitor Vegl-IO %s\n"
             "Wi-Fi «%s» " DOT " segnale %d dBm " DOT " indirizzo %s\n"
             "Centrale: %s\n"
             "Nome sulla centrale: %s\n"
             "Memoria libera: %u KB interna, %u KB PSRAM",
             s_version, s_cfg.ssid, rssi, s_ip[0] ? s_ip : "-", host,
             (s_snap && s_snap->viewer[0]) ? s_snap->viewer : "-",
             (unsigned)(heap_caps_get_free_size(MALLOC_CAP_INTERNAL) / 1024),
             (unsigned)(heap_caps_get_free_size(MALLOC_CAP_SPIRAM) / 1024));
    if (lvgl_port_lock(0)) {
        ui_set_info(b);
        lvgl_port_unlock();
    }
}

static esp_http_client_handle_t client_new(void)
{
    char url[200], cookie[100];
    snprintf(url, sizeof url, "%s/api/synoptic", s_cfg.base);
    esp_http_client_config_t c = {
        .url = url,
        .crt_bundle_attach = esp_crt_bundle_attach,
        .timeout_ms = 8000,
        .keep_alive_enable = true,
        .disable_auto_redirect = true,
        .buffer_size = 4096,
        .event_handler = http_event,
        .user_data = &s_resp,
    };
    esp_http_client_handle_t cli = esp_http_client_init(&c);
    if (cli) {
        snprintf(cookie, sizeof cookie, "siaip_monitor=%s", s_cfg.tok);
        esp_http_client_set_header(cli, "Cookie", cookie);
        esp_http_client_set_header(cli, "Accept", "application/json");
        esp_http_client_set_header(cli, "User-Agent", "Vegl-IO Monitor ESP32");
        memset(cookie, 0, sizeof cookie);
    }
    return cli;
}

static void run_mode(bool connected)
{
    char msg[300];
    if (!connected) {
        esp_wifi_set_mode(WIFI_MODE_STA);
        esp_wifi_start();
        esp_wifi_set_ps(WIFI_PS_NONE);
        snprintf(msg, sizeof msg, "Rete «%s»", s_cfg.ssid);
        show("Collegamento al Wi-Fi", msg, false, true, false);
        sta_begin(s_cfg.ssid, s_cfg.pass, 0);
        int waited = 0;
        while (!(xEventGroupGetBits(s_ev) & EV_UP)) {
            wait_ms(500);
            waited += 500;
            if (waited == 30000) {
                snprintf(msg, sizeof msg, "Rete «%s»: %s. Continuo a riprovare da solo.", s_cfg.ssid,
                         reason_text(s_reason));
                show("Wi-Fi non raggiungibile", msg, true, true, true);
            }
        }
    }
    show("Lettura dell'ora", "Serve per controllare il certificato della centrale.", false, true, false);
    while (!time_sync(20000)) {
        show("Ora non disponibile",
             "Il monitor non legge l'ora da internet (porta UDP 123 chiusa?). Continuo a riprovare da solo.", true,
             true, true);
    }
    show("Collegamento alla centrale", s_cfg.base + 8, false, true, false);

    cJSON_Hooks hooks = {.malloc_fn = psram_malloc, .free_fn = free};
    cJSON_InitHooks(&hooks);
    s_resp.buf = heap_caps_malloc(BODY_MAX, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    s_resp.cap = BODY_MAX;
    s_snap = heap_caps_calloc(1, sizeof *s_snap, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (!s_resp.buf || !s_snap) {
        show("Memoria insufficiente", "Riavvia il monitor.", true, false, false);
        vTaskDelay(portMAX_DELAY);
    }
    esp_http_client_handle_t cli = client_new();
    time_t last_ok = 0, started = time(NULL);
    bool shown_error = false;
    int fails = 0, n = 0;
    char err[200];

    for (;;) {
        reconf_if_asked();
        bool ok = false;
        err[0] = 0;
        if (!(xEventGroupGetBits(s_ev) & EV_UP)) {
            snprintf(err, sizeof err, "il Wi-Fi «%s» non è collegato: %s", s_cfg.ssid, reason_text(s_reason));
        } else if (cli) {
            s_resp.len = 0;
            s_resp.overflow = false;
            s_resp.tls_flags = 0;
            esp_err_t e = esp_http_client_perform(cli);
            int status = esp_http_client_get_status_code(cli);
            if (e != ESP_OK) {
                http_error_text(&s_resp, e, err, sizeof err);
            } else if (status == 401) {
                ESP_LOGW(TAG, "la centrale non riconosce più il monitor (401)");
                tok_erase();
                esp_http_client_cleanup(cli);
                if (lvgl_port_lock(0)) {
                    ui_show_unpaired();
                    lvgl_port_unlock();
                }
                for (;;) {
                    wait_ms(1000);      // aspetta «Configura di nuovo»
                }
            } else if (status != 200) {
                snprintf(err, sizeof err, "la centrale risponde %d", status);
            } else if (s_resp.overflow) {
                snprintf(err, sizeof err, "risposta troppo grande per il monitor (più di %d KB)", BODY_MAX / 1024);
            } else {
                cJSON *root = cJSON_ParseWithLength(s_resp.buf, s_resp.len);
                ok = root && model_parse(root, s_snap);
                cJSON_Delete(root);
                if (!ok) {
                    snprintf(err, sizeof err, "risposta della centrale non leggibile");
                }
            }
        }
        if (ok) {
            last_ok = time(NULL);
            fails = 0;
            shown_error = false;
            if (lvgl_port_lock(0)) {
                ui_update(s_snap);
                ui_set_stale(false, 0);
                lvgl_port_unlock();
            }
        } else {
            fails++;
            ESP_LOGW(TAG, "lettura non riuscita (%d di fila)", fails);
            time_t now = time(NULL);
            if (last_ok && now - last_ok > STALE_S) {
                if (lvgl_port_lock(0)) {
                    ui_set_stale(true, last_ok);
                    lvgl_port_unlock();
                }
            } else if (!last_ok && now - started > STALE_S && !shown_error) {
                snprintf(msg, sizeof msg, "%s.\n\nContinuo a riprovare da solo.", err);
                if (msg[0] >= 'a' && msg[0] <= 'z') {
                    msg[0] = (char)(msg[0] - 'a' + 'A');
                }
                show("Centrale non raggiungibile", msg, true, true, true);
                shown_error = true;
            }
            if (fails % 3 == 0 && cli) {     // dopo qualche errore si riparte con una connessione nuova
                esp_http_client_cleanup(cli);
                cli = client_new();
            }
        }
        if (n++ % 8 == 0) {
            update_info();
        }
        wait_ms(ok ? POLL_MS : POLL_MS + 1000);
    }
}

static void net_task(void *arg)
{
    (void)arg;
    wifi_init();
    cfg_load();
    bool want_setup = setup_flag_take();
    if (want_setup || !s_cfg.ssid[0] || !s_cfg.tok[0] || !s_cfg.base[0]) {
        setup_mode();
    } else {
        run_mode(false);
    }
    vTaskDelete(NULL);
}

void net_start(const char *firmware_version)
{
    s_version = firmware_version;
    xTaskCreatePinnedToCore(net_task, "rete", 12288, NULL, 5, NULL, 0);
}
