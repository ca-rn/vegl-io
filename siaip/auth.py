"""Password (PBKDF2-SHA256), token di sessione, blocco dei tentativi, permessi dei gruppi e codici a due fattori."""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

ITERATIONS = 240_000
MIN_PASSWORD = 8

# --------------------------------------------------------------------------- permessi
# (chiave, descrizione, sezione) — l'ordine è quello mostrato nella pagina
PERMISSIONS = [
    ("events.view", "Vedere allarmi ed eventi", "Allarmi"),
    ("events.handle", "Prendere in carico, annotare e chiudere gli allarmi", "Allarmi"),
    ("events.bulk", "Chiudere tutti gli allarmi in blocco", "Allarmi"),
    ("dispatch", "Inviare pattuglie e registrare gli interventi", "Allarmi"),
    ("journal", "Scrivere nel diario di centrale", "Allarmi"),
    ("synoptic", "Aprire il sinottico", "Allarmi"),
    ("guards.manage", "Seguire le guardie: posizione, interventi e giri ronda; preparare i giri", "Guardie"),
    ("guard", "Usare l'app delle guardie: solo i propri interventi e giri", "Guardie"),
    ("customers.view", "Vedere le schede degli impianti", "Impianti"),
    ("customers.notes", "Avvisi temporanei e modalità test", "Impianti"),
    ("customers.edit", "Creare e modificare impianti, zone, partizioni e rubrica", "Impianti"),
    ("customers.delete", "Eliminare impianti", "Impianti"),
    ("customers.secrets", "Vedere e cambiare chiavi AES e accessi email degli impianti", "Impianti"),
    ("reports", "Report ed esportazione CSV", "Report"),
    ("users", "Gestire utenti, gruppi e monitor", "Amministrazione"),
    ("settings", "Impostazioni della centrale e notifiche", "Amministrazione"),
    ("receivers", "Ricevitori SIA IP, porte e nodo di riserva", "Amministrazione"),
    ("backups", "Backup, ripristino e manutenzione del database", "Amministrazione"),
    ("audit", "Registro delle attività e note altrui nel diario", "Amministrazione"),
    ("security", "Incidenti di sicurezza, conformità NIS2 / ISO 27001", "Amministrazione"),
]
PERM_KEYS = [p[0] for p in PERMISSIONS]
# permessi aggiunti dopo la prima versione: (permesso, gruppi predefiniti che lo ricevono anche nelle installazioni
# già esistenti). Si aggiungono una volta sola: se poi un amministratore lo toglie, resta tolto.
NEW_PERMS = [("guards.manage", ("admin", "supervisor", "operator"))]
# permessi "privilegiati": chi li ha deve usare la doppia verifica (NIS2 art. 21 c.2 lett. j, ISO 27001 A.8.2)
ADMIN_PERMS = {"users", "settings", "receivers", "backups", "audit", "security", "customers.secrets"}

# gruppi predefiniti: (chiave, nome, descrizione, permessi)
BUILTIN_GROUPS = [
    ("admin", "Amministratori", "Tutto, compresi utenti, ricevitori e backup", PERM_KEYS),
    ("supervisor", "Capiturno", "Gestiscono gli allarmi e controllano il lavoro del turno",
     ["events.view", "events.handle", "events.bulk", "dispatch", "journal", "synoptic", "guards.manage", "customers.view",
      "customers.notes", "reports", "audit"]),
    ("operator", "Operatori", "Gestiscono gli allarmi e le pattuglie",
     ["events.view", "events.handle", "events.bulk", "dispatch", "journal", "synoptic", "guards.manage", "customers.view",
      "customers.notes", "reports"]),
    ("technician", "Tecnici", "Configurano gli impianti e li mettono in prova",
     ["events.view", "synoptic", "customers.view", "customers.notes", "customers.edit", "customers.secrets"]),
    ("viewer", "Consultazione", "Vedono allarmi, impianti e report senza poter cambiare nulla",
     ["events.view", "synoptic", "customers.view", "reports"]),
    ("guard", "Guardie", "Usano l'app delle guardie: ricevono gli interventi, fanno i giri ronda e mandano la "
     "posizione solo durante il servizio", ["guard"]),
]
# nomi dei vecchi ruoli (compatibilità con la versione precedente)
ROLES = {"admin": "Amministratore", "operator": "Operatore"}


def clean_perms(perms) -> list[str]:
    s = set(perms or []) if isinstance(perms, (list, tuple, set)) else set()
    return [k for k in PERM_KEYS if k in s]


# --------------------------------------------------------------------------- password
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, it, salt, dk = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        calc = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(it))
        return hmac.compare_digest(calc.hex(), dk)
    except (ValueError, TypeError, AttributeError):
        return False


# hash fittizio per non rivelare, dai tempi di risposta, se un utente esiste
DUMMY_HASH = hash_password(secrets.token_hex(8))


COMMON = {"password", "password1", "password123", "12345678", "123456789", "1234567890", "qwertyuiop", "qwerty123",
          "veglio123", "admin123", "administrator", "iloveyou", "letmein123", "centrale123", "allarme123"}


def check_password_strength(pw: str, min_len: int = MIN_PASSWORD, username: str = "") -> str | None:
    min_len = max(MIN_PASSWORD, int(min_len or MIN_PASSWORD))
    if len(pw) < min_len:
        return f"La password deve avere almeno {min_len} caratteri"
    if len(pw) > 128:
        return "Password troppo lunga (massimo 128 caratteri)"
    low = pw.lower()
    if low in COMMON or len(set(pw)) < 4:
        return "Password troppo facile da indovinare"
    if username and len(username) >= 3 and username.lower() in low:
        return "La password non deve contenere il nome utente"
    return None


def is_privileged(perms) -> bool:
    return bool(set(perms or []) & ADMIN_PERMS)


def new_token() -> tuple[str, str]:
    """(token da mettere nel cookie, hash da salvare nel database)."""
    tok = secrets.token_urlsafe(32)
    return tok, token_hash(tok)


def token_hash(tok: str) -> str:
    return hashlib.sha256(tok.encode()).hexdigest()


# --------------------------------------------------------------------------- due fattori (TOTP, RFC 6238)
def totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _hotp(secret: str, counter: int) -> str:
    key = base64.b32decode(secret.upper() + "=" * (-len(secret) % 8))
    h = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    o = h[-1] & 0x0F
    return f"{(struct.unpack('>I', h[o:o + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def totp_now(secret: str, at: float | None = None) -> str:
    return _hotp(secret, int((time.time() if at is None else at) // 30))


def totp_verify(secret: str, code: str, last_step: int = 0, at: float | None = None) -> int:
    """Controlla il codice di 6 cifre (tollera ±30 secondi di scarto dell'orologio del telefono).
    Restituisce il passo temporale usato (da salvare: lo stesso codice non vale due volte) oppure 0."""
    code = "".join(ch for ch in str(code or "") if ch.isdigit())
    if not secret or len(code) != 6:
        return 0
    step = int((time.time() if at is None else at) // 30)
    for s in (step, step - 1, step + 1):
        if s > last_step and hmac.compare_digest(_hotp(secret, s), code):
            return s
    return 0


def totp_uri(secret: str, username: str, issuer: str = "Vegl-IO") -> str:
    label = quote(f"{issuer}:{username}")
    return f"otpauth://totp/{label}?secret={secret}&issuer={quote(issuer)}&algorithm=SHA1&digits=6&period=30"


def recovery_codes(n: int = 8) -> list[str]:
    """Codici di recupero (uno per volta, se il telefono non c'è): xxxx-xxxx."""
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
    return ["-".join("".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(2)) for _ in range(n)]


def recovery_hash(code: str) -> str:
    return hashlib.sha256(code.strip().lower().replace(" ", "").encode()).hexdigest()


def qr_image(text: str) -> str:
    """QR code come immagine (data:image/svg+xml) se c'è la libreria segno (immagine Docker),
    altrimenti stringa vuota: la pagina mostra comunque la chiave da scrivere nell'app.
    È un'immagine e non un SVG nella pagina, così gli stili delle icone non lo deformano."""
    try:
        import segno
    except ImportError:
        return ""
    try:
        # sempre un QR normale: i «micro QR» (per testi corti) molti telefoni non li leggono
        return segno.make(text, error="m", micro=False).svg_data_uri(scale=8, border=0, dark="#000", light="#fff")
    except Exception:            # noqa: BLE001 - un QR non riuscito non deve bloccare la configurazione
        return ""


# --------------------------------------------------------------------------- blocco dei tentativi
class Throttle:
    """Dopo `max_fail` errori in `window` secondi da una stessa chiave (IP o utente), blocca per `block` secondi."""

    def __init__(self, max_fail: int = 5, window: int = 600, block: int = 300):
        self.max_fail, self.window, self.block = max_fail, window, block
        self.fails: dict[str, list[float]] = {}
        self.blocked: dict[str, float] = {}

    def is_blocked(self, key: str) -> int:
        until = self.blocked.get(key, 0)
        left = int(until - time.monotonic())
        return left if left > 0 else 0

    def fail(self, key: str) -> None:
        now = time.monotonic()
        if len(self.fails) > 10000:
            self.fails.clear()
        lst = [t for t in self.fails.get(key, []) if now - t < self.window] + [now]
        self.fails[key] = lst
        if len(lst) >= self.max_fail:
            self.blocked[key] = now + self.block
            self.fails[key] = []

    def ok(self, key: str) -> None:
        self.fails.pop(key, None)
        self.blocked.pop(key, None)
