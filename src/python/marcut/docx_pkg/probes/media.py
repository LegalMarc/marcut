"""Image-metadata probe.

Detects the metadata the current scrub removes -- JPEG APP1/APP13 segments
and PNG ``tEXt``/``iTXt``/``zTXt``/``eXIf`` chunks -- by sniffing segment and
chunk headers rather than by building a stripped copy. The marker sets are
imported from ``zip_postprocess`` so detection and removal share one
definition. Later phases deepen this to TIFF/GIF/WebP/SVG/EMF.

Media bytes are read one part at a time and never retained; a part larger
than :data:`MAX_SNIFF_BYTES` is reported as ``unsupported`` instead of being
read, so a media-heavy document cannot blow the inspection memory bound.
"""

from __future__ import annotations

from typing import List, Tuple

from ..opc.package import PartKind
from ..zip_postprocess import JPEG_METADATA_MARKERS, PNG_METADATA_CHUNKS
from .base import (
    Category,
    FunctionProbe,
    InspectContext,
    LocatorKind,
    ProbeFinding,
    ProbeSpec,
    Scope,
    Severity,
)

#: Largest media part this probe will read for sniffing.
MAX_SNIFF_BYTES = 32 * 1024 * 1024

JPEG_MAGIC = b"\xFF\xD8"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

_JPEG_MARKER_NAMES = {0xE1: "APP1 (Exif/XMP)", 0xED: "APP13 (IPTC/Photoshop)"}


def sniff_jpeg_metadata(data: bytes) -> List[str]:
    """Names of the metadata segments present in a JPEG, in file order."""
    if not data.startswith(JPEG_MAGIC):
        return []
    found: List[str] = []
    i = 2
    while i + 1 < len(data):
        if data[i] != 0xFF:
            break
        while i < len(data) and data[i] == 0xFF:
            i += 1
        if i >= len(data):
            break
        marker = data[i]
        i += 1
        if marker == 0xDA:  # start of scan: no metadata beyond this point
            break
        if i + 1 >= len(data):
            break
        length = (data[i] << 8) + data[i + 1]
        if marker in JPEG_METADATA_MARKERS:
            found.append(f"{_JPEG_MARKER_NAMES.get(marker, hex(marker))} ({length} bytes)")
        i = min(i + length, len(data))
    return found


def sniff_png_metadata(data: bytes) -> List[str]:
    """Names of the metadata chunks present in a PNG, in file order."""
    if not data.startswith(PNG_MAGIC):
        return []
    found: List[str] = []
    i = 8
    while i + 8 <= len(data):
        length = int.from_bytes(data[i:i + 4], "big")
        chunk_type = data[i + 4:i + 8]
        if chunk_type in PNG_METADATA_CHUNKS:
            found.append(f"{chunk_type.decode('ascii', 'replace')} ({length} bytes)")
        next_index = i + 12 + length
        if next_index <= i:  # malformed length: stop rather than loop forever
            break
        i = next_index
    return found


def sniff_image_metadata(data: bytes) -> Tuple[str, List[str]]:
    """``(format, metadata names)`` for a supported raster format."""
    if data.startswith(JPEG_MAGIC):
        return "jpeg", sniff_jpeg_metadata(data)
    if data.startswith(PNG_MAGIC):
        return "png", sniff_png_metadata(data)
    return "", []


def _image_metadata_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    findings: List[ProbeFinding] = []
    for part in sorted(pkg.parts_of_kind(PartKind.MEDIA, PartKind.THUMBNAIL), key=lambda p: p.name):
        if part.size > MAX_SNIFF_BYTES:
            ctx.warn(
                "IMAGE_METADATA_SNIFF_SKIPPED",
                "An image part was too large to inspect for embedded metadata.",
                f"{part.name}: {part.size} bytes > {MAX_SNIFF_BYTES} bytes",
            )
            findings.append(ProbeFinding(
                part=part.name,
                locator_kind=LocatorKind.BYTE_RANGE,
                locator_value=f"{part.name}#0",
                before="(not inspected: part exceeds the sniff budget)",
                severity=Severity.MEDIUM,
                evidence=[f"{part.size} bytes"],
            ))
            continue
        image_format, metadata = sniff_image_metadata(part.read())
        if not metadata:
            continue
        findings.append(ProbeFinding(
            part=part.name,
            locator_kind=LocatorKind.BYTE_RANGE,
            locator_value=f"{part.name}#metadata",
            before=metadata,
            count=len(metadata),
            samples=ctx.sample(metadata),
            evidence=[f"format={image_format}"],
        ))
    return findings


def build_probes() -> List[FunctionProbe]:
    return [FunctionProbe(
        ProbeSpec(
            id="media.image_metadata",
            surface="Embedded image metadata (JPEG APP1/APP13, PNG text/eXIf)",
            category=Category.SOFTWARE_DEVICE,
            default_severity=Severity.HIGH,
            settings=("clean_image_exif",),
            scope=Scope.ZIP_STREAM,
            glossary_key="Image EXIF Data",
            parts=("word/media/",),
        ),
        _image_metadata_inspect,
    )]
