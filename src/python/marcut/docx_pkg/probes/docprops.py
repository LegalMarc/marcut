"""Probes for ``docProps/`` -- core, extended (app) and custom properties.

All three are table-driven: one row per ``MetadataCleaningSettings`` field,
a shared ``inspect`` closure per family. Adding a property means adding a
row, not a class.
"""

from __future__ import annotations

from typing import Any, Callable, List, Optional, Tuple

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
from ._util import APP_PART, CORE_PART, CUSTOM_PART, NS, part_xml

#: ``(setting, probe id, ElementPath, surface, glossary key, category, severity)``
CORE_PROPERTIES: Tuple[Tuple[str, str, str, str, Optional[str], Category, Severity], ...] = (
    ("clean_author", "docprops.core.creator", "dc:creator", "dc:creator",
     "Author", Category.IDENTITY, Severity.CRITICAL),
    ("clean_last_modified_by", "docprops.core.last_modified_by", "cp:lastModifiedBy",
     "cp:lastModifiedBy", "Last Modified By", Category.IDENTITY, Severity.CRITICAL),
    ("clean_title", "docprops.core.title", "dc:title", "dc:title",
     "Title", Category.CONTENT_LEAKAGE, Severity.MEDIUM),
    ("clean_subject", "docprops.core.subject", "dc:subject", "dc:subject",
     "Subject", Category.CONTENT_LEAKAGE, Severity.MEDIUM),
    ("clean_keywords", "docprops.core.keywords", "cp:keywords", "cp:keywords",
     "Keywords", Category.CONTENT_LEAKAGE, Severity.MEDIUM),
    ("clean_comments", "docprops.core.description", "dc:description", "dc:description",
     "Comments", Category.CONTENT_LEAKAGE, Severity.MEDIUM),
    ("clean_category", "docprops.core.category", "cp:category", "cp:category",
     "Category", Category.CONTENT_LEAKAGE, Severity.LOW),
    ("clean_content_status", "docprops.core.content_status", "cp:contentStatus",
     "cp:contentStatus", "Content Status", Category.CONTENT_LEAKAGE, Severity.LOW),
    ("clean_created_date", "docprops.core.created", "dcterms:created", "dcterms:created",
     "Created Date", Category.TIMESTAMPS, Severity.HIGH),
    ("clean_modified_date", "docprops.core.modified", "dcterms:modified", "dcterms:modified",
     "Modified Date", Category.TIMESTAMPS, Severity.HIGH),
    ("clean_last_printed", "docprops.core.last_printed", "cp:lastPrinted", "cp:lastPrinted",
     "Last Printed", Category.TIMESTAMPS, Severity.MEDIUM),
    ("clean_revision_number", "docprops.core.revision", "cp:revision", "cp:revision",
     "Revision Number", Category.SOFTWARE_DEVICE, Severity.LOW),
    ("clean_identifier", "docprops.core.identifier", "dc:identifier", "dc:identifier",
     "Identifier", Category.CORRELATION_IDS, Severity.MEDIUM),
    ("clean_language", "docprops.core.language", "dc:language", "dc:language",
     "Language", Category.SOFTWARE_DEVICE, Severity.LOW),
    ("clean_version", "docprops.core.version", "cp:version", "cp:version",
     "Version", Category.SOFTWARE_DEVICE, Severity.LOW),
)

#: ``(setting, probe id, element local names, surface, glossary key, category, severity)``
APP_PROPERTIES: Tuple[
    Tuple[str, str, Tuple[str, ...], str, Optional[str], Category, Severity], ...
] = (
    ("clean_company", "docprops.app.company", ("Company",), "Company",
     "Company", Category.ORGANIZATION, Severity.HIGH),
    ("clean_manager", "docprops.app.manager", ("Manager",), "Manager",
     "Manager", Category.IDENTITY, Severity.HIGH),
    ("clean_total_editing_time", "docprops.app.total_time", ("TotalTime",), "TotalTime",
     "Total Editing Time", Category.TIMESTAMPS, Severity.LOW),
    ("clean_application", "docprops.app.application", ("Application",), "Application",
     "Application", Category.SOFTWARE_DEVICE, Severity.MEDIUM),
    ("clean_app_version", "docprops.app.app_version", ("AppVersion",), "AppVersion",
     "App Version", Category.SOFTWARE_DEVICE, Severity.LOW),
    ("clean_template", "docprops.app.template", ("Template",), "Template",
     "Template", Category.LOCATIONS_PATHS, Severity.HIGH),
    ("clean_hyperlink_base", "docprops.app.hyperlink_base", ("HyperlinkBase",),
     "HyperlinkBase", "Hyperlink Base", Category.LOCATIONS_PATHS, Severity.HIGH),
    ("clean_statistics", "docprops.app.statistics",
     ("Words", "Characters", "CharactersWithSpaces", "Lines", "Paragraphs", "Pages",
      "HeadingPairs", "TitlesOfParts"),
     "document statistics", "Document Statistics", Category.CONTENT_LEAKAGE, Severity.LOW),
    ("clean_doc_security", "docprops.app.doc_security", ("DocSecurity",), "DocSecurity",
     "Document Security", Category.CONTAINER, Severity.LOW),
    ("clean_scale_crop", "docprops.app.scale_crop", ("ScaleCrop",), "ScaleCrop",
     "Thumbnail Settings", Category.SOFTWARE_DEVICE, Severity.INFO),
    ("clean_links_up_to_date", "docprops.app.links_up_to_date", ("LinksUpToDate",),
     "LinksUpToDate", "Links Up-to-Date Flag", Category.SOFTWARE_DEVICE, Severity.INFO),
    ("clean_shared_doc", "docprops.app.shared_doc", ("SharedDoc",), "SharedDoc",
     "Shared Document Flag", Category.SOFTWARE_DEVICE, Severity.INFO),
    ("clean_hyperlinks_changed", "docprops.app.hyperlinks_changed", ("HyperlinksChanged",),
     "HyperlinksChanged", "Hyperlinks Changed Flag", Category.SOFTWARE_DEVICE, Severity.INFO),
)

_IDENTITY_CATEGORIES = {Category.IDENTITY, Category.ORGANIZATION}

#: ``docProps/app.xml`` elements that name the producing software. Carried
#: on the finding so the inventory can fingerprint a *nested* package's
#: producer, which no scan of the outer package can see (Q2).
_SOFTWARE_TAGS = frozenset({"Application", "AppVersion"})


def _core_inspect(path: str, category: Category) -> Callable[[Any, InspectContext], List[ProbeFinding]]:
    def inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
        root = part_xml(pkg, CORE_PART)
        if root is None:
            return []
        findings: List[ProbeFinding] = []
        for element in root.findall(path, namespaces=NS):
            value = (element.text or "").strip()
            if not value:
                continue
            finding = ProbeFinding(
                part=CORE_PART,
                locator_kind=LocatorKind.XPATH,
                locator_value=path,
                before=ctx.bounded(value),
                count=1,
                # F20: cheap, concrete evidence -- the element that carried
                # the value -- rather than leaving it empty.
                evidence=[path],
            )
            if category in _IDENTITY_CATEGORIES:
                kind = "email" if "@" in value else "person"
                finding.identity_values = [(kind, value)]
            if category is Category.TIMESTAMPS:
                finding.timeline_values = [(path.split(":")[-1], value)]
            findings.append(finding)
        return findings

    return inspect


def _app_inspect(tags: Tuple[str, ...], category: Category) -> Callable[[Any, InspectContext], List[ProbeFinding]]:
    def inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
        root = part_xml(pkg, APP_PART)
        if root is None:
            return []
        findings: List[ProbeFinding] = []
        for tag in tags:
            for element in root.findall(f".//ep:{tag}", namespaces=NS):
                value = (element.text or "").strip()
                if not value and len(element) == 0:
                    continue
                if not value:
                    # Container elements (HeadingPairs/TitlesOfParts) carry
                    # their content in children, not text.
                    value = " | ".join(
                        (child.text or "").strip()
                        for child in element.iter()
                        if (child.text or "").strip()
                    )
                    if not value:
                        continue
                finding = ProbeFinding(
                    part=APP_PART,
                    locator_kind=LocatorKind.XPATH,
                    locator_value=f"ep:{tag}",
                    before=ctx.bounded(value),
                    count=1,
                    # F20: cheap, concrete evidence -- the element name.
                    evidence=[f"ep:{tag}"],
                )
                if tag in _SOFTWARE_TAGS:
                    finding.software_values = [(tag, value)]
                if category is Category.ORGANIZATION:
                    finding.identity_values = [("org", value)]
                elif category is Category.IDENTITY:
                    finding.identity_values = [("person", value)]
                elif category is Category.LOCATIONS_PATHS:
                    finding.location_values = [value]
                findings.append(finding)
        return findings

    return inspect


def _custom_properties_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    """``docProps/custom.xml`` entries plus the ``customXml/`` data store."""
    findings: List[ProbeFinding] = []
    root = part_xml(pkg, CUSTOM_PART)
    if root is not None:
        entries = []
        for element in root:
            name = element.get("name") or ""
            value = " ".join(
                (child.text or "").strip() for child in element.iter() if (child.text or "")
            ).strip()
            if name:
                entries.append(f"{name}={value}" if value else name)
        if entries:
            findings.append(ProbeFinding(
                part=CUSTOM_PART,
                locator_kind=LocatorKind.ZIP_ENTRY,
                locator_value=CUSTOM_PART,
                before=ctx.bounded("; ".join(entries)),
                count=len(entries),
                samples=ctx.sample(entries),
                evidence=[f"{len(entries)} custom property/properties"],
            ))
    custom_xml = sorted(p.name for p in pkg.parts_with_prefix("customxml/"))
    if custom_xml:
        findings.append(ProbeFinding(
            part=None,
            locator_kind=LocatorKind.ZIP_ENTRY,
            locator_value="customXml/",
            before=custom_xml,
            count=len(custom_xml),
            samples=ctx.sample(custom_xml),
            evidence=["custom XML data store parts"],
        ))
    return findings


# -- scrub (P8: moved out of ``MetadataHardener.scrub_metadata``) ----------
#
# These two closures are the whole of what the object graph used to do to
# ``docProps``. The behavior is deliberately identical, element for
# element: the six statistics elements the hardener zeroed are zeroed here
# and the two it never touched (``HeadingPairs``/``TitlesOfParts``, which
# the inspect table does report) are still left alone; ``cp:revision`` is
# set to "1" rather than removed, as Word expects the element to exist.


def _core_apply(setting: str, path: str):
    """Remove one ``docProps/core.xml`` element, or reset the revision."""

    def apply(spec, editor, settings, plan, ctx) -> bool:
        del plan
        if not getattr(settings, setting, False) or editor.name != CORE_PART:
            return False
        try:
            root = editor.parse()
            if root is None:
                return False
            changed = 0
            for element in root.findall(path, namespaces=NS):
                if path == "cp:revision":
                    if (element.text or "") != "1":
                        element.text = "1"
                        changed += 1
                    continue
                parent = element.getparent()
                if parent is not None:
                    parent.remove(element)
                    changed += 1
            if not changed:
                return False
            editor.write(root)
        except Exception as exc:
            ctx.warn(
                "CORE_PROPS_CLEAN_FAILED",
                "Core document properties (docProps/core.xml) could not be cleaned.",
                str(exc),
            )
            ctx.record(spec.id, Action.FAILED, part=CORE_PART, detail=str(exc))
            return False
        ctx.record(
            spec.id,
            Action.REPLACED if path == "cp:revision" else Action.REMOVED,
            part=CORE_PART,
            locator_value=path,
            detail=f"{changed} {path} element(s)",
        )
        return True

    return apply


#: ``docProps/app.xml`` elements the hardener reset to a fixed value
#: instead of removing -- a missing ``DocSecurity`` reads differently to
#: Word than a zeroed one.
_APP_RESET_VALUES = {
    "TotalTime": "0",
    "Words": "0", "Characters": "0", "CharactersWithSpaces": "0",
    "Lines": "0", "Paragraphs": "0", "Pages": "0",
    "DocSecurity": "0",
    "ScaleCrop": "false", "LinksUpToDate": "false",
    "SharedDoc": "false", "HyperlinksChanged": "false",
}


#: ``clean_statistics`` reports eight elements and scrubs six. Word
#: rebuilds ``HeadingPairs``/``TitlesOfParts`` from the document on its
#: next save, and each is a ``vt:vector`` of part titles rather than a
#: count -- removing them is a structural edit the object-graph pass never
#: made, so the move does not make it either. They stay reported and
#: unscrubbed, which the inventory shows as ``preserved``.
_APP_NOT_SCRUBBED = frozenset({"HeadingPairs", "TitlesOfParts"})


def _app_apply(setting: str, tags: Tuple[str, ...]):
    """Remove or reset the ``docProps/app.xml`` elements of one family."""

    tags = tuple(tag for tag in tags if tag not in _APP_NOT_SCRUBBED)

    def apply(spec, editor, settings, plan, ctx) -> bool:
        del plan
        if not tags or not getattr(settings, setting, False):
            return False
        if editor.name != APP_PART:
            return False
        try:
            root = editor.parse()
            if root is None:
                return False
            changed = 0
            for tag in tags:
                reset = _APP_RESET_VALUES.get(tag)
                for element in list(root.findall(f".//ep:{tag}", namespaces=NS)):
                    if reset is not None:
                        if (element.text or "") != reset:
                            element.text = reset
                            changed += 1
                        continue
                    parent = element.getparent()
                    if parent is not None:
                        parent.remove(element)
                        changed += 1
            if not changed:
                return False
            editor.write(root)
        except Exception as exc:
            ctx.warn(
                "APP_PROPS_CLEAN_FAILED",
                "Extended document properties (docProps/app.xml) could not be cleaned.",
                str(exc),
            )
            ctx.record(spec.id, Action.FAILED, part=APP_PART, detail=str(exc))
            return False
        ctx.record(
            spec.id, Action.REMOVED, part=APP_PART,
            locator_value="|".join(tags),
            detail=f"{changed} element(s)",
        )
        return True

    return apply


def build_probes() -> List[FunctionProbe]:
    """Every ``docProps`` probe, ready for registration."""
    probes: List[FunctionProbe] = []
    for setting, probe_id, path, surface, glossary, category, severity in CORE_PROPERTIES:
        probes.append(FunctionProbe(
            ProbeSpec(
                id=probe_id,
                surface=f"docProps/core.xml {surface}",
                category=category,
                default_severity=severity,
                settings=(setting,),
                scope=Scope.ZIP_STREAM,
                glossary_key=glossary,
                parts=(CORE_PART,),
            ),
            _core_inspect(path, category),
            _core_apply(setting, path),
        ))
    for setting, probe_id, tags, surface, glossary, category, severity in APP_PROPERTIES:
        probes.append(FunctionProbe(
            ProbeSpec(
                id=probe_id,
                surface=f"docProps/app.xml {surface}",
                category=category,
                default_severity=severity,
                settings=(setting,),
                scope=Scope.ZIP_STREAM,
                glossary_key=glossary,
                parts=(APP_PART,),
            ),
            _app_inspect(tags, category),
            _app_apply(setting, tags),
        ))
    probes.append(FunctionProbe(
        ProbeSpec(
            id="docprops.custom",
            surface="docProps/custom.xml and customXml/ data store",
            category=Category.CORRELATION_IDS,
            default_severity=Severity.MEDIUM,
            settings=("clean_custom_properties",),
            scope=Scope.PACKAGE_PLAN,
            glossary_key="Custom Properties & Custom XML",
            parts=(CUSTOM_PART, "customXml/"),
        ),
        _custom_properties_inspect,
    ))
    probes.extend(build_p6_probes())
    return probes


# =========================================================================
# P6: extended Dublin Core, and typed custom-property recognition
# =========================================================================

#: The ``docProps/core.xml`` elements beyond the fifteen the object-graph
#: pass already handles. Word writes almost none of them, so a value in one
#: is the fingerprint of the document-management system that did -- and
#: those systems put the owning firm, the record class and the retention
#: dates here. ``(ElementPath, category)``.
EXTENDED_CORE_PROPERTIES: Tuple[Tuple[str, Category], ...] = (
    ("dc:rights", Category.ORGANIZATION),
    ("dc:publisher", Category.ORGANIZATION),
    ("dc:type", Category.CONTENT_LEAKAGE),
    ("dc:format", Category.SOFTWARE_DEVICE),
    ("dc:source", Category.LOCATIONS_PATHS),
    ("dc:relation", Category.LOCATIONS_PATHS),
    ("dc:coverage", Category.CONTENT_LEAKAGE),
    ("dcterms:issued", Category.TIMESTAMPS),
    ("dcterms:available", Category.TIMESTAMPS),
    ("dcterms:valid", Category.TIMESTAMPS),
    ("cp:contentType", Category.CONTENT_LEAKAGE),
)

#: Custom-property name prefixes that identify a *typed* property family
#: rather than something the author typed: ``(prefix, kind, category)``.
#: Matched case-insensitively on the property name.
TYPED_CUSTOM_PROPERTY_PREFIXES: Tuple[Tuple[str, str, Category], ...] = (
    ("msip_label_", "sensitivity_label", Category.IDENTITY),
    ("_dlc_docid", "sharepoint_document_id", Category.CORRELATION_IDS),
    ("contenttypeid", "sharepoint_content_type", Category.CORRELATION_IDS),
    ("linktarget", "linked_location", Category.LOCATIONS_PATHS),
    ("_activity", "sharepoint_activity", Category.CORRELATION_IDS),
)

#: ``MSIP_Label_<guid>_SiteId`` is the Azure AD tenant; ``SetDate`` is when
#: the label was applied. Suffix -> what it means, for the observation.
MSIP_SUFFIX_MEANING = {
    "siteid": ("tenant", Category.IDENTITY),
    "setdate": ("labelled", Category.TIMESTAMPS),
    "name": ("label", Category.CONTENT_LEAKAGE),
    "actionid": ("labelling action", Category.CORRELATION_IDS),
    "enabled": ("label enabled", Category.CONTAINER),
    "method": ("label method", Category.CONTAINER),
    "contentbits": ("label markings", Category.CONTAINER),
}


def is_sensitivity_label_property(name: str) -> bool:
    """Is this custom property part of a Microsoft Information Protection label?"""
    return (name or "").lower().startswith("msip_label_")


def classify_custom_property(name: str) -> Optional[Tuple[str, Category]]:
    """``(kind, category)`` for a recognized typed custom property, else ``None``."""
    lowered = (name or "").lower()
    for prefix, kind, category in TYPED_CUSTOM_PROPERTY_PREFIXES:
        if lowered.startswith(prefix):
            if kind == "sensitivity_label":
                suffix = lowered.rpartition("_")[2]
                meaning, msip_category = MSIP_SUFFIX_MEANING.get(
                    suffix, ("label", Category.CONTENT_LEAKAGE)
                )
                return f"sensitivity_label ({meaning})", msip_category
            return kind, category
    return None


def _extended_core_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    root = part_xml(pkg, CORE_PART)
    if root is None:
        return []
    findings: List[ProbeFinding] = []
    for path, category in EXTENDED_CORE_PROPERTIES:
        for element in root.findall(path, namespaces=NS):
            value = (element.text or "").strip()
            if not value:
                continue
            finding = ProbeFinding(
                part=CORE_PART,
                locator_kind=LocatorKind.XPATH,
                locator_value=path,
                before=ctx.bounded(value),
                count=1,
                category=category,
                evidence=[path],
            )
            if category is Category.ORGANIZATION:
                finding.identity_values = [("org", value)]
            elif category is Category.LOCATIONS_PATHS:
                finding.location_values = [value]
            elif category is Category.TIMESTAMPS:
                finding.timeline_values = [(path.split(":")[-1], value)]
            findings.append(finding)
    return findings


def _typed_custom_properties_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    """Report-only: which custom properties are a *recognized* system's."""
    root = part_xml(pkg, CUSTOM_PART)
    if root is None:
        return []
    findings: List[ProbeFinding] = []
    for element in root:
        name = element.get("name") or ""
        classified = classify_custom_property(name)
        if classified is None:
            continue
        kind, category = classified
        value = " ".join(
            (child.text or "").strip() for child in element.iter() if (child.text or "")
        ).strip()
        finding = ProbeFinding(
            part=CUSTOM_PART,
            locator_kind=LocatorKind.XPATH,
            locator_value=f"op:property[@name='{name}']",
            before=ctx.bounded(f"{name}={value}" if value else name),
            count=1,
            category=category,
            evidence=[kind],
        )
        if kind.startswith("sensitivity_label"):
            # ``MSIP_Label_<guid>_<suffix>``: the guid identifies the label
            # policy, which is per-tenant and correlates every document
            # classified under it.
            label_guid = name.split("_")[2] if len(name.split("_")) > 2 else ""
            if label_guid:
                finding.correlation_values.append(("sensitivity_label_id", label_guid))
        elif value:
            finding.correlation_values.append((kind, value))
        if category is Category.IDENTITY and value:
            finding.identity_values = [("tenant", value)]
            finding.correlation_values.append(("tenant_id", value))
        elif category is Category.TIMESTAMPS and value:
            finding.timeline_values = [("sensitivity_label", value)]
        elif category is Category.LOCATIONS_PATHS and value:
            finding.location_values = [value]
        findings.append(finding)
    return findings


class ExtendedDublinCoreProbe:
    """``clean_dublin_core_extended``: the core properties Word never writes."""

    id = "docprops.core.dublin_core_extended"

    spec = ProbeSpec(
        id=id,
        surface="docProps/core.xml dc:rights/publisher/type/source/relation and dcterms dates",
        category=Category.ORGANIZATION,
        default_severity=Severity.MEDIUM,
        settings=("clean_dublin_core_extended",),
        scope=Scope.ZIP_STREAM,
        glossary_key="Extended Dublin Core",
        parts=(CORE_PART,),
        explanation=(
            "A value in one of these is the fingerprint of the document-management "
            "system that wrote it, along with the firm and record class it recorded."
        ),
    )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        return _extended_core_inspect(pkg, ctx)

    def apply(self, editor, settings, plan, ctx) -> bool:
        del plan
        if not settings.clean_dublin_core_extended or editor.name != CORE_PART:
            return False
        root = editor.parse()
        if root is None:
            return False
        removed: List[str] = []
        for path, _category in EXTENDED_CORE_PROPERTIES:
            for element in root.findall(path, namespaces=NS):
                parent = element.getparent()
                if parent is not None:
                    parent.remove(element)
                    removed.append(path)
        if not removed:
            return False
        editor.write(root)
        ctx.record(
            self.id,
            Action.REMOVED,
            part=editor.name,
            detail=", ".join(sorted(set(removed))),
            locator_value="docProps/core.xml extended properties",
        )
        return True


class TypedCustomPropertiesProbe:
    """Report-only: recognize the typed custom-property families.

    ``clean_custom_properties`` removes the whole part; this probe exists
    so the report can say *what* was in it -- an MSIP sensitivity label,
    a SharePoint document id, a content type -- rather than "27 custom
    properties". It names ``clean_custom_properties`` as its setting so
    the registry's parity check pairs it with the scrub that acts on the
    surface, and has no ``apply`` of its own.
    """

    id = "docprops.custom.typed"

    spec = ProbeSpec(
        id=id,
        surface="docProps/custom.xml recognized typed property families",
        category=Category.CORRELATION_IDS,
        default_severity=Severity.MEDIUM,
        settings=("clean_custom_properties",),
        scope=Scope.REPORT_ONLY,
        glossary_key="Custom Properties & Custom XML",
        parts=(CUSTOM_PART,),
    )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        return _typed_custom_properties_inspect(pkg, ctx)


def build_p6_probes() -> List[Any]:
    return [ExtendedDublinCoreProbe(), TypedCustomPropertiesProbe()]
