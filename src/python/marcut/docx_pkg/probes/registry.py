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

import ast
import inspect
import re
import textwrap
from dataclasses import fields
from typing import Dict, Iterable, List, Optional, Set, Tuple

from ..settings import MetadataCleaningSettings
from ..zip_postprocess import LegacyZipProbe
from . import (
    charts_diagrams,
    comments,
    container,
    docprops,
    embeddings,
    media,
    numbering,
    revisions,
    sessions,
    settings_part,
    story,
    styles,
    styles_fonts_theme,
    webextensions,
)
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
    # Story surfaces with a dedicated hardener helper. These delegate to
    # ``scrub_metadata`` (not the helper itself, e.g. ``_remove_hidden_text``)
    # because that is where the ``if settings.clean_hidden_text:`` gate that
    # actually decides whether the helper runs lives -- the helper itself
    # never mentions the setting, so pointing at it would defeat F5's
    # source-reference check below.
    "story.hidden_text": "scrub_metadata",
    "story.invisible_objects": "scrub_metadata",
    "story.data_bindings": "scrub_metadata",
    "story.watermarks": "scrub_metadata",
    "story.ink_elements": "scrub_metadata",
    # (P5: ``story.hyperlinks`` left this map -- it owns its own stream-phase
    # apply now. ``MetadataHardener`` still unlinks the hyperlink
    # relationship under the same setting; the probe covers what the object
    # graph never did, the tooltip/docLocation attributes and the HYPERLINK
    # field code's own address.)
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
    # P2: container normalization runs in ``DocxMap._finalize_container``,
    # after ``rewrite_docx_zip`` and outside the per-entry stream, because it
    # must run on *every* save -- including a bare ``save()`` and the ``none``
    # preset, neither of which enters the rewrite at all
    # (docs/adr/0002-deterministic-container-normalization.md).
    "container.zip_entry_metadata": "marcut.docx_pkg.opc.finalize.normalize_container",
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
    for module in (
        docprops, settings_part, story, container, styles, media, embeddings,
        # ``comments`` before ``revisions``: both can rewrite
        # ``word/people.xml`` and the two are idempotent, so whichever runs
        # first records the change and the other records nothing (P6).
        comments, revisions,
        styles_fonts_theme, numbering, charts_diagrams, webextensions,
        sessions,
    ):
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
            # F5: existing is not enough -- 34 delegates all point at
            # ``scrub_metadata``, so ``hasattr`` alone can never catch one
            # pointed at the wrong method. Its source (or a private helper
            # it calls) must actually reference the setting this probe
            # claims to be gated by.
            assert _delegate_references_settings(MetadataHardener, delegate, spec.settings), (
                f"probe '{spec.id}' delegates to MetadataHardener.{delegate}, but neither "
                f"its source nor any private method it calls references {list(spec.settings)}"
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


#: Matches ``self._some_method(`` calls inside a method's source, to walk
#: into directly-called private methods of the same class (F5).
_SELF_PRIVATE_CALL_RE = re.compile(r"self\.(_[A-Za-z0-9_]+)\s*\(")


def _referenced_setting_names(source: str) -> Set[str]:
    """F5: the ``MetadataCleaningSettings`` field names a method's source
    actually *reads* -- an ``settings.<name>`` attribute load, or a
    ``getattr(settings, "<name>")`` call with a literal string -- found by
    walking the parsed AST, never by scanning the raw text. A plain
    substring scan (the previous implementation) matches a docstring or a
    comment that merely mentions the setting's name, and cannot tell
    ``clean_language`` from ``clean_language_settings`` since the former is
    a substring of the latter; an AST attribute-access node has an exact
    ``.attr`` name, so neither false positive is possible here.

    Assumes the settings parameter is locally named ``settings``, which
    matches every current delegate's signature; a delegate using a
    different local name would need this to change with it.
    """
    try:
        tree = ast.parse(textwrap.dedent(source))
    except SyntaxError:
        return set()
    names: Set[str] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "settings"
        ):
            names.add(node.attr)
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "getattr"
            and len(node.args) >= 2
            and isinstance(node.args[0], ast.Name)
            and node.args[0].id == "settings"
            and isinstance(node.args[1], ast.Constant)
            and isinstance(node.args[1].value, str)
        ):
            names.add(node.args[1].value)
    return names


def _delegate_references_settings(
    cls: type, method_name: str, settings: Tuple[str, ...], *, _seen: Optional[Set[str]] = None
) -> bool:
    """Does ``cls.method_name`` -- or a private method of ``cls`` it calls
    directly, transitively -- actually *read* every name in ``settings`` as
    a ``settings.<name>`` attribute (see :func:`_referenced_setting_names`)?

    F5: ``assert hasattr(MetadataHardener, delegate)`` only proves the
    delegate *exists*; with 34 delegates pointing at the same
    ``scrub_metadata`` method, it can never prove a *specific* probe is
    actually wired to *its* setting -- a delegate map entry could name any
    settings-bearing method at all and this would still pass. Requiring the
    setting's own name to be read (transitively through same-class private
    helpers it calls) catches a wrong mapping without requiring every probe
    to point at a distinct method.
    """
    _seen = _seen if _seen is not None else set()
    if not settings or method_name in _seen:
        return False
    _seen.add(method_name)
    method = getattr(cls, method_name, None)
    if method is None:
        return False
    try:
        source = inspect.getsource(method)
    except (OSError, TypeError):
        return False
    if set(settings) <= _referenced_setting_names(source):
        return True
    for called in _SELF_PRIVATE_CALL_RE.findall(source):
        if called != method_name and hasattr(cls, called):
            if _delegate_references_settings(cls, called, settings, _seen=_seen):
                return True
    return False


def by_setting(setting: str, registry: Optional[ProbeRegistry] = None) -> List[Probe]:
    return (registry or REGISTRY).by_setting(setting)


def by_scope(scope: Scope, registry: Optional[ProbeRegistry] = None) -> List[Probe]:
    return (registry or REGISTRY).by_scope(scope)


def register(probe: Probe, registry: Optional[ProbeRegistry] = None) -> Probe:
    return (registry or REGISTRY).register(probe)
