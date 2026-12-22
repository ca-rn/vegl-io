"""Giro dell'app della sala sull'emulatore Android, contro la centrale demo: una schermata per ogni scheda.

Accede come operatore della demo, apre un allarme e la scelta della guardia, poi Guardie, Giri ronda,
Impianti (e la scheda di un impianto), Eventi e Sistema. Rifà lo stesso giro con lo schermo largo
(come un tablet o un PC). Le immagini servono a guardare le schermate prima di consegnare l'app.

Uso: python3 sala_schermate.py FILE.apk credenziali-demo.txt
"""
import re
import sys
import time

import guardie_prova_servizio as g

g.PKG = "com.carn.veglio"


def tab(name: str):
    # la scheda può avere il numero degli allarmi davanti al nome
    g.tap(g.wait_for(rf"(^|\n){name}(\n|$)", 30))
    time.sleep(3)


def scroll_down():
    w, h = map(int, re.findall(r"(\d+)x(\d+)", g.adb("shell", "wm", "size"))[-1])
    g.adb("shell", "input", "swipe", str(w // 2), str(h * 3 // 4), str(w // 2), str(h // 4), "400")
    time.sleep(2)


def find_scrolling(pattern: str, tries: int = 4) -> dict:
    # sul telefono l'impianto può essere più in basso nell'elenco: si scorre finché compare
    for _ in range(tries):
        try:
            return g.wait_for(pattern, 8)
        except SystemExit:
            scroll_down()
    return g.wait_for(pattern, 8)


def back():
    g.adb("shell", "input", "keyevent", "KEYCODE_BACK")
    time.sleep(2)


def tour(prefix: str, site: str, plant: str):
    def alarm():
        tab("Allarmi")
        g.shot(f"{prefix}-1-allarmi.png")
        g.tap(g.wait_for(re.escape(site), 30))
        g.wait_for(r"Manda una guardia|Manda un.altra", 30)
        time.sleep(2)
        g.shot(f"{prefix}-2-allarme.png")

    def choose():
        g.tap(g.wait_for(r"Manda una guardia|Manda un.altra", 30))
        g.wait_for(r"Chi mandi sul posto", 30)
        time.sleep(2)
        g.shot(f"{prefix}-3-scegli-guardia.png")
        g.hide_keyboard()
        back()
        scroll_down()
        g.shot(f"{prefix}-4-allarme-sotto.png")
        back()

    def guards():
        tab("Guardie")
        g.shot(f"{prefix}-5-guardie.png")
        g.tap(g.wait_for(r"(^|\n)Chat con ", 20))
        # il campo vuoto («Scrivi a …») non sempre si legge: si aspetta un testo che la chat mostra sempre
        g.wait_for(r"Nessun messaggio con |Letto dalla guardia|Arrivato", 20)
        time.sleep(3)
        g.shot(f"{prefix}-5b-chat-guardia.png")
        g.hide_keyboard()
        back()

    def rounds():
        tab("Guardie")
        g.tap(g.wait_for(r"^Giri ronda", 20))
        time.sleep(3)
        g.shot(f"{prefix}-6-giri.png")

    def plants():
        tab("Impianti")
        g.shot(f"{prefix}-7-impianti.png")
        g.tap(find_scrolling(re.escape(plant)))
        time.sleep(4)
        g.shot(f"{prefix}-8-impianto.png")
        back()

    def events():
        tab("Eventi")
        g.shot(f"{prefix}-9-eventi.png")

    def system():
        tab("Sistema")
        g.shot(f"{prefix}-10-sistema.png")
        scroll_down()
        g.shot(f"{prefix}-11-sistema-sotto.png")

    # una schermata che non si apre non ferma il giro: si prende nota e si va avanti
    for name, fn in (("allarme", alarm), ("scelta guardia", choose), ("guardie e chat", guards),
                     ("giri ronda", rounds), ("impianti", plants), ("eventi", events), ("sistema", system)):
        try:
            fn()
        except (SystemExit, Exception) as e:          # noqa: BLE001
            FAILED.append(f"{prefix} · {name}: {e}")
            g.shot(f"{prefix}-errore-{name.replace(' ', '-')}.png")
            back()
            # se il tasto indietro è uscito dall'app, la si riapre (resta collegata)
            g.adb("shell", "am", "start", "-n", f"{g.PKG}/.MainActivity")
            time.sleep(3)


FAILED: list[str] = []


def main():
    apk, cred_file = sys.argv[1], sys.argv[2]
    (op_user, op_pw), _ = g.creds(cred_file)
    c = g.Centrale(op_user, op_pw)
    pending = c.call("GET", "/api/events?unacked=1&limit=50")
    site = next(e["site"] for e in pending if e.get("site"))
    accounts = c.call("GET", "/api/accounts")
    accounts = accounts.get("accounts", accounts) if isinstance(accounts, dict) else accounts
    plant = next(a.get("name") or a["account"] for a in accounts if a.get("name") or a.get("account"))

    g.adb("wait-for-device")
    g.adb("shell", "settings", "put", "global", "hide_error_dialogs", "1")
    # niente notifiche a comparsa sopra le schermate (le schermate devono mostrare l'app)
    g.adb("shell", "settings", "put", "global", "heads_up_notifications_enabled", "0")
    print(g.adb("install", "-r", "-g", apk, timeout=300).strip())
    g.adb("reverse", "tcp:8099", "tcp:8099")
    # come se l'operatore avesse già detto sì a «lascia attiva l'app in secondo piano»
    g.adb("shell", "dumpsys", "deviceidle", "whitelist", "+" + g.PKG)
    g.adb("shell", "am", "start", "-W", "-n", f"{g.PKG}/.MainActivity")

    g.wait_for(r"^Accedi$", 60)
    g.shot("sala-0-accesso.png")
    for i, text in enumerate(("http://127.0.0.1:8099", op_user, op_pw)):
        fields = sorted([n for n in g.screen() if n["cls"].endswith("EditText")], key=lambda n: n["y"])
        assert len(fields) > i, f"campo di accesso n. {i + 1} non trovato"
        g.tap(fields[i])
        g.type_text(text)
        g.hide_keyboard()
    g.tap(g.wait_for(r"^Accedi$"))
    g.wait_for(r"(^|\n)Allarmi(\n|$)", 60)
    time.sleep(3)

    tour("telefono", site, plant)

    # schermo largo, come un tablet orizzontale o la finestra di un PC (1280×800)
    g.adb("shell", "wm", "size", "2560x1600")
    g.adb("shell", "wm", "density", "320")
    time.sleep(6)
    try:
        tour("largo", site, plant)
    finally:
        g.adb("shell", "wm", "size", "reset")
        g.adb("shell", "wm", "density", "reset")
    if FAILED:
        raise SystemExit("Schermate non riuscite:\n" + "\n".join(FAILED))
    print("SCHERMATE PRONTE")


if __name__ == "__main__":
    main()
