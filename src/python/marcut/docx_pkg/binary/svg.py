"""SVG: an XML part that happens to be a picture.

Every other module in this package walks bytes. SVG is XML, so it is parsed
with the same entity-disabled, network-disabled parser the rest of Marcut
uses (``xml_utils._safe_fromstring``) and re-serialized. That is the whole
security posture: no entity resolution, no DTD fetch, no ``xinclude``.

What comes out is the editor's notebook, not the drawing:

* ``<metadata>`` (usually an RDF/Dublin Core block naming the author),
  ``<title>``, ``<desc>``, and ``<script>``;
* XML comments and processing instructions (Illustrator writes its version
  and the operator's file path into both);
* every element and attribute in the Inkscape, Sodipodi, RDF, Dublin Core,
  Creative Commons, XMP and Adobe Illustrator namespaces -- ``sodipodi:docname``
  is the file name on the author's disk, ``inkscape:export-filename`` is an
  absolute path into their home directory;
* ``href``/``xlink:href`` pointing at ``file:`` or ``http(s):`` -- an external
  reference that leaks a path or phones home when the SVG is rendered.

Rendering content is otherwise left exactly as it was: no attribute
reordering beyond what a parse/serialize round trip does, and the XML
declaration is reproduced only if the input had one. A parse failure is a
parse failure: the bytes come back untouched and the part reads
``unsupported``, like every other format here (ADR 0003).
"""

from __future__ import annotations

import re
from typing import List, Optional, Tuple

from ..xml_utils import _safe_fromstring
from ._types import (
    BinaryObservation,
    BinaryParseError,
    Format,
    Severity,
    StripResult,
    text_excerpt,
)

__all__ = [
    "METADATA_NAMESPACES",
    "REMOVED_TAGS",
    "inspect",
    "is_svg",
    "strip",
]

_SVG_NS = "http://www.w3.org/2000/svg"
_XLINK_NS = "http://www.w3.org/1999/xlink"

#: Namespaces whose elements and attributes are authoring metadata, never
#: rendering instructions. Matched by prefix so versioned spellings
#: (``.../AdobeIllustrator/10.0/``) are covered by one entry.
METADATA_NAMESPACES: Tuple[str, ...] = (
    "http://www.inkscape.org/namespaces/inkscape",
    "http://sodipodi.sourceforge.net/DTD/sodipodi-0.0.dtd",
    "http://inkscape.sourceforge.net/DTD/sodipodi-0.0.dtd",
    "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "http://purl.org/dc/elements/1.1/",
    "http://purl.org/dc/terms/",
    "http://creativecommons.org/ns#",
    "http://web.resource.org/cc/",
    "adobe:ns:meta/",
    "http://ns.adobe.com/xap/1.0/",
    "http://ns.adobe.com/AdobeIllustrator/",
    "http://ns.adobe.com/pdf/1.3/",
    "http://ns.adobe.com/xap/1.0/mm/",
)

#: Local names removed wherever they appear (in the SVG namespace or in no
#: namespace, which is how a hand-written or de-namespaced SVG spells them).
REMOVED_TAGS: Tuple[str, ...] = ("metadata", "title", "desc", "script")

#: Link schemes that reach outside the document.
_EXTERNAL_SCHEMES = ("file:", "http://", "https://", "ftp://", "\\\\")

#: How far into the part ``is_svg`` looks for a root ``<svg`` element.
_SNIFF_WINDOW = 4096

_XML_DECLARATION = re.compile(rb"^\s*<\?xml[^>]*\?>")
#: The declaration lxml emits, whose single quotes are normalized to the
#: double-quoted spelling every Office producer writes (F12).
_DOUBLE_QUOTED_DECLARATION = re.compile(rb"^<\?xml[^>]*\?>")
_ENCODING = re.compile(rb'encoding\s*=\s*["\']([A-Za-z0-9_.\-]+)["\']')


def is_svg(data: bytes) -> bool:
    """True when ``data`` looks like a standalone SVG document.

    Deliberately narrow: the window is the head of the part, the root
    element has to be ``<svg`` (after an optional declaration, doctype,
    comment or processing instruction), and an XML part that merely
    *mentions* SVG somewhere does not qualify. ``word/document.xml`` must
    never sniff as a picture.
    """
    head = data[:_SNIFF_WINDOW]
    if b"<svg" not in head:
        return False
    stripped = head.lstrip()
    if not stripped.startswith(b"<"):
        return False
    # Skip the prologue: declaration, doctype, comments, PIs.
    index = 0
    guard = 0
    while index < len(stripped) and guard < 64:
        guard += 1
        if stripped.startswith(b"<svg", index):
            return True
        if stripped.startswith((b"<?", b"<!"), index):
            end = stripped.find(b">", index)
            if end < 0:
                return False
            index = end + 1
            while index < len(stripped) and stripped[index:index + 1].isspace():
                index += 1
            continue
        return False
    return False


def _local_name(tag: object) -> Optional[str]:
    if not isinstance(tag, str):
        return None
    return tag.rpartition("}")[2]


def _namespace_of(tag: str) -> str:
    if tag.startswith("{"):
        return tag[1:].partition("}")[0]
    return ""


def _is_metadata_namespace(namespace: str) -> bool:
    return any(namespace.startswith(prefix) for prefix in METADATA_NAMESPACES)


def _is_external_link(value: str) -> bool:
    lowered = (value or "").strip().lower()
    return lowered.startswith(_EXTERNAL_SCHEMES)


def _removable_tag(tag: object) -> Optional[str]:
    """The local name when this element is one of the removed kinds."""
    name = _local_name(tag)
    if name is None:
        return None
    namespace = _namespace_of(tag) if isinstance(tag, str) else ""
    if name in REMOVED_TAGS and namespace in ("", _SVG_NS):
        return name
    return None


def _parse(data: bytes):
    try:
        root = _safe_fromstring(data)
    except Exception as exc:  # lxml raises its own error types
        raise BinaryParseError(f"not parseable as XML: {exc}") from exc
    if root is None:
        raise BinaryParseError("empty SVG document")
    if _local_name(root.tag) != "svg":
        raise BinaryParseError(f"root element is {root.tag!r}, not <svg>")
    return root


def _serialize(root, data: bytes) -> bytes:
    """Serialize the root *element*, reproducing the input's declaration.

    The element, not the tree: a comment or processing instruction outside
    the root is authoring metadata (Illustrator writes its version and the
    operator's path there) and serializing the element alone is what drops
    it. The declaration is reproduced byte-compatibly -- same encoding name,
    and none at all when the input had none.

    lxml writes the declaration with single quotes
    (``<?xml version='1.0' encoding='UTF-8'?>``) where Word and every other
    producer writes double ones. It is normalized to the double-quoted form
    here (F12), so an SVG part matches the rest of the package rather than
    announcing which library last touched it.
    """
    from lxml import etree

    declaration = _XML_DECLARATION.match(data)
    encoding_match = _ENCODING.search(declaration.group(0)) if declaration else None
    encoding = (
        encoding_match.group(1).decode("ascii", "replace") if encoding_match else "UTF-8"
    )
    serialized = etree.tostring(
        root,
        encoding=encoding if declaration else "UTF-8",
        xml_declaration=bool(declaration),
    )
    return _DOUBLE_QUOTED_DECLARATION.sub(
        lambda match: match.group(0).replace(b"'", b'"'), serialized, count=1
    )


def _walk(root):
    """``(element, parent)`` for every node in the root element's subtree."""
    yield root, None
    for parent in root.iter():
        for child in list(parent):
            yield child, parent


def _outside_root_nodes(root) -> int:
    """Comments and processing instructions that sit outside ``<svg>``."""
    from lxml import etree

    siblings = list(root.itersiblings(preceding=True)) + list(root.itersiblings())
    return sum(1 for node in siblings if node.tag in (etree.Comment, etree.PI))


def inspect(data: bytes) -> List[BinaryObservation]:
    """Authoring metadata, scripts, comments and external links in an SVG."""
    try:
        root = _parse(data)
    except BinaryParseError:
        return []
    from lxml import etree

    found: List[BinaryObservation] = []

    def record(kind: str, label: str, value: Optional[str], severity: Severity, payload: bytes) -> None:
        found.append(BinaryObservation(
            kind=kind,
            offset=0,
            length=len(payload),
            label=label,
            value=value,
            severity=severity,
        ))

    for element, _parent in _walk(root):
        tag = element.tag
        if isinstance(tag, str):
            name = _removable_tag(tag)
            if name is not None:
                payload = etree.tostring(element)
                record(
                    "text" if name in ("title", "desc") else "metadata",
                    f"SVG <{name}> element",
                    text_excerpt(payload),
                    Severity.HIGH if name in ("metadata", "script") else Severity.MEDIUM,
                    payload,
                )
                continue
            if _is_metadata_namespace(_namespace_of(tag)):
                payload = etree.tostring(element)
                record(
                    "metadata",
                    f"SVG editor element <{_local_name(tag)}> ({_namespace_of(tag)})",
                    text_excerpt(payload),
                    Severity.MEDIUM,
                    payload,
                )
                continue
            for attr, value in element.attrib.items():
                if not isinstance(attr, str):
                    continue
                if _is_metadata_namespace(_namespace_of(attr)):
                    record(
                        "metadata",
                        f"SVG editor attribute {_local_name(attr)} on <{_local_name(tag)}>",
                        text_excerpt(str(value).encode("utf-8", "replace")),
                        Severity.MEDIUM,
                        str(value).encode("utf-8", "replace"),
                    )
                elif _local_name(attr) == "href" and _is_external_link(value):
                    record(
                        "external_link",
                        f"SVG external reference on <{_local_name(tag)}>",
                        text_excerpt(str(value).encode("utf-8", "replace")),
                        Severity.HIGH,
                        str(value).encode("utf-8", "replace"),
                    )
        elif element.tag is etree.Comment:
            payload = etree.tostring(element)
            record("comment", "SVG XML comment", text_excerpt(payload), Severity.MEDIUM, payload)
        elif element.tag is etree.PI:
            payload = etree.tostring(element)
            record(
                "comment",
                "SVG processing instruction",
                text_excerpt(payload),
                Severity.MEDIUM,
                payload,
            )
    for node in list(root.itersiblings(preceding=True)) + list(root.itersiblings()):
        if node.tag in (etree.Comment, etree.PI):
            payload = etree.tostring(node)
            record(
                "comment",
                "SVG XML comment (outside the root element)",
                text_excerpt(payload),
                Severity.MEDIUM,
                payload,
            )
    return found


def strip(data: bytes) -> StripResult:
    """Remove the authoring metadata, leaving the drawing itself alone."""
    try:
        root = _parse(data)
    except BinaryParseError as exc:
        return StripResult.untouched(data, f"svg: {exc}")
    from lxml import etree

    removed: List[str] = []

    for element, parent in list(_walk(root)):
        tag = element.tag
        drop_label: Optional[str] = None
        if isinstance(tag, str):
            name = _removable_tag(tag)
            if name is not None:
                drop_label = f"SVG <{name}> element"
            elif _is_metadata_namespace(_namespace_of(tag)):
                drop_label = f"SVG editor element <{_local_name(tag)}>"
        elif tag is etree.Comment:
            drop_label = "SVG XML comment"
        elif tag is etree.PI:
            drop_label = "SVG processing instruction"

        if drop_label is not None:
            if parent is None:
                # The root <svg> itself is never one of these.
                continue  # pragma: no cover - defensive
            parent.remove(element)
            removed.append(drop_label)
            continue

        if not isinstance(tag, str):
            continue
        for attr in list(element.attrib):
            if not isinstance(attr, str):
                continue
            value = element.attrib[attr]
            if _is_metadata_namespace(_namespace_of(attr)):
                del element.attrib[attr]
                removed.append(f"SVG editor attribute {_local_name(attr)}")
            elif _local_name(attr) == "href" and _is_external_link(value):
                del element.attrib[attr]
                removed.append(f"SVG external reference ({_local_name(attr)})")

    # Comments and PIs outside the root element are dropped by serializing
    # the element rather than the tree; they still have to be reported.
    outside = _outside_root_nodes(root)
    removed.extend(["SVG XML comment (outside the root element)"] * outside)

    if not removed:
        # Nothing to take out. Re-serializing anyway would rewrite attribute
        # quoting and empty-element spelling for no privacy gain, which
        # would make ``changed`` lie and defeat idempotence.
        return StripResult(data=data, changed=False)

    # Removing the last <inkscape:*>/<sodipodi:*> element leaves its
    # namespace *declaration* on the root -- an xmlns naming the editor,
    # which is exactly the fact the removal was meant to take out (F6).
    etree.cleanup_namespaces(root)

    try:
        stripped = _serialize(root, data)
    except Exception as exc:  # pragma: no cover - serialization is total in practice
        return StripResult.untouched(data, f"svg: could not re-serialize: {exc}")

    try:
        _parse(stripped)
    except BinaryParseError as exc:  # pragma: no cover - defensive
        return StripResult.untouched(data, f"svg: post-strip verification failed: {exc}")

    return StripResult(data=stripped, changed=stripped != data, removed=removed)


FORMAT = Format.SVG
