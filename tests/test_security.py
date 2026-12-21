"""Test delle misure di sicurezza (NIS2 art. 21/23, ISO/IEC 27001 Allegato A)."""
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from aiohttp.test_utils import AioHTTPTestCase

from siaip import auth
from siaip.server import Centrale, Config, make_app
from siaip.store import Store

H = {"X-Requested-With": "siaip"}


def ago(**kw) -> str:
    return (datetime.now(timezone.utc) - timedelta(**kw)).isoformat(timespec="seconds")


class SecurityTest(AioHTTPTestCase):
    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        cfgfile = Path(self.tmp.name) / "config.toml"
        cfgfile.write_text('[receiver]\nmode = "integrato"\n[storage]\ndb = "t.db"\n')
        self.cfg = Config(str(cfgfile))
        self.store = Store(self.cfg.db)
        self.store.create_user("capo", auth.hash_password("Segreta-di-prova-1"), "admin", "Capo")
        self.store.create_user("oper", auth.hash_password("Segreta-di-prova-2"), "operator")
        self.rx = Centrale(self.cfg, self.store)
        return make_app(self.rx, self.cfg)

    async def asyncTearDown(self):
        await super().asyncTearDown()
        self.store.close()
        self.tmp.cleanup()

    async def login(self, user, pw):
        return await self.client.post("/api/login", json={"username": user, "password": pw}, headers=H)

    async def admin(self):
        """Amministratore con la doppia verifica configurata al primo accesso (obbligatoria di serie)."""
        r = await (await self.login("capo", "Segreta-di-prova-1")).json()
        self.assertTrue(r.get("setup_2fa"), r)
        s = await (await self.client.post("/api/login/2fa/setup", json={"ticket": r["ticket"]}, headers=H)).json()
        ok = await self.client.post("/api/login/2fa", json={"ticket": r["ticket"], "code": auth.totp_now(s["secret"])},
                                    headers=H)
        self.assertEqual(ok.status, 200, await ok.text())

    # ------------------------------------------------------------------ autenticazione
    async def test_mfa_mandatory_for_privileged(self):
        # l'operatore (senza permessi di amministrazione) entra con la sola password
        r = await (await self.login("oper", "Segreta-di-prova-2")).json()
        self.assertEqual(r["username"], "oper")
        self.client.session.cookie_jar.clear()
        # una sessione già aperta di un amministratore senza doppia verifica non può fare altro che attivarla
        tok, th = auth.new_token()
        self.store.add_session(th, self.store.get_user(username="capo")["id"], 1, "127.0.0.1")
        hdr = {"Cookie": f"siaip_session={tok}"}
        r = await self.client.get("/api/events", headers=hdr)
        self.assertEqual((r.status, (await r.json())["code"]), (403, "2fa_required"))
        me = await (await self.client.get("/api/me", headers=hdr)).json()
        self.assertTrue(me["mfa_required"])
        self.assertEqual((await self.client.post("/api/me/2fa/setup", headers={**hdr, **H})).status, 200)
        # al login la configurazione è obbligatoria
        await self.admin()
        self.assertEqual((await self.client.get("/api/events")).status, 200)
        r = await self.client.post("/api/me/2fa/disable", json={"password": "Segreta-di-prova-1"}, headers=H)
        self.assertEqual(r.status, 400)

    async def test_password_policy_and_idle_timeout(self):
        await self.admin()
        r = await self.client.post("/api/users", json={"username": "mario", "password": "mario-1234567",
                                                       "group_id": 3}, headers=H)
        self.assertIn("nome utente", (await r.json())["error"])
        r = await self.client.post("/api/users", json={"username": "mario", "password": "corta-1", "group_id": 3}, headers=H)
        self.assertIn("12", (await r.json())["error"])
        r = await self.client.put("/api/settings", json={"password_min_length": 4}, headers=H)
        self.assertEqual(r.status, 400)
        r = await self.client.put("/api/settings", json={"session_idle_minutes": 5}, headers=H)
        self.assertEqual(r.status, 200)
        self.assertEqual((await self.client.get("/api/me")).status, 200)
        with self.store.lock, self.store.db:
            self.store.db.execute("UPDATE sessions SET last_seen=?", (ago(minutes=10),))
        self.assertEqual((await self.client.get("/api/me")).status, 401)      # sessione chiusa per inattività

    async def test_brute_force_opens_incident(self):
        for _ in range(5):
            await self.login("capo", "sbagliata-sbagliata")
        incs = self.store.list_incidents()
        self.assertEqual(len(incs), 1)
        self.assertTrue(incs[0]["source"].startswith("forza-bruta-"))
        self.assertEqual(incs[0]["status"], "da_valutare")
        self.assertTrue(any(a["action"] == "accesso_bloccato" for a in self.store.list_audit()))

    # ------------------------------------------------------------------ registro attività a catena
    async def test_audit_chain_detects_tampering(self):
        for i in range(5):
            self.store.audit("prova", "1.2.3.4", "nota", f"riga {i}")
        self.assertTrue(self.store.verify_audit()["ok"])
        with self.store.lock, self.store.db:
            self.store.db.execute("UPDATE audit SET detail='cambiata' WHERE detail='riga 2'")
        v = self.store.verify_audit()
        self.assertFalse(v["ok"])
        self.assertEqual(v["errors"][0]["why"], "contenuto modificato")
        await self.admin()
        r = await (await self.client.post("/api/security/audit/verify", headers=H)).json()
        self.assertFalse(r["ok"])
        self.assertTrue(any(i["source"] == "registro-attivita" and i["severity"] == "critica"
                            for i in self.store.list_incidents()))
        csv = await (await self.client.get("/api/security/audit.csv")).text()
        self.assertIn("Impronta precedente", csv)

    async def test_audit_chain_detects_deleted_row(self):
        for i in range(4):
            self.store.audit("prova", "-", "nota", f"riga {i}")
        with self.store.lock, self.store.db:
            self.store.db.execute("DELETE FROM audit WHERE detail='riga 1'")
        self.assertFalse(self.store.verify_audit()["ok"])

    # ------------------------------------------------------------------ incidenti NIS2
    async def test_incident_deadlines(self):
        await self.admin()
        r = await self.client.post("/api/security/incidents", json={
            "title": "Server irraggiungibile per attacco DDoS", "category": "disponibilita", "severity": "alta",
            "significant": True, "detected_at": ago(hours=30)}, headers=H)
        self.assertEqual(r.status, 200, await r.text())
        inc = await r.json()
        dl = {d["key"]: d for d in inc["deadlines"]}
        self.assertTrue(dl["early_warning"]["overdue"])           # 24 ore passate senza preallarme
        self.assertFalse(dl["notification"]["overdue"])           # 72 ore non ancora
        self.assertTrue(inc["overdue"])
        r = await self.client.put(f"/api/security/incidents/{inc['id']}", json={"early_warning_at": ago(hours=2),
                                                                               "authority_ref": "CSIRT-123"}, headers=H)
        inc = await r.json()
        self.assertFalse(inc["overdue"])
        self.assertEqual((await self.client.put(f"/api/security/incidents/{inc['id']}", json={"status": "boh"},
                                                headers=H)).status, 400)
        r = await self.client.put(f"/api/security/incidents/{inc['id']}", json={"status": "chiuso"}, headers=H)
        self.assertIsNotNone((await r.json())["closed_at"])
        # gli operatori non vedono il registro degli incidenti
        self.client.session.cookie_jar.clear()
        await self.login("oper", "Segreta-di-prova-2")
        self.assertEqual((await self.client.get("/api/security/incidents")).status, 403)

    # ------------------------------------------------------------------ conformità, accessi, backup
    async def test_compliance_review_and_attestation(self):
        await self.admin()
        c = await (await self.client.get("/api/security/compliance")).json()
        keys = {i["key"]: i for i in c["items"]}
        self.assertEqual(keys["mfa_admin"]["status"], "ok")
        self.assertEqual(keys["review"]["status"], "warn")
        self.assertEqual(keys["risk"]["status"], "todo")
        self.assertIn("A.8.15", keys["audit_chain"]["iso"])
        self.assertEqual((await self.client.post("/api/security/compliance/attest",
                                                 json={"key": "risk", "note": "DVR 2026 approvato"}, headers=H)).status, 200)
        self.assertEqual((await self.client.post("/api/security/access/reviewed", json={"note": "ok"}, headers=H)).status,
                         200)
        c = await (await self.client.get("/api/security/compliance")).json()
        keys = {i["key"]: i for i in c["items"]}
        self.assertEqual((keys["risk"]["status"], keys["review"]["status"]), ("ok", "ok"))
        rev = await (await self.client.get("/api/security/access")).json()
        capo = next(u for u in rev["users"] if u["username"] == "capo")
        self.assertTrue(capo["privileged"] and capo["totp_enabled"])
        csv = await (await self.client.get("/api/security/access?format=csv")).text()
        self.assertIn("Doppia verifica", csv)

    async def test_inactive_users_disabled(self):
        uid = self.store.get_user(username="oper")["id"]
        self.store.update_user(uid, last_login=ago(days=120))
        self.rx.daily_security()
        self.assertFalse(self.store.get_user(uid)["enabled"])
        self.assertTrue(self.store.get_user(username="capo")["enabled"])     # l'ultimo amministratore resta

    async def test_backup_tampering_detected(self):
        await self.admin()
        name = (await (await self.client.post("/api/backups", headers=H)).json())["name"]
        (await self.client.get("/api/backups"))
        with open(Path(self.cfg.backup_dir) / name, "ab") as f:
            f.write(b"\0" * 10)
        r = await (await self.client.post("/api/backups/reindex", headers=H)).json()
        self.assertEqual(r["invalid"], 1)
        b = (await (await self.client.get("/api/backups")).json())["backups"][0]
        self.assertTrue(b["info"].get("tampered"))
        r = await self.client.post(f"/api/backups/{name}/restore", json={"confirm": name}, headers=H)
        self.assertEqual(r.status, 400)
