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
from ..opc.refs import still_attached
from ..opc.reltypes import is_ink_relationship_type
from ..opc.targets import (
    is_file_path as _is_file_path,
    is_internal_url as _is_internal_url,
    is_unc_path as _is_unc_path,
    is_user_path as _is_user_path,
)
from ..zip_postprocess import STANDARD_REL_PREFIXES
from ._util import HEADER_FOOTER_PART_PREFIXES, NS, part_xml
from .base import (
    Action,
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
    probes.append(HeadersFootersProbe())
    probes.extend(build_p6_probes())
    probes.extend(build_p7_probes())
    probes.extend(build_encryption_probes())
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


# -- headers and footers --------------------------------------------------

_W_NS = NS["w"]
_HEADER_FOOTER_PREFIXES = HEADER_FOOTER_PART_PREFIXES
#: The two ``w:sectPr`` children that point a section at a header/footer
#: part. They appear in the body's trailing ``w:sectPr`` *and* in every
#: paragraph-level ``w:pPr/w:sectPr`` of a multi-section document, and the
#: glossary document has sections of its own.
_SECTPR_REF_TAGS = (f"{{{_W_NS}}}headerReference", f"{{{_W_NS}}}footerReference")
_R_ID_ATTR = f"{{{NS['r']}}}id"


class HeadersFootersProbe:
    """Header and footer parts, and the section references that point at them.

    ``clean_headers_footers`` deletes the parts and (via ``_scrub_rels``)
    their relationships. Until P6 nothing deleted the ``w:headerReference``
    / ``w:footerReference`` elements that named them from the *stream*
    side: the object-graph hardener did it for the main document only, and
    on a path that skipped the hardener -- a bare ``rewrite_docx_zip``, or
    a glossary document, which the hardener's ``self.doc`` never reaches --
    the references survived their targets. That is a dangling ``r:id``,
    which ``validate_package`` fails an output on
    (``SECTPR_HEADER_REF_DANGLING``), so the scrub could produce a package
    its own gate rejects.

    Removing the reference rather than blanking it is what Word expects:
    a section with no ``headerReference`` inherits the previous section's
    header, or the default empty one for the first section.
    """

    id = "container.headers_footers"

    spec = ProbeSpec(
        id=id,
        surface="word/header*, word/footer* and their w:sectPr references",
        category=Category.CONTENT_LEAKAGE,
        default_severity=Severity.MEDIUM,
        settings=("clean_headers_footers",),
        scope=Scope.PACKAGE_PLAN,
        glossary_key="Headers & Footers",
        parts=_HEADER_FOOTER_PREFIXES,
        explanation=(
            "Headers and footers carry firm names, matter numbers and draft "
            "markings that the body text does not."
        ),
    )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        return _part_presence_inspect(_HEADER_FOOTER_PREFIXES, ())(pkg, ctx)

    def plan(self, zin, items, settings):
        """Resolve, from the ``.rels`` parts alone, which relationship ids
        in which part point at a header/footer this scrub removes."""
        from ..opc.names import part_key
        from ..opc.refs import rel_ids_targeting
        from .base import RemovalPlan

        plan = RemovalPlan()
        if not settings.clean_headers_footers:
            return plan
        targets = {
            part_key(item.filename) for item in items
            if part_key(item.filename).startswith(_HEADER_FOOTER_PREFIXES)
        }
        for source, rel_ids in rel_ids_targeting(zin, items, targets).items():
            plan.removed_header_refs.setdefault(source, set()).update(rel_ids)
        return plan

    def apply(self, editor, settings, plan, ctx) -> bool:
        if not settings.clean_headers_footers:
            return False
        rel_ids = plan.removed_header_refs.get(editor.name)
        if not rel_ids:
            return False
        root = editor.parse()
        if root is None:
            return False
        removed = 0
        for tag in _SECTPR_REF_TAGS:
            for element in list(root.iter(tag)):
                if element.get(_R_ID_ATTR) not in rel_ids:
                    continue
                parent = element.getparent()
                if parent is None or not still_attached(element, root):
                    continue
                parent.remove(element)
                removed += 1
        if not removed:
            return False
        editor.write(root)
        ctx.record(
            self.id,
            Action.REMOVED,
            part=editor.name,
            detail=f"{removed} section header/footer reference(s) to a removed part",
            locator_value="w:sectPr/w:headerReference | w:footerReference",
        )
        return True


# -- sensitivity labels ---------------------------------------------------

LABEL_INFO_PART = "docmetadata/labelinfo.xml"
LABEL_INFO_PREFIX = "docmetadata/"
CUSTOM_PROPS_PART = "docProps/custom.xml"


def _is_label_info_part(name: str) -> bool:
    return name.lower().startswith(LABEL_INFO_PREFIX)


def _label_info_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    from .docprops import is_sensitivity_label_property

    findings: List[ProbeFinding] = []
    parts = sorted(p.name for p in pkg.parts.values() if _is_label_info_part(p.name))
    if parts:
        tenants: List[str] = []
        for name in parts:
            root = pkg.xml_of(name)
            if root is None:
                continue
            for element in root.iter():
                for key, value in getattr(element, "attrib", {}).items():
                    if "siteid" in str(key).lower() and value:
                        tenants.append(str(value))
        findings.append(ProbeFinding(
            locator_kind=LocatorKind.ZIP_ENTRY,
            locator_value=LABEL_INFO_PREFIX,
            before=parts,
            count=len(parts),
            samples=ctx.sample(parts),
            identity_values=[("tenant", value) for value in sorted(set(tenants))],
            correlation_values=[("tenant_id", value) for value in sorted(set(tenants))],
            evidence=["Microsoft Information Protection label part"],
        ))
    root = part_xml(pkg, CUSTOM_PROPS_PART)
    if root is not None:
        labelled = [
            element.get("name") or ""
            for element in root
            if is_sensitivity_label_property(element.get("name") or "")
        ]
        if labelled:
            findings.append(ProbeFinding(
                part=CUSTOM_PROPS_PART,
                locator_kind=LocatorKind.XPATH,
                locator_value="op:property[@name='MSIP_Label_*']",
                before=sorted(labelled),
                count=len(labelled),
                samples=ctx.sample(sorted(labelled)),
                evidence=[f"{len(labelled)} MSIP label property/properties"],
            ))
    return findings


class SensitivityLabelsProbe:
    """``clean_sensitivity_labels`` (opt-in, R4).

    A Microsoft Information Protection label is the one metadata surface
    Marcut leaves alone by default. It names the Azure AD tenant
    (``SiteId``), the moment the label was applied (``SetDate``) and the
    labelling action (``ActionId``), so it is unambiguously identifying --
    but it is also the document's own classification, and downstream DLP,
    mail gateways and rights management may be enforcing it. Stripping it
    silently would turn a "Confidential" document into an unlabelled one,
    which is a policy decision an operator has to make rather than a
    privacy default. Off in every preset, including ``maximum``; enabled
    with ``--clean-sensitivity-labels``.

    While it is off, this probe reports the label as *preserved* and warns
    ``SENSITIVITY_LABEL_RETAINED``, and ``clean_custom_properties`` writes
    a reduced ``docProps/custom.xml`` keeping the ``MSIP_Label_*``
    properties instead of deleting the part (``CustomPropertiesProbe``
    below).
    """

    id = "container.sensitivity_labels"

    spec = ProbeSpec(
        id=id,
        surface="docMetadata/LabelInfo.xml and MSIP_Label_* custom properties",
        category=Category.IDENTITY,
        default_severity=Severity.HIGH,
        settings=("clean_sensitivity_labels",),
        scope=Scope.ZIP_STREAM,
        glossary_key="Sensitivity Labels",
        parts=(LABEL_INFO_PREFIX, CUSTOM_PROPS_PART),
        explanation=(
            "A sensitivity label names the tenant it was applied in, the account that "
            "applied it and the moment it happened."
        ),
    )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        findings = _label_info_inspect(pkg, ctx)
        if findings and not ctx.settings.clean_sensitivity_labels:
            ctx.warn(
                "SENSITIVITY_LABEL_RETAINED",
                "This document carries a Microsoft Information Protection label, "
                "which names the tenant and the account that applied it. It is kept "
                "so the document's own classification survives; enable "
                "--clean-sensitivity-labels to remove it.",
                ", ".join(str(f.locator_value) for f in findings),
            )
        return findings

    def plan(self, zin, items, settings):
        from .base import RemovalPlan

        plan = RemovalPlan()
        if not settings.clean_sensitivity_labels:
            return plan
        for item in items:
            if _is_label_info_part(item.filename):
                plan.removed_parts.add(item.filename)
        return plan

    def apply(self, editor, settings, plan, ctx) -> bool:
        del plan
        if not settings.clean_sensitivity_labels:
            return False
        if editor.name != CUSTOM_PROPS_PART:
            return False
        from .docprops import is_sensitivity_label_property

        root = editor.parse()
        if root is None:
            return False
        removed = 0
        for element in list(root):
            if is_sensitivity_label_property(element.get("name") or ""):
                root.remove(element)
                removed += 1
        if not removed:
            return False
        editor.write(root)
        ctx.record(
            self.id,
            Action.REMOVED,
            part=editor.name,
            detail=f"{removed} MSIP label property/properties",
            locator_value="op:property[@name='MSIP_Label_*']",
        )
        return True


class CustomPropertiesRetentionProbe:
    """``clean_custom_properties`` deepening (R4): keep the label behind.

    ``clean_custom_properties`` removes ``docProps/custom.xml`` outright,
    which took the ``MSIP_Label_*`` properties with it -- stripping the
    document's classification as a side effect of a *privacy* setting,
    with no way to ask for one without the other. When the labels setting
    is off and the part carries label properties, this probe keeps the
    part and writes a reduced copy holding only those properties; the plan
    phase's removal is withdrawn for it.

    It claims no setting of its own: it is the retention half of
    ``clean_custom_properties``, which ``LegacyZipProbe`` still owns.
    """

    id = "docprops.custom.label_retention"

    spec = ProbeSpec(
        id=id,
        surface="docProps/custom.xml MSIP label properties kept through a custom-property scrub",
        category=Category.CONTAINER,
        default_severity=Severity.INFO,
        settings=(),
        scope=Scope.ZIP_STREAM,
        parts=(CUSTOM_PROPS_PART,),
    )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        del pkg, ctx
        return []

    def plan(self, zin, items, settings):
        """Withdraw the part removal when a label would go down with it."""
        from ..xml_utils import _safe_fromstring
        from .base import RemovalPlan
        from .docprops import is_sensitivity_label_property

        plan = RemovalPlan()
        if settings.clean_sensitivity_labels or not settings.clean_custom_properties:
            return plan
        for item in items:
            if item.filename != CUSTOM_PROPS_PART:
                continue
            try:
                root = _safe_fromstring(zin.read(item.filename))
            except Exception:
                continue
            if any(
                is_sensitivity_label_property(element.get("name") or "")
                for element in root
            ):
                plan.retained_parts.add(CUSTOM_PROPS_PART)
        return plan

    def apply(self, editor, settings, plan, ctx) -> bool:
        if settings.clean_sensitivity_labels or not settings.clean_custom_properties:
            return False
        if editor.name != CUSTOM_PROPS_PART or CUSTOM_PROPS_PART not in plan.retained_parts:
            return False
        from .docprops import is_sensitivity_label_property

        root = editor.parse()
        if root is None:
            return False
        dropped = 0
        for element in list(root):
            if not is_sensitivity_label_property(element.get("name") or ""):
                root.remove(element)
                dropped += 1
        # ECMA-376 numbers custom properties from 2 (pid 0 and 1 are
        # reserved) and Word reads the part as a sequence: deleting the
        # properties in front of a label left it at pid 7 with nothing at
        # 2..6, which Word repairs. Renumber what survives.
        for index, element in enumerate(root, start=2):
            if element.get("pid") != str(index):
                element.set("pid", str(index))
        editor.write(root)
        ctx.record(
            self.id,
            Action.PRESERVED,
            part=editor.name,
            detail=(
                f"{dropped} custom property/properties removed; the "
                "MSIP_Label_* properties were kept with the part and "
                "renumbered from pid 2"
            ),
            locator_value=CUSTOM_PROPS_PART,
        )
        return True


def build_p6_probes() -> List[Any]:
    return [SensitivityLabelsProbe(), CustomPropertiesRetentionProbe()]

#: ``ds:schemaRef/@ds:uri`` lives in the custom-XML item-properties part.
_DS = "http://schemas.openxmlformats.org/officeDocument/2006/customXml"
_DS_URI = f"{{{_DS}}}uri"
_W_NS = NS["w"]


def _embedded_identifiers_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    """Report-only: two identifiers nothing else in the registry reports (P7).

    A glossary ``w:docPart``'s ``w:guid`` is generated once when the
    building block is created and travels with every document the block is
    pasted into -- an organization's shared template set gives every
    document from it the same handful of guids. A custom-XML
    ``ds:schemaRef/@ds:uri`` names the *schema* a data store binds to,
    which routinely identifies the line-of-business system (and often the
    customer) the document was generated from.
    """
    findings: List[ProbeFinding] = []
    guids: List[Tuple[str, str]] = []
    for part in sorted(pkg.parts.values(), key=lambda item: item.name):
        if not part.name.lower().startswith("word/glossary/"):
            continue
        root = pkg.xml_of(part.name)
        if root is None:
            continue
        for element in root.iter(f"{{{_W_NS}}}guid"):
            value = (element.get(f"{{{_W_NS}}}val") or "").strip()
            if value:
                guids.append((part.name, value))
    if guids:
        values = sorted({value for _part, value in guids})
        findings.append(ProbeFinding(
            part=guids[0][0],
            locator_kind=LocatorKind.ATTRIBUTE,
            locator_value="w:docPart/w:docPartPr/w:guid/@w:val",
            before=values,
            count=len(guids),
            samples=ctx.sample(values),
            category=Category.CORRELATION_IDS,
            evidence=[f"{len(values)} distinct building-block guid(s)"],
            correlation_values=[("doc_part_guid", value) for value in values],
        ))

    for part in sorted(pkg.parts.values(), key=lambda item: item.name):
        lowered = part.name.lower()
        if not (lowered.startswith("customxml/") and lowered.endswith(".xml")):
            continue
        root = pkg.xml_of(part.name)
        if root is None:
            continue
        uris = sorted({
            (element.get(_DS_URI) or "").strip()
            for element in root.iter()
            if (element.get(_DS_URI) or "").strip()
        })
        if not uris:
            continue
        findings.append(ProbeFinding(
            part=part.name,
            locator_kind=LocatorKind.ATTRIBUTE,
            locator_value="ds:schemaRef/@ds:uri",
            before=uris,
            count=len(uris),
            samples=ctx.sample(uris),
            category=Category.CORRELATION_IDS,
            evidence=[f"{len(uris)} custom-XML schema URI(s)"],
            correlation_values=[("custom_xml_schema", uri) for uri in uris],
        ))
    return findings


EMBEDDED_IDENTIFIERS_PROBE = FunctionProbe(
    ProbeSpec(
        id="container.embedded_identifiers",
        surface="glossary docPart guids and custom-XML schema URIs",
        category=Category.CORRELATION_IDS,
        default_severity=Severity.MEDIUM,
        # Report-only and setting-less: ``clean_glossary`` and
        # ``clean_custom_xml_parts`` already remove the parts these live
        # in; this probe exists so the inventory can *name* the
        # identifiers a reader would otherwise never see.
        scope=Scope.REPORT_ONLY,
        glossary_key="Custom Properties & Custom XML",
    ),
    _embedded_identifiers_inspect,
)


def build_p7_probes() -> List[Any]:
    return [EMBEDDED_IDENTIFIERS_PROBE]


# -- package encryption (coverage gap C) -----------------------------------


def encryption_finding(info) -> ProbeFinding:
    """The one finding an encrypted package yields, from a
    :class:`~marcut.docx_pkg.encryption.PackageEncryption`. Used by the
    inventory's encrypted-input path (an OLE-wrapped package never opens as
    an ``OpcPackage``, so no probe's ``inspect`` can run) and by
    :class:`EncryptionProbe.inspect` for the ZIP-entry case."""
    return ProbeFinding(
        part=None,
        locator_kind=LocatorKind.ZIP_ENTRY,
        locator_value="/".join(info.streams) if info.streams else "zip entries",
        before=info.summary(),
        count=1,
        severity=Severity.HIGH,
        category=Category.CONTAINER,
        evidence=info.evidence(),
        explanation=(
            "The package is password-protected. Every part inside it is "
            "ciphertext until the password is supplied, so nothing in it can "
            "be inspected or scrubbed; what is visible is the encryption "
            "scheme itself."
        ),
    )


class EncryptionProbe:
    """Report-only: is this package encrypted, and how.

    An Office-encrypted document is a Compound File wrapping the real
    package (``EncryptionInfo``, ``EncryptedPackage``, ``\x06DataSpaces``),
    so it never reaches a probe's ``inspect`` -- ``build_inventory`` detects
    it first and reports through :func:`encryption_finding`. This class
    owns the spec, and its own ``inspect`` covers the other shape: a ZIP
    package whose entries carry the ZIP encryption flag, which ``zipfile``
    lists but refuses to read.
    """

    id = "container.encryption"

    spec = ProbeSpec(
        id=id,
        surface="Package encryption (EncryptionInfo / EncryptedPackage, ZIP encryption flags)",
        category=Category.CONTAINER,
        default_severity=Severity.HIGH,
        settings=(),
        scope=Scope.REPORT_ONLY,
        glossary_key="Package Encryption",
        parts=("EncryptionInfo", "EncryptedPackage"),
        scanned_by_redaction=False,
        explanation=(
            "A password-protected package is ciphertext end to end: Marcut "
            "reports the scheme and refuses to scrub or redact it rather than "
            "produce an output it could not inspect."
        ),
    )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        from ..encryption import PackageEncryption

        flagged = sorted(
            part.name for part in pkg.parts.values()
            if getattr(part.zip_meta, "flag_bits", 0) & 0x1
        )
        if not flagged:
            return []
        info = PackageEncryption(
            container="zip_entry", kind="zip", encrypted_entries=flagged,
        )
        ctx.warn(
            "PACKAGE_ENCRYPTED",
            "The package carries ZIP-encrypted entries; they cannot be read without a password.",
            ", ".join(flagged[:5]),
        )
        return [encryption_finding(info)]


ENCRYPTION_PROBE = EncryptionProbe()


def build_encryption_probes() -> List[Any]:
    return [ENCRYPTION_PROBE]
