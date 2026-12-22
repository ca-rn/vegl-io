#!/usr/bin/env python3
"""
Prova della pagina web in un browser vero (Chromium senza schermo), sulla centrale dimostrativa.

  python3 tools/demo.py /tmp/veglio-demo &          # la centrale dimostrativa
  python3 tools/prova_pagina.py /tmp/veglio-demo foto/

Entra, apre le schede principali, la sezione Guardie, un giro ronda e un allarme, manda l'intervento
a una guardia e salva le schermate in foto/. Esce con errore se la pagina ha errori JavaScript.
Serve:  pip install playwright && python -m playwright install --with-deps chromium
"""
import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8099"
HDR = {"X-Requested-With": "siaip", "Content-Type": "application/json"}


def main(folder: str, out: str) -> int:
    cred = (Path(folder) / "credenziali-demo.txt").read_text()
    pw = re.search(r"utente: demo\npassword: (\S+)", cred).group(1)
    shots = Path(out)
    shots.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []

    with sync_playwright() as p:
        browser = p.chromium.launch()

        def session(**kw):
            ctx = browser.new_context(locale="it-IT", timezone_id="Europe/Rome", **kw)
            r = ctx.request.post(BASE + "/api/login", data={"username": "demo", "password": pw}, headers=HDR)
            assert r.ok, f"accesso non riuscito: {r.status}"
            page = ctx.new_page()
            page.on("pageerror", lambda e: errors.append(f"errore nella pagina: {e}"))
            page.on("console", lambda m: m.type == "error" and errors.append(f"console: {m.text}"))
            return ctx, page

        def step(page, name: str):
            page.wait_for_timeout(600)
            page.screenshot(path=str(shots / f"{name}.png"))
            print("schermata", name, flush=True)

        ctx, page = session(viewport={"width": 1440, "height": 900})
        page.goto(BASE + "/")
        page.wait_for_selector("#view-home.active")
        step(page, "1-cruscotto")

        # sezione Guardie: elenco, giri, storico
        page.click('.tab[data-view="guards"]')
        page.wait_for_selector("#guardList .guard")
        page.wait_for_selector("#roundList .rnd")
        assert page.locator("#guardList .guard").count() == 3, "attese 3 guardie"
        assert page.locator("#runTable tbody tr").count() >= 2, "attesi i giri fatti"
        step(page, "2-guardie")

        # giro ronda aperto per la modifica
        page.locator("#roundList .rnd").first.click()
        page.wait_for_selector("#roundEditor:not(.hidden)")
        assert page.locator("#pointRows tr").count() >= 3
        step(page, "3-giro")
        page.click("#roundCancel")

        # nuovo giro: si salva e riapre con il bottone per stampare i QR
        page.click("#roundNew")
        page.fill('#roundForm [name="name"]', "Giro di prova")
        page.fill('#pointRows tr:first-child [data-f="name"]', "Ingresso")
        page.click("#pointAdd")
        page.fill('#pointRows tr:nth-child(2) [data-f="name"]', "Uscita di sicurezza")
        page.fill('#roundForm [name="from_time"]', "21:00")
        page.fill('#roundForm [name="to_time"]', "05:00")
        page.click('#roundForm button[type="submit"]')
        page.wait_for_selector("#roundPrint:not(.hidden)")
        # foglio dei QR come esce in stampa (la stampa vera si salta)
        page.evaluate("() => { window.print = () => {}; }")
        page.click("#roundPrint")
        page.wait_for_selector("body.print-qr #printQr .qr-card img", state="attached")
        page.emulate_media(media="print")
        step(page, "3b-stampa-qr")
        page.emulate_media(media="screen")
        page.evaluate("() => document.body.classList.remove('print-qr')")
        qr = ctx.request.get(BASE + "/api/rounds/3/qr", headers=HDR).json()
        assert len(qr["points"]) == 2 and qr["points"][0]["qr"].startswith("data:image/svg"), "QR dei punti mancanti"
        page.click("#roundCancel")

        # allarme aperto: scelta della guardia e invio sul telefono
        page.click('.tab[data-view="pending"]')
        page.wait_for_selector("#pendingList .ev, #pendingList li")
        page.evaluate("() => openIncident(sortedPending().find((e) => ATTENTION.has(e.category)).id)")
        page.wait_for_selector("#guardPick:not(.hidden) .gp")
        step(page, "4-allarme-scelta-guardia")
        page.locator("#guardPick .gp-free").first.click()
        page.wait_for_selector("#incDispatches .dsp")
        page.wait_for_function("() => document.querySelector('#incDispatches').textContent.includes('non ha ancora accettato')")
        step(page, "5-intervento-mandato")
        # rapporto al cliente: la bozza si prepara dal server
        page.wait_for_selector("#incReportBox:not(.hidden) #repOpen")
        page.click("#repOpen")
        page.wait_for_function("() => document.querySelector('#repText').value.length > 40")
        assert "Rapporto" in page.input_value("#repSubject"), "oggetto del rapporto mancante"
        assert "Intervento della guardia" in page.input_value("#repText"), "bozza del rapporto senza intervento"
        ctx.close()

        # telefono: la sezione Guardie su schermo stretto
        ctx, page = session(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
        page.goto(BASE + "/")
        page.wait_for_selector("#view-home.active")
        page.evaluate("() => showView('guards')")
        page.wait_for_selector("#guardList .guard")
        step(page, "6-guardie-telefono")
        ctx.close()
        browser.close()

    for e in errors:
        print("ERRORE", e)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
