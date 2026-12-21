"""
Ricevitore SMTP: allarmi e foto inviati via email da telecamere, NVR, DVR e centrali.

Ogni impianto si collega con il proprio utente (il numero di account del cliente) e una password
generata dalla pagina. Ogni email diventa un evento del cliente; le immagini allegate restano
nell'evento. Funziona con qualsiasi marca: il tipo di evento si ricava da oggetto e testo.

Porte (config.toml, sezione [smtp]):
  ports      = [25, 587]   SMTP con STARTTLS facoltativo
  tls_ports  = [465]       SMTP con TLS fin dall'inizio
Il certificato è quello che Caddy ottiene per il dominio (o cert/key indicati a mano).
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import email
import email.policy
import logging
import re
import secrets
import ssl
import string
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import parsedate_to_datetime
from pathlib import Path

from . import auth
from .store import norm_num

log = logging.getLogger("siaip.smtp")

MAX_LINE = 1 << 20          # righe lunghissime: rifiutate
IDLE_TIMEOUT = 120          # secondi senza comandi prima di chiudere
MAX_IMAGES = 10
IMAGE_TYPES = {"image/jpeg": "jpg", "image/jpg": "jpg", "image/pjpeg": "jpg", "image/png": "png",
               "image/gif": "gif", "image/webp": "webp", "image/bmp": "bmp"}
# primi byte dei formati accettati: un allegato che non è davvero un'immagine non viene salvato
MAGIC = (("jpg", b"\xff\xd8\xff"), ("png", b"\x89PNG\r\n\x1a\n"), ("gif", b"GIF8"),
         ("webp", b"RIFF"), ("bmp", b"BM"))
MIME_OF = {"jpg": "image/jpeg", "png": "image/png", "gif": "image/gif", "webp": "image/webp", "bmp": "image/bmp"}
PASSWORD_CHARS = string.ascii_letters + string.digits


def new_password(length: int = 16) -> str:
    """Solo lettere e cifre: alcune telecamere non accettano simboli nella password SMTP."""
    return "".join(secrets.choice(PASSWORD_CHARS) for _ in range(length))


# --------------------------------------------------------------------------- classificazione
@dataclass
class Kind:
    code: str
    category: str
    description: str


# l'ordine conta: la prima regola che corrisponde vince (es. "test" prima di "alarm")
RULES: list[tuple[re.Pattern, Kind]] = [(re.compile(p, re.I), k) for p, k in (
    (r"\b(test|prova|heartbeat|keep.?alive|periodic)\b", Kind("VTS", "test", "Email di prova dall'impianto")),
    (r"\b(fire|incendio|smoke|fumo|fiamm|flame)\b", Kind("VFI", "fire", "Allarme incendio (email)")),
    (r"\b(panic|panico|sos|emergency|emergenza|rapina|hold.?up)\b", Kind("VPA", "panic", "Panico / SOS (email)")),
    (r"(tamper|manomission|sabotag|video ?loss|perdita (del )?video|video (tampering|blind)|oscurament"
     r"|mascherament|occlusion|defocus|scene change|cambio scena|signal loss)",
     Kind("VTA", "tamper", "Manomissione telecamera (email)")),
    (r"(hdd|hard ?disk|disk (full|error)|disco (pieno|guasto)|storage|sd card|network (disconnect|broken)"
     r"|rete scollegata|ip conflict|illegal (login|access)|accesso illegale|record(ing)? (error|exception)"
     r"|exception|anomali|fault|guasto)", Kind("VFT", "fault", "Guasto dispositivo video (email)")),
    (r"(line ?cross|attraversamento|tripwire|cross ?line|linea virtuale)",
     Kind("VAL", "alarm", "Attraversamento linea")),
    (r"(intrusion|intrusione|region ?(entr|exit)|ingresso (in )?area|uscita (da )?area|perimet|zone ?alarm)",
     Kind("VAL", "alarm", "Intrusione in area")),
    (r"(person|people|human|persona|umano)", Kind("VAL", "alarm", "Persona rilevata")),
    (r"(vehicle|veicolo|car detect|auto rilevat)", Kind("VAL", "alarm", "Veicolo rilevato")),
    (r"(motion|movimento|vmd|movement|smart ?motion)", Kind("VAL", "alarm", "Movimento rilevato")),
    (r"(alarm input|ingresso (di )?allarme|i/o alarm|external alarm|allarme esterno)",
     Kind("VAL", "alarm", "Ingresso di allarme")),
)]
DEFAULT_KIND = Kind("VAL", "alarm", "Allarme via email")
CHANNEL_RE = re.compile(r"(?:camera|channel|canale|cam|ch|ipc|ipcam|telecamera|input|ingresso)\s*(?:no\.?|n\.?|nr\.?)?"
                        r"\s*[:#\-]?\s*(\d{1,3})\b", re.I)


def classify(subject: str, body: str) -> Kind:
    text = f"{subject}\n{body}"
    for rx, kind in RULES:
        if rx.search(text):
            return kind
    return DEFAULT_KIND


def channel_of(subject: str, body: str) -> str:
    m = CHANNEL_RE.search(subject) or CHANNEL_RE.search(body)
    return norm_num(m.group(1)) if m else ""


def _text_body(msg: EmailMessage) -> str:
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    try:
        txt = part.get_content()
    except (LookupError, UnicodeDecodeError, AssertionError):
        payload = part.get_payload(decode=True) or b""
        txt = payload.decode("utf-8", "replace")
    if part.get_content_subtype() == "html":
        txt = re.sub(r"(?s)<(script|style).*?</\1>", " ", txt)
        txt = re.sub(r"<br\s*/?>|</p>|</div>|</tr>", "\n", txt, flags=re.I)
        txt = re.sub(r"<[^>]+>", " ", txt)
    txt = re.sub(r"[ \t\r\f\v]+", " ", txt)
    return re.sub(r"\n\s*\n+", "\n", txt).strip()


def _image_ext(data: bytes) -> str | None:
    for ext, magic in MAGIC:
        if data.startswith(magic):
            if ext == "webp" and data[8:12] != b"WEBP":
                continue
            return ext
    return None


@dataclass
class Parsed:
    subject: str
    body: str
    sender: str
    sent_at: datetime | None
    images: list[tuple[str, str, bytes]]       # (nome, estensione, dati)


def parse_message(raw: bytes, max_images: int = MAX_IMAGES, max_image_bytes: int = 8 << 20) -> Parsed:
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    subject = str(msg.get("Subject", "") or "").strip()
    sender = str(msg.get("From", "") or "").strip()
    try:
        sent_at = parsedate_to_datetime(str(msg.get("Date"))) if msg.get("Date") else None
    except (TypeError, ValueError, IndexError):
        sent_at = None
    body = _text_body(msg)
    images: list[tuple[str, str, bytes]] = []
    for part in msg.walk():
        if part.is_multipart() or len(images) >= max_images:
            continue
        ctype = part.get_content_type().lower()
        fname = part.get_filename() or ""
        if ctype not in IMAGE_TYPES and not re.search(r"\.(jpe?g|png|gif|webp|bmp)$", fname, re.I):
            continue
        data = part.get_payload(decode=True) or b""
        ext = _image_ext(data)
        if not ext or len(data) > max_image_bytes:
            continue
        name = re.sub(r"[^\w.\- ]", "_", fname)[:80] or f"immagine-{len(images) + 1}.{ext}"
        images.append((name, ext, data))
    return Parsed(subject[:300], body[:4000], sender[:200], sent_at, images)


# --------------------------------------------------------------------------- server
class SMTPReceiver:
    def __init__(self, rx, cfg):
        self.rx, self.cfg, self.store = rx, cfg, rx.store
        self.media_dir = Path(cfg.db).parent / "media"
        self.servers: list[asyncio.AbstractServer] = []
        self._ctx: ssl.SSLContext | None = None
        self._ctx_key: tuple | None = None
        self.fails: dict[str, list[float]] = {}
        self.stats = {"messages": 0, "rejected": 0, "last": None}

    # ---- certificato TLS (quello di Caddy, ricaricato quando si rinnova)
    def _cert_files(self) -> tuple[Path, Path] | None:
        if self.cfg.smtp_cert and self.cfg.smtp_key:
            return Path(self.cfg.smtp_cert), Path(self.cfg.smtp_key)
        # Caddy salva in <dati>/caddy/certificates; montando ./data/caddy come /data diventa caddy/caddy/...
        root = Path(self.cfg.db).parent / "caddy"
        bases = [root / "caddy" / "certificates", root / "certificates"]
        host = self.hostname()
        found = [p for b in bases for p in sorted(b.glob(f"*/{host}/{host}.crt"))] if host else []
        found = found or [p for b in bases for p in sorted(b.glob("*/*/*.crt"))]
        for crt in found:
            key = crt.with_suffix(".key")
            if key.exists():
                return crt, key
        return None

    def tls_context(self) -> ssl.SSLContext | None:
        files = self._cert_files()
        if not files:
            return None
        try:
            sig = tuple((str(p), p.stat().st_mtime) for p in files)
        except OSError:
            return None
        if sig != self._ctx_key:
            # si ricarica nello stesso contesto: anche la porta TLS già aperta usa il certificato rinnovato
            ctx = self._ctx
            if ctx is None:
                ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
                ctx.minimum_version = ssl.TLSVersion.TLSv1_2
            try:
                ctx.load_cert_chain(*map(str, files))
            except (OSError, ssl.SSLError) as e:
                log.error("certificato SMTP non utilizzabile (%s): %s", files[0], e)
                return self._ctx
            self._ctx, self._ctx_key = ctx, sig
            log.info("certificato SMTP caricato: %s", files[0])
        return self._ctx

    def hostname(self) -> str:
        if self.cfg.smtp_hostname:
            return self.cfg.smtp_hostname
        url = str(self.rx.settings.get("page_url") or "")
        m = re.match(r"https?://([^/:]+)", url)
        return m.group(1) if m else "localhost"

    async def start(self):
        for port in self.cfg.smtp_ports:
            await self._listen(port, implicit_tls=False)
        for port in self.cfg.smtp_tls_ports:
            if self.tls_context() is None:
                log.warning("SMTP porta %s (TLS) non avviata: manca il certificato", port)
                continue
            await self._listen(port, implicit_tls=True)

    async def _listen(self, port: int, implicit_tls: bool):
        async def handler(reader, writer):
            await self.session(reader, writer, implicit_tls)
        try:
            ctx = self.tls_context() if implicit_tls else None
            srv = await asyncio.start_server(handler, self.cfg.smtp_host, port, limit=MAX_LINE, ssl=ctx)
        except OSError as e:
            log.error("SMTP: impossibile ascoltare sulla porta %s: %s", port, e)
            return
        self.servers.append(srv)
        log.info("ricevitore SMTP in ascolto su %s:%s%s", self.cfg.smtp_host, port, " (TLS)" if implicit_tls else "")

    async def stop(self):
        for s in self.servers:
            s.close()
            await s.wait_closed()

    # ---- protezione dai tentativi di indovinare le password
    def blocked(self, ip: str) -> bool:
        now = time.monotonic()
        lst = [t for t in self.fails.get(ip, []) if now - t < 900]
        self.fails[ip] = lst
        return len(lst) >= 10

    def failed(self, ip: str):
        self.fails.setdefault(ip, []).append(time.monotonic())

    def check_login(self, user: str, password: str) -> tuple[str, int] | None:
        account = user.strip().upper()
        if "@" in account:
            account = account.split("@", 1)[0]
        row = self.store.smtp_hash(account) if account else None
        ok = auth.verify_password(password, row[1] if row else auth.DUMMY_HASH)
        return (account, row[0]) if row and ok else None

    # ---- una connessione
    async def session(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, tls: bool):
        peer = writer.get_extra_info("peername") or ("?", 0)
        ip = str(peer[0])
        host = self.hostname()

        async def send(line: str):
            writer.write((line + "\r\n").encode())
            await writer.drain()

        async def readline() -> bytes | None:
            try:
                line = await asyncio.wait_for(reader.readline(), IDLE_TIMEOUT)
            except (asyncio.TimeoutError, asyncio.LimitOverrunError, ValueError, ConnectionError):
                return None
            return line or None

        login: tuple[str, int] | None = None
        mail_from: str | None = None
        rcpts: list[str] = []
        if tls:
            self.tls_context()          # aggiorna il certificato se Caddy l'ha rinnovato
        try:
            if self.blocked(ip):
                await send("421 4.7.0 Troppi tentativi, riprova più tardi")
                return
            await send(f"220 {host} ESMTP Alarmio")
            while True:
                raw = await readline()
                if raw is None:
                    return
                line = raw.decode("utf-8", "replace").rstrip("\r\n")
                verb, _, arg = line.partition(" ")
                verb = verb.upper()
                if verb in ("EHLO", "HELO"):
                    mail_from, rcpts = None, []
                    if verb == "HELO":
                        await send(f"250 {host}")
                        continue
                    ext = [f"250-{host}", f"250-SIZE {self.cfg.smtp_max_bytes}", "250-8BITMIME", "250-PIPELINING"]
                    if not tls and self.tls_context() is not None:
                        ext.append("250-STARTTLS")
                    if tls or self.cfg.smtp_allow_plain_auth:
                        ext.append("250-AUTH PLAIN LOGIN")
                        ext.append("250-AUTH=PLAIN LOGIN")
                    ext.append("250 SMTPUTF8")
                    for e in ext:
                        writer.write((e + "\r\n").encode())
                    await writer.drain()
                elif verb == "STARTTLS":
                    ctx = None if tls else self.tls_context()
                    if ctx is None:
                        await send("454 4.7.0 TLS non disponibile")
                        continue
                    await send("220 2.0.0 Pronto per TLS")
                    try:
                        await asyncio.wait_for(writer.start_tls(ctx), 30)
                    except (ssl.SSLError, OSError, asyncio.TimeoutError) as e:
                        log.info("SMTP %s: TLS non riuscito: %s", ip, e)
                        return
                    tls, login, mail_from, rcpts = True, None, None, []
                elif verb == "AUTH":
                    if login:
                        await send("503 5.5.1 Già autenticato")
                        continue
                    if not (tls or self.cfg.smtp_allow_plain_auth):
                        await send("538 5.7.11 Serve una connessione cifrata (STARTTLS)")
                        continue
                    creds = await self._auth(arg, send, readline)
                    if creds is None:
                        await send("501 5.5.2 Dati di accesso non leggibili")
                        continue
                    found = self.check_login(*creds)
                    if not found:
                        self.failed(ip)
                        self.stats["rejected"] += 1
                        log.warning("SMTP: accesso rifiutato per %r da %s", creds[0][:40], ip)
                        await asyncio.sleep(1)
                        await send("535 5.7.8 Utente o password errati")
                        if self.blocked(ip):
                            await send("421 4.7.0 Troppi tentativi")
                            return
                        continue
                    login = found
                    self.store.smtp_used(found[1], ip)
                    await send("235 2.7.0 Accesso riuscito")
                elif verb == "MAIL":
                    if not login:
                        await send("530 5.7.0 Serve l'accesso (AUTH)")
                        continue
                    m = re.match(r"FROM:\s*<([^>]*)>(.*)$", arg, re.I)
                    if not m:
                        await send("501 5.5.4 Sintassi: MAIL FROM:<indirizzo>")
                        continue
                    size = re.search(r"SIZE=(\d+)", m.group(2), re.I)
                    if size and int(size.group(1)) > self.cfg.smtp_max_bytes:
                        await send("552 5.3.4 Messaggio troppo grande")
                        continue
                    mail_from, rcpts = m.group(1), []
                    await send("250 2.1.0 OK")
                elif verb == "RCPT":
                    if mail_from is None:
                        await send("503 5.5.1 Prima MAIL FROM")
                        continue
                    if len(rcpts) >= 50:
                        await send("452 4.5.3 Troppi destinatari")
                        continue
                    rcpts.append(arg[3:].strip(" :<>") if arg.upper().startswith("TO:") else arg)
                    await send("250 2.1.5 OK")
                elif verb == "DATA":
                    if not rcpts:
                        await send("503 5.5.1 Prima RCPT TO")
                        continue
                    await send("354 Invia il messaggio, termina con <CRLF>.<CRLF>")
                    data, too_big = await self._read_data(reader)
                    if data is None:
                        return
                    if too_big:
                        await send("552 5.3.4 Messaggio troppo grande")
                    else:
                        try:
                            eid = await self.deliver(login[0], data, ip)
                            await send(f"250 2.0.0 OK evento {eid}")
                        except Exception:              # un'email illeggibile non deve far cadere il server
                            log.exception("SMTP: email da %s non elaborata", ip)
                            await send("451 4.3.0 Errore temporaneo")
                    mail_from, rcpts = None, []
                elif verb == "RSET":
                    mail_from, rcpts = None, []
                    await send("250 2.0.0 OK")
                elif verb == "NOOP":
                    await send("250 2.0.0 OK")
                elif verb == "QUIT":
                    await send("221 2.0.0 Arrivederci")
                    return
                elif verb == "VRFY":
                    await send("252 2.5.0 Non verificabile")
                else:
                    await send("502 5.5.2 Comando non riconosciuto")
        except (ConnectionError, ssl.SSLError, OSError):
            return
        finally:
            try:
                writer.close()
                await asyncio.wait_for(writer.wait_closed(), 5)
            except (ConnectionError, ssl.SSLError, OSError, asyncio.TimeoutError):
                pass

    async def _auth(self, arg: str, send, readline) -> tuple[str, str] | None:
        mech, _, initial = arg.strip().partition(" ")
        mech = mech.upper()

        def b64(s: str) -> str | None:
            try:
                return base64.b64decode(s.strip(), validate=True).decode("utf-8")
            except (binascii.Error, ValueError, UnicodeDecodeError):
                return None

        async def ask(prompt: str) -> str | None:
            await send(f"334 {prompt}")
            r = await readline()
            if r is None:
                return None
            s = r.decode("ascii", "replace").strip()
            return None if s == "*" else b64(s)

        if mech == "PLAIN":
            dec = b64(initial) if initial else await ask("")
            if dec is None:
                return None
            parts = dec.split("\0")
            return (parts[1], parts[2]) if len(parts) == 3 else None
        if mech == "LOGIN":
            user = b64(initial) if initial else await ask("VXNlcm5hbWU6")
            if user is None:
                return None
            pw = await ask("UGFzc3dvcmQ6")
            return (user, pw) if pw is not None else None
        return None

    async def _read_data(self, reader: asyncio.StreamReader) -> tuple[bytes | None, bool]:
        chunks: list[bytes] = []
        size, too_big = 0, False
        while True:
            try:
                line = await asyncio.wait_for(reader.readline(), IDLE_TIMEOUT)
            except (asyncio.TimeoutError, asyncio.LimitOverrunError, ValueError, ConnectionError):
                return None, False
            if not line:
                return None, False
            if line in (b".\r\n", b".\n"):
                break
            if line.startswith(b".."):
                line = line[1:]
            size += len(line)
            if size > self.cfg.smtp_max_bytes:
                too_big = True
            elif not too_big:
                chunks.append(line)
        return b"".join(chunks), too_big

    # ---- l'email diventa un evento
    async def deliver(self, account: str, raw: bytes, ip: str) -> int:
        loop = asyncio.get_running_loop()
        p = await loop.run_in_executor(None, parse_message, raw)
        rx = self.rx
        cust = rx.customers.get(account)
        kind = classify(p.subject, p.body)
        zone = channel_of(p.subject, p.body)
        zone_name = (cust["zones"].get(zone, "") if cust and zone else "") or (f"Telecamera {zone}" if zone else "")
        area = cust["zone_area"].get(zone, "") if cust and zone else ""
        area_name = cust["partitions"].get(area, "") if cust and area else ""
        text = p.subject + (("\n" + p.body[:600]) if p.body and p.body[:200] not in p.subject else "")
        row = self.store.add_event(
            panel_time=p.sent_at.astimezone(timezone.utc).isoformat(timespec="seconds") if p.sent_at else None,
            account=account, site=cust["name"] if cust else account, protocol="SMTP", code=kind.code,
            description=kind.description, category=kind.category, zone=zone, zone_name=zone_name,
            area=area, area_name=area_name, text=text.strip()[:1500], remote=f"smtp {ip}",
            raw=f"From: {p.sender}\nSubject: {p.subject}\nImmagini: {len(p.images)}",
            in_test=1 if rx.in_test(account) else 0,
        )
        if p.images:
            saved = await loop.run_in_executor(None, self._save_images, row["id"], p.images)
            if saved:
                self.store.add_media(row["id"], saved)
                row = self.store.get_event(row["id"])
        self.stats["messages"] += 1
        self.stats["last"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        log.info("EMAIL %s [%s] %s zona=%s immagini=%d da %s", row["site"], kind.code, kind.description,
                 zone, row.get("media", 0), ip)
        rx.broadcast({"type": "event", "event": row})
        rx._maybe_notify(row)
        return row["id"]

    def _save_images(self, event_id: int, images: list[tuple[str, str, bytes]]) -> list[dict]:
        now = datetime.now(timezone.utc)
        folder = self.media_dir / now.strftime("%Y-%m")
        folder.mkdir(parents=True, exist_ok=True)
        out = []
        for i, (name, ext, data) in enumerate(images, 1):
            path = folder / f"{event_id}-{i}-{secrets.token_hex(4)}.{ext}"
            path.write_bytes(data)
            out.append({"name": name, "mime": MIME_OF[ext], "size": len(data),
                        "path": str(path.relative_to(self.media_dir))})
        return out

    def delete_orphans(self) -> int:
        n = 0
        for rel in self.store.orphan_media():
            try:
                (self.media_dir / rel).unlink(missing_ok=True)
                n += 1
            except OSError as e:
                log.warning("immagine %s non eliminata: %s", rel, e)
        return n

    def info(self) -> dict:
        return {"enabled": bool(self.servers), "hostname": self.hostname(), "ports": self.cfg.smtp_ports,
                "tls_ports": self.cfg.smtp_tls_ports, "tls": self.tls_context() is not None,
                "plain_auth": self.cfg.smtp_allow_plain_auth, **self.stats}
