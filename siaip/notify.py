"""Notifiche degli allarmi via Telegram ed email (SMTP). Le impostazioni stanno nel database."""
from __future__ import annotations

import asyncio
import logging
import smtplib
import ssl
from email.message import EmailMessage

import aiohttp

from .codes import CATEGORY_LABEL

log = logging.getLogger("siaip.notify")

DEFAULTS = {
    "center_name": "",             # nome della centrale / istituto di vigilanza (pagina, notifiche, accesso)
    "notify_categories": ["alarm", "fire", "panic", "tamper", "schedule", "fault"],
    "telegram_enabled": False,
    "telegram_token": "",
    "telegram_chats": "",          # id chat separati da virgola
    "email_enabled": False,
    "smtp_host": "",
    "smtp_port": 587,
    "smtp_security": "starttls",   # starttls | ssl | none
    "smtp_user": "",
    "smtp_password": "",
    "email_from": "",
    "email_to": "",                # indirizzi separati da virgola
    "page_url": "",                # es. http://192.168.1.10:8080 (link nei messaggi)
    "backup_keep": 14,
    # sicurezza (NIS2 art. 21, ISO/IEC 27001 Allegato A)
    "mfa_privileged": True,        # doppia verifica obbligatoria per chi ha permessi di amministrazione
    "mfa_fallback": True,          # codice di riserva per email, SMS o WhatsApp a chi non ha l'app sotto mano
    # scelte rapide per il rapporto delle guardie (una per riga)
    "guard_report_choices": "Tutto in ordine, nessuna anomalia\nFalso allarme\nPorta o finestra trovata aperta, richiusa\n"
                            "Segni di effrazione\nPresente il cliente o un referente\nAvvisate le forze dell'ordine\n"
                            "Impianto reinserito\nControllo solo dall'esterno, locali chiusi",
    "password_min_length": 12,
    "session_idle_minutes": 120,   # sessione chiusa dopo questo tempo senza collegamento (0 = mai)
    "inactive_days": 90,           # utenti che non entrano da tanti giorni vengono disattivati (0 = mai)
    "audit_keep_days": 730,        # conservazione del registro attività (minimo 365)
    "login_banner": "",            # avviso mostrato nella pagina di accesso
    "security_contact": "",        # referente per la sicurezza / punto di contatto con il CSIRT
    "access_review_at": "",        # ultima revisione periodica degli accessi
    "compliance_attest": {},       # misure organizzative dichiarate: {chiave: {"at", "by", "note"}}
    # ricevitore
    "accept_unknown": True,        # accetta (e registra) centrali non ancora tra i clienti
    "ban_enabled": True,           # blocca per 15 minuti gli IP che mandano solo dati non validi
    # centrale operativa
    "escalation_minutes": 3,       # allarme che nessuno prende in carico: avvisa tutti dopo questi minuti (0 = mai)
    "patrols": "",                 # pattuglie / guardie da inviare, una per riga
    "push_enabled": True,          # notifiche push all'app (iPhone, Android, PC)
    "timezone": "Europe/Rome",     # per gli orari di apertura degli impianti
    # guardie
    "guard_position_seconds": 10,  # ogni quanti secondi il telefono della guardia in servizio manda la posizione
    "guard_position_seconds_job": 5,  # ... e durante un intervento non concluso (la sala la segue mentre va)
    "guard_positions_days": 30,    # per quanti giorni si conservano le posizioni (poi si cancellano)
    "guard_chat_days": 180,        # per quanti giorni si conserva la chat con le guardie (le foto restano negli eventi)
    "round_late_minutes": 15,      # giro ronda in ritardo oltre l'intervallo previsto: avviso in centrale
    # invio automatico: l'allarme appena arrivato va alla guardia libera più vicina (mai di serie)
    "auto_dispatch": False,
    "auto_dispatch_categories": ["alarm", "panic", "fire"],
    "auto_dispatch_accept_minutes": 3,   # se non lo accetta entro questo tempo passa alla successiva
    # mappa delle guardie nel pannello: servizio di tasselli (deve essere https con {z} {x} {y}) e la sua attribuzione
    "map_tiles": "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
    "map_attribution": "© OpenStreetMap",
    # posizione degli impianti calcolata dall'indirizzo (vuoto = spento); al servizio vanno solo via e città
    "geocoder_url": "https://nominatim.openstreetmap.org/search",
    "geocoder_country": "it",       # solo risultati in questo paese (codici ISO separati da virgola)
    # rapporto d'intervento al cliente: email con il server SMTP qui sopra, SMS e WhatsApp con Twilio
    "phone_prefix": "+39",          # prefisso aggiunto ai numeri scritti senza
    "twilio_sid": "",
    "twilio_token": "",
    "twilio_sms_from": "",          # numero Twilio o nome mittente (max 11 caratteri)
    "twilio_whatsapp_from": "",     # numero WhatsApp Business collegato a Twilio
    "twilio_whatsapp_template": "", # modello approvato da Meta (Content SID HX…) con la variabile {{1}}
}
SECRET_KEYS = ("telegram_token", "smtp_password", "twilio_token")


def settings_with_defaults(stored: dict) -> dict:
    s = dict(DEFAULTS)
    s.update({k: v for k, v in stored.items() if k in DEFAULTS})
    return s


def brand(settings: dict) -> str:
    """Nome mostrato nei messaggi: quello della centrale, se impostato, altrimenti Vegl-IO."""
    return str(settings.get("center_name") or "").strip() or "Vegl-IO"


def format_event(e: dict, cust: dict | None, page_url: str = "", name: str = "Vegl-IO") -> tuple[str, str]:
    """(oggetto, testo) del messaggio."""
    cat = CATEGORY_LABEL.get(e.get("category"), e.get("category", ""))
    subject = f"{name} [{cat.upper()}] {e.get('site')} – {e.get('description')}"
    lines = [f"🚨 {name} · {cat.upper()}: {e.get('description')}", f"Impianto: {e.get('site')} (account {e.get('account')})"]
    if e.get("zone"):
        lines.append(f"Zona {e['zone']}" + (f" – {e['zone_name']}" if e.get("zone_name") else ""))
    if e.get("area") and e.get("area") != "0":
        lines.append(f"Area {e['area']}")
    if e.get("user"):
        lines.append(f"Utente {e['user']}")
    if cust:
        addr = ", ".join(x for x in (cust.get("address"), cust.get("city")) if x)
        if addr:
            lines.append(f"Indirizzo: {addr}")
    lines.append(f"Ricevuto: {e.get('received_at')}")
    if page_url:
        lines.append(page_url)
    return subject, "\n".join(lines)


def format_push(e: dict, prefix: str = "") -> dict:
    """Notifica breve per l'app: titolo, testo e allarme da aprire toccandola."""
    cat = CATEGORY_LABEL.get(e.get("category"), e.get("category", ""))
    where = []
    if e.get("zone"):
        where.append(f"Zona {e['zone']}" + (f" {e['zone_name']}" if e.get("zone_name") else ""))
    if e.get("area_name"):
        where.append(e["area_name"])
    return {"title": f"{prefix}{cat.upper()} · {e.get('site')}",
            "body": " · ".join([str(e.get("description") or "")] + where),
            "tag": f"ev{e.get('id')}", "url": f"/#ev={e.get('id')}"}


async def send_telegram(token: str, chats: list[str], text: str) -> list[str]:
    errors = []
    timeout = aiohttp.ClientTimeout(total=15)
    async with aiohttp.ClientSession(timeout=timeout) as s:
        for chat in chats:
            try:
                async with s.post(f"https://api.telegram.org/bot{token}/sendMessage",
                                  json={"chat_id": chat, "text": text, "disable_web_page_preview": True}) as r:
                    if r.status != 200:
                        d = await r.json(content_type=None)
                        errors.append(f"Telegram chat {chat}: {d.get('description', r.status)}")
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as e:   # ValueError: risposta non JSON
                errors.append(f"Telegram: {e.__class__.__name__}")
    return errors


def _send_email_sync(cfg: dict, subject: str, body: str, to: str | None = None,
                     attachments: list[tuple[str, str, bytes]] | None = None) -> None:
    """Email con il server SMTP della centrale: alla sala (email_to) o a un destinatario scelto, con allegati."""
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = cfg["email_from"] or cfg["smtp_user"]
    msg["To"] = to or cfg["email_to"]
    msg.set_content(body)
    for name, mime, data in attachments or []:
        main, _, sub = (mime or "application/octet-stream").partition("/")
        msg.add_attachment(data, maintype=main, subtype=sub or "octet-stream", filename=name)
    port = int(cfg["smtp_port"] or 0)
    sec = cfg["smtp_security"]
    ctx = ssl.create_default_context()
    if sec == "ssl":
        srv = smtplib.SMTP_SSL(cfg["smtp_host"], port or 465, timeout=20, context=ctx)
    else:
        srv = smtplib.SMTP(cfg["smtp_host"], port or 587, timeout=20)
    with srv:
        if sec == "starttls":
            srv.starttls(context=ctx)
        if cfg["smtp_user"]:
            srv.login(cfg["smtp_user"], cfg["smtp_password"])
        srv.send_message(msg)


async def send_email(cfg: dict, subject: str, body: str, to: str | None = None,
                     attachments: list[tuple[str, str, bytes]] | None = None) -> list[str]:
    try:
        await asyncio.get_running_loop().run_in_executor(None, _send_email_sync, cfg, subject, body, to, attachments)
        return []
    except (OSError, smtplib.SMTPException) as e:
        return [f"Email: {e}"]


async def dispatch(cfg: dict, subject: str, body: str, force: bool = False) -> list[str]:
    """Invia sui canali attivi. Restituisce gli errori (lista vuota = tutto ok)."""
    errors, sent = [], 0
    if cfg["telegram_enabled"] or force:
        chats = [c.strip() for c in str(cfg["telegram_chats"]).split(",") if c.strip()]
        if cfg["telegram_token"] and chats:
            errors += await send_telegram(cfg["telegram_token"], chats, body)
            sent += 1
    if cfg["email_enabled"] or force:
        if cfg["smtp_host"] and cfg["email_to"]:
            errors += await send_email(cfg, subject, body)
            sent += 1
    if force and not sent:
        errors.append("Nessun canale configurato")
    return errors
