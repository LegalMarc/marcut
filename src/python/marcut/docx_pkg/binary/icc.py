"""ICC colour profile: identity in the header and in the text tags.

An ICC profile carries a creation date, the manufacturer/model/creator of
the device that produced it, the target platform, a profile ID hash, and a
handful of free-text tags (``desc``, ``cprt``, ``dmnd``, ``dmdd``, ``targ``,
``meta``) that real scanners and cameras fill with device serials, operator
names and file paths.

Everything here is rewritten **in place, same length**: an ICC profile is an
offset table, so moving a byte invalidates every tag after it. Header fields
are zeroed; a text tag keeps its 4-byte type signature and has the rest of
its payload zeroed, which every ICC text type reads back as "empty" (the
count/record fields that follow the signature become 0).
"""

from __future__ import annotations

from typing import List, Tuple

from ._reader import MAX_ENTRIES, BoundedReader
from ._types import (
    BinaryObservation,
    BinaryParseError,
    Format,
    Severity,
    StripResult,
    text_excerpt,
)

__all__ = ["HEADER_SIZE", "inspect", "is_icc", "scrub", "strip"]

HEADER_SIZE = 128
_ACSP_OFFSET = 36
_ACSP = b"acsp"

#: ``(offset, length, label)`` of every identity-bearing header field.
_HEADER_FIELDS: Tuple[Tuple[int, int, str], ...] = (
    (24, 12, "creation date/time"),
    (40, 4, "primary platform"),
    (48, 4, "device manufacturer"),
    (52, 4, "device model"),
    (80, 4, "profile creator"),
    (84, 16, "profile ID"),
)

#: Text tags overwritten in place.
TEXT_TAGS: Tuple[bytes, ...] = (b"desc", b"cprt", b"dmnd", b"dmdd", b"targ", b"meta")


def is_icc(data: bytes) -> bool:
    """True when ``data`` looks like a standalone ICC profile."""
    return len(data) >= HEADER_SIZE and data[_ACSP_OFFSET:_ACSP_OFFSET + 4] == _ACSP


def _read_tag_table(data: bytes) -> List[Tuple[bytes, int, int]]:
    """``(signature, offset, size)`` per tag, every entry bounds-checked."""
    reader = BoundedReader(data, HEADER_SIZE)
    count = reader.u32be()
    if count > MAX_ENTRIES:
        raise BinaryParseError(f"ICC tag count {count} exceeds {MAX_ENTRIES}")
    table_end = HEADER_SIZE + 4 + count * 12
    if table_end > len(data):
        raise BinaryParseError(f"ICC tag table of {count} entries runs past end")
    tags: List[Tuple[bytes, int, int]] = []
    for _ in range(count):
        signature = reader.fixed(4)
        offset = reader.u32be()
        size = reader.u32be()
        if size and (offset < table_end or offset + size > len(data)):
            raise BinaryParseError(
                f"ICC tag {signature!r} at {offset}+{size} outside {table_end}..{len(data)}"
            )
        tags.append((signature, offset, size))
    return tags


def inspect(data: bytes) -> List[BinaryObservation]:
    """Identity-bearing header fields and text tags present in the profile."""
    if not is_icc(data):
        return []
    found: List[BinaryObservation] = []
    for offset, length, label in _HEADER_FIELDS:
        if data[offset:offset + length].strip(b"\x00"):
            found.append(BinaryObservation(
                kind="icc_header",
                offset=offset,
                length=length,
                label=f"ICC {label}",
                severity=Severity.LOW,
            ))
    try:
        tags = _read_tag_table(data)
    except BinaryParseError:
        return found
    for signature, offset, size in tags:
        if signature not in TEXT_TAGS or size <= 4:
            continue
        if not data[offset + 4:offset + size].strip(b"\x00"):
            continue  # already blanked: nothing left to report or strip
        found.append(BinaryObservation(
            kind="icc_tag",
            offset=offset,
            length=size,
            label=f"ICC '{signature.decode('ascii', 'replace')}' tag",
            # Past the 4-byte type signature: the text itself.
            value=text_excerpt(data[offset + 4:offset + size]),
            severity=Severity.MEDIUM,
        ))
    return found


def scrub(data: bytes) -> StripResult:
    """Zero the header identity fields and blank the text tags, in place.

    ``len(result.data) == len(data)`` always holds on success; on any parse
    failure the input is returned untouched with ``unsupported`` set.
    """
    if not is_icc(data):
        return StripResult.untouched(data, "not an ICC profile")
    try:
        tags = _read_tag_table(data)
    except BinaryParseError as exc:
        return StripResult.untouched(data, f"icc: {exc}")

    buffer = bytearray(data)
    removed: List[str] = []
    partial: List[str] = []
    for offset, length, label in _HEADER_FIELDS:
        if buffer[offset:offset + length].strip(b"\x00"):
            buffer[offset:offset + length] = b"\x00" * length
            removed.append(f"ICC {label}")
    blankable = [
        index for index, (signature, _offset, size) in enumerate(tags)
        if signature in TEXT_TAGS and size > 4
    ]
    kept = [
        (offset, offset + size)
        for index, (_signature, offset, size) in enumerate(tags)
        if size and index not in set(blankable)
    ]
    for index in blankable:
        signature, offset, size = tags[index]
        name = signature.decode("ascii", "replace")
        payload_start = offset + 4
        if not buffer[payload_start:offset + size].strip(b"\x00"):
            continue
        # Nothing in ICC forbids two tags pointing at one data block, and
        # real profiles share them to save space. Blanking a text tag that
        # a tag we keep also points at would corrupt the kept one.
        if any(payload_start < end and start < offset + size for start, end in kept):
            partial.append(f"ICC '{name}' tag shares its data with a retained tag")
            continue
        buffer[payload_start:offset + size] = b"\x00" * (size - 4)
        removed.append(f"ICC '{name}' tag")
    scrubbed = bytes(buffer)
    try:
        _verify_scrub(data, scrubbed)
    except BinaryParseError as exc:
        return StripResult.untouched(data, f"icc: post-scrub verification failed: {exc}")
    return StripResult(
        data=scrubbed, changed=bool(removed), removed=removed, partial=partial
    )


def _verify_scrub(original: bytes, scrubbed: bytes) -> None:
    """Re-parse what the scrub wrote, and prove it is the same shape.

    Same length (the offset table still resolves), still an ICC profile, and
    every tag still lands inside the file. A scrub that cannot pass its own
    parser is a scrub the caller must not ship.
    """
    if len(scrubbed) != len(original):
        raise BinaryParseError("scrub changed the profile length")
    if not is_icc(scrubbed):
        raise BinaryParseError("scrubbed bytes are no longer an ICC profile")
    _read_tag_table(scrubbed)


#: Uniform per-module entry point (``strip`` is ``scrub`` for ICC: nothing is
#: ever removed outright, only overwritten).
strip = scrub

FORMAT = Format.ICC
