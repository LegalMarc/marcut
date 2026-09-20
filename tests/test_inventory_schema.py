"""Tests for the v2 metadata-inventory contract (``marcut.inventory_schema``).

Pins the invariants the Swift mirror depends on: the frozen version number,
strict-vs-permissive model config, enum membership, observation ordering, and
``ScrubReport``'s backward compatibility with reports that carry no inventory.
"""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from marcut import inventory_schema as inv
from marcut.report_schema import ScrubReport


def _minimal_inventory(**overrides) -> dict:
    payload = {
        "mode": "inspect",
        "document": {
            "input": {"file_name": "in.docx"},
            "generated_at": "2026-09-19T00:00:00Z",
        },
        "package": {"pre": {"parts": [], "part_count": 0, "total_bytes": 0}},
    }
    payload.update(overrides)
    return payload


class TestVersion:
    def test_version_is_frozen_at_two(self):
        assert inv.INVENTORY_VERSION == 2
        model = inv.MetadataInventory.model_validate(_minimal_inventory())
        assert model.inventory_version == 2


class TestModelConfig:
    def test_inventory_and_package_part_allow_extra(self):
        model = inv.MetadataInventory.model_validate(
            _minimal_inventory(future_section={"a": 1})
        )
        assert model.future_section == {"a": 1}
        part = inv.PackagePart.model_validate(
            {"name": "word/document.xml", "unknown_future": True}
        )
        assert part.unknown_future is True

    @pytest.mark.parametrize("model,payload", [
        (inv.Observation, {
            "id": "obs_000001", "probe_id": "p", "surface": "s",
            "category": "identity", "severity": "high", "action": "preserved",
            "extra_key": 1,
        }),
        (inv.Identity, {
            "id": "id_1", "kind": "person", "value": "A", "normalized": "a",
            "extra_key": 1,
        }),
        (inv.Locator, {"kind": "xpath", "value": "/w:document", "extra_key": 1}),
        (inv.TimelineEvent, {"id": "t1", "ts_raw": "x", "extra_key": 1}),
        (inv.Location, {"id": "l1", "value": "/Users/a", "extra_key": 1}),
        (inv.PackageDiff, {"added": [], "extra_key": 1}),
        (inv.Integrity, {"ok": True, "extra_key": 1}),
        (inv.Residual, {"id": "r1", "token_class": "name", "token": "A", "extra_key": 1}),
    ])
    def test_leaf_models_forbid_extra(self, model, payload):
        with pytest.raises(ValidationError):
            model.model_validate(payload)


class TestEnums:
    def test_categories(self):
        assert {c.value for c in inv.Category} == {
            "identity", "timestamps", "locations_paths", "organization",
            "software_device", "content_leakage", "correlation_ids", "container",
        }

    def test_severities_and_order(self):
        assert [s.value for s in inv.Severity] == [
            "critical", "high", "medium", "low", "info"
        ]
        assert inv.SEVERITY_ORDER["critical"] < inv.SEVERITY_ORDER["info"]
        assert set(inv.SEVERITY_ORDER) == {s.value for s in inv.Severity}

    def test_actions(self):
        assert {a.value for a in inv.Action} == {
            "removed", "replaced", "anonymized", "preserved", "report_only",
            "unsupported", "failed", "introduced", "not_present",
        }

    def test_locator_kinds(self):
        assert {k.value for k in inv.LocatorKind} == {
            "zip_entry", "xpath", "attribute", "byte_range", "cfb_stream",
            "nested", "field", "rel",
        }

    def test_unknown_enum_value_is_rejected_in_python(self):
        with pytest.raises(ValidationError):
            inv.Observation.model_validate({
                "id": "obs_000001", "probe_id": "p", "surface": "s",
                "category": "made_up", "severity": "high", "action": "preserved",
            })


class TestObservationOrdering:
    def test_ids_are_zero_padded_and_sortable(self):
        assert inv.observation_id(1) == "obs_000001"
        assert inv.observation_id(123) < inv.observation_id(1230)

    def test_sort_is_severity_then_part_then_probe(self):
        def obs(probe, severity, part):
            return inv.Observation(
                id="obs_000000", probe_id=probe, surface="s",
                category=inv.Category.IDENTITY, severity=severity,
                part=part, action=inv.Action.REPORT_ONLY,
            )

        ordered = inv.sort_observations([
            obs("z", inv.Severity.LOW, "word/a.xml"),
            obs("b", inv.Severity.CRITICAL, "word/b.xml"),
            obs("a", inv.Severity.CRITICAL, "word/b.xml"),
            obs("c", inv.Severity.HIGH, "word/a.xml"),
        ])
        assert [(o.probe_id, o.severity.value) for o in ordered] == [
            ("a", "critical"), ("b", "critical"), ("c", "high"), ("z", "low"),
        ]


class TestScrubReportIntegration:
    def test_legacy_report_without_inventory_still_validates(self):
        report = ScrubReport.model_validate({"summary": {}, "groups": {}})
        assert report.inventory is None
        assert report.inventory_version is None

    def test_report_with_inventory_validates_and_round_trips(self):
        payload = {
            "summary": {},
            "groups": {},
            "inventory_version": 2,
            "inventory": _minimal_inventory(),
        }
        report = ScrubReport.model_validate(payload)
        assert report.inventory is not None
        assert report.inventory.mode is inv.InventoryMode.INSPECT
        dumped = report.model_dump(mode="json")
        assert dumped["inventory"]["inventory_version"] == 2

    def test_malformed_inventory_fails_the_report(self):
        with pytest.raises(ValidationError):
            ScrubReport.model_validate({
                "summary": {}, "groups": {},
                "inventory": {"mode": "nonsense"},
            })


class TestNestedSections:
    def test_session_map_defaults(self):
        smap = inv.SessionMap.model_validate({"rsid_root": "00AA00AA"})
        assert smap.ordering is inv.SessionOrdering.SETTINGS_RSIDS_ORDER_HEURISTIC
        assert smap.sessions == []

    def test_package_side_and_diff(self):
        package = inv.PackageInventory.model_validate({
            "pre": {"parts": [{"name": "word/document.xml", "size": 10}],
                    "part_count": 1, "total_bytes": 10},
            "post": {"parts": [], "part_count": 0, "total_bytes": 0},
        })
        assert package.pre.parts[0].name == "word/document.xml"
        diff = inv.PackageDiff.model_validate({
            "added": ["a"], "removed": ["b"],
            "changed": [{"name": "c", "size_before": 1, "size_after": 2}],
        })
        assert diff.changed[0].size_after == 2
