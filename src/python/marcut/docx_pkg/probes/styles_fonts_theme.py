"""Fingerprint surfaces in the style table, the font table and the theme (P6).

These three parts say very little about what the document *says* and a
great deal about the machine and the template it came from:

* ``word/styles.xml``'s ``w:latentStyles`` table is written verbatim by
  whichever Word build saved the file -- its ``w:count`` and the exact set
  of ``w:lsdException`` entries pin the version. Each ``w:style`` also
  carries a ``w:rsid`` tying its definition to one editing session, and a
  document born from a firm template keeps that template's custom styles
  long after the text that used them is gone.
* ``word/fontTable.xml`` is a list of fonts *installed on the authoring
  machine*, each with the ``w:sig`` Unicode/codepage signature and
  ``w:panose1`` metrics Word copied out of the font file itself.
* ``word/theme/theme1.xml`` names the theme, its colour/font/format
  schemes and -- through ``thm15:themeFamily`` -- the template family it
  belongs to, as a GUID shared by every document built from that template.

``probes/styles.py`` already owns two narrower settings on the same parts
(``clean_style_names`` renames custom styles, ``clean_embedded_fonts``
removes embedded font references). This module owns what those leave
behind.
"""

from __future__ import annotations

from typing import Any, List, Set, Tuple

from ._util import FONT_TABLE_PART, NS, STYLES_PART, local_name, part_xml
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
_A = NS["a"]
_THM15 = "http://schemas.microsoft.com/office/thememl/2012/main"

STYLES_WITH_EFFECTS_PART = "word/stylesWithEffects.xml"
GLOSSARY_STYLES_PART = "word/glossary/styles.xml"
THEME_PART_PREFIX = "word/theme/"

#: Per-part budget for the plan phase's reference scan. Same bound and same
#: reasoning as ``story.MAX_BOOKMARK_SCAN_BYTES``: the plan phase must stay
#: independent of document size, and a part too large to read makes the
#: pruning conservative rather than wrong.
MAX_REFERENCE_SCAN_BYTES = 4 * 1024 * 1024

#: Style ids that are never pruned even when nothing references them.
#: ``w:docDefaults`` and a ``w:default="1"`` style define what an
#: unstyled paragraph looks like, and Word repairs a document whose
#: ``Normal`` is missing.
ALWAYS_KEPT_STYLE_IDS = frozenset({"normal", "defaultparagraphfont", "tablenormal", "nolist"})

#: Every element whose ``w:val`` is a style id. ``w:numStyleLink`` and
#: ``w:styleLink`` are ``word/numbering.xml``'s: an ``w:abstractNum`` points
#: at the list style that owns its numbering, and that is routinely the
#: *only* reference a list style has -- nothing in the story names it
#: through ``w:pStyle``, so the prune deleted it and Word lost the list.
_STYLE_REFERENCE_TAGS = ("pStyle", "rStyle", "tblStyle", "numStyleLink", "styleLink")
_STYLE_LINK_TAGS = ("basedOn", "link", "next")
_THEME_FONT_TAGS = ("latin", "ea", "cs", "font")

#: Every ``w:rFonts`` attribute that names a font. The four direct ones name
#: a ``w:font`` in ``word/fontTable.xml``; the ``*Theme`` four name a theme
#: typeface, which ``a:latin``/``a:ea``/``a:cs`` in ``word/theme/theme1.xml``
#: resolve -- and that part is scanned too, so the typeface behind
#: ``w:asciiTheme="minorHAnsi"`` is counted where it is spelled out.
_RFONTS_ATTRIBUTES = (
    "ascii", "hAnsi", "eastAsia", "cs",
    "asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme",
)

#: The default names Word writes, which carry no template identity.
DEFAULT_THEME_NAME = "Office Theme"
DEFAULT_SCHEME_NAME = "Office"


def _is_theme_part(name: str) -> bool:
    lowered = name.lower()
    return lowered.startswith(THEME_PART_PREFIX) and lowered.endswith(".xml")


def _is_style_definition_part(name: str) -> bool:
    """``word/styles.xml`` and its glossary/compatibility twins."""
    lowered = name.lower()
    return lowered in (
        STYLES_PART.lower(), GLOSSARY_STYLES_PART, STYLES_WITH_EFFECTS_PART.lower(),
    )


def _is_scrubbable_styles_part(name: str) -> bool:
    """The style tables this setting rewrites in place.

    ``word/glossary/styles.xml`` is the glossary document's own, and it
    carries the same latent-style table, the same style rsids and the
    same leftover template styles as the main one -- a glossary that
    survives ``clean_glossary`` kept all of it.
    ``stylesWithEffects.xml`` is deliberately not here: it is removed
    outright, not rewritten.
    """
    return name.lower() in (STYLES_PART.lower(), GLOSSARY_STYLES_PART)


def _is_scannable_part(name: str) -> bool:
    """Parts whose style/font references matter for the pruning decision."""
    lowered = name.lower()
    if not lowered.endswith(".xml") or not lowered.startswith("word/"):
        return False
    return not lowered.startswith("word/_rels/")


# -- reference scan (plan phase) ------------------------------------------


def _collect_references(root) -> Tuple[Set[str], Set[str]]:
    """``(style ids, font names)`` referenced anywhere under ``root``."""
    styles: Set[str] = set()
    fonts: Set[str] = set()
    for element in root.iter():
        if not isinstance(element.tag, str):
            continue
        name = local_name(element.tag)
        if name in _STYLE_REFERENCE_TAGS or name in _STYLE_LINK_TAGS:
            value = element.get(f"{{{_W}}}val")
            if value:
                styles.add(value)
        elif name == "rFonts":
            for attribute in _RFONTS_ATTRIBUTES:
                value = element.get(f"{{{_W}}}{attribute}")
                if value:
                    fonts.add(value)
        elif name in _THEME_FONT_TAGS:
            value = element.get("typeface")
            if value:
                fonts.add(value)
    return styles, fonts


def _reference_scan(zin, items, settings) -> Tuple[Set[str], Set[str], bool]:
    """``(style ids, font names, complete)`` still referenced in the output.

    One line of delegation to ``plan_scan``, which answers this and the
    bookmark question from the same parse of each part (F11). The
    per-part rules live there: a part this scrub deletes references
    nothing, a part over the size bound clears ``complete``, and a style
    *definition* part contributes its fonts but not its style ids -- a
    style table defines styles, so counting its own ``w:pStyle`` would
    make every style its own referrer and prune nothing.
    """
    from .plan_scan import plan_scan

    scan = plan_scan(zin, items, settings)
    return (
        scan.referenced_style_ids,
        scan.referenced_font_names,
        scan.reference_scan_complete,
    )


def _styles_own_references(root) -> Set[str]:
    """Style ids ``styles.xml`` itself depends on (basedOn/link/next)."""
    referenced: Set[str] = set()
    for tag in _STYLE_LINK_TAGS:
        for element in root.iter(f"{{{_W}}}{tag}"):
            value = element.get(f"{{{_W}}}val")
            if value:
                referenced.add(value)
    return referenced


def _removable_styles(root, referenced: Set[str]) -> List[Any]:
    """Custom ``w:style`` elements nothing references, transitively."""
    keep = {value.lower() for value in referenced} | set(ALWAYS_KEPT_STYLE_IDS)
    keep.update(value.lower() for value in _styles_own_references(root))
    removable: List[Any] = []
    for style in root.iter(f"{{{_W}}}style"):
        style_id = style.get(f"{{{_W}}}styleId") or ""
        if not style_id or style_id.lower() in keep:
            continue
        if style.get(f"{{{_W}}}default") == "1":
            continue
        if style.get(f"{{{_W}}}customStyle") != "1":
            # A built-in style definition is Word's own, not the template's
            # fingerprint, and removing it changes rendering.
            continue
        removable.append(style)
    return removable


# -- inspect ---------------------------------------------------------------


def _style_fingerprint_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    findings: List[ProbeFinding] = []
    root = part_xml(pkg, STYLES_PART)
    if root is not None:
        latent = root.find(f"{{{_W}}}latentStyles")
        if latent is not None:
            exceptions = latent.findall(f"{{{_W}}}lsdException")
            findings.append(ProbeFinding(
                part=STYLES_PART,
                locator_kind=LocatorKind.XPATH,
                locator_value="w:styles/w:latentStyles",
                before={
                    "count": latent.get(f"{{{_W}}}count"),
                    "lsdExceptions": len(exceptions),
                },
                count=len(exceptions) or 1,
                severity=Severity.LOW,
                category=Category.SOFTWARE_DEVICE,
                evidence=[f"{len(exceptions)} lsdException entries"],
            ))
        rsids = [
            style.get(f"{{{_W}}}rsid")
            for style in root.iter(f"{{{_W}}}style")
            if style.get(f"{{{_W}}}rsid")
        ]
        if rsids:
            findings.append(ProbeFinding(
                part=STYLES_PART,
                locator_kind=LocatorKind.ATTRIBUTE,
                locator_value="w:style/@w:rsid",
                before=sorted(set(rsids)),
                count=len(rsids),
                samples=ctx.sample(sorted(set(rsids))),
                category=Category.CORRELATION_IDS,
            ))
        personal = [
            local_name(element.tag)
            for element in root.iter()
            if isinstance(element.tag, str)
            and local_name(element.tag) in ("personal", "personalCompose", "personalReply")
        ]
        if personal:
            findings.append(ProbeFinding(
                part=STYLES_PART,
                locator_kind=LocatorKind.XPATH,
                locator_value="w:style/w:personal*",
                before=sorted(set(personal)),
                count=len(personal),
                severity=Severity.LOW,
                evidence=["styles marked as email personal/compose/reply styles"],
            ))
    if pkg.part(STYLES_WITH_EFFECTS_PART) is not None:
        findings.append(ProbeFinding(
            part=STYLES_WITH_EFFECTS_PART,
            locator_kind=LocatorKind.ZIP_ENTRY,
            locator_value=STYLES_WITH_EFFECTS_PART,
            before=STYLES_WITH_EFFECTS_PART,
            count=1,
            severity=Severity.LOW,
            evidence=["a Word 2007 compatibility copy of the style table"],
        ))
    return findings


def _font_fingerprint_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    root = part_xml(pkg, FONT_TABLE_PART)
    if root is None:
        return []
    fonts = [
        font.get(f"{{{_W}}}name") or ""
        for font in root.iter(f"{{{_W}}}font")
    ]
    signatures = len(list(root.iter(f"{{{_W}}}sig")))
    panose = len(list(root.iter(f"{{{_W}}}panose1")))
    if not fonts and not signatures:
        return []
    return [ProbeFinding(
        part=FONT_TABLE_PART,
        locator_kind=LocatorKind.XPATH,
        locator_value="w:fonts/w:font",
        before={
            "fonts": sorted(n for n in fonts if n),
            "signatures": signatures,
            "panose1": panose,
        },
        count=len(fonts),
        samples=ctx.sample(sorted(n for n in fonts if n)),
        category=Category.SOFTWARE_DEVICE,
        evidence=[f"{len(fonts)} font table entries, {signatures} w:sig, {panose} w:panose1"],
        software_values=[("font", name) for name in sorted({n for n in fonts if n})][:5],
    )]


def _theme_identity_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    findings: List[ProbeFinding] = []
    for part in sorted(pkg.parts.values(), key=lambda p: p.name):
        if not _is_theme_part(part.name):
            continue
        root = pkg.xml_of(part.name)
        if root is None:
            continue
        names = [root.get("name")] if root.get("name") else []
        for element in root.iter():
            if not isinstance(element.tag, str) or element is root:
                continue
            if local_name(element.tag) in ("clrScheme", "fontScheme", "fmtScheme", "custClr"):
                value = element.get("name")
                if value:
                    names.append(value)
        families = [
            element.get("name") or element.get(f"{{{_THM15}}}name") or ""
            for element in root.iter(f"{{{_THM15}}}themeFamily")
        ]
        family_ids = [
            element.get("id") or ""
            for element in root.iter(f"{{{_THM15}}}themeFamily")
        ]
        family_vids = [
            element.get("vid") or ""
            for element in root.iter(f"{{{_THM15}}}themeFamily")
        ]
        if not names and not families:
            continue
        findings.append(ProbeFinding(
            part=part.name,
            locator_kind=LocatorKind.ATTRIBUTE,
            locator_value="a:theme/@name | thm15:themeFamily",
            before={"names": names, "theme_family": [f for f in families if f]},
            count=len(names) + len(families),
            samples=ctx.sample(names),
            category=Category.ORGANIZATION,
            evidence=[f"themeFamily id {fid}" for fid in family_ids if fid],
            identity_values=[("org", value) for value in names if value not in (
                DEFAULT_THEME_NAME, DEFAULT_SCHEME_NAME,
            )],
            software_values=[("theme_family", f) for f in families if f],
            correlation_values=(
                [("theme_family_id", fid) for fid in family_ids if fid]
                + [("theme_family_vid", vid) for vid in family_vids if vid]
            ),
        ))
    return findings


# -- probes ----------------------------------------------------------------


class StyleFingerprintProbe:
    """``clean_style_fingerprint``: the style table's own provenance."""

    id = "styles.fingerprint"

    spec = ProbeSpec(
        id=id,
        surface="word/styles.xml latent styles, style rsids and unreferenced custom styles",
        category=Category.SOFTWARE_DEVICE,
        default_severity=Severity.MEDIUM,
        settings=("clean_style_fingerprint",),
        scope=Scope.ZIP_STREAM,
        glossary_key="Style Fingerprint",
        parts=(STYLES_PART, GLOSSARY_STYLES_PART, STYLES_WITH_EFFECTS_PART),
        explanation=(
            "The latent-style table identifies the Word build that saved the file, "
            "and an unreferenced custom style is a leftover of the template it came from."
        ),
    )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        return _style_fingerprint_inspect(pkg, ctx)

    def plan(self, zin, items, settings):
        from .base import RemovalPlan

        plan = RemovalPlan()
        if not (settings.clean_style_fingerprint or settings.clean_font_fingerprint):
            return plan
        styles, fonts, complete = _reference_scan(zin, items, settings)
        plan.referenced_style_ids.update(styles)
        plan.referenced_font_names.update(fonts)
        plan.reference_scan_complete = complete
        if settings.clean_style_fingerprint:
            plan.removed_parts.add(STYLES_WITH_EFFECTS_PART)
        return plan

    def apply(self, editor, settings, plan, ctx) -> bool:
        if not settings.clean_style_fingerprint or not _is_scrubbable_styles_part(editor.name):
            return False
        root = editor.parse()
        if root is None:
            return False
        changed: List[str] = []
        for latent in list(root.findall(f"{{{_W}}}latentStyles")):
            root.remove(latent)
            changed.append("w:latentStyles")
        rsids = 0
        personal = 0
        for element in list(root.iter()):
            if not isinstance(element.tag, str):
                continue
            if element.tag == f"{{{_W}}}style" and f"{{{_W}}}rsid" in element.attrib:
                del element.attrib[f"{{{_W}}}rsid"]
                rsids += 1
            if local_name(element.tag) in ("personal", "personalCompose", "personalReply"):
                parent = element.getparent()
                if parent is not None:
                    parent.remove(element)
                    personal += 1
        if rsids:
            changed.append(f"{rsids} style rsid(s)")
        if personal:
            changed.append(f"{personal} personal-style flag(s)")

        if plan.reference_scan_complete:
            removable = _removable_styles(root, plan.referenced_style_ids)
            for style in removable:
                parent = style.getparent()
                if parent is not None:
                    parent.remove(style)
            if removable:
                changed.append(f"{len(removable)} unreferenced custom style(s)")
        elif settings.clean_style_fingerprint:
            ctx.warnings.append({
                "code": "STYLE_PRUNE_INCOMPLETE",
                "message": (
                    "Unreferenced custom styles were kept because a document part "
                    "was too large to scan for style references."
                ),
                "details": editor.name,
            })

        if not changed:
            return False
        editor.write(root)
        ctx.record(
            self.id,
            Action.REMOVED,
            part=editor.name,
            detail="; ".join(changed),
            locator_value="w:styles/w:latentStyles | w:style/@w:rsid",
        )
        return True


class FontFingerprintProbe:
    """``clean_font_fingerprint``: what the font table says about the machine."""

    id = "styles.font_fingerprint"

    spec = ProbeSpec(
        id=id,
        surface="word/fontTable.xml signatures, panose metrics and unreferenced fonts",
        category=Category.SOFTWARE_DEVICE,
        default_severity=Severity.MEDIUM,
        settings=("clean_font_fingerprint",),
        scope=Scope.ZIP_STREAM,
        glossary_key="Font Fingerprint",
        parts=(FONT_TABLE_PART,),
        explanation=(
            "The font table lists fonts installed on the authoring machine, each with "
            "the signature and metrics Word copied out of the font file."
        ),
    )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        return _font_fingerprint_inspect(pkg, ctx)

    def apply(self, editor, settings, plan, ctx) -> bool:
        if not settings.clean_font_fingerprint or editor.name != FONT_TABLE_PART:
            return False
        root = editor.parse()
        if root is None:
            return False
        removed_attrs = 0
        for tag in ("sig", "panose1"):
            for element in list(root.iter(f"{{{_W}}}{tag}")):
                parent = element.getparent()
                if parent is not None:
                    parent.remove(element)
                    removed_attrs += 1
        removed_fonts = 0
        if plan.reference_scan_complete:
            referenced = {name.lower() for name in plan.referenced_font_names}
            for font in list(root.iter(f"{{{_W}}}font")):
                name = (font.get(f"{{{_W}}}name") or "").lower()
                if not name or name in referenced:
                    continue
                # An embedded font's entry is the only thing pointing at its
                # part; removing it here would orphan the part rather than
                # remove it, so that is ``clean_embedded_fonts``' business.
                if any(local_name(child.tag).startswith("embed") for child in font):
                    continue
                parent = font.getparent()
                if parent is not None:
                    parent.remove(font)
                    removed_fonts += 1
        if not removed_attrs and not removed_fonts:
            return False
        editor.write(root)
        ctx.record(
            self.id,
            Action.REMOVED,
            part=editor.name,
            detail=(
                f"{removed_attrs} signature/panose element(s), "
                f"{removed_fonts} unreferenced font entry/entries"
            ),
            locator_value="w:fonts/w:font/w:sig | w:panose1",
        )
        return True


class ThemeIdentityProbe:
    """``clean_theme_identity``: the template a theme names."""

    id = "styles.theme_identity"

    spec = ProbeSpec(
        id=id,
        surface="word/theme/*.xml theme, scheme and theme-family names",
        category=Category.ORGANIZATION,
        default_severity=Severity.MEDIUM,
        settings=("clean_theme_identity",),
        scope=Scope.ZIP_STREAM,
        glossary_key="Theme Identity",
        parts=(THEME_PART_PREFIX,),
        explanation=(
            "A theme name is usually the template it came from, and thm15:themeFamily "
            "is a GUID shared by every document built from that template."
        ),
    )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        return _theme_identity_inspect(pkg, ctx)

    def apply(self, editor, settings, plan, ctx) -> bool:
        del plan
        if not settings.clean_theme_identity or not _is_theme_part(editor.name):
            return False
        root = editor.parse()
        if root is None:
            return False
        changed = 0
        if root.get("name") not in (None, DEFAULT_THEME_NAME):
            root.set("name", DEFAULT_THEME_NAME)
            changed += 1
        for element in root.iter():
            if not isinstance(element.tag, str) or element is root:
                continue
            name = local_name(element.tag)
            if name in ("clrScheme", "fontScheme", "fmtScheme"):
                if element.get("name") not in (None, DEFAULT_SCHEME_NAME):
                    element.set("name", DEFAULT_SCHEME_NAME)
                    changed += 1
            elif name == "custClr" and element.get("name"):
                # a:custClrLst/a:custClr is where a custom palette's colour
                # names live ("Acme Slate"), and they name the firm's brand
                # guide. a:srgbClr carries no @name at all -- the old target
                # matched nothing.
                del element.attrib["name"]
                changed += 1
        for element in list(root.iter(f"{{{_A}}}extLst")):
            parent = element.getparent()
            if parent is not None:
                parent.remove(element)
                changed += 1
        for element in list(root.iter(f"{{{_THM15}}}themeFamily")):
            parent = element.getparent()
            if parent is not None:
                parent.remove(element)
                changed += 1
        if not changed:
            return False
        editor.write(root)
        ctx.record(
            self.id,
            Action.REPLACED,
            part=editor.name,
            detail=f"{changed} theme/scheme name(s) reset and theme-family markers removed",
            locator_value="a:theme/@name | thm15:themeFamily",
        )
        return True


def build_probes() -> List[Any]:
    return [StyleFingerprintProbe(), FontFingerprintProbe(), ThemeIdentityProbe()]


__all__ = [
    "ALWAYS_KEPT_STYLE_IDS",
    "GLOSSARY_STYLES_PART",
    "DEFAULT_SCHEME_NAME",
    "DEFAULT_THEME_NAME",
    "FontFingerprintProbe",
    "MAX_REFERENCE_SCAN_BYTES",
    "STYLES_WITH_EFFECTS_PART",
    "StyleFingerprintProbe",
    "ThemeIdentityProbe",
    "build_probes",
]
