"""Giri ronda: quando un giro è dovuto.

Un giro ha un intervallo («ogni N minuti») e, se serve, una fascia oraria (es. 22:00–06:00) e i giorni
in cui vale. Fuori dalla fascia non è dovuto: un giro notturno non deve far scattare avvisi di giorno.
"""
from __future__ import annotations

import re
from datetime import datetime, time, timedelta

HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def parse_hhmm(v) -> time | None:
    v = str(v or "").strip()
    if not HHMM.match(v):
        return None
    h, m = v.split(":")
    return time(int(h), int(m))


def clean_days(v) -> str:
    """Giorni della settimana come cifre 1 (lunedì) … 7 (domenica); vuoto = tutti."""
    s = "".join(sorted({c for c in str(v or "") if c in "1234567"}))
    return "" if len(s) == 7 else s


def window_start(r: dict, now: datetime) -> datetime | None | bool:
    """Inizio della fascia in corso (ora locale), None se il giro vale tutto il giorno,
    False se adesso il giro non è dovuto (fuori fascia o giorno escluso)."""
    a, b = parse_hhmm(r.get("from_time")), parse_hhmm(r.get("to_time"))
    days = r.get("days") or ""
    if a is None or b is None or a == b:
        if days and str(now.isoweekday()) not in days:
            return False
        return None
    today = now.replace(hour=a.hour, minute=a.minute, second=0, microsecond=0)
    if a < b:                                   # fascia nello stesso giorno (es. 08:00–18:00)
        start = today
        inside = a <= now.time() < b
    else:                                       # fascia a cavallo della mezzanotte (es. 22:00–06:00)
        start = today if now.time() >= a else today - timedelta(days=1)
        inside = now.time() >= a or now.time() < b
    if not inside:
        return False
    if days and str(start.isoweekday()) not in days:
        return False
    return start


def due_at(r: dict, last_start: datetime | None, now: datetime) -> datetime | None:
    """Quando il prossimo giro doveva partire (ora locale, con fuso), o None se adesso non è dovuto.
    `last_start` è l'inizio dell'ultimo giro fatto (o la creazione del giro), `now` l'ora locale con fuso."""
    every = int(r.get("every_minutes") or 0)
    if every <= 0 or not r.get("enabled", True):
        return None
    start = window_start(r, now)
    if start is False:
        return None
    ref = last_start
    if start is not None and (ref is None or ref < start):
        ref = start                             # nuova fascia: il primo giro è dovuto «ogni N» dopo l'inizio
    if ref is None:
        return None
    return ref + timedelta(minutes=every)
