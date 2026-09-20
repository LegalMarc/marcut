"""The vocabulary every binary format parser speaks.

One observation type and one strip result, shared by ``jpeg``/``png``/
``gif``/``tiff``/``webp``/``icc`` so ``probes/media.py`` never has to know
which format it is looking at (docs/adr/0003-fail-closed-binary-parsers.md).

``Severity`` is re-exported from :mod:`marcut.inventory_schema` rather than
redefined, for the same reason ``probes/base.py`` does it: a parser and the
JSON contract cannot disagree about what a severity is.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional

from ...inventory_schema import Severity

__all__ = [
    "BinaryObservation",
    "BinaryParseError",
    "Format",
    "Severity",
    "StripResult",
    "text_excerpt",
]


def text_excerpt(payload: bytes, limit: int = 120) -> Optional[str]:
    """A short, printable, whitespace-collapsed excerpt, or ``None``.

    One helper for every format: a PNG ``tEXt`` payload, a JPEG ``COM``, a
    GIF comment block and an ICC text tag all want the same thing -- enough
    of the value to recognize it in a report, with nothing in it that could
    break the report's own rendering. Bytes outside printable ASCII become
    spaces (which also handles the NUL separators these payloads use), runs
    of whitespace collapse, and the result is cut to ``limit``.

    Only the first ``limit * 4`` bytes are examined, so a megabyte-long
    comment costs the same as a short one.
    """
    window = payload[: limit * 4]
    text = "".join(chr(b) if 32 <= b < 127 else " " for b in window)
    collapsed = " ".join(text.split())
    return collapsed[:limit] or None


class Format(str, Enum):
    """Raster/profile formats the ``binary`` package can parse."""

    JPEG = "jpeg"
    PNG = "png"
    GIF = "gif"
    TIFF = "tiff"
    #: HD Photo / JPEG XR. Same IFD structure as TIFF, different magic.
    WDP = "wdp"
    WEBP = "webp"
    ICC = "icc"
    #: Vector formats. SVG is XML; EMF/WMF are record recordings.
    SVG = "svg"
    EMF = "emf"
    WMF = "wmf"
    UNKNOWN = "unknown"


class BinaryParseError(ValueError):
    """A bounds, magic, checksum or structure violation.

    Every parser raises this rather than returning partial output; the
    ``strip``/``inspect`` entry points catch it and fail closed.
    """


@dataclass(frozen=True)
class BinaryObservation:
    """One metadata item found inside a binary part.

    ``offset``/``length`` locate it in the original bytes (the inventory's
    ``byte_range`` locator). ``value`` is a short, already-bounded excerpt
    where one is safe to show, never the raw payload.
    """

    kind: str
    offset: int
    length: int
    label: str
    value: Optional[str] = None
    severity: Severity = Severity.MEDIUM

    def describe(self) -> str:
        """Single-line description used as an inventory sample."""
        base = f"{self.label} ({self.length} bytes @ offset {self.offset})"
        return f"{base}: {self.value}" if self.value else base


@dataclass
class StripResult:
    """Outcome of one strip attempt.

    ``unsupported`` set means nothing was written: ``data`` is the input
    bytes unchanged and ``changed`` is ``False``. That is the only failure
    mode -- a parser never returns partially rewritten bytes.

    ``partial`` is the other half of honesty: the strip *succeeded*, but
    something nested inside it did not come out. A colour profile embedded
    in a PNG, WebP, TIFF or JPEG that :mod:`.icc` refuses is kept verbatim
    rather than dropped, because dropping it changes how the image renders
    -- so the caller has to be told it is still there.
    """

    data: bytes
    changed: bool = False
    removed: List[str] = field(default_factory=list)
    unsupported: Optional[str] = None
    #: Metadata this strip could not remove, though the rewrite succeeded.
    partial: List[str] = field(default_factory=list)

    @classmethod
    def untouched(cls, data: bytes, reason: Optional[str] = None) -> "StripResult":
        return cls(data=data, changed=False, removed=[], unsupported=reason)
