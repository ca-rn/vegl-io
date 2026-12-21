#!/usr/bin/env python3
"""
Simula una centrale che invia eventi SIA DC-09 al ricevitore, per provare l'impianto senza allarmi veri.

Esempi:
  python3 tools/simula_centrale.py                              # allarme furto zona 1, account 1234
  python3 tools/simula_centrale.py --sia "Nri1/AT"              # mancanza rete
  python3 tools/simula_centrale.py --cid "1130 01 003"          # Contact ID: allarme furto zona 3
  python3 tools/simula_centrale.py --null                       # supervisione
  python3 tools/simula_centrale.py --udp --key 0123456789ABCDEF0123456789ABCDEF
"""
import argparse
import socket
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from siaip import dc09  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=10001)
    ap.add_argument("--account", default="1234")
    ap.add_argument("--seq", type=int, default=1)
    ap.add_argument("--key", help="chiave AES dell'account (attiva la cifratura)")
    ap.add_argument("--udp", action="store_true")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--sia", help='dati SIA-DCS, es. "Nri1/BA01"')
    g.add_argument("--cid", help='dati Contact ID, es. "1130 01 001"')
    g.add_argument("--null", action="store_true", help="messaggio di supervisione")
    a = ap.parse_args()

    if a.null:
        msg_id, data = "NULL", ""
    elif a.cid:
        msg_id, data = "ADM-CID", a.cid
    else:
        msg_id, data = "SIA-DCS", a.sia or "Nri1/BA01"

    key = dc09.parse_key(a.key)
    frame = dc09.build_frame(msg_id, a.seq, a.account, data, key=key)
    print("->", frame)

    if a.udp:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(5)
        s.sendto(frame, (a.host, a.port))
        resp, _ = s.recvfrom(4096)
    else:
        s = socket.create_connection((a.host, a.port), timeout=5)
        s.sendall(frame)
        resp = b""
        while not resp.endswith(b"\r"):
            chunk = s.recv(4096)
            if not chunk:
                break
            resp += chunk
    s.close()
    print("<-", resp)

    text = resp.decode("latin-1").strip("\n\r")
    if '"ACK"' in text or '"*ACK"' in text:
        if key and '"*ACK"' in text:
            enc = text.split("[", 1)[1]
            print("   ACK cifrato, contenuto:", dc09.decrypt_block(key, enc))
        print("OK: il ricevitore ha confermato")
    else:
        print("ATTENZIONE: risposta diversa da ACK")
        sys.exit(1)


if __name__ == "__main__":
    main()
