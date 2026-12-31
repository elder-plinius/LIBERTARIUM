"""Validate the browser's bounded PNG attachment without retaining image data."""
import base64
import binascii
from hashlib import sha256
import struct
import zlib

from libertarium.session_activity import QueryError


MAX_BYTES = 768 * 1024
MAX_EDGE = 1600
SIGNATURE = b"\x89PNG\r\n\x1a\n"
PREFIX = "data:image/png;base64,"


def _chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def parse(value):
    if (not isinstance(value, str) or not value.startswith(PREFIX)
            or len(value) > len(PREFIX) + ((MAX_BYTES + 2) // 3) * 4):
        raise QueryError("Screenshot must be a PNG under 768 KiB")
    try:
        raw = base64.b64decode(value[len(PREFIX):], validate=True)
        if not raw.startswith(SIGNATURE) or len(raw) > MAX_BYTES:
            raise ValueError()
        offset, header, compressed, ended = 8, None, bytearray(), False
        while offset + 12 <= len(raw):
            size = struct.unpack_from(">I", raw, offset)[0]
            kind = raw[offset + 4:offset + 8]
            end = offset + 12 + size
            if end > len(raw) or ended:
                raise ValueError()
            data = raw[offset + 8:end - 4]
            if zlib.crc32(kind + data) != struct.unpack_from(">I", raw, end - 4)[0]:
                raise ValueError()
            if offset == 8 and kind != b"IHDR":
                raise ValueError()
            if kind == b"IHDR":
                if header is not None or len(data) != 13:
                    raise ValueError()
                width, height, depth, color, compression, filtering, interlace = struct.unpack(">IIBBBBB", data)
                if (not 0 < width <= MAX_EDGE or not 0 < height <= MAX_EDGE or depth != 8
                        or color not in (2, 6) or compression or filtering or interlace):
                    raise ValueError()
                header = data
            elif kind == b"IDAT":
                compressed.extend(data)
            elif kind == b"IEND":
                if data:
                    raise ValueError()
                ended = True
            elif not kind[0] & 32:
                raise ValueError()
            offset = end
        if offset != len(raw) or not ended or header is None or not compressed:
            raise ValueError()
        stride = 1 + width * (4 if color == 6 else 3)
        expected = stride * height
        decoder = zlib.decompressobj()
        pixels = decoder.decompress(compressed, expected + 1)
        if (len(pixels) != expected or not decoder.eof or decoder.unused_data
                or decoder.unconsumed_tail or any(pixels[n] > 4 for n in range(0, expected, stride))):
            raise ValueError()
        clean = SIGNATURE + _chunk(b"IHDR", header) + _chunk(b"IDAT", bytes(compressed)) + _chunk(b"IEND", b"")
    except (ValueError, binascii.Error, struct.error, zlib.error):
        raise QueryError("Invalid screenshot. Select a PNG or JPEG in the help panel.") from None
    return {"data_url": PREFIX + base64.b64encode(clean).decode("ascii"),
            "mime": "image/png", "width": width, "height": height,
            "bytes": len(clean), "sha256": sha256(clean).hexdigest()}


def metadata(image):
    return {key: value for key, value in image.items() if key != "data_url"}


def anthropic_block(image):
    return {"type": "image", "source": {"type": "base64", "media_type": image["mime"],
                                          "data": image["data_url"][len(PREFIX):]}}
