"""The P6 re-review follow-ups (the review-closure slice of plan item 10).

Each test drives the real stream phase and asserts on a named literal --
the font that must survive, the style id that must not be pruned, the
label that must be blanked -- rather than on an element count, so a
failure says which surface regressed.
"""
from __future__ import annotations

import shutil
import zipfile
from pathlib import Path
from typing import Dict

import pytest
from docx import Document

from marcut.docx_pkg.opc.validate import validate_package
from marcut.docx_pkg.settings import MetadataCleaningSettings
from marcut.docx_pkg.zip_postprocess import rewrite_docx_zip
from tests.docx_io_golden import fixtures as fx
from tests.test_p6_package_defects import _add_override, _add_relationship, _patch_zip

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _parts(path: Path) -> Dict[str, bytes]:
    with zipfile.ZipFile(path) as zin:
        return {name: zin.read(name) for name in zin.namelist()}


def _scrub(path: Path, **overrides) -> Dict[str, bytes]:
    settings = MetadataCleaningSettings.from_preset("none")
    for name, value in overrides.items():
        setattr(settings, name, value)
    rewrite_docx_zip(str(path), settings)
    return _parts(path)


def _base_docx(tmp_path: Path, name: str = "base.docx") -> Path:
    path = tmp_path / name
    document = Document()
    document.add_paragraph("Body text.")
    document.save(str(path))
    return path


# -- F1: fonts referenced only from the style table -------------------------


@pytest.fixture()
def style_font_docx(tmp_path: Path) -> Path:
    """``Garamond`` reachable only from ``w:docDefaults``, ``Cambria`` only
    from a style's own ``w:rPr``, and one font nothing names at all."""
    path = _base_docx(tmp_path, "style-fonts.docx")
    with zipfile.ZipFile(path) as zin:
        styles = zin.read("word/styles.xml").decode()
        fonts = zin.read("word/fontTable.xml").decode()

    styles = styles.replace(
        "<w:docDefaults>",
        '<w:docDefaults><w:rPrDefault><w:rPr>'
        '<w:rFonts w:ascii="Garamond" w:hAnsi="Garamond"/>'
        "</w:rPr></w:rPrDefault>",
        1,
    )
    styles = styles.replace(
        "</w:styles>",
        '<w:style w:type="paragraph" w:styleId="Normal" w:default="1">'
        '<w:name w:val="Normal"/><w:rPr>'
        '<w:rFonts w:ascii="Cambria" w:hAnsi="Cambria"/>'
        "</w:rPr></w:style></w:styles>",
        1,
    )
    entries = "".join(
        f'<w:font w:name="{name}"><w:panose1 w:val="020B0604020202020204"/>'
        f'<w:sig w:usb0="E0002AFF"/></w:font>'
        for name in ("Garamond", "Cambria", "Bookman Old Style")
    )
    fonts = fonts.replace("</w:fonts>", f"{entries}</w:fonts>", 1)
    _patch_zip(path, {
        "word/styles.xml": styles.encode(),
        "word/fontTable.xml": fonts.encode(),
    })
    return path


class TestStyleTableFontReferences:
    def test_fonts_named_only_by_the_style_table_survive(self, style_font_docx: Path):
        parts = _scrub(style_font_docx, clean_font_fingerprint=True)
        table = parts["word/fontTable.xml"]
        assert b'w:name="Garamond"' in table
        assert b'w:name="Cambria"' in table
        assert b"panose1" not in table

    def test_a_font_nothing_references_is_still_pruned(self, style_font_docx: Path):
        parts = _scrub(style_font_docx, clean_font_fingerprint=True)
        assert b"Bookman Old Style" not in parts["word/fontTable.xml"]

    def test_the_scrub_is_a_fixed_point_on_the_v2_fixture(self, tmp_path: Path):
        """A second scrub of a scrubbed package must change nothing.

        It did not: ``word/stylesWithEffects.xml`` was scanned for font
        references and then deleted, so the second pass no longer saw the
        only reference to ``Courier`` and pruned it out of the font table.
        """
        fixture = tmp_path / "kitchen_sink_v2.docx"
        fx.build_kitchen_sink_v2_docx(str(fixture))
        first = tmp_path / "first.docx"
        shutil.copy(fixture, first)
        rewrite_docx_zip(str(first), MetadataCleaningSettings.from_preset("default"))
        second = tmp_path / "second.docx"
        shutil.copy(first, second)
        rewrite_docx_zip(str(second), MetadataCleaningSettings.from_preset("default"))
        assert _parts(second) == _parts(first)


# -- F2: a list style reached only through numbering.xml --------------------

_NUMBERING_XML = (
    f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<w:numbering xmlns:w="{_W}">'
    f'<w:abstractNum w:abstractNumId="0">'
    f'<w:numStyleLink w:val="AcmeMatterList"/>'
    f"</w:abstractNum>"
    f'<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>'
    f"</w:numbering>"
).encode()

_NUMBERING_TYPE = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering"
)
_NUMBERING_CONTENT_TYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"
)


def _with_numbering(path: Path, numbering: bytes = _NUMBERING_XML) -> None:
    with zipfile.ZipFile(path) as zin:
        rels = zin.read("word/_rels/document.xml.rels")
        content_types = zin.read("[Content_Types].xml")
        has_numbering = "word/numbering.xml" in zin.namelist()
    updates = {"word/numbering.xml": numbering} if has_numbering else {}
    if not has_numbering:
        rels = _add_relationship(rels, "rIdNum", _NUMBERING_TYPE, "numbering.xml")
        content_types = _add_override(
            content_types, "/word/numbering.xml", _NUMBERING_CONTENT_TYPE
        )
    _patch_zip(
        path,
        {**updates,
         "word/_rels/document.xml.rels": rels,
         "[Content_Types].xml": content_types},
        {} if has_numbering else {"word/numbering.xml": numbering},
    )


@pytest.fixture()
def list_style_docx(tmp_path: Path) -> Path:
    """A custom list style nothing in the story names: its only reference
    is ``w:numStyleLink`` inside ``word/numbering.xml``."""
    path = _base_docx(tmp_path, "list-style.docx")
    with zipfile.ZipFile(path) as zin:
        styles = zin.read("word/styles.xml").decode()
    styles = styles.replace(
        "</w:styles>",
        '<w:style w:type="numbering" w:customStyle="1" w:styleId="AcmeMatterList">'
        '<w:name w:val="Acme Matter List"/>'
        '<w:pPr><w:numPr><w:numId w:val="1"/></w:numPr></w:pPr>'
        "</w:style></w:styles>",
        1,
    )
    _patch_zip(path, {"word/styles.xml": styles.encode()})
    _with_numbering(path)
    return path


class TestNumberingStyleLinks:
    def test_a_style_reached_only_through_numStyleLink_survives(self, list_style_docx: Path):
        parts = _scrub(list_style_docx, clean_style_fingerprint=True)
        assert b"AcmeMatterList" in parts["word/styles.xml"]
        assert validate_package(str(list_style_docx)).ok

    def test_the_validator_flags_a_dangling_numStyleLink(self, tmp_path: Path):
        path = _base_docx(tmp_path, "dangling-list.docx")
        _with_numbering(path)
        issues = validate_package(str(path)).issues
        assert [i for i in issues if i.code == "STYLE_REF_DANGLING"
                and i.part == "word/numbering.xml"]


# -- F3: chartEx category labels -------------------------------------------

_CX = "http://schemas.microsoft.com/office/drawing/2014/chartex"

_CHARTEX_XML = (
    f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<cx:chartSpace xmlns:cx="{_CX}"><cx:chartData><cx:data cx:id="0">'
    f'<cx:strDim cx:type="cat"><cx:lvl cx:ptCount="2">'
    f'<cx:pt cx:idx="0">Dana Reviewer</cx:pt>'
    f'<cx:pt cx:idx="1">Acme LLP</cx:pt></cx:lvl></cx:strDim>'
    f'<cx:numDim cx:type="val"><cx:lvl cx:ptCount="2">'
    f'<cx:pt cx:idx="0">41</cx:pt><cx:pt cx:idx="1">17</cx:pt>'
    f"</cx:lvl></cx:numDim>"
    f"</cx:data></cx:chartData></cx:chartSpace>"
).encode()


class TestChartExLabels:
    def test_chartex_category_labels_are_blanked_and_values_are_not(self, tmp_path: Path):
        path = _base_docx(tmp_path, "chartex.docx")
        _patch_zip(path, {}, {"word/charts/chartEx1.xml": _CHARTEX_XML})
        parts = _scrub(path, clean_chart_labels=True)
        chart = parts["word/charts/chartEx1.xml"]
        assert b"Dana Reviewer" not in chart
        assert b"Acme LLP" not in chart
        assert b">41<" in chart and b">17<" in chart


# -- F4 (superseded by Q3): the two Word privacy flags are left alone -------

class TestPrivacyFlagsAreLeftAlone:
    """``w:removePersonalInformation``/``w:removeDateAndTime`` instruct Word
    to rewrite every revision author to "Author" and drop every ``w:date``
    on the reviewer's next save. Marcut never *sets* them -- that is its own
    track-changes audit trail. It never *removes* them either: a flag
    already in the document is the author's own standing instruction, and
    deleting it is a privacy downgrade (Q3)."""

    def test_a_flag_the_author_set_survives_the_scrub(self, tmp_path: Path):
        path = _base_docx(tmp_path, "privacy-flags.docx")
        with zipfile.ZipFile(path) as zin:
            settings_xml = zin.read("word/settings.xml").decode()
        settings_xml = settings_xml.replace(
            "</w:settings>",
            '<w:removePersonalInformation w:val="true"/>'
            '<w:removeDateAndTime w:val="true"/></w:settings>',
            1,
        )
        _patch_zip(path, {"word/settings.xml": settings_xml.encode()})

        parts = _scrub(path, clean_editor_state=True)
        assert b"removePersonalInformation" in parts["word/settings.xml"]
        assert b"removeDateAndTime" in parts["word/settings.xml"]
        # The rest of the editor state still goes.
        assert b"trackRevisions" not in parts["word/settings.xml"]

    def test_a_document_without_them_does_not_gain_them(self, tmp_path: Path):
        path = _base_docx(tmp_path, "no-privacy-flags.docx")
        parts = _scrub(path, clean_editor_state=True)
        assert b"removePersonalInformation" not in parts["word/settings.xml"]
        assert b"removeDateAndTime" not in parts["word/settings.xml"]


# -- F7: the glossary document's own headers --------------------------------

_R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_GLOSSARY_HEADER = (
    f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<w:hdr xmlns:w="{_W}"><w:p><w:r><w:t>Acme LLP - matter 2025-0441</w:t>'
    f"</w:r></w:p></w:hdr>"
).encode()


@pytest.fixture()
def glossary_header_docx(tmp_path: Path) -> Path:
    """A glossary document with a section of its own, whose
    ``w:headerReference`` names ``word/glossary/header1.xml``."""
    path = _base_docx(tmp_path, "glossary-header.docx")
    glossary = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:glossaryDocument xmlns:w="{_W}" xmlns:r="{_R_NS}"><w:docParts><w:docPart>'
        f'<w:docPartPr><w:name w:val="Acme signature block"/></w:docPartPr>'
        f"<w:docPartBody><w:p><w:r><w:t>Acme LLP</w:t></w:r></w:p>"
        f'<w:sectPr><w:headerReference w:type="default" r:id="rIdGlossaryHdr"/></w:sectPr>'
        f"</w:docPartBody></w:docPart></w:docParts></w:glossaryDocument>"
    ).encode()
    glossary_rels = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rIdGlossaryHdr" Type="{_R_NS}/header" Target="header1.xml"/>'
        f"</Relationships>"
    ).encode()

    with zipfile.ZipFile(path) as zin:
        rels = zin.read("word/_rels/document.xml.rels")
        content_types = zin.read("[Content_Types].xml")
    rels = _add_relationship(
        rels, "rIdGlossary", f"{_R_NS}/glossaryDocument", "glossary/document.xml"
    )
    content_types = _add_override(
        content_types, "/word/glossary/document.xml",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document.glossary+xml",
    )
    content_types = _add_override(
        content_types, "/word/glossary/header1.xml",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml",
    )
    _patch_zip(
        path,
        {"word/_rels/document.xml.rels": rels, "[Content_Types].xml": content_types},
        {"word/glossary/document.xml": glossary,
         "word/glossary/_rels/document.xml.rels": glossary_rels,
         "word/glossary/header1.xml": _GLOSSARY_HEADER},
    )
    return path


class TestGlossaryHeadersFooters:
    def test_the_input_validates(self, glossary_header_docx: Path):
        assert validate_package(str(glossary_header_docx)).ok

    def test_the_glossary_header_and_its_reference_both_go(self, glossary_header_docx: Path):
        parts = _scrub(glossary_header_docx, clean_headers_footers=True)
        assert "word/glossary/header1.xml" not in parts
        assert b"Acme LLP - matter" not in b"".join(parts.values())
        assert b"headerReference" not in parts["word/glossary/document.xml"]
        assert validate_package(str(glossary_header_docx)).ok

    def test_it_is_kept_when_the_setting_is_off(self, glossary_header_docx: Path):
        parts = _scrub(glossary_header_docx, clean_author=True)
        assert "word/glossary/header1.xml" in parts


# -- F6: pid renumbering after the R4 label retention -----------------------

_CUSTOM_PROPS_NS = (
    "http://schemas.openxmlformats.org/officeDocument/2006/custom-properties"
)
_VT_NS = "http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"
_FMTID = "{D5CDD505-2E9C-101B-9397-08002B2CF9AE}"


def _custom_properties(*names: str) -> bytes:
    body = "".join(
        f'<property fmtid="{_FMTID}" pid="{pid}" name="{name}">'
        f"<vt:lpwstr>value-{pid}</vt:lpwstr></property>"
        for pid, name in enumerate(names, start=2)
    )
    return (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Properties xmlns="{_CUSTOM_PROPS_NS}" xmlns:vt="{_VT_NS}">'
        f"{body}</Properties>"
    ).encode()


class TestRetainedLabelRenumbering:
    def test_surviving_label_properties_are_renumbered_from_two(self, tmp_path: Path):
        path = _base_docx(tmp_path, "custom-props.docx")
        _patch_zip(
            path,
            {},
            {"docProps/custom.xml": _custom_properties(
                "Matter", "Client", "Reviewer",
                "MSIP_Label_9f1c2a44_Enabled", "MSIP_Label_9f1c2a44_SiteId",
            )},
        )
        with zipfile.ZipFile(path) as zin:
            rels = zin.read("_rels/.rels")
            content_types = zin.read("[Content_Types].xml")
        rels = _add_relationship(
            rels,
            "rIdCustomProps",
            f"{_R_NS}/custom-properties",
            "docProps/custom.xml",
        )
        content_types = _add_override(
            content_types, "/docProps/custom.xml",
            "application/vnd.openxmlformats-officedocument.custom-properties+xml",
        )
        _patch_zip(path, {"_rels/.rels": rels, "[Content_Types].xml": content_types})

        parts = _scrub(path, clean_custom_properties=True)
        custom = parts["docProps/custom.xml"].decode()
        assert "Matter" not in custom and "Reviewer" not in custom
        assert 'pid="2"' in custom and 'pid="3"' in custom
        assert 'pid="5"' not in custom and 'pid="6"' not in custom


# -- F8: custom theme colour names ------------------------------------------

_A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"


class TestThemeCustomColourNames:
    def test_custClr_names_are_removed(self, tmp_path: Path):
        path = _base_docx(tmp_path, "theme-colours.docx")
        with zipfile.ZipFile(path) as zin:
            theme = zin.read("word/theme/theme1.xml").decode()
        theme = theme.replace(
            "</a:theme>",
            '<a:custClrLst>'
            '<a:custClr name="Acme Slate"><a:srgbClr val="46535B"/></a:custClr>'
            '<a:custClr name="Acme Gold"><a:srgbClr val="C8A15B"/></a:custClr>'
            "</a:custClrLst></a:theme>",
            1,
        )
        _patch_zip(path, {"word/theme/theme1.xml": theme.encode()})

        parts = _scrub(path, clean_theme_identity=True)
        rewritten = parts["word/theme/theme1.xml"]
        assert b"Acme Slate" not in rewritten
        assert b"Acme Gold" not in rewritten
        # The palette itself is kept: only the names identified the firm.
        assert b"46535B" in rewritten and b"C8A15B" in rewritten


# -- F9/Q1: comment markers are pruned in the stream pass -------------------

_COMMENTS_XML = (
    f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<w:comments xmlns:w="{_W}">'
    f'<w:comment w:id="1" w:author="Dana Reviewer" w:date="2025-04-03T14:22:00Z">'
    f"<w:p><w:r><w:t>Check this clause.</w:t></w:r></w:p></w:comment>"
    f"</w:comments>"
).encode()


@pytest.fixture()
def commented_docx(tmp_path: Path) -> Path:
    path = _base_docx(tmp_path, "commented.docx")
    with zipfile.ZipFile(path) as zin:
        document = zin.read("word/document.xml").decode()
        rels = zin.read("word/_rels/document.xml.rels")
        content_types = zin.read("[Content_Types].xml")
    document = document.replace(
        "</w:body>",
        f'<w:p xmlns:w="{_W}">'
        f'<w:commentRangeStart w:id="1"/><w:r><w:t>Clause 4.</w:t></w:r>'
        f'<w:commentRangeEnd w:id="1"/>'
        f'<w:r><w:commentReference w:id="1"/></w:r></w:p></w:body>',
        1,
    )
    rels = _add_relationship(rels, "rIdComments", f"{_R_NS}/comments", "comments.xml")
    content_types = _add_override(
        content_types, "/word/comments.xml",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml",
    )
    _patch_zip(
        path,
        {"word/document.xml": document.encode(),
         "word/_rels/document.xml.rels": rels,
         "[Content_Types].xml": content_types},
        {"word/comments.xml": _COMMENTS_XML},
    )
    return path


class TestCommentMarkersInTheStreamPass:
    def test_the_input_validates(self, commented_docx: Path):
        assert validate_package(str(commented_docx)).ok

    def test_a_raw_rewrite_leaves_no_dangling_marker(self, commented_docx: Path):
        parts = _scrub(
            commented_docx,
            clean_review_comments_visible=True,
            clean_review_comments_hidden=True,
        )
        assert "word/comments.xml" not in parts
        document = parts["word/document.xml"]
        for marker in (b"commentReference", b"commentRangeStart", b"commentRangeEnd"):
            assert marker not in document, marker
        result = validate_package(str(commented_docx))
        assert not [i for i in result.issues if i.code == "COMMENT_REF_DANGLING"]

    def test_markers_survive_while_their_comment_does(self, commented_docx: Path):
        parts = _scrub(commented_docx, clean_review_comments_visible=False)
        assert b"commentReference" in parts["word/document.xml"]

    def test_the_full_pipeline_is_idempotent_with_the_object_graph_pass(
        self, commented_docx: Path, tmp_path: Path
    ):
        """The hardener runs first and removes the markers; the stream pass
        must then find nothing left to do rather than fail."""
        from marcut.docx_io import DocxMap

        out = tmp_path / "scrubbed.docx"
        settings = MetadataCleaningSettings.from_preset("maximum")
        docx_map = DocxMap.load(str(commented_docx))
        docx_map.scrub_metadata(settings)
        docx_map.save(str(out))

        with zipfile.ZipFile(out) as zin:
            document = zin.read("word/document.xml")
        assert b"commentReference" not in document
        result = validate_package(str(out))
        assert not [i for i in result.issues if i.code == "COMMENT_REF_DANGLING"]


# -- F10/F11: glossary styles, and one plan-phase pass ----------------------

_GLOSSARY_STYLES = (
    f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<w:styles xmlns:w="{_W}">'
    f'<w:latentStyles w:count="376"><w:lsdException w:name="Normal"/></w:latentStyles>'
    f'<w:style w:type="paragraph" w:customStyle="1" w:styleId="AcmeGlossaryHeading" '
    f'w:rsid="00A1B2C3"><w:name w:val="Acme Glossary Heading"/>'
    f"<w:personalCompose/></w:style>"
    f"</w:styles>"
).encode()


class TestGlossaryStyleFingerprint:
    def test_the_glossary_style_table_is_scrubbed_too(self, tmp_path: Path):
        path = _base_docx(tmp_path, "glossary-styles.docx")
        _patch_zip(path, {}, {"word/glossary/styles.xml": _GLOSSARY_STYLES})
        parts = _scrub(path, clean_style_fingerprint=True)
        styles = parts["word/glossary/styles.xml"]
        assert b"latentStyles" not in styles
        assert b"00A1B2C3" not in styles
        assert b"personalCompose" not in styles
        assert b"AcmeGlossaryHeading" not in styles


class TestPlanPhaseScansOnce:
    """The bookmark scan and the style/font reference scan used to make a
    full pass each, so word/document.xml -- routinely the largest XML part
    in the package -- was read and parsed twice before a single entry was
    streamed. One shared pass now answers both (F11)."""

    def test_each_part_is_parsed_once_in_the_plan_phase(self, tmp_path: Path, monkeypatch):
        from marcut.docx_pkg.probes import plan_scan as plan_scan_module

        path = _base_docx(tmp_path, "one-pass.docx")
        parsed: list = []
        real = plan_scan_module._safe_fromstring

        def counting(data, *args, **kwargs):
            parsed.append(len(data))
            return real(data, *args, **kwargs)

        with zipfile.ZipFile(path) as zin:
            scannable = {
                item.filename: len(zin.read(item.filename))
                for item in zin.infolist()
                if item.filename.startswith("word/")
                and item.filename.endswith(".xml")
                and not item.filename.startswith("word/_rels/")
            }

        monkeypatch.setattr(plan_scan_module, "_safe_fromstring", counting)
        _scrub(path, clean_bookmarks_auto=True, clean_style_fingerprint=True,
               clean_font_fingerprint=True)

        assert parsed, "the plan phase parsed nothing at all"
        assert len(parsed) == len(scannable), (
            f"{len(parsed)} parses for {len(scannable)} scannable parts: "
            f"{sorted(scannable.items())} vs {parsed}"
        )
        document = scannable["word/document.xml"]
        assert parsed.count(document) == 1
