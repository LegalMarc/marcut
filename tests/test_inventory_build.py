"""Tests for ``marcut.docx_pkg.inventory.build_inventory`` and its pipeline wiring.

Covers inspect and scrub modes on the kitchen-sink fixture, before/after
pairing and action derivation, the size budgets and their truncation flags,
and the ``MARCUT_INVENTORY_V2`` gate on report emission.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from marcut.docx_pkg.document import DocxMap
from marcut.docx_pkg.inventory import (
    INVENTORY_ENV_FLAG,
    Budgets,
    build_inventory,
    inventory_enabled,
)
from marcut.docx_pkg.probes.base import Action as ProbeAction
from marcut.docx_pkg.probes.base import ScrubAction
from marcut.docx_pkg.settings import MetadataCleaningSettings
from marcut.inventory_schema import Action, InventoryMode, MetadataInventory, Severity

from tests.docx_io_golden import fixtures as fx


@pytest.fixture(scope="module")
def kitchen_sink(tmp_path_factory) -> str:
    path = tmp_path_factory.mktemp("inv") / "kitchen_sink.docx"
    fx.build_kitchen_sink_docx(str(path))
    return str(path)


@pytest.fixture()
def scrubbed(tmp_path, kitchen_sink):
    """Scrub the fixture with default settings; return (input, output, actions)."""
    output = tmp_path / "scrubbed.docx"
    dm = DocxMap.load(kitchen_sink)
    settings = MetadataCleaningSettings()
    dm.harden_document(settings=settings)
    dm.scrub_metadata(settings)
    dm.save(str(output))
    return kitchen_sink, str(output), dm.scrub_actions, settings


@pytest.fixture(autouse=True)
def _clean_inventory_env(monkeypatch):
    monkeypatch.delenv(INVENTORY_ENV_FLAG, raising=False)
    for name in (
        "MARCUT_INVENTORY_MAX_OBSERVATIONS", "MARCUT_INVENTORY_MAX_SAMPLES",
        "MARCUT_INVENTORY_MAX_PARTS", "MARCUT_INVENTORY_MAX_TIMELINE",
        "MARCUT_INVENTORY_MAX_BYTES",
    ):
        monkeypatch.delenv(name, raising=False)


class TestInspectMode:
    def test_builds_a_valid_inventory(self, kitchen_sink):
        inventory = build_inventory(kitchen_sink, None, MetadataCleaningSettings(), mode="inspect")
        MetadataInventory.model_validate(inventory.model_dump(mode="json"))
        assert inventory.inventory_version == 2
        assert inventory.mode is InventoryMode.INSPECT
        assert inventory.document.output is None

    def test_observations_are_sorted_and_uniquely_identified(self, kitchen_sink):
        inventory = build_inventory(kitchen_sink, None, MetadataCleaningSettings(), mode="inspect")
        assert inventory.observations
        ids = [obs.id for obs in inventory.observations]
        assert ids == sorted(ids)
        assert len(ids) == len(set(ids))
        severities = [obs.severity.value for obs in inventory.observations]
        assert severities.index("critical") < severities.index("info")

    def test_inspect_mode_actions_are_report_only(self, kitchen_sink):
        inventory = build_inventory(kitchen_sink, None, MetadataCleaningSettings(), mode="inspect")
        assert {obs.action for obs in inventory.observations} == {Action.REPORT_ONLY}

    def test_core_author_is_observed_with_an_identity(self, kitchen_sink):
        inventory = build_inventory(kitchen_sink, None, MetadataCleaningSettings(), mode="inspect")
        author = next(o for o in inventory.observations if o.probe_id == "docprops.core.creator")
        assert author.before == "Golden Fixture Author"
        assert author.setting == "clean_author"
        assert author.setting_enabled is True
        assert author.identity_refs
        identity = next(i for i in inventory.identities if i.id == author.identity_refs[0])
        assert identity.value == "Golden Fixture Author"

    def test_timeline_events_are_parsed_and_sorted(self, kitchen_sink):
        inventory = build_inventory(kitchen_sink, None, MetadataCleaningSettings(), mode="inspect")
        assert inventory.timeline
        created = [e for e in inventory.timeline if e.kind.value == "created"]
        assert created and created[0].ts_iso and created[0].tz_known

    def test_locations_are_collected_with_derivations(self, kitchen_sink):
        inventory = build_inventory(kitchen_sink, None, MetadataCleaningSettings(), mode="inspect")
        values = {loc.value for loc in inventory.locations}
        assert any(v.startswith("https://") for v in values)

    def test_software_fingerprint_and_package(self, kitchen_sink):
        inventory = build_inventory(kitchen_sink, None, MetadataCleaningSettings(), mode="inspect")
        fingerprint = inventory.software_fingerprint
        assert fingerprint.application
        assert fingerprint.zip_producer["create_systems"]
        assert inventory.package.pre.part_count == len(inventory.package.pre.parts)
        assert all(part.sha256 for part in inventory.package.pre.parts)
        assert inventory.package.post is None
        assert inventory.diff is None

    def test_later_phase_sections_are_empty_but_present(self, kitchen_sink):
        inventory = build_inventory(kitchen_sink, None, MetadataCleaningSettings(), mode="inspect")
        assert inventory.sessions is None
        assert inventory.residuals == []
        assert inventory.integrity is None
        assert inventory.content_leakage == []
        assert inventory.correlation_ids == []


class TestScrubMode:
    def test_pairs_before_and_after(self, scrubbed):
        input_path, output_path, actions, settings = scrubbed
        inventory = build_inventory(
            input_path, output_path, settings, mode="scrub", actions=actions
        )
        assert inventory.mode is InventoryMode.SCRUB
        assert inventory.document.output == output_path
        author = next(o for o in inventory.observations if o.probe_id == "docprops.core.creator")
        assert author.before == "Golden Fixture Author"
        assert author.after is None
        assert author.action is Action.REMOVED

    def test_package_post_and_diff_are_populated(self, scrubbed):
        input_path, output_path, actions, settings = scrubbed
        inventory = build_inventory(
            input_path, output_path, settings, mode="scrub", actions=actions
        )
        assert inventory.package.post is not None
        assert inventory.diff is not None
        assert inventory.diff.removed, "a default scrub removes parts"

    def test_preserved_when_setting_is_off(self, scrubbed, tmp_path, kitchen_sink):
        settings = MetadataCleaningSettings.from_preset("none")
        output = tmp_path / "untouched.docx"
        dm = DocxMap.load(kitchen_sink)
        dm.scrub_metadata(settings)
        dm.save(str(output))
        inventory = build_inventory(
            kitchen_sink, str(output), settings, mode="scrub", actions=dm.scrub_actions
        )
        author = next(o for o in inventory.observations if o.probe_id == "docprops.core.creator")
        assert author.setting_enabled is False
        assert author.action is Action.PRESERVED

    def test_scrub_no_effect_warning_fires(self, scrubbed, tmp_path, kitchen_sink):
        """A setting that is on but leaves the surface unchanged must say so."""
        settings = MetadataCleaningSettings.from_preset("none")
        output = tmp_path / "noop.docx"
        dm = DocxMap.load(kitchen_sink)
        dm.scrub_metadata(settings)
        dm.save(str(output))
        # Flip a setting on only for the report, so before == after with it enabled.
        settings.clean_author = True
        inventory = build_inventory(
            kitchen_sink, str(output), settings, mode="scrub", actions=dm.scrub_actions
        )
        codes = [w["code"] for w in inventory.warnings]
        assert "SCRUB_NO_EFFECT" in codes

    def test_failed_action_from_the_scrub_trail(self, kitchen_sink, tmp_path):
        output = tmp_path / "copy.docx"
        output.write_bytes(Path(kitchen_sink).read_bytes())
        actions = [ScrubAction("docprops.core.creator", ProbeAction.FAILED, "docProps/core.xml")]
        inventory = build_inventory(
            kitchen_sink, str(output), MetadataCleaningSettings(), mode="scrub", actions=actions
        )
        author = next(o for o in inventory.observations if o.probe_id == "docprops.core.creator")
        assert author.action is Action.FAILED

    def test_missing_output_degrades_to_input_only(self, kitchen_sink, tmp_path):
        inventory = build_inventory(
            kitchen_sink, str(tmp_path / "never-written.docx"),
            MetadataCleaningSettings(), mode="scrub",
        )
        assert inventory.package.post is None
        assert inventory.diff is None


class TestBudgets:
    def test_defaults(self, monkeypatch):
        budgets = Budgets()
        assert budgets.max_observations == 5000
        assert budgets.max_samples == 20
        assert budgets.max_bytes == 4 * 1024 * 1024

    def test_env_overrides(self, monkeypatch):
        monkeypatch.setenv("MARCUT_INVENTORY_MAX_OBSERVATIONS", "7")
        monkeypatch.setenv("MARCUT_INVENTORY_MAX_SAMPLES", "2")
        budgets = Budgets()
        assert budgets.max_observations == 7 and budgets.max_samples == 2

    def test_invalid_env_falls_back_to_default(self, monkeypatch):
        monkeypatch.setenv("MARCUT_INVENTORY_MAX_PARTS", "not-a-number")
        assert Budgets().max_parts == 2000

    def test_observation_truncation_sets_the_flag_and_warns(self, kitchen_sink, monkeypatch):
        monkeypatch.setenv("MARCUT_INVENTORY_MAX_OBSERVATIONS", "3")
        inventory = build_inventory(kitchen_sink, None, MetadataCleaningSettings(), mode="inspect")
        assert len(inventory.observations) == 3
        assert inventory.observations_truncated is True
        assert "INVENTORY_OBSERVATIONS_TRUNCATED" in [w["code"] for w in inventory.warnings]

    def test_part_truncation_warns(self, kitchen_sink, monkeypatch):
        monkeypatch.setenv("MARCUT_INVENTORY_MAX_PARTS", "2")
        inventory = build_inventory(kitchen_sink, None, MetadataCleaningSettings(), mode="inspect")
        assert len(inventory.package.pre.parts) == 2
        assert inventory.package.pre.parts_truncated is True
        assert "INVENTORY_PARTS_TRUNCATED" in [w["code"] for w in inventory.warnings]

    def test_sample_cap_is_applied(self, kitchen_sink, monkeypatch):
        monkeypatch.setenv("MARCUT_INVENTORY_MAX_SAMPLES", "1")
        inventory = build_inventory(kitchen_sink, None, MetadataCleaningSettings(), mode="inspect")
        assert all(len(obs.samples) <= 1 for obs in inventory.observations)

    def test_byte_budget_drops_zip_metadata_first(self, kitchen_sink, monkeypatch):
        monkeypatch.setenv("MARCUT_INVENTORY_MAX_BYTES", "1")
        inventory = build_inventory(kitchen_sink, None, MetadataCleaningSettings(), mode="inspect")
        codes = [w["code"] for w in inventory.warnings]
        assert "INVENTORY_BUDGET_DROPPED_ZIP_METADATA" in codes
        assert all(part.zip == {} for part in inventory.package.pre.parts)
        assert all(obs.samples == [] for obs in inventory.observations)
        assert all(
            obs.severity in (Severity.CRITICAL, Severity.HIGH, Severity.MEDIUM)
            for obs in inventory.observations
        )

    def test_timeline_cap_warns(self, kitchen_sink, monkeypatch):
        monkeypatch.setenv("MARCUT_INVENTORY_MAX_TIMELINE", "1")
        inventory = build_inventory(kitchen_sink, None, MetadataCleaningSettings(), mode="inspect")
        assert len(inventory.timeline) <= 1
        assert "INVENTORY_TIMELINE_TRUNCATED" in [w["code"] for w in inventory.warnings]


class TestGating:
    def test_flag_helper(self, monkeypatch):
        assert inventory_enabled() is False
        monkeypatch.setenv(INVENTORY_ENV_FLAG, "1")
        assert inventory_enabled() is True
        monkeypatch.setenv(INVENTORY_ENV_FLAG, "off")
        assert inventory_enabled() is False

    def test_report_omits_inventory_when_unset(self, kitchen_sink, tmp_path):
        from marcut import pipeline

        report_path = tmp_path / "report.json"
        ok, error, report, _json_path, _html = pipeline.metadata_report_only(
            kitchen_sink, str(report_path), generate_html=False
        )
        assert ok, error
        assert "inventory" not in report
        assert report["inventory_version"] == 2
        assert json.loads(report_path.read_text())["inventory_version"] == 2

    def test_report_includes_inventory_when_set(self, kitchen_sink, tmp_path, monkeypatch):
        from marcut import pipeline

        monkeypatch.setenv(INVENTORY_ENV_FLAG, "1")
        report_path = tmp_path / "report.json"
        ok, error, report, _json_path, _html = pipeline.metadata_report_only(
            kitchen_sink, str(report_path), generate_html=False
        )
        assert ok, error
        inventory = report["inventory"]
        assert inventory["mode"] == "inspect"
        assert inventory["observations"]
        MetadataInventory.model_validate(inventory)
        assert json.loads(report_path.read_text())["inventory"]["inventory_version"] == 2

    def test_scrub_only_report_includes_inventory_when_set(self, kitchen_sink, tmp_path, monkeypatch):
        from marcut import pipeline

        monkeypatch.setenv(INVENTORY_ENV_FLAG, "1")
        monkeypatch.setenv("MARCUT_METADATA_PRESET", "maximum")
        output = tmp_path / "scrubbed.docx"
        ok, error, report = pipeline.scrub_metadata_only(kitchen_sink, str(output))
        assert ok, error
        inventory = report["inventory"]
        assert inventory["mode"] == "scrub"
        assert inventory["document"]["preset"] == "maximum"
        assert inventory["package"]["post"] is not None

    def test_inventory_failure_is_a_warning_not_a_crash(self, tmp_path, monkeypatch):
        from marcut import pipeline

        monkeypatch.setenv(INVENTORY_ENV_FLAG, "1")
        report: dict = {"summary": {}, "groups": {}}
        pipeline._attach_inventory(
            report,
            input_path=str(tmp_path / "missing.docx"),
            output_path=None,
            settings=MetadataCleaningSettings(),
            mode="inspect",
        )
        assert "inventory" not in report
        assert report["warnings"][0]["code"] == "INVENTORY_BUILD_FAILED"
