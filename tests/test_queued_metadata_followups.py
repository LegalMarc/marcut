"""The queued follow-ups landed ahead of phase P8 (Q1-Q7).

Each test drives the real code path and asserts on the named surface --
the marker that must go, the flag that must be left alone -- rather than
on a count, so a failure says which behavior regressed.
"""
from __future__ import annotations

import re
import zipfile
from pathlib import Path
from typing import Dict, Iterable

import pytest
from docx import Document

from marcut.docx_pkg.opc.validate import validate_package
from marcut.docx_pkg.settings import MetadataCleaningSettings
from marcut.docx_pkg.zip_postprocess import rewrite_docx_zip
from tests.test_p6_package_defects import _add_override, _add_relationship, _patch_zip

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_NSDECL = f'xmlns:w="{_W}" xmlns:r="{_R}"'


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


# -- Q1: comment ids are scoped to their story ------------------------------


def _marker(comment_id: int) -> str:
    return (
        f'<w:commentRangeStart w:id="{comment_id}"/>'
        f"<w:r><w:t>Clause {comment_id}.</w:t></w:r>"
        f'<w:commentRangeEnd w:id="{comment_id}"/>'
        f'<w:r><w:commentReference w:id="{comment_id}"/></w:r>'
    )


def _comments(ids: Iterable[int]) -> bytes:
    bodies = "".join(
        f'<w:comment w:id="{i}" w:author="Dana Reviewer" '
        f'w:date="2025-04-03T14:22:00Z"><w:p><w:r><w:t>note</w:t></w:r></w:p>'
        f"</w:comment>"
        for i in ids
    )
    return (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f"<w:comments {_NSDECL}>{bodies}</w:comments>"
    ).encode()


@pytest.fixture()
def two_scope_comments_docx(tmp_path: Path) -> Path:
    """The reviewer's counterexample.

    ``word/comments.xml`` holds comments 1 and 2 and the main document
    marks both. ``word/glossary/comments.xml`` -- a different document
    that numbers its own comments -- also holds a comment 2. Removing the
    comments removes ``word/comments*`` only (the glossary's comments part
    is not matched by that prefix), so a single global set of surviving
    ids would keep the main document's marker 2 alive with nothing left
    for it to point at.
    """
    path = _base_docx(tmp_path, "two-scope-comments.docx")
    with zipfile.ZipFile(path) as zin:
        rels = zin.read("word/_rels/document.xml.rels")
        content_types = zin.read("[Content_Types].xml")
    document = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f"<w:document {_NSDECL}><w:body>"
        f"<w:p>{_marker(1)}{_marker(2)}</w:p><w:sectPr/>"
        f"</w:body></w:document>"
    ).encode()
    glossary_document = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f"<w:glossaryDocument {_NSDECL}><w:docParts><w:docPart><w:docPartBody>"
        f"<w:p>{_marker(2)}</w:p>"
        f"</w:docPartBody></w:docPart></w:docParts></w:glossaryDocument>"
    ).encode()
    rels = _add_relationship(rels, "rIdComments", f"{_R_NS}/comments", "comments.xml")
    for part in ("/word/comments.xml", "/word/glossary/comments.xml"):
        content_types = _add_override(
            content_types,
            part,
            "application/vnd.openxmlformats-officedocument."
            "wordprocessingml.comments+xml",
        )
    _patch_zip(
        path,
        {
            "word/document.xml": document,
            "word/_rels/document.xml.rels": rels,
            "[Content_Types].xml": content_types,
        },
        {
            "word/comments.xml": _comments([1, 2]),
            "word/glossary/comments.xml": _comments([2]),
            "word/glossary/document.xml": glossary_document,
        },
    )
    return path


def _marker_ids(xml: bytes) -> list:
    return sorted(set(re.findall(rb'commentReference w:id="(\d+)"', xml)))


class TestCommentIdsAreScopedToTheirStory:
    def test_the_input_validates(self, two_scope_comments_docx: Path):
        assert validate_package(str(two_scope_comments_docx)).ok

    def test_a_glossary_comment_does_not_shield_a_main_document_marker(
        self, two_scope_comments_docx: Path
    ):
        parts = _scrub(
            two_scope_comments_docx,
            clean_review_comments_visible=True,
            clean_review_comments_hidden=True,
        )
        assert "word/comments.xml" not in parts
        assert "word/glossary/comments.xml" in parts
        assert _marker_ids(parts["word/document.xml"]) == []
        result = validate_package(str(two_scope_comments_docx))
        assert not [i for i in result.issues if i.code == "COMMENT_REF_DANGLING"]

    def test_the_glossary_keeps_the_marker_whose_comment_survives(
        self, two_scope_comments_docx: Path
    ):
        parts = _scrub(
            two_scope_comments_docx,
            clean_review_comments_visible=True,
            clean_review_comments_hidden=True,
        )
        assert _marker_ids(parts["word/glossary/document.xml"]) == [b"2"]


# -- Q4: the matrix reports only what a toggle introduced -------------------


def _load_matrix_module():
    import importlib.util

    script = Path(__file__).resolve().parents[1] / "tests" / "scripts" / (
        "run_metadata_matrix.py"
    )
    spec = importlib.util.spec_from_file_location("_matrix_under_test", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def already_broken_docx(tmp_path: Path) -> Path:
    """An input with a dangling comment marker and no comments part.

    The sample corpus carries pre-existing integrity issues of its own, and
    a matrix row that inherits one says nothing about the toggle it names.
    """
    path = _base_docx(tmp_path, "already-broken.docx")
    document = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f"<w:document {_NSDECL}><w:body>"
        f"<w:p>{_marker(7)}</w:p><w:sectPr/>"
        f"</w:body></w:document>"
    ).encode()
    _patch_zip(path, {"word/document.xml": document})
    return path


class TestMatrixValidationBaseline:
    def test_an_issue_the_input_already_had_is_counted_not_listed(
        self, already_broken_docx: Path
    ):
        matrix = _load_matrix_module()
        baseline = matrix.input_baseline(already_broken_docx)
        assert baseline is not None
        assert [i.code for i in baseline.issues] == ["COMMENT_REF_DANGLING"]

        issues, preexisting = matrix.validate_docx(already_broken_docx, baseline)
        assert issues == []
        assert preexisting == 1

    def test_without_a_baseline_every_issue_reads_as_new(
        self, already_broken_docx: Path
    ):
        matrix = _load_matrix_module()
        issues, preexisting = matrix.validate_docx(already_broken_docx, None)
        assert preexisting == 0
        assert [i.split(":", 1)[0] for i in issues] == ["COMMENT_REF_DANGLING"]

    def test_an_unreadable_input_never_fails_the_run(self, tmp_path: Path):
        """The baseline answers "was this already broken?"; it must never be
        the thing that stops the matrix."""
        matrix = _load_matrix_module()
        broken = tmp_path / "not-a-docx.docx"
        broken.write_bytes(b"not a zip")
        baseline = matrix.input_baseline(broken)
        assert baseline is None or [i.code for i in baseline.issues] == [
            "ZIP_UNREADABLE"
        ]


# -- Q5: one bound governs every plan-phase scan ----------------------------


class TestOnePlanScanBound:
    def test_the_dead_per_module_constants_are_gone(self):
        """``story`` and ``styles_fonts_theme`` each carried a 4 MiB
        constant no code read any more once the shared plan pass landed."""
        from marcut.docx_pkg.probes import story, styles_fonts_theme

        assert not hasattr(story, "MAX_BOOKMARK_SCAN_BYTES")
        assert not hasattr(styles_fonts_theme, "MAX_REFERENCE_SCAN_BYTES")

    def test_the_shared_bound_governs_the_comments_scan(
        self, two_scope_comments_docx: Path, monkeypatch
    ):
        """Lower the one bound and the marker pass turns conservative:
        a comments part it cannot afford to read leaves every marker in
        place rather than deleting one whose comment may still exist."""
        from marcut.docx_pkg.probes import plan_scan

        monkeypatch.setattr(plan_scan, "MAX_PLAN_SCAN_BYTES", 1)
        parts = _scrub(
            two_scope_comments_docx,
            clean_review_comments_visible=True,
            clean_review_comments_hidden=True,
        )
        assert _marker_ids(parts["word/document.xml"]) == [b"1", b"2"]


# -- Q6: the comments scan is part of the one plan pass ---------------------


class TestCommentScanJoinsThePlanPass:
    def test_the_comments_part_is_parsed_once_in_the_plan_phase(
        self, two_scope_comments_docx: Path, monkeypatch
    ):
        """``CommentMarkersProbe.plan`` used to make its own pass over the
        comments parts, which the shared plan pass had already read for
        bookmark and style references."""
        from marcut.docx_pkg.probes import plan_scan as plan_scan_module

        parsed: list = []
        real = plan_scan_module._safe_fromstring

        def counting(data, *args, **kwargs):
            parsed.append(len(data))
            return real(data, *args, **kwargs)

        with zipfile.ZipFile(two_scope_comments_docx) as zin:
            scannable = {
                item.filename: len(zin.read(item.filename))
                for item in zin.infolist()
                if item.filename.startswith("word/")
                and item.filename.endswith(".xml")
                and not item.filename.startswith("word/_rels/")
            }
        assert "word/comments.xml" in scannable

        monkeypatch.setattr(plan_scan_module, "_safe_fromstring", counting)
        # Hidden-only, so the comments parts survive and are scanned rather
        # than skipped as removed.
        _scrub(
            two_scope_comments_docx,
            clean_review_comments_hidden=True,
            clean_bookmarks_auto=True,
            clean_style_fingerprint=True,
            clean_font_fingerprint=True,
        )

        assert len(parsed) == len(scannable), (
            f"{len(parsed)} plan-phase parses for {len(scannable)} scannable "
            f"parts: {sorted(scannable.items())} vs {parsed}"
        )
        assert parsed.count(scannable["word/comments.xml"]) == 1

    def test_the_probe_reads_the_shared_scan_rather_than_the_zip(self):
        """No second reader: the probe's plan takes the ids off the shared
        result, so there is nowhere for the two to disagree."""
        import inspect as _inspect

        from marcut.docx_pkg.probes.comments import CommentMarkersProbe

        source = _inspect.getsource(CommentMarkersProbe.plan)
        assert "plan_scan" in source
        assert "_safe_fromstring" not in source
        assert "zin.read" not in source
