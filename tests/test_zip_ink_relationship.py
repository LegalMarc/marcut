"""Regression tests for B1: ``"ink" in r_type`` also matched ``hyperlink``.

With ``clean_ink_annotations`` on and ``clean_hyperlink_urls`` off -- a real
combination once the two toggles stop moving together -- the old substring
test deleted every hyperlink relationship, leaving dangling ``r:id``
references in ``word/document.xml``. Relationship types are now matched on
their last path segment (``opc/reltypes.py``).
"""
from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from marcut.docx_pkg.opc.package import OpcPackage
from marcut.docx_pkg.opc.reltypes import (
    is_hyperlink_relationship_type,
    is_ink_relationship_type,
    relationship_name,
)
from marcut.docx_pkg.settings import MetadataCleaningSettings
from marcut.docx_pkg.zip_postprocess import _update_content_types, rewrite_docx_zip

HYPERLINK_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink"
INK_TYPE = "http://schemas.microsoft.com/office/2010/relationships/ink"
IMAGE_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"

R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


class TestRelationshipTypePredicates:
    def test_ink_matches_only_ink(self):
        assert is_ink_relationship_type(INK_TYPE)
        assert not is_ink_relationship_type(HYPERLINK_TYPE)
        assert not is_ink_relationship_type(IMAGE_TYPE)
        assert not is_ink_relationship_type("")

    def test_ink_matches_future_namespace_revisions(self):
        assert is_ink_relationship_type(
            "http://schemas.microsoft.com/office/2099/relationships/ink"
        )

    def test_hyperlink_predicate(self):
        assert is_hyperlink_relationship_type(HYPERLINK_TYPE)
        assert not is_hyperlink_relationship_type(INK_TYPE)

    def test_relationship_name_tolerates_trailing_slash(self):
        assert relationship_name(INK_TYPE + "/") == "ink"


_CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"


class TestContentTypesOverridePruning:
    """P3-Q1: ``_update_content_types`` used ``root.findall("Override")``
    unqualified, which never matches a real ``[Content_Types].xml`` --
    every child inherits the root ``<Types>`` element's default namespace,
    so a removed legacy part's ``Override`` entry was left dangling on
    every real DOCX. Fixed to derive the tag from the root's own
    namespace, with a fallback to the bare local name for an unnamespaced
    fixture.
    """

    def test_prunes_override_with_real_namespace(self):
        content_types = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Types xmlns="{_CT_NS}">'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" ContentType='
            '"application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            '<Override PartName="/word/ink/ink1.xml" ContentType="application/inkml+xml"/>'
            "</Types>"
        ).encode("utf-8")

        updated, changed = _update_content_types(content_types, ["word/ink/ink1.xml"])

        assert changed is True
        assert b"ink1.xml" not in updated
        assert b"/word/document.xml" in updated

    def test_no_op_when_nothing_removed(self):
        content_types = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Types xmlns="{_CT_NS}">'
            '<Override PartName="/word/document.xml" ContentType='
            '"application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            "</Types>"
        ).encode("utf-8")

        updated, changed = _update_content_types(content_types, ["word/ink/ink1.xml"])

        assert changed is False
        assert updated == content_types

    def test_unnamespaced_fixture_still_matches_bare_local_name(self):
        """Backward compatible with a test fixture that omits the default
        namespace entirely (some existing fixtures in this suite do)."""
        content_types = (
            b'<?xml version="1.0"?><Types>'
            b'<Override PartName="/word/document.xml" ContentType="application/xml"/>'
            b'<Override PartName="/word/ink/ink1.xml" ContentType="application/xml"/>'
            b"</Types>"
        )

        updated, changed = _update_content_types(content_types, ["word/ink/ink1.xml"])

        assert changed is True
        assert b"ink1.xml" not in updated

    def test_rewrite_docx_zip_prunes_dangling_override_end_to_end(self, tmp_path):
        """The full ``rewrite_docx_zip`` path, on a real-namespace package
        with normalize_container disabled -- proving the fix at the layer
        this finding actually named, independent of ``normalize_container``
        (which already pruned this correctly via local-name matching and
        would otherwise mask a zip_postprocess-level regression)."""
        path = tmp_path / "ink_with_override.docx"
        _build_docx_with_hyperlink_and_ink(path, ink_override=True)

        settings = MetadataCleaningSettings.from_preset("none")
        settings.clean_ink_annotations = True
        settings.normalize_container = False
        rewrite_docx_zip(str(path), settings)

        with zipfile.ZipFile(path) as zf:
            content_types = zf.read("[Content_Types].xml")
        assert b"ink1.xml" not in content_types, "the stale Override must be pruned"


def _build_docx_with_hyperlink_and_ink(path: Path, *, ink_override: bool = False) -> None:
    document = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{W_NS}" xmlns:r="{R_NS}"><w:body>'
        f'<w:p><w:hyperlink r:id="rId100"><w:r><w:t>link</w:t></w:r></w:hyperlink></w:p>'
        f'<w:p><w:r><w:t>body</w:t></w:r></w:p>'
        f'</w:body></w:document>'
    ).encode("utf-8")
    doc_rels = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rId100" Type="{HYPERLINK_TYPE}" '
        f'Target="https://example.com/page" TargetMode="External"/>'
        f'<Relationship Id="rId200" Type="{INK_TYPE}" Target="ink/ink1.xml"/>'
        f'</Relationships>'
    ).encode("utf-8")
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/></Relationships>'
    ).encode("utf-8")
    ink_override_xml = (
        '<Override PartName="/word/ink/ink1.xml" ContentType="application/inkml+xml"/>'
        if ink_override else ""
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType='
        '"application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        f'{ink_override_xml}'
        '</Types>'
    ).encode("utf-8")
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("word/document.xml", document)
        zf.writestr("word/_rels/document.xml.rels", doc_rels)
        zf.writestr("word/ink/ink1.xml", b"<inkml/>")


@pytest.fixture()
def ink_and_hyperlink_docx(tmp_path) -> Path:
    path = tmp_path / "ink_hyperlink.docx"
    _build_docx_with_hyperlink_and_ink(path)
    return path


def _settings_ink_on_hyperlinks_off() -> MetadataCleaningSettings:
    settings = MetadataCleaningSettings.from_preset("none")
    settings.clean_ink_annotations = True
    settings.clean_hyperlink_urls = False
    return settings


class TestInkCleanupKeepsHyperlinks:
    def test_hyperlink_relationship_survives_ink_cleanup(self, ink_and_hyperlink_docx):
        rewrite_docx_zip(str(ink_and_hyperlink_docx), _settings_ink_on_hyperlinks_off())
        with OpcPackage.open(str(ink_and_hyperlink_docx)) as pkg:
            types = {rel.r_id: rel.reltype for rel in pkg.rels.for_source("word/document.xml")}
        assert types.get("rId100") == HYPERLINK_TYPE, "the hyperlink relationship was deleted"
        assert "rId200" not in types, "the ink relationship should have been removed"

    def test_no_dangling_reference_is_left_behind(self, ink_and_hyperlink_docx):
        rewrite_docx_zip(str(ink_and_hyperlink_docx), _settings_ink_on_hyperlinks_off())
        with OpcPackage.open(str(ink_and_hyperlink_docx)) as pkg:
            assert pkg.dangling_references() == []

    def test_ink_part_is_removed(self, ink_and_hyperlink_docx):
        rewrite_docx_zip(str(ink_and_hyperlink_docx), _settings_ink_on_hyperlinks_off())
        with zipfile.ZipFile(ink_and_hyperlink_docx) as zf:
            assert "word/ink/ink1.xml" not in zf.namelist()

    def test_orphan_pass_does_not_re_delete_hyperlinked_parts(self, ink_and_hyperlink_docx):
        settings = _settings_ink_on_hyperlinks_off()
        settings.clean_orphaned_parts = True
        rewrite_docx_zip(str(ink_and_hyperlink_docx), settings)
        with OpcPackage.open(str(ink_and_hyperlink_docx)) as pkg:
            assert pkg.has_part("word/document.xml")
            assert pkg.dangling_references() == []
