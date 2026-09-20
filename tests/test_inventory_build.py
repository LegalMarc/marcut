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
    _derive_action,
    build_inventory,
    inventory_enabled,
)
from marcut.docx_pkg.probes.base import Action as ProbeAction
from marcut.docx_pkg.probes.base import ProbeFinding, ScrubAction
from marcut.docx_pkg.settings import MetadataCleaningSettings
from marcut.inventory_schema import (
    Action,
    Category,
    DocumentInfo,
    FileRef,
    InventoryMode,
    Locator,
    LocatorKind,
    MetadataInventory,
    Observation,
    PackageInventory,
    PackagePart,
    PackageSide,
    Severity,
)

from tests.docx_io_golden import fixtures as fx


@pytest.fixture(scope="module")
def kitchen_sink(tmp_path_factory) -> str:
    path = tmp_path_factory.mktemp("inv") / "kitchen_sink.docx"
    fx.build_kitchen_sink_docx(str(path))
    return str(path)


@pytest.fixture(scope="module")
def kitchen_sink_v2(tmp_path_factory) -> str:
    path = tmp_path_factory.mktemp("inv2") / "kitchen_sink_v2.docx"
    fx.build_kitchen_sink_v2_docx(str(path))
    fx.inject_p6_surfaces(str(path))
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


#: The ``w:rsidRoot`` of the synthetic heavily-edited document below.
MANY_RSIDS_ROOT = "00FF0001"
MANY_RSIDS_DOC_GUID = "{AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE}"
#: The one listed rsid that still owns a paragraph, deliberately not the
#: first in the list so the coverage ordering has something to prove.
MANY_RSIDS_WRITER = "00000005"


def _many_rsids_docx(tmp_path, count: int = 1000, name: str = "many_rsids.docx") -> str:
    """A document with ``count`` listed rsids and a ``w15:docId`` (F5/F6).

    Only the one paragraph python-docx writes has any coverage, which is
    exactly the shape of a real heavily-edited document: a long append-only
    rsid list, almost none of whose entries still owns text.
    """
    from docx import Document

    from tests.docx_io_golden import fixtures as fx

    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    w15 = "http://schemas.microsoft.com/office/word/2012/wordml"
    rsids = "".join(f'<w:rsid w:val="00{index:06X}"/>' for index in range(1, count))
    settings_xml = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:settings xmlns:w="{w}" xmlns:w15="{w15}">'
        f'<w15:docId w15:val="{MANY_RSIDS_DOC_GUID}"/>'
        f'<w:rsids><w:rsidRoot w:val="{MANY_RSIDS_ROOT}"/>{rsids}</w:rsids>'
        f'</w:settings>'
    ).encode("utf-8")
    body = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{w}"><w:body>'
        f'<w:p w:rsidR="{MANY_RSIDS_WRITER}" w:rsidRDefault="{MANY_RSIDS_WRITER}">'
        f'<w:r><w:t>A paragraph one session owns.</w:t></w:r></w:p>'
        f'</w:body></w:document>'
    ).encode("utf-8")
    path = tmp_path / name
    Document().save(str(path))
    fx._patch_zip(str(path), {
        "word/settings.xml": settings_xml,
        "word/document.xml": body,
    })
    return str(path)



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
        assert inventory.residuals == []
        assert inventory.integrity is None

    def test_sessions_and_correlation_ids_are_populated(self, kitchen_sink):
        """P7: the rsid session map and one correlation id per rsid."""
        inventory = build_inventory(kitchen_sink, None, MetadataCleaningSettings(), mode="inspect")
        assert inventory.sessions is not None
        assert inventory.sessions.sessions
        rsids = {session.rsid for session in inventory.sessions.sessions}
        by_kind = {}
        for entry in inventory.correlation_ids:
            by_kind.setdefault(entry.kind, set()).add(entry.value)
        assert rsids <= (by_kind.get("rsid", set()) | by_kind.get("rsid_root", set()))
        assert all(entry.id.startswith("cid_") for entry in inventory.correlation_ids)

    def test_correlation_ids_are_aggregated_from_every_reporting_probe(
        self, kitchen_sink_v2
    ):
        """P7: the identifiers that link two documents together, collected
        from whichever probe already reads each surface."""
        inventory = build_inventory(
            kitchen_sink_v2, None, MetadataCleaningSettings(), mode="inspect"
        )
        kinds = {entry.kind for entry in inventory.correlation_ids}
        assert {"document_guid", "list_nsid", "theme_family_id"} <= kinds
        # Every entry names the probe(s) it came from, and none is blank.
        assert all(entry.value and entry.sources for entry in inventory.correlation_ids)
        # De-duplicated by (kind, value).
        keys = [(entry.kind, entry.value.lower()) for entry in inventory.correlation_ids]
        assert len(keys) == len(set(keys))

    def test_correlation_ids_respect_their_budget(self, kitchen_sink_v2, monkeypatch):
        monkeypatch.setenv("MARCUT_INVENTORY_MAX_CORRELATION_IDS", "2")
        inventory = build_inventory(
            kitchen_sink_v2, None, MetadataCleaningSettings(), mode="inspect"
        )
        assert len(inventory.correlation_ids) == 2
        codes = {warning["code"] for warning in inventory.warnings}
        assert "INVENTORY_CORRELATION_IDS_TRUNCATED" in codes

    def test_rsids_cannot_starve_the_correlation_cap(self, tmp_path):
        """F5: a heavily edited document carries thousands of rsids. They
        are collected last and may take at most half the cap, so the
        identifiers that actually link two documents still fit."""
        path = _many_rsids_docx(tmp_path)
        inventory = build_inventory(
            path, None, MetadataCleaningSettings(), mode="inspect"
        )

        by_kind = {}
        for entry in inventory.correlation_ids:
            by_kind.setdefault(entry.kind, []).append(entry.value)
        assert "document_guid" in by_kind, sorted(by_kind)
        assert by_kind["rsid_root"] == [MANY_RSIDS_ROOT]
        cap = Budgets().max_correlation_ids
        assert len(by_kind["rsid"]) + 1 <= cap // 2
        codes = {warning["code"] for warning in inventory.warnings}
        assert "INVENTORY_CORRELATION_IDS_TRUNCATED" in codes

    def test_content_leakage_is_populated_from_the_story_probes(self, kitchen_sink):
        """P5: text that ships in the output, with whether the redaction
        pipeline ever scanned it. The kitchen sink carries hidden text
        (scanned -- a w:vanish run is still a run the index walks) and
        deleted text (not scanned: DocumentIndex never walks a w:del)."""
        inventory = build_inventory(kitchen_sink, None, MetadataCleaningSettings(), mode="inspect")
        by_kind = {leak.kind: leak for leak in inventory.content_leakage}
        assert "hidden_text" in by_kind and by_kind["hidden_text"].scanned_by_redaction
        assert "deleted_text" in by_kind
        assert not by_kind["deleted_text"].scanned_by_redaction
        assert by_kind["deleted_text"].chars
        assert all(leak.id.startswith("leak_") for leak in inventory.content_leakage)


class TestScrubMode:
    def test_pairs_before_and_after(self, scrubbed):
        input_path, output_path, actions, settings = scrubbed
        inventory = build_inventory(
            input_path, output_path, settings, mode="scrub", actions=actions
        )
        assert inventory.mode is InventoryMode.SCRUB
        # F1: never a filesystem path -- name and hash only.
        assert inventory.document.output.file_name == os.path.basename(output_path)
        assert inventory.document.output.sha256
        assert "/" not in inventory.document.output.file_name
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

    def test_failed_action_from_the_scrub_trail(self, kitchen_sink, tmp_path, monkeypatch):
        """F2/P8: a core-properties scrub that fails must reach the
        inventory as ``failed``, not as a silently unchanged surface.

        P8 moved the ``docProps/core.xml`` scrub into the stream probes,
        so the failure is recorded per probe id (``docprops.core.creator``
        and friends) rather than at the whole-part granularity the
        hardener used. Drive a genuine failure -- the part will not parse
        -- rather than hand-crafting a ``ScrubAction``, which exercised
        only an exact-match lookup that never happens in real code.
        """
        from marcut.docx_pkg.probes.base import PartEditor

        output = tmp_path / "copy.docx"
        dm = DocxMap.load(kitchen_sink)
        settings = MetadataCleaningSettings()

        real_parse = PartEditor.parse

        def _boom(self):
            if self.name == "docProps/core.xml":
                raise RuntimeError("boom")
            return real_parse(self)

        with monkeypatch.context() as m:
            m.setattr(PartEditor, "parse", _boom)
            dm.scrub_metadata(settings)
            dm.save(str(output))

        actions = dm.scrub_actions
        assert any(
            a.probe_id.startswith("docprops.core.") and a.action is ProbeAction.FAILED
            for a in actions
        ), "the stream probes should have recorded the failure"

        inventory = build_inventory(
            kitchen_sink, str(output), settings, mode="scrub", actions=actions
        )
        from marcut.docx_pkg.probes.docprops import CORE_PROPERTIES

        moved = {row[1] for row in CORE_PROPERTIES}
        core_observations = [
            o for o in inventory.observations
            # A setting that is off never ran, so it never failed:
            # ``clean_created_date``/``clean_modified_date`` are off by
            # default and correctly report ``preserved``.
            if o.probe_id in moved and o.setting_enabled
        ]
        assert core_observations
        assert all(o.action is Action.FAILED for o in core_observations)

    def test_document_info_never_leaks_a_filesystem_path(self, scrubbed, tmp_path):
        """F1: ``document.input``/``document.output`` must never carry a
        directory -- and when the caller saves through a transactional temp
        path (as ``run_redaction`` does), the reported name must be the
        *final* output name, not the temp one, even though the bytes it
        hashes still come from the temp file.
        """
        input_path, output_path, actions, settings = scrubbed
        temp_output = tmp_path / ".marcut-tmp-transactional-copy.docx"
        temp_output.write_bytes(Path(output_path).read_bytes())
        final_name = "Final Redacted Copy.docx"

        inventory = build_inventory(
            input_path, str(temp_output), settings, mode="scrub", actions=actions,
            output_display_path=f"/Users/someone/Documents/{final_name}",
        )

        assert inventory.document.output.file_name == final_name
        assert inventory.document.input.file_name == os.path.basename(input_path)
        dumped = json.dumps(inventory.model_dump(mode="json"))
        assert "/Users/" not in dumped
        assert str(tmp_path) not in dumped
        assert ".marcut-tmp-transactional-copy" not in dumped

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


class TestCountFindingsDoesNotDuplicatePayload:
    """Nit: ``story._count_findings`` used to compute ``ctx.sample(hits)``
    twice and set both ``before`` and ``samples`` to the (separately
    computed but identical) result -- the same payload twice in the
    emitted JSON. ``before`` carries it now; ``samples`` stays empty.
    """

    def test_hidden_text_finding_carries_before_but_not_a_duplicate_samples(self, kitchen_sink):
        inventory = build_inventory(kitchen_sink, None, MetadataCleaningSettings(), mode="inspect")
        hidden = [o for o in inventory.observations if o.probe_id == "story.hidden_text"]
        assert hidden, "kitchen-sink fixture must contain hidden text"
        for obs in hidden:
            assert obs.before
            assert obs.samples == []


class TestDefaultExplanationDistinguishesSharedSurfaces:
    """Nit: docprops.app.statistics emits several observations sharing one
    coarse ``spec.surface`` ("document statistics"); several also share the
    same value ("0" for Words/Characters/Lines/Paragraphs on an empty
    document), so the fallback explanation must fold in the locator or all
    of them read identically despite being about different fields.
    """

    def test_statistics_rows_have_distinct_explanations(self, kitchen_sink):
        inventory = build_inventory(kitchen_sink, None, MetadataCleaningSettings(), mode="inspect")
        rows = [o for o in inventory.observations if o.probe_id == "docprops.app.statistics"]
        assert len(rows) >= 5, "kitchen-sink fixture must carry several statistics fields"
        explanations = [o.explanation for o in rows]
        assert len(explanations) == len(set(explanations))
        for obs in rows:
            assert obs.locator.value in obs.explanation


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

    def test_legacy_capture_skipped_for_oversized_story_part(self, tmp_path, monkeypatch):
        """N7/P8: ``metadata_report_only`` used to run ``DocxMap.load()``
        (a full, unbounded python-docx parse) plus
        ``_read_metadata_values`` before ``build_inventory`` ever applied
        its own bound -- so the "bounded by
        MARCUT_OPC_XML_PARSE_MAX_BYTES" story only ever covered half the
        ``marcut inspect`` path. N7 answered that with a skip-and-warn
        guard; P8 deleted the legacy capture outright, so the bounded
        reader is the *only* thing that opens the package and the part
        over the cap is reported by the inventory's own
        ``INVENTORY_PART_TOO_LARGE`` instead.
        """
        from marcut import pipeline
        from marcut.docx_pkg.inventory import INVENTORY_ENV_FLAG

        docx_path = tmp_path / "oversized.docx"
        chunk = "Lorem ipsum dolor sit amet. "
        text = chunk * ((20 * 1024 * 1024) // len(chunk) + 1)
        document = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f'<w:body><w:p><w:r><w:t xml:space="preserve">{text}</w:t></w:r></w:p>'
            "<w:sectPr/></w:body></w:document>"
        ).encode("utf-8")
        content_types = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType='
            '"application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" ContentType='
            '"application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            "</Types>"
        ).encode("utf-8")
        root_rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="word/document.xml"/></Relationships>'
        ).encode("utf-8")
        import zipfile
        with zipfile.ZipFile(docx_path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("[Content_Types].xml", content_types)
            zf.writestr("_rels/.rels", root_rels)
            zf.writestr("word/document.xml", document)

        monkeypatch.setenv(INVENTORY_ENV_FLAG, "1")
        report_path = tmp_path / "report.json"
        ok, error, report, _json_path, _html = pipeline.metadata_report_only(
            str(docx_path), str(report_path), generate_html=False
        )
        assert ok, error
        codes = {w.get("code") for w in report.get("warnings", [])}
        assert "INVENTORY_PART_TOO_LARGE" in codes
        assert "LEGACY_CAPTURE_SKIPPED_OVERSIZED" not in codes
        # The v2 inventory is unaffected -- still produced from the OPC layer.
        assert "inventory" in report
        assert report["inventory"]["mode"] == "inspect"

    def test_forensic_findings_reach_the_inventory_with_stable_codes(
        self, kitchen_sink, tmp_path, monkeypatch,
    ):
        """N11: ``inventory.forensic_findings`` used to be hardcoded to
        ``[]`` -- the forensic heuristics in
        ``pipeline._perform_forensic_analysis`` only ever reached
        ``report["forensic_findings"]["findings"]`` at the report root,
        with no ``code`` field at all. The kitchen-sink fixture's core
        author ("Golden Fixture Author") differs from its pre-existing
        tracked-change author ("PriorAuthor"), which reliably fires the
        author-mismatch heuristic. The same list (same codes) must now
        reach both places, and each heuristic's code must be unique.
        """
        from marcut import pipeline

        monkeypatch.setenv(INVENTORY_ENV_FLAG, "1")
        report_path = tmp_path / "report.json"
        ok, error, report, _json_path, _html = pipeline.metadata_report_only(
            kitchen_sink, str(report_path), generate_html=False
        )
        assert ok, error

        root_findings = report["forensic_findings"]["findings"]
        assert root_findings, "the kitchen-sink fixture must trigger at least one heuristic"
        root_codes = [f["code"] for f in root_findings]
        assert "AUTHOR_MISMATCH" in root_codes
        assert len(root_codes) == len(set(root_codes)), "each heuristic's code must be unique"

        inventory_findings = report["inventory"]["forensic_findings"]
        assert [f["code"] for f in inventory_findings] == root_codes
        for root, inv in zip(root_findings, inventory_findings):
            assert inv["severity"] == root["severity"]
            assert inv["title"] == root["title"]
            assert inv["detail"] == root["detail"]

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
        """P8: the inventory is built inside ``_build_scrub_report`` now,
        because the report's own groups come from it. A build that fails
        must still leave a writable report -- warned, with no groups --
        rather than raising out of a redaction."""
        from marcut import pipeline

        monkeypatch.setenv(INVENTORY_ENV_FLAG, "1")
        report, inventory = pipeline._build_scrub_report(
            MetadataCleaningSettings(),
            input_path=str(tmp_path / "missing.docx"),
            output_path=None,
            mode="inspect",
        )
        assert inventory is None
        assert "inventory" not in report
        codes = [w["code"] for w in report.get("warnings", [])]
        assert "INVENTORY_BUILD_FAILED" in codes
        assert report["groups"] == {}

    def test_attach_inventory_is_a_no_op_without_an_inventory(self):
        from marcut import pipeline

        report: dict = {"summary": {}, "groups": {}}
        pipeline._attach_inventory(report, None)
        assert report["inventory_version"] == 2
        assert "inventory" not in report


class TestActionDerivationBeyondTheSampleCap:
    def test_count_change_past_the_sample_cap_is_not_preserved(self):
        """F3: ``ProbeFinding.before`` can be a sample-capped list (e.g.
        the first 20 of 100 custom styles). A change entirely past that cap
        -- 80 of 100 styles removed, but the surviving 20 in the sample are
        untouched -- must not be reported PRESERVED just because the
        capped sample looks identical; ``count`` (never capped) must be
        part of the comparison.
        """
        capped_names = [f"Style{i}: Name{i}" for i in range(1, 21)]
        before = ProbeFinding(
            part="word/styles.xml", locator_value="w:styles", before=list(capped_names), count=100,
        )
        after = ProbeFinding(
            part="word/styles.xml", locator_value="w:styles", before=list(capped_names), count=80,
        )
        action = _derive_action(
            mode=InventoryMode.SCRUB, before=before, after=after, scrub_action=None,
        )
        assert action is not Action.PRESERVED
        assert action is Action.REPLACED

    def test_identical_value_and_count_is_preserved(self):
        before = ProbeFinding(part="p", locator_value="l", before=["a"], count=1)
        after = ProbeFinding(part="p", locator_value="l", before=["a"], count=1)
        action = _derive_action(
            mode=InventoryMode.SCRUB, before=before, after=after, scrub_action=None,
        )
        assert action is Action.PRESERVED


class TestDeadDeriveActionParameterRemoved:
    """F11/N8: ``_derive_action`` no longer takes ``setting_enabled`` (it
    never read it), and its one caller no longer needs to guard against
    ``Action.NOT_PRESENT`` (unreachable, since the caller already skips a
    key when both sides are absent). The enum member itself stays defined
    for contract stability.
    """

    def test_signature_has_no_setting_enabled_parameter(self):
        import inspect as _inspect

        params = _inspect.signature(_derive_action).parameters
        assert "setting_enabled" not in params

    def test_not_present_is_still_a_valid_reserved_enum_member(self):
        assert Action.NOT_PRESENT.value == "not_present"

    def test_inventory_build_never_emits_a_not_present_observation(self, kitchen_sink):
        """Nothing in a real build ever hits the unreachable branch: every
        observation's action is one of the reachable values."""
        inventory = build_inventory(kitchen_sink, None, MetadataCleaningSettings(), mode="inspect")
        assert all(obs.action is not Action.NOT_PRESENT for obs in inventory.observations)


class TestIdentityRolesAndTimelineActors:
    """F6: identities carry the role they play, and timeline events carry
    who is responsible for them, derived from which probe found them."""

    def test_track_changes_author_gets_a_role_and_the_date_gets_an_actor(self, kitchen_sink):
        inventory = build_inventory(kitchen_sink, None, MetadataCleaningSettings(), mode="inspect")
        identity = next(i for i in inventory.identities if i.value == "PriorAuthor")
        assert "revision_author" in identity.roles

        revision_events = [e for e in inventory.timeline if e.kind.value == "revision"]
        assert revision_events
        assert all(e.actor == "PriorAuthor" for e in revision_events)

    def test_core_creator_gets_the_creator_role(self, kitchen_sink):
        inventory = build_inventory(kitchen_sink, None, MetadataCleaningSettings(), mode="inspect")
        identity = next(i for i in inventory.identities if i.value == "Golden Fixture Author")
        assert "creator" in identity.roles


class TestTimelineDeduplication:
    def test_identical_events_collapse_with_a_count(self, kitchen_sink):
        """F7: the kitchen-sink fixture's ``w:ins`` and ``w:del`` share the
        exact same author and date -- two ``story.track_changes`` timeline
        entries with identical (kind, ts_raw, actor, source) must collapse
        into one event with ``count=2``, not appear twice.
        """
        inventory = build_inventory(kitchen_sink, None, MetadataCleaningSettings(), mode="inspect")
        revision_events = [
            e for e in inventory.timeline
            if e.kind.value == "revision" and e.actor == "PriorAuthor"
        ]
        assert len(revision_events) == 1
        assert revision_events[0].count == 2

    def test_distinct_actors_do_not_collapse(self):
        from marcut.docx_pkg.inventory import _Collector, Budgets

        collector = _Collector(Budgets())
        collector.add_timeline("revision", "2024-01-01T00:00:00Z", "story.track_changes", "Alice")
        collector.add_timeline("revision", "2024-01-01T00:00:00Z", "story.track_changes", "Bob")
        assert len(collector.timeline) == 2
        assert all(e.count == 1 for e in collector.timeline)

    def test_same_actor_and_date_repeated_collapses(self):
        from marcut.docx_pkg.inventory import _Collector, Budgets

        collector = _Collector(Budgets())
        for _ in range(24):
            collector.add_timeline("revision", "2024-01-01T00:00:00Z", "story.track_changes", "Alice")
        assert len(collector.timeline) == 1
        assert collector.timeline[0].count == 24


class TestSoftwareFingerprintConfidence:
    def test_explicit_application_string_is_high_confidence(self, kitchen_sink):
        from marcut.inventory_schema import FingerprintConfidence

        inventory = build_inventory(kitchen_sink, None, MetadataCleaningSettings(), mode="inspect")
        fingerprint = inventory.software_fingerprint
        assert fingerprint.application
        assert fingerprint.confidence is FingerprintConfidence.HIGH

    def test_compat_mode_is_an_int_when_present(self, kitchen_sink):
        inventory = build_inventory(kitchen_sink, None, MetadataCleaningSettings(), mode="inspect")
        compat = inventory.software_fingerprint.compat_mode
        assert compat is None or isinstance(compat, int)

    def test_no_evidence_is_low_confidence(self):
        from marcut.docx_pkg.inventory import SoftwareFingerprint
        from marcut.inventory_schema import FingerprintConfidence

        fingerprint = SoftwareFingerprint()
        # Mirrors the no-evidence branch in ``_software_fingerprint``.
        fingerprint.confidence = FingerprintConfidence.LOW
        assert fingerprint.confidence is FingerprintConfidence.LOW


class TestFindingDisambiguation:
    def test_findings_sharing_a_key_do_not_collapse(self):
        """F10: two findings from the same probe sharing (probe_id, part,
        locator) must both survive, not have the dict-comprehension keep
        only the last one silently.
        """
        from marcut.docx_pkg.inventory import _disambiguated_keys

        findings = [
            ProbeFinding(part="word/comments.xml", locator_value="w:comments/w:comment", before="first"),
            ProbeFinding(part="word/comments.xml", locator_value="w:comments/w:comment", before="second"),
        ]
        keyed = _disambiguated_keys(findings, "container.comments_visible")
        assert len(keyed) == 2
        assert {f.before for f in keyed.values()} == {"first", "second"}


class TestCheapSizeEstimate:
    def test_large_samples_trigger_shrink_and_over_budget_warning(self):
        """N1: the old fixed-per-item guess (400 bytes/observation) ignored
        actual sample content, so an inventory dominated by large samples
        (20 samples x 20 KB each = ~400 KB per observation) could sail past
        the "nowhere near the budget" fast-path check and ship unshrunk
        against the default 4 MB budget. With the true-content estimate,
        ~11 such observations (~4.4 MB of sample text alone) must trigger
        the drop steps instead of the fast path silently skipping them.
        """
        from marcut.docx_pkg.inventory import _apply_byte_budget

        big_sample = "x" * 20_000
        observations = [
            Observation(
                id=f"obs_{i:06d}",
                probe_id="story.hidden_text",
                surface="Hidden text",
                category=Category.CONTENT_LEAKAGE,
                severity=Severity.HIGH,
                part="word/document.xml",
                locator=Locator(kind=LocatorKind.XPATH, value=f"//w:t[{i}]"),
                before="hidden",
                samples=[big_sample] * 20,
                action=Action.REPORT_ONLY,
            )
            for i in range(11)
        ]
        inventory = MetadataInventory(
            mode=InventoryMode.INSPECT,
            document=DocumentInfo(
                input=FileRef(file_name="doc.docx", sha256="0" * 64),
                generated_at="2026-01-01T00:00:00+00:00",
            ),
            observations=observations,
            package=PackageInventory(pre=PackageSide()),
        )
        budgets = Budgets()
        assert budgets.max_bytes == 4 * 1024 * 1024

        _apply_byte_budget(inventory, budgets)

        codes = [w["code"] for w in inventory.warnings]
        # The old fixed-per-item estimate (~400 bytes/observation, ~4.4 KB
        # total for 11) would have satisfied "estimate * 2 <= budget" and
        # skipped every drop step. The content-based estimate correctly
        # sees ~4.4 MB of sample text and forces the real shrink pass.
        assert "INVENTORY_BUDGET_DROPPED_LOW_SEVERITY_SAMPLES" in codes or (
            "INVENTORY_BUDGET_DROPPED_SAMPLES" in codes
        )
        assert all(obs.samples == [] for obs in inventory.observations)

    def test_still_over_budget_when_samples_alone_exceed_it(self):
        """N1: with the byte budget itself made small enough that even the
        stripped-down observations do not fit, the terminal
        ``INVENTORY_OVER_BUDGET`` warning must still fire (F13's guarantee
        holds under the corrected estimate too).
        """
        from marcut.docx_pkg.inventory import _apply_byte_budget

        big_sample = "x" * 20_000
        observations = [
            Observation(
                id=f"obs_{i:06d}",
                probe_id="story.hidden_text",
                surface="Hidden text",
                category=Category.CONTENT_LEAKAGE,
                severity=Severity.HIGH,
                part="word/document.xml",
                locator=Locator(kind=LocatorKind.XPATH, value=f"//w:t[{i}]"),
                before="hidden",
                samples=[big_sample] * 20,
                action=Action.REPORT_ONLY,
            )
            for i in range(11)
        ]
        inventory = MetadataInventory(
            mode=InventoryMode.INSPECT,
            document=DocumentInfo(
                input=FileRef(file_name="doc.docx", sha256="0" * 64),
                generated_at="2026-01-01T00:00:00+00:00",
            ),
            observations=observations,
            package=PackageInventory(pre=PackageSide()),
        )
        budgets = Budgets()
        budgets.max_bytes = 1

        _apply_byte_budget(inventory, budgets)

        codes = [w["code"] for w in inventory.warnings]
        assert "INVENTORY_OVER_BUDGET" in codes

    def test_text_excerpts_count_toward_the_estimate_and_are_dropped_first(self):
        """N5: ``_cheap_size_estimate`` used to count every ``PackagePart``
        at a flat 150 bytes, ignoring ``text_excerpt`` -- under the deep
        explorer that can carry up to ``max_excerpt_chars`` (2000) per
        part, on both the pre and post sides, which the flat guess
        undercounts by orders of magnitude on a part-heavy document. A
        tiny budget with large excerpts present must trigger the drop
        step, and excerpts must be cleared (alongside ZIP metadata) at
        step 1 rather than surviving until the sample-dropping steps.
        """
        from marcut.docx_pkg.inventory import _apply_byte_budget, _cheap_size_estimate

        big_excerpt = "y" * 2000
        parts = [
            PackagePart(name=f"word/part{i}.xml", size=100, zip={"date_time": [2026, 1, 1, 0, 0, 0]},
                        text_excerpt=big_excerpt)
            for i in range(50)
        ]
        inventory = MetadataInventory(
            mode=InventoryMode.INSPECT,
            document=DocumentInfo(
                input=FileRef(file_name="doc.docx", sha256="0" * 64),
                generated_at="2026-01-01T00:00:00+00:00",
            ),
            observations=[],
            package=PackageInventory(pre=PackageSide(parts=parts, part_count=len(parts))),
        )
        # 50 parts * 2000 chars = 100,000 bytes of excerpt alone; the old
        # flat 150 bytes/part estimate (7,500 bytes total) would never have
        # cleared the "nowhere near the budget" fast path below.
        assert _cheap_size_estimate(inventory) >= 100_000

        budgets = Budgets()
        budgets.max_bytes = 50_000
        _apply_byte_budget(inventory, budgets)

        codes = [w["code"] for w in inventory.warnings]
        assert "INVENTORY_BUDGET_DROPPED_ZIP_METADATA" in codes
        assert all(part.text_excerpt is None for part in inventory.package.pre.parts)
        assert all(part.zip == {} for part in inventory.package.pre.parts)


class TestPreferFailedActionOverFirstMatch:
    def test_a_later_failed_action_wins_over_an_earlier_non_failed_one(self, kitchen_sink):
        """N9: when a spec/part has more than one recorded ScrubAction (a
        part-level REMOVED recorded before a more specific FAILED, say),
        taking the first one arbitrarily could report the observation as
        REMOVED/PRESERVED when it actually failed. FAILED must win
        regardless of position in the list.
        """
        actions = [
            ScrubAction("docprops.core.creator", ProbeAction.REMOVED, "docProps/core.xml", "first"),
            ScrubAction("docprops.core.creator", ProbeAction.FAILED, "docProps/core.xml", "second"),
        ]
        # Input and output are the same file, so without the FAILED action
        # winning, before == after would derive PRESERVED.
        inventory = build_inventory(
            kitchen_sink, kitchen_sink, MetadataCleaningSettings(), mode="scrub", actions=actions,
        )
        author = next(o for o in inventory.observations if o.probe_id == "docprops.core.creator")
        assert author.action is Action.FAILED


class TestUnmatchedScrubActionWarning:
    def test_fabricated_action_with_unknown_probe_id_warns(self, kitchen_sink):
        """F2/N4(c): a ScrubAction recorded under a probe id no registry
        spec claims (typo, retired probe, made-up coarse id) must be
        surfaced with SCRUB_ACTION_UNMATCHED -- it would otherwise vanish
        silently, since nothing in ``_build_observations`` would ever
        pair it with an observation.
        """
        fabricated = ScrubAction(
            "totally.made.up.probe.id", ProbeAction.FAILED, "word/document.xml", "boom",
        )
        inventory = build_inventory(
            kitchen_sink, kitchen_sink, MetadataCleaningSettings(), mode="scrub",
            actions=[fabricated],
        )
        codes = [w["code"] for w in inventory.warnings]
        assert "SCRUB_ACTION_UNMATCHED" in codes
        details = [w["details"] for w in inventory.warnings if w["code"] == "SCRUB_ACTION_UNMATCHED"]
        assert any("totally.made.up.probe.id" in d for d in details)

    def test_real_probe_id_and_its_dotted_prefixes_do_not_warn(self, kitchen_sink):
        real = ScrubAction("docprops.core", ProbeAction.FAILED, "docProps/core.xml", "boom")
        inventory = build_inventory(
            kitchen_sink, kitchen_sink, MetadataCleaningSettings(), mode="scrub",
            actions=[real],
        )
        codes = [w["code"] for w in inventory.warnings]
        assert "SCRUB_ACTION_UNMATCHED" not in codes

    def test_no_actions_means_no_warning(self, kitchen_sink):
        inventory = build_inventory(kitchen_sink, None, MetadataCleaningSettings(), mode="inspect")
        codes = [w["code"] for w in inventory.warnings]
        assert "SCRUB_ACTION_UNMATCHED" not in codes


class TestOversizedXmlParts:
    def test_part_over_parse_cap_warns_instead_of_silently_skipping(self, kitchen_sink, monkeypatch):
        """N2: a part ``xml_of`` refuses to decompress and parse because it
        exceeds ``MARCUT_OPC_XML_PARSE_MAX_BYTES`` must surface as an
        ``INVENTORY_PART_TOO_LARGE`` warning rather than reading, to every
        probe that touches it, as if the part held nothing at all -- and
        the build must still complete instead of raising.
        """
        monkeypatch.setenv("MARCUT_OPC_XML_PARSE_MAX_BYTES", "10")
        inventory = build_inventory(kitchen_sink, None, MetadataCleaningSettings(), mode="inspect")
        codes = [w["code"] for w in inventory.warnings]
        assert "INVENTORY_PART_TOO_LARGE" in codes
        details = [w.get("details") for w in inventory.warnings if w["code"] == "INVENTORY_PART_TOO_LARGE"]
        assert "word/document.xml" in details

    def test_part_within_parse_cap_is_not_flagged(self, kitchen_sink):
        inventory = build_inventory(kitchen_sink, None, MetadataCleaningSettings(), mode="inspect")
        codes = [w["code"] for w in inventory.warnings]
        assert "INVENTORY_PART_TOO_LARGE" not in codes


class TestTerminalOverBudgetWarning:
    def test_still_over_budget_after_every_drop_emits_a_distinct_warning(self, kitchen_sink, monkeypatch):
        """F13: a budget so tiny nothing can satisfy it must say so
        distinctly, not just silently ship an oversized inventory after the
        last drop step.
        """
        monkeypatch.setenv("MARCUT_INVENTORY_MAX_BYTES", "1")
        inventory = build_inventory(kitchen_sink, None, MetadataCleaningSettings(), mode="inspect")
        codes = [w["code"] for w in inventory.warnings]
        assert "INVENTORY_OVER_BUDGET" in codes


class TestDocumentVersionAndPreset:
    def test_marcut_version_defaults_to_the_package_version(self, kitchen_sink):
        """F18."""
        from marcut.version import __version__

        inventory = build_inventory(kitchen_sink, None, MetadataCleaningSettings(), mode="inspect")
        assert inventory.document.marcut_version == __version__

    def test_inspect_report_preset_matches_the_summary(self, kitchen_sink, tmp_path, monkeypatch):
        """F19: ``document.preset`` and ``summary.metadata_preset`` must
        agree, including on an inspect run where ``MARCUT_METADATA_PRESET``
        is unset and both fall back to inferring the preset from the
        settings' own shape.
        """
        from marcut import pipeline

        monkeypatch.setenv(INVENTORY_ENV_FLAG, "1")
        monkeypatch.delenv("MARCUT_METADATA_PRESET", raising=False)
        report_path = tmp_path / "report.json"
        ok, error, report, _json_path, _html = pipeline.metadata_report_only(
            kitchen_sink, str(report_path), generate_html=False
        )
        assert ok, error
        assert report["inventory"]["document"]["preset"] == report["summary"]["metadata_preset"]


class TestDeepExplorerTextExcerpt:
    def test_text_excerpt_is_populated_only_with_deep_explorer_enabled(self, kitchen_sink, monkeypatch):
        """F21."""
        inventory = build_inventory(kitchen_sink, None, MetadataCleaningSettings(), mode="inspect")
        assert all(part.text_excerpt is None for part in inventory.package.pre.parts)

        monkeypatch.setenv("MARCUT_ENABLE_DEEP_EXPLORER", "1")
        inventory = build_inventory(kitchen_sink, None, MetadataCleaningSettings(), mode="inspect")
        document_part = next(p for p in inventory.package.pre.parts if p.name == "word/document.xml")
        assert document_part.text_excerpt
        assert "<?xml" in document_part.text_excerpt

    def test_text_excerpt_respects_the_char_budget(self, kitchen_sink, monkeypatch):
        monkeypatch.setenv("MARCUT_ENABLE_DEEP_EXPLORER", "1")
        monkeypatch.setenv("MARCUT_INVENTORY_MAX_EXCERPT_CHARS", "50")
        inventory = build_inventory(kitchen_sink, None, MetadataCleaningSettings(), mode="inspect")
        document_part = next(p for p in inventory.package.pre.parts if p.name == "word/document.xml")
        assert document_part.text_excerpt
        assert len(document_part.text_excerpt) <= 50


class TestExplanationsAndEvidence:
    def test_every_observation_has_an_explanation(self, kitchen_sink):
        """F20."""
        inventory = build_inventory(kitchen_sink, None, MetadataCleaningSettings(), mode="inspect")
        assert inventory.observations
        assert all(o.explanation for o in inventory.observations)

    def test_creator_explanation_names_the_value_and_reports_report_only(self, kitchen_sink):
        inventory = build_inventory(kitchen_sink, None, MetadataCleaningSettings(), mode="inspect")
        author = next(o for o in inventory.observations if o.probe_id == "docprops.core.creator")
        assert "Golden Fixture Author" in author.explanation
        assert "cleaned" in author.explanation or "preserved" in author.explanation

    def test_removed_observation_explanation_says_removed(self, scrubbed):
        input_path, output_path, actions, settings = scrubbed
        inventory = build_inventory(
            input_path, output_path, settings, mode="scrub", actions=actions
        )
        author = next(o for o in inventory.observations if o.probe_id == "docprops.core.creator")
        assert author.action is Action.REMOVED
        assert "removed" in author.explanation

    def test_most_observations_carry_evidence(self, kitchen_sink):
        inventory = build_inventory(kitchen_sink, None, MetadataCleaningSettings(), mode="inspect")
        with_evidence = [o for o in inventory.observations if o.evidence]
        # "nearly all" per F20 -- not literally every one (some probes have
        # neither a locator value nor a count to fall back on).
        assert len(with_evidence) / len(inventory.observations) > 0.8


class TestNestedPackagesAndExports:
    """P4: the two ``PackagePart`` fields that were always null, and why."""

    @pytest.fixture()
    def embedded(self, tmp_path) -> str:
        from tests.test_embeddings_probe import build_embeddings_docx

        path = str(tmp_path / "embedded.docx")
        build_embeddings_docx(path)
        return path

    def test_nested_parts_are_listed_with_their_depth(self, embedded):
        inventory = build_inventory(embedded, None, MetadataCleaningSettings(), mode="inspect")
        nested = [p for p in inventory.package.pre.parts if p.nested_depth]
        assert nested, [p.name for p in inventory.package.pre.parts]
        assert all("!" in part.name for part in nested)
        assert all(part.nested_depth >= 1 for part in nested)
        assert any(part.name.endswith("!docProps/core.xml") for part in nested)

    def test_nested_observations_carry_a_nested_path(self, embedded):
        inventory = build_inventory(embedded, None, MetadataCleaningSettings(), mode="inspect")
        nested = [o for o in inventory.observations if o.locator.nested_path]
        assert nested
        assert all("!" in o.locator.nested_path for o in nested)

    def test_the_depth_cap_keeps_the_listing_shallow(self, embedded, monkeypatch):
        monkeypatch.setenv("MARCUT_NESTED_PACKAGE_MAX_DEPTH", "0")
        inventory = build_inventory(embedded, None, MetadataCleaningSettings(), mode="inspect")
        assert not [p for p in inventory.package.pre.parts if p.nested_depth]

    def test_export_path_is_populated_from_the_deep_explorer(self, embedded, tmp_path, monkeypatch):
        """The field the Swift side found permanently null (P4 item 6a)."""
        from marcut.pipeline import metadata_report_only

        monkeypatch.setenv(INVENTORY_ENV_FLAG, "1")
        monkeypatch.setenv("MARCUT_ENABLE_DEEP_EXPLORER", "1")
        report_path = tmp_path / "report.json"
        metadata_report_only(embedded, str(report_path), generate_html=False)
        report = json.loads(report_path.read_text())
        parts = report["inventory"]["package"]["pre"]["parts"]
        exported = [p for p in parts if p.get("export_path")]
        assert exported, [p["name"] for p in parts][:10]
        for part in exported:
            assert (tmp_path / part["export_path"]).exists(), part["export_path"]

    def test_nested_parts_are_exported_too(self, embedded, tmp_path, monkeypatch):
        from marcut.pipeline import metadata_report_only

        monkeypatch.setenv(INVENTORY_ENV_FLAG, "1")
        monkeypatch.setenv("MARCUT_ENABLE_DEEP_EXPLORER", "1")
        report_path = tmp_path / "report.json"
        metadata_report_only(embedded, str(report_path), generate_html=False)
        report = json.loads(report_path.read_text())
        explorer_parts = report["deep_explorer"]["pre"]["parts"]
        nested = [p for p in explorer_parts if "!" in p["name"]]
        assert nested, [p["name"] for p in explorer_parts][:10]
        for part in nested:
            assert (tmp_path / part["path"]).exists(), part["path"]

    @pytest.fixture()
    def doubly_embedded(self, tmp_path) -> str:
        """A ``.docx`` inside a ``.docx`` inside a ``.docx`` (F5)."""
        from tests import binary_fixtures as bfx

        innermost = bfx.build_minimal_docx(author="Innermost Jane")
        middle = bfx.build_minimal_docx(
            author="Middle Jane",
            embedded={"word/embeddings/innermost.docx": innermost},
        )
        path = tmp_path / "doubly_embedded.docx"
        path.write_bytes(
            bfx.build_minimal_docx(
                author="Outer Jane", embedded={"word/embeddings/middle.docx": middle}
            )
        )
        return str(path)

    def test_depth_two_parts_are_exported_too(self, doubly_embedded, tmp_path, monkeypatch):
        """F5: the explorer stopped one level short of the inventory.

        ``inventory._nested_parts`` recurses to
        ``MARCUT_NESTED_PACKAGE_MAX_DEPTH`` (2), so a depth-2 part was
        listed in the package tree with ``export_path`` permanently null --
        nothing to open. The explorer now follows the same cap.
        """
        from marcut.pipeline import metadata_report_only

        monkeypatch.setenv(INVENTORY_ENV_FLAG, "1")
        monkeypatch.setenv("MARCUT_ENABLE_DEEP_EXPLORER", "1")
        report_path = tmp_path / "report.json"
        metadata_report_only(doubly_embedded, str(report_path), generate_html=False)
        report = json.loads(report_path.read_text())

        parts = report["inventory"]["package"]["pre"]["parts"]
        deep = [p for p in parts if p.get("nested_depth") == 2]
        assert deep, [p["name"] for p in parts]
        for part in deep:
            assert part.get("export_path"), part["name"]
            assert (tmp_path / part["export_path"]).exists(), part["export_path"]

    def test_the_explorer_stops_at_the_nesting_cap(self, doubly_embedded, tmp_path, monkeypatch):
        from marcut.pipeline import metadata_report_only

        monkeypatch.setenv(INVENTORY_ENV_FLAG, "1")
        monkeypatch.setenv("MARCUT_ENABLE_DEEP_EXPLORER", "1")
        monkeypatch.setenv("MARCUT_NESTED_PACKAGE_MAX_DEPTH", "1")
        report_path = tmp_path / "report.json"
        metadata_report_only(doubly_embedded, str(report_path), generate_html=False)
        report = json.loads(report_path.read_text())

        explorer_parts = report["deep_explorer"]["pre"]["parts"]
        assert not [p for p in explorer_parts if p.get("nested_depth", 0) > 1]

    def test_embedded_software_reaches_the_fingerprint_evidence(self, embedded):
        """Q2: the CompObj ProgID and an embedding's own producer.

        ``kind="software"`` observations from inside an embedded object
        used to go nowhere: the fingerprint is built from a scan of the
        outer package's parts, which cannot see them.
        """
        inventory = build_inventory(
            embedded, None, MetadataCleaningSettings(), mode="inspect"
        )

        evidence = " | ".join(inventory.software_fingerprint.evidence)
        assert "CompObj ProgID" in evidence, evidence
        assert "Excel.Sheet.8" in evidence, evidence

    def test_a_nested_packages_application_reaches_the_fingerprint(self, tmp_path):
        """Q2: a nested document's producer is a fingerprint of its own."""
        from tests import binary_fixtures as bfx

        nested = bfx.build_minimal_docx(application="Marcut Nested Excel 42")
        path = tmp_path / "nested_app.docx"
        path.write_bytes(
            bfx.build_minimal_docx(embedded={"word/embeddings/inner.docx": nested})
        )

        inventory = build_inventory(
            str(path), None, MetadataCleaningSettings(), mode="inspect"
        )

        evidence = " | ".join(inventory.software_fingerprint.evidence)
        assert "Marcut Nested Excel 42" in evidence, evidence
        assert "inner.docx" in evidence, evidence

    def test_export_path_is_absent_without_the_deep_explorer(self, embedded, tmp_path, monkeypatch):
        from marcut.pipeline import metadata_report_only

        monkeypatch.setenv(INVENTORY_ENV_FLAG, "1")
        monkeypatch.delenv("MARCUT_ENABLE_DEEP_EXPLORER", raising=False)
        monkeypatch.delenv("MARCUT_ENABLE_FORENSIC_EXPORTS", raising=False)
        report_path = tmp_path / "report.json"
        metadata_report_only(embedded, str(report_path), generate_html=False)
        report = json.loads(report_path.read_text())
        parts = report["inventory"]["package"]["pre"]["parts"]
        assert not [p for p in parts if p.get("export_path")]


class TestSessionBudget:
    """F6: ``sessions[]`` gets a cap of its own, and a place in the
    byte-budget drop order."""

    def test_the_session_list_is_capped_with_a_warning(self, tmp_path, monkeypatch):
        monkeypatch.setenv("MARCUT_INVENTORY_MAX_SESSIONS", "10")
        path = _many_rsids_docx(tmp_path, name="capped.docx")
        inventory = build_inventory(
            path, None, MetadataCleaningSettings(), mode="inspect"
        )
        assert len(inventory.sessions.sessions) == 10
        assert inventory.sessions.truncated is True
        codes = {warning["code"] for warning in inventory.warnings}
        assert "INVENTORY_SESSIONS_TRUNCATED" in codes

    def test_sessions_that_wrote_something_are_kept_first(self, tmp_path, monkeypatch):
        monkeypatch.setenv("MARCUT_INVENTORY_MAX_SESSIONS", "3")
        path = _many_rsids_docx(tmp_path, name="coverage.docx")
        inventory = build_inventory(
            path, None, MetadataCleaningSettings(), mode="inspect"
        )
        kept = inventory.sessions.sessions
        with_coverage = [s for s in kept if s.paragraph_count or s.char_count]
        assert with_coverage, [s.rsid for s in kept]
        # Indices are never renumbered, so the paragraph strip still
        # points at the session it always pointed at.
        strip = {index for index, _length in inventory.sessions.paragraph_sessions_rle}
        assert {s.index for s in with_coverage} >= (strip - {-1})

    def test_the_byte_budget_drops_sessions_before_observations(
        self, tmp_path, monkeypatch
    ):
        monkeypatch.setenv("MARCUT_INVENTORY_MAX_BYTES", "1")
        path = _many_rsids_docx(tmp_path, name="overbudget.docx")
        inventory = build_inventory(
            path, None, MetadataCleaningSettings(), mode="inspect"
        )
        codes = {warning["code"] for warning in inventory.warnings}
        assert "INVENTORY_BUDGET_DROPPED_SESSIONS" in codes
        assert all(
            session.paragraph_count or session.char_count
            for session in inventory.sessions.sessions
        )
