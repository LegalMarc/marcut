"""``probes/story.py``'s P5 surfaces: bookmarks, fields, permissions, ids,
drawing names, paste provenance and altChunks (plan P5).

Every test builds a real package, runs the probe's ``inspect``, then runs
the full ``rewrite_docx_zip`` stream with the setting on and with it off,
and re-inspects the output -- the on/off pair is what proves a setting
actually governs its surface rather than the probe merely reporting it.
"""

from __future__ import annotations

import zipfile
from typing import Dict, Optional

import pytest
from docx import Document
from lxml import etree

from marcut.docx_pkg.opc.package import OpcPackage
from marcut.docx_pkg.opc.validate import validate_package
from marcut.docx_pkg.probes.base import InspectContext
from marcut.docx_pkg.probes.story import (
    AutomaticBookmarksProbe,
    UserBookmarksProbe,
    is_auto_bookmark,
    is_story_entry,
)
from marcut.docx_pkg.settings import MetadataCleaningSettings
from marcut.docx_pkg.xml_utils import _safe_fromstring
from marcut.docx_pkg.zip_postprocess import rewrite_docx_zip

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

NSDECL = (
    f'xmlns:w="{W}" xmlns:r="{R}" '
    'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" '
    'xmlns:w15="http://schemas.microsoft.com/office/word/2012/wordml" '
    'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture" '
    'xmlns:v="urn:schemas-microsoft-com:vml" '
    'xmlns:o="urn:schemas-microsoft-com:office:office" '
    'xmlns:wp15="http://schemas.microsoft.com/office/word/2012/wordprocessingDrawing" '
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"'
)


def _fragment(body_xml: str):
    return _safe_fromstring(
        f'<w:wrapper {NSDECL}>{body_xml}</w:wrapper>'.encode("utf-8")
    )


def build_docx(
    path: str,
    body_xml: str = "",
    *,
    extra_entries: Optional[Dict[str, bytes]] = None,
    replace_entries: Optional[Dict[str, bytes]] = None,
) -> str:
    """A real, valid package whose body carries ``body_xml``."""
    document = Document()
    document.add_paragraph("Ordinary body text.")
    document.save(path)

    with zipfile.ZipFile(path) as zin:
        entries = {item.filename: zin.read(item.filename) for item in zin.infolist()}

    root = _safe_fromstring(entries["word/document.xml"])
    body = root.find(f"{{{W}}}body")
    if body_xml:
        for child in list(_fragment(body_xml)):
            body.append(child)
    entries["word/document.xml"] = etree.tostring(
        root, encoding="UTF-8", xml_declaration=True
    )
    entries.update(replace_entries or {})
    entries.update(extra_entries or {})

    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for name, data in entries.items():
            zout.writestr(zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0)), data)
    return path


def inspect_with(probe, path: str, settings: Optional[MetadataCleaningSettings] = None):
    ctx = InspectContext(settings=settings or MetadataCleaningSettings())
    with OpcPackage.open(path) as pkg:
        return probe.inspect(pkg, ctx), ctx


def scrub(path: str, **overrides) -> list:
    """Run the real stream phase with ``overrides`` applied; returns actions."""
    return scrub_verbose(path, **overrides)[0]


def scrub_verbose(path: str, **overrides):
    """As :func:`scrub`, but returns ``(actions, warnings)``."""
    settings = MetadataCleaningSettings.from_preset("none")
    for name, value in overrides.items():
        setattr(settings, name, value)
    actions: list = []
    warnings: list = []
    rewrite_docx_zip(path, settings, actions=actions, warnings=warnings)
    return actions, warnings


def entry(path: str, name: str) -> bytes:
    with zipfile.ZipFile(path) as zf:
        return zf.read(name)


def document_root(path: str):
    return _safe_fromstring(entry(path, "word/document.xml"))


# -- bookmarks ------------------------------------------------------------

BOOKMARKS_BODY = """
<w:p>
  <w:bookmarkStart w:id="1" w:name="_GoBack"/><w:bookmarkEnd w:id="1"/>
  <w:bookmarkStart w:id="2" w:name="_Hlk12345"/><w:bookmarkEnd w:id="2"/>
  <w:bookmarkStart w:id="3" w:name="_Toc111"/><w:bookmarkEnd w:id="3"/>
  <w:bookmarkStart w:id="4" w:name="_Toc222"/><w:bookmarkEnd w:id="4"/>
  <w:bookmarkStart w:id="5" w:name="Smith_Matter_2024"/><w:bookmarkEnd w:id="5"/>
</w:p>
<w:p>
  <w:hyperlink w:anchor="_Toc111"><w:r><w:t>Chapter one</w:t></w:r></w:hyperlink>
</w:p>
"""


@pytest.fixture()
def bookmarks_docx(tmp_path) -> str:
    return build_docx(str(tmp_path / "bookmarks.docx"), BOOKMARKS_BODY)


def _bookmark_names(path: str) -> set:
    return {
        el.get(f"{{{W}}}name")
        for el in document_root(path).iter(f"{{{W}}}bookmarkStart")
    }


class TestBookmarks:
    def test_auto_classification(self):
        assert is_auto_bookmark("_GoBack")
        assert is_auto_bookmark("_Hlk9")
        assert is_auto_bookmark("_Toc1")
        assert not is_auto_bookmark("Smith_Matter_2024")
        assert not is_auto_bookmark("_MyOwnBookmark")

    def test_story_entry_names(self):
        assert is_story_entry("word/document.xml")
        assert is_story_entry("word/header2.xml")
        assert is_story_entry("word/glossary/document.xml")
        assert not is_story_entry("word/settings.xml")
        assert not is_story_entry("word/media/image1.png")

    def test_inspect_finds_every_automatic_bookmark(self, bookmarks_docx):
        findings, _ctx = inspect_with(AutomaticBookmarksProbe(), bookmarks_docx)
        assert len(findings) == 1
        assert set(findings[0].before) == {"_GoBack", "_Hlk12345", "_Toc111", "_Toc222"}
        assert "_Toc111" in findings[0].evidence[0]

    def test_inspect_reports_user_bookmarks_separately(self, bookmarks_docx):
        findings, _ctx = inspect_with(UserBookmarksProbe(), bookmarks_docx)
        assert [f.before for f in findings] == [["Smith_Matter_2024"]]

    def test_setting_on_removes_unreferenced_automatic_bookmarks(self, bookmarks_docx):
        scrub(bookmarks_docx, clean_bookmarks_auto=True)
        names = _bookmark_names(bookmarks_docx)
        assert names == {"_Toc111", "Smith_Matter_2024"}
        # Ends are removed with their starts, or the package is unbalanced.
        ends = {
            el.get(f"{{{W}}}id")
            for el in document_root(bookmarks_docx).iter(f"{{{W}}}bookmarkEnd")
        }
        assert ends == {"3", "5"}
        findings, _ctx = inspect_with(AutomaticBookmarksProbe(), bookmarks_docx)
        assert [f.before for f in findings] == [["_Toc111"]]

    def test_setting_off_preserves_everything(self, bookmarks_docx):
        scrub(bookmarks_docx, clean_bookmarks_auto=False)
        assert _bookmark_names(bookmarks_docx) == {
            "_GoBack", "_Hlk12345", "_Toc111", "_Toc222", "Smith_Matter_2024",
        }

    def test_reference_from_another_story_part_protects_a_toc(self, tmp_path):
        header = (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:hdr {NSDECL}><w:p><w:fldSimple w:instr=" PAGEREF _Toc222 \\h ">'
            f'<w:r><w:t>7</w:t></w:r></w:fldSimple></w:p></w:hdr>'
        ).encode("utf-8")
        path = build_docx(
            str(tmp_path / "cross_part.docx"),
            BOOKMARKS_BODY,
            extra_entries={"word/header9.xml": header},
        )
        scrub(path, clean_bookmarks_auto=True)
        assert _bookmark_names(path) == {"_Toc111", "_Toc222", "Smith_Matter_2024"}

    def test_retained_toc_emits_a_warning_and_an_action(self, bookmarks_docx):
        actions, warnings = scrub_verbose(bookmarks_docx, clean_bookmarks_auto=True)
        assert any(a.probe_id == "story.bookmarks_auto" for a in actions)
        retained = [w for w in warnings if w["code"] == "BOOKMARK_REFERENCED_TOC_RETAINED"]
        assert retained and "_Toc111" in retained[0]["details"]

    def test_output_package_stays_valid(self, bookmarks_docx):
        scrub(bookmarks_docx, clean_bookmarks_auto=True)
        result = validate_package(bookmarks_docx)
        assert not result.errors, result.as_inventory_dict()
