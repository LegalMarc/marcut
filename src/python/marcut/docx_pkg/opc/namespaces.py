"""The canonical XML-namespace allow-list for a DOCX package.

One definition, shared by the two places that need to agree on "is this
namespace part of the document format, or is it a foreign fingerprint?":

* ``zip_postprocess._strip_nonstandard_elements`` -- which *removes*
  elements and attributes when ``clean_nonstandard_xml`` or
  ``clean_microsoft_extension_xml`` is on.
* ``probes/story._namespace_inspect`` -- which *reports* what those two
  settings would remove.

They were two hand-maintained sets before, and the scrubbing one was badly
incomplete: it listed ten namespaces and treated every other ECMA-376
namespace as a foreign fingerprint. With ``clean_nonstandard_xml`` on
(the dataclass default, and the ``maximum`` preset) that destroyed
pictures (``pic:``), charts (``c:``), SmartArt (``dgm:``), equations
(``m:``), VML shapes, textboxes and watermarks, locked canvases and every
other Part 1 / Part 4 construct -- silently, in shipped releases.

Policy
------
Every namespace is classified into exactly one of three buckets by
:func:`classify_namespace`:

``OOXML``
    Defined by ECMA-376 (Part 1 markup, Part 4 transitional VML/Office
    urns) or by the small set of foundation vocabularies an Office package
    legitimately embeds (XML, XML Schema, XLink, SVG, Dublin Core,
    XML-DSig). Never removed: these carry document content.

``MS_EXTENSION``
    A ``schemas.microsoft.com/office/...`` extension namespace (``w14``,
    ``w15``, ``a14``, ``wp14``, ``mc``-guarded Choice content, ...).
    Removed by ``clean_microsoft_extension_xml`` only. Semantics unchanged
    from the original implementation.

``FOREIGN``
    Anything else -- a third-party or bespoke vocabulary, i.e. the actual
    fingerprint ``clean_nonstandard_xml`` exists to remove.

That is a deny policy for the scrubbing settings: an element is dropped
only when its namespace is positively identified as a fingerprint, never
merely because it was missing from a short list.
"""

from typing import FrozenSet

#: ECMA-376 Part 1: the package layer (content types, relationships,
#: digital signatures, core properties).
PACKAGE_NAMESPACES: FrozenSet[str] = frozenset({
    "http://schemas.openxmlformats.org/package/2006/content-types",
    "http://schemas.openxmlformats.org/package/2006/relationships",
    "http://schemas.openxmlformats.org/package/2006/digital-signature",
    "http://schemas.openxmlformats.org/package/2006/metadata/core-properties",
})

#: ECMA-376 Part 1: the shared ``officeDocument`` vocabularies -- part
#: relationships (``r:``), math/OMML (``m:``), bibliography (``b:``),
#: custom XML and its data properties (``ds:``), shared simple types,
#: and the document-properties parts (``ap:``/``op:``/``vt:``).
OFFICE_DOCUMENT_NAMESPACES: FrozenSet[str] = frozenset({
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "http://schemas.openxmlformats.org/officeDocument/2006/math",
    "http://schemas.openxmlformats.org/officeDocument/2006/bibliography",
    "http://schemas.openxmlformats.org/officeDocument/2006/customXml",
    "http://schemas.openxmlformats.org/officeDocument/2006/customXmlDataProperties",
    "http://schemas.openxmlformats.org/officeDocument/2006/sharedTypes",
    "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties",
    "http://schemas.openxmlformats.org/officeDocument/2006/custom-properties",
    "http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes",
    "http://schemas.openxmlformats.org/schemaLibrary/2006/main",
})

#: ECMA-376 Part 1: DrawingML. ``pic:`` is how *every* inline or floating
#: picture is anchored; ``c:``/``cdr:`` are charts; ``dgm:`` is SmartArt;
#: ``lc:`` is a locked canvas; ``xdr:`` is a spreadsheet drawing inside an
#: embedded workbook part.
DRAWINGML_NAMESPACES: FrozenSet[str] = frozenset({
    "http://schemas.openxmlformats.org/drawingml/2006/main",
    "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
    "http://schemas.openxmlformats.org/drawingml/2006/picture",
    "http://schemas.openxmlformats.org/drawingml/2006/chart",
    "http://schemas.openxmlformats.org/drawingml/2006/chartDrawing",
    "http://schemas.openxmlformats.org/drawingml/2006/diagram",
    "http://schemas.openxmlformats.org/drawingml/2006/compatibility",
    "http://schemas.openxmlformats.org/drawingml/2006/lockedCanvas",
    "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing",
})

#: ECMA-376 Part 1: the three markup languages. WordprocessingML is the
#: document itself; PresentationML and SpreadsheetML appear nested, inside
#: an embedded or linked part a DOCX carries (a chart's cached workbook,
#: an embedded deck).
MARKUP_LANGUAGE_NAMESPACES: FrozenSet[str] = frozenset({
    "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "http://schemas.openxmlformats.org/presentationml/2006/main",
    "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
})

#: ECMA-376 Part 3: Markup Compatibility and Extensibility (``mc:``).
MARKUP_COMPATIBILITY_NAMESPACES: FrozenSet[str] = frozenset({
    "http://schemas.openxmlformats.org/markup-compatibility/2006",
})

#: ECMA-376 Part 4 (transitional): VML and the Office urn vocabularies.
#: Word still emits these for textboxes, watermarks, form-field shapes and
#: legacy drawing fallbacks inside ``mc:Fallback``.
VML_NAMESPACES: FrozenSet[str] = frozenset({
    "urn:schemas-microsoft-com:vml",
    "urn:schemas-microsoft-com:office:office",
    "urn:schemas-microsoft-com:office:word",
    "urn:schemas-microsoft-com:office:excel",
    "urn:schemas-microsoft-com:office:powerpoint",
})

#: Foundation vocabularies an OOXML package embeds by reference: the XML
#: namespace itself, XML Schema (+instance), XLink and SVG (a DrawingML
#: ``svgBlip`` extension's payload), Dublin Core (core properties) and
#: XML Digital Signature (a signed package).
FOUNDATION_NAMESPACES: FrozenSet[str] = frozenset({
    "http://www.w3.org/XML/1998/namespace",
    "http://www.w3.org/2001/XMLSchema",
    "http://www.w3.org/2001/XMLSchema-instance",
    "http://www.w3.org/1999/xlink",
    "http://www.w3.org/2000/svg",
    "http://www.w3.org/2000/09/xmldsig#",
    "http://purl.org/dc/elements/1.1/",
    "http://purl.org/dc/terms/",
    "http://purl.org/dc/dcmitype/",
})

#: The complete allow-list: a namespace here is document format, never a
#: fingerprint, and is never removed by either scrubbing setting.
OOXML_NAMESPACES: FrozenSet[str] = frozenset(
    PACKAGE_NAMESPACES
    | OFFICE_DOCUMENT_NAMESPACES
    | DRAWINGML_NAMESPACES
    | MARKUP_LANGUAGE_NAMESPACES
    | MARKUP_COMPATIBILITY_NAMESPACES
    | VML_NAMESPACES
    | FOUNDATION_NAMESPACES
)

#: Microsoft namespaces that are *document content*, not an extension
#: decoration of it. A ``schemas.microsoft.com`` host says who published a
#: vocabulary, not whether removing it destroys the document -- and these
#: are the whole markup of a part, not an annotation inside one:
#:
#: * ``cx:`` (chartex) is the entire body of a modern chart part
#:   (``word/charts/chartEx*.xml``: waterfall, funnel, treemap, box-and-
#:   whisker, histogram, sunburst). Classifying it as an extension reduced
#:   such a part to an empty ``<cx:chartSpace/>`` whenever
#:   ``clean_microsoft_extension_xml`` was on -- the ``maximum`` preset and
#:   the dataclass default -- silently deleting the chart from shipped
#:   output (P6, same failure family as the P5 allow-list bug).
#: * ``cs:`` (chartStyle) and ``c16``-era chart colour parts
#:   (``word/charts/style*.xml``, ``colors*.xml``) are likewise whole parts.
#: * ``wps:``/``wpg:``/``wpc:`` (``.../word/2010/wordprocessingShape``,
#:   ``...Group``, ``...Canvas``) are the body of a DrawingML text box,
#:   shape group and drawing canvas: ``wps:txbx`` holds the ``w:p`` runs a
#:   reader sees. The earlier justification for calling them extensions was
#:   that an ``mc:Fallback`` always carries the same text as Part 4 VML, so
#:   ``clean_alternate_content`` would promote it. ``mc:Fallback`` is
#:   optional in ECMA-376 Part 3, and a ``mc:Choice``-only block (emitted by
#:   several non-Word producers) has no VML copy at all -- so the real
#:   condition is "content, unless some other branch happens to duplicate
#:   it", and the bucket follows the content.
#: * ``dsp:`` (``.../drawing/2008/diagram``) is the entire body of
#:   ``word/diagrams/drawing*.xml``, Word's cached rendering of a SmartArt
#:   graphic -- the copy the reader actually sees. Classifying it as an
#:   extension reduced that part to an empty ``<dsp:drawing/>`` whenever
#:   ``clean_microsoft_extension_xml`` was on (the dataclass default and
#:   the ``maximum`` preset), so a scrub deleted the visible SmartArt from
#:   shipped output. Same defect family as ``cx:`` above.
#:
#: The test that decides the bucket is *carries content*, not *drawing*: a
#: vocabulary whose elements are the body of a part, or the only copy of
#: text or a picture the reader sees, is content; one whose elements
#: decorate markup written in an ECMA vocabulary is an extension.
#: The other Microsoft drawing namespaces were re-checked against it and
#: stay extensions:
#:
#: * ``a14`` (``.../drawing/2010/main``) lives inside ``a:extLst`` on a
#:   picture or shape -- artistic effects, ``useLocalDpi``, the edited-image
#:   layer. The picture itself is ``pic:``/``a:blip``, which is ECMA and
#:   never touched, so removing ``a14`` loses an effect, not the drawing.
#: * ``asvg`` (``.../drawing/2016/SVG/main``) is an ``a:ext`` beside the
#:   raster ``a:blip`` Word always writes for an SVG picture; the picture
#:   still renders from that blip.
#: * ``c14``/``c15``/``c16`` chart extensions annotate a ``c:chartSpace``
#:   part whose body is ECMA, unlike ``cx:``/``cs:``, which *are* the body.
#:
#: Matched by prefix because each is versioned per Office release.
MS_CONTENT_PREFIXES = (
    "http://schemas.microsoft.com/office/drawing/2014/chartex",
    "http://schemas.microsoft.com/office/drawing/2015/9/8/chartex",
    "http://schemas.microsoft.com/office/drawing/2012/chartStyle",
    "http://schemas.microsoft.com/office/drawing/2011/diagram",
    "http://schemas.microsoft.com/office/drawing/2008/diagram",
    "http://schemas.microsoft.com/office/word/2010/wordprocessingShape",
    "http://schemas.microsoft.com/office/word/2010/wordprocessingGroup",
    "http://schemas.microsoft.com/office/word/2010/wordprocessingCanvas",
)

#: Microsoft's post-ECMA extension namespaces. Matched by prefix because
#: they are versioned per Office release (``.../office/word/2010/wordml``,
#: ``.../office/drawing/2010/main``, ...) and new ones keep appearing.
#:
#: ``urn:schemas-microsoft-com:mac:vml`` is listed alongside them: it is
#: the Mac build's VML extension, the same kind of thing as
#: ``http://schemas.microsoft.com/office/mac/word/2008/main``, and
#: classifying one as an extension and the other as a foreign fingerprint
#: meant ``clean_nonstandard_xml`` and ``clean_microsoft_extension_xml``
#: disagreed about the same authoring machine's markup.
MS_EXTENSION_PREFIXES = (
    "http://schemas.microsoft.com/office/word/",
    "http://schemas.microsoft.com/office/",
    "urn:schemas-microsoft-com:mac:",
)

#: The three buckets :func:`classify_namespace` returns.
OOXML = "ooxml"
MS_EXTENSION = "ms_extension"
FOREIGN = "foreign"


def classify_namespace(namespace: str) -> str:
    """Return :data:`OOXML`, :data:`MS_EXTENSION` or :data:`FOREIGN`.

    The allow-list and :data:`MS_CONTENT_PREFIXES` both win over
    :data:`MS_EXTENSION_PREFIXES`, so a namespace that carries document
    content is kept however it is hosted.
    """
    if namespace in OOXML_NAMESPACES:
        return OOXML
    if namespace.startswith(MS_CONTENT_PREFIXES):
        return OOXML
    if namespace.startswith(MS_EXTENSION_PREFIXES):
        return MS_EXTENSION
    return FOREIGN


def should_remove_namespace(namespace: str, *, remove_foreign: bool, remove_ms: bool) -> bool:
    """Whether the scrubbing settings drop content in ``namespace``.

    ``remove_foreign`` is ``clean_nonstandard_xml``, ``remove_ms`` is
    ``clean_microsoft_extension_xml``. An :data:`OOXML` namespace is never
    dropped by either.
    """
    bucket = classify_namespace(namespace)
    if bucket == OOXML:
        return False
    if bucket == MS_EXTENSION:
        return remove_ms
    return remove_foreign
