"""The P6 package-part probes: the ten new settings and the deepenings.

Each test drives the real stream phase (``rewrite_docx_zip``) over the v2
kitchen-sink fixture, which carries one distinct, greppable literal per
surface (``fixtures.V2_P6_VALUES``). Asserting on those literals rather
than on element counts is what makes a failure legible: the test says
which identity survived, not that a number moved.

``validate_package`` is asserted after every scrub: a probe that removes a
part or an element without the reference to it produces a file Word offers
to repair, and that is the failure mode every one of these surfaces is one
mistake away from.
"""
from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Dict

import pytest

from marcut.docx_pkg.opc.validate import validate_package
from marcut.docx_pkg.settings import MetadataCleaningSettings
from marcut.docx_pkg.zip_postprocess import rewrite_docx_zip
from tests.docx_io_golden import fixtures as fx

V = fx.V2_P6_VALUES

#: Integrity codes these tests do not hold the raw ZIP pass to, because the
#: element they are about is removed on the *object graph* rather than in
#: the stream: ``clean_review_comments_*`` deletes ``word/comments*`` here
#: and ``MetadataHardener`` deletes the ``w:commentReference`` that named
#: each comment. Driving ``rewrite_docx_zip`` alone -- which is what these
#: tests do, to isolate one probe -- therefore leaves the references
#: behind, and the full pipeline does not (``scrub_metadata_only`` over the
#: sample corpus produces no new issue of this code). Recorded as an open
#: question in ``docs/design/metadata_inventory_v2.md``'s P6 section: the
#: comment-reference removal belongs in the stream pass for the same
#: reason the header-reference one now does.
_OBJECT_GRAPH_OWNED_CODES = frozenset({"COMMENT_REF_DANGLING"})


@pytest.fixture(scope="module")
def fixture_docx(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("p6") / "kitchen_sink_v2.docx"
    fx.build_kitchen_sink_v2_docx(str(path))
    return path


def _baseline_issues(path: Path):
    """The input's own issues, keyed by ``(code, part)``.

    Deliberately not by detail: ``SECTPR_NOT_LAST``'s detail embeds the
    paragraph count ("position 3 of 41"), which every scrub that removes a
    paragraph changes -- so keying on it would report a pre-existing
    warning as new on every run.
    """
    return {(i.code, i.part) for i in validate_package(str(path)).issues}


def _new_issues(fixture: Path, target: Path):
    pre = _baseline_issues(fixture)
    return [
        i for i in validate_package(str(target)).issues
        if (i.code, i.part) not in pre and i.code not in _OBJECT_GRAPH_OWNED_CODES
    ]


def _scrub(fixture: Path, tmp_path: Path, **overrides) -> Dict[str, bytes]:
    """Run one scrub with everything off except the named settings."""
    import shutil

    tmp_path.mkdir(parents=True, exist_ok=True)
    target = tmp_path / "out.docx"
    shutil.copy(fixture, target)
    settings = MetadataCleaningSettings.from_preset("none")
    for name, value in overrides.items():
        setattr(settings, name, value)
    rewrite_docx_zip(str(target), settings)

    new = _new_issues(fixture, target)
    assert not new, f"scrub introduced package-integrity issues: {new}"

    with zipfile.ZipFile(target) as zin:
        return {name: zin.read(name) for name in zin.namelist()}


def _all_bytes(parts: Dict[str, bytes]) -> bytes:
    return b"".join(parts.values())


class TestExtendedDublinCore:
    def test_extended_properties_are_removed(self, fixture_docx, tmp_path):
        parts = _scrub(fixture_docx, tmp_path, clean_dublin_core_extended=True)
        core = parts["docProps/core.xml"]
        for key in ("dc_rights", "dc_publisher", "dc_source"):
            assert V[key].encode() not in core, key
        assert b"Acme Legal Memo" not in core

    def test_they_survive_when_the_setting_is_off(self, fixture_docx, tmp_path):
        parts = _scrub(fixture_docx, tmp_path, clean_author=True)
        assert V["dc_rights"].encode() in parts["docProps/core.xml"]


class TestSensitivityLabels:
    def test_label_is_kept_by_default(self, fixture_docx, tmp_path):
        parts = _scrub(fixture_docx, tmp_path, clean_custom_properties=True)
        assert "docMetadata/LabelInfo.xml" in parts
        assert "docProps/custom.xml" in parts, (
            "the custom-properties scrub took the sensitivity label with it (R4)"
        )
        custom = parts["docProps/custom.xml"]
        assert b"MSIP_Label_" in custom
        assert V["label_site_id"].encode() in custom
        # Everything that is *not* a label still goes.
        assert V["sharepoint_doc_id"].encode() not in custom
        assert b"Priya Raman" not in custom

    def test_opting_in_removes_the_part_and_the_properties(self, fixture_docx, tmp_path):
        parts = _scrub(
            fixture_docx, tmp_path,
            clean_sensitivity_labels=True, clean_custom_properties=True,
        )
        assert "docMetadata/LabelInfo.xml" not in parts
        assert "docProps/custom.xml" not in parts
        assert V["label_site_id"].encode() not in _all_bytes(parts)

    def test_opting_in_without_the_custom_property_scrub(self, fixture_docx, tmp_path):
        parts = _scrub(fixture_docx, tmp_path, clean_sensitivity_labels=True)
        assert "docMetadata/LabelInfo.xml" not in parts
        custom = parts["docProps/custom.xml"]
        assert b"MSIP_Label_" not in custom
        # A property that is not a label is not this setting's business.
        assert V["sharepoint_doc_id"].encode() in custom

    def test_a_retained_label_is_warned_about(self, fixture_docx):
        from marcut.docx_pkg.probes.base import InspectContext
        from marcut.docx_pkg.probes.registry import REGISTRY
        from marcut.docx_pkg.opc.package import OpcPackage

        settings = MetadataCleaningSettings.from_preset("balanced")
        ctx = InspectContext(settings=settings)
        probe = REGISTRY.get("container.sensitivity_labels")
        probe.inspect(OpcPackage.open(str(fixture_docx)), ctx)
        assert any(w["code"] == "SENSITIVITY_LABEL_RETAINED" for w in ctx.warnings)


class TestEditorState:
    def test_view_zoom_locale_and_shape_ids_go(self, fixture_docx, tmp_path):
        parts = _scrub(fixture_docx, tmp_path, clean_editor_state=True)
        settings = parts["word/settings.xml"]
        # Prefix-agnostic: the fixture's settings.xml is re-serialized by
        # ElementTree, which binds WordprocessingML to ``ns0`` rather than
        # ``w``. Asserting on ``<w:view`` would pass vacuously.
        for marker in (b":view", b":zoom", b"activeWritingStyle",
                       b"decimalSymbol", b"shapeDefaults", b"trackRevisions"):
            assert marker not in settings, marker

    def test_the_privacy_flags_are_removed_not_set(self, fixture_docx, tmp_path):
        """Word honours w:removePersonalInformation by rewriting every
        revision author to "Author" and dropping every w:date on the next
        save -- which is Marcut's own track-changes audit trail (P6-F4)."""
        parts = _scrub(fixture_docx, tmp_path, clean_editor_state=True)
        settings = parts["word/settings.xml"]
        assert b"removePersonalInformation" not in settings
        assert b"removeDateAndTime" not in settings

    def test_rendered_page_breaks_go_from_the_story(self, fixture_docx, tmp_path):
        parts = _scrub(fixture_docx, tmp_path, clean_editor_state=True)
        assert b"lastRenderedPageBreak" not in parts["word/document.xml"]

    def test_the_glossary_settings_part_is_covered_too(self, fixture_docx, tmp_path):
        parts = _scrub(fixture_docx, tmp_path, clean_editor_state=True)
        assert b":view" not in parts["word/glossary/settings.xml"]

    def test_nothing_moves_when_the_setting_is_off(self, fixture_docx, tmp_path):
        parts = _scrub(fixture_docx, tmp_path, clean_author=True)
        assert b":zoom" in parts["word/settings.xml"]


class TestDocumentProtection:
    def test_the_password_verifier_is_removed_with_a_warning(self, fixture_docx, tmp_path):
        import shutil

        target = tmp_path / "prot.docx"
        shutil.copy(fixture_docx, target)
        settings = MetadataCleaningSettings.from_preset("none")
        settings.clean_doc_security = True
        warnings: list = []
        rewrite_docx_zip(str(target), settings, warnings=warnings)

        with zipfile.ZipFile(target) as zin:
            data = zin.read("word/settings.xml")
        assert V["protection_hash"].encode() not in data
        assert b"documentProtection" not in data
        assert any(w["code"] == "DOCUMENT_PROTECTION_REMOVED" for w in warnings), warnings


class TestDocumentGuidDeepening:
    def test_w15_doc_id_and_datastore_item_id_go(self, fixture_docx, tmp_path):
        parts = _scrub(fixture_docx, tmp_path, clean_document_guid=True)
        assert V["w15_doc_id"].encode() not in parts["word/settings.xml"]
        props = parts["customXml/itemProps1.xml"]
        assert b"itemID" not in props


class TestStyleAndFontFingerprints:
    def test_latent_styles_rsids_and_unreferenced_styles_go(self, fixture_docx, tmp_path):
        parts = _scrub(fixture_docx, tmp_path, clean_style_fingerprint=True)
        styles = parts["word/styles.xml"]
        assert b"latentStyles" not in styles
        assert b"personalCompose" not in styles
        assert V["unreferenced_style"].encode() not in styles
        assert "word/stylesWithEffects.xml" not in parts

    def test_a_referenced_custom_style_is_kept(self, fixture_docx, tmp_path):
        parts = _scrub(fixture_docx, tmp_path, clean_style_fingerprint=True)
        styles = parts["word/styles.xml"]
        # Normal is referenced from every paragraph and is a default style.
        assert b'styleId="Normal"' in styles

    def test_font_signatures_and_unreferenced_fonts_go(self, fixture_docx, tmp_path):
        parts = _scrub(fixture_docx, tmp_path, clean_font_fingerprint=True)
        fonts = parts["word/fontTable.xml"]
        assert b"panose1" not in fonts
        assert b"<w:sig" not in fonts
        assert V["unreferenced_font"].encode() not in fonts


class TestThemeIdentity:
    def test_theme_and_family_names_are_reset(self, fixture_docx, tmp_path):
        parts = _scrub(fixture_docx, tmp_path, clean_theme_identity=True)
        theme = parts["word/theme/theme1.xml"]
        assert V["theme_name"].encode() not in theme
        assert V["theme_family_id"].encode() not in theme
        assert V["theme_family_name"].encode() not in theme
        assert b'name="Office Theme"' in theme


class TestNumberingIds:
    def test_nsid_and_tmpl_are_renumbered_deterministically(self, fixture_docx, tmp_path):
        first = _scrub(fixture_docx, tmp_path / "a", clean_numbering_ids=True)
        second = _scrub(fixture_docx, tmp_path / "b", clean_numbering_ids=True)
        numbering = first["word/numbering.xml"]
        assert V["numbering_nsid"].encode() not in numbering
        assert V["numbering_tmpl"].encode() not in numbering
        assert b"numIdMacAtCleanup" not in numbering
        assert numbering == second["word/numbering.xml"], "renumbering is not deterministic"


class TestPeopleIdentities:
    def test_presence_info_goes_and_the_author_is_anonymized(self, fixture_docx, tmp_path):
        parts = _scrub(
            fixture_docx, tmp_path,
            clean_people_identities=True, clean_review_comments_visible=True,
        )
        people = parts["word/people.xml"]
        assert V["person_user_id"].encode() not in people
        assert V["person_author"].encode() not in people
        assert b'w15:author="Author"' in people

    def test_the_part_goes_when_nothing_can_reference_it(self, fixture_docx, tmp_path):
        parts = _scrub(
            fixture_docx, tmp_path,
            clean_people_identities=True,
            clean_review_comments_visible=True,
            clean_review_comments_hidden=True,
            clean_track_changes=True,
        )
        assert "word/people.xml" not in parts
        assert V["person_user_id"].encode() not in _all_bytes(parts)

    def test_comment_utc_timestamps_go_with_the_hidden_comment_setting(
        self, fixture_docx, tmp_path
    ):
        parts = _scrub(fixture_docx, tmp_path, clean_review_comments_hidden=True)
        assert V["comment_date_utc"].encode() not in parts["word/commentsExtensible.xml"]


class TestChartCachesAndLabels:
    def test_source_formulas_and_external_data_go_but_numbers_stay(
        self, fixture_docx, tmp_path
    ):
        parts = _scrub(fixture_docx, tmp_path, clean_chart_caches=True)
        chart = parts["word/charts/chart1.xml"]
        assert V["chart_formula"].encode() not in chart
        assert b"externalData" not in chart
        assert b"1250000" in chart, "the numeric cache is what makes the chart render"
        assert "word/embeddings/chartWorkbook.xlsx" not in parts

    def test_chartex_source_references_go_too(self, fixture_docx, tmp_path):
        parts = _scrub(fixture_docx, tmp_path, clean_chart_caches=True)
        assert V["chartex_formula"].encode() not in parts["word/charts/chartEx1.xml"]

    def test_label_text_is_blanked_and_numbers_are_not(self, fixture_docx, tmp_path):
        parts = _scrub(fixture_docx, tmp_path, clean_chart_labels=True)
        chart = parts["word/charts/chart1.xml"]
        assert b"Acme Holdings" not in chart
        assert b"Priya Raman" not in chart
        assert b"Acme pipeline by partner" not in chart
        assert b"1250000" in chart, (
            "F14: the blanket }v rule used to replace the chart's own data"
        )
        assert b"870000" in chart

    def test_a_chartex_part_survives_the_extension_strip(self, fixture_docx, tmp_path):
        parts = _scrub(
            fixture_docx, tmp_path,
            clean_microsoft_extension_xml=True, clean_nonstandard_xml=True,
        )
        chart_ex = parts["word/charts/chartEx1.xml"]
        assert b"chartData" in chart_ex
        assert b"London" in chart_ex


class TestWebExtensions:
    def test_every_add_in_part_is_removed(self, fixture_docx, tmp_path):
        parts = _scrub(fixture_docx, tmp_path, clean_web_extensions=True)
        assert not [n for n in parts if n.startswith("word/webextensions/")]
        assert V["web_extension_store_id"].encode() not in _all_bytes(parts)

    def test_they_stay_when_the_setting_is_off(self, fixture_docx, tmp_path):
        parts = _scrub(fixture_docx, tmp_path, clean_author=True)
        assert "word/webextensions/webextension1.xml" in parts


class TestPresets:
    @pytest.mark.parametrize("preset", ["balanced", "maximum"])
    def test_a_whole_preset_scrub_stays_valid(self, fixture_docx, tmp_path, preset):
        import shutil

        target = tmp_path / f"{preset}.docx"
        shutil.copy(fixture_docx, target)
        rewrite_docx_zip(str(target), MetadataCleaningSettings.from_preset(preset))
        assert not _new_issues(fixture_docx, target)

    def test_maximum_removes_the_p6_identities(self, fixture_docx, tmp_path):
        import shutil

        target = tmp_path / "maximum.docx"
        shutil.copy(fixture_docx, target)
        rewrite_docx_zip(str(target), MetadataCleaningSettings.from_preset("maximum"))
        with zipfile.ZipFile(target) as zin:
            blob = b"".join(zin.read(n) for n in zin.namelist())
        for key in (
            "person_user_id", "theme_family_id", "numbering_nsid",
            "web_extension_store_id", "dc_rights", "unreferenced_font",
        ):
            assert V[key].encode() not in blob, key

    def test_maximum_keeps_the_sensitivity_label(self, fixture_docx, tmp_path):
        """R4: even at maximum, removing a classification stays opt-in."""
        import shutil

        target = tmp_path / "maximum_label.docx"
        shutil.copy(fixture_docx, target)
        rewrite_docx_zip(str(target), MetadataCleaningSettings.from_preset("maximum"))
        with zipfile.ZipFile(target) as zin:
            assert "docMetadata/LabelInfo.xml" in zin.namelist()
