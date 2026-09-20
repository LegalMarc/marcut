"""JPEG: marker walk, application-segment removal, entropy data untouched.

A JPEG is a sequence of ``FF xx`` markers, most carrying a big-endian length
and a payload, interrupted once by the entropy-coded scan that follows
``SOS``. The scan is where the *pixels* are; this module copies it byte for
byte and never re-encodes anything. Restart markers (``RST0``-``RST7``) and
``FF 00`` byte stuffing inside the scan are stepped over rather than mistaken
for the end of it, which is also what makes the post-``EOI`` trailer (a
second image, a thumbnail, or whatever an editor appended) detectable.

Dropped: ``APP1`` (Exif, XMP, ExtendedXMP), ``APP2`` MPF, ``APP3``-``APP11``,
``APP12``, ``APP13`` (IPTC/Photoshop), ``APP15``, ``COM``, and any trailer
after ``EOI``. Kept: ``APP0`` JFIF (with its embedded thumbnail trimmed off),
``APP14`` Adobe (colour transform -- dropping it changes how the image
renders), and ``APP2`` ICC profiles, whose payload is scrubbed through
:mod:`.icc` instead.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple

from . import icc, tiff
from ._reader import MAX_PIXEL_CHUNKS, MAX_SEGMENTS, BoundedReader
from ._types import BinaryObservation, BinaryParseError, Format, Severity, StripResult

__all__ = ["DROPPED_MARKERS", "MAGIC", "SNIFF_MAGIC", "inspect", "is_jpeg", "strip"]

#: The ``SOI`` marker, and exactly what ``strip`` writes to open its output.
MAGIC = b"\xff\xd8"

#: What identifies a JPEG. ``SOI`` alone is two bytes, and two bytes match
#: far too much: any file whose first two bytes happen to be ``FF D8``
#: sniffed as JPEG, failed to parse, and was then reported as a damaged
#: image rather than as the unrecognized format it is. Every real JPEG
#: follows ``SOI`` immediately with another marker's ``FF``.
SNIFF_MAGIC = b"\xff\xd8\xff"

_SOI = 0xD8
_EOI = 0xD9
_SOS = 0xDA
_COM = 0xFE
_APP0 = 0xE0
_APP1 = 0xE1
_APP2 = 0xE2
_APP14 = 0xEE

_EXIF_PREFIX = b"Exif\x00\x00"
_XMP_PREFIX = b"http://ns.adobe.com/xap/1.0/\x00"
_XMP_EXTENDED_PREFIX = b"http://ns.adobe.com/xmp/extension/\x00"
_JFIF_PREFIX = b"JFIF\x00"
_JFXX_PREFIX = b"JFXX\x00"
_MPF_PREFIX = b"MPF\x00"
_ICC_PREFIX = b"ICC_PROFILE\x00"
#: ``ICC_PROFILE\0`` + chunk number + chunk count.
_ICC_HEADER_LEN = len(_ICC_PREFIX) + 2

#: JFIF ``APP0`` payload up to (and including) the thumbnail dimensions.
_JFIF_KEEP_LEN = 14

#: Markers with no length field at all.
_STANDALONE = frozenset({0x01, *range(0xD0, 0xD8)})

#: ``APP`` markers dropped outright, plus ``COM``. Public, like PNG's
#: ``DROPPED_CHUNKS``: the differential gate needs the same list this
#: module strips by, rather than a second copy that can drift from it.
DROPPED_MARKERS = frozenset({_APP1, *range(0xE3, 0xEE), 0xEF, _COM})


def is_jpeg(data: bytes) -> bool:
    return data.startswith(SNIFF_MAGIC)


@dataclass(frozen=True)
class _Segment:
    """One marker segment, or one run of entropy-coded scan data."""

    offset: int
    marker: int
    payload: bytes
    #: For a scan run: the raw bytes between the SOS payload and the next marker.
    scan: bytes = b""

    @property
    def is_scan(self) -> bool:
        return self.marker == _SOS


def _next_marker_offset(data: bytes, start: int) -> int:
    """End of the entropy-coded run beginning at ``start``.

    ``FF 00`` is a stuffed data byte and ``FF D0``-``FF D7`` a restart
    marker; neither ends the scan. Anything else does.
    """
    index = start
    limit = len(data)
    while True:
        index = data.find(b"\xff", index)
        if index < 0 or index + 1 >= limit:
            return limit
        following = data[index + 1]
        if following == 0x00 or 0xD0 <= following <= 0xD7 or following == 0xFF:
            index += 1 if following == 0xFF else 2
            continue
        return index


_EOI_MARKER = b"\xff\xd9"


def _resolve_end_of_image(
    data: bytes, segments: List[_Segment], end: int
) -> Tuple[List[_Segment], int, bool]:
    """Prefer the *last* ``EOI`` when the one we stopped at was premature.

    ``FF D9`` cannot legally occur inside entropy-coded data -- an ``FF``
    there is stuffed as ``FF 00`` -- but real encoders emit it anyway, and a
    hostile file can plant one on purpose. Stopping at the first one and
    calling everything after it "a trailer" silently discarded the rest of
    the image: the strip returned a truncated JPEG and reported success.

    So when more ``EOI`` markers follow, the scan is extended to the last
    one and only what comes after that is a trailer. The exception is an
    appended *image*: bytes starting with ``SOI`` are a second JPEG (a
    thumbnail, a preview) with metadata of its own, and those stay a
    trailer to be dropped.

    Returns ``(segments, end_of_image, recovered)``.
    """
    if end >= len(data) or not segments or not segments[-1].is_scan:
        return segments, end, False
    if data[end:end + 2] == MAGIC:
        return segments, end, False  # an appended image, not our scan
    tail = data.rfind(_EOI_MARKER, end)
    if tail < 0:
        return segments, end, False
    last = segments[-1]
    #: FF + marker + 2-byte length + payload, then the entropy-coded run.
    scan_start = last.offset + 4 + len(last.payload)
    segments[-1] = _Segment(last.offset, last.marker, last.payload, data[scan_start:tail])
    return segments, tail + 2, True


def _walk(data: bytes) -> Tuple[List[_Segment], int, bool]:
    """``([segments], end_of_image, recovered)``; ``end`` is just past ``EOI``.

    Entropy-coded scans carry the pixels, so they are counted against
    ``MAX_PIXEL_CHUNKS`` rather than against the metadata segment cap.
    ``recovered`` says the first ``EOI`` was inside the scan and a later one
    is the real end of the image.
    """
    if not is_jpeg(data):
        raise BinaryParseError("not a JPEG SOI marker")
    reader = BoundedReader(data, 2)
    segments: List[_Segment] = []
    scans = 0
    while True:
        if len(segments) - scans > MAX_SEGMENTS:
            raise BinaryParseError(f"more than {MAX_SEGMENTS} non-scan JPEG segments")
        if scans > MAX_PIXEL_CHUNKS:
            raise BinaryParseError(f"more than {MAX_PIXEL_CHUNKS} JPEG scans")
        if reader.remaining() < 2:
            raise BinaryParseError("JPEG ended before EOI")
        offset = reader.pos
        if reader.u8() != 0xFF:
            raise BinaryParseError(f"expected a marker at offset {offset}")
        marker = reader.u8()
        while marker == 0xFF:  # fill bytes
            marker = reader.u8()
        if marker == _EOI:
            return _resolve_end_of_image(data, segments, reader.pos)
        if marker in _STANDALONE or marker == _SOI:
            segments.append(_Segment(offset, marker, b""))
            continue
        length = reader.u16be()
        if length < 2:
            raise BinaryParseError(f"segment length {length} at offset {offset}")
        payload = reader.fixed(length - 2)
        if marker == _SOS:
            scan_end = _next_marker_offset(data, reader.pos)
            segments.append(_Segment(offset, marker, payload, data[reader.pos:scan_end]))
            scans += 1
            reader.seek(scan_end)
            continue
        segments.append(_Segment(offset, marker, payload))


def _app_label(marker: int) -> str:
    if _APP0 <= marker <= 0xEF:
        return f"APP{marker - _APP0}"
    if marker == _COM:
        return "COM"
    return f"marker 0x{marker:02X}"


def _describe_app1(payload: bytes) -> Tuple[str, Severity]:
    if payload.startswith(_EXIF_PREFIX):
        return "Exif", Severity.HIGH
    if payload.startswith(_XMP_PREFIX):
        return "XMP", Severity.HIGH
    if payload.startswith(_XMP_EXTENDED_PREFIX):
        return "ExtendedXMP", Severity.HIGH
    return "application data", Severity.MEDIUM


def _is_dropped(segment: _Segment) -> bool:
    if segment.marker in DROPPED_MARKERS:
        return True
    if segment.marker == _APP0 and segment.payload.startswith(_JFXX_PREFIX):
        return True
    if segment.marker == _APP2 and segment.payload.startswith(_MPF_PREFIX):
        return True
    return False


def _icc_segments(segments: List[_Segment]) -> List[_Segment]:
    return [
        s for s in segments
        if s.marker == _APP2
        and s.payload.startswith(_ICC_PREFIX)
        and len(s.payload) > _ICC_HEADER_LEN
    ]


def inspect(data: bytes) -> List[BinaryObservation]:
    """Every removable segment, the JFIF thumbnail, GPS, and any trailer."""
    try:
        segments, end_of_image, recovered = _walk(data)
    except BinaryParseError:
        return []
    found: List[BinaryObservation] = []
    for segment in segments:
        found.extend(_inspect_segment(segment))
    profile = b"".join(s.payload[_ICC_HEADER_LEN:] for s in _icc_segments(segments))
    if profile:
        base = _icc_segments(segments)[0].offset
        found.extend(
            BinaryObservation(
                kind=nested.kind,
                offset=base,
                length=nested.length,
                label=f"JPEG APP2 ICC -> {nested.label}",
                value=nested.value,
                severity=nested.severity,
            )
            for nested in icc.inspect(profile)
        )
    if end_of_image < len(data):
        found.append(BinaryObservation(
            kind="trailer",
            offset=end_of_image,
            length=len(data) - end_of_image,
            label=_trailer_label(recovered),
            severity=Severity.MEDIUM,
        ))
    return found


def _inspect_segment(segment: _Segment) -> List[BinaryObservation]:
    marker, payload = segment.marker, segment.payload
    if marker == _APP1:
        kind, severity = _describe_app1(payload)
        found = [BinaryObservation(
            kind="exif" if kind == "Exif" else "xmp",
            offset=segment.offset,
            length=len(payload),
            label=f"JPEG APP1 {kind}",
            severity=severity,
        )]
        if kind == "Exif":
            found.extend(
                BinaryObservation(
                    kind=nested.kind,
                    offset=segment.offset,
                    length=nested.length,
                    label=f"JPEG APP1 Exif -> {nested.label}",
                    value=nested.value,
                    severity=nested.severity,
                )
                for nested in tiff.inspect_exif_stream(payload[len(_EXIF_PREFIX):])
            )
        return found
    if marker == _APP0 and payload.startswith(_JFIF_PREFIX) and len(payload) > _JFIF_KEEP_LEN:
        return [BinaryObservation(
            kind="thumbnail",
            offset=segment.offset,
            length=len(payload) - _JFIF_KEEP_LEN,
            label="JPEG APP0 JFIF embedded thumbnail",
            severity=Severity.MEDIUM,
        )]
    if _is_dropped(segment):
        return [BinaryObservation(
            kind="comment" if marker == _COM else "app_segment",
            offset=segment.offset,
            length=len(payload),
            label=f"JPEG {_app_label(marker)} segment",
            value=_comment_excerpt(payload) if marker == _COM else None,
            severity=Severity.MEDIUM,
        )]
    return []


def _trailer_label(recovered: bool) -> str:
    """Name the trailer so the two situations cannot be confused."""
    if recovered:
        return "JPEG trailing bytes after the final EOI (an earlier EOI sat inside the scan)"
    return "JPEG trailing bytes after EOI"


def _comment_excerpt(payload: bytes, limit: int = 120) -> Optional[str]:
    text = " ".join(payload.decode("latin-1", "replace").split())
    return text[:limit] or None


def _trimmed_jfif(payload: bytes) -> bytes:
    """JFIF ``APP0`` without its embedded thumbnail (dimensions zeroed)."""
    kept = bytearray(payload[:_JFIF_KEEP_LEN])
    kept[12] = 0
    kept[13] = 0
    return bytes(kept)


def _scrubbed_icc_chunks(
    segments: List[_Segment],
) -> Tuple[Optional[List[bytes]], Optional[str]]:
    """``(per-chunk scrubbed payloads, reason it was left alone)``.

    The profile may be split across several ``APP2`` segments. They are
    concatenated, scrubbed as one profile (ICC scrubbing never changes the
    length), and re-split at exactly the original boundaries. A profile the
    scrubber refuses is kept verbatim -- dropping it changes how the image
    renders -- and the reason is handed back so the caller can say so.
    """
    chunks = _icc_segments(segments)
    if not chunks:
        return None, None
    result = icc.scrub(b"".join(c.payload[_ICC_HEADER_LEN:] for c in chunks))
    if result.unsupported:
        return None, result.unsupported
    if not result.changed:
        return None, None
    payloads: List[bytes] = []
    cursor = 0
    for chunk in chunks:
        size = len(chunk.payload) - _ICC_HEADER_LEN
        payloads.append(chunk.payload[:_ICC_HEADER_LEN] + result.data[cursor:cursor + size])
        cursor += size
    return payloads, None


def _emit(out: bytearray, segment: _Segment, payload: bytes) -> None:
    out.extend(b"\xff" + bytes([segment.marker]))
    if segment.marker not in _STANDALONE:
        out.extend((len(payload) + 2).to_bytes(2, "big"))
        out.extend(payload)
    if segment.is_scan:
        out.extend(segment.scan)


def strip(data: bytes) -> StripResult:
    """Rebuild the JPEG without its metadata segments. Scan data is copied."""
    try:
        segments, end_of_image, recovered = _walk(data)
    except BinaryParseError as exc:
        return StripResult.untouched(data, f"jpeg: {exc}")

    icc_payloads, icc_unsupported = _scrubbed_icc_chunks(segments)
    icc_index = 0
    out = bytearray(MAGIC)
    removed: List[str] = []
    partial: List[str] = (
        [f"JPEG APP2 ICC profile not scrubbed ({icc_unsupported})"]
        if icc_unsupported else []
    )
    for segment in segments:
        payload = segment.payload
        if _is_dropped(segment):
            removed.append(f"JPEG {_app_label(segment.marker)} segment")
            continue
        if segment.marker == _APP0 and payload.startswith(_JFIF_PREFIX) and len(payload) > _JFIF_KEEP_LEN:
            removed.append("JPEG APP0 JFIF embedded thumbnail")
            payload = _trimmed_jfif(payload)
        elif segment.marker == _APP2 and payload.startswith(_ICC_PREFIX) and len(payload) > _ICC_HEADER_LEN:
            if icc_payloads is not None:
                payload = icc_payloads[icc_index]
                if icc_index == 0:
                    removed.append("JPEG APP2 ICC profile identity")
            icc_index += 1
        _emit(out, segment, payload)
    out.extend(b"\xff\xd9")

    if end_of_image < len(data):
        removed.append(
            f"{_trailer_label(recovered)} ({len(data) - end_of_image} bytes)"
        )

    return StripResult(
        data=bytes(out), changed=bytes(out) != data, removed=removed, partial=partial
    )


FORMAT = Format.JPEG
