"""Fail-closed, dependency-free parsers for the binary parts of a DOCX.

One module per format, each exposing the same two functions::

    inspect(data: bytes) -> list[BinaryObservation]
    strip(data: bytes)   -> StripResult

:func:`sniff` picks the module by magic bytes, and :func:`inspect_media` /
:func:`strip_media` are the format-agnostic entry points ``probes/media.py``
calls. Every failure mode collapses to one outcome: the input bytes,
unchanged, with ``StripResult.unsupported`` set to a short reason. Pixel data
is never re-encoded -- a strip only ever removes or overwrites metadata
around it (docs/adr/0003-fail-closed-binary-parsers.md).
"""

from __future__ import annotations

import struct
import zlib
from typing import Callable, Dict, List, Optional

from . import gif, icc, jpeg, png, tiff, webp
from ._types import BinaryObservation, BinaryParseError, Format, Severity, StripResult

__all__ = [
    "BinaryObservation",
    "BinaryParseError",
    "Format",
    "GPS_KINDS",
    "PLACEHOLDER_IMAGE_TEXT",
    "PLACEHOLDER_RUN_KINDS",
    "Severity",
    "StripResult",
    "inspect_media",
    "sniff",
    "strip_media",
]

#: Run text substituted for a media part that could not be parsed, when
#: ``replace_unparseable_media`` is on.
PLACEHOLDER_IMAGE_TEXT = "[REDACTED IMAGE]"

#: Drawing containers a quarantined image can hang from, in either the
#: DrawingML (``w:drawing``) or the legacy VML (``w:pict``) spelling.
PLACEHOLDER_RUN_KINDS = ("drawing", "pict")

#: Observation kinds that mean "this image knows where it was taken".
GPS_KINDS = frozenset({"gps"})

_MODULES: Dict[Format, object] = {
    Format.JPEG: jpeg,
    Format.PNG: png,
    Format.GIF: gif,
    Format.TIFF: tiff,
    Format.WDP: tiff,
    Format.WEBP: webp,
    Format.ICC: icc,
}

#: Formats whose metadata routinely carries device identity or coordinates.
HIGH_RISK_FORMATS = frozenset({Format.JPEG, Format.TIFF, Format.WDP, Format.WEBP})

#: Exceptions a parser may raise that all mean the same thing: fail closed.
_PARSE_FAILURES = (BinaryParseError, IndexError, ValueError, OverflowError, struct.error, zlib.error)


def sniff(data: bytes) -> Format:
    """Identify ``data`` by magic bytes alone. Never reads past the header."""
    if jpeg.is_jpeg(data):
        return Format.JPEG
    if png.is_png(data):
        return Format.PNG
    if gif.is_gif(data):
        return Format.GIF
    if webp.is_webp(data):
        return Format.WEBP
    if data[:4] == b"II\xbc\x01":
        return Format.WDP
    if tiff.is_tiff(data):
        return Format.TIFF
    if icc.is_icc(data):
        return Format.ICC
    return Format.UNKNOWN


def _module_for(fmt: Format):
    return _MODULES.get(fmt)


def inspect_media(data: bytes, fmt: Optional[Format] = None) -> List[BinaryObservation]:
    """Metadata items inside ``data``, or ``[]`` for an unknown/unparseable part."""
    resolved = fmt if fmt is not None else sniff(data)
    module = _module_for(resolved)
    if module is None:
        return []
    try:
        return list(module.inspect(data))
    except _PARSE_FAILURES:
        return []


def strip_media(data: bytes, fmt: Optional[Format] = None) -> StripResult:
    """Remove ``data``'s metadata, or return it untouched with a reason.

    The contract every caller relies on: on any failure the bytes come back
    exactly as they went in. There is no partial rewrite.
    """
    resolved = fmt if fmt is not None else sniff(data)
    module = _module_for(resolved)
    if module is None:
        return StripResult.untouched(data, f"unsupported media format ({resolved.value})")
    try:
        result = module.strip(data)
    except _PARSE_FAILURES as exc:
        return StripResult.untouched(data, f"{resolved.value}: {exc}")
    if result.changed and result.data == data:  # pragma: no cover - defensive
        result.changed = False
    return result


def has_gps(observations: List[BinaryObservation]) -> bool:
    return any(observation.kind in GPS_KINDS for observation in observations)


def default_severity(fmt: Format) -> Severity:
    """Severity for "this format carries metadata we could not parse"."""
    return Severity.HIGH if fmt in HIGH_RISK_FORMATS else Severity.MEDIUM


InspectFn = Callable[[bytes], List[BinaryObservation]]
StripFn = Callable[[bytes], StripResult]
