"""Package-integrity validation (P2).

``opc/validate.py`` is the fail-closed gate on Marcut's output: a scrub that
deletes a part but leaves the relationship pointing at it produces a file
that unzips fine and opens to a repair prompt. Each test here injects one
specific corruption into an otherwise-valid synthetic package and asserts
the code that names it.

The baseline tests are the other half, and the more important one: a
document that arrives already broken must still be redactable, so only an
error the *input* did not have may fail a run (R5).
"""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from docx import Document

from marcut.docx_pkg.opc.validate import (
    ERROR_CODES,
    WARNING_CODES,
    validate_package,
    validation_mode,
)

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def _patch_zip(path: Path, updates: dict, new_entries: dict | None = None,
               removals: tuple = ()) -> None:
    """Rewrite a package with parts replaced, added or removed."""
    new_entries = new_entries or {}
    buffer = io.BytesIO()
    with zipfile.ZipFile(path, "r") as zin:
        existing = {item.filename for item in zin.infolist()}
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                if item.filename in removals:
                    continue
                item.date_time = (2020, 1, 1, 0, 0, 0)
                zout.writestr(item, updates.get(item.filename, zin.read(item.filename)))
            for name, data in new_entries.items():
                if name in existing:
                    continue
                info = zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                zout.writestr(info, data)
    path.write_bytes(buffer.getvalue())


def _duplicate_entry(path: Path, name: str, data: bytes) -> None:
    """Append a second entry under an existing name (ZIP allows it)."""
    with zipfile.ZipFile(path, "a") as zout:
        info = zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
        info.compress_type = zipfile.ZIP_DEFLATED
        zout.writestr(info, data)


@pytest.fixture
def docx(tmp_path) -> Path:
    path = tmp_path / "valid.docx"
    document = Document()
    document.add_paragraph("body")
    document.save(str(path))
    return path


def _codes(path: Path) -> set:
    return {issue.code for issue in validate_package(str(path)).issues}


def _document_xml(path: Path) -> bytes:
    with zipfile.ZipFile(path) as z:
        return z.read("word/document.xml")


def _body_with(path: Path, inner: bytes) -> bytes:
    data = _document_xml(path)
    return data.replace(b"</w:body>", inner + b"</w:body>")


class TestCleanPackage:
    def test_a_python_docx_document_validates(self, docx):
        result = validate_package(str(docx))
        assert result.ok
        assert result.issues == []

    def test_code_tables_do_not_overlap(self):
        assert not set(ERROR_CODES) & set(WARNING_CODES)


class TestErrors:
    def test_zip_unreadable(self, tmp_path):
        broken = tmp_path / "broken.docx"
        broken.write_bytes(b"not a zip at all")
        result = validate_package(str(broken))
        assert not result.ok
        assert {i.code for i in result.issues} == {"ZIP_UNREADABLE"}

    def test_content_types_missing(self, docx):
        _patch_zip(docx, {}, removals=("[Content_Types].xml",))
        assert "CONTENT_TYPES_MISSING" in _codes(docx)

    def test_content_types_malformed(self, docx):
        _patch_zip(docx, {"[Content_Types].xml": b"<Types"})
        assert "CONTENT_TYPES_MALFORMED" in _codes(docx)

    def test_part_without_content_type(self, docx):
        _patch_zip(docx, {}, new_entries={"word/mystery.unknownext": b"payload"})
        assert "PART_WITHOUT_CONTENT_TYPE" in _codes(docx)

    def test_root_rels_missing(self, docx):
        _patch_zip(docx, {}, removals=("_rels/.rels",))
        assert "ROOT_RELS_MISSING" in _codes(docx)

    def test_officedocument_missing(self, docx):
        with zipfile.ZipFile(docx) as z:
            rels = z.read("_rels/.rels")
        _patch_zip(docx, {"_rels/.rels": rels.replace(b"officeDocument", b"somethingElse")})
        assert "OFFICEDOCUMENT_MISSING" in _codes(docx)

    def test_officedocument_dangling(self, docx):
        _patch_zip(docx, {}, removals=("word/document.xml",))
        codes = _codes(docx)
        assert "OFFICEDOCUMENT_DANGLING" in codes
        assert "REL_TARGET_MISSING" in codes

    def test_rels_malformed(self, docx):
        _patch_zip(docx, {}, new_entries={"word/_rels/header1.xml.rels": b"<Relationships"})
        assert "RELS_MALFORMED" in _codes(docx)

    def test_rel_target_missing(self, docx):
        with zipfile.ZipFile(docx) as z:
            rels = z.read("_rels/.rels")
        _patch_zip(docx, {"_rels/.rels": rels.replace(b"docProps/core.xml", b"docProps/gone.xml")})
        assert "REL_TARGET_MISSING" in _codes(docx)

    def test_xml_malformed(self, docx):
        _patch_zip(docx, {"word/document.xml": b"<w:document"})
        assert "XML_MALFORMED" in _codes(docx)

    def test_r_ref_dangling(self, docx):
        inner = (
            f'<w:p><w:r><w:drawing><w:blip xmlns:r="{_R}" r:embed="rIdNope"/>'
            "</w:drawing></w:r></w:p>"
        ).encode()
        _patch_zip(docx, {"word/document.xml": _body_with(docx, inner)})
        assert "R_REF_DANGLING" in _codes(docx)

    def test_hyperlink_without_target(self, docx):
        inner = b"<w:p><w:hyperlink><w:r><w:t>x</w:t></w:r></w:hyperlink></w:p>"
        _patch_zip(docx, {"word/document.xml": _body_with(docx, inner)})
        assert "HYPERLINK_NO_TARGET" in _codes(docx)

    def test_hyperlink_with_an_anchor_is_fine(self, docx):
        inner = (
            '<w:p><w:hyperlink w:anchor="_Toc1"><w:r><w:t>x</w:t></w:r></w:hyperlink></w:p>'
        ).encode()
        _patch_zip(docx, {"word/document.xml": _body_with(docx, inner)})
        assert "HYPERLINK_NO_TARGET" not in _codes(docx)

    @pytest.mark.parametrize("tag,code", [
        ("footnoteReference", "FOOTNOTE_REF_DANGLING"),
        ("endnoteReference", "ENDNOTE_REF_DANGLING"),
        ("commentReference", "COMMENT_REF_DANGLING"),
    ])
    def test_note_and_comment_references(self, docx, tag, code):
        inner = f'<w:p><w:r><w:{tag} w:id="77"/></w:r></w:p>'.encode()
        _patch_zip(docx, {"word/document.xml": _body_with(docx, inner)})
        assert code in _codes(docx)

    def test_separator_note_ids_are_not_dangling(self, docx):
        """Ids 0 and -1 are the implicit separator/continuation notes."""
        inner = b'<w:p><w:r><w:footnoteReference w:id="0"/></w:r></w:p>'
        _patch_zip(docx, {"word/document.xml": _body_with(docx, inner)})
        assert "FOOTNOTE_REF_DANGLING" not in _codes(docx)

    def test_sectpr_header_ref_dangling_is_its_own_code(self, docx):
        inner = (
            f'<w:sectPr><w:headerReference xmlns:r="{_R}" w:type="default" r:id="rIdGone"/>'
            "</w:sectPr>"
        ).encode()
        _patch_zip(docx, {"word/document.xml": _body_with(docx, inner)})
        codes = _codes(docx)
        assert "SECTPR_HEADER_REF_DANGLING" in codes
        # Never reported twice under the generic code.
        assert "R_REF_DANGLING" not in codes

    def test_body_missing(self, docx):
        _patch_zip(docx, {
            "word/document.xml": f'<w:document xmlns:w="{_W}"/>'.encode(),
        })
        assert "BODY_MISSING" in _codes(docx)


class TestWarnings:
    def test_duplicate_entry(self, docx):
        _duplicate_entry(docx, "word/document.xml", _document_xml(docx))
        result = validate_package(str(docx))
        assert "DUPLICATE_ENTRY" in {i.code for i in result.issues}
        assert result.ok, "a duplicate entry is suspicious, not fatal"

    def test_override_without_part(self, docx):
        with zipfile.ZipFile(docx) as z:
            content_types = z.read("[Content_Types].xml")
        extra = (
            b'<Override PartName="/word/ghost.xml" ContentType="application/xml"/></Types>'
        )
        _patch_zip(docx, {"[Content_Types].xml": content_types.replace(b"</Types>", extra)})
        result = validate_package(str(docx))
        assert "OVERRIDE_WITHOUT_PART" in {i.code for i in result.issues}
        assert result.ok

    def test_bookmark_unbalanced(self, docx):
        inner = b'<w:p><w:bookmarkStart w:id="5" w:name="x"/></w:p>'
        _patch_zip(docx, {"word/document.xml": _body_with(docx, inner)})
        assert "BOOKMARK_UNBALANCED" in _codes(docx)

    def test_numid_dangling(self, docx):
        inner = b'<w:p><w:pPr><w:numPr><w:numId w:val="42"/></w:numPr></w:pPr></w:p>'
        _patch_zip(docx, {"word/document.xml": _body_with(docx, inner)})
        assert "NUMID_DANGLING" in _codes(docx)

    def test_numid_zero_is_not_dangling(self, docx):
        inner = b'<w:p><w:pPr><w:numPr><w:numId w:val="0"/></w:numPr></w:pPr></w:p>'
        _patch_zip(docx, {"word/document.xml": _body_with(docx, inner)})
        assert "NUMID_DANGLING" not in _codes(docx)

    def test_style_ref_dangling(self, docx):
        inner = b'<w:p><w:pPr><w:pStyle w:val="NoSuchStyle"/></w:pPr></w:p>'
        _patch_zip(docx, {"word/document.xml": _body_with(docx, inner)})
        assert "STYLE_REF_DANGLING" in _codes(docx)

    def test_sectpr_not_last(self, docx):
        data = _document_xml(docx)
        inner = b"<w:sectPr/><w:p><w:r><w:t>after</w:t></w:r></w:p>"
        _patch_zip(docx, {"word/document.xml": data.replace(b"</w:body>", inner + b"</w:body>")})
        assert "SECTPR_NOT_LAST" in _codes(docx)

    def test_nested_package_invalid(self, docx, tmp_path):
        _patch_zip(docx, {}, new_entries={"word/embeddings/inner.docx": b"not a zip"})
        assert "NESTED_PACKAGE_INVALID" in _codes(docx)

    def test_nested_package_depth_is_bounded(self, docx, monkeypatch):
        monkeypatch.setenv("MARCUT_NESTED_PACKAGE_MAX_DEPTH", "0")
        _patch_zip(docx, {}, new_entries={"word/embeddings/inner.docx": b"not a zip"})
        assert "NESTED_PACKAGE_INVALID" not in _codes(docx)

    def test_oversized_document_xml_warns_instead_of_failing(self, docx):
        """N3: a valid ``document.xml`` too large to parse must not be
        treated as XML_MALFORMED/BODY_MISSING -- that would fail-close the
        gate (``OUTPUT_PACKAGE_INVALID``) over a perfectly good document
        that merely grew past the parse cap. It gets its own WARNING
        instead, and downstream checks for that part are skipped rather
        than treated as errors."""
        w_ns = _W
        chunk = "Lorem ipsum dolor sit amet. "
        target_text_bytes = 85 * 1024 * 1024
        text = chunk * (target_text_bytes // len(chunk) + 1)
        # ~85 MB, highly compressible, so the .docx on disk stays tiny.
        paragraphs = f'<w:p><w:r><w:t xml:space="preserve">{text}</w:t></w:r></w:p>'
        huge_document = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:document xmlns:w="{w_ns}"><w:body>{paragraphs}<w:sectPr/></w:body></w:document>'
        ).encode("utf-8")
        assert len(huge_document) > 80 * 1024 * 1024, "fixture must actually inflate past 80 MB"
        _patch_zip(docx, {"word/document.xml": huge_document})

        with zipfile.ZipFile(docx) as z:
            assert z.getinfo("word/document.xml").file_size > 80 * 1024 * 1024

        result = validate_package(str(docx))
        assert result.ok, "an oversized-but-otherwise-valid document.xml must not fail the gate"
        codes = {i.code for i in result.issues}
        assert "XML_PART_TOO_LARGE" in codes
        assert "XML_MALFORMED" not in codes
        assert "BODY_MISSING" not in codes
        too_large = [i for i in result.issues if i.code == "XML_PART_TOO_LARGE"]
        assert any(i.part == "word/document.xml" for i in too_large)


class TestBaseline:
    def _broken(self, docx: Path) -> None:
        _patch_zip(docx, {"word/styles.xml": b"<w:styles"})

    def test_a_preexisting_error_is_not_a_new_error(self, tmp_path, docx):
        self._broken(docx)
        baseline = validate_package(str(docx))
        assert not baseline.ok

        output = tmp_path / "out.docx"
        output.write_bytes(docx.read_bytes())
        result = validate_package(str(output))
        assert result.new_errors(baseline) == []

    def test_an_introduced_error_is_new(self, tmp_path, docx):
        baseline = validate_package(str(docx))
        _patch_zip(docx, {}, removals=("word/styles.xml",))
        result = validate_package(str(docx))
        new = result.new_errors(baseline)
        assert {issue.code for issue in new} == {"REL_TARGET_MISSING"}

    def test_no_baseline_means_every_error_is_new(self, docx):
        self._broken(docx)
        result = validate_package(str(docx))
        assert len(result.new_errors(None)) == len(result.errors)

    def test_inventory_dict_flags_preexisting_issues(self, docx):
        self._broken(docx)
        baseline = validate_package(str(docx))
        payload = validate_package(str(docx)).as_inventory_dict(baseline)
        assert payload["ok"] is False
        assert payload["issues"]
        assert all(issue["preexisting"] for issue in payload["issues"])
        assert payload["checked"]

    def test_inventory_dict_validates_against_the_contract(self, docx):
        from marcut.inventory_schema import Integrity

        self._broken(docx)
        payload = validate_package(str(docx)).as_inventory_dict(None)
        model = Integrity.model_validate(payload)
        assert model.ok is False
        assert all(not issue.preexisting for issue in model.issues)

    def test_detail_text_does_not_affect_baseline_identity(self, docx):
        """A pre-existing dangling reference whose message text shifts is
        the same pre-existing problem, not a new one."""
        inner = f'<w:p><w:r><w:blip xmlns:r="{_R}" r:embed="rIdA"/></w:r></w:p>'.encode()
        _patch_zip(docx, {"word/document.xml": _body_with(docx, inner)})
        baseline = validate_package(str(docx))
        other = f'<w:p><w:r><w:blip xmlns:r="{_R}" r:embed="rIdB"/></w:r></w:p>'.encode()
        _patch_zip(docx, {"word/document.xml": _body_with(docx, other).replace(inner, b"")})
        assert validate_package(str(docx)).new_errors(baseline) == []


class TestValidationMode:
    def test_default_is_fail(self, monkeypatch):
        monkeypatch.delenv("MARCUT_PACKAGE_VALIDATION", raising=False)
        assert validation_mode() == "fail"

    def test_warn_is_recognised(self, monkeypatch):
        monkeypatch.setenv("MARCUT_PACKAGE_VALIDATION", "warn")
        assert validation_mode() == "warn"

    def test_warn_downgrades_a_new_error_in_the_pipeline_helper(self, tmp_path, docx, monkeypatch):
        from marcut.pipeline import _validate_output_package

        baseline = validate_package(str(docx))
        _patch_zip(docx, {}, removals=("word/styles.xml",))

        warnings: list = []
        monkeypatch.delenv("MARCUT_PACKAGE_VALIDATION", raising=False)
        _integrity, new_codes = _validate_output_package(str(docx), baseline, warnings)
        assert new_codes == ["REL_TARGET_MISSING"]

        monkeypatch.setenv("MARCUT_PACKAGE_VALIDATION", "warn")
        integrity, new_codes = _validate_output_package(str(docx), baseline, warnings)
        assert new_codes == []
        assert integrity is not None
        assert any(w["code"] == "OUTPUT_PACKAGE_INVALID" for w in warnings)

    def test_oversized_output_document_xml_does_not_fail_the_gate(self, docx):
        """N3: an output whose ``document.xml`` grew past the parse cap
        (e.g. a part that grew between input and output) must not abort a
        good redaction with ``OUTPUT_PACKAGE_INVALID`` -- XML_PART_TOO_LARGE
        is a WARNING, not one of ``ERROR_CODES``, so it never becomes a
        "new error" the fail-closed gate raises on, regardless of
        ``MARCUT_PACKAGE_VALIDATION``."""
        from marcut.pipeline import _validate_output_package

        baseline = validate_package(str(docx))
        assert baseline.ok

        chunk = "Lorem ipsum dolor sit amet. "
        text = chunk * ((85 * 1024 * 1024) // len(chunk) + 1)
        huge_document = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:document xmlns:w="{_W}"><w:body>'
            f'<w:p><w:r><w:t xml:space="preserve">{text}</w:t></w:r></w:p>'
            "<w:sectPr/></w:body></w:document>"
        ).encode("utf-8")
        _patch_zip(docx, {"word/document.xml": huge_document})

        warnings: list = []
        integrity, new_codes = _validate_output_package(str(docx), baseline, warnings)
        assert new_codes == [], "an oversized-but-valid output must not raise OUTPUT_PACKAGE_INVALID"
        assert integrity is not None
        assert not any(w["code"] == "OUTPUT_PACKAGE_INVALID" for w in warnings)


class TestB1Regression:
    def test_ink_cleanup_with_hyperlinks_leaves_no_dangling_reference(self, tmp_path):
        """B1: the pre-P1 code matched the ink relationship type with
        ``"ink" in r_type``, which is also true of every *hyperlink*
        relationship -- so ``clean_ink_annotations`` deleted the hyperlink
        rel and left ``w:hyperlink r:id`` pointing at nothing. This is that
        bug expressed as the validator code it would produce.
        """
        from marcut.docx_pkg.settings import MetadataCleaningSettings
        from marcut.docx_pkg.zip_postprocess import rewrite_docx_zip

        path = tmp_path / "ink_and_links.docx"
        document = Document()
        paragraph = document.add_paragraph()
        document.save(str(path))
        with zipfile.ZipFile(path) as z:
            doc_rels = z.read("word/_rels/document.xml.rels")
        doc_rels = doc_rels.replace(
            b"</Relationships>",
            b'<Relationship Id="rIdLink" '
            b'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" '
            b'Target="https://example.com/" TargetMode="External"/></Relationships>',
        )
        inner = (
            f'<w:p><w:hyperlink xmlns:r="{_R}" r:id="rIdLink"><w:r><w:t>link</w:t></w:r>'
            "</w:hyperlink></w:p>"
        ).encode()
        _patch_zip(path, {
            "word/_rels/document.xml.rels": doc_rels,
            "word/document.xml": _body_with(path, inner),
        })
        assert validate_package(str(path)).ok
        del paragraph

        settings = MetadataCleaningSettings.from_preset("none")
        settings.clean_ink_annotations = True
        rewrite_docx_zip(str(path), settings)

        result = validate_package(str(path))
        assert "R_REF_DANGLING" not in {issue.code for issue in result.issues}
        assert result.ok


class TestScrubMetadataOnlyWarningsReachTheReport:
    """F4 (docs/design/metadata_inventory_v2.md): ``scrub_metadata_only``
    used to validate the output against
    ``scrub_warnings = getattr(dm, "warnings", None) or []`` -- a fresh,
    detached list whenever ``dm.warnings`` was empty at that point, which it
    always is this early. Every warning ``_validate_output_package``
    appended into it (``INPUT_PACKAGE_INVALID``, ``PACKAGE_VALIDATION_FAILED``,
    a warn-mode ``OUTPUT_PACKAGE_INVALID``) was invisible to the scrub
    report and the inventory, both of which read ``dm.warnings`` fresh.
    """

    def test_validate_output_package_list_identity(self, tmp_path, monkeypatch):
        """Narrower unit-level pin for the actual bug: whatever
        ``_validate_output_package`` appends into the list it is handed
        must land on ``dm.warnings`` itself, not a detached copy --
        ``scrub_metadata_only`` reads ``dm.warnings`` fresh for the report
        and the inventory, never the local ``scrub_warnings`` variable.
        """
        from marcut import pipeline

        def fake_validate(output_path, baseline, warnings):
            warnings.append({
                "code": "INPUT_PACKAGE_INVALID",
                "message": "synthetic, for the list-identity regression test",
            })
            return None, []

        monkeypatch.setattr(pipeline, "_validate_output_package", fake_validate)
        monkeypatch.delenv("MARCUT_METADATA_PRESET", raising=False)
        monkeypatch.delenv("MARCUT_METADATA_ARGS", raising=False)

        path = tmp_path / "in.docx"
        document = Document()
        document.add_paragraph("body")
        document.save(str(path))
        out = tmp_path / "out.docx"

        success, error, report = pipeline.scrub_metadata_only(
            input_path=str(path), output_path=str(out), debug=False,
        )
        assert success, error
        codes = {w["code"] for w in report.get("warnings", [])}
        assert "INPUT_PACKAGE_INVALID" in codes, report.get("warnings")
