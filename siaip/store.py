"""Archivio su SQLite: eventi e loro gestione, clienti, zone, rubrica, utenti, audit, impostazioni."""
from __future__ import annotations

import hashlib
import json
import math
import re
import secrets
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import auth
from .rounds import clean_days, parse_hhmm

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    received_at TEXT NOT NULL,
    panel_time  TEXT,
    account     TEXT NOT NULL,
    site        TEXT,
    protocol    TEXT NOT NULL,
    seq         TEXT,
    code        TEXT,
    description TEXT,
    category    TEXT,
    area        TEXT,
    zone        TEXT,
    zone_name   TEXT,
    user        TEXT,
    text        TEXT,
    remote      TEXT,
    raw         TEXT,
    acked_at    TEXT
);
CREATE INDEX IF NOT EXISTS ix_events_acked ON events(acked_at);
CREATE INDEX IF NOT EXISTS ix_events_account ON events(account);
CREATE INDEX IF NOT EXISTS ix_events_received ON events(received_at);
CREATE TABLE IF NOT EXISTS event_notes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id    INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    at          TEXT NOT NULL,
    user        TEXT NOT NULL,
    kind        TEXT NOT NULL DEFAULT 'note',
    text        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_notes_event ON event_notes(event_id);
CREATE TABLE IF NOT EXISTS accounts (
    account     TEXT PRIMARY KEY,
    last_seen   TEXT,
    last_remote TEXT
);
CREATE TABLE IF NOT EXISTS customers (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    account     TEXT NOT NULL UNIQUE,
    name        TEXT NOT NULL,
    address     TEXT DEFAULT '',
    city        TEXT DEFAULT '',
    phone       TEXT DEFAULT '',
    email       TEXT DEFAULT '',
    contacts    TEXT DEFAULT '',
    notes       TEXT DEFAULT '',
    aes_key     TEXT DEFAULT '',
    supervision_timeout INTEGER DEFAULT 0,
    created_at  TEXT,
    updated_at  TEXT
);
CREATE TABLE IF NOT EXISTS customer_contacts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    position    INTEGER NOT NULL DEFAULT 0,
    name        TEXT NOT NULL DEFAULT '',
    role        TEXT DEFAULT '',
    phone       TEXT DEFAULT '',
    phone2      TEXT DEFAULT '',
    notes       TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS zones (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    number      TEXT NOT NULL,
    name        TEXT NOT NULL DEFAULT '',
    type        TEXT DEFAULT '',
    area        TEXT DEFAULT '',
    notes       TEXT DEFAULT '',
    UNIQUE(customer_id, number)
);
CREATE TABLE IF NOT EXISTS partitions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    number      TEXT NOT NULL,
    name        TEXT NOT NULL DEFAULT '',
    notes       TEXT DEFAULT '',
    UNIQUE(customer_id, number)
);
CREATE TABLE IF NOT EXISTS arm_states (
    account     TEXT NOT NULL,
    area        TEXT NOT NULL,
    state       TEXT NOT NULL,
    detail      TEXT DEFAULT '',
    changed_at  TEXT,
    PRIMARY KEY (account, area)
);
CREATE TABLE IF NOT EXISTS panel_users (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    number      TEXT NOT NULL,
    name        TEXT NOT NULL DEFAULT '',
    UNIQUE(customer_id, number)
);
CREATE TABLE IF NOT EXISTS web_users (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    username    TEXT NOT NULL UNIQUE COLLATE NOCASE,
    full_name   TEXT DEFAULT '',
    pw_hash     TEXT NOT NULL,
    role        TEXT NOT NULL DEFAULT 'operator',
    enabled     INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT,
    last_login  TEXT
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash  TEXT PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES web_users(id) ON DELETE CASCADE,
    created_at  TEXT,
    expires_at  TEXT NOT NULL,
    remote      TEXT
);
CREATE TABLE IF NOT EXISTS audit (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    at          TEXT NOT NULL,
    user        TEXT,
    ip          TEXT,
    action      TEXT NOT NULL,
    detail      TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS settings (
    key         TEXT PRIMARY KEY,
    value       TEXT
);
CREATE TABLE IF NOT EXISTS dispatches (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id    INTEGER NOT NULL,
    account     TEXT,
    site        TEXT,
    patrol      TEXT NOT NULL,
    sent_at     TEXT NOT NULL,
    sent_by     TEXT,
    arrived_at  TEXT,
    ended_at    TEXT,
    ended_by    TEXT,
    report      TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_disp_event ON dispatches(event_id);
CREATE TABLE IF NOT EXISTS journal (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    at          TEXT NOT NULL,
    user        TEXT NOT NULL,
    text        TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS notices (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    text        TEXT NOT NULL,
    until       TEXT,
    created_by  TEXT,
    created_at  TEXT
);
CREATE TABLE IF NOT EXISTS event_media (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id    INTEGER NOT NULL,   -- senza cascata: orphan_media() trova i file da cancellare
    name        TEXT DEFAULT '',
    mime        TEXT NOT NULL,
    size        INTEGER NOT NULL DEFAULT 0,
    path        TEXT NOT NULL,
    created_at  TEXT
);
CREATE INDEX IF NOT EXISTS ix_media_event ON event_media(event_id);
CREATE TABLE IF NOT EXISTS smtp_logins (
    customer_id INTEGER PRIMARY KEY REFERENCES customers(id) ON DELETE CASCADE,
    pw_hash     TEXT NOT NULL,
    created_at  TEXT,
    created_by  TEXT,
    last_used   TEXT,
    last_remote TEXT
);
CREATE TABLE IF NOT EXISTS push_subs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    endpoint    TEXT NOT NULL UNIQUE,
    p256dh      TEXT NOT NULL,
    auth        TEXT NOT NULL,
    user        TEXT,
    ua          TEXT,
    created_at  TEXT
);
CREATE TABLE IF NOT EXISTS groups (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    key         TEXT UNIQUE,                     -- gruppi predefiniti: admin, supervisor, operator, ...
    name        TEXT NOT NULL UNIQUE COLLATE NOCASE,
    description TEXT DEFAULT '',
    perms       TEXT NOT NULL DEFAULT '[]',      -- elenco JSON dei permessi
    accounts    TEXT NOT NULL DEFAULT '[]',      -- impianti visibili (vuoto = tutti)
    require_2fa INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT
);
CREATE TABLE IF NOT EXISTS receivers (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE COLLATE NOCASE,
    kind        TEXT NOT NULL DEFAULT 'receiver',   -- receiver = ricevitore SIA IP, replica = nodo di riserva
    role        TEXT NOT NULL DEFAULT 'backup',     -- primary | backup
    token_hash  TEXT NOT NULL UNIQUE,
    enabled     INTEGER NOT NULL DEFAULT 1,
    local       INTEGER NOT NULL DEFAULT 0,         -- quello installato insieme alla centrale (token nel file)
    host        TEXT DEFAULT '0.0.0.0',
    tcp_ports   TEXT DEFAULT '[10001]',
    udp_ports   TEXT DEFAULT '[10001]',
    notes       TEXT DEFAULT '',
    created_at  TEXT,
    updated_at  TEXT,
    last_seen   TEXT,
    last_ip     TEXT,
    status      TEXT DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS ingested (
    uid         TEXT PRIMARY KEY,                   -- identificativo unico del messaggio nel ricevitore
    at          TEXT NOT NULL,
    event_ids   TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS ingest_keys (
    key         TEXT PRIMARY KEY,                   -- stesso messaggio arrivato da due ricevitori
    at          TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS handover (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,  -- riserva: messaggi da restituire al principale
    uid         TEXT NOT NULL UNIQUE,
    item        TEXT NOT NULL,
    event_ids   TEXT DEFAULT '',
    created_at  TEXT
);
CREATE TABLE IF NOT EXISTS monitors (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    token_hash  TEXT UNIQUE,
    pair_hash   TEXT UNIQUE,
    pair_expires TEXT,
    enabled     INTEGER NOT NULL DEFAULT 1,
    created_by  TEXT,
    created_at  TEXT,
    last_seen   TEXT,
    last_ip     TEXT,
    user_agent  TEXT DEFAULT ''
);
-- registro degli incidenti di sicurezza (NIS2 art. 23, ISO/IEC 27001 A.5.24-A.5.28)
CREATE TABLE IF NOT EXISTS security_incidents (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    title           TEXT NOT NULL,
    category        TEXT DEFAULT 'altro',
    severity        TEXT DEFAULT 'media',
    status          TEXT DEFAULT 'da_valutare',
    significant     INTEGER NOT NULL DEFAULT 0,
    detected_at     TEXT NOT NULL,
    description     TEXT DEFAULT '',
    impact          TEXT DEFAULT '',
    actions         TEXT DEFAULT '',
    root_cause      TEXT DEFAULT '',
    early_warning_at TEXT,
    notification_at TEXT,
    final_report_at TEXT,
    authority_ref   TEXT DEFAULT '',
    source          TEXT DEFAULT 'manuale',
    created_by      TEXT,
    created_at      TEXT,
    updated_at      TEXT,
    closed_at       TEXT
);
-- guardie: turni di servizio, posizioni (solo durante il servizio), giri ronda con punti di controllo (QR)
CREATE TABLE IF NOT EXISTS guard_shifts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    started_at  TEXT NOT NULL,
    ended_at    TEXT,
    device      TEXT DEFAULT ''
);
-- turni pianificati dalla sala e inviati alle guardie (orari in UTC)
CREATE TABLE IF NOT EXISTS guard_rota (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    start_at    TEXT NOT NULL,
    end_at      TEXT NOT NULL,
    place       TEXT DEFAULT '',
    notes       TEXT DEFAULT '',
    created_by  TEXT DEFAULT '',
    updated_at  TEXT,
    sent_at     TEXT,
    seen_at     TEXT
);
CREATE INDEX IF NOT EXISTS idx_rota_start ON guard_rota(start_at);
CREATE TABLE IF NOT EXISTS guard_positions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    shift_id    INTEGER,
    at          TEXT NOT NULL,
    lat         REAL NOT NULL,
    lon         REAL NOT NULL,
    acc         REAL,
    speed       REAL,
    battery     INTEGER
);
CREATE TABLE IF NOT EXISTS guard_chat (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    guard_id    INTEGER NOT NULL,                -- una conversazione per guardia, condivisa dalla sala
    from_guard  INTEGER NOT NULL DEFAULT 0,      -- 1 = scritto dalla guardia, 0 = dalla sala
    author_id   INTEGER,
    author      TEXT DEFAULT '',
    text        TEXT DEFAULT '',
    dispatch_id INTEGER,                         -- intervento a cui si riferisce (facoltativo)
    media_id    INTEGER,                         -- foto (in event_media, con l'evento dell'intervento)
    client_id   TEXT,                            -- scelto dal telefono: un invio ripetuto non raddoppia
    at          TEXT NOT NULL,                   -- quando è stato scritto (sul telefono, anche senza rete)
    created_at  TEXT NOT NULL,                   -- quando è arrivato alla centrale
    read_at     TEXT                             -- letto dall'altra parte
);
CREATE TABLE IF NOT EXISTS rounds (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL,
    account       TEXT DEFAULT '',
    notes         TEXT DEFAULT '',
    every_minutes INTEGER NOT NULL DEFAULT 0,
    max_minutes   INTEGER NOT NULL DEFAULT 0,
    from_time     TEXT DEFAULT '',
    to_time       TEXT DEFAULT '',
    days          TEXT DEFAULT '',
    enabled       INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT,
    updated_at    TEXT
);
CREATE TABLE IF NOT EXISTS round_points (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    round_id    INTEGER NOT NULL REFERENCES rounds(id) ON DELETE CASCADE,
    position    INTEGER NOT NULL DEFAULT 0,
    name        TEXT NOT NULL DEFAULT '',
    code        TEXT NOT NULL UNIQUE,
    lat         REAL,
    lon         REAL,
    radius      INTEGER NOT NULL DEFAULT 150,
    notes       TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS round_runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    round_id    INTEGER NOT NULL,
    round_name  TEXT DEFAULT '',
    user_id     INTEGER NOT NULL,
    guard_name  TEXT DEFAULT '',
    shift_id    INTEGER,
    started_at  TEXT NOT NULL,
    ended_at    TEXT,
    points      INTEGER NOT NULL DEFAULT 0,
    done        INTEGER NOT NULL DEFAULT 0,
    note        TEXT DEFAULT '',
    client_id   TEXT
);
CREATE TABLE IF NOT EXISTS round_scans (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      INTEGER NOT NULL REFERENCES round_runs(id) ON DELETE CASCADE,
    point_id    INTEGER NOT NULL,
    client_id   TEXT NOT NULL UNIQUE,
    scanned_at  TEXT NOT NULL,
    received_at TEXT NOT NULL,
    lat         REAL,
    lon         REAL,
    acc         REAL,
    distance    REAL,
    far         INTEGER NOT NULL DEFAULT 0
);
-- rapporti d'intervento mandati ai clienti (email, SMS, WhatsApp): uno per destinatario, con l'esito
CREATE TABLE IF NOT EXISTS customer_reports (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id    INTEGER NOT NULL,
    account     TEXT,
    at          TEXT NOT NULL,
    by          TEXT NOT NULL,
    channel     TEXT NOT NULL,
    recipient   TEXT NOT NULL,
    ok          INTEGER NOT NULL DEFAULT 0,
    error       TEXT DEFAULT '',
    auto        INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_creport_event ON customer_reports(event_id);
"""

# indici creati dopo le migrazioni (usano colonne aggiunte nel tempo)
INDEXES = """
DROP INDEX IF EXISTS ix_events_account;
CREATE INDEX IF NOT EXISTS ix_events_account_id ON events(account, id);
CREATE INDEX IF NOT EXISTS ix_events_pending ON events(priority, id) WHERE acked_at IS NULL;
CREATE INDEX IF NOT EXISTS ix_events_acc_code ON events(account, code, received_at);
CREATE INDEX IF NOT EXISTS ix_audit_at ON audit(at);
CREATE INDEX IF NOT EXISTS ix_ingested_at ON ingested(at);
CREATE INDEX IF NOT EXISTS ix_sessions_user ON sessions(user_id);
CREATE INDEX IF NOT EXISTS ix_incidents_status ON security_incidents(status, detected_at);
CREATE INDEX IF NOT EXISTS ix_gpos_user ON guard_positions(user_id, at);
CREATE INDEX IF NOT EXISTS ix_gshift_user ON guard_shifts(user_id, ended_at);
CREATE INDEX IF NOT EXISTS ix_disp_guard ON dispatches(guard_id, ended_at);
CREATE INDEX IF NOT EXISTS ix_runs_round ON round_runs(round_id, started_at);
CREATE INDEX IF NOT EXISTS ix_runs_user ON round_runs(user_id, ended_at);
CREATE UNIQUE INDEX IF NOT EXISTS ix_runs_client ON round_runs(user_id, client_id) WHERE client_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_chat_guard ON guard_chat(guard_id, id);
CREATE UNIQUE INDEX IF NOT EXISTS ix_chat_client ON guard_chat(guard_id, client_id) WHERE client_id IS NOT NULL;
"""

# colonne aggiunte dopo la prima versione: (tabella, colonna, definizione)
MIGRATIONS = [
    ("events", "acked_by", "TEXT"),
    ("events", "taken_at", "TEXT"),
    ("events", "taken_by", "TEXT"),
    ("events", "outcome", "TEXT"),
    ("events", "in_test", "INTEGER NOT NULL DEFAULT 0"),
    ("events", "priority", "INTEGER NOT NULL DEFAULT 9"),
    ("events", "area_name", "TEXT"),
    ("customers", "procedure", "TEXT DEFAULT ''"),
    ("customers", "keyword", "TEXT DEFAULT ''"),
    ("customers", "test_until", "TEXT"),
    ("customers", "arm_state", "TEXT DEFAULT ''"),
    ("customers", "arm_detail", "TEXT DEFAULT ''"),
    ("customers", "arm_changed_at", "TEXT"),
    ("events", "restored_at", "TEXT"),
    ("events", "escalated_at", "TEXT"),
    ("customers", "schedule", "TEXT DEFAULT ''"),
    ("customers", "schedule_grace", "INTEGER DEFAULT 30"),
    ("customers", "check_open", "INTEGER DEFAULT 0"),
    ("customers", "closed_days", "TEXT DEFAULT ''"),
    ("customers", "cameras", "TEXT DEFAULT ''"),
    ("events", "media", "INTEGER NOT NULL DEFAULT 0"),
    ("events", "rx", "TEXT"),                         # ricevitore da cui è arrivato
    ("web_users", "group_id", "INTEGER"),
    ("web_users", "totp_secret", "TEXT"),
    ("web_users", "totp_enabled", "INTEGER NOT NULL DEFAULT 0"),
    ("web_users", "totp_last", "INTEGER NOT NULL DEFAULT 0"),
    ("web_users", "recovery", "TEXT DEFAULT '[]'"),
    ("sessions", "user_agent", "TEXT DEFAULT ''"),
    ("sessions", "last_seen", "TEXT"),                # scadenza per inattività
    ("web_users", "pw_changed_at", "TEXT"),
    # recapiti per il codice di riserva quando l'app di autenticazione non è a portata di mano
    ("web_users", "mfa_email", "TEXT DEFAULT ''"),
    ("web_users", "mfa_phone", "TEXT DEFAULT ''"),
    ("audit", "prev_hash", "TEXT"),                   # registro a catena: modifiche e cancellazioni si vedono
    ("audit", "hash", "TEXT"),
    ("dispatches", "guard_id", "INTEGER"),          # guardia (utente) a cui è assegnato l'intervento
    ("dispatches", "accepted_at", "TEXT"),
    ("dispatches", "arrive_lat", "REAL"),
    ("dispatches", "arrive_lon", "REAL"),
    ("dispatches", "auto", "INTEGER NOT NULL DEFAULT 0"),  # mandato dall'invio automatico alla guardia più vicina
    ("dispatches", "support_at", "TEXT"),            # la guardia ha chiesto una macchina di supporto
    ("dispatches", "support_note", "TEXT DEFAULT ''"),
    ("dispatches", "signature_id", "INTEGER"),       # firma della guardia alla chiusura (immagine dell'evento)
    # codice della chiave dell'impianto custodita dalla vigilanza (es. numero del portachiavi)
    ("customers", "key_code", "TEXT DEFAULT ''"),
    ("customers", "lat", "REAL"),                     # posizione dell'impianto, per le guardie e la mappa
    ("customers", "lon", "REAL"),
    ("monitors", "show_services", "INTEGER NOT NULL DEFAULT 0"),   # il monitor vede anche lo stato dei servizi
    ("monitors", "show_guards", "INTEGER NOT NULL DEFAULT 0"),     # ... e le guardie in servizio (mai di serie)
    # rapporto d'intervento al cliente: a chi mandarlo e se mandarlo da solo (mai di serie)
    ("customers", "report_emails", "TEXT DEFAULT ''"),
    ("customers", "report_phones", "TEXT DEFAULT ''"),      # SMS
    ("customers", "report_whatsapp", "TEXT DEFAULT ''"),
    ("customers", "report_auto", "INTEGER NOT NULL DEFAULT 0"),
    # da dove viene la posizione: 'auto' (calcolata dall'indirizzo), 'manual', 'guard' (GPS all'arrivo);
    # vuota per le posizioni scritte prima, che contano come scritte a mano. pos_key: indirizzo già cercato
    ("customers", "pos_source", "TEXT DEFAULT ''"),
    ("customers", "pos_label", "TEXT DEFAULT ''"),
    ("customers", "pos_key", "TEXT DEFAULT ''"),
]
USER_PUBLIC = "u.id,u.username,u.full_name,u.role,u.enabled,u.created_at,u.last_login,u.group_id,u.totp_enabled"

CUSTOMER_FIELDS = ("account", "name", "address", "city", "phone", "email", "contacts",
                   "notes", "aes_key", "supervision_timeout", "procedure", "keyword",
                   "schedule", "schedule_grace", "check_open", "closed_days", "cameras", "lat", "lon",
                   "report_emails", "report_phones", "report_whatsapp", "report_auto",
                   "pos_source", "pos_label", "pos_key", "key_code")
ATTENTION = ("alarm", "fire", "panic", "tamper", "schedule", "fault")
ATTENTION_SQL = "('alarm','fire','panic','tamper','schedule','fault')"
PRIORITY = {"fire": 1, "panic": 1, "alarm": 2, "tamper": 3, "schedule": 3, "fault": 4}
PENDING_SQL = f"acked_at IS NULL AND in_test = 0 AND category IN {ATTENTION_SQL}"
OUTCOMES = {
    "false": "Falso allarme",
    "real": "Allarme reale – intervento",
    "user_error": "Errore dell'utente",
    "technical": "Guasto tecnico",
    "test": "Prova / test",
    "verified_ok": "Verificato, nessun problema",
    "bulk": "Chiuso in blocco",
    "other": "Altro",
}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def coord(v, limit: float) -> float | None:
    """Latitudine/longitudine da un campo (numero o testo, anche con la virgola): None se vuota o fuori scala."""
    if v in (None, ""):
        return None
    try:
        x = float(str(v).replace(",", ".").strip())
    except (TypeError, ValueError):
        return None
    return round(x, 6) if -limit <= x <= limit and x == x else None


def distance_m(lat1, lon1, lat2, lon2) -> float | None:
    """Distanza in metri tra due punti (formula dell'emisenoverso); None se manca una coordinata."""
    if None in (lat1, lon1, lat2, lon2):
        return None
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return round(2 * r * math.asin(min(1.0, math.sqrt(a))), 1)


def parse_ts(v) -> datetime | None:
    """Ora mandata da un telefono (ISO 8601, con o senza fuso: senza si intende UTC)."""
    try:
        t = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)


def new_point_code() -> str:
    """Codice di un punto di controllo (finisce nel QR stampato): casuale, non indovinabile."""
    return "VP-" + secrets.token_urlsafe(9)


def norm_num(n) -> str:
    """Numero zona/utente normalizzato: '007' -> '7'."""
    s = str(n or "").strip()
    return (s.lstrip("0") or "0") if s.isdigit() else s


class Store:
    def __init__(self, path: str):
        self.path = path
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        # FULL: un evento confermato al ricevitore (che lo toglie dalla sua coda) resta anche dopo un'interruzione
        # di corrente; con NORMAL l'ultima transazione potrebbe andare persa
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("PRAGMA temp_store=MEMORY")
        self.db.execute("PRAGMA foreign_keys=ON")
        self._prepare()

    def _prepare(self):
        self.db.executescript(SCHEMA)
        self._migrate()
        self.db.executescript(INDEXES)
        self.db.commit()

    def _migrate(self):
        # gruppi predefiniti e utenti dei vecchi ruoli
        for key, name, desc, perms in auth.BUILTIN_GROUPS:
            if not self.db.execute("SELECT 1 FROM groups WHERE key=?", (key,)).fetchone():
                taken = self.db.execute("SELECT 1 FROM groups WHERE name=?", (name,)).fetchone()
                self.db.execute("INSERT INTO groups(key,name,description,perms,created_at) VALUES(?,?,?,?,?)",
                                (key, name + (" (predefinito)" if taken else ""), desc, json.dumps(perms), now_iso()))
        for table, col, decl in MIGRATIONS:
            cols = {r[1] for r in self.db.execute(f"PRAGMA table_info({table})")}
            if col not in cols:
                self.db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
                if (table, col) == ("events", "priority"):
                    for cat, p in PRIORITY.items():
                        self.db.execute("UPDATE events SET priority=? WHERE category=?", (p, cat))
        # permessi nuovi dati ai gruppi predefiniti delle installazioni esistenti (una volta sola)
        row = self.db.execute("SELECT value FROM settings WHERE key='perms_added'").fetchone()
        try:
            added = set(json.loads(row[0])) if row else set()
        except (TypeError, ValueError):
            added = set()
        for perm, gkeys in auth.NEW_PERMS:
            if perm in added:
                continue
            for gid, perms in self.db.execute(
                    f"SELECT id, perms FROM groups WHERE key IN ({','.join('?' * len(gkeys))})", gkeys).fetchall():
                try:
                    p = json.loads(perms or "[]")
                except (TypeError, ValueError):
                    p = []
                if perm not in p:
                    self.db.execute("UPDATE groups SET perms=? WHERE id=?", (json.dumps(p + [perm]), gid))
            added.add(perm)
        self.db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('perms_added',?)",
                        (json.dumps(sorted(added)),))
        # utenti senza gruppo (versione con i ruoli): amministratore -> Amministratori, operatore -> Operatori,
        # monitor (sola visione) -> Consultazione: nessuno deve ricevere più permessi di prima
        self.db.execute("UPDATE web_users SET group_id=(SELECT id FROM groups WHERE key="
                        "CASE web_users.role WHEN 'admin' THEN 'admin' WHEN 'operator' THEN 'operator' "
                        "ELSE 'viewer' END) "
                        "WHERE group_id IS NULL OR group_id NOT IN (SELECT id FROM groups)")
        # rubrica: le vecchie righe di testo "contacts" diventano contatti
        for c in self.db.execute("SELECT id, contacts FROM customers WHERE contacts != ''").fetchall():
            if self.db.execute("SELECT 1 FROM customer_contacts WHERE customer_id=?", (c[0],)).fetchone():
                continue
            for i, line in enumerate(l.strip() for l in c[1].splitlines() if l.strip()):
                m = re.search(r"(\+?[\d][\d .\-/]{5,}\d)", line)
                phone = m.group(1) if m else ""
                name = line.replace(phone, "").strip(" -–:,") if phone else line
                self.db.execute("INSERT INTO customer_contacts(customer_id,position,name,phone) VALUES(?,?,?,?)",
                                (c[0], i, name or line, phone))
            self.db.execute("UPDATE customers SET contacts='' WHERE id=?", (c[0],))

    def close(self):
        with self.lock:
            try:
                self.db.commit()
                self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            finally:
                self.db.close()

    def _rows(self, q, a=()):
        return [dict(r) for r in self.db.execute(q, a)]

    # ------------------------------------------------------------------ eventi
    def add_event(self, **f) -> dict:
        f.setdefault("received_at", now_iso())
        f.setdefault("priority", PRIORITY.get(f.get("category"), 9))
        cols = ",".join(f)
        with self.lock, self.db:
            cur = self.db.execute(
                f"INSERT INTO events ({cols}) VALUES ({','.join('?' * len(f))})", tuple(f.values()))
            return self.get_event(cur.lastrowid)

    def get_event(self, eid: int) -> dict | None:
        r = self.db.execute("SELECT * FROM events WHERE id=?", (eid,)).fetchone()
        return dict(r) if r else None

    @staticmethod
    def _scope(accounts, col: str = "account") -> tuple[str, list]:
        """Filtro sugli impianti visibili a un gruppo (None = tutti)."""
        if accounts is None:
            return "", []
        accounts = list(accounts)
        if not accounts:
            return " AND 0", []
        return f" AND {col} IN ({','.join('?' * len(accounts))})", accounts

    def list_events(self, limit: int = 200, before_id: int | None = None,
                    unacked_only: bool = False, account: str | None = None, accounts=None) -> list[dict]:
        q, a = "SELECT * FROM events WHERE 1=1", []
        if before_id:
            q += " AND id < ?"; a.append(before_id)
        if unacked_only:
            q += f" AND {PENDING_SQL}"
        if account:
            q += " AND account = ?"; a.append(account)
        s, sa = self._scope(accounts)
        q += s; a += sa
        q += " ORDER BY priority, id DESC" if unacked_only else " ORDER BY id DESC"
        q += " LIMIT ?"; a.append(limit)
        return self._rows(q, a)

    def search_events(self, date_from: str | None, date_to: str | None, account: str | None,
                      category: str | None, outcome: str | None, text: str | None,
                      limit: int = 5000, accounts=None) -> list[dict]:
        q, a = "SELECT * FROM events WHERE 1=1", []
        s, sa = self._scope(accounts)
        q += s; a += sa
        if date_from:
            q += " AND received_at >= ?"; a.append(date_from)
        if date_to:
            q += " AND received_at < ?"; a.append(date_to)
        if account:
            q += " AND account = ?"; a.append(account)
        if category == "attention":
            q += f" AND category IN {ATTENTION_SQL}"
        elif category:
            q += " AND category = ?"; a.append(category)
        if outcome:
            q += " AND outcome = ?"; a.append(outcome)
        if text:
            q += " AND (description LIKE ? OR site LIKE ? OR zone_name LIKE ? OR code LIKE ?)"
            a += [f"%{text}%"] * 4
        q += " ORDER BY id DESC LIMIT ?"; a.append(limit)
        return self._rows(q, a)

    def take(self, eid: int, by: str) -> dict | None:
        """Presa in carico: l'allarme resta aperto ma ha un operatore responsabile."""
        with self.lock, self.db:
            cur = self.db.execute("UPDATE events SET taken_at=?, taken_by=? WHERE id=? AND acked_at IS NULL",
                                  (now_iso(), by, eid))
            if cur.rowcount:
                self._note(eid, by, "take", "Preso in carico")
        return self.get_event(eid)

    def close_event(self, eid: int | None, by: str, outcome: str, note: str = "", accounts=None,
                    at: str | None = None) -> list[int]:
        """Chiude un evento (o tutti gli aperti se eid è None, solo degli impianti visibili) con un esito."""
        ts = at or now_iso()
        label = OUTCOMES.get(outcome, outcome)
        with self.lock, self.db:
            if eid is None:
                s, sa = self._scope(accounts)
                ids = [r[0] for r in self.db.execute(f"SELECT id FROM events WHERE acked_at IS NULL{s}", sa)]
            else:
                ids = [r[0] for r in self.db.execute("SELECT id FROM events WHERE id=? AND acked_at IS NULL", (eid,))]
            for i in ids:
                self.db.execute(
                    "UPDATE events SET acked_at=?, acked_by=?, outcome=?, taken_at=COALESCE(taken_at,?), "
                    "taken_by=COALESCE(taken_by,?) WHERE id=?", (ts, by, outcome, ts, by, i))
                self._note(i, by, "close", f"Chiuso: {label}" + (f" — {note}" if note else ""))
        return ids

    # compatibilità con la versione precedente
    def ack(self, eid: int | None, by: str) -> list[int]:
        return self.close_event(eid, by, "bulk" if eid is None else "verified_ok")

    def _note(self, eid: int, user: str, kind: str, text: str):
        self.db.execute("INSERT INTO event_notes(event_id,at,user,kind,text) VALUES(?,?,?,?,?)",
                        (eid, now_iso(), user, kind, text))

    def add_note(self, eid: int, user: str, text: str) -> dict:
        with self.lock, self.db:
            cur = self.db.execute("INSERT INTO event_notes(event_id,at,user,kind,text) VALUES(?,?,?,?,?)",
                                  (eid, now_iso(), user, "note", text))
        return dict(self.db.execute("SELECT * FROM event_notes WHERE id=?", (cur.lastrowid,)).fetchone())

    def notes(self, eid: int) -> list[dict]:
        return self._rows("SELECT * FROM event_notes WHERE event_id=? ORDER BY id", (eid,))

    def purge(self, keep_days: int, audit_days: int = 730) -> int:
        """Conservazione: eventi dopo `keep_days`, registro attività dopo `audit_days` (minimo un anno)."""
        audit_days = max(365, int(audit_days or 730))
        with self.lock, self.db:
            cur = self.db.execute(
                "DELETE FROM events WHERE received_at < strftime('%Y-%m-%dT%H:%M:%S', 'now', ?) "
                f"AND (acked_at IS NOT NULL OR category NOT IN {ATTENTION_SQL} OR in_test=1)",
                (f"-{int(keep_days)} days",))
            n = cur.rowcount
            old = self.db.execute("SELECT COUNT(*), MAX(id) FROM audit WHERE at < strftime('%Y-%m-%dT%H:%M:%S', "
                                  "'now', ?)", (f"-{audit_days} days",)).fetchone()
            if old[0]:
                self.db.execute("DELETE FROM audit WHERE id <= ?", (old[1],))
                # la catena riparte dalla prima riga rimasta: lo si scrive nel registro stesso
                self.audit("sistema", "-", "registro_ridotto",
                           f"{old[0]} righe più vecchie di {audit_days} giorni eliminate (fino alla n. {old[1]})")
            # registro dei messaggi già ricevuti (anti-doppioni): bastano pochi giorni
            self.db.execute("DELETE FROM ingested WHERE at < strftime('%Y-%m-%dT%H:%M:%S', 'now', '-7 days')")
            self.db.execute("DELETE FROM ingest_keys WHERE at < strftime('%Y-%m-%dT%H:%M:%S', 'now', '-2 days')")
            self.db.execute("DELETE FROM sessions WHERE expires_at < ?", (now_iso(),))
            self.db.execute("DELETE FROM monitors WHERE token_hash IS NULL AND pair_expires < ?", (now_iso(),))
        with self.lock:
            self.db.execute("PRAGMA optimize")
        return n

    # ------------------------------------------------------------------ immagini degli eventi (email)
    def add_media(self, event_id: int, items: list[dict]) -> int:
        with self.lock, self.db:
            for m in items:
                self.db.execute("INSERT INTO event_media(event_id,name,mime,size,path,created_at) VALUES(?,?,?,?,?,?)",
                                (event_id, m["name"], m["mime"], m["size"], m["path"], now_iso()))
            n = self.db.execute("SELECT COUNT(*) FROM event_media WHERE event_id=?", (event_id,)).fetchone()[0]
            self.db.execute("UPDATE events SET media=? WHERE id=?", (n, event_id))
        return n

    def add_media_item(self, event_id: int, m: dict) -> int:
        """Una sola immagine (es. la foto della guardia): restituisce il suo numero."""
        with self.lock, self.db:
            cur = self.db.execute("INSERT INTO event_media(event_id,name,mime,size,path,created_at) VALUES(?,?,?,?,?,?)",
                                  (event_id, m["name"], m["mime"], m["size"], m["path"], now_iso()))
            n = self.db.execute("SELECT COUNT(*) FROM event_media WHERE event_id=?", (event_id,)).fetchone()[0]
            self.db.execute("UPDATE events SET media=? WHERE id=?", (n, event_id))
        return cur.lastrowid

    def list_media(self, event_id: int) -> list[dict]:
        return self._rows("SELECT id,event_id,name,mime,size,created_at FROM event_media WHERE event_id=? ORDER BY id",
                          (event_id,))

    def get_media(self, mid: int) -> dict | None:
        r = self.db.execute("SELECT * FROM event_media WHERE id=?", (mid,)).fetchone()
        return dict(r) if r else None

    def orphan_media(self) -> list[str]:
        """Immagini di eventi ormai cancellati: si tolgono le righe e si restituiscono i file da eliminare."""
        with self.lock, self.db:
            rows = self._rows("SELECT id, path FROM event_media WHERE event_id NOT IN (SELECT id FROM events)")
            self.db.executemany("DELETE FROM event_media WHERE id=?", [(r["id"],) for r in rows])
        return [r["path"] for r in rows]

    # ------------------------------------------------------------------ accesso SMTP per impianto
    def smtp_login(self, customer_id: int) -> dict | None:
        r = self.db.execute("SELECT customer_id,created_at,created_by,last_used,last_remote FROM smtp_logins "
                            "WHERE customer_id=?", (customer_id,)).fetchone()
        return dict(r) if r else None

    def smtp_hash(self, account: str) -> tuple[int, str] | None:
        r = self.db.execute("SELECT c.id, s.pw_hash FROM smtp_logins s JOIN customers c ON c.id = s.customer_id "
                            "WHERE c.account=?", (account,)).fetchone()
        return (r[0], r[1]) if r else None

    def set_smtp_login(self, customer_id: int, pw_hash: str | None, by: str = ""):
        with self.lock, self.db:
            if pw_hash is None:
                self.db.execute("DELETE FROM smtp_logins WHERE customer_id=?", (customer_id,))
            else:
                self.db.execute("INSERT INTO smtp_logins(customer_id,pw_hash,created_at,created_by) VALUES(?,?,?,?) "
                                "ON CONFLICT(customer_id) DO UPDATE SET pw_hash=excluded.pw_hash, "
                                "created_at=excluded.created_at, created_by=excluded.created_by, last_used=NULL",
                                (customer_id, pw_hash, now_iso(), by))

    def smtp_used(self, customer_id: int, remote: str):
        with self.lock, self.db:
            self.db.execute("UPDATE smtp_logins SET last_used=?, last_remote=? WHERE customer_id=?",
                            (now_iso(), remote, customer_id))

    # ------------------------------------------------------------------ contatti centrali
    def touch_account(self, account: str, remote: str, at: str | None = None) -> None:
        """Ultimo contatto della centrale; un messaggio consegnato in ritardo non fa tornare indietro l'orario."""
        with self.lock, self.db:
            self.db.execute(
                "INSERT INTO accounts(account,last_seen,last_remote) VALUES(?,?,?) "
                "ON CONFLICT(account) DO UPDATE SET last_seen=excluded.last_seen, last_remote=excluded.last_remote "
                "WHERE accounts.last_seen IS NULL OR excluded.last_seen > accounts.last_seen",
                (account, at or now_iso(), remote))

    def accounts_seen(self) -> dict[str, dict]:
        return {r["account"]: r for r in self._rows("SELECT * FROM accounts")}

    def unacked_by_account(self) -> dict[str, int]:
        return {r["account"]: r["n"] for r in self._rows(
            f"SELECT account, COUNT(*) n FROM events WHERE {PENDING_SQL} GROUP BY account")}

    # ------------------------------------------------------------------ clienti
    def list_customers(self) -> list[dict]:
        return self._rows("SELECT * FROM customers ORDER BY name COLLATE NOCASE")

    def get_customer(self, cid: int) -> dict | None:
        r = self.db.execute("SELECT * FROM customers WHERE id=?", (cid,)).fetchone()
        if not r:
            return None
        c = dict(r)
        c["zones"] = self._rows("SELECT number,name,type,area,notes FROM zones WHERE customer_id=? "
                                "ORDER BY CAST(number AS INTEGER), number", (cid,))
        c["users"] = self._rows("SELECT number,name FROM panel_users WHERE customer_id=? "
                                "ORDER BY CAST(number AS INTEGER), number", (cid,))
        c["partitions"] = self._rows("SELECT number,name,notes FROM partitions WHERE customer_id=? "
                                     "ORDER BY CAST(number AS INTEGER), number", (cid,))
        c["contact_list"] = self._rows("SELECT name,role,phone,phone2,notes FROM customer_contacts "
                                       "WHERE customer_id=? ORDER BY position, id", (cid,))
        c["notices"] = self.list_notices(cid)
        return c

    def customer_by_account(self, account: str) -> dict | None:
        r = self.db.execute("SELECT id FROM customers WHERE account=?", (account,)).fetchone()
        return self.get_customer(r[0]) if r else None

    def all_customers_full(self) -> list[dict]:
        """Tutti i clienti con zone, partizioni e utenti: 4 query in tutto invece di 5 per cliente."""
        out = {c["id"]: dict(c, zones=[], users=[], partitions=[]) for c in self.list_customers()}
        for table, key, cols in (("zones", "zones", "number,name,type,area,notes"),
                                 ("panel_users", "users", "number,name"),
                                 ("partitions", "partitions", "number,name,notes")):
            for r in self._rows(f"SELECT customer_id,{cols} FROM {table} ORDER BY CAST(number AS INTEGER), number"):
                c = out.get(r.pop("customer_id"))
                if c is not None:
                    c[key].append(r)
        return list(out.values())

    def save_customer(self, data: dict, cid: int | None = None) -> int:
        """Crea (cid=None) o aggiorna un cliente, sostituendo zone, utenti e rubrica se presenti."""
        f = {k: data.get(k, "") for k in CUSTOMER_FIELDS if cid is None or k in data}
        if "account" in f:
            f["account"] = str(f["account"]).strip().upper()
        if "name" in f:
            f["name"] = str(f["name"]).strip()
        if "supervision_timeout" in f:
            f["supervision_timeout"] = int(f["supervision_timeout"] or 0)
        if "schedule_grace" in f:
            f["schedule_grace"] = int(f["schedule_grace"] if f["schedule_grace"] not in ("", None) else 30)
        if "check_open" in f:
            f["check_open"] = 1 if f["check_open"] else 0
        if "report_auto" in f:
            f["report_auto"] = 1 if f["report_auto"] else 0
        for k in ("address", "city", "phone", "email", "contacts", "notes", "aes_key", "procedure", "keyword",
                  "schedule", "closed_days", "cameras", "report_emails", "report_phones", "report_whatsapp",
                  "pos_source", "pos_label", "pos_key", "key_code"):
            if k in f:
                f[k] = str(f[k] or "").strip()
        for k, lim in (("lat", 90), ("lon", 180)):
            if k in f:
                f[k] = coord(f[k], lim)
        f["updated_at"] = now_iso()
        with self.lock, self.db:
            if cid is None:
                f["created_at"] = f["updated_at"]
                cur = self.db.execute(
                    f"INSERT INTO customers ({','.join(f)}) VALUES ({','.join('?' * len(f))})", tuple(f.values()))
                cid = cur.lastrowid
            else:
                self.db.execute(f"UPDATE customers SET {','.join(k + '=?' for k in f)} WHERE id=?",
                                (*f.values(), cid))
            if "zones" in data:
                self.db.execute("DELETE FROM zones WHERE customer_id=?", (cid,))
                for z in data["zones"]:
                    num = norm_num(z.get("number"))
                    if num:
                        self.db.execute(
                            "INSERT OR REPLACE INTO zones(customer_id,number,name,type,area,notes) VALUES(?,?,?,?,?,?)",
                            (cid, num, str(z.get("name", "")).strip(), str(z.get("type", "")).strip(),
                             norm_num(z.get("area", "")), str(z.get("notes", "")).strip()))
            if "partitions" in data:
                self.db.execute("DELETE FROM partitions WHERE customer_id=?", (cid,))
                for p in data["partitions"]:
                    num = norm_num(p.get("number"))
                    if num:
                        self.db.execute(
                            "INSERT OR REPLACE INTO partitions(customer_id,number,name,notes) VALUES(?,?,?,?)",
                            (cid, num, str(p.get("name", "")).strip(), str(p.get("notes", "")).strip()))
            if "users" in data:
                self.db.execute("DELETE FROM panel_users WHERE customer_id=?", (cid,))
                for u in data["users"]:
                    num = norm_num(u.get("number"))
                    if num:
                        self.db.execute("INSERT OR REPLACE INTO panel_users(customer_id,number,name) VALUES(?,?,?)",
                                        (cid, num, str(u.get("name", "")).strip()))
            if "contact_list" in data:
                self.db.execute("DELETE FROM customer_contacts WHERE customer_id=?", (cid,))
                for i, ct in enumerate(data["contact_list"]):
                    vals = [str(ct.get(k, "") or "").strip() for k in ("name", "role", "phone", "phone2", "notes")]
                    if vals[0] or vals[2]:
                        self.db.execute("INSERT INTO customer_contacts(customer_id,position,name,role,phone,phone2,notes) "
                                        "VALUES(?,?,?,?,?,?,?)", (cid, i, *vals))
        return cid

    def delete_customer(self, cid: int) -> None:
        with self.lock, self.db:
            self.db.execute("DELETE FROM customers WHERE id=?", (cid,))

    def set_test_until(self, cid: int, until: str | None) -> None:
        with self.lock, self.db:
            self.db.execute("UPDATE customers SET test_until=? WHERE id=?", (until, cid))

    def set_arm_state(self, account: str, area: str, state: str, detail: str) -> tuple[str, str]:
        """Registra lo stato di una partizione ('' o '0' = tutto l'impianto) e ricalcola lo stato generale.
        Restituisce (stato generale, descrizione)."""
        area = norm_num(area) if area else "0"
        ts = now_iso()
        with self.lock, self.db:
            if area == "0":
                self.db.execute("DELETE FROM arm_states WHERE account=?", (account,))
            else:
                self.db.execute("DELETE FROM arm_states WHERE account=? AND area='0'", (account,))
            self.db.execute("INSERT OR REPLACE INTO arm_states(account,area,state,detail,changed_at) VALUES(?,?,?,?,?)",
                            (account, area, state, detail, ts))
            states = [r[0] for r in self.db.execute("SELECT state FROM arm_states WHERE account=?", (account,))]
            if all(s == "armed" for s in states):
                overall = "armed"
            elif all(s == "disarmed" for s in states):
                overall = "disarmed"
            else:
                overall = "partial"
            self.db.execute("UPDATE customers SET arm_state=?, arm_detail=?, arm_changed_at=? WHERE account=?",
                            (overall, detail, ts, account))
        return overall, detail

    def all_arm_states(self) -> dict[str, list[dict]]:
        out: dict[str, list[dict]] = {}
        for r in self._rows("SELECT * FROM arm_states ORDER BY account, CAST(area AS INTEGER)"):
            out.setdefault(r.pop("account"), []).append(r)
        return out

    def arm_states(self, account: str) -> list[dict]:
        return self._rows("SELECT area, state, detail, changed_at FROM arm_states WHERE account=? "
                          "ORDER BY CAST(area AS INTEGER)", (account,))

    # ------------------------------------------------------------------ ripristini, ritardi, statistiche
    def mark_restored(self, account: str, zone: str) -> list[int]:
        """Segna come ripristinati gli allarmi recenti della stessa zona (non ancora ripristinati)."""
        with self.lock, self.db:
            ids = [r[0] for r in self.db.execute(
                f"SELECT id FROM events WHERE account=? AND zone=? AND restored_at IS NULL "
                f"AND category IN {ATTENTION_SQL} AND received_at >= strftime('%Y-%m-%dT%H:%M:%S','now','-2 days')",
                (account, zone))]
            ts = now_iso()
            for i in ids:
                self.db.execute("UPDATE events SET restored_at=? WHERE id=?", (ts, i))
        return ids

    def overdue(self, minutes: int) -> list[dict]:
        """Allarmi aperti che nessuno ha preso in carico da più di `minutes` minuti (non ancora segnalati)."""
        cutoff = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat(timespec="seconds")
        return self._rows(f"SELECT * FROM events WHERE {PENDING_SQL} AND taken_by IS NULL "
                          "AND escalated_at IS NULL AND received_at <= ? ORDER BY id", (cutoff,))

    def mark_escalated(self, ids: list[int]) -> None:
        with self.lock, self.db:
            for i in ids:
                self.db.execute("UPDATE events SET escalated_at=? WHERE id=?", (now_iso(), i))
                self._note(i, "sistema", "escalation", "Nessuno lo ha preso in carico: avviso inviato a tutti")

    def event_since(self, account: str, code: str, since_iso: str) -> bool:
        return self.db.execute("SELECT 1 FROM events WHERE account=? AND code=? AND received_at >= ? LIMIT 1",
                               (account, code, since_iso)).fetchone() is not None

    def hourly_counts(self, since_iso: str, accounts=None) -> list[dict]:
        """Eventi raggruppati per ora UTC (per i conteggi giornalieri in ora locale)."""
        s, sa = self._scope(accounts)
        return self._rows(
            f"SELECT substr(received_at,1,13) h, COUNT(*) n, SUM(category IN {ATTENTION_SQL}) a, "
            f"SUM(category IN {ATTENTION_SQL} AND acked_at IS NOT NULL) c, SUM(outcome='false') f "
            f"FROM events WHERE received_at >= ? AND in_test=0{s} GROUP BY h", (since_iso, *sa))

    def handled_since(self, since_iso: str, accounts=None) -> list[dict]:
        s, sa = self._scope(accounts)
        return self._rows(f"SELECT received_at, taken_at, acked_at, acked_by, outcome FROM events "
                          f"WHERE received_at >= ? AND in_test=0 AND category IN {ATTENTION_SQL}{s}",
                          (since_iso, *sa))

    # ------------------------------------------------------------------ interventi pattuglia
    def add_dispatch(self, ev: dict, patrol: str, by: str) -> dict:
        with self.lock, self.db:
            cur = self.db.execute(
                "INSERT INTO dispatches(event_id,account,site,patrol,sent_at,sent_by) VALUES(?,?,?,?,?,?)",
                (ev["id"], ev["account"], ev["site"], patrol, now_iso(), by))
            self._note(ev["id"], by, "dispatch", f"Inviata {patrol}")
        return self.get_dispatch(cur.lastrowid)

    def get_dispatch(self, did: int) -> dict | None:
        r = self.db.execute("SELECT * FROM dispatches WHERE id=?", (did,)).fetchone()
        return dict(r) if r else None

    def dispatch_arrived(self, did: int, by: str, at: str | None = None) -> dict | None:
        with self.lock, self.db:
            cur = self.db.execute("UPDATE dispatches SET arrived_at=? WHERE id=? AND arrived_at IS NULL "
                                  "AND ended_at IS NULL", (at or now_iso(), did))
            d = self.get_dispatch(did)
            if cur.rowcount and d:
                self._note(d["event_id"], by, "dispatch", f"{d['patrol']} arrivata sul posto")
        return d

    def dispatch_end(self, did: int, by: str, report: str, at: str | None = None) -> dict | None:
        with self.lock, self.db:
            cur = self.db.execute("UPDATE dispatches SET ended_at=?, ended_by=?, report=? WHERE id=? AND ended_at IS NULL",
                                  (at or now_iso(), by, report, did))
            d = self.get_dispatch(did)
            if cur.rowcount and d:
                self._note(d["event_id"], by, "dispatch",
                           f"Intervento {d['patrol']} concluso" + (f": {report}" if report else ""))
        return d

    def dispatch_support(self, did: int, by: str, note: str, at: str | None = None) -> tuple[dict | None, bool]:
        """La guardia chiede una macchina di supporto: (intervento, prima richiesta)."""
        with self.lock, self.db:
            cur = self.db.execute("UPDATE dispatches SET support_at=?, support_note=? WHERE id=? AND support_at IS NULL "
                                  "AND ended_at IS NULL", (at or now_iso(), note, did))
            d = self.get_dispatch(did)
            if cur.rowcount and d:
                self._note(d["event_id"], by, "dispatch", f"{d['patrol']} chiede una macchina di supporto"
                           + (f": {note}" if note else ""))
        return d, bool(cur.rowcount)

    def set_dispatch_signature(self, did: int, media_id: int) -> None:
        with self.lock, self.db:
            self.db.execute("UPDATE dispatches SET signature_id=? WHERE id=?", (media_id, did))

    def list_dispatches(self, event_id: int | None = None, open_only: bool = False,
                        since: str | None = None, until: str | None = None) -> list[dict]:
        q, a = "SELECT * FROM dispatches WHERE 1=1", []
        if event_id is not None:
            q += " AND event_id=?"; a.append(event_id)
        if open_only:
            q += " AND ended_at IS NULL"
        if since:
            q += " AND sent_at >= ?"; a.append(since)
        if until:
            q += " AND sent_at < ?"; a.append(until)
        return self._rows(q + " ORDER BY id DESC LIMIT 500", a)

    # ------------------------------------------------------------------ guardie: interventi assegnati
    def assign_dispatch(self, ev: dict, guard: dict, by: str, auto: bool = False, why: str = "") -> dict:
        """Intervento assegnato a una guardia (utente): il nome resta in «patrol» per report e pagina web."""
        name = guard.get("full_name") or guard["username"]
        with self.lock, self.db:
            cur = self.db.execute(
                "INSERT INTO dispatches(event_id,account,site,patrol,sent_at,sent_by,guard_id,auto) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (ev["id"], ev["account"], ev["site"], name, now_iso(), by, guard["id"], 1 if auto else 0))
            self._note(ev["id"], by, "dispatch", f"Intervento assegnato a {name}" + (f" ({why})" if why else ""))
        return self.get_dispatch(cur.lastrowid)

    def dispatch_accept(self, did: int, by: str, at: str | None = None) -> dict | None:
        with self.lock, self.db:
            cur = self.db.execute("UPDATE dispatches SET accepted_at=? WHERE id=? AND accepted_at IS NULL "
                                  "AND ended_at IS NULL", (at or now_iso(), did))
            d = self.get_dispatch(did)
            if cur.rowcount and d:
                self._note(d["event_id"], by, "dispatch", f"{d['patrol']} ha accettato l'intervento ed è in viaggio")
        return d

    def dispatch_arrived_at(self, did: int, by: str, lat, lon, at: str | None = None) -> dict | None:
        d = self.dispatch_arrived(did, by, at)
        if d and lat is not None and lon is not None:
            with self.lock, self.db:
                self.db.execute("UPDATE dispatches SET arrive_lat=?, arrive_lon=? WHERE id=? AND arrive_lat IS NULL",
                                (lat, lon, did))
            d = self.get_dispatch(did)
        return d

    def guard_dispatches(self, user_id: int, open_only: bool = True) -> list[dict]:
        q = "SELECT * FROM dispatches WHERE guard_id=?" + (" AND ended_at IS NULL" if open_only else "")
        return self._rows(q + " ORDER BY id DESC LIMIT 50", (user_id,))

    def set_customer_position(self, account: str, lat: float, lon: float) -> bool:
        """Posizione dell'impianto presa dalla guardia arrivata sul posto: se non c'era o se era solo calcolata
        dall'indirizzo (il GPS sul posto è più preciso). Una posizione scritta a mano non si tocca."""
        with self.lock, self.db:
            return self.db.execute("UPDATE customers SET lat=?, lon=?, pos_source='guard', pos_label='' "
                                   "WHERE account=? AND (lat IS NULL OR pos_source='auto')",
                                   (lat, lon, account)).rowcount > 0

    def customers_to_geocode(self, key_of) -> list[dict]:
        """Impianti con via e città la cui posizione manca, o era calcolata da un indirizzo poi cambiato.
        Un indirizzo già cercato (trovato o no) non si ricerca finché non cambia."""
        rows = self._rows("SELECT id, account, name, address, city, lat, pos_source, pos_key FROM customers "
                          "WHERE TRIM(address) != '' AND TRIM(city) != '' AND (lat IS NULL OR pos_source='auto') "
                          "ORDER BY id")
        return [r for r in rows if r["pos_key"] != key_of(r["address"], r["city"])]

    def set_customer_geo(self, cid: int, key: str, key_of, found: dict | None) -> bool:
        """Scrive la posizione calcolata, solo se l'indirizzo è ancora quello cercato e nessuno ha scritto
        nel frattempo una posizione a mano o dalla guardia. Se non trovata, si ricorda di averla cercata."""
        with self.lock, self.db:
            r = self.db.execute("SELECT address, city, lat, pos_source FROM customers WHERE id=?", (cid,)).fetchone()
            if not r or key_of(r["address"], r["city"]) != key:
                return False
            if r["lat"] is not None and r["pos_source"] != "auto":
                return False
            if found:
                self.db.execute("UPDATE customers SET lat=?, lon=?, pos_source='auto', pos_label=?, pos_key=? "
                                "WHERE id=?", (found["lat"], found["lon"],
                                               ("approssimata: " if found.get("approx") else "") + found["label"],
                                               key, cid))
            else:          # non trovata: la vecchia posizione calcolata era di un altro indirizzo, si toglie
                self.db.execute("UPDATE customers SET pos_key=?, lat=CASE WHEN pos_source='auto' THEN NULL "
                                "ELSE lat END, lon=CASE WHEN pos_source='auto' THEN NULL ELSE lon END, "
                                "pos_label='' WHERE id=?", (key, cid))
            return bool(found)

    # ------------------------------------------------------------------ rapporti d'intervento ai clienti
    def add_customer_report(self, event_id: int, account: str, by: str, channel: str, recipient: str,
                            ok: bool, error: str = "", auto: bool = False) -> dict:
        with self.lock, self.db:
            cur = self.db.execute(
                "INSERT INTO customer_reports(event_id,account,at,by,channel,recipient,ok,error,auto) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (event_id, account, now_iso(), by, channel, recipient[:200], 1 if ok else 0, (error or "")[:400],
                 1 if auto else 0))
        return dict(self.db.execute("SELECT * FROM customer_reports WHERE id=?", (cur.lastrowid,)).fetchone())

    def list_customer_reports(self, event_id: int) -> list[dict]:
        return self._rows("SELECT * FROM customer_reports WHERE event_id=? ORDER BY id", (event_id,))

    def has_auto_report(self, event_id: int) -> bool:
        return self.db.execute("SELECT 1 FROM customer_reports WHERE event_id=? AND auto=1",
                               (event_id,)).fetchone() is not None

    def close_note(self, event_id: int) -> str:
        """Nota scritta alla chiusura dell'allarme (senza la parte «Chiuso: esito»)."""
        r = self.db.execute("SELECT text FROM event_notes WHERE event_id=? AND kind='close' ORDER BY id DESC LIMIT 1",
                            (event_id,)).fetchone()
        t = r[0] if r else ""
        return t.split(" — ", 1)[1].strip() if " — " in t else ""

    # ------------------------------------------------------------------ guardie: servizio e posizione
    def guard_users(self) -> list[dict]:
        """Le guardie: utenti attivi con il permesso «guard» (gli amministratori, che hanno tutto, esclusi)."""
        out = []
        for g in self.list_groups():
            if "guard" in g["perms"] and g.get("key") != "admin":
                out += self._rows("SELECT id, username, full_name FROM web_users WHERE group_id=? AND enabled=1",
                                  (g["id"],))
        return sorted(out, key=lambda u: (u["full_name"] or u["username"]).lower())

    # ------------------------------------------------------------------ turni pianificati (il servizio vero è guard_shifts)
    ROTA_COLS = "id, user_id, start_at, end_at, place, notes, created_by, updated_at, sent_at, seen_at"

    def rota_list(self, since: str, until: str, user_id: int | None = None, sent_only: bool = False) -> list[dict]:
        """Turni che toccano l'intervallo [since, until), con il servizio fatto davvero per quelli già iniziati."""
        q, a = f"SELECT {self.ROTA_COLS} FROM guard_rota WHERE start_at < ? AND end_at > ?", [until, since]
        if user_id is not None:
            q += " AND user_id=?"
            a.append(user_id)
        if sent_only:
            q += " AND sent_at IS NOT NULL"
        rows = self._rows(q + " ORDER BY start_at, user_id", a)
        now = now_iso()
        for r in rows:
            r["actual"] = None
            if r["start_at"] <= now:
                # servizio iniziato da 2 ore prima a fine turno (chi arriva presto conta, chi arriva dopo la fine no)
                early = (parse_ts(r["start_at"]) - timedelta(hours=2)).isoformat(timespec="seconds")
                s = self.db.execute("SELECT started_at, ended_at FROM guard_shifts WHERE user_id=? AND started_at >= ? "
                                    "AND started_at < ? ORDER BY started_at LIMIT 1",
                                    (r["user_id"], early, r["end_at"])).fetchone()
                r["actual"] = dict(s) if s else None
        return rows

    def rota_get(self, rid: int) -> dict | None:
        r = self.db.execute(f"SELECT {self.ROTA_COLS} FROM guard_rota WHERE id=?", (rid,)).fetchone()
        return dict(r) if r else None

    def rota_overlap(self, user_id: int, start: str, end: str, exclude: int | None = None) -> dict | None:
        r = self.db.execute(f"SELECT {self.ROTA_COLS} FROM guard_rota WHERE user_id=? AND start_at < ? AND end_at > ? "
                            "AND id IS NOT ? ORDER BY start_at LIMIT 1", (user_id, end, start, exclude)).fetchone()
        return dict(r) if r else None

    def rota_save(self, d: dict, by: str) -> tuple[dict, dict | None]:
        """Nuovo turno o modifica. Un turno già inviato e poi cambiato torna «da inviare».
        Restituisce (turno, turno com'era prima)."""
        now = now_iso()
        old = self.rota_get(d["id"]) if d.get("id") else None
        fields = (d["user_id"], d["start_at"], d["end_at"], d.get("place", ""), d.get("notes", ""))
        with self.lock, self.db:
            if old:
                same = int(fields == (old["user_id"], old["start_at"], old["end_at"], old["place"], old["notes"]))
                self.db.execute("UPDATE guard_rota SET user_id=?, start_at=?, end_at=?, place=?, notes=?, updated_at=?, "
                                "sent_at=CASE WHEN ? THEN sent_at END, seen_at=CASE WHEN ? THEN seen_at END WHERE id=?",
                                (*fields, now, same, same, old["id"]))
                rid = old["id"]
            else:
                rid = self.db.execute("INSERT INTO guard_rota(user_id, start_at, end_at, place, notes, created_by, "
                                      "updated_at) VALUES(?,?,?,?,?,?,?)", (*fields, by, now)).lastrowid
        return self.rota_get(rid), old

    def rota_delete(self, rid: int) -> dict | None:
        old = self.rota_get(rid)
        if old:
            with self.lock, self.db:
                self.db.execute("DELETE FROM guard_rota WHERE id=?", (rid,))
        return old

    def rota_send(self, since: str, until: str) -> list[dict]:
        """Invia alle guardie i turni dell'intervallo non ancora inviati; restituisce quelli inviati."""
        now = now_iso()
        with self.lock, self.db:
            ids = [r[0] for r in self.db.execute("SELECT id FROM guard_rota WHERE start_at < ? AND end_at > ? "
                                                  "AND sent_at IS NULL", (until, since))]
            self.db.executemany("UPDATE guard_rota SET sent_at=?, seen_at=NULL WHERE id=?", [(now, i) for i in ids])
        return [self.rota_get(i) for i in ids]

    def rota_seen(self, user_id: int, ids: list[int]) -> int:
        with self.lock, self.db:
            return self.db.executemany(
                "UPDATE guard_rota SET seen_at=? WHERE id=? AND user_id=? AND sent_at IS NOT NULL AND seen_at IS NULL",
                [(now_iso(), int(i), user_id) for i in ids]).rowcount

    def rota_copy(self, since: str, until: str, days: int, by: str) -> tuple[int, int]:
        """Copia i turni che iniziano nell'intervallo spostandoli di `days` giorni (es. la settimana dopo).
        Salta quelli che si sovrapporrebbero a un turno già presente. Restituisce (copiati, saltati)."""
        src = self._rows(f"SELECT {self.ROTA_COLS} FROM guard_rota WHERE start_at >= ? AND start_at < ? "
                         "ORDER BY start_at", (since, until))
        done = skipped = 0
        move = timedelta(days=days)
        for r in src:
            s = (parse_ts(r["start_at"]) + move).isoformat(timespec="seconds")
            e = (parse_ts(r["end_at"]) + move).isoformat(timespec="seconds")
            if self.rota_overlap(r["user_id"], s, e):
                skipped += 1
                continue
            self.rota_save({"user_id": r["user_id"], "start_at": s, "end_at": e, "place": r["place"],
                            "notes": r["notes"]}, by)
            done += 1
        return done, skipped

    def open_shift(self, user_id: int) -> dict | None:
        r = self.db.execute("SELECT * FROM guard_shifts WHERE user_id=? AND ended_at IS NULL ORDER BY id DESC LIMIT 1",
                            (user_id,)).fetchone()
        return dict(r) if r else None

    def shift_start(self, user_id: int, device: str = "", at: str | None = None) -> dict:
        with self.lock, self.db:
            s = self.open_shift(user_id)
            if s:
                return s
            sid = self.db.execute("INSERT INTO guard_shifts(user_id,started_at,device) VALUES(?,?,?)",
                                  (user_id, at or now_iso(), device[:120])).lastrowid
        return dict(self.db.execute("SELECT * FROM guard_shifts WHERE id=?", (sid,)).fetchone())

    def shift_end(self, user_id: int, at: str | None = None) -> dict | None:
        with self.lock, self.db:
            s = self.open_shift(user_id)
            if not s:
                return None
            self.db.execute("UPDATE guard_shifts SET ended_at=? WHERE id=?", (max(at or now_iso(), s["started_at"]), s["id"]))
        return dict(self.db.execute("SELECT * FROM guard_shifts WHERE id=?", (s["id"],)).fetchone())

    def add_positions(self, user_id: int, points: list[dict], min_gap: int = 2, tolerance: int = 120) -> dict | None:
        """Posizioni mandate dal telefono (anche in blocco, dopo un buco di rete). Si salva solo un punto
        preso DURANTE un servizio della guardia (con `tolerance` secondi di margine): fuori servizio la
        posizione non si registra, anche se arriva dopo. Un punto ogni `min_gap` secondi.
        Restituisce l'ultima posizione salvata."""
        now = datetime.now(timezone.utc)
        shifts = []
        for s in self._rows("SELECT id, started_at, ended_at FROM guard_shifts WHERE user_id=? AND "
                            "(ended_at IS NULL OR ended_at >= ?) ORDER BY started_at",
                            (user_id, (now - timedelta(days=7)).isoformat(timespec="seconds"))):
            a, b = parse_ts(s["started_at"]), parse_ts(s["ended_at"]) if s["ended_at"] else now
            if a and b:
                shifts.append((s["id"], a - timedelta(seconds=tolerance), b + timedelta(seconds=tolerance)))
        last = self.db.execute("SELECT at FROM guard_positions WHERE user_id=? ORDER BY at DESC LIMIT 1",
                               (user_id,)).fetchone()
        last_at = parse_ts(last[0]) if last else None
        saved = None
        timed = [(parse_ts(p["at"]), p) for p in points]
        with self.lock, self.db:
            for t, p in sorted(((t, p) for t, p in timed if t is not None), key=lambda x: x[0]):
                if t > now + timedelta(minutes=2):
                    t = now                                 # orologio del telefono avanti: vale l'ora del server
                sid = next((i for i, a, b in shifts if a <= t <= b), None)
                if sid is None or (last_at and abs((t - last_at).total_seconds()) < min_gap):
                    continue
                self.db.execute("INSERT INTO guard_positions(user_id,shift_id,at,lat,lon,acc,speed,battery) "
                                "VALUES(?,?,?,?,?,?,?,?)",
                                (user_id, sid, t.isoformat(timespec="seconds"), p["lat"], p["lon"],
                                 p.get("acc"), p.get("speed"), p.get("battery")))
                if last_at is None or t > last_at:
                    last_at = t
                saved = dict(p, at=t.isoformat(timespec="seconds"), user_id=user_id)
        return saved

    def last_position(self, user_id: int) -> dict | None:
        r = self.db.execute("SELECT at,lat,lon,acc,speed,battery,shift_id FROM guard_positions WHERE user_id=? "
                            "ORDER BY at DESC LIMIT 1", (user_id,)).fetchone()
        return dict(r) if r else None

    def track(self, user_id: int, since: str, until: str | None = None) -> list[dict]:
        q, a = "SELECT at,lat,lon,acc,speed FROM guard_positions WHERE user_id=? AND at >= ?", [user_id, since]
        if until:
            q += " AND at < ?"; a.append(until)
        return self._rows(q + " ORDER BY at LIMIT 5000", a)

    def purge_positions(self, days: int) -> int:
        with self.lock, self.db:
            return self.db.execute("DELETE FROM guard_positions WHERE at < strftime('%Y-%m-%dT%H:%M:%S', 'now', ?)",
                                   (f"-{max(1, int(days))} days",)).rowcount

    # ------------------------------------------------------------------ chat guardia - sala
    def chat_add(self, guard_id: int, from_guard: bool, text: str, author_id: int | None = None, author: str = "",
                 dispatch_id: int | None = None, media_id: int | None = None, client_id: str | None = None,
                 at: str | None = None) -> tuple[dict, bool]:
        """Nuovo messaggio. Con lo stesso client_id restituisce quello già salvato (il telefono può
        rimandare lo stesso messaggio): il secondo valore dice se è nuovo."""
        with self.lock, self.db:
            if client_id:
                r = self.db.execute("SELECT * FROM guard_chat WHERE guard_id=? AND client_id=?",
                                    (guard_id, client_id)).fetchone()
                if r:
                    return dict(r), False
            cur = self.db.execute(
                "INSERT INTO guard_chat(guard_id,from_guard,author_id,author,text,dispatch_id,media_id,client_id,at,"
                "created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (guard_id, 1 if from_guard else 0, author_id, author, text, dispatch_id, media_id, client_id or None,
                 at or now_iso(), now_iso()))
            return dict(self.db.execute("SELECT * FROM guard_chat WHERE id=?", (cur.lastrowid,)).fetchone()), True

    def chat_list(self, guard_id: int, after: int = 0, limit: int = 100) -> list[dict]:
        """Gli ultimi `limit` messaggi (dopo `after`), dal più vecchio al più nuovo."""
        rows = self._rows("SELECT * FROM guard_chat WHERE guard_id=? AND id>? ORDER BY id DESC LIMIT ?",
                          (guard_id, max(0, after), max(1, min(limit, 500))))
        return rows[::-1]

    def chat_by_client(self, guard_id: int, client_id: str) -> dict | None:
        r = self.db.execute("SELECT * FROM guard_chat WHERE guard_id=? AND client_id=?", (guard_id, client_id)).fetchone()
        return dict(r) if r else None

    def chat_get(self, mid: int) -> dict | None:
        r = self.db.execute("SELECT * FROM guard_chat WHERE id=?", (mid,)).fetchone()
        return dict(r) if r else None

    def chat_read(self, guard_id: int, by_guard: bool) -> int:
        """Segna letti i messaggi dell'altra parte. Restituisce quanti."""
        with self.lock, self.db:
            return self.db.execute("UPDATE guard_chat SET read_at=? WHERE guard_id=? AND from_guard=? AND read_at IS NULL",
                                   (now_iso(), guard_id, 0 if by_guard else 1)).rowcount

    def chat_unread(self, by_guard: bool, guard_id: int | None = None) -> dict[int, int]:
        """Messaggi non letti per guardia: quelli della guardia non letti dalla sala, o viceversa."""
        q, a = "SELECT guard_id, COUNT(*) FROM guard_chat WHERE from_guard=? AND read_at IS NULL", [0 if by_guard else 1]
        if guard_id is not None:
            q += " AND guard_id=?"; a.append(guard_id)
        return {r[0]: r[1] for r in self.db.execute(q + " GROUP BY guard_id", a).fetchall()}

    def purge_chat(self, days: int) -> int:
        """I messaggi più vecchi di `days` giorni (le foto restano con il loro evento)."""
        with self.lock, self.db:
            return self.db.execute("DELETE FROM guard_chat WHERE created_at < strftime('%Y-%m-%dT%H:%M:%S', 'now', ?)",
                                   (f"-{max(1, int(days))} days",)).rowcount

    # ------------------------------------------------------------------ giri ronda
    def _round_out(self, r: dict) -> dict:
        r["enabled"] = bool(r["enabled"])
        r["points"] = self._rows("SELECT * FROM round_points WHERE round_id=? ORDER BY position, id", (r["id"],))
        return r

    def list_rounds(self, enabled_only: bool = False) -> list[dict]:
        q = "SELECT * FROM rounds" + (" WHERE enabled=1" if enabled_only else "") + " ORDER BY name COLLATE NOCASE"
        return [self._round_out(r) for r in self._rows(q)]

    def get_round(self, rid: int) -> dict | None:
        r = self.db.execute("SELECT * FROM rounds WHERE id=?", (rid,)).fetchone()
        return self._round_out(dict(r)) if r else None

    def save_round(self, data: dict, rid: int | None = None) -> int:
        """Crea o aggiorna un giro. I punti che hanno già un codice lo tengono (i QR stampati restano validi);
        quelli tolti dall'elenco si cancellano."""
        f = {"name": str(data.get("name", "")).strip()[:120], "account": str(data.get("account") or "").strip().upper()[:20],
             "notes": str(data.get("notes") or "").strip()[:2000],
             "every_minutes": max(0, min(int(data.get("every_minutes") or 0), 10080)),
             "max_minutes": max(0, min(int(data.get("max_minutes") or 0), 1440)),
             "from_time": data.get("from_time") if parse_hhmm(data.get("from_time")) else "",
             "to_time": data.get("to_time") if parse_hhmm(data.get("to_time")) else "",
             "days": clean_days(data.get("days")),
             "enabled": 0 if data.get("enabled") is False else 1, "updated_at": now_iso()}
        with self.lock, self.db:
            if rid is None:
                f["created_at"] = f["updated_at"]
                rid = self.db.execute(f"INSERT INTO rounds ({','.join(f)}) VALUES ({','.join('?' * len(f))})",
                                      tuple(f.values())).lastrowid
            else:
                self.db.execute(f"UPDATE rounds SET {','.join(k + '=?' for k in f)} WHERE id=?", (*f.values(), rid))
            if "points" in data:
                keep = []
                for i, p in enumerate(data["points"] or []):
                    vals = (i, str(p.get("name") or f"Punto {i + 1}").strip()[:120], coord(p.get("lat"), 90),
                            coord(p.get("lon"), 180), max(10, min(int(p.get("radius") or 150), 5000)),
                            str(p.get("notes") or "").strip()[:500])
                    pid = p.get("id")
                    old = self.db.execute("SELECT id FROM round_points WHERE id=? AND round_id=?",
                                          (pid, rid)).fetchone() if pid else None
                    if old:
                        self.db.execute("UPDATE round_points SET position=?,name=?,lat=?,lon=?,radius=?,notes=? "
                                        "WHERE id=?", (*vals, old[0]))
                        keep.append(old[0])
                    else:
                        keep.append(self.db.execute(
                            "INSERT INTO round_points(position,name,lat,lon,radius,notes,round_id,code) "
                            "VALUES(?,?,?,?,?,?,?,?)", (*vals, rid, new_point_code())).lastrowid)
                self.db.execute(f"DELETE FROM round_points WHERE round_id=? AND id NOT IN "
                                f"({','.join('?' * len(keep)) or 'NULL'})", (rid, *keep))
        return rid

    def delete_round(self, rid: int) -> None:
        with self.lock, self.db:
            self.db.execute("DELETE FROM rounds WHERE id=?", (rid,))

    def point_by_code(self, code: str) -> dict | None:
        r = self.db.execute("SELECT * FROM round_points WHERE code=?", (code.strip(),)).fetchone()
        return dict(r) if r else None

    def get_run(self, run_id: int) -> dict | None:
        r = self.db.execute("SELECT * FROM round_runs WHERE id=?", (run_id,)).fetchone()
        if not r:
            return None
        run = dict(r)
        run["scans"] = self._rows("SELECT s.*, p.name AS point_name FROM round_scans s LEFT JOIN round_points p "
                                  "ON p.id=s.point_id WHERE s.run_id=? ORDER BY s.scanned_at", (run_id,))
        return run

    def open_run(self, user_id: int) -> dict | None:
        r = self.db.execute("SELECT id FROM round_runs WHERE user_id=? AND ended_at IS NULL ORDER BY id DESC LIMIT 1",
                            (user_id,)).fetchone()
        return self.get_run(r[0]) if r else None

    def run_by_client(self, user_id: int, client_id: str) -> dict | None:
        r = self.db.execute("SELECT id FROM round_runs WHERE user_id=? AND client_id=?", (user_id, client_id)).fetchone()
        return self.get_run(r[0]) if r else None

    def run_start(self, rnd: dict, user: dict, shift_id: int | None, client_id: str | None = None,
                  at: str | None = None) -> tuple[dict, bool]:
        """Inizio di un giro. Con `client_id` (scelto dal telefono, anche senza rete) il reinvio restituisce
        lo stesso giro invece di crearne un altro. Restituisce (giro, nuovo)."""
        with self.lock, self.db:
            if client_id:
                old = self.run_by_client(user["id"], client_id)
                if old:
                    return old, False
            rid = self.db.execute(
                "INSERT INTO round_runs(round_id,round_name,user_id,guard_name,shift_id,started_at,points,client_id) "
                "VALUES(?,?,?,?,?,?,?,?)", (rnd["id"], rnd["name"], user["id"], user.get("full_name") or user["username"],
                                            shift_id, at or now_iso(), len(rnd["points"]), client_id)).lastrowid
        return self.get_run(rid), True

    def run_scan(self, run: dict, point: dict, client_id: str, scanned_at: str, lat, lon, acc) -> tuple[dict, bool]:
        """Passaggio a un punto. `client_id` (scelto dal telefono) rende innocuo il reinvio della stessa lettura
        dopo un buco di rete: la seconda volta non si salva niente. Restituisce (lettura, nuova)."""
        old = self.db.execute("SELECT * FROM round_scans WHERE client_id=?", (client_id,)).fetchone()
        if old:
            return dict(old), False
        dist = distance_m(lat, lon, point.get("lat"), point.get("lon"))
        far = 1 if dist is not None and dist > (point.get("radius") or 150) + (acc or 0) else 0
        with self.lock, self.db:
            sid = self.db.execute(
                "INSERT INTO round_scans(run_id,point_id,client_id,scanned_at,received_at,lat,lon,acc,distance,far) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                (run["id"], point["id"], client_id, scanned_at, now_iso(), lat, lon, acc, dist, far)).lastrowid
            self.db.execute("UPDATE round_runs SET done=(SELECT COUNT(DISTINCT point_id) FROM round_scans "
                            "WHERE run_id=?) WHERE id=?", (run["id"], run["id"]))
        return dict(self.db.execute("SELECT * FROM round_scans WHERE id=?", (sid,)).fetchone()), True

    def run_end(self, run_id: int, note: str = "", at: str | None = None) -> tuple[dict | None, bool]:
        """Fine del giro. Restituisce (giro, appena chiuso): la seconda chiusura non cambia niente."""
        with self.lock, self.db:
            n = self.db.execute("UPDATE round_runs SET ended_at=?, note=? WHERE id=? AND ended_at IS NULL",
                                (at or now_iso(), note, run_id)).rowcount
        return self.get_run(run_id), n > 0

    def missing_points(self, run: dict) -> list[str]:
        """Punti del giro non letti in questo passaggio."""
        return [r[0] for r in self.db.execute(
            "SELECT name FROM round_points WHERE round_id=? AND id NOT IN "
            "(SELECT point_id FROM round_scans WHERE run_id=?) ORDER BY position, id", (run["round_id"], run["id"]))]

    def list_runs(self, since: str | None = None, until: str | None = None, round_id: int | None = None,
                  user_id: int | None = None, limit: int = 200) -> list[dict]:
        q, a = "SELECT * FROM round_runs WHERE 1=1", []
        for cond, val in (("started_at >= ?", since), ("started_at < ?", until), ("round_id = ?", round_id),
                          ("user_id = ?", user_id)):
            if val is not None:
                q += f" AND {cond}"; a.append(val)
        return self._rows(q + " ORDER BY id DESC LIMIT ?", (*a, limit))

    def last_run_of(self, round_id: int) -> dict | None:
        r = self.db.execute("SELECT * FROM round_runs WHERE round_id=? ORDER BY started_at DESC LIMIT 1",
                            (round_id,)).fetchone()
        return dict(r) if r else None

    # ------------------------------------------------------------------ diario di centrale
    def add_journal(self, user: str, text: str) -> dict:
        with self.lock, self.db:
            cur = self.db.execute("INSERT INTO journal(at,user,text) VALUES(?,?,?)", (now_iso(), user, text))
        return dict(self.db.execute("SELECT * FROM journal WHERE id=?", (cur.lastrowid,)).fetchone())

    def list_journal(self, limit: int = 50) -> list[dict]:
        return self._rows("SELECT * FROM journal ORDER BY id DESC LIMIT ?", (limit,))

    def get_journal(self, jid: int) -> dict | None:
        r = self.db.execute("SELECT * FROM journal WHERE id=?", (jid,)).fetchone()
        return dict(r) if r else None

    def delete_journal(self, jid: int) -> None:
        with self.lock, self.db:
            self.db.execute("DELETE FROM journal WHERE id=?", (jid,))

    # ------------------------------------------------------------------ avvisi temporanei sugli impianti
    def add_notice(self, cid: int, text: str, until: str | None, by: str) -> dict:
        with self.lock, self.db:
            cur = self.db.execute("INSERT INTO notices(customer_id,text,until,created_by,created_at) VALUES(?,?,?,?,?)",
                                  (cid, text, until, by, now_iso()))
        return self.get_notice(cur.lastrowid)

    def get_notice(self, nid: int) -> dict | None:
        r = self.db.execute("SELECT n.*, c.name, c.account FROM notices n JOIN customers c ON c.id=n.customer_id "
                            "WHERE n.id=?", (nid,)).fetchone()
        return dict(r) if r else None

    def list_notices(self, cid: int | None = None) -> list[dict]:
        """Avvisi ancora validi (senza scadenza o non ancora scaduti)."""
        q = ("SELECT n.*, c.name, c.account FROM notices n JOIN customers c ON c.id=n.customer_id "
             "WHERE (n.until IS NULL OR n.until > ?)")
        a: list = [now_iso()]
        if cid is not None:
            q += " AND n.customer_id=?"; a.append(cid)
        return self._rows(q + " ORDER BY n.id DESC", a)

    def delete_notice(self, nid: int) -> None:
        with self.lock, self.db:
            self.db.execute("DELETE FROM notices WHERE id=?", (nid,))

    # ------------------------------------------------------------------ notifiche push
    def add_push_sub(self, endpoint: str, p256dh: str, auth: str, user: str, ua: str) -> None:
        with self.lock, self.db:
            self.db.execute(
                "INSERT INTO push_subs(endpoint,p256dh,auth,user,ua,created_at) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(endpoint) DO UPDATE SET p256dh=excluded.p256dh, auth=excluded.auth, "
                "user=excluded.user, ua=excluded.ua", (endpoint, p256dh, auth, user, ua[:200], now_iso()))

    def list_push_subs(self, user: str | None = None) -> list[dict]:
        if user:
            return self._rows("SELECT * FROM push_subs WHERE user=?", (user,))
        return self._rows("SELECT * FROM push_subs")

    def delete_push_sub(self, endpoint: str) -> None:
        with self.lock, self.db:
            self.db.execute("DELETE FROM push_subs WHERE endpoint=?", (endpoint,))

    # ------------------------------------------------------------------ gruppi
    def _group_out(self, r) -> dict:
        g = dict(r)
        try:
            g["perms"] = auth.clean_perms(json.loads(g.get("perms") or "[]"))
        except (TypeError, ValueError):
            g["perms"] = []
        try:
            g["accounts"] = [str(a) for a in json.loads(g.get("accounts") or "[]")]
        except (TypeError, ValueError):
            g["accounts"] = []
        if g.get("key") == "admin":                 # gli amministratori hanno sempre tutto e vedono tutto
            g["perms"], g["accounts"] = list(auth.PERM_KEYS), []
        g["require_2fa"] = bool(g.get("require_2fa"))
        return g

    def list_groups(self) -> list[dict]:
        rows = self._rows("SELECT g.*, (SELECT COUNT(*) FROM web_users u WHERE u.group_id=g.id) users "
                          "FROM groups g ORDER BY CASE WHEN g.key='admin' THEN 0 ELSE 1 END, g.name COLLATE NOCASE")
        return [self._group_out(r) for r in rows]

    def get_group(self, gid: int | None = None, key: str | None = None) -> dict | None:
        r = (self.db.execute("SELECT * FROM groups WHERE id=?", (gid,)) if gid is not None
             else self.db.execute("SELECT * FROM groups WHERE key=?", (key,))).fetchone()
        return self._group_out(r) if r else None

    def save_group(self, data: dict, gid: int | None = None) -> int:
        f = {"name": str(data["name"]).strip(), "description": str(data.get("description", "")).strip(),
             "perms": json.dumps(auth.clean_perms(data.get("perms"))),
             "accounts": json.dumps(sorted({str(a).strip().upper() for a in data.get("accounts") or [] if str(a).strip()})),
             "require_2fa": 1 if data.get("require_2fa") else 0}
        with self.lock, self.db:
            if gid is None:
                f["created_at"] = now_iso()
                return self.db.execute(f"INSERT INTO groups ({','.join(f)}) VALUES ({','.join('?' * len(f))})",
                                       tuple(f.values())).lastrowid
            self.db.execute(f"UPDATE groups SET {','.join(k + '=?' for k in f)} WHERE id=?", (*f.values(), gid))
            return gid

    def delete_group(self, gid: int) -> None:
        with self.lock, self.db:
            self.db.execute("DELETE FROM groups WHERE id=? AND (key IS NULL OR key != 'admin')", (gid,))

    # ------------------------------------------------------------------ utenti web
    def _with_group(self, u: dict | None) -> dict | None:
        if not u:
            return None
        g = self.get_group(u.get("group_id")) if u.get("group_id") else None
        g = g or self.get_group(key="operator") or {"id": None, "key": "", "name": "", "perms": [], "accounts": [],
                                                    "require_2fa": False}
        u["group"] = {k: g[k] for k in ("id", "key", "name", "require_2fa")}
        u["perms"] = g["perms"]
        u["accounts"] = g["accounts"]
        u["role"] = "admin" if g["key"] == "admin" else (g["key"] or "custom")
        u["totp_enabled"] = bool(u.get("totp_enabled"))
        return u

    def count_users(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM web_users").fetchone()[0]

    def list_users(self) -> list[dict]:
        groups = {g["id"]: g for g in self.list_groups()}
        mfa_priv = bool(self.get_settings().get("mfa_privileged", True))
        out = []
        for u in self._rows(f"SELECT {USER_PUBLIC} FROM web_users u ORDER BY u.username COLLATE NOCASE"):
            g = groups.get(u["group_id"]) or {}
            u["group_name"] = g.get("name", "")
            u["role"] = "admin" if g.get("key") == "admin" else (g.get("key") or "custom")
            u["totp_enabled"] = bool(u["totp_enabled"])
            u["needs_2fa"] = not u["totp_enabled"] and (bool(g.get("require_2fa")) or (
                mfa_priv and auth.is_privileged(g.get("perms"))))
            out.append(u)
        return out

    def get_user(self, uid: int | None = None, username: str | None = None) -> dict | None:
        if uid is not None:
            r = self.db.execute("SELECT * FROM web_users WHERE id=?", (uid,)).fetchone()
        else:
            r = self.db.execute("SELECT * FROM web_users WHERE username=?", (username,)).fetchone()
        return self._with_group(dict(r)) if r else None

    def _group_id(self, group) -> int | None:
        if isinstance(group, int):
            return group
        key = {"admin": "admin", "operator": "operator"}.get(str(group), str(group))
        g = self.get_group(key=key)
        return g["id"] if g else None

    def create_user(self, username: str, pw_hash: str, group="operator", full_name: str = "") -> int:
        gid = self._group_id(group)
        g = self.get_group(gid) if gid else None
        role = "admin" if g and g["key"] == "admin" else "operator"
        with self.lock, self.db:
            return self.db.execute(
                "INSERT INTO web_users(username,full_name,pw_hash,role,group_id,created_at) VALUES(?,?,?,?,?,?)",
                (username.strip(), full_name.strip(), pw_hash, role, gid, now_iso())).lastrowid

    def update_user(self, uid: int, **f) -> None:
        if "group" in f:
            f["group_id"] = self._group_id(f.pop("group"))
        if "recovery" in f and not isinstance(f["recovery"], str):
            f["recovery"] = json.dumps(f["recovery"])
        if "pw_hash" in f:
            f["pw_changed_at"] = now_iso()
        f = {k: v for k, v in f.items() if k in ("full_name", "pw_hash", "group_id", "enabled", "last_login",
                                                  "totp_secret", "totp_enabled", "totp_last", "recovery",
                                                  "pw_changed_at", "mfa_email", "mfa_phone")}
        if not f:
            return
        if "group_id" in f:
            g = self.get_group(f["group_id"]) if f["group_id"] else None
            f["role"] = "admin" if g and g["key"] == "admin" else "operator"
        with self.lock, self.db:
            self.db.execute(f"UPDATE web_users SET {','.join(k + '=?' for k in f)} WHERE id=?", (*f.values(), uid))
            if "pw_hash" in f or f.get("enabled") == 0 or f.get("totp_enabled") == 0:
                self.db.execute("DELETE FROM sessions WHERE user_id=?", (uid,))

    def use_recovery_code(self, uid: int, code: str) -> bool:
        """Un codice di recupero vale una volta sola."""
        h = auth.recovery_hash(code)
        with self.lock, self.db:
            r = self.db.execute("SELECT recovery FROM web_users WHERE id=?", (uid,)).fetchone()
            try:
                codes = json.loads(r[0] or "[]") if r else []
            except ValueError:
                codes = []
            if h not in codes:
                return False
            codes.remove(h)
            self.db.execute("UPDATE web_users SET recovery=? WHERE id=?", (json.dumps(codes), uid))
            return True

    def recovery_left(self, uid: int) -> int:
        r = self.db.execute("SELECT recovery FROM web_users WHERE id=?", (uid,)).fetchone()
        try:
            return len(json.loads(r[0] or "[]")) if r else 0
        except ValueError:
            return 0

    def delete_user(self, uid: int) -> None:
        with self.lock, self.db:
            self.db.execute("DELETE FROM web_users WHERE id=?", (uid,))

    def count_admins(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM web_users u JOIN groups g ON g.id=u.group_id "
                               "WHERE g.key='admin' AND u.enabled=1").fetchone()[0]

    def users_of_group(self, gid: int) -> int:
        return self.db.execute("SELECT COUNT(*) FROM web_users WHERE group_id=?", (gid,)).fetchone()[0]

    # ------------------------------------------------------------------ sessioni
    def add_session(self, token_hash: str, user_id: int, days: int, remote: str, ua: str = "") -> None:
        exp = (datetime.now(timezone.utc) + timedelta(days=days)).isoformat(timespec="seconds")
        with self.lock, self.db:
            self.db.execute("DELETE FROM sessions WHERE expires_at < ?", (now_iso(),))
            self.db.execute("INSERT INTO sessions(token_hash,user_id,created_at,expires_at,remote,user_agent,last_seen) "
                            "VALUES(?,?,?,?,?,?,?)", (token_hash, user_id, now_iso(), exp, remote, ua[:200], now_iso()))

    def session_user(self, token_hash: str, idle_minutes: int = 0) -> dict | None:
        """Utente della sessione; con `idle_minutes` la sessione scade dopo quel tempo senza attività."""
        r = self.db.execute(
            "SELECT u.*, s.last_seen AS s_last_seen FROM sessions s JOIN web_users u ON u.id=s.user_id "
            "WHERE s.token_hash=? AND s.expires_at > ? AND u.enabled=1", (token_hash, now_iso())).fetchone()
        if not r:
            return None
        u = dict(r)
        seen = u.pop("s_last_seen", None)
        now = datetime.now(timezone.utc)
        if idle_minutes and seen and seen < (now - timedelta(minutes=idle_minutes)).isoformat():
            self.delete_session(token_hash)
            return None
        if not seen or seen < (now - timedelta(seconds=60)).isoformat():   # al più una scrittura al minuto
            with self.lock, self.db:
                self.db.execute("UPDATE sessions SET last_seen=? WHERE token_hash=?", (now_iso(), token_hash))
        return self._with_group(u)

    def session_peek(self, token_hash: str, idle_minutes: int = 0) -> dict | None:
        """Come session_user ma senza segnare attività: serve a ricontrollare le connessioni aperte
        (una pagina lasciata aperta non deve tenere viva la sessione)."""
        r = self.db.execute(
            "SELECT u.*, s.last_seen AS s_last_seen FROM sessions s JOIN web_users u ON u.id=s.user_id "
            "WHERE s.token_hash=? AND s.expires_at > ? AND u.enabled=1", (token_hash, now_iso())).fetchone()
        if not r:
            return None
        u = dict(r)
        seen = u.pop("s_last_seen", None)
        cutoff = (datetime.now(timezone.utc) - timedelta(minutes=idle_minutes)).isoformat()
        if idle_minutes and seen and seen < cutoff:
            return None
        return self._with_group(u)

    def monitor_active(self, token_hash: str) -> bool:
        return self.db.execute("SELECT 1 FROM monitors WHERE token_hash=? AND enabled=1",
                               (token_hash,)).fetchone() is not None

    def delete_session(self, token_hash: str) -> None:
        with self.lock, self.db:
            self.db.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash,))

    def user_sessions(self, uid: int) -> list[dict]:
        return self._rows("SELECT created_at, expires_at, remote, user_agent FROM sessions WHERE user_id=? "
                          "AND expires_at > ? ORDER BY created_at DESC", (uid, now_iso()))

    def end_sessions(self, uid: int, keep: str | None = None) -> None:
        with self.lock, self.db:
            self.db.execute("DELETE FROM sessions WHERE user_id=? AND token_hash != ?", (uid, keep or ""))

    # ------------------------------------------------------------------ monitor senza login (sinottico)
    def add_monitor(self, name: str, pair_hash: str, minutes: int, by: str) -> dict:
        exp = (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat(timespec="seconds")
        with self.lock, self.db:
            mid = self.db.execute("INSERT INTO monitors(name,pair_hash,pair_expires,created_by,created_at) "
                                  "VALUES(?,?,?,?,?)", (name, pair_hash, exp, by, now_iso())).lastrowid
        return self.get_monitor(mid)

    def get_monitor(self, mid: int) -> dict | None:
        r = self.db.execute("SELECT id,name,enabled,created_by,created_at,last_seen,last_ip,user_agent,pair_expires,show_services,"
                            "show_guards,token_hash IS NOT NULL paired FROM monitors WHERE id=?", (mid,)).fetchone()
        return dict(r) if r else None

    def list_monitors(self) -> list[dict]:
        return self._rows("SELECT id,name,enabled,created_by,created_at,last_seen,last_ip,user_agent,pair_expires,show_services,"
                          "show_guards,token_hash IS NOT NULL paired FROM monitors WHERE token_hash IS NOT NULL OR pair_expires > ? "
                          "ORDER BY id", (now_iso(),))

    def pair_monitor(self, pair_hash: str, token_hash: str, ip: str, ua: str) -> dict | None:
        """Il codice di abbinamento vale una volta sola e per pochi minuti."""
        with self.lock, self.db:
            r = self.db.execute("SELECT id FROM monitors WHERE pair_hash=? AND token_hash IS NULL AND pair_expires > ? "
                                "AND enabled=1", (pair_hash, now_iso())).fetchone()
            if not r:
                return None
            self.db.execute("UPDATE monitors SET token_hash=?, pair_hash=NULL, last_seen=?, last_ip=?, user_agent=? "
                            "WHERE id=?", (token_hash, now_iso(), ip, ua[:200], r[0]))
        return self.get_monitor(r[0])

    def monitor_by_token(self, token_hash: str, ip: str = "") -> dict | None:
        r = self.db.execute("SELECT id, name, last_seen, show_services, show_guards FROM monitors "
                            "WHERE token_hash=? AND enabled=1",
                            (token_hash,)).fetchone()
        if not r:
            return None
        d = dict(r)
        # l'ultimo collegamento si aggiorna al più ogni 5 minuti (niente scritture a ogni richiesta)
        if not d["last_seen"] or d["last_seen"] < (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat():
            with self.lock, self.db:
                self.db.execute("UPDATE monitors SET last_seen=?, last_ip=? WHERE id=?", (now_iso(), ip, d["id"]))
        return d

    def update_monitor(self, mid: int, **f) -> None:
        f = {k: v for k, v in f.items() if k in ("name", "enabled", "show_services", "show_guards")}
        if f:
            with self.lock, self.db:
                self.db.execute(f"UPDATE monitors SET {','.join(k + '=?' for k in f)} WHERE id=?", (*f.values(), mid))

    def delete_monitor(self, mid: int) -> None:
        with self.lock, self.db:
            self.db.execute("DELETE FROM monitors WHERE id=?", (mid,))

    # ------------------------------------------------------------------ ricevitori SIA IP e nodo di riserva
    @staticmethod
    def _rx_out(r) -> dict:
        d = dict(r)
        d.pop("token_hash", None)
        for k, default in (("tcp_ports", []), ("udp_ports", []), ("status", {})):
            try:
                d[k] = json.loads(d.get(k) or json.dumps(default))
            except (TypeError, ValueError):
                d[k] = default
        d["enabled"], d["local"] = bool(d["enabled"]), bool(d["local"])
        return d

    def list_receivers(self) -> list[dict]:
        return [self._rx_out(r) for r in self.db.execute(
            "SELECT * FROM receivers ORDER BY kind, CASE role WHEN 'primary' THEN 0 ELSE 1 END, id")]

    def get_receiver(self, rid: int) -> dict | None:
        r = self.db.execute("SELECT * FROM receivers WHERE id=?", (rid,)).fetchone()
        return self._rx_out(r) if r else None

    def receiver_by_token(self, token_hash: str) -> dict | None:
        r = self.db.execute("SELECT * FROM receivers WHERE token_hash=? AND enabled=1", (token_hash,)).fetchone()
        return self._rx_out(r) if r else None

    def save_receiver(self, data: dict, rid: int | None = None, token_hash: str | None = None) -> int:
        f = {}
        for k in ("name", "kind", "role", "host", "notes"):
            if k in data:
                f[k] = str(data[k]).strip()
        for k in ("tcp_ports", "udp_ports"):
            if k in data:
                f[k] = json.dumps([int(p) for p in data[k]])
        for k in ("enabled", "local"):
            if k in data:
                f[k] = 1 if data[k] else 0
        if token_hash:
            f["token_hash"] = token_hash
        f["updated_at"] = now_iso()
        with self.lock, self.db:
            if rid is None:
                f["created_at"] = f["updated_at"]
                return self.db.execute(f"INSERT INTO receivers ({','.join(f)}) VALUES ({','.join('?' * len(f))})",
                                       tuple(f.values())).lastrowid
            self.db.execute(f"UPDATE receivers SET {','.join(k + '=?' for k in f)} WHERE id=?", (*f.values(), rid))
            return rid

    def receiver_seen(self, rid: int, ip: str, status: dict | None = None) -> None:
        with self.lock, self.db:
            if status is None:
                self.db.execute("UPDATE receivers SET last_seen=?, last_ip=? WHERE id=?", (now_iso(), ip, rid))
            else:
                self.db.execute("UPDATE receivers SET last_seen=?, last_ip=?, status=? WHERE id=?",
                                (now_iso(), ip, json.dumps(status)[:200000], rid))

    def delete_receiver(self, rid: int) -> None:
        with self.lock, self.db:
            self.db.execute("DELETE FROM receivers WHERE id=?", (rid,))

    # ---- messaggi in arrivo dai ricevitori: niente doppioni
    def ingested(self, uid: str) -> bool:
        return self.db.execute("SELECT 1 FROM ingested WHERE uid=?", (uid,)).fetchone() is not None

    def ingest_key_recent(self, key: str, at: str, window_s: int = 600) -> bool:
        """True se lo stesso messaggio (stessa centrale, numero e contenuto) è già stato registrato, arrivato
        da un altro ricevitore, entro `window_s` secondi. Solo lettura: si registra con finish_ingest."""
        r = self.db.execute("SELECT at FROM ingest_keys WHERE key=?", (key,)).fetchone()
        if not r:
            return False
        try:
            a, b = datetime.fromisoformat(r[0]), datetime.fromisoformat(at)
        except ValueError:
            return False
        return abs((a - b).total_seconds()) <= window_s

    def finish_ingest(self, uid: str, event_ids: list[int], key: str | None = None, at: str | None = None,
                      handover: dict | None = None) -> None:
        """In un'unica transazione: messaggio consegnato (uid), contenuto già visto (key) e, sul nodo di riserva,
        copia da restituire al principale. Si chiama solo dopo aver salvato gli eventi."""
        ids = ",".join(map(str, event_ids))
        with self.lock, self.db:
            if key:
                self.db.execute("INSERT OR REPLACE INTO ingest_keys(key,at) VALUES(?,?)", (key, at or now_iso()))
            self.db.execute("INSERT OR IGNORE INTO ingested(uid,at,event_ids) VALUES(?,?,?)", (uid, now_iso(), ids))
            if handover is not None:
                self.db.execute("INSERT OR IGNORE INTO handover(uid,item,event_ids,created_at) VALUES(?,?,?,?)",
                                (uid, json.dumps(handover), ids, now_iso()))

    # ---- riserva: messaggi ricevuti mentre il principale era irraggiungibile

    def list_handover(self, limit: int = 200) -> list[dict]:
        out = []
        for r in self._rows("SELECT * FROM handover ORDER BY id LIMIT ?", (limit,)):
            r["item"] = json.loads(r["item"])
            r["event_ids"] = [int(x) for x in str(r["event_ids"] or "").split(",") if x]
            out.append(r)
        return out

    def count_handover(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM handover").fetchone()[0]

    def delete_handover(self, ids: list[int]) -> None:
        with self.lock, self.db:
            self.db.executemany("DELETE FROM handover WHERE id=?", [(i,) for i in ids])

    # ------------------------------------------------------------------ audit
    @staticmethod
    def _audit_hash(prev: str, at: str, user, ip, action, detail) -> str:
        return hashlib.sha256("\x1f".join(str(x or "") for x in (prev, at, user, ip, action, detail)).encode()).hexdigest()

    def audit(self, user: str, ip: str, action: str, detail: str = "") -> None:
        """Registro delle attività a catena di hash: ogni riga contiene l'impronta della precedente,
        quindi una riga modificata o tolta si scopre con verify_audit() (ISO 27001 A.8.15)."""
        at, detail = now_iso(), (detail or "")[:1000]
        with self.lock, self.db:
            r = self.db.execute("SELECT hash FROM audit WHERE hash IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()
            prev = r[0] if r else ""
            self.db.execute("INSERT INTO audit(at,user,ip,action,detail,prev_hash,hash) VALUES(?,?,?,?,?,?,?)",
                            (at, user, ip, action, detail, prev, self._audit_hash(prev, at, user, ip, action, detail)))

    def verify_audit(self) -> dict:
        """Controlla tutta la catena del registro attività."""
        n, prev, first, bad = 0, None, None, []
        for r in self.db.execute("SELECT id,at,user,ip,action,detail,prev_hash,hash FROM audit "
                                 "WHERE hash IS NOT NULL ORDER BY id"):
            n += 1
            first = first or r[0]
            if prev is not None and r[6] != prev:
                bad.append({"id": r[0], "why": "manca la riga precedente o è stata cambiata"})
            if self._audit_hash(r[6], r[1], r[2], r[3], r[4], r[5]) != r[7]:
                bad.append({"id": r[0], "why": "contenuto modificato"})
            prev = r[7]
            if len(bad) >= 50:
                break
        legacy = self.db.execute("SELECT COUNT(*) FROM audit WHERE hash IS NULL").fetchone()[0]
        return {"ok": not bad, "rows": n, "first_id": first, "last_hash": prev or "", "errors": bad,
                "unsigned_rows": legacy, "checked_at": now_iso()}

    def list_audit(self, limit: int = 500, user: str | None = None, since: str | None = None,
                   until: str | None = None, action: str | None = None) -> list[dict]:
        where, args = [], []
        for cond, val in (("user=?", user), ("at>=?", since), ("at<?", until), ("action=?", action)):
            if val:
                where.append(cond)
                args.append(val)
        q = "SELECT * FROM audit" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY id DESC LIMIT ?"
        return self._rows(q, (*args, limit))

    # ------------------------------------------------------------------ incidenti di sicurezza (NIS2)
    INCIDENT_FIELDS = ("title", "category", "severity", "status", "significant", "detected_at", "description",
                       "impact", "actions", "root_cause", "early_warning_at", "notification_at", "final_report_at",
                       "authority_ref", "source", "closed_at")

    def list_incidents(self, open_only: bool = False) -> list[dict]:
        q = "SELECT * FROM security_incidents"
        if open_only:
            q += " WHERE status != 'chiuso'"
        return self._rows(q + " ORDER BY CASE WHEN status='chiuso' THEN 1 ELSE 0 END, detected_at DESC")

    def get_incident(self, iid: int) -> dict | None:
        r = self.db.execute("SELECT * FROM security_incidents WHERE id=?", (iid,)).fetchone()
        return dict(r) if r else None

    def save_incident(self, data: dict, iid: int | None = None, by: str = "") -> int:
        f = {k: data[k] for k in self.INCIDENT_FIELDS if k in data}
        if "significant" in f:
            f["significant"] = 1 if f["significant"] else 0
        f["updated_at"] = now_iso()
        with self.lock, self.db:
            if iid is None:
                f.setdefault("detected_at", now_iso())
                f.update(created_by=by, created_at=f["updated_at"])
                return self.db.execute(f"INSERT INTO security_incidents ({','.join(f)}) VALUES "
                                       f"({','.join('?' * len(f))})", tuple(f.values())).lastrowid
            self.db.execute(f"UPDATE security_incidents SET {','.join(k + '=?' for k in f)} WHERE id=?",
                            (*f.values(), iid))
            return iid

    def open_incident_like(self, source: str, hours: int = 24) -> dict | None:
        """Segnalazione automatica già aperta per la stessa causa (niente doppioni)."""
        since = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(timespec="seconds")
        r = self.db.execute("SELECT * FROM security_incidents WHERE source=? AND status!='chiuso' AND detected_at>=? "
                            "ORDER BY id DESC LIMIT 1", (source, since)).fetchone()
        return dict(r) if r else None

    # ------------------------------------------------------------------ revisione degli accessi
    def access_review(self) -> list[dict]:
        groups = {g["id"]: g for g in self.list_groups()}
        out = []
        for u in self._rows("SELECT id,username,full_name,enabled,created_at,last_login,group_id,totp_enabled,"
                            "pw_changed_at FROM web_users ORDER BY username COLLATE NOCASE"):
            g = groups.get(u["group_id"]) or {}
            u["group"] = g.get("name", "")
            u["perms"] = g.get("perms", [])
            u["accounts"] = g.get("accounts", [])
            u["privileged"] = auth.is_privileged(u["perms"])
            u["require_2fa"] = bool(g.get("require_2fa"))
            u["sessions"] = self.db.execute("SELECT COUNT(*) FROM sessions WHERE user_id=? AND expires_at>?",
                                            (u["id"], now_iso())).fetchone()[0]
            out.append(u)
        return out

    def disable_inactive(self, days: int) -> list[str]:
        """Disattiva gli utenti che non entrano da `days` giorni (mai gli ultimi amministratori)."""
        if days <= 0:
            return []
        limit = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
        rows = self._rows("SELECT u.id, u.username, g.key FROM web_users u LEFT JOIN groups g ON g.id=u.group_id "
                          "WHERE u.enabled=1 AND COALESCE(u.last_login, u.created_at) < ?", (limit,))
        out = []
        for r in rows:
            if r["key"] == "admin" and self.count_admins() <= 1:
                continue
            self.update_user(r["id"], enabled=0)
            out.append(r["username"])
        return out

    # ------------------------------------------------------------------ impostazioni
    def get_settings(self) -> dict:
        out = {}
        for r in self.db.execute("SELECT key, value FROM settings"):
            try:
                out[r[0]] = json.loads(r[1])
            except (TypeError, json.JSONDecodeError):
                out[r[0]] = r[1]
        return out

    def set_settings(self, values: dict) -> None:
        with self.lock, self.db:
            for k, v in values.items():
                self.db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", (k, json.dumps(v)))

    # ------------------------------------------------------------------ backup, ripristino, manutenzione
    @staticmethod
    def free_name(d: Path, prefix: str = "siaip") -> Path:
        """Nome nuovo per un backup: mai sopra un file esistente (due backup nello stesso secondo)."""
        base = f"{prefix}-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
        name, n = d / f"{base}.db", 1
        while name.exists():
            n += 1
            name = d / f"{base}-{n}.db"
        return name

    def backup(self, folder: str, keep: int = 14, prefix: str = "siaip", protect: str | None = None) -> str:
        """Copia coerente del database (API di backup SQLite) e rotazione delle copie vecchie.
        `protect`: copia da non cancellare mai nella rotazione (quella che si sta per ripristinare)."""
        d = Path(folder)
        d.mkdir(parents=True, exist_ok=True)
        name = self.free_name(d, prefix)
        dst = sqlite3.connect(str(name))
        try:
            with self.lock:
                self.db.backup(dst)
        finally:
            dst.close()
        if prefix == "siaip":
            keep_safe = Path(protect).resolve() if protect else None
            files = sorted((f for f in d.glob("siaip-*.db") if f.resolve() != keep_safe),
                           key=lambda f: (f.stat().st_mtime, f.name))
            for old in files[:-keep]:
                old.unlink(missing_ok=True)
                Path(str(old) + ".json").unlink(missing_ok=True)
        return str(name)

    def snapshot(self, path: str) -> str:
        """Copia per il nodo di riserva: senza le sessioni di accesso (ognuno ha le sue)."""
        dst = sqlite3.connect(path)
        try:
            with self.lock:
                self.db.backup(dst)
            dst.execute("DELETE FROM sessions")
            dst.commit()
            dst.execute("VACUUM")
        finally:
            dst.close()
        return path

    @staticmethod
    def inspect(path: str) -> dict:
        """Indice di un file di backup: integrità, numero di eventi, clienti, utenti e periodo coperto."""
        info = {"ok": False, "error": "", "events": 0, "customers": 0, "users": 0, "first": None, "last": None,
                "sha256": ""}
        try:
            h = hashlib.sha256()
            with open(path, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
            info["sha256"] = h.hexdigest()           # impronta per accorgersi se il file viene alterato
        except OSError as e:
            info["error"] = str(e)
            return info
        try:
            con = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)
        except sqlite3.Error as e:
            info["error"] = str(e)
            return info
        try:
            res = con.execute("PRAGMA quick_check").fetchone()[0]
            if res != "ok":
                info["error"] = f"file danneggiato: {res}"
                return info
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not {"events", "customers", "web_users"} <= tables:
                info["error"] = "non è un database di Vegl-IO"
                return info
            info["events"], info["first"], info["last"] = con.execute(
                "SELECT COUNT(*), MIN(received_at), MAX(received_at) FROM events").fetchone()
            info["customers"] = con.execute("SELECT COUNT(*) FROM customers").fetchone()[0]
            info["users"] = con.execute("SELECT COUNT(*) FROM web_users").fetchone()[0]
            info["ok"] = True
        except sqlite3.Error as e:
            info["error"] = str(e)
        finally:
            con.close()
        return info

    def replace_from(self, path: str, keep_sessions: bool = True, require_empty_handover: bool = False) -> None:
        """Sostituisce il contenuto del database con quello di un altro file (ripristino di un backup o copia
        dal nodo principale) senza fermare il programma. Le sessioni di accesso di questo server restano."""
        info = self.inspect(path)
        if not info["ok"]:
            raise ValueError(info["error"] or "file non valido")
        src = sqlite3.connect(path)
        try:
            with self.lock:
                if require_empty_handover and self.count_handover():
                    raise ValueError("ci sono messaggi della riserva ancora da restituire")
                sessions = self._rows("SELECT * FROM sessions") if keep_sessions else []
                self.db.commit()
                src.backup(self.db)
                self._prepare()
                with self.db:
                    self.db.execute("DELETE FROM sessions")
                    users = {r[0] for r in self.db.execute("SELECT id FROM web_users")}
                    for s in sessions:
                        if s["user_id"] in users:
                            cols = ",".join(s)
                            self.db.execute(f"INSERT OR IGNORE INTO sessions ({cols}) VALUES ({','.join('?' * len(s))})",
                                            tuple(s.values()))
        finally:
            src.close()

    def maintenance(self, vacuum: bool = False) -> dict:
        """Controllo di integrità, ricostruzione degli indici e statistiche per le ricerche veloci."""
        t0 = datetime.now(timezone.utc)
        size0 = Path(self.path).stat().st_size if Path(self.path).exists() else 0
        with self.lock:
            check = self.db.execute("PRAGMA integrity_check").fetchone()[0]
            fk = len(self.db.execute("PRAGMA foreign_key_check").fetchall())
            self.db.execute("REINDEX")
            self.db.execute("ANALYZE")
            self.db.commit()
            if vacuum:
                self.db.execute("VACUUM")
            self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        size1 = Path(self.path).stat().st_size if Path(self.path).exists() else 0
        counts = {t: self.db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                  for t in ("events", "customers", "zones", "web_users", "audit", "event_media")}
        return {"integrity": check, "foreign_key_errors": fk, "vacuum": vacuum, "size_before": size0,
                "size_after": size1, "seconds": round((datetime.now(timezone.utc) - t0).total_seconds(), 2),
                "counts": counts}

    def stats(self) -> dict:
        return {"size": Path(self.path).stat().st_size if Path(self.path).exists() else 0,
                "events": self.db.execute("SELECT COUNT(*) FROM events").fetchone()[0],
                "last_event_id": self.db.execute("SELECT COALESCE(MAX(id),0) FROM events").fetchone()[0],
                "data_version": self.db.execute("PRAGMA data_version").fetchone()[0]}
