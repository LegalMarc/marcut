"""Probes for surfaces that live inside story parts.

Story parts are the document body plus headers, footers, footnotes,
endnotes and comments -- the parts that carry runs. Every probe here walks
those parts once through :func:`~marcut.docx_pkg.probes._util.story_roots`,
which reads from the package's bounded XML cache.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Tuple

from ._util import NS, local_name, story_roots, xml_parts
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

_W = NS["w"]
_WP = NS["wp"]
_MC = NS["mc"]

#: Revision elements ``clean_track_changes`` governs.
REVISION_TAGS = (
    "ins", "del", "moveFrom", "moveTo", "rPrChange", "pPrChange", "tblPrChange",
    "trPrChange", "tcPrChange", "sectPrChange", "cellIns", "cellDel", "cellMerge",
    "numberingChange", "customXmlInsRangeStart", "customXmlDelRangeStart",
)

_KNOWN_NAMESPACES = {
    NS["w"], NS["r"], NS["a"], NS["wp"], NS["mc"],
    "http://schemas.openxmlformats.org/package/2006/metadata/core-properties",
    "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties",
    "http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes",
    "http://purl.org/dc/elements/1.1/",
    "http://purl.org/dc/terms/",
    "http://www.w3.org/XML/1998/namespace",
    "http://www.w3.org/2001/XMLSchema-instance",
}
_MS_NAMESPACE_PREFIXES = (
    "http://schemas.microsoft.com/office/word/",
    "http://schemas.microsoft.com/office/",
)

_HIDDEN_TAGS = ("vanish", "specVanish", "webHidden")


def _count_findings(
    scan: Callable[[Any], List[str]], *, locator: str
) -> Callable[[Any, InspectContext], List[ProbeFinding]]:
    """Build an inspect that runs ``scan(root)`` on every story part."""

    def inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
        findings: List[ProbeFinding] = []
        for part, root in story_roots(pkg):
            hits = scan(root)
            if not hits:
                continue
            # Nit: ``before`` already carries the sampled hits; setting
            # ``samples`` to the same call's result duplicates the identical
            # payload a second time in the emitted JSON for no reason.
            # ``ctx.sample`` truncates/bounds, so calling it once and
            # reusing the result (rather than computing it twice) is also
            # cheaper and guarantees the two can never disagree.
            sample = ctx.sample(hits)
            findings.append(ProbeFinding(
                part=part.name,
                locator_kind=LocatorKind.XPATH,
                locator_value=locator,
                before=sample,
                count=len(hits),
            ))
        return findings

    return inspect


def _track_changes_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    findings: List[ProbeFinding] = []
    for part, root in story_roots(pkg):
        authors: List[str] = []
        # (date, author) pairs, in document order, so each timeline event
        # can carry its actor (F6) instead of two unrelated flat lists.
        dated_events: List[Tuple[str, Optional[str]]] = []
        total = 0
        for element in root.iter():
            if local_name(element.tag) not in REVISION_TAGS:
                continue
            if not isinstance(element.tag, str) or not element.tag.startswith(f"{{{_W}}}"):
                continue
            total += 1
            author = element.get(f"{{{_W}}}author")
            date = element.get(f"{{{_W}}}date")
            if author:
                authors.append(author)
            if date:
                dated_events.append((date, author or None))
        if not total:
            continue
        unique_authors = sorted(set(authors))
        findings.append(ProbeFinding(
            part=part.name,
            locator_kind=LocatorKind.XPATH,
            locator_value="w:ins | w:del | w:*Change",
            before={"revisions": total, "authors": unique_authors},
            count=total,
            samples=ctx.sample(unique_authors),
            identity_values=[("person", a) for a in unique_authors],
            timeline_values=[
                ("revision", date, author) for date, author in dated_events[: ctx.max_samples]
            ],
        ))
    return findings


def _hidden_text_scan(root) -> List[str]:
    hits = []
    for run in root.iter(f"{{{_W}}}r"):
        rpr = run.find(f"{{{_W}}}rPr")
        if rpr is None:
            continue
        if any(rpr.find(f"{{{_W}}}{tag}") is not None for tag in _HIDDEN_TAGS):
            text = "".join(
                (t.text or "") for t in run.iter(f"{{{_W}}}t")
            ).strip()
            hits.append(text or "(hidden run with no text)")
    return hits


def _invisible_objects_scan(root) -> List[str]:
    hits = []
    for element in root.iter():
        style = (element.get("style") or "").lower()
        visibility = (element.get("visibility") or "").lower()
        display = (element.get("display") or "").lower()
        if (
            "visibility:hidden" in style
            or "visibility: hidden" in style
            or "display:none" in style
            or "mso-hide:all" in style
            or visibility == "hidden"
            or display == "none"
        ):
            hits.append(local_name(element.tag))
    return hits


def _alt_text_scan(root) -> List[str]:
    hits = []
    for element in root.iter(f"{{{_WP}}}docPr"):
        for attribute in ("descr", "title", "name"):
            value = element.get(attribute)
            if value:
                hits.append(f"{attribute}={value}")
    return hits


def _data_bindings_scan(root) -> List[str]:
    return [
        binding.get(f"{{{_W}}}xpath") or "w:dataBinding"
        for binding in root.iter(f"{{{_W}}}dataBinding")
    ]


def _form_defaults_scan(root) -> List[str]:
    hits = []
    for tag in ("default", "result"):
        for element in root.iter(f"{{{_W}}}{tag}"):
            hits.append(f"w:{tag}={element.get(f'{{{_W}}}val') or ''}")
    return hits


def _language_settings_scan(root) -> List[str]:
    values = []
    for element in root.iter(f"{{{_W}}}lang"):
        value = " ".join(f"{local_name(k)}={v}" for k, v in element.attrib.items())
        values.append(value or "w:lang")
    return values


def _alternate_content_scan(root) -> List[str]:
    return [
        "mc:AlternateContent"
        for _ in root.iter(f"{{{_MC}}}AlternateContent")
    ]


def _watermarks_scan(root) -> List[str]:
    hits = []
    for element in root.iter():
        attrs = " ".join(str(v) for v in getattr(element, "attrib", {}).values()).lower()
        if "powerpluswatermarkobject" in attrs or "watermark" in attrs:
            hits.append(local_name(element.tag))
    return hits


def _ink_elements_scan(root) -> List[str]:
    hits = []
    for element in root.iter():
        name = local_name(element.tag).lower()
        if name.startswith("ink"):
            hits.append(local_name(element.tag))
    return hits


def _hyperlink_elements_scan(root) -> List[str]:
    hits = []
    for element in root.iter(f"{{{_W}}}hyperlink"):
        anchor = element.get(f"{{{_W}}}anchor") or ""
        tooltip = element.get(f"{{{_W}}}tooltip") or ""
        hits.append(f"anchor={anchor} tooltip={tooltip}".strip())
    return hits


def _namespace_inspect(microsoft: bool) -> Callable[[Any, InspectContext], List[ProbeFinding]]:
    """Namespaces in use across every XML part, split MS vs. other-unknown."""

    def inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
        seen: Dict[str, int] = {}
        for _part, root in xml_parts(pkg):
            for element in root.iter():
                tag = element.tag
                if not isinstance(tag, str) or not tag.startswith("{"):
                    continue
                namespace = tag[1:].partition("}")[0]
                if namespace in _KNOWN_NAMESPACES:
                    continue
                is_ms = namespace.startswith(_MS_NAMESPACE_PREFIXES)
                if is_ms != microsoft:
                    continue
                seen[namespace] = seen.get(namespace, 0) + 1
        if not seen:
            return []
        namespaces = sorted(seen)
        return [ProbeFinding(
            locator_kind=LocatorKind.XPATH,
            locator_value="(namespace scan)",
            before=namespaces,
            count=sum(seen.values()),
            samples=ctx.sample(namespaces),
            evidence=[f"{ns} x{seen[ns]}" for ns in namespaces[: ctx.max_samples]],
        )]

    return inspect


#: ``(probe id, setting, surface, glossary, category, severity, locator, scan)``
_SCAN_PROBES: Tuple[Tuple[str, str, str, str, Category, Severity, str, Callable], ...] = (
    ("story.hidden_text", "clean_hidden_text", "Runs marked hidden", "Hidden Text",
     Category.CONTENT_LEAKAGE, Severity.HIGH, "w:r/w:rPr/w:vanish", _hidden_text_scan),
    ("story.invisible_objects", "clean_invisible_objects", "Shapes hidden by style",
     "Invisible Objects", Category.CONTENT_LEAKAGE, Severity.MEDIUM, "@style", _invisible_objects_scan),
    ("story.alt_text", "clean_alt_text", "Drawing alt text and names", "Alt Text on Images",
     Category.CONTENT_LEAKAGE, Severity.MEDIUM, "wp:docPr/@descr", _alt_text_scan),
    ("story.data_bindings", "clean_data_bindings", "Content-control data bindings",
     "Data Bindings", Category.CORRELATION_IDS, Severity.MEDIUM, "w:dataBinding", _data_bindings_scan),
    ("story.form_defaults", "clean_form_defaults", "Form-field default/result values",
     "Form Field Defaults", Category.CONTENT_LEAKAGE, Severity.LOW, "w:default | w:result",
     _form_defaults_scan),
    ("story.language_settings", "clean_language_settings", "Run/paragraph language tags",
     "Language Settings", Category.SOFTWARE_DEVICE, Severity.LOW, "w:lang", _language_settings_scan),
    ("story.alternate_content", "clean_alternate_content", "mc:AlternateContent blocks",
     "Nuclear Option: Alternate Content Blocks", Category.CONTAINER, Severity.LOW,
     "mc:AlternateContent", _alternate_content_scan),
    ("story.watermarks", "clean_watermarks", "Watermark shapes", "Watermarks",
     Category.CONTENT_LEAKAGE, Severity.LOW, "(watermark shape scan)", _watermarks_scan),
    ("story.ink_elements", "clean_ink_annotations", "Inline ink elements", "Ink Annotations",
     Category.IDENTITY, Severity.MEDIUM, "(ink* local names)", _ink_elements_scan),
    ("story.hyperlinks", "clean_hyperlink_urls", "w:hyperlink anchors and tooltips",
     "Hyperlink URLs", Category.LOCATIONS_PATHS, Severity.LOW, "w:hyperlink", _hyperlink_elements_scan),
)


def build_probes() -> List[FunctionProbe]:
    probes = [
        FunctionProbe(
            ProbeSpec(
                id=probe_id,
                surface=surface,
                category=category,
                default_severity=severity,
                settings=(setting,),
                scope=Scope.OBJECT_GRAPH,
                glossary_key=glossary,
                parts=("word/document.xml",),
                scanned_by_redaction=True,
            ),
            _count_findings(scan, locator=locator),
        )
        for probe_id, setting, surface, glossary, category, severity, locator, scan in _SCAN_PROBES
    ]
    probes.append(FunctionProbe(
        ProbeSpec(
            id="story.track_changes",
            surface="Tracked revisions and their authors/dates",
            category=Category.IDENTITY,
            default_severity=Severity.CRITICAL,
            settings=("clean_track_changes",),
            scope=Scope.OBJECT_GRAPH,
            glossary_key="Track Changes",
            parts=("word/document.xml",),
            scanned_by_redaction=True,
        ),
        _track_changes_inspect,
    ))
    probes.append(FunctionProbe(
        ProbeSpec(
            id="story.nonstandard_namespaces",
            surface="Elements in namespaces outside the OOXML core",
            category=Category.CONTAINER,
            default_severity=Severity.LOW,
            settings=("clean_nonstandard_xml",),
            scope=Scope.ZIP_STREAM,
            glossary_key="Nuclear Option: Non-Standard XML Namespaces",
        ),
        _namespace_inspect(microsoft=False),
    ))
    probes.append(FunctionProbe(
        ProbeSpec(
            id="story.microsoft_namespaces",
            surface="Elements in Microsoft extension namespaces",
            category=Category.SOFTWARE_DEVICE,
            default_severity=Severity.LOW,
            settings=("clean_microsoft_extension_xml",),
            scope=Scope.ZIP_STREAM,
            glossary_key="Nuclear Option: Microsoft Extension Namespaces",
        ),
        _namespace_inspect(microsoft=True),
    ))
    return probes
