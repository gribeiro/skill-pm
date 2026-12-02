"""Small image files built in code for the image tests (pmtool/images.py):
valid PNG, GIF, WebP and JPEG files, headers that claim any size, and the
files that must be refused. No binary file is committed."""

import struct
import zlib

PNG_SIG = b"\x89PNG\r\n\x1a\n"


def _chunk(kind, data):
    return (struct.pack(">I", len(data)) + kind + data +
            struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))


def png(width=3, height=2, colour=(255, 0, 0)):
    """A real RGB PNG of ``width`` x ``height`` (one colour), decodable by
    any browser. Keep it small: the pixels are really there."""
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    row = b"\x00" + bytes(colour) * width
    return (PNG_SIG + _chunk(b"IHDR", ihdr) +
            _chunk(b"IDAT", zlib.compress(row * height)) +
            _chunk(b"IEND", b""))


def png_header(width, height, pad_to=0):
    """A PNG whose header claims ``width`` x ``height`` (no pixel data:
    the size check reads the header only), padded with zero bytes to
    ``pad_to`` bytes."""
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    data = PNG_SIG + _chunk(b"IHDR", ihdr) + _chunk(b"IEND", b"")
    return data + b"\x00" * max(0, pad_to - len(data))


def gif(width=1, height=1):
    """A 1x1 white GIF89a, its logical screen set to ``width`` x
    ``height``."""
    return (b"GIF89a" + struct.pack("<HH", width, height) +
            b"\x80\x00\x00\xff\xff\xff\x00\x00\x00!\xf9\x04\x01\x00\x00"
            b"\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01"
            b"\x00;")


# A real 1x1 lossless WebP (VP8L).
WEBP_1X1 = (b"RIFF\x1a\x00\x00\x00WEBPVP8L\r\x00\x00\x00/\x00\x00\x00\x10"
            b"\x07\x10\x11\x11\x88\x88\xfe\x07\x00")


def _riff(chunk, payload):
    body = b"WEBP" + chunk + struct.pack("<I", len(payload)) + payload
    return b"RIFF" + struct.pack("<I", len(body)) + body


def webp_vp8x(width, height):
    """An extended WebP header (VP8X) claiming ``width`` x ``height``."""
    payload = (b"\x00\x00\x00\x00" + (width - 1).to_bytes(3, "little") +
               (height - 1).to_bytes(3, "little"))
    return _riff(b"VP8X", payload)


def webp_vp8l(width, height):
    """A lossless WebP header (VP8L) claiming ``width`` x ``height``."""
    bits = (width - 1) | ((height - 1) << 14)
    return _riff(b"VP8L", b"\x2f" + bits.to_bytes(4, "little") + b"\x00")


def webp_vp8(width, height):
    """A lossy WebP header (VP8) claiming ``width`` x ``height``."""
    payload = (b"\x00\x00\x00" + b"\x9d\x01\x2a" +
               struct.pack("<HH", width, height) + b"\x00" * 4)
    return _riff(b"VP8 ", payload)


def jpeg(width=1440, height=900, sof=0xC0, before=b""):
    """A JPEG's markers up to its frame header: SOI, an APP0 (JFIF), a DQT
    and a DHT segment, ``before`` (more segments), then SOFn (``sof``)
    claiming ``width`` x ``height``, then EOI. Enough for the header
    walk; not decodable."""
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00\x01\x01\x00" \
        b"\x00\x01\x00\x01\x00\x00"
    dqt = b"\xff\xdb" + struct.pack(">H", 67) + b"\x00" + b"\x01" * 64
    dht = b"\xff\xc4" + struct.pack(">H", 20) + b"\x00" + b"\x00" * 16 + \
        b"\x00"
    frame = (bytes([0xFF, sof]) + struct.pack(">HBHHB", 17, 8, height,
                                                width, 3) +
             b"\x01\x22\x00\x02\x11\x01\x03\x11\x01")
    return b"\xff\xd8" + app0 + dqt + dht + before + frame + b"\xff\xd9"


SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
SVG_BOM = b"\xef\xbb\xbf \n\t" + SVG
SVG_XML = b'<?xml version="1.0" encoding="UTF-8"?>\n' + SVG
HTML = b"<!doctype html><html><body><script>alert(1)</script></body></html>"
# An iPhone photo's first box: HEIC.
HEIC = b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic" + b"\x00" * 32
TIFF = b"II*\x00\x08\x00\x00\x00" + b"\x00" * 32
BMP = b"BM" + b"\x00" * 60
PDF = b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n1 0 obj\n<<>>\nendobj\n"
