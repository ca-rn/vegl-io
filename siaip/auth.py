"""Password (PBKDF2-SHA256), token di sessione e blocco dei tentativi di accesso."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time

ITERATIONS = 240_000
ROLES = {"admin": "Amministratore", "operator": "Operatore"}
MIN_PASSWORD = 8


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
    except (ValueError, TypeError):
        return False


# hash fittizio per non rivelare, dai tempi di risposta, se un utente esiste
DUMMY_HASH = hash_password(secrets.token_hex(8))


def check_password_strength(pw: str) -> str | None:
    if len(pw) < MIN_PASSWORD:
        return f"La password deve avere almeno {MIN_PASSWORD} caratteri"
    return None


def new_token() -> tuple[str, str]:
    """(token da mettere nel cookie, hash da salvare nel database)."""
    tok = secrets.token_urlsafe(32)
    return tok, token_hash(tok)


def token_hash(tok: str) -> str:
    return hashlib.sha256(tok.encode()).hexdigest()


class Throttle:
    """Dopo `max_fail` errori in `window` secondi da uno stesso IP, blocca per `block` secondi."""

    def __init__(self, max_fail: int = 5, window: int = 600, block: int = 300):
        self.max_fail, self.window, self.block = max_fail, window, block
        self.fails: dict[str, list[float]] = {}
        self.blocked: dict[str, float] = {}

    def is_blocked(self, ip: str) -> int:
        until = self.blocked.get(ip, 0)
        left = int(until - time.monotonic())
        return left if left > 0 else 0

    def fail(self, ip: str) -> None:
        now = time.monotonic()
        lst = [t for t in self.fails.get(ip, []) if now - t < self.window] + [now]
        self.fails[ip] = lst
        if len(lst) >= self.max_fail:
            self.blocked[ip] = now + self.block
            self.fails[ip] = []

    def ok(self, ip: str) -> None:
        self.fails.pop(ip, None)
        self.blocked.pop(ip, None)
