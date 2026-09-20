"""TIFF / HD Photo (WDP) IFD walker, shared with JPEG's APP1 Exif payload.

TIFF is an *offset* format: every value larger than four bytes lives
somewhere else in the file and is reached by a byte offset stored in its
directory entry. Removing bytes would invalidate every offset after the
hole, so this module never shortens a file. It removes a directory entry by
shifting the surviving entries down within their own IFD, decrementing the
entry count, relocating the next-IFD pointer that follows them, and
zero-filling both the vacated slots and the removed entries' out-of-line
value bytes. ``len(strip(data).data) == len(data)`` is a property test
(``tests/test_binary_parsers_property.py``).

The same walker parses the TIFF stream inside a JPEG APP1 Exif segment --
JPEG drops that segment outright, so only :func:`inspect_exif_stream` is
used there, but the parsing is the same code either way.

BigTIFF (version 43) uses 8-byte offsets and a different directory layout;
it is reported ``unsupported`` rather than half-parsed.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from typing import Dict, List, NamedTuple, Optional, Set, Tuple

from . import icc
from ._reader import MAX_ENTRIES, BoundedReader
from ._types import BinaryObservation, BinaryParseError, Format, Severity, StripResult

__all__ = [
    "GPS_IFD_TAG",
    "REMOVED_TAGS",
    "inspect",
    "inspect_exif_stream",
    "is_tiff",
    "strip",
]

_LE_MAGIC = b"II\x2a\x00"
_BE_MAGIC = b"MM\x00\x2a"
_WDP_MAGIC = b"II\xbc\x01"
_BIGTIFF_LE = b"II\x2b\x00"
_BIGTIFF_BE = b"MM\x00\x2b"

#: Bytes per TIFF field type (1..12). Unknown types are treated as 0-width,
#: which keeps their value inline and therefore untouched.
_TYPE_SIZES: Dict[int, int] = {
    1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8,
}

EXIF_IFD_TAG = 34665
GPS_IFD_TAG = 34853
INTEROP_IFD_TAG = 40965
ICC_PROFILE_TAG = 34675

#: ``(offsets tag, byte-counts tag)`` for every way TIFF points at pixels.
#: Strips, tiles, and the old JPEGInterchangeFormat thumbnail/image pair.
_PIXEL_TAG_PAIRS: Tuple[Tuple[int, int], ...] = ((273, 279), (324, 325), (513, 514))

#: Sub-IFD pointers. Removing one orphans the whole directory it points at,
#: so the walker zero-fills that directory (and its out-of-line values) too.
SUB_IFD_TAGS: Tuple[int, ...] = (EXIF_IFD_TAG, GPS_IFD_TAG, INTEROP_IFD_TAG)

#: ``tag -> (label, severity)``. Exactly the tags the plan's P3 row lists.
_TAG_INFO: Dict[int, Tuple[str, Severity]] = {
    270: ("ImageDescription", Severity.MEDIUM),
    271: ("Make", Severity.MEDIUM),
    272: ("Model", Severity.MEDIUM),
    305: ("Software", Severity.MEDIUM),
    306: ("DateTime", Severity.HIGH),
    315: ("Artist", Severity.HIGH),
    316: ("HostComputer", Severity.HIGH),
    700: ("XMP packet", Severity.HIGH),
    33432: ("Copyright", Severity.MEDIUM),
    33723: ("IPTC/NAA record", Severity.HIGH),
    34377: ("Photoshop image resources", Severity.HIGH),
    EXIF_IFD_TAG: ("Exif IFD", Severity.HIGH),
    GPS_IFD_TAG: ("GPS IFD", Severity.CRITICAL),
    INTEROP_IFD_TAG: ("Interoperability IFD", Severity.LOW),
}

#: Every tag whose directory entry ``strip`` removes.
REMOVED_TAGS: Tuple[int, ...] = tuple(sorted(_TAG_INFO))

#: Largest number of directories one walk will follow (chain + sub-IFDs).
_MAX_IFDS = 64


def _byte_order(data: bytes) -> Tuple[bool, Format]:
    """``(little_endian, format)``, or raise for anything not walkable."""
    head = data[:4]
    if head in (_BIGTIFF_LE, _BIGTIFF_BE):
        raise BinaryParseError("BigTIFF (version 43) is not supported")
    if head == _LE_MAGIC:
        return True, Format.TIFF
    if head == _BE_MAGIC:
        return False, Format.TIFF
    if head == _WDP_MAGIC:
        return True, Format.WDP
    raise BinaryParseError(f"not a TIFF/WDP header: {head!r}")


def is_tiff(data: bytes) -> bool:
    return data[:4] in (_LE_MAGIC, _BE_MAGIC, _WDP_MAGIC)


@dataclass(frozen=True)
class _Entry:
    """One 12-byte IFD entry plus where its value really lives."""

    tag: int
    field_type: int
    count: int
    raw_value: int
    slot_offset: int

    @property
    def value_bytes(self) -> int:
        return _TYPE_SIZES.get(self.field_type, 0) * self.count

    @property
    def is_inline(self) -> bool:
        return self.value_bytes <= 4

    @property
    def value_offset(self) -> Optional[int]:
        return None if self.is_inline else self.raw_value


@dataclass
class _Directory:
    """One IFD: where it starts, its entries, and where its tail pointer is."""

    offset: int
    entries: List[_Entry]
    next_offset: int
    #: Absolute offset of the 4-byte "next IFD" pointer.
    next_pointer_offset: int

    @property
    def end(self) -> int:
        return self.next_pointer_offset + 4


def _read_directory(data: bytes, offset: int, little: bool) -> _Directory:
    reader = BoundedReader(data, offset)
    count = reader.u16(little)
    if count > MAX_ENTRIES:
        raise BinaryParseError(f"IFD at {offset} declares {count} entries")
    entries: List[_Entry] = []
    for _ in range(count):
        slot = reader.pos
        tag = reader.u16(little)
        field_type = reader.u16(little)
        value_count = reader.u32(little)
        raw_value = reader.u32(little)
        entry = _Entry(tag, field_type, value_count, raw_value, slot)
        if not entry.is_inline:
            end = entry.raw_value + entry.value_bytes
            if entry.raw_value < 8 or end > len(data):
                raise BinaryParseError(
                    f"tag {tag} value at {entry.raw_value}+{entry.value_bytes} outside the file"
                )
        entries.append(entry)
    pointer_offset = reader.pos
    next_offset = reader.u32(little)
    return _Directory(offset, entries, next_offset, pointer_offset)


def _walk(data: bytes, little: bool) -> List[Tuple[_Directory, bool]]:
    """Every directory reachable from the header, with ``is_sub_ifd``.

    Cycle-safe: an offset already visited is never re-entered, and the total
    number of directories is capped.
    """
    first = BoundedReader(data, 4).u32(little)
    pending: List[Tuple[int, bool]] = [(first, False)]
    seen: Set[int] = set()
    directories: List[Tuple[_Directory, bool]] = []
    while pending:
        offset, is_sub = pending.pop(0)
        if offset == 0 or offset in seen:
            continue
        if len(directories) >= _MAX_IFDS:
            raise BinaryParseError(f"more than {_MAX_IFDS} IFDs")
        seen.add(offset)
        directory = _read_directory(data, offset, little)
        directories.append((directory, is_sub))
        if directory.next_offset:
            pending.append((directory.next_offset, is_sub))
        for entry in directory.entries:
            if entry.tag in SUB_IFD_TAGS and entry.is_inline:
                pending.append((entry.raw_value, True))
    return directories


# -- inspect --------------------------------------------------------------


def _observe(directory: _Directory) -> List[BinaryObservation]:
    found: List[BinaryObservation] = []
    for entry in directory.entries:
        if entry.tag in _TAG_INFO:
            label, severity = _TAG_INFO[entry.tag]
            found.append(BinaryObservation(
                kind="gps" if entry.tag == GPS_IFD_TAG else "exif",
                offset=entry.slot_offset,
                length=max(entry.value_bytes, 12),
                label=f"TIFF tag {entry.tag} ({label})",
                severity=severity,
            ))
    return found


def inspect(data: bytes) -> List[BinaryObservation]:
    """Identity-bearing tags across every directory, or ``[]`` when unparseable."""
    try:
        little, _ = _byte_order(data)
        directories = _walk(data, little)
    except BinaryParseError:
        return []
    found: List[BinaryObservation] = []
    for directory, _is_sub in directories:
        found.extend(_observe(directory))
    found.extend(_inspect_icc_payloads(data, directories))
    return found


def _inspect_icc_payloads(data: bytes, directories) -> List[BinaryObservation]:
    observations: List[BinaryObservation] = []
    for directory, _is_sub in directories:
        for entry in directory.entries:
            if entry.tag != ICC_PROFILE_TAG or entry.is_inline:
                continue
            payload = data[entry.raw_value:entry.raw_value + entry.value_bytes]
            for nested in icc.inspect(payload):
                observations.append(BinaryObservation(
                    kind=nested.kind,
                    offset=entry.raw_value + nested.offset,
                    length=nested.length,
                    label=nested.label,
                    value=nested.value,
                    severity=nested.severity,
                ))
    return observations


def inspect_exif_stream(data: bytes) -> List[BinaryObservation]:
    """Inspect the TIFF stream carried by a JPEG APP1 ``Exif\\0\\0`` segment."""
    return inspect(data)


# -- strip ----------------------------------------------------------------


def _entry_values(data: bytes, entry: _Entry, little: bool) -> List[int]:
    """Integer values of a SHORT/LONG entry, inline or out-of-line.

    Anything that is not a 2- or 4-byte integer type is not an offset or a
    byte count, so it contributes nothing and returns ``[]``.
    """
    size = _TYPE_SIZES.get(entry.field_type, 0)
    if size not in (2, 4) or entry.count == 0:
        return []
    order = "little" if little else "big"
    if entry.is_inline:
        raw = entry.raw_value.to_bytes(4, order)[: size * entry.count]
    else:
        raw = data[entry.raw_value:entry.raw_value + size * entry.count]
    if len(raw) < size * entry.count:
        return []
    return [
        int.from_bytes(raw[index * size:(index + 1) * size], order)
        for index in range(entry.count)
    ]


#: A TIFF may declare one strip per scanline; a 32 MB file can therefore
#: claim a million of them. Past this the file is refused rather than walked,
#: so no input turns a scrub into a hang.
MAX_PIXEL_EXTENTS = 1_000_000


def _structure_offsets(directories) -> List[int]:
    """Every offset a directory or an out-of-line value starts at.

    Used to bound a strip/tile extent whose byte-count tag is missing: the
    pixels run from their offset until the next structure we know about, or
    to the end of the file.
    """
    offsets: List[int] = []
    for directory, _is_sub in directories:
        offsets.append(directory.offset)
        for entry in directory.entries:
            if not entry.is_inline:
                offsets.append(entry.raw_value)
    return sorted(set(offsets))


def _pixel_extents(data: bytes, directories, little: bool) -> List[Tuple[int, int]]:
    """Byte ranges holding image data, from the offset/byte-count tag pairs.

    A malformed or absent byte-count tag does not make the pixels fair game:
    the extent then runs to the next known structure (or to the end of the
    file), which is deliberately generous.
    """
    known = _structure_offsets(directories)
    extents: List[Tuple[int, int]] = []
    for directory, _is_sub in directories:
        by_tag = {entry.tag: entry for entry in directory.entries}
        for offsets_tag, counts_tag in _PIXEL_TAG_PAIRS:
            entry = by_tag.get(offsets_tag)
            if entry is None:
                continue
            if len(extents) + entry.count > MAX_PIXEL_EXTENTS:
                raise BinaryParseError(f"more than {MAX_PIXEL_EXTENTS} pixel extents")
            starts = _entry_values(data, entry, little)
            counts_entry = by_tag.get(counts_tag)
            counts = _entry_values(data, counts_entry, little) if counts_entry is not None else []
            for index, start in enumerate(starts):
                if start <= 0 or start >= len(data):
                    continue
                if index < len(counts) and counts[index] > 0:
                    length = counts[index]
                else:
                    # The next known structure after `start`, by binary search:
                    # a linear scan of `known` per strip is quadratic, and a
                    # 32 MB TIFF can declare a million of them.
                    position = bisect_right(known, start)
                    following = known[position] if position < len(known) else len(data)
                    length = following - start
                if length > 0:
                    extents.append((start, min(length, len(data) - start)))
    return extents


def _protected_ranges(
    data: bytes, directories, orphaned: Set[int], little: bool
) -> List[Tuple[int, int]]:
    """Every byte range a strip must leave exactly as it found it.

    Retained directories, the out-of-line values of the entries they keep,
    and the pixel extents those directories point at.
    """
    ranges: List[Tuple[int, int]] = []
    retained = [(d, s) for d, s in directories if d.offset not in orphaned]
    for directory, _is_sub in retained:
        ranges.append((directory.offset, directory.end - directory.offset))
        for entry in directory.entries:
            if entry.tag not in _TAG_INFO and not entry.is_inline:
                ranges.append((entry.raw_value, entry.value_bytes))
    ranges.extend(_pixel_extents(data, retained, little))
    return [(start, length) for start, length in ranges if length > 0]


def _removal_ranges(
    data: bytes, directories, orphaned: Set[int], little: bool
) -> List[Tuple[int, int]]:
    """Every byte range a strip is about to zero outside the IFDs themselves."""
    ranges: List[Tuple[int, int]] = []
    for directory, _is_sub in directories:
        for entry in directory.entries:
            if entry.tag not in _TAG_INFO:
                continue
            if directory.offset not in orphaned and not entry.is_inline:
                ranges.append((entry.raw_value, entry.value_bytes))
            if entry.tag in SUB_IFD_TAGS and entry.is_inline:
                ranges.extend(_orphan_extent(data, entry.raw_value, little, set()))
    return [(start, length) for start, length in ranges if length > 0]


class _RangeIndex(NamedTuple):
    """Sorted, non-overlapping byte ranges, ready for binary search.

    ``starts`` and ``ends`` are parallel: merging once and searching lets
    `_intersects` skip the scan over every range that made a strip over a
    TIFF with hundreds of thousands of strips quadratic.
    """

    starts: List[int]
    ends: List[int]


def _merge_ranges(ranges: List[Tuple[int, int]]) -> _RangeIndex:
    """``[(start, length)]`` -> a `_RangeIndex` of merged ``[start, end)``."""
    starts: List[int] = []
    ends: List[int] = []
    for start, end in sorted((s, s + n) for s, n in ranges if n > 0):
        if ends and start <= ends[-1]:
            ends[-1] = max(ends[-1], end)
            continue
        starts.append(start)
        ends.append(end)
    return _RangeIndex(starts, ends)


def _intersects(candidate: Tuple[int, int], index: _RangeIndex) -> bool:
    """Does ``(start, length)`` touch any range in a `_merge_ranges` result?"""
    start, length = candidate
    end = start + length
    if end <= start or not index.starts:
        return False
    position = bisect_left(index.starts, end)
    return position > 0 and index.ends[position - 1] > start


def _outside(start: int, end: int, index: _RangeIndex):
    """The parts of ``[start, end)`` no range in ``index`` covers."""
    position = bisect_right(index.starts, start)
    if position and index.ends[position - 1] > start:
        position -= 1
    cursor = start
    while position < len(index.starts) and index.starts[position] < end:
        if index.starts[position] > cursor:
            yield cursor, min(index.starts[position], end)
        cursor = max(cursor, index.ends[position])
        if cursor >= end:
            return
        position += 1
    if cursor < end:
        yield cursor, end


def _verify_pixels(original: bytes, stripped: bytes, removals: _RangeIndex) -> None:
    """Re-parse the stripped bytes and prove the pixels are byte-identical.

    The strip walked the *original* directory table; this walks the one it
    actually wrote. Anything it cannot re-parse, or any pixel byte that
    moved, raises and the caller falls back to leaving the part alone.

    Bytes the strip deliberately zeroed are excluded. Without that, a strip
    extent with no ``StripByteCounts`` -- which runs to the next known
    structure, deliberately generously -- swallows a removed tag's value
    that happens to sit after it, and the verifier refuses a file that was
    scrubbed correctly. The overlap check in `strip` has already proved
    those ranges reach nothing the file keeps.
    """
    little, _fmt = _byte_order(stripped)
    directories = _walk(stripped, little)
    for start, length in _pixel_extents(stripped, directories, little):
        if stripped[start:start + length] == original[start:start + length]:
            continue
        for piece, piece_end in _outside(start, start + length, removals):
            if stripped[piece:piece_end] != original[piece:piece_end]:
                raise BinaryParseError(
                    f"pixel data at {piece}+{piece_end - piece} changed"
                )


def _zero(buffer: bytearray, start: int, length: int) -> None:
    if length <= 0 or start < 8 or start + length > len(buffer):
        return
    buffer[start:start + length] = b"\x00" * length


def _orphan_extent(data: bytes, offset: int, little: bool, seen: Set[int]) -> List[Tuple[int, int]]:
    """Byte ranges of a sub-IFD that is about to lose its only pointer."""
    if offset in seen or len(seen) > _MAX_IFDS:
        return []
    seen.add(offset)
    try:
        directory = _read_directory(data, offset, little)
    except BinaryParseError:
        return []
    ranges: List[Tuple[int, int]] = [(directory.offset, directory.end - directory.offset)]
    for entry in directory.entries:
        if not entry.is_inline:
            ranges.append((entry.raw_value, entry.value_bytes))
        if entry.tag in SUB_IFD_TAGS and entry.is_inline:
            ranges.extend(_orphan_extent(data, entry.raw_value, little, seen))
    return ranges


def _rewrite_directory(
    buffer: bytearray, data: bytes, directory: _Directory, little: bool
) -> List[str]:
    """Drop the removed tags from one IFD in place. Returns their labels."""
    keep = [e for e in directory.entries if e.tag not in _TAG_INFO]
    drop = [e for e in directory.entries if e.tag in _TAG_INFO]
    if not drop:
        return []

    order = "little" if little else "big"
    entries_start = directory.offset + 2
    for index, entry in enumerate(keep):
        slot = entries_start + index * 12
        buffer[slot:slot + 12] = data[entry.slot_offset:entry.slot_offset + 12]
    buffer[directory.offset:directory.offset + 2] = len(keep).to_bytes(2, order)

    new_pointer = entries_start + len(keep) * 12
    buffer[new_pointer:new_pointer + 4] = directory.next_offset.to_bytes(4, order)
    _zero(buffer, new_pointer + 4, directory.end - (new_pointer + 4))

    labels: List[str] = []
    for entry in drop:
        label = _TAG_INFO[entry.tag][0]
        labels.append(f"TIFF tag {entry.tag} ({label})")
        if not entry.is_inline:
            _zero(buffer, entry.raw_value, entry.value_bytes)
        if entry.tag in SUB_IFD_TAGS and entry.is_inline:
            for start, length in _orphan_extent(data, entry.raw_value, little, set()):
                _zero(buffer, start, length)
    return labels


def _scrub_icc_tags(
    buffer: bytearray, data: bytes, directory: _Directory, partial: List[str]
) -> List[str]:
    """Scrub each embedded ICC profile in place; note the ones that refuse."""
    removed: List[str] = []
    for entry in directory.entries:
        if entry.tag != ICC_PROFILE_TAG or entry.is_inline:
            continue
        start, length = entry.raw_value, entry.value_bytes
        result = icc.scrub(bytes(data[start:start + length]))
        if result.unsupported:
            partial.append(f"TIFF ICC profile not scrubbed ({result.unsupported})")
            continue
        if not result.changed:
            continue
        buffer[start:start + length] = result.data
        removed.extend(result.removed)
    return removed


def _orphaned_offsets(data: bytes, directories, little: bool) -> Set[int]:
    """Offsets of directories that lose their only pointer when the sub-IFD
    tags are removed. They are zero-filled wholesale, so they must not also
    be rewritten -- a rewrite copies surviving entries back out of the
    original bytes and would undo the zero-fill.
    """
    orphaned: Set[int] = set()
    for directory, _is_sub in directories:
        for entry in directory.entries:
            if entry.tag in SUB_IFD_TAGS and entry.is_inline:
                for start, _length in _orphan_extent(data, entry.raw_value, little, set()):
                    orphaned.add(start)
    return orphaned


def strip(data: bytes) -> StripResult:
    """Remove the identity tags in place; the file length never changes."""
    try:
        little, _fmt = _byte_order(data)
        directories = _walk(data, little)
        orphaned = _orphaned_offsets(data, directories, little)
        protected = _protected_ranges(data, directories, orphaned, little)
        removals = _removal_ranges(data, directories, orphaned, little)
    except BinaryParseError as exc:
        return StripResult.untouched(data, f"tiff: {exc}")

    merged_protected = _merge_ranges(protected)
    if any(_intersects(candidate, merged_protected) for candidate in removals):
        return StripResult.untouched(data, "tiff: removed value overlaps retained data")

    buffer = bytearray(data)
    removed: List[str] = []
    partial: List[str] = []
    try:
        for directory, _is_sub in directories:
            if directory.offset in orphaned:
                continue
            removed.extend(_scrub_icc_tags(buffer, data, directory, partial))
            removed.extend(_rewrite_directory(buffer, data, directory, little))
        for directory, _is_sub in directories:
            for entry in directory.entries:
                if entry.tag in SUB_IFD_TAGS and entry.is_inline:
                    for start, length in _orphan_extent(data, entry.raw_value, little, set()):
                        _zero(buffer, start, length)
    except (BinaryParseError, IndexError, ValueError, OverflowError) as exc:
        return StripResult.untouched(data, f"tiff: {exc}")

    if len(buffer) != len(data):  # pragma: no cover - defensive
        return StripResult.untouched(data, "tiff: in-place rewrite changed the length")
    try:
        _verify_pixels(data, bytes(buffer), _merge_ranges(removals))
    except (BinaryParseError, IndexError, ValueError, OverflowError) as exc:
        return StripResult.untouched(data, f"tiff: post-strip verification failed: {exc}")
    return StripResult(
        data=bytes(buffer), changed=bool(removed), removed=removed, partial=partial
    )


FORMAT = Format.TIFF
