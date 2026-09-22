"""The v2 metadata-inventory contract.

One typed document describing everything Marcut knows about a DOCX
package's metadata: what was observed, whose identities and which
timestamps/paths it carries, what software produced it, what the package
contains, and (in scrub mode) what changed. It is the authoritative
contract -- the Swift explorer mirrors this file, never the other way round
(``docs/design/metadata_inventory_v2.md``, ADR 0001).

``inventory_version`` is frozen at ``2``. Later phases may only *add* probe
ids, glossary keys, setting names and enum members; no field is renamed or
removed without a version bump, because the Swift models decode unknown
enum values tolerantly but cannot invent missing fields.

Every model is ``extra="forbid"`` except :class:`MetadataInventory` and
:class:`PackagePart`, which stay ``extra="allow"`` so a newer Python can add
a top-level section or a per-part attribute without failing an older
reader's validation.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

INVENTORY_VERSION = 2


# --------------------------------------------------------------------------
# Enumerations (Swift mirrors these as tolerant string enums)
# --------------------------------------------------------------------------

class InventoryMode(str, Enum):
    """Whether the inventory describes an inspection or a scrub run."""

    INSPECT = "inspect"
    SCRUB = "scrub"


class Category(str, Enum):
    """The eight forensic categories an observation can belong to."""

    IDENTITY = "identity"
    TIMESTAMPS = "timestamps"
    LOCATIONS_PATHS = "locations_paths"
    ORGANIZATION = "organization"
    SOFTWARE_DEVICE = "software_device"
    CONTENT_LEAKAGE = "content_leakage"
    CORRELATION_IDS = "correlation_ids"
    CONTAINER = "container"


class Severity(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


#: Descending severity order, used for observation sorting and budget drops.
SEVERITY_ORDER: Dict[str, int] = {
    Severity.CRITICAL.value: 0,
    Severity.HIGH.value: 1,
    Severity.MEDIUM.value: 2,
    Severity.LOW.value: 3,
    Severity.INFO.value: 4,
}


class Action(str, Enum):
    """What happened (or will happen) to an observed value."""

    REMOVED = "removed"
    REPLACED = "replaced"
    ANONYMIZED = "anonymized"
    PRESERVED = "preserved"
    REPORT_ONLY = "report_only"
    UNSUPPORTED = "unsupported"
    FAILED = "failed"
    INTRODUCED = "introduced"
    #: Reserved (F11/N8): no observation carries this today -- the inventory
    #: builder never emits a finding for a surface that is absent on both
    #: sides -- but a frozen, additive-only vocabulary keeps the member so a
    #: future producer of ``Observation`` may use it without a contract bump.
    NOT_PRESENT = "not_present"


class Scope(str, Enum):
    """Where a probe does its work, which decides how it is dispatched."""

    OBJECT_GRAPH = "object_graph"
    ZIP_STREAM = "zip_stream"
    PACKAGE_PLAN = "package_plan"
    REPORT_ONLY = "report_only"


class LocatorKind(str, Enum):
    ZIP_ENTRY = "zip_entry"
    XPATH = "xpath"
    ATTRIBUTE = "attribute"
    BYTE_RANGE = "byte_range"
    CFB_STREAM = "cfb_stream"
    NESTED = "nested"
    FIELD = "field"
    REL = "rel"


class IdentityKind(str, Enum):
    PERSON = "person"
    EMAIL = "email"
    USERNAME = "username"
    ORG = "org"
    TENANT = "tenant"
    DEVICE = "device"
    ACCOUNT_ID = "account_id"


class IdentityConfidence(str, Enum):
    EXACT = "exact"
    DERIVED = "derived"


class LocationKind(str, Enum):
    WINDOWS_PATH = "windows_path"
    POSIX_PATH = "posix_path"
    UNC_PATH = "unc_path"
    URL = "url"
    MAIL_MERGE_SOURCE = "mail_merge_source"
    TEMPLATE_PATH = "template_path"
    OTHER = "other"


class TimelineKind(str, Enum):
    CREATED = "created"
    MODIFIED = "modified"
    PRINTED = "printed"
    REVISION = "revision"
    COMMENT = "comment"
    SESSION = "session"
    ZIP_ENTRY = "zip_entry"
    OTHER = "other"


class TimePrecision(str, Enum):
    SECOND = "second"
    MINUTE = "minute"
    DAY = "day"
    UNKNOWN = "unknown"


class FingerprintConfidence(str, Enum):
    """How sure :func:`~marcut.docx_pkg.inventory._software_fingerprint` is.

    ``HIGH`` -- an explicit ``docProps/app.xml`` ``Application`` string was
    read verbatim. ``MEDIUM`` -- no ``Application`` string, but other
    evidence (compat mode, ``mc:Ignorable``, theme family, ...) was found.
    ``LOW`` -- no evidence of any kind (F8).
    """

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class SessionOrdering(str, Enum):
    SETTINGS_RSIDS_ORDER_HEURISTIC = "settings_rsids_order_heuristic"
    DOCUMENT_ORDER = "document_order"


# --------------------------------------------------------------------------
# Leaf models
# --------------------------------------------------------------------------

class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Locator(_Strict):
    """Where in the package an observation was found."""

    kind: LocatorKind
    value: str
    nested_path: Optional[str] = None


class Observation(_Strict):
    """One metadata surface, as observed (and, in scrub mode, acted on)."""

    id: str
    probe_id: str
    surface: str
    category: Category
    severity: Severity
    part: Optional[str] = None
    locator: Optional[Locator] = None
    before: Optional[Any] = None
    after: Optional[Any] = None
    count: Optional[int] = None
    samples: List[Any] = Field(default_factory=list)
    action: Action
    setting: Optional[str] = None
    setting_enabled: Optional[bool] = None
    evidence: List[str] = Field(default_factory=list)
    glossary_key: Optional[str] = None
    explanation: Optional[str] = None
    identity_refs: List[str] = Field(default_factory=list)
    timeline_refs: List[str] = Field(default_factory=list)
    location_refs: List[str] = Field(default_factory=list)


class Identity(_Strict):
    """A person, account, organization or device the package names."""

    id: str
    kind: IdentityKind
    value: str
    normalized: str
    roles: List[str] = Field(default_factory=list)
    sources: List[str] = Field(default_factory=list)
    confidence: IdentityConfidence = IdentityConfidence.EXACT


class TimelineEvent(_Strict):
    """One timestamp, kept in both raw and (when parseable) ISO form."""

    id: str
    ts_raw: str
    ts_iso: Optional[str] = None
    tz_known: bool = False
    precision: TimePrecision = TimePrecision.UNKNOWN
    kind: TimelineKind = TimelineKind.OTHER
    actor: Optional[str] = None
    source: str = ""
    #: F7: identical events (same kind/timestamp/actor/source) collapse into
    #: one, with this counting the occurrences -- e.g. 24 identical revision
    #: dates from the same author become one event with ``count=24`` instead
    #: of flooding the timeline.
    count: int = 1


class Location(_Strict):
    """A filesystem path, UNC share or URL the package reveals."""

    id: str
    value: str
    kind: LocationKind = LocationKind.OTHER
    derived_username: Optional[str] = None
    derived_host: Optional[str] = None
    sources: List[str] = Field(default_factory=list)


class SoftwareFingerprint(_Strict):
    """What the package says about the software and platform that wrote it."""

    application: Optional[str] = None
    app_version: Optional[str] = None
    compat_mode: Optional[int] = None
    mc_ignorable: Dict[str, str] = Field(default_factory=dict)
    #: Keys always present when any part was inspected: ``create_systems``
    #: (sorted distinct ZIP creator-version high bytes, e.g. ``[0]`` for
    #: MS-DOS/Windows and ``[3]`` for Unix), ``create_versions`` (sorted
    #: distinct ZIP version-made-by values) and ``entry_dates`` (up to 10
    #: sorted distinct ``YYYY-MM-DD`` entry dates). Documented here rather
    #: than typed, since it mirrors ``zipfile.ZipInfo`` fields the way the
    #: producer chose to bucket them, not a fixed contract (F8).
    zip_producer: Dict[str, Any] = Field(default_factory=dict)
    xml_declarations: Dict[str, str] = Field(default_factory=dict)
    theme_family: Optional[str] = None
    latent_styles_count: Optional[int] = None
    font_table_size: Optional[int] = None
    embedded_fonts: Optional[int] = None
    os_guess: Optional[str] = None
    producer_guess: Optional[str] = None
    confidence: Optional[FingerprintConfidence] = None
    evidence: List[str] = Field(default_factory=list)


class Session(_Strict):
    """One editing session, keyed by its rsid."""

    index: int
    rsid: str
    is_root: bool = False
    listed_in_settings: bool = False
    char_count: int = 0
    deleted_char_count: int = 0
    paragraph_count: int = 0
    run_count: int = 0
    rpr_change_count: int = 0
    paragraph_refs: List[int] = Field(default_factory=list)
    change_refs: List[str] = Field(default_factory=list)
    authors: List[str] = Field(default_factory=list)
    date_hint: Optional[str] = None


class SessionSample(_Strict):
    """A short excerpt of text one session wrote, with where it sits.

    P7 (design-doc deviation S5): the Swift Sessions strip paints
    ``paragraph_sessions_rle`` and needs a human-readable anchor when the
    reader clicks a band -- otherwise every session is an opaque eight-hex
    rsid. One sample per session (its first paragraph), capped in total by
    ``MARCUT_INVENTORY_MAX_SAMPLES`` and per-excerpt by
    ``MARCUT_INVENTORY_MAX_EXCERPT_CHARS``.
    """

    paragraph_index: int
    session_index: int
    excerpt: str = ""


class SessionMap(_Strict):
    """The document's editing sessions and their paragraph coverage."""

    ordering: SessionOrdering = SessionOrdering.SETTINGS_RSIDS_ORDER_HEURISTIC
    rsid_root: Optional[str] = None
    sessions: List[Session] = Field(default_factory=list)
    paragraph_sessions_rle: List[List[int]] = Field(default_factory=list)
    paragraph_parts: List[List[Any]] = Field(default_factory=list)
    unlisted_rsids: List[str] = Field(default_factory=list)
    samples: List[SessionSample] = Field(default_factory=list)
    truncated: bool = False


class ContentLeak(_Strict):
    """Text that ships in the output but the redaction pipeline never scanned."""

    id: str
    kind: str
    part: Optional[str] = None
    excerpt: Optional[str] = None
    chars: Optional[int] = None
    scanned_by_redaction: bool = False
    action: Action = Action.REPORT_ONLY
    source: str = ""


class CorrelationId(_Strict):
    """An identifier that could link this document to another."""

    id: str
    kind: str
    value: str
    sources: List[str] = Field(default_factory=list)


class PackagePart(BaseModel):
    """One ZIP entry. ``extra="allow"`` -- later phases add per-format detail."""

    model_config = ConfigDict(extra="allow")

    name: str
    content_type: Optional[str] = None
    size: int = 0
    sha256: Optional[str] = None
    kind: Optional[str] = None
    nested_depth: int = 0
    media_format: Optional[str] = None
    zip: Dict[str, Any] = Field(default_factory=dict)
    text_excerpt: Optional[str] = None
    export_path: Optional[str] = None


class PackageChangedPart(_Strict):
    name: str
    size_before: int = 0
    size_after: int = 0
    xml: Dict[str, Any] = Field(default_factory=dict)


class PackageDiff(_Strict):
    added: List[str] = Field(default_factory=list)
    removed: List[str] = Field(default_factory=list)
    changed: List[PackageChangedPart] = Field(default_factory=list)


class PackageSide(_Strict):
    """The pre- or post-scrub side of the package inventory."""

    parts: List[PackagePart] = Field(default_factory=list)
    part_count: int = 0
    total_bytes: int = 0
    nested_packages: List[str] = Field(default_factory=list)
    parts_truncated: bool = False


class PackageInventory(_Strict):
    pre: PackageSide
    post: Optional[PackageSide] = None


class IntegrityIssue(_Strict):
    code: str
    severity: Severity = Severity.HIGH
    part: Optional[str] = None
    detail: Optional[str] = None
    preexisting: bool = False


class Integrity(_Strict):
    ok: bool = True
    issues: List[IntegrityIssue] = Field(default_factory=list)
    checked: List[str] = Field(default_factory=list)


class Residual(_Strict):
    """An identity token that survived a scrub it should not have."""

    id: str
    token_class: str
    token: str
    part: Optional[str] = None
    locator: Optional[Locator] = None
    encoding: Optional[str] = None
    severity: Severity = Severity.HIGH
    identity_ref: Optional[str] = None
    expected_preserved: bool = False
    #: How many times this exact token was found at this part/encoding (P7).
    #: The entry itself is de-duplicated by ``(token, part, encoding)`` so a
    #: token repeated a thousand times in one part is one residual, not a
    #: thousand.
    count: int = 1


class ForensicFinding(_Strict):
    """A heuristic anomaly worth surfacing (timeline inconsistency, residual, ...)."""

    code: str
    severity: Severity = Severity.MEDIUM
    title: str = ""
    detail: str = ""
    evidence: List[str] = Field(default_factory=list)


class FileRef(_Strict):
    """A document identified by name, never by its filesystem location.

    F1: the inventory travels with the JSON report and can be viewed on a
    different machine than the one that produced it (or shared with legal
    review), so it must never leak a local path -- absolute paths reveal
    the reporting user's home directory name, and a transactional-write
    temp path is meaningless to a reader outside this process.
    """

    file_name: str
    sha256: Optional[str] = None


class DocumentInfo(_Strict):
    """What was inspected, with what settings, by which build."""

    input: FileRef
    output: Optional[FileRef] = None
    preset: Optional[str] = None
    settings: Dict[str, bool] = Field(default_factory=dict)
    generated_at: str
    marcut_version: Optional[str] = None


class LineageMeaning(str, Enum):
    """What a shared identifier says about two documents (coverage gap E).

    Frozen, additive: a reader that meets a value it does not know keeps
    the entry and shows the raw word.
    """

    SAME_ORIGIN = "same_origin"
    COPIED_OBJECT = "copied_object"
    SHARED_SESSION = "shared_session"
    SAME_ORGANIZATION = "same_organization"
    SAME_TOOLS = "same_tools"


class LineageStrength(str, Enum):
    STRONG = "strong"
    MODERATE = "moderate"
    WEAK = "weak"
    ORGANIZATIONAL = "organizational"


class LineageShared(_Strict):
    """One identifier this document shares with at least one other in the batch."""

    kind: str
    value: str
    documents: List[FileRef] = Field(default_factory=list)
    meaning: LineageMeaning
    strength: LineageStrength


class Lineage(_Strict):
    """The batch-scoped identifier comparison (coverage gap E).

    Exact ``(kind, value)`` matches of ``correlation_ids`` across the
    documents processed together in one run; nothing is stored beyond
    the run, and every document in the batch carries the same entries.
    """

    batch_id: str
    compared_with: List[FileRef] = Field(default_factory=list)
    same_file: List[FileRef] = Field(default_factory=list)
    truncated: bool = False
    truncated_elsewhere: List[FileRef] = Field(default_factory=list)
    shared: List[LineageShared] = Field(default_factory=list)
    skipped: List[FileRef] = Field(default_factory=list)


class MetadataInventory(BaseModel):
    """The whole v2 inventory. ``extra="allow"`` for forward compatibility."""

    model_config = ConfigDict(extra="allow")

    inventory_version: int = INVENTORY_VERSION
    mode: InventoryMode
    document: DocumentInfo
    observations: List[Observation] = Field(default_factory=list)
    observations_truncated: bool = False
    identities: List[Identity] = Field(default_factory=list)
    timeline: List[TimelineEvent] = Field(default_factory=list)
    locations: List[Location] = Field(default_factory=list)
    software_fingerprint: SoftwareFingerprint = Field(default_factory=SoftwareFingerprint)
    sessions: Optional[SessionMap] = None
    content_leakage: List[ContentLeak] = Field(default_factory=list)
    correlation_ids: List[CorrelationId] = Field(default_factory=list)
    package: PackageInventory
    diff: Optional[PackageDiff] = None
    integrity: Optional[Integrity] = None
    residuals: List[Residual] = Field(default_factory=list)
    residual_scan: Dict[str, Any] = Field(default_factory=dict)
    warnings: List[Dict[str, Any]] = Field(default_factory=list)
    forensic_findings: List[ForensicFinding] = Field(default_factory=list)
    budgets: Dict[str, Any] = Field(default_factory=dict)
    #: Coverage gap E: present only on a report written by a batch of two
    #: or more documents; ``None`` means "not compared".
    lineage: Optional[Lineage] = None


def observation_id(index: int) -> str:
    """Stable, sortable observation id (``obs_000123``)."""
    return f"obs_{index:06d}"


def sort_observations(observations: List[Observation]) -> List[Observation]:
    """Sort by severity (descending) then part then probe id, as the contract requires."""
    return sorted(
        observations,
        key=lambda obs: (
            SEVERITY_ORDER.get(obs.severity.value, 99),
            obs.part or "",
            obs.probe_id,
        ),
    )
