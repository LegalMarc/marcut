"""Programmatic DOCX fixture builders for the docx_io golden-file harness
(issue #70 / docs/design/docx_io_package_split.md §3.2 item 1).

Every fixture is generated from scratch at test time (no binary blobs
committed to the repo) so the harness stays reviewable and has no stale
binary drift. Determinism is the load-bearing property here: two runs of
`build_kitchen_sink_docx()` on the same interpreter must produce byte-for-
byte identical `.docx` output, because the golden JSON snapshots in
`tests/docx_io_golden/golden/` are diffed against a fresh build every time
the harness runs. In particular:

- `core_properties.created`/`.modified` are pinned to a fixed UTC instant
  (python-docx would otherwise leave whatever the template shipped with,
  which is fine, but pinning removes any doubt).
- Every author/date on a *pre-existing* tracked-change element (`w:ins`/
  `w:del` already present "on load") is a fixed literal, never
  `datetime.now()`.
- The one source of real non-determinism -- `DocxMap.apply_replacements()`
  stamping fresh `w:ins`/`w:del` elements with `datetime.now(timezone.utc)`
  -- is handled on the harness side (see `harness.py`'s
  `_normalize_dynamic_attrs`), not here.

The fixture covers every container type enumerated in the issue:
plain paragraphs; tables incl. a nested table; headers/footers; footnotes;
endnotes; a legacy VML textbox/drawing; block-level and inline content
controls (`w:sdt`); tracked-changes already present on load; an embedded
OLE object; a hyperlink; comments in all three visibility states the
codebase's `_comment_visibility_map()` distinguishes (visible/hidden/
deleted); and a mail-merge field.

Each piece of redactable body text carries a distinct, greppable marker
(`BODYMARK`, `TABLEMARK`, ...) so the harness can locate it in
`DocxMap.text` by substring search and build `apply_replacements()` spans
without hard-coding character offsets that would drift if this file
changes.
"""
from __future__ import annotations

import io
from datetime import datetime, timezone
from xml.etree import ElementTree as ET
import zipfile

from docx import Document

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
V_NS = "urn:schemas-microsoft-com:vml"
O_NS = "urn:schemas-microsoft-com:office:office"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"

FIXED_DATE = datetime(2020, 1, 1, tzinfo=timezone.utc)
PRIOR_REVISION_DATE = "2020-01-01T00:00:00Z"

# Markers are deliberately distinct substrings (no marker is a substring of
# another) so `DocxMap.text.index(marker)` can never match the wrong one.
MARKERS = {
    "body": "BODYMARK_a1",
    "table": "TABLEMARK_b2",
    "nested_table": "NESTEDTABLEMARK_c3",
    "header": "HEADERMARK_d4",
    "footer": "FOOTERMARK_e5",
    "footnote": "FOOTNOTEMARK_f6",
    "endnote": "ENDNOTEMARK_g7",
    "textbox": "TEXTBOXMARK_h8",
    "sdt_block": "SDTBLOCKMARK_i9",
    "sdt_inline": "SDTINLINEMARK_j10",
    "hyperlink": "HYPERLINKMARK_k11",
    "comment_visible_anchor": "COMMENTVISIBLEMARK_l12",
    "comment_hidden_anchor": "COMMENTHIDDENMARK_m13",
    "prior_insert": "PRIORINSERTMARK_n14",
}

# Markers that DocxMap._build() is expected to index and that the harness
# therefore includes in its apply_replacements() spans. Deliberately
# excludes markers that live in prose the scanner never sees (comment
# bodies, deleted-on-load text, mail-merge instructions) -- their absence
# from redaction is itself part of what the golden snapshot characterizes.
REDACTABLE_MARKERS = (
    "body",
    "table",
    "nested_table",
    "header",
    "footer",
    "footnote",
    "endnote",
    "textbox",
    "sdt_block",
    "sdt_inline",
    "hyperlink",
    "comment_visible_anchor",
    "comment_hidden_anchor",
    "prior_insert",
)


def _qn(ns: str, tag: str) -> str:
    return f"{{{ns}}}{tag}"


def _read_zip_entry(path: str, name: str) -> bytes:
    with zipfile.ZipFile(path) as zf:
        return zf.read(name)


def _patch_zip(path: str, updates: dict, new_entries: dict | None = None) -> None:
    new_entries = new_entries or {}
    buf = io.BytesIO()
    with zipfile.ZipFile(path, "r") as zin:
        existing = {i.filename for i in zin.infolist()}
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = updates.get(item.filename, zin.read(item.filename))
                # Pin the ZIP member timestamp so byte-identical fixture
                # rebuilds don't depend on wall-clock time at all (the
                # harness canonicalizes XML content rather than comparing
                # raw ZIP bytes, but keeping this deterministic too costs
                # nothing and makes ad-hoc `diff` of two fixture builds
                # meaningful).
                item.date_time = (2020, 1, 1, 0, 0, 0)
                zout.writestr(item, data)
            for name, data in new_entries.items():
                if name not in existing:
                    info = zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
                    info.compress_type = zipfile.ZIP_DEFLATED
                    zout.writestr(info, data)
    with open(path, "wb") as f:
        f.write(buf.getvalue())


def _add_default_content_type(content_types_xml: bytes, extension: str, content_type: str) -> bytes:
    root = ET.fromstring(content_types_xml)
    for default in root.findall(_qn(CT_NS, "Default")):
        if default.get("Extension") == extension:
            return content_types_xml  # already registered, don't collide
    ET.SubElement(root, _qn(CT_NS, "Default"), {
        "Extension": extension,
        "ContentType": content_type,
    })
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _add_override_content_type(content_types_xml: bytes, part_name: str, content_type: str) -> bytes:
    root = ET.fromstring(content_types_xml)
    for override in root.findall(_qn(CT_NS, "Override")):
        if override.get("PartName") == part_name:
            return content_types_xml
    ET.SubElement(root, _qn(CT_NS, "Override"), {
        "PartName": part_name,
        "ContentType": content_type,
    })
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _add_relationship(rels_xml: bytes, rel_id: str, rel_type: str, target: str,
                       target_mode: str | None = None) -> bytes:
    root = ET.fromstring(rels_xml)
    for rel in root.findall(_qn(REL_NS, "Relationship")):
        if rel.get("Id") == rel_id:
            return rels_xml
    attrs = {"Id": rel_id, "Type": rel_type, "Target": target}
    if target_mode:
        attrs["TargetMode"] = target_mode
    ET.SubElement(root, _qn(REL_NS, "Relationship"), attrs)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def build_kitchen_sink_docx(path: str) -> None:
    """Write a single DOCX fixture at `path` covering every container type
    listed in issue #70. Deterministic across repeated calls."""
    doc = Document()
    cp = doc.core_properties
    cp.created = FIXED_DATE
    cp.modified = FIXED_DATE
    cp.author = "Golden Fixture Author"
    cp.title = "docx_io golden fixture"

    doc.add_paragraph("Plain paragraph with no PII-like content.")
    doc.add_paragraph(f"Body paragraph containing {MARKERS['body']} inline.")

    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = f"Table cell with {MARKERS['table']}."
    nested_cell = table.cell(1, 1)
    nested_table = nested_cell.add_table(rows=1, cols=1)
    nested_table.cell(0, 0).text = f"Nested table cell with {MARKERS['nested_table']}."

    section = doc.sections[0]
    section.header.paragraphs[0].text = f"Header with {MARKERS['header']}."
    section.footer.paragraphs[0].text = f"Footer with {MARKERS['footer']}."

    doc.save(path)

    _inject_footnote_endnote(path)
    _inject_comments(path)
    _inject_textbox_and_sdt(path)
    _inject_prior_tracked_changes(path)
    _inject_hyperlink(path)
    _inject_ole_object(path)
    _inject_mail_merge(path)


def _inject_footnote_endnote(path: str) -> None:
    content_types = _read_zip_entry(path, "[Content_Types].xml")
    doc_rels = _read_zip_entry(path, "word/_rels/document.xml.rels")

    footnotes_xml = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<w:footnotes xmlns:w="' + W_NS.encode() + b'">'
        b'<w:footnote w:type="separator" w:id="-1"><w:p/></w:footnote>'
        b'<w:footnote w:type="continuationSeparator" w:id="0"><w:p/></w:footnote>'
        b'<w:footnote w:id="1"><w:p><w:r><w:t>Footnote text '
        + MARKERS["footnote"].encode() + b'</w:t></w:r></w:p></w:footnote>'
        b'</w:footnotes>'
    )
    content_types = _add_override_content_type(
        content_types, "/word/footnotes.xml",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml",
    )
    doc_rels = _add_relationship(
        doc_rels, "rIdFootnotes",
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footnotes",
        "footnotes.xml",
    )

    endnotes_xml = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<w:endnotes xmlns:w="' + W_NS.encode() + b'">'
        b'<w:endnote w:type="separator" w:id="-1"><w:p/></w:endnote>'
        b'<w:endnote w:type="continuationSeparator" w:id="0"><w:p/></w:endnote>'
        b'<w:endnote w:id="1"><w:p><w:r><w:t>Endnote text '
        + MARKERS["endnote"].encode() + b'</w:t></w:r></w:p></w:endnote>'
        b'</w:endnotes>'
    )
    content_types = _add_override_content_type(
        content_types, "/word/endnotes.xml",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.endnotes+xml",
    )
    doc_rels = _add_relationship(
        doc_rels, "rIdEndnotes",
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/endnotes",
        "endnotes.xml",
    )

    _patch_zip(
        path,
        {"[Content_Types].xml": content_types, "word/_rels/document.xml.rels": doc_rels},
        {"word/footnotes.xml": footnotes_xml, "word/endnotes.xml": endnotes_xml},
    )

    document_xml = _read_zip_entry(path, "word/document.xml")
    root = ET.fromstring(document_xml)
    body = root.find(_qn(W_NS, "body"))

    para_refs = ET.SubElement(body, _qn(W_NS, "p"))
    run_fn = ET.SubElement(para_refs, _qn(W_NS, "r"))
    ET.SubElement(run_fn, _qn(W_NS, "footnoteReference"), {_qn(W_NS, "id"): "1"})
    run_en = ET.SubElement(para_refs, _qn(W_NS, "r"))
    ET.SubElement(run_en, _qn(W_NS, "endnoteReference"), {_qn(W_NS, "id"): "1"})

    _write_document_xml(path, root)


def _inject_comments(path: str) -> None:
    """Three comments in the three states `_comment_visibility_map()`
    distinguishes: visible (plain anchored text), hidden (anchored text is
    inside a `w:vanish` run), and deleted (the comment id has no matching
    `w:commentRangeStart` at all -- the "orphaned comment" edge case the
    design doc calls out, which the map classifies as "deleted")."""
    content_types = _read_zip_entry(path, "[Content_Types].xml")
    doc_rels = _read_zip_entry(path, "word/_rels/document.xml.rels")

    comments_xml = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<w:comments xmlns:w="' + W_NS.encode() + b'">'
        b'<w:comment w:id="1" w:author="Tester" w:date="' + PRIOR_REVISION_DATE.encode() + b'">'
        b'<w:p><w:r><w:t>Visible comment body text.</w:t></w:r></w:p></w:comment>'
        b'<w:comment w:id="2" w:author="Tester" w:date="' + PRIOR_REVISION_DATE.encode() + b'">'
        b'<w:p><w:r><w:t>Hidden comment body text.</w:t></w:r></w:p></w:comment>'
        b'<w:comment w:id="3" w:author="Tester" w:date="' + PRIOR_REVISION_DATE.encode() + b'">'
        b'<w:p><w:r><w:t>Orphaned comment with no matching range (deleted).</w:t></w:r></w:p>'
        b'</w:comment>'
        b'</w:comments>'
    )
    content_types = _add_override_content_type(
        content_types, "/word/comments.xml",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml",
    )
    doc_rels = _add_relationship(
        doc_rels, "rIdComments",
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments",
        "comments.xml",
    )
    _patch_zip(
        path,
        {"[Content_Types].xml": content_types, "word/_rels/document.xml.rels": doc_rels},
        {"word/comments.xml": comments_xml},
    )

    document_xml = _read_zip_entry(path, "word/document.xml")
    root = ET.fromstring(document_xml)
    body = root.find(_qn(W_NS, "body"))

    # Comment 1: visible anchor around ordinary body text.
    ET.SubElement(body, _qn(W_NS, "commentRangeStart"), {_qn(W_NS, "id"): "1"})
    para_visible = ET.SubElement(body, _qn(W_NS, "p"))
    run_visible = ET.SubElement(para_visible, _qn(W_NS, "r"))
    t_visible = ET.SubElement(run_visible, _qn(W_NS, "t"))
    t_visible.text = f"Anchored text {MARKERS['comment_visible_anchor']}."
    ET.SubElement(body, _qn(W_NS, "commentRangeEnd"), {_qn(W_NS, "id"): "1"})
    para_ref1 = ET.SubElement(body, _qn(W_NS, "p"))
    run_ref1 = ET.SubElement(para_ref1, _qn(W_NS, "r"))
    ET.SubElement(run_ref1, _qn(W_NS, "commentReference"), {_qn(W_NS, "id"): "1"})

    # Comment 2: hidden anchor -- anchored run carries w:vanish.
    ET.SubElement(body, _qn(W_NS, "commentRangeStart"), {_qn(W_NS, "id"): "2"})
    para_hidden = ET.SubElement(body, _qn(W_NS, "p"))
    run_hidden = ET.SubElement(para_hidden, _qn(W_NS, "r"))
    rpr_hidden = ET.SubElement(run_hidden, _qn(W_NS, "rPr"))
    ET.SubElement(rpr_hidden, _qn(W_NS, "vanish"))
    t_hidden = ET.SubElement(run_hidden, _qn(W_NS, "t"))
    t_hidden.text = f"Anchored text {MARKERS['comment_hidden_anchor']}."
    ET.SubElement(body, _qn(W_NS, "commentRangeEnd"), {_qn(W_NS, "id"): "2"})
    para_ref2 = ET.SubElement(body, _qn(W_NS, "p"))
    run_ref2 = ET.SubElement(para_ref2, _qn(W_NS, "r"))
    ET.SubElement(run_ref2, _qn(W_NS, "commentReference"), {_qn(W_NS, "id"): "2"})

    # Comment 3: intentionally no commentRangeStart/End at all (id "3" is
    # only referenced, never anchored) -- the orphaned-comment "deleted"
    # classification path in `_comment_visibility_map()`.
    para_ref3 = ET.SubElement(body, _qn(W_NS, "p"))
    run_ref3 = ET.SubElement(para_ref3, _qn(W_NS, "r"))
    ET.SubElement(run_ref3, _qn(W_NS, "commentReference"), {_qn(W_NS, "id"): "3"})

    _write_document_xml(path, root)


def _inject_textbox_and_sdt(path: str) -> None:
    document_xml = _read_zip_entry(path, "word/document.xml")
    root = ET.fromstring(document_xml)
    body = root.find(_qn(W_NS, "body"))

    # Legacy VML textbox: w:pict > v:shape > v:textbox > w:txbxContent > w:p
    para_tb = ET.SubElement(body, _qn(W_NS, "p"))
    run_tb = ET.SubElement(para_tb, _qn(W_NS, "r"))
    pict = ET.SubElement(run_tb, _qn(W_NS, "pict"))
    shape = ET.SubElement(pict, _qn(V_NS, "shape"))
    textbox = ET.SubElement(shape, _qn(V_NS, "textbox"))
    txbx_content = ET.SubElement(textbox, _qn(W_NS, "txbxContent"))
    tb_p = ET.SubElement(txbx_content, _qn(W_NS, "p"))
    tb_r = ET.SubElement(tb_p, _qn(W_NS, "r"))
    tb_t = ET.SubElement(tb_r, _qn(W_NS, "t"))
    tb_t.text = f"Textbox text {MARKERS['textbox']}"

    # Block-level content control: w:sdt > w:sdtContent > w:p > w:r > w:t
    sdt = ET.SubElement(body, _qn(W_NS, "sdt"))
    ET.SubElement(sdt, _qn(W_NS, "sdtPr"))
    sdt_content = ET.SubElement(sdt, _qn(W_NS, "sdtContent"))
    sdt_p = ET.SubElement(sdt_content, _qn(W_NS, "p"))
    sdt_r = ET.SubElement(sdt_p, _qn(W_NS, "r"))
    sdt_t = ET.SubElement(sdt_r, _qn(W_NS, "t"))
    sdt_t.text = f"SDT text {MARKERS['sdt_block']}"

    # Inline content control: w:p > w:sdt > w:sdtContent > w:r > w:t
    para_inline_sdt = ET.SubElement(body, _qn(W_NS, "p"))
    inline_sdt = ET.SubElement(para_inline_sdt, _qn(W_NS, "sdt"))
    ET.SubElement(inline_sdt, _qn(W_NS, "sdtPr"))
    inline_sdt_content = ET.SubElement(inline_sdt, _qn(W_NS, "sdtContent"))
    inline_sdt_r = ET.SubElement(inline_sdt_content, _qn(W_NS, "r"))
    inline_sdt_t = ET.SubElement(inline_sdt_r, _qn(W_NS, "t"))
    inline_sdt_t.text = f"Inline SDT text {MARKERS['sdt_inline']}"

    _write_document_xml(path, root)


def _inject_prior_tracked_changes(path: str) -> None:
    """Tracked-changes already present on load (as opposed to ones
    DocxMap.apply_replacements() writes itself). Fixed author/date so the
    fixture stays byte-deterministic."""
    document_xml = _read_zip_entry(path, "word/document.xml")
    root = ET.fromstring(document_xml)
    body = root.find(_qn(W_NS, "body"))

    para_ins = ET.SubElement(body, _qn(W_NS, "p"))
    ins = ET.SubElement(para_ins, _qn(W_NS, "ins"), {
        _qn(W_NS, "id"): "900", _qn(W_NS, "author"): "PriorAuthor",
        _qn(W_NS, "date"): PRIOR_REVISION_DATE,
    })
    run_ins = ET.SubElement(ins, _qn(W_NS, "r"))
    t_ins = ET.SubElement(run_ins, _qn(W_NS, "t"))
    t_ins.text = f"Pre-existing insertion {MARKERS['prior_insert']}."

    para_del = ET.SubElement(body, _qn(W_NS, "p"))
    delel = ET.SubElement(para_del, _qn(W_NS, "del"), {
        _qn(W_NS, "id"): "901", _qn(W_NS, "author"): "PriorAuthor",
        _qn(W_NS, "date"): PRIOR_REVISION_DATE,
    })
    run_del = ET.SubElement(delel, _qn(W_NS, "r"))
    t_del = ET.SubElement(run_del, _qn(W_NS, "delText"))
    t_del.text = "Pre-existing deletion PRIORDELETEMARK_o15."

    _write_document_xml(path, root)


def _inject_hyperlink(path: str) -> None:
    doc_rels = _read_zip_entry(path, "word/_rels/document.xml.rels")
    doc_rels = _add_relationship(
        doc_rels, "rIdHyperlink",
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
        "https://example.com/redact-me", target_mode="External",
    )
    _patch_zip(path, {"word/_rels/document.xml.rels": doc_rels})

    document_xml = _read_zip_entry(path, "word/document.xml")
    root = ET.fromstring(document_xml)
    body = root.find(_qn(W_NS, "body"))

    para = ET.SubElement(body, _qn(W_NS, "p"))
    hyperlink = ET.SubElement(para, _qn(W_NS, "hyperlink"), {_qn(R_NS, "id"): "rIdHyperlink"})
    run = ET.SubElement(hyperlink, _qn(W_NS, "r"))
    t = ET.SubElement(run, _qn(W_NS, "t"))
    t.text = f"Hyperlink text {MARKERS['hyperlink']}"

    _write_document_xml(path, root)


def _inject_ole_object(path: str) -> None:
    content_types = _read_zip_entry(path, "[Content_Types].xml")
    content_types = _add_default_content_type(
        content_types, "bin", "application/vnd.openxmlformats-officedocument.oleObject",
    )
    doc_rels = _read_zip_entry(path, "word/_rels/document.xml.rels")
    doc_rels = _add_relationship(
        doc_rels, "rIdOle",
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject",
        "embeddings/oleObject1.bin",
    )
    _patch_zip(
        path,
        {"[Content_Types].xml": content_types, "word/_rels/document.xml.rels": doc_rels},
        {"word/embeddings/oleObject1.bin": b"FAKE-OLE-BINARY-PAYLOAD-FOR-GOLDEN-FIXTURE"},
    )

    document_xml = _read_zip_entry(path, "word/document.xml")
    root = ET.fromstring(document_xml)
    body = root.find(_qn(W_NS, "body"))

    para = ET.SubElement(body, _qn(W_NS, "p"))
    run = ET.SubElement(para, _qn(W_NS, "r"))
    obj = ET.SubElement(run, _qn(W_NS, "object"))
    ET.SubElement(obj, _qn(O_NS, "OLEObject"), {
        "Type": "Embed", "ProgID": "Word.Document.12",
        "ShapeID": "_x0000_i1025", "DrawAspect": "Content",
        _qn(R_NS, "id"): "rIdOle", "ObjectID": "_1234567890",
    })

    _write_document_xml(path, root)


def _inject_mail_merge(path: str) -> None:
    document_xml = _read_zip_entry(path, "word/document.xml")
    root = ET.fromstring(document_xml)
    body = root.find(_qn(W_NS, "body"))
    para = ET.SubElement(body, _qn(W_NS, "p"))
    fld = ET.SubElement(para, _qn(W_NS, "fldSimple"))
    fld.set(_qn(W_NS, "instr"), " MERGEFIELD FirstName \\* MERGEFORMAT ")
    run = ET.SubElement(fld, _qn(W_NS, "r"))
    text = ET.SubElement(run, _qn(W_NS, "t"))
    text.text = "FirstName"
    updated_doc = ET.tostring(root, encoding="utf-8", xml_declaration=True)

    settings_xml = _read_zip_entry(path, "word/settings.xml")
    settings_root = ET.fromstring(settings_xml)
    mail_merge = ET.SubElement(settings_root, _qn(W_NS, "mailMerge"))
    ET.SubElement(mail_merge, _qn(W_NS, "dataSource"))
    ET.SubElement(mail_merge, _qn(W_NS, "headerSource"))
    updated_settings = ET.tostring(settings_root, encoding="utf-8", xml_declaration=True)

    _patch_zip(path, {"word/document.xml": updated_doc, "word/settings.xml": updated_settings})


def _write_document_xml(path: str, root: ET.Element) -> None:
    updated_doc = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    _patch_zip(path, {"word/document.xml": updated_doc})


# =========================================================================
# Kitchen sink v2: the P5 story-part surfaces
# =========================================================================
#
# `build_kitchen_sink_v2_docx` is the v1 fixture plus everything
# `probes/story.py`'s P5 probes own -- bookmarks, field codes and caches,
# editing permissions, paragraph ids, original image filenames, paste
# provenance, imported content, SmartArt and proofing marks. It is a
# separate builder, and has its own goldens, deliberately: the v1 fixture
# and its two snapshots are the parity gate for the docx_io package split
# and must not move.

W14_NS = "http://schemas.microsoft.com/office/word/2010/wordml"
W15_NS = "http://schemas.microsoft.com/office/word/2012/wordml"
WP_NS = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
PIC_NS = "http://schemas.openxmlformats.org/drawingml/2006/picture"
WP15_NS = "http://schemas.microsoft.com/office/word/2012/wordprocessingDrawing"
DGM_NS = "http://schemas.openxmlformats.org/drawingml/2006/diagram"
DSP_NS = "http://schemas.microsoft.com/office/drawing/2008/diagram"

#: The identity values the v2 fixture hides in the P5 surfaces. Each is a
#: distinct, greppable literal so a test can assert on exactly one.
V2_VALUES = {
    "permission_editor": "jane.partner@example.com",
    "filename_cache": "C:\\Users\\jane\\Matters\\Acme\\draft.docx",
    "author_cache": "Jane Partner",
    "include_path": "\\\\fileserver\\matters\\acme\\terms.docx",
    "date_cache": "3 March 2024",
    "picture_name": "Screenshot 2025-01-02 at 3.42 PM.png",
    "vml_title": "acme-logo-final-v3.png",
    "smart_tag_text": "Priya Raman",
    "custom_xml_text": "MATTER-2024-0199",
    "sdt_tag": "crm_client_4471",
    "alt_chunk_email": "paralegal@example.com",
    "web_video": "https://video.example/embed/9f2",
    "smartart_name": "Dmitri Volkov",
    "sub_doc_target": "file:///Volumes/matters/acme/sub.docx",
    "referenced_toc": "_Toc900100",
    "unreferenced_toc": "_Toc900200",
    "user_bookmark": "Acme_Matter_2024",
    "para_id": "1A2B3C4D",
    "para_id_parent": "5E6F7A8B",
}


def build_kitchen_sink_v2_docx(path: str) -> None:
    """The v1 fixture plus every P5 story-part surface. Deterministic."""
    build_kitchen_sink_docx(path)
    _inject_goback_and_hlk_bookmarks(path)
    _inject_perm_start(path)
    _inject_identity_fields(path)
    _inject_filename_field_with_cached_path(path)
    _inject_para_ids(path)
    _inject_drawing_names(path)
    _inject_smart_tag_and_custom_xml(path)
    _inject_web_settings_divs(path)
    _inject_alt_chunk(path)
    _inject_web_video(path)
    _inject_smartart(path)
    _inject_sub_doc(path)
    _inject_proof_err_and_last_rendered_page_break(path)
    inject_p6_surfaces(path)
    inject_q7_surfaces(path)


def _body_of(path: str):
    root = ET.fromstring(_read_zip_entry(path, "word/document.xml"))
    return root, root.find(_qn(W_NS, "body"))


def _complex_field(parent, instruction: str, cache: str = "") -> None:
    """A begin/instrText/separate/result/end field, split across two
    instruction runs so the fixture exercises the rejoining parser."""
    begin = ET.SubElement(parent, _qn(W_NS, "r"))
    ET.SubElement(begin, _qn(W_NS, "fldChar"), {_qn(W_NS, "fldCharType"): "begin"})
    midpoint = max(1, len(instruction) // 2)
    for chunk in (instruction[:midpoint], instruction[midpoint:]):
        run = ET.SubElement(parent, _qn(W_NS, "r"))
        instr = ET.SubElement(run, _qn(W_NS, "instrText"))
        instr.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        instr.text = chunk
    separate = ET.SubElement(parent, _qn(W_NS, "r"))
    ET.SubElement(separate, _qn(W_NS, "fldChar"), {_qn(W_NS, "fldCharType"): "separate"})
    if cache:
        run = ET.SubElement(parent, _qn(W_NS, "r"))
        ET.SubElement(run, _qn(W_NS, "t")).text = cache
    end = ET.SubElement(parent, _qn(W_NS, "r"))
    ET.SubElement(end, _qn(W_NS, "fldChar"), {_qn(W_NS, "fldCharType"): "end"})


def _inject_goback_and_hlk_bookmarks(path: str) -> None:
    """Word's own bookmarks, one referenced _Toc and one orphan, plus a
    user-named bookmark that must survive."""
    root, body = _body_of(path)
    para = ET.SubElement(body, _qn(W_NS, "p"))
    for index, name in enumerate((
        "_GoBack", "_Hlk118825511",
        V2_VALUES["referenced_toc"], V2_VALUES["unreferenced_toc"],
        V2_VALUES["user_bookmark"],
    ), start=700):
        ET.SubElement(para, _qn(W_NS, "bookmarkStart"), {
            _qn(W_NS, "id"): str(index), _qn(W_NS, "name"): name,
        })
        ET.SubElement(para, _qn(W_NS, "bookmarkEnd"), {_qn(W_NS, "id"): str(index)})

    # A table-of-contents entry pointing at the first _Toc bookmark, which
    # is what makes it load-bearing and keeps it out of the removal.
    toc_para = ET.SubElement(body, _qn(W_NS, "p"))
    link = ET.SubElement(toc_para, _qn(W_NS, "hyperlink"), {
        _qn(W_NS, "anchor"): V2_VALUES["referenced_toc"],
    })
    run = ET.SubElement(link, _qn(W_NS, "r"))
    ET.SubElement(run, _qn(W_NS, "t")).text = "1. Background"
    _write_document_xml(path, root)


def _inject_perm_start(path: str) -> None:
    root, body = _body_of(path)
    ET.SubElement(body, _qn(W_NS, "permStart"), {
        _qn(W_NS, "id"): "800", _qn(W_NS, "ed"): V2_VALUES["permission_editor"],
    })
    para = ET.SubElement(body, _qn(W_NS, "p"))
    run = ET.SubElement(para, _qn(W_NS, "r"))
    ET.SubElement(run, _qn(W_NS, "t")).text = "Editable by the named reviewer only."
    ET.SubElement(body, _qn(W_NS, "permEnd"), {_qn(W_NS, "id"): "800"})
    _write_document_xml(path, root)


def _inject_identity_fields(path: str) -> None:
    """AUTHOR and USERNAME with caches, an INCLUDETEXT naming a UNC path,
    and a DATE field whose cache is a stale timestamp."""
    root, body = _body_of(path)
    para = ET.SubElement(body, _qn(W_NS, "p"))
    _complex_field(para, " AUTHOR ", V2_VALUES["author_cache"])
    _complex_field(para, " USERNAME ", V2_VALUES["author_cache"])
    _complex_field(
        para, f' INCLUDETEXT "{V2_VALUES["include_path"]}" \\* MERGEFORMAT ', ""
    )

    date_para = ET.SubElement(body, _qn(W_NS, "p"))
    fld = ET.SubElement(date_para, _qn(W_NS, "fldSimple"), {
        _qn(W_NS, "instr"): ' SAVEDATE \\@ "d MMMM yyyy" ',
    })
    run = ET.SubElement(fld, _qn(W_NS, "r"))
    ET.SubElement(run, _qn(W_NS, "t")).text = V2_VALUES["date_cache"]
    _write_document_xml(path, root)


def _inject_filename_field_with_cached_path(path: str) -> None:
    root, body = _body_of(path)
    para = ET.SubElement(body, _qn(W_NS, "p"))
    _complex_field(para, " FILENAME \\p ", V2_VALUES["filename_cache"])
    _write_document_xml(path, root)


def _inject_para_ids(path: str) -> None:
    """Paragraph ids on two paragraphs, and a commentsExtended part whose
    comment joins to them by those ids."""
    root, body = _body_of(path)
    for para_id, text in (
        (V2_VALUES["para_id"], "Paragraph with a stable id."),
        (V2_VALUES["para_id_parent"], "Parent paragraph with a stable id."),
    ):
        para = ET.SubElement(body, _qn(W_NS, "p"), {
            _qn(W14_NS, "paraId"): para_id,
            _qn(W14_NS, "textId"): "77777777",
        })
        run = ET.SubElement(para, _qn(W_NS, "r"))
        ET.SubElement(run, _qn(W_NS, "t")).text = text
    _write_document_xml(path, root)

    comments_extended = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<w15:commentsEx xmlns:w15="' + W15_NS.encode() + b'" xmlns:w="' + W_NS.encode() + b'">'
        b'<w15:commentEx w15:paraId="' + V2_VALUES["para_id"].encode()
        + b'" w15:paraIdParent="' + V2_VALUES["para_id_parent"].encode()
        + b'" w15:done="0"/>'
        b'</w15:commentsEx>'
    )
    content_types = _add_override_content_type(
        _read_zip_entry(path, "[Content_Types].xml"),
        "/word/commentsExtended.xml",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.commentsExtended+xml",
    )
    doc_rels = _add_relationship(
        _read_zip_entry(path, "word/_rels/document.xml.rels"),
        "rIdCommentsExtended",
        "http://schemas.microsoft.com/office/2011/relationships/commentsExtended",
        "commentsExtended.xml",
    )
    _patch_zip(
        path,
        {"[Content_Types].xml": content_types, "word/_rels/document.xml.rels": doc_rels},
        {"word/commentsExtended.xml": comments_extended},
    )


def _inject_drawing_names(path: str) -> None:
    """A drawing whose names are the source filenames, a VML image with an
    o:title, and an externally linked blip (a real External relationship,
    or the package would fail validation with a dangling r:link)."""
    doc_rels = _add_relationship(
        _read_zip_entry(path, "word/_rels/document.xml.rels"),
        "rIdLinkedImage",
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image",
        "file:///Volumes/matters/acme/logo.png", target_mode="External",
    )
    _patch_zip(path, {"word/_rels/document.xml.rels": doc_rels})

    root, body = _body_of(path)
    para = ET.SubElement(body, _qn(W_NS, "p"))
    run = ET.SubElement(para, _qn(W_NS, "r"))
    drawing = ET.SubElement(run, _qn(W_NS, "drawing"))
    inline = ET.SubElement(drawing, _qn(WP_NS, "inline"))
    ET.SubElement(inline, _qn(WP_NS, "docPr"), {
        "id": "10", "name": V2_VALUES["picture_name"], "descr": "screenshot of the portal",
    })
    graphic = ET.SubElement(inline, _qn(A_NS, "graphic"))
    graphic_data = ET.SubElement(graphic, _qn(A_NS, "graphicData"))
    pic = ET.SubElement(graphic_data, _qn(PIC_NS, "pic"))
    nv_pic_pr = ET.SubElement(pic, _qn(PIC_NS, "nvPicPr"))
    ET.SubElement(nv_pic_pr, _qn(PIC_NS, "cNvPr"), {
        "id": "11", "name": V2_VALUES["picture_name"],
    })
    blip_fill = ET.SubElement(pic, _qn(PIC_NS, "blipFill"))
    ET.SubElement(blip_fill, _qn(A_NS, "blip"), {_qn(R_NS, "link"): "rIdLinkedImage"})

    vml_para = ET.SubElement(body, _qn(W_NS, "p"))
    vml_run = ET.SubElement(vml_para, _qn(W_NS, "r"))
    pict = ET.SubElement(vml_run, _qn(W_NS, "pict"))
    shape = ET.SubElement(pict, _qn(V_NS, "shape"))
    ET.SubElement(shape, _qn(V_NS, "imagedata"), {_qn(O_NS, "title"): V2_VALUES["vml_title"]})
    _write_document_xml(path, root)


def _inject_smart_tag_and_custom_xml(path: str) -> None:
    root, body = _body_of(path)
    para = ET.SubElement(body, _qn(W_NS, "p"))
    smart_tag = ET.SubElement(para, _qn(W_NS, "smartTag"), {
        _qn(W_NS, "uri"): "urn:schemas-microsoft-com:office:smarttags",
        _qn(W_NS, "element"): "PersonName",
    })
    run = ET.SubElement(smart_tag, _qn(W_NS, "r"))
    ET.SubElement(run, _qn(W_NS, "t")).text = V2_VALUES["smart_tag_text"]

    custom_para = ET.SubElement(body, _qn(W_NS, "p"))
    custom = ET.SubElement(custom_para, _qn(W_NS, "customXml"), {
        _qn(W_NS, "uri"): "urn:acme:matter", _qn(W_NS, "element"): "MatterNumber",
    })
    custom_run = ET.SubElement(custom, _qn(W_NS, "r"))
    ET.SubElement(custom_run, _qn(W_NS, "t")).text = V2_VALUES["custom_xml_text"]

    sdt = ET.SubElement(body, _qn(W_NS, "sdt"))
    sdt_pr = ET.SubElement(sdt, _qn(W_NS, "sdtPr"))
    ET.SubElement(sdt_pr, _qn(W_NS, "alias"), {_qn(W_NS, "val"): "Client name"})
    ET.SubElement(sdt_pr, _qn(W_NS, "tag"), {_qn(W_NS, "val"): V2_VALUES["sdt_tag"]})
    ET.SubElement(sdt_pr, _qn(W_NS, "id"), {_qn(W_NS, "val"): "441122"})
    sdt_content = ET.SubElement(sdt, _qn(W_NS, "sdtContent"))
    sdt_para = ET.SubElement(sdt_content, _qn(W_NS, "p"))
    sdt_run = ET.SubElement(sdt_para, _qn(W_NS, "r"))
    ET.SubElement(sdt_run, _qn(W_NS, "t")).text = "Acme Holdings"
    _write_document_xml(path, root)


def _inject_web_settings_divs(path: str) -> None:
    """The HTML div tree Word writes into webSettings.xml after a web paste."""
    web_settings = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<w:webSettings xmlns:w="' + W_NS.encode() + b'">'
        b'<w:divs><w:div w:id="1959232004"><w:marLeft w:val="0"/>'
        b'<w:divBdr><w:top w:val="none" w:sz="0" w:space="0" w:color="auto"/></w:divBdr>'
        b'</w:div></w:divs></w:webSettings>'
    )
    content_types = _add_override_content_type(
        _read_zip_entry(path, "[Content_Types].xml"),
        "/word/webSettings.xml",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.webSettings+xml",
    )
    doc_rels = _add_relationship(
        _read_zip_entry(path, "word/_rels/document.xml.rels"),
        "rIdWebSettings",
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/webSettings",
        "webSettings.xml",
    )
    _patch_zip(
        path,
        {"[Content_Types].xml": content_types, "word/_rels/document.xml.rels": doc_rels},
        {"word/webSettings.xml": web_settings},
    )


def _inject_alt_chunk(path: str) -> None:
    """An MHT chunk carrying a mail header the redaction never scans."""
    afchunk = (
        b"MIME-Version: 1.0\r\n"
        b"From: " + V2_VALUES["alt_chunk_email"].encode() + b"\r\n"
        b"Subject: Acme terms, imported\r\n\r\n"
        b"<html><body><p>Imported paragraph from the paralegal's email.</p>"
        b"</body></html>"
    )
    content_types = _add_override_content_type(
        _read_zip_entry(path, "[Content_Types].xml"),
        "/word/afchunk.mht", "message/rfc822",
    )
    doc_rels = _add_relationship(
        _read_zip_entry(path, "word/_rels/document.xml.rels"),
        "rIdAltChunk",
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/aFChunk",
        "afchunk.mht",
    )
    _patch_zip(
        path,
        {"[Content_Types].xml": content_types, "word/_rels/document.xml.rels": doc_rels},
        {"word/afchunk.mht": afchunk},
    )

    root, body = _body_of(path)
    ET.SubElement(body, _qn(W_NS, "altChunk"), {_qn(R_NS, "id"): "rIdAltChunk"})
    _write_document_xml(path, root)


def _inject_web_video(path: str) -> None:
    root, body = _body_of(path)
    para = ET.SubElement(body, _qn(W_NS, "p"))
    run = ET.SubElement(para, _qn(W_NS, "r"))
    drawing = ET.SubElement(run, _qn(W_NS, "drawing"))
    inline = ET.SubElement(drawing, _qn(WP_NS, "inline"))
    ET.SubElement(inline, _qn(WP15_NS, "webVideoPr"), {
        "embeddedHtml": f'<iframe src="{V2_VALUES["web_video"]}"></iframe>',
        "h": "225", "w": "400",
    })
    _write_document_xml(path, root)


def _inject_smartart(path: str) -> None:
    """A diagram data part whose text the redaction pipeline never scans."""
    data = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<dgm:dataModel xmlns:dgm="' + DGM_NS.encode() + b'" xmlns:a="' + A_NS.encode() + b'">'
        b'<dgm:ptLst><dgm:pt modelId="{0001}"><dgm:t><a:p><a:r><a:t>'
        + V2_VALUES["smartart_name"].encode()
        + b'</a:t></a:r></a:p></dgm:t></dgm:pt></dgm:ptLst></dgm:dataModel>'
    )
    content_types = _add_override_content_type(
        _read_zip_entry(path, "[Content_Types].xml"),
        "/word/diagrams/data1.xml",
        "application/vnd.openxmlformats-officedocument.drawingml.diagramData+xml",
    )
    doc_rels = _add_relationship(
        _read_zip_entry(path, "word/_rels/document.xml.rels"),
        "rIdDiagramData",
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/diagramData",
        "diagrams/data1.xml",
    )
    _patch_zip(
        path,
        {"[Content_Types].xml": content_types, "word/_rels/document.xml.rels": doc_rels},
        {"word/diagrams/data1.xml": data},
    )


def _minimal_docx_bytes(text: str) -> bytes:
    """A tiny, byte-deterministic DOCX: fixed core dates and fixed ZIP
    entry timestamps, so the fixture that embeds it stays deterministic."""
    buf = io.BytesIO()
    inner = Document()
    inner.core_properties.created = FIXED_DATE
    inner.core_properties.modified = FIXED_DATE
    # python-docx stamps itself as the author; "docx" would then be a
    # person token the residual scan hunts for in every field code.
    inner.core_properties.author = ""
    inner.core_properties.last_modified_by = ""
    inner.add_paragraph(text)
    inner.save(buf)
    out = io.BytesIO()
    with zipfile.ZipFile(buf) as zin, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for name in sorted(zin.namelist()):
            zout.writestr(zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0)), zin.read(name))
    return out.getvalue()


def _inject_sub_doc(path: str) -> None:
    """Two ``w:subDoc`` master-document links: one External (a path on a
    file server, the usual case) and one to a part inside the package that
    nothing else references, so ``clean_sub_documents`` has both a
    relationship and a part to remove (coverage gap A)."""
    sub_doc_type = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/subDocument"
    doc_rels = _add_relationship(
        _read_zip_entry(path, "word/_rels/document.xml.rels"),
        "rIdSubDoc", sub_doc_type,
        V2_VALUES["sub_doc_target"], target_mode="External",
    )
    doc_rels = _add_relationship(doc_rels, "rIdSubDocInternal", sub_doc_type, "subdoc1.docx")
    content_types = _add_override_content_type(
        _read_zip_entry(path, "[Content_Types].xml"),
        "/word/subdoc1.docx",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    _patch_zip(
        path,
        {"word/_rels/document.xml.rels": doc_rels, "[Content_Types].xml": content_types},
        {"word/subdoc1.docx": _minimal_docx_bytes("Sub-document chapter text.")},
    )

    root, body = _body_of(path)
    para = ET.SubElement(body, _qn(W_NS, "p"))
    ET.SubElement(para, _qn(W_NS, "subDoc"), {_qn(R_NS, "id"): "rIdSubDoc"})
    para = ET.SubElement(body, _qn(W_NS, "p"))
    ET.SubElement(para, _qn(W_NS, "subDoc"), {_qn(R_NS, "id"): "rIdSubDocInternal"})
    _write_document_xml(path, root)


def _inject_proof_err_and_last_rendered_page_break(path: str) -> None:
    root, body = _body_of(path)
    para = ET.SubElement(body, _qn(W_NS, "p"))
    ET.SubElement(para, _qn(W_NS, "proofErr"), {_qn(W_NS, "type"): "spellStart"})
    run = ET.SubElement(para, _qn(W_NS, "r"))
    ET.SubElement(run, _qn(W_NS, "t")).text = "Kowalczyk"
    ET.SubElement(para, _qn(W_NS, "proofErr"), {_qn(W_NS, "type"): "spellEnd"})
    break_run = ET.SubElement(para, _qn(W_NS, "r"))
    ET.SubElement(break_run, _qn(W_NS, "lastRenderedPageBreak"))
    _write_document_xml(path, root)


# =========================================================================
# P6: package-part surfaces
# =========================================================================

W15_NS = "http://schemas.microsoft.com/office/word/2012/wordml"
W16CEX_NS = "http://schemas.microsoft.com/office/word/2018/wordml/cex"
THM15_NS = "http://schemas.microsoft.com/office/thememl/2012/main"
C_NS = "http://schemas.openxmlformats.org/drawingml/2006/chart"
CX_NS = "http://schemas.microsoft.com/office/drawing/2014/chartex"

#: Coverage gap D: every text-bearing chartEx shape, one value each, so a
#: test can name the one it is looking at.
V2_D_VALUES = {
    "chartex_level_name": "Office (Acme LLP)",
    "chartex_value_level_name": "Headcount",
    "chartex_title": "Headcount by office, prepared by Priya Raman",
    "chartex_series_name": "Acme LLP staff",
    "chartex_data_label": "Dana Reviewer's team",
    "chartex_axis_title": "Acme office",
    "chartex_print_header": "Confidential - Acme LLP - P. Raman",
    "chartex_series_id": "{4B2E7C10-9D3F-4A61-B5E2-1C0D7A8F9E33}",
}
WE_NS = "http://schemas.microsoft.com/office/webextensions/webextension/2010/11"
CUSTOM_PROPS_NS = "http://schemas.openxmlformats.org/officeDocument/2006/custom-properties"
VT_NS = "http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"
DCTERMS_NS = "http://purl.org/dc/terms/"
DC_NS = "http://purl.org/dc/elements/1.1/"
CP_NS = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"

#: Every identity, path and correlation id the P6 injectors hide, one
#: distinct greppable literal each so a test can assert on exactly one.
V2_P6_VALUES = {
    "label_site_id": "9f1c2a44-0b7e-4d33-8a1e-5c6d7e8f9a0b",
    "label_name": "Highly Confidential \\ Legal",
    "label_set_date": "2025-04-02T09:15:00Z",
    "sharepoint_doc_id": "ACME-2025-000441",
    "content_type_id": "0x0101004F2A9C1B55E3",
    "dc_rights": "Copyright Acme LLP - privileged and confidential",
    "dc_publisher": "Acme LLP Records Management",
    "dc_source": "\\\\dms01\\matters\\acme\\2025\\draft.docx",
    "person_author": "Dana Reviewer",
    "person_user_id": "S-1-5-21-9988-7766-5544-3322",
    "comment_date_utc": "2025-04-03T14:22:31Z",
    "doc_part_guid": "{4A1F2E3D-55C6-4B7A-9E10-2233445566AA}",
    "chart_formula": "'Acme pipeline Q3'!$B$2:$B$4",
    "chartex_formula": "'Acme headcount'!$C$1:$C$9",
    "theme_name": "Acme House Theme 2024",
    "theme_family_id": "{62F939B6-93AF-4DB8-9C6B-D6C7DFDC589F}",
    "theme_family_name": "Acme Office Theme",
    "numbering_nsid": "0A1B2C3D",
    "numbering_tmpl": "FFEEDDCC",
    "unreferenced_style": "AcmeMatterHeading",
    "unreferenced_font": "Acme Sans Pro",
    "web_extension_store_id": "wa200004567",
    "web_extension_property": "matterId=ACME-2025-000441",
    "attached_template": "\\\\dms01\\templates\\AcmeLetter.dotx",
    "protection_hash": "8Fq2yZq5v0Y9r1U3sX7w==",
    "w15_doc_id": "{1122AABB-3344-CCDD-5566-EEFF77889900}",
    "ds_item_id": "{AABBCCDD-1122-3344-5566-778899AABBCC}",
}


def inject_p6_surfaces(path: str) -> None:
    """Every P6 package-part surface, in one call."""
    _inject_extended_core_properties(path)
    _inject_typed_custom_properties(path)
    _inject_label_info(path)
    _inject_editor_state_and_protection(path)
    _inject_style_and_font_fingerprints(path)
    _inject_theme_identity(path)
    _inject_numbering_ids(path)
    _inject_people_and_comments_extensible(path)
    _inject_glossary_doc_part(path)
    _inject_charts(path)
    _inject_web_extension(path)


def _inject_extended_core_properties(path: str) -> None:
    core = ET.fromstring(_read_zip_entry(path, "docProps/core.xml"))
    for tag, ns, value in (
        ("rights", DC_NS, V2_P6_VALUES["dc_rights"]),
        ("publisher", DC_NS, V2_P6_VALUES["dc_publisher"]),
        ("source", DC_NS, V2_P6_VALUES["dc_source"]),
        ("type", DC_NS, "Correspondence"),
        ("issued", DCTERMS_NS, "2025-04-01T00:00:00Z"),
        ("contentType", CP_NS, "Acme Legal Memo"),
    ):
        ET.SubElement(core, _qn(ns, tag)).text = value
    _patch_zip(path, {"docProps/core.xml": ET.tostring(core, encoding="utf-8",
                                                       xml_declaration=True)})


def _custom_property(root, pid: int, name: str, value: str) -> None:
    prop = ET.SubElement(root, _qn(CUSTOM_PROPS_NS, "property"), {
        "fmtid": "{D5CDD505-2E9C-101B-9397-08002B2CF9AE}",
        "pid": str(pid),
        "name": name,
    })
    ET.SubElement(prop, _qn(VT_NS, "lpwstr")).text = value


def _inject_typed_custom_properties(path: str) -> None:
    """MSIP label properties, a SharePoint document id and a content type."""
    guid = V2_P6_VALUES["label_site_id"].upper()
    root = ET.Element(_qn(CUSTOM_PROPS_NS, "Properties"))
    entries = [
        (f"MSIP_Label_{guid}_Name", V2_P6_VALUES["label_name"]),
        (f"MSIP_Label_{guid}_SiteId", V2_P6_VALUES["label_site_id"]),
        (f"MSIP_Label_{guid}_SetDate", V2_P6_VALUES["label_set_date"]),
        (f"MSIP_Label_{guid}_Enabled", "true"),
        ("_dlc_DocId", V2_P6_VALUES["sharepoint_doc_id"]),
        ("ContentTypeId", V2_P6_VALUES["content_type_id"]),
        ("Matter Partner", "Priya Raman"),
    ]
    for index, (name, value) in enumerate(entries, start=2):
        _custom_property(root, index, name, value)
    content_types = _add_override_content_type(
        _read_zip_entry(path, "[Content_Types].xml"),
        "/docProps/custom.xml",
        "application/vnd.openxmlformats-officedocument.custom-properties+xml",
    )
    root_rels = _add_relationship(
        _read_zip_entry(path, "_rels/.rels"),
        "rIdCustomProps",
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/custom-properties",
        "docProps/custom.xml",
    )
    _patch_zip(
        path,
        {"[Content_Types].xml": content_types, "_rels/.rels": root_rels},
        {"docProps/custom.xml": ET.tostring(root, encoding="utf-8", xml_declaration=True)},
    )


def _inject_label_info(path: str) -> None:
    """The MIP label part itself, under docMetadata/."""
    label_info = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<clbl:labelList xmlns:clbl="http://schemas.microsoft.com/office/2020/mipLabelMetadata">'
        b'<clbl:label id="' + V2_P6_VALUES["label_site_id"].encode() + b'" '
        b'enabled="1" method="Standard" '
        b'siteId="' + V2_P6_VALUES["label_site_id"].encode() + b'" '
        b'setDate="' + V2_P6_VALUES["label_set_date"].encode() + b'" '
        b'contentBits="2"/></clbl:labelList>'
    )
    content_types = _add_override_content_type(
        _read_zip_entry(path, "[Content_Types].xml"),
        "/docMetadata/LabelInfo.xml",
        "application/vnd.ms-office.classificationlabels+xml",
    )
    root_rels = _add_relationship(
        _read_zip_entry(path, "_rels/.rels"),
        "rIdLabelInfo",
        "http://schemas.microsoft.com/office/2020/02/relationships/classificationlabels",
        "docMetadata/LabelInfo.xml",
    )
    _patch_zip(
        path,
        {"[Content_Types].xml": content_types, "_rels/.rels": root_rels},
        {"docMetadata/LabelInfo.xml": label_info},
    )


def _inject_editor_state_and_protection(path: str) -> None:
    settings = ET.fromstring(_read_zip_entry(path, "word/settings.xml"))
    ET.SubElement(settings, _qn(W_NS, "view"), {_qn(W_NS, "val"): "print"})
    ET.SubElement(settings, _qn(W_NS, "zoom"), {_qn(W_NS, "percent"): "140"})
    ET.SubElement(settings, _qn(W_NS, "revisionView"), {_qn(W_NS, "markup"): "1"})
    ET.SubElement(settings, _qn(W_NS, "activeWritingStyle"), {
        _qn(W_NS, "lang"): "en-GB", _qn(W_NS, "vendorID"): "64",
        _qn(W_NS, "dllVersion"): "6", _qn(W_NS, "nlCheck"): "1",
    })
    ET.SubElement(settings, _qn(W_NS, "decimalSymbol"), {_qn(W_NS, "val"): "."})
    ET.SubElement(settings, _qn(W_NS, "listSeparator"), {_qn(W_NS, "val"): ","})
    ET.SubElement(settings, _qn(W_NS, "trackRevisions"))
    ET.SubElement(settings, _qn(W_NS, "documentType"), {_qn(W_NS, "val"): "notSpecified"})
    shape_defaults = ET.SubElement(settings, _qn(W_NS, "shapeDefaults"))
    ET.SubElement(shape_defaults, _qn(O_NS, "idmap"), {"data": "1"})
    ET.SubElement(settings, _qn(W_NS, "attachedTemplate"), {
        _qn(R_NS, "id"): "rIdAttachedTemplate",
    })
    ET.SubElement(settings, _qn(W_NS, "documentProtection"), {
        _qn(W_NS, "edit"): "readOnly", _qn(W_NS, "enforcement"): "1",
        _qn(W_NS, "cryptProviderType"): "rsaAES",
        _qn(W_NS, "hash"): V2_P6_VALUES["protection_hash"],
        _qn(W_NS, "salt"): "cX9k1mB2n3V4b5N6m7Q8==",
    })
    ET.SubElement(settings, _qn(W15_NS, "docId"), {
        _qn(W15_NS, "val"): V2_P6_VALUES["w15_doc_id"],
    })
    settings_rels = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<Relationships xmlns="' + REL_NS.encode() + b'">'
        b'<Relationship Id="rIdAttachedTemplate" '
        b'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/attachedTemplate" '
        b'Target="' + V2_P6_VALUES["attached_template"].encode() + b'" '
        b'TargetMode="External"/></Relationships>'
    )
    _patch_zip(
        path,
        {"word/settings.xml": ET.tostring(settings, encoding="utf-8", xml_declaration=True)},
        {"word/_rels/settings.xml.rels": settings_rels},
    )


def _inject_style_and_font_fingerprints(path: str) -> None:
    styles = ET.fromstring(_read_zip_entry(path, "word/styles.xml"))
    latent = ET.SubElement(styles, _qn(W_NS, "latentStyles"), {
        _qn(W_NS, "count"): "376", _qn(W_NS, "defLockedState"): "0",
    })
    for name in ("Normal", "heading 1", "Body Text"):
        ET.SubElement(latent, _qn(W_NS, "lsdException"), {_qn(W_NS, "name"): name})
    orphan = ET.SubElement(styles, _qn(W_NS, "style"), {
        _qn(W_NS, "type"): "paragraph",
        _qn(W_NS, "customStyle"): "1",
        _qn(W_NS, "styleId"): V2_P6_VALUES["unreferenced_style"],
        _qn(W_NS, "rsid"): "00A1B2C3",
    })
    ET.SubElement(orphan, _qn(W_NS, "name"), {_qn(W_NS, "val"): "Acme Matter Heading"})
    ET.SubElement(orphan, _qn(W_NS, "personalCompose"))

    fonts = ET.fromstring(_read_zip_entry(path, "word/fontTable.xml"))
    for font in fonts.findall(_qn(W_NS, "font")):
        ET.SubElement(font, _qn(W_NS, "panose1"), {_qn(W_NS, "val"): "020B0604020202020204"})
        ET.SubElement(font, _qn(W_NS, "sig"), {
            _qn(W_NS, "usb0"): "E0002AFF", _qn(W_NS, "csb0"): "000001FF",
        })
        break
    orphan_font = ET.SubElement(fonts, _qn(W_NS, "font"), {
        _qn(W_NS, "name"): V2_P6_VALUES["unreferenced_font"],
    })
    ET.SubElement(orphan_font, _qn(W_NS, "panose1"), {_qn(W_NS, "val"): "02000503000000020004"})
    ET.SubElement(orphan_font, _qn(W_NS, "sig"), {_qn(W_NS, "usb0"): "A00002EF"})

    _patch_zip(path, {
        "word/styles.xml": ET.tostring(styles, encoding="utf-8", xml_declaration=True),
        "word/fontTable.xml": ET.tostring(fonts, encoding="utf-8", xml_declaration=True),
    })


def _inject_theme_identity(path: str) -> None:
    theme = ET.fromstring(_read_zip_entry(path, "word/theme/theme1.xml"))
    theme.set("name", V2_P6_VALUES["theme_name"])
    for local in ("clrScheme", "fontScheme", "fmtScheme"):
        for element in theme.iter(_qn(A_NS, local)):
            element.set("name", "Acme")
    ext_list = ET.SubElement(theme, _qn(A_NS, "extLst"))
    ext = ET.SubElement(ext_list, _qn(A_NS, "ext"), {"uri": "{05A4C25C-085E-4340-85A3-A5531E510DB2}"})
    ET.SubElement(ext, _qn(THM15_NS, "themeFamily"), {
        "name": V2_P6_VALUES["theme_family_name"],
        "id": V2_P6_VALUES["theme_family_id"],
        "vid": "{4A3C46E8-61CC-4603-A589-7422A47A8E4A}",
    })
    _patch_zip(path, {"word/theme/theme1.xml": ET.tostring(theme, encoding="utf-8",
                                                           xml_declaration=True)})


def _inject_numbering_ids(path: str) -> None:
    numbering = ET.fromstring(_read_zip_entry(path, "word/numbering.xml"))
    abstract = ET.SubElement(numbering, _qn(W_NS, "abstractNum"), {
        _qn(W_NS, "abstractNumId"): "901",
    })
    ET.SubElement(abstract, _qn(W_NS, "nsid"), {_qn(W_NS, "val"): V2_P6_VALUES["numbering_nsid"]})
    ET.SubElement(abstract, _qn(W_NS, "tmpl"), {_qn(W_NS, "val"): V2_P6_VALUES["numbering_tmpl"]})
    ET.SubElement(abstract, _qn(W_NS, "name"), {_qn(W_NS, "val"): "Acme schedule list"})
    ET.SubElement(numbering, _qn(W_NS, "numIdMacAtCleanup"), {_qn(W_NS, "val"): "9"})
    _patch_zip(path, {"word/numbering.xml": ET.tostring(numbering, encoding="utf-8",
                                                        xml_declaration=True)})


def _inject_people_and_comments_extensible(path: str) -> None:
    people = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<w15:people xmlns:w15="' + W15_NS.encode() + b'">'
        b'<w15:person w15:author="' + V2_P6_VALUES["person_author"].encode() + b'">'
        b'<w15:presenceInfo w15:providerId="AD" '
        b'w15:userId="' + V2_P6_VALUES["person_user_id"].encode() + b'"/>'
        b'</w15:person></w15:people>'
    )
    extensible = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<w16cex:commentsExtensible xmlns:w16cex="' + W16CEX_NS.encode() + b'">'
        b'<w16cex:commentExtensible w16cex:durableId="7F3C91AA" '
        b'w16cex:dateUtc="' + V2_P6_VALUES["comment_date_utc"].encode() + b'"/>'
        b'</w16cex:commentsExtensible>'
    )
    content_types = _read_zip_entry(path, "[Content_Types].xml")
    content_types = _add_override_content_type(
        content_types, "/word/people.xml",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.people+xml",
    )
    content_types = _add_override_content_type(
        content_types, "/word/commentsExtensible.xml",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.commentsExtensible+xml",
    )
    doc_rels = _read_zip_entry(path, "word/_rels/document.xml.rels")
    doc_rels = _add_relationship(
        doc_rels, "rIdPeople",
        "http://schemas.microsoft.com/office/2011/relationships/people", "people.xml",
    )
    doc_rels = _add_relationship(
        doc_rels, "rIdCommentsExtensible",
        "http://schemas.microsoft.com/office/2018/08/relationships/commentsExtensible",
        "commentsExtensible.xml",
    )
    _patch_zip(
        path,
        {"[Content_Types].xml": content_types, "word/_rels/document.xml.rels": doc_rels},
        {"word/people.xml": people, "word/commentsExtensible.xml": extensible},
    )


def _inject_glossary_doc_part(path: str) -> None:
    """A glossary document whose building block carries a GUID and a
    description, plus its own settings part."""
    glossary = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<w:glossaryDocument xmlns:w="' + W_NS.encode() + b'"><w:docParts><w:docPart>'
        b'<w:docPartPr><w:name w:val="Acme signature block"/>'
        b'<w:description w:val="Drafted by Priya Raman, Acme LLP"/>'
        b'<w:guid w:val="' + V2_P6_VALUES["doc_part_guid"].encode() + b'"/>'
        b'</w:docPartPr><w:docPartBody><w:p><w:r><w:t>Acme LLP</w:t></w:r></w:p>'
        b'</w:docPartBody></w:docPart></w:docParts></w:glossaryDocument>'
    )
    glossary_settings = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<w:settings xmlns:w="' + W_NS.encode() + b'">'
        b'<w:view w:val="web"/><w:zoom w:percent="90"/></w:settings>'
    )
    content_types = _read_zip_entry(path, "[Content_Types].xml")
    content_types = _add_override_content_type(
        content_types, "/word/glossary/document.xml",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document.glossary+xml",
    )
    content_types = _add_override_content_type(
        content_types, "/word/glossary/settings.xml",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml",
    )
    doc_rels = _add_relationship(
        _read_zip_entry(path, "word/_rels/document.xml.rels"),
        "rIdGlossary",
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/glossaryDocument",
        "glossary/document.xml",
    )
    glossary_rels = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<Relationships xmlns="' + REL_NS.encode() + b'">'
        b'<Relationship Id="rIdGlossarySettings" '
        b'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings" '
        b'Target="settings.xml"/></Relationships>'
    )
    _patch_zip(
        path,
        {"[Content_Types].xml": content_types, "word/_rels/document.xml.rels": doc_rels},
        {
            "word/glossary/document.xml": glossary,
            "word/glossary/settings.xml": glossary_settings,
            "word/glossary/_rels/document.xml.rels": glossary_rels,
        },
    )


def _inject_charts(path: str) -> None:
    """A classic chart with a string cache, a numeric cache, a source
    formula and an external workbook link -- plus a chartEx part, which is
    content and must survive the Microsoft-extension strip."""
    chart = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<c:chartSpace xmlns:c="' + C_NS.encode() + b'" xmlns:r="' + R_NS.encode() + b'">'
        b'<c:chart><c:title><c:tx><c:rich><a:p xmlns:a="' + A_NS.encode() + b'">'
        b'<a:r><a:t>Acme pipeline by partner</a:t></a:r></a:p></c:rich></c:tx></c:title>'
        b'<c:plotArea><c:barChart><c:ser>'
        b'<c:tx><c:strRef><c:f>' + V2_P6_VALUES["chart_formula"].encode() + b'</c:f>'
        b'<c:strCache><c:ptCount val="1"/><c:pt idx="0"><c:v>Priya Raman</c:v></c:pt>'
        b'</c:strCache></c:strRef></c:tx>'
        b'<c:cat><c:strRef><c:f>\'Acme pipeline Q3\'!$A$2:$A$4</c:f>'
        b'<c:strCache><c:ptCount val="2"/>'
        b'<c:pt idx="0"><c:v>Acme Holdings</c:v></c:pt>'
        b'<c:pt idx="1"><c:v>Beta Corp</c:v></c:pt></c:strCache></c:strRef></c:cat>'
        b'<c:val><c:numRef><c:f>\'Acme pipeline Q3\'!$B$2:$B$4</c:f>'
        b'<c:numCache><c:formatCode>General</c:formatCode><c:ptCount val="2"/>'
        b'<c:pt idx="0"><c:v>1250000</c:v></c:pt>'
        b'<c:pt idx="1"><c:v>870000</c:v></c:pt></c:numCache></c:numRef></c:val>'
        b'</c:ser></c:barChart></c:plotArea></c:chart>'
        b'<c:externalData r:id="rIdChartData"><c:autoUpdate val="0"/></c:externalData>'
        b'</c:chartSpace>'
    )
    chart_ex = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<cx:chartSpace xmlns:cx="' + CX_NS.encode() + b'" xmlns:a="' + A_NS.encode() + b'">'
        b'<cx:chartData>'
        b'<cx:data cx:id="0"><cx:strDim cx:type="cat"><cx:f>'
        + V2_P6_VALUES["chartex_formula"].encode() +
        b'</cx:f><cx:lvl cx:ptCount="2" cx:name="' + V2_D_VALUES["chartex_level_name"].encode() + b'">'
        b'<cx:pt cx:idx="0">London</cx:pt><cx:pt cx:idx="1">New York</cx:pt>'
        b'</cx:lvl></cx:strDim>'
        b'<cx:numDim cx:type="val"><cx:lvl cx:ptCount="2" cx:name="' + V2_D_VALUES["chartex_value_level_name"].encode() + b'">'
        b'<cx:pt cx:idx="0">41</cx:pt><cx:pt cx:idx="1">17</cx:pt></cx:lvl></cx:numDim>'
        b'</cx:data></cx:chartData>'
        b'<cx:chart>'
        b'<cx:title><cx:tx><cx:txData><cx:v>' + V2_D_VALUES["chartex_title"].encode() + b'</cx:v></cx:txData></cx:tx>'
        b'<cx:txPr><a:bodyPr/><a:p><a:pPr><a:defRPr sz="1400"/></a:pPr></a:p></cx:txPr></cx:title>'
        b'<cx:plotArea><cx:plotAreaRegion>'
        b'<cx:series layoutId="waterfall" uniqueId="' + V2_D_VALUES["chartex_series_id"].encode() + b'">'
        b'<cx:tx><cx:txData><cx:v>' + V2_D_VALUES["chartex_series_name"].encode() + b'</cx:v></cx:txData></cx:tx>'
        b'<cx:dataLabels pos="outEnd"><cx:numFmt formatCode="#,##0" sourceLinked="0"/>'
        b'<cx:dataLabel idx="0"><cx:tx><cx:rich><a:bodyPr/><a:p><a:r><a:t>'
        + V2_D_VALUES["chartex_data_label"].encode() + b'</a:t></a:r></a:p></cx:rich></cx:tx></cx:dataLabel>'
        b'</cx:dataLabels><cx:dataId val="0"/></cx:series>'
        b'</cx:plotAreaRegion>'
        b'<cx:axis id="0"><cx:catScaling gapWidth="0.5"/>'
        b'<cx:title><cx:tx><cx:txData><cx:v>' + V2_D_VALUES["chartex_axis_title"].encode() + b'</cx:v></cx:txData></cx:tx></cx:title>'
        b'</cx:axis></cx:plotArea>'
        b'<cx:legend pos="t" align="ctr"/>'
        b'</cx:chart>'
        b'<cx:printSettings><cx:headerFooter><cx:oddHeader>' + V2_D_VALUES["chartex_print_header"].encode() + b'</cx:oddHeader></cx:headerFooter></cx:printSettings>'
        b'</cx:chartSpace>'
    )
    chart_rels = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<Relationships xmlns="' + REL_NS.encode() + b'">'
        b'<Relationship Id="rIdChartData" '
        b'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/package" '
        b'Target="../embeddings/chartWorkbook.xlsx"/></Relationships>'
    )
    content_types = _read_zip_entry(path, "[Content_Types].xml")
    content_types = _add_override_content_type(
        content_types, "/word/charts/chart1.xml",
        "application/vnd.openxmlformats-officedocument.drawingml.chart+xml",
    )
    content_types = _add_override_content_type(
        content_types, "/word/charts/chartEx1.xml",
        "application/vnd.ms-office.chartex+xml",
    )
    content_types = _add_default_content_type(
        content_types, "xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    doc_rels = _read_zip_entry(path, "word/_rels/document.xml.rels")
    doc_rels = _add_relationship(
        doc_rels, "rIdChart",
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/chart",
        "charts/chart1.xml",
    )
    doc_rels = _add_relationship(
        doc_rels, "rIdChartEx",
        "http://schemas.microsoft.com/office/2014/relationships/chartEx",
        "charts/chartEx1.xml",
    )
    _patch_zip(
        path,
        {"[Content_Types].xml": content_types, "word/_rels/document.xml.rels": doc_rels},
        {
            "word/charts/chart1.xml": chart,
            "word/charts/chartEx1.xml": chart_ex,
            "word/charts/_rels/chart1.xml.rels": chart_rels,
            "word/embeddings/chartWorkbook.xlsx": _minimal_xlsx_bytes(),
        },
    )


def _minimal_xlsx_bytes() -> bytes:
    """A valid, minimal OPC package standing in for a chart's cached workbook.

    Valid rather than a stub so the package validator's nested-package
    recursion has nothing to complain about: the point of the fixture is
    the chart's link to it, not the workbook's own contents.
    """
    import io
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zout:
        for name, data in (
            ("[Content_Types].xml",
             b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             b'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
             b'<Default Extension="rels" '
             b'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
             b'<Default Extension="xml" ContentType="application/xml"/>'
             b'<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxml'
             b'formats-officedocument.spreadsheetml.sheet.main+xml"/></Types>'),
            ("_rels/.rels",
             b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
             b'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument'
             b'/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>'),
            ("xl/workbook.xml",
             b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             b'<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
             b'<sheets><sheet name="Acme pipeline Q3" sheetId="1"/></sheets></workbook>'),
        ):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            zout.writestr(info, data)
    return buffer.getvalue()


def _inject_web_extension(path: str) -> None:
    web_extension = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<we:webextension xmlns:we="' + WE_NS.encode() + b'" id="{7B1A}">'
        b'<we:reference id="' + V2_P6_VALUES["web_extension_store_id"].encode() + b'" '
        b'version="1.4.0.0" store="en-GB" storeType="OMEX"/>'
        b'<we:properties><we:property name="matterId" '
        b'value="' + V2_P6_VALUES["sharepoint_doc_id"].encode() + b'"/></we:properties>'
        b'<we:bindings/><we:snapshot xmlns:r="' + R_NS.encode() + b'"/>'
        b'</we:webextension>'
    )
    taskpanes = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<wetp:taskpanes xmlns:wetp="http://schemas.microsoft.com/office/webextensions/taskpanes/2010/11">'
        b'<wetp:taskpane dockstate="right" visibility="1" width="350" row="4">'
        b'<wetp:webextensionref xmlns:r="' + R_NS.encode() + b'" r:id="rIdWebExt"/>'
        b'</wetp:taskpane></wetp:taskpanes>'
    )
    content_types = _read_zip_entry(path, "[Content_Types].xml")
    content_types = _add_override_content_type(
        content_types, "/word/webextensions/webextension1.xml",
        "application/vnd.ms-office.webextension+xml",
    )
    content_types = _add_override_content_type(
        content_types, "/word/webextensions/taskpanes.xml",
        "application/vnd.ms-office.webextensiontaskpanes+xml",
    )
    doc_rels = _add_relationship(
        _read_zip_entry(path, "word/_rels/document.xml.rels"),
        "rIdTaskpanes",
        "http://schemas.microsoft.com/office/2011/relationships/webextensiontaskpanes",
        "webextensions/taskpanes.xml",
    )
    taskpane_rels = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<Relationships xmlns="' + REL_NS.encode() + b'">'
        b'<Relationship Id="rIdWebExt" '
        b'Type="http://schemas.microsoft.com/office/2011/relationships/webextension" '
        b'Target="webextension1.xml"/></Relationships>'
    )
    _patch_zip(
        path,
        {"[Content_Types].xml": content_types, "word/_rels/document.xml.rels": doc_rels},
        {
            "word/webextensions/webextension1.xml": web_extension,
            "word/webextensions/taskpanes.xml": taskpanes,
            "word/webextensions/_rels/taskpanes.xml.rels": taskpane_rels,
        },
    )


# -- leak corpus (P7) ------------------------------------------------------

#: The token planted on every *metadata* surface the leak-corpus eval
#: checks. Each is unmistakable, appears nowhere else in the package, and
#: is long enough that the residual scanner's four-character floor and its
#: stoplist cannot possibly refuse it.
#:
#: Visible document text is deliberately left alone: a metadata scrub never
#: edits a ``w:t``, so planting a token there would test the redaction
#: pipeline, not this one.
LEAK_TOKENS = {
    "author": "LEAKAUTHOR Quinnvale",
    "email": "leak.quinn@leakcorp.test",
    "unc": "\\\\LEAKHOST\\leakshare\\LEAKUSER\\draft.docx",
    "user_path": "C:\\Users\\LEAKUSER\\Matters\\leakdraft.docx",
    "picture": "C:\\Users\\LEAKUSER\\Pictures\\leakshot.png",
    "org": "LEAKORG Holdings",
    "manager": "LEAKMANAGER Quinnvale",
    "template": "LEAKORG Brief.dotx",
    "reviewer": "LEAKREVIEWER Marchetti",
    "commenter": "LEAKCOMMENTER Quinnvale",
    "revision_author": "LEAKEDITOR Quinnvale",
    "field_cache": "LEAKFIELD Quinnvale",
    "partner": "LEAKPARTNER Delacroixe",
    "sid": "S-1-5-21-LEAKSID-0001",
    "doc_id": "LEAKDOCID-000441",
    "guid": "8f2e1d7c-4a3b-4c5d-9e0f-1a2b3c4d5e6f",
    "workbook": "LEAKWORKBOOK pipeline",
    "vml": "leakorg-logo.png",
    "exif": "LEAKEXIFAUTHOR Quinnvale on LEAKSTATION7",
    "ole": "LEAKOLEAUTHOR Quinnvale",
    "nested": "LEAKNESTED Quinnvale",
    "theme": "LEAKTHEME House Twentyfour",
    "theme_family": "LEAKTHEME Office",
    # F9: the container's own external relationship targets. The scrub
    # owns these through clean_unc_paths / clean_external_links /
    # clean_hyperlinks, and until now the independent grep never looked
    # at a single one of them.
    "template_unc": "\\\\LEAKTEMPLATEHOST\\templates\\leakbrief.dotx",
    "external_file": "file:///Volumes/LEAKVOLUME/leaklogo.png",
    "hyperlink": "https://leakintranet.example.test/leakpath",
    # Coverage gap A: the text of an internal sub-document part. Only
    # clean_sub_documents removes that part -- an External target would be
    # sanitized by clean_external_links anyway and prove nothing.
    "sub_doc": "LEAKSUBDOC Chapter Quinnvale",
}

#: ``{part -> [(old, new), ...]}``: what each planted token replaces.
_LEAK_SUBSTITUTIONS = {
    "docProps/core.xml": [
        ("Golden Fixture Author", LEAK_TOKENS["author"]),
        ("<ns0:lastModifiedBy />",
         f"<ns0:lastModifiedBy>{LEAK_TOKENS['author']}</ns0:lastModifiedBy>"),
        ("Acme LLP Records Management", LEAK_TOKENS["org"]),
        ("\\\\dms01\\matters\\acme\\2025\\draft.docx", LEAK_TOKENS["unc"]),
        # The fixture's own "Acme" also names a style, a font, a bookmark
        # and a list -- names a *user typed*, which a metadata scrub is
        # not supposed to rewrite. Leaving it in a metadata value would
        # make "Acme" an identity token and every one of those names a
        # residual, which says nothing about whether metadata was cleaned.
        ("Copyright Acme LLP - privileged and confidential",
         f"Copyright {LEAK_TOKENS['org']} - privileged"),
        ("Acme Legal Memo", f"{LEAK_TOKENS['org']} Legal Memo"),
    ],
    "docProps/app.xml": [
        ("<Manager/>", f"<Manager>{LEAK_TOKENS['manager']}</Manager>"),
        ("<Company/>", f"<Company>{LEAK_TOKENS['org']}</Company>"),
        ("<Template>Normal.dotm</Template>",
         f"<Template>{LEAK_TOKENS['template']}</Template>"),
    ],
    "docProps/custom.xml": [
        ("Priya Raman", LEAK_TOKENS["partner"]),
        ("ACME-2025-000441", LEAK_TOKENS["doc_id"]),
        ("9f1c2a44-0b7e-4d33-8a1e-5c6d7e8f9a0b", LEAK_TOKENS["guid"]),
        ("9F1C2A44-0B7E-4D33-8A1E-5C6D7E8F9A0B", LEAK_TOKENS["guid"].upper()),
    ],
    "docMetadata/LabelInfo.xml": [
        ("9f1c2a44-0b7e-4d33-8a1e-5c6d7e8f9a0b", LEAK_TOKENS["guid"]),
    ],
    "word/people.xml": [
        ("Dana Reviewer", LEAK_TOKENS["reviewer"]),
        ("S-1-5-21-9988-7766-5544-3322", LEAK_TOKENS["sid"]),
    ],
    "word/comments.xml": [
        ('w:author="Tester"', f'w:author="{LEAK_TOKENS["commenter"]}"'),
    ],
    "word/document.xml": [
        ("PriorAuthor", LEAK_TOKENS["revision_author"]),
        (V2_VALUES["permission_editor"], LEAK_TOKENS["email"]),
        (V2_VALUES["filename_cache"], LEAK_TOKENS["user_path"]),
        (V2_VALUES["author_cache"], LEAK_TOKENS["field_cache"]),
        (V2_VALUES["include_path"], LEAK_TOKENS["unc"]),
        (V2_VALUES["picture_name"], LEAK_TOKENS["picture"]),
        (V2_VALUES["vml_title"], LEAK_TOKENS["vml"]),
    ],
    "word/glossary/document.xml": [
        ("Drafted by Priya Raman, Acme LLP", f"Drafted by {LEAK_TOKENS['partner']}"),
        ("{4A1F2E3D-55C6-4B7A-9E10-2233445566AA}",
         "{" + LEAK_TOKENS["guid"].upper() + "}"),
    ],
    "word/charts/chart1.xml": [
        ("'Acme pipeline Q3'", f"'{LEAK_TOKENS['workbook']}'"),
    ],
    "word/afchunk.mht": [
        (V2_VALUES["alt_chunk_email"], LEAK_TOKENS["email"]),
    ],
    "word/theme/theme1.xml": [
        ("Acme House Theme 2024", LEAK_TOKENS["theme"]),
        ("Acme Office Theme", LEAK_TOKENS["theme_family"]),
        ('name="Acme"', 'name="LEAKSCHEME"'),
    ],
    "word/_rels/settings.xml.rels": [
        (V2_P6_VALUES["attached_template"], LEAK_TOKENS["template_unc"]),
    ],
    "word/_rels/document.xml.rels": [
        ("file:///Volumes/matters/acme/logo.png", LEAK_TOKENS["external_file"]),
        ("https://example.com/redact-me", LEAK_TOKENS["hyperlink"]),
    ],
    "customXml/itemProps1.xml": [
        ("{EF278816-EC6F-A645-907D-7F25AECB1D4A}",
         "{" + LEAK_TOKENS["guid"].upper() + "}"),
    ],
}


def _leak_jpeg() -> bytes:
    """The binary-fixture JPEG with its COM segment rewritten to a token.

    Same length, so the segment's own length field stays correct without
    rebuilding the file.
    """
    from tests import binary_fixtures

    data = binary_fixtures.build_jpeg()
    comment = binary_fixtures.JPEG_COMMENT
    replacement = LEAK_TOKENS["exif"].encode("ascii").ljust(len(comment), b" ")[:len(comment)]
    return data.replace(comment, replacement)


def _leak_ole_bytes() -> bytes:
    """An OLE payload carrying the token in both encodings the scan reads.

    The UTF-16LE copy sits at a deliberately *odd* offset (F3). Nothing
    inside a CFB stream aligns its strings to an even boundary, so a
    scanner that decodes UTF-16 only from even offsets would see the
    ASCII copy, report a clean pass, and miss the other half of what
    Windows actually wrote.
    """
    token = LEAK_TOKENS["ole"]
    head = (
        b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
        + b"\x00" * 8
        + token.encode("ascii")
    )
    padding = b"\x00" * (4 if len(head) % 2 else 5)
    assert (len(head) + len(padding)) % 2 == 1, "the UTF-16 copy must be odd-aligned"
    return head + padding + token.encode("utf-16-le") + b"\x00" * 4


def _leak_nested_docx() -> bytes:
    """A minimal nested package whose own creator is a leak token."""
    buf = io.BytesIO()
    core = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<cp:coreProperties '
        'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f'<dc:creator>{LEAK_TOKENS["nested"]}</dc:creator></cp:coreProperties>'
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
        'relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
        '</Types>'
    )
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, payload in (
            ("[Content_Types].xml", content_types),
            ("docProps/core.xml", core),
        ):
            info = zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, payload)
    return buf.getvalue()


def _substitute_leak_tokens(data: bytes, name: str) -> bytes:
    """Apply this part's planted tokens to its bytes."""
    text = data.decode("utf-8")
    for old, new in _LEAK_SUBSTITUTIONS.get(name, ()):
        text = text.replace(old, new)
    return text.encode("utf-8")


def build_leak_corpus_docx(path: str) -> None:
    """The kitchen-sink v2 fixture with a distinctive token on every
    identity-bearing *metadata* surface (P7).

    The eval this feeds asserts something stronger than "the inventory
    reports no residual": that no token appears anywhere in the output ZIP
    bytes at all, checked independently of the scanner that is supposed to
    have caught it.
    """
    build_kitchen_sink_v2_docx(path)

    updates: dict = {}
    for name in _LEAK_SUBSTITUTIONS:
        updates[name] = _substitute_leak_tokens(_read_zip_entry(path, name), name)

    # An image part with a relationship of its own, so it is not an orphan
    # and ``clean_image_metadata`` is the setting that has to close it.
    doc_rels = _add_relationship(
        _read_zip_entry(path, "word/_rels/document.xml.rels"),
        "rIdLeakImage",
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image",
        "media/leak1.jpeg",
    )
    doc_rels = _add_relationship(
        doc_rels,
        "rIdLeakNested",
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/package",
        "embeddings/leakNested.docx",
    )
    # F9: the two external targets planted above live in this part too,
    # and _add_relationship re-read the original -- re-apply them.
    updates["word/_rels/document.xml.rels"] = _substitute_leak_tokens(
        doc_rels, "word/_rels/document.xml.rels"
    )

    content_types = _read_zip_entry(path, "[Content_Types].xml")
    content_types = _add_default_content_type(
        content_types, "jpeg", "image/jpeg"
    )
    content_types = _add_override_content_type(
        content_types, "/word/embeddings/leakNested.docx",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    updates["[Content_Types].xml"] = content_types
    updates["word/embeddings/oleObject1.bin"] = _leak_ole_bytes()

    # Coverage gap A: the internal sub-document's own text, reachable only
    # by removing the part.
    updates["word/subdoc1.docx"] = _minimal_docx_bytes(LEAK_TOKENS["sub_doc"])

    _patch_zip(path, updates, new_entries={
        "word/media/leak1.jpeg": _leak_jpeg(),
        "word/embeddings/leakNested.docx": _leak_nested_docx(),
    })

    # P9: the one surface in this corpus the *redaction*, not the scrub,
    # has to close.
    _inject_smartart_drawing(path)


#: P9: what the redaction eval plants in SmartArt. Unlike every token in
#: ``LEAK_TOKENS`` (metadata surfaces a *scrub* owns), these are visible
#: document text that only the *redaction* can remove, so they live in
#: their own dict and the scrub evals never look for them.
#:
#: ``email`` is rules-detectable, so the eval runs without an LLM;
#: ``name`` is the org-chart case the gap was really about and needs the
#: mock LLM backend. Both are planted twice -- in the diagram's data model
#: and in Word's cached drawing of it -- because Word keeps two copies and
#: redacting one would leave the visible one standing (R17).
SMARTART_LEAK_TOKENS = {
    "email": "ashwell.smartart@dgmdiagram.test",
    "name": "Marcus Ashwell",
}

#: Where each SmartArt token is planted.
SMARTART_LEAK_PARTS = (
    "word/diagrams/data1.xml",
    "word/diagrams/drawing1.xml",
)


def _inject_smartart_drawing(path: str) -> None:
    """Give the corpus's diagram a cached drawing part and plant the
    redaction tokens in both copies (P9).

    Only the leak corpus gets this: the kitchen-sink v2 fixture and its
    goldens keep exactly the one data part they have always had.
    """
    text = f"{SMARTART_LEAK_TOKENS['name']} - {SMARTART_LEAK_TOKENS['email']}"
    data = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<dgm:dataModel xmlns:dgm="' + DGM_NS.encode() + b'" xmlns:a="' + A_NS.encode() + b'">'
        b'<dgm:ptLst><dgm:pt modelId="{0001}"><dgm:t><a:p><a:r><a:t>'
        + V2_VALUES["smartart_name"].encode()
        + b'</a:t></a:r></a:p><a:p><a:r><a:t>' + text.encode()
        + b'</a:t></a:r></a:p></dgm:t></dgm:pt></dgm:ptLst></dgm:dataModel>'
    )
    drawing = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<dsp:drawing xmlns:dsp="' + DSP_NS.encode() + b'" xmlns:a="' + A_NS.encode() + b'">'
        b'<dsp:spTree><dsp:sp><dsp:txBody><a:p><a:r><a:t>' + text.encode()
        + b'</a:t></a:r></a:p></dsp:txBody></dsp:sp></dsp:spTree></dsp:drawing>'
    )
    content_types = _add_override_content_type(
        _read_zip_entry(path, "[Content_Types].xml"),
        "/word/diagrams/drawing1.xml",
        "application/vnd.ms-office.drawingml.diagramDrawing+xml",
    )
    data_rels = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        b'<Relationship Id="rIdDiagramDrawing" '
        b'Type="http://schemas.microsoft.com/office/2007/relationships/diagramDrawing" '
        b'Target="drawing1.xml"/></Relationships>'
    )
    _patch_zip(
        path,
        {"[Content_Types].xml": content_types, "word/diagrams/data1.xml": data},
        {
            "word/diagrams/drawing1.xml": drawing,
            "word/diagrams/_rels/data1.xml.rels": data_rels,
        },
    )


def smartart_leak_tokens_present(path: str) -> dict:
    """``{token label -> [parts]}`` for the SmartArt redaction tokens.

    Same independent grep as ``leak_tokens_present`` -- it reads the
    output ZIP's own bytes and knows nothing about the index, the spans or
    the report that claim the text was replaced.
    """
    found: dict = {}
    with zipfile.ZipFile(path) as zf:
        for name in zf.namelist():
            lowered = zf.read(name).lower()
            for label, token in SMARTART_LEAK_TOKENS.items():
                needles = (
                    token.encode("utf-8").lower(),
                    token.encode("utf-16-le").lower(),
                )
                if any(needle in lowered for needle in needles):
                    found.setdefault(label, []).append(name)
    return found


def leak_tokens_present(path: str) -> dict:
    """``{token label -> [parts]}`` for every leak token found in a package.

    Deliberately independent of :mod:`marcut.docx_pkg.residuals`: it greps
    the decompressed bytes of every entry in both encodings, so the eval
    cannot pass because the scanner and the planting agree with each other.
    """
    found: dict = {}

    def _grep(data: bytes, where: str) -> None:
        lowered = data.lower()
        for label, token in LEAK_TOKENS.items():
            needles = (
                token.encode("utf-8").lower(),
                token.encode("utf-16-le").lower(),
            )
            if any(needle in lowered for needle in needles):
                found.setdefault(label, []).append(where)

    def _walk(blob: bytes, prefix: str, depth: int) -> None:
        with zipfile.ZipFile(io.BytesIO(blob)) as zf:
            for name in zf.namelist():
                data = zf.read(name)
                where = f"{prefix}{name}"
                _grep(data, where)
                # A nested package's entries are deflated inside the outer
                # one, so a plain grep of the outer bytes can never see
                # them. Recurse rather than let a nested leak pass.
                if depth > 0 and data[:2] == b"PK":
                    try:
                        _walk(data, f"{where}!", depth - 1)
                    except zipfile.BadZipFile:
                        pass

    with open(path, "rb") as handle:
        _walk(handle.read(), "", 2)
    return found


# -- Q7: golden cover for four P6 review fixes -----------------------------
#
# P6-F7 (the glossary's own headers and footers), P6-F8 (custom theme
# colour names on ``a:custClr``), the comment-marker stream pass inside a
# table cell, and a nested ``IF`` field -- each fixed with a unit test but
# none of them reachable from the golden snapshots, so a regression would
# have shown up nowhere the goldens look.

#: Same contract as ``V2_P6_VALUES``: one distinct greppable literal per
#: surface, so a test asserts on exactly one.
V2_Q7_VALUES = {
    "glossary_header_text": "Acme LLP - glossary header",
    "glossary_footer_text": "Acme LLP - glossary footer",
    # Deliberately *not* "Acme": a custom colour name is reported as an
    # organization identity, and reusing the fixture's own pervasive firm
    # name would make the leak corpus flag its own scenery as a residual.
    "custom_colour_name": "Thornbury Brand Navy",
    "custom_colour_value": "1F3864",
    "table_comment_anchor": "Table cell under review",
    "if_field_merge_field": "ClientMatterNumber",
    "if_field_cache": "TBY-2025-000441",
}


def inject_q7_surfaces(path: str) -> None:
    """The four surfaces the P6 goldens never reached, in one call."""
    _inject_glossary_header_footer(path)
    _inject_custom_theme_colours(path)
    _inject_table_cell_comment(path)
    _inject_if_wrapper_field(path)


def _inject_glossary_header_footer(path: str) -> None:
    """``word/glossary/header1.xml``/``footer1.xml`` and the ``w:sectPr``
    that references them (P6-F7).

    ``clean_headers_footers`` was documented as covering the glossary's
    own headers and footers but every prefix test matched ``word/header*``
    only; the fix put both prefixes in one shared constant. Nothing in the
    goldens had a glossary header for the fix to act on.
    """
    def _story(tag: str, text: str) -> bytes:
        return (
            b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            b'<w:' + tag.encode() + b' xmlns:w="' + W_NS.encode() + b'">'
            b'<w:p><w:r><w:t>' + text.encode() + b'</w:t></w:r></w:p>'
            b'</w:' + tag.encode() + b'>'
        )

    content_types = _read_zip_entry(path, "[Content_Types].xml")
    for part, tag in (
        ("/word/glossary/header1.xml", "header"),
        ("/word/glossary/footer1.xml", "footer"),
    ):
        content_types = _add_override_content_type(
            content_types, part,
            "application/vnd.openxmlformats-officedocument."
            f"wordprocessingml.{tag}+xml",
        )
    glossary_rels = _read_zip_entry(path, "word/glossary/_rels/document.xml.rels")
    for rel_id, tag in (("rIdGlossaryHeader", "header"), ("rIdGlossaryFooter", "footer")):
        glossary_rels = _add_relationship(
            glossary_rels, rel_id,
            "http://schemas.openxmlformats.org/officeDocument/2006/"
            f"relationships/{tag}",
            f"{tag}1.xml",
        )

    glossary = ET.fromstring(_read_zip_entry(path, "word/glossary/document.xml"))
    body = glossary.find(f".//{_qn(W_NS, 'docPartBody')}")
    sect_pr = ET.SubElement(body, _qn(W_NS, "sectPr"))
    ET.SubElement(sect_pr, _qn(W_NS, "headerReference"), {
        _qn(W_NS, "type"): "default", _qn(R_NS, "id"): "rIdGlossaryHeader",
    })
    ET.SubElement(sect_pr, _qn(W_NS, "footerReference"), {
        _qn(W_NS, "type"): "default", _qn(R_NS, "id"): "rIdGlossaryFooter",
    })

    _patch_zip(
        path,
        {
            "[Content_Types].xml": content_types,
            "word/glossary/_rels/document.xml.rels": glossary_rels,
            "word/glossary/document.xml": ET.tostring(
                glossary, encoding="utf-8", xml_declaration=True
            ),
        },
        {
            "word/glossary/header1.xml": _story(
                "hdr", V2_Q7_VALUES["glossary_header_text"]
            ),
            "word/glossary/footer1.xml": _story(
                "ftr", V2_Q7_VALUES["glossary_footer_text"]
            ),
        },
    )


def _inject_custom_theme_colours(path: str) -> None:
    """``a:custClrLst``, where a firm's brand-guide colour names live.

    P6-F8: ``clean_theme_identity`` used to delete ``@name`` from
    ``a:srgbClr``, which never carries one. The names are on ``a:custClr``,
    and no fixture had one. Inserted before ``a:extLst``, which the theme
    injector appended, because the schema fixes that order.
    """
    theme = ET.fromstring(_read_zip_entry(path, "word/theme/theme1.xml"))
    custom_list = ET.Element(_qn(A_NS, "custClrLst"))
    custom = ET.SubElement(custom_list, _qn(A_NS, "custClr"), {
        "name": V2_Q7_VALUES["custom_colour_name"],
    })
    ET.SubElement(custom, _qn(A_NS, "srgbClr"), {
        "val": V2_Q7_VALUES["custom_colour_value"],
    })
    children = list(theme)
    ext_list = theme.find(_qn(A_NS, "extLst"))
    index = children.index(ext_list) if ext_list is not None else len(children)
    theme.insert(index, custom_list)
    _patch_zip(path, {"word/theme/theme1.xml": ET.tostring(
        theme, encoding="utf-8", xml_declaration=True
    )})


def _inject_table_cell_comment(path: str) -> None:
    """Comment 4, anchored inside a table cell.

    Every marker in the fixture sat directly under ``w:body``, so the
    stream pass's ``root.iter()`` walk was never exercised against a
    marker nested two levels down in a table.
    """
    # Spliced as bytes, not re-serialized: the leak corpus substitutes on
    # the literal ``w:author="Tester"``, and an ElementTree round-trip
    # would rebind the prefix to ``ns0`` and lose the match.
    comments = _read_zip_entry(path, "word/comments.xml")
    comment = (
        b'<w:comment w:id="4" w:author="Tester" w:date="'
        + PRIOR_REVISION_DATE.encode() + b'">'
        b'<w:p><w:r><w:t>Comment anchored in a table cell.</w:t></w:r></w:p>'
        b'</w:comment>'
    )
    assert b"</w:comments>" in comments
    comments = comments.replace(b"</w:comments>", comment + b"</w:comments>", 1)
    _patch_zip(path, {"word/comments.xml": comments})

    root, body = _body_of(path)
    table = ET.SubElement(body, _qn(W_NS, "tbl"))
    row = ET.SubElement(table, _qn(W_NS, "tr"))
    cell = ET.SubElement(row, _qn(W_NS, "tc"))
    ET.SubElement(cell, _qn(W_NS, "commentRangeStart"), {_qn(W_NS, "id"): "4"})
    cell_para = ET.SubElement(cell, _qn(W_NS, "p"))
    cell_run = ET.SubElement(cell_para, _qn(W_NS, "r"))
    ET.SubElement(cell_run, _qn(W_NS, "t")).text = V2_Q7_VALUES[
        "table_comment_anchor"
    ]
    ET.SubElement(cell, _qn(W_NS, "commentRangeEnd"), {_qn(W_NS, "id"): "4"})
    ref_para = ET.SubElement(cell, _qn(W_NS, "p"))
    ref_run = ET.SubElement(ref_para, _qn(W_NS, "r"))
    ET.SubElement(ref_run, _qn(W_NS, "commentReference"), {_qn(W_NS, "id"): "4"})
    _write_document_xml(path, root)


def _inject_if_wrapper_field(path: str) -> None:
    """``IF { MERGEFIELD ... } = "..." "..." ""`` -- a field whose
    instruction contains another field.

    The shared field parser (``docx_pkg/fields.py``) walks a stack for
    exactly this shape, and the mail-merge conversion has to find the
    inner ``MERGEFIELD`` through the outer instruction. No fixture nested
    one, so the goldens pinned only flat fields.
    """
    root, body = _body_of(path)
    para = ET.SubElement(body, _qn(W_NS, "p"))

    def _fld_char(kind: str) -> None:
        run = ET.SubElement(para, _qn(W_NS, "r"))
        ET.SubElement(run, _qn(W_NS, "fldChar"), {_qn(W_NS, "fldCharType"): kind})

    def _instr(text: str) -> None:
        run = ET.SubElement(para, _qn(W_NS, "r"))
        instr = ET.SubElement(run, _qn(W_NS, "instrText"))
        instr.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        instr.text = text

    def _result(text: str) -> None:
        run = ET.SubElement(para, _qn(W_NS, "r"))
        ET.SubElement(run, _qn(W_NS, "t")).text = text

    _fld_char("begin")
    _instr(" IF ")
    _fld_char("begin")
    _instr(f' MERGEFIELD {V2_Q7_VALUES["if_field_merge_field"]} ')
    _fld_char("separate")
    _result(V2_Q7_VALUES["if_field_cache"])
    _fld_char("end")
    _instr(' <> "" "on file" "missing" ')
    _fld_char("separate")
    _result("on file")
    _fld_char("end")
    _write_document_xml(path, root)

