"""List identifiers in ``word/numbering.xml`` (P6).

Word generates a ``w:nsid`` once, when a list is first created, and copies
it wherever that list is pasted. Two documents that share an nsid share a
list definition, and in practice an ancestor -- which makes it one of the
cheapest correlations in a package and one of the least known, since
nothing in Word's UI or in Document Inspector mentions it. ``w:tmpl`` is
the same idea for the list template.

They are *renumbered*, not removed: Word joins a list to its restarts
through the nsid, so a numbering part with none of them is a numbering part
Word will rebuild. Deterministic sequential values destroy the correlation
and keep the join.
"""

from __future__ import annotations

from typing import Any, Dict, List

from ._util import NS, part_xml
from .base import (
    Action,
    Category,
    InspectContext,
    LocatorKind,
    ProbeFinding,
    ProbeSpec,
    Scope,
    Severity,
)

_W = NS["w"]

NUMBERING_PART = "word/numbering.xml"
GLOSSARY_NUMBERING_PART = "word/glossary/numbering.xml"

#: The attributes this probe rewrites, and the element carrying each.
_ID_TAGS = ("nsid", "tmpl")


def _is_numbering_part(name: str) -> bool:
    return name.lower() in (NUMBERING_PART, GLOSSARY_NUMBERING_PART)


def _sequential_value(state: Dict[str, Any], tag: str, original: str) -> str:
    """A deterministic replacement for one nsid/tmpl.

    Sequential in first-encounter order through one shared map, so the
    glossary's numbering part and the document's agree if they happen to
    reference the same original -- and so a hash of the original, which
    would still be a correlation identifier, is never used.
    """
    mapping: Dict[str, str] = state.setdefault(f"numbering.{tag}", {})
    if original not in mapping:
        mapping[original] = f"{len(mapping) + 1:08X}"
    return mapping[original]


def _numbering_ids_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    findings: List[ProbeFinding] = []
    for name in (NUMBERING_PART, GLOSSARY_NUMBERING_PART):
        root = part_xml(pkg, name)
        if root is None:
            continue
        values: Dict[str, List[str]] = {tag: [] for tag in _ID_TAGS}
        names: List[str] = []
        for tag in _ID_TAGS:
            for element in root.iter(f"{{{_W}}}{tag}"):
                value = element.get(f"{{{_W}}}val")
                if value:
                    values[tag].append(value)
        for element in root.iter(f"{{{_W}}}abstractNum"):
            label = element.find(f"{{{_W}}}name")
            if label is not None and label.get(f"{{{_W}}}val"):
                names.append(label.get(f"{{{_W}}}val"))
        cleanup = len(list(root.iter(f"{{{_W}}}numIdMacAtCleanup")))
        total = sum(len(v) for v in values.values()) + cleanup
        if not total:
            continue
        nsids = sorted(set(values["nsid"]))
        findings.append(ProbeFinding(
            part=name,
            locator_kind=LocatorKind.ATTRIBUTE,
            locator_value="w:abstractNum/w:nsid | w:tmpl",
            before={
                "nsid": nsids,
                "tmpl": sorted(set(values["tmpl"])),
                "numIdMacAtCleanup": cleanup,
                # Report-only: a list's own name is template provenance but
                # removing it changes what Word shows in the list gallery.
                "abstractNum names": sorted(set(names)),
            },
            count=total,
            samples=ctx.sample(nsids),
            category=Category.CORRELATION_IDS,
            evidence=[f"{len(nsids)} distinct list nsid(s)"],
            correlation_values=(
                [("list_nsid", value) for value in nsids]
                + [("list_tmpl", value) for value in sorted(set(values["tmpl"]))]
            ),
        ))
    return findings


class NumberingIdsProbe:
    """``clean_numbering_ids``: renumber the list correlation identifiers."""

    id = "numbering.ids"

    spec = ProbeSpec(
        id=id,
        surface="word/numbering.xml w:nsid, w:tmpl and w:numIdMacAtCleanup",
        category=Category.CORRELATION_IDS,
        default_severity=Severity.MEDIUM,
        settings=("clean_numbering_ids",),
        scope=Scope.ZIP_STREAM,
        glossary_key="Numbering Identifiers",
        parts=(NUMBERING_PART,),
        explanation=(
            "Word assigns a list nsid once and copies it wherever the list is pasted, "
            "so two documents sharing one share a list definition and usually an ancestor."
        ),
    )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        return _numbering_ids_inspect(pkg, ctx)

    def apply(self, editor, settings, plan, ctx) -> bool:
        del plan
        if not settings.clean_numbering_ids or not _is_numbering_part(editor.name):
            return False
        root = editor.parse()
        if root is None:
            return False
        renumbered = 0
        for tag in _ID_TAGS:
            for element in root.iter(f"{{{_W}}}{tag}"):
                original = element.get(f"{{{_W}}}val")
                if not original:
                    continue
                replacement = _sequential_value(ctx.state, tag, original)
                if replacement != original:
                    element.set(f"{{{_W}}}val", replacement)
                    renumbered += 1
        removed = 0
        for element in list(root.iter(f"{{{_W}}}numIdMacAtCleanup")):
            parent = element.getparent()
            if parent is not None:
                parent.remove(element)
                removed += 1
        if not renumbered and not removed:
            return False
        editor.write(root)
        ctx.record(
            self.id,
            Action.REPLACED,
            part=editor.name,
            detail=f"{renumbered} nsid/tmpl value(s) renumbered, {removed} cleanup marker(s) removed",
            locator_value="w:abstractNum/w:nsid | w:tmpl",
        )
        return True


def build_probes() -> List[Any]:
    return [NumberingIdsProbe()]


__all__ = ["NUMBERING_PART", "NumberingIdsProbe", "build_probes"]
