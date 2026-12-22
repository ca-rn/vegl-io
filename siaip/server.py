"""
Vegl-IO: centrale operativa (interfaccia web, archivio, notifiche) che riceve gli allarmi dai ricevitori SIA IP.

Avvio:  python3 -m siaip.server -c config.toml
I ricevitori SIA DC-09 sono processi separati (python -m siaip.receiver) che consegnano i messaggi qui;
con [receiver] mode = "integrato" il ricevitore gira invece dentro la centrale, come nelle prime versioni.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import binascii
import csv
import functools
import gzip
import hashlib
import hmac
import io
import ipaddress
import json
import logging
import mimetypes
import os
import re
import secrets
import shutil
import signal
import sqlite3
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from datetime import time as dtime
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from aiohttp import WSMsgType, web

try:
    import tomllib                      # Python 3.11+
except ModuleNotFoundError:
    import tomli as tomllib             # Python 3.10: pacchetto python3-tomli

from . import __version__, auth, codes, geocode, notify, report, rounds, schedule, smtp, webpush
from . import receiver as rxmod
from .replica import Replica
from .store import ATTENTION, OUTCOMES, Store, coord, distance_m, norm_num, now_iso
from .store import parse_ts as store_parse_ts

log = logging.getLogger("siaip")
mimetypes.add_type("application/manifest+json", ".webmanifest")
STATIC = Path(__file__).parent / "static"
COOKIE = "siaip_session"
MONITOR_COOKIE = "siaip_monitor"
# modifiche dopo le quali le connessioni in tempo reale già aperte vanno ricontrollate
REVALIDATE_PATHS = ("/api/logout", "/api/me/", "/api/users", "/api/groups", "/api/monitors", "/api/restore",
                    "/api/backups")
ACCOUNT_RE = re.compile(r"^[0-9A-F]{1,16}$")
GUARD_API = 4                         # versione delle funzioni per l'app delle guardie (l'app la controlla)
SYSTEM_ACCOUNT = "SISTEMA"            # eventi della centrale stessa: ricevitori, nodo di riserva
ZONE_TYPES = ("", "furto", "perimetrale", "volumetrica", "24h", "incendio", "gas", "allagamento",
              "panico", "tecnica", "manomissione", "altro")
PARTIAL_CODES = {"CG", "NL"}
BACKUP_RE = re.compile(r"^siaip-\d{8}-\d{6}(-\d{1,3})?\.db$")
USER_KEY = web.RequestKey("user", dict) if hasattr(web, "RequestKey") else "user"
RX_KEY = web.RequestKey("rx", dict) if hasattr(web, "RequestKey") else "rx"
LOCAL_RX = {"id": None, "name": "integrato", "kind": "receiver", "role": "primary"}


# --------------------------------------------------------------------------- config
class Config:
    def __init__(self, path: str):
        with open(path, "rb") as f:
            c = tomllib.load(f)
        r, w, s = c.get("receiver", {}), c.get("web", {}), c.get("storage", {})
        # ricevitore: "separato" (processo/container a parte, consigliato) oppure "integrato" nella centrale
        mode = str(r.get("mode", "separato")).lower()
        self.rx_mode = "integrato" if mode in ("integrato", "embedded", "interno") else "separato"
        # host/porte qui servono solo per creare il primo ricevitore: poi si cambiano da Gestione → Ricevitori
        self.rx_host = r.get("host", "0.0.0.0")
        self.rx_port = int(r.get("port", 10001))
        self.rx_tcp = bool(r.get("tcp", True))
        self.rx_udp = bool(r.get("udp", True))
        self.accept_unknown = r.get("unknown_accounts", "accept") == "accept"
        self.max_skew = int(r.get("max_time_skew", 0))
        self.max_conn_per_ip = int(r.get("max_connections_per_ip", 10))
        self.rx_offline_after = int(r.get("offline_after", 90))
        self.web_host = w.get("host", "0.0.0.0")
        self.web_port = int(w.get("port", 8080))
        # indirizzi/reti che vedono il sinottico senza login (es. il Raspberry col monitor)
        self.trusted = [ipaddress.ip_network(n, strict=False) for n in w.get("trusted", [])]
        # vecchia chiave del monitor (/sinottico?k=CHIAVE): ogni browser che la usa diventa un monitor registrato,
        # visibile e revocabile in Gestione → Monitor. Meglio l'abbinamento con link monouso.
        mk = str(w.get("monitor_key", "")).strip()
        self.monitor_key = mk if len(mk) >= 24 else ""
        # reverse proxy HTTPS (es. Caddy sullo stesso server): da questi indirizzi si accetta X-Forwarded-For
        self.trusted_proxies = [ipaddress.ip_network(n, strict=False)
                                for n in w.get("trusted_proxies", ["127.0.0.1", "::1"])]
        self.session_days = int(w.get("session_days", 7))
        self.secure_cookie = bool(w.get("secure_cookie", False))   # true se servito in HTTPS
        self.supervision = int(w.get("supervision_timeout", 0))
        # ricevitore SMTP per allarmi e foto via email (telecamere, NVR, centrali)
        m = c.get("smtp", {})
        self.smtp_enabled = bool(m.get("enabled", False))
        self.smtp_host = m.get("host", "0.0.0.0")
        self.smtp_ports = [int(p) for p in m.get("ports", [25, 587])]
        self.smtp_tls_ports = [int(p) for p in m.get("tls_ports", [465])]
        self.smtp_hostname = str(m.get("hostname", "")).strip()
        self.smtp_cert = str(m.get("cert", "")).strip()
        self.smtp_key = str(m.get("key", "")).strip()
        self.smtp_max_bytes = int(m.get("max_mb", 25)) << 20
        self.smtp_allow_plain_auth = bool(m.get("allow_plain_auth", True))
        base = Path(path).resolve().parent
        self.db = str((base / s.get("db", "siaip.db")).resolve())
        self.backup_dir = str(Path(self.db).parent / "backups")
        self.keep_days = int(s.get("keep_days", 365))
        # chiave del ricevitore installato insieme alla centrale (letta dal container veglio-rx)
        self.rx_token_file = str(Path(self.db).parent / "rx" / "token")
        # nodo di riserva: se c'è [replica] primary, questo server copia il principale e subentra se cade
        rp = c.get("replica", {})
        self.replica_url = str(rp.get("primary", "")).strip()
        self.replica_token = str(rp.get("token", "")).strip()
        self.replica_interval = int(rp.get("interval", 300))
        self.replica_takeover = int(rp.get("takeover_after", 90))
        self.replica_verify_tls = bool(rp.get("verify_tls", True))
        # i blocchi [[account]] vengono importati come clienti solo al primo avvio
        self.import_accounts = c.get("account", [])


class SafeCsv:
    """CSV per Excel con «;». Il testo che arriva da fuori (nomi impianti, descrizioni, note, nomi utente)
    se inizia con = + - @ verrebbe preso da Excel per una formula: gli si antepone un apostrofo."""

    RISKY = ("=", "+", "-", "@", "\t", "\r")

    def __init__(self, buf):
        self.w = csv.writer(buf, delimiter=";")

    @classmethod
    def cell(cls, v):
        if isinstance(v, str) and v.startswith(cls.RISKY):
            return "'" + v
        return v

    def writerow(self, row):
        self.w.writerow([self.cell(v) for v in row])


def parse_iso(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        d = datetime.fromisoformat(s)
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return None


ip_of = rxmod.ip_of
Guard = rxmod.Guard          # compatibilità


# --------------------------------------------------------------------------- core
class Centrale:
    def __init__(self, cfg: Config, store: Store):
        self.cfg, self.store = cfg, store
        self.clients: dict[web.WebSocketResponse, dict] = {}   # pagine degli operatori -> chi è collegato
        self.watchers: set[web.WebSocketResponse] = set()     # sinottici in sola visione
        self.watcher_tokens: dict[web.WebSocketResponse, str | None] = {}   # sinottico -> chiave del monitor
        self.tz = timezone.utc
        self.offline: set[str] = set()
        self.rx_offline: set[int] = set()
        self.unban_queue: dict[int, list[str]] = {}
        self.customers: dict[str, dict] = {}
        self.settings: dict = {}
        self.tasks: set[asyncio.Task] = set()
        self.started = now_iso()
        self.started_mono = time.monotonic()
        self._acc_pending = False
        self.replica: Replica | None = None
        self.geocoder = geocode.Geocoder()
        self.geo_wake = asyncio.Event()        # svegliato quando un indirizzo cambia
        self._auto_reported: set[int] = set()
        # ricevitore "integrato" (e per le prove): stessa logica del ricevitore separato, consegna diretta
        self.local = rxmod.FrameHandler(self._local_sink, self._local_seen)
        self.guard = self.local.guard
        self.listeners = rxmod.Listeners(self.local)
        self._load_vapid()
        self.reload_settings()
        self.reload_customers()
        self.smtp = smtp.SMTPReceiver(self, cfg)

    def _load_vapid(self):
        stored = self.store.get_settings()
        try:
            self.vapid = webpush.Vapid(stored.get("vapid_private") or None)
        except (ValueError, TypeError):
            self.vapid = webpush.Vapid()
        if stored.get("vapid_private") != self.vapid.pem():
            self.store.set_settings({"vapid_private": self.vapid.pem()})

    # ---- stato in memoria
    def reload_customers(self):
        out = {}
        for c in self.store.all_customers_full():
            try:
                key = rxmod.dc09.parse_key(c["aes_key"])
            except ValueError:
                log.error("chiave AES non valida per il cliente %s: ignorata", c["account"])
                key = None
            out[c["account"]] = {
                "id": c["id"], "name": c["name"], "key": key,
                "address": c["address"], "city": c["city"],
                "zones": {z["number"]: z["name"] for z in c["zones"]},
                "zone_area": {z["number"]: z["area"] for z in c["zones"] if z["area"]},
                "partitions": {p["number"]: p["name"] for p in c["partitions"]},
                "users": {u["number"]: u["name"] for u in c["users"]},
                "supervision": c["supervision_timeout"] or self.cfg.supervision,
                "test_until": parse_iso(c.get("test_until")),
                "arm_state": c.get("arm_state") or "",
                "arm_detail": c.get("arm_detail") or "",
                "arm_changed_at": c.get("arm_changed_at"),
                "schedule": schedule.parse(c.get("schedule")),
                "closed": schedule.parse_closed(c.get("closed_days")),
                "grace": c["schedule_grace"] if c.get("schedule_grace") is not None else 30,
                "check_open": bool(c.get("check_open")),
            }
        self.customers = out
        self._configure_local()

    def reload_settings(self):
        stored = self.store.get_settings()
        self.settings = notify.settings_with_defaults(stored)
        if "accept_unknown" not in stored:          # finché non si cambia dalla pagina vale il config.toml
            self.settings["accept_unknown"] = self.cfg.accept_unknown
        try:
            self.tz = ZoneInfo(self.settings.get("timezone") or "Europe/Rome")
        except (ZoneInfoNotFoundError, ValueError):
            log.error("fuso orario %r non disponibile: uso UTC", self.settings.get("timezone"))
            self.tz = timezone.utc
        self._configure_local()       # regole e chiavi nuove anche al ricevitore integrato

    def after_restore(self):
        """Dopo un ripristino o la copia dal nodo principale: si ricarica tutto e le pagine si aggiornano."""
        self._load_vapid()
        self.reload_settings()
        self.reload_customers()
        self.broadcast({"type": "reload"})

    def now_local(self) -> datetime:
        return datetime.now(self.tz)

    @staticmethod
    def now_utc_iso() -> str:
        return now_iso()

    @property
    def writable(self) -> bool:
        """Falso sul nodo di riserva finché il principale funziona (sola lettura)."""
        return self.replica is None or self.replica.writable

    def node_info(self) -> dict:
        if self.replica:
            return {**self.replica.info(), "writable": self.writable, "version": __version__}
        reps = [{"name": r["name"], "last_seen": r["last_seen"], "enabled": r["enabled"]}
                for r in self.store.list_receivers() if r["kind"] == "replica"]
        return {"enabled": bool(reps), "role": "primary", "state": "active", "writable": True,
                "replicas": reps, "version": __version__}

    def presence_info(self) -> list[dict]:
        # solo chi lavora in sala: le guardie collegate dall'app non sono «operatori presenti»
        seen = {u["username"]: {"username": u["username"], "full_name": u["full_name"]} for u in self.clients.values()
                if not ("guard" in u.get("perms", ()) and "events.view" not in u.get("perms", ()))}
        return sorted(seen.values(), key=lambda u: u["username"].lower())

    def push_presence(self):
        self.broadcast({"type": "presence", "operators": self.presence_info()})

    def keys(self) -> dict[str, bytes | None]:
        return {k: v["key"] for k, v in self.customers.items()}

    def in_test(self, account: str) -> bool:
        c = self.customers.get(account)
        return bool(c and c["test_until"] and c["test_until"] > datetime.now(timezone.utc))

    def spawn(self, coro):
        t = asyncio.ensure_future(coro)
        self.tasks.add(t)
        t.add_done_callback(self.tasks.discard)

    # ---- posizione degli impianti calcolata dall'indirizzo
    async def geocode_loop(self):
        """In sottofondo: all'avvio, quando un indirizzo cambia e poi ogni ora. Ogni indirizzo si cerca una volta."""
        self.geo_wake.set()
        while True:
            try:
                await asyncio.wait_for(self.geo_wake.wait(), 3600)
            except asyncio.TimeoutError:
                pass
            self.geo_wake.clear()
            try:
                await self.geocode_pending()
            except Exception:
                log.exception("calcolo delle posizioni degli impianti non riuscito")

    async def geocode_pending(self, limit: int = 100) -> int:
        url = str(self.settings.get("geocoder_url") or "")
        if not url or not self.writable:         # la riserva in attesa non scrive
            return 0
        n = 0
        for c in self.store.customers_to_geocode(geocode.address_key)[:limit]:
            key = geocode.address_key(c["address"], c["city"])
            try:
                found = await self.geocoder.lookup(url, c["address"], c["city"],
                                                   str(self.settings.get("geocoder_country") or ""))
            except geocode.GeoError as e:
                log.warning("posizione di %s non calcolata: %s (riprovo più tardi)", c["account"], e)
                break
            if self.store.set_customer_geo(c["id"], key, geocode.address_key, found):
                n += 1
                self.store.audit("sistema", "-", "posizione_impianto",
                                 f"{c['account']}: calcolata dall'indirizzo" + (" (approssimata)" if found["approx"] else ""))
            elif found is None:
                log.info("posizione di %s: indirizzo non trovato dal servizio", c["account"])
        if n:
            self.reload_customers()
            self.broadcast({"type": "customers"})
        return n

    # ---- rapporto d'intervento al cliente
    REPORT_LABEL = {"email": "email", "sms": "SMS", "whatsapp": "WhatsApp"}

    def report_channels(self) -> dict:
        s = self.settings
        return {"email": bool(s.get("smtp_host")), "sms": report.twilio_ready(s, "sms"),
                "whatsapp": report.twilio_ready(s, "whatsapp")}

    def report_draft(self, ev: dict, cust: dict, with_note: bool = True) -> dict:
        """La nota di chiusura è scritta per la sala: entra solo nella bozza che l'operatore rivede."""
        return report.build(ev, cust, self.store.list_dispatches(event_id=ev["id"]),
                            OUTCOMES.get(ev.get("outcome"), ev.get("outcome") or ""),
                            self.store.close_note(ev["id"]) if with_note else "", notify.brand(self.settings),
                            self.tz)

    async def send_customer_report(self, ev: dict, items: list[tuple[str, str]], subject: str, text: str,
                                   short: str, attachments: list, by: str, auto: bool = False) -> list[dict]:
        """Manda il rapporto a ogni destinatario e scrive l'esito, uno per uno, nel registro e nella cronologia."""
        avail = self.report_channels()
        rows = []
        for channel, to in items:
            if not avail.get(channel):
                err = "canale non configurato nelle impostazioni"
            elif channel == "email":
                errs = await notify.send_email(self.settings, subject, text, to=to, attachments=attachments)
                err = "; ".join(errs).removeprefix("Email: ") if errs else None
            else:
                err = await report.send_twilio(self.settings, channel, to, short if channel == "sms" else text)
            rows.append(self.store.add_customer_report(ev["id"], ev["account"], by, channel, to, err is None,
                                                       err or "", auto))
        ok = [f"{self.REPORT_LABEL[r['channel']]} a {r['recipient']}" for r in rows if r["ok"]]
        ko = [f"{self.REPORT_LABEL[r['channel']]} a {r['recipient']} ({r['error']})" for r in rows if not r["ok"]]
        if rows:
            line = ("Rapporto inviato al cliente" + (" in automatico" if auto else "") + ": " + ", ".join(ok)) if ok else ""
            if ko:
                line += ("; " if line else "Rapporto al cliente ") + "NON inviato: " + ", ".join(ko)
            n = self.store.add_note(ev["id"], by, line[:2000])
            self.broadcast({"type": "note", "note": n, "account": ev["account"]})
        return rows

    def maybe_auto_report(self, eid: int):
        """Rapporto automatico (se acceso nella scheda del cliente): quando un allarme con un intervento concluso
        viene chiuso. Una volta sola per allarme, mai per impianti in prova o chiusure in blocco."""
        ev = self.store.get_event(eid)
        if (not ev or not ev.get("acked_at") or ev.get("in_test") or ev.get("outcome") in ("bulk", "test")
                or not self.writable or eid in self._auto_reported or self.store.has_auto_report(eid)):
            return
        cust = self.store.customer_by_account(ev["account"])
        if not cust or not cust.get("report_auto"):
            return
        disp = self.store.list_dispatches(event_id=eid)
        if not disp or any(not d.get("ended_at") for d in disp):
            return
        to = report.recipients(cust, str(self.settings.get("phone_prefix") or "+39"))
        avail = self.report_channels()
        items = [(ch, t) for ch in ("email", "sms", "whatsapp") if avail[ch] for t in to[ch]]
        if not items:
            return
        self._auto_reported.add(eid)
        draft = self.report_draft(ev, cust, with_note=False)      # nessuno lo rivede: niente note interne
        self.spawn(self.send_customer_report(ev, items, draft["subject"], draft["text"], draft["short"], [],
                                             "automatico", auto=True))

    # ---- configurazione dei ricevitori
    def local_row(self) -> dict | None:
        return next((r for r in self.store.list_receivers() if r["local"] and r["kind"] == "receiver"), None)

    def rx_config(self, r: dict | None) -> tuple[dict, str]:
        """Configurazione inviata a un ricevitore: porte, regole e chiavi AES degli account registrati."""
        cfg = {
            "host": (r or {}).get("host") or self.cfg.rx_host,
            "tcp_ports": (r or {}).get("tcp_ports", [self.cfg.rx_port] if self.cfg.rx_tcp else []),
            "udp_ports": (r or {}).get("udp_ports", [self.cfg.rx_port] if self.cfg.rx_udp else []),
            "accept_unknown": bool(self.settings.get("accept_unknown", True)),
            "ban_enabled": bool(self.settings.get("ban_enabled", True)),
            "max_skew": self.cfg.max_skew, "max_conn_per_ip": self.cfg.max_conn_per_ip,
            "keys": {acc: (c["key"].hex().upper() if c["key"] else "") for acc, c in self.customers.items()},
        }
        return cfg, hashlib.sha256(json.dumps(cfg, sort_keys=True).encode()).hexdigest()[:32]

    def _configure_local(self):
        cfg, _ = self.rx_config(self.local_row())
        self.local.configure(cfg)

    async def apply_local_ports(self):
        """Ricevitore integrato: porte prese dalla riga del ricevitore locale (si cambiano dalla pagina)."""
        if self.cfg.rx_mode != "integrato":
            return
        r = self.local_row()
        if r and not r["enabled"]:
            await self.listeners.close()
            return
        cfg = self.local.cfg
        await self.listeners.apply(cfg["host"], cfg["tcp_ports"], cfg["udp_ports"])

    def local_status(self) -> dict:
        g = self.local.guard
        return {"version": __version__, "node": "integrato", "started": self.started,
                "listening": self.listeners.listening, "errors": self.listeners.errors, "queue": 0, "oldest": None,
                "frames_ok": g.frames_ok, "frames_bad": g.frames_bad, "connections": sum(g.connections.values()),
                "sources": g.snapshot(200), "active_url": "interno"}

    # ---- messaggi dal ricevitore integrato
    def handle_frame(self, text: str, remote: str) -> bytes:
        return self.local.handle(text, remote)

    def _local_sink(self, item: dict):
        item["uid"] = "local-" + secrets.token_hex(8)
        if not self.ingest([item], None):          # non salvato: il ricevitore integrato risponde NAK
            raise RuntimeError("messaggio non salvato nella centrale")

    def _local_seen(self, account: str, remote: str, at: str):
        self.ingest_seen({account: [at, remote]})

    # ---- messaggi dai ricevitori
    def ingest_seen(self, seen: dict):
        if not isinstance(seen, dict):
            return
        for acc, v in list(seen.items())[:5000]:
            acc = str(acc).upper()
            if not ACCOUNT_RE.match(acc) or not isinstance(v, (list, tuple)) or len(v) != 2:
                continue
            at = parse_iso(str(v[0]))
            if not at:
                continue
            self.touch(acc, str(v[1])[:80], self._clamp(at))
        self.schedule_accounts()

    @staticmethod
    def _clamp(at: datetime) -> str:
        """Orario di ricezione dichiarato dal ricevitore, mai nel futuro."""
        now = datetime.now(timezone.utc)
        return (at if at <= now else now).isoformat(timespec="seconds")

    def touch(self, account: str, remote: str, at: str):
        self.store.touch_account(account, remote, at)
        if account in self.offline:
            last = self.store.accounts_seen().get(account, {}).get("last_seen")
            c = self.customers.get(account)
            timeout = c["supervision"] if c else self.cfg.supervision
            age = (datetime.now(timezone.utc) - parse_iso(last)).total_seconds() if parse_iso(last) else None
            if not timeout or (age is not None and age <= timeout):
                self.offline.discard(account)
                self._synthetic(account, "SUPR", "Comunicazione centrale ripristinata", "restore")

    def ingest(self, items: list, src: dict | None) -> list[str]:
        """Messaggi consegnati da un ricevitore (o restituiti dalla riserva). Ogni messaggio ha un uid: se arriva
        due volte (consegna ripetuta) o da due ricevitori (doppio percorso della centrale) si registra una volta."""
        accepted: list[str] = []
        rx_name = (src or LOCAL_RX)["name"]
        for it in items if isinstance(items, list) else []:
            if not isinstance(it, dict):
                continue
            uid = str(it.get("uid") or "")[:100]
            acc = str(it.get("account") or "").strip().upper()[:16]
            if not uid:
                continue
            if not ACCOUNT_RE.match(acc) or self.store.ingested(uid):
                accepted.append(uid)
                continue
            at = self._clamp(parse_iso(str(it.get("received_at") or "")) or datetime.now(timezone.utc))
            remote = str(it.get("remote") or "")[:80]
            msg_id = str(it.get("msg_id") or "")
            ids: list[int] = []
            key = None
            handover = None
            try:
                self.touch(acc, remote, at)
                if msg_id in ("SIA-DCS", "ADM-CID"):
                    ext = [str(x)[:500] for x in (it.get("extended") or [])][:20]
                    key = hashlib.sha1(
                        f"{acc}|{msg_id}|{it.get('seq')}|{it.get('data')}|{'|'.join(ext)}".encode()).hexdigest()
                    if self.store.ingest_key_recent(key, at):
                        log.info("messaggio %s seq %s già ricevuto da un altro ricevitore (%s): ignorato",
                                 acc, it.get("seq"), rx_name)
                        key = None
                    else:
                        ids = self.process_item(it, acc, at, remote, rx_name, ext, from_replica=bool(
                            src and src.get("kind") == "replica"))
                if ids and self.replica is not None and it.get("via") != "riserva":
                    handover = {k: v for k, v in it.items() if k != "handled"}
                # "già ricevuto" si registra solo insieme agli eventi salvati: se il salvataggio fallisce il
                # messaggio resta nella coda del ricevitore e al nuovo tentativo viene elaborato davvero
                self.store.finish_ingest(uid, ids, key=key, at=at, handover=handover)
            except Exception:          # noqa: BLE001 - un messaggio che non si salva non blocca gli altri
                log.exception("messaggio %s di %s non salvato: resta in coda al ricevitore %s", uid, acc, rx_name)
                continue
            if handover is not None:
                self.replica.kick.set()
            accepted.append(uid)
        if accepted:
            self.schedule_accounts()
        return accepted

    MAX_EVENTS_PER_MESSAGE = 64      # un messaggio SIA ne porta pochi: oltre è un messaggio costruito ad arte

    def process_item(self, it: dict, acc: str, at: str, remote: str, rx_name: str, ext: list[str],
                     from_replica: bool = False) -> list[int]:
        cust = self.customers.get(acc)
        msg_id = str(it.get("msg_id"))
        ids = []
        evs = codes.decode(msg_id, str(it.get("data") or "")[:2000], ext)
        if len(evs) > self.MAX_EVENTS_PER_MESSAGE:
            log.warning("messaggio di %s con %d eventi: registro solo i primi %d", acc, len(evs),
                        self.MAX_EVENTS_PER_MESSAGE)
            evs = evs[:self.MAX_EVENTS_PER_MESSAGE]
        for ev in evs:
            ids.append(self._save(acc, ev, cust, panel_time=it.get("panel_time"), protocol=msg_id,
                                  seq=str(it.get("seq") or "")[:8], remote=remote, raw=str(it.get("raw") or "")[:4000],
                                  received_at=at, rx=rx_name))
        # la gestione già fatta (presa in carico, chiusura) arriva solo dal nodo di riserva, mai da un ricevitore
        handled = it.get("handled") if from_replica else None
        if isinstance(handled, list) and handled:
            for eid, h in zip(ids, handled):
                if isinstance(h, dict):
                    self.apply_handling(eid, h, rx_name)
        return ids

    def handling_of(self, eid: int) -> dict:
        """Gestione di un allarme (presa in carico, chiusura, note) da restituire al nodo principale."""
        e = self.store.get_event(eid) or {}
        return {k: e.get(k) for k in ("taken_at", "taken_by", "acked_at", "acked_by", "outcome")} | {
            "notes": [{k: n[k] for k in ("at", "user", "kind", "text")} for n in self.store.notes(eid)]}

    def apply_handling(self, eid: int, h: dict, via: str):
        st = self.store
        with st.lock, st.db:
            for n in (h.get("notes") or [])[:200]:
                if isinstance(n, dict):
                    st.db.execute("INSERT INTO event_notes(event_id,at,user,kind,text) VALUES(?,?,?,?,?)",
                                  (eid, str(n.get("at") or now_iso()), str(n.get("user") or "?")[:64],
                                   str(n.get("kind") or "note")[:20], str(n.get("text") or "")[:2000]))
            if h.get("taken_at"):
                st.db.execute("UPDATE events SET taken_at=?, taken_by=? WHERE id=? AND taken_at IS NULL",
                              (str(h["taken_at"]), str(h.get("taken_by") or "")[:64], eid))
            if h.get("acked_at") and h.get("outcome") in OUTCOMES:
                st.db.execute("UPDATE events SET acked_at=?, acked_by=?, outcome=? WHERE id=? AND acked_at IS NULL",
                              (str(h["acked_at"]), str(h.get("acked_by") or "")[:64], h["outcome"], eid))
            if h.get("taken_at") or h.get("acked_at") or h.get("notes"):
                st.db.execute("INSERT INTO event_notes(event_id,at,user,kind,text) VALUES(?,?,?,?,?)",
                              (eid, now_iso(), "sistema", "note", "Gestito sul nodo di riserva durante il guasto"))
        row = st.get_event(eid)
        if row:
            self.broadcast({"type": "update", "events": [row]})

    def _save(self, account: str, ev: codes.Event, cust: dict | None, *, panel_time, protocol: str, seq: str,
              remote: str, raw: str, received_at: str, rx: str) -> int:
        zone, user = norm_num(ev.zone), norm_num(ev.user)
        zones = cust["zones"] if cust else {}
        users = cust["users"] if cust else {}
        user_txt = f"{user} · {users[user]}" if user in users else user
        # partizione: quella indicata dalla centrale, altrimenti quella a cui è assegnata la zona
        area = norm_num(ev.area) if ev.area and norm_num(ev.area) != "0" else ""
        if not area and zone and cust:
            area = cust["zone_area"].get(zone, "")
        area_name = cust["partitions"].get(area, "") if cust and area else ""
        row = self.store.add_event(
            received_at=received_at, panel_time=panel_time if isinstance(panel_time, str) else None,
            account=account, site=cust["name"] if cust else f"Account {account} (non registrato)",
            protocol=protocol, seq=seq,
            code=ev.code, description=ev.description, category=ev.category,
            area=area, area_name=area_name, zone=zone, zone_name=zones.get(zone, ""),
            user=user_txt, text=ev.text, remote=remote, raw=raw, rx=rx,
            in_test=1 if self.in_test(account) else 0,
        )
        # da qui l'allarme è salvato: un errore negli effetti successivi (stato inserito, notifiche, schermate)
        # non deve far rifiutare il messaggio, altrimenti la ritrasmissione lo salverebbe una seconda volta
        try:
            self._after_save(row, account, ev, cust, zone, area, area_name, user_txt, received_at, rx)
        except Exception:                   # noqa: BLE001
            log.exception("allarme %s salvato, ma il suo aggiornamento non è riuscito", row["id"])
        return row["id"]

    def _after_save(self, row: dict, account: str, ev: codes.Event, cust: dict | None, zone: str, area: str,
                    area_name: str, user_txt: str, received_at: str, rx: str) -> None:
        late = (datetime.now(timezone.utc) - parse_iso(received_at)).total_seconds() > 60
        log.info("EVENTO %s [%s] %s zona=%s area=%s via %s%s%s", row["site"], ev.code, ev.description, zone, ev.area,
                 rx, " (in test)" if row["in_test"] else "", " (consegnato in ritardo)" if late else "")
        if cust and ev.category in ("arm", "disarm"):
            st = "disarmed" if ev.category == "disarm" else (
                "partial" if ev.code in PARTIAL_CODES or ev.code[-3:] in ("441", "456") else "armed")
            # lo stato si applica alla partizione dichiarata dalla centrale (non a quella della zona)
            part = norm_num(ev.area) if ev.area and norm_num(ev.area) != "0" else ""
            detail = ", ".join(x for x in (
                (f"partizione {part}" + (f" {cust['partitions'][part]}" if part in cust["partitions"] else ""))
                if part else "", f"utente {user_txt}" if user_txt else "") if x)
            overall, _ = self.store.set_arm_state(account, part, st, detail)
            cust.update(arm_state=overall, arm_detail=detail, arm_changed_at=now_iso())
        self.broadcast({"type": "event", "event": row})
        if not late or ev.category in ATTENTION:
            self._maybe_notify(row)
        if not late:          # un allarme consegnato in ritardo (coda arretrata) non manda nessuno da solo
            try:
                self.auto_dispatch(row)
            except (sqlite3.Error, KeyError, TypeError, ValueError):
                log.exception("invio automatico della pattuglia non riuscito per l'allarme %s", row["id"])
        # il ripristino della zona si vede sugli allarmi della stessa zona ancora recenti
        if ev.category == "restore" and zone:
            ids = self.store.mark_restored(account, zone)
            if ids:
                self.broadcast({"type": "update", "events": [self.store.get_event(i) for i in ids]})
        # disinserimento fuori dall'orario di apertura dell'impianto
        if cust and ev.category == "disarm" and not late:
            why = schedule.disarm_outside(cust["schedule"], cust["closed"], cust["grace"], self.now_local())
            if why:
                self._synthetic(account, "OFH", why, "schedule", zone=zone, area=area,
                                area_name=area_name, user=user_txt)

    def _synthetic(self, account: str, code: str, desc: str, cat: str, **extra):
        cust = self.customers.get(account)
        site = extra.pop("site", None) or (cust["name"] if cust else account)
        row = self.store.add_event(account=account, site=site, protocol="RICEVITORE", code=code,
                                   description=desc, category=cat, in_test=1 if self.in_test(account) else 0, **extra)
        self.broadcast({"type": "event", "event": row})
        self._maybe_notify(row)
        return row

    def node_event(self, code: str, desc: str, cat: str):
        """Evento della centrale stessa (ricevitori, nodo di riserva): lo vedono i gruppi senza limiti di impianti."""
        if code == "NODA":
            self.security_event("nodo-principale", "Nodo principale non raggiungibile: subentrata la riserva",
                                "continuita", "alta", desc)
        return self._synthetic(SYSTEM_ACCOUNT, code, desc, cat, site="Sistema Vegl-IO")

    def security_event(self, source: str, title: str, category: str, severity: str, detail: str = "") -> dict:
        """Possibile incidente di sicurezza rilevato in automatico: finisce nel registro degli incidenti
        «da valutare» (una volta al giorno per causa), nel registro attività e, se grave, nelle notifiche."""
        st = self.store
        inc = st.open_incident_like(source)
        if inc:
            note = f"{inc['description']}\n{datetime.now(self.tz):%d/%m %H:%M} di nuovo: {detail}".strip()[-4000:]
            st.save_incident({"description": note}, inc["id"])
        else:
            iid = st.save_incident({"title": title, "category": category, "severity": severity, "status": "da_valutare",
                                    "description": detail, "source": source}, by="sistema")
            inc = st.get_incident(iid)
            st.audit("sistema", "-", "incidente_rilevato", f"n. {iid}: {title}")
            log.warning("possibile incidente di sicurezza n. %d: %s", iid, title)
            if severity in ("alta", "critica") and (self.settings["telegram_enabled"] or self.settings["email_enabled"]):
                subject = f"{notify.brand(self.settings)} · incidente di sicurezza: {title}"
                text = (f"{title}\n{detail}\n\nDa valutare entro 24 ore: se è significativo per la NIS2 serve il "
                        f"preallarme al CSIRT Italia. {self.settings.get('page_url') or ''}")

                async def send():
                    for e in await notify.dispatch(self.settings, subject, text):
                        log.warning("notifica incidente non inviata: %s", e)
                try:
                    asyncio.get_running_loop()
                    self.spawn(send())
                except RuntimeError:
                    pass
        self.broadcast({"type": "incident", "incident": st.get_incident(inc["id"])})
        return inc

    def daily_security(self):
        """Controlli giornalieri: utenti inattivi, integrità del registro attività."""
        days = int(self.settings.get("inactive_days") or 0)
        for name in self.store.disable_inactive(days):
            self.store.audit("sistema", "-", "utente_disattivato_inattivo", f"{name}: nessun accesso da {days} giorni")
            log.warning("utente %s disattivato: nessun accesso da %d giorni", name, days)
        v = self.store.verify_audit()
        if not v["ok"]:
            self.security_event("registro-attivita", "Registro attività alterato", "integrita", "critica",
                                "; ".join(f"riga {e['id']}: {e['why']}" for e in v["errors"][:10]))

    def _maybe_notify(self, row: dict):
        if row["in_test"] or row["category"] not in self.settings["notify_categories"]:
            return
        if not self.writable:          # la riserva in attesa non manda doppioni: notifica il principale
            return
        self.notify(row)

    def notify(self, row: dict, prefix: str = ""):
        """Telegram, email e notifiche push all'app, sui canali attivi."""
        s = self.settings
        channels = s["telegram_enabled"] or s["email_enabled"]
        push = s.get("push_enabled", True)
        if not channels and not push:
            return

        async def run():
            if channels:
                subject, text = notify.format_event(row, self.customers.get(row["account"]), s["page_url"],
                                                    notify.brand(s))
                for e in await notify.dispatch(s, prefix + subject, prefix + text):
                    log.warning("notifica non inviata: %s", e)
            if push:
                await self.push(notify.format_push(row, prefix), account=row["account"])
        self.spawn(run())

    def users_who_see(self, account: str) -> set[str]:
        out = set()
        for u in self.store.list_users():
            if not u["enabled"]:
                continue
            g = self.store.get_group(u["group_id"]) if u["group_id"] else None
            if not g or "events.view" not in g["perms"]:
                continue
            if not g["accounts"] or account in g["accounts"]:
                out.add(u["username"])
        return out

    async def push(self, message: dict, user: str | None = None, account: str | None = None) -> tuple[int, list[str]]:
        subs = self.store.list_push_subs(user)
        if account is not None:
            allowed = self.users_who_see(account)
            subs = [s for s in subs if s["user"] in allowed]
        if not subs:
            return 0, []
        url = str(self.settings.get("page_url") or "")
        subject = url if url.startswith("https://") else "mailto:centrale@example.com"
        sent, errors, gone = await webpush.send_all(self.vapid, subs, message, subject)
        for ep in gone:
            self.store.delete_push_sub(ep)
        for e in errors:
            log.warning("notifica push non inviata: %s", e)
        return sent, errors

    # ---- controlli periodici della centrale operativa
    def check_escalation(self):
        """Allarmi che nessuno prende in carico: avviso a tutti (pagina, Telegram, email, app)."""
        minutes = int(self.settings.get("escalation_minutes") or 0)
        if minutes <= 0:
            return
        rows = self.store.overdue(minutes)
        if not rows:
            return
        self.store.mark_escalated([r["id"] for r in rows])
        rows = [self.store.get_event(r["id"]) for r in rows]
        self.broadcast({"type": "update", "events": rows})
        for r in rows:
            log.warning("allarme %s (%s) non preso in carico da %d minuti", r["id"], r["site"], minutes)
            self.notify(r, prefix=f"⏰ In attesa da {minutes} min · ")

    def check_schedules(self):
        """Mancato inserimento dopo la chiusura e mancata apertura (una volta al giorno per impianto)."""
        now = self.now_local()
        for acc, c in self.customers.items():
            if not c["schedule"]:
                continue
            for code, desc, since in schedule.periodic_checks(c["schedule"], c["closed"], c["grace"],
                                                               c["check_open"], c["arm_state"], now):
                since_utc = since.astimezone(timezone.utc).isoformat(timespec="seconds")
                if self.store.event_since(acc, code, since_utc):
                    continue
                if code == "NCL" and self.store.event_since(acc, "OFH", since_utc):
                    continue        # già segnalato come disinserimento fuori orario
                self._synthetic(acc, code, desc, "schedule")

    def setting_int(self, key: str, default: int) -> int:
        """Impostazione numerica: lo zero scritto dall'amministratore vale zero (non il valore predefinito)."""
        v = self.settings.get(key)
        try:
            return default if v is None or v == "" else int(v)
        except (TypeError, ValueError):
            return default

    # ------------------------------------------------------------------ guardie: incarichi e pattuglia più vicina
    NEAREST_MAX_AGE = 600        # posizione più vecchia di 10 minuti: non si sa dove sia adesso la guardia
    NEAREST_MAX_ACC = 1000       # precisione peggiore di 1 km: la posizione non basta per scegliere
    AUTO_MAX_TRIES = 3           # guardie provate dall'invio automatico per lo stesso allarme

    def guard_job(self, d: dict) -> dict:
        """Quello che serve alla guardia per l'intervento: dove andare, cosa è successo, chi chiamare e, solo dopo
        che ha accettato e finché l'intervento è aperto, il codice della chiave. Mai parola d'ordine o codici
        dell'impianto."""
        e = self.store.get_event(d["event_id"]) or {}
        c = self.store.customer_by_account(d["account"]) or {}
        key = c.get("key_code", "") if d.get("accepted_at") and not d.get("ended_at") else ""
        return {"id": d["id"], "event_id": d["event_id"], "account": d["account"], "site": d["site"],
                "sent_at": d["sent_at"], "sent_by": d["sent_by"], "accepted_at": d.get("accepted_at"),
                "arrived_at": d["arrived_at"], "ended_at": d["ended_at"], "report": d.get("report") or "",
                "support_at": d.get("support_at"), "signed": bool(d.get("signature_id")),
                "event": {k: e.get(k) for k in ("received_at", "category", "description", "code", "zone", "zone_name",
                                                "area", "area_name", "text")},
                "place": {"name": c.get("name") or d["site"], "address": c.get("address", ""), "city": c.get("city", ""),
                          "lat": c.get("lat"), "lon": c.get("lon"), "procedure": c.get("procedure", ""),
                          "notes": c.get("notes", ""), "contacts": c.get("contact_list", []), "key_code": key}}

    def push_assignment(self, d: dict) -> None:
        """Incarico nuovo o cambiato: la sala, il telefono della guardia e l'elenco delle guardie."""
        self.broadcast({"type": "dispatch", "dispatch": d})
        if d.get("guard_id"):
            self.broadcast({"type": "assignment", "to": d["guard_id"], "job": self.guard_job(d)})
        self.broadcast({"type": "guards"})

    def nearest_guards(self, account: str, exclude: set[int] | frozenset = frozenset()) -> dict:
        """Guardie ordinate per distanza in linea d'aria dall'impianto. Idonea: in servizio, senza un intervento
        aperto, con una posizione presa in questo servizio da meno di 10 minuti e precisa entro 1 km."""
        c = self.store.customer_by_account(account) or {}
        place = (c["lat"], c["lon"]) if c.get("lat") is not None and c.get("lon") is not None else None
        busy = {d["guard_id"] for d in self.store.list_dispatches(open_only=True) if d.get("guard_id")}
        now = datetime.now(timezone.utc)
        out = []
        for g in self.store.guard_users():
            shift = self.store.open_shift(g["id"])
            p = self.store.last_position(g["id"])
            run = self.store.open_run(g["id"])
            t = parse_iso(p["at"]) if p else None
            age = max(0, round((now - t).total_seconds())) if t else None
            m = round(distance_m(p["lat"], p["lon"], *place)) if p and place else None
            acc = round(p["acc"]) if p and p.get("acc") is not None else None
            if not shift:
                why = "fuori servizio"
            elif g["id"] in exclude:
                why = "già provata per questo allarme"
            elif g["id"] in busy:
                why = "ha già un intervento"
            elif not p or not t or p.get("shift_id") != shift["id"]:
                why = "posizione non ancora arrivata"
            elif age > self.NEAREST_MAX_AGE:
                why = f"posizione di {age // 60} minuti fa"
            elif acc is not None and acc > self.NEAREST_MAX_ACC:
                why = f"posizione imprecisa (±{acc} m)"
            elif place is None:
                why = "l'impianto non ha la posizione"
            else:
                why = ""
            out.append({"id": g["id"], "name": g["full_name"] or g["username"], "on_duty": bool(shift),
                        "busy": g["id"] in busy, "round": run.get("round_name") if run else None,
                        "m": m, "acc": acc, "age": age, "eligible": not why, "why": why})
        out.sort(key=lambda x: (not x["eligible"], not x["on_duty"], x["m"] is None, x["m"] or 0, x["name"].lower()))
        return {"place": {"lat": place[0], "lon": place[1]} if place else None, "guards": out}

    def system_note(self, ev: dict, text: str) -> None:
        n = self.store.add_note(ev["id"], "sistema", text)
        self.broadcast({"type": "note", "note": n, "account": ev["account"]})

    def auto_dispatch(self, ev: dict) -> None:
        """Invio automatico (spento di serie): l'allarme appena arrivato va alla guardia libera più vicina.
        Mai sulla riserva in attesa, per impianti in test o non registrati, né se l'impianto ha già una pattuglia."""
        if not self.writable or not self.settings.get("auto_dispatch") or ev.get("in_test"):
            return
        if ev.get("category") not in (self.settings.get("auto_dispatch_categories") or []):
            return
        if ev["account"] not in self.customers:
            return
        if any(d["account"] == ev["account"] for d in self.store.list_dispatches(open_only=True)):
            return
        self._auto_assign(ev, set())

    def _auto_assign(self, ev: dict, tried: set[int]) -> dict | None:
        r = self.nearest_guards(ev["account"], exclude=tried)
        pick = next((g for g in r["guards"] if g["eligible"]), None)
        if not pick:
            why = ("l'impianto non ha la posizione: scrivila nella scheda del cliente" if r["place"] is None
                   else "nessuna guardia libera in servizio con una posizione recente")
            self.system_note(ev, f"Invio automatico non fatto: {why}. Scegli tu la pattuglia.")
            return None
        d = self.store.assign_dispatch(ev, {"id": pick["id"], "full_name": pick["name"], "username": pick["name"]},
                                       "invio automatico", auto=True, why=f"la più vicina, a {pick['m']} m")
        self.store.audit("sistema", "-", "pattuglia_inviata",
                         f"evento {ev['id']} {ev['site']}: {d['patrol']} (automatico, {pick['m']} m)")
        self.push_assignment(d)
        for n in self.store.notes(ev["id"])[-1:]:
            self.broadcast({"type": "note", "note": n, "account": ev["account"]})
        return d

    def check_auto_dispatch(self) -> None:
        """Incarico automatico non accettato in tempo: si chiude e passa alla guardia libera successiva."""
        mins = self.setting_int("auto_dispatch_accept_minutes", 3)
        if mins <= 0:
            return
        limit = datetime.now(timezone.utc) - timedelta(minutes=mins)
        for d in self.store.list_dispatches(open_only=True):
            t = parse_iso(d["sent_at"])
            if not d.get("auto") or d.get("accepted_at") or not d.get("guard_id") or not t or t > limit:
                continue
            ended = self.store.dispatch_end(d["id"], "invio automatico",
                                            f"non accettato entro {mins} minuti")
            if ended:
                self.push_assignment(ended)
            ev = self.store.get_event(d["event_id"])
            if not ev or ev.get("acked_at"):
                continue
            if any(x["account"] == ev["account"] for x in self.store.list_dispatches(open_only=True)):
                continue          # nel frattempo la sala ha mandato qualcun altro
            tried = {x["guard_id"] for x in self.store.list_dispatches(event_id=ev["id"]) if x.get("guard_id")}
            if len(tried) >= self.AUTO_MAX_TRIES:
                self.system_note(ev, f"Invio automatico: {len(tried)} guardie non hanno accettato. Scegli tu la pattuglia.")
                continue
            self._auto_assign(ev, tried)

    def _round_place(self, r: dict) -> tuple[str, str | None]:
        """Impianto a cui legare l'avviso di un giro (o la centrale stessa, se il giro non è di un impianto)."""
        acc = (r.get("account") or "").upper()
        if acc in self.customers:
            return acc, None
        return SYSTEM_ACCOUNT, f"Giri ronda · {r.get('name') or r.get('round_name', '')}"

    def round_due(self, r: dict, last: dict | None) -> datetime | None:
        """Quando doveva partire il prossimo passaggio (ora locale), o None se adesso il giro non è dovuto."""
        ref = parse_iso(last["started_at"] if last else r.get("created_at"))
        return rounds.due_at(r, ref.astimezone(self.tz) if ref else None, self.now_local())

    def round_incomplete(self, run: dict):
        """Giro finito senza leggere tutti i punti: avviso in centrale con i punti saltati."""
        missing = self.store.missing_points(run)
        if not missing:
            return
        r = self.store.get_round(run["round_id"]) or {"name": run["round_name"]}
        acc, site = self._round_place(r)
        names = ", ".join(missing)
        if len(names) > 300:
            names = names[:297] + "…"
        self._synthetic(acc, f"GI{run['id']}", f"Giro ronda «{run['round_name']}» di {run['guard_name']} finito "
                        f"senza {len(missing)} punti su {run['points']}: {names}", "schedule", site=site)

    def check_rounds(self):
        """Giri ronda: avviso in centrale (come un allarme da gestire) se un giro non parte entro l'intervallo
        previsto più la tolleranza, dentro la sua fascia oraria, o se uno iniziato non finisce entro il tempo
        massimo. Una volta per scadenza."""
        tol = self.setting_int("round_late_minutes", 15)
        now = self.now_local()
        for r in self.store.list_rounds(enabled_only=True):
            acc, site = self._round_place(r)
            last = self.store.last_run_of(r["id"])
            due = self.round_due(r, last)
            if due and now > due + timedelta(minutes=tol):
                code = f"GR{r['id']}"
                if not self.store.event_since(acc, code, due.astimezone(timezone.utc).isoformat(timespec="seconds")):
                    self._synthetic(acc, code, f"Giro ronda «{r['name']}» non eseguito: doveva partire alle "
                                    f"{due:%H:%M}", "schedule", site=site)
            if r["max_minutes"] and last and not last["ended_at"]:
                start = parse_iso(last["started_at"])
                if start and now > start + timedelta(minutes=r["max_minutes"]):
                    code = f"GT{last['id']}"
                    if not self.store.event_since(acc, code, last["started_at"]):
                        self._synthetic(acc, code, f"Giro ronda «{r['name']}» di {last['guard_name']} non finito "
                                        f"dopo {r['max_minutes']} minuti ({last['done']}/{last['points']} punti)",
                                        "schedule", site=site)

    def check_receivers(self):
        """Un ricevitore che non si fa sentire è un guasto: la centrale potrebbe non ricevere allarmi."""
        now = datetime.now(timezone.utc)
        for r in self.store.list_receivers():
            if not r["enabled"] or not r["last_seen"] or (r["local"] and self.cfg.rx_mode == "integrato"):
                continue
            age = (now - parse_iso(r["last_seen"])).total_seconds()
            what = "Nodo di riserva" if r["kind"] == "replica" else "Ricevitore"
            if age > self.cfg.rx_offline_after and r["id"] not in self.rx_offline:
                self.rx_offline.add(r["id"])
                log.warning("%s «%s» non in linea da %d secondi", what, r["name"], age)
                self.node_event("RXF", f"{what} «{r['name']}» non in linea", "fault")
                self.security_event(f"ricevitore-{r['id']}", f"{what} «{r['name']}» non in linea", "disponibilita",
                                    "alta" if r["role"] == "primary" else "media",
                                    f"ultimo contatto {r['last_seen']} da {r['last_ip'] or '?'}")

    def receiver_back(self, r: dict):
        if r["id"] in self.rx_offline:
            self.rx_offline.discard(r["id"])
            what = "Nodo di riserva" if r["kind"] == "replica" else "Ricevitore"
            self.node_event("RXR", f"{what} «{r['name']}» di nuovo in linea", "restore")

    # ---- stato centrali / clienti
    def account_status(self) -> list[dict]:
        seen = self.store.accounts_seen()
        unacked = self.store.unacked_by_account()
        arm = self.store.all_arm_states()
        now = datetime.now(timezone.utc)
        out = []
        for acc in sorted(set(seen) | set(self.customers)):
            c = self.customers.get(acc)
            s = seen.get(acc, {})
            last = s.get("last_seen")
            timeout = c["supervision"] if c else self.cfg.supervision
            age = (now - parse_iso(last)).total_seconds() if parse_iso(last) else None
            if last is None:
                state = "never"
            elif not timeout:
                state = "online"
            else:
                state = "online" if age <= timeout else "offline"
            out.append({"account": acc, "customer_id": c["id"] if c else None,
                        "name": c["name"] if c else None, "registered": bool(c),
                        "last_seen": last, "remote": s.get("last_remote"), "state": state,
                        "encrypted": bool(c and c["key"]), "unacked": unacked.get(acc, 0),
                        "in_test": self.in_test(acc),
                        "test_until": c["test_until"].isoformat() if c and c["test_until"] else None,
                        "arm_state": c["arm_state"] if c else "",
                        "arm_detail": c["arm_detail"] if c else "",
                        "arm_changed_at": c["arm_changed_at"] if c else None,
                        "partitions": [dict(p, name=c["partitions"].get(p["area"], "")) for p in arm.get(acc, [])]
                        if c else []})
        return out

    def push_accounts(self):
        self.broadcast({"type": "accounts", "accounts": self.account_status()})

    def schedule_accounts(self):
        """Lo stato delle centrali alle pagine al massimo due volte al secondo, anche con tanti messaggi."""
        if self._acc_pending:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._acc_pending = True

        def fire():
            self._acc_pending = False
            self.push_accounts()
        loop.call_later(0.5, fire)

    async def supervision_loop(self):
        st = {"purge": 0.0, "backup": time.time() - 86400 + 300}     # primo backup 5 minuti dopo l'avvio
        while True:
            await asyncio.sleep(30)
            try:
                await self._supervision_tick(st)
            except Exception:      # noqa: BLE001 - un errore non deve fermare supervisione, solleciti e backup
                log.exception("controlli periodici: errore, riprovo tra 30 secondi")

    async def _supervision_tick(self, st: dict):
        self.revalidate_clients()          # sessioni scadute o inattive: le pagine aperte vengono scollegate
        if self.cfg.rx_mode == "integrato":
            r = self.local_row()
            if r:
                self.store.receiver_seen(r["id"], "interno", self.local_status())
        # sulla riserva in attesa i controlli li fa il principale; all'avvio si aspetta che i ricevitori
        # consegnino i messaggi rimasti in coda prima di dichiarare le centrali non in linea
        if self.writable and time.monotonic() - self.started_mono > 120:
            for a in self.account_status():
                if a["state"] == "offline" and a["account"] not in self.offline:
                    self.offline.add(a["account"])
                    self._synthetic(a["account"], "SUP", "Centrale non in linea (supervisione scaduta)", "fault")
            try:
                self.check_receivers()
            except (sqlite3.Error, ValueError, TypeError) as e:
                log.error("controllo ricevitori: %s", e)
        if self.writable:
            # fine della modalità test
            for acc, c in self.customers.items():
                if c["test_until"] and c["test_until"] <= datetime.now(timezone.utc):
                    self.store.set_test_until(c["id"], None)
                    c["test_until"] = None
                    self._synthetic(acc, "TEND", "Fine modalità test", "info")
            try:
                self.check_escalation()
                self.check_schedules()
                self.check_rounds()
                self.check_auto_dispatch()
            except (sqlite3.Error, ValueError, KeyError) as e:
                log.error("controlli periodici: %s", e)
        self.push_accounts()
        if time.time() - st["purge"] > 86400:
            st["purge"] = time.time()
            if self.writable:
                try:
                    self.daily_security()
                except sqlite3.Error as e:
                    log.error("controlli di sicurezza: %s", e)
            n = self.store.purge(self.cfg.keep_days, int(self.settings.get("audit_keep_days") or 730))
            if n:
                log.info("eliminati %d eventi più vecchi di %d giorni", n, self.cfg.keep_days)
            try:
                self.store.purge_positions(int(self.settings.get("guard_positions_days") or 30))
                self.store.purge_chat(int(self.settings.get("guard_chat_days") or 180))
            except sqlite3.Error as e:
                log.error("pulizia delle posizioni: %s", e)
            m = self.smtp.delete_orphans()
            if m:
                log.info("eliminate %d immagini di eventi cancellati", m)
        if time.time() - st["backup"] > 86400:
            st["backup"] = time.time()
            await self.backup()

    async def backup(self, protect: Path | None = None) -> str | None:
        try:
            keep = int(self.settings.get("backup_keep") or 14)
            loop = asyncio.get_running_loop()
            path = await loop.run_in_executor(None, functools.partial(
                self.store.backup, self.cfg.backup_dir, keep, protect=str(protect) if protect else None))
            await loop.run_in_executor(None, catalog, Path(path), True)
            log.info("backup creato: %s", path)
            return path
        except (OSError, sqlite3.Error) as e:
            log.error("backup non riuscito: %s", e)
            return None

    # ---- pagine collegate
    @staticmethod
    def _filter_msg(msg: dict, sc: set) -> dict | None:
        t = msg.get("type")
        if t == "event":
            return msg if msg["event"]["account"] in sc else None
        if t == "update":
            evs = [e for e in msg["events"] if e and e["account"] in sc]
            return dict(msg, events=evs) if evs else None
        if t == "accounts":
            return dict(msg, accounts=[a for a in msg["accounts"] if a["account"] in sc])
        if t in ("dispatch", "support"):
            return msg if msg["dispatch"].get("account") in sc else None
        if t in ("notices", "note"):
            return msg if msg.get("account") in sc else None
        if t in ("guard_pos", "guards", "chat"):
            return None                    # dove sono le guardie e la chat: solo per chi segue tutti gli impianti
        if t == "round_run":
            return msg if msg.get("account") in sc else None
        return msg

    EVENT_MSGS = ("event", "update", "note", "dispatch", "support", "notices", "journal", "journal_deleted")
    # posizioni e giri delle guardie: solo per chi le segue (mai al sinottico senza accesso)
    GUARD_MSGS = ("guard_pos", "guards", "round_run", "chat", "rota")

    def revalidate_clients(self):
        """Ricontrolla le connessioni aperte: chi è uscito, è stato disattivato o ha perso i permessi viene
        scollegato; chi è rimasto riceve da subito solo ciò che i permessi attuali gli consentono."""
        # l'inattività non conta: chi guarda soltanto la sala operativa non deve perdere gli allarmi in arrivo
        for ws, info in list(self.clients.items()):
            u = self.store.session_peek(info["sid"]) if info.get("sid") else None
            if u is None:
                info["revoked"] = True
                self.spawn(ws.close(code=4001, message=b"sessione terminata"))
                continue
            info["perms"] = set(u.get("perms") or [])
            info["uid"] = u["id"]
            info["scope"] = set(u["accounts"]) if u.get("accounts") else None
        for ws, th in list(self.watcher_tokens.items()):
            if th and not self.store.monitor_active(th):
                self.watchers.discard(ws)
                self.spawn(ws.close(code=4001, message=b"monitor revocato"))

    def broadcast(self, msg: dict):
        data = json.dumps(msg)
        for ws, info in list(self.clients.items()):
            if ws.closed:
                self.clients.pop(ws, None)
                continue
            if info.get("revoked"):
                continue
            perms = info.get("perms", ())
            # messaggi personali (incarico a una guardia): solo alle connessioni di quell'utente
            if msg.get("to") is not None and info.get("uid") != msg["to"]:
                continue
            if msg.get("type") in self.GUARD_MSGS and "guards.manage" not in perms:
                continue
            # la guardia (senza accesso agli allarmi) riceve solo ciò che è indirizzato a lei
            if "guard" in perms and "events.view" not in perms and msg.get("to") is None:
                continue
            if msg.get("type") == "incident" and "security" not in info.get("perms", ()):
                continue
            if msg.get("type") in self.EVENT_MSGS and "events.view" not in info.get("perms", ()):
                continue
            sc = info.get("scope")
            if sc is None:
                payload = data
            else:
                m = self._filter_msg(msg, sc)
                if m is None:
                    continue
                payload = data if m is msg else json.dumps(m)
            self.spawn(ws.send_str(payload))
        # il sinottico riceve solo "è cambiato qualcosa": i dati li rilegge da /api/synoptic, già filtrati
        if msg.get("type") in ("event", "update", "accounts", "reload"):
            ping = json.dumps({"type": msg["type"]})
            for ws in list(self.watchers):
                if ws.closed:
                    self.watchers.discard(ws)
                else:
                    self.spawn(ws.send_str(ping))


Receiver = Centrale          # nome usato dalle versioni precedenti (e dal ricevitore SMTP)


# --------------------------------------------------------------------------- indice dei backup
def catalog(path: Path, refresh: bool = False) -> dict:
    """Informazioni su un backup (integrità, eventi, periodo), salvate accanto al file come .json."""
    side = Path(str(path) + ".json")
    old: dict = {}
    if side.exists():
        try:
            old = json.loads(side.read_text())
        except (OSError, ValueError):
            old = {}
    if old and not refresh and side.stat().st_mtime >= path.stat().st_mtime:
        return old
    info = Store.inspect(str(path))
    info["checked_at"] = now_iso()
    # l'impronta presa alla creazione resta: se il file cambia dopo, il backup non è più affidabile
    original = old.get("sha256_original") or old.get("sha256") or info.get("sha256")
    info["sha256_original"] = original
    if original and info.get("sha256") and info["sha256"] != original:
        info["ok"] = False
        info["tampered"] = True
        info["error"] = "il file è stato modificato dopo il backup (impronta SHA-256 diversa)"
    try:
        side.write_text(json.dumps(info))
    except OSError:
        pass
    return info


# --------------------------------------------------------------------------- web
MONITOR_PERMS = ["synoptic"]
PUBLIC = ("/login", "/healthz", "/api/login", "/api/login/2fa", "/api/login/2fa/send", "/api/login/2fa/setup",
          "/api/brand", "/sw.js")
MONITOR_API = ("/api/me", "/api/synoptic")
MFA_SETUP_OK = ("/api/me", "/api/meta", "/api/brand", "/api/logout", "/api/me/2fa/setup", "/api/me/2fa/enable",
                "/api/me/password")
WRITE_OK_ON_STANDBY = ("/api/login", "/api/login/2fa", "/api/login/2fa/send", "/api/login/2fa/setup", "/api/logout")
MASK = "••••"


def bad(msg: str, status: int = 400):
    return web.json_response({"error": msg}, status=status)


def map_tiles_ok(url: str) -> bool:
    """Servizio di mappe accettabile: https, un host semplice (niente credenziali o porte strane) e {z} {x} {y}."""
    try:
        u = urlsplit(url or "")
    except ValueError:
        return False
    host_ok = bool(re.fullmatch(r"[A-Za-z0-9.-]+(:\d{1,5})?", u.netloc or ""))
    return u.scheme == "https" and host_ok and all(p in (u.path + "?" + u.query) for p in ("{z}", "{x}", "{y}"))


def public_user(u: dict) -> dict:
    out = {k: u.get(k) for k in ("id", "username", "full_name", "role", "enabled", "created_at", "last_login")}
    out["perms"] = list(u.get("perms") or [])
    out["group"] = u.get("group") or {}
    out["scoped"] = bool(u.get("accounts"))
    out["totp_enabled"] = bool(u.get("totp_enabled"))
    out["mfa_email"] = u.get("mfa_email") or ""
    out["mfa_phone"] = u.get("mfa_phone") or ""
    return out


def parse_ports(v) -> list[int] | None:
    if isinstance(v, str):
        v = [p for p in re.split(r"[\s,;]+", v) if p]
    if not isinstance(v, list):
        return None
    try:
        ports = sorted({int(p) for p in v})
    except (TypeError, ValueError):
        return None
    if len(ports) > 8 or any(not 0 < p < 65536 for p in ports):
        return None
    return ports


def make_app(rx: Centrale, cfg: Config) -> web.Application:
    store = rx.store
    throttle = auth.Throttle()
    throttle_user = auth.Throttle(max_fail=8, window=900, block=900)
    # codici della doppia verifica sbagliati, per utente e per IP: non si azzera rifacendo l'accesso con la password
    throttle_2fa = auth.Throttle(max_fail=10, window=900, block=900)
    tickets: dict[str, dict] = {}           # accesso in due passi (password, poi codice)
    pending_totp: dict[int, tuple[str, float]] = {}

    def from_proxy(request: web.Request) -> bool:
        try:
            a = ipaddress.ip_address(request.remote or "")
        except ValueError:
            return False
        return any(a in n for n in cfg.trusted_proxies)

    def client_ip(request: web.Request) -> str:
        # dietro il proxy HTTPS l'indirizzo vero del browser arriva in X-Forwarded-For
        if from_proxy(request):
            fwd = request.headers.get("X-Forwarded-For", "").split(",")[-1].strip()
            if fwd:
                return fwd
        return request.remote or ""

    def is_https(request: web.Request) -> bool:
        return request.secure or (from_proxy(request) and request.headers.get("X-Forwarded-Proto") == "https")

    def set_session_cookie(request, resp, tok):
        resp.set_cookie(COOKIE, tok, max_age=cfg.session_days * 86400, httponly=True, samesite="Strict",
                        secure=cfg.secure_cookie or is_https(request), path="/")

    def set_monitor_cookie(request, resp, tok):
        resp.set_cookie(MONITOR_COOKIE, tok, max_age=400 * 86400, httponly=True, samesite="Lax",
                        secure=cfg.secure_cookie or is_https(request), path="/")

    def is_trusted(ip: str) -> bool:
        try:
            a = ipaddress.ip_address(ip)
        except ValueError:
            return False
        return any(a in n for n in cfg.trusted)

    def same_secret(given: str, expected: str) -> bool:
        return bool(expected) and hmac.compare_digest(given.encode(), expected.encode())

    def monitor_user(name: str, mid: int | None, m: dict | None = None) -> dict:
        # servizi e guardie solo per un monitor abbinato a cui sono stati attivati (mai per l'indirizzo fidato)
        return {"id": 0, "username": "monitor", "full_name": name, "role": "monitor", "perms": MONITOR_PERMS,
                "accounts": [], "group": {"name": "Monitor"}, "monitor_id": mid,
                "show_services": bool(m and mid and m.get("show_services")),
                "show_guards": bool(m and mid and m.get("show_guards"))}

    def who(request) -> str:
        return request[USER_KEY]["username"]

    def audit(request, action: str, detail: str = ""):
        store.audit(who(request) if request.get(USER_KEY) else "-", client_ip(request), action, detail)

    def scope(request) -> set | None:
        u = request[USER_KEY]
        return set(u["accounts"]) if u and u.get("accounts") else None

    def sees(request, account: str) -> bool:
        sc = scope(request)
        return sc is None or account in sc

    def has(request, perm: str) -> bool:
        u = request.get(USER_KEY)
        return bool(u) and perm in (u.get("perms") or [])

    def bearer(request) -> str:
        h = request.headers.get("Authorization", "")
        return h[7:].strip() if h.lower().startswith("bearer ") else ""

    def tile_origin() -> str:
        """Origine del servizio di mappe, l'unica fuori dal sito da cui la pagina può caricare immagini."""
        u = urlsplit(rx.settings.get("map_tiles") or notify.DEFAULTS["map_tiles"])
        return f"https://{u.netloc}" if map_tiles_ok(u.geturl()) else ""

    def headers_for(resp, request, path):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        resp.headers.setdefault(
            "Content-Security-Policy",
            f"default-src 'self'; img-src 'self' data: {tile_origin()}; connect-src 'self' ws: wss:; frame-ancestors 'none'")
        if path.startswith("/api/") or path in ("/", "/login", "/sinottico"):
            resp.headers.setdefault("Cache-Control", "no-store")
        if is_https(request):
            resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        return resp

    @web.middleware
    async def security(request: web.Request, handler):
        path = request.path
        # ricevitori e nodo di riserva: si autenticano con la loro chiave, niente cookie
        if path.startswith("/api/rx/") or path.startswith("/api/replica/"):
            tok = bearer(request)
            r = store.receiver_by_token(auth.token_hash(tok)) if tok else None
            if r is None or (path.startswith("/api/replica/") and r["kind"] != "replica"):
                await asyncio.sleep(0.5)
                return bad("Chiave del ricevitore non valida", 401)
            request[RX_KEY] = r
            request[USER_KEY] = None
            return await handler(request)

        user = None
        tok = request.cookies.get(COOKIE)
        if tok:
            user = store.session_user(auth.token_hash(tok), int(rx.settings.get("session_idle_minutes") or 0))
        if user is None:
            mtok = request.cookies.get(MONITOR_COOKIE, "")
            if mtok:
                m = store.monitor_by_token(auth.token_hash(mtok), client_ip(request))
                if m:
                    user = monitor_user(m["name"], m["id"], m)
                    if request.query.get("k") or request.query.get("pair"):   # niente chiavi nell'indirizzo
                        raise web.HTTPFound(path)
        if user is None:
            # abbinamento di un monitor con il link monouso creato in Gestione → Monitor
            if path == "/sinottico" and request.query.get("pair"):
                newtok, th = auth.new_token()
                m = store.pair_monitor(auth.token_hash(request.query["pair"]), th, client_ip(request),
                                       request.headers.get("User-Agent", ""))
                if not m:
                    store.audit("monitor", client_ip(request), "monitor_abbinamento_fallito")
                    raise web.HTTPFound("/login?monitor=scaduto")
                store.audit("monitor", client_ip(request), "monitor_abbinato", m["name"])
                resp = web.Response(status=302, headers={"Location": "/sinottico", "Cache-Control": "no-store"})
                set_monitor_cookie(request, resp, newtok)
                return resp
            # vecchia chiave del monitor nel config: il browser diventa un monitor registrato e revocabile
            if cfg.monitor_key and same_secret(request.query.get("k", ""), cfg.monitor_key):
                newtok, th = auth.new_token()
                code = secrets.token_urlsafe(18)
                store.add_monitor(f"Monitor con chiave del config ({client_ip(request)})", auth.token_hash(code), 1,
                                  "config")
                store.pair_monitor(auth.token_hash(code), th, client_ip(request), request.headers.get("User-Agent", ""))
                store.audit("monitor", client_ip(request), "monitor_abbinato", "chiave del config")
                resp = web.Response(status=302, headers={"Location": path, "Cache-Control": "no-store"})
                set_monitor_cookie(request, resp, newtok)
                return resp
            if is_trusted(client_ip(request)):
                user = monitor_user("Monitor (indirizzo fidato)", None)
        request[USER_KEY] = user

        if user is None and not (path in PUBLIC or path.startswith("/static/")):
            if path.startswith("/api/") or path == "/ws":
                return bad("Accesso richiesto", 401)
            raise web.HTTPFound("/login")
        # protezione CSRF: le richieste che modificano dati devono arrivare dalla pagina stessa
        if request.method in ("POST", "PUT", "DELETE") and request.headers.get("X-Requested-With") != "siaip":
            return bad("Richiesta non valida", 403)
        # il monitor senza login (sinottico) può solo guardare gli stati: niente azioni né dati riservati
        if user is not None and user["role"] == "monitor":
            if path.startswith("/api/") and not (request.method == "GET" and path in MONITOR_API):
                return bad("Il monitor può solo visualizzare il sinottico", 403)
            if path in ("/", "/index.html"):
                raise web.HTTPFound("/sinottico")
        # chi amministra deve usare la doppia verifica (NIS2 art. 21 c.2 j): finché non la attiva può solo farlo
        if (user is not None and user["role"] != "monitor" and needs_mfa(user) and (path.startswith("/api/") or path == "/ws")
                and path not in MFA_SETUP_OK):
            return web.json_response({"error": "Per i permessi del tuo gruppo serve la doppia verifica: attivala dal "
                                               "profilo per continuare", "code": "2fa_required"}, status=403)
        # nodo di riserva in attesa: si guarda ma non si modifica (le modifiche andrebbero perse alla copia)
        if request.method in ("POST", "PUT", "DELETE") and not rx.writable and path not in WRITE_OK_ON_STANDBY:
            # 503 e non 409: chi riprova da solo (l'app delle guardie) deve ritentare, non scartare
            return web.json_response({"error": f"Questo è il nodo di riserva, in sola lettura finché il principale "
                                               f"funziona: lavora su {rx.replica.url}", "code": "standby"}, status=503)

        resp = await handler(request)
        if resp.prepared:          # websocket / file già inviati
            return resp
        if request.method != "GET" and path.startswith(REVALIDATE_PATHS) and resp.status < 400:
            rx.revalidate_clients()        # uscita, utente/gruppo/monitor cambiato: le connessioni aperte si adeguano
        return headers_for(resp, request, path)

    def needs_mfa(u: dict) -> bool:
        """Doppia verifica obbligatoria: per il gruppo o per i permessi di amministrazione."""
        if u.get("totp_enabled"):
            return False
        return bool((u.get("group") or {}).get("require_2fa")) or (
            bool(rx.settings.get("mfa_privileged", True)) and auth.is_privileged(u.get("perms")))

    def pw_err(pw: str, username: str = "") -> str | None:
        return auth.check_password_strength(pw, int(rx.settings.get("password_min_length") or 12), username)

    def need(*perms):
        def deco(fn):
            async def wrapper(request):
                u = request[USER_KEY]
                if not u or not all(p in (u.get("perms") or []) for p in perms):
                    return bad("Operazione non permessa al tuo gruppo", 403)
                return await fn(request)
            return wrapper
        return deco

    async def body(request) -> dict:
        try:
            d = await request.json()
            return d if isinstance(d, dict) else {}
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
            return {}

    def event_id(request) -> int:
        return int(request.match_info["id"])

    def visible_event(request, eid: int) -> dict | None:
        e = store.get_event(eid)
        return e if e and sees(request, e["account"]) else None

    def qint(request, name: str, default: int, lo: int, hi: int) -> int:
        try:
            return max(lo, min(int(request.query.get(name, default)), hi))
        except (TypeError, ValueError):
            return default

    # ---- pagine
    async def index(_):
        return web.FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})

    async def synoptic_page(request):
        if not has(request, "synoptic"):
            raise web.HTTPFound("/")
        return web.FileResponse(STATIC / "sinottico.html", headers={"Cache-Control": "no-cache"})

    @need("synoptic")
    async def synoptic(request):
        """Stato degli impianti per il sinottico: solo quello che serve a vederli, niente dati riservati."""
        sc = scope(request)
        pending: dict[str, list[dict]] = {}
        for e in store.list_events(limit=500, unacked_only=True, accounts=sc):
            pending.setdefault(e["account"], []).append(e)
        items = []
        for a in rx.account_status():
            acc = a["account"]
            if sc is not None and acc not in sc:
                continue
            c = rx.customers.get(acc)
            alarms = pending.get(acc, [])
            if not a["registered"] and not alarms and a["state"] != "online":
                continue
            defined = c["partitions"] if c else {}
            reported = {p["area"]: p for p in a.get("partitions", [])}
            whole = reported.get("0")
            parts = []
            for num in sorted(set(defined) | (set(reported) - {"0"}), key=lambda x: (len(x), x)):
                r = whole or reported.get(num)
                parts.append({"number": num, "name": defined.get(num, ""),
                              "state": r["state"] if r else "", "changed_at": r["changed_at"] if r else None})
            items.append({
                "account": acc, "name": a["name"] or f"Account {acc}", "registered": a["registered"],
                "city": (c.get("city") or "") if c else "", "state": a["state"], "last_seen": a["last_seen"],
                "arm_state": a["arm_state"], "arm_changed_at": a["arm_changed_at"], "partitions": parts,
                "in_test": a["in_test"], "test_until": a["test_until"], "unacked": len(alarms),
                "alarms": [{k: e[k] for k in ("id", "category", "description", "zone", "zone_name", "area",
                                               "area_name", "received_at", "taken_by", "priority")}
                           for e in alarms[:3]],
            })
        recent = [{k: e[k] for k in ("id", "site", "category", "description", "zone", "zone_name", "area",
                                     "area_name", "received_at", "in_test")}
                  for e in store.list_events(limit=12, accounts=sc)]
        u = request[USER_KEY]
        viewer = {"monitor": u["role"] == "monitor", "name": u.get("full_name") or u["username"]}
        out = {"generated": now_iso(), "items": items, "recent": recent, "viewer": viewer}
        if u["role"] == "monitor" and u.get("monitor_id"):
            if u.get("show_services"):
                out["services"] = monitor_services()
            if u.get("show_guards"):
                out["guards"] = monitor_guards()
        return web.json_response(out)

    def monitor_services() -> dict:
        """Stato dei servizi per il monitor: solo nomi e stati, niente indirizzi, porte o chiavi."""
        receivers = [{"name": r["name"], "state": r["state"], "age": round(r["age"]) if r["age"] is not None else None}
                     for r in (rx_out(x) for x in store.list_receivers()) if r["kind"] != "replica"]
        node = rx.node_info()
        backup = None
        files = backup_files()
        if files:
            info = catalog(files[0])
            backup = {"at": datetime.fromtimestamp(files[0].stat().st_mtime, timezone.utc).isoformat(timespec="seconds"),
                      "ok": bool(info.get("ok"))}
        return {"receivers": receivers, "backup": backup, "version": node.get("version"),
                "node": {"role": node.get("role"), "state": node.get("state"), "writable": node.get("writable"),
                         "replicas": [{"name": r["name"], "last_seen": r["last_seen"]}
                                      for r in node.get("replicas", []) if r.get("enabled")]},
                "operators": len(rx.presence_info())}

    def monitor_guards() -> list[dict]:
        """Guardie in servizio per il monitor: nome, ultima posizione e intervento in corso. Niente altro."""
        jobs = {}
        for d in store.list_dispatches(open_only=True):
            if d.get("guard_id"):
                jobs.setdefault(d["guard_id"], d)
        places = [(c["name"], c["lat"], c["lon"]) for c in store.list_customers()
                  if c.get("lat") is not None and c.get("lon") is not None]
        out = []
        for g in store.guard_users():
            if not store.open_shift(g["id"]):
                continue
            p = store.last_position(g["id"])
            j = jobs.get(g["id"])
            near = None
            if p:     # l'impianto più vicino: sullo schermo «a 120 m da Villa Nord» dice più delle coordinate
                dist = [(distance_m(p["lat"], p["lon"], la, lo), name) for name, la, lo in places]
                dist = [x for x in dist if x[0] is not None]
                if dist:
                    m, name = min(dist)
                    near = {"site": name, "m": round(m)}
            out.append({"name": g["full_name"] or g["username"],
                        "position": {k: p[k] for k in ("at", "lat", "lon", "acc")} if p else None, "near": near,
                        "job": {"site": j.get("site") or j.get("account") or "", "sent_at": j["sent_at"],
                                "accepted": bool(j.get("accepted_at")), "arrived": bool(j.get("arrived_at"))}
                        if j else None})
        return out

    async def login_page(request):
        if request[USER_KEY] and request[USER_KEY]["role"] != "monitor":
            raise web.HTTPFound("/")
        return web.FileResponse(STATIC / "login.html", headers={"Cache-Control": "no-cache"})

    async def healthz(_):
        return web.Response(text="ok")

    # ---- accesso (password, poi eventuale codice a due fattori)
    def new_ticket(u: dict, ip: str, mode: str) -> str:
        now = time.monotonic()
        for k in [k for k, t in tickets.items() if t["exp"] < now]:
            tickets.pop(k, None)
        t = secrets.token_urlsafe(24)
        tickets[t] = {"uid": u["id"], "ip": ip, "exp": now + 300, "mode": mode, "secret": None, "tries": 0}
        return t

    def start_session(request, u: dict, extra: dict | None = None):
        ip = client_ip(request)
        tok, th = auth.new_token()
        store.add_session(th, u["id"], cfg.session_days, ip, request.headers.get("User-Agent", ""))
        store.update_user(u["id"], last_login=now_iso())
        store.audit(u["username"], ip, "login")
        resp = web.json_response({**public_user(store.get_user(u["id"])), **(extra or {})})
        set_session_cookie(request, resp, tok)
        return resp

    async def login(request):
        ip = client_ip(request)
        left = throttle.is_blocked(ip)
        if left:
            return bad(f"Troppi tentativi. Riprova tra {left // 60 + 1} minuti.", 429)
        d = await body(request)
        name = str(d.get("username", "")).strip()[:64]
        if throttle_user.is_blocked(name.lower()):
            return bad("Troppi tentativi su questo utente. Riprova più tardi.", 429)
        u = store.get_user(username=name)
        ok = auth.verify_password(str(d.get("password", "")), u["pw_hash"] if u else auth.DUMMY_HASH)
        if not (u and ok and u["enabled"]):
            throttle.fail(ip)
            throttle_user.fail(name.lower())
            if throttle.is_blocked(ip) or throttle_user.is_blocked(name.lower()):
                store.audit(name or "-", ip, "accesso_bloccato", "troppi tentativi falliti")
                rx.security_event(f"forza-bruta-{ip}", f"Tentativi ripetuti di accesso da {ip}", "accesso_non_autorizzato",
                                  "media", f"utente provato: {name or '-'}")
            log.warning("accesso fallito per %r da %s", name, ip)
            store.audit(name or "-", ip, "login_fallito")
            await asyncio.sleep(1)
            return bad("Nome utente o password errati", 401)
        throttle.ok(ip)
        if u["totp_enabled"]:
            return web.json_response({"need_2fa": True, "ticket": new_ticket(u, ip, "verify"),
                                      "fallback": fallback_channels(u)})
        if needs_mfa(u):
            return web.json_response({"setup_2fa": True, "ticket": new_ticket(u, ip, "setup")})
        throttle_user.ok(name.lower())
        return start_session(request, u)

    def ticket_of(request, d) -> tuple[dict | None, web.Response | None]:
        t = tickets.get(str(d.get("ticket", "")))
        if not t or t["exp"] < time.monotonic() or t["ip"] != client_ip(request):
            return None, bad("Sessione di accesso scaduta: rifai l'accesso con la password", 401)
        return t, None

    async def login_2fa_setup(request):
        """Primo accesso di un utente a cui il gruppo chiede la doppia verifica: QR da inquadrare."""
        d = await body(request)
        t, err = ticket_of(request, d)
        if err:
            return err
        if t["mode"] != "setup":
            return bad("Richiesta non valida")
        u = store.get_user(t["uid"])
        t["secret"] = t["secret"] or auth.totp_secret()
        uri = auth.totp_uri(t["secret"], u["username"], notify.brand(rx.settings))
        return web.json_response({"secret": t["secret"], "uri": uri, "qr": auth.qr_image(uri)})

    # ---- codice di riserva via email, SMS o WhatsApp (quando l'app di autenticazione non è a portata di mano)
    # Solo per chi ha già la doppia verifica attiva e un recapito scritto nella sua scheda utente. Il codice vale
    # 5 minuti e una volta sola; al massimo 3 invii per accesso e 6 all'ora per utente (contro l'abuso di SMS).
    otp_sends: dict[int, list[float]] = {}

    def mask_email(e: str) -> str:
        user, _, dom = e.partition("@")
        name, _, tld = dom.rpartition(".")
        return f"{user[:1]}•••@{name[:1]}•••.{tld}"

    def mask_phone(p: str) -> str:
        return f"{p[:3]} ••• ••• {p[-2:]}" if len(p) > 6 else "•••"

    def fallback_channels(u: dict) -> list[dict]:
        if not rx.settings.get("mfa_fallback", True):
            return []
        avail = rx.report_channels()
        out = []
        if avail["email"] and u.get("mfa_email"):
            out.append({"channel": "email", "to": mask_email(u["mfa_email"])})
        if u.get("mfa_phone"):
            for ch in ("sms", "whatsapp"):
                if avail[ch]:
                    out.append({"channel": ch, "to": mask_phone(u["mfa_phone"])})
        return out

    async def login_2fa_send(request):
        ip = client_ip(request)
        d = await body(request)
        t, err = ticket_of(request, d)
        if err:
            return err
        if t["mode"] != "verify":
            return bad("Richiesta non valida")
        u = store.get_user(t["uid"])
        if not u or not u["enabled"]:
            return bad("Utente non attivo", 401)
        ch = str(d.get("channel") or "")
        if ch not in {c["channel"] for c in fallback_channels(u)}:
            return bad("Questo modo di ricevere il codice non è disponibile per il tuo utente")
        now = time.monotonic()
        recent = [x for x in otp_sends.get(u["id"], []) if now - x < 3600]
        if t.get("sends", 0) >= 3 or len(recent) >= 6:
            return bad("Troppi codici richiesti: usa un codice di recupero o chiedi all'amministratore", 429)
        if now - t.get("sent_at", 0) < 30:
            return bad("Aspetta qualche secondo prima di chiedere un altro codice", 429)
        code = f"{secrets.randbelow(10 ** 6):06d}"
        recent.append(now)
        otp_sends[u["id"]] = recent
        t.update(sends=t.get("sends", 0) + 1, sent_at=now)    # prenotati prima dell'invio: niente invii in parallelo
        brand = notify.brand(rx.settings)
        text = (f"{brand}: il tuo codice di accesso è {code}. Vale 5 minuti. "
                "Se non stai entrando tu, avvisa subito l'amministratore.")
        if ch == "email":
            errs = await notify.send_email(rx.settings, f"{brand}: codice di accesso", text, to=u["mfa_email"])
            send_err = "; ".join(errs) if errs else None
        else:
            send_err = await report.send_twilio(rx.settings, ch, u["mfa_phone"], text)
        if send_err:
            store.audit(u["username"], ip, "2fa_codice_non_inviato", f"{ch}: {send_err}")
            t["sent_at"] = 0                                      # si può provare subito un altro canale
            return bad("Invio del codice non riuscito: prova un altro modo o un codice di recupero", 502)
        t.update(otp=hashlib.sha256(code.encode()).hexdigest(), otp_exp=now + 300, otp_ch=ch,
                 exp=max(t["exp"], now + 300))
        store.audit(u["username"], ip, "2fa_codice_inviato", ch)
        label = {"email": "per email", "sms": "per SMS", "whatsapp": "su WhatsApp"}[ch]
        return web.json_response({"ok": True, "message": f"Codice inviato {label}: vale 5 minuti"})

    async def login_2fa(request):
        ip = client_ip(request)
        d = await body(request)
        t, err = ticket_of(request, d)
        if err:
            return err
        u = store.get_user(t["uid"])
        if not u or not u["enabled"]:
            return bad("Utente non attivo", 401)
        code = str(d.get("code", "")).strip()
        ukey, ikey = f"u{u['id']}", f"ip:{ip}"
        if throttle_2fa.is_blocked(ukey) or throttle_2fa.is_blocked(ikey):
            tickets.pop(str(d.get("ticket")), None)
            return bad("Troppi codici sbagliati: riprova tra 15 minuti", 429)
        t["tries"] += 1
        if t["tries"] > 6:
            tickets.pop(str(d.get("ticket")), None)
            throttle_user.fail(u["username"].lower())
            return bad("Troppi codici sbagliati: rifai l'accesso", 429)

        async def wrong(msg: str):
            # contato subito (prima di qualsiasi attesa), così anche le richieste in parallelo si fermano
            throttle_2fa.fail(ukey)
            throttle_2fa.fail(ikey)
            store.audit(u["username"], ip, "2fa_errato")
            if throttle_2fa.is_blocked(ukey):
                rx.security_event(f"2fa-{u['id']}", f"Codici di doppia verifica sbagliati per {u['username']}",
                                  "accesso_non_autorizzato", "alta", f"ultimo tentativo da {ip}")
            await asyncio.sleep(0.5)
            return bad(msg, 401)

        if t["mode"] == "setup":
            if not t["secret"]:
                return bad("Prima inquadra il codice QR")
            step = auth.totp_verify(t["secret"], code)
            if not step:
                return await wrong("Codice non valido: controlla l'ora del telefono e riprova")
            codes_ = auth.recovery_codes()
            store.update_user(u["id"], totp_secret=t["secret"], totp_enabled=1, totp_last=step,
                              recovery=[auth.recovery_hash(c) for c in codes_])
            store.audit(u["username"], ip, "2fa_attivata")
            tickets.pop(str(d.get("ticket")), None)
            return start_session(request, store.get_user(u["id"]), {"recovery_codes": codes_})
        # verifica: codice di riserva appena mandato, codice dell'app oppure codice di recupero
        digits = code.replace(" ", "")
        if (t.get("otp") and re.fullmatch(r"\d{6}", digits) and time.monotonic() < t["otp_exp"]
                and hmac.compare_digest(hashlib.sha256(digits.encode()).hexdigest(), t["otp"])):
            store.audit(u["username"], ip, "2fa_codice_riserva", t["otp_ch"])
        elif re.fullmatch(r"\d{6}", digits):
            step = auth.totp_verify(u.get("totp_secret") or "", code, int(u.get("totp_last") or 0))
            if not step:
                return await wrong("Codice non valido o già usato")
            store.update_user(u["id"], totp_last=step)
        elif store.use_recovery_code(u["id"], code):
            store.audit(u["username"], ip, "2fa_codice_recupero", f"ne restano {store.recovery_left(u['id'])}")
        else:
            return await wrong("Codice non valido")
        tickets.pop(str(d.get("ticket")), None)
        throttle_user.ok(u["username"].lower())
        throttle_2fa.ok(ukey)
        return start_session(request, u)

    async def logout(request):
        tok = request.cookies.get(COOKIE)
        if tok:
            store.delete_session(auth.token_hash(tok))
        if request[USER_KEY] and request[USER_KEY]["role"] != "monitor":
            audit(request, "logout")
        resp = web.json_response({"ok": True})
        resp.del_cookie(COOKIE, path="/")
        return resp

    async def me(request):
        u = request[USER_KEY]
        out = public_user(u)
        if u["role"] != "monitor":
            out["mfa_required"] = needs_mfa(u)
            out["recovery_left"] = store.recovery_left(u["id"])
            out["sessions"] = len(store.user_sessions(u["id"]))
        return web.json_response(out)

    def refresh_session(request, u):
        """Dopo un cambio di credenziali le altre sessioni si chiudono: questa resta aperta."""
        tok, th = auth.new_token()
        store.add_session(th, u["id"], cfg.session_days, client_ip(request), request.headers.get("User-Agent", ""))
        return tok

    async def change_my_password(request):
        u = request[USER_KEY]
        if u["role"] == "monitor":
            return bad("Il monitor non ha una password", 403)
        d = await body(request)
        if not auth.verify_password(str(d.get("old", "")), u["pw_hash"]):
            return bad("Password attuale errata")
        new = str(d.get("new", ""))
        err = pw_err(new, u["username"])
        if err:
            return bad(err)
        store.update_user(u["id"], pw_hash=auth.hash_password(new))   # chiude le altre sessioni
        tok = refresh_session(request, u)
        audit(request, "cambio_password")
        resp = web.json_response({"ok": True})
        set_session_cookie(request, resp, tok)
        return resp

    async def change_my_contacts(request):
        """L'utente cambia i suoi recapiti per il codice di riserva: serve la password attuale."""
        u = request[USER_KEY]
        if u["role"] == "monitor":
            return bad("Il monitor non ha recapiti", 403)
        d = await body(request)
        if not auth.verify_password(str(d.get("password", "")), u["pw_hash"]):
            await asyncio.sleep(0.5)
            return bad("Password attuale errata")
        f: dict = {}
        err = mfa_contacts({k: d[k] for k in ("mfa_email", "mfa_phone") if k in d}, f)
        if err:
            return bad(err)
        store.update_user(u["id"], **f)
        audit(request, "recapiti_codice_riserva", ", ".join(f"{k}={'sì' if v else 'tolto'}" for k, v in f.items()))
        return web.json_response(public_user(store.get_user(u["id"])))

    async def logout_others(request):
        u = request[USER_KEY]
        if u["role"] == "monitor":
            return bad("Operazione non disponibile", 403)
        store.end_sessions(u["id"], keep=auth.token_hash(request.cookies.get(COOKIE, "")))
        audit(request, "uscita_altri_dispositivi")
        return web.json_response({"ok": True})

    # ---- doppia verifica dal profilo
    def check_pw(u, d) -> bool:
        return auth.verify_password(str(d.get("password", "")), u.get("pw_hash") or auth.DUMMY_HASH)

    async def my_2fa_setup(request):
        u = request[USER_KEY]
        if u["role"] == "monitor":
            return bad("Operazione non disponibile", 403)
        secret = auth.totp_secret()
        pending_totp[u["id"]] = (secret, time.monotonic() + 600)
        uri = auth.totp_uri(secret, u["username"], notify.brand(rx.settings))
        return web.json_response({"secret": secret, "uri": uri, "qr": auth.qr_image(uri)})

    async def my_2fa_enable(request):
        u = request[USER_KEY]
        d = await body(request)
        p = pending_totp.get(u["id"])
        if not p or p[1] < time.monotonic():
            return bad("Ricomincia: il codice QR è scaduto")
        if not check_pw(u, d):
            return bad("Password errata")
        step = auth.totp_verify(p[0], str(d.get("code", "")))
        if not step:
            return bad("Codice non valido: controlla l'ora del telefono e riprova")
        codes_ = auth.recovery_codes()
        store.update_user(u["id"], totp_secret=p[0], totp_enabled=1, totp_last=step,
                          recovery=[auth.recovery_hash(c) for c in codes_])
        pending_totp.pop(u["id"], None)
        audit(request, "2fa_attivata")
        return web.json_response({"ok": True, "recovery_codes": codes_})

    async def my_2fa_disable(request):
        u = request[USER_KEY]
        d = await body(request)
        if (u["group"].get("require_2fa") or
                (rx.settings.get("mfa_privileged", True) and auth.is_privileged(u.get("perms")))):
            return bad("Il tuo gruppo o i tuoi permessi richiedono la doppia verifica: non si può togliere")
        if not check_pw(u, d):
            return bad("Password errata")
        store.update_user(u["id"], totp_enabled=0, totp_secret=None, recovery=[])
        tok = refresh_session(request, u)
        audit(request, "2fa_disattivata")
        resp = web.json_response({"ok": True})
        set_session_cookie(request, resp, tok)
        return resp

    async def my_2fa_recovery(request):
        u = request[USER_KEY]
        d = await body(request)
        if not u.get("totp_enabled"):
            return bad("Prima attiva la doppia verifica")
        if not check_pw(u, d):
            return bad("Password errata")
        codes_ = auth.recovery_codes()
        store.update_user(u["id"], recovery=[auth.recovery_hash(c) for c in codes_])
        audit(request, "2fa_nuovi_codici")
        return web.json_response({"recovery_codes": codes_})

    def patrols() -> list[str]:
        return [p.strip() for p in str(rx.settings.get("patrols") or "").splitlines() if p.strip()]

    async def meta(_):
        return web.json_response({"outcomes": OUTCOMES, "zone_types": ZONE_TYPES,
                                  "categories": codes.CATEGORY_LABEL,
                                  "permissions": [{"key": k, "label": l, "section": s} for k, l, s in auth.PERMISSIONS],
                                  "patrols": patrols(), "days": schedule.DAYS,
                                  "escalation_minutes": rx.settings.get("escalation_minutes", 0),
                                  "center_name": rx.settings.get("center_name", ""),
                                  "node": rx.node_info(), "version": __version__})

    async def brand_info(_):
        """Pubblico: solo il nome della centrale, per la pagina di accesso."""
        return web.json_response({"name": "Vegl-IO", "center_name": rx.settings.get("center_name", ""),
                                  "banner": rx.settings.get("login_banner", ""),
                                  "password_min": int(rx.settings.get("password_min_length") or 12)})

    async def service_worker(_):
        return web.FileResponse(STATIC / "sw.js", headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})

    # ---- eventi
    @need("events.view")
    async def events(request: web.Request):
        q = request.query
        try:
            rows = store.list_events(
                limit=min(int(q.get("limit", 200)), 1000),
                before_id=int(q["before"]) if q.get("before") else None,
                unacked_only=q.get("unacked") == "1",
                account=q.get("account") or None, accounts=scope(request),
            )
        except ValueError:
            return bad("Parametri non validi")
        return web.json_response(rows)

    def push_event_update(eids):
        rows = [store.get_event(i) for i in eids]
        rx.broadcast({"type": "update", "events": [r for r in rows if r]})
        rx.schedule_accounts()

    @need("events.view")
    async def event_get(request):
        e = visible_event(request, event_id(request))
        if not e:
            return bad("Evento non trovato", 404)
        cust = store.customer_by_account(e["account"])
        if cust:
            cust = customer_out(cust, request)
        recent = store.list_events(limit=15, account=e["account"])
        return web.json_response({"event": e, "notes": store.notes(e["id"]), "customer": cust,
                                  "recent": recent, "dispatches": store.list_dispatches(event_id=e["id"]),
                                  "media": [dict(m, url=f"/api/media/{m['id']}") for m in store.list_media(e["id"])]})

    @need("dispatch")
    async def event_nearest(request):
        """Guardie per l'allarme, dalla più vicina all'impianto. Solo distanze, mai le coordinate delle guardie:
        le posizioni le vede soltanto chi segue tutti gli impianti."""
        e = visible_event(request, event_id(request))
        if not e:
            return bad("Evento non trovato", 404)
        if not has(request, "guards.manage") or scope(request) is not None:
            return bad("Le distanze delle guardie sono visibili solo a chi segue tutti gli impianti", 403)
        tried = {d["guard_id"] for d in store.list_dispatches(event_id=e["id"]) if d.get("guard_id")}
        r = rx.nearest_guards(e["account"], exclude=tried)
        return web.json_response({"has_place": r["place"] is not None, "guards": r["guards"],
                                  "auto": bool(rx.settings.get("auto_dispatch"))})

    @need("events.view")
    async def media_get(request):
        """Immagine allegata a un evento (solo per chi ha fatto l'accesso, mai in cache condivisa)."""
        m = store.get_media(int(request.match_info["id"]))
        root = rx.smtp.media_dir.resolve()
        path = (root / m["path"]).resolve() if m else None
        if not m or root not in path.parents or not path.is_file() or not visible_event(request, m["event_id"]):
            return bad("Immagine non trovata", 404)
        return web.FileResponse(path, headers={
            "Content-Type": m["mime"], "Cache-Control": "private, max-age=86400",
            "Content-Disposition": f'inline; filename="{re.sub(r"[^A-Za-z0-9._-]", "_", m["name"]) or "immagine"}"'})

    # ---- accesso SMTP degli impianti (telecamere, NVR, centrali che inviano email)
    def smtp_out(c: dict) -> dict:
        return {"username": c["account"], "login": store.smtp_login(c["id"]), "server": rx.smtp.info()}

    def visible_customer(request, cid: int) -> dict | None:
        c = store.get_customer(cid)
        return c if c and sees(request, c["account"]) else None

    @need("customers.view")
    async def customer_smtp_get(request):
        c = visible_customer(request, int(request.match_info["id"]))
        if not c:
            return bad("Cliente non trovato", 404)
        return web.json_response(smtp_out(c))

    @need("customers.secrets")
    async def customer_smtp_new(request):
        c = visible_customer(request, int(request.match_info["id"]))
        if not c:
            return bad("Cliente non trovato", 404)
        pw = smtp.new_password()
        store.set_smtp_login(c["id"], auth.hash_password(pw), who(request))
        audit(request, "smtp_password", f"{c['account']} {c['name']}")
        return web.json_response({**smtp_out(c), "password": pw})     # mostrata una volta sola

    @need("customers.secrets")
    async def customer_smtp_delete(request):
        c = visible_customer(request, int(request.match_info["id"]))
        if not c:
            return bad("Cliente non trovato", 404)
        store.set_smtp_login(c["id"], None)
        audit(request, "smtp_disattivato", f"{c['account']} {c['name']}")
        return web.json_response(smtp_out(c))

    async def smtp_info(request):
        if not (has(request, "receivers") or has(request, "customers.view")):
            return bad("Operazione non permessa al tuo gruppo", 403)
        return web.json_response(rx.smtp.info())

    @need("events.handle")
    async def event_take(request):
        if not visible_event(request, event_id(request)):
            return bad("Evento non trovato", 404)
        e = store.take(event_id(request), who(request))
        audit(request, "presa_in_carico", f"evento {e['id']} {e['site']} {e['description']}")
        push_event_update([e["id"]])
        return web.json_response(e)

    @need("events.handle")
    async def event_close(request):
        if not visible_event(request, event_id(request)):
            return bad("Evento non trovato", 404)
        d = await body(request)
        outcome = d.get("outcome", "")
        if outcome not in OUTCOMES or outcome == "bulk":
            return bad("Scegli l'esito")
        note = str(d.get("note", "")).strip()[:2000]
        ids = store.close_event(event_id(request), who(request), outcome, note)
        audit(request, "chiusura", f"evento {event_id(request)} esito {outcome} {note}")
        push_event_update(ids)
        for i in ids:
            rx.maybe_auto_report(i)
        return web.json_response({"ok": True, "ids": ids})

    # ---- rapporto d'intervento al cliente
    @need("events.handle")
    async def event_report_get(request):
        """Bozza del rapporto, destinatari dalla scheda del cliente, canali pronti e invii già fatti."""
        e = visible_event(request, event_id(request))
        if not e:
            return bad("Evento non trovato", 404)
        cust = store.customer_by_account(e["account"])
        if not cust:
            return bad("Questo impianto non ha una scheda cliente: aggiungila per mandare il rapporto", 404)
        draft = rx.report_draft(e, cust)
        return web.json_response({
            **draft, "recipients": report.recipients(cust, str(rx.settings.get("phone_prefix") or "+39")),
            "channels": rx.report_channels(), "auto": bool(cust.get("report_auto")),
            "photos": [{"id": m["id"], "name": m["name"], "url": f"/api/media/{m['id']}"}
                       for m in store.list_media(e["id"])],
            "sent": store.list_customer_reports(e["id"])})

    @need("events.handle")
    async def event_report_send(request):
        """Manda il rapporto (testo rivisto dall'operatore) ai destinatari scelti tra quelli della scheda."""
        e = visible_event(request, event_id(request))
        if not e:
            return bad("Evento non trovato", 404)
        if not rx.writable:
            return bad("Nodo di riserva in sola lettura", 503)
        cust = store.customer_by_account(e["account"])
        if not cust:
            return bad("Questo impianto non ha una scheda cliente", 404)
        b = await body(request)
        text = str(b.get("text") or "").strip()[:6000]
        short = str(b.get("short") or "").strip()[:1500] or text[:report.SHORT_MAX]
        subject = " ".join(str(b.get("subject") or "").split())[:200]
        if not text:
            return bad("Il testo del rapporto è vuoto")
        if not subject:
            subject = rx.report_draft(e, cust)["subject"]
        # solo destinatari della scheda del cliente: dalla sala non si scrive a numeri o indirizzi qualsiasi
        allowed = report.recipients(cust, str(rx.settings.get("phone_prefix") or "+39"))
        want = b.get("to") if isinstance(b.get("to"), list) else []
        items, seen = [], set()
        for it in want:
            if not isinstance(it, dict):
                continue
            ch, to = str(it.get("channel") or ""), str(it.get("to") or "").strip()
            if ch in allowed and to in allowed[ch] and (ch, to) not in seen:
                seen.add((ch, to))
                items.append((ch, to))
        if not items:
            return bad("Scegli almeno un destinatario (si prendono dalla scheda del cliente)")
        attachments, total = [], 0
        if any(ch == "email" for ch, _ in items):
            media_ids = {int(x) for x in (b.get("photos") or []) if str(x).isdigit()}
            signatures = {d["signature_id"] for d in store.list_dispatches(event_id=e["id"]) if d.get("signature_id")}
            root = rx.smtp.media_dir.resolve()
            for m0 in store.list_media(e["id"]):
                m = store.get_media(m0["id"]) if m0["id"] in media_ids else None
                if not m:
                    continue
                path = (root / m["path"]).resolve()
                if root not in path.parents or not path.is_file():
                    continue
                data = path.read_bytes()
                total += len(data)
                if total > 15 * 1024 * 1024:
                    return bad("Foto troppo pesanti per un'email (massimo 15 MB in tutto)")
                # nomi neutri: il nome del file può contenere quello della guardia, che al cliente non va
                mime = m["mime"] or "image/jpeg"
                ext = {"image/png": ".png", "image/webp": ".webp", "image/gif": ".gif"}.get(mime, ".jpg")
                name = "firma.png" if m["id"] in signatures else f"foto-{sum(1 for a in attachments if a[0].startswith('foto-')) + 1}{ext}"
                attachments.append((name, mime, data))
        rows = await rx.send_customer_report(e, items, subject, text, short, attachments, who(request))
        audit(request, "rapporto_cliente", f"evento {e['id']}: " + ", ".join(
            f"{r['channel']} {r['recipient']} {'ok' if r['ok'] else 'errore'}" for r in rows))
        return web.json_response({"sent": rows, "all": store.list_customer_reports(e["id"])})

    @need("customers.edit")
    async def geocode_lookup(request):
        """«Trova la posizione» nella scheda: via e città al servizio di posizione, nient'altro."""
        url = str(rx.settings.get("geocoder_url") or "")
        if not url:
            return bad("Calcolo della posizione spento nelle impostazioni (Notifiche › Posizione degli impianti)")
        b = await body(request)
        street, city = str(b.get("address") or "").strip(), str(b.get("city") or "").strip()
        if not street or not city:
            return bad("Scrivi indirizzo e città")
        try:
            found = await rx.geocoder.lookup(url, street, city, str(rx.settings.get("geocoder_country") or ""))
        except geocode.GeoError as err:
            return bad(str(err), 502)
        if not found:
            return bad("Indirizzo non trovato: controlla via e città, oppure copia la posizione da una mappa", 404)
        return web.json_response(found)

    @need("events.handle")
    async def event_note(request):
        d = await body(request)
        text = str(d.get("text", "")).strip()[:2000]
        if not text:
            return bad("Scrivi la nota")
        e = visible_event(request, event_id(request))
        if not e:
            return bad("Evento non trovato", 404)
        n = store.add_note(e["id"], who(request), text)
        audit(request, "nota", f"evento {e['id']}: {text}")
        rx.broadcast({"type": "note", "note": n, "account": e["account"]})
        return web.json_response(n)

    @need("events.handle")
    async def ack(request: web.Request):         # chiusura rapida (compatibilità)
        if not visible_event(request, event_id(request)):
            return bad("Evento non trovato", 404)
        ids = store.close_event(event_id(request), who(request), "verified_ok")
        audit(request, "chiusura", f"evento {event_id(request)} esito verified_ok")
        push_event_update(ids)
        return web.json_response({"ok": True, "ids": ids})

    @need("events.bulk")
    async def ack_all(request):
        d = await body(request)
        note = str(d.get("note", "")).strip()[:2000]
        ids = store.close_event(None, who(request), "bulk", note, accounts=scope(request))
        audit(request, "chiusura_in_blocco", f"{len(ids)} eventi {note}")
        push_event_update(ids)
        return web.json_response({"ok": True, "ids": ids})

    def scoped_status(request) -> list[dict]:
        sc = scope(request)
        st = rx.account_status()
        return st if sc is None else [a for a in st if a["account"] in sc]

    @need("events.view")
    async def accounts(request):
        return web.json_response(scoped_status(request))

    # ---- report
    def local_day_start(d: date) -> datetime:
        return datetime.combine(d, dtime(0), rx.tz)

    def day_start(s: str | None, add_days: int = 0) -> str | None:
        """'2026-12-20' -> inizio del giorno nell'ora della centrale, in UTC ISO."""
        if not s:
            return None
        try:
            d = date.fromisoformat(s) + timedelta(days=add_days)
        except ValueError:
            return None
        return local_day_start(d).astimezone(timezone.utc).isoformat(timespec="seconds")

    def report_rows(request) -> list[dict]:
        q = request.query
        return store.search_events(
            day_start(q.get("from")), day_start(q.get("to"), 1), q.get("account") or None,
            q.get("category") or None, q.get("outcome") or None, (q.get("q") or "").strip() or None,
            accounts=scope(request))

    @need("reports")
    async def report_stats(request):
        q = request.query
        rows = report_rows(request)
        by_cat, by_out, handle, by_site, by_op = {}, {}, [], {}, {}
        for r in rows:
            by_cat[r["category"]] = by_cat.get(r["category"], 0) + 1
            if r["outcome"]:
                by_out[r["outcome"]] = by_out.get(r["outcome"], 0) + 1
            if r["category"] not in ATTENTION or r["in_test"]:
                continue
            s = by_site.setdefault(r["account"], {"account": r["account"], "site": r["site"], "alarms": 0,
                                                  "false": 0, "real": 0, "open": 0})
            s["alarms"] += 1
            s["false"] += r["outcome"] in ("false", "user_error")
            s["real"] += r["outcome"] == "real"
            s["open"] += not r["acked_at"]
            if r["acked_at"] and r["outcome"] != "bulk":
                a, b = parse_iso(r["received_at"]), parse_iso(r["taken_at"] or r["acked_at"])
                if a and b:
                    handle.append((b - a).total_seconds())
                    op = by_op.setdefault(r["taken_by"] or r["acked_by"] or "?", {"user": r["taken_by"] or r["acked_by"],
                                                                                    "handled": 0, "secs": 0.0})
                    op["handled"] += 1
                    op["secs"] += (b - a).total_seconds()
        arrivals = []
        sc = scope(request)
        disp = [d for d in store.list_dispatches(since=day_start(q.get("from")), until=day_start(q.get("to"), 1))
                if sc is None or d["account"] in sc]
        for d in disp:
            a, b = parse_iso(d["sent_at"]), parse_iso(d["arrived_at"])
            if a and b:
                arrivals.append((b - a).total_seconds())
        stats = {"total": len(rows), "by_category": by_cat, "by_outcome": by_out,
                 "avg_take_seconds": round(sum(handle) / len(handle)) if handle else None,
                 "dispatches": len(disp),
                 "avg_arrival_seconds": round(sum(arrivals) / len(arrivals)) if arrivals else None,
                 "by_site": sorted(by_site.values(), key=lambda s: -s["alarms"])[:50],
                 "by_operator": sorted(({"user": o["user"], "handled": o["handled"],
                                         "avg_take_seconds": round(o["secs"] / o["handled"])}
                                        for o in by_op.values()), key=lambda o: -o["handled"]),
                 "truncated": len(rows) >= 5000}
        return web.json_response({"stats": stats, "events": rows[:1000]})

    @need("reports")
    async def report_csv(request):
        rows = report_rows(request)
        buf = io.StringIO()
        w = SafeCsv(buf)
        w.writerow(["ID", "Ricevuto (UTC)", "Account", "Cliente", "Tipo", "Codice", "Evento", "Area", "Zona",
                    "Nome zona", "Utente", "Test", "Preso da", "Preso alle", "Chiuso da", "Chiuso alle", "Esito",
                    "Ricevitore"])
        for r in rows:
            w.writerow([r["id"], r["received_at"], r["account"], r["site"],
                        codes.CATEGORY_LABEL.get(r["category"], r["category"]), r["code"], r["description"],
                        r["area"], r["zone"], r["zone_name"], r["user"], "sì" if r["in_test"] else "",
                        r["taken_by"], r["taken_at"], r["acked_by"], r["acked_at"],
                        OUTCOMES.get(r["outcome"], r["outcome"] or ""), r.get("rx") or ""])
        audit(request, "export_csv", f"{len(rows)} righe")
        name = f"eventi-{datetime.now().strftime('%Y%m%d-%H%M')}.csv"
        return web.Response(body=("\ufeff" + buf.getvalue()).encode("utf-8"),
                            content_type="text/csv", charset="utf-8",
                            headers={"Content-Disposition": f'attachment; filename="{name}"'})

    # ---- clienti
    def validate_customer(d: dict) -> tuple[dict | None, str | None]:
        acc = str(d.get("account", "")).strip().upper()
        if not ACCOUNT_RE.match(acc) or acc == SYSTEM_ACCOUNT:
            return None, "Account non valido: da 1 a 16 cifre (0-9 e A-F)"
        if not str(d.get("name", "")).strip():
            return None, "Il nome del cliente è obbligatorio"
        key = str(d.get("aes_key") or "").strip()
        if key and key != MASK:
            try:
                rxmod.dc09.parse_key(key)
            except ValueError as e:
                return None, str(e)
        try:
            sup = int(d.get("supervision_timeout") or 0)
            if sup < 0:
                raise ValueError
        except (TypeError, ValueError):
            return None, "Supervisione: numero di secondi non valido"
        for kind, label in (("zones", "zona"), ("users", "utente"), ("partitions", "partizione")):
            items = d.get(kind, [])
            if not isinstance(items, list):
                return None, f"Elenco {kind} non valido"
            seen = set()
            for it in items:
                if not isinstance(it, dict):
                    return None, f"Elenco {kind} non valido"
                n = norm_num(it.get("number"))
                if not n and not str(it.get("name", "")).strip():
                    continue
                if not n:
                    return None, f"Manca il numero di una {label}"
                if n in seen:
                    return None, f"Numero {label} {n} ripetuto"
                if kind == "zones" and it.get("type", "") not in ZONE_TYPES:
                    return None, f"Tipo zona non valido: {it.get('type')}"
                seen.add(n)
        cl = d.get("contact_list", [])
        if not isinstance(cl, list) or not all(isinstance(x, dict) for x in cl):
            return None, "Rubrica non valida"
        d = dict(d, account=acc, aes_key=key, supervision_timeout=sup, contact_list=cl)
        # orari di apertura e controlli (solo se il modulo li manda)
        if "schedule" in d:
            d["schedule"], err = schedule.validate(d.get("schedule"))
            if err:
                return None, err
        if "closed_days" in d:
            d["closed_days"], err = schedule.validate_closed_days(d.get("closed_days"))
            if err:
                return None, err
        if "cameras" in d:
            d["cameras"], err = schedule.validate_cameras(d.get("cameras"))
            if err:
                return None, err
        if "schedule_grace" in d:
            try:
                g = int(d["schedule_grace"] if d["schedule_grace"] not in ("", None) else 30)
                if not 0 <= g <= 720:
                    raise ValueError
            except (TypeError, ValueError):
                return None, "Tolleranza orari: da 0 a 720 minuti"
            d["schedule_grace"] = g
        if "check_open" in d:
            d["check_open"] = bool(d["check_open"])
        # da dove viene la posizione lo decide il server, mai il modulo
        for k in ("pos_source", "pos_label", "pos_key"):
            d.pop(k, None)
        prefix = str(rx.settings.get("phone_prefix") or "+39")
        if "report_emails" in d:
            em = report.split_emails(d.get("report_emails"))
            bad_em = [e for e in em if not report.EMAIL_RE.match(e)]
            if bad_em:
                return None, f"Email per il rapporto non valida: {bad_em[0]}"
            if len(em) > report.MAX_TO:
                return None, f"Al massimo {report.MAX_TO} email per il rapporto"
            d["report_emails"] = ", ".join(em)
        for k, label in (("report_phones", "SMS"), ("report_whatsapp", "WhatsApp")):
            if k in d:
                ph = report.split_phones(d.get(k))
                bad_ph = [p for p in ph if not report.norm_phone(p, prefix)]
                if bad_ph:
                    return None, f"Numero {label} non valido: {bad_ph[0]} (es. 333 1234567 o +39 333 1234567)"
                if len(ph) > report.MAX_TO:
                    return None, f"Al massimo {report.MAX_TO} numeri {label}"
                d[k] = ", ".join(report.norm_phone(p, prefix) for p in ph)
        if "report_auto" in d:
            d["report_auto"] = bool(d["report_auto"])
        return d, None

    def customer_out(c: dict, request) -> dict:
        c = dict(c)
        if not has(request, "customers.secrets"):
            c["aes_key"] = MASK if c.get("aes_key") else ""
        c["camera_list"] = schedule.parse_cameras(c.get("cameras"))
        sched = schedule.parse(c.get("schedule"))
        c["today"] = schedule.describe_day(sched, schedule.parse_closed(c.get("closed_days")),
                                           rx.now_local().date(), rx.tz)
        return c

    @need("customers.view")
    async def customers_list(request):
        status = {a["account"]: a for a in scoped_status(request)}
        sc = scope(request)
        out = []
        for c in store.list_customers():
            if sc is not None and c["account"] not in sc:
                continue
            c = customer_out(c, request)
            c["status"] = status.get(c["account"])
            out.append(c)
        unregistered = [a for a in status.values() if not a["registered"]]
        return web.json_response({"customers": out, "unregistered": unregistered, "zone_types": ZONE_TYPES})

    @need("customers.view")
    async def customer_get(request):
        c = visible_customer(request, int(request.match_info["id"]))
        if not c:
            return bad("Cliente non trovato", 404)
        return web.json_response(customer_out(c, request))

    async def _save_customer(request, cid):
        d, err = validate_customer(await body(request))
        if err:
            return bad(err)
        if not sees(request, d["account"]):
            return bad("Questo account non è tra gli impianti del tuo gruppo", 403)
        if d.get("aes_key") == MASK or (not has(request, "customers.secrets") and cid):
            d.pop("aes_key", None)           # senza il permesso la chiave resta quella che c'è
        elif not has(request, "customers.secrets"):
            d["aes_key"] = ""
        # posizione: cambiata a mano = «manual» (il calcolo dall'indirizzo non la tocca più); tolta = si ricalcola
        old = store.get_customer(cid) if cid else None
        if "lat" in d or "lon" in d:
            lat, lon = coord(d.get("lat"), 90), coord(d.get("lon"), 180)
            if lat is None or lon is None:
                d.update(lat=None, lon=None, pos_source="", pos_label="", pos_key="")
            elif isinstance(d.get("pos_auto"), str) and d["pos_auto"]:
                # trovata col pulsante «Trova la posizione»: resta calcolata (la guardia potrà correggerla)
                d.update(pos_source="auto", pos_label=d["pos_auto"][:240],
                         pos_key=geocode.address_key(d.get("address"), d.get("city")))
            elif not old or (lat, lon) != (old.get("lat"), old.get("lon")):
                d.update(pos_source="manual", pos_label="")
        d.pop("pos_auto", None)
        try:
            cid = store.save_customer(d, cid)
        except sqlite3.IntegrityError:
            return bad(f"Esiste già un cliente con account {d['account']}", 409)
        audit(request, "cliente_salvato", f"{d['account']} {d['name']}")
        rx.reload_customers()
        rx.schedule_accounts()
        rx.geo_wake.set()
        return web.json_response(customer_out(store.get_customer(cid), request))

    @need("customers.edit")
    async def customer_create(request):
        return await _save_customer(request, None)

    @need("customers.edit")
    async def customer_update(request):
        cid = int(request.match_info["id"])
        if not visible_customer(request, cid):
            return bad("Cliente non trovato", 404)
        return await _save_customer(request, cid)

    @need("customers.delete")
    async def customer_delete(request):
        cid = int(request.match_info["id"])
        c = visible_customer(request, cid)
        if not c:
            return bad("Cliente non trovato", 404)
        store.delete_customer(cid)
        audit(request, "cliente_eliminato", f"{c['account']} {c['name']}")
        rx.reload_customers()
        rx.schedule_accounts()
        return web.json_response({"ok": True})

    @need("customers.notes")
    async def customer_test(request):
        cid = int(request.match_info["id"])
        c = visible_customer(request, cid)
        if not c:
            return bad("Cliente non trovato", 404)
        d = await body(request)
        try:
            hours = float(d.get("hours", 0))
            if not 0 <= hours <= 24 * 30:
                raise ValueError
        except (TypeError, ValueError):
            return bad("Durata non valida (da 0 a 720 ore)")
        until = (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat(timespec="seconds") if hours else None
        store.set_test_until(cid, until)
        rx.reload_customers()
        rx._synthetic(c["account"], "TEST" if until else "TEND",
                      f"Modalità test attivata da {who(request)} per {hours:g} ore" if until
                      else f"Modalità test terminata da {who(request)}", "info")
        audit(request, "modalita_test", f"{c['account']} {c['name']} ore={hours:g}")
        rx.schedule_accounts()
        return web.json_response({"ok": True, "test_until": until})

    # ---- avvisi temporanei sull'impianto (es. "cliente in ferie fino al 6/1, chiavi dal vicino")
    @need("customers.notes")
    async def notice_add(request):
        c = visible_customer(request, int(request.match_info["id"]))
        if not c:
            return bad("Cliente non trovato", 404)
        d = await body(request)
        text = str(d.get("text", "")).strip()[:500]
        if not text:
            return bad("Scrivi l'avviso")
        try:
            hours = float(d.get("hours") or 0)
            if not 0 <= hours <= 24 * 366:
                raise ValueError
        except (TypeError, ValueError):
            return bad("Durata non valida")
        until = (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat(timespec="seconds") if hours else None
        n = store.add_notice(c["id"], text, until, who(request))
        audit(request, "avviso_aggiunto", f"{c['account']} {c['name']}: {text}")
        rx.broadcast({"type": "notices", "account": c["account"]})
        return web.json_response(n)

    @need("customers.notes")
    async def notice_delete(request):
        n = store.get_notice(int(request.match_info["id"]))
        if not n or not sees(request, n["account"]):
            return bad("Avviso non trovato", 404)
        store.delete_notice(n["id"])
        audit(request, "avviso_tolto", f"{n['account']} {n['name']}: {n['text']}")
        rx.broadcast({"type": "notices", "account": n["account"]})
        return web.json_response({"ok": True})

    # ---- interventi delle pattuglie
    def push_dispatch(disp: dict):
        rx.broadcast({"type": "dispatch", "dispatch": disp})

    @need("dispatch")
    async def event_dispatch(request):
        e = visible_event(request, event_id(request))
        if not e:
            return bad("Evento non trovato", 404)
        d = await body(request)
        if d.get("guard_id"):
            # guardia con l'app: riceve l'incarico sul telefono
            try:
                gid = int(d["guard_id"])
            except (TypeError, ValueError):
                return bad("Guardia non valida")
            g = next((x for x in store.guard_users() if x["id"] == gid), None)
            if not g:
                return bad("Guardia non trovata o disattivata", 404)
            disp = store.assign_dispatch(e, g, who(request))
            audit(request, "pattuglia_inviata", f"evento {e['id']} {e['site']}: {disp['patrol']} (app)")
            push_dispatch(disp)
            push_guard_job(disp)
            push_guards()
            return web.json_response(disp)
        patrol = str(d.get("patrol", "")).strip()[:80]
        if not patrol:
            return bad("Scegli la guardia o scrivi la pattuglia da inviare")
        disp = store.add_dispatch(e, patrol, who(request))
        audit(request, "pattuglia_inviata", f"evento {e['id']} {e['site']}: {patrol}")
        push_dispatch(disp)
        return web.json_response(disp)

    def visible_dispatch(request, did: int) -> dict | None:
        d = store.get_dispatch(did)
        return d if d and sees(request, d["account"]) else None

    @need("dispatch")
    async def dispatch_arrive(request):
        if not visible_dispatch(request, int(request.match_info["id"])):
            return bad("Intervento non trovato", 404)
        d = store.dispatch_arrived(int(request.match_info["id"]), who(request))
        audit(request, "pattuglia_arrivata", f"{d['site']}: {d['patrol']}")
        push_dispatch(d)
        push_guard_job(d)
        return web.json_response(d)

    @need("dispatch")
    async def dispatch_end(request):
        if not visible_dispatch(request, int(request.match_info["id"])):
            return bad("Intervento non trovato", 404)
        report_text = str((await body(request)).get("report", "")).strip()[:2000]
        d = store.dispatch_end(int(request.match_info["id"]), who(request), report_text)
        audit(request, "intervento_concluso", f"{d['site']}: {d['patrol']} {report_text}")
        push_dispatch(d)
        push_guard_job(d)
        rx.maybe_auto_report(d["event_id"])
        return web.json_response(d)

    # ---- guardie: app delle guardie (permesso «guard»: solo i propri interventi e giri)
    # Il telefono lavora anche senza rete: ogni azione porta l'ora in cui è stata fatta («at») e, dove
    # serve, un identificativo scelto dal telefono («client_id»), così il reinvio non duplica niente.
    def me_user(request) -> dict:
        return request[USER_KEY]

    def guard_name(u: dict) -> str:
        return u.get("full_name") or u["username"]

    def num(v, lo: float, hi: float) -> float | None:
        try:
            x = float(v)
        except (TypeError, ValueError):
            return None
        return x if lo <= x <= hi else None

    def when(v, floor: str | None = None) -> str | None:
        """Ora di un'azione fatta sul telefono: mai nel futuro, mai prima di `floor` (es. l'invio)."""
        t = store_parse_ts(v)
        if t is None:
            return None
        t = min(t, datetime.now(timezone.utc))
        f = parse_iso(floor)
        if f and t < f:
            t = f
        return t.isoformat(timespec="seconds")

    def client_key(b: dict) -> tuple[str | None, str | None]:
        cid = str(b.get("client_id") or "").strip()[:80]
        if not cid:
            return None, None
        if len(cid) < 8:
            return None, "Identificativo non valido"
        return cid, None

    guard_job = rx.guard_job

    def push_guard_job(d: dict):
        if d.get("guard_id"):
            rx.broadcast({"type": "assignment", "to": d["guard_id"], "job": guard_job(d)})

    def push_guards():
        rx.broadcast({"type": "guards"})

    def push_run(run: dict):
        r = store.get_round(run["round_id"]) or {}
        rx.broadcast({"type": "round_run", "run": run, "account": r.get("account") or ""})

    def own_dispatch(request) -> dict | None:
        d = store.get_dispatch(int(request.match_info["id"]))
        return d if d and d.get("guard_id") == me_user(request)["id"] else None

    def point_check(code: str) -> str:
        """Impronta del codice di un punto: il telefono riconosce il QR giusto anche senza rete,
        senza conoscere i codici (che sono solo nei QR attaccati sul posto)."""
        return hashlib.sha256(code.encode()).hexdigest()

    def round_for_guard(r: dict) -> dict:
        return {"id": r["id"], "name": r["name"], "account": r["account"], "notes": r["notes"],
                "every_minutes": r["every_minutes"], "max_minutes": r["max_minutes"],
                "from_time": r.get("from_time") or "", "to_time": r.get("to_time") or "", "days": r.get("days") or "",
                "points": [dict({k: p[k] for k in ("id", "position", "name", "lat", "lon", "radius", "notes")},
                                qr_hash=point_check(p["code"])) for p in r["points"]]}

    @need("guard")
    async def guard_state(request):
        """Tutto lo stato della guardia: l'app lo rilegge a ogni avvio e a ogni ricollegamento."""
        u = me_user(request)
        return web.json_response({
            "api": GUARD_API,
            "user": {"id": u["id"], "username": u["username"], "full_name": guard_name(u)},
            "shift": store.open_shift(u["id"]),
            "jobs": [guard_job(d) for d in store.guard_dispatches(u["id"])],
            "rounds": [round_for_guard(r) for r in store.list_rounds(enabled_only=True)],
            "run": store.open_run(u["id"]),
            "position_seconds": rx.setting_int("guard_position_seconds", 10),
            "position_seconds_job": rx.setting_int("guard_position_seconds_job", 5),
            "chat": [chat_out(m, True) for m in store.chat_list(u["id"], limit=30)],
            "chat_unread": store.chat_unread(True, u["id"]).get(u["id"], 0),
            "rota": rota_for_guard(u["id"]),
            "report_choices": [x.strip()[:120] for x in str(rx.settings.get("guard_report_choices") or "").splitlines()
                               if x.strip()][:20],
            "center_name": rx.settings.get("center_name", ""),
        })

    @need("guard")
    async def guard_shift_start(request):
        u = me_user(request)
        d = await body(request)
        had = store.open_shift(u["id"])
        s = store.shift_start(u["id"], str(d.get("device", "")), when(d.get("at")))
        if not had:
            audit(request, "servizio_iniziato", guard_name(u))
            push_guards()
        return web.json_response(s)

    def close_run(run: dict, note: str, at: str | None) -> dict:
        run, closed = store.run_end(run["id"], note, at)
        if closed:
            push_run(run)
            rx.round_incomplete(run)
        return run

    @need("guard")
    async def guard_shift_end(request):
        u = me_user(request)
        d = await body(request)
        at = when(d.get("at"))
        run = store.open_run(u["id"])
        if run:
            close_run(run, "Giro chiuso a fine servizio", when(d.get("at"), run["started_at"]))
        s = store.shift_end(u["id"], at)
        if s:
            audit(request, "servizio_finito", guard_name(u))
            push_guards()
        return web.json_response(s or {})

    @need("guard")
    async def guard_positions(request):
        u = me_user(request)
        d = await body(request)
        pts = []
        for p in (d.get("points") or [])[:500]:
            if not isinstance(p, dict):
                continue
            lat, lon = num(p.get("lat"), -90, 90), num(p.get("lon"), -180, 180)
            if lat is None or lon is None or not p.get("at"):
                continue
            pts.append({"at": str(p["at"])[:40], "lat": round(lat, 6), "lon": round(lon, 6),
                        "acc": num(p.get("acc"), 0, 100000), "speed": num(p.get("speed"), 0, 500),
                        "battery": int(p["battery"]) if isinstance(p.get("battery"), int) and 0 <= p["battery"] <= 100
                        else None})
        # si salvano solo i punti presi durante un servizio (anche se arrivano dopo, a servizio finito)
        last = store.add_positions(u["id"], pts) if pts else None
        if last:
            rx.broadcast({"type": "guard_pos", "user_id": u["id"], "name": guard_name(u), "pos": last})
        return web.json_response({"ok": True, "saved": bool(last), "off_duty": store.open_shift(u["id"]) is None})

    @need("guard")
    async def guard_job_accept(request):
        d = own_dispatch(request)
        if not d:
            return bad("Intervento non trovato", 404)
        b = await body(request)
        first = not d.get("accepted_at")
        d = store.dispatch_accept(d["id"], who(request), when(b.get("at"), d["sent_at"]))
        if first and d.get("accepted_at"):
            audit(request, "intervento_accettato", f"{d['site']}: {d['patrol']}")
            push_dispatch(d)
            push_guard_job(d)
        return web.json_response(guard_job(d))

    @need("guard")
    async def guard_job_arrive(request):
        d = own_dispatch(request)
        if not d:
            return bad("Intervento non trovato", 404)
        b = await body(request)
        at = when(b.get("at"), d["sent_at"])
        lat, lon = num(b.get("lat"), -90, 90), num(b.get("lon"), -180, 180)
        first = not d.get("arrived_at")
        if not d.get("accepted_at"):
            store.dispatch_accept(d["id"], who(request), at)
        d = store.dispatch_arrived_at(d["id"], who(request), lat, lon, at)
        if first and d.get("arrived_at"):
            if lat is not None and lon is not None and store.set_customer_position(d["account"], lat, lon):
                audit(request, "posizione_impianto", f"{d['site']}: presa dalla guardia all'arrivo")
                rx.reload_customers()
                rx.broadcast({"type": "customers"})
            audit(request, "pattuglia_arrivata", f"{d['site']}: {d['patrol']}")
            push_dispatch(d)
            push_guard_job(d)
        return web.json_response(guard_job(d))

    SIGNATURE_MAX = 300 * 1024

    def save_signature(d: dict, u: dict, raw) -> tuple[int | None, str | None]:
        """Firma disegnata sul telefono (PNG in base64): va tra le immagini dell'allarme."""
        if not raw:
            return None, None
        try:
            data = base64.b64decode(str(raw), validate=True)
        except (ValueError, binascii.Error):
            return None, "Firma non leggibile"
        if len(data) > SIGNATURE_MAX or photo_ext(data) != "png":
            return None, "Firma non valida (immagine PNG fino a 300 KB)"
        media_dir = rx.smtp.media_dir
        folder = media_dir / datetime.now(timezone.utc).strftime("%Y-%m")
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"firma-{d['id']}-{secrets.token_hex(6)}.png"
        path.write_bytes(data)
        mid = store.add_media_item(d["event_id"], {"name": f"Firma {guard_name(u)}.png", "mime": "image/png",
                                                   "size": len(data), "path": str(path.relative_to(media_dir))})
        store.set_dispatch_signature(d["id"], mid)
        return mid, None

    @need("guard")
    async def guard_job_end(request):
        d = own_dispatch(request)
        if not d:
            return bad("Intervento non trovato", 404)
        b = await body(request)
        if d.get("ended_at"):
            return web.json_response(guard_job(d))        # già chiuso (reinvio, o chiuso dalla centrale)
        report_text = str(b.get("report", "")).strip()[:2000]
        if not report_text:
            return bad("Scrivi il rapporto: cosa hai trovato e cosa hai fatto")
        u = me_user(request)
        _, err = save_signature(d, u, b.get("signature"))
        if err:
            return bad(err)
        d = store.dispatch_end(d["id"], who(request), report_text, when(b.get("at"), d["sent_at"]))
        audit(request, "intervento_concluso", f"{d['site']}: {d['patrol']} {report_text}"
              + (" (firmato)" if d.get("signature_id") else ""))
        push_dispatch(d)
        push_guard_job(d)
        rx.maybe_auto_report(d["event_id"])
        return web.json_response(guard_job(d))

    @need("guard")
    async def guard_job_support(request):
        """La guardia chiede una macchina di supporto: la sala lo vede subito (avviso, nota e notifiche)."""
        d = own_dispatch(request)
        if not d:
            return bad("Intervento non trovato", 404)
        if d.get("ended_at"):
            return bad("Intervento già concluso")
        b = await body(request)
        note = str(b.get("note", "")).strip()[:500]
        d, first = store.dispatch_support(d["id"], who(request), note, when(b.get("at"), d["sent_at"]))
        if first:
            audit(request, "richiesta_supporto", f"{d['site']}: {d['patrol']} {note}")
            push_dispatch(d)
            push_guard_job(d)
            ev = store.get_event(d["event_id"])
            rx.broadcast({"type": "support", "dispatch": d, "account": d["account"], "note": note})
            if ev:
                rx.notify(ev, prefix=f"SUPPORTO RICHIESTO da {d['patrol']}: ")
        return web.json_response(guard_job(d))

    # ---- chat guardia - sala e foto dal posto
    # Una conversazione per guardia, condivisa da chi in sala segue le guardie (permesso guards.manage
    # e tutti gli impianti, come per le posizioni). Le foto vanno nell'evento dell'intervento.
    PHOTO_MAX = 3 * 1024 * 1024

    def photo_ext(data: bytes) -> str | None:
        """Tipo vero della foto, dai primi byte (non da quello dichiarato dal telefono)."""
        if data[:3] == b"\xff\xd8\xff":
            return "jpg"
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            return "png"
        return None

    def chat_out(m: dict, for_guard: bool) -> dict:
        d = store.get_dispatch(m["dispatch_id"]) if m.get("dispatch_id") else None
        photo = None
        if m.get("media_id"):
            photo = f"/api/guard/chat/{m['id']}/photo" if for_guard else f"/api/media/{m['media_id']}"
        return {"id": m["id"], "guard_id": m["guard_id"], "from_guard": bool(m["from_guard"]),
                "author": m.get("author") or "", "text": m.get("text") or "", "dispatch_id": m.get("dispatch_id"),
                "site": (d or {}).get("site", ""), "photo": photo, "at": m["at"], "created_at": m["created_at"],
                "read_at": m.get("read_at")}

    def push_chat(m: dict):
        # alla sala (solo chi segue le guardie) e, con un tipo personale, al telefono della guardia
        rx.broadcast({"type": "chat", "guard_id": m["guard_id"], "message": chat_out(m, False)})
        rx.broadcast({"type": "guard_chat", "to": m["guard_id"], "message": chat_out(m, True)})

    def chat_after(request) -> int:
        try:
            return max(0, int(request.query.get("after", 0)))
        except ValueError:
            return 0

    @need("guard")
    async def guard_chat_list(request):
        u = me_user(request)
        return web.json_response({"messages": [chat_out(m, True) for m in store.chat_list(u["id"], chat_after(request))],
                                  "unread": store.chat_unread(True, u["id"]).get(u["id"], 0)})

    @need("guard")
    async def guard_chat_send(request):
        u = me_user(request)
        b = await body(request)
        cid, err = client_key(b)
        if err:
            return bad(err)
        text = str(b.get("text", "")).strip()[:2000]
        if not text:
            return bad("Scrivi il messaggio")
        disp = None
        if b.get("dispatch_id") not in (None, ""):
            try:
                disp = store.get_dispatch(int(b["dispatch_id"]))
            except (TypeError, ValueError):
                disp = None
            if not disp or disp.get("guard_id") != u["id"]:
                return bad("Intervento non trovato", 404)
        m, new = store.chat_add(u["id"], True, text, author_id=u["id"], author=guard_name(u),
                                dispatch_id=disp["id"] if disp else None, client_id=cid, at=when(b.get("at")))
        if new:
            push_chat(m)
        return web.json_response(chat_out(m, True))

    @need("guard")
    async def guard_chat_read(request):
        u = me_user(request)
        if store.chat_read(u["id"], by_guard=True):
            rx.broadcast({"type": "chat", "guard_id": u["id"], "read": "guard"})
        return web.json_response({"ok": True})

    @need("guard")
    async def guard_chat_photo(request):
        """Una foto della propria conversazione (la guardia non vede le immagini degli allarmi)."""
        u = me_user(request)
        m = store.chat_get(int(request.match_info["id"]))
        media = store.get_media(m["media_id"]) if m and m.get("media_id") and m["guard_id"] == u["id"] else None
        root = rx.smtp.media_dir.resolve()
        path = (root / media["path"]).resolve() if media else None
        if not media or root not in path.parents or not path.is_file():
            return bad("Foto non trovata", 404)
        return web.FileResponse(path, headers={"Content-Type": media["mime"], "Cache-Control": "private, max-age=86400"})

    @need("guard")
    async def guard_job_photo(request):
        """Foto dal posto: corpo = i byte della foto; client_id, at e note nell'indirizzo."""
        d = own_dispatch(request)
        if not d:
            return bad("Intervento non trovato", 404)
        u = me_user(request)
        cid, err = client_key(dict(request.query))
        if err or not cid:
            return bad(err or "Manca l'identificativo della foto")
        old = store.chat_by_client(u["id"], cid)
        if old:
            return web.json_response(chat_out(old, True))           # già arrivata (reinvio)
        data = await request.read()
        old = store.chat_by_client(u["id"], cid)    # stessa foto mandata due volte insieme (app e servizio)
        if old:
            return web.json_response(chat_out(old, True))
        if len(data) > PHOTO_MAX:
            return bad("Foto troppo grande (al massimo 3 MB)", 413)
        ext = photo_ext(data)
        if not ext:
            return bad("Il file non è una foto JPEG o PNG", 415)
        media_dir = rx.smtp.media_dir
        folder = media_dir / datetime.now(timezone.utc).strftime("%Y-%m")
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"guardia-{d['id']}-{secrets.token_hex(6)}.{ext}"
        path.write_bytes(data)
        mid = store.add_media_item(d["event_id"], {"name": f"Foto {guard_name(u)}.{ext}",
                                                   "mime": "image/jpeg" if ext == "jpg" else "image/png",
                                                   "size": len(data), "path": str(path.relative_to(media_dir))})
        note = str(request.query.get("note", "")).strip()[:500]
        m, new = store.chat_add(u["id"], True, note, author_id=u["id"], author=guard_name(u), dispatch_id=d["id"],
                                media_id=mid, client_id=cid, at=when(request.query.get("at"), d["sent_at"]))
        if new:
            audit(request, "foto_intervento", f"{d['site']}: {guard_name(u)}")
            push_chat(m)
            ev = store.get_event(d["event_id"])
            if ev:
                rx.broadcast({"type": "update", "events": [ev]})
            push_dispatch(d)
        return web.json_response(chat_out(m, True))

    def chat_guard(request) -> tuple[dict | None, web.Response | None]:
        if scope(request) is not None:
            return None, bad("La chat con le guardie è solo per chi segue tutti gli impianti", 403)
        gid = int(request.match_info["id"])
        g = next((x for x in store.guard_users() if x["id"] == gid), None)
        return (g, None) if g else (None, bad("Guardia non trovata", 404))

    @need("guards.manage")
    async def guards_chat_list(request):
        g, err = chat_guard(request)
        if err:
            return err
        return web.json_response({"guard": {"id": g["id"], "name": g["full_name"] or g["username"]},
                                  "messages": [chat_out(m, False) for m in store.chat_list(g["id"], chat_after(request))]})

    @need("guards.manage")
    async def guards_chat_send(request):
        g, err = chat_guard(request)
        if err:
            return err
        b = await body(request)
        text = str(b.get("text", "")).strip()[:2000]
        if not text:
            return bad("Scrivi il messaggio")
        disp = None
        if b.get("dispatch_id") not in (None, ""):
            try:
                disp = store.get_dispatch(int(b["dispatch_id"]))
            except (TypeError, ValueError):
                disp = None
            if not disp or disp.get("guard_id") != g["id"]:
                return bad("Intervento non trovato", 404)
        u = me_user(request)
        m, _ = store.chat_add(g["id"], False, text, author_id=u["id"], author=u.get("full_name") or u["username"],
                              dispatch_id=disp["id"] if disp else None)
        push_chat(m)
        if store.chat_read(g["id"], by_guard=False):        # chi risponde ha letto
            rx.broadcast({"type": "chat", "guard_id": g["id"], "read": "sala"})
        return web.json_response(chat_out(m, False))

    @need("guards.manage")
    async def guards_chat_read(request):
        g, err = chat_guard(request)
        if err:
            return err
        if store.chat_read(g["id"], by_guard=False):
            rx.broadcast({"type": "chat", "guard_id": g["id"], "read": "sala"})
        return web.json_response({"ok": True})

    @need("guard")
    async def guard_round_start(request):
        u = me_user(request)
        b = await body(request)
        cid, err = client_key(b)
        if err:
            return bad(err)
        if cid:
            old = store.run_by_client(u["id"], cid)
            if old:
                return web.json_response(old)              # reinvio dopo un buco di rete
        r = store.get_round(int(request.match_info["id"]))
        if not r or not r["enabled"]:
            return bad("Giro non trovato", 404)
        if store.open_run(u["id"]):
            return bad("Hai già un giro in corso: finiscilo prima di iniziarne un altro", 409)
        at = when(b.get("at"))
        s = store.open_shift(u["id"]) or store.shift_start(u["id"], at=at)
        run, _ = store.run_start(r, u, s["id"], cid, at)
        audit(request, "giro_iniziato", f"{r['name']}: {guard_name(u)}")
        push_run(run)
        return web.json_response(run)

    def own_run(request) -> dict | None:
        """Il giro si indica con il numero del server o con l'identificativo scelto dal telefono
        (quando è stato iniziato senza rete e il numero non si conosce ancora)."""
        key, uid = request.match_info["id"], me_user(request)["id"]
        if key.isdigit():
            run = store.get_run(int(key))
            return run if run and run["user_id"] == uid else None
        return store.run_by_client(uid, key[:80])

    @need("guard")
    async def guard_run_scan(request):
        run = own_run(request)
        if not run:
            return bad("Giro non trovato", 404)
        b = await body(request)
        client_id, err = client_key(b)
        if err or not client_id:
            return bad(err or "Lettura senza identificativo")
        point = store.point_by_code(str(b.get("code", "")).strip()[:80])
        if not point or point["round_id"] != run["round_id"]:
            return bad("Questo QR non è un punto di questo giro", 422)
        at = when(b.get("at"), run["started_at"]) or now_iso()
        end = parse_iso(run["ended_at"])
        if end and parse_iso(at) > end + timedelta(minutes=2):
            return bad("Il giro era già finito quando hai letto questo QR", 409)
        scan, new = store.run_scan(run, point, client_id, at, num(b.get("lat"), -90, 90),
                                   num(b.get("lon"), -180, 180), num(b.get("acc"), 0, 100000))
        if new:
            push_run(store.get_run(run["id"]))
        return web.json_response({"scan": dict(scan, point_name=point["name"]), "new": new})

    @need("guard")
    async def guard_run_end(request):
        run = own_run(request)
        if not run:
            return bad("Giro non trovato", 404)
        b = await body(request)
        was_open = not run["ended_at"]
        run = close_run(run, str(b.get("note", "")).strip()[:1000], when(b.get("at"), run["started_at"]))
        if was_open:
            audit(request, "giro_finito", f"{run['round_name']}: {run['done']}/{run['points']} punti")
        return web.json_response(run)

    # ---- guardie: per chi le segue dalla centrale (permesso «guards.manage»)
    # Chi è limitato ad alcuni impianti vede le guardie (per mandarle) ma non dove sono,
    # e solo i giri dei propri impianti.
    def round_visible(request, r: dict | None) -> bool:
        sc = scope(request)
        return bool(r) and (sc is None or (r.get("account") or "") in sc)

    @need("guards.manage")
    async def guards_list(request):
        full = scope(request) is None
        open_disp = {}
        for d in store.list_dispatches(open_only=True):
            if d.get("guard_id") and sees(request, d["account"]):
                open_disp.setdefault(d["guard_id"], []).append(d)
        out = []
        unread = store.chat_unread(False) if full else {}
        for g in store.guard_users():
            out.append(dict(g, name=g["full_name"] or g["username"], shift=store.open_shift(g["id"]),
                            unread=unread.get(g["id"], 0),
                            position=store.last_position(g["id"]) if full else None, jobs=open_disp.get(g["id"], []),
                            run=store.open_run(g["id"]) if full else None,
                            connected=any(i.get("uid") == g["id"] for i in rx.clients.values())))
        return web.json_response({"guards": out, "position_seconds": rx.setting_int("guard_position_seconds", 10),
                                  "positions": full,
                                  "map": {"tiles": rx.settings.get("map_tiles") or notify.DEFAULTS["map_tiles"],
                                          "attribution": rx.settings.get("map_attribution") or "© OpenStreetMap"}})

    # ------------------------------------------------------------------ turni pianificati
    def rota_span(a, b, max_days: int = 62) -> tuple[str, str] | None:
        """Intervallo di date (ISO) valido e non troppo lungo, in UTC."""
        s, e = store_parse_ts(a), store_parse_ts(b)
        if not s or not e or e <= s or e - s > timedelta(days=max_days):
            return None
        return s.isoformat(timespec="seconds"), e.isoformat(timespec="seconds")

    def rota_out(r: dict, names: dict) -> dict:
        return dict(r, name=names.get(r["user_id"], "Utente non più guardia"))

    def guard_names() -> dict:
        return {g["id"]: g["full_name"] or g["username"] for g in store.guard_users()}

    def push_rota(uids=()):
        rx.broadcast({"type": "rota"})                       # alle altre sale aperte
        for uid in set(uids):
            rx.broadcast({"type": "guard_rota", "to": uid})  # all'app della guardia: rilegge i turni

    @need("guards.manage")
    async def rota_list(request):
        span = rota_span(request.query.get("from"), request.query.get("to"))
        if not span:
            return bad("Periodo non valido (al massimo 62 giorni)")
        names = guard_names()
        return web.json_response({"shifts": [rota_out(r, names) for r in store.rota_list(*span)],
                                  "guards": [{"id": k, "name": v} for k, v in names.items()]})

    @need("guards.manage")
    async def rota_save(request):
        d = await body(request)
        rid = int(request.match_info["id"]) if "id" in request.match_info else None
        if rid and not store.rota_get(rid):
            return bad("Turno non trovato", 404)
        names = guard_names()
        try:
            uid = int(d.get("user_id"))
        except (TypeError, ValueError):
            uid = None
        if uid not in names:
            return bad("Scegli una guardia (utente attivo nel gruppo «Guardie»)")
        s, e = store_parse_ts(d.get("start")), store_parse_ts(d.get("end"))
        if not s or not e:
            return bad("Inizio e fine del turno non validi")
        if e <= s:
            return bad("La fine del turno deve venire dopo l'inizio")
        if e - s > timedelta(hours=24):
            return bad("Un turno dura al massimo 24 ore")
        now = datetime.now(timezone.utc)
        if s < now - timedelta(days=62) or s > now + timedelta(days=400):
            return bad("Data del turno troppo lontana")
        start, end = s.isoformat(timespec="seconds"), e.isoformat(timespec="seconds")
        clash = store.rota_overlap(uid, start, end, rid)
        if clash:
            return bad(f"{names[uid]} ha già un turno che si sovrappone a questo")
        row, old = store.rota_save({"id": rid, "user_id": uid, "start_at": start, "end_at": end,
                                    "place": str(d.get("place") or "").strip()[:80],
                                    "notes": str(d.get("notes") or "").strip()[:500]}, who(request))
        audit(request, "turno_modificato" if old else "turno_creato",
              f"{names[uid]} {start} → {end}" + (" (era già inviato: va inviato di nuovo)" if old and old["sent_at"]
                                                 and not row["sent_at"] else ""))
        # se la guardia lo aveva già ricevuto, la sua app deve accorgersi che è cambiato
        push_rota([old["user_id"]] if old and old["sent_at"] else [])
        return web.json_response(rota_out(row, names))

    @need("guards.manage")
    async def rota_delete(request):
        old = store.rota_delete(int(request.match_info["id"]))
        if not old:
            return bad("Turno non trovato", 404)
        names = guard_names()
        audit(request, "turno_eliminato", f"{names.get(old['user_id'], old['user_id'])} {old['start_at']}")
        push_rota([old["user_id"]] if old["sent_at"] else [])
        return web.json_response({"ok": True})

    @need("guards.manage")
    async def rota_send(request):
        d = await body(request)
        span = rota_span(d.get("from"), d.get("to"))
        if not span:
            return bad("Periodo non valido")
        sent = store.rota_send(*span)
        names = guard_names()
        who_got = sorted({names.get(r["user_id"], str(r["user_id"])) for r in sent})
        if sent:
            audit(request, "turni_inviati", f"{len(sent)} turni a {', '.join(who_got)}")
        push_rota(r["user_id"] for r in sent)
        return web.json_response({"sent": len(sent), "guards": who_got})

    @need("guards.manage")
    async def rota_copy(request):
        d = await body(request)
        span = rota_span(d.get("from"), d.get("to"), max_days=7)
        if not span:
            return bad("Periodo non valido (una settimana)")
        days = d.get("days", 7)
        if days not in (7, 14):
            return bad("Si copia nella settimana dopo")
        done, skipped = store.rota_copy(*span, days, who(request))
        if done:
            audit(request, "turni_copiati", f"{done} turni dal {span[0][:10]}, +{days} giorni")
            push_rota()
        return web.json_response({"copied": done, "skipped": skipped})

    def rota_for_guard(uid: int) -> list[dict]:
        now = datetime.now(timezone.utc)
        rows = store.rota_list((now - timedelta(hours=12)).isoformat(timespec="seconds"),
                               (now + timedelta(days=35)).isoformat(timespec="seconds"), uid, sent_only=True)
        return [{k: r[k] for k in ("id", "start_at", "end_at", "place", "notes", "sent_at", "seen_at")} for r in rows]

    @need("guard")
    async def guard_rota_seen(request):
        """La guardia ha aperto i suoi turni: la sala vede «visto»."""
        u = me_user(request)
        d = await body(request)
        ids = [i for i in (d.get("ids") or []) if isinstance(i, int)][:500]
        n = store.rota_seen(u["id"], ids) if ids else 0
        if n:
            rx.broadcast({"type": "rota"})
        return web.json_response({"seen": n})

    @need("guards.manage")
    async def guard_track(request):
        if scope(request) is not None:
            return bad("Le posizioni delle guardie sono visibili solo a chi segue tutti gli impianti", 403)
        uid = int(request.match_info["id"])
        since = request.query.get("since") or (datetime.now(timezone.utc) - timedelta(hours=12)).isoformat(
            timespec="seconds")
        return web.json_response({"points": store.track(uid, since, request.query.get("until") or None)})

    def round_status(r: dict) -> dict:
        """Ultimo passaggio e ritardo rispetto all'intervallo e alla fascia oraria."""
        last = store.last_run_of(r["id"])
        due = rx.round_due(r, last)
        late = None
        if due:
            over = (rx.now_local() - due).total_seconds() / 60
            late = round(over) if over > rx.setting_int("round_late_minutes", 15) else None
        return dict(r, last_run=last, late_minutes=late, due_at=due.isoformat(timespec="minutes") if due else None)

    @need("guards.manage")
    async def rounds_list(request):
        return web.json_response({"rounds": [round_status(r) for r in store.list_rounds() if round_visible(request, r)]})

    def round_data(request, d: dict) -> tuple[dict | None, str | None]:
        if not str(d.get("name", "")).strip():
            return None, "Dai un nome al giro"
        pts = d.get("points") or []
        if not isinstance(pts, list) or not pts:
            return None, "Aggiungi almeno un punto di controllo"
        if len(pts) > 200:
            return None, "Troppi punti (massimo 200)"
        try:
            int(d.get("every_minutes") or 0), int(d.get("max_minutes") or 0)
        except (TypeError, ValueError):
            return None, "Intervallo non valido"
        for k in ("from_time", "to_time"):
            if d.get(k) and not rounds.parse_hhmm(d[k]):
                return None, "Orario non valido: scrivilo come 22:00"
        if bool(d.get("from_time")) != bool(d.get("to_time")):
            return None, "Per la fascia oraria servono sia l'inizio sia la fine"
        acc = str(d.get("account") or "").strip().upper()
        if acc and not store.customer_by_account(acc):
            return None, "Impianto non trovato"
        sc = scope(request)
        if sc is not None and acc not in sc:
            return None, "Scegli uno dei tuoi impianti"
        return d, None

    @need("guards.manage")
    async def round_create(request):
        d, err = round_data(request, await body(request))
        if err:
            return bad(err)
        rid = store.save_round(d)
        audit(request, "giro_creato", d["name"])
        return web.json_response(store.get_round(rid))

    @need("guards.manage")
    async def round_update(request):
        rid = int(request.match_info["id"])
        if not round_visible(request, store.get_round(rid)):
            return bad("Giro non trovato", 404)
        d, err = round_data(request, await body(request))
        if err:
            return bad(err)
        store.save_round(d, rid)
        audit(request, "giro_modificato", d["name"])
        return web.json_response(store.get_round(rid))

    @need("guards.manage")
    async def round_delete(request):
        r = store.get_round(int(request.match_info["id"]))
        if not round_visible(request, r):
            return bad("Giro non trovato", 404)
        store.delete_round(r["id"])
        audit(request, "giro_eliminato", r["name"])
        return web.json_response({"ok": True})

    @need("guards.manage")
    async def round_qr(request):
        """Pagina da stampare con un QR per punto, da attaccare sul posto."""
        r = store.get_round(int(request.match_info["id"]))
        if not round_visible(request, r):
            return bad("Giro non trovato", 404)
        return web.json_response({"round": r["name"], "points": [
            {"name": p["name"], "position": p["position"] + 1, "code": p["code"], "qr": auth.qr_image(p["code"])}
            for p in r["points"]]})

    @need("guards.manage")
    async def runs_list(request):
        q = request.query
        try:
            rid = int(q["round"]) if q.get("round") else None
            uid = int(q["guard"]) if q.get("guard") else None
        except ValueError:
            return bad("Parametri non validi")
        visible = {r["id"] for r in store.list_rounds() if round_visible(request, r)}
        runs = store.list_runs(since=q.get("from") or None, until=q.get("to") or None, round_id=rid, user_id=uid,
                               limit=qint(request, "limit", 200, 1, 1000))
        if scope(request) is not None:
            runs = [x for x in runs if x["round_id"] in visible]
        return web.json_response({"runs": runs})

    @need("guards.manage")
    async def run_get(request):
        run = store.get_run(int(request.match_info["id"]))
        if not run or (scope(request) is not None and not round_visible(request, store.get_round(run["round_id"]))):
            return bad("Giro non trovato", 404)
        return web.json_response(run)

    # ---- diario di centrale (consegne tra turni)
    @need("events.view")
    async def journal_list(request):
        return web.json_response(store.list_journal(qint(request, "limit", 50, 1, 500)))

    @need("journal")
    async def journal_add(request):
        text = str((await body(request)).get("text", "")).strip()[:2000]
        if not text:
            return bad("Scrivi la nota")
        j = store.add_journal(who(request), text)
        audit(request, "diario", text)
        rx.broadcast({"type": "journal", "entry": j})
        return web.json_response(j)

    @need("journal")
    async def journal_delete(request):
        j = store.get_journal(int(request.match_info["id"]))
        if not j:
            return bad("Nota non trovata", 404)
        if j["user"] != who(request) and not has(request, "audit"):
            return bad("Puoi togliere solo le tue note", 403)
        store.delete_journal(j["id"])
        audit(request, "diario_tolto", j["text"])
        rx.broadcast({"type": "journal_deleted", "id": j["id"]})
        return web.json_response({"ok": True})

    # ---- cruscotto
    @need("events.view")
    async def dashboard(request):
        now = rx.now_local()
        sc = scope(request)
        since = local_day_start(now.date()).astimezone(timezone.utc).isoformat(timespec="seconds")
        today = {"events": 0, "alarms": 0, "closed": 0, "false": 0}
        for r in store.hourly_counts(since, accounts=sc):
            today["events"] += r["n"] or 0
            today["alarms"] += r["a"] or 0
            today["closed"] += r["c"] or 0
            today["false"] += r["f"] or 0
        takes = []
        for r in store.handled_since(since, accounts=sc):
            a, b = parse_iso(r["received_at"]), parse_iso(r["taken_at"] or r["acked_at"])
            if a and b and r["outcome"] != "bulk":
                takes.append((b - a).total_seconds())
        today["avg_take_seconds"] = round(sum(takes) / len(takes)) if takes else None
        disp = [d for d in store.list_dispatches(open_only=True) if sc is None or d["account"] in sc]
        notices = [n for n in store.list_notices() if sc is None or n["account"] in sc]
        return web.json_response({
            "now": now.isoformat(timespec="seconds"), "today": today,
            "dispatches": disp, "notices": notices,
            "journal": store.list_journal(30), "operators": rx.presence_info(),
            "escalation_minutes": rx.settings.get("escalation_minutes", 0), "node": rx.node_info(),
        })

    @need("events.view")
    async def stats_days(request):
        """Eventi e allarmi per giorno (ora locale), per il calendario del cruscotto."""
        q = request.query
        try:
            today = rx.now_local().date()
            start = date.fromisoformat(q["start"]) if q.get("start") else today - timedelta(days=today.weekday())
            days = max(1, min(int(q.get("days", 7)), 62))
        except ValueError:
            return bad("Parametri non validi")
        start_dt = local_day_start(start)
        end_dt = start_dt + timedelta(days=days)
        out = {(start + timedelta(days=i)).isoformat(): {"date": (start + timedelta(days=i)).isoformat(),
                                                        "events": 0, "alarms": 0} for i in range(days)}
        for r in store.hourly_counts(start_dt.astimezone(timezone.utc).isoformat(timespec="seconds"),
                                     accounts=scope(request)):
            h = datetime.fromisoformat(r["h"] + ":00:00+00:00").astimezone(rx.tz)
            if h >= end_dt:
                continue
            b = out.get(h.date().isoformat())
            if b:
                b["events"] += r["n"] or 0
                b["alarms"] += r["a"] or 0
        return web.json_response(list(out.values()))

    # ---- notifiche push all'app
    @need("events.view")
    async def push_key(_):
        return web.json_response({"key": rx.vapid.public, "enabled": bool(rx.settings.get("push_enabled", True))})

    @need("events.view")
    async def push_subscribe(request):
        sub = (await body(request)).get("subscription") or {}
        ep = str(sub.get("endpoint", "")) if isinstance(sub, dict) else ""
        keys = sub.get("keys") if isinstance(sub, dict) else None
        if not webpush.endpoint_allowed(ep) or not isinstance(keys, dict):
            return bad("Iscrizione alle notifiche non valida")
        try:
            if len(webpush.unb64u(keys.get("p256dh", ""))) != 65 or len(webpush.unb64u(keys.get("auth", ""))) != 16:
                raise ValueError
        except (ValueError, TypeError):
            return bad("Chiavi di iscrizione non valide")
        store.add_push_sub(ep, keys["p256dh"], keys["auth"], who(request), request.headers.get("User-Agent", ""))
        audit(request, "push_attivate", request.headers.get("User-Agent", "")[:120])
        return web.json_response({"ok": True})

    @need("events.view")
    async def push_unsubscribe(request):
        ep = str((await body(request)).get("endpoint", ""))
        mine = {s["endpoint"] for s in store.list_push_subs(who(request))}
        if ep in mine or has(request, "users"):
            store.delete_push_sub(ep)
            audit(request, "push_disattivate")
        return web.json_response({"ok": True})

    @need("events.view")
    async def push_test(request):
        sent, errors = await rx.push({"title": f"{notify.brand(rx.settings)} · prova", "body": f"Notifica di prova per {who(request)}",
                                      "tag": "prova", "url": "/"}, user=who(request))
        if not sent:
            return bad("; ".join(errors) or "Nessun dispositivo iscritto alle notifiche per il tuo utente")
        return web.json_response({"ok": True, "sent": sent})

    # ---- utenti web e gruppi
    @need("users")
    async def users_list(_):
        return web.json_response({"users": store.list_users(), "groups": store.list_groups()})

    def group_from(d) -> tuple[int | None, str | None]:
        try:
            gid = int(d.get("group_id"))
        except (TypeError, ValueError):
            role = d.get("role")
            g = store.get_group(key="admin" if role == "admin" else "operator") if role in ("admin", "operator") else None
            return (g["id"], None) if g else (None, "Scegli il gruppo")
        return (gid, None) if store.get_group(gid) else (None, "Gruppo non trovato")

    def is_admin_group(gid) -> bool:
        g = store.get_group(gid) if gid else None
        return bool(g and g["key"] == "admin")

    def within(request, perms, accounts, admin: bool) -> bool:
        """Chi gestisce utenti e gruppi non può dare (né togliere a chi li ha) permessi o impianti che non ha:
        altrimenti il solo permesso «utenti» varrebbe quanto essere amministratore."""
        me = request[USER_KEY]
        if me.get("role") == "admin":
            return True
        if admin or not set(perms or []) <= set(me.get("perms") or []):
            return False
        sc = scope(request)
        accs = {str(a).strip().upper() for a in accounts or []}
        return sc is None or (bool(accs) and accs <= sc)      # nessun impianto indicato = tutti gli impianti

    def group_ok(request, gid) -> bool:
        g = store.get_group(gid) if gid else None
        return bool(g) and within(request, g["perms"], g["accounts"], g["key"] == "admin")

    def user_ok(request, u: dict) -> bool:
        return within(request, u.get("perms"), u.get("accounts"), u.get("role") == "admin")

    NOT_YOURS = "Non puoi gestire utenti o gruppi con permessi o impianti che tu non hai"

    @need("users")
    async def user_create(request):
        d = await body(request)
        username = str(d.get("username", "")).strip()
        if not re.match(r"^[A-Za-z0-9._-]{3,32}$", username):
            return bad("Nome utente: da 3 a 32 caratteri tra lettere, numeri, . _ -")
        if username.lower() in ("monitor", "sistema"):
            return bad("Nome utente riservato")
        gid, err = group_from(d)
        if err:
            return bad(err)
        if not group_ok(request, gid):
            return bad(NOT_YOURS, 403)
        err = pw_err(str(d.get("password", "")), username)
        if err:
            return bad(err)
        contacts: dict = {}
        err = mfa_contacts(d, contacts)
        if err:
            return bad(err)
        if store.get_user(username=username):
            return bad("Nome utente già esistente", 409)
        uid = store.create_user(username, auth.hash_password(d["password"]), gid, str(d.get("full_name", "")))
        if contacts:
            store.update_user(uid, **contacts)
        audit(request, "utente_creato", f"{username} ({store.get_group(gid)['name']})")
        return web.json_response(public_user(store.get_user(uid)))

    def mfa_contacts(d: dict, f: dict) -> str | None:
        """Recapiti per il codice di riserva (email e cellulare per SMS o WhatsApp), controllati."""
        if "mfa_email" in d:
            e = str(d["mfa_email"] or "").strip()
            if e and not report.EMAIL_RE.match(e):
                return "Email per il codice di riserva non valida"
            f["mfa_email"] = e
        if "mfa_phone" in d:
            raw = str(d["mfa_phone"] or "").strip()
            p = report.norm_phone(raw, str(rx.settings.get("phone_prefix") or "+39")) if raw else ""
            if p is None:
                return "Cellulare per il codice di riserva non valido (es. 333 1234567 o +39 333 1234567)"
            f["mfa_phone"] = p
        return None

    @need("users")
    async def user_update(request):
        uid = int(request.match_info["id"])
        u = store.get_user(uid)
        if not u:
            return bad("Utente non trovato", 404)
        if not user_ok(request, u):
            return bad(NOT_YOURS, 403)
        d = await body(request)
        f = {}
        if "full_name" in d:
            f["full_name"] = str(d["full_name"]).strip()[:80]
        if "group_id" in d or "role" in d:
            gid, err = group_from(d)
            if err:
                return bad(err)
            if not group_ok(request, gid):
                return bad(NOT_YOURS, 403)
            f["group_id"] = gid
        err = mfa_contacts(d, f)
        if err:
            return bad(err)
        if "enabled" in d:
            f["enabled"] = 1 if d["enabled"] else 0
        if d.get("password"):
            err = pw_err(str(d["password"]), u["username"])
            if err:
                return bad(err)
            f["pw_hash"] = auth.hash_password(str(d["password"]))
        losing_admin = u["role"] == "admin" and u["enabled"] and (
            ("group_id" in f and not is_admin_group(f["group_id"])) or f.get("enabled", 1) == 0)
        if losing_admin and store.count_admins() <= 1:
            return bad("Deve restare almeno un amministratore attivo")
        store.update_user(uid, **f)
        if "pw_hash" in f:                   # password cambiata dall'amministratore: fuori dalle altre sessioni
            mine = auth.token_hash(request.cookies.get(COOKIE, "")) if uid == request[USER_KEY]["id"] else None
            store.end_sessions(uid, keep=mine)
        audit(request, "utente_modificato", f"{u['username']} " + ",".join(k for k in f if k != "pw_hash")
              + (" password" if "pw_hash" in f else ""))
        return web.json_response(public_user(store.get_user(uid)))

    @need("users")
    async def user_delete(request):
        uid = int(request.match_info["id"])
        u = store.get_user(uid)
        if not u:
            return bad("Utente non trovato", 404)
        if uid == request[USER_KEY]["id"]:
            return bad("Non puoi eliminare il tuo utente")
        if not user_ok(request, u):
            return bad(NOT_YOURS, 403)
        if u["role"] == "admin" and u["enabled"] and store.count_admins() <= 1:
            return bad("Deve restare almeno un amministratore attivo")
        store.delete_user(uid)
        audit(request, "utente_eliminato", u["username"])
        return web.json_response({"ok": True})

    @need("users")
    async def user_2fa_reset(request):
        u = store.get_user(int(request.match_info["id"]))
        if not u:
            return bad("Utente non trovato", 404)
        if not user_ok(request, u):
            return bad(NOT_YOURS, 403)
        store.update_user(u["id"], totp_enabled=0, totp_secret=None, recovery=[])
        audit(request, "2fa_azzerata", u["username"])
        return web.json_response({"ok": True})

    def validate_group(d: dict, gid: int | None) -> tuple[dict | None, str | None]:
        name = str(d.get("name", "")).strip()[:60]
        if not name:
            return None, "Dai un nome al gruppo"
        other = [g for g in store.list_groups() if g["name"].lower() == name.lower() and g["id"] != gid]
        if other:
            return None, "Esiste già un gruppo con questo nome"
        perms = d.get("perms")
        if not isinstance(perms, list) or any(p not in auth.PERM_KEYS for p in perms):
            return None, "Permessi non validi"
        accs = d.get("accounts") or []
        if not isinstance(accs, list) or not all(ACCOUNT_RE.match(str(a).strip().upper()) for a in accs):
            return None, "Elenco impianti non valido"
        return {"name": name, "description": str(d.get("description", ""))[:200], "perms": perms,
                "accounts": accs, "require_2fa": bool(d.get("require_2fa"))}, None

    @need("users")
    async def group_create(request):
        g, err = validate_group(await body(request), None)
        if err:
            return bad(err)
        if not within(request, g["perms"], g["accounts"], False):
            return bad(NOT_YOURS, 403)
        gid = store.save_group(g)
        audit(request, "gruppo_creato", g["name"])
        return web.json_response(store.get_group(gid))

    @need("users")
    async def group_update(request):
        gid = int(request.match_info["id"])
        old = store.get_group(gid)
        if not old:
            return bad("Gruppo non trovato", 404)
        if not group_ok(request, gid):
            return bad(NOT_YOURS, 403)
        d = await body(request)
        if old["key"] == "admin":            # gli amministratori hanno sempre tutto: si cambiano nome e 2FA
            d = dict(d, perms=auth.PERM_KEYS, accounts=[])
        g, err = validate_group(d, gid)
        if err:
            return bad(err)
        if not within(request, g["perms"], g["accounts"], old["key"] == "admin"):
            return bad(NOT_YOURS, 403)
        store.save_group(g, gid)
        audit(request, "gruppo_modificato", f"{g['name']}: {len(g['perms'])} permessi"
              + (f", {len(g['accounts'])} impianti" if g["accounts"] else ", tutti gli impianti")
              + (", doppia verifica obbligatoria" if g["require_2fa"] else ""))
        return web.json_response(store.get_group(gid))

    @need("users")
    async def group_delete(request):
        gid = int(request.match_info["id"])
        g = store.get_group(gid)
        if not g:
            return bad("Gruppo non trovato", 404)
        if g["key"] == "admin":
            return bad("Il gruppo Amministratori non si può eliminare")
        if not group_ok(request, gid):
            return bad(NOT_YOURS, 403)
        if store.users_of_group(gid):
            return bad("Nel gruppo ci sono ancora utenti: spostali prima in un altro gruppo")
        store.delete_group(gid)
        audit(request, "gruppo_eliminato", g["name"])
        return web.json_response({"ok": True})

    # ---- monitor senza login (sinottico)
    def page_base(request) -> str:
        url = str(rx.settings.get("page_url") or "").rstrip("/")
        if url.startswith("http"):
            return url
        return f"{'https' if is_https(request) else 'http'}://{request.host}"

    @need("users")
    async def monitors_list(_):
        return web.json_response({"monitors": store.list_monitors(), "trusted": [str(n) for n in cfg.trusted],
                                  "legacy_key": bool(cfg.monitor_key)})

    @need("users")
    async def monitor_create(request):
        d = await body(request)
        name = str(d.get("name", "")).strip()[:60] or "Monitor"
        code = secrets.token_urlsafe(18)
        m = store.add_monitor(name, auth.token_hash(code), 15, who(request))
        audit(request, "monitor_creato", name)
        return web.json_response({"monitor": m, "link": f"{page_base(request)}/sinottico?pair={code}",
                                  "minutes": 15})

    @need("users")
    async def monitor_update(request):
        mid = int(request.match_info["id"])
        m = store.get_monitor(mid)
        if not m:
            return bad("Monitor non trovato", 404)
        d = await body(request)
        f = {}
        if "name" in d:
            f["name"] = str(d["name"]).strip()[:60] or m["name"]
        if "enabled" in d:
            f["enabled"] = 1 if d["enabled"] else 0
        if "show_services" in d:
            f["show_services"] = 1 if d["show_services"] else 0
        if "show_guards" in d:
            # le posizioni delle guardie le può mostrare solo chi le può già vedere
            if d["show_guards"] and not (has(request, "guards.manage") and scope(request) is None):
                return bad("Solo chi gestisce le guardie e segue tutti gli impianti può mostrarle su un monitor", 403)
            f["show_guards"] = 1 if d["show_guards"] else 0
        store.update_monitor(mid, **f)
        audit(request, "monitor_modificato", f"{m['name']} " + ",".join(f))
        if f.get("enabled") == 0 or ("show_guards" in f and not f["show_guards"]):
            rx.broadcast({"type": "reload"})
        return web.json_response(store.get_monitor(mid))

    @need("users")
    async def monitor_delete(request):
        mid = int(request.match_info["id"])
        m = store.get_monitor(mid)
        if not m:
            return bad("Monitor non trovato", 404)
        store.delete_monitor(mid)
        audit(request, "monitor_revocato", m["name"])
        return web.json_response({"ok": True})

    # ---- amministrazione
    @need("audit")
    async def audit_list(request):
        return web.json_response(store.list_audit(limit=qint(request, "limit", 500, 1, 5000),
                                                  user=request.query.get("user") or None))

    def settings_out() -> dict:
        s = dict(rx.settings)
        for k in notify.SECRET_KEYS:
            s[k] = MASK if s.get(k) else ""
        return s

    @need("settings")
    async def settings_get(_):
        return web.json_response(settings_out())

    async def settings_put(request):
        d = await body(request)
        rx_keys = {"accept_unknown", "ban_enabled"}
        needed = "receivers" if d and set(d) <= rx_keys else "settings"
        if not has(request, needed):
            return bad("Operazione non permessa al tuo gruppo", 403)
        vals = {}
        for k, default in notify.DEFAULTS.items():
            if k not in d or k in ("compliance_attest", "access_review_at"):     # hanno le loro azioni
                continue
            v = d[k]
            if k in notify.SECRET_KEYS and v == MASK:
                continue
            if isinstance(default, bool):
                v = bool(v)
            elif isinstance(default, int):
                try:
                    v = int(v)
                except (TypeError, ValueError):
                    return bad(f"Valore non valido per {k}")
            elif isinstance(default, list):
                if not isinstance(v, list) or not all(x in codes.CATEGORY_LABEL for x in v):
                    return bad("Categorie non valide")
            else:
                v = str(v).strip()
            vals[k] = v
        if vals.get("smtp_security", "starttls") not in ("starttls", "ssl", "none"):
            return bad("Sicurezza SMTP non valida")
        if not 0 <= vals.get("escalation_minutes", 0) <= 120:
            return bad("Avviso per allarmi non presi in carico: da 0 a 120 minuti")
        if not 1 <= vals.get("backup_keep", 14) <= 365:
            return bad("Backup da conservare: da 1 a 365")
        for k, lo, hi, label in (("password_min_length", 8, 64, "Lunghezza minima della password"),
                                 ("session_idle_minutes", 0, 1440, "Chiusura della sessione inattiva (minuti)"),
                                 ("inactive_days", 0, 730, "Disattivazione degli utenti inattivi (giorni)"),
                                 ("audit_keep_days", 365, 3650, "Conservazione del registro attività (giorni)"),
                                 ("guard_position_seconds", 3, 600, "Invio della posizione delle guardie (secondi)"),
                                 ("guard_position_seconds_job", 3, 600, "Invio della posizione durante un intervento (secondi)"),
                                 ("guard_positions_days", 1, 365, "Conservazione delle posizioni delle guardie (giorni)"),
                                 ("guard_chat_days", 7, 3650, "Conservazione della chat con le guardie (giorni)"),
                                 ("round_late_minutes", 0, 240, "Tolleranza per i giri ronda in ritardo (minuti)"),
                                 ("auto_dispatch_accept_minutes", 1, 30,
                                  "Tempo per accettare l'invio automatico (minuti)")):
            if k in vals and not lo <= vals[k] <= hi:
                return bad(f"{label}: da {lo} a {hi}")
        if "login_banner" in vals:
            vals["login_banner"] = vals["login_banner"][:1000]
        if "security_contact" in vals:
            vals["security_contact"] = vals["security_contact"][:300]
        if vals.get("mfa_privileged") is False and rx.settings.get("mfa_privileged", True):
            log.warning("doppia verifica obbligatoria per gli amministratori disattivata da %s", who(request))
        if "timezone" in vals:
            try:
                ZoneInfo(vals["timezone"] or "Europe/Rome")
            except (ZoneInfoNotFoundError, ValueError):
                return bad("Fuso orario non valido (es. Europe/Rome)")
        if "center_name" in vals:
            vals["center_name"] = vals["center_name"][:80]
        if vals.get("geocoder_url") and not geocode.url_ok(vals["geocoder_url"]):
            return bad("Servizio di posizione: serve un indirizzo https (vuoto = calcolo spento)")
        if "geocoder_country" in vals:
            gc = vals["geocoder_country"].lower().replace(" ", "")
            if gc and not re.fullmatch(r"[a-z]{2}(,[a-z]{2})*", gc):
                return bad("Paesi per la posizione: codici di due lettere separati da virgola (es. it oppure it,sm)")
            vals["geocoder_country"] = gc
        if "phone_prefix" in vals and not re.fullmatch(r"\+\d{1,4}", vals["phone_prefix"] or "+39"):
            return bad("Prefisso telefonico non valido (es. +39)")
        if vals.get("twilio_sid") and not report.SID_RE.match(vals["twilio_sid"]):
            return bad("Twilio Account SID non valido: inizia con AC ed è lungo 34 caratteri")
        if vals.get("twilio_whatsapp_template") and not report.TEMPLATE_RE.match(vals["twilio_whatsapp_template"]):
            return bad("Modello WhatsApp non valido: è un Content SID che inizia con HX (vuoto = testo libero)")
        for k in ("twilio_sms_from", "twilio_whatsapp_from"):
            v = vals.get(k, "").removeprefix("whatsapp:").replace(" ", "")
            alpha = k == "twilio_sms_from" and re.fullmatch(r"[A-Za-z0-9]{1,11}", v)
            if v and not (re.fullmatch(r"\+\d{8,15}", v) or alpha):
                return bad("Mittente SMS/WhatsApp non valido: numero +39… (per gli SMS anche un nome fino a 11 caratteri)")
            if k in vals:
                vals[k] = v
        if "map_tiles" in vals:
            vals["map_tiles"] = vals["map_tiles"] or notify.DEFAULTS["map_tiles"]
            if not map_tiles_ok(vals["map_tiles"]):
                return bad("Servizio di mappe: indirizzo https:// con {z}, {x} e {y}, ad esempio "
                           "https://tile.openstreetmap.org/{z}/{x}/{y}.png")
        if "map_attribution" in vals:
            vals["map_attribution"] = vals["map_attribution"][:200] or notify.DEFAULTS["map_attribution"]
        if "guard_report_choices" in vals:
            vals["guard_report_choices"] = "\n".join(
                x.strip()[:120] for x in vals["guard_report_choices"].splitlines() if x.strip())[:3000]
        if "patrols" in vals:
            vals["patrols"] = "\n".join(p.strip()[:80] for p in vals["patrols"].splitlines() if p.strip())[:4000]
        store.set_settings(vals)
        rx.reload_settings()
        if {"geocoder_url", "geocoder_country"} & set(vals):
            rx.geo_wake.set()
        audit(request, "impostazioni", ", ".join(sorted(vals)))
        return web.json_response(settings_out() if has(request, "settings") else {"ok": True})

    @need("settings")
    async def settings_test(request):
        errs = await notify.dispatch(rx.settings, "Prova notifiche Vegl-IO",
                                     f"Messaggio di prova inviato da {who(request)}.", force=True)
        audit(request, "prova_notifiche", "; ".join(errs) or "ok")
        if errs:
            return bad("; ".join(errs))
        return web.json_response({"ok": True})

    # ---- backup, ripristino e manutenzione
    def backup_files() -> list[Path]:
        d = Path(cfg.backup_dir)
        return sorted((f for f in d.glob("siaip-*.db") if BACKUP_RE.match(f.name)),
                      key=lambda f: (f.stat().st_mtime, f.name), reverse=True) if d.exists() else []

    def backup_file(request) -> Path | None:
        name = request.match_info["name"]
        if not BACKUP_RE.match(name):
            return None
        f = Path(cfg.backup_dir) / name
        return f if f.is_file() else None

    @need("backups")
    async def backups_list(_):
        loop = asyncio.get_running_loop()
        out = []
        for f in backup_files():
            info = await loop.run_in_executor(None, catalog, f, False)
            out.append({"name": f.name, "size": f.stat().st_size, "info": info,
                        "at": datetime.fromtimestamp(f.stat().st_mtime, timezone.utc).isoformat()})
        return web.json_response({"backups": out, "db": store.stats(), "keep": rx.settings.get("backup_keep", 14),
                                  "folder": cfg.backup_dir})

    @need("backups")
    async def backup_create(request):
        path = await rx.backup()
        if not path:
            return bad("Backup non riuscito, vedi i log", 500)
        audit(request, "backup", Path(path).name)
        return web.json_response({"ok": True, "name": Path(path).name})

    @need("backups")
    async def backups_reindex(request):
        """Ricontrolla tutti i backup e ne ricostruisce l'indice (integrità, eventi, periodo)."""
        loop = asyncio.get_running_loop()
        files = backup_files()
        bad_ = 0
        for f in files:
            info = await loop.run_in_executor(None, catalog, f, True)
            bad_ += not info["ok"]
        audit(request, "backup_reindicizzati", f"{len(files)} file, {bad_} non validi")
        return web.json_response({"ok": True, "files": len(files), "invalid": bad_})

    @need("backups")
    async def backup_download(request):
        f = backup_file(request)
        if not f:
            return bad("Backup non trovato", 404)
        audit(request, "backup_scaricato", f.name)
        return web.FileResponse(f, headers={"Content-Disposition": f'attachment; filename="{f.name}"'})

    @need("backups")
    async def backup_delete(request):
        f = backup_file(request)
        if not f:
            return bad("Backup non trovato", 404)
        f.unlink(missing_ok=True)
        Path(str(f) + ".json").unlink(missing_ok=True)
        audit(request, "backup_eliminato", f.name)
        return web.json_response({"ok": True})

    async def do_restore(request, f: Path, what: str):
        loop = asyncio.get_running_loop()
        info = await loop.run_in_executor(None, catalog, f, True)
        if not info["ok"]:
            return bad(f"Backup non utilizzabile: {info['error']}")
        # prima si salva lo stato attuale, per poter tornare indietro; la rotazione non tocca la copia scelta
        safety = await rx.backup(protect=f)
        if not safety:
            return bad("Non riesco a salvare lo stato attuale: ripristino annullato", 500)
        try:
            await loop.run_in_executor(None, store.replace_from, str(f))
        except (ValueError, sqlite3.Error, OSError) as e:
            return bad(f"Ripristino non riuscito: {e}", 500)
        rx.after_restore()
        store.audit(who(request), client_ip(request), "backup_ripristinato",
                    f"{what} (stato precedente salvato in {Path(safety).name})")
        log.warning("database ripristinato da %s da %s", what, who(request))
        return web.json_response({"ok": True, "safety": Path(safety).name, "info": info})

    @need("backups")
    async def backup_restore(request):
        f = backup_file(request)
        if not f:
            return bad("Backup non trovato", 404)
        d = await body(request)
        if d.get("confirm") != f.name:
            return bad("Conferma scrivendo il nome del backup")
        return await do_restore(request, f, f.name)

    @need("backups")
    async def backup_upload(request):
        """Carica un file di backup (anche da un altro server) e lo aggiunge all'elenco, controllato."""
        reader = await request.multipart()
        part = await reader.next()
        if part is None or part.name != "file":
            return bad("Scegli il file del backup")
        d = Path(cfg.backup_dir)
        d.mkdir(parents=True, exist_ok=True)
        dest = Store.free_name(d)
        size, limit = 0, 4 << 30
        with open(dest, "wb") as out:
            while True:
                chunk = await part.read_chunk(1 << 16)
                if not chunk:
                    break
                size += len(chunk)
                if size > limit:
                    out.close()
                    dest.unlink(missing_ok=True)
                    return bad("File troppo grande")
                out.write(chunk)
        info = await asyncio.get_running_loop().run_in_executor(None, catalog, dest, True)
        if not info["ok"]:
            dest.unlink(missing_ok=True)
            Path(str(dest) + ".json").unlink(missing_ok=True)
            return bad(f"Il file non è un backup valido: {info['error']}")
        audit(request, "backup_caricato", f"{dest.name} ({size} byte)")
        return web.json_response({"ok": True, "name": dest.name, "info": info})

    @need("backups")
    async def maintenance(request):
        d = await body(request)
        res = await asyncio.get_running_loop().run_in_executor(None, store.maintenance, bool(d.get("vacuum")))
        if res["integrity"] != "ok":
            rx.security_event("database", "Database danneggiato (controllo di integrità)", "integrita", "alta",
                              str(res["integrity"])[:500])
        audit(request, "manutenzione_db", f"integrità {res['integrity']}, {res['seconds']} s"
              + (", compattato" if res["vacuum"] else ""))
        return web.json_response(res)

    # ---- ricevitori SIA IP e nodo di riserva
    def rx_out(r: dict) -> dict:
        now = datetime.now(timezone.utc)
        age = (now - parse_iso(r["last_seen"])).total_seconds() if parse_iso(r["last_seen"]) else None
        state = "never" if age is None else ("online" if age <= cfg.rx_offline_after else "offline")
        if not r["enabled"]:
            state = "disabled"
        if r["local"] and cfg.rx_mode == "integrato":
            r = dict(r, status=rx.local_status())
            state = "online" if rx.listeners.tcp or rx.listeners.udp else "offline"
        return dict(r, state=state, age=age)

    def install_info(request, r: dict, token: str | None) -> dict:
        base = page_base(request)
        tok = token or "LA-CHIAVE-DEL-RICEVITORE"
        if r["kind"] == "replica":
            return {"config": f'[replica]\nprimary = "{base}"\ntoken = "{tok}"\ninterval = 300\ntakeover_after = 90'}
        repo = "https://raw.githubusercontent.com/ca-rn/vegl-io/main/install.sh"
        return {"script": f"curl -fsSL {repo} | sudo bash -s -- ricevitore {base} {tok}",
                "docker": (f"docker run -d --name veglio-rx --restart unless-stopped --network host "
                           f"-v veglio-rx:/rx -e VEGLIO_URL={base} -e VEGLIO_TOKEN={tok} "
                           f"-e RX_SPOOL=/rx/spool.db veglio python -m siaip.receiver"),
                "python": f"VEGLIO_URL={base} VEGLIO_TOKEN={tok} python3 -m siaip.receiver"}

    @need("receivers")
    async def receivers_list(request):
        return web.json_response({"receivers": [rx_out(r) for r in store.list_receivers()], "mode": cfg.rx_mode,
                                  "node": rx.node_info(), "accept_unknown": rx.settings["accept_unknown"],
                                  "ban_enabled": rx.settings["ban_enabled"], "ban_minutes": Guard.BAN_SECONDS // 60,
                                  "ban_limit": Guard.BAD_LIMIT, "offline_after": cfg.rx_offline_after,
                                  "page": page_base(request)})

    def validate_rx(d: dict, old: dict | None) -> tuple[dict | None, str | None]:
        out = {}
        if "name" in d or old is None:
            name = str(d.get("name", "")).strip()[:40]
            if not name:
                return None, "Dai un nome al ricevitore"
            if any(r["name"].lower() == name.lower() and (not old or r["id"] != old["id"])
                   for r in store.list_receivers()):
                return None, "Esiste già un ricevitore con questo nome"
            out["name"] = name
        if old is None:
            kind = d.get("kind", "receiver")
            if kind not in ("receiver", "replica"):
                return None, "Tipo non valido"
            out["kind"] = kind
        kind = out.get("kind") or old["kind"]
        if "role" in d:
            if d["role"] not in ("primary", "backup"):
                return None, "Ruolo non valido"
            out["role"] = d["role"]
        if kind == "receiver":
            for k in ("tcp_ports", "udp_ports"):
                if k in d or old is None:
                    p = parse_ports(d.get(k, [10001]))
                    if p is None:
                        return None, f"Porte {k[:3].upper()} non valide: numeri da 1 a 65535 separati da virgola (max 8)"
                    out[k] = p
            tcp = out.get("tcp_ports", old["tcp_ports"] if old else [])
            udp = out.get("udp_ports", old["udp_ports"] if old else [])
            if not tcp and not udp:
                return None, "Serve almeno una porta TCP o UDP"
            if "host" in d:
                host = str(d["host"]).strip() or "0.0.0.0"
                try:
                    ipaddress.ip_address(host)
                except ValueError:
                    return None, "Indirizzo di ascolto non valido (es. 0.0.0.0)"
                out["host"] = host
        else:
            out.setdefault("tcp_ports", [])
            out.setdefault("udp_ports", [])
        if "enabled" in d:
            out["enabled"] = bool(d["enabled"])
        if "notes" in d:
            out["notes"] = str(d["notes"])[:300]
        return out, None

    def write_local_token(tok: str):
        p = Path(cfg.rx_token_file)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(tok)
        try:
            os.chmod(p, 0o600)
        except OSError:
            pass

    @need("receivers")
    async def receiver_create(request):
        d, err = validate_rx(await body(request), None)
        if err:
            return bad(err)
        d.setdefault("role", "backup")
        tok, th = auth.new_token()
        rid = store.save_receiver(d, token_hash=th)
        r = store.get_receiver(rid)
        audit(request, "ricevitore_creato", f"{r['name']} ({r['kind']}, {r['role']})")
        return web.json_response({"receiver": rx_out(r), "token": tok, "install": install_info(request, r, tok)})

    @need("receivers")
    async def receiver_update(request):
        rid = int(request.match_info["id"])
        old = store.get_receiver(rid)
        if not old:
            return bad("Ricevitore non trovato", 404)
        d, err = validate_rx(await body(request), old)
        if err:
            return bad(err)
        store.save_receiver(d, rid)
        r = store.get_receiver(rid)
        changes = ", ".join(f"{k}={d[k]}" for k in d if k != "notes")
        audit(request, "ricevitore_modificato", f"{r['name']}: {changes}")
        if r["local"]:
            rx._configure_local()
            await rx.apply_local_ports()
        if not r["enabled"]:
            rx.rx_offline.discard(rid)
        return web.json_response({"receiver": rx_out(r), "install": install_info(request, r, None)})

    @need("receivers")
    async def receiver_token(request):
        rid = int(request.match_info["id"])
        r = store.get_receiver(rid)
        if not r:
            return bad("Ricevitore non trovato", 404)
        tok, th = auth.new_token()
        store.save_receiver({}, rid, token_hash=th)
        if r["local"]:
            write_local_token(tok)
        audit(request, "ricevitore_chiave", r["name"])
        return web.json_response({"token": tok, "local": r["local"], "install": install_info(request, r, tok)})

    @need("receivers")
    async def receiver_delete(request):
        rid = int(request.match_info["id"])
        r = store.get_receiver(rid)
        if not r:
            return bad("Ricevitore non trovato", 404)
        store.delete_receiver(rid)
        rx.rx_offline.discard(rid)
        audit(request, "ricevitore_eliminato", r["name"])
        if r["local"]:
            rx._configure_local()
        return web.json_response({"ok": True})

    @need("receivers")
    async def receiver_unban(request):
        rid = int(request.match_info["id"])
        r = store.get_receiver(rid)
        ip = str((await body(request)).get("ip", ""))[:64]
        if not r or not ip:
            return bad("Ricevitore non trovato", 404)
        if r["local"] and cfg.rx_mode == "integrato":
            rx.local.guard.unban(ip)
        else:
            rx.unban_queue.setdefault(rid, []).append(ip)
        audit(request, "sblocco_ip", f"{r['name']}: {ip}")
        return web.json_response({"ok": True})

    @need("receivers")
    async def receiver_info(request):
        """Vecchio riepilogo del ricevitore integrato (compatibilità con le pagine già aperte)."""
        return web.json_response({
            "tcp": bool(rx.local.cfg["tcp_ports"]), "udp": bool(rx.local.cfg["udp_ports"]),
            "port": (rx.local.cfg["tcp_ports"] or rx.local.cfg["udp_ports"] or [0])[0], "web_port": cfg.web_port,
            "started": rx.started, "accept_unknown": rx.settings["accept_unknown"],
            "ban_enabled": rx.settings["ban_enabled"], "ban_minutes": Guard.BAN_SECONDS // 60,
            "ban_limit": Guard.BAD_LIMIT, "max_time_skew": cfg.max_skew,
            "connections": sum(rx.guard.connections.values()), "sources": rx.guard.snapshot()[:300]})

    @need("receivers")
    async def receiver_unban_local(request):
        ip = str((await body(request)).get("ip", ""))[:64]
        rx.local.guard.unban(ip)
        for r in store.list_receivers():
            if r["kind"] == "receiver":
                rx.unban_queue.setdefault(r["id"], []).append(ip)
        audit(request, "sblocco_ip", ip)
        return web.json_response({"ok": True})

    # ---- API dei ricevitori (chiave nell'intestazione Authorization)
    async def rx_sync(request):
        r = request[RX_KEY]
        d = await body(request)
        st = d.get("status") if isinstance(d.get("status"), dict) else {}
        if isinstance(st.get("sources"), list):
            st["sources"] = st["sources"][:200]
        store.receiver_seen(r["id"], client_ip(request), st)
        rx.receiver_back(r)
        rx.ingest_seen(d.get("seen") or {})
        if r["kind"] == "replica":
            return web.json_response({"receiver": {"id": r["id"], "name": r["name"], "role": r["role"],
                                                   "kind": r["kind"]}, "config": None, "hash": ""})
        conf, h = rx.rx_config(r)
        return web.json_response({"receiver": {"id": r["id"], "name": r["name"], "role": r["role"], "kind": r["kind"]},
                                  "config": conf if d.get("have") != h else None, "hash": h,
                                  "unban": rx.unban_queue.pop(r["id"], [])})

    async def rx_events(request):
        r = request[RX_KEY]
        d = await body(request)
        items = d.get("items") if isinstance(d.get("items"), list) else []
        accepted = rx.ingest(items[:500], r)
        rx.ingest_seen(d.get("seen") or {})
        store.receiver_seen(r["id"], client_ip(request))
        rx.receiver_back(r)
        return web.json_response({"accepted": accepted})

    async def replica_status(request):
        r = request[RX_KEY]
        store.receiver_seen(r["id"], client_ip(request))
        rx.receiver_back(r)
        st = store.stats()
        last_audit = store.db.execute("SELECT COALESCE(MAX(id),0) FROM audit").fetchone()[0]
        return web.json_response({"node": "replica" if rx.replica else "primary", "version": __version__,
                                  "data_version": f"{st['last_event_id']}-{last_audit}", "time": now_iso()})

    async def replica_snapshot(request):
        """Copia completa e compressa del database per il nodo di riserva."""
        if rx.replica is not None:
            return bad("Questo server è a sua volta una riserva", 409)
        loop = asyncio.get_running_loop()
        fd, tmp = tempfile.mkstemp(prefix="snap-", suffix=".db", dir=Path(cfg.db).parent)
        os.close(fd)
        gz = tmp + ".gz"

        def build():
            Path(tmp).unlink(missing_ok=True)
            store.snapshot(tmp)
            with open(tmp, "rb") as src, gzip.open(gz, "wb", compresslevel=5) as dst:
                shutil.copyfileobj(src, dst)

        try:
            await loop.run_in_executor(None, build)
            resp = web.StreamResponse(headers={"Content-Type": "application/gzip", "Cache-Control": "no-store"})
            resp.content_length = Path(gz).stat().st_size
            await resp.prepare(request)
            with open(gz, "rb") as f:
                while True:
                    chunk = f.read(1 << 16)
                    if not chunk:
                        break
                    await resp.write(chunk)
            await resp.write_eof()
            return resp
        finally:
            for p in (tmp, gz, tmp + "-wal", tmp + "-shm"):
                Path(p).unlink(missing_ok=True)

    # ---- sicurezza: incidenti (NIS2 art. 23), registro attività, revisione accessi, conformità
    def incident_out(i: dict) -> dict:
        """Scadenze della NIS2 per un incidente significativo: preallarme entro 24 ore da quando se ne è venuti
        a conoscenza, notifica entro 72 ore, relazione finale entro un mese dalla notifica."""
        i = dict(i)
        det = parse_iso(i["detected_at"])
        dl = []
        if i["significant"] and det:
            noti = parse_iso(i["notification_at"])
            for key, label, due, done in (
                    ("early_warning", "Preallarme al CSIRT Italia", det + timedelta(hours=24), i["early_warning_at"]),
                    ("notification", "Notifica dell'incidente", det + timedelta(hours=72), i["notification_at"]),
                    ("final_report", "Relazione finale", (noti or det + timedelta(hours=72)) + timedelta(days=30),
                     i["final_report_at"])):
                dl.append({"key": key, "label": label, "due": due.isoformat(timespec="seconds"), "done": done,
                           "overdue": not done and datetime.now(timezone.utc) > due})
        i["deadlines"] = dl
        i["overdue"] = any(x["overdue"] for x in dl)
        return i

    INC_STATUS = ("da_valutare", "aperto", "contenuto", "chiuso")
    INC_SEVERITY = ("bassa", "media", "alta", "critica")
    INC_CATEGORY = ("accesso_non_autorizzato", "malware", "disponibilita", "continuita", "integrita",
                    "riservatezza", "fornitore", "errore_umano", "fisico", "altro")

    def validate_incident(d: dict, new: bool) -> tuple[dict | None, str | None]:
        out = {}
        if new or "title" in d:
            title = str(d.get("title", "")).strip()[:200]
            if not title:
                return None, "Scrivi un titolo per l'incidente"
            out["title"] = title
        for k, allowed in (("status", INC_STATUS), ("severity", INC_SEVERITY), ("category", INC_CATEGORY)):
            if k in d:
                if d[k] not in allowed:
                    return None, f"Valore non valido per {k}"
                out[k] = d[k]
        for k in ("description", "impact", "actions", "root_cause", "authority_ref"):
            if k in d:
                out[k] = str(d[k] or "")[:4000]
        for k in ("detected_at", "early_warning_at", "notification_at", "final_report_at"):
            if k in d:
                if d[k] in ("", None):
                    if k == "detected_at":
                        return None, "Indica quando ve ne siete accorti"
                    out[k] = None
                    continue
                v = parse_iso(str(d[k]))
                if not v:
                    return None, f"Data non valida: {k}"
                out[k] = v.astimezone(timezone.utc).isoformat(timespec="seconds")
        if "significant" in d:
            out["significant"] = bool(d["significant"])
        if out.get("status") == "chiuso":
            out["closed_at"] = now_iso()
        elif "status" in out:
            out["closed_at"] = None
        return out, None

    @need("security")
    async def incidents_list(_):
        return web.json_response({"incidents": [incident_out(i) for i in store.list_incidents()],
                                  "status": INC_STATUS, "severity": INC_SEVERITY, "category": INC_CATEGORY,
                                  "contact": rx.settings.get("security_contact", "")})

    @need("security")
    async def incident_create(request):
        d, err = validate_incident(await body(request), True)
        if err:
            return bad(err)
        d.setdefault("status", "aperto")
        iid = store.save_incident(d, by=who(request))
        audit(request, "incidente_creato", f"n. {iid}: {d['title']}")
        i = incident_out(store.get_incident(iid))
        rx.broadcast({"type": "incident", "incident": i})
        return web.json_response(i)

    @need("security")
    async def incident_update(request):
        iid = int(request.match_info["id"])
        old = store.get_incident(iid)
        if not old:
            return bad("Incidente non trovato", 404)
        d, err = validate_incident(await body(request), False)
        if err:
            return bad(err)
        store.save_incident(d, iid)
        changes = ", ".join(f"{k}={d[k]}" for k in d if k in ("status", "severity", "significant", "early_warning_at",
                                                                "notification_at", "final_report_at"))
        audit(request, "incidente_aggiornato", f"n. {iid}: {changes or 'testo'}")
        i = incident_out(store.get_incident(iid))
        rx.broadcast({"type": "incident", "incident": i})
        return web.json_response(i)

    @need("audit")
    async def audit_verify(request):
        res = await asyncio.get_running_loop().run_in_executor(None, store.verify_audit)
        audit(request, "registro_verificato", "integro" if res["ok"] else f"{len(res['errors'])} errori")
        if not res["ok"]:
            rx.security_event("registro-attivita", "Registro attività alterato", "integrita", "critica",
                              "; ".join(f"riga {e['id']}: {e['why']}" for e in res["errors"][:10]))
        return web.json_response(res)

    @need("audit")
    async def audit_csv(request):
        """Esportazione del registro con le impronte, per conservarlo fuori dal server o darlo a un revisore."""
        rows = store.list_audit(limit=200000, user=request.query.get("user") or None,
                                since=day_start(request.query.get("from")), until=day_start(request.query.get("to"), 1))
        buf = io.StringIO()
        w = SafeCsv(buf)
        w.writerow(["N.", "Quando (UTC)", "Utente", "Indirizzo", "Azione", "Dettaglio", "Impronta precedente", "Impronta"])
        for r in reversed(rows):
            w.writerow([r["id"], r["at"], r["user"], r["ip"], r["action"], r["detail"], r.get("prev_hash") or "",
                        r.get("hash") or ""])
        audit(request, "registro_esportato", f"{len(rows)} righe")
        return web.Response(body=("\ufeff" + buf.getvalue()).encode("utf-8"), content_type="text/csv", charset="utf-8",
                            headers={"Content-Disposition":
                                     f'attachment; filename="registro-attivita-{datetime.now():%Y%m%d-%H%M}.csv"'})

    @need("users")
    async def access_review(request):
        rows = store.access_review()
        inactive = int(rx.settings.get("inactive_days") or 0)
        now = datetime.now(timezone.utc)
        for r in rows:
            last = parse_iso(r["last_login"] or r["created_at"])
            r["days_since_login"] = (now - last).days if last else None
            r["mfa_missing"] = not r["totp_enabled"] and (r["require_2fa"] or (
                rx.settings.get("mfa_privileged", True) and r["privileged"]))
        if request.query.get("format") == "csv":
            buf = io.StringIO()
            w = SafeCsv(buf)
            w.writerow(["Utente", "Nome", "Gruppo", "Attivo", "Amministrazione", "Doppia verifica", "Impianti visibili",
                        "Ultimo accesso", "Giorni dall'ultimo accesso", "Password cambiata", "Sessioni aperte",
                        "Permessi"])
            for r in rows:
                w.writerow([r["username"], r["full_name"], r["group"], "sì" if r["enabled"] else "no",
                            "sì" if r["privileged"] else "no", "sì" if r["totp_enabled"] else "NO",
                            ", ".join(r["accounts"]) or "tutti", r["last_login"] or "mai", r["days_since_login"],
                            r["pw_changed_at"] or "", r["sessions"], ", ".join(r["perms"])])
            audit(request, "revisione_accessi_esportata", f"{len(rows)} utenti")
            return web.Response(body=("\ufeff" + buf.getvalue()).encode("utf-8"), content_type="text/csv",
                                charset="utf-8", headers={"Content-Disposition":
                                                          f'attachment; filename="revisione-accessi-{datetime.now():%Y%m%d}.csv"'})
        return web.json_response({"users": rows, "inactive_days": inactive,
                                  "reviewed_at": rx.settings.get("access_review_at") or None,
                                  "monitors": store.list_monitors()})

    @need("users")
    async def access_review_done(request):
        note = str((await body(request)).get("note", "")).strip()[:500]
        store.set_settings({"access_review_at": now_iso()})
        rx.reload_settings()
        audit(request, "revisione_accessi_eseguita", note)
        return web.json_response({"ok": True, "reviewed_at": rx.settings["access_review_at"]})

    # misure che dipendono dall'organizzazione: il programma le ricorda, chi è responsabile le dichiara
    ORG_MEASURES = [
        ("risk", "Analisi dei rischi e politiche di sicurezza approvate dalla direzione", "art. 21 c.2 a; art. 20",
         "6.1, A.5.1"),
        ("bcp", "Piano di continuità e prova di ripristino da backup (almeno annuale)", "art. 21 c.2 c", "A.5.29, A.5.30"),
        ("supply", "Sicurezza dei fornitori (hosting, connettività, manutenzione) e contratti", "art. 21 c.2 d",
         "A.5.19–A.5.22"),
        ("vuln", "Aggiornamenti e gestione delle vulnerabilità di server e programma", "art. 21 c.2 e", "A.8.8, A.8.9"),
        ("audit", "Verifica periodica dell'efficacia delle misure (audit interno, riesame)", "art. 21 c.2 f",
         "9.2, 9.3, A.5.35"),
        ("training", "Formazione del personale e della direzione sulla sicurezza informatica", "art. 21 c.2 g; art. 20",
         "A.6.3"),
        ("hr", "Gestione del personale: ingresso, cambio mansione, uscita (revoca accessi)", "art. 21 c.2 i",
         "A.6.1, A.6.5, A.5.18"),
        ("assets", "Inventario di server, ricevitori, monitor, account e dati trattati", "art. 21 c.2 i", "A.5.9"),
        ("physical", "Sicurezza fisica della sala operativa e dei server", "art. 21 c.2 i", "A.7.1–A.7.4"),
        ("registration", "Registrazione sulla piattaforma ACN e punto di contatto (se soggetti NIS2)",
         "art. 3, art. 27 (D.Lgs. 138/2024 art. 7)", "A.5.5"),
    ]

    async def compliance_data() -> dict:
        s = rx.settings
        items = []

        def add(key, title, status, detail, nis2, iso, fix=""):
            items.append({"key": key, "title": title, "status": status, "detail": detail, "nis2": nis2, "iso": iso,
                          "fix": fix, "kind": "tecnica"})

        review = store.access_review()
        active = [u for u in review if u["enabled"]]
        priv = [u for u in active if u["privileged"]]
        no_mfa_priv = [u["username"] for u in priv if not u["totp_enabled"]]
        mfa_users = sum(1 for u in active if u["totp_enabled"])
        add("mfa_admin", "Doppia verifica per chi amministra",
            "ok" if s.get("mfa_privileged", True) and not no_mfa_priv else ("warn" if s.get("mfa_privileged", True) else "bad"),
            ("obbligatoria; " if s.get("mfa_privileged", True) else "NON obbligatoria; ")
            + (f"senza doppia verifica: {', '.join(no_mfa_priv)}" if no_mfa_priv else "tutti gli amministratori la usano"),
            "art. 21 c.2 j", "A.8.2, A.8.5", "Gestione → Sicurezza: doppia verifica obbligatoria")
        add("mfa_all", "Doppia verifica per tutti gli utenti",
            "ok" if active and mfa_users == len(active) else "warn",
            f"{mfa_users} utenti attivi su {len(active)} la usano", "art. 21 c.2 j", "A.8.5",
            "Gruppi: «doppia verifica obbligatoria» anche per gli operatori")
        minlen = int(s.get("password_min_length") or 12)
        add("password", "Politica delle password", "ok" if minlen >= 12 else "warn",
            f"almeno {minlen} caratteri, password comuni rifiutate, cifratura PBKDF2-SHA256", "art. 21 c.2 g, j",
            "A.5.17", "Lunghezza minima di almeno 12")
        idle = int(s.get("session_idle_minutes") or 0)
        add("session", "Chiusura delle sessioni inattive", "ok" if 0 < idle <= 480 else "warn",
            f"dopo {idle} minuti" if idle else "disattivata", "art. 21 c.2 i", "A.8.5")
        days = int(s.get("inactive_days") or 0)
        stale = [u["username"] for u in active if (parse_iso(u["last_login"] or u["created_at"]) or datetime.now(timezone.utc))
                 < datetime.now(timezone.utc) - timedelta(days=days or 90)]
        add("inactive", "Utenti inattivi disattivati", "ok" if days and not stale else "warn",
            (f"dopo {days} giorni senza accesso" if days else "disattivazione automatica spenta")
            + (f"; inattivi: {', '.join(stale)}" if stale else ""), "art. 21 c.2 i", "A.5.18")
        rev = parse_iso(s.get("access_review_at") or "")
        add("review", "Revisione periodica degli accessi",
            "ok" if rev and rev > datetime.now(timezone.utc) - timedelta(days=180) else "warn",
            f"ultima il {rev.astimezone(rx.tz):%d/%m/%Y}" if rev else "mai eseguita", "art. 21 c.2 i", "A.5.15, A.5.18",
            "Sicurezza → Revisione accessi: controlla e conferma ogni 6 mesi")
        https = str(s.get("page_url") or "").startswith("https://") or cfg.secure_cookie
        add("https", "Pagina solo in HTTPS", "ok" if https else "bad",
            "indirizzo della pagina in HTTPS" if https else "indirizzo della pagina non impostato o senza HTTPS",
            "art. 21 c.2 h", "A.8.24, A.8.20", "Impostazioni: indirizzo della pagina https://…")
        custs = list(rx.customers.values())
        enc = sum(1 for c in custs if c["key"])
        add("sia_aes", "Cifratura AES delle centrali (SIA DC-09)", "ok" if custs and enc == len(custs) else "warn",
            f"{enc} impianti su {len(custs)} con chiave AES", "art. 21 c.2 h", "A.8.24")
        add("unknown", "Solo centrali registrate", "ok" if not s.get("accept_unknown", True) else "warn",
            "le centrali sconosciute vengono rifiutate" if not s.get("accept_unknown", True)
            else "accetta anche centrali non registrate", "art. 21 c.2 e", "A.8.20, A.8.22")
        add("ban", "Blocco automatico degli indirizzi ostili", "ok" if s.get("ban_enabled", True) else "warn",
            "attivo" if s.get("ban_enabled", True) else "spento", "art. 21 c.2 e", "A.8.20")
        v = await asyncio.get_running_loop().run_in_executor(None, store.verify_audit)
        add("audit_chain", "Registro attività integro (catena di impronte)", "ok" if v["ok"] else "bad",
            f"{v['rows']} righe verificate" + ("" if v["ok"] else f", {len(v['errors'])} alterazioni"),
            "art. 21 c.2 b, f", "A.8.15, A.5.28")
        keep = int(s.get("audit_keep_days") or 730)
        add("audit_keep", "Conservazione del registro attività", "ok" if keep >= 365 else "warn",
            f"{keep} giorni", "art. 21 c.2 b", "A.8.15")
        files = backup_files()
        last = datetime.fromtimestamp(files[0].stat().st_mtime, timezone.utc) if files else None
        add("backup", "Backup giornaliero", "ok" if last and last > datetime.now(timezone.utc) - timedelta(hours=26) else "bad",
            f"ultimo {last.astimezone(rx.tz):%d/%m %H:%M}, {len(files)} copie" if last else "nessun backup",
            "art. 21 c.2 c", "A.8.13")
        infos = await asyncio.get_running_loop().run_in_executor(None, lambda: [catalog(f) for f in files[:60]])
        badb = [f.name for f, i in zip(files, infos) if not i.get("ok")]
        add("backup_check", "Backup controllati e non alterati", "ok" if files and not badb else ("bad" if badb else "warn"),
            f"non validi: {', '.join(badb[:5])}" if badb else f"{len(infos)} controllati (integrità e impronta SHA-256)",
            "art. 21 c.2 c", "A.8.13", "Backup → Ricontrolla tutti")
        reps = [r for r in store.list_receivers() if r["enabled"]]
        rxs = [r for r in reps if r["kind"] == "receiver"]
        replica = [r for r in reps if r["kind"] == "replica"] or (rx.replica and [1])
        add("replica", "Nodo di riserva (copia della centrale su un altro server)", "ok" if replica else "warn",
            "configurato" if replica else "nessuna riserva: se il server si ferma non si ricevono allarmi",
            "art. 21 c.2 c", "A.8.14, A.5.30", "Ricevitori → aggiungi nodo di riserva")
        add("rx_redundancy", "Ricevitori ridondati", "ok" if len(rxs) >= 2 else "warn",
            f"{len(rxs)} ricevitori attivi", "art. 21 c.2 c", "A.8.14", "Ricevitori → aggiungi ricevitore di backup")
        down = [r["name"] for r in reps if r["id"] in rx.rx_offline]
        add("rx_online", "Ricevitori e riserva in linea", "ok" if not down else "bad",
            f"non in linea: {', '.join(down)}" if down else "tutti in linea", "art. 21 c.2 b, c", "A.8.16")
        incs = [incident_out(i) for i in store.list_incidents(open_only=True)]
        over = [i for i in incs if i["overdue"]]
        todo = [i for i in incs if i["status"] == "da_valutare"]
        add("incidents", "Incidenti di sicurezza gestiti nei tempi", "bad" if over else ("warn" if todo else "ok"),
            (f"{len(over)} con scadenze NIS2 superate; " if over else "") + f"{len(todo)} da valutare, {len(incs)} aperti",
            "art. 21 c.2 b; art. 23", "A.5.24–A.5.27")
        contact = str(s.get("security_contact") or "").strip()
        add("contact", "Referente per la sicurezza e contatto CSIRT", "ok" if contact else "warn",
            contact or "non indicato", "art. 23", "A.5.5, A.5.2", "Gestione → Sicurezza: referente")
        att = s.get("compliance_attest") or {}
        for key, title, nis2, iso in ORG_MEASURES:
            a = att.get(key) or {}
            at = parse_iso(a.get("at") or "")
            fresh = bool(at and at > datetime.now(timezone.utc) - timedelta(days=365))
            items.append({"key": key, "title": title, "kind": "organizzativa", "nis2": nis2, "iso": iso,
                          "status": "ok" if fresh else "todo",
                          "detail": (f"dichiarata da {a.get('by')} il {at.astimezone(rx.tz):%d/%m/%Y}"
                                     + (f": {a.get('note')}" if a.get("note") else "")) if at else "da fare o da dichiarare",
                          "fix": "" if fresh else "Rinnova ogni anno"})
        counts = {k: sum(1 for i in items if i["status"] == k) for k in ("ok", "warn", "bad", "todo")}
        return {"generated": now_iso(), "items": items, "counts": counts, "version": __version__,
                "center": rx.settings.get("center_name", ""), "node": rx.node_info(),
                "note": "Vegl-IO fornisce le misure tecniche e le registrazioni; la conformità a NIS2 e la "
                        "certificazione ISO/IEC 27001 riguardano l'intera organizzazione (sistema di gestione, "
                        "analisi dei rischi, responsabilità della direzione)."}

    @need("security")
    async def compliance(request):
        return web.json_response(await compliance_data())

    @need("security")
    async def compliance_attest(request):
        d = await body(request)
        key = str(d.get("key", ""))
        if key not in {m[0] for m in ORG_MEASURES}:
            return bad("Misura non trovata")
        att = dict(rx.settings.get("compliance_attest") or {})
        if d.get("clear"):
            att.pop(key, None)
        else:
            att[key] = {"at": now_iso(), "by": who(request), "note": str(d.get("note", "")).strip()[:300]}
        store.set_settings({"compliance_attest": att})
        rx.reload_settings()
        audit(request, "misura_dichiarata" if not d.get("clear") else "misura_ritirata", f"{key} {d.get('note', '')}")
        return web.json_response({"ok": True})

    # ---- websocket
    async def ws_handler(request: web.Request):
        ws = web.WebSocketResponse(heartbeat=25)
        await ws.prepare(request)
        u = request[USER_KEY]
        if u["role"] == "monitor":
            mtok = request.cookies.get(MONITOR_COOKIE, "")
            rx.watchers.add(ws)
            # solo se è entrato con la sua chiave (non per indirizzo fidato con un cookie vecchio)
            rx.watcher_tokens[ws] = auth.token_hash(mtok) if mtok and u.get("monitor_id") else None
        else:
            tok = request.cookies.get(COOKIE, "")
            # sid: la connessione si chiude se la sessione termina o l'utente cambia (vedi revalidate_clients)
            rx.clients[ws] = {"username": u["username"], "full_name": u.get("full_name") or "", "scope": scope(request),
                              "perms": set(u.get("perms") or []), "sid": auth.token_hash(tok) if tok else None,
                              "uid": u["id"],
                              # guardia vera (non l'amministratore, che ha tutti i permessi): la pagina mostra se ha l'app aperta
                              "guard": any(g["id"] == u["id"] for g in store.guard_users())}
            if "events.view" in (u.get("perms") or []):
                await ws.send_json({"type": "accounts", "accounts": scoped_status(request)})
            rx.push_presence()
            if rx.clients[ws]["guard"]:
                rx.broadcast({"type": "guards"})       # il pallino «app collegata» nella pagina
        try:
            async for msg in ws:
                if msg.type == WSMsgType.ERROR:
                    break
        finally:
            rx.watchers.discard(ws)
            rx.watcher_tokens.pop(ws, None)
            gone = rx.clients.pop(ws, None)
            if gone is not None:
                rx.push_presence()
                if gone.get("guard"):
                    rx.broadcast({"type": "guards"})
        return ws

    app = web.Application(middlewares=[security], client_max_size=4 * 1024 * 1024)
    app.add_routes([
        web.get("/", index),
        web.get("/sinottico", synoptic_page),
        web.get("/api/synoptic", synoptic),
        web.get("/login", login_page),
        web.get("/healthz", healthz),
        web.post("/api/login", login),
        web.post("/api/login/2fa", login_2fa),
        web.post("/api/login/2fa/send", login_2fa_send),
        web.post("/api/login/2fa/setup", login_2fa_setup),
        web.post("/api/logout", logout),
        web.get("/api/me", me),
        web.post("/api/me/password", change_my_password),
        web.post("/api/me/contacts", change_my_contacts),
        web.post("/api/me/logout_others", logout_others),
        web.post("/api/me/2fa/setup", my_2fa_setup),
        web.post("/api/me/2fa/enable", my_2fa_enable),
        web.post("/api/me/2fa/disable", my_2fa_disable),
        web.post("/api/me/2fa/recovery", my_2fa_recovery),
        web.get("/api/meta", meta),
        web.get("/api/brand", brand_info),
        web.get("/api/events", events),
        web.get("/api/events/{id:\\d+}", event_get),
        web.get("/api/events/{id:\\d+}/nearest", event_nearest),
        web.post("/api/events/{id:\\d+}/take", event_take),
        web.post("/api/events/{id:\\d+}/close", event_close),
        web.post("/api/events/{id:\\d+}/notes", event_note),
        web.get("/api/events/{id:\\d+}/report", event_report_get),
        web.post("/api/events/{id:\\d+}/report", event_report_send),
        web.post("/api/geocode", geocode_lookup),
        web.post("/api/events/{id:\\d+}/ack", ack),
        web.post("/api/ack_all", ack_all),
        web.get("/api/accounts", accounts),
        web.get("/api/report", report_stats),
        web.get("/api/report.csv", report_csv),
        web.get("/api/customers", customers_list),
        web.post("/api/customers", customer_create),
        web.get("/api/customers/{id:\\d+}", customer_get),
        web.put("/api/customers/{id:\\d+}", customer_update),
        web.delete("/api/customers/{id:\\d+}", customer_delete),
        web.post("/api/customers/{id:\\d+}/test", customer_test),
        web.get("/api/customers/{id:\\d+}/smtp", customer_smtp_get),
        web.post("/api/customers/{id:\\d+}/smtp", customer_smtp_new),
        web.delete("/api/customers/{id:\\d+}/smtp", customer_smtp_delete),
        web.get("/api/media/{id:\\d+}", media_get),
        web.get("/api/smtp", smtp_info),
        web.post("/api/customers/{id:\\d+}/notices", notice_add),
        web.delete("/api/notices/{id:\\d+}", notice_delete),
        web.post("/api/events/{id:\\d+}/dispatch", event_dispatch),
        web.post("/api/dispatches/{id:\\d+}/arrive", dispatch_arrive),
        web.post("/api/dispatches/{id:\\d+}/end", dispatch_end),
        web.get("/api/guard/state", guard_state),
        web.post("/api/guard/shift/start", guard_shift_start),
        web.post("/api/guard/shift/end", guard_shift_end),
        web.post("/api/guard/positions", guard_positions),
        web.post("/api/guard/jobs/{id:\\d+}/accept", guard_job_accept),
        web.post("/api/guard/jobs/{id:\\d+}/arrive", guard_job_arrive),
        web.post("/api/guard/jobs/{id:\\d+}/end", guard_job_end),
        web.post("/api/guard/jobs/{id:\\d+}/support", guard_job_support),
        web.post("/api/guard/jobs/{id:\\d+}/photo", guard_job_photo),
        web.get("/api/guard/chat", guard_chat_list),
        web.post("/api/guard/chat", guard_chat_send),
        web.post("/api/guard/chat/read", guard_chat_read),
        web.get("/api/guard/chat/{id:\\d+}/photo", guard_chat_photo),
        web.post("/api/guard/rounds/{id:\\d+}/start", guard_round_start),
        web.post("/api/guard/runs/{id:[A-Za-z0-9_.-]+}/scan", guard_run_scan),
        web.post("/api/guard/runs/{id:[A-Za-z0-9_.-]+}/end", guard_run_end),
        web.get("/api/guards", guards_list),
        web.get("/api/rota", rota_list),
        web.post("/api/rota", rota_save),
        web.put("/api/rota/{id:\\d+}", rota_save),
        web.delete("/api/rota/{id:\\d+}", rota_delete),
        web.post("/api/rota/send", rota_send),
        web.post("/api/rota/copy", rota_copy),
        web.post("/api/guard/rota/seen", guard_rota_seen),
        web.get("/api/guards/{id:\\d+}/track", guard_track),
        web.get("/api/guards/{id:\\d+}/chat", guards_chat_list),
        web.post("/api/guards/{id:\\d+}/chat", guards_chat_send),
        web.post("/api/guards/{id:\\d+}/chat/read", guards_chat_read),
        web.get("/api/rounds", rounds_list),
        web.post("/api/rounds", round_create),
        web.put("/api/rounds/{id:\\d+}", round_update),
        web.delete("/api/rounds/{id:\\d+}", round_delete),
        web.get("/api/rounds/{id:\\d+}/qr", round_qr),
        web.get("/api/runs", runs_list),
        web.get("/api/runs/{id:\\d+}", run_get),
        web.get("/api/journal", journal_list),
        web.post("/api/journal", journal_add),
        web.delete("/api/journal/{id:\\d+}", journal_delete),
        web.get("/api/dashboard", dashboard),
        web.get("/api/stats/days", stats_days),
        web.get("/api/push/key", push_key),
        web.post("/api/push/subscribe", push_subscribe),
        web.post("/api/push/unsubscribe", push_unsubscribe),
        web.post("/api/push/test", push_test),
        web.get("/sw.js", service_worker),
        web.get("/api/users", users_list),
        web.post("/api/users", user_create),
        web.put("/api/users/{id:\\d+}", user_update),
        web.delete("/api/users/{id:\\d+}", user_delete),
        web.post("/api/users/{id:\\d+}/2fa/reset", user_2fa_reset),
        web.post("/api/groups", group_create),
        web.put("/api/groups/{id:\\d+}", group_update),
        web.delete("/api/groups/{id:\\d+}", group_delete),
        web.get("/api/monitors", monitors_list),
        web.post("/api/monitors", monitor_create),
        web.put("/api/monitors/{id:\\d+}", monitor_update),
        web.delete("/api/monitors/{id:\\d+}", monitor_delete),
        web.get("/api/audit", audit_list),
        web.get("/api/settings", settings_get),
        web.put("/api/settings", settings_put),
        web.post("/api/settings/test", settings_test),
        web.get("/api/backups", backups_list),
        web.post("/api/backups", backup_create),
        web.post("/api/backups/reindex", backups_reindex),
        web.post("/api/backups/upload", backup_upload),
        web.get("/api/backups/{name}", backup_download),
        web.delete("/api/backups/{name}", backup_delete),
        web.post("/api/backups/{name}/restore", backup_restore),
        web.post("/api/maintenance", maintenance),
        web.get("/api/receivers", receivers_list),
        web.post("/api/receivers", receiver_create),
        web.put("/api/receivers/{id:\\d+}", receiver_update),
        web.post("/api/receivers/{id:\\d+}/token", receiver_token),
        web.delete("/api/receivers/{id:\\d+}", receiver_delete),
        web.post("/api/receivers/{id:\\d+}/unban", receiver_unban),
        web.get("/api/receiver", receiver_info),
        web.post("/api/receiver/unban", receiver_unban_local),
        web.post("/api/rx/sync", rx_sync),
        web.post("/api/rx/events", rx_events),
        web.get("/api/replica/status", replica_status),
        web.get("/api/replica/snapshot", replica_snapshot),
        web.get("/api/security/incidents", incidents_list),
        web.post("/api/security/incidents", incident_create),
        web.put("/api/security/incidents/{id:\\d+}", incident_update),
        web.post("/api/security/audit/verify", audit_verify),
        web.get("/api/security/audit.csv", audit_csv),
        web.get("/api/security/access", access_review),
        web.post("/api/security/access/reviewed", access_review_done),
        web.get("/api/security/compliance", compliance),
        web.post("/api/security/compliance/attest", compliance_attest),
        web.get("/ws", ws_handler),
        web.static("/static", STATIC),
    ])
    app["write_local_token"] = write_local_token
    return app


def import_config_accounts(cfg: Config, store: Store):
    """Al primo avvio porta nel database i clienti scritti nel config.toml."""
    if not cfg.import_accounts or store.list_customers():
        return
    for a in cfg.import_accounts:
        acc = str(a.get("id", "")).upper()
        if not ACCOUNT_RE.match(acc):
            continue
        store.save_customer({
            "account": acc, "name": a.get("name", acc), "aes_key": a.get("key", ""),
            "supervision_timeout": a.get("supervision_timeout", 0),
            "zones": [{"number": k, "name": v} for k, v in a.get("zones", {}).items()],
            "users": [{"number": k, "name": v} for k, v in a.get("users", {}).items()],
        })
        log.info("importato dal config il cliente %s", acc)


def ensure_local_receiver(rx: Centrale, cfg: Config):
    """Il primo ricevitore («Principale») si crea da solo con le porte del config.toml; la sua chiave va nel
    file letto dal container veglio-rx installato insieme alla centrale."""
    store = rx.store
    rows = [r for r in store.list_receivers() if r["kind"] == "receiver"]
    local = next((r for r in rows if r["local"]), None)
    if rows and not local:
        return
    token_file = Path(cfg.rx_token_file)
    if local and (cfg.rx_mode == "integrato" or token_file.exists()):
        return
    tok, th = auth.new_token()
    if local:
        store.save_receiver({}, local["id"], token_hash=th)
        log.info("chiave del ricevitore locale rigenerata in %s", token_file)
    else:
        store.save_receiver({"name": "Principale", "kind": "receiver", "role": "primary", "host": cfg.rx_host,
                             "tcp_ports": [cfg.rx_port] if cfg.rx_tcp else [],
                             "udp_ports": [cfg.rx_port] if cfg.rx_udp else [], "local": True, "enabled": True},
                            token_hash=th)
        log.info("creato il ricevitore «Principale» (porta %d)", cfg.rx_port)
    token_file.parent.mkdir(parents=True, exist_ok=True)
    token_file.write_text(tok)
    try:
        os.chmod(token_file, 0o600)
    except OSError:
        pass


async def main_async(cfg: Config):
    store = Store(cfg.db)
    import_config_accounts(cfg, store)
    rx = Centrale(cfg, store)
    loop = asyncio.get_running_loop()
    stop = asyncio.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:   # Windows
            pass

    if cfg.replica_url:
        if not cfg.replica_token:
            log.error("[replica] senza token: crea la riserva nel principale (Gestione → Ricevitori) e copia la chiave")
        rx.replica = Replica(rx, cfg.replica_url, cfg.replica_token, cfg.replica_interval, cfg.replica_takeover,
                             cfg.replica_verify_tls)
        log.info("NODO DI RISERVA del principale %s (copia ogni %d s, subentra dopo %d s di silenzio)",
                 cfg.replica_url, rx.replica.interval, rx.replica.takeover_after)
    else:
        ensure_local_receiver(rx, cfg)
    rx._configure_local()
    if cfg.rx_mode == "integrato":
        await rx.apply_local_ports()
        log.info("ricevitore SIA integrato nella centrale")
    else:
        log.info("ricevitori SIA separati: aspetto i messaggi su /api/rx (container veglio-rx)")

    if cfg.smtp_enabled:
        await rx.smtp.start()

    runner = web.AppRunner(make_app(rx, cfg), access_log=None)
    await runner.setup()
    await web.TCPSite(runner, cfg.web_host, cfg.web_port).start()
    log.info("Vegl-IO %s: interfaccia web su http://%s:%d", __version__, cfg.web_host, cfg.web_port)
    log.info("clienti registrati: %d", len(rx.customers))
    if store.count_users() == 0:
        log.warning("NESSUN UTENTE: crealo con  python -m siaip.admin add admin --group admin")

    tasks = [asyncio.create_task(rx.supervision_loop())]
    tasks.append(asyncio.create_task(rx.geocode_loop()))
    if rx.replica:
        tasks.append(asyncio.create_task(rx.replica.loop()))
    await stop.wait()
    log.info("arresto in corso")
    for t in tasks:
        t.cancel()
    await rx.listeners.close()
    await rx.smtp.stop()
    await runner.cleanup()
    store.close()


def main():
    ap = argparse.ArgumentParser(description="Vegl-IO (SIA DC-09)")
    ap.add_argument("-c", "--config", default="config.toml")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    try:
        asyncio.run(main_async(Config(a.config)))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
