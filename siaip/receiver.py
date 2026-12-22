"""
Ricevitore SIA DC-09 (SIA IP) di Vegl-IO, separato dalla centrale.

Riceve i messaggi delle centrali d'allarme, li decifra, li salva in una coda locale su disco e solo allora
risponde ACK; poi li consegna alla centrale Vegl-IO (o al nodo di riserva, se la principale non risponde).
Se la centrale è ferma il ricevitore continua a ricevere: i messaggi restano in coda e arrivano dopo,
con l'orario vero di ricezione. Porte, chiavi AES e impostazioni arrivano dalla centrale (Gestione →
Ricevitori) e restano salvate anche senza collegamento.

Avvio:
    VEGLIO_URL=https://centrale.example.com VEGLIO_TOKEN=... python -m siaip.receiver

Variabili (oppure un file TOML con -c, sezione [receiver]):
    VEGLIO_URL         indirizzi della centrale separati da virgola: prima la principale, poi la riserva
    VEGLIO_TOKEN       chiave del ricevitore (creata in Gestione → Ricevitori), oppure
    VEGLIO_TOKEN_FILE  file che la contiene (il ricevitore installato insieme alla centrale usa questo)
    RX_SPOOL           file della coda (predefinito ./rx-spool.db)
    RX_PORT            porta usata finché non arriva la configurazione dalla centrale (predefinita 10001)
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import os
import secrets
import signal
import sqlite3
import ssl
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import aiohttp

from . import __version__, dc09

log = logging.getLogger("siaip.rx")
HANDLED_IDS = ("SIA-DCS", "ADM-CID", "NULL")
MAX_FRAME = 4096              # un frame SIA DC-09 vero sta in poche centinaia di byte
BATCH_BYTES = 1_000_000       # ogni consegna alla centrale resta ben sotto il suo limite di 4 MB


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ip_of(remote: str) -> str:
    """'1.2.3.4:5678' -> '1.2.3.4' ; '[::1]:5' o '::1:5' -> '::1'"""
    return remote.rsplit(":", 1)[0].strip("[]") if remote else ""


# --------------------------------------------------------------------------- protezione
class Guard:
    """Statistiche per indirizzo IP e blocco temporaneo di chi manda solo dati non validi
    (scanner di internet, apparati configurati male)."""
    BAD_LIMIT = 20          # frame non validi...
    WINDOW = 60             # ...in questi secondi
    BAN_SECONDS = 900

    def __init__(self):
        self.sources: dict[str, dict] = {}
        self.connections: dict[str, int] = {}
        self.frames_ok = 0
        self.frames_bad = 0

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
        self.frames_ok += 1
        s = self._src(ip)
        s["ok"] += 1
        s["last"] = now_iso()
        s["recent_bad"] = []
        if account and account not in s["accounts"]:
            s["accounts"] = (s["accounts"] + [account])[-10:]

    def bad(self, ip: str, why: str, ban_enabled: bool) -> bool:
        """Registra un frame non valido; True se l'IP viene bloccato adesso."""
        self.frames_bad += 1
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

    def snapshot(self, limit: int = 300) -> list[dict]:
        now = time.time()
        out = []
        for s in self.sources.values():
            d = {k: v for k, v in s.items() if k != "recent_bad"}
            d["banned"] = s["banned_until"] > now
            d["banned_until"] = (datetime.fromtimestamp(s["banned_until"], timezone.utc).isoformat(timespec="seconds")
                                 if d["banned"] else None)
            d["connections"] = self.connections.get(s["ip"], 0)
            out.append(d)
        return sorted(out, key=lambda d: d["last"], reverse=True)[:limit]


# --------------------------------------------------------------------------- elaborazione di un frame
DEFAULT_CONFIG = {"host": "0.0.0.0", "tcp_ports": [10001], "udp_ports": [10001], "accept_unknown": True,
                  "ban_enabled": True, "max_skew": 0, "max_conn_per_ip": 10, "keys": {}}


class FrameHandler:
    """Decifra e controlla un frame, lo consegna a `sink` (che deve salvarlo in modo sicuro) e prepara la
    risposta ACK/NAK. Usato dal ricevitore separato e dalla centrale con il ricevitore integrato."""

    def __init__(self, sink, seen):
        self.sink = sink                # sink(item: dict) -> None, chiamato prima dell'ACK
        self.seen = seen                # seen(account, remote, at): supervisione senza evento
        self.guard = Guard()
        self.keys: dict[str, bytes | None] = {}
        self.cfg = dict(DEFAULT_CONFIG)
        self.recent: dict[tuple[str, str, str], float] = {}   # (account, seq, contenuto) -> istante, ritrasmissioni
        self._last_prune = 0.0

    def configure(self, cfg: dict):
        self.cfg = {**DEFAULT_CONFIG, **(cfg or {})}
        keys = {}
        for acc, k in (self.cfg.get("keys") or {}).items():
            try:
                keys[str(acc).upper()] = dc09.parse_key(k) if k else None
            except ValueError:
                log.error("chiave AES non valida per l'account %s: ignorata", acc)
                keys[str(acc).upper()] = None
        self.keys = keys

    def _reject(self, remote: str, why: str, text: str, can_ban: bool = True) -> bytes:
        ip = ip_of(remote)
        s = self.guard.sources.get(ip)
        quiet = s is not None and s["bad"] > 5 and s["ok"] == 0      # non riempire il log con lo stesso apparato
        (log.debug if quiet else log.warning)("NAK a %s: %s | %r", remote, why, text[:120])
        if self.guard.bad(ip, why, can_ban and bool(self.cfg.get("ban_enabled", True))):
            log.warning("IP %s bloccato per %d minuti: troppi dati non validi (%s)", ip, Guard.BAN_SECONDS // 60, why)
        return dc09.build_nak()

    def handle(self, text: str, remote: str, can_ban: bool = True) -> bytes:
        """can_ban=False per UDP: il mittente di un datagramma si falsifica facilmente, quindi un UDP non valido
        non deve poter bloccare l'indirizzo di una centrale vera."""
        if len(text) > MAX_FRAME:
            return self._reject(remote, f"frame troppo lungo ({len(text)} byte)", text, can_ban)
        try:
            frame = dc09.parse_frame(text, self.keys)
        except dc09.DC09Error as e:
            return self._reject(remote, str(e), text, can_ban)
        registered = frame.account in self.keys
        if not registered and not self.cfg.get("accept_unknown", True):
            return self._reject(remote, f"account {frame.account} non registrato", text, can_ban)
        key = self.keys.get(frame.account)
        if key and not frame.encrypted:
            # con la chiave AES configurata un messaggio in chiaro (anche la supervisione) può essere falso
            return self._reject(remote, f"messaggio in chiaro per l'account {frame.account}, che usa la cifratura",
                                text, can_ban)
        skew_max = int(self.cfg.get("max_skew") or 0)
        if skew_max and frame.panel_time:
            skew = (frame.panel_time - datetime.now(timezone.utc)).total_seconds()
            if abs(skew) > skew_max:
                return self._reject(remote, f"orario centrale {frame.account} fuori tolleranza ({skew:+.0f}s)", text,
                                    can_ban)
        self.guard.ok(ip_of(remote), frame.account)
        if frame.msg_id not in HANDLED_IDS:
            log.info("ID messaggio non gestito %s da %s", frame.msg_id, frame.account)
            return dc09.build_duh(frame)

        at = now_iso()
        if frame.is_heartbeat:
            log.debug("supervisione da %s (%s)", frame.account, remote)
            self.seen(frame.account, remote, at)
            return dc09.build_ack(frame, key)
        now = time.monotonic()
        if now - self._last_prune > 30:
            self.recent = {k: t for k, t in self.recent.items() if now - t < 120}
            self._last_prune = now
        # ritrasmissione = stesso account, stesso numero e stesso contenuto: un allarme diverso che riusa il
        # numero (centrale riavviata) passa
        content = hashlib.sha1(f"{frame.msg_id}|{frame.data}|{'|'.join(frame.extended or [])}".encode()).hexdigest()
        dup = (frame.account, frame.seq, content)
        if dup in self.recent and now - self.recent[dup] < 120:
            log.info("ritrasmissione %s seq %s ignorata (ACK reinviato)", frame.account, frame.seq)
            self.seen(frame.account, remote, at)
            return dc09.build_ack(frame, key)
        item = {"received_at": at, "account": frame.account, "msg_id": frame.msg_id, "seq": frame.seq,
                "data": frame.data, "extended": list(frame.extended or []),
                "panel_time": frame.panel_time.isoformat() if frame.panel_time else None,
                "remote": remote, "raw": frame.raw, "encrypted": bool(frame.encrypted)}
        try:
            self.sink(item)
        except Exception as e:         # noqa: BLE001 - senza salvataggio sicuro niente ACK: la centrale ritrasmette
            log.error("messaggio di %s non salvato (%s): rispondo NAK", frame.account, e)
            return dc09.build_nak()
        self.recent[dup] = now
        return dc09.build_ack(frame, key)


# --------------------------------------------------------------------------- porte in ascolto (cambiano al volo)
class Listeners:
    def __init__(self, handler: FrameHandler):
        self.handler = handler
        self.tcp: dict[int, asyncio.AbstractServer] = {}
        self.udp: dict[int, asyncio.DatagramTransport] = {}
        self.host = ""
        self.errors: dict[str, str] = {}

    @property
    def listening(self) -> dict:
        return {"host": self.host, "tcp": sorted(self.tcp), "udp": sorted(self.udp)}

    async def apply(self, host: str, tcp_ports, udp_ports):
        host = host or "0.0.0.0"
        tcp_ports = {int(p) for p in tcp_ports or [] if 0 < int(p) < 65536}
        udp_ports = {int(p) for p in udp_ports or [] if 0 < int(p) < 65536}
        if host != self.host:                    # indirizzo cambiato: si riapre tutto
            await self.close()
            self.host = host
        for p in set(self.tcp) - tcp_ports:
            self.tcp.pop(p).close()
            log.info("TCP %d chiusa", p)
        for p in set(self.udp) - udp_ports:
            self.udp.pop(p).close()
            log.info("UDP %d chiusa", p)
        loop = asyncio.get_running_loop()
        for p in sorted(tcp_ports - set(self.tcp)):
            try:
                self.tcp[p] = await asyncio.start_server(TcpHandler(self.handler, self), host, p)
                self.errors.pop(f"tcp/{p}", None)
                log.info("ricevitore SIA DC-09 TCP in ascolto su %s:%d", host, p)
            except OSError as e:
                self.errors[f"tcp/{p}"] = str(e)
                log.error("TCP %d non disponibile: %s", p, e)
        for p in sorted(udp_ports - set(self.udp)):
            try:
                tr, _ = await loop.create_datagram_endpoint(lambda: UdpHandler(self.handler), local_addr=(host, p))
                self.udp[p] = tr
                self.errors.pop(f"udp/{p}", None)
                log.info("ricevitore SIA DC-09 UDP in ascolto su %s:%d", host, p)
            except OSError as e:
                self.errors[f"udp/{p}"] = str(e)
                log.error("UDP %d non disponibile: %s", p, e)
        for k in list(self.errors):                # errori di porte non più richieste
            proto, p = k.split("/")
            if int(p) not in (tcp_ports if proto == "tcp" else udp_ports):
                self.errors.pop(k)

    async def close(self):
        for s in self.tcp.values():
            s.close()
        for t in self.udp.values():
            t.close()
        self.tcp.clear()
        self.udp.clear()


class TcpHandler:
    def __init__(self, handler: FrameHandler, listeners: Listeners):
        self.h, self.listeners = handler, listeners

    async def __call__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        peer = writer.get_extra_info("peername")
        remote = f"{peer[0]}:{peer[1]}" if peer else "?"
        ip = peer[0] if peer else "?"
        g = self.h.guard
        if g.banned(ip) or g.connections.get(ip, 0) >= int(self.h.cfg.get("max_conn_per_ip") or 10) \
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
                        writer.write(self.h.handle(text, remote))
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
    def __init__(self, handler: FrameHandler):
        self.h = handler
        self.transport = None

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data: bytes, addr):
        remote = f"{addr[0]}:{addr[1]}"
        if self.h.guard.banned(addr[0]) or len(data) > 4096:
            return
        for line in data.split(b"\r"):
            text = line.decode("latin-1").lstrip("\n\x00 ")
            if text:
                self.transport.sendto(self.h.handle(text, remote, can_ban=False), addr)


# --------------------------------------------------------------------------- coda su disco
class Spool:
    """Messaggi ricevuti e non ancora consegnati alla centrale, più la configurazione ricevuta.
    Sopravvive ai riavvii e alle interruzioni di corrente (SQLite in modalità WAL)."""

    def __init__(self, path: str):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False, timeout=10)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")         # l'ACK parte solo dopo la scrittura su disco
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS outbox (id INTEGER PRIMARY KEY AUTOINCREMENT, uid TEXT UNIQUE,
                item TEXT NOT NULL, created_at TEXT, attempts INTEGER NOT NULL DEFAULT 0, last_error TEXT);
            CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
        """)
        self.db.commit()
        self.lock = threading.Lock()
        self.node = self.get("node") or secrets.token_hex(6)
        self.set("node", self.node)
        self.delivered = int(self.get("delivered") or 0)

    def get(self, key: str):
        r = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return r[0] if r else None

    def set(self, key: str, value: str):
        with self.lock, self.db:
            self.db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (key, value))

    def put(self, item: dict) -> str:
        uid = f"{self.node}-{secrets.token_hex(6)}"
        item["uid"] = uid
        with self.lock, self.db:
            self.db.execute("INSERT INTO outbox(uid,item,created_at) VALUES(?,?,?)", (uid, json.dumps(item), now_iso()))
        return uid

    def batch(self, n: int = 100, max_bytes: int = BATCH_BYTES) -> list[dict]:
        """I più vecchi per primi, al massimo n e max_bytes (almeno uno, così la coda avanza sempre)."""
        out, size = [], 0
        for (raw,) in self.db.execute("SELECT item FROM outbox ORDER BY id LIMIT ?", (n,)):
            if out and size + len(raw) > max_bytes:
                break
            out.append(json.loads(raw))
            size += len(raw)
        return out

    def done(self, uids: list[str]):
        with self.lock, self.db:
            self.db.executemany("DELETE FROM outbox WHERE uid=?", [(u,) for u in uids])
        self.delivered += len(uids)
        self.set("delivered", str(self.delivered))

    def failed(self, uids: list[str], err: str):
        with self.lock, self.db:
            self.db.executemany("UPDATE outbox SET attempts=attempts+1, last_error=? WHERE uid=?",
                                [(err[:300], u) for u in uids])

    def count(self) -> tuple[int, str | None]:
        r = self.db.execute("SELECT COUNT(*), MIN(created_at) FROM outbox").fetchone()
        return r[0], r[1]

    def close(self):
        with self.lock:
            self.db.close()


# --------------------------------------------------------------------------- servizio
class ReceiverService:
    SYNC_EVERY = 10

    def __init__(self, urls: list[str], token: str = "", token_file: str = "", spool: str = "rx-spool.db",
                 port: int = 10001, verify_tls: bool = True):
        self.urls = [u.rstrip("/") for u in urls if u.strip()]
        self.token_value, self.token_file = token, token_file
        self.spool = Spool(spool)
        self.pending_seen: dict[str, tuple[str, str]] = {}
        self.handler = FrameHandler(self.spool.put, self._seen)
        self.listeners = Listeners(self.handler)
        self.wake = asyncio.Event()
        self.down_until: dict[str, float] = {}
        self.active_url = ""
        self.name = ""
        self.role = ""
        self.config_hash = ""
        self.last_sync_ok: str | None = None
        self.last_error = ""
        self.started = now_iso()
        self.verify_tls = verify_tls
        cached = self.spool.get("config")
        cfg = json.loads(cached) if cached else dict(DEFAULT_CONFIG, tcp_ports=[port], udp_ports=[port])
        self.config_hash = self.spool.get("config_hash") or ""
        self.handler.configure(cfg)

    def _seen(self, account: str, remote: str, at: str):
        self.pending_seen[account] = (at, remote)
        self.wake.set()

    def token(self) -> str:
        if self.token_value:
            return self.token_value
        if self.token_file:
            try:
                return Path(self.token_file).read_text().strip()
            except OSError:
                return ""
        return ""

    def _urls(self) -> list[str]:
        """Prima i nodi che rispondono, nell'ordine scritto (principale, poi riserva)."""
        now = time.monotonic()
        up = [u for u in self.urls if self.down_until.get(u, 0) <= now]
        return up + [u for u in self.urls if u not in up]

    async def _post(self, session, path: str, payload: dict) -> dict:
        tok = self.token()
        if not tok:
            raise RuntimeError("manca la chiave del ricevitore (VEGLIO_TOKEN o VEGLIO_TOKEN_FILE)")
        last = "nessun indirizzo della centrale configurato"
        for url in self._urls():
            try:
                async with session.post(url + path, json=payload, headers={"Authorization": f"Bearer {tok}"},
                                        ssl=None if self.verify_tls else False) as r:
                    text = await r.text()
                    status = r.status
            except (aiohttp.ClientError, OSError, asyncio.TimeoutError, ssl.SSLError) as e:
                self.down_until[url] = time.monotonic() + 20
                last = f"{url}: {e.__class__.__name__} {e}"
                log.warning("centrale %s non raggiungibile: %s", url, e)
                continue
            if status == 401:
                last = f"{url}: chiave del ricevitore non valida o ricevitore disattivato"
            elif status >= 400:
                # 503 = nodo di riserva in attesa: si prova il prossimo indirizzo
                self.down_until[url] = time.monotonic() + 20
                last = f"{url}: risposta {status} {text[:200]}"
            else:
                try:
                    data = json.loads(text)
                except ValueError:
                    last = f"{url}: risposta non valida"
                    continue
                self.down_until.pop(url, None)
                if url != self.active_url:
                    log.info("consegna dei messaggi a %s", url)
                    self.active_url = url
                return data
            log.warning("%s", last)
        raise RuntimeError(last)

    def status(self) -> dict:
        n, oldest = self.spool.count()
        return {"version": __version__, "node": self.spool.node, "started": self.started,
                "listening": self.listeners.listening, "errors": self.listeners.errors, "queue": n,
                "oldest": oldest, "delivered": self.spool.delivered, "frames_ok": self.handler.guard.frames_ok,
                "frames_bad": self.handler.guard.frames_bad,
                "connections": sum(self.handler.guard.connections.values()), "active_url": self.active_url,
                "urls": self.urls, "sources": self.handler.guard.snapshot(200)}

    async def sync_once(self, session) -> bool:
        seen, self.pending_seen = self.pending_seen, {}
        try:
            data = await self._post(session, "/api/rx/sync", {"have": self.config_hash, "status": self.status(),
                                                             "seen": seen})
        except RuntimeError as e:
            for a, v in seen.items():          # non perdere la supervisione
                self.pending_seen.setdefault(a, v)
            self.last_error = str(e)
            return False
        self.last_error = ""
        self.last_sync_ok = now_iso()
        rx = data.get("receiver") or {}
        if rx.get("name") and rx.get("name") != self.name:
            log.info("collegato alla centrale come ricevitore «%s» (%s)", rx["name"], rx.get("role", ""))
        self.name, self.role = rx.get("name", ""), rx.get("role", "")
        if data.get("config") is not None:
            cfg = data["config"]
            self.handler.configure(cfg)
            self.config_hash = data.get("hash", "")
            self.spool.set("config", json.dumps(cfg))
            self.spool.set("config_hash", self.config_hash)
            log.info("configurazione aggiornata: %d account, TCP %s, UDP %s", len(cfg.get("keys") or {}),
                     cfg.get("tcp_ports"), cfg.get("udp_ports"))
            await self.listeners.apply(cfg.get("host", "0.0.0.0"), cfg.get("tcp_ports"), cfg.get("udp_ports"))
        for ip in data.get("unban") or []:
            self.handler.guard.unban(ip)
            log.info("indirizzo %s sbloccato dalla centrale", ip)
        return True

    async def forward_once(self, session) -> int:
        items = self.spool.batch(100)
        if not items and not self.pending_seen:
            return 0
        seen, self.pending_seen = self.pending_seen, {}
        try:
            data = await self._post(session, "/api/rx/events", {"items": items, "seen": seen})
        except RuntimeError as e:
            for a, v in seen.items():
                self.pending_seen.setdefault(a, v)
            if items:
                self.spool.failed([i["uid"] for i in items], str(e))
            raise
        ok = [u for u in data.get("accepted") or [] if isinstance(u, str)]
        self.spool.done(ok)
        return len(ok)

    async def run(self, stop: asyncio.Event):
        cfg = self.handler.cfg
        await self.listeners.apply(cfg.get("host", "0.0.0.0"), cfg.get("tcp_ports"), cfg.get("udp_ports"))
        n, _ = self.spool.count()
        if n:
            log.info("%d messaggi in coda da consegnare", n)
        timeout = aiohttp.ClientTimeout(total=15, connect=6)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            sync_task = asyncio.create_task(self._sync_loop(session, stop))
            backoff = 1.0
            try:
                while not stop.is_set():
                    try:
                        sent = await self.forward_once(session)
                        backoff = 1.0
                        if sent:
                            continue                      # c'è altro in coda: avanti subito
                    except RuntimeError:
                        backoff = min(backoff * 2, 30.0)
                        await self._sleep(stop, backoff)
                        continue
                    self.wake.clear()
                    if self.spool.count()[0]:
                        continue
                    await self._sleep(stop, 5, wake=True)
            finally:
                sync_task.cancel()
        await self.listeners.close()

    async def _sleep(self, stop: asyncio.Event, seconds: float, wake: bool = False):
        waits = [asyncio.ensure_future(stop.wait())]
        if wake:
            waits.append(asyncio.ensure_future(self.wake.wait()))
        done, pending = await asyncio.wait(waits, timeout=seconds, return_when=asyncio.FIRST_COMPLETED)
        for p in pending:
            p.cancel()

    async def _sync_loop(self, session, stop: asyncio.Event):
        while not stop.is_set():
            await self.sync_once(session)
            await self._sleep(stop, self.SYNC_EVERY)


# --------------------------------------------------------------------------- avvio
def load_settings(path: str | None) -> dict:
    s = {}
    if path:
        try:
            import tomllib
        except ModuleNotFoundError:
            import tomli as tomllib
        with open(path, "rb") as f:
            s = tomllib.load(f).get("receiver", {})
    env = os.environ
    urls = env.get("VEGLIO_URL") or s.get("url") or s.get("urls") or "http://127.0.0.1:8080"
    if isinstance(urls, str):
        urls = [u.strip() for u in urls.split(",")]
    return {"urls": urls, "token": env.get("VEGLIO_TOKEN") or s.get("token", ""),
            "token_file": env.get("VEGLIO_TOKEN_FILE") or s.get("token_file", ""),
            "spool": env.get("RX_SPOOL") or s.get("spool", "rx-spool.db"),
            "port": int(env.get("RX_PORT") or s.get("port", 10001)),
            "verify_tls": (env.get("VEGLIO_VERIFY_TLS") or str(s.get("verify_tls", "true"))).lower() != "false"}


async def main_async(st: dict):
    svc = ReceiverService(st["urls"], st["token"], st["token_file"], st["spool"], st["port"], st["verify_tls"])
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            pass
    log.info("ricevitore Vegl-IO %s, nodo %s, centrale: %s", __version__, svc.spool.node, ", ".join(svc.urls))
    if not svc.token():
        log.warning("manca la chiave del ricevitore: i messaggi restano in coda finché non c'è")
    await svc.run(stop)
    svc.spool.close()


def main():
    ap = argparse.ArgumentParser(description="Ricevitore SIA DC-09 di Vegl-IO")
    ap.add_argument("-c", "--config", default=None, help="file TOML con la sezione [receiver] (facoltativo)")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    try:
        asyncio.run(main_async(load_settings(a.config)))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
