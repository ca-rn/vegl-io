#!/usr/bin/env python3
"""
Centrale DIMOSTRATIVA con dati finti: per provare la pagina, fare screenshot o presentare il prodotto.
Non tocca la centrale vera: usa una cartella e porte sue (web 8099, SIA 11001, email 2525, solo 127.0.0.1).

  python3 tools/demo.py /tmp/veglio-demo        # crea la cartella, riempie i dati e avvia
  poi apri http://127.0.0.1:8099  (utente "demo", password nel file credenziali-demo.txt della cartella)
"""
import asyncio
import secrets
import smtplib
import socket
import struct
import subprocess
import sys
import time
import zlib
from email.message import EmailMessage
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from siaip import auth, dc09  # noqa: E402
from siaip.store import Store  # noqa: E402

WEB, SIA, MAIL = 8099, 11001, 2525

CUSTOMERS = [
    {"account": "1001", "name": "Villa Rossi", "address": "Via dei Mille 12", "city": "Rimini", "phone": "0541 000111",
     "keyword": "girasole", "procedure": "1. Chiamare i contatti in ordine\n2. Se nessuno risponde: inviare la pattuglia",
     "notes": "Cane in giardino. Chiavi dal vicino al civico 14.", "supervision_timeout": 0,
     "partitions": [{"number": "1", "name": "Casa"}, {"number": "2", "name": "Garage"}],
     "zones": [{"number": "1", "name": "Porta ingresso", "type": "Contatto", "area": "1"},
               {"number": "2", "name": "Volumetrico soggiorno", "type": "Volumetrico", "area": "1"},
               {"number": "3", "name": "Telecamera giardino", "type": "Video", "area": "1"},
               {"number": "4", "name": "Basculante garage", "type": "Contatto", "area": "2"}],
     "users": [{"number": "1", "name": "Mario Rossi"}, {"number": "2", "name": "Anna Rossi"}],
     "contact_list": [{"name": "Mario Rossi", "role": "Titolare", "phone": "333 0000001"},
                      {"name": "Anna Rossi", "role": "Moglie", "phone": "333 0000002"},
                      {"name": "Vicino (Bianchi)", "role": "Chiavi", "phone": "333 0000003"}]},
    {"account": "1002", "name": "Ferramenta Bianchi", "address": "Corso d'Augusto 80", "city": "Rimini",
     "schedule": "08:30-19:30|08:30-19:30|08:30-19:30|08:30-19:30|08:30-19:30|08:30-12:30|",
     "zones": [{"number": "1", "name": "Vetrina"}, {"number": "2", "name": "Magazzino"}, {"number": "5", "name": "Fumo"}],
     "contact_list": [{"name": "Luca Bianchi", "role": "Titolare", "phone": "333 0000010"}]},
    {"account": "1003", "name": "Studio Verdi", "address": "Via Roma 3", "city": "Riccione",
     "zones": [{"number": "1", "name": "Ingresso"}, {"number": "2", "name": "Ufficio"}],
     "contact_list": [{"name": "Giulia Verdi", "role": "Titolare", "phone": "333 0000020"}]},
    {"account": "1004", "name": "Capannone Neri", "address": "Via dell'Industria 40", "city": "Santarcangelo",
     "supervision_timeout": 3600,
     "zones": [{"number": "1", "name": "Portone carico"}, {"number": "2", "name": "Perimetrale nord"},
               {"number": "3", "name": "Barriera est"}],
     "contact_list": [{"name": "Paolo Neri", "role": "Titolare", "phone": "333 0000030"}]},
    {"account": "1005", "name": "Bar Centrale", "address": "Piazza Cavour 1", "city": "Rimini",
     "zones": [{"number": "1", "name": "Ingresso"}],
     "contact_list": [{"name": "Sara Gialli", "role": "Gestore", "phone": "333 0000040"}]},
]

# (account, dati SIA) in ordine di arrivo
SIA_EVENTS = [
    ("1001", "Nri1/CL01"), ("1002", "Nri1/OP01"), ("1003", "Nri1/CL02"), ("1005", "Nri1/OP01"),
    ("1004", "Nri1/CL01"), ("1003", "Nri1/AT"), ("1003", "Nri1/AR"), ("1002", "Nri1/YT"),
    ("1004", "Nri1/BA02"), ("1004", "Nri1/BR02"), ("1001", "Nri2/BA04"), ("1002", "Nri1/FA05"),
    ("1005", "Nri1/TA01"), ("1001", "Nri1/BA01"),
]


# guardie con l'app e giri ronda (nomi e posizioni inventati, intorno a Rimini)
GUARDS = [("guardia.fabbri", "Marco Fabbri"), ("guardia.conti", "Elena Conti"), ("guardia.serra", "Davide Serra")]
ROUNDS = [
    {"name": "Giro notte zona industriale", "account": "1004", "every_minutes": 120, "max_minutes": 40,
     "from_time": "22:00", "to_time": "06:00", "notes": "Controllare anche il retro del capannone",
     "points": [{"name": "Cancello carraio", "lat": 44.0712, "lon": 12.4561},
                {"name": "Portone carico", "lat": 44.0716, "lon": 12.4570},
                {"name": "Perimetrale nord", "lat": 44.0721, "lon": 12.4566},
                {"name": "Barriera est", "lat": 44.0714, "lon": 12.4579}]},
    {"name": "Giro centro storico", "every_minutes": 60,
     "points": [{"name": "Ferramenta Bianchi, vetrina"}, {"name": "Bar Centrale, ingresso"}, {"name": "Studio Verdi, portone"}]},
]


def demo_guards(st: Store) -> list[tuple[str, str]]:
    """Riempie la demo: una guardia libera in servizio, una in giro ronda, una fuori servizio."""
    from datetime import datetime, timedelta, timezone

    def ago(minutes: float) -> str:
        return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat(timespec="seconds")

    creds, ids = [], []
    for user, name in GUARDS:
        pw = secrets.token_urlsafe(12)
        ids.append(st.create_user(user, auth.hash_password(pw), "guard", name))
        creds.append((user, pw))
    rids = [st.save_round(r) for r in ROUNDS]
    users = {u["id"]: u for u in st.guard_users()}
    free, busy = users[ids[0]], users[ids[1]]
    # guardia libera: in servizio da un'ora, posizione ogni 30 secondi negli ultimi minuti
    s1 = st.shift_start(free["id"], "Demo", ago(60))
    st.add_positions(free["id"], [{"at": ago(m / 2), "lat": 44.0598 + m * 0.0002, "lon": 12.5683 - m * 0.0001,
                                   "acc": 12} for m in range(10, 0, -1)])
    # chat con la sala: un messaggio della guardia ancora da leggere
    gname = free.get("full_name") or free["username"]
    sala = st.get_user(username="demo")
    st.chat_add(free["id"], True, "Inizio il turno, faccio il giro della zona industriale.", free["id"], gname,
                at=ago(55))
    st.chat_add(free["id"], False, "Ricevuto, buon lavoro. Avvisaci se trovi qualcosa di strano.",
                sala["id"] if sala else None, "Sala operativa", at=ago(54))
    st.chat_read(free["id"], by_guard=True)
    st.chat_add(free["id"], True, "Cancello del magazzino in Via dell'Industria aperto, nessuno in giro. Lo richiudo.",
                free["id"], gname, at=ago(3))
    # giro di mezz'ora fa, completato
    r1 = st.get_round(rids[1])
    old, _ = st.run_start(r1, free, s1["id"], at=ago(50))
    for i, p in enumerate(r1["points"]):
        st.run_scan(old, p, f"demo-{p['id']}", ago(48 - i * 6), None, None, None)
    st.run_end(old["id"], "Tutto regolare", ago(30))
    # guardia in giro ronda: 2 punti su 4 già letti
    s2 = st.shift_start(busy["id"], "Demo", ago(90))
    st.add_positions(busy["id"], [{"at": ago(1), "lat": 44.0716, "lon": 12.4570, "acc": 8}])
    r0 = st.get_round(rids[0])
    run, _ = st.run_start(r0, busy, s2["id"], at=ago(12))
    for i, p in enumerate(r0["points"][:2]):
        st.run_scan(run, p, f"demo-run-{p['id']}", ago(10 - i * 4), p["lat"], p["lon"], 8)
    return creds


def png(w: int, h: int, seed: int) -> bytes:
    """Immagine finta 'da telecamera': cielo, prato e una sagoma, senza librerie esterne."""
    rows = []
    for y in range(h):
        row = bytearray([0])
        for x in range(w):
            if y < h * 0.45:
                c = (90 + y // 4, 120 + y // 5, 160 + y // 6)
            else:
                g = 70 + ((x * 7 + y * 3 + seed * 13) % 23)
                c = (40, g, 45)
            cx, cy = w * (0.3 + 0.15 * (seed % 3)), h * 0.55
            if abs(x - cx) < w * 0.03 and cy - h * 0.2 < y < cy + h * 0.15:
                c = (25, 25, 30)                                     # sagoma
            if y < 18 or (x < 150 and y < 30):
                c = (0, 0, 0)                                        # barra data/ora
            row += bytes(c)
        rows.append(bytes(row))
    raw = zlib.compress(b"".join(rows), 6)

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", raw) + chunk(b"IEND", b""))


def wait_port(port: int, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        try:
            socket.create_connection(("127.0.0.1", port), 1).close()
            return
        except OSError:
            time.sleep(0.3)
    raise SystemExit(f"la porta {port} non risponde")


def send_sia(seq: int, account: str, data: str):
    s = socket.create_connection(("127.0.0.1", SIA), timeout=5)
    s.sendall(dc09.build_frame("SIA-DCS", seq, account, data))
    s.recv(4096)
    s.close()


def main():
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else "veglio-demo").resolve()
    folder.mkdir(parents=True, exist_ok=True)
    db = folder / "demo.db"
    fresh = not db.exists()
    (folder / "config.toml").write_text(
        f'[receiver]\nmode = "integrato"\nhost = "127.0.0.1"\nport = {SIA}\nudp = false\n'
        f'[web]\nhost = "127.0.0.1"\nport = {WEB}\n'
        f'[storage]\ndb = "{db.as_posix()}"\n'
        f'[smtp]\nenabled = true\nhost = "127.0.0.1"\nports = [{MAIL}]\ntls_ports = []\nhostname = "demo.local"\n')
    smtp_pw = {}
    if fresh:
        st = Store(str(db))
        st.set_settings({"mfa_privileged": False, "geocoder_url": ""})   # demo: si entra senza app di autenticazione
        pw = secrets.token_urlsafe(12)
        st.create_user("demo", auth.hash_password(pw), "admin", "Operatore demo")
        cred = f"utente: demo\npassword: {pw}\n"
        for c in CUSTOMERS:
            cid = st.save_customer(c)
            if c["account"] in ("1001", "1004"):
                smtp_pw[c["account"]] = secrets.token_urlsafe(10)
                st.set_smtp_login(cid, auth.hash_password(smtp_pw[c["account"]]), "demo")
        cred += "\nGuardie (app Vegl-IO Guardie):\n" + "".join(f"utente: {u}\npassword: {p}\n" for u, p in demo_guards(st))
        (folder / "credenziali-demo.txt").write_text(cred)
        st.close()

    proc = subprocess.Popen([sys.executable, "-m", "siaip.server", "-c", str(folder / "config.toml")],
                            cwd=str(Path(__file__).resolve().parent.parent))
    try:
        wait_port(WEB)
        wait_port(SIA)
        if fresh:
            for i, (acc, data) in enumerate(SIA_EVENTS, 1):
                send_sia(i, acc, data)
                time.sleep(0.25)
            mails = [("1004", "Line Crossing Detection - Camera 03", 2),
                     ("1001", "Motion Detection Alarm on Channel 3", 3)]
            for acc, subject, n in mails:
                m = EmailMessage()
                m["From"], m["To"], m["Subject"] = "nvr@impianto.example", "allarmi@demo.local", subject
                m.set_content(f"{subject}\nDevice: NVR\nTime: {time.strftime('%d/%m/%Y %H:%M:%S')}")
                for k in range(n):
                    m.add_attachment(png(640, 360, k + len(acc)), maintype="image", subtype="png",
                                     filename=f"CH03_{k + 1}.png")
                with smtplib.SMTP("127.0.0.1", MAIL, timeout=10) as s:
                    s.login(acc, smtp_pw[acc])
                    s.send_message(m)
                time.sleep(0.3)
        print(f"DEMO PRONTA: http://127.0.0.1:{WEB}  (credenziali in {folder / 'credenziali-demo.txt'})", flush=True)
        proc.wait()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
