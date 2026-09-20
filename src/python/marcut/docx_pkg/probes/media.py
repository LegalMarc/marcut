"""Embedded media: what the images know, and removing it.

This probe owns image metadata in both directions (ADR 0001). ``inspect``
reports what every image part carries -- Exif, XMP, IPTC, ICC identity,
comments, timestamps, trailers -- and raises GPS to its own critical
observation, because "this document knows where the photo was taken" is a
different finding from "this image has metadata". ``apply`` is the scrub:
``clean_image_exif`` now runs every part through
:mod:`marcut.docx_pkg.binary`, all formats, ICC scrubbed in place, instead
of the JPEG-APP1/PNG-text special case the raw-ZIP pass used to carry.

Images are found by **magic bytes**, not by directory: ``word/media/`` is
the usual home, but headers, embeddings, chart media and SmartArt media are
all real places a picture lives, and a part is scrubbed wherever it is.

``replace_unparseable_media`` (off in every preset) handles the one case a
fail-closed parser cannot fix: a recognized format we could not parse, whose
bytes therefore survive untouched. With it on, the part is quarantined --
removed from the package (which prunes its ``Override`` through the shared
``zip_postprocess._update_content_types`` pass, like any other removed
part), its relationship dropped, and the ``w:drawing``/``w:pict`` that
referenced it replaced by a ``[REDACTED IMAGE]`` run, in every story part
that referenced it.

Media bytes are read one part at a time and never retained; a part larger
than :data:`MAX_MEDIA_BYTES` is reported rather than read.
"""

from __future__ import annotations

from typing import Dict, List, Set

from lxml import etree

from .. import binary
from ..opc.names import part_key, rels_source_part, resolve_target
from ..opc.package import PartKind
from ..xml_utils import _safe_fromstring
from ._util import qn
from .base import (
    Action,
    Category,
    InspectContext,
    LocatorKind,
    ProbeFinding,
    ProbeSpec,
    RemovalPlan,
    Scope,
    Severity,
)

__all__ = ["MAX_MEDIA_BYTES", "MediaProbe", "build_probes"]

#: Largest media part this probe will read, for inspection or for scrubbing.
MAX_MEDIA_BYTES = 32 * 1024 * 1024

#: Extensions worth sniffing during the plan phase (the quarantine scan).
#: The stream phase does not use this list -- it sniffs whatever it is given.
_MEDIA_EXTENSIONS = frozenset({
    "bmp", "emf", "emz", "gif", "icc", "icm", "ico", "jfif", "jpe", "jpeg",
    "jpg", "png", "svg", "tif", "tiff", "wdp", "webp", "wmf", "wmz",
})

_R_REFERENCE_ATTRS = (qn("r", "embed"), qn("r", "id"), qn("r", "link"))
_DRAWING_TAGS = (qn("w", "drawing"), qn("w", "pict"), qn("w", "object"))

PROBE_ID = "media.image_metadata"


def _extension(name: str) -> str:
    base = name.rpartition("/")[2]
    return base.rpartition(".")[2].lower() if "." in base else ""


def _is_media_entry_name(name: str) -> bool:
    """Plan-phase candidate test: cheap, name-only, deliberately generous."""
    lowered = part_key(name)
    if lowered.endswith((".xml", ".rels")):
        return False
    return _extension(lowered) in _MEDIA_EXTENSIONS or "/media/" in lowered


def _is_media_part(part) -> bool:
    """Inspect-phase candidate test, using the part's declared content type."""
    if part.kind in (PartKind.MEDIA, PartKind.THUMBNAIL):
        return True
    if part.content_type.startswith("image/"):
        return True
    return _is_media_entry_name(part.name)


# -- inspect --------------------------------------------------------------


def _oversized_finding(ctx: InspectContext, part) -> ProbeFinding:
    ctx.warn(
        "IMAGE_METADATA_SNIFF_SKIPPED",
        "An image part was too large to inspect for embedded metadata.",
        f"{part.name}: {part.size} bytes > {MAX_MEDIA_BYTES} bytes",
    )
    return ProbeFinding(
        part=part.name,
        locator_kind=LocatorKind.BYTE_RANGE,
        locator_value=f"{part.name}#0",
        before="(not inspected: part exceeds the media budget)",
        severity=Severity.MEDIUM,
        evidence=[f"{part.size} bytes"],
    )


def _unsupported_finding(ctx: InspectContext, part, examination) -> ProbeFinding:
    recognized = examination.format is not binary.Format.UNKNOWN
    ctx.warn(
        "MEDIA_PARSE_FAILED" if recognized else "MEDIA_UNSUPPORTED_FORMAT",
        (
            "An image could not be parsed, so its embedded metadata was left in place."
            if recognized else
            "A media part is in a format Marcut cannot yet inspect or scrub."
        ),
        f"{part.name}: {examination.unsupported}",
    )
    return ProbeFinding(
        part=part.name,
        locator_kind=LocatorKind.BYTE_RANGE,
        locator_value=f"{part.name}#format",
        before=f"unsupported ({examination.unsupported})",
        severity=binary.default_severity(examination.format),
        evidence=[f"format={examination.format.value}", f"{part.size} bytes"],
        explanation=(
            "Marcut refuses to rewrite a binary it could not fully parse. Turn on "
            "\"replace unparseable media\" to drop the image instead of shipping it."
        ),
    )


def _metadata_findings(ctx: InspectContext, part, examination) -> List[ProbeFinding]:
    labels = [observation.describe() for observation in examination.observations]
    findings = [ProbeFinding(
        part=part.name,
        locator_kind=LocatorKind.BYTE_RANGE,
        locator_value=f"{part.name}#metadata",
        before=labels,
        count=len(labels),
        samples=ctx.sample(labels),
        severity=examination.top_severity,
        evidence=[f"format={examination.format.value}"],
    )]
    if examination.has_gps:
        gps = [o.describe() for o in examination.observations if o.kind in binary.GPS_KINDS]
        findings.append(ProbeFinding(
            part=part.name,
            locator_kind=LocatorKind.BYTE_RANGE,
            locator_value=f"{part.name}#gps",
            before=gps,
            count=len(gps),
            samples=ctx.sample(gps),
            severity=Severity.CRITICAL,
            category=Category.LOCATIONS_PATHS,
            evidence=[f"format={examination.format.value}"],
            explanation="This image records where it was taken.",
        ))
    return findings


def _image_metadata_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    findings: List[ProbeFinding] = []
    for part in sorted(pkg.parts.values(), key=lambda p: p.name):
        if not _is_media_part(part):
            continue
        if part.size > MAX_MEDIA_BYTES:
            findings.append(_oversized_finding(ctx, part))
            continue
        examination = binary.examine(part.read())
        if not examination.parseable:
            if part.kind in (PartKind.MEDIA, PartKind.THUMBNAIL) or examination.format is not binary.Format.UNKNOWN:
                findings.append(_unsupported_finding(ctx, part, examination))
            continue
        if examination.observations:
            findings.extend(_metadata_findings(ctx, part, examination))
    return findings


# -- quarantine planning --------------------------------------------------


def _unparseable_entries(zin, items) -> Set[str]:
    """Names of recognized-but-unparseable media entries.

    Only formats :mod:`marcut.docx_pkg.binary` claims to handle qualify: an
    EMF or SVG part is not "unparseable", it is simply not this phase's
    business, and quarantining it would destroy content for no privacy gain.
    """
    quarantined: Set[str] = set()
    for item in items:
        name = item.filename
        if not _is_media_entry_name(name) or item.file_size > MAX_MEDIA_BYTES:
            continue
        data = zin.read(name)
        fmt = binary.sniff(data)
        if fmt is binary.Format.UNKNOWN:
            continue
        if binary.strip_media(data, fmt).unsupported is not None:
            quarantined.add(name)
    return quarantined


def _references_to(zin, items, quarantined: Set[str]) -> Dict[str, Set[str]]:
    """``{story part -> relationship ids pointing at a quarantined part}``."""
    targets = {part_key(name) for name in quarantined}
    references: Dict[str, Set[str]] = {}
    for item in items:
        name = item.filename
        if not name.endswith(".rels"):
            continue
        try:
            root = _safe_fromstring(zin.read(name))
        except Exception:
            continue
        source = rels_source_part(name)
        if not source:
            continue
        for rel in root:
            target = rel.get("Target") or ""
            rel_id = rel.get("Id") or ""
            if not rel_id or (rel.get("TargetMode") or "") == "External":
                continue
            if part_key(resolve_target(name, target)) in targets:
                references.setdefault(source, set()).add(rel_id)
    return references


# -- quarantine application -----------------------------------------------


def _placeholder_text():
    """A ``w:t`` carrying the placeholder, to stand in for a dropped picture."""
    text = etree.Element(qn("w", "t"))
    text.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    text.text = binary.PLACEHOLDER_IMAGE_TEXT
    return text


def _placeholder_for(parent):
    """The placeholder, wrapped so it is legal where it is being inserted.

    A ``w:t`` is only valid inside a ``w:r``. Dropping a bare one into a
    ``w:p`` (or into an ``mc:Choice``) produces a document Word rejects, so
    the run is built here unless the parent already is one -- the same shape
    ``hardening.py`` uses for ``[REDACTED DATA OBJECT]``.
    """
    if parent.tag == qn("w", "r"):
        return _placeholder_text()
    run = etree.Element(qn("w", "r"))
    run.append(_placeholder_text())
    return run


def _replacement_target(element):
    """The node to swap out: the ``mc:AlternateContent`` ancestor, if any.

    Word wraps one picture in ``mc:AlternateContent`` with a ``mc:Choice``
    and a ``mc:Fallback`` that draw *the same image* two ways. Replacing
    each branch turns one picture into two placeholders inside a container
    whose branches no longer contain any alternative content at all, so the
    whole ``mc:AlternateContent`` goes instead -- once.

    The search stops at the enclosing paragraph: a picture is never the
    alternative of something a whole ``w:p`` away, and climbing past it
    would swallow unrelated content.
    """
    node = element
    while node is not None and node.tag != qn("w", "p"):
        if node.tag == qn("mc", "AlternateContent"):
            return node
        node = node.getparent()
    return element


def _references_quarantined(element, rel_ids: Set[str]) -> bool:
    for node in element.iter():
        attrib = getattr(node, "attrib", None)
        if not attrib:
            continue
        for attr in _R_REFERENCE_ATTRS:
            if attrib.get(attr) in rel_ids:
                return True
    return False


def _still_attached(element, root) -> bool:
    """``element`` is still in ``root``'s tree, not inside an already-removed one."""
    node = element
    while node is not None:
        if node is root:
            return True
        node = node.getparent()
    return False


def _replace_drawings(root, rel_ids: Set[str]) -> int:
    """Swap every picture container referencing ``rel_ids`` for a text run.

    One picture becomes exactly one placeholder run, whether it is a bare
    ``w:drawing`` or the ``mc:Choice``/``mc:Fallback`` pair Word writes for
    a shape.
    """
    #: Identity dedup has to hold a *reference* to every element it has seen:
    #: an ``id()`` alone is a use-after-free waiting to happen, because lxml
    #: frees the Python proxy of a detached element and CPython hands the same
    #: address to the next one. With 400 pictures that collided on four ids
    #: and left 396 drawings in the document with their media already gone.
    targets = {}
    for tag in _DRAWING_TAGS:
        for element in list(root.iter(tag)):
            if not _references_quarantined(element, rel_ids):
                continue
            target = _replacement_target(element)
            targets.setdefault(id(target), target)

    replaced = 0
    for target in targets.values():
        parent = target.getparent()
        if parent is None or not _still_attached(target, root):
            continue
        index = parent.index(target)
        parent.insert(index, _placeholder_for(parent))
        parent.remove(target)
        replaced += 1
    return replaced


def _serialize(root) -> bytes:
    return etree.tostring(root, encoding="UTF-8", xml_declaration=True)


class MediaProbe:
    """Inspect and scrub every embedded image, whatever format it is in."""

    spec = ProbeSpec(
        id=PROBE_ID,
        surface="Embedded image metadata (Exif, XMP, IPTC, ICC, comments, GPS)",
        category=Category.SOFTWARE_DEVICE,
        default_severity=Severity.HIGH,
        settings=("clean_image_exif", "replace_unparseable_media"),
        scope=Scope.ZIP_STREAM,
        glossary_key="Image EXIF Data",
        parts=("word/media/", "word/embeddings/", "word/charts/media/", "docProps/thumbnail"),
        explanation=(
            "Embedded images carry the camera, scanner, editing software, timestamps "
            "and sometimes GPS coordinates of whoever produced them."
        ),
    )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        return _image_metadata_inspect(pkg, ctx)

    def plan(self, zin, items, settings) -> RemovalPlan:
        plan = RemovalPlan()
        if not settings.replace_unparseable_media:
            return plan
        quarantined = _unparseable_entries(zin, items)
        if not quarantined:
            return plan
        plan.quarantined_media.update(quarantined)
        plan.removed_parts.update(quarantined)
        plan.quarantine_refs.update(_references_to(zin, items, quarantined))
        return plan

    def apply(self, editor, settings, plan, ctx) -> bool:
        changed = self._apply_quarantine(editor, plan, ctx)
        if settings.clean_image_exif and self._scrub_media(editor, ctx):
            changed = True
        return changed

    # -- scrub ------------------------------------------------------------

    def _scrub_media(self, editor, ctx) -> bool:
        name = editor.name
        if name.endswith((".xml", ".rels")):
            return False
        fmt = binary.sniff(editor.data)
        if fmt is binary.Format.UNKNOWN:
            return False
        if len(editor.data) > MAX_MEDIA_BYTES:
            return self._report_oversized(editor, ctx, fmt)
        result = binary.strip_media(editor.data, fmt)
        if result.unsupported is not None:
            ctx.warnings.append({
                "code": "MEDIA_PARSE_FAILED",
                "message": "An image could not be parsed, so its metadata was left in place.",
                "details": f"{name}: {result.unsupported}",
            })
            ctx.record(
                self.spec.id, Action.UNSUPPORTED, part=name,
                detail=result.unsupported, locator_value=f"{name}#metadata",
            )
            return False
        if result.partial:
            ctx.warnings.append({
                "code": "MEDIA_ICC_UNSUPPORTED",
                "message": (
                    "An embedded colour profile could not be scrubbed, so its "
                    "device identity was left in place."
                ),
                "details": f"{name}: " + "; ".join(result.partial[:4]),
            })
            ctx.record(
                self.spec.id, Action.UNSUPPORTED, part=name,
                detail="; ".join(result.partial[:4]),
                locator_value=f"{name}#icc",
            )
        if not result.changed:
            return False
        editor.data = result.data
        ctx.record(
            self.spec.id, Action.REPLACED, part=name,
            detail=f"{fmt.value}: " + ", ".join(result.removed[:8]),
            locator_value=f"{name}#metadata",
        )
        return True

    def _report_oversized(self, editor, ctx, fmt) -> bool:
        """Say out loud that a media part was too big to scrub.

        Skipping it silently is the one outcome ADR 0003 does not allow: the
        bytes ship with their metadata intact, so the run has to admit it.
        """
        ctx.warnings.append({
            "code": "MEDIA_TOO_LARGE",
            "message": "An image was too large to scrub, so its metadata was left in place.",
            "details": (
                f"{editor.name}: {len(editor.data)} bytes > {MAX_MEDIA_BYTES} bytes "
                f"(format={fmt.value})"
            ),
        })
        ctx.record(
            self.spec.id, Action.UNSUPPORTED, part=editor.name,
            detail="exceeds media budget", locator_value=f"{editor.name}#metadata",
        )
        return False

    # -- quarantine -------------------------------------------------------

    def _apply_quarantine(self, editor, plan, ctx) -> bool:
        quarantined: Set[str] = getattr(plan, "quarantined_media", set())
        if not quarantined:
            return False
        rel_ids = getattr(plan, "quarantine_refs", {}).get(editor.name)
        if not rel_ids:
            return False
        root = editor.parse()
        if root is None:
            return False
        replaced = _replace_drawings(root, rel_ids)
        if not replaced:
            return False
        editor.data = _serialize(root)
        ctx.warnings.append({
            "code": "MEDIA_QUARANTINED",
            "message": "An unparseable image was removed and replaced with a placeholder.",
            "details": f"{editor.name}: {replaced} picture(s) -> {binary.PLACEHOLDER_IMAGE_TEXT}",
        })
        ctx.record(
            self.spec.id, Action.REPLACED, part=editor.name,
            detail=f"{replaced} quarantined picture(s) replaced",
            locator_value=f"{editor.name}#quarantine",
        )
        return True

def build_probes() -> List[MediaProbe]:
    return [MediaProbe()]
