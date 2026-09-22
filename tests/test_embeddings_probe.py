"""``probes/embeddings.py``: what an embedded object carries, and scrubbing it (P4).

The fixture is a DOCX with every kind of embedding Word actually produces:
an OLE Compound File (with property sets, a packaged file path and a
``Package`` stream holding a whole nested ``.docx``), a nested ``.docx``
stored as a package part directly, and an embedded PDF. Plus a chart whose
``c:externalData`` points at a cached workbook.
"""

from __future__ import annotations

import zipfile
from xml.etree import ElementTree as ET

import pytest

from marcut.docx_pkg.binary import cfb, pdf_info
from marcut.docx_pkg.opc.package import OpcPackage
from marcut.docx_pkg.opc.validate import validate_package
from marcut.docx_pkg.probes import embeddings
from marcut.docx_pkg.probes.base import InspectContext
from marcut.docx_pkg.probes.embeddings import EmbeddingsProbe
from marcut.docx_pkg.settings import MetadataCleaningSettings
from marcut.docx_pkg.zip_postprocess import PLACEHOLDER_OBJECT_TEXT, rewrite_docx_zip
from tests import binary_fixtures as bfx
from tests.docx_io_golden.fixtures import (
    _add_default_content_type,
    _add_relationship,
    _patch_zip,
    _qn,
    _read_zip_entry,
)

R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
C_NS = "http://schemas.openxmlformats.org/drawingml/2006/chart"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
OLE_REL = f"{R_NS}/oleObject"
PACKAGE_REL = f"{R_NS}/package"
CHART_REL = f"{R_NS}/chart"

OLE_PART = "word/embeddings/oleObject1.bin"
NESTED_DOCX_PART = "word/embeddings/nested.docx"
PDF_PART = "word/embeddings/attachment.pdf"
CHART_PART = "word/charts/chart1.xml"
CHART_WORKBOOK = "word/embeddings/Microsoft_Excel_Sheet1.xlsx"

NESTED_AUTHOR = "Nested Jane"
#: Long on purpose. The ``Package`` stream inside a Compound File is
#: fixed-length, so a scrubbed nested package has to *fit*; a realistic
#: author string is several bytes of entropy that removing it gives back.
INNER_AUTHOR = "Innermost Jane Example of Example Partners LLP in London"

_CHART_XML = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<c:chartSpace xmlns:c="{C_NS}" xmlns:r="{R_NS}">'
    '<c:chart/>'
    '<c:externalData r:id="rIdWorkbook"><c:autoUpdate val="0"/></c:externalData>'
    "</c:chartSpace>"
)


def build_embeddings_docx(path: str) -> None:
    """A DOCX carrying an OLE object, a nested package, a PDF and a chart."""
    from docx import Document

    document = Document()
    document.add_paragraph("A document with embedded objects.")
    document.save(path)

    content_types = _read_zip_entry(path, "[Content_Types].xml")
    for extension, media_type in (
        ("bin", "application/vnd.openxmlformats-officedocument.oleObject"),
        ("docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
        ("xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        ("pdf", "application/pdf"),
    ):
        content_types = _add_default_content_type(content_types, extension, media_type)
    ct_root = ET.fromstring(content_types)
    ET.SubElement(ct_root, _qn(CT_NS, "Override"), {
        "PartName": f"/{CHART_PART}",
        "ContentType": "application/vnd.openxmlformats-officedocument.drawingml.chart+xml",
    })
    content_types = ET.tostring(ct_root, encoding="utf-8", xml_declaration=True)

    doc_rels = _read_zip_entry(path, "word/_rels/document.xml.rels")
    doc_rels = _add_relationship(doc_rels, "rIdOle", OLE_REL, "embeddings/oleObject1.bin")
    doc_rels = _add_relationship(doc_rels, "rIdNested", PACKAGE_REL, "embeddings/nested.docx")
    doc_rels = _add_relationship(doc_rels, "rIdPdf", PACKAGE_REL, "embeddings/attachment.pdf")
    doc_rels = _add_relationship(doc_rels, "rIdChart", CHART_REL, "charts/chart1.xml")

    chart_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rIdWorkbook" Type="{R_NS}/package" '
        'Target="../embeddings/Microsoft_Excel_Sheet1.xlsx"/></Relationships>'
    ).encode("utf-8")

    ole = bfx.build_cfb({
        "\x05SummaryInformation": bfx.build_summary_information(),
        "\x05DocumentSummaryInformation": bfx.build_document_summary_information(),
        "\x01Ole10Native": bfx.build_ole10native(),
        "\x01CompObj": bfx.build_compobj(),
        "Package": bfx.build_minimal_docx(author=INNER_AUTHOR),
    })

    _patch_zip(
        path,
        {
            "[Content_Types].xml": content_types,
            "word/_rels/document.xml.rels": doc_rels,
        },
        {
            OLE_PART: ole,
            NESTED_DOCX_PART: bfx.build_minimal_docx(author=NESTED_AUTHOR),
            PDF_PART: bfx.build_pdf(),
            CHART_PART: _CHART_XML.encode("utf-8"),
            CHART_WORKBOOK: bfx.build_minimal_docx(author="Workbook Jane"),
            "word/charts/_rels/chart1.xml.rels": chart_rels,
        },
    )


@pytest.fixture()
def embeddings_docx(tmp_path) -> str:
    path = str(tmp_path / "embeddings.docx")
    build_embeddings_docx(path)
    return path


def _inspect(path: str, settings=None):
    probe = EmbeddingsProbe()
    ctx = InspectContext(settings=settings or MetadataCleaningSettings())
    with OpcPackage.open(path) as pkg:
        return probe.inspect(pkg, ctx), ctx


def _scrub_settings(**overrides) -> MetadataCleaningSettings:
    """Only the embedding settings on.

    Starting from ``none`` keeps every assertion about this probe: the
    ``maximum`` preset would delete the OLE object outright
    (``clean_ole_objects``), which is a different feature's answer.
    """
    settings = MetadataCleaningSettings.from_preset("none")
    settings.scrub_nested_packages = True
    settings.clean_author = True
    settings.clean_last_modified_by = True
    settings.normalize_container = True
    for key, value in overrides.items():
        setattr(settings, key, value)
    return settings


def _entry(path: str, name: str) -> bytes:
    with zipfile.ZipFile(path) as archive:
        return archive.read(name)


def _values(findings) -> str:
    """Every finding's reported values as one searchable string.

    Joined element by element rather than ``str(list)``: a repr escapes the
    backslashes in a Windows path, so ``"C:\\Users\\..."`` would never be
    found in it.
    """
    parts = []
    for finding in findings:
        before = finding.before
        parts.extend(before if isinstance(before, list) else [str(before)])
    return " | ".join(str(part) for part in parts)


class TestInspect:
    def test_the_ole_object_reports_its_property_sets_and_paths(self, embeddings_docx):
        findings, _ctx = _inspect(embeddings_docx)
        ole = [f for f in findings if f.locator_value == f"{OLE_PART}#cfb"]
        assert ole, [f.locator_value for f in findings]
        text = _values(ole)
        assert bfx.CFB_AUTHOR in text
        assert bfx.CFB_COMPANY in text
        assert bfx.CFB_ORIGINAL_PATH.decode("ascii") in text

    def test_identities_paths_and_timestamps_reach_the_aggregates(self, embeddings_docx):
        findings, _ctx = _inspect(embeddings_docx)
        ole = next(f for f in findings if f.locator_value == f"{OLE_PART}#cfb")
        assert any(bfx.CFB_AUTHOR == value for _kind, value in ole.identity_values)
        assert ole.timeline_values
        assert any(bfx.CFB_ORIGINAL_PATH.decode("ascii") in v for v in ole.location_values)

    def test_the_ole_clsid_reaches_the_correlation_and_software_aggregates(self, embeddings_docx):
        findings, _ctx = _inspect(embeddings_docx)
        ole = next(f for f in findings if f.locator_value == f"{OLE_PART}#cfb")
        assert (embeddings.OLE_CLSID_CORRELATION_KIND, bfx.CFB_ROOT_CLSID) in ole.correlation_values
        assert any("Word.Document.8" in value for _label, value in ole.software_values)

    def test_the_ole_clsid_reaches_the_built_inventory(self, embeddings_docx):
        """End to end (F5): the correlation id and the software evidence
        land in the inventory the report ships, not just on the finding."""
        from marcut.docx_pkg.inventory import build_inventory

        inventory = build_inventory(
            embeddings_docx, None, MetadataCleaningSettings(), mode="inspect"
        )
        clsids = [c for c in inventory.correlation_ids if c.kind == "ole_clsid"]
        assert [c.value for c in clsids] == [bfx.CFB_ROOT_CLSID]
        assert any(c.kind == "ole_revision_number" for c in inventory.correlation_ids)
        assert any(
            "Word.Document.8" in str(item) for item in inventory.software_fingerprint.evidence
        ), inventory.software_fingerprint.evidence

    def test_a_nested_package_reports_its_own_author_with_a_nested_path(self, embeddings_docx):
        findings, _ctx = _inspect(embeddings_docx)
        nested = [f for f in findings if f.nested_path and NESTED_DOCX_PART in f.nested_path]
        assert nested, [f.nested_path for f in findings]
        assert NESTED_AUTHOR in _values(nested)
        assert all(f.nested_path.startswith(f"{NESTED_DOCX_PART}!") for f in nested)
        assert all(f.part == NESTED_DOCX_PART for f in nested)

    def test_the_package_stream_inside_the_ole_object_is_re_entered(self, embeddings_docx):
        findings, _ctx = _inspect(embeddings_docx)
        inner = [f for f in findings if f.nested_path and "!Package!" in f.nested_path]
        assert inner, [f.nested_path for f in findings]
        assert INNER_AUTHOR in _values(inner)

    def test_the_embedded_pdf_reports_its_info_and_xmp(self, embeddings_docx):
        findings, _ctx = _inspect(embeddings_docx)
        pdf = [f for f in findings if f.locator_value == f"{PDF_PART}#pdf"]
        assert pdf
        text = _values(pdf)
        assert bfx.PDF_AUTHOR in text and "XMP packet" in text

    def test_the_chart_external_data_link_is_reported(self, embeddings_docx):
        findings, _ctx = _inspect(embeddings_docx)
        chart = [f for f in findings if f.part == CHART_PART]
        assert chart, [f.part for f in findings]
        assert CHART_WORKBOOK in str(chart[0].before)

    def test_the_depth_cap_is_reported_not_silently_applied(self, embeddings_docx, monkeypatch):
        monkeypatch.setenv("MARCUT_NESTED_PACKAGE_MAX_DEPTH", "0")
        findings, ctx = _inspect(embeddings_docx)
        codes = {w["code"] for w in ctx.warnings}
        assert "NESTED_PACKAGE_DEPTH_EXCEEDED" in codes
        assert not [f for f in findings if f.nested_path and NESTED_AUTHOR in str(f.before)]

    def test_the_size_cap_is_reported_not_silently_applied(self, embeddings_docx, monkeypatch):
        monkeypatch.setenv("MARCUT_NESTED_PACKAGE_MAX_BYTES", "128")
        _findings, ctx = _inspect(embeddings_docx)
        assert "NESTED_PACKAGE_TOO_LARGE" in {w["code"] for w in ctx.warnings}

    def test_a_broken_embedding_is_reported(self, tmp_path):
        path = str(tmp_path / "broken.docx")
        build_embeddings_docx(path)
        _patch_zip(path, {OLE_PART: cfb.MAGIC + b"\x00" * 600})
        _findings, ctx = _inspect(path)
        assert "EMBEDDING_PARSE_FAILED" in {w["code"] for w in ctx.warnings}


class TestScrub:
    def test_the_ole_property_sets_and_paths_are_scrubbed_in_place(self, embeddings_docx):
        before = _entry(embeddings_docx, OLE_PART)
        rewrite_docx_zip(embeddings_docx, _scrub_settings())
        after = _entry(embeddings_docx, OLE_PART)
        assert len(after) == len(before)
        for gone in (
            bfx.CFB_AUTHOR.encode("cp1252"), bfx.CFB_COMPANY.encode("cp1252"),
            bfx.CFB_ORIGINAL_PATH, bfx.CFB_TEMP_PATH,
        ):
            assert gone not in after, gone

    def test_the_nested_package_author_is_gone_and_the_zip_is_normalized(self, embeddings_docx):
        rewrite_docx_zip(embeddings_docx, _scrub_settings())
        nested = _entry(embeddings_docx, NESTED_DOCX_PART)
        assert NESTED_AUTHOR.encode("utf-8") not in nested
        with zipfile.ZipFile(embeddings_docx) as outer:
            with zipfile.ZipFile(__import__("io").BytesIO(outer.read(NESTED_DOCX_PART))) as inner:
                assert all(info.date_time == (1980, 1, 1, 0, 0, 0) for info in inner.infolist())

    def test_the_inner_package_inside_the_ole_object_is_scrubbed_in_place(self, embeddings_docx):
        """The container keeps its length, and the document inside it is clean."""
        import io

        before = _entry(embeddings_docx, OLE_PART)
        rewrite_docx_zip(embeddings_docx, _scrub_settings())
        after = _entry(embeddings_docx, OLE_PART)
        assert len(after) == len(before)
        package = cfb.CfbFile(after).read_stream("Package")
        with zipfile.ZipFile(io.BytesIO(package)) as inner:
            assert inner.testzip() is None
            assert "[Content_Types].xml" in inner.namelist()
            assert INNER_AUTHOR.encode("utf-8") not in inner.read("docProps/core.xml")

    def test_a_nested_package_that_will_not_fit_is_reported(self, embeddings_docx, monkeypatch):
        """No silent half-measure: it either fits or the run says it did not."""
        from marcut.docx_pkg.probes import embeddings as module
        from marcut.docx_pkg.probes.base import PartEditor, RemovalPlan, ScrubContext

        monkeypatch.setattr(module, "_fit_zip_to", lambda data, target: None)
        editor = PartEditor(OLE_PART, _entry(embeddings_docx, OLE_PART))
        ctx = ScrubContext(settings=_scrub_settings())
        EmbeddingsProbe().apply(editor, _scrub_settings(), RemovalPlan(), ctx)
        assert "NESTED_PACKAGE_NOT_REWRITABLE" in {w["code"] for w in ctx.warnings}
        import io

        package = cfb.CfbFile(editor.data).read_stream("Package")
        with zipfile.ZipFile(io.BytesIO(package)) as inner:
            assert INNER_AUTHOR.encode("utf-8") in inner.read("docProps/core.xml")

    def test_the_embedded_pdf_is_scrubbed_at_the_same_length(self, embeddings_docx):
        before = _entry(embeddings_docx, PDF_PART)
        rewrite_docx_zip(embeddings_docx, _scrub_settings())
        after = _entry(embeddings_docx, PDF_PART)
        assert len(after) == len(before)
        assert bfx.PDF_AUTHOR.encode("utf-8") not in after
        assert bfx.PDF_XMP_AUTHOR.encode("utf-8") not in after
        assert pdf_info.inspect(after) == []

    def test_a_compressed_pdf_metadata_stream_reaches_the_warnings(self):
        """F3: the probe surfaces what the PDF parser could not reach."""
        from marcut.docx_pkg.probes.base import PartEditor, RemovalPlan, ScrubContext

        editor = PartEditor(PDF_PART, bfx.build_pdf(compressed_metadata=True))
        settings = _scrub_settings()
        ctx = ScrubContext(settings=settings)

        EmbeddingsProbe().apply(editor, settings, RemovalPlan(), ctx)

        details = " ".join(str(w.get("details", "")) for w in ctx.warnings)
        assert "compressed XMP metadata stream" in details, ctx.warnings

    def test_the_outer_package_is_still_valid(self, embeddings_docx):
        rewrite_docx_zip(embeddings_docx, _scrub_settings())
        result = validate_package(embeddings_docx)
        assert not result.errors, [issue.code for issue in result.errors]

    def test_the_setting_off_preserves_everything(self, embeddings_docx):
        before_ole = _entry(embeddings_docx, OLE_PART)
        before_nested = _entry(embeddings_docx, NESTED_DOCX_PART)
        before_pdf = _entry(embeddings_docx, PDF_PART)
        rewrite_docx_zip(embeddings_docx, _scrub_settings(scrub_nested_packages=False))
        assert _entry(embeddings_docx, OLE_PART) == before_ole
        assert _entry(embeddings_docx, NESTED_DOCX_PART) == before_nested
        assert _entry(embeddings_docx, PDF_PART) == before_pdf

    def test_the_scrub_is_idempotent(self, embeddings_docx):
        rewrite_docx_zip(embeddings_docx, _scrub_settings())
        once = {name: _entry(embeddings_docx, name) for name in (OLE_PART, NESTED_DOCX_PART, PDF_PART)}
        rewrite_docx_zip(embeddings_docx, _scrub_settings())
        for name, data in once.items():
            assert _entry(embeddings_docx, name) == data, name

    def test_the_depth_cap_stops_the_recursion_with_a_warning(self, embeddings_docx, monkeypatch):
        monkeypatch.setenv("MARCUT_NESTED_PACKAGE_MAX_DEPTH", "0")
        before = _entry(embeddings_docx, NESTED_DOCX_PART)
        rewrite_docx_zip(embeddings_docx, _scrub_settings())
        assert _entry(embeddings_docx, NESTED_DOCX_PART) == before

    def test_an_oversized_embedding_is_left_alone_with_a_warning(self, embeddings_docx, monkeypatch):
        monkeypatch.setenv("MARCUT_NESTED_PACKAGE_MAX_BYTES", "128")
        before = _entry(embeddings_docx, OLE_PART)
        rewrite_docx_zip(embeddings_docx, _scrub_settings())
        assert _entry(embeddings_docx, OLE_PART) == before


class TestRecompression:
    """F4: "recompress at level 9" has to actually be level 9."""

    @staticmethod
    def _archive(compress_type) -> bytes:
        import io
        import random

        random.seed(7)
        payload = b" ".join(
            ("w%03d" % random.randrange(300)).encode("ascii") for _ in range(40_000)
        )
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", compress_type) as archive:
            archive.writestr("[Content_Types].xml", b"<Types/>")
            archive.writestr("word/document.xml", payload)
        return buffer.getvalue()

    @staticmethod
    def _rewritten_at(data: bytes, level: int) -> bytes:
        import io

        buffer = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(data)) as source:
            with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as out:
                for info in source.infolist():
                    info.compress_type = zipfile.ZIP_DEFLATED
                    out.writestr(info, source.read(info.filename), compresslevel=level)
        return buffer.getvalue()

    def test_it_beats_the_default_level(self):
        data = self._archive(zipfile.ZIP_DEFLATED)

        squeezed = embeddings._recompress_zip(data)

        assert len(squeezed) < len(self._rewritten_at(data, 6))
        assert squeezed == self._rewritten_at(data, 9)

    def test_a_stored_entry_is_deflated_rather_than_left_alone(self):
        import io

        data = self._archive(zipfile.ZIP_STORED)

        squeezed = embeddings._recompress_zip(data)

        assert len(squeezed) < len(data)
        with zipfile.ZipFile(io.BytesIO(squeezed)) as archive:
            assert archive.testzip() is None
            assert all(
                info.compress_type == zipfile.ZIP_DEFLATED
                for info in archive.infolist()
            )


class TestBounds:
    def test_depth_and_size_come_from_the_environment(self, monkeypatch):
        monkeypatch.setenv("MARCUT_NESTED_PACKAGE_MAX_DEPTH", "5")
        monkeypatch.setenv("MARCUT_NESTED_PACKAGE_MAX_BYTES", "1024")
        assert embeddings.max_nested_depth() == 5
        assert embeddings.max_nested_bytes() == 1024

    def test_a_zip_without_content_types_is_not_a_package(self):
        import io

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("hello.txt", "hi")
        assert embeddings.container_kind(buffer.getvalue()[:8], buffer.getvalue()) is None

    def test_container_kind_recognizes_each_format(self):
        assert embeddings.container_kind(bfx.build_cfb()[:8]) == "cfb"
        assert embeddings.container_kind(bfx.build_pdf()[:8]) == "pdf"
        package = bfx.build_minimal_docx()
        assert embeddings.container_kind(package[:8], package) == "opc"


# -- F1: a removed embedding must take its references with it -------------

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
O_NS = "urn:schemas-microsoft-com:office:office"
HEADER_PART = "word/header9.xml"
HEADER_REL = f"{R_NS}/header"


def _ole_object(parent, rel_id: str) -> None:
    run = ET.SubElement(parent, _qn(W_NS, "r"))
    obj = ET.SubElement(run, _qn(W_NS, "object"))
    ET.SubElement(obj, _qn(O_NS, "OLEObject"), {
        "Type": "Embed", "ProgID": "Excel.Sheet.12",
        _qn(R_NS, "id"): rel_id, "ObjectID": "_1234567890",
    })


def build_referenced_embeddings_docx(path: str) -> None:
    """The embeddings fixture, with the references Word actually writes.

    A ``w:object`` in the body *and* in a header (the story part the
    object-graph hardening pass does not reach through ``python-docx``'s
    body), plus the chart's ``c:externalData`` -- all three pointing at
    parts ``clean_ole_objects`` deletes.
    """
    build_embeddings_docx(path)

    content_types = _read_zip_entry(path, "[Content_Types].xml")
    ct_root = ET.fromstring(content_types)
    ET.SubElement(ct_root, _qn(CT_NS, "Override"), {
        "PartName": f"/{HEADER_PART}",
        "ContentType": (
            "application/vnd.openxmlformats-officedocument."
            "wordprocessingml.header+xml"
        ),
    })
    content_types = ET.tostring(ct_root, encoding="utf-8", xml_declaration=True)

    doc_rels = _read_zip_entry(path, "word/_rels/document.xml.rels")
    doc_rels = _add_relationship(doc_rels, "rIdHeader", HEADER_REL, "header9.xml")

    header_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rIdHdrOle" Type="{OLE_REL}" '
        'Target="embeddings/oleObject1.bin"/></Relationships>'
    ).encode("utf-8")

    header_root = ET.Element(_qn(W_NS, "hdr"))
    header_para = ET.SubElement(header_root, _qn(W_NS, "p"))
    _ole_object(header_para, "rIdHdrOle")
    header_xml = ET.tostring(header_root, encoding="utf-8", xml_declaration=True)

    document = ET.fromstring(_read_zip_entry(path, "word/document.xml"))
    body = document.find(_qn(W_NS, "body"))
    body_para = ET.SubElement(body, _qn(W_NS, "p"))
    _ole_object(body_para, "rIdOle")
    sect_pr = body.find(_qn(W_NS, "sectPr"))
    if sect_pr is None:
        sect_pr = ET.SubElement(body, _qn(W_NS, "sectPr"))
    sect_pr.insert(0, ET.Element(_qn(W_NS, "headerReference"), {
        "type": "default", _qn(R_NS, "id"): "rIdHeader",
    }))
    document_xml = ET.tostring(document, encoding="utf-8", xml_declaration=True)

    _patch_zip(
        path,
        {
            "[Content_Types].xml": content_types,
            "word/_rels/document.xml.rels": doc_rels,
            "word/document.xml": document_xml,
        },
        {HEADER_PART: header_xml, "word/_rels/header9.xml.rels": header_rels},
    )


@pytest.fixture()
def referenced_embeddings_docx(tmp_path) -> str:
    path = str(tmp_path / "referenced.docx")
    build_referenced_embeddings_docx(path)
    return path


class TestRemovedEmbeddingReferences:
    """F1: ``clean_ole_objects`` left every reference to what it deleted."""

    def test_the_output_package_still_validates(self, referenced_embeddings_docx):
        settings = MetadataCleaningSettings.from_preset("none")
        settings.clean_ole_objects = True
        rewrite_docx_zip(referenced_embeddings_docx, settings)

        result = validate_package(referenced_embeddings_docx)
        assert result.errors == [], result.errors

    def test_the_chart_loses_its_external_data_and_still_parses(
        self, referenced_embeddings_docx
    ):
        settings = MetadataCleaningSettings.from_preset("none")
        settings.clean_ole_objects = True
        rewrite_docx_zip(referenced_embeddings_docx, settings)

        chart = ET.fromstring(_entry(referenced_embeddings_docx, CHART_PART))
        assert chart.find(_qn(C_NS, "externalData")) is None
        assert chart.find(_qn(C_NS, "chart")) is not None

    def test_body_and_header_objects_become_placeholder_runs(
        self, referenced_embeddings_docx
    ):
        settings = MetadataCleaningSettings.from_preset("none")
        settings.clean_ole_objects = True
        rewrite_docx_zip(referenced_embeddings_docx, settings)

        for part in ("word/document.xml", HEADER_PART):
            xml = _entry(referenced_embeddings_docx, part).decode("utf-8")
            assert "OLEObject" not in xml, part
            assert PLACEHOLDER_OBJECT_TEXT in xml, part

    @pytest.mark.parametrize("preset", ["maximum", "balanced"])
    def test_scrub_metadata_only_succeeds_on_a_charted_document(
        self, referenced_embeddings_docx, tmp_path, monkeypatch, preset
    ):
        from marcut import pipeline

        monkeypatch.setenv("MARCUT_METADATA_PRESET", preset)
        monkeypatch.delenv("MARCUT_METADATA_ARGS", raising=False)
        monkeypatch.delenv("MARCUT_METADATA_SETTINGS_JSON", raising=False)
        output = tmp_path / f"scrubbed_{preset}.docx"

        ok, error, _report = pipeline.scrub_metadata_only(
            referenced_embeddings_docx, str(output)
        )

        assert ok, error
        assert validate_package(str(output)).errors == []


class TestAlternateContentObjectPrune:
    """One embedded object, one placeholder -- even wrapped in mc:.

    Word presents a single embedded object as an ``mc:AlternateContent``
    with a ``mc:Choice`` and a ``mc:Fallback`` that carry *the same*
    object two ways. The prune walked every ``w:object`` independently, so
    it wrote two ``[REDACTED DATA OBJECT]`` runs for one object and left
    behind an ``mc:AlternateContent`` whose branches no longer contained
    any alternative content. ``probes/media._replacement_target`` already
    answers this question for pictures, and the prune now reuses it.
    """

    W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"
    O_NS = "urn:schemas-microsoft-com:office:office"

    def _document(self) -> bytes:
        obj = (
            f'<w:object xmlns:w="{self.W_NS}"><o:OLEObject r:id="rIdGone" '
            f'ProgID="Excel.Sheet"/></w:object>'
        )
        return (
            f'<?xml version="1.0"?><w:document xmlns:w="{self.W_NS}" '
            f'xmlns:r="{self.R_NS}" xmlns:mc="{self.MC_NS}" xmlns:o="{self.O_NS}">'
            "<w:body><w:p>"
            '<mc:AlternateContent>'
            f'<mc:Choice Requires="wps"><w:r>{obj}</w:r></mc:Choice>'
            f'<mc:Fallback><w:r>{obj}</w:r></mc:Fallback>'
            "</mc:AlternateContent>"
            "</w:p></w:body></w:document>"
        ).encode("utf-8")

    def _pruned_root(self):
        from marcut.docx_pkg.xml_utils import _safe_fromstring
        from marcut.docx_pkg.zip_postprocess import _prune_removed_object_refs

        root = _safe_fromstring(self._document())
        assert _prune_removed_object_refs(root, {"rIdGone"})
        return root

    def test_one_object_yields_one_placeholder(self):
        root = self._pruned_root()
        texts = [
            el.text for el in root.iter(f"{{{self.W_NS}}}t")
            if el.text == PLACEHOLDER_OBJECT_TEXT
        ]
        assert len(texts) == 1, f"expected one placeholder, got {len(texts)}"

    def test_the_empty_alternate_content_container_is_gone(self):
        root = self._pruned_root()
        assert root.find(f".//{{{self.MC_NS}}}AlternateContent") is None
        assert root.find(f".//{{{self.W_NS}}}object") is None

    def test_a_bare_object_is_unaffected(self):
        """The mc: handling must not change the plain case."""
        from marcut.docx_pkg.xml_utils import _safe_fromstring
        from marcut.docx_pkg.zip_postprocess import _prune_removed_object_refs

        document = (
            f'<?xml version="1.0"?><w:document xmlns:w="{self.W_NS}" '
            f'xmlns:r="{self.R_NS}" xmlns:o="{self.O_NS}"><w:body><w:p>'
            f'<w:r><w:object><o:OLEObject r:id="rIdGone"/></w:object></w:r>'
            "</w:p></w:body></w:document>"
        ).encode("utf-8")
        root = _safe_fromstring(document)
        assert _prune_removed_object_refs(root, {"rIdGone"})
        texts = [
            el.text for el in root.iter(f"{{{self.W_NS}}}t")
            if el.text == PLACEHOLDER_OBJECT_TEXT
        ]
        assert len(texts) == 1

    def test_an_unreferenced_object_survives(self):
        from marcut.docx_pkg.xml_utils import _safe_fromstring
        from marcut.docx_pkg.zip_postprocess import _prune_removed_object_refs

        root = _safe_fromstring(self._document())
        assert not _prune_removed_object_refs(root, {"rIdOther"})
        assert root.find(f".//{{{self.MC_NS}}}AlternateContent") is not None


def test_a_failed_object_prune_is_reported(referenced_embeddings_docx, monkeypatch):
    """G: the F1 prune's ``except Exception`` used to ``pass``.

    A part that cannot be pruned keeps an ``r:id`` pointing at an embedding
    that is gone, which ``opc/validate.py`` fails the output on
    (``R_REF_DANGLING``) with no clue as to which part or why. The failure
    now reaches the report as ``OLE_REF_PRUNE_FAILED``.
    """
    from marcut.docx_pkg import zip_postprocess

    def _boom(root, rel_ids):
        raise ValueError("synthetic prune failure")

    monkeypatch.setattr(zip_postprocess, "_prune_removed_object_refs", _boom)

    settings = MetadataCleaningSettings.from_preset("none")
    settings.clean_ole_objects = True
    warnings: list = []
    rewrite_docx_zip(referenced_embeddings_docx, settings, warnings=warnings)

    codes = [w.get("code") for w in warnings]
    assert "OLE_REF_PRUNE_FAILED" in codes, codes
    reported = next(w for w in warnings if w.get("code") == "OLE_REF_PRUNE_FAILED")
    assert "synthetic prune failure" in reported.get("details", "")
