"""``probes/media.py``: inspection, scrubbing and quarantine (plan P3).

The fixture is a DOCX with a picture in every place Word actually puts one
-- ``word/media/``, a header's own media relationship, an embedding, and
chart media -- in five formats, plus one deliberately broken JPEG that the
fail-closed parser must refuse.
"""

from __future__ import annotations

import struct
import zipfile
from xml.etree import ElementTree as ET

import pytest
from docx import Document

from marcut.docx_pkg import binary
from marcut.docx_pkg.opc.package import OpcPackage
from marcut.docx_pkg.xml_utils import _safe_fromstring as _safe_parse
from marcut.docx_pkg.opc.validate import validate_package
from marcut.docx_pkg.probes.base import InspectContext, ScrubContext
from marcut.docx_pkg.probes.base import PartEditor, RemovalPlan
from marcut.docx_pkg.probes.media import MAX_MEDIA_BYTES, MediaProbe
from marcut.docx_pkg.settings import MetadataCleaningSettings
from marcut.docx_pkg.zip_postprocess import rewrite_docx_zip
from tests import binary_fixtures as bfx
from tests.docx_io_golden.fixtures import (
    _add_default_content_type,
    _add_relationship,
    _patch_zip,
    _qn,
    _read_zip_entry,
    _write_document_xml,
)

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
WP_NS = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
V_NS = "urn:schemas-microsoft-com:vml"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
IMAGE_REL = f"{R_NS}/image"

#: ``part name -> (bytes, relationship id, owning .rels part)``.
BROKEN_PART = "word/media/broken.jpeg"


def _broken_jpeg() -> bytes:
    """A real JPEG truncated mid-segment: recognized format, unparseable."""
    return bfx.build_jpeg()[:40]


MEDIA_PARTS = {
    "word/media/image1.jpeg": bfx.build_jpeg,
    "word/media/image2.png": bfx.build_png,
    "word/media/image3.gif": bfx.build_gif,
    "word/media/image4.tiff": bfx.build_tiff,
    "word/media/image5.webp": bfx.build_webp,
    "word/embeddings/embedded.png": bfx.build_png,
    "word/charts/media/chart1.png": bfx.build_png,
    # P4: the vector formats parse now, so they are scrubbed like any other
    # picture (ADR 0003's "not yet handled" exclusion is retired).
    "word/media/image6.svg": bfx.build_svg,
    "word/media/image7.emf": bfx.build_emf,
    "word/media/image8.wmf": bfx.build_wmf,
    BROKEN_PART: _broken_jpeg,
}


def _drawing_paragraph(rel_id: str) -> ET.Element:
    para = ET.Element(_qn(W_NS, "p"))
    run = ET.SubElement(para, _qn(W_NS, "r"))
    drawing = ET.SubElement(run, _qn(W_NS, "drawing"))
    inline = ET.SubElement(drawing, _qn(WP_NS, "inline"))
    graphic = ET.SubElement(inline, _qn(A_NS, "graphic"))
    graphic_data = ET.SubElement(graphic, _qn(A_NS, "graphicData"))
    ET.SubElement(graphic_data, _qn(A_NS, "blip"), {_qn(R_NS, "embed"): rel_id})
    return para


def _pict_paragraph(rel_id: str) -> ET.Element:
    para = ET.Element(_qn(W_NS, "p"))
    run = ET.SubElement(para, _qn(W_NS, "r"))
    pict = ET.SubElement(run, _qn(W_NS, "pict"))
    shape = ET.SubElement(pict, _qn(V_NS, "shape"))
    ET.SubElement(shape, _qn(V_NS, "imagedata"), {_qn(R_NS, "id"): rel_id})
    return para


def build_media_docx(path: str) -> None:
    """A DOCX with pictures in body, header, embeddings and chart media."""
    doc = Document()
    doc.add_paragraph("A document with pictures.")
    doc.sections[0].header.paragraphs[0].text = "Header"
    doc.save(path)

    content_types = _read_zip_entry(path, "[Content_Types].xml")
    for extension, media_type in (
        ("jpeg", "image/jpeg"), ("png", "image/png"), ("gif", "image/gif"),
        ("tiff", "image/tiff"), ("webp", "image/webp"),
        ("svg", "image/svg+xml"), ("emf", "image/x-emf"), ("wmf", "image/x-wmf"),
    ):
        content_types = _add_default_content_type(content_types, extension, media_type)
    # An explicit Override for the part that gets quarantined, so the
    # "the Override is gone" assertion is testing something. A Default by
    # extension cannot show that: it names no part.
    ct_root = ET.fromstring(content_types)
    ET.SubElement(
        ct_root,
        _qn(CT_NS, "Override"),
        {"PartName": f"/{BROKEN_PART}", "ContentType": "image/jpeg"},
    )
    content_types = ET.tostring(ct_root, encoding="utf-8", xml_declaration=True)

    doc_rels = _read_zip_entry(path, "word/_rels/document.xml.rels")
    for index, name in enumerate(
        ["word/media/image1.jpeg", "word/media/image2.png", "word/media/image3.gif",
         "word/media/image4.tiff", "word/media/image5.webp",
         "word/embeddings/embedded.png", "word/charts/media/chart1.png",
         "word/media/image6.svg", "word/media/image7.emf", "word/media/image8.wmf"],
        start=1,
    ):
        target = name[len("word/"):]
        doc_rels = _add_relationship(doc_rels, f"rIdImg{index}", IMAGE_REL, target)

    header_rels_name = "word/_rels/header1.xml.rels"
    header_rels = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        b'<Relationship Id="rIdBroken" '
        b'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
        b'Target="media/broken.jpeg"/></Relationships>'
    )

    _patch_zip(
        path,
        {"[Content_Types].xml": content_types, "word/_rels/document.xml.rels": doc_rels},
        {
            header_rels_name: header_rels,
            **{name: builder() for name, builder in MEDIA_PARTS.items()},
        },
    )

    root = ET.fromstring(_read_zip_entry(path, "word/document.xml"))
    body = root.find(_qn(W_NS, "body"))
    for index in range(1, 11):
        body.insert(0, _drawing_paragraph(f"rIdImg{index}"))
    _write_document_xml(path, root)

    header = ET.fromstring(_read_zip_entry(path, "word/header1.xml"))
    header.append(_pict_paragraph("rIdBroken"))
    _patch_zip(path, {"word/header1.xml": ET.tostring(header, encoding="utf-8", xml_declaration=True)})


@pytest.fixture()
def media_docx(tmp_path) -> str:
    path = str(tmp_path / "media.docx")
    build_media_docx(path)
    return path


def _inspect(path: str, settings=None):
    probe = MediaProbe()
    ctx = InspectContext(settings=settings or MetadataCleaningSettings())
    with OpcPackage.open(path) as pkg:
        return probe.inspect(pkg, ctx), ctx


def _scrub_settings(**overrides) -> MetadataCleaningSettings:
    """Only the media settings on.

    The ``maximum`` preset also removes headers, embeddings and orphans,
    which would delete the very parts these tests are about; starting from
    ``none`` keeps each assertion about the media probe alone.
    """
    settings = MetadataCleaningSettings.from_preset("none")
    settings.clean_image_exif = True
    for name, value in overrides.items():
        setattr(settings, name, value)
    return settings


def _entry_names(path: str):
    with zipfile.ZipFile(path) as zf:
        return set(zf.namelist())


class TestInspect:
    def test_every_format_and_location_is_inspected(self, media_docx):
        findings, _ctx = _inspect(media_docx)
        parts = {f.part for f in findings}
        for name in MEDIA_PARTS:
            assert name in parts, f"{name} was not inspected"

    def test_gps_is_its_own_critical_observation(self, media_docx):
        findings, _ctx = _inspect(media_docx)
        gps = [f for f in findings if f.locator_value.endswith("#gps")]
        assert gps, "a JPEG with an Exif GPS IFD must raise its own observation"
        assert all(f.severity.value == "critical" for f in gps)
        assert {f.part for f in gps} == {"word/media/image1.jpeg", "word/media/image4.tiff"}

    def test_unparseable_part_is_reported_not_silently_skipped(self, media_docx):
        findings, ctx = _inspect(media_docx)
        broken = [f for f in findings if f.part == BROKEN_PART]
        assert broken and broken[0].locator_value.endswith("#format")
        assert "unsupported" in str(broken[0].before)
        assert any(w["code"] == "MEDIA_PARSE_FAILED" for w in ctx.warnings)

    def test_unknown_format_warns_distinctly(self, tmp_path):
        path = str(tmp_path / "unknown.docx")
        build_media_docx(path)
        _patch_zip(path, {"word/media/image3.gif": b"NOT-AN-IMAGE-AT-ALL" * 8})
        _findings, ctx = _inspect(path)
        assert any(w["code"] == "MEDIA_UNSUPPORTED_FORMAT" for w in ctx.warnings)


class TestScrub:
    def test_every_media_part_is_scrubbed_in_place(self, media_docx):
        rewrite_docx_zip(media_docx, _scrub_settings())
        with zipfile.ZipFile(media_docx) as zf:
            for name in MEDIA_PARTS:
                if name == BROKEN_PART:
                    continue
                assert binary.inspect_media(zf.read(name)) == [], f"{name} still carries metadata"

    def test_the_unparseable_part_survives_untouched(self, media_docx):
        before = _read_zip_entry(media_docx, BROKEN_PART)
        rewrite_docx_zip(media_docx, _scrub_settings())
        assert _read_zip_entry(media_docx, BROKEN_PART) == before

    def test_the_scrub_records_an_unsupported_action(self, media_docx):
        actions = []
        rewrite_docx_zip(media_docx, _scrub_settings(), actions=actions)
        unsupported = [
            a for a in actions
            if a.probe_id == MediaProbe.spec.id and a.action.value == "unsupported"
        ]
        assert [a.part for a in unsupported] == [BROKEN_PART]

    def test_setting_off_leaves_every_image_alone(self, media_docx):
        before = {name: _read_zip_entry(media_docx, name) for name in MEDIA_PARTS}
        settings = MetadataCleaningSettings.from_preset("none")
        rewrite_docx_zip(media_docx, settings)
        for name, data in before.items():
            assert _read_zip_entry(media_docx, name) == data

    def test_the_output_package_is_still_valid(self, media_docx):
        rewrite_docx_zip(media_docx, _scrub_settings())
        assert validate_package(media_docx).errors == []


class TestQuarantine:
    def test_part_relationship_and_override_are_removed(self, media_docx):
        rewrite_docx_zip(media_docx, _scrub_settings(replace_unparseable_media=True))
        assert BROKEN_PART not in _entry_names(media_docx)
        assert b"rIdBroken" not in _read_zip_entry(media_docx, "word/_rels/header1.xml.rels")
        # Pruned by the shared `zip_postprocess._update_content_types` pass,
        # because the part is in `plan.removed_parts` like any other removal.
        content_types = _read_zip_entry(media_docx, "[Content_Types].xml")
        assert b"broken.jpeg" not in content_types
        overrides = [
            node.get("PartName")
            for node in _safe_parse(content_types).iter()
            if str(node.tag).endswith("Override")
        ]
        assert f"/{BROKEN_PART}" not in overrides

    def test_the_referencing_picture_becomes_a_placeholder(self, media_docx):
        rewrite_docx_zip(media_docx, _scrub_settings(replace_unparseable_media=True))
        header = _read_zip_entry(media_docx, "word/header1.xml")
        assert binary.PLACEHOLDER_IMAGE_TEXT.encode() in header
        assert b"imagedata" not in header

    def test_parseable_images_are_not_quarantined(self, media_docx):
        rewrite_docx_zip(media_docx, _scrub_settings(replace_unparseable_media=True))
        names = _entry_names(media_docx)
        for name in MEDIA_PARTS:
            assert (name in names) == (name != BROKEN_PART)
        assert binary.PLACEHOLDER_IMAGE_TEXT.encode() not in _read_zip_entry(
            media_docx, "word/document.xml"
        )

    def test_the_package_validates_after_quarantine(self, media_docx):
        rewrite_docx_zip(media_docx, _scrub_settings(replace_unparseable_media=True))
        assert validate_package(media_docx).errors == []

    def test_a_warning_names_the_quarantine(self, media_docx):
        warnings: list = []
        _run_with_warnings(media_docx, _scrub_settings(replace_unparseable_media=True), warnings)
        assert any(w["code"] == "MEDIA_QUARANTINED" for w in warnings)

    def test_the_fixture_really_declares_that_override(self, media_docx):
        """Guard the guard: without this, the assertion above is vacuous."""
        content_types = _read_zip_entry(media_docx, "[Content_Types].xml")
        assert f'PartName="/{BROKEN_PART}"'.encode() in content_types

    def test_setting_off_keeps_the_unparseable_part(self, media_docx):
        rewrite_docx_zip(media_docx, _scrub_settings())
        assert BROKEN_PART in _entry_names(media_docx)

    def test_every_placeholder_sits_inside_a_run(self, media_docx):
        """A bare ``w:t`` in a ``w:p`` is not valid WordprocessingML."""
        rewrite_docx_zip(media_docx, _scrub_settings(replace_unparseable_media=True))
        header = _safe_parse(_read_zip_entry(media_docx, "word/header1.xml"))
        placeholders = [
            node for node in header.iter(_qn(W_NS, "t"))
            if node.text == binary.PLACEHOLDER_IMAGE_TEXT
        ]
        assert placeholders
        for node in placeholders:
            parent = node.getparent()
            assert parent is not None and parent.tag == _qn(W_NS, "r")


_MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"


def _alternate_content_body(rel_id: str) -> bytes:
    """One picture written the way Word writes a shape, plus a plain one.

    ``mc:AlternateContent`` holds a ``mc:Choice`` and a ``mc:Fallback`` that
    draw *the same image* two ways. Replacing each branch would turn one
    picture into two placeholders.
    """
    return (
        f'<w:body xmlns:w="{W_NS}" xmlns:r="{R_NS}" xmlns:mc="{_MC_NS}" xmlns:a="{A_NS}" '
        f'xmlns:v="{V_NS}">'
        f'<w:p><w:r><mc:AlternateContent>'
        f'<mc:Choice Requires="wps"><w:drawing><a:blip r:embed="{rel_id}"/></w:drawing></mc:Choice>'
        f'<mc:Fallback><w:pict><v:shape><v:imagedata r:id="{rel_id}"/></v:shape></w:pict></mc:Fallback>'
        f'</mc:AlternateContent></w:r></w:p>'
        f'<w:p><w:drawing><a:blip r:embed="{rel_id}"/></w:drawing></w:p>'
        f'</w:body>'
    ).encode()


def _alternate_content_body_repeated(rel_id: str, count: int) -> bytes:
    """``count`` shape pictures, each an ``mc:Choice``/``mc:Fallback`` pair."""
    paragraph = (
        f'<w:p><w:r><mc:AlternateContent>'
        f'<mc:Choice Requires="wps"><w:drawing><a:blip r:embed="{rel_id}"/></w:drawing></mc:Choice>'
        f'<mc:Fallback><w:pict><v:shape><v:imagedata r:id="{rel_id}"/></v:shape></w:pict></mc:Fallback>'
        f'</mc:AlternateContent></w:r></w:p>'
    )
    return (
        f'<w:body xmlns:w="{W_NS}" xmlns:r="{R_NS}" xmlns:mc="{_MC_NS}" xmlns:a="{A_NS}" '
        f'xmlns:v="{V_NS}">{paragraph * count}</w:body>'
    ).encode()


def _serialize_xml(root) -> bytes:
    from lxml import etree

    return etree.tostring(root, encoding="UTF-8", xml_declaration=True)


class TestAlternateContentQuarantine:
    """One picture becomes one placeholder, however Word spelled it."""

    def _replaced(self, rel_id: str = "rIdBroken"):
        from marcut.docx_pkg.probes.media import _replace_drawings

        root = _safe_parse(_alternate_content_body(rel_id))
        count = _replace_drawings(root, {rel_id})
        return root, count

    def test_one_placeholder_run_per_picture(self):
        root, count = self._replaced()
        assert count == 2, "two pictures, two placeholders -- not three"
        texts = [
            node for node in root.iter(_qn(W_NS, "t"))
            if node.text == binary.PLACEHOLDER_IMAGE_TEXT
        ]
        assert len(texts) == 2

    def test_the_alternate_content_container_is_gone(self):
        root, _count = self._replaced()
        assert list(root.iter(f"{{{_MC_NS}}}AlternateContent")) == []
        assert list(root.iter(_qn(W_NS, "drawing"))) == []
        assert list(root.iter(_qn(W_NS, "pict"))) == []

    def test_every_placeholder_is_wrapped_in_a_run(self):
        root, _count = self._replaced()
        for node in root.iter(_qn(W_NS, "t")):
            parent = node.getparent()
            assert parent is not None and parent.tag == _qn(W_NS, "r")

    def test_every_picture_is_replaced_at_scale(self):
        """Identity dedup must survive lxml recycling a freed proxy's id().

        Keying ``seen`` on ``id(target)`` alone collided the moment a removed
        element's proxy was freed and its address reused, so all but a handful
        of the pictures were left in the document with their media gone.
        """
        from marcut.docx_pkg.probes.media import _replace_drawings

        root = _safe_parse(_alternate_content_body_repeated("rIdBroken", 400))
        count = _replace_drawings(root, {"rIdBroken"})
        assert count == 400
        assert list(root.iter(f"{{{_MC_NS}}}AlternateContent")) == []
        assert list(root.iter(_qn(W_NS, "drawing"))) == []
        placeholders = [
            node for node in root.iter(_qn(W_NS, "t"))
            if node.text == binary.PLACEHOLDER_IMAGE_TEXT
        ]
        assert len(placeholders) == 400

    def test_a_package_full_of_them_quarantines_cleanly(self, media_docx):
        header = _safe_parse(_read_zip_entry(media_docx, "word/header1.xml"))
        body = _alternate_content_body_repeated("rIdBroken", 400)
        for paragraph in _safe_parse(body):
            header.append(paragraph)
        _patch_zip(media_docx, {"word/header1.xml": _serialize_xml(header)})

        rewrite_docx_zip(media_docx, _scrub_settings(replace_unparseable_media=True))

        scrubbed = _read_zip_entry(media_docx, "word/header1.xml")
        assert b"AlternateContent" not in scrubbed
        assert b"rIdBroken" not in scrubbed
        assert scrubbed.count(binary.PLACEHOLDER_IMAGE_TEXT.encode()) == 401
        assert validate_package(media_docx).errors == []


class TestPartialScrub:
    """A profile the scrubber refuses leaves identity behind: say so."""

    def _apply(self, name: str, data: bytes):
        settings = _scrub_settings()
        warnings: list = []
        ctx = ScrubContext(settings=settings, warnings=warnings)
        editor = PartEditor(name, data)
        changed = MediaProbe().apply(editor, settings, RemovalPlan(), ctx)
        return changed, editor, warnings, ctx

    def test_an_unscrubbable_profile_warns_and_records(self):
        data = bfx.build_png_with_unscrubbable_icc()
        changed, editor, warnings, ctx = self._apply("word/media/icc.png", data)

        assert changed is True, "the rest of the PNG was still scrubbed"
        assert b"tEXt" not in editor.data
        assert [w["code"] for w in warnings] == ["MEDIA_ICC_UNSUPPORTED"]
        unsupported = [a for a in ctx.actions if a.action.value == "unsupported"]
        assert [a.locator_value for a in unsupported] == ["word/media/icc.png#icc"]

    def test_a_clean_image_warns_about_nothing(self):
        _changed, _editor, warnings, ctx = self._apply(
            "word/media/plain.png", bfx.build_png()
        )
        assert warnings == []
        assert [a for a in ctx.actions if a.action.value == "unsupported"] == []


class TestOversizedMedia:
    """A part over the budget is skipped -- but never silently (ADR 0003)."""

    @staticmethod
    def _oversized(base: bytes) -> bytes:
        return base + b"\x00" * (MAX_MEDIA_BYTES + 1 - len(base))

    def _apply(self, name: str, data: bytes):
        settings = _scrub_settings()
        warnings: list = []
        ctx = ScrubContext(settings=settings, warnings=warnings)
        editor = PartEditor(name, data)
        changed = MediaProbe().apply(editor, settings, RemovalPlan(), ctx)
        return changed, editor, warnings, ctx

    def test_an_oversized_image_warns_and_records_unsupported(self):
        data = self._oversized(bfx.build_jpeg())
        changed, editor, warnings, ctx = self._apply("word/media/huge.jpeg", data)

        assert changed is False
        assert editor.data == data, "the bytes must come back exactly as they went in"
        assert [w["code"] for w in warnings] == ["MEDIA_TOO_LARGE"]
        unsupported = [
            a for a in ctx.actions
            if a.probe_id == MediaProbe.spec.id and a.action.value == "unsupported"
        ]
        assert [(a.part, a.detail) for a in unsupported] == [
            ("word/media/huge.jpeg", "exceeds media budget")
        ]

    def test_an_oversized_non_media_part_stays_silent(self):
        """The budget guard is about images, not about every large blob."""
        data = self._oversized(b"NOTANIMAGE")
        changed, _editor, warnings, ctx = self._apply("word/embeddings/big.bin", data)

        assert changed is False and warnings == [] and ctx.actions == []


def _run_with_warnings(path: str, settings, warnings: list) -> None:
    """``rewrite_docx_zip`` with a caller-owned warning list.

    ``rewrite_docx_zip`` builds its own ``ScrubContext``; the probe appends
    warnings to it, so the test drives the probe's ``plan``/``apply``
    directly against the same package to read them back.
    """
    from marcut.docx_pkg.probes.base import PartEditor

    probe = MediaProbe()
    ctx = ScrubContext(settings=settings, warnings=warnings)
    with zipfile.ZipFile(path) as zin:
        items = zin.infolist()
        plan = probe.plan(zin, items, settings)
        for item in items:
            if item.filename in plan.removed_parts:
                continue
            editor = PartEditor(item.filename, zin.read(item.filename))
            probe.apply(editor, settings, plan, ctx)


class TestVectorFormats:
    """P4: SVG, EMF and WMF are pictures like any other now."""

    def test_each_vector_part_is_inspected_and_scrubbed(self, media_docx):
        findings, _ctx = _inspect(media_docx)
        vector = {
            "word/media/image6.svg", "word/media/image7.emf", "word/media/image8.wmf",
        }
        assert vector <= {f.part for f in findings}
        rewrite_docx_zip(media_docx, _scrub_settings())
        with zipfile.ZipFile(media_docx) as archive:
            svg_bytes = archive.read("word/media/image6.svg")
            emf_bytes = archive.read("word/media/image7.emf")
            wmf_bytes = archive.read("word/media/image8.wmf")
        assert b"jane.example" not in svg_bytes and b"<title" not in svg_bytes
        assert bfx.EMF_PRIVATE_COMMENT not in emf_bytes
        assert bfx.WMF_COMMENT not in wmf_bytes
        # The drawing survives all three.
        assert b'fill="#336699"' in svg_bytes
        assert struct.pack("<ii", 64, 64) in emf_bytes
        assert struct.pack("<IHhh", 5, 0x020C, 64, 64) in wmf_bytes

    def test_an_unparseable_metafile_is_quarantined_when_asked(self, tmp_path):
        """The ADR 0003 carve-out for EMF/WMF/SVG is retired with the parsers."""
        path = str(tmp_path / "broken_emf.docx")
        build_media_docx(path)
        _patch_zip(path, {"word/media/image7.emf": bfx.build_emf()[:60]})
        _findings, ctx = _inspect(path)
        assert any(
            f.part == "word/media/image7.emf" and f.locator_value.endswith("#format")
            for f in _findings
        )
        assert any(w["code"] == "MEDIA_PARSE_FAILED" for w in ctx.warnings)
        rewrite_docx_zip(path, _scrub_settings(replace_unparseable_media=True))
        assert "word/media/image7.emf" not in _entry_names(path)
