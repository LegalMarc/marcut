"""The leak-corpus eval (P7).

The strongest claim this project makes is that a cleaned document no longer
carries who made it, where it lived or what it was made from. Every other
test checks one surface at a time against the code that owns it. This one
plants an unmistakable token on *every* identity-bearing metadata surface
at once and then greps the output ZIP for them -- decompressing nested
packages, in both UTF-8 and UTF-16LE -- with no reference at all to the
residual scanner that is supposed to have caught them. If the scanner and
the scrub are both wrong in the same way, this still fails.

Under ``maximum`` with sensitivity labels opted in, nothing may survive.
Under ``balanced``, only what that preset deliberately leaves alone may.
"""
from __future__ import annotations

import json
import os
import zipfile

import docx
import pytest

from marcut.docx_pkg.document import DocxMap
from marcut.docx_pkg.inventory import build_inventory
from marcut.docx_pkg.opc.validate import validate_package
from marcut.docx_pkg.settings import MetadataCleaningSettings

from tests.docx_io_golden import fixtures as fx

#: Probes whose ``SCRUB_NO_EFFECT`` on this corpus is a known, documented
#: property of the fixture rather than a failure to clean: an extended
#: property whose scrubbed value equals its original ("0", "false").
#: ``story.alt_chunks`` used to be here for its ``w:subDoc`` locator, which
#: ``clean_sub_documents`` (coverage gap A) now owns and removes.
KNOWN_NO_EFFECT_PROBES = frozenset({
    "docprops.app.doc_security",
    "docprops.app.hyperlinks_changed",
    "docprops.app.links_up_to_date",
    "docprops.app.scale_crop",
    "docprops.app.shared_doc",
    "docprops.app.statistics",
    "docprops.app.total_time",
    "docprops.core.revision",
    "settings.proof_state",
})

#: What ``balanced`` deliberately leaves in place, and why. Each of these
#: is closed by ``maximum``.
BALANCED_SURVIVORS = {
    "email": "clean_alt_chunks is off, so the imported MHT keeps its From: header",
    "guid": "clean_sensitivity_labels is opt-in, so the MSIP label guid stays",
    "partner": "clean_glossary is off, so the building block's description stays",
    "workbook": "clean_chart_labels/glossary are off, so the chart's source formula stays",
    "hyperlink": "clean_hyperlink_urls is off, so the hyperlink relationship keeps its target",
    "sub_doc": "clean_sub_documents is off, so the internal sub-document part and its text stay",
}


def _scrub(source: str, output: str, settings) -> dict:
    baseline = validate_package(source)
    dm = DocxMap.load(source)
    dm.harden_document(settings=settings)
    dm.scrub_metadata(settings)
    dm.save(output)
    integrity = validate_package(output, baseline=baseline)
    inventory = build_inventory(
        source, output, settings, mode="scrub",
        actions=getattr(dm, "scrub_actions", None),
        integrity=integrity.as_inventory_dict(),
    )
    return {"inventory": inventory, "integrity": integrity}


@pytest.fixture(scope="module")
def corpus(tmp_path_factory) -> str:
    path = tmp_path_factory.mktemp("leak") / "leak_corpus.docx"
    fx.build_leak_corpus_docx(str(path))
    return str(path)


def test_the_corpus_actually_carries_every_token(corpus):
    """A leak eval that plants nothing proves nothing."""
    present = fx.leak_tokens_present(corpus)
    missing = sorted(set(fx.LEAK_TOKENS) - set(present))
    assert not missing, f"tokens never made it into the fixture: {missing}"


class TestMaximum:
    @pytest.fixture(scope="class")
    def result(self, tmp_path_factory, corpus):
        output = tmp_path_factory.mktemp("max") / "scrubbed.docx"
        settings = MetadataCleaningSettings.from_preset("maximum")
        settings.clean_sensitivity_labels = True
        return {"output": str(output), **_scrub(corpus, str(output), settings)}

    def test_no_leak_token_survives_anywhere_in_the_output(self, result):
        survivors = fx.leak_tokens_present(result["output"])
        assert survivors == {}, f"leaked: {survivors}"

    def test_the_residual_scan_reports_nothing_real(self, result):
        residuals = [
            r for r in result["inventory"].residuals if not r.expected_preserved
        ]
        assert residuals == [], [
            f"{r.token_class}:{r.token} in {r.part} at {r.locator.value}"
            for r in residuals
        ]

    def test_the_scan_actually_ran_with_tokens(self, result):
        scan = result["inventory"].residual_scan
        assert scan["performed"] is True
        assert scan["tokens"] > 0
        assert scan["parts_scanned"] > 0

    def test_the_output_is_a_valid_package(self, result):
        assert result["integrity"].ok
        assert result["inventory"].integrity.ok is True

    def test_python_docx_reopens_the_output(self, result):
        document = docx.Document(result["output"])
        assert document.paragraphs is not None

    def test_no_unexplained_scrub_no_effect(self, result):
        probes = {
            warning["details"].split()[0].partition("=")[2]
            for warning in result["inventory"].warnings
            if warning["code"] == "SCRUB_NO_EFFECT"
        }
        assert probes <= KNOWN_NO_EFFECT_PROBES, sorted(probes - KNOWN_NO_EFFECT_PROBES)

    def test_no_residual_forensic_finding(self, result):
        codes = {finding.code for finding in result["inventory"].forensic_findings}
        assert "RESIDUAL_AFTER_SCRUB" not in codes


class TestBalanced:
    @pytest.fixture(scope="class")
    def result(self, tmp_path_factory, corpus):
        output = tmp_path_factory.mktemp("bal") / "scrubbed.docx"
        settings = MetadataCleaningSettings.from_preset("balanced")
        return {"output": str(output), **_scrub(corpus, str(output), settings)}

    def test_only_the_documented_survivors_remain(self, result):
        survivors = set(fx.leak_tokens_present(result["output"]))
        assert survivors == set(BALANCED_SURVIVORS), {
            "unexpected": sorted(survivors - set(BALANCED_SURVIVORS)),
            "unexpectedly closed": sorted(set(BALANCED_SURVIVORS) - survivors),
        }

    def test_every_reported_residual_is_expected_preserved_or_the_alt_chunk(
        self, result
    ):
        """``expected_preserved`` is a property of the *token*, not of where
        it was found: the altChunk's copy of the address is governed by
        ``clean_alt_chunks`` (off here), but the token itself came from the
        editing-permission surface, which balanced does clean. The residual
        is honest -- the address is still in the output -- so it is reported
        at high severity rather than quietly reclassified."""
        unexpected = [
            r for r in result["inventory"].residuals
            if not r.expected_preserved and r.part != "word/afchunk.mht"
        ]
        assert unexpected == [], [
            f"{r.token_class}:{r.token} in {r.part}" for r in unexpected
        ]

    def test_the_sensitivity_label_guid_is_reported_as_expected_preserved(self, result):
        label_guid = fx.LEAK_TOKENS["guid"]
        matches = [r for r in result["inventory"].residuals if r.token == label_guid]
        assert matches
        assert all(r.expected_preserved for r in matches)

    def test_the_output_is_still_a_valid_package(self, result):
        assert result["integrity"].ok
        docx.Document(result["output"])


class TestContainerExternalTargets:
    """F9: the container's own external relationship targets -- the
    attachedTemplate UNC, an external file path and a hyperlink -- are now
    part of what the independent grep looks for."""

    @pytest.fixture(scope="class")
    def result(self, tmp_path_factory, corpus):
        output = tmp_path_factory.mktemp("external") / "scrubbed.docx"
        settings = MetadataCleaningSettings.from_preset("maximum")
        settings.clean_sensitivity_labels = True
        return {"output": str(output), **_scrub(corpus, str(output), settings)}

    @pytest.mark.parametrize(
        "label", ["template_unc", "external_file", "hyperlink"]
    )
    def test_the_corpus_plants_it(self, corpus, label):
        assert label in fx.leak_tokens_present(corpus)

    @pytest.mark.parametrize(
        "label", ["template_unc", "external_file", "hyperlink"]
    )
    def test_maximum_removes_it(self, result, label):
        assert label not in fx.leak_tokens_present(result["output"])


class TestFieldSurfacesLeftOn:
    """F2: field codes and field caches are metadata, not visible content.

    With ``clean_field_caches``/``clean_identity_fields`` off the values
    stay in the output on purpose, and the scan has to *say so* -- a
    ``FILENAME`` cache naming the author's home directory sits in a
    ``w:t``, and an ``INCLUDETEXT`` share sits in a ``w:instrText``.
    Before the fix both elements were excluded outright and neither was
    ever reported.
    """

    @pytest.fixture(scope="class")
    def result(self, tmp_path_factory, corpus):
        output = tmp_path_factory.mktemp("fields") / "scrubbed.docx"
        settings = MetadataCleaningSettings.from_preset("maximum")
        settings.clean_sensitivity_labels = True
        settings.clean_field_caches = False
        settings.clean_identity_fields = False
        return {"output": str(output), **_scrub(corpus, str(output), settings)}

    def test_the_filename_cache_path_is_reported(self, result):
        token = fx.LEAK_TOKENS["user_path"]
        matches = [r for r in result["inventory"].residuals if r.token == token]
        assert matches, "the surviving FILENAME cache was not reported"
        assert all(r.locator.value.endswith(":t") or r.locator.value.endswith("t")
                   for r in matches)
        # The settings that govern it are off, so it is preserved on
        # purpose rather than a scrub failure.
        assert all(r.expected_preserved for r in matches)
        assert all(r.token_class == "path" for r in matches)

    def test_a_field_code_instruction_is_reported(self, result):
        """The ``INCLUDETEXT`` share, in ``w:instrText``."""
        matches = [
            r for r in result["inventory"].residuals
            if r.locator.value.endswith("instrText")
        ]
        assert matches, "no field-code instruction was scanned"
        assert all(r.expected_preserved for r in matches)

    def test_the_output_is_still_a_valid_package(self, result):
        assert result["integrity"].ok
        docx.Document(result["output"])


class TestSmartArtRedaction:
    """P9: the one leak in this corpus the scrub cannot close.

    SmartArt text is visible document content, so no metadata setting
    removes it -- until P9 nothing scanned it either, and a name typed
    into an org chart survived a full run. The eval mirrors the rest of
    this module: plant the token, run the real path, then grep the output
    ZIP's own bytes for it with no reference to the index or the report
    that claim it was replaced. Word keeps the string twice (the data
    model and its cached drawing), so both copies have to come back
    redacted (R17).
    """

    @staticmethod
    def _run(corpus: str, output: str, report: str, mode: str) -> dict:
        from marcut import pipeline

        env_keys = (
            "MARCUT_METADATA_PRESET",
            "MARCUT_METADATA_SETTINGS_JSON",
            "MARCUT_METADATA_ARGS",
            "MARCUT_SCRUB_REPORT_PATH",
        )
        previous = {key: os.environ.get(key) for key in env_keys}
        try:
            for key in env_keys:
                os.environ.pop(key, None)
            # ``none`` isolates the redaction from the metadata scrub, the
            # same split tests/test_docx_part_coverage.py uses.
            os.environ["MARCUT_METADATA_PRESET"] = "none"
            code, _timings = pipeline.run_redaction(
                input_path=corpus, output_path=output, report_path=report,
                mode=mode, model_id="mock", chunk_tokens=400, overlap=40,
                temperature=0.0, seed=7, debug=False, backend="mock",
            )
        finally:
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
        assert code == 0
        with open(report) as handle:
            return json.load(handle)

    @pytest.fixture(scope="class")
    def rules_result(self, tmp_path_factory, corpus) -> dict:
        directory = tmp_path_factory.mktemp("smartart_rules")
        output = str(directory / "redacted.docx")
        report = str(directory / "report.json")
        return {"output": output, "report": self._run(corpus, output, report, "rules")}

    def test_the_corpus_actually_carries_the_smartart_tokens(self, corpus):
        present = fx.smartart_leak_tokens_present(corpus)
        for label in fx.SMARTART_LEAK_TOKENS:
            assert sorted(present.get(label, [])) == sorted(fx.SMARTART_LEAK_PARTS), (
                f"{label} was not planted in both diagram parts"
            )

    def test_the_email_is_gone_from_both_diagram_parts(self, rules_result):
        survivors = fx.smartart_leak_tokens_present(rules_result["output"])
        assert "email" not in survivors, survivors

    def test_both_diagram_parts_carry_the_placeholder(self, rules_result):
        with zipfile.ZipFile(rules_result["output"]) as zf:
            for part in fx.SMARTART_LEAK_PARTS:
                raw = zf.read(part).decode("utf-8")
                assert "[EMAIL_" in raw, f"{part} kept no placeholder"

    def test_the_run_discloses_the_untracked_edit(self, rules_result):
        warnings = [
            warning for warning in rules_result["report"].get("warnings", [])
            if warning.get("code") == "SMARTART_REDACTED_WITHOUT_TRACKING"
        ]
        assert len(warnings) == 1
        for part in fx.SMARTART_LEAK_PARTS:
            assert part in warnings[0].get("details", "")

    def test_the_spans_name_the_diagram_parts(self, rules_result):
        parts = {
            span.get("part") for span in rules_result["report"]["spans"]
            if span.get("text") == fx.SMARTART_LEAK_TOKENS["email"]
        }
        assert parts == set(fx.SMARTART_LEAK_PARTS)

    def test_a_name_span_is_replaced_in_both_copies(self, tmp_path_factory, corpus):
        """The org-chart case the gap was really about.

        A person's name is an LLM detection, and this suite has no model
        to run (there is no mock *backend* in the pipeline -- ``mode`` is
        what the mock tests vary, and rules never find a name). So the
        span is handed to ``DocxMap`` directly, exactly as the pipeline
        would after detection, and the assertion is still the independent
        grep of the output bytes.
        """
        directory = tmp_path_factory.mktemp("smartart_name")
        output = str(directory / "named.docx")
        token = fx.SMARTART_LEAK_TOKENS["name"]

        dm = DocxMap.load(corpus)
        spans = []
        start = dm.text.find(token)
        while start != -1:
            spans.append({
                "start": start, "end": start + len(token),
                "replacement": "[NAME_1]", "label": "NAME",
            })
            start = dm.text.find(token, start + len(token))
        assert len(spans) == 2, "the name must be indexed in both diagram parts"
        dm.apply_replacements(spans, track_changes=True)
        dm.save(output)

        survivors = fx.smartart_leak_tokens_present(output)
        assert "name" not in survivors, survivors
        with zipfile.ZipFile(output) as zf:
            for part in fx.SMARTART_LEAK_PARTS:
                assert "[NAME_1]" in zf.read(part).decode("utf-8")
        assert any(
            warning["code"] == "SMARTART_REDACTED_WITHOUT_TRACKING"
            for warning in dm.warnings
        )
