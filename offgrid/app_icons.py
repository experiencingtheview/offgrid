"""Small local app icon PNGs shared by Studio and the phone pages."""

from __future__ import annotations

import struct
import zlib


def _png_chunk(kind: bytes, payload: bytes) -> bytes:
    return (
        struct.pack(">I", len(payload))
        + kind
        + payload
        + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
    )


def app_icon_png(size: int) -> bytes:
    """Draw a tiny local app icon so the PWA has real PNG install icons."""

    if size not in (192, 512):
        raise ValueError("app icon size must be 192 or 512")
    background = (23, 25, 29, 255)
    orange = (255, 138, 61, 255)
    centre = size / 2.0
    outer = size * 0.41
    inner = size * 0.30
    rows = bytearray()
    for y in range(size):
        rows.append(0)  # PNG filter type: none
        for x in range(size):
            dx = x + 0.5 - centre
            dy = y + 0.5 - centre
            distance = (dx * dx + dy * dy) ** 0.5
            colour = orange if inner <= distance <= outer else background
            rows.extend(colour)
    raw = bytes(rows)
    header = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (
        header
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", zlib.compress(raw, 9))
        + _png_chunk(b"IEND", b"")
    )
