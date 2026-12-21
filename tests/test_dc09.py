"""Test del protocollo:  python3 -m unittest discover tests"""
import unittest

from siaip import codes, dc09


class TestDC09(unittest.TestCase):
    def test_crc_reference(self):
        # CRC-16/ARC di "123456789" = 0xBB3D (valore di riferimento)
        self.assertEqual(dc09.crc16(b"123456789"), 0xBB3D)

    def _roundtrip(self, msg_id, data, key=None):
        raw = dc09.build_frame(msg_id, 7, "1234", data, key=key).decode("latin-1")
        self.assertTrue(raw.startswith("\n") and raw.endswith("\r"))
        return dc09.parse_frame(raw.strip("\n\r"), {"1234": key})

    def test_sia_plain(self):
        f = self._roundtrip("SIA-DCS", "Nri1/BA01")
        self.assertEqual((f.msg_id, f.account, f.seq, f.data), ("SIA-DCS", "1234", "0007", "Nri1/BA01"))
        self.assertFalse(f.encrypted)
        self.assertIsNotNone(f.panel_time)

    def test_sia_encrypted(self):
        key = dc09.parse_key("0123456789ABCDEF0123456789ABCDEF")
        f = self._roundtrip("SIA-DCS", "Nri2/FA05", key)
        self.assertTrue(f.encrypted)
        self.assertEqual(f.data, "Nri2/FA05")
        ack = dc09.build_ack(f, key).decode().strip("\n\r")
        self.assertIn('"*ACK"0007', ack)
        plain = dc09.decrypt_block(key, ack.split("[", 1)[1])
        self.assertIn("|]_", plain)

    def test_encrypted_without_key_is_rejected(self):
        key = dc09.parse_key("0123456789ABCDEF0123456789ABCDEF")
        raw = dc09.build_frame("SIA-DCS", 1, "1234", "Nri1/BA01", key=key).decode().strip("\n\r")
        with self.assertRaises(dc09.DC09Error):
            dc09.parse_frame(raw, {})

    def test_bad_crc(self):
        raw = dc09.build_frame("SIA-DCS", 1, "1234", "Nri1/BA01").decode().strip("\n\r")
        with self.assertRaises(dc09.DC09Error):
            dc09.parse_frame("0000" + raw[4:], {})

    def test_null(self):
        f = self._roundtrip("NULL", "")
        self.assertTrue(f.is_heartbeat)
        ack = dc09.build_ack(f, None).decode()
        self.assertIn('"ACK"0007R0L0#1234[]', ack)

    def test_known_frame(self):
        # frame d'esempio con CRC calcolato a mano
        body = '"SIA-DCS"0002R1L232#78919[#78919|NRP]_14:12:04,09-25-2019'
        text = f"{dc09.crc16(body.encode()):04X}{len(body):04X}{body}"
        f = dc09.parse_frame(text, {})
        self.assertEqual((f.receiver, f.prefix, f.account, f.data), ("R1", "L232", "78919", "NRP"))


class TestCodes(unittest.TestCase):
    def test_sia_burglary(self):
        [e] = codes.decode("SIA-DCS", "Nri1/BA01")
        self.assertEqual((e.code, e.category, e.area, e.zone), ("BA", "alarm", "1", "01"))

    def test_sia_multiple_and_glued(self):
        ev = codes.decode("SIA-DCS", "Nri2BA05/BA06")
        self.assertEqual([(e.code, e.area, e.zone) for e in ev], [("BA", "2", "05"), ("BA", "2", "06")])

    def test_sia_open_user(self):
        [e] = codes.decode("SIA-DCS", "Nri1/OP3")
        self.assertEqual((e.category, e.user, e.zone), ("disarm", "3", ""))

    def test_cid_alarm_and_restore(self):
        [a] = codes.decode("ADM-CID", "1130 01 015")
        [r] = codes.decode("ADM-CID", "3130 01 015")
        self.assertEqual((a.category, a.zone, a.area), ("alarm", "15", "1"))
        self.assertEqual(r.category, "restore")

    def test_cid_arming(self):
        [d] = codes.decode("ADM-CID", "1401 01 002")
        [c] = codes.decode("ADM-CID", "3401 01 002")
        self.assertEqual((d.category, d.user), ("disarm", "2"))
        self.assertEqual(c.category, "arm")


if __name__ == "__main__":
    unittest.main()
