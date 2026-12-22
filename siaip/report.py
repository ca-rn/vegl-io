"""Rapporto d'intervento per il cliente: testo, destinatari e invio via email, SMS e WhatsApp.

Nel rapporto ci sono solo cose che il cliente può leggere: impianto, allarme, orari dell'intervento, rapporto
della guardia, esito e nota di chiusura. Mai parola d'ordine, procedura, cronologia interna della sala,
posizioni GPS o il nome della guardia.

SMS e WhatsApp passano da Twilio (serve un account della centrale). WhatsApp: fuori dalla finestra di 24 ore
dall'ultimo messaggio del cliente, Meta accetta solo un modello approvato (Content SID «HX…» con una variabile
{{1}} per il testo); senza modello si manda testo libero, che arriva solo dentro quella finestra.
"""
from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timezone

import aiohttp

from .codes import CATEGORY_LABEL

EMAIL_RE = re.compile(r"^[^@\s,;<>\"']{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,24}$")
PHONE_RE = re.compile(r"^\+\d{8,15}$")
SID_RE = re.compile(r"^AC[0-9a-fA-F]{32}$")
TEMPLATE_RE = re.compile(r"^HX[0-9a-fA-F]{32}$")
MAX_TO = 10
SHORT_MAX = 600


def split_emails(raw) -> list[str]:
    items = raw if isinstance(raw, list) else re.split(r"[,;\s]+", str(raw or ""))
    return [str(x).strip() for x in items if str(x).strip()]


def split_phones(raw) -> list[str]:
    items = raw if isinstance(raw, list) else re.split(r"[,;\n]+", str(raw or ""))
    return [str(x).strip() for x in items if str(x).strip()]


def norm_phone(raw: str, prefix: str = "+39") -> str | None:
    """Numero in formato internazionale (+393331234567); il prefisso del paese si aggiunge se manca."""
    s = re.sub(r"[\s\-./()]", "", str(raw or ""))
    if s.startswith("00"):
        s = "+" + s[2:]
    if s and not s.startswith("+"):
        p = re.sub(r"[^\d]", "", prefix or "+39")
        s = f"+{p}{s}"
    return s if PHONE_RE.match(s) else None


def recipients(customer: dict, prefix: str) -> dict:
    """Destinatari dalla scheda del cliente, già controllati."""
    return {"email": [e for e in split_emails(customer.get("report_emails")) if EMAIL_RE.match(e)][:MAX_TO],
            "sms": [p for p in (norm_phone(x, prefix) for x in split_phones(customer.get("report_phones"))) if p][:MAX_TO],
            "whatsapp": [p for p in (norm_phone(x, prefix) for x in split_phones(customer.get("report_whatsapp")))
                         if p][:MAX_TO]}


def _local(ts: str | None, tz) -> datetime | None:
    if not ts:
        return None
    try:
        d = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(tz)


def _hm(ts, tz) -> str:
    d = _local(ts, tz)
    return d.strftime("%H:%M") if d else ""


def _full(ts, tz) -> str:
    d = _local(ts, tz)
    return d.strftime("%d/%m/%Y alle %H:%M") if d else ""


def build(ev: dict, customer: dict, dispatches: list[dict], outcome_label: str, close_note: str,
          brand: str, tz) -> dict:
    """Oggetto, testo completo (email e WhatsApp) e testo breve (SMS) del rapporto."""
    cat = CATEGORY_LABEL.get(ev.get("category"), ev.get("category") or "Evento")
    what = str(ev.get("description") or "").strip()
    zone = ""
    if ev.get("zone"):
        zone = f"zona {ev['zone']}" + (f" {ev['zone_name']}" if ev.get("zone_name") else "")
    where = ", ".join(x for x in (customer.get("address"), customer.get("city")) if x)
    done = [d for d in dispatches if d.get("ended_at")]
    lines = [f"{brand} – rapporto d'intervento", "",
             f"Impianto: {customer.get('name') or ev.get('site') or ''}"]
    if where:
        lines.append(f"Indirizzo: {where}")
    lines.append(f"Allarme: {cat}" + (f" – {what}" if what else "") + (f", {zone}" if zone else ""))
    lines.append(f"Ricevuto il {_full(ev.get('received_at'), tz)}")
    short_steps = []
    for i, d in enumerate(sorted(done or dispatches, key=lambda x: x.get("sent_at") or "")):
        lines += ["", "Intervento della guardia" + (f" ({i + 1})" if len(dispatches) > 1 else "")]
        steps = [f"inviata alle {_hm(d.get('sent_at'), tz)}"]
        if d.get("arrived_at"):
            steps.append(f"sul posto alle {_hm(d['arrived_at'], tz)}")
            short_steps.append(f"guardia sul posto alle {_hm(d['arrived_at'], tz)}")
        if d.get("ended_at"):
            steps.append(f"conclusa alle {_hm(d['ended_at'], tz)}")
        lines.append(", ".join(steps).capitalize())
        if d.get("report"):
            lines.append(f"Rapporto: {str(d['report']).strip()}")
    if ev.get("acked_at"):
        lines += ["", f"Esito: {outcome_label}"]
    if close_note:
        lines.append(f"Note: {close_note}")
    lines += ["", "Per informazioni contatta la centrale operativa."]
    reports = " ".join(str(d.get("report") or "").strip() for d in done if d.get("report"))
    d0 = _local(ev.get("received_at"), tz)
    short = [f"{brand}: {cat.lower()} {customer.get('name') or ev.get('site') or ''}"
             + (f" del {d0.strftime('%d/%m %H:%M')}" if d0 else "") + "."]
    if short_steps:
        short.append(short_steps[0][0].upper() + short_steps[0][1:] + ".")
    if ev.get("acked_at"):
        short.append(f"Esito: {outcome_label}.")
    if reports:
        short.append(reports)
    elif close_note:
        short.append(close_note)
    text_short = " ".join(short)
    if len(text_short) > SHORT_MAX:
        text_short = text_short[:SHORT_MAX - 1] + "…"
    subject = f"Rapporto d'intervento – {customer.get('name') or ev.get('site') or ''} – {cat}"
    return {"subject": subject[:200], "text": "\n".join(lines), "short": text_short}


def twilio_ready(cfg: dict, channel: str) -> bool:
    if not (SID_RE.match(str(cfg.get("twilio_sid") or "")) and cfg.get("twilio_token")):
        return False
    return bool(cfg.get("twilio_sms_from") if channel == "sms" else cfg.get("twilio_whatsapp_from"))


async def send_twilio(cfg: dict, channel: str, to: str, text: str, timeout: float = 20) -> str | None:
    """Un SMS o un WhatsApp con Twilio. Restituisce l'errore (None = accettato da Twilio)."""
    sid = str(cfg.get("twilio_sid") or "")
    if not twilio_ready(cfg, channel):
        return "Twilio non configurato"
    if channel == "sms":
        data = {"To": to, "From": str(cfg["twilio_sms_from"]).strip(), "Body": text[:1500]}
    else:
        frm = str(cfg["twilio_whatsapp_from"]).strip().removeprefix("whatsapp:")
        data = {"To": f"whatsapp:{to}", "From": f"whatsapp:{frm}"}
        tpl = str(cfg.get("twilio_whatsapp_template") or "").strip()
        if TEMPLATE_RE.match(tpl):
            # le variabili dei modelli non possono avere a capo né lunghe sequenze di spazi
            one = re.sub(r"\s+", " ", text).strip()[:1000]
            data.update({"ContentSid": tpl, "ContentVariables": json.dumps({"1": one}, ensure_ascii=False)})
        else:
            data["Body"] = text[:1500]
    url = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as s:
            async with s.post(url, data=data, auth=aiohttp.BasicAuth(sid, str(cfg["twilio_token"]))) as r:
                if r.status in (200, 201):
                    return None
                try:
                    j = await r.json(content_type=None)
                except ValueError:
                    j = {}
                msg = str((j or {}).get("message") or f"risposta {r.status}")[:300]
                code = (j or {}).get("code")
                return f"{msg}" + (f" (codice Twilio {code})" if code else "")
    except (aiohttp.ClientError, asyncio.TimeoutError) as e:
        return f"Twilio non raggiungibile ({e.__class__.__name__})"
