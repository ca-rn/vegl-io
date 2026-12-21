"""Test del ricevitore SMTP (allarmi e foto via email):  python -m unittest discover tests"""
import asyncio
import datetime as dt
import smtplib
import ssl
import tempfile
import unittest
from email.message import EmailMessage
from pathlib import Path

from aiohttp.test_utils import AioHTTPTestCase

from siaip import auth, smtp
from siaip.server import Config, Receiver, make_app
from siaip.store import Store

H = {"X-Requested-With": "siaip"}
JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00" + b"\x00" * 200 + b"\xff\xd9"


def camera_email(subject: str, body: str, images: int = 1, fake: bool = False) -> EmailMessage:
    m = EmailMessage()
    m["From"] = "nvr@cliente.example"
    m["To"] = "allarmi@centrale.example"
    m["Subject"] = subject
    m["Date"] = "Mon, 21 Dec 2026 15:10:00 +0100"
    m.set_content(body)
    for i in range(images):
        m.add_attachment(JPEG, maintype="image", subtype="jpeg", filename=f"CH01_{i}.jpg")
    if fake:
        m.add_attachment(b"non sono una foto", maintype="image", subtype="jpeg", filename="finta.jpg")
    return m


def self_signed(folder: Path) -> tuple[str, str]:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(days=1))
            .not_valid_after(now + dt.timedelta(days=30)).sign(key, hashes.SHA256()))
    crt, k = folder / "c.crt", folder / "c.key"
    crt.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    k.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                    serialization.NoEncryption()))
    return str(crt), str(k)


class ClassifyTest(unittest.TestCase):
    def test_brands(self):
        cases = {
            "Motion Detection Alarm": ("alarm", "Movimento rilevato"),          # Hikvision
            "Alarm Event: Motion Detect": ("alarm", "Movimento rilevato"),      # Dahua
            "Line Crossing Detection": ("alarm", "Attraversamento linea"),
            "Intrusion Detection started": ("alarm", "Intrusione in area"),
            "Rilevamento persona - Ingresso": ("alarm", "Persona rilevata"),
            "Video Loss": ("tamper", "Manomissione telecamera (email)"),
            "Video Tampering Alarm": ("tamper", "Manomissione telecamera (email)"),
            "HDD Full": ("fault", "Guasto dispositivo video (email)"),
            "Test email from NVR": ("test", "Email di prova dall'impianto"),
            "Smoke detected": ("fire", "Allarme incendio (email)"),
            "Qualcosa di sconosciuto": ("alarm", "Allarme via email"),
        }
        for subj, (cat, desc) in cases.items():
            k = smtp.classify(subj, "")
            self.assertEqual((k.category, k.description), (cat, desc), subj)

    def test_channel(self):
        self.assertEqual(smtp.channel_of("Motion on Camera 03", ""), "3")
        self.assertEqual(smtp.channel_of("Alarm", "Channel No.: 12"), "12")
        self.assertEqual(smtp.channel_of("Evento CH2 ingresso", ""), "2")
        self.assertEqual(smtp.channel_of("Alarm", "nessun numero"), "")

    def test_parse_skips_fake_images(self):
        p = smtp.parse_message(bytes(camera_email("Motion", "Camera 1", images=2, fake=True)))
        self.assertEqual(len(p.images), 2)
        self.assertTrue(all(ext == "jpg" for _, ext, _ in p.images))
        self.assertEqual(p.subject, "Motion")

    def test_html_body(self):
        m = EmailMessage()
        m["Subject"] = "Evento"
        m.set_content("<html><body><p>Intrusion</p><script>x()</script><b>Camera 4</b></body></html>",
                      subtype="html")
        p = smtp.parse_message(bytes(m))
        self.assertIn("Intrusion", p.body)
        self.assertNotIn("x()", p.body)
        self.assertEqual(smtp.channel_of(p.subject, p.body), "4")


class SMTPTest(AioHTTPTestCase):
    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        crt, key = self_signed(Path(self.tmp.name))
        cfgfile = Path(self.tmp.name) / "config.toml"
        cfgfile.write_text(f'[storage]\ndb = "t.db"\n[smtp]\nenabled = true\nhost = "127.0.0.1"\nports = [0]\n'
                           f'tls_ports = []\nhostname = "localhost"\ncert = "{crt}"\nkey = "{key}"\nmax_mb = 1\n'
                           .replace("\\", "/"))
        self.cfg = Config(str(cfgfile))
        self.store = Store(self.cfg.db)
        self.store.set_settings({"mfa_privileged": False})
        self.store.create_user("capo", auth.hash_password("password-capo"), "admin", "Capo")
        self.store.create_user("oper", auth.hash_password("password-oper"), "operator")
        self.store.save_customer({"account": "4321", "name": "Villa Rossi",
                                  "zones": [{"number": "3", "name": "Telecamera giardino"}]})
        self.rx = Receiver(self.cfg, self.store)
        await self.rx.smtp.start()
        self.port = self.rx.smtp.servers[0].sockets[0].getsockname()[1]
        return make_app(self.rx, self.cfg)

    async def asyncTearDown(self):
        await self.rx.smtp.stop()
        await super().asyncTearDown()
        self.store.close()
        self.tmp.cleanup()

    async def login(self, user, pw):
        return await self.client.post("/api/login", json={"username": user, "password": pw}, headers=H)

    async def new_password(self) -> str:
        await self.login("capo", "password-capo")
        r = await self.client.post("/api/customers/1/smtp", headers=H)
        self.assertEqual(r.status, 200)
        d = await r.json()
        self.assertEqual(d["username"], "4321")
        return d["password"]

    def send(self, user, pw, msg, starttls=False):
        with smtplib.SMTP("127.0.0.1", self.port, timeout=10) as s:
            s.ehlo()
            if starttls:
                ctx = ssl.create_default_context()
                ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
                s.starttls(context=ctx)
                s.ehlo()
            s.login(user, pw)
            return s.send_message(msg)

    async def run_sync(self, fn, *a, **kw):
        return await asyncio.get_running_loop().run_in_executor(None, lambda: fn(*a, **kw))

    async def test_email_becomes_event_with_photos(self):
        pw = await self.new_password()
        await self.run_sync(self.send, "4321", pw, camera_email("Motion Detection on Camera 3", "Ora: 15:10", 2))
        ev = self.store.list_events(limit=1)[0]
        self.assertEqual((ev["account"], ev["protocol"], ev["category"]), ("4321", "SMTP", "alarm"))
        self.assertEqual((ev["zone"], ev["zone_name"], ev["media"]), ("3", "Telecamera giardino", 2))
        self.assertEqual(ev["site"], "Villa Rossi")
        d = await (await self.client.get(f"/api/events/{ev['id']}")).json()
        self.assertEqual(len(d["media"]), 2)
        r = await self.client.get(d["media"][0]["url"])
        self.assertEqual((r.status, r.headers["Content-Type"]), (200, "image/jpeg"))
        self.assertEqual(await r.read(), JPEG)
        # l'operatore vede le foto, chi non ha fatto l'accesso no
        await self.client.post("/api/logout", headers=H)
        self.assertEqual((await self.client.get(d["media"][0]["url"])).status, 401)
        await self.login("oper", "password-oper")
        self.assertEqual((await self.client.get(d["media"][0]["url"])).status, 200)
        # un operatore non può generare password SMTP
        self.assertEqual((await self.client.post("/api/customers/1/smtp", headers=H)).status, 403)
        info = await (await self.client.get("/api/customers/1/smtp")).json()
        self.assertIsNotNone(info["login"]["last_used"])
        self.assertNotIn("password", info)

    async def test_starttls_and_user_as_address(self):
        pw = await self.new_password()
        await self.run_sync(self.send, "4321@centrale", pw, camera_email("Video Loss", "Channel 1", 0), starttls=True)
        ev = self.store.list_events(limit=1)[0]
        self.assertEqual((ev["category"], ev["media"]), ("tamper", 0))

    async def test_wrong_password_and_no_auth(self):
        await self.new_password()
        with self.assertRaises(smtplib.SMTPAuthenticationError):
            await self.run_sync(self.send, "4321", "sbagliata", camera_email("Motion", ""))
        with self.assertRaises(smtplib.SMTPAuthenticationError):
            await self.run_sync(self.send, "9999", "qualsiasi", camera_email("Motion", ""))

        def no_auth():
            with smtplib.SMTP("127.0.0.1", self.port, timeout=10) as s:
                s.ehlo()
                code, _ = s.mail("x@y")
                return code
        self.assertEqual(await self.run_sync(no_auth), 530)
        self.assertEqual(self.store.list_events(limit=5), [])

    async def test_password_reset_and_disable(self):
        old = await self.new_password()
        new = await self.new_password()
        with self.assertRaises(smtplib.SMTPAuthenticationError):
            await self.run_sync(self.send, "4321", old, camera_email("Motion", ""))
        await self.run_sync(self.send, "4321", new, camera_email("Motion", ""))
        self.assertEqual((await self.client.delete("/api/customers/1/smtp", headers=H)).status, 200)
        with self.assertRaises(smtplib.SMTPAuthenticationError):
            await self.run_sync(self.send, "4321", new, camera_email("Motion", ""))

    async def test_too_big(self):
        pw = await self.new_password()
        m = camera_email("Motion", "x" * (2 << 20), 0)       # limite di prova: 1 MB
        with self.assertRaises((smtplib.SMTPSenderRefused, smtplib.SMTPDataError)):
            await self.run_sync(self.send, "4321", pw, m)
        self.assertEqual(self.store.list_events(limit=5), [])

    async def test_orphan_images_deleted(self):
        pw = await self.new_password()
        await self.run_sync(self.send, "4321", pw, camera_email("Motion", "", 1))
        ev = self.store.list_events(limit=1)[0]
        files = list(self.rx.smtp.media_dir.rglob("*.jpg"))
        self.assertEqual(len(files), 1)
        with self.store.db:
            self.store.db.execute("DELETE FROM events WHERE id=?", (ev["id"],))
        self.assertEqual(self.rx.smtp.delete_orphans(), 1)
        self.assertFalse(files[0].exists())


if __name__ == "__main__":
    unittest.main()
