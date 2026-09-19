"""Build the v2 metadata inventory from the probe registry.

``build_inventory`` runs every probe's ``inspect`` over the input package
(and, for a scrub run, over the output package too), pairs the two sides by
probe id + locator, derives each observation's ``action`` from the settings,
the before/after comparison and the ``ScrubAction`` trail, and aggregates
the cross-cutting views the explorer shows: identities, timeline, locations,
the software fingerprint, the package part list and the package diff.

Sessions, residuals, integrity, content leakage and correlation ids are
later phases; their fields are present and empty here so the contract is
frozen from the start (docs/design/metadata_inventory_v2.md).

Budgets are enforced on the way out, not on the way in: every cap emits a
warning when it bites, so a truncated inventory is never silently short.
"""

from __future__ import annotations

import datetime
import json
import os
from typing import Any, Dict, Iterable, List, Optional, Tuple

from ..inventory_schema import (
    SEVERITY_ORDER,
    Action,
    Category,
    ContentLeak,
    CorrelationId,
    DocumentInfo,
    Identity,
    IdentityConfidence,
    IdentityKind,
    InventoryMode,
    Location,
    LocationKind,
    Locator,
    LocatorKind,
    MetadataInventory,
    Observation,
    PackageInventory,
    PackagePart,
    PackageSide,
    Severity,
    SoftwareFingerprint,
    TimePrecision,
    TimelineEvent,
    TimelineKind,
    observation_id,
    sort_observations,
)
from .opc.diff import diff_packages
from .opc.package import OpcPackage, PartKind
from .probes._util import APP_PART, NS, SETTINGS_PART
from .probes.base import InspectContext, ProbeFinding, ScrubAction
from .probes.registry import REGISTRY, ProbeRegistry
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


class Budgets:
    """Resolved size budgets for one inventory build."""

    def __init__(self) -> None:
        self.max_observations = _env_int("MARCUT_INVENTORY_MAX_OBSERVATIONS", 5000)
        self.max_samples = _env_int("MARCUT_INVENTORY_MAX_SAMPLES", 20)
        self.max_residuals = _env_int("MARCUT_INVENTORY_MAX_RESIDUALS", 500)
        self.max_timeline = _env_int("MARCUT_INVENTORY_MAX_TIMELINE", 2000)
        self.max_parts = _env_int("MARCUT_INVENTORY_MAX_PARTS", 2000)
        self.max_excerpt_chars = _env_int("MARCUT_INVENTORY_MAX_EXCERPT_CHARS", 2000)
        self.max_bytes = _env_int("MARCUT_INVENTORY_MAX_BYTES", 4 * 1024 * 1024)
        # Shared with the legacy report budgets so one knob moves both.
        self.max_string_chars = _env_int("MARCUT_METADATA_REPORT_MAX_STRING_CHARS", 20_000)
        self.max_list_items = _env_int("MARCUT_METADATA_REPORT_MAX_LIST_ITEMS", 200)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "max_observations": self.max_observations,
            "max_samples": self.max_samples,
            "max_residuals": self.max_residuals,
            "max_timeline": self.max_timeline,
            "max_parts": self.max_parts,
            "max_excerpt_chars": self.max_excerpt_chars,
            "max_bytes": self.max_bytes,
            "max_string_chars": self.max_string_chars,
            "max_list_items": self.max_list_items,
        }


class _Collector:
    """Accumulates the cross-cutting lists, de-duplicating as it goes."""

    def __init__(self, budgets: Budgets):
        self.budgets = budgets
        self._identities: Dict[Tuple[str, str], Identity] = {}
        self._timeline: List[TimelineEvent] = []
        self._locations: Dict[str, Location] = {}
        self.timeline_truncated = False

    # -- identities -------------------------------------------------------

    def add_identity(self, kind: str, value: str, source: str) -> Optional[str]:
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
            kind=_timeline_kind(kind),
            actor=actor,
            source=source,
        )
        self._timeline.append(event)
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

    # -- results ----------------------------------------------------------

    @property
    def identities(self) -> List[Identity]:
        return list(self._identities.values())

    @property
    def timeline(self) -> List[TimelineEvent]:
        return sorted(self._timeline, key=lambda e: (e.ts_iso or "9999", e.id))

    @property
    def locations(self) -> List[Location]:
        return list(self._locations.values())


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
    setting_enabled: Optional[bool],
    scrub_action: Optional[ScrubAction],
) -> Action:
    if mode is InventoryMode.INSPECT:
        return Action.REPORT_ONLY
    if scrub_action is not None and scrub_action.action is Action.FAILED:
        return Action.FAILED
    if before is None and after is None:
        return Action.NOT_PRESENT
    if before is None:
        return Action.INTRODUCED
    if after is None:
        return Action.REMOVED
    if before.before == after.before:
        return Action.PRESERVED
    if scrub_action is not None and scrub_action.action is Action.ANONYMIZED:
        return Action.ANONYMIZED
    return Action.REPLACED


def _package_side(pkg: OpcPackage, budgets: Budgets, warn) -> PackageSide:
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
        parts.append(PackagePart(
            name=part.name,
            content_type=part.content_type or None,
            size=part.size,
            sha256=part.sha256,
            kind=part.kind.value,
            nested_depth=0,
            media_format=_media_format(part.name) if part.is_media else None,
            zip=part.zip_meta.as_dict(),
        ))
    nested = [p.name for p in pkg.nested_candidates()]
    return PackageSide(
        parts=parts,
        part_count=len(pkg.parts),
        total_bytes=pkg.total_bytes,
        nested_packages=nested,
        parts_truncated=truncated,
    )


def _media_format(name: str) -> Optional[str]:
    _, _, ext = name.rpartition(".")
    return ext.lower() if ext and ext != name else None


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
                        fingerprint.compat_mode = child.get(f"{{{NS['w']}}}val")
                        evidence.append("word/settings.xml compatibilityMode")

    mc_ignorable: Dict[str, str] = {}
    declarations: Dict[str, str] = {}
    for part in pkg.parts.values():
        if not part.is_xml:
            continue
        root = pkg.xml_of(part.name)
        if root is None:
            continue
        ignorable = root.get(f"{{{NS['mc']}}}Ignorable")
        if ignorable:
            mc_ignorable[part.name] = ignorable
        if part.kind in (PartKind.DOCUMENT, PartKind.SETTINGS, PartKind.DOC_PROPS):
            declarations[part.name] = _xml_declaration(pkg, part.name)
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
    fingerprint.confidence = "derived" if evidence else "none"
    fingerprint.evidence = evidence
    return fingerprint


def _xml_declaration(pkg: OpcPackage, name: str) -> str:
    try:
        head = pkg.read_part(name)[:120]
    except Exception:
        return ""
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
) -> MetadataInventory:
    """Build the inventory for one document.

    ``mode`` is ``"inspect"`` (input only) or ``"scrub"`` (input + output,
    with before/after pairing). ``actions`` is the ``ScrubAction`` trail from
    ``MetadataHardener``/``rewrite_docx_zip``; it refines an observation's
    action but never invents one.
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
    )
    action_index: Dict[str, List[ScrubAction]] = {}
    for action in actions or ():
        action_index.setdefault(action.probe_id, []).append(action)

    collector = _Collector(budgets)
    observations: List[Observation] = []

    with OpcPackage.open(input_path) as pre_pkg:
        before_findings = _inspect_all(pre_pkg, registry, ctx)
        package_pre = _package_side(pre_pkg, budgets, warn)
        fingerprint = _software_fingerprint(pre_pkg)

        post_pkg = None
        after_findings: Dict[str, List[ProbeFinding]] = {}
        package_post = None
        diff = None
        try:
            if inventory_mode is InventoryMode.SCRUB and output_path and os.path.exists(output_path):
                post_pkg = OpcPackage.open(output_path)
                after_findings = _inspect_all(post_pkg, registry, ctx)
                package_post = _package_side(post_pkg, budgets, warn)
                diff = diff_packages(pre_pkg, post_pkg)

            observations = _build_observations(
                registry=registry,
                mode=inventory_mode,
                settings=settings,
                before_findings=before_findings,
                after_findings=after_findings,
                action_index=action_index,
                collector=collector,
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

    if collector.timeline_truncated:
        warn(
            "INVENTORY_TIMELINE_TRUNCATED",
            "The timeline was truncated to keep the inventory within budget.",
            f"limit {budgets.max_timeline} events",
        )

    inventory = MetadataInventory(
        mode=inventory_mode,
        document=DocumentInfo(
            input=input_path,
            output=output_path if inventory_mode is InventoryMode.SCRUB else None,
            preset=preset,
            settings={
                name: bool(getattr(settings, name))
                for name in sorted(vars(settings)) if name.startswith("clean_")
            },
            generated_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
            marcut_version=marcut_version,
        ),
        observations=observations,
        observations_truncated=observations_truncated,
        identities=collector.identities,
        timeline=collector.timeline,
        locations=collector.locations,
        software_fingerprint=fingerprint,
        sessions=None,
        content_leakage=[],
        correlation_ids=[],
        package=PackageInventory(pre=package_pre, post=package_post),
        diff=diff,
        integrity=None,
        residuals=[],
        residual_scan={"performed": False, "phase": "P7"},
        warnings=inventory_warnings,
        forensic_findings=[],
        budgets=budgets.as_dict(),
    )
    _apply_byte_budget(inventory, budgets)
    return inventory


def _build_observations(
    *,
    registry: ProbeRegistry,
    mode: InventoryMode,
    settings: MetadataCleaningSettings,
    before_findings: Dict[str, List[ProbeFinding]],
    after_findings: Dict[str, List[ProbeFinding]],
    action_index: Dict[str, List[ScrubAction]],
    collector: _Collector,
    budgets: Budgets,
    warn,
) -> List[Observation]:
    observations: List[Observation] = []
    for probe in registry.inspectable():
        spec = probe.spec
        before_by_key = {f.key(spec.id): f for f in before_findings.get(spec.id, [])}
        after_by_key = {f.key(spec.id): f for f in after_findings.get(spec.id, [])}
        scrub_actions = action_index.get(spec.id, [])
        setting = spec.setting
        setting_enabled = bool(getattr(settings, setting)) if setting else None

        for key in list(before_by_key) + [k for k in after_by_key if k not in before_by_key]:
            before = before_by_key.get(key)
            after = after_by_key.get(key)
            source = before or after
            if source is None:
                continue
            matching_action = next(
                (a for a in scrub_actions if a.part in (None, source.part)), None
            )
            action = _derive_action(
                mode=mode,
                before=before,
                after=after,
                setting_enabled=setting_enabled,
                scrub_action=matching_action,
            )
            if action is Action.NOT_PRESENT:
                continue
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

            identity_refs = [
                ref for kind, value in (before or source).identity_values
                if (ref := collector.add_identity(kind, value, spec.id))
            ]
            timeline_refs = [
                ref for kind, value in (before or source).timeline_values
                if (ref := collector.add_timeline(kind, value, spec.id))
            ]
            location_refs = [
                ref for value in (before or source).location_values
                if (ref := collector.add_location(value, spec.id))
            ]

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
                ),
                before=before.before if before is not None else None,
                after=after.before if after is not None else None,
                count=source.count,
                samples=source.samples[: budgets.max_samples],
                action=action,
                setting=setting,
                setting_enabled=setting_enabled,
                evidence=source.evidence,
                glossary_key=spec.glossary_key,
                explanation=source.explanation or (spec.explanation or None),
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


def _apply_byte_budget(inventory: MetadataInventory, budgets: Budgets) -> None:
    """Shrink the inventory until it fits ``MARCUT_INVENTORY_MAX_BYTES``.

    Drop order (least to most informative, per the design doc): per-part ZIP
    metadata, observation samples, then observations below ``medium``.

    Warnings go straight onto the model: pydantic copied the builder's
    warnings list when the model was constructed, so appending to that list
    here would be silently lost.
    """

    def warn(code: str, message: str) -> None:
        inventory.warnings.append({"code": code, "message": message})

    if not budgets.max_bytes or _inventory_bytes(inventory) <= budgets.max_bytes:
        return

    for side in (inventory.package.pre, inventory.package.post):
        if side is None:
            continue
        for part in side.parts:
            part.zip = {}
    warn(
        "INVENTORY_BUDGET_DROPPED_ZIP_METADATA",
        "Per-part ZIP metadata was dropped to keep the inventory within its byte budget.",
    )
    if _inventory_bytes(inventory) <= budgets.max_bytes:
        return

    for observation in inventory.observations:
        observation.samples = []
    warn(
        "INVENTORY_BUDGET_DROPPED_SAMPLES",
        "Observation samples were dropped to keep the inventory within its byte budget.",
    )
    if _inventory_bytes(inventory) <= budgets.max_bytes:
        return

    kept = [
        obs for obs in inventory.observations
        if SEVERITY_ORDER.get(obs.severity.value, 99) <= SEVERITY_ORDER[Severity.MEDIUM.value]
    ]
    if len(kept) != len(inventory.observations):
        inventory.observations = kept
        inventory.observations_truncated = True
        warn(
            "INVENTORY_BUDGET_DROPPED_OBSERVATIONS",
            "Low-severity observations were dropped to keep the inventory within its byte budget.",
        )
