"""
Alarmio: ricevitore SIA DC-09 + interfaccia web.

Avvio:  python3 -m siaip.server -c config.toml
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import hmac
import io
import ipaddress
import json
import logging
import mimetypes
import re
import signal
import sqlite3
import time
from datetime import date, datetime, timedelta, timezone
from datetime import time as dtime
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from aiohttp import WSMsgType, web

try:
    import tomllib                      # Python 3.11+
except ModuleNotFoundError:
    import tomli as tomllib             # Python 3.10: pacchetto python3-tomli

from . import auth, codes, dc09, notify, schedule, smtp, webpush
from .store import ATTENTION, OUTCOMES, Store, norm_num, now_iso

log = logging.getLogger("siaip")
mimetypes.add_type("application/manifest+json", ".webmanifest")
STATIC = Path(__file__).parent / "static"
COOKIE = "siaip_session"
MONITOR_COOKIE = "siaip_monitor"
ACCOUNT_RE = re.compile(r"^[0-9A-F]{1,16}$")
ZONE_TYPES = ("", "furto", "perimetrale", "volumetrica", "24h", "incendio", "gas", "allagamento",
              "panico", "tecnica", "manomissione", "altro")
PARTIAL_CODES = {"CG", "NL"}
USER_KEY = web.RequestKey("user", dict) if hasattr(web, "RequestKey") else "user"


# --------------------------------------------------------------------------- config
class Config:
    def __init__(self, path: str):
        with open(path, "rb") as f:
            c = tomllib.load(f)
        r, w, s = c.get("receiver", {}), c.get("web", {}), c.get("storage", {})
        self.rx_host = r.get("host", "0.0.0.0")
        self.rx_port = int(r.get("port", 10001))
        self.rx_tcp = bool(r.get("tcp", True))
        self.rx_udp = bool(r.get("udp", True))
        self.accept_unknown = r.get("unknown_accounts", "accept") == "accept"
        self.max_skew = int(r.get("max_time_skew", 0))
        self.web_host = w.get("host", "0.0.0.0")
        self.web_port = int(w.get("port", 8080))
        # indirizzi/reti che vedono la pagina senza login (es. il Raspberry col monitor), ruolo "monitor"
        self.trusted = [ipaddress.ip_network(n, strict=False) for n in w.get("trusted", [])]
        # chiave segreta del monitor: chi apre /sinottico?k=CHIAVE vede il sinottico senza login,
        # anche da internet (il Raspberry col monitor). Vuota o corta (< 24 caratteri) = spenta.
        mk = str(w.get("monitor_key", "")).strip()
        self.monitor_key = mk if len(mk) >= 24 else ""
        # reverse proxy HTTPS (es. Caddy sullo stesso server): da questi indirizzi si accetta X-Forwarded-For
        self.trusted_proxies = [ipaddress.ip_network(n, strict=False)
                                for n in w.get("trusted_proxies", ["127.0.0.1", "::1"])]
        self.max_conn_per_ip = int(r.get("max_connections_per_ip", 10))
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
        # molte telecamere non sanno cifrare: l'accesso senza TLS è permesso, salvo diversa scelta
        self.smtp_allow_plain_auth = bool(m.get("allow_plain_auth", True))
        base = Path(path).resolve().parent
        self.db = str((base / s.get("db", "siaip.db")).resolve())
        self.backup_dir = str(Path(self.db).parent / "backups")
        self.keep_days = int(s.get("keep_days", 365))
        # i blocchi [[account]] vengono importati come clienti solo al primo avvio
        self.import_accounts = c.get("account", [])


def parse_iso(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        d = datetime.fromisoformat(s)
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def ip_of(remote: str) -> str:
    """'1.2.3.4:5678' -> '1.2.3.4' ; '[::1]:5' o '::1:5' -> '::1'"""
    return remote.rsplit(":", 1)[0].strip("[]") if remote else ""


# --------------------------------------------------------------------------- protezione ricevitore
class Guard:
    """Statistiche per indirizzo IP e blocco temporaneo di chi manda solo dati non validi
    (scanner di internet, apparati configurati male)."""
    BAD_LIMIT = 20          # frame non validi...
    WINDOW = 60             # ...in questi secondi
    BAN_SECONDS = 900

    def __init__(self):
        self.sources: dict[str, dict] = {}
        self.connections: dict[str, int] = {}

    def _src(self, ip: str) -> dict:
        s = self.sources.get(ip)
        if s is None:
            if len(self.sources) > 5000:     # non crescere all'infinito
                oldest = sorted(self.sources, key=lambda k: self.sources[k]["last"])[:1000]
                for k in oldest:
                    self.sources.pop(k, None)
            s = self.sources[ip] = {"ip": ip, "first": now_iso(), "last": now_iso(), "ok": 0, "bad": 0,
                                    "recent_bad": [], "accounts": [], "last_error": "", "banned_until": 0.0}
        return s

    def banned(self, ip: str) -> bool:
        s = self.sources.get(ip)
        return bool(s and s["banned_until"] > time.time())

    def ok(self, ip: str, account: str):
        s = self._src(ip)
        s["ok"] += 1
        s["last"] = now_iso()
        s["recent_bad"] = []
        if account and account not in s["accounts"]:
            s["accounts"] = (s["accounts"] + [account])[-10:]

    def bad(self, ip: str, why: str, ban_enabled: bool) -> bool:
        """Registra un frame non valido; True se l'IP viene bloccato adesso."""
        s = self._src(ip)
        now = time.time()
        s["bad"] += 1
        s["last"] = now_iso()
        s["last_error"] = why[:200]
        s["recent_bad"] = [t for t in s["recent_bad"] if now - t < self.WINDOW] + [now]
        if ban_enabled and len(s["recent_bad"]) >= self.BAD_LIMIT and s["banned_until"] <= now:
            s["banned_until"] = now + self.BAN_SECONDS
            s["recent_bad"] = []
            return True
        return False

    def unban(self, ip: str):
        if ip in self.sources:
            self.sources[ip]["banned_until"] = 0.0
            self.sources[ip]["recent_bad"] = []

    def snapshot(self) -> list[dict]:
        now = time.time()
        out = []
        for s in self.sources.values():
            d = {k: v for k, v in s.items() if k != "recent_bad"}
            d["banned"] = s["banned_until"] > now
            d["banned_until"] = (datetime.fromtimestamp(s["banned_until"], timezone.utc).isoformat(timespec="seconds")
                                 if d["banned"] else None)
            d["connections"] = self.connections.get(s["ip"], 0)
            out.append(d)
        return sorted(out, key=lambda d: d["last"], reverse=True)


# --------------------------------------------------------------------------- core
class Receiver:
    def __init__(self, cfg: Config, store: Store):
        self.cfg, self.store = cfg, store
        self.clients: dict[web.WebSocketResponse, dict] = {}   # pagine degli operatori -> chi è collegato
        self.watchers: set[web.WebSocketResponse] = set()     # sinottici in sola visione
        self.tz = timezone.utc
        stored = store.get_settings()
        try:
            self.vapid = webpush.Vapid(stored.get("vapid_private") or None)
        except (ValueError, TypeError):
            self.vapid = webpush.Vapid()
        if stored.get("vapid_private") != self.vapid.pem():
            store.set_settings({"vapid_private": self.vapid.pem()})
        self.recent: dict[tuple[str, str], float] = {}   # (account, seq) -> istante, anti-duplicati
        self.offline: set[str] = set()
        self.customers: dict[str, dict] = {}
        self.settings: dict = {}
        self.tasks: set[asyncio.Task] = set()
        self.guard = Guard()
        self.started = now_iso()
        self.reload_customers()
        self.reload_settings()
        self.smtp = smtp.SMTPReceiver(self, cfg)

    def reload_customers(self):
        out = {}
        for c in self.store.all_customers_full():
            try:
                key = dc09.parse_key(c["aes_key"])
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

    def now_local(self) -> datetime:
        return datetime.now(self.tz)

    def presence_info(self) -> list[dict]:
        seen = {u["username"]: u for u in self.clients.values()}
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

    # ---- elaborazione di un frame
    def _reject(self, remote: str, why: str, text: str) -> bytes:
        ip = ip_of(remote)
        s = self.guard.sources.get(ip)
        quiet = s is not None and s["bad"] > 5 and s["ok"] == 0      # non riempire il log con lo stesso apparato
        (log.debug if quiet else log.warning)("NAK a %s: %s | %r", remote, why, text[:120])
        if self.guard.bad(ip, why, self.settings.get("ban_enabled", True)):
            log.warning("IP %s bloccato per %d minuti: troppi dati non validi (%s)", ip,
                        Guard.BAN_SECONDS // 60, why)
        return dc09.build_nak()

    def handle_frame(self, text: str, remote: str) -> bytes:
        try:
            frame = dc09.parse_frame(text, self.keys())
        except dc09.DC09Error as e:
            return self._reject(remote, str(e), text)

        cust = self.customers.get(frame.account)
        if cust is None and not self.settings.get("accept_unknown", True):
            return self._reject(remote, f"account {frame.account} non registrato", text)
        key = cust["key"] if cust else None

        if self.cfg.max_skew and frame.panel_time:
            skew = (frame.panel_time - datetime.now(timezone.utc)).total_seconds()
            if abs(skew) > self.cfg.max_skew:
                return self._reject(remote, f"orario centrale {frame.account} fuori tolleranza ({skew:+.0f}s)", text)
        self.guard.ok(ip_of(remote), frame.account)

        if frame.msg_id not in ("SIA-DCS", "ADM-CID", "NULL"):
            log.info("ID messaggio non gestito %s da %s", frame.msg_id, frame.account)
            return dc09.build_duh(frame)

        self.store.touch_account(frame.account, remote)
        if frame.account in self.offline:
            self.offline.discard(frame.account)
            self._synthetic(frame.account, "SUPR", "Comunicazione centrale ripristinata", "restore")

        dup_key = (frame.account, frame.seq)
        now = time.monotonic()
        self.recent = {k: t for k, t in self.recent.items() if now - t < 120}
        if frame.is_heartbeat:
            log.debug("supervisione da %s (%s)", frame.account, remote)
        elif dup_key in self.recent:
            log.info("duplicato %s seq %s ignorato (ACK reinviato)", *dup_key)
        else:
            self.recent[dup_key] = now
            for ev in codes.decode(frame.msg_id, frame.data, frame.extended):
                self._save(frame, ev, remote, cust)
        asyncio.get_running_loop().call_soon(self.push_accounts)
        return dc09.build_ack(frame, key)

    def _save(self, frame: dc09.Frame, ev: codes.Event, remote: str, cust: dict | None):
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
            panel_time=frame.panel_time.isoformat() if frame.panel_time else None,
            account=frame.account,
            site=cust["name"] if cust else f"Account {frame.account} (non registrato)",
            protocol=frame.msg_id, seq=frame.seq,
            code=ev.code, description=ev.description, category=ev.category,
            area=area, area_name=area_name, zone=zone, zone_name=zones.get(zone, ""),
            user=user_txt, text=ev.text, remote=remote, raw=frame.raw,
            in_test=1 if self.in_test(frame.account) else 0,
        )
        log.info("EVENTO %s [%s] %s zona=%s area=%s%s", row["site"], ev.code, ev.description, zone, ev.area,
                 " (in test)" if row["in_test"] else "")
        if cust and ev.category in ("arm", "disarm"):
            st = "disarmed" if ev.category == "disarm" else (
                "partial" if ev.code in PARTIAL_CODES or ev.code[-3:] in ("441", "456") else "armed")
            # lo stato si applica alla partizione dichiarata dalla centrale (non a quella della zona)
            part = norm_num(ev.area) if ev.area and norm_num(ev.area) != "0" else ""
            detail = ", ".join(x for x in (
                (f"partizione {part}" + (f" {cust['partitions'][part]}" if part in cust["partitions"] else ""))
                if part else "", f"utente {user_txt}" if user_txt else "") if x)
            overall, _ = self.store.set_arm_state(frame.account, part, st, detail)
            cust.update(arm_state=overall, arm_detail=detail, arm_changed_at=now_iso())
        self.broadcast({"type": "event", "event": row})
        self._maybe_notify(row)
        # il ripristino della zona si vede sugli allarmi della stessa zona ancora recenti
        if ev.category == "restore" and zone:
            ids = self.store.mark_restored(frame.account, zone)
            if ids:
                self.broadcast({"type": "update", "events": [self.store.get_event(i) for i in ids]})
        # disinserimento fuori dall'orario di apertura dell'impianto
        if cust and ev.category == "disarm":
            why = schedule.disarm_outside(cust["schedule"], cust["closed"], cust["grace"], self.now_local())
            if why:
                self._synthetic(frame.account, "OFH", why, "schedule", zone=zone, area=area,
                                area_name=area_name, user=user_txt)

    def _synthetic(self, account: str, code: str, desc: str, cat: str, **extra):
        cust = self.customers.get(account)
        row = self.store.add_event(account=account, site=cust["name"] if cust else account,
                                   protocol="RICEVITORE", code=code, description=desc, category=cat,
                                   in_test=1 if self.in_test(account) else 0, **extra)
        self.broadcast({"type": "event", "event": row})
        self._maybe_notify(row)

    def _maybe_notify(self, row: dict):
        if row["in_test"] or row["category"] not in self.settings["notify_categories"]:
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
                await self.push(notify.format_push(row, prefix))
        self.spawn(run())

    async def push(self, message: dict, user: str | None = None) -> tuple[int, list[str]]:
        subs = self.store.list_push_subs(user)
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

    # ---- stato centrali / clienti
    def account_status(self) -> list[dict]:
        seen = self.store.accounts_seen()
        unacked = self.store.unacked_by_account()
        arm = self.store.all_arm_states()
        out = []
        for acc in sorted(set(seen) | set(self.customers)):
            c = self.customers.get(acc)
            s = seen.get(acc, {})
            last = s.get("last_seen")
            timeout = c["supervision"] if c else self.cfg.supervision
            age = (datetime.now(timezone.utc) - datetime.fromisoformat(last)).total_seconds() if last else None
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

    async def supervision_loop(self):
        last_purge = 0.0
        last_backup = time.time() - 86400 + 300     # primo backup 5 minuti dopo l'avvio
        while True:
            await asyncio.sleep(30)
            for a in self.account_status():
                if a["state"] == "offline" and a["account"] not in self.offline:
                    self.offline.add(a["account"])
                    self._synthetic(a["account"], "SUP", "Centrale non in linea (supervisione scaduta)", "fault")
            # fine della modalità test
            for acc, c in self.customers.items():
                if c["test_until"] and c["test_until"] <= datetime.now(timezone.utc):
                    self.store.set_test_until(c["id"], None)
                    c["test_until"] = None
                    self._synthetic(acc, "TEND", "Fine modalità test", "info")
            try:
                self.check_escalation()
                self.check_schedules()
            except (sqlite3.Error, ValueError, KeyError) as e:
                log.error("controlli periodici: %s", e)
            self.push_accounts()
            if time.time() - last_purge > 86400:
                last_purge = time.time()
                n = self.store.purge(self.cfg.keep_days)
                if n:
                    log.info("eliminati %d eventi più vecchi di %d giorni", n, self.cfg.keep_days)
                m = self.smtp.delete_orphans()
                if m:
                    log.info("eliminate %d immagini di eventi cancellati", m)
            if time.time() - last_backup > 86400:
                last_backup = time.time()
                await self.backup()

    async def backup(self) -> str | None:
        try:
            keep = int(self.settings.get("backup_keep") or 14)
            path = await asyncio.get_running_loop().run_in_executor(
                None, self.store.backup, self.cfg.backup_dir, keep)
            log.info("backup creato: %s", path)
            return path
        except (OSError, sqlite3.Error) as e:
            log.error("backup non riuscito: %s", e)
            return None

    def broadcast(self, msg: dict):
        data = json.dumps(msg)
        for ws in list(self.clients):
            if ws.closed:
                self.clients.pop(ws, None)
            else:
                self.spawn(ws.send_str(data))
        # il sinottico riceve solo "è cambiato qualcosa": i dati li rilegge da /api/synoptic, già filtrati
        if msg.get("type") in ("event", "update", "accounts"):
            ping = json.dumps({"type": msg["type"]})
            for ws in list(self.watchers):
                if ws.closed:
                    self.watchers.discard(ws)
                else:
                    self.spawn(ws.send_str(ping))


# --------------------------------------------------------------------------- rete SIA
class TcpHandler:
    def __init__(self, rx: Receiver):
        self.rx = rx

    async def __call__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        peer = writer.get_extra_info("peername")
        remote = f"{peer[0]}:{peer[1]}" if peer else "?"
        ip = peer[0] if peer else "?"
        g = self.rx.guard
        if g.banned(ip) or g.connections.get(ip, 0) >= self.rx.cfg.max_conn_per_ip \
                or sum(g.connections.values()) >= 1000:
            writer.close()
            return
        g.connections[ip] = g.connections.get(ip, 0) + 1
        buf = b""
        try:
            while True:
                chunk = await asyncio.wait_for(reader.read(4096), timeout=120)
                if not chunk:
                    break
                buf += chunk
                if len(buf) > 65536:
                    log.warning("buffer troppo grande da %s, chiudo", remote)
                    break
                while b"\r" in buf:
                    line, buf = buf.split(b"\r", 1)
                    text = line.decode("latin-1").lstrip("\n\x00 ")
                    if text:
                        writer.write(self.rx.handle_frame(text, remote))
                        await writer.drain()
                        if g.banned(ip):
                            return
        except (asyncio.TimeoutError, ConnectionError):
            pass
        finally:
            n = g.connections.get(ip, 1) - 1
            if n > 0:
                g.connections[ip] = n
            else:
                g.connections.pop(ip, None)
            writer.close()


class UdpHandler(asyncio.DatagramProtocol):
    def __init__(self, rx: Receiver):
        self.rx = rx

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data: bytes, addr):
        remote = f"{addr[0]}:{addr[1]}"
        if self.rx.guard.banned(addr[0]) or len(data) > 4096:
            return
        for line in data.split(b"\r"):
            text = line.decode("latin-1").lstrip("\n\x00 ")
            if text:
                self.transport.sendto(self.rx.handle_frame(text, remote), addr)


# --------------------------------------------------------------------------- web
MONITOR_USER = {"id": 0, "username": "monitor", "full_name": "Monitor", "role": "monitor"}
PUBLIC = ("/login", "/healthz", "/api/login", "/api/brand", "/sw.js")
MONITOR_API = ("/api/me", "/api/synoptic")
MASK = "••••"


def bad(msg: str, status: int = 400):
    return web.json_response({"error": msg}, status=status)


def public_user(u: dict) -> dict:
    return {k: u.get(k) for k in ("id", "username", "full_name", "role", "enabled", "created_at", "last_login")}


def day_start(s: str | None, add_days: int = 0) -> str | None:
    """'2026-12-20' (ora locale del browser non nota: si usa UTC) -> ISO."""
    if not s:
        return None
    try:
        d = datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=timezone.utc) + timedelta(days=add_days)
    except ValueError:
        return None
    return d.isoformat(timespec="seconds")


def make_app(rx: Receiver, cfg: Config) -> web.Application:
    store = rx.store
    throttle = auth.Throttle()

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

    def is_trusted(ip: str) -> bool:
        try:
            a = ipaddress.ip_address(ip)
        except ValueError:
            return False
        return any(a in n for n in cfg.trusted)

    # il cookie del monitor non contiene la chiave: ne contiene una firma, che cambia se cambia la chiave
    monitor_mark = (hmac.new(cfg.monitor_key.encode(), b"siaip-monitor", hashlib.sha256).hexdigest()
                    if cfg.monitor_key else "")

    def same_secret(given: str, expected: str) -> bool:
        return bool(expected) and hmac.compare_digest(given.encode(), expected.encode())

    def who(request) -> str:
        return request[USER_KEY]["username"]

    def audit(request, action: str, detail: str = ""):
        store.audit(who(request) if request.get(USER_KEY) else "-", client_ip(request), action, detail)

    @web.middleware
    async def security(request: web.Request, handler):
        path = request.path
        user = None
        tok = request.cookies.get(COOKIE)
        if tok:
            user = store.session_user(auth.token_hash(tok))
        if user is None and is_trusted(client_ip(request)):
            user = MONITOR_USER
        if user is None and monitor_mark:
            if same_secret(request.query.get("k", ""), cfg.monitor_key):
                # chiave giusta nell'indirizzo: cookie del monitor e redirect, così la chiave non resta nell'URL
                resp = web.Response(status=302, headers={"Location": path, "Cache-Control": "no-store"})
                resp.set_cookie(MONITOR_COOKIE, monitor_mark, max_age=400 * 86400, httponly=True,
                                samesite="Lax", secure=cfg.secure_cookie or is_https(request), path="/")
                return resp
            if same_secret(request.cookies.get(MONITOR_COOKIE, ""), monitor_mark):
                user = MONITOR_USER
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

        resp = await handler(request)
        if resp.prepared:          # websocket / file già inviati
            return resp
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; connect-src 'self' ws: wss:; frame-ancestors 'none'")
        if path.startswith("/api/"):
            resp.headers.setdefault("Cache-Control", "no-store")
        if is_https(request):
            resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        return resp

    def need(*roles):
        def deco(fn):
            async def wrapper(request):
                if request[USER_KEY]["role"] not in roles:
                    return bad("Operazione non permessa al tuo ruolo", 403)
                return await fn(request)
            return wrapper
        return deco

    async def body(request) -> dict:
        try:
            d = await request.json()
            return d if isinstance(d, dict) else {}
        except (json.JSONDecodeError, UnicodeDecodeError):
            return {}

    def event_id(request) -> int:
        return int(request.match_info["id"])

    # ---- pagine
    async def index(_):
        return web.FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})

    async def synoptic_page(_):
        return web.FileResponse(STATIC / "sinottico.html", headers={"Cache-Control": "no-cache"})

    async def synoptic(_):
        """Stato di tutti gli impianti per il sinottico: solo quello che serve a vederli, niente dati riservati."""
        pending: dict[str, list[dict]] = {}
        for e in store.list_events(limit=500, unacked_only=True):
            pending.setdefault(e["account"], []).append(e)
        items = []
        for a in rx.account_status():
            acc = a["account"]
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
                "city": "", "state": a["state"], "last_seen": a["last_seen"],
                "arm_state": a["arm_state"], "arm_changed_at": a["arm_changed_at"], "partitions": parts,
                "in_test": a["in_test"], "test_until": a["test_until"], "unacked": len(alarms),
                "alarms": [{k: e[k] for k in ("id", "category", "description", "zone", "zone_name", "area",
                                               "area_name", "received_at", "taken_by", "priority")}
                           for e in alarms[:3]],
            })
            if c:
                items[-1]["city"] = c.get("city") or ""
        recent = [{k: e[k] for k in ("id", "site", "category", "description", "zone", "zone_name", "area",
                                     "area_name", "received_at", "in_test")}
                  for e in store.list_events(limit=12)]
        return web.json_response({"generated": now_iso(), "items": items, "recent": recent})

    async def login_page(request):
        if request[USER_KEY] and request[USER_KEY]["role"] != "monitor":
            raise web.HTTPFound("/")
        return web.FileResponse(STATIC / "login.html")

    async def healthz(_):
        return web.Response(text="ok")

    # ---- login
    async def login(request):
        ip = client_ip(request)
        left = throttle.is_blocked(ip)
        if left:
            return bad(f"Troppi tentativi. Riprova tra {left // 60 + 1} minuti.", 429)
        d = await body(request)
        name = str(d.get("username", "")).strip()[:64]
        u = store.get_user(username=name)
        ok = auth.verify_password(str(d.get("password", "")), u["pw_hash"] if u else auth.DUMMY_HASH)
        if not (u and ok and u["enabled"]):
            throttle.fail(ip)
            log.warning("accesso fallito per %r da %s", name, ip)
            store.audit(name or "-", ip, "login_fallito")
            await asyncio.sleep(1)
            return bad("Nome utente o password errati", 401)
        throttle.ok(ip)
        tok, th = auth.new_token()
        store.add_session(th, u["id"], cfg.session_days, ip)
        store.update_user(u["id"], last_login=now_iso())
        store.audit(u["username"], ip, "login")
        resp = web.json_response(public_user(u))
        set_session_cookie(request, resp, tok)

        return resp

    async def logout(request):
        tok = request.cookies.get(COOKIE)
        if tok:
            store.delete_session(auth.token_hash(tok))
        audit(request, "logout")
        resp = web.json_response({"ok": True})
        resp.del_cookie(COOKIE, path="/")
        return resp

    async def me(request):
        return web.json_response(public_user(request[USER_KEY]))

    async def change_my_password(request):
        u = request[USER_KEY]
        if u["role"] == "monitor":
            return bad("Il monitor non ha una password", 403)
        d = await body(request)
        if not auth.verify_password(str(d.get("old", "")), u["pw_hash"]):
            return bad("Password attuale errata")
        new = str(d.get("new", ""))
        err = auth.check_password_strength(new)
        if err:
            return bad(err)
        store.update_user(u["id"], pw_hash=auth.hash_password(new))   # chiude le altre sessioni
        tok, th = auth.new_token()
        store.add_session(th, u["id"], cfg.session_days, client_ip(request))
        audit(request, "cambio_password")
        resp = web.json_response({"ok": True})
        set_session_cookie(request, resp, tok)

        return resp

    def patrols() -> list[str]:
        return [p.strip() for p in str(rx.settings.get("patrols") or "").splitlines() if p.strip()]

    async def meta(_):
        return web.json_response({"outcomes": OUTCOMES, "zone_types": ZONE_TYPES,
                                  "categories": codes.CATEGORY_LABEL, "roles": auth.ROLES,
                                  "patrols": patrols(), "days": schedule.DAYS,
                                  "escalation_minutes": rx.settings.get("escalation_minutes", 0),
                                  "center_name": rx.settings.get("center_name", "")})

    async def brand_info(_):
        """Pubblico: solo il nome della centrale, per la pagina di accesso."""
        return web.json_response({"name": "Alarmio", "center_name": rx.settings.get("center_name", "")})

    async def service_worker(_):
        return web.FileResponse(STATIC / "sw.js", headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})

    # ---- eventi
    async def events(request: web.Request):
        q = request.query
        try:
            rows = store.list_events(
                limit=min(int(q.get("limit", 200)), 1000),
                before_id=int(q["before"]) if q.get("before") else None,
                unacked_only=q.get("unacked") == "1",
                account=q.get("account") or None,
            )
        except ValueError:
            return bad("Parametri non validi")
        return web.json_response(rows)

    def push_event_update(eids):
        rows = [store.get_event(i) for i in eids]
        rx.broadcast({"type": "update", "events": [r for r in rows if r]})
        rx.push_accounts()

    async def event_get(request):
        e = store.get_event(event_id(request))
        if not e:
            return bad("Evento non trovato", 404)
        cust = store.customer_by_account(e["account"])
        if cust:
            cust = customer_out(cust, request[USER_KEY])
        recent = store.list_events(limit=15, account=e["account"])
        return web.json_response({"event": e, "notes": store.notes(e["id"]), "customer": cust,
                                  "recent": recent, "dispatches": store.list_dispatches(event_id=e["id"]),
                                  "media": [dict(m, url=f"/api/media/{m['id']}") for m in store.list_media(e["id"])]})

    async def media_get(request):
        """Immagine allegata a un evento (solo per chi ha fatto l'accesso, mai in cache condivisa)."""
        m = store.get_media(int(request.match_info["id"]))
        root = rx.smtp.media_dir.resolve()
        path = (root / m["path"]).resolve() if m else None
        if not m or root not in path.parents or not path.is_file():
            return bad("Immagine non trovata", 404)
        return web.FileResponse(path, headers={
            "Content-Type": m["mime"], "Cache-Control": "private, max-age=86400",
            "Content-Disposition": f'inline; filename="{re.sub(r"[^A-Za-z0-9._-]", "_", m["name"]) or "immagine"}"'})

    # ---- accesso SMTP degli impianti (telecamere, NVR, centrali che inviano email)
    def smtp_out(c: dict) -> dict:
        info = rx.smtp.info()
        return {"username": c["account"], "login": store.smtp_login(c["id"]), "server": info}

    async def customer_smtp_get(request):
        c = store.get_customer(int(request.match_info["id"]))
        if not c:
            return bad("Cliente non trovato", 404)
        return web.json_response(smtp_out(c))

    @need("admin")
    async def customer_smtp_new(request):
        c = store.get_customer(int(request.match_info["id"]))
        if not c:
            return bad("Cliente non trovato", 404)
        pw = smtp.new_password()
        store.set_smtp_login(c["id"], auth.hash_password(pw), who(request))
        audit(request, "smtp_password", f"{c['account']} {c['name']}")
        return web.json_response({**smtp_out(c), "password": pw})     # mostrata una volta sola

    @need("admin")
    async def customer_smtp_delete(request):
        c = store.get_customer(int(request.match_info["id"]))
        if not c:
            return bad("Cliente non trovato", 404)
        store.set_smtp_login(c["id"], None)
        audit(request, "smtp_disattivato", f"{c['account']} {c['name']}")
        return web.json_response(smtp_out(c))

    async def smtp_info(_):
        return web.json_response(rx.smtp.info())

    async def event_take(request):
        e = store.take(event_id(request), who(request))
        if not e:
            return bad("Evento non trovato", 404)
        audit(request, "presa_in_carico", f"evento {e['id']} {e['site']} {e['description']}")
        push_event_update([e["id"]])
        return web.json_response(e)

    async def event_close(request):
        d = await body(request)
        outcome = d.get("outcome", "")
        if outcome not in OUTCOMES or outcome == "bulk":
            return bad("Scegli l'esito")
        note = str(d.get("note", "")).strip()[:2000]
        ids = store.close_event(event_id(request), who(request), outcome, note)
        audit(request, "chiusura", f"evento {event_id(request)} esito {outcome} {note}")
        push_event_update(ids)
        return web.json_response({"ok": True, "ids": ids})

    async def event_note(request):
        d = await body(request)
        text = str(d.get("text", "")).strip()[:2000]
        if not text:
            return bad("Scrivi la nota")
        if not store.get_event(event_id(request)):
            return bad("Evento non trovato", 404)
        n = store.add_note(event_id(request), who(request), text)
        audit(request, "nota", f"evento {event_id(request)}: {text}")
        rx.broadcast({"type": "note", "note": n})
        return web.json_response(n)

    async def ack(request: web.Request):         # chiusura rapida (compatibilità)
        ids = store.close_event(event_id(request), who(request), "verified_ok")
        audit(request, "chiusura", f"evento {event_id(request)} esito verified_ok")
        push_event_update(ids)
        return web.json_response({"ok": True, "ids": ids})

    async def ack_all(request):
        d = await body(request)
        note = str(d.get("note", "")).strip()[:2000]
        ids = store.close_event(None, who(request), "bulk", note)
        audit(request, "chiusura_in_blocco", f"{len(ids)} eventi {note}")
        push_event_update(ids)
        return web.json_response({"ok": True, "ids": ids})

    async def accounts(_):
        return web.json_response(rx.account_status())

    # ---- report
    def report_rows(q) -> list[dict]:
        return store.search_events(
            day_start(q.get("from")), day_start(q.get("to"), 1), q.get("account") or None,
            q.get("category") or None, q.get("outcome") or None, (q.get("q") or "").strip() or None)

    async def report(request):
        q = request.query
        rows = report_rows(q)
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
        disp = store.list_dispatches(since=day_start(q.get("from")), until=day_start(q.get("to"), 1))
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

    async def report_csv(request):
        rows = report_rows(request.query)
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";")
        w.writerow(["ID", "Ricevuto (UTC)", "Account", "Cliente", "Tipo", "Codice", "Evento", "Area", "Zona",
                    "Nome zona", "Utente", "Test", "Preso da", "Preso alle", "Chiuso da", "Chiuso alle", "Esito"])
        for r in rows:
            w.writerow([r["id"], r["received_at"], r["account"], r["site"],
                        codes.CATEGORY_LABEL.get(r["category"], r["category"]), r["code"], r["description"],
                        r["area"], r["zone"], r["zone_name"], r["user"], "sì" if r["in_test"] else "",
                        r["taken_by"], r["taken_at"], r["acked_by"], r["acked_at"],
                        OUTCOMES.get(r["outcome"], r["outcome"] or "")])
        audit(request, "export_csv", f"{len(rows)} righe")
        name = f"eventi-{datetime.now().strftime('%Y%m%d-%H%M')}.csv"
        return web.Response(body=("\ufeff" + buf.getvalue()).encode("utf-8"),
                            content_type="text/csv", charset="utf-8",
                            headers={"Content-Disposition": f'attachment; filename="{name}"'})

    # ---- clienti
    def validate_customer(d: dict) -> tuple[dict | None, str | None]:
        acc = str(d.get("account", "")).strip().upper()
        if not ACCOUNT_RE.match(acc):
            return None, "Account non valido: da 1 a 16 cifre (0-9 e A-F)"
        if not str(d.get("name", "")).strip():
            return None, "Il nome del cliente è obbligatorio"
        key = str(d.get("aes_key") or "").strip()
        if key:
            try:
                dc09.parse_key(key)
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
        return d, None

    def customer_out(c: dict, user: dict) -> dict:
        c = dict(c)
        if user["role"] != "admin":
            c["aes_key"] = MASK if c.get("aes_key") else ""
        c["camera_list"] = schedule.parse_cameras(c.get("cameras"))
        sched = schedule.parse(c.get("schedule"))
        c["today"] = schedule.describe_day(sched, schedule.parse_closed(c.get("closed_days")),
                                           rx.now_local().date(), rx.tz)
        return c

    async def customers_list(request):
        status = {a["account"]: a for a in rx.account_status()}
        out = []
        for c in store.list_customers():
            c = customer_out(c, request[USER_KEY])
            c["status"] = status.get(c["account"])
            out.append(c)
        unregistered = [a for a in status.values() if not a["registered"]]
        return web.json_response({"customers": out, "unregistered": unregistered, "zone_types": ZONE_TYPES})

    async def customer_get(request):
        c = store.get_customer(int(request.match_info["id"]))
        if not c:
            return bad("Cliente non trovato", 404)
        return web.json_response(customer_out(c, request[USER_KEY]))

    async def _save_customer(request, cid):
        d, err = validate_customer(await body(request))
        if err:
            return bad(err)
        if cid and d.get("aes_key") == MASK:
            d.pop("aes_key")
        try:
            cid = store.save_customer(d, cid)
        except sqlite3.IntegrityError:
            return bad(f"Esiste già un cliente con account {d['account']}", 409)
        audit(request, "cliente_salvato", f"{d['account']} {d['name']}")
        rx.reload_customers()
        rx.push_accounts()
        return web.json_response(store.get_customer(cid))

    @need("admin")
    async def customer_create(request):
        return await _save_customer(request, None)

    @need("admin")
    async def customer_update(request):
        cid = int(request.match_info["id"])
        if not store.get_customer(cid):
            return bad("Cliente non trovato", 404)
        return await _save_customer(request, cid)

    @need("admin")
    async def customer_delete(request):
        cid = int(request.match_info["id"])
        c = store.get_customer(cid)
        if not c:
            return bad("Cliente non trovato", 404)
        store.delete_customer(cid)
        audit(request, "cliente_eliminato", f"{c['account']} {c['name']}")
        rx.reload_customers()
        rx.push_accounts()
        return web.json_response({"ok": True})

    @need("admin", "operator")
    async def customer_test(request):
        cid = int(request.match_info["id"])
        c = store.get_customer(cid)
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
        rx.push_accounts()
        return web.json_response({"ok": True, "test_until": until})

    # ---- avvisi temporanei sull'impianto (es. "cliente in ferie fino al 6/1, chiavi dal vicino")
    @need("admin", "operator")
    async def notice_add(request):
        c = store.get_customer(int(request.match_info["id"]))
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

    @need("admin", "operator")
    async def notice_delete(request):
        n = store.get_notice(int(request.match_info["id"]))
        if not n:
            return bad("Avviso non trovato", 404)
        store.delete_notice(n["id"])
        audit(request, "avviso_tolto", f"{n['account']} {n['name']}: {n['text']}")
        rx.broadcast({"type": "notices", "account": n["account"]})
        return web.json_response({"ok": True})

    # ---- interventi delle pattuglie
    def push_dispatch(disp: dict):
        rx.broadcast({"type": "dispatch", "dispatch": disp})

    @need("admin", "operator")
    async def event_dispatch(request):
        e = store.get_event(event_id(request))
        if not e:
            return bad("Evento non trovato", 404)
        d = await body(request)
        patrol = str(d.get("patrol", "")).strip()[:80]
        if not patrol:
            return bad("Scegli o scrivi la pattuglia da inviare")
        disp = store.add_dispatch(e, patrol, who(request))
        audit(request, "pattuglia_inviata", f"evento {e['id']} {e['site']}: {patrol}")
        push_dispatch(disp)
        return web.json_response(disp)

    @need("admin", "operator")
    async def dispatch_arrive(request):
        d = store.dispatch_arrived(int(request.match_info["id"]), who(request))
        if not d:
            return bad("Intervento non trovato", 404)
        audit(request, "pattuglia_arrivata", f"{d['site']}: {d['patrol']}")
        push_dispatch(d)
        return web.json_response(d)

    @need("admin", "operator")
    async def dispatch_end(request):
        report_text = str((await body(request)).get("report", "")).strip()[:2000]
        d = store.dispatch_end(int(request.match_info["id"]), who(request), report_text)
        if not d:
            return bad("Intervento non trovato", 404)
        audit(request, "intervento_concluso", f"{d['site']}: {d['patrol']} {report_text}")
        push_dispatch(d)
        return web.json_response(d)

    # ---- diario di centrale (consegne tra turni)
    @need("admin", "operator")
    async def journal_list(request):
        try:
            limit = min(int(request.query.get("limit", 50)), 500)
        except ValueError:
            return bad("Parametri non validi")
        return web.json_response(store.list_journal(limit))

    @need("admin", "operator")
    async def journal_add(request):
        text = str((await body(request)).get("text", "")).strip()[:2000]
        if not text:
            return bad("Scrivi la nota")
        j = store.add_journal(who(request), text)
        audit(request, "diario", text)
        rx.broadcast({"type": "journal", "entry": j})
        return web.json_response(j)

    @need("admin", "operator")
    async def journal_delete(request):
        j = store.get_journal(int(request.match_info["id"]))
        if not j:
            return bad("Nota non trovata", 404)
        if j["user"] != who(request) and request[USER_KEY]["role"] != "admin":
            return bad("Puoi togliere solo le tue note", 403)
        store.delete_journal(j["id"])
        audit(request, "diario_tolto", j["text"])
        rx.broadcast({"type": "journal_deleted", "id": j["id"]})
        return web.json_response({"ok": True})

    # ---- cruscotto
    def local_day_start(d: date) -> datetime:
        return datetime.combine(d, dtime(0), rx.tz)

    @need("admin", "operator")
    async def dashboard(_):
        now = rx.now_local()
        since = local_day_start(now.date()).astimezone(timezone.utc).isoformat(timespec="seconds")
        today = {"events": 0, "alarms": 0, "closed": 0, "false": 0}
        for r in store.hourly_counts(since):
            today["events"] += r["n"] or 0
            today["alarms"] += r["a"] or 0
            today["closed"] += r["c"] or 0
            today["false"] += r["f"] or 0
        takes = []
        for r in store.handled_since(since):
            a, b = parse_iso(r["received_at"]), parse_iso(r["taken_at"] or r["acked_at"])
            if a and b and r["outcome"] != "bulk":
                takes.append((b - a).total_seconds())
        today["avg_take_seconds"] = round(sum(takes) / len(takes)) if takes else None
        return web.json_response({
            "now": now.isoformat(timespec="seconds"), "today": today,
            "dispatches": store.list_dispatches(open_only=True), "notices": store.list_notices(),
            "journal": store.list_journal(30), "operators": rx.presence_info(),
            "escalation_minutes": rx.settings.get("escalation_minutes", 0),
        })

    @need("admin", "operator")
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
        for r in store.hourly_counts(start_dt.astimezone(timezone.utc).isoformat(timespec="seconds")):
            h = datetime.fromisoformat(r["h"] + ":00:00+00:00").astimezone(rx.tz)
            if h >= end_dt:
                continue
            b = out.get(h.date().isoformat())
            if b:
                b["events"] += r["n"] or 0
                b["alarms"] += r["a"] or 0
        return web.json_response(list(out.values()))

    # ---- notifiche push all'app
    @need("admin", "operator")
    async def push_key(_):
        return web.json_response({"key": rx.vapid.public, "enabled": bool(rx.settings.get("push_enabled", True))})

    @need("admin", "operator")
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

    @need("admin", "operator")
    async def push_unsubscribe(request):
        ep = str((await body(request)).get("endpoint", ""))
        mine = {s["endpoint"] for s in store.list_push_subs(who(request))}
        if ep in mine or request[USER_KEY]["role"] == "admin":
            store.delete_push_sub(ep)
            audit(request, "push_disattivate")
        return web.json_response({"ok": True})

    @need("admin", "operator")
    async def push_test(request):
        sent, errors = await rx.push({"title": f"{notify.brand(rx.settings)} · prova", "body": f"Notifica di prova per {who(request)}",
                                      "tag": "prova", "url": "/"}, user=who(request))
        if not sent:
            return bad("; ".join(errors) or "Nessun dispositivo iscritto alle notifiche per il tuo utente")
        return web.json_response({"ok": True, "sent": sent})

    # ---- utenti web
    @need("admin")
    async def users_list(_):
        return web.json_response({"users": store.list_users(), "roles": auth.ROLES})

    @need("admin")
    async def user_create(request):
        d = await body(request)
        username = str(d.get("username", "")).strip()
        if not re.match(r"^[A-Za-z0-9._-]{3,32}$", username):
            return bad("Nome utente: da 3 a 32 caratteri tra lettere, numeri, . _ -")
        if username.lower() == "monitor":
            return bad("Nome utente riservato")
        role = d.get("role", "operator")
        if role not in auth.ROLES:
            return bad("Ruolo non valido")
        err = auth.check_password_strength(str(d.get("password", "")))
        if err:
            return bad(err)
        if store.get_user(username=username):
            return bad("Nome utente già esistente", 409)
        uid = store.create_user(username, auth.hash_password(d["password"]), role, str(d.get("full_name", "")))
        audit(request, "utente_creato", f"{username} ({role})")
        return web.json_response(public_user(store.get_user(uid)))

    @need("admin")
    async def user_update(request):
        uid = int(request.match_info["id"])
        u = store.get_user(uid)
        if not u:
            return bad("Utente non trovato", 404)
        d = await body(request)
        f = {}
        if "full_name" in d:
            f["full_name"] = str(d["full_name"]).strip()
        if "role" in d:
            if d["role"] not in auth.ROLES:
                return bad("Ruolo non valido")
            f["role"] = d["role"]
        if "enabled" in d:
            f["enabled"] = 1 if d["enabled"] else 0
        if d.get("password"):
            err = auth.check_password_strength(str(d["password"]))
            if err:
                return bad(err)
            f["pw_hash"] = auth.hash_password(str(d["password"]))
        losing_admin = u["role"] == "admin" and u["enabled"] and (
            f.get("role", "admin") != "admin" or f.get("enabled", 1) == 0)
        if losing_admin and store.count_admins() <= 1:
            return bad("Deve restare almeno un amministratore attivo")
        store.update_user(uid, **f)
        audit(request, "utente_modificato", f"{u['username']} " + ",".join(k for k in f if k != "pw_hash")
              + (" password" if "pw_hash" in f else ""))
        return web.json_response(public_user(store.get_user(uid)))

    @need("admin")
    async def user_delete(request):
        uid = int(request.match_info["id"])
        u = store.get_user(uid)
        if not u:
            return bad("Utente non trovato", 404)
        if uid == request[USER_KEY]["id"]:
            return bad("Non puoi eliminare il tuo utente")
        if u["role"] == "admin" and u["enabled"] and store.count_admins() <= 1:
            return bad("Deve restare almeno un amministratore attivo")
        store.delete_user(uid)
        audit(request, "utente_eliminato", u["username"])
        return web.json_response({"ok": True})

    # ---- amministrazione
    @need("admin")
    async def audit_list(request):
        return web.json_response(store.list_audit(limit=min(int(request.query.get("limit", 500)), 5000),
                                                  user=request.query.get("user") or None))

    def settings_out() -> dict:
        s = dict(rx.settings)
        for k in notify.SECRET_KEYS:
            s[k] = MASK if s.get(k) else ""
        return s

    @need("admin")
    async def settings_get(_):
        return web.json_response(settings_out())

    @need("admin")
    async def settings_put(request):
        d = await body(request)
        vals = {}
        for k, default in notify.DEFAULTS.items():
            if k not in d:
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
        if "timezone" in vals:
            try:
                ZoneInfo(vals["timezone"] or "Europe/Rome")
            except (ZoneInfoNotFoundError, ValueError):
                return bad("Fuso orario non valido (es. Europe/Rome)")
        if "center_name" in vals:
            vals["center_name"] = vals["center_name"][:80]
        if "patrols" in vals:
            vals["patrols"] = "\n".join(p.strip()[:80] for p in vals["patrols"].splitlines() if p.strip())[:4000]
        store.set_settings(vals)
        rx.reload_settings()
        audit(request, "impostazioni", ", ".join(sorted(vals)))
        return web.json_response(settings_out())

    @need("admin")
    async def settings_test(request):
        errs = await notify.dispatch(rx.settings, "Prova notifiche Alarmio",
                                     f"Messaggio di prova inviato da {who(request)}.", force=True)
        audit(request, "prova_notifiche", "; ".join(errs) or "ok")
        if errs:
            return bad("; ".join(errs))
        return web.json_response({"ok": True})

    @need("admin")
    async def backups_list(_):
        d = Path(cfg.backup_dir)
        files = sorted(d.glob("siaip-*.db"), reverse=True) if d.exists() else []
        return web.json_response([{"name": f.name, "size": f.stat().st_size,
                                   "at": datetime.fromtimestamp(f.stat().st_mtime, timezone.utc).isoformat()}
                                  for f in files])

    @need("admin")
    async def backup_create(request):
        path = await rx.backup()
        if not path:
            return bad("Backup non riuscito, vedi i log", 500)
        audit(request, "backup", Path(path).name)
        return web.json_response({"ok": True, "name": Path(path).name})

    @need("admin")
    async def backup_download(request):
        name = request.match_info["name"]
        if not re.match(r"^siaip-\d{8}-\d{6}\.db$", name):
            return bad("Nome non valido", 404)
        f = Path(cfg.backup_dir) / name
        if not f.exists():
            return bad("Backup non trovato", 404)
        audit(request, "backup_scaricato", name)
        return web.FileResponse(f, headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @need("admin")
    async def receiver_info(_):
        return web.json_response({
            "tcp": cfg.rx_tcp, "udp": cfg.rx_udp, "port": cfg.rx_port, "web_port": cfg.web_port,
            "started": rx.started, "accept_unknown": rx.settings["accept_unknown"],
            "ban_enabled": rx.settings["ban_enabled"], "ban_minutes": Guard.BAN_SECONDS // 60,
            "ban_limit": Guard.BAD_LIMIT, "max_time_skew": cfg.max_skew,
            "connections": sum(rx.guard.connections.values()),
            "sources": rx.guard.snapshot()[:300],
        })

    @need("admin")
    async def receiver_unban(request):
        d = await body(request)
        ip = str(d.get("ip", ""))[:64]
        rx.guard.unban(ip)
        audit(request, "sblocco_ip", ip)
        return web.json_response({"ok": True})

    # ---- websocket
    async def ws_handler(request: web.Request):
        ws = web.WebSocketResponse(heartbeat=25)
        await ws.prepare(request)
        u = request[USER_KEY]
        if u["role"] == "monitor":
            rx.watchers.add(ws)
        else:
            rx.clients[ws] = {"username": u["username"], "full_name": u.get("full_name") or ""}
            await ws.send_json({"type": "accounts", "accounts": rx.account_status()})
            rx.push_presence()
        try:
            async for msg in ws:
                if msg.type == WSMsgType.ERROR:
                    break
        finally:
            rx.watchers.discard(ws)
            if rx.clients.pop(ws, None) is not None:
                rx.push_presence()
        return ws

    app = web.Application(middlewares=[security], client_max_size=1024 * 1024)
    app.add_routes([
        web.get("/", index),
        web.get("/sinottico", synoptic_page),
        web.get("/api/synoptic", synoptic),
        web.get("/login", login_page),
        web.get("/healthz", healthz),
        web.post("/api/login", login),
        web.post("/api/logout", logout),
        web.get("/api/me", me),
        web.post("/api/me/password", change_my_password),
        web.get("/api/meta", meta),
        web.get("/api/brand", brand_info),
        web.get("/api/events", events),
        web.get("/api/events/{id:\\d+}", event_get),
        web.post("/api/events/{id:\\d+}/take", event_take),
        web.post("/api/events/{id:\\d+}/close", event_close),
        web.post("/api/events/{id:\\d+}/notes", event_note),
        web.post("/api/events/{id:\\d+}/ack", ack),
        web.post("/api/ack_all", ack_all),
        web.get("/api/accounts", accounts),
        web.get("/api/report", report),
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
        web.get("/api/audit", audit_list),
        web.get("/api/settings", settings_get),
        web.put("/api/settings", settings_put),
        web.post("/api/settings/test", settings_test),
        web.get("/api/backups", backups_list),
        web.post("/api/backups", backup_create),
        web.get("/api/backups/{name}", backup_download),
        web.get("/api/receiver", receiver_info),
        web.post("/api/receiver/unban", receiver_unban),
        web.get("/ws", ws_handler),
        web.static("/static", STATIC),
    ])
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


async def main_async(cfg: Config):
    store = Store(cfg.db)
    import_config_accounts(cfg, store)
    rx = Receiver(cfg, store)
    loop = asyncio.get_running_loop()
    stop = asyncio.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:   # Windows
            pass

    servers = []
    if cfg.rx_tcp:
        servers.append(await asyncio.start_server(TcpHandler(rx), cfg.rx_host, cfg.rx_port))
        log.info("ricevitore SIA DC-09 TCP in ascolto su %s:%d", cfg.rx_host, cfg.rx_port)
    if cfg.rx_udp:
        await loop.create_datagram_endpoint(lambda: UdpHandler(rx), local_addr=(cfg.rx_host, cfg.rx_port))
        log.info("ricevitore SIA DC-09 UDP in ascolto su %s:%d", cfg.rx_host, cfg.rx_port)

    if cfg.smtp_enabled:
        await rx.smtp.start()

    runner = web.AppRunner(make_app(rx, cfg), access_log=None)
    await runner.setup()
    await web.TCPSite(runner, cfg.web_host, cfg.web_port).start()
    log.info("interfaccia web su http://%s:%d", cfg.web_host, cfg.web_port)
    log.info("clienti registrati: %d", len(rx.customers))
    if store.count_users() == 0:
        log.warning("NESSUN UTENTE: crealo con  python -m siaip.admin add admin --role admin")

    sup = asyncio.create_task(rx.supervision_loop())
    await stop.wait()
    log.info("arresto in corso")
    sup.cancel()
    for s in servers:
        s.close()
    await rx.smtp.stop()
    await runner.cleanup()
    store.close()


def main():
    ap = argparse.ArgumentParser(description="Alarmio (SIA DC-09)")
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
