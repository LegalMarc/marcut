"""Probes for surfaces that live inside story parts.

Story parts are the document body plus headers, footers, footnotes,
endnotes and comments -- the parts that carry runs. Every probe here walks
those parts once through :func:`~marcut.docx_pkg.probes._util.story_roots`,
which reads from the package's bounded XML cache.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Tuple

from ..xml_utils import _safe_fromstring
from ._util import NS, local_name, story_roots, xml_parts
from .base import (
    Action,
    Category,
    FunctionProbe,
    InspectContext,
    LocatorKind,
    ProbeFinding,
    ProbeSpec,
    RemovalPlan,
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
    probes.extend(_p5_probes())
    return probes


def _p5_probes() -> List[Any]:
    """The P5 story probes: bookmarks (and the rest, added below)."""
    return [
        AutomaticBookmarksProbe(),
        UserBookmarksProbe(),
    ]


# =========================================================================
# P5: story-part surfaces with a real ZIP-stream scrub
# =========================================================================
#
# Everything below owns one surface in both directions: ``inspect`` reads it
# out of the package, ``apply`` rewrites it on the raw ZIP entry, wherever a
# story lives -- the body, headers, footers, footnotes, endnotes, comments
# and the glossary document.


def is_story_entry(name: str) -> bool:
    """Is this ZIP entry name a story part the P5 probes rewrite?

    Name-based rather than content-type based because the stream phase has
    only the entry name: it never reads ``[Content_Types].xml`` for a
    decision it can make from ``word/header3.xml``.
    """
    lowered = name.lower()
    if not lowered.endswith(".xml") or not lowered.startswith("word/"):
        return False
    tail = lowered[len("word/glossary/"):] if lowered.startswith("word/glossary/") \
        else lowered[len("word/"):]
    if "/" in tail:
        return False
    return (
        tail in ("document.xml", "footnotes.xml", "endnotes.xml", "comments.xml")
        or tail.startswith(("header", "footer"))
    )


def _serialize(root) -> bytes:
    from lxml import etree

    return etree.tostring(root, encoding="UTF-8", xml_declaration=True)


def _remove(element) -> bool:
    parent = element.getparent()
    if parent is None:
        return False
    parent.remove(element)
    return True


# -- bookmarks ------------------------------------------------------------

_BOOKMARK_START = f"{{{_W}}}bookmarkStart"
_BOOKMARK_END = f"{{{_W}}}bookmarkEnd"
_W_NAME = f"{{{_W}}}name"
_W_ID = f"{{{_W}}}id"
_W_ANCHOR = f"{{{_W}}}anchor"
_W_INSTR = f"{{{_W}}}instr"
_INSTR_TEXT = f"{{{_W}}}instrText"

#: Largest story part the plan-phase bookmark-reference scan will read. Over
#: it the scan gives up and the pass turns conservative rather than growing
#: peak memory on a document whose one huge part it cannot afford to parse
#: (``tests/test_large_docx_performance.py``).
MAX_BOOKMARK_SCAN_BYTES = 4 * 1024 * 1024

#: Field instructions that point *at* a bookmark.
_BOOKMARK_REFERENCING_KEYWORDS = ("REF", "PAGEREF", "NOTEREF", "HYPERLINK")


def is_auto_bookmark(name: str) -> bool:
    """Word's own bookmarks, as opposed to one a person named."""
    return name == "_GoBack" or name.startswith("_Hlk") or name.startswith("_Toc")


def _referenced_bookmark_names(root) -> set:
    """Every bookmark name something in this part still points at.

    Three shapes: a ``w:hyperlink @w:anchor``, a ``w:fldSimple @w:instr``,
    and a complex field's ``w:instrText`` runs -- which Word routinely
    splits mid-word across several runs, so the instruction is concatenated
    per paragraph before it is read.
    """
    names: set = set()
    for element in root.iter(f"{{{_W}}}hyperlink"):
        anchor = element.get(_W_ANCHOR)
        if anchor:
            names.add(anchor)
    for element in root.iter(f"{{{_W}}}fldSimple"):
        names.update(_bookmarks_in_instruction(element.get(_W_INSTR) or ""))
    for paragraph in root.iter(f"{{{_W}}}p"):
        instruction = "".join(
            (el.text or "") for el in paragraph.iter(_INSTR_TEXT)
        )
        if instruction:
            names.update(_bookmarks_in_instruction(instruction))
    return names


def _bookmarks_in_instruction(instruction: str) -> set:
    """Bookmark names a field instruction references.

    ``REF _Toc1 \\h``, ``PAGEREF _Toc1``, ``HYPERLINK \\l "_Toc1"``. Switch
    arguments are skipped; everything else after the keyword is a candidate
    name, which keeps this tolerant of instruction shapes it has not seen.
    """
    tokens = instruction.replace('"', " ").split()
    found: set = set()
    index = 0
    while index < len(tokens):
        keyword = tokens[index].upper()
        if keyword not in _BOOKMARK_REFERENCING_KEYWORDS:
            index += 1
            continue
        index += 1
        while index < len(tokens):
            token = tokens[index]
            if token.upper() in _BOOKMARK_REFERENCING_KEYWORDS:
                break
            if token.startswith("\\"):
                index += 1
                continue
            found.add(token)
            index += 1
            # Only the first non-switch argument is the target; the rest of
            # a HYPERLINK instruction is a URL or display text.
            break
    return found


def _bookmark_scan(zin, items) -> Tuple[set, bool]:
    referenced: set = set()
    complete = True
    for item in items:
        if not is_story_entry(item.filename):
            continue
        if item.file_size > MAX_BOOKMARK_SCAN_BYTES:
            complete = False
            continue
        try:
            root = _safe_fromstring(zin.read(item.filename))
        except Exception:
            complete = False
            continue
        referenced.update(_referenced_bookmark_names(root))
    return referenced, complete


def _bookmarks(root) -> List[Tuple[Any, str, str]]:
    return [
        (element, element.get(_W_NAME) or "", element.get(_W_ID) or "")
        for element in root.iter(_BOOKMARK_START)
    ]


def _bookmarks_inspect(pkg, ctx: InspectContext, *, auto: bool) -> List[ProbeFinding]:
    findings: List[ProbeFinding] = []
    referenced: set = set()
    for _part, root in story_roots(pkg):
        referenced.update(_referenced_bookmark_names(root))
    for part, root in story_roots(pkg):
        names = [
            name for _el, name, _id in _bookmarks(root)
            if name and is_auto_bookmark(name) == auto
        ]
        if not names:
            continue
        evidence = []
        if auto:
            kept = sorted({n for n in names if n.startswith("_Toc") and n in referenced})
            if kept:
                evidence.append(f"referenced and therefore kept: {', '.join(kept[:8])}")
        findings.append(ProbeFinding(
            part=part.name,
            locator_kind=LocatorKind.XPATH,
            locator_value="w:bookmarkStart/@w:name" + ("" if auto else " (user-named)"),
            before=ctx.sample(sorted(set(names))),
            count=len(names),
            samples=ctx.sample(sorted(set(names))),
            evidence=evidence,
        ))
    return findings


class AutomaticBookmarksProbe:
    """``_GoBack``, ``_Hlk*`` and unreferenced ``_Toc*`` bookmarks.

    ``_GoBack`` records where the cursor sat at the last save and ``_Hlk*``
    is left behind wherever Word autoformatted a hyperlink -- both are pure
    editing residue. ``_Toc*`` is load-bearing when a table of contents
    still points at it, so a referenced one is kept (and said so), and the
    reference scan covers *every* story part because a ``_Toc`` bookmark in
    the body is routinely referenced from a header.
    """

    id = "story.bookmarks_auto"

    spec = ProbeSpec(
        id=id,
        surface="Word's automatic bookmarks (_GoBack, _Hlk*, unreferenced _Toc*)",
        category=Category.CORRELATION_IDS,
        default_severity=Severity.LOW,
        settings=("clean_bookmarks_auto",),
        scope=Scope.ZIP_STREAM,
        glossary_key="Automatic Bookmarks",
        parts=("word/document.xml", "word/header*.xml", "word/footer*.xml"),
        scanned_by_redaction=False,
        explanation=(
            "Word leaves its own bookmarks behind: _GoBack marks where the cursor was "
            "at the last save, and _Hlk bookmarks accumulate wherever a hyperlink was "
            "autoformatted."
        ),
    )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        return _bookmarks_inspect(pkg, ctx, auto=True)

    def plan(self, zin, items, settings) -> RemovalPlan:
        plan = RemovalPlan()
        if not settings.clean_bookmarks_auto:
            return plan
        referenced, complete = _bookmark_scan(zin, items)
        plan.referenced_bookmarks.update(referenced)
        plan.bookmark_scan_complete = complete
        return plan

    def apply(self, editor, settings, plan, ctx) -> bool:
        if not settings.clean_bookmarks_auto or not is_story_entry(editor.name):
            return False
        root = editor.parse()
        if root is None:
            return False
        referenced = getattr(plan, "referenced_bookmarks", set())
        complete = getattr(plan, "bookmark_scan_complete", True)
        removed_ids: set = set()
        removed_names: List[str] = []
        kept: List[str] = []
        for element, name, bookmark_id in _bookmarks(root):
            if not name or not is_auto_bookmark(name):
                continue
            if name.startswith("_Toc") and (name in referenced or not complete):
                kept.append(name)
                continue
            if _remove(element):
                removed_names.append(name)
                if bookmark_id:
                    removed_ids.add(bookmark_id)
        for element in list(root.iter(_BOOKMARK_END)):
            if (element.get(_W_ID) or "") in removed_ids:
                _remove(element)
        if kept:
            ctx.warnings.append({
                "code": "BOOKMARK_REFERENCED_TOC_RETAINED",
                "message": (
                    "A table-of-contents bookmark is still referenced, so it was kept."
                ),
                "details": f"{editor.name}: {', '.join(sorted(set(kept))[:8])}"
                + ("" if complete else " (reference scan incomplete)"),
            })
        if not removed_names:
            return False
        editor.data = _serialize(root)
        ctx.record(
            self.id,
            Action.REMOVED,
            part=editor.name,
            detail=f"{len(removed_names)} automatic bookmark(s)",
            locator_value="w:bookmarkStart/@w:name",
        )
        return True


class UserBookmarksProbe:
    """Bookmarks a person named. Reported, never removed.

    A user bookmark's name is chosen by an author and routinely leaks the
    working title, matter number or client name a section was drafted
    under, so it belongs in the inventory -- but removing it would break
    every cross-reference pointing at it, so this probe has no setting and
    no scrub.
    """

    id = "story.bookmarks_user"

    spec = ProbeSpec(
        id=id,
        surface="User-named bookmarks",
        category=Category.CORRELATION_IDS,
        default_severity=Severity.INFO,
        settings=(),
        scope=Scope.REPORT_ONLY,
        glossary_key="Automatic Bookmarks",
        parts=("word/document.xml",),
        scanned_by_redaction=False,
        explanation=(
            "A bookmark name an author chose can name the matter, client or working "
            "title a section was drafted under. Removing one would break the "
            "cross-references that point at it, so these are reported, not removed."
        ),
    )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        return _bookmarks_inspect(pkg, ctx, auto=False)
