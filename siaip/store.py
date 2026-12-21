"""Archivio su SQLite: eventi e loro gestione, clienti, zone, rubrica, utenti, audit, impostazioni."""
from __future__ import annotations

import json
import re
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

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
]

CUSTOMER_FIELDS = ("account", "name", "address", "city", "phone", "email", "contacts",
                   "notes", "aes_key", "supervision_timeout", "procedure", "keyword",
                   "schedule", "schedule_grace", "check_open", "closed_days", "cameras")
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


def norm_num(n) -> str:
    """Numero zona/utente normalizzato: '007' -> '7'."""
    s = str(n or "").strip()
    return (s.lstrip("0") or "0") if s.isdigit() else s


class Store:
    def __init__(self, path: str):
        self.path = path
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(SCHEMA)
        self._migrate()
        self.db.commit()
        self.lock = threading.RLock()

    def _migrate(self):
        for table, col, decl in MIGRATIONS:
            cols = {r[1] for r in self.db.execute(f"PRAGMA table_info({table})")}
            if col not in cols:
                self.db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
                if (table, col) == ("events", "priority"):
                    for cat, p in PRIORITY.items():
                        self.db.execute("UPDATE events SET priority=? WHERE category=?", (p, cat))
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

    def list_events(self, limit: int = 200, before_id: int | None = None,
                    unacked_only: bool = False, account: str | None = None) -> list[dict]:
        q, a = "SELECT * FROM events WHERE 1=1", []
        if before_id:
            q += " AND id < ?"; a.append(before_id)
        if unacked_only:
            q += f" AND {PENDING_SQL}"
        if account:
            q += " AND account = ?"; a.append(account)
        q += " ORDER BY priority, id DESC" if unacked_only else " ORDER BY id DESC"
        q += " LIMIT ?"; a.append(limit)
        return self._rows(q, a)

    def search_events(self, date_from: str | None, date_to: str | None, account: str | None,
                      category: str | None, outcome: str | None, text: str | None,
                      limit: int = 5000) -> list[dict]:
        q, a = "SELECT * FROM events WHERE 1=1", []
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

    def close_event(self, eid: int | None, by: str, outcome: str, note: str = "") -> list[int]:
        """Chiude un evento (o tutti gli aperti se eid è None) con un esito."""
        ts = now_iso()
        label = OUTCOMES.get(outcome, outcome)
        with self.lock, self.db:
            if eid is None:
                ids = [r[0] for r in self.db.execute("SELECT id FROM events WHERE acked_at IS NULL")]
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

    def purge(self, keep_days: int) -> int:
        with self.lock, self.db:
            cur = self.db.execute(
                "DELETE FROM events WHERE received_at < strftime('%Y-%m-%dT%H:%M:%S', 'now', ?) "
                f"AND (acked_at IS NOT NULL OR category NOT IN {ATTENTION_SQL} OR in_test=1)",
                (f"-{int(keep_days)} days",))
            self.db.execute("DELETE FROM audit WHERE at < strftime('%Y-%m-%dT%H:%M:%S', 'now', ?)",
                            (f"-{int(keep_days)} days",))
            return cur.rowcount

    # ------------------------------------------------------------------ immagini degli eventi (email)
    def add_media(self, event_id: int, items: list[dict]) -> int:
        with self.lock, self.db:
            for m in items:
                self.db.execute("INSERT INTO event_media(event_id,name,mime,size,path,created_at) VALUES(?,?,?,?,?,?)",
                                (event_id, m["name"], m["mime"], m["size"], m["path"], now_iso()))
            n = self.db.execute("SELECT COUNT(*) FROM event_media WHERE event_id=?", (event_id,)).fetchone()[0]
            self.db.execute("UPDATE events SET media=? WHERE id=?", (n, event_id))
        return n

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
    def touch_account(self, account: str, remote: str) -> None:
        with self.lock, self.db:
            self.db.execute(
                "INSERT INTO accounts(account,last_seen,last_remote) VALUES(?,?,?) "
                "ON CONFLICT(account) DO UPDATE SET last_seen=excluded.last_seen, last_remote=excluded.last_remote",
                (account, now_iso(), remote))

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
        return [self.get_customer(c["id"]) for c in self.list_customers()]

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
        for k in ("address", "city", "phone", "email", "contacts", "notes", "aes_key", "procedure", "keyword",
                  "schedule", "closed_days", "cameras"):
            if k in f:
                f[k] = str(f[k] or "").strip()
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

    def hourly_counts(self, since_iso: str) -> list[dict]:
        """Eventi raggruppati per ora UTC (per i conteggi giornalieri in ora locale)."""
        return self._rows(
            f"SELECT substr(received_at,1,13) h, COUNT(*) n, SUM(category IN {ATTENTION_SQL}) a, "
            f"SUM(category IN {ATTENTION_SQL} AND acked_at IS NOT NULL) c, SUM(outcome='false') f "
            "FROM events WHERE received_at >= ? AND in_test=0 GROUP BY h", (since_iso,))

    def handled_since(self, since_iso: str) -> list[dict]:
        return self._rows(f"SELECT received_at, taken_at, acked_at, acked_by, outcome FROM events "
                          f"WHERE received_at >= ? AND in_test=0 AND category IN {ATTENTION_SQL}", (since_iso,))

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

    def dispatch_arrived(self, did: int, by: str) -> dict | None:
        with self.lock, self.db:
            cur = self.db.execute("UPDATE dispatches SET arrived_at=? WHERE id=? AND arrived_at IS NULL "
                                  "AND ended_at IS NULL", (now_iso(), did))
            d = self.get_dispatch(did)
            if cur.rowcount and d:
                self._note(d["event_id"], by, "dispatch", f"{d['patrol']} arrivata sul posto")
        return d

    def dispatch_end(self, did: int, by: str, report: str) -> dict | None:
        with self.lock, self.db:
            cur = self.db.execute("UPDATE dispatches SET ended_at=?, ended_by=?, report=? WHERE id=? AND ended_at IS NULL",
                                  (now_iso(), by, report, did))
            d = self.get_dispatch(did)
            if cur.rowcount and d:
                self._note(d["event_id"], by, "dispatch",
                           f"Intervento {d['patrol']} concluso" + (f": {report}" if report else ""))
        return d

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

    # ------------------------------------------------------------------ utenti web
    def count_users(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM web_users").fetchone()[0]

    def list_users(self) -> list[dict]:
        return self._rows("SELECT id,username,full_name,role,enabled,created_at,last_login "
                          "FROM web_users ORDER BY username COLLATE NOCASE")

    def get_user(self, uid: int | None = None, username: str | None = None) -> dict | None:
        if uid is not None:
            r = self.db.execute("SELECT * FROM web_users WHERE id=?", (uid,)).fetchone()
        else:
            r = self.db.execute("SELECT * FROM web_users WHERE username=?", (username,)).fetchone()
        return dict(r) if r else None

    def create_user(self, username: str, pw_hash: str, role: str, full_name: str = "") -> int:
        with self.lock, self.db:
            return self.db.execute(
                "INSERT INTO web_users(username,full_name,pw_hash,role,created_at) VALUES(?,?,?,?,?)",
                (username.strip(), full_name.strip(), pw_hash, role, now_iso())).lastrowid

    def update_user(self, uid: int, **f) -> None:
        f = {k: v for k, v in f.items() if k in ("full_name", "pw_hash", "role", "enabled", "last_login")}
        if not f:
            return
        with self.lock, self.db:
            self.db.execute(f"UPDATE web_users SET {','.join(k + '=?' for k in f)} WHERE id=?", (*f.values(), uid))
            if "pw_hash" in f or f.get("enabled") == 0:
                self.db.execute("DELETE FROM sessions WHERE user_id=?", (uid,))

    def delete_user(self, uid: int) -> None:
        with self.lock, self.db:
            self.db.execute("DELETE FROM web_users WHERE id=?", (uid,))

    def count_admins(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM web_users WHERE role='admin' AND enabled=1").fetchone()[0]

    # ------------------------------------------------------------------ sessioni
    def add_session(self, token_hash: str, user_id: int, days: int, remote: str) -> None:
        exp = (datetime.now(timezone.utc) + timedelta(days=days)).isoformat(timespec="seconds")
        with self.lock, self.db:
            self.db.execute("DELETE FROM sessions WHERE expires_at < ?", (now_iso(),))
            self.db.execute("INSERT INTO sessions VALUES(?,?,?,?,?)", (token_hash, user_id, now_iso(), exp, remote))

    def session_user(self, token_hash: str) -> dict | None:
        r = self.db.execute(
            "SELECT u.* FROM sessions s JOIN web_users u ON u.id=s.user_id "
            "WHERE s.token_hash=? AND s.expires_at > ? AND u.enabled=1", (token_hash, now_iso())).fetchone()
        return dict(r) if r else None

    def delete_session(self, token_hash: str) -> None:
        with self.lock, self.db:
            self.db.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash,))

    # ------------------------------------------------------------------ audit
    def audit(self, user: str, ip: str, action: str, detail: str = "") -> None:
        with self.lock, self.db:
            self.db.execute("INSERT INTO audit(at,user,ip,action,detail) VALUES(?,?,?,?,?)",
                            (now_iso(), user, ip, action, detail[:1000]))

    def list_audit(self, limit: int = 500, user: str | None = None) -> list[dict]:
        if user:
            return self._rows("SELECT * FROM audit WHERE user=? ORDER BY id DESC LIMIT ?", (user, limit))
        return self._rows("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,))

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

    # ------------------------------------------------------------------ backup
    def backup(self, folder: str, keep: int = 14) -> str:
        """Copia coerente del database (API di backup SQLite) e rotazione delle copie vecchie."""
        d = Path(folder)
        d.mkdir(parents=True, exist_ok=True)
        name = d / f"siaip-{datetime.now().strftime('%Y%m%d-%H%M%S')}.db"
        dst = sqlite3.connect(str(name))
        with self.lock:
            self.db.backup(dst)
        dst.close()
        files = sorted(d.glob("siaip-*.db"))
        for old in files[:-keep]:
            old.unlink(missing_ok=True)
        return str(name)
