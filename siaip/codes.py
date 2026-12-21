"""
Decodifica degli eventi: SIA DCS (codici a 2 lettere) e Ademco Contact ID (codici a 3 cifre).

Categorie usate dall'interfaccia (colore e priorità):
    alarm, fire, panic, tamper, fault, restore, arm, disarm, test, info
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# Categorie che richiedono attenzione (suono + "da confermare")
ATTENTION = {"alarm", "fire", "panic", "tamper", "schedule", "fault"}

# --- SIA DCS ---------------------------------------------------------------
# codice: (descrizione, categoria)
SIA_CODES: dict[str, tuple[str, str]] = {
    "BA": ("Allarme furto", "alarm"),
    "BR": ("Ripristino furto", "restore"),
    "BB": ("Esclusione zona furto", "info"),
    "BU": ("Inclusione zona furto", "info"),
    "BT": ("Guasto zona furto", "fault"),
    "BJ": ("Ripristino guasto zona furto", "restore"),
    "BV": ("Allarme furto verificato", "alarm"),
    "BC": ("Annullamento allarme furto", "info"),
    "UA": ("Allarme zona 24h", "alarm"),
    "UR": ("Ripristino zona 24h", "restore"),
    "HA": ("Allarme rapina", "panic"),
    "HR": ("Ripristino rapina", "restore"),
    "PA": ("Allarme panico", "panic"),
    "PR": ("Ripristino panico", "restore"),
    "MA": ("Allarme medico", "panic"),
    "MR": ("Ripristino medico", "restore"),
    "FA": ("Allarme incendio", "fire"),
    "FR": ("Ripristino incendio", "restore"),
    "FT": ("Guasto incendio", "fault"),
    "FJ": ("Ripristino guasto incendio", "restore"),
    "GA": ("Allarme gas", "fire"),
    "GR": ("Ripristino gas", "restore"),
    "WA": ("Allarme allagamento", "alarm"),
    "WR": ("Ripristino allagamento", "restore"),
    "KA": ("Allarme temperatura", "alarm"),
    "KR": ("Ripristino temperatura", "restore"),
    "TA": ("Manomissione", "tamper"),
    "TR": ("Ripristino manomissione", "restore"),
    "ES": ("Manomissione contenitore espansione", "tamper"),
    "EJ": ("Ripristino manomissione espansione", "restore"),
    "KT": ("Guasto tastiera", "fault"),
    "XT": ("Batteria bassa trasmettitore", "fault"),
    "XR": ("Ripristino batteria trasmettitore", "restore"),
    "XQ": ("Disturbo radio (jamming)", "tamper"),
    "XH": ("Ripristino disturbo radio", "restore"),
    "AT": ("Mancanza rete 230V", "fault"),
    "AR": ("Ripristino rete 230V", "restore"),
    "YT": ("Batteria centrale bassa", "fault"),
    "YR": ("Ripristino batteria centrale", "restore"),
    "YM": ("Batteria scollegata", "fault"),
    "YP": ("Guasto alimentatore", "fault"),
    "YQ": ("Ripristino alimentatore", "restore"),
    "YC": ("Errore comunicazione", "fault"),
    "YK": ("Ripristino comunicazione", "restore"),
    "LT": ("Guasto linea telefonica", "fault"),
    "LR": ("Ripristino linea telefonica", "restore"),
    "NT": ("Guasto rete IP", "fault"),
    "NR": ("Ripristino rete IP", "restore"),
    "OP": ("Disinserimento", "disarm"),
    "CL": ("Inserimento", "arm"),
    "OA": ("Disinserimento automatico", "disarm"),
    "CA": ("Inserimento automatico", "arm"),
    "OR": ("Disinserimento dopo allarme", "disarm"),
    "CG": ("Inserimento parziale", "arm"),
    "NL": ("Inserimento parziale (notte)", "arm"),
    "CF": ("Inserimento forzato", "arm"),
    "CI": ("Inserimento fallito", "fault"),
    "OI": ("Disinserimento fallito", "fault"),
    "JA": ("Codice errato (manomissione)", "tamper"),
    "RP": ("Test periodico", "test"),
    "RX": ("Test manuale", "test"),
    "RR": ("Accensione centrale", "info"),
    "RS": ("Programmazione remota", "info"),
    "LB": ("Ingresso programmazione", "info"),
    "LX": ("Uscita programmazione", "info"),
    "TS": ("Inizio test", "test"),
    "TE": ("Fine test", "test"),
    "EA": ("Porta aperta", "info"),
    "DF": ("Porta forzata", "alarm"),
}

# Modificatori SIA (minuscoli): ri=area, id=utente, ti=ora, pi=periferica
SIA_MODIFIERS = {"ri": "area", "id": "user", "ti": "time", "pi": "peripheral", "ai": "area"}

# --- Contact ID -----------------------------------------------------------
CID_CODES: dict[str, tuple[str, str]] = {
    "100": ("Allarme medico", "panic"),
    "110": ("Allarme incendio", "fire"),
    "111": ("Allarme fumo", "fire"),
    "114": ("Allarme calore", "fire"),
    "120": ("Allarme panico", "panic"),
    "121": ("Coercizione (codice sotto minaccia)", "panic"),
    "122": ("Panico silenzioso", "panic"),
    "123": ("Panico udibile", "panic"),
    "130": ("Allarme furto", "alarm"),
    "131": ("Allarme perimetrale", "alarm"),
    "132": ("Allarme volumetrico", "alarm"),
    "133": ("Allarme zona 24h", "alarm"),
    "134": ("Allarme ingresso/uscita", "alarm"),
    "137": ("Manomissione", "tamper"),
    "139": ("Allarme verificato", "alarm"),
    "144": ("Manomissione sensore", "tamper"),
    "145": ("Manomissione espansione", "tamper"),
    "151": ("Allarme gas", "fire"),
    "154": ("Allarme allagamento", "alarm"),
    "158": ("Temperatura alta", "alarm"),
    "159": ("Temperatura bassa", "alarm"),
    "301": ("Mancanza rete 230V", "fault"),
    "302": ("Batteria centrale bassa", "fault"),
    "305": ("Reset sistema", "info"),
    "306": ("Programmazione modificata", "info"),
    "309": ("Test batteria fallito", "fault"),
    "311": ("Batteria scollegata", "fault"),
    "321": ("Guasto sirena", "fault"),
    "330": ("Guasto periferica", "fault"),
    "333": ("Guasto espansione", "fault"),
    "344": ("Disturbo radio (jamming)", "tamper"),
    "350": ("Guasto comunicazione", "fault"),
    "351": ("Guasto linea telefonica", "fault"),
    "354": ("Comunicazione fallita", "fault"),
    "370": ("Guasto rete IP", "fault"),
    "373": ("Guasto incendio", "fault"),
    "380": ("Guasto sensore", "fault"),
    "381": ("Supervisione radio persa", "fault"),
    "383": ("Manomissione sensore", "tamper"),
    "384": ("Batteria bassa sensore radio", "fault"),
    "400": ("Inserimento/disinserimento", "arm"),
    "401": ("Inserimento/disinserimento utente", "arm"),
    "402": ("Inserimento/disinserimento gruppo", "arm"),
    "403": ("Inserimento/disinserimento automatico", "arm"),
    "406": ("Annullamento", "info"),
    "407": ("Inserimento/disinserimento remoto", "arm"),
    "408": ("Inserimento rapido", "arm"),
    "409": ("Inserimento/disinserimento da chiave", "arm"),
    "441": ("Inserimento parziale", "arm"),
    "456": ("Inserimento parziale", "arm"),
    "461": ("Codice errato", "tamper"),
    "570": ("Esclusione zona", "info"),
    "602": ("Test periodico", "test"),
    "601": ("Test manuale", "test"),
    "607": ("Test camminata", "test"),
    "627": ("Ingresso programmazione", "info"),
    "628": ("Uscita programmazione", "info"),
}

CATEGORY_LABEL = {
    "alarm": "Allarme", "fire": "Incendio/Gas", "panic": "Panico", "tamper": "Manomissione",
    "schedule": "Fuori orario", "fault": "Guasto", "restore": "Ripristino", "arm": "Inserimento",
    "disarm": "Disinserimento",
    "test": "Test", "info": "Info",
}


@dataclass
class Event:
    code: str
    description: str
    category: str
    area: str = ""
    zone: str = ""
    user: str = ""
    text: str = ""          # testo libero da dati estesi (es. nome zona)

    @property
    def needs_attention(self) -> bool:
        return self.category in ATTENTION


SIA_EVENT_RE = re.compile(r"^([A-Z]{2})(.*)$")


def decode_sia(data: str) -> list[Event]:
    """Es. 'Nri1/BA01', 'Nid12/OP1', 'Nri2BA05^Porta ingresso^'."""
    s = data.strip()
    if s.startswith("N") or s.startswith("O"):   # N = nuovo, O = vecchio evento
        s = s[1:]
    text = ""
    tm = re.search(r"\^([^\^]*)\^", s)
    if tm:
        text = tm.group(1)
        s = s[: tm.start()] + s[tm.end():]

    ctx = {"area": "", "user": ""}
    events: list[Event] = []
    for tok in filter(None, re.split(r"[/]", s)):
        # un token può contenere modificatori e codice attaccati: 'ri1BA01'
        while tok:
            mm = re.match(r"^([a-z]{2})([0-9:]*)", tok)
            if mm:
                key = SIA_MODIFIERS.get(mm.group(1))
                if key in ("area", "user"):
                    ctx[key] = mm.group(2)
                tok = tok[mm.end():]
                continue
            em = re.match(r"^([A-Z]{2})(\d*)", tok)
            if not em:
                break
            code, addr = em.group(1), em.group(2)
            desc, cat = SIA_CODES.get(code, (f"Evento SIA {code}", "info"))
            user = ctx["user"]
            zone = addr
            if code in ("OP", "CL", "OA", "CA", "OR", "CG", "NL", "CF") and addr and not user:
                user, zone = addr, ""   # per inserimenti l'indirizzo è l'utente
            events.append(Event(code, desc, cat, ctx["area"], zone, user, text))
            tok = tok[em.end():]
    if not events:
        events.append(Event("??", f"Dati non riconosciuti: {data}", "info"))
    return events


CID_RE = re.compile(r"^([136])\s*([0-9A-F]{3})\s*([0-9A-F]{2})\s*([0-9A-F]{3})")


def decode_cid(data: str) -> list[Event]:
    """Es. '1130 01 015' -> qualificatore 1 (nuovo), evento 130, partizione 01, zona 015."""
    m = CID_RE.match(data.strip().replace("|", ""))
    if not m:
        return [Event("???", f"Contact ID non riconosciuto: {data}", "info")]
    q, ev, part, zone = m.groups()
    desc, cat = CID_CODES.get(ev, (f"Evento Contact ID {ev}", "info"))
    if q == "3":  # ripristino / inserimento
        if cat == "arm" or ev.startswith("4"):
            desc, cat = desc.replace("Inserimento/disinserimento", "Inserimento"), "arm"
        else:
            desc, cat = f"Ripristino: {desc.lower()}", "restore"
    elif q == "1" and ev.startswith("4"):
        desc, cat = desc.replace("Inserimento/disinserimento", "Disinserimento"), "disarm"
    elif q == "6":
        desc = f"{desc} (stato precedente)"
    is_user = ev.startswith("4") or ev in ("121", "461")
    num = zone.lstrip("0") or "0"
    return [Event(f"{q}{ev}", desc, cat, area=part.lstrip("0") or "0",
                  zone="" if is_user else num,
                  user=num if is_user else "")]


def decode(msg_id: str, data: str, extended: list[str] | None = None) -> list[Event]:
    if msg_id == "NULL":
        return []
    if msg_id == "ADM-CID":
        events = decode_cid(data)
    elif msg_id == "SIA-DCS":
        events = decode_sia(data)
    else:
        events = [Event(msg_id, f"Messaggio {msg_id}: {data}", "info")]
    # blocchi estesi: [Xlon][YLat], [Hora], [Iinfo] ecc. -> testo aggiuntivo
    for ext in extended or []:
        if ext[:1] in ("I", "A", "S") and len(ext) > 1:   # info / note / descrizione
            for e in events:
                e.text = (e.text + " " + ext[1:]).strip()
    return events
