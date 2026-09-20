"""Pre-existing package-level defects the P6 re-review found (plan item 10).

Three of them, all reachable under a *default* preset, i.e. in shipped
output:

1. ``clean_headers_footers`` removed a header part and its relationship but
   left the ``w:headerReference`` that named it inside every ``w:sectPr``
   the object-graph hardener did not walk -- a paragraph-level section in a
   multi-section document reached through a path that skips the hardener,
   and the glossary document's own sections. That is a dangling ``r:id``,
   which ``validate_package`` fails an output on.
2. ``clean_microsoft_extension_xml`` (on by default, and in ``maximum``)
   classified the chartex namespace as a Microsoft *extension* and reduced
   ``word/charts/chartEx*.xml`` -- a whole modern chart -- to an empty
   ``cx:chartSpace``.
3. ``validate_package`` reported ``STYLE_REF_DANGLING`` for a built-in
   style id a document references without defining, which Word resolves
   from its own built-in table. It fired on the *input* side of the sample
   corpus, before any scrub ran.
"""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from docx import Document

from marcut.docx_pkg.opc.namespaces import FOREIGN, MS_EXTENSION, OOXML, classify_namespace
from marcut.docx_pkg.opc.validate import validate_package
from marcut.docx_pkg.settings import MetadataCleaningSettings
from marcut.docx_pkg.zip_postprocess import rewrite_docx_zip

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_CX = "http://schemas.microsoft.com/office/drawing/2014/chartex"

_HEADER_XML = (
    f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<w:hdr xmlns:w="{_W}"><w:p><w:r><w:t>Acme LLP - privileged</w:t></w:r></w:p></w:hdr>'
).encode()


def _patch_zip(path: Path, updates: dict, new_entries: dict | None = None) -> None:
    new_entries = new_entries or {}
    buffer = io.BytesIO()
    with zipfile.ZipFile(path, "r") as zin:
        existing = {item.filename for item in zin.infolist()}
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                item.date_time = (2020, 1, 1, 0, 0, 0)
                zout.writestr(item, updates.get(item.filename, zin.read(item.filename)))
            for name, data in new_entries.items():
                if name in existing:
                    continue
                info = zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                zout.writestr(info, data)
    path.write_bytes(buffer.getvalue())


def _add_relationship(rels: bytes, rel_id: str, reltype: str, target: str) -> bytes:
    marker = b"</Relationships>"
    entry = (
        f'<Relationship Id="{rel_id}" Type="{reltype}" Target="{target}"/>'
    ).encode()
    return rels.replace(marker, entry + marker)


def _add_override(content_types: bytes, part: str, content_type: str) -> bytes:
    marker = b"</Types>"
    entry = f'<Override PartName="{part}" ContentType="{content_type}"/>'.encode()
    return content_types.replace(marker, entry + marker)


@pytest.fixture()
def multi_section_docx(tmp_path: Path) -> Path:
    """Two sections, each with its own header, the first reference living in
    a paragraph-level ``w:pPr/w:sectPr`` rather than at the end of the body."""
    path = tmp_path / "multi-section.docx"
    document = Document()
    document.add_paragraph("Section one body.")
    document.add_paragraph("Section two body.")
    document.save(str(path))

    with zipfile.ZipFile(path) as zin:
        document_xml = zin.read("word/document.xml").decode()
        rels = zin.read("word/_rels/document.xml.rels")
        content_types = zin.read("[Content_Types].xml")

    section_break = (
        f'<w:p xmlns:w="{_W}" xmlns:r="{_R}"><w:pPr><w:sectPr>'
        f'<w:headerReference w:type="default" r:id="rIdHdr1"/>'
        f'</w:sectPr></w:pPr></w:p>'
    )
    document_xml = document_xml.replace("</w:body>", f"{section_break}</w:body>")
    document_xml = document_xml.replace(
        "<w:sectPr", '<w:sectPr><w:headerReference w:type="default" r:id="rIdHdr2"/>', 1
    )

    header_type = (
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/header"
    )
    for rel_id, target in (("rIdHdr1", "header1.xml"), ("rIdHdr2", "header2.xml")):
        rels = _add_relationship(rels, rel_id, header_type, target)
    for part in ("/word/header1.xml", "/word/header2.xml"):
        content_types = _add_override(
            content_types,
            part,
            "application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml",
        )
    _patch_zip(
        path,
        {"word/document.xml": document_xml.encode(),
         "word/_rels/document.xml.rels": rels,
         "[Content_Types].xml": content_types},
        {"word/header1.xml": _HEADER_XML, "word/header2.xml": _HEADER_XML},
    )
    return path


class TestSectionHeaderReferences:
    def test_input_validates_before_any_scrub(self, multi_section_docx: Path):
        assert validate_package(str(multi_section_docx)).ok

    def test_stream_pass_drops_references_to_removed_headers(self, multi_section_docx: Path):
        settings = MetadataCleaningSettings.from_preset("maximum")
        rewrite_docx_zip(str(multi_section_docx), settings)

        with zipfile.ZipFile(multi_section_docx) as zin:
            names = set(zin.namelist())
            document_xml = zin.read("word/document.xml").decode()
        assert not [n for n in names if n.startswith("word/header")]
        assert "headerReference" not in document_xml

        result = validate_package(str(multi_section_docx))
        assert not [i for i in result.issues if i.code == "SECTPR_HEADER_REF_DANGLING"], (
            result.issues
        )

    def test_references_are_kept_when_the_setting_is_off(self, multi_section_docx: Path):
        settings = MetadataCleaningSettings.from_preset("none")
        settings.clean_rsids = True  # force the rewrite to run at all
        rewrite_docx_zip(str(multi_section_docx), settings)
        with zipfile.ZipFile(multi_section_docx) as zin:
            assert "word/header1.xml" in zin.namelist()
            assert "headerReference" in zin.read("word/document.xml").decode()


class TestChartExIsContent:
    """A chartEx part is a chart, not an extension decoration of one."""

    def test_chartex_namespace_classifies_as_content(self):
        assert classify_namespace(_CX) == OOXML
        assert classify_namespace(
            "http://schemas.microsoft.com/office/drawing/2012/chartStyle"
        ) == OOXML

    def test_word_extension_namespaces_still_classify_as_extensions(self):
        assert classify_namespace(
            "http://schemas.microsoft.com/office/word/2010/wordml"
        ) == MS_EXTENSION
        assert classify_namespace("http://example.invalid/bespoke") == FOREIGN

    def test_mac_vml_urn_classifies_with_the_other_mac_namespaces(self):
        assert classify_namespace("urn:schemas-microsoft-com:mac:vml") == MS_EXTENSION
        assert classify_namespace(
            "http://schemas.microsoft.com/office/mac/word/2008/main"
        ) == MS_EXTENSION

    @pytest.mark.parametrize("preset", ["balanced", "maximum"])
    def test_chartex_part_survives_the_extension_strip(self, tmp_path: Path, preset: str):
        path = tmp_path / "chartex.docx"
        Document().save(str(path))
        chart_ex = (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<cx:chartSpace xmlns:cx="{_CX}"><cx:chartData>'
            f'<cx:data cx:id="0"><cx:strDim cx:type="cat"><cx:lvl cx:ptCount="2">'
            f'<cx:pt cx:idx="0">North</cx:pt><cx:pt cx:idx="1">South</cx:pt>'
            f'</cx:lvl></cx:strDim></cx:data></cx:chartData></cx:chartSpace>'
        ).encode()
        with zipfile.ZipFile(path) as zin:
            rels = zin.read("word/_rels/document.xml.rels")
            content_types = zin.read("[Content_Types].xml")
        rels = _add_relationship(
            rels, "rIdChartEx",
            "http://schemas.microsoft.com/office/2014/relationships/chartEx",
            "charts/chartEx1.xml",
        )
        content_types = _add_override(
            content_types, "/word/charts/chartEx1.xml",
            "application/vnd.ms-office.chartex+xml",
        )
        _patch_zip(
            path,
            {"word/_rels/document.xml.rels": rels, "[Content_Types].xml": content_types},
            {"word/charts/chartEx1.xml": chart_ex},
        )

        settings = MetadataCleaningSettings.from_preset(preset)
        rewrite_docx_zip(str(path), settings)

        with zipfile.ZipFile(path) as zin:
            survived = zin.read("word/charts/chartEx1.xml").decode()
        assert "chartData" in survived
        assert "cx:pt" in survived
        # The part survives either way; its category labels are a separate
        # decision, and ``clean_chart_labels`` (on at ``maximum``) blanks
        # them -- a cx:pt under a cx:strDim is label text (F3).
        assert ("North" in survived) is not settings.clean_chart_labels


class TestBuiltInStyleReferences:
    def test_a_latent_built_in_style_is_not_reported_as_dangling(self, tmp_path: Path):
        """``FootnoteReference`` resolves through the document's *own*
        ``w:lsdException`` table, not through a transcribed built-in list
        (P6-D1). A document that declares no latent styles and references
        an id it never defines is reported -- and, when that is the input's
        own defect, suppressed by the baseline diff every caller computes."""
        path = tmp_path / "builtin-style.docx"
        document = Document()
        document.add_paragraph("Body.")
        document.save(str(path))
        with zipfile.ZipFile(path) as zin:
            document_xml = zin.read("word/document.xml").decode()
            styles_xml = zin.read("word/styles.xml").decode()
        styled = document_xml.replace(
            "<w:r>", '<w:r><w:rPr><w:rStyle w:val="FootnoteReference"/></w:rPr>', 1
        )
        styles_xml = styles_xml.replace(
            "</w:styles>",
            '<w:latentStyles w:count="376">'
            '<w:lsdException w:name="footnote reference"/>'
            "</w:latentStyles></w:styles>",
            1,
        )
        _patch_zip(path, {
            "word/document.xml": styled.encode(),
            "word/styles.xml": styles_xml.encode(),
        })

        result = validate_package(str(path))
        assert not [i for i in result.issues if i.code == "STYLE_REF_DANGLING"], result.issues

    def test_the_linked_Char_half_of_a_latent_style_resolves_too(self, tmp_path: Path):
        """Word writes ``FootnoteTextChar`` against a ``footnote text``
        latent style and generates the linked character style on open."""
        path = tmp_path / "builtin-char-style.docx"
        document = Document()
        document.add_paragraph("Body.")
        document.save(str(path))
        with zipfile.ZipFile(path) as zin:
            document_xml = zin.read("word/document.xml").decode()
            styles_xml = zin.read("word/styles.xml").decode()
        styled = document_xml.replace(
            "<w:r>", '<w:r><w:rPr><w:rStyle w:val="FootnoteTextChar"/></w:rPr>', 1
        )
        styles_xml = styles_xml.replace(
            "</w:styles>",
            '<w:latentStyles w:count="376">'
            '<w:lsdException w:name="footnote text"/>'
            "</w:latentStyles></w:styles>",
            1,
        )
        _patch_zip(path, {
            "word/document.xml": styled.encode(),
            "word/styles.xml": styles_xml.encode(),
        })

        result = validate_package(str(path))
        assert not [i for i in result.issues if i.code == "STYLE_REF_DANGLING"], result.issues

    def test_a_built_in_id_with_no_latent_table_is_reported(self, tmp_path: Path):
        path = tmp_path / "builtin-no-latent.docx"
        document = Document()
        document.add_paragraph("Body.")
        document.save(str(path))
        with zipfile.ZipFile(path) as zin:
            document_xml = zin.read("word/document.xml").decode()
        styled = document_xml.replace(
            "<w:r>", '<w:r><w:rPr><w:rStyle w:val="FootnoteReference"/></w:rPr>', 1
        )
        _patch_zip(path, {"word/document.xml": styled.encode()})

        codes = {i.code for i in validate_package(str(path)).issues}
        assert "STYLE_REF_DANGLING" in codes

    def test_an_unknown_style_reference_is_still_reported(self, tmp_path: Path):
        path = tmp_path / "unknown-style.docx"
        document = Document()
        document.add_paragraph("Body.")
        document.save(str(path))
        with zipfile.ZipFile(path) as zin:
            document_xml = zin.read("word/document.xml").decode()
        styled = document_xml.replace(
            "<w:r>", '<w:r><w:rPr><w:rStyle w:val="AcmeHouseStyle"/></w:rPr>', 1
        )
        _patch_zip(path, {"word/document.xml": styled.encode()})

        codes = {i.code for i in validate_package(str(path)).issues}
        assert "STYLE_REF_DANGLING" in codes

    def test_a_latent_style_declared_by_name_counts_as_defined(self, tmp_path: Path):
        path = tmp_path / "latent-style.docx"
        document = Document()
        document.add_paragraph("Body.")
        document.save(str(path))
        with zipfile.ZipFile(path) as zin:
            document_xml = zin.read("word/document.xml").decode()
            styles_xml = zin.read("word/styles.xml").decode()
        styled = document_xml.replace(
            "<w:r>", '<w:r><w:rPr><w:rStyle w:val="AcmeLatent"/></w:rPr>', 1
        )
        styles_xml = styles_xml.replace(
            "<w:styles", "<w:styles", 1
        ).replace(
            "</w:styles>",
            '<w:latentStyles><w:lsdException w:name="Acme Latent"/></w:latentStyles>'
            "</w:styles>",
        )
        _patch_zip(
            path,
            {"word/document.xml": styled.encode(), "word/styles.xml": styles_xml.encode()},
        )
        codes = {i.code for i in validate_package(str(path)).issues}
        assert "STYLE_REF_DANGLING" not in codes
