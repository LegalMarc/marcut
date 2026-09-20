"""WebP: a RIFF walk that drops ``EXIF``/``XMP`` and scrubs ``ICCP``.

A WebP file is a RIFF container: ``RIFF`` + size + ``WEBP``, then chunks of
``(4-byte id, little-endian size, payload, pad to even)``. An extended file
opens with a ``VP8X`` chunk whose first byte is a flag set declaring which
optional chunks follow; removing a chunk without clearing its flag leaves a
file decoders treat as corrupt, so the flags are cleared with the chunks and
the ``RIFF`` size is recomputed.

``VP8 ``/``VP8L``/``ALPH``/``ANIM``/``ANMF`` -- the actual image data -- are
copied byte for byte.
"""

from __future__ import annotations

from typing import List, Tuple

from . import icc
from ._reader import MAX_SEGMENTS, BoundedReader
from ._types import BinaryObservation, BinaryParseError, Format, Severity, StripResult

__all__ = ["inspect", "is_webp", "strip"]

_RIFF = b"RIFF"
_WEBP = b"WEBP"
_VP8X = b"VP8X"
_EXIF = b"EXIF"
_XMP = b"XMP "
_ICCP = b"ICCP"

#: ``VP8X`` feature flags for the chunks this module *drops*. ``ICCP`` has
#: one too (0x20), but the profile is scrubbed in place and never removed,
#: so its flag must stay set -- clearing it would tell decoders a profile
#: that is still there is gone.
_FLAG_EXIF = 0x08
_FLAG_XMP = 0x04

#: Chunks that carry the image itself, copied byte for byte.
_IMAGE_CHUNKS = (b"VP8 ", b"VP8L", b"ALPH", b"ANIM", b"ANMF")

_DROPPED = {
    _EXIF: ("Exif block", Severity.HIGH),
    _XMP: ("XMP packet", Severity.HIGH),
}


def is_webp(data: bytes) -> bool:
    return data[:4] == _RIFF and data[8:12] == _WEBP


def _declared_end(data: bytes) -> int:
    """Where the ``RIFF`` size says the file stops.

    Anything after it is outside the container: never copied into a rewrite,
    so it has to be reported or it is dropped in silence.
    """
    return int.from_bytes(data[4:8], "little") + 8


def _walk(data: bytes) -> List[Tuple[int, bytes, bytes]]:
    """``[(offset, chunk id, payload)]`` for every RIFF chunk."""
    if not is_webp(data):
        raise BinaryParseError("not a RIFF/WEBP header")
    declared = int.from_bytes(data[4:8], "little")
    if declared + 8 > len(data):
        raise BinaryParseError(f"RIFF size {declared} exceeds the file ({len(data)})")
    reader = BoundedReader(data[:declared + 8], 12)
    chunks: List[Tuple[int, bytes, bytes]] = []
    while not reader.eof():
        if len(chunks) >= MAX_SEGMENTS:
            raise BinaryParseError(f"more than {MAX_SEGMENTS} RIFF chunks")
        offset = reader.pos
        chunk_id = reader.fixed(4)
        size = reader.u32le()
        payload = reader.fixed(size)
        if size % 2:
            reader.skip(1)
        chunks.append((offset, chunk_id, payload))
    return chunks


def inspect(data: bytes) -> List[BinaryObservation]:
    try:
        chunks = _walk(data)
    except BinaryParseError:
        return []
    found: List[BinaryObservation] = []
    for offset, chunk_id, payload in chunks:
        if chunk_id in _DROPPED:
            label, severity = _DROPPED[chunk_id]
            found.append(BinaryObservation(
                kind="exif" if chunk_id == _EXIF else "xmp",
                offset=offset,
                length=len(payload),
                label=f"WebP {chunk_id.decode('ascii', 'replace').strip()} chunk ({label})",
                severity=severity,
            ))
        elif chunk_id == _ICCP:
            found.extend(
                BinaryObservation(
                    kind=nested.kind,
                    offset=offset,
                    length=nested.length,
                    label=f"WebP ICCP -> {nested.label}",
                    value=nested.value,
                    severity=nested.severity,
                )
                for nested in icc.inspect(payload)
            )
    end = _declared_end(data)
    if end < len(data):
        found.append(BinaryObservation(
            kind="trailer",
            offset=end,
            length=len(data) - end,
            label="WebP trailing bytes past the declared RIFF size",
            severity=Severity.MEDIUM,
        ))
    return found


def _chunk_bytes(chunk_id: bytes, payload: bytes) -> bytes:
    body = chunk_id + len(payload).to_bytes(4, "little") + payload
    return body + (b"\x00" if len(payload) % 2 else b"")


def strip(data: bytes) -> StripResult:
    """Drop ``EXIF``/``XMP``, scrub ``ICCP``, clear the flags, resize the RIFF."""
    try:
        chunks = _walk(data)
    except BinaryParseError as exc:
        return StripResult.untouched(data, f"webp: {exc}")

    dropped_flags = 0
    removed: List[str] = []
    partial: List[str] = []
    body = bytearray()
    vp8x_index = -1
    for _offset, chunk_id, payload in chunks:
        if chunk_id in _DROPPED:
            removed.append(f"WebP {chunk_id.decode('ascii', 'replace').strip()} chunk")
            dropped_flags |= _FLAG_EXIF if chunk_id == _EXIF else _FLAG_XMP
            continue
        if chunk_id == _ICCP:
            scrubbed = icc.scrub(payload)
            if scrubbed.unsupported:
                partial.append(f"WebP ICCP profile not scrubbed ({scrubbed.unsupported})")
            elif scrubbed.changed:
                payload = scrubbed.data
                removed.extend(scrubbed.removed)
        if chunk_id == _VP8X:
            vp8x_index = len(body)
        body.extend(_chunk_bytes(chunk_id, payload))

    if dropped_flags and vp8x_index >= 0:
        flag_offset = vp8x_index + 8
        body[flag_offset] &= ~dropped_flags & 0xFF

    end = _declared_end(data)
    if end < len(data):
        removed.append(
            f"WebP trailing bytes past the declared RIFF size ({len(data) - end} bytes)"
        )

    out = _RIFF + (len(_WEBP) + len(body)).to_bytes(4, "little") + _WEBP + bytes(body)
    try:
        _verify_image_chunks(chunks, out)
    except BinaryParseError as exc:
        return StripResult.untouched(data, f"webp: post-strip verification failed: {exc}")
    return StripResult(data=out, changed=out != data, removed=removed, partial=partial)


def _image_payload(chunks) -> bytes:
    return b"".join(
        payload for _offset, chunk_id, payload in chunks if chunk_id in _IMAGE_CHUNKS
    )


def _verify_image_chunks(original_chunks, stripped: bytes) -> None:
    """Re-walk the rewritten RIFF and prove the image chunks are untouched."""
    if _image_payload(_walk(stripped)) != _image_payload(original_chunks):
        raise BinaryParseError("image chunk payload changed")


FORMAT = Format.WEBP
