"""GIF: drop Comment extensions and third-party Application extensions.

A GIF is a header, an optional global colour table, then a stream of blocks
until the trailer. Two block types carry metadata: the Comment Extension
(``21 FE``), which editors fill with free text, and the Application
Extension (``21 FF``), which carries an 11-byte application identifier and
arbitrary sub-blocks -- XMP is shipped this way, as are editor watermarks.

``NETSCAPE2.0`` and ``ANIMEXTS1.0`` are the two Application Extensions that
actually drive playback (the animation loop count), so those are kept; every
other one is dropped. Image data blocks are copied verbatim.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple

from ._reader import MAX_SEGMENTS, BoundedReader
from ._types import (
    BinaryObservation,
    BinaryParseError,
    Format,
    Severity,
    StripResult,
    text_excerpt,
)

__all__ = ["KEPT_APPLICATIONS", "inspect", "is_gif", "strip"]

_MAGICS = (b"GIF87a", b"GIF89a")
_EXTENSION = 0x21
_IMAGE = 0x2C
_TRAILER = 0x3B
_COMMENT_LABEL = 0xFE
_APPLICATION_LABEL = 0xFF

#: Application identifiers whose extension blocks are kept.
KEPT_APPLICATIONS: Tuple[bytes, ...] = (b"NETSCAPE2.0", b"ANIMEXTS1.0")


def is_gif(data: bytes) -> bool:
    return data[:6] in _MAGICS


@dataclass(frozen=True)
class _Block:
    offset: int
    end: int
    kind: str
    label: str
    drop: bool
    excerpt: Optional[str] = None


def _read_sub_blocks(reader: BoundedReader) -> bytes:
    """Consume a sub-block chain up to its terminating zero-length block."""
    collected = bytearray()
    for _ in range(MAX_SEGMENTS):
        size = reader.u8()
        if size == 0:
            return bytes(collected)
        collected.extend(reader.fixed(size))
    raise BinaryParseError("sub-block chain exceeds the block budget")


def _skip_colour_table(reader: BoundedReader, packed: int) -> None:
    if packed & 0x80:
        reader.skip(3 * (2 ** ((packed & 0x07) + 1)))


def _walk(data: bytes) -> Tuple[int, List[_Block]]:
    """``(body_start, blocks)`` -- everything after the screen descriptor."""
    if not is_gif(data):
        raise BinaryParseError("not a GIF signature")
    reader = BoundedReader(data, 6)
    reader.u16le()  # logical screen width
    reader.u16le()  # logical screen height
    packed = reader.u8()
    reader.u8()  # background colour index
    reader.u8()  # pixel aspect ratio
    _skip_colour_table(reader, packed)
    body_start = reader.pos

    blocks: List[_Block] = []
    for _ in range(MAX_SEGMENTS):
        start = reader.pos
        introducer = reader.u8()
        if introducer == _TRAILER:
            blocks.append(_Block(start, reader.pos, "trailer", "GIF trailer", drop=False))
            return body_start, blocks
        if introducer == _IMAGE:
            reader.skip(8)  # left, top, width, height
            image_packed = reader.u8()
            _skip_colour_table(reader, image_packed)
            reader.u8()  # LZW minimum code size
            _read_sub_blocks(reader)
            blocks.append(_Block(start, reader.pos, "image", "GIF image data", drop=False))
            continue
        if introducer != _EXTENSION:
            raise BinaryParseError(f"unknown block introducer 0x{introducer:02X} at {start}")
        label = reader.u8()
        if label == _COMMENT_LABEL:
            payload = _read_sub_blocks(reader)
            blocks.append(_Block(
                start, reader.pos, "comment", "GIF comment extension",
                drop=True, excerpt=text_excerpt(payload),
            ))
            continue
        if label == _APPLICATION_LABEL:
            size = reader.u8()
            identifier = reader.fixed(size)
            _read_sub_blocks(reader)
            keep = identifier in KEPT_APPLICATIONS
            name = identifier.decode("latin-1", "replace")
            blocks.append(_Block(
                start, reader.pos, "application",
                f"GIF application extension '{name}'", drop=not keep,
            ))
            continue
        reader.skip(reader.u8())  # fixed-size extension block (e.g. GCE, PlainText)
        _read_sub_blocks(reader)
        blocks.append(_Block(start, reader.pos, "extension", f"GIF extension 0x{label:02X}", drop=False))
    raise BinaryParseError("GIF ended without a trailer")


def inspect(data: bytes) -> List[BinaryObservation]:
    try:
        _body_start, blocks = _walk(data)
    except BinaryParseError:
        return []
    found = [
        BinaryObservation(
            kind=block.kind,
            offset=block.offset,
            length=block.end - block.offset,
            label=block.label,
            value=block.excerpt,
            severity=Severity.MEDIUM,
        )
        for block in blocks if block.drop
    ]
    end = blocks[-1].end
    if end < len(data):
        found.append(BinaryObservation(
            kind="trailer",
            offset=end,
            length=len(data) - end,
            label="GIF trailing bytes after the trailer block",
            severity=Severity.MEDIUM,
        ))
    return found


def strip(data: bytes) -> StripResult:
    """Copy the file without its dropped blocks. Image data is untouched."""
    try:
        body_start, blocks = _walk(data)
    except BinaryParseError as exc:
        return StripResult.untouched(data, f"gif: {exc}")

    out = bytearray(data[:body_start])
    removed: List[str] = []
    for block in blocks:
        if block.drop:
            removed.append(block.label)
            continue
        out.extend(data[block.offset:block.end])

    # The walk stops at the trailer block, so anything after it is already
    # absent from `out`. Saying so is the difference between a drop and a
    # silent one.
    end = blocks[-1].end
    if end < len(data):
        removed.append(f"GIF trailing bytes after the trailer block ({len(data) - end} bytes)")
    return StripResult(data=bytes(out), changed=bytes(out) != data, removed=removed)


FORMAT = Format.GIF
