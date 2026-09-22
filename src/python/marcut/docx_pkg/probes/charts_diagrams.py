"""Chart source data, and the narrowing of the chart-label scrub (P6).

Two concerns on the same parts:

``clean_chart_caches`` (new) is about where a chart's numbers *came from*.
``c:f`` holds the formula for each series -- ``'Q3 pipeline'!$B$2:$B$14``
names a worksheet, which is routinely a client or a matter.
``c:externalData`` is the relationship to the cached workbook part, whose
own ``docProps`` the chart never shows anyone. ``c:numCache`` is
deliberately left alone: it holds the plotted values, and a chart without
it renders empty.

``clean_chart_labels`` (deepened) used to blank the text of *every*
element whose local name was ``v`` or ``t`` anywhere in a chart part
(F14). In a chart part ``c:v`` is also the element holding each cached
*number* in ``c:numCache``, so the blanket rule emptied the data the chart
plots -- a scrub that turned every charted document into an empty axis.
It now touches text labels only: ``c:tx`` (series and axis titles),
``c:title``, and the ``c:pt/c:v`` values inside a *string* cache.
"""

from __future__ import annotations

from typing import Any, List, Set, Tuple

from ..opc.package import PartKind
from ._util import NS, local_name, xml_parts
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

_C = "http://schemas.openxmlformats.org/drawingml/2006/chart"
_CX = "http://schemas.microsoft.com/office/drawing/2014/chartex"
_R = NS["r"]

#: The caches that hold *numbers*. Their ``c:v`` children are the chart's
#: data, not a label, and neither setting touches them (F14).
NUMERIC_CACHE_TAGS = frozenset({"numCache", "numLit", "numRef"})
#: The caches that hold *text*.
STRING_CACHE_TAGS = frozenset({"strCache", "strLit", "strRef", "multiLvlStrCache", "multiLvlStrRef"})
#: A chartEx part spells its category labels as ``cx:pt`` under a
#: ``cx:strDim``; the same element under ``cx:numDim`` is a plotted number.
CHARTEX_STRING_DIM_TAGS = frozenset({"strDim"})
CHARTEX_NUMERIC_DIM_TAGS = frozenset({"numDim"})
#: Print header/footer text a chart part can carry (``c:printSettings`` /
#: ``cx:printSettings`` > ``headerFooter``): prose a user typed, not data.
HEADER_FOOTER_TEXT_TAGS = frozenset({
    "oddHeader", "oddFooter", "evenHeader", "evenFooter", "firstHeader", "firstFooter",
})
#: Attributes that carry authored label text: a chartEx dimension level's
#: ``name`` (the heading of a category or value level, "Department").
LABEL_ATTRIBUTES = {"lvl": ("name",)}

CHART_PART_PREFIX = "word/charts/"

#: What a redacted chart label reads as. Blank rather than a placeholder:
#: a chart axis is not a place a reader expects prose.
BLANK_LABEL = ""


def is_chart_part(name: str) -> bool:
    lowered = name.lower()
    return lowered.startswith(CHART_PART_PREFIX) and lowered.endswith(".xml")


def _ancestor_local_names(element) -> Set[str]:
    names: Set[str] = set()
    node = element.getparent()
    while node is not None:
        if isinstance(node.tag, str):
            names.add(local_name(node.tag))
        node = node.getparent()
    return names


def is_label_text(element) -> bool:
    """Is this element cached *label* text rather than cached data?

    ``a:t`` is always label text (a title's rich-text run). ``c:v`` is
    label text only inside a string cache; inside ``c:numCache`` it is one
    of the plotted numbers. A modern chartEx part uses neither: its
    category labels are ``cx:pt`` elements under a ``cx:strDim``, and the
    same element under a ``cx:numDim`` is a plotted number. Its titles,
    series names and custom data labels are ``cx:v`` under ``cx:txData``
    (itself under ``cx:tx``) or ``a:t`` under ``cx:rich`` -- the same two
    rules cover them. A print header/footer is prose (coverage gap D; the
    decision table is in ``docs/design/metadata_inventory_v2.md``).
    """
    if not isinstance(element.tag, str):
        return False
    name = local_name(element.tag)
    if name == "t":
        return True
    if name in HEADER_FOOTER_TEXT_TAGS:
        return "headerFooter" in _ancestor_local_names(element)
    if name == "pt":
        ancestors = _ancestor_local_names(element)
        if ancestors & CHARTEX_NUMERIC_DIM_TAGS:
            return False
        return bool(ancestors & CHARTEX_STRING_DIM_TAGS)
    if name != "v":
        return False
    ancestors = _ancestor_local_names(element)
    if ancestors & NUMERIC_CACHE_TAGS:
        return False
    return bool(ancestors & STRING_CACHE_TAGS) or "tx" in ancestors


def label_attributes(element) -> Tuple[str, ...]:
    """The attributes of ``element`` that carry authored label text: a
    chartEx ``cx:lvl/@name`` (in either dimension -- a level's heading is
    prose whether the points under it are words or numbers)."""
    if not isinstance(element.tag, str):
        return ()
    return LABEL_ATTRIBUTES.get(local_name(element.tag), ())


def clean_chart_labels(root) -> bool:
    """Blank the cached *label* text in one chart part. Returns changed."""
    changed = False
    for element in root.iter():
        if is_label_text(element) and (element.text or "").strip():
            element.text = BLANK_LABEL
            changed = True
        for attribute in label_attributes(element):
            for key in list(element.attrib):
                if local_name(key) == attribute and element.get(key, "").strip():
                    element.set(key, BLANK_LABEL)
                    changed = True
    return changed


# -- chart caches ----------------------------------------------------------


def _chart_caches_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    findings: List[ProbeFinding] = []
    for part, root in xml_parts(pkg, PartKind.CHART):
        formulas = [
            (element.text or "").strip()
            for element in root.iter()
            if isinstance(element.tag, str)
            and local_name(element.tag) == "f"
            and (element.text or "").strip()
        ]
        external = [
            element.get(f"{{{_R}}}id") or ""
            for element in root.iter()
            if isinstance(element.tag, str) and local_name(element.tag) == "externalData"
        ]
        if not formulas and not external:
            continue
        findings.append(ProbeFinding(
            part=part.name,
            locator_kind=LocatorKind.XPATH,
            locator_value="c:f | c:externalData",
            before={"formulas": sorted(set(formulas)), "externalData": external},
            count=len(formulas) + len(external),
            samples=ctx.sample(sorted(set(formulas))),
            category=Category.CONTENT_LEAKAGE,
            evidence=[f"{len(external)} cached workbook link(s)"],
            location_values=sorted(set(formulas)),
        ))
    return findings


class ChartCachesProbe:
    """``clean_chart_caches``: a chart's source, not its labels."""

    id = "charts.caches"

    spec = ProbeSpec(
        id=id,
        surface="word/charts/*.xml c:f formulas, c:externalData and c:userShapes links",
        category=Category.CONTENT_LEAKAGE,
        default_severity=Severity.MEDIUM,
        settings=("clean_chart_caches",),
        scope=Scope.ZIP_STREAM,
        glossary_key="Chart Source Data",
        parts=(CHART_PART_PREFIX,),
        scanned_by_redaction=False,
        explanation=(
            "A chart's c:f names the worksheet and range each series came from, and "
            "c:externalData points at a whole cached workbook."
        ),
    )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        return _chart_caches_inspect(pkg, ctx)

    def plan(self, zin, items, settings):
        """Resolve the relationship ids of the cached workbooks to drop.

        ``c:externalData`` is the only thing that references the embedded
        workbook part, so removing the element without the relationship
        leaves an orphan, and removing the relationship without the element
        leaves a dangling ``r:id`` -- which is what ``validate_package``
        fails an output on. Both, in one plan.
        """
        from ..opc.names import rels_source_part
        from ..xml_utils import _safe_fromstring
        from .base import RemovalPlan

        plan = RemovalPlan()
        if not settings.clean_chart_caches:
            return plan
        for item in items:
            name = item.filename
            if not name.endswith(".rels"):
                continue
            source = rels_source_part(name)
            if not source or not is_chart_part(source):
                continue
            try:
                root = _safe_fromstring(zin.read(name))
            except Exception:
                continue
            for rel in root:
                if not (rel.get("Type") or "").endswith("/package"):
                    continue
                rel_id = rel.get("Id") or ""
                target = rel.get("Target") or ""
                if not rel_id:
                    continue
                plan.removed_relationship_ids.setdefault(name, set()).add(rel_id)
                if (rel.get("TargetMode") or "") != "External" and target:
                    from ..opc.names import resolve_target

                    plan.removed_parts.add(resolve_target(name, target).lstrip("/"))
        return plan

    def apply(self, editor, settings, plan, ctx) -> bool:
        del plan
        if not settings.clean_chart_caches or not is_chart_part(editor.name):
            return False
        root = editor.parse()
        if root is None:
            return False
        formulas = 0
        removed = 0
        for element in list(root.iter()):
            if not isinstance(element.tag, str):
                continue
            name = local_name(element.tag)
            if name == "f" and (element.text or "").strip():
                # The formula is removed, the cache it labels is kept: the
                # chart keeps rendering from the cache and stops naming the
                # workbook it was built from.
                parent = element.getparent()
                if parent is not None:
                    parent.remove(element)
                    formulas += 1
            elif name in ("externalData", "userShapes"):
                parent = element.getparent()
                if parent is not None:
                    parent.remove(element)
                    removed += 1
        if not formulas and not removed:
            return False
        editor.write(root)
        ctx.record(
            self.id,
            Action.REMOVED,
            part=editor.name,
            detail=f"{formulas} source formula(s), {removed} external-data reference(s)",
            locator_value="c:f | c:externalData",
        )
        return True


def _sequential_series_id(state, original: str) -> str:
    """A deterministic replacement for one ``cx:series/@uniqueId``.

    Sequential in first-encounter order through one shared map, keyed on
    the original value, so a second part that carried the same id would
    be rewritten to the same replacement -- the ``numbering._sequential_value``
    precedent. Neither a hash of the original (still a correlation id) nor a
    fixed per-tool GUID (a "scrubbed by Marcut" signature, review D-F7)
    is used: ``{00000000-0000-0000-0000-00000000000N}`` is as bland as the
    ``00000001`` a list nsid becomes.
    """
    mapping = state.setdefault("charts.chartex.series_ids", {})
    if original not in mapping:
        mapping[original] = f"{{00000000-0000-0000-0000-{len(mapping) + 1:012X}}}"
    return mapping[original]


class ChartExMetadataProbe:
    """Report-only: a chartEx part's own source metadata.

    ``word/charts/chartEx*.xml`` is a modern chart (waterfall, funnel,
    treemap, histogram, sunburst) in the ``cx:`` namespace. It is document
    *content*, not a Microsoft extension decoration -- classifying it as
    the latter is what reduced such a part to an empty ``cx:chartSpace``
    under the shipped defaults until P6 (see ``opc/namespaces.py``). Its
    ``cx:externalData`` and ``cx:f`` are the same surface as the ``c:``
    ones above and are scrubbed by the same setting; this probe exists so
    the part is reported rather than silently covered.
    """

    id = "charts.chartex"

    spec = ProbeSpec(
        id=id,
        surface="word/charts/chartEx*.xml source metadata",
        category=Category.CONTENT_LEAKAGE,
        default_severity=Severity.LOW,
        settings=("clean_chart_caches",),
        scope=Scope.ZIP_STREAM,
        glossary_key="Chart Source Data",
        parts=(CHART_PART_PREFIX,),
        scanned_by_redaction=False,
    )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        findings: List[ProbeFinding] = []
        for part in sorted(pkg.parts.values(), key=lambda p: p.name):
            if "chartex" not in part.name.lower():
                continue
            root = pkg.xml_of(part.name)
            if root is None or not str(root.tag).startswith(f"{{{_CX}}}"):
                continue
            formulas = [
                (element.text or "").strip()
                for element in root.iter(f"{{{_CX}}}f")
                if (element.text or "").strip()
            ]
            external = len(list(root.iter(f"{{{_CX}}}externalData")))
            # A chartEx series carries a ``uniqueId`` GUID that survives
            # copy/paste between documents (coverage gap D): a correlation
            # id, reported here and renumbered by ``apply``.
            unique_ids = sorted({
                element.get("uniqueId") for element in root.iter(f"{{{_CX}}}series")
                if element.get("uniqueId")
            })
            if not formulas and not external and not unique_ids:
                continue
            findings.append(ProbeFinding(
                part=part.name,
                locator_kind=LocatorKind.XPATH,
                locator_value="cx:f | cx:externalData | cx:series/@uniqueId",
                before={
                    "formulas": sorted(set(formulas)),
                    "externalData": external,
                    "series_ids": unique_ids,
                },
                count=len(formulas) + external + len(unique_ids),
                samples=ctx.sample(sorted(set(formulas))),
                location_values=sorted(set(formulas)),
                evidence=[f"{len(unique_ids)} chartEx series id(s)"] if unique_ids else [],
                correlation_values=[("chartex_series_id", value) for value in unique_ids],
            ))
        return findings

    def apply(self, editor, settings, plan, ctx) -> bool:
        del plan
        if not settings.clean_chart_caches or not is_chart_part(editor.name):
            return False
        if "chartex" not in editor.name.lower():
            return False
        root = editor.parse()
        if root is None or not str(root.tag).startswith(f"{{{_CX}}}"):
            return False
        removed = 0
        # Coverage gap D: a series ``uniqueId`` is a GUID that survives
        # copy/paste between documents. Renumbered deterministically, the
        # treatment a list's ``w:nsid`` gets, so two scrubs of the same
        # input agree. Nothing else in the package references the id.
        renumbered = 0
        for element in root.iter(f"{{{_CX}}}series"):
            current = element.get("uniqueId")
            if not current:
                continue
            replacement = _sequential_series_id(ctx.state, current)
            if current != replacement:
                element.set("uniqueId", replacement)
                renumbered += 1
        for tag in ("f", "externalData"):
            for element in list(root.iter(f"{{{_CX}}}{tag}")):
                parent = element.getparent()
                if parent is not None:
                    parent.remove(element)
                    removed += 1
        if not removed and not renumbered:
            return False
        editor.write(root)
        detail = f"{removed} chartEx source reference(s)"
        if renumbered:
            detail += f", {renumbered} series id(s) renumbered"
        ctx.record(
            self.id,
            Action.REMOVED if removed else Action.REPLACED,
            part=editor.name,
            detail=detail,
            locator_value="cx:f | cx:externalData | cx:series/@uniqueId",
        )
        return True


def build_probes() -> List[Any]:
    return [ChartCachesProbe(), ChartExMetadataProbe()]


__all__ = [
    "BLANK_LABEL",
    "CHARTEX_NUMERIC_DIM_TAGS",
    "CHARTEX_STRING_DIM_TAGS",
    "CHART_PART_PREFIX",
    "ChartCachesProbe",
    "ChartExMetadataProbe",
    "NUMERIC_CACHE_TAGS",
    "STRING_CACHE_TAGS",
    "build_probes",
    "clean_chart_labels",
    "is_chart_part",
    "is_label_text",
]
