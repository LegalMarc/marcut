"""Build the v2 metadata inventory from the probe registry.

``build_inventory`` runs every probe's ``inspect`` over the input package
(and, for a scrub run, over the output package too), pairs the two sides by
probe id + locator, derives each observation's ``action`` from the settings,
the before/after comparison and the ``ScrubAction`` trail, and aggregates
the cross-cutting views the explorer shows: identities, timeline, locations,
the software fingerprint, the package part list and the package diff.

Sessions, residuals, content leakage and correlation ids all ship: content
leakage came in P5, correlation ids across P4-P7, and the rsid session map
and the residual scan in P7 (docs/design/metadata_inventory_v2.md). The v2
contract was frozen at P1 with every one of those fields declared and
empty, which is why they are defined in one place and filled in several.
``integrity`` is filled from
the ``integrity=`` argument the pipeline passes after running
``opc.validate.validate_package`` against the input (baseline) and the
output (P2).

Budgets are enforced on the way out, not on the way in: every cap emits a
warning when it bites, so a truncated inventory is never silently short.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import types
from typing import Any, Dict, Iterable, List, Optional, Tuple

from ..inventory_schema import (
    ContentLeak,
    CorrelationId,
    SEVERITY_ORDER,
    Action,
    DocumentInfo,
    FileRef,
    FingerprintConfidence,
    ForensicFinding,
    Identity,
    IdentityConfidence,
    IdentityKind,
    InventoryMode,
    Location,
    LocationKind,
    Locator,
    MetadataInventory,
    Observation,
    PackageInventory,
    PackagePart,
    PackageSide,
    Residual,
    Severity,
    SoftwareFingerprint,
    TimePrecision,
    TimelineEvent,
    TimelineKind,
    observation_id,
    sort_observations,
)
from .opc.diff import diff_packages
from .encryption import detect_encryption
from .opc.package import OpcPackage, PartKind
from .probes._util import APP_PART, NS, SETTINGS_PART
from .probes.base import InspectContext, ProbeFinding, ScrubAction
from .probes.registry import REGISTRY, ProbeRegistry
from .probes.fingerprint import forensic_findings as probe_forensic_findings
from .probes.sessions import build_session_map
from .settings import MetadataCleaningSettings

#: Env var that gates emission of the inventory into reports.
INVENTORY_ENV_FLAG = "MARCUT_INVENTORY_V2"


def _env_int(name: str, default: int) -> int:
    """Mirror of ``pipeline._metadata_env_int`` (kept here so ``docx_pkg``
    never imports the pipeline)."""
    try:
        return max(0, int(os.environ.get(name, str(default))))
    except (TypeError, ValueError):
        return default


def _env_enabled(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


def inventory_enabled() -> bool:
    """True when ``MARCUT_INVENTORY_V2`` asks for the inventory."""
    return _env_enabled(INVENTORY_ENV_FLAG)


def _package_version() -> Optional[str]:
    """``marcut.version.__version__`` (F18), the same constant every other
    report/CLI surface uses; ``None`` only if the package is somehow
    unimportable, which must never fail an inventory build over it."""
    try:
        from ..version import __version__
        return __version__
    except Exception:
        return None


class Budgets:
    """Resolved size budgets for one inventory build."""

    def __init__(self) -> None:
        self.max_observations = _env_int("MARCUT_INVENTORY_MAX_OBSERVATIONS", 5000)
        self.max_samples = _env_int("MARCUT_INVENTORY_MAX_SAMPLES", 20)
        self.max_residuals = _env_int("MARCUT_INVENTORY_MAX_RESIDUALS", 500)
        self.max_correlation_ids = _env_int("MARCUT_INVENTORY_MAX_CORRELATION_IDS", 500)
        self.max_timeline = _env_int("MARCUT_INVENTORY_MAX_TIMELINE", 2000)
        self.max_parts = _env_int("MARCUT_INVENTORY_MAX_PARTS", 2000)
        self.max_excerpt_chars = _env_int("MARCUT_INVENTORY_MAX_EXCERPT_CHARS", 2000)
        self.max_leaks = _env_int("MARCUT_INVENTORY_MAX_LEAKS", 500)
        self.max_sessions = _env_int("MARCUT_INVENTORY_MAX_SESSIONS", 500)
        self.max_bytes = _env_int("MARCUT_INVENTORY_MAX_BYTES", 4 * 1024 * 1024)
        # Shared with the legacy report budgets so one knob moves both.
        self.max_string_chars = _env_int("MARCUT_METADATA_REPORT_MAX_STRING_CHARS", 20_000)
        self.max_list_items = _env_int("MARCUT_METADATA_REPORT_MAX_LIST_ITEMS", 200)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "max_observations": self.max_observations,
            "max_samples": self.max_samples,
            "max_residuals": self.max_residuals,
            "max_correlation_ids": self.max_correlation_ids,
            "max_sessions": self.max_sessions,
            "max_timeline": self.max_timeline,
            "max_parts": self.max_parts,
            "max_excerpt_chars": self.max_excerpt_chars,
            "max_leaks": self.max_leaks,
            "max_bytes": self.max_bytes,
            "max_string_chars": self.max_string_chars,
            "max_list_items": self.max_list_items,
        }


class _Collector:
    """Accumulates the cross-cutting lists, de-duplicating as it goes."""

    def __init__(self, budgets: Budgets):
        self.budgets = budgets
        self._identities: Dict[Tuple[str, str], Identity] = {}
        # F7: keyed by (kind, ts_raw, actor, source) so identical events
        # (e.g. the same revision date repeated for every paragraph a
        # session touched) collapse into one with an occurrence count
        # instead of flooding the timeline with duplicates.
        self._timeline: Dict[Tuple[str, str, str, str], TimelineEvent] = {}
        self._locations: Dict[str, Location] = {}
        self._leaks: List[ContentLeak] = []
        self._correlations: Dict[Tuple[str, str], CorrelationId] = {}
        self.timeline_truncated = False
        self.leaks_truncated = False
        self.correlations_truncated = False

    # -- identities -------------------------------------------------------

    def add_identity(
        self, kind: str, value: str, source: str, role: Optional[str] = None
    ) -> Optional[str]:
        value = (value or "").strip()
        if not value:
            return None
        resolved = self._identity_kind(kind, value)
        normalized = value.strip().lower()
        key = (resolved.value, normalized)
        existing = self._identities.get(key)
        if existing is None:
            existing = Identity(
                id=f"idn_{len(self._identities) + 1:04d}",
                kind=resolved,
                value=value,
                normalized=normalized,
                sources=[],
                confidence=IdentityConfidence.EXACT,
            )
            self._identities[key] = existing
        if source and source not in existing.sources:
            existing.sources.append(source)
        # F6: roles say what this identity *does* in the document (creator,
        # last modified by, comment author, revision author, ...), derived
        # from which probe reported it -- see ``_IDENTITY_ROLE_BY_PROBE``.
        if role and role not in existing.roles:
            existing.roles.append(role)
        return existing.id

    @staticmethod
    def _identity_kind(kind: str, value: str) -> IdentityKind:
        if "@" in value and kind in ("person", "email"):
            return IdentityKind.EMAIL
        try:
            return IdentityKind(kind)
        except ValueError:
            return IdentityKind.PERSON

    # -- timeline ---------------------------------------------------------

    def add_timeline(self, kind: str, raw: str, source: str, actor: Optional[str] = None) -> Optional[str]:
        raw = (raw or "").strip()
        if not raw:
            return None
        resolved_kind = _timeline_kind(kind)
        key = (resolved_kind.value, raw, actor or "", source)
        existing = self._timeline.get(key)
        if existing is not None:
            existing.count += 1
            return existing.id
        if len(self._timeline) >= self.budgets.max_timeline:
            self.timeline_truncated = True
            return None
        iso, tz_known, precision = _parse_timestamp(raw)
        event = TimelineEvent(
            id=f"tev_{len(self._timeline) + 1:04d}",
            ts_raw=raw,
            ts_iso=iso,
            tz_known=tz_known,
            precision=precision,
            kind=resolved_kind,
            actor=actor,
            source=source,
        )
        self._timeline[key] = event
        return event.id

    # -- locations --------------------------------------------------------

    def add_location(self, value: str, source: str) -> Optional[str]:
        value = (value or "").strip()
        if not value:
            return None
        existing = self._locations.get(value)
        if existing is None:
            existing = Location(
                id=f"loc_{len(self._locations) + 1:04d}",
                value=value,
                kind=_location_kind(value),
                derived_username=_derive_username(value),
                derived_host=_derive_host(value),
                sources=[],
            )
            self._locations[value] = existing
        if source and source not in existing.sources:
            existing.sources.append(source)
        return existing.id

    # -- correlation ids --------------------------------------------------

    def add_correlation(self, kind: str, value: str, source: str) -> Optional[str]:
        """Record an identifier that could link this document to another (P7).

        De-duplicated by ``(kind, value)`` because the same id routinely
        appears on more than one surface (a theme family id in the theme
        part and in every ``thm15`` reference, an rsid in both
        ``word/settings.xml`` and the body) -- the sources list says where,
        the entry stays one.
        """
        value = (value or "").strip()
        kind = (kind or "").strip() or "other"
        if not value:
            return None
        key = (kind, value.lower())
        existing = self._correlations.get(key)
        if existing is None:
            limit = self.budgets.max_correlation_ids
            if limit and len(self._correlations) >= limit:
                self.correlations_truncated = True
                return None
            existing = CorrelationId(
                id=f"cid_{len(self._correlations) + 1:04d}",
                kind=kind,
                value=value,
                sources=[],
            )
            self._correlations[key] = existing
        if source and source not in existing.sources:
            existing.sources.append(source)
        return existing.id

    @property
    def correlation_ids(self) -> List[CorrelationId]:
        return list(self._correlations.values())

    # -- content leakage --------------------------------------------------

    def add_leak(
        self, kind: str, excerpt: str, *, part: Optional[str], source: str,
        scanned: bool, action: Action,
    ) -> None:
        """Record text that ships in the output, and whether the redaction
        pipeline ever scanned it (P5). Removed content is not a leak: a
        chunk the scrub deleted is gone from the output entirely."""
        if action in (Action.REMOVED, Action.NOT_PRESENT):
            return
        if self.budgets.max_leaks and len(self._leaks) >= self.budgets.max_leaks:
            self.leaks_truncated = True
            return
        excerpt = excerpt or ""
        self._leaks.append(ContentLeak(
            id=f"leak_{len(self._leaks) + 1:04d}",
            kind=kind,
            part=part,
            excerpt=excerpt[: self.budgets.max_excerpt_chars],
            chars=len(excerpt),
            scanned_by_redaction=scanned,
            action=action,
            source=source,
        ))

    @property
    def content_leakage(self) -> List[ContentLeak]:
        return list(self._leaks)

    # -- results ----------------------------------------------------------

    @property
    def identities(self) -> List[Identity]:
        return list(self._identities.values())

    @property
    def timeline(self) -> List[TimelineEvent]:
        return sorted(self._timeline.values(), key=lambda e: (e.ts_iso or "9999", e.id))

    @property
    def locations(self) -> List[Location]:
        return list(self._locations.values())


#: F6: the role an identity plays, derived from which probe reported it --
#: applied at the ``add_identity`` call site in ``_build_observations``.
_IDENTITY_ROLE_BY_PROBE: Dict[str, str] = {
    "docprops.core.creator": "creator",
    "docprops.core.last_modified_by": "last_modified_by",
    "docprops.app.company": "company",
    "docprops.app.manager": "manager",
    "container.comments_visible": "comment_author",
    "container.comments_state": "comment_author",
    "story.track_changes": "revision_author",
}


def _timeline_entry(entry: Tuple[str, ...]) -> Tuple[str, str, Optional[str]]:
    """Normalize a ``timeline_values`` entry to ``(kind, raw, actor)``."""
    if len(entry) >= 3:
        return entry[0], entry[1], entry[2]
    return entry[0], entry[1], None


_TIMELINE_KIND_ALIASES = {
    "created": TimelineKind.CREATED,
    "dcterms:created": TimelineKind.CREATED,
    "modified": TimelineKind.MODIFIED,
    "dcterms:modified": TimelineKind.MODIFIED,
    "lastPrinted": TimelineKind.PRINTED,
    "printed": TimelineKind.PRINTED,
    "revision": TimelineKind.REVISION,
    "comment": TimelineKind.COMMENT,
    "session": TimelineKind.SESSION,
    "zip_entry": TimelineKind.ZIP_ENTRY,
}


def _timeline_kind(kind: str) -> TimelineKind:
    return _TIMELINE_KIND_ALIASES.get(kind, TimelineKind.OTHER)


def _parse_timestamp(raw: str) -> Tuple[Optional[str], bool, TimePrecision]:
    """Parse an ISO-8601-ish timestamp; unparseable values keep only ``ts_raw``."""
    text = raw.strip()
    candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.datetime.fromisoformat(candidate)
    except ValueError:
        return None, False, TimePrecision.UNKNOWN
    tz_known = parsed.tzinfo is not None
    if parsed.second or "T" in text:
        precision = TimePrecision.SECOND
    else:
        precision = TimePrecision.DAY
    return parsed.isoformat(), tz_known, precision


def _location_kind(value: str) -> LocationKind:
    lowered = value.lower()
    if value.startswith("\\\\"):
        return LocationKind.UNC_PATH
    if lowered.startswith(("http://", "https://")):
        return LocationKind.URL
    if len(value) > 2 and value[1] == ":" and value[2] in "\\/":
        return LocationKind.WINDOWS_PATH
    if value.startswith("/") or lowered.startswith("file:"):
        return LocationKind.POSIX_PATH
    if ".dotx" in lowered or ".dotm" in lowered or lowered.endswith(".dot"):
        return LocationKind.TEMPLATE_PATH
    return LocationKind.OTHER


def _derive_username(value: str) -> Optional[str]:
    for marker in ("\\Users\\", "/Users/", "/home/", "\\home\\"):
        if marker in value:
            remainder = value.split(marker, 1)[1]
            candidate = remainder.replace("\\", "/").split("/", 1)[0]
            if candidate:
                return candidate
    return None


def _derive_host(value: str) -> Optional[str]:
    if value.startswith("\\\\"):
        host = value[2:].replace("\\", "/").split("/", 1)[0]
        return host or None
    if value.lower().startswith(("http://", "https://")):
        try:
            return value.split("//", 1)[1].split("/", 1)[0] or None
        except IndexError:
            return None
    return None


def _inspect_all(
    pkg: OpcPackage, registry: ProbeRegistry, ctx: InspectContext
) -> Dict[str, List[ProbeFinding]]:
    """Run every inspectable probe, keyed by probe id."""
    results: Dict[str, List[ProbeFinding]] = {}
    for probe in registry.inspectable():
        findings = probe.inspect(pkg, ctx)
        if findings:
            results[probe.spec.id] = findings
    return results


def _derive_action(
    *,
    mode: InventoryMode,
    before: Optional[ProbeFinding],
    after: Optional[ProbeFinding],
    scrub_action: Optional[ScrubAction],
) -> Action:
    """F11/N8: this never sees ``before is None and after is None`` -- its
    one caller (``_build_observations``) already skips a key when both
    sides are absent (``source = before or after; if source is None:
    continue``), so that branch, and the ``Action.NOT_PRESENT`` value it
    used to return, are unreachable from here. The enum member itself
    stays defined on ``Action`` for contract stability (removing a value
    from a frozen, additive-only vocabulary is not backward compatible);
    it is simply reserved and currently unused.
    """
    if mode is InventoryMode.INSPECT:
        return Action.REPORT_ONLY
    if scrub_action is not None and scrub_action.action is Action.FAILED:
        return Action.FAILED
    if scrub_action is not None and scrub_action.action is Action.UNSUPPORTED:
        # P3: a fail-closed binary parser refused this part, so the bytes are
        # untouched *by design*. Before and after are therefore equal, which
        # would otherwise read as PRESERVED and fire a misleading
        # SCRUB_NO_EFFECT warning; UNSUPPORTED is the honest answer.
        return Action.UNSUPPORTED
    if before is None:
        return Action.INTRODUCED
    if after is None:
        return Action.REMOVED
    # F3: ``ProbeFinding.before`` can be a sample-capped list (e.g. the
    # first ``max_samples`` of many custom styles) rather than the full
    # value; comparing it alone means a change entirely past the cap -- say
    # styles 21-100 of 100 changing while 1-20 stay put -- is invisible and
    # gets reported PRESERVED / triggers a false SCRUB_NO_EFFECT. ``count``
    # is never capped, so folding it into the comparison catches any change
    # the sample missed.
    if (before.before, before.count) == (after.before, after.count):
        return Action.PRESERVED
    if scrub_action is not None and scrub_action.action is Action.ANONYMIZED:
        return Action.ANONYMIZED
    return Action.REPLACED


def _is_excerptable_text_part(part) -> bool:
    """F21: the "text parts (XML/rels/txt)" the deep explorer excerpts."""
    return part.is_xml or part.name.lower().endswith(".txt")


def _nested_parts(
    pkg: OpcPackage,
    budgets: Budgets,
    warn,
    *,
    prefix: str = "",
    depth: int = 1,
    remaining: int,
) -> List[PackagePart]:
    """The parts *inside* every nested package, named ``outer!inner``.

    ``nested_depth`` is the recursion level, so the Swift explorer's package
    tree -- which already renders ``!`` as a nesting level -- can show an
    embedded document's parts as its own subtree rather than as opaque
    bytes. Bounded by ``MARCUT_NESTED_PACKAGE_MAX_DEPTH`` / ``_MAX_BYTES``
    and by whatever is left of the inventory's part budget.
    """
    from .probes.embeddings import (  # local import: avoids an import cycle
        container_kind, max_nested_bytes, max_nested_depth,
    )

    if depth > max_nested_depth() or remaining <= 0:
        return []
    found: List[PackagePart] = []
    for candidate in pkg.nested_candidates():
        if remaining <= 0:
            break
        if candidate.size > max_nested_bytes():
            warn(
                "NESTED_PACKAGE_TOO_LARGE",
                "An embedded package was too large to list in the inventory.",
                f"{prefix}{candidate.name}: {candidate.size} bytes",
            )
            continue
        try:
            data = pkg.read_part(candidate.name)
        except Exception:
            continue
        kind = container_kind(data[:8], data)
        package_bytes = data if kind == "opc" else (
            _cfb_package_stream(data) if kind == "cfb" else None
        )
        if package_bytes is None:
            continue
        nested_prefix = f"{prefix}{candidate.name}!"
        try:
            with OpcPackage.from_bytes(package_bytes, source=nested_prefix) as nested:
                for name in sorted(nested.parts):
                    if remaining <= 0:
                        warn(
                            "INVENTORY_PARTS_TRUNCATED",
                            "Nested package parts were truncated to keep the inventory "
                            "within budget.",
                            nested_prefix,
                        )
                        break
                    part = nested.parts[name]
                    found.append(PackagePart(
                        name=f"{nested_prefix}{part.name}",
                        content_type=part.content_type or None,
                        size=part.size,
                        sha256=part.sha256,
                        kind=part.kind.value,
                        nested_depth=depth,
                        media_format=_media_format(part.name) if part.is_media else None,
                    ))
                    remaining -= 1
                deeper = _nested_parts(
                    nested, budgets, warn,
                    prefix=nested_prefix, depth=depth + 1, remaining=remaining,
                )
                found.extend(deeper)
                remaining -= len(deeper)
        except Exception as exc:
            warn(
                "EMBEDDING_PARSE_FAILED",
                "An embedded package could not be opened, so its parts are not listed.",
                f"{nested_prefix}: {exc}",
            )
    return found


def _cfb_package_stream(data: bytes) -> Optional[bytes]:
    from .binary import cfb

    try:
        parsed = cfb.CfbFile(data)
        return parsed.read_stream("Package") if parsed.has_stream("Package") else None
    except Exception:
        return None


def _package_side(
    pkg: OpcPackage,
    budgets: Budgets,
    warn,
    *,
    deep_explorer_enabled: bool = False,
    export_paths: Optional[Dict[str, str]] = None,
) -> PackageSide:
    parts: List[PackagePart] = []
    names = sorted(pkg.parts)
    truncated = False
    if budgets.max_parts and len(names) > budgets.max_parts:
        warn(
            "INVENTORY_PARTS_TRUNCATED",
            "The package part list was truncated to keep the inventory within budget.",
            f"{len(names)} parts > {budgets.max_parts}",
        )
        names = names[: budgets.max_parts]
        truncated = True
    for name in names:
        part = pkg.parts[name]
        text_excerpt = None
        # F21: only under MARCUT_ENABLE_DEEP_EXPLORER (design doc: it
        # "keeps gating part exports/text excerpts") -- an inspect run
        # without it must never carry document text into the JSON report.
        if deep_explorer_enabled and _is_excerptable_text_part(part) and part.size:
            try:
                # +1 so a part exactly at the cap doesn't look truncated.
                head = pkg.read_head(part.name, budgets.max_excerpt_chars * 4 + 1)
                text_excerpt = head.decode("utf-8", "replace")[: budgets.max_excerpt_chars]
            except Exception:
                text_excerpt = None
        parts.append(PackagePart(
            name=part.name,
            content_type=part.content_type or None,
            size=part.size,
            sha256=part.sha256,
            kind=part.kind.value,
            nested_depth=0,
            media_format=_media_format(part.name) if part.is_media else None,
            zip=part.zip_meta.as_dict(),
            text_excerpt=text_excerpt,
            # F-P4: the deep explorer already writes every part it copies
            # under ``<report_dir>/forensic_explorer/<label>/``; this is
            # the field that tells a reader (and the Swift explorer) where
            # that copy is, instead of leaving it permanently null.
            export_path=(export_paths or {}).get(part.name),
        ))
    parts.extend(_nested_parts(
        pkg, budgets, warn, remaining=max(0, budgets.max_parts - len(parts))
        if budgets.max_parts else len(pkg.parts),
    ))
    for part in parts:
        if part.nested_depth and export_paths:
            part.export_path = export_paths.get(part.name)
    nested = [p.name for p in pkg.nested_candidates()]
    return PackageSide(
        parts=parts,
        part_count=len(pkg.parts),
        total_bytes=pkg.total_bytes,
        nested_packages=nested,
        parts_truncated=truncated,
    )


def _sha256_file(path: str) -> Optional[str]:
    try:
        hasher = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                hasher.update(chunk)
        return hasher.hexdigest()
    except OSError:
        return None


def _file_ref(path: str, *, display_path: Optional[str] = None) -> FileRef:
    """A :class:`FileRef` for ``path`` -- name from ``display_path`` (or
    ``path`` itself), sha256 from ``path``'s actual bytes (F1)."""
    name_source = display_path or path
    return FileRef(file_name=os.path.basename(name_source), sha256=_sha256_file(path))


def _media_format(name: str) -> Optional[str]:
    _, _, ext = name.rpartition(".")
    return ext.lower() if ext and ext != name else None


def _warn_oversized_parts(pkg: OpcPackage, warn) -> None:
    """N2: every part ``xml_of`` refused to decompress and parse because it
    exceeds ``MARCUT_OPC_XML_PARSE_MAX_BYTES`` is unsupported for every
    probe that would otherwise have inspected it -- a probe never sees an
    exception, only ``None``, so this is the one place that condition is
    surfaced to a reader instead of silently reading as "nothing found"."""
    for name in pkg.oversized_xml_parts:
        warn(
            "INVENTORY_PART_TOO_LARGE",
            f"'{name}' exceeds the XML parse size limit and was not inspected.",
            name,
        )


def _forensic_findings_for_inventory(
    forensic_findings: Optional[List[Dict[str, Any]]],
) -> List[Dict[str, Any]]:
    """N11: ``pipeline._perform_forensic_analysis`` writes findings to the
    legacy report root (``report["forensic_findings"]["findings"]``) with
    ``severity``/``title``/``detail``/``evidence`` and, since N11, a stable
    ``code`` per heuristic; ``inventory_schema.ForensicFinding`` requires
    that same ``code``. This just carries the list through -- a finding
    from before the code was added (or from any other future caller) that
    lacks one falls back to a slug of its title rather than being dropped
    or failing validation.
    """
    if not forensic_findings:
        return []
    carried: List[Dict[str, Any]] = []
    for finding in forensic_findings:
        if not isinstance(finding, dict):
            continue
        code = finding.get("code")
        if not code:
            title = str(finding.get("title") or "finding")
            code = re.sub(r"[^A-Z0-9]+", "_", title.upper()).strip("_") or "UNKNOWN"
        carried.append({
            "code": code,
            "severity": finding.get("severity") or "medium",
            "title": finding.get("title") or "",
            "detail": finding.get("detail") or "",
            "evidence": list(finding.get("evidence") or []),
        })
    return carried


#: Cap on fingerprint evidence lines contributed by embedded objects, so a
#: document full of embeddings cannot flood the fingerprint.
MAX_EMBEDDED_SOFTWARE_EVIDENCE = 20


def _embedded_software_evidence(
    findings_by_probe: Dict[str, List[ProbeFinding]]
) -> List[str]:
    """Software named by something *inside* the package (Q2).

    An embedded object's ``CompObj`` ProgID says which application Word
    activates it with, and a nested package's ``docProps/app.xml`` names
    the application that wrote *that* document -- both are producer
    evidence, and neither is visible to a scan of the outer package's own
    parts. Only nested or embedded findings contribute: the outer
    document's own ``Application``/``AppVersion`` are already read directly
    by :func:`_software_fingerprint`, and listing them twice would say
    nothing new.
    """
    from .probes.embeddings import PROBE_ID as EMBEDDINGS_PROBE_ID

    evidence: List[str] = []
    for probe_id, findings in sorted(findings_by_probe.items()):
        for finding in findings:
            if not finding.software_values:
                continue
            if not finding.nested_path and probe_id != EMBEDDINGS_PROBE_ID:
                continue
            where = finding.nested_path or finding.part or probe_id
            for label, value in finding.software_values:
                line = f"{where} {label}: {value}"
                if line not in evidence:
                    evidence.append(line)
                if len(evidence) >= MAX_EMBEDDED_SOFTWARE_EVIDENCE:
                    return evidence
    return evidence


def _software_fingerprint(pkg: OpcPackage) -> SoftwareFingerprint:
    """What the package says about the software that wrote it."""
    fingerprint = SoftwareFingerprint()
    evidence: List[str] = []

    app_root = pkg.xml_of(APP_PART)
    if app_root is not None:
        for tag, attribute in (("Application", "application"), ("AppVersion", "app_version")):
            element = app_root.find(f".//{{{NS['ep']}}}{tag}")
            if element is not None and (element.text or "").strip():
                setattr(fingerprint, attribute, element.text.strip())
                evidence.append(f"docProps/app.xml {tag}")

    settings_root = pkg.xml_of(SETTINGS_PART)
    if settings_root is not None:
        compat = settings_root.find(f"{{{NS['w']}}}compat")
        if compat is not None:
            for child in compat:
                if child.tag == f"{{{NS['w']}}}compatSetting":
                    if (child.get(f"{{{NS['w']}}}name") or "") == "compatibilityMode":
                        raw_val = child.get(f"{{{NS['w']}}}val")
                        try:
                            fingerprint.compat_mode = int(raw_val) if raw_val is not None else None
                        except ValueError:
                            fingerprint.compat_mode = None
                        evidence.append("word/settings.xml compatibilityMode")

    # F12: this used to call ``pkg.xml_of()`` (a full lxml parse) on *every*
    # XML part in the package just to read one root attribute, then, for a
    # handful of those parts, re-read their raw bytes a second time (via
    # ``read_part``) to get the literal declaration. A part a probe already
    # parsed is reused for free via ``cached_xml_of``; anything else gets
    # one bounded raw read and a regex scan instead of a DOM build, and
    # that same read (not a second one) also supplies the declaration.
    #
    # N2: even the "cheap" path used to call ``read_part`` -- which always
    # fully decompresses an entry via ``ZipFile.read`` -- just to slice the
    # first 4096/120 bytes off the result. A small compressed part can
    # inflate to hundreds of megabytes (a 162 KB docx blew up to ~492 MB
    # RSS); ``read_head`` streams through ``ZipFile.open`` and stops as
    # soon as it has the bounded prefix this scan actually needs, in both
    # branches below, so the whole part is never materialized.
    mc_ignorable: Dict[str, str] = {}
    declarations: Dict[str, str] = {}
    for part in pkg.parts.values():
        if not part.is_xml:
            continue
        wants_declaration = part.kind in (PartKind.DOCUMENT, PartKind.SETTINGS, PartKind.DOC_PROPS)
        cached_root = pkg.cached_xml_of(part.name)
        if cached_root is not None:
            ignorable = cached_root.get(f"{{{NS['mc']}}}Ignorable")
            if ignorable:
                mc_ignorable[part.name] = ignorable
            if wants_declaration:
                try:
                    declarations[part.name] = _xml_declaration_head(pkg.read_head(part.name, 120))
                except Exception:
                    pass
            continue
        try:
            head = pkg.read_head(part.name, 4096)
        except Exception:
            continue
        match = _MC_IGNORABLE_RE.search(head)
        if match:
            mc_ignorable[part.name] = match.group(1).decode("utf-8", "replace")
        if wants_declaration:
            declarations[part.name] = _xml_declaration_head(head[:120])
    fingerprint.mc_ignorable = mc_ignorable
    fingerprint.xml_declarations = {k: v for k, v in declarations.items() if v}

    theme_parts = pkg.parts_of_kind(PartKind.THEME)
    if theme_parts:
        theme_root = pkg.xml_of(theme_parts[0].name)
        if theme_root is not None:
            fingerprint.theme_family = theme_root.get("name")
            evidence.append(theme_parts[0].name)

    styles_root = pkg.xml_of("word/styles.xml")
    if styles_root is not None:
        latent = styles_root.find(f"{{{NS['w']}}}latentStyles")
        if latent is not None:
            fingerprint.latent_styles_count = len(latent)

    font_table = pkg.part("word/fontTable.xml")
    if font_table is not None:
        fingerprint.font_table_size = font_table.size
    fingerprint.embedded_fonts = len(pkg.parts_with_prefix("word/fonts/"))

    create_systems = sorted({p.zip_meta.create_system for p in pkg.parts.values()})
    create_versions = sorted({p.zip_meta.create_version for p in pkg.parts.values()})
    fingerprint.zip_producer = {
        "create_systems": create_systems,
        "create_versions": create_versions,
        "entry_dates": sorted({
            "%04d-%02d-%02d" % p.zip_meta.date_time[:3] for p in pkg.parts.values()
        })[:10],
    }
    if create_systems:
        # ZIP create_system 0 = MS-DOS/Windows, 3 = Unix.
        fingerprint.os_guess = {0: "windows", 3: "unix"}.get(create_systems[0])
    fingerprint.producer_guess = fingerprint.application
    # F8: a real enum instead of ad hoc strings. An explicit Application
    # string read verbatim is HIGH confidence; other evidence with no
    # Application string is MEDIUM (inferred); nothing found is LOW.
    if fingerprint.application:
        fingerprint.confidence = FingerprintConfidence.HIGH
    elif evidence:
        fingerprint.confidence = FingerprintConfidence.MEDIUM
    else:
        fingerprint.confidence = FingerprintConfidence.LOW
    fingerprint.evidence = evidence
    return fingerprint


#: Matches the ``mc:Ignorable="..."`` attribute directly in raw bytes, so a
#: part nothing else needs never has to be fully parsed just for this (F12).
_MC_IGNORABLE_RE = re.compile(rb'mc:Ignorable\s*=\s*"([^"]*)"')


def _xml_declaration_head(head: bytes) -> str:
    """The literal ``<?xml ... ?>`` declaration from a part's first bytes."""
    if not head.startswith(b"<?xml"):
        return ""
    end = head.find(b"?>")
    return head[: end + 2].decode("utf-8", "replace") if end != -1 else ""


def build_inventory(
    input_path: str,
    output_path: Optional[str],
    settings: MetadataCleaningSettings,
    *,
    mode: str = "inspect",
    warnings: Optional[List[Dict[str, Any]]] = None,
    forensic_findings: Optional[List[Dict[str, Any]]] = None,
    actions: Optional[Iterable[ScrubAction]] = None,
    registry: Optional[ProbeRegistry] = None,
    preset: Optional[str] = None,
    marcut_version: Optional[str] = None,
    output_display_path: Optional[str] = None,
    integrity: Optional[Dict[str, Any]] = None,
    export_index: Optional[Dict[str, Dict[str, str]]] = None,
) -> MetadataInventory:
    """Build the inventory for one document.

    ``mode`` is ``"inspect"`` (input only) or ``"scrub"`` (input + output,
    with before/after pairing). ``actions`` is the ``ScrubAction`` trail from
    ``MetadataHardener``/``rewrite_docx_zip``; it refines an observation's
    action but never invents one.

    ``integrity`` is the already-computed
    ``opc.validate.IntegrityResult.as_inventory_dict()`` for this run; the
    pipeline owns validation because it alone knows the baseline (the input's
    pre-existing issues) and what to do about a new error, so the builder
    only carries the result it is handed.

    ``output_path`` names where the output's bytes live right now, which a
    caller mid-transactional-write may point at a temp file; the inventory
    (F1) never stores that path (or ``input_path``'s), only each file's
    basename and sha256, and uses ``output_display_path`` (defaulting to
    ``output_path``) for the basename so a temp path never leaks into the
    report even transiently.
    """
    inventory_mode = InventoryMode(mode)
    budgets = Budgets()
    inventory_warnings: List[Dict[str, Any]] = list(warnings or [])

    def warn(code: str, message: str, details: str = "") -> None:
        entry: Dict[str, Any] = {"code": code, "message": message}
        if details:
            entry["details"] = details
        inventory_warnings.append(entry)

    registry = registry if registry is not None else REGISTRY
    ctx = InspectContext(
        settings=settings,
        warnings=inventory_warnings,
        max_samples=budgets.max_samples,
        max_string_chars=budgets.max_string_chars,
        max_excerpt_chars=budgets.max_excerpt_chars,
    )
    action_index: Dict[str, List[ScrubAction]] = {}
    for action in actions or ():
        action_index.setdefault(action.probe_id, []).append(action)
    _warn_unmatched_scrub_actions(actions or (), registry, warn)

    def actions_for_spec(spec_id: str) -> List[ScrubAction]:
        """Every recorded action whose probe id matches ``spec_id``.

        F2: ``MetadataHardener`` records some actions at a coarser
        granularity than the probe registry -- e.g. ``docprops.core`` for
        every ``docprops.core.<field>`` probe -- because one hardening pass
        scrubs the whole part at once. An exact-key lookup only ever finds
        actions recorded under the full probe id, so a coarse-grained
        ``Action.FAILED`` never reached the finer-grained observations and
        ``_derive_action`` fell back to comparing before/after instead. A
        recorded id is treated as covering ``spec_id`` when it equals it or
        is one of its dotted prefixes (``docprops.core`` covers
        ``docprops.core.creator``, but not vice versa).
        """
        found = list(action_index.get(spec_id, ()))
        parts = spec_id.split(".")
        for i in range(1, len(parts)):
            prefix = ".".join(parts[:i])
            if prefix != spec_id:
                found.extend(action_index.get(prefix, ()))
        return found

    collector = _Collector(budgets)
    observations: List[Observation] = []
    deep_explorer_enabled = _env_enabled("MARCUT_ENABLE_DEEP_EXPLORER")

    # Coverage gap C: an Office-encrypted document is a Compound File, not a
    # ZIP, so no probe can open it; a ZIP whose entries carry the encryption
    # flag lists but refuses every read. Say so -- one observation, one
    # warning -- instead of failing the whole build on the first read.
    encryption = detect_encryption(input_path)
    if encryption is not None:
        return _encrypted_inventory(
            input_path, encryption, settings, mode=inventory_mode, warn=warn,
            warnings=inventory_warnings, preset=preset,
            marcut_version=marcut_version, integrity=integrity, budgets=budgets,
        )

    with OpcPackage.open(input_path) as pre_pkg, pre_pkg.pinned_parts(pre_pkg.memoizable_parts()):
        # N4: pinning the story/settings/styles parts for the whole pass
        # means every probe's ``xml_of`` call, plus the software-fingerprint
        # scan's, reuses the one parse of a part like ``document.xml``
        # instead of re-decompressing and re-parsing it on every single
        # call once it exceeds the 2 MiB default part-cache cap.
        before_findings = _inspect_all(pre_pkg, registry, ctx)
        package_pre = _package_side(
            pre_pkg, budgets, warn,
            deep_explorer_enabled=deep_explorer_enabled,
            export_paths=(export_index or {}).get("pre"),
        )
        fingerprint = _software_fingerprint(pre_pkg)
        fingerprint.evidence.extend(_embedded_software_evidence(before_findings))
        _warn_oversized_parts(pre_pkg, warn)
        # P7: the session map is built from the *pre* package -- the whole
        # point is what the input reveals, and a scrubbed output has no
        # rsids left to map. ``sessions.build_session_map`` memoizes per
        # package, so the probe's own ``inspect`` above shared this walk.
        session_map = build_session_map(pre_pkg, ctx)
        # F6: the correlation collector and the forensic heuristics see
        # every session; only the list the report ships is capped.
        sessions_reported = _cap_sessions(session_map, budgets, warn)

        post_pkg = None
        after_findings: Dict[str, List[ProbeFinding]] = {}
        package_post = None
        diff = None
        residuals: List[Residual] = []
        heuristics: List[Dict[str, Any]] = []
        residual_scan: Dict[str, Any] = {"performed": False, "reason": "no output package"}
        try:
            if inventory_mode is InventoryMode.SCRUB and output_path and os.path.exists(output_path):
                post_pkg = OpcPackage.open(output_path)
                with post_pkg.pinned_parts(post_pkg.memoizable_parts()):
                    after_findings = _inspect_all(post_pkg, registry, ctx)
                    package_post = _package_side(
                        post_pkg, budgets, warn,
                        deep_explorer_enabled=deep_explorer_enabled,
                        export_paths=(export_index or {}).get("post"),
                    )
                    diff = diff_packages(pre_pkg, post_pkg)
                    _warn_oversized_parts(post_pkg, warn)

            observations = _build_observations(
                registry=registry,
                mode=inventory_mode,
                settings=settings,
                before_findings=before_findings,
                after_findings=after_findings,
                actions_for_spec=actions_for_spec,
                collector=collector,
                budgets=budgets,
                warn=warn,
            )

            # F5: rsids last. A document with two thousand editing
            # sessions carries two thousand rsids, which would otherwise
            # take the whole correlation-id cap before a single document
            # id, tenant id or theme id reached it.
            _collect_session_correlations(session_map, collector)

            # P7: package-level forensic heuristics, which need both the
            # input package and the identities the observation pass just
            # collected from it.
            heuristics = probe_forensic_findings(
                pre_pkg, session_map=session_map, identities=collector.identities,
            )

            # P7: the residual scan. Tokens come from what the *input*
            # revealed (identities, locations, correlation ids and the
            # identity-category observations, all now populated); the scan
            # runs over the *output* package. Inspect mode has no output to
            # scan, so it reports the scan as not performed.
            if post_pkg is not None:
                residuals, residual_scan = _run_residual_scan(
                    post_pkg,
                    settings=settings,
                    identities=collector.identities,
                    locations=collector.locations,
                    correlation_ids=collector.correlation_ids,
                    observations=observations,
                    budgets=budgets,
                    warn=warn,
                )
        finally:
            if post_pkg is not None:
                post_pkg.close()

    observations_truncated = False
    if budgets.max_observations and len(observations) > budgets.max_observations:
        warn(
            "INVENTORY_OBSERVATIONS_TRUNCATED",
            "The observation list was truncated to keep the inventory within budget.",
            f"{len(observations)} observations > {budgets.max_observations}",
        )
        observations = observations[: budgets.max_observations]
        observations_truncated = True

    if collector.leaks_truncated:
        warn(
            "INVENTORY_LEAKS_TRUNCATED",
            "The content-leakage list was truncated to keep the inventory within budget.",
            f"limit {budgets.max_leaks} entries",
        )

    if collector.correlations_truncated:
        warn(
            "INVENTORY_CORRELATION_IDS_TRUNCATED",
            "The correlation-id list was truncated to keep the inventory within budget.",
            f"limit {budgets.max_correlation_ids} identifiers",
        )

    if collector.timeline_truncated:
        warn(
            "INVENTORY_TIMELINE_TRUNCATED",
            "The timeline was truncated to keep the inventory within budget.",
            f"limit {budgets.max_timeline} events",
        )

    inventory = MetadataInventory(
        mode=inventory_mode,
        document=DocumentInfo(
            input=_file_ref(input_path),
            output=(
                _file_ref(output_path, display_path=output_display_path)
                if inventory_mode is InventoryMode.SCRUB else None
            ),
            preset=preset,
            settings={
                name: bool(getattr(settings, name))
                for name in sorted(vars(settings)) if name.startswith("clean_")
            },
            generated_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
            # F18: fall back to the package's own version rather than
            # leaving this null when a caller does not pass one explicitly
            # (``_attach_inventory`` always does; direct callers -- tests,
            # ``marcut inspect`` -- get it for free here).
            marcut_version=marcut_version or _package_version(),
        ),
        observations=observations,
        observations_truncated=observations_truncated,
        identities=collector.identities,
        timeline=collector.timeline,
        locations=collector.locations,
        software_fingerprint=fingerprint,
        sessions=sessions_reported,
        content_leakage=collector.content_leakage,
        correlation_ids=collector.correlation_ids,
        package=PackageInventory(pre=package_pre, post=package_post),
        diff=diff,
        integrity=integrity,
        residuals=residuals,
        residual_scan=residual_scan,
        warnings=inventory_warnings,
        forensic_findings=_forensic_findings_for_inventory(
            _with_residual_finding(
                list(forensic_findings or []) + heuristics, residuals
            )
        ),
        budgets=budgets.as_dict(),
    )
    _apply_byte_budget(inventory, budgets)
    return inventory


def _encrypted_inventory(
    input_path: str,
    encryption,
    settings: MetadataCleaningSettings,
    *,
    mode: InventoryMode,
    warn,
    warnings: List[Dict[str, Any]],
    preset: Optional[str],
    marcut_version: Optional[str],
    integrity: Optional[Dict[str, Any]],
    budgets: Budgets,
) -> MetadataInventory:
    """The inventory of a package Marcut cannot open: the encryption
    observation, the ``PACKAGE_ENCRYPTED`` warning, an empty part list, and
    whatever integrity result the caller computed (``ZIP_UNREADABLE``,
    pre-existing). Nothing else can be said about ciphertext."""
    from .probes.container import ENCRYPTION_PROBE, encryption_finding

    warn(
        "PACKAGE_ENCRYPTED",
        "The document is password-protected; its parts are ciphertext and "
        "were not inspected. Remove the password in Word and run again.",
        encryption.summary(),
    )
    spec = ENCRYPTION_PROBE.spec
    finding = encryption_finding(encryption)
    observation = Observation(
        id=observation_id(1),
        probe_id=spec.id,
        surface=spec.surface,
        category=finding.category or spec.category,
        severity=finding.severity or spec.default_severity,
        part=None,
        locator=Locator(kind=finding.locator_kind, value=finding.locator_value),
        before=finding.before,
        after=None,
        count=finding.count,
        samples=[],
        action=Action.REPORT_ONLY,
        setting=None,
        setting_enabled=None,
        evidence=finding.evidence[: budgets.max_samples * 4],
        glossary_key=spec.glossary_key,
        explanation=finding.explanation or spec.explanation,
    )
    try:
        total_bytes = os.path.getsize(input_path)
    except OSError:
        total_bytes = 0
    inventory = MetadataInventory(
        mode=mode,
        document=DocumentInfo(
            input=_file_ref(input_path),
            output=None,
            preset=preset,
            settings={
                name: bool(getattr(settings, name))
                for name in sorted(vars(settings)) if name.startswith("clean_")
            },
            generated_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
            marcut_version=marcut_version or _package_version(),
        ),
        observations=[observation],
        software_fingerprint=SoftwareFingerprint(),
        package=PackageInventory(pre=PackageSide(parts=[], part_count=0, total_bytes=total_bytes)),
        integrity=integrity,
        residual_scan={"performed": False, "reason": "package is encrypted"},
        warnings=warnings,
        budgets=budgets.as_dict(),
    )
    return inventory


def merge_forensic_findings(
    inventory: MetadataInventory,
    findings: Optional[List[Dict[str, Any]]],
) -> None:
    """Prepend the pipeline's own heuristics to an already-built inventory.

    P8 inverted the order the two used to run in. The pipeline's forensic
    heuristics used to read ``_read_metadata_values``'s flat dict, so they
    ran before the inventory was built and were handed to
    ``build_inventory`` as ``forensic_findings``. They read the inventory
    now, so they cannot run until it exists -- and this is how their
    findings get back into it, normalized the same way and in the same
    position (ahead of the package-level probe heuristics) as before.

    The byte budget has already been applied at this point; a handful of
    short findings is well inside its slack, and shrinking again over them
    would drop observations for no benefit.
    """
    carried = _forensic_findings_for_inventory(findings)
    if not carried:
        return
    inventory.forensic_findings = [
        ForensicFinding(**finding) for finding in carried
    ] + list(inventory.forensic_findings)


def _session_has_coverage(session) -> bool:
    """Did this session actually write anything the map can point at?"""
    return bool(session.paragraph_count or session.char_count)


def _cap_sessions(session_map, budgets: Budgets, warn):
    """The session list the inventory ships, bounded by its own budget (F6).

    ``sessions[]`` was the one P7 list with no cap of its own, and on a
    heavily edited document it is most of the JSON -- one entry per rsid,
    thousands of them, the great majority owning no text at all. Sessions
    with coverage are kept first (they are what the paragraph strip points
    at), then the rest in index order; indices are never renumbered, so
    ``paragraph_sessions_rle`` stays valid either way.
    """
    if session_map is None:
        return session_map
    limit = budgets.max_sessions
    sessions = session_map.sessions
    if not limit or len(sessions) <= limit:
        return session_map
    ordered = sorted(
        sessions, key=lambda session: (not _session_has_coverage(session), session.index)
    )
    kept = sorted(ordered[:limit], key=lambda session: session.index)
    warn(
        "INVENTORY_SESSIONS_TRUNCATED",
        "The session list was truncated to keep the inventory within budget.",
        f"{len(sessions)} sessions > {limit}",
    )
    return session_map.model_copy(update={"sessions": kept, "truncated": True})


def _collect_session_correlations(session_map, collector: "_Collector") -> None:
    """One ``CorrelationId`` per rsid (P7).

    An rsid is a correlation identifier in the strictest sense: two
    documents that share one were edited in the same Word session, which
    ties them together even when nothing else in either package does.
    """
    if session_map is None:
        return
    # F5: at most half the cap, so the rsids of a heavily edited document
    # cannot starve every other kind of correlation id. ``rsidRoot`` is
    # the one that identifies the *document*, so it goes first and is
    # always kept.
    limit = collector.budgets.max_correlation_ids
    rsid_budget = max(1, limit // 2) if limit else 0
    ordered = sorted(
        session_map.sessions, key=lambda session: (not session.is_root, session.index)
    )
    added = 0
    for session in ordered:
        if rsid_budget and added >= rsid_budget:
            collector.correlations_truncated = True
            break
        if collector.add_correlation(
            "rsid_root" if session.is_root else "rsid",
            session.rsid,
            "sessions.rsid_map",
        ) is not None:
            added += 1


def _run_residual_scan(
    post_pkg: OpcPackage,
    *,
    settings: MetadataCleaningSettings,
    identities: List[Identity],
    locations: List[Location],
    correlation_ids: List[CorrelationId],
    observations: List[Observation],
    budgets: Budgets,
    warn,
) -> Tuple[List[Residual], Dict[str, Any]]:
    """Build the token set from the pre-scrub findings and scan the output.

    Wrapped so a scan failure degrades to "not performed" with a warning
    rather than failing a scrub that otherwise succeeded -- the scan is a
    verification pass, never a gate on producing the document.
    """
    from .residuals import ResidualLimits, build_token_set, scan_residuals

    sources = types.SimpleNamespace(
        identities=identities,
        locations=locations,
        correlation_ids=correlation_ids,
        observations=observations,
    )
    try:
        tokens = build_token_set(sources, settings)
        return scan_residuals(
            post_pkg,
            tokens,
            limits=ResidualLimits.from_env(max_residuals=budgets.max_residuals),
            warn=warn,
        )
    except Exception as exc:
        warn(
            "RESIDUAL_SCAN_FAILED",
            "The residual identity-token scan could not be completed.",
            str(exc),
        )
        return [], {"performed": False, "reason": "scan failed"}


def _with_residual_finding(
    forensic_findings: Optional[List[Dict[str, Any]]],
    residuals: List[Residual],
) -> List[Dict[str, Any]]:
    """Append ``RESIDUAL_AFTER_SCRUB`` to the caller's findings, if earned."""
    from .residuals import residual_forensic_finding

    findings = list(forensic_findings or [])
    finding = residual_forensic_finding(residuals)
    if finding is not None:
        findings.append(finding)
    return findings


def _default_explanation(
    surface: str,
    value: Any,
    action: Action,
    setting: Optional[str],
    setting_enabled: Optional[bool],
    locator: Optional[str] = None,
) -> str:
    """A one-sentence, human-readable fallback for ``Observation.explanation``
    (F20) when neither the finding nor its ``ProbeSpec`` supplied one:
    names the surface, what it held (when short enough to quote), and what
    happened to it -- or, in inspect mode, what the current settings would
    do to it.

    Nit: several probes share one coarse ``spec.surface`` across many
    observations -- ``docprops.app.statistics`` alone emits up to eight
    (Words/Characters/CharactersWithSpaces/Lines/Paragraphs/Pages/
    HeadingPairs/TitlesOfParts), all reporting "document statistics". If
    two of those happen to hold the same value (two counts both "0", say),
    the ``named`` clause doesn't disambiguate them either, and the fallback
    sentence reads identically for observations about different fields.
    ``locator`` (the finding's own locator value, e.g. ``ep:Words``) is
    folded in whenever it says something the surface alone does not.
    """
    named = ""
    if isinstance(value, str) and value and len(value) <= 80:
        named = f" named '{value}'"

    surface_phrase = surface
    if locator and locator != surface:
        surface_phrase = f"{surface} ({locator})"

    if action is Action.REPORT_ONLY:
        if setting_enabled is True:
            return f"{surface_phrase}{named} is present and would be cleaned by the current settings."
        if setting_enabled is False:
            return f"{surface_phrase}{named} is present and would be preserved by the current settings."
        return f"{surface_phrase}{named} is present."
    if action is Action.REMOVED:
        return f"{surface_phrase}{named} was removed."
    if action is Action.REPLACED:
        return f"{surface_phrase}{named} was replaced."
    if action is Action.ANONYMIZED:
        return f"{surface_phrase}{named} was anonymized."
    if action is Action.PRESERVED:
        if setting_enabled is False and setting:
            return f"{surface_phrase}{named} was preserved because '{setting}' is off."
        return f"{surface_phrase}{named} was preserved."
    if action is Action.INTRODUCED:
        return f"{surface_phrase}{named} is newly present in the output."
    if action is Action.FAILED:
        return f"Cleaning {surface_phrase} failed during scrubbing."
    if action is Action.UNSUPPORTED:
        return f"{surface_phrase} could not be processed by this build."
    return f"{surface_phrase}{named}."


def _default_evidence(finding: ProbeFinding) -> List[str]:
    """Cheap fallback evidence (F20) -- the locator and how many matches --
    for a finding whose probe did not attach anything cheaper/more specific.
    """
    evidence: List[str] = []
    if finding.locator_value:
        evidence.append(finding.locator_value)
    if finding.count:
        evidence.append(f"count={finding.count}")
    return evidence


def _warn_unmatched_scrub_actions(
    actions: Iterable[ScrubAction], registry: ProbeRegistry, warn
) -> None:
    """F2/N4(c): a recorded ``ScrubAction`` is consumable only if its
    ``probe_id`` is a real registry spec id, or a dotted prefix of one --
    the same test ``actions_for_spec`` (above) uses to pair an action with
    an observation. An action recorded under anything else (a typo, a
    probe id that was renamed or retired, a made-up coarse id) silently
    vanishes: it never reaches any observation's action/evidence. Warn
    once, naming every such probe id, instead of leaving that failure mode
    invisible.
    """
    spec_ids = {spec.id for spec in registry.specs}
    unmatched = set()
    for action in actions:
        probe_id = action.probe_id
        if probe_id in spec_ids:
            continue
        if any(spec_id.startswith(probe_id + ".") for spec_id in spec_ids):
            continue
        unmatched.add(probe_id)
    if unmatched:
        warn(
            "SCRUB_ACTION_UNMATCHED",
            "One or more recorded scrub actions matched no probe in the registry "
            "and could not be attached to any observation.",
            ", ".join(sorted(unmatched)),
        )


def _disambiguated_keys(
    findings: List[ProbeFinding], probe_id: str
) -> Dict[Tuple[str, str, str], ProbeFinding]:
    """Key findings by ``ProbeFinding.key()``, disambiguating collisions.

    F10: two findings from the same probe can legitimately share
    ``(probe_id, part, locator)`` -- e.g. a probe that emits one finding per
    matching element but reuses a part-level locator. A plain dict
    comprehension silently keeps only the last one; every earlier finding
    (and its before/after pairing) vanished without a trace. Repeated keys
    are now suffixed with an occurrence index so every finding survives and
    still pairs with its counterpart on the other side, position for
    position, when both sides repeat the same locator the same number of
    times.
    """
    seen: Dict[Tuple[str, str, str], int] = {}
    keyed: Dict[Tuple[str, str, str], ProbeFinding] = {}
    for finding in findings:
        base = finding.key(probe_id)
        index = seen.get(base, 0)
        seen[base] = index + 1
        key = base if index == 0 else (base[0], base[1], f"{base[2]}#{index}")
        keyed[key] = finding
    return keyed


def _build_observations(
    *,
    registry: ProbeRegistry,
    mode: InventoryMode,
    settings: MetadataCleaningSettings,
    before_findings: Dict[str, List[ProbeFinding]],
    after_findings: Dict[str, List[ProbeFinding]],
    actions_for_spec,
    collector: _Collector,
    budgets: Budgets,
    warn,
) -> List[Observation]:
    observations: List[Observation] = []
    for probe in registry.inspectable():
        spec = probe.spec
        before_by_key = _disambiguated_keys(before_findings.get(spec.id, []), spec.id)
        after_by_key = _disambiguated_keys(after_findings.get(spec.id, []), spec.id)
        scrub_actions = actions_for_spec(spec.id)

        for key in list(before_by_key) + [k for k in after_by_key if k not in before_by_key]:
            before = before_by_key.get(key)
            after = after_by_key.get(key)
            source = before or after
            if source is None:
                continue
            # P8-F1: a finding may name the governing setting itself, which
            # is the only way a probe owning several settings
            # (``media.image_metadata``: ``clean_image_exif`` and
            # ``replace_unparseable_media``) can say which one this
            # observation is about. ``spec.setting`` is ``None`` there, and
            # an observation with no setting is indistinguishable from a
            # report-only one downstream.
            setting = source.setting or spec.setting
            setting_enabled = bool(getattr(settings, setting)) if setting else None
            # N9: a part can carry more than one recorded action for the same
            # spec (e.g. a partial success followed by a failure, or several
            # settings attributed to the same legacy-chain part, N4(b)).
            # Taking the first one arbitrarily could hide a real FAILED
            # behind an earlier REMOVED/REPLACED; prefer FAILED when one is
            # present among the matches.
            candidates = [a for a in scrub_actions if a.part in (None, source.part)]
            matching_action = next(
                (a for a in candidates if a.action is Action.FAILED),
                candidates[0] if candidates else None,
            )
            action = _derive_action(
                mode=mode,
                before=before,
                after=after,
                scrub_action=matching_action,
            )
            if (
                mode is InventoryMode.SCRUB
                and action is Action.PRESERVED
                and setting_enabled
            ):
                warn(
                    "SCRUB_NO_EFFECT",
                    f"'{setting}' is enabled but {spec.surface} is unchanged after scrubbing.",
                    f"probe={spec.id} part={source.part or '-'}",
                )

            role = _IDENTITY_ROLE_BY_PROBE.get(spec.id)
            identity_refs = [
                ref for kind, value in (before or source).identity_values
                if (ref := collector.add_identity(kind, value, spec.id, role))
            ]
            timeline_refs = [
                ref for kind, value, actor in (
                    _timeline_entry(entry) for entry in (before or source).timeline_values
                )
                if (ref := collector.add_timeline(kind, value, spec.id, actor))
            ]
            location_refs = [
                ref for value in (before or source).location_values
                if (ref := collector.add_location(value, spec.id))
            ]
            for kind, value in (before or source).correlation_values:
                collector.add_correlation(kind, value, spec.id)
            for kind, excerpt, scanned in (before or source).leak_values:
                collector.add_leak(
                    kind, excerpt, part=source.part, source=spec.id,
                    scanned=scanned, action=action,
                )

            observations.append(Observation(
                id=observation_id(len(observations) + 1),
                probe_id=spec.id,
                surface=spec.surface,
                category=source.category or spec.category,
                severity=source.severity or spec.default_severity,
                part=source.part,
                locator=Locator(
                    kind=source.locator_kind,
                    value=source.locator_value or (source.part or spec.surface),
                    nested_path=source.nested_path,
                ),
                before=before.before if before is not None else None,
                after=after.before if after is not None else None,
                count=source.count,
                samples=source.samples[: budgets.max_samples],
                action=action,
                setting=setting,
                setting_enabled=setting_enabled,
                evidence=source.evidence or _default_evidence(source),
                glossary_key=spec.glossary_key,
                explanation=source.explanation or spec.explanation or _default_explanation(
                    spec.surface,
                    before.before if before is not None else (after.before if after is not None else None),
                    action,
                    setting,
                    setting_enabled,
                    locator=source.locator_value or None,
                ),
                identity_refs=identity_refs,
                timeline_refs=timeline_refs,
                location_refs=location_refs,
            ))

    observations = sort_observations(observations)
    for index, observation in enumerate(observations, start=1):
        observation.id = observation_id(index)
    return observations


def _inventory_bytes(inventory: MetadataInventory) -> int:
    return len(json.dumps(inventory.model_dump(mode="json"), default=str).encode("utf-8"))


def _cheap_size_estimate(inventory: MetadataInventory) -> int:
    """A fast estimate of the inventory's serialized size (F12/N1), without
    a ``model_dump``/``json.dumps`` pass. Used only to skip that expensive
    full serialization in the common case where the inventory is obviously
    nowhere near the byte budget.

    N1: a fixed per-item guess (400 bytes/observation) is not conservative
    when an observation's actual content dwarfs that guess -- 20 samples of
    20 KB each is 400 KB, a thousand times the guess, so a 10 MB inventory
    could ship against a 4 MB budget with no shrink and no warning. This
    sums the ``len()`` of every string an observation actually carries
    (before/after/samples/evidence/explanation) plus a fixed per-item
    overhead for the surrounding JSON structure (keys, punctuation, the
    other scalar fields), so the estimate tracks real content size instead
    of a guess that ignores it. It still undercounts JSON string escaping
    and Unicode encoding, which is why the caller doubles it before
    comparing against the budget.
    """
    def _len(value: Any) -> int:
        return len(value) if isinstance(value, str) else len(str(value)) if value is not None else 0

    total = 0
    for obs in inventory.observations:
        total += _len(obs.before) + _len(obs.after) + _len(obs.explanation)
        for sample in obs.samples:
            total += _len(sample)
        for item in obs.evidence:
            total += _len(item)
        total += 200  # per-item structural overhead: id, keys, enums, refs

    parts = 0
    for side in (inventory.package.pre, inventory.package.post):
        if side is not None:
            parts += len(side.parts)
            # N5: a flat 150 bytes/part ignores ``text_excerpt`` -- under
            # the deep explorer it can hold up to ``max_excerpt_chars``
            # (2000) characters per part, on both sides, which the flat
            # guess undercounts by orders of magnitude on a part-heavy
            # document.
            for part in side.parts:
                total += _len(part.text_excerpt)
    total += (
        parts * 150
        + len(inventory.timeline) * 150
        + len(inventory.identities) * 150
        + len(inventory.locations) * 150
    )
    return total


def _apply_byte_budget(inventory: MetadataInventory, budgets: Budgets) -> None:
    """Shrink the inventory until it fits ``MARCUT_INVENTORY_MAX_BYTES``.

    Drop order (least to most informative, per the design doc's Q3
    resolution): per-part ZIP metadata and text excerpts (N5); samples on
    observations below ``medium`` severity; session ``paragraph_refs`` (a
    no-op until sessions ship in P7, but the order is fixed here once);
    observations below ``medium`` severity, entirely; and finally every
    remaining sample. If
    the inventory is still over budget after all of that, F13 says so with
    a distinct terminal warning rather than silently shipping it oversized.

    Warnings go straight onto the model: pydantic copied the builder's
    warnings list when the model was constructed, so appending to that list
    here would be silently lost.
    """

    def warn(code: str, message: str) -> None:
        inventory.warnings.append({"code": code, "message": message})

    if not budgets.max_bytes:
        return
    # F12: skip the expensive full ``json.dumps`` pass entirely when a
    # cheap, deliberately generous estimate is nowhere near the budget --
    # the 2x margin means only an inventory that could plausibly be at
    # least half the budget ever pays for real measurement.
    if _cheap_size_estimate(inventory) * 2 <= budgets.max_bytes:
        return
    if _inventory_bytes(inventory) <= budgets.max_bytes:
        return

    # 1. Per-part ZIP metadata and text excerpts (N5: excerpts can carry
    #    far more bytes than the ZIP metadata they are dropped alongside).
    for side in (inventory.package.pre, inventory.package.post):
        if side is None:
            continue
        for part in side.parts:
            part.zip = {}
            part.text_excerpt = None
    warn(
        "INVENTORY_BUDGET_DROPPED_ZIP_METADATA",
        "Per-part ZIP metadata and text excerpts were dropped to keep the inventory "
        "within its byte budget.",
    )
    if _inventory_bytes(inventory) <= budgets.max_bytes:
        return

    below_medium = SEVERITY_ORDER[Severity.MEDIUM.value]

    # 2. Samples on the least severe observations first.
    dropped_low_samples = False
    for observation in inventory.observations:
        if SEVERITY_ORDER.get(observation.severity.value, 99) > below_medium and observation.samples:
            observation.samples = []
            dropped_low_samples = True
    if dropped_low_samples:
        warn(
            "INVENTORY_BUDGET_DROPPED_LOW_SEVERITY_SAMPLES",
            "Samples on low-severity observations were dropped to keep the inventory "
            "within its byte budget.",
        )
    if _inventory_bytes(inventory) <= budgets.max_bytes:
        return

    # 3. Session paragraph_refs and excerpt samples (P7). The strip
    # (``paragraph_sessions_rle``) is what the explorer actually paints and
    # is orders of magnitude smaller, so it survives both.
    if inventory.sessions is not None and inventory.sessions.sessions:
        dropped_refs = False
        if inventory.sessions.samples:
            inventory.sessions.samples = []
            inventory.sessions.truncated = True
            dropped_refs = True
        for session in inventory.sessions.sessions:
            if session.paragraph_refs:
                session.paragraph_refs = []
                dropped_refs = True
        if dropped_refs:
            warn(
                "INVENTORY_BUDGET_DROPPED_PARAGRAPH_REFS",
                "Session paragraph references were dropped to keep the inventory "
                "within its byte budget.",
            )
        if _inventory_bytes(inventory) <= budgets.max_bytes:
            return

    # 4. Sessions that wrote nothing (F6). They are the bulk of the map on
    # a heavily edited document and the paragraph strip never points at
    # them, so they go before any observation does.
    if inventory.sessions is not None and inventory.sessions.sessions:
        kept_sessions = [
            session for session in inventory.sessions.sessions
            if _session_has_coverage(session)
        ]
        if len(kept_sessions) != len(inventory.sessions.sessions):
            inventory.sessions.sessions = kept_sessions
            inventory.sessions.truncated = True
            warn(
                "INVENTORY_BUDGET_DROPPED_SESSIONS",
                "Sessions with no paragraph or character coverage were dropped to "
                "keep the inventory within its byte budget.",
            )
        if _inventory_bytes(inventory) <= budgets.max_bytes:
            return

    # 5. Observations below medium severity, entirely.
    kept = [
        obs for obs in inventory.observations
        if SEVERITY_ORDER.get(obs.severity.value, 99) <= below_medium
    ]
    if len(kept) != len(inventory.observations):
        inventory.observations = kept
        inventory.observations_truncated = True
        warn(
            "INVENTORY_BUDGET_DROPPED_OBSERVATIONS",
            "Low-severity observations were dropped to keep the inventory within its byte budget.",
        )
    if _inventory_bytes(inventory) <= budgets.max_bytes:
        return

    # 6. Every remaining sample, medium severity and above included.
    dropped_remaining_samples = False
    for observation in inventory.observations:
        if observation.samples:
            observation.samples = []
            dropped_remaining_samples = True
    if dropped_remaining_samples:
        warn(
            "INVENTORY_BUDGET_DROPPED_SAMPLES",
            "Observation samples were dropped to keep the inventory within its byte budget.",
        )
    if _inventory_bytes(inventory) <= budgets.max_bytes:
        return

    # F13: nothing left to drop that would actually shrink the payload much
    # further without losing the observations/timeline/identities
    # themselves -- say so distinctly instead of silently shipping an
    # inventory that is still over budget.
    warn(
        "INVENTORY_OVER_BUDGET",
        "The inventory still exceeds its byte budget after every reduction step.",
    )
