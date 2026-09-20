"""PDF: the document information dictionary and the XMP packets.

A PDF embedded in a DOCX is a second document with a second set of
properties, and nothing in the DOCX scrub has ever looked inside it. The two
places a PDF keeps its metadata in the clear are:

* the **document information dictionary** the trailer points at with
  ``/Info`` -- ``/Title``, ``/Author``, ``/Subject``, ``/Keywords``,
  ``/Creator`` (the application the document was authored in),
  ``/Producer`` (the one that wrote the PDF) and the ``/CreationDate`` /
  ``/ModDate`` pair; and
* **XMP packets** -- ``<?xpacket begin ... ?>`` regions carrying the same
  fields again in RDF, plus a document id that correlates copies.

This module never rewrites the file's structure. A PDF is a graph of byte
offsets held together by a cross-reference table, so removing bytes would
invalidate every offset after the hole and every ``/Length`` around it.
Instead each value is **overwritten in place with spaces of the same
length**: ``(Jane Example)`` becomes ``(            )``, a hex string keeps
its digit count, and an XMP packet's body becomes the whitespace padding
that format already allows. ``len(strip(data).data) == len(data)``.

Two honest limits. An **encrypted** PDF (``/Encrypt`` in the trailer,
written either as a reference or as a direct dictionary) is reported
``unsupported`` and left alone: its strings are ciphertext, and
overwriting them would corrupt the file without removing anything. And a PDF
that keeps objects in **object streams** (``/ObjStm``, compressed) may hold
an ``/Info`` dictionary this module cannot see; the same goes for a
``/Type /Metadata`` stream that carries a ``/Filter``, whose XMP packet is
compressed and so invisible to the packet scan. Whatever is visible is
inspected and scrubbed, and each of those cases is reported ``partial`` so
the report says so rather than implying the PDF came out clean.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

from ._types import (
    BinaryObservation,
    BinaryParseError,
    Severity,
    StripResult,
    text_excerpt,
)

__all__ = [
    "INFO_KEYS",
    "MAGIC",
    "inspect",
    "is_pdf",
    "strip",
]

MAGIC = b"%PDF-"

#: ``/Info`` keys worth reporting, with the observation kind each maps to.
INFO_KEYS: Dict[bytes, Tuple[str, str, Severity]] = {
    b"Title": ("metadata", "title", Severity.MEDIUM),
    b"Author": ("identity", "author", Severity.HIGH),
    b"Subject": ("metadata", "subject", Severity.MEDIUM),
    b"Keywords": ("metadata", "keywords", Severity.MEDIUM),
    b"Creator": ("software", "creator application", Severity.MEDIUM),
    b"Producer": ("software", "producer application", Severity.MEDIUM),
    b"CreationDate": ("timestamp", "creation date", Severity.MEDIUM),
    b"ModDate": ("timestamp", "modification date", Severity.MEDIUM),
}

#: Largest PDF this module will scan. Beyond it the part is reported rather
#: than parsed, like an oversized image.
MAX_PDF_BYTES = 64 * 1024 * 1024
#: Largest window read for one indirect object's body.
MAX_OBJECT_BYTES = 256 * 1024
#: Largest number of ``/Info`` object definitions followed (incremental
#: updates redefine the same object number, so there can be several).
MAX_INFO_OBJECTS = 64
#: Largest number of XMP packets reported or scrubbed.
MAX_XMP_PACKETS = 64

_INFO_REF = re.compile(rb"/Info\s+(\d+)\s+(\d+)\s*R")
#: ``/Encrypt`` however the trailer writes it. The name ends wherever a
#: regular character stops: ``/Encrypt 5 0 R`` (indirect) and
#: ``/Encrypt<</Filter/Standard...>>`` (a direct dictionary, written with no
#: space at all) are the same key, and missing the second one meant
#: overwriting ciphertext strings in a file this module must refuse (F2).
_ENCRYPT = re.compile(rb"/Encrypt(?![A-Za-z0-9])")
_OBJECT_STREAM = re.compile(rb"/Type\s*/ObjStm")
_METADATA_TYPE = re.compile(rb"/Type\s*/Metadata")
_FILTER = re.compile(rb"/Filter\s*(?:/|\[)")
_XPACKET_BEGIN = re.compile(rb"<\?xpacket begin=.{0,64}?\?>", re.DOTALL)
_XPACKET_END = re.compile(rb"<\?xpacket end=.{0,16}?\?>", re.DOTALL)


def is_pdf(data: bytes) -> bool:
    return data[:5] == MAGIC


def _object_bodies(data: bytes, number: int) -> List[Tuple[int, bytes]]:
    """``[(offset of the body, body bytes)]`` for every ``N G obj`` definition.

    Every definition, not the first: an incremental update redefines the
    same object number further down the file, and the later definition is
    the one a reader sees. Both get scrubbed.
    """
    pattern = re.compile(rb"(?:^|[^0-9])(" + str(number).encode("ascii") + rb")\s+\d+\s+obj")
    bodies: List[Tuple[int, bytes]] = []
    for match in pattern.finditer(data):
        if len(bodies) >= MAX_INFO_OBJECTS:
            break
        start = match.end()
        window = data[start:start + MAX_OBJECT_BYTES]
        end = window.find(b"endobj")
        bodies.append((start, window if end < 0 else window[:end]))
    return bodies


def _skip_space(body: bytes, index: int) -> int:
    while index < len(body) and body[index:index + 1].isspace():
        index += 1
    return index


def _literal_string(body: bytes, start: int) -> Optional[Tuple[int, int, bytes]]:
    """``(value offset, value length, decoded-ish bytes)`` for ``(...)``.

    Nesting and backslash escapes are honoured, because a string that ends
    early would put the overwrite in the middle of the file's structure.
    """
    depth = 0
    index = start
    while index < len(body):
        char = body[index:index + 1]
        if char == b"\\":
            index += 2
            continue
        if char == b"(":
            depth += 1
        elif char == b")":
            depth -= 1
            if depth == 0:
                return start + 1, index - start - 1, body[start + 1:index]
        index += 1
    return None


def _hex_string(body: bytes, start: int) -> Optional[Tuple[int, int, bytes]]:
    end = body.find(b">", start)
    if end < 0:
        return None
    digits = body[start + 1:end]
    if not re.fullmatch(rb"[0-9A-Fa-f\s]*", digits or b""):
        return None
    try:
        decoded = bytes.fromhex(re.sub(rb"\s", b"", digits).decode("ascii"))
    except ValueError:
        decoded = digits
    return start + 1, end - start - 1, decoded


def _string_value(body: bytes, index: int) -> Optional[Tuple[int, int, bytes, bool]]:
    """``(offset, length, value, is_hex)`` of the string starting at ``index``."""
    index = _skip_space(body, index)
    char = body[index:index + 1]
    if char == b"(":
        found = _literal_string(body, index)
        return (*found, False) if found else None
    if char == b"<" and body[index + 1:index + 2] != b"<":
        found = _hex_string(body, index)
        return (*found, True) if found else None
    return None


def _info_entries(data: bytes) -> List[Tuple[int, int, bytes, bytes, bool]]:
    """``[(offset, raw length, key, decoded value, is_hex)]`` per ``/Info`` string.

    The raw length and the decoded value are separate on purpose: a hex
    string occupies twice as many bytes as the value it encodes, and the
    overwrite has to cover the *digits*, not the decoded bytes.
    """
    entries: List[Tuple[int, int, bytes, bytes, bool]] = []
    numbers = []
    for match in _INFO_REF.finditer(data):
        number = int(match.group(1))
        if number not in numbers:
            numbers.append(number)
        if len(numbers) >= MAX_INFO_OBJECTS:
            break
    for number in numbers:
        for base, body in _object_bodies(data, number):
            for key in INFO_KEYS:
                for match in re.finditer(rb"/" + key + rb"(?![A-Za-z])", body):
                    found = _string_value(body, match.end())
                    if found is None:
                        continue
                    offset, length, value, is_hex = found
                    entries.append((base + offset, length, key, value, is_hex))
    return entries


def _xmp_packets(data: bytes) -> List[Tuple[int, int, bytes]]:
    """``[(body offset, body length, body)]`` for each ``<?xpacket ... ?>``."""
    packets: List[Tuple[int, int, bytes]] = []
    for match in _XPACKET_BEGIN.finditer(data):
        if len(packets) >= MAX_XMP_PACKETS:
            break
        end = _XPACKET_END.search(data, match.end())
        if end is None:
            continue
        start = match.end()
        packets.append((start, end.start() - start, data[start:end.start()]))
    return packets


def _compressed_metadata_streams(data: bytes) -> int:
    """How many ``/Type /Metadata`` streams are compressed (F3).

    An XMP packet is normally stored uncompressed precisely so a reader can
    find it without parsing the PDF -- that is the one this module scrubs.
    A producer is free to Flate-encode it instead, and then the packet is
    invisible here: nothing in the file reads as ``<?xpacket``, so the scrub
    silently ships the author and the document id it holds. Inflating it
    would mean re-deflating to the same length afterwards, which no
    compressor guarantees, so the stream is left alone and *reported*
    instead (ADR 0003).
    """
    count = 0
    for match in _METADATA_TYPE.finditer(data):
        if count >= MAX_XMP_PACKETS:
            break
        start = data.rfind(b"obj", max(0, match.start() - MAX_OBJECT_BYTES), match.start())
        start = start + 3 if start >= 0 else max(0, match.start() - MAX_OBJECT_BYTES)
        end = data.find(b"stream", match.end())
        if end < 0 or end - match.end() > MAX_OBJECT_BYTES:
            continue
        if _FILTER.search(data[start:end]):
            count += 1
    return count


def _guard(data: bytes) -> None:
    if not is_pdf(data):
        raise BinaryParseError("not a PDF header")
    if len(data) > MAX_PDF_BYTES:
        raise BinaryParseError(f"PDF exceeds the {MAX_PDF_BYTES}-byte scan budget")
    if _ENCRYPT.search(data):
        raise BinaryParseError("encrypted PDF: its strings cannot be rewritten safely")


def _decode(value: bytes) -> str:
    if value.startswith(b"\xfe\xff"):
        return value.decode("utf-16-be", "replace")
    return value.decode("latin-1", "replace")


def inspect(data: bytes) -> List[BinaryObservation]:
    """Every visible ``/Info`` string and XMP packet."""
    try:
        _guard(data)
    except BinaryParseError:
        return []
    found: List[BinaryObservation] = []
    for offset, length, key, value, _is_hex in _info_entries(data):
        text = _decode(value).strip()
        if not text:
            continue
        kind, label, severity = INFO_KEYS[key]
        found.append(BinaryObservation(
            kind=kind,
            offset=offset,
            length=length,
            label=f"PDF /Info {label}",
            value=text_excerpt(text.encode("utf-8", "replace")),
            severity=severity,
        ))
    for offset, length, body in _xmp_packets(data):
        if not body.strip():
            continue
        found.append(BinaryObservation(
            kind="xmp",
            offset=offset,
            length=length,
            label="PDF XMP packet",
            value=text_excerpt(body),
            severity=Severity.HIGH,
        ))
    return found


def strip(data: bytes) -> StripResult:
    """Overwrite the ``/Info`` strings and XMP packets in place."""
    try:
        _guard(data)
        out = bytearray(data)
        removed: List[str] = []
        for offset, length, _key, value, is_hex in _info_entries(data):
            if not _decode(value).strip():
                continue
            out[offset:offset + length] = _same_length_blank(length, is_hex)
            removed.append(f"PDF /Info /{_key.decode('ascii')}")
        for offset, length, body in _xmp_packets(data):
            if not body.strip():
                continue
            out[offset:offset + length] = b"\x20" * length
            removed.append("PDF XMP packet")
        stripped = bytes(out)
        if len(stripped) != len(data):  # pragma: no cover - defensive
            raise BinaryParseError("strip changed the file length")
    except BinaryParseError as exc:
        return StripResult.untouched(data, f"pdf: {exc}")
    except (ValueError, IndexError) as exc:  # pragma: no cover - defensive
        return StripResult.untouched(data, f"pdf: {exc}")
    partial: List[str] = []
    if _OBJECT_STREAM.search(data):
        partial.append(
            "PDF object streams may hold an /Info dictionary Marcut cannot see"
        )
    compressed_metadata = _compressed_metadata_streams(data)
    if compressed_metadata:
        partial.append(
            f"compressed XMP metadata stream not scrubbed ({compressed_metadata})"
        )
    if not removed:
        return StripResult(data=data, changed=False, partial=partial)
    return StripResult(
        data=stripped, changed=stripped != data, removed=removed, partial=partial
    )


def _same_length_blank(length: int, is_hex: bool) -> bytes:
    """Spaces for a literal string; ``2020...`` digits for a hex one.

    A hex string's *digits* are what occupy the bytes, so the replacement
    has to be digits too -- spaces there would make the string unparseable
    for a reader that takes the file at its word. ``20`` is a space.
    """
    if not is_hex:
        return b"\x20" * length
    return (b"20" * (length // 2)) + (b"2" if length % 2 else b"")
