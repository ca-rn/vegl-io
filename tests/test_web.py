"""Test di login, permessi, clienti e zone:  python -m unittest discover tests"""
import tempfile
import unittest
from pathlib import Path

from aiohttp.test_utils import AioHTTPTestCase

from siaip import auth, dc09
from siaip.server import Config, Receiver, make_app
from siaip.store import Store

H = {"X-Requested-With": "siaip"}


class WebTest(AioHTTPTestCase):
    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        cfgfile = Path(self.tmp.name) / "config.toml"
        cfgfile.write_text('[web]\ntrusted = ["10.9.9.9"]\nmonitor_key = "chiave-monitor-di-prova-1234567890"\n'
                           '[storage]\ndb = "t.db"\n')
        self.cfg = Config(str(cfgfile))
        self.store = Store(self.cfg.db)
        self.store.set_settings({"mfa_privileged": False})   # la doppia verifica obbligatoria ha i suoi test
        self.store.create_user("capo", auth.hash_password("password-capo"), "admin", "Capo")
        self.store.create_user("oper", auth.hash_password("password-oper"), "operator")
        self.rx = Receiver(self.cfg, self.store)
        return make_app(self.rx, self.cfg)

    async def asyncTearDown(self):
        await super().asyncTearDown()
        self.store.close()
        self.tmp.cleanup()

    async def login(self, user, pw):
        return await self.client.post("/api/login", json={"username": user, "password": pw}, headers=H)

    async def test_requires_login(self):
        r = await self.client.get("/api/events")
        self.assertEqual(r.status, 401)
        r = await self.client.get("/", allow_redirects=False)
        self.assertEqual(r.status, 302)
        self.assertEqual(r.headers["Location"], "/login")
        self.assertEqual((await self.client.get("/login")).status, 200)
        self.assertEqual((await self.client.get("/healthz")).status, 200)

    async def test_wrong_password_and_throttle(self):
        for _ in range(5):
            r = await self.login("capo", "sbagliata!!")
            self.assertEqual(r.status, 401)
        r = await self.login("capo", "password-capo")
        self.assertEqual(r.status, 429)   # bloccato dopo 5 errori

    async def test_csrf_header_required(self):
        r = await self.client.post("/api/login", json={"username": "capo", "password": "password-capo"})
        self.assertEqual(r.status, 403)

    async def test_admin_manages_customer_and_zones(self):
        self.assertEqual((await self.login("capo", "password-capo")).status, 200)
        me = await (await self.client.get("/api/me")).json()
        self.assertEqual(me["role"], "admin")
        body = {"account": "ab12", "name": "Villa Rossi", "city": "Roma",
                "aes_key": "0123456789ABCDEF0123456789ABCDEF", "supervision_timeout": 600,
                "zones": [{"number": "01", "name": "Ingresso", "type": "perimetrale"},
                          {"number": "2", "name": "Cucina", "type": "volumetrica"}],
                "users": [{"number": "3", "name": "Mario"}]}
        r = await self.client.post("/api/customers", json=body, headers=H)
        self.assertEqual(r.status, 200, await r.text())
        c = await r.json()
        self.assertEqual(c["account"], "AB12")
        self.assertEqual([z["number"] for z in c["zones"]], ["1", "2"])
        # account duplicato
        r = await self.client.post("/api/customers", json=body, headers=H)
        self.assertEqual(r.status, 409)
        # zona ripetuta
        bad = dict(body, account="AB13", zones=[{"number": "1", "name": "a"}, {"number": "01", "name": "b"}])
        self.assertEqual((await self.client.post("/api/customers", json=bad, headers=H)).status, 400)

        # un allarme cifrato dalla centrale prende nome cliente, zona e utente dal database
        key = dc09.parse_key(body["aes_key"])
        raw = dc09.build_frame("SIA-DCS", 5, "AB12", "Nri1/BA02/OP3", key=key).decode().strip("\n\r")
        resp = self.rx.handle_frame(raw, "1.2.3.4:5")
        self.assertIn(b'"*ACK"', resp)
        ev = await (await self.client.get("/api/events?account=AB12")).json()
        by_code = {e["code"]: e for e in ev}
        self.assertEqual(by_code["BA"]["site"], "Villa Rossi")
        self.assertEqual(by_code["BA"]["zone_name"], "Cucina")
        self.assertEqual(by_code["OP"]["user"], "3 · Mario")

        # modifica zone
        c2 = dict(body, zones=[{"number": "2", "name": "Cucina nuova"}])
        r = await self.client.put(f"/api/customers/{c['id']}", json=c2, headers=H)
        self.assertEqual(r.status, 200)
        self.assertEqual(self.rx.customers["AB12"]["zones"], {"2": "Cucina nuova"})

        # conferma registrata con il nome utente
        r = await self.client.post("/api/ack_all", headers=H)
        ev = await (await self.client.get("/api/events?account=AB12")).json()
        self.assertTrue(all(e["acked_by"] == "capo" for e in ev))

        self.assertEqual((await self.client.delete(f"/api/customers/{c['id']}", headers=H)).status, 200)
        self.assertNotIn("AB12", self.rx.customers)

    async def test_operator_is_read_only(self):
        self.store.save_customer({"account": "1234", "name": "Casa", "aes_key": "0123456789ABCDEF"})
        self.rx.reload_customers()
        self.assertEqual((await self.login("oper", "password-oper")).status, 200)
        d = await (await self.client.get("/api/customers")).json()
        self.assertEqual(d["customers"][0]["aes_key"], "••••")   # chiave nascosta
        r = await self.client.post("/api/customers", json={"account": "9", "name": "x"}, headers=H)
        self.assertEqual(r.status, 403)
        self.assertEqual((await self.client.get("/api/users")).status, 403)
        self.assertEqual((await self.client.post("/api/ack_all", headers=H)).status, 200)

    async def test_users_and_last_admin(self):
        await self.login("capo", "password-capo")
        r = await self.client.post("/api/users", json={"username": "nuovo", "password": "corta"}, headers=H)
        self.assertEqual(r.status, 400)
        r = await self.client.post("/api/users", json={"username": "nuovo", "password": "abbastanza-lunga",
                                                       "role": "operator"}, headers=H)
        self.assertEqual(r.status, 200)
        capo = self.store.get_user(username="capo")
        r = await self.client.put(f"/api/users/{capo['id']}", json={"role": "operator"}, headers=H)
        self.assertEqual(r.status, 400)   # resterebbe senza amministratori
        r = await self.client.delete(f"/api/users/{capo['id']}", headers=H)
        self.assertEqual(r.status, 400)

    async def test_logout_and_password_change(self):
        await self.login("oper", "password-oper")
        r = await self.client.post("/api/me/password", json={"old": "x", "new": "nuova-password"}, headers=H)
        self.assertEqual(r.status, 400)
        r = await self.client.post("/api/me/password", json={"old": "password-oper", "new": "nuova-password"},
                                   headers=H)
        self.assertEqual(r.status, 200)
        self.assertEqual((await self.client.get("/api/me")).status, 200)   # resta collegato
        await self.client.post("/api/logout", headers=H)
        self.assertEqual((await self.client.get("/api/me")).status, 401)
        self.assertEqual((await self.login("oper", "nuova-password")).status, 200)


    async def test_incident_workflow(self):
        """Presa in carico, note, chiusura con esito, rubrica, stato inserimento, report e audit."""
        self.store.save_customer({"account": "77", "name": "Negozio", "procedure": "Chiamare il titolare",
                                  "keyword": "girasole", "zones": [{"number": "4", "name": "Vetrina"}],
                                  "contact_list": [{"name": "Anna", "role": "titolare", "phone": "333 1234567"}]})
        self.rx.reload_customers()
        self.rx.handle_frame(dc09.build_frame("SIA-DCS", 1, "77", "Nri1/CL2").decode().strip("\n\r"), "1.1.1.1:1")
        self.assertEqual(self.rx.account_status()[0]["arm_state"], "armed")
        self.rx.handle_frame(dc09.build_frame("SIA-DCS", 2, "77", "Nri1/BA04").decode().strip("\n\r"), "1.1.1.1:1")
        await self.login("oper", "password-oper")
        pend = await (await self.client.get("/api/events?unacked=1")).json()
        self.assertEqual(len(pend), 1)
        eid = pend[0]["id"]
        d = await (await self.client.get(f"/api/events/{eid}")).json()
        self.assertEqual(d["customer"]["contact_list"][0]["name"], "Anna")
        self.assertEqual(d["customer"]["keyword"], "girasole")
        r = await (await self.client.post(f"/api/events/{eid}/take", headers=H)).json()
        self.assertEqual(r["taken_by"], "oper")
        self.assertEqual((await self.client.post(f"/api/events/{eid}/notes", json={"text": "Chiamata Anna"},
                                                 headers=H)).status, 200)
        self.assertEqual((await self.client.post(f"/api/events/{eid}/close", json={"outcome": "nonsense"},
                                                 headers=H)).status, 400)
        r = await self.client.post(f"/api/events/{eid}/close", json={"outcome": "false", "note": "vento"}, headers=H)
        self.assertEqual(r.status, 200)
        d = await (await self.client.get(f"/api/events/{eid}")).json()
        self.assertEqual(d["event"]["outcome"], "false")
        self.assertEqual([n["kind"] for n in d["notes"]], ["take", "note", "close"])
        self.assertEqual(await (await self.client.get("/api/events?unacked=1")).json(), [])
        rep = await (await self.client.get("/api/report?category=attention")).json()
        self.assertEqual(rep["stats"]["by_outcome"], {"false": 1})
        csv = await (await self.client.get("/api/report.csv")).text()
        self.assertIn("Falso allarme", csv)
        self.assertEqual((await self.client.get("/api/audit")).status, 403)   # solo amministratori
        await self.login("capo", "password-capo")
        actions = [a["action"] for a in await (await self.client.get("/api/audit")).json()]
        self.assertIn("chiusura", actions)
        self.assertIn("presa_in_carico", actions)

    async def test_test_mode_silences_alarms(self):
        cid = self.store.save_customer({"account": "88", "name": "Officina"})
        self.rx.reload_customers()
        await self.login("oper", "password-oper")
        r = await self.client.post(f"/api/customers/{cid}/test", json={"hours": 2}, headers=H)
        self.assertEqual(r.status, 200)
        self.rx.handle_frame(dc09.build_frame("SIA-DCS", 3, "88", "Nri1/BA01").decode().strip("\n\r"), "1.1.1.1:1")
        self.assertEqual(await (await self.client.get("/api/events?unacked=1")).json(), [])
        ev = await (await self.client.get("/api/events?account=88")).json()
        self.assertTrue(any(e["code"] == "BA" and e["in_test"] for e in ev))
        await self.client.post(f"/api/customers/{cid}/test", json={"hours": 0}, headers=H)
        self.rx.handle_frame(dc09.build_frame("SIA-DCS", 4, "88", "Nri1/BA01").decode().strip("\n\r"), "1.1.1.1:1")
        self.assertEqual(len(await (await self.client.get("/api/events?unacked=1")).json()), 1)

    async def test_settings_and_backup(self):
        await self.login("capo", "password-capo")
        r = await self.client.put("/api/settings", json={"telegram_token": "123:abc", "telegram_chats": "42",
                                                         "smtp_port": "587"}, headers=H)
        self.assertEqual(r.status, 200)
        s = await r.json()
        self.assertEqual(s["telegram_token"], "••••")               # il segreto non torna indietro
        self.assertEqual(self.rx.settings["telegram_token"], "123:abc")
        await self.client.put("/api/settings", json={"telegram_token": "••••"}, headers=H)
        self.assertEqual(self.rx.settings["telegram_token"], "123:abc")   # non sovrascritto
        r = await self.client.post("/api/backups", headers=H)
        self.assertEqual(r.status, 200)
        name = (await r.json())["name"]
        self.assertEqual((await self.client.get(f"/api/backups/{name}")).status, 200)
        self.assertEqual((await self.client.get("/api/backups/..%2Fconfig.toml")).status, 404)

    async def test_partitions(self):
        self.store.save_customer({"account": "99", "name": "Villa",
                                  "partitions": [{"number": "1", "name": "Casa"}, {"number": "02", "name": "Garage"}],
                                  "zones": [{"number": "5", "name": "Basculante", "area": "2"}]})
        self.rx.reload_customers()
        send = lambda seq, data: self.rx.handle_frame(
            dc09.build_frame("SIA-DCS", seq, "99", data).decode().strip("\n\r"), "1.1.1.1:1")
        send(1, "Nri1/CL3")            # inserisce la partizione 1
        st = {a["account"]: a for a in self.rx.account_status()}["99"]
        self.assertEqual(st["arm_state"], "armed")
        send(2, "Nri2/OP3")            # disinserisce la partizione 2 -> impianto parziale
        st = {a["account"]: a for a in self.rx.account_status()}["99"]
        self.assertEqual(st["arm_state"], "partial")
        self.assertEqual({p["area"]: (p["state"], p["name"]) for p in st["partitions"]},
                         {"1": ("armed", "Casa"), "2": ("disarmed", "Garage")})
        send(3, "Nri0/CL3")            # inserimento totale
        st = {a["account"]: a for a in self.rx.account_status()}["99"]
        self.assertEqual([p["area"] for p in st["partitions"]], ["0"])
        send(4, "Nri0/BA05")           # la zona 5 appartiene alla partizione Garage
        await self.login("capo", "password-capo")
        ev = await (await self.client.get("/api/events?unacked=1")).json()
        self.assertEqual((ev[0]["area"], ev[0]["area_name"], ev[0]["zone_name"]), ("2", "Garage", "Basculante"))
        c = await (await self.client.get(f"/api/customers/{self.rx.customers['99']['id']}")).json()
        self.assertEqual([p["number"] for p in c["partitions"]], ["1", "2"])
        bad = dict(c, partitions=[{"number": "1", "name": "a"}, {"number": "01", "name": "b"}])
        self.assertEqual((await self.client.put(f"/api/customers/{c['id']}", json=bad, headers=H)).status, 400)

    async def test_receiver_ban_and_proxy(self):
        for _ in range(25):
            self.assertIn(b'"NAK"', self.rx.handle_frame("spazzatura", "6.6.6.6:1000"))
        self.assertTrue(self.rx.guard.banned("6.6.6.6"))
        self.assertFalse(self.rx.guard.banned("1.1.1.1"))
        # le centrali sconosciute si possono rifiutare dalla pagina
        await self.login("capo", "password-capo")
        await self.client.put("/api/settings", json={"accept_unknown": False}, headers=H)
        resp = self.rx.handle_frame(dc09.build_frame("SIA-DCS", 1, "ABC", "Nri1/BA01").decode().strip("\n\r"), "7.7.7.7:1")
        self.assertIn(b'"NAK"', resp)
        info = await (await self.client.get("/api/receiver")).json()
        self.assertTrue(any(s["ip"] == "6.6.6.6" and s["banned"] for s in info["sources"]))
        self.assertEqual((await self.client.post("/api/receiver/unban", json={"ip": "6.6.6.6"}, headers=H)).status, 200)
        self.assertFalse(self.rx.guard.banned("6.6.6.6"))
        # dietro il proxy HTTPS conta l'IP vero del browser: un IP "fidato" passato in X-Forwarded-For
        # dal proxy apre il monitor, mentre un client qualsiasi non può fingersi fidato
        await self.client.post("/api/logout", headers=H)
        r = await self.client.get("/api/me", headers={"X-Forwarded-For": "10.9.9.9"})
        self.assertEqual((await r.json())["role"], "monitor")    # il client di test arriva da 127.0.0.1 = proxy
        r = await self.client.get("/api/me", headers={"X-Forwarded-For": "8.8.8.8"})
        self.assertEqual(r.status, 401)
        r = await self.login("capo", "password-capo")
        self.assertNotIn("Secure", r.headers.get("Set-Cookie", ""))
        r = await self.client.post("/api/login", json={"username": "capo", "password": "password-capo"},
                                   headers={**H, "X-Forwarded-Proto": "https"})
        self.assertIn("Secure", r.headers.get("Set-Cookie", ""))
        self.assertIn("Strict-Transport-Security", r.headers)

    async def test_monitor_key(self):
        # chiave sbagliata: niente accesso
        r = await self.client.get("/sinottico?k=sbagliata", allow_redirects=False)
        self.assertEqual((r.status, r.headers["Location"]), (302, "/login"))
        self.assertEqual((await self.client.get("/api/synoptic")).status, 401)
        # chiave giusta: cookie del monitor e redirect senza la chiave nell'indirizzo
        r = await self.client.get("/sinottico?k=chiave-monitor-di-prova-1234567890", allow_redirects=False)
        self.assertEqual((r.status, r.headers["Location"]), (302, "/sinottico"))
        cookie = r.headers.get("Set-Cookie", "")
        self.assertIn("siaip_monitor=", cookie)
        self.assertNotIn("chiave-monitor", cookie)
        self.assertEqual((await self.client.get("/sinottico")).status, 200)
        self.assertEqual((await self.client.get("/api/synoptic")).status, 200)
        self.assertEqual((await self.client.get("/api/me")).status, 200)
        self.assertEqual((await (await self.client.get("/api/me")).json())["role"], "monitor")
        # il monitor resta in sola lettura
        self.assertEqual((await self.client.post("/api/ack_all", headers=H)).status, 403)
        self.assertEqual((await self.client.get("/api/customers")).status, 403)
        # un cookie inventato non apre nulla
        self.client.session.cookie_jar.clear()
        self.client.session.cookie_jar.update_cookies({"siaip_monitor": "0" * 64})
        self.assertEqual((await self.client.get("/api/synoptic")).status, 401)

    async def test_synoptic_monitor_read_only(self):
        self.store.save_customer({"account": "77", "name": "Negozio", "city": "Rimini", "procedure": "SEGRETO",
                                  "keyword": "parola", "partitions": [{"number": "1", "name": "Vendita"}],
                                  "zones": [{"number": "3", "name": "Vetrina", "area": "1"}]})
        self.rx.reload_customers()
        self.rx.handle_frame(dc09.build_frame("SIA-DCS", 1, "77", "Nri1/CL2").decode().strip("\n\r"), "1.1.1.1:1")
        self.rx.handle_frame(dc09.build_frame("SIA-DCS", 2, "77", "Nri0/BA03").decode().strip("\n\r"), "1.1.1.1:1")
        mon = {"X-Forwarded-For": "10.9.9.9"}                  # IP fidato = monitor senza login
        r = await self.client.get("/", headers=mon, allow_redirects=False)
        self.assertEqual((r.status, r.headers["Location"]), (302, "/sinottico"))
        self.assertEqual((await self.client.get("/sinottico", headers=mon)).status, 200)
        r = await self.client.get("/api/synoptic", headers=mon)
        self.assertEqual(r.status, 200)
        data = await r.json()
        it = {i["account"]: i for i in data["items"]}["77"]
        self.assertEqual((it["name"], it["city"], it["arm_state"], it["unacked"]), ("Negozio", "Rimini", "armed", 1))
        self.assertEqual(it["partitions"], [{"number": "1", "name": "Vendita", "state": "armed",
                                             "changed_at": it["partitions"][0]["changed_at"]}])
        self.assertEqual((it["alarms"][0]["zone_name"], it["alarms"][0]["area_name"]), ("Vetrina", "Vendita"))
        self.assertNotIn("SEGRETO", await r.text())            # procedura e parola chiave restano riservate
        self.assertNotIn("parola", await r.text())
        # il monitor non può leggere i dati dei clienti né fare operazioni
        for path in ("/api/events", "/api/customers", "/api/accounts", f"/api/events/{it['alarms'][0]['id']}"):
            self.assertEqual((await self.client.get(path, headers=mon)).status, 403, path)
        r = await self.client.post(f"/api/events/{it['alarms'][0]['id']}/take", headers={**mon, **H})
        self.assertEqual(r.status, 403)
        r = await self.client.post("/api/ack_all", headers={**mon, **H})
        self.assertEqual(r.status, 403)
        # chi ha fatto l'accesso vede il sinottico e la pagina completa
        await self.login("oper", "password-oper")
        self.assertEqual((await self.client.get("/api/synoptic")).status, 200)
        self.assertEqual((await self.client.get("/", allow_redirects=False)).status, 200)

    def test_contacts_migration(self):
        st = Store(str(Path(self.tmp.name) / "m.db"))
        st.db.execute("INSERT INTO customers(account,name,contacts) VALUES('5','X','Mario Rossi - 333 1112223\nLuigi')")
        st._migrate()
        c = st.customer_by_account("5")
        self.assertEqual(c["contact_list"][0]["phone"], "333 1112223")
        self.assertEqual(c["contact_list"][1]["name"], "Luigi")
        st.close()


class PasswordTest(unittest.TestCase):
    def test_hash_roundtrip(self):
        h = auth.hash_password("segreta-123")
        self.assertTrue(h.startswith("pbkdf2_sha256$"))
        self.assertTrue(auth.verify_password("segreta-123", h))
        self.assertFalse(auth.verify_password("segreta-124", h))
        self.assertFalse(auth.verify_password("x", "rotto"))

    def test_monitor_trusted_ip_config(self):
        self.assertEqual(auth.check_password_strength("1234567"), "La password deve avere almeno 8 caratteri")
