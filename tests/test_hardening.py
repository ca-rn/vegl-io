"""Test delle correzioni della revisione di sicurezza e affidabilità (ricevitore, salvataggio, accessi)."""
import asyncio
import tempfile
import time
import unittest
from pathlib import Path

from aiohttp import WSMsgType
from aiohttp.test_utils import AioHTTPTestCase

from siaip import auth, dc09
from siaip.receiver import MAX_FRAME, FrameHandler, Spool
from siaip.server import Centrale, Config, SafeCsv, make_app
from siaip.store import Store

H = {"X-Requested-With": "siaip"}
KEY = "0123456789ABCDEF0123456789ABCDEF"


def pw(name: str) -> str:
    return f"Chiave-{name[::-1]}-2026"


def frame(account: str, seq: int = 1, data: str = "Nri1/BA01", key: bytes | None = None) -> str:
    return dc09.build_frame("SIA-DCS", seq, account, data, key=key).decode().strip("\n\r")


def handler():
    got = []
    h = FrameHandler(got.append, lambda *a: None)
    return h, got


class ReceiverHardeningTest(unittest.TestCase):
    def test_oversized_frame_is_refused(self):
        h, got = handler()
        big = frame("AB12", 1, "Nri1/BA01" + "X" * (MAX_FRAME + 10))
        self.assertIn(b'"NAK"', h.handle(big, "9.9.9.9:1"))
        self.assertEqual(got, [])

    def test_plaintext_refused_for_encrypted_account(self):
        h, got = handler()
        h.configure({"keys": {"AB12": KEY}})
        self.assertIn(b'"NAK"', h.handle(frame("AB12", 1), "9.9.9.9:1"))
        self.assertEqual(got, [])
        reply = h.handle(frame("AB12", 2, key=dc09.parse_key(KEY)), "9.9.9.9:1")
        self.assertNotIn(b'"NAK"', reply)
        self.assertEqual(len(got), 1)

    def test_same_sequence_with_other_content_is_a_new_message(self):
        h, got = handler()
        h.handle(frame("CD34", 5, "Nri1/BA01"), "1.1.1.1:1")
        h.handle(frame("CD34", 5, "Nri1/BA01"), "1.1.1.1:1")      # ritrasmissione: una volta sola
        h.handle(frame("CD34", 5, "Nri1/FA02"), "1.1.1.1:1")      # stesso numero, allarme diverso
        self.assertEqual(len(got), 2)

    def test_udp_garbage_does_not_ban(self):
        h, _ = handler()
        for _ in range(40):
            h.handle("spazzatura", "7.7.7.7:1", can_ban=False)
        self.assertFalse(h.guard.banned("7.7.7.7"))
        for _ in range(40):
            h.handle("spazzatura", "8.8.8.8:1")
        self.assertTrue(h.guard.banned("8.8.8.8"))

    def test_spool_batch_respects_size(self):
        with tempfile.TemporaryDirectory() as d:
            sp = Spool(str(Path(d) / "s.db"))
            for i in range(5):
                sp.put({"raw": "x" * 1000, "n": i})
            self.assertEqual(len(sp.batch(100, max_bytes=2500)), 2)
            self.assertEqual(len(sp.batch(100, max_bytes=10)), 1)        # almeno uno: la coda avanza sempre
            self.assertEqual(len(sp.batch(3)), 3)
            sp.db.close()

    def test_backup_rotation_keeps_protected_copy(self):
        with tempfile.TemporaryDirectory() as d:
            st = Store(str(Path(d) / "t.db"))
            first = st.backup(str(Path(d) / "b"), keep=5)
            for _ in range(3):
                time.sleep(0.02)
                st.backup(str(Path(d) / "b"), keep=5)
            st.backup(str(Path(d) / "b"), keep=1, protect=first)
            left = sorted(p.name for p in (Path(d) / "b").glob("siaip-*.db"))
            self.assertIn(Path(first).name, left)
            self.assertEqual(len(left), 2)
            st.close()

    def test_csv_cells_cannot_become_formulas(self):
        self.assertEqual(SafeCsv.cell("=HYPERLINK(\"x\")"), "'=HYPERLINK(\"x\")")
        self.assertEqual(SafeCsv.cell("@SUM(A1)"), "'@SUM(A1)")
        self.assertEqual(SafeCsv.cell("Villa Nord"), "Villa Nord")
        self.assertEqual(SafeCsv.cell(-3), -3)


class AccessHardeningTest(AioHTTPTestCase):
    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        cfgfile = Path(self.tmp.name) / "config.toml"
        cfgfile.write_text('[receiver]\nmode = "integrato"\nport = 47124\n[storage]\ndb = "t.db"\n')
        self.cfg = Config(str(cfgfile))
        self.store = Store(self.cfg.db)
        self.store.set_settings({"mfa_privileged": False})
        self.store.create_user("capo", auth.hash_password("password-capo"), "admin", "Capo")
        self.store.save_customer({"account": "AB12", "name": "Villa Nord", "zones": [], "users": []})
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

    async def make_group_user(self, group: str, perms: list, user: str) -> int:
        r = await self.client.post("/api/groups", json={"name": group, "perms": perms}, headers=H)
        self.assertEqual(r.status, 200, await r.text())
        gid = (await r.json())["id"]
        r = await self.client.post("/api/users", json={"username": user, "password": pw(user),
                                                       "group_id": gid}, headers=H)
        self.assertEqual(r.status, 200, await r.text())
        return gid

    # ------------------------------------------------------------------ salvataggio atomico
    async def test_failed_processing_is_not_accepted_and_retry_works(self):
        got = []
        FrameHandler(got.append, lambda *a: None).handle(frame("AB12", 9), "1.2.3.4:5")
        it = dict(got[0], uid="prova-1")
        real = self.rx.process_item
        calls = {"n": 0}

        def broken(*a, **k):
            calls["n"] += 1
            raise RuntimeError("disco pieno")
        self.rx.process_item = broken
        self.assertEqual(self.rx.ingest([it], None), [])                  # niente ACK al ricevitore
        self.rx.process_item = real
        self.assertEqual(self.rx.ingest([it], None), ["prova-1"])         # la ritrasmissione viene salvata
        self.assertEqual(self.rx.ingest([it], None), ["prova-1"])         # e non duplicata
        self.assertEqual(len(self.store.list_events(account="AB12")), 1)
        self.assertEqual(calls["n"], 1)

    # ------------------------------------------------------------------ doppia verifica
    async def test_totp_attempts_count_across_tickets(self):
        await self.login("capo", "password-capo")
        secret = (await (await self.client.post("/api/me/2fa/setup", headers=H)).json())["secret"]
        r = await self.client.post("/api/me/2fa/enable", json={"password": "password-capo",
                                                               "code": auth.totp_now(secret)}, headers=H)
        self.assertEqual(r.status, 200, await r.text())
        await self.logout()
        wrong = 0
        status = None
        while wrong < 12:
            t = (await (await self.login("capo", "password-capo")).json())["ticket"]
            for _ in range(6):
                r = await self.client.post("/api/login/2fa", json={"ticket": t, "code": "000000"}, headers=H)
                status = r.status
                if status == 429:
                    break
                wrong += 1
            if status == 429:
                break
        self.assertEqual(wrong, 10)                                        # rifare l'accesso non azzera il conto
        t = (await (await self.login("capo", "password-capo")).json())["ticket"]
        r = await self.client.post("/api/login/2fa", json={"ticket": t, "code": auth.totp_now(secret, time.time() + 30)},
                                   headers=H)
        self.assertEqual(r.status, 429)                                    # bloccato anche con il codice giusto

    # ------------------------------------------------------------------ permesso «utenti» non è amministratore
    async def test_user_managers_cannot_escalate(self):
        await self.login("capo", "password-capo")
        groups = {g["key"]: g for g in (await (await self.client.get("/api/users")).json())["groups"]}
        gid = await self.make_group_user("Gestori", ["users", "events.view"], "gestore")
        capo_id = self.store.get_user(username="capo")["id"]
        await self.logout()
        await self.login("gestore", pw("gestore"))
        r = await self.client.post("/api/users", json={"username": "nuovoadmin", "password": "Chiave-nuovo-2026",
                                                       "group_id": groups["admin"]["id"]}, headers=H)
        self.assertEqual(r.status, 403)
        self.assertEqual((await self.client.put(f"/api/users/{capo_id}", json={"password": "Presa-in-carico-2026"},
                                                headers=H)).status, 403)
        self.assertEqual((await self.client.post(f"/api/users/{capo_id}/2fa/reset", headers=H)).status, 403)
        self.assertEqual((await self.client.delete(f"/api/users/{capo_id}", headers=H)).status, 403)
        self.assertEqual((await self.client.post("/api/groups", json={"name": "Furbi", "perms": ["settings"]},
                                                 headers=H)).status, 403)
        self.assertEqual((await self.client.put(f"/api/groups/{gid}", json={"name": "Gestori",
                                                                            "perms": ["users", "settings"]},
                                                headers=H)).status, 403)
        self.assertEqual((await self.client.put(f"/api/groups/{groups['operator']['id']}",
                                                json={"name": "Operatori", "perms": ["events.view"]},
                                                headers=H)).status, 403)       # ha permessi che il gestore non ha
        r = await self.client.post("/api/users", json={"username": "collega", "password": pw("collega"),
                                                       "group_id": gid}, headers=H)
        self.assertEqual(r.status, 200, await r.text())                      # nel proprio perimetro sì
        self.assertTrue(auth.verify_password("password-capo", self.store.get_user(capo_id)["pw_hash"]))

    # ------------------------------------------------------------------ tempo reale
    async def _next(self, ws, timeout=1.5):
        try:
            while True:
                m = await ws.receive(timeout=timeout)
                if m.type != WSMsgType.TEXT:
                    return m
                if m.json().get("type") not in ("presence", "accounts"):
                    return m
        except asyncio.TimeoutError:
            return None

    async def test_websocket_needs_event_permission_and_closes_on_logout(self):
        await self.login("capo", "password-capo")
        await self.make_group_user("Solo report", ["reports"], "contabile")
        await self.logout()
        await self.login("contabile", pw("contabile"))
        ws = await self.client.ws_connect("/ws")
        self.rx.handle_frame(frame("AB12", 1), "1.1.1.1:1")
        self.assertIsNone(await self._next(ws, 0.8))                        # nessun allarme senza il permesso
        await ws.close()
        await self.logout()

        await self.login("capo", "password-capo")
        ws = await self.client.ws_connect("/ws")
        self.rx.handle_frame(frame("AB12", 2), "1.1.1.1:1")
        m = await self._next(ws)
        self.assertEqual(m.type, WSMsgType.TEXT)
        self.assertEqual(m.json()["type"], "event")
        await self.client.post("/api/logout", headers=H)
        m = await self._next(ws)
        self.assertIsNotNone(m)
        self.assertIn(m.type, (WSMsgType.CLOSE, WSMsgType.CLOSED, WSMsgType.CLOSING))
        await ws.close()

    async def test_websocket_closes_when_user_disabled(self):
        await self.login("capo", "password-capo")
        await self.make_group_user("Sala", ["events.view"], "turno")
        uid = self.store.get_user(username="turno")["id"]
        await self.logout()
        await self.login("turno", pw("turno"))
        ws = await self.client.ws_connect("/ws")
        self.store.update_user(uid, enabled=0)
        self.rx.revalidate_clients()
        m = await self._next(ws)
        self.assertIsNotNone(m)
        self.assertIn(m.type, (WSMsgType.CLOSE, WSMsgType.CLOSED, WSMsgType.CLOSING))
        await ws.close()



    async def test_error_after_save_does_not_duplicate(self):
        got = []
        FrameHandler(got.append, lambda *a: None).handle(frame("AB12", 11), "1.2.3.4:5")
        it = dict(got[0], uid="prova-2")

        def broken(*a, **k):
            raise RuntimeError("notifica non riuscita")
        self.rx._after_save = broken
        self.assertEqual(self.rx.ingest([it], None), ["prova-2"])         # salvato: si conferma lo stesso
        self.assertEqual(self.rx.ingest([it], None), ["prova-2"])
        self.assertEqual(len(self.store.list_events(account="AB12")), 1)

    async def test_failed_sink_is_not_marked_as_received(self):
        calls = {"n": 0}
        got = []

        def sink(item):
            calls["n"] += 1
            if calls["n"] == 1:
                raise OSError("coda piena")
            got.append(item)
        h = FrameHandler(sink, lambda *a: None)
        self.assertIn(b'"NAK"', h.handle(frame("AB12", 12), "1.1.1.1:1"))
        self.assertNotIn(b'"NAK"', h.handle(frame("AB12", 12), "1.1.1.1:1"))   # la ritrasmissione si salva
        self.assertEqual(len(got), 1)

    async def test_admin_password_reset_ends_sessions(self):
        await self.login("capo", "password-capo")
        await self.make_group_user("Sala", ["events.view"], "turno")
        uid = self.store.get_user(username="turno")["id"]
        await self.logout()
        await self.login("turno", pw("turno"))
        tok = self.client.session.cookie_jar.filter_cookies(self.client.make_url("/"))["siaip_session"].value
        self.client.session.cookie_jar.clear()
        self.assertIsNotNone(self.store.session_peek(auth.token_hash(tok)))
        await self.login("capo", "password-capo")
        r = await self.client.put(f"/api/users/{uid}", json={"password": "Nuova-chiave-di-sala-2026"}, headers=H)
        self.assertEqual(r.status, 200, await r.text())
        self.assertIsNone(self.store.session_peek(auth.token_hash(tok)))
        self.assertEqual((await self.client.get("/api/me")).status, 200)    # chi l'ha cambiata resta dentro


if __name__ == "__main__":
    unittest.main()
