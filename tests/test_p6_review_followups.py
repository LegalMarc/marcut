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

from marcut.docx_pkg.settings import MetadataCleaningSettings
from marcut.docx_pkg.zip_postprocess import rewrite_docx_zip
from tests.docx_io_golden import fixtures as fx
from tests.test_p6_package_defects import _patch_zip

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
