"""
Demo online di Vegl-IO per GitHub Pages: la pagina vera, con i dati di una centrale dimostrativa.

1. avvia la centrale dimostrativa:      python3 tools/demo.py /tmp/veglio-demo
2. registra le sue risposte:            python3 tools/pages_demo.py record http://127.0.0.1:8099 demo PASSWORD snapshot.json
3. costruisci la demo statica:          python3 tools/pages_demo.py build snapshot.json docs

La cartella docs/ si pubblica con GitHub Pages (Settings -> Pages -> branch main, cartella /docs).
Nella demo gli allarmi si possono prendere in carico e chiudere; ogni tanto ne arriva uno nuovo.
Niente viene salvato: ricaricando la pagina si riparte da capo.
"""
from __future__ import annotations

import base64
import http.cookiejar
import json
import re
import shutil
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "siaip" / "static"


# ---------------------------------------------------------------------------------------- registrazione
def record(base: str, user: str, password: str, out: str) -> None:
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    hdr = {"X-Requested-With": "siaip", "Content-Type": "application/json"}

    def get(path: str):
        with op.open(urllib.request.Request(base + path, headers=hdr), timeout=20) as r:
            return json.loads(r.read())

    def raw(path: str) -> tuple[bytes, str]:
        with op.open(urllib.request.Request(base + path, headers=hdr), timeout=20) as r:
            return r.read(), r.headers.get_content_type()

    req = urllib.request.Request(base + "/api/login", method="POST", headers=hdr,
                                 data=json.dumps({"username": user, "password": password}).encode())
    op.open(req, timeout=20).close()

    snap: dict = {"recorded_at": datetime.now(timezone.utc).isoformat(), "get": {}}
    g = snap["get"]
    for p in ["/api/me", "/api/meta", "/api/brand", "/api/dashboard", "/api/stats/days", "/api/accounts",
              "/api/customers", "/api/users", "/api/settings", "/api/audit?limit=500", "/api/backups",
              "/api/receivers", "/api/monitors", "/api/smtp", "/api/synoptic", "/api/journal",
              "/api/security/compliance", "/api/security/incidents", "/api/security/access",
              "/api/guards", "/api/rounds", "/api/runs?limit=60"]:
        try:
            g[p.split("?")[0]] = get(p)
        except Exception as e:                       # noqa: BLE001 - alcune voci possono mancare
            print("salto", p, e)
    for gd in g.get("/api/guards", {}).get("guards", []):
        try:
            g[f"/api/guards/{gd['id']}/chat"] = get(f"/api/guards/{gd['id']}/chat")
        except Exception as e:                       # noqa: BLE001
            print("salto la chat", gd["id"], e)
    g["/api/report"] = get("/api/report?days=30")
    events = get("/api/events?limit=200")
    g["/api/events"] = events
    g["/api/events?unacked=1"] = get("/api/events?unacked=1&limit=500")
    details, media = {}, {}
    for e in events:
        d = get(f"/api/events/{e['id']}")
        for m in d.get("media", []):
            if m["url"] not in media:
                data, ctype = raw(m["url"])
                media[m["url"]] = f"data:{ctype};base64,{base64.b64encode(data).decode()}"
            m["url"] = media[m["url"]]
        details[str(e["id"])] = d
    snap["events"] = details
    snap["customers"] = {str(c["id"]): get(f"/api/customers/{c['id']}") for c in g["/api/customers"]["customers"]}
    # in una demo pubblica non devono comparire chiavi o password, nemmeno quelle finte della centrale di prova
    def scrub(v):
        if isinstance(v, dict):
            return {k: ("" if re.search(r"(^|_)key$|pass|secret|token|vapid|folder|hash", k, re.I) and isinstance(val, str) else scrub(val))
                    for k, val in v.items()}
        if isinstance(v, list):
            return [scrub(x) for x in v]
        return v
    # nel registro restano solo le azioni dell'utente della demo (niente tentativi d'accesso con altri nomi)
    g["/api/audit"] = [a for a in g.get("/api/audit", []) if a.get("user") in (user, "sistema", "")
                       and a.get("action") != "login_fallito"]
    snap["get"] = scrub(g)
    snap["customers"] = scrub(snap["customers"])
    Path(out).write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")
    print(f"registrati {len(g)} indirizzi, {len(details)} eventi, {len(media)} foto -> {out}")


# ---------------------------------------------------------------------------------------- costruzione
BANNER = ('<div id="demoBar" style="position:fixed;z-index:50;left:50%;transform:translateX(-50%);bottom:12px;'
          'background:#6cc9e0;color:#06222b;font:600 13px/1.3 system-ui,sans-serif;padding:8px 14px;border-radius:8px;'
          'box-shadow:0 6px 20px rgba(0,0,0,.4);max-width:94vw;text-align:center">'
          'Demo di Vegl-IO con dati finti: prova a prendere in carico e chiudere gli allarmi. '
          '<a href="https://github.com/ca-rn/vegl-io" style="color:inherit">Installa Vegl-IO</a></div>'
          '<style>html.foto #demoBar { display: none; } @media (max-width: 760px) { #demoBar { bottom: calc(84px + env(safe-area-inset-bottom)) !important; } }</style>')


def build(snapshot: str, outdir: str) -> None:
    out = Path(outdir)
    if (out / "static").exists():          # docs/img (le immagini del README) resta com'è
        shutil.rmtree(out / "static")
    (out / "static").mkdir(parents=True)
    for f in STATIC.iterdir():
        if f.suffix in (".css", ".png", ".svg"):
            shutil.copy2(f, out / "static" / f.name)
    shutil.copy2(Path(__file__).with_name("pages_mock.js"), out / "static" / "demo-mock.js")
    (out / "static" / "demo-data.js").write_text(
        "window.VEGLIO_DEMO = " + Path(snapshot).read_text(encoding="utf-8") + ";\n", encoding="utf-8")

    def fix_js(src: str) -> str:
        src = src.replace('location.href = "/login"', 'location.href = "./"')
        src = src.replace('"serviceWorker" in navigator', "false")     # niente notifiche push nella demo
        src = re.sub(r'(["`])/sinottico', r'\1sinottico.html', src)
        return src

    for name in ("app.js", "sinottico.js"):
        (out / "static" / name).write_text(fix_js((STATIC / name).read_text(encoding="utf-8")), encoding="utf-8")

    mock = '<script src="static/demo-data.js"></script>\n<script src="static/demo-mock.js"></script>\n'
    for src, dst in (("index.html", "index.html"), ("sinottico.html", "sinottico.html")):
        html = (STATIC / src).read_text(encoding="utf-8")
        html = html.replace('href="/static/', 'href="static/').replace('src="/static/', 'src="static/')
        html = re.sub(r'<link rel="manifest"[^>]*>\n?', "", html)
        html = re.sub(r'href="/sinottico"', 'href="sinottico.html"', html)
        html = html.replace('<script src="static/', mock + '<script src="static/', 1)
        if src == "index.html":
            html = html.replace("</body>", BANNER + "\n</body>")
        (out / dst).write_text(html, encoding="utf-8")
    (out / ".nojekyll").write_text("", encoding="utf-8")
    print("demo pronta in", out)


if __name__ == "__main__":
    if len(sys.argv) == 6 and sys.argv[1] == "record":
        record(*sys.argv[2:])
    elif len(sys.argv) == 4 and sys.argv[1] == "build":
        build(*sys.argv[2:])
    else:
        sys.exit(__doc__)
