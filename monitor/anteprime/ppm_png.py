#!/usr/bin/env python3
"""Converte le immagini PPM delle anteprime in PNG (solo libreria standard)."""
import struct
import sys
import zlib
from pathlib import Path


def chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def convert(src: Path) -> Path:
    raw = src.read_bytes()
    parts = raw.split(b"\n", 3)
    if parts[0] != b"P6":
        raise SystemExit(f"{src}: non è un PPM P6")
    w, h = map(int, parts[1].split())
    px = parts[3]
    rows = b"".join(b"\x00" + px[y * w * 3:(y + 1) * w * 3] for y in range(h))
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))
    dst = src.with_suffix(".png")
    dst.write_bytes(png)
    src.unlink()
    return dst


if __name__ == "__main__":
    for p in sorted(Path(sys.argv[1]).glob("*.ppm")):
        print(convert(p))
