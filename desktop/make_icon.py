"""Draw the same dark Py mark as the site favicon and save icon.png."""
import struct
import zlib
from pathlib import Path

W = 64
BG = (0x1D, 0x24, 0x30, 255)
FG = (0xF4, 0xEF, 0xE4, 255)

# 5x7 glyphs.
P = (
    "11110",
    "10001",
    "10001",
    "11110",
    "10000",
    "10000",
    "10000",
)
Y = (
    "10001",
    "01010",
    "00100",
    "00100",
    "00100",
    "00100",
    "00100",
)


def rounded(x, y):
    radius = 14
    corners = (
        (radius, radius),
        (W - 1 - radius, radius),
        (radius, W - 1 - radius),
        (W - 1 - radius, W - 1 - radius),
    )
    for cx, cy in corners:
        if (x < radius or x >= W - radius) and (y < radius or y >= W - radius):
            if (x - cx) ** 2 + (y - cy) ** 2 > radius ** 2:
                return False
    return True


def paint():
    pixels = bytearray(W * W * 4)
    for y in range(W):
        for x in range(W):
            color = BG if rounded(x, y) else (0, 0, 0, 0)
            i = (y * W + x) * 4
            pixels[i:i + 4] = bytes(color)
    scale = 4
    glyph_w = 5 * scale
    gap = scale
    block_w = glyph_w * 2 + gap
    block_h = 7 * scale
    left = (W - block_w) // 2
    top = (W - block_h) // 2 + 1
    for glyph, origin in ((P, left), (Y, left + glyph_w + gap)):
        for row, line in enumerate(glyph):
            for col, bit in enumerate(line):
                if bit != "1":
                    continue
                for dy in range(scale):
                    for dx in range(scale):
                        x = origin + col * scale + dx
                        y = top + row * scale + dy
                        if 0 <= x < W and 0 <= y < W and rounded(x, y):
                            i = (y * W + x) * 4
                            pixels[i:i + 4] = bytes(FG)
    return bytes(pixels)


def chunk(tag, data):
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)


def png(raw):
    rows = b"".join(b"\x00" + raw[y * W * 4:(y + 1) * W * 4] for y in range(W))
    ihdr = struct.pack(">IIBBBBB", W, W, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b"")


Path(__file__).with_name("icon.png").write_bytes(png(paint()))
