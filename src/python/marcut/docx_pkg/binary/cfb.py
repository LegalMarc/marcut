"""Compound File Binary: the container an OLE embedding actually is.

``word/embeddings/oleObject1.bin`` is not a blob. It is a little file system
-- a header, a FAT, a mini-FAT, and a directory of named streams -- and the
streams inside it carry a second, older document's metadata that no DOCX
scrub has ever touched:

* ``\\x05SummaryInformation`` / ``\\x05DocumentSummaryInformation`` -- OLE
  property sets: author, last author, company, manager, title, template,
  total editing time, created/saved/printed timestamps, application name,
  and a user-defined section of custom properties;
* ``\\x01Ole10Native`` -- a packaged file, carrying the **original path on
  the author's machine** and the temp path it was staged through;
* ``\\x01CompObj`` -- the user type ("Microsoft Word 97-2003 Document") and
  the ProgID of the application that made it;
* ``Package`` -- a whole OPC package (a nested .docx/.xlsx/.pptx), handed
  back for the embeddings probe to re-enter;
* the **CLSID** on the root storage (and on any nested storage) -- the
  class id of the application that owns the embedding, a correlation id
  in its own right and, for the well-known classes, a software fingerprint.

**The strip never restructures the container.** Sectors, chains, directory
entries and stream sizes all stay exactly where they are; a string is
overwritten with spaces of the same byte length in the same code page, a
FILETIME with zeros. Rewriting the file system to reclaim the bytes would
mean rebuilding every chain in a format whose consumers are 30 years of
other people's code. So ``len(strip(data).data) == len(data)``, always, and
the result is re-parsed before it is returned (ADR 0003).

Every walk is bounded: sector count, directory entries, DIFAT chain length,
and the size of any single stream this module will materialize.
"""

from __future__ import annotations

import os
import struct
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from ._types import (
    BinaryObservation,
    BinaryParseError,
    Severity,
    StripResult,
    text_excerpt,
)

__all__ = [
    "CfbFile",
    "OLE_CLSID_CORRELATION_KIND",
    "WELL_KNOWN_CLSIDS",
    "clsid_text",
    "COMP_OBJ_STREAM",
    "MAGIC",
    "OLE10_NATIVE_STREAM",
    "PACKAGE_STREAM",
    "SUMMARY_STREAMS",
    "inspect",
    "is_cfb",
    "max_stream_bytes",
    "replace_stream",
    "strip",
]

MAGIC = bytes.fromhex("D0CF11E0A1B11AE1")

_MAXREGSECT = 0xFFFFFFFA
_DIFSECT = 0xFFFFFFFC
_FATSECT = 0xFFFFFFFD
_ENDOFCHAIN = 0xFFFFFFFE
_FREESECT = 0xFFFFFFFF

#: Largest number of sectors any single chain walk will follow.
MAX_CHAIN = 1 << 20
#: Largest number of directory entries read (the red-black tree is walked as
#: the flat list it is stored as).
MAX_DIRECTORY_ENTRIES = 4096
#: Largest DIFAT chain length.
MAX_DIFAT_SECTORS = 4096

SUMMARY_STREAMS = ("\x05summaryinformation", "\x05documentsummaryinformation")
OLE10_NATIVE_STREAM = "\x01ole10native"
COMP_OBJ_STREAM = "\x01compobj"
PACKAGE_STREAM = "package"

_ENTRY_SIZE = 128
#: Offset of the 16-byte CLSID inside a 128-byte directory entry.
_CLSID_OFFSET = 80
_NOSTREAM = 0xFFFFFFFF
_NULL_CLSID = b"\x00" * 16

#: The inventory's ``correlation_ids`` kind for a storage CLSID. Carried on
#: the observation itself (``kind="correlation:<this>"``) so the probe that
#: routes it never has to guess which binary module it came from.
OLE_CLSID_CORRELATION_KIND = "ole_clsid"

#: Class ids that name an application rather than a person. Reported as
#: software evidence *in addition to* the correlation id; a CLSID not in
#: this table is still a correlation id, just one with no name attached.
WELL_KNOWN_CLSIDS: Dict[str, str] = {
    "{00020906-0000-0000-C000-000000000046}": "Microsoft Word 97-2003 Document (Word.Document.8)",
    "{F4754C9B-64F5-4B40-8AF4-679732AC0607}": "Microsoft Word Document (Word.Document.12)",
    "{00020820-0000-0000-C000-000000000046}": "Microsoft Excel 97-2003 Worksheet (Excel.Sheet.8)",
    "{00020830-0000-0000-C000-000000000046}": "Microsoft Excel Worksheet (Excel.Sheet.12)",
    "{00020832-0000-0000-C000-000000000046}": "Microsoft Excel Macro-Enabled Worksheet (Excel.SheetMacroEnabled.12)",
    "{00020821-0000-0000-C000-000000000046}": "Microsoft Excel 97-2003 Chart (Excel.Chart.8)",
    "{64818D10-4F9B-11CF-86EA-00AA00B929E8}": "Microsoft PowerPoint 97-2003 Presentation (PowerPoint.Show.8)",
    "{CF4F55F4-8F87-4D47-80BB-5808164BB3F8}": "Microsoft PowerPoint Presentation (PowerPoint.Show.12)",
    "{0003000C-0000-0000-C000-000000000046}": "OLE Package (Packager)",
    "{0003000A-0000-0000-C000-000000000046}": "Windows Paintbrush Picture (PBrush)",
    "{0002CE02-0000-0000-C000-000000000046}": "Microsoft Equation 3.0 (Equation.3)",
    "{00021A14-0000-0000-C000-000000000046}": "Microsoft Visio Drawing (Visio.Drawing.11)",
    "{B801CA65-A1FC-11D0-85AD-444553540000}": "Adobe Acrobat Document (AcroExch.Document)",
    "{00020D0B-0000-0000-C000-000000000046}": "Microsoft Outlook Message (Outlook Message Attachment)",
}


def clsid_text(raw: bytes) -> str:
    """``{XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX}`` for a 16-byte GUID.

    The first three fields are little-endian on disk; the last eight bytes
    are written as they are.
    """
    if len(raw) != 16:
        raise BinaryParseError("a CLSID is 16 bytes")
    d1, d2, d3 = struct.unpack_from("<IHH", raw, 0)
    tail = raw[8:].hex().upper()
    return f"{{{d1:08X}-{d2:04X}-{d3:04X}-{tail[:4]}-{tail[4:]}}}"
_MINI_SECTOR_SIZE_DEFAULT = 64

#: Default bound on a single stream this module will materialize, shared
#: with the nested-package recursion (``MARCUT_NESTED_PACKAGE_MAX_BYTES``).
DEFAULT_MAX_STREAM_BYTES = 32 * 1024 * 1024


def max_stream_bytes() -> int:
    """The per-stream byte budget, from ``MARCUT_NESTED_PACKAGE_MAX_BYTES``."""
    try:
        value = int(os.environ.get("MARCUT_NESTED_PACKAGE_MAX_BYTES", ""))
    except (TypeError, ValueError):
        return DEFAULT_MAX_STREAM_BYTES
    return max(0, value) or DEFAULT_MAX_STREAM_BYTES


def is_cfb(data: bytes) -> bool:
    return data[:8] == MAGIC


# -- property-set vocabulary ----------------------------------------------

_VT_I2, _VT_I4, _VT_LPSTR, _VT_LPWSTR, _VT_FILETIME = 0x02, 0x03, 0x1E, 0x1F, 0x40

#: ``PID -> (label, category hint)`` for ``\x05SummaryInformation``.
_SUMMARY_PIDS: Dict[int, Tuple[str, str]] = {
    2: ("Title", "content"),
    3: ("Subject", "content"),
    4: ("Author", "identity"),
    5: ("Keywords", "content"),
    6: ("Comments", "content"),
    7: ("Template", "path"),
    8: ("Last author", "identity"),
    9: ("Revision number", "correlation"),
    10: ("Total editing time", "timestamp"),
    11: ("Last printed", "timestamp"),
    12: ("Created", "timestamp"),
    13: ("Last saved", "timestamp"),
    18: ("Application name", "software"),
}

#: ``PID -> (label, category hint)`` for ``\x05DocumentSummaryInformation``.
_DOCSUMMARY_PIDS: Dict[int, Tuple[str, str]] = {
    14: ("Manager", "identity"),
    15: ("Company", "identity"),
}

_CODEPAGE_PID = 1
#: Code page 1200: the section's ``VT_LPSTR`` values are UTF-16LE, not ANSI.
_CODEPAGE_UTF16 = 0x04B0


@dataclass(frozen=True)
class _Patch:
    """One same-length overwrite inside a stream, or -- with ``stream``
    ``None`` -- at an absolute offset inside a directory entry."""

    stream: Optional[str]
    offset: int
    data: bytes
    label: str


@dataclass
class DirectoryEntry:
    index: int
    name: str
    object_type: int
    start_sector: int
    size: int
    #: Absolute offset of this 128-byte entry in the file, so a same-length
    #: overwrite of a field inside it (the CLSID) needs no chain mapping.
    offset: int = 0
    #: The 16 raw CLSID bytes (all zero when the entry carries none).
    clsid: bytes = _NULL_CLSID
    #: Red-black tree links: left/right siblings and, for a storage, the
    #: root of its children. ``_NOSTREAM`` when absent.
    left: int = _NOSTREAM
    right: int = _NOSTREAM
    child: int = _NOSTREAM

    @property
    def key(self) -> str:
        return self.name.lower()

    @property
    def is_stream(self) -> bool:
        return self.object_type == 2

    @property
    def is_storage(self) -> bool:
        return self.object_type in (1, 5)

    @property
    def is_root(self) -> bool:
        return self.object_type == 5

    @property
    def has_clsid(self) -> bool:
        return self.clsid != _NULL_CLSID


class CfbFile:
    """A parsed Compound File. Read-only; every offset bounds-checked."""

    def __init__(self, data: bytes):
        if not is_cfb(data):
            raise BinaryParseError("not a Compound File signature")
        if len(data) < 512:
            raise BinaryParseError("Compound File shorter than its header")
        self.data = data
        (
            sector_shift,
            mini_sector_shift,
            self._directory_sector_count,
            self._fat_sector_count,
            self._first_directory,
            self._mini_cutoff,
            self._first_minifat,
            self._minifat_count,
            self._first_difat,
            self._difat_count,
        ) = self._header_fields()
        self.sector_size = 1 << sector_shift
        self.mini_sector_size = 1 << mini_sector_shift
        if self.sector_size not in (512, 4096):
            raise BinaryParseError(f"unsupported sector size {self.sector_size}")
        if self.mini_sector_size != _MINI_SECTOR_SIZE_DEFAULT:
            raise BinaryParseError(f"unsupported mini sector size {self.mini_sector_size}")
        self.sector_count = max(0, (len(data) - 512) // self.sector_size)
        self._fat = self._read_fat()
        self._minifat = self._read_minifat()
        self.entries = self._read_directory()
        self._by_key: Dict[str, DirectoryEntry] = {}
        for entry in self.entries:
            if entry.is_stream:
                self._by_key.setdefault(entry.key, entry)
        self.root = next((e for e in self.entries if e.is_root), None)
        if self.root is None:
            raise BinaryParseError("Compound File has no root storage entry")

    # -- header / chains --------------------------------------------------

    def _header_fields(self):
        sector_shift, mini_sector_shift = struct.unpack_from("<HH", self.data, 30)
        directory_sectors, fat_sectors, first_directory = struct.unpack_from(
            "<III", self.data, 40
        )
        mini_cutoff, first_minifat, minifat_count, first_difat, difat_count = (
            struct.unpack_from("<IIIII", self.data, 56)
        )
        return (
            sector_shift, mini_sector_shift, directory_sectors, fat_sectors,
            first_directory, mini_cutoff, first_minifat, minifat_count,
            first_difat, difat_count,
        )

    def _sector_offset(self, sector: int) -> int:
        if sector < 0 or sector >= self.sector_count:
            raise BinaryParseError(f"sector {sector} outside the file")
        offset = 512 + sector * self.sector_size
        if offset + self.sector_size > len(self.data):
            raise BinaryParseError(f"sector {sector} runs past the end")
        return offset

    def _sector(self, sector: int) -> bytes:
        offset = self._sector_offset(sector)
        return self.data[offset:offset + self.sector_size]

    def _difat(self) -> List[int]:
        entries = list(struct.unpack_from("<109I", self.data, 76))
        sector = self._first_difat
        seen = set()
        per_sector = self.sector_size // 4
        while sector not in (_ENDOFCHAIN, _FREESECT) and sector <= _MAXREGSECT:
            if sector in seen or len(seen) >= MAX_DIFAT_SECTORS:
                raise BinaryParseError("DIFAT chain loops or exceeds its bound")
            seen.add(sector)
            block = self._sector(sector)
            values = struct.unpack_from(f"<{per_sector}I", block, 0)
            entries.extend(values[:-1])
            sector = values[-1]
        return [s for s in entries if s <= _MAXREGSECT]

    def _read_fat(self) -> List[int]:
        fat: List[int] = []
        per_sector = self.sector_size // 4
        difat = self._difat()
        if len(difat) > MAX_DIFAT_SECTORS:
            raise BinaryParseError("more FAT sectors than the bound allows")
        for sector in difat:
            fat.extend(struct.unpack_from(f"<{per_sector}I", self._sector(sector), 0))
        return fat

    def _read_minifat(self) -> List[int]:
        if self._first_minifat > _MAXREGSECT:
            return []
        per_sector = self.sector_size // 4
        minifat: List[int] = []
        for sector in self._chain(self._first_minifat):
            minifat.extend(struct.unpack_from(f"<{per_sector}I", self._sector(sector), 0))
        return minifat

    def _chain(self, start: int, *, table: Optional[Sequence[int]] = None) -> List[int]:
        """Every sector in a chain, cycle-guarded and bounded."""
        table = self._fat if table is None else table
        chain: List[int] = []
        sector = start
        seen = set()
        while sector <= _MAXREGSECT:
            if sector in seen:
                raise BinaryParseError(f"sector chain loops at {sector}")
            if len(chain) >= MAX_CHAIN:
                raise BinaryParseError("sector chain exceeds its bound")
            seen.add(sector)
            chain.append(sector)
            if sector >= len(table):
                raise BinaryParseError(f"sector {sector} outside the allocation table")
            sector = table[sector]
        if sector not in (_ENDOFCHAIN, _FREESECT, _DIFSECT, _FATSECT):
            raise BinaryParseError(f"chain ends with reserved value {sector:#x}")
        return chain

    # -- directory --------------------------------------------------------

    def _read_directory(self) -> List[DirectoryEntry]:
        entries: List[DirectoryEntry] = []
        #: Every slot, unused ones included, so the tree's indices (which
        #: count unused slots) resolve; ``entries`` keeps only the used ones.
        self._slots: List[Optional[DirectoryEntry]] = []
        for sector in self._chain(self._first_directory):
            block = self._sector(sector)
            base = self._sector_offset(sector)
            for offset in range(0, len(block), _ENTRY_SIZE):
                if len(self._slots) >= MAX_DIRECTORY_ENTRIES:
                    raise BinaryParseError("more directory entries than the bound allows")
                raw = block[offset:offset + _ENTRY_SIZE]
                if len(raw) < _ENTRY_SIZE:
                    break
                entry = self._parse_entry(len(self._slots), raw, base + offset)
                self._slots.append(entry)
                if entry is not None:
                    entries.append(entry)
        if not entries:
            raise BinaryParseError("Compound File directory is empty")
        return entries

    def _parse_entry(self, index: int, raw: bytes, offset: int = 0) -> Optional[DirectoryEntry]:
        name_length = struct.unpack_from("<H", raw, 64)[0]
        object_type = raw[66]
        if object_type == 0:
            return None
        if name_length > 64 or name_length % 2:
            raise BinaryParseError(f"directory entry {index} declares name length {name_length}")
        name = raw[:max(0, name_length - 2)].decode("utf-16-le", "replace")
        left, right, child = struct.unpack_from("<III", raw, 68)
        start_sector, size_low, size_high = struct.unpack_from("<III", raw, 116)
        size = size_low | (size_high << 32) if self.sector_size != 512 else size_low
        return DirectoryEntry(
            index=index,
            name=name,
            object_type=object_type,
            start_sector=start_sector,
            size=size,
            offset=offset,
            clsid=bytes(raw[_CLSID_OFFSET:_CLSID_OFFSET + 16]),
            left=left,
            right=right,
            child=child,
        )

    def parent_of(self) -> Dict[int, int]:
        """``{entry index -> parent storage index}`` from the directory tree.

        Each storage's ``child`` names the root of a red-black tree of its
        children linked by ``left``/``right``. Walked with a visited set and
        the directory bound, so a cycle or an index outside the directory
        raises rather than loops -- and the caller treats that as "cannot
        say which storage owns this stream" (ADR 0003).
        """
        parents: Dict[int, int] = {}
        visited = set()
        if self.root is None:
            return parents
        visited.add(self.root.index)
        # One explicit stack of (node, parent) for siblings *and* children:
        # a storage nested 4,000 deep is within MAX_DIRECTORY_ENTRIES and
        # must not turn into Python recursion (ADR 0003, hostile input).
        stack: List[Tuple[int, int]] = [(self.root.child, self.root.index)]
        while stack:
            current, parent = stack.pop()
            if current == _NOSTREAM:
                continue
            if current < 0 or current >= len(self._slots) or self._slots[current] is None:
                raise BinaryParseError(f"directory tree names slot {current}, which does not exist")
            if current in visited:
                raise BinaryParseError(f"directory tree revisits slot {current}")
            visited.add(current)
            entry = self._slots[current]
            parents[current] = parent
            stack.append((entry.left, parent))
            stack.append((entry.right, parent))
            if entry.is_storage:
                stack.append((entry.child, current))
        return parents

    # -- streams ----------------------------------------------------------

    @property
    def stream_names(self) -> List[str]:
        return [entry.name for entry in self.entries if entry.is_stream]

    def entry(self, name: str) -> Optional[DirectoryEntry]:
        return self._by_key.get(name.lower())

    def has_stream(self, name: str) -> bool:
        return self.entry(name) is not None

    def _segments(self, entry: DirectoryEntry) -> List[Tuple[int, int]]:
        """``[(file offset, length)]`` holding this stream's bytes, in order."""
        budget = max_stream_bytes()
        if entry.size > budget:
            raise BinaryParseError(f"stream '{entry.name}' exceeds the {budget}-byte budget")
        if entry.size == 0:
            return []
        if entry.is_root or entry.size >= self._mini_cutoff:
            return self._trim(
                [(self._sector_offset(s), self.sector_size) for s in self._chain(entry.start_sector)],
                entry.size,
            )
        mini_segments = self._mini_stream_segments()
        chain = self._chain(entry.start_sector, table=self._minifat)
        segments: List[Tuple[int, int]] = []
        for mini_sector in chain:
            start = mini_sector * self.mini_sector_size
            segments.extend(_map_range(mini_segments, start, self.mini_sector_size))
        return self._trim(segments, entry.size)

    def _mini_stream_segments(self) -> List[Tuple[int, int]]:
        root = self.root
        if root is None or root.size == 0:  # pragma: no cover - guarded in __init__
            raise BinaryParseError("mini stream requested but the root storage is empty")
        return self._trim(
            [(self._sector_offset(s), self.sector_size) for s in self._chain(root.start_sector)],
            root.size,
        )

    @staticmethod
    def _trim(segments: List[Tuple[int, int]], size: int) -> List[Tuple[int, int]]:
        trimmed: List[Tuple[int, int]] = []
        remaining = size
        for offset, length in segments:
            if remaining <= 0:
                break
            take = min(length, remaining)
            trimmed.append((offset, take))
            remaining -= take
        if remaining > 0:
            raise BinaryParseError("stream chain is shorter than its declared size")
        return trimmed

    def segments_of(self, name: str) -> List[Tuple[int, int]]:
        entry = self.entry(name)
        if entry is None:
            raise BinaryParseError(f"no stream named {name!r}")
        return self._segments(entry)

    def read_stream(self, name: str) -> bytes:
        """The bytes of one stream, gathered from its (possibly split) sectors."""
        return b"".join(
            self.data[offset:offset + length] for offset, length in self.segments_of(name)
        )


def _map_range(
    segments: Sequence[Tuple[int, int]], start: int, length: int
) -> List[Tuple[int, int]]:
    """Map ``[start, start+length)`` of a segmented stream onto file segments."""
    mapped: List[Tuple[int, int]] = []
    position = 0
    remaining = length
    for offset, seg_length in segments:
        if remaining <= 0:
            break
        seg_end = position + seg_length
        if start < seg_end:
            within = max(0, start - position)
            take = min(seg_length - within, remaining)
            if take > 0:
                mapped.append((offset + within, take))
                remaining -= take
                start += take
        position = seg_end
    if remaining > 0:
        raise BinaryParseError("range runs past the end of the stream")
    return mapped


# -- property sets --------------------------------------------------------


def _decode(raw: bytes, code_page: int) -> str:
    encoding = "utf-16-le" if code_page == _CODEPAGE_UTF16 else _ansi_encoding(code_page)
    return raw.decode(encoding, "replace").rstrip("\x00").strip()


def _ansi_encoding(code_page: int) -> str:
    known = {1252: "cp1252", 1251: "cp1251", 1250: "cp1250", 932: "cp932", 65001: "utf-8"}
    return known.get(code_page, "cp1252")


def _property_set_sections(stream: bytes) -> List[Tuple[int, int]]:
    """``[(fmtid marker, section offset)]`` from the property-set header."""
    if len(stream) < 28:
        raise BinaryParseError("property-set stream shorter than its header")
    byte_order, _version, _os_version = struct.unpack_from("<HHI", stream, 0)
    if byte_order != 0xFFFE:
        raise BinaryParseError(f"property set byte order {byte_order:#x}")
    count = struct.unpack_from("<I", stream, 24)[0]
    if count > 8:
        raise BinaryParseError(f"property set declares {count} sections")
    sections: List[Tuple[int, int]] = []
    for index in range(count):
        base = 28 + index * 20
        if base + 20 > len(stream):
            raise BinaryParseError("property-set section table runs past the stream")
        offset = struct.unpack_from("<I", stream, base + 16)[0]
        if offset + 8 > len(stream):
            raise BinaryParseError("property-set section offset runs past the stream")
        sections.append((index, offset))
    return sections


def _section_properties(stream: bytes, section_offset: int) -> List[Tuple[int, int]]:
    """``[(pid, absolute value offset)]`` for one section."""
    _size, count = struct.unpack_from("<II", stream, section_offset)
    if count > 4096:
        raise BinaryParseError(f"property-set section declares {count} properties")
    properties: List[Tuple[int, int]] = []
    for index in range(count):
        base = section_offset + 8 + index * 8
        if base + 8 > len(stream):
            raise BinaryParseError("property table runs past the stream")
        pid, offset = struct.unpack_from("<II", stream, base)
        absolute = section_offset + offset
        if absolute + 4 > len(stream):
            raise BinaryParseError("property value runs past the stream")
        properties.append((pid, absolute))
    return properties


def _property_value(stream: bytes, offset: int, code_page: int):
    """``(type, value, payload offset, payload length)`` for one property."""
    value_type = struct.unpack_from("<I", stream, offset)[0]
    if value_type in (_VT_LPSTR, _VT_LPWSTR):
        length = struct.unpack_from("<I", stream, offset + 4)[0]
        byte_length = length * (2 if value_type == _VT_LPWSTR else 1)
        start = offset + 8
        if byte_length > len(stream) or start + byte_length > len(stream):
            raise BinaryParseError("property string runs past the stream")
        raw = stream[start:start + byte_length]
        text = _decode(raw, _CODEPAGE_UTF16 if value_type == _VT_LPWSTR else code_page)
        return value_type, text, start, byte_length
    if value_type == _VT_FILETIME:
        if offset + 12 > len(stream):
            raise BinaryParseError("property FILETIME runs past the stream")
        raw = struct.unpack_from("<Q", stream, offset + 4)[0]
        return value_type, raw, offset + 4, 8
    if value_type in (_VT_I2, _VT_I4):
        width = 2 if value_type == _VT_I2 else 4
        if offset + 4 + width > len(stream):
            raise BinaryParseError("property integer runs past the stream")
        raw = struct.unpack_from("<H" if width == 2 else "<I", stream, offset + 4)[0]
        return value_type, raw, offset + 4, width
    return value_type, None, offset + 4, 0


def _blank(value_type: int, length: int, code_page: int = 1252) -> bytes:
    """The same-length replacement for a scrubbed value.

    ``VT_LPSTR`` is only ANSI when the section says so: under code page
    1200 its bytes are UTF-16LE, and filling them with 0x20 bytes spells
    a run of U+2020 daggers rather than spaces (F9) -- a value a reader
    still sees and ``inspect`` still reports. The encoding follows the
    section's code page, and the byte length never changes.
    """
    wide = value_type == _VT_LPWSTR or (
        value_type == _VT_LPSTR and code_page == _CODEPAGE_UTF16
    )
    if wide:
        # Spaces, then the two-byte terminator the string had.
        blank = (" " * max(0, length // 2 - 1)).encode("utf-16-le") + b"\x00\x00"
        if len(blank) > length:  # pragma: no cover - only for a 1-byte value
            return blank[:length]
        return blank + b"\x00" * (length - len(blank))
    if value_type == _VT_LPSTR:
        return b"\x20" * max(0, length - 1) + b"\x00"
    return b"\x00" * length


def _filetime_text(raw: int) -> Optional[str]:
    """A FILETIME as an ISO-ish string, or ``None`` when it is unset."""
    if not raw:
        return None
    seconds = raw / 10_000_000 - 11_644_473_600
    if not -12_000_000_000 < seconds < 12_000_000_000:
        return str(raw)
    import datetime

    try:
        return datetime.datetime.fromtimestamp(
            seconds, datetime.timezone.utc
        ).isoformat().replace("+00:00", "Z")
    except (OverflowError, OSError, ValueError):  # pragma: no cover - defensive
        return str(raw)


def _inspect_property_set(
    name: str, stream: bytes
) -> Tuple[List[BinaryObservation], List[_Patch]]:
    """Observations and same-length patches for one property-set stream."""
    labels = _SUMMARY_PIDS if name.lower() == SUMMARY_STREAMS[0] else _DOCSUMMARY_PIDS
    observations: List[BinaryObservation] = []
    patches: List[_Patch] = []
    for section_index, section_offset in _property_set_sections(stream):
        properties = _section_properties(stream, section_offset)
        code_page = 1252
        for pid, offset in properties:
            if pid == _CODEPAGE_PID:
                _type, value, _start, _length = _property_value(stream, offset, code_page)
                if isinstance(value, int) and value:
                    code_page = value if value != 0xFFFF else 1252
        user_defined = section_index > 0
        for pid, offset in properties:
            if pid in (0, _CODEPAGE_PID):
                continue
            label, hint = labels.get(pid, (f"property {pid}", "content"))
            if user_defined:
                label, hint = f"custom property {pid}", "content"
            value_type, value, start, length = _property_value(stream, offset, code_page)
            if value_type in (_VT_LPSTR, _VT_LPWSTR):
                if not value:
                    continue
                observations.append(BinaryObservation(
                    kind=_KIND_BY_HINT.get(hint, "metadata"),
                    offset=start,
                    length=length,
                    label=f"OLE {name.lstrip(chr(5))} {label}",
                    value=text_excerpt(str(value).encode("utf-8", "replace")),
                    severity=Severity.HIGH if hint == "identity" else Severity.MEDIUM,
                ))
                patches.append(
                    _Patch(name, start, _blank(value_type, length, code_page), label)
                )
            elif value_type == _VT_FILETIME:
                text = _filetime_text(value)
                if text is None:
                    continue
                observations.append(BinaryObservation(
                    kind="timestamp",
                    offset=start,
                    length=length,
                    label=f"OLE {name.lstrip(chr(5))} {label}",
                    value=text,
                    severity=Severity.MEDIUM,
                ))
                patches.append(_Patch(name, start, b"\x00" * length, label))
    return observations, patches


#: Property-set category hint -> observation kind.
_KIND_BY_HINT = {
    "identity": "identity",
    "timestamp": "timestamp",
    "path": "path",
    "software": "software",
    # A property-set correlation names its inventory kind after the colon,
    # like the storage CLSID (``correlation:ole_clsid``), so the probe that
    # routes it never guesses.
    "correlation": "correlation:ole_revision_number",
    "content": "metadata",
}


# -- Ole10Native / CompObj ------------------------------------------------


def _is_blank(raw: bytes) -> bool:
    """Already-scrubbed values read back as spaces, not as nothing.

    An in-place strip preserves length, so a scrubbed path is a run of
    spaces. Treating that as a finding would make ``inspect`` report the
    same surface for ever and defeat the "nothing left to strip" test every
    other format in this package passes.
    """
    return not raw.strip(b"\x20\x00")


def _cstring(stream: bytes, offset: int) -> Tuple[bytes, int]:
    end = stream.find(b"\x00", offset)
    if end < 0:
        raise BinaryParseError("unterminated string in Ole10Native")
    return stream[offset:end], end + 1


def _inspect_ole10native(
    stream: bytes,
) -> Tuple[List[BinaryObservation], List[_Patch]]:
    """The label, the original path and the temp path of a packaged file."""
    if len(stream) < 8:
        raise BinaryParseError("Ole10Native stream shorter than its header")
    observations: List[BinaryObservation] = []
    patches: List[_Patch] = []
    offset = 6  # NativeDataSize (4) + Flags (2)
    for label, severity in (
        ("packaged file label", Severity.MEDIUM),
        ("original file path", Severity.HIGH),
    ):
        raw, offset = _cstring(stream, offset)
        if raw and not _is_blank(raw):
            observations.append(BinaryObservation(
                kind="path" if "path" in label else "metadata",
                offset=offset - len(raw) - 1,
                length=len(raw),
                label=f"OLE Ole10Native {label}",
                value=text_excerpt(raw),
                severity=severity,
            ))
            patches.append(
                _Patch(OLE10_NATIVE_STREAM, offset - len(raw) - 1, b"\x20" * len(raw), label)
            )
    if offset + 8 > len(stream):
        raise BinaryParseError("Ole10Native truncated before its temp path")
    offset += 4  # Flags2 (2) + Unknown (2)
    temp_length = struct.unpack_from("<I", stream, offset)[0]
    offset += 4
    if temp_length > len(stream) or offset + temp_length > len(stream):
        raise BinaryParseError("Ole10Native temp path runs past the stream")
    temp_path = stream[offset:offset + temp_length].rstrip(b"\x00")
    if temp_path and not _is_blank(temp_path):
        observations.append(BinaryObservation(
            kind="path",
            offset=offset,
            length=len(temp_path),
            label="OLE Ole10Native temporary path",
            value=text_excerpt(temp_path),
            severity=Severity.HIGH,
        ))
        patches.append(
            _Patch(OLE10_NATIVE_STREAM, offset, b"\x20" * len(temp_path), "temporary path")
        )
    return observations, patches


def _length_prefixed(stream: bytes, offset: int) -> Tuple[bytes, int, int]:
    """``(value, value offset, next offset)`` for a length-prefixed ANSI string."""
    if offset + 4 > len(stream):
        raise BinaryParseError("CompObj truncated before a string length")
    length = struct.unpack_from("<I", stream, offset)[0]
    if length > len(stream) or offset + 4 + length > len(stream):
        raise BinaryParseError("CompObj string runs past the stream")
    return stream[offset + 4:offset + 4 + length], offset + 4, offset + 4 + length


def _inspect_compobj(stream: bytes) -> Tuple[List[BinaryObservation], List[_Patch]]:
    """The user type and the ProgID of an embedded object.

    Only the **user type** is scrubbed. The ProgID is what tells Word which
    application can open this embedding; blanking it would break activation
    for a string that names an application class, not a person. It is
    reported so a reader can see it, and ``clean_ole_objects`` is the
    setting that removes the object outright.
    """
    if len(stream) < 28:
        raise BinaryParseError("CompObj stream shorter than its header")
    observations: List[BinaryObservation] = []
    patches: List[_Patch] = []
    user_type, value_offset, offset = _length_prefixed(stream, 28)
    cleaned = user_type.rstrip(b"\x00")
    if cleaned and not _is_blank(cleaned):
        observations.append(BinaryObservation(
            kind="software",
            offset=value_offset,
            length=len(cleaned),
            label="OLE CompObj user type",
            value=text_excerpt(cleaned),
            severity=Severity.LOW,
        ))
        patches.append(
            _Patch(COMP_OBJ_STREAM, value_offset, b"\x20" * len(cleaned), "user type")
        )
    # AnsiClipboardFormat, then the ProgID.
    if offset + 4 <= len(stream):
        marker = struct.unpack_from("<I", stream, offset)[0]
        if marker in (0xFFFFFFFF, 0xFFFFFFFE):
            offset += 8
        else:
            offset += 4 + marker
        if offset + 4 <= len(stream):
            try:
                prog_id, prog_offset, _next = _length_prefixed(stream, offset)
            except BinaryParseError:
                prog_id, prog_offset = b"", offset
            cleaned_id = prog_id.rstrip(b"\x00")
            if cleaned_id:
                observations.append(BinaryObservation(
                    kind="software",
                    offset=prog_offset,
                    length=len(cleaned_id),
                    label="OLE CompObj ProgID (kept: it is how Word opens the object)",
                    value=text_excerpt(cleaned_id),
                    severity=Severity.LOW,
                ))
    return observations, patches


# -- facade ---------------------------------------------------------------


def _clsid_observations(cfb: CfbFile) -> List[BinaryObservation]:
    """One correlation observation per storage that carries a CLSID, plus a
    software observation when the class is a known application."""
    found: List[BinaryObservation] = []
    for entry in cfb.entries:
        if not entry.is_storage or not entry.has_clsid:
            continue
        text = clsid_text(entry.clsid)
        where = "root storage" if entry.is_root else f"storage '{entry.name}'"
        found.append(BinaryObservation(
            kind=f"correlation:{OLE_CLSID_CORRELATION_KIND}",
            offset=entry.offset + _CLSID_OFFSET,
            length=16,
            label=f"OLE {where} CLSID",
            value=text,
            severity=Severity.LOW,
        ))
        known = WELL_KNOWN_CLSIDS.get(text)
        if known:
            found.append(BinaryObservation(
                kind="software",
                offset=entry.offset + _CLSID_OFFSET,
                length=16,
                label=f"OLE class (from the {where} CLSID)",
                value=known,
                severity=Severity.LOW,
            ))
    return found


def _clsid_patches(
    cfb: CfbFile, blanked_compobj_indices: List[int]
) -> Tuple[List[BinaryObservation], List[_Patch]]:
    """Zero the CLSID of every storage whose ``CompObj`` user type was just
    blanked -- the same storages the strip already declares itself the
    editor of -- and nothing else. A storage whose ``CompObj`` we did not
    touch keeps its class id, because that id is how a reader opens the
    object and this module never breaks activation for a string that
    names an application rather than a person (see ``_inspect_compobj``).

    If the directory tree cannot be walked, no CLSID is zeroed and the
    reason is reported as ``unsupported`` so it reaches ``partial``.
    """
    if not blanked_compobj_indices:
        return [], []
    if not any(entry.is_storage and entry.has_clsid for entry in cfb.entries):
        # Nothing to zero, so nothing to keep: no tree walk, no note.
        return [], []
    try:
        parents = cfb.parent_of()
    except BinaryParseError as exc:
        return [BinaryObservation(
            kind="unsupported",
            offset=0,
            length=0,
            label="OLE storage CLSID kept: the directory tree could not be walked",
            value=str(exc),
            severity=Severity.LOW,
        )], []
    patches: List[_Patch] = []
    done = set()
    for index in blanked_compobj_indices:
        parent = parents.get(index)
        if parent is None:
            return [BinaryObservation(
                kind="unsupported",
                offset=0,
                length=0,
                label="OLE storage CLSID kept: the CompObj stream is not in the directory tree",
                severity=Severity.LOW,
            )], []
        storage = cfb._slots[parent]
        if storage is None or not storage.has_clsid or parent in done:
            continue
        done.add(parent)
        where = "root storage" if storage.is_root else f"storage '{storage.name}'"
        patches.append(_Patch(
            None, storage.offset + _CLSID_OFFSET, _NULL_CLSID, f"{where} CLSID"
        ))
    return [], patches


def _collect(
    cfb: CfbFile, *, for_strip: bool = False
) -> Tuple[List[BinaryObservation], List[_Patch]]:
    """Everything the streams and the directory carry, and the patches that
    would remove it. ``for_strip`` decides whether the CLSID-zeroing plan
    (and its directory-tree walk) runs: ``inspect`` never needs it, and a
    "CLSID kept" note is a statement about a scrub, not about metadata
    found, so it must not reach a read-only inventory."""
    observations: List[BinaryObservation] = list(_clsid_observations(cfb))
    patches: List[_Patch] = []
    blanked_compobj: List[int] = []
    for entry in cfb.entries:
        if not entry.is_stream:
            continue
        key = entry.key
        try:
            if key in SUMMARY_STREAMS:
                found, edits = _inspect_property_set(entry.name, cfb.read_stream(entry.name))
            elif key == OLE10_NATIVE_STREAM:
                found, edits = _inspect_ole10native(cfb.read_stream(entry.name))
            elif key == COMP_OBJ_STREAM:
                found, edits = _inspect_compobj(cfb.read_stream(entry.name))
                if edits and for_strip:
                    blanked_compobj.append(entry.index)
            elif key == PACKAGE_STREAM:
                found, edits = ([BinaryObservation(
                    kind="nested_package",
                    offset=0,
                    length=entry.size,
                    label="OLE Package stream (an embedded Office package)",
                    severity=Severity.HIGH,
                )], [])
            else:
                continue
        except BinaryParseError as exc:
            found = [BinaryObservation(
                kind="unsupported",
                offset=0,
                length=entry.size,
                label=f"OLE stream '{entry.name}' could not be parsed",
                value=str(exc),
                severity=Severity.MEDIUM,
            )]
            edits = []
        # Patches carry stream-relative offsets; re-key them to this entry.
        observations.extend(found)
        patches.extend(_Patch(entry.name, p.offset, p.data, p.label) for p in edits)
    if for_strip:
        clsid_notes, clsid_patches = _clsid_patches(cfb, blanked_compobj)
        observations.extend(clsid_notes)
        patches.extend(clsid_patches)
    return observations, patches


def inspect(data: bytes) -> List[BinaryObservation]:
    """Property-set fields, packaged-file paths, user type, nested packages."""
    try:
        cfb = CfbFile(data)
    except BinaryParseError:
        return []
    except (struct.error, IndexError, ValueError, RecursionError):  # pragma: no cover - defensive
        return []
    observations, _patches = _collect(cfb)
    return observations


def strip(data: bytes) -> StripResult:
    """Overwrite every identity, path and timestamp in place, same length."""
    try:
        cfb = CfbFile(data)
        observations, patches = _collect(cfb, for_strip=True)
        if not patches:
            unsupported = [o for o in observations if o.kind == "unsupported"]
            return StripResult(
                data=data,
                changed=False,
                partial=[o.label for o in unsupported],
            )
        out = bytearray(data)
        removed: List[str] = []
        for patch in patches:
            if patch.stream is None:
                # A directory-entry field: the offset is absolute already.
                if patch.offset < 0 or patch.offset + len(patch.data) > len(out):
                    raise BinaryParseError("directory patch outside the file")
                out[patch.offset:patch.offset + len(patch.data)] = patch.data
                removed.append(f"OLE directory: {patch.label}")
                continue
            segments = _map_range(cfb.segments_of(patch.stream), patch.offset, len(patch.data))
            written = 0
            for offset, length in segments:
                out[offset:offset + length] = patch.data[written:written + length]
                written += length
            removed.append(f"OLE {patch.stream.lstrip(chr(1)).lstrip(chr(5))}: {patch.label}")
        stripped = bytes(out)
        if len(stripped) != len(data):  # pragma: no cover - defensive
            raise BinaryParseError("strip changed the file length")
        verified = CfbFile(stripped)
        _collect(verified)
    except BinaryParseError as exc:
        return StripResult.untouched(data, f"cfb: {exc}")
    except (struct.error, IndexError, ValueError, OverflowError, RecursionError) as exc:
        return StripResult.untouched(data, f"cfb: {exc}")
    partial = [o.label for o in observations if o.kind == "unsupported"]
    return StripResult(
        data=stripped, changed=stripped != data, removed=removed, partial=partial
    )


def replace_stream(data: bytes, name: str, payload: bytes) -> Optional[bytes]:
    """Write ``payload`` over the stream ``name``, or ``None`` if it will not fit.

    Same length only: a shorter or longer payload would mean re-chaining
    sectors and rewriting the directory entry's size, which is exactly the
    restructuring this module refuses to do. The caller reports
    ``NESTED_PACKAGE_NOT_REWRITABLE`` instead.
    """
    try:
        cfb = CfbFile(data)
        segments = cfb.segments_of(name)
    except (BinaryParseError, struct.error, IndexError, ValueError):
        return None
    if sum(length for _offset, length in segments) != len(payload):
        return None
    out = bytearray(data)
    written = 0
    for offset, length in segments:
        out[offset:offset + length] = payload[written:written + length]
        written += length
    return bytes(out)
