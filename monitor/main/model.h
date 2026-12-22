// Dati del sinottico letti da /api/synoptic. Solo C semplice (niente ESP-IDF): si compila anche sul PC
// per creare le anteprime delle schermate.
#pragma once

#include <stdbool.h>
#include <stdint.h>
#include <time.h>

#include "cJSON.h"

#define M_MAX_ITEMS 96
#define M_MAX_PARTS 8
#define M_MAX_ALARMS 3
#define M_MAX_RECENT 12
#define M_MAX_RX 8
#define M_MAX_REPLICAS 4
#define M_MAX_GUARDS 24

typedef struct {
    int id;
    char cat[16];
    char desc[64];
    char where[64];
    char taken_by[40];
    int64_t at;
    int prio;
} m_alarm_t;

typedef struct {
    char number[8];
    char name[32];
    char state[12];
} m_part_t;

typedef struct {
    char account[16];
    char name[56];
    char city[32];
    char state[10];        // online, offline, never
    char arm[10];          // armed, partial, disarmed o vuoto
    int64_t arm_changed;
    int64_t last_seen;
    bool in_test;
    int unacked;
    int n_parts;
    m_part_t parts[M_MAX_PARTS];
    int n_alarms;
    m_alarm_t alarms[M_MAX_ALARMS];
} m_item_t;

typedef struct {
    int64_t at;
    char site[56];
    char cat[16];
    char desc[64];
    char where[64];
    bool in_test;
} m_event_t;

typedef struct {
    char name[40];
    char state[10];        // online, offline, never, disabled
    int age;               // secondi dall'ultimo contatto, -1 se mai
} m_rx_t;

typedef struct {
    char name[48];
    bool has_pos;
    double lat, lon;
    int acc;
    int64_t pos_at;
    bool has_near;
    char near_site[56];
    int near_m;
    bool has_job;
    char job_site[56];
    int64_t job_sent;
    bool job_accepted, job_arrived;
} m_guard_t;

typedef struct {
    int64_t generated;     // ora del server: le età si calcolano da qui, non dall'orologio del monitor
    char viewer[48];
    int n_items;
    m_item_t items[M_MAX_ITEMS];
    int n_recent;
    m_event_t recent[M_MAX_RECENT];

    bool has_services;
    int n_rx;
    m_rx_t rx[M_MAX_RX];
    bool has_backup;
    int64_t backup_at;
    bool backup_ok;
    char version[16];
    char node_role[12];
    char node_state[12];
    bool node_writable;
    int n_replicas;
    char replicas[M_MAX_REPLICAS][40];
    int64_t replica_seen[M_MAX_REPLICAS];
    int operators;

    bool has_guards;
    int n_guards;
    m_guard_t guards[M_MAX_GUARDS];
} m_snapshot_t;

// legge la risposta JSON; false se non è un sinottico valido (lo schermo allora tiene i dati di prima)
bool model_parse(const cJSON *root, m_snapshot_t *out);

// "2026-12-22T14:09:57+00:00" -> secondi dal 1970 (UTC); 0 se non valida
int64_t model_parse_iso(const char *s);

// ordine dei riquadri come nel sinottico web: prima gli allarmi da gestire, poi non in linea, in test, il resto
int model_order(const m_item_t *it);

// testi in italiano
const char *model_cat_label(const char *cat);
const char *model_arm_label(const char *arm);
