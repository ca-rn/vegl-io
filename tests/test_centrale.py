"""Funzioni da centrale operativa: orari, pattuglie, avvisi, diario, cruscotto, solleciti e notifiche push.
python -m unittest discover tests"""
import json
import os
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from aiohttp.test_utils import AioHTTPTestCase
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from siaip import auth, dc09, notify, schedule, webpush
from siaip.server import Config, Receiver, make_app
from siaip.store import Store

H = {"X-Requested-With": "siaip"}
UTC = timezone.utc
WEEK = {"1": ["08:00", "19:00"], "2": ["08:00", "19:00"], "3": ["08:00", "19:00"], "4": ["08:00", "19:00"],
        "5": ["08:00", "19:00"], "6": ["09:00", "12:30"], "7": None}


def frame(seq, account, data):
    return dc09.build_frame("SIA-DCS", seq, account, data).decode().strip("\n\r")


def last_monday() -> date:
    """Un lunedì già passato: le date simulate devono essere prima di adesso per i controlli anti-doppione."""
    t = date.today()
    return t - timedelta(days=t.weekday() + 7)


class ScheduleTest(unittest.TestCase):
    def setUp(self):
        raw, err = schedule.validate(WEEK)
        self.assertIsNone(err)
        self.sched = schedule.parse(raw)
        self.mon = date(2026, 12, 21)            # lunedì

    def at(self, d, hh, mm):
        return datetime(d.year, d.month, d.day, hh, mm, tzinfo=UTC)

    def test_validate(self):
        self.assertEqual(schedule.validate({})[0], "")
        self.assertEqual(schedule.validate({"1": None, "2": ""})[0], "")
        _, err = schedule.validate({"1": ["19:00", "08:00"]})
        self.assertIn("Lunedì", err)
        _, err = schedule.validate({"3": ["8", "19:00"]})
        self.assertIn("Mercoledì", err)
        self.assertEqual(schedule.validate("non json")[1], "Orari non validi")
        txt, err = schedule.validate_closed_days("25/12\n2026-08-14, 1/1")
        self.assertIsNone(err)
        self.assertEqual(txt.splitlines(), ["25/12", "2026-08-14", "01/01"])
        self.assertIsNotNone(schedule.validate_closed_days("32/1")[1])
        self.assertIsNotNone(schedule.validate_closed_days("2026-02-30")[1])

    def test_missed_closing_and_opening(self):
        late = self.at(self.mon, 19, 45)
        codes = [c for c, _, _ in schedule.periodic_checks(self.sched, set(), 30, False, "disarmed", late)]
        self.assertEqual(codes, ["NCL"])
        self.assertEqual(schedule.periodic_checks(self.sched, set(), 30, False, "armed", late), [])
        self.assertEqual(schedule.periodic_checks(self.sched, set(), 30, False, "disarmed", self.at(self.mon, 19, 20)), [])
        # mancata apertura solo se richiesta
        morning = self.at(self.mon, 8, 45)
        self.assertEqual(schedule.periodic_checks(self.sched, set(), 30, False, "armed", morning), [])
        codes = [c for c, _, _ in schedule.periodic_checks(self.sched, set(), 30, True, "armed", morning)]
        self.assertEqual(codes, ["NOP"])
        # stato non noto o giorno di chiusura: nessun controllo
        self.assertEqual(schedule.periodic_checks(self.sched, set(), 30, True, "", late), [])
        self.assertEqual(schedule.periodic_checks(self.sched, {"21/12"}, 30, False, "disarmed", late), [])
        self.assertEqual(schedule.periodic_checks(self.sched, set(), 30, False, "disarmed",
                                                  self.at(date(2026, 12, 27), 20, 0)), [])     # domenica

    def test_disarm_outside_hours(self):
        self.assertIsNone(schedule.disarm_outside(self.sched, set(), 30, self.at(self.mon, 7, 45)))
        self.assertIsNone(schedule.disarm_outside(self.sched, set(), 30, self.at(self.mon, 12, 0)))
        self.assertIn("08:00–19:00", schedule.disarm_outside(self.sched, set(), 30, self.at(self.mon, 3, 10)))
        self.assertIn("chiusura", schedule.disarm_outside(self.sched, set(), 30, self.at(date(2026, 12, 27), 10, 0)))
        self.assertIn("straordinaria", schedule.disarm_outside(self.sched, {"2026-12-21"}, 30, self.at(self.mon, 10, 0)))
        self.assertIsNone(schedule.disarm_outside(None, set(), 30, self.at(self.mon, 3, 0)))

    def test_describe_and_cameras(self):
        self.assertEqual(schedule.describe_day(self.sched, set(), self.mon, UTC), "aperto 08:00–19:00")
        self.assertEqual(schedule.describe_day(self.sched, {"21/12"}, self.mon, UTC), "giorno di chiusura")
        self.assertEqual(schedule.describe_day(None, set(), self.mon, UTC), "")
        cams = schedule.parse_cameras("Ingresso | https://nvr.example.com:8443\nhttps://cam2.example.com")
        self.assertEqual(cams[0], {"name": "Ingresso", "url": "https://nvr.example.com:8443"})
        self.assertEqual(cams[1]["name"], "Telecamera 2")
        self.assertIsNone(schedule.validate_cameras("Ingresso | https://nvr.example.com")[1])
        self.assertIsNotNone(schedule.validate_cameras("x | javascript:alert(1)")[1])
        self.assertIsNotNone(schedule.validate_cameras('x | https://a.b/"onmouseover=1')[1])


class WebPushTest(unittest.TestCase):
    def test_rfc8291_vector(self):
        """Esempio dell'appendice A della RFC 8291."""
        as_priv = ec.derive_private_key(int.from_bytes(webpush.unb64u("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"),
                                        ec.SECP256R1())
        out = webpush.encrypt(b"When I grow up, I want to be a watermelon",
                              "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
                              "BTBZMqHH6r4Tts7J_aSIgg", salt=webpush.unb64u("DGv6ra1nlYgDCS1FRnbzlw"), server_key=as_priv)
        self.assertEqual(webpush.b64u(out),
                         "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")

    def test_roundtrip_decrypt_like_a_phone(self):
        ua = ec.generate_private_key(ec.SECP256R1())
        ua_pub = ua.public_key().public_bytes(**webpush._PUB)
        auth_secret = os.urandom(16)
        msg = json.dumps({"title": "ALLARME · Villa", "body": "Zona 4 Ingresso"}).encode()
        body = webpush.encrypt(msg, webpush.b64u(ua_pub), webpush.b64u(auth_secret))
        salt, rs, idlen = body[:16], int.from_bytes(body[16:20], "big"), body[20]
        as_pub = body[21:21 + idlen]
        self.assertEqual((rs, idlen), (4096, 65))
        shared = ua.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_pub))
        ikm = webpush._hmac(webpush._hmac(auth_secret, shared), b"WebPush: info\x00" + ua_pub + as_pub + b"\x01")
        prk = webpush._hmac(salt, ikm)
        cek = webpush._hmac(prk, b"Content-Encoding: aes128gcm\x00\x01")[:16]
        nonce = webpush._hmac(prk, b"Content-Encoding: nonce\x00\x01")[:12]
        plain = AESGCM(cek).decrypt(nonce, body[21 + idlen:], None)
        self.assertEqual(plain, msg + b"\x02")

    def test_vapid_jwt_is_signed(self):
        v = webpush.Vapid()
        again = webpush.Vapid(v.pem())
        self.assertEqual(v.public, again.public)
        h = v.authorization("https://web.push.apple.com/QGx", "mailto:centrale@example.com")
        self.assertTrue(h.startswith("vapid t="))
        token, k = h[len("vapid t="):].split(", k=")
        self.assertEqual(k, v.public)
        head, claims, sig = token.split(".")
        c = json.loads(webpush.unb64u(claims))
        self.assertEqual(c["aud"], "https://web.push.apple.com")
        self.assertEqual(c["sub"], "mailto:centrale@example.com")
        self.assertLess(c["exp"] - datetime.now().timestamp(), 24 * 3600)
        raw = webpush.unb64u(sig)
        der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
        pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), webpush.unb64u(v.public))
        pub.verify(der, f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))    # solleva se non valida

    def test_only_real_push_services(self):
        ok = ["https://web.push.apple.com/abc", "https://fcm.googleapis.com/fcm/send/x",
              "https://updates.push.services.mozilla.com/wpush/v2/x", "https://wns2-par02p.notify.windows.com/w/?token=x"]
        bad = ["http://web.push.apple.com/abc", "https://push.apple.com.evil.example/x", "https://evil.example/x",
               "https://127.0.0.1/x", "javascript:alert(1)", ""]
        self.assertTrue(all(webpush.endpoint_allowed(u) for u in ok))
        self.assertFalse(any(webpush.endpoint_allowed(u) for u in bad))

    def test_push_text(self):
        p = notify.format_push({"id": 7, "category": "alarm", "site": "Villa", "description": "Furto",
                                "zone": "4", "zone_name": "Ingresso", "area": "", "area_name": ""}, "⏰ ")
        self.assertTrue(p["title"].startswith("⏰ "))
        self.assertIn("Villa", p["title"])
        self.assertIn("Zona 4", p["body"])
        self.assertEqual(p["url"], "/#ev=7")


class CentraleTest(AioHTTPTestCase):
    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        cfgfile = Path(self.tmp.name) / "config.toml"
        cfgfile.write_text('[storage]\ndb = "t.db"\n')
        self.cfg = Config(str(cfgfile))
        self.store = Store(self.cfg.db)
        self.store.set_settings({"mfa_privileged": False})
        self.store.create_user("capo", auth.hash_password("password-capo"), "admin", "Capo Turno")
        self.store.create_user("oper", auth.hash_password("password-oper"), "operator", "Mario Rossi")
        self.rx = Receiver(self.cfg, self.store)
        return make_app(self.rx, self.cfg)

    async def asyncTearDown(self):
        await super().asyncTearDown()
        self.store.close()
        self.tmp.cleanup()

    async def login(self, user, pw):
        r = await self.client.post("/api/login", json={"username": user, "password": pw}, headers=H)
        self.assertEqual(r.status, 200)

    async def get(self, path):
        r = await self.client.get(path)
        self.assertEqual(r.status, 200, path)
        return await r.json()

    async def post(self, path, body=None, status=200):
        r = await self.client.post(path, json=body or {}, headers=H)
        self.assertEqual(r.status, status, f"{path}: {await r.text()}")
        return await r.json()

    async def test_notices_dispatch_journal_dashboard(self):
        cid = self.store.save_customer({"account": "77", "name": "Gioielleria", "zones": [{"number": "4", "name": "Vetrina"}]})
        self.rx.reload_customers()
        await self.login("oper", "password-oper")
        # avvisi temporanei (anche l'operatore li può mettere)
        await self.post(f"/api/customers/{cid}/notices", {"text": ""}, 400)
        n1 = await self.post(f"/api/customers/{cid}/notices", {"text": "Cliente in ferie, chiavi dal vicino", "hours": 24})
        n2 = await self.post(f"/api/customers/{cid}/notices", {"text": "Cane libero in giardino", "hours": 0})
        self.assertIsNotNone(n1["until"])
        self.assertIsNone(n2["until"])
        self.assertEqual(len((await self.get(f"/api/customers/{cid}"))["notices"]), 2)
        self.assertEqual((await self.client.delete(f"/api/notices/{n1['id']}", headers=H)).status, 200)
        dash = await self.get("/api/dashboard")
        self.assertEqual([n["text"] for n in dash["notices"]], ["Cane libero in giardino"])
        self.assertEqual(dash["notices"][0]["name"], "Gioielleria")
        # un avviso scaduto non compare più
        self.store.db.execute("UPDATE notices SET until='2000-01-01T00:00:00+00:00'")
        self.store.db.commit()
        self.assertEqual((await self.get("/api/dashboard"))["notices"], [])

        # allarme -> pattuglia inviata, arrivata, intervento concluso
        self.rx.handle_frame(frame(1, "77", "Nri1/BA04"), "1.1.1.1:1")
        eid = (await self.get("/api/events?unacked=1"))[0]["id"]
        await self.post(f"/api/events/{eid}/dispatch", {"patrol": " "}, 400)
        d = await self.post(f"/api/events/{eid}/dispatch", {"patrol": "Pattuglia 1"})
        self.assertEqual((d["patrol"], d["sent_by"], d["site"]), ("Pattuglia 1", "oper", "Gioielleria"))
        self.assertEqual(len((await self.get("/api/dashboard"))["dispatches"]), 1)
        d = await self.post(f"/api/dispatches/{d['id']}/arrive")
        self.assertIsNotNone(d["arrived_at"])
        d = await self.post(f"/api/dispatches/{d['id']}/end", {"report": "Finestra chiusa, tutto in ordine"})
        self.assertEqual(d["report"], "Finestra chiusa, tutto in ordine")
        await self.post("/api/dispatches/999/arrive", status=404)
        self.assertEqual((await self.get("/api/dashboard"))["dispatches"], [])
        inc = await self.get(f"/api/events/{eid}")
        self.assertEqual(len(inc["dispatches"]), 1)
        self.assertEqual([n["kind"] for n in inc["notes"]], ["dispatch", "dispatch", "dispatch"])
        rep = await self.get("/api/report?category=attention")
        self.assertEqual(rep["stats"]["dispatches"], 1)
        self.assertIsNotNone(rep["stats"]["avg_arrival_seconds"])
        self.assertEqual(rep["stats"]["by_site"][0]["site"], "Gioielleria")
        self.assertEqual(rep["stats"]["by_site"][0]["open"], 1)

        # cruscotto e calendario
        dash = await self.get("/api/dashboard")
        self.assertGreaterEqual(dash["today"]["events"], 1)
        self.assertEqual(dash["today"]["alarms"], 1)
        days = await self.get("/api/stats/days")
        self.assertEqual(len(days), 7)
        self.assertEqual(sum(d["alarms"] for d in days), 1)
        self.assertEqual(len(await self.get("/api/stats/days?start=2026-12-01&days=31")), 31)
        self.assertEqual((await self.client.get("/api/stats/days?start=ieri")).status, 400)

        # diario di centrale: ognuno toglie le sue note, l'amministratore tutte
        j = await self.post("/api/journal", {"text": "Consegne: chiavi Gioielleria in cassaforte"})
        await self.post("/api/journal", {"text": "  "}, 400)
        self.assertEqual((await self.get("/api/journal"))[0]["user"], "oper")
        await self.login("capo", "password-capo")
        mine = await self.post("/api/journal", {"text": "Nota del capo turno"})
        await self.login("oper", "password-oper")
        self.assertEqual((await self.client.delete(f"/api/journal/{mine['id']}", headers=H)).status, 403)
        self.assertEqual((await self.client.delete(f"/api/journal/{j['id']}", headers=H)).status, 200)
        await self.login("capo", "password-capo")
        self.assertEqual((await self.client.delete(f"/api/journal/{mine['id']}", headers=H)).status, 200)
        self.assertEqual(await self.get("/api/journal"), [])
        actions = {a["action"] for a in await self.get("/api/audit")}
        self.assertTrue({"avviso_aggiunto", "avviso_tolto", "pattuglia_inviata", "pattuglia_arrivata",
                         "intervento_concluso", "diario", "diario_tolto"} <= actions)

    async def test_new_api_requires_login(self):
        for path in ("/api/dashboard", "/api/stats/days", "/api/journal", "/api/push/key"):
            self.assertEqual((await self.client.get(path)).status, 401, path)
        self.assertEqual((await self.client.get("/sw.js")).status, 200)    # il service worker è pubblico

    async def test_customer_schedule_and_cameras(self):
        await self.login("capo", "password-capo")
        body = {"account": "55", "name": "Supermercato", "schedule": WEEK, "closed_days": "25/12\n1/1",
                "schedule_grace": 20, "check_open": True, "cameras": "Casse | https://nvr.example.com:8443"}
        bad = dict(body, schedule={"1": ["19:00", "08:00"]})
        self.assertIn("Lunedì", (await self.post("/api/customers", bad, 400))["error"])
        await self.post("/api/customers", dict(body, cameras="Casse | ftp://x"), 400)
        await self.post("/api/customers", dict(body, schedule_grace=9999), 400)
        c = await self.post("/api/customers", body)
        got = await self.get(f"/api/customers/{c['id']}")
        self.assertEqual(json.loads(got["schedule"])["6"], ["09:00", "12:30"])
        self.assertEqual(got["closed_days"], "25/12\n01/01")
        self.assertEqual((got["schedule_grace"], got["check_open"]), (20, 1))
        self.assertEqual(got["camera_list"], [{"name": "Casse", "url": "https://nvr.example.com:8443"}])
        self.assertIn("today", got)
        # salvare senza i campi nuovi non cancella gli orari (vecchie pagine)
        await self.client.put(f"/api/customers/{c['id']}", json={"account": "55", "name": "Supermercato Centro"}, headers=H)
        self.assertTrue((await self.get(f"/api/customers/{c['id']}"))["schedule"])

    async def test_schedule_checks_and_off_hours_disarm(self):
        sched = json.dumps(WEEK)
        self.store.save_customer({"account": "61", "name": "Negozio A", "schedule": sched, "schedule_grace": 30})
        self.store.save_customer({"account": "62", "name": "Negozio B", "schedule": sched, "schedule_grace": 30})
        self.store.save_customer({"account": "63", "name": "Negozio C", "schedule": sched, "schedule_grace": 30,
                                  "check_open": True})
        self.rx.reload_customers()
        mon = last_monday()
        at = lambda h, m: datetime(mon.year, mon.month, mon.day, h, m, tzinfo=self.rx.tz)   # noqa: E731

        # A: disinserito alle 22 -> "disinserimento fuori orario", e niente doppione di mancato inserimento
        self.rx.now_local = lambda: at(22, 0)
        self.rx.handle_frame(frame(1, "61", "Nri1/OP01"), "1.1.1.1:1")
        ev = self.store.list_events(account="61")
        self.assertEqual([e["code"] for e in ev][:2], ["OFH", "OP"])
        self.assertEqual(ev[0]["category"], "schedule")
        self.assertIn("08:00–19:00", ev[0]["description"])
        self.assertEqual(ev[0]["user"], "1")
        self.rx.check_schedules()
        self.assertFalse(any(e["code"] == "NCL" for e in self.store.list_events(account="61")))

        # B: disinserito in orario, alle 19:45 ancora disinserito -> mancato inserimento, una volta sola
        self.rx.now_local = lambda: at(11, 0)
        self.rx.handle_frame(frame(2, "62", "Nri1/OP01"), "1.1.1.1:1")
        self.assertEqual([e["code"] for e in self.store.list_events(account="62")], ["OP"])
        self.rx.now_local = lambda: at(19, 45)
        self.rx.check_schedules()
        self.rx.check_schedules()
        ncl = [e for e in self.store.list_events(account="62") if e["code"] == "NCL"]
        self.assertEqual(len(ncl), 1)
        self.assertIn("19:00", ncl[0]["description"])

        # C: ancora inserito alle 8:45 con controllo apertura -> mancata apertura
        self.rx.now_local = lambda: at(6, 0)
        self.rx.handle_frame(frame(3, "63", "Nri1/CL01"), "1.1.1.1:1")
        self.rx.now_local = lambda: at(8, 45)
        self.rx.check_schedules()
        self.assertTrue(any(e["code"] == "NOP" for e in self.store.list_events(account="63")))
        # le anomalie di orario sono allarmi da gestire
        pend = {e["code"] for e in self.store.list_events(unacked_only=True)}
        self.assertTrue({"OFH", "NCL", "NOP"} <= pend)

    async def test_escalation_and_restore(self):
        self.store.save_customer({"account": "70", "name": "Villa", "zones": [{"number": "4", "name": "Ingresso"}]})
        self.rx.reload_customers()
        self.store.set_settings({"escalation_minutes": 2})
        self.rx.reload_settings()
        self.rx.handle_frame(frame(1, "70", "Nri1/BA04"), "1.1.1.1:1")
        self.rx.handle_frame(frame(2, "70", "Nri1/BA05"), "1.1.1.1:1")
        a4, a5 = sorted(self.store.list_events(unacked_only=True), key=lambda e: e["zone"])
        self.rx.check_escalation()                        # appena arrivati: niente sollecito
        self.assertIsNone(self.store.get_event(a4["id"])["escalated_at"])
        old = (datetime.now(UTC) - timedelta(minutes=5)).isoformat(timespec="seconds")
        self.store.db.execute("UPDATE events SET received_at=?", (old,))
        self.store.db.commit()
        self.store.take(a5["id"], "oper")                 # chi è già in gestione non viene sollecitato
        self.rx.check_escalation()
        self.rx.check_escalation()
        self.assertIsNotNone(self.store.get_event(a4["id"])["escalated_at"])
        self.assertIsNone(self.store.get_event(a5["id"])["escalated_at"])
        self.assertEqual([n["kind"] for n in self.store.notes(a4["id"])], ["escalation"])
        # ripristino della zona 4: si vede sull'allarme della zona 4, non sulla 5
        self.rx.handle_frame(frame(3, "70", "Nri1/BR04"), "1.1.1.1:1")
        self.assertIsNotNone(self.store.get_event(a4["id"])["restored_at"])
        self.assertIsNone(self.store.get_event(a5["id"])["restored_at"])

    async def test_settings_for_operations(self):
        await self.login("capo", "password-capo")
        r = await self.client.put("/api/settings", json={"escalation_minutes": 500}, headers=H)
        self.assertEqual(r.status, 400)
        r = await self.client.put("/api/settings", json={"timezone": "Marte/Base"}, headers=H)
        self.assertEqual(r.status, 400)
        r = await self.client.put("/api/settings", json={"escalation_minutes": "5", "timezone": "Europe/Rome",
                                                         "patrols": " Pattuglia 1 \n\n Guardia Rossi ",
                                                         "push_enabled": False}, headers=H)
        self.assertEqual(r.status, 200)
        s = await r.json()
        self.assertEqual((s["escalation_minutes"], s["patrols"], s["push_enabled"]), (5, "Pattuglia 1\nGuardia Rossi", False))
        self.assertNotIn("vapid_private", s)               # la chiave privata non esce mai
        meta = await self.get("/api/meta")
        self.assertEqual(meta["patrols"], ["Pattuglia 1", "Guardia Rossi"])
        self.assertEqual(len(meta["days"]), 7)

    async def test_push_subscription_flow(self):
        await self.login("oper", "password-oper")
        key = await self.get("/api/push/key")
        self.assertEqual(len(webpush.unb64u(key["key"])), 65)
        self.assertTrue(key["enabled"])
        ua = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(**webpush._PUB)
        sub = {"endpoint": "https://web.push.apple.com/QGx123", "keys": {"p256dh": webpush.b64u(ua),
                                                                          "auth": webpush.b64u(os.urandom(16))}}
        await self.post("/api/push/subscribe", {"subscription": dict(sub, endpoint="https://evil.example/x")}, 400)
        await self.post("/api/push/subscribe", {"subscription": dict(sub, keys={"p256dh": "AAAA", "auth": "AAAA"})}, 400)
        await self.post("/api/push/subscribe", {"subscription": sub})
        await self.post("/api/push/subscribe", {"subscription": sub})          # la stessa iscrizione non si duplica
        self.assertEqual(len(self.store.list_push_subs("oper")), 1)

        sent = []

        async def fake_send(vapid, subs, message, subject, urgency="high"):
            sent.append((message, subject, [s["endpoint"] for s in subs]))
            return len(subs), [], []
        with mock.patch.object(webpush, "send_all", fake_send):
            r = await self.post("/api/push/test")
            self.assertEqual(r["sent"], 1)
            # un allarme vero arriva come notifica push
            self.store.save_customer({"account": "90", "name": "Farmacia"})
            self.rx.reload_customers()
            self.rx.handle_frame(frame(1, "90", "Nri1/PA01"), "1.1.1.1:1")
            for t in list(self.rx.tasks):
                await t
        self.assertEqual(sent[0][1], "mailto:centrale@example.com")
        self.assertTrue(any("Farmacia" in m["title"] for m, _, _ in sent))

        async def gone_send(vapid, subs, message, subject, urgency="high"):
            return 0, [], [s["endpoint"] for s in subs]
        with mock.patch.object(webpush, "send_all", gone_send):
            await self.post("/api/push/test", status=400)                       # iscrizione scaduta: tolta
        self.assertEqual(self.store.list_push_subs("oper"), [])
        await self.post("/api/push/subscribe", {"subscription": sub})
        await self.post("/api/push/unsubscribe", {"endpoint": sub["endpoint"]})
        self.assertEqual(self.store.list_push_subs(), [])

    async def test_presence_list(self):
        self.rx.clients = {object(): {"username": "oper", "full_name": "Mario Rossi"},
                           object(): {"username": "capo", "full_name": "Capo Turno"},
                           object(): {"username": "oper", "full_name": "Mario Rossi"}}
        self.assertEqual([o["username"] for o in self.rx.presence_info()], ["capo", "oper"])
        self.rx.clients = {}


if __name__ == "__main__":
    unittest.main()
