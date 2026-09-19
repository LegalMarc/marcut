"""Probes for styles, the font table and chart labels.

Fingerprint surfaces rather than content: custom style names carry
firm/template provenance, embedded fonts and font-table entries identify the
authoring machine, and chart caches carry the label text a chart was built
from.
"""

from __future__ import annotations

from typing import List

from ..opc.package import PartKind
from ._util import FONT_TABLE_PART, NS, STYLES_PART, local_name, part_xml, xml_parts
from .base import (
    Category,
    FunctionProbe,
    InspectContext,
    LocatorKind,
    ProbeFinding,
    ProbeSpec,
    Scope,
    Severity,
)

_W = NS["w"]


def _style_names_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    root = part_xml(pkg, STYLES_PART)
    if root is None:
        return []
    custom = []
    for style in root.iter(f"{{{_W}}}style"):
        if style.get(f"{{{_W}}}customStyle") != "1":
            continue
        style_id = style.get(f"{{{_W}}}styleId") or ""
        name_element = style.find(f"{{{_W}}}name")
        name = name_element.get(f"{{{_W}}}val") if name_element is not None else ""
        custom.append(f"{style_id}: {name}" if name else style_id)
    if not custom:
        return []
    return [ProbeFinding(
        part=STYLES_PART,
        locator_kind=LocatorKind.XPATH,
        locator_value="w:styles/w:style[@w:customStyle='1']",
        before=ctx.sample(custom),
        count=len(custom),
        samples=ctx.sample(custom),
    )]


def _embedded_fonts_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    """Font-table embed references (the font parts themselves are a container probe)."""
    root = part_xml(pkg, FONT_TABLE_PART)
    if root is None:
        return []
    embeds = []
    for tag in ("embedRegular", "embedBold", "embedItalic", "embedBoldItalic"):
        for element in root.iter(f"{{{_W}}}{tag}"):
            font = element.getparent()
            font_name = font.get(f"{{{_W}}}name") if font is not None else ""
            embeds.append(f"{font_name or '?'}:{tag}")
    if not embeds:
        return []
    return [ProbeFinding(
        part=FONT_TABLE_PART,
        locator_kind=LocatorKind.XPATH,
        locator_value="w:fonts/w:font/w:embed*",
        before=ctx.sample(embeds),
        count=len(embeds),
        samples=ctx.sample(embeds),
    )]


def _chart_labels_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    findings: List[ProbeFinding] = []
    for part, root in xml_parts(pkg, PartKind.CHART):
        texts = [
            (element.text or "").strip()
            for element in root.iter()
            if isinstance(element.tag, str)
            and local_name(element.tag) in ("v", "t")
            and (element.text or "").strip()
        ]
        if not texts:
            continue
        findings.append(ProbeFinding(
            part=part.name,
            locator_kind=LocatorKind.XPATH,
            locator_value="c:v | a:t",
            before=ctx.sample(texts),
            count=len(texts),
            samples=ctx.sample(texts),
        ))
    return findings


def build_probes() -> List[FunctionProbe]:
    return [
        FunctionProbe(
            ProbeSpec(
                id="styles.custom_names",
                surface="word/styles.xml custom style ids and names",
                category=Category.ORGANIZATION,
                default_severity=Severity.MEDIUM,
                settings=("clean_style_names",),
                scope=Scope.ZIP_STREAM,
                glossary_key="Custom Style Names",
                parts=(STYLES_PART,),
            ),
            _style_names_inspect,
        ),
        FunctionProbe(
            ProbeSpec(
                id="styles.embedded_fonts",
                surface="word/fontTable.xml embedded-font references",
                category=Category.SOFTWARE_DEVICE,
                default_severity=Severity.LOW,
                settings=("clean_embedded_fonts",),
                scope=Scope.ZIP_STREAM,
                glossary_key="Embedded Fonts",
                parts=(FONT_TABLE_PART,),
            ),
            _embedded_fonts_inspect,
        ),
        FunctionProbe(
            ProbeSpec(
                id="styles.chart_labels",
                surface="word/charts/*.xml cached label text",
                category=Category.CONTENT_LEAKAGE,
                default_severity=Severity.MEDIUM,
                settings=("clean_chart_labels",),
                scope=Scope.ZIP_STREAM,
                glossary_key="Chart Labels",
                parts=("word/charts/",),
            ),
            _chart_labels_inspect,
        ),
    ]
