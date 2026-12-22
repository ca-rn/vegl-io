// Schermate del Vegl-IO Monitor (800x480). Colori e testi come il sinottico web.
#include "ui.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "lvgl.h"

LV_FONT_DECLARE(vio_16);
LV_FONT_DECLARE(vio_22);
LV_FONT_DECLARE(vio_22b);
LV_FONT_DECLARE(vio_32b);

#define SCR_W 800
#define SCR_H 480
#define TOP_H 56
#define BOT_H 34
#define CONT_Y TOP_H
#define CONT_H (SCR_H - TOP_H - BOT_H)
#define COLS 3
#define ROWS 3
#define RX_ROWS 6
#define TILES (COLS * ROWS)
#define GROWS 6
#define DOT "\xC2\xB7"

// colori del sinottico web (sinottico.css)
#define C_BG 0x0E151C
#define C_CARD 0x151F29
#define C_RAISED 0x1B2733
#define C_LINE 0x243241
#define C_INK 0xEDF2F6
#define C_TEXT 0xD1DAE2
#define C_MUTED 0x8796A5
#define C_ACCENT 0x6CC9E0
#define C_RED 0xFF4D5A
#define C_OK 0x34D399
#define C_DISARMED 0xFF9B54
#define C_UNKNOWN 0x6B7A88
#define C_AMBER 0xF0A94B

#define HEX(c) lv_color_hex(c)

typedef struct {
    lv_obj_t *box, *bar, *name, *state, *info1, *info2;
    bool fresh;
    uint32_t bg;
} tile_t;

typedef struct {
    lv_obj_t *box, *name, *status, *line;
} grow_t;

typedef struct {
    lv_obj_t *box, *dot, *name, *state, *age;
} rxrow_t;

typedef struct {
    lv_obj_t *title, *value, *detail;
} info_t;

static const ui_callbacks_t *s_cb;
static m_snapshot_t *s_snap;
static bool s_have;
static uint32_t s_recv_tick;
static int s_page = UI_PAGE_PLANTS;
static int s_sub[UI_PAGE_COUNT];
static bool s_stale;
static int64_t s_stale_since;
static bool s_blink;
static int s_known[M_MAX_ITEMS * M_MAX_ALARMS];
static int s_n_known = -1;      // -1: primo aggiornamento, non suonare per gli allarmi già aperti
static char s_version[24];

static lv_obj_t *s_tabs[UI_PAGE_COUNT];
static lv_obj_t *s_pages[UI_PAGE_COUNT];
static lv_obj_t *s_content, *s_banner, *s_banner_txt;
static lv_obj_t *s_clock, *s_summary, *s_ticker, *s_pager;
static tile_t s_tile[TILES];
static lv_obj_t *s_plants_empty;
static rxrow_t s_rx[M_MAX_RX];
static lv_obj_t *s_rx_empty;
static info_t s_inf[4];
static grow_t s_grow[GROWS];
static lv_obj_t *s_guards_empty;
static lv_obj_t *s_info_txt, *s_bri, *s_bri_val;
static lv_obj_t *s_msg, *s_msg_title, *s_msg_text, *s_msg_spin, *s_msg_btn;
static lv_obj_t *s_setup, *s_setup_qr, *s_setup_steps, *s_setup_note;
static lv_obj_t *s_confirm;

// ---------------------------------------------------------------- aiuti

static int64_t server_now(void)
{
    if (!s_have) {
        return (int64_t)time(NULL);
    }
    return s_snap->generated + (int64_t)(lv_tick_elaps(s_recv_tick) / 1000);
}

static void ago(char *b, size_t n, int64_t t)
{
    if (!t) {
        snprintf(b, n, "mai");
        return;
    }
    int64_t s = server_now() - t;
    if (s < 0) {
        s = 0;
    }
    if (s < 60) {
        snprintf(b, n, "adesso");
    } else if (s < 3600) {
        snprintf(b, n, "%d min fa", (int)(s / 60));
    } else if (s < 86400) {
        snprintf(b, n, "%d h fa", (int)(s / 3600));
    } else {
        snprintf(b, n, "%d g fa", (int)(s / 86400));
    }
}

// ora locale; se non è di oggi anche il giorno
static void hhmm(char *b, size_t n, int64_t t)
{
    if (!t) {
        snprintf(b, n, "--:--");
        return;
    }
    time_t tt = (time_t)t, now = (time_t)server_now();
    struct tm a, c;
    localtime_r(&tt, &a);
    localtime_r(&now, &c);
    if (a.tm_yday == c.tm_yday && a.tm_year == c.tm_year) {
        snprintf(b, n, "%02d:%02d", a.tm_hour, a.tm_min);
    } else {
        snprintf(b, n, "%02d/%02d %02d:%02d", a.tm_mday, a.tm_mon + 1, a.tm_hour, a.tm_min);
    }
}

static void join(char *b, size_t n, const char *x, const char *y)
{
    snprintf(b, n, "%s%s%s", x, (x[0] && y[0]) ? " " DOT " " : "", y);
}

static uint32_t cat_bg(const char *c)
{
    if (!strcmp(c, "alarm")) {
        return 0xC8232F;
    }
    if (!strcmp(c, "fire")) {
        return 0xD2560A;
    }
    if (!strcmp(c, "panic")) {
        return 0xB42F86;
    }
    if (!strcmp(c, "tamper")) {
        return 0x7444BD;
    }
    if (!strcmp(c, "schedule")) {
        return 0xB8691A;
    }
    if (!strcmp(c, "fault")) {
        return 0x9C7A00;
    }
    return 0x8A3A44;
}

static uint32_t cat_ink(const char *c)
{
    static const struct {
        const char *k;
        uint32_t v;
    } m[] = {{"alarm", 0xFF4D5A}, {"fire", 0xFF7A1F}, {"panic", 0xFF5FB0}, {"tamper", 0xB48CFF},
             {"schedule", 0xF0A94B}, {"fault", 0xE8C547}, {"restore", C_OK}, {"arm", C_OK},
             {"disarm", C_DISARMED}};
    for (size_t i = 0; i < sizeof m / sizeof m[0]; i++) {
        if (!strcmp(c, m[i].k)) {
            return m[i].v;
        }
    }
    return C_TEXT;
}

static uint32_t arm_color(const char *a)
{
    if (!strcmp(a, "armed")) {
        return C_OK;
    }
    if (!strcmp(a, "partial")) {
        return C_ACCENT;
    }
    if (!strcmp(a, "disarmed")) {
        return C_DISARMED;
    }
    return C_UNKNOWN;
}

static lv_obj_t *box(lv_obj_t *parent, int x, int y, int w, int h, uint32_t bg)
{
    lv_obj_t *o = lv_obj_create(parent);
    lv_obj_remove_style_all(o);
    lv_obj_set_pos(o, x, y);
    lv_obj_set_size(o, w, h);
    lv_obj_set_style_bg_color(o, HEX(bg), 0);
    lv_obj_set_style_bg_opa(o, LV_OPA_COVER, 0);
    lv_obj_remove_flag(o, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_remove_flag(o, LV_OBJ_FLAG_CLICKABLE);
    return o;
}

static lv_obj_t *text(lv_obj_t *parent, const lv_font_t *f, uint32_t color, int x, int y, int w, const char *t)
{
    lv_obj_t *l = lv_label_create(parent);
    lv_obj_set_style_text_font(l, f, 0);
    lv_obj_set_style_text_color(l, HEX(color), 0);
    lv_obj_set_pos(l, x, y);
    if (w > 0) {
        lv_obj_set_width(l, w);
        lv_label_set_long_mode(l, LV_LABEL_LONG_DOT);
    }
    lv_label_set_text(l, t);
    return l;
}

static lv_obj_t *button(lv_obj_t *parent, int x, int y, int w, int h, const char *t, uint32_t bg, uint32_t ink,
                        lv_event_cb_t cb, void *data)
{
    lv_obj_t *b = lv_button_create(parent);
    lv_obj_remove_style_all(b);
    lv_obj_set_pos(b, x, y);
    lv_obj_set_size(b, w, h);
    lv_obj_set_style_radius(b, 10, 0);
    lv_obj_set_style_bg_color(b, HEX(bg), 0);
    lv_obj_set_style_bg_opa(b, LV_OPA_COVER, 0);
    lv_obj_set_style_bg_color(b, lv_color_lighten(HEX(bg), LV_OPA_20), LV_STATE_PRESSED);
    lv_obj_set_style_border_color(b, HEX(C_LINE), 0);
    lv_obj_set_style_border_width(b, 1, 0);
    lv_obj_t *l = lv_label_create(b);
    lv_obj_set_style_text_font(l, &vio_22b, 0);
    lv_obj_set_style_text_color(l, HEX(ink), 0);
    lv_label_set_text(l, t);
    lv_obj_center(l);
    lv_obj_add_event_cb(b, cb, LV_EVENT_CLICKED, data);
    return b;
}

static void set_text(lv_obj_t *l, const char *t, uint32_t color)
{
    lv_label_set_text(l, t);
    lv_obj_set_style_text_color(l, HEX(color), 0);
}

// ---------------------------------------------------------------- pagina Impianti

static int plant_pages(void)
{
    int n = s_have ? s_snap->n_items : 0;
    return n ? (n + TILES - 1) / TILES : 1;
}

static void parts_text(char *b, size_t n, const m_item_t *it)
{
    b[0] = 0;
    for (int i = 0; i < it->n_parts; i++) {
        const m_part_t *p = &it->parts[i];
        const char *st = !strcmp(p->state, "armed")      ? "inserita"
                         : !strcmp(p->state, "partial")  ? "parziale"
                         : !strcmp(p->state, "disarmed") ? "disinserita"
                                                         : "non nota";
        char one[64];
        if (p->name[0]) {
            snprintf(one, sizeof one, "%s %s", p->name, st);
        } else {
            snprintf(one, sizeof one, "P%s %s", p->number, st);
        }
        size_t len = strlen(b);
        snprintf(b + len, n - len, "%s%s", len ? " " DOT " " : "", one);
    }
}

static void tile_paint(tile_t *t)
{
    uint32_t bg = t->bg;
    lv_color_t c = HEX(bg);
    if (t->fresh && s_blink) {
        c = lv_color_lighten(c, LV_OPA_40);
    }
    lv_obj_set_style_bg_color(t->box, c, 0);
}

static void fill_tile(tile_t *t, const m_item_t *it)
{
    char st[64], i1[128], i2[160], a[32], h[24];
    uint32_t bg = C_CARD, bar, stc, ink = C_INK, sub = C_MUTED, border = C_LINE;
    t->fresh = false;
    if (it->n_alarms) {
        const m_alarm_t *al = &it->alarms[0];
        for (int i = 0; i < it->n_alarms; i++) {
            t->fresh |= it->alarms[i].taken_by[0] == 0;
        }
        bg = cat_bg(al->cat);
        bar = stc = ink = 0xFFFFFF;
        sub = 0xF3E6E8;
        border = bg;
        if (it->unacked > 1) {
            snprintf(st, sizeof st, "%s (+%d)", model_cat_label(al->cat), it->unacked - 1);
        } else {
            snprintf(st, sizeof st, "%s", model_cat_label(al->cat));
        }
        join(i1, sizeof i1, al->desc, al->where);
        if (al->taken_by[0]) {
            snprintf(i2, sizeof i2, "In gestione: %s", al->taken_by);
        } else {
            hhmm(h, sizeof h, al->at);
            ago(a, sizeof a, al->at);
            snprintf(i2, sizeof i2, "Da gestire " DOT " %s (%s)", h, a);
        }
    } else if (!strcmp(it->state, "offline")) {
        bg = 0x24141A;
        border = 0x6B2A33;
        bar = stc = C_RED;
        snprintf(st, sizeof st, "Non in linea");
        ago(a, sizeof a, it->last_seen);
        snprintf(i1, sizeof i1, "Ultimo contatto %s", a);
        snprintf(i2, sizeof i2, "%s", it->city);
    } else {
        bar = stc = arm_color(it->arm);
        const char *l = model_arm_label(it->arm);
        snprintf(st, sizeof st, "%s", l[0] ? l : (!strcmp(it->state, "never") ? "Mai collegata" : "Stato non noto"));
        if (it->arm_changed) {
            hhmm(h, sizeof h, it->arm_changed);
            ago(a, sizeof a, it->arm_changed);
            snprintf(i1, sizeof i1, "dalle %s (%s)", h, a);
        } else {
            snprintf(i1, sizeof i1, "%s", it->city);
        }
        if (it->n_parts) {
            parts_text(i2, sizeof i2, it);
        } else if (!strcmp(it->state, "online")) {
            ago(a, sizeof a, it->last_seen);
            snprintf(i2, sizeof i2, "In linea " DOT " %s", a);
        } else {
            i2[0] = 0;
        }
    }
    if (it->in_test) {
        border = C_AMBER;
        char tmp[160];
        snprintf(tmp, sizeof tmp, "%s", i2);
        join(i2, sizeof i2, "In prova", tmp);
    }
    t->bg = bg;
    lv_obj_set_style_border_color(t->box, HEX(border), 0);
    lv_obj_set_style_bg_color(t->bar, HEX(bar), 0);
    set_text(t->name, it->name[0] ? it->name : it->account, ink);
    set_text(t->state, st, stc);
    set_text(t->info1, i1, sub);
    set_text(t->info2, i2, sub);
    tile_paint(t);
    lv_obj_remove_flag(t->box, LV_OBJ_FLAG_HIDDEN);
}

static void render_plants(void)
{
    int n = s_have ? s_snap->n_items : 0;
    int pages = plant_pages();
    if (s_sub[UI_PAGE_PLANTS] >= pages) {
        s_sub[UI_PAGE_PLANTS] = 0;
    }
    int base = s_sub[UI_PAGE_PLANTS] * TILES;
    for (int i = 0; i < TILES; i++) {
        if (base + i < n) {
            fill_tile(&s_tile[i], &s_snap->items[base + i]);
        } else {
            s_tile[i].fresh = false;
            lv_obj_add_flag(s_tile[i].box, LV_OBJ_FLAG_HIDDEN);
        }
    }
    if (n) {
        lv_obj_add_flag(s_plants_empty, LV_OBJ_FLAG_HIDDEN);
    } else {
        lv_obj_remove_flag(s_plants_empty, LV_OBJ_FLAG_HIDDEN);
    }
}

// ---------------------------------------------------------------- pagina Servizi

static void render_services(void)
{
    const m_snapshot_t *s = s_snap;
    char a[32], h[24], b[160];
    for (int i = 0; i < M_MAX_RX; i++) {
        rxrow_t *r = &s_rx[i];
        if (!s_have || i >= s->n_rx || i >= RX_ROWS) {
            lv_obj_add_flag(r->box, LV_OBJ_FLAG_HIDDEN);
            continue;
        }
        const m_rx_t *x = &s->rx[i];
        uint32_t c = C_UNKNOWN;
        const char *st = "Stato non noto";
        if (!strcmp(x->state, "online")) {
            c = C_OK;
            st = "In linea";
        } else if (!strcmp(x->state, "offline")) {
            c = C_RED;
            st = "Non in linea";
        } else if (!strcmp(x->state, "never")) {
            c = C_AMBER;
            st = "Mai collegato";
        } else if (!strcmp(x->state, "disabled")) {
            st = "Spento";
        }
        lv_obj_set_style_bg_color(r->dot, HEX(c), 0);
        set_text(r->name, x->name, C_INK);
        set_text(r->state, st, c);
        if (x->age >= 0) {
            int64_t t = server_now() - x->age;
            ago(a, sizeof a, t);
            snprintf(b, sizeof b, "ultimo segnale %s", a);
        } else {
            snprintf(b, sizeof b, "nessun segnale");
        }
        set_text(r->age, b, C_MUTED);
        lv_obj_remove_flag(r->box, LV_OBJ_FLAG_HIDDEN);
    }
    if (s_have && s->n_rx) {
        lv_obj_add_flag(s_rx_empty, LV_OBJ_FLAG_HIDDEN);
    } else {
        lv_obj_remove_flag(s_rx_empty, LV_OBJ_FLAG_HIDDEN);
    }
    if (!s_have) {
        return;
    }
    // copia di sicurezza
    if (s->has_backup) {
        hhmm(h, sizeof h, s->backup_at);
        ago(a, sizeof a, s->backup_at);
        bool old = server_now() - s->backup_at > 26 * 3600;
        set_text(s_inf[0].value, !s->backup_ok ? "Da controllare" : old ? "Vecchia" : "Riuscita",
                 !s->backup_ok ? C_RED : old ? C_AMBER : C_OK);
        snprintf(b, sizeof b, "ultima: %s (%s)", h, a);
        set_text(s_inf[0].detail, b, C_MUTED);
    } else {
        set_text(s_inf[0].value, "Nessuna copia", C_RED);
        set_text(s_inf[0].detail, "non ci sono copie salvate", C_MUTED);
    }
    // server
    const char *role = !strcmp(s->node_role, "primary") ? "Principale"
                       : !strcmp(s->node_role, "replica") ? "Replica"
                                                          : (s->node_role[0] ? s->node_role : "Non noto");
    snprintf(b, sizeof b, "%s%s", role, s->node_writable ? "" : " (sola lettura)");
    set_text(s_inf[1].value, b, (!strcmp(s->node_state, "active") || !strcmp(s->node_state, "ok")) ? C_OK : C_AMBER);
    if (s->n_replicas) {
        b[0] = 0;
        for (int i = 0; i < s->n_replicas; i++) {
            ago(a, sizeof a, s->replica_seen[i]);
            size_t len = strlen(b);
            snprintf(b + len, sizeof b - len, "%s%s %s", i ? ", " : "Repliche: ", s->replicas[i], a);
        }
    } else {
        snprintf(b, sizeof b, "Nessuna replica collegata");
    }
    set_text(s_inf[1].detail, b, C_MUTED);
    snprintf(b, sizeof b, "%d", s->operators);
    set_text(s_inf[2].value, b, s->operators ? C_INK : C_AMBER);
    set_text(s_inf[2].detail, s->operators ? "con l'app o il pannello aperti" : "nessuno collegato adesso", C_MUTED);
    set_text(s_inf[3].value, s->version[0] ? s->version : "-", C_INK);
    snprintf(b, sizeof b, "monitor %s", s_version);
    set_text(s_inf[3].detail, b, C_MUTED);
}

// ---------------------------------------------------------------- pagina Guardie

static int guard_pages(void)
{
    int n = s_have ? s_snap->n_guards : 0;
    return n ? (n + GROWS - 1) / GROWS : 1;
}

static void render_guards(void)
{
    int n = s_have ? s_snap->n_guards : 0;
    int pages = guard_pages();
    if (s_sub[UI_PAGE_GUARDS] >= pages) {
        s_sub[UI_PAGE_GUARDS] = 0;
    }
    int base = s_sub[UI_PAGE_GUARDS] * GROWS;
    char st[96], line[192], a[32], h[24], d[24];
    for (int i = 0; i < GROWS; i++) {
        grow_t *r = &s_grow[i];
        if (base + i >= n) {
            lv_obj_add_flag(r->box, LV_OBJ_FLAG_HIDDEN);
            continue;
        }
        const m_guard_t *g = &s_snap->guards[base + i];
        uint32_t c = C_MUTED;
        if (g->has_job) {
            if (g->job_arrived) {
                c = C_OK;
                snprintf(st, sizeof st, "Sul posto: %s", g->job_site);
            } else if (g->job_accepted) {
                c = C_ACCENT;
                snprintf(st, sizeof st, "In viaggio: %s", g->job_site);
            } else {
                c = C_AMBER;
                hhmm(h, sizeof h, g->job_sent);
                snprintf(st, sizeof st, "Intervento da accettare: %s (%s)", g->job_site, h);
            }
        } else {
            snprintf(st, sizeof st, "In servizio, libera");
        }
        uint32_t lc = C_MUTED;
        if (g->has_pos) {
            ago(a, sizeof a, g->pos_at);
            char where[96];
            if (g->has_near) {
                if (g->near_m < 1000) {
                    snprintf(d, sizeof d, "%d m", g->near_m);
                } else {
                    snprintf(d, sizeof d, "%d,%d km", g->near_m / 1000, (g->near_m % 1000) / 100);
                }
                snprintf(where, sizeof where, "a %s da %s", d, g->near_site);
            } else {
                snprintf(where, sizeof where, "%.5f, %.5f", g->lat, g->lon);
            }
            if (g->acc > 0) {
                snprintf(line, sizeof line, "%s " DOT " posizione %s " DOT " precisione %d m", where, a, g->acc);
            } else {
                snprintf(line, sizeof line, "%s " DOT " posizione %s", where, a);
            }
            if (server_now() - g->pos_at > 300) {
                lc = C_AMBER;     // più di 5 minuti senza posizione: telefono spento o senza rete?
            }
        } else {
            snprintf(line, sizeof line, "Posizione non ancora ricevuta dal telefono");
            lc = C_AMBER;
        }
        set_text(r->name, g->name, C_INK);
        set_text(r->status, st, c);
        set_text(r->line, line, lc);
        lv_obj_remove_flag(r->box, LV_OBJ_FLAG_HIDDEN);
    }
    if (n) {
        lv_obj_add_flag(s_guards_empty, LV_OBJ_FLAG_HIDDEN);
    } else {
        lv_obj_remove_flag(s_guards_empty, LV_OBJ_FLAG_HIDDEN);
    }
}

// ---------------------------------------------------------------- barra in alto e in basso

static void render_bars(void)
{
    char b[200], h[24];
    // pagine Servizi e Guardie solo se attivate per questo monitor
    bool show[UI_PAGE_COUNT] = {true, s_have && s_snap->has_services, s_have && s_snap->has_guards, true};
    if (!show[s_page]) {
        s_page = UI_PAGE_PLANTS;
    }
    int x = 150;
    for (int i = 0; i < UI_PAGE_COUNT; i++) {
        if (!show[i]) {
            lv_obj_add_flag(s_tabs[i], LV_OBJ_FLAG_HIDDEN);
            lv_obj_add_flag(s_pages[i], LV_OBJ_FLAG_HIDDEN);
            continue;
        }
        lv_obj_remove_flag(s_tabs[i], LV_OBJ_FLAG_HIDDEN);
        lv_obj_set_x(s_tabs[i], x);
        x += lv_obj_get_width(s_tabs[i]) + 6;
        bool on = i == s_page;
        lv_obj_set_style_bg_color(s_tabs[i], HEX(on ? C_RAISED : C_CARD), 0);
        lv_obj_set_style_border_color(s_tabs[i], HEX(on ? C_ACCENT : C_CARD), 0);
        if (on) {
            lv_obj_remove_flag(s_pages[i], LV_OBJ_FLAG_HIDDEN);
        } else {
            lv_obj_add_flag(s_pages[i], LV_OBJ_FLAG_HIDDEN);
        }
    }
    // riepilogo
    int al = 0, off = 0;
    if (s_have) {
        for (int i = 0; i < s_snap->n_items; i++) {
            al += s_snap->items[i].n_alarms > 0;
            off += s_snap->items[i].n_alarms == 0 && !strcmp(s_snap->items[i].state, "offline");
        }
    }
    if (!s_have) {
        set_text(s_summary, "", C_MUTED);
    } else if (al || off) {
        char x1[32] = "", x2[32] = "";
        if (al) {
            snprintf(x1, sizeof x1, "%d in allarme", al);
        }
        if (off) {
            snprintf(x2, sizeof x2, "%d non in linea", off);
        }
        snprintf(b, sizeof b, "%s%s%s", x1, (x1[0] && x2[0]) ? "\n" : "", x2);
        set_text(s_summary, b, C_RED);
        lv_obj_set_y(s_summary, (x1[0] && x2[0]) ? 8 : 18);
    } else {
        snprintf(b, sizeof b, "%d impianti, tutto regolare", s_snap->n_items);
        set_text(s_summary, b, C_OK);
        lv_obj_set_y(s_summary, 8);
    }
    // ultimo evento
    if (s_have && s_snap->n_recent) {
        const m_event_t *e = &s_snap->recent[0];
        char w[160];
        hhmm(h, sizeof h, e->at);
        join(w, sizeof w, e->desc, e->where);
        snprintf(b, sizeof b, "%s  %s " DOT " %s%s", h, e->site, w, e->in_test ? " (prova)" : "");
        set_text(s_ticker, b, cat_ink(e->cat));
    } else {
        set_text(s_ticker, s_have ? "Nessun evento recente" : "", C_MUTED);
    }
    // pagine
    int pages = s_page == UI_PAGE_PLANTS ? plant_pages() : s_page == UI_PAGE_GUARDS ? guard_pages() : 1;
    if (pages > 1) {
        snprintf(b, sizeof b, "Pagina %d di %d  \xC2\xBB", s_sub[s_page] + 1, pages);
        lv_label_set_text(s_pager, b);
    } else {
        lv_label_set_text(s_pager, "");
    }
}

static void render(void)
{
    render_bars();
    switch (s_page) {
    case UI_PAGE_PLANTS:
        render_plants();
        break;
    case UI_PAGE_SERVICES:
        render_services();
        break;
    case UI_PAGE_GUARDS:
        render_guards();
        break;
    default:
        break;
    }
    render_bars();
}

// ---------------------------------------------------------------- eventi

static void next_sub(int dir)
{
    int pages = s_page == UI_PAGE_PLANTS ? plant_pages() : s_page == UI_PAGE_GUARDS ? guard_pages() : 1;
    if (pages > 1) {
        s_sub[s_page] = (s_sub[s_page] + dir + pages) % pages;
        render();
    }
}

static void on_tab(lv_event_t *e)
{
    ui_goto((int)(intptr_t)lv_event_get_user_data(e));
}

static void on_pager(lv_event_t *e)
{
    (void)e;
    next_sub(1);
}

static void on_gesture(lv_event_t *e)
{
    (void)e;
    lv_dir_t d = lv_indev_get_gesture_dir(lv_indev_active());
    if (d == LV_DIR_LEFT) {
        next_sub(1);
    } else if (d == LV_DIR_RIGHT) {
        next_sub(-1);
    }
}

static void on_bri(lv_event_t *e)
{
    int v = lv_slider_get_value(s_bri);
    lv_label_set_text_fmt(s_bri_val, "%d%%", v);
    if (s_cb && s_cb->brightness) {
        s_cb->brightness(v, lv_event_get_code(e) == LV_EVENT_RELEASED);
    }
}

static void close_confirm(lv_event_t *e)
{
    (void)e;
    lv_obj_add_flag(s_confirm, LV_OBJ_FLAG_HIDDEN);
}

static void do_reconfigure(lv_event_t *e)
{
    close_confirm(e);
    if (s_cb && s_cb->reconfigure) {
        s_cb->reconfigure();
    }
}

static void ask_reconfigure(lv_event_t *e)
{
    (void)e;
    lv_obj_move_foreground(s_confirm);
    lv_obj_remove_flag(s_confirm, LV_OBJ_FLAG_HIDDEN);
}

static bool any_fresh(void)
{
    if (!s_have) {
        return false;
    }
    for (int i = 0; i < s_snap->n_items; i++) {
        for (int j = 0; j < s_snap->items[i].n_alarms; j++) {
            if (!s_snap->items[i].alarms[j].taken_by[0]) {
                return true;
            }
        }
    }
    return false;
}

static void blink_cb(lv_timer_t *t)
{
    (void)t;
    s_blink = !s_blink;
    if (s_page != UI_PAGE_PLANTS) {
        return;
    }
    for (int i = 0; i < TILES; i++) {
        if (s_tile[i].fresh) {
            tile_paint(&s_tile[i]);
        }
    }
}

static void second_cb(lv_timer_t *t)
{
    (void)t;
    static int n;
    time_t now = time(NULL);
    if (now > 1700000000) {     // orologio già sincronizzato
        struct tm tm;
        localtime_r(&now, &tm);
        lv_label_set_text_fmt(s_clock, "%02d:%02d", tm.tm_hour, tm.tm_min);
    } else {
        lv_label_set_text(s_clock, "--:--");
    }
    n++;
    if (s_have && n % 15 == 0) {
        render();               // «2 min fa» e simili
    }
    // cambio pagina da solo dopo 30 s senza tocchi, ma non se c'è un allarme da gestire (è in prima pagina)
    if (n % 10 == 0 && lv_display_get_inactive_time(NULL) > 30000) {
        if (s_page == UI_PAGE_PLANTS && any_fresh()) {
            if (s_sub[UI_PAGE_PLANTS]) {
                s_sub[UI_PAGE_PLANTS] = 0;
                render();
            }
        } else if (s_page == UI_PAGE_PLANTS || s_page == UI_PAGE_GUARDS) {
            next_sub(1);
        }
    }
}

// ---------------------------------------------------------------- costruzione

static void build_top(lv_obj_t *scr)
{
    lv_obj_t *top = box(scr, 0, 0, SCR_W, TOP_H, C_CARD);
    lv_obj_set_style_border_side(top, LV_BORDER_SIDE_BOTTOM, 0);
    lv_obj_set_style_border_color(top, HEX(C_LINE), 0);
    lv_obj_set_style_border_width(top, 1, 0);
    text(top, &vio_22b, C_ACCENT, 16, 15, 0, "Vegl-IO");
    static const char *names[UI_PAGE_COUNT] = {"Impianti", "Servizi", "Guardie", LV_SYMBOL_SETTINGS};
    static const int widths[UI_PAGE_COUNT] = {116, 106, 106, 52};
    for (int i = 0; i < UI_PAGE_COUNT; i++) {
        lv_obj_t *b = lv_button_create(top);
        lv_obj_remove_style_all(b);
        lv_obj_set_pos(b, 150, 7);
        lv_obj_set_size(b, widths[i], 42);
        lv_obj_set_style_radius(b, 8, 0);
        lv_obj_set_style_bg_opa(b, LV_OPA_COVER, 0);
        lv_obj_set_style_border_side(b, LV_BORDER_SIDE_BOTTOM, 0);
        lv_obj_set_style_border_width(b, 3, 0);
        lv_obj_t *l = lv_label_create(b);
        lv_obj_set_style_text_font(l, &vio_22, 0);
        lv_obj_set_style_text_color(l, HEX(C_TEXT), 0);
        lv_label_set_text(l, names[i]);
        lv_obj_center(l);
        lv_obj_add_event_cb(b, on_tab, LV_EVENT_CLICKED, (void *)(intptr_t)i);
        s_tabs[i] = b;
    }
    s_summary = text(top, &vio_16, C_MUTED, 540, 18, 170, "");
    lv_label_set_long_mode(s_summary, LV_LABEL_LONG_WRAP);
    lv_obj_set_style_text_align(s_summary, LV_TEXT_ALIGN_RIGHT, 0);
    s_clock = text(top, &vio_22b, C_INK, 718, 15, 70, "--:--");
    lv_obj_set_style_text_align(s_clock, LV_TEXT_ALIGN_RIGHT, 0);
}

static void build_bottom(lv_obj_t *scr)
{
    lv_obj_t *bot = box(scr, 0, SCR_H - BOT_H, SCR_W, BOT_H, C_CARD);
    lv_obj_set_style_border_side(bot, LV_BORDER_SIDE_TOP, 0);
    lv_obj_set_style_border_color(bot, HEX(C_LINE), 0);
    lv_obj_set_style_border_width(bot, 1, 0);
    s_ticker = text(bot, &vio_16, C_TEXT, 14, 8, 600, "");
    s_pager = text(bot, &vio_16, C_ACCENT, 620, 8, 166, "");
    lv_obj_set_style_text_align(s_pager, LV_TEXT_ALIGN_RIGHT, 0);
    lv_obj_add_flag(s_pager, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_set_ext_click_area(s_pager, 12);
    lv_obj_add_event_cb(s_pager, on_pager, LV_EVENT_CLICKED, NULL);
}

static lv_obj_t *page(void)
{
    lv_obj_t *p = box(s_content, 0, 0, SCR_W, CONT_H, C_BG);
    lv_obj_add_flag(p, LV_OBJ_FLAG_CLICKABLE);      // riceve gli scorrimenti col dito
    lv_obj_add_event_cb(p, on_gesture, LV_EVENT_GESTURE, NULL);
    lv_obj_add_flag(p, LV_OBJ_FLAG_HIDDEN);
    return p;
}

static void build_plants(void)
{
    lv_obj_t *p = s_pages[UI_PAGE_PLANTS] = page();
    const int gap = 8, w = (SCR_W - gap * (COLS + 1)) / COLS, h = (CONT_H - gap * (ROWS + 1)) / ROWS;
    for (int i = 0; i < TILES; i++) {
        tile_t *t = &s_tile[i];
        int x = gap + (i % COLS) * (w + gap), y = gap + (i / COLS) * (h + gap);
        t->box = box(p, x, y, w, h, C_CARD);
        lv_obj_set_style_radius(t->box, 10, 0);
        lv_obj_set_style_border_width(t->box, 1, 0);
        lv_obj_set_style_clip_corner(t->box, true, 0);
        lv_obj_add_flag(t->box, LV_OBJ_FLAG_EVENT_BUBBLE | LV_OBJ_FLAG_GESTURE_BUBBLE);
        t->bar = box(t->box, 0, 0, 6, h, C_UNKNOWN);
        t->name = text(t->box, &vio_22b, C_INK, 16, 8, w - 26, "");
        t->state = text(t->box, &vio_22b, C_INK, 16, 36, w - 26, "");
        t->info1 = text(t->box, &vio_16, C_MUTED, 16, 66, w - 26, "");
        t->info2 = text(t->box, &vio_16, C_MUTED, 16, 88, w - 26, "");
        lv_obj_add_flag(t->box, LV_OBJ_FLAG_HIDDEN);
    }
    s_plants_empty = text(p, &vio_22, C_MUTED, 0, 170, SCR_W, "Nessun impianto da mostrare su questo monitor");
    lv_obj_set_style_text_align(s_plants_empty, LV_TEXT_ALIGN_CENTER, 0);
}

static void build_services(void)
{
    lv_obj_t *p = s_pages[UI_PAGE_SERVICES] = page();
    lv_obj_t *left = box(p, 8, 8, 470, CONT_H - 16, C_CARD);
    lv_obj_set_style_radius(left, 10, 0);
    text(left, &vio_16, C_MUTED, 16, 12, 0, "Ricevitori degli allarmi");
    for (int i = 0; i < M_MAX_RX; i++) {
        rxrow_t *r = &s_rx[i];
        r->box = box(left, 8, 40 + i * 52, 454, 50, C_CARD);
        r->dot = box(r->box, 8, 11, 14, 14, C_UNKNOWN);
        lv_obj_set_style_radius(r->dot, LV_RADIUS_CIRCLE, 0);
        r->name = text(r->box, &vio_22b, C_INK, 32, 3, 270, "");
        r->state = text(r->box, &vio_16, C_OK, 300, 7, 146, "");
        lv_obj_set_style_text_align(r->state, LV_TEXT_ALIGN_RIGHT, 0);
        r->age = text(r->box, &vio_16, C_MUTED, 32, 28, 414, "");
        lv_obj_add_flag(r->box, LV_OBJ_FLAG_HIDDEN);
    }
    s_rx_empty = text(left, &vio_22, C_MUTED, 16, 60, 430, "Nessun ricevitore configurato");
    static const char *titles[4] = {"Copia di sicurezza", "Server", "Operatori collegati", "Versione della centrale"};
    const int h = (CONT_H - 16 - 3 * 8) / 4;
    for (int i = 0; i < 4; i++) {
        lv_obj_t *c = box(p, 486, 8 + i * (h + 8), 306, h, C_CARD);
        lv_obj_set_style_radius(c, 10, 0);
        s_inf[i].title = text(c, &vio_16, C_MUTED, 14, 8, 280, titles[i]);
        s_inf[i].value = text(c, &vio_22b, C_INK, 14, 30, 280, "-");
        s_inf[i].detail = text(c, &vio_16, C_MUTED, 14, 60, 280, "");
    }
}

static void build_guards(void)
{
    lv_obj_t *p = s_pages[UI_PAGE_GUARDS] = page();
    const int gap = 6, h = (CONT_H - gap * (GROWS + 1)) / GROWS;
    for (int i = 0; i < GROWS; i++) {
        grow_t *r = &s_grow[i];
        r->box = box(p, 8, gap + i * (h + gap), SCR_W - 16, h, C_CARD);
        lv_obj_set_style_radius(r->box, 10, 0);
        lv_obj_add_flag(r->box, LV_OBJ_FLAG_EVENT_BUBBLE | LV_OBJ_FLAG_GESTURE_BUBBLE);
        r->name = text(r->box, &vio_22b, C_INK, 16, 5, 300, "");
        r->status = text(r->box, &vio_16, C_MUTED, 320, 9, SCR_W - 16 - 336, "");
        lv_obj_set_style_text_align(r->status, LV_TEXT_ALIGN_RIGHT, 0);
        r->line = text(r->box, &vio_16, C_MUTED, 16, 33, SCR_W - 48, "");
        lv_obj_add_flag(r->box, LV_OBJ_FLAG_HIDDEN);
    }
    s_guards_empty = text(p, &vio_22, C_MUTED, 0, 170, SCR_W, "Nessuna guardia in servizio in questo momento");
    lv_obj_set_style_text_align(s_guards_empty, LV_TEXT_ALIGN_CENTER, 0);
}

static void build_settings(int brightness)
{
    lv_obj_t *p = s_pages[UI_PAGE_SETTINGS] = page();
    lv_obj_t *c = box(p, 8, 8, SCR_W - 16, CONT_H - 16, C_CARD);
    lv_obj_set_style_radius(c, 10, 0);
    text(c, &vio_22b, C_INK, 24, 18, 0, "Luminosità dello schermo");
    s_bri = lv_slider_create(c);
    lv_obj_set_pos(s_bri, 30, 66);
    lv_obj_set_size(s_bri, 560, 14);
    lv_slider_set_range(s_bri, 10, 100);
    lv_slider_set_value(s_bri, brightness, LV_ANIM_OFF);
    lv_obj_set_style_bg_color(s_bri, HEX(C_LINE), LV_PART_MAIN);
    lv_obj_set_style_bg_color(s_bri, HEX(C_ACCENT), LV_PART_INDICATOR);
    lv_obj_set_style_bg_color(s_bri, HEX(C_INK), LV_PART_KNOB);
    lv_obj_set_style_pad_all(s_bri, 8, LV_PART_KNOB);
    lv_obj_add_event_cb(s_bri, on_bri, LV_EVENT_VALUE_CHANGED, NULL);
    lv_obj_add_event_cb(s_bri, on_bri, LV_EVENT_RELEASED, NULL);
    s_bri_val = text(c, &vio_22b, C_INK, 620, 58, 80, "");
    lv_label_set_text_fmt(s_bri_val, "%d%%", brightness);
    text(c, &vio_22b, C_INK, 24, 110, 0, "Informazioni");
    s_info_txt = text(c, &vio_16, C_TEXT, 24, 144, 0, "");
    lv_obj_set_width(s_info_txt, 720);
    lv_label_set_long_mode(s_info_txt, LV_LABEL_LONG_WRAP);
    text(c, &vio_16, C_MUTED, 24, 292, 450,
         "Per cambiare la rete Wi-Fi o la centrale a cui è collegato.");
    button(c, 488, 280, 272, 50, "Configura di nuovo", 0x3A1A20, 0xFFC9CE, ask_reconfigure, NULL);
}

static void build_overlays(lv_obj_t *scr)
{
    // avvisi
    s_msg = box(scr, 0, 0, SCR_W, SCR_H, C_BG);
    lv_obj_add_flag(s_msg, LV_OBJ_FLAG_CLICKABLE);
    text(s_msg, &vio_22b, C_ACCENT, 40, 34, 0, "Vegl-IO Monitor");
    s_msg_spin = lv_spinner_create(s_msg);
    lv_obj_set_size(s_msg_spin, 56, 56);
    lv_obj_set_pos(s_msg_spin, 40, 120);
    lv_obj_set_style_arc_color(s_msg_spin, HEX(C_LINE), LV_PART_MAIN);
    lv_obj_set_style_arc_color(s_msg_spin, HEX(C_ACCENT), LV_PART_INDICATOR);
    lv_obj_set_style_arc_width(s_msg_spin, 6, LV_PART_MAIN);
    lv_obj_set_style_arc_width(s_msg_spin, 6, LV_PART_INDICATOR);
    s_msg_title = text(s_msg, &vio_32b, C_INK, 40, 200, 720, "");
    s_msg_text = text(s_msg, &vio_22, C_TEXT, 40, 252, 0, "");
    lv_obj_set_width(s_msg_text, 720);
    lv_label_set_long_mode(s_msg_text, LV_LABEL_LONG_WRAP);
    s_msg_btn = button(s_msg, 40, 400, 300, 54, "Configura di nuovo", C_RAISED, C_INK, ask_reconfigure, NULL);
    lv_obj_add_flag(s_msg, LV_OBJ_FLAG_HIDDEN);

    // configurazione dal telefono
    s_setup = box(scr, 0, 0, SCR_W, SCR_H, C_BG);
    lv_obj_add_flag(s_setup, LV_OBJ_FLAG_CLICKABLE);
    text(s_setup, &vio_32b, C_INK, 36, 26, 0, "Configura il monitor");
    lv_obj_t *qbg = box(s_setup, 36, 90, 252, 252, 0xFFFFFF);
    lv_obj_set_style_radius(qbg, 12, 0);
    s_setup_qr = lv_qrcode_create(qbg);
    lv_qrcode_set_size(s_setup_qr, 220);
    lv_qrcode_set_dark_color(s_setup_qr, lv_color_black());
    lv_qrcode_set_light_color(s_setup_qr, lv_color_white());
    lv_obj_center(s_setup_qr);
    text(s_setup, &vio_16, C_MUTED, 36, 352, 252, "Inquadra per collegarti");
    s_setup_steps = text(s_setup, &vio_22, C_TEXT, 316, 90, 0, "");
    lv_obj_set_width(s_setup_steps, 456);
    lv_label_set_long_mode(s_setup_steps, LV_LABEL_LONG_WRAP);
    s_setup_note = text(s_setup, &vio_16, C_AMBER, 36, 400, 0, "");
    lv_obj_set_width(s_setup_note, 728);
    lv_label_set_long_mode(s_setup_note, LV_LABEL_LONG_WRAP);
    lv_obj_add_flag(s_setup, LV_OBJ_FLAG_HIDDEN);

    // conferma
    s_confirm = box(scr, 0, 0, SCR_W, SCR_H, 0x000000);
    lv_obj_set_style_bg_opa(s_confirm, LV_OPA_70, 0);
    lv_obj_add_flag(s_confirm, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_t *card = box(s_confirm, 120, 110, 560, 260, C_RAISED);
    lv_obj_set_style_radius(card, 14, 0);
    text(card, &vio_22b, C_INK, 28, 24, 500, "Configurare di nuovo il monitor?");
    lv_obj_t *t = text(card, &vio_16, C_TEXT, 28, 66, 0,
                       "Il monitor apre la sua rete per la configurazione dal telefono: potrai cambiare la rete "
                       "Wi-Fi e, con un nuovo link di abbinamento, la centrale. Se lo spegni e riaccendi senza "
                       "salvare, riparte come prima.");
    lv_obj_set_width(t, 504);
    lv_label_set_long_mode(t, LV_LABEL_LONG_WRAP);
    button(card, 28, 180, 220, 54, "Annulla", C_CARD, C_INK, close_confirm, NULL);
    button(card, 264, 180, 268, 54, "Configura di nuovo", 0x8A1F2A, 0xFFFFFF, do_reconfigure, NULL);
    lv_obj_add_flag(s_confirm, LV_OBJ_FLAG_HIDDEN);
}

void ui_init(const ui_callbacks_t *cb, int brightness, const char *firmware_version)
{
    s_cb = cb;
    snprintf(s_version, sizeof s_version, "%s", firmware_version);
    s_snap = calloc(1, sizeof *s_snap);     // ~130 KB: sul monitor finisce nella PSRAM
    lv_obj_t *scr = lv_screen_active();
    lv_obj_set_style_bg_color(scr, HEX(C_BG), 0);
    lv_obj_set_style_bg_opa(scr, LV_OPA_COVER, 0);
    lv_obj_remove_flag(scr, LV_OBJ_FLAG_SCROLLABLE);

    build_top(scr);
    s_content = box(scr, 0, CONT_Y, SCR_W, CONT_H, C_BG);
    build_plants();
    build_services();
    build_guards();
    build_settings(brightness);
    s_banner = box(scr, 0, SCR_H - 44, SCR_W, 44, 0x5A3A0A);      // copre la riga degli eventi, non gli impianti
    s_banner_txt = text(s_banner, &vio_22b, 0xFFE2B0, 16, 10, SCR_W - 32, "");
    lv_obj_add_flag(s_banner, LV_OBJ_FLAG_HIDDEN);
    build_bottom(scr);
    lv_obj_move_foreground(s_banner);
    build_overlays(scr);

    lv_timer_create(blink_cb, 600, NULL);
    lv_timer_create(second_cb, 1000, NULL);
    render();
}

// ---------------------------------------------------------------- funzioni pubbliche

static void hide_overlays(void)
{
    lv_obj_add_flag(s_msg, LV_OBJ_FLAG_HIDDEN);
    lv_obj_add_flag(s_setup, LV_OBJ_FLAG_HIDDEN);
}

void ui_goto(int page)
{
    if (page < 0 || page >= UI_PAGE_COUNT) {
        return;
    }
    s_page = page;
    render();
}

void ui_show_message(const char *title, const char *msg, bool error, bool busy, bool reconfigure)
{
    hide_overlays();
    set_text(s_msg_title, title, error ? C_RED : C_INK);
    lv_label_set_text(s_msg_text, msg);
    if (busy) {
        lv_obj_remove_flag(s_msg_spin, LV_OBJ_FLAG_HIDDEN);
    } else {
        lv_obj_add_flag(s_msg_spin, LV_OBJ_FLAG_HIDDEN);
    }
    if (reconfigure) {
        lv_obj_remove_flag(s_msg_btn, LV_OBJ_FLAG_HIDDEN);
    } else {
        lv_obj_add_flag(s_msg_btn, LV_OBJ_FLAG_HIDDEN);
    }
    lv_obj_move_foreground(s_msg);
    lv_obj_remove_flag(s_msg, LV_OBJ_FLAG_HIDDEN);
    lv_obj_add_flag(s_confirm, LV_OBJ_FLAG_HIDDEN);
}

static void qr_escape(char *dst, size_t n, const char *src)
{
    size_t l = 0;
    for (; *src && l + 3 < n; src++) {
        if (strchr("\\;,:\"", *src)) {
            dst[l++] = '\\';
        }
        dst[l++] = *src;
    }
    dst[l] = 0;
}

void ui_show_setup(const char *ap_ssid, const char *ap_pass, const char *url, const char *note)
{
    hide_overlays();
    char qr[160], steps[600];
    // formato standard delle reti Wi-Fi nei codici QR (i caratteri speciali vanno preceduti da \)
    char es[80], ep[80];
    qr_escape(es, sizeof es, ap_ssid);
    qr_escape(ep, sizeof ep, ap_pass);
    snprintf(qr, sizeof qr, "WIFI:T:WPA;S:%s;P:%s;;", es, ep);
    lv_qrcode_update(s_setup_qr, qr, strlen(qr));
    snprintf(steps, sizeof steps,
             "1. Nel pannello della centrale apri Gestione " DOT " Monitor, crea l'abbinamento e copia il link (vale 15 minuti).\n\n"
             "2. Collega il telefono alla rete «%s» (password %s) inquadrando il codice.\n\n"
             "3. Apri %s e inserisci la rete Wi-Fi e il link.",
             ap_ssid, ap_pass, url);
    lv_label_set_text(s_setup_steps, steps);
    lv_label_set_text(s_setup_note, note ? note : "");
    lv_obj_move_foreground(s_setup);
    lv_obj_remove_flag(s_setup, LV_OBJ_FLAG_HIDDEN);
    lv_obj_add_flag(s_confirm, LV_OBJ_FLAG_HIDDEN);
}

void ui_show_unpaired(void)
{
    s_have = false;
    ui_show_message("Abbinamento revocato",
                    "La centrale non riconosce più questo monitor. Nel pannello crea un nuovo abbinamento "
                    "(Gestione " DOT " Monitor), poi tocca «Configura di nuovo».",
                    true, false, true);
}

void ui_update(const m_snapshot_t *s)
{
    // allarmi nuovi: si torna alla prima pagina degli impianti
    bool fresh_new = false;
    int n = 0;
    static int ids[M_MAX_ITEMS * M_MAX_ALARMS];
    for (int i = 0; i < s->n_items; i++) {
        for (int j = 0; j < s->items[i].n_alarms; j++) {
            int id = s->items[i].alarms[j].id;
            ids[n++] = id;
            bool known = false;
            for (int k = 0; k < s_n_known; k++) {
                if (s_known[k] == id) {
                    known = true;
                    break;
                }
            }
            fresh_new |= !known && s_n_known >= 0;
        }
    }
    memcpy(s_known, ids, (size_t)n * sizeof ids[0]);
    s_n_known = n;
    if (fresh_new) {
        s_page = UI_PAGE_PLANTS;
        s_sub[UI_PAGE_PLANTS] = 0;
    }
    memcpy(s_snap, s, sizeof *s_snap);
    s_have = true;
    s_recv_tick = lv_tick_get();
    hide_overlays();
    render();
}

void ui_set_stale(bool stale, int64_t since)
{
    if (stale == s_stale && since == s_stale_since) {
        return;
    }
    s_stale = stale;
    s_stale_since = since;
    if (stale) {
        char h[24], b[160];
        time_t t = (time_t)since;
        struct tm tm;
        localtime_r(&t, &tm);
        snprintf(h, sizeof h, "%02d:%02d", tm.tm_hour, tm.tm_min);
        snprintf(b, sizeof b, LV_SYMBOL_WARNING "  Centrale non raggiungibile dalle %s: i dati non sono aggiornati", h);
        lv_label_set_text(s_banner_txt, b);
        lv_obj_remove_flag(s_banner, LV_OBJ_FLAG_HIDDEN);
        lv_obj_set_style_opa(s_content, LV_OPA_40, 0);
    } else {
        lv_obj_add_flag(s_banner, LV_OBJ_FLAG_HIDDEN);
        lv_obj_set_style_opa(s_content, LV_OPA_COVER, 0);
    }
}

void ui_set_info(const char *t)
{
    lv_label_set_text(s_info_txt, t);
}
