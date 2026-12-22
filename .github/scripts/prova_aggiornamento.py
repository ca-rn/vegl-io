"""Prova di aggiornamento: una centrale creata con la versione pubblicata, riaperta con quella nuova.

Fase «prima» (centrale vecchia spenta): conta clienti ed eventi nel database e li salva.
Fase «dopo» (centrale nuova accesa sulla stessa cartella): controlla che i dati ci siano ancora,
che i gruppi esistenti abbiano ricevuto i permessi nuovi e che le funzioni nuove rispondano.

Uso: python3 prova_aggiornamento.py prima|dopo CARTELLA_DEMO
"""
import http.cookiejar
import json
import sqlite3
import sys
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:8099"


def counts(db: Path) -> dict:
    con = sqlite3.connect(db)
    try:
        return {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("customers", "customer_contacts", "zones", "partitions", "events", "event_notes",
                                                                     "event_media", "web_users", "groups", "receivers", "settings")}
    finally:
        con.close()


def groups(db: Path) -> dict:
    con = sqlite3.connect(db)
    try:
        return {k: json.loads(p or "[]") for k, p in con.execute("SELECT key, perms FROM groups")}
    finally:
        con.close()


class Centrale:
    def __init__(self, user: str, password: str):
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.call("POST", "/api/login", {"username": user, "password": password})

    def call(self, method: str, path: str, body=None):
        req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body else None,
                                     headers={"Content-Type": "application/json", "X-Requested-With": "siaip"})
        with self.op.open(req, timeout=20) as r:
            return json.loads(r.read() or b"null")


def main():
    phase, folder = sys.argv[1], Path(sys.argv[2])
    db, saved = folder / "demo.db", folder / "prima.json"
    if phase == "prima":
        c = counts(db)
        saved.write_text(json.dumps(c))
        print("Centrale con la versione pubblicata:", c)
        return

    before = json.loads(saved.read_text())
    lines = (folder / "credenziali-demo.txt").read_text(encoding="utf-8").splitlines()
    val = lambda k: next(l for l in lines if l.startswith(k + ":")).split(":", 1)[1].strip()  # noqa: E731
    c = Centrale(val("utente"), val("password"))
    fails = []

    after = counts(db)
    print("Dopo l'aggiornamento:", after)
    for k, n in before.items():
        if after[k] < n:
            fails.append(f"{k}: erano {n}, ora {after[k]}")

    g = groups(db)
    for key in ("admin", "supervisor", "operator"):
        if key in g and key != "admin" and "guards.manage" not in g[key]:
            fails.append(f"il gruppo {key} non ha ricevuto il permesso di gestire le guardie")
    if "guard" not in g or g["guard"] != ["guard"]:
        fails.append("manca il gruppo Guardie (solo permesso «guard»)")

    events = c.call("GET", "/api/events?limit=500")
    if len(events) < min(before["events"], 500):
        fails.append(f"la centrale mostra {len(events)} eventi su {before['events']}")
    for path, key in (("/api/guards", "guards"), ("/api/rounds", "rounds"), ("/api/runs?limit=10", "runs")):
        r = c.call("GET", path)
        if not isinstance(r, dict) or key not in r:
            fails.append(f"{path} non risponde come previsto")
    dash = c.call("GET", "/api/dashboard")
    if "today" not in dash:
        fails.append("il cruscotto non risponde")

    # un vecchio allarme si può ancora gestire: pattuglia senza app, arrivo, fine
    ev = next((e for e in events if not e.get("acked_at")), events[0])
    d = c.call("POST", f"/api/events/{ev['id']}/dispatch", {"patrol": "Pattuglia prova aggiornamento"})
    c.call("POST", f"/api/dispatches/{d['id']}/arrive")
    c.call("POST", f"/api/dispatches/{d['id']}/end", {"report": "prova"})
    det = c.call("GET", f"/api/events/{ev['id']}")
    if not any(x["id"] == d["id"] and x["ended_at"] for x in det.get("dispatches", [])):
        fails.append("l'intervento su un allarme vecchio non risulta concluso")

    if fails:
        raise SystemExit("AGGIORNAMENTO NON RIUSCITO:\n- " + "\n- ".join(fails))
    print("AGGIORNAMENTO RIUSCITO: dati conservati, permessi nuovi dati ai gruppi, funzioni nuove attive")


if __name__ == "__main__":
    main()
