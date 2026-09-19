"""F16: docProps scrub failures are structured warnings, not stdout prints.

``PythonKitBridge`` does not capture Python's stdout, so a ``print()`` from
the scrub path is invisible to a user of the packaged app. Both docProps
failure paths now append ``CORE_PROPS_CLEAN_FAILED`` /
``APP_PROPS_CLEAN_FAILED`` to the same warnings list every other failure in
``MetadataHardener`` uses.

Also covers the ``ScrubAction`` trail the inventory's before/after pairing
reads: appending to it must never change scrub behavior.
"""
from __future__ import annotations

from typing import Any, Dict, List

import pytest
from lxml import etree

from marcut.docx_pkg.hardening import MetadataHardener
from marcut.docx_pkg.probes.base import Action, ScrubAction
from marcut.docx_pkg.settings import MetadataCleaningSettings

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


class _ExplodingRels:
    """A relationship collection that fails the moment it is walked."""

    def values(self):
        raise RuntimeError("simulated docProps failure")


class _Package:
    def __init__(self):
        self.rels = _ExplodingRels()
        self.parts: List[Any] = []


class _Part:
    def __init__(self):
        self.package = _Package()
        self.rels: Dict[str, Any] = {}


class _CoreProperties:
    author = ""
    last_modified_by = ""
    comments = ""
    title = ""
    subject = ""
    keywords = ""
    category = ""
    content_status = ""
    revision = 1
    identifier = ""
    language = ""
    version = ""
    last_printed = None
    created = None
    modified = None


class _Settings:
    def __init__(self):
        self.element = etree.fromstring(f'<w:settings xmlns:w="{W_NS}"/>'.encode())


class _FakeDoc:
    def __init__(self):
        self.core_properties = _CoreProperties()
        self.part = _Part()
        self.settings = _Settings()
        self.element = etree.fromstring(f'<w:document xmlns:w="{W_NS}"/>'.encode())


@pytest.fixture()
def hardener():
    warnings: List[Dict[str, Any]] = []
    return MetadataHardener(_FakeDoc(), warnings, lambda: iter(()))


def _codes(hardener) -> List[str]:
    return [w["code"] for w in hardener.warnings]


class TestDocPropsFailureWarnings:
    def test_core_props_failure_is_a_warning(self, hardener):
        hardener.scrub_metadata(MetadataCleaningSettings())
        assert "CORE_PROPS_CLEAN_FAILED" in _codes(hardener)

    def test_app_props_failure_is_a_warning(self, hardener):
        hardener.scrub_metadata(MetadataCleaningSettings())
        assert "APP_PROPS_CLEAN_FAILED" in _codes(hardener)

    def test_warnings_carry_the_underlying_detail(self, hardener):
        hardener.scrub_metadata(MetadataCleaningSettings())
        failures = [
            w for w in hardener.warnings
            if w["code"] in ("CORE_PROPS_CLEAN_FAILED", "APP_PROPS_CLEAN_FAILED")
        ]
        assert failures
        for warning in failures:
            assert "simulated docProps failure" in warning.get("details", "")
            assert warning["message"]

    def test_nothing_is_printed_to_stdout(self, hardener, capsys):
        hardener.scrub_metadata(MetadataCleaningSettings())
        captured = capsys.readouterr()
        assert "[MARCUT]" not in captured.out
        assert "cleaning failed" not in captured.out

    def test_failure_does_not_raise(self, hardener):
        hardener.scrub_metadata(MetadataCleaningSettings())  # must not raise

    def test_no_print_call_survives_in_the_module(self):
        import inspect

        import marcut.docx_pkg.hardening as hardening_module

        source = inspect.getsource(hardening_module)
        assert "print(f\"[MARCUT]" not in source


class TestScrubActions:
    def test_actions_start_empty_and_record_failures(self, hardener):
        assert hardener.actions == []
        hardener.scrub_metadata(MetadataCleaningSettings())
        failed = [a for a in hardener.actions if a.action is Action.FAILED]
        assert {a.part for a in failed} == {"docProps/core.xml", "docProps/app.xml"}

    def test_actions_are_scrub_action_records(self, hardener):
        hardener.scrub_metadata(MetadataCleaningSettings())
        assert all(isinstance(a, ScrubAction) for a in hardener.actions)
        assert all(a.probe_id for a in hardener.actions)

    def test_action_key_pairs_on_probe_and_part(self):
        action = ScrubAction("settings.rsids", Action.REMOVED, "word/settings.xml")
        assert action.key() == ("settings.rsids", "word/settings.xml", "")


class TestRealDocumentActionTrail:
    """On a real document the hardener records what it actually removed."""

    def test_rsid_and_settings_removals_are_recorded(self, tmp_path):
        from docx import Document

        from marcut.docx_pkg.document import DocxMap

        path = tmp_path / "doc.docx"
        document = Document()
        document.add_paragraph("hello")
        document.save(str(path))

        dm = DocxMap.load(str(path))
        settings = MetadataCleaningSettings()
        dm.scrub_metadata(settings)
        actions = dm._hardening.actions
        assert actions, "a default scrub must record at least one action"
        assert all(isinstance(a, ScrubAction) for a in actions)
        assert not [a for a in actions if a.action is Action.FAILED]
