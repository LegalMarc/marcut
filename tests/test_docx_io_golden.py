"""Golden-file characterization harness for `docx_io.py` (issue #70).

This is the prerequisite gate for the entire docx_io.py package split
(docs/design/docx_io_package_split.md, §3.2 item 1): it must be green
against the CURRENT, unsplit `docx_io.py` before any extraction slice
(#72-#76) begins, and every slice re-runs it and expects an unchanged
result. See tests/docx_io_golden/harness.py for the full design rationale
(what gets snapshotted, how non-determinism is handled, and how to
re-baseline a golden file after a deliberate behavior change).

Run just this suite with:

    PYTHONPATH=src/python python3 -m pytest tests/test_docx_io_golden.py -q

This test module makes no edits to docx_io.py -- tests and fixtures only.
"""
import os
import tempfile

import pytest

from marcut.docx_io import MetadataCleaningSettings

from tests.docx_io_golden import fixtures as fx
from tests.docx_io_golden import harness

# (golden snapshot name, MetadataCleaningSettings variant) -- two variants
# so the harness exercises both the aggressive default pipeline (nearly
# every clean_* flag True) and the "none" preset (minimal mutation, so the
# scan/index layer's fidelity is characterized with almost nothing else
# disturbing the document structure).
_VARIANTS = [
    ("kitchen_sink_default", MetadataCleaningSettings()),
    ("kitchen_sink_none", MetadataCleaningSettings.from_preset("none")),
]


#: The v2 fixture (P5) and its own goldens: the v1 pair above is the
#: parity gate for the docx_io package split and does not move, so the
#: story-part surfaces P5 added get a separate builder and separate
#: snapshots. ``maximum`` differs from the defaults only in the two date
#: fields, which is exactly what the second snapshot pins.
#:
#: ``balanced`` is the only preset that reaches three branches the other
#: two never take, each of which a P5 review item was found in: comments
#: are retained, so paragraph ids are *renumbered* rather than removed;
#: ``clean_field_caches`` is off, so a cache survives; and
#: ``clean_alt_chunks`` is off, so the imported chunk stays and is
#: reported as an unscanned leak instead of being deleted.
_V2_VARIANTS = [
    ("kitchen_sink_v2_default", MetadataCleaningSettings()),
    ("kitchen_sink_v2_maximum", MetadataCleaningSettings.from_preset("maximum")),
    ("kitchen_sink_v2_balanced", MetadataCleaningSettings.from_preset("balanced")),
]


@pytest.fixture(scope="module")
def kitchen_sink_path(tmp_path_factory):
    work_dir = tmp_path_factory.mktemp("docx_io_golden_kitchen_sink")
    path = str(work_dir / "kitchen_sink.docx")
    fx.build_kitchen_sink_docx(path)
    return path


@pytest.mark.parametrize("golden_name,settings", _VARIANTS, ids=[v[0] for v in _VARIANTS])
def test_kitchen_sink_matches_golden(kitchen_sink_path, golden_name, settings, tmp_path):
    out_path = str(tmp_path / f"{golden_name}_output.docx")
    snapshot = harness.run_characterization(kitchen_sink_path, out_path, settings)
    harness.assert_matches_golden(golden_name, snapshot)


@pytest.fixture(scope="module")
def kitchen_sink_v2_path(tmp_path_factory):
    work_dir = tmp_path_factory.mktemp("docx_io_golden_kitchen_sink_v2")
    path = str(work_dir / "kitchen_sink_v2.docx")
    fx.build_kitchen_sink_v2_docx(path)
    return path


@pytest.mark.parametrize(
    "golden_name,settings", _V2_VARIANTS, ids=[v[0] for v in _V2_VARIANTS]
)
def test_kitchen_sink_v2_matches_golden(kitchen_sink_v2_path, golden_name, settings, tmp_path):
    out_path = str(tmp_path / f"{golden_name}_output.docx")
    snapshot = harness.run_characterization(kitchen_sink_v2_path, out_path, settings)
    harness.assert_matches_golden(golden_name, snapshot)


def test_v2_fixture_is_byte_deterministic(tmp_path):
    path_a = str(tmp_path / "v2a.docx")
    path_b = str(tmp_path / "v2b.docx")
    fx.build_kitchen_sink_v2_docx(path_a)
    fx.build_kitchen_sink_v2_docx(path_b)
    with open(path_a, "rb") as fa, open(path_b, "rb") as fb:
        assert fa.read() == fb.read()


def test_v2_fixture_carries_every_p5_surface(kitchen_sink_v2_path):
    """Guards the fixture itself: a golden that silently stopped covering a
    surface would still pass its own snapshot comparison."""
    import zipfile

    with zipfile.ZipFile(kitchen_sink_v2_path) as zf:
        names = set(zf.namelist())
        document = zf.read("word/document.xml").decode("utf-8", "replace")
    assert {
        "word/afchunk.mht", "word/diagrams/data1.xml",
        "word/webSettings.xml", "word/commentsExtended.xml",
    } <= names
    for marker in (
        "_GoBack", "_Hlk118825511", fx.V2_VALUES["referenced_toc"],
        fx.V2_VALUES["unreferenced_toc"], fx.V2_VALUES["user_bookmark"],
        fx.V2_VALUES["permission_editor"], fx.V2_VALUES["author_cache"],
        # The INCLUDETEXT instruction is deliberately split across two
        # instrText runs, so only a fragment of the path is contiguous.
        "fileserver", fx.V2_VALUES["date_cache"],
        fx.V2_VALUES["picture_name"], fx.V2_VALUES["vml_title"],
        fx.V2_VALUES["smart_tag_text"], fx.V2_VALUES["sdt_tag"],
        fx.V2_VALUES["web_video"], fx.V2_VALUES["para_id"],
        "proofErr", "lastRenderedPageBreak", "altChunk", "subDoc",
    ):
        assert marker in document, marker


def test_v2_fixture_carries_the_q7_surfaces(kitchen_sink_v2_path):
    """The four P6 review fixes the goldens never reached (Q7): the
    glossary's own header/footer, a custom theme colour's name, a comment
    marker nested in a table cell, and a nested IF field."""
    import zipfile

    with zipfile.ZipFile(kitchen_sink_v2_path) as zf:
        names = set(zf.namelist())
        document = zf.read("word/document.xml").decode("utf-8", "replace")
        glossary = zf.read("word/glossary/document.xml").decode("utf-8", "replace")
        theme = zf.read("word/theme/theme1.xml").decode("utf-8", "replace")
        comments = zf.read("word/comments.xml").decode("utf-8", "replace")

    assert {"word/glossary/header1.xml", "word/glossary/footer1.xml"} <= names
    assert "headerReference" in glossary and "footerReference" in glossary
    assert fx.V2_Q7_VALUES["custom_colour_name"] in theme
    assert ":id=\"4\"" in comments
    # The table-cell marker, two levels below w:body.
    assert fx.V2_Q7_VALUES["table_comment_anchor"] in document
    assert "<w:tbl>" in document or ":tbl" in document
    # The nested field: the inner MERGEFIELD inside the outer IF.
    assert " IF " in document
    assert fx.V2_Q7_VALUES["if_field_merge_field"] in document


def test_fixture_is_byte_deterministic(tmp_path):
    """The fixture builder itself must be deterministic, or the harness
    above is meaningless (a "diff" could just be fixture jitter)."""
    path_a = str(tmp_path / "a.docx")
    path_b = str(tmp_path / "b.docx")
    fx.build_kitchen_sink_docx(path_a)
    fx.build_kitchen_sink_docx(path_b)
    with open(path_a, "rb") as fa, open(path_b, "rb") as fb:
        assert fa.read() == fb.read()


def test_all_redactable_markers_present_in_built_text():
    """Guards the harness's own span-finding logic: every marker listed as
    redactable must actually appear in DocxMap.text, or the golden
    snapshot would silently stop exercising apply_replacements() for it."""
    from marcut.docx_io import DocxMap

    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "kitchen_sink.docx")
        fx.build_kitchen_sink_docx(path)
        dm = DocxMap.load(path)
        for key in fx.REDACTABLE_MARKERS:
            marker = fx.MARKERS[key]
            assert marker in dm.text, f"marker {marker!r} ({key}) missing from DocxMap.text"
