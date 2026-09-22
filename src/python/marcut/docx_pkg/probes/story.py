"""Probes for surfaces that live inside story parts.

Story parts are the document body plus headers, footers, footnotes,
endnotes and comments -- the parts that carry runs. Every probe here walks
those parts once through :func:`~marcut.docx_pkg.probes._util.story_roots`,
which reads from the package's bounded XML cache.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Tuple

from ..fields import (
    clear_field_cache,
    is_switch,
    iter_fields,
    replace_field_with_text,
    set_instruction,
    strip_hyperlink_target,
    switch_takes_argument,
)
from ..opc.names import part_key, rels_path_for
from ..opc.namespaces import MS_EXTENSION_PREFIXES, OOXML_NAMESPACES
from ..xml_utils import _safe_fromstring
from ._util import NS, is_rsid_attribute, local_name, story_roots, xml_parts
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

#: The same allow-list ``zip_postprocess`` scrubs against
#: (``opc/namespaces.py``). These two must not drift: this probe reports
#: what ``clean_nonstandard_xml`` / ``clean_microsoft_extension_xml``
#: would remove, so a namespace listed here and not there (or the
#: reverse) is a report that lies about the scrub.
_KNOWN_NAMESPACES = OOXML_NAMESPACES
_MS_NAMESPACE_PREFIXES = MS_EXTENSION_PREFIXES

_HIDDEN_TAGS = ("vanish", "specVanish", "webHidden")


def _count_findings(
    scan: Callable[[Any], List[str]],
    *,
    locator: str,
    leak_kind: Optional[str] = None,
    leak_scanned: bool = False,
) -> Callable[[Any, InspectContext], List[ProbeFinding]]:
    """Build an inspect that runs ``scan(root)`` on every story part.

    ``leak_kind`` routes the same hits into ``content_leakage`` as well as
    into the observation -- hidden text is both "there is hidden text here"
    and "this text ships in the output".
    """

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
                leak_values=[
                    (leak_kind, str(hit)[: ctx.max_excerpt_chars], leak_scanned)
                    for hit in hits[: ctx.max_samples]
                ] if leak_kind else [],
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
        deleted = [
            (node.text or "").strip()
            for node in root.iter(f"{{{_W}}}delText")
            if (node.text or "").strip()
        ]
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
            # Deleted text ships in the output whenever the changes are kept,
            # and ``DocumentIndex`` never walks a ``w:del``, so the redaction
            # did not scan a word of it.
            leak_values=[
                ("deleted_text", text[: ctx.max_excerpt_chars], False)
                for text in deleted[: ctx.max_samples]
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
        location = element.get(f"{{{_W}}}docLocation") or ""
        hits.append(f"anchor={anchor} tooltip={tooltip} docLocation={location}".strip())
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


#: ``(probe id, setting, surface, glossary, category, severity, locator, scan)``,
#: optionally followed by ``(leak kind, scanned_by_redaction)`` for a scan
#: whose hits are also content that ships in the output.
_SCAN_PROBES: Tuple[Tuple[Any, ...], ...] = (
    ("story.hidden_text", "clean_hidden_text", "Runs marked hidden", "Hidden Text",
     Category.CONTENT_LEAKAGE, Severity.HIGH, "w:r/w:rPr/w:vanish", _hidden_text_scan,
     "hidden_text", True),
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
    ("story.alternate_content", "clean_alternate_content",
     "mc:AlternateContent blocks (resolved to Fallback, else to Choice)",
     "Nuclear Option: Alternate Content Blocks", Category.CONTAINER, Severity.LOW,
     "mc:AlternateContent", _alternate_content_scan),
    ("story.watermarks", "clean_watermarks", "Watermark shapes", "Watermarks",
     Category.CONTENT_LEAKAGE, Severity.LOW, "(watermark shape scan)", _watermarks_scan),
    ("story.ink_elements", "clean_ink_annotations", "Inline ink elements", "Ink Annotations",
     Category.IDENTITY, Severity.MEDIUM, "(ink* local names)", _ink_elements_scan),
)


def _alt_text_apply(spec, editor, settings, plan, ctx) -> bool:
    """Blank ``wp:docPr/@descr`` and ``@title`` on every story part (P8-F3).

    The same edit ``MetadataHardener`` used to make on the object graph,
    moved to the stream: alt text is an *attribute of a drawing*, not
    indexed text, so nothing here needs the redaction index -- which was
    the only reason the delegate existed. The attributes are blanked
    rather than removed, exactly as before, because Word writes them on
    every drawing and a missing ``descr`` is a different document from an
    empty one.
    """
    del plan
    if not settings.clean_alt_text or not is_story_entry(editor.name):
        return False
    root = editor.parse()
    if root is None:
        return False
    cleared = 0
    for element in root.iter(f"{{{_WP}}}docPr"):
        for attribute in ("descr", "title"):
            if element.get(attribute):
                element.set(attribute, "")
                cleared += 1
    if not cleared:
        return False
    editor.write(root)
    ctx.record(
        spec.id,
        Action.REMOVED,
        part=editor.name,
        detail=f"{cleared} alt-text attribute(s)",
        locator_value="wp:docPr/@descr",
    )
    return True


#: ``_SCAN_PROBES`` ids whose scrub happens in the ZIP stream rather than
#: on the object graph (P8-F3). ``story.alt_text`` owns ``_alt_text_apply``
#: below; ``story.form_defaults`` and ``story.language_settings`` are
#: scrubbed by ``LegacyZipProbe``, which strips ``w:lang`` and the
#: ``w:default``/``w:result`` form values out of every ``word/**.xml`` --
#: the object-graph pass was a second, narrower copy of that work.
_STREAM_SCAN_PROBES: Dict[str, Optional[Callable[..., bool]]] = {
    "story.alt_text": _alt_text_apply,
    "story.form_defaults": None,
    "story.language_settings": None,
}


def _scan_row(row: Tuple[Any, ...]) -> Tuple[Any, ...]:
    """Pad a ``_SCAN_PROBES`` row to its full width (leak kind, scanned)."""
    return row if len(row) == 10 else row + (None, False)


def build_probes() -> List[FunctionProbe]:
    probes = [
        FunctionProbe(
            ProbeSpec(
                id=probe_id,
                surface=surface,
                category=category,
                default_severity=severity,
                settings=(setting,),
                scope=(
                    Scope.ZIP_STREAM if probe_id in _STREAM_SCAN_PROBES
                    else Scope.OBJECT_GRAPH
                ),
                glossary_key=glossary,
                parts=("word/document.xml",),
                scanned_by_redaction=True,
            ),
            _count_findings(
                scan, locator=locator, leak_kind=leak_kind, leak_scanned=leak_scanned,
            ),
            _STREAM_SCAN_PROBES.get(probe_id),
        )
        for probe_id, setting, surface, glossary, category, severity, locator, scan,
            leak_kind, leak_scanned in (_scan_row(row) for row in _SCAN_PROBES)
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
        IdentityFieldsProbe(),
        FieldCachesProbe(),
        HyperlinkTargetsProbe(),
        EditorPermissionsProbe(),
        ParagraphIdsProbe(),
        OriginalFilenamesProbe(),
        PasteProvenanceProbe(),
        ProofErrorsProbe(),
        RenderedPageBreaksProbe(),
        AltChunksProbe(),
        SubDocumentsProbe(),
        RsidAttributesProbe(),
        SmartArtTextProbe(),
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

    ``REF _Toc1 \\h``, ``PAGEREF _Toc1``, ``HYPERLINK \\l "_Toc1"``.

    A ``HYPERLINK`` names its bookmark only through ``\\l``: its first
    plain token is the address, and ``\\o "tip"`` / ``\\t "_blank"`` put a
    plain token in front of the ``\\l`` that follows. Taking the first
    non-switch token therefore read the tooltip (or the URL) as the
    bookmark and never reached the anchor -- which made a referenced
    ``_Toc`` look unreferenced, and deleted it. So a switch is consumed
    together with its argument and the scan keeps going.

    ``REF``/``PAGEREF``/``NOTEREF`` still name their bookmark as the first
    argument, which is what the second branch reads.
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
        hyperlink = keyword == "HYPERLINK"
        while index < len(tokens):
            token = tokens[index]
            if token.upper() in _BOOKMARK_REFERENCING_KEYWORDS:
                break
            if is_switch(token):
                index += 1
                if (
                    switch_takes_argument(token)
                    and index < len(tokens)
                    and not is_switch(tokens[index])
                ):
                    if token.lower() == "\\l":
                        found.add(tokens[index])
                    index += 1
                continue
            index += 1
            if hyperlink:
                continue  # the address, not a bookmark: keep looking for \l
            found.add(token)
            break
    return found


def _bookmark_scan(zin, items, settings) -> Tuple[set, bool]:
    """Bookmark names still referenced *in the output*.

    A part this scrub deletes cannot reference anything: counting a
    reference from a header ``clean_headers_footers`` is about to remove
    kept the bookmark alive and emitted a
    ``BOOKMARK_REFERENCED_TOC_RETAINED`` warning that named a part the
    reader would not find. That rule, and the size bound, now live in
    ``plan_scan``, which answers this and the style/font question from one
    parse of each part (F11).
    """
    from .plan_scan import plan_scan

    scan = plan_scan(zin, items, settings)
    return scan.referenced_bookmarks, scan.bookmark_scan_complete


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
        referenced, complete = _bookmark_scan(zin, items, settings)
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
            ctx.warn(
                "BOOKMARK_REFERENCED_TOC_RETAINED",
                (
                    "A table-of-contents bookmark is still referenced, so it was kept."
                ),
                f"{editor.name}: {', '.join(sorted(set(kept))[:8])}"
                + ("" if complete else " (reference scan incomplete)"),
            )
        if not removed_names:
            return False
        editor.write(root)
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


# -- field codes and caches ----------------------------------------------

#: Fields whose *instruction* names a person, a machine or a file, and
#: whose cache is that value spelled out in the document text.
IDENTITY_FIELD_KEYWORDS = (
    "FILENAME", "AUTHOR", "USERNAME", "USERINITIALS", "USERADDRESS",
    "LASTSAVEDBY", "TEMPLATE", "DOCPROPERTY", "INCLUDEPICTURE", "INCLUDETEXT",
    "LINK", "DDE", "DDEAUTO", "IMPORT", "MACROBUTTON", "GOTOBUTTON",
)

#: The subset whose instruction argument is a path or an external source:
#: reported as ``locations_paths`` at ``high``, because a ``\\\\server\\share``
#: in a field code names infrastructure, not just a person.
PATH_FIELD_KEYWORDS = (
    "INCLUDEPICTURE", "INCLUDETEXT", "LINK", "DDE", "DDEAUTO", "IMPORT",
)

#: Fields whose instruction is harmless but whose *cache* is a stale value
#: from the authoring machine: the date it was last saved, the editing
#: minutes, the revision counter, the word count.
CACHE_FIELD_KEYWORDS = (
    "DATE", "TIME", "SAVEDATE", "PRINTDATE", "CREATEDATE", "EDITTIME",
    "REVNUM", "NUMCHARS", "NUMWORDS", "NUMPAGES",
)

#: Fields whose result is computed *from* other fields nested in their
#: instruction: ``{ IF { DOCPROPERTY Author } = "x" "a" "b" }``,
#: ``{ QUOTE { AUTHOR } }``, ``{ = { NUMPAGES } * 2 }``. Scrubbing the
#: nested field empties the nested field; the wrapper's own cached result
#: is the value Word computed *before* that, so an IF wrapping a
#: DOCPROPERTY Author still read "Jane Partner" in the document text
#: (P5-NF1). The wrapper's cache is emptied and marked dirty so Word
#: recomputes it from the scrubbed instruction on open.
WRAPPER_FIELD_KEYWORDS = ("IF", "QUOTE", "COMPARE", "=")

#: Fields deliberately left alone: their cache is the document's own
#: structure, and emptying it would blank a table of contents or a
#: cross-reference until the reader pressed F9.
PRESERVED_FIELD_KEYWORDS = ("TOC", "REF", "PAGEREF", "NOTEREF", "SEQ", "PAGE")

_PATHISH_MARKERS = ("\\\\", "://", ":\\", "/Users/", "/home/")


#: ``DOCPROPERTY`` arguments that name a person, an organization or a
#: machine path rather than document content. ``Title``, ``Subject``,
#: ``Status``, ``Category`` and the counts are content: their cache is
#: what the reader is meant to see, so it survives as plain text.
SENSITIVE_DOC_PROPERTIES = (
    "AUTHOR", "LASTAUTHOR", "LASTSAVEDBY", "MANAGER", "COMPANY",
    "HYPERLINKBASE",
)


def _cache_is_sensitive(instance) -> bool:
    """Would keeping this field's cached text keep the secret the field is?

    ``AUTHOR``'s cache is the author's name and ``FILENAME``'s is a file
    name (a full local path with ``\\p``, the file's own name without it --
    both name the authoring machine); ``DOCPROPERTY Status``'s cache is
    usually just a word. Beyond the keywords that are *always* a secret,
    the test is on the *value*, so a benign cache survives as ordinary
    text and a path-shaped one does not.
    """
    keyword = instance.keyword
    if keyword in PATH_FIELD_KEYWORDS:
        return True
    # FILENAME is the document's own name and TEMPLATE the .dotx it was
    # built from: both identify a file on the author's machine whether or
    # not the cache happens to look like a path.
    if keyword in ("FILENAME", "TEMPLATE"):
        return True
    if keyword == "DOCPROPERTY":
        arguments = instance.arguments
        if arguments and arguments[0].upper() in SENSITIVE_DOC_PROPERTIES:
            return True
    if any(s.lower() == "\\p" for s in instance.switches):
        return True
    cache = instance.cached_text
    if not cache:
        return False
    if any(marker in cache for marker in _PATHISH_MARKERS):
        return True
    if "@" in cache and "." in cache.rpartition("@")[2]:
        return True
    return keyword in ("AUTHOR", "USERNAME", "USERINITIALS", "USERADDRESS", "LASTSAVEDBY")


def _field_summary(instance) -> str:
    instruction = " ".join(instance.instruction.split())
    cache = instance.cached_text.strip()
    return f"{instruction} -> {cache}" if cache else instruction


def _fields_of(root, keywords) -> List[Any]:
    return [f for f in iter_fields(root) if f.keyword in keywords]


def _wrappers_over_sensitive_fields(root, instances) -> List[Any]:
    """Wrapper fields holding a nested identity field whose cache is a secret.

    Containment is by run identity: a complex field's ``runs`` are every
    run from its ``begin`` to its ``end``, so a nested field's first run
    is one of them. A ``w:fldSimple`` nested inside a complex field's
    instruction is not a run and is therefore not matched -- Word does not
    write that shape, and a wrong guess here would empty a cache nothing
    asked it to.
    """
    sensitive = [
        instance for instance in instances
        if instance.runs and _cache_is_sensitive(instance)
    ]
    if not sensitive:
        return []
    wrappers: List[Any] = []
    for wrapper in _fields_of(root, WRAPPER_FIELD_KEYWORDS):
        if wrapper.kind != "complex" or not wrapper.runs:
            continue
        own = {id(run) for run in wrapper.runs}
        if any(
            id(instance.runs[0]) in own and instance.runs[0] is not wrapper.runs[0]
            for instance in sensitive
        ):
            wrappers.append(wrapper)
    return wrappers


def _identity_fields_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    findings: List[ProbeFinding] = []
    for part, root in story_roots(pkg):
        instances = _fields_of(root, IDENTITY_FIELD_KEYWORDS)
        if not instances:
            continue
        identities: List[Tuple[str, str]] = []
        locations: List[str] = []
        for instance in instances:
            cache = instance.cached_text.strip()
            if instance.keyword in ("AUTHOR", "USERNAME", "LASTSAVEDBY") and cache:
                identities.append(("person", cache))
            if instance.keyword in PATH_FIELD_KEYWORDS:
                locations.extend(instance.arguments)
            elif any(marker in cache for marker in _PATHISH_MARKERS):
                locations.append(cache)
        summaries = [_field_summary(i) for i in instances]
        pathish = [i for i in instances if i.keyword in PATH_FIELD_KEYWORDS]
        findings.append(ProbeFinding(
            part=part.name,
            locator_kind=LocatorKind.FIELD,
            locator_value="w:fldSimple/@w:instr | w:instrText",
            before=ctx.sample(summaries),
            count=len(instances),
            samples=ctx.sample(summaries),
            severity=Severity.HIGH if pathish else Severity.MEDIUM,
            category=Category.LOCATIONS_PATHS if pathish else Category.IDENTITY,
            identity_values=identities[: ctx.max_samples],
            location_values=locations[: ctx.max_samples],
            evidence=[f"{len(pathish)} field(s) naming an external source"] if pathish else [],
        ))
    return findings


def _field_caches_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    findings: List[ProbeFinding] = []
    for part, root in story_roots(pkg):
        instances = [i for i in _fields_of(root, CACHE_FIELD_KEYWORDS) if i.cached_text.strip()]
        if not instances:
            continue
        summaries = [f"{i.keyword}: {i.cached_text.strip()}" for i in instances]
        findings.append(ProbeFinding(
            part=part.name,
            locator_kind=LocatorKind.FIELD,
            locator_value="(field result cache)",
            before=ctx.sample(summaries),
            count=len(instances),
            samples=ctx.sample(summaries),
            severity=Severity.MEDIUM,
            category=Category.TIMESTAMPS,
            leak_values=[
                ("field_cache", i.cached_text.strip()[: ctx.max_excerpt_chars], True)
                for i in instances[: ctx.max_samples]
            ],
        ))
    return findings


class IdentityFieldsProbe:
    """Field codes that name a person, a machine or a file.

    The whole field goes -- instruction and cache both -- and is replaced by
    a plain run. The run keeps the cached text only when that text is not
    itself the secret: ``DOCPROPERTY Status`` reading "Final" stays "Final",
    while ``FILENAME \\p`` reading ``C:\\Users\\jane\\matter.docx`` becomes an
    empty run. Leaving the code in place is not an option even when the
    cache is blank: ``INCLUDETEXT`` re-fetches its source the next time the
    document is opened.
    """

    id = "story.identity_fields"

    spec = ProbeSpec(
        id=id,
        surface="Field codes naming a user, template, path or external source",
        category=Category.IDENTITY,
        default_severity=Severity.HIGH,
        settings=("clean_identity_fields",),
        scope=Scope.ZIP_STREAM,
        glossary_key="Identity Field Codes",
        parts=("word/document.xml", "word/header*.xml", "word/footer*.xml"),
        scanned_by_redaction=False,
        explanation=(
            "AUTHOR, USERNAME, FILENAME and INCLUDETEXT fields carry the authoring "
            "user and file paths in the document text, and refetch them whenever "
            "the document is reopened."
        ),
    )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        return _identity_fields_inspect(pkg, ctx)

    def apply(self, editor, settings, plan, ctx) -> bool:
        del plan
        if not settings.clean_identity_fields or not is_story_entry(editor.name):
            return False
        root = editor.parse()
        if root is None:
            return False
        replaced: List[str] = []
        instances = _fields_of(root, IDENTITY_FIELD_KEYWORDS)
        # Resolved before anything is replaced: a replacement detaches the
        # nested field's runs, and the containment test reads them.
        wrappers = _wrappers_over_sensitive_fields(root, instances)
        # Outermost first: replacing an outer field detaches the runs of
        # every field nested inside it, and a detached field is skipped.
        for instance in sorted(instances, key=lambda i: i.depth):
            text = "" if _cache_is_sensitive(instance) else instance.cached_text
            if replace_field_with_text(instance, text):
                replaced.append(instance.keyword)
        cleared = sum(1 for wrapper in wrappers if clear_field_cache(wrapper))
        if not replaced and not cleared:
            return False
        editor.write(root)
        ctx.record(
            self.id,
            Action.REPLACED,
            part=editor.name,
            detail=(
                f"{len(replaced)} identity field(s): "
                f"{', '.join(sorted(set(replaced))) or 'none'}"
                + (f"; {cleared} enclosing field cache(s) emptied" if cleared else "")
            ),
            locator_value="w:fldSimple/@w:instr | w:instrText",
        )
        return True


class FieldCachesProbe:
    """The last value Word computed for a date, count or revision field.

    The cache is emptied and the field marked ``w:dirty``, so Word
    recomputes it on open rather than showing a blank. ``TOC``, ``REF``,
    ``SEQ`` and ``PAGE`` are untouched: their caches are the document's own
    structure, not the authoring machine's state.
    """

    id = "story.field_caches"

    spec = ProbeSpec(
        id=id,
        surface="Cached results of date, time, count and revision fields",
        category=Category.TIMESTAMPS,
        default_severity=Severity.MEDIUM,
        settings=("clean_field_caches",),
        scope=Scope.ZIP_STREAM,
        glossary_key="Field Result Caches",
        parts=("word/document.xml", "word/header*.xml", "word/footer*.xml"),
        scanned_by_redaction=True,
        explanation=(
            "A SAVEDATE or EDITTIME field shows the value from the authoring "
            "machine's last save until someone refreshes it."
        ),
    )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        return _field_caches_inspect(pkg, ctx)

    def apply(self, editor, settings, plan, ctx) -> bool:
        del plan
        if not settings.clean_field_caches or not is_story_entry(editor.name):
            return False
        root = editor.parse()
        if root is None:
            return False
        cleared = 0
        for instance in _fields_of(root, CACHE_FIELD_KEYWORDS):
            if clear_field_cache(instance):
                cleared += 1
        if not cleared:
            return False
        editor.write(root)
        ctx.record(
            self.id,
            Action.REPLACED,
            part=editor.name,
            detail=f"{cleared} field cache(s) emptied and marked dirty",
            locator_value="(field result cache)",
        )
        return True


class HyperlinkTargetsProbe:
    """Where a hyperlink points, beyond the relationship target.

    ``clean_hyperlink_urls`` already unlinks a hyperlink's relationship
    (``MetadataHardener``). What it never touched is what the story part
    itself carries: ``@w:tooltip`` (free text an author wrote, routinely the
    full URL or a file path), ``@w:docLocation`` (a sub-document location)
    and a ``HYPERLINK`` field code's own address. ``@w:anchor`` is kept --
    it points inside this document, and dropping it would break the link
    without removing anything.
    """

    id = "story.hyperlinks"

    spec = ProbeSpec(
        id=id,
        surface="w:hyperlink anchors, tooltips and document locations",
        category=Category.LOCATIONS_PATHS,
        default_severity=Severity.LOW,
        settings=("clean_hyperlink_urls",),
        scope=Scope.ZIP_STREAM,
        glossary_key="Hyperlink URLs",
        parts=("word/document.xml",),
        scanned_by_redaction=True,
    )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        return _count_findings(_hyperlink_elements_scan, locator="w:hyperlink")(pkg, ctx)

    def apply(self, editor, settings, plan, ctx) -> bool:
        del plan
        if not settings.clean_hyperlink_urls or not is_story_entry(editor.name):
            return False
        root = editor.parse()
        if root is None:
            return False
        changed = 0
        for element in root.iter(f"{{{_W}}}hyperlink"):
            for attribute in (f"{{{_W}}}tooltip", f"{{{_W}}}docLocation"):
                if attribute in element.attrib:
                    del element.attrib[attribute]
                    changed += 1
        for instance in _fields_of(root, ("HYPERLINK",)):
            stripped = strip_hyperlink_target(instance.instruction)
            if stripped != instance.instruction and set_instruction(instance, stripped):
                changed += 1
        if not changed:
            return False
        editor.write(root)
        ctx.record(
            self.id,
            Action.REPLACED,
            part=editor.name,
            detail=f"{changed} hyperlink tooltip/location/address value(s)",
            locator_value="w:hyperlink/@w:tooltip | @w:docLocation | HYPERLINK",
        )
        return True


# -- editor permissions ---------------------------------------------------

_PERM_START = f"{{{_W}}}permStart"
_W_ED = f"{{{_W}}}ed"
_W_ED_GRP = f"{{{_W}}}edGrp"

#: What an editing range is opened to once its named editor is dropped.
EVERYONE = "everyone"


def _editor_permissions_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    findings: List[ProbeFinding] = []
    for part, root in story_roots(pkg):
        editors: List[str] = []
        groups: List[str] = []
        for element in root.iter(_PERM_START):
            editor = element.get(_W_ED)
            group = element.get(_W_ED_GRP)
            if editor:
                editors.append(editor)
            if group:
                groups.append(group)
        if not editors and not groups:
            continue
        unique_editors = sorted(set(editors))
        findings.append(ProbeFinding(
            part=part.name,
            locator_kind=LocatorKind.ATTRIBUTE,
            locator_value="w:permStart/@w:ed",
            before={"editors": unique_editors, "groups": sorted(set(groups))},
            count=len(editors) + len(groups),
            samples=ctx.sample(unique_editors),
            severity=Severity.HIGH if unique_editors else Severity.LOW,
            category=Category.IDENTITY,
            identity_values=[("person", value) for value in unique_editors],
        ))
    return findings


class EditorPermissionsProbe:
    """``w:permStart @w:ed`` -- who is allowed to edit this range.

    In a protected document Word writes the editor's account name here,
    which in a domain environment is their email address. The range itself
    is kept (removing it would change what the document permits) but is
    reopened to ``everyone``, so the protection still describes a range
    without naming a person.
    """

    id = "story.editor_permissions"

    spec = ProbeSpec(
        id=id,
        surface="Editing-permission ranges and the editors they name",
        category=Category.IDENTITY,
        default_severity=Severity.HIGH,
        settings=("clean_editor_permissions",),
        scope=Scope.ZIP_STREAM,
        glossary_key="Editor Permissions",
        parts=("word/document.xml",),
        scanned_by_redaction=False,
        explanation=(
            "A protected document names the user or group each editable range is "
            "open to, usually as a domain account or email address."
        ),
    )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        return _editor_permissions_inspect(pkg, ctx)

    def apply(self, editor, settings, plan, ctx) -> bool:
        del plan
        if not settings.clean_editor_permissions or not is_story_entry(editor.name):
            return False
        root = editor.parse()
        if root is None:
            return False
        changed = 0
        for element in root.iter(_PERM_START):
            if _W_ED in element.attrib:
                del element.attrib[_W_ED]
                element.set(_W_ED_GRP, EVERYONE)
                changed += 1
        if not changed:
            return False
        editor.write(root)
        ctx.record(
            self.id,
            Action.ANONYMIZED,
            part=editor.name,
            detail=f"{changed} editing range(s) reopened to {EVERYONE}",
            locator_value="w:permStart/@w:ed",
        )
        return True


# -- paragraph and text ids ----------------------------------------------

_W14 = NS["w14"]
_W15 = NS["w15"]
_PARA_ID = f"{{{_W14}}}paraId"
_TEXT_ID = f"{{{_W14}}}textId"
_W15_PARA_ID = f"{{{_W15}}}paraId"
_W15_PARA_ID_PARENT = f"{{{_W15}}}paraIdParent"
_W16CID = "http://schemas.microsoft.com/office/word/2016/wordml/cid"
_W16CID_PARA_ID = f"{{{_W16CID}}}paraId"
_COMMENTS_EXTENDED = "word/commentsextended.xml"
_COMMENTS_IDS = "word/commentsids.xml"

#: Every attribute that names a paragraph id, wherever it lives. ``w15:``
#: (commentsExtended) and ``w16cid:`` (commentsIds) carry the *same* value
#: ``w14:paraId`` does on the paragraph itself, so all of them share one
#: map -- renumbering a subset is what half-rewrites the comments family
#: and leaves the correlation id readable in the part that was skipped.
_PARA_ID_ATTRIBUTES = (
    _PARA_ID, _TEXT_ID, _W15_PARA_ID, _W15_PARA_ID_PARENT, _W16CID_PARA_ID,
)


def _is_para_id_part(name: str) -> bool:
    lowered = name.lower()
    return is_story_entry(name) or lowered in (_COMMENTS_EXTENDED, _COMMENTS_IDS)


def _comments_retained(settings) -> bool:
    """Do comments (and therefore ``commentsExtended``) survive this scrub?"""
    return not (
        settings.clean_review_comments_visible and settings.clean_review_comments_hidden
    )


def _mapped_para_id(state: Dict[str, Any], attribute: str, original: str) -> str:
    """Deterministic sequential replacement, shared across every part.

    Keyed by value, so ``commentsExtended`` and ``document.xml`` agree on
    the new id for the same paragraph however the ZIP happens to order
    them -- the map is populated on first encounter either way.
    """
    mapping: Dict[str, str] = state.setdefault(f"story.para_ids.{attribute}", {})
    if original not in mapping:
        mapping[original] = f"{len(mapping) + 1:08X}"
    return mapping[original]


def _para_ids_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    findings: List[ProbeFinding] = []
    for part in sorted(pkg.parts.values(), key=lambda p: p.name):
        if not _is_para_id_part(part.name):
            continue
        root = pkg.xml_of(part.name)
        if root is None:
            continue
        values: List[str] = []
        for element in root.iter():
            for attribute in _PARA_ID_ATTRIBUTES:
                value = element.get(attribute)
                if value:
                    values.append(f"{local_name(attribute)}={value}")
        if not values:
            continue
        findings.append(ProbeFinding(
            part=part.name,
            locator_kind=LocatorKind.ATTRIBUTE,
            locator_value="@w14:paraId | @w14:textId",
            before=ctx.sample(values),
            count=len(values),
            samples=ctx.sample(values),
        ))
    return findings


class ParagraphIdsProbe:
    """``w14:paraId``/``w14:textId`` -- per-paragraph identifiers.

    Word assigns these once and keeps them across saves, so the same
    paragraph carries the same id in every copy of a document that
    descends from one original: they correlate a leaked draft with its
    source even after every name and date is gone.

    They cannot simply be deleted when comments survive:
    ``commentsExtended.xml`` joins each comment to its paragraph *by*
    ``paraId``, and ``commentsIds.xml`` does the same through
    ``w16cid:paraId``, so dropping the attribute would orphan the comment
    thread.
    With comments retained the ids are renumbered sequentially through one
    map shared by every part (the same approach ``probes/revisions.py``
    takes for ``durableId``), which destroys the correlation while keeping
    the join. With comments gone they are removed outright.
    """

    id = "story.para_ids"

    spec = ProbeSpec(
        id=id,
        surface="Paragraph and text identifiers (w14:paraId / w14:textId)",
        category=Category.CORRELATION_IDS,
        default_severity=Severity.MEDIUM,
        settings=("clean_para_ids",),
        scope=Scope.ZIP_STREAM,
        glossary_key="Paragraph Identifiers",
        parts=(
            "word/document.xml", "word/commentsExtended.xml", "word/commentsIds.xml",
        ),
        scanned_by_redaction=False,
        explanation=(
            "Every paragraph carries an id Word keeps across saves, so the same "
            "paragraph is recognizable in every copy descended from one original."
        ),
    )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        return _para_ids_inspect(pkg, ctx)

    def apply(self, editor, settings, plan, ctx) -> bool:
        del plan
        if not settings.clean_para_ids:
            return False
        if not _is_para_id_part(editor.name):
            return False
        root = editor.parse()
        if root is None:
            return False
        renumber = _comments_retained(settings)
        touched = 0
        for element in root.iter():
            if not isinstance(element.tag, str):
                continue
            for attribute in _PARA_ID_ATTRIBUTES:
                value = element.get(attribute)
                if not value:
                    continue
                if renumber:
                    # w15:paraId/@w15:paraIdParent and w16cid:paraId name the
                    # *same* paragraph ids w14:paraId does, so they share its
                    # map.
                    key = _TEXT_ID if attribute == _TEXT_ID else _PARA_ID
                    element.set(attribute, _mapped_para_id(ctx.state, key, value))
                else:
                    del element.attrib[attribute]
                touched += 1
        if not touched:
            return False
        editor.write(root)
        ctx.record(
            self.id,
            Action.ANONYMIZED if renumber else Action.REMOVED,
            part=editor.name,
            detail=f"{touched} paragraph/text id(s) {'renumbered' if renumber else 'removed'}",
            locator_value="@w14:paraId | @w14:textId",
        )
        return True


# -- original filenames and drawing names --------------------------------

_PIC = "http://schemas.openxmlformats.org/drawingml/2006/picture"
_A = NS["a"]
_R_NS = NS["r"]
_V = "urn:schemas-microsoft-com:vml"
_O = "urn:schemas-microsoft-com:office:office"
_WP15 = "http://schemas.microsoft.com/office/word/2012/wordprocessingDrawing"

_CNVPR = f"{{{_PIC}}}cNvPr"
_DOCPR = f"{{{_WP}}}docPr"
_IMAGEDATA = f"{{{_V}}}imagedata"
_O_TITLE = f"{{{_O}}}title"
_BLIP = f"{{{_A}}}blip"
_R_LINK = f"{{{_R_NS}}}link"

#: A drawing name that is really a filename: a path, an extension, or the
#: "Screenshot 2025-01-02 at 3.42 PM" shape macOS and Windows both produce.
_FILENAME_MARKERS = ("\\", "/", ":", "Screenshot", "Screen Shot", "IMG_", "DSC")
_FILENAME_EXTENSIONS = (
    ".png", ".jpg", ".jpeg", ".gif", ".tif", ".tiff", ".bmp", ".webp",
    ".emf", ".wmf", ".pdf", ".svg", ".heic",
)


def looks_like_a_filename(name: str) -> bool:
    lowered = name.lower()
    return (
        lowered.endswith(_FILENAME_EXTENSIONS)
        or any(marker in name for marker in _FILENAME_MARKERS)
    )


def _drawing_names(root) -> List[Tuple[Any, str, str]]:
    """``(element, attribute, value)`` for every name-bearing drawing node."""
    found: List[Tuple[Any, str, str]] = []
    for tag, attribute in ((_CNVPR, "name"), (_DOCPR, "name")):
        for element in root.iter(tag):
            value = element.get(attribute)
            if value:
                found.append((element, attribute, value))
    for element in root.iter(_IMAGEDATA):
        value = element.get(_O_TITLE)
        if value:
            found.append((element, _O_TITLE, value))
    for element in root.iter(_BLIP):
        value = element.get(_R_LINK)
        if value:
            found.append((element, _R_LINK, value))
    return found


def _original_filenames_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    findings: List[ProbeFinding] = []
    for part, root in story_roots(pkg):
        names = _drawing_names(root)
        if not names:
            continue
        values = [f"{local_name(attribute)}={value}" for _el, attribute, value in names]
        filenames = [value for _el, _attr, value in names if looks_like_a_filename(value)]
        linked = [value for _el, attribute, value in names if attribute == _R_LINK]
        findings.append(ProbeFinding(
            part=part.name,
            locator_kind=LocatorKind.ATTRIBUTE,
            locator_value="pic:cNvPr/@name | wp:docPr/@name | v:imagedata/@o:title | a:blip/@r:link",
            before=ctx.sample(values),
            count=len(values),
            samples=ctx.sample(values),
            severity=Severity.HIGH if filenames else Severity.LOW,
            category=Category.LOCATIONS_PATHS if filenames else Category.CONTENT_LEAKAGE,
            location_values=[v for v in filenames if "/" in v or "\\" in v][: ctx.max_samples],
            evidence=(
                [f"{len(filenames)} name(s) that are really filenames"] if filenames else []
            ) + ([f"{len(linked)} externally linked image(s)"] if linked else []),
        ))
    return findings


def _external_image_rel_ids(zin, items) -> Dict[str, set]:
    """``{rels part -> relationship ids}`` for every External image a story
    part points at. Resolved from the ``.rels`` parts alone, which is what
    the plan phase is allowed to read."""
    from ..opc.names import rels_source_part
    from ..opc.reltypes import relationship_name

    found: Dict[str, set] = {}
    for item in items:
        name = item.filename
        if not name.endswith(".rels") or not is_story_entry(rels_source_part(name)):
            continue
        try:
            root = _safe_fromstring(zin.read(name))
        except Exception:
            continue
        for rel in list(root):
            if relationship_name(rel.get("Type") or "") != "image":
                continue
            if (rel.get("TargetMode") or "") != "External":
                continue
            rel_id = rel.get("Id") or ""
            if rel_id:
                found.setdefault(name, set()).add(rel_id)
    return found


def _strip_references_to(root, rel_ids) -> int:
    """Delete every ``r:``-namespace attribute naming one of ``rel_ids``."""
    removed = 0
    for element in root.iter():
        if not isinstance(element.tag, str):
            continue
        for attribute in list(element.attrib):
            if attribute.startswith(f"{{{_R_NS}}}") and element.get(attribute) in rel_ids:
                del element.attrib[attribute]
                removed += 1
    return removed


class OriginalFilenamesProbe:
    """What a picture was called before it was a picture.

    Word stores the source file's own name in ``pic:cNvPr @name`` and
    ``wp:docPr @name`` when an image is inserted, and VML keeps the same
    thing in ``v:imagedata @o:title``. "Screenshot 2025-01-02 at 3.42
    PM.png" dates a screenshot to the minute; a name carrying a path names
    a directory on the author's machine. ``a:blip @r:link`` is worse than a
    name: the image is not embedded at all, and the document fetches it
    from wherever that relationship points every time it is opened.
    """

    id = "story.original_filenames"

    spec = ProbeSpec(
        id=id,
        surface="Original image filenames in drawing and VML names",
        category=Category.CONTENT_LEAKAGE,
        default_severity=Severity.MEDIUM,
        settings=("clean_original_filenames",),
        scope=Scope.ZIP_STREAM,
        glossary_key="Original Image Filenames",
        parts=("word/document.xml", "word/header*.xml"),
        scanned_by_redaction=False,
        explanation=(
            "An inserted picture keeps the name of the file it came from, which "
            "can date a screenshot to the minute or name a folder on the author's "
            "machine."
        ),
    )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        return _original_filenames_inspect(pkg, ctx)

    def plan(self, zin, items, settings) -> RemovalPlan:
        """Mark every External image relationship a story part owns.

        Dropping ``a:blip @r:link`` in the stream phase is not enough: the
        relationship it named still carries the address, so the scrubbed
        package still says where the picture lives. The relationship has
        to go with it, and it has to be decided here -- a ``.rels`` entry
        is routinely written to the output before the story part that
        referenced it is streamed.
        """
        plan = RemovalPlan()
        if not settings.clean_original_filenames:
            return plan
        plan.removed_relationship_ids.update(_external_image_rel_ids(zin, items))
        return plan

    def apply(self, editor, settings, plan, ctx) -> bool:
        if not settings.clean_original_filenames or not is_story_entry(editor.name):
            return False
        root = editor.parse()
        if root is None:
            return False
        counter = ctx.state.setdefault("story.picture_counter", [0])
        changed = 0
        for element, attribute, _value in _drawing_names(root):
            if attribute == "name":
                counter[0] += 1
                element.set(attribute, f"Picture {counter[0]}")
            else:
                # @o:title and @r:link have no neutral replacement: a title
                # is optional, and an external image link is a reference
                # Marcut cannot sanitize without keeping the address.
                del element.attrib[attribute]
            changed += 1
        # Any other reference to a relationship the plan deleted -- a VML
        # v:imagedata @r:href or @r:id, say -- goes too, or the output has
        # a dangling r:id and validate_package fails it (R_REF_DANGLING).
        dropped = getattr(plan, "removed_relationship_ids", {}).get(
            rels_path_for(editor.name), set()
        )
        if dropped:
            changed += _strip_references_to(root, dropped)
        if not changed:
            return False
        editor.write(root)
        ctx.record(
            self.id,
            Action.REPLACED,
            part=editor.name,
            detail=f"{changed} drawing name/title/link value(s)",
            locator_value="pic:cNvPr/@name | wp:docPr/@name",
        )
        return True


# -- paste provenance -----------------------------------------------------

_DIVS = f"{{{_W}}}divs"
_SMART_TAG = f"{{{_W}}}smartTag"
_CUSTOM_XML = f"{{{_W}}}customXml"
_SDT_PR = f"{{{_W}}}sdtPr"
_DATA_BINDING = f"{{{_W}}}dataBinding"
_SDT_ID_TAGS = (f"{{{_W}}}alias", f"{{{_W}}}tag", f"{{{_W}}}id")
_WEB_VIDEO = f"{{{_WP15}}}webVideoPr"
_EMBEDDED_HTML = "embeddedHtml"
WEB_SETTINGS_PART = "word/websettings.xml"


#: The property children of a wrapper this module unwraps. They describe
#: the *wrapper* (a smart tag's attributes, a custom-XML element's
#: properties), so promoting one into the paragraph would put an element
#: there that WordprocessingML's w:p content model does not allow.
_WRAPPER_PROPERTY_TAGS = (f"{{{_W}}}smartTagPr", f"{{{_W}}}customXmlPr")


def _unwrap(element) -> bool:
    """Replace an element with its own children, keeping run order.

    The wrapper's own property child is dropped rather than promoted: it
    belongs to the element being removed, and a ``w:smartTagPr`` sitting
    directly under a ``w:p`` is invalid WordprocessingML that Word repairs
    (or refuses) on open.
    """
    parent = element.getparent()
    if parent is None:
        return False
    index = parent.index(element)
    offset = 0
    for child in list(element):
        if child.tag in _WRAPPER_PROPERTY_TAGS:
            element.remove(child)
            continue
        parent.insert(index + offset, child)
        offset += 1
    parent.remove(element)
    return True


def _paste_provenance_scan(root) -> List[str]:
    hits: List[str] = []
    for element in root.iter(_DIVS):
        hits.append(f"w:divs ({len(element)} HTML div(s))")
    for tag in (_SMART_TAG, _CUSTOM_XML):
        for element in root.iter(tag):
            hits.append(
                f"{local_name(tag)}="
                + (element.get(f"{{{_W}}}element") or element.get(f"{{{_W}}}uri") or "")
            )
    for sdt_pr in root.iter(_SDT_PR):
        if sdt_pr.find(_DATA_BINDING) is not None:
            continue
        for tag in _SDT_ID_TAGS:
            for element in sdt_pr.findall(tag):
                hits.append(f"w:sdtPr/{local_name(tag)}={element.get(f'{{{_W}}}val') or ''}")
    for element in root.iter(_WEB_VIDEO):
        if element.get(_EMBEDDED_HTML):
            hits.append("wp15:webVideoPr/@embeddedHtml")
    return hits


def _paste_provenance_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    findings: List[ProbeFinding] = []
    for part in sorted(pkg.parts.values(), key=lambda p: p.name):
        if not (is_story_entry(part.name) or part.name.lower() == WEB_SETTINGS_PART):
            continue
        root = pkg.xml_of(part.name)
        if root is None:
            continue
        hits = _paste_provenance_scan(root)
        if not hits:
            continue
        videos = [
            (element.get(_EMBEDDED_HTML) or "")
            for element in root.iter(_WEB_VIDEO)
            if element.get(_EMBEDDED_HTML)
        ]
        findings.append(ProbeFinding(
            part=part.name,
            locator_kind=LocatorKind.XPATH,
            locator_value="w:divs | w:smartTag | w:customXml | w:sdtPr | wp15:webVideoPr",
            before=ctx.sample(hits),
            count=len(hits),
            samples=ctx.sample(hits),
            severity=Severity.HIGH if videos else Severity.LOW,
            category=Category.CONTENT_LEAKAGE,
            leak_values=[
                ("web_video_embedded_html", value[: ctx.max_excerpt_chars], False)
                for value in videos[: ctx.max_samples]
            ],
        ))
    return findings


class PasteProvenanceProbe:
    """What survives a paste: where the content came from.

    ``webSettings.xml``'s ``w:divs`` is the HTML div tree of a web page
    pasted into the document, complete with its CSS and often its source
    markup. ``w:smartTag`` and ``w:customXml`` wrap runs in a schema the
    pasting application recognized (a CRM's contact ids, a finance tool's
    tickers). ``w:sdtPr``'s alias, tag and id name a content control's
    template field. A ``wp15:webVideoPr`` carries the whole embed
    ``<iframe>`` of an online video, third-party URL included.

    Everything here is provenance, not content: the runs are kept, the
    wrapper is unwrapped or dropped. A content control bound to custom XML
    (``w:dataBinding``) is left alone -- its tag is a live join, and
    ``clean_data_bindings`` is the setting that governs it.
    """

    id = "story.paste_provenance"

    spec = ProbeSpec(
        id=id,
        surface="Paste provenance: HTML divs, smart tags, custom XML wrappers, "
                "content-control tags, web-video embeds",
        category=Category.CONTENT_LEAKAGE,
        default_severity=Severity.MEDIUM,
        settings=("clean_hidden_paste_provenance",),
        scope=Scope.ZIP_STREAM,
        glossary_key="Paste Provenance",
        parts=("word/document.xml", "word/webSettings.xml"),
        scanned_by_redaction=False,
        explanation=(
            "Pasted content keeps its origin: the HTML div tree of the page it came "
            "from, the schema a smart tag recognized it under, the template field a "
            "content control was built from."
        ),
    )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        return _paste_provenance_inspect(pkg, ctx)

    def apply(self, editor, settings, plan, ctx) -> bool:
        del plan
        if not settings.clean_hidden_paste_provenance:
            return False
        name = editor.name.lower()
        if not (is_story_entry(editor.name) or name == WEB_SETTINGS_PART):
            return False
        root = editor.parse()
        if root is None:
            return False
        changed = 0
        for element in list(root.iter(_DIVS)):
            changed += 1 if _remove(element) else 0
        # Unwrap innermost-first: a smart tag nested inside another is
        # detached by its parent's unwrap otherwise.
        for tag in (_SMART_TAG, _CUSTOM_XML):
            for element in reversed(list(root.iter(tag))):
                changed += 1 if _unwrap(element) else 0
        for sdt_pr in root.iter(_SDT_PR):
            if sdt_pr.find(_DATA_BINDING) is not None:
                continue
            for tag in _SDT_ID_TAGS:
                for element in sdt_pr.findall(tag):
                    changed += 1 if _remove(element) else 0
        for element in root.iter(_WEB_VIDEO):
            if element.get(_EMBEDDED_HTML):
                del element.attrib[_EMBEDDED_HTML]
                changed += 1
        if not changed:
            return False
        editor.write(root)
        ctx.record(
            self.id,
            Action.REMOVED,
            part=editor.name,
            detail=f"{changed} paste-provenance element(s)/attribute(s)",
            locator_value="w:divs | w:smartTag | w:customXml | w:sdtPr | wp15:webVideoPr",
        )
        return True


# -- spelling/grammar state and rendered page breaks ---------------------

_PROOF_ERR = f"{{{_W}}}proofErr"
_LAST_RENDERED = f"{{{_W}}}lastRenderedPageBreak"


def _proof_errors_scan(root) -> List[str]:
    return [
        f"w:proofErr type={element.get(f'{{{_W}}}type') or ''}"
        for element in root.iter(_PROOF_ERR)
    ]


def _rendered_breaks_scan(root) -> List[str]:
    return ["w:lastRenderedPageBreak" for _ in root.iter(_LAST_RENDERED)]


class ProofErrorsProbe:
    """``w:proofErr`` -- where the spell checker flagged something.

    A ``spellStart``/``spellEnd`` pair around a name says the authoring
    machine's dictionary did not know it, which distinguishes an unusual
    surname (or a codename) from ordinary prose, and the marks survive long
    after the text around them is redacted. This is the story-part half of
    ``clean_spell_grammar_state``, whose ``settings.xml`` half
    (``w:proofState``) is owned by ``settings.proof_state``.
    """

    id = "story.proof_errors"

    spec = ProbeSpec(
        id=id,
        surface="Spelling/grammar proofing marks in the text",
        category=Category.SOFTWARE_DEVICE,
        default_severity=Severity.LOW,
        settings=("clean_spell_grammar_state",),
        scope=Scope.ZIP_STREAM,
        glossary_key="Spell/Grammar State",
        parts=("word/document.xml",),
        scanned_by_redaction=False,
        explanation=(
            "Proofing marks show which words the authoring machine's dictionary "
            "did not recognize, which is itself a signal about the text."
        ),
    )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        return _count_findings(_proof_errors_scan, locator="w:proofErr")(pkg, ctx)

    def apply(self, editor, settings, plan, ctx) -> bool:
        del plan
        if not settings.clean_spell_grammar_state or not is_story_entry(editor.name):
            return False
        root = editor.parse()
        if root is None:
            return False
        removed = 0
        for element in list(root.iter(_PROOF_ERR)):
            removed += 1 if _remove(element) else 0
        if not removed:
            return False
        editor.write(root)
        ctx.record(
            self.id,
            Action.REMOVED,
            part=editor.name,
            detail=f"{removed} proofing mark(s)",
            locator_value="w:proofErr",
        )
        return True


class RenderedPageBreaksProbe:
    """``w:lastRenderedPageBreak`` -- where the pages fell on one machine.

    Word writes these when it lays the document out, so they record the
    pagination produced by a particular printer driver, page size and font
    set. Reported only here; removal belongs to ``clean_editor_state``
    (phase P6), which owns the rest of the layout/editor state.
    """

    id = "story.rendered_page_breaks"

    spec = ProbeSpec(
        id=id,
        surface="Rendered page breaks from the authoring machine's layout",
        category=Category.SOFTWARE_DEVICE,
        default_severity=Severity.INFO,
        settings=(),
        scope=Scope.REPORT_ONLY,
        parts=("word/document.xml",),
        scanned_by_redaction=False,
        explanation=(
            "Word records where pages broke when it last laid the document out, "
            "which reflects the authoring machine's printer driver and fonts."
        ),
    )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        return _count_findings(
            _rendered_breaks_scan, locator="w:lastRenderedPageBreak"
        )(pkg, ctx)


# -- altChunks, subdocuments and SmartArt --------------------------------

_ALT_CHUNK = f"{{{_W}}}altChunk"
_SUB_DOC = f"{{{_W}}}subDoc"
_R_ID = f"{{{_R_NS}}}id"
_DGM = "http://schemas.openxmlformats.org/drawingml/2006/diagram"
_DGM_PT = f"{{{_DGM}}}pt"
_A_T = f"{{{_A}}}t"

#: The relationship type of an embedded chunk of foreign content, matched
#: on the URI's last segment like every other relationship predicate.
ALT_CHUNK_REL_NAME = "afchunk"
SUB_DOC_REL_NAME = "subdocument"


def _alt_chunk_targets(zin, items) -> Dict[str, str]:
    """``{part name -> owning story part}`` for every altChunk part.

    Resolved from the ``.rels`` parts alone, which is what the plan phase
    is allowed to read.
    """
    from ..opc.names import resolve_target
    from ..opc.reltypes import relationship_name

    targets: Dict[str, str] = {}
    for item in items:
        name = item.filename
        if not name.endswith(".rels"):
            continue
        try:
            root = _safe_fromstring(zin.read(name))
        except Exception:
            continue
        for rel in list(root):
            if relationship_name(rel.get("Type") or "") != ALT_CHUNK_REL_NAME:
                continue
            if (rel.get("TargetMode") or "") == "External":
                continue
            resolved = resolve_target(name, rel.get("Target") or "")
            if resolved:
                targets[resolved] = name
    return targets


def _alt_chunk_parts(pkg) -> List[Any]:
    """Every part an ``aFChunk`` relationship points at.

    Matching ``"afchunk"`` in the part name was a guess about what Word
    happens to call the file. A chunk Word imported from ``report.htm``,
    or one a generator named anything else, was then never reported and
    never warned about -- the exact content the redaction cannot scan.
    The relationship type is what actually makes a part an altChunk, and
    it is what ``plan()`` already resolves.
    """
    from ..opc.reltypes import relationship_name

    names = {
        rel.resolved for rel in pkg.rels
        if relationship_name(rel.reltype) == ALT_CHUNK_REL_NAME
        and not rel.is_external and rel.resolved
    }
    return [
        part for part in sorted(pkg.parts.values(), key=lambda p: p.name)
        if part.name in names or part_key(part.name) in names
    ]


def _alt_chunks_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    findings: List[ProbeFinding] = []
    chunk_parts = _alt_chunk_parts(pkg)
    for part, root in story_roots(pkg):
        references = [
            element.get(_R_ID) or "(no r:id)" for element in root.iter(_ALT_CHUNK)
        ]
        if references:
            findings.append(ProbeFinding(
                part=part.name,
                locator_kind=LocatorKind.XPATH,
                locator_value="w:altChunk",
                before=references,
                count=len(references),
                severity=Severity.HIGH,
                category=Category.CONTENT_LEAKAGE,
            ))
    for part in chunk_parts:
        excerpt = ""
        try:
            excerpt = pkg.read_head(part.name, ctx.max_excerpt_chars * 2).decode(
                "utf-8", "replace"
            )[: ctx.max_excerpt_chars]
        except Exception:
            excerpt = ""
        if not ctx.settings.clean_alt_chunks:
            ctx.warn(
                "ALTCHUNK_NOT_SCANNED",
                "Imported content travels with this document and was never scanned "
                "for the identifiers the redaction removes.",
                f"{part.name}: {part.size} bytes",
            )
        findings.append(ProbeFinding(
            part=part.name,
            locator_kind=LocatorKind.ZIP_ENTRY,
            locator_value=part.name,
            before=f"{part.size} bytes of imported content ({part.content_type or 'unknown type'})",
            count=1,
            severity=Severity.HIGH,
            category=Category.CONTENT_LEAKAGE,
            leak_values=[("alt_chunk", excerpt, False)] if excerpt else [],
            evidence=[part.content_type] if part.content_type else [],
        ))
    return findings


class AltChunksProbe:
    """``w:altChunk`` -- a whole foreign document carried inside this one.

    An altChunk is an HTML, MHT or RTF file embedded as a part and spliced
    into the body when Word opens the document. Marcut's redaction never
    sees it: the pipeline walks WordprocessingML runs, and an ``afchunk.mht``
    is none. So it ships with every name, address and header its source had.

    With ``clean_alt_chunks`` on the element, the part, its relationship
    and its content-type ``Override`` all go, and the removal is announced
    -- this deletes visible content, which no other metadata setting does.
    With it off the content is reported as a leak that the redaction did
    not cover, rather than passing silently.
    """

    id = "story.alt_chunks"

    spec = ProbeSpec(
        id=id,
        surface="Imported content parts (w:altChunk / afchunk.mht)",
        category=Category.CONTENT_LEAKAGE,
        default_severity=Severity.HIGH,
        settings=("clean_alt_chunks",),
        scope=Scope.ZIP_STREAM,
        glossary_key="Imported Content (altChunk)",
        parts=("word/document.xml", "word/afchunk*.mht"),
        scanned_by_redaction=False,
        explanation=(
            "An imported HTML/MHT/RTF chunk is spliced into the document when Word "
            "opens it, and the redaction pipeline never scanned a word of it."
        ),
    )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        return _alt_chunks_inspect(pkg, ctx)

    def plan(self, zin, items, settings) -> RemovalPlan:
        plan = RemovalPlan()
        if not settings.clean_alt_chunks:
            return plan
        targets = _alt_chunk_targets(zin, items)
        present = {item.filename for item in items}
        plan.removed_parts.update(name for name in targets if name in present)
        return plan

    def apply(self, editor, settings, plan, ctx) -> bool:
        del plan
        if not settings.clean_alt_chunks or not is_story_entry(editor.name):
            return False
        root = editor.parse()
        if root is None:
            return False
        removed = 0
        for element in list(root.iter(_ALT_CHUNK)):
            removed += 1 if _remove(element) else 0
        if not removed:
            return False
        editor.write(root)
        ctx.warn(
            "CONTENT_REMOVED_ALTCHUNK",
            (
                "Imported content was removed from the document along with its "
                "unscanned text."
            ),
            f"{editor.name}: {removed} w:altChunk reference(s)",
        )
        ctx.record(
            self.id,
            Action.REMOVED,
            part=editor.name,
            detail=f"{removed} imported content chunk(s)",
            locator_value="w:altChunk",
        )
        return True


def _sub_document_rels(zin, items) -> Dict[str, List[Tuple[str, str, bool, str]]]:
    """``{rels part -> [(rId, target, is_external, resolved)]}`` for every
    ``subDocument`` relationship, resolved from the ``.rels`` parts alone.

    Unlike :func:`~marcut.docx_pkg.opc.refs.rel_ids_targeting`, an External
    target is *kept*: the whole point of a sub-document link is the address
    it carries, and the usual case is a path on the author's file server.
    """
    from ..opc.names import part_key, resolve_target
    from ..opc.reltypes import relationship_name

    found: Dict[str, List[Tuple[str, str, bool, str]]] = {}
    for item in items:
        name = item.filename
        if not name.endswith(".rels"):
            continue
        try:
            root = _safe_fromstring(zin.read(name))
        except Exception:
            continue
        for rel in list(root):
            if relationship_name(rel.get("Type") or "") != SUB_DOC_REL_NAME:
                continue
            rel_id = rel.get("Id") or ""
            if not rel_id:
                continue
            target = rel.get("Target") or ""
            external = (rel.get("TargetMode") or "") == "External"
            resolved = "" if external else part_key(resolve_target(name, target))
            found.setdefault(name, []).append((rel_id, target, external, resolved))
    return found


def _non_sub_document_targets(zin, items) -> set:
    """Part keys that some relationship *other than* a sub-document link
    resolves to, read once in the plan phase. Decides whether an internal
    sub-document part can go with its link, or is shared with something
    that still needs it (a chapter file that is also an embedded package)."""
    from urllib.parse import unquote

    from ..opc.names import part_key, resolve_target
    from ..opc.reltypes import relationship_name

    targets: set = set()
    for item in items:
        name = item.filename
        if not name.endswith(".rels"):
            continue
        try:
            root = _safe_fromstring(zin.read(name))
        except Exception:
            continue
        for rel in list(root):
            if relationship_name(rel.get("Type") or "") == SUB_DOC_REL_NAME:
                continue
            if (rel.get("TargetMode") or "") == "External":
                continue
            key = part_key(resolve_target(name, rel.get("Target") or ""))
            # Both spellings, so a referrer using ``sub%20doc1.docx`` still
            # protects the part a sub-document link names as ``sub doc1.docx``.
            targets.add(key)
            targets.add(part_key(unquote(key)))
    return targets


def _sub_documents_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    findings: List[ProbeFinding] = []
    for part, root in story_roots(pkg):
        targets: List[str] = []
        evidence: List[str] = []
        for element in root.iter(_SUB_DOC):
            rel_id = element.get(_R_ID) or ""
            rel = pkg.rels.by_id(part.name, rel_id) if rel_id else None
            if rel is None:
                targets.append(f"{rel_id or '(no r:id)'} (unresolved)")
                evidence.append("unresolved")
                continue
            targets.append(rel.target)
            evidence.append("external" if rel.is_external else f"internal:{rel.resolved or rel.target}")
        if not targets:
            continue
        findings.append(ProbeFinding(
            part=part.name,
            locator_kind=LocatorKind.XPATH,
            locator_value="w:subDoc",
            before=targets,
            count=len(targets),
            # A location is an address on the author's machine. An internal
            # target is a part name inside this package -- it stays in
            # ``evidence`` as ``internal:<part>`` and never reaches the
            # Paths section (the same filter ``story.original_filenames``
            # applies to a picture name).
            location_values=[
                t for t, e in zip(targets, evidence) if e == "external"
            ],
            evidence=evidence,
        ))
    return findings


class SubDocumentsProbe:
    """``w:subDoc`` -- a master document's link to a sub-document.

    Word's master-document feature keeps each chapter in its own file and
    includes it *by reference*: the master carries a ``subDocument``
    relationship whose target is where the chapter lives -- a path on
    the author's file server, usually, and occasionally a part inside the
    package. The text never travels with the master, so there is nothing
    for the redaction to scan; what leaks is the address.

    With ``clean_sub_documents`` on, the element, its relationship (External
    or internal) and -- when the target is a part nothing else references
    -- the part itself are removed, and the run announces it: a reader
    opening the master will no longer see the sub-document's content, so
    this deletes something a reader could see, like ``clean_alt_chunks``.
    Off, the link is reported as a location.
    """

    id = "story.sub_documents"

    spec = ProbeSpec(
        id=id,
        surface="Master-document sub-document links (w:subDoc)",
        category=Category.LOCATIONS_PATHS,
        default_severity=Severity.MEDIUM,
        settings=("clean_sub_documents",),
        scope=Scope.ZIP_STREAM,
        glossary_key="Sub-document Links",
        parts=("word/document.xml", "word/header*.xml", "word/footer*.xml"),
        scanned_by_redaction=False,
        explanation=(
            "This document includes a subdocument by reference: the text lives "
            "in another file, at an address this document carries."
        ),
    )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        return _sub_documents_inspect(pkg, ctx)

    def plan(self, zin, items, settings) -> RemovalPlan:
        """Every ``subDocument`` relationship goes, External or not, and an
        internal target goes with it unless another relationship still
        needs it. Decided here because the ``.rels`` entry is routinely
        written before the story part that referenced it is streamed.

        The internal target is treated as one flat package part: its
        content-type ``Override`` is pruned with it by the stream phase's
        content-types rewrite, and a ``.rels`` part of its own (which Word
        does not write for a sub-document, and which would be an orphan
        once the part is gone) is left to ``clean_orphaned_parts`` -- the
        same treatment ``story.alt_chunks`` gives an imported chunk. A
        target spelled with percent-encoding is matched after unquoting,
        so the part is not stranded as an unreferenced orphan carrying the
        chapter's own author and dates.
        """
        from urllib.parse import unquote

        from ..opc.names import part_key

        plan = RemovalPlan()
        if not settings.clean_sub_documents:
            return plan
        present = {part_key(item.filename): item.filename for item in items}
        sub_document_rels = _sub_document_rels(zin, items)
        if not sub_document_rels:
            return plan
        still_needed = _non_sub_document_targets(zin, items)
        for rels_name, rels in sub_document_rels.items():
            for rel_id, _target, external, resolved in rels:
                plan.removed_relationship_ids.setdefault(rels_name, set()).add(rel_id)
                if external or not resolved:
                    continue
                key = resolved if resolved in present else part_key(unquote(resolved))
                if key not in present or key in still_needed:
                    continue
                plan.removed_parts.add(present[key])
        return plan

    def apply(self, editor, settings, plan, ctx) -> bool:
        if not settings.clean_sub_documents or not is_story_entry(editor.name):
            return False
        root = editor.parse()
        if root is None:
            return False
        removed = 0
        for element in list(root.iter(_SUB_DOC)):
            removed += 1 if _remove(element) else 0
        dropped = getattr(plan, "removed_relationship_ids", {}).get(
            rels_path_for(editor.name), set()
        )
        stripped = _strip_references_to(root, dropped) if dropped else 0
        if not removed and not stripped:
            return False
        editor.write(root)
        if removed:
            ctx.warn(
                "CONTENT_REMOVED_SUBDOC",
                (
                    "A sub-document link was removed: the master document no longer "
                    "includes that file's content when it is opened."
                ),
                f"{editor.name}: {removed} w:subDoc reference(s)",
            )
        detail = f"{removed} sub-document link(s)"
        if stripped:
            detail += f", {stripped} other reference(s) to a dropped relationship"
        ctx.record(
            self.id,
            Action.REMOVED if removed else Action.REPLACED,
            part=editor.name,
            detail=detail,
            locator_value="w:subDoc",
        )
        return True


class RsidAttributesProbe:
    """The rsid attributes on story elements, in the stream (``clean_rsids``).

    ``w:rsidR``/``w:rsidRPr``/``w:rsidP``/``w:rsidDel``/``w:rsidSect``/
    ``w:rsidTr``/``w:rsidRDefault`` stamp every paragraph, run and section
    with the editing session that touched it. The object-graph hardener
    strips them from the document Marcut loads; a package that is only
    ever streamed -- a nested ``.docx`` re-entered by ``scrub_nested_packages``,
    a sub-document part kept in place, a bare ``rewrite_docx_zip()`` -- never
    reached that pass, so its body kept every session id after
    ``word/settings.xml``'s list of them was gone (found by the leak corpus
    when ``clean_sub_documents`` left ``balanced``). Idempotent with the
    hardener: whichever runs first removes them, the other finds none.
    """

    id = "story.rsid_attributes"

    spec = ProbeSpec(
        id=id,
        surface="Revision-session (rsid) attributes on story elements",
        category=Category.CORRELATION_IDS,
        default_severity=Severity.LOW,
        settings=("clean_rsids",),
        scope=Scope.ZIP_STREAM,
        parts=(
            "word/document.xml", "word/header*.xml", "word/footer*.xml",
            "word/footnotes.xml", "word/endnotes.xml", "word/comments.xml",
            "word/glossary/*.xml",
        ),
        scanned_by_redaction=False,
        explanation=(
            "Each rsid names an editing session; a session id shared between two "
            "documents ties them to the same editing history."
        ),
    )

    # ``inspect`` walks ``story_roots`` (content-type driven) and ``apply``
    # gates on ``is_story_entry`` (name driven), like every P5 probe; the
    # two coincide on Word's own part names.

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        findings: List[ProbeFinding] = []
        for part, root in story_roots(pkg):
            count = 0
            for element in root.iter():
                if not isinstance(element.tag, str):
                    continue
                count += sum(1 for key in element.attrib if is_rsid_attribute(key))
            if count:
                findings.append(ProbeFinding(
                    part=part.name,
                    locator_kind=LocatorKind.ATTRIBUTE,
                    locator_value="@w:rsid*",
                    before=f"{count} rsid attribute(s)",
                    count=count,
                ))
        return findings

    def apply(self, editor, settings, plan, ctx) -> bool:
        del plan
        if not settings.clean_rsids or not is_story_entry(editor.name):
            return False
        root = editor.parse()
        if root is None:
            return False
        removed = 0
        for element in root.iter():
            if not isinstance(element.tag, str):
                continue
            for key in list(element.attrib):
                if is_rsid_attribute(key):
                    del element.attrib[key]
                    removed += 1
        if not removed:
            return False
        editor.write(root)
        ctx.record(
            self.id,
            Action.REMOVED,
            part=editor.name,
            detail=f"{removed} rsid attribute(s)",
            locator_value="@w:rsid*",
        )
        return True


class SmartArtTextProbe:
    """Text inside a SmartArt diagram, which the redaction now scans (P9).

    ``word/diagrams/data*.xml`` holds the diagram's own model: each
    ``dgm:pt`` carries ``a:t`` runs that render as visible text in the
    document, and ``word/diagrams/drawing*.xml`` holds Word's cached copy
    of the same strings. Both are indexed by ``DocumentIndex`` and
    redacted by ``RevisionWriter`` since P9, so a name typed into an org
    chart is replaced like any other -- but in place, because DrawingML
    has no ``w:ins``/``w:del``, which the run discloses once as
    ``SMARTART_REDACTED_WITHOUT_TRACKING``. Still reported here: the text
    ships in the output, so the inventory names it as content the reader
    should look at, now with ``scanned_by_redaction`` true.
    """

    id = "story.smartart_text"

    spec = ProbeSpec(
        id=id,
        surface="Text inside SmartArt diagrams",
        category=Category.CONTENT_LEAKAGE,
        default_severity=Severity.HIGH,
        settings=(),
        scope=Scope.REPORT_ONLY,
        parts=("word/diagrams/data1.xml",),
        scanned_by_redaction=True,
        explanation=(
            "SmartArt text lives in the diagram's own data part. The redaction "
            "pipeline scans and replaces it (P9), but in place: DrawingML "
            "cannot carry tracked changes, so those edits are not reviewable "
            "in Word's review pane."
        ),
    )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        findings: List[ProbeFinding] = []
        for part in sorted(pkg.parts.values(), key=lambda p: p.name):
            lowered = part.name.lower()
            if not (lowered.startswith("word/diagrams/") and "data" in lowered):
                continue
            root = pkg.xml_of(part.name)
            if root is None:
                continue
            texts: List[str] = []
            for point in root.iter(_DGM_PT):
                text = "".join(node.text or "" for node in point.iter(_A_T)).strip()
                if text:
                    texts.append(text)
            if not texts:
                continue
            findings.append(ProbeFinding(
                part=part.name,
                locator_kind=LocatorKind.XPATH,
                locator_value="dgm:pt//a:t",
                before=ctx.sample(texts),
                count=len(texts),
                samples=ctx.sample(texts),
                leak_values=[
                    ("smartart_text", text[: ctx.max_excerpt_chars], True)
                    for text in texts[: ctx.max_samples]
                ],
            ))
        return findings
