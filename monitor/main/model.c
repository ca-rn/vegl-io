#include "model.h"

#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

// ---------------------------------------------------------------- aiuti per il JSON

// un testo tagliato non deve finire a metà di una lettera accentata (UTF-8 su più byte)
static void utf8_trim(char *s)
{
    size_t len = strlen(s);
    size_t i = len;
    while (i > 0 && ((unsigned char)s[i - 1] & 0xC0) == 0x80) {
        i--;
    }
    if (i > 0) {
        unsigned char lead = (unsigned char)s[i - 1];
        size_t need = lead >= 0xF0 ? 4 : lead >= 0xE0 ? 3 : lead >= 0xC0 ? 2 : 1;
        if (len - (i - 1) < need) {
            s[i - 1] = 0;
        }
    }
}

static void copy_str(char *dst, size_t n, const cJSON *obj, const char *key)
{
    dst[0] = 0;
    const cJSON *v = cJSON_GetObjectItemCaseSensitive(obj, key);
    if (cJSON_IsString(v) && v->valuestring) {
        if (snprintf(dst, n, "%s", v->valuestring) >= (int)n) {
            utf8_trim(dst);
        }
    } else if (cJSON_IsNumber(v)) {
        snprintf(dst, n, "%g", v->valuedouble);
    }
}

static int get_int(const cJSON *obj, const char *key, int def)
{
    const cJSON *v = cJSON_GetObjectItemCaseSensitive(obj, key);
    return cJSON_IsNumber(v) ? (int)v->valuedouble : def;
}

static bool get_bool(const cJSON *obj, const char *key)
{
    const cJSON *v = cJSON_GetObjectItemCaseSensitive(obj, key);
    return cJSON_IsTrue(v) || (cJSON_IsNumber(v) && v->valuedouble != 0);
}

static int64_t get_time(const cJSON *obj, const char *key)
{
    const cJSON *v = cJSON_GetObjectItemCaseSensitive(obj, key);
    return cJSON_IsString(v) ? model_parse_iso(v->valuestring) : 0;
}

// «Zona 3 Ingresso · Partizione 2 Uffici», come nel sinottico web
static void where_of(char *dst, size_t n, const cJSON *e)
{
    char zone[16], zname[40], area[16], aname[40];
    copy_str(zone, sizeof zone, e, "zone");
    copy_str(zname, sizeof zname, e, "zone_name");
    copy_str(area, sizeof area, e, "area");
    copy_str(aname, sizeof aname, e, "area_name");
    char a[64] = "", b[64] = "";
    if (zone[0]) {
        snprintf(a, sizeof a, "Zona %s%s%s", zone, zname[0] ? " " : "", zname);
    }
    if (area[0] && strcmp(area, "0") != 0) {
        snprintf(b, sizeof b, "Partizione %s%s%s", area, aname[0] ? " " : "", aname);
    }
    snprintf(dst, n, "%s%s%s", a, (a[0] && b[0]) ? " \xC2\xB7 " : "", b);
}

// ---------------------------------------------------------------- date

static int64_t days_from_civil(int y, unsigned m, unsigned d)
{
    y -= m <= 2;
    const int64_t era = (y >= 0 ? y : y - 399) / 400;
    const unsigned yoe = (unsigned)(y - era * 400);
    const unsigned doy = (153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1;
    const unsigned doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    return era * 146097 + (int64_t)doe - 719468;
}

int64_t model_parse_iso(const char *s)
{
    if (!s) {
        return 0;
    }
    int y, mo, d, h = 0, mi = 0, se = 0;
    if (sscanf(s, "%4d-%2d-%2dT%2d:%2d:%2d", &y, &mo, &d, &h, &mi, &se) < 3) {
        return 0;
    }
    if (y < 2000 || mo < 1 || mo > 12 || d < 1 || d > 31) {
        return 0;
    }
    int64_t t = days_from_civil(y, (unsigned)mo, (unsigned)d) * 86400 + h * 3600 + mi * 60 + se;
    // fuso: «Z», «+01:00», «-0500»; le frazioni di secondo si saltano
    const char *p = strchr(s, 'T');
    if (p) {
        p += 9;     // "hh:mm:ss"
        while (*p == '.' || isdigit((unsigned char)*p)) {
            p++;
        }
        if (*p == '+' || *p == '-') {
            int oh = 0, om = 0;
            if (sscanf(p + 1, "%2d:%2d", &oh, &om) >= 1 || sscanf(p + 1, "%2d%2d", &oh, &om) >= 1) {
                int off = oh * 3600 + om * 60;
                t += (*p == '+') ? -off : off;
            }
        }
    }
    return t;
}

// ---------------------------------------------------------------- etichette

const char *model_cat_label(const char *c)
{
    static const char *const map[][2] = {
        {"alarm", "Allarme"}, {"fire", "Incendio / Gas"}, {"panic", "Panico"}, {"tamper", "Manomissione"},
        {"schedule", "Fuori orario"}, {"fault", "Guasto"}, {"restore", "Ripristino"}, {"arm", "Inserimento"},
        {"disarm", "Disinserimento"}, {"test", "Test"}, {"info", "Info"},
    };
    for (size_t i = 0; i < sizeof map / sizeof map[0]; i++) {
        if (strcmp(c, map[i][0]) == 0) {
            return map[i][1];
        }
    }
    return c;
}

const char *model_arm_label(const char *a)
{
    if (strcmp(a, "armed") == 0) {
        return "Inserito";
    }
    if (strcmp(a, "partial") == 0) {
        return "Inserito parziale";
    }
    if (strcmp(a, "disarmed") == 0) {
        return "Disinserito";
    }
    return "";
}

int model_order(const m_item_t *it)
{
    if (it->n_alarms) {
        bool fresh = false;
        int prio = 9;
        for (int i = 0; i < it->n_alarms; i++) {
            fresh |= it->alarms[i].taken_by[0] == 0;
            if (it->alarms[i].prio && it->alarms[i].prio < prio) {
                prio = it->alarms[i].prio;
            }
        }
        return (fresh ? 0 : 10) + prio;
    }
    if (strcmp(it->state, "offline") == 0) {
        return 20;
    }
    if (it->in_test) {
        return 30;
    }
    return 40;
}

static int cmp_items(const void *a, const void *b)
{
    const m_item_t *x = a, *y = b;
    int d = model_order(x) - model_order(y);
    return d ? d : strcmp(x->name, y->name);
}

// ---------------------------------------------------------------- lettura

static void parse_item(const cJSON *j, m_item_t *it)
{
    memset(it, 0, sizeof *it);
    copy_str(it->account, sizeof it->account, j, "account");
    copy_str(it->name, sizeof it->name, j, "name");
    copy_str(it->city, sizeof it->city, j, "city");
    copy_str(it->state, sizeof it->state, j, "state");
    copy_str(it->arm, sizeof it->arm, j, "arm_state");
    it->arm_changed = get_time(j, "arm_changed_at");
    it->last_seen = get_time(j, "last_seen");
    it->in_test = get_bool(j, "in_test");
    it->unacked = get_int(j, "unacked", 0);
    const cJSON *p;
    cJSON_ArrayForEach(p, cJSON_GetObjectItemCaseSensitive(j, "partitions")) {
        if (it->n_parts >= M_MAX_PARTS) {
            break;
        }
        m_part_t *pt = &it->parts[it->n_parts++];
        copy_str(pt->number, sizeof pt->number, p, "number");
        copy_str(pt->name, sizeof pt->name, p, "name");
        copy_str(pt->state, sizeof pt->state, p, "state");
    }
    const cJSON *a;
    cJSON_ArrayForEach(a, cJSON_GetObjectItemCaseSensitive(j, "alarms")) {
        if (it->n_alarms >= M_MAX_ALARMS) {
            break;
        }
        m_alarm_t *al = &it->alarms[it->n_alarms++];
        al->id = get_int(a, "id", 0);
        copy_str(al->cat, sizeof al->cat, a, "category");
        copy_str(al->desc, sizeof al->desc, a, "description");
        copy_str(al->taken_by, sizeof al->taken_by, a, "taken_by");
        where_of(al->where, sizeof al->where, a);
        al->at = get_time(a, "received_at");
        al->prio = get_int(a, "priority", 9);
    }
}

static void parse_services(const cJSON *s, m_snapshot_t *o)
{
    o->has_services = true;
    const cJSON *r;
    cJSON_ArrayForEach(r, cJSON_GetObjectItemCaseSensitive(s, "receivers")) {
        if (o->n_rx >= M_MAX_RX) {
            break;
        }
        m_rx_t *x = &o->rx[o->n_rx++];
        copy_str(x->name, sizeof x->name, r, "name");
        copy_str(x->state, sizeof x->state, r, "state");
        x->age = get_int(r, "age", -1);
    }
    const cJSON *b = cJSON_GetObjectItemCaseSensitive(s, "backup");
    if (cJSON_IsObject(b)) {
        o->has_backup = true;
        o->backup_at = get_time(b, "at");
        o->backup_ok = get_bool(b, "ok");
    }
    copy_str(o->version, sizeof o->version, s, "version");
    o->operators = get_int(s, "operators", 0);
    const cJSON *n = cJSON_GetObjectItemCaseSensitive(s, "node");
    if (cJSON_IsObject(n)) {
        copy_str(o->node_role, sizeof o->node_role, n, "role");
        copy_str(o->node_state, sizeof o->node_state, n, "state");
        o->node_writable = get_bool(n, "writable");
        const cJSON *rp;
        cJSON_ArrayForEach(rp, cJSON_GetObjectItemCaseSensitive(n, "replicas")) {
            if (o->n_replicas >= M_MAX_REPLICAS) {
                break;
            }
            copy_str(o->replicas[o->n_replicas], sizeof o->replicas[0], rp, "name");
            o->replica_seen[o->n_replicas] = get_time(rp, "last_seen");
            o->n_replicas++;
        }
    }
}

static void parse_guards(const cJSON *gs, m_snapshot_t *o)
{
    o->has_guards = true;
    const cJSON *g;
    cJSON_ArrayForEach(g, gs) {
        if (o->n_guards >= M_MAX_GUARDS) {
            break;
        }
        m_guard_t *x = &o->guards[o->n_guards++];
        memset(x, 0, sizeof *x);
        copy_str(x->name, sizeof x->name, g, "name");
        const cJSON *p = cJSON_GetObjectItemCaseSensitive(g, "position");
        if (cJSON_IsObject(p)) {
            const cJSON *la = cJSON_GetObjectItemCaseSensitive(p, "lat");
            const cJSON *lo = cJSON_GetObjectItemCaseSensitive(p, "lon");
            if (cJSON_IsNumber(la) && cJSON_IsNumber(lo)) {
                x->has_pos = true;
                x->lat = la->valuedouble;
                x->lon = lo->valuedouble;
                x->acc = get_int(p, "acc", 0);
                x->pos_at = get_time(p, "at");
            }
        }
        const cJSON *nr = cJSON_GetObjectItemCaseSensitive(g, "near");      // c'è dal server 1.3
        if (cJSON_IsObject(nr)) {
            x->has_near = true;
            copy_str(x->near_site, sizeof x->near_site, nr, "site");
            x->near_m = get_int(nr, "m", 0);
        }
        const cJSON *j = cJSON_GetObjectItemCaseSensitive(g, "job");
        if (cJSON_IsObject(j)) {
            x->has_job = true;
            copy_str(x->job_site, sizeof x->job_site, j, "site");
            x->job_sent = get_time(j, "sent_at");
            x->job_accepted = get_bool(j, "accepted");
            x->job_arrived = get_bool(j, "arrived");
        }
    }
}

bool model_parse(const cJSON *root, m_snapshot_t *o)
{
    if (!cJSON_IsObject(root)) {
        return false;
    }
    const cJSON *items = cJSON_GetObjectItemCaseSensitive(root, "items");
    int64_t gen = get_time(root, "generated");
    if (!cJSON_IsArray(items) || gen == 0) {
        return false;
    }
    memset(o, 0, sizeof *o);
    o->generated = gen;
    const cJSON *v = cJSON_GetObjectItemCaseSensitive(root, "viewer");
    if (cJSON_IsObject(v)) {
        copy_str(o->viewer, sizeof o->viewer, v, "name");
    }
    const cJSON *it;
    cJSON_ArrayForEach(it, items) {
        if (o->n_items >= M_MAX_ITEMS) {
            break;
        }
        parse_item(it, &o->items[o->n_items++]);
    }
    qsort(o->items, (size_t)o->n_items, sizeof o->items[0], cmp_items);
    const cJSON *e;
    cJSON_ArrayForEach(e, cJSON_GetObjectItemCaseSensitive(root, "recent")) {
        if (o->n_recent >= M_MAX_RECENT) {
            break;
        }
        m_event_t *x = &o->recent[o->n_recent++];
        x->at = get_time(e, "received_at");
        copy_str(x->site, sizeof x->site, e, "site");
        copy_str(x->cat, sizeof x->cat, e, "category");
        copy_str(x->desc, sizeof x->desc, e, "description");
        where_of(x->where, sizeof x->where, e);
        x->in_test = get_bool(e, "in_test");
    }
    // servizi e guardie arrivano solo se attivati per questo monitor: se mancano, la pagina si svuota
    const cJSON *s = cJSON_GetObjectItemCaseSensitive(root, "services");
    if (cJSON_IsObject(s)) {
        parse_services(s, o);
    }
    const cJSON *g = cJSON_GetObjectItemCaseSensitive(root, "guards");
    if (cJSON_IsArray(g)) {
        parse_guards(g, o);
    }
    return true;
}
