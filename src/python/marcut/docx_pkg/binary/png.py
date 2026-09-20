"""PNG: a CRC-verified chunk walk with an explicit keep-list.

The keep-list is the safe half of the format -- header, palette, pixel data,
and the rendering-intent chunks a viewer needs to display the image the way
the author saw it. Everything else is either a known metadata chunk (text,
timestamps, Exif, the Apple/editor private chunks) that is dropped, an
``iCCP`` profile that is decompressed, scrubbed through :mod:`.icc` and
recompressed, or an *unknown* chunk. An unknown **ancillary** chunk is
dropped (it cannot be required to render); an unknown **critical** chunk
means we do not understand this file, so the whole part is reported
``unsupported`` and left byte-for-byte alone.

Every chunk's CRC is verified on the way in. A bad CRC is a parse failure,
not something to rewrite around.
"""

from __future__ import annotations

import zlib
from typing import List, Tuple

from . import icc
from ._reader import MAX_CHUNKS, MAX_PIXEL_CHUNKS, BoundedReader
from ._types import (
    BinaryObservation,
    BinaryParseError,
    Format,
    Severity,
    StripResult,
    text_excerpt,
)

__all__ = ["DROPPED_CHUNKS", "KEPT_CHUNKS", "MAGIC", "inspect", "is_png", "strip"]

MAGIC = b"\x89PNG\r\n\x1a\n"

#: Chunks kept verbatim: structure, pixels, and colour rendering.
KEPT_CHUNKS: Tuple[bytes, ...] = (
    b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"gAMA", b"cHRM", b"sRGB",
    b"sBIT", b"bKGD", b"pHYs", b"hIST", b"sPLT", b"acTL", b"fcTL", b"fdAT",
)

#: ``chunk -> (description, severity)`` for every chunk dropped outright.
_DROPPED: dict = {
    b"tEXt": ("uncompressed text", Severity.MEDIUM),
    b"iTXt": ("international text (often XMP)", Severity.HIGH),
    b"zTXt": ("compressed text", Severity.MEDIUM),
    b"eXIf": ("Exif block", Severity.HIGH),
    b"tIME": ("last-modification time", Severity.MEDIUM),
    b"dSIG": ("digital signature", Severity.MEDIUM),
    b"iDOT": ("Apple parallel-decode index", Severity.LOW),
    b"caNv": ("Apple original canvas geometry", Severity.LOW),
    b"mkBF": ("Apple editor private data", Severity.LOW),
    b"mkBS": ("Apple editor private data", Severity.LOW),
    b"mkBT": ("Apple editor private data", Severity.LOW),
    b"mkTS": ("Apple editor private data", Severity.LOW),
    b"orNT": ("Apple orientation", Severity.LOW),
}
DROPPED_CHUNKS: Tuple[bytes, ...] = tuple(_DROPPED)

_ICCP = b"iCCP"
_IEND = b"IEND"

#: Chunks that carry pixels rather than metadata, counted separately.
_PIXEL_CHUNKS = (b"IDAT", b"fdAT")

#: Cap on an inflated ``iCCP`` profile, so a compression bomb cannot be
#: expanded just because it claims to be a colour profile.
MAX_ICCP_BYTES = 16 * 1024 * 1024


def is_png(data: bytes) -> bool:
    return data.startswith(MAGIC)


def _is_critical(chunk_type: bytes) -> bool:
    """A chunk is critical when the first letter of its type is upper case."""
    return not (chunk_type[0] & 0x20)


def _walk(data: bytes) -> Tuple[List[Tuple[int, bytes, bytes]], int]:
    """``([(offset, type, payload)], trailer_offset)``, CRCs verified.

    ``trailer_offset`` is the end of the ``IEND`` chunk; anything after it is
    a trailer the format does not allow.

    ``IDAT``/``fdAT`` are counted against ``MAX_PIXEL_CHUNKS`` rather than
    the metadata cap: a large image legitimately has thousands of them.
    """
    if not is_png(data):
        raise BinaryParseError("not a PNG signature")
    reader = BoundedReader(data, len(MAGIC))
    chunks: List[Tuple[int, bytes, bytes]] = []
    pixel_chunks = 0
    while True:
        if reader.eof():
            raise BinaryParseError("PNG ended before IEND")
        if len(chunks) - pixel_chunks >= MAX_CHUNKS:
            raise BinaryParseError(f"more than {MAX_CHUNKS} non-pixel PNG chunks")
        if pixel_chunks >= MAX_PIXEL_CHUNKS:
            raise BinaryParseError(f"more than {MAX_PIXEL_CHUNKS} PNG pixel chunks")
        offset = reader.pos
        length = reader.u32be()
        if length > len(data):
            raise BinaryParseError(f"chunk length {length} exceeds the file")
        chunk_type = reader.fixed(4)
        payload = reader.fixed(length)
        crc = reader.u32be()
        if crc != zlib.crc32(chunk_type + payload) & 0xFFFFFFFF:
            raise BinaryParseError(f"bad CRC on chunk {chunk_type!r} at {offset}")
        chunks.append((offset, chunk_type, payload))
        if chunk_type in _PIXEL_CHUNKS:
            pixel_chunks += 1
        if chunk_type == _IEND:
            return chunks, reader.pos


def _iccp_profile(payload: bytes) -> Tuple[bytes, bytes]:
    """``(name_and_method_prefix, inflated profile)`` from an ``iCCP`` payload."""
    separator = payload.find(b"\x00")
    if separator < 0 or separator + 2 > len(payload):
        raise BinaryParseError("malformed iCCP payload")
    method = payload[separator + 1]
    if method != 0:
        raise BinaryParseError(f"unknown iCCP compression method {method}")
    decompressor = zlib.decompressobj()
    profile = decompressor.decompress(payload[separator + 2:], MAX_ICCP_BYTES)
    if decompressor.unconsumed_tail:
        raise BinaryParseError("iCCP profile exceeds the inflate budget")
    return payload[:separator + 2], profile


def _chunk_bytes(chunk_type: bytes, payload: bytes) -> bytes:
    return (
        len(payload).to_bytes(4, "big")
        + chunk_type
        + payload
        + (zlib.crc32(chunk_type + payload) & 0xFFFFFFFF).to_bytes(4, "big")
    )


def inspect(data: bytes) -> List[BinaryObservation]:
    """Metadata chunks, ICC identity and any post-``IEND`` trailer."""
    try:
        chunks, trailer_offset = _walk(data)
    except BinaryParseError:
        return []
    found: List[BinaryObservation] = []
    for offset, chunk_type, payload in chunks:
        if chunk_type in _DROPPED:
            description, severity = _DROPPED[chunk_type]
            found.append(BinaryObservation(
                kind="exif" if chunk_type == b"eXIf" else "text",
                offset=offset,
                length=len(payload),
                label=f"PNG {chunk_type.decode('ascii', 'replace')} chunk ({description})",
                value=text_excerpt(payload) if chunk_type in (b"tEXt", b"iTXt") else None,
                severity=severity,
            ))
        elif chunk_type == _ICCP:
            try:
                _prefix, profile = _iccp_profile(payload)
            except (BinaryParseError, zlib.error):
                continue
            for nested in icc.inspect(profile):
                found.append(BinaryObservation(
                    kind=nested.kind,
                    offset=offset,
                    length=nested.length,
                    label=f"PNG iCCP -> {nested.label}",
                    value=nested.value,
                    severity=nested.severity,
                ))
        elif chunk_type not in KEPT_CHUNKS and not _is_critical(chunk_type):
            found.append(BinaryObservation(
                kind="unknown_chunk",
                offset=offset,
                length=len(payload),
                label=f"PNG {chunk_type.decode('ascii', 'replace')} chunk (unrecognized, ancillary)",
                severity=Severity.LOW,
            ))
    if trailer_offset < len(data):
        found.append(BinaryObservation(
            kind="trailer",
            offset=trailer_offset,
            length=len(data) - trailer_offset,
            label="PNG trailing bytes after IEND",
            severity=Severity.MEDIUM,
        ))
    return found


def strip(data: bytes) -> StripResult:
    """Rewrite the PNG from its kept chunks alone. Pixel payloads are copied."""
    try:
        chunks, trailer_offset = _walk(data)
    except BinaryParseError as exc:
        return StripResult.untouched(data, f"png: {exc}")

    out = bytearray(MAGIC)
    removed: List[str] = []
    partial: List[str] = []
    for _offset, chunk_type, payload in chunks:
        name = chunk_type.decode("ascii", "replace")
        if chunk_type in KEPT_CHUNKS:
            out.extend(_chunk_bytes(chunk_type, payload))
            continue
        if chunk_type in _DROPPED:
            removed.append(f"PNG {name} chunk")
            continue
        if chunk_type == _ICCP:
            try:
                prefix, profile = _iccp_profile(payload)
            except (BinaryParseError, zlib.error) as exc:
                return StripResult.untouched(data, f"png: iCCP: {exc}")
            scrubbed = icc.scrub(profile)
            if scrubbed.unsupported:
                # Keep the profile: dropping it changes how the image renders.
                partial.append(f"PNG iCCP profile not scrubbed ({scrubbed.unsupported})")
                out.extend(_chunk_bytes(chunk_type, payload))
                continue
            if not scrubbed.changed:
                # Already clean. Re-deflating it at level 9 would rewrite the
                # chunk for nothing -- different bytes, identical profile --
                # which makes `changed` lie and defeats idempotence.
                out.extend(_chunk_bytes(chunk_type, payload))
                continue
            out.extend(_chunk_bytes(chunk_type, prefix + zlib.compress(scrubbed.data, 9)))
            removed.extend(scrubbed.removed)
            continue
        if _is_critical(chunk_type):
            return StripResult.untouched(data, f"png: unknown critical chunk {name}")
        removed.append(f"PNG {name} chunk (unrecognized, ancillary)")

    if trailer_offset < len(data):
        removed.append(f"PNG trailing bytes after IEND ({len(data) - trailer_offset} bytes)")

    stripped = bytes(out)
    try:
        _verify_pixels(chunks, stripped)
    except BinaryParseError as exc:
        return StripResult.untouched(data, f"png: post-strip verification failed: {exc}")
    return StripResult(
        data=stripped, changed=stripped != data, removed=removed, partial=partial
    )


def _pixel_payload(chunks) -> bytes:
    return b"".join(
        payload for _offset, chunk_type, payload in chunks
        if chunk_type in _PIXEL_CHUNKS
    )


def _verify_pixels(original_chunks, stripped: bytes) -> None:
    """Re-walk what the strip wrote and prove the pixels survived it.

    The ADR's guarantee -- pixel payloads copied byte for byte, never
    re-encoded -- is checked against the bytes actually produced rather than
    assumed from the code path that produced them.
    """
    chunks, _trailer = _walk(stripped)
    if _pixel_payload(chunks) != _pixel_payload(original_chunks):
        raise BinaryParseError("pixel payload changed")


FORMAT = Format.PNG
