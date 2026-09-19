"""The probe registry and its parity invariants.

``REGISTRY`` is the single list of metadata surfaces Marcut knows about.
Inspection iterates it; the ZIP rewrite dispatches its stream-scope probes;
:func:`assert_parity` proves the two halves cannot drift:

1. Every ``MetadataCleaningSettings`` field is claimed by at least one probe.
2. Every probe naming a setting has scrub code -- its own ``apply``/``plan``,
   an ``OBJECT_GRAPH_DELEGATES`` entry naming a real ``MetadataHardener``
   method, an ``EXTERNAL_DELEGATES`` entry naming an importable callable, or
   a setting fully covered by another probe that does.
3. Every ``glossary_key`` exists in ``report_html._FIELD_GLOSSARY``.
4. Probe ids are unique, and every named setting is a real field.

``OBJECT_GRAPH_DELEGATES`` is transitional by design: it records which
surfaces are still scrubbed by ``MetadataHardener`` rather than by their own
probe, and it must shrink with each phase (ADR 0001).
"""

from __future__ import annotations

from dataclasses import fields
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from ..settings import MetadataCleaningSettings
from ..zip_postprocess import LegacyZipProbe
from . import container, docprops, media, settings_part, story, styles
from .base import Probe, ProbeSpec, Scope

__all__ = [
    "EXTERNAL_DELEGATES",
    "OBJECT_GRAPH_DELEGATES",
    "ProbeRegistry",
    "REGISTRY",
    "assert_parity",
]


#: probe id -> ``MetadataHardener`` method that currently performs its scrub.
#: Shrinks as surfaces move into their own probes.
OBJECT_GRAPH_DELEGATES: Dict[str, str] = {
    # docProps/core.xml and docProps/app.xml are one method each way.
    **{f"docprops.core.{name}": "scrub_metadata" for name in (
        "creator", "last_modified_by", "title", "subject", "keywords", "description",
        "category", "content_status", "created", "modified", "last_printed",
        "revision", "identifier", "language", "version",
    )},
    **{f"docprops.app.{name}": "scrub_metadata" for name in (
        "company", "manager", "total_time", "application", "app_version", "template",
        "hyperlink_base", "statistics", "doc_security", "scale_crop",
        "links_up_to_date", "shared_doc", "hyperlinks_changed",
    )},
    # word/settings.xml surfaces.
    "settings.rsids": "scrub_metadata",
    "settings.doc_id": "scrub_metadata",
    "settings.proof_state": "scrub_metadata",
    "settings.doc_vars": "scrub_metadata",
    "settings.mail_merge": "scrub_metadata",
    "settings.fast_save": "scrub_metadata",
    # Story surfaces with a dedicated hardener helper.
    "story.hidden_text": "_remove_hidden_text",
    "story.invisible_objects": "_remove_invisible_objects",
    "story.data_bindings": "_remove_data_bindings",
    "story.watermarks": "_remove_watermarks",
    "story.ink_elements": "_remove_ink_annotations",
    "story.hyperlinks": "_unlink_hyperlinks",
    "story.alt_text": "scrub_metadata",
    "story.form_defaults": "scrub_metadata",
    "story.language_settings": "scrub_metadata",
    # Relationship/part removals performed on the live object graph.
    # (F4: these delete the relationship; the part itself goes only when
    # clean_orphaned_parts is on. Fixed in a later phase.)
    "container.vba": "scrub_metadata",
    "container.glossary": "scrub_metadata",
    "container.hyperlink_rels": "harden_document",
    "container.comments_visible": "scrub_metadata",
    "container.comments_state": "scrub_metadata",
}

#: probe id -> dotted path of a callable elsewhere in the codebase that
#: performs the scrub (validated by import in :func:`assert_parity`).
EXTERNAL_DELEGATES: Dict[str, str] = {
    "story.track_changes": "marcut.docx_revisions.accept_revisions_in_docx_bytes",
}


class ProbeRegistry:
    """An ordered, id-unique collection of probes."""

    def __init__(self, probes: Iterable[Probe] = ()):
        self._probes: List[Probe] = []
        self._by_id: Dict[str, Probe] = {}
        for probe in probes:
            self.register(probe)

    def __iter__(self):
        return iter(self._probes)

    def __len__(self) -> int:
        return len(self._probes)

    def __contains__(self, probe_id: object) -> bool:
        return probe_id in self._by_id

    def register(self, probe: Probe) -> Probe:
        probe_id = probe.spec.id
        if probe_id in self._by_id:
            raise ValueError(f"duplicate probe id: {probe_id}")
        self._by_id[probe_id] = probe
        self._probes.append(probe)
        return probe

    def get(self, probe_id: str) -> Optional[Probe]:
        return self._by_id.get(probe_id)

    @property
    def specs(self) -> List[ProbeSpec]:
        return [probe.spec for probe in self._probes]

    def by_setting(self, setting: str) -> List[Probe]:
        return [p for p in self._probes if setting in p.spec.settings]

    def by_scope(self, scope: Scope) -> List[Probe]:
        return [p for p in self._probes if p.spec.scope is scope]

    def inspectable(self) -> List[Probe]:
        """Probes whose ``inspect`` contributes observations."""
        return [p for p in self._probes if p.spec.id != LegacyZipProbe.id]

    def stream_probes(self) -> List[Probe]:
        """Probes the ZIP rewrite dispatches, in registration order."""
        return [
            p for p in self._probes
            if hasattr(p, "apply") or hasattr(p, "plan")
        ]

    def settings_claimed(self) -> set:
        claimed = set()
        for probe in self._probes:
            claimed.update(probe.spec.settings)
        return claimed


def _build_registry() -> ProbeRegistry:
    registry = ProbeRegistry()
    for module in (docprops, settings_part, story, container, styles, media):
        for probe in module.build_probes():
            registry.register(probe)
    registry.register(LegacyZipProbe())
    return registry


REGISTRY = _build_registry()


def _settings_field_names() -> Tuple[str, ...]:
    return tuple(f.name for f in fields(MetadataCleaningSettings))


def _has_own_scrub(probe: Probe) -> bool:
    return hasattr(probe, "apply") or hasattr(probe, "plan")


def _import_dotted(path: str):
    module_name, _, attribute = path.rpartition(".")
    module = __import__(module_name, fromlist=[attribute])
    return getattr(module, attribute)


def assert_parity(registry: Optional[ProbeRegistry] = None) -> None:
    """Raise ``AssertionError`` if any registry invariant is broken."""
    registry = registry if registry is not None else REGISTRY
    field_names = set(_settings_field_names())

    ids = [probe.spec.id for probe in registry]
    duplicates = {pid for pid in ids if ids.count(pid) > 1}
    assert not duplicates, f"duplicate probe ids: {sorted(duplicates)}"

    unknown_settings = registry.settings_claimed() - field_names
    assert not unknown_settings, (
        f"probes name settings that are not MetadataCleaningSettings fields: "
        f"{sorted(unknown_settings)}"
    )

    unclaimed = field_names - registry.settings_claimed()
    assert not unclaimed, f"settings with no probe: {sorted(unclaimed)}"

    from ..hardening import MetadataHardener

    settings_with_scrub = set()
    for probe in registry:
        if _has_own_scrub(probe):
            settings_with_scrub.update(probe.spec.settings)

    for probe in registry:
        spec = probe.spec
        if not spec.settings or spec.scope is Scope.REPORT_ONLY:
            continue
        if _has_own_scrub(probe):
            continue
        delegate = OBJECT_GRAPH_DELEGATES.get(spec.id)
        if delegate is not None:
            assert hasattr(MetadataHardener, delegate), (
                f"probe '{spec.id}' delegates to MetadataHardener.{delegate}, "
                "which does not exist"
            )
            continue
        external = EXTERNAL_DELEGATES.get(spec.id)
        if external is not None:
            assert callable(_import_dotted(external)), (
                f"probe '{spec.id}' delegates to {external}, which is not callable"
            )
            continue
        missing = set(spec.settings) - settings_with_scrub
        assert not missing, (
            f"probe '{spec.id}' has no scrub code, no delegate, and its settings "
            f"{sorted(missing)} are not covered by a probe that does"
        )

    from ...report_html import _FIELD_GLOSSARY

    bad_keys = sorted({
        probe.spec.glossary_key for probe in registry
        if probe.spec.glossary_key and probe.spec.glossary_key not in _FIELD_GLOSSARY
    })
    assert not bad_keys, f"glossary keys missing from report_html._FIELD_GLOSSARY: {bad_keys}"

    stale_delegates = sorted(
        (set(OBJECT_GRAPH_DELEGATES) | set(EXTERNAL_DELEGATES)) - set(ids)
    )
    assert not stale_delegates, f"delegates for probes that no longer exist: {stale_delegates}"


def by_setting(setting: str, registry: Optional[ProbeRegistry] = None) -> List[Probe]:
    return (registry or REGISTRY).by_setting(setting)


def by_scope(scope: Scope, registry: Optional[ProbeRegistry] = None) -> List[Probe]:
    return (registry or REGISTRY).by_scope(scope)


def register(probe: Probe, registry: Optional[ProbeRegistry] = None) -> Probe:
    return (registry or REGISTRY).register(probe)
