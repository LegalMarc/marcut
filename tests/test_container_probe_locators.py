"""F9: container-probe locators must be stable, not derived from whichever
relationship happens to survive first.

Before the fix, ``_external_targets_inspect``/``_ole_sources_inspect``/
``_hyperlink_rels_inspect``/``_ink_inspect`` set ``locator_value`` to the
first matching hit's own ``.rels`` path. Two calls over the same package
with a different subset of surviving relationships (e.g. before vs. after a
scrub, or simply dict/set iteration order) could then report a *different*
locator for the same probe id + part, which defeats the pairing
``ProbeFinding.key()`` (``(probe_id, part, locator)``) depends on.
"""
from __future__ import annotations

from marcut.docx_pkg.opc.package import PartKind, Relationship, RelGraph
from marcut.docx_pkg.probes import container as container_probes
from marcut.docx_pkg.probes.base import InspectContext
from marcut.docx_pkg.settings import MetadataCleaningSettings


class _FakePart:
    def __init__(self, name: str, kind=PartKind.OTHER):
        self.name = name
        self.kind = kind


class _FakePkg:
    """Just enough of ``OpcPackage``'s surface for the container probes."""

    def __init__(self, rels):
        self.rels = RelGraph(rels)

    def parts_of_kind(self, *kinds):
        return []


def _ctx() -> InspectContext:
    return InspectContext(
        settings=MetadataCleaningSettings(), warnings=[], max_samples=20, max_string_chars=20_000,
    )


def _external_hyperlink(r_id: str, target: str) -> Relationship:
    return Relationship(
        source_part="word/document.xml",
        rels_path="word/_rels/document.xml.rels",
        r_id=r_id,
        reltype="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
        target=target,
        target_mode="External",
        resolved=None,
    )


class TestHyperlinkRelsLocatorIsStable:
    def test_locator_unaffected_by_which_relationship_survives(self):
        rel_a = _external_hyperlink("rId1", "https://a.example.com")
        rel_b = _external_hyperlink("rId2", "https://b.example.com")

        before = container_probes._hyperlink_rels_inspect(_FakePkg([rel_a, rel_b]), _ctx())
        # As if scrubbing removed rel_a -- the "first hit" is now different.
        after = container_probes._hyperlink_rels_inspect(_FakePkg([rel_b]), _ctx())

        assert before and after
        assert before[0].locator_value == after[0].locator_value == "*.rels"


class TestExternalTargetsLocatorIsStable:
    def test_locator_unaffected_by_which_relationship_survives(self):
        rel_a = Relationship(
            "word/document.xml", "word/_rels/document.xml.rels", "rId1",
            "http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject",
            "C:\\Users\\alice\\Documents\\source.xlsx", "External", None,
        )
        rel_b = Relationship(
            "word/document.xml", "word/_rels/document.xml.rels", "rId2",
            "http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject",
            "C:\\Users\\bob\\Documents\\source.xlsx", "External", None,
        )
        from marcut.docx_pkg.opc.targets import is_user_path

        inspect = container_probes._external_targets_inspect(is_user_path)
        before = inspect(_FakePkg([rel_a, rel_b]), _ctx())
        after = inspect(_FakePkg([rel_b]), _ctx())

        assert before and after
        assert before[0].locator_value == after[0].locator_value == "*.rels"


class TestInkRelsLocatorIsStable:
    def test_locator_unaffected_by_which_relationship_survives(self):
        rel_a = Relationship(
            "word/document.xml", "word/_rels/document.xml.rels", "rId1",
            "http://schemas.microsoft.com/office/2007/relationships/ink",
            "ink/ink1.xml", "Internal", "word/ink/ink1.xml",
        )
        rel_b = Relationship(
            "word/document.xml", "word/_rels/document.xml.rels", "rId2",
            "http://schemas.microsoft.com/office/2007/relationships/ink",
            "ink/ink2.xml", "Internal", "word/ink/ink2.xml",
        )
        before = container_probes._ink_inspect(_FakePkg([rel_a, rel_b]), _ctx())
        after = container_probes._ink_inspect(_FakePkg([rel_b]), _ctx())

        rel_finding_before = next(f for f in before if f.locator_kind.value == "rel")
        rel_finding_after = next(f for f in after if f.locator_kind.value == "rel")
        assert rel_finding_before.locator_value == rel_finding_after.locator_value == "*.rels"
