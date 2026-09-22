"""``probes/story.py``'s P5 surfaces: bookmarks, fields, permissions, ids,
drawing names, paste provenance and altChunks (plan P5).

Every test builds a real package, runs the probe's ``inspect``, then runs
the full ``rewrite_docx_zip`` stream with the setting on and with it off,
and re-inspects the output -- the on/off pair is what proves a setting
actually governs its surface rather than the probe merely reporting it.
"""

from __future__ import annotations

import zipfile
from pathlib import Path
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


def scrub_preset(path: str, preset: str, **overrides) -> list:
    """Run the real stream phase under a shipped preset."""
    settings = MetadataCleaningSettings.from_preset(preset)
    for name, value in overrides.items():
        setattr(settings, name, value)
    actions: list = []
    rewrite_docx_zip(path, settings, actions=actions)
    return actions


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


class TestBookmarkReferencesFromRemovedParts:
    """A reference from a part this scrub deletes is not a reference.

    Counting it kept the _Toc bookmark and warned that it had been
    retained because something still pointed at it -- naming a header
    that is not in the output."""

    def _docx(self, tmp_path) -> str:
        header = (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:hdr {NSDECL}><w:p><w:fldSimple w:instr=" PAGEREF _Toc222 \h ">'
            f"<w:r><w:t>7</w:t></w:r></w:fldSimple></w:p></w:hdr>"
        ).encode("utf-8")
        return build_docx(
            str(tmp_path / "removed_header.docx"),
            BOOKMARKS_BODY,
            extra_entries={"word/header9.xml": header},
        )

    def test_the_bookmark_goes_with_the_header(self, tmp_path):
        path = self._docx(tmp_path)
        _actions, warnings = scrub_verbose(
            path, clean_bookmarks_auto=True, clean_headers_footers=True
        )
        assert "_Toc222" not in _bookmark_names(path)
        retained = [
            w for w in warnings if w["code"] == "BOOKMARK_REFERENCED_TOC_RETAINED"
        ]
        assert not [w for w in retained if "_Toc222" in w.get("details", "")]

    def test_the_header_reference_still_counts_when_the_header_stays(self, tmp_path):
        path = self._docx(tmp_path)
        scrub(path, clean_bookmarks_auto=True, clean_headers_footers=False)
        assert "_Toc222" in _bookmark_names(path)


class TestBookmarkReferencesInInstructions:
    """A HYPERLINK names its bookmark through ``\\l`` and nothing else.

    Reading the first non-switch token took the tooltip or the URL and
    stopped, so the anchor after it was never seen -- and a referenced
    _Toc bookmark was deleted as unreferenced."""

    @pytest.mark.parametrize("instruction,expected", [
        (' HYPERLINK \\o "tip" \\l "_Toc6" ', {"_Toc6"}),
        (' HYPERLINK "https://h/d.docx" \\l "_Toc4" ', {"_Toc4"}),
        (' HYPERLINK \\t "_blank" \\l "_Toc7" ', {"_Toc7"}),
        (' HYPERLINK "https://h/d.docx" ', set()),
        (" REF _Toc1 \\h ", {"_Toc1"}),
        (" PAGEREF _Toc2 ", {"_Toc2"}),
        (" NOTEREF _Ref3 \\f \\h ", {"_Ref3"}),
    ])
    def test_only_the_anchor_is_read_as_a_bookmark(self, instruction, expected):
        from marcut.docx_pkg.probes.story import _bookmarks_in_instruction

        assert _bookmarks_in_instruction(instruction) == expected

    def test_a_hyperlink_anchor_protects_its_toc_bookmark(self, tmp_path):
        body = (
            '<w:p><w:bookmarkStart w:id="40" w:name="_Toc6"/>'
            '<w:bookmarkEnd w:id="40"/></w:p>'
            "<w:p><w:fldSimple w:instr=' HYPERLINK \\o &quot;tip&quot; "
            "\\l &quot;_Toc6&quot; '><w:r><w:t>1. Background</w:t></w:r>"
            "</w:fldSimple></w:p>"
        )
        path = build_docx(str(tmp_path / "hyperlink_anchor.docx"), body)
        scrub(path, clean_bookmarks_auto=True)
        assert _bookmark_names(path) == {"_Toc6"}


# -- field codes ----------------------------------------------------------

def _complex_field(instruction_runs, cache: str = "", separate: bool = True) -> str:
    runs = ['<w:r><w:fldChar w:fldCharType="begin"/></w:r>']
    runs += [f"<w:r><w:instrText>{chunk}</w:instrText></w:r>" for chunk in instruction_runs]
    if separate:
        runs.append('<w:r><w:fldChar w:fldCharType="separate"/></w:r>')
        if cache:
            runs.append(f"<w:r><w:rPr><w:b/></w:rPr><w:t>{cache}</w:t></w:r>")
    runs.append('<w:r><w:fldChar w:fldCharType="end"/></w:r>')
    return "".join(runs)


FIELDS_BODY = (
    "<w:p>"
    + _complex_field([" FILEN", "AME \\p "], "C:\\Users\\jane\\matter.docx")
    + "</w:p>"
    "<w:p>" + _complex_field([" AUTHOR "], "Jane Partner") + "</w:p>"
    '<w:p><w:fldSimple w:instr=" DOCPROPERTY Status "><w:r><w:t>Final</w:t></w:r>'
    "</w:fldSimple></w:p>"
    "<w:p>"
    + _complex_field([' INCLUDETEXT "\\\\\\\\fileserver\\\\matters\\\\draft.docx" '], "")
    + "</w:p>"
    '<w:p><w:fldSimple w:instr=" SAVEDATE \\@ &quot;d MMMM yyyy&quot; ">'
    "<w:r><w:t>3 March 2024</w:t></w:r></w:fldSimple></w:p>"
    "<w:p>" + _complex_field([" NUMPAGES "], "42") + "</w:p>"
    "<w:p>" + _complex_field([" TOC \\o "], "Table of contents cache") + "</w:p>"
)


@pytest.fixture()
def fields_docx(tmp_path) -> str:
    return build_docx(str(tmp_path / "fields.docx"), FIELDS_BODY)


class TestFieldParser:
    def test_instruction_split_across_runs_is_rejoined(self, fields_docx):
        from marcut.docx_pkg.fields import iter_fields

        keywords = [f.keyword for f in iter_fields(document_root(fields_docx))]
        assert keywords.count("FILENAME") == 1
        assert set(keywords) >= {"AUTHOR", "DOCPROPERTY", "INCLUDETEXT", "SAVEDATE", "TOC"}

    def test_nested_fields_are_both_found_inner_first(self):
        from marcut.docx_pkg.fields import iter_fields

        inner = _complex_field([" PAGE "], "3")
        outer = (
            '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
            "<w:r><w:instrText> IF </w:instrText></w:r>" + inner
            + '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
            "<w:r><w:t>x</w:t></w:r>"
            '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
        )
        found = iter_fields(_fragment(f"<w:p>{outer}</w:p>"))
        assert [f.keyword for f in found] == ["PAGE", "IF"]
        assert [f.depth for f in found] == [1, 0]

    def test_field_spanning_paragraphs_is_one_field(self):
        from marcut.docx_pkg.fields import iter_fields

        body = (
            '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
            "<w:r><w:instrText> AUTHOR </w:instrText></w:r></w:p>"
            '<w:p><w:r><w:fldChar w:fldCharType="separate"/></w:r>'
            "<w:r><w:t>Jane</w:t></w:r>"
            '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
        )
        found = iter_fields(_fragment(body))
        assert [(f.keyword, f.cached_text) for f in found] == [("AUTHOR", "Jane")]

    def test_missing_separate_means_no_cache(self):
        from marcut.docx_pkg.fields import iter_fields

        found = iter_fields(_fragment(
            f"<w:p>{_complex_field([' AUTHOR '], separate=False)}</w:p>"
        ))
        assert [(f.keyword, f.cached_text, f.has_separate) for f in found] == [
            ("AUTHOR", "", False)
        ]

    def test_unterminated_field_yields_nothing(self):
        from marcut.docx_pkg.fields import iter_fields

        body = (
            '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
            "<w:r><w:instrText> AUTHOR </w:instrText></w:r></w:p>"
        )
        assert iter_fields(_fragment(body)) == []

    def test_depth_limit_does_not_close_the_outer_fields(self):
        """A 40-deep nest exceeds MAX_FIELD_DEPTH by 8. The ends of the
        untracked inner fields used to pop the outer ones, so every
        enclosing field's extent stopped early."""
        from marcut.docx_pkg.fields import MAX_FIELD_DEPTH, iter_fields

        depth = 40
        assert depth > MAX_FIELD_DEPTH
        body = "<w:p>"
        for _ in range(depth):
            body += '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
            body += "<w:r><w:instrText> PAGE </w:instrText></w:r>"
        for _ in range(depth):
            body += '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
        body += "</w:p>"
        root = _fragment(body)
        total_runs = len(list(root.iter(f"{{{W}}}r")))
        found = iter_fields(root)

        assert len(found) == MAX_FIELD_DEPTH
        assert [f.depth for f in found] == list(range(MAX_FIELD_DEPTH - 1, -1, -1))
        # The outermost field spans the whole paragraph, and each field
        # encloses the next: extents are still nested, not truncated.
        assert len(found[-1].runs) == total_runs
        lengths = [len(f.runs) for f in found]
        assert lengths == sorted(lengths)
        assert all(f.keyword == "PAGE" for f in found)

    def test_quoted_arguments_survive_tokenizing(self):
        from marcut.docx_pkg.fields import iter_fields

        found = iter_fields(_fragment(
            '<w:p><w:fldSimple w:instr=" INCLUDETEXT &quot;\\\\host\\a b\\x.docx&quot; \\* MERGEFORMAT">'
            "<w:r><w:t/></w:r></w:fldSimple></w:p>"
        ))
        assert found[0].arguments == ["\\\\host\\a b\\x.docx"]

    def test_a_flag_switch_does_not_swallow_the_next_token(self):
        """``index += 2`` for every switch ate the token after a flag."""
        from marcut.docx_pkg.fields import iter_fields

        found = iter_fields(_fragment(
            '<w:p><w:fldSimple w:instr=" FILENAME \\p \\* MERGEFORMAT">'
            "<w:r><w:t/></w:r></w:fldSimple></w:p>"
        ))
        assert found[0].arguments == []

    def test_a_path_after_a_flag_switch_is_still_an_argument(self):
        from marcut.docx_pkg.fields import iter_fields

        found = iter_fields(_fragment(
            '<w:p><w:fldSimple w:instr=" INCLUDEPICTURE \\p '
            '&quot;C:\\pics\\a.png&quot;">'
            "<w:r><w:t/></w:r></w:fldSimple></w:p>"
        ))
        # \\p is a flag, so the path after it is the field's own argument --
        # and the path is the whole point of reading this field.
        assert found[0].arguments == ["C:\\pics\\a.png"]

    def test_merge_format_is_never_reported_as_a_location(self, tmp_path):
        from marcut.docx_pkg.probes.story import IdentityFieldsProbe

        path = build_docx(
            str(tmp_path / "switch_args.docx"),
            '<w:p><w:fldSimple w:instr=" INCLUDEPICTURE '
            '&quot;C:\\pics\\a.png&quot; \\p \\* MERGEFORMAT">'
            "<w:r><w:t/></w:r></w:fldSimple></w:p>",
        )
        findings, _ctx = inspect_with(IdentityFieldsProbe(), path)
        assert findings[0].location_values == ["C:\\pics\\a.png"]


DELETED_FIELD_BODY = (
    "<w:p><w:del w:id=\"90\" w:author=\"Jane Partner\" w:date=\"2024-03-03T00:00:00Z\">"
    '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
    "<w:r><w:delInstrText xml:space=\"preserve\"> AUTHOR </w:delInstrText></w:r>"
    '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
    "<w:r><w:delText>Jane Partner</w:delText></w:r>"
    '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
    "</w:del></w:p>"
)


@pytest.fixture()
def deleted_field_docx(tmp_path) -> str:
    return build_docx(str(tmp_path / "deleted_field.docx"), DELETED_FIELD_BODY)


class TestFieldsInsideTrackedDeletions:
    """A field inside a w:del carries its instruction in w:delInstrText.

    Reading only w:instrText left it with an empty instruction and no
    keyword, so no probe matched it and the cached identity shipped in
    every preset that retains track changes."""

    def test_the_parser_sees_the_keyword(self, deleted_field_docx):
        from marcut.docx_pkg.fields import iter_fields

        found = iter_fields(document_root(deleted_field_docx))
        assert [(f.keyword, f.cached_text) for f in found] == [
            ("AUTHOR", "Jane Partner")
        ]

    def test_balanced_removes_the_cached_identity(self, deleted_field_docx):
        # balanced keeps track changes, so the deletion itself survives.
        scrub_preset(deleted_field_docx, "balanced")
        root = document_root(deleted_field_docx)
        assert list(root.iter(f"{{{W}}}del"))
        deleted_text = "".join(
            t.text or "" for t in root.iter(f"{{{W}}}delText")
        )
        assert "Jane Partner" not in deleted_text
        assert not list(root.iter(f"{{{W}}}delInstrText"))

    def test_the_replacement_run_stays_inside_the_deletion(self, deleted_field_docx):
        scrub_preset(deleted_field_docx, "balanced")
        deletion = next(document_root(deleted_field_docx).iter(f"{{{W}}}del"))
        # A run inside w:del may carry w:delText, never w:t.
        assert not list(deletion.iter(f"{{{W}}}t"))
        assert not validate_package(deleted_field_docx).errors

    def test_setting_off_preserves_the_field(self, deleted_field_docx):
        scrub_preset(deleted_field_docx, "balanced", clean_identity_fields=False)
        root = document_root(deleted_field_docx)
        assert list(root.iter(f"{{{W}}}delInstrText"))


MOVED_FIELD_BODY = (
    '<w:p><w:moveFrom w:id="91" w:author="Jane Partner" '
    'w:date="2024-03-03T00:00:00Z">'
    '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
    '<w:r><w:delInstrText xml:space="preserve"> AUTHOR </w:delInstrText></w:r>'
    '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
    "<w:r><w:delText>Jane Partner</w:delText></w:r>"
    '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
    "</w:moveFrom></w:p>"
)


@pytest.fixture()
def moved_field_docx(tmp_path) -> str:
    return build_docx(str(tmp_path / "moved_field.docx"), MOVED_FIELD_BODY)


class TestFieldsInsideTrackedMoves:
    """The source half of a tracked move is a deletion as far as run
    content goes: its runs carry w:delText, never w:t. The replacement
    run only tested for w:del, so scrubbing a field inside a w:moveFrom
    emitted w:t there and produced markup Word rejects (P5-NF2)."""

    def test_the_replacement_run_carries_delText(self, moved_field_docx):
        scrub_preset(moved_field_docx, "balanced")
        move = next(document_root(moved_field_docx).iter(f"{{{W}}}moveFrom"))
        assert not list(move.iter(f"{{{W}}}t"))
        assert list(move.iter(f"{{{W}}}r"))
        assert not validate_package(moved_field_docx).errors

    def test_the_cached_identity_is_gone(self, moved_field_docx):
        scrub_preset(moved_field_docx, "balanced")
        root = document_root(moved_field_docx)
        assert "Jane Partner" not in "".join(
            t.text or "" for t in root.iter(f"{{{W}}}delText")
        )


class TestIdentityFields:
    def test_inspect_lists_instruction_and_cache(self, fields_docx):
        from marcut.docx_pkg.probes.story import IdentityFieldsProbe

        findings, _ctx = inspect_with(IdentityFieldsProbe(), fields_docx)
        assert len(findings) == 1
        joined = " | ".join(findings[0].samples)
        assert "FILENAME \\p -> C:\\Users\\jane\\matter.docx" in joined
        assert "AUTHOR -> Jane Partner" in joined
        assert ("person", "Jane Partner") in findings[0].identity_values
        assert any("fileserver" in loc for loc in findings[0].location_values)

    def test_setting_on_replaces_code_and_cache(self, fields_docx):
        scrub(fields_docx, clean_identity_fields=True)
        root = document_root(fields_docx)
        text = "".join(t.text or "" for t in root.iter(f"{{{W}}}t"))
        instructions = "".join(t.text or "" for t in root.iter(f"{{{W}}}instrText"))
        assert "FILENAME" not in instructions and "AUTHOR" not in instructions
        assert "INCLUDETEXT" not in instructions
        assert "C:\\Users\\jane\\matter.docx" not in text
        assert "Jane Partner" not in text
        # A benign cache survives as ordinary text.
        assert "Final" in text
        from marcut.docx_pkg.probes.story import IdentityFieldsProbe

        findings, _ctx = inspect_with(IdentityFieldsProbe(), fields_docx)
        assert findings == []

    def test_setting_off_preserves_the_fields(self, fields_docx):
        scrub(fields_docx, clean_identity_fields=False)
        instructions = "".join(
            t.text or "" for t in document_root(fields_docx).iter(f"{{{W}}}instrText")
        )
        assert "FILENAME" in instructions and "INCLUDETEXT" in instructions

    def test_output_package_stays_valid(self, fields_docx):
        scrub(fields_docx, clean_identity_fields=True, clean_field_caches=True)
        assert not validate_package(fields_docx).errors


class TestFieldCaches:
    def test_inspect_lists_cached_values(self, fields_docx):
        from marcut.docx_pkg.probes.story import FieldCachesProbe

        findings, _ctx = inspect_with(FieldCachesProbe(), fields_docx)
        joined = " | ".join(findings[0].samples)
        assert "SAVEDATE: 3 March 2024" in joined
        assert "NUMPAGES: 42" in joined

    def test_setting_on_empties_the_cache_and_marks_dirty(self, fields_docx):
        scrub(fields_docx, clean_field_caches=True)
        root = document_root(fields_docx)
        text = "".join(t.text or "" for t in root.iter(f"{{{W}}}t"))
        assert "3 March 2024" not in text and "42" not in text
        dirty = [
            el for el in root.iter()
            if el.get(f"{{{W}}}dirty") == "true"
        ]
        assert len(dirty) == 2
        # TOC is deliberately untouched.
        assert "Table of contents cache" in text

    def test_setting_off_preserves_the_cache(self, fields_docx):
        scrub(fields_docx, clean_field_caches=False)
        text = "".join(
            t.text or "" for t in document_root(fields_docx).iter(f"{{{W}}}t")
        )
        assert "3 March 2024" in text


#: ``(DOCPROPERTY argument, cached value)`` -- the five the review named,
#: plus HyperlinkBase, none of which may come back as plain text.
SENSITIVE_DOC_PROPERTY_CACHES = (
    ("Author", "Jane Partner"),
    ("LastAuthor", "Priya Raman"),
    ("Manager", "Dmitri Volkov"),
    ("Company", "Acme Holdings LLP"),
    ("LastSavedBy", "marc.mandel"),
    ("HyperlinkBase", "\\\\fileserver\\matters\\acme"),
)

#: Content properties: their cache is what the reader is meant to see.
CONTENT_DOC_PROPERTY_CACHES = (
    ("Title", "Acme Term Sheet"),
    ("Status", "Final"),
)

DOC_PROPERTY_BODY = "".join(
    f'<w:p><w:fldSimple w:instr=" DOCPROPERTY {name} \\* MERGEFORMAT ">'
    f"<w:r><w:t>{value}</w:t></w:r></w:fldSimple></w:p>"
    for name, value in SENSITIVE_DOC_PROPERTY_CACHES + CONTENT_DOC_PROPERTY_CACHES
) + (
    # FILENAME without \p is the document's own name, and TEMPLATE names the
    # .dotx it was built from: neither looks like a path.
    "<w:p>" + _complex_field([" FILENAME "], "Acme-terms-DRAFT-jp.docx") + "</w:p>"
    "<w:p>" + _complex_field([" TEMPLATE "], "AcmeFirmLetterhead.dotx") + "</w:p>"
)


@pytest.fixture()
def doc_property_docx(tmp_path) -> str:
    return build_docx(str(tmp_path / "docprops.docx"), DOC_PROPERTY_BODY)


class TestIdentityFieldCacheSensitivity:
    """Which cached field results may survive as plain text.

    The test used to be on the *value* alone, so ``DOCPROPERTY Author ->
    Jane Partner`` and ``FILENAME -> draft.docx`` were written back as
    ordinary text: the field code went and the secret stayed.
    """

    def _text(self, path: str) -> str:
        return "".join(
            t.text or "" for t in document_root(path).iter(f"{{{W}}}t")
        )

    def test_sensitive_doc_property_caches_never_come_back(self, doc_property_docx):
        scrub(doc_property_docx, clean_identity_fields=True)
        text = self._text(doc_property_docx)
        for _name, value in SENSITIVE_DOC_PROPERTY_CACHES:
            assert value not in text, _name

    def test_content_doc_property_caches_survive_as_text(self, doc_property_docx):
        scrub(doc_property_docx, clean_identity_fields=True)
        text = self._text(doc_property_docx)
        for _name, value in CONTENT_DOC_PROPERTY_CACHES:
            assert value in text, _name

    def test_filename_and_template_are_always_sensitive(self, doc_property_docx):
        scrub(doc_property_docx, clean_identity_fields=True)
        text = self._text(doc_property_docx)
        assert "Acme-terms-DRAFT-jp.docx" not in text
        assert "AcmeFirmLetterhead.dotx" not in text

    def test_setting_off_preserves_every_cache(self, doc_property_docx):
        scrub(doc_property_docx, clean_identity_fields=False)
        text = self._text(doc_property_docx)
        for _name, value in SENSITIVE_DOC_PROPERTY_CACHES:
            assert value in text

    def test_output_package_stays_valid(self, doc_property_docx):
        scrub(doc_property_docx, clean_identity_fields=True)
        assert not validate_package(doc_property_docx).errors


HYPERLINK_BODY = (
    '<w:p><w:hyperlink w:anchor="_Toc111" w:tooltip="\\\\\\\\host\\\\share\\\\notes.txt"'
    ' w:docLocation="section 4"><w:r><w:t>See notes</w:t></w:r></w:hyperlink></w:p>'
    "<w:p>"
    + _complex_field([' HYPERLINK "https://intranet.example/matter/9" \\l "_Toc111" '], "link")
    + "</w:p>"
)


@pytest.fixture()
def hyperlink_docx(tmp_path) -> str:
    return build_docx(str(tmp_path / "hyperlinks.docx"), HYPERLINK_BODY)


class TestHyperlinkInstructionRewrite:
    """``strip_hyperlink_target`` drops the address and keeps the rest.

    An unknown switch used to be re-emitted alone while its argument fell
    through to the address branch and was dropped -- a dangling switch,
    and a format string silently lost."""

    @pytest.mark.parametrize("instruction,expected", [
        (' HYPERLINK "https://h/d" \\l "_Toc1" \\* MERGEFORMAT ',
         ' HYPERLINK \\l "_Toc1" \\* MERGEFORMAT '),
        (' HYPERLINK "https://h" \\@ "d MMMM yyyy" ',
         ' HYPERLINK \\@ "d MMMM yyyy" '),
        # A flag keeps no argument, and the anchor after it still survives.
        (' HYPERLINK "https://h" \\n \\l "_T2" ', ' HYPERLINK \\n \\l "_T2" '),
        # Tooltip and target frame go with their arguments.
        (' HYPERLINK "https://h" \\o "tip" \\t "_blank" ', " HYPERLINK "),
        # Not a HYPERLINK: untouched.
        (" REF _Toc1 \\h ", " REF _Toc1 \\h "),
    ])
    def test_switch_and_argument_stay_together(self, instruction, expected):
        from marcut.docx_pkg.fields import strip_hyperlink_target

        assert strip_hyperlink_target(instruction) == expected

    def test_the_rewritten_instruction_reparses_the_same_way(self):
        from marcut.docx_pkg.fields import iter_fields, strip_hyperlink_target

        rewritten = strip_hyperlink_target(
            ' HYPERLINK "https://h/d" \\@ "d MMMM yyyy" \\l "_Toc1" '
        )
        found = iter_fields(_fragment(
            f'<w:p><w:fldSimple w:instr=\'{rewritten}\'>'
            "<w:r><w:t/></w:r></w:fldSimple></w:p>"
        ))
        assert found[0].arguments == []
        assert found[0].switches == ["\\@", "\\l"]


class TestHyperlinkTargets:
    def test_inspect_reports_tooltip_and_doc_location(self, hyperlink_docx):
        from marcut.docx_pkg.probes.story import HyperlinkTargetsProbe

        findings, _ctx = inspect_with(HyperlinkTargetsProbe(), hyperlink_docx)
        assert "docLocation=section 4" in findings[0].before[0]

    def test_setting_on_drops_tooltip_location_and_address_keeping_the_anchor(
        self, hyperlink_docx
    ):
        scrub(hyperlink_docx, clean_hyperlink_urls=True)
        root = document_root(hyperlink_docx)
        link = next(root.iter(f"{{{W}}}hyperlink"))
        assert link.get(f"{{{W}}}anchor") == "_Toc111"
        assert link.get(f"{{{W}}}tooltip") is None
        assert link.get(f"{{{W}}}docLocation") is None
        instructions = "".join(t.text or "" for t in root.iter(f"{{{W}}}instrText"))
        assert "intranet.example" not in instructions
        assert '\\l "_Toc111"' in instructions

    def test_setting_off_preserves_them(self, hyperlink_docx):
        scrub(hyperlink_docx, clean_hyperlink_urls=False)
        link = next(document_root(hyperlink_docx).iter(f"{{{W}}}hyperlink"))
        assert link.get(f"{{{W}}}tooltip")


# -- editor permissions and paragraph ids ---------------------------------

W14 = "http://schemas.microsoft.com/office/word/2010/wordml"
W15 = "http://schemas.microsoft.com/office/word/2012/wordml"
W16CID = "http://schemas.microsoft.com/office/word/2016/wordml/cid"

PERMS_BODY = (
    '<w:permStart w:id="10" w:ed="jane.partner@example.com"/>'
    '<w:p w14:paraId="1A2B3C4D" w14:textId="77777777">'
    "<w:r><w:t>Editable section.</w:t></w:r></w:p>"
    '<w:permEnd w:id="10"/>'
    '<w:p w14:paraId="5E6F7A8B"><w:r><w:t>Second paragraph.</w:t></w:r></w:p>'
)

COMMENTS_EXTENDED = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<w15:commentsEx xmlns:w15="{W15}" xmlns:w="{W}">'
    '<w15:commentEx w15:paraId="1A2B3C4D" w15:paraIdParent="5E6F7A8B" w15:done="0"/>'
    "</w15:commentsEx>"
).encode("utf-8")

COMMENTS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<w:comments xmlns:w="{W}"><w:comment w:id="1" w:author="Tester">'
    "<w:p><w:r><w:t>A comment.</w:t></w:r></w:p></w:comment></w:comments>"
).encode("utf-8")


COMMENTS_IDS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<w16cid:commentsIds xmlns:w16cid="{W16CID}">'
    '<w16cid:commentId w16cid:paraId="1A2B3C4D" w16cid:durableId="6F1A0C42"/>'
    "</w16cid:commentsIds>"
).encode("utf-8")


@pytest.fixture()
def perms_docx(tmp_path) -> str:
    return build_docx(
        str(tmp_path / "perms.docx"),
        PERMS_BODY,
        extra_entries={
            "word/commentsExtended.xml": COMMENTS_EXTENDED,
            "word/comments.xml": COMMENTS,
        },
    )


class TestEditorPermissions:
    def test_inspect_names_the_editor(self, perms_docx):
        from marcut.docx_pkg.probes.story import EditorPermissionsProbe

        findings, _ctx = inspect_with(EditorPermissionsProbe(), perms_docx)
        assert findings[0].before["editors"] == ["jane.partner@example.com"]
        assert findings[0].identity_values == [("person", "jane.partner@example.com")]

    def test_setting_on_reopens_the_range_to_everyone(self, perms_docx):
        scrub(perms_docx, clean_editor_permissions=True)
        perm = next(document_root(perms_docx).iter(f"{{{W}}}permStart"))
        assert perm.get(f"{{{W}}}ed") is None
        assert perm.get(f"{{{W}}}edGrp") == "everyone"
        from marcut.docx_pkg.probes.story import EditorPermissionsProbe

        findings, _ctx = inspect_with(EditorPermissionsProbe(), perms_docx)
        assert findings[0].before["editors"] == []

    def test_setting_off_preserves_the_editor(self, perms_docx):
        scrub(perms_docx, clean_editor_permissions=False)
        perm = next(document_root(perms_docx).iter(f"{{{W}}}permStart"))
        assert perm.get(f"{{{W}}}ed") == "jane.partner@example.com"


def _para_ids(path: str, name: str = "word/document.xml") -> list:
    root = _safe_fromstring(entry(path, name))
    return [
        el.get(f"{{{W14}}}paraId")
        for el in root.iter(f"{{{W}}}p")
        if el.get(f"{{{W14}}}paraId")
    ]


class TestParagraphIds:
    def test_inspect_lists_ids_in_both_parts(self, perms_docx):
        from marcut.docx_pkg.probes.story import ParagraphIdsProbe

        findings, _ctx = inspect_with(ParagraphIdsProbe(), perms_docx)
        parts = {f.part for f in findings}
        assert parts == {"word/document.xml", "word/commentsExtended.xml"}

    def test_comments_retained_renumbers_consistently(self, perms_docx):
        scrub(
            perms_docx,
            clean_para_ids=True,
            clean_review_comments_visible=False,
            clean_review_comments_hidden=False,
        )
        ids = _para_ids(perms_docx)
        assert "1A2B3C4D" not in ids and "5E6F7A8B" not in ids
        assert len(set(ids)) == len(ids)
        ext = _safe_fromstring(entry(perms_docx, "word/commentsExtended.xml"))
        comment_ex = next(ext.iter(f"{{{W15}}}commentEx"))
        # The join still points at the paragraph it always did.
        assert comment_ex.get(f"{{{W15}}}paraId") == ids[0]
        assert comment_ex.get(f"{{{W15}}}paraIdParent") == ids[1]

    def test_comments_removed_removes_the_ids(self, perms_docx):
        scrub(
            perms_docx,
            clean_para_ids=True,
            clean_review_comments_visible=True,
            clean_review_comments_hidden=True,
        )
        root = document_root(perms_docx)
        assert not _para_ids(perms_docx)
        assert not [el for el in root.iter() if el.get(f"{{{W14}}}textId")]
        with zipfile.ZipFile(perms_docx) as zf:
            assert "word/commentsExtended.xml" not in zf.namelist()

    def test_setting_off_preserves_the_ids(self, perms_docx):
        scrub(perms_docx, clean_para_ids=False)
        assert _para_ids(perms_docx) == ["1A2B3C4D", "5E6F7A8B"]

    def test_output_package_stays_valid(self, perms_docx):
        scrub(perms_docx, clean_para_ids=True, clean_editor_permissions=True)
        assert not validate_package(perms_docx).errors


@pytest.fixture()
def comments_family_docx(tmp_path) -> str:
    """The whole comments family: the join lives in three parts at once."""
    return build_docx(
        str(tmp_path / "comments_family.docx"),
        PERMS_BODY,
        extra_entries={
            "word/comments.xml": COMMENTS,
            "word/commentsExtended.xml": COMMENTS_EXTENDED,
            "word/commentsIds.xml": COMMENTS_IDS,
        },
    )


class TestCommentsIdsParagraphIds:
    """``commentsIds.xml`` joins by ``w16cid:paraId`` exactly as
    ``commentsExtended`` joins by ``w15:paraId``. Renumbering one and not
    the other half-rewrites the family and leaves the correlation id
    readable in the part that was skipped."""

    def _scrub_retaining_comments(self, path: str) -> None:
        scrub(
            path,
            clean_para_ids=True,
            clean_review_comments_visible=False,
            clean_review_comments_hidden=False,
        )

    def test_inspect_covers_comments_ids(self, comments_family_docx):
        from marcut.docx_pkg.probes.story import ParagraphIdsProbe

        findings, _ctx = inspect_with(ParagraphIdsProbe(), comments_family_docx)
        assert {f.part for f in findings} == {
            "word/document.xml", "word/commentsExtended.xml", "word/commentsIds.xml",
        }

    def test_all_three_parts_agree_after_renumbering(self, comments_family_docx):
        self._scrub_retaining_comments(comments_family_docx)
        ids = _para_ids(comments_family_docx)
        extended = _safe_fromstring(
            entry(comments_family_docx, "word/commentsExtended.xml")
        )
        comment_ex = next(extended.iter(f"{{{W15}}}commentEx"))
        comment_ids = _safe_fromstring(
            entry(comments_family_docx, "word/commentsIds.xml")
        )
        comment_id = next(comment_ids.iter(f"{{{W16CID}}}commentId"))
        assert comment_ex.get(f"{{{W15}}}paraId") == ids[0]
        assert comment_id.get(f"{{{W16CID}}}paraId") == ids[0]

    def test_the_original_id_survives_nowhere(self, comments_family_docx):
        self._scrub_retaining_comments(comments_family_docx)
        with zipfile.ZipFile(comments_family_docx) as zf:
            for name in zf.namelist():
                assert b"1A2B3C4D" not in zf.read(name), name

    def test_setting_off_leaves_comments_ids_alone(self, comments_family_docx):
        scrub(comments_family_docx, clean_para_ids=False)
        assert b"1A2B3C4D" in entry(comments_family_docx, "word/commentsIds.xml")


# -- original filenames, paste provenance, proofing marks -----------------

PIC_NS = "http://schemas.openxmlformats.org/drawingml/2006/picture"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
WP_NS = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
V_NS = "urn:schemas-microsoft-com:vml"
O_NS = "urn:schemas-microsoft-com:office:office"
WP15_NS = "http://schemas.microsoft.com/office/word/2012/wordprocessingDrawing"

DRAWING_BODY = (
    "<w:p><w:r><w:drawing><wp:inline>"
    '<wp:docPr id="1" name="Screenshot 2025-01-02 at 3.42 PM.png"'
    ' descr="a screenshot"/>'
    "<a:graphic><a:graphicData>"
    '<pic:pic><pic:nvPicPr><pic:cNvPr id="2" name="C:\\Users\\jane\\photo.jpg"/>'
    "</pic:nvPicPr>"
    '<pic:blipFill><a:blip r:link="rIdExternal"/></pic:blipFill></pic:pic>'
    "</a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>"
    '<w:p><w:r><w:pict><v:shape><v:imagedata o:title="client-logo-final-v3.png"/>'
    "</v:shape></w:pict></w:r></w:p>"
)


@pytest.fixture()
def drawings_docx(tmp_path) -> str:
    return build_docx(str(tmp_path / "drawings.docx"), DRAWING_BODY)


class TestOriginalFilenames:
    def test_inspect_flags_names_that_are_filenames(self, drawings_docx):
        from marcut.docx_pkg.probes.story import (
            OriginalFilenamesProbe,
            looks_like_a_filename,
        )

        assert looks_like_a_filename("Screenshot 2025-01-02 at 3.42 PM.png")
        assert looks_like_a_filename("C:\\Users\\jane\\photo.jpg")
        assert not looks_like_a_filename("Picture 3")
        findings, _ctx = inspect_with(OriginalFilenamesProbe(), drawings_docx)
        joined = " | ".join(findings[0].samples)
        assert "Screenshot 2025-01-02" in joined
        assert "title=client-logo-final-v3.png" in joined
        assert "link=rIdExternal" in joined
        assert findings[0].severity.value == "high"

    def test_setting_on_renames_and_unlinks(self, drawings_docx):
        scrub(drawings_docx, clean_original_filenames=True)
        root = document_root(drawings_docx)
        names = [el.get("name") for el in root.iter(f"{{{WP_NS}}}docPr")]
        names += [el.get("name") for el in root.iter(f"{{{PIC_NS}}}cNvPr")]
        assert sorted(names) == ["Picture 1", "Picture 2"]
        assert next(root.iter(f"{{{V_NS}}}imagedata")).get(f"{{{O_NS}}}title") is None
        assert next(root.iter(f"{{{A_NS}}}blip")).get(f"{{{R}}}link") is None

    def test_setting_off_preserves_the_names(self, drawings_docx):
        scrub(drawings_docx, clean_original_filenames=False)
        docpr = next(document_root(drawings_docx).iter(f"{{{WP_NS}}}docPr"))
        assert docpr.get("name").startswith("Screenshot")


class TestAltTextInTheStream:
    """P8-F3: ``story.alt_text`` scrubs in the stream now, not on the graph.

    Alt text is an attribute of a drawing, never indexed text, so the
    object-graph delegate bought nothing -- and a bare
    ``rewrite_docx_zip()`` (the CLI's scrub-only path never enters
    ``MetadataHardener``) left the alt text in place.
    """

    def _docpr(self, path: str):
        return next(document_root(path).iter(f"{{{WP_NS}}}docPr"))

    def test_setting_on_blanks_descr_and_title(self, drawings_docx):
        actions = scrub(drawings_docx, clean_alt_text=True)
        assert "story.alt_text" in {a.probe_id for a in actions}
        docpr = self._docpr(drawings_docx)
        # Blanked, not removed: Word writes the attribute on every drawing.
        assert docpr.get("descr") == ""

    def test_setting_off_preserves_the_alt_text(self, drawings_docx):
        scrub(drawings_docx, clean_alt_text=False)
        assert self._docpr(drawings_docx).get("descr") == "a screenshot"

    def test_a_header_is_scrubbed_too(self, tmp_path):
        header = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:hdr xmlns:w="{W}" xmlns:wp="{WP_NS}"><w:p><w:r><w:drawing>'
            '<wp:inline><wp:docPr id="9" name="Logo" descr="the client logo"/>'
            "</wp:inline></w:drawing></w:r></w:p></w:hdr>"
        ).encode("utf-8")
        path = build_docx(
            str(tmp_path / "header.docx"),
            extra_entries={"word/header9.xml": header},
        )
        scrub(path, clean_alt_text=True)
        root = _safe_fromstring(entry(path, "word/header9.xml"))
        assert next(root.iter(f"{{{WP_NS}}}docPr")).get("descr") == ""


LINKED_IMAGE_TARGET = "https://cdn.example/matters/acme/logo.png"

LINKED_IMAGE_BODY = (
    "<w:p><w:r><w:drawing><wp:inline>"
    '<wp:docPr id="1" name="logo.png"/>'
    "<a:graphic><a:graphicData>"
    '<pic:pic><pic:nvPicPr><pic:cNvPr id="2" name="logo.png"/></pic:nvPicPr>'
    '<pic:blipFill><a:blip r:link="rIdExternalImage"/></pic:blipFill></pic:pic>'
    "</a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>"
    # The same relationship, referenced a second way: VML keeps its link in
    # @r:id, which the blip pass never touches.
    '<w:p><w:r><w:pict><v:shape><v:imagedata r:id="rIdExternalImage"/>'
    "</v:shape></w:pict></w:r></w:p>"
)


def _with_external_image_rel(path: str) -> None:
    """Add the External image relationship the body above points at."""
    rels = _safe_fromstring(entry(path, "word/_rels/document.xml.rels"))
    rel_ns = "http://schemas.openxmlformats.org/package/2006/relationships"
    relationship = etree.SubElement(rels, f"{{{rel_ns}}}Relationship")
    relationship.set("Id", "rIdExternalImage")
    relationship.set(
        "Type",
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image",
    )
    relationship.set("Target", LINKED_IMAGE_TARGET)
    relationship.set("TargetMode", "External")
    updated = etree.tostring(rels, encoding="UTF-8", xml_declaration=True)
    with zipfile.ZipFile(path) as zin:
        entries = {i.filename: zin.read(i.filename) for i in zin.infolist()}
    entries["word/_rels/document.xml.rels"] = updated
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for name, data in entries.items():
            zout.writestr(zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0)), data)


@pytest.fixture()
def linked_image_docx(tmp_path) -> str:
    path = build_docx(str(tmp_path / "linked_image.docx"), LINKED_IMAGE_BODY)
    _with_external_image_rel(path)
    return path


def _relationship_ids(path: str) -> set:
    rels = _safe_fromstring(entry(path, "word/_rels/document.xml.rels"))
    return {rel.get("Id") for rel in rels}


class TestExternallyLinkedImages:
    """Dropping ``a:blip @r:link`` left the relationship -- and therefore
    the address -- in the package."""

    def test_the_fixture_really_carries_the_address(self, linked_image_docx):
        assert "rIdExternalImage" in _relationship_ids(linked_image_docx)
        assert LINKED_IMAGE_TARGET.encode() in entry(
            linked_image_docx, "word/_rels/document.xml.rels"
        )

    @pytest.mark.parametrize("preset_overrides", [
        {"clean_original_filenames": True},
        # The same under the maximum preset's neighbours, which also prune
        # unknown relationships and orphaned parts.
        {
            "clean_original_filenames": True,
            "clean_unknown_relationships": True,
            "clean_orphaned_parts": True,
        },
    ])
    def test_setting_on_removes_the_relationship_and_the_address(
        self, linked_image_docx, preset_overrides
    ):
        scrub(linked_image_docx, **preset_overrides)
        assert "rIdExternalImage" not in _relationship_ids(linked_image_docx)
        with zipfile.ZipFile(linked_image_docx) as zf:
            for name in zf.namelist():
                assert b"cdn.example" not in zf.read(name), name

    def test_no_dangling_reference_survives(self, linked_image_docx):
        scrub(linked_image_docx, clean_original_filenames=True)
        root = document_root(linked_image_docx)
        assert next(root.iter(f"{{{A_NS}}}blip")).get(f"{{{R}}}link") is None
        imagedata = next(root.iter(f"{{{V_NS}}}imagedata"))
        assert imagedata.get(f"{{{R}}}id") is None
        assert not validate_package(linked_image_docx).errors

    def test_setting_off_preserves_the_relationship(self, linked_image_docx):
        scrub(linked_image_docx, clean_original_filenames=False)
        assert "rIdExternalImage" in _relationship_ids(linked_image_docx)


PASTE_BODY = (
    # Word writes the wrapper's own property child; a real smart tag is
    # never the bare element this fixture used to carry.
    '<w:p><w:smartTag w:uri="urn:schemas-microsoft-com:office:smarttags" w:element="PersonName">'
    "<w:smartTagPr><w:attr w:name=\"ProductID\" w:val=\"acme-crm\"/></w:smartTagPr>"
    "<w:r><w:t>Jane Partner</w:t></w:r></w:smartTag></w:p>"
    '<w:p><w:customXml w:uri="urn:matter" w:element="MatterNumber">'
    "<w:customXmlPr><w:attr w:name=\"Matter\" w:val=\"2024-0199\"/></w:customXmlPr>"
    "<w:r><w:t>2024-0199</w:t></w:r></w:customXml></w:p>"
    "<w:sdt><w:sdtPr>"
    '<w:alias w:val="Client name"/><w:tag w:val="crm_client_4471"/><w:id w:val="123456"/>'
    "</w:sdtPr><w:sdtContent><w:p><w:r><w:t>Acme</w:t></w:r></w:p></w:sdtContent></w:sdt>"
    "<w:sdt><w:sdtPr>"
    '<w:alias w:val="Bound field"/><w:tag w:val="bound"/>'
    '<w:dataBinding w:xpath="/root/x"/>'
    "</w:sdtPr><w:sdtContent><w:p><w:r><w:t>Bound</w:t></w:r></w:p></w:sdtContent></w:sdt>"
    "<w:p><w:r><w:drawing><wp:inline>"
    '<wp15:webVideoPr embeddedHtml="&lt;iframe src=\'https://video.example/x\'&gt;"/>'
    "</wp:inline></w:drawing></w:r></w:p>"
    '<w:p><w:proofErr w:type="spellStart"/><w:r><w:t>Kowalczyk</w:t></w:r>'
    '<w:proofErr w:type="spellEnd"/><w:r><w:lastRenderedPageBreak/></w:r></w:p>'
)

WEB_SETTINGS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<w:webSettings xmlns:w="{W}"><w:divs><w:div w:id="1">'
    '<w:marLeft w:val="0"/></w:div></w:divs></w:webSettings>'
).encode("utf-8")


@pytest.fixture()
def paste_docx(tmp_path) -> str:
    return build_docx(
        str(tmp_path / "paste.docx"),
        PASTE_BODY,
        extra_entries={"word/webSettings.xml": WEB_SETTINGS},
    )


class TestPasteProvenance:
    def test_inspect_finds_every_shape(self, paste_docx):
        from marcut.docx_pkg.probes.story import PasteProvenanceProbe

        findings, _ctx = inspect_with(PasteProvenanceProbe(), paste_docx)
        by_part = {f.part: " | ".join(f.samples) for f in findings}
        assert "w:divs" in by_part["word/webSettings.xml"]
        body = by_part["word/document.xml"]
        assert "smartTag=PersonName" in body
        assert "customXml=MatterNumber" in body
        assert "tag=crm_client_4471" in body
        assert "webVideoPr" in body
        # The data-bound control is left out: clean_data_bindings owns it.
        assert "bound" not in body

    def test_web_video_html_is_reported_as_a_leak(self, paste_docx):
        from marcut.docx_pkg.probes.story import PasteProvenanceProbe

        findings, _ctx = inspect_with(PasteProvenanceProbe(), paste_docx)
        leaks = [leak for f in findings for leak in f.leak_values]
        assert leaks and leaks[0][0] == "web_video_embedded_html"
        assert "video.example" in leaks[0][1]
        assert leaks[0][2] is False

    def test_setting_on_unwraps_and_removes_keeping_the_runs(self, paste_docx):
        scrub(paste_docx, clean_hidden_paste_provenance=True)
        root = document_root(paste_docx)
        text = "".join(t.text or "" for t in root.iter(f"{{{W}}}t"))
        assert "Jane Partner" in text and "2024-0199" in text and "Acme" in text
        assert not list(root.iter(f"{{{W}}}smartTag"))
        assert not list(root.iter(f"{{{W}}}customXml"))
        assert not [el.get(f"{{{W}}}val") for el in root.iter(f"{{{W}}}tag")
                    if el.get(f"{{{W}}}val") == "crm_client_4471"]
        # The data-bound control keeps its alias and tag.
        assert any(
            el.get(f"{{{W}}}val") == "bound" for el in root.iter(f"{{{W}}}tag")
        )
        video = next(root.iter(f"{{{WP15_NS}}}webVideoPr"))
        assert video.get("embeddedHtml") is None
        web = _safe_fromstring(entry(paste_docx, "word/webSettings.xml"))
        assert not list(web.iter(f"{{{W}}}divs"))

    def test_setting_off_preserves_everything(self, paste_docx):
        scrub(paste_docx, clean_hidden_paste_provenance=False)
        root = document_root(paste_docx)
        assert list(root.iter(f"{{{W}}}smartTag"))
        web = _safe_fromstring(entry(paste_docx, "word/webSettings.xml"))
        assert list(web.iter(f"{{{W}}}divs"))

    def test_the_wrapper_property_child_is_dropped_not_promoted(self, paste_docx):
        """Unwrapping promoted w:smartTagPr/w:customXmlPr into the paragraph,
        where WordprocessingML's w:p content model does not allow them."""
        scrub(paste_docx, clean_hidden_paste_provenance=True)
        root = document_root(paste_docx)
        for tag in ("smartTagPr", "customXmlPr"):
            assert not list(root.iter(f"{{{W}}}{tag}")), tag
        for paragraph in root.iter(f"{{{W}}}p"):
            for child in paragraph:
                assert child.tag not in (
                    f"{{{W}}}smartTagPr", f"{{{W}}}customXmlPr",
                ), child.tag
        # The wrapped run is still there: only the property child went.
        text = "".join(t.text or "" for t in root.iter(f"{{{W}}}t"))
        assert "Jane Partner" in text and "2024-0199" in text
        assert not validate_package(paste_docx).errors

    def test_output_package_stays_valid(self, paste_docx):
        scrub(paste_docx, clean_hidden_paste_provenance=True)
        assert not validate_package(paste_docx).errors


class TestProofingMarks:
    def test_inspect_and_removal(self, paste_docx):
        from marcut.docx_pkg.probes.story import ProofErrorsProbe

        findings, _ctx = inspect_with(ProofErrorsProbe(), paste_docx)
        assert findings[0].count == 2
        scrub(paste_docx, clean_spell_grammar_state=True)
        assert not list(document_root(paste_docx).iter(f"{{{W}}}proofErr"))

    def test_setting_off_preserves_the_marks(self, paste_docx):
        scrub(paste_docx, clean_spell_grammar_state=False)
        assert len(list(document_root(paste_docx).iter(f"{{{W}}}proofErr"))) == 2

    def test_rendered_page_breaks_are_reported_not_removed(self, paste_docx):
        from marcut.docx_pkg.probes.story import RenderedPageBreaksProbe

        findings, _ctx = inspect_with(RenderedPageBreaksProbe(), paste_docx)
        assert findings[0].count == 1
        scrub(paste_docx, clean_spell_grammar_state=True)
        assert list(document_root(paste_docx).iter(f"{{{W}}}lastRenderedPageBreak"))


# -- altChunks, subdocuments, SmartArt ------------------------------------

REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
DGM_NS = "http://schemas.openxmlformats.org/drawingml/2006/diagram"

AFCHUNK = (
    b"MIME-Version: 1.0\r\nFrom: jane.partner@example.com\r\n"
    b"Subject: Draft terms\r\n\r\n<html><body>Imported paragraph.</body></html>"
)

SMARTART = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<dgm:dataModel xmlns:dgm="{DGM_NS}" xmlns:a="{A_NS}">'
    '<dgm:ptLst><dgm:pt modelId="1"><dgm:t><a:p><a:r><a:t>Priya Raman</a:t></a:r>'
    "</a:p></dgm:t></dgm:pt></dgm:ptLst></dgm:dataModel>"
).encode("utf-8")

ALT_CHUNK_BODY = (
    '<w:altChunk r:id="rIdChunk"/>'
    '<w:p><w:subDoc r:id="rIdSubDoc"/></w:p>'
)


def _with_alt_chunk_rels(path: str, chunk_target: str = "afchunk.mht") -> None:
    root = _safe_fromstring(entry(path, "word/_rels/document.xml.rels"))
    for rel_id, rel_type, target, mode in (
        ("rIdChunk",
         "http://schemas.openxmlformats.org/officeDocument/2006/relationships/aFChunk",
         chunk_target, None),
        ("rIdSubDoc",
         "http://schemas.openxmlformats.org/officeDocument/2006/relationships/subDocument",
         "file:///Volumes/matters/sub.docx", "External"),
    ):
        attrs = {"Id": rel_id, "Type": rel_type, "Target": target}
        if mode:
            attrs["TargetMode"] = mode
        etree.SubElement(root, f"{{{REL_NS}}}Relationship", attrs)
    rels = etree.tostring(root, encoding="UTF-8", xml_declaration=True)

    types = _safe_fromstring(entry(path, "[Content_Types].xml"))
    etree.SubElement(types, f"{{{CT_NS}}}Override", {
        "PartName": f"/word/{chunk_target}", "ContentType": "message/rfc822",
    })
    content_types = etree.tostring(types, encoding="UTF-8", xml_declaration=True)

    with zipfile.ZipFile(path) as zin:
        entries = {i.filename: zin.read(i.filename) for i in zin.infolist()}
    entries["word/_rels/document.xml.rels"] = rels
    entries["[Content_Types].xml"] = content_types
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for name, data in entries.items():
            zout.writestr(zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0)), data)


@pytest.fixture()
def alt_chunk_docx(tmp_path) -> str:
    path = build_docx(
        str(tmp_path / "altchunk.docx"),
        ALT_CHUNK_BODY,
        extra_entries={
            "word/afchunk.mht": AFCHUNK,
            "word/diagrams/data1.xml": SMARTART,
        },
    )
    _with_alt_chunk_rels(path)
    return path


class TestAltChunks:
    def test_inspect_reports_the_chunk_and_the_part(self, alt_chunk_docx):
        from marcut.docx_pkg.probes.story import AltChunksProbe

        settings = MetadataCleaningSettings.from_preset("none")
        findings, ctx = inspect_with(AltChunksProbe(), alt_chunk_docx, settings)
        locators = {f.locator_value for f in findings}
        assert "w:altChunk" in locators
        # w:subDoc moved to SubDocumentsProbe (coverage gap A).
        assert "w:subDoc" not in locators
        assert "word/afchunk.mht" in locators
        leaks = [leak for f in findings for leak in f.leak_values]
        assert leaks[0][0] == "alt_chunk"
        assert "jane.partner@example.com" in leaks[0][1]
        assert leaks[0][2] is False
        assert any(w["code"] == "ALTCHUNK_NOT_SCANNED" for w in ctx.warnings)

    def test_setting_off_warns_rather_than_passing_silently(self, alt_chunk_docx):
        from marcut.docx_pkg.probes.story import AltChunksProbe

        settings = MetadataCleaningSettings()
        settings.clean_alt_chunks = True
        _findings, ctx = inspect_with(AltChunksProbe(), alt_chunk_docx, settings)
        assert not [w for w in ctx.warnings if w["code"] == "ALTCHUNK_NOT_SCANNED"]

    def test_setting_on_removes_element_part_rel_and_override(self, alt_chunk_docx):
        _actions, warnings = scrub_verbose(alt_chunk_docx, clean_alt_chunks=True)
        assert not list(document_root(alt_chunk_docx).iter(f"{{{W}}}altChunk"))
        with zipfile.ZipFile(alt_chunk_docx) as zf:
            assert "word/afchunk.mht" not in zf.namelist()
        rels = _safe_fromstring(entry(alt_chunk_docx, "word/_rels/document.xml.rels"))
        assert not [r for r in rels if r.get("Id") == "rIdChunk"]
        types = entry(alt_chunk_docx, "[Content_Types].xml").decode()
        assert "afchunk.mht" not in types
        assert any(w["code"] == "CONTENT_REMOVED_ALTCHUNK" for w in warnings)

    def test_setting_off_keeps_the_chunk(self, alt_chunk_docx):
        scrub(alt_chunk_docx, clean_alt_chunks=False)
        assert list(document_root(alt_chunk_docx).iter(f"{{{W}}}altChunk"))
        with zipfile.ZipFile(alt_chunk_docx) as zf:
            assert "word/afchunk.mht" in zf.namelist()

    def test_output_package_stays_valid(self, alt_chunk_docx):
        scrub(alt_chunk_docx, clean_alt_chunks=True)
        assert not validate_package(alt_chunk_docx).errors


# -- rsid attributes in the stream (Q1 follow-up) --------------------------

RSID_BODY = (
    '<w:p w:rsidR="00AA11BB" w:rsidRDefault="00CC22DD"><w:r w:rsidRPr="00EE33FF">'
    '<w:t>Stamped</w:t></w:r></w:p>'
)


def _rsid_count(xml: bytes) -> int:
    return xml.count(b"w:rsid")


@pytest.fixture()
def rsid_docx(tmp_path) -> str:
    header = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:hdr xmlns:w="{W}"><w:p w:rsidR="00AA11BB"><w:r><w:t>H</w:t></w:r></w:p></w:hdr>'
    ).encode("utf-8")
    glossary = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:glossaryDocument xmlns:w="{W}"><w:docParts><w:docPart><w:docPartBody>'
        '<w:p w:rsidR="00AA11BB" w:rsidP="00CC22DD"><w:r><w:t>G</w:t></w:r></w:p>'
        "</w:docPartBody></w:docPart></w:docParts></w:glossaryDocument>"
    ).encode("utf-8")
    return build_docx(
        str(tmp_path / "rsids.docx"), RSID_BODY,
        extra_entries={"word/header9.xml": header, "word/glossary/document.xml": glossary},
    )


class TestRsidAttributes:
    def test_inspect_counts_per_story_part(self, rsid_docx):
        from marcut.docx_pkg.probes.story import RsidAttributesProbe

        findings, _ctx = inspect_with(RsidAttributesProbe(), rsid_docx, MetadataCleaningSettings.from_preset("none"))
        by_part = {f.part: f.count for f in findings}
        assert by_part["word/document.xml"] >= 3
        assert all(f.locator_value == "@w:rsid*" for f in findings)

    def test_setting_on_strips_document_header_and_glossary(self, rsid_docx):
        actions = scrub(rsid_docx, clean_rsids=True)
        for part in ("word/document.xml", "word/header9.xml", "word/glossary/document.xml"):
            assert _rsid_count(entry(rsid_docx, part)) == 0, part
        assert [a.part for a in actions if a.probe_id == "story.rsid_attributes"]

    def test_setting_off_keeps_them_and_records_nothing(self, rsid_docx):
        before = entry(rsid_docx, "word/document.xml")
        actions = scrub(rsid_docx, clean_rsids=False)
        assert entry(rsid_docx, "word/document.xml") == before
        assert not [a for a in actions if a.probe_id == "story.rsid_attributes"]

    def test_idempotent_after_the_hardener(self, rsid_docx):
        from marcut.docx_pkg.document import DocxMap

        settings = MetadataCleaningSettings.from_preset("none")
        settings.clean_rsids = True
        dm = DocxMap.load(rsid_docx)
        dm.harden_document(settings=settings)
        dm.scrub_metadata(settings)
        dm.save(rsid_docx)
        assert _rsid_count(entry(rsid_docx, "word/document.xml")) == 0
        first = Path(rsid_docx).read_bytes()
        actions = scrub(rsid_docx, clean_rsids=True)
        assert Path(rsid_docx).read_bytes() == first
        assert not [a for a in actions if a.probe_id == "story.rsid_attributes"]

    def test_a_foreign_namespace_rsid_lookalike_is_left_alone(self, tmp_path):
        from marcut.docx_pkg.probes._util import is_rsid_attribute

        assert is_rsid_attribute(f"{{{W}}}rsidR")
        assert not is_rsid_attribute("{urn:vendor}rsidTag")
        assert not is_rsid_attribute(f"{{{W}}}myRsidThing")

    def test_a_retained_internal_sub_document_loses_its_body_rsids(self, tmp_path):
        """The regression the probe exists for: under balanced the internal
        sub-document part stays (clean_sub_documents off) and is scrubbed as
        a nested package, whose body rsids only the stream can reach."""
        import io

        path = build_docx(
            str(tmp_path / "master.docx"),
            '<w:p><w:subDoc r:id="rIdSubInt"/></w:p>',
            extra_entries={"word/subdoc1.docx": _stamped_docx_bytes()},
        )
        _with_sub_doc_rels(path, [("rIdSubInt", SUB_DOC_TYPE, "subdoc1.docx", None)],
                           overrides=[("/word/subdoc1.docx", DOCX_CT)])
        settings = MetadataCleaningSettings.from_preset("balanced")
        rewrite_docx_zip(path, settings)
        with zipfile.ZipFile(path) as zf:
            inner = zf.read("word/subdoc1.docx")
        with zipfile.ZipFile(io.BytesIO(inner)) as zi:
            assert _rsid_count(zi.read("word/document.xml")) == 0


def _stamped_docx_bytes() -> bytes:
    import io

    buf = io.BytesIO()
    inner = Document()
    inner.add_paragraph("Chapter")
    inner.save(buf)
    with zipfile.ZipFile(buf) as zin:
        entries = {i.filename: zin.read(i.filename) for i in zin.infolist()}
    root = _safe_fromstring(entries["word/document.xml"])
    body = root.find(f"{{{W}}}body")
    for child in list(_fragment(RSID_BODY)):
        body.append(child)
    entries["word/document.xml"] = etree.tostring(root, encoding="UTF-8", xml_declaration=True)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for name, data in entries.items():
            zout.writestr(name, data)
    return out.getvalue()


# -- sub-documents (coverage gap A) ----------------------------------------

SUB_DOC_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/subDocument"
PACKAGE_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/package"
DOCX_CT = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _minimal_docx_bytes() -> bytes:
    import io

    buf = io.BytesIO()
    inner = Document()
    inner.add_paragraph("Chapter text kept in its own file.")
    inner.save(buf)
    return buf.getvalue()


def _with_sub_doc_rels(path: str, rels, overrides=()) -> None:
    root = _safe_fromstring(entry(path, "word/_rels/document.xml.rels"))
    for rel_id, rel_type, target, mode in rels:
        attrs = {"Id": rel_id, "Type": rel_type, "Target": target}
        if mode:
            attrs["TargetMode"] = mode
        etree.SubElement(root, f"{{{REL_NS}}}Relationship", attrs)
    rels_bytes = etree.tostring(root, encoding="UTF-8", xml_declaration=True)
    types = _safe_fromstring(entry(path, "[Content_Types].xml"))
    for part_name, content_type in overrides:
        etree.SubElement(types, f"{{{CT_NS}}}Override", {
            "PartName": part_name, "ContentType": content_type,
        })
    types_bytes = etree.tostring(types, encoding="UTF-8", xml_declaration=True)
    with zipfile.ZipFile(path) as zin:
        entries = {i.filename: zin.read(i.filename) for i in zin.infolist()}
    entries["word/_rels/document.xml.rels"] = rels_bytes
    entries["[Content_Types].xml"] = types_bytes
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for name, data in entries.items():
            zout.writestr(zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0)), data)


@pytest.fixture()
def sub_doc_docx(tmp_path) -> str:
    """One External link (a file-server path) and one internal part that
    only the sub-document link references."""
    path = build_docx(
        str(tmp_path / "master.docx"),
        '<w:p><w:subDoc r:id="rIdSubExt"/></w:p>'
        '<w:p><w:subDoc r:id="rIdSubInt"/></w:p>',
        extra_entries={"word/subdoc1.docx": _minimal_docx_bytes()},
    )
    _with_sub_doc_rels(
        path,
        [("rIdSubExt", SUB_DOC_TYPE, "file:///Volumes/matters/acme/chapter2.docx", "External"),
         ("rIdSubInt", SUB_DOC_TYPE, "subdoc1.docx", None)],
        overrides=[("/word/subdoc1.docx", DOCX_CT)],
    )
    return path


@pytest.fixture()
def shared_sub_doc_docx(tmp_path) -> str:
    """The internal sub-document part is also the target of an ordinary
    package relationship, so removing the link must not remove the part."""
    path = build_docx(
        str(tmp_path / "shared.docx"),
        '<w:p><w:subDoc r:id="rIdSubInt"/></w:p>',
        extra_entries={"word/subdoc1.docx": _minimal_docx_bytes()},
    )
    _with_sub_doc_rels(
        path,
        [("rIdSubInt", SUB_DOC_TYPE, "subdoc1.docx", None),
         ("rIdPkg", PACKAGE_TYPE, "subdoc1.docx", None)],
        overrides=[("/word/subdoc1.docx", DOCX_CT)],
    )
    return path


def _sub_doc_rel_ids(path: str) -> set:
    rels = _safe_fromstring(entry(path, "word/_rels/document.xml.rels"))
    return {r.get("Id") for r in rels if r.get("Type") == SUB_DOC_TYPE}


class TestSubDocuments:
    def test_inspect_reports_each_link_as_a_location(self, sub_doc_docx):
        from marcut.docx_pkg.probes.story import SubDocumentsProbe

        settings = MetadataCleaningSettings.from_preset("none")
        findings, _ctx = inspect_with(SubDocumentsProbe(), sub_doc_docx, settings)
        assert [f.locator_value for f in findings] == ["w:subDoc"]
        finding = findings[0]
        assert finding.count == 2
        assert "file:///Volumes/matters/acme/chapter2.docx" in finding.before
        assert "subdoc1.docx" in finding.before
        # Only the External target is an address on the author's machine.
        assert finding.location_values == ["file:///Volumes/matters/acme/chapter2.docx"]
        assert "external" in finding.evidence
        assert any(e.startswith("internal:") for e in finding.evidence)

    def test_an_unresolved_link_is_still_reported(self, tmp_path):
        from marcut.docx_pkg.probes.story import SubDocumentsProbe

        path = build_docx(str(tmp_path / "dangling.docx"), '<w:p><w:subDoc r:id="rIdNope"/></w:p>')
        settings = MetadataCleaningSettings.from_preset("none")
        findings, _ctx = inspect_with(SubDocumentsProbe(), path, settings)
        assert findings[0].evidence == ["unresolved"]
        assert findings[0].location_values == []

    def test_setting_on_removes_element_relationships_and_the_orphaned_part(self, sub_doc_docx):
        _actions, warnings = scrub_verbose(sub_doc_docx, clean_sub_documents=True)
        assert not list(document_root(sub_doc_docx).iter(f"{{{W}}}subDoc"))
        assert _sub_doc_rel_ids(sub_doc_docx) == set()
        with zipfile.ZipFile(sub_doc_docx) as zf:
            assert "word/subdoc1.docx" not in zf.namelist()
        assert "subdoc1.docx" not in entry(sub_doc_docx, "[Content_Types].xml").decode()
        assert any(w["code"] == "CONTENT_REMOVED_SUBDOC" for w in warnings)
        assert not validate_package(sub_doc_docx).errors

    def test_a_shared_internal_part_survives_its_link(self, shared_sub_doc_docx):
        scrub(shared_sub_doc_docx, clean_sub_documents=True)
        assert not list(document_root(shared_sub_doc_docx).iter(f"{{{W}}}subDoc"))
        assert _sub_doc_rel_ids(shared_sub_doc_docx) == set()
        with zipfile.ZipFile(shared_sub_doc_docx) as zf:
            assert "word/subdoc1.docx" in zf.namelist()
        rels = _safe_fromstring(entry(shared_sub_doc_docx, "word/_rels/document.xml.rels"))
        assert [r.get("Id") for r in rels if r.get("Type") == PACKAGE_TYPE] == ["rIdPkg"]
        assert not validate_package(shared_sub_doc_docx).errors

    def test_setting_off_keeps_everything(self, sub_doc_docx):
        scrub(sub_doc_docx, clean_sub_documents=False)
        assert len(list(document_root(sub_doc_docx).iter(f"{{{W}}}subDoc"))) == 2
        assert _sub_doc_rel_ids(sub_doc_docx) == {"rIdSubExt", "rIdSubInt"}
        with zipfile.ZipFile(sub_doc_docx) as zf:
            assert "word/subdoc1.docx" in zf.namelist()

    def test_independent_of_clean_alt_chunks(self, sub_doc_docx):
        scrub(sub_doc_docx, clean_sub_documents=True, clean_alt_chunks=False)
        assert not list(document_root(sub_doc_docx).iter(f"{{{W}}}subDoc"))

    def test_a_second_scrub_is_a_fixed_point(self, sub_doc_docx):
        scrub(sub_doc_docx, clean_sub_documents=True)
        first = Path(sub_doc_docx).read_bytes()
        actions = scrub(sub_doc_docx, clean_sub_documents=True)
        assert Path(sub_doc_docx).read_bytes() == first
        assert not [a for a in actions if a.probe_id == "story.sub_documents"]

    def test_a_link_in_a_header_part_is_removed_with_its_relationship(self, tmp_path):
        header = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:hdr xmlns:w="{W}" xmlns:r="{R}">'
            '<w:p><w:subDoc r:id="rIdHdrSub"/></w:p></w:hdr>'
        ).encode("utf-8")
        header_rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="{REL_NS}">'
            f'<Relationship Id="rIdHdrSub" Type="{SUB_DOC_TYPE}" '
            'Target="file:///Volumes/matters/acme/annex.docx" TargetMode="External"/>'
            "</Relationships>"
        ).encode("utf-8")
        path = build_docx(
            str(tmp_path / "header_subdoc.docx"),
            extra_entries={
                "word/header9.xml": header,
                "word/_rels/header9.xml.rels": header_rels,
            },
        )
        scrub(path, clean_sub_documents=True)
        assert b"subDoc" not in entry(path, "word/header9.xml")
        assert b"subDocument" not in entry(path, "word/_rels/header9.xml.rels")

    def test_a_percent_encoded_internal_target_is_still_removed(self, tmp_path):
        path = build_docx(
            str(tmp_path / "encoded.docx"),
            '<w:p><w:subDoc r:id="rIdSubInt"/></w:p>',
            extra_entries={"word/sub doc1.docx": _minimal_docx_bytes()},
        )
        _with_sub_doc_rels(
            path,
            [("rIdSubInt", SUB_DOC_TYPE, "sub%20doc1.docx", None)],
            overrides=[("/word/sub%20doc1.docx", DOCX_CT)],
        )
        scrub(path, clean_sub_documents=True)
        with zipfile.ZipFile(path) as zf:
            assert "word/sub doc1.docx" not in zf.namelist()

    def test_presets(self):
        assert MetadataCleaningSettings.from_preset("maximum").clean_sub_documents is True
        assert MetadataCleaningSettings.from_preset("balanced").clean_sub_documents is False
        assert MetadataCleaningSettings.from_preset("none").clean_sub_documents is False


@pytest.fixture()
def renamed_chunk_docx(tmp_path) -> str:
    """The same altChunk under a name that says nothing about what it is."""
    path = build_docx(
        str(tmp_path / "renamed_chunk.docx"),
        '<w:altChunk r:id="rIdChunk"/>',
        extra_entries={"word/report_extract.htm": AFCHUNK},
    )
    _with_alt_chunk_rels(path, chunk_target="report_extract.htm")
    return path


class TestAltChunkPartResolution:
    """The part is found through its aFChunk relationship, not its name.

    Matching "afchunk" in the part name was a guess about what Word
    happened to call the file: a chunk named anything else was reported
    as nothing and warned about as nothing, which is the one case the
    warning exists for."""

    def test_the_part_is_reported_with_its_leak(self, renamed_chunk_docx):
        from marcut.docx_pkg.probes.story import AltChunksProbe

        settings = MetadataCleaningSettings.from_preset("none")
        findings, ctx = inspect_with(AltChunksProbe(), renamed_chunk_docx, settings)
        assert "word/report_extract.htm" in {f.locator_value for f in findings}
        leaks = [leak for f in findings for leak in f.leak_values]
        assert leaks and leaks[0][0] == "alt_chunk"
        assert "jane.partner@example.com" in leaks[0][1]
        assert any(w["code"] == "ALTCHUNK_NOT_SCANNED" for w in ctx.warnings)

    def test_setting_on_still_removes_it(self, renamed_chunk_docx):
        scrub(renamed_chunk_docx, clean_alt_chunks=True)
        with zipfile.ZipFile(renamed_chunk_docx) as zf:
            assert "word/report_extract.htm" not in zf.namelist()


class TestSmartArtText:
    def test_inspect_reports_unscanned_diagram_text(self, alt_chunk_docx):
        from marcut.docx_pkg.probes.story import SmartArtTextProbe

        findings, ctx = inspect_with(SmartArtTextProbe(), alt_chunk_docx)
        assert findings[0].before == ["Priya Raman"]
        # P9: the redaction scans and replaces this text now, so the leak
        # is reported as scanned and the "not scanned" warning is gone.
        assert findings[0].leak_values == [("smartart_text", "Priya Raman", True)]
        assert not any(w["code"] == "SMARTART_NOT_SCANNED" for w in ctx.warnings)


class TestContentLeakageBudget:
    def test_leaks_are_capped_and_the_truncation_is_announced(
        self, alt_chunk_docx, monkeypatch
    ):
        from marcut.docx_pkg.inventory import build_inventory

        monkeypatch.setenv("MARCUT_INVENTORY_MAX_LEAKS", "1")
        inventory = build_inventory(
            alt_chunk_docx, None, MetadataCleaningSettings.from_preset("none"),
            mode="inspect",
        )
        assert len(inventory.content_leakage) == 1
        assert any(
            w["code"] == "INVENTORY_LEAKS_TRUNCATED" for w in inventory.warnings
        )

    def test_excerpts_respect_the_excerpt_budget(self, alt_chunk_docx, monkeypatch):
        from marcut.docx_pkg.inventory import build_inventory

        monkeypatch.setenv("MARCUT_INVENTORY_MAX_EXCERPT_CHARS", "10")
        inventory = build_inventory(
            alt_chunk_docx, None, MetadataCleaningSettings.from_preset("none"),
            mode="inspect",
        )
        assert inventory.content_leakage
        assert all(len(leak.excerpt) <= 10 for leak in inventory.content_leakage)

    def test_removed_content_is_not_reported_as_a_leak(self, alt_chunk_docx, tmp_path):
        """A chunk the scrub deleted is gone from the output; reporting it
        as content that ships would be false."""
        from marcut.docx_pkg.inventory import build_inventory

        output = str(tmp_path / "out.docx")
        import shutil

        shutil.copy(alt_chunk_docx, output)
        settings = MetadataCleaningSettings.from_preset("none")
        settings.clean_alt_chunks = True
        actions: list = []
        rewrite_docx_zip(output, settings, actions=actions)
        inventory = build_inventory(
            alt_chunk_docx, output, settings, mode="scrub", actions=actions
        )
        assert not [
            leak for leak in inventory.content_leakage if leak.kind == "alt_chunk"
        ]


class TestMailMergeFallbackNarrowing:
    """``hardening._convert_mail_merge_fields``' display-text fallback used
    to fire for *any* complex field with a cached result, turning an AUTHOR
    field into a literal ``<<Jane Partner>>`` run -- writing the cached
    identity out as plain text, and doing it before ``clean_identity_fields``
    could remove the field at all. It now fires only for a cache wrapped in
    merge delimiters, which is the unreadable-instruction case it was for.
    """

    def test_a_non_merge_field_is_left_for_the_field_probes(self, tmp_path):
        from marcut.docx_pkg.document import DocxMap

        path = build_docx(
            str(tmp_path / "merge.docx"),
            "<w:p>" + _complex_field([" AUTHOR "], "Jane Partner") + "</w:p>",
        )
        dm = DocxMap.load(path)
        settings = MetadataCleaningSettings.from_preset("none")
        settings.clean_mail_merge = True
        dm.scrub_metadata(settings)
        dm.harden_document(settings=settings)
        out = str(tmp_path / "out.docx")
        dm.save(out)
        text = "".join(t.text or "" for t in document_root(out).iter(f"{{{W}}}t"))
        assert "<<Jane Partner>>" not in text

    def test_a_guillemet_cache_still_converts(self, tmp_path):
        from marcut.docx_pkg.document import DocxMap

        path = build_docx(
            str(tmp_path / "merge2.docx"),
            "<w:p>" + _complex_field([" UNREADABLE "], "«FirstName»") + "</w:p>",
        )
        dm = DocxMap.load(path)
        settings = MetadataCleaningSettings.from_preset("none")
        settings.clean_mail_merge = True
        dm.scrub_metadata(settings)
        dm.harden_document(settings=settings)
        out = str(tmp_path / "out2.docx")
        dm.save(out)
        text = "".join(t.text or "" for t in document_root(out).iter(f"{{{W}}}t"))
        assert "<<FirstName>>" in text

    def test_identity_field_survives_hardening_and_is_then_replaced(self, tmp_path):
        from marcut.docx_pkg.document import DocxMap

        path = build_docx(
            str(tmp_path / "merge3.docx"),
            "<w:p>" + _complex_field([" AUTHOR "], "Jane Partner") + "</w:p>",
        )
        dm = DocxMap.load(path)
        settings = MetadataCleaningSettings.from_preset("none")
        settings.clean_mail_merge = True
        settings.clean_identity_fields = True
        dm.scrub_metadata(settings)
        dm.harden_document(settings=settings)
        out = str(tmp_path / "out3.docx")
        dm.save(out)
        root = document_root(out)
        text = "".join(t.text or "" for t in root.iter(f"{{{W}}}t"))
        instructions = "".join(t.text or "" for t in root.iter(f"{{{W}}}instrText"))
        assert "Jane Partner" not in text and "AUTHOR" not in instructions


IF_WRAPPING_DOCPROPERTY_BODY = (
    "<w:p>"
    '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
    '<w:r><w:instrText xml:space="preserve"> IF </w:instrText></w:r>'
    '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
    '<w:r><w:instrText xml:space="preserve"> DOCPROPERTY Author </w:instrText></w:r>'
    '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
    "<w:r><w:t>Jane Partner</w:t></w:r>"
    '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
    '<w:r><w:instrText xml:space="preserve"> = "x" "yes" "no" </w:instrText></w:r>'
    '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
    "<w:r><w:t>Jane Partner</w:t></w:r>"
    '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
    "</w:p>"
)


@pytest.fixture()
def wrapped_field_docx(tmp_path) -> str:
    return build_docx(str(tmp_path / "wrapped_field.docx"), IF_WRAPPING_DOCPROPERTY_BODY)


class TestWrapperFieldCaches:
    """An IF or QUOTE computes its result *from* the fields nested in its
    instruction. Scrubbing the nested DOCPROPERTY Author emptied that
    field and left the enclosing IF's own cached result -- the same name,
    still the visible document text (P5-NF1)."""

    def test_the_enclosing_cache_is_emptied_and_marked_dirty(self, wrapped_field_docx):
        scrub(wrapped_field_docx, clean_identity_fields=True)
        root = document_root(wrapped_field_docx)
        assert "Jane Partner" not in "".join(t.text or "" for t in root.iter(f"{{{W}}}t"))
        begins = [
            element for element in root.iter(f"{{{W}}}fldChar")
            if element.get(f"{{{W}}}fldCharType") == "begin"
        ]
        assert begins and any(b.get(f"{{{W}}}dirty") == "true" for b in begins)

    def test_the_wrapper_field_itself_survives(self, wrapped_field_docx):
        scrub(wrapped_field_docx, clean_identity_fields=True)
        instructions = "".join(
            t.text or "" for t in document_root(wrapped_field_docx).iter(f"{{{W}}}instrText")
        )
        assert "IF" in instructions
        assert "DOCPROPERTY" not in instructions

    def test_a_wrapper_over_a_harmless_field_is_left_alone(self, tmp_path):
        body = IF_WRAPPING_DOCPROPERTY_BODY.replace(
            " DOCPROPERTY Author ", " DOCPROPERTY Title "
        ).replace("Jane Partner", "Acme Filing")
        path = build_docx(str(tmp_path / "harmless_wrapper.docx"), body)
        scrub(path, clean_identity_fields=True)
        texts = "".join(t.text or "" for t in document_root(path).iter(f"{{{W}}}t"))
        assert "Acme Filing" in texts
