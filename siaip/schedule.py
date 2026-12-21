"""Orari di apertura degli impianti e controlli di inserimento.

- Mancato inserimento: l'impianto è ancora disinserito dopo l'orario di chiusura (+ tolleranza).
- Mancata apertura (facoltativa, utile per negozi): ancora inserito dopo l'orario di apertura (+ tolleranza).
- Disinserimento fuori orario: qualcuno disinserisce fuori dalla fascia di apertura o in un giorno di chiusura.

Formato dell'orario salvato: JSON {"1": ["08:00", "19:00"], ..., "7": null}, dove 1 = lunedì e null = chiuso.
I giorni di chiusura straordinaria sono righe "2026-12-26" (una data) o "25/12" (ogni anno).
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, time, timedelta, tzinfo

DAYS = ("Lunedì", "Martedì", "Mercoledì", "Giovedì", "Venerdì", "Sabato", "Domenica")
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
YEARLY_RE = re.compile(r"^(\d{1,2})/(\d{1,2})$")


def validate(raw) -> tuple[str, str | None]:
    """Dal modulo della pagina al JSON salvato. Restituisce (json, errore)."""
    if not raw:
        return "", None
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return "", "Orari non validi"
    if not isinstance(raw, dict):
        return "", "Orari non validi"
    out = {}
    for k in range(1, 8):
        v = raw.get(str(k))
        if v in (None, "", []):
            out[str(k)] = None
            continue
        if not (isinstance(v, list) and len(v) == 2 and all(isinstance(x, str) and TIME_RE.match(x) for x in v)):
            return "", f"{DAYS[k - 1]}: orario non valido (usa HH:MM)"
        if v[0] >= v[1]:
            return "", f"{DAYS[k - 1]}: l'apertura deve essere prima della chiusura"
        out[str(k)] = [v[0], v[1]]
    if all(v is None for v in out.values()):
        return "", None
    return json.dumps(out), None


def validate_closed_days(text: str) -> tuple[str, str | None]:
    lines = []
    for line in str(text or "").replace(",", "\n").splitlines():
        s = line.strip()
        if not s:
            continue
        if DATE_RE.match(s):
            try:
                date.fromisoformat(s)
            except ValueError:
                return "", f"Data non valida: {s}"
        else:
            m = YEARLY_RE.match(s)
            if not m or not (1 <= int(m.group(1)) <= 31 and 1 <= int(m.group(2)) <= 12):
                return "", f"Giorno di chiusura non valido: {s} (usa 2026-12-26 oppure 25/12)"
            s = f"{int(m.group(1)):02d}/{int(m.group(2)):02d}"
        lines.append(s)
    return "\n".join(lines), None


def parse(schedule_json: str | None) -> dict[int, tuple[str, str] | None] | None:
    """None se l'impianto non ha orari (nessun controllo)."""
    if not schedule_json:
        return None
    try:
        d = json.loads(schedule_json)
    except json.JSONDecodeError:
        return None
    out = {k: (tuple(d[str(k)]) if d.get(str(k)) else None) for k in range(1, 8)}
    return out if any(out.values()) else None


def parse_closed(text: str | None) -> set[str]:
    return {s.strip() for s in str(text or "").splitlines() if s.strip()}


def is_closed_day(closed: set[str], day: date) -> bool:
    return day.isoformat() in closed or day.strftime("%d/%m") in closed


def window(sched, closed: set[str], day: date, tz: tzinfo) -> tuple[datetime, datetime] | None:
    """Fascia di apertura del giorno, oppure None se quel giorno è chiuso."""
    if not sched or is_closed_day(closed, day):
        return None
    v = sched.get(day.isoweekday())
    if not v:
        return None
    return (datetime.combine(day, time.fromisoformat(v[0]), tz),
            datetime.combine(day, time.fromisoformat(v[1]), tz))


def describe_day(sched, closed: set[str], day: date, tz: tzinfo) -> str:
    if not sched:
        return ""
    w = window(sched, closed, day, tz)
    if w:
        return f"aperto {w[0]:%H:%M}–{w[1]:%H:%M}"
    return "giorno di chiusura" if is_closed_day(closed, day) else "chiuso"


def periodic_checks(sched, closed: set[str], grace_min: int, check_open: bool,
                    arm_state: str, now: datetime) -> list[tuple[str, str, datetime]]:
    """Controlli da fare ogni mezzo minuto. Restituisce (codice, descrizione, da quando vale)."""
    if not sched or arm_state not in ("armed", "partial", "disarmed"):
        return []
    w = window(sched, closed, now.date(), now.tzinfo)
    if not w:
        return []
    o, c = w
    grace = timedelta(minutes=max(0, grace_min))
    out = []
    if arm_state == "disarmed" and now >= c + grace:
        out.append(("NCL", f"Mancato inserimento: impianto disinserito dopo la chiusura delle {c:%H:%M}", c))
    if check_open and arm_state in ("armed", "partial") and o + grace <= now < c:
        out.append(("NOP", f"Mancata apertura: impianto ancora inserito, apertura prevista alle {o:%H:%M}", o))
    return out


def disarm_outside(sched, closed: set[str], grace_min: int, now: datetime) -> str | None:
    """Descrizione dell'anomalia se il disinserimento è fuori orario, altrimenti None."""
    if not sched:
        return None
    w = window(sched, closed, now.date(), now.tzinfo)
    grace = timedelta(minutes=max(0, grace_min))
    if w and w[0] - grace <= now <= w[1] + grace:
        return None
    when = f"orario {w[0]:%H:%M}–{w[1]:%H:%M}" if w else (
        "giorno di chiusura straordinaria" if is_closed_day(closed, now.date()) else "giorno di chiusura")
    return f"Disinserimento fuori orario ({when})"


def parse_cameras(text: str | None) -> list[dict]:
    """Righe 'Nome | https://…' (o solo l'indirizzo) -> [{name, url}]."""
    out = []
    for i, line in enumerate(str(text or "").splitlines()):
        s = line.strip()
        if not s:
            continue
        name, _, url = s.rpartition("|") if "|" in s else ("", "", s)
        out.append({"name": name.strip() or f"Telecamera {i + 1}", "url": url.strip()})
    return out


def validate_cameras(text: str) -> tuple[str, str | None]:
    cams = parse_cameras(text)
    for c in cams:
        if not re.match(r"^https?://[^\s<>\"']+$", c["url"]):
            return "", f"Indirizzo telecamera non valido: {c['url']} (deve iniziare con http:// o https://)"
    return "\n".join(f"{c['name']} | {c['url']}" for c in cams), None
