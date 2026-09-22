"""Small shared helpers for probe ``inspect`` implementations."""

from __future__ import annotations

from typing import Any, Dict, Iterator, List, Optional, Tuple

from ..opc.package import OpcPackage, OpcPart, PartKind

NS = {
    "cp": "http://schemas.openxmlformats.org/package/2006/metadata/core-properties",
    "dc": "http://purl.org/dc/elements/1.1/",
    "dcterms": "http://purl.org/dc/terms/",
    "ep": "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties",
    "vt": "http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes",
    "custom": "http://schemas.openxmlformats.org/officeDocument/2006/custom-properties",
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "w14": "http://schemas.microsoft.com/office/word/2010/wordml",
    "w15": "http://schemas.microsoft.com/office/word/2012/wordml",
    "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}

CORE_PART = "docProps/core.xml"
APP_PART = "docProps/app.xml"
CUSTOM_PART = "docProps/custom.xml"
SETTINGS_PART = "word/settings.xml"
STYLES_PART = "word/styles.xml"
FONT_TABLE_PART = "word/fontTable.xml"

#: Part-name prefixes ``clean_headers_footers`` owns. The glossary
#: document has sections of its own, with their own ``w:headerReference``
#: pointing at its own ``word/glossary/header*.xml``; leaving those behind
#: kept a firm name and a matter number in a part no reader ever opens.
HEADER_FOOTER_PART_PREFIXES = (
    "word/header", "word/footer", "word/glossary/header", "word/glossary/footer",
)


def qn(prefix: str, local: str) -> str:
    """Clark-notation qualified name for one of the namespaces above."""
    return f"{{{NS[prefix]}}}{local}"


def part_xml(pkg: OpcPackage, name: str):
    """Parsed XML root of a named part, or ``None`` if absent/unparseable."""
    return pkg.xml_of(name)


def text_of(root, path: str) -> Optional[str]:
    """Text of the first element matching an ElementPath expression."""
    if root is None:
        return None
    element = root.find(path, namespaces=NS)
    if element is None:
        return None
    return element.text or ""


def all_text_of(root, path: str) -> List[str]:
    if root is None:
        return []
    return [(el.text or "") for el in root.findall(path, namespaces=NS)]


def story_roots(pkg: OpcPackage) -> Iterator[Tuple[OpcPart, Any]]:
    """Yield ``(part, root)`` for every story part that parses as XML."""
    for part in pkg.story_parts():
        root = pkg.xml_of(part.name)
        if root is not None:
            yield part, root


def xml_parts(pkg: OpcPackage, *kinds: PartKind) -> Iterator[Tuple[OpcPart, Any]]:
    """Yield ``(part, root)`` for XML parts of the given kinds (all, if none given)."""
    wanted = set(kinds)
    for part in pkg.parts.values():
        if wanted and part.kind not in wanted:
            continue
        if not part.is_xml:
            continue
        root = pkg.xml_of(part.name)
        if root is not None:
            yield part, root


def local_name(tag: Any) -> str:
    return tag.rpartition("}")[2] if isinstance(tag, str) else ""


def element_xpath(element) -> str:
    """Best-effort XPath for an element, for use as a locator value."""
    try:
        return element.getroottree().getpath(element)
    except Exception:  # pragma: no cover - lxml always provides this
        return local_name(element.tag)


def attribute_values(root, qualified_name: str) -> List[Tuple[Any, str]]:
    """All ``(element, value)`` pairs carrying a given qualified attribute."""
    found: List[Tuple[Any, str]] = []
    for element in root.iter():
        attrib = getattr(element, "attrib", None)
        if not attrib:
            continue
        value = attrib.get(qualified_name)
        if value:
            found.append((element, str(value)))
    return found


def truncate_dict(values: Dict[str, Any], limit: int) -> Dict[str, Any]:
    return dict(list(values.items())[:limit]) if limit else dict(values)


def is_rsid_attribute(key: str) -> bool:
    """Is ``key`` (a Clark-notation attribute name) a WordprocessingML rsid
    attribute -- ``w:rsidR``, ``w:rsidRPr``, ``w:rsidDel``, ``w:rsidP``,
    ``w:rsidRDefault``, ``w:rsidSect``, ``w:rsidTr``? One predicate for the
    object-graph hardener and the stream probe, so the two cannot disagree
    on a foreign-namespace attribute that happens to start with ``rsid``."""
    return key.startswith(f"{{{NS['w']}}}rsid")
