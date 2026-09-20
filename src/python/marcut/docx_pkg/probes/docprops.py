"""Probes for ``docProps/`` -- core, extended (app) and custom properties.

All three are table-driven: one row per ``MetadataCleaningSettings`` field,
a shared ``inspect`` closure per family. Adding a property means adding a
row, not a class.
"""

from __future__ import annotations

from typing import Any, Callable, List, Optional, Tuple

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
                scope=Scope.OBJECT_GRAPH,
                glossary_key=glossary,
                parts=(CORE_PART,),
            ),
            _core_inspect(path, category),
        ))
    for setting, probe_id, tags, surface, glossary, category, severity in APP_PROPERTIES:
        probes.append(FunctionProbe(
            ProbeSpec(
                id=probe_id,
                surface=f"docProps/app.xml {surface}",
                category=category,
                default_severity=severity,
                settings=(setting,),
                scope=Scope.OBJECT_GRAPH,
                glossary_key=glossary,
                parts=(APP_PART,),
            ),
            _app_inspect(tags, category),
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
    return probes
