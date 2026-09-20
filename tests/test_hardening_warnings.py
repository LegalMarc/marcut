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


class _ExplodingItemsRels:
    """A relationship collection that fails on ``.items()`` specifically --
    what the relationship/comment cleanup block in ``scrub_metadata`` walks,
    as opposed to the ``.values()`` the app.xml scan walks."""

    def items(self):
        raise RuntimeError("simulated relationship-cleanup failure")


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


@pytest.fixture()
def relationship_failure_hardener():
    """A doc whose ``part.rels`` (not ``part.package.rels``) explodes, so
    the relationship-cleanup except-block fires too, not just the docProps
    ones."""
    doc = _FakeDoc()
    doc.part.rels = _ExplodingItemsRels()
    warnings: List[Dict[str, Any]] = []
    return MetadataHardener(doc, warnings, lambda: iter(()))


def _codes(hardener) -> List[str]:
    return [w["code"] for w in hardener.warnings]


class TestDocPropsFailureWarnings:
    """P8 moved both docProps scrubs into ``probes/docprops.py``; the two
    warning codes and the ``FAILED`` action moved with them, so this drives
    the probes rather than ``MetadataHardener``."""

    @staticmethod
    def _run(part_name: str):
        from marcut.docx_pkg.probes.base import ScrubContext
        from marcut.docx_pkg.probes.registry import REGISTRY

        class _ExplodingEditor:
            name = part_name

            def parse(self):
                raise RuntimeError("simulated docProps failure")

        from marcut.docx_pkg.probes.docprops import APP_PROPERTIES, CORE_PROPERTIES

        table = CORE_PROPERTIES if part_name.endswith("core.xml") else APP_PROPERTIES
        moved = {row[1] for row in table}
        ctx = ScrubContext(settings=MetadataCleaningSettings())
        settings = MetadataCleaningSettings()
        for probe in REGISTRY:
            if probe.spec.id in moved and hasattr(probe, "apply"):
                probe.apply(_ExplodingEditor(), settings, None, ctx)
        return ctx

    def test_core_props_failure_is_a_warning(self):
        ctx = self._run("docProps/core.xml")
        assert "CORE_PROPS_CLEAN_FAILED" in [w["code"] for w in ctx.warnings]

    def test_app_props_failure_is_a_warning(self):
        ctx = self._run("docProps/app.xml")
        assert "APP_PROPS_CLEAN_FAILED" in [w["code"] for w in ctx.warnings]

    def test_warnings_carry_the_underlying_detail(self):
        for part in ("docProps/core.xml", "docProps/app.xml"):
            ctx = self._run(part)
            failures = [
                w for w in ctx.warnings
                if w["code"] in ("CORE_PROPS_CLEAN_FAILED", "APP_PROPS_CLEAN_FAILED")
            ]
            assert failures, part
            for warning in failures:
                assert "simulated docProps failure" in warning.get("details", "")
                assert warning["message"]

    def test_the_failure_is_recorded_as_a_scrub_action(self):
        for part in ("docProps/core.xml", "docProps/app.xml"):
            ctx = self._run(part)
            failed = [a for a in ctx.actions if a.action is Action.FAILED]
            assert failed, part
            assert {a.part for a in failed} == {part}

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
    def test_actions_start_empty_and_record_failures(
        self, relationship_failure_hardener
    ):
        """P8: the docProps failures moved to the probes (above), so the
        hardener's own remaining failure path is the relationship walk."""
        hardener = relationship_failure_hardener
        assert hardener.actions == []
        hardener.scrub_metadata(MetadataCleaningSettings())
        failed = [a for a in hardener.actions if a.action is Action.FAILED]
        assert failed
        assert all(a.probe_id for a in failed)

    def test_actions_are_scrub_action_records(self, hardener):
        hardener.scrub_metadata(MetadataCleaningSettings())
        assert all(isinstance(a, ScrubAction) for a in hardener.actions)
        assert all(a.probe_id for a in hardener.actions)

    def test_action_key_pairs_on_probe_and_part(self):
        action = ScrubAction("settings.rsids", Action.REMOVED, "word/settings.xml")
        assert action.key() == ("settings.rsids", "word/settings.xml", "")


class TestFailureRecordingReachesEveryClaimedSpec:
    """F2/N4(a): every ``*_CLEAN_FAILED`` except-block must record a
    ``ScrubAction FAILED`` under the dotted prefix of the setting(s)/surface
    it was cleaning, using a real registry spec id -- not a coarse id no
    probe claims, which the inventory's dotted-prefix matching would never
    reach.
    """

    def test_relationship_cleanup_failure_records_every_surface_it_covers(
        self, relationship_failure_hardener
    ):
        relationship_failure_hardener.scrub_metadata(MetadataCleaningSettings())
        codes = _codes(relationship_failure_hardener)
        assert "RELATIONSHIP_CLEAN_FAILED" in codes

        failed_ids = {
            a.probe_id for a in relationship_failure_hardener.actions if a.action is Action.FAILED
        }
        # Every setting the relationship-cleanup try-block could have acted
        # on (all True by MetadataCleaningSettings() defaults) must have a
        # recorded failure under its owning probe.
        assert {
            "container.glossary", "container.vba", "container.signatures",
            "docprops.custom", "container.comments_visible", "container.comments_state",
        } <= failed_ids

    def test_every_recorded_failure_probe_id_is_a_real_registry_spec_prefix(
        self, relationship_failure_hardener
    ):
        """A recorded id need not be an exact spec id (``docprops.core``,
        pre-existing, is a coarse id covering ``docprops.core.creator`` etc
        via the inventory's dotted-prefix matching) but it must be either
        one, or an actual prefix of one -- never a made-up id nothing in
        the registry would ever pick up.
        """
        from marcut.docx_pkg.probes.registry import REGISTRY

        relationship_failure_hardener.scrub_metadata(MetadataCleaningSettings())
        real_ids = {spec.id for spec in REGISTRY.specs}

        def _covers_at_least_one_spec(probe_id: str) -> bool:
            if probe_id in real_ids:
                return True
            return any(spec_id.startswith(probe_id + ".") for spec_id in real_ids)

        failed = [
            a for a in relationship_failure_hardener.actions if a.action is Action.FAILED
        ]
        assert failed, "the exploding fixture must actually produce failures"
        for action in failed:
            assert _covers_at_least_one_spec(action.probe_id), (
                f"recorded failure probe_id {action.probe_id!r} matches no registry spec"
            )

    def test_hyperlink_hardening_failure_is_recorded(self):
        """``harden_document``'s except-block (a different method from
        ``scrub_metadata``) must also record a failure."""
        doc = _FakeDoc()

        class _ExplodingHyperlinkRels(dict):
            def items(self):
                raise RuntimeError("simulated hyperlink hardening failure")

        doc.part.rels = _ExplodingHyperlinkRels()
        warnings: List[Dict[str, Any]] = []
        hardener = MetadataHardener(doc, warnings, lambda: iter(()))
        hardener.harden_document(settings=MetadataCleaningSettings())
        assert "HARDEN_HYPERLINK_CLEAN_FAILED" in _codes(hardener)
        failed_ids = {a.probe_id for a in hardener.actions if a.action is Action.FAILED}
        assert {"story.hyperlinks", "container.hyperlink_rels"} <= failed_ids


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


class TestHyperlinkUnlinking:
    """``clean_hyperlink_urls`` removes addresses, not internal navigation.

    ``_unlink_hyperlinks`` unwrapped every ``w:hyperlink``, anchor-only
    ones included, so a table-of-contents entry and every cross-reference
    lost its link -- contradicting the probe docstring, the design doc and
    the glossary, all of which say the anchor is kept.
    """

    R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

    def _document(self, tmp_path):
        from docx import Document

        from marcut.docx_pkg.document import DocxMap

        path = tmp_path / "links.docx"
        document = Document()
        document.add_paragraph("body")
        document.save(str(path))

        dm = DocxMap.load(str(path))
        body = dm.doc.element.body
        for attributes in (
            {f"{{{self.R_NS}}}id": "rIdLink"},
            {f"{{{W_NS}}}anchor": "_Toc900100"},
        ):
            paragraph = etree.SubElement(body, f"{{{W_NS}}}p")
            link = etree.SubElement(paragraph, f"{{{W_NS}}}hyperlink", attributes)
            run = etree.SubElement(link, f"{{{W_NS}}}r")
            etree.SubElement(run, f"{{{W_NS}}}t").text = "linked text"
        return dm

    def _links(self, dm):
        return list(dm.doc.element.body.iter(f"{{{W_NS}}}hyperlink"))

    def test_an_anchor_only_hyperlink_survives(self, tmp_path):
        dm = self._document(tmp_path)
        assert len(self._links(dm)) == 2
        dm._hardening._unlink_hyperlinks()
        links = self._links(dm)
        assert [link.get(f"{{{W_NS}}}anchor") for link in links] == ["_Toc900100"]

    def test_an_addressed_hyperlink_is_still_unwrapped(self, tmp_path):
        dm = self._document(tmp_path)
        dm._hardening._unlink_hyperlinks()
        links = self._links(dm)
        assert not [link for link in links if link.get(f"{{{self.R_NS}}}id")]
        text = "".join(
            t.text or "" for t in dm.doc.element.body.iter(f"{{{W_NS}}}t")
        )
        assert text.count("linked text") == 2


class TestEveryStreamWarningGoesThroughScrubContext:
    """P8-F8/F7: one owner for the shape of a warning.

    ``ScrubContext.warn`` exists so a stream probe cannot invent a
    warning shape -- but eight probes were still appending the dict
    literal themselves, which is how a warning with no ``code`` (or a
    ``msg`` key) reaches the report and the Swift side silently drops it.
    Two guards: no probe module builds the dict any more, and every
    warning a real scrub emits carries both keys.
    """

    def test_no_probe_module_appends_a_warning_dict(self):
        import pathlib

        root = (
            pathlib.Path(__file__).resolve().parents[1]
            / "src" / "python" / "marcut" / "docx_pkg"
        )
        assert root.is_dir(), root
        offenders = [
            str(path.relative_to(root))
            for path in root.rglob("*.py")
            if "ctx.warnings.append" in path.read_text(encoding="utf-8")
        ]
        assert offenders == []

    def test_every_warning_a_scrub_emits_has_a_code_and_a_message(self, tmp_path):
        from marcut.docx_pkg.settings import MetadataCleaningSettings as Settings
        from marcut.docx_pkg.zip_postprocess import rewrite_docx_zip
        from tests.docx_io_golden import fixtures as fx

        source = tmp_path / "kitchen_sink_v2.docx"
        fx.build_kitchen_sink_v2_docx(str(source))
        warnings: List[Dict[str, Any]] = []
        rewrite_docx_zip(
            str(source), Settings.from_preset("maximum"), warnings=warnings
        )
        assert warnings, "the kitchen sink provokes at least one stream warning"
        for warning in warnings:
            assert isinstance(warning, dict), warning
            assert warning.get("code"), warning
            assert warning.get("message"), warning
            assert set(warning) <= {"code", "message", "details"}, warning
