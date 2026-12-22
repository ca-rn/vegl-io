"""Novità 1.3: rapporto al cliente, posizione dall'indirizzo, codice di riserva all'accesso, supporto e firma
della guardia. Niente invii veri: email, SMS/WhatsApp e servizio di posizione sono sostituiti nei test."""
import asyncio
import base64
import re
import tempfile
import unittest
from pathlib import Path
from zoneinfo import ZoneInfo

from aiohttp.test_utils import AioHTTPTestCase

from siaip import auth, geocode, notify, report
from siaip.server import Centrale, Config, make_app
from siaip.store import Store

H = {"X-Requested-With": "siaip"}
SID = "AC" + "0123456789abcdef" * 2
# PNG vero (1x1 bianco): la firma è controllata dai primi byte
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAAAAAA6fptVAAAACklEQVR4nGP4DwABAQEAWk1v8QAAAABJRU5ErkJggg==")


class ReportBuildTest(unittest.TestCase):
    def test_report_leaves_out_private_data(self):
        ev = {"id": 1, "category": "alarm", "description": "Allarme furto", "zone": "3", "site": "Villa",
              "received_at": "2026-12-20T21:04:00+00:00", "acked_at": "2026-12-20T21:40:00+00:00"}
        cust = {"name": "Villa Nord", "address": "Via Roma 1", "city": "Rimini", "keyword": "parolasegreta",
                "procedure": "Chiamare il titolare al 333", "key_code": "K47"}
        disp = [{"sent_at": "2026-12-20T21:06:00+00:00", "arrived_at": "2026-12-20T21:15:00+00:00",
                 "ended_at": "2026-12-20T21:30:00+00:00", "patrol": "Anna Rossi", "report": "Porta chiusa",
                 "lat": 44.1, "lon": 12.5}]
        r = report.build(ev, cust, disp, "Falso allarme", "cliente avvisato", "Centrale Test", ZoneInfo("Europe/Rome"))
        whole = r["subject"] + r["text"] + r["short"]
        for secret in ("parolasegreta", "Chiamare il titolare", "Anna", "K47", "44.1"):
            self.assertNotIn(secret, whole)
        self.assertIn("Porta chiusa", r["text"])
        self.assertIn("sul posto alle 22:15", r["text"])           # ora italiana
        self.assertIn("Falso allarme", r["short"])
        self.assertLessEqual(len(r["short"]), report.SHORT_MAX)

    def test_recipients_are_checked(self):
        self.assertEqual(report.norm_phone("333 123 4567"), "+393331234567")
        self.assertEqual(report.norm_phone("+41 79 123 45 67"), "+41791234567")
        self.assertIsNone(report.norm_phone("12"))
        to = report.recipients({"report_emails": "a@example.com, nonvalida, b@example.org",
                                "report_phones": "333 1234567", "report_whatsapp": ""}, "+39")
        self.assertEqual(to["email"], ["a@example.com", "b@example.org"])
        self.assertEqual(to["sms"], ["+393331234567"])
        self.assertEqual(to["whatsapp"], [])

    def test_geocoder_picks_only_the_right_city(self):
        res = [{"lat": "45.1", "lon": "9.1", "display_name": "Via Roma, Milano", "address": {"city": "Milano"}},
               {"lat": "44.06", "lon": "12.56", "display_name": "Via Roma 1, Rimini", "addresstype": "building",
                "address": {"city": "Rimini", "house_number": "1"}}]
        found = geocode.pick(res, "rimini", "Via Roma 1")
        self.assertEqual((found["lat"], found["lon"], found["approx"]), (44.06, 12.56, False))
        self.assertIsNone(geocode.pick(res[:1], "Rimini", "Via Roma 1"))
        self.assertTrue(geocode.url_ok("https://nominatim.openstreetmap.org/search"))
        self.assertFalse(geocode.url_ok("http://nominatim.openstreetmap.org/search"))
        self.assertEqual(geocode.address_key("Via  Roma, 1", "Forlì"), geocode.address_key("via roma 1", "FORLI"))


class ReportFlowTest(AioHTTPTestCase):
    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        cfgfile = Path(self.tmp.name) / "config.toml"
        cfgfile.write_text('[receiver]\nmode = "integrato"\nport = 47125\n[storage]\ndb = "t.db"\n')
        self.cfg = Config(str(cfgfile))
        self.store = Store(self.cfg.db)
        self.store.set_settings({"mfa_privileged": False, "smtp_host": "smtp.example.com", "email_from": "c@example.com",
                                 "twilio_sid": SID, "twilio_token": "finto", "twilio_sms_from": "+15005550006",
                                 "twilio_whatsapp_from": "+15005550006", "push_enabled": False})
        self.store.create_user("capo", auth.hash_password("password-capo"), "admin", "Capo")
        self.store.create_user("sala", auth.hash_password("password-sala"), "operator", "Sala")
        gid = self.store.get_group(key="guard")["id"]
        self.store.create_user("anna", auth.hash_password("password-anna"), gid, "Anna Rossi")
        self.store.save_customer({"account": "AB12", "name": "Villa Nord", "address": "Via Roma 1", "city": "Rimini",
                                  "keyword": "segreta", "zones": [], "users": [], "key_code": "K47",
                                  "contact_list": [{"name": "Mario", "phone": "333"}],
                                  "report_emails": "titolare@example.com", "report_phones": "333 1234567",
                                  "report_whatsapp": "", "report_auto": 0})
        self.store.save_customer({"account": "CD34", "name": "Negozio Sud", "zones": [], "users": []})
        self.ev = self.store.add_event(account="AB12", site="Villa Nord", protocol="SIA-DCS", code="BA",
                                       description="Allarme furto", category="alarm", zone="7")
        self.sent = []          # tutto quello che sarebbe partito
        self._orig = (notify.send_email, report.send_twilio)

        async def fake_email(cfg, subject, body, to=None, attachments=None):
            self.sent.append(("email", to, subject, body, attachments))
            return []

        async def fake_twilio(cfg, channel, to, text, timeout=20):
            self.sent.append((channel, to, "", text, None))
            return None
        notify.send_email, report.send_twilio = fake_email, fake_twilio
        self.rx = Centrale(self.cfg, self.store)
        return make_app(self.rx, self.cfg)

    async def asyncTearDown(self):
        notify.send_email, report.send_twilio = self._orig
        await super().asyncTearDown()
        self.store.close()
        self.tmp.cleanup()

    async def login(self, name):
        self.client.session.cookie_jar.clear()
        r = await self.client.post("/api/login", json={"username": name, "password": f"password-{name}"}, headers=H)
        self.assertEqual(r.status, 200, await r.text())
        return await r.json()

    def uid(self, name):
        return self.store.get_user(username=name)["id"]

    # ------------------------------------------------------------------ rapporto al cliente
    async def test_report_only_to_customer_recipients(self):
        await self.login("sala")
        r = await self.client.get(f"/api/events/{self.ev['id']}/report")
        self.assertEqual(r.status, 200, await r.text())
        d = await r.json()
        self.assertEqual(d["recipients"]["email"], ["titolare@example.com"])
        self.assertEqual(d["recipients"]["sms"], ["+393331234567"])
        self.assertTrue(d["channels"]["sms"])
        self.assertNotIn("segreta", d["text"])
        # un indirizzo che non è nella scheda non riceve niente
        r = await self.client.post(f"/api/events/{self.ev['id']}/report", headers=H, json={
            "subject": "Rapporto", "text": "Tutto in ordine", "short": "Tutto ok",
            "to": [{"channel": "email", "to": "altro@example.com"}]})
        self.assertEqual(r.status, 400)
        self.assertEqual(self.sent, [])
        r = await self.client.post(f"/api/events/{self.ev['id']}/report", headers=H, json={
            "subject": "Rapporto", "text": "Tutto in ordine", "short": "Tutto ok",
            "to": [{"channel": "email", "to": "titolare@example.com"}, {"channel": "sms", "to": "+393331234567"},
                   {"channel": "email", "to": "altro@example.com"}, {"channel": "whatsapp", "to": "+393331234567"}]})
        self.assertEqual(r.status, 200, await r.text())
        self.assertEqual([(s[0], s[1]) for s in self.sent], [("email", "titolare@example.com"),
                                                              ("sms", "+393331234567")])
        self.assertEqual(self.sent[1][3], "Tutto ok")               # l'SMS porta il testo breve
        rows = self.store.list_customer_reports(self.ev["id"])
        self.assertEqual([(x["channel"], x["ok"], x["auto"]) for x in rows], [("email", 1, 0), ("sms", 1, 0)])
        notes = " ".join(n["text"] for n in self.store.notes(self.ev["id"]))
        self.assertIn("Rapporto inviato al cliente", notes)

    async def test_report_respects_operator_scope(self):
        gid = self.store.save_group({"name": "Solo Sud", "perms": ["events.view", "events.handle"], "accounts": ["CD34"]})
        self.store.create_user("sud", auth.hash_password("password-sud"), gid, "Sud")
        await self.login("sud")
        self.assertEqual((await self.client.get(f"/api/events/{self.ev['id']}/report")).status, 404)
        r = await self.client.post(f"/api/events/{self.ev['id']}/report", headers=H, json={
            "text": "x", "to": [{"channel": "email", "to": "titolare@example.com"}]})
        self.assertEqual(r.status, 404)
        self.assertEqual(self.sent, [])

    async def test_auto_report_once_after_close(self):
        c = self.store.customer_by_account("AB12")
        self.store.save_customer({"report_auto": 1}, c["id"])
        self.rx.reload_customers()
        await self.login("sala")
        disp = await (await self.client.post(f"/api/events/{self.ev['id']}/dispatch",
                                             json={"guard_id": self.uid("anna")}, headers=H)).json()
        # chiuso con la guardia ancora in giro: niente rapporto
        r = await self.client.post(f"/api/events/{self.ev['id']}/close", json={"outcome": "false", "note": "nota interna per la sala"},
                                   headers=H)
        self.assertEqual(r.status, 200, await r.text())
        await asyncio.sleep(0.1)
        self.assertEqual(self.sent, [])
        await self.login("anna")
        r = await self.client.post(f"/api/guard/jobs/{disp['id']}/end", json={"report": "Porta chiusa"}, headers=H)
        self.assertEqual(r.status, 200, await r.text())
        await asyncio.sleep(0.2)
        self.assertEqual(sorted(s[0] for s in self.sent), ["email", "sms"])
        self.assertIn("Porta chiusa", self.sent[0][3])
        self.assertNotIn("Anna", self.sent[0][3])
        self.assertNotIn("nota interna", self.sent[0][3])           # nessuno lo rivede: niente note della sala
        self.rx.maybe_auto_report(self.ev["id"])                     # una volta sola
        await asyncio.sleep(0.1)
        self.assertEqual(len(self.sent), 2)
        self.assertTrue(all(x["auto"] for x in self.store.list_customer_reports(self.ev["id"])))

    async def test_no_auto_report_for_test_systems(self):
        c = self.store.customer_by_account("AB12")
        self.store.save_customer({"report_auto": 1}, c["id"])
        ev = self.store.add_event(account="AB12", site="Villa Nord", protocol="SIA-DCS", code="BA",
                                  description="Prova", category="alarm", zone="1", in_test=1)
        self.rx.reload_customers()
        self.rx.maybe_auto_report(ev["id"])
        await asyncio.sleep(0.1)
        self.assertEqual(self.sent, [])

    # ------------------------------------------------------------------ posizione dall'indirizzo
    async def test_geocode_rules(self):
        asked = []

        async def lookup(url, street, city, country):
            asked.append((street, city))
            if street == "Via Nessuna 9":
                return None
            return {"lat": 44.06, "lon": 12.56, "label": f"{street}, {city}", "approx": False}
        self.rx.geocoder.lookup = lookup
        self.store.save_customer({"account": "EF56", "name": "Bar", "address": "Corso 2", "city": "Riccione",
                                  "lat": 43.99, "lon": 12.65, "zones": [], "users": []})   # scritta a mano
        n = await self.rx.geocode_pending()
        self.assertEqual(n, 1)
        self.assertEqual(asked, [("Via Roma 1", "Rimini")])           # solo via e città, mai altro
        c = self.store.customer_by_account("AB12")
        self.assertEqual((c["lat"], c["pos_source"]), (44.06, "auto"))
        self.assertEqual(self.store.customer_by_account("EF56")["lat"], 43.99)
        self.assertEqual(await self.rx.geocode_pending(), 0)          # già cercato: non si ricerca
        self.assertEqual(len(asked), 1)
        # la guardia sul posto corregge la posizione calcolata
        self.assertTrue(self.store.set_customer_position("AB12", 44.07, 12.57))
        self.assertEqual(self.store.customer_by_account("AB12")["pos_source"], "guard")
        self.assertFalse(self.store.set_customer_position("EF56", 1.0, 1.0))   # quella scritta a mano resta
        # indirizzo cambiato su una posizione calcolata e non trovato: la vecchia posizione si toglie
        self.store.save_customer({"account": "GH78", "name": "Casa", "address": "Via Roma 1", "city": "Rimini",
                                  "zones": [], "users": []})
        await self.rx.geocode_pending()
        g = self.store.customer_by_account("GH78")
        self.store.save_customer({"address": "Via Nessuna 9"}, g["id"])
        await self.rx.geocode_pending()
        self.assertIsNone(self.store.customer_by_account("GH78")["lat"])

    async def test_geocode_button_needs_customer_edit(self):
        async def lookup(url, street, city, country):
            return {"lat": 44.06, "lon": 12.56, "label": "Via Roma 1, Rimini", "approx": True}
        self.rx.geocoder.lookup = lookup
        await self.login("sala")
        r = await self.client.post("/api/geocode", json={"address": "Via Roma 1", "city": "Rimini"}, headers=H)
        self.assertEqual(r.status, 403)
        await self.login("capo")
        r = await self.client.post("/api/geocode", json={"address": "Via Roma 1", "city": "Rimini"}, headers=H)
        self.assertEqual(r.status, 200, await r.text())
        self.assertTrue((await r.json())["approx"])
        self.store.set_settings({"geocoder_url": ""})
        self.rx.reload_settings()
        r = await self.client.post("/api/geocode", json={"address": "Via Roma 1", "city": "Rimini"}, headers=H)
        self.assertEqual(r.status, 400)

    # ------------------------------------------------------------------ codice di riserva all'accesso
    async def enable_totp(self, name):
        await self.login(name)
        secret = (await (await self.client.post("/api/me/2fa/setup", headers=H)).json())["secret"]
        r = await self.client.post("/api/me/2fa/enable", json={"password": f"password-{name}",
                                                               "code": auth.totp_now(secret)}, headers=H)
        self.assertEqual(r.status, 200, await r.text())
        return secret

    async def test_backup_code_by_email(self):
        await self.enable_totp("capo")
        r = await self.client.post("/api/me/contacts", json={"mfa_email": "capo@example.com", "password": "sbagliata"},
                                   headers=H)
        self.assertEqual(r.status, 400)
        r = await self.client.post("/api/me/contacts", json={"mfa_email": "capo@example.com",
                                                             "password": "password-capo"}, headers=H)
        self.assertEqual(r.status, 200, await r.text())
        d = await self.login("capo")
        self.assertTrue(d["need_2fa"])
        self.assertEqual([c["channel"] for c in d["fallback"]], ["email"])
        self.assertNotIn("capo@example.com", str(d["fallback"]))       # recapito mascherato
        t = d["ticket"]
        r = await self.client.post("/api/login/2fa/send", json={"ticket": t, "channel": "sms"}, headers=H)
        self.assertEqual(r.status, 400)                                # nessun cellulare impostato
        r = await self.client.post("/api/login/2fa/send", json={"ticket": t, "channel": "email"}, headers=H)
        self.assertEqual(r.status, 200, await r.text())
        self.assertEqual(self.sent[-1][1], "capo@example.com")
        code = re.search(r"\b(\d{6})\b", self.sent[-1][3]).group(1)
        r = await self.client.post("/api/login/2fa/send", json={"ticket": t, "channel": "email"}, headers=H)
        self.assertEqual(r.status, 429)                                # troppo presto per un altro
        wrong = "000000" if code != "000000" else "111111"
        r = await self.client.post("/api/login/2fa", json={"ticket": t, "code": wrong}, headers=H)
        self.assertEqual(r.status, 401)
        r = await self.client.post("/api/login/2fa", json={"ticket": t, "code": code}, headers=H)
        self.assertEqual(r.status, 200, await r.text())
        self.assertEqual((await self.client.get("/api/me")).status, 200)
        acts = [a["action"] for a in self.store.list_audit(limit=50)]
        self.assertIn("2fa_codice_riserva", acts)

    async def test_backup_code_can_be_switched_off(self):
        await self.enable_totp("capo")
        await self.client.post("/api/me/contacts", json={"mfa_email": "capo@example.com",
                                                         "password": "password-capo"}, headers=H)
        self.store.set_settings({"mfa_fallback": False})
        self.rx.reload_settings()
        d = await self.login("capo")
        self.assertEqual(d["fallback"], [])
        r = await self.client.post("/api/login/2fa/send", json={"ticket": d["ticket"], "channel": "email"}, headers=H)
        self.assertEqual(r.status, 400)
        self.assertEqual(self.sent, [])

    # ------------------------------------------------------------------ guardia: chiave, supporto, firma
    async def test_guard_key_support_and_signature(self):
        await self.login("sala")
        disp = await (await self.client.post(f"/api/events/{self.ev['id']}/dispatch",
                                             json={"guard_id": self.uid("anna")}, headers=H)).json()
        await self.login("anna")
        st = await (await self.client.get("/api/guard/state")).json()
        self.assertEqual(st["api"], 4)
        self.assertTrue(st["report_choices"])
        self.assertEqual(st["jobs"][0]["place"]["key_code"], "")      # prima di accettare: niente chiave
        r = await self.client.post(f"/api/guard/jobs/{disp['id']}/accept", json={}, headers=H)
        self.assertEqual((await r.json())["place"]["key_code"], "K47")
        self.assertEqual((await r.json())["place"]["contacts"][0]["name"], "Mario")
        r = await self.client.post(f"/api/guard/jobs/{disp['id']}/support", json={"note": "porta forzata"}, headers=H)
        self.assertEqual(r.status, 200, await r.text())
        self.assertIsNotNone((await r.json())["support_at"])
        notes = " ".join(n["text"] for n in self.store.notes(self.ev["id"]))
        self.assertIn("porta forzata", notes)
        bad = base64.b64encode(b"GIF89a" + b"0" * 20).decode()
        r = await self.client.post(f"/api/guard/jobs/{disp['id']}/end",
                                   json={"report": "Porta chiusa", "signature": bad}, headers=H)
        self.assertEqual(r.status, 400)                               # solo PNG
        r = await self.client.post(f"/api/guard/jobs/{disp['id']}/end",
                                   json={"report": "Porta chiusa", "signature": base64.b64encode(PNG).decode()},
                                   headers=H)
        self.assertEqual(r.status, 200, await r.text())
        job = await r.json()
        self.assertTrue(job["signed"])
        self.assertEqual(job["place"]["key_code"], "")               # concluso: la chiave sparisce
        d = self.store.list_dispatches(event_id=self.ev["id"])[0]
        m = self.store.get_media(d["signature_id"])
        self.assertEqual(m["mime"], "image/png")
        self.assertEqual((self.rx.smtp.media_dir / m["path"]).read_bytes(), PNG)
        r = await self.client.post(f"/api/guard/jobs/{disp['id']}/support", json={}, headers=H)
        self.assertEqual(r.status, 400)                               # concluso: niente supporto
        # al cliente gli allegati arrivano con nomi neutri: il nome della guardia non esce
        media = self.rx.smtp.media_dir
        media.mkdir(parents=True, exist_ok=True)
        (media / "posto.jpg").write_bytes(b"\xff\xd8\xff" + b"0" * 20)
        foto = self.store.add_media_item(self.ev["id"], {"name": "Foto di Anna Rossi.jpg", "mime": "image/jpeg",
                                                          "size": 23, "path": "posto.jpg"})
        await self.login("sala")
        r = await self.client.post(f"/api/events/{self.ev['id']}/report", headers=H, json={
            "subject": "Rapporto", "text": "Tutto in ordine", "photos": [foto, d["signature_id"]],
            "to": [{"channel": "email", "to": "titolare@example.com"}]})
        self.assertEqual(r.status, 200, await r.text())
        mail = [x for x in self.sent if x[0] == "email" and x[1] == "titolare@example.com"][-1]
        self.assertEqual(sorted(a[0] for a in mail[4]), ["firma.png", "foto-1.jpg"])


if __name__ == "__main__":
    unittest.main()
