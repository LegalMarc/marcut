"""The F9 tracked-revision gaps, and author anonymization (P2).

Two independent things, both about revisions that name a person:

1. ``docx_revisions.accept_revisions_in_xml_bytes`` used to leave whole
   classes of revision element behind -- table-cell revisions, numbering
   changes, the custom-XML range markers, three ``*Change`` elements -- and
   to skip header/footer parts whose names are not ``header<digits>.xml``.
   Every one of those carries ``w:author`` and ``w:date``, so "changes
   accepted" could still ship the editors' names.
2. ``anonymize_revision_authors`` covers the other direction: changes and
   comments the user deliberately *keeps*.
"""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from docx import Document

from marcut.docx_pkg.probes.revisions import (
    ANONYMOUS_AUTHOR,
    ANONYMOUS_INITIALS,
    anonymize_revision_authors_bytes,
)
from marcut.docx_pkg.settings import MetadataCleaningSettings
from marcut.docx_pkg.zip_postprocess import rewrite_docx_zip
from marcut.docx_revisions import (
    _is_revision_part,
    accept_revisions_in_docx_bytes,
    accept_revisions_in_xml_bytes,
)

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_W16CEX = "http://schemas.microsoft.com/office/word/2018/wordml/cex"
_W16CID = "http://schemas.microsoft.com/office/word/2016/wordml/cid"

#: Every revision element the pre-P2 accept pass ignored, with the parent it
#: legally appears in, so each fixture is real WordprocessingML rather than a
#: bare element in a body.
NEWLY_HANDLED = {
    "cellIns": '<w:tbl><w:tr><w:tc><w:tcPr><w:cellIns {attrs}/></w:tcPr><w:p/></w:tc></w:tr></w:tbl>',
    "cellDel": '<w:tbl><w:tr><w:tc><w:tcPr><w:cellDel {attrs}/></w:tcPr><w:p/></w:tc></w:tr></w:tbl>',
    "cellMerge": '<w:tbl><w:tr><w:tc><w:tcPr><w:cellMerge {attrs}/></w:tcPr><w:p/></w:tc></w:tr></w:tbl>',
    "numberingChange": '<w:p><w:pPr><w:numberingChange {attrs}/></w:pPr></w:p>',
    "customXmlInsRangeStart": '<w:p><w:customXmlInsRangeStart {attrs}/></w:p>',
    "customXmlInsRangeEnd": '<w:p><w:customXmlInsRangeEnd w:id="1"/></w:p>',
    "customXmlDelRangeStart": '<w:p><w:customXmlDelRangeStart {attrs}/></w:p>',
    "customXmlDelRangeEnd": '<w:p><w:customXmlDelRangeEnd w:id="1"/></w:p>',
    "customXmlMoveFromRangeStart": '<w:p><w:customXmlMoveFromRangeStart {attrs}/></w:p>',
    "customXmlMoveFromRangeEnd": '<w:p><w:customXmlMoveFromRangeEnd w:id="1"/></w:p>',
    "customXmlMoveToRangeStart": '<w:p><w:customXmlMoveToRangeStart {attrs}/></w:p>',
    "customXmlMoveToRangeEnd": '<w:p><w:customXmlMoveToRangeEnd w:id="1"/></w:p>',
    "trPrChange": '<w:tbl><w:tr><w:trPr><w:trPrChange {attrs}><w:trPr/></w:trPrChange></w:trPr></w:tr></w:tbl>',
    "tblPrExChange": '<w:tbl><w:tr><w:tblPrEx><w:tblPrExChange {attrs}><w:tblPrEx/></w:tblPrExChange></w:tblPrEx></w:tr></w:tbl>',
}

_ATTRS = 'w:id="1" w:author="Dana Reviewer" w:date="2024-03-04T05:06:00Z"'


def _document(inner: str) -> bytes:
    return (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{_W}"><w:body>{inner}</w:body></w:document>'
    ).encode()


class TestAcceptCoversTheNewElements:
    @pytest.mark.parametrize("tag", sorted(NEWLY_HANDLED))
    def test_element_and_its_authorship_are_gone(self, tag):
        xml = _document(NEWLY_HANDLED[tag].format(attrs=_ATTRS))
        cleaned, changed = accept_revisions_in_xml_bytes(xml)
        assert changed, f"{tag} was not recognised as a revision at all"
        assert f"<w:{tag}".encode() not in cleaned
        assert b"Dana Reviewer" not in cleaned

    def test_a_document_with_no_revisions_is_returned_untouched(self):
        xml = _document("<w:p><w:r><w:t>plain</w:t></w:r></w:p>")
        cleaned, changed = accept_revisions_in_xml_bytes(xml)
        assert not changed
        assert cleaned == xml

    def test_deleted_paragraph_mark_loses_its_author(self):
        """``w:del`` inside ``w:pPr/w:rPr`` marks a deleted paragraph mark.

        Accepting it in Word also merges the paragraph with the next one,
        which this deliberately does not attempt (see the deviation note in
        docs/design/metadata_inventory_v2.md) -- but the author and date
        must not survive either way.
        """
        xml = _document(
            f'<w:p><w:pPr><w:rPr><w:del {_ATTRS}/></w:rPr></w:pPr>'
            "<w:r><w:t>kept</w:t></w:r></w:p>"
        )
        cleaned, changed = accept_revisions_in_xml_bytes(xml)
        assert changed
        assert b"Dana Reviewer" not in cleaned
        assert b"kept" in cleaned


class TestTableRevisionAcceptedAsMarkerWarning:
    """Q2 follow-up: ``w:cellDel``/``w:cellMerge`` are accepted as markers
    only (the F9 deviation -- rebuilding a table grid from outside the
    object graph risks a package Word refuses to open). That must not be
    silent: ``TABLE_REVISION_ACCEPTED_AS_MARKER`` names the gap between
    "marker removed" and "Word's own accept-all would also rebuild the
    grid"."""

    @pytest.mark.parametrize("tag", ["cellDel", "cellMerge"])
    def test_warning_is_emitted_when_a_warnings_list_is_given(self, tag):
        xml = _document(NEWLY_HANDLED[tag].format(attrs=_ATTRS))
        warnings: list = []
        cleaned, changed = accept_revisions_in_xml_bytes(xml, warnings=warnings)
        assert changed
        codes = {w["code"] for w in warnings}
        assert "TABLE_REVISION_ACCEPTED_AS_MARKER" in codes

    def test_cell_ins_does_not_warn(self):
        """``w:cellIns`` marks an already-present cell; dropping its marker
        alone is exactly what Word's own accept-all does too."""
        xml = _document(NEWLY_HANDLED["cellIns"].format(attrs=_ATTRS))
        warnings: list = []
        cleaned, changed = accept_revisions_in_xml_bytes(xml, warnings=warnings)
        assert changed
        assert not any(w["code"] == "TABLE_REVISION_ACCEPTED_AS_MARKER" for w in warnings)

    def test_no_warning_without_a_table_revision(self):
        xml = _document(f'<w:p><w:ins {_ATTRS}><w:r><w:t>x</w:t></w:r></w:ins></w:p>')
        warnings: list = []
        accept_revisions_in_xml_bytes(xml, warnings=warnings)
        assert warnings == []

    def test_no_warnings_list_means_no_crash(self):
        """The default (``warnings=None``) must keep working -- most
        callers don't pass one."""
        xml = _document(NEWLY_HANDLED["cellDel"].format(attrs=_ATTRS))
        cleaned, changed = accept_revisions_in_xml_bytes(xml)
        assert changed

    def test_warning_names_the_part_through_the_docx_level_call(self, tmp_path):
        path = tmp_path / "table.docx"
        document = Document()
        document.add_paragraph("body")
        document.save(str(path))
        body = _document(NEWLY_HANDLED["cellDel"].format(attrs=_ATTRS))
        buffer = io.BytesIO()
        with zipfile.ZipFile(path) as zin, zipfile.ZipFile(buffer, "w") as zout:
            for item in zin.infolist():
                data = body if item.filename == "word/document.xml" else zin.read(item.filename)
                zout.writestr(item, data)
        path.write_bytes(buffer.getvalue())

        warnings: list = []
        cleaned, changed = accept_revisions_in_docx_bytes(str(path), warnings=warnings)
        assert changed
        matches = [w for w in warnings if w["code"] == "TABLE_REVISION_ACCEPTED_AS_MARKER"]
        assert matches
        assert "word/document.xml" in matches[0]["details"]


class TestRevisionPartSelection:
    @pytest.mark.parametrize("name", [
        "word/document.xml", "word/footnotes.xml", "word/endnotes.xml",
        "word/comments.xml", "word/header1.xml", "word/footer2.xml",
    ])
    def test_conventional_parts_are_still_selected(self, name):
        assert _is_revision_part(name)

    @pytest.mark.parametrize("name", [
        "word/header.xml", "word/headerFirst.xml", "word/footerEven.xml",
    ])
    def test_non_numeric_header_and_footer_names_are_selected(self, name):
        """F9: a digits-only pattern skipped these parts entirely."""
        assert _is_revision_part(name)

    @pytest.mark.parametrize("name", [
        "word/styles.xml", "word/headers/one.xml", "customXml/item1.xml",
    ])
    def test_unrelated_parts_are_not_selected(self, name):
        assert not _is_revision_part(name)

    @pytest.mark.parametrize("name", [
        "word/glossary/document.xml", "word/glossary/footnotes.xml",
        "word/glossary/endnotes.xml", "word/glossary/comments.xml",
        "word/glossary/header1.xml", "word/glossary/footer1.xml",
        "word/glossary/headerFirst.xml",
    ])
    def test_glossary_parts_are_selected(self, name):
        """F5: ``word/glossary/*`` (the building-blocks/AutoText part
        family) was entirely absent here, even though
        ``docx_pkg/probes/revisions.py``'s ``_is_revision_bearing`` already
        selects it for the ``anonymize_revision_authors`` scrub -- the two
        must agree on what counts as a revision-bearing part."""
        assert _is_revision_part(name)

    def test_a_non_numeric_header_is_actually_processed(self, tmp_path):
        path = tmp_path / "hdr.docx"
        document = Document()
        document.add_paragraph("body")
        document.save(str(path))
        header = _document(
            f'<w:p><w:ins {_ATTRS}><w:r><w:t>secret insert</w:t></w:r></w:ins></w:p>'
        )
        buffer = io.BytesIO()
        with zipfile.ZipFile(path) as zin, zipfile.ZipFile(buffer, "w") as zout:
            for item in zin.infolist():
                zout.writestr(item, zin.read(item.filename))
            zout.writestr("word/headerFirst.xml", header)
        path.write_bytes(buffer.getvalue())

        cleaned, changed = accept_revisions_in_docx_bytes(str(path))
        assert changed
        with zipfile.ZipFile(io.BytesIO(cleaned)) as z:
            result = z.read("word/headerFirst.xml")
        assert b"Dana Reviewer" not in result
        assert b"secret insert" in result, "an accepted insertion keeps its text"

    def test_a_glossary_document_part_is_actually_processed(self, tmp_path):
        path = tmp_path / "glossary.docx"
        document = Document()
        document.add_paragraph("body")
        document.save(str(path))
        glossary_doc = _document(
            f'<w:p><w:ins {_ATTRS}><w:r><w:t>secret insert</w:t></w:r></w:ins></w:p>'
        )
        buffer = io.BytesIO()
        with zipfile.ZipFile(path) as zin, zipfile.ZipFile(buffer, "w") as zout:
            for item in zin.infolist():
                zout.writestr(item, zin.read(item.filename))
            zout.writestr("word/glossary/document.xml", glossary_doc)
        path.write_bytes(buffer.getvalue())

        cleaned, changed = accept_revisions_in_docx_bytes(str(path))
        assert changed
        with zipfile.ZipFile(io.BytesIO(cleaned)) as z:
            result = z.read("word/glossary/document.xml")
        assert b"Dana Reviewer" not in result
        assert b"secret insert" in result, "an accepted insertion keeps its text"


class TestAnonymizeBytes:
    def _state(self) -> dict:
        return {}

    def test_author_initials_and_date_are_replaced(self):
        xml = _document(
            '<w:p><w:ins w:id="1" w:author="Dana Reviewer" w:initials="DR" '
            'w:date="2024-03-04T05:06:00Z"><w:r><w:t>x</w:t></w:r></w:ins></w:p>'
        )
        out, changed = anonymize_revision_authors_bytes(xml, self._state())
        assert changed
        assert f'w:author="{ANONYMOUS_AUTHOR}"'.encode() in out
        assert f'w:initials="{ANONYMOUS_INITIALS}"'.encode() in out
        assert b"w:date=" not in out
        assert b"Dana Reviewer" not in out

    @pytest.mark.parametrize("tag", [
        "ins", "del", "moveFrom", "moveTo", "rPrChange", "pPrChange",
        "sectPrChange", "tblPrChange", "tblGridChange", "tcPrChange",
        "trPrChange", "tblPrExChange", "cellIns", "cellDel", "cellMerge",
        "numberingChange", "comment",
    ])
    def test_every_authored_element_kind_is_covered(self, tag):
        xml = _document(f'<w:p><w:{tag} {_ATTRS}/></w:p>')
        out, changed = anonymize_revision_authors_bytes(xml, self._state())
        assert changed
        assert b"Dana Reviewer" not in out
        assert b"2024-03-04" not in out

    def test_preserved_authors_are_left_alone(self):
        xml = _document(
            '<w:p><w:ins w:id="1" w:author="Marcut" w:date="2024-03-04T05:06:00Z">'
            "<w:r><w:t>x</w:t></w:r></w:ins></w:p>"
        )
        state = {"revisions.preserve_authors": frozenset({"Marcut"})}
        out, changed = anonymize_revision_authors_bytes(xml, state)
        assert not changed
        assert out == xml

    def test_unparseable_bytes_come_back_untouched(self):
        out, changed = anonymize_revision_authors_bytes(b"<w:document", self._state())
        assert not changed
        assert out == b"<w:document"

    def test_already_anonymous_content_reports_no_change(self):
        xml = _document(
            f'<w:p><w:ins w:id="1" w:author="{ANONYMOUS_AUTHOR}" '
            f'w:initials="{ANONYMOUS_INITIALS}"><w:r><w:t>x</w:t></w:r></w:ins></w:p>'
        )
        out, changed = anonymize_revision_authors_bytes(xml, self._state())
        assert not changed
        assert out == xml


class TestPeopleXml:
    """F2: ``word/people.xml``'s ``w15:person``/``w15:presenceInfo`` is a
    second author-identity surface ``_AUTHORED_QNAMES`` (all ``w:``
    namespace) never covered -- balanced shipped the AAD ``w15:userId`` and
    display name intact even with ``anonymize_revision_authors`` on."""

    _W15 = "http://schemas.microsoft.com/office/word/2012/wordml"

    def _people_xml(self, author: str = "Dana Reviewer") -> bytes:
        return (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w15:people xmlns:w15="{self._W15}">'
            f'<w15:person w15:author="{author}">'
            f'<w15:presenceInfo w15:providerId="AD" w15:userId="S-1-5-21-1111-2222-3333-4444"/>'
            f"</w15:person>"
            f"</w15:people>"
        ).encode()

    def test_author_is_anonymized_and_presence_info_is_removed(self):
        xml = self._people_xml()
        out, changed = anonymize_revision_authors_bytes(xml, {})
        assert changed
        assert f'w15:author="{ANONYMOUS_AUTHOR}"'.encode() in out
        assert b"Dana Reviewer" not in out
        assert b"presenceInfo" not in out
        assert b"S-1-5-21-1111-2222-3333-4444" not in out

    def test_preserved_marcut_author_is_left_alone(self):
        xml = self._people_xml(author="Marcut")
        state = {"revisions.preserve_authors": frozenset({"Marcut"})}
        out, changed = anonymize_revision_authors_bytes(xml, state)
        assert not changed
        assert out == xml
        assert b"presenceInfo" in out

    def test_end_to_end_through_the_zip_rewrite(self, tmp_path):
        """``word/people.xml`` is already selected by ``_is_revision_bearing``
        -- this proves the stream-phase ``apply`` actually reaches it."""
        document = Document()
        document.add_paragraph("body")
        path = tmp_path / "people.docx"
        document.save(str(path))
        buffer = io.BytesIO()
        with zipfile.ZipFile(path) as zin, zipfile.ZipFile(buffer, "w") as zout:
            for item in zin.infolist():
                zout.writestr(item, zin.read(item.filename))
            zout.writestr("word/people.xml", self._people_xml())
        path.write_bytes(buffer.getvalue())

        settings = MetadataCleaningSettings.from_preset("none")
        settings.anonymize_revision_authors = True
        rewrite_docx_zip(str(path), settings)
        with zipfile.ZipFile(path) as z:
            data = z.read("word/people.xml")
        assert b"Dana Reviewer" not in data
        assert b"presenceInfo" not in data


class TestDurableIds:
    def _comments_ids(self) -> bytes:
        return (
            f'<?xml version="1.0"?><w16cid:commentsIds xmlns:w16cid="{_W16CID}">'
            f'<w16cid:commentId w16cid:paraId="0A1B2C3D" w16cid:durableId="7F3C91AA"/>'
            f'<w16cid:commentId w16cid:paraId="1A1B2C3D" w16cid:durableId="11223344"/>'
            f"</w16cid:commentsIds>"
        ).encode()

    def _comments_extensible(self) -> bytes:
        return (
            f'<?xml version="1.0"?><w16cex:commentsExtensible xmlns:w16cex="{_W16CEX}">'
            f'<w16cex:commentExtensible w16cex:durableId="7F3C91AA" '
            f'w16cex:dateUtc="2024-03-04T05:06:00Z"/>'
            f"</w16cex:commentsExtensible>"
        ).encode()

    def test_durable_ids_are_renumbered_and_dates_dropped(self):
        state: dict = {}
        ids_out, changed = anonymize_revision_authors_bytes(self._comments_ids(), state)
        assert changed
        assert b"7F3C91AA" not in ids_out
        assert b"11223344" not in ids_out

        ext_out, changed = anonymize_revision_authors_bytes(self._comments_extensible(), state)
        assert changed
        assert b"dateUtc" not in ext_out
        assert b"7F3C91AA" not in ext_out

    def test_the_same_id_maps_the_same_way_across_the_family(self):
        """The join between ``commentsIds`` and ``commentsExtensible`` is the
        durable id; renumbering them independently would break it."""
        state: dict = {}
        ids_out, _ = anonymize_revision_authors_bytes(self._comments_ids(), state)
        ext_out, _ = anonymize_revision_authors_bytes(self._comments_extensible(), state)
        mapping = state["revisions.durable_ids"]
        replacement = mapping["7F3C91AA"]
        assert replacement.encode() in ids_out
        assert replacement.encode() in ext_out
        assert len(set(mapping.values())) == len(mapping), "ids must stay distinct"

    def test_the_mapping_is_not_derived_from_the_original_id(self):
        """A content-derived replacement would still correlate copies."""
        first: dict = {}
        second: dict = {}
        anonymize_revision_authors_bytes(self._comments_ids(), first)
        reordered = self._comments_ids().replace(b"7F3C91AA", b"ZZZZZZZZ")
        anonymize_revision_authors_bytes(reordered, second)
        assert first["revisions.durable_ids"]["7F3C91AA"] == second["revisions.durable_ids"]["ZZZZZZZZ"]


class TestEndToEndThroughTheZipRewrite:
    def _docx_with_a_retained_revision(self, path: Path) -> None:
        document = Document()
        document.add_paragraph("body")
        document.save(str(path))
        body = _document(
            f'<w:p><w:ins {_ATTRS} w:initials="DR"><w:r><w:t>inserted</w:t></w:r></w:ins></w:p>'
        )
        buffer = io.BytesIO()
        with zipfile.ZipFile(path) as zin, zipfile.ZipFile(buffer, "w") as zout:
            for item in zin.infolist():
                data = body if item.filename == "word/document.xml" else zin.read(item.filename)
                zout.writestr(item, data)
        path.write_bytes(buffer.getvalue())

    def _settings(self, **overrides) -> MetadataCleaningSettings:
        settings = MetadataCleaningSettings.from_preset("none")
        for key, value in overrides.items():
            setattr(settings, key, value)
        return settings

    def test_setting_on_anonymizes_the_surviving_revision(self, tmp_path):
        path = tmp_path / "keep.docx"
        self._docx_with_a_retained_revision(path)
        rewrite_docx_zip(str(path), self._settings(anonymize_revision_authors=True))
        with zipfile.ZipFile(path) as z:
            data = z.read("word/document.xml")
        assert b"Dana Reviewer" not in data
        assert b"inserted" in data, "the change itself is retained, only its authorship goes"

    def test_setting_off_leaves_the_author_in_place(self, tmp_path):
        path = tmp_path / "keep.docx"
        self._docx_with_a_retained_revision(path)
        rewrite_docx_zip(str(path), self._settings(anonymize_revision_authors=False))
        with zipfile.ZipFile(path) as z:
            assert b"Dana Reviewer" in z.read("word/document.xml")

    def test_marcut_own_revisions_survive_anonymization(self, tmp_path):
        path = tmp_path / "marcut.docx"
        self._docx_with_a_retained_revision(path)
        rewrite_docx_zip(
            str(path),
            self._settings(anonymize_revision_authors=True),
            preserve_authors=("Dana Reviewer",),
        )
        with zipfile.ZipFile(path) as z:
            assert b"Dana Reviewer" in z.read("word/document.xml")

    def test_the_probe_records_an_anonymized_action(self, tmp_path):
        from marcut.inventory_schema import Action

        path = tmp_path / "keep.docx"
        self._docx_with_a_retained_revision(path)
        actions: list = []
        rewrite_docx_zip(
            str(path), self._settings(anonymize_revision_authors=True), actions=actions
        )
        recorded = [a for a in actions if a.probe_id == "revisions.authorship"]
        assert recorded and recorded[0].action is Action.ANONYMIZED


class TestInspect:
    def test_the_probe_reports_authors_and_dates(self, tmp_path):
        from marcut.docx_pkg.opc.package import OpcPackage
        from marcut.docx_pkg.probes.base import InspectContext
        from marcut.docx_pkg.probes.revisions import RevisionAuthorshipProbe

        path = tmp_path / "keep.docx"
        TestEndToEndThroughTheZipRewrite()._docx_with_a_retained_revision(path)
        with OpcPackage.open(str(path)) as pkg:
            findings = RevisionAuthorshipProbe().inspect(
                pkg, InspectContext(settings=MetadataCleaningSettings())
            )
        assert findings
        finding = findings[0]
        assert finding.part == "word/document.xml"
        assert finding.before["authors"] == ["Dana Reviewer"]
        assert finding.before["initials"] == ["DR"]
        assert finding.before["dated_elements"] == 1
