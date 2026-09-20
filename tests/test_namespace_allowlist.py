"""The ECMA-376 namespace allow-list ``clean_nonstandard_xml`` scrubs against.

Before this fix ``zip_postprocess.KNOWN_NAMESPACES`` listed ten namespaces
and ``_strip_nonstandard_elements`` removed every element and attribute in
any other namespace. That set had no ``pic:`` (every inline picture), no
``c:``/``cdr:`` (charts), no ``dgm:`` (SmartArt), no ``m:`` (equations) and
none of the Part 4 VML/Office urns (textboxes, watermarks, legacy drawing
fallbacks), so with ``clean_nonstandard_xml`` on -- the dataclass default,
and the ``maximum`` preset -- a scrub silently deleted all of them from the
document it was meant to only de-identify. Reproduced on
``sample-files/loan-term-sheet.docx``, whose header picture lost its
``pic:pic``/``a:blip`` entirely.

This module pins the policy in ``opc/namespaces.py``: content in an
ECMA-376 (or foundation) namespace always survives both scrubbing
settings, a ``schemas.microsoft.com/office`` extension namespace goes only
with ``clean_microsoft_extension_xml``, and a genuinely foreign vocabulary
goes with ``clean_nonstandard_xml``.
"""
from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

import pytest

from marcut.docx_pkg.opc import namespaces as ns_policy
from marcut.docx_pkg.opc.validate import validate_package
from marcut.docx_pkg.settings import MetadataCleaningSettings
from marcut.docx_pkg.zip_postprocess import rewrite_docx_zip

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
PIC = "http://schemas.openxmlformats.org/drawingml/2006/picture"
C = "http://schemas.openxmlformats.org/drawingml/2006/chart"
M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
DGM = "http://schemas.openxmlformats.org/drawingml/2006/diagram"
DSP = "http://schemas.microsoft.com/office/drawing/2008/diagram"
DS = "http://schemas.openxmlformats.org/officeDocument/2006/customXmlDataProperties"
V = "urn:schemas-microsoft-com:vml"
O = "urn:schemas-microsoft-com:office:office"  # noqa: E741 - the OOXML prefix
W10 = "urn:schemas-microsoft-com:office:word"
FOREIGN = "http://fingerprint.example/tracker/2019"

_CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Default Extension="png" ContentType="image/png"/>'
    '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-'
    'officedocument.wordprocessingml.document.main+xml"/>'
    '<Override PartName="/word/charts/chart1.xml" ContentType="application/vnd.openxmlformats-'
    'officedocument.drawingml.chart+xml"/>'
    '<Override PartName="/word/diagrams/data1.xml" ContentType="application/vnd.openxmlformats-'
    'officedocument.drawingml.diagramData+xml"/>'
    '<Override PartName="/word/diagrams/drawing1.xml" '
    'ContentType="application/vnd.ms-office.drawingml.diagramDrawing+xml"/>'
    "</Types>"
)

_ROOT_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
    'relationships/officeDocument" Target="word/document.xml"/></Relationships>'
)

_DOC_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId10" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
    'relationships/image" Target="media/image1.png"/>'
    '<Relationship Id="rId11" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
    'relationships/chart" Target="charts/chart1.xml"/>'
    '<Relationship Id="rId12" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
    'relationships/image" Target="media/image1.png"/>'
    '<Relationship Id="rId13" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
    'relationships/diagramData" Target="diagrams/data1.xml"/>'
    "</Relationships>"
)

_CHART = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<c:chartSpace xmlns:c="{C}" xmlns:a="{A}" xmlns:r="{R}">'
    "<c:chart><c:title><c:tx><c:rich>"
    f'<a:p xmlns:a="{A}"><a:r><a:t>Quarterly totals</a:t></a:r></a:p>'
    "</c:rich></c:tx></c:title>"
    "<c:plotArea><c:barChart><c:ser><c:idx val=\"0\"/></c:ser></c:barChart></c:plotArea>"
    "</c:chart></c:chartSpace>"
)

#: One paragraph per construct, so a loss is attributable.
_DOCUMENT = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<w:document xmlns:w="{W}" xmlns:r="{R}" xmlns:a="{A}" xmlns:wp="{WP}" '
    f'xmlns:pic="{PIC}" xmlns:c="{C}" xmlns:m="{M}" xmlns:v="{V}" xmlns:o="{O}" '
    f'xmlns:w10="{W10}" xmlns:dgm="{DGM}" xmlns:tr="{FOREIGN}">'
    "<w:body>"
    # 1. inline picture
    "<w:p><w:r><w:drawing><wp:inline><wp:extent cx=\"914400\" cy=\"914400\"/>"
    '<wp:docPr id="1" name="Picture 1"/>'
    "<a:graphic><a:graphicData "
    'uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
    '<pic:pic><pic:nvPicPr><pic:cNvPr id="1" name="logo.png"/><pic:cNvPicPr/></pic:nvPicPr>'
    '<pic:blipFill><a:blip r:embed="rId10"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
    '<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="914400" cy="914400"/></a:xfrm>'
    '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic>'
    "</a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>"
    # 2. chart reference
    "<w:p><w:r><w:drawing><wp:inline><wp:extent cx=\"914400\" cy=\"914400\"/>"
    '<wp:docPr id="2" name="Chart 1"/>'
    "<a:graphic><a:graphicData "
    'uri="http://schemas.openxmlformats.org/drawingml/2006/chart">'
    "<c:chart r:id=\"rId11\"/></a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>"
    # 3. VML textbox (Part 4 transitional)
    "<w:p><w:r><w:pict>"
    '<v:shapetype id="_x0000_t202" o:spt="202" coordsize="21600,21600"/>'
    '<v:shape id="_x0000_s1026" type="#_x0000_t202" style="width:100pt;height:50pt">'
    '<v:imagedata r:id="rId12" o:title="scan.png"/>'
    "<v:textbox><w:txbxContent><w:p><w:r><w:t>Boxed note</w:t></w:r></w:p></w:txbxContent>"
    '</v:textbox><w10:wrap type="square"/></v:shape>'
    "</w:pict></w:r></w:p>"
    # 4. SmartArt anchor (the diagram's own data part is referenced from here)
    "<w:p><w:r><w:drawing><wp:inline><wp:extent cx=\"914400\" cy=\"914400\"/>"
    '<wp:docPr id="3" name="Diagram 1"/>'
    "<a:graphic><a:graphicData "
    'uri="http://schemas.openxmlformats.org/drawingml/2006/diagram">'
    '<dgm:relIds r:dm="rId13"/></a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>' 
    # 5. OMML equation
    "<w:p><m:oMathPara><m:oMath><m:r><m:t>E=mc2</m:t></m:r></m:oMath></m:oMathPara></w:p>"
    # 6. a genuinely foreign vocabulary: this one must go
    '<w:p><w:r><w:t>text</w:t></w:r><tr:beacon tr:user="jane@example.com"/></w:p>'
    "</w:body></w:document>"
)

#: ``(label, xpath-ish fingerprint that must survive)``.
SURVIVORS = (
    ("inline picture", f"{{{PIC}}}pic"),
    ("picture blip", f"{{{A}}}blip"),
    ("chart reference", f"{{{C}}}chart"),
    ("VML shape", f"{{{V}}}shape"),
    ("VML textbox", f"{{{V}}}textbox"),
    # ``o:title`` is deliberately blanked by ``clean_original_filenames``,
    # so the Office urn is pinned on an attribute no setting targets.
    ("Office urn attribute", f"{{{O}}}spt"),
    ("Word urn wrap", f"{{{W10}}}wrap"),
    ("OMML equation", f"{{{M}}}oMath"),
    ("SmartArt anchor", f"{{{DGM}}}relIds"),
)


#: The SmartArt pair: the diagram's own model (``dgm:``, ECMA) and Word's
#: cached rendering of it (``dsp:``, a Microsoft namespace that is
#: nonetheless the whole body of its part).
SMARTART_TEXT = "Priya Raghavan, Regional Director"

_DIAGRAM_DATA = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<dgm:dataModel xmlns:dgm="{DGM}" xmlns:a="{A}">'
    '<dgm:ptLst><dgm:pt modelId="{0001}"><dgm:t><a:p><a:r><a:t>'
    f"{SMARTART_TEXT}"
    "</a:t></a:r></a:p></dgm:t></dgm:pt></dgm:ptLst></dgm:dataModel>"
)

_DIAGRAM_DRAWING = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<dsp:drawing xmlns:dsp="{DSP}" xmlns:a="{A}">'
    "<dsp:spTree><dsp:sp><dsp:txBody><a:p><a:r><a:t>"
    f"{SMARTART_TEXT}"
    "</a:t></a:r></a:p></dsp:txBody></dsp:sp></dsp:spTree></dsp:drawing>"
)

_DIAGRAM_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rIdDiagramDrawing" '
    'Type="http://schemas.microsoft.com/office/2007/relationships/diagramDrawing" '
    'Target="drawing1.xml"/></Relationships>'
)


def _png() -> bytes:
    from tests import binary_fixtures as bfx

    return bfx.build_png()


def _build(path: Path) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _CONTENT_TYPES)
        z.writestr("_rels/.rels", _ROOT_RELS)
        z.writestr("word/_rels/document.xml.rels", _DOC_RELS)
        z.writestr("word/document.xml", _DOCUMENT)
        z.writestr("word/charts/chart1.xml", _CHART)
        z.writestr("word/media/image1.png", _png())
        z.writestr("word/diagrams/data1.xml", _DIAGRAM_DATA)
        z.writestr("word/diagrams/drawing1.xml", _DIAGRAM_DRAWING)
        z.writestr("word/diagrams/_rels/data1.xml.rels", _DIAGRAM_RELS)


def _scrub(source: Path, tmp_path: Path, preset: str) -> Path:
    destination = tmp_path / f"{preset}.docx"
    shutil.copy(source, destination)
    settings = MetadataCleaningSettings.from_preset(preset)
    # ``balanced`` leaves both scrubbing settings off; this module is about
    # what they do when on, so force them on in every case.
    settings.clean_nonstandard_xml = True
    settings.clean_microsoft_extension_xml = True
    # Not the subject here, and it would delete the constructs wholesale
    # for unrelated reasons.
    settings.clean_headers_footers = False
    settings.clean_orphaned_parts = False
    rewrite_docx_zip(str(destination), settings)
    return destination


@pytest.fixture()
def rich_docx(tmp_path) -> Path:
    path = tmp_path / "rich.docx"
    _build(path)
    return path


def _document_of(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        return z.read("word/document.xml").decode("utf-8")


def _names_in(path: Path, part: str = "word/document.xml") -> set:
    """Every element tag and attribute name in ``part``, Clark notation.

    Compared on the parsed tree rather than the raw bytes so the assertion
    does not depend on which prefix lxml happened to serialize with.
    """
    from lxml import etree

    with zipfile.ZipFile(path) as z:
        root = etree.fromstring(z.read(part))
    names = set()
    for element in root.iter():
        if isinstance(element.tag, str):
            names.add(element.tag)
        names.update(element.attrib)
    return names


class TestPolicy:
    def test_every_bucket_is_classified(self):
        assert ns_policy.classify_namespace(PIC) == ns_policy.OOXML
        assert ns_policy.classify_namespace(DGM) == ns_policy.OOXML
        assert ns_policy.classify_namespace(M) == ns_policy.OOXML
        assert ns_policy.classify_namespace(DS) == ns_policy.OOXML
        assert ns_policy.classify_namespace(W10) == ns_policy.OOXML
        assert ns_policy.classify_namespace(V) == ns_policy.OOXML
        # Microsoft-hosted, but the whole body of a part: content.
        assert ns_policy.classify_namespace(DSP) == ns_policy.OOXML
        # Microsoft-hosted, and the only copy of a text box's text whenever
        # the ``mc:AlternateContent`` around it has no VML fallback: content.
        for content in (
            "http://schemas.microsoft.com/office/word/2010/wordprocessingShape",
            "http://schemas.microsoft.com/office/word/2010/wordprocessingGroup",
            "http://schemas.microsoft.com/office/word/2010/wordprocessingCanvas",
        ):
            assert ns_policy.classify_namespace(content) == ns_policy.OOXML
        # Microsoft-hosted decorations of an ECMA part: extensions.
        for extension in (
            "http://schemas.microsoft.com/office/drawing/2010/main",
            "http://schemas.microsoft.com/office/drawing/2016/SVG/main",
        ):
            assert ns_policy.classify_namespace(extension) == ns_policy.MS_EXTENSION
        assert ns_policy.classify_namespace(
            "http://schemas.microsoft.com/office/word/2010/wordml"
        ) == ns_policy.MS_EXTENSION
        assert ns_policy.classify_namespace(FOREIGN) == ns_policy.FOREIGN

    def test_ooxml_survives_both_settings(self):
        for namespace in sorted(ns_policy.OOXML_NAMESPACES):
            assert not ns_policy.should_remove_namespace(
                namespace, remove_foreign=True, remove_ms=True
            ), namespace

    def test_ms_extension_semantics_are_unchanged(self):
        w14 = "http://schemas.microsoft.com/office/word/2010/wordml"
        assert ns_policy.should_remove_namespace(w14, remove_foreign=False, remove_ms=True)
        assert not ns_policy.should_remove_namespace(w14, remove_foreign=True, remove_ms=False)

    def test_a_foreign_vocabulary_is_still_removed(self):
        assert ns_policy.should_remove_namespace(
            FOREIGN, remove_foreign=True, remove_ms=False
        )
        assert not ns_policy.should_remove_namespace(
            FOREIGN, remove_foreign=False, remove_ms=False
        )


@pytest.mark.parametrize("preset", ["balanced", "maximum"])
class TestScrubKeepsDocumentContent:
    def test_every_construct_survives(self, rich_docx, tmp_path, preset):
        before = _names_in(rich_docx)
        for _label, fingerprint in SURVIVORS:
            assert fingerprint in before, _label

        scrubbed = _scrub(rich_docx, tmp_path, preset)
        after = _names_in(scrubbed)
        missing = [label for label, fingerprint in SURVIVORS if fingerprint not in after]
        assert not missing, f"{preset} scrub destroyed: {missing}"

    def test_the_chart_part_survives_intact(self, rich_docx, tmp_path, preset):
        scrubbed = _scrub(rich_docx, tmp_path, preset)
        with zipfile.ZipFile(scrubbed) as z:
            assert "word/charts/chart1.xml" in z.namelist()
            chart = z.read("word/charts/chart1.xml").decode("utf-8")
        assert f"{{{C}}}chartSpace" in _names_in(scrubbed, "word/charts/chart1.xml")
        assert "barChart" in chart

    def test_the_smartart_drawing_cache_survives(self, rich_docx, tmp_path, preset):
        """``dsp:`` is the whole body of ``word/diagrams/drawing*.xml``.

        It was classed as a Microsoft *extension*, so
        ``clean_microsoft_extension_xml`` -- on by default and under
        ``maximum`` -- emptied the part to ``<dsp:drawing/>`` and deleted
        the visible SmartArt from shipped output. Same failure family as
        the ``cx:`` chart-part defect.
        """
        scrubbed = _scrub(rich_docx, tmp_path, preset)
        with zipfile.ZipFile(scrubbed) as z:
            assert "word/diagrams/drawing1.xml" in z.namelist()
            drawing = z.read("word/diagrams/drawing1.xml").decode("utf-8")
            data = z.read("word/diagrams/data1.xml").decode("utf-8")
        names = _names_in(scrubbed, "word/diagrams/drawing1.xml")
        assert f"{{{DSP}}}sp" in names
        assert f"{{{A}}}t" in names
        assert SMARTART_TEXT in drawing
        assert SMARTART_TEXT in data

    def test_the_output_validates(self, rich_docx, tmp_path, preset):
        scrubbed = _scrub(rich_docx, tmp_path, preset)
        result = validate_package(str(scrubbed))
        assert result.ok, [
            (issue.code, issue.part, issue.detail) for issue in result.errors
        ]

    def test_the_foreign_fingerprint_is_still_removed(self, rich_docx, tmp_path, preset):
        assert f"{{{FOREIGN}}}beacon" in _names_in(rich_docx)
        scrubbed = _scrub(rich_docx, tmp_path, preset)
        assert f"{{{FOREIGN}}}beacon" not in _names_in(scrubbed)
        assert "jane@example.com" not in _document_of(scrubbed)


def test_the_reported_namespaces_match_what_is_scrubbed():
    """The story probe's inventory and the scrub must use one list.

    They were separate hand-maintained sets; a namespace in one and not the
    other is a report that lies about what the scrub will do.
    """
    from marcut.docx_pkg import zip_postprocess
    from marcut.docx_pkg.probes import story

    assert story._KNOWN_NAMESPACES is zip_postprocess.KNOWN_NAMESPACES
    assert story._MS_NAMESPACE_PREFIXES is zip_postprocess.KNOWN_NAMESPACE_PREFIXES


def test_the_bug_is_real_on_the_frozen_pre_fix_predicate():
    """Witness: the shipped predicate really did destroy all four.

    ``tests/legacy/zip_postprocess_pre_p1.py`` is the frozen copy of the
    implementation that shipped. Running its ``_strip_nonstandard_elements``
    over the same document removes every construct this module pins, which
    is what makes this a fix rather than a tidy-up.
    """
    from lxml import etree

    from tests.legacy import zip_postprocess_pre_p1 as OLD

    root = etree.fromstring(_DOCUMENT.encode("utf-8"))
    OLD._strip_nonstandard_elements(root, remove_unknown=True, remove_ms=True)
    names = set()
    for element in root.iter():
        if isinstance(element.tag, str):
            names.add(element.tag)
        names.update(element.attrib)
    destroyed = [label for label, fingerprint in SURVIVORS if fingerprint not in names]
    assert destroyed == [label for label, _ in SURVIVORS], (
        "the pre-fix predicate must destroy every construct this module pins"
    )
