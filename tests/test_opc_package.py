"""Tests for the OPC package layer (``marcut.docx_pkg.opc``).

Covers name normalization, relationship resolution, the lazy part/XML cache,
``r:*`` reference walking, part classification, and the package diff. See
docs/design/metadata_inventory_v2.md.
"""
from __future__ import annotations

import subprocess
import sys
import textwrap
import zipfile
from pathlib import Path

import pytest

from marcut.docx_pkg.opc import names
from marcut.docx_pkg.opc.diff import diff_packages
from marcut.docx_pkg.opc.package import (
    DEFAULT_XML_CACHE_BYTES,
    ContentTypes,
    OpcPackage,
    PartKind,
    classify_part,
)
from marcut.docx_pkg.opc.refs import iter_r_references
from marcut.docx_pkg.xml_utils import _safe_fromstring

from tests.docx_io_golden import fixtures as fx

SRC_PYTHON = str(Path(__file__).resolve().parents[1] / "src" / "python")


@pytest.fixture(scope="module")
def kitchen_sink(tmp_path_factory) -> str:
    path = tmp_path_factory.mktemp("opc") / "kitchen_sink.docx"
    fx.build_kitchen_sink_docx(str(path))
    return str(path)


class TestNames:
    def test_normalize_strips_leading_slash_and_collapses(self):
        assert names.normalize_part_name("/word/document.xml") == "word/document.xml"
        assert names.normalize_part_name("word/./media/../media/i.png") == "word/media/i.png"
        assert names.normalize_part_name("") == ""

    def test_part_key_is_case_insensitive(self):
        assert names.part_key("customXml/item1.xml") == names.part_key("CUSTOMXML/ITEM1.XML")
        assert names.same_part("/word/Document.xml", "word/document.xml")

    def test_rels_source_dir_and_part(self):
        assert names.rels_source_dir("_rels/.rels") == ""
        assert names.rels_source_dir("word/_rels/document.xml.rels") == "word"
        assert names.rels_source_part("_rels/.rels") == ""
        assert names.rels_source_part("word/_rels/document.xml.rels") == "word/document.xml"

    def test_rels_path_for_round_trips(self):
        assert names.rels_path_for("word/document.xml") == "word/_rels/document.xml.rels"
        assert names.rels_path_for("") == "_rels/.rels"
        assert names.rels_source_part(names.rels_path_for("word/charts/chart1.xml")) == \
            "word/charts/chart1.xml"

    def test_resolve_target_matches_zip_postprocess_contract(self):
        assert names.resolve_target("word/_rels/document.xml.rels", "media/i.png") == \
            "word/media/i.png"
        assert names.resolve_target("_rels/.rels", "docProps/core.xml") == "docProps/core.xml"
        assert names.resolve_target("word/_rels/document.xml.rels", "../customXml/item1.xml") == \
            "customXml/item1.xml"

    def test_extension_of(self):
        assert names.extension_of("word/media/image1.PNG") == "png"
        assert names.extension_of("word/document") == ""

    def test_zip_postprocess_uses_the_shared_helpers(self):
        from marcut.docx_pkg import zip_postprocess

        assert zip_postprocess._resolve_target is names.resolve_target
        assert zip_postprocess._rels_source_dir is names.rels_source_dir


class TestClassification:
    @pytest.mark.parametrize("name,kind", [
        ("[Content_Types].xml", PartKind.CONTENT_TYPES),
        ("_rels/.rels", PartKind.RELATIONSHIPS),
        ("word/_rels/document.xml.rels", PartKind.RELATIONSHIPS),
        ("docProps/core.xml", PartKind.DOC_PROPS),
        ("docProps/thumbnail.jpeg", PartKind.THUMBNAIL),
        ("word/document.xml", PartKind.DOCUMENT),
        ("word/header1.xml", PartKind.STORY),
        ("word/comments.xml", PartKind.COMMENTS),
        ("word/people.xml", PartKind.PEOPLE),
        ("word/settings.xml", PartKind.SETTINGS),
        ("word/styles.xml", PartKind.STYLES),
        ("word/numbering.xml", PartKind.NUMBERING),
        ("word/fontTable.xml", PartKind.FONT_TABLE),
        ("word/webSettings.xml", PartKind.WEB_SETTINGS),
        ("word/theme/theme1.xml", PartKind.THEME),
        ("word/media/image1.png", PartKind.MEDIA),
        ("word/embeddings/oleObject1.bin", PartKind.EMBEDDING),
        ("word/fonts/font1.odttf", PartKind.EMBEDDED_FONT),
        ("word/charts/chart1.xml", PartKind.CHART),
        ("word/diagrams/data1.xml", PartKind.DIAGRAM),
        ("customXml/item1.xml", PartKind.CUSTOM_XML),
        ("word/glossary/document.xml", PartKind.GLOSSARY),
        ("word/printerSettings/printerSettings1.bin", PartKind.PRINTER_SETTINGS),
        ("word/ink/ink1.xml", PartKind.INK),
        ("word/versions.xml", PartKind.VERSIONS),
        ("word/webextensions/webextension1.xml", PartKind.WEB_EXTENSION),
        ("docMetadata/LabelInfo.xml", PartKind.LABEL_INFO),
        ("[trash]/leftover.xml", PartKind.TRASH),
        ("word/somethingelse.xml", PartKind.OTHER),
    ])
    def test_classify_part(self, name, kind):
        assert classify_part(name) is kind

    def test_classification_is_case_insensitive(self):
        assert classify_part("CustomXML/Item1.xml") is PartKind.CUSTOM_XML


class TestContentTypes:
    def test_override_wins_over_default(self):
        xml = (
            b'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            b'<Default Extension="xml" ContentType="application/xml"/>'
            b'<Override PartName="/word/document.xml" ContentType="application/doc+xml"/>'
            b'</Types>'
        )
        ct = ContentTypes.parse(xml)
        assert ct.content_type_for("word/document.xml") == "application/doc+xml"
        assert ct.content_type_for("word/styles.xml") == "application/xml"
        assert ct.has_override("/WORD/DOCUMENT.XML")

    def test_malformed_content_types_degrade_to_empty(self):
        ct = ContentTypes.parse(b"<not xml")
        assert ct.defaults == {} and ct.overrides == {}
        assert ct.content_type_for("word/document.xml") == ""


class TestPackage:
    def test_parts_content_types_and_kinds(self, kitchen_sink):
        with OpcPackage.open(kitchen_sink) as pkg:
            assert "word/document.xml" in pkg.parts
            document = pkg.part("word/document.xml")
            assert document.kind is PartKind.DOCUMENT
            assert "wordprocessingml.document.main+xml" in document.content_type
            assert pkg.total_bytes > 0

    def test_part_lookup_is_case_insensitive(self, kitchen_sink):
        with OpcPackage.open(kitchen_sink) as pkg:
            assert pkg.part("WORD/DOCUMENT.XML") is pkg.part("word/document.xml")
            assert pkg.has_part("/word/document.xml")

    def test_relationship_graph_resolves_targets(self, kitchen_sink):
        with OpcPackage.open(kitchen_sink) as pkg:
            root_rels = pkg.rels.for_source("")
            assert root_rels, "package-level relationships must be indexed"
            officedoc = [r for r in root_rels if r.reltype.endswith("/officeDocument")]
            assert officedoc and officedoc[0].resolved == "word/document.xml"
            assert "word/document.xml" in pkg.rels.referenced_parts()

    def test_external_relationship_has_no_resolved_target(self, kitchen_sink):
        with OpcPackage.open(kitchen_sink) as pkg:
            external = pkg.rels.external()
            assert external, "fixture ships an external hyperlink relationship"
            assert all(rel.resolved is None for rel in external)

    def test_by_id_finds_relationship(self, kitchen_sink):
        with OpcPackage.open(kitchen_sink) as pkg:
            rels = pkg.rels.for_source("word/document.xml")
            assert rels
            first = rels[0]
            assert pkg.rels.by_id("word/document.xml", first.r_id) == first
            assert pkg.rels.by_id("word/document.xml", "rIdNope") is None

    def test_story_parts_include_body_headers_and_notes(self, kitchen_sink):
        with OpcPackage.open(kitchen_sink) as pkg:
            story = [p.name for p in pkg.story_parts()]
            assert story[0] == "word/document.xml"
            assert any(n.startswith("word/header") for n in story)
            assert any(n.startswith("word/footnotes") for n in story)

    def test_nested_candidates_find_ole_bin(self, kitchen_sink):
        with OpcPackage.open(kitchen_sink) as pkg:
            candidates = [p.name for p in pkg.nested_candidates()]
            assert any(name.endswith(".bin") for name in candidates)

    def test_sha256_matches_read_bytes(self, kitchen_sink):
        import hashlib

        with OpcPackage.open(kitchen_sink) as pkg:
            part = pkg.part("word/document.xml")
            assert part.sha256 == hashlib.sha256(part.read()).hexdigest()

    def test_xml_cache_returns_same_object_and_respects_caps(self, kitchen_sink):
        with OpcPackage.open(kitchen_sink) as pkg:
            first = pkg.xml_of("word/document.xml")
            assert first is not None
            assert pkg.xml_of("word/document.xml") is first

        with OpcPackage.open(kitchen_sink, xml_part_max_bytes=0) as pkg:
            first = pkg.xml_of("word/document.xml")
            second = pkg.xml_of("word/document.xml")
            assert first is not None and second is not None
            assert first is not second, "cap of 0 must disable retention"

    def test_pinned_parts_forces_caching_past_the_part_cap(self, kitchen_sink):
        """N4: ``pinned_parts`` forces a part into the cache for the
        duration of the context regardless of ``xml_part_max_bytes``, so a
        multi-pass caller like ``build_inventory`` parses a large
        ``document.xml`` once instead of once per pass."""
        with OpcPackage.open(kitchen_sink, xml_part_max_bytes=0) as pkg:
            with pkg.pinned_parts(["word/document.xml"]):
                first = pkg.xml_of("word/document.xml")
                second = pkg.xml_of("word/document.xml")
                assert first is not None
                assert first is second, "pinned parts must be memoized within the context"
            # Outside the context, the part cap (0) applies again.
            third = pkg.xml_of("word/document.xml")
            fourth = pkg.xml_of("word/document.xml")
            assert third is not None and fourth is not None
            assert third is not fourth, "pinning must not leak past its context"

    def test_memoizable_parts_includes_story_settings_and_styles(self, kitchen_sink):
        with OpcPackage.open(kitchen_sink) as pkg:
            names = set(pkg.memoizable_parts())
        assert "word/document.xml" in names
        assert "word/settings.xml" in names
        assert "word/styles.xml" in names

    def test_media_bytes_are_never_cached(self, kitchen_sink, tmp_path):
        with OpcPackage.open(kitchen_sink) as pkg:
            # No media in the base fixture; assert the invariant structurally:
            # the only cache is the XML cache and non-XML parts never enter it.
            assert pkg.xml_of("word/embeddings/oleObject1.bin") is None
            assert pkg._xml_cache_used <= DEFAULT_XML_CACHE_BYTES
            assert not any(
                name.endswith(".bin") for name in pkg._xml_cache
            )

    def test_unreadable_or_missing_xml_returns_none(self, kitchen_sink):
        with OpcPackage.open(kitchen_sink) as pkg:
            assert pkg.xml_of("word/does-not-exist.xml") is None

    def test_xml_of_refuses_oversized_part_without_decompressing(self, tmp_path):
        """N2: a highly-compressible part whose *uncompressed* size exceeds
        ``xml_parse_max_bytes`` must be refused by ``ZipInfo.file_size``
        alone -- ``xml_of`` must never call ``ZipFile.read`` (which would
        fully inflate it) to find that out. Verified two ways: the parse is
        refused, and the part is recorded on ``oversized_xml_parts`` so a
        caller can report the condition rather than silently treating it as
        "nothing found"."""
        path = tmp_path / "bomb.docx"
        # ~10 MB decompressed, but highly repetitive so it compresses to a
        # few KB -- if the guard read the entry first, this would still be
        # fast; the point is that it must not read it at all.
        huge_xml = b"<a>" + b"x" * 10_000_000 + b"</a>"
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("[Content_Types].xml", b"<Types/>")
            zf.writestr("word/document.xml", huge_xml)

        with OpcPackage.open(path, xml_parse_max_bytes=1024) as pkg:
            assert pkg.xml_of("word/document.xml") is None
            assert pkg.oversized_xml_parts == ["word/document.xml"]
            # A bounded read of the same part is unaffected by the parse cap.
            assert pkg.read_head("word/document.xml", 3) == b"<a>"

        # The default cap (64 MiB) does not refuse this 10 MB part.
        with OpcPackage.open(path) as pkg:
            assert pkg.xml_of("word/document.xml") is not None
            assert pkg.oversized_xml_parts == []

    def test_xml_parse_max_bytes_env_override(self, tmp_path, monkeypatch):
        path = tmp_path / "small.docx"
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("[Content_Types].xml", b"<Types/>")
            zf.writestr("word/document.xml", b"<a>hi</a>")

        monkeypatch.setenv("MARCUT_OPC_XML_PARSE_MAX_BYTES", "1")
        with OpcPackage.open(path) as pkg:
            # N1: with a 1-byte cap, even ``[Content_Types].xml`` itself
            # (read at construction, via the same bounded reader) is over
            # the cap -- it is recorded first, at ``__init__`` time.
            assert "[Content_Types].xml" in pkg.oversized_xml_parts
            assert pkg.xml_of("word/document.xml") is None
            assert pkg.oversized_xml_parts == ["[Content_Types].xml", "word/document.xml"]

    def test_default_parse_cap_is_16_mib(self, tmp_path):
        """N2 review: lowered from 64 MiB -- the cap bounds compressed-part
        bytes, not the several-times-larger memory an lxml tree built from
        them costs, so a lower per-part default keeps that worst case in
        the tens of MB rather than hundreds."""
        path = tmp_path / "twenty_mb.docx"
        # ~20 MB decompressed, tiny on disk (highly repetitive).
        huge_xml = b"<a>" + b"x" * 20_000_000 + b"</a>"
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("[Content_Types].xml", b"<Types/>")
            zf.writestr("word/document.xml", huge_xml)

        with OpcPackage.open(path) as pkg:
            assert pkg.xml_of("word/document.xml") is None
            assert pkg.oversized_xml_parts == ["word/document.xml"]

    def test_total_parse_budget_refuses_a_part_that_fits_the_per_part_cap(self, tmp_path):
        """N2: ``MARCUT_OPC_XML_PARSE_TOTAL_MAX_BYTES`` bounds the sum of
        every part decompressed/parsed across the whole package, not just
        the largest one -- several parts each individually under the
        per-part cap can still add up to an unbounded total. Two 3 MB
        parts (each well under a 10 MB per-part cap) with a 4 MB total
        budget: the first is parsed and counted, the second is refused
        because it would push the running total over budget."""
        path = tmp_path / "two_parts.docx"
        part_bytes = b"<a>" + b"y" * 3_000_000 + b"</a>"
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("[Content_Types].xml", b"<Types/>")
            zf.writestr("word/document.xml", part_bytes)
            zf.writestr("word/settings.xml", part_bytes)

        with OpcPackage.open(
            path, xml_parse_max_bytes=10_000_000, xml_parse_total_max_bytes=4_000_000,
        ) as pkg:
            assert pkg.xml_of("word/document.xml") is not None
            assert pkg.xml_of("word/settings.xml") is None
            assert pkg.oversized_xml_parts == ["word/settings.xml"]

    def test_total_parse_budget_env_override(self, tmp_path, monkeypatch):
        path = tmp_path / "two_parts_env.docx"
        part_bytes = b"<a>" + b"z" * 3_000_000 + b"</a>"
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("[Content_Types].xml", b"<Types/>")
            zf.writestr("word/document.xml", part_bytes)
            zf.writestr("word/settings.xml", part_bytes)

        monkeypatch.setenv("MARCUT_OPC_XML_PARSE_TOTAL_MAX_BYTES", "4000000")
        with OpcPackage.open(path, xml_parse_max_bytes=10_000_000) as pkg:
            assert pkg.xml_of("word/document.xml") is not None
            assert pkg.xml_of("word/settings.xml") is None
            assert "word/settings.xml" in pkg.oversized_xml_parts

    def test_duplicate_entries_keep_last_and_are_reported(self, tmp_path):
        path = tmp_path / "dupes.docx"
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("[Content_Types].xml", b"<Types/>")
            zf.writestr("word/document.xml", b"<a>first</a>")
            zf.writestr("word/document.xml", b"<a>second</a>")
        with OpcPackage.open(str(path)) as pkg:
            assert pkg.duplicate_entry_names == ["word/document.xml"]
            assert b"second" in pkg.read_part("word/document.xml")

    def test_orphaned_and_dangling_detection(self, tmp_path):
        path = tmp_path / "orphan.docx"
        rels = (
            b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            b'<Relationship Id="rId1" Type="http://x/officeDocument" Target="word/document.xml"/>'
            b'</Relationships>'
        )
        doc = (
            b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
            b' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            b'<w:p r:id="rIdMissing"/></w:document>'
        )
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("[Content_Types].xml", b"<Types/>")
            zf.writestr("_rels/.rels", rels)
            zf.writestr("word/document.xml", doc)
            zf.writestr("word/media/orphan.png", b"\x89PNG\r\n\x1a\n")
        with OpcPackage.open(str(path)) as pkg:
            assert pkg.orphaned_parts() == ["word/media/orphan.png"]
            assert ("word/document.xml", "rIdMissing") in pkg.dangling_references()

    def test_from_bytes(self, kitchen_sink):
        data = Path(kitchen_sink).read_bytes()
        with OpcPackage.from_bytes(data) as pkg:
            assert pkg.has_part("word/document.xml")


class TestRReferences:
    def test_iter_covers_every_r_attribute(self):
        r = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
        attrs = " ".join(f'r:{local}="rId{i}"' for i, local in enumerate(
            ("id", "embed", "link", "pict", "href", "dm", "lo", "qs", "cs")
        ))
        root = _safe_fromstring(
            f'<root xmlns:r="{r}"><child {attrs}/></root>'.encode("utf-8")
        )
        found = {ref.attribute: ref.r_id for ref in iter_r_references(root)}
        assert found == {
            "id": "rId0", "embed": "rId1", "link": "rId2", "pict": "rId3",
            "href": "rId4", "dm": "rId5", "lo": "rId6", "qs": "rId7", "cs": "rId8",
        }

    def test_empty_values_are_skipped(self):
        r = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
        root = _safe_fromstring(f'<root xmlns:r="{r}"><c r:id=""/></root>'.encode("utf-8"))
        assert list(iter_r_references(root)) == []


class TestDiff:
    def test_diff_reports_added_removed_changed(self, tmp_path):
        before = tmp_path / "before.docx"
        after = tmp_path / "after.docx"
        with zipfile.ZipFile(before, "w") as zf:
            zf.writestr("[Content_Types].xml", b"<Types/>")
            zf.writestr("word/document.xml", b"<a>one</a>")
            zf.writestr("docProps/custom.xml", b"<props/>")
        with zipfile.ZipFile(after, "w") as zf:
            zf.writestr("[Content_Types].xml", b"<Types/>")
            zf.writestr("word/document.xml", b"<a>two but longer</a>")
            zf.writestr("word/settings.xml", b"<settings/>")
        with OpcPackage.open(str(before)) as pre, OpcPackage.open(str(after)) as post:
            result = diff_packages(pre, post)
        assert result["added"] == ["word/settings.xml"]
        assert result["removed"] == ["docProps/custom.xml"]
        assert [c["name"] for c in result["changed"]] == ["word/document.xml"]
        changed = result["changed"][0]
        assert changed["size_before"] == 10 and changed["size_after"] > 10

    def test_identical_packages_diff_empty(self, kitchen_sink):
        with OpcPackage.open(kitchen_sink) as pre, OpcPackage.open(kitchen_sink) as post:
            assert diff_packages(pre, post) == {"added": [], "removed": [], "changed": []}


def test_opc_never_imports_python_docx():
    """``opc/`` is pure zipfile/lxml -- importing it must not pull in python-docx."""
    script = textwrap.dedent(
        f"""
        import sys
        sys.path.insert(0, {SRC_PYTHON!r})
        import marcut.docx_pkg.opc  # noqa: F401
        assert "docx" not in sys.modules, sorted(m for m in sys.modules if m.startswith("docx"))
        """
    )
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
