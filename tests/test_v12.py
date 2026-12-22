"""Test di Vegl-IO 1.2: gruppi, doppia verifica, monitor, ricevitori separati, backup e nodo di riserva."""
import tempfile
import time
from pathlib import Path

import aiohttp
from aiohttp.test_utils import AioHTTPTestCase

from siaip import auth, dc09
from siaip.receiver import FrameHandler, ReceiverService
from siaip.replica import Replica
from siaip.server import Centrale, Config, make_app
from siaip.store import Store

H = {"X-Requested-With": "siaip"}


def pw_of(name: str) -> str:
    return f"Chiave-{name[::-1]}-2026"


def frame(account: str, seq: int = 1, data: str = "Nri1/BA01") -> str:
    return dc09.build_frame("SIA-DCS", seq, account, data).decode().strip("\n\r")


def item_for(account: str, seq: int, uid: str) -> dict:
    got = []
    FrameHandler(got.append, lambda *a: None).handle(frame(account, seq), "1.2.3.4:5")
    return dict(got[0], uid=uid)


class V12Test(AioHTTPTestCase):
    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        cfgfile = Path(self.tmp.name) / "config.toml"
        cfgfile.write_text('[receiver]\nmode = "integrato"\nport = 47123\n[storage]\ndb = "t.db"\n')
        self.cfg = Config(str(cfgfile))
        self.store = Store(self.cfg.db)
        self.store.set_settings({"mfa_privileged": False})   # la doppia verifica obbligatoria ha i suoi test
        self.store.create_user("capo", auth.hash_password("password-capo"), "admin", "Capo")
        for acc, name in (("AB12", "Villa Nord"), ("CD34", "Negozio Sud")):
            self.store.save_customer({"account": acc, "name": name, "zones": [], "users": []})
        self.rx = Centrale(self.cfg, self.store)
        return make_app(self.rx, self.cfg)

    async def asyncTearDown(self):
        await super().asyncTearDown()
        self.store.close()
        self.tmp.cleanup()

    async def login(self, user, pw):
        return await self.client.post("/api/login", json={"username": user, "password": pw}, headers=H)

    async def logout(self):
        await self.client.post("/api/logout", headers=H)
        self.client.session.cookie_jar.clear()

    async def new_user(self, name, group_id):
        r = await self.client.post("/api/users", json={"username": name, "password": pw_of(name),
                                                       "group_id": group_id}, headers=H)
        self.assertEqual(r.status, 200, await r.text())

    # ------------------------------------------------------------------ gruppi e impianti visibili
    async def test_groups_scope_and_permissions(self):
        await self.login("capo", "password-capo")
        groups = (await (await self.client.get("/api/users")).json())["groups"]
        keys = {g["key"]: g for g in groups}
        self.assertTrue({"admin", "supervisor", "operator", "technician", "viewer"} <= set(keys))
        r = await self.client.post("/api/groups", json={"name": "Zona Nord", "accounts": ["ab12"],
                                                        "perms": ["events.view", "events.handle", "customers.view"]},
                                   headers=H)
        self.assertEqual(r.status, 200, await r.text())
        nord = await r.json()
        self.assertEqual(nord["accounts"], ["AB12"])
        await self.new_user("nord", nord["id"])
        await self.new_user("lettore", keys["viewer"]["id"])
        # il gruppo Amministratori non si può svuotare né eliminare
        r = await self.client.put(f"/api/groups/{keys['admin']['id']}", json={"name": "Amministratori", "perms": []},
                                  headers=H)
        self.assertEqual(len((await r.json())["perms"]), len(auth.PERM_KEYS))
        self.assertEqual((await self.client.delete(f"/api/groups/{keys['admin']['id']}", headers=H)).status, 400)
        self.assertEqual((await self.client.delete(f"/api/groups/{nord['id']}", headers=H)).status, 400)  # ha utenti
        await self.logout()

        self.rx.handle_frame(frame("AB12", 1), "1.1.1.1:1")
        self.rx.handle_frame(frame("CD34", 2), "1.1.1.1:1")
        await self.login("nord", pw_of("nord"))
        me = await (await self.client.get("/api/me")).json()
        self.assertTrue(me["scoped"])
        evs = await (await self.client.get("/api/events")).json()
        self.assertEqual({e["account"] for e in evs}, {"AB12"})
        other = self.store.list_events(account="CD34")[0]
        self.assertEqual((await self.client.post(f"/api/events/{other['id']}/take", headers=H)).status, 404)
        self.assertEqual((await self.client.post(f"/api/events/{evs[0]['id']}/take", headers=H)).status, 200)
        custs = (await (await self.client.get("/api/customers")).json())["customers"]
        self.assertEqual([c["account"] for c in custs], ["AB12"])
        self.assertEqual({a["account"] for a in await (await self.client.get("/api/accounts")).json()}, {"AB12"})
        self.assertEqual((await self.client.get("/api/report")).status, 403)          # niente report
        self.assertEqual((await self.client.get("/api/users")).status, 403)
        await self.logout()

        await self.login("lettore", pw_of("lettore"))
        self.assertEqual((await self.client.get("/api/events")).status, 200)
        self.assertEqual((await self.client.post(f"/api/events/{other['id']}/take", headers=H)).status, 403)
        self.assertEqual((await self.client.post("/api/ack_all", headers=H)).status, 403)

    # ------------------------------------------------------------------ doppia verifica (TOTP)
    async def test_two_factor_from_profile(self):
        await self.login("capo", "password-capo")
        setup = await (await self.client.post("/api/me/2fa/setup", headers=H)).json()
        secret = setup["secret"]
        self.assertIn("otpauth://totp/", setup["uri"])
        r = await self.client.post("/api/me/2fa/enable", json={"password": "password-capo", "code": "000000"}, headers=H)
        self.assertEqual(r.status, 400)
        r = await self.client.post("/api/me/2fa/enable", json={"password": "password-capo",
                                                               "code": auth.totp_now(secret)}, headers=H)
        self.assertEqual(r.status, 200, await r.text())
        recovery = (await r.json())["recovery_codes"]
        self.assertEqual(len(recovery), 8)
        self.assertEqual((await self.client.get("/api/me")).status, 200)     # questa sessione resta aperta
        await self.logout()

        r = await (await self.login("capo", "password-capo")).json()
        self.assertTrue(r["need_2fa"])
        self.assertEqual((await self.client.get("/api/me")).status, 401)      # la password da sola non basta
        bad = await self.client.post("/api/login/2fa", json={"ticket": r["ticket"], "code": "123456"}, headers=H)
        self.assertEqual(bad.status, 401)
        # stesso codice usato per l'attivazione: non vale due volte
        bad = await self.client.post("/api/login/2fa", json={"ticket": r["ticket"], "code": auth.totp_now(secret)},
                                     headers=H)
        self.assertEqual(bad.status, 401)
        ok = await self.client.post("/api/login/2fa", json={"ticket": r["ticket"],
                                                            "code": auth.totp_now(secret, time.time() + 30)}, headers=H)
        self.assertEqual(ok.status, 200, await ok.text())
        self.assertTrue((await (await self.client.get("/api/me")).json())["totp_enabled"])
        await self.logout()

        # codice di recupero: vale una volta sola
        for expected in (200, 401):
            t = (await (await self.login("capo", "password-capo")).json())["ticket"]
            r = await self.client.post("/api/login/2fa", json={"ticket": t, "code": recovery[0]}, headers=H)
            self.assertEqual(r.status, expected)
        self.assertEqual(self.store.recovery_left(self.store.get_user(username="capo")["id"]), 7)

    async def test_two_factor_required_by_group(self):
        await self.login("capo", "password-capo")
        ops = next(g for g in (await (await self.client.get("/api/users")).json())["groups"] if g["key"] == "operator")
        r = await self.client.put(f"/api/groups/{ops['id']}", json=dict(ops, require_2fa=True), headers=H)
        self.assertEqual(r.status, 200, await r.text())
        await self.new_user("turno", ops["id"])
        await self.logout()
        r = await (await self.login("turno", pw_of("turno"))).json()
        self.assertTrue(r["setup_2fa"])
        s = await (await self.client.post("/api/login/2fa/setup", json={"ticket": r["ticket"]}, headers=H)).json()
        ok = await self.client.post("/api/login/2fa", json={"ticket": r["ticket"], "code": auth.totp_now(s["secret"])},
                                    headers=H)
        self.assertEqual(ok.status, 200, await ok.text())
        self.assertEqual(len((await ok.json())["recovery_codes"]), 8)
        # il gruppo la richiede: dal profilo non si può togliere
        r = await self.client.post("/api/me/2fa/disable", json={"password": pw_of("turno")}, headers=H)
        self.assertEqual(r.status, 400)
        # l'amministratore la azzera (telefono perso): al prossimo accesso si riconfigura
        await self.logout()
        await self.login("capo", "password-capo")
        uid = self.store.get_user(username="turno")["id"]
        self.assertEqual((await self.client.post(f"/api/users/{uid}/2fa/reset", headers=H)).status, 200)
        self.assertFalse(self.store.get_user(uid)["totp_enabled"])

    # ------------------------------------------------------------------ monitor abbinati (sinottico)
    async def test_monitor_pairing_and_revoke(self):
        self.assertEqual((await self.client.get("/sinottico", allow_redirects=False)).status, 302)
        await self.login("capo", "password-capo")
        r = await (await self.client.post("/api/monitors", json={"name": "Sala"}, headers=H)).json()
        code = r["link"].split("pair=")[1]
        mid = r["monitor"]["id"]
        await self.logout()
        p = await self.client.get(f"/sinottico?pair={code}", allow_redirects=False)
        self.assertEqual((p.status, p.headers["Location"]), (302, "/sinottico"))
        mcookie = p.cookies["siaip_monitor"].value
        syn = await (await self.client.get("/api/synoptic")).json()
        self.assertEqual(syn["viewer"], {"monitor": True, "name": "Sala"})
        self.assertEqual((await self.client.get("/api/events")).status, 403)          # solo il sinottico
        self.assertEqual((await self.client.post("/api/ack_all", headers=H)).status, 403)
        self.client.session.cookie_jar.clear()
        # il link vale una volta sola
        again = await self.client.get(f"/sinottico?pair={code}", allow_redirects=False)
        self.assertTrue(again.headers["Location"].startswith("/login"))
        # revocato dalla pagina: il monitor non vede più nulla
        await self.login("capo", "password-capo")
        mons = (await (await self.client.get("/api/monitors")).json())["monitors"]
        self.assertTrue(any(m["id"] == mid and m["paired"] for m in mons))
        self.assertEqual((await self.client.delete(f"/api/monitors/{mid}", headers=H)).status, 200)
        await self.logout()
        r = await self.client.get("/api/synoptic", headers={"Cookie": f"siaip_monitor={mcookie}"})
        self.assertEqual(r.status, 401)

    async def test_monitor_services_and_guards_only_when_enabled(self):
        gid = self.store.get_group(key="guard")["id"]
        anna = self.store.create_user("anna", auth.hash_password("password-anna"), gid, "Anna Rossi")
        self.store.create_user("bruno", auth.hash_password("password-bruno"), gid, "Bruno Bianchi")
        self.store.save_customer({"account": "EF56", "name": "Villa Mare", "lat": 44.0605, "lon": 12.5605,
                                  "zones": [], "users": []})
        self.store.shift_start(anna, "telefono")
        self.store.add_positions(anna, [{"at": self.store_now(), "lat": 44.06, "lon": 12.56, "acc": 8,
                                         "battery": 77, "speed": 3}])
        await self.login("capo", "password-capo")
        r = await (await self.client.post("/api/monitors", json={"name": "Schermo 7"}, headers=H)).json()
        code, mid = r["link"].split("pair=")[1], r["monitor"]["id"]
        self.assertEqual((r["monitor"]["show_services"], r["monitor"]["show_guards"]), (0, 0))
        await self.logout()
        p = await self.client.get(f"/sinottico?pair={code}", allow_redirects=False)
        mon = {"Cookie": f"siaip_monitor={p.cookies['siaip_monitor'].value}"}
        self.client.session.cookie_jar.clear()

        # di serie il monitor vede solo gli impianti
        syn = await (await self.client.get("/api/synoptic", headers=mon)).json()
        self.assertNotIn("services", syn)
        self.assertNotIn("guards", syn)

        await self.login("capo", "password-capo")
        r = await self.client.put(f"/api/monitors/{mid}", json={"show_services": True, "show_guards": True},
                                  headers=H)
        self.assertEqual(r.status, 200)
        self.assertEqual(((await r.json())["show_services"], (await r.json())["show_guards"]), (1, 1))
        self.assertTrue(any(a["action"] == "monitor_modificato" for a in self.store.list_audit(limit=5)))
        await self.logout()

        syn = await (await self.client.get("/api/synoptic", headers=mon)).json()
        self.assertIn("receivers", syn["services"])
        self.assertIn("operators", syn["services"])
        for rcv in syn["services"]["receivers"]:
            self.assertEqual(set(rcv), {"name", "state", "age"})             # niente indirizzi, porte o chiavi
        # solo le guardie in servizio, e solo nome, posizione e intervento
        self.assertEqual([g["name"] for g in syn["guards"]], ["Anna Rossi"])
        self.assertEqual(set(syn["guards"][0]), {"name", "position", "near", "job"})
        self.assertEqual(syn["guards"][0]["near"]["site"], "Villa Mare")
        self.assertLess(syn["guards"][0]["near"]["m"], 100)
        self.assertEqual(set(syn["guards"][0]["position"]), {"at", "lat", "lon", "acc"})

        # spento di nuovo: le guardie spariscono subito
        await self.login("capo", "password-capo")
        await self.client.put(f"/api/monitors/{mid}", json={"show_guards": False}, headers=H)
        await self.logout()
        syn = await (await self.client.get("/api/synoptic", headers=mon)).json()
        self.assertNotIn("guards", syn)
        self.assertIn("services", syn)

        # revocato: niente di niente
        await self.login("capo", "password-capo")
        await self.client.delete(f"/api/monitors/{mid}", headers=H)
        await self.logout()
        self.assertEqual((await self.client.get("/api/synoptic", headers=mon)).status, 401)

    async def test_monitor_guards_need_guard_permission(self):
        vid = (await self.make_group("Solo utenti", ["users"]))
        self.store.create_user("gestore", auth.hash_password("password-gestore"), vid, "Gestore")
        await self.login("capo", "password-capo")
        mid = (await (await self.client.post("/api/monitors", json={"name": "M"}, headers=H)).json())["monitor"]["id"]
        await self.logout()
        await self.login("gestore", "password-gestore")
        r = await self.client.put(f"/api/monitors/{mid}", json={"show_guards": True}, headers=H)
        self.assertEqual(r.status, 403)
        self.assertEqual(self.store.get_monitor(mid)["show_guards"], 0)
        r = await self.client.put(f"/api/monitors/{mid}", json={"show_services": True}, headers=H)
        self.assertEqual(r.status, 200)

    def store_now(self) -> str:
        from datetime import datetime, timezone
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    async def make_group(self, name: str, perms: list[str]) -> int:
        await self.login("capo", "password-capo")
        r = await self.client.post("/api/groups", json={"name": name, "perms": perms}, headers=H)
        await self.logout()
        return (await r.json())["id"]

    def test_monitor_options_added_to_old_database(self):
        import sqlite3
        db = Path(self.tmp.name) / "vecchio.db"
        con = sqlite3.connect(db)
        con.execute("CREATE TABLE monitors (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, token_hash TEXT, "
                    "pair_hash TEXT, pair_expires TEXT, enabled INTEGER NOT NULL DEFAULT 1, created_by TEXT, "
                    "created_at TEXT, last_seen TEXT, last_ip TEXT, user_agent TEXT)")
        con.execute("INSERT INTO monitors(name, token_hash, created_at) VALUES('Vecchio', 'x', '2026-01-01')")
        con.commit()
        con.close()
        s = Store(str(db))
        try:
            m = s.list_monitors()[0]
            self.assertEqual((m["name"], m["show_services"], m["show_guards"]), ("Vecchio", 0, 0))
        finally:
            s.close()

    # ------------------------------------------------------------------ ricevitori separati
    async def test_receivers_api_and_dedup(self):
        await self.login("capo", "password-capo")
        r = await self.client.post("/api/receivers", json={"name": "Riserva Milano", "tcp_ports": "10002, 10003",
                                                           "udp_ports": ""}, headers=H)
        self.assertEqual(r.status, 200, await r.text())
        created = await r.json()
        tok, rid = created["token"], created["receiver"]["id"]
        self.assertIn("ricevitore", created["install"]["script"])
        self.assertEqual((await self.client.post("/api/receivers", json={"name": "x", "tcp_ports": "99999"},
                                                 headers=H)).status, 400)
        auth_h = {"Authorization": f"Bearer {tok}"}
        await self.logout()

        self.assertEqual((await self.client.post("/api/rx/sync", json={}, headers={"Authorization": "Bearer no"})).status,
                         401)
        self.assertEqual((await self.client.get("/api/replica/snapshot", headers=auth_h)).status, 401)  # non è riserva
        s1 = await (await self.client.post("/api/rx/sync", json={"have": ""}, headers=auth_h)).json()
        self.assertEqual(s1["config"]["tcp_ports"], [10002, 10003])
        self.assertEqual(s1["config"]["udp_ports"], [])
        self.assertIn("AB12", s1["config"]["keys"])
        s2 = await (await self.client.post("/api/rx/sync", json={"have": s1["hash"]}, headers=auth_h)).json()
        self.assertIsNone(s2["config"])                                      # niente di nuovo
        await self.login("capo", "password-capo")
        r = await self.client.put(f"/api/receivers/{rid}", json={"tcp_ports": [11000], "udp_ports": [11000]}, headers=H)
        self.assertEqual(r.status, 200, await r.text())
        await self.logout()
        s3 = await (await self.client.post("/api/rx/sync", json={"have": s1["hash"]}, headers=auth_h)).json()
        self.assertEqual(s3["config"]["tcp_ports"], [11000])

        it = item_for("AB12", 7, "milano-1")
        for _ in range(2):                                                   # consegna ripetuta
            r = await (await self.client.post("/api/rx/events", json={"items": [it]}, headers=auth_h)).json()
            self.assertEqual(r["accepted"], ["milano-1"])
        # lo stesso messaggio arrivato anche dal ricevitore principale (doppio percorso della centrale)
        self.rx.ingest([dict(it, uid="principale-1")], None)
        evs = self.store.list_events(account="AB12")
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["rx"], "Riserva Milano")
        rows = {r["id"]: r for r in self.store.list_receivers()}
        self.assertIsNotNone(rows[rid]["last_seen"])

    async def test_receiver_service_spool_and_failover(self):
        await self.login("capo", "password-capo")
        tok = (await (await self.client.post("/api/receivers", json={"name": "Remoto", "tcp_ports": [47200]},
                                             headers=H)).json())["token"]
        await self.logout()
        url = str(self.server.make_url("")).rstrip("/")
        svc = ReceiverService(["http://127.0.0.1:9", url], token=tok, spool=str(Path(self.tmp.name) / "spool.db"))

        async def no_listen(*a):
            return None
        svc.listeners.apply = no_listen
        # la centrale ha l'ACK solo quando il messaggio è salvato nella coda locale
        self.assertIn(b'"ACK"', svc.handler.handle(frame("CD34", 3), "5.5.5.5:1"))
        self.assertIn(b'"ACK"', svc.handler.handle(frame("CD34", 3), "5.5.5.5:1"))   # ritrasmissione
        self.assertEqual(svc.spool.count()[0], 1)
        async with aiohttp.ClientSession() as s:
            self.assertTrue(await svc.sync_once(s))                          # il primo indirizzo non risponde
            self.assertEqual(svc.active_url, url)
            self.assertEqual(svc.handler.cfg["tcp_ports"], [47200])
            self.assertEqual(await svc.forward_once(s), 1)
        self.assertEqual(svc.spool.count()[0], 0)
        ev = self.store.list_events(account="CD34")[0]
        self.assertEqual((ev["rx"], ev["code"]), ("Remoto", "BA"))
        svc.spool.close()

    # ------------------------------------------------------------------ backup: indice, ripristino, manutenzione
    async def test_backup_catalog_restore_and_maintenance(self):
        self.rx.handle_frame(frame("AB12", 1), "1.1.1.1:1")
        await self.login("capo", "password-capo")
        name = (await (await self.client.post("/api/backups", headers=H)).json())["name"]
        self.rx.handle_frame(frame("AB12", 2), "1.1.1.1:1")
        self.assertEqual(len(self.store.list_events()), 2)
        lst = await (await self.client.get("/api/backups")).json()
        b = next(x for x in lst["backups"] if x["name"] == name)
        self.assertTrue(b["info"]["ok"])
        self.assertEqual(b["info"]["events"], 1)
        r = await (await self.client.post("/api/backups/reindex", headers=H)).json()
        self.assertEqual((r["files"], r["invalid"]), (1, 0))
        self.assertEqual((await self.client.post(f"/api/backups/{name}/restore", json={}, headers=H)).status, 400)
        r = await self.client.post(f"/api/backups/{name}/restore", json={"confirm": name}, headers=H)
        self.assertEqual(r.status, 200, await r.text())
        self.assertEqual(len(self.store.list_events()), 1)
        self.assertEqual((await self.client.get("/api/me")).status, 200)    # la sessione resta valida
        names = [x["name"] for x in (await (await self.client.get("/api/backups")).json())["backups"]]
        self.assertIn((await r.json())["safety"], names)                    # stato precedente salvato
        m = await (await self.client.post("/api/maintenance", json={"vacuum": True}, headers=H)).json()
        self.assertEqual(m["integrity"], "ok")
        # un file qualsiasi non viene accettato come backup
        form = aiohttp.FormData()
        form.add_field("file", b"non sono un database", filename="x.db")
        r = await self.client.post("/api/backups/upload", data=form, headers=H)
        self.assertEqual(r.status, 400)

    # ------------------------------------------------------------------ nodo di riserva
    async def test_replica_copy_takeover_and_handover(self):
        await self.login("capo", "password-capo")
        r = await (await self.client.post("/api/receivers", json={"name": "Riserva", "kind": "replica"},
                                          headers=H)).json()
        tok = r["token"]
        self.assertIn("[replica]", r["install"]["config"])
        await self.logout()
        url = str(self.server.make_url("")).rstrip("/")
        d2 = Path(self.tmp.name) / "replica"
        d2.mkdir()
        (d2 / "config.toml").write_text(f'[replica]\nprimary = "{url}"\ntoken = "{tok}"\n[storage]\ndb = "r.db"\n')
        cfg2 = Config(str(d2 / "config.toml"))
        st2 = Store(cfg2.db)
        node = Centrale(cfg2, st2)
        node.replica = rep = Replica(node, url, tok)
        try:
            async with aiohttp.ClientSession() as s:
                await rep.step(s)                                            # prima copia
                self.assertEqual(rep.state, "standby")
                self.assertFalse(node.writable)
                self.assertIsNotNone(st2.get_user(username="capo"))
                self.assertIn("AB12", node.customers)
                # il principale cade: dopo il tempo di attesa la riserva diventa attiva
                rep.url = "http://127.0.0.1:9"
                rep.last_ok = time.monotonic() - 1000
                await rep.step(s)
                self.assertEqual(rep.state, "active")
                self.assertTrue(node.writable)
                node.ingest([item_for("AB12", 9, "rx-9")], {"name": "Principale"})
                eid = st2.list_events(account="AB12")[0]["id"]
                st2.take(eid, "capo")
                st2.close_event(eid, "capo", "false", "falso allarme del gatto")
                self.assertEqual(st2.count_handover(), 1)
                # il principale torna: riceve l'allarme con la sua gestione, la riserva torna in attesa
                rep.url = url
                await rep.step(s)
                self.assertEqual(st2.count_handover(), 0)
                await rep.step(s)
                self.assertEqual(rep.state, "standby")
            ev = [e for e in self.store.list_events(account="AB12") if e["code"] == "BA"][0]
            self.assertEqual((ev["taken_by"], ev["outcome"]), ("capo", "false"))
            self.assertTrue(any("gatto" in n["text"] for n in self.store.notes(ev["id"])))
        finally:
            st2.close()
