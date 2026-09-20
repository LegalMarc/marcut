"""Probe protocol and the shared vocabulary every probe speaks.

A *probe* owns one metadata surface for both directions: ``inspect`` says
what is there, ``plan``/``apply`` (or a delegate on ``MetadataHardener``)
says what to do about it. One probe per surface is what makes the inventory
and the scrub impossible to drift apart -- the parity test in
``tests/test_probe_registry.py`` enforces that every setting has a probe and
every probe with a setting has scrub code.

The enums a probe uses (``Category``, ``Severity``, ``Action``, ``Scope``,
``LocatorKind``) are re-exported from :mod:`marcut.inventory_schema` rather
than redefined, so a probe and the JSON contract can never disagree about
what a severity is.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Protocol, Sequence, Tuple

from ...inventory_schema import (  # noqa: F401  (re-exported vocabulary)
    Action,
    Category,
    LocatorKind,
    Scope,
    Severity,
)
from ..settings import MetadataCleaningSettings

__all__ = [
    "Action",
    "Category",
    "InspectContext",
    "LocatorKind",
    "PartEditor",
    "Probe",
    "ProbeFinding",
    "ProbeSpec",
    "RemovalPlan",
    "Scope",
    "ScrubAction",
    "ScrubContext",
    "Severity",
]

#: Default cap on per-finding samples; the inventory builder may lower it.
DEFAULT_MAX_SAMPLES = 20


@dataclass(frozen=True)
class ProbeSpec:
    """Static description of one metadata surface.

    ``settings`` names the ``MetadataCleaningSettings`` fields that govern
    this surface (empty for a report-only probe). ``scope`` says where the
    scrub happens, which decides whether the registry expects an ``apply``
    implementation or an entry in ``OBJECT_GRAPH_DELEGATES``.
    """

    id: str
    surface: str
    category: Category
    default_severity: Severity
    settings: Tuple[str, ...] = ()
    scope: Scope = Scope.REPORT_ONLY
    glossary_key: Optional[str] = None
    parts: Tuple[str, ...] = ()
    scanned_by_redaction: bool = False
    explanation: str = ""

    @property
    def setting(self) -> Optional[str]:
        """The single governing setting, when there is exactly one."""
        return self.settings[0] if len(self.settings) == 1 else None


@dataclass
class ProbeFinding:
    """One thing a probe saw. The inventory builder turns these into ``Observation``s."""

    part: Optional[str] = None
    locator_kind: LocatorKind = LocatorKind.ZIP_ENTRY
    locator_value: str = ""
    #: The one ``MetadataCleaningSettings`` field that governs *this*
    #: finding, when its probe owns several (P8-F1). ``ProbeSpec.setting``
    #: is ``None`` for a multi-setting spec, and an observation with no
    #: setting reads as "no setting asked for this" everywhere downstream
    #: -- the legacy report scored ``media.image_metadata`` rows as
    #: ``observed``/``preserved`` under ``maximum`` because of it. A probe
    #: whose spec names exactly one setting leaves this ``None``; the
    #: inventory falls back to ``spec.setting``.
    setting: Optional[str] = None
    before: Any = None
    count: Optional[int] = None
    samples: List[Any] = field(default_factory=list)
    severity: Optional[Severity] = None
    category: Optional[Category] = None
    evidence: List[str] = field(default_factory=list)
    explanation: Optional[str] = None
    identity_values: List[Tuple[str, str]] = field(default_factory=list)
    #: ``(kind, raw_timestamp)`` or ``(kind, raw_timestamp, actor)`` when the
    #: surface names who is responsible for that timestamp (F6, e.g. track
    #: changes and comments); the third element is optional so existing
    #: 2-tuple probes need no change.
    timeline_values: List[Tuple[str, ...]] = field(default_factory=list)
    location_values: List[str] = field(default_factory=list)
    #: ``(kind, value)`` for an identifier that could link this document to
    #: another one -- a document GUID, a list nsid, a comment durableId, a
    #: theme family id, a sensitivity-label or tenant guid, a SharePoint
    #: document/content-type id, a glossary docPart guid, a custom-XML
    #: schema URI. The inventory de-duplicates these by ``(kind, value)``
    #: into ``correlation_ids`` (P7), bounded by
    #: ``MARCUT_INVENTORY_MAX_CORRELATION_IDS``.
    correlation_values: List[Tuple[str, str]] = field(default_factory=list)
    #: ``(label, value)`` naming software this surface identifies -- an
    #: embedding's ``CompObj`` ProgID, a nested package's ``Application`` /
    #: ``AppVersion``. The inventory routes these into
    #: ``software_fingerprint.evidence`` (Q2), where a *nested* document's
    #: producer is as much a fingerprint as the outer document's.
    software_values: List[Tuple[str, str]] = field(default_factory=list)
    #: ``(kind, excerpt, scanned_by_redaction)`` for text that ships in the
    #: output but the redaction pipeline did not scan for PII -- hidden or
    #: deleted text, a field cache, an altChunk, a web-video embed,
    #: SmartArt. The inventory turns these into ``content_leakage``
    #: entries (P5).
    leak_values: List[Tuple[str, str, bool]] = field(default_factory=list)
    #: ``"outer/part!inner/path"`` when this finding came from inside a
    #: nested package (P4). It reaches the inventory as
    #: ``Locator.nested_path``, which the Swift explorer's Package tree
    #: already renders as a nesting level.
    nested_path: Optional[str] = None

    def key(self, probe_id: str) -> Tuple[str, str, str]:
        """Identity used to pair a before-finding with its after-finding."""
        return (probe_id, self.part or "", self.locator_value)


@dataclass
class ScrubAction:
    """A record of scrub work actually performed, appended by hardener/probes."""

    probe_id: str
    action: Action
    part: Optional[str] = None
    detail: str = ""
    locator_value: str = ""

    def key(self) -> Tuple[str, str, str]:
        return (self.probe_id, self.part or "", self.locator_value)


@dataclass
class InspectContext:
    """Everything a probe's ``inspect`` may need beyond the package itself."""

    settings: MetadataCleaningSettings
    warnings: List[Dict[str, Any]] = field(default_factory=list)
    max_samples: int = DEFAULT_MAX_SAMPLES
    max_string_chars: int = 20_000
    #: ``MARCUT_INVENTORY_MAX_EXCERPT_CHARS``: how much of a leaked text a
    #: ``leak_values`` excerpt may carry.
    max_excerpt_chars: int = 2_000

    def warn(self, code: str, message: str, details: str = "") -> None:
        warning: Dict[str, Any] = {"code": code, "message": message}
        if details:
            warning["details"] = details
        self.warnings.append(warning)

    def bounded(self, value: Any) -> Any:
        """Truncate a string value to the report string budget."""
        if isinstance(value, str) and self.max_string_chars and len(value) > self.max_string_chars:
            return value[: self.max_string_chars]
        return value

    def sample(self, values: Sequence[Any]) -> List[Any]:
        return [self.bounded(v) for v in list(values)[: self.max_samples]]


@dataclass
class ScrubContext:
    """State shared across one ``rewrite_docx_zip`` pass."""

    settings: MetadataCleaningSettings
    actions: List[ScrubAction] = field(default_factory=list)
    warnings: List[Dict[str, Any]] = field(default_factory=list)
    state: Dict[str, Any] = field(default_factory=dict)

    def record(
        self,
        probe_id: str,
        action: Action,
        part: Optional[str] = None,
        detail: str = "",
        locator_value: str = "",
    ) -> None:
        self.actions.append(ScrubAction(probe_id, action, part, detail, locator_value))

    def warn(self, code: str, message: str, details: str = "") -> None:
        """Same shape as ``InspectContext.warn`` (P8).

        Stream probes had been appending the dict literal themselves,
        which meant every one of them owned the shape of a warning.
        """
        warning: Dict[str, Any] = {"code": code, "message": message}
        if details:
            warning["details"] = details
        self.warnings.append(warning)


@dataclass
class RemovalPlan:
    """What the plan phase decided before a single part was streamed.

    The plan phase must read only small package-internal XML (``*.rels``,
    ``[Content_Types].xml``, ``word/styles.xml``); never media. That bound is
    what keeps ``tests/test_large_docx_performance.py``'s peak-RSS assertion
    true.
    """

    removed_parts: set = field(default_factory=set)
    #: Parts a probe insists on keeping even though another rule would
    #: remove them. Subtracted from ``removed_parts`` once every probe's
    #: plan has been merged, so the decision does not depend on probe
    #: order. Used by ``clean_custom_properties``' sensitivity-label
    #: retention (R4): the setting deletes ``docProps/custom.xml``, which
    #: would take the document's own classification with it.
    retained_parts: set = field(default_factory=set)
    orphaned_parts: set = field(default_factory=set)
    #: Media parts a recognized-format parser refused, which
    #: ``replace_unparseable_media`` drops rather than ship unscrubbed.
    quarantined_media: set = field(default_factory=set)
    #: ``{story part -> relationship ids}`` pointing at a quarantined part,
    #: resolved in the plan phase from the ``.rels`` parts alone so the
    #: stream phase never has to look a relationship up.
    quarantine_refs: Dict[str, set] = field(default_factory=dict)
    #: ``{referencing part -> relationship ids}`` pointing at an embedding
    #: ``clean_ole_objects`` removed. Resolved in the plan phase like
    #: ``quarantine_refs``, and consumed by the stream phase to prune the
    #: ``c:externalData`` / ``w:object`` that referenced it -- a removed
    #: embedding whose reference survives is a dangling ``r:id``, which
    #: ``validate_package`` fails the run on (``R_REF_DANGLING``).
    removed_object_refs: Dict[str, set] = field(default_factory=dict)
    #: ``{rels part -> relationship ids}`` a probe decided to delete
    #: outright, resolved in the plan phase because the ``.rels`` entry may
    #: be written to the output before the story part that referenced it is
    #: ever streamed. ``story.original_filenames`` uses it for the External
    #: image relationship behind an ``a:blip @r:link``: dropping the
    #: attribute alone kept the address in the package.
    removed_relationship_ids: Dict[str, set] = field(default_factory=dict)
    #: ``{referencing part -> relationship ids}`` pointing at a
    #: header/footer part this scrub removed. Resolved in the plan phase
    #: from the ``.rels`` parts alone, and consumed by
    #: ``container.HeadersFootersProbe`` to drop the matching
    #: ``w:headerReference``/``w:footerReference`` out of every ``w:sectPr``
    #: that carries one -- the body's final section properties, a
    #: paragraph-level ``w:pPr/w:sectPr`` in a multi-section document, and
    #: the glossary document's own sections. A surviving reference is a
    #: dangling ``r:id``, which ``validate_package`` reports as
    #: ``SECTPR_HEADER_REF_DANGLING``.
    removed_header_refs: Dict[str, set] = field(default_factory=dict)
    #: Bookmark names some field, hyperlink or ``REF``/``PAGEREF``
    #: instruction in *any* story part still points at (P5). Resolved once
    #: in the plan phase because the stream phase sees one entry at a time
    #: and a ``_Toc`` bookmark in ``document.xml`` is routinely referenced
    #: from a header.
    referenced_bookmarks: set = field(default_factory=set)
    #: False when a story part was too large to scan for those references,
    #: which makes the bookmark pass conservative (``_Toc*`` is kept) rather
    #: than deleting a bookmark something may still reference.
    bookmark_scan_complete: bool = True
    #: Style ids any surviving story part still references
    #: (``w:pStyle``/``w:rStyle``/``w:tblStyle``), resolved once in the plan
    #: phase because the stream phase sees one entry at a time and a style
    #: defined in ``word/styles.xml`` is routinely used only from a header
    #: (P6, ``clean_style_fingerprint``).
    referenced_style_ids: set = field(default_factory=set)
    #: Font names any surviving part still references (``w:rFonts`` and the
    #: theme's ``a:latin``/``a:ea``/``a:cs``), same reasoning
    #: (``clean_font_fingerprint``).
    referenced_font_names: set = field(default_factory=set)
    #: False when a part was too large to scan for those references, which
    #: makes both pruning passes conservative: nothing is removed rather
    #: than something still in use.
    reference_scan_complete: bool = True
    #: Ids of the comments that survive this scrub, resolved in the plan
    #: phase and keyed by *story scope* -- ``"word"`` from
    #: ``word/comments.xml``, ``"word/glossary"`` from
    #: ``word/glossary/comments.xml`` (empty when the comments parts are
    #: removed outright). The stream phase prunes every
    #: ``w:commentReference``/``w:commentRangeStart``/``w:commentRangeEnd``
    #: whose ``w:id`` is not in its *own* scope's set -- a marker naming a
    #: comment that is gone is a dangling reference, which
    #: ``validate_package`` reports as ``COMMENT_REF_DANGLING``. The two
    #: scopes number their comments independently, so one global set would
    #: let a surviving glossary comment id shield a main-document marker
    #: whose comment is gone (and vice versa).
    surviving_comment_ids: Dict[str, set] = field(default_factory=dict)
    #: False when a comments part could not be read in the plan
    #: phase, which makes the marker pass do nothing rather than delete a
    #: marker whose comment may still exist.
    comment_scan_complete: bool = True
    style_id_map: Dict[str, str] = field(default_factory=dict)
    style_name_map: Dict[str, str] = field(default_factory=dict)
    notes: List[str] = field(default_factory=list)

    @property
    def any_removal(self) -> bool:
        return bool(self.removed_parts)


class PartEditor:
    """One ZIP entry in flight during the stream phase.

    Holds the entry's bytes and lets successive probes transform them. Bytes
    in, bytes out: the editor deliberately does *not* impose a parse-once /
    serialize-once discipline on the legacy chain, because that chain's exact
    sequence of parse/serialize steps is what the committed golden snapshots
    pin.

    Probes that want a parsed tree call :meth:`parse`, which parses the
    current bytes **once** and hands every later caller the same tree: ten
    story probes each reparsing ``word/document.xml`` was ten full XML
    parses of the largest part in the package, per document. A probe that
    changed the tree publishes it with :meth:`write`, which keeps the cache
    valid (the bytes were produced from that very tree); assigning
    :attr:`data` directly -- the legacy chain, the binary probes -- drops
    the cache, so the next :meth:`parse` sees those new bytes.
    """

    __slots__ = ("name", "_data", "_root", "changed", "removed")

    def __init__(self, name: str, data: bytes):
        self.name = name
        self._data = data
        self._root = None
        self.changed = False
        self.removed = False

    @property
    def data(self) -> bytes:
        return self._data

    @data.setter
    def data(self, value: bytes) -> None:
        if value != self._data:
            self.changed = True
            self._root = None
        self._data = value

    def parse(self):
        """Parse the current bytes as XML, or return ``None`` if they are not XML.

        The tree is cached: successive probes share one parse of the part,
        and a probe that mutates it must publish through :meth:`write`.
        """
        if self._root is not None:
            return self._root
        from ..xml_utils import _safe_fromstring

        try:
            self._root = _safe_fromstring(self._data)
        except Exception:
            return None
        return self._root

    def write(self, root) -> None:
        """Serialize ``root`` as this entry's new bytes, keeping it cached."""
        from lxml import etree

        value = etree.tostring(root, encoding="UTF-8", xml_declaration=True)
        if value != self._data:
            self.changed = True
        self._data = value
        self._root = root

    def drop(self) -> None:
        """Mark this entry as not to be written to the output package."""
        self.removed = True
        self.changed = True


class Probe(Protocol):
    """The interface the registry dispatches on.

    ``inspect`` is mandatory. ``plan`` and ``apply`` are optional: a probe
    whose scrub lives on ``MetadataHardener`` declares that through
    ``registry.OBJECT_GRAPH_DELEGATES`` instead.
    """

    spec: ProbeSpec

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        ...


InspectFn = Callable[[Any, InspectContext], List[ProbeFinding]]


class FunctionProbe:
    """A probe whose ``inspect`` is a plain function. The common case.

    An optional ``apply_fn`` makes it a stream probe too (P8): the
    table-driven ``docProps`` and ``word/settings.xml`` families are one
    row per setting, so their scrub is one shared closure per family
    rather than a class apiece. ``apply`` is only *defined* when an
    ``apply_fn`` was supplied, because ``ProbeRegistry.stream_probes``
    selects on ``hasattr(probe, "apply")``.
    """

    __slots__ = ("spec", "_inspect", "_apply", "apply")

    def __init__(self, spec: ProbeSpec, inspect_fn: InspectFn, apply_fn=None):
        self.spec = spec
        self._inspect = inspect_fn
        self._apply = apply_fn
        if apply_fn is not None:
            self.apply = self._run_apply

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<FunctionProbe {self.spec.id}>"

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        try:
            return list(self._inspect(pkg, ctx))
        except Exception as exc:
            ctx.warn(
                "PROBE_INSPECT_FAILED",
                f"Metadata probe '{self.spec.id}' could not inspect this document.",
                str(exc),
            )
            return []

    def _run_apply(self, editor, settings, plan, ctx) -> bool:
        return bool(self._apply(self.spec, editor, settings, plan, ctx))
