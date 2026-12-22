"""Guardie: incarichi solo propri, nessun accesso ad allarmi e clienti, posizione solo in servizio, giri ronda."""
import asyncio
import json
import tempfile
from pathlib import Path

from aiohttp.test_utils import AioHTTPTestCase

from siaip import auth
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

    async def test_positions_only_on_duty(self):
        await self.as_user("anna")
        pts = {"points": [{"at": "2026-01-01T10:00:00Z", "lat": 44.0, "lon": 12.5, "acc": 8}]}
        r = await (await self.client.post("/api/guard/positions", json=pts, headers=H)).json()
        self.assertTrue(r["off_duty"])
        self.assertIsNone(self.store.last_position(self.uid("anna")))
        await self.client.post("/api/guard/shift/start", json={"device": "prova"}, headers=H)
        many = {"points": [{"at": f"2026-01-01T10:00:{s:02d}Z", "lat": 44.0, "lon": 12.5} for s in range(0, 60, 2)]
                + [{"at": "bad", "lat": 1, "lon": 1}, {"at": "2026-01-01T10:02:00Z", "lat": 99, "lon": 1}]}
        r = await (await self.client.post("/api/guard/positions", json=many, headers=H)).json()
        self.assertTrue(r["saved"])
        track = self.store.track(self.uid("anna"), "2026-01-01T00:00:00")
        self.assertEqual(len(track), 6)                   # un punto ogni 10 secondi, quelli non validi scartati
        await self.client.post("/api/guard/shift/end", headers=H)
        self.assertIsNone(self.store.open_shift(self.uid("anna")))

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
