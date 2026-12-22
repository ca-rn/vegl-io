"""Prova vera dell'app guardie sull'emulatore Android, contro la centrale demo.

Accede con la guardia fuori servizio della demo, tocca «Inizia servizio», poi mette il telefono
«in tasca» (app in secondo piano e schermo spento) e muove il GPS dell'emulatore. Passa solo se la
centrale riceve posizioni NUOVE dopo almeno 60 secondi a schermo spento.

Uso: python3 guardie_prova_servizio.py FILE.apk credenziali-demo.txt
(centrale demo su 127.0.0.1:8099; il telefono la raggiunge con «adb reverse»)
"""
import http.cookiejar
import json
import re
import subprocess
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

PKG = "com.carn.veglio.guardie"
BASE = "http://127.0.0.1:8099"


def adb(*args, timeout=120) -> str:
    r = subprocess.run(["adb", *args], capture_output=True, text=True, timeout=timeout)
    return r.stdout


def shot(name: str):
    with open(name, "wb") as f:
        f.write(subprocess.run(["adb", "exec-out", "screencap", "-p"], capture_output=True, timeout=60).stdout)


def screen() -> list[dict]:
    """Elementi sullo schermo (testo, descrizione, tipo, centro)."""
    for _ in range(3):
        adb("shell", "uiautomator", "dump", "/sdcard/ui.xml")
        raw = adb("exec-out", "cat", "/sdcard/ui.xml")
        if "<hierarchy" in raw:
            break
        time.sleep(2)
    else:
        return []
    out = []
    for n in ET.fromstring(raw[raw.index("<hierarchy"):]).iter("node"):
        m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", n.get("bounds", ""))
        if not m:
            continue
        x1, y1, x2, y2 = map(int, m.groups())
        out.append({"text": n.get("text", ""), "desc": n.get("content-desc", ""), "hint": n.get("hint", ""),
                    "cls": n.get("class", ""), "x": (x1 + x2) // 2, "y": (y1 + y2) // 2})
    return out


def wait_for(pattern: str, timeout=60) -> dict:
    rx = re.compile(pattern, re.I)
    end = time.time() + timeout
    while time.time() < end:
        for n in screen():
            if rx.search(n["text"]) or rx.search(n["desc"]):
                return n
        time.sleep(2)
    shot("guardie-errore.png")
    raise SystemExit(f"Sullo schermo non compare «{pattern}»: vedi guardie-errore.png")


def tap(n: dict):
    adb("shell", "input", "tap", str(n["x"]), str(n["y"]))
    time.sleep(1)


def type_text(s: str):
    # «input text» non accetta un trattino iniziale né gli spazi: si mandano a parte
    for part in re.split(r"(-| )", s):
        if part == "-":
            adb("shell", "input", "keyevent", "KEYCODE_MINUS")
        elif part == " ":
            adb("shell", "input", "keyevent", "KEYCODE_SPACE")
        elif part:
            adb("shell", "input", "text", part)


class Centrale:
    def __init__(self, user: str, password: str):
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.call("POST", "/api/login", {"username": user, "password": password})

    def call(self, method: str, path: str, body=None):
        req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body else None,
                                     headers={"Content-Type": "application/json", "X-Requested-With": "siaip"})
        with self.op.open(req, timeout=20) as r:
            return json.loads(r.read() or b"null")

    def guard(self, username: str) -> dict:
        return next(g for g in self.call("GET", "/api/guards")["guards"] if g["username"] == username)


def creds(path: str):
    lines = open(path, encoding="utf-8").read().splitlines()
    val = lambda l: l.split(":", 1)[1].strip()  # noqa: E731
    op = (val(next(l for l in lines if l.startswith("utente:"))), val(next(l for l in lines if l.startswith("password:"))))
    rest = lines[next(i for i, l in enumerate(lines) if l.startswith("Guardie")) + 1:]
    users = [val(l) for l in rest if l.startswith("utente:")]
    pws = [val(l) for l in rest if l.startswith("password:")]
    return op, (users[-1], pws[-1])  # l'ultima guardia della demo è fuori servizio


def parse(t: str) -> datetime:
    return datetime.fromisoformat(t.replace("Z", "+00:00"))


def main():
    apk, cred_file = sys.argv[1], sys.argv[2]
    (op_user, op_pw), (g_user, g_pw) = creds(cred_file)
    c = Centrale(op_user, op_pw)
    before = c.guard(g_user)
    assert not before["shift"], "la guardia della prova deve essere fuori servizio"

    adb("wait-for-device")
    print(adb("install", "-r", "-g", apk, timeout=300).strip())
    adb("reverse", "tcp:8099", "tcp:8099")
    adb("shell", "cmd", "location", "set-location-enabled", "true")
    # come se la guardia avesse già detto sì a «lascia attiva l'app in secondo piano»
    adb("shell", "dumpsys", "deviceidle", "whitelist", "+" + PKG)
    lat, lon = 44.0700, 12.5600
    adb("emu", "geo", "fix", str(lon), str(lat))
    adb("shell", "am", "start", "-W", "-n", f"{PKG}/.MainActivity")

    # accesso
    wait_for(r"^Accedi$")
    fields = sorted([n for n in screen() if n["cls"].endswith("EditText")], key=lambda n: n["y"])
    assert len(fields) >= 3, f"campi di accesso trovati: {len(fields)}"
    for f, text in zip(fields[:3], ("http://127.0.0.1:8099", g_user, g_pw)):
        tap(f)
        type_text(text)
    adb("shell", "input", "keyevent", "KEYCODE_BACK")  # chiude la tastiera
    tap(wait_for(r"^Accedi$"))

    # inizio servizio
    tap(wait_for(r"Inizia servizio", 60))
    wait_for(r"Fine servizio", 60)
    time.sleep(5)
    shot("guardie-in-servizio.png")
    s = c.guard(g_user)
    assert s["shift"], "la centrale non vede la guardia in servizio"
    print("In servizio dalle", s["shift"]["started_at"])

    # in tasca: app in secondo piano, schermo spento
    adb("shell", "input", "keyevent", "KEYCODE_HOME")
    adb("shell", "input", "keyevent", "KEYCODE_SLEEP")
    off = datetime.now(timezone.utc)
    print("Schermo spento alle", off.isoformat(timespec="seconds"))
    seen = []
    end = time.time() + 180
    while time.time() < end:
        lat += 0.0004
        adb("emu", "geo", "fix", str(lon), f"{lat:.6f}")
        time.sleep(10)
        p = c.guard(g_user).get("position")
        if p and parse(p["at"]) > off and (not seen or seen[-1]["at"] != p["at"]):
            seen.append(p)
            print("Posizione arrivata:", p["at"], p["lat"], p["lon"], "batteria", p.get("battery"))
        if seen and (parse(seen[-1]["at"]) - off).total_seconds() >= 60 and len(seen) >= 2:
            break
    adb("shell", "input", "keyevent", "KEYCODE_WAKEUP")
    notif = [l.strip() for l in adb("shell", "dumpsys", "notification", "--noredact").splitlines() if PKG in l][:3]
    print("Notifiche dell'app:", *notif, sep="\n  ")
    if not seen or (parse(seen[-1]["at"]) - off).total_seconds() < 60:
        raise SystemExit("A schermo spento la centrale non ha ricevuto posizioni dopo 60 secondi")
    print(f"OK: {len(seen)} posizioni nuove a schermo spento, l'ultima "
          f"{int((parse(seen[-1]['at']) - off).total_seconds())} s dopo lo spegnimento")


if __name__ == "__main__":
    main()
