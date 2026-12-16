"""Batch-scoped identifier lineage (metadata coverage gap E)."""

from __future__ import annotations

import ast
import json
import os
import zipfile
from pathlib import Path

import pytest
from pydantic import ValidationError

from marcut.docx_pkg import lineage
from marcut.docx_pkg.lineage import LineageEntry, compare_correlation_ids
from marcut.inventory_schema import FileRef, Lineage, MetadataInventory
from marcut.pipeline import apply_batch_lineage, metadata_report_only
from marcut.report_schema import ScrubReport

from tests.docx_io_golden import fixtures as fx


def _ref(name: str, sha: str | None) -> FileRef:
    return FileRef(file_name=name, sha256=sha)


class TestPureComparison:
    def test_the_module_imports_no_io_settings_or_environment(self):
        """Invariant 1: the comparison cannot open a file, read a store or
        see a previous run, by construction."""
        source = Path(lineage.__file__).read_text(encoding="utf-8")
        tree = ast.parse(source)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add(node.module or "")
        assert imported <= {"__future__", "dataclasses", "typing", "inventory_schema", "marcut.inventory_schema"}, imported
        for forbidden in ("os", "io", "zipfile", "json", "pipeline", "inventory", "settings", "MetadataInventoryStore"):
            assert forbidden not in imported

    def test_exact_case_folded_matches_are_symmetric(self):
        a = LineageEntry(_ref("a.docx", "1"), [("document_guid", "{ABC}"), ("tenant_id", "T1")])
        b = LineageEntry(_ref("b.docx", "2"), [("document_guid", "{abc}")])
        la, lb = compare_correlation_ids([a, b], "batch")
        assert [s.kind for s in la.shared] == ["document_guid"]
        assert [s.kind for s in lb.shared] == ["document_guid"]
        assert la.shared[0].meaning.value == "same_origin" and la.shared[0].strength.value == "strong"
        assert {d.file_name for d in la.shared[0].documents} == {"a.docx", "b.docx"}
        assert {d.file_name for d in lb.shared[0].documents} == {"a.docx", "b.docx"}
        assert la.compared_with == [_ref("b.docx", "2")] and lb.compared_with == [_ref("a.docx", "1")]

    def test_identical_files_are_listed_not_compared(self):
        a = LineageEntry(_ref("a.docx", "same"), [("document_guid", "{X}")])
        copy = LineageEntry(_ref("copy.docx", "same"), [("document_guid", "{X}")])
        la, lc = compare_correlation_ids([a, copy], "batch")
        assert la.same_file == [_ref("copy.docx", "same")] and la.compared_with == []
        assert la.shared == [] and lc.shared == []

    def test_v2_kinds_are_not_compared(self):
        a = LineageEntry(_ref("a.docx", "1"), [("list_nsid", "00000001"), ("theme_family_id", "{T}")])
        b = LineageEntry(_ref("b.docx", "2"), [("list_nsid", "00000001"), ("theme_family_id", "{T}")])
        la, _ = compare_correlation_ids([a, b], "batch")
        assert la.shared == []

    def test_an_unknown_kind_is_reported_weak_never_dropped(self):
        a = LineageEntry(_ref("a.docx", "1"), [("brand_new_kind", "v")])
        b = LineageEntry(_ref("b.docx", "2"), [("brand_new_kind", "V")])
        la, _ = compare_correlation_ids([a, b], "batch")
        assert la.shared[0].meaning.value == "same_tools" and la.shared[0].strength.value == "weak"

    def test_truncation_is_carried_both_ways(self):
        a = LineageEntry(_ref("a.docx", "1"), [], truncated=True)
        b = LineageEntry(_ref("b.docx", "2"), [])
        la, lb = compare_correlation_ids([a, b], "batch")
        assert la.truncated is True and lb.truncated is False
        assert lb.truncated_elsewhere == [_ref("a.docx", "1")]

    def test_strong_entries_sort_first(self):
        ids = [("ole_clsid", "{C}"), ("document_guid", "{D}"), ("rsid", "00AA")]
        la, _ = compare_correlation_ids(
            [LineageEntry(_ref("a.docx", "1"), ids), LineageEntry(_ref("b.docx", "2"), ids)], "b"
        )
        assert [s.strength.value for s in la.shared] == ["strong", "moderate", "weak"]

    def test_every_kind_the_probes_emit_has_a_row_or_is_deferred(self):
        emitted = {
            "rsid_root", "rsid", "document_guid", "sharepoint_document_id",
            "sharepoint_content_type", "sharepoint_activity", "tenant_id",
            "sensitivity_label_id", "list_nsid", "list_tmpl", "theme_family_id",
            "theme_family_vid", "doc_part_guid", "custom_xml_schema",
            "custom_xml_item_id", "comment_durable_id", "ole_clsid",
            "ole_revision_number", "chartex_series_id",
        }
        assert emitted <= set(lineage.MEANING_BY_KIND) | lineage.V2_KINDS

    def test_the_schema_accepts_and_rejects(self):
        la, _ = compare_correlation_ids(
            [LineageEntry(_ref("a.docx", "1"), [("rsid", "1")]), LineageEntry(_ref("b.docx", "2"), [("rsid", "1")])], "b"
        )
        Lineage.model_validate(la.model_dump(mode="json"))
        with pytest.raises(ValidationError):
            Lineage.model_validate({"batch_id": "x", "unexpected": 1})


@pytest.fixture(scope="module")
def two_reports(tmp_path_factory, monkeypatch_module=None):
    """Two inspect reports of two documents that share every identifier
    (the same fixture, saved twice with one visible difference so the
    sha256 differs) plus one duplicate of the first."""
    root = tmp_path_factory.mktemp("lineage")
    first = root / "first.docx"
    fx.build_kitchen_sink_v2_docx(str(first))
    second = root / "second.docx"
    data = bytearray(first.read_bytes())
    second.write_bytes(bytes(data))
    with zipfile.ZipFile(str(second)) as zin:
        entries = {i.filename: zin.read(i.filename) for i in zin.infolist()}
    entries["word/document.xml"] = entries["word/document.xml"].replace(b"Plain paragraph", b"Other paragraph", 1)
    with zipfile.ZipFile(str(second), "w", zipfile.ZIP_DEFLATED) as zout:
        for name, blob in entries.items():
            zout.writestr(name, blob)
    twin = root / "twin.docx"
    twin.write_bytes(first.read_bytes())
    os.environ["MARCUT_INVENTORY_V2"] = "1"
    paths = []
    for doc in (first, second, twin):
        report = root / f"{doc.stem}_report.json"
        ok, error, _r, json_path, html_path = metadata_report_only(str(doc), str(report), generate_html=True)
        assert ok, error
        paths.append(json_path)
    return root, paths


class TestApplyBatchLineage:
    def test_every_report_gains_the_same_lineage(self, two_reports):
        _root, paths = two_reports
        ok, error, summary = apply_batch_lineage(paths, batch_id="batch-test")
        assert ok, error
        assert sorted(summary["rewritten"]) == sorted(os.path.basename(p) for p in paths)
        assert summary["shared_identifiers"] > 0
        loaded = [json.load(open(p, encoding="utf-8")) for p in paths]
        lineages = [r["inventory"]["lineage"] for r in loaded]
        assert {entry["batch_id"] for entry in lineages} == {"batch-test"}
        first, second, twin = lineages
        # first and twin are the same bytes: listed, not compared.
        assert [d["file_name"] for d in first["same_file"]] == ["twin.docx"]
        assert [d["file_name"] for d in first["compared_with"]] == ["second.docx"]
        assert {s["kind"] for s in first["shared"]} >= {"document_guid"}
        # Symmetry: second sees the same shared kinds as first.
        assert {(s["kind"], s["value"]) for s in second["shared"]} == {(s["kind"], s["value"]) for s in first["shared"]}
        for report in loaded:
            ScrubReport.model_validate(report)
            MetadataInventory.model_validate(report["inventory"])

    def test_the_json_is_private_and_the_html_twin_is_untouched(self, two_reports):
        _root, paths = two_reports
        html_before = {p: Path(os.path.splitext(p)[0] + ".html").read_bytes() for p in paths}
        apply_batch_lineage(paths, batch_id="batch-html")
        for path in paths:
            assert oct(os.stat(path).st_mode & 0o777) == "0o600"
            assert Path(os.path.splitext(path)[0] + ".html").read_bytes() == html_before[path]

    def test_partners_carry_byte_identical_entries(self):
        a = LineageEntry(_ref("a.docx", "1"), [("document_guid", "{ABC}")])
        b = LineageEntry(_ref("b.docx", "2"), [("document_guid", "{abc}")])
        la, lb = compare_correlation_ids([a, b], "batch")
        assert la.shared[0].model_dump() == lb.shared[0].model_dump()
        assert la.shared[0].value == "{ABC}"

    def test_a_scrub_shaped_report_is_rewritten_too(self, tmp_path, monkeypatch):
        """The Scrub Metadata batch rewrites the dict ``scrub_metadata_only``
        returns, written verbatim by the app: groups, before/after, all."""
        from marcut.pipeline import scrub_metadata_only

        monkeypatch.setenv("MARCUT_INVENTORY_V2", "1")
        monkeypatch.setenv("MARCUT_METADATA_PRESET", "balanced")
        paths = []
        for name in ("one", "two"):
            src = tmp_path / f"{name}.docx"
            fx.build_kitchen_sink_v2_docx(str(src))
            if name == "two":
                data = src.read_bytes().replace(b"Plain paragraph", b"Other paragraph", 1)
                src.write_bytes(data)
            ok, error, report = scrub_metadata_only(str(src), str(tmp_path / f"{name}_scrubbed.docx"))
            assert ok, error
            report_path = tmp_path / f"{name}_scrub_report.json"
            report_path.write_text(json.dumps(report, indent=2, sort_keys=True))
            paths.append(str(report_path))
        ok, error, summary = apply_batch_lineage(paths, batch_id="scrub-batch")
        assert ok, error
        assert len(summary["rewritten"]) == 2
        for path in paths:
            report = json.load(open(path, encoding="utf-8"))
            ScrubReport.model_validate(report)
            assert report["inventory"]["lineage"]["batch_id"] == "scrub-batch"
            assert report["groups"]

    def test_a_failed_write_restores_the_partners(self, two_reports, monkeypatch):
        import marcut.pipeline as pipeline_module

        _root, paths = two_reports
        before = [Path(p).read_bytes() for p in paths]
        calls = {"n": 0}
        real = pipeline_module.write_json_file

        def flaky(path, data):
            calls["n"] += 1
            if calls["n"] == 2:
                raise OSError("disk full")
            real(path, data)

        monkeypatch.setattr(pipeline_module, "write_json_file", flaky)
        ok, error, summary = apply_batch_lineage(paths, batch_id="failing")
        assert ok is False and "disk full" in error
        assert summary["rewritten"] == []
        assert [Path(p).read_bytes() for p in paths] == before
        assert not [p for p in Path(paths[0]).parent.iterdir() if p.name.startswith(".")]
        for p in paths:
            assert oct(os.stat(p).st_mode & 0o777) == "0o600"

    def test_a_single_report_is_not_compared(self, two_reports):
        _root, paths = two_reports
        ok, error, summary = apply_batch_lineage(paths[:1])
        assert ok and error == "" and summary["rewritten"] == []
        assert "fewer than two" in summary["reason"]

    def test_an_unreadable_report_is_skipped_and_named(self, two_reports, tmp_path):
        _root, paths = two_reports
        bogus = tmp_path / "bogus_report.json"
        bogus.write_text("not json")
        ok, error, summary = apply_batch_lineage(paths[:2] + [str(bogus)], batch_id="b")
        assert ok, error
        assert [s["path"] for s in summary["skipped"]] == ["bogus_report.json"]
        lineage_ = json.load(open(paths[0], encoding="utf-8"))["inventory"]["lineage"]
        assert [d["file_name"] for d in lineage_["skipped"]] == ["bogus_report.json"]
