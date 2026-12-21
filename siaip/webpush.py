"""Notifiche push per l'app Alarmio installata su iPhone, Android o PC (Web Push: RFC 8030, 8291, 8292).

Nessuna libreria aggiuntiva: cifratura aes128gcm e firma VAPID con `cryptography`, invio con aiohttp.
Su iPhone funziona da iOS 16.4 in poi, con la pagina in HTTPS e aggiunta alla schermata Home.
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import struct
import time
from urllib.parse import urlsplit

import aiohttp
from cryptography.hazmat.primitives import hashes, hmac, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

# servizi push dei browser: si inviano dati solo a questi (niente richieste verso indirizzi arbitrari)
ALLOWED_HOSTS = ("push.apple.com", "fcm.googleapis.com", "push.services.mozilla.com", "notify.windows.com")
_PUB = dict(encoding=serialization.Encoding.X962, format=serialization.PublicFormat.UncompressedPoint)


def b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def unb64u(s: str) -> bytes:
    s = str(s).strip()
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _hmac(key: bytes, data: bytes) -> bytes:
    h = hmac.HMAC(key, hashes.SHA256())
    h.update(data)
    return h.finalize()


def endpoint_allowed(endpoint: str) -> bool:
    u = urlsplit(str(endpoint))
    host = (u.hostname or "").lower()
    return u.scheme == "https" and any(host == h or host.endswith("." + h) for h in ALLOWED_HOSTS)


class Vapid:
    """Chiave del server (VAPID) con cui i servizi push riconoscono chi manda le notifiche."""

    def __init__(self, private_pem: str | None = None):
        if private_pem:
            self.key = serialization.load_pem_private_key(private_pem.encode(), None)
        else:
            self.key = ec.generate_private_key(ec.SECP256R1())

    def pem(self) -> str:
        return self.key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                      serialization.NoEncryption()).decode()

    @property
    def public(self) -> str:
        return b64u(self.key.public_key().public_bytes(**_PUB))

    def authorization(self, endpoint: str, subject: str) -> str:
        u = urlsplit(endpoint)
        enc = lambda d: b64u(json.dumps(d, separators=(",", ":")).encode())   # noqa: E731
        head = enc({"typ": "JWT", "alg": "ES256"})
        claims = enc({"aud": f"{u.scheme}://{u.netloc}", "exp": int(time.time()) + 12 * 3600, "sub": subject})
        r, s = decode_dss_signature(self.key.sign(f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256())))
        sig = b64u(r.to_bytes(32, "big") + s.to_bytes(32, "big"))
        return f"vapid t={head}.{claims}.{sig}, k={self.public}"


def encrypt(payload: bytes, p256dh: str, auth: str, salt: bytes | None = None,
            server_key: ec.EllipticCurvePrivateKey | None = None) -> bytes:
    """Cifratura aes128gcm per un abbonamento (RFC 8291): un solo record."""
    ua_pub = unb64u(p256dh)
    auth_secret = unb64u(auth)
    as_key = server_key or ec.generate_private_key(ec.SECP256R1())
    as_pub = as_key.public_key().public_bytes(**_PUB)
    shared = as_key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_pub))
    ikm = _hmac(_hmac(auth_secret, shared), b"WebPush: info\x00" + ua_pub + as_pub + b"\x01")
    salt = salt or os.urandom(16)
    prk = _hmac(salt, ikm)
    cek = _hmac(prk, b"Content-Encoding: aes128gcm\x00\x01")[:16]
    nonce = _hmac(prk, b"Content-Encoding: nonce\x00\x01")[:12]
    body = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)
    return salt + struct.pack("!IB", 4096, len(as_pub)) + as_pub + body


async def send_all(vapid: Vapid, subs: list[dict], message: dict, subject: str,
                   urgency: str = "high") -> tuple[int, list[str], list[str]]:
    """Invia a tutti gli abbonati. Restituisce (inviati, errori, endpoint da cancellare perché scaduti)."""
    data = json.dumps(message, ensure_ascii=False).encode()[:3000]
    sent, errors, gone = 0, [], []
    timeout = aiohttp.ClientTimeout(total=15)
    async with aiohttp.ClientSession(timeout=timeout) as s:
        for sub in subs:
            ep = sub["endpoint"]
            if not endpoint_allowed(ep):
                gone.append(ep)
                continue
            try:
                body = encrypt(data, sub["p256dh"], sub["auth"])
                headers = {"Authorization": vapid.authorization(ep, subject), "Content-Encoding": "aes128gcm",
                           "Content-Type": "application/octet-stream", "TTL": "86400", "Urgency": urgency}
                async with s.post(ep, data=body, headers=headers) as r:
                    if r.status in (200, 201, 202):
                        sent += 1
                    elif r.status in (404, 410):
                        gone.append(ep)
                    else:
                        errors.append(f"push {urlsplit(ep).hostname}: HTTP {r.status} {(await r.text())[:120]}")
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as e:
                errors.append(f"push {urlsplit(ep).hostname}: {e.__class__.__name__}")
    return sent, errors, gone
