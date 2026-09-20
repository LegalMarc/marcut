"""The rsid session map (P7).

Word stamps a *revision save id* (rsid) on every paragraph, run and table
row it touches during one editing session, and lists every rsid it has ever
used in ``word/settings.xml``. The list is append-only, so a document that
has been edited twenty times carries twenty ids -- and because the ids are
per-session rather than per-author, they reconstruct *when the text was
written* far more precisely than any timestamp in the package: which
paragraphs arrived together, which sentence was inserted into an otherwise
untouched page, which block was pasted from somewhere else.

This module turns that into a :class:`~marcut.inventory_schema.SessionMap`:
an ordered list of sessions with their character/paragraph coverage, a
run-length-encoded paragraph strip the explorer paints, one excerpt per
session, and the tracked-change ids and authors that fall inside each. It
is inspect-only -- ``clean_rsids`` is what removes the ids, and
``settings.rsids`` is the probe that owns that scrub.

Ordering is a **heuristic** and is labeled as one: ``w:rsidRoot`` first,
then the ``w:rsids`` children in file order. Word writes them in creation
order in practice, but nothing in the format guarantees it, so a reader is
told which rule produced the order (``SessionOrdering``).

Cost is O(paragraphs + runs) over the story parts, bounded by the package's
own XML parse budget -- no part is read that ``pkg.xml_of`` would refuse.
"""

from __future__ import annotations

import weakref
from typing import Any, Dict, List, Optional, Tuple

from ...inventory_schema import (
    Session,
    SessionMap,
    SessionOrdering,
    SessionSample,
)
from ._util import NS, SETTINGS_PART, local_name, part_xml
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

__all__ = ["PROBE_ID", "build_probes", "build_session_map"]

_W = NS["w"]

PROBE_ID = "sessions.rsid_map"

#: ``w:p`` attributes that name a session.
_PARA_RSID_ATTRS = ("rsidR", "rsidRDefault", "rsidRPr", "rsidDel", "rsidP")
#: Elements outside the paragraph/run pair that still carry a session id.
#: A table row and a section break each belong to the session that created
#: them, and neither owns any paragraph of its own -- they show up as
#: sessions with ``paragraph_count == 0``.
_STRUCTURAL_RSID_ATTRS = {
    "tr": ("rsidR", "rsidTr", "rsidRPr", "rsidDel"),
    "sectPr": ("rsidR", "rsidRPr", "rsidDel", "rsidSect"),
}
#: Tracked-change wrappers whose id/author/date join onto a session.
_CHANGE_TAGS = ("ins", "del", "moveTo", "moveFrom")
#: Elements whose text counts toward a run's character total.
_TEXT_TAGS = ("t", "delText", "instrText", "delInstrText")

#: Cap on ``Session.paragraph_refs`` (the strip carries the full coverage;
#: the ref list is only for jumping to a handful of examples).
MAX_PARAGRAPH_REFS = 200

#: Per-package memo so the probe's ``inspect`` and ``build_inventory`` share
#: one walk of the story parts rather than doing it twice.
_CACHE: "weakref.WeakKeyDictionary[Any, Optional[SessionMap]]" = weakref.WeakKeyDictionary()


def _qn(local: str) -> str:
    return f"{{{_W}}}{local}"


def _normalize(value: Optional[str]) -> Optional[str]:
    value = (value or "").strip()
    return value.upper() if value else None


class _SessionAccumulator:
    """Per-rsid statistics, keyed by the normalized id."""

    def __init__(self) -> None:
        self.rsid = ""
        self.char_count = 0
        self.deleted_char_count = 0
        self.paragraph_count = 0
        self.run_count = 0
        self.rpr_change_count = 0
        self.paragraph_refs: List[int] = []
        self.paragraph_refs_truncated = False
        self.change_refs: List[str] = []
        self.authors: List[str] = []
        self.date_hint: Optional[str] = None

    def add_paragraph(self, index: int) -> None:
        self.paragraph_count += 1
        if len(self.paragraph_refs) < MAX_PARAGRAPH_REFS:
            self.paragraph_refs.append(index)
        else:
            self.paragraph_refs_truncated = True

    def add_change(self, ref: str, author: Optional[str], date: Optional[str]) -> None:
        if ref and ref not in self.change_refs:
            self.change_refs.append(ref)
        if author and author not in self.authors:
            self.authors.append(author)
        if date and (self.date_hint is None or date < self.date_hint):
            self.date_hint = date


def _settings_rsids(pkg) -> Tuple[Optional[str], List[str]]:
    """``(rsidRoot, listed rsids in file order)`` from ``word/settings.xml``."""
    root = part_xml(pkg, SETTINGS_PART)
    if root is None:
        return None, []
    element = root.find(_qn("rsids"))
    if element is None:
        return None, []
    root_rsid: Optional[str] = None
    listed: List[str] = []
    for child in element:
        value = _normalize(child.get(_qn("val")))
        if not value:
            continue
        if local_name(child.tag) == "rsidRoot":
            root_rsid = value
        if value not in listed:
            listed.append(value)
    return root_rsid, listed


def _nearest_ancestor(element, local: str):
    """The closest enclosing element with this local name, or ``None``.

    F4: a text box nests a whole paragraph (and its runs) *inside* a run
    of the paragraph that hosts it, so ``iter()`` from either one reaches
    the other's content. Every count here is therefore attributed to the
    nearest owner rather than to every ancestor, or a document with text
    boxes reports each nested character and run once per level.
    """
    parent = element.getparent()
    while parent is not None:
        if local_name(parent.tag) == local:
            return parent
        parent = parent.getparent()
    return None


def _own_runs(paragraph) -> List[Any]:
    """The runs this paragraph owns, excluding any nested paragraph's."""
    return [
        run for run in paragraph.iter(_qn("r"))
        if _nearest_ancestor(run, "p") is paragraph
    ]


def _run_chars(run) -> int:
    total = 0
    for element in run.iter():
        if local_name(element.tag) in _TEXT_TAGS and _nearest_ancestor(element, "r") is run:
            total += len(element.text or "")
    return total


def _paragraph_text(paragraph, limit: int) -> str:
    pieces: List[str] = []
    length = 0
    for element in paragraph.iter():
        if local_name(element.tag) != "t":
            continue
        if _nearest_ancestor(element, "p") is not paragraph:
            continue
        text = element.text or ""
        if not text:
            continue
        pieces.append(text)
        length += len(text)
        if limit and length >= limit:
            break
    excerpt = "".join(pieces).strip()
    return excerpt[:limit] if limit else excerpt


class _Walker:
    """One pass over the story parts, accumulating per-rsid statistics."""

    def __init__(self, ctx: InspectContext):
        self.ctx = ctx
        self.stats: Dict[str, _SessionAccumulator] = {}
        self.encounter_order: List[str] = []
        self.paragraph_owners: List[Optional[str]] = []
        self.paragraph_parts: List[List[Any]] = []
        #: ``rsid -> (paragraph index, excerpt)`` for the first paragraph a
        #: session owns.
        self.first_paragraph: Dict[str, Tuple[int, str]] = {}

    def stat(self, rsid: str) -> _SessionAccumulator:
        existing = self.stats.get(rsid)
        if existing is None:
            existing = _SessionAccumulator()
            existing.rsid = rsid
            self.stats[rsid] = existing
            self.encounter_order.append(rsid)
        return existing

    def touch(self, rsid: Optional[str]) -> None:
        """Register a session id seen somewhere that carries no text."""
        if rsid:
            self.stat(rsid)

    # -- the walk ---------------------------------------------------------

    def walk(self, pkg) -> None:
        for part in pkg.story_parts():
            root = pkg.xml_of(part.name)
            if root is None:
                continue
            first_index = len(self.paragraph_owners)
            for element in root.iter():
                tag = local_name(element.tag)
                if tag == "p":
                    self._paragraph(element)
                elif tag in _STRUCTURAL_RSID_ATTRS:
                    for attr in _STRUCTURAL_RSID_ATTRS[tag]:
                        self.touch(_normalize(element.get(_qn(attr))))
                elif tag in _CHANGE_TAGS:
                    self._change(element, tag)
            count = len(self.paragraph_owners) - first_index
            if count:
                self.paragraph_parts.append([part.name, first_index, count])

    def _paragraph(self, paragraph) -> None:
        index = len(self.paragraph_owners)
        attrs = {
            name: _normalize(paragraph.get(_qn(name))) for name in _PARA_RSID_ATTRS
        }
        default = attrs["rsidRDefault"]
        owner = attrs["rsidR"] or default
        for value in attrs.values():
            self.touch(value)
        self.paragraph_owners.append(owner)
        if owner:
            stat = self.stat(owner)
            stat.add_paragraph(index)
            if owner not in self.first_paragraph:
                self.first_paragraph[owner] = (
                    index, _paragraph_text(paragraph, self.ctx.max_excerpt_chars)
                )
        for run in _own_runs(paragraph):
            self._run(run, default)

    def _run(self, run, default: Optional[str]) -> None:
        rsid = _normalize(run.get(_qn("rsidR"))) or default
        del_rsid = _normalize(run.get(_qn("rsidDel")))
        rpr_rsid = _normalize(run.get(_qn("rsidRPr")))
        chars = _run_chars(run)
        if rsid:
            stat = self.stat(rsid)
            stat.run_count += 1
            if not del_rsid:
                stat.char_count += chars
        if del_rsid:
            self.stat(del_rsid).deleted_char_count += chars
        if rpr_rsid:
            self.stat(rpr_rsid).rpr_change_count += 1

    def _change(self, element, tag: str) -> None:
        """Join one ``w:ins``/``w:del``/``w:moveTo``/``w:moveFrom`` to the
        sessions its runs belong to. The wrapper itself carries no rsid;
        the runs inside it do."""
        change_id = (element.get(_qn("id")) or "").strip()
        author = (element.get(_qn("author")) or "").strip() or None
        date = (element.get(_qn("date")) or "").strip() or None
        ref = f"{tag}:{change_id}" if change_id else tag
        targets: List[str] = []
        for run in element.iter(_qn("r")):
            for attr in ("rsidR", "rsidDel"):
                value = _normalize(run.get(_qn(attr)))
                if value and value not in targets:
                    targets.append(value)
        if not targets:
            parent = element.getparent()
            while parent is not None and local_name(parent.tag) != "p":
                parent = parent.getparent()
            if parent is not None:
                value = (
                    _normalize(parent.get(_qn("rsidR")))
                    or _normalize(parent.get(_qn("rsidRDefault")))
                )
                if value:
                    targets.append(value)
        for rsid in targets:
            self.stat(rsid).add_change(ref, author, date)


def _run_length_encode(indices: List[int]) -> List[List[int]]:
    rle: List[List[int]] = []
    for value in indices:
        if rle and rle[-1][0] == value:
            rle[-1][1] += 1
        else:
            rle.append([value, 1])
    return rle


def build_session_map(pkg, ctx: InspectContext) -> Optional[SessionMap]:
    """The session map for one package, or ``None`` when it carries no rsids.

    Memoized per package instance so the probe and ``build_inventory`` share
    one walk.
    """
    try:
        cached = _CACHE[pkg]
    except (KeyError, TypeError):
        pass
    else:
        return cached
    result = _build_session_map(pkg, ctx)
    try:
        _CACHE[pkg] = result
    except TypeError:  # pragma: no cover - OpcPackage is weak-referenceable
        pass
    return result


def _build_session_map(pkg, ctx: InspectContext) -> Optional[SessionMap]:
    root_rsid, listed = _settings_rsids(pkg)
    walker = _Walker(ctx)
    walker.walk(pkg)

    if not listed and not walker.stats:
        return None

    # Order: rsidRoot, then the settings list in file order, then anything
    # the document uses that settings never listed, in encounter order.
    ordered: List[str] = []
    for value in ([root_rsid] if root_rsid else []) + listed:
        if value and value not in ordered:
            ordered.append(value)
    unlisted = [rsid for rsid in walker.encounter_order if rsid not in ordered]
    ordered.extend(unlisted)

    ordering = (
        SessionOrdering.SETTINGS_RSIDS_ORDER_HEURISTIC if listed
        else SessionOrdering.DOCUMENT_ORDER
    )

    index_of = {rsid: i for i, rsid in enumerate(ordered)}
    truncated = False
    sessions: List[Session] = []
    for index, rsid in enumerate(ordered):
        stat = walker.stats.get(rsid) or _SessionAccumulator()
        truncated = truncated or stat.paragraph_refs_truncated
        sessions.append(Session(
            index=index,
            rsid=rsid,
            is_root=(rsid == root_rsid),
            listed_in_settings=rsid in listed,
            char_count=stat.char_count,
            deleted_char_count=stat.deleted_char_count,
            paragraph_count=stat.paragraph_count,
            run_count=stat.run_count,
            rpr_change_count=stat.rpr_change_count,
            paragraph_refs=list(stat.paragraph_refs),
            change_refs=list(stat.change_refs),
            authors=list(stat.authors),
            date_hint=stat.date_hint,
        ))

    rle = _run_length_encode([
        index_of.get(owner, -1) if owner else -1 for owner in walker.paragraph_owners
    ])

    # One sample per session, in session order, capped in total.
    max_samples = max(0, ctx.max_samples)
    samples: List[SessionSample] = []
    for rsid in ordered:
        if len(samples) >= max_samples:
            truncated = True
            break
        first = walker.first_paragraph.get(rsid)
        if first is None:
            continue
        paragraph_index, excerpt = first
        samples.append(SessionSample(
            paragraph_index=paragraph_index,
            session_index=index_of[rsid],
            excerpt=excerpt,
        ))

    return SessionMap(
        ordering=ordering,
        rsid_root=root_rsid,
        sessions=sessions,
        paragraph_sessions_rle=rle,
        paragraph_parts=walker.paragraph_parts,
        unlisted_rsids=unlisted,
        samples=samples,
        truncated=truncated,
    )


def _sessions_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    session_map = build_session_map(pkg, ctx)
    if session_map is None or not session_map.sessions:
        return []
    sessions = session_map.sessions
    paragraphs = sum(length for _index, length in session_map.paragraph_sessions_rle)
    evidence = [
        f"ordering={session_map.ordering.value}",
        f"sessions={len(sessions)}",
        f"paragraphs={paragraphs}",
    ]
    if session_map.rsid_root:
        evidence.append(f"rsidRoot={session_map.rsid_root}")
    if session_map.unlisted_rsids:
        evidence.append(f"unlisted={len(session_map.unlisted_rsids)}")
    timeline_values = [
        ("session", session.date_hint)
        for session in sessions if session.date_hint
    ]
    return [ProbeFinding(
        part=SETTINGS_PART,
        locator_kind=LocatorKind.XPATH,
        locator_value="w:settings/w:rsids (session map)",
        before=len(sessions),
        count=len(sessions),
        samples=ctx.sample([session.rsid for session in sessions]),
        evidence=evidence,
        timeline_values=timeline_values,
        explanation=(
            f"This document was edited in {len(sessions)} distinguishable "
            "editing sessions; the revision-save ids reconstruct which "
            "paragraphs were written together."
        ),
    )]


def build_probes() -> List[FunctionProbe]:
    return [FunctionProbe(
        ProbeSpec(
            id=PROBE_ID,
            surface="rsid editing sessions",
            category=Category.CORRELATION_IDS,
            default_severity=Severity.HIGH,
            settings=("clean_rsids",),
            # Report-only: ``settings.rsids`` owns the scrub for this
            # setting; this probe only describes what the ids reveal.
            scope=Scope.REPORT_ONLY,
            glossary_key="RSIDs",
            parts=(SETTINGS_PART,),
        ),
        _sessions_inspect,
    )]
