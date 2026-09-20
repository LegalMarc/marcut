"""The legacy report groups, now derived from the inventory (P8).

``pipeline._read_metadata_values`` and the eighty-eight-row table it fed
are gone; ``legacy_report.legacy_groups_from_inventory`` derives the same
six groups from the probe registry's observations. These pin the parts of
that contract the HTML report depends on -- the group names, the row keys,
the four statuses, the summary arithmetic -- and the invariant that keeps
it from drifting again: every glossary key in the registry has a group,
and every group's key has a glossary entry.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from marcut import pipeline
from marcut.docx_pkg.probes.registry import REGISTRY
from marcut.legacy_report import (
    LEGACY_GROUP_BY_GLOSSARY_KEY,
    LEGACY_GROUP_ORDER,
    legacy_groups_from_inventory,
    legacy_summary_totals,
)
from marcut.report_html import _FIELD_GLOSSARY
from tests.docx_io_golden import fixtures as fx


@pytest.fixture(scope="module")
def kitchen_sink(tmp_path_factory) -> str:
    path = tmp_path_factory.mktemp("legacy_groups") / "kitchen_sink_v2.docx"
    fx.build_kitchen_sink_v2_docx(str(path))
    return str(path)


@pytest.fixture(scope="module")
def report(kitchen_sink, tmp_path_factory) -> dict:
    out = tmp_path_factory.mktemp("legacy_groups_report")
    ok, error, payload, _json_path, _html = pipeline.metadata_report_only(
        kitchen_sink, str(out / "report.json"), generate_html=False
    )
    assert ok, error
    return payload


class TestTheMapCannotDrift:
    def test_every_registry_glossary_key_has_a_group(self):
        """A probe whose glossary key has no group would be scrubbed and
        inventoried but invisible in the HTML report."""
        missing = sorted(
            probe.spec.glossary_key
            for probe in REGISTRY
            if probe.spec.glossary_key
            and probe.spec.glossary_key not in LEGACY_GROUP_BY_GLOSSARY_KEY
        )
        assert missing == []

    def test_every_grouped_key_has_a_glossary_entry(self):
        missing = sorted(
            key for key in LEGACY_GROUP_BY_GLOSSARY_KEY if key not in _FIELD_GLOSSARY
        )
        assert missing == []

    def test_every_group_named_is_one_of_the_six(self):
        assert set(LEGACY_GROUP_BY_GLOSSARY_KEY.values()) <= set(LEGACY_GROUP_ORDER)


class TestTheRenderedShape:
    def test_the_six_groups_are_all_present_and_named_as_before(self, report):
        assert list(report["groups"]) == list(LEGACY_GROUP_ORDER)

    def test_every_row_has_the_four_legacy_keys(self, report):
        for group, rows in report["groups"].items():
            assert rows, f"{group} is empty on the kitchen sink"
            for row in rows:
                assert set(row) == {"field", "before", "after", "status"}, group
                assert row["status"] in {
                    "cleaned", "unchanged", "preserved", "observed"
                }

    def test_rows_are_ordered_by_the_map(self, report):
        for group, rows in report["groups"].items():
            expected = [
                key for key, name in LEGACY_GROUP_BY_GLOSSARY_KEY.items()
                if name == group
            ]
            fields = [row["field"] for row in rows]
            assert fields == [key for key in expected if key in set(fields)]

    def test_the_report_type_and_summary_keys_are_unchanged(self, report):
        summary = report["summary"]
        assert summary["report_type"] == "metadata_only"
        for key in (
            "total_cleaned", "total_preserved", "total_unchanged",
            "scrub_datetime", "file_name", "input_sha256", "metadata_preset",
        ):
            assert key in summary

    def test_a_surface_the_document_does_not_have_earns_no_row(self, report):
        """The legacy table emitted a row for every field whether or not
        the document carried the surface, so most of its "unchanged" rows
        said only that the document had no VBA project."""
        fields = {row["field"] for rows in report["groups"].values() for row in rows}
        assert "VBA Macros" not in fields
        assert "Digital Signatures" not in fields
        assert "Ink Annotations" not in fields


class TestSummaryArithmetic:
    def test_the_totals_count_every_row_once(self):
        groups = {
            "App Properties": [
                {"field": "a", "before": 1, "after": None, "status": "cleaned"},
                {"field": "b", "before": 1, "after": 1, "status": "unchanged"},
            ],
            "Core Properties": [
                {"field": "c", "before": 1, "after": 1, "status": "preserved"},
                {"field": "d", "before": 1, "after": 2, "status": "observed"},
            ],
        }
        totals = legacy_summary_totals(groups)
        assert totals == {
            "total_cleaned": 1, "total_preserved": 2, "total_unchanged": 1,
        }

    def test_a_scrub_reports_what_it_cleaned(self, kitchen_sink, tmp_path):
        output = tmp_path / "scrubbed.docx"
        ok, error, payload = pipeline.scrub_metadata_only(
            kitchen_sink, str(output)
        )
        assert ok, error
        summary = payload["summary"]
        assert summary["report_type"] == "scrub"
        assert summary["total_cleaned"] > 0
        rows = sum(len(r) for r in payload["groups"].values())
        assert (
            summary["total_cleaned"]
            + summary["total_preserved"]
            + summary["total_unchanged"]
        ) == rows


class TestAMultiSettingProbeResolvesItsSetting:
    """P8-F1: ``ProbeSpec.setting`` is ``None`` when a probe owns several.

    ``media.image_metadata`` owns ``clean_image_exif`` and
    ``replace_unparseable_media``, so every one of its observations used to
    reach the report with no setting at all -- and a row with no setting
    reads as "nothing asked for this", which made a scrub that really did
    strip the Exif report ``observed`` and count towards
    ``total_preserved``. The finding names its own governing setting now.
    """

    @pytest.fixture()
    def scrubbed_report(self, kitchen_sink, tmp_path, monkeypatch) -> dict:
        out = tmp_path
        monkeypatch.setenv("MARCUT_METADATA_PRESET", "maximum")
        ok, error, payload = pipeline.scrub_metadata_only(
            kitchen_sink, str(out / "scrubbed.docx")
        )
        assert ok, error
        return payload

    def _exif_row(self, report: dict) -> dict:
        rows = [
            row
            for rows in report["groups"].values()
            for row in rows
            if row["field"] == "Image EXIF Data"
        ]
        assert rows, "the kitchen sink carries a JPEG with Exif and an ICC profile"
        return rows[0]

    def test_the_exif_row_is_cleaned_not_observed(self, scrubbed_report):
        assert self._exif_row(scrubbed_report)["status"] == "cleaned"

    def test_it_is_not_counted_as_preserved(self, scrubbed_report):
        preserved = [
            row
            for rows in scrubbed_report["groups"].values()
            for row in rows
            if row["status"] in ("preserved", "observed")
        ]
        assert "Image EXIF Data" not in [row["field"] for row in preserved]
        assert scrubbed_report["summary"]["total_preserved"] == len(preserved)


class TestStatusDerivation:
    @pytest.mark.parametrize("action,enabled,expected", [
        ("removed", True, "cleaned"),
        ("replaced", True, "cleaned"),
        ("anonymized", True, "cleaned"),
        ("preserved", True, "unchanged"),
        ("failed", True, "unchanged"),
        ("preserved", False, "preserved"),
        ("report_only", None, "preserved"),
        ("introduced", False, "observed"),
    ])
    def test_the_truth_table_matches_the_hardcoded_loop(
        self, action, enabled, expected
    ):
        from marcut.legacy_report import _row_status

        assert _row_status(action, enabled) == expected

    def test_a_not_present_observation_earns_no_row(self):
        class _Observation:
            glossary_key = "Author"
            probe_id = "docprops.core.creator"
            action = "not_present"
            setting_enabled = True
            before = None
            after = None

        class _Inventory:
            observations = [_Observation()]
            timeline: list = []

        groups = legacy_groups_from_inventory(_Inventory())
        assert all(rows == [] for rows in groups.values())


class TestTheHtmlReportStillRenders:
    def test_the_rendered_page_carries_every_group_and_row(
        self, kitchen_sink, tmp_path
    ):
        from marcut.report_html import generate_report_from_json_file

        json_path = tmp_path / "report.json"
        ok, error, payload, _json, _html = pipeline.metadata_report_only(
            kitchen_sink, str(json_path), generate_html=False
        )
        assert ok, error
        html_path = generate_report_from_json_file(str(json_path))
        assert html_path and Path(html_path).exists()
        html = Path(html_path).read_text(encoding="utf-8")
        for group in LEGACY_GROUP_ORDER:
            assert group in html, group
        import html as html_module

        for rows in payload["groups"].values():
            for row in rows:
                assert html_module.escape(row["field"]) in html, row["field"]
