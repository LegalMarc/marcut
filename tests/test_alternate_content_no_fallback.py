"""``mc:Fallback`` is optional, and a ``mc:Choice``-only block is not spare copy.

Word always pairs a DrawingML text box (``wps:``) with a Part 4 VML
``mc:Fallback`` carrying the same text, and the scrub relied on that: it
promoted the fallback and deleted everything else, and it classified
``wps:``/``wpg:``/``wpc:`` as a removable Microsoft extension on the same
assumption. ECMA-376 Part 3 does not require a fallback, and several
non-Word producers emit the ``mc:Choice`` alone -- so both rules deleted
the only copy of a text box's visible text, under the dataclass defaults
and under the ``maximum`` preset alike.
"""
from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

import pytest

from marcut.docx_pkg.settings import MetadataCleaningSettings
from marcut.docx_pkg.zip_postprocess import rewrite_docx_zip

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
WPS = "http://schemas.microsoft.com/office/word/2010/wordprocessingShape"
V = "urn:schemas-microsoft-com:vml"

CHOICE_TEXT = "Prepared by Priya Raghavan"
FALLBACK_TEXT = "Fallback copy of the same note"

_CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-'
    'officedocument.wordprocessingml.document.main+xml"/></Types>'
)

_ROOT_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
    'relationships/officeDocument" Target="word/document.xml"/></Relationships>'
)

_DOC_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"/>'
)

_CHOICE = (
    f'<mc:Choice Requires="wps">'
    f'<w:r><w:drawing><wps:wsp><wps:txbx><w:txbxContent><w:p><w:r><w:t>'
    f"{CHOICE_TEXT}"
    "</w:t></w:r></w:p></w:txbxContent></wps:txbx></wps:wsp></w:drawing></w:r>"
    "</mc:Choice>"
)

_FALLBACK = (
    "<mc:Fallback>"
    f'<w:r><w:pict><v:shape><v:textbox><w:txbxContent><w:p><w:r><w:t>'
    f"{FALLBACK_TEXT}"
    "</w:t></w:r></w:p></w:txbxContent></v:textbox></v:shape></w:pict></w:r>"
    "</mc:Fallback>"
)


def _document(*branches: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{W}" xmlns:mc="{MC}" xmlns:wps="{WPS}" xmlns:v="{V}">'
        "<w:body><w:p><mc:AlternateContent>"
        + "".join(branches)
        + "</mc:AlternateContent></w:p></w:body></w:document>"
    )


def _build(path: Path, document_xml: str) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _CONTENT_TYPES)
        z.writestr("_rels/.rels", _ROOT_RELS)
        z.writestr("word/_rels/document.xml.rels", _DOC_RELS)
        z.writestr("word/document.xml", document_xml)
    return path


def _scrub(path: Path, tmp_path: Path, settings: MetadataCleaningSettings):
    destination = tmp_path / "scrubbed.docx"
    shutil.copy(path, destination)
    warnings: list = []
    rewrite_docx_zip(str(destination), settings, warnings=warnings)
    with zipfile.ZipFile(destination) as z:
        return z.read("word/document.xml").decode("utf-8"), warnings


def _settings(preset: str) -> MetadataCleaningSettings:
    settings = (
        MetadataCleaningSettings()
        if preset == "default"
        else MetadataCleaningSettings.from_preset(preset)
    )
    # Not the subject here, and either would delete the paragraph wholesale
    # for unrelated reasons.
    settings.clean_headers_footers = False
    settings.clean_orphaned_parts = False
    return settings


@pytest.mark.parametrize("preset", ["default", "maximum"])
def test_a_choice_without_a_fallback_keeps_its_text(tmp_path, preset):
    source = _build(tmp_path / "in.docx", _document(_CHOICE))
    settings = _settings(preset)
    assert settings.clean_alternate_content
    assert settings.clean_microsoft_extension_xml

    document, warnings = _scrub(source, tmp_path, settings)

    assert CHOICE_TEXT in document
    assert "AlternateContent" not in document
    assert "txbxContent" in document
    codes = [w.get("code") for w in warnings]
    assert "ALTERNATE_CONTENT_NO_FALLBACK" in codes
    detail = next(
        w for w in warnings if w.get("code") == "ALTERNATE_CONTENT_NO_FALLBACK"
    )
    assert "word/document.xml" in detail.get("details", "")


@pytest.mark.parametrize("preset", ["default", "maximum"])
def test_a_fallback_still_wins_and_warns_about_nothing(tmp_path, preset):
    source = _build(tmp_path / "in.docx", _document(_CHOICE, _FALLBACK))

    document, warnings = _scrub(source, tmp_path, _settings(preset))

    assert FALLBACK_TEXT in document
    assert CHOICE_TEXT not in document
    assert "AlternateContent" not in document
    assert [w for w in warnings if w.get("code") == "ALTERNATE_CONTENT_NO_FALLBACK"] == []


@pytest.mark.parametrize("preset", ["default", "maximum"])
def test_the_extension_scrub_alone_no_longer_deletes_the_shape(tmp_path, preset):
    """``clean_alternate_content`` off, ``clean_microsoft_extension_xml`` on.

    This is the second half of the same loss: even with the container
    left in place, ``wps:`` used to be pruned as a Microsoft extension.
    """
    source = _build(tmp_path / "in.docx", _document(_CHOICE))
    settings = _settings(preset)
    settings.clean_alternate_content = False

    document, _warnings = _scrub(source, tmp_path, settings)

    assert CHOICE_TEXT in document
    assert "wsp" in document
