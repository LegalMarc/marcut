"""Builders for the binary fixtures ``tests/test_binary_parsers*.py`` use.

Every builder produces a structurally valid file of its format carrying a
known set of metadata items, so a test can assert "inspect found exactly the
things I injected" and "strip removed exactly those and left the pixels
alone". Nothing here reads a real document: ``sample-files/`` holds
confidential material and is never copied into the test tree.
"""

from __future__ import annotations

import struct
import zlib
from typing import Dict, List, Optional, Sequence, Tuple

# -- ICC ------------------------------------------------------------------

ICC_DESC = b"Marcut Test Scanner Profile"
ICC_CPRT = b"Copyright 2026 Jane Example"


def build_icc_profile(*, with_text_tags: bool = True) -> bytes:
    """A minimal but well-formed ICC profile with identity fields filled in."""
    tags: List[Tuple[bytes, bytes]] = []
    if with_text_tags:
        tags.append((b"desc", b"desc" + b"\x00" * 8 + ICC_DESC + b"\x00"))
        tags.append((b"cprt", b"text" + b"\x00" * 4 + ICC_CPRT + b"\x00"))
        tags.append((b"dmnd", b"desc" + b"\x00" * 8 + b"Example Devices Inc\x00"))

    table_size = 4 + 12 * len(tags)
    payload = bytearray()
    entries: List[Tuple[bytes, int, int]] = []
    for signature, body in tags:
        offset = 128 + table_size + len(payload)
        entries.append((signature, offset, len(body)))
        payload.extend(body)
        while len(payload) % 4:
            payload.append(0)

    total = 128 + table_size + len(payload)
    header = bytearray(b"\x00" * 128)
    header[0:4] = total.to_bytes(4, "big")
    header[4:8] = b"MRCT"
    header[8:12] = (0x04300000).to_bytes(4, "big")
    header[12:16] = b"mntr"
    header[16:20] = b"RGB "
    header[20:24] = b"XYZ "
    header[24:36] = struct.pack(">6H", 2026, 9, 19, 10, 30, 0)
    header[36:40] = b"acsp"
    header[40:44] = b"APPL"
    header[48:52] = b"EXMP"
    header[52:56] = b"SCN1"
    header[80:84] = b"EXMP"
    header[84:100] = bytes(range(16))

    table = bytearray(len(tags).to_bytes(4, "big"))
    for signature, offset, size in entries:
        table.extend(signature + offset.to_bytes(4, "big") + size.to_bytes(4, "big"))
    return bytes(header) + bytes(table) + bytes(payload)


def build_icc_profile_with_a_shared_tag_block() -> bytes:
    """A profile where a text tag and a retained tag share one data block.

    Nothing in ICC forbids it, and real profiles do it to save space:
    ``desc`` and the (retained) ``wtpt`` here point at the very same bytes,
    so blanking the text tag would blank what the other one reads.
    """
    shared = b"desc" + b"\x00" * 8 + ICC_DESC + b"\x00"
    own = b"text" + b"\x00" * 4 + ICC_CPRT + b"\x00"
    table_size = 4 + 12 * 3
    shared_offset = 128 + table_size
    own_offset = shared_offset + len(shared) + (-len(shared) % 4)
    payload = bytearray(shared)
    while len(payload) % 4:
        payload.append(0)
    payload.extend(own)
    while len(payload) % 4:
        payload.append(0)

    total = 128 + table_size + len(payload)
    header = bytearray(b"\x00" * 128)
    header[0:4] = total.to_bytes(4, "big")
    header[36:40] = b"acsp"
    header[40:44] = b"APPL"

    table = bytearray((3).to_bytes(4, "big"))
    for signature, offset, size in (
        (b"desc", shared_offset, len(shared)),
        (b"wtpt", shared_offset, len(shared)),
        (b"cprt", own_offset, len(own)),
    ):
        table.extend(signature + offset.to_bytes(4, "big") + size.to_bytes(4, "big"))
    return bytes(header) + bytes(table) + bytes(payload)


# -- TIFF / WDP -----------------------------------------------------------

TIFF_ARTIST = b"Jane Example\x00"
TIFF_SOFTWARE = b"Marcut Fixture Writer 1.0\x00"
TIFF_PIXELS = bytes(range(64)) * 4

_ASCII, _SHORT, _LONG, _UNDEFINED, _RATIONAL = 2, 3, 4, 7, 5


def _pack_ifd(
    entries: Sequence[Tuple[int, int, int, bytes]],
    ifd_offset: int,
    little: bool,
    next_ifd: int = 0,
) -> Tuple[bytes, int]:
    """``(ifd + out-of-line values, total length)`` for one directory."""
    order = "little" if little else "big"
    count = len(entries)
    ifd_size = 2 + 12 * count + 4
    data_offset = ifd_offset + ifd_size
    body = bytearray(count.to_bytes(2, order))
    extra = bytearray()
    for tag, field_type, value_count, value in sorted(entries):
        if len(value) <= 4:
            field = value + b"\x00" * (4 - len(value))
        else:
            field = (data_offset + len(extra)).to_bytes(4, order)
            extra.extend(value)
            while len(extra) % 2:
                extra.append(0)
        body.extend(tag.to_bytes(2, order))
        body.extend(field_type.to_bytes(2, order))
        body.extend(value_count.to_bytes(4, order))
        body.extend(field)
    body.extend(next_ifd.to_bytes(4, order))
    return bytes(body) + bytes(extra), ifd_size + len(extra)


def build_tiff(
    *,
    little: bool = True,
    wdp: bool = False,
    with_exif: bool = True,
    with_gps: bool = True,
    with_icc: bool = True,
) -> bytes:
    """A TIFF (or HD Photo) with out-of-line values and Exif/GPS sub-IFDs."""
    order = "little" if little else "big"
    if wdp:
        header = b"II\xbc\x01"
    else:
        header = b"II\x2a\x00" if little else b"MM\x00\x2a"
    icc_profile = build_icc_profile() if with_icc else b""

    def _long(value: int) -> bytes:
        return value.to_bytes(4, order)

    base = [
        (256, _SHORT, 1, (8).to_bytes(2, order)),          # ImageWidth
        (257, _SHORT, 1, (8).to_bytes(2, order)),          # ImageLength
        (258, _SHORT, 1, (8).to_bytes(2, order)),          # BitsPerSample
        (259, _SHORT, 1, (1).to_bytes(2, order)),          # Compression
        (270, _ASCII, 18, b"A scanned letter\x00\x00"),    # ImageDescription
        (271, _ASCII, 8, b"Example\x00"),                  # Make
        (272, _ASCII, 9, b"Scanner1\x00"),                 # Model
        (273, _LONG, 1, _long(0)),                         # StripOffsets (patched)
        (305, _ASCII, len(TIFF_SOFTWARE), TIFF_SOFTWARE),  # Software
        (306, _ASCII, 20, b"2026:09:19 10:30:00\x00"),     # DateTime
        (315, _ASCII, len(TIFF_ARTIST), TIFF_ARTIST),      # Artist
        (700, _UNDEFINED, 32, b"<x:xmpmeta>jane@example.com</x>\x00"),
        (33432, _ASCII, 12, b"(c) Example\x00"),           # Copyright
        (33723, _UNDEFINED, 16, b"IPTC:Jane Doe\x00\x00\x00"),
        (34377, _UNDEFINED, 16, b"8BIM-photoshop\x00\x00"),
    ]
    if with_icc:
        base.append((34675, _UNDEFINED, len(icc_profile), icc_profile))
    if with_exif:
        base.append((34665, _LONG, 1, _long(0)))
    if with_gps:
        base.append((34853, _LONG, 1, _long(0)))

    def _sized(entries) -> int:
        return _pack_ifd(entries, 8, little)[1]

    ifd0_length = _sized(base)
    gps_offset = 8 + ifd0_length
    gps_entries = [
        (0, _UNDEFINED, 4, b"\x02\x03\x00\x00"),
        (1, _ASCII, 2, b"N\x00"),
        (2, _RATIONAL, 1, struct.pack("<II" if little else ">II", 42, 1)),
    ]
    gps_block, gps_length = _pack_ifd(gps_entries, gps_offset, little) if with_gps else (b"", 0)

    exif_offset = gps_offset + gps_length
    exif_entries = [
        (36867, _ASCII, 20, b"2026:09:19 10:30:00\x00"),   # DateTimeOriginal
        (42032, _ASCII, 13, b"Jane Example\x00"),          # CameraOwnerName
        (42033, _ASCII, 9, b"SN-12345\x00"),               # BodySerialNumber
    ]
    exif_block, exif_length = _pack_ifd(exif_entries, exif_offset, little) if with_exif else (b"", 0)

    pixel_offset = exif_offset + exif_length
    patched = []
    for tag, field_type, count, value in base:
        if tag == 273:
            value = _long(pixel_offset)
        elif tag == 34665:
            value = _long(exif_offset)
        elif tag == 34853:
            value = _long(gps_offset)
        patched.append((tag, field_type, count, value))
    ifd0_block, _length = _pack_ifd(patched, 8, little)

    return header + (8).to_bytes(4, order) + ifd0_block + gps_block + exif_block + TIFF_PIXELS


def build_wdp() -> bytes:
    return build_tiff(wdp=True, with_exif=True, with_gps=True, with_icc=False)


# -- JPEG -----------------------------------------------------------------

JPEG_COMMENT = b"Created by Jane Example on WORKSTATION-7"
JPEG_SCAN = b"\x01\x02\x03\xff\x00\x04" + b"\xff\xd0" + b"\x05\x06\xff\x00\x07"
JPEG_TRAILER = b"TRAILERBYTES-jane@example.com"


def _segment(marker: int, payload: bytes) -> bytes:
    return b"\xff" + bytes([marker]) + (len(payload) + 2).to_bytes(2, "big") + payload


def build_jpeg(
    *,
    with_exif: bool = True,
    with_xmp: bool = True,
    with_icc: bool = True,
    with_mpf: bool = True,
    with_iptc: bool = True,
    with_comment: bool = True,
    with_trailer: bool = True,
    jfif_thumbnail: bool = True,
) -> bytes:
    """A JPEG carrying every application segment the parser knows about."""
    thumbnail = b"\x02\x02" + b"\xaa" * 12 if jfif_thumbnail else b"\x00\x00"
    jfif = b"JFIF\x00\x01\x02\x00\x00\x01\x00\x01" + thumbnail
    out = bytearray(b"\xff\xd8")
    out.extend(_segment(0xE0, jfif))
    if with_exif:
        out.extend(_segment(0xE1, b"Exif\x00\x00" + build_tiff(with_icc=False)))
    if with_xmp:
        out.extend(_segment(
            0xE1,
            b"http://ns.adobe.com/xap/1.0/\x00<x:xmpmeta>jane@example.com</x:xmpmeta>",
        ))
    if with_icc:
        out.extend(_segment(0xE2, b"ICC_PROFILE\x00\x01\x01" + build_icc_profile()))
    if with_mpf:
        out.extend(_segment(0xE2, b"MPF\x00" + b"\x00" * 16))
    if with_iptc:
        out.extend(_segment(0xED, b"Photoshop 3.0\x008BIM\x04\x04Jane Doe"))
    out.extend(_segment(0xEC, b"Ducky\x00" + b"\x01" * 8))       # APP12
    out.extend(_segment(0xE5, b"APP5 private" + b"\x00" * 4))    # APP3-11 band
    out.extend(_segment(0xEF, b"APP15 private"))
    if with_comment:
        out.extend(_segment(0xFE, JPEG_COMMENT))
    out.extend(_segment(0xEE, b"Adobe\x00\x64\x00\x00\x00\x00\x00"))  # APP14, kept
    out.extend(_segment(0xDB, b"\x00" + b"\x10" * 64))                 # DQT, kept
    out.extend(_segment(0xC0, b"\x08\x00\x08\x00\x08\x01\x01\x11\x00"))  # SOF0
    out.extend(_segment(0xDA, b"\x01\x01\x00\x00\x3f\x00"))            # SOS
    out.extend(JPEG_SCAN)
    out.extend(b"\xff\xd9")
    if with_trailer:
        out.extend(JPEG_TRAILER)
    return bytes(out)


# -- PNG ------------------------------------------------------------------

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
PNG_TEXT = b"Author\x00Jane Example"
#: Every private/metadata chunk the parser drops, in the order it writes them.
PNG_DROPPED_FIXTURE_CHUNKS = (
    b"tEXt", b"zTXt", b"iTXt", b"eXIf", b"tIME", b"dSIG",
    b"iDOT", b"caNv", b"mkBF", b"mkBS", b"mkBT", b"mkTS", b"orNT",
)


def png_chunk(chunk_type: bytes, payload: bytes) -> bytes:
    return (
        len(payload).to_bytes(4, "big")
        + chunk_type
        + payload
        + (zlib.crc32(chunk_type + payload) & 0xFFFFFFFF).to_bytes(4, "big")
    )


def png_idat_payload(width: int = 4, height: int = 4) -> bytes:
    raw = b"".join(b"\x00" + bytes([i * 7 % 256] * (width * 3)) for i in range(height))
    return zlib.compress(raw, 9)


def build_png(
    *,
    with_metadata: bool = True,
    with_iccp: bool = True,
    with_unknown_ancillary: bool = False,
    with_unknown_critical: bool = False,
    with_trailer: bool = False,
) -> bytes:
    """A decodable 4x4 PNG plus every private chunk the parser drops."""
    width = height = 4
    out = bytearray(PNG_MAGIC)
    out.extend(png_chunk(
        b"IHDR",
        struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0),
    ))
    if with_iccp:
        profile = zlib.compress(build_icc_profile(), 9)
        out.extend(png_chunk(b"iCCP", b"Marcut Fixture\x00\x00" + profile))
    if with_metadata:
        payloads = {
            b"tEXt": PNG_TEXT,
            b"zTXt": b"Comment\x00\x00" + zlib.compress(b"jane@example.com", 9),
            b"iTXt": b"XML:com.adobe.xmp\x00\x00\x00\x00\x00<x:xmpmeta/>",
            b"eXIf": build_tiff(with_icc=False),
            b"tIME": struct.pack(">HBBBBB", 2026, 9, 19, 10, 30, 0),
            b"dSIG": b"signature-bytes",
            b"iDOT": b"\x00" * 28,
            b"caNv": b"\x00" * 16,
            b"mkBF": b"apple", b"mkBS": b"apple", b"mkBT": b"apple", b"mkTS": b"apple",
            b"orNT": b"\x01",
        }
        for chunk_type in PNG_DROPPED_FIXTURE_CHUNKS:
            out.extend(png_chunk(chunk_type, payloads[chunk_type]))
    if with_unknown_ancillary:
        out.extend(png_chunk(b"zzZz", b"private ancillary"))
    if with_unknown_critical:
        out.extend(png_chunk(b"ZZZZ", b"private critical"))
    out.extend(png_chunk(b"IDAT", png_idat_payload(width, height)))
    out.extend(png_chunk(b"IEND", b""))
    if with_trailer:
        out.extend(b"trailing-jane@example.com")
    return bytes(out)


# -- GIF ------------------------------------------------------------------

GIF_COMMENT = b"Made by Jane Example"


def build_gif(*, with_comment: bool = True, with_xmp: bool = True, with_loop: bool = True) -> bytes:
    """An animated-style GIF with a comment, an XMP app block and a loop block."""
    out = bytearray(b"GIF89a")
    out.extend(struct.pack("<HH", 4, 4))
    out.extend(bytes([0x80, 0x00, 0x00]))          # global colour table, 2 entries
    out.extend(b"\x00\x00\x00\xff\xff\xff")
    if with_loop:
        out.extend(b"\x21\xff\x0bNETSCAPE2.0\x03\x01\x00\x00\x00")
    if with_xmp:
        out.extend(b"\x21\xff\x0bXMP DataXMP" + _sub_blocks(b"<x:xmpmeta>jane@example.com</x>"))
    if with_comment:
        out.extend(b"\x21\xfe" + _sub_blocks(GIF_COMMENT))
    out.extend(b"\x21\xf9\x04\x00\x00\x00\x00\x00")  # graphic control extension
    out.extend(b"\x2c" + struct.pack("<HHHH", 0, 0, 4, 4) + b"\x00")
    out.extend(b"\x02" + _sub_blocks(b"\x44\x01\x00"))
    out.extend(b"\x3b")
    return bytes(out)


def _sub_blocks(payload: bytes) -> bytes:
    out = bytearray()
    for start in range(0, len(payload), 255):
        block = payload[start:start + 255]
        out.append(len(block))
        out.extend(block)
    out.append(0)
    return bytes(out)


# -- WebP -----------------------------------------------------------------

WEBP_XMP = b"<x:xmpmeta>jane@example.com</x:xmpmeta>"


def _riff_chunk(chunk_id: bytes, payload: bytes) -> bytes:
    body = chunk_id + len(payload).to_bytes(4, "little") + payload
    return body + (b"\x00" if len(payload) % 2 else b"")


def build_webp(*, with_exif: bool = True, with_xmp: bool = True, with_icc: bool = True) -> bytes:
    """An extended (``VP8X``) WebP with the optional metadata chunks set."""
    flags = 0
    body = bytearray()
    if with_icc:
        flags |= 0x20
    if with_exif:
        flags |= 0x08
    if with_xmp:
        flags |= 0x04
    body.extend(_riff_chunk(_VP8X_ID, bytes([flags]) + b"\x00" * 3 + b"\x03\x00\x00\x03\x00\x00"))
    if with_icc:
        body.extend(_riff_chunk(b"ICCP", build_icc_profile()))
    body.extend(_riff_chunk(b"VP8 ", b"\x00" * 16))
    if with_exif:
        body.extend(_riff_chunk(b"EXIF", build_tiff(with_icc=False)))
    if with_xmp:
        body.extend(_riff_chunk(b"XMP ", WEBP_XMP))
    return b"RIFF" + (4 + len(body)).to_bytes(4, "little") + b"WEBP" + bytes(body)


_VP8X_ID = b"VP8X"


TIFF_OVERLAP_PIXELS = b"PIXELDATAPIXELDATA"


def build_tiff_overlapping(*, mode: str = "pixels") -> bytes:
    """A TIFF whose removable tag's value overlaps bytes that must survive.

    ``mode="pixels"``: ``Artist``'s out-of-line value points straight at the
    strip data, so zero-filling it would destroy the image.
    ``mode="shared"``: ``Artist`` and the kept ``BitsPerSample`` array share
    one offset, so zero-filling one blanks the other.

    Both are legal TIFF as far as the offset table goes -- nothing in the
    format forbids two entries pointing at the same bytes -- which is
    exactly why the stripper has to notice rather than trust the layout.
    """
    order = "little"

    def _entry(tag: int, field_type: int, count: int, raw: bytes) -> bytes:
        return (
            tag.to_bytes(2, order) + field_type.to_bytes(2, order)
            + count.to_bytes(4, order) + raw
        )

    pixels = TIFF_OVERLAP_PIXELS
    if mode == "pixels":
        ifd_size = 2 + 12 * 4 + 4
        pixel_offset = 8 + ifd_size
        body = (4).to_bytes(2, order)
        body += _entry(256, _SHORT, 1, (8).to_bytes(2, order) + b"\x00\x00")
        body += _entry(273, _LONG, 1, pixel_offset.to_bytes(4, order))
        body += _entry(279, _LONG, 1, len(pixels).to_bytes(4, order))
        # Artist's value offset *is* the strip offset.
        body += _entry(315, _ASCII, len(pixels), pixel_offset.to_bytes(4, order))
        body += (0).to_bytes(4, order)
        return b"II\x2a\x00" + (8).to_bytes(4, order) + body + pixels

    if mode == "shared":
        ifd_size = 2 + 12 * 5 + 4
        shared_offset = 8 + ifd_size
        pixel_offset = shared_offset + 8
        body = (5).to_bytes(2, order)
        body += _entry(256, _SHORT, 1, (8).to_bytes(2, order) + b"\x00\x00")
        # BitsPerSample is kept; its four SHORTs live out of line.
        body += _entry(258, _SHORT, 4, shared_offset.to_bytes(4, order))
        body += _entry(273, _LONG, 1, pixel_offset.to_bytes(4, order))
        body += _entry(279, _LONG, 1, (8).to_bytes(4, order))
        # Artist points at the very same eight bytes.
        body += _entry(315, _ASCII, 8, shared_offset.to_bytes(4, order))
        body += (0).to_bytes(4, order)
        return (
            b"II\x2a\x00" + (8).to_bytes(4, order) + body
            + b"\x08\x00\x08\x00\x08\x00\x08\x00" + b"PIXELS!!"
        )

    raise ValueError(f"unknown overlap mode {mode!r}")


def build_tiff_many_strips(
    strips: int, *, fillers: int = 0, declared_strips: int | None = None
) -> bytes:
    """A TIFF with ``strips`` ``StripOffsets`` entries and no ``StripByteCounts``.

    Every strip extent then has to be bounded by the next known structure,
    which is the path that used to scan the whole offset list per strip.
    ``fillers`` adds out-of-line kept tags so that list is long too, and
    ``declared_strips`` lets the header claim more strips than the file has
    bytes for, to exercise the extent cap.
    """
    order = "little"

    def _entry(tag: int, field_type: int, count: int, raw: bytes) -> bytes:
        return (
            tag.to_bytes(2, order) + field_type.to_bytes(2, order)
            + count.to_bytes(4, order) + raw
        )

    entries = 3 + fillers
    base = 8 + 2 + 12 * entries + 4
    strip_table = base
    offsets = bytearray()
    for index in range(strips):
        offsets += (base + 4 * strips + 64 + (index % 1000)).to_bytes(4, order)
    artist_offset = strip_table + len(offsets)
    artist = TIFF_ARTIST + b"\x00" * 16
    filler_offset = artist_offset + len(artist)

    body = entries.to_bytes(2, order)
    body += _entry(256, _SHORT, 1, (8).to_bytes(2, order) + b"\x00\x00")
    body += _entry(
        273, _LONG, declared_strips or strips, strip_table.to_bytes(4, order)
    )
    body += _entry(315, _ASCII, len(artist), artist_offset.to_bytes(4, order))
    for index in range(fillers):
        body += _entry(
            40000 + index, _UNDEFINED, 8, (filler_offset + 8 * index).to_bytes(4, order)
        )
    body += (0).to_bytes(4, order)
    return (
        b"II\x2a\x00" + (8).to_bytes(4, order) + bytes(body)
        + bytes(offsets) + artist + b"\x01\x02\x03\x04\x05\x06\x07\x08" * fillers
    )


TIFF_UNCOUNTED_PIXELS = b"PIXELDATAPIXELDATAPIXELDATAPIXEL"


def build_tiff_uncounted_strip(*, artist_after_pixels: bool = True) -> bytes:
    """``StripOffsets`` with no ``StripByteCounts``, next to a removable tag.

    The strip extent has to be bounded by the next known structure. Once
    ``Artist`` is gone that structure is gone with it, so the extent grows
    over the bytes the strip legitimately zeroed -- which is the case the
    post-strip verifier used to refuse.
    """
    order = "little"

    def _entry(tag: int, field_type: int, count: int, raw: bytes) -> bytes:
        return (
            tag.to_bytes(2, order) + field_type.to_bytes(2, order)
            + count.to_bytes(4, order) + raw
        )

    artist = TIFF_ARTIST + b"\x00" * (len(TIFF_UNCOUNTED_PIXELS) - len(TIFF_ARTIST))
    base = 8 + 2 + 12 * 4 + 4
    if artist_after_pixels:
        pixel_offset, artist_offset = base, base + len(TIFF_UNCOUNTED_PIXELS)
        tail = TIFF_UNCOUNTED_PIXELS + artist
    else:
        artist_offset, pixel_offset = base, base + len(artist)
        tail = artist + TIFF_UNCOUNTED_PIXELS

    body = (4).to_bytes(2, order)
    body += _entry(256, _SHORT, 1, (8).to_bytes(2, order) + b"\x00\x00")
    body += _entry(257, _SHORT, 1, (8).to_bytes(2, order) + b"\x00\x00")
    body += _entry(273, _LONG, 1, pixel_offset.to_bytes(4, order))  # no 279
    body += _entry(315, _ASCII, len(artist), artist_offset.to_bytes(4, order))
    body += (0).to_bytes(4, order)
    return b"II\x2a\x00" + (8).to_bytes(4, order) + body + tail


def build_unscrubbable_icc_profile() -> bytes:
    """A profile that sniffs as ICC but whose tag table will not parse.

    Real files carry these: a truncated or vendor-mangled profile still
    passes the ``acsp`` magic. ``icc.scrub`` refuses it, and the format that
    embeds it keeps it rather than change how the image renders.
    """
    profile = bytearray(build_icc_profile())
    profile[128:132] = (10_000).to_bytes(4, "big")  # tag count past MAX_ENTRIES
    return bytes(profile)


def build_png_with_unscrubbable_icc() -> bytes:
    """A valid PNG whose ``iCCP`` profile ``icc.scrub`` will not touch."""
    out = bytearray(PNG_MAGIC)
    out.extend(png_chunk(b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0)))
    profile = zlib.compress(build_unscrubbable_icc_profile(), 9)
    out.extend(png_chunk(b"iCCP", b"Marcut Fixture\x00\x00" + profile))
    out.extend(png_chunk(b"tEXt", PNG_TEXT))
    out.extend(png_chunk(b"IDAT", png_idat_payload(4, 4)))
    out.extend(png_chunk(b"IEND", b""))
    return bytes(out)


# -- SVG ------------------------------------------------------------------

SVG_TITLE = "Scan of the Example matter"
SVG_DOCNAME = "/Users/jane.example/Documents/drawing.svg"
SVG_EXTERNAL_HREF = "file:///Users/jane.example/Pictures/logo.png"

_SVG_TEMPLATE = """<?xml version="1.0" encoding="UTF-8"?>
<!-- Created with Inkscape by jane.example -->
<svg xmlns="http://www.w3.org/2000/svg"
     xmlns:xlink="http://www.w3.org/1999/xlink"
     xmlns:dc="http://purl.org/dc/elements/1.1/"
     xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
     xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"
     xmlns:sodipodi="http://sodipodi.sourceforge.net/DTD/sodipodi-0.0.dtd"
     sodipodi:docname="{docname}"
     inkscape:export-filename="/Users/jane.example/Desktop/export.png"
     width="64" height="64">
  <title>{title}</title>
  <desc>Prepared by Jane Example</desc>
  <metadata><rdf:RDF><dc:creator>Jane Example</dc:creator></rdf:RDF></metadata>
  <sodipodi:namedview pagecolor="#ffffff"/>
  <script>alert('hi')</script>
  <!-- internal note: do not ship -->
  <image xlink:href="{href}" width="16" height="16"/>
  <rect x="1" y="1" width="62" height="62" fill="#336699"/>
</svg>
"""


def build_svg(
    *,
    with_metadata: bool = True,
    title: str = SVG_TITLE,
    docname: str = SVG_DOCNAME,
    href: str = SVG_EXTERNAL_HREF,
) -> bytes:
    """An Inkscape-flavoured SVG carrying every surface ``binary/svg.py`` drops."""
    if not with_metadata:
        return (
            b'<?xml version="1.0" encoding="UTF-8"?>\n'
            b'<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64">'
            b'<rect x="1" y="1" width="62" height="62" fill="#336699"/></svg>'
        )
    return _SVG_TEMPLATE.format(title=title, docname=docname, href=href).encode("utf-8")


# -- EMF / WMF ------------------------------------------------------------

EMF_DESCRIPTION = "Marcut Fixture\x00Statement of Jane Example\x00\x00"
WMF_COMMENT = b"WMF comment: prepared by jane.example"
EMF_PRIVATE_COMMENT = b"private comment: \\\\server\\share\\matter"
EMF_PLUS_COMMENT = b"EMF+ comment: jane.example"

_EMR_HEADER = 1
_EMR_EOF = 14
_EMR_COMMENT = 70
_EMR_SETWINDOWEXTEX = 9


def _pad4(payload: bytes) -> bytes:
    return payload + b"\x00" * (-len(payload) % 4)


def _emf_record(record_type: int, payload: bytes) -> bytes:
    padded = _pad4(payload)
    return struct.pack("<II", record_type, 8 + len(padded)) + padded


def _emf_comment(payload: bytes) -> bytes:
    padded = _pad4(payload)
    return struct.pack("<III", _EMR_COMMENT, 12 + len(padded), len(payload)) + padded


def emf_plus_record(record_type: int, data: bytes) -> bytes:
    """One EMF+ record: ``Type``, ``Flags``, ``Size``, ``DataSize``, data."""
    padded = _pad4(data)
    return struct.pack("<HHII", record_type, 0, 12 + len(padded), len(padded)) + padded


def build_emf_plus_comment(*, with_comment: bool = True) -> bytes:
    """An ``EMR_COMMENT`` payload holding EMF+ records."""
    payload = b"EMF+" + emf_plus_record(0x4001, b"\x00" * 16)  # EmfPlusHeader
    if with_comment:
        payload += emf_plus_record(0x4003, EMF_PLUS_COMMENT)  # EmfPlusComment
    return payload


def build_gdic_comment(comment_type: int, body: bytes = b"\x00" * 16) -> bytes:
    """A ``GDIC`` comment payload of the given type."""
    return b"GDIC" + struct.pack("<I", comment_type) + body


def build_windows_metafile_comment(wmf: bytes) -> bytes:
    """The ``EMR_COMMENT_WINDOWS_METAFILE`` payload wrapping ``wmf``."""
    return (
        b"GDIC"
        + struct.pack("<I", 0x80000001)
        + struct.pack("<HHH", 1, 0, 0)  # Version, Reserved, Checksum
        + struct.pack("<I", 0)  # Flags
        + struct.pack("<I", len(wmf))
        + wmf
    )


def build_wmf(*, with_comment: bool = True, placeable: bool = True) -> bytes:
    """A minimal WMF, optionally carrying an ``MFCOMMENT`` escape record."""
    records = []
    if with_comment:
        data = _pad4(WMF_COMMENT)
        escape = struct.pack("<HH", 0x000F, len(WMF_COMMENT)) + data
        records.append(
            struct.pack("<IH", (6 + len(escape)) // 2, 0x0626) + escape
        )
    # META_SETWINDOWEXT: a drawing record that must survive untouched.
    records.append(struct.pack("<IHhh", 5, 0x020C, 64, 64))
    records.append(struct.pack("<IH", 3, 0x0000))  # META_EOF

    body = b"".join(records)
    max_record = max(len(record) // 2 for record in records)
    header = struct.pack(
        "<HHHIHIH",
        1,  # MetafileType: memory
        9,  # HeaderSize, in words
        0x0300,  # Version
        (18 + len(body)) // 2,  # Size, in words
        0,  # NumberOfObjects
        max_record,
        0,  # NumberOfMembers
    )
    if not placeable:
        return header + body
    placeable_header = struct.pack(
        "<IHhhhhHIH", 0x9AC6CDD7, 0, 0, 0, 64, 64, 96, 0, 0
    )
    return placeable_header + header + body


def build_emf(
    *,
    with_description: bool = True,
    with_private_comment: bool = True,
    with_emf_plus: bool = True,
    with_gdic_group: bool = True,
    with_embedded_wmf: bool = True,
) -> bytes:
    """An EMF carrying a header description, comments and an embedded WMF."""
    description = EMF_DESCRIPTION.encode("utf-16-le") if with_description else b""
    header_fixed = 88
    header = bytearray(header_fixed + len(_pad4(description)))
    struct.pack_into("<I", header, 0, _EMR_HEADER)
    struct.pack_into("<I", header, 4, len(header))
    struct.pack_into("<I", header, 40, 0x464D4520)  # " EMF"
    struct.pack_into("<I", header, 44, 0x00010000)  # nVersion
    struct.pack_into("<H", header, 56, 1)  # nHandles
    if description:
        struct.pack_into("<I", header, 60, len(description) // 2)
        struct.pack_into("<I", header, 64, header_fixed)
        header[header_fixed:header_fixed + len(description)] = description

    records = [bytes(header)]
    # A drawing record that must survive byte for byte.
    records.append(_emf_record(_EMR_SETWINDOWEXTEX, struct.pack("<ii", 64, 64)))
    if with_private_comment:
        records.append(_emf_comment(EMF_PRIVATE_COMMENT))
    if with_gdic_group:
        records.append(_emf_comment(build_gdic_comment(0x00000002)))  # BEGINGROUP
    if with_emf_plus:
        records.append(_emf_comment(build_emf_plus_comment()))
    if with_embedded_wmf:
        records.append(_emf_comment(build_windows_metafile_comment(build_wmf())))
    records.append(_emf_record(_EMR_EOF, struct.pack("<III", 0, 0, 20)))

    blob = bytearray(b"".join(records))
    struct.pack_into("<I", blob, 48, len(blob))  # nBytes
    struct.pack_into("<I", blob, 52, len(records))  # nRecords
    return bytes(blob)


# -- Compound File (OLE) --------------------------------------------------

import io  # noqa: E402  (grouped with the CFB/ZIP builders that use it)
import zipfile  # noqa: E402

CFB_AUTHOR = "Jane Example"
CFB_LAST_AUTHOR = "paralegal.two"
CFB_COMPANY = "Example & Partners LLP"
CFB_MANAGER = "Robert Example"
CFB_TITLE = "Schedule 2 workbook"
CFB_APPLICATION = "Microsoft Excel"
CFB_ORIGINAL_PATH = rb"C:\Users\jane.example\Documents\schedule2.xls"
CFB_TEMP_PATH = rb"C:\Users\jane.example\AppData\Local\Temp\schedule2.xls"
CFB_LABEL = b"schedule2.xls"
CFB_REVISION = "17"
CFB_USER_TYPE = b"Microsoft Excel 97-2003 Worksheet\x00"
CFB_PROG_ID = b"Excel.Sheet.8\x00"
CFB_CUSTOM_VALUE = "Matter 2026-0042 / Jane Example"
#: An arbitrary but valid FILETIME (a 2024 date), so the scrub has
#: something real to zero.
CFB_FILETIME = 133540719670000000

_SUMMARY_FMTID = bytes.fromhex("e0859ff2f94f6810ab9108002b27b3d9")
_DOCSUMMARY_FMTID = bytes.fromhex("02d5cdd502ce101b9397 08002b2cf9ae".replace(" ", ""))
_USER_DEFINED_FMTID = bytes.fromhex("05d5cdd502ce101b939708002b2cf9ae")

_VT_I2, _VT_LPSTR, _VT_FILETIME = 0x02, 0x1E, 0x40


def _property_value_bytes(value_type: int, value) -> bytes:
    if value_type == _VT_LPSTR:
        raw = value.encode("cp1252") + b"\x00" if isinstance(value, str) else value + b"\x00"
        payload = struct.pack("<II", value_type, len(raw)) + raw
    elif value_type == _VT_FILETIME:
        payload = struct.pack("<IQ", value_type, value)
    elif value_type == _VT_I2:
        payload = struct.pack("<IH", value_type, value)
    else:  # pragma: no cover - fixtures only build the three types above
        raise ValueError(value_type)
    return payload + b"\x00" * (-len(payload) % 4)


def _property_section(properties) -> bytes:
    """One property-set section: size, count, the PID table, then the values."""
    table_size = 8 + 8 * len(properties)
    values = b""
    offsets = []
    for _pid, value_type, value in properties:
        offsets.append(table_size + len(values))
        values += _property_value_bytes(value_type, value)
    table = b"".join(
        struct.pack("<II", pid, offset)
        for (pid, _t, _v), offset in zip(properties, offsets)
    )
    return struct.pack("<II", table_size + len(values), len(properties)) + table + values


def build_property_set_stream(sections) -> bytes:
    """A ``\\x05SummaryInformation``-shaped stream with the given sections."""
    bodies = [_property_section(properties) for _fmtid, properties in sections]
    header_size = 28 + 20 * len(sections)
    offsets = []
    position = header_size
    for body in bodies:
        offsets.append(position)
        position += len(body)
    head = struct.pack("<HHI", 0xFFFE, 0, 0x00020105) + b"\x00" * 16
    head += struct.pack("<I", len(sections))
    for (fmtid, _props), offset in zip(sections, offsets):
        head += fmtid + struct.pack("<I", offset)
    return head + b"".join(bodies)


def build_summary_information() -> bytes:
    return build_property_set_stream([(
        _SUMMARY_FMTID,
        [
            (1, _VT_I2, 1252),  # code page
            (2, _VT_LPSTR, CFB_TITLE),
            (4, _VT_LPSTR, CFB_AUTHOR),
            (8, _VT_LPSTR, CFB_LAST_AUTHOR),
            (9, _VT_LPSTR, CFB_REVISION),  # revision number: a correlation id
            (12, _VT_FILETIME, CFB_FILETIME),
            (13, _VT_FILETIME, CFB_FILETIME),
            (18, _VT_LPSTR, CFB_APPLICATION),
        ],
    )])


def build_summary_information_utf16() -> bytes:
    """The same stream under code page 1200: ``VT_LPSTR`` bytes are UTF-16LE.

    Word writes this whenever the ANSI code page cannot hold the values
    (MS-OLEPS 2.5): the type stays ``VT_LPSTR``, only the encoding changes.
    """
    def _wide(text: str) -> bytes:
        # ``_property_value_bytes`` appends the terminator byte; UTF-16
        # needs two, so the other one comes from here.
        return text.encode("utf-16-le") + b"\x00"

    return build_property_set_stream([(
        _SUMMARY_FMTID,
        [
            (1, _VT_I2, 0x04B0),  # code page 1200
            (2, _VT_LPSTR, _wide(CFB_TITLE)),
            (4, _VT_LPSTR, _wide(CFB_AUTHOR)),
            (8, _VT_LPSTR, _wide(CFB_LAST_AUTHOR)),
            (18, _VT_LPSTR, _wide(CFB_APPLICATION)),
        ],
    )])


def build_document_summary_information() -> bytes:
    return build_property_set_stream([
        (
            _DOCSUMMARY_FMTID,
            [
                (1, _VT_I2, 1252),
                (14, _VT_LPSTR, CFB_MANAGER),
                (15, _VT_LPSTR, CFB_COMPANY),
            ],
        ),
        (
            _USER_DEFINED_FMTID,
            [
                (1, _VT_I2, 1252),
                (2, _VT_LPSTR, CFB_CUSTOM_VALUE),
            ],
        ),
    ])


def build_ole10native(data: bytes = b"native payload") -> bytes:
    body = (
        struct.pack("<H", 2)
        + CFB_LABEL + b"\x00"
        + CFB_ORIGINAL_PATH + b"\x00"
        + struct.pack("<HH", 0, 0)
        + struct.pack("<I", len(CFB_TEMP_PATH) + 1)
        + CFB_TEMP_PATH + b"\x00"
        + struct.pack("<I", len(data))
        + data
    )
    return struct.pack("<I", len(body)) + body


def build_compobj() -> bytes:
    header = struct.pack("<II", 0x00000001, 0x00000A03) + b"\x00" * 20
    return (
        header
        + struct.pack("<I", len(CFB_USER_TYPE)) + CFB_USER_TYPE
        + struct.pack("<I", 0)  # no clipboard format
        + struct.pack("<I", len(CFB_PROG_ID)) + CFB_PROG_ID
    )


def build_minimal_docx(
    *,
    author: str = "Nested Author",
    body_text: str = "Nested body",
    application: Optional[str] = None,
    embedded: Optional[Dict[str, bytes]] = None,
) -> bytes:
    """The smallest package ``OpcPackage`` and the probe registry accept.

    ``embedded`` maps ``word/embeddings/<name>`` to the bytes of a package
    to put there, so a fixture can be nested as deep as a test needs.
    ``application`` adds a ``docProps/app.xml`` naming the software that
    wrote *this* package.
    """
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Default Extension="docx" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
        + (
            '<Override PartName="/docProps/app.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>'
            if application else ""
        )
        + "</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
        + (
            '<Relationship Id="rId3" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" '
            'Target="docProps/app.xml"/>'
            if application else ""
        )
        + "</Relationships>"
    )
    core = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<cp:coreProperties '
        'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:dcterms="http://purl.org/dc/terms/" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
        f"<dc:creator>{author}</dc:creator>"
        f"<cp:lastModifiedBy>{author}</cp:lastModifiedBy>"
        '<dcterms:created xsi:type="dcterms:W3CDTF">2024-03-04T05:06:07Z</dcterms:created>'
        "</cp:coreProperties>"
    )
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body><w:p><w:r><w:t>{body_text}</w:t></w:r></w:p></w:body></w:document>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, payload in (
            ("[Content_Types].xml", content_types),
            ("_rels/.rels", root_rels),
            ("docProps/core.xml", core),
            ("word/document.xml", document),
        ) + ((
            (
                "docProps/app.xml",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
                f"<Application>{application}</Application>"
                "<AppVersion>16.0000</AppVersion>"
                "</Properties>",
            ),
        ) if application else ()):
            info = zipfile.ZipInfo(name, date_time=(2026, 6, 1, 12, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, payload)
        for name, payload in (embedded or {}).items():
            info = zipfile.ZipInfo(name, date_time=(2026, 6, 1, 12, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, payload)
    return buffer.getvalue()


_SECTOR = 512
_MINI = 64
_MINI_CUTOFF = 4096
_ENDOFCHAIN = 0xFFFFFFFE
_FREESECT = 0xFFFFFFFF
_FATSECT = 0xFFFFFFFD


def _pad(data: bytes, block: int) -> bytes:
    return data + b"\x00" * (-len(data) % block)


#: Word.Document.8, the class a Word 97-2003 embedding carries.
CFB_ROOT_CLSID = "{00020906-0000-0000-C000-000000000046}"
#: A class id in no well-known table: still a correlation id.
CFB_PRIVATE_CLSID = "{7B3A9F10-2C4D-4E5F-8A6B-9C0D1E2F3A4B}"


def clsid_bytes(text: str) -> bytes:
    """The 16 on-disk bytes of ``{XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX}``."""
    parts = text.strip("{}").split("-")
    return (
        struct.pack("<IHH", int(parts[0], 16), int(parts[1], 16), int(parts[2], 16))
        + bytes.fromhex(parts[3] + parts[4])
    )


def _directory_entry(
    name: str, object_type: int, start: int, size: int, *,
    clsid: Optional[str] = None,
    left: int = _FREESECT, right: int = _FREESECT, child: int = _FREESECT,
) -> bytes:
    encoded = name.encode("utf-16-le")
    raw = bytearray(128)
    raw[:len(encoded)] = encoded
    struct.pack_into("<H", raw, 64, len(encoded) + 2)
    raw[66] = object_type
    raw[67] = 1  # colour: black
    struct.pack_into("<III", raw, 68, left, right, child)
    if clsid:
        raw[80:96] = clsid_bytes(clsid)
    struct.pack_into("<III", raw, 116, start, size, 0)
    return bytes(raw)


def build_cfb(
    streams=None, *, with_package: bool = True,
    root_clsid: Optional[str] = CFB_ROOT_CLSID, linked_tree: bool = True,
    storages: Sequence[str] = (),
) -> bytes:
    """A structurally valid Compound File carrying the OLE metadata surfaces.

    Small streams go through the mini-FAT (as a real one does), the
    directory and FAT are laid out sector by sector, and every chain is
    consecutive so a reader that follows them ends where it should. The
    root storage carries ``root_clsid`` (``None`` for none), and the
    directory entries are linked into a tree -- the root's ``child`` is the
    first stream, each stream's ``right`` the next -- unless
    ``linked_tree`` is off, which leaves every link ``NOSTREAM`` the way the
    fixture did before coverage gap B (a reader that walks the tree then
    finds no owner for any stream).
    """
    if streams is None:
        streams = {
            "\x05SummaryInformation": build_summary_information(),
            "\x05DocumentSummaryInformation": build_document_summary_information(),
            "\x01Ole10Native": build_ole10native(),
            "\x01CompObj": build_compobj(),
        }
        if with_package:
            streams["Package"] = build_minimal_docx()

    mini_names = [n for n, d in streams.items() if 0 < len(d) < _MINI_CUTOFF]
    big_names = [n for n, d in streams.items() if len(d) >= _MINI_CUTOFF]

    mini_stream = b""
    mini_start = {}
    for name in mini_names:
        mini_start[name] = len(mini_stream) // _MINI
        mini_stream += _pad(streams[name], _MINI)

    mini_sector_count = len(mini_stream) // _MINI
    minifat = []
    for name in mini_names:
        first = mini_start[name]
        count = len(_pad(streams[name], _MINI)) // _MINI
        for index in range(count):
            minifat.append(_ENDOFCHAIN if index == count - 1 else first + index + 1)
    minifat += [_FREESECT] * (-len(minifat) % (_SECTOR // 4))
    minifat_bytes = b"".join(struct.pack("<I", value) for value in minifat)

    # Sector layout: directory, miniFAT, mini stream, big streams, FAT.
    directory = []
    payloads = []  # (sector count, bytes)
    cursor = 0

    def place(data: bytes) -> int:
        nonlocal cursor
        start = cursor
        padded = _pad(data, _SECTOR)
        payloads.append(padded)
        cursor += len(padded) // _SECTOR
        return start

    directory_placeholder_index = len(payloads)
    directory_start = place(b"\x00" * _SECTOR * max(1, (len(streams) + len(storages) + 1 + 3) // 4))
    minifat_start = place(minifat_bytes) if minifat_bytes else _ENDOFCHAIN
    mini_start_sector = place(mini_stream) if mini_stream else _ENDOFCHAIN
    big_start = {name: place(streams[name]) for name in big_names}

    names = list(streams)
    # Empty storages (``storages``) follow the streams in the directory and
    # in the sibling chain; they own no children.
    children = names + list(storages)
    # The tree under the root: entry 2 is the subtree root with entry 1 on
    # its left and entries 3.. chained to the right, so a walker exercises
    # both link directions. One child: the root's child is entry 1.
    subtree_root = 2 if len(children) >= 2 else 1
    directory.append(_directory_entry(
        "Root Entry", 5, mini_start_sector, len(mini_stream),
        clsid=root_clsid, child=(subtree_root if children and linked_tree else _FREESECT),
    ))
    for position, name in enumerate(children):
        index = position + 1
        left = right = _FREESECT
        if linked_tree:
            if index == 2:
                left = 1
            if index >= 2 and index + 1 <= len(children):
                right = index + 1
        if name in streams:
            start = mini_start[name] if name in mini_start else big_start[name]
            directory.append(_directory_entry(
                name, 2, start, len(streams[name]), left=left, right=right,
            ))
        else:
            directory.append(_directory_entry(name, 1, 0, 0, left=left, right=right))
    payloads[directory_placeholder_index] = _pad(
        b"".join(directory), _SECTOR
    ).ljust(len(payloads[directory_placeholder_index]), b"\x00")

    payload_sectors = cursor
    per_fat = _SECTOR // 4
    fat_sectors = 1
    while payload_sectors + fat_sectors > fat_sectors * per_fat:
        fat_sectors += 1

    fat = [_FREESECT] * (payload_sectors + fat_sectors)

    def chain(start: int, count: int) -> None:
        for index in range(count):
            fat[start + index] = (
                _ENDOFCHAIN if index == count - 1 else start + index + 1
            )

    chain(directory_start, len(payloads[directory_placeholder_index]) // _SECTOR)
    if minifat_bytes:
        chain(minifat_start, len(minifat_bytes) // _SECTOR)
    if mini_stream:
        chain(mini_start_sector, len(_pad(mini_stream, _SECTOR)) // _SECTOR)
    for name in big_names:
        chain(big_start[name], len(_pad(streams[name], _SECTOR)) // _SECTOR)
    for index in range(fat_sectors):
        fat[payload_sectors + index] = _FATSECT
    fat += [_FREESECT] * (fat_sectors * per_fat - len(fat))
    fat_bytes = b"".join(struct.pack("<I", value) for value in fat)

    header = bytearray(512)
    header[0:8] = bytes.fromhex("D0CF11E0A1B11AE1")
    struct.pack_into("<HH", header, 24, 0x003E, 3)  # minor/major version
    struct.pack_into("<H", header, 28, 0xFFFE)  # byte order
    struct.pack_into("<HH", header, 30, 9, 6)  # sector / mini sector shift
    struct.pack_into("<I", header, 40, 0)  # directory sector count (v3: 0)
    struct.pack_into("<I", header, 44, fat_sectors)
    struct.pack_into("<I", header, 48, directory_start)
    struct.pack_into("<I", header, 56, _MINI_CUTOFF)
    struct.pack_into("<I", header, 60, minifat_start if minifat_bytes else _ENDOFCHAIN)
    struct.pack_into("<I", header, 64, len(minifat_bytes) // _SECTOR)
    struct.pack_into("<I", header, 68, _ENDOFCHAIN)  # first DIFAT sector
    struct.pack_into("<I", header, 72, 0)  # DIFAT sector count
    for index in range(109):
        value = payload_sectors + index if index < fat_sectors else _FREESECT
        struct.pack_into("<I", header, 76 + index * 4, value)

    assert mini_sector_count == (len(mini_stream) // _MINI)
    return bytes(header) + b"".join(payloads) + fat_bytes


# -- PDF ------------------------------------------------------------------

PDF_AUTHOR = "Jane Example"
PDF_TITLE = "Exhibit B"
PDF_CREATOR = "Microsoft Word for Microsoft 365"
PDF_PRODUCER = "Acrobat Distiller 23.0"
PDF_DATE = "D:20240304050607+00'00'"
PDF_XMP_AUTHOR = "jane.example@example.com"
#: The author hidden inside the Flate-encoded ``/Type /Metadata`` stream.
PDF_COMPRESSED_AUTHOR = "compressed.jane@example.com"

_XMP_TEMPLATE = (
    '<?xpacket begin="﻿" id="W5M0MpCehiHzreSzNTczkc9d"?>'
    '<x:xmpmeta xmlns:x="adobe:ns:meta/">'
    '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
    '<rdf:Description xmlns:dc="http://purl.org/dc/elements/1.1/">'
    "<dc:creator>{author}</dc:creator></rdf:Description></rdf:RDF>"
    "</x:xmpmeta>"
    '<?xpacket end="w"?>'
)


def build_pdf(
    *,
    with_info: bool = True,
    with_xmp: bool = True,
    with_incremental_update: bool = True,
    hex_title: bool = False,
    encrypted: bool = False,
    encrypted_direct: bool = False,
    compressed_metadata: bool = False,
) -> bytes:
    """A small but structurally coherent PDF with metadata in both places.

    Not a renderable document -- a byte-offset graph with a trailer, an
    ``/Info`` object, an optional XMP packet and an optional incremental
    update that redefines the ``/Info`` object, which is exactly the shape
    ``binary/pdf_info.py`` has to walk.
    """
    title = (
        "<" + PDF_TITLE.encode("ascii").hex() + ">" if hex_title else f"({PDF_TITLE})"
    )
    info_body = (
        "1 0 obj\n<< "
        f"/Title {title} "
        f"/Author ({PDF_AUTHOR}) "
        f"/Creator ({PDF_CREATOR}) "
        f"/Producer ({PDF_PRODUCER}) "
        f"/CreationDate ({PDF_DATE}) "
        f"/ModDate ({PDF_DATE}) "
        ">>\nendobj\n"
    ) if with_info else "1 0 obj\n<< >>\nendobj\n"

    parts = ["%PDF-1.7\n", info_body, "2 0 obj\n<< /Type /Catalog >>\nendobj\n"]
    if with_xmp:
        packet = _XMP_TEMPLATE.format(author=PDF_XMP_AUTHOR)
        parts.append(f"3 0 obj\n<< /Type /Metadata /Subtype /XML >>\nstream\n{packet}\nendstream\nendobj\n")
    if compressed_metadata:
        # A Flate-encoded XMP packet: nothing in the file reads as
        # ``<?xpacket``, so the packet scan cannot see it at all (F3).
        import zlib

        blob = zlib.compress(
            _XMP_TEMPLATE.format(author=PDF_COMPRESSED_AUTHOR).encode("utf-8")
        )
        parts.append(
            "4 0 obj\n<< /Type /Metadata /Subtype /XML /Filter /FlateDecode "
            f"/Length {len(blob)} >>\nstream\n"
        )
        parts.append(blob)
        parts.append("\nendstream\nendobj\n")
    trailer = "trailer\n<< /Size 4 /Root 2 0 R /Info 1 0 R"
    if encrypted:
        trailer += " /Encrypt 5 0 R"
    if encrypted_direct:
        # A direct dictionary, written the way a real producer writes it:
        # no space between the key and the ``<<`` (F2).
        trailer += " /Encrypt<</Filter/Standard/V 2/R 3/Length 128>>"
    trailer += " >>\nstartxref\n0\n%%EOF\n"
    parts.append(trailer)

    if with_incremental_update:
        parts.append(
            "1 0 obj\n<< /Author (Second Example) /Producer (Ghostscript) >>\nendobj\n"
            "trailer\n<< /Size 4 /Root 2 0 R /Info 1 0 R /Prev 0 >>\nstartxref\n0\n%%EOF\n"
        )
    return b"".join(
        part if isinstance(part, bytes) else part.encode("utf-8") for part in parts
    )


# -- Office package encryption (coverage gap C) ---------------------------

ENCRYPTED_PLAINTEXT_BYTES = 12345
_AGILE_XML = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<encryption xmlns="http://schemas.microsoft.com/office/2006/encryption" '
    'xmlns:p="http://schemas.microsoft.com/office/2006/keyEncryptor/password">'
    '<keyData saltSize="16" blockSize="16" keyBits="256" hashSize="64" '
    'cipherAlgorithm="AES" cipherChaining="ChainingModeCBC" hashAlgorithm="SHA512" '
    'saltValue="AAAAAAAAAAAAAAAAAAAAAA=="/>'
    '<keyEncryptors><keyEncryptor uri="http://schemas.microsoft.com/office/2006/keyEncryptor/password">'
    '<p:encryptedKey spinCount="100000" saltSize="16" blockSize="16" keyBits="256" hashSize="64" '
    'cipherAlgorithm="AES" cipherChaining="ChainingModeCBC" hashAlgorithm="SHA512" '
    'saltValue="AAAAAAAAAAAAAAAAAAAAAA==" encryptedVerifierHashInput="AAAAAAAAAAAAAAAAAAAAAA==" '
    'encryptedVerifierHashValue="AAAAAAAAAAAAAAAAAAAAAA==" encryptedKeyValue="AAAAAAAAAAAAAAAAAAAAAA=="/>'
    '</keyEncryptor></keyEncryptors></encryption>'
).encode("utf-8")


def build_encryption_info(kind: str = "agile", *, major: Optional[int] = None) -> bytes:
    """The ``EncryptionInfo`` stream: agile (4.4, XML), standard (vMajor
    2/3/4 with vMinor 2, a binary header naming AES-128 / SHA1),
    ``standard_flags`` (AlgID 0, cipher taken from the fAES flag) or
    extensible (vMajor 3/4 with vMinor 3). Placeholder key material only."""
    if kind == "agile":
        return struct.pack("<HHI", 4, 4, 0x40) + _AGILE_XML
    if kind in ("standard", "standard_flags"):
        provider = "Microsoft Enhanced RSA and AES Cryptographic Provider\x00".encode("utf-16-le")
        alg = 0 if kind == "standard_flags" else 0x660E
        header = struct.pack("<IIIIIIII", 0x24, 0, alg, 0x8004, 128, 0x18, 0, 0) + provider
        verifier = b"\x00" * (4 + 16 + 16 + 4 + 32)
        return (struct.pack("<HHI", major or 3, 2, 0x24) + struct.pack("<I", len(header))
                + header + verifier)
    if kind == "extensible":
        return struct.pack("<HHI", major or 4, 3, 0x24) + b"\x00" * 64
    raise ValueError(kind)


def build_encrypted_ooxml(
    kind: str = "agile", *, with_data_spaces: bool = True, major: Optional[int] = None,
) -> bytes:
    """A password-protected Office document as Word writes it: a Compound
    File carrying ``EncryptionInfo``, ``EncryptedPackage`` (the plaintext
    size, then ciphertext-shaped bytes) and the ``\x06DataSpaces`` storage.
    Nothing in it decrypts to anything."""
    streams = {
        "EncryptionInfo": build_encryption_info(kind, major=major),
        "EncryptedPackage": struct.pack("<Q", ENCRYPTED_PLAINTEXT_BYTES) + bytes(range(256)) * 8,
    }
    storages = ("\x06DataSpaces",) if with_data_spaces else ()
    return build_cfb(streams, root_clsid=None, storages=storages)
