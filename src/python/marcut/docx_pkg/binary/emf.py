"""EMF and WMF: the two metafile formats Word still embeds.

A metafile is a recording of drawing calls, and the recording carries three
things that are not drawing:

* the ``EMR_HEADER``'s **description string** -- Unicode, and by convention
  ``"<application>\\0<document title>\\0\\0"``, so it is usually the author's
  file name and the program that produced it;
* ``EMR_COMMENT`` records -- arbitrary payloads an application parks inside
  the picture. Two kinds are not arbitrary: an **EMF+** comment holds the
  GDI+ half of a dual-recorded picture (dropping it would erase the drawing
  for any renderer that prefers it), and a **GDI comment** (``GDIC``) either
  brackets a group, carries multiple formats of the same drawing, or embeds
  a whole **WMF** inside the EMF;
* a WMF's ``META_ESCAPE`` records with the ``MFCOMMENT`` escape, which are
  the WMF spelling of the same "park a payload in the picture" idea.

So the strip keeps every drawing record byte for byte, zeroes the header
description in place, drops non-EMF+ comments, filters ``EmfPlusComment``
records out of EMF+ comments, and recurses into an embedded WMF to give it
the same treatment. Record sizes, ``nBytes`` and ``nRecords`` are recomputed
and the result is re-walked before it is returned; anything inconsistent --
in the input or in what the strip produced -- fails closed with the bytes
untouched (ADR 0003).
"""

from __future__ import annotations

import struct
from typing import List, Optional, Tuple

from ._reader import MAX_PIXEL_CHUNKS, BoundedReader
from ._types import (
    BinaryObservation,
    BinaryParseError,
    Format,
    Severity,
    StripResult,
    text_excerpt,
)

__all__ = [
    "EMF_SIGNATURE",
    "WMF_PLACEABLE_KEY",
    "inspect",
    "inspect_wmf",
    "is_emf",
    "is_wmf",
    "strip",
    "strip_wmf",
]

#: ``" EMF"`` as it appears at offset 40 of the header record.
EMF_SIGNATURE = 0x464D4520
_EMR_HEADER = 1
_EMR_EOF = 14

#: Size of ``EmfMetafileHeader``'s fixed fields (MS-EMF 2.3.4.2): the
#: record header and bounds through ``szlMicrometers``. A description can
#: only begin at or after this.
HEADER_FIXED_SIZE = 88
_EMR_COMMENT = 70

#: ``"EMF+"`` / ``"GDIC"`` comment signatures, little-endian.
_EMF_PLUS_SIGNATURE = 0x2B464D45
_GDIC_SIGNATURE = 0x43494447

_GDIC_BEGINGROUP = 0x00000002
_GDIC_ENDGROUP = 0x00000003
_GDIC_MULTIFORMATS = 0x40000004
_GDIC_WINDOWS_METAFILE = 0x80000001

#: ``EmfPlusComment`` record type (MS-EMFPLUS 2.3.1).
_EMF_PLUS_COMMENT = 0x4003

#: Largest number of records either walk will follow. Metafiles are
#: recordings of drawing calls, so a real one has many: this is the runaway
#: bound, not a metadata bound.
MAX_RECORDS = MAX_PIXEL_CHUNKS

WMF_PLACEABLE_KEY = 0x9AC6CDD7
_WMF_PLACEABLE_SIZE = 22
_WMF_HEADER_WORDS = 9
_META_ESCAPE = 0x0626
_MFCOMMENT = 0x000F


def is_emf(data: bytes) -> bool:
    """An EMF starts with an ``EMR_HEADER`` carrying the ``" EMF"`` signature."""
    if len(data) < 44:
        return False
    if struct.unpack_from("<I", data, 0)[0] != _EMR_HEADER:
        return False
    return struct.unpack_from("<I", data, 40)[0] == EMF_SIGNATURE


def is_wmf(data: bytes) -> bool:
    """A placeable WMF, or a bare one whose header reads as a valid WMF header."""
    if len(data) < 18:
        return False
    if struct.unpack_from("<I", data, 0)[0] == WMF_PLACEABLE_KEY:
        return True
    metafile_type, header_size = struct.unpack_from("<HH", data, 0)
    return metafile_type in (1, 2) and header_size == _WMF_HEADER_WORDS


# -- EMF ------------------------------------------------------------------


def _emf_records(data: bytes) -> List[Tuple[int, int, bytes]]:
    """``[(offset, type, record bytes)]``, every size bounds-checked."""
    if not is_emf(data):
        raise BinaryParseError("not an EMF header")
    reader = BoundedReader(data, 0)
    records: List[Tuple[int, int, bytes]] = []
    while not reader.eof():
        if len(records) >= MAX_RECORDS:
            raise BinaryParseError(f"more than {MAX_RECORDS} EMF records")
        offset = reader.pos
        if reader.remaining() < 8:
            raise BinaryParseError(f"truncated EMF record at {offset}")
        record_type, size = struct.unpack_from("<II", data, offset)
        if size < 8 or size % 4:
            raise BinaryParseError(f"EMF record at {offset} declares size {size}")
        if offset + size > len(data):
            raise BinaryParseError(f"EMF record at {offset} runs past the end")
        records.append((offset, record_type, data[offset:offset + size]))
        reader.seek(offset + size)
        if record_type == _EMR_EOF:
            break
    if not records or records[0][1] != _EMR_HEADER:
        raise BinaryParseError("EMF does not begin with EMR_HEADER")
    if records[-1][1] != _EMR_EOF:
        raise BinaryParseError("EMF does not end with EMR_EOF")
    return records


def _header_description(header: bytes) -> Tuple[int, int, Optional[str]]:
    """``(offset, byte length, text)`` of the header's description string.

    ``offDescription`` must point past the fixed fields. Those run to
    :data:`HEADER_FIXED_SIZE` (88) -- the record's own header and bounds
    through ``szlMicrometers`` -- not to 72, which was only far enough to
    clear ``nDescription``/``offDescription`` themselves (F8). A file
    pointing the description at 72 had the scrub zero eight bytes of
    ``szlDevice``/``szlMillimeters``, silently changing the drawing's
    device geometry; it is now refused, untouched, with a reason.
    """
    if len(header) < HEADER_FIXED_SIZE:
        raise BinaryParseError("EMR_HEADER shorter than its fixed fields")
    char_count, offset = struct.unpack_from("<II", header, 60)
    if not char_count or not offset:
        return 0, 0, None
    byte_length = char_count * 2
    if offset < HEADER_FIXED_SIZE or offset + byte_length > len(header):
        raise BinaryParseError("EMR_HEADER description runs outside the record")
    raw = header[offset:offset + byte_length]
    text = raw.decode("utf-16-le", "replace").replace("\x00", " ").strip()
    return offset, byte_length, text or None


def _comment_payload(record: bytes) -> bytes:
    """The ``CommentData`` of an ``EMR_COMMENT`` record."""
    if len(record) < 12:
        raise BinaryParseError("EMR_COMMENT shorter than its fixed fields")
    data_size = struct.unpack_from("<I", record, 8)[0]
    if 12 + data_size > len(record):
        raise BinaryParseError("EMR_COMMENT data runs past the record")
    return record[12:12 + data_size]


def _comment_kind(payload: bytes) -> Tuple[str, Optional[int]]:
    """``(kind, gdi comment type)`` for one comment payload."""
    if len(payload) >= 4:
        signature = struct.unpack_from("<I", payload, 0)[0]
        if signature == _EMF_PLUS_SIGNATURE:
            return "emfplus", None
        if signature == _GDIC_SIGNATURE and len(payload) >= 8:
            return "gdic", struct.unpack_from("<I", payload, 4)[0]
    return "private", None


def _emf_plus_records(payload: bytes) -> List[Tuple[int, bytes]]:
    """``[(type, record bytes)]`` inside an EMF+ comment payload."""
    records: List[Tuple[int, bytes]] = []
    index = 4  # past the "EMF+" signature
    while index < len(payload):
        if len(records) >= MAX_RECORDS:
            raise BinaryParseError("too many EMF+ records")
        if index + 12 > len(payload):
            raise BinaryParseError("truncated EMF+ record")
        record_type, _flags, size = struct.unpack_from("<HHI", payload, index)
        if size < 12 or size % 4 or index + size > len(payload):
            raise BinaryParseError(f"EMF+ record declares size {size}")
        records.append((record_type, payload[index:index + size]))
        index += size
    return records


def _windows_metafile_payload(payload: bytes) -> Tuple[int, bytes]:
    """``(offset within the comment payload, WMF bytes)``.

    MS-EMF 2.3.3.4: ``CommentIdentifier``, ``CommentType``, ``Version``,
    ``Reserved``, ``Checksum``, ``Flags``, ``WinMetafileSize``, then the
    metafile itself -- 22 bytes of fixed fields.
    """
    if len(payload) < 22:
        raise BinaryParseError("EMR_COMMENT_WINDOWS_METAFILE shorter than its fields")
    size = struct.unpack_from("<I", payload, 18)[0]
    if 22 + size > len(payload):
        raise BinaryParseError("embedded WMF runs past the comment payload")
    return 22, payload[22:22 + size]


def _emf_comment_record(payload: bytes) -> bytes:
    """Rebuild an ``EMR_COMMENT`` around ``payload``, padded to 4 bytes."""
    padded = payload + b"\x00" * (-len(payload) % 4)
    size = 12 + len(padded)
    return struct.pack("<III", _EMR_COMMENT, size, len(payload)) + padded


def inspect(data: bytes) -> List[BinaryObservation]:
    """The header description, every comment, and any embedded WMF's comments."""
    try:
        records = _emf_records(data)
    except BinaryParseError:
        return []
    found: List[BinaryObservation] = []
    header_offset, header_length, description = _safe_description(records[0][2])
    if description:
        found.append(BinaryObservation(
            kind="text",
            offset=header_offset,
            length=header_length,
            label="EMF header description (application and document name)",
            value=description,
            severity=Severity.HIGH,
        ))
    for offset, record_type, record in records:
        if record_type != _EMR_COMMENT:
            continue
        try:
            payload = _comment_payload(record)
        except BinaryParseError:
            continue
        kind, comment_type = _comment_kind(payload)
        if kind == "emfplus":
            found.extend(_emf_plus_observations(offset, payload))
            continue
        if kind == "gdic" and comment_type == _GDIC_WINDOWS_METAFILE:
            # The container itself is drawing content (it is how the picture
            # renders on a GDI-only surface), so it is not an observation:
            # only what the WMF inside it carries is.
            try:
                _inner_offset, wmf = _windows_metafile_payload(payload)
            except BinaryParseError:
                continue
            for nested in inspect_wmf(wmf):
                found.append(BinaryObservation(
                    kind=nested.kind,
                    offset=offset,
                    length=nested.length,
                    label=f"EMF embedded WMF -> {nested.label}",
                    value=nested.value,
                    severity=nested.severity,
                ))
            continue
        found.append(BinaryObservation(
            kind="comment",
            offset=offset,
            length=len(record),
            label=(
                f"EMF GDI comment (type 0x{comment_type:08X})"
                if kind == "gdic" and comment_type is not None
                else "EMF private comment record"
            ),
            value=text_excerpt(payload),
            severity=Severity.MEDIUM,
        ))
    return found


def _safe_description(header: bytes) -> Tuple[int, int, Optional[str]]:
    try:
        return _header_description(header)
    except BinaryParseError:
        return 0, 0, None


def _emf_plus_observations(offset: int, payload: bytes) -> List[BinaryObservation]:
    try:
        records = _emf_plus_records(payload)
    except BinaryParseError:
        return []
    return [
        BinaryObservation(
            kind="comment",
            offset=offset,
            length=len(record),
            label="EMF+ EmfPlusComment record",
            value=text_excerpt(record[12:]),
            severity=Severity.MEDIUM,
        )
        for record_type, record in records
        if record_type == _EMF_PLUS_COMMENT
    ]


def _stripped_header(header: bytes, removed: List[str]) -> bytes:
    """The header record with its description zeroed in place."""
    try:
        offset, length, description = _header_description(header)
    except BinaryParseError as exc:
        raise exc
    if not length:
        return header
    out = bytearray(header)
    out[offset:offset + length] = b"\x00" * length
    struct.pack_into("<II", out, 60, 0, 0)
    removed.append(
        "EMF header description" + (f" ({description})" if description else "")
    )
    return bytes(out)


def _stripped_comment(record: bytes, removed: List[str]) -> Optional[bytes]:
    """The rewritten comment record, or ``None`` when it is dropped."""
    payload = _comment_payload(record)
    kind, comment_type = _comment_kind(payload)

    if kind == "emfplus":
        records = _emf_plus_records(payload)
        kept = [r for t, r in records if t != _EMF_PLUS_COMMENT]
        dropped = len(records) - len(kept)
        if not dropped:
            return record
        removed.append(f"EMF+ EmfPlusComment records ({dropped})")
        if not kept:
            return None
        return _emf_comment_record(b"EMF+" + b"".join(kept))

    if kind == "gdic" and comment_type == _GDIC_WINDOWS_METAFILE:
        inner_offset, wmf = _windows_metafile_payload(payload)
        result = strip_wmf(wmf)
        if result.unsupported is not None:
            raise BinaryParseError(f"embedded WMF: {result.unsupported}")
        if not result.changed:
            return record
        removed.extend(f"EMF embedded WMF -> {item}" for item in result.removed)
        rebuilt = bytearray(payload[:inner_offset])
        struct.pack_into("<I", rebuilt, 18, len(result.data))
        rebuilt.extend(result.data)
        rebuilt.extend(payload[inner_offset + len(wmf):])
        return _emf_comment_record(bytes(rebuilt))

    if kind == "gdic" and comment_type in (
        _GDIC_BEGINGROUP, _GDIC_ENDGROUP, _GDIC_MULTIFORMATS
    ):
        removed.append(f"EMF GDI comment (type 0x{comment_type:08X})")
        return None

    removed.append("EMF comment record")
    return None


def strip(data: bytes) -> StripResult:
    """Zero the description, drop the comments, keep every drawing record."""
    try:
        records = _emf_records(data)
        removed: List[str] = []
        out = bytearray(_stripped_header(records[0][2], removed))
        kept = 1
        for _offset, record_type, record in records[1:]:
            if record_type == _EMR_COMMENT:
                rewritten = _stripped_comment(record, removed)
                if rewritten is None:
                    continue
                out.extend(rewritten)
            else:
                out.extend(record)
            kept += 1
        # nBytes and nRecords describe the file that was just written.
        struct.pack_into("<II", out, 48, len(out), kept)
        stripped = bytes(out)
        _emf_records(stripped)
    except BinaryParseError as exc:
        return StripResult.untouched(data, f"emf: {exc}")
    except struct.error as exc:
        return StripResult.untouched(data, f"emf: {exc}")
    if not removed:
        return StripResult(data=data, changed=False)
    return StripResult(data=stripped, changed=stripped != data, removed=removed)


# -- WMF ------------------------------------------------------------------


def _wmf_header_offset(data: bytes) -> int:
    if len(data) >= 4 and struct.unpack_from("<I", data, 0)[0] == WMF_PLACEABLE_KEY:
        return _WMF_PLACEABLE_SIZE
    return 0


def _wmf_records(data: bytes) -> Tuple[int, List[Tuple[int, int, bytes]]]:
    """``(header offset, [(offset, function, record bytes)])``."""
    if not is_wmf(data):
        raise BinaryParseError("not a WMF header")
    base = _wmf_header_offset(data)
    if base + 18 > len(data):
        raise BinaryParseError("WMF truncated inside its header")
    metafile_type, header_size = struct.unpack_from("<HH", data, base)
    if metafile_type not in (1, 2) or header_size != _WMF_HEADER_WORDS:
        raise BinaryParseError(
            f"WMF header declares type {metafile_type} / size {header_size} words"
        )
    index = base + header_size * 2
    records: List[Tuple[int, int, bytes]] = []
    while index < len(data):
        if len(records) >= MAX_RECORDS:
            raise BinaryParseError(f"more than {MAX_RECORDS} WMF records")
        if index + 6 > len(data):
            raise BinaryParseError(f"truncated WMF record at {index}")
        size_words, function = struct.unpack_from("<IH", data, index)
        size = size_words * 2
        if size < 6 or index + size > len(data):
            raise BinaryParseError(f"WMF record at {index} declares {size_words} words")
        records.append((index, function, data[index:index + size]))
        index += size
        if function == 0x0000:
            break
    if not records or records[-1][1] != 0x0000:
        raise BinaryParseError("WMF does not end with META_EOF")
    return base, records


def _is_mfcomment(record: bytes) -> bool:
    if len(record) < 10:
        return False
    function = struct.unpack_from("<H", record, 4)[0]
    if function != _META_ESCAPE:
        return False
    return struct.unpack_from("<H", record, 6)[0] == _MFCOMMENT


def inspect_wmf(data: bytes) -> List[BinaryObservation]:
    """``MFCOMMENT`` escapes inside a WMF."""
    try:
        _base, records = _wmf_records(data)
    except BinaryParseError:
        return []
    return [
        BinaryObservation(
            kind="comment",
            offset=offset,
            length=len(record),
            label="WMF META_ESCAPE MFCOMMENT record",
            value=text_excerpt(record[10:]),
            severity=Severity.MEDIUM,
        )
        for offset, _function, record in records
        if _is_mfcomment(record)
    ]


def strip_wmf(data: bytes) -> StripResult:
    """Drop ``MFCOMMENT`` escapes and recompute the header's size fields."""
    try:
        base, records = _wmf_records(data)
        removed: List[str] = []
        kept: List[bytes] = []
        for _offset, _function, record in records:
            if _is_mfcomment(record):
                removed.append("WMF MFCOMMENT escape")
                continue
            kept.append(record)
        if not removed:
            return StripResult(data=data, changed=False)
        header = bytearray(data[:base + _WMF_HEADER_WORDS * 2])
        body = b"".join(kept)
        total_words = (len(header) - base + len(body)) // 2
        struct.pack_into("<I", header, base + 6, total_words)
        # MS-WMF 2.3.2.2: Type(2) HeaderSize(2) Version(2) Size(4)
        # NumberOfObjects(2) MaxRecord(4) NumberOfMembers(2).
        max_record = max((len(record) // 2 for record in kept), default=3)
        struct.pack_into("<I", header, base + 12, max_record)
        stripped = bytes(header) + body
        _wmf_records(stripped)
    except BinaryParseError as exc:
        return StripResult.untouched(data, f"wmf: {exc}")
    except struct.error as exc:
        return StripResult.untouched(data, f"wmf: {exc}")
    return StripResult(data=stripped, changed=stripped != data, removed=removed)


FORMAT = Format.EMF
