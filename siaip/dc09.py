"""
Protocollo SIA DC-09 (SIA IP): parsing dei frame, CRC, cifratura AES e risposte ACK/NAK.

Formato di un frame:
    <LF> CRC(4 hex) 0LLL(4 hex) "ID" seq(4) [Rxxx] Lxxx #acct [ dati ] [estesi] _HH:MM:SS,MM-DD-YYYY <CR>

- CRC e lunghezza sono calcolati sul testo dal primo `"` fino al carattere prima di <CR>.
- ID: SIA-DCS, ADM-CID, NULL (supervisione), con `*` davanti se cifrato.
- Nei messaggi cifrati tutto ciò che segue `[` è esadecimale: AES-CBC, IV = 16 byte a zero,
  testo in chiaro = padding casuale + "|" + dati + "]" + [estesi] + timestamp.
"""
from __future__ import annotations

import random
import re
import string
from dataclasses import dataclass, field
from datetime import datetime, timezone

try:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
except ImportError:  # la cifratura resta opzionale
    Cipher = None

LF, CR = "\n", "\r"

FRAME_RE = re.compile(
    r'^(?P<crc>[0-9A-Fa-f]{4})(?P<len>[0-9A-Fa-f]{4})'
    r'(?P<body>"(?P<enc>\*)?(?P<id>[A-Z\-]+)"'
    r'(?P<seq>\d{4})'
    r'(?P<rcv>R[0-9A-Fa-f]{1,6})?'
    r'(?P<pref>L[0-9A-Fa-f]{1,6})'
    r'#(?P<acct>[0-9A-Fa-f]{1,16})'
    r'\[(?P<rest>.*))$',
    re.S,
)
TS_RE = re.compile(r'_(\d{2}):(\d{2}):(\d{2}),(\d{2})-(\d{2})-(\d{4})$')


class DC09Error(Exception):
    """Frame non valido: va risposto con NAK."""


def crc16(data: bytes) -> int:
    """CRC-16/ARC (polinomio 0x8005 riflesso), come richiesto da DC-09."""
    crc = 0
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def parse_key(key: str | None) -> bytes | None:
    """Chiave AES: 32/48/64 caratteri esadecimali oppure 16/24/32 caratteri ASCII."""
    if not key:
        return None
    k = key.strip()
    if len(k) in (32, 48, 64) and all(c in string.hexdigits for c in k):
        return bytes.fromhex(k)
    if len(k) in (16, 24, 32):
        return k.encode("ascii")
    raise ValueError("chiave AES non valida: servono 16/24/32 byte (ASCII) o 32/48/64 cifre esadecimali")


def _aes(key: bytes, data: bytes, encrypt: bool) -> bytes:
    if Cipher is None:
        raise DC09Error("libreria 'cryptography' non installata: impossibile gestire messaggi cifrati")
    c = Cipher(algorithms.AES(key), modes.CBC(bytes(16)))
    op = c.encryptor() if encrypt else c.decryptor()
    return op.update(data) + op.finalize()


_PAD_CHARS = "".join(ch for ch in string.ascii_letters + string.digits)


def encrypt_block(key: bytes, plain: str) -> str:
    """Antepone padding casuale fino a un multiplo di 16 e cifra; restituisce hex maiuscolo."""
    raw = plain.encode("ascii")
    pad_len = (16 - len(raw) % 16) % 16
    pad = "".join(random.choice(_PAD_CHARS) for _ in range(pad_len)).encode()
    return _aes(key, pad + raw, True).hex().upper()


def decrypt_block(key: bytes, hexdata: str) -> str:
    try:
        data = bytes.fromhex(hexdata)
    except ValueError as e:
        raise DC09Error("parte cifrata non esadecimale") from e
    if not data or len(data) % 16:
        raise DC09Error("lunghezza blocco cifrato non multipla di 16")
    return _aes(key, data, False).decode("ascii", errors="replace")


def sia_timestamp(dt: datetime | None = None) -> str:
    dt = dt or datetime.now(timezone.utc)
    return dt.strftime("_%H:%M:%S,%m-%d-%Y")


@dataclass
class Frame:
    msg_id: str            # SIA-DCS, ADM-CID, NULL, ...
    encrypted: bool
    seq: str
    receiver: str          # es. "R0" oppure ""
    prefix: str            # es. "L0"
    account: str
    data: str = ""         # contenuto tra [ e ] (senza #acct|)
    extended: list[str] = field(default_factory=list)   # blocchi [X..] [Y..] ecc.
    panel_time: datetime | None = None
    raw: str = ""

    @property
    def is_heartbeat(self) -> bool:
        return self.msg_id == "NULL"


def _split_payload(payload: str) -> tuple[str, list[str], datetime | None]:
    """payload = 'dati]' + '[ext]'* + '_timestamp' (la '[' iniziale è già stata tolta)."""
    ts = None
    m = TS_RE.search(payload)
    if m:
        hh, mi, ss, mo, dd, yy = map(int, m.groups())
        try:
            ts = datetime(yy, mo, dd, hh, mi, ss, tzinfo=timezone.utc)
        except ValueError:
            ts = None
        payload = payload[: m.start()]
    end = payload.find("]")
    if end < 0:
        raise DC09Error("manca la parentesi ] di chiusura dati")
    data = payload[:end]
    ext = re.findall(r"\[([^\]]*)\]", payload[end + 1:])
    # dati nel formato '#acct|evento': si toglie la parte prima di '|'
    if "|" in data:
        data = data.split("|", 1)[1]
    return data, ext, ts


def parse_frame(text: str, keys: dict[str, bytes | None]) -> Frame:
    """
    text: frame senza <LF> iniziale e senza <CR> finale.
    keys: account -> chiave AES (None = account senza cifratura).
    """
    m = FRAME_RE.match(text)
    if not m:
        raise DC09Error("formato frame non riconosciuto")
    body = m["body"]
    if int(m["crc"], 16) != crc16(body.encode("latin-1")):
        raise DC09Error("CRC errato")
    if int(m["len"], 16) != len(body):
        raise DC09Error("lunghezza errata")

    acct = m["acct"].upper()
    rest = m["rest"]
    encrypted = bool(m["enc"])
    if encrypted:
        key = keys.get(acct)
        if not key:
            raise DC09Error(f"messaggio cifrato ma nessuna chiave configurata per l'account {acct}")
        plain = decrypt_block(key, rest.strip())
        # il padding termina con '|' (o, per alcuni dispositivi, direttamente prima del ']')
        if "|" in plain:
            plain = plain[plain.index("|"):]
        elif "]" in plain:
            plain = plain[plain.index("]"):]
        rest = plain

    data, ext, ts = _split_payload(rest)
    return Frame(
        msg_id=m["id"],
        encrypted=encrypted,
        seq=m["seq"],
        receiver=m["rcv"] or "",
        prefix=m["pref"],
        account=acct,
        data=data,
        extended=ext,
        panel_time=ts,
        raw=text,
    )


def _wrap(body: str) -> bytes:
    return f"{LF}{crc16(body.encode('latin-1')):04X}{len(body):04X}{body}{CR}".encode("latin-1")


def build_ack(frame: Frame, key: bytes | None) -> bytes:
    if frame.encrypted and key:
        enc = encrypt_block(key, "|]" + sia_timestamp())
        body = f'"*ACK"{frame.seq}{frame.receiver}{frame.prefix}#{frame.account}[{enc}'
    else:
        body = f'"ACK"{frame.seq}{frame.receiver}{frame.prefix}#{frame.account}[]'
    return _wrap(body)


def build_nak() -> bytes:
    # il NAK non è mai cifrato e porta sempre il timestamp del ricevitore
    return _wrap(f'"NAK"0000R0L0A0[]{sia_timestamp()}')


def build_duh(frame: Frame) -> bytes:
    """DUH = 'messaggio capito ma non gestibile' (es. ID sconosciuto)."""
    return _wrap(f'"DUH"{frame.seq}{frame.receiver}{frame.prefix}#{frame.account}[]')


def build_frame(msg_id: str, seq: int, account: str, data: str, *,
                receiver: str = "R0", prefix: str = "L0", key: bytes | None = None,
                with_account_in_data: bool = True) -> bytes:
    """Costruisce un frame come lo invierebbe una centrale (usato dal simulatore e dai test)."""
    inner = f"#{account}|{data}" if with_account_in_data and data else data
    ts = sia_timestamp()
    if key:
        enc = encrypt_block(key, f"|{data}]{ts}")
        body = f'"*{msg_id}"{seq:04d}{receiver}{prefix}#{account}[{enc}'
    else:
        body = f'"{msg_id}"{seq:04d}{receiver}{prefix}#{account}[{inner}]{ts}'
    return _wrap(body)
