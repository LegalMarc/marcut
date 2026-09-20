"""Package-integrity validation: is this still a DOCX Word can open?

Marcut removes parts, relationships and elements. Every one of those edits
can leave a package that unzips fine and opens to a repair prompt: a
relationship whose target is gone, an ``r:id`` whose relationship is gone, an
``Override`` for a part that no longer exists. :func:`validate_package` is
the fail-closed gate for that (D4/R5 in the plan): the pipeline validates the
input to get a *baseline*, validates the output after the last write, and
fails the run only for an error the input did not already have.

Two severities, and the distinction is the whole design:

- **errors** -- Word would refuse or repair the file. A new one aborts the
  run (``OUTPUT_PACKAGE_INVALID``) and the transactional temp files are
  discarded, so a broken output never replaces the user's file.
- **warnings** -- suspicious but openable (a duplicate ZIP entry, an
  ``Override`` for a missing part, an unbalanced bookmark). Reported in the
  inventory, never fatal.

``MARCUT_PACKAGE_VALIDATION=warn`` downgrades every new error to a warning,
for debugging a document the validator is wrong about.
"""

from __future__ import annotations

import os
import zipfile
from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, List, Optional, Set, Tuple

from ..xml_utils import _safe_fromstring
from . import names as part_names
from .package import CONTENT_TYPES_PART, ROOT_RELS_PART, OpcPackage, PartKind
from .refs import iter_r_references

__all__ = [
    "ERROR_CODES",
    "WARNING_CODES",
    "IntegrityIssue",
    "IntegrityResult",
    "validation_mode",
    "validate_package",
]

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_OFFICE_DOCUMENT_REL = "officeDocument"

#: Codes that mean "Word would refuse or repair this file".
ERROR_CODES: Tuple[str, ...] = (
    "ZIP_UNREADABLE",
    "CONTENT_TYPES_MISSING",
    "CONTENT_TYPES_MALFORMED",
    "PART_WITHOUT_CONTENT_TYPE",
    "ROOT_RELS_MISSING",
    "OFFICEDOCUMENT_MISSING",
    "OFFICEDOCUMENT_DANGLING",
    "RELS_MALFORMED",
    "REL_TARGET_MISSING",
    "XML_MALFORMED",
    "R_REF_DANGLING",
    "HYPERLINK_NO_TARGET",
    "FOOTNOTE_REF_DANGLING",
    "ENDNOTE_REF_DANGLING",
    "COMMENT_REF_DANGLING",
    "SECTPR_HEADER_REF_DANGLING",
    "BODY_MISSING",
)

#: Codes that mean "suspicious, but the document still opens".
WARNING_CODES: Tuple[str, ...] = (
    "DUPLICATE_ENTRY",
    "OVERRIDE_WITHOUT_PART",
    "BOOKMARK_UNBALANCED",
    "NUMID_DANGLING",
    "STYLE_REF_DANGLING",
    "SECTPR_NOT_LAST",
    "NESTED_PACKAGE_INVALID",
    "XML_PART_TOO_LARGE",
)

#: Extensions of parts that are themselves OPC packages worth recursing into.
_NESTED_EXTENSIONS = ("docx", "dotx", "xlsx", "xlsm", "pptx")


def validation_mode() -> str:
    """``"warn"`` when ``MARCUT_PACKAGE_VALIDATION`` asks for it, else ``"fail"``."""
    return "warn" if os.environ.get("MARCUT_PACKAGE_VALIDATION", "").strip().lower() == "warn" else "fail"


def _nested_max_depth() -> int:
    try:
        return max(0, int(os.environ.get("MARCUT_NESTED_PACKAGE_MAX_DEPTH", "2")))
    except (TypeError, ValueError):
        return 2


def _nested_max_bytes() -> int:
    try:
        return max(0, int(os.environ.get("MARCUT_NESTED_PACKAGE_MAX_BYTES", str(32 * 1024 * 1024))))
    except (TypeError, ValueError):
        return 32 * 1024 * 1024


@dataclass(frozen=True)
class IntegrityIssue:
    """One validation finding, with the identity used for baseline matching."""

    code: str
    part: Optional[str] = None
    detail: str = ""

    @property
    def is_error(self) -> bool:
        return self.code in ERROR_CODES

    def key(self) -> Tuple[str, str]:
        """Baseline identity: a *kind* of problem in a *place*.

        Deliberately excludes ``detail``: a pre-existing dangling
        ``r:id`` whose message text shifts (a different rId survives the
        scrub) is the same pre-existing problem, and treating it as new
        would fail runs over already-damaged inputs.
        """
        return (self.code, self.part or "")


@dataclass
class IntegrityResult:
    """Everything one validation pass found."""

    issues: List[IntegrityIssue] = field(default_factory=list)
    checked: List[str] = field(default_factory=list)

    @property
    def errors(self) -> List[IntegrityIssue]:
        return [issue for issue in self.issues if issue.is_error]

    @property
    def warnings(self) -> List[IntegrityIssue]:
        return [issue for issue in self.issues if not issue.is_error]

    @property
    def ok(self) -> bool:
        return not self.errors

    def add(self, code: str, part: Optional[str] = None, detail: str = "") -> None:
        self.issues.append(IntegrityIssue(code=code, part=part, detail=detail))

    def keys(self) -> Set[Tuple[str, str]]:
        return {issue.key() for issue in self.issues}

    def new_errors(self, baseline: Optional["IntegrityResult"]) -> List[IntegrityIssue]:
        """Errors this result has that ``baseline`` did not."""
        known = baseline.keys() if baseline is not None else set()
        return [issue for issue in self.errors if issue.key() not in known]

    def as_inventory_dict(self, baseline: Optional["IntegrityResult"] = None) -> Dict[str, Any]:
        """The ``inventory_schema.Integrity`` shape, with ``preexisting`` flags."""
        known = baseline.keys() if baseline is not None else set()
        issues = [
            {
                "code": issue.code,
                "severity": "critical" if issue.is_error else "medium",
                "part": issue.part,
                "detail": issue.detail or None,
                "preexisting": issue.key() in known,
            }
            for issue in self.issues
        ]
        return {"ok": self.ok, "issues": issues, "checked": list(self.checked)}


# -- individual checks ----------------------------------------------------


def _check_content_types(pkg: OpcPackage, result: IntegrityResult) -> None:
    if not pkg.has_part(CONTENT_TYPES_PART):
        result.add("CONTENT_TYPES_MISSING", CONTENT_TYPES_PART, "the package declares no content types")
        return
    # N1: bounded, like every other raw read here -- an oversized
    # ``[Content_Types].xml`` is reported as XML_PART_TOO_LARGE (below) by
    # the ``oversized_xml_parts`` check, not decompressed unconditionally.
    raw = pkg.read_part_bounded(CONTENT_TYPES_PART)
    if raw is None:
        if CONTENT_TYPES_PART in pkg.oversized_xml_parts:
            return
        result.add("CONTENT_TYPES_MALFORMED", CONTENT_TYPES_PART, "could not be read")
        return
    try:
        _safe_fromstring(raw)
    except Exception as exc:
        result.add("CONTENT_TYPES_MALFORMED", CONTENT_TYPES_PART, str(exc))
        return
    if not pkg.content_types.defaults and not pkg.content_types.overrides:
        result.add("CONTENT_TYPES_MALFORMED", CONTENT_TYPES_PART, "no Default or Override entries")

    for part in pkg.parts.values():
        if part.kind in (PartKind.CONTENT_TYPES, PartKind.RELATIONSHIPS):
            continue
        if not part.content_type:
            result.add(
                "PART_WITHOUT_CONTENT_TYPE",
                part.name,
                "no Override and no Default for this extension",
            )
    present = {part_names.part_key(name) for name in pkg.part_names}
    for override in sorted(pkg.content_types.overrides):
        if override not in present:
            result.add("OVERRIDE_WITHOUT_PART", override, "Override names a part that is not in the package")


def _check_relationships(pkg: OpcPackage, result: IntegrityResult) -> None:
    if not pkg.has_part(ROOT_RELS_PART):
        result.add("ROOT_RELS_MISSING", ROOT_RELS_PART, "the package has no root relationships part")
    for part in pkg.parts.values():
        if part.kind is not PartKind.RELATIONSHIPS:
            continue
        # N1: bounded -- a 300 MB ``.rels`` part is refused (and reported
        # as XML_PART_TOO_LARGE via ``oversized_xml_parts``) instead of
        # being decompressed unconditionally.
        raw = pkg.read_part_bounded(part.name)
        if raw is None:
            if part.name in pkg.oversized_xml_parts:
                continue
            result.add("RELS_MALFORMED", part.name, "could not be read")
            continue
        try:
            _safe_fromstring(raw)
        except Exception as exc:
            result.add("RELS_MALFORMED", part.name, str(exc))

    present = {part_names.part_key(name) for name in pkg.part_names}
    office_document = None
    for rel in pkg.rels:
        if rel.is_external or not rel.target:
            continue
        if not rel.resolved or part_names.part_key(rel.resolved) not in present:
            result.add(
                "REL_TARGET_MISSING",
                rel.rels_path,
                f"{rel.r_id} -> {rel.target}",
            )
        if rel.rels_path == ROOT_RELS_PART and rel.reltype.rstrip("/").rpartition("/")[2] == _OFFICE_DOCUMENT_REL:
            office_document = rel

    if pkg.has_part(ROOT_RELS_PART):
        if office_document is None:
            result.add("OFFICEDOCUMENT_MISSING", ROOT_RELS_PART, "no officeDocument relationship")
        elif not office_document.resolved or part_names.part_key(office_document.resolved) not in present:
            result.add(
                "OFFICEDOCUMENT_DANGLING",
                ROOT_RELS_PART,
                f"officeDocument -> {office_document.target}",
            )


#: ``r:*`` references that are reported under their own, more specific code.
_SECTPR_REF_TAGS = (f"{{{_W}}}headerReference", f"{{{_W}}}footerReference")


def _check_part_xml(pkg: OpcPackage, result: IntegrityResult) -> None:
    """Every XML part parses, and every ``r:*`` id it uses is declared.

    ``w:headerReference``/``w:footerReference`` are reported under
    ``SECTPR_HEADER_REF_DANGLING`` instead of the generic
    ``R_REF_DANGLING`` -- a section losing its header is a distinct,
    recognisable failure -- and never under both.
    """
    for part in pkg.parts.values():
        if not part.is_xml or part.kind in (PartKind.CONTENT_TYPES, PartKind.RELATIONSHIPS):
            continue
        root = pkg.xml_of(part.name)
        if root is None:
            # N3: a part refused only because it exceeds the parse-size
            # cap is not malformed -- it may be a perfectly valid,
            # oversized document.xml. Reported once, package-wide, as
            # XML_PART_TOO_LARGE by ``_warn_oversized_parts`` below;
            # every downstream check for this part (r:* refs here, plus
            # the story/body checks) is skipped rather than treated as a
            # fail-closed error.
            if part.name in pkg.oversized_xml_parts:
                continue
            result.add("XML_MALFORMED", part.name, "part does not parse as XML")
            continue
        known = {rel.r_id for rel in pkg.rels.for_source(part.name)}
        for ref in iter_r_references(root):
            if ref.r_id in known:
                continue
            local = ref.element_tag.rpartition("}")[2]
            if ref.element_tag in _SECTPR_REF_TAGS:
                result.add("SECTPR_HEADER_REF_DANGLING", part.name, f"{local} {ref.r_id}")
            else:
                result.add("R_REF_DANGLING", part.name, f"{local}@r:{ref.attribute}={ref.r_id}")


def _check_story_references(pkg: OpcPackage, result: IntegrityResult) -> None:
    """Hyperlinks, note/comment references and body structure."""
    footnote_ids = _note_ids(pkg, "word/footnotes.xml", "footnote")
    endnote_ids = _note_ids(pkg, "word/endnotes.xml", "endnote")
    comment_ids = _note_ids(pkg, "word/comments.xml", "comment")
    style_ids = _style_ids(pkg)
    num_ids = _num_ids(pkg)

    for part in pkg.story_parts():
        root = pkg.xml_of(part.name)
        if root is None:
            continue
        for hyperlink in root.iter(f"{{{_W}}}hyperlink"):
            if hyperlink.get(f"{{{_R}}}id") or hyperlink.get(f"{{{_W}}}anchor"):
                continue
            result.add("HYPERLINK_NO_TARGET", part.name, "w:hyperlink with neither r:id nor w:anchor")
        _check_reference_ids(
            root, part.name, f"{{{_W}}}footnoteReference", footnote_ids, "FOOTNOTE_REF_DANGLING", result
        )
        _check_reference_ids(
            root, part.name, f"{{{_W}}}endnoteReference", endnote_ids, "ENDNOTE_REF_DANGLING", result
        )
        _check_reference_ids(
            root, part.name, f"{{{_W}}}commentReference", comment_ids, "COMMENT_REF_DANGLING", result
        )
        _check_bookmarks(root, part.name, result)
        if style_ids is not None:
            _check_style_refs(root, part.name, style_ids, result)
        if num_ids is not None:
            _check_num_refs(root, part.name, num_ids, result)

    if style_ids is not None:
        # Not a story part, but the only place w:numStyleLink lives.
        numbering = pkg.xml_of("word/numbering.xml")
        if numbering is not None:
            _check_style_refs(numbering, "word/numbering.xml", style_ids, result)

    document = pkg.xml_of("word/document.xml")
    if pkg.has_part("word/document.xml") and "word/document.xml" not in pkg.oversized_xml_parts:
        if document is None or document.find(f"{{{_W}}}body") is None:
            result.add("BODY_MISSING", "word/document.xml", "no w:body element")
        else:
            _check_sectpr_position(document.find(f"{{{_W}}}body"), result)


def _note_ids(pkg: OpcPackage, part_name: str, local: str) -> Set[str]:
    """Ids defined in a notes/comments part; empty when the part is absent.

    An absent part is not by itself an error -- a *reference* into it is,
    and that is reported at the reference, where the part name is useful.
    """
    if not pkg.has_part(part_name):
        return set()
    root = pkg.xml_of(part_name)
    if root is None:
        return set()
    return {
        element.get(f"{{{_W}}}id")
        for element in root.iter(f"{{{_W}}}{local}")
        if element.get(f"{{{_W}}}id")
    }


def _check_reference_ids(root, part_name, tag, defined, code, result: IntegrityResult) -> None:
    for element in root.iter(tag):
        ref_id = element.get(f"{{{_W}}}id")
        if ref_id is None:
            continue
        # Separator/continuation notes (ids 0 and -1) are always implicit.
        if ref_id in ("0", "-1"):
            continue
        if ref_id not in defined:
            result.add(code, part_name, f"{tag.rpartition('}')[2]} w:id={ref_id}")


def _check_bookmarks(root, part_name, result: IntegrityResult) -> None:
    starts = {
        element.get(f"{{{_W}}}id")
        for element in root.iter(f"{{{_W}}}bookmarkStart")
        if element.get(f"{{{_W}}}id")
    }
    ends = {
        element.get(f"{{{_W}}}id")
        for element in root.iter(f"{{{_W}}}bookmarkEnd")
        if element.get(f"{{{_W}}}id")
    }
    for orphan in sorted(starts ^ ends):
        result.add("BOOKMARK_UNBALANCED", part_name, f"bookmark id {orphan}")


#: Built-in style ids a document may reference without defining, because
#: the consumer supplies the definition (ECMA-376 Part 1 s17.7.4, "latent"
#: styles). Word writes ``<w:rStyle w:val="FootnoteReference"/>`` into
#: ``footnotes.xml`` of a document whose ``styles.xml`` never mentions it
#: and opens it without complaint -- so treating that as a dangling
#: reference was a false positive, and it fired on the input side of the
#: sample corpus before any scrub touched the file.
#:
#: Ids, not names: a latent style's id is its name with the spaces and
#: punctuation removed, which is the spelling a ``w:val`` carries. Matching
#: is case-insensitive because the id is a string comparison in Word, and
#: third-party writers vary the casing.
BUILT_IN_STYLE_IDS: FrozenSet[str] = frozenset(name.lower() for name in (
    "Normal", "NormalWeb", "NoSpacing", "Default", "DefaultParagraphFont",
    "Heading1", "Heading2", "Heading3", "Heading4", "Heading5",
    "Heading6", "Heading7", "Heading8", "Heading9",
    "Title", "TitleChar", "Subtitle", "SubtitleChar",
    "Quote", "QuoteChar", "IntenseQuote", "IntenseQuoteChar",
    "Emphasis", "IntenseEmphasis", "Strong", "SubtleEmphasis",
    "SubtleReference", "IntenseReference", "BookTitle",
    "Hyperlink", "FollowedHyperlink", "UnresolvedMention",
    "Header", "HeaderChar", "Footer", "FooterChar",
    "PageNumber", "LineNumber",
    "FootnoteText", "FootnoteTextChar", "FootnoteReference",
    "EndnoteText", "EndnoteTextChar", "EndnoteReference",
    "CommentReference", "CommentText", "CommentTextChar",
    "CommentSubject", "CommentSubjectChar",
    "BalloonText", "BalloonTextChar", "Revision",
    "Caption", "TableofFigures", "TableofAuthorities", "TOAHeading",
    "Index1", "Index2", "Index3", "Index4", "Index5",
    "Index6", "Index7", "Index8", "Index9", "IndexHeading",
    "TOC1", "TOC2", "TOC3", "TOC4", "TOC5",
    "TOC6", "TOC7", "TOC8", "TOC9", "TOCHeading",
    "ListParagraph", "ListParagraphChar",
    "List", "List2", "List3", "List4", "List5",
    "ListBullet", "ListBullet2", "ListBullet3", "ListBullet4", "ListBullet5",
    "ListNumber", "ListNumber2", "ListNumber3", "ListNumber4", "ListNumber5",
    "ListContinue", "ListContinue2", "ListContinue3", "ListContinue4",
    "ListContinue5",
    "BodyText", "BodyTextChar", "BodyText2", "BodyText3",
    "BodyTextFirstIndent", "BodyTextFirstIndent2",
    "BodyTextIndent", "BodyTextIndent2", "BodyTextIndent3",
    "BlockText", "PlainText", "PlainTextChar",
    "NoList", "NormalIndent", "NoteHeading", "Closing", "Signature",
    "Date", "Salutation", "Subtitle2",
    "MessageHeader", "EnvelopeAddress", "EnvelopeReturn",
    "MacroText", "DocumentMap", "HTMLPreformatted",
    "HTMLAddress", "HTMLCite", "HTMLCode", "HTMLDefinition",
    "HTMLKeyboard", "HTMLSample", "HTMLTypewriter", "HTMLVariable",
    "TableNormal", "TableGrid", "TableGridLight", "NoSpacingChar",
    "PlaceholderText", "Bibliography",
    "MacroTextChar", "HTMLPreformattedChar", "PlainTableStyle",
))


def _style_ids(pkg: OpcPackage) -> Optional[Set[str]]:
    """Every style id ``word/styles.xml`` defines, plus the latent ones it
    declares by name in ``w:latentStyles/w:lsdException``."""
    root = pkg.xml_of("word/styles.xml")
    if root is None:
        return None
    defined = {
        element.get(f"{{{_W}}}styleId")
        for element in root.iter(f"{{{_W}}}style")
        if element.get(f"{{{_W}}}styleId")
    }
    for exception in root.iter(f"{{{_W}}}lsdException"):
        name = exception.get(f"{{{_W}}}name")
        if name:
            defined.add(name.replace(" ", ""))
    return defined


#: Elements whose ``w:val`` names a style id. The last two are
#: ``word/numbering.xml``'s link from an ``w:abstractNum`` to the list
#: style that owns it; a dangling one is the same defect as a dangling
#: ``w:pStyle`` and Word repairs the document over it.
STYLE_REFERENCE_TAGS = ("pStyle", "rStyle", "tblStyle", "numStyleLink", "styleLink")


def _check_style_refs(root, part_name, style_ids: Set[str], result: IntegrityResult) -> None:
    known = {value.lower() for value in style_ids if value}
    for tag in STYLE_REFERENCE_TAGS:
        for element in root.iter(f"{{{_W}}}{tag}"):
            value = element.get(f"{{{_W}}}val")
            if not value:
                continue
            lowered = value.lower()
            if lowered in known or lowered in BUILT_IN_STYLE_IDS:
                continue
            result.add("STYLE_REF_DANGLING", part_name, f"w:{tag} {value}")


def _num_ids(pkg: OpcPackage) -> Optional[Set[str]]:
    root = pkg.xml_of("word/numbering.xml")
    if root is None:
        return None
    return {
        element.get(f"{{{_W}}}numId")
        for element in root.iter(f"{{{_W}}}num")
        if element.get(f"{{{_W}}}numId")
    }


def _check_num_refs(root, part_name, num_ids: Set[str], result: IntegrityResult) -> None:
    for num_pr in root.iter(f"{{{_W}}}numPr"):
        element = num_pr.find(f"{{{_W}}}numId")
        if element is None:
            continue
        value = element.get(f"{{{_W}}}val")
        # 0 means "no numbering" and never names a definition.
        if value and value != "0" and value not in num_ids:
            result.add("NUMID_DANGLING", part_name, f"w:numId {value}")


def _check_sectpr_position(body, result: IntegrityResult) -> None:
    """A body-level ``w:sectPr`` must be the body's last child."""
    if body is None:
        return
    children = list(body)
    for index, child in enumerate(children):
        if child.tag == f"{{{_W}}}sectPr" and index != len(children) - 1:
            result.add(
                "SECTPR_NOT_LAST",
                "word/document.xml",
                f"body-level w:sectPr at position {index} of {len(children)}",
            )


def _check_nested_packages(pkg: OpcPackage, result: IntegrityResult, depth: int) -> None:
    """Recurse into embedded Office packages, depth- and size-bounded."""
    if depth >= _nested_max_depth():
        return
    budget = _nested_max_bytes()
    for part in pkg.parts.values():
        if part_names.extension_of(part.name) not in _NESTED_EXTENSIONS:
            continue
        if part.size > budget:
            continue
        try:
            nested_bytes = part.read()
            with OpcPackage.from_bytes(nested_bytes, source=part.name) as nested:
                nested_result = _validate_open_package(nested, depth=depth + 1)
        except Exception as exc:
            result.add("NESTED_PACKAGE_INVALID", part.name, str(exc))
            continue
        for issue in nested_result.errors:
            result.add(
                "NESTED_PACKAGE_INVALID",
                part.name,
                f"{issue.code} in {issue.part or '(package)'}",
            )


def _validate_open_package(pkg: OpcPackage, *, depth: int = 0) -> IntegrityResult:
    result = IntegrityResult()
    result.checked = [
        "content_types", "relationships", "part_xml", "story_references", "nested_packages",
    ]
    for name in sorted(set(pkg.duplicate_entry_names)):
        result.add("DUPLICATE_ENTRY", name, "the same part name appears more than once in the ZIP")
    with pkg.pinned_parts(pkg.memoizable_parts()):
        _check_content_types(pkg, result)
        _check_relationships(pkg, result)
        _check_part_xml(pkg, result)
        _check_story_references(pkg, result)
        _check_nested_packages(pkg, result, depth)
        # N3: every part refused as too large to parse is a distinct
        # WARNING, not silently absorbed into XML_MALFORMED/BODY_MISSING --
        # a valid-but-oversized document.xml must not fail the fail-closed
        # gate (``OUTPUT_PACKAGE_INVALID``) that ``run_redaction`` raises
        # for a *new* error.
        for name in sorted(set(pkg.oversized_xml_parts)):
            result.add(
                "XML_PART_TOO_LARGE",
                name,
                "exceeds the XML parse size limit and was not validated",
            )
    return result


def validate_package(
    path: str, *, baseline: Optional[IntegrityResult] = None
) -> IntegrityResult:
    """Validate the OPC package at ``path``.

    ``baseline`` is accepted (and ignored for the checks themselves) so that
    every caller writes the same call; use
    :meth:`IntegrityResult.new_errors` / :meth:`IntegrityResult.as_inventory_dict`
    with the baseline to decide what is actually new.
    """
    del baseline  # see the docstring: comparison is the caller's decision
    try:
        pkg = OpcPackage.open(path)
    except (zipfile.BadZipFile, OSError, RuntimeError) as exc:
        result = IntegrityResult(checked=["zip"])
        result.add("ZIP_UNREADABLE", None, str(exc))
        return result
    try:
        return _validate_open_package(pkg)
    finally:
        pkg.close()
