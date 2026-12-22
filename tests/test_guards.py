"""Guardie: incarichi solo propri, nessun accesso ad allarmi e clienti, posizione solo in servizio, giri ronda."""
import asyncio
import json
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from aiohttp.test_utils import AioHTTPTestCase

from siaip import auth, rounds
from siaip.server import Centrale, Config, make_app
from siaip.store import Store

H = {"X-Requested-With": "siaip"}


class GuardsTest(AioHTTPTestCase):
    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        cfgfile = Path(self.tmp.name) / "config.toml"
        cfgfile.write_text('[receiver]\nmode = "integrato"\nport = 47124\n[storage]\ndb = "t.db"\n')
        self.cfg = Config(str(cfgfile))
        self.store = Store(self.cfg.db)
        self.store.set_settings({"mfa_privileged": False})
        self.store.create_user("capo", auth.hash_password("password-capo"), "admin", "Capo")
        self.store.create_user("sala", auth.hash_password("password-sala"), "operator", "Sala")
        gid = self.store.get_group(key="guard")["id"]
        self.store.create_user("anna", auth.hash_password("password-anna"), gid, "Anna Rossi")
        self.store.create_user("bruno", auth.hash_password("password-bruno"), gid, "Bruno Bianchi")
        self.store.save_customer({"account": "AB12", "name": "Villa Nord", "address": "Via Roma 1", "city": "Rimini",
                                  "keyword": "segreta", "aes_key": "00112233445566778899AABBCCDDEEFF",
                                  "procedure": "Chiamare il titolare", "zones": [], "users": [],
                                  "contact_list": [{"name": "Mario", "phone": "333"}]})
        self.ev = self.store.add_event(account="AB12", site="Villa Nord", protocol="SIA-DCS", code="BA",
                                       description="Allarme furto", category="alarm", zone="7")
        self.rx = Centrale(self.cfg, self.store)
        return make_app(self.rx, self.cfg)

    async def asyncTearDown(self):
        await super().asyncTearDown()
        self.store.close()
        self.tmp.cleanup()

    async def as_user(self, name):
        # senza «esci»: le connessioni aperte con l'utente di prima devono restare valide
        self.client.session.cookie_jar.clear()
        r = await self.client.post("/api/login", json={"username": name, "password": f"password-{name}"}, headers=H)
        self.assertEqual(r.status, 200, await r.text())

    def uid(self, name):
        return self.store.get_user(username=name)["id"]

    async def test_guard_cannot_see_alarms_customers_or_users(self):
        await self.as_user("anna")
        for path in ("/api/events", f"/api/events/{self.ev['id']}", "/api/customers", "/api/users", "/api/accounts",
                     "/api/guards", "/api/rounds", "/api/dashboard"):
            r = await self.client.get(path)
            self.assertEqual(r.status, 403, path)
        r = await self.client.post(f"/api/events/{self.ev['id']}/take", headers=H)
        self.assertEqual(r.status, 403)
        r = await self.client.get("/api/guard/state")
        self.assertEqual(r.status, 200)
        # la sala non usa l'app delle guardie
        await self.as_user("sala")
        self.assertEqual((await self.client.get("/api/guard/state")).status, 403)

    async def test_assignment_only_to_its_guard(self):
        await self.as_user("sala")
        g = (await (await self.client.get("/api/guards")).json())["guards"]
        self.assertEqual([x["username"] for x in g], ["anna", "bruno"])      # gli amministratori non sono guardie
        r = await self.client.post(f"/api/events/{self.ev['id']}/dispatch", json={"guard_id": self.uid("anna")},
                                   headers=H)
        self.assertEqual(r.status, 200, await r.text())
        disp = await r.json()
        self.assertEqual(disp["patrol"], "Anna Rossi")

        await self.as_user("bruno")
        st = await (await self.client.get("/api/guard/state")).json()
        self.assertEqual(st["jobs"], [])
        for action in ("accept", "arrive", "end"):
            r = await self.client.post(f"/api/guard/jobs/{disp['id']}/{action}", json={"report": "x"}, headers=H)
            self.assertEqual(r.status, 404, action)

        await self.as_user("anna")
        st = await (await self.client.get("/api/guard/state")).json()
        self.assertEqual(len(st["jobs"]), 1)
        job = st["jobs"][0]
        self.assertEqual(job["place"]["address"], "Via Roma 1")
        text = json.dumps(job)
        self.assertNotIn("segreta", text)                 # parola d'ordine
        self.assertNotIn("00112233445566778899", text)   # chiave AES
        r = await self.client.post(f"/api/guard/jobs/{disp['id']}/arrive", json={"lat": 44.06, "lon": 12.56},
                                   headers=H)
        self.assertEqual(r.status, 200)
        self.assertIsNotNone((await r.json())["accepted_at"])
        self.assertEqual(self.store.customer_by_account("AB12")["lat"], 44.06)   # posizione dell'impianto presa
        r = await self.client.post(f"/api/guard/jobs/{disp['id']}/end", json={"report": ""}, headers=H)
        self.assertEqual(r.status, 400)                   # il rapporto serve
        r = await self.client.post(f"/api/guard/jobs/{disp['id']}/end", json={"report": "Tutto chiuso"}, headers=H)
        self.assertEqual(r.status, 200)
        notes = " ".join(n["text"] for n in self.store.notes(self.ev["id"]))
        self.assertIn("Tutto chiuso", notes)

    async def test_websocket_routing(self):
        await self.as_user("bruno")
        ws_b = await self.client.ws_connect("/ws")
        await self.as_user("anna")
        ws_a = await self.client.ws_connect("/ws")
        await self.as_user("sala")
        ws_s = await self.client.ws_connect("/ws")
        first = await ws_s.receive_json(timeout=2)
        self.assertEqual(first["type"], "accounts")
        await self.client.post(f"/api/events/{self.ev['id']}/dispatch", json={"guard_id": self.uid("anna")}, headers=H)

        async def drain(ws, seconds=0.6):
            out = []
            try:
                while True:
                    out.append(await ws.receive_json(timeout=seconds))
            except (asyncio.TimeoutError, TypeError):
                return out
        got_a, got_b, got_s = await drain(ws_a), await drain(ws_b), await drain(ws_s)
        self.assertEqual([m["type"] for m in got_a], ["assignment"])
        self.assertEqual(got_b, [])                       # niente allarmi, posizioni o incarichi altrui
        self.assertIn("dispatch", [m["type"] for m in got_s])
        for ws in (ws_a, ws_b, ws_s):
            await ws.close()

    async def test_chat_and_photos(self):
        vid = self.store.get_group(key="viewer")["id"]
        self.store.create_user("vedo", auth.hash_password("password-vedo"), vid, "Solo vista")
        gid = self.store.save_group({"name": "Solo Nord", "perms": ["events.view", "guards.manage"], "accounts": ["AB12"]})
        self.store.create_user("nord", auth.hash_password("password-nord"), gid, "Nord")
        anna = self.uid("anna")

        async def drain(ws, seconds=0.6):
            out = []
            try:
                while True:
                    out.append(await ws.receive_json(timeout=seconds))
            except (asyncio.TimeoutError, TypeError):
                return out

        conns = {}
        for name in ("anna", "bruno", "vedo", "nord", "sala"):
            await self.as_user(name)
            conns[name] = await self.client.ws_connect("/ws")
        for ws in conns.values():
            await drain(ws, 0.3)

        # la sala scrive ad Anna: lo ricevono solo Anna (personale) e chi segue tutte le guardie
        r = await self.client.post(f"/api/guards/{anna}/chat", json={"text": "Dove sei?"}, headers=H)
        self.assertEqual(r.status, 200, await r.text())
        got = {n: await drain(ws) for n, ws in conns.items()}
        self.assertEqual([m["type"] for m in got["anna"]], ["guard_chat"])
        self.assertEqual(got["anna"][0]["message"]["text"], "Dove sei?")
        self.assertIn("chat", [m["type"] for m in got["sala"]])
        for n in ("bruno", "vedo", "nord"):
            self.assertEqual([m for m in got[n] if "chat" in m["type"]], [], n)
        self.assertEqual((await (await self.client.get("/api/guards")).json())["guards"][0]["unread"], 0)

        # chi vede solo alcuni impianti o solo gli allarmi non entra nella chat
        await self.as_user("nord")
        self.assertEqual((await self.client.get(f"/api/guards/{anna}/chat")).status, 403)
        await self.as_user("vedo")
        self.assertEqual((await self.client.get(f"/api/guards/{anna}/chat")).status, 403)

        # Bruno non legge né scrive la chat di Anna: ha solo la sua
        await self.as_user("bruno")
        self.assertEqual((await self.client.get(f"/api/guards/{anna}/chat")).status, 403)
        self.assertEqual((await (await self.client.get("/api/guard/chat")).json())["messages"], [])

        # Anna risponde due volte con lo stesso identificativo (reinvio senza rete): un solo messaggio
        await self.as_user("anna")
        st = await (await self.client.get("/api/guard/state")).json()
        self.assertEqual(st["chat_unread"], 1)
        self.assertEqual(st["chat"][-1]["text"], "Dove sei?")
        for _ in range(2):
            r = await self.client.post("/api/guard/chat", json={"client_id": "msg-anna-0001", "text": "Arrivo"}, headers=H)
            self.assertEqual(r.status, 200, await r.text())
        msgs = (await (await self.client.get("/api/guard/chat")).json())["messages"]
        self.assertEqual([m["text"] for m in msgs], ["Dove sei?", "Arrivo"])
        await self.client.post("/api/guard/chat/read", headers=H)
        self.assertEqual((await (await self.client.get("/api/guard/state")).json())["chat_unread"], 0)

        # foto: solo per un proprio intervento, solo JPEG o PNG veri, mai doppia
        await self.as_user("sala")
        disp = await (await self.client.post(f"/api/events/{self.ev['id']}/dispatch", json={"guard_id": anna},
                                             headers=H)).json()
        self.assertEqual((await (await self.client.get("/api/guards")).json())["guards"][0]["unread"], 1)
        jpeg = b"\xff\xd8\xff\xe0" + b"0" * 2_500_000 + b"\xff\xd9"   # 2,5 MB: una foto vera del telefono
        await self.as_user("bruno")
        r = await self.client.post(f"/api/guard/jobs/{disp['id']}/photo?client_id=foto-bruno-01", data=jpeg,
                                   headers=dict(H, **{"Content-Type": "image/jpeg"}))
        self.assertEqual(r.status, 404)
        await self.as_user("anna")
        r = await self.client.post(f"/api/guard/jobs/{disp['id']}/photo?client_id=foto-anna-001", data=b"<html>",
                                   headers=dict(H, **{"Content-Type": "image/jpeg"}))
        self.assertEqual(r.status, 415)
        for _ in range(2):
            r = await self.client.post(f"/api/guard/jobs/{disp['id']}/photo?client_id=foto-anna-001&note=Porta+aperta",
                                       data=jpeg, headers=dict(H, **{"Content-Type": "image/jpeg"}))
            self.assertEqual(r.status, 200, await r.text())
        photo = await r.json()
        self.assertEqual(photo["text"], "Porta aperta")
        self.assertEqual(len(self.store.list_media(self.ev["id"])), 1)        # nell'evento dell'allarme, una volta
        self.assertEqual(await (await self.client.get(photo["photo"])).read(), jpeg)
        # la stessa foto mandata due volte insieme (l'app e il servizio in turno): una sola nell'allarme
        url = f"/api/guard/jobs/{disp['id']}/photo?client_id=foto-anna-002"
        rs = await asyncio.gather(*[self.client.post(url, data=jpeg, headers=dict(H, **{"Content-Type": "image/jpeg"}))
                                    for _ in range(2)])
        self.assertEqual([x.status for x in rs], [200, 200])
        self.assertEqual(len(self.store.list_media(self.ev["id"])), 2)
        await self.as_user("bruno")
        self.assertEqual((await self.client.get(photo["photo"])).status, 404)  # la foto di Anna non è sua
        await self.as_user("sala")
        msgs = (await (await self.client.get(f"/api/guards/{anna}/chat")).json())["messages"]
        self.assertEqual(msgs[-1]["site"], "Villa Nord")
        r = await self.client.get(msgs[-1]["photo"])
        self.assertEqual((r.status, await r.read()), (200, jpeg))
        for ws in conns.values():
            await ws.close()

    async def test_positions_only_on_duty(self):
        def ago(s):
            return (datetime.now(timezone.utc) - timedelta(seconds=s)).isoformat(timespec="seconds")
        await self.as_user("anna")
        pts = {"points": [{"at": ago(5), "lat": 44.0, "lon": 12.5, "acc": 8}]}
        r = await (await self.client.post("/api/guard/positions", json=pts, headers=H)).json()
        self.assertTrue(r["off_duty"])
        self.assertIsNone(self.store.last_position(self.uid("anna")))
        # servizio iniziato senza rete 10 minuti fa: l'inizio arriva dopo, con l'ora vera
        await self.client.post("/api/guard/shift/start", json={"device": "prova", "at": ago(600)}, headers=H)
        many = {"points": [{"at": ago(500 - s), "lat": 44.0, "lon": 12.5} for s in range(0, 60)]
                + [{"at": "bad", "lat": 1, "lon": 1}, {"at": ago(30), "lat": 99, "lon": 1},
                   {"at": "2026-01-01T10:00:00Z", "lat": 44.1, "lon": 12.6}]}    # di mesi prima: fuori servizio
        r = await (await self.client.post("/api/guard/positions", json=many, headers=H)).json()
        self.assertTrue(r["saved"])
        self.assertFalse(r["off_duty"])
        track = self.store.track(self.uid("anna"), "2000-01-01T00:00:00")
        self.assertEqual(len(track), 30)                  # al massimo un punto ogni 2 secondi, quelli non validi scartati
        await self.client.post("/api/guard/shift/end", json={"at": ago(300)}, headers=H)
        self.assertIsNone(self.store.open_shift(self.uid("anna")))
        # punti arrivati in ritardo: quello di prima della fine si salva, quello di 5 minuti dopo no
        late = {"points": [{"at": ago(400), "lat": 44.2, "lon": 12.5}, {"at": ago(1), "lat": 44.3, "lon": 12.5}]}
        await self.client.post("/api/guard/positions", json=late, headers=H)
        lats = [p["lat"] for p in self.store.track(self.uid("anna"), "2000-01-01T00:00:00")]
        self.assertIn(44.2, lats)
        self.assertNotIn(44.3, lats)

    async def test_offline_round_replay_and_incomplete_alarm(self):
        await self.as_user("sala")
        rnd = await (await self.client.post("/api/rounds", json={"name": "Giro sera", "points": [
            {"name": "Cancello"}, {"name": "Retro"}, {"name": "Garage"}]}, headers=H)).json()
        codes = [p["code"] for p in rnd["points"]]
        await self.as_user("anna")
        st = await (await self.client.get("/api/guard/state")).json()
        self.assertEqual(st["api"], 3)
        import hashlib
        self.assertEqual(st["rounds"][0]["points"][0]["qr_hash"], hashlib.sha256(codes[0].encode()).hexdigest())
        # tutto fatto senza rete: il telefono manda la coda in ordine, poi la rimanda (risposta persa)
        start = {"client_id": "giro-telefono-0001", "at": "2020-01-01T00:00:00Z"}
        queue = [("/api/guard/rounds/%d/start" % rnd["id"], start),
                 ("/api/guard/runs/giro-telefono-0001/scan", {"code": codes[0], "client_id": "lettura-0001"}),
                 ("/api/guard/runs/giro-telefono-0001/end", {"note": "fatto"})]
        for _ in range(2):
            for path, data in queue:
                r = await self.client.post(path, json=data, headers=H)
                self.assertEqual(r.status, 200, f"{path} {await r.text()}")
        runs = self.store.list_runs()
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["done"], 1)
        alarms = [e for e in self.store.list_events(limit=50) if (e["code"] or "").startswith("GI")]
        self.assertEqual(len(alarms), 1)                  # avviso una volta sola, con i punti saltati
        self.assertIn("Retro, Garage", alarms[0]["description"])
        # lettura arrivata con un'ora molto dopo la fine del giro: rifiutata (non blocca il resto della coda)
        run = runs[0]
        later = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
        self.store.db.execute("UPDATE round_runs SET ended_at=? WHERE id=?",
                              ((datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(timespec="seconds"),
                               run["id"]))
        self.store.db.commit()
        r = await self.client.post(f"/api/guard/runs/{run['id']}/scan",
                                   json={"code": codes[1], "client_id": "lettura-0002", "at": later}, headers=H)
        self.assertEqual(r.status, 409)

    async def test_job_times_from_phone_are_clamped(self):
        await self.as_user("sala")
        disp = await (await self.client.post(f"/api/events/{self.ev['id']}/dispatch",
                                             json={"guard_id": self.uid("anna")}, headers=H)).json()
        await self.as_user("anna")
        j = await (await self.client.post(f"/api/guard/jobs/{disp['id']}/accept", json={"at": "2001-01-01T00:00:00Z"},
                                          headers=H)).json()
        self.assertEqual(j["accepted_at"], disp["sent_at"])  # mai prima dell'invio
        j2 = await (await self.client.post(f"/api/guard/jobs/{disp['id']}/accept", json={}, headers=H)).json()
        self.assertEqual(j2["accepted_at"], j["accepted_at"])  # il reinvio non cambia niente
        future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        j = await (await self.client.post(f"/api/guard/jobs/{disp['id']}/arrive", json={"at": future}, headers=H)).json()
        self.assertLessEqual(j["arrived_at"], datetime.now(timezone.utc).isoformat())   # mai nel futuro
        for _ in range(2):
            r = await self.client.post(f"/api/guard/jobs/{disp['id']}/end", json={"report": "ok"}, headers=H)
            self.assertEqual(r.status, 200)

    async def test_operator_limited_to_some_plants(self):
        self.store.save_customer({"account": "CD34", "name": "Magazzino", "zones": [], "users": []})
        gid = self.store.save_group({"name": "Solo Nord", "perms": ["events.view", "guards.manage"], "accounts": ["AB12"]})
        self.store.create_user("nord", auth.hash_password("password-nord"), gid, "Nord")
        self.store.save_round({"name": "Giro AB", "account": "AB12", "points": [{"name": "A"}]})
        self.store.save_round({"name": "Giro CD", "account": "CD34", "points": [{"name": "C"}]})
        await self.as_user("nord")
        names = [r["name"] for r in (await (await self.client.get("/api/rounds")).json())["rounds"]]
        self.assertEqual(names, ["Giro AB"])
        g = await (await self.client.get("/api/guards")).json()
        self.assertFalse(g["positions"])
        self.assertTrue(all(x["position"] is None for x in g["guards"]))
        self.assertEqual((await self.client.get(f"/api/guards/{self.uid('anna')}/track")).status, 403)
        r = await self.client.post("/api/rounds", json={"name": "X", "account": "CD34", "points": [{"name": "1"}]},
                                   headers=H)
        self.assertEqual(r.status, 400)

    def test_round_window(self):
        tz = ZoneInfo("Europe/Rome")
        night = {"every_minutes": 60, "from_time": "22:00", "to_time": "06:00", "enabled": True}
        noon = datetime(2026, 3, 4, 12, 0, tzinfo=tz)
        self.assertIsNone(rounds.due_at(night, None, noon))                     # di giorno non è dovuto
        at23 = datetime(2026, 3, 4, 23, 30, tzinfo=tz)
        self.assertEqual(rounds.due_at(night, None, at23), datetime(2026, 3, 4, 23, 0, tzinfo=tz))
        at2 = datetime(2026, 3, 5, 2, 0, tzinfo=tz)                            # dopo mezzanotte: fascia di ieri sera
        self.assertEqual(rounds.due_at(night, datetime(2026, 3, 5, 0, 30, tzinfo=tz), at2),
                         datetime(2026, 3, 5, 1, 30, tzinfo=tz))
        weekdays = dict(night, days="12345")                                   # solo dal lunedì al venerdì
        sat = datetime(2026, 3, 7, 23, 30, tzinfo=tz)
        self.assertIsNone(rounds.due_at(weekdays, None, sat))
        self.store.set_settings({"round_late_minutes": 0})
        self.rx.reload_settings()
        self.assertEqual(self.rx.setting_int("round_late_minutes", 15), 0)    # zero vale zero

    async def test_rounds_scan_once_and_wrong_code(self):
        await self.as_user("sala")
        r = await self.client.post("/api/rounds", json={"name": "Giro notte", "every_minutes": 60, "points": [
            {"name": "Cancello", "lat": 44.0, "lon": 12.5, "radius": 50}, {"name": "Retro"}]}, headers=H)
        self.assertEqual(r.status, 200, await r.text())
        rnd = await r.json()
        codes = [p["code"] for p in rnd["points"]]
        # i codici restano gli stessi quando si modifica il giro (i QR stampati restano validi)
        r = await self.client.put(f"/api/rounds/{rnd['id']}", json=dict(rnd, name="Giro notte 2"), headers=H)
        self.assertEqual([p["code"] for p in (await r.json())["points"]], codes)
        r2 = await (await self.client.post("/api/rounds", json={"name": "Altro", "points": [{"name": "X"}]},
                                           headers=H)).json()

        await self.as_user("anna")
        st = await (await self.client.get("/api/guard/state")).json()
        self.assertNotIn("code", json.dumps(st["rounds"]))   # la guardia non vede i codici: deve leggere il QR
        run = await (await self.client.post(f"/api/guard/rounds/{rnd['id']}/start", headers=H)).json()
        self.assertEqual((await self.client.post(f"/api/guard/rounds/{rnd['id']}/start", headers=H)).status, 409)
        scan = {"code": codes[0], "client_id": "telefono-1-0001", "at": "2026-01-01T22:00:00Z",
                "lat": 44.0, "lon": 12.5004, "acc": 5}
        a = await (await self.client.post(f"/api/guard/runs/{run['id']}/scan", json=scan, headers=H)).json()
        b = await (await self.client.post(f"/api/guard/runs/{run['id']}/scan", json=scan, headers=H)).json()
        self.assertTrue(a["new"])
        self.assertFalse(b["new"])                        # reinvio dopo un buco di rete: salvato una volta
        self.assertEqual(a["scan"]["far"], 0)
        far = dict(scan, code=codes[1], client_id="telefono-1-0002", lat=45.0)
        self.assertEqual((await (await self.client.post(f"/api/guard/runs/{run['id']}/scan", json=far,
                                                        headers=H)).json())["scan"]["far"], 0)  # punto senza posizione
        wrong = dict(scan, code=r2["points"][0]["code"], client_id="telefono-1-0003")
        r = await self.client.post(f"/api/guard/runs/{run['id']}/scan", json=wrong, headers=H)
        self.assertEqual(r.status, 422)
        end = await (await self.client.post(f"/api/guard/runs/{run['id']}/end", json={"note": "ok"},
                                            headers=H)).json()
        self.assertEqual((end["done"], end["points"]), (2, 2))
        await self.as_user("bruno")
        r = await self.client.post(f"/api/guard/runs/{run['id']}/scan", json=dict(scan, client_id="altro-000001"),
                                   headers=H)
        self.assertEqual(r.status, 404)                   # il giro di un altro

    async def test_late_round_raises_alarm(self):
        self.store.save_round({"name": "Giro mattina", "every_minutes": 30, "points": [{"name": "A"}]})
        self.store.db.execute("UPDATE rounds SET created_at='2020-01-01T00:00:00+00:00'")
        self.store.db.commit()
        self.rx.check_rounds()
        self.rx.check_rounds()
        evs = [e for e in self.store.list_events(limit=50) if (e["code"] or "").startswith("GR")]
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["category"], "schedule")


class MigrationTest(AioHTTPTestCase):
    async def get_application(self):
        from aiohttp import web
        return web.Application()

    async def test_existing_install_gets_new_perms_once(self):
        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d) / "old.db")
            s = Store(path)
            gid = s.get_group(key="operator")["id"]
            perms = [p for p in s.get_group(key="operator")["perms"] if p != "guards.manage"]
            s.db.execute("UPDATE groups SET perms=? WHERE id=?", (json.dumps(perms), gid))
            s.db.execute("DELETE FROM settings WHERE key='perms_added'")
            s.db.execute("DELETE FROM groups WHERE key='guard'")
            s.db.commit()
            s.close()
            s = Store(path)                               # installazione aggiornata
            self.assertIn("guards.manage", s.get_group(key="operator")["perms"])
            self.assertIsNotNone(s.get_group(key="guard"))
            # tolto a mano dall'amministratore: resta tolto
            s.db.execute("UPDATE groups SET perms=? WHERE id=?", (json.dumps(perms), gid))
            s.db.commit()
            s.close()
            s = Store(path)
            self.assertNotIn("guards.manage", s.get_group(key="operator")["perms"])
            cols = {r[1] for r in s.db.execute("PRAGMA table_info(dispatches)")}
            self.assertTrue({"guard_id", "accepted_at", "arrive_lat"} <= cols)
            s.close()
