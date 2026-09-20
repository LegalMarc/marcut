"""Bounds-checked cursor over a ``bytes`` buffer.

Every read goes through this class, and every read that would run past the
end of the buffer raises :class:`BinaryParseError` instead of returning a
short read or a silently wrong integer. That is the whole reason the format
parsers can be written as straight-line walks and still be safe on hostile
input (docs/adr/0003-fail-closed-binary-parsers.md).

``MAX_SEGMENTS``/``MAX_CHUNKS`` bound the *number* of structures a walk will
follow, so a crafted file whose segment lengths form a cycle cannot spin.

Pixel-carrying structures are counted against their own, much larger cap
(``MAX_PIXEL_CHUNKS``). A 20 MB PNG written with 4 KB ``IDAT`` chunks is
perfectly ordinary and has five thousand of them; counting those against
the metadata cap refused real images for carrying pixels. The metadata cap
is about how many *headers* a file may declare, which is what a crafted
file inflates.
"""

from __future__ import annotations

import struct

from ._types import BinaryParseError

__all__ = [
    "BoundedReader",
    "MAX_CHUNKS",
    "MAX_ENTRIES",
    "MAX_PIXEL_CHUNKS",
    "MAX_SEGMENTS",
]

#: Largest number of JPEG markers / RIFF chunks / GIF blocks a walk follows.
MAX_SEGMENTS = 4096
#: Largest number of PNG chunks a walk follows.
MAX_CHUNKS = 4096
#: Largest number of IFD entries / ICC tags a walk follows.
MAX_ENTRIES = 4096
#: Largest number of *pixel-carrying* structures a walk follows: PNG
#: ``IDAT``/``fdAT`` chunks and JPEG entropy-coded scans. These hold the
#: image itself, so the bound is about runaway iteration, not about how
#: much metadata a file may declare.
MAX_PIXEL_CHUNKS = 65536


class BoundedReader:
    """A position in a buffer. Reads advance it; every read is checked."""

    __slots__ = ("data", "pos")

    def __init__(self, data: bytes, pos: int = 0):
        if pos < 0 or pos > len(data):
            raise BinaryParseError(f"start offset {pos} outside 0..{len(data)}")
        self.data = data
        self.pos = pos

    def __len__(self) -> int:
        return len(self.data)

    def remaining(self) -> int:
        return len(self.data) - self.pos

    def eof(self) -> bool:
        return self.pos >= len(self.data)

    def at(self, offset: int) -> "BoundedReader":
        """A second reader over the same buffer, positioned at ``offset``."""
        return BoundedReader(self.data, offset)

    def seek(self, offset: int) -> None:
        if offset < 0 or offset > len(self.data):
            raise BinaryParseError(f"seek to {offset} outside 0..{len(self.data)}")
        self.pos = offset

    def skip(self, count: int) -> None:
        if count < 0:
            raise BinaryParseError(f"negative skip {count}")
        self.seek(self.pos + count)

    def fixed(self, count: int) -> bytes:
        if count < 0:
            raise BinaryParseError(f"negative read length {count}")
        end = self.pos + count
        if end > len(self.data):
            raise BinaryParseError(
                f"read of {count} bytes at {self.pos} runs past end ({len(self.data)})"
            )
        chunk = self.data[self.pos:end]
        self.pos = end
        return chunk

    def peek(self, count: int) -> bytes:
        """Like :meth:`fixed` but without advancing (still bounds-checked)."""
        start = self.pos
        chunk = self.fixed(count)
        self.pos = start
        return chunk

    def u8(self) -> int:
        return self.fixed(1)[0]

    def u16be(self) -> int:
        return struct.unpack(">H", self.fixed(2))[0]

    def u16le(self) -> int:
        return struct.unpack("<H", self.fixed(2))[0]

    def u32be(self) -> int:
        return struct.unpack(">I", self.fixed(4))[0]

    def u32le(self) -> int:
        return struct.unpack("<I", self.fixed(4))[0]

    def u16(self, little_endian: bool) -> int:
        return self.u16le() if little_endian else self.u16be()

    def u32(self, little_endian: bool) -> int:
        return self.u32le() if little_endian else self.u32be()

    def expect(self, literal: bytes, what: str) -> None:
        found = self.fixed(len(literal))
        if found != literal:
            raise BinaryParseError(f"expected {what} ({literal!r}), found {found!r}")
