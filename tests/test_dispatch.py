"""Pattuglia più vicina: ordine per distanza, guardie non idonee e invio automatico con i suoi blocchi."""
import tempfile
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

from aiohttp.test_utils import AioHTTPTestCase

from siaip import auth, dc09
from siaip.receiver import FrameHandler
from siaip.server import Centrale, Config, make_app
from siaip.store import Store

H = {"X-Requested-With": "siaip"}
PLACE = (44.0600, 12.5600)          # Villa Nord


def ago(**kw) -> str:
    return (datetime.now(timezone.utc) - timedelta(**kw)).isoformat(timespec="seconds")


def item(account: str, seq: int, uid: str, received_at: str | None = None) -> dict:
    got = []
    frame = dc09.build_frame("SIA-DCS", seq, account, "Nri1/BA01").decode().strip("\n\r")
    FrameHandler(got.append, lambda *a: None).handle(frame, "1.2.3.4:5")
    it = dict(got[0], uid=uid)
    if received_at:
        it["received_at"] = received_at
    return it


class DispatchTest(AioHTTPTestCase):
    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        cfgfile = Path(self.tmp.name) / "config.toml"
        cfgfile.write_text('[receiver]\nmode = "integrato"\nport = 47125\n[storage]\ndb = "t.db"\n')
        self.cfg = Config(str(cfgfile))
        self.store = Store(self.cfg.db)
        self.store.set_settings({"mfa_privileged": False})
        self.store.create_user("sala", auth.hash_password("password-sala"), "operator", "Sala")
        gid = self.store.get_group(key="guard")["id"]
        for name, full in (("anna", "Anna Rossi"), ("bruno", "Bruno Bianchi"), ("carla", "Carla Verdi")):
            self.store.create_user(name, auth.hash_password(f"password-{name}"), gid, full)
        self.store.save_customer({"account": "AB12", "name": "Villa Nord", "lat": PLACE[0], "lon": PLACE[1],
                                  "zones": [], "users": []})
        self.store.save_customer({"account": "CD34", "name": "Senza posizione", "zones": [], "users": []})
        self.rx = Centrale(self.cfg, self.store)
        return make_app(self.rx, self.cfg)

    async def asyncTearDown(self):
        await super().asyncTearDown()
        self.store.close()
        self.tmp.cleanup()

    def uid(self, name):
        return self.store.get_user(username=name)["id"]

    def on_duty(self, name, lat, lon, started=None, at=None, acc=10):
        u = self.uid(name)
        self.store.shift_start(u, "test", started)
        self.assertIsNotNone(self.store.add_positions(u, [{"at": at or ago(seconds=5), "lat": lat, "lon": lon,
                                                           "acc": acc}]))

    def alarm(self, account="AB12"):
        return self.store.add_event(account=account, site="Villa Nord", protocol="SIA-DCS", code="BA",
                                    description="Allarme furto", category="alarm", zone="1")

    async def as_sala(self):
        r = await self.client.post("/api/login", json={"username": "sala", "password": "password-sala"}, headers=H)
        self.assertEqual(r.status, 200, await r.text())

    # ------------------------------------------------------------------ ordine e motivi
    async def test_nearest_order_and_reasons(self):
        self.on_duty("anna", 44.0700, 12.5600)                       # circa 1,1 km
        self.on_duty("bruno", 44.0610, 12.5600)                      # circa 110 m
        # carla: in servizio da 2 ore, ultima posizione di 20 minuti fa
        self.on_duty("carla", 44.0601, 12.5600, started=ago(hours=2), at=ago(minutes=20))
        ev = self.alarm()
        await self.as_sala()
        d = await (await self.client.get(f"/api/events/{ev['id']}/nearest")).json()
        self.assertTrue(d["has_place"])
        names = [g["name"] for g in d["guards"]]
        self.assertEqual(names[:2], ["Bruno Bianchi", "Anna Rossi"])
        self.assertTrue(80 < d["guards"][0]["m"] < 140, d["guards"][0])
        self.assertTrue(d["guards"][0]["eligible"] and d["guards"][1]["eligible"])
        carla = d["guards"][2]
        self.assertFalse(carla["eligible"])
        self.assertIn("20 minuti fa", carla["why"])
        self.assertNotIn("lat", carla)                               # solo distanze, mai coordinate

        # bruno mandato a questo allarme: per lo stesso allarme non è più proposto
        r = await self.client.post(f"/api/events/{ev['id']}/dispatch", json={"guard_id": self.uid("bruno")},
                                   headers=H)
        self.assertEqual(r.status, 200, await r.text())
        d = await (await self.client.get(f"/api/events/{ev['id']}/nearest")).json()
        self.assertEqual(d["guards"][0]["name"], "Anna Rossi")
        b = next(g for g in d["guards"] if g["name"] == "Bruno Bianchi")
        self.assertEqual(b["why"], "già provata per questo allarme")
        # e per un altro allarme risulta occupata
        d = await (await self.client.get(f"/api/events/{self.alarm()['id']}/nearest")).json()
        b = next(g for g in d["guards"] if g["name"] == "Bruno Bianchi")
        self.assertEqual(b["why"], "ha già un intervento")

    async def test_position_from_previous_shift_is_not_used(self):
        u = self.uid("anna")
        self.on_duty("anna", 44.0605, 12.5600)
        self.store.shift_end(u)
        self.store.shift_start(u, "test")                            # nuovo servizio, nessuna posizione ancora
        ev = self.alarm()
        r = self.rx.nearest_guards(ev["account"])
        a = next(g for g in r["guards"] if g["name"] == "Anna Rossi")
        self.assertFalse(a["eligible"])
        self.assertEqual(a["why"], "posizione non ancora arrivata")

    async def test_no_place_no_ranking(self):
        self.on_duty("anna", 44.0605, 12.5600)
        r = self.rx.nearest_guards("CD34")
        self.assertIsNone(r["place"])
        self.assertFalse(any(g["eligible"] for g in r["guards"]))

    # ------------------------------------------------------------------ invio automatico
    def open_dispatches(self):
        return self.store.list_dispatches(open_only=True)

    async def test_auto_dispatch_off_by_default(self):
        self.on_duty("bruno", 44.0610, 12.5600)
        self.rx.ingest([item("AB12", 1, "u1")], None)
        self.assertEqual(self.open_dispatches(), [])

    async def test_auto_dispatch_nearest_once_and_reassign(self):
        self.store.set_settings({"auto_dispatch": True, "auto_dispatch_accept_minutes": 3})
        self.rx.reload_settings()
        self.on_duty("anna", 44.0700, 12.5600)
        self.on_duty("bruno", 44.0610, 12.5600)
        self.rx.ingest([item("AB12", 1, "u1")], None)
        self.rx.ingest([item("AB12", 2, "u2")], None)                # seconda zona: nessun secondo invio
        d = self.open_dispatches()
        self.assertEqual(len(d), 1)
        self.assertEqual((d[0]["patrol"], d[0]["auto"]), ("Bruno Bianchi", 1))
        # non accettato entro 3 minuti: passa ad Anna
        with self.store.lock, self.store.db:
            self.store.db.execute("UPDATE dispatches SET sent_at=? WHERE id=?", (ago(minutes=4), d[0]["id"]))
        self.rx.check_auto_dispatch()
        d2 = self.open_dispatches()
        self.assertEqual([x["patrol"] for x in d2], ["Anna Rossi"])
        self.assertIsNotNone(self.store.get_dispatch(d[0]["id"])["ended_at"])
        # accettato: resta suo
        self.store.dispatch_accept(d2[0]["id"], "anna")
        with self.store.lock, self.store.db:
            self.store.db.execute("UPDATE dispatches SET sent_at=? WHERE id=?", (ago(minutes=10), d2[0]["id"]))
        self.rx.check_auto_dispatch()
        self.assertEqual([x["id"] for x in self.open_dispatches()], [d2[0]["id"]])

    async def test_auto_dispatch_blocks(self):
        self.store.set_settings({"auto_dispatch": True})
        self.rx.reload_settings()
        self.on_duty("bruno", 44.0610, 12.5600)
        # allarme consegnato in ritardo (coda arretrata di un ricevitore)
        self.rx.ingest([item("AB12", 1, "u1", received_at=ago(minutes=10))], None)
        self.assertEqual(self.open_dispatches(), [])
        # impianto senza posizione: nessun invio, ma la sala lo sa
        self.rx.ingest([item("CD34", 1, "u2")], None)
        self.assertEqual(self.open_dispatches(), [])
        ev = self.store.list_events(limit=1, account="CD34")[0]
        self.assertTrue(any("non ha la posizione" in n["text"] for n in self.store.notes(ev["id"])))
        # nodo di riserva in attesa: non manda nessuno
        self.rx.replica = types.SimpleNamespace(writable=False)
        self.rx.auto_dispatch(self.alarm())
        self.rx.replica = None
        self.assertEqual(self.open_dispatches(), [])
        # categoria non scelta (guasto)
        f = self.store.add_event(account="AB12", site="Villa Nord", protocol="SIA-DCS", code="BT",
                                 description="Guasto", category="fault", zone="1")
        self.rx.auto_dispatch(f)
        self.assertEqual(self.open_dispatches(), [])

    # ------------------------------------------------------------------ mappa
    async def test_map_tiles_setting_and_page_permissions(self):
        await self.as_sala()
        r = await self.client.get("/api/guards")
        self.assertEqual(r.status, 200)
        self.assertIn("img-src 'self' data: https://tile.openstreetmap.org;", r.headers["Content-Security-Policy"])
        d = await r.json()
        self.assertEqual(d["map"]["tiles"], "https://tile.openstreetmap.org/{z}/{x}/{y}.png")
        # un servizio non valido non passa e non entra nei permessi della pagina
        self.store.create_user("admin", auth.hash_password("password-admin"), "admin", "Admin")
        await self.client.post("/api/logout", headers=H)
        r = await self.client.post("/api/login", json={"username": "admin", "password": "password-admin"}, headers=H)
        self.assertEqual(r.status, 200, await r.text())
        for bad_url in ("http://tiles.example.org/{z}/{x}/{y}.png", "https://tiles.example.org/mappa.png",
                        "https://a@tiles.example.org/{z}/{x}/{y}.png", "https://x.org; script-src *;/{z}/{x}/{y}"):
            r = await self.client.put("/api/settings", json={"map_tiles": bad_url}, headers=H)
            self.assertEqual(r.status, 400, bad_url)
        r = await self.client.put("/api/settings", json={"map_tiles": "https://tiles.example.org/v1/{z}/{x}/{y}.png?k=1",
                                                          "map_attribution": "© Esempio"}, headers=H)
        self.assertEqual(r.status, 200, await r.text())
        r = await self.client.get("/api/guards")
        self.assertIn("img-src 'self' data: https://tiles.example.org;", r.headers["Content-Security-Policy"])
        self.assertEqual((await r.json())["map"]["attribution"], "© Esempio")

    # ------------------------------------------------------------------ turni
    async def as_guard(self, name):
        await self.client.post("/api/logout", headers=H)
        r = await self.client.post("/api/login", json={"username": name, "password": f"password-{name}"}, headers=H)
        self.assertEqual(r.status, 200, await r.text())

    @staticmethod
    def at(days=0, hours=0) -> str:
        base = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0) + timedelta(days=days, hours=hours)
        return base.isoformat(timespec="seconds")

    async def test_rota_plan_send_seen_and_change(self):
        await self.as_sala()
        anna, bruno = self.uid("anna"), self.uid("bruno")
        night = {"user_id": anna, "start": self.at(1, 22), "end": self.at(2, 6), "place": "Zona Nord"}
        r = await self.client.post("/api/rota", json=night, headers=H)
        self.assertEqual(r.status, 200, await r.text())
        sid = (await r.json())["id"]
        # sovrapposizione, fine prima dell'inizio, più di 24 ore, guardia non valida
        for bad_shift in (dict(night, start=self.at(2, 4), end=self.at(2, 8)),
                          dict(night, start=self.at(3, 8), end=self.at(3, 6)),
                          dict(night, start=self.at(3, 0), end=self.at(4, 1)),
                          dict(night, user_id=self.uid("sala"), start=self.at(5), end=self.at(5, 8))):
            r = await self.client.post("/api/rota", json=bad_shift, headers=H)
            self.assertEqual(r.status, 400, bad_shift)
        r = await self.client.post("/api/rota", json={"user_id": bruno, "start": self.at(2, 6), "end": self.at(2, 14)},
                                   headers=H)
        self.assertEqual(r.status, 200, await r.text())
        # non ancora inviati: la guardia non li vede
        await self.as_guard("anna")
        self.assertEqual((await (await self.client.get("/api/guard/state")).json())["rota"], [])
        await self.as_sala()
        week = {"from": self.at(0), "to": self.at(7)}
        d = await (await self.client.post("/api/rota/send", json=week, headers=H)).json()
        self.assertEqual(d["sent"], 2)
        self.assertEqual(sorted(d["guards"]), ["Anna Rossi", "Bruno Bianchi"])
        self.assertEqual((await (await self.client.post("/api/rota/send", json=week, headers=H)).json())["sent"], 0)
        # la guardia vede solo i suoi e li segna come visti
        await self.as_guard("anna")
        rota = (await (await self.client.get("/api/guard/state")).json())["rota"]
        self.assertEqual([x["id"] for x in rota], [sid])
        self.assertEqual(rota[0]["place"], "Zona Nord")
        d = await (await self.client.post("/api/guard/rota/seen", json={"ids": [sid, 99999]}, headers=H)).json()
        self.assertEqual(d["seen"], 1)
        # un turno di un'altra guardia non si può segnare
        bruno_id = self.store.rota_list(self.at(0), self.at(7), bruno)[0]["id"]
        self.assertEqual((await (await self.client.post("/api/guard/rota/seen", json={"ids": [bruno_id]},
                                                        headers=H)).json())["seen"], 0)
        r = await self.client.get("/api/rota", params=week)
        self.assertEqual(r.status, 403)                              # la guardia non vede la pianificazione
        await self.as_sala()
        rows = (await (await self.client.get("/api/rota", params=week)).json())["shifts"]
        mine = next(x for x in rows if x["id"] == sid)
        self.assertIsNotNone(mine["seen_at"])
        self.assertEqual(mine["name"], "Anna Rossi")
        # cambiato dopo l'invio: torna da inviare e la guardia non lo vede finché non si rimanda
        r = await self.client.put(f"/api/rota/{sid}", json=dict(night, end=self.at(2, 7)), headers=H)
        self.assertEqual(r.status, 200, await r.text())
        self.assertIsNone((await r.json())["sent_at"])
        # salvato uguale: resta inviato
        await self.client.post("/api/rota/send", json=week, headers=H)
        r = await self.client.put(f"/api/rota/{sid}", json=dict(night, end=self.at(2, 7)), headers=H)
        self.assertIsNotNone((await r.json())["sent_at"])

    async def test_rota_copy_week_and_actual_service(self):
        await self.as_sala()
        anna = self.uid("anna")
        start = self.at(-1, -2)
        r = await self.client.post("/api/rota", json={"user_id": anna, "start": start, "end": self.at(-1, 6)}, headers=H)
        self.assertEqual(r.status, 200, await r.text())
        # servizio vero iniziato un'ora dopo l'inizio del turno
        self.store.shift_start(anna, "test", self.at(-1, -1))
        rows = (await (await self.client.get("/api/rota", params={"from": self.at(-2), "to": self.at(1)})).json())["shifts"]
        self.assertEqual(rows[0]["actual"]["started_at"], self.at(-1, -1))
        span = {"from": self.at(-3), "to": self.at(4)}
        d = await (await self.client.post("/api/rota/copy", json=span, headers=H)).json()
        self.assertEqual(d, {"copied": 1, "skipped": 0})
        d = await (await self.client.post("/api/rota/copy", json=span, headers=H)).json()
        self.assertEqual(d, {"copied": 0, "skipped": 1})               # c'è già: non si duplica
        rows = self.store.rota_list(self.at(5), self.at(8), anna)
        self.assertEqual(rows[0]["start_at"], self.at(6, -2))
        self.assertIsNone(rows[0]["sent_at"])
        r = await self.client.delete(f"/api/rota/{rows[0]['id']}", headers=H)
        self.assertEqual(r.status, 200)
        self.assertEqual(self.store.rota_list(self.at(5), self.at(8), anna), [])
