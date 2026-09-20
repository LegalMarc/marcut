"""Tracked-revision and comment authorship: who edited this, and when.

``clean_track_changes`` removes revisions outright. This probe covers what
is left when it does not -- a document deliberately shared *with* its
tracked changes, or with its comments -- where every ``w:ins``/``w:del``/
``w:*Change`` still carries ``w:author``, ``w:initials`` and ``w:date``, and
the comments family still carries ``w16cex:dateUtc`` and a
``w16cid:durableId`` that correlates the same comment across every copy of
the document (F9, ``docs/plans/2026-09-10-metadata-inventory-v2.md``).

``anonymize_revision_authors`` rewrites all of that in place: authors become
``Author``, initials ``A``, dates are dropped, and durable ids are renumbered
through one map shared across ``comments.xml``, ``commentsExtended.xml``,
``commentsExtensible.xml`` and ``commentsIds.xml`` -- renumbering one part
alone would break Word's cross-part joins.

One author is exempt: Marcut's own redaction author
(``ScrubContext.state["revisions.preserve_authors"]``, threaded from
``DocxMap.author_name``). Its ``w:ins``/``w:del`` marks are the redaction's
audit trail, and anonymizing them would make a redaction indistinguishable
from the document author's own edits in Word's review pane.

Scrub is a real stream-phase ``apply`` on the raw ZIP entry, not a delegate:
the surviving revisions live in every story part, and the object-graph
hardener has no pass over them.
"""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

from ..xml_utils import _safe_fromstring
from ._util import NS
from .base import (
    Action,
    Category,
    InspectContext,
    LocatorKind,
    ProbeFinding,
    ProbeSpec,
    Scope,
    Severity,
)

_W = NS["w"]
_W15 = NS["w15"]
_W16CEX = "http://schemas.microsoft.com/office/word/2018/wordml/cex"
_W16CID = "http://schemas.microsoft.com/office/word/2016/wordml/cid"

#: ``word/people.xml``'s ``w15:person``/``w15:presenceInfo`` -- a second
#: author identity surface `_AUTHORED_QNAMES` (all ``w:`` namespace) never
#: covered (F2, docs/design/metadata_inventory_v2.md). ``w15:presenceInfo``
#: carries an AAD ``w15:userId``, a real cross-document identity, not just a
#: display name -- it is removed outright rather than anonymized in place.
_W15_PERSON_QNAME = f"{{{_W15}}}person"
_W15_PRESENCE_QNAME = f"{{{_W15}}}presenceInfo"
_W15_AUTHOR_ATTR = f"{{{_W15}}}author"

#: The anonymized author/initials Word shows for a stripped revision.
ANONYMOUS_AUTHOR = "Author"
ANONYMOUS_INITIALS = "A"

#: Every ``w:`` element that carries revision authorship. Includes the
#: table-cell and numbering revisions the pre-P2 code never touched (F9).
AUTHORED_REVISION_TAGS: Tuple[str, ...] = (
    "ins", "del", "moveFrom", "moveTo",
    "rPrChange", "pPrChange", "sectPrChange", "tblPrChange", "tblGridChange",
    "tcPrChange", "trPrChange", "tblPrExChange",
    "cellIns", "cellDel", "cellMerge", "numberingChange",
    "customXmlInsRangeStart", "customXmlDelRangeStart",
    "customXmlMoveFromRangeStart", "customXmlMoveToRangeStart",
    "moveFromRangeStart", "moveToRangeStart",
    "comment",
)
_AUTHORED_QNAMES = frozenset(f"{{{_W}}}{tag}" for tag in AUTHORED_REVISION_TAGS)

#: Parts whose entries the stream-phase ``apply`` rewrites.

def _is_revision_bearing(name: str) -> bool:
    lowered = name.lower()
    if not lowered.endswith(".xml") or not lowered.startswith("word/"):
        return False
    tail = lowered[len("word/"):]
    return (
        tail in ("document.xml", "footnotes.xml", "endnotes.xml", "people.xml")
        or tail.startswith(("header", "footer", "comments"))
        or lowered.startswith("word/glossary/")
    )


# -- inspect --------------------------------------------------------------


def _revision_authorship_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    """Authors, initials and dates per revision-bearing part.

    Deliberately reports *attributes*, where ``story.track_changes`` reports
    *revisions*: the two probes share a surface but not an observation, and
    identities are left to ``story.track_changes`` so the same author is not
    collected twice.
    """
    findings: List[ProbeFinding] = []
    for part in sorted(pkg.parts.values(), key=lambda p: p.name):
        if not _is_revision_bearing(part.name):
            continue
        root = pkg.xml_of(part.name)
        if root is None:
            continue
        authors: List[str] = []
        initials: List[str] = []
        dates: List[str] = []
        total = 0
        for element in root.iter():
            if element.tag not in _AUTHORED_QNAMES:
                continue
            author = element.get(f"{{{_W}}}author")
            initial = element.get(f"{{{_W}}}initials")
            date = element.get(f"{{{_W}}}date")
            if not (author or initial or date):
                continue
            total += 1
            if author:
                authors.append(author)
            if initial:
                initials.append(initial)
            if date:
                dates.append(date)
        if not total:
            continue
        findings.append(ProbeFinding(
            part=part.name,
            locator_kind=LocatorKind.ATTRIBUTE,
            locator_value="@w:author | @w:initials | @w:date",
            before={
                "authors": sorted(set(authors)),
                "initials": sorted(set(initials)),
                "dated_elements": len(dates),
            },
            count=total,
            samples=ctx.sample(sorted(set(authors))),
            evidence=[f"{total} authored revision/comment element(s)"],
        ))
    findings.extend(_comments_family_inspect(pkg, ctx))
    return findings


def _comments_family_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    """``w16cid:durableId`` and ``w16cex:dateUtc`` across the comments family."""
    findings: List[ProbeFinding] = []
    for name in ("word/commentsExtensible.xml", "word/commentsIds.xml"):
        root = pkg.xml_of(name)
        if root is None:
            continue
        durable_ids: List[str] = []
        dates_utc: List[str] = []
        for element in root.iter():
            for attribute, sink in (
                (f"{{{_W16CID}}}durableId", durable_ids),
                (f"{{{_W16CEX}}}durableId", durable_ids),
                (f"{{{_W16CEX}}}dateUtc", dates_utc),
            ):
                value = element.get(attribute)
                if value:
                    sink.append(value)
        if not durable_ids and not dates_utc:
            continue
        findings.append(ProbeFinding(
            part=name,
            locator_kind=LocatorKind.ATTRIBUTE,
            locator_value="@w16cid:durableId | @w16cex:dateUtc",
            before={"durable_ids": len(durable_ids), "dates_utc": sorted(set(dates_utc))},
            count=len(durable_ids) + len(dates_utc),
            samples=ctx.sample(sorted(set(dates_utc))),
            timeline_values=[("comment", value) for value in sorted(set(dates_utc))[: ctx.max_samples]],
            correlation_values=[
                ("comment_durable_id", value) for value in sorted(set(durable_ids))
            ],
        ))
    return findings


# -- scrub ----------------------------------------------------------------


def _next_durable_id(state: Dict[str, Any], original: str) -> str:
    """Deterministic replacement for one ``durableId``.

    Sequential in first-encounter order and shared through the scrub
    context's state, so ``commentsIds`` and ``commentsExtensible`` agree
    however the ZIP happens to order them. A content-derived id (a hash of
    the original) would be consistent too, but it would also still be a
    correlation identifier -- exactly what this removes.
    """
    mapping: Dict[str, str] = state.setdefault("revisions.durable_ids", {})
    if original not in mapping:
        mapping[original] = f"{len(mapping) + 1:08X}"
    return mapping[original]


def _anonymize_person_element(element, state: Dict[str, Any]) -> bool:
    """Anonymize one ``word/people.xml`` ``w15:person`` entry in place.

    Keeps the author->person join consistent with the ``w:author`` rewrite
    above: the same exempted (Marcut) author name is left completely
    untouched here too, and every other author becomes the same
    ``ANONYMOUS_AUTHOR`` literal every revision/comment element gets --
    there is no per-person mapping to keep in sync since the replacement is
    a single fixed string.
    """
    preserved = state.get("revisions.preserve_authors") or frozenset()
    if element.get(_W15_AUTHOR_ATTR) in preserved:
        return False
    changed = False
    if element.get(_W15_AUTHOR_ATTR) not in (None, ANONYMOUS_AUTHOR):
        element.set(_W15_AUTHOR_ATTR, ANONYMOUS_AUTHOR)
        changed = True
    # w15:presenceInfo carries an AAD w15:userId -- a real identity, not a
    # display name -- so it is dropped outright rather than anonymized.
    for presence in list(element.findall(_W15_PRESENCE_QNAME)):
        element.remove(presence)
        changed = True
    return changed


def _anonymize_element(element, state: Dict[str, Any]) -> bool:
    changed = False
    if element.tag in _AUTHORED_QNAMES:
        preserved = state.get("revisions.preserve_authors") or frozenset()
        if element.get(f"{{{_W}}}author") in preserved:
            return False
        for attribute, replacement in (
            (f"{{{_W}}}author", ANONYMOUS_AUTHOR),
            (f"{{{_W}}}initials", ANONYMOUS_INITIALS),
        ):
            if element.get(attribute) not in (None, replacement):
                element.set(attribute, replacement)
                changed = True
        for attribute in (f"{{{_W}}}date", f"{{{_W16CEX}}}dateUtc"):
            if attribute in element.attrib:
                del element.attrib[attribute]
                changed = True
    elif element.tag == _W15_PERSON_QNAME:
        changed = _anonymize_person_element(element, state)
    else:
        # dateUtc also appears on commentsExtensible entries, which are not
        # themselves authored elements.
        if f"{{{_W16CEX}}}dateUtc" in element.attrib:
            del element.attrib[f"{{{_W16CEX}}}dateUtc"]
            changed = True
    for attribute in (f"{{{_W16CID}}}durableId", f"{{{_W16CEX}}}durableId"):
        original = element.get(attribute)
        if original:
            replacement = _next_durable_id(state, original)
            if replacement != original:
                element.set(attribute, replacement)
                changed = True
    return changed


def anonymize_revision_authors_bytes(data: bytes, state: Dict[str, Any]) -> Tuple[bytes, bool]:
    """Anonymize one part's bytes. Returns ``(bytes, changed)``.

    Unparseable bytes come back untouched: a part this cannot read is a part
    it must not rewrite.
    """
    from lxml import etree

    try:
        root = _safe_fromstring(data)
    except Exception:
        return data, False
    changed = False
    for element in root.iter():
        if not isinstance(element.tag, str):
            continue
        changed = _anonymize_element(element, state) or changed
    if not changed:
        return data, False
    return etree.tostring(root, encoding="UTF-8", xml_declaration=True), True


class RevisionAuthorshipProbe:
    """Inspect + stream-phase scrub for revision/comment authorship."""

    id = "revisions.authorship"

    def __init__(self) -> None:
        self.spec = ProbeSpec(
            id=self.id,
            surface="Tracked-change and comment author, initials, date and durable id",
            category=Category.IDENTITY,
            default_severity=Severity.HIGH,
            settings=("anonymize_revision_authors",),
            scope=Scope.ZIP_STREAM,
            glossary_key="Revision Authors",
            parts=("word/document.xml", "word/comments*.xml"),
            scanned_by_redaction=False,
            explanation=(
                "Revisions and comments that survive a scrub still name their author "
                "and the minute they were made."
            ),
        )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        try:
            return _revision_authorship_inspect(pkg, ctx)
        except Exception as exc:  # pragma: no cover - defensive, mirrors FunctionProbe
            ctx.warn(
                "PROBE_INSPECT_FAILED",
                f"Metadata probe '{self.id}' could not inspect this document.",
                str(exc),
            )
            return []

    def apply(self, editor, settings, plan, ctx) -> bool:
        del plan
        if not getattr(settings, "anonymize_revision_authors", False):
            return False
        if not _is_revision_bearing(editor.name):
            return False
        data, changed = anonymize_revision_authors_bytes(editor.data, ctx.state)
        if not changed:
            return False
        editor.data = data
        ctx.record(
            self.id,
            Action.ANONYMIZED,
            part=editor.name,
            detail="revision/comment author, initials, date and durable id",
            locator_value="@w:author | @w:initials | @w:date",
        )
        return True


def build_probes() -> List[Any]:
    return [RevisionAuthorshipProbe()]


__all__ = [
    "ANONYMOUS_AUTHOR",
    "ANONYMOUS_INITIALS",
    "AUTHORED_REVISION_TAGS",
    "RevisionAuthorshipProbe",
    "anonymize_revision_authors_bytes",
    "build_probes",
]
