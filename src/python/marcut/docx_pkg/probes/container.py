"""Package-level probes: part presence, relationships and external targets.

Everything here answers a question about the *container* rather than about
document content: which parts exist, what points at them, and which targets
leave the package (external links, UNC shares, user paths, internal URLs,
OLE sources).
"""

from __future__ import annotations

from typing import Any, Callable, List, Optional, Tuple

from ..opc.finalize import CANONICAL_CREATE_SYSTEM, CANONICAL_DATE_TIME
from ..opc.package import PartKind
from ..opc.reltypes import is_ink_relationship_type
from ..opc.targets import (
    is_file_path as _is_file_path,
    is_internal_url as _is_internal_url,
    is_unc_path as _is_unc_path,
    is_user_path as _is_user_path,
)
from ..zip_postprocess import STANDARD_REL_PREFIXES
from ._util import NS, part_xml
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

#: ``(setting, probe id, surface, part-name prefixes, kinds, glossary, category, severity)``
PART_PRESENCE: Tuple[
    Tuple[str, str, str, Tuple[str, ...], Tuple[PartKind, ...], Optional[str], Category, Severity],
    ...
] = (
    ("clean_thumbnail", "container.thumbnail", "docProps/thumbnail*",
     ("docprops/thumbnail",), (), "Thumbnail Image", Category.CONTENT_LEAKAGE, Severity.HIGH),
    ("clean_vba_macros", "container.vba", "word/vbaProject.bin",
     ("word/vbaproject",), (PartKind.VBA,), "VBA Macros", Category.CONTAINER, Severity.HIGH),
    ("clean_glossary", "container.glossary", "word/glossary/*",
     ("word/glossary/",), (), "Glossary/AutoText", Category.CONTENT_LEAKAGE, Severity.MEDIUM),
    ("clean_digital_signatures", "container.signatures", "_xmlsignatures/*",
     ("_xmlsignatures/",), (PartKind.SIGNATURE,), "Digital Signatures",
     Category.IDENTITY, Severity.HIGH),
    ("clean_printer_settings", "container.printer_settings", "word/printerSettings/*",
     ("word/printersettings",), (), "Printer Settings", Category.SOFTWARE_DEVICE, Severity.MEDIUM),
    ("clean_embedded_fonts", "container.embedded_fonts", "word/fonts/*",
     ("word/fonts/",), (), "Embedded Fonts", Category.SOFTWARE_DEVICE, Severity.LOW),
    ("clean_ole_objects", "container.embeddings", "word/embeddings/*",
     ("word/embeddings/",), (), "OLE Objects", Category.CONTENT_LEAKAGE, Severity.HIGH),
    ("clean_activex", "container.activex", "word/activeX/*, word/controls/*",
     ("word/activex/", "word/controls/"), (), "ActiveX Controls", Category.CONTAINER, Severity.MEDIUM),
    ("clean_document_versions", "container.versions", "word/versions*",
     ("word/versions",), (), "Document Versions", Category.TIMESTAMPS, Severity.HIGH),
    ("clean_headers_footers", "container.headers_footers", "word/header*, word/footer*",
     ("word/header", "word/footer"), (), "Headers & Footers",
     Category.CONTENT_LEAKAGE, Severity.MEDIUM),
    ("clean_custom_xml_parts", "container.custom_xml_parts", "customXml/*",
     ("customxml/",), (), "Nuclear Option: Custom XML Parts",
     Category.CORRELATION_IDS, Severity.MEDIUM),
)

#: ``(setting, probe id, surface, target predicate, glossary, severity)``
EXTERNAL_TARGETS: Tuple[
    Tuple[str, str, str, Callable[[str], bool], Optional[str], Severity], ...
] = (
    ("clean_external_links", "container.external.file_paths",
     "External relationship targets that are file paths", _is_file_path,
     "External Link Paths", Severity.HIGH),
    ("clean_unc_paths", "container.external.unc", "External UNC targets",
     _is_unc_path, None, Severity.HIGH),
    ("clean_user_paths", "container.external.user_paths",
     "External targets naming a user home directory", _is_user_path, None, Severity.CRITICAL),
    ("clean_internal_urls", "container.external.internal_urls",
     "External targets on internal/private hosts", _is_internal_url, None, Severity.HIGH),
)


def _part_presence_inspect(
    prefixes: Tuple[str, ...], kinds: Tuple[PartKind, ...]
) -> Callable[[Any, InspectContext], List[ProbeFinding]]:
    def inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
        matched = set()
        for prefix in prefixes:
            matched.update(p.name for p in pkg.parts_with_prefix(prefix))
        if kinds:
            matched.update(p.name for p in pkg.parts_of_kind(*kinds))
        if not matched:
            return []
        names = sorted(matched)
        total = sum(pkg.part(name).size for name in names)
        return [ProbeFinding(
            locator_kind=LocatorKind.ZIP_ENTRY,
            locator_value=prefixes[0],
            before=names,
            count=len(names),
            samples=ctx.sample(names),
            evidence=[f"{len(names)} part(s), {total} bytes"],
        )]

    return inspect


def _external_targets_inspect(
    predicate: Callable[[str], bool]
) -> Callable[[Any, InspectContext], List[ProbeFinding]]:
    def inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
        hits = [rel for rel in pkg.rels.external() if rel.target and predicate(rel.target)]
        if not hits:
            return []
        targets = sorted({rel.target for rel in hits})
        return [ProbeFinding(
            locator_kind=LocatorKind.REL,
            locator_value="*.rels",
            before=ctx.sample(targets),
            count=len(hits),
            samples=ctx.sample(targets),
            evidence=[f"{rel.rels_path}#{rel.r_id}" for rel in hits[: ctx.max_samples]],
            location_values=targets,
        )]

    return inspect


def _ole_sources_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    hits = [
        rel for rel in pkg.rels.external()
        if rel.target and "oleObject" in rel.reltype
    ]
    if not hits:
        return []
    targets = sorted({rel.target for rel in hits})
    return [ProbeFinding(
        locator_kind=LocatorKind.REL,
        locator_value="*.rels",
        before=ctx.sample(targets),
        count=len(hits),
        samples=ctx.sample(targets),
        location_values=targets,
    )]


def _unknown_relationships_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    unknown = [
        rel for rel in pkg.rels
        if rel.reltype and not rel.reltype.startswith(STANDARD_REL_PREFIXES)
    ]
    if not unknown:
        return []
    types = sorted({rel.reltype for rel in unknown})
    return [ProbeFinding(
        locator_kind=LocatorKind.REL,
        locator_value="*.rels",
        before=types,
        count=len(unknown),
        samples=ctx.sample(types),
    )]


def _orphaned_parts_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    orphans = pkg.orphaned_parts()
    if not orphans:
        return []
    return [ProbeFinding(
        locator_kind=LocatorKind.ZIP_ENTRY,
        locator_value="(unreferenced parts)",
        before=orphans,
        count=len(orphans),
        samples=ctx.sample(orphans),
    )]


def _ink_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    """Ink parts and the relationships pointing at them (exact type match, B1)."""
    findings: List[ProbeFinding] = []
    parts = sorted(p.name for p in pkg.parts_of_kind(PartKind.INK))
    if parts:
        findings.append(ProbeFinding(
            locator_kind=LocatorKind.ZIP_ENTRY,
            locator_value="word/ink",
            before=parts,
            count=len(parts),
            samples=ctx.sample(parts),
        ))
    ink_rels = [rel for rel in pkg.rels if is_ink_relationship_type(rel.reltype)]
    if ink_rels:
        findings.append(ProbeFinding(
            locator_kind=LocatorKind.REL,
            locator_value="*.rels",
            before=sorted({rel.target for rel in ink_rels}),
            count=len(ink_rels),
            evidence=[f"{rel.rels_path}#{rel.r_id}" for rel in ink_rels[: ctx.max_samples]],
        ))
    return findings


def _hyperlink_rels_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    hyperlinks = [rel for rel in pkg.rels if rel.reltype.endswith("/hyperlink")]
    if not hyperlinks:
        return []
    targets = sorted({rel.target for rel in hyperlinks if rel.target})
    return [ProbeFinding(
        locator_kind=LocatorKind.REL,
        locator_value="*.rels",
        before=ctx.sample(targets),
        count=len(hyperlinks),
        samples=ctx.sample(targets),
        location_values=[t for t in targets if t.startswith(("http://", "https://", "file:"))],
    )]


def _comment_parts_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    """Comment bodies in ``word/comments.xml`` (authors, initials, dates)."""
    root = part_xml(pkg, "word/comments.xml")
    if root is None:
        return []
    entries = []
    authors = []
    dates = []
    for comment in root.findall(f".//{{{NS['w']}}}comment"):
        author = comment.get(f"{{{NS['w']}}}author") or ""
        date = comment.get(f"{{{NS['w']}}}date") or ""
        text = " ".join(
            (el.text or "") for el in comment.iter(f"{{{NS['w']}}}t") if el.text
        ).strip()
        entries.append({"author": author, "date": date, "text": text[:500]})
        if author:
            authors.append(author)
        if date:
            dates.append(date)
    if not entries:
        return []
    return [ProbeFinding(
        part="word/comments.xml",
        locator_kind=LocatorKind.XPATH,
        locator_value="w:comments/w:comment",
        before=ctx.sample(entries),
        count=len(entries),
        samples=ctx.sample(entries),
        identity_values=[("person", a) for a in sorted(set(authors))],
        # F6: carry the comment's author alongside its date so the timeline
        # can show who left it, not just when.
        timeline_values=[
            ("comment", e["date"], e["author"] or None)
            for e in entries[: ctx.max_samples] if e["date"]
        ],
    )]


def _comments_extended_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    """Resolved/hidden comment state (``commentsExtended``/``commentsIds``)."""
    findings: List[ProbeFinding] = []
    for name in ("word/commentsExtended.xml", "word/commentsIds.xml", "word/commentsExtensible.xml"):
        root = part_xml(pkg, name)
        if root is None:
            continue
        children = [child for child in root.iter() if child is not root]
        if not children:
            continue
        findings.append(ProbeFinding(
            part=name,
            locator_kind=LocatorKind.ZIP_ENTRY,
            locator_value=name,
            before=name,
            count=len(children),
            evidence=[f"{len(children)} comment-state entries"],
        ))
    return findings


def _zip_entry_metadata_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    """The ZIP producer fingerprint: timestamps, creator OS, extras, order.

    Every entry of a package ``python-docx`` wrote carries the wall-clock
    second of the save and a Unix ``create_system``, which together date the
    redaction and name the operator's OS family (F1). Normalization replaces
    both, so this is the observation whose before/after proves it.
    """
    parts = list(pkg.parts.values())
    if not parts:
        return []
    timestamps = sorted({tuple(part.zip_meta.date_time) for part in parts})
    create_systems = sorted({part.zip_meta.create_system for part in parts})
    with_extra = [p.name for p in parts if p.zip_meta.extra_bytes]
    with_comment = [p.name for p in parts if p.zip_meta.comment_bytes]
    order = [p.name for p in parts]
    normalized = (
        timestamps == [CANONICAL_DATE_TIME]
        and create_systems == [CANONICAL_CREATE_SYSTEM]
        and not with_extra
        and not with_comment
    )
    before = {
        "entry_count": len(parts),
        "distinct_timestamps": ["-".join(str(v) for v in ts) for ts in timestamps[: ctx.max_samples]],
        "create_systems": create_systems,
        "entries_with_extra_field": len(with_extra),
        "entries_with_comment": len(with_comment),
        "first_entries": order[:5],
        "canonical": normalized,
    }
    return [ProbeFinding(
        locator_kind=LocatorKind.ZIP_ENTRY,
        locator_value="(zip central directory)",
        before=before,
        count=len(parts),
        samples=ctx.sample(before["distinct_timestamps"]),
        severity=Severity.LOW if normalized else Severity.MEDIUM,
        evidence=[
            f"{len(timestamps)} distinct entry timestamp(s)",
            f"create_system {create_systems}",
        ],
        # A wall-clock entry timestamp is a real timeline event: it dates
        # the save that produced the package.
        timeline_values=[
            ("zip_entry", f"{ts[0]:04d}-{ts[1]:02d}-{ts[2]:02d}T{ts[3]:02d}:{ts[4]:02d}:{ts[5]:02d}")
            for ts in timestamps[: ctx.max_samples]
            if ts != CANONICAL_DATE_TIME
        ],
    )]


def build_probes() -> List[FunctionProbe]:
    probes: List[FunctionProbe] = []
    for setting, probe_id, surface, prefixes, kinds, glossary, category, severity in PART_PRESENCE:
        probes.append(FunctionProbe(
            ProbeSpec(
                id=probe_id,
                surface=surface,
                category=category,
                default_severity=severity,
                settings=(setting,),
                scope=Scope.PACKAGE_PLAN,
                glossary_key=glossary,
                parts=prefixes,
            ),
            _part_presence_inspect(prefixes, kinds),
        ))
    for setting, probe_id, surface, predicate, glossary, severity in EXTERNAL_TARGETS:
        probes.append(FunctionProbe(
            ProbeSpec(
                id=probe_id,
                surface=surface,
                category=Category.LOCATIONS_PATHS,
                default_severity=severity,
                settings=(setting,),
                scope=Scope.ZIP_STREAM,
                glossary_key=glossary,
                parts=("*.rels",),
            ),
            _external_targets_inspect(predicate),
        ))
    probes.extend([
        FunctionProbe(
            ProbeSpec(
                id="container.external.ole_sources",
                surface="External OLE object sources",
                category=Category.LOCATIONS_PATHS,
                default_severity=Severity.HIGH,
                settings=("clean_ole_sources",),
                scope=Scope.ZIP_STREAM,
                parts=("*.rels",),
            ),
            _ole_sources_inspect,
        ),
        FunctionProbe(
            ProbeSpec(
                id="container.unknown_relationships",
                surface="Relationships with non-standard types",
                category=Category.CONTAINER,
                default_severity=Severity.MEDIUM,
                settings=("clean_unknown_relationships",),
                scope=Scope.ZIP_STREAM,
                glossary_key="Nuclear Option: Unknown Relationships",
                parts=("*.rels",),
            ),
            _unknown_relationships_inspect,
        ),
        FunctionProbe(
            ProbeSpec(
                id="container.orphaned_parts",
                surface="Parts no relationship references",
                category=Category.CONTAINER,
                default_severity=Severity.LOW,
                settings=("clean_orphaned_parts",),
                scope=Scope.PACKAGE_PLAN,
                glossary_key="Nuclear Option: Orphaned Package Parts",
            ),
            _orphaned_parts_inspect,
        ),
        FunctionProbe(
            ProbeSpec(
                id="container.ink",
                surface="Ink annotation parts and relationships",
                category=Category.IDENTITY,
                default_severity=Severity.MEDIUM,
                settings=("clean_ink_annotations",),
                scope=Scope.PACKAGE_PLAN,
                glossary_key="Ink Annotations",
                parts=("word/ink",),
            ),
            _ink_inspect,
        ),
        FunctionProbe(
            ProbeSpec(
                id="container.hyperlink_rels",
                surface="Hyperlink relationship targets",
                category=Category.LOCATIONS_PATHS,
                default_severity=Severity.MEDIUM,
                settings=("clean_hyperlink_urls",),
                scope=Scope.OBJECT_GRAPH,
                glossary_key="Hyperlink URLs",
                parts=("*.rels",),
            ),
            _hyperlink_rels_inspect,
        ),
        FunctionProbe(
            ProbeSpec(
                id="container.comments_visible",
                surface="word/comments.xml comment bodies",
                category=Category.IDENTITY,
                default_severity=Severity.HIGH,
                settings=("clean_review_comments_visible",),
                scope=Scope.OBJECT_GRAPH,
                glossary_key="Visible Review Comments",
                parts=("word/comments.xml",),
                scanned_by_redaction=False,
            ),
            _comment_parts_inspect,
        ),
        FunctionProbe(
            ProbeSpec(
                id="container.comments_state",
                surface="commentsExtended/commentsIds resolved-comment state",
                category=Category.IDENTITY,
                default_severity=Severity.MEDIUM,
                settings=("clean_review_comments_hidden",),
                scope=Scope.OBJECT_GRAPH,
                glossary_key="Hidden/Resolved Review Comments",
                parts=("word/commentsExtended.xml",),
                scanned_by_redaction=False,
            ),
            _comments_extended_inspect,
        ),
        FunctionProbe(
            ProbeSpec(
                id="container.zip_entry_metadata",
                surface="ZIP entry metadata (timestamps, creator OS, order)",
                category=Category.CONTAINER,
                default_severity=Severity.MEDIUM,
                settings=("normalize_container",),
                scope=Scope.PACKAGE_PLAN,
                glossary_key="Container Normalization",
                parts=("(zip central directory)",),
            ),
            _zip_entry_metadata_inspect,
        ),
    ])
    return probes
