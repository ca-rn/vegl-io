"""Posizione di un impianto calcolata dall'indirizzo, con Nominatim di OpenStreetMap o un servizio compatibile.

Regole d'uso del servizio pubblico (https://operations.osmfoundation.org/policies/nominatim/): al massimo una
richiesta al secondo, un User-Agent che dice chi siamo, risultati conservati e niente ricerche in massa o
ripetute. Per questo: una richiesta alla volta e distanziata, risultati in memoria, e ogni indirizzo si cerca
una volta sola (si ricerca solo se cambia). Al servizio vanno soltanto via e città: mai nome del cliente,
account, nome della centrale o altri dati.
"""
from __future__ import annotations

import asyncio
import re
import time
import unicodedata
from urllib.parse import urlsplit

import aiohttp

from . import __version__

USER_AGENT = f"Vegl-IO/{__version__} (centrale di ricezione allarmi; +https://github.com/ca-rn/vegl-io)"
MIN_GAP = 1.5          # secondi tra due richieste (il servizio pubblico ne chiede almeno uno)
CACHE_MAX = 2000
PLACE_KEYS = ("city", "town", "village", "municipality", "hamlet", "suburb", "city_district", "county")
EXACT_TYPES = {"house", "building", "residential", "apartments", "detached", "semidetached_house", "terrace",
               "commercial", "industrial", "retail", "office", "warehouse", "farm", "school", "church", "hotel"}


class GeoError(Exception):
    """Il servizio non ha risposto (rete, errore): si riprova più tardi, l'indirizzo non è «non trovato»."""


def url_ok(url: str) -> bool:
    """Servizio accettabile: https e un host semplice, senza credenziali nell'indirizzo."""
    try:
        u = urlsplit(url or "")
    except ValueError:
        return False
    return u.scheme == "https" and bool(re.fullmatch(r"[A-Za-z0-9.-]+(:\d{1,5})?", u.netloc or ""))


def norm(s: str | None) -> str:
    """Testo per i confronti: minuscolo, senza accenti e punteggiatura («Forlì» = «forli»)."""
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


def address_key(address: str | None, city: str | None) -> str:
    """Chiave dell'indirizzo: se cambia, la posizione calcolata va rifatta."""
    return f"{norm(address)}|{norm(city)}"


def pick(results, city: str, street: str) -> dict | None:
    """Primo risultato nella città giusta: un risultato in un'altra città manderebbe la guardia sbagliata."""
    want = norm(city)
    if not isinstance(results, list) or not want:
        return None
    for r in results:
        if not isinstance(r, dict):
            continue
        addr = r.get("address") if isinstance(r.get("address"), dict) else {}
        places = {norm(addr.get(k)) for k in PLACE_KEYS if addr.get(k)}
        if want not in places:
            continue
        try:
            lat, lon = float(r["lat"]), float(r["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            continue
        kind = str(r.get("addresstype") or r.get("type") or "")
        has_number = bool(re.search(r"\d", street or ""))
        exact = bool(addr.get("house_number")) or (kind in EXACT_TYPES and not has_number)
        return {"lat": round(lat, 6), "lon": round(lon, 6), "label": str(r.get("display_name") or "")[:240],
                "approx": not exact}
    return None


class Geocoder:
    def __init__(self):
        self.lock = asyncio.Lock()
        self.last = 0.0
        self.cache: dict[tuple, dict | None] = {}

    async def lookup(self, url: str, street: str, city: str, country: str = "it") -> dict | None:
        """Posizione di via e città; None se il servizio non la trova. GeoError se il servizio non risponde."""
        street, city = str(street or "").strip()[:200], str(city or "").strip()[:100]
        if not street or not city:
            return None
        if not url_ok(url):
            raise GeoError("servizio di posizione non valido (serve un indirizzo https)")
        key = (url, norm(street), norm(city), country or "")
        if key in self.cache:
            return self.cache[key]
        params = {"format": "jsonv2", "limit": "5", "addressdetails": "1", "accept-language": "it",
                  "street": street, "city": city}
        if country:
            params["countrycodes"] = country
        async with self.lock:
            wait = self.last + MIN_GAP - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            try:
                timeout = aiohttp.ClientTimeout(total=12, connect=6)
                async with aiohttp.ClientSession(timeout=timeout, headers={"User-Agent": USER_AGENT}) as s:
                    async with s.get(url, params=params) as r:
                        if r.status != 200:
                            raise GeoError(f"il servizio di posizione ha risposto {r.status}")
                        data = await r.json(content_type=None)
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as e:
                raise GeoError(f"servizio di posizione non raggiungibile ({e.__class__.__name__})") from e
            finally:
                self.last = time.monotonic()
        res = pick(data, city, street)
        if len(self.cache) >= CACHE_MAX:
            self.cache.clear()
        self.cache[key] = res
        return res
