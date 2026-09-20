"""The docProps and settings.xml scrubs, now stream probes (P8).

``MetadataHardener.scrub_metadata`` used to do all of this on the live
``python-docx`` object graph: fifteen core properties, thirteen extended
ones and six ``word/settings.xml`` surfaces, none of which needs the
redaction index -- the one thing the object graph has that the stream does
not. They are ``probes/docprops.py`` and ``probes/settings_part.py`` now,
and ``OBJECT_GRAPH_DELEGATES`` is thirty-four entries shorter.

The end-to-end equivalence of the move is pinned by the golden snapshots,
which run the whole ``DocxMap`` path and did not move. These pin the
behavior a bare ``rewrite_docx_zip()`` now has, which it did not before.
"""
from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Dict

import pytest

from marcut.docx_pkg.probes.registry import OBJECT_GRAPH_DELEGATES
from marcut.docx_pkg.settings import MetadataCleaningSettings
from marcut.docx_pkg.zip_postprocess import rewrite_docx_zip
from tests.docx_io_golden import fixtures as fx


@pytest.fixture()
def kitchen_sink(tmp_path: Path) -> Path:
    path = tmp_path / "kitchen_sink_v2.docx"
    fx.build_kitchen_sink_v2_docx(str(path))
    return path


def _scrub(path: Path, **overrides) -> Dict[str, bytes]:
    settings = MetadataCleaningSettings.from_preset("none")
    for name, value in overrides.items():
        setattr(settings, name, value)
    rewrite_docx_zip(str(path), settings)
    with zipfile.ZipFile(path) as zin:
        return {name: zin.read(name) for name in zin.namelist()}


class TestCoreProperties:
    def test_the_author_goes_with_the_element(self, kitchen_sink):
        parts = _scrub(kitchen_sink, clean_author=True)
        core = parts["docProps/core.xml"]
        assert b"Golden Fixture Author" not in core
        assert b"creator" not in core

    def test_the_revision_is_reset_not_removed(self, kitchen_sink):
        """Word expects the element to exist; the object-graph pass set it
        to "1" rather than deleting it, and so does the probe."""
        parts = _scrub(kitchen_sink, clean_revision_number=True)
        core = parts["docProps/core.xml"].decode()
        assert "revision" in core
        assert ">1<" in core

    def test_a_setting_that_is_off_leaves_its_element_alone(self, kitchen_sink):
        parts = _scrub(kitchen_sink, clean_author=True)
        assert b"title" in parts["docProps/core.xml"]


class TestExtendedProperties:
    def test_the_company_element_is_removed(self, kitchen_sink):
        parts = _scrub(kitchen_sink, clean_company=True)
        assert b"Company" not in parts["docProps/app.xml"]

    def test_counts_are_zeroed_rather_than_removed(self, kitchen_sink):
        parts = _scrub(kitchen_sink, clean_statistics=True)
        app = parts["docProps/app.xml"].decode()
        assert "Words" in app and ">0<" in app

    def test_the_two_vector_statistics_are_left_alone(self, kitchen_sink):
        """``HeadingPairs``/``TitlesOfParts`` are reported by the same
        setting but were never scrubbed by the object-graph pass -- each
        is a vt:vector of part titles Word rebuilds on its next save, and
        removing one is a structural edit the move does not introduce."""
        parts = _scrub(kitchen_sink, clean_statistics=True)
        app = parts["docProps/app.xml"]
        assert b"HeadingPairs" in app
        assert b"TitlesOfParts" in app

    def test_flags_are_reset_to_false(self, kitchen_sink):
        parts = _scrub(kitchen_sink, clean_scale_crop=True)
        assert b"false" in parts["docProps/app.xml"]


class TestSettingsPart:
    @pytest.mark.parametrize("setting,marker", [
        ("clean_rsids", b"rsids"),
        ("clean_document_guid", b"docId"),
        ("clean_document_variables", b"docVars"),
        ("clean_mail_merge", b"mailMerge"),
    ])
    def test_the_element_goes(self, kitchen_sink, setting, marker):
        before = zipfile.ZipFile(kitchen_sink).read("word/settings.xml")
        if marker not in before:
            pytest.skip(f"the fixture carries no {marker.decode()}")
        parts = _scrub(kitchen_sink, **{setting: True})
        assert marker not in parts["word/settings.xml"]

    def test_the_proof_state_is_normalized_not_removed(self, kitchen_sink):
        parts = _scrub(kitchen_sink, clean_spell_grammar_state=True)
        settings_xml = parts["word/settings.xml"].decode()
        assert "proofState" in settings_xml
        assert 'spelling="clean"' in settings_xml
        assert 'grammar="clean"' in settings_xml

    def test_a_document_without_a_proof_state_gains_a_clean_one(self, tmp_path):
        """The absence of a proofState is itself a tell, so the pass
        creates one -- exactly what the object graph did."""
        from docx import Document

        path = tmp_path / "plain.docx"
        Document().save(str(path))
        parts = _scrub(path, clean_spell_grammar_state=True)
        assert b"proofState" in parts["word/settings.xml"]


class TestTheDelegateMapShrank:
    def test_no_docprops_or_settings_surface_still_delegates(self):
        stale = sorted(
            probe_id for probe_id in OBJECT_GRAPH_DELEGATES
            if probe_id.startswith(("docprops.", "settings."))
        )
        assert stale == []

    def test_every_remaining_delegate_needs_the_object_graph(self):
        """The map is down to the surfaces that genuinely cannot move:
        each one either needs the redaction index, edits the story tree the
        index is built over, or removes a relationship from the live
        package. The list is the documentation -- if it changes, the design
        doc's "why each one remains" table changes with it."""
        assert set(OBJECT_GRAPH_DELEGATES) == {
            "story.hidden_text",
            "story.invisible_objects",
            "story.data_bindings",
            "story.watermarks",
            "story.ink_elements",
            "story.alt_text",
            "story.form_defaults",
            "story.language_settings",
            "container.vba",
            "container.glossary",
            "container.hyperlink_rels",
            "container.comments_visible",
            "container.comments_state",
        }
