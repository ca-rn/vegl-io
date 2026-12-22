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
        nodes = screen()
        # finestre «… non risponde» dell'emulatore (non dell'app): si sceglie di aspettare
        if any(re.search(r"isn.t responding|non risponde", n["text"], re.I) for n in nodes):
            w = next((n for n in nodes if re.fullmatch(r"Wait|Attendi", n["text"], re.I)), None)
            if w:
                tap(w)
                continue
        for n in nodes:
            if rx.search(n["text"]) or rx.search(n["desc"]) or rx.search(n.get("hint", "")):
                return n
        time.sleep(2)
    shot("guardie-errore.png")
    raise SystemExit(f"Sullo schermo non compare «{pattern}»: vedi guardie-errore.png")


def tap(n: dict):
    adb("shell", "input", "tap", str(n["x"]), str(n["y"]))
    time.sleep(1)


def hide_keyboard():
    if "mInputShown=true" in adb("shell", "dumpsys", "input_method"):
        adb("shell", "input", "keyevent", "KEYCODE_BACK")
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


def wake():
    adb("shell", "input", "keyevent", "KEYCODE_WAKEUP")
    adb("shell", "wm", "dismiss-keyguard")
    time.sleep(2)


def app_notifications(channel: str) -> list[str]:
    return [l.strip()[:160] for l in adb("shell", "dumpsys", "notification", "--noredact").splitlines()
            if PKG in l and f"channel={channel}" in l]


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


class Gps:
    """Muove il GPS dell'emulatore e guarda le posizioni che arrivano alla centrale."""

    def __init__(self, c: Centrale, user: str):
        self.c, self.user, self.lat, self.lon = c, user, 44.0700, 12.5600

    def move(self):
        self.lat += 0.0004
        adb("emu", "geo", "fix", str(self.lon), f"{self.lat:.6f}")

    def new_after(self, since: datetime, seconds: int, timeout=180) -> list[dict]:
        """Posizioni arrivate dopo [since]; si ferma quando ce n'è una almeno [seconds] secondi dopo."""
        seen, end = [], time.time() + timeout
        while time.time() < end:
            self.move()
            time.sleep(10)
            p = self.c.guard(self.user).get("position")
            if p and parse(p["at"]) > since and (not seen or seen[-1]["at"] != p["at"]):
                seen.append(p)
                print("  posizione:", p["at"], p["lat"], p["lon"], "batteria", p.get("battery"))
            if seen and (parse(seen[-1]["at"]) - since).total_seconds() >= seconds:
                break
        return seen


def main():
    apk, cred_file = sys.argv[1], sys.argv[2]
    (op_user, op_pw), (g_user, g_pw) = creds(cred_file)
    c = Centrale(op_user, op_pw)
    before = c.guard(g_user)
    assert not before["shift"], "la guardia della prova deve essere fuori servizio"
    gps = Gps(c, g_user)
    failures = []

    adb("wait-for-device")
    adb("shell", "settings", "put", "global", "hide_error_dialogs", "1")
    print(adb("install", "-r", "-g", apk, timeout=300).strip())
    adb("reverse", "tcp:8099", "tcp:8099")
    adb("shell", "cmd", "location", "set-location-enabled", "true")
    # come se la guardia avesse già detto sì a «lascia attiva l'app in secondo piano»
    adb("shell", "dumpsys", "deviceidle", "whitelist", "+" + PKG)
    gps.move()
    adb("shell", "am", "start", "-W", "-n", f"{PKG}/.MainActivity")

    # ---- accesso (i campi si rileggono a ogni passo: la tastiera sposta tutto)
    wait_for(r"^Accedi$")
    for i, text in enumerate(("http://127.0.0.1:8099", g_user, g_pw)):
        fields = sorted([n for n in screen() if n["cls"].endswith("EditText")], key=lambda n: n["y"])
        assert len(fields) > i, f"campo di accesso n. {i + 1} non trovato"
        tap(fields[i])
        type_text(text)
        hide_keyboard()
    tap(wait_for(r"^Accedi$"))

    # ---- inizio servizio
    tap(wait_for(r"Inizia servizio", 60))
    wait_for(r"Fine servizio", 60)
    time.sleep(5)
    shot("guardie-1-in-servizio.png")
    s = c.guard(g_user)
    assert s["shift"], "la centrale non vede la guardia in servizio"
    print("In servizio dalle", s["shift"]["started_at"])

    # ---- in tasca: app in secondo piano, schermo spento
    adb("shell", "input", "keyevent", "KEYCODE_HOME")
    adb("shell", "input", "keyevent", "KEYCODE_SLEEP")
    off = datetime.now(timezone.utc)
    print("Schermo spento alle", off.isoformat(timespec="seconds"))
    seen = gps.new_after(off, 60)
    if not seen or (parse(seen[-1]["at"]) - off).total_seconds() < 60:
        failures.append("a schermo spento la centrale non riceve posizioni dopo 60 secondi")
    else:
        print(f"OK posizioni a schermo spento: {len(seen)}")

    # ---- intervento mandato dalla centrale con lo schermo ancora spento: deve suonare
    events = c.call("GET", "/api/events?unacked=1&limit=50")
    ev = next((e for e in events if e["category"] in ("alarm", "panic", "fire", "tamper")), events[0])
    disp = c.call("POST", f"/api/events/{ev['id']}/dispatch", {"guard_id": s["id"]})
    print("Intervento mandato:", disp["site"])
    end, notif = time.time() + 60, []
    while time.time() < end and not notif:
        time.sleep(5)
        notif = app_notifications("interventi")
    if notif:
        print("OK notifica dell'intervento a schermo spento:", notif[0])
    else:
        failures.append("a schermo spento non arriva la notifica dell'intervento")
    wake()
    shot("guardie-2-notifica.png")

    # ---- scheda dell'intervento: accetta
    adb("shell", "am", "start", "-n", f"{PKG}/.MainActivity")
    tap(wait_for(r"Da accettare", 30))   # la riga dell'intervento nella schermata principale
    wait_for(r"Accetta l.intervento", 30)
    shot("guardie-3-intervento.png")
    tap(wait_for(r"Accetta l.intervento"))
    wait_for(r"Sono arrivato", 30)
    time.sleep(8)
    job = next((j for j in c.call("GET", "/api/guards")["guards"] if j["username"] == g_user), {}).get("jobs", [])
    if any(j.get("accepted_at") for j in job):
        print("OK la centrale vede l'intervento accettato")
    else:
        failures.append("la centrale non vede l'intervento accettato")
    adb("shell", "input", "keyevent", "KEYCODE_BACK")

    # ---- giro ronda
    tap(wait_for(r"^Inizia$", 30))
    wait_for(r"Leggi il QR", 30)
    time.sleep(3)
    shot("guardie-4-giro.png")
    adb("shell", "input", "keyevent", "KEYCODE_BACK")
    time.sleep(2)
    shot("guardie-5-home.png")

    # ---- app tolta dalle recenti: il servizio deve continuare
    adb("shell", "input", "keyevent", "KEYCODE_HOME")
    adb("shell", "input", "keyevent", "KEYCODE_APP_SWITCH")
    time.sleep(3)
    w, h = map(int, re.findall(r"(\d+)x(\d+)", adb("shell", "wm", "size"))[-1])
    adb("shell", "input", "swipe", str(w // 2), str(h // 2), str(w // 2), str(h // 20), "250")
    time.sleep(3)
    adb("shell", "input", "keyevent", "KEYCODE_HOME")
    gone = PKG not in adb("shell", "dumpsys", "activity", "recents")
    print("App tolta dalle recenti:", "sì" if gone else "no (lo scorrimento non ha funzionato)")
    adb("shell", "input", "keyevent", "KEYCODE_SLEEP")
    swiped = datetime.now(timezone.utc)
    seen = gps.new_after(swiped, 45, timeout=150)
    if gone and not seen:
        failures.append("tolta l'app dalle recenti, la centrale non riceve più posizioni")
    elif gone:
        print(f"OK posizioni dopo aver tolto l'app dalle recenti: {len(seen)}")
    else:
        print("NON PROVATO: l'app non è uscita dalle recenti, da provare su un telefono vero"
              f" (intanto le posizioni continuano: {len(seen)})")
    wake()

    if failures:
        raise SystemExit("PROVA NON RIUSCITA:\n- " + "\n- ".join(failures))
    print("PROVA RIUSCITA")


if __name__ == "__main__":
    main()
