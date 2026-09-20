"""The rsid session map (P7, ``marcut.docx_pkg.probes.sessions``).

A hand-built document with three sessions across paragraphs, runs, a
tracked insertion and a tracked deletion, so every accumulator the walker
maintains has something to count.
"""
from __future__ import annotations

import pytest
from docx import Document

from marcut.docx_pkg.opc.package import OpcPackage
from marcut.docx_pkg.probes.base import InspectContext
from marcut.docx_pkg.probes.sessions import build_session_map
from marcut.docx_pkg.settings import MetadataCleaningSettings
from marcut.inventory_schema import SessionOrdering

from tests.docx_io_golden import fixtures as fx

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

A = "00AAAAAA"
B = "00BBBBBB"
C = "00CCCCCC"
D = "00DDDDDD"  # used in the body, never listed in settings

_DOCUMENT = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="{W}">
  <w:body>
    <w:p w:rsidR="{A}" w:rsidRDefault="{A}">
      <w:r w:rsidR="{A}"><w:t>Alpha one</w:t></w:r>
      <w:r><w:t>plus default</w:t></w:r>
    </w:p>
    <w:p w:rsidR="{B}" w:rsidRDefault="{B}">
      <w:r w:rsidR="{B}" w:rsidRPr="{C}"><w:t>Bravo</w:t></w:r>
      <w:ins w:id="1" w:author="Quinn Editor" w:date="2024-03-02T10:00:00Z">
        <w:r w:rsidR="{C}"><w:t>inserted</w:t></w:r>
      </w:ins>
      <w:del w:id="2" w:author="Robin Reviewer" w:date="2024-01-05T09:00:00Z">
        <w:r w:rsidDel="{C}"><w:delText>gone</w:delText></w:r>
      </w:del>
    </w:p>
    <w:p w:rsidR="{B}" w:rsidRDefault="{B}">
      <w:r><w:t>Bravo again</w:t></w:r>
    </w:p>
    <w:tbl>
      <w:tr w:rsidR="{D}" w:rsidTr="{D}">
        <w:tc><w:p w:rsidR="{A}" w:rsidRDefault="{A}"><w:r><w:t>cell</w:t></w:r></w:p></w:tc>
      </w:tr>
    </w:tbl>
    <w:sectPr w:rsidR="{C}"/>
  </w:body>
</w:document>
""".encode("utf-8")


def _settings(rsids: str) -> bytes:
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:settings xmlns:w="{W}">{rsids}</w:settings>
""".encode("utf-8")


_LISTED = _settings(
    f'<w:rsids><w:rsidRoot w:val="{B}"/><w:rsid w:val="{A}"/>'
    f'<w:rsid w:val="{B}"/><w:rsid w:val="{C}"/></w:rsids>'
)


def _build(tmp_path, settings_xml: bytes, name: str = "sessions.docx") -> str:
    path = tmp_path / name
    Document().save(str(path))
    fx._patch_zip(str(path), {
        "word/document.xml": _DOCUMENT,
        "word/settings.xml": settings_xml,
    })
    return str(path)


def _map(path: str):
    ctx = InspectContext(settings=MetadataCleaningSettings())
    with OpcPackage.open(path) as pkg:
        return build_session_map(pkg, ctx)


@pytest.fixture()
def listed_map(tmp_path):
    return _map(_build(tmp_path, _LISTED))


class TestOrdering:
    def test_root_first_then_settings_order_then_unlisted(self, listed_map):
        assert listed_map.ordering is SessionOrdering.SETTINGS_RSIDS_ORDER_HEURISTIC
        assert listed_map.rsid_root == B
        assert [s.rsid for s in listed_map.sessions] == [B, A, C, D]
        assert listed_map.sessions[0].is_root
        assert not listed_map.sessions[1].is_root

    def test_unlisted_rsid_is_appended_and_flagged(self, listed_map):
        assert listed_map.unlisted_rsids == [D]
        by_rsid = {s.rsid: s for s in listed_map.sessions}
        assert by_rsid[D].listed_in_settings is False
        assert by_rsid[A].listed_in_settings is True
        # A table row names a session but owns no paragraph of its own.
        assert by_rsid[D].paragraph_count == 0

    def test_document_order_fallback_without_a_settings_list(self, tmp_path):
        session_map = _map(_build(tmp_path, _settings(""), name="nolist.docx"))
        assert session_map.ordering is SessionOrdering.DOCUMENT_ORDER
        assert session_map.rsid_root is None
        assert {s.rsid for s in session_map.sessions} == {A, B, C, D}
        assert not any(s.listed_in_settings for s in session_map.sessions)

    def test_no_rsids_at_all_yields_no_map(self, tmp_path):
        path = tmp_path / "plain.docx"
        Document().save(str(path))
        plain = (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:document xmlns:w="{W}"><w:body><w:p><w:r><w:t>plain</w:t>'
            f'</w:r></w:p></w:body></w:document>'
        ).encode("utf-8")
        fx._patch_zip(str(path), {
            "word/document.xml": plain,
            "word/settings.xml": _settings(""),
        })
        assert _map(str(path)) is None


class TestCounts:
    def test_characters_are_attributed_to_the_run_or_paragraph_default(self, listed_map):
        by_rsid = {s.rsid: s for s in listed_map.sessions}
        # "Alpha one" (explicit @w:rsidR) + "plus default" (rsidRDefault)
        # + "cell" in the table paragraph, also via rsidRDefault.
        assert by_rsid[A].char_count == len("Alpha one") + len("plus default") + len("cell")
        assert by_rsid[A].run_count == 3
        assert by_rsid[B].char_count == len("Bravo") + len("Bravo again")

    def test_deleted_characters_go_to_the_rsid_del_session(self, listed_map):
        by_rsid = {s.rsid: s for s in listed_map.sessions}
        assert by_rsid[C].deleted_char_count == len("gone")
        # The deleted run's characters are not also counted as written.
        assert by_rsid[C].char_count == len("inserted")

    def test_rpr_changes_are_counted(self, listed_map):
        by_rsid = {s.rsid: s for s in listed_map.sessions}
        assert by_rsid[C].rpr_change_count == 1

    def test_paragraph_counts_and_refs(self, listed_map):
        by_rsid = {s.rsid: s for s in listed_map.sessions}
        assert by_rsid[A].paragraph_count == 2
        assert by_rsid[A].paragraph_refs == [0, 3]
        assert by_rsid[B].paragraph_refs == [1, 2]

    def test_changes_join_authors_and_the_earliest_date(self, listed_map):
        by_rsid = {s.rsid: s for s in listed_map.sessions}
        assert sorted(by_rsid[C].change_refs) == ["del:2", "ins:1"]
        assert sorted(by_rsid[C].authors) == ["Quinn Editor", "Robin Reviewer"]
        assert by_rsid[C].date_hint == "2024-01-05T09:00:00Z"


class TestStrip:
    def test_paragraph_sessions_rle(self, listed_map):
        index_of = {s.rsid: s.index for s in listed_map.sessions}
        assert listed_map.paragraph_sessions_rle == [
            [index_of[A], 1], [index_of[B], 2], [index_of[A], 1],
        ]

    def test_paragraph_parts_name_the_story_part(self, listed_map):
        assert listed_map.paragraph_parts[0][0] == "word/document.xml"
        assert listed_map.paragraph_parts[0][1] == 0
        assert listed_map.paragraph_parts[0][2] == 4


class TestSamples:
    def test_one_sample_per_session_with_its_first_paragraph(self, listed_map):
        by_session = {s.session_index: s for s in listed_map.samples}
        index_of = {s.rsid: s.index for s in listed_map.sessions}
        assert by_session[index_of[A]].paragraph_index == 0
        assert by_session[index_of[A]].excerpt.startswith("Alpha one")
        assert by_session[index_of[B]].paragraph_index == 1
        # C and D own no paragraph, so neither contributes a sample.
        assert index_of[C] not in by_session
        assert index_of[D] not in by_session

    def test_sample_budget_is_honoured(self, tmp_path):
        path = _build(tmp_path, _LISTED, name="budget.docx")
        ctx = InspectContext(settings=MetadataCleaningSettings(), max_samples=1)
        with OpcPackage.open(path) as pkg:
            session_map = build_session_map(pkg, ctx)
        assert len(session_map.samples) == 1
        assert session_map.truncated is True

    def test_excerpt_is_bounded(self, tmp_path):
        path = _build(tmp_path, _LISTED, name="excerpt.docx")
        ctx = InspectContext(settings=MetadataCleaningSettings(), max_excerpt_chars=4)
        with OpcPackage.open(path) as pkg:
            session_map = build_session_map(pkg, ctx)
        assert all(len(sample.excerpt) <= 4 for sample in session_map.samples)


_NESTED_TEXTBOX = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="{W}">
  <w:body>
    <w:p w:rsidR="{A}" w:rsidRDefault="{A}">
      <w:r w:rsidR="{A}">
        <w:t>Alpha</w:t>
        <w:pict>
          <w:txbxContent>
            <w:p w:rsidR="{B}" w:rsidRDefault="{B}">
              <w:r w:rsidR="{B}"><w:t>BravoBravo</w:t></w:r>
            </w:p>
          </w:txbxContent>
        </w:pict>
      </w:r>
    </w:p>
  </w:body>
</w:document>
""".encode("utf-8")


class TestNestedTextBox:
    """F4: a text box nests a paragraph inside a run of the paragraph that
    hosts it, so an unqualified ``iter()`` counts the inner content twice."""

    @pytest.fixture()
    def nested_map(self, tmp_path):
        path = tmp_path / "textbox.docx"
        Document().save(str(path))
        fx._patch_zip(str(path), {
            "word/document.xml": _NESTED_TEXTBOX,
            "word/settings.xml": _settings(
                f'<w:rsids><w:rsid w:val="{A}"/><w:rsid w:val="{B}"/></w:rsids>'
            ),
        })
        return _map(str(path))

    def test_each_session_counts_only_the_content_it_owns(self, nested_map):
        by_rsid = {s.rsid: s for s in nested_map.sessions}
        assert by_rsid[A].char_count == len("Alpha")
        assert by_rsid[A].run_count == 1
        assert by_rsid[B].char_count == len("BravoBravo")
        assert by_rsid[B].run_count == 1

    def test_the_excerpt_stops_at_the_nested_paragraph(self, nested_map):
        by_session = {s.session_index: s for s in nested_map.samples}
        index_of = {s.rsid: s.index for s in nested_map.sessions}
        assert by_session[index_of[A]].excerpt == "Alpha"
        assert by_session[index_of[B]].excerpt == "BravoBravo"
