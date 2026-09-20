"""Document scanning/indexing layer extracted from ``marcut.docx_io``.

Slice 4 of the docx_io package split (docs/design/docx_io_package_split.md,
Section 4). Moved verbatim: ``_iter_part_elements``,
``_iter_part_elements_with_parts``, the ``_scan_*`` family
(``_scan_drawing_tag``, ``_scan_run_contents``, ``_append_run``,
``_scan_paragraph``, ``_scan_container``, ``_scan_table_xml``), and
``_build()``. This is the layer that walks
body/headers/footers/footnotes/endnotes/text-boxes/content-controls into a
flat ``text`` + ``index`` pair (plus any ``detached_parts`` picked up along
the way) that ``DocxMap.apply_replacements()`` depends on for
character-offset span lookups.

``DocxMap`` (``docx_pkg/document.py``) composes a ``DocumentIndex`` in
``__init__`` and re-exposes ``.text``/``.index``/``.detached_parts`` back
onto itself for backward compatibility. ``_iter_part_elements``/
``_iter_part_elements_with_parts`` are injected directly into
``MetadataHardener`` (``hardening.py``) and ``RevisionWriter``
(``revision_writer.py``) at construction time (Slice 5), which is why
``DocxMap`` keeps thin delegating methods for those two rather than
duplicating them here -- they remain part of its public/tested surface
even though the hardening/revision-writing code no longer routes through
them.
"""

from typing import Any, Dict, Iterable, List, Optional, Tuple

#: SmartArt (P9). ``word/diagrams/data*.xml`` is the diagram's own model
#: (``dgm:``, ECMA-376 DrawingML Diagram); ``word/diagrams/drawing*.xml``
#: is Word's cached rendering of it (``dsp:``, Microsoft's drawing
#: extension). Both carry the same visible text, both ship in the output,
#: and neither is WordprocessingML -- which is why they need their own
#: scan pass and their own (plain, untracked) replacement path.
DGM_NS = "http://schemas.openxmlformats.org/drawingml/2006/diagram"
DSP_NS = "http://schemas.microsoft.com/office/drawing/2008/diagram"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"

_DGM_PT = f"{{{DGM_NS}}}pt"
_DSP_SP = f"{{{DSP_NS}}}sp"
_DSP_TXBODY = f"{{{DSP_NS}}}txBody"
_A_P = f"{{{A_NS}}}p"
_A_T = f"{{{A_NS}}}t"
#: A DrawingML line break inside an ``a:p``. It is a sibling of the
#: ``a:r`` runs, not a child of one, and it renders as a line break in the
#: shape -- exactly what ``w:br`` does in a ``w:p``, which python-docx
#: renders as ``"\n"`` in ``Run.text``.
_A_BR = f"{{{A_NS}}}br"

#: Prefix of every part the diagram scan considers, matched
#: case-insensitively on the package-relative name.
DIAGRAM_PART_PREFIX = "word/diagrams/"


class DiagramPart:
    """One ``word/diagrams/*.xml`` part whose text is indexed (P9).

    Holds the parsed root alongside the ``python-docx`` part it came from
    and a dirty flag. ``DocxMap.save()`` writes the root back into the
    part's blob **only** when something actually replaced text in it, so a
    document that is scrubbed but never redacted ships its diagram parts
    byte-for-byte as they arrived.
    """

    __slots__ = ("part", "root", "name", "dirty")

    def __init__(self, part: Any, root: Any, name: str):
        self.part = part
        self.root = root
        self.name = name
        self.dirty = False


class DiagramTextRun:
    """A run-like adapter over one DrawingML ``a:t`` element (P9).

    ``DocumentIndex`` indexes characters as ``(paragraph, run, offset)``
    triples and ``RevisionWriter`` maps offsets back through the ``run``
    object's ``.text``. DrawingML has no ``w:r``/``w:ins``/``w:del``, so a
    diagram's text gets this minimal stand-in instead: same ``.text``
    read/write contract, one instance per ``a:t`` (so the identity-keyed
    buckets in ``apply_replacements`` group correctly), plus the owning
    part so a replacement can mark it dirty and name it in the report.
    """

    __slots__ = ("_element", "diagram")

    def __init__(self, element: Any, diagram: DiagramPart):
        self._element = element
        self.diagram = diagram

    @property
    def part_name(self) -> str:
        return self.diagram.name

    @property
    def text(self) -> str:
        return self._element.text or ""

    @text.setter
    def text(self, value: str) -> None:
        self._element.text = value
        self.diagram.dirty = True


class DocumentIndex:
    def __init__(self, doc: Any, warnings: List[Dict[str, Any]]):
        self.doc = doc
        self.text = ""
        self.index = []
        self.detached_parts = []  # Track pars that need manual blob update
        # P9: SmartArt. ``diagram_parts`` is every word/diagrams/* part
        # whose text got indexed; ``diagram_ranges`` is the
        # ``(start, end, part name)`` of each one's slice of ``text``, in
        # ascending order, so a span offset can be attributed to the part
        # it came from for the audit report.
        self.diagram_parts: List[DiagramPart] = []
        self.diagram_ranges: List[Tuple[int, int, str]] = []
        self.warnings = warnings
        self._build()

    def diagram_part_at(self, offset: int) -> Optional[str]:
        """The ``word/diagrams/*.xml`` part covering ``offset``, if any.

        Linear over the number of diagrams in the document (single digits
        in every real file), and returns ``None`` for the overwhelmingly
        common case of a document with no diagram text at all.
        """
        for start, end, name in self.diagram_ranges:
            if start <= offset < end:
                return name
        return None

    def _iter_part_elements(self) -> Iterable[Any]:
        seen = set()
        if self.doc.element is not None:
            seen.add(id(self.doc.element))
            yield self.doc.element
        for rel in self.doc.part.rels.values():
            if any(key in rel.reltype for key in ("header", "footer", "footnotes", "endnotes", "settings", "styles")):
                if hasattr(rel.target_part, "element"):
                    root = rel.target_part.element
                    if id(root) not in seen:
                        seen.add(id(root))
                        yield root
        for _, root in self.detached_parts:
            if id(root) not in seen:
                seen.add(id(root))
                yield root

    def _iter_part_elements_with_parts(self) -> Iterable[Tuple[Any, Any]]:
        seen = set()
        if self.doc.element is not None:
            seen.add(id(self.doc.element))
            yield self.doc.part, self.doc.element
        for rel in self.doc.part.rels.values():
            if any(key in rel.reltype for key in ("header", "footer", "footnotes", "endnotes", "settings", "styles")):
                if hasattr(rel.target_part, "element"):
                    root = rel.target_part.element
                    if id(root) not in seen:
                        seen.add(id(root))
                        yield rel.target_part, root
        for part, root in self.detached_parts:
            if id(root) not in seen:
                seen.add(id(root))
                yield part, root

    def _scan_drawing_tag(self, drawing_element):
        """Deep traversal for Text Boxes inside w:drawing or w:pict."""
        from docx.text.paragraph import Paragraph
        from docx.oxml.ns import qn

        # w:drawing -> ... -> w:txbxContent -> w:p
        for txbx in drawing_element.iter(qn('w:txbxContent')):
            for content_node in txbx:
                if content_node.tag == qn('w:p'):
                    p = Paragraph(content_node, self.doc)
                    self._scan_paragraph(p)
                elif content_node.tag == qn('w:tbl'):
                     # recursive scan for table inside text box
                     self._scan_table_xml(content_node)

    def _scan_run_contents(self, run_element):
        """Scan a w:r element for nested drawings."""
        from docx.oxml.ns import qn
        # w:r -> w:drawing | w:pict
        for tag_name in ['w:drawing', 'w:pict']:
             for drawing in run_element.iter(qn(tag_name)):
                 self._scan_drawing_tag(drawing)

    def _append_run(self, para, run):
        t = run.text or ""
        for i, ch in enumerate(t):
            self.text += ch
            self.index.append((para, run, i))

    def _scan_paragraph(self, para):
        from docx.text.run import Run
        from docx.oxml.ns import qn

        # Iterate over children to catch runs inside hyperlinks AND drawings (text boxes)
        for child in para._element:
            if child.tag == qn('w:r'):
                run = Run(child, para)
                self._append_run(para, run)
                self._scan_run_contents(child)
            elif child.tag == qn('w:hyperlink'):
                for subchild in child:
                    if subchild.tag == qn('w:r'):
                        run = Run(subchild, para)
                        self._append_run(para, run)
                        self._scan_run_contents(subchild)
                    elif subchild.tag == qn('w:ins'):
                        for node in subchild:
                            if node.tag == qn('w:r'):
                                run = Run(node, para)
                                self._append_run(para, run)
                                self._scan_run_contents(node)
            elif child.tag == qn('w:drawing') or child.tag == qn('w:pict'):
                # Direct child drawings (less common but supported)
                self._scan_drawing_tag(child)
            elif child.tag == qn('w:fldSimple'):
                # Simple Field (scan runs inside)
                for subchild in child:
                    if subchild.tag == qn('w:r'):
                        run = Run(subchild, para)
                        self._append_run(para, run)
                        self._scan_run_contents(subchild)
                    elif subchild.tag == qn('w:ins'):
                        for node in subchild:
                            if node.tag == qn('w:r'):
                                run = Run(node, para)
                                self._append_run(para, run)
                                self._scan_run_contents(node)
            elif child.tag == qn('w:sdt'):
                # Inline Content Control
                # w:sdt -> w:sdtContent -> w:r
                for sdt_content in child.iter(qn('w:sdtContent')):
                    for subchild in sdt_content:
                        if subchild.tag == qn('w:r'):
                            run = Run(subchild, para)
                            self._append_run(para, run)
                            self._scan_run_contents(subchild)
                        elif subchild.tag == qn('w:ins'):
                            for node in subchild:
                                if node.tag == qn('w:r'):
                                    run = Run(node, para)
                                    self._append_run(para, run)
                                    self._scan_run_contents(node)
                        # Could recursively support other inline content here
            elif child.tag == qn('w:ins'):
                # Tracked Changes Insertion -> w:r
                for subchild in child:
                    if subchild.tag == qn('w:r'):
                        run = Run(subchild, para)
                        self._append_run(para, run)
                        self._scan_run_contents(subchild)

        self.text += "\n"
        self.index.append(("break", None, None))

    def _scan_container(self, container):
        from docx.text.paragraph import Paragraph
        from docx.oxml.ns import qn

        # Robustly get XML element to iterate
        element = getattr(container, 'element', getattr(container, '_element', None))
        if element is None:
            return

        # Handle Document object which wraps w:document -> w:body
        if element.tag == qn('w:document'):
            element = element.body

        # Iterate all children to catch w:sdt (Content Controls)
        for child in element:
            if child.tag == qn('w:p'):
                p = Paragraph(child, self.doc)
                self._scan_paragraph(p)
            elif child.tag == qn('w:tbl'):
                self._scan_table_xml(child)
            elif child.tag == qn('w:sdt'):
                # Block Level Content Control
                # w:sdt -> w:sdtContent -> (w:p | w:tbl | w:sdt)
                for sdt_content in child.iter(qn('w:sdtContent')):
                    for node in sdt_content:
                        if node.tag == qn('w:p'):
                            p = Paragraph(node, self.doc)
                            self._scan_paragraph(p)
                        elif node.tag == qn('w:tbl'):
                            self._scan_table_xml(node)
                        # We could recurse for nested SDTs, but 1 level deep often suffices.
                        # For true recursion we'd need a helper, but this covers 99%.

    def _scan_table_xml(self, tbl_element):
        """Recursively scan a table element (w:tbl) found inside another container."""
        from docx.text.paragraph import Paragraph
        from docx.oxml.ns import qn

        # w:tbl -> w:tr -> w:tc -> (w:p | w:tbl)
        for tr in tbl_element.iter(qn('w:tr')):
            for tc in tr.iter(qn('w:tc')):
                for child in tc:
                    if child.tag == qn('w:p'):
                        p = Paragraph(child, self.doc)
                        self._scan_paragraph(p)
                    elif child.tag == qn('w:tbl'):
                        # Nested table inside a cell
                        self._scan_table_xml(child)
                    elif child.tag == qn('w:sdt'):
                        # Sdt inside table cell?
                         # w:sdt -> w:sdtContent -> (w:p | w:r)
                        for sdt_content in child.iter(qn('w:sdtContent')):
                            for node in sdt_content:
                                if node.tag == qn('w:p'):
                                    p = Paragraph(node, self.doc)
                                    self._scan_paragraph(p)
                                elif node.tag == qn('w:r'):
                                    # Scan runs inside table/SDT for drawings too
                                    self._scan_run_contents(node)


    def _build(self):
        # Scan headers and footers first (to ensure they are indexed)
        # Use set of ELEMENT IDs to avoid duplicates (proxy objects have different IDs)
        scanned_elements = set()

        for section in self.doc.sections:
            # Check Headers
            for header in [section.header, section.first_page_header, section.even_page_header]:
                if header and not header.is_linked_to_previous:
                    # Deduplicate based on the XML element ID
                    el_id = id(header._element)
                    if el_id not in scanned_elements:
                        self._scan_container(header)
                        scanned_elements.add(el_id)

            # Check Footers
            for footer in [section.footer, section.first_page_footer, section.even_page_footer]:
                if footer and not footer.is_linked_to_previous:
                    el_id = id(footer._element)
                    if el_id not in scanned_elements:
                        self._scan_container(footer)
                        scanned_elements.add(el_id)

        # Scan footnotes
        try:
            part = self.doc.part
            footnote_part = None
            for rel in part.rels.values():
                if "footnotes" in rel.reltype:
                    footnote_part = rel.target_part
                    break

            if footnote_part:
                from docx.text.paragraph import Paragraph
                from docx.oxml.ns import qn
                from docx.oxml import parse_xml

                # Check if we have a live element or need to parse from blob
                root = None
                try:
                    if hasattr(footnote_part, 'element'):
                        root = footnote_part.element
                except Exception:
                    # Accessing .element failed (likely generic Part)
                    root = None

                if root is None:
                    root = parse_xml(footnote_part.blob)
                    # Register for saving later
                    self.detached_parts.append((footnote_part, root))

                # Iterate w:footnote elements
                for fn in root.findall(qn('w:footnote')):
                    for child in fn:
                        if child.tag == qn('w:p'):
                            # Wrap and scan
                            p = Paragraph(child, self.doc)
                            self._scan_paragraph(p)
                        elif child.tag == qn('w:tbl'):
                            self._scan_table_xml(child)
                        elif child.tag == qn('w:sdt'):
                            # SDT in Footnote
                            for sdt_content in child.iter(qn('w:sdtContent')):
                                for node in sdt_content:
                                    if node.tag == qn('w:p'):
                                        p = Paragraph(node, self.doc)
                                        self._scan_paragraph(p)
                                    elif node.tag == qn('w:tbl'):
                                        self._scan_table_xml(node)
        except Exception as exc:
            self.warnings.append({
                "code": "FOOTNOTE_SCAN_FAILED",
                "message": "Footnote content could not be scanned for redaction.",
                "details": str(exc)
            })

        # Scan endnotes
        try:
            part = self.doc.part
            endnote_part = None
            for rel in part.rels.values():
                if "endnotes" in rel.reltype:
                    endnote_part = rel.target_part
                    break

            if endnote_part:
                from docx.text.paragraph import Paragraph
                from docx.oxml.ns import qn
                from docx.oxml import parse_xml

                # Robustly get the root element
                root = None
                try:
                    if hasattr(endnote_part, 'element'):
                        root = endnote_part.element
                except Exception:
                    root = None

                if root is None:
                    root = parse_xml(endnote_part.blob)
                    # Register for saving later
                    self.detached_parts.append((endnote_part, root))

                # Iterate w:endnote elements
                for en in root.findall(qn('w:endnote')):
                    for child in en:
                        if child.tag == qn('w:p'):
                            # Wrap and scan
                            p = Paragraph(child, self.doc)
                            self._scan_paragraph(p)
                        elif child.tag == qn('w:tbl'):
                            self._scan_table_xml(child)
                        elif child.tag == qn('w:sdt'):
                            # SDT in Endnote
                            for sdt_content in child.iter(qn('w:sdtContent')):
                                for node in sdt_content:
                                    if node.tag == qn('w:p'):
                                        p = Paragraph(node, self.doc)
                                        self._scan_paragraph(p)
                                    elif node.tag == qn('w:tbl'):
                                        self._scan_table_xml(node)
        except Exception as exc:
            self.warnings.append({
                "code": "ENDNOTE_SCAN_FAILED",
                "message": "Endnote content could not be scanned for redaction.",
                "details": str(exc)
            })

        # Scan main document body
        self._scan_container(self.doc)

        # Scan SmartArt diagrams last (P9). Deliberately after the body
        # rather than immediately after the endnotes: the diagram slice is
        # then the tail of ``text``, so every offset a document already
        # had keeps its value and nothing but SmartArt itself moves.
        self._scan_diagram_parts()

    # -- SmartArt (P9) -------------------------------------------------

    def _iter_diagram_parts(self) -> Iterable[Tuple[str, Any]]:
        """``(package-relative name, part)`` for every diagram part.

        Walked off the package rather than the document part's
        relationships: ``word/diagrams/drawing1.xml`` is related to
        ``data1.xml``, not to ``document.xml``, and a diagram anchored in
        a header hangs off the header part. The package's own part list
        is the one place all of them are visible at once.
        """
        try:
            package = self.doc.part.package
        except Exception:
            return
        try:
            parts = list(package.iter_parts())
        except Exception:
            try:
                parts = list(package.parts)
            except Exception:
                return
        found: Dict[str, Any] = {}
        for part in parts:
            name = str(getattr(part, "partname", "") or "").lstrip("/")
            lowered = name.lower()
            if not lowered.startswith(DIAGRAM_PART_PREFIX) or not lowered.endswith(".xml"):
                continue
            found.setdefault(name, part)
        # Sorted by part name, not by the order the relationship graph
        # happens to reach them: the character offsets this scan produces
        # must not depend on how a diagram is anchored.
        for name in sorted(found):
            yield name, found[name]

    def _diagram_paragraphs(self, name: str, root: Any) -> Iterable[Any]:
        """The ``a:p`` elements carrying visible text in one diagram part.

        ``data*.xml``: each ``dgm:pt`` holds a ``dgm:t`` text body, and a
        point without one (the presentation-only points Word emits
        alongside the data points) simply yields nothing.
        ``drawing*.xml``: each ``dsp:sp`` holds a ``dsp:txBody``. Both are
        walked in document order so the index is deterministic.
        """
        lowered = name.lower()
        if "drawing" in lowered:
            for shape in root.iter(_DSP_SP):
                for body in shape.iter(_DSP_TXBODY):
                    for para in body.iter(_A_P):
                        yield para
        else:
            for point in root.iter(_DGM_PT):
                for para in point.iter(_A_P):
                    yield para

    def _scan_diagram_parts(self) -> None:
        for name, part in self._iter_diagram_parts():
            try:
                blob = part.blob
            except Exception:
                continue
            if not blob:
                continue
            try:
                from .xml_utils import _safe_fromstring

                root = _safe_fromstring(blob)
            except Exception as exc:
                self.warnings.append({
                    "code": "SMARTART_SCAN_FAILED",
                    "message": "SmartArt diagram text could not be scanned for redaction.",
                    "details": f"{name}: {exc}",
                })
                continue
            diagram = DiagramPart(part, root, name)
            start = len(self.text)
            for para in self._diagram_paragraphs(name, root):
                appended = False
                # ``a:t`` and ``a:br`` together, in document order: a line
                # break inside a shape is a break in the text, and
                # indexing only the ``a:t`` nodes ran the two lines
                # together -- "John<a:br/>Smith" indexed as "JohnSmith",
                # which no name or address rule can match, and a rule that
                # did match matched across a break that is not there.
                for node in para.iter(_A_T, _A_BR):
                    if node.tag == _A_BR:
                        self.text += "\n"
                        self.index.append(("break", None, None))
                        appended = True
                        continue
                    run = DiagramTextRun(node, diagram)
                    value = run.text
                    for i, ch in enumerate(value):
                        self.text += ch
                        self.index.append((para, run, i))
                    appended = appended or bool(value)
                if appended:
                    # Same paragraph terminator the WordprocessingML scan
                    # writes, so a detector can never run a match across
                    # two diagram nodes that are not adjacent on screen.
                    self.text += "\n"
                    self.index.append(("break", None, None))
            if len(self.text) > start:
                self.diagram_parts.append(diagram)
                self.diagram_ranges.append((start, len(self.text), name))
