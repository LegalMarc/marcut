"""Parity invariants for the metadata probe registry.

The registry exists so inspection and scrubbing cannot drift apart. These
tests are the enforcement: if a setting loses its probe, a delegate names a
method that no longer exists, or a glossary key goes stale, this suite fails
rather than the inventory silently reporting "unchanged" forever.
"""
from __future__ import annotations

import inspect
from dataclasses import fields

import pytest

from marcut.docx_pkg.hardening import MetadataHardener
from marcut.docx_pkg.probes import registry as reg
from marcut.docx_pkg.probes.base import ProbeSpec, Scope, Severity, Category
from marcut.docx_pkg.probes.registry import (
    EXTERNAL_DELEGATES,
    OBJECT_GRAPH_DELEGATES,
    REGISTRY,
    ProbeRegistry,
    _delegate_references_settings,
    _referenced_setting_names,
    assert_parity,
)
from marcut.docx_pkg.settings import MetadataCleaningSettings
from marcut.docx_pkg.zip_postprocess import LEGACY_ZIP_SETTINGS, LegacyZipProbe
from marcut.report_html import _FIELD_GLOSSARY

SETTING_FIELDS = tuple(f.name for f in fields(MetadataCleaningSettings))


class TestParity:
    def test_assert_parity_passes(self):
        assert_parity()

    def test_every_setting_is_claimed(self):
        claimed = REGISTRY.settings_claimed()
        assert set(SETTING_FIELDS) - claimed == set()

    def test_every_claimed_setting_is_a_real_field(self):
        assert REGISTRY.settings_claimed() <= set(SETTING_FIELDS)

    def test_probe_ids_are_unique(self):
        ids = [probe.spec.id for probe in REGISTRY]
        assert len(ids) == len(set(ids))

    def test_glossary_keys_exist(self):
        for probe in REGISTRY:
            key = probe.spec.glossary_key
            if key is not None:
                assert key in _FIELD_GLOSSARY, f"{probe.spec.id} -> {key}"

    def test_object_graph_delegates_name_real_methods(self):
        for probe_id, method in OBJECT_GRAPH_DELEGATES.items():
            assert probe_id in REGISTRY, probe_id
            assert hasattr(MetadataHardener, method), f"{probe_id} -> {method}"

    def test_external_delegates_are_importable_callables(self):
        for probe_id, dotted in EXTERNAL_DELEGATES.items():
            assert probe_id in REGISTRY, probe_id
            assert callable(reg._import_dotted(dotted)), dotted

    def test_no_stale_delegates(self):
        ids = {probe.spec.id for probe in REGISTRY}
        assert (set(OBJECT_GRAPH_DELEGATES) | set(EXTERNAL_DELEGATES)) <= ids

    def test_settings_count_matches_the_shipped_fields(self):
        """71 settings shipped before the metadata-inventory-v2 work, plus
        the two P2 added (``normalize_container``,
        ``anonymize_revision_authors``), the one P3 added
        (``replace_unparseable_media``) and the one P4 added
        (``scrub_nested_packages``), the eight P5 added (the story-part
        settings, starting with ``clean_bookmarks_auto``) and the ten P6
        added (the package-part settings, starting with
        ``clean_dublin_core_extended``), and the one the post-release
        coverage-gap pass added (``clean_sub_documents``). A bare count is a weak test, but it
        is the one that catches a field added to the dataclass and nowhere
        else, so it is updated deliberately per phase rather than derived.
        """
        assert len(SETTING_FIELDS) == 94


class TestParityFailsLoudly:
    """The invariants must actually fail when violated, not silently pass."""

    def _probe(self, probe_id: str, settings, scope=Scope.OBJECT_GRAPH, glossary=None):
        from marcut.docx_pkg.probes.base import FunctionProbe

        return FunctionProbe(
            ProbeSpec(
                id=probe_id,
                surface="test",
                category=Category.CONTAINER,
                default_severity=Severity.INFO,
                settings=tuple(settings),
                scope=scope,
                glossary_key=glossary,
            ),
            lambda pkg, ctx: [],
        )

    def test_unclaimed_setting_fails(self):
        partial = ProbeRegistry([self._probe("t.one", ("clean_author",))])
        with pytest.raises(AssertionError, match="settings with no probe"):
            assert_parity(partial)

    def test_unknown_setting_name_fails(self):
        partial = ProbeRegistry([self._probe("t.one", ("clean_nonexistent",))])
        with pytest.raises(AssertionError, match="not MetadataCleaningSettings fields"):
            assert_parity(partial)

    def test_duplicate_id_is_rejected_at_registration(self):
        registry = ProbeRegistry([self._probe("t.dupe", ())])
        with pytest.raises(ValueError, match="duplicate probe id"):
            registry.register(self._probe("t.dupe", ()))

    def test_bad_glossary_key_fails(self, tmp_path, monkeypatch):
        """Give every fake setting a delegate that genuinely *reads*
        ``settings.<name>`` for it (F5's AST check demands an actual
        attribute access, not a docstring mention), so only the
        glossary-key invariant is left to fail.

        A real method can't be faked with a lambda -- F5's check reads
        ``inspect.getsource``, which needs an object backed by an actual
        file -- so this writes one small module to disk that reads every
        setting name off a ``settings`` parameter and monkeypatches it onto
        ``MetadataHardener``.
        """
        module_path = tmp_path / "fake_delegate_mod.py"
        body = "\n".join(f"    _ = settings.{name}" for name in SETTING_FIELDS) or "    pass"
        module_path.write_text(f"def fake_delegate(self, settings):\n{body}\n")
        import importlib.util
        spec = importlib.util.spec_from_file_location("fake_delegate_mod", module_path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        monkeypatch.setattr(MetadataHardener, "fake_delegate", module.fake_delegate, raising=False)

        probes = [self._probe(f"t.{name}", (name,)) for name in SETTING_FIELDS]
        probes.append(self._probe("t.bad_glossary", (), glossary="No Such Glossary Key"))
        registry = ProbeRegistry(probes)
        # Give every setting-bearing probe a delegate so only the glossary fails.
        original = dict(OBJECT_GRAPH_DELEGATES)
        try:
            OBJECT_GRAPH_DELEGATES.update({f"t.{name}": "fake_delegate" for name in SETTING_FIELDS})
            with pytest.raises(AssertionError, match="glossary keys missing"):
                assert_parity(registry)
        finally:
            OBJECT_GRAPH_DELEGATES.clear()
            OBJECT_GRAPH_DELEGATES.update(original)

    def test_probe_without_scrub_or_delegate_fails(self):
        probes = [self._probe(f"t.{name}", (name,)) for name in SETTING_FIELDS]
        registry = ProbeRegistry(probes)
        with pytest.raises(AssertionError, match="no scrub code, no delegate"):
            assert_parity(registry)

    def test_delegate_not_referencing_its_setting_fails(self):
        """F5: a delegate must be wired to *its* probe's setting, not just
        exist. ``_remove_watermarks`` is a real ``MetadataHardener`` method
        (so the old ``hasattr`` check alone would pass) that never
        mentions ``clean_author`` anywhere in its source. Uses the real
        ``REGISTRY`` (rather than a single-probe partial one, which fails
        the earlier "settings with no probe" check before ever reaching
        the delegate check this test targets) with one delegate corrupted.
        """
        original = dict(OBJECT_GRAPH_DELEGATES)
        try:
            # P8: ``docprops.core.creator`` owns its own apply now, so it
            # never reaches the delegate check. ``story.hidden_text`` is
            # one of the surfaces that genuinely still delegates.
            OBJECT_GRAPH_DELEGATES["story.hidden_text"] = "_remove_watermarks"
            with pytest.raises(
                AssertionError, match="neither its source nor any private method"
            ):
                assert_parity(REGISTRY)
        finally:
            OBJECT_GRAPH_DELEGATES.clear()
            OBJECT_GRAPH_DELEGATES.update(original)


class TestDelegateReferenceIsASTBased:
    """F5: the delegate-reference check walks the AST for a real
    ``settings.<name>`` attribute access, so it cannot be fooled by a
    docstring/comment mention or by one setting name being a substring of
    another.
    """

    def test_docstring_only_mention_is_not_a_reference(self):
        def fake(self, settings):
            """This docstring mentions clean_author but never reads it."""
            return None

        assert _referenced_setting_names(inspect.getsource(fake)) == set()

    def test_docstring_only_delegate_fails_the_full_check(self, monkeypatch, tmp_path):
        # inspect.getsource needs a real file backing the function, so this
        # writes one to disk rather than defining it inline.
        module_lines = [
            "def fake_delegate(self, settings):",
            '    """Docstring-only mention: clean_author."""',
            "    return None",
            "",
        ]
        module_path = tmp_path / "docstring_only_delegate.py"
        module_path.write_text("\n".join(module_lines))

        import importlib.util

        spec = importlib.util.spec_from_file_location("docstring_only_delegate", module_path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        monkeypatch.setattr(MetadataHardener, "docstring_only_delegate", module.fake_delegate, raising=False)

        assert not _delegate_references_settings(
            MetadataHardener, "docstring_only_delegate", ("clean_author",)
        )

    def test_clean_language_is_distinguished_from_clean_language_settings(self):
        def fake(self, settings):
            _ = settings.clean_language_settings
            return None

        referenced = _referenced_setting_names(inspect.getsource(fake))
        assert "clean_language_settings" in referenced
        assert "clean_language" not in referenced

    def test_getattr_form_is_also_recognized(self):
        def fake(self, settings):
            _ = getattr(settings, "clean_author")  # noqa: B009 -- exercising the getattr form deliberately
            return None

        assert "clean_author" in _referenced_setting_names(inspect.getsource(fake))


class TestLookups:
    def test_by_setting(self):
        probes = REGISTRY.by_setting("clean_author")
        assert [p.spec.id for p in probes] == ["docprops.core.creator"]

    def test_image_metadata_is_owned_by_the_media_probe_alone(self):
        """P3: image scrubbing moved out of ``LegacyZipProbe`` entirely, so
        the media probe is now the *only* claimant of ``clean_image_exif``
        -- the transitional map shrank, which is what ADR 0001 requires of
        every phase."""
        ids = {p.spec.id for p in REGISTRY.by_setting("clean_image_exif")}
        assert ids == {"media.image_metadata"}
        assert "clean_image_exif" not in LEGACY_ZIP_SETTINGS

    def test_by_scope(self):
        assert all(
            p.spec.scope is Scope.OBJECT_GRAPH
            for p in REGISTRY.by_scope(Scope.OBJECT_GRAPH)
        )
        assert REGISTRY.by_scope(Scope.ZIP_STREAM)

    def test_stream_probes_contains_the_legacy_probe(self):
        assert LegacyZipProbe.id in {p.spec.id for p in REGISTRY.stream_probes()}

    def test_inspectable_excludes_the_legacy_probe(self):
        assert LegacyZipProbe.id not in {p.spec.id for p in REGISTRY.inspectable()}

    def test_get_and_contains(self):
        assert REGISTRY.get("docprops.core.creator") is not None
        assert "docprops.core.creator" in REGISTRY
        assert REGISTRY.get("nope") is None


class TestEverySettingBearingObservationNamesItsSetting:
    """P8-F1: a multi-setting probe has to say which setting a finding is about.

    ``ProbeSpec.setting`` returns ``None`` unless the spec names exactly
    one, so every observation of ``media.image_metadata`` reached the
    inventory (and the legacy report, and the Swift explorer) with
    ``setting=None`` -- indistinguishable from a report-only surface. A
    finding may carry its own ``setting`` now; a probe whose spec names
    exactly one still leaves it ``None`` and inherits it.
    """

    def test_the_inventory_resolves_a_setting_for_every_such_observation(
        self, tmp_path
    ):
        from marcut.docx_pkg.inventory import build_inventory
        from marcut.docx_pkg.settings import MetadataCleaningSettings
        from tests.docx_io_golden import fixtures as fx

        source = tmp_path / "kitchen_sink_v2.docx"
        fx.build_kitchen_sink_v2_docx(str(source))
        inventory = build_inventory(
            str(source), None, MetadataCleaningSettings.from_preset("maximum")
        )

        settinged = {
            probe.spec.id for probe in REGISTRY.inspectable() if probe.spec.settings
        }
        unresolved = sorted({
            (observation.probe_id, observation.locator.value)
            for observation in inventory.observations
            if observation.probe_id in settinged and not observation.setting
        })
        assert unresolved == []

    def test_a_single_setting_spec_still_inherits_from_the_spec(self):
        from marcut.docx_pkg.probes.base import ProbeFinding

        assert ProbeFinding().setting is None
        assert REGISTRY.get("docprops.core.creator").spec.setting == "clean_author"

    def test_the_media_probe_names_both_of_its_settings(self):
        from marcut.docx_pkg.probes import media

        spec = REGISTRY.get("media.image_metadata").spec
        assert len(spec.settings) == 2 and spec.setting is None
        sources = inspect.getsource(media)
        for setting in spec.settings:
            assert f'setting="{setting}"' in sources, setting


class TestLegacyProbeShrinkage:
    def test_legacy_settings_are_all_real_fields(self):
        assert set(LEGACY_ZIP_SETTINGS) <= set(SETTING_FIELDS)

    def test_legacy_probe_is_the_only_transitional_wrapper(self):
        wrappers = [p.spec.id for p in REGISTRY if p.spec.id.startswith("legacy.")]
        assert wrappers == [LegacyZipProbe.id]

    def test_object_graph_delegates_are_documented_as_transitional(self):
        # A guard against the map silently growing: every entry must point at a
        # probe that has no apply/plan of its own yet.
        for probe_id in OBJECT_GRAPH_DELEGATES:
            probe = REGISTRY.get(probe_id)
            assert not hasattr(probe, "apply"), (
                f"{probe_id} now has its own apply(); remove its delegate entry"
            )


class TestLegacyZipProbeSettingAttribution:
    """N4(b): ``LegacyZipProbe`` used to record every action solely under
    its own transitional ``legacy.zip_rewrite`` id, which prefixes no real
    spec id -- so none of its removals/transforms ever reached an
    observation via the inventory's dotted-prefix matching. It must also
    record under the spec id(s) of the setting(s) that actually explain the
    change, derived from ``REGISTRY.by_setting`` rather than hardcoded.
    """

    def test_thumbnail_removal_attributes_to_its_probe(self):
        from marcut.docx_pkg.zip_postprocess import (
            _legacy_setting_attribution,
            _legacy_spec_ids_for_settings,
        )

        settings = MetadataCleaningSettings(clean_thumbnail=True)

        class _Plan:
            orphaned_parts = frozenset()

        hits = _legacy_setting_attribution("docProps/thumbnail.jpeg", _Plan(), settings)
        assert "clean_thumbnail" in hits
        spec_ids = _legacy_spec_ids_for_settings(hits)
        assert "container.thumbnail" in spec_ids
        assert LegacyZipProbe.id not in spec_ids

    def test_apply_records_both_the_legacy_id_and_the_owning_spec(self):
        from marcut.docx_pkg.probes.base import Action, PartEditor, RemovalPlan, ScrubContext

        settings = MetadataCleaningSettings(clean_thumbnail=True)
        plan = RemovalPlan()
        plan.removed_parts.add("docProps/thumbnail.jpeg")
        ctx = ScrubContext(settings=settings)
        editor = PartEditor("docProps/thumbnail.jpeg", b"\xff\xd8\xff")

        probe = LegacyZipProbe()
        changed = probe.apply(editor, settings, plan, ctx)

        assert changed is True
        assert editor.removed is True
        recorded_ids = {a.probe_id for a in ctx.actions}
        assert LegacyZipProbe.id in recorded_ids
        assert "container.thumbnail" in recorded_ids
        thumbnail_action = next(a for a in ctx.actions if a.probe_id == "container.thumbnail")
        assert thumbnail_action.action is Action.REMOVED
        assert thumbnail_action.part == "docProps/thumbnail.jpeg"

    def test_attribution_never_includes_the_legacy_id_itself(self):
        """Recording under legacy.zip_rewrite twice would be pointless."""
        from marcut.docx_pkg.zip_postprocess import _legacy_spec_ids_for_settings

        assert LegacyZipProbe.id not in _legacy_spec_ids_for_settings(list(LEGACY_ZIP_SETTINGS))

    def test_every_attributed_spec_id_is_real(self):
        """Every id this function can ever produce must be a real registry
        spec -- otherwise it would itself trip SCRUB_ACTION_UNMATCHED."""
        from marcut.docx_pkg.zip_postprocess import _legacy_spec_ids_for_settings

        real_ids = {spec.id for spec in REGISTRY.specs}
        spec_ids = _legacy_spec_ids_for_settings(list(LEGACY_ZIP_SETTINGS))
        assert spec_ids, "at least one legacy setting must attribute to a real probe"
        assert set(spec_ids) <= real_ids


class TestPartEditorParseCache:
    """One parse of a part per stream pass, not one per probe.

    Ten story probes each called ``editor.parse()`` on
    ``word/document.xml``, and each parse was a full lxml parse of the
    largest part in the package. ``PartEditor`` now parses once and hands
    the same tree to every caller; a probe that mutates it publishes
    through ``write()``, which keeps the tree and the bytes in step.
    """

    def test_document_xml_is_parsed_once_per_stream_pass(self, tmp_path, monkeypatch):
        import zipfile

        from docx import Document

        from marcut.docx_pkg.probes import base
        from marcut.docx_pkg.settings import MetadataCleaningSettings
        from marcut.docx_pkg.zip_postprocess import rewrite_docx_zip

        path = tmp_path / "doc.docx"
        document = Document()
        document.add_paragraph("hello")
        document.save(str(path))

        parsed: list = []
        original_safe = base.PartEditor.parse

        def counting_parse(self):
            before = self._root
            root = original_safe(self)
            if before is None and root is not None:
                parsed.append(self.name)
            return root

        monkeypatch.setattr(base.PartEditor, "parse", counting_parse)
        rewrite_docx_zip(str(path), MetadataCleaningSettings())

        assert parsed.count("word/document.xml") == 1
        assert zipfile.is_zipfile(str(path))

    def test_probes_share_one_tree_and_writes_keep_it(self):
        from marcut.docx_pkg.probes.base import PartEditor

        editor = PartEditor("word/document.xml", b"<a><b/></a>")
        first = editor.parse()
        assert editor.parse() is first

        first.append(first.makeelement("c", {}))
        editor.write(first)
        assert editor.changed
        assert editor.parse() is first
        assert b"<c/>" in editor.data

        # A raw byte assignment is the legacy chain's contract: it must
        # invalidate the tree, or the next probe edits a stale document.
        editor.data = b"<a><z/></a>"
        assert editor.parse() is not first
        assert editor.parse().find("z") is not None
